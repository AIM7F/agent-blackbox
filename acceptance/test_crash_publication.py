"""Guest-only source test. Run explicitly in an isolated, disposable test VM.

    python -I -S -B acceptance/test_crash_publication.py --guest

No test discovery side effects. Only the synthetic child started by this
fixture is interrupted. The caller controls VM isolation. Nothing accepts
a project, library, command, output file or numerical process ID as input.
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
import stat
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch


SCRIPT = Path(__file__).resolve()
SOURCE = SCRIPT.parents[1]
FIRST, FOCUS, LAST = "a.py", "group/m.py", "z.py"
KEEP = "group/keep.py"
PREFIX = ".agent-blackbox-write-"
POINTS = (
    ("before_prepared", ("replace", "add")),
    ("before_published", ("delete", "replace", "add")),
    ("after_published", ("delete", "replace", "add")),
)


def require(condition):
    if not condition:
        raise ValueError("Unexpected fixture state.")


def local_module():
    sys.path.insert(0, str(SOURCE))
    from blackbox import vault
    require(Path(vault.__file__).resolve() == SOURCE / "blackbox/vault.py")
    # Keep evidence entirely synthetic, independent of installed Git or its configuration.
    vault.git_stamp = lambda *_: {}
    vault.git_status = lambda *_: {}
    return vault


def sample(action):
    before = {FIRST: b"a = 11\n", LAST: b"z = 33\n", KEEP: b"keep = True\n"}
    target = {FIRST: b"a = 1\n", LAST: b"z = 3\n", KEEP: before[KEEP]}
    if action != "add":
        before[FOCUS] = b"m = 22\n"
    if action != "delete":
        target[FOCUS] = b"m = 2\n"
    return before, target


def hashes(files):
    return {path: sha256(raw).hexdigest() for path, raw in files.items()}


def tree(root):
    """Read every file, including names excluded from ordinary vault scans."""
    files, directories = {}, set()
    for path in root.rglob("*"):
        info = path.lstat()
        require(not stat.S_ISLNK(info.st_mode) and not getattr(info, "st_file_attributes", 0) & 0x400)
        rel = path.relative_to(root).as_posix()
        if stat.S_ISDIR(info.st_mode):
            directories.add(rel)
        else:
            require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= 65536)
            files[rel] = path.read_bytes()
    return files, directories


def staged(files):
    return sum(Path(name).name.startswith(PREFIX) for name in files)


def child_main():
    # Only a one-use pipe challenge from the parent unlocks the new fixture.
    base = Path.cwd()
    require(base.name.startswith("abx-publication-") and base.resolve() == base)
    challenge, point, action, snapshot = sys.stdin.buffer.readline(200).decode("ascii").strip().split()
    require(len(challenge) == 64 and (base / "owner").read_bytes() == bytes.fromhex(challenge))
    require(action in dict(POINTS)[point])
    root, data = base / "project", base / "library"
    require(root.resolve(strict=True) == root and data.resolve(strict=True) == data)
    before, target = sample(action)
    require(tree(root) == (before, {"group"}))
    module = local_module()
    store = module.Vault(root, data)
    require(store.manifest(snapshot) == hashes(target))
    expected = {path: hashes(before).get(path) for path in (FIRST, FOCUS, LAST)}
    require({item["path"]: item["before"] for item in store.diff(snapshot)} == expected)
    observe = module._Publication.observe

    def hold(step, event, *args, **kwargs):
        if step.op["path"] != FOCUS or event != point.partition("_")[2]:
            return observe(step, event, *args, **kwargs)
        if point == "after_published":
            observe(step, event, *args, **kwargs)
        # Freeze before delegating, or immediately after the committed receipt.
        # No sleeps estimate when the rename happened. The parent must stop us.
        require(not step.db.in_transaction)
        # Prove the backup is already durable using a separate reader while the
        # child is alive. After interruption, Vault must be the FIRST opener.
        backup = bytes.fromhex(journal(data))
        require(len(backup) == 16)
        if point == "after_published":
            row = step.db.execute("SELECT value FROM metadata WHERE key=?", (step.key,)).fetchone()
            require(row and json.loads(row[0])[1]["state"] == "published")
        with (base / "ready").open("xb") as marker:
            marker.write(sha256(bytes.fromhex(challenge)).digest() + backup)
        sys.stdin.buffer.read(1)
        os._exit(71)  # The controller disappeared. Never continue the restore.

    with patch.object(module._Publication, "observe", hold):
        store.restore(snapshot, list(expected), expected)
    return 72  # The expected hook was never reached.


def interrupt(base, point, action, snapshot):
    challenge = secrets.token_bytes(32)
    (base / "owner").write_bytes(challenge)
    ready = base / "ready"
    env = {k: str(base) for k in ("HOME", "USERPROFILE", "TEMP", "TMP", "TMPDIR")}
    env["PATH"] = str(base / "empty-bin")
    if os.name == "nt":
        env["WINDIR"] = env["SYSTEMROOT"] = os.environ["SYSTEMROOT"]
    argv = [sys.executable, "-I", "-S", "-B", str(SCRIPT), "--owned-child"]
    with subprocess.Popen(argv, cwd=base, env=env, close_fds=True, shell=False, stdin=subprocess.PIPE,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as proc:
        try:
            proc.stdin.write(f"{challenge.hex()} {point} {action} {snapshot}\n".encode("ascii"))
            proc.stdin.flush()
            deadline = time.monotonic() + 25
            while True:
                require(proc.poll() is None and time.monotonic() < deadline)
                marker = ready.read_bytes() if ready.exists() else b""
                if len(marker) == 48 and marker[:32] == sha256(challenge).digest():
                    break
                time.sleep(0.01)
            require(proc.poll() is None)
            proc.kill()
            require(proc.wait(timeout=10) == (1 if os.name == "nt" else -signal.SIGKILL))
            return marker[32:].hex()
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=10)


def journal(data):
    """Read committed evidence separately, without instantiating the recovery engine."""
    uri = (data / "vault.sqlite3").as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=5)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        require(db.execute("PRAGMA quick_check").fetchall() == [("ok",)])
        row = db.execute("SELECT journal FROM recovery WHERE singleton=1").fetchone()
        if not row:
            return None
        record = json.loads(row[0])
        require([op["path"] for op in record["items"]] == [FIRST, FOCUS, LAST])
        return record["backup"]


def check_case(module, base, point, action, result):
    root, data = base / "project", base / "library"
    root.mkdir()
    (root / "group").mkdir()
    (base / "empty-bin").mkdir()
    before, target = sample(action)
    for path, raw in target.items():
        (root / path).write_bytes(raw)
    store = module.Vault(root, data)
    saved = store.capture("target", force=True)
    for path in target.keys() - before.keys():
        (root / path).unlink()
    for path, raw in before.items():
        (root / path).write_bytes(raw)
    current = store.capture("reviewed", force=True)
    require(store.manifest(current["id"]) == hashes(before))
    result["stage"] = "interrupt"
    backup = interrupt(base, point, action, saved["id"])
    result.update(killed_owned_child=True, stage="check_cut")
    files, folders = tree(root)
    result["temporary_at_cut"] = staged(files)
    middle = dict(before)
    middle[FIRST] = target[FIRST]
    if point != "before_prepared":
        if action == "delete":
            del middle[FOCUS]
        else:
            middle[FOCUS] = target[FOCUS]
    # This point must be strictly between two real changes, not an early
    # startup interruption or an already committed final state.
    require({p: raw for p, raw in files.items() if not Path(p).name.startswith(PREFIX)} == middle)
    require(folders == {"group"})
    require(backup and backup not in (saved["id"], current["id"]))

    for stage in ("reopen", "second_open"):
        result["stage"] = stage
        reopened = module.Vault(root, data)
        status = reopened.status()
        actual, directories = tree(root)
        history = reopened.history()
        expected_history = [backup, current["id"], saved["id"]]
        intact = ([item["id"] for item in history] == expected_history
                  and history[0]["reason"] == "before-restore"
                  and reopened.manifest(backup) == hashes(before)
                  and reopened.manifest(saved["id"]) == hashes(target)
                  and all(reopened.content(sha256(body).hexdigest()) == body for body in before.values()))
        result[stage] = {
            "all_before": actual == before and directories == {"group"},
            "changed_or_missing": sum(actual.get(p) != raw for p, raw in before.items()),
            "unexpected_files": len(actual.keys() - before.keys()),
            "temporary_files": staged(actual), "pending": status["pending_recovery"],
            "journal_present": journal(data) is not None, "history_and_backup_intact": intact,
        }
    result["stage"] = "verify"
    for stage in ("reopen", "second_open"):
        outcome = result[stage]
        require(outcome["all_before"] and outcome["history_and_backup_intact"]
                and not outcome["pending"] and not outcome["journal_present"]
                and not outcome["temporary_files"])
    result.update(stage="complete", result="PASS")


def main():
    if (not sys.flags.isolated or not sys.flags.no_site or not sys.dont_write_bytecode
            or sys.argv[1:] not in (["--guest"], ["--owned-child"])):
        return 2
    if sys.argv[1:] == ["--owned-child"]:
        return child_main()
    module = local_module()
    rows = []
    for point, actions in POINTS:
        for action in actions:
            row = {"point": point, "action": action, "stage": "setup", "result": "FAIL"}
            rows.append(row)
            try:
                with tempfile.TemporaryDirectory(prefix="abx-publication-") as tmp:
                    check_case(module, Path(tmp).resolve(strict=True), point, action, row)
            except Exception as exc:
                row.update(result="FAIL", error_type=type(exc).__name__)
    passed = sum(row["result"] == "PASS" for row in rows)
    success = len(rows) == passed == 8
    print(json.dumps({"schema": "agent-blackbox.crash-publication.v1", "platform": sys.platform,
                      "result": "PASS" if success else "FAIL", "passed": passed,
                      "checked": len(rows), "cases": rows}, sort_keys=True))
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
