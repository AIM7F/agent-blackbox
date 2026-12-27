"""Queue boundary acceptance with synthetic inputs only.

Run from the repository root with python -B -m unittest acceptance.test_queue_boundaries.
SQLite, snapshots, confirmations and the controller are real. No child worker,
account, network, machine restart or provider outcome is exercised here.
"""
from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from blackbox import adapters, connections
from blackbox.jobs_plan import review_result
from blackbox.service import Service


class QueueBoundaries(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(TemporaryDirectory(prefix="abq-"))).resolve()
        self.enterContext(patch.object(Path, "home", return_value=base))
        self.enterContext(patch.object(connections, "os", SimpleNamespace(environ={})))
        self.enterContext(patch("blackbox.projects.Thread"))
        self.enterContext(patch("blackbox.projects.DirectoryObserver"))
        for name in ("subprocess.Popen", "blackbox.scheduler.execute", "blackbox.adapters.build_job",
                     "blackbox.adapters.build_resume", "blackbox.adapters.read_session",
                     "blackbox.connections.HTTPSConnection", "blackbox.service.launch_config",
                     "socket.create_connection", "socket.socket.connect", "socket.getaddrinfo"):
            guard = self.enterContext(patch(name, side_effect=AssertionError(name)))
            self.addCleanup(guard.assert_not_called)
        self.sent = []
        self.enterContext(patch("blackbox.scheduler.ThreadPoolExecutor")).return_value.submit.side_effect = self.hold
        self.providers = [{"id": "gemini"}, {"id": "codex"}]
        for provider in self.providers:
            (base / provider["id"]).mkdir()
        (base / "gemini" / ".gemini").mkdir()
        self.enterContext(patch.object(adapters, "profile_home", side_effect=lambda name, profile=None: base / name))
        self.enterContext(patch.object(adapters, "detect", return_value=[
            {**p, "available": True} for p in self.providers]))
        self.root = base / "sample"
        self.root.mkdir()
        (self.root / "calc.py").write_bytes(b"VALUE = 0\n")
        self.service = Service(base / "library")
        self.addCleanup(self.service.close)
        self.project = self.service.request("protect", {"agent": "codex", "root": str(self.root)})["id"]
        self.run = self.request("start", agents=self.providers, goal="Change calc.py and add tests.")["id"]

    @property
    def queue(self):
        return self.service.schedulers[self.project]

    def request(self, method, **params):
        return self.service.request(method, {"project": self.project, "confirmed": True, **params})

    def hold(self, worker, key, active, run):
        """Hold a submitted attempt in memory. Only an explicit drain releases it."""
        self.sent.append((key[1], active.number))
        owner = worker.__self__

        def drain():
            self.assertTrue(active.cancel.is_set())
            with owner._lock:
                owner._finalize(key, active, {})

        return SimpleNamespace(result=drain)

    def finish(self, role, result):
        queue, key = self.queue, (self.run, role)
        with queue._lock:
            pending = queue._active[key]
            queue._finalize(key, pending, result)
        return pending

    def change(self, role):
        file, body = ("calc.py", b"VALUE = 1\n") if role == "implementation" else (
            "tests/test_calc.py", b"from unittest import TestCase\nfrom calc import VALUE\n\n"
            b"class Case(TestCase):\n    def test_value(self):\n        self.assertEqual(VALUE, 1)\n")
        self.finish(role, self.queue._result(role, {file: self.queue._work.store(body)}))

    def version(self, role):
        task = next(t for t in self.queue.get(self.run)["tasks"] if t["id"] == role)
        return {key: task[key] for key in ("attempt", "agent", "status", "label")}

    def control(self, action, role=None, **params):
        if role:
            params.setdefault("expected_task", self.version(role))
            params["task"] = role
        return self.request("control", action=action, run=self.run, **params)

    def reopen(self):
        self.service.schedulers.pop(self.project).shutdown()
        return self.request("runs", paged=True)

    def fail_takeover(self):
        with patch.object(self.queue._work, "materialize", side_effect=OSError("synthetic staging failure")):
            with self.assertRaisesRegex(OSError, "synthetic staging failure"):
                self.control("takeover", "implementation")

    def test_failed_manual_takeover_after_drain_is_resumable(self):
        self.change("tests")
        original = self.queue.get(self.run)["tasks"][1]
        self.fail_takeover()
        page = self.request("runs", paged=True)
        saved = page["items"][0]
        self.assertEqual(saved["tasks"][1], original)
        self.assertFalse(self.queue._active)
        self.assertEqual((saved["status"], page["busy_id"]), ("paused", None))
        self.control("resume")
        self.assertEqual(self.sent, [("implementation", 1), ("tests", 1), ("implementation", 2)])

    def test_failed_takeover_leaves_active_sibling_free_to_finish(self):
        sibling = self.queue._active[self.run, "tests"]
        self.fail_takeover()
        self.assertIs(self.queue._active[self.run, "tests"], sibling)
        self.assertFalse(sibling.cancel.is_set())
        self.assertEqual(self.queue.busy_id(), self.run)
        self.assertNotIn((self.run, "implementation"), self.queue._active)
        self.change("tests")
        saved = self.queue.get(self.run)
        self.assertEqual(saved["tasks"][1]["files"], ["tests/test_calc.py"])
        self.assertEqual(saved["tasks"][1]["status"], "done")
        self.assertIsNone(self.queue.busy_id())
        self.assertEqual(saved["status"], "paused")
        self.control("resume")
        self.assertEqual(self.sent[2:], [("implementation", 2)])
        self.change("implementation")
        self.assertEqual(self.sent[3:], [("review", 1)])
        self.assertEqual(self.queue.get(self.run)["tasks"][1], saved["tasks"][1])

    def test_failed_takeover_during_review_preserves_both_completed_authors(self):
        self.change("implementation")
        self.change("tests")
        authors = self.queue.get(self.run)["tasks"][:2]
        self.fail_takeover()
        page = self.request("runs", paged=True)
        saved = page["items"][0]
        self.assertEqual(saved["tasks"][:2], authors)
        self.assertEqual((saved["status"], page["busy_id"]), ("paused", None))
        self.assertEqual(saved["review"]["verdict"], "pending")
        self.control("resume")
        self.assertEqual(self.sent[2:], [("review", 1), ("review", 2)])

    def test_collecting_on_reopen_never_counts_as_completed_work(self):
        self.change("implementation")
        before = self.queue.get(self.run)
        self.queue._update_live((self.run, "tests"), status="collecting")
        old = self.version("tests")
        page = self.reopen()
        saved = page["items"][0]
        self.assertEqual((saved["status"], page["busy_id"]), ("paused", None))
        self.assertEqual(saved["tasks"][0], before["tasks"][0])
        self.assertEqual(saved["tasks"][1]["status"], "paused")
        self.assertEqual(saved["review"]["verdict"], "pending")
        self.assertEqual(len(self.sent), 2)
        self.control("resume")
        with self.assertRaisesRegex(ValueError, "^task_changed$"):
            self.control("retry", "tests", expected_task=old)
        self.assertEqual(self.sent[-1], ("tests", 2))
        self.assertFalse(self.queue._active[self.run, "tests"].cancel.is_set())
        self.change("tests")
        self.assertEqual(self.sent[2:], [("tests", 2), ("review", 1)])

    def test_disabled_team_after_reopen_can_be_stopped_but_not_retargeted(self):
        self.change("tests")
        self.control("stop")
        self.request("settings", fields={"blocked_agents": ["claude", "antigravity", "gemini"]})
        stopped = self.reopen()["items"][0]
        self.assertEqual(stopped["status"], "stopped")
        for action in ("resume", "reassign", "retry", "takeover", "complete"):
            with self.subTest(action=action), self.assertRaisesRegex(ValueError, "^agent_blocked$"):
                params = {"agent": self.providers[1]} if action == "reassign" else {}
                self.control(action, "implementation" if action != "resume" else None, **params)
        self.assertEqual(self.queue.get(self.run), stopped)
        self.assertEqual(self.control("pause")["status"], "paused")
        self.assertEqual(self.control("stop")["status"], "stopped")
        self.assertEqual(len(self.sent), 2)
        self.request("settings", fields={"blocked_agents": ["claude", "antigravity"]})
        self.assertEqual(len(self.sent), 2)
        self.control("resume")
        self.assertEqual(self.sent[2:], [("implementation", 2)])

    def review(self, module="test_calc"):
        """Exercise the review parser with a synthetic event, never run its command."""
        run = self.queue._load(self.run)
        events = [{"kind": "test", "exit_code": 0, "command": "python -B -m unittest discover -s tests -v",
                   "output": f"test_value ({module}.Case.test_value) ... ok\nRan 1 test in 0.001s\nOK\n"}]
        claim = json.dumps({"verdict": "approve", "reason": "Synthetic review.",
                            "reviewed_files": sorted(run["_proposal"])})
        verdict = review_result(claim, events, list(run["_proposal"]), workspace=run["tasks"][2]["workspace"])
        fields = {"exit_code": 0, "evidence": self.queue._evidence(events, run, {})}
        return self.queue._completed_review(run, verdict, fields)

    def selection(self):
        items = self.request("proposals", run=self.run)
        return {"run": self.run, "paths": [p["path"] for p in items],
                "expected": {p["path"]: p["before"] for p in items},
                "proposed": {p["path"]: p["after"] for p in items}}

    def ready(self):
        self.change("implementation")
        self.change("tests")
        self.finish("review", self.review())
        self.assertEqual(self.queue.get(self.run)["status"], "ready")
        return self.selection()

    def assert_inactive_merge_rejected(self, action):
        selection = self.ready()
        self.request(action)
        history = self.request("runs")
        self.assertEqual(history[0]["review"]["test_receipt"]["matched_files"], ["tests/test_calc.py"])
        with patch.object(self.queue.vault, "apply_changes", side_effect=AssertionError("unexpected write")) as write:
            with self.assertRaisesRegex(ValueError, "^(paused|archived|project_archived)$"):
                self.request("integrate", **selection)
            write.assert_not_called()
        self.assertEqual((self.root / "calc.py").read_bytes(), b"VALUE = 0\n")
        self.assertFalse((self.root / "tests").exists())
        self.request("resume" if action == "pause" else "unarchive")
        merged = self.request("integrate", **self.selection())
        self.assertEqual(merged["run"]["status"], "integrated")
        self.assertEqual((self.root / "calc.py").read_bytes(), b"VALUE = 1\n")
        self.assertEqual(len(self.sent), 3)

    def test_paused_project_rejects_previously_confirmable_merge(self):
        self.assert_inactive_merge_rejected("pause")

    def test_archived_project_rejects_previously_confirmable_merge(self):
        self.assert_inactive_merge_rejected("archive")

    def test_stopped_reviewer_cannot_supply_a_receipt_to_a_new_attempt(self):
        selection = self.ready()
        self.control("retry", "review")
        key = self.run, "review"
        old, receipt = self.queue._active[key], self.review()
        self.control("stop")
        with self.assertRaisesRegex(ValueError, "independent review"):
            self.request("integrate", **selection)
        self.control("resume")
        current = self.queue._active[key]
        self.assertIsNot(old, current)
        with self.queue._lock:
            self.queue._finalize(key, old, receipt)
        self.assertIs(self.queue._active[key], current)
        self.assertEqual(self.queue.get(self.run)["review"]["verdict"], "pending")
        self.finish("review", self.review(module="test_unrelated"))
        self.assertEqual(self.queue.get(self.run)["review"]["verdict"], "unverified")
        with self.assertRaisesRegex(ValueError, "independent review"):
            self.request("integrate", **self.selection())
        self.control("retry", "review")
        self.finish("review", self.review())
        with self.assertRaisesRegex(ValueError, "preview expired"):
            self.request("integrate", **selection)
        merged = self.request("integrate", **self.selection())
        self.assertEqual(merged["run"]["status"], "integrated")
        self.assertEqual(self.sent[2:], [("review", n) for n in (1, 2, 3, 4)])


if __name__ == "__main__":
    unittest.main()
