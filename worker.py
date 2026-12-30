"""Private stdin/stdout link to GNOME Shell. A single consumer preserves order."""
from concurrent.futures import ThreadPoolExecutor
from functools import partial
import json
from queue import Queue
import sys
from threading import Thread
import time
from gi.repository import GLib

import engine
import gemini_live
import preferences
import websites
import writing
from audio import METER_MS, Recorder


def send(kind, ident, **values):
    print(json.dumps(dict(kind=kind, id=ident, **values)), flush=True)
    return False


def send_result(ident, text, heard, warning, edit):
    send("result", ident, text=text, transcript=heard, warning=warning, edit=edit)
    return False


def recording_style(settings, host):
    context = settings["context"]
    style = writing.effective(settings, context.get("appId", ""), host)
    for field in ("tone", "emojis"):
        if field in context:
            style[field] = context[field]
    return style


class Worker:
    def __init__(self, recorder):
        self.recorder = recorder
        self.active = None
        self.editor = None
        self.previewing = False
        self.jobs = Queue()
        self.sites = ThreadPoolExecutor(max_workers=2, thread_name_prefix="website")
        self.loop = GLib.MainLoop()
        Thread(target=self.consume, daemon=True).start()

    def recheck_site(self, pid, timeout=0.9):
        # Bound AT-SPI re-checks so a slow browser page cannot stall insertion.
        deadline = time.monotonic() + timeout
        for attempt in range(2):
            remaining = deadline - time.monotonic()
            if attempt and remaining <= 0.05:
                break
            future = self.sites.submit(websites.lookup, pid)
            try:
                host = future.result(timeout=max(0.05, remaining))
            except TimeoutError:
                return ""
            if host:
                return host
        return ""

    def consume(self):
        while True:
            ident, audio, settings, prepared, editor = self.jobs.get()
            try:
                provider = settings.get("provider", "local")
                if provider != "local" and preferences.load()["provider"] != provider:
                    provider = "local"
                    if editor:
                        editor.cancel()
                        editor = None
                    if prepared:
                        prepared.cancel()
                        prepared = None
                context = settings.get("context", {})
                draft = context.get("text", "")
                edit = bool(draft and context.get("edit"))
                lookup = settings.pop("site_lookup", None)
                host = lookup.result() if lookup else ""
                style = recording_style(settings, host)
                text, heard, warning = engine.process(
                    audio, "edit" if edit else "quick", draft=draft if edit else "",
                    language="auto" if settings["auto"] else "en", clean=settings["clean"],
                    words=settings["words"], provider=provider, prepared=prepared,
                    style=style, fast_light=settings.get("fast_light", True), editor=editor,
                    on_style=lambda: GLib.idle_add(send, "styling", ident),
                    on_fallback=lambda notice: GLib.idle_add(partial(send, "fallback", ident, message=notice)),
                    check_follow_up=bool(draft and not edit))
                if draft and not edit and engine.follow_up(heard):
                    text = engine.voice_revision(draft, heard, settings["words"])
                    edit = True
                # GNOME focus can stay on one window while Chrome changes sites.
                if host:
                    # A temporarily empty accessibility tree is common during page updates.
                    current = self.recheck_site(context["pid"])
                    if current != host:
                        warning = "Website changed or unavailable. Check the destination before inserting."
                elif settings.get("site_was_known"):
                    warning = "Website unavailable when recording stopped. Check the destination before inserting."
                if not edit and text and text.strip():
                    preferences.append_history(text, "cursor")
                GLib.idle_add(send_result, ident, text, heard, warning, edit)
            except engine.NoSpeechError:
                GLib.idle_add(send, "discard", ident)
            except engine.EngineError as exc:
                GLib.idle_add(lambda i=ident, msg=str(exc): send("error", i, message=msg))
            except Exception:
                GLib.idle_add(lambda i=ident: send("error", i, message="Dictation failed."))
            finally:
                if editor:
                    editor.cancel()
                del audio, prepared, settings, editor
                draft = context = text = heard = lookup = host = style = None
                self.jobs.task_done()

    def preview(self, ident, pcm, language):
        try:
            text = engine.transcribe(engine.wav_bytes(pcm), language)
        except Exception:
            # This optional preview must never interrupt final dictation.
            text = ""
        GLib.idle_add(self.show_preview, ident, text)

    def show_preview(self, ident, text):
        self.previewing = False
        if self.active == ident and text:
            send("preview", ident, text=text[-4096:])
        return False

    def tone_scope(self):
        if not self.settings.get("remember_tones"):
            return None
        app = self.settings["context"].get("appId", "")
        if websites.is_browser(app):
            # An unidentified tab must never turn a site choice into a browser-wide rule.
            return "site" if self.site_host else None
        return "app" if app.endswith(".desktop") else None

    def show_status(self, ident):
        if self.active != ident:
            return False
        settings = self.settings
        context = settings["context"]
        host = self.site_host
        defaults = {"accent": preferences.DEFAULT_ACCENT, "border": True, "shimmer": True}
        appearance = {k: settings.get(k, v) for k, v in defaults.items()}
        appearance["captionLines"] = settings.get("caption_lines", 6)
        appearance["recordingMode"] = settings.get("recording_mode", "both")
        appearance["destination"] = settings.get("destination", "review")
        # None means Chrome is still resolving. An empty host uses the app rule.
        if (host is not None or context.get("tone") or context.get("emojis")) and not context.get("edit"):
            appearance["tone"] = context.get("tone") or writing.tone_label(settings, context.get("appId", ""), host)
            if settings.get("clean", True):
                appearance["tones"] = list(writing.TONES)
                style = writing.effective(settings, context.get("appId", ""), host)
                appearance["emojis"] = context.get("emojis", style["emojis"])
                scope = self.tone_scope()
                if settings.get("carried_style"):
                    appearance["remember"] = "all"
                elif scope:
                    appearance["remember"] = scope
        send("cloud", ident, provider=settings.get("provider", "local"), appearance=appearance)
        return False

    def lookup_site(self, *, refresh=False, final=False):
        settings = self.settings
        context = settings["context"]
        previous = settings.pop("site_lookup", None)
        if previous:
            previous.cancel()
        pid = websites.browser_pid(context)
        if (not pid or not (settings.get("site_styles") or settings.get("remember_tones"))
                or not settings.get("clean") or context.get("edit")):
            self.site_host = ""
            return
        if not refresh:
            self.site_host = None
        self.next_site_check = time.monotonic() + 1
        lookup = settings["site_lookup"] = self.sites.submit(websites.lookup, pid)
        if not final:
            ident = self.active
            lookup.add_done_callback(lambda future: GLib.idle_add(self.site_ready, ident, future))

    def site_ready(self, ident, future):
        # A previous tab or window can finish resolving after the new one.
        if self.active != ident or self.settings.get("site_lookup") is not future:
            return False
        host = future.result()
        if self.site_host != host:
            self.site_host = host
            self.show_status(ident)
        return False

    def follow_app(self, target, *, final=False):
        context = self.settings["context"]
        if self.settings.get("destination") != "follow" or context.get("edit"):
            return
        app, pid = target.get("appId"), target.get("pid")
        if not isinstance(app, str) or type(pid) is not int:
            return
        if final and self.site_host and websites.browser_pid(context) == pid:
            self.settings["site_was_known"] = True
        context.update(appId=app, pid=pid)
        self.lookup_site(final=final)
        if not final:
            self.show_status(self.active)

    def tick(self):
        if self.active is None:
            return False
        # Switching Chrome tabs doesn't change the GNOME focus window. Keep
        # the pill current without blocking audio or overlapping site reads.
        lookup = self.settings.get("site_lookup")
        if (lookup and self.settings.get("destination") == "follow"
                and lookup.done() and time.monotonic() >= self.next_site_check):
            self.lookup_site(refresh=True)
        meter = self.recorder.meter
        send("level", self.active, value=max(meter.visual[-2], meter.visual[-1]))
        size = len(self.recorder.pcm)
        if self.settings.get("provider") == "live":
            self.prepared.feed(self.recorder.pcm)
            if (not self.jobs.unfinished_tasks and size >= engine.RATE * 1.2 and meter.peak >= 55
                    and self.site_host is not None and not self.settings["context"].get("edit")):
                self.editor = engine.prepare_live_style(
                    self.editor, self.settings, recording_style(self.settings, self.site_host))
            interim = self.prepared.preview
            if self.settings.get("preview") and interim and interim != self.last_preview:
                self.last_preview = interim
                send("preview", self.active, text=interim[-4096:])
        elif (self.settings.get("preview") and size >= self.next_preview and
                not self.previewing and not self.jobs.unfinished_tasks and max(meter.levels) > .12):
            self.next_preview = size + engine.RATE * 4
            self.previewing = True
            language = "auto" if self.settings["auto"] else "en"
            pcm = bytes(self.recorder.pcm[-engine.RATE * 2 * 10:])
            Thread(target=self.preview, args=(self.active, pcm, language), daemon=True).start()
        if size >= engine.RATE * 2 * engine.MAX_SECONDS:
            self.stop()
        return self.active is not None

    def stop(self, cancel=False, error=False):
        ident, self.active = self.active, None
        if ident is None:
            return
        GLib.source_remove(self.timer)
        self.recorder.stop()
        prepared, self.prepared = self.prepared, None
        editor, self.editor = self.editor, None
        settings, self.settings = self.settings, None
        self.site_host = None
        if cancel or error or len(self.recorder.pcm) < engine.RATE:
            if editor:
                editor.cancel()
            if prepared:
                prepared.cancel()
            self.recorder.pcm.clear()
            if error:
                send("error", ident, message="Microphone unavailable. Check Ubuntu Sound settings.")
            else:
                send("discard", ident)
            return
        try:
            audio = self.recorder.finish(prepared) if settings.get("provider") == "live" else self.recorder.finish()
        except engine.NoSpeechError:
            if editor:
                editor.cancel()
            if prepared:
                prepared.cancel()
            send("discard", ident)
            return
        except engine.EngineError as exc:
            if editor:
                editor.cancel()
            if prepared:
                prepared.cancel()
            send("error", ident, message=str(exc))
            return
        send("working", ident)
        self.jobs.put((ident, audio, settings, prepared, editor))

    def command(self, line):
        action, ident, *extra = line.split(maxsplit=2)
        ident = int(ident)
        if action == "start":
            if self.active is not None:
                self.stop(cancel=True)
            self.settings = dict(preferences.load())
            self.settings["context"] = json.loads(extra[0]) if extra else {}
            self.next_preview = engine.RATE * 3
            try:
                self.recorder.start(lambda: self.stop(error=True), self.stop,
                                    pause_media=self.settings.get("pause_media", True))
            except engine.EngineError as exc:
                send("error", ident, message=str(exc))
                return
            self.active = ident
            self.lookup_site()
            # Do not keep idle CLI sessions around behind a queue of older clips.
            provider = self.settings.get("provider", "local")
            if provider == "live":
                self.last_preview = ""
                self.prepared = gemini_live.LiveSession(self.settings, self.settings["context"].get("edit"))
            else:
                self.prepared = None if self.jobs.unfinished_tasks else engine.prepare(provider)
            self.show_status(ident)
            self.timer = GLib.timeout_add(METER_MS, self.tick)
        elif self.active == ident and action == "focus" and extra:
            self.follow_app(json.loads(extra[0]))
        elif self.active == ident and action == "carry" and extra:
            enabled = json.loads(extra[0])
            context = self.settings["context"]
            if (type(enabled) is not bool or context.get("edit") or self.site_host is None
                    or not self.settings.get("clean", True)):
                return
            style = writing.effective(self.settings, context.get("appId", ""), self.site_host)
            # Toggle off for future recordings without changing this recording.
            for field in ("tone", "emojis"):
                context.setdefault(field, style[field])
            pair = writing.pair(context) if enabled else None
            try:
                if preferences.carry(pair, explicit=True):
                    self.settings["carried_style"] = pair
                    if enabled:
                        self.settings["remember_tones"] = False
                else:
                    send("notice", ident, message="Writing styles are paused.")
            except OSError:
                send("notice", ident, message="Could not save your style preference.")
            self.show_status(ident)
        elif self.active == ident and action in ("tone", "emojis") and extra:
            value = json.loads(extra[0])
            choices = writing.TONES if action == "tone" else writing.EMOJIS
            context = self.settings["context"]
            if (isinstance(value, str) and value in choices and self.settings.get("clean", True)
                    and not context.get("edit")):
                context[action] = value
                if self.settings.get("carried_style"):
                    pair = dict(self.settings["carried_style"], **{action: value})
                    try:
                        if preferences.carry(pair):
                            self.settings["carried_style"] = pair
                        else:
                            context.update(pair)
                            self.settings["carried_style"] = None
                    except OSError:
                        send("notice", ident, message="Could not save the style. It applies to this recording only.")
                elif self.tone_scope():
                    try:
                        if not preferences.remember_choice(context["appId"], self.site_host, action, value):
                            self.settings["remember_tones"] = False
                        else:
                            # A saved choice belongs to this destination, not
                            # to every app subsequently visited in this clip.
                            app = context["appId"]
                            rule = writing.resolve(self.settings, app, self.site_host)
                            rule[action] = context.pop(action)
                            key = "site_styles" if self.site_host else "app_styles"
                            self.settings[key][self.site_host or app] = rule
                    except OSError:
                        send("notice", ident, message="Could not save the style. It applies to this recording only.")
                self.show_status(ident)
        elif self.active == ident and action in ("stop", "cancel"):
            if action == "stop" and extra:
                self.follow_app(json.loads(extra[0]), final=True)
            self.stop(cancel=action == "cancel")

    def read(self):
        for line in sys.stdin:
            GLib.idle_add(self.command, line)
            del line
        GLib.idle_add(self.loop.quit)

    def run(self):
        if preferences.load().get("provider") == "live":
            gemini_live.prewarm_token()
        Thread(target=self.read, daemon=True).start()
        self.loop.run()
        if self.active is not None and self.prepared:
            self.prepared.cancel()
        if self.editor:
            self.editor.cancel()
        self.recorder.stop()


if __name__ == "__main__":
    Worker(Recorder()).run()
