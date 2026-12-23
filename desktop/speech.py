"""Shared microphone pipeline. Audio stays in memory, even on cloud fallback."""
from queue import SimpleQueue
import time

import numpy as np
import sounddevice as sd
import soxr

import gemini_live
import updates

MODEL = updates.ROOT / "desktop/ggml-base.en.bin"
LIMIT = 120
HOLD = .32


class Gesture:
    def __init__(self):
        self.down = None

    def press(self, recording):
        if self.down is None:
            self.down = time.monotonic()
            return "stop" if recording else "start"

    def release(self):
        start, self.down = self.down, None
        return start is not None and time.monotonic() - start >= HOLD


class Recording:
    def __init__(self, settings):
        self.queue = SimpleQueue()
        self.pcm = bytearray()
        self.live = None
        self.peak = 0.
        self.stream = sd.RawInputStream(channels=1, dtype="int16", callback=self.capture)
        try:
            self.converter = soxr.ResampleStream(self.stream.samplerate, 16000, 1, dtype="int16")
            self.stream.start()
            if settings:
                # Processing controls are locked until this recording finishes.
                self.live = gemini_live.LiveSession(settings, False, selected=lambda: True)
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
        if self.live:
            self.live.feed(self.pcm, final=final)
        return min(1., (level / 4500) ** .65)

    def stop(self, cancel=False):
        self.stream.close()
        if not cancel:
            self.drain()
        if cancel or self.peak < 60 or len(self.pcm) < 15000:
            if self.live:
                self.live.cancel()
            return False
        self.drain(final=True)
        return True


class Transcriber:
    model = None

    def run(self, recording):
        status = "On device"
        if recording.live:
            try:
                return recording.live.dictate()[0], "Gemini Live"
            except gemini_live.LiveError as exc:
                status = f"{exc} Used on-device transcription."
        if self.model is None:
            from pywhispercpp.model import Model
            if not MODEL.is_file():
                raise FileNotFoundError(MODEL)
            self.model = Model(str(MODEL), language="en", print_progress=False,
                               print_realtime=False, no_context=True)
        samples = np.frombuffer(recording.pcm, np.int16).astype(np.float32) / 32768
        if samples.size < 16000:
            samples = np.pad(samples, (0, 16000 - samples.size))
        segments = (s.text.strip() for s in self.model.transcribe(samples))
        text = " ".join(part for part in segments if part)
        return text, status
