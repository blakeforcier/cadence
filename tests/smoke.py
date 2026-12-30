"""Run in a private test display with a memory settings backend, never a real mic."""
import os
import subprocess
import tempfile
import time
import unittest
from unittest.mock import Mock, patch
import preferences
import shortcuts
from pathlib import Path

from cadence import Cadence, GLib, Recorder, engine


def wait_for(predicate, timeout=60):
    if predicate():
        return
    loop = GLib.MainLoop()
    deadline = time.monotonic() + timeout
    def check():
        if predicate() or time.monotonic() >= deadline:
            loop.quit()
            return False
        return True
    GLib.timeout_add(15, check)
    loop.run()
    if not predicate():
        raise TimeoutError("Timed out waiting for the app")


class DesktopTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        assert os.environ.get("GSETTINGS_BACKEND") == "memory"
        cls.app = Cadence()
        cls.app.register()
        cls.app.activate()
        cls.win = cls.app.get_active_window()
        wait_for(lambda: cls.win.get_mapped())
        cls.win.settings.update(clean=True, auto=False)

    def setUp(self):
        self.win.buf.set_text("")

    @patch("gemini.keyring")
    @patch("antigravity_acp.check_login")
    @patch("engine.prepare", return_value=None)
    def test_antigravity_dialog(self, prepare, login, keys):
        import antigravity_acp
        w = self.win
        w.provider_badge.emit("clicked")
        dialog = w.settings_window
        login.side_effect = antigravity_acp.AntigravityError("Please sign in")
        dialog.provider_buttons["antigravity"].emit("clicked")
        wait_for(lambda: not dialog.pending)
        self.assertEqual(dialog.message.get_text(), "Please sign in")
        self.assertEqual(w.settings["provider"], "local")
        login.side_effect = None
        dialog.provider_buttons["antigravity"].emit("clicked")
        wait_for(lambda: not dialog.pending)
        self.assertFalse(dialog.provider_buttons["antigravity"].get_sensitive())
        dialog.close()
        try:
            self.assertEqual(preferences.load()["provider"], "antigravity")
            self.assertEqual(w.provider_label.get_text(), "Antigravity")
            with patch("antigravity_acp.dictate", return_value=("Thursday.", "um Thursday")) as api:
                w.recorder = Recorder(f'filesrc location="{os.environ["EDIT_WAV"]}" ! wavparse')
                w.toggle()
                wait_for(lambda: w.phase == "idle")
                self.assertEqual(w.text(), "Thursday.")
                api.assert_called_once()
                keys.assert_not_called()
        finally:
            w.show_processing()
            w.settings_window.provider_buttons["local"].emit("clicked")
            w.settings_window.close()

    @patch("gemini.keyring")
    def test_gemini_dialog(self, keys):
        w = self.win
        w.prefs.emit("clicked")
        w.settings_window.engine_link.emit("clicked")
        self.assertEqual(w.settings_window.stack.get_visible_child_name(), "processing")
        dialog = w.settings_window
        dialog.password.set_text("disposable-test-key")
        dialog.provider_buttons["gemini"].emit("clicked")
        wait_for(lambda: not dialog.pending)
        keys.assert_called_once_with("store", "disposable-test-key")
        self.assertEqual(preferences.load()["provider"], "gemini")
        self.assertEqual(w.provider_label.get_text(), "Gemini API")
        self.assertNotIn("disposable-test-key", preferences.CONFIG.read_text())
        self.assertFalse(dialog.password.get_text())
        self.assertFalse(dialog.provider_buttons["gemini"].get_sensitive())
        dialog.password.set_text("second-test-key")
        self.assertTrue(dialog.provider_buttons["gemini"].get_sensitive())
        dialog.provider_buttons["gemini"].emit("clicked")
        wait_for(lambda: not dialog.pending)
        keys.assert_called_with("store", "second-test-key")
        self.assertFalse(dialog.password.get_text())
        dialog.close()
        self.assertIsNone(w.settings_window)
        try:
            with patch("gemini.dictate", return_value=("Friday.", "um Friday")) as api:
                w.recorder = Recorder(f'filesrc location="{os.environ["EDIT_WAV"]}" ! wavparse')
                w.toggle()
                wait_for(lambda: w.phase == "idle")
                self.assertEqual(w.text(), "Friday.", (w.notice.get_text(), api.call_count, w.phase, w.mode))
                api.assert_called_once()
                w.undo.emit("clicked")
                self.assertEqual(w.text(), "um Friday")
        finally:
            w.show_processing()
            w.settings_window.provider_buttons["local"].emit("clicked")
            w.settings_window.close()
        self.assertEqual(preferences.load()["provider"], "local")
        w.show_processing()
        w.settings_window.remove_btn.emit("clicked")
        wait_for(lambda: not w.settings_window.pending)
        w.settings_window.close()
        keys.assert_called_with("remove")

    def test_dictation_edits_selection(self):
        w = self.win
        w.buf.set_text("Meet on Thursday at noon.")
        w.buf.select_range(w.buf.get_iter_at_offset(8), w.buf.get_iter_at_offset(16))
        w.recorder = Recorder(f'filesrc location="{os.environ["EDIT_WAV"]}" ! wavparse')
        with patch("engine.transcribe", return_value="Change Thursday to Friday."):
            w.toggle()
            wait_for(lambda: w.phase == "idle")
        self.assertEqual(w.text(), "Meet on Friday at noon.")
        w.undo.emit("clicked")
        self.assertEqual(w.text(), "Meet on Thursday at noon.")

    def test_undo_cleanup(self):
        w = self.win
        w.buf.set_text("First.")
        w.mode = "dictate"
        w.done(("Hello!", "um, hello", None), None)
        self.assertEqual(w.text(), "First.\n\nHello!")
        w.undo.emit("clicked")
        self.assertEqual(w.text(), "First.\n\num, hello")

    def test_menu_launches(self):
        command = Mock()
        w = self.win
        w.buf.set_text("Keep my draft")
        command.get_arguments.return_value = ["cadence.py", "--settings"]
        self.app.do_command_line(command)
        self.assertEqual(w.settings_window.stack.get_visible_child_name(), "dictation")
        w.settings_window.close()
        self.assertEqual(w.text(), "Keep my draft")
        w.recorder = Recorder("audiotestsrc wave=silence is-live=true")
        command.get_arguments.return_value = ["cadence.py", "--dictate"]
        self.app.do_command_line(command)
        self.assertEqual(w.phase, "recording")
        self.assertEqual(w.mode, "dictate")
        self.app.do_command_line(command)
        self.assertEqual(w.phase, "recording")
        w.cancel()
        self.assertEqual(w.text(), "Keep my draft")

    def test_live_setup(self):
        import gemini_live
        w = self.win
        with tempfile.TemporaryDirectory() as folder, patch("gemini_live.ADC", Path(folder) / "adc"), \
                patch("gemini_live.authorize", side_effect=lambda _: gemini_live.ADC.touch()), \
                patch("gemini_live.disconnect", side_effect=lambda: gemini_live.ADC.unlink()), \
                patch("gemini_live.verify") as verify:
            w.show_processing()
            dialog = w.settings_window
            dialog.provider_buttons["live"].emit("clicked")
            self.assertTrue(dialog.live_form.get_visible())
            self.assertFalse(dialog.live_use.get_sensitive())
            dialog.live_login.emit("clicked")
            wait_for(lambda: not dialog.pending)
            self.assertTrue(dialog.live_use.get_sensitive())
            self.assertEqual(w.settings["provider"], "local")
            dialog.live_use.emit("clicked")
            verify.assert_not_called()
            dialog.live_project.set_text("cadence-test")
            dialog.region.set_selected(1)
            verify.side_effect = gemini_live.LiveError("No access")
            dialog.live_use.emit("clicked")
            wait_for(lambda: not dialog.pending)
            self.assertEqual(w.settings["provider"], "local")
            self.assertEqual(dialog.message.get_text(), "No access")
            verify.side_effect = None
            dialog.live_use.emit("clicked")
            wait_for(lambda: not dialog.pending)
            verify.assert_called_with("cadence-test", "eu")
            self.assertEqual(preferences.load()["provider"], "live")
            self.assertEqual(preferences.load()["live_region"], "eu")
            self.assertEqual(w.provider_label.get_text(), "Gemini Live")
            self.assertEqual(dialog.demo_tone.get_tooltip_text(), "As spoken")
            self.assertEqual(dialog.demo_caption.get_text(), "0:08")
            self.assertTrue(dialog.demo_icon.get_child().props.file.endswith("gemini-live.svg"))
            dialog.provider_buttons["live"].emit("clicked")
            dialog.live_login.emit("clicked")
            wait_for(lambda: not dialog.pending)
            self.assertEqual(w.settings["provider"], "local")
            dialog.close()

    def test_website_styles(self):
        w = self.win
        w.show_settings("styles")
        page = w.settings_window.styles
        page.add_site.popup()
        panel = page.add_site.get_popover().get_child()
        gmail = panel.get_first_child().get_next_sibling()
        gmail.emit("clicked")
        self.assertEqual(page.site, "mail.google.com")
        page.tone.set_selected(1)
        page.add_site.popup()
        messages = gmail.get_next_sibling()
        messages.emit("clicked")
        page.tone.set_selected(4)
        page.add_site.popup()
        entry = messages.get_next_sibling().get_first_child()
        entry.set_text("https://MAIL.google.com/mail/u/2/?private")
        entry.emit("activate")
        self.assertEqual(page.tone.get_selected(), 1)
        self.assertNotIn("private", preferences.CONFIG.read_text())
        self.assertEqual(preferences.load()["site_styles"]["messages.google.com"]["tone"], "Personal")
        w.settings_window.select("overlay")
        self.assertEqual(w.settings_window.demo_tone.get_tooltip_text(), "Formal")
        self.assertTrue(w.settings_window.demo_tone.get_child().get_first_child().props.file.endswith("tone-formal.svg"))
        w.settings_window.demo_tone.emit("clicked")
        self.assertEqual(w.settings_window.stack.get_visible_child_name(), "styles")
        page.remove.emit("clicked")
        page.scope.set_selected(1)
        self.assertEqual(page.site, "messages.google.com")
        page.remove.emit("clicked")
        self.assertEqual(preferences.load()["site_styles"], {})
        w.settings_window.close()

    def test_writing_styles(self):
        w = self.win
        w.show_settings("styles")
        dialog = w.settings_window
        page = dialog.styles
        page.add.popup()
        self.assertIsNotNone(page.add.get_popover())
        page.add.popdown()
        page.add_app("missing.desktop")
        page.tone.set_selected(4)
        page.emojis.set_selected(3)
        page.note.set_text("Keep it friendly.")
        saved = preferences.load()
        self.assertEqual(saved["style"]["tone"], "As spoken")
        self.assertEqual(saved["app_styles"]["missing.desktop"],
                         {"tone": "Personal", "emojis": "Moderate", "note": "Keep it friendly."})
        with patch("engine.revise", return_value="Thanks! 😊👍🎉") as revise:
            page.try_button.emit("clicked")
            wait_for(lambda: not page.preview_busy)
            self.assertEqual(page.output.get_text(), "Thanks! 😊👍")
            self.assertIn("Keep it friendly.", revise.call_args.kwargs["style_guide"])
        page.scope.set_selected(0)
        self.assertFalse(page.output.get_visible())
        self.assertEqual(page.note.get_text(), "")
        dialog.close()
        w.show_settings("styles")
        page = w.settings_window.styles
        page.scope.set_selected(1)
        self.assertEqual(page.note.get_text(), "Keep it friendly.")
        w.settings_window.select("overlay")
        self.assertEqual(w.settings_window.demo_tone.get_tooltip_text(), "Personal")
        w.settings_window.select("styles")
        page.remove.emit("clicked")
        self.assertEqual(preferences.load()["app_styles"], {})
        self.assertEqual(page.app_id, "")
        w.settings_window.close()

    def test_live_speed_settings(self):
        w = self.win
        w.show_settings("dictation")
        dialog = w.settings_window
        for key in ("prepare_style", "fast_light"):
            switch = dialog.switches[key]
            self.assertTrue(switch.get_active())
            switch.set_active(False)
            self.assertFalse(preferences.load()[key])
            switch.set_active(True)
            self.assertTrue(preferences.load()[key])
        dialog.close()

    def test_cross_app_memory(self):
        w = self.win
        w.show_settings("styles")
        dialog = w.settings_window
        page = dialog.styles
        across = dialog.switches["carried_style"]
        separate = dialog.switches["remember_tones"]
        separate.set_active(True)
        page.add_app("sample.desktop")
        page.tone.set_selected(4)
        page.emojis.set_selected(3)
        page.note.set_text("Keep it friendly.")
        across.set_active(True)
        self.assertFalse(separate.get_active())
        self.assertEqual(preferences.load()["carried_style"], {"tone": "Personal", "emojis": "Moderate"})
        self.assertTrue(preferences.carry({"tone": "Formal", "emojis": "None"}))
        wait_for(lambda: dialog.demo_tone.get_tooltip_text() == "Formal", timeout=3)
        separate.set_active(True)
        self.assertFalse(across.get_active())
        self.assertIsNone(preferences.load()["carried_style"])
        self.assertEqual(preferences.load()["app_styles"]["sample.desktop"],
                         {"tone": "Personal", "emojis": "Moderate", "note": "Keep it friendly."})
        separate.set_active(False)
        page.remove.emit("clicked")
        dialog.close()

    def test_remember_tones(self):
        w = self.win
        w.show_settings("styles")
        dialog = w.settings_window
        page = dialog.styles
        switch = dialog.switches["remember_tones"]
        self.assertFalse(switch.get_active())
        switch.set_active(True)
        self.assertTrue(preferences.remember_choice("chat.desktop", "", "tone", "Personal"))
        wait_for(lambda: ("chat.desktop", "") in page.keys, timeout=3)
        page.scope.set_selected(page.keys.index(("chat.desktop", "")))
        self.assertEqual(page.tone.get_selected_item().get_string(), "Personal")
        switch.set_active(False)
        self.assertFalse(preferences.remember_choice("chat.desktop", "", "tone", "Formal"))
        self.assertEqual(preferences.load()["app_styles"]["chat.desktop"]["tone"], "Personal")
        page.remove.emit("clicked")
        dialog.close()

    def test_settings(self):
        w = self.win
        w.lookup_action("settings").activate(None)
        dialog = w.settings_window
        self.assertEqual(dialog.stack.get_visible_child_name(), "dictation")
        pause = dialog.switches["pause_media"]
        self.assertTrue(pause.get_active())
        pause.set_active(False)
        self.assertFalse(preferences.load()["pause_media"])
        pause.set_active(True)
        self.assertEqual(dialog.destination.get_selected_item().get_string(), "Review on switch")
        for index, value in enumerate(("follow", "original", "review")):
            dialog.destination.set_selected(index)
            self.assertEqual(preferences.load()["destination"], value)
        self.assertIsNone(dialog.mic)
        with patch("preferences.save", side_effect=OSError) as save:
            dialog.switches["clean"].set_active(False)
            save.assert_called_once()
            self.assertTrue(dialog.switches["clean"].get_active())
            self.assertTrue(dialog.message.get_visible())
        self.assertTrue(w.settings["clean"])
        source = Recorder("audiotestsrc wave=sine is-live=true")
        with patch("settings_ui.Recorder", return_value=source):
            dialog.mic_button.emit("clicked")
            wait_for(lambda: any(dialog.wave.levels), timeout=4)
            dialog.select("shortcuts")
            self.assertIsNone(source.pipeline)
            self.assertFalse(source.pcm)
            self.assertFalse(dialog.mic_timer)
            dialog.select("dictation")
            dialog.mic_button.emit("clicked")
            dialog.test_start -= 11
            wait_for(lambda: dialog.mic is None, timeout=2)
            self.assertFalse(source.pcm)
        dialog.select("shortcuts")
        keys = shortcuts.desktop_keys()
        if keys:
            dialog.key_selector.set_selected(1)
            self.assertEqual(keys.get_strv(shortcuts.HOTKEY), ["F7"])
            model = dialog.key_selector.get_model()
            index = next(i for i in range(model.get_n_items()) if model.get_string(i) == "Ctrl+Shift+D")
            dialog.key_selector.set_selected(index)
            self.assertEqual(keys.get_strv(shortcuts.HOTKEY), ["<Control><Shift>d"])
            dialog.key_entry.set_text("Ctrl+Alt+Shift+;")
            with patch.object(shortcuts, "available", return_value=False):
                dialog.apply_custom()
            self.assertEqual(keys.get_strv(shortcuts.HOTKEY), ["<Control><Shift>d"])
            self.assertIn("already", dialog.message.get_text())
            dialog.key_entry.set_text("Ctrl+Alt+Shift+;")
            dialog.apply_custom()
            current = keys.get_strv(shortcuts.HOTKEY)[0]
            self.assertTrue(shortcuts.same_key(current, "<Control><Alt><Shift>semicolon"))
            self.assertTrue(shortcuts.same_key(shortcuts.parse_accelerator(dialog.key_entry.get_text()), current))
            dialog.key_entry.set_text("Space")
            dialog.apply_custom()
            self.assertEqual(keys.get_strv(shortcuts.HOTKEY), [current])
            dialog.key_selector.set_selected(0)
        dialog.switches["quick"].set_active(True)
        self.assertTrue(shortcuts.enabled())
        dialog.switches["quick"].set_active(False)
        dialog.select("overlay")
        self.assertTrue(dialog.swatches["green"].has_css_class("picked"))
        dialog.swatches["mint"].emit("clicked")
        for key in ("border", "preview", "shimmer"):
            dialog.switches[key].set_active(False)
            self.assertFalse(preferences.load()[key])
        self.assertFalse(dialog.demo.has_css_class("edged"))
        self.assertFalse(dialog.demo_pill.has_css_class("lit"))
        self.assertFalse(dialog.demo_text.get_opacity())
        dialog.select("vocabulary")
        dialog.entry.set_text("Ada, Cadence, Ada")
        dialog.entry.emit("activate")
        self.assertEqual(preferences.load()["words"], "Ada, Cadence")
        dialog.words.get_first_child().get_child().emit("clicked")
        self.assertEqual(preferences.load()["words"], "Cadence")
        dialog.entry.set_text("a" * 801)
        dialog.add_btn.emit("clicked")
        self.assertTrue(dialog.message.get_visible())
        self.assertEqual(preferences.load()["words"], "Cadence")
        dialog.close()
        self.assertEqual(preferences.load()["accent"], "mint")
        w.show_settings("overlay")
        dialog = w.settings_window
        self.assertTrue(dialog.swatches["mint"].has_css_class("picked"))
        self.assertFalse(dialog.switches["shimmer"].get_active())
        dialog.words.get_first_child().get_child().emit("clicked")
        for key in ("preview", "border", "shimmer"):
            dialog.switches[key].set_active(True)
        dialog.swatches["green"].emit("clicked")
        dialog.close()

    def test_shortcut(self):
        before = shortcuts.settings().get_strv(shortcuts.KEY)
        shortcuts.set_enabled(True)
        self.assertTrue(shortcuts.enabled())
        shortcuts.set_enabled(False)
        self.assertEqual(shortcuts.settings().get_strv(shortcuts.KEY), before)

    def test_silence_and_cancel(self):
        w = self.win
        w.recorder = Recorder("audiotestsrc wave=silence is-live=true")
        w.toggle()
        self.assertEqual(w.phase, "recording")
        w.cancel()
        self.assertEqual(w.phase, "idle")
        w.toggle()
        wait_for(lambda: len(w.recorder.pcm) > 12000)
        w.finish()
        # Silent recordings finish quietly, just like the global shortcut.
        self.assertEqual(w.phase, "idle")
        self.assertEqual(w.notice.get_text(), "")
        self.assertFalse(w.text())

    def test_draft(self):
        w = self.win
        w.buf.set_text("Before. um can you please send me that by Tuesday no wait by Thursday morning")
        original = w.text()
        w.buf.select_range(w.buf.get_iter_at_offset(8), w.buf.get_end_iter())
        w.polish.emit("clicked")
        wait_for(lambda: w.phase == "idle")
        print("Cleaned:", w.text())
        self.assertTrue(w.text().startswith("Before. Can"))
        self.assertIn("Thursday", w.text())
        self.assertNotIn("Tuesday", w.text())
        w.undo.emit("clicked")
        self.assertEqual(w.text(), original)

    def test_record(self):
        w = self.win
        with tempfile.TemporaryDirectory() as tmp:
            sample = next((engine.RUNTIME / "usr/share/sounds/debian/samples").glob("en*.wav"))
            clip = Path(tmp) / "speech.wav"
            subprocess.run(["ffmpeg", "-v", "error", "-i", sample, "-t", "16", clip], check=True)
            w.recorder = Recorder(f'filesrc location="{clip}" ! wavparse')
            w.toggle("quick")
            wait_for(lambda: w.phase == "idle")
            print("Dictation:", w.text())
            self.assertIn("wikipedia", w.text().lower())
            data = []
            w.get_clipboard().read_text_async(None, lambda cb, res: data.append(cb.read_text_finish(res)))
            wait_for(lambda: bool(data))
            self.assertEqual(data, [w.text()])
            w.present()
            w.buf.set_text("The meeting is on Thursday.")
            w.recorder = Recorder(f'filesrc location="{os.environ["EDIT_WAV"]}" ! wavparse')
            w.voice_edit()
            wait_for(lambda: w.phase == "idle")
            print("Voice edit:", w.text())
            self.assertIn("Friday", w.text())
            self.assertNotIn("Thursday", w.text())
            w.undo.emit("clicked")
            self.assertEqual(w.text(), "The meeting is on Thursday.")


if __name__ == "__main__":
    unittest.main(verbosity=2)
