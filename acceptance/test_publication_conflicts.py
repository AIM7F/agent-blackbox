"""Windows-only source exercise for a disposable offline guest.

    python -I -B -S acceptance/test_publication_conflicts.py --guest [--legacy]

The existing interruption driver owns the only children. Nothing accepts a path,
PID or command. Optional legacy runs require the real previous checkout alongside
this one. They never construct, downgrade or edit a journal.
"""
from __future__ import annotations

from contextlib import closing
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import sys
import tempfile


SOURCE = Path(__file__).resolve().parents[1]
LEGACY = SOURCE.parent / "legacy"
LEGACY_DIGEST = "e89cf1e3767d5e4b70870684721f8d6a311168b89acc9ccb6b1095acdca60ad6"
DRIVER = Path("acceptance/test_crash_publication.py")
CASES = (
    ("before_prepared", "add", "staging"),
    ("before_prepared", "replace", "staging"),
    ("before_published", "add", "target"),
    ("before_published", "replace", "target"),
    ("before_published", "delete", "quarantine"),
    ("before_prepared", "add", "new_target"),
    ("before_published", "delete", "new_target"),
)


def require(condition):
    if not condition:
        raise ValueError("Unexpected conflict fixture state.")


def fingerprint(folder):
    """Same ordering and LF-sensitive source binding as acceptance/run.py."""
    require(folder.resolve(strict=True) == folder)
    digest = sha256()
    for path in sorted(folder.rglob("*.py")):
        require(path.resolve(strict=True) == path and path.is_file() and not path.is_symlink())
        digest.update(path.relative_to(folder).as_posix().encode("utf-8") + b"\0")
        digest.update(sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def driver(source):
    path = source / DRIVER
    require(path.resolve(strict=True) == path and path.is_file())
    if source == LEGACY:
        require(LEGACY != SOURCE and fingerprint(LEGACY / "blackbox") == LEGACY_DIGEST)
        require(path.read_bytes() == (SOURCE / DRIVER).read_bytes())
    spec = importlib.util.spec_from_file_location("conflict_driver", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    require(mod.SOURCE == source and mod.SCRIPT == path)
    return mod


def witness(path):
    """Keep private object identities inside the fixture, never in the report."""
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_ino
            and not (info.st_file_attributes & 0x400) and info.st_size <= 65536)
    return (info.st_dev, info.st_ino), info.st_mtime_ns, path.read_bytes()


def pending_protocol(data):
    """Consult the writer's actual version only *after* Vault has reopened."""
    uri = (data / "vault.sqlite3").as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=5)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        row, = db.execute("SELECT journal FROM recovery WHERE singleton=1").fetchall()
        return json.loads(row[0])["protocol"]


def interfere(base, victim, kind, variant, reference):
    if kind == "new_target":
        require(not os.path.lexists(victim))
        raw = reference if variant == "identical" else b"m = 84\n"
        require((raw == reference) == (variant == "identical"))
        with victim.open("xb") as stream:
            stream.write(raw)
        result = witness(victim)
        require(result[2] == raw)
        return result

    previous = witness(victim)
    require(previous[2] == reference)
    if variant == "identical":
        # Keep the original live outside the project so its file ID cannot be reused.
        victim.rename(base / "displaced")
        with victim.open("xb") as stream:
            stream.write(reference)
    else:
        # An external editor can change only bytes, with no rename or length change.
        edited = reference.replace(b"2", b"9")
        require(edited != reference and len(edited) == len(reference))
        with victim.open("r+b") as stream:
            stream.write(edited)
    # Keep size and last-write time equal. The first case requires an identity
    # check, the second requires checking the bytes even if metadata matches.
    os.utime(victim, ns=(victim.stat().st_atime_ns, previous[1]))
    result = witness(victim)
    require(result[1] == previous[1])
    if variant == "identical":
        require(result[0] != previous[0] and result[2] == reference)
    else:
        require(result[0] == previous[0] and result[2] == edited)
    return result


def exercise(base, current, writer, module, row):
    point, action = row["point"], row["action"]
    kind, variant = row["object"], row["variant"]
    legacy = kind == "legacy"
    first, focus, last = current.FIRST, current.FOCUS, current.LAST
    root, data = base / "project", base / "library"
    (root / "group").mkdir(parents=True)
    (base / "empty-bin").mkdir()
    before, target = current.sample(action)
    for name, raw in target.items():
        (root / name).write_bytes(raw)
    store = module.Vault(root, data)
    goal = store.capture("target", force=True)["id"]
    for name in target.keys() - before.keys():
        (root / name).unlink()
    for name, raw in before.items():
        (root / name).write_bytes(raw)
    checked = store.capture("reviewed", force=True)["id"]
    require(store.manifest(checked) == current.hashes(before))
    untouched = {name: witness(root / name) for name in (last, current.KEEP)}

    row["stage"] = "interrupt"
    backup = writer.interrupt(base, point, action, goal)
    row.update(killed_owned_child=True, stage="cut")
    require(backup and backup not in (goal, checked))
    # Do not open SQLite until production recovery has run.
    files, folders = current.tree(root)
    expected = dict(before)
    expected[first] = target[first]
    if point == "before_published":
        if action == "delete":
            del expected[focus]
        else:
            expected[focus] = target[focus]
    staged = [n for n in files if Path(n).name.startswith(current.PREFIX)]
    require(folders == {"group"} and {n: b for n, b in files.items() if n not in staged} == expected)
    need_stage = point == "before_prepared" or (action == "delete" and not legacy)
    require(len(staged) == int(need_stage))
    reference = (before if action == "delete" else target)[focus]
    if staged:
        require(re.fullmatch("group/" + re.escape(current.PREFIX) + "[0-9a-f]{32}", staged[0]))
        require(files[staged[0]] == reference)
    if kind == "new_target" and action == "delete":
        # A second party now owns the original name. The quarantined original
        # must not disappear, even if both happen to contain the same bytes.
        expected[staged[0]] = reference
        untouched[staged[0]] = witness(root / staged[0])
    row["temporary_at_cut"] = len(staged)
    row["stage"] = "interference"
    affected = staged[0] if kind in {"staging", "quarantine"} else focus
    if legacy:
        # An older writer's real lost confirmation must not gain authority on upgrade.
        external = None if action == "delete" else witness(root / focus)
    else:
        external = interfere(base, root / affected, kind, variant, reference)
        expected[affected] = external[2]
    # Only a never-published add has no unresolved ownership conflict here.
    row["must_remain_pending"] = not (kind == "new_target" and action == "add")
    previous = None
    for phase in ("reopen", "second_open"):
        row["stage"] = phase
        vault = module.Vault(root, data)
        pending = vault.status()["pending_recovery"]
        history = vault.history()
        journal = current.journal(data)
        actual, dirs = current.tree(root)
        protected = (not os.path.lexists(root / affected) if external is None else
                     affected in actual and witness(root / affected) == external)
        intact = ([item["id"] for item in history] == [backup, checked, goal]
                  and history[0]["reason"] == "before-restore"
                  and vault.manifest(backup) == vault.manifest(checked) == current.hashes(before)
                  and vault.manifest(goal) == current.hashes(target)
                  and all(vault.content(sha256(raw).hexdigest()) == raw for raw in before.values()))
        row[phase] = dict(pending=pending, journal_present=journal is not None,
                          temporary_files=current.staged(actual), protected_entry_intact=protected,
                          history_and_backup_intact=intact)
        require(protected and intact and dirs == {"group"} and type(pending) is bool)
        require(all(witness(root / name) == proof for name, proof in untouched.items()))
        require(pending is row["must_remain_pending"] and journal == (backup if pending else None))
        # All other paths remain accounted for. A safely rolled-back earlier
        # step may be visible even while the conflicted step is still pending.
        allowed = dict(expected)
        if not pending or actual.get(first) == before[first]:
            allowed[first] = before[first]
        require(actual == allowed)
        if previous is not None:
            require((pending, actual) == previous)
        previous = (pending, actual)
        if pending:
            protocol = pending_protocol(data)
            require(type(protocol) is int and protocol == (2 if legacy else 3))
            row[phase]["journal_protocol"] = protocol
            try:
                vault.capture("must-not-save", force=True)
            except ValueError as exc:
                require(str(exc) == "pending_recovery")
            else:
                raise ValueError("Write accepted with an unresolved journal.")
            require(current.tree(root) == (actual, dirs) and current.journal(data) == backup)
            if external is not None:
                require(witness(root / affected) == external)
            row[phase]["capture_refused"] = True
    row.update(stage="complete", result="PASS")


def main():
    if (os.name != "nt" or not sys.flags.isolated or not sys.flags.no_site or not sys.dont_write_bytecode
            or sys.argv[1:] not in (["--guest"], ["--guest", "--legacy"])):
        return 2
    include_legacy = "--legacy" in sys.argv
    rows = []
    for point, action, kind in CASES:
        for variant in ("identical", "different"):
            rows.append(dict(point=point, action=action, object=kind, variant=variant))
    if include_legacy:
        rows.extend(dict(point="before_published", action=op, object="legacy", variant="no_interference")
                    for op in ("add", "replace", "delete"))
    current = driver(SOURCE)
    module = current.local_module()
    old = None
    for row in rows:
        row.update(result="FAIL", stage="driver")
        try:
            if row["object"] == "legacy" and old is None:
                old = driver(LEGACY)
            row["stage"] = "setup"
            with tempfile.TemporaryDirectory(prefix="abx-publication-") as tmp:
                exercise(Path(tmp).resolve(strict=True), current,
                         old if row["object"] == "legacy" else current, module, row)
        except Exception as exc:
            row.update(result="FAIL", error_type=type(exc).__name__)
    passed = sum(r["result"] == "PASS" for r in rows)
    success = len(rows) == passed == (17 if include_legacy else 14)
    legacy_passes = sum(r["object"] == "legacy" and r["result"] == "PASS" for r in rows)
    print(json.dumps({"schema": "agent-blackbox.publication-conflicts.v1", "platform": "win32",
                      "result": "PASS" if success else "FAIL", "passed": passed, "checked": len(rows),
                      "legacy": ("PASS" if legacy_passes == 3 else "FAIL") if include_legacy else "NOT_RUN",
                      "cases": rows}, sort_keys=True))
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
