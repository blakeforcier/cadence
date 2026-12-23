"""Optional local model downloads for Windows and Mac."""
import hashlib
import os
from pathlib import Path
import platform
import ssl
import sys
import tarfile
import tempfile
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
