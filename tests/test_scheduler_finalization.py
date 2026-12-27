"""Offline queue transitions. No threads, CLI launches, real profiles or process control."""
from copy import deepcopy
import json
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from blackbox.jobs_plan import review_result
from blackbox.scheduler import Scheduler, _failure
from blackbox.vault import Vault


class FinalizationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name)
        self.enterContext(patch.object(Path, "home", return_value=base))
        for name in ("subprocess.Popen", "blackbox.scheduler.execute", "blackbox.adapters.build_job",
                     "socket.create_connection", "socket.socket.connect", "blackbox.connections.HTTPSConnection"):
            guard = self.enterContext(patch(name, side_effect=AssertionError(name)))
            self.addCleanup(guard.assert_not_called)
        self.root, self.data, profile = base / "project", base / "queue", base / "profile"
        self.root.mkdir()
        profile.mkdir()
        (self.root / "app.py").write_text("x = 0\n", encoding="utf-8")
        self.vault = Vault(self.root, base / "history")
        self.agents = [{"id": "codex", "profile": str(profile), "label": "Fixture"}]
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

    def test_diagnostic_chatter_does_not_imply_provider_failure(self):
        for text in ("Connection established", "Temporary file created", "temporary output",
                     "loaded 503 entries", "Cache unavailable", "connection metadata", ""):
            with self.subTest(text=text):
                self.assertEqual(_failure(1, text)[0], "interrupted")
        for text in ("connection reset by peer", "HTTP 503", "status: 502", "failed to connect",
                     "request timed out", "ECONNREFUSED", "service temporarily unavailable"):
            with self.subTest(text=text):
                self.assertEqual(_failure(1, text)[0], "offline")
        for text, expected in (("HTTP 429 network offline", "quota"),
                               ("unauthorized: connection reset", "access"),
                               ("tool requires approval: connection lost", "approval_required")):
            self.assertEqual(_failure(1, text)[0], expected)

    def test_staging_timeout_is_distinct_from_agent_exit(self):
        self.complete("implementation")
        self.complete("tests")
        key = self.run_id, "review"
        run = self.q._load(self.run_id)
        with patch.object(self.q._work, "materialize",
                          side_effect=subprocess.TimeoutExpired(["private_path_sentinel"], 10)):
            self.q._worker(key, self.q._active[key], run)
        stored = self.q._load(self.run_id)
        self.assertEqual([t["status"] for t in stored["tasks"]], ["done", "done", "failed"])
        review = stored["tasks"][-1]
        self.assertEqual(review["error"], "workspace_timeout")
        self.assertEqual(review["attempt"], 1)
        self.assertIsNone(review.get("launched_at"))
        self.assertNotIn("private_path_sentinel", json.dumps(stored))
        self.assertEqual(self.dispatched.count("review"), 1)

    def complete(self, role="implementation", result=None):
        key = self.run_id, role
        active = self.q._active[key]
        if result is None:
            name = "app.py" if role == "implementation" else "tests/test_app.py"
            result = self.q._result(role, {name: "1" * 64})
        with self.q._lock:
            self.q._finalize(key, active, result)
        return active

    def review(self):
        run = self.q._load(self.run_id)
        events = [{"kind": "test", "command": "python -B -m unittest discover -s tests -v",
                   "exit_code": 0, "output": "test_one (test_app.Case.test_one) ... ok\nRan 1 test in 0.010s\nOK\n"}]
        message = json.dumps({"verdict": "approve", "reason": "Synthetic receipt.",
                              "reviewed_files": ["app.py", "tests/test_app.py"]})
        verdict = review_result(message, events, list(run["_proposal"]), workspace=run["tasks"][2]["workspace"])
        self.assertEqual(verdict["verdict"], "approve")
        fields = {"exit_code": 0, "evidence": self.q._evidence(events, run, {})}
        return self.q._completed_review(run, verdict, fields)

    def approved(self):
        for role, path, data in (("implementation", "app.py", b"x = 2\n"),
                                 ("tests", "tests/test_app.py", b"def test_one(): pass\n")):
            self.complete(role, self.q._result(role, {path: self.q._work.store(data)}))
        self.complete("review", self.review())
        row = self.q._load(self.run_id)
        self.assertEqual(row["status"], "ready")
        return row

    def replace_stored(self, row):
        with self.q._db:
            self.q._db.execute("UPDATE runs SET status=?,payload=? WHERE id=?",
                               (row["status"], json.dumps(row), self.run_id))

    def merge(self, *paths):
        preview = {row["path"]: row for row in self.q.preview(self.run_id)}
        return self.q.integrate(self.run_id, list(paths), {p: preview[p]["before"] for p in paths},
                                proposed={p: preview[p]["after"] for p in paths})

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

    def test_old_confirmation_cannot_interrupt_a_replacement_or_invalidate_new_review(self):
        def seen():
            task = self.q.get(self.run_id)["tasks"][0]
            return {k: task[k] for k in ("attempt", "status", "agent", "label")}

        first = seen()
        self.complete(result={"status": "failed", "error": "interrupted"})
        replacement = self.q._active[(self.run_id, "implementation")]
        current = seen()
        self.assertEqual(current, {**first, "attempt": first["attempt"] + 1})
        with self.assertRaisesRegex(ValueError, "^task_changed$"):
            self.q.control(self.run_id, "retry", "implementation", expected_task=first)
        self.assertFalse(replacement.cancel.is_set())
        self.assertEqual(seen(), current)
        self.complete()
        self.complete("tests")
        reviewer = self.q._active[(self.run_id, "review")]
        before = self.q.get(self.run_id)
        with self.assertRaisesRegex(ValueError, "^task_changed$"):
            self.q.control(self.run_id, "takeover", "implementation", expected_task=current)
        self.assertFalse(reviewer.cancel.is_set())
        self.assertEqual(self.q.get(self.run_id), before)
        self.assertEqual(self.dispatched, ["implementation", "tests", "implementation", "review"])

    def test_legacy_drained_dependency_is_paused_on_restart(self):
        self.complete("tests")
        self.q.control(self.run_id, "pause")
        row = self.q._load(self.run_id)
        row.update(_mode="active", status="queued")
        self.replace_stored(row)
        self.q.shutdown()
        self.open()
        self.assertIsNone(self.q.busy_id())
        self.assertEqual(self.q.get(self.run_id)["status"], "paused")
        self.assertEqual(self.dispatched, ["implementation", "tests"])
        self.q.control(self.run_id, "resume")
        self.assertEqual(self.dispatched, ["implementation", "tests", "implementation"])

    def test_interrupted_manual_copy_cannot_be_adopted_by_the_next_worker(self):
        self.complete("tests")
        partial = self.q._work.path(self.run_id, "implementation", 2)

        def incomplete(*args):
            partial.mkdir(parents=True)
            (partial / "app.py").write_bytes(b"unfinished\n")
            raise OSError("incomplete staging")

        with patch.object(self.q._work, "materialize", side_effect=incomplete):
            with self.assertRaisesRegex(OSError, "incomplete staging"):
                self.q.control(self.run_id, "takeover", "implementation")
        self.assertIsNone(self.q.busy_id())
        self.q.shutdown()
        self.open()
        next_run = self.q.control(self.run_id, "resume")
        author, tester, _ = next_run["tasks"]
        self.assertEqual(author["attempt"], 3)
        self.assertNotEqual(Path(author["workspace"]), partial)
        self.assertEqual((partial / "app.py").read_bytes(), b"unfinished\n")
        self.assertEqual(tester["status"], "done")
        self.assertEqual(self.dispatched, ["implementation", "tests", "implementation"])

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
        result = self.review()
        receipt = result["_review"]
        with patch.object(self.q, "_save", side_effect=OSError()):
            active = self.complete("review", result)
            self.q._finalize((self.run_id, "review"), active, {"status": "failed"})
            self.assertIn("_review", result)
        recovered = self.q.get(self.run_id)
        self.assertEqual(recovered["status"], "ready")
        self.assertEqual(recovered["review"], receipt)
        self.assertEqual(len(recovered["tasks"][2]["attempts"]), 1)
        self.assertEqual(self.dispatched.count("review"), 1)

    def test_saved_approval_requires_matching_files_roles_proof_and_worker_evidence(self):
        valid = self.approved()
        for part in ("legacy", "binding", "test", "same_paths", "attempt", "account", "evidence", "code",
                     "goal", "context", "plan"):
            with self.subTest(part=part):
                row = deepcopy(valid)
                reviewer = row["tasks"][2]
                if part in ("legacy", "test"):
                    del row["review"]["test_receipt"]
                if part in ("legacy", "binding"):
                    del reviewer["_review_binding"]
                if part == "same_paths":
                    replacement = self.q._work.store(b"x = 123\n")
                    row["tasks"][0]["_changes"]["app.py"] = row["_proposal"]["app.py"] = replacement
                if part == "attempt":
                    author = row["tasks"][0]
                    author["attempt"] += 1
                    author["workspace"] = str(self.q._work.path(self.run_id, author["id"], author["attempt"]))
                if part == "account":
                    row["_agents"][0]["identity"] = "7" * 64
                if part == "evidence":
                    reviewer["evidence"][0]["exit_code"] = 1
                if part == "code":
                    reviewer["exit_code"] = False
                if part == "goal":
                    row["goal"] = "Alternate task"
                if part == "context":
                    row["_context"] = "Different acceptance criteria"
                if part == "plan":
                    row["plan"]["features"] = ["Different feature"]
                self.replace_stored(row)
                visible = self.q.get(self.run_id)
                self.assertEqual((visible["status"], visible["review"]["verdict"]), ("review", "unverified"))
                self.assertNotIn("_stale_approval", visible)
                self.assertNotIn("_review_binding", visible["tasks"][2])
                with self.assertRaisesRegex(ValueError, "independent review"):
                    self.merge("app.py")
        self.assertEqual((self.root / "app.py").read_text(), "x = 0\n")
        self.replace_stored(valid)
        self.q.shutdown()
        self.open()
        self.assertEqual(self.q.get(self.run_id)["status"], "ready")
        self.assertEqual(self.dispatched, ["implementation", "tests", "review"])

    def test_consistent_fingerprint_does_not_replace_a_valid_python_test_receipt(self):
        valid = self.approved()
        for invalid in ({"runner": "unknown"}, {"executed": False}, {"executed": 0},
                        {"binding": "unverified"}, {"matched_files": ["tests/test_other.py"]}):
            with self.subTest(invalid=invalid):
                row = deepcopy(valid)
                row["review"]["test_receipt"].update(invalid)
                reviewer = row["tasks"][2]
                fields = {"exit_code": 0, "evidence": reviewer["evidence"]}
                stamped = self.q._completed_review(row, row["review"], fields)
                reviewer["_review_binding"] = stamped["_review_binding"]
                self.replace_stored(row)
                self.assertEqual(self.q.get(self.run_id)["review"]["verdict"], "unverified")

    def test_interrupted_old_partial_commit_recovers_existing_files_without_replaying_or_approving_more(self):
        legacy = self.approved()
        del legacy["tasks"][2]["_review_binding"]
        del legacy["review"]["test_receipt"]
        legacy.update(status="committing", _mode="committing", _commit=["app.py"])
        self.replace_stored(legacy)
        (self.root / "app.py").write_bytes(b"x = 2\n")
        self.q.shutdown()
        with patch.object(self.vault, "apply_changes", side_effect=AssertionError("No replay")):
            self.open()
            recovered = self.q.get(self.run_id)
            self.assertEqual(recovered["recovery"], "matched")
            self.assertEqual(recovered["integrated_files"], ["app.py"])
            self.assertEqual(recovered["status"], "review")
            with self.assertRaisesRegex(ValueError, "independent review"):
                self.merge("tests/test_app.py")
        self.assertFalse((self.root / "tests" / "test_app.py").exists())

    def test_partial_legacy_approval_reopens_only_for_safe_review_then_finishes(self):
        self.approved()
        self.merge("app.py")
        legacy = self.q._load(self.run_id)
        del legacy["tasks"][2]["_review_binding"]
        del legacy["review"]["test_receipt"]
        self.replace_stored(legacy)
        self.q.shutdown()
        self.open()
        run = self.q.get(self.run_id)
        self.assertEqual(run["status"], "review")
        self.assertEqual(run["integrated_files"], ["app.py"])
        self.assertIn("fresh independent review", run["review"]["reason"])
        for action, role in (("retry", "tests"), ("takeover", "implementation"), ("complete", "tests"),
                             ("reassign", "review"), ("reassign", "implementation")):
            with self.subTest(action=action, role=role), self.assertRaisesRegex(ValueError, "^partial_integration$"):
                self.q.control(self.run_id, action, role, self.agents[0])
        self.q.control(self.run_id, "pause")
        self.assertEqual(self.q.control(self.run_id, "resume")["status"], "review")
        self.assertEqual(self.dispatched, ["implementation", "tests", "review"])
        self.q.control(self.run_id, "retry", "review")
        self.q.control(self.run_id, "stop")
        self.q.control(self.run_id, "resume")
        self.assertEqual(self.dispatched, ["implementation", "tests", "review", "review", "review"])
        self.complete("review", self.review())
        after = self.q._load(self.run_id)
        self.assertEqual(after["_stale_approval"]["review"], legacy["review"])
        self.assertEqual(after["_proposal"], legacy["_proposal"])
        self.assertEqual(self.merge("tests/test_app.py")["run"]["status"], "integrated")
        historical = self.q._load(self.run_id)
        del historical["tasks"][2]["_review_binding"]
        del historical["review"]["test_receipt"]
        self.replace_stored(historical)
        self.q.shutdown()
        self.open()
        self.assertEqual(self.q.get(self.run_id)["status"], "integrated")
        self.assertEqual((self.root / "app.py").read_text(), "x = 2\n")

    def test_drift_on_either_side_of_partial_merge_prevents_new_review(self):
        self.approved()
        self.merge("app.py")
        self.q.control(self.run_id, "pause")
        for path in ("app.py", "tests/test_app.py"):
            with self.subTest(path=path):
                (self.root / "app.py").write_bytes(b"x = 2\n")
                file = self.root / path
                file.parent.mkdir(exist_ok=True)
                file.write_bytes(b"external = True\n")
                for action, task in (("retry", "review"), ("resume", None)):
                    with self.assertRaisesRegex(ValueError, "^stale$"):
                        self.q.control(self.run_id, action, task)
                self.assertEqual(file.read_bytes(), b"external = True\n")
        self.assertEqual(self.dispatched, ["implementation", "tests", "review"])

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
