import os
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import patch

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

import updates
import hotkeys


class ChannelTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.key = Ed25519PrivateKey.generate()
        public = self.key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        self.enterContext(patch.object(updates, "PUBLIC", public))
        self.build = runpy.run_path("packaging/channel.py")["build"]
        self.packet = self.build(12, "abcdef", self.key)

    def test_signed_only(self):
        with self.assertRaises(InvalidSignature):
            updates.verify(self.packet[:-1] + bytes([self.packet[-1] ^ 1]))
        with patch.object(updates, "PUBLIC", bytes(32)), self.assertRaises(InvalidSignature):
            updates.verify(self.packet)

    def test_stage_and_prevent_downgrade(self):
        other = self.root / "code"
        info, files = updates.verify(self.packet)
        self.assertEqual(info["sequence"], 12)
        updates.unpack(updates.desktop_files(files), other)
        (other / "desktop/app.py").write_text("# older")
        with patch.object(updates, "fetch", return_value=self.packet):
            self.assertFalse(updates.stage_desktop(self.root, other, lambda: False))
            self.assertTrue(updates.stage_desktop(self.root, other, lambda: True))
        with patch.object(updates, "fetch", return_value=self.build(10, "old", self.key)):
            self.assertFalse(updates.stage_desktop(self.root, other, lambda: True))
        self.assertEqual((self.root / "current.bin").read_bytes(), self.packet)

    def test_no_restart_when_unchanged(self):
        _, files = updates.verify(self.packet)
        other = self.root / "same"
        updates.unpack(updates.desktop_files(files), other)
        with patch.object(updates, "fetch", return_value=self.packet):
            self.assertFalse(updates.stage_desktop(self.root, other, lambda: True))

    def test_preview_two_bootstrap(self):
        # Installed launchers unpack only their original list of six files.
        import subprocess
        import sys
        _, files = updates.verify(self.packet)
        target = self.root / "launch"
        updates.unpack(updates.desktop_files(files), target)
        updates.atomic(self.root / "updates/current.bin", self.packet)
        script = """
import sys
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, sys.argv[1])
import updates
updates.PUBLIC = bytes.fromhex(sys.argv[2])
del updates.COMPONENTS
sys.path.insert(0, sys.argv[3])
with patch("PySide6.QtCore.QStandardPaths.writableLocation", return_value=sys.argv[4]):
    from desktop import app, turns
    import engine, editor_server
assert Path(turns.__file__).parent.parent == Path(sys.argv[3])
assert Path(engine.__file__).parent == Path(sys.argv[3])
assert Path(editor_server.__file__).parent == Path(sys.argv[3])
"""
        subprocess.run([sys.executable, "-I", "-B", "-c", script, str(Path.cwd()), updates.PUBLIC.hex(),
                        str(target), str(self.root)], check=True)
        for name in updates.COMPONENTS:
            self.assertEqual((target / name).read_bytes(), files[name])

    def test_linux_install_retry(self):
        with patch("subprocess.run", side_effect=OSError), self.assertRaises(OSError):
            updates.install_linux(self.root, self.packet)
        with patch("subprocess.run") as run:
            self.assertTrue(updates.install_linux(self.root, self.packet))
            self.assertFalse(updates.install_linux(self.root, self.packet))
            run.assert_called_once()

    @unittest.skipUnless(os.environ.get("CADENCE_TEST_LINUX_INSTALL"), "needs Ubuntu GNOME")
    def test_linux_install_isolated(self):
        data = self.root / "data"
        folder = data / "cadence-dictation"
        model = folder / ".runtime/models/whisper.bin"
        model.parent.mkdir(parents=True)
        model.write_text("preserve")
        with patch.dict(os.environ, XDG_DATA_HOME=str(data), XDG_RUNTIME_DIR=str(self.root)):
            self.assertTrue(updates.install_linux(folder, self.packet))
        self.assertEqual(model.read_text(), "preserve")
        self.assertTrue((data / "gnome-shell/extensions/cadence@local/current").exists())
        self.assertTrue((folder / "hotkeys.py").exists())
        self.assertTrue((folder / "editor_server.py").exists())


class KeyTests(unittest.TestCase):
    def test_mac_right_option(self):
        self.assertIn("Right Option", hotkeys.choices("darwin"))
        self.assertEqual(hotkeys.mac("RightOption"), (61, 0))
        self.assertEqual(hotkeys.from_native(61, [], "darwin"), "Right Option")
        for value in ("Option", "Left Option", "Ctrl+Right Option"):
            with self.assertRaises(ValueError):
                hotkeys.normalize(value, "darwin")
        for platform in ("linux", "win32"):
            with self.assertRaises(ValueError):
                hotkeys.normalize("Right Option", platform)

    def test_windows_right_alt(self):
        self.assertIn("Right Alt", hotkeys.choices("win32"))
        self.assertEqual(hotkeys.windows("RightAlt"), (0xA5, 0x4000))
        self.assertEqual(hotkeys.from_native(0xA5, [], "win32"), "Right Alt")
        for platform in ("darwin", "linux"):
            self.assertNotIn("Right Alt", hotkeys.choices(platform))
            with self.assertRaises(ValueError):
                hotkeys.normalize("Right Alt", platform)
        for value in ("Alt", "Left Alt", "Ctrl+Right Alt", "AltGr"):
            with self.assertRaises(ValueError):
                hotkeys.normalize(value, "win32")

    def test_custom_native_keys(self):
        self.assertEqual(hotkeys.windows("Shift+Ctrl+Alt+Win+F24"), (135, 0x400f))
        self.assertEqual(hotkeys.windows("Ctrl+;"), (186, 0x4002))
        self.assertEqual(hotkeys.windows("Num5"), (101, 0x4000))
        self.assertEqual(hotkeys.mac("Command+Option+Control+Shift+F19"), (80, 6912))
        self.assertEqual(hotkeys.mac("Cmd+Left"), (123, 256))
        self.assertEqual(hotkeys.mac("Option+/"), (44, 2048))
        for platform, codes in (("darwin",hotkeys.MAC), ("win32",hotkeys.WIN)):
            for name, code in codes.items():
                if name != "F12" or platform != "win32":
                    self.assertEqual(hotkeys.from_native(code, [], platform), name)
        for value in ("Ctrl+Ctrl+K", "Ctrl", "Alt+", "F12", "Shift+F12", "Ctrl+A+B", "foo"):
            with self.assertRaises(ValueError):
                hotkeys.normalize(value, "win32")

    def test_native_code_and_safe_choices(self):
        self.assertEqual(hotkeys.windows("Ctrl+Shift+D"), (68, 0x4006))
        self.assertEqual(hotkeys.mac("Ctrl+Option+D"), (2, 6144))
        self.assertEqual(hotkeys.mac("F10"), (109, 0))
        self.assertEqual(hotkeys.gnome("Ctrl+Shift+Space"), "<Control><Shift>space")
        for platform, encode in (("win32", hotkeys.windows), ("darwin", hotkeys.mac),
                                 ("linux", hotkeys.gnome)):
            choices = hotkeys.choices(platform)
            self.assertNotIn("D", choices)
            self.assertNotIn("Space", choices)
            values = [encode(v) for v in choices if v != "Off"]
            self.assertEqual(len(set(values)), len(values))
