"""Two real interruptions per case, only in a disposable guest.

    python -I -S -B acceptance/test_crash_undo.py --guest

The first stop uses the original publication fixture's handshake. A second
owned process stops on a specified side of a real callback or undo_removal. No
project, library, output path, command or process ID is accepted from the CLI.
"""
from __future__ import annotations

from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import secrets
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch


SCRIPT = Path(__file__).resolve()
ACTIONS = ("replace", "add")  # Deletion retains the original for undo_removal.
POINTS = ("before_prepared", "after_prepared", "before_published", "after_published")
REMOVAL_POINTS = ("before_undo_removal", "after_undo_removal")


def _fixture():
    sys.path.insert(0, str(SCRIPT.parent))
    import test_crash_publication as fixture
    if Path(fixture.__file__).resolve() != SCRIPT.with_name("test_crash_publication.py"):
        raise ValueError("Unexpected fixture module.")
    return fixture


def _middle(f, before, target, *, focus_undone):
    # Undo runs in reverse order. FIRST must still have its published
    # value and LAST must never have changed at either interruption.
    expected = {**before, f.FIRST: target[f.FIRST]}
    if not focus_undone:
        if f.FOCUS in target:
            expected[f.FOCUS] = target[f.FOCUS]
        else:
            del expected[f.FOCUS]
    return expected


def _check_cut(f, root, expected):
    files, folders = f.tree(root)
    f.require(folders == {"group"})
    f.require({k: v for k, v in files.items() if not Path(k).name.startswith(f.PREFIX)} == expected)
    return f.staged(files)


def _published_pair(f, module, db):
    f.require(not db.in_transaction)
    log = json.loads(db.execute("SELECT journal FROM recovery WHERE singleton=1").fetchone()[0])
    f.require([op["path"] for op in log["items"]] == [f.FIRST, f.FOCUS, f.LAST])
    for item in log["items"][:2]:
        key = module._Publication.PREFIX + item["nonce"]
        receipt = db.execute("SELECT value FROM metadata WHERE key=?", (key,)).fetchone()
        f.require(receipt and json.loads(receipt[0])[1]["state"] == "published")
    return log


def _undo_child(f):
    base = Path.cwd()
    f.require(base.name.startswith("abx-publication-") and base.resolve() == base)
    nonce, point, action, backup = sys.stdin.buffer.readline(200).decode("ascii").strip().split()
    f.require(len(nonce) == 64 and (base / "undo-owner").read_bytes() == bytes.fromhex(nonce))
    f.require(len(bytes.fromhex(backup)) == 16 and (
        (point in POINTS and action in ACTIONS) or (point in REMOVAL_POINTS and action == "delete")))
    root, data = base / "project", base / "library"
    f.require(root.resolve(strict=True) == root and data.resolve(strict=True) == data)
    before, target = f.sample(action)
    _check_cut(f, root, _middle(f, before, target, focus_undone=False))
    module = f.local_module()
    edge, event_name = point.split("_", 1)

    def stop():
        f.require(f.journal(data) == backup)
        with (base / "undo-ready").open("xb") as marker:
            marker.write(sha256(bytes.fromhex(nonce)).digest())
        sys.stdin.buffer.read(1)
        os._exit(71)  # Controller disappeared. Never resume the viewed mutation.

    def hold(step, event, *args, **kwargs):
        if step.op["path"] != f.FOCUS or event != event_name:
            return original(step, event, *args, **kwargs)
        if edge == "after":
            original(step, event, *args, **kwargs)
        _published_pair(f, module, step.db)
        stop()

    def hold_removal(files, relative, name, *args, **kwargs):
        if relative != f.FOCUS:
            return original(files, relative, name, *args, **kwargs)
        parked = (root / relative).with_name(f.PREFIX + name)
        f.require(parked.read_bytes() == before[f.FOCUS] and not (root / relative).exists())
        initial = parked.lstat()
        if edge == "after":
            original(files, relative, name, *args, **kwargs)
            f.require(not parked.exists() and os.path.samestat(initial, (root / relative).lstat()))
        with closing(sqlite3.connect((data / "vault.sqlite3").as_uri() + "?mode=ro", uri=True)) as db:
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            log = _published_pair(f, module, db)
            f.require(log["items"][1]["nonce"] == name)
        stop()

    # The real constructor is the first SQLite opener after the first stop.
    if point in REMOVAL_POINTS:
        original = module.ProjectFiles.undo_removal
        barrier = patch.object(module.ProjectFiles, "undo_removal", hold_removal)
    else:
        original = module._Publication._undo_check
        barrier = patch.object(module._Publication, "_undo_check", hold)
    with barrier:
        module.Vault(root, data)
    return 72  # Did not reach the expected undo barrier.


def _interrupt_undo(f, base, point, action, backup):
    nonce = secrets.token_bytes(32)
    (base / "undo-owner").write_bytes(nonce)
    marker = base / "undo-ready"
    env = {key: str(base) for key in ("HOME", "USERPROFILE", "TEMP", "TMP", "TMPDIR")}
    env["PATH"] = str(base / "empty-bin")
    if os.name == "nt":
        env["WINDIR"] = env["SYSTEMROOT"] = os.environ["SYSTEMROOT"]
    argv = [sys.executable, "-I", "-S", "-B", str(SCRIPT), "--owned-undo"]
    with subprocess.Popen(argv, cwd=base, env=env, close_fds=True, shell=False, stdin=subprocess.PIPE,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as child:
        try:
            child.stdin.write(f"{nonce.hex()} {point} {action} {backup}\n".encode("ascii"))
            child.stdin.flush()
            deadline = time.monotonic() + 25
            while True:
                f.require(child.poll() is None and time.monotonic() < deadline)
                if marker.exists() and marker.read_bytes() == sha256(nonce).digest():
                    break
                time.sleep(0.01)
            f.require(child.poll() is None)
            child.kill()
            f.require(child.wait(timeout=10) == (1 if os.name == "nt" else -signal.SIGKILL))
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=10)


def _library_files(data):
    # SQLite sidecars can appear and disappear between readers.
    return {path.relative_to(data).as_posix() for path in data.rglob("*") if path.is_file()
            and path.name not in {"vault.sqlite3-shm", "vault.sqlite3-wal"}}


def _case(f, module, base, point, action, row):
    root, data = base / "project", base / "library"
    root.mkdir()
    (root / "group").mkdir()
    (base / "empty-bin").mkdir()
    before, target = f.sample(action)
    for path, raw in target.items():
        (root / path).write_bytes(raw)
    store = module.Vault(root, data)
    saved = store.capture("target", force=True)
    for path in target.keys() - before.keys():
        (root / path).unlink()
    for path, raw in before.items():
        (root / path).write_bytes(raw)
    reviewed = store.capture("reviewed", force=True)
    f.require(store.manifest(reviewed["id"]) == f.hashes(before))
    regular = _library_files(data)
    original = (root / f.FOCUS).lstat() if action == "delete" else None

    row["stage"] = "interrupt_publication"
    backup = f.interrupt(base, "after_published", action, saved["id"])
    row.update(publication_killed=True, stage="publication_cut")
    f.require(backup and backup not in (reviewed["id"], saved["id"]))
    row["temporary_at_publication"] = _check_cut(f, root, _middle(f, before, target, focus_undone=False))
    if original is not None:
        # A byte-identical substitute must not pass as the parked original.
        f.require(row["temporary_at_publication"] == 1)
        parked, = (root / f.FOCUS).parent.glob(f.PREFIX + "*")
        f.require(os.path.samestat(original, parked.lstat()) and parked.read_bytes() == before[f.FOCUS])
    row["stage"] = "interrupt_undo"
    _interrupt_undo(f, base, point, action, backup)
    row.update(undo_killed=True, stage="undo_cut")
    # Both sides of prepared precede the filesystem change. Both sides
    # of published follow it, even if no undo receipt has been committed.
    undone = point.endswith("_published") or point == "after_undo_removal"
    expected = _middle(f, before, target, focus_undone=undone)
    row["temporary_at_undo"] = _check_cut(f, root, expected)
    if original is not None:
        f.require(row["temporary_at_undo"] == int(not undone))
        current = (root / f.FOCUS) if undone else parked
        f.require(os.path.samestat(original, current.lstat()) and current.read_bytes() == before[f.FOCUS])

    for stage in ("reopen", "second_open"):
        row["stage"] = stage
        # No test-side database access before real crash recovery.
        reopened = module.Vault(root, data)
        status = reopened.status()
        files, directories = f.tree(root)
        history = reopened.history()
        intact = ([item["id"] for item in history] == [backup, reviewed["id"], saved["id"]]
                  and history[0]["reason"] == "before-restore"
                  and reopened.manifest(backup) == reopened.manifest(reviewed["id"]) == f.hashes(before)
                  and reopened.manifest(saved["id"]) == f.hashes(target)
                  and all(reopened.content(sha256(raw).hexdigest()) == raw
                          for raw in (*before.values(), *target.values())))
        row[stage] = {
            "all_before": files == before and directories == {"group"},
            "changed_or_missing": sum(files.get(path) != raw for path, raw in before.items()),
            "unexpected_files": len(files.keys() - before.keys()),
            "temporary_files": f.staged(files), "pending": status["pending_recovery"],
            "journal_present": f.journal(data) is not None, "history_and_backup_intact": intact,
            "unexpected_library_files": len(_library_files(data) - regular),
            "original_identity": None if original is None else (
                f.FOCUS in files and os.path.samestat(original, (root / f.FOCUS).lstat())),
        }
    row["stage"] = "verify"
    for stage in ("reopen", "second_open"):
        result = row[stage]
        f.require(result["all_before"] and result["history_and_backup_intact"]
                  and not result["pending"] and not result["journal_present"]
                  and not result["temporary_files"] and not result["unexpected_library_files"]
                  and (original is None or result["original_identity"] is True))
    row.update(stage="complete", result="PASS")


def main():
    if (not sys.flags.isolated or not sys.flags.no_site or not sys.dont_write_bytecode
            or sys.argv[1:] not in (["--guest"], ["--owned-undo"])):
        return 2
    fixture = _fixture()
    if sys.argv[1:] == ["--owned-undo"]:
        return _undo_child(fixture)
    module = fixture.local_module()
    rows = []
    for point in (*POINTS, *REMOVAL_POINTS):
        for action in (ACTIONS if point in POINTS else ("delete",)):
            row = {"point": point, "action": action, "stage": "setup", "result": "FAIL",
                   "publication_point": "after_published", "publication_killed": False, "undo_killed": False,
                   "undo_hook": "undo_removal" if point in REMOVAL_POINTS else "_undo_check",
                   "temporary_at_publication": None, "temporary_at_undo": None,
                   "reopen": None, "second_open": None}
            rows.append(row)
            try:
                with tempfile.TemporaryDirectory(prefix="abx-publication-") as tmp:
                    _case(fixture, module, Path(tmp).resolve(strict=True), point, action, row)
            except Exception as exc:
                row.update(result="FAIL", error_type=type(exc).__name__)
    passed = sum(row["result"] == "PASS" for row in rows)
    success = len(rows) == passed == 10
    print(json.dumps({"schema": "agent-blackbox.crash-undo.v1", "platform": sys.platform,
                      "result": "PASS" if success else "FAIL", "passed": passed,
                      "checked": len(rows), "cases": rows}, sort_keys=True))
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
