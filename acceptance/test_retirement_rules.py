"""Offline Windows guest regression checks for committed cleanup after policy edits.

    python -I -S -B acceptance/test_retirement_rules.py --guest

Each case owns an independent disposable project. Only the first cleanup
receives an injected sharing failure. The remaining operations use the real
Vault, journal, content checks and Windows file system. No script is run.
"""
from __future__ import annotations

from hashlib import sha256
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
from unittest.mock import patch


SOURCE = Path(__file__).resolve().parents[1]
CASES = ("comment_only", "unrelated_pattern", "exclude_then_release", "changed_sibling")
TARGET = "scripts/obsolete.cmd"
OLD = b"rem original\n"
DIRTY = b"rem modified\n"
NEW = b"rem unrelated replacement\n"
BASE = b"# synthetic policy\n*.unused\n"
UNRELATED = BASE + b"notes.txt\n"
PREFIX = ".agent-blackbox-write-"


def require(condition):
    if not condition:
        raise AssertionError("unexpected_retirement_state")


def entry(path):
    item = path.lstat()
    require(stat.S_ISREG(item.st_mode) and item.st_ino and item.st_nlink == 1
            and not item.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT and item.st_size < 1024)
    return (item.st_dev, item.st_ino, item.st_birthtime_ns, item.st_mtime_ns,
            item.st_mode, item.st_file_attributes, path.read_bytes())


def tree(root):
    return {path.relative_to(root).as_posix(): entry(path) for path in root.rglob("*") if path.is_file()}


def pending(store, expected):
    status = store.status()
    require(status["cleanup_pending"] is expected and status["pending_recovery"] is expected)


def refused(store, root):
    before, history = tree(root), store.history()
    try:
        store.capture()
    except ValueError as exc:
        require(str(exc) in {"cleanup_pending", "pending_recovery"})
    else:
        raise AssertionError("unproven_cleanup_allowed")
    pending(store, True)
    require(tree(root) == before and store.history() == history)


def exercise(vault, io, base, row):
    root, data = base / "project", base / "library"
    target, policy = root / TARGET, root / ".blackboxignore"
    target.parent.mkdir(parents=True)
    policy.write_bytes(BASE)
    notes = root / "notes.txt"
    notes.write_bytes(b"unchanged\n")
    target.write_bytes(OLD)
    store = vault.Vault(root, data)
    seed = store.capture(reason="initial", force=True)["id"]
    original, saved_notes = entry(target), entry(notes)
    key = sha256(OLD).hexdigest()
    require(store.manifest(seed)[TARGET] == key)

    row["stage"] = "commit"
    with patch.object(io, "_discard_windows", side_effect=PermissionError("synthetic_cleanup_busy")) as busy:
        receipt = store.apply_changes({TARGET: None}, {TARGET: key})
        require(busy.call_count == 1 and receipt.get("cleanup_pending") is True)
    pending(store, True)
    parked, = target.parent.glob(PREFIX + "*")
    require(busy.call_args.args[0] == parked and not target.exists())
    require(entry(parked)[:4] == original[:4] and parked.read_bytes() == OLD)
    backup = receipt["backup"]["id"]
    committed = receipt["snapshot"]["id"]

    def history_intact():
        require(store.manifest(seed) == store.manifest(backup))
        require(store.manifest(backup)[TARGET] == key and store.content(key) == OLD)
        require(TARGET not in store.manifest(committed))
        require(sum(s["reason"] == "merge" for s in store.history()) == 1)

    history_intact()
    row["pending_after_commit"] = True
    # This is a new user file at the old path. It is never a cleanup target.
    target.write_bytes(NEW)
    replacement = entry(target)
    row["stage"] = "change_policy"
    case = row["case"]
    policy.write_bytes(BASE + b"# comment only\n" if case == "comment_only" else UNRELATED)
    if case == "exclude_then_release":
        policy.write_bytes(UNRELATED + b"scripts/obsolete.cmd\n")
        with patch.object(io, "_discard_windows", wraps=io._discard_windows) as cleanup:
            refused(store, root)
            require(not cleanup.called)
        history_intact()
        row["exclusion_respected"] = True
        # Retain an unrelated rule so the policy hash cannot match the original.
        policy.write_bytes(UNRELATED)

    if case == "changed_sibling":
        row["stage"] = "dirty_bytes"
        saved = parked.stat()
        require(len(OLD) == len(DIRTY) and OLD != DIRTY)
        parked.write_bytes(DIRTY)
        os.utime(parked, ns=(saved.st_atime_ns, saved.st_mtime_ns))
        require(io.windows_proof(parked.stat()) == io.windows_proof(saved))
        refused(store, root)
        row["same_stamp_edit_preserved"] = True

        row["stage"] = "reused_name"
        outside = base / "saved-user-edit"
        parked.rename(outside)
        parked.write_bytes(OLD)
        os.utime(parked, ns=(saved.st_atime_ns, saved.st_mtime_ns))
        require(not os.path.samestat(parked.stat(), saved))
        refused(store, root)
        before = tree(root)
        reopened = vault.Vault(root, data)
        pending(reopened, True)
        require(tree(root) == before and outside.read_bytes() == DIRTY)
        row["replacement_preserved"] = True
    else:
        row["stage"] = "cleanup"
        expected = tree(root)
        expected.pop(parked.relative_to(root).as_posix())
        with patch.object(io, "_discard_windows", wraps=io._discard_windows) as cleanup:
            fresh = store.capture()
            require(fresh and cleanup.call_count == 1 and cleanup.call_args.args[0] == parked)
            pending(store, False)
            require(tree(root) == expected and not parked.exists())
            visible = store.manifest(fresh["id"])
            require(visible[TARGET] == sha256(NEW).hexdigest())
            require(("notes.txt" in visible) == (case == "comment_only"))
            require(store.capture() is None)
            reopened = vault.Vault(root, data)
            pending(reopened, False)
            require(reopened.capture() is None and cleanup.call_count == 1)
        row.update(cleanup_once=True, unchanged_capture_skipped=True)

    row["stage"] = "verify"
    require(entry(target) == replacement and entry(notes) == saved_notes)
    history_intact()
    require(reopened.content(key) == OLD and reopened.manifest(backup)[TARGET] == key)
    row.update(user_files_intact=True, backup_intact=True)


def main():
    if (sys.platform != "win32" or not sys.flags.isolated or not sys.flags.no_site
            or not sys.dont_write_bytecode or sys.argv[1:] != ["--guest"]):
        return 2

    def offline(event, args):
        if event.startswith("socket.") or event in {"subprocess.Popen", "os.system", "os.exec", "os.spawn", "os.startfile"}:
            raise PermissionError("offline_fixture")

    sys.addaudithook(offline)
    sys.path.insert(0, str(SOURCE))
    from blackbox import vault, vault_io
    for module in (vault, vault_io):
        require(Path(module.__file__).resolve() == SOURCE / "blackbox" / (module.__name__.split(".")[-1] + ".py"))
    rows = []
    with patch.object(vault, "git_stamp", return_value={}), patch.object(vault, "git_status", return_value={}):
        for case in CASES:
            row = {"case": case, "stage": "setup", "result": "FAIL"}
            rows.append(row)
            try:
                with tempfile.TemporaryDirectory(prefix="abx-retire-rules-") as home:
                    exercise(vault, vault_io, Path(home).resolve(strict=True), row)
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
    print(json.dumps({"schema": "agent-blackbox.retirement-rules.v1", "platform": "win32",
                      "synthetic_only": True, "result": "PASS" if okay else "FAIL",
                      "checked": len(rows), "passed": passed, "cases": rows}, sort_keys=True))
    return 0 if okay else 1


if __name__ == "__main__":
    raise SystemExit(main())
