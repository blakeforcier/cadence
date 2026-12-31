"""Build the signed code-only channel on protected push events."""
import hashlib
import io
import json
import os
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import updates

LINUX = """update.py updates.py worker.py prompt_check.py websites.py writing.py audio.py media.py engine.py editor_server.py
gemini.py antigravity_acp.py preferences.py widgets.py settings_ui.py styles_ui.py cadence.py
shortcuts.py style.css""".split()


def build(sequence, commit, key):
    names = set(LINUX).union(updates.DESKTOP, updates.COMPONENTS)
    # Preview 2 checks only its original six files when deciding to restart.
    components = hashlib.sha256()
    for path in updates.COMPONENTS:
        components.update(hashlib.sha256(Path(path).read_bytes()).digest())
    names.update(p.as_posix() for p in Path("extension").rglob("*")
                 if p.suffix in (".svg", ".png", ".js", ".css", ".json", ".xml"))
    buf = io.BytesIO()
    with ZipFile(buf, "w", ZIP_DEFLATED) as out:
        out.writestr("manifest.json", json.dumps(dict(format=1, sequence=sequence, commit=commit)))
        for name in sorted(names):
            data = Path(name).read_bytes()
            if name == "desktop/app.py":
                data += f"\n# Desktop modules {components.hexdigest()}\n".encode()
            if name.endswith(".py"):
                compile(data, name, "exec")
            out.writestr(name, data)
    payload = buf.getvalue()
    packet = key.sign(payload) + payload
    updates.verify(packet)
    return packet


if __name__ == "__main__":
    key = Ed25519PrivateKey.from_private_bytes(bytes.fromhex(os.environ.pop("SIGNING_KEY")))
    Path("cadence-v1.bin").write_bytes(build(int(os.environ["GITHUB_RUN_NUMBER"]), os.environ["GITHUB_SHA"], key))
