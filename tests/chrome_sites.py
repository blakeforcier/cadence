"""Two local test sites in one disposable Chrome window, under tests/wayland.sh."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
from queue import Queue
import subprocess
from threading import Thread

received = Queue()


class Page(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(b"""<!doctype html><title>Same title</title>
            <textarea autofocus oninput="fetch('/result',{method:'POST',body:this.value})"></textarea>""")

    def do_POST(self):
        text = self.rfile.read(int(self.headers["Content-Length"])).decode()
        received.put((self.headers["Host"].split(":")[0], text))
        self.send_response(204)
        self.end_headers()


with ThreadingHTTPServer(("127.0.0.1", 0), Page) as server:
    Thread(target=server.serve_forever, daemon=True).start()
    targets = [("mail.example.test", "Formal"), ("messages.example.test", "Personal")]
    follow = os.getenv("CADENCE_TEST_SITES") == "follow"
    chrome = subprocess.Popen([
        "google-chrome", "--ozone-platform=wayland", "--disable-background-networking",
        "--enable-wayland-ime", "--wayland-text-input-version=3",
        "--user-data-dir=" + str(Path.home() / "test-chrome"), "--no-first-run",
        "--no-default-browser-check", "--password-store=basic", "--no-proxy-server",
        "--host-resolver-rules=MAP *.example.test 127.0.0.1",
        *(f"http://{host}:{server.server_port}/inbox" for host, _ in targets),
    ])
    try:
        if follow:
            import gi
            gi.require_version("Gtk", "4.0")
            from gi.repository import Gtk, GLib
            app = Gtk.Application(application_id="com.t3tools.T3Code")
            app.register()
            window = Gtk.ApplicationWindow(application=app, title="Start dictation")
            window.set_child(Gtk.TextView())
            loop = GLib.MainLoop()
            GLib.timeout_add(2300, window.present)
            GLib.timeout_add(100, lambda: received.empty() or loop.quit())
            GLib.timeout_add(12000, loop.quit)
            loop.run()
            assert not window.get_child().get_buffer().props.text
            assert received.get(timeout=1) == (targets[1][0], "Personal/Moderate/Friendly")
        else:
            for expected in targets:
                actual = received.get(timeout=14)
                assert expected == actual, actual
        import preferences
        saved = preferences.load()
        assert not saved["app_styles"]
        assert {host: rule["tone"] for host, rule in saved["site_styles"].items()} == dict(targets)
        print("Wayland test passed for website styles in two Chrome tabs")
    finally:
        chrome.terminate()
        chrome.wait(timeout=5)
