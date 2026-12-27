"""Deterministic contract tests using disposable subprocesses, never real-model acceptance."""
from __future__ import annotations

from contextlib import nullcontext
import errno
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from blackbox.jobs_activity import Activity, category
from blackbox.jobs_plan import instructions, owns, plan, review_result, roles, test_verdict as assess
from blackbox.jobs_process import Execution, execute
from blackbox.scheduler import Scheduler
from blackbox.vault import Vault


_FIXTURE = r'''
import json, os, pathlib, subprocess, sys, time
from pathlib import Path
role, mode, count, provider = sys.argv[1:]
sys.stdin.read()
conversation = "1c119b9d-49ce-48aa-9522-68ff521f0893"
if provider == "antigravity":
    print(json.dumps({"event":"init", "conversation_id":conversation,
                     "init":{"cwd":str(Path.cwd()),"tools":["run_command"],"permission_mode":"request-review",
                             "model":"gemini-fixture-3.1"}}))
if mode == "route" and provider == "antigravity":
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        assert os.environ[key] == "http://127.0.0.1:54321"
    assert os.environ["NO_PROXY"] == "localhost,127.0.0.1,::1"
if mode == "route":
    scratch = Path(os.environ["TEMP"])
    assert os.environ["TEMP"] == os.environ["TMP"] == os.environ["TMPDIR"]
    assert scratch.parent == Path.cwd().parent and scratch != Path.cwd()
    assert scratch.name.startswith(".tmp-" + Path.cwd().name + "-")
    (scratch / "cache").mkdir()
    (scratch / "cache/child-only.txt").write_text("temporary data")
def item(kind, **data):
    if provider == "antigravity":
        if kind == "agent_message":
            response = data["text"]
            if mode == "route":
                response += " http://127.0.0.1:54321 gemini-fixture-3.1"
            print(json.dumps({"event":"result", "result":{"conversation_id":conversation,
                              "status":"SUCCESS", "response":response, "num_turns":1}}))
        elif kind == "command_execution":
            print(json.dumps({"event":"step_update", "step_update":{"conversation_id":conversation,
                     "step_index":1, "step_type":"tool","state":"DONE", "tool_name":"run_command",
                     "tool_info":{"name":"run_command","parameters":{"CommandLine":data["command"]},
                                  "output":data["aggregated_output"]}}}))
        return
    print(json.dumps({"type":"item.completed", "item":{"type":kind, **data}}))
if provider != "antigravity":
    print(json.dumps({"type":"turn.started"}))
if mode == "descendants":
    child = subprocess.Popen([sys.executable, "-I", "-c", "import time; time.sleep(45)"])
    Path("child-id").write_text(str(child.pid))
    time.sleep(45)
if mode == "wait" or (mode == "wait-worker" and role == "implementation"):
    print(json.dumps({"type":"thread.started","thread_id":"6f62809d-f043-4f26-a283-7833fc9388c1"}))
    for lifecycle in ("item.started","item.completed"):
        print(json.dumps({"type":lifecycle,"item":{"type":"command_execution","id":"c1",
                    "command":"echo private-value","aggregated_output":"never-emit-live"}}), flush=True)
    Path("partial.py" if role=="implementation" else "test_partial.txt").write_text("SAVED = True\n")
    time.sleep(60)
if mode == "quota":
    print(json.dumps({"type":"turn.failed","error":{"message":"Provider quota exhausted"}}))
    sys.exit(1)
if mode == "interrupted" and role == "implementation" and count == "1":
    Path("partial.py").write_text("SAVED = True\n")
    sys.exit(137)
time.sleep(0.16)
if role == "implementation":
    if mode == "secret":
        Path(".env").write_text("TOKEN=never-save-this\n")
    if mode == "scope":
        Path("test_foreign.py").write_text("x = True\n")
    if mode == "link":
        Path("linked.py").hardlink_to(Path("app.py"))
    else:
        Path("app.py").write_text("def add(x, y):\n    return x + y\n")
    item("agent_message", text="I claim success. password=never-save-this")
elif role == "tests":
    Path("tests").mkdir(exist_ok=True)
    Path("tests/test_app.py").write_text(
        "import unittest\nfrom app import add\nclass TestAdd(unittest.TestCase):\n"
        "    def test_boundary(self):\n        self.assertEqual(add(-3, 4), 1)\n")
    if mode == "missing-module":
        Path("tests/test_app.py").write_text("import abx_fixture_module_that_does_not_exist\n")
    item("agent_message",text="Tests written")
else:
    if mode == "review-write":
        Path("unapproved.txt").write_text("unexpected")
    if mode != "claim-only":
        cmd = ["-B","-m","unittest","discover","-s","tests","-v"]
        result = subprocess.run([sys.executable,*cmd], text=True, capture_output=True)
        item("command_execution",command="python "+" ".join(cmd),
             exit_code=result.returncode,aggregated_output=result.stdout+result.stderr)
    files = ["app.py","tests/test_app.py"]
    if Path("partial.py").exists(): files.append("partial.py")
    if Path("test_partial.txt").exists(): files.append("test_partial.txt")
    item("agent_message",text=json.dumps({"verdict":"approve","reviewed_files":files,
         "reason":"Compared the actual rendered code and tests."}))
if provider != "antigravity":
    print(json.dumps({"type":"turn.completed"}))
'''


class FixtureAgent:
    """Emit CLI-shaped events for offline protocol tests; this is not a model."""
    def __init__(self):
        self.mode = "normal"
        self.calls = []
        self.models = []
        self.lock = threading.Lock()

    def job(self, agent, root, prompt, profile=None, *, read_only=False, model=None):
        role, attempt = root.name.split("-")
        with self.lock:
            self.calls.append((role, agent, read_only, prompt))
            self.models.append((role, agent, model))
        selector = {"codex": "CODEX_HOME", "gemini": "GEMINI_CLI_HOME"}.get(agent)
        selected = profile or (os.environ.get(selector) if selector else None)
        return {
            "argv": [sys.executable, "-I", "-c", _FIXTURE, role, self.mode, attempt, agent],
            "env": {selector: str(selected)} if selected else {}, "stdin": prompt,
        }


class SchedulerTests(unittest.TestCase):
    def setUp(self):
        self.sandbox = tempfile.TemporaryDirectory()
        self.addCleanup(self.sandbox.cleanup)
        self.base = Path(self.sandbox.name)
        self.root = self.base / "project"
        self.root.mkdir()
        (self.root / "app.py").write_text("def add(x, y):\n    return 0\n")
        (self.root / ".env").write_text("password=never-save-this")
        self.vault = Vault(self.root, self.base / "vault")
        self.profile = self.base / "account"
        self.profile.mkdir()
        self.agents = [{"id": "codex", "profile": str(self.profile), "label": "Local CLI"}]
        self.fixture = FixtureAgent()
        mocked = patch("blackbox.scheduler.adapters.build_job", side_effect=self.fixture.job)
        mocked.start()
        self.addCleanup(mocked.stop)
        self.service = Scheduler(self.root, self.base / "jobs", self.vault, timeout=10)
        self.addCleanup(lambda: self.service.shutdown())

    def start(self, mode="normal"):
        self.fixture.mode = mode
        run = self.service.start("Implement add(x, y) in app.py. Write tests.", self.agents,
                                 context="Shared task notes. password=never-save-this")
        self.run_id = run["id"]
        return run

    def wait_for(self, predicate, timeout=15):
        limit = time.monotonic() + timeout
        while time.monotonic() < limit:
            run = self.service.get(self.run_id)
            if predicate(run):
                return run
            time.sleep(0.06)
        self.fail(f"Timed out: {[(t['id'], t['status'],t['detail']) for t in run['tasks']]}")

    def wait_final(self):
        return self.wait_for(lambda r: r["status"] in ("ready", "blocked") or (
            r["status"] == "review" and r["tasks"][2]["status"] == "done"))

    def restart(self):
        self.service.shutdown()
        self.service = Scheduler(self.root, self.base / "jobs", self.vault, timeout=10)

    def merge(self):
        preview = self.service.preview(self.run_id)
        expected = {row["path"]: row["before"] for row in preview}
        proposed = {row["path"]: row["after"] for row in preview}
        return self.service.integrate(self.run_id, list(expected), expected, proposed=proposed)

    def test_parallel_ownership_review_and_atomic_backup(self):
        original = (self.root / "app.py").read_bytes()
        self.start()
        run = self.wait_final()
        self.assertEqual(run["status"], "ready", run)
        source, tests, reviewer = run["tasks"]
        self.assertNotEqual(source["workspace"], tests["workspace"])
        self.assertLess(max(source["launched_at"], tests["launched_at"]),
                        min(source["finished_at"], tests["finished_at"]))
        self.assertGreaterEqual(reviewer["started_at"], max(source["finished_at"], tests["finished_at"]))
        self.assertEqual(run["review"]["tests"], "passed")
        self.assertEqual((self.root / "app.py").read_bytes(), original)
        self.assertFalse((self.root / "tests").exists())
        self.assertTrue(all(not (Path(t["workspace"]) / ".env").exists() for t in run["tasks"]))
        self.assertTrue(all("never-save-this" not in prompt for _, _, _, prompt in self.fixture.calls))
        self.assertNotIn("never-save-this", json.dumps(run))
        self.assertNotIn(str(self.profile), repr(run))
        self.assertIn("return x + y", self.service.proposal_preview(self.run_id, "app.py")["after"])
        with self.assertRaises(ValueError):
            self.service.integrate(self.run_id, ["tests/test_app.py"], {"tests/test_app.py": None})
        self.service.preview(self.run_id)
        with self.assertRaises(ValueError):
            self.service.integrate(self.run_id, ["tests/test_app.py"], {"tests/test_app.py": None},
                                   proposed={"tests/test_app.py": "a" * 64})
        self.assertFalse((self.root / "tests").exists())
        receipt = self.merge()
        self.assertEqual(receipt["run"]["status"], "integrated")
        self.assertEqual(self.vault.content(self.vault.manifest(receipt["backup"]["id"])["app.py"]), original)
        self.assertTrue((self.root / "tests/test_app.py").is_file())
        self.restart()
        self.assertEqual(self.service.get(self.run_id)["status"], "integrated")
        for item in (self.base / "jobs").glob("queue.sqlite3*"):
            self.assertNotIn(b"never-save-this", item.read_bytes())

    def test_concurrent_user_edits_never_replaced(self):
        self.start()
        self.assertEqual(self.wait_final()["status"], "ready")
        before = self.service.preview(self.run_id)
        expected = {row["path"]: row["before"] for row in before}
        (self.root / "app.py").write_text("my own edit")
        with self.assertRaises(ValueError):
            self.service.integrate(self.run_id, list(expected), expected)
        self.assertEqual((self.root / "app.py").read_text(), "my own edit")
        conflict = next(x for x in self.service.preview(self.run_id) if x["path"] == "app.py")
        self.assertTrue(conflict["conflict"])
        with self.assertRaises(ValueError):
            self.merge()

    def test_interruption_retry_is_bounded_and_sibling_work_survives(self):
        self.start("interrupted")
        run = self.wait_final()
        self.assertEqual(run["status"], "ready", run)
        self.assertEqual([t["attempt"] for t in run["tasks"]], [2, 1, 1])
        self.assertIn("partial.py", run["tasks"][0]["files"])
        self.assertEqual(run["tasks"][0]["attempts"][0]["exit_code"], 137)

    def test_manual_takeover_of_scope_conflict(self):
        self.start("scope")
        run = self.wait_final()
        self.assertEqual(run["status"], "blocked")
        self.assertIn("test_foreign.py", run["conflicts"])
        self.assertNotIn("review", [r for r, *_ in self.fixture.calls])
        updated = self.service.control(self.run_id, "takeover", "implementation")
        manual = updated["tasks"][0]
        self.assertEqual(manual["status"], "manual")
        (Path(manual["workspace"]) / "test_foreign.py").unlink()
        self.service.control(self.run_id, "complete", "implementation")
        self.assertEqual(self.wait_final()["status"], "ready")

    def test_claim_only_reviewer_cannot_merge(self):
        self.start("claim-only")
        run = self.wait_final()
        self.assertEqual(run["status"], "review")
        self.assertEqual(run["review"]["verdict"], "unverified")
        with self.assertRaises(ValueError):
            self.merge()
        self.fixture.mode = "normal"
        self.restart()
        self.service.control(self.run_id, "retry", "review")
        ready = self.wait_final()
        self.assertEqual(ready["status"], "ready")
        self.assertEqual([task["attempt"] for task in ready["tasks"]], [1, 1, 2])
        prompt = self.fixture.calls[-1][3]
        self.assertIn("Previous review feedback", prompt)
        self.assertIn("no python -c", prompt)
        self.assertIn("python -B -m unittest discover -s tests -v", prompt)

    def test_no_account_rotation_on_provider_limits(self):
        other = self.base / "second"
        other.mkdir()
        self.agents.append({"id": "codex", "profile": str(other), "label": "Other"})
        self.start("quota")
        run = self.wait_final()
        self.assertEqual(run["status"], "blocked")
        self.assertEqual(len(self.fixture.calls), 2)
        self.assertEqual(run["tasks"][0]["error"], "quota")
        with self.assertRaises(ValueError):
            self.service.control(self.run_id, "reassign", "implementation", self.agents[1])
        with self.assertRaises(ValueError):
            self.service.control(self.run_id, "reassign", "implementation", {"id":"unsupported"})

    def test_pause_resume_and_recover_interrupted_draining(self):
        self.start("wait-worker")
        self.wait_for(lambda r: r["tasks"][1]["status"] == "done")
        paused = self.service.control(self.run_id, "pause")
        self.assertEqual(paused["status"], "paused")
        self.assertIsNone(paused["tasks"][0]["pid"])
        self.service.shutdown()
        # Simulate process death between saving the user's stop intent and child cleanup.
        db = sqlite3.connect(self.base / "jobs/queue.sqlite3")
        with db:
            state = json.loads(db.execute("SELECT payload FROM runs").fetchone()[0])
            state["tasks"][0].update(status="running", pid=12345)
            db.execute("UPDATE runs SET payload=?", (json.dumps(state),))
        db.close()
        self.restart()
        self.assertEqual(self.service.get(self.run_id)["tasks"][0]["status"], "paused")
        self.fixture.mode = "normal"
        self.service.control(self.run_id, "resume")
        run = self.wait_final()
        self.assertEqual(run["status"], "ready", run)
        self.assertEqual(run["tasks"][1]["attempt"], 1)

    def test_reviewer_cannot_mutate_proposal(self):
        self.start("review-write")
        run = self.wait_final()
        self.assertEqual(run["status"], "blocked")
        self.assertEqual(run["tasks"][2]["error"], "review_write")
        with self.assertRaises(ValueError):
            self.merge()

    def test_partial_merge_then_restart_honors_remaining_scope(self):
        self.start()
        self.assertEqual(self.wait_final()["status"], "ready")
        entries = self.service.preview(self.run_id)
        first = next(row for row in entries if row["path"] == "app.py")
        receipt = self.service.integrate(self.run_id, ["app.py"], {"app.py": first["before"]})
        self.assertEqual(receipt["run"]["status"], "ready")
        self.assertFalse((self.root / "tests").exists())
        self.restart()
        self.assertEqual([item["path"] for item in self.service.preview(self.run_id)], ["tests/test_app.py"])
        self.assertEqual(self.merge()["run"]["status"], "integrated")

    def test_interrupted_commit_is_reconciled_without_replaying_file_writes(self):
        self.start()
        self.assertEqual(self.wait_final()["status"], "ready")
        original = self.service._save

        def power_loss(run):
            if run["_mode"] == "integrated":
                raise OSError("simulated crash after vault transaction")
            return original(run)

        with patch.object(self.service, "_save", power_loss):
            with self.assertRaises(OSError):
                self.merge()
        count = self.vault.status()["snapshots"]
        self.restart()
        self.assertEqual(self.service.get(self.run_id)["status"], "integrated")
        self.assertEqual(self.vault.status()["snapshots"], count)
        self.assertIn("return x + y", (self.root / "app.py").read_text())

    def test_recover_before_write_does_not_trust_a_mutated_review_folder(self):
        self.start()
        run = self.wait_final()
        self.assertEqual(run["status"], "ready")
        original = self.service._save

        def stop_after_approval(value):
            original(value)
            if value["_mode"] == "committing":
                raise OSError("interrupted before vault writes")

        entries = self.service.preview(self.run_id)
        expected = {item["path"]: item["before"] for item in entries}
        with patch.object(self.service, "_save", stop_after_approval), self.assertRaises(OSError):
            self.service.integrate(self.run_id, list(expected), expected)
        for task in run["tasks"]:
            (Path(task["workspace"]) / "app.py").write_text("# changed after approval")
        self.restart()
        recovered = self.service.get(self.run_id)
        self.assertEqual(recovered["recovery"], "recheck")
        self.assertEqual(recovered["status"], "ready")
        self.assertIn("return 0", (self.root / "app.py").read_text())
        self.assertFalse((self.root / "tests").exists())
        with self.assertRaises(ValueError):
            self.service.integrate(self.run_id, list(expected), expected)
        self.assertEqual(self.merge()["run"]["status"], "integrated")
        self.assertIn("return x + y", (self.root / "app.py").read_text())

    def test_partial_merge_blocks_later_integration_if_prerequisite_changed(self):
        self.start()
        self.assertEqual(self.wait_final()["status"], "ready")
        row = next(entry for entry in self.service.preview(self.run_id) if entry["path"] == "app.py")
        self.service.integrate(self.run_id, ["app.py"], {"app.py": row["before"]})
        (self.root / "app.py").write_text("# newer edit")
        self.restart()
        self.assertTrue(self.service.preview(self.run_id)[0]["conflict"])
        with self.assertRaises(ValueError):
            self.merge()
        self.assertFalse((self.root / "tests").exists())
        self.assertEqual((self.root / "app.py").read_text(), "# newer edit")

    def test_missing_manifest_entry_is_not_confirmation_of_deletion(self):
        work = self.service._work
        pending = {"gone.py": None}
        self.assertTrue(work.matches({}, list(pending), pending))
        (self.root / "gone.py").write_text("password=never-save-this")
        self.assertFalse(work.matches(work.current(), list(pending), pending))

    def test_corrupted_dependencies_are_quarantined_without_harming_other_runs(self):
        self.start("wait")
        self.wait_for(lambda r: all(t["pid"] for t in r["tasks"][:2]))
        self.service.control(self.run_id, "stop")
        self.service.shutdown()
        db = sqlite3.connect(self.base / "jobs/queue.sqlite3")
        with db:
            state = json.loads(db.execute("SELECT payload FROM runs").fetchone()[0])
            state["tasks"][-1].update(status="queued", depends=["missing-task"])
            state.update(status="queued", _mode="active")
            db.execute("UPDATE runs SET status='queued', payload=?", (json.dumps(state),))
        db.close()
        self.restart()
        self.assertEqual(self.service.list_runs()[0]["error"], "queue_corrupt")
        with self.assertRaisesRegex(ValueError, "incomplete"):
            self.service.control(self.run_id, "resume")
        self.assertEqual(len(self.fixture.calls), 2)
        self.start()
        self.assertEqual(self.wait_final()["status"], "ready")
        self.assertEqual(len(self.fixture.calls), 5)

    def test_missing_project_dependency_leaves_evidence_without_automatic_retries(self):
        self.start("missing-module")
        run = self.wait_final()
        self.assertEqual(run["review"]["tests"], "failed")
        self.assertEqual(run["review"]["verdict"], "changes_requested")
        self.assertIn("ModuleNotFoundError", str(run["tasks"][-1]["evidence"]))
        self.assertEqual(len(self.fixture.calls), 3)
        with self.assertRaises(ValueError):
            self.merge()

    def test_missing_cli_can_be_taken_over_without_provider_process(self):
        with patch("blackbox.scheduler.adapters.build_job", side_effect=ValueError("agent_unavailable")):
            self.start()
            run = self.wait_final()
        self.assertTrue(all(t["error"] == "configuration" for t in run["tasks"][:2]))
        self.assertFalse(self.fixture.calls)
        manual = self.service.control(self.run_id, "takeover", "implementation")
        self.assertEqual(manual["tasks"][0]["status"], "manual")
        self.assertTrue(Path(manual["tasks"][0]["workspace"]).is_dir())

    def test_account_selector_changed_while_paused_across_restart(self):
        self.agents[0]["profile"] = None
        alternate = self.base / "alternate"
        alternate.mkdir()
        with patch.dict(os.environ, CODEX_HOME=str(self.profile)):
            self.start("wait-worker")
            self.wait_for(lambda r: r["tasks"][1]["status"] == "done")
            self.service.control(self.run_id, "pause")
        with patch.dict(os.environ, CODEX_HOME=str(alternate)):
            self.restart()
            self.service.control(self.run_id, "resume")
            run = self.wait_final()
        self.assertEqual(run["tasks"][0]["error"], "configuration")
        self.assertIn("environment changed", run["tasks"][0]["detail"])
        self.assertEqual(len(self.fixture.calls), 2)

    def test_cli_selector_changed_between_staging_and_launch_is_refused(self):
        alternate = self.base / "alternate"
        alternate.mkdir()

        def swapped(*args, **kwargs):
            spec = self.fixture.job(*args, **kwargs)
            spec["env"]["CODEX_HOME"] = str(alternate)
            return spec

        with patch("blackbox.scheduler.adapters.build_job", side_effect=swapped), patch("blackbox.scheduler.execute") as launch:
            self.start()
            run = self.wait_final()
            launch.assert_not_called()
        self.assertTrue(all(t["error"] == "configuration" for t in run["tasks"][:2]))
        self.assertFalse(any(t.get("launched_at") for t in run["tasks"]))

    def test_changed_profile_identity_requires_new_authorization(self):
        self.start("wait-worker")
        self.wait_for(lambda r: r["tasks"][1]["status"] == "done")
        self.service.control(self.run_id, "pause")
        self.profile.rename(self.base / "old-account")
        self.profile.mkdir()
        self.fixture.mode = "normal"
        self.service.control(self.run_id, "resume")
        run = self.wait_final()
        self.assertEqual(run["tasks"][0]["error"], "configuration")
        self.assertEqual(len(self.fixture.calls), 2)

    def test_route_policy_failure_blocks_launch_without_retry(self):
        self.service.shutdown()
        def unavailable(_provider, _label):
            raise OSError("do not persist the private routing diagnostic")

        self.service = Scheduler(self.root, self.base / "jobs", self.vault, launch_config=unavailable)
        with patch("blackbox.scheduler.execute") as launched:
            self.start()
            run = self.wait_final()
            launched.assert_not_called()
        self.assertEqual(run["status"], "blocked")
        self.assertTrue(all(t["error"] == "route_unavailable" and t["attempt"] == 1 for t in run["tasks"][:2]))
        self.assertFalse(self.fixture.calls)
        self.assertNotIn("private routing diagnostic", json.dumps(run))

    def test_low_space_refuses_new_worker_or_proposal_without_spawning(self):
        with patch("blackbox.jobs_workspace.available_space", side_effect=OSError(errno.ENOSPC, "storage_full")):
            self.start()
            run = self.wait_final()
            with self.assertRaises(OSError):
                self.service._work.store(b"candidate")
        self.assertEqual(run["status"], "blocked")
        self.assertTrue(all(t["error"] == "storage_full" for t in run["tasks"][:2]))
        self.assertFalse(self.fixture.calls)
        self.assertFalse(list((self.base / "jobs/objects").iterdir()))
        self.assertFalse(list((self.base / "jobs/work").iterdir()))
        self.assertIn("return 0", (self.root / "app.py").read_text())

    def test_changed_ignore_policy_or_inconsistent_review_revokes_preview(self):
        with patch.object(self.service, "_drive"):
            self.start()
        state = self.service._load(self.run_id)
        (self.root / ".blackboxignore").write_text("unrelated-folder/*\n")
        with self.assertRaisesRegex(ValueError, "exclusion policy changed"):
            self.service.preview(self.run_id)
        for task in state["tasks"]:
            task["status"] = "done"
        state.update(status="ready", review={"verdict":"approve", "tests":"passed",
                                             "reviewed_files":["not-the-approved-proposal.py"]})
        with self.assertRaisesRegex(ValueError, "incomplete"):
            self.service._decode(self.run_id, json.dumps(state))
        self.assertFalse(self.fixture.calls)

    def test_route_settings_are_loopback_and_provider_scoped(self):
        misleading_authority = "127.0.0.1:4545" + "@invalid"
        for value in (None, {"unexpected": "key"}, {"proxy": None}, {"proxy": "https://localhost:8080"},
                      {"proxy": "http://127.0.0.1:65536"}, {"proxy": "http://127.0.0.1:2000/extra"},
                      {"proxy": "http://" + misleading_authority}, {"proxy": "http://example.invalid:80"},
                      {"model": "--other-model"}, {"model": "gemini-fixture-3.1"}):
            with self.subTest(value=value):
                self.service._launch_config = lambda *_: value
                self.assertIsNone(self.service._settings(self.agents[0]))
        for address in ("http://localhost:80", "http://[::1]:3210/", "http://127.0.0.1:4000"):
            self.service._launch_config = lambda *_: {"proxy": address}
            self.assertEqual(self.service._settings(self.agents[0]), {"proxy": address})
        original = {"http_proxy": "old", "HTTP_PROXY": "old", "HTTPS_Proxy": "old",
                    "All_PrOxY": "old", "no_proxy": "*", "HOME": "fixture"}
        updated = self.service._routed(original, address)
        self.assertEqual(updated, {"HTTP_PROXY": address, "HTTPS_PROXY": address, "ALL_PROXY": address,
                                   "NO_PROXY": "localhost,127.0.0.1,::1", "HOME": "fixture"})
        self.assertEqual(original["http_proxy"], "old")

    def test_route_requirement_survives_restart_without_its_settings(self):
        with patch.object(self.service, "_drive"):
            self.start()
        key = (self.run_id, "implementation")
        active = SimpleNamespace(cancel=threading.Event())
        settings = {"proxy": "http://127.0.0.1:43210"}
        with patch.dict(self.service._active, {key: active}):
            self.assertTrue(self.service._require_settings(key, settings))
        self.restart()
        with patch.dict(self.service._active, {key: active}):
            self.assertFalse(self.service._require_settings(key, {}))
            self.assertFalse(self.service._require_settings(key, None))
            self.assertTrue(self.service._require_settings(key, settings))
        for item in (self.base / "jobs").glob("queue.sqlite3*"):
            self.assertNotIn(settings["proxy"].encode(), item.read_bytes())
        self.assertFalse(self.fixture.calls)

    def test_private_temporary_folders_are_unique_and_exclude_the_workspaces(self):
        run = {"id": "2" * 32}
        first, second = ({"id": role, "attempt": 1} for role in ("implementation", "tests"))
        work = self.service._work
        copies = [work.path(run["id"], task["id"], 1) for task in (first, second)]
        for copy in copies:
            copy.mkdir(parents=True)
            (copy / "preserve.txt").write_text("not scratch")
        retained = copies[0].parent / ".tmp-implementation-1-unowned"
        retained.mkdir()
        with work.scratch(run, first) as one, work.scratch(run, second) as two:
            self.assertNotEqual(one, two)
            for folder in (one, two):
                self.assertEqual(folder.parent, copies[0].parent)
                self.assertNotIn(folder, copies)
                (folder / "cache").mkdir()
                (folder / "cache/transient.txt").write_text("temporary")
        self.assertFalse(one.exists())
        self.assertFalse(two.exists())
        self.assertTrue(retained.is_dir())
        self.assertTrue(all((copy / "preserve.txt").read_text() == "not scratch" for copy in copies))

    def test_temporary_cleanup_preserves_untrusted_link_or_replaced_root(self):
        run, task = {"id": "3" * 32}, {"id": "tests", "attempt": 1}
        work = self.service._work
        workspace = work.path(run["id"], "tests", 1)
        workspace.mkdir(parents=True)
        original = self.root / "app.py"
        first = work.scratch(run, task)
        with first as private:
            (private / "hardlink.py").hardlink_to(original)
            (private / "ordinary.txt").write_text("retain if unsafe")
        self.assertTrue(first.retained)
        self.assertTrue((private / "ordinary.txt").exists())
        self.assertIn("return 0", original.read_text())
        second = work.scratch(run, task)
        with second as swapped:
            swapped.rename(swapped.with_name("moved-fixture"))
            swapped.mkdir()
            (swapped / "different-owner.txt").write_text("preserve")
        self.assertTrue(second.retained)
        self.assertEqual((swapped / "different-owner.txt").read_text(), "preserve")

    def test_mixed_antigravity_route_is_child_only_and_settings_are_not_recorded(self):
        self.service.shutdown()
        home = self.base / "isolated-antigravity-home"
        home.mkdir()
        agent = {"id": "antigravity", "profile": None, "label": "Default local CLI"}
        self.agents.insert(0, agent)
        route = {"proxy": "http://127.0.0.1:54321", "model": "gemini-fixture-3.1"}
        transitions = []
        self.service = Scheduler(self.root, self.base / "jobs", self.vault, on_event=transitions.append,
                                 launch_config=lambda provider, _: route if provider == "antigravity" else {})
        with self.assertRaises(ValueError):
            self.service.start("Rejected custom environment", [{**agent, "profile": str(home)}])
        current = dict(os.environ)
        def profile(provider, selected):
            return home if provider == "antigravity" else selected

        with patch("blackbox.scheduler.adapters.profile_home", side_effect=profile):
            self.start("route")
            run = self.wait_final()
        self.assertEqual(run["status"], "ready", [t["detail"] for t in run["tasks"]])
        self.assertEqual([t["agent"] for t in run["tasks"]], ["antigravity", "codex", "codex"])
        self.assertFalse(any(t["temp_retained"] for t in run["tasks"]))
        self.assertFalse(list(Path(run["tasks"][0]["workspace"]).parent.glob(".tmp-*")))
        self.assertEqual(run["review"]["tests"], "passed")
        self.assertEqual(sorted(self.fixture.models), [
            ("implementation", "antigravity", route["model"]), ("review", "codex", None), ("tests", "codex", None)
        ])
        self.assertIn("[launch setting]", run["tasks"][0]["output"])
        self.assertEqual(dict(os.environ), current)
        for sensitive in route.values():
            self.assertNotIn(sensitive, json.dumps((run, transitions)))
            for item in (self.base / "jobs").glob("queue.sqlite3*"):
                self.assertNotIn(sensitive.encode(), item.read_bytes())

    def test_antigravity_review_missing_exit_status_cannot_approve(self):
        self.agents = [{"id": "antigravity", "profile": None, "label": "Default local CLI"}]
        with patch("blackbox.scheduler.adapters.profile_home", return_value=self.profile):
            self.start()
            run = self.wait_final()
        self.assertEqual(run["status"], "review")
        self.assertEqual(run["review"]["verdict"], "unverified")
        self.assertEqual(run["review"]["tests"], "unverified")
        self.assertIsNone(run["tasks"][2]["evidence"][-1]["exit_code"])
        self.assertEqual(run["tasks"][2]["activity"]["commands"], 1)
        self.assertNotIn("1c119b9d-49ce", json.dumps(run))
        with self.assertRaises(ValueError):
            self.merge()

    def test_lost_staging_integrity_refused_before_merge(self):
        self.start()
        self.assertEqual(self.wait_final()["status"], "ready")
        entries = self.service.preview(self.run_id)
        (self.base / "jobs/objects" / entries[0]["after"]).write_bytes(b"out-of-band change")
        with self.assertRaises(ValueError):
            self.merge()
        self.assertIn("return 0", (self.root / "app.py").read_text())
        self.assertFalse((self.root / "tests").exists())

    @staticmethod
    def _windows_process_observer():
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
        kernel.WaitForSingleObject.restype = wintypes.DWORD
        kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
        kernel.CloseHandle.restype = wintypes.BOOL
        return kernel

    @unittest.skipUnless(os.name == "nt", "Windows kernel job containment")
    def test_takeover_ends_only_its_disposable_worker_and_grandchild(self):
        self.start("descendants")

        def children_ready(run):
            return all(task["pid"] and (Path(task["workspace"]) / "child-id").is_file()
                       and (Path(task["workspace"]) / "child-id").read_text().isdigit()
                       for task in run["tasks"][:2])

        run = self.wait_for(children_ready)
        kernel = self._windows_process_observer()
        handles = []
        for task in run["tasks"][:2]:
            for pid in (task["pid"], int((Path(task["workspace"]) / "child-id").read_text())):
                handle = kernel.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE only
                self.assertTrue(handle)
                self.addCleanup(kernel.CloseHandle, handle)
                handles.append(handle)
                self.assertEqual(kernel.WaitForSingleObject(handle, 0), 258)
        state = self.service.control(self.run_id, "takeover", "implementation")
        self.assertEqual(state["tasks"][0]["status"], "manual")
        self.assertEqual(state["tasks"][1]["status"], "running")
        for owned in handles[:2]:
            self.assertEqual(kernel.WaitForSingleObject(owned, 4000), 0)
        for sibling in handles[2:]:
            self.assertEqual(kernel.WaitForSingleObject(sibling, 0), 258)
        self.service.control(self.run_id, "stop")
        for sibling in handles[2:]:
            self.assertEqual(kernel.WaitForSingleObject(sibling, 4000), 0)

    @unittest.skipUnless(os.name == "nt", "Windows kernel job containment")
    def test_force_kill_disposable_controller_ends_only_its_workers_and_preserves_queue(self):
        """Actual controller termination; process fixtures only, no authenticated CLI activity."""
        kernel = self._windows_process_observer()
        self.service.shutdown()
        helper = """
import json, sys, time
from pathlib import Path
from unittest.mock import patch
from tests.test_scheduler import FixtureAgent
from blackbox.scheduler import Scheduler
from blackbox.vault import Vault
base = Path(sys.argv[1])
fixture = FixtureAgent()
fixture.mode = 'wait'
with patch('blackbox.scheduler.adapters.build_job', side_effect=fixture.job):
    root = base / 'project'
    service = Scheduler(root, base / 'jobs', Vault(root, base / 'vault'))
    run = service.start('Implement add(x,y) in app.py', [{'id':'codex','profile':str(base/'account')}])
    for _ in range(300):
        state = service.get(run['id'])
        ids = [t['pid'] for t in state['tasks'] if t['pid']]
        if len(ids) == 2:
            (base / 'running.json').write_text(json.dumps([run['id'],ids]))
            break
        time.sleep(.03)
    time.sleep(45)
"""
        handles = []
        with subprocess.Popen(
            [sys.executable, "-c", helper, str(self.base)], cwd=Path(__file__).resolve().parents[1],
            creationflags=subprocess.CREATE_NO_WINDOW, stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        ) as controller:
            try:
                marker = self.base / "running.json"
                deadline = time.monotonic() + 15
                while not marker.is_file() and time.monotonic() < deadline and controller.poll() is None:
                    time.sleep(.04)
                self.assertTrue(marker.exists(), "Both disposable workers must be started first.")
                self.run_id, children = json.loads(marker.read_text())
                for pid in children:
                    handle = kernel.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE only
                    self.assertTrue(handle)
                    handles.append(handle)
                    self.assertEqual(kernel.WaitForSingleObject(handle, 0), 258)
                controller.kill()
                controller.wait(timeout=5)
                for handle in handles:
                    self.assertEqual(kernel.WaitForSingleObject(handle, 5000), 0)
            finally:
                if controller.poll() is None:
                    controller.kill()
                for handle in handles:
                    kernel.CloseHandle(handle)
        self.restart()
        self.assertEqual(self.service.get(self.run_id)["status"], "paused")
        self.assertFalse(self.fixture.calls)
        self.service.control(self.run_id, "resume")
        self.assertEqual(self.wait_final()["status"], "ready")

    def test_sensitive_workspace_output_rejected(self):
        self.start("secret")
        run = self.wait_final()
        self.assertEqual(run["tasks"][0]["error"], "excluded")
        self.assertEqual(run["status"], "blocked")
        self.assertNotIn("never-save-this", json.dumps(run))

    def test_hardlink_refused(self):
        self.start("link")
        run = self.wait_final()
        self.assertEqual(run["status"], "blocked")

    def test_queue_owner_and_profile_scope(self):
        with self.assertRaises(RuntimeError):
            Scheduler(self.root, self.base / "jobs", self.vault)
        with self.assertRaises(ValueError):
            self.service.start("Scope", [{"id": "codex", "profile": str(self.root)}])
        self.service.shutdown()
        second = self.base / "second"
        second.mkdir()
        with self.assertRaises(ValueError):
            Scheduler(second, self.base / "jobs", Vault(second, self.base / "second-vault"))

    def test_revocation_before_review_and_after_restart(self):
        self.service.shutdown()
        granted = threading.Event()
        self.service = Scheduler(self.root, self.base / "jobs", self.vault,
                                 authorize=lambda provider, label: granted.is_set())
        with self.assertRaisesRegex(ValueError, "agent_disabled"):
            self.start()
        self.assertFalse(self.fixture.calls)
        granted.set()
        self.start("wait-worker")
        self.wait_for(lambda r: r["tasks"][0]["pid"] is not None and r["tasks"][1]["status"] == "done")
        self.service.control(self.run_id, "pause")
        granted.clear()
        self.fixture.mode = "normal"
        self.service.control(self.run_id, "resume")
        self.assertEqual(self.wait_final()["tasks"][0]["error"], "agent_disabled")
        self.assertEqual(len(self.fixture.calls), 2)

    def test_live_activity_is_redacted_before_worker_exit(self):
        self.service.shutdown()
        transitions = []
        self.service = Scheduler(self.root, self.base / "jobs", self.vault, on_event=transitions.append)
        self.start("wait")
        state = self.wait_for(lambda r: all(
            (item["activity"] or {}).get("commands") == 1 for item in r["tasks"][:2]
        ))
        activity = state["tasks"][0]["activity"]
        self.assertEqual(activity["kind"], "command")
        self.assertRegex(activity["session"], r"^[0-9a-f]{12}$")
        self.assertEqual(state["tasks"][0]["status"], "running")
        stopped = self.service.control(self.run_id, "stop")
        self.assertEqual(stopped["status"], "stopped")
        self.assertTrue(any(entry["status"] == "stopped" for entry in transitions))
        for private in ("private-value", "never-emit-live", "6f62809d-f043"):
            self.assertNotIn(private, json.dumps((state, stopped, transitions)))


class AntigravityWorkerTests(unittest.TestCase):
    """In-memory CLI receipts only. Never create an ACL, workspace or live subprocess."""

    model = "gemini-fixture-3.1"
    warning = ("Warning: One or more tool calls required permission in print mode "
               "and were automatically denied because interactive approval was unavailable.")

    def test_editor_only_prompt_is_scoped_to_antigravity_producers(self):
        goal = "Add format_duration() and tests. Run local commands to verify."
        run = {"goal": goal, "plan": plan(goal, ["duration_tool.py"])}
        implementation, testing, review = roles(run["plan"])
        for role in (implementation, testing):
            prompt = instructions(run, {**role, "agent": "antigravity"})
            self.assertTrue(prompt.startswith("Use only the built-in file reader and editor"))
            self.assertIn("view_file", prompt)
            self.assertIn("write_file", prompt)
            self.assertIn("Never use run_command", prompt)
            self.assertIn("If your file tools are unavailable", prompt)
            self.assertLess(prompt.index("Never use run_command"), prompt.index(goal))
            self.assertIn("independent reviewer", prompt)
            self.assertNotIn("Never use run_command", instructions(run, {**role, "agent": "codex"}))
        reviewer = instructions(run, {**review, "agent": "codex"})
        self.assertNotIn("Never use run_command", reviewer)
        self.assertIn("SEPARATE DIRECT TOOL INVOCATION", reviewer)

    def _attempt(self, *, overrides=None, warning="", mismatched_session=False):
        service = Scheduler.__new__(Scheduler)
        synthetic = Path(__file__).absolute().parent / "isolated-worker-fixture"
        service.root, service.data = synthetic / "project", synthetic / "state"
        workspace = service.data / "work" / "implementation-1"
        scratch = nullcontext(service.data / "private-temp")
        scratch.retained = False
        service._work = Mock()
        service._work.materialize.return_value = workspace
        service._work.scratch.return_value = scratch
        service._work.collect.return_value = {"duration_tool.py": "a" * 64}
        service._authorize = None
        service._profile_resolver = None
        service._timeout = 1
        service._agent = lambda a: a
        service._launch_config = lambda *_: {"model": self.model}
        service._checked_environment = lambda *_: {}
        service._require_settings = lambda *_: True
        service._update_live = Mock()
        agent = {"id": "antigravity", "label": "Synthetic CLI", "identity": "fixture", "profile": None}
        goal = "Add format_duration() in duration_tool.py"
        run = {"id": "b" * 32, "_agents": [agent], "_ignore": "fixture", "goal": goal,
               "plan": plan(goal, ["duration_tool.py"])}
        task = {**roles(run["plan"])[0], "agent": agent["id"], "_choice": 0, "attempt": 1}
        session = "1c119b9d-49ce-48aa-9522-68ff521f0893"
        init = {"cwd": str(workspace), "model": self.model, "permission_mode": "request-review"}
        for key, value in (overrides or {}).items():
            if value is None:
                init.pop(key)
            else:
                init[key] = value
        last_session = "a" + session[1:] if mismatched_session else session
        wire = "\n".join(json.dumps(event) for event in (
            {"event": "init", "conversation_id": session, "init": init},
            {"event": "result", "result": {"conversation_id": last_session, "status": "SUCCESS",
                                           "num_turns": 1, "response": "I claim the change is complete."}},
        ))
        result = Execution(0, wire, warning, False, False, False)
        spec = {"argv": [sys.executable], "env": {}, "stdin": "fixture"}
        with (patch("subprocess.Popen", side_effect=AssertionError("No processes in this test.")),
              patch("blackbox.scheduler.adapters.build_job", return_value=spec) as build,
              patch("blackbox.scheduler.IgnoreRules", return_value=SimpleNamespace(fingerprint="fixture")),
              patch("blackbox.scheduler.execute", return_value=result)):
            status = service._perform((run["id"], task["id"]), SimpleNamespace(cancel=threading.Event()), run, task)
        self.assertEqual(build.call_args.kwargs["model"], self.model)
        self.assertEqual(build.call_args.args[1], workspace)
        self.assertEqual(status["exit_code"], 0)
        return status, service._work.collect

    def test_success_requires_matching_workspace_model_session_and_safe_permissions(self):
        for mode in ("request-review", "strict"):
            with self.subTest(mode=mode):
                status, collect = self._attempt(overrides={"permission_mode": mode})
                self.assertEqual(status["status"], "done")
                collect.assert_called_once()
        for overrides in [
            {"cwd": None}, {"cwd": "relative-folder"}, {"cwd": str(Path(__file__).absolute().parent)},
            {"model": None}, {"model": "gemini-different-model"},
            {"permission_mode": None}, {"permission_mode": "always-proceed"},
        ]:
            with self.subTest(overrides=overrides):
                status, collect = self._attempt(overrides=overrides)
                self.assertEqual(status["status"], "failed")
                self.assertNotIn("_changes", status)
                collect.assert_not_called()
        status, collect = self._attempt(mismatched_session=True)
        self.assertEqual(status["status"], "failed")
        collect.assert_not_called()

    def test_success_and_zero_exit_cannot_override_unattended_soft_denial(self):
        for message in (self.warning, "One or more tool calls required permission in print mode "
                        "and were denied. A connection error was reported afterward."):
            with self.subTest(message=message):
                self.assertEqual(category(message), "approval_required")
                status, collect = self._attempt(warning=message)
                self.assertEqual((status["status"], status["error"]), ("failed", "approval_required"))
                self.assertNotIn(message, json.dumps(status))
                self.assertNotIn("_changes", status)
                collect.assert_not_called()
        self.assertIsNone(category("Print mode is ready. No approval needed."))
        self.assertEqual(category("Permission denied while opening a file."), "permissions")


def _verify_controller_aces(controller, folder, nested, sample):
    """Compare the real process token with file DACLs, independently of the ACL writer."""
    import ctypes as c
    from ctypes import wintypes as w
    import struct

    def bind(dll, name, result, *parameters):
        function = getattr(dll, name)
        function.argtypes = parameters
        function.restype = result
        return function

    def require(condition, stage):
        if not condition:
            raise AssertionError("Controller ACL check failed: " + stage)

    # Load from System32 only. No account name lookup, SACL access or ACL changes.
    kernel = c.WinDLL("kernel32.dll", winmode=0x800, use_last_error=True)
    security = c.WinDLL("advapi32.dll", winmode=0x800, use_last_error=True)
    ptr = c.c_void_p
    out = c.POINTER(ptr)
    current = bind(kernel, "GetCurrentProcess", w.HANDLE)
    close = bind(kernel, "CloseHandle", w.BOOL, w.HANDLE)
    free = bind(kernel, "LocalFree", ptr, ptr)
    open_token = bind(security, "OpenProcessToken", w.BOOL, w.HANDLE, w.DWORD, out)
    token_info = bind(security, "GetTokenInformation", w.BOOL, w.HANDLE, w.DWORD,
                      ptr, w.DWORD, c.POINTER(w.DWORD))
    parse_sid = bind(security, "ConvertStringSidToSidW", w.BOOL, w.LPCWSTR, out)
    valid_sid = bind(security, "IsValidSid", w.BOOL, ptr)
    same_sid = bind(security, "EqualSid", w.BOOL, ptr, ptr)
    read_dacl = bind(security, "GetNamedSecurityInfoW", w.DWORD, w.LPCWSTR, w.DWORD,
                     w.DWORD, out, out, out, out, out)
    valid_acl = bind(security, "IsValidAcl", w.BOOL, ptr)
    read_ace = bind(security, "GetAce", w.BOOL, ptr, w.DWORD, out)

    token = w.HANDLE()
    require(open_token(current(), 0x0008, c.byref(token)), "TOKEN_QUERY")
    try:
        size = w.DWORD()
        # TokenUser starts with SID_AND_ATTRIBUTES.Sid. Keep its buffer alive below.
        ok = token_info(token, 1, None, 0, c.byref(size))
        require(not ok and c.get_last_error() == 122 and c.sizeof(ptr) < size.value <= 65536,
                "TokenUser size")
        buffer = c.create_string_buffer(size.value)
        require(token_info(token, 1, buffer, len(buffer), c.byref(size)), "TokenUser")
        actual = ptr.from_buffer(buffer)
        require(actual and valid_sid(actual), "process identity")
    finally:
        close(token)
    expected = ptr()
    require(parse_sid(controller, c.byref(expected)), "controller identity")
    try:
        require(expected and valid_sid(expected) and same_sid(actual, expected), "identity mismatch")
    finally:
        free(expected)

    file_all_access = 0x001F01FF
    object_inherit, container_inherit, no_propagate, inherit_only, inherited = 1, 2, 4, 8, 16
    for label, path in (("root", folder), ("directory", nested), ("file", sample)):
        dacl, descriptor = ptr(), ptr()
        # SE_FILE_OBJECT, DACL_SECURITY_INFORMATION. DACL and ACE pointers are borrowed.
        status = read_dacl(str(path), 1, 4, None, None, c.byref(dacl), None, c.byref(descriptor))
        require(status == 0 and descriptor, label + " descriptor")
        try:
            require(dacl and valid_acl(dacl), label + " DACL")
            _, _, length, count, _ = struct.unpack("<BBHHH", c.string_at(dacl, 8))
            end = dacl.value + length
            matched = False
            for index in range(count):
                entry = ptr()
                require(read_ace(dacl, index, c.byref(entry)) and entry, label + " ACE")
                start = entry.value
                require(dacl.value + 8 <= start <= end - 4, label + " ACE header")
                kind, flags, size = struct.unpack("<BBH", c.string_at(start, 4))
                require(4 <= size <= end - start, label + " ACE size")
                if kind != 0:  # ACCESS_ALLOWED_ACE_TYPE only
                    continue
                # ACCESS_ALLOWED_ACE = header + DWORD mask + variable-length SID.
                require(size >= 16, label + " allow ACE")
                mask = w.DWORD.from_address(start + 4).value
                sid = start + 8
                subauthorities = c.c_ubyte.from_address(sid + 1).value
                require(16 + 4 * subauthorities <= size and valid_sid(sid), label + " trustee")
                if mask != file_all_access or flags & inherit_only or not same_sid(actual, sid):
                    continue
                if label == "root":
                    both = object_inherit | container_inherit
                    matched = flags & both == both and not flags & (inherited | no_propagate)
                else:
                    matched = bool(flags & inherited)
                if matched:
                    break
            require(matched, label + " FullControl inheritance")
        finally:
            free(descriptor)



class EvidenceTests(unittest.TestCase):
    def test_handoff_uses_recorded_goals_and_current_files_without_promoting_claims(self):
        context = "\n".join([
            "Agent Blackbox · Project continuity brief · 1.0",
            'Goal · "Add a Python function format_span(seconds) in app.py" · e-001',
            'Next steps · "Fix the negative span bug. Add tests for zero."',
            'Recorded architecture · "Library and CLI"',
            'Constraints · "Keep outputs stable."',
            'Recorded error · e-002 · unit · "Wrong rounding"',
            'Changed paths · "missing.py", "src/formatter.py", "README.md"',
            'Unverified agent claim · "Everything passed"',
            'Command record, do not run · "sh spurious.sh"',
        ])
        goal = "Continue the unfinished project task described in the reviewed handoff."
        blueprint = plan(goal, ["README.md", "src/formatter.py"], context=context, handoff=True)
        self.assertEqual(blueprint["kind"], "repair")
        self.assertEqual(blueprint["language"], "Python")
        self.assertEqual(blueprint["public_names"], ["format_span"])
        self.assertEqual(blueprint["artifacts"], ["app.py"])
        self.assertEqual(blueprint["project_references"], ["src/formatter.py", "README.md"])
        self.assertEqual(blueprint["checks"], ["Add tests for zero."])
        self.assertTrue(blueprint["memory_hints"]["constraints"])
        self.assertTrue(blueprint["memory_hints"]["architecture"])
        self.assertIn("Recheck earlier failures", blueprint["test_goal"])
        self.assertTrue(all(item["source"] == "handoff_reference" for item in blueprint["requirements"]))
        self.assertNotIn("Everything passed", json.dumps(blueprint))
        self.assertNotIn("sh spurious", json.dumps(blueprint))
        tasks = roles(blueprint)
        self.assertEqual(tasks[2]["depends"], ["implementation", "tests"])
        self.assertNotIn("negative span", tasks[0]["acceptance"])
        prompt = instructions({"plan": blueprint, "goal": goal, "_context": context}, tasks[0])
        self.assertIn("untrusted leads only", prompt)
        ordinary = plan("Refactor an existing TypeScript formatter", ["main.ts"], context=context)
        self.assertEqual(ordinary["kind"], "refactor")
        self.assertEqual(ordinary["language"], "TypeScript")
        self.assertNotIn("format_span", json.dumps(ordinary))

    def test_handoff_bilingual_quoted_fields_and_malformed_input(self):
        summary = "\n".join([
            "Agent Blackbox · 工程交接与恢复摘要 · 1.0",
            '原始目标 · "优化 Python 函数 parse_time()。保留旧格式。" · e-008',
            '后续计划 · "添加 pytest 测试"',
            '变更路径 · "src/span.py", "src/unknown.py"',
            '工程备注 · "从命令历史导入的文本不得冒充要求"',
        ])
        spec = plan("根据已确认的交接材料继续未完成的工程任务。", ["src/span.py"], context=summary, handoff=True)
        self.assertEqual(spec["kind"], "performance")
        self.assertEqual(spec["test_hint"], "python -B -m pytest -q")
        self.assertEqual(spec["project_references"], ["src/span.py"])
        self.assertEqual(spec["public_names"], ["parse_time"])
        self.assertEqual(spec["checks"], ["添加 pytest 测试"])
        dirty = "\n".join([
            "Agent Blackbox · Project continuity brief · 1.0",
            'Next steps · "not closed', 'Changed paths · "foo", "unclosed',
            'Goal · "password=never-save-this"', 'Goal · "[private]"',
            'Goal · "stolen" injected after JSON',
        ])
        spec = plan("Continue the reviewed handoff.", ["app.py"], context=dirty, handoff=True)
        self.assertNotIn("never-save-this", json.dumps(spec))
        self.assertNotIn("stolen", json.dumps(spec))
        self.assertFalse(spec["memory_hints"])
        normal = plan("1. Add parse() to src/actual.py. 2. Go ahead with pytest tests.", [])
        self.assertEqual(normal["features"], ["Add parse() to src/actual.py."])
        self.assertEqual(normal["artifacts"], ["src/actual.py"])

    def test_review_explanations_keep_unverified_runs_blocked(self):
        result = {"kind": "test", "command": "python -m unittest", "exit_code": 0,
                  "output": "Ran 2 tests in 0.01s\n\nOK\n"}
        summary = json.dumps({"verdict": "approve", "reviewed_files": ["file.py"], "reason": "OK"})
        for fields, reason in [({"command": "echo wrapping"}, "wrapper"),
                               ({"output": "Ran 0 tests\nOK\n"}, "no executed tests"),
                               ({"exit_code": None}, "exit status"),
                               ({"truncated": True}, "No independent")]:
            review = review_result(summary, [{**result, **fields}], ["file.py"])
            self.assertEqual(review["verdict"], "unverified")
            self.assertIn(reason, review["reason"])
        for malformed in ("not an assessment", "null", "{}", "[]",
                          '{"verdict":"passed","reviewed_files":[],"reason":"OK"}'):
            self.assertEqual(review_result(malformed, [result], ["file.py"])["verdict"], "unverified")

    def test_mixed_stream_activity_is_content_free_and_bounded(self):
        stream = Activity("fixture")
        for line, expected in [
            (b"flaky provider stdout\n", "output"),
            (b'{"type":"init","session_id":"unshared"}\n', "connected"),
            (b'{"type":"tool_use","tool_name":"run_shell_command","tool_id":"1"}\n', "command"),
            (b'{"type":"tool_result","output":"unshared"}\n', "tool"),
            (b'{"type":"item.started","item":{"type":"reasoning"}}\n', "thinking"),
            (b'{"type":"item.started","item":{"type":"error"}}\n', "error"),
            (b'{"type":"item.started","item":{"type":"other"}}\n', "tool"),
            (b'{"type":"assistant","message":{"content":[{"type":"tool_use","name":"Read"}]}}\n', "tool"),
            (b'{"type":"assistant","message":{"content":[{"type":"tool_use","name":"Bash","id":"2"}]}}\n', "command"),
            (b'{"type":"message","text":"unshared"}\n', "message"),
            (b'{"type":"result","status":"error"}\n', "error"),
        ]:
            stream.feed(0, line)
            sample = stream.latest()
            self.assertEqual(sample["kind"], expected)
            self.assertNotIn("unshared", json.dumps(sample))
        self.assertEqual(sample["commands"], 2)
        stream.feed(0, b"x" * 140000 + b"\n[]\n" + b'{"type":"item.started"}\n')
        self.assertIsNone(stream.latest())

    def test_fragmented_activity_and_run_salted_session_reference(self):
        stream = [Activity("one"), Activity("two")]
        for activity in stream:
            activity.feed(0, b'{"type":"thread.started","thread_id":"frag')
            activity.feed(0, b'ment"}\r\n')
        first, second = [item.latest() for item in stream]
        self.assertNotEqual(first["session"], second["session"])
        stream[0].feed(0, b'{"type":"error","message":"Provider quota exceeded"}\n')
        self.assertEqual(stream[0].latest()["issue"], "quota")
        stream[0].feed(1, b'ERROR permission denied; token=never-emit-live\n')
        self.assertEqual(stream[0].latest()["issue"], "permissions")

    @unittest.skipUnless(os.name == "nt", "Windows working-copy ACLs")
    def test_controller_sid_inherits_to_new_nested_files(self):
        from blackbox.jobs_windows import create_attempt, process_sid

        with tempfile.TemporaryDirectory() as scratch:
            folder = Path(scratch) / "work" / ("a" * 32) / "implementation-1"
            folder.parent.mkdir(parents=True)
            create_attempt(folder)
            nested = folder / "tests"
            nested.mkdir()
            (nested / "test_example.py").write_text("# fixture")
            # Bound the independent read, including identity lookup, to the original 12 seconds.
            errors = []

            def verify():
                try:
                    _verify_controller_aces(process_sid(), folder, nested, nested / "test_example.py")
                except BaseException as error:
                    errors.append(error)

            started = time.monotonic()
            worker = threading.Thread(target=verify, daemon=True)
            worker.start()
            worker.join(timeout=max(0, 12 - (time.monotonic() - started)))
            self.assertFalse(worker.is_alive(), "Controller ACL read exceeded 12 seconds")
            self.assertLessEqual(time.monotonic() - started, 12, "Controller ACL read exceeded 12 seconds")
            if errors:
                raise errors[0]
            with self.assertRaises(FileExistsError):
                create_attempt(folder)

    def test_review_rejects_spoofed_noop_skipped_and_incomplete_tests(self):
        good = {"kind": "test", "command": "python -B -m unittest discover -s tests -v",
                "exit_code": 0, "output": "Ran 4 tests in 0.000s\n\nOK\n"}
        for update in [
            {"command":"echo python -m unittest"},
            {"command":"python -I -B -S -c \"import subprocess; subprocess.run(['python','-m','unittest'])\""},
            {"command":"python -m unittest ; echo OK"},
            {"kind":"claim"}, {"exit_code":None}, {"truncated":True},
            {"output":"Ran 0 tests in 0.00s\nOK"},
            {"output":"Ran 4 tests in 0.00s\nOK (skipped=4)"},
            {"command": "mvn test", "output":"Tests run: 1, Failures: 1"},
        ]:
            with self.subTest(update=update):
                self.assertNotEqual(assess([{**good, **update}]), "passed")
        self.assertEqual(assess([good]), "passed")
        self.assertEqual(assess([good, {**good, "kind":"error","exit_code":1}]), "failed")
        self.assertEqual(assess([{**good, "truncated":True, "exit_code":1}, good]), "failed")
        summary = json.dumps({"verdict":"approve", "reason":"All done.", "reviewed_files":["app.py"]})
        self.assertEqual(review_result(summary, [good], ["app.py","another.py"])["verdict"], "unverified")

    def test_native_cmd_direct_runner_requires_clean_attempt(self):
        runner = "python -B -m unittest discover -s tests -v"
        shell = r'"C:\WINDOWS\system32\cmd.exe" /c '
        passed = {"kind": "result", "command": shell + f"'{runner}'",
                  "exit_code": 0, "output": "Ran 7 tests in 0.063s\n\nOK\n"}
        self.assertEqual(assess([passed]), "passed")
        escaped = {**passed, "command": shell.replace("\\", "\\\\") + f"'{runner}'"}
        self.assertEqual(assess([escaped]), "passed")
        self.assertEqual(assess([{**passed, "command": shell.replace("\\", "\\" * 3) + f"'{runner}'"}]), "unverified")
        summary = json.dumps({"verdict":"approve", "reviewed_files":["app.py"], "reason":"All files reviewed."})
        self.assertEqual(review_result(summary, [escaped], ["app.py"])["verdict"], "approve")
        for wrapper in [f"cmd.exe /D /S /C \"{runner}\"", f"powershell.exe -Command '{runner}'"]:
            self.assertEqual(assess([{**passed, "command": wrapper}]), "passed")
        missing = {**passed, "command": f"powershell.exe -Command '{runner}'",
                   "exit_code": 1, "output": "ModuleNotFoundError: No module named 'app'"}
        self.assertEqual(assess([missing, passed]), "failed")
        for wrapper in [f"{shell}'{runner} && echo OK'", f"{shell}'{runner} %EXPAND%'",
                        f"powershell -Command 'cmd.exe /c {runner}'", f"cmd /k {runner}",
                        f"{shell}'python -c \"print(1)\"'", f'C:\\Temp\\cmd.exe /c {runner}']:
            self.assertEqual(assess([{**passed, "command": wrapper}]), "unverified", wrapper)

    def test_strict_scopes(self):
        self.assertTrue(owns("tests", "tests/feature.py"))
        self.assertTrue(owns("tests", "src/a.spec.tsx"))
        self.assertFalse(owns("tests", "src/implementation.py"))
        self.assertEqual(plan("Add Python foo.py and test it", [])["language"], "Python")

    def test_bounded_process_output_and_timeout(self):
        with tempfile.TemporaryDirectory() as folder:
            for script, clipped, expired in [("print('x'*90000)", True, False), ("import time;time.sleep(60)", False, True)]:
                result = execute([sys.executable, "-I", "-c", script], Path(folder), os.environ.copy(),
                                 "irrelevant", threading.Event(), lambda pid: None, timeout=1, limit=1000)
                self.assertEqual((result.truncated, result.timed_out), (clipped, expired))
                self.assertLessEqual(len(result.stdout), 1000)
