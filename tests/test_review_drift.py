"""Synthetic merge checks against a real isolated Vault. No providers, workers or network."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from blackbox.jobs_plan import review_result
from blackbox.scheduler import Scheduler
from blackbox.vault import Vault


class ReviewDriftTests(unittest.TestCase):
    SOURCE = b"from helper import add\nvalue = add(1, 2)\n"
    HELPER = b"def add(x, y): return x + y\n"
    CHANGED = b"def add(x): return x\n"
    CASE = "tests/test_app.py"

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name)
        self.enterContext(patch.object(Path, "home", return_value=base))
        for name in ("subprocess.Popen", "blackbox.adapters.build_job", "blackbox.scheduler.execute",
                     "socket.create_connection", "socket.socket.connect"):
            guard = self.enterContext(patch(name, side_effect=AssertionError(name)))
            self.addCleanup(guard.assert_not_called)

        self.root = base / "project"
        self.root.mkdir()
        self.queue = base / "queue"
        profile = base / "profile"
        profile.mkdir()
        self.helper = self.root / "helper.py"
        self.helper.write_bytes(self.HELPER)
        (self.root / "app.py").write_bytes(b"value = 0\n")
        (self.root / "obsolete.py").write_bytes(b"value = 1\n")
        self.vault = Vault(self.root, base / "history")
        self.open_queue()
        self.agent = {"id": "codex", "label": "Fixture", "profile": str(profile)}
        self.run = self.q.start("Update app.py and its tests.", [self.agent])["id"]
        self.finish("implementation", self.q._result("implementation", {
            "app.py": self.q._work.store(self.SOURCE), "obsolete.py": None,
        }))
        test = (b"import app, unittest\n\nclass Case(unittest.TestCase):\n"
                b"    def test_one(self): self.assertEqual(app.value, 3)\n")
        self.finish("tests", self.q._result("tests", {self.CASE: self.q._work.store(test)}))

        # A synthetic receipt establishes a ready queue for the merge checks.
        # It makes no claim about running a model or the fixture's tests.
        run = self.q._load(self.run)
        events = [{"kind": "test", "command": "python -B -m unittest discover -s tests -v",
                   "exit_code": 0, "output": "test_one (test_app.Case.test_one) ... ok\nRan 1 test in 0.010s\nOK\n"}]
        paths = sorted(run["_proposal"])
        text = json.dumps({"verdict": "approve", "reason": "Fixture.", "reviewed_files": paths})
        verdict = review_result(text, events, paths, workspace=run["tasks"][-1]["workspace"])
        fields = {"exit_code": 0, "evidence": self.q._evidence(events, run, {})}
        self.finish("review", self.q._completed_review(run, verdict, fields))
        self.assertEqual(self.q.get(self.run)["status"], "ready")
        self.submit.reset_mock()

    def open_queue(self):
        self.q = Scheduler(self.root, self.queue, self.vault)
        self.addCleanup(self.q.shutdown)
        self.submit = self.enterContext(patch.object(self.q._pool, "submit"))

    def finish(self, role, result):
        key = self.run, role
        with self.q._lock:
            self.q._finalize(key, self.q._active[key], result)

    def selection(self, *names):
        rows = self.q.preview(self.run)
        chosen = [r for r in rows if not names or r["path"] in names]
        self.assertTrue(chosen)
        return {"paths": [r["path"] for r in chosen],
                "expected": {r["path"]: r["before"] for r in chosen},
                "proposed": {r["path"]: r["after"] for r in chosen}}

    def assert_drift(self):
        rows = self.q.preview(self.run)
        self.assertTrue(rows)
        self.assertTrue(all(row["conflict"] and row["review_drift"] for row in rows))
        self.assertNotIn("helper.py", json.dumps(rows))
        self.submit.assert_not_called()

    def test_dependency_changed_before_preview_keeps_proposal_inspectable(self):
        self.helper.write_bytes(self.CHANGED)
        self.assert_drift()
        preview = self.q.proposal_preview(self.run, "app.py")
        self.assertTrue(preview["conflict"])
        self.assertEqual(preview["after"], self.SOURCE.decode())
        self.assertEqual(self.q.get(self.run)["review"]["verdict"], "approve")
        self.submit.assert_not_called()

    def test_addition_and_deletion_outside_proposal_invalidate_approval_for_live_tree(self):
        new_file = self.root / "new_config.py"
        new_file.write_bytes(b"enabled = False\n")
        self.assert_drift()
        new_file.unlink()
        self.helper.unlink()
        self.assert_drift()

    def test_dependency_changed_after_preview_requires_fresh_confirmation_even_after_revert(self):
        selection = self.selection()
        self.helper.write_bytes(self.CHANGED)
        with self.assertRaisesRegex(ValueError, "^review_drift$"):
            self.q.integrate(self.run, **selection)
        self.assertEqual((self.root / "app.py").read_bytes(), b"value = 0\n")
        self.helper.write_bytes(self.HELPER)
        with self.assertRaisesRegex(ValueError, "preview expired"):
            self.q.integrate(self.run, **selection)
        self.assertEqual(self.q.integrate(self.run, **self.selection())["run"]["status"], "integrated")
        self.submit.assert_not_called()

    def test_selecting_only_tests_cannot_bypass_an_unselected_source_conflict(self):
        selection = self.selection(self.CASE)
        (self.root / "app.py").write_bytes(b"value = 99\n")
        with self.assertRaisesRegex(ValueError, "^review_drift$"):
            self.q.integrate(self.run, **selection)
        self.assertFalse((self.root / self.CASE).exists())
        self.assertEqual((self.root / "app.py").read_bytes(), b"value = 99\n")

    def test_review_retry_and_reassignment_do_not_discard_evidence_or_launch_on_drift(self):
        original = self.q._load(self.run)
        self.helper.write_bytes(self.CHANGED)
        for action, agent in (("retry", None), ("reassign", self.agent)):
            with self.subTest(action=action), self.assertRaisesRegex(ValueError, "^review_drift$"):
                self.q.control(self.run, action, "review", agent)
            self.assertEqual(self.q._load(self.run), original)
        self.q.control(self.run, "pause")
        self.assertEqual(self.q.get(self.run)["status"], "paused")
        self.q.control(self.run, "stop")
        self.assertEqual(self.q.get(self.run)["status"], "stopped")
        self.assert_drift()

    def test_restart_allows_only_applied_addition_modification_and_deletion(self):
        self.q.integrate(self.run, **self.selection("app.py", "obsolete.py"))
        self.assertEqual((self.root / "app.py").read_bytes(), self.SOURCE)
        self.assertFalse((self.root / "obsolete.py").exists())
        self.q.shutdown()
        self.open_queue()
        self.helper.write_bytes(self.CHANGED)
        self.assert_drift()
        self.helper.write_bytes(self.HELPER)
        remaining = self.selection()
        self.assertEqual(remaining["paths"], [self.CASE])
        self.assertEqual(self.q.integrate(self.run, **remaining)["run"]["status"], "integrated")
        self.submit.assert_not_called()

    def test_reappearing_directory_at_deleted_path_is_not_proof_of_absence(self):
        self.q.integrate(self.run, **self.selection("obsolete.py", self.CASE))
        (self.root / "obsolete.py").mkdir()
        self.assert_drift()
        (self.root / "obsolete.py").rmdir()
        self.assertEqual(self.q.integrate(self.run, **self.selection())["run"]["status"], "integrated")

    def test_ignored_output_is_outside_reviewed_file_set(self):
        selection = self.selection()
        ignored = self.root / "node_modules"
        ignored.mkdir()
        (ignored / "cache.js").write_bytes(b"// generated\n")
        self.assertEqual(self.q.integrate(self.run, **selection)["run"]["status"], "integrated")
        self.assertEqual((ignored / "cache.js").read_bytes(), b"// generated\n")

    def test_late_edit_at_backup_aborts_without_overwriting_files_or_losing_evidence(self):
        apply_changes = self.vault.apply_changes
        write = self.vault._files.write
        review = self.q.get(self.run)["review"]

        def edit_before_backup(*args, **kwargs):
            self.helper.write_bytes(self.CHANGED)
            return apply_changes(*args, **kwargs)

        def edit_after_first_write(*args, **kwargs):
            nonlocal injected
            result = write(*args, **kwargs)
            # Rollback calls this same writer. Interfere only once, after a
            # real change has been published to this isolated fixture.
            if not injected:
                injected = True
                self.assertEqual((self.root / "app.py").read_bytes(), self.SOURCE)
                self.helper.write_bytes(self.CHANGED)
            return result

        for stage in ("before_backup", "after_first_write"):
            with self.subTest(stage=stage):
                self.helper.write_bytes(self.HELPER)
                selection = self.selection()
                injected = False
                hook = (patch.object(self.vault, "apply_changes", side_effect=edit_before_backup)
                        if stage == "before_backup" else
                        patch.object(self.vault._files, "write", side_effect=edit_after_first_write))
                with hook, self.assertRaisesRegex(ValueError, "^review_drift$"):
                    self.q.integrate(self.run, **selection)
                self.assertEqual(injected, stage == "after_first_write")
                self.assertEqual(self.helper.read_bytes(), self.CHANGED)
                self.assertEqual((self.root / "app.py").read_bytes(), b"value = 0\n")
                self.assertEqual((self.root / "obsolete.py").read_bytes(), b"value = 1\n")
                self.assertFalse((self.root / self.CASE).exists())
                self.assertFalse(self.vault.status()["pending_recovery"])
                saved = self.q._load(self.run)
                self.assertNotIn("_commit", saved)
                self.assertEqual(saved["_applied"], [])
                self.assertEqual(saved["status"], "ready")
                self.assertEqual(saved["review"], review)
                self.assert_drift()
