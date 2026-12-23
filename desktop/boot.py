"""Keep a working copy of the factory app even when an update cannot start."""
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import updates


def launch():
    from PySide6.QtCore import QStandardPaths
    from PySide6.QtWidgets import QApplication
    qt = QApplication(sys.argv)
    qt.setApplicationName("Cadence")
    folder = Path(QStandardPaths.writableLocation(QStandardPaths.AppLocalDataLocation)) / "updates"
    packet = folder / "current.bin"
    with tempfile.TemporaryDirectory() as temp:
        if packet.is_file():
            try:
                info, files = updates.verify(packet.read_bytes())
                # A refreshed installation may already include this release.
                baseline = ROOT / "factory-sequence"
                if not baseline.exists() or info["sequence"] > int(baseline.read_text()):
                    updates.unpack(updates.desktop_files(files), Path(temp))
                    sys.path.insert(0, temp)
                    from desktop import app
            except Exception:
                if temp in sys.path:
                    sys.path.remove(temp)
                for name in ("desktop", "desktop.app", "desktop.native", "desktop.speech",
                             "gemini_live", "hotkeys"):
                    sys.modules.pop(name, None)
                packet.replace(folder / "failed.bin")
        from desktop import app
        return app.main(qt)


if __name__ == "__main__":
    sys.exit(launch())
