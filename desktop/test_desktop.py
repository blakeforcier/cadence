"""Headless desktop checks. No real mic, shortcuts, clipboard or cloud account."""
import os
import tempfile
import unittest
from unittest.mock import Mock, patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from desktop import app, speech, integration
import writing
import editor_server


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

    def test_english_stays_on_fast_model(self):
        worker = speech.Transcriber()
        with patch.object(speech, "MODEL") as english, patch.object(speech.models, "WHISPER") as multi, \
                patch("pywhispercpp.model.Model") as model:
            model.return_value.transcribe.return_value = []
            worker.local(bytes(32000))
            self.assertIs(worker.path, english)
            self.assertEqual(model.call_args.kwargs["language"], "en")
            worker.local(bytes(32000), True)
            self.assertIs(worker.path, multi)
            self.assertEqual(model.call_args.kwargs["language"], "")

    def test_live_fallback(self):
        rec = Mock(pcm=bytes(32000))
        rec.live.dictate.side_effect = speech.gemini_live.LiveError("Offline.")
        worker = speech.Transcriber()
        worker.model = Mock()
        worker.model.transcribe.return_value = [Mock(text="Hello")]
        text, status = worker.run(rec)
        self.assertEqual(text, "Hello")
        self.assertIn("on-device", status)


    def test_live_audio_waits_for_context(self):
        with patch.object(speech.sd, "RawInputStream") as stream, patch.object(speech.gemini_live, "LiveSession") as live:
            stream.return_value.samplerate = 16000
            rec = speech.Recording({"provider": "live", "defer_live": True})
            rec.capture(b"\x00\x08" * 16000, 16000, None, None)
            rec.drain()
            live.return_value.feed.assert_not_called()
            rec.defer_live = False
            self.assertTrue(rec.stop())
            live.return_value.feed.assert_called_once_with(rec.pcm, final=True)

    def test_emoji_clusters_and_fallback(self):
        self.assertEqual(writing.apply_emojis("Hi 👩🏾‍💻 🎉!", "None"), "Hi!")
        worker = speech.Transcriber()
        options = dict(clean=True, words="")
        style = writing.normalize({"emojis": "Light"})
        with patch.object(worker, "transcript", return_value=("Thanks!", "Thanks!", "Gemini API")), \
                patch.object(speech.engine, "revise", side_effect=speech.engine.EngineError("No model")):
            text, raw, status, follow = worker.process(None, options, style)
            self.assertEqual(text, "Thanks! 🙏")
            self.assertEqual(raw, "Thanks!")
            self.assertIn("No model", status)

    def test_quick_light_preserves_live_words_and_raw_transcript(self):
        worker = speech.Transcriber()
        opts = dict(provider="live", clean=True, words="", fast_light=True)
        style = writing.normalize({"emojis": "Light"})
        with patch.object(speech.engine, "revise") as revise, patch.object(speech.engine, "wav_bytes") as wav:
            for message, expected in (("Thanks!", "Thanks! 🙏"), ("Meet at 3.", "Meet at 3."),
                                      ("Thanks for the hospital update.", "Thanks for the hospital update."),
                                      ("Thanks! 🚀", "Thanks! 🚀")):
                rec = Mock(editor=None)
                rec.live.dictate.return_value = message, message
                self.assertEqual(worker.process(rec, opts, style), (expected, message, "Gemini Live", False))
            revise.assert_not_called()
            wav.assert_not_called()

    def test_quick_light_respects_rewrites_and_local_fallback(self):
        worker = speech.Transcriber()
        opts = dict(provider="live", clean=True, words="", fast_light=True)
        light = writing.normalize({"emojis": "Light"})
        for style, enabled, status in ((dict(light, note="Keep my abbreviations"), True, "Gemini Live"),
                                       (dict(light, tone="Personal"), True, "Gemini Live"),
                                       (dict(light, emojis="Moderate"), True, "Gemini Live"),
                                       (light, False, "Gemini Live"),
                                       (light, True, "Offline. Used on-device transcription.")):
            with self.subTest(style=style, status=status), \
                    patch.object(worker, "transcript", return_value=("Hi", "Hi", status)), \
                    patch.object(speech.engine, "revise", return_value="Hello!") as revise:
                worker.process(None, dict(opts, fast_light=enabled), style)
                revise.assert_called_once()

    def test_editor_preparation_respects_context_and_style_changes(self):
        rec = speech.Recording.__new__(speech.Recording)
        rec.editor, rec.live, rec.peak, rec.defer_live = None, Mock(), 100, True
        opts = dict(provider="live", clean=True, words="", fast_light=True)
        style = writing.normalize({"tone": "Formal", "emojis": "Light"})
        with patch.object(editor_server, "PreparedEditor") as editor, patch.object(speech.models, "ready", return_value=True):
            rec.prepare_style(opts, style)
            editor.assert_not_called()
            rec.defer_live = False
            rec.prepare_style(opts, style)
            rec.prepare_style(opts, style)
            editor.assert_called_once()
            self.assertIn(writing.TONES["Formal"].encode(), editor.call_args.args[0])
            rec.prepare_style(opts, dict(style, tone="As spoken"))
            editor.return_value.cancel.assert_called_once()
            self.assertIsNone(rec.editor)

    def test_prepared_editor_uses_final_prompt_and_releases_lock(self):
        from contextlib import contextmanager
        from threading import Event
        warmed = Event()
        def request(prompt, warm=False):
            if warm:
                warmed.set()
            else:
                return prompt.decode()
        @contextmanager
        def server(prepared=None):
            yield request
        with patch.object(editor_server, "_server", server):
            editor = editor_server.PreparedEditor(b"Instructions")
            self.addCleanup(editor.cancel)
            self.assertTrue(warmed.wait(2))
            self.assertEqual(editor.complete(b"Updated instructions and transcript"), "Updated instructions and transcript")
            self.assertTrue(editor_server._lock.acquire(timeout=2))
            editor_server._lock.release()
            warmed.clear()
            editor = editor_server.PreparedEditor(b"Instructions")
            self.assertTrue(warmed.wait(2))
            editor.cancel()
            self.assertIsNone(editor.result.result(timeout=2))
            self.assertTrue(editor_server._lock.acquire(timeout=2))
            editor_server._lock.release()

    def test_mac_live_rewrite_uses_prepared_editor_and_final_tone(self):
        rec = speech.Recording.__new__(speech.Recording)
        rec.live, rec.editor, rec.peak, rec.defer_live = Mock(), None, 100, False
        rec.live.dictate.return_value = ("See you soon.", "See you soon.")
        options = dict(provider="live", words="", clean=True, fast_light=True)
        style = writing.normalize({"tone": "Formal"})
        with patch("sys.platform", "darwin"), patch.object(speech.models, "ready", return_value=True), \
                patch.object(editor_server, "PreparedEditor") as prepare, patch.object(editor_server, "complete") as cold:
            rec.prepare_style(options, style)
            editor = prepare.return_value
            editor.complete.return_value = "See you soon!"
            result = speech.Transcriber().process(rec, options, dict(style, tone="Personal"))
            self.assertEqual(result, ("See you soon!", "See you soon.", "Gemini Live", False))
            self.assertIn(writing.TONES["Personal"].encode(), editor.complete.call_args.args[0])
            cold.assert_not_called()
            rec.close_editor()
            editor.cancel.assert_called_once()

    def test_cancel_while_rewriting_reports_cancellation(self):
        from contextlib import contextmanager
        def request(prompt, warm=False):
            if not warm:
                editor.cancel()
                raise OSError("Editor stopped")
        @contextmanager
        def server(prepared=None):
            yield request
        with patch.object(editor_server, "_server", server):
            editor = editor_server.PreparedEditor(b"Prefix")
            with self.assertRaisesRegex(speech.engine.EngineError, "canceled"):
                editor.complete(b"Final prompt")

    def test_warmup_failure_uses_normal_editor(self):
        with patch.object(editor_server, "_server", side_effect=OSError), \
                patch.object(editor_server, "complete", return_value="Edited") as fallback:
            editor = editor_server.PreparedEditor(b"Prefix")
            self.assertEqual(editor.complete(b"Final prompt"), "Edited")
            fallback.assert_called_once_with(b"Final prompt")

    def test_voice_selection_and_follow_up(self):
        worker = speech.Transcriber()
        with patch.object(worker, "transcript", return_value=("Change blue to green.", "Change blue to green.", "On device")):
            opts = dict(clean=True, words="")
            style = writing.normalize({})
            for args in ({"draft":"blue car"}, {"recent":"blue car"}):
                text, raw, status, follow = worker.process(None, opts, style, **args)
                self.assertEqual(text, "green car")
                self.assertEqual(follow, "recent" in args)

    def test_cancel_during_media_pause(self):
        from threading import Event
        ready, resumed = Event(), Event()
        with patch.object(integration, "bridge") as service:
            service.pause.side_effect = lambda: ready.wait(2)
            service.resume.side_effect = lambda _: resumed.set()
            media = integration.Media()
            media.finish()
            ready.set()
            self.assertTrue(resumed.wait(2))
            service.resume.assert_called_once_with(True)


class MacLoginTests(unittest.TestCase):
    def test_login_launch_only(self):
        import plistlib
        from pathlib import Path
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        bundle = home / "Cadence.app"
        executable = bundle / "Contents/MacOS/Cadence"
        executable.parent.mkdir(parents=True)
        executable.touch()
        foundation = Mock()
        args = foundation.NSProcessInfo.processInfo.return_value.arguments
        with patch("sys.platform", "darwin"), patch("pathlib.Path.home", return_value=home), \
                patch("updates.ROOT", bundle / "Contents/Resources/app"), \
                patch.dict("sys.modules", Foundation=foundation):
            self.assertFalse(integration.login_item())
            self.assertTrue(integration.login_item(True))
            path = next((home / "Library/LaunchAgents").glob("*.plist"))
            item = plistlib.loads(path.read_bytes())
            self.assertEqual(item["ProgramArguments"], ["/usr/bin/open", "-g", str(bundle), "--args", "--tray"])
            args.return_value = [str(executable), "--tray"]
            self.assertTrue(integration.tray_launch())
            args.return_value = [str(executable)]
            self.assertFalse(integration.tray_launch())
            item["ProgramArguments"] = item["ProgramArguments"][:-2]
            path.write_bytes(plistlib.dumps(item))
            self.assertTrue(integration.login_item())
            self.assertFalse(integration.login_item(False))


class RightAltTests(unittest.TestCase):
    def test_only_standalone_right_alt_and_one_press_per_hold(self):
        pressed, released, api = Mock(), Mock(), Mock()
        hook = app.native.RightAlt(pressed, released)
        api.GetAsyncKeyState.return_value = 0
        for key in (0xA4, 0x12, 0x41):
            self.assertFalse(hook.consume(key, False, api))
            self.assertFalse(hook.consume(key, True, api))
        api.GetAsyncKeyState.side_effect = lambda k: 0x8000 if k == 17 else 0
        self.assertFalse(hook.consume(0xA5, False, api))
        self.assertFalse(hook.consume(0xA5, True, api))
        pressed.emit.assert_not_called()
        api.GetAsyncKeyState.side_effect = None
        self.assertTrue(hook.consume(0xA5, False, api))
        self.assertTrue(hook.consume(0xA5, False, api))
        self.assertTrue(hook.consume(0xA5, True, api))
        self.assertFalse(hook.consume(0xA5, True, api))
        pressed.emit.assert_called_once()
        released.emit.assert_called_once()


class WindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gui = app.QApplication.instance() or app.QApplication([])

    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        settings = app.QSettings(directory + "/test.ini", app.QSettings.IniFormat)
        self.enterContext(patch.object(app, "QSettings", return_value=settings))
        self.native = self.enterContext(patch.object(app.native, "register")).return_value
        self.enterContext(patch.object(integration, "bridge", None))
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

    def test_capture_keys_then_apply(self):
        from PySide6.QtGui import QKeyEvent
        from PySide6.QtCore import Qt, QEvent
        w = self.window
        for system, code, mods, expected in [
            ("win32", 0xBF, Qt.ControlModifier | Qt.AltModifier | Qt.ShiftModifier, "Ctrl+Alt+Shift+Slash"),
            ("darwin", 44, Qt.ControlModifier | Qt.AltModifier, "Option+Cmd+Slash"),
            ("darwin", 0, Qt.MetaModifier | Qt.ShiftModifier, "Ctrl+Shift+A"),
        ]:
            with patch.object(app.sys, "platform", system):
                before = w.active_key
                w.capture_key.click()
                w.capture_key.event(QKeyEvent(QEvent.KeyPress, Qt.Key_Control, mods, 0, 0, 0))
                self.assertTrue(w.capture_key.isChecked())
                w.capture_key.event(QKeyEvent(QEvent.KeyPress, Qt.Key_Slash, mods, 0, code, 0))
                self.assertEqual(w.key.currentText(), expected)
                self.assertEqual(w.active_key, before)
                w.apply_key.click()
                self.assertEqual(w.settings.value("hotkey"), expected)

    def test_manual_shortcut_and_conflict(self):
        w = self.window
        expected = "Ctrl+Shift+F16"
        w.key.setCurrentText("shift + ctrl + f16")
        w.change_key()
        self.assertEqual(w.active_key, expected)
        self.native.bind.return_value = False
        w.key.setCurrentText("Alt+Home")
        w.change_key()
        self.assertEqual(w.key.currentText(), expected)
        self.assertIn("unavailable", w.hint.text())
        self.assertEqual(w.settings.value("hotkey"), expected)
        calls = self.native.bind.call_count
        w.key.setCurrentText("Ctrl+Ctrl+X")
        w.change_key()
        self.assertEqual(self.native.bind.call_count, calls)

    def test_mac_right_option_capture_and_gestures(self):
        from PySide6.QtGui import QKeyEvent
        from PySide6.QtCore import Qt, QEvent
        w = self.window
        with patch.object(app.sys, "platform", "darwin"):
            w.capture_key.click()
            for code in (58, 61):
                for phase in (QEvent.KeyPress, QEvent.KeyRelease):
                    w.capture_key.event(QKeyEvent(phase, Qt.Key_Alt, Qt.NoModifier, 0, code, 0))
                self.assertEqual(w.capture_key.isChecked(), code == 58)
            w.apply_key.click()
            self.assertEqual(w.active_key, "Right Option")
        cg = Mock(kCGEventFlagMaskAlternate=1 << 19)
        right = app.native.RightOption(cg, w.pressed, w.released)
        self.addCleanup(right.stop)
        self.native.target.return_value = None
        def sample(flags):
            cg.CGEventSourceFlagsState.return_value = flags
            right.poll()
            self.gui.processEvents()
        cg.CGEventSourceFlagsState.return_value = 0x40
        right.start()
        with patch.object(speech, "Recording") as mic:
            mic.return_value.stop.return_value = False
            for flags in (0x40, 0, 0x20, 0, 0x40 | (1 << 20), 0x40, 0):
                sample(flags)
            mic.assert_not_called()
            w.options.gesture.setCurrentIndex(1)
            sample(0x40)
            sample(0x40)
            sample(0)
            self.assertTrue(w.recording)
            sample(0x40)
            sample(0)
            self.assertIsNone(w.recording)
            mic.assert_called_once()
            w.options.gesture.setCurrentIndex(2)
            cg.CGEventSourceKeyState.return_value = True
            sample(1 << 19)
            self.assertTrue(w.recording)
            sample(0)
            self.assertIsNone(w.recording)
            right.stop()
            self.assertFalse(right.timer.isActive())

    def test_right_alt_capture_and_hold_only(self):
        from PySide6.QtGui import QKeyEvent
        from PySide6.QtCore import Qt, QEvent
        w = self.window
        with patch.object(app.sys, "platform", "win32"):
            w.capture_key.click()
            for scan in (0x38, 0x138):
                for phase in (QEvent.KeyPress, QEvent.KeyRelease):
                    w.capture_key.event(QKeyEvent(phase, Qt.Key_Alt, Qt.NoModifier, scan, 18, 0))
                self.assertEqual(w.capture_key.isChecked(), scan == 0x38)
            self.assertEqual(w.key.currentText(), "Right Alt")
            w.apply_key.click()
            self.assertEqual(w.active_key, "Right Alt")
        w.settings.setValue("holdOnly", True)
        self.native.target.return_value = None
        with patch.object(speech, "Recording") as mic:
            mic.return_value.stop.return_value = False
            w.press()
            self.assertTrue(w.recording)
            w.release()
            self.assertIsNone(w.recording)
            mic.return_value.stop.assert_called_once_with(False)

    def test_editor_tools_and_page_links(self):
        w = self.window
        self.assertFalse(w.tools.isEnabled())
        w.draft.setPlainText("Two words")
        self.assertEqual(w.count.text(), "2 words")
        w.clear.click()
        self.assertFalse(w.draft.toPlainText())
        w.undo.click()
        self.assertEqual(w.draft.toPlainText(), "Two words")
        for button, name in ((w.shortcut_badge, "Shortcuts"), (w.provider_badge, "Processing"),
                             (w.settings_button, "Dictation")):
            button.click()
            self.assertEqual(w.options.nav.currentItem().text(), name)
            w.options.hide()

    def test_shortcut_modes_use_event_times(self):
        w = self.window
        self.native.target.return_value = None
        with patch.object(speech, "Recording") as mic:
            mic.return_value.stop.return_value = False
            for mode, duration, hands_free in ((0, .08, True), (0, .5, False),
                                               (1, 1.2, True), (2, .08, False)):
                w.options.gesture.setCurrentIndex(mode)
                w.press(1.)
                w.release(1. + duration)
                self.assertEqual(bool(w.recording), hands_free)
                if hands_free:
                    w.press(3.)
                    w.release(3.1)
                    self.assertIsNone(w.recording)
        self.assertIn("Release to finish", w.shortcut_badge.text())

    def test_live_caption_grows_then_follows_latest_lines(self):
        w = self.window
        w.options.lines.setCurrentIndex(w.options.lines.findData(4))
        w.turn_data = dict(provider="live")
        o = w.overlay
        o.begin()
        self.addCleanup(o.hide)
        self.assertEqual(o.provider.accessibleName(), "Gemini Live")
        self.assertFalse(o.provider.pixmap().isNull())
        self.assertTrue(o.caption.isHidden())
        def anchor():
            self.gui.processEvents()
            return o.pill.y() + o.base.y(), o.pill.x() + o.base.x() + o.base.width() // 2
        o.display("0:01", .2, "Hello")
        position = anchor()
        short = o.caption.size()
        long = "This is a long sentence with a few more words. " * 30 + "Final words."
        o.display("1:12", .6, long)
        self.assertEqual(anchor(), position)
        self.assertGreater(o.caption.width(), short.width())
        self.assertGreater(o.caption.height(), short.height())
        self.assertLessEqual(o.caption.width(), 474)
        self.assertEqual(o.caption.lines.lineCount() - o.caption.first, 4)
        self.assertTrue(o.caption.lines.text().endswith("Final words."))
        o.display("1:13", .3, "Hello")
        self.assertEqual(o.caption.size(), short)
        o.thinking()
        self.assertTrue(o.caption.isHidden())
        self.assertTrue(o.stop.isHidden())
        self.assertEqual(o.label.text(), "Finalizing…")

    def test_mac_destination_icon_and_missing_app(self):
        from PySide6.QtGui import QImage
        w = self.window
        w.destination = (400, 101)
        w.turn_data = dict(provider="live")
        o = w.overlay
        self.addCleanup(o.hide)
        icon = QImage(32, 32, QImage.Format_ARGB32)
        icon.fill(0xff66aa88)
        with patch("sys.platform", "darwin"), patch.object(integration, "bridge", Mock()) as bridge:
            bridge.window_icon.side_effect = [icon, None]
            o.begin()
            bridge.window_icon.assert_called_once_with(w.destination)
            self.assertFalse(o.destination.isHidden())
            self.assertFalse(o.destination.pixmap().isNull())
            o.begin()
            self.assertTrue(o.destination.isHidden())
            self.assertEqual(o.provider.accessibleName(), "Gemini Live")

    def test_pill_icons_and_menu(self):
        w = self.window
        o = w.overlay
        self.addCleanup(o.hide)
        for key, (name, icon) in o.providers.items():
            w.turn_data = dict(provider=key)
            o.begin()
            self.assertEqual(o.provider.accessibleName(), name)
            self.assertFalse(icon.pixmap(24, 24).isNull())
        o.menu(True)
        self.assertTrue(o.chooser.isVisible())
        for name in writing.TONES:
            self.assertFalse(o.buttons["tone", name].icon().pixmap(18, 18).isNull())
        o.menu(False)
        self.assertFalse(o.chooser.isVisible())

    def test_typing_key_requires_confirmation(self):
        w = self.window
        w.select_key("Space")
        with patch.object(app.QMessageBox, "question", return_value=app.QMessageBox.No):
            w.change_key()
        self.assertEqual(w.active_key, "F10")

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

    def test_shortcut_recording_site_choice_and_cancel(self):
        w = self.window
        self.native.target.return_value = (400, 101)
        w.settings.setValue("remember", True)
        w.settings.setValue("selection", False)
        with patch.object(speech, "Recording") as mic, patch.object(integration, "context") as ctx:
            ctx.return_value = {"app": "chrome.exe", "host": "mail.google.com", "field": "3"}
            mic.return_value.stop.return_value = False
            w.press()
            info = w.capture.result(2)
            w.got_context((w.turn, info))
            ctx.assert_called_once_with((400, 101), True, False)
            w.overlay.menu(True)
            w.overlay.buttons["tone", "Casual"].click()
            w.choose("emojis", "Light")
            w.overlay.done.click()
            w.escape_turn()
            mic.return_value.stop.assert_called_once_with(True)
            rules = integration.rules(w.settings)
            self.assertEqual(writing.resolve(rules, "chrome.exe", "mail.google.com")["tone"], "Casual")
            self.assertEqual(writing.resolve(rules, "chrome.exe", "messages.google.com")["tone"], "As spoken")
            self.assertEqual(w.options.emojis.currentText(), "Light")

    def test_remember_pair_for_next_app_and_revert(self):
        w = self.window
        rules = integration.rules(w.settings)
        rules["app_styles"]["notes.exe"] = dict(tone="Formal", emojis="None", note="Keep names")
        integration.save(w.settings, rules)
        self.native.target.return_value = (400, 101)
        with patch.object(speech, "Recording") as mic, patch.object(integration, "context") as ctx:
            mic.return_value.stop.return_value = False
            w.toggle()
            o = w.overlay
            o.menu(True)
            o.buttons["tone", "Personal"].click()
            o.buttons["emojis", "Light"].click()
            self.assertTrue(o.chooser.isVisible())
            self.assertFalse(w.settings.contains("carriedStyle"))
            o.memory.click()
            self.assertTrue(w.options.across.isChecked())
            self.assertEqual(w.settings.value("carriedStyle"), {"tone":"Personal", "emojis":"Light"})
            o.done.click()
            self.assertIsNotNone(w.recording)
            w.stop(True)
            ctx.return_value = {"app": "notes.exe", "field": "3"}
            w.toggle(True)
            w.got_context((w.turn, w.capture.result(2)))
            self.assertEqual(w.style, dict(tone="Personal", emojis="Light", note="Keep names"))
            self.assertTrue(o.memory.isChecked())
            o.menu(True)
            o.buttons["emojis", "Moderate"].click()
            self.assertEqual(w.settings.value("carriedStyle"), {"tone":"Personal", "emojis":"Moderate"})
            o.memory.click()
            self.assertFalse(w.settings.contains("carriedStyle"))
            self.assertEqual(w.style["emojis"], "Moderate")
            w.stop(True)
            w.toggle(True)
            w.got_context((w.turn, w.capture.result(2)))
            self.assertEqual(w.style, rules["app_styles"]["notes.exe"])
            self.assertEqual(integration.rules(w.settings), rules)
            w.stop(True)

    def test_queued_prompt_uses_remembered_pair_and_destination_note(self):
        w = self.window
        w.options.across.setChecked(True)
        w.settings.setValue("carriedStyle", dict(tone="Concise", emojis="Light"))
        rules = integration.rules(w.settings)
        rules["style"] = dict(tone="Formal", emojis="None", note="Preserve initials")
        integration.save(w.settings, rules)
        with patch.object(speech, "Recording") as mic, patch("desktop.turns.worker"), \
                patch.object(w.model, "transcript", return_value=("Thanks!", "Thanks!", "Gemini Live")), \
                patch.object(speech.engine, "apply_style", return_value="Thanks!") as apply:
            mic.return_value.live = None
            mic.return_value.stop.return_value = True
            w.toggle()
            w.stop()
            w.settings.setValue("carriedStyle", dict(tone="Casual", emojis="None"))
            w.process_turn(w.jobs[0])
            self.assertEqual(apply.call_args.args[1],
                             dict(tone="Concise", emojis="Light", note="Preserve initials"))

    def test_memory_settings_are_exclusive(self):
        opts = self.window.options
        opts.remember.click()
        opts.tone.setCurrentText("Professional")
        opts.emojis.setCurrentText("None")
        opts.across.click()
        self.assertEqual(opts.store.value("carriedStyle"), dict(tone="Professional", emojis="None"))
        self.assertFalse(opts.remember.isChecked())
        self.assertFalse(self.window.pref("remember", False))
        opts.remember.click()
        self.assertFalse(opts.across.isChecked())
        self.assertFalse(opts.store.contains("carriedStyle"))
        self.assertFalse(self.window.pref("rememberAcross", False))

    def test_protected_field_cancels(self):
        w = self.window
        self.native.target.return_value = (100, 42)
        with patch.object(speech, "Recording") as mic, patch.object(integration, "context", return_value={"password": True}):
            mic.return_value.stop.return_value = False
            w.toggle(True)
            w.got_context((w.turn, w.capture.result(2)))
            self.assertIsNone(w.recording)
            self.assertIn("protected", w.status.text())
            self.native.paste.assert_not_called()

    def test_changed_field_or_site_or_selection(self):
        w = self.window
        self.native.target.return_value = w.destination = (400, 111)
        w.info = dict(field="a", host="example.org", selected="hello")
        for change in [{"field":"b"}, {"host":"example.com"}, {"selected":"bye"}, {"password":True}]:
            with patch.object(integration, "context", return_value={**w.info, **change}):
                w.result("Hello!", "On device")
                self.assertTrue(w.review.isVisible())
                w.review_action("discard")
        self.native.paste.assert_not_called()
        self.assertEqual(w.draft.toPlainText(), "")

    def test_review_and_undo_raw(self):
        w = self.window
        w.destination, w.info = (400, 111), {"field": "a"}
        w.raw = "The first and second."
        w.result("First\nSecond", "On device")
        self.native.paste.assert_not_called()
        w.review_action("editor")
        self.assertEqual(w.draft.toPlainText(), "First\nSecond")
        w.draft.undo()
        self.assertEqual(w.draft.toPlainText(), w.raw)
        w.draft.redo()
        self.assertEqual(w.draft.toPlainText(), "First\nSecond")

    def test_replacement_requires_selected_text(self):
        w = self.window
        self.native.target.return_value = w.destination = (400, 111)
        with patch.object(integration, "context", return_value={"field": "a"}), \
                patch.object(app.QApplication, "clipboard") as clip:
            clip.return_value.mimeData.return_value = None
            self.assertFalse(w.insert("Okay", {"field": "a"}, "Hi 👩🏽‍💻"))
            self.native.select_previous.assert_called_once_with(4)
            self.native.paste.assert_not_called()
            clip.return_value.setText.assert_not_called()

    def test_writing_settings(self):
        opts = self.window.options
        opts.tone.setCurrentText("Formal")
        opts.place.setText("https://messages.google.com/web/")
        opts.add_rule()
        opts.tone.setCurrentText("Personal")
        opts.emojis.setCurrentText("Moderate")
        data = integration.rules(opts.store)
        self.assertEqual(writing.resolve(data, "", "messages.google.com")["tone"], "Personal")
        self.assertEqual(writing.resolve(data, "", "mail.google.com")["tone"], "Formal")
        opts.remove_rule()
        self.assertFalse(integration.rules(opts.store)["site_styles"])

    def test_two_hotkey_turns_keep_separate_destinations(self):
        w = self.window
        with patch.object(speech, "Recording") as mic, patch("desktop.turns.worker"), \
                patch.object(integration, "context", return_value={"field":"a"}), \
                patch.object(w, "insert", side_effect=lambda *_: seen.append(w.destination) or True):
            mic.return_value.stop.return_value = True
            seen = []
            first, second = (40, 101), (40, 102)
            self.native.target.return_value = first
            w.toggle(True)
            w.stop()
            self.native.target.return_value = second
            w.toggle(True)
            result = dict(text="one", raw="one", status="On device", previous="", info={"field":"a"})
            w.deliver(result)
            self.assertTrue(w.recording)
            self.assertFalse(seen)
            w.stop()
            w.deliver(dict(result, text="two"))
            self.assertEqual(seen, [first, second])
            self.assertFalse(w.jobs)
            self.assertFalse(w.busy)

    def routed_turn(self, mode, origin, end, *, last=None):
        w = self.window
        w.options.destination.setCurrentIndex(w.options.destination.findData(mode))
        self.assertEqual(w.settings.value("destination"), mode)
        first, second = (101, 1001), (102, 1002)
        self.enterContext(patch("desktop.turns.worker"))
        rec = self.enterContext(patch.object(speech, "Recording")).return_value
        rec.stop.return_value = True
        rec.live = None
        self.enterContext(patch.object(integration, "context", side_effect=lambda target, *a, **kw:
                                       dict(origin if target == first else end)))
        process = self.enterContext(patch.object(w.model, "process", return_value=("Hello", "Hello", "Local", False)))
        self.native.target.return_value = first
        w.toggle(True)
        w.got_context((w.turn, w.capture.result(2)))
        self.native.target.return_value = second
        if mode == "follow" and not w.editing:
            w.follow_style(1)
            w.style_read[1].result(2)
            w.follow_style(1.5)
        w.stop()
        if last:
            self.native.target.return_value = last
        job = w.jobs[0]
        data = w.process_turn(job)
        return job, data, process

    def test_follow_uses_stop_site_for_pill_and_final_style(self):
        w = self.window
        rules = integration.rules(w.settings)
        rules["app_styles"]["start.exe"] = dict(tone="Formal", emojis="None")
        message = dict(tone="Personal", emojis="Moderate", note="Friendly")
        rules["site_styles"]["chat.example"] = message
        integration.save(w.settings, rules)
        origin = dict(app="start.exe", field="a", text_field=True, caret=0)
        end = dict(app="chrome.exe", host="chat.example", field="b", text_field=True, caret=5)
        job, data, process = self.routed_turn("follow", origin, end, last=(103, 1003))
        self.assertEqual(w.style, message)
        self.assertEqual(process.call_args.args[2], message)
        self.assertEqual(job.destination, (102, 1002))
        self.assertTrue(data["info"]["pinned"])
        w.deliver(data)
        self.native.paste.assert_not_called()
        self.native.focus.assert_not_called()
        self.assertIsNotNone(w.pending)

    def test_original_window_returns_at_stop_and_rejects_cursor_change(self):
        w = self.window
        origin = dict(app="com.t3tools.T3Code", field="a", text_field=True, caret=0)
        job, data, _ = self.routed_turn("original", origin, {})
        self.assertEqual(job.destination, (101, 1001))
        self.native.focus.assert_called_once_with(job.destination)
        self.native.target.return_value = job.destination
        origin["caret"] = 2
        w.deliver(data)
        self.native.paste.assert_not_called()
        self.assertIn("cursor", w.review.reason.text())

    def test_follow_keeps_edits_with_selected_text(self):
        origin = dict(app="start.exe", field="a", selected="original")
        job, data, process = self.routed_turn("follow", origin, dict(app="chat.exe", selected="unrelated"))
        self.assertEqual(job.destination, (101, 1001))
        self.assertEqual(process.call_args.args[3], "original")
        self.assertTrue(data["edited"])
        self.assertIsNone(job.end_capture)

    def test_follow_rejects_unsupported_stop_field(self):
        info = dict(app="notes.exe", field="a", text_field=True, caret=0)
        for change in ({"app": "Terminal.exe"}, {"password": True}, {"caret": None},
                       {"selected": "other"}, {"unavailable": True}, {"field": ""}):
            self.assertFalse(integration.supports_cursor(dict(info, **change)))
        job, data, _ = self.routed_turn("follow", info, dict(info, password=True))
        self.assertTrue(data["review"])
        self.window.deliver(data)
        self.native.paste.assert_not_called()
        self.assertNotIn("here", self.window.pending)

    def test_insert_here_rechecks_the_field_before_paste(self):
        w = self.window
        w.info = dict(app="notes.exe", field="a")
        w.destination = (400, 111)
        self.native.target.return_value = (401, 222)
        new = dict(app="chat.exe", field="b", caret=3, text_field=True)
        with patch.object(integration, "context", side_effect=[new, dict(new, caret=4)]):
            w.result("Hello", "On device")
            self.assertIn("here", w.pending)
            w.review_action("here")
            self.native.paste.assert_not_called()
            self.assertIn("cursor", w.review.reason.text())

    def test_follow_pastes_once_into_verified_stop_field(self):
        w = self.window
        end = dict(app="com.apple.TextEdit", field="b", caret=3, text_field=True)
        job, data, _ = self.routed_turn("follow", dict(app="start.exe", field="a"), end)
        with patch.object(app.QApplication, "clipboard") as clipboard:
            clipboard.return_value.mimeData.return_value = None
            clipboard.return_value.text.return_value = "Hello"
            w.deliver(data)
            self.assertEqual(w.destination, (102, 1002))
            self.native.paste.assert_called_once()
            self.assertNotIn("pinned", w.recent["info"])

    def test_changed_destination(self):
        self.window.destination = (400, 111)
        self.native.target.return_value = (400, 112)
        self.window.result("Example", "On device")
        self.native.paste.assert_not_called()
        self.assertEqual(self.window.draft.toPlainText(), "Example")

    def test_verified_multiline_fallback(self):
        w = self.window
        self.native.target.return_value = w.destination = (400, 111)
        text = "First paragraph.\nSecond paragraph."
        for app_id in ("chrome.exe", "com.apple.TextEdit"):
            w.info = dict(app=app_id, field="4", text_field=True)
            with patch.object(integration, "context", return_value=dict(w.info)), \
                    patch.object(app.QApplication, "clipboard") as cb:
                cb.return_value.mimeData.return_value = None
                cb.return_value.text.return_value = text.replace("\n", "\r\n") if app_id == "chrome.exe" else text
                w.result(text, "Google authorization failed. Used on-device transcription.")
                cb.return_value.setText.assert_called_once_with(text)
                self.assertFalse(w.review.isVisible())
        self.assertEqual(self.native.paste.call_count, 2)

    def test_paragraphs_review_terminal_or_unverified_destination(self):
        w = self.window
        self.native.target.return_value = w.destination = (400, 111)
        for target in ("WindowsTerminal.exe", "com.apple.Terminal", "cmd.exe", "chrome.exe"):
            w.info = dict(app=target, field="4", text_field=True)
            with patch.object(integration, "context", return_value=dict(w.info, text_field=False)) as read:
                w.result("First\nSecond", "On device")
                self.assertIn("Multiple lines", w.review.reason.text())
                if target != "chrome.exe":
                    read.assert_not_called()
                w.review_action("discard")
        self.native.paste.assert_not_called()

    def test_transient_context_retry_and_wrong_target(self):
        before = dict(app="chrome.exe", host="example.org", field="a")
        for missing in ({"unavailable": True}, dict(before, host=""), dict(before, field="")):
            with patch.object(integration, "context", side_effect=[missing, before]) as read:
                self.assertEqual(integration.recheck((400, 111), before, True), before)
                self.assertEqual(read.call_count, 2)
        for change in ({"password":True}, {"host":"other.test"}, {"field":"b"}, {"selected":"other"}):
            with patch.object(integration, "context", return_value=dict(before, **change)) as read:
                self.assertFalse(integration.matches(before, integration.recheck((400, 111), before, True)))
                self.assertEqual(read.call_count, 1)

    def test_avoid_pasting_stale_clipboard(self):
        w = self.window
        self.native.target.return_value = w.destination = (400, 111)
        w.info = dict(app="chrome.exe", field="4")
        with patch.object(integration, "context", return_value=w.info), \
                patch.object(app.QApplication, "clipboard") as cb:
            cb.return_value.mimeData.return_value = None
            cb.return_value.text.return_value = "old clipboard"
            w.result("new text", "On device")
            self.assertIn("clipboard", w.review.reason.text())
            self.native.paste.assert_not_called()

    def test_t3_refreshes_incomplete_editor_identity(self):
        for name in ("com.t3tools.T3Code", "T3 Code.exe"):
            ready = dict(app=name, field="prompt", text_field=True)
            with patch.object(integration, "context", side_effect=[dict(app=name), ready]):
                found = integration.snapshot((400, 111), False).result(2)
                self.assertEqual(found, ready)
            with patch.object(integration, "context", side_effect=[dict(ready, text_field=False), ready]):
                self.assertEqual(integration.recheck((400, 111), ready, True), ready)
            with patch.object(integration, "context", side_effect=[dict(app=name, field="other"), ready]):
                self.assertTrue(integration.snapshot((400, 111), False).result(2)["unavailable"])

    def test_clipboard_restore_and_new_copy(self):
        from PySide6.QtCore import QMimeData, QUrl
        from PySide6.QtGui import QImage
        w = self.window
        self.native.target.return_value = w.destination = (400, 111)
        for case in ("image", "files", "new_copy", "failed_paste", "cut"):
            with self.subTest(case=case), patch.object(app.QApplication, "clipboard") as get, \
                    patch("desktop.turns.QTimer.singleShot") as timer:
                cb, original = get.return_value, QMimeData()
                cb.mimeData.return_value = original
                pixels = QImage(12, 10, QImage.Format_ARGB32)
                pixels.fill(0xff00ff00)
                urls = [QUrl("file:///test/example.txt")]
                if case in ("files", "cut"):
                    original.setUrls(urls)
                    if case == "cut":
                        original.setData('application/x-qt-windows-mime;value="Preferred DropEffect"',
                                         b"\x02\x00\x00\x00")
                else:
                    original.setImageData(pixels)
                    cb.image.return_value = pixels
                self.native.clipboard_version.return_value = 1
                self.native.paste.return_value = case != "failed_paste"

                def write(text):
                    self.native.clipboard_version.return_value += 1
                    cb.text.return_value = text
                    original.clear()

                cb.setText.side_effect = write
                self.assertEqual(w.insert("first", {}), case not in ("cut", "failed_paste"))
                if case == "cut":
                    cb.setText.assert_not_called()
                    continue
                if case == "image":
                    self.assertTrue(w.insert("second", {}))
                    timer.call_args_list[0].args[1]()
                    cb.setMimeData.assert_not_called()
                if case == "new_copy":
                    # Another app copied the same words with new formatting.
                    self.native.clipboard_version.return_value += 1
                if case != "failed_paste":
                    timer.call_args.args[1]()
                if case == "new_copy":
                    cb.setMimeData.assert_not_called()
                    continue
                cb.setMimeData.assert_called_once()
                saved = cb.setMimeData.call_args.args[0]
                if case == "files":
                    self.assertEqual(saved.urls(), urls)
                else:
                    self.assertEqual(saved.imageData(), pixels)

    def test_cleanup_error_still_needs_review(self):
        w = self.window
        self.native.target.return_value = w.destination = (400, 111)
        w.info = dict(field="4")
        w.result("Example", "On device", "Cleanup failed")
        self.assertEqual(w.review.reason.text(), "Cleanup failed")
        self.native.paste.assert_not_called()

    def test_paste_same_destination(self):
        self.native.target.return_value = self.window.destination = (400, 111)
        with patch.object(app.QApplication, "clipboard") as clipboard:
            clipboard.return_value.mimeData.return_value = None
            clipboard.return_value.text.side_effect = ["Example", "Example"]
            self.window.result("Example", "On device")
            clipboard.return_value.setText.assert_called_once_with("Example")
        self.native.paste.assert_called_once()

    def test_recent_history_drawer(self):
        w = self.window
        self.assertFalse(w.history_card.isVisible())
        self.assertFalse(w.history_clear.isEnabled())
        w.destination = None
        w.result("First dictation", "On device")
        w.result("First dictation", "On device")  # consecutive duplicate collapses
        w.quick = True
        with patch.object(app.QApplication, "clipboard"):
            w.result("Quick note", "On device")
        w.quick = False
        w.result("Voice edit result", "Edited on device", edited=True)
        items = integration.load_history(w.history_file)
        self.assertEqual([i["text"] for i in items], ["Quick note", "First dictation"])
        self.assertEqual([i["kind"] for i in items], ["quick", "dictate"])
        w.history_toggle.setChecked(True)
        self.assertFalse(w.history_card.isHidden())
        self.assertEqual(w.history_count.text(), "Recent (2)")
        self.assertTrue(w.history_clear.isEnabled())
        w.clear_draft()
        w.insert_history("From history")
        self.assertEqual(w.draft.toPlainText(), "From history")
        with patch.object(app.QApplication, "clipboard") as cb:
            w.copy_history("Quick note")
            cb.return_value.setText.assert_called_once_with("Quick note")
        w.clear_history()
        self.assertEqual(integration.load_history(w.history_file), [])
        self.assertFalse(w.history_clear.isEnabled())

    def test_match_app_accent_theming(self):
        w = self.window
        w.options.accent.setCurrentText("Blue")
        self.assertEqual(w.settings.value("accent"), "Blue")
        self.assertIn("#80adf5", self.gui.styleSheet())
        self.assertEqual(w.meter.accent.name(), "#80adf5")
        w.options.match_accent.setChecked(False)
        self.assertEqual(w.settings.value("accent"), "Blue")
        self.assertIn("#54e68e", self.gui.styleSheet())
        self.assertEqual(w.meter.accent.name(), "#54e68e")
        w.options.match_accent.setChecked(True)
        self.assertIn("#80adf5", self.gui.styleSheet())
        self.assertNotIn("outline:1px solid", self.gui.styleSheet())
        self.assertEqual(w.provider_badge.focusPolicy(), app.Qt.TabFocus)
        self.assertEqual(w.capture_key.focusPolicy(), app.Qt.StrongFocus)

    def test_chromium_retry_and_windows_text_field(self):
        for name in ("Antigravity.exe", "ChatGPT.exe", "chrome.exe"):
            ready = dict(app=name, field="composer", text_field=True)
            with patch.object(integration, "context", side_effect=[dict(app=name), ready]):
                self.assertEqual(integration.snapshot((400, 111), False).result(2), ready)
            with patch.object(integration, "context", side_effect=[dict(ready, text_field=False), ready]):
                self.assertEqual(integration.recheck((400, 111), ready, True), ready)

        if os.name == "nt":
            from desktop import windows_bridge as wb

            class FakeCom:
                def __init__(self, ctype, patterns=None, readonly=None):
                    self.ctype = ctype
                    self.patterns = set(patterns or ())
                    self.readonly = readonly

                def get(self, obj, slot, *args, kind=None):
                    if obj == "el" and slot == 21:
                        return self.ctype
                    if obj == "el" and slot == 16:
                        pid = args[0].value
                        if pid in self.patterns:
                            return f"pat-{pid}"
                        raise OSError("missing pattern")
                    if obj == "pat-10002" and slot == 5:
                        return 1 if self.readonly else 0
                    raise OSError("unexpected")

            self.assertTrue(wb._is_text_field(FakeCom(50004), "el"))
            self.assertFalse(wb._is_text_field(FakeCom(50004, {10002}, readonly=True), "el"))
            self.assertTrue(wb._is_text_field(FakeCom(50003, {10002, 10014}, readonly=False), "el"))
            self.assertFalse(wb._is_text_field(FakeCom(50003, {10002}, readonly=False), "el"))
            self.assertFalse(wb._is_text_field(FakeCom(50030, {10014}), "el"))
            self.assertTrue(wb._is_text_field(FakeCom(50030, {10032}), "el"))
            self.assertTrue(wb._is_text_field(FakeCom(50026, {10002, 10014}, readonly=False), "el"))

    @unittest.skipUnless(os.name == "nt", "Windows named pipe test")
    def test_windows_unreal_assistant_named_pipe(self):
        import ctypes as c
        from threading import Event, Thread
        from desktop import windows_bridge as wb

        pid = os.getpid()
        pipe_name = rf"\\.\pipe\cadence-assistant-{pid}"
        token = b"0123456789ABCDEF0123456789ABCDEF"
        ready = Event()
        k32 = c.WinDLL("kernel32", use_last_error=True)
        k32.CreateNamedPipeW.restype = c.c_void_p

        def serve(payload):
            h = k32.CreateNamedPipeW(
                c.c_wchar_p(pipe_name), 0x2, 0x4 | 0x2 | 0x0 | 0x8, 1, 64, 0, 0, None
            )
            ready.set()
            try:
                if k32.ConnectNamedPipe(c.c_void_p(h), None) or c.get_last_error() == 535:
                    if payload:
                        written = c.c_uint32()
                        k32.WriteFile(c.c_void_p(h), payload, len(payload), c.byref(written), None)
                        k32.FlushFileBuffers(c.c_void_p(h))
                    k32.DisconnectNamedPipe(c.c_void_p(h))
            finally:
                k32.CloseHandle(c.c_void_p(h))

        t = Thread(target=serve, args=(token,), daemon=True)
        t.start()
        self.assertTrue(ready.wait(2))
        self.assertEqual(wb._unreal_assistant(pid), token.decode("ascii"))
        t.join(2)

        with patch.object(wb, "_foreground", return_value=True), \
                patch.object(wb, "_app", return_value="UnrealEditor.exe"), \
                patch.object(wb, "_unreal_assistant", return_value=token.decode("ascii")):
            ctx = wb.context((pid, 1234), caret=True)
            self.assertTrue(ctx["text_field"])
            self.assertEqual(ctx["caret"], 0)
            self.assertEqual(ctx["field"], f"unreal:{pid}:{token.decode('ascii')}")

        with patch.object(wb, "_foreground", return_value=True), \
                patch.object(wb, "_app", return_value="UnrealEditor.exe"), \
                patch.object(wb, "_unreal_assistant", return_value=None):
            ctx = wb.context((pid, 1234), caret=True)
            self.assertEqual(ctx["field"], "")
            self.assertFalse(ctx.get("text_field", False))


if __name__ == "__main__":
    unittest.main()
