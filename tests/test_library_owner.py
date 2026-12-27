"""Never attach another registration's history or queue to a shared checkout."""
from contextlib import closing
import json
from pathlib import Path
import shutil
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from blackbox import adapters, connections, projects
from blackbox.service import Service
from blackbox.vault import Vault


class LibraryOwner(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(Path, "home", return_value=self.base))
        self.enterContext(patch.object(connections, "os", SimpleNamespace(environ={})))
        self.enterContext(patch.object(adapters, "profile_home",
                                       side_effect=lambda a, p=None: Path(p) if p else self.base / a))
        self.enterContext(patch.object(projects.Projects, "_watch", return_value=None))
        self.enterContext(patch.object(projects, "DirectoryObserver"))
        for target in ("subprocess.Popen", "socket.socket.connect", "blackbox.scheduler.execute"):
            guard = self.enterContext(patch(target, side_effect=AssertionError(target)))
            self.addCleanup(guard.assert_not_called)
        self.library = self.base / "Local data"
        self.root = self.base / "Shared 工程"
        self.root.mkdir()
        self.source = self.root / "readme.md"
        self.app = Service(self.library)
        self.addCleanup(lambda: self.app.close())
        self.source.write_bytes(b"one\n")
        self.first = self.app.request("protect", {"root": str(self.root), "agent": "codex"})
        self.app.projects.deactivate(self.first["id"])
        self.source.write_bytes(b"two\n")
        self.second = self.app.request("protect", {"root": str(self.root), "agent": "gemini"})
        self.app.projects.deactivate(self.second["id"])
        self.a = self.app.projects.project_dir(self.first["id"])
        self.b = self.app.projects.project_dir(self.second["id"])
        self.file = self.a / "history/vault.sqlite3"
        self.key = self.first["id"]

    def request(self, op, **args):
        return self.app.request(op, dict(project=self.key, **args))

    def swap(self, name):
        self.app.close()
        saved = (self.a / name).rename(self.base / "previous")
        (self.b / name).rename(self.a / name)
        saved.rename(self.b / name)
        self.app = Service(self.library)

    @staticmethod
    def unlabel(path):
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("DELETE FROM metadata WHERE key='project_id'")

    def test_wrong_live_history_stops_before_recover_or_sync(self):
        self.swap("history")
        cached = self.app.db.project(self.key)
        with patch.object(Vault, "_recover", side_effect=AssertionError("foreign recovery")) as replay:
            for method in ("history", "capture", "packet", "diff", "preview"):
                with self.subTest(method=method), self.assertRaisesRegex(ValueError, "^history_mismatch$"):
                    self.request(method, snapshot=self.second["latest"]["id"], path="readme.md")
            replay.assert_not_called()
        with self.assertRaisesRegex(ValueError, "^rescue_unavailable$"):
            self.request("history", saved=True)
        self.assertEqual(self.app.db.project(self.key), cached)
        self.assertNotIn(self.key, self.app.projects._vaults)
        self.assertEqual(self.source.read_bytes(), b"two\n")

    def test_missing_indexed_history_never_recreated(self):
        self.app.close()
        moved = self.file.parent.rename(self.base / "detached")
        self.app = Service(self.library)
        with self.assertRaisesRegex(ValueError, "^history_mismatch$"):
            self.request("capture")
        self.assertFalse(self.file.parent.exists())
        self.assertTrue((moved / "vault.sqlite3").is_file())

    def test_older_unlabelled_library_needs_its_exact_checkpoint(self):
        self.swap("history")
        self.unlabel(self.file)
        with self.assertRaisesRegex(ValueError, "^history_mismatch$"):
            self.request("capture")
        with closing(sqlite3.connect(self.file)) as db:
            self.assertIsNone(db.execute("SELECT value FROM metadata WHERE key='project_id'").fetchone())

    def test_known_checkpoint_may_trail_commit_when_migrating_legacy_vault(self):
        after = self.app.projects.vault(self.app.db.project(self.key)).capture(force=True)
        self.app.close()
        self.unlabel(self.file)
        self.app = Service(self.library)
        rows = self.request("history")
        self.assertEqual([r["id"] for r in rows], [after["id"], self.first["latest"]["id"]])
        with closing(sqlite3.connect(self.file)) as db:
            self.assertEqual(db.execute("SELECT value FROM metadata WHERE key='project_id'").fetchone(),
                             (self.key,))

    def test_active_vault_rechecks_ownership_before_journal_replay(self):
        backup = self.base / "earlier.sqlite3"
        shutil.copyfile(self.file, backup)
        self.source.write_bytes(b"more edits\n")
        later = self.request("capture")
        self.assertNotEqual(self.first["latest"]["id"], later["id"])
        # The same account's older SQLite database can also be restored
        # over the open application's history folder. Test a same-inode copy.
        current = self.base / "current.sqlite3"
        shutil.copyfile(self.file, current)
        shutil.copyfile(backup, self.file)
        with patch.object(Vault, "_recover", side_effect=AssertionError("stale recovery")):
            for method in ("history", "capture"):
                with self.assertRaisesRegex(ValueError, "^history_mismatch$"):
                    self.request(method)
        self.assertEqual(json.loads(self.app.db.project(self.key)["latest"])["id"], later["id"])
        shutil.copyfile(current, self.file)
        self.assertEqual(self.request("history")[0]["id"], later["id"])
        with closing(sqlite3.connect(self.file)) as db, db:
            db.execute("UPDATE metadata SET value=? WHERE key='project_id'", (self.second["id"],))
        with patch.object(Vault, "_recover", side_effect=AssertionError("foreign recovery")):
            for method in ("history", "capture"):
                with self.assertRaisesRegex(ValueError, "^history_mismatch$"):
                    self.request(method)
        with self.assertRaisesRegex(ValueError, "^rescue_unavailable$"):
            self.request("history", saved=True)

    def test_registration_points_to_duplicate_anchor_does_not_migrate(self):
        self.app.close()
        self.unlabel(self.file)
        self.app = Service(self.library)
        self.app.db.execute("UPDATE projects SET latest=? WHERE id=?",
                            (json.dumps(self.first["latest"]), self.second["id"]))
        with self.assertRaisesRegex(ValueError, "^history_mismatch$"):
            self.request("capture")

    def test_queues_from_two_scopes_cannot_be_exchanged(self):
        for project in (self.first, self.second):
            self.app._scheduler(self.app.db.project(project["id"]))
        self.swap("collaboration")
        with self.assertRaisesRegex(ValueError, "^history_mismatch$"):
            self.request("runs")
        self.assertNotIn(self.key, self.app.schedulers)
        self.assertEqual(self.request("history")[0], self.first["latest"])

    def test_legacy_queue_requires_a_local_base_for_every_run(self):
        self.app._scheduler(self.app.db.project(self.key))
        self.app.db.execute("UPDATE projects SET active=1 WHERE id=?", (self.key,))
        self.app.close()
        path = self.a / "collaboration/queue.sqlite3"
        self.unlabel(path)
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("INSERT INTO runs VALUES(?,?,?,?)",
                       ("b" * 32, "2026-01-01", "paused", json.dumps({"_snapshot": self.second["latest"]["id"]})))
        self.app = Service(self.library)
        queue = path.read_bytes()
        with patch("blackbox.projects.DirectoryObserver") as observer:
            handle = observer(self.root)
            self.app.projects._observers[self.key] = handle
            with self.assertRaisesRegex(ValueError, "^history_mismatch$"):
                self.request("runs")
            self.assertTrue(self.app.db.project(self.key)["active"])
            self.assertFalse(self.request("pause")["active"])
            handle.close.assert_called_once_with()
            self.assertTrue(self.request("archive", confirmed=True)["archived"])
            self.assertNotIn(self.key, self.app.schedulers)
        self.assertEqual(self.app.db.project(self.key)["error"], "history_mismatch")
        self.assertEqual(path.read_bytes(), queue)
        self.assertEqual(self.source.read_bytes(), b"two\n")
        with closing(sqlite3.connect(path)) as db:
            self.assertIsNone(db.execute("SELECT value FROM metadata WHERE key='project_id'").fetchone())
        preserved = path.rename(self.base / "saved-queue.sqlite3")
        with self.assertRaisesRegex(ValueError, "^history_mismatch$"):
            self.request("runs")
        self.assertTrue(preserved.is_file())
        self.assertFalse(path.exists())
        path.parent.rename(self.base / "saved-work")
        with self.assertRaisesRegex(ValueError, "^history_mismatch$"):
            self.request("runs")
        self.assertFalse(path.parent.exists())
