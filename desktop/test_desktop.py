"""Headless desktop checks. No real mic, shortcuts, clipboard or cloud account."""
import os
import tempfile
import unittest
from unittest.mock import Mock, patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from desktop import app, speech


class SpeechTests(unittest.TestCase):
    def test_hold_and_repeat(self):
        gesture = speech.Gesture()
        with patch("time.monotonic", side_effect=[1, 1.4]):
            self.assertEqual(gesture.press(False), "start")
            self.assertIsNone(gesture.press(True))
            self.assertTrue(gesture.release())
            self.assertFalse(gesture.release())

    def test_tap_to_toggle(self):
        gesture = speech.Gesture()
        with patch("time.monotonic", side_effect=[1, 1.1, 3, 3.08]):
            self.assertEqual(gesture.press(False), "start")
            self.assertFalse(gesture.release())
            self.assertEqual(gesture.press(True), "stop")
            self.assertFalse(gesture.release())

    def test_audio(self):
        with patch.object(speech.sd, "RawInputStream") as stream:
            stream.return_value.samplerate = 48000
            rec = speech.Recording(None)
            rec.capture(b"\x00\x08" * 48000, 48000, None, None)
            self.assertGreater(rec.drain(), .3)
            self.assertTrue(rec.stop())
            self.assertEqual(len(rec.pcm), 32000)
            stream.return_value.close.assert_called_once()

    def test_cancel_and_silence(self):
        with patch.object(speech.sd, "RawInputStream") as stream, \
                patch.object(speech.gemini_live, "LiveSession") as session:
            stream.return_value.samplerate = 44100
            rec = speech.Recording({"live_project": "test-only"})
            rec.capture(bytes(44100), 22050, None, None)
            self.assertFalse(rec.stop())
            session.return_value.cancel.assert_called_once()
            rec = speech.Recording(None)
            rec.capture(b"\x00\x08" * 44100, 44100, None, None)
            self.assertFalse(rec.stop(True))

    def test_local_segment_spacing(self):
        rec = Mock(pcm=bytes(32000), live=None)
        worker = speech.Transcriber()
        worker.model = Mock()
        worker.model.transcribe.return_value = [
            Mock(text=" The dog."), Mock(text="Please "), Mock(text=" "), Mock(text=" come here.")
        ]
        self.assertEqual(worker.run(rec), ("The dog. Please come here.", "On device"))

    def test_live_fallback(self):
        rec = Mock(pcm=bytes(32000))
        rec.live.dictate.side_effect = speech.gemini_live.LiveError("Offline.")
        worker = speech.Transcriber()
        worker.model = Mock()
        worker.model.transcribe.return_value = [Mock(text="Hello")]
        text, status = worker.run(rec)
        self.assertEqual(text, "Hello")
        self.assertIn("on-device", status)


class WindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gui = app.QApplication.instance() or app.QApplication([])

    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        settings = app.QSettings(directory + "/test.ini", app.QSettings.IniFormat)
        self.enterContext(patch.object(app, "QSettings", return_value=settings))
        self.native = self.enterContext(patch.object(app.native, "register")).return_value
        self.window = app.Cadence()
        self.addCleanup(self.window.shutdown)

    def test_shortcut_change_conflict_and_disable(self):
        self.window.select_key("Ctrl+Shift+D")
        self.window.change_key()
        self.assertEqual(self.window.settings.value("hotkey"), "Ctrl+Shift+D")
        self.native.bind.return_value = False
        self.window.select_key("F7")
        self.window.change_key()
        self.assertEqual(self.window.active_key, "Ctrl+Shift+D")
        self.assertIn("unavailable", self.window.hint.text())
        self.native.bind.return_value = True
        self.window.select_key("Off")
        self.window.change_key()
        self.assertEqual(self.window.settings.value("hotkey"), "Off")

    def test_no_restart_mid_turn_or_draft(self):
        self.window.busy = True
        self.window.apply_when_idle()
        self.assertFalse(self.window.relaunch)
        self.window.busy = False
        self.window.draft.setPlainText("Unsaved")
        self.window.apply_when_idle()
        self.assertFalse(self.window.relaunch)

    def test_staged_update_manual_restart(self):
        self.window.show()
        with patch.object(app.QApplication, "quit") as quit_app:
            self.window.update_complete("Ready to update")
            self.window.reset_check()
            self.assertEqual(self.window.check.text(), "Restart to update")
            self.window.draft.setPlainText("Unsaved")
            self.window.check.click()
            quit_app.assert_not_called()
            self.window.draft.clear()
            self.window.check.click()
            quit_app.assert_called_once()

    def test_default_and_overlay(self):
        self.assertEqual(self.window.provider.currentIndex(), 0)
        with patch.object(speech, "Recording") as mic:
            mic.return_value.stop.return_value = False
            mic.return_value.live = None
            mic.return_value.drain.return_value = .8
            self.window.button.click()
            self.window.tick()
            self.assertTrue(self.window.overlay.isVisible())
            self.assertEqual(self.window.overlay.value, .8)
            self.assertFalse(self.window.provider.isEnabled())
            self.window.cancel.click()
            self.assertFalse(self.window.overlay.isVisible())
            self.assertTrue(self.window.provider.isEnabled())
            mic.assert_called_once_with(None)

    def test_changed_destination(self):
        self.window.destination = (400, 111)
        self.native.target.return_value = (400, 112)
        self.window.result("Example", "On device")
        self.native.paste.assert_not_called()
        self.assertEqual(self.window.draft.toPlainText(), "Example")

    def test_paste_same_destination(self):
        self.native.target.return_value = self.window.destination = (400, 111)
        with patch.object(app.QApplication, "clipboard") as clipboard:
            clipboard.return_value.mimeData.return_value = None
            self.window.result("Example", "On device")
            clipboard.return_value.setText.assert_called_once_with("Example")
        self.native.paste.assert_called_once()


if __name__ == "__main__":
    unittest.main()
