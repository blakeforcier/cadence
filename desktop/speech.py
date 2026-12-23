"""Shared microphone pipeline. Audio stays in memory, even on cloud fallback."""
from queue import SimpleQueue
import time

import numpy as np
import sounddevice as sd
import soxr

from threading import Lock

import engine
import gemini
import antigravity_acp
import writing
import gemini_live
from desktop import models
import updates

MODEL = updates.ROOT / "desktop/ggml-base.en.bin"
LIMIT = 180
HOLD = .32


def quick_light(style, options):
    """Gemini SMART has already handled punctuation and corrections."""
    return (options.get("fast_light", False) and options.get("provider") == "live"
            and options["clean"] and style["tone"] == "As spoken"
            and style["emojis"] == "Light" and not style["note"].strip())


class Gesture:
    def __init__(self):
        self.down = None

    def press(self, recording, when=None):
        if self.down is None:
            self.down = time.monotonic() if when is None else when
            return "stop" if recording else "start"

    def release(self, when=None):
        start, self.down = self.down, None
        if start is None:
            return False
        return (time.monotonic() if when is None else when) - start >= HOLD


class Recording:
    def __init__(self, settings):
        self.queue = SimpleQueue()
        self.pcm = bytearray()
        self.live = self.prepared = None
        self.editor = None
        self.defer_live = bool(settings and settings.get("defer_live"))
        self.peak = 0.
        self.stream = sd.RawInputStream(channels=1, dtype="int16", callback=self.capture)
        try:
            self.converter = soxr.ResampleStream(self.stream.samplerate, 16000, 1, dtype="int16")
            self.stream.start()
            if settings and settings.get("provider", "live") == "live":
                # Processing controls are locked until this recording finishes.
                self.live = gemini_live.LiveSession(settings, settings.get("editing", False), selected=lambda: True)
            elif settings and settings["provider"] == "antigravity":
                self.prepared = engine.prepare("antigravity")
        except Exception:
            self.stream.close()
            raise

    def capture(self, data, frames, timing, status):
        self.queue.put(bytes(data))

    def drain(self, final=False):
        blocks = []
        while not self.queue.empty():
            blocks.append(self.queue.get())
        if not blocks and not final:
            return 0.
        samples = np.frombuffer(b"".join(blocks), np.int16)
        level = float(np.sqrt(np.mean(np.square(samples.astype(float))))) if samples.size else 0.
        self.peak = max(self.peak, level)
        chunk = self.converter.resample_chunk(samples, last=final)
        self.pcm.extend(chunk.tobytes())
        if self.live and not self.defer_live:
            self.live.feed(self.pcm, final=final)
        return min(1., (level / 4500) ** .65)

    def prepare_style(self, options, style):
        if not self.live or self.defer_live or self.peak < 60 or not options["clean"]:
            return
        guide = writing.guidance(style)
        if not guide or quick_light(style, options):
            self.close_editor()
        elif not self.editor and models.ready():
            # The final request always sends the complete prompt. llama.cpp reuses
            # only the matching prefix if the user changes tone during dictation.
            prefix = engine.prompt("", words=options["words"], style_guide=guide).rsplit(b"<draft>", 1)[0]
            self.editor = models.PreparedEditor(prefix)

    def close_editor(self):
        if self.editor:
            self.editor.cancel()
            self.editor = None

    def stop(self, cancel=False):
        self.stream.close()
        if not cancel:
            self.drain()
        if cancel or self.peak < 60 or len(self.pcm) < 15000:
            self.close_editor()
            if self.live:
                self.live.cancel()
            if self.prepared:
                self.prepared.cancel()
            return False
        self.drain(final=True)
        return True


class Transcriber:
    model = None

    def __init__(self):
        self.lock = Lock()
        self.path = None

    def local(self, pcm, auto=False, words=""):
        path = models.WHISPER if auto and models.WHISPER.is_file() else MODEL
        language = "" if auto and path != MODEL else "en"
        samples = np.frombuffer(pcm, np.int16).astype(np.float32) / 32768
        if samples.size < 16000:
            samples = np.pad(samples, (0, 16000 - samples.size))
        with self.lock:
            if self.model is None or (self.path and self.path != path):
                from pywhispercpp.model import Model
                if not path.is_file():
                    raise FileNotFoundError(path)
                self.model = Model(str(path), language=language, print_progress=False,
                                   print_realtime=False, no_context=True)
                self.path = path
            segments = self.model.transcribe(samples, language=language, initial_prompt=words[:800])
            return " ".join(s.text.strip() for s in segments if s.text.strip())

    def run(self, recording, options=None):
        """The UI uses process(). Retain this raw speech probe for diagnostics."""
        text, _, status = self.transcript(recording, options or {})
        return text, status

    def transcript(self, recording, options):
        status = "On device"
        auto, words = options.get("auto", False), options.get("words", "")
        provider = options.get("provider", "local")
        backend = recording.live
        if not backend:
            if provider == "gemini":
                backend = gemini
            elif provider == "antigravity":
                backend = recording.prepared
        if backend:
            try:
                text, raw = backend.dictate(None if recording.live else engine.wav_bytes(recording.pcm),
                                            "auto" if auto else "en",
                                            options.get("clean", True) and not options.get("editing"),
                                            words)
                return text, raw, ("Gemini Live" if recording.live else
                                   "Antigravity" if provider == "antigravity" else "Gemini API")
            except (gemini_live.LiveError, gemini.GeminiError, antigravity_acp.AntigravityError) as exc:
                status = f"{exc} Used on-device transcription."
        text = self.local(recording.pcm, auto, words)
        return text, text, status

    def process(self, recording, options, style, draft="", recent=""):
        text, raw, status = self.transcript(recording, options)
        if not raw.strip():
            return "", "", "No speech detected", False
        words = options["words"]
        follow = bool(not draft and recent and engine.follow_up(raw))
        if draft or follow:
            if recording:
                recording.close_editor()
            return engine.voice_revision(draft or recent, raw, words), raw, status, follow
        if not options["clean"]:
            return raw, raw, status, False
        local = status == "On device" or status.endswith("on-device transcription.")
        try:
            if status == "Gemini Live" and quick_light(style, options):
                return writing.apply_emojis(text, "Light"), raw, status, False
            if local and not models.ready() and not writing.guidance(style):
                return writing.apply_emojis(text, style["emojis"]), raw, status, False
            if options.get("on_style") and (local or writing.guidance(style)):
                options["on_style"]()
            text = engine.apply_style(text, style, words, local_cleanup=local,
                                      editor=recording.editor if recording else None)
        except engine.EngineError as exc:
            text = writing.apply_emojis(text, style["emojis"])
            status = f"{status} · {exc}"
        if not text:
            raise engine.EngineError("The writing style left no text.")
        return text, raw, status, False
