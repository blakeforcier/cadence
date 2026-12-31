"""Recording, editor operations and verified delivery to a chosen field."""
from collections import deque
from types import SimpleNamespace
import os
import sys
from threading import Thread
import time

from PySide6.QtCore import QMimeData, QTimer, QTextBoundaryFinder
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QApplication

import engine
import gemini_live
import writing
from desktop import integration, models, speech


def clipboard_snapshot(clipboard):
    """Detach supported content before Qt replaces the system clipboard."""
    mime = clipboard.mimeData()
    if not mime:
        return clipboard.text()
    files, image = mime.hasUrls(), mime.hasImage()
    if not files and not image:
        return clipboard.text() if mime.hasText() or not mime.formats() else None
    if files and image:
        return None
    saved = QMimeData()
    limit = 32 * 1024 * 1024
    if image:
        pixels = clipboard.image()
        if pixels.isNull() or pixels.sizeInBytes() > limit:
            return None
        saved.setImageData(pixels.copy())
    else:
        # Don't turn a pending Windows move into a copy.
        for fmt in mime.formats():
            if "preferred dropeffect" in fmt.lower():
                effect = bytes(mime.data(fmt))
                if len(effect) != 4 or int.from_bytes(effect, "little") != 1:
                    return None
        urls = mime.urls()
        if not urls or any(not url.isValid() for url in urls):
            return None
        if sum(len(url.toEncoded()) + 2 for url in urls) > limit:
            return None
        saved.setUrls(urls)
    return saved


def count_steps(text):
    finder = QTextBoundaryFinder(QTextBoundaryFinder.Grapheme, text)
    count = 0
    while finder.toNextBoundary() >= 0:
        count += 1
    return count


def worker(callback, task):
    def run():
        try:
            result = task()
        except Exception:
            result = None
        callback.emit(result)
    Thread(target=run, daemon=True).start()


class Turns:
    def init_turns(self):
        self.clipboard_pending = None
        self.recent = self.test = self.media = self.capture = None
        self.info = {}
        self.sites = False
        self.style = writing.normalize({})
        self.editing = self.quick = self.preview_running = False
        self.jobs = deque()
        self.finished = None
        self.turn = 0
        self.turn_data = {}
        self.context_ready.connect(self.got_context)
        self.processed.connect(self.deliver)
        self.styling.connect(self.show_styling)
        self.caption_ready.connect(self.got_caption)
        self.escape.connect(self.escape_turn)
        self.quick_key.connect(self.quick_record)
        self.apply_quick()

    def pref(self, name, default=True):
        return self.settings.value(name, default, type=bool)

    def apply_quick(self):
        enabled = self.pref("quick", False)
        if self.native and not self.native.ancillary("quick", self.quick_key if enabled else None):
            self.settings.setValue("quick", False)
            self.status.setText("Copy-only shortcut unavailable. Check other shortcuts.")

    def escape_turn(self):
        if self.recording:
            if self.overlay.chooser.isVisible():
                self.overlay.menu(False)
            else:
                self.stop(True)

    def quick_record(self):
        if not self.busy and (not self.recording or self.quick):
            self.toggle(quick=True)

    def test_mic(self, button):
        if self.test:
            self.end_test()
            return
        if self.recording or self.busy:
            return
        try:
            self.test = speech.Recording(None)
        except Exception:
            self.options.notice.setText("Check microphone permissions and input settings.")
            return
        button.setText("Stop test")
        self.test_button = button
        self.test_start = time.monotonic()
        self.test_timer = QTimer(self)
        self.test_timer.timeout.connect(self.mic_tick)
        self.test_timer.start(50)

    def mic_tick(self):
        if not self.test or time.monotonic() - self.test_start >= 10:
            self.end_test()
        else:
            self.options.meter.setValue(round(100 * self.test.drain()))
            self.test.pcm.clear()

    def end_test(self):
        if self.test:
            self.test_timer.stop()
            self.test_timer.deleteLater()
            self.test.stop(True)
            self.test = None
            self.test_button.setText("Test mic")
            self.options.meter.setValue(0)

    def toggle(self, hotkey=False, edit=False, quick=False):
        if self.busy and not (hotkey and self.jobs and self.jobs[0].external):
            return
        if self.recording:
            self.stop()
            return
        if len(self.jobs) >= 5:
            self.status.setText("Waiting for earlier recordings to finish.")
            return
        if self.pending:
            self.review_action("save")
        self.end_test()
        self.turn += 1
        self.quick = quick
        self.override = {}
        # Snapshot just the two choices. Notes still come from the destination,
        # and queued recordings keep the pair they started with.
        if self.pref("rememberAcross", False) and self.settings.contains("carriedStyle"):
            carried = writing.normalize(self.settings.value("carriedStyle"))
            self.override = {key: carried[key] for key in ("tone", "emojis")}
        self.caption = ""
        self.next_preview = 1.5
        self.edit_cursor = self.draft.textCursor()
        self.draft_before = self.draft.toPlainText()
        self.rules = integration.rules(self.settings)
        self.sites = bool(self.rules["site_styles"] or self.pref("remember", False))
        self.selection = self.pref("selection")
        self.destination = self.native.target() if hotkey and self.native else None
        if self.destination and self.destination[0] == os.getpid():
            self.destination = None
        self.external = bool(hotkey and self.destination)
        self.route = (self.options.destination.currentData()
                      if self.external and self.paste.isChecked() and not edit else "review")
        self.style_target = self.destination
        self.style_read = None
        self.next_target_check = 0
        self.next_site_check = 0
        self.origin_ready = False
        self.last = self.recent if self.external and self.recent and self.recent["target"] == self.destination else None
        self.dismiss()
        if self.last and self.last["undone"]:
            self.last = None
            edit = False
        self.explicit = edit
        self.editing = edit or (not hotkey and not quick and self.edit_cursor.hasSelection())
        if edit and not self.external and not self.draft_before.strip():
            self.status.setText("Select text or enter a draft to edit.")
            return
        self.info = {} if self.external else {"app": writing.EDITOR_ID}
        self.capture = None
        self.style = writing.resolve(self.rules, self.info.get("app", ""))
        self.style.update(self.override)
        if self.external:
            self.capture = integration.snapshot(self.destination, self.sites, self.selection,
                                                caret=self.route == "original")
        provider = self.provider.currentData()
        options = dict(provider=provider, clean=self.pref("clean"), auto=self.pref("auto", False), defer_live=self.external,
                       words=self.settings.value("words", ""), editing=self.editing,
                       fast_light=self.pref("fastLight"), prepare_style=self.pref("prepareStyle"))
        try:
            if provider == "live":
                if not gemini_live.ADC.is_file():
                    raise gemini_live.LiveError("Sign in to Google Cloud or choose On device.")
                options.update(live_project=gemini_live.project_id(self.project.text().strip()),
                               live_region=self.region.currentText().lower())
            self.turn_data = options
            if self.pref("pause"):
                self.media = integration.Media()
            self.recording = speech.Recording(options if provider != "local" else None)
        except Exception as exc:
            self.finish_media()
            self.status.setText(str(exc) if isinstance(exc, gemini_live.LiveError) else
                                "Could not start recording. Check your microphone and permissions.")
            self.present()
            return
        self.started = time.monotonic()
        self.lock(False)
        self.button.setText("Finish")
        self.button.setChecked(True)
        self.cancel.show()
        self.status.setText("Listening…")
        self.overlay.begin()
        if self.native:
            self.native.ancillary("escape", self.escape)
        self.timer.start(40)
        if self.capture:
            turn = self.turn
            self.capture.add_done_callback(lambda f: self.context_ready.emit((turn, f.result())))

    def got_context(self, result):
        if not result or not self.recording or result[0] != self.turn:
            return
        self.info = result[1]
        self.origin_ready = True
        if self.info.get("password"):
            self.stop(True)
            self.status.setText("Dictation canceled in a protected field.")
            return
        self.recording.defer_live = self.info.get("unavailable", False)
        if self.info.get("selected"):
            self.editing = self.turn_data["editing"] = True
        self.style = writing.resolve(self.rules, self.info.get("app", ""), self.info.get("host", ""))
        self.style.update(self.override)
        if self.override and not self.editing and not self.pref("rememberAcross", False):
            self.remember()
        self.overlay.style_changed()

    def follow_style(self, elapsed):
        """Preview rules without reading selected text from reference windows."""
        if not self.origin_ready or self.editing or elapsed < self.next_target_check:
            return
        self.next_target_check = elapsed + .2
        target = self.native.target()
        if not target or target[0] == os.getpid():
            return
        if self.style_read:
            requested, future = self.style_read
            if not future.done():
                return
            self.style_read = None
            if requested == target:
                info = future.result()
                if not info.get("password") and not info.get("unavailable"):
                    self.info = info
                    self.style = writing.resolve(self.rules, info.get("app", ""), info.get("host", ""))
                    self.style.update(self.override)
                    self.overlay.style_changed()
                else:
                    self.info = {}
                    self.overlay.tone.setEnabled(False)
        changed = target != self.style_target
        browser = self.info.get("app") in ("chrome.exe", "com.google.Chrome")
        if changed or (elapsed >= self.next_site_check and (not self.info or (self.sites and browser))):
            if changed:
                self.overlay.menu(False)
                self.overlay.set_destination(target)
                self.style_target = target
                self.info = {}
                self.overlay.tone.setEnabled(False)
            self.next_site_check = elapsed + 1
            self.style_read = target, integration.snapshot(target, self.sites, False)

    def choose(self, key, value):
        if not self.recording or self.editing or not self.pref("clean"):
            return
        self.override[key] = self.style[key] = value
        self.remember()
        self.overlay.style_changed()

    def remember_across(self, enabled):
        if not self.recording or self.editing or not self.pref("clean"):
            return
        self.options.across.setChecked(enabled)
        if enabled:
            self.remember()
        self.overlay.style_changed()

    def remember(self):
        if self.pref("rememberAcross", False):
            # Save the pair even when the switch is used after both choices.
            pair = {key: self.style[key] for key in ("tone", "emojis")}
            self.settings.setValue("carriedStyle", pair)
            self.options.memory_label()
            self.override.update(pair)
            return
        if not self.pref("remember", False):
            return
        kind, place = integration.scope(self.info)
        if place:
            self.rules[kind][place] = dict(self.style)
            integration.save(self.settings, self.rules)
            self.options.refresh((kind, place))
            # This pair is now scoped to its app/site. One-time choices and
            # the explicit across-apps override still travel with the turn.
            self.override.clear()

    def finish_media(self):
        if self.media:
            self.media.finish()
            self.media = None

    def tick(self):
        rec = self.recording
        elapsed = time.monotonic() - self.started
        level = rec.drain()
        if self.route == "follow":
            self.follow_style(elapsed)
        if (elapsed >= .6 and self.turn_data["prepare_style"] and not self.editing
                and not self.jobs and self.turn_data["provider"] == "live"):
            rec.prepare_style(self.turn_data, self.style)
        self.meter.sample(level)
        self.clock.setText(f"{int(elapsed)//60:02}:{int(elapsed)%60:02}")
        if self.pref("preview"):
            if rec.live:
                self.caption = rec.live.preview or ""
            elif (elapsed >= self.next_preview and not self.preview_running and rec.peak >= 60
                  and (sys.platform != "win32" or not self.turn_data["auto"]
                       or self.pref("large_previews", False) or not models.WHISPER.is_file())):
                self.next_preview = elapsed + 2
                self.preview_running = True
                pcm, turn, opts = bytes(rec.pcm[-320000:]), self.turn, self.turn_data
                worker(self.caption_ready, lambda: (turn, self.model.local(pcm, opts["auto"], opts["words"])))
        self.overlay.display(f"{int(elapsed)//60}:{int(elapsed)%60:02}", level, self.caption)
        if elapsed >= speech.LIMIT or not rec.stream.active:
            self.stop()

    def got_caption(self, result):
        self.preview_running = False
        if result and self.recording and self.turn == result[0]:
            self.caption = result[1]

    def stop(self, cancel=False):
        if not self.recording:
            return
        # Snapshot at the stop gesture, before audio finalization or queueing.
        # No delayed transcript is allowed to activate a different window.
        target = end_capture = None
        if not cancel and not self.editing and self.route == "follow":
            target = self.native.target()
            if target and target[0] != os.getpid():
                end_capture = integration.snapshot(target, self.sites, False, caret=True)
        self.timer.stop()
        rec, self.recording = self.recording, None
        if self.native:
            self.native.ancillary("escape", None)
        self.cancel.hide()
        self.button.setText("Start dictation")
        self.button.setChecked(False)
        self.clock.setText("00:00")
        self.meter.sample()
        try:
            useful = rec.stop(cancel)
        finally:
            self.finish_media()
        if not useful and not self.jobs:
            self.result("", "Canceled" if cancel else "No speech detected")
            return
        self.lock(True)
        self.status.setText("Transcribing…")
        self.overlay.thinking()
        if not useful:
            self.flush_finished()
            return
        if (self.route == "original" and self.origin_ready and not self.editing
                and integration.supports_cursor(self.info) and self.native.target() != self.destination):
            self.native.focus(self.destination)
        selected = self.edit_cursor.selectedText().replace("\u2029", "\n")
        self.editor_input = (selected or self.draft_before) if self.editing and not self.external else ""
        # Snapshot each turn before another shortcut can change the UI state.
        job = SimpleNamespace(recording=rec, capture=self.capture, info=self.info, rules=self.rules,
                              route=self.route, stop_target=target, end_capture=end_capture,
                              override=dict(self.override), last=self.last, explicit=self.explicit,
                              external=self.external, editor_input=self.editor_input, turn_data=self.turn_data,
                              destination=self.destination, quick=self.quick, draft_before=self.draft_before,
                              edit_cursor=self.edit_cursor)
        self.jobs.append(job)
        if len(self.jobs) == 1:
            self.start_next()
        self.flush_finished()

    def start_next(self):
        job = self.jobs[0]
        worker(self.processed, lambda: self.process_turn(job))

    def flush_finished(self):
        if self.finished is not None:
            data, self.finished = self.finished, None
            self.deliver(data)

    def process_turn(self, job):
        rec = job.recording
        try:
            try:
                info = job.capture.result(timeout=4) if job.capture else job.info
            except TimeoutError:
                info = {"unavailable": True}
            if info.get("password") or info.get("unavailable"):
                if rec.live:
                    rec.live.cancel()
                if rec.prepared:
                    rec.prepared.cancel()
                if info.get("password"):
                    return {"error": "Protected field. No insertion made."}
                text = self.model.local(rec.pcm, job.turn_data["auto"], job.turn_data["words"])
                return dict(text=text, raw=text, status="On device", info=info, previous="")
            if rec.live and rec.defer_live:
                rec.live.feed(rec.pcm, final=True)
            draft = info.get("selected", "") or job.editor_input
            if len(draft) > 10000:
                if rec.prepared:
                    rec.prepared.cancel()
                return {"error": "Select a shorter passage to edit."}
            last = job.last
            if last and not integration.matches(dict(last["info"], selected=""), info):
                last = None
            if job.explicit and job.external and not draft and not last:
                if rec.prepared:
                    rec.prepared.cancel()
                return {"error": "The original field is unavailable. Edit the draft in Cadence."}
            recent = last["current"] if last else ""
            if job.explicit and recent and not draft:
                draft = recent
            warnings = []
            # The starting snapshot owns edits. A newly focused selection
            # must never become the subject of a rewrite or replacement.
            destination_info = info
            if not draft and job.route == "follow" and job.end_capture:
                try:
                    destination_info = job.end_capture.result(timeout=4)
                except TimeoutError:
                    destination_info = {}
            options = dict(job.turn_data, editing=bool(draft), on_style=lambda: self.styling.emit(job),
                           on_review=warnings.append)
            style = writing.resolve(job.rules, destination_info.get("app", ""), destination_info.get("host", ""))
            style.update(job.override)
            text, raw, status, follow = self.model.process(rec, options, style, draft, recent)
            # Fast transcription may finish before Windows sees the last
            # modifier release. Wait in the worker, before rechecking focus.
            if sys.platform == "win32" and job.external and self.native:
                deadline = time.monotonic() + .4
                while self.native.modifiers_down() is True and time.monotonic() < deadline:
                    time.sleep(.02)
            replace = bool(recent and (follow or job.explicit) and not info.get("selected"))
            if not (draft or follow) and job.route in ("follow", "original"):
                if ((job.route == "follow" and not job.end_capture)
                        or not integration.supports_cursor(destination_info)):
                    warnings.append("Could not verify the insertion point. Check the destination.")
                else:
                    if job.route == "follow":
                        job.destination = job.stop_target
                    info = dict(destination_info, pinned=True)
            return dict(text=text, raw=text if draft or follow else raw, status=status,
                        info=info, previous=recent if replace else "", edited=bool(draft or follow),
                        review=" ".join(warnings))
        except engine.EngineError as exc:
            return {"error": str(exc)}
        finally:
            rec.close_editor()

    def show_styling(self, job):
        if not self.recording and self.jobs and self.jobs[0] is job:
            self.overlay.label.setText("Styling…")
            self.overlay.pill.place(self.overlay.monitor)
            self.status.setText("Applying writing style on device…")

    def deliver(self, data):
        if self.recording:
            # Never change focus or replace the pill while another turn is active.
            self.finished = data or {"error": "Transcription failed. Please retry."}
            return
        if self.jobs:
            job = self.jobs.popleft()
            self.destination, self.quick = job.destination, job.quick
            self.edit_cursor, self.editor_input = job.edit_cursor, job.editor_input
            self.draft_before = job.draft_before
            if self.pending:
                self.review_action("save")
            self.dismiss()
        self.show_result(data)
        if self.jobs:
            self.dismiss()
            self.lock(True)
            self.status.setText(f"Transcribing · {len(self.jobs)} remaining")
            self.start_next()

    def show_result(self, data):
        if not data or data.get("error"):
            self.result("", data["error"] if data else "Transcription failed. Please retry.")
            return
        self.info, self.previous = data["info"], data["previous"]
        self.raw = data["raw"]
        self.result(data["text"], data["status"], data.get("review", ""),
                    edited=bool(data.get("edited")))

    def lock(self, busy):
        self.busy = busy
        self.button.setEnabled(not busy)
        for control in (self.paste, self.provider, self.cloud, self.capture_key, self.key,
                        self.apply_key, self.shortcut_badge, self.provider_badge, self.settings_button, self.api):
            control.setEnabled(not busy and not self.recording)
        self.refresh_tools()
        self.options.setEnabled(not busy and not self.recording)
        self.draft.setReadOnly(bool(busy or self.recording))
        self.start_action.setEnabled(not busy and not self.recording)
        self.finish_action.setEnabled(bool(self.recording))
        self.cancel_action.setEnabled(bool(self.recording))

    def result(self, text, status, review="", *, edited=False):
        self.overlay.hide()
        self.lock(False)
        self.status.setText(status)
        if not text:
            if status in ("On device", "No speech detected"):
                self.status.setText("Ready")
            elif status != "Canceled":
                self.present()
            return
        if not edited and text.strip():
            kind = ("quick" if self.quick else
                    "cursor" if self.destination and self.destination[0] != os.getpid() else "dictate")
            self.record_history(text, kind)
        if self.quick:
            QApplication.clipboard().setText(text)
            self.status.setText("Copied")
            return
        raw = getattr(self, "raw", text)
        if self.destination and self.destination[0] != os.getpid():
            previous = getattr(self, "previous", "")
            if self.paste.isChecked():
                self.insert_reason = review
                paragraphs = "\n" in text or "\r" in text
                if not review and paragraphs and not integration.supports_paragraphs(self.info):
                    self.insert_reason = "Multiple lines. Cadence could not verify an editable text field."
                if not self.insert_reason and self.insert(text, self.info, previous):
                    self.after_insert(text, raw, previous)
                    return
                if self.info and not self.info.get("unavailable"):
                    self.pending = dict(text=text, raw=raw, previous=previous,
                                        destination=self.destination, info=self.info)
                    target = self.native.target()
                    if (target and target != self.destination and target[0] != os.getpid()
                            and not previous and not self.info.get("selected")):
                        here = integration.context(target, self.sites, False, caret=True)
                        if integration.supports_cursor(here) and self.native.target() == target:
                            self.pending["here"] = target, dict(here, pinned=True)
                    self.review.start(self.overlay.monitor, text, raw, self.insert_reason,
                                      here="here" in self.pending)
                    self.status.setText(self.insert_reason)
                    return
            self.append_draft(text, raw)
            self.status.setText("Cadence could not verify the original field. Copy your text here."
                                if self.paste.isChecked() else "Automatic paste is off. Copy your text here.")
            self.present()
            return
        self.append_draft(text, raw, getattr(self, "editor_input", ""))
        self.present()

    def after_insert(self, text, raw, previous):
        if self.pref("toolbar") and not self.jobs:
            # The caret has advanced. Undo verifies the actual inserted text.
            info = dict(self.info)
            info.pop("pinned", None)
            self.recent = dict(target=self.destination, text=text, raw=raw, current=text,
                               original=previous or self.info.get("selected", ""), info=info,
                               undone=False, show_raw=False)
            self.actions.start()

    def review_action(self, command):
        item = self.pending
        if not item:
            return
        if command == "here" and "here" in item:
            self.destination, self.info = item["here"]
            if self.insert(item["text"], self.info):
                self.review_action("dismiss")
                self.after_insert(item["text"], item["raw"], "")
            else:
                self.review.reason.setText(self.insert_reason)
            return
        if command == "insert":
            self.review.insert.setEnabled(False)
            self.review.here.setEnabled(False)
            if self.native.target() != item["destination"]:
                self.native.focus(item["destination"])
            QTimer.singleShot(250, lambda: self.retry_insert(item))
            return
        self.pending = None
        self.review.hide()
        if command in ("copy", "raw"):
            QApplication.clipboard().setText(item["raw" if command == "raw" else "text"])
            self.status.setText("Copied")
        elif command in ("editor", "save"):
            self.append_draft(item["text"], item["raw"])
            if command == "editor":
                self.present()
        else:
            self.status.setText("Ready")

    def retry_insert(self, item):
        if self.pending is not item:
            return
        self.info, self.destination = item["info"], item["destination"]
        if self.insert(item["text"], self.info, item["previous"], confirmed=True):
            self.review_action("dismiss")
            self.after_insert(item["text"], item["raw"], item["previous"])
        else:
            self.review.reason.setText(self.insert_reason)
            self.review.insert.setEnabled(True)
            self.review.here.setEnabled(True)

    def append_draft(self, text, raw, original=""):
        cursor = self.draft.textCursor()
        if original and self.draft.toPlainText() == self.draft_before:
            cursor = self.edit_cursor
            if not cursor.hasSelection():
                cursor.select(QTextCursor.Document)
        else:
            cursor.movePosition(QTextCursor.End)
            if cursor.position():
                cursor.insertText("\n\n")
        start = cursor.selectionStart()
        if text != raw:
            cursor.beginEditBlock()
            cursor.insertText(raw)
            cursor.endEditBlock()
            cursor.setPosition(start, QTextCursor.KeepAnchor)
        cursor.beginEditBlock()
        cursor.insertText(text)
        cursor.endEditBlock()
        self.draft.setTextCursor(cursor)

    def insert(self, text, info, previous="", *, confirmed=False):
        self.insert_reason = "The original window is no longer focused."
        if self.native.target() != self.destination or info.get("unavailable"):
            return False
        if info:
            if info.get("selected") and not info.get("field"):
                self.insert_reason = "Cadence could not verify the selected text field."
                return False
            current = integration.recheck(self.destination, info, self.pref("selection"))
            if self.native.target() != self.destination:
                return False
            reason = integration.mismatch(info, current)
            if reason:
                self.insert_reason = reason
                return False
            if info.get("pinned") and (not integration.supports_cursor(current)
                                       or current["caret"] != info["caret"]):
                self.insert_reason = "The cursor moved or is no longer available."
                return False
            if (not confirmed and ("\n" in text or "\r" in text) and
                    not (integration.supports_paragraphs(info) and integration.supports_paragraphs(current))):
                self.insert_reason = "Multiple lines. Cadence could not verify an editable text field."
                return False
        clipboard = QApplication.clipboard()
        version = self.native.clipboard_version
        initial = version()
        old = None
        if text and self.pref("restore"):
            # Back-to-back dictations share the original snapshot until the
            # clipboard changes independently or the last timer restores it.
            pending = self.clipboard_pending
            if pending and pending[0] == initial:
                old = pending[1]
            else:
                try:
                    old = clipboard_snapshot(clipboard)
                except (RuntimeError, TypeError, MemoryError):
                    old = None
            if old is None:
                self.insert_reason = "Cadence could not preserve your clipboard. Use Copy to replace it."
                return False
        if previous:
            self.insert_reason = "Cadence could not verify the previous insertion."
            if not info.get("field") or "\n" in previous or len(previous.encode("utf-16-le")) > 1024:
                return False
            if not self.native.select_previous(count_steps(previous)):
                return False
            # Never replace unverified text. Some applications lack accessible selections.
            time.sleep(.05)
            check = integration.context(self.destination, bool(info.get("host")))
            if not integration.matches(dict(info, selected=previous), check) or self.native.target() != self.destination:
                return False
        if not text:
            return self.native.erase() if previous else False
        if version() != initial or self.native.target() != self.destination:
            self.insert_reason = "The clipboard or destination changed before paste."
            return False
        self.insert_reason = "Paste was blocked. Check focus, permissions and shortcut keys."
        # Windows can return CRLF for a clipboard string supplied with LF.
        def still_ours():
            return clipboard.text().replace("\r\n", "\n") == text.replace("\r\n", "\n")

        clipboard.setText(text)
        if not still_ours():
            self.insert_reason = "The clipboard was busy. Try inserting again."
            return False
        pending = (version(), old)
        self.clipboard_pending = pending if old is not None and old != text else None

        def restore():
            if self.clipboard_pending is not pending:
                return
            self.clipboard_pending = None
            if version() == pending[0] and still_ours() and version() == pending[0]:
                if isinstance(old, QMimeData):
                    clipboard.setMimeData(old)
                else:
                    clipboard.setText(old)

        if self.native.target() != self.destination or not self.native.paste():
            restore()
            return False
        if self.clipboard_pending:
            QTimer.singleShot(650, restore)
        return True

    def dismiss(self):
        self.actions.timer.stop()
        self.actions.hide()
        self.recent = None

    def copy_recent(self):
        if self.recent:
            QApplication.clipboard().setText(self.recent["current"] or self.recent["text"])
            self.dismiss()

    def rewrite(self, command):
        item = self.recent
        if not item or self.busy or self.recording:
            return
        undone, raw = item["undone"], item["show_raw"]
        if command == "undo":
            undone = not undone
        else:
            raw = not raw
        value = item["original"] if undone else item["raw"] if raw else item["text"]
        self.destination = item["target"]
        info = dict(item["info"], selected="")
        if not info.get("field") or not self.insert(value, info, item["current"]):
            self.append_draft(value or item["text"], value or item["text"])
            self.status.setText("Could not verify the previous insertion. Review the draft here.")
            self.dismiss()
            self.present()
            return
        item.update(current=value, undone=undone, show_raw=raw)
        self.actions.start()

    def polish(self, instruction):
        if self.pending:
            self.review_action("editor")
            return
        if self.busy or self.recording or not self.draft.toPlainText().strip():
            return
        self.edit_cursor = self.draft.textCursor()
        self.draft_before = self.draft.toPlainText()
        self.editor_input = self.edit_cursor.selectedText().replace("\u2029", "\n") or self.draft_before
        self.destination = None
        self.quick = False
        self.lock(True)
        self.status.setText("Editing on device…")
        words = self.settings.value("words", "")
        def work():
            try:
                text = engine.revise(self.editor_input, instruction, words)
                return dict(text=text, raw=text, status="Edited on device", previous="", info={}, edited=True)
            except engine.EngineError as exc:
                return {"error": str(exc)}
        worker(self.processed, work)
