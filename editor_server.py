"""One private llama.cpp process per rewrite. Only the prompt prefix is speculative."""
from concurrent.futures import Future
from contextlib import contextmanager
from http.client import HTTPConnection
import json
import os
import re
import secrets
import subprocess
import sys
from threading import Event, Lock, Thread

_lock = Lock()


class PreparedEditor:
    """Warm one isolated editor with instructions only, for one recording."""
    def __init__(self, prefix):
        self.prompt = None
        self.submitted = Event()
        self.result = Future()
        self.proc = None
        self.closed = Event()
        Thread(target=self._run, args=(prefix,), daemon=True).start()

    def _run(self, prefix):
        # Never queue speculative work ahead of another recording.
        if not _lock.acquire(blocking=False):
            self.result.set_result(None)
            return
        generating = False
        try:
            with _server(self) as request:
                request(prefix, warm=True)
                if not self.submitted.wait(240) or self.closed.is_set():
                    self.result.set_result(None)
                    return
                generating = True
                self.result.set_result(request(self.prompt))
        except Exception as exc:
            # A failed preparation must not lose the actual edit. Fall back to
            # the usual one-shot editor unless generation already started.
            if self.result.done():
                return
            if not generating or self.closed.is_set():
                self.result.set_result(None)
            else:
                self.result.set_exception(exc)
        finally:
            _lock.release()

    def complete(self, prompt):
        from engine import EngineError
        if self.closed.is_set():
            raise EngineError("Local edit canceled.")
        self.prompt = prompt
        self.submitted.set()
        try:
            output = self.result.result(timeout=300)
        except TimeoutError:
            self.cancel()
            raise EngineError("Local edit timed out.") from None
        if self.closed.is_set():
            raise EngineError("Local edit canceled.")
        if output is None:
            return complete(prompt)
        return output

    def cancel(self):
        self.closed.set()
        self.submitted.set()
        proc = self.proc
        if proc and not self.result.done() and proc.poll() is None:
            try:
                proc.kill()
            except OSError:
                pass


def complete(prompt):
    if sys.platform.startswith("linux"):
        from engine import linux_revision
        return linux_revision(prompt)
    with _lock, _server() as request:
        return request(prompt)


@contextmanager
def _server(prepared=None):
    """Pass no draft via argv or disk. Discover the OS-assigned port from our child."""
    import engine
    from engine import EngineError
    if sys.platform.startswith("linux"):
        runtime = engine.RUNTIME
        server = runtime / "usr/bin/llama-server"
        model = engine.MODELS / "editor.gguf"
        env = engine.runtime_env(os.getenv("CADENCE_CPU") == "1")
        if prepared is None:
            raise EngineError("Local editor was not prepared.")
    else:
        from desktop import models
        runtime, server, model = models.RUNTIME, models.SERVER, models.EDITOR
        env = os.environ
    if not server.is_file() or not model.is_file():
        raise EngineError("Download the writing model in Settings → Models.")
    env = {k: v for k, v in env.items() if not k.startswith("LLAMA_")}
    env["LLAMA_API_KEY"] = secrets.token_hex(32)
    cmd = [str(server), "-m", str(model), "--host", "127.0.0.1", "--port", "0",
           "-c", "8192", "-t", "6", "-np", "1", "--no-warmup", "--no-webui"]
    if sys.platform.startswith("linux"):
        # GNOME can forcibly terminate the worker when its pipe fails.
        cmd = ["/usr/bin/setpriv", "--pdeathsig", "KILL", *cmd, "--no-slots", "--no-context-shift"]
        if os.getenv("CADENCE_CPU") == "1":
            cmd.extend(["-ngl", "0"])
    try:
        # Only the startup log is read. Route all later output into an anonymous pipe.
        port, started = [], Event()
        try:
            proc = subprocess.Popen(cmd, cwd=runtime, env=env, stdin=subprocess.DEVNULL,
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

        thread = Thread(target=drain, daemon=True)
        thread.start()
        try:
            if prepared:
                prepared.proc = proc
                if prepared.closed.is_set():
                    raise EngineError("Local edit canceled.")
            if not started.wait(60) or not port or proc.poll() is not None:
                raise EngineError("Local editor could not load. Check available memory.")

            def request(prompt, warm=False):
                if sys.platform.startswith("linux") and not warm:
                    prompt = prompt.removesuffix(b"\n")  # Match llama-completion file handling.
                conn = HTTPConnection("127.0.0.1", port[0], timeout=180)
                try:
                    body = dict(prompt=prompt.decode(), temperature=0, n_predict=0 if warm else 3072,
                                cache_prompt=prepared is not None)
                    conn.request("POST", "/completion", json.dumps(body).encode(), {
                        "Authorization": "Bearer " + env["LLAMA_API_KEY"], "Content-Type": "application/json"})
                    response = conn.getresponse()
                    data = json.loads(response.read(128 * 1024))
                    if response.status != 200 or (not warm and data.get("stop_type") not in ("eos", "word")):
                        raise EngineError("The edit was incomplete. Try a shorter passage.")
                    return data["content"].strip()
                finally:
                    conn.close()
            yield request
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait()
            thread.join(timeout=2)
            proc.stdout.close()
    except (OSError, ValueError, KeyError, TypeError):
        raise EngineError("The local editor could not finish the edit.") from None
