"""Direct Gemini Transcribe Live over Google Cloud's OAuth WebSocket API."""
import base64
from concurrent.futures import Future
from contextlib import contextmanager
import json
import os
from pathlib import Path
from queue import Empty, Queue
import re
import subprocess
import sys
from threading import Event, Lock, Thread
import time

RUNTIME = Path(__file__).resolve().parent / ".runtime"
DESKTOP = sys.platform in ("darwin", "win32")
if DESKTOP:
    config = (Path(os.environ["LOCALAPPDATA"]) if sys.platform == "win32"
              else Path.home() / "Library/Application Support")
    PROFILE = config / "Cadence/google-cloud"
else:
    PROFILE = Path(os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config") / "cadence-dictation/google-cloud"
ADC = PROFILE / "application_default_credentials.json"
MODEL = "gemini-transcribe-live-1"
CHUNK = 2560  # 80 ms at 16 kHz, 16-bit mono
TOKEN_TTL = 2700  # 45 minutes
TOKEN_REFRESH_LEAD = 300  # pre-refresh 5 minutes before expiry
SIGN_IN = "Sign in to Google Cloud in Cadence Settings → Processing."
RECONNECT = "Google requires a new sign-in. Choose Reconnect in Cadence Settings → Processing."
ACCESS = "Check the project ID, billing, aiplatform.googleapis.com and your project permissions."
FAILED = "Gemini Live could not finish the stream."
_token_lock = Lock()
_cached = None
_cache_gen = 0
_refreshing = False


class LiveError(Exception):
    """Only safe messages reach the editor and GNOME."""


class LiveNoSpeech(LiveError):
    """No speech was captured in the Live stream."""


class _RejectedToken(LiveError):
    """An HTTP or setup response rejected the short-lived access token."""


class _RefreshUnavailable(LiveError):
    """A transient CLI failure, without evidence the authorization expired."""


def cloud_command():
    if not DESKTOP:
        return [str(RUNTIME / "google-cloud-sdk/bin/gcloud")]
    import shutil
    if sys.platform == "win32":
        roots = [Path(os.environ[var]) / "Google/Cloud SDK/google-cloud-sdk"
                 for var in ("LOCALAPPDATA", "ProgramFiles", "ProgramFiles(x86)") if var in os.environ]
        python = Path(sys.prefix) / "python.exe"
    else:
        roots = [Path.home() / "google-cloud-sdk", Path("/opt/homebrew/share/google-cloud-sdk"),
                 Path("/usr/local/share/google-cloud-sdk")]
        python = Path(sys.prefix) / "bin/python3.12"
    cli = shutil.which("gcloud.cmd" if sys.platform == "win32" else "gcloud")
    if cli:
        roots.append(Path(cli).resolve().parent.parent)
    for root in roots:
        script = root / "lib/gcloud.py"
        if script.is_file():
            return [str(python), "-E", "-s", str(script)]
    raise LiveError("Install Google Cloud CLI and restart Cadence to sign in.")


def gcloud(action, *args, stop=None):
    # Keep Cadence's ADC entirely separate from the user's usual CLI profile.
    PROFILE.mkdir(parents=True, exist_ok=True, mode=0o700)
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("CLOUDSDK_", "GOOGLE_", "GEMINI_"))}
    env.update(CLOUDSDK_CONFIG=str(PROFILE), CLOUDSDK_CORE_DISABLE_USAGE_REPORTING="1",
               CLOUDSDK_COMPONENT_MANAGER_DISABLE_UPDATE_CHECK="1",
               CLOUDSDK_CORE_CHECK_GCE_METADATA="False", NO_GCE_CHECK="true",
               GCE_METADATA_HOST="127.0.0.1:0", GCE_METADATA_ROOT="127.0.0.1:0")
    cmd = [*cloud_command(), "auth", "application-default", action, "--quiet", *args]
    try:
        with subprocess.Popen(cmd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE if action == "print-access-token" else subprocess.DEVNULL,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as proc:
            deadline = time.monotonic() + (240 if action == "login" else 15)
            while True:
                if (stop and stop.is_set()) or time.monotonic() >= deadline:
                    proc.kill()
                    proc.communicate()
                    raise LiveError("Google authorization canceled or timed out.")
                try:
                    output, error = proc.communicate(timeout=.25)
                    break
                except subprocess.TimeoutExpired:
                    continue
            if proc.returncode:
                if action == "print-access-token":
                    # Never surface raw CLI output or account details.
                    if any(code in error.lower() for code in
                           (b"invalid_grant", b"invalid_rapt", b"reauthentication is needed",
                            b"expired or revoked", b"invalid refresh token")):
                        raise LiveError(RECONNECT)
                    raise _RefreshUnavailable("Google could not refresh access. Cadence will retry next time.")
                raise LiveError("Google authorization failed. Check your connection and try again.")
            return output.decode().strip()
    except FileNotFoundError:
        raise LiveError("Install Gemini Live support with install-live.sh.") from None
    except OSError:
        raise LiveError("Could not launch Google Cloud sign-in.") from None


def authorize(stop):
    gcloud("login", "--disable-quota-project", "--scopes=https://www.googleapis.com/auth/cloud-platform",
           stop=stop)
    if not ADC.is_file():
        raise LiveError(SIGN_IN)
    _clear_token()


def disconnect():
    if ADC.is_file():
        gcloud("revoke")
    _clear_token()


def _clear_token():
    global _cached, _cache_gen
    with _token_lock:
        _cached = None
        _cache_gen += 1


def _fetch_access_token():
    try:
        value = gcloud("print-access-token")
    except _RefreshUnavailable:
        time.sleep(.4)
        value = gcloud("print-access-token")
    if not value or any(c.isspace() for c in value):
        raise LiveError(SIGN_IN)
    return value


def _cache_fresh(cached, stamp, *, lead=0):
    # Monotonic time can stop during suspend while Google's clock keeps ticking.
    return bool(cached and cached[0] == stamp
                and cached[1] - lead > time.monotonic()
                and cached[3] - lead > time.time())


def _schedule_refresh():
    global _refreshing
    with _token_lock:
        if _refreshing:
            return
        try:
            stamp = ADC.stat().st_mtime_ns
        except OSError:
            return
        gen = _cache_gen
        _refreshing = True

    def refresh():
        global _cached, _refreshing
        try:
            value = _fetch_access_token()
            with _token_lock:
                if gen == _cache_gen:
                    try:
                        current_stamp = ADC.stat().st_mtime_ns
                    except OSError:
                        return
                    if current_stamp == stamp:
                        _cached = (stamp, time.monotonic() + TOKEN_TTL, value, time.time() + TOKEN_TTL)
        except Exception:
            # Best-effort pre-warm; the next real request will retry or surface the error.
            pass
        finally:
            with _token_lock:
                _refreshing = False

    Thread(target=refresh, daemon=True, name="gemini-live-refresh").start()


def prewarm_token():
    """Refresh the cached token in the background if missing, expired, or expiring soon."""
    try:
        stamp = ADC.stat().st_mtime_ns
    except OSError:
        return
    with _token_lock:
        fresh = _cache_fresh(_cached, stamp, lead=TOKEN_REFRESH_LEAD)
    if not fresh:
        _schedule_refresh()


def token():
    global _cached, _cache_gen
    with _token_lock:
        try:
            stamp = ADC.stat().st_mtime_ns
        except OSError:
            raise LiveError(SIGN_IN) from None
        if _cache_fresh(_cached, stamp):
            value = _cached[2]
            expiring = not _cache_fresh(_cached, stamp, lead=TOKEN_REFRESH_LEAD)
        else:
            value = None
            expiring = False
    if value is not None:
        if expiring:
            _schedule_refresh()
        return value
    with _token_lock:
        try:
            stamp = ADC.stat().st_mtime_ns
        except OSError:
            raise LiveError(SIGN_IN) from None
        if _cache_fresh(_cached, stamp):
            return _cached[2]
        value = _fetch_access_token()
        _cache_gen += 1
        _cached = (stamp, time.monotonic() + TOKEN_TTL, value, time.time() + TOKEN_TTL)
        return value


def project_id(value):
    if not re.fullmatch(r"[a-z][a-z0-9-]{4,28}[a-z0-9]", value):
        raise LiveError("Enter a Google Cloud project ID, such as cadence-123456.")
    return value


def setup(project, region, smart, auto, words):
    project_id(project)
    if region not in ("us", "eu"):
        raise LiveError("Choose US or EU for Gemini Live.")
    transcription = {"mode": "SMART" if smart else "VERBATIM",
                     "languageCodes": [] if auto else ["en-US"]}
    vocabulary = [term.strip() for term in words[:800].split(",") if term.strip()]
    if vocabulary:
        transcription["customVocabulary"] = vocabulary
    return {"setup": {
        "model": f"projects/{project}/locations/{region}/publishers/google/models/{MODEL}",
        "generationConfig": {"responseModalities": ["TEXT"]},
        "realtimeInputConfig": {"automaticActivityDetection": {"disabled": True}},
        "inputAudioTranscription": transcription,
    }}


def connect(project, region):
    packages = str(RUNTIME / "usr/lib/python3/dist-packages")
    if packages not in sys.path:
        sys.path.append(packages)
    try:
        from websockets.sync.client import connect as open_socket
        from websockets.exceptions import InvalidStatus
    except ImportError:
        raise LiveError("Install Gemini Live support with install-live.sh.") from None
    if region not in ("us", "eu"):
        raise LiveError("Unsupported Gemini Live region.")
    url = (f"wss://aiplatform.{region}.rep.googleapis.com"
           "/ws/google.cloud.aiplatform.v1.LlmBidiService/BidiGenerateContent")
    headers = {"Authorization": "Bearer " + token(), "x-goog-user-project": project_id(project)}
    options = {}
    if DESKTOP:
        import ssl, certifi
        options["ssl"] = ssl.create_default_context(cafile=certifi.where())
    try:
        return open_socket(url, **options, additional_headers=headers, open_timeout=10, close_timeout=1,
                           compression=None, max_size=1024 * 1024)
    except InvalidStatus as exc:
        if exc.response.status_code == 401:
            raise _RejectedToken(RECONNECT) from None
        raise LiveError(ACCESS) from None


def receive(ws, timeout):
    event = json.loads(ws.recv(timeout=timeout))
    if "error" in event:
        code = event["error"].get("code")
        if code == 429:
            raise LiveError("Gemini Live quota reached.")
        if code == 401 or event["error"].get("status") == "UNAUTHENTICATED":
            raise _RejectedToken(RECONNECT)
        raise LiveError(ACCESS)
    return event


def handshake(ws, config):
    ws.send(json.dumps(config))
    if "setupComplete" not in receive(ws, 10):
        raise LiveError(ACCESS)


@contextmanager
def ready_socket(project, region, config, allowed=None):
    # Refresh once before the first audio frame. Never replay a recording.
    for attempt in range(2):
        ready = False
        try:
            if allowed and not allowed():
                raise LiveError("Gemini Live canceled.")
            with connect(project, region) as ws:
                if allowed and not allowed():
                    raise LiveError("Gemini Live canceled.")
                handshake(ws, config)
                ready = True
                yield ws
                return
        except _RejectedToken:
            _clear_token()
            if ready or attempt:
                raise


def verify(project, region):
    # No microphone, vocabulary or draft is needed for an authorization check.
    config = setup(project, region, True, False, "")
    try:
        with ready_socket(project, region, config):
            pass
    except LiveError:
        raise
    except Exception:
        raise LiveError("Could not open Gemini Live. " + ACCESS) from None


class LiveSession:
    """One manual turn per recording. The audio owner feeds it from the GTK timer."""
    def __init__(self, settings, edit, *, selected=None):
        self.selected = selected
        self.project = settings.get("live_project", "")
        self.region = settings.get("live_region", "us")
        self.smart = settings["clean"] and not edit
        self.auto = settings["auto"]
        self.words = settings["words"]
        self.preview = ""
        self.chunks = Queue()
        self.position = 0
        self.canceled = Event()
        self.result = Future()
        Thread(target=self._run, daemon=True).start()

    def feed(self, pcm, final=False):
        if self.canceled.is_set() or self.result.done():
            return
        # Accidental taps below the app's existing half-second minimum stay local.
        size = len(pcm)
        if size < 16000 and not final:
            return
        while size - self.position >= CHUNK or (final and self.position < size):
            end = min(size, self.position + CHUNK)
            self.chunks.put(bytes(pcm[self.position:end]))
            self.position = end
        if final:
            self.chunks.put(None)

    def cancel(self):
        self.canceled.set()
        self.preview = ""

    def _selected(self):
        if self.selected is not None:
            return self.selected()
        import preferences
        prefs = preferences.load()
        return (prefs["provider"] == "live" and prefs.get("live_project") == self.project and
                prefs.get("live_region", "us") == self.region)

    def _run(self):
        try:
            config = setup(self.project, self.region, self.smart, self.auto, self.words)
            with ready_socket(self.project, self.region, config,
                              lambda: not self.canceled.is_set() and self._selected()) as ws:
                self.result.set_result(self._stream(ws))
        except Exception as exc:
            if not self.result.done():
                self.result.set_exception(LiveError(str(exc) if isinstance(exc, LiveError) else FAILED))

    def _stream(self, ws):
        def send(item):
            ws.send(json.dumps({"realtimeInput": item}))

        if self.canceled.is_set():
            raise LiveError("Gemini Live canceled.")
        send({"activityStart": {}})
        deadline = None
        text = ""
        while not self.canceled.is_set():
            if deadline is None:
                try:
                    chunk = self.chunks.get(timeout=.025)
                except Empty:
                    pass
                else:
                    if not self._selected() or self.canceled.is_set():
                        raise LiveError("Gemini Live stopped because the provider changed.")
                    if chunk is None:
                        send({"activityEnd": {}})
                        deadline = time.monotonic() + 15
                    else:
                        send({"audio": {"data": base64.b64encode(chunk).decode("ascii"),
                                        "mimeType": "audio/pcm;rate=16000"}})
            elif time.monotonic() >= deadline:
                raise LiveError(FAILED)
            try:
                event = receive(ws, .1 if deadline else 0)
            except TimeoutError:
                continue
            content = event.get("serverContent", {})
            interim = content.get("interimInputTranscription", {}).get("text")
            if interim:
                self.preview = interim
            if "inputTranscription" in content:
                final = content["inputTranscription"].get("text", "")
                # SMART returns a cumulative replacement, VERBATIM emits segments.
                text = final if self.smart else text + final
                self.preview = text
                if deadline and text.strip() and (self.smart or content["inputTranscription"].get("finished")):
                    return text.strip()
            if deadline and (content.get("turnComplete") or content.get("generationComplete")) and text:
                return text.strip()
        raise LiveError("Gemini Live canceled.")

    def dictate(self, *_):
        try:
            text = self.result.result(timeout=35)
        except TimeoutError:
            self.cancel()
            raise LiveError(FAILED) from None
        if not text:
            raise LiveNoSpeech("No speech detected.")
        if any(ord(c) < 32 and c not in "\n\t" for c in text):
            raise LiveError("Gemini Live returned no usable transcript.")
        # Never pass speculative interim captions off as a verbatim transcript.
        return text, text
