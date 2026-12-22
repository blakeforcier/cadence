"""User-session launcher shipped in the Cadence Setup Debian package."""
import os
from pathlib import Path
import platform
import shutil
import signal
import subprocess
import tempfile
from threading import Thread

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib, Gtk

SOURCE = Path(__file__).resolve().parent
APP = Path(GLib.get_user_data_dir()) / "cadence-dictation"
MODELS = APP / ".runtime/models"
SIZES = {"Speech model": ("whisper.bin", 574041195), "Writing model": ("editor.gguf", 2497281120)}
STAGES = ["Ubuntu packages", *SIZES, "Google Cloud CLI", "Desktop integration"]
HELP = {
    "Ubuntu packages": "Check your internet connection and enable Universe in Software & Updates.",
    "Speech model": "Check your connection to Hugging Face and your available disk space.",
    "Writing model": "Check your connection to Hugging Face and your available disk space.",
    "Google Cloud CLI": "Check your connection to Google and Ubuntu’s package servers.",
    "Desktop integration": "Check that your home folder is writable and has space available.",
}


def preflight():
    info = platform.freedesktop_os_release()
    if os.geteuid() == 0:
        return "Open Cadence Setup from Applications as your regular desktop user."
    if (info.get("ID"), info.get("VERSION_ID"), platform.machine()) != ("ubuntu", "26.04", "x86_64"):
        return "Cadence requires Ubuntu 26.04 LTS on an Intel or AMD 64-bit computer."
    if not shutil.which("gnome-shell") or "GNOME Shell 50" not in subprocess.check_output(
            ["gnome-shell", "--version"], text=True):
        return "This installer requires the Ubuntu GNOME 50 desktop for F10 dictation."
    MODELS.mkdir(parents=True, exist_ok=True)
    needed = 1_400_000_000
    for filename, size in SIZES.values():
        saved = max((p.stat().st_size for p in MODELS.glob(filename + "*")
                     if p.name in (filename, filename + ".part") and p.is_file()), default=0)
        needed += max(0, size - saved)
    if shutil.disk_usage(APP).free < needed:
        return f"Free up space and try again. Setup needs about {needed / 1e9:.1f} GB available."


class Setup(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="io.github.cadence.Setup")
        self.window = None
        self.running = self.cancelled = self.ready = False
        self.process = None
        self.stage = STAGES[0]

    def do_activate(self):
        if self.window:
            self.window.present()
            return
        self.window = Gtk.ApplicationWindow(application=self, title="Cadence Setup",
                                            default_width=460, resizable=False)
        self.window.connect("close-request", self.close_setup)
        self.window.add_css_class("setup")
        css = Gtk.CssProvider()
        css.load_from_data(b"""
            .setup, .setup headerbar {background: #080b09; color: #f4faf6; box-shadow:none;}
            .setup .title {font-size: 23px; font-weight: bold;}
            .setup .body {color: #c0cdc4; line-height: 1.35;}
            .setup .primary {background: #54e68e; color: #032710; font-weight: bold;
                             border: none; box-shadow: none; text-shadow: none; padding: 10px 25px;}
            .setup .primary:hover {background: #86f7b3;}
            .setup progressbar progress {background: #54e68e; border: 0; min-width: 3px;}
        """)
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css, 800)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16, margin_start=32,
                      margin_end=32, margin_top=18, margin_bottom=32)
        self.window.set_child(box)
        logo = Gtk.Image.new_from_file(str(SOURCE / "cadence.svg"))
        logo.set_pixel_size(68)
        box.append(logo)
        self.heading = Gtk.Label(css_classes=["title"])
        self.detail = Gtk.Label(wrap=True, max_width_chars=46, justify=Gtk.Justification.CENTER,
                                css_classes=["body"])
        self.progress = Gtk.ProgressBar(visible=False)
        self.action = Gtk.Button(halign=Gtk.Align.CENTER, css_classes=["primary"])
        self.action.connect("clicked", self.clicked)
        for child in (self.heading, self.detail, self.progress, self.action):
            box.append(child)
        if (APP / "cadence.py").is_file():
            self.show_page("Update Cadence", "Setup checks your existing models and installs this version "
                           "for your account. Save any drafts and close Cadence first.", "Update")
        else:
            self.show_page("Set up Cadence", "Dictate with F10 and edit on your computer. Setup downloads "
                           "about 3.4 GB of speech and writing models, Ubuntu tools and Google Cloud CLI. "
                           "Cloud processing stays off until you choose it.", "Install Cadence")
        self.window.present()

    def show_page(self, title, message, action):
        self.heading.set_text(title)
        self.detail.set_text(message)
        self.action.set_label(action)
        self.action.set_sensitive(True)
        self.progress.set_visible(False)

    def close_setup(self, *_):
        if self.running:
            self.cancel()
            return True
        return False

    def cancel(self):
        if self.stage == STAGES[-1] or self.cancelled:
            return
        self.cancelled = True
        self.action.set_sensitive(False)
        self.detail.set_text("Stopping setup…")
        if self.process:
            try:
                os.killpg(self.process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass

    def clicked(self, *_):
        if self.ready:
            subprocess.Popen(["/usr/bin/python3", str(APP / "cadence.py")])
            self.quit()
            return
        if self.running:
            self.cancel()
            return
        try:
            problem = preflight()
        except (OSError, subprocess.SubprocessError):
            problem = "Check your Ubuntu installation and permission to write to your home folder."
        if problem:
            self.show_page("Can’t start setup", problem, "Try again")
            return
        self.running, self.cancelled = True, False
        self.stage = STAGES[0]
        self.progress.set_fraction(0)
        self.progress.set_visible(True)
        self.action.set_label("Cancel")
        self.tick()
        GLib.timeout_add(250, self.tick)
        Thread(target=self.install, daemon=True).start()

    def tick(self):
        if not self.running:
            return False
        if self.cancelled:
            return True
        stage = self.stage
        self.action.set_sensitive(stage != STAGES[-1])
        self.heading.set_text(stage)
        step = f"Step {STAGES.index(stage) + 1} of {len(STAGES)}"
        if stage in SIZES:
            name, size = SIZES[stage]
            try:
                current = (MODELS / (name + ".part")).stat().st_size
            except OSError:
                current = size if (MODELS / name).is_file() else 0
            self.progress.set_fraction(min(1, current / size))
            status = "Verifying…" if current >= size else f"{current / 1e6:.0f} of {size / 1e6:.0f} MB"
        else:
            self.progress.pulse()
            status = "Finishing up…" if stage == STAGES[-1] else "Downloading and installing…"
        self.detail.set_text(f"{step}  ·  {status}")
        return True

    def install(self):
        success = False
        try:
            # Only bundled files go into this private work directory. Keep large
            # downloads in place across retries, with no second copy of the models.
            with tempfile.TemporaryDirectory(dir=APP, prefix=".setup-") as folder:
                work = Path(folder)
                shutil.copytree(SOURCE, work, dirs_exist_ok=True)
                (work / ".runtime").mkdir()
                (work / ".runtime/models").symlink_to(MODELS, target_is_directory=True)
                if not self.cancelled:
                    with subprocess.Popen([str(work / "install.sh")], cwd=work,
                                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                          text=True, errors="replace", start_new_session=True) as proc:
                        self.process = proc
                        if self.cancelled:
                            os.killpg(proc.pid, signal.SIGTERM)
                        for line in proc.stdout:
                            stage = line.strip().removeprefix("Cadence: ")
                            if stage in STAGES:
                                self.stage = stage
                        success = proc.wait() == 0
        except OSError:
            pass
        finally:
            self.process = None
            GLib.idle_add(self.finished, success)

    def finished(self, success):
        self.running = False
        self.ready = success
        if success:
            self.show_page("Cadence is ready", "Open the editor now. For F10 and the top bar, sign out "
                           "of Ubuntu and back in once after your first install.", "Open Cadence")
        elif self.cancelled:
            self.show_page("Setup paused", "Reopen Cadence Setup any time to resume the model downloads.",
                           "Resume setup")
        else:
            self.show_page("Setup couldn’t finish", self.stage + " failed. " + HELP[self.stage], "Try again")
        return False


if __name__ == "__main__":
    raise SystemExit(Setup().run())
