"""Synthetic Windows guest checks for committed deletions with deferred cleanup.

    python -I -S -B acceptance/test_cleanup_accounting.py --guest

Only the input task results and faults are synthetic. Exercise real Vault,
Scheduler, SQLite, approval checks and Windows cleanup. No command, provider
or generated source is executed. The interrupted save is a raised exception,
not a process termination or a reboot.
"""
from __future__ import annotations

from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
from unittest.mock import patch


SOURCE = Path(__file__).resolve().parents[1]
CASES = ("restore", "merge", "partial_merge", "interrupted_queue_save")
PREFIX = ".agent-blackbox-write-"
OLD, CHANGE, TEST = "obsolete.cmd", "calc.py", "tests/test_calc.py"
ORIGINAL = {OLD: b"rem Synthetic retired file\n", CHANGE: b"VALUE = 0\n", "keep.txt": b"unchanged\n"}
REMAINING = {k: b for k, b in ORIGINAL.items() if k != OLD}
FINAL = {**REMAINING, CHANGE: b"VALUE = 1\n", TEST: (
    b"from unittest import TestCase\nfrom calc import VALUE\n\n"
    b"class Case(TestCase):\n    def test_value(self):\n        self.assertEqual(VALUE, 1)\n"
)}
PROPOSAL = sorted([OLD, CHANGE, TEST])


def require(value):
    if not value:
        raise AssertionError("unexpected_cleanup_state")


def hashes(files):
    return {name: sha256(data).hexdigest() for name, data in files.items()}


def inspect(root, expected, *, pending):
    """Check every file, including the original parked under a temporary name."""
    visible, parked, folders = {}, [], set()
    for path in root.rglob("*"):
        info = path.lstat()
        require(not info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)
        name = path.relative_to(root).as_posix()
        if stat.S_ISDIR(info.st_mode):
            folders.add(name)
            continue
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_ino and info.st_size <= 1024)
        body = path.read_bytes()
        if name.startswith(PREFIX):
            require(body == ORIGINAL[OLD])
            parked.append(name)
        else:
            require(body == expected[name])
            visible[name] = (info.st_dev, info.st_ino, info.st_birthtime_ns, info.st_mtime_ns)
    require(visible.keys() == expected.keys() and len(parked) == int(pending))
    require(folders == ({"tests"} if TEST in expected else set()))
    return visible


def prepared_queue(scheduler, queue, profile):
    """Inject fixture outputs at the worker boundary, keeping the approval gate intact."""
    run_id = queue.start("Remove obsolete.cmd, update calc.py and test it.",
                         [{"id": "codex", "label": "Synthetic", "profile": str(profile)}])["id"]

    def finish(role, result):
        key = run_id, role
        with queue._lock:
            queue._finalize(key, queue._active[key], result)

    finish("implementation", queue._result("implementation", {CHANGE: queue._work.store(FINAL[CHANGE]), OLD: None}))
    finish("tests", queue._result("tests", {TEST: queue._work.store(FINAL[TEST])}))
    run = queue._load(run_id)
    require(sorted(run["_proposal"]) == PROPOSAL)
    events = [{"kind": "test", "exit_code": 0, "command": "python -B -m unittest discover -s tests -v",
               "output": "test_value (test_calc.Case.test_value) ... ok\nRan 1 test in 0.001s\nOK\n"}]
    claim = json.dumps({"verdict": "approve", "reason": "Synthetic review fixture.", "reviewed_files": PROPOSAL})
    verdict = scheduler.review_result(claim, events, PROPOSAL, workspace=run["tasks"][-1]["workspace"])
    fields = {"exit_code": 0, "evidence": queue._evidence(events, run, {})}
    finish("review", queue._completed_review(run, verdict, fields))
    require(queue.get(run_id)["status"] == "ready" and not queue._active)
    return run_id


def approve(queue, run_id, selected, available):
    rows = queue.preview(run_id)
    require(sorted(row["path"] for row in rows) == available and not any(row["conflict"] for row in rows))
    before, after = hashes(ORIGINAL), hashes(FINAL)
    require(all(row["before"] == before.get(row["path"]) and row["after"] == after.get(row["path"])
                for row in rows))
    return queue.integrate(run_id, selected, {name: before.get(name) for name in selected},
                           proposed={name: after.get(name) for name in selected})


def durable(queue, run_id):
    # Inspect the row rather than an in-memory value or an accessor that may retry.
    record = queue._db.execute("SELECT payload FROM runs WHERE id=?", (run_id,)).fetchone()
    return json.loads(record[0])


def accounted(queue, run_id, names):
    for state in (queue.get(run_id), durable(queue, run_id)):
        require(state["status"] == ("integrated" if names == PROPOSAL else "ready"))
        require(state["integrated_files"] == names and "_commit" not in state)
    require(sorted(durable(queue, run_id)["_applied"]) == names)


def exercise(vault, io, scheduler, base, row):
    root, profile = base / "sample", base / "profile"
    root.mkdir()
    profile.mkdir()
    restore = row["case"] == "restore"
    partial = row["case"] == "partial_merge"
    interrupted = row["case"] == "interrupted_queue_save"
    wanted = REMAINING if restore or partial else FINAL
    selected = [OLD] if partial else PROPOSAL
    reason = "restore" if restore else "merge"

    with ExitStack() as outer:
        outer.enter_context(patch.object(Path, "home", return_value=base))
        outer.enter_context(patch.object(scheduler.adapters, "profile_home", return_value=profile))
        outer.enter_context(patch.object(scheduler, "ThreadPoolExecutor"))
        outer.enter_context(patch.object(vault, "git_stamp", return_value={}))
        outer.enter_context(patch.object(vault, "git_status", return_value={}))
        store = vault.Vault(root, base / "library")

        def open_queue():
            queue = scheduler.Scheduler(root, base / "queue", store)
            outer.callback(queue.shutdown)
            return queue

        for name, data in REMAINING.items():
            (root / name).write_bytes(data)
        if restore:
            goal = store.capture(reason="goal", force=True)["id"]
        (root / OLD).write_bytes(ORIGINAL[OLD])
        prior = inspect(root, ORIGINAL, pending=False)
        if not restore:
            queue = open_queue()
            run_id = prepared_queue(scheduler, queue, profile)

        def blocked(path, witness, expected):
            require(path.parent == root and path.name.startswith(PREFIX) and expected == hashes(ORIGINAL)[OLD])
            raise PermissionError("synthetic_cleanup_busy")

        row["stage"] = "commit"
        with patch.object(io, "_discard_windows", side_effect=blocked) as denied:
            if restore:
                receipt = store.restore(goal, [OLD], {OLD: hashes(ORIGINAL)[OLD]})
            elif interrupted:
                save = queue._save

                def lose_final_save(value):
                    if value["_mode"] == "integrated":
                        row["simulated_save_failure"] = True
                        raise OSError("synthetic_queue_loss")
                    return save(value)

                with patch.object(queue, "_save", side_effect=lose_final_save):
                    try:
                        approve(queue, run_id, selected, PROPOSAL)
                    except OSError as error:
                        require(str(error) == "applied_sync_pending")
                    else:
                        raise AssertionError("expected_interrupted_save")
                require(row.get("simulated_save_failure") is True)
                require(durable(queue, run_id)["_commit"] == selected)
            else:
                receipt = approve(queue, run_id, selected, PROPOSAL)
                require(receipt["run"]["integrated_files"] == selected)
                accounted(queue, run_id, selected)
            status = store.status()
            require(denied.call_count == 1 and status["pending_recovery"] is True and status["cleanup_pending"] is True)
            row["pending_after_commit"] = True
            published = inspect(root, wanted, pending=True)
            require(published["keep.txt"] == prior["keep.txt"])
            after, backup = store.history(2)
            require(after["reason"] == reason and backup["reason"] == "before-" + reason)
            require(store.manifest(after["id"]) == hashes(wanted) and store.manifest(backup["id"]) == hashes(ORIGINAL))
            require(store.content(hashes(ORIGINAL)[OLD]) == ORIGINAL[OLD])
            if not interrupted:
                require(receipt["cleanup_pending"] is True and receipt["snapshot"]["id"] == after["id"]
                        and receipt["backup"]["id"] == backup["id"])
                row["pending_receipt"] = True
            row["backup_intact"] = True

        row["stage"] = "reconcile"
        with patch.object(store, "apply_changes", side_effect=AssertionError("replay")) as merge, \
                patch.object(store._files, "write", side_effect=AssertionError("rewrite")) as write:
            if not restore:
                queue.shutdown()
                if interrupted:
                    # Older callers report an unresolved journal without differentiating
                    # post-commit cleanup. Do not consume approval in either case.
                    with patch.object(scheduler.Workspaces, "current", side_effect=ValueError("pending_recovery")) as read:
                        queue = open_queue()
                        require(read.called and durable(queue, run_id)["_commit"] == selected)
                        queue.shutdown()
                        row["generic_pending_preserved"] = True
                with patch.object(io, "_discard_windows", side_effect=blocked) as busy:
                    queue = open_queue()
                    if interrupted:
                        attempts = busy.call_count
                        require(attempts and queue.get(run_id)["status"] == "committing")
                        require(busy.call_count == attempts)
                        blocked_state = durable(queue, run_id)
                        require(blocked_state["_commit"] == selected and blocked_state["_applied"] == [])
                        require(blocked_state["_mode"] == "committing")
                        row["commit_preserved"] = True
                    else:
                        accounted(queue, run_id, selected)
                    require(store.status()["pending_recovery"] is True)
                    require(inspect(root, wanted, pending=True) == published)

            row["stage"] = "unlock"
            with patch.object(io, "_discard_windows", wraps=io._discard_windows) as cleanup:
                store.capture(reason="after-unlock")
                status = store.status()
                require(cleanup.call_count == 1 and status["pending_recovery"] is False and status["cleanup_pending"] is False)
                require(inspect(root, wanted, pending=False) == published)
                if not restore:
                    if interrupted:
                        with patch.object(store, "capture", side_effect=AssertionError("poll_capture")) as capture:
                            require(queue.get(run_id)["status"] == "integrated" and not capture.called)
                        require(durable(queue, run_id)["recovery"] == "matched")
                        row["poll_reconciled"] = True
                    accounted(queue, run_id, selected)
                    queue.shutdown()
                    queue = open_queue()
                    accounted(queue, run_id, selected)
                    row["durable_accounting"] = True
                store.capture(reason="second-check")
                require(cleanup.call_count == 1 and inspect(root, wanted, pending=False) == published)
            require(sum(s["reason"] == reason for s in store.history()) == 1)
            require(not merge.called and not write.called)
            row.update(cleanup_once=True, no_replay=True)

        if partial:
            row["stage"] = "finish_remaining"
            remaining = sorted([CHANGE, TEST])
            approve(queue, run_id, remaining, remaining)
            accounted(queue, run_id, PROPOSAL)
            require(inspect(root, FINAL, pending=False)["keep.txt"] == prior["keep.txt"])
            row["remaining_integrated"] = True
        require(store.status()["pending_recovery"] is False)


def controller_feedback(vault, io, row):
    """The existing offline controller fixture disables all providers and child processes."""
    from tests.test_service import ControllerTests
    from blackbox.messages import message

    ctl = ControllerTests()
    try:
        with patch.object(vault, "git_stamp", return_value={}), patch.object(vault, "git_status", return_value={}):
            ctl.setUp()
            initial = ctl.protect()
            key, prior = initial["id"], initial["latest"]["id"]
            ctl.call("pause", project=key)
            extra = ctl.root / "remove.txt"
            extra.write_bytes(b"remove me\n")
            [change] = ctl.call("diff", project=key, snapshot=prior)
            args = dict(project=key, snapshot=prior, confirmed=True,
                        paths=[extra.name], expected={extra.name: change["before"]})
            row["stage"] = "controller"
            with patch.object(io, "_discard_windows", side_effect=PermissionError("synthetic_busy")):
                reply = ctl.call("restore", **args)
                require(reply["cleanup_pending"] is True and not extra.exists())
                state = ctl.call("state")
                [project] = state["projects"]
                require(project["snapshots"] == initial["snapshots"] + 2)
                require(project["latest"]["id"] == reply["snapshot"]["id"])
                require(project["last_saved"] == reply["snapshot"]["at"])
                require(project["error"] == message("cleanup_pending", state["language"]))
                entries = ctl.call("history", project=key, saved=True)
                require([s["id"] for s in entries[:2]] == [reply["snapshot"]["id"], reply["backup"]["id"]])
                ctl.rejected("stale", "restore", **args)
                ctl.file.write_bytes(b"VALUE = 42\n")
                ctl.rejected("cleanup_pending", "capture", project=key)
                require(ctl.call("state")["projects"][0]["snapshots"] == project["snapshots"])
            saved = ctl.call("capture", project=key)
            [project] = ctl.call("state")["projects"]
            require(saved["id"] == project["latest"]["id"] and not project["error"])
            require(project["snapshots"] == initial["snapshots"] + 3 and not extra.exists())
            row["controller"] = dict(index_updated=True, committed_warning=True, later_save_refused=True,
                                     resumed_after_unlock=True, duplicate_rejected=True)
    finally:
        ctl.doCleanups()


def main():
    if (sys.platform != "win32" or not sys.flags.isolated or not sys.flags.no_site
            or not sys.dont_write_bytecode or sys.argv[1:] != ["--guest"]):
        return 2

    def offline(event, args):
        if event.startswith("socket.") or event in {"subprocess.Popen", "os.system", "os.exec", "os.spawn", "os.startfile"}:
            raise PermissionError("offline_fixture")

    sys.addaudithook(offline)
    sys.path.insert(0, str(SOURCE))
    from blackbox import scheduler, vault, vault_io
    for module in (scheduler, vault, vault_io):
        require(Path(module.__file__).resolve() == SOURCE / "blackbox" / (module.__name__.split(".")[-1] + ".py"))
    rows = []
    for case in CASES:
        row = {"case": case, "stage": "setup", "result": "FAIL"}
        rows.append(row)
        try:
            with tempfile.TemporaryDirectory(prefix="abx-accounting-") as folder:
                exercise(vault, vault_io, scheduler, Path(folder).resolve(strict=True), row)
            if case == "restore":
                controller_feedback(vault, vault_io, row)
            row.update(stage="complete", result="PASS")
        except Exception as exc:
            row["error_type"] = type(exc).__name__
            frame = exc.__traceback__
            while frame:
                if Path(frame.tb_frame.f_code.co_filename).name == Path(__file__).name:
                    row["line"] = frame.tb_lineno
                frame = frame.tb_next
    passed = sum(row["result"] == "PASS" for row in rows)
    okay = len(rows) == passed == len(CASES)
    print(json.dumps({"schema": "agent-blackbox.cleanup-accounting.v1", "platform": "win32",
                      "synthetic_only": True, "result": "PASS" if okay else "FAIL",
                      "checked": len(rows), "passed": passed, "cases": rows}, sort_keys=True))
    return 0 if okay else 1


if __name__ == "__main__":
    raise SystemExit(main())
