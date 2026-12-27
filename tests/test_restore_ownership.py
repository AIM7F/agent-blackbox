"""Rollback races and durable publication receipts, in disposable local projects only."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from blackbox.vault import Vault, _Publication
from blackbox.vault_io import ProjectFiles
from blackbox.vault_paths import IgnoreRules, TEMP_PREFIX, digest, identity


class RestoreOwnership(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve(strict=True)
        self.root, self.data = base / "project", base / "history"
        self.root.mkdir()
        self.enterContext(patch("blackbox.vault.git_stamp", return_value={}))
        self.enterContext(patch("blackbox.vault.git_status", return_value={}))
        self.vault = Vault(self.root, self.data)

    def database(self):
        return closing(sqlite3.connect(self.data / "vault.sqlite3"))

    def assert_clean(self, vault):
        self.assertFalse(vault.status()["pending_recovery"])
        with self.database() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM recovery").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT count(*) FROM metadata WHERE key GLOB ?",
                                        (_Publication.PREFIX + "*",)).fetchone()[0], 0)

    def interrupt_after_first(self):
        # Persist a real receipt in SQLite, but defer the error path to the
        # next open. No process termination, reboot or unrelated file access.
        write, recover = ProjectFiles.write, self.vault._recover

        def stop(files, *args):
            write(files, *args)
            raise OSError("synthetic interruption")

        def postpone(db):
            if db.execute("SELECT 1 FROM recovery").fetchone():
                return False
            return recover(db)

        with patch.object(ProjectFiles, "write", stop), patch.object(self.vault, "_recover", postpone):
            with self.assertRaisesRegex(ValueError, "^pending_recovery$"):
                self.vault.apply_changes({"a.py": b"one", "z.py": b"two"}, {"a.py": None, "z.py": None})
        self.assertEqual((self.root / "a.py").read_bytes(), b"one")
        self.assertFalse((self.root / "z.py").exists())
        self.assertTrue(self.vault.status()["pending_recovery"])

    def test_restore_does_not_adopt_an_empty_file_created_before_staging(self):
        file = self.root / "__init__.py"
        file.write_bytes(b"")
        saved = self.vault.capture()
        file.unlink()
        write = ProjectFiles.write

        def concurrent(files, *args):
            file.write_bytes(b"")
            write(files, *args)

        with patch.object(ProjectFiles, "write", concurrent), self.assertRaises(FileExistsError):
            self.vault.restore(saved["id"], [file.name], {file.name: None})
        self.assertEqual(file.read_bytes(), b"")
        self.assert_clean(self.vault)

    def test_exclusive_publication_collision_preserves_identical_winning_file(self):
        target = self.root / "winner.txt"
        observe = _Publication.observe
        winners = []

        def concurrent(step, event, *args):
            observe(step, event, *args)
            if event == "prepared":
                target.write_bytes(b"same")
                winners.append(identity(target.stat()))

        with patch.object(_Publication, "observe", concurrent), self.assertRaises(FileExistsError):
            self.vault.apply_changes({target.name: b"same"}, {target.name: None})
        self.assertEqual([identity(target.stat())], winners)
        self.assertEqual(target.read_bytes(), b"same")
        self.assertEqual(list(self.root.iterdir()), [target])
        self.assert_clean(self.vault)

    def test_unstarted_file_and_directory_created_elsewhere_survive_first_failure(self):
        later = self.root / "z.py"
        folder = self.root / "new"

        def stop(*args):
            later.write_bytes(b"")
            folder.mkdir()
            raise PermissionError

        with patch.object(ProjectFiles, "write", stop), self.assertRaises(PermissionError):
            self.vault.apply_changes({"a.py": b"one", "z.py": b"", "new/y.py": b"two"},
                                     {"a.py": None, "z.py": None, "new/y.py": None})
        self.assertTrue(folder.is_dir())
        self.assertEqual(later.read_bytes(), b"")
        self.assert_clean(self.vault)

    def test_restart_rolls_back_only_the_published_item_and_keeps_the_safety_snapshot(self):
        self.interrupt_after_first()
        with self.database() as db:
            log = json.loads(db.execute("SELECT journal FROM recovery").fetchone()[0])
            self.assertNotEqual(log["ignore"], IgnoreRules(self.root).fingerprint)
            states = [json.loads(db.execute("SELECT value FROM metadata WHERE key=?",
                                            (_Publication.PREFIX + op["nonce"],)).fetchone()[0])[1]["state"]
                      for op in log["items"]]
            self.assertEqual(states, ["published", "planned"])
        later = self.root / "z.py"
        later.write_bytes(b"two")
        reopened = Vault(self.root, self.data)
        self.assertFalse((self.root / "a.py").exists())
        self.assertEqual(later.read_bytes(), b"two")
        self.assertEqual(reopened.history()[0]["id"], log["backup"])
        self.assert_clean(reopened)

    def test_identical_outside_replacement_cannot_be_deleted_on_reopen(self):
        self.interrupt_after_first()
        target = self.root / "a.py"
        target.rename(self.root / "parked.py")
        target.write_bytes(b"one")
        owner = identity(target.stat())
        reopened = Vault(self.root, self.data)
        self.assertTrue(reopened.status()["pending_recovery"])
        with self.assertRaisesRegex(ValueError, "^pending_recovery$"):
            reopened.capture()
        self.assertEqual(identity(target.stat()), owner)
        self.assertEqual(target.read_bytes(), b"one")
        self.assertEqual(reopened.history()[0]["reason"], "before-merge")
        target.unlink()  # Explicit reconciliation in the synthetic fixture.
        self.assert_clean(Vault(self.root, self.data))

    def test_rollback_rechecks_identity_inside_writer_before_replacement(self):
        target = self.root / "main.txt"
        target.write_bytes(b"original")
        write = ProjectFiles.write

        def interfere(files, path, raw, *args):
            if raw == b"original":
                target.rename(self.root / "parked.txt")
                target.write_bytes(b"edited")
            write(files, path, raw, *args)
            raise PermissionError

        with patch.object(ProjectFiles, "write", interfere), self.assertRaisesRegex(ValueError, "^pending_recovery$"):
            self.vault.apply_changes({target.name: b"edited"}, {target.name: digest(b"original")})
        self.assertTrue(Vault(self.root, self.data).status()["pending_recovery"])
        self.assertEqual(target.read_bytes(), b"edited")
        self.assertEqual((self.root / "parked.txt").read_bytes(), b"edited")

    def test_unconfirmed_publication_preserves_bytes_and_recovery_evidence(self):
        observe = _Publication.observe

        def lose_receipt(step, event, *args):
            if event == "published":
                raise sqlite3.OperationalError("synthetic receipt failure")
            observe(step, event, *args)

        with patch.object(_Publication, "observe", lose_receipt), self.assertRaisesRegex(
                ValueError, "^pending_recovery$"):
            self.vault.apply_changes({"a.py": b"one"}, {"a.py": None})
        reopened = Vault(self.root, self.data)
        self.assertTrue(reopened.status()["pending_recovery"])
        self.assertEqual((self.root / "a.py").read_bytes(), b"one")
        self.assertEqual(reopened.history()[0]["reason"], "before-merge")

    def test_corrupted_or_missing_receipt_stops_before_any_rollback_write(self):
        self.interrupt_after_first()
        with self.database() as db, db:
            log = json.loads(db.execute("SELECT journal FROM recovery").fetchone()[0])
            key = _Publication.PREFIX + log["items"][1]["nonce"]
            db.execute("UPDATE metadata SET value='[]' WHERE key=?", (key,))
        with patch.object(ProjectFiles, "write", side_effect=AssertionError("unverified undo")):
            self.assertTrue(Vault(self.root, self.data).status()["pending_recovery"])
            with self.database() as db, db:
                db.execute("DELETE FROM metadata WHERE key=?", (key,))
            self.assertTrue(Vault(self.root, self.data).status()["pending_recovery"])
        self.assertEqual((self.root / "a.py").read_bytes(), b"one")

    def test_legacy_plan_never_adopts_known_bytes_or_unwitnessed_temps_and_directories(self):
        backup = self.vault.capture(force=True)
        nonce = "1" * 32
        target = self.root / "z.py"
        temp = self.root / (TEMP_PREFIX + nonce)
        folder = self.root / "generated"
        log = {"ignore": IgnoreRules(self.root).fingerprint, "backup": backup["id"],
               "items": [{"path": target.name, "before": None, "after": digest(b"one"),
                          "mode": 0o644, "new_mode": 0o644, "nonce": nonce}],
               "created_dirs": [folder.name]}
        with self.database() as db, db:
            db.execute("INSERT INTO recovery VALUES(1,?)", (json.dumps(log),))
        target.write_bytes(b"one")
        temp.write_bytes(b"external")
        folder.mkdir()
        self.assertTrue(Vault(self.root, self.data).status()["pending_recovery"])
        self.assertEqual(temp.read_bytes(), b"external")
        temp.unlink()
        self.assertTrue(Vault(self.root, self.data).status()["pending_recovery"])
        self.assertEqual(target.read_bytes(), b"one")
        target.unlink()
        self.assert_clean(Vault(self.root, self.data))
        self.assertTrue(folder.is_dir())

    def test_same_name_temporary_replacement_is_never_removed_during_cleanup(self):
        observe = _Publication.observe
        replacements = []

        def replace_temp(step, event, *args):
            observe(step, event, *args)
            if event == "prepared":
                temp = self.root / (TEMP_PREFIX + step.op["nonce"])
                temp.rename(self.root / "parked")
                temp.write_bytes(b"unrelated")
                replacements.append(temp)
                raise PermissionError

        with patch.object(_Publication, "observe", replace_temp), self.assertRaisesRegex(
                ValueError, "^pending_recovery$"):
            self.vault.apply_changes({"a.py": b"one"}, {"a.py": None})
        self.assertTrue(Vault(self.root, self.data).status()["pending_recovery"])
        self.assertEqual([p.read_bytes() for p in replacements], [b"unrelated"])
        self.assertFalse((self.root / "a.py").exists())

    def test_new_parent_replacing_a_created_directory_is_not_removed(self):
        folder = self.root / "created"
        write = ProjectFiles.write

        def replace_directory(files, path, *args):
            if path == "z.py":
                folder.rename(self.root / "parked")
                folder.mkdir()
                raise PermissionError
            write(files, path, *args)

        with patch.object(ProjectFiles, "write", replace_directory), self.assertRaisesRegex(
                ValueError, "^pending_recovery$"):
            self.vault.apply_changes({"created/a.py": b"one", "z.py": b"two"},
                                     {"created/a.py": None, "z.py": None})
        self.assertTrue(Vault(self.root, self.data).status()["pending_recovery"])
        self.assertEqual(list(folder.iterdir()), [])
        self.assertEqual((self.root / "parked" / "a.py").read_bytes(), b"one")

    def test_new_changed_and_removed_protected_files_outside_proposal_block_merge(self):
        target, other = self.root / "main.py", self.root / "lib.py"
        target.write_bytes(b"old")
        other.write_bytes(b"dependency")
        saved = self.vault.capture()
        manifest = self.vault.manifest(saved["id"])
        for change in ("added", "modified", "deleted"):
            with self.subTest(change=change):
                if change == "added":
                    (self.root / "extra.py").write_bytes(b"new")
                elif change == "modified":
                    (self.root / "extra.py").unlink()
                    other.write_bytes(b"changed")
                else:
                    other.unlink()
                with patch.object(ProjectFiles, "write", side_effect=AssertionError("stale merge")), \
                        self.assertRaisesRegex(ValueError, "^review_drift$"):
                    self.vault.apply_changes({target.name: b"reviewed"}, {target.name: digest(b"old")},
                                             expected_manifest=manifest)
                self.assertEqual(target.read_bytes(), b"old")
                self.assertEqual(self.vault.history(), [saved])
                self.assert_clean(self.vault)

    def test_merge_allows_excluded_content_and_clears_committed_receipts(self):
        target = self.root / "main.py"
        target.write_bytes(b"old")
        saved = self.vault.capture()
        manifest = self.vault.manifest(saved["id"])
        (self.root / ".env").write_bytes(b"untracked synthetic data")
        result = self.vault.apply_changes({target.name: b"reviewed"}, {target.name: digest(b"old")},
                                          expected_manifest=manifest)
        self.assertEqual(target.read_bytes(), b"reviewed")
        self.assertEqual(self.vault.manifest(result["backup"]["id"]), manifest)
        self.assertEqual(self.vault.manifest(result["snapshot"]["id"]), {target.name: digest(b"reviewed")})
        self.assert_clean(self.vault)


if __name__ == "__main__":
    unittest.main()
