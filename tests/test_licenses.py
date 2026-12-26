"""Offline packaging checks. Fixtures require no downloaded dependencies or CLI launches."""
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest

from scripts import check_licenses as audit


class LicenseChecks(unittest.TestCase):
    def test_source_inventory_accounts_for_every_non_root_lock_entry(self):
        result = audit.audit(audit.ROOT, "source")
        lock = audit.read_json(audit.ROOT / "package-lock.json")["packages"]
        self.assertEqual(set(lock) - {""}, {row["path"] for row in result["packages"]})
        self.assertEqual(sum(result["roles"].values()), result["lock_entries"])
        self.assertEqual(sum(result["expressions"].values()), result["lock_entries"])
        self.assertEqual(result["notices_sha256"], {})
        self.assertTrue(result["manual_review"])

    def test_missing_license_new_runtime_import_or_wrong_integrity_blocks_review(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ("package.json", "package-lock.json", "LICENSE", "NOTICE", "scripts/runtime.py"):
                (root / name).parent.mkdir(exist_ok=True, parents=True)
                shutil.copyfile(audit.ROOT / name, root / name)
            lock_path = root / "package-lock.json"
            original = lock_path.read_bytes()
            for field, value in (("license", None), ("version", "0.0.0"), ("integrity", "invalid")):
                lock = json.loads(original)
                lock["packages"]["node_modules/react"][field] = value
                lock_path.write_text(json.dumps(lock), encoding="utf-8")
                with self.subTest(field=field), self.assertRaises(ValueError):
                    audit.inventory(root)
            lock_path.write_bytes(original)
            (root / "ui/src").mkdir(parents=True)
            (root / "ui/src/view.tsx").write_text("import {x} from 'unreviewed-library'", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "unreviewed-library"):
                audit.inventory(root)

    def test_omitted_edited_or_unlisted_notices_and_stale_versions_are_rejected(self):
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            versions = {"sample": "1.2.3"}
            expected = {"sample.txt": b"License\nThe original attribution.\n"}
            manifest = folder / "components.json"
            manifest.write_text(json.dumps(versions), encoding="utf-8")
            notice = folder / "sample.txt"
            with self.assertRaises(ValueError):
                audit.check_directory(folder, expected, versions)
            notice.write_bytes(b"License\n")
            with self.assertRaises(ValueError):
                audit.check_directory(folder, expected, versions)
            notice.write_bytes(expected["sample.txt"])
            audit.check_directory(folder, expected, versions)
            with self.assertRaises(ValueError):
                audit.check_directory(folder, expected, {"sample": "1.2.4"})
            (folder / "unlisted.txt").write_bytes(b"Unexpected")
            with self.assertRaises(ValueError):
                audit.check_directory(folder, expected, versions)


if __name__ == "__main__":
    unittest.main()
