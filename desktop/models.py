"""Optional local model downloads and a private, short-lived llama.cpp backend."""
import hashlib
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import platform
import re
import secrets
import ssl
import subprocess
import sys
import tarfile
import tempfile
from threading import Lock
from urllib.request import urlopen
import zipfile

import certifi

DATA = (Path(os.environ["LOCALAPPDATA"]) if sys.platform == "win32" else
        Path.home() / "Library/Application Support" if sys.platform == "darwin" else
        Path.home() / ".local/share") / "Cadence/models"
EDITOR = DATA / "editor.gguf"
WHISPER = DATA / "whisper.bin"
RUNTIME = DATA / "llama-b9000"
SERVER = RUNTIME / ("llama-server.exe" if sys.platform == "win32" else "llama-server")
EDITOR_URL = ("https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF/resolve/"
              "a06e946bb6b655725eafa393f4a9745d460374c9/Qwen3-4B-Instruct-2507-Q4_K_M.gguf")
SPEECH_URL = "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-large-v3-turbo-q5_0.bin"
BUILDS = {
    "win-cpu-x64.zip": "8294e287933d3212aa93a32e1ceb800722bede14d9692d405679d4ba77cf05db",
    "macos-arm64.tar.gz": "e4531e819dd9fe4add199db998df55cf8bd20e18a67cbd1449b49409dc01c642",
    "macos-x64.tar.gz": "82b81368266b6290509c221484df073624c5325239d6f375d60589fa760519bc",
}
_lock = Lock()


def ready():
    return EDITOR.is_file() and SERVER.is_file()


def download(url, dest, digest, progress):
    DATA.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=DATA) as tmp:
        path = Path(tmp) / "download"
        checksum = hashlib.sha256()
        with urlopen(url, timeout=60, context=ssl.create_default_context(cafile=certifi.where())) as resp:
            if not resp.url.startswith("https://"):
                raise ValueError("Insecure redirect")
            with path.open("wb") as f:
                while block := resp.read(1024 * 1024):
                    checksum.update(block)
                    f.write(block)
                    progress(f.tell() // 1000000)
        if checksum.hexdigest() != digest:
            raise ValueError("Checksum error")
        path.replace(dest)


def install(kind, progress):
    if kind == "speech":
        download(SPEECH_URL, WHISPER, "394221709cd5ad1f40c46e6031ca61bce88931e6e088c188294c6d5a55ffa7e2", progress)
        return
    if not SERVER.exists():
        name = ("win-cpu-x64.zip" if sys.platform == "win32" else
                "macos-arm64.tar.gz" if platform.machine() == "arm64" else "macos-x64.tar.gz")
        DATA.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=DATA) as tmp:
            archive = Path(tmp) / name
            download("https://github.com/ggml-org/llama.cpp/releases/download/b9000/llama-b9000-bin-" + name,
                     archive, BUILDS[name], progress)
            if name.endswith(".zip"):
                folder = Path(tmp) / "bin"
                with zipfile.ZipFile(archive) as z:
                    z.extractall(folder)
            else:
                folder = Path(tmp) / "llama-b9000"
                with tarfile.open(archive) as tar:
                    tar.extractall(tmp, filter="data")
            if not (folder / SERVER.name).is_file():
                raise ValueError("Missing editor")
            folder.rename(RUNTIME)
    download(EDITOR_URL, EDITOR, "3605803b982cb64aead44f6c1b2ae36e3acdb41d8e46c8a94c6533bc4c67e597", progress)


def complete(prompt):
    """Pass no draft via argv or disk. Discover the OS-assigned port from our child."""
    from engine import EngineError
    if not ready():
        raise EngineError("Download the writing model in Settings → Models.")
    env = {k: v for k, v in os.environ.items() if not k.startswith("LLAMA_")}
    env["LLAMA_API_KEY"] = secrets.token_hex(32)
    cmd = [str(SERVER), "-m", str(EDITOR), "--host", "127.0.0.1", "--port", "0",
           "-c", "8192", "-t", "6", "-np", "1", "--no-warmup", "--no-webui"]
    with _lock:
        # Only the startup log is read. Route all later output into an anonymous pipe.
        import threading
        port, started = [], threading.Event()
        try:
            proc = subprocess.Popen(cmd, cwd=RUNTIME, env=env, stdin=subprocess.DEVNULL,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError:
            raise EngineError("Cannot start the local editor.") from None

        def drain():
            for line in proc.stdout:
                if not started.is_set():
                    match = re.search(rb"listening on http://127\.0\.0\.1:(\d+)", line)
                    if match:
                        port.append(int(match[1]))
                        started.set()
            started.set()

        thread = threading.Thread(target=drain, daemon=True)
        thread.start()
        try:
            if not started.wait(60) or not port or proc.poll() is not None:
                raise EngineError("Local editor could not load. Check available memory.")
            conn = HTTPConnection("127.0.0.1", port[0], timeout=180)
            try:
                body = dict(prompt=prompt.decode(), temperature=0, n_predict=3072, cache_prompt=False)
                conn.request("POST", "/completion", json.dumps(body).encode(), {
                    "Authorization": "Bearer " + env["LLAMA_API_KEY"], "Content-Type": "application/json"})
                response = conn.getresponse()
                data = json.loads(response.read(128 * 1024))
                if response.status != 200 or data.get("stop_type") not in ("eos", "word"):
                    raise EngineError("The edit was incomplete. Try a shorter passage.")
                return data["content"].strip()
            finally:
                conn.close()
        except (OSError, ValueError, KeyError, TypeError):
            raise EngineError("The local editor could not finish the edit.") from None
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait()
            thread.join(timeout=2)
            proc.stdout.close()
