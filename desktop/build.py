"""Cross-package private Cadence previews on Linux with uv, Zig and Python 3.12."""
from hashlib import sha256
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.request import urlopen

from PIL import Image
from PySide6.QtGui import QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CACHE = ROOT / ".runtime/port"
OUT = ROOT / "dist"
MODEL = CACHE / "ggml-base.en.bin"
TARGETS = {
    "Windows-x64": ("x86_64-pc-windows-msvc", "x86_64"),
    "Mac-Apple-Silicon": ("aarch64-apple-darwin", "aarch64"),
    "Mac-Intel": ("x86_64-apple-darwin", "x86_64"),
}


def run(*args, cwd=ROOT):
    subprocess.run(args, check=True, cwd=cwd, env=dict(os.environ, MACOSX_DEPLOYMENT_TARGET="14.0"))


def icons(folder):
    image = QImage(1024, 1024, QImage.Format.Format_ARGB32)
    image.fill(0)
    painter = QPainter(image)
    QSvgRenderer(str(ROOT / "cadence.svg")).render(painter)
    painter.end()
    image.save(str(folder / "cadence.png"))
    with Image.open(folder / "cadence.png") as img:
        img.save(folder / "Cadence.icns")
        img.save(folder / "Cadence.ico")


def build(name, folder):
    platform, arch = TARGETS[name]
    win = name.startswith("Windows")
    runtime = f"cpython-3.12.16-{'windows' if win else 'macos'}-{arch}-none"
    run("uv", "python", "install", "--no-bin", "-i", CACHE / "python", runtime)
    bundle = folder / ("Cadence" if win else "Cadence.app")
    base = bundle if win else bundle / "Contents"
    resources = base if win else base / "Resources"
    app = resources / "app"
    code = app / "desktop"
    code.mkdir(parents=True)
    # Never include a working tree, user settings, or the Ubuntu runtime.
    python = CACHE / "python" / runtime
    if win:
        for item in [*python.glob("*.dll"), python / "python.exe", python / "LICENSE.txt"]:
            shutil.copy2(item, base)
        shutil.copytree(python / "DLLs", base / "DLLs")
        lib = "Lib"
    else:
        (base / "bin").mkdir()
        shutil.copy2(python / "bin/python3.12", base / "bin")
        (base / "lib").mkdir()
        for item in (python / "lib").glob("*.dylib"):
            shutil.copy2(item, base / "lib" / item.name)
        lib = "lib/python3.12"
    shutil.copytree(python / lib, base / lib, ignore=shutil.ignore_patterns(
        "site-packages", "__pycache__", "*.pyc", "ensurepip", "idlelib"))
    if not win:
        # uv rewrites the SDK prefix to the staging directory. Resolve it at launch.
        config = base / lib / "_sysconfigdata__darwin_darwin.py"
        config.write_text(config.read_text().replace(str(python), "@CADENCE_PREFIX@") +
                          "\nimport sys\n"
                          "for key, value in build_time_vars.items():\n"
                          "    if isinstance(value, str):\n"
                          "        build_time_vars[key] = value.replace('@CADENCE_PREFIX@', sys.prefix)\n")
    run("uv", "pip", "install", "--no-config", "--target", base / lib / "site-packages",
        "--only-binary", ":all:", "--python-version", "3.12", "--python-platform", platform,
        "-r", HERE / "requirements.txt")
    # uv generates host-only command wrappers with absolute build paths.
    shutil.rmtree(base / lib / "site-packages/bin", ignore_errors=True)
    for module in ("gemini_live.py", "hotkeys.py", "updates.py"):
        shutil.copy2(ROOT / module, app)
    shutil.copy2(HERE / "boot.py", app)
    shutil.copy2(ROOT / "cadence.svg", app)
    for item in ("app.py", "native.py", "speech.py", "Whisper-LICENSE.txt"):
        shutil.copy2(HERE / item, code)
    sys.path.insert(0, str(ROOT))
    import updates
    for relative in updates.COMPONENTS:
        (app / relative).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / relative, app / relative)
    shutil.copy2(MODEL, code)
    shutil.copytree(HERE / "licenses", resources / "licenses")
    icons(folder)
    cc = [sys.executable, "-m", "ziglang", "cc", "-s", "-Os", HERE / "launcher.c", "-target"]
    if win:
        (folder / "icon.rc").write_text('1 ICON "Cadence.ico"\n')
        run(*cc, "x86_64-windows", "-municode", "-Wl,--subsystem,windows", "icon.rc",
            "-o", base / "Cadence.exe", cwd=folder)
    else:
        (base / "MacOS").mkdir()
        shutil.copy2(folder / "Cadence.icns", resources)
        run(*cc, arch + "-macos", "-o", base / "MacOS/Cadence")
        info = dict(CFBundleName="Cadence", CFBundleExecutable="Cadence",
                    CFBundleIdentifier="io.github.blakeforcier.cadence",
                    CFBundleShortVersionString="0.2.0", CFBundleVersion="2",
                    CFBundleIconFile="Cadence.icns", CFBundlePackageType="APPL",
                    LSMinimumSystemVersion="14.0", NSHighResolutionCapable=True,
                    NSMicrophoneUsageDescription="Cadence uses the microphone when you start dictation.")
        (base / "Info.plist").write_bytes(plistlib.dumps(info))
    archive = folder / f"Cadence-{name}-preview2.zip"
    run("zip", "-q", "-1", "-r", archive, bundle.name, cwd=folder)
    archive.replace(OUT / archive.name)


if __name__ == "__main__":
    CACHE.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(exist_ok=True)
    if not MODEL.exists():
        url = "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/" + MODEL.name
        with urlopen(url, timeout=120) as response, MODEL.open("wb") as out:
            shutil.copyfileobj(response, out)
    if sha256(MODEL.read_bytes()).hexdigest() != "a03779c86df3323075f5e796cb2ce5029f00ec8869eee3fdfb897afe36c6d002":
        raise SystemExit(f"Invalid model checksum. Clear {MODEL} and retry.")
    for name in (sys.argv[1:] or TARGETS):
        with TemporaryDirectory(dir=CACHE) as folder:
            build(name, Path(folder))
