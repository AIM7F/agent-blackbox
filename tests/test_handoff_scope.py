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
        homes = {name: base / name for name in ("gemini", "codex", "antigravity")}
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
        if method == "control" and options.get("task") and "expected_task" not in options:
            run = self.app.schedulers[self.project].get(options["run"])
            task = next(t for t in run["tasks"] if t["id"] == options["task"])
            options["expected_task"] = {k: task[k] for k in ("attempt", "status", "agent", "label")}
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

    def reopen(self):
        self.app.schedulers.pop(self.project).shutdown()
        return self.call("runs")[0]

    def guarded_team(self):
        self.call("settings", fields={"blocked_agents": ["claude"]})
        run = self.call("start", goal="Update calc.py and tests.",
                        agents=[{"id": "antigravity"}, {"id": "codex"}])
        queue = self.app.schedulers[self.project]
        key = run["id"], "implementation"
        queue._active[key] = _Attempt()
        try:
            self.assertTrue(queue._require_settings(key, {"proxy": "synthetic only"}))
        finally:
            queue._active.pop(key)
        return run

    def test_optional_partner_must_be_a_separate_codex(self):
        for partner, code in (("gemini", "invalid_profile"), ("codex", "account_switch")):
            with self.subTest(partner=partner), self.assertRaisesRegex(ValueError, "^" + code + "$"):
                self.call("handoff", target={"id": "codex"}, partners=[{"id": partner}], text="Continue.")
        self.assertEqual(self.call("runs"), [])

    def test_service_requires_the_exact_task_seen_when_confirming(self):
        run = self.handoff()
        queue = self.app.schedulers[self.project]
        role = run["tasks"][0]
        seen = {k: role[k] for k in ("attempt", "status", "agent", "label")}
        args = {"project": self.project, "run": run["id"], "task": role["id"], "confirmed": True}
        bad = [None, {}, [], {"attempt": 0}, {**seen, "extra": True}, {**seen, "attempt": False},
               {**seen, "attempt": 0.0}, {**seen, "attempt": 1}, {**seen, "status": "running"},
               {**seen, "agent": "codex"}, {**seen, "label": "Other"}]
        before = queue.get(run["id"])
        with patch.object(queue, "_save", side_effect=AssertionError("stale consent must not write")):
            for action in ("retry", "reassign", "takeover", "complete"):
                request = {**args, "action": action}
                if action == "reassign":
                    request["agent"] = {"id": "codex"}
                with self.subTest(action=action, missing=True), self.assertRaisesRegex(ValueError, "^task_changed$"):
                    self.app.request("control", request)
                for expected in bad:
                    with self.subTest(action=action, expected=expected), self.assertRaisesRegex(ValueError, "^task_changed$"):
                        self.app.request("control", {**request, "expected_task": expected})
        self.assertEqual(queue.get(run["id"]), before)
        moved = self.app.request("control", {**args, "action": "reassign", "agent": {"id": "codex"},
                                             "expected_task": seen})
        self.assertEqual(moved["tasks"][0]["agent"], "codex")
        with self.assertRaisesRegex(ValueError, "^task_changed$"):
            self.app.request("control", {**args, "action": "retry", "expected_task": seen})

    def test_manual_submission_must_match_the_current_attempt(self):
        run = self.handoff()
        queue = self.app.schedulers[self.project]
        role = run["tasks"][0]
        seen = {k: role[k] for k in ("attempt", "status", "agent", "label")}
        args = {"run": run["id"], "task": role["id"]}
        scratch = queue._work.path(run["id"], role["id"], 1)
        with patch.object(queue._work, "materialize", return_value=scratch):
            manual = self.call("control", action="takeover", expected_task=seen, **args)["tasks"][0]
        current = {k: manual[k] for k in seen}
        self.assertEqual(current["status"], "manual")
        with patch.object(queue._work, "collect", return_value={"calc.py": "1" * 64}) as collect:
            with self.assertRaisesRegex(ValueError, "^task_changed$"):
                self.call("control", action="complete", expected_task=seen, **args)
            collect.assert_not_called()
            done = self.call("control", action="complete", expected_task=current, **args)
            self.assertEqual(done["tasks"][0]["status"], "done")
            collect.assert_called_once()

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

    def test_guarded_regular_team_keeps_route_until_explicit_reassignment(self):
        run = self.guarded_team()
        task = self.offline(run, "implementation")
        self.assertEqual((task["agent"], task["status"]), ("antigravity", "queued"))
        resumed = self.reopen()
        self.assertEqual(resumed["tasks"][0]["agent"], "antigravity")
        self.assertIsNone(resumed["tasks"][0].get("pid"))
        self.assertEqual(self.offline(run, "implementation")["status"], "failed")
        selected = self.call("control", run=run["id"], action="reassign", task="implementation",
                             agent={"id": "codex"})
        self.assertEqual(selected["tasks"][0]["agent"], "codex")
        saved = self.reopen()["tasks"][0]
        self.assertEqual((saved["agent"], saved["status"], saved["error"]), ("codex", "queued", None))

    def test_old_paused_automatic_handoff_switch_is_quarantined_until_explicit_choice(self):
        run = self.handoff()
        self.offline(run, "implementation")
        queue = self.app.schedulers[self.project]
        row = queue._load(run["id"])
        del row["_handoff"]
        original = {"calc.py": "5" * 64}
        row["tasks"][0]["_seed"] = original
        queue._assign(row["tasks"][0], row["_agents"], 1)
        row["_mode"] = "paused"
        queue._save(row)
        recovered = self.reopen()
        task = recovered["tasks"][0]
        self.assertEqual((task["agent"], task["status"], task["error"]),
                         ("gemini", "failed", "reassign_required"))
        self.assertNotIn("needs_assignment", task)
        self.assertEqual(task["attempts"][0]["agent"], "gemini")
        self.assertTrue(recovered["needs_history_review"])
        with self.assertRaisesRegex(ValueError, "^history_review$"):
            self.call("control", run=run["id"], action="resume")
        view = self.call("run_history_review", run=run["id"])
        granted = self.call("run_history_approve", run=run["id"], text=view["text"], proof=view["proof"])
        self.assertEqual(granted["status"], "paused")
        self.assertEqual(granted["tasks"][0]["error"], "reassign_required")
        resumed = self.call("control", run=run["id"], action="resume")
        self.assertEqual(resumed["tasks"][0]["status"], "failed")
        retried = self.call("control", run=run["id"], action="retry", task="implementation")
        self.assertEqual((retried["tasks"][0]["status"], retried["tasks"][0]["agent"]), ("queued", "gemini"))
        queued = self.app.schedulers[self.project]._load(run["id"])["tasks"][0]
        self.assertEqual(queued["_seed"], original)
        self.call("control", run=run["id"], action="reassign", task="implementation", agent={"id": "codex"})
        self.assertEqual(self.reopen()["tasks"][0]["agent"], "codex")

    def test_interrupted_automatic_switch_from_guarded_route_is_not_resumed(self):
        run = self.guarded_team()
        self.offline(run, "implementation")
        queue = self.app.schedulers[self.project]
        row = queue._load(run["id"])
        task = row["tasks"][0]
        queue._assign(task, row["_agents"], 1)
        foreign = {"calc.py": "6" * 64}
        task.update(status="running", attempt=2, error=None, _materialized=2, _seed=foreign,
                    workspace=str(queue._work.path(run["id"], task["id"], 2)))
        queue._save(row)
        recovered = self.reopen()
        self.assertEqual(recovered["status"], "paused")
        task = recovered["tasks"][0]
        self.assertEqual((task["agent"], task["status"], task["error"]),
                         ("antigravity", "failed", "reassign_required"))
        self.assertEqual([a["agent"] for a in task["attempts"]], ["antigravity", "codex"])
        self.assertEqual(self.reopen()["tasks"][0], task)
        queue = self.app.schedulers[self.project]
        private = queue._load(run["id"])["tasks"][0]
        self.assertEqual(private["_quarantined_artifacts"]["_seed"], foreign)
        self.assertNotIn("_seed", private)
        self.assertNotIn("_materialized", private)
        self.assertNotIn("_quarantined_artifacts", task)
        with patch.object(queue._work, "collect", side_effect=AssertionError("must not read old copy")):
            self.call("control", run=run["id"], action="retry", task="implementation")
            self.call("control", run=run["id"], action="reassign", task="implementation", agent={"id": "codex"})
            fresh = queue._work.path(run["id"], "implementation", 3)
            with patch.object(queue._work, "materialize", return_value=fresh) as staged:
                manual = self.call("control", run=run["id"], action="takeover", task="implementation")
                self.assertEqual(staged.call_args.args[2], {})
                self.assertEqual(manual["tasks"][0]["workspace"], str(fresh))

    def test_completed_legacy_backup_and_its_review_are_not_forwarded_to_the_original_author(self):
        run = self.handoff()
        self.offline(run, "implementation")
        queue = self.app.schedulers[self.project]
        row = queue._load(run["id"])
        author, tester, reviewer = row["tasks"]
        queue._assign(author, row["_agents"], 1)
        for task, attempt in [(author, 2), (tester, 1), (reviewer, 1)]:
            task.update(status="done", attempt=attempt, error=None, _materialized=attempt,
                        workspace=str(queue._work.path(run["id"], task["id"], attempt)))
            queue._archive(task)
        marker = "do not relay this backup"
        author.update(_changes={"calc.py": "1" * 64}, output=marker, files=["calc.py"])
        tester.update(_changes={"tests/test_calc.py": "2" * 64}, files=["tests/test_calc.py"])
        reviewer.update(output=marker, evidence=[{"kind": "result", "text": marker}])
        row["review"].update(verdict="changes_requested", reason=marker)
        queue._save(row)
        visible = self.reopen()
        self.assertEqual(visible["tasks"][0]["error"], "reassign_required")
        self.assertEqual(visible["review"]["verdict"], "pending")
        self.assertNotIn(marker, json.dumps(visible))
        queue = self.app.schedulers[self.project]
        record = queue._load(run["id"])
        self.assertEqual(record["_proposal"], tester["_changes"])
        self.assertEqual(record["tasks"][2]["_quarantined_artifacts"]["review"]["reason"], marker)
        with patch.object(queue._work, "collect", side_effect=AssertionError("do not reuse the backup")):
            self.call("control", run=run["id"], action="retry", task="implementation")
        record = queue._load(run["id"])
        self.assertNotIn(marker, instructions(record, record["tasks"][0]))
        self.assertNotIn("_seed", record["tasks"][0])

    def test_retrying_an_author_cannot_release_an_unconfirmed_reviewer(self):
        run = self.handoff()
        self.offline(run, "review")
        queue = self.app.schedulers[self.project]
        row = queue._load(run["id"])
        reviewer = row["tasks"][2]
        reviewer["attempts"][0]["label"] = "Unavailable historical account"
        queue._assign(reviewer, row["_agents"], 0)
        row["_mode"] = "paused"
        queue._save(row)
        visible = self.reopen()["tasks"][2]
        self.assertEqual(visible["error"], "reassign_required")
        self.assertTrue(visible["needs_assignment"])
        self.assertNotIn("_must_reassign", visible)
        retried = self.call("control", run=run["id"], action="retry", task="implementation")
        self.assertEqual(retried["tasks"][2]["status"], "failed")
        self.assertTrue(retried["tasks"][2]["needs_assignment"])
        with self.assertRaisesRegex(ValueError, "^reassign_required$"):
            self.call("control", run=run["id"], action="retry", task="review")
        # The user can explicitly confirm the already shown authorized environment.
        self.assertEqual(visible["agent"], "gemini")
        with self.assertRaisesRegex(ValueError, "^confirmation$"):
            self.call("control", run=run["id"], action="reassign", task="review",
                      agent={"id": "gemini"}, confirmed=False)
        self.assertTrue(self.call("runs")[0]["tasks"][2]["needs_assignment"])
        selected = self.call("control", run=run["id"], action="reassign", task="review", agent={"id": "gemini"})
        self.assertEqual((selected["tasks"][2]["agent"], selected["tasks"][2]["status"]), ("gemini", "queued"))
        self.assertNotIn("needs_assignment", selected["tasks"][2])
        persisted = self.reopen()["tasks"][2]
        self.assertEqual(persisted["agent"], "gemini")
        self.assertNotIn("needs_assignment", persisted)

    def test_an_ordinary_preexisting_failover_is_not_quarantined(self):
        run = self.call("start", goal="Update calc.py", agents=self.selected)
        self.offline(run, "implementation")
        task = self.reopen()["tasks"][0]
        self.assertEqual((task["agent"], task["status"]), ("codex", "queued"))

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
