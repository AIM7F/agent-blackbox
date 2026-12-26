"""Offline service-to-queue checks. No native agent, provider home or transport."""
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from blackbox import adapters, connections
from blackbox.jobs_plan import instructions, review_result
from blackbox.scheduler import Scheduler, _Attempt
from blackbox.service import Service


class HandoffScopeTests(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(Path, "home", return_value=base))
        self.enterContext(patch.object(connections, "os", SimpleNamespace(environ={})))
        self.enterContext(patch.object(Scheduler, "_drive"))
        for name in ("subprocess.Popen", "blackbox.scheduler.execute", "blackbox.adapters.build_job",
                     "socket.create_connection", "socket.socket.connect", "blackbox.connections.HTTPSConnection"):
            guard = self.enterContext(patch(name, side_effect=AssertionError(name)))
            self.addCleanup(guard.assert_not_called)
        homes = {name: base / name for name in ("gemini", "codex")}
        for folder in homes.values():
            folder.mkdir()
        (homes["gemini"] / ".gemini").mkdir()
        self.enterContext(patch.object(adapters, "profile_home", side_effect=lambda name, profile=None:
                                      Path(profile) if profile else base / name))
        self.enterContext(patch.object(adapters, "detect", return_value=[
            {"id": name, "available": True} for name in homes
        ]))
        project = base / "project"
        project.mkdir()
        (project / "calc.py").write_bytes(b"VALUE = 1\n")
        self.app = Service(base / "library")
        self.addCleanup(self.app.close)
        self.project = self.app.request("protect", {"root": str(project), "agent": "codex"})["id"]
        self.selected = [{"id": "gemini"}, {"id": "codex"}]

    def call(self, method, **options):
        return self.app.request(method, {"project": self.project, "confirmed": True, **options})

    def handoff(self, **options):
        return self.call("handoff", target=self.selected[0], partners=self.selected[1:],
                         text="Continue only with the reviewed brief.", **options)

    def offline(self, run, role):
        """Publish one synthetic offline result through the real finalization boundary."""
        queue = self.app.schedulers[self.project]
        with queue._lock:
            current = queue._load(run["id"])
            task = next(t for t in current["tasks"] if t["id"] == role)
            task["attempt"] += 1
            task.update(status="running", workspace=str(queue._work.path(run["id"], role, task["attempt"])))
            queue._save(current)
            key = run["id"], role
            active = queue._active[key] = _Attempt(number=task["attempt"])
            queue._finalize(key, active, {"status": "failed", "error": "offline"})
            return next(t for t in queue.get(run["id"])["tasks"] if t["id"] == role)

    def test_optional_partner_must_be_a_separate_codex(self):
        for partner, code in (("gemini", "invalid_profile"), ("codex", "account_switch")):
            with self.subTest(partner=partner), self.assertRaisesRegex(ValueError, "^" + code + "$"):
                self.call("handoff", target={"id": "codex"}, partners=[{"id": partner}], text="Continue.")
        self.assertEqual(self.call("runs"), [])

    def test_handoff_retry_never_implicitly_exchanges_roles(self):
        run = self.handoff(_handoff=False)
        self.assertNotIn("_handoff", run)
        for role, provider in (("implementation", "gemini"), ("tests", "codex"), ("review", "codex")):
            with self.subTest(role=role):
                retried = self.offline(run, role)
                self.assertEqual((retried["agent"], retried["status"]), (provider, "queued"))
        failed = self.offline(run, "implementation")
        self.assertEqual((failed["agent"], failed["status"]), ("gemini", "failed"))
        reassigned = self.call("control", run=run["id"], action="reassign", task="implementation",
                               agent={"id": "codex"})
        self.assertEqual(reassigned["tasks"][0]["agent"], "codex")
        self.assertEqual(self.offline(run, "implementation")["agent"], "codex")

    def test_existing_handoff_without_new_flag_retains_its_provider(self):
        run = self.handoff()
        queue = self.app.schedulers[self.project]
        old = queue._load(run["id"])
        del old["_handoff"]
        queue._save(old)
        self.assertEqual(self.offline(run, "implementation")["agent"], "gemini")

    def test_regular_team_can_still_fail_over_even_with_handoff_words_in_its_goal(self):
        run = self.call("start", goal="Continue the unfinished project task described in the reviewed handoff.",
                        agents=self.selected, _handoff=True)
        self.assertEqual(self.offline(run, "implementation")["agent"], "codex")

    def test_only_edited_brief_and_counted_evidence_reach_review_prompt(self):
        removed = "Private note omitted by the user"
        self.call("add_note", text=removed)
        with patch.object(self.app, "_packet", side_effect=AssertionError("must not rebuild the brief")):
            public = self.handoff()
        queue = self.app.schedulers[self.project]
        run = queue._load(public["id"])
        self.assertEqual(run["_context"], "Continue only with the reviewed brief.")
        author, tester, reviewer = run["tasks"]
        for worker in (author, tester):
            prompt = instructions(run, worker)
            self.assertNotIn(removed, prompt)
            self.assertIn(run["_context"], prompt)
        author["files"] = ["calc.py"]
        run["_proposal"] = {"calc.py": queue._work.store(b"VALUE = 2\n")}
        author["evidence"] = [
            {"kind": "test", "command": "private invocation", "exit_code": 0, "text": removed},
            {"kind": "error", "command": "other invocation", "exit_code": 1, "text": removed},
            {"kind": "result", "exit_code": None, "text": removed, "truncated": True},
        ]
        original = deepcopy(author["evidence"])
        material = queue._work.review_material(run)
        summary = json.loads(material)["workers"][0]["worker_evidence_summary"]
        self.assertEqual(summary, {"recorded_events": 3, "test_events": 1, "zero_exits": 1,
                                   "nonzero_exits": 1, "unknown_exits": 1, "truncated_events": 1})
        prompt = instructions(run, reviewer, material)
        self.assertIn(run["_context"], prompt)
        self.assertIn("+VALUE = 2", prompt)
        self.assertIn("python -B -m unittest discover", prompt)
        self.assertNotIn(removed, prompt)
        self.assertNotIn("invocation", material)
        self.assertEqual(author["evidence"], original)
        claim = json.dumps({"verdict": "approve", "reviewed_files": ["calc.py"], "reason": "Looks good"})
        self.assertNotEqual(review_result(claim, [], ["calc.py"])["verdict"], "approve")

    def test_unarchiving_an_overlapping_parent_keeps_the_correct_history_only_reason(self):
        self.call("archive")
        with patch.object(self.app.projects, "root", side_effect=ValueError("project_overlap")):
            restored = self.call("unarchive")
        self.assertFalse(restored["active"])
        self.assertFalse(restored["archived"])
        self.assertEqual(self.app.db.project(self.project)["error"], "project_overlap")

    def test_overlapping_parent_with_unloaded_history_can_only_be_frozen(self):
        self.handoff()
        queue = self.app.schedulers.pop(self.project)
        queue.shutdown()
        source = queue.data / "queue.sqlite3"
        previous = source.read_bytes()
        with patch.object(self.app.projects, "root", side_effect=ValueError("root_changed")):
            with self.assertRaisesRegex(ValueError, "^root_changed$"):
                self.call("pause")
        with patch.object(self.app.projects, "root", side_effect=ValueError("project_overlap")):
            self.assertFalse(self.call("pause")["active"])
            self.assertTrue(self.call("archive")["archived"])
            self.assertFalse(self.call("unarchive")["active"])
            self.assertEqual(self.app.db.project(self.project)["error"], "project_overlap")
            self.assertTrue(self.call("history", saved=True))
            with self.assertRaisesRegex(ValueError, "^project_overlap$"):
                self.call("resume")
        self.assertNotIn(self.project, self.app.schedulers)
        self.assertEqual(source.read_bytes(), previous)

    def test_loaded_busy_queue_still_blocks_parent_pause_and_archive(self):
        run = self.handoff()
        with patch.object(self.app.projects, "root", side_effect=ValueError("project_overlap")):
            for action in ("pause", "archive"):
                with self.subTest(action=action), self.assertRaisesRegex(ValueError, "^active_run$"):
                    self.call(action)
        self.assertEqual(self.app.schedulers[self.project].busy_id(), run["id"])
