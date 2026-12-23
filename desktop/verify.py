"""Check the three portable archives without executing target binaries."""
from hashlib import sha256
from pathlib import Path
import plistlib
from zipfile import ZipFile

from build import MODEL, OUT, ROOT, TARGETS


def verify(name):
    archive = OUT / f"Cadence-{name}-preview2.zip"
    win = name.startswith("Windows")
    root = "Cadence/" if win else "Cadence.app/Contents/"
    code = root + ("app/" if win else "Resources/app/")
    with ZipFile(archive) as z:
        for path in z.namelist():
            if not win and path == "Cadence.app/":
                continue
            assert path.startswith(root) and ".." not in path.split("/"), path
            assert not any(item in path.split("/") for item in (
                ".runtime", ".env", ".git", "application_default_credentials.json",
                "credentials.json", "google-cloud", "client_secret.json")), path
            data = z.read(path)  # Also verifies CRC.
            assert str(Path.home()).encode() not in data, path
        for notice in (ROOT / "desktop/licenses").iterdir():
            assert z.read(code.removesuffix("app/") + "licenses/" + notice.name) == notice.read_bytes()
        import sys
        sys.path.insert(0, str(ROOT))
        import updates
        for relative in updates.COMPONENTS:
            assert z.read(code + relative) == (ROOT / relative).read_bytes(), relative
        assert z.read(code + "boot.py") == (ROOT / "desktop/boot.py").read_bytes()
        for path in ("hotkeys.py", "updates.py", "desktop/app.py", "desktop/native.py", "desktop/speech.py",
                     "desktop/Whisper-LICENSE.txt", "cadence.svg", "gemini_live.py"):
            assert z.read(code + path) == (ROOT / path).read_bytes(), path
        assert sha256(z.read(code + "desktop/" + MODEL.name)).digest() == sha256(MODEL.read_bytes()).digest()
        if win:
            assert z.read(root + "Cadence.exe")[:2] == b"MZ"
            z.getinfo(root + "python312.dll")
            z.getinfo(root + "Lib/site-packages/PySide6/plugins/platforms/qwindows.dll")
        else:
            info = plistlib.loads(z.read(root + "Info.plist"))
            assert info["NSMicrophoneUsageDescription"]
            path = root + "MacOS/" + info["CFBundleExecutable"]
            assert z.getinfo(path).external_attr >> 16 & 0o111
            cpu = 0x100000C if "Silicon" in name else 0x1000007
            for binary in (path, root + "lib/libpython3.12.dylib",
                           root + "lib/python3.12/site-packages/_pywhispercpp.cpython-312-darwin.so"):
                assert int.from_bytes(z.read(binary)[4:8], "little") == cpu, binary
            z.getinfo(root + "lib/python3.12/site-packages/PySide6/Qt/plugins/platforms/libqcocoa.dylib")
    with archive.open("rb") as stream:
        import hashlib
        return f"{hashlib.file_digest(stream, 'sha256').hexdigest()}  {archive.name}"


if __name__ == "__main__":
    checks = [verify(name) for name in TARGETS]
    (OUT / "Cadence-preview2-SHA256.txt").write_text("\n".join(checks) + "\n")
    print(*checks, sep="\n")
