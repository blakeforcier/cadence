"""A local, disposable Chromium composer using the ChatGPT XWayland window class."""
import subprocess
import time
from pathlib import Path

home = Path.home()
page = home / "editor.html"
page.write_text(r"""<!doctype html><meta charset="utf-8"><title>Ready</title>
<div contenteditable="true" id="prompt-textarea" role="textbox" aria-multiline="true"></div>
<div contenteditable="true" id="other" role="textbox" aria-multiline="true"></div>
<script>
const editor = document.getElementById('prompt-textarea');
editor.focus();
let pastes = 0, entered = false;
document.getElementById('other').onfocus = () => document.title = 'Switched';
document.onkeydown = event => {
    if (event.key === 'Enter') entered = true;
};
document.onpaste = event => {
    pastes++;
    const expected = 'Wikipedia local test\nSecond paragraph.';
    const plain = !event.clipboardData.files.length && event.clipboardData.getData('text/plain') === expected;
    setTimeout(() => {
        document.title = plain && pastes === 1 && !entered && editor.innerText === expected ?
            'Pasted once' : 'Unexpected paste';
    }, 100);
};
</script>""")
proc = subprocess.Popen([
    "google-chrome", f"--user-data-dir={home / 'fresh'}", "--ozone-platform=x11", "--class=Chatgpt",
    "--disable-background-networking", "--no-first-run", "--no-default-browser-check",
    "--password-store=basic", "--disable-sync", "--host-resolver-rules=MAP * ~NOTFOUND",
    f"--app={page.as_uri()}",
])
try:
    for _ in range(100):
        if (home / "success").exists():
            print("Wayland test passed for ChatGPT composer and image clipboard")
            break
        time.sleep(.1)
    else:
        raise RuntimeError("ChatGPT composer or clipboard assertion failed")
finally:
    proc.terminate()
    proc.wait(timeout=6)
