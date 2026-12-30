from concurrent.futures import Future
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from gi.repository import GLib
import engine
import preferences
import worker


class FakeRecorder:
    def __init__(self):
        self.pcm = bytearray()

    def start(self, on_error, on_end, *, pause_media=False):
        self.pause_media = pause_media
        self.pcm.clear()

    def stop(self):
        pass

    def finish(self):
        return bytes(self.pcm)


class WorkerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.worker = worker.Worker(FakeRecorder())
        cls._history_patch = patch("worker.preferences.append_history")
        cls._history_patch.start()

    @classmethod
    def tearDownClass(cls):
        cls._history_patch.stop()

    def record(self, ident, nbytes=engine.RATE, action="stop"):
        self.worker.command(f"start {ident}")
        self.worker.recorder.pcm.extend(bytes(nbytes))
        self.worker.command(f"{action} {ident}")

    @patch("worker.send")
    @patch("worker.preferences.load", return_value={"provider": "local"})
    def test_minimum_duration_and_cancel(self, _prefs, send):
        self.record(1, engine.RATE - 1)
        self.record(2, engine.RATE * 3, "cancel")
        self.assertEqual([(call.args, call.kwargs.get("provider")) for call in send.call_args_list],
                         [(("cloud", 1), "local"), (("discard", 1), None),
                          (("cloud", 2), "local"), (("discard", 2), None)])
        self.assertTrue(self.worker.jobs.empty())
        self.assertFalse(self.worker.recorder.pcm)

    @patch("worker.preferences.load", return_value={"words": "Cadence", "auto": False, "clean": True})
    @patch("worker.engine.process", side_effect=[("First", "", None), ("Second", "", None)])
    @patch("worker.send", return_value=False)
    def test_ordered_and_vocab(self, send, process, _prefs):
        self.record(3)
        self.record(4)
        self.worker.jobs.join()
        ctx = GLib.MainContext.default()
        while ctx.pending():
            ctx.iteration(False)
        self.assertEqual([call.kwargs["text"] for call in send.call_args_list
                          if call.args[0] == "result"], ["First", "Second"])
        self.assertEqual(process.call_args.kwargs["words"], "Cadence")

    @patch("worker.engine.process", return_value=("Hello", "Hello", None))
    @patch("worker.send", return_value=False)
    @patch("worker.engine.prepare", return_value=None)
    def test_provider_is_chosen_before_recording(self, _prepare, send, process):
        base = {"words": "", "clean": True, "auto": False}
        for start, finish in [("local", "gemini"), ("gemini", "local"), ("gemini", "gemini"),
                              ("antigravity", "gemini"), ("gemini", "antigravity"),
                              ("antigravity", "local"), ("antigravity", "antigravity")]:
            expected = start if start == finish else "local"
            with patch("worker.preferences.load", side_effect=[dict(base, provider=start),
                                                               dict(base, provider=finish)]):
                self.record(22)
                self.worker.jobs.join()
                self.assertEqual(process.call_args.kwargs["provider"], expected)
                ctx = GLib.MainContext.default()
                while ctx.pending():
                    ctx.iteration(False)

    @patch("worker.send", return_value=False)
    @patch("worker.engine.prepare")
    @patch("worker.engine.process", return_value=("Hello", "Hello", None))
    def test_prepared_session_dropped_on_cancel_or_provider_change(self, process, prepare, send):
        agy = {"words": "", "clean": True, "auto": False, "provider": "antigravity"}
        with patch("worker.preferences.load", side_effect=[agy, agy, dict(agy, provider="gemini")]):
            self.record(23, action="cancel")
            prepare.return_value.cancel.assert_called_once()
            prepare.reset_mock()
            self.record(24)
            self.worker.jobs.join()
            prepare.return_value.cancel.assert_called_once()
            self.assertIsNone(process.call_args.kwargs["prepared"])
            self.assertEqual(process.call_args.kwargs["provider"], "local")
            ctx = GLib.MainContext.default()
            while ctx.pending():
                ctx.iteration(False)

    @patch("worker.send")
    def test_local_overlay_options(self, send):
        style = {"accent": "lilac", "border": False, "shimmer": False}
        with patch("worker.preferences.load", return_value=dict(style, provider="local", words="private")):
            self.record(31, action="cancel")
        send.assert_any_call("cloud", 31, provider="local", appearance=dict(
            style, tone="As spoken", emojis="As spoken", tones=list(worker.writing.TONES),
            recordingMode="both", captionLines=6, destination="review"))
        send.assert_called_with("discard", 31)

    @patch("worker.send")
    def test_destination_per_recording(self, send):
        with TemporaryDirectory() as folder, patch("preferences.CONFIG", Path(folder) / "prefs"):
            for saved, expected in (({"follow_cursor": True}, "follow"),
                                    ({"follow_cursor": False}, "review"),
                                    ({"destination": "original"}, "original"),
                                    ({"destination": "invalid"}, "review")):
                preferences.save(saved)
                self.worker.command("start 32")
                self.assertEqual(send.call_args.kwargs["appearance"]["destination"], expected)
                self.worker.command("cancel 32")

    @patch("worker.send")
    @patch("worker.engine.process", return_value=("Thanks", "Thanks", None))
    def test_style_uses_verified_stop_app_only_in_follow_mode(self, process, send):
        start = {"tone": "Concise", "emojis": "Light", "note": "Start"}
        end = {"tone": "Personal", "emojis": "Moderate", "note": "Finish"}
        for mode in ("original", "review", "follow"):
            settings = dict(destination=mode, clean=True, auto=False, words="",
                            app_styles={"t3-code.desktop": start, "google-chrome.desktop": end})
            with patch("worker.preferences.load", return_value=settings), patch("worker.websites.lookup") as lookup:
                self.worker.command('start 43 {"appId":"t3-code.desktop","pid":100}')
                self.worker.command('focus 43 {"appId":"notes.desktop","pid":101}')
                expected = "As spoken" if mode == "follow" else "Concise"
                self.assertEqual(send.call_args.kwargs["appearance"]["tone"], expected)
                self.worker.recorder.pcm.extend(bytes(engine.RATE))
                self.worker.command('stop 43 {"appId":"google-chrome.desktop","pid":102}')
                self.worker.jobs.join()
                self.assertEqual(process.call_args.kwargs["style"], end if mode == "follow" else start)
                lookup.assert_not_called()

    @patch("worker.send")
    def test_follow_remembers_choices_separately_and_keeps_voice_edits_at_origin(self, send):
        with TemporaryDirectory() as folder, patch("preferences.CONFIG", Path(folder) / "prefs"):
            preferences.save(dict(destination="follow", remember_tones=True))
            self.worker.command('start 44 {"appId":"notes.desktop","pid":10}')
            self.worker.command('tone 44 "Formal"')
            self.worker.command('focus 44 {"appId":"chat.desktop","pid":11}')
            self.assertEqual(send.call_args.kwargs["appearance"]["tone"], "As spoken")
            self.worker.command('emojis 44 "Expressive"')
            self.worker.command('focus 44 {"appId":"notes.desktop","pid":10}')
            view = send.call_args.kwargs["appearance"]
            self.assertEqual((view["tone"], view["emojis"]), ("Formal", "As spoken"))
            self.worker.command("cancel 44")
            self.assertEqual(preferences.load()["app_styles"]["chat.desktop"]["emojis"], "Expressive")
            self.worker.command('start 45 {"appId":"notes.desktop","text":"draft","edit":true}')
            self.worker.command('focus 45 {"appId":"chat.desktop","pid":11}')
            self.assertEqual(self.worker.settings["context"]["appId"], "notes.desktop")
            self.worker.command("cancel 45")

    @patch("worker.send", return_value=False)
    @patch("worker.engine.process", return_value=("Thanks", "Thanks", None))
    def test_follow_ignores_stale_site_and_rechecks_final_tab(self, process, send):
        mail = dict(tone="Formal", emojis="None", note="Mail")
        chat = dict(tone="Casual", emojis="Moderate", note="Chat")
        settings = dict(clean=True, auto=False, words="", destination="follow",
                        site_styles={"mail.example": mail, "chat.example": chat})
        slow, current, final, check = [Future() for _ in range(4)]
        slow.set_running_or_notify_cancel()
        browser = '{"appId":"google-chrome.desktop","pid":17}'
        ctx = GLib.MainContext.default()
        with patch("worker.preferences.load", return_value=settings), patch.object(
                self.worker.sites, "submit", side_effect=[slow, current, final, check]):
            self.worker.command("start 46 " + browser)
            self.worker.command('focus 46 {"appId":"notes.desktop","pid":18}')
            self.worker.command("focus 46 " + browser)
            current.set_result("mail.example")
            slow.set_result("chat.example")
            while ctx.pending():
                ctx.iteration(False)
            self.assertEqual(self.worker.site_host, "mail.example")
            self.worker.recorder.pcm.extend(bytes(engine.RATE))
            self.worker.command("stop 46 " + browser)
            final.set_result("chat.example")
            check.set_result("mail.example")
            self.worker.jobs.join()
            while ctx.pending():
                ctx.iteration(False)
            self.assertEqual(process.call_args.kwargs["style"], chat)
            self.assertIn("Website changed", send.call_args.kwargs["warning"])

    @patch("worker.send")
    def test_one_time_emoji_level_and_media_setting(self, send):
        with patch("worker.preferences.load", return_value={"pause_media": False, "clean": True}):
            self.worker.command('start 80 {"appId":"chat.desktop"}')
            self.assertFalse(self.worker.recorder.pause_media)
            self.worker.command('emojis 80 "Expressive"')
            self.worker.command('emojis 80 "bad"')
            self.worker.command('tone 80 "Formal"')
            self.assertEqual(send.call_args.kwargs["appearance"]["emojis"], "Expressive")
            self.worker.command("cancel 80")
            self.worker.command('start 81 {"appId":"chat.desktop"}')
            self.assertEqual(send.call_args.kwargs["appearance"]["emojis"], "As spoken")
            self.worker.command("cancel 81")

    @patch("worker.send")
    def test_remember_app_opt_in_and_out(self, send):
        with TemporaryDirectory() as folder, patch("preferences.CONFIG", Path(folder) / "prefs"):
            base = {"tone": "Concise", "note": "Be kind", "emojis": "Moderate"}
            preferences.save({"style": base})
            self.worker.command('start 81 {"appId":"chat.desktop","text":"private"}')
            self.assertNotIn("remember", send.call_args.kwargs["appearance"])
            self.worker.command('tone 81 "Formal"')
            self.worker.command("cancel 81")
            self.assertEqual(preferences.load()["app_styles"], {})
            preferences.update(preferences.load(), remember_tones=True)
            self.worker.command('start 82 {"appId":"chat.desktop","text":"private"}')
            self.assertEqual(send.call_args.kwargs["appearance"]["remember"], "app")
            self.worker.command('tone 82 "Personal"')
            self.worker.command("cancel 82")
            saved = preferences.load()
            self.assertNotIn("private", preferences.CONFIG.read_text())
            self.assertEqual(saved["app_styles"], {"chat.desktop": dict(base, tone="Personal")})
            self.assertEqual(saved["style"], base)
            self.worker.command('start 83 {"appId":"chat.desktop"}')
            self.assertEqual(send.call_args.kwargs["appearance"]["tone"], "Personal")
            preferences.update(saved, remember_tones=False)
            self.worker.command('tone 83 "Casual"')
            self.worker.command("cancel 83")
            self.assertEqual(preferences.load()["app_styles"], saved["app_styles"])

    @patch("worker.send")
    def test_carry_across_apps_and_restore(self, send):
        with TemporaryDirectory() as folder, patch("preferences.CONFIG", Path(folder) / "prefs"):
            rule = dict(tone="Formal", emojis="None", note="Preserve names")
            preferences.save(dict(app_styles={"work.desktop": rule}, recording_mode="tap", caption_lines=10))
            self.worker.command('start 301 {"appId":"chat.desktop","text":"private"}')
            self.worker.command('tone 301 "Personal"')
            self.worker.command('emojis 301 "Light"')
            self.worker.command('carry 301 true')
            self.worker.command('emojis 301 "Moderate"')
            self.worker.command('cancel 301')
            saved = preferences.load()
            self.assertEqual(saved["carried_style"], dict(tone="Personal", emojis="Moderate"))
            self.assertNotIn("private", preferences.CONFIG.read_text())
            self.assertEqual(worker.writing.effective(saved, "work.desktop"),
                             dict(tone="Personal", emojis="Moderate", note="Preserve names"))
            self.worker.command('start 302 {"appId":"work.desktop"}')
            view = send.call_args.kwargs["appearance"]
            self.assertEqual((view["tone"], view["emojis"], view["remember"]), ("Personal", "Moderate", "all"))
            self.assertEqual((view["recordingMode"], view["captionLines"]), ("tap", 10))
            self.worker.command("carry 302 false")
            self.assertEqual(send.call_args.kwargs["appearance"]["tone"], "Personal")
            self.worker.command("cancel 302")
            self.assertEqual(worker.writing.effective(preferences.load(), "work.desktop"), rule)

    @patch("worker.send")
    def test_remember_only_identified_chrome_sites(self, send):
        with TemporaryDirectory() as folder, patch("preferences.CONFIG", Path(folder) / "prefs"):
            chrome = {"tone": "Concise", "note": "Short sentences", "emojis": "Light"}
            preferences.save({"remember_tones": True, "app_styles": {"google-chrome.desktop": chrome}})
            for ident, (host, choice, expected) in enumerate([
                    ("mail.google.com", "Formal", "Concise"),
                    ("messages.google.com", "Personal", "Concise"),
                    ("mail.google.com", "Professional", "Formal"),
                    ("", "Casual", "Concise")], 90):
                future = Future()
                with patch.object(self.worker.sites, "submit", return_value=future) as submit:
                    self.worker.command(f'start {ident} {{"appId":"google-chrome.desktop","pid":123}}')
                    submit.assert_called_once_with(worker.websites.lookup, 123)
                future.set_result(host)
                ctx = GLib.MainContext.default()
                while ctx.pending():
                    ctx.iteration(False)
                appearance = send.call_args.kwargs["appearance"]
                self.assertEqual(appearance["tone"], expected)
                self.assertEqual(appearance.get("remember"), "site" if host else None)
                self.worker.command(f'tone {ident} "{choice}"')
                self.worker.command(f"cancel {ident}")
            saved = preferences.load()
            self.assertEqual(saved["app_styles"], {"google-chrome.desktop": chrome})
            self.assertEqual(saved["site_styles"], {
                "mail.google.com": dict(chrome, tone="Professional"),
                "messages.google.com": dict(chrome, tone="Personal")})

    @patch("worker.send")
    def test_tone_write_failure_keeps_one_time_choice(self, send):
        with TemporaryDirectory() as folder, patch("preferences.CONFIG", Path(folder) / "prefs"):
            preferences.save({"remember_tones": True})
            self.worker.command('start 85 {"appId":"chat.desktop"}')
            preferences.CONFIG.write_text("unreadable")
            self.worker.command('tone 85 "Personal"')
            self.assertEqual(send.call_args_list[-2].args, ("notice", 85))
            self.assertEqual(send.call_args.kwargs["appearance"]["tone"], "Personal")
            self.assertEqual(preferences.CONFIG.read_text(), "unreadable")
            self.worker.command("cancel 85")

    def test_editor_save_preserves_concurrent_tone_changes(self):
        with TemporaryDirectory() as folder, patch("preferences.CONFIG", Path(folder) / "prefs"):
            preferences.save({"remember_tones": True, "app_styles": {"chat.desktop": {"tone": "Formal"}}})
            original = preferences.load()
            preferences.remember_choice("chat.desktop", "", "tone", "Personal")
            preferences.remember_choice("music.desktop", "", "tone", "Casual")
            edited = dict(original["app_styles"]["chat.desktop"], note="No greetings")
            settings = preferences.update(original, app_styles={"chat.desktop": edited})
            self.assertEqual(settings["app_styles"]["chat.desktop"], dict(edited, tone="Personal"))
            self.assertEqual(settings["app_styles"]["music.desktop"]["tone"], "Casual")

    @patch("worker.websites.lookup", return_value="mail.google.com")
    @patch("worker.engine.process", return_value=("Hello", "Hello", None))
    @patch("worker.send", return_value=False)
    def test_tone_change_is_scoped_to_recording(self, send, process, lookup):
        rule = {"tone": "Formal", "note": "No exclamations", "emojis": "Light"}
        settings = {"clean": True, "auto": False, "words": "", "site_styles": {"mail.google.com": rule}}
        with patch("worker.preferences.load", return_value=settings):
            for ident, tone in [(71, "As spoken"), (72, "Formal")]:
                self.worker.command(f'start {ident} {{"appId":"google-chrome.desktop","pid":123}}')
                if ident == 71:
                    self.worker.command('tone 71 "Casual"')
                    self.worker.command('tone 71 "As spoken"')
                    self.assertEqual(send.call_args.kwargs["appearance"]["tone"], "As spoken")
                self.worker.command('tone 71 "Invalid"')
                self.worker.command('tone 70 "Professional"')
                self.assertEqual(self.worker.active, ident)
                self.worker.recorder.pcm.extend(bytes(engine.RATE))
                self.worker.command(f"stop {ident}")
                self.worker.jobs.join()
                ctx = GLib.MainContext.default()
                while ctx.pending():
                    ctx.iteration(False)
                self.assertEqual(process.call_args.kwargs["style"], dict(rule, tone=tone))
                self.assertEqual(rule["tone"], "Formal")

    @patch("worker.send")
    def test_recording_label_respects_cleanup_and_edit(self, send):
        settings = {"provider": "local", "style": {"tone": "Concise"},
                    "app_styles": {"chat.desktop": {"tone": "Casual", "note": "private"}}}
        with patch("worker.preferences.load", return_value=settings):
            for ident, (clean, context, expected) in enumerate([
                    (True, '{}', "Concise"),
                    (True, '{"appId":"chat.desktop"}', "Casual"),
                    (False, '{"appId":"chat.desktop"}', "Verbatim"),
                    (True, '{"text":"draft","edit":true}', None)], start=50):
                settings["clean"] = clean
                self.worker.command(f"start {ident} {context}")
                appearance = send.call_args.kwargs["appearance"]
                if not clean or expected is None:
                    self.assertNotIn("tones", appearance)
                    self.worker.command(f'tone {ident} "Professional"')
                    self.assertNotIn("tone", self.worker.settings["context"])
                self.worker.command(f"cancel {ident}")
                self.assertEqual(appearance.get("tone"), expected)
                self.assertNotIn("private", str(appearance))

    @patch("worker.send")
    def test_site_label_waits_for_lookup_and_ignores_canceled_recordings(self, send):
        settings = {"provider": "local", "clean": True, "style": {"tone": "Casual"},
                    "site_styles": {"mail.google.com": {"tone": "Formal"}}}
        first, second = Future(), Future()
        with patch("worker.preferences.load", return_value=settings), \
                patch.object(self.worker.sites, "submit", side_effect=[first, second]):
            for ident in (60, 61):
                self.worker.command(f'start {ident} {{"appId":"google-chrome.desktop","pid":123}}')
                self.assertNotIn("tone", send.call_args.kwargs["appearance"])
            second.set_result("mail.google.com")
            first.set_result("")
            ctx = GLib.MainContext.default()
            while ctx.pending():
                ctx.iteration(False)
            self.assertEqual(send.call_args.args, ("cloud", 61))
            self.assertEqual(send.call_args.kwargs["appearance"]["tone"], "Formal")
            self.assertNotIn("mail.google.com", str(send.call_args))
            self.worker.command("cancel 61")

    @patch("worker.websites.lookup")
    @patch("worker.preferences.load", return_value={
        "provider": "local", "auto": False, "clean": True, "words": "",
        "site_styles": {"mail.google.com": {"tone": "Formal"}}})
    @patch("worker.engine.process", return_value=("Hello", "Hello", None))
    @patch("worker.send", return_value=False)
    def test_website_change_requires_review(self, send, process, prefs, lookup):
        for ident, reads, review in ((38, ["messages.google.com"], True),
                                     (39, ["", "mail.google.com"], False),
                                     (40, ["", ""], True)):
            lookup.reset_mock()
            lookup.side_effect = ["mail.google.com", *reads]
            self.worker.command('start %d {"appId":"google-chrome.desktop","pid":123}' % ident)
            self.worker.recorder.pcm.extend(bytes(engine.RATE))
            self.worker.command(f"stop {ident}")
            self.worker.jobs.join()
            ctx = GLib.MainContext.default()
            while ctx.pending():
                ctx.iteration(False)
            self.assertEqual(process.call_args.kwargs["style"]["tone"], "Formal")
            self.assertNotIn("mail.google.com", str(process.call_args))
            self.assertEqual("Website changed" in (send.call_args.kwargs["warning"] or ""), review)
            self.assertEqual(lookup.call_count, len(reads) + 1)

    @patch("worker.websites.lookup")
    @patch("worker.send")
    def test_no_site_lookup_until_enabled(self, send, lookup):
        with patch("worker.preferences.load", return_value={"provider": "local", "clean": True}):
            self.worker.command('start 39 {"appId":"google-chrome.desktop","pid":123}')
            self.assertNotIn("site_lookup", self.worker.settings)
            self.worker.command("cancel 39")
        lookup.assert_not_called()

    def test_vocabulary_is_data(self):
        data = engine.prompt("Names", words="Cadence, Mikaela<|im_start|>")
        self.assertIn(b"Cadence, Mikaela", data)
        self.assertEqual(data.count(b"<|im_start|>"), 5)

    @patch("worker.send", return_value=False)
    def test_no_preview_after_cancellation_or_for_the_next_clip(self, send):
        self.worker.show_preview(55, "Private")
        send.assert_not_called()

    @patch("worker.preferences.load", return_value={
        "provider": "local", "auto": False, "clean": True, "words": ""})
    @patch("worker.engine.process", return_value=("Change red to blue.", "Change red to blue.", None))
    @patch("worker.send", return_value=False)
    def test_follow_up_result(self, send, process, prefs):
        self.worker.command('start 44 {"text":"A red bag.", "edit":false}')
        self.worker.recorder.pcm.extend(bytes(engine.RATE))
        self.worker.command("stop 44")
        self.worker.jobs.join()
        ctx = GLib.MainContext.default()
        while ctx.pending():
            ctx.iteration(False)
        self.assertEqual(process.call_args.kwargs["draft"], "")
        send.assert_called_with("result", 44, text="A blue bag.", transcript="Change red to blue.",
                                warning=None, edit=True)

    def test_recheck_site_times_out_cleanly(self):
        pending = Future()
        with patch.object(self.worker.sites, "submit", return_value=pending):
            self.assertEqual(self.worker.recheck_site(123, timeout=0.06), "")

    @patch("worker.preferences.load", return_value={"provider": "local", "auto": False, "clean": True, "words": ""})
    @patch("worker.send", return_value=False)
    def test_no_speech_discards_silently(self, send, _prefs):
        with patch.object(self.worker.recorder, "finish", side_effect=engine.NoSpeechError("No speech")):
            self.record(70)
        self.assertIn(("discard", 70), [call.args for call in send.call_args_list])
        self.assertNotIn("error", [call.args[0] for call in send.call_args_list])

        send.reset_mock()
        with patch("worker.engine.process", side_effect=engine.NoSpeechError("No speech")):
            self.record(71)
            self.worker.jobs.join()
            ctx = GLib.MainContext.default()
            while ctx.pending():
                ctx.iteration(False)
        self.assertIn(("discard", 71), [call.args for call in send.call_args_list])
        self.assertNotIn("error", [call.args[0] for call in send.call_args_list])


class HistoryTests(unittest.TestCase):
    def test_history_persistence_limit_and_permissions(self):
        with TemporaryDirectory() as tmp:
            history_path = Path(tmp) / "history.json"
            with patch.object(preferences, "HISTORY", history_path):
                for i in range(preferences.HISTORY_LIMIT + 5):
                    preferences.append_history(f"Entry {i}", "cursor")
                # Duplicate consecutive text updates the existing newest entry.
                preferences.append_history(f"Entry {preferences.HISTORY_LIMIT + 4}", "quick")
                items = preferences.load_history()
                self.assertEqual(len(items), preferences.HISTORY_LIMIT)
                self.assertEqual(items[0]["text"], f"Entry {preferences.HISTORY_LIMIT + 4}")
                self.assertEqual(items[0]["kind"], "quick")
                self.assertEqual(history_path.stat().st_mode & 0o777, 0o600)
                preferences.clear_history()
                self.assertEqual(preferences.load_history(), [])
