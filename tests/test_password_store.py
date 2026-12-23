import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from src.dental_detection.password_store import PasswordStore


class PasswordStoreTests(unittest.TestCase):
    def test_bi50_initialize_reopen_and_verify(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "security/password.json"
            password = "synthetic-test-password-50"
            PasswordStore(path).initialize("owner", password)
            data = json.loads(path.read_text())
            self.assertNotIn(password, path.read_text())
            self.assertTrue(data["password_hash"].startswith("$argon2id$"))
            self.assertEqual(data["parameters"]["type"], "ID")
            self.assertEqual(data["library_version"], "25.1.0")
            reopened = PasswordStore(path)
            self.assertEqual(reopened.owner_id, "owner")
            self.assertFalse(reopened.verify("wrong-test-password"))
            self.assertTrue(reopened.verify(password))

    def test_bi51_existing_password_is_not_overwritten(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "security/password.json"
            store = PasswordStore(path)
            store.initialize("owner", "synthetic-original-password")
            before = path.read_bytes()
            with self.assertRaises(FileExistsError):
                store.initialize("different-owner", "synthetic-replacement-password")
            self.assertEqual(path.read_bytes(), before)

    def test_ul24_short_password_rejected_before_file_write(self):
        store = PasswordStore("unused-short-password-test.json")
        with self.assertRaises(ValueError):
            store.initialize("owner", "short")
