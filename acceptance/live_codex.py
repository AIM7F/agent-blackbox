"""Opt-in Windows end-to-end exercise. Only disposable, process-owned Codex workers.

The protected directory starts with a specification, never solution code. Blackbox
must collect, review and integrate independently generated work before we run it.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid


ROOT = Path(__file__).resolve().parents[1]
REQUEST = (
    "Build a small Python 3 duration formatter. Implement format_duration(seconds) "
    "in duration_tool.py. Accept nonnegative integers, rejecting booleans, negative numbers, "
    "and non-integers with ValueError. Return a string HH:MM:SS, with zero-padded fields "
    "and hours that grow beyond 99 without wrapping. The CLI 'python duration_tool.py 3661' "
    "must print exactly 01:01:01 followed by a newline. Use standard library only. "
    "Write independent unittest tests in tests/test_duration_tool.py. Run using "
    "'python -B -m unittest discover -s tests -v'. Each worker must stick to its own role. "
    "Only the review worker has both pieces and should run the combined suite. "
    "No web access, subprocesses other than the local Python interpreter, or file edits outside your role."
)


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def worker_status(pid, parent, workspace, *, interrupt=False):
    # Query only the child named in the live task. Compare PID, parent and exact
    # workspace. Keep an open process handle across checks to avoid PID recycling.
    script = r"""
    $ErrorActionPreference = 'Stop'
    $worker = Get-Process -Id ([int]$env:ABX_WORKER)
    $handle = $worker.Handle
    $row = Get-CimInstance Win32_Process -Filter ("ProcessId=" + $worker.Id)
    if ($worker.HasExited -or $row.ParentProcessId -ne [int]$env:ABX_PARENT -or
        $row.Name -ne 'codex.exe' -or !$row.CommandLine.Contains($env:ABX_WORKDIR) -or
        !$row.CommandLine.Contains('--sandbox')) {exit 3}
    if ($env:ABX_INTERRUPT -eq '1') { $worker.Kill() }
    """
    env = dict(os.environ, ABX_WORKER=str(pid), ABX_PARENT=str(parent),
               ABX_WORKDIR=str(workspace), ABX_INTERRUPT="1" if interrupt else "0")
    result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                            env=env, timeout=15, capture_output=True)
    return result.returncode == 0


class Client:
    def __init__(self, data):
        self.p = subprocess.Popen([sys.executable, "-B", "-u", "-m", "blackbox", "--data", str(data)],
                                  cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.ids = 0

    def call(self, method, **params):
        self.ids += 1
        self.p.stdin.write((json.dumps(dict(id=self.ids, method=method, params=params)) + "\n").encode())
        self.p.stdin.flush()
        raw = self.p.stdout.readline()
        if not raw:
            raise RuntimeError("service_exit")
        response = json.loads(raw)
        if "error" in response:
            raise RuntimeError(method + ": " + response["error"]["code"])
        return response["result"]

    def close(self):
        if self.p.poll() is None:
            self.call("shutdown")
            self.p.wait(timeout=20)


def verify_build(project):
    env = {key: value for key, value in os.environ.items()
           if key.upper() in {"SYSTEMROOT", "WINDIR", "TEMP", "TMP", "LANG", "TZ"}}
    calls = [
        (["-m", "py_compile", "duration_tool.py", "tests/test_duration_tool.py"], None),
        (["-B", "-m", "unittest", "discover", "-s", "tests", "-v"], None),
        (["-B", "duration_tool.py", "3661"], "01:01:01"),
        (["-B", "-c", "from duration_tool import format_duration as f; print(f(360001), f(0))"], "100:00:01 00:00:00"),
    ]
    results = []
    for args, expected in calls:
        result = subprocess.run([sys.executable, "-E", "-s", *args], cwd=project, env=env,
                                capture_output=True, timeout=30, text=True)
        ok = result.returncode == 0 and (expected is None or result.stdout.strip() == expected)
        if "unittest" in args:
            ok = ok and "Ran 0 tests" not in result.stderr and "OK" in result.stderr
        results.append(dict(check=args[1] if len(args) > 1 and args[0] == "-m" else args[1:3],
                            passed=ok, exit_code=result.returncode))
    return results


def task_guard(task):
    return {k: task[k] for k in ("attempt", "status", "agent", "label")}


def exercise(args, result, save):
    project, library = args.work / "duration", args.work / "state"
    if args.handoff:
        import live_handoff
    baseline = project / ("units.py" if args.handoff else "SPEC.md")
    if not args.review_again:
        project.mkdir()
        if not args.handoff:
            baseline.write_text(REQUEST + "\n", encoding="utf-8")
    elif (project.is_symlink() or project.is_junction() or library.is_symlink() or library.is_junction()
          or list(project.iterdir()) != [baseline] or baseline.is_symlink() or not baseline.is_file()
          or baseline.stat().st_nlink != 1 or baseline.stat().st_size > 4096
          or (args.handoff and sha256(baseline.read_bytes()).hexdigest() != result["handoff"]["lead_sha256"])
          or (not args.handoff and baseline.read_text(encoding="utf-8") != REQUEST + "\n")):
        raise RuntimeError("unexpected_fixture")
    client = Client(library)
    try:
        agent = next(a for a in client.call("state")["agents"] if a["id"] == "codex")
        if not agent["available"] or Path(agent["path"]).name.lower() != "codex.exe":
            raise RuntimeError("native_codex_not_available")
        status = subprocess.run([agent["path"], "login", "status"], capture_output=True, timeout=15)
        if status.returncode or b"chatgpt" not in (status.stdout + status.stderr).lower():
            raise RuntimeError("existing_chatgpt_cli_login_required")
        result["cli"] = subprocess.check_output([agent["path"], "--version"], timeout=15, text=True).strip()
        if args.review_again:
            [original_project] = client.call("state")["projects"]
            if (Path(original_project["root"]) != project or original_project["agent"] != "codex"
                    or original_project["goal"] != REQUEST or original_project.get("profile")):
                raise RuntimeError("unexpected_project")
            key = original_project["id"]
            [prior] = client.call("runs", project=key)
            expected_goal = ("Continue the unfinished project task described in the reviewed handoff."
                             if args.handoff else REQUEST)
            if (prior["status"] != "review" or prior["goal"] != expected_goal or
                    any(t["agent"] != "codex" or t["status"] != "done" for t in prior["tasks"])):
                raise RuntimeError("unexpected_prior_run")
            run = client.call("control", project=key, run=prior["id"], task="review",
                              expected_task=task_guard(next(t for t in prior["tasks"] if t["id"] == "review")),
                              action="retry", confirmed=True)
        elif args.handoff:
            client.call("settings", fields={"language": "en"})
            key = client.call("protect", agent="codex", root=str(project), goal=REQUEST)["id"]
            live_handoff.prepare(client, project, key, result, save, Path(agent["path"]))
            client.close()
            client = Client(library)
            run = live_handoff.handoff(client, key, result)
            save()
        else:
            key = client.call("protect", agent="codex", root=str(project))["id"]
            run = client.call("start", project=key, goal=REQUEST, agents=[{"id": "codex"}], confirmed=True)
        original = sha256(baseline.read_bytes()).hexdigest()
        end = time.monotonic() + args.timeout
        previous = None
        retried = False
        verified_reviews = set()
        while time.monotonic() < end:
            run = client.call("runs", project=key)[0]
            tasks = run["tasks"]
            state = [(t["id"], t["status"], t["attempt"], t.get("pid"), t.get("error")) for t in tasks]
            if previous != state:
                result["observations"].append({"time": timestamp(), "tasks": state})
                previous = state
                print(timestamp(), state, flush=True)
                save()
            workers = [t for t in tasks if t["id"] in ("implementation", "tests") and t.get("pid")]
            reviewer = next(t for t in tasks if t["id"] == "review")
            if reviewer.get("pid") and reviewer["pid"] not in verified_reviews:
                if worker_status(reviewer["pid"], client.p.pid, reviewer["workspace"]):
                    verified_reviews.add(reviewer["pid"])
                    result.setdefault("review_process_checks", []).append({
                        "time": timestamp(), "attempt": reviewer["attempt"], "pid": reviewer["pid"],
                        "provider": "codex", "parent_and_workspace": True,
                        "distinct_workspace": all(
                            t.get("workspace") != reviewer["workspace"] for t in tasks if t["id"] != "review"),
                    })
                    save()
            if len(workers) == 2 and not result["parallel"]:
                if len({t["workspace"] for t in workers}) != 2 or len({t["pid"] for t in workers}) != 2:
                    raise RuntimeError("nonisolated_workers")
                if all(worker_status(t["pid"], client.p.pid, t["workspace"]) for t in workers):
                    result["parallel"] = True
                    result["workspaces_distinct"] = True
                    if args.kill_worker:
                        target = next(t for t in workers if t["id"] == "tests")
                        result["interrupted_worker"] = worker_status(
                            target["pid"], client.p.pid, target["workspace"], interrupt=True)
                    save()
            failed = [t for t in tasks if t["status"] == "failed"]
            if failed and result["interrupted_worker"] and not retried and failed[0]["id"] == "tests":
                if failed[0]["error"] not in ("quota", "access", "offline"):
                    retried = True
                    client.call("control", project=key, run=run["id"], action="retry", task="tests",
                                expected_task=task_guard(failed[0]), confirmed=True)
                    continue
            if run["status"] in ("ready", "integrated", "stopped", "paused"):
                break
            if run["status"] in ("blocked", "review") and not any(t["status"] in ("running","collecting") for t in tasks):
                break
            time.sleep(0.6)
        result["tasks"] = [{
            "role": t["id"], "provider": t["agent"], "status": t["status"],
            "attempts": t["attempt"], "files": t["files"], "error": t.get("error"),
            "exit_code": t.get("exit_code"), "tool_events": len(t.get("evidence", [])),
        } for t in run["tasks"]]
        result["review"] = {k: run["review"].get(k) for k in ("tests", "verdict", "reviewed_files")}
        result["invariants"] = {
            "original_untouched_before_consent": (
                list(project.iterdir()) == [baseline] and
                sha256(baseline.read_bytes()).hexdigest() == original),
            "conflicts": len(run["conflicts"]),
        }
        save()
        if run["status"] != "ready":
            raise RuntimeError("not_ready_" + run["status"])
        changes = client.call("proposals", project=key, run=run["id"])
        wanted = {"duration_tool.py", "tests/test_duration_tool.py", "tests/__init__.py"}
        if (not {c["path"] for c in changes}.issubset(wanted)
                or not {"duration_tool.py", "tests/test_duration_tool.py"} <= {c["path"] for c in changes}):
            raise RuntimeError("unexpected_proposal_paths")
        for c in changes:
            if c["kind"] != "added" or c.get("conflict"):
                raise RuntimeError("not_a_new_file")
            proposal = client.call("proposal_preview", project=key, run=run["id"], path=c["path"])
            if proposal.get("truncated") or not isinstance(proposal["after"], str):
                raise RuntimeError("unreadable_preview")
        # The operator approves only this fixture's newly added paths via --live-codex.
        response = client.call("integrate", project=key, run=run["id"], paths=[c["path"] for c in changes],
                               expected={c["path"]: c["before"] for c in changes},
                               proposed={c["path"]: c["after"] for c in changes}, confirmed=True)
        result["integrated"] = response["run"]["status"] == "integrated"
        result["build_and_execution"] = verify_build(project)
        if args.handoff:
            result["handoff_verified"] = live_handoff.assess(project, result)
        result["output_digests"] = {c["path"]: sha256((project / c["path"]).read_bytes()).hexdigest() for c in changes}
        result["passed"] = bool(
            result["parallel"] and result["invariants"]["original_untouched_before_consent"]
            and result["integrated"] and not result["invariants"]["conflicts"]
            and (not args.kill_worker or result["interrupted_worker"])
            and (not args.handoff or result.get("handoff_verified"))
            and all(c["passed"] for c in result["build_and_execution"])
        )
    finally:
        client.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live-codex", action="store_true", required=True,
                        help="Authorize a real task using the existing Codex CLI subscription, with quota use")
    parser.add_argument("--kill-worker", action="store_true", help="Interrupt our own test-writing process once")
    parser.add_argument("--handoff", action="store_true",
                        help="Start a separate real lead, identify only that new test log, restart and hand off")
    parser.add_argument("--work", type=Path, required=True, help="A local folder exclusively for disposable evidence")
    parser.add_argument("--review-again", action="store_true",
                        help="Authorize a fresh review of your own saved live exercise after inspecting the source")
    parser.add_argument("--timeout", type=int, default=900)
    args = parser.parse_args()
    if os.name != "nt":
        parser.error("This acceptance scenario requires Windows")
    args.work = args.work.absolute()
    if not args.review_again:
        args.work.mkdir(parents=True, exist_ok=False)
    result = dict(started=timestamp(), scenario="live-codex", parallel=False, interrupted_worker=False,
                  observations=[], passed=False)

    path = args.work / "evidence.json"
    if args.review_again:
        if args.kill_worker:
            parser.error("A review continues from existing work. Omit --kill-worker.")
        result = json.loads(path.read_text(encoding="utf-8"))
        if args.handoff != bool(result.get("handoff")):
            parser.error("Use the same --handoff setting as the original exercise.")
        if result.get("failure") != "not_ready_review" or result.get("scenario") != "live-codex":
            parser.error("Only an incomplete live review can be retried.")
        result["prior_review"] = {k: result.pop(k) for k in ("failure", "finished", "review")}
        result["review_reopened"] = timestamp()
        path = args.work / ("rechecked-" + uuid.uuid4().hex + ".json")
        print("New evidence:", path.name, flush=True)

    def save():
        temporary = args.work / ("event-" + uuid.uuid4().hex + ".tmp")
        temporary.write_text(json.dumps(result, indent=2), encoding="utf-8")
        temporary.replace(path)

    try:
        exercise(args, result, save)
    except Exception as exc:
        result["failure"] = str(exc)[:120] if type(exc) is RuntimeError else type(exc).__name__
        print("Incomplete:", result["failure"])
    finally:
        result["finished"] = timestamp()
        save()
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
