"""Retry only the unlaunched reviewer of a private mixed interruption exercise.

Never replaces a receipt. The second invocation only approves the inspected
proposal. The first trial keeps its failed result in evidence.json.
"""
import argparse
from copy import deepcopy
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from acceptance import live_mixed as live
from acceptance.live_codex import task_guard
from acceptance.live_mixed import require


def prior(work, pin):
    live.local_folder(str(work))
    raw = live.read_regular(work / "evidence.json", 2 * 1024 * 1024)[0]
    require(live.digest(raw) == pin, "evidence_changed")
    record = json.loads(raw)
    require(record["scenario"] == live.SCENARIO and record.get("failure") == "interrupted_worker_not_recovered"
            and record["passed"] is False and record["integrated"] is False
            and record["route_preflight"] is True and record["interruption"]["peer_continued"] is True
            and record["interruption"]["retained_child_handle"] is True
            and all(re.fullmatch("[0-9a-f]{32}", record[k]) for k in ("run", "project")), "not_failed_fixture")
    live.fixture(work / "duration")
    state = live.local_folder(str(work / "state"))
    db_path = state / "library.sqlite"
    live.read_regular(db_path, 8 * 1024 * 1024)
    db = sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)
    try:
        db.execute("PRAGMA query_only=ON")
        rows = db.execute("SELECT id,root,agent,profile IS NULL,log_path IS NULL,session_id IS NULL "
                          "FROM projects LIMIT 2").fetchall()
        require(rows == [(record["project"], str(work / "duration"), "codex", 1, 1, 1)], "not_single_exercise")
    finally:
        db.close()
    return record


def retry(work, record, pin, save):
    key = record["project"]
    service = live.Service(work / "state")
    launched = False
    try:
        info = service.request("state", {})
        binaries = {a["id"]: Path(a["path"]) for a in info["agents"]
                    if a["id"] in live.BINARIES and a["available"]}
        require(set(binaries) == set(live.BINARIES) and all(
            b.name.lower() == live.BINARIES[k] and not b.resolve().is_relative_to(work)
            for k, b in binaries.items()), "native_executables_required")
        [run] = service.request("runs", {"project": key})
        require(run["id"] == record["run"] and run["goal"] == live.HANDOFF and not run["conflicts"]
                and run["status"] == "blocked" and not live.active(run), "not_waiting_for_review")
        require([(t["id"], t["agent"], t["attempt"], t["status"], t["label"]) for t in run["tasks"]] == [
            ("implementation", "antigravity", 1, "done", "Default"), ("tests", "codex", 2, "done", "Default"),
            ("review", "codex", 1, "failed", "Default")], "scope_changed")
        task = run["tasks"][-1]
        previous = {k: task.get(k) for k in ("attempt", "status", "error", "launched_at", "exit_code")}
        require(previous["launched_at"] is None and previous["exit_code"] is None
                and previous["error"] == "worker" and task.get("pid") is None, "review_already_launched")
        directory = work / "state/projects" / key / "collaboration/work"
        saved = {}
        for t, name in zip(run["tasks"][:2], (live.SOURCE, live.TEST)):
            root = directory / run["id"] / (t["id"] + "-" + str(t["attempt"]))
            require(t["files"] == [name] and t["workspace"] == str(root), "unexpected_edit")
            saved[name] = live.digest(live.read_regular(root / name, 100_000)[0])
        record.pop("failure")
        record.update(recovery={"previous_sha256": pin, "started": live.now(), "manual_review_retry": True,
                                "previous_review": previous, "preserved": saved}, stage="review_again")
        save()
        launches = live.observe_spawns(directory, binaries)
        live.guarded()
        launched = True
        service.request("control", {"project": key, "run": run["id"], "task": "review",
                                    "action": "retry", "expected_task": task_guard(task), "confirmed": True})
        reviewed = live.observe(service, record, work, binaries, launches, save)
        require(reviewed["tasks"][-1]["attempt"] == 2 and len(launches) == 1
                and (record["run"], "review", 2) in launches, "unexpected_extra_launch")
        approved, token = live.inspect(service, work / "duration", reviewed, record)
        require(saved == approved, "changed_during_review")
        record.update(stage="inspection", proposed=approved, approval_digest=token,
                      original_intact=True, inspected_at=live.now())
        print("Inspect the approved review-2 copy before merging. Digest", token)
    finally:
        if launched:
            while any(live.active(r) for r in service.request("runs", {"project": key})):
                time.sleep(1)
        service.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--original-sha256", required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--authorize-live-review", action="store_true")
    mode.add_argument("--integrate")
    args = parser.parse_args()
    work = args.work
    if (os.name != "nt" or not work.is_absolute() or work.drive.upper() != "D:" or ".." in work.parts
            or work.is_relative_to(live.ROOT) or live.ROOT.is_relative_to(work)
            or not re.fullmatch("[0-9a-f]{64}", args.original_sha256)):
        parser.error("Requires the isolated local exercise and its original receipt digest.")
    output = None
    try:
        previous = prior(work, args.original_sha256)
        record = deepcopy(previous)
        dest = work / ("review-again.json" if args.authorize_live_review else "recovery-integration.json")
        require(not os.path.lexists(dest), "output_exists")
        if not args.authorize_live_review:
            record = live.open_existing(work, args.integrate, recovered=True)
            require(record["recovery"]["previous_sha256"] == args.original_sha256
                    and all(previous[k] == record[k] for k in ("project", "run", "interruption")),
                    "exercise_mismatch")
        output = dest
        def save():
            live.write_receipt(output, record)
        if args.authorize_live_review:
            retry(work, record, args.original_sha256, save)
        else:
            live.integrate(work, record, args.integrate, save)
        record["finished"] = live.now()
        save()
        print("Stage", record["stage"])
        return 0
    except Exception as exc:
        code = str(exc) if isinstance(exc, live.Incomplete) else type(exc).__name__
        print("Incomplete", code)
        if output is not None:
            record.update(failure=code, finished=live.now(), passed=False)
            live.write_receipt(output, record)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
