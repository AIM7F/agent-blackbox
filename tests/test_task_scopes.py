"""Scope and evidence regression tests with synthetic attempts. No live CLI or subprocess."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from blackbox.jobs_plan import existing_tests, instructions, owns, plan, review_result, roles
from blackbox.scheduler import Scheduler
from blackbox.vault import Vault


class ScopePlanningTests(unittest.TestCase):
    def test_default_plan_preserves_team_and_handoff_contract(self):
        for handoff in (False, True):
            options = {"context": "Goal: follow the existing API", "handoff": handoff}
            original = plan("Add an option.", ["app.py"], **options)
            self.assertEqual(original, plan("Add an option.", ["app.py"], **options, scope="team"))
            self.assertNotIn("scope", original)
            tasks = roles(original)
            self.assertEqual([item["id"] for item in tasks], ["implementation", "tests", "review"])
            self.assertEqual(tasks[-1]["depends"], ["implementation", "tests"])

    def test_owners_dependencies_and_prompt_agree_for_restricted_scopes(self):
        for mode in ("tests", "implementation", "docs"):
            writer = "tests" if mode == "tests" else "implementation"
            run = {"goal": "Improve app.py. Test boundary cases."}
            run["plan"] = plan(run["goal"], ["app.py"], scope=mode)
            tasks = roles(run["plan"])
            self.assertEqual([item["id"] for item in tasks], [writer, "review"])
            self.assertEqual(tasks[0]["depends"], [])
            self.assertEqual(tasks[1]["depends"], [writer])
            self.assertEqual(run["plan"]["scope"], mode)
            self.assertTrue(run["plan"]["requirements"])
            for item in run["plan"]["requirements"]:
                self.assertEqual(item["owners"], [writer])
            prompt = instructions(run, tasks[0])
            self.assertNotIn("another worker run concurrently", prompt)
            self.assertIn("only writer", prompt)
            if mode != "tests":
                self.assertIn("existing tests", instructions(run, tasks[-1]))

    def test_docs_are_non_test_text_and_known_build_manifests_are_excluded(self):
        for path in ("README.MD", "guide.markdown", "docs/one.mdx", "notes.rst", "new.adoc", "faq.txt"):
            self.assertTrue(owns("implementation", path, scope="docs"), path)
            self.assertFalse(owns("tests", path, scope="docs"), path)
        for path in ("tests/readme.md", "specs/doc.txt", "a.md.exe", "app.py", "file.json", "doc",
                     "CMakeLists.txt", "config/requirements-dev.txt", "constraints.txt", "README"):
            self.assertFalse(owns("implementation", path, scope="docs"), path)

    def test_test_and_implementation_roles_are_exclusive(self):
        for path in ("tests/test_main.py", "testmath.py", "lib/util_test.py", "web/new.test.js",
                     "fixtures/sample.txt", "__tests__/api.js"):
            self.assertTrue(owns("tests", path, scope="tests"), path)
            self.assertFalse(owns("implementation", path, scope="implementation"), path)
        self.assertFalse(owns("tests", "app.py", scope="tests"))
        self.assertFalse(owns("implementation", "app.py", scope="tests"))
        self.assertFalse(owns("tests", "tests/test_main.py", scope="implementation"))
        self.assertTrue(owns("implementation", "app.py", scope="implementation"))
        self.assertTrue(owns("implementation", "testmath.py"))  # original team policy

    def test_no_suite_or_incomplete_suite_cannot_use_an_unrelated_success(self):
        proof = [{"kind": "test", "command": "python -B -m unittest discover -s tests -v", "exit_code": 0,
                  "output": "test_one (test_old.Case.test_one) ... ok\nRan 1 test in 0.010s\nOK\n"}]
        approval = json.dumps({"verdict": "approve", "reviewed_files": ["README.md"], "reason": "Fixture."})
        for files in ([], ["tests/test_missing.py"], ["tests/test_old.py", "tests/test_more.py"],
                      ["tests/test_old.py", "tests/unit.test.js"]):
            result = review_result(approval, proof, ["README.md"], workspace="/fixture",
                                   baseline_tests=existing_tests(files))
            self.assertEqual(result["verdict"], "unverified")
            self.assertEqual(result["tests"], "unverified")


class ScopeQueueTests(unittest.TestCase):
    CASE = b"import unittest\n\nclass Case(unittest.TestCase):\n    def test_one(self): self.assertTrue(True)\n"

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name)
        self.enterContext(patch.object(Path, "home", return_value=base))
        for name in ("subprocess.Popen", "blackbox.adapters.build_job", "blackbox.scheduler.execute",
                     "socket.create_connection", "socket.socket.connect"):
            guard = self.enterContext(patch(name, side_effect=AssertionError(name)))
            self.addCleanup(guard.assert_not_called)
        self.root, self.queue = base / "project", base / "queue"
        (self.root / "tests").mkdir(parents=True)
        (self.root / "tests/test_old.py").write_bytes(self.CASE)
        (self.root / "app.py").write_bytes(b"value = 1\n")
        self.vault = Vault(self.root, base / "history")
        self.agents = []
        for provider in ("gemini", "codex"):
            profile = base / provider
            profile.mkdir()
            self.agents.append({"id": provider, "label": provider.title(), "profile": str(profile)})
        self.open_queue()

    def open_queue(self):
        self.q = Scheduler(self.root, self.queue, self.vault)
        self.addCleanup(self.q.shutdown)
        self.submit = self.enterContext(patch.object(self.q._pool, "submit"))

    def start(self, scope, context="", *, single=False):
        self.scope = scope
        row = self.q.start("Update the project.", self.agents[:1] if single else self.agents,
                           scope=scope, context=context)
        self.run = row["id"]
        self.writer = "tests" if scope == "tests" else "implementation"
        self.assertEqual([t["id"] for t in row["tasks"]], [self.writer, "review"])
        self.assertEqual([t["agent"] for t in row["tasks"]], ["gemini", "gemini" if single else "codex"])
        self.assertEqual([t["status"] for t in row["tasks"]], ["running", "queued"])
        self.assertEqual(self.submit.call_count, 1)
        return row

    def finish(self, role, result):
        key = self.run, role
        with self.q._lock:
            self.q._finalize(key, self.q._active[key], result)

    def propose(self, path, data):
        value = self.q._work.store(data) if data is not None else None
        self.finish(self.writer, self.q._result(self.writer, {path: value}, scope=self.scope))

    def review(self, module, *, pretend_suite=None):
        run = self.q._load(self.run)
        paths = sorted(run["_proposal"])
        events = [{"kind": "test", "command": "python -B -m unittest discover -s tests -v", "exit_code": 0,
                   "output": f"test_one ({module}.Case.test_one) ... ok\nRan 1 test in 0.010s\nOK\n"}]
        text = json.dumps({"verdict": "approve", "reason": "Synthetic receipt.", "reviewed_files": paths})
        suite = None if self.scope == "tests" else existing_tests(self.vault.manifest(run["_snapshot"]))
        if pretend_suite is not None:
            suite = pretend_suite
        verdict = review_result(text, events, paths, workspace=run["tasks"][-1]["workspace"], baseline_tests=suite)
        fields = {"exit_code": 0, "evidence": self.q._evidence(events, run, {})}
        self.finish("review", self.q._completed_review(run, verdict, fields))
        return self.q.get(self.run)

    def merge(self):
        rows = self.q.preview(self.run)
        return self.q.integrate(self.run, [item["path"] for item in rows],
                                {r["path"]: r["before"] for r in rows},
                                proposed={r["path"]: r["after"] for r in rows})["run"]

    def test_invalid_scope_and_restricted_handoff_never_create_a_queue_or_launch(self):
        for invalid in (None, False, [], {}, "all", "DOCS", "tests "):
            with self.subTest(scope=invalid), self.assertRaisesRegex(ValueError, "^invalid_scope$"):
                self.q.start("Check scope.", self.agents, scope=invalid)
        with self.assertRaisesRegex(ValueError, "^invalid_scope$"):
            self.q._new_run("Continue.", self.agents, context="Selected text.", handoff=True, scope="docs")
        self.assertEqual(self.q.list_runs(), [])
        self.assertEqual(self.vault.history(), [])
        self.submit.assert_not_called()

    def test_docs_proposal_stays_in_copy_and_merges_after_existing_suite_and_restart(self):
        self.start("docs")
        self.propose("README.md", b"# Notes\n")
        self.assertFalse((self.root / "README.md").exists())
        row = self.review("test_old")
        self.assertEqual(row["status"], "ready")
        self.assertEqual(row["review"]["reviewed_files"], ["README.md"])
        self.assertEqual(row["review"]["test_receipt"]["matched_files"], ["tests/test_old.py"])
        self.assertEqual(self.submit.call_count, 2)
        self.q.shutdown()
        self.open_queue()
        self.assertEqual(self.merge()["status"], "integrated")
        self.assertEqual((self.root / "README.md").read_bytes(), b"# Notes\n")
        self.assertEqual((self.root / "tests/test_old.py").read_bytes(), self.CASE)
        self.submit.assert_not_called()

    def test_source_only_uses_existing_suite_and_cannot_create_tests(self):
        self.start("implementation")
        self.propose("app.py", b"value = 2\n")
        self.assertEqual(self.review("test_unrelated")["status"], "review")
        with self.assertRaises(ValueError):
            self.merge()
        self.q.control(self.run, "retry", "review")
        self.assertEqual(self.review("test_old")["status"], "ready")
        self.assertEqual(self.merge()["status"], "integrated")
        self.assertEqual((self.root / "app.py").read_bytes(), b"value = 2\n")
        self.assertEqual(list((self.root / "tests").iterdir()), [self.root / "tests/test_old.py"])

    def test_test_only_worker_needs_proof_of_the_new_tests(self):
        self.start("tests")
        self.propose("tests/test_new.py", self.CASE)
        self.assertEqual(self.review("test_old")["status"], "review")
        self.q.control(self.run, "retry", "review")
        self.assertEqual(self.review("test_new")["status"], "ready")
        self.assertEqual(self.merge()["status"], "integrated")
        self.assertEqual((self.root / "tests/test_new.py").read_bytes(), self.CASE)
        self.assertEqual((self.root / "app.py").read_bytes(), b"value = 1\n")

    def test_consistent_receipt_for_a_different_suite_cannot_replace_the_baseline(self):
        self.start("docs")
        self.propose("README.md", b"# Notes\n")
        row = self.review("test_other", pretend_suite=["tests/test_other.py"])
        self.assertEqual(row["status"], "review")
        self.assertEqual(row["review"]["verdict"], "unverified")
        with self.assertRaises(ValueError):
            self.merge()
        self.assertFalse((self.root / "README.md").exists())

    def test_deleting_a_test_in_source_only_work_is_blocked_before_review(self):
        self.start("implementation")
        self.propose("tests/test_old.py", None)
        row = self.q.get(self.run)
        self.assertEqual(row["status"], "blocked")
        self.assertEqual(row["conflicts"], ["tests/test_old.py"])
        self.assertEqual(self.submit.call_count, 1)
        with self.assertRaises(ValueError):
            self.merge()
        self.assertEqual((self.root / "tests/test_old.py").read_bytes(), self.CASE)

    def test_non_codex_team_still_requires_a_new_review_attempt(self):
        self.start("tests", single=True)
        self.propose("tests/test_more.py", self.CASE)
        tasks = self.q.get(self.run)["tasks"]
        self.assertNotEqual(tasks[0]["workspace"], tasks[1]["workspace"])
        self.assertEqual(tasks[1]["status"], "running")
        self.assertEqual(self.submit.call_count, 2)
        self.finish("review", {"status": "failed", "error": "access"})
        with self.assertRaises(ValueError):
            self.merge()

    def test_reassignment_retry_and_resume_keep_docs_only(self):
        self.start("docs")
        self.propose("app.py", b"value = 2\n")
        row = self.q.control(self.run, "reassign", self.writer, self.agents[1])
        self.assertEqual(row["tasks"][0]["agent"], "codex")
        self.assertEqual(row["plan"]["scope"], "docs")
        self.propose("tests/notes.md", b"not authorized\n")
        self.assertEqual(self.q.get(self.run)["status"], "blocked")
        self.q.control(self.run, "retry", self.writer)
        self.q.shutdown()
        self.open_queue()
        row = self.q.get(self.run)
        self.assertEqual(row["status"], "paused")
        self.assertEqual(row["plan"]["scope"], "docs")
        self.q.control(self.run, "resume")
        self.propose("app.py", None)
        self.assertEqual(self.q.get(self.run)["conflicts"], ["app.py"])
        self.assertEqual(self.submit.call_count, 1)

    def test_interrupted_seed_and_manual_takeover_cannot_expand_permissions(self):
        self.start("docs")
        self.propose("app.py", b"value = 2\n")
        row = self.q._load(self.run)
        task = row["tasks"][0]
        folder = Path(task["workspace"])
        folder.mkdir(parents=True)
        task["_materialized"] = task["attempt"]
        allowed = self.q._work.store(b"notes\n")
        proposed = {"README.md": allowed, "app.py": allowed, "removed.md": None}
        with patch.object(self.q._work, "collect", return_value=proposed):
            self.q._retain_partial(row, task)
            self.assertEqual(task["_seed"], {"README.md": allowed})
            self.q._save(row)
            self.q.control(self.run, "takeover", self.writer)
            manual = self.q.control(self.run, "complete", self.writer)
        self.assertEqual(manual["status"], "blocked")
        self.assertEqual(manual["conflicts"], ["app.py"])
        self.assertEqual(self.submit.call_count, 1)
        self.assertEqual((self.root / "app.py").read_bytes(), b"value = 1\n")

    def test_history_reapproval_does_not_restore_team_roles_or_launch_a_worker(self):
        self.start("tests", context="Selected engineering brief.")
        self.finish(self.writer, {"status": "failed", "error": "access"})
        row = self.q._load(self.run)
        row.pop("_history_approval")
        self.q._save(row)
        self.assertTrue(self.q.get(self.run)["needs_history_review"])
        with self.assertRaisesRegex(ValueError, "^history_review$"):
            self.q.control(self.run, "retry", self.writer)
        preview = self.q.review_history(self.run)
        renewed = self.q.review_history(self.run, approval=preview)
        self.assertEqual(renewed["plan"]["scope"], "tests")
        self.assertEqual([t["id"] for t in renewed["tasks"]], ["tests", "review"])
        self.assertEqual(self.submit.call_count, 1)
        self.q.control(self.run, "retry", self.writer)
        self.propose("app.py", b"value = 3\n")
        self.assertEqual(self.q.get(self.run)["status"], "blocked")

    def test_corrupt_scope_dependency_or_seed_is_never_dispatched(self):
        self.start("docs")
        original = self.q._load(self.run)
        for mutate in (
            lambda r: r["plan"].update(scope="implementation"),
            lambda r: r["plan"].pop("scope"),
            lambda r: r["tasks"][-1].update(depends=[]),
            lambda r: r["tasks"][0].update(scope="Edit anything."),
            lambda r: r["tasks"][0].update(_seed={"app.py": "0" * 64}),
            lambda r: r.update(_suite_digest="0" * 64),
            lambda r: r.update(_handoff=True),
        ):
            row = deepcopy(original)
            mutate(row)
            with self.assertRaises(ValueError):
                self.q._decode(self.run, json.dumps(row))
        self.assertEqual(self.submit.call_count, 1)

    def test_offline_reviewer_retries_only_as_the_existing_reviewer(self):
        self.start("implementation")
        self.propose("app.py", b"value = 2\n")
        self.finish("review", {"status": "failed", "error": "offline"})
        reviewer = self.q.get(self.run)["tasks"][-1]
        self.assertEqual((reviewer["agent"], reviewer["attempt"]), ("codex", 2))
        self.finish("review", {"status": "failed", "error": "offline"})
        self.assertEqual(self.q.get(self.run)["status"], "blocked")
        self.assertEqual(self.submit.call_count, 3)
