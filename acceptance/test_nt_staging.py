"""Opt-in Windows Sandbox regression checks for the NT file publication path.

    python -I -B -S acceptance/test_nt_staging.py --guest

Each case owns a new temporary project and library. Script-like names test
Windows' extension-derived mode bits only. No fixture is imported or executed.
"""
from __future__ import annotations

from contextlib import closing, contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import stat
import sys
import tempfile
from unittest.mock import patch


SOURCE = Path(__file__).resolve().parents[1]
EXTENSIONS = ("cmd", "bat", "com", "txt", "py")
NATIVE = ("add", "replace", "delete")
CASES = NATIVE + ("abort_add", "delete_then_reserve_failure", "disposition_lost", "disposition_unsupported")
ORIGINAL, UPDATED = b"# synthetic fixture 01\n", b"# synthetic fixture 02\n"
SENTINEL = "keep.txt"
PREFIX = ".agent-blackbox-write-"


def require(value):
    if not value:
        raise ValueError("Unexpected NT staging fixture state.")


def hashes(files):
    return {name: sha256(raw).hexdigest() for name, raw in files.items()}


def entry(path):
    item = path.lstat()
    require(stat.S_ISREG(item.st_mode) and item.st_ino and item.st_nlink == 1
            and not (item.st_file_attributes & 0x400) and item.st_size < 1024)
    # The same NTFS entry can gain or lose an executable bit just by renaming.
    return item.st_dev, item.st_ino, item.st_birthtime_ns, item.st_mtime_ns, path.read_bytes()


def files(root):
    return {item.name: entry(item) for item in root.iterdir()}


def check_store(store, root, original, wanted, seed, operation):
    actual = files(root)
    status = store.status()
    history = store.history()
    successful = operation in NATIVE
    reasons = (["merge"] if successful else []) + ["before-merge", "baseline"]
    prior_bytes = {n: v[-1] for n, v in original.items()}
    backup_intact = (
        [item["reason"] for item in history] == reasons
        and history[-1]["id"] == seed and history[-2]["id"] != seed
        and store.manifest(history[-2]["id"]) == store.manifest(seed) == hashes(prior_bytes)
        and all(store.content(sha256(b).hexdigest()) == b for b in prior_bytes.values())
    )
    return {
        "exact_tree": {n: v[-1] for n, v in actual.items()} == wanted,
        "unmodified_entries": all(actual.get(n) == obj for n, obj in original.items()
                                  if not successful or n == SENTINEL),
        "temporary_files": sum(n.startswith(PREFIX) for n in actual),
        "pending": status["pending_recovery"],
        "backup_intact": backup_intact,
        "latest_matches": bool(history) and store.manifest(history[0]["id"]) == hashes(wanted),
    }


@contextmanager
def disposition_fault(io, root, operation, evidence):
    """Keep the real delete-on-close file. Intercept only its flag-8 call.

    The override exists on a private WinDLL wrapper during reservation only.
    Other kernel operations, including handle closure, use the real Windows API.
    """
    import ctypes
    from ctypes import wintypes

    load, reserve = ctypes.WinDLL, io._reserve_windows
    evidence.update(disposition_calls=0, missing_after_close=False)

    def kernel(name, *args, **kwargs):
        dll = load(name, *args, **kwargs)
        if str(name).lower() != "kernel32.dll":
            return dll
        native = dll.SetFileInformationByHandle

        def intercept(handle, kind, buffer, size):
            if kind == 21 and size == ctypes.sizeof(wintypes.DWORD):
                flags = ctypes.cast(buffer, ctypes.POINTER(wintypes.DWORD))[0]
                if flags == 0x08:
                    evidence["disposition_calls"] += 1
                    if operation == "disposition_lost":
                        return 1  # False success. Leave the actual delete-on-close bit set.
                    ctypes.set_last_error(50)  # ERROR_NOT_SUPPORTED
                    return 0
            native.argtypes = intercept.argtypes
            return native(handle, kind, buffer, size)

        dll.SetFileInformationByHandle = intercept
        return dll

    def observe(temp, *args, **kwargs):
        require(temp.parent == root and temp.name.startswith(PREFIX))
        with patch.object(ctypes, "WinDLL", kernel):
            try:
                return reserve(temp, *args, **kwargs)
            finally:
                try:
                    temp.lstat()
                except FileNotFoundError:
                    evidence["missing_after_close"] = True

    with patch.object(io, "_reserve_windows", observe):
        yield


@contextmanager
def inject(vault, io, subject, original, operation, evidence):
    if operation == "abort_add":
        check = vault._Publication.verify
        evidence.update(verify_calls=0, forced_errors=0, added_before_error=False)

        def fail_once(step, *args, **kwargs):
            evidence["verify_calls"] += 1
            result = check(step, *args, **kwargs)
            if evidence["verify_calls"] == 1:
                evidence["added_before_error"] = entry(subject)[-1] == UPDATED
                evidence["forced_errors"] += 1
                raise OSError("Synthetic post-publication failure.")
            return result

        with patch.object(vault._Publication, "verify", fail_once):
            yield
    elif operation == "delete_then_reserve_failure":
        evidence.update(reserve_calls=0, original_name_absent=False, original_parked=False)

        def always_fail(*args, **kwargs):
            evidence["reserve_calls"] += 1
            if evidence["reserve_calls"] == 1:
                snapshot = files(subject.parent)
                evidence["original_name_absent"] = subject.name not in snapshot
                evidence["original_parked"] = any(
                    name.startswith(PREFIX) and info == original[subject.name] for name, info in snapshot.items()
                )
            raise OSError("Synthetic persistent staging failure.")

        with patch.object(io, "_reserve_windows", always_fail):
            yield
    elif operation.startswith("disposition_"):
        with disposition_fault(io, subject.parent, operation, evidence):
            yield
    else:
        yield


def clean_deletion(store, root, data, committed, *, excluded=()):
    """Check the committed view before a poll can hide an obsolete omission."""
    history = store.history()
    require(history[0] == committed and store.status()["pending_recovery"] is False)
    require(type(committed["skipped"]) is int and committed["skipped"] == len(excluded))
    require(committed["skipped_reasons"] == ({"excluded": 1, "opaque": 1} if excluded else {}))
    # These flat fixture names are already lowercase ASCII. Compare exact
    # coverage so a staging name cannot silently replace a genuine omission.
    expected = sorted(sha256(name.encode("ascii")).hexdigest() for name in excluded)
    uri = (data / "vault.sqlite3").as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        omitted, = db.execute(
            "SELECT omitted FROM coverage WHERE start <= (SELECT seq FROM snapshots WHERE id=?) "
            "ORDER BY start DESC LIMIT 1", (committed["id"],)
        ).fetchone()
        require(json.loads(omitted) == expected)
    require(store.directories(committed["id"]) == [])
    visible = files(root)
    require(store.capture() is None)
    require(store.history() == history and files(root) == visible)


def exercise(vault, io, base, row):
    operation, suffix = row["case"], row["extension"]
    root, data = base / "project", base / "library"
    root.mkdir()
    subject = root / ("a." + suffix)
    (root / SENTINEL).write_bytes(b"# untouched\n")
    if operation not in ("add", "abort_add"):
        subject.write_bytes(ORIGINAL)
    initial = files(root)
    before = {name: info[-1] for name, info in initial.items()}
    store = vault.Vault(root, data)
    seed = store.capture("baseline", force=True)["id"]
    require(store.manifest(seed) == hashes(before))
    changes = {subject.name: None if operation in ("delete", "delete_then_reserve_failure") else UPDATED}
    if operation == "delete_then_reserve_failure":
        changes["z.txt"] = UPDATED
    expected = {name: hashes(before).get(name) for name in changes}
    wanted = dict(before)
    if operation == "delete":
        del wanted[subject.name]
    elif operation in ("add", "replace"):
        wanted[subject.name] = UPDATED
    row.update(stage="apply", probe={}, accepted=False)
    probe = row["probe"]
    with inject(vault, io, subject, initial, operation, probe):
        try:
            receipt = store.apply_changes(changes, expected)
        except (OSError, ValueError) as exc:
            row["operation_error"] = type(exc).__name__
            row["reported_pending"] = str(exc) == "pending_recovery"
        else:
            row.update(accepted=True, applied_files=receipt["restored"])
        # A later successful retry must not conceal loss during the original failure.
        row["stage"] = "immediate"
        row["immediate"] = check_store(store, root, initial, wanted, seed, operation)
    row["stage"] = "reopen"
    reopened = vault.Vault(root, data)
    row["reopen"] = check_store(reopened, root, initial, wanted, seed, operation)
    row["stage"] = "verify"
    if operation in NATIVE:
        require(row["accepted"] and type(row["applied_files"]) is int and row["applied_files"] == 1)
    else:
        require(not row["accepted"] and row["reported_pending"] is False)
        if operation == "abort_add":
            require(probe["added_before_error"] and probe["forced_errors"] == 1)
        elif operation == "delete_then_reserve_failure":
            require(probe["reserve_calls"] >= 1 and probe["original_name_absent"] and probe["original_parked"])
        else:
            require(probe["disposition_calls"] >= 1 and probe["missing_after_close"])
    for key in ("immediate", "reopen"):
        result = row[key]
        require(result["exact_tree"] and result["unmodified_entries"] and result["temporary_files"] == 0
                and result["pending"] is False and result["backup_intact"] and result["latest_matches"])
    if operation == "delete":
        clean_deletion(reopened, root, data, receipt["snapshot"])
        if suffix == "txt":
            # Also exercise restore with an unrelated staging-lookalike and
            # another excluded file. Neither was created by the transaction.
            excluded = (PREFIX + "a" * 32, "unrelated.log")
            for name in excluded:
                with (root / name).open("xb") as stream:
                    stream.write(b"# excluded fixture\n")
            preserved = files(root)
            target = reopened.capture("with-exclusions", force=True)
            require(reopened.manifest(target["id"]) == hashes(wanted))
            with subject.open("xb") as stream:
                stream.write(ORIGINAL)
            reopened.capture("reviewed", force=True)
            result = reopened.restore(target["id"], [subject.name], {subject.name: sha256(ORIGINAL).hexdigest()})
            require(result["restored"] == 1 and files(root) == preserved)
            again = vault.Vault(root, data)
            require(files(root) == preserved and again.manifest(result["snapshot"]["id"]) == hashes(wanted))
            clean_deletion(again, root, data, result["snapshot"], excluded=excluded)
    row.update(stage="complete", result="PASS")


def readonly_delete(vault, base, row, watch):
    """A read-only deletion must fail during planning, before backup or parking."""
    root, data = base / "project", base / "library"
    root.mkdir()
    subject = root / ("a." + row["extension"])
    subject.write_bytes(ORIGINAL)
    (root / SENTINEL).write_bytes(b"# untouched\n")
    identity = entry(subject)[:3]
    try:
        subject.chmod(stat.S_IREAD)
        observed = subject.lstat()
        require(observed.st_file_attributes & stat.FILE_ATTRIBUTE_READONLY and not observed.st_mode & stat.S_IWRITE)
        initial = files(root)
        require(initial[subject.name][:3] == identity)
        manifest = hashes({name: info[-1] for name, info in initial.items()})
        store = vault.Vault(root, data)
        seed = store.capture("baseline", force=True)["id"]
        history = store.history()
        require(len(history) == 1 and history[0]["id"] == seed and store.manifest(seed) == manifest)
        row.update(stage="apply", accepted=False, readonly_refusal=False)
        watch.update(prefix=os.path.normcase(str(root)) + os.sep, mutations=0)
        try:
            store.apply_changes({subject.name: None}, {subject.name: manifest[subject.name]})
        except (OSError, ValueError) as exc:
            row["operation_error"] = type(exc).__name__
            row["readonly_refusal"] = (isinstance(exc, PermissionError)
                                       and str(exc) == "This file is read-only. No changes were applied.")
        else:
            row["accepted"] = True
        for phase in ("immediate", "reopen"):
            row["stage"] = phase
            if phase == "reopen":
                store = vault.Vault(root, data)
            actual = files(root)
            info = subject.lstat() if subject.name in actual else None
            row[phase] = {
                "exact_tree": actual == initial,
                "same_attributes": info is not None and info.st_file_attributes == observed.st_file_attributes
                    and info.st_mode == observed.st_mode,
                "temporary_files": sum(n.startswith(PREFIX) for n in actual),
                "pending": store.status()["pending_recovery"],
                "unchanged_history": store.history() == history and store.manifest(seed) == manifest
                    and store.content(manifest[subject.name]) == ORIGINAL,
            }
        row["stage"] = "verify"
        require(not row["accepted"] and row["readonly_refusal"] and watch["mutations"] == 0)
        for phase in ("immediate", "reopen"):
            outcome = row[phase]
            require(outcome["exact_tree"] and outcome["same_attributes"] and outcome["unchanged_history"]
                    and not outcome["temporary_files"] and outcome["pending"] is False)
    finally:
        row["project_mutation_attempts"] = watch.get("mutations")
        watch.clear()
        # Restore write permission only on our own original entry, even if a
        # regression moved that entry to a temporary name.
        for item in root.iterdir():
            info = item.lstat()
            if (stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and not (info.st_file_attributes & 0x400)
                    and (info.st_dev, info.st_ino, info.st_birthtime_ns) == identity):
                item.chmod(stat.S_IREAD | stat.S_IWRITE)
    row.update(stage="complete", result="PASS")


def main():
    if (os.name != "nt" or not sys.flags.isolated or not sys.flags.no_site
            or not sys.dont_write_bytecode or sys.argv[1:] != ["--guest"]):
        return 2

    watch = {}

    def disallow_launch(event, args):
        if event in {"subprocess.Popen", "os.system", "os.exec", "os.spawn", "os.startfile"}:
            raise RuntimeError("No process launches permitted in this fixture.")
        if not watch:
            return
        if event == "open":
            if not args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND):
                return
        elif event not in {"os.rename", "os.remove", "os.chmod", "os.truncate", "os.link", "os.utime"}:
            return
        paths = args[:2] if event in {"os.rename", "os.link"} else args[:1]
        if any(isinstance(p, (bytes, str)) and os.path.normcase(os.fsdecode(p)).startswith(watch["prefix"])
               for p in paths):
            watch["mutations"] += 1

    sys.addaudithook(disallow_launch)
    sys.path.insert(0, str(SOURCE))
    from blackbox import vault, vault_io
    require(Path(vault.__file__).resolve() == SOURCE / "blackbox/vault.py")
    require(Path(vault_io.__file__).resolve() == SOURCE / "blackbox/vault_io.py")
    rows = []
    jobs = [(suffix, operation) for suffix in EXTENSIONS for operation in CASES]
    jobs.extend((suffix, "readonly_delete") for suffix in EXTENSIONS)
    with patch.object(vault, "git_stamp", return_value={}), patch.object(vault, "git_status", return_value={}):
        for suffix, operation in jobs:
            row = dict(extension=suffix, case=operation, stage="setup", result="FAIL")
            rows.append(row)
            try:
                with tempfile.TemporaryDirectory(prefix="abx-nt-staging-") as temporary:
                    base = Path(temporary).resolve(strict=True)
                    if operation == "readonly_delete":
                        readonly_delete(vault, base, row, watch)
                    else:
                        exercise(vault, vault_io, base, row)
            except Exception as exc:
                row.update(result="FAIL", error_type=type(exc).__name__)
    passed = sum(row["result"] == "PASS" for row in rows)
    success = len(rows) == passed == 40
    print(json.dumps({"schema": "agent-blackbox.nt-staging.v1", "platform": "win32",
                      "result": "PASS" if success else "FAIL", "checked": len(rows), "passed": passed,
                      "cases": rows}, sort_keys=True))
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
