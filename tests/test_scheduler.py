"""Deterministic contract tests using disposable subprocesses, never real-model acceptance."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from blackbox.jobs_plan import owns, plan, review_result, test_verdict as assess
from blackbox.jobs_process import execute
from blackbox.scheduler import Scheduler
from blackbox.vault import Vault


_FIXTURE = r'''
import json, pathlib, subprocess, sys, time
from pathlib import Path
role, mode, count = sys.argv[1:]
sys.stdin.read()
def item(kind, **data):
    print(json.dumps({"type":"item.completed", "item":{"type":kind, **data}}))
print(json.dumps({"type":"turn.started"}))
if mode == "wait" or (mode == "wait-worker" and role == "implementation"):
    Path("partial.py" if role=="implementation" else "test_partial.py").write_text("SAVED = True\n")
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
    if Path("test_partial.py").exists(): files.append("test_partial.py")
    item("agent_message",text=json.dumps({"verdict":"approve","reviewed_files":files,
         "reason":"Compared the actual rendered code and tests."}))
print(json.dumps({"type":"turn.completed"}))
'''


class FixtureAgent:
    """Emit CLI-shaped events for offline protocol tests; this is not a model."""
    def __init__(self):
        self.mode = "normal"
        self.calls = []
        self.lock = threading.Lock()

    def job(self, agent, root, prompt, profile=None, *, read_only=False):
        role, attempt = root.name.split("-")
        with self.lock:
            self.calls.append((role, agent, read_only, prompt))
        return {
            "argv": [sys.executable, "-I", "-c", _FIXTURE, role, self.mode, attempt],
            "env": {}, "stdin": prompt,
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
        return self.service.integrate(self.run_id, list(expected), expected)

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
        self.service.control(self.run_id, "retry", "review")
        self.assertEqual(self.wait_final()["status"], "ready")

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
            self.service.control(self.run_id, "reassign", "implementation", {"id":"claude"})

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

    def test_lost_staging_integrity_refused_before_merge(self):
        self.start()
        self.assertEqual(self.wait_final()["status"], "ready")
        entries = self.service.preview(self.run_id)
        (self.base / "jobs/objects" / entries[0]["after"]).write_bytes(b"out-of-band change")
        with self.assertRaises(ValueError):
            self.merge()
        self.assertIn("return 0", (self.root / "app.py").read_text())
        self.assertFalse((self.root / "tests").exists())

    @unittest.skipUnless(os.name == "nt", "Windows kernel job containment")
    def test_force_kill_disposable_controller_ends_only_its_workers_and_preserves_queue(self):
        """Actual controller termination; process fixtures only, no authenticated CLI activity."""
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
        kernel.WaitForSingleObject.restype = wintypes.DWORD
        kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
        kernel.CloseHandle.restype = wintypes.BOOL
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


class EvidenceTests(unittest.TestCase):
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
            # Use a second implementation of the ACL API and never print the SID.
            script = r"""
                $ErrorActionPreference = 'Stop'
                $sid = [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value
                if ($sid -ne $env:ABX_USER_SID) { throw 'Token mismatch' }
                $paths = $env:ABX_ATTEMPT, (Join-Path $env:ABX_ATTEMPT 'tests'), (Join-Path $env:ABX_ATTEMPT 'tests/test_example.py')
                foreach ($item in $paths) {
                    $entries = (Get-Acl -LiteralPath $item).GetAccessRules($true,$true,[System.Security.Principal.SecurityIdentifier])
                    $own = @($entries | Where-Object {
                        $_.IdentityReference.Value -eq $sid -and $_.AccessControlType -eq 'Allow' -and
                        $_.FileSystemRights -eq 'FullControl'
                    })
                    if ($own.Count -lt 1) { throw 'Missing own access' }
                    if ($item -eq $env:ABX_ATTEMPT) {
                        if (-not ($own | Where-Object { -not $_.IsInherited -and [int]$_.InheritanceFlags -eq 3 })) {
                            throw 'Missing inheritable access'
                        }
                    } elseif (-not ($own | Where-Object IsInherited)) {
                        throw 'Descendant did not inherit controller access'
                    }
                }
            """
            shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
            env = {**os.environ, "ABX_ATTEMPT": str(folder), "ABX_USER_SID": process_sid()}
            subprocess.run([str(shell), "-NoProfile", "-Command", script], env=env, check=True,
                           creationflags=subprocess.CREATE_NO_WINDOW, timeout=12)
            with self.assertRaises(FileExistsError):
                create_attempt(folder)

    def test_review_rejects_spoofed_noop_skipped_and_incomplete_tests(self):
        good = {"kind": "test", "command": "python -B -m unittest discover -s tests -v",
                "exit_code": 0, "output": "Ran 4 tests in 0.000s\n\nOK\n"}
        for update in [
            {"command":"echo python -m unittest"},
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
        summary = json.dumps({"verdict":"approve", "reason":"All done.", "reviewed_files":["app.py"]})
        self.assertEqual(review_result(summary, [good], ["app.py","another.py"])["verdict"], "unverified")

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
