"""Exercise consent, signature verification and cache handling without touching real builds."""
from dataclasses import asdict
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt6.QtWidgets import QApplication, QPushButton

from client import updates
from client.window import Window


class UpdateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Initialize Qt without a live desktop session."""
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        """Use disposable keys, inert bytes and a private temporary directory."""
        self.key = Ed25519PrivateKey.generate()
        self.body = b"test artifact"
        self.release = updates.Release("1.10.0", "0.2.1", len(self.body), hashlib.sha256(self.body).hexdigest())
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        for item in (patch.object(updates, "PUBLIC_KEY", self.key.public_key().public_bytes_raw()),
                     patch.object(updates, "cache", return_value=Path(directory.name)),
                     patch.object(updates, "__version__", "0.2.1")):
            item.start()
            self.addCleanup(item.stop)

    def manifest(self, minimum: str = "0.2.1") -> bytes:
        """Sign a synthetic offer."""
        fields = dict(asdict(self.release), minimum=minimum)
        signature = self.key.sign(updates.Release(**fields).signed_data()).hex()
        return json.dumps(dict(fields, signature=signature)).encode()

    def test_discovery(self) -> None:
        """Only metadata is requested, including the newest prerelease by numeric version."""
        rows = [dict(tag_name="v" + v, draft=False, prerelease=True, assets=[
            dict(name=name, state="uploaded") for name in (updates.MANIFEST, f"SuperApp-{v}.exe")])
            for v in ("1.9.0", "1.10.0")]
        with patch.object(updates, "read_metadata", side_effect=[json.dumps(rows), self.manifest()]) as read:
            self.assertEqual(updates.verify(updates.check()), self.release)
            self.assertEqual(read.call_count, 2)
            self.assertTrue(read.call_args.args[0].endswith("/v1.10.0/SuperApp-Windows.json"))

    def test_install(self) -> None:
        """An accepted download is checked again before a cached launch."""
        with patch.object(updates, "urlopen", return_value=io.BytesIO(self.body)):
            exe = updates.install(self.manifest())
        with patch.object(updates.subprocess, "Popen") as launch:
            self.assertTrue(updates.launch_installed())
            self.assertEqual(launch.call_args.args[0], [str(exe)])
            exe.write_bytes(b"x" * len(self.body))
            self.assertFalse(updates.launch_installed())
            launch.assert_called_once()

    def test_tampering(self) -> None:
        """Refuse changed metadata, older builds and incomplete downloads."""
        with patch.object(updates, "urlopen", return_value=io.BytesIO(b"partial")) as fetch:
            with self.assertRaises(InvalidSignature):
                updates.install(self.manifest().replace(b"1.10.0", b"1.11.0"))
            with patch.object(updates, "__version__", "2.0.0"), self.assertRaises(ValueError):
                updates.install(self.manifest())
            fetch.assert_not_called()
            with self.assertRaises(ValueError):
                updates.install(self.manifest())
            self.assertFalse(updates.launch_installed())

    def test_consent(self) -> None:
        """Optional refusal returns home. Mandatory refusal exits without a download."""
        with patch.object(Window, "check_updates") as download:
            for minimum, refusal in [("0.2.1", "Not now"), ("1.0.0", "Exit")]:
                w = Window()
                w.show()
                w.offer_update(self.manifest(minimum))
                buttons = {b.text(): b for b in w.centralWidget().findChildren(QPushButton)}
                buttons[refusal].click()
                self.assertEqual(w.isVisible(), refusal == "Not now")
                download.assert_not_called()
                w.close()
            w = Window()
            raw = self.manifest()
            w.offer_update(raw)
            for b in w.centralWidget().findChildren(QPushButton):
                if b.text() == "Update and restart":
                    b.click()
            download.assert_called_once_with(raw)
            w.close()
