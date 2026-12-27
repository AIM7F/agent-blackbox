"""Synthetic NTFS close and retirement barriers. Run only in a disposable guest.

    python -I -S -B acceptance/test_publication_retirement.py --guest
"""
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
from unittest.mock import patch


HERE = Path(__file__).resolve()
EARLY = ("before_reserved", "after_reserved", "after_prepared")
LATE = ("before_retire", "after_first", "after_last", "reuse_name", "changed_contents")
ORIGINAL = {"a.cmd": b"one\n", "b.py": b"two\n", "c.bat": b"old\n", "keep.py": b"keep\n"}
FINAL = {"c.bat": b"new\n", "d.py": b"added\n", "keep.py": ORIGINAL["keep.py"]}


def fixture():
    sys.path.insert(0, str(HERE.parent))
    import test_crash_publication as driver
    driver.require(driver.SCRIPT == HERE.with_name("test_crash_publication.py"))
    return driver


def child(f):
    base = Path.cwd()
    f.require(base.name.startswith("abx-publication-") and base.resolve() == base)
    nonce, point, _, snapshot = sys.stdin.buffer.readline(200).decode("ascii").strip().split()
    f.require(len(nonce) == 64 and (base / "owner").read_bytes() == bytes.fromhex(nonce))
    f.require(point in EARLY + LATE)
    data, project = base / "library", base / "project"
    f.require(data.resolve(strict=True) == data and project.resolve(strict=True) == project)
    f.require(f.tree(project) == (ORIGINAL, set()))
    module = f.local_module()
    vault = module.Vault(project, data)
    f.require(vault.manifest(snapshot) == f.hashes(FINAL))
    observer, retire = module._Publication.observe, module._Publication.retire

    def hold():
        # Read committed evidence while producer is still alive. Reopening the
        # original store after the stop belongs exclusively to the application.
        uri = (data / "vault.sqlite3").as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            record = json.loads(db.execute("SELECT journal FROM recovery WHERE singleton=1").fetchone()[0])
            f.require(record["protocol"] == 3)
            if point in LATE:
                f.require(len(record["committed"]) == 32 and len(record["items"]) == 2)
                for item in record["items"]:
                    key = module._Publication.PREFIX + item["nonce"]
                    receipt = json.loads(db.execute("SELECT value FROM metadata WHERE key=?", (key,)).fetchone()[0])[1]
                    f.require(receipt["state"] == "retired" and receipt["snapshot"] == record["committed"])
            else:
                f.require("committed" not in record and len(record["items"]) == 4)
        with (base / "ready").open("xb") as marker:
            marker.write(sha256(bytes.fromhex(nonce)).digest() + bytes.fromhex(record["backup"]))
        sys.stdin.buffer.read(1)
        os._exit(71)

    def observe(step, event, *args):
        focused = step.op["path"] == "c.bat"
        if focused and point == "before_" + event:
            hold()
        observer(step, event, *args)
        if focused and point == "after_" + event:
            hold()

    def cleanup(step, *args):
        if point in ("before_retire", "reuse_name", "changed_contents"):
            hold()
        retire(step, *args)
        if (point, step.op["path"]) in (("after_first", "a.cmd"), ("after_last", "b.py")):
            hold()

    with patch.object(module._Publication, "observe", observe), patch.object(module._Publication, "retire", cleanup):
        names = ["a.cmd", "b.py", "c.bat", "d.py"]
        vault.restore(snapshot, names, {key: f.hashes(ORIGINAL).get(key) for key in names})
    return 72


def check(f, module, point, base, row):
    project, data = base / "project", base / "library"
    project.mkdir()
    (base / "empty-bin").mkdir()
    for path, raw in FINAL.items():
        (project / path).write_bytes(raw)
    vault = module.Vault(project, data)
    goal = vault.capture("goal", force=True)["id"]
    (project / "d.py").unlink()
    for path, raw in ORIGINAL.items():
        (project / path).write_bytes(raw)
    current = vault.capture("current", force=True)["id"]
    owners = {p: (project / p).stat() for p in ORIGINAL}
    row["stage"] = "interrupt"
    with patch.object(f, "SCRIPT", HERE):
        backup = f.interrupt(base, point, "case", goal)
    row.update(killed=True, stage="inspect")
    actual, directories = f.tree(project)
    held = {p: raw for p, raw in actual.items() if p.startswith(f.PREFIX)}
    visible = {k: v for k, v in actual.items() if k not in held}
    expected = ORIGINAL.copy() if point in EARLY else FINAL.copy()
    count = {"after_first": 1, "after_last": 0, "after_prepared": 3}.get(point, 2)
    row["staged_at_cut"] = len(held)
    f.require(not directories and len(held) == count)
    f.require(visible == ({"c.bat": b"old\n", "keep.py": b"keep\n"} if point in EARLY else FINAL))
    if point in LATE:
        # A user may have started a new file with the retired name.
        expected["a.cmd"] = b"user replacement\n"
        (project / "a.cmd").write_bytes(expected["a.cmd"])
        creator = (project / "a.cmd").stat()
    conflicted = point in ("reuse_name", "changed_contents")
    if conflicted:
        victim = next(project / name for name, value in held.items() if value == ORIGINAL["a.cmd"])
        old = victim.stat()
        if point == "reuse_name":
            victim.rename(base / "outside")
            victim.write_bytes(ORIGINAL["a.cmd"])
            f.require(not os.path.samestat(old, victim.stat()))
        else:
            victim.write_bytes(b"new\n")
            f.require(os.path.samestat(old, victim.stat()))
        os.utime(victim, ns=(old.st_atime_ns, old.st_mtime_ns))
        external = victim.stat(), victim.read_bytes()
    for phase in ("reopen", "second_open"):
        row["stage"] = phase
        reopened = module.Vault(project, data)
        pending = reopened.status()["pending_recovery"]
        actual, directories = f.tree(project)
        timeline = reopened.history()
        row[phase] = {"pending": pending, "staged": f.staged(actual)}
        f.require(pending is conflicted and not directories and reopened.manifest(backup) == f.hashes(ORIGINAL))
        f.require(reopened.manifest(goal) == f.hashes(FINAL))
        if point in EARLY:
            f.require([e["id"] for e in timeline] == [backup, current, goal])
            f.require(all(os.path.samestat(owners[p], (project / p).stat()) for p in ORIGINAL))
        else:
            f.require([e["id"] for e in timeline[1:]] == [backup, current, goal])
            f.require(timeline[0]["reason"] == "restore" and reopened.manifest(timeline[0]["id"]) == f.hashes(FINAL))
            f.require(os.path.samestat(creator, (project / "a.cmd").stat()))
        if conflicted:
            f.require(os.path.samestat(external[0], victim.stat()) and victim.read_bytes() == external[1])
            f.require({p: v for p, v in actual.items() if not p.startswith(f.PREFIX)} == expected)
            f.require(set(actual) <= set(expected) | set(held))
        else:
            f.require(actual == expected)
    row.update(result="PASS", stage="complete")


def main():
    if (sys.platform != "win32" or not sys.flags.isolated or not sys.flags.no_site
            or not sys.dont_write_bytecode or sys.argv[1:] not in (["--guest"], ["--owned-child"])):
        return 2
    f = fixture()
    if sys.argv[1:] == ["--owned-child"]:
        return child(f)
    module = f.local_module()
    results = []
    for point in EARLY + LATE:
        row = {"point": point, "result": "FAIL", "stage": "setup"}
        results.append(row)
        try:
            with tempfile.TemporaryDirectory(prefix="abx-publication-") as home:
                check(f, module, point, Path(home).resolve(strict=True), row)
        except Exception as exc:
            row["error_type"] = type(exc).__name__
            trace = exc.__traceback__
            while trace:
                if Path(trace.tb_frame.f_code.co_filename).name == HERE.name:
                    row["line"] = trace.tb_lineno
                trace = trace.tb_next
    passed = sum(row["result"] == "PASS" for row in results)
    okay = passed == len(results) == 8
    print(json.dumps(dict(schema="agent-blackbox.retirement.v1", result="PASS" if okay else "FAIL",
                          checked=len(results), passed=passed, cases=results), sort_keys=True))
    return 0 if okay else 1


if __name__ == "__main__":
    raise SystemExit(main())
