"""Offline relocation and stop boundaries. Only disposable local synthetic data."""
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from blackbox import adapters, connections
from blackbox.scheduler import Scheduler
from blackbox.service import Service


class RelocatedJobs(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.root = self.base / "專案 A"
        self.library = self.base / "Library"
        self.home = self.base / "fixture-profile"
        self.root.mkdir()
        self.home.mkdir()
        (self.root / "main.py").write_bytes(b"x = 1\n")
        self.enterContext(patch.object(Path, "home", return_value=self.base))
        self.enterContext(patch.object(connections, "os", SimpleNamespace(environ={})))
        self.enterContext(patch.object(adapters, "profile_home", side_effect=lambda agent, profile=None:
                                      Path(profile) if profile else self.home if agent == "codex" else self.base / agent))
        self.enterContext(patch.object(adapters, "detect", return_value=[{"id": "codex", "available": True}]))
        self.enterContext(patch.object(Scheduler, "_drive"))
        self.owner = self.enterContext(patch("blackbox.jobs_workspace._principal", return_value="fixture-user"))
        if os.name == "nt":
            # The folder is private to this test. No external ACL utility or agent should run.
            self.enterContext(patch("blackbox.jobs_windows.create_attempt",
                                    side_effect=lambda path: path.mkdir(mode=0o700)))
        for target in ("subprocess.Popen", "blackbox.scheduler.execute", "blackbox.adapters.build_job",
                       "blackbox.adapters.build_resume", "socket.create_connection", "socket.socket.connect",
                       "blackbox.connections.HTTPSConnection"):
            guard = self.enterContext(patch(target, side_effect=AssertionError(target)))
            self.addCleanup(guard.assert_not_called)
        self.app = Service(self.library)
        self.addCleanup(lambda: self.app.close())
        self.project = self.app.request("protect", {"root": str(self.root), "agent": "codex"})["id"]
        run = self.call("start", agents=[{"id": "codex"}], goal="Update main.py.")
        self.run = run["id"]
        self.task = run["tasks"][0]
        self.task = self.action("takeover")["tasks"][0]
        self.old = self.workspace()
        (self.old / "main.py").write_bytes(b"x = 2\n")

    def call(self, method, **args):
        return self.app.request(method, {"project": self.project, "confirmed": True, **args})

    def action(self, name):
        expected = {k: self.task[k] for k in ("attempt", "agent", "label", "status")}
        return self.call("control", run=self.run, task=self.task["id"], action=name, expected_task=expected)

    def workspace(self):
        return Path(self.call("workspace_path", run=self.run, task=self.task["id"]))

    def reopen(self, *, copy=False, same=False):
        self.app.close()
        if not same:
            new = self.base / "移動後的 Library"
            if copy:
                shutil.copytree(self.library, new)
            else:
                self.library.rename(new)
            self.library = new
        self.app = Service(self.library)

    def blocked(self):
        row, = self.call("runs")
        self.assertEqual((row["status"], row["error"], row["tasks"]), ("blocked", "workspace_moved", []))
        self.assertNotIn(str(self.old), json.dumps(row, ensure_ascii=False))
        with self.assertRaisesRegex(ValueError, "^workspace_moved$"):
            self.workspace()
        with self.assertRaisesRegex(ValueError, "^workspace_moved$"):
            self.action("complete")
        self.assertEqual((self.root / "main.py").read_bytes(), b"x = 1\n")

    def test_same_objects_move_reopens_manual_work_without_using_old_path(self):
        relative = self.old.relative_to(self.library)
        self.reopen()
        self.old.mkdir(parents=True)
        (self.old / "main.py").write_bytes(b"unrelated\n")
        new = self.library / relative
        self.assertEqual(self.workspace(), new)
        self.assertEqual((new / "main.py").read_bytes(), b"x = 2\n")
        record, = self.call("runs")
        self.assertEqual(record["tasks"][0]["workspace"], str(new))
        self.assertNotIn("_workspace_identity", json.dumps(record))
        saved = self.action("complete")["tasks"][0]
        self.assertEqual((saved["status"], saved["files"]), ("done", ["main.py"]))
        self.assertEqual((self.old / "main.py").read_bytes(), b"unrelated\n")
        self.assertEqual((self.root / "main.py").read_bytes(), b"x = 1\n")
        self.reopen(same=True)
        self.assertEqual(self.workspace(), new)

    def test_copy_is_not_a_move_even_with_identical_contents(self):
        self.reopen(copy=True)
        self.blocked()

    def test_different_owner_cannot_retarget_work(self):
        self.app.close()
        self.owner.return_value = "different-fixture-user"
        self.reopen()
        self.blocked()

    def test_replaced_attempt_is_not_reused(self):
        replacement = self.old.relative_to(self.library)
        self.reopen()
        actual = self.library / replacement
        actual.rename(actual.with_name("former-attempt"))
        actual.mkdir()
        (actual / "main.py").write_bytes(b"x = 2\n")
        self.blocked()

    def test_replaced_profile_cannot_adopt_moved_work(self):
        self.app.close()
        self.home.rename(self.base / "old-profile")
        self.home.mkdir()
        self.reopen()
        self.blocked()

    def test_legacy_record_usable_in_place_but_no_relocation_without_proof(self):
        queue = self.app.schedulers[self.project]
        record = queue._load(self.run)
        del record["tasks"][0]["_workspace_identity"]
        queue._save(record)
        self.reopen(same=True)
        self.assertEqual(self.workspace(), self.old)
        self.reopen()
        self.blocked()

    def test_missing_checkout_does_not_prevent_freezing_a_cold_project(self):
        self.app.close()
        moved = self.root.rename(self.base / "other-folder")
        self.reopen(same=True)
        self.assertNotIn(self.project, self.app.schedulers)
        # A new directory at the old name is a different checkout. Do not
        # suppress its identity error, even if the old queue is unloaded.
        self.root.mkdir()
        for method in ("pause", "archive"):
            with self.assertRaisesRegex(ValueError, "^root_changed$"):
                self.call(method)
        self.assertFalse(self.app.db.project(self.project)["archived"])
        self.assertNotIn(self.project, self.app.schedulers)
        self.root.rmdir()
        self.assertFalse(self.call("pause")["active"])
        self.assertTrue(self.call("archive")["archived"])
        self.assertNotIn(self.project, self.app.schedulers)
        self.assertFalse(self.root.exists())
        self.assertEqual((moved / "main.py").read_bytes(), b"x = 1\n")
        self.assertGreater(len(self.call("history", saved=True)), 0)

    def test_busy_or_uncertain_loaded_queue_never_bypassed(self):
        queue = self.app.schedulers[self.project]
        with patch.object(queue, "busy_id", return_value=self.run):
            with self.assertRaisesRegex(ValueError, "^active_run$"):
                self.call("pause")
        with patch.object(queue, "busy_id", side_effect=ValueError("root_changed")):
            with self.assertRaisesRegex(ValueError, "^root_changed$"):
                self.call("archive")
        self.assertTrue(self.app.db.project(self.project)["active"])
