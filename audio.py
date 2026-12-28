"""Capture the desktop's selected microphone as mono PCM in memory."""
from array import array
from collections import deque
import math
import gi

gi.require_version("Gst", "1.0")
gi.require_version("GstApp", "1.0")
from gi.repository import Gst, GstApp

from engine import RATE, MAX_SECONDS, EngineError, NoSpeechError, wav_bytes
import media

Gst.init(None)


# Audio time, independent of the driver's buffer size and UI frame rate.
METER_MS = 20
WINDOW = RATE * METER_MS // 1000 * 2


class VoiceMeter:
    def __init__(self):
        self.levels = deque([0] * 101, maxlen=101)
        self.visual = deque([0] * 101, maxlen=101)
        self._recent = deque([0] * 50, maxlen=50)
        self.peak = 0
        self.position = 0

    def measure(self, pcm):
        while self.position + WINDOW <= len(pcm):
            samples = array("h", pcm[self.position:self.position + WINDOW])
            self.position += WINDOW
            rms = math.sqrt(sum(s*s for s in samples) / len(samples))
            self.peak = max(self.peak, rms)
            # Map a 40 dB speech range into the display. Never gate the audio.
            level = math.log10(max(1, rms / 64)) / 2
            self.levels.append(round(min(1, level), 3))

            # Calibrate only the animation. The fixed meter above still controls
            # preview eligibility, and neither meter changes the recorded samples.
            self._recent.append(rms)
            ordered = sorted(self._recent)
            floor = max(40, min(128, ordered[5] * 1.35))
            ceiling = max(floor + 160, ordered[45])
            strength = max(0, (rms - floor) / (ceiling - floor))
            self.visual.append(round(min(1, math.sqrt(strength)), 3))


class Recorder:
    def __init__(self, source="pulsesrc"):
        self.source = source
        self.pipeline = None
        self.media_pipe = None
        self.pcm = bytearray()
        self.meter = VoiceMeter()

    def start(self, on_error, on_end, *, pause_media=False):
        self.pcm.clear()
        self.meter = VoiceMeter()
        try:
            self.pipeline = Gst.parse_launch(
                self.source + " ! audioconvert ! audioresample ! "
                f"audio/x-raw,rate={RATE},channels=1,format=S16LE ! "
                "appsink name=mic emit-signals=true sync=false")
            self.pipeline.get_by_name("mic").connect("new-sample", self._read)
            bus = self.pipeline.get_bus()
            bus.add_signal_watch()
            bus.connect("message::error", lambda *_: on_error())
            bus.connect("message::eos", lambda *_: on_end())
            if self.pipeline.set_state(Gst.State.PLAYING) == Gst.StateChangeReturn.FAILURE:
                raise EngineError("Microphone unavailable. Check Ubuntu Sound settings.")
        except Exception as exc:
            self.stop()
            raise EngineError("Microphone unavailable. Check Ubuntu Sound settings.") from exc
        if pause_media:
            self.media_pipe = media.begin()

    def _read(self, sink):
        buf = sink.emit("pull-sample").get_buffer()
        data = buf.extract_dup(0, buf.get_size())
        self.pcm.extend(data[:max(0, RATE * 2 * MAX_SECONDS - len(self.pcm))])
        self.meter.measure(self.pcm)
        return Gst.FlowReturn.OK

    def stop(self):
        if self.pipeline:
            self.pipeline.get_bus().remove_signal_watch()
            self.pipeline.set_state(Gst.State.NULL)
            self.pipeline = None
        if self.media_pipe is not None:
            self.media_pipe.close(None)
            self.media_pipe = None

    def finish(self, stream=None):
        self.stop()
        try:
            if len(self.pcm) < RATE * 0.5 or self.meter.peak < 55:
                raise NoSpeechError("No speech detected. Check your microphone and try again.")
            if stream is not None:
                stream.feed(self.pcm, final=True)
            return wav_bytes(self.pcm)
        finally:
            self.pcm.clear()
