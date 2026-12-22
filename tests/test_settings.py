"""Use synthetic credentials and HTTP mocks only."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "server4"))
import infisical_eu as eu
import loads
from tools import infisical_setup as setup


class SettingsTests(unittest.TestCase):
    def setUp(self) -> None:
        """Ensure tests cannot read real service credentials."""
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.folder = self.home / ".config/server4"
        self.folder.mkdir(parents=True)
        self.source = self.folder / "runtime.json"
        self.identity = self.folder / "infisical.json"
        self.values = {key: "fixture" for key in eu.KEYS}
        self.values.update(SERVER4_DB_PORT="5432", SERVER4_JWT_SECRET="x" * 40)
        self.source.write_text(json.dumps(self.values))
        self.source.chmod(0o600)
        self.reader = dict(projectId="demo", clientId="reader", clientSecret="fixture-only")
        loads.runtime_settings.cache_clear()
        self.addCleanup(loads.runtime_settings.cache_clear)
        for item in (patch.object(Path, "home", return_value=self.home), patch.dict(os.environ, clear=True)):
            item.start()
            self.addCleanup(item.stop)

    def test_required_settings(self) -> None:
        """Empty credentials, missing files and invalid ports prevent startup."""
        for name, value in (("SERVER4_JWT_SECRET", "short"), ("SERVER4_DB_PASSWORD", ""),
                            ("SERVER4_DB_PORT", "0")):
            with self.subTest(name=name), self.assertRaises(RuntimeError):
                loads.validate_settings({**self.values, name: value})
        self.source.unlink()
        with self.assertRaises(FileNotFoundError):
            loads.runtime_settings()

    def test_no_fallback(self) -> None:
        """Infisical errors must never reactivate the migration file."""
        self.identity.write_text(json.dumps(self.reader))
        self.identity.chmod(0o600)
        with patch.object(loads, "fetch_settings", side_effect=RuntimeError("unavailable")):
            with self.assertRaisesRegex(RuntimeError, "unavailable"):
                loads.runtime_settings()

    def test_eu_source(self) -> None:
        """Use the EU endpoint and cache a successful result for this process only."""
        self.identity.write_text(json.dumps(self.reader))
        self.identity.chmod(0o600)
        data = [{"secretKey": name, "secretValue": value} for name, value in self.values.items()]
        with patch.object(eu, "HTTPSConnection") as https:
            response = https.return_value.getresponse.return_value
            response.status = 200
            response.read.side_effect = [b'{"accessToken":"fixture"}', json.dumps({"secrets": data})]
            self.assertEqual(loads.runtime_settings(), self.values)
            self.assertEqual(loads.runtime_settings(), self.values)
            self.assertEqual(https.call_count, 2)
            https.assert_called_with("eu.infisical.com", timeout=10)

    def test_secret_import(self) -> None:
        """Only verified readback permits replacing the private migration file."""
        with patch.object(setup, "fetch_settings", side_effect=[{}, {}, {}, self.values]), \
             patch.object(setup, "login", return_value="fixture"), patch.object(setup, "request"):
            with self.assertRaises(RuntimeError):
                setup.activate(self.folder, self.reader, {"clientId": "writer"})
            self.assertTrue(self.source.exists())
            self.assertFalse(self.identity.exists())
            setup.activate(self.folder, self.reader, {"clientId": "writer"})
        self.assertFalse(self.source.exists())
        self.assertEqual(json.loads(self.identity.read_text()), self.reader)

    def test_secret_conflict(self) -> None:
        """Never overwrite different values in an existing project."""
        with patch.object(setup, "fetch_settings", return_value={"SERVER4_DB_USER": "other"}), \
             patch.object(setup, "request") as request:
            with self.assertRaises(RuntimeError):
                setup.activate(self.folder, self.reader)
            request.assert_not_called()
        self.assertTrue(self.source.exists())
