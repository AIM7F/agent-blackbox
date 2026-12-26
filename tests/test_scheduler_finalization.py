"""Offline queue transitions. No threads, CLI launches, real profiles or process control."""
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock, patch

from blackbox.scheduler import Scheduler
from blackbox.vault import Vault


class FinalizationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name)
        self.root, self.data, profile = base / "project", base / "queue", base / "profile"
        self.root.mkdir()
        profile.mkdir()
        (self.root / "app.py").write_text("x = 0\n", encoding="utf-8")
        self.vault = Vault(self.root, base / "history")
        self.agents = [{"id": "codex", "profile": str(profile), "label": "Fixture"}]
        self.enterContext(patch("blackbox.scheduler.execute", side_effect=AssertionError("no processes")))
        self.dispatched = []
        self.open()
        self.run_id = self.q.start("Update app.py and its tests.", self.agents)["id"]

    def open(self):
        self.q = Scheduler(self.root, self.data, self.vault)
        self.addCleanup(self.q.shutdown)

        def submit(_function, key, active, _run):
            self.dispatched.append(key[1])

            def drain():
                self.assertTrue(active.cancel.is_set())
                with self.q._lock:
                    self.q._finalize(key, active, {})

            return Mock(result=drain)

        self.submission = self.enterContext(patch.object(self.q._pool, "submit", side_effect=submit))

    def complete(self, role="implementation", result=None):
        key = self.run_id, role
        active = self.q._active[key]
        if result is None:
            name = "app.py" if role == "implementation" else "tests/test_app.py"
            result = self.q._result(role, {name: "1" * 64})
        with self.q._lock:
            self.q._finalize(key, active, result)
        return active

    def test_heartbeat_failure_does_not_stop_a_worker_or_lose_final_progress(self):
        key = self.run_id, "implementation"
        with patch.object(self.q, "_save", side_effect=sqlite3.OperationalError()):
            self.q._update_live(key, pid=123, activity={"commands": 4})
            self.q._update_live(key, activity={"commands": 5}, _materialized=1)
            run = self.q.get(self.run_id)
            self.assertTrue(run["pending_save"])
            self.assertEqual(run["tasks"][0]["pid"], 123)
            self.assertNotIn("_materialized", run["tasks"][0])
            self.assertFalse(self.q._active[key].cancel.is_set())
        self.assertNotIn("pending_save", self.q.get(self.run_id))
        self.assertEqual(self.q._load(self.run_id)["tasks"][0]["pid"], 123)
        self.complete()
        task = self.q.get(self.run_id)["tasks"][0]
        self.assertEqual(task["attempts"][0]["activity"]["commands"], 5)
        self.assertEqual(task["attempts"][0]["pid"], 123)
        self.assertIsNone(task["pid"])

    def test_failed_saves_keep_ownership_preserve_siblings_and_do_not_dispatch_on_poll(self):
        with patch.object(self.q, "_save", side_effect=sqlite3.OperationalError()):
            first = self.complete()
            self.complete("tests")
            page = self.q.page()
            self.assertEqual(page["busy_id"], self.run_id)
            self.assertTrue(page["items"][0]["pending_save"])
            self.assertTrue(all(t["error"] == "pending_save" and t["pid"] is None
                                for t in page["items"][0]["tasks"][:2]))
            with self.assertRaisesRegex(ValueError, "pending_save"):
                self.q.control(self.run_id, "retry", "implementation")
            with self.assertRaisesRegex(ValueError, "active_run"):
                self.q.start("Should not launch.", self.agents)
        row = self.q.page()["items"][0]
        self.assertEqual((row["status"], row["changes"]), ("paused", 2))
        self.assertEqual([len(t["attempts"]) for t in row["tasks"]], [1, 1, 0])
        self.assertEqual(self.dispatched, ["implementation", "tests"])
        self.assertIsNone(self.q.busy_id())
        self.q.control(self.run_id, "resume")
        self.q._finalize((self.run_id, "implementation"), first, {"status": "failed"})
        self.assertEqual(self.dispatched, ["implementation", "tests", "review"])
        self.assertEqual(self.q.get(self.run_id)["tasks"][0]["status"], "done")

    def test_approved_review_survives_failed_save_and_duplicate_callback(self):
        self.complete()
        self.complete("tests")
        receipt = {"verdict": "approve", "reason": "Synthetic receipt.", "tests": "passed",
                   "reviewed_files": ["app.py", "tests/test_app.py"]}
        result = {"status": "done", "_review": receipt}
        with patch.object(self.q, "_save", side_effect=OSError()):
            active = self.complete("review", result)
            self.q._finalize((self.run_id, "review"), active, {"status": "failed"})
            self.assertIn("_review", result)
        recovered = self.q.get(self.run_id)
        self.assertEqual(recovered["status"], "ready")
        self.assertEqual(recovered["review"], receipt)
        self.assertEqual(len(recovered["tasks"][2]["attempts"]), 1)
        self.assertEqual(self.dispatched.count("review"), 1)

    def test_error_after_commit_does_not_duplicate_a_failed_attempt_or_retry(self):
        self.complete("tests")
        original = self.q._save

        def lost_acknowledgment(run):
            original(run)
            raise sqlite3.OperationalError()

        with patch.object(self.q, "_save", side_effect=lost_acknowledgment):
            old = self.complete(result={"status": "failed", "error": "offline"})
        row = self.q.get(self.run_id)
        self.assertEqual(row["status"], "paused")
        self.assertEqual(len(row["tasks"][0]["attempts"]), 1)
        self.q.control(self.run_id, "resume")
        key = self.run_id, "implementation"
        self.q._finalize(key, old, {"status": "failed"})
        self.assertEqual(self.q._active[key].number, 2)
        self.complete(result={"status": "failed", "error": "offline"})
        row = self.q.get(self.run_id)
        self.assertEqual(row["status"], "blocked")
        self.assertEqual(len(row["tasks"][0]["attempts"]), 2)
        self.assertEqual(self.dispatched.count("implementation"), 2)

    def test_failed_serial_worker_leaves_independent_work_paused_not_relaunched_by_another_run(self):
        self.q.control(self.run_id, "stop")
        self.q._capacity = 1
        self.run_id = self.q.start("A serial request.", self.agents)["id"]
        self.dispatched.clear()
        with patch.object(self.q, "_save", side_effect=OSError()):
            self.complete(result={"status": "failed", "error": "quota"})
        recovered = self.q.get(self.run_id)
        self.assertEqual(recovered["status"], "paused")
        self.assertEqual([t["status"] for t in recovered["tasks"]], ["failed", "queued", "queued"])
        self.assertFalse(self.dispatched)
        # A legacy active + blocked record should not be swept into a new request either.
        legacy = self.q._load(self.run_id)
        legacy["_mode"] = "active"
        self.q._save(legacy)
        self.assertEqual(legacy["status"], "blocked")
        fresh = self.q.start("Unrelated request.", self.agents)
        self.assertEqual(self.dispatched, ["implementation"])
        self.assertIn((fresh["id"], "implementation"), self.q._active)
        self.assertNotIn((self.run_id, "tests"), self.q._active)

    def test_stop_during_storage_failure_only_cancels_unfinished_work(self):
        with patch.object(self.q, "_save", side_effect=OSError()):
            finished = self.complete()
            pending = self.q.control(self.run_id, "stop")
            self.assertTrue(pending["pending_save"])
            self.assertFalse(finished.cancel.is_set())
            self.assertEqual(self.q.busy_id(), self.run_id)
        row = self.q.get(self.run_id)
        self.assertEqual(row["status"], "stopped")
        self.assertEqual([t["status"] for t in row["tasks"]], ["done", "stopped", "queued"])
        self.assertIsNone(self.q.busy_id())
        self.assertEqual(self.dispatched, ["implementation", "tests"])

    def test_shutdown_retries_completed_failed_task_without_replaying_it(self):
        self.complete("tests")
        with patch.object(self.q, "_save", side_effect=OSError()):
            self.complete(result={"status": "failed", "error": "quota"})
        self.q.shutdown()
        self.open()
        row = self.q.get(self.run_id)
        self.assertEqual(row["status"], "blocked")
        self.assertEqual(row["tasks"][0]["error"], "quota")
        self.assertEqual(self.dispatched, ["implementation", "tests"])

    def test_unwritable_shutdown_releases_owner_and_recovers_no_stale_pids(self):
        self.q._update_live((self.run_id, "implementation"), pid=123)
        with patch.object(self.q, "_save", side_effect=sqlite3.OperationalError()):
            self.complete()
            self.q.shutdown()
            self.q.shutdown()
        self.open()
        row = self.q.get(self.run_id)
        self.assertEqual(row["status"], "paused")
        self.assertTrue(all(t["pid"] is None for t in row["tasks"]))
        self.assertIsNone(self.q.busy_id())
        self.assertEqual(self.dispatched, ["implementation", "tests"])

    def test_failed_dispatch_and_failed_cleanup_do_not_leave_phantom_worker(self):
        self.complete()
        self.submission.side_effect = RuntimeError()
        self.complete("tests")
        row = self.q.get(self.run_id)
        self.assertEqual(row["status"], "paused")
        self.assertEqual(row["tasks"][2]["error"], "worker_start")
        self.assertIsNone(self.q.busy_id())
        self.assertEqual(self.dispatched, ["implementation", "tests"])
