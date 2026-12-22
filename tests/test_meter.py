from array import array
import unittest

from audio import VoiceMeter, WINDOW


def block(amplitude):
    return (array("h", [amplitude, -amplitude]) * (WINDOW // 4)).tobytes()


class MeterTests(unittest.TestCase):
    def test_volume_pauses_and_clipping(self):
        meter = VoiceMeter()
        pcm = b"".join(map(block, [0, 48, 64, 640, 6400, 24000, 0]))
        meter.measure(pcm)
        self.assertEqual(list(meter.levels)[-7:], [0, 0, 0, .5, 1, 1, 0])
        self.assertEqual(meter.peak, 24000)

    def test_quiet_speech_lights_up_without_changing_preview_threshold(self):
        meter = VoiceMeter()
        meter.measure(block(20) * 50 + block(80) * 10 + block(0))
        self.assertLess(max(meter.levels), .12)
        self.assertGreaterEqual(meter.visual[-2], .5)
        self.assertEqual(meter.visual[-1], 0)
        self.assertEqual(meter.peak, 80)

    def test_visual_range_recovers_after_a_loud_sound(self):
        meter = VoiceMeter()
        meter.measure(block(18000) * 20 + block(90) * 55)
        self.assertEqual(meter.visual[-1], 0)
        meter.measure(block(18000) * 20 + block(90) * 55 + block(300))
        self.assertGreater(meter.visual[-1], .8)

    def test_window_timing_independent_of_driver_packets(self):
        pcm = block(640) + block(0) + block(3200)
        meter = VoiceMeter()
        for n in range(0, len(pcm), 94):
            meter.measure(pcm[:n])
            self.assertEqual(meter.position, n // WINDOW * WINDOW)
        meter.measure(pcm)
        self.assertEqual(list(meter.levels)[-3:], [.5, 0, .849])
        meter.measure(pcm + block(0) * 101)
        self.assertEqual(list(meter.levels), [0] * 101)
