"""Verify a disposable, explicitly inspected live_desktop.cjs duration exercise.

This check does not start a provider, inspect user profiles or use the app.
It runs the two approved files. Review them first in a safe environment.
The supplied review digest must be from the earlier inspection step.
"""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile

NAMES = ("duration_tool.py", "tests/test_duration_tool.py")
FORMAT = "agent-blackbox.live-desktop.v1"
CHECKS = (
    "process_image_and_creation_self_check", "guarded_antigravity_preflight",
    "complete_matching_portable_package", "packaged_application_and_fresh_private_scope",
    "review_observed_and_two_complete_diffs_checked",
    "approved_bytes_and_before_merge_safety_snapshot",
    "clean_exit_unchanged_package_and_project_scope",
)
POLICY = r"""
import sys, os, subprocess
approved = subprocess.list2cmdline(
    [sys.executable, "-B", os.path.join(os.getcwd(), "duration_tool.py"), "3661"])
def local(event, args):
    # The reviewed CLI assertion may run this one exact command in the same copy.
    # Arbitrary command lines, overrides, environments and foreign folders still fail.
    if event == "subprocess.Popen":
        binary, command, cwd, env = args
        if (binary in (None, sys.executable) and command == approved and cwd is not None
                and os.fspath(cwd) == os.getcwd() and env is None):
            return
    if event.startswith(("socket.", "subprocess.", "os.system", "os.exec", "os.spawn", "os.startfile")):
        raise PermissionError("local checks only")
sys.addaudithook(local)
sys.path.insert(0, os.getcwd())
"""
FUNCTIONAL = r"""
from duration_tool import format_duration as f
for seconds in [0, 1, 59, 60, 61, 3599, 3600, 3661, 86399, 86400, 359999, 360000, 360001, 10**17]:
    hours, remaining = divmod(seconds, 3600)
    minutes, rest = divmod(remaining, 60)
    if f(seconds) != f"{hours:02d}:{minutes:02d}:{rest:02d}":
        raise ValueError("wrong duration")
for invalid in [True, False, -1, -3600, 1.2, 1.0, "60", None, [], {}]:
    try:
        f(invalid)
    except ValueError:
        continue
    raise ValueError("missing input rejection")
print("24/24")
"""


def require(value):
    if not value:
        raise ValueError("rejected")


def directory(path):
    for node in (*reversed(path.parents), path):
        s = node.lstat()
        require(stat.S_ISDIR(s.st_mode) and not getattr(s, "st_file_attributes", 0) & 0x400)


def read(path):
    directory(path.parent)
    s = path.lstat()
    require(stat.S_ISREG(s.st_mode) and s.st_nlink == 1
            and not getattr(s, "st_file_attributes", 0) & 0x400 and 0 < s.st_size < 262144)
    with path.open("rb") as handle:
        require(os.path.samestat(s, os.fstat(handle.fileno())))
        data = handle.read(262144)
    require(len(data) == s.st_size)
    return data


def validate(root, digest, report):
    require(sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode)
    require(os.name == "nt" and root.is_absolute() and root.drive.upper() == "D:"
            and root.name == "Blackbox Live Review" and ".." not in root.parts)
    require(re.fullmatch("[0-9a-f]{64}", digest))
    directory(root)
    first = json.loads(read(root / "evidence.json"))
    after = json.loads(read(root / "integration.json"))
    spec = read(root / "duration" / "SPEC.md")
    require(first["format"] == FORMAT == after["format"] and first["clean_exit"] is True
            and first["stage"] == "inspection" and after["status"] == "PASS"
            and after["stage"] == "complete" and after["clean_exit"] is True and after["integrated"] is True
            and all(c in after["checks"] for c in CHECKS))
    require(all(first[k] == after[k] for k in (
        "tree_digest", "process_refs", "overlap", "test_receipt", "files", "review_digest")))
    ids, proof = first["process_refs"], first["test_receipt"]
    require(len(ids) == len(set(ids)) == 3 and first["overlap"] == ids[:2]
            and all(re.fullmatch("[a-f0-9]{20}", i) for i in ids))
    require(proof["runner"] == "unittest" and proof["matched_files"] == [NAMES[1]]
            and proof["binding"] in ("absolute", "listed")
            and type(proof["executed"]) is int and proof["executed"] >= 5)
    events = first["observations"]
    require(events and len(events) <= 100)
    assigned = [["implementation", "antigravity"], ["tests", "codex"], ["review", "codex"]]
    for event in events:
        require([x[:2] for x in event["tasks"]] == assigned)
    require(any(e["tasks"][0][3] == e["tasks"][1][3] == "running" for e in events))
    require(all(x[3] == "done" for x in events[-1]["tasks"]))
    require(set(first["files"]) == set(NAMES))
    sequence = [FORMAT, first["tree_digest"], first["project"], first["run"], first["initial"],
                first["binding"], ids, first["overlap"], events, proof, sha256(spec).hexdigest(),
                *[[p, first["files"][p]] for p in NAMES]]
    computed = sha256(json.dumps(sequence, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()
    require(computed == first["review_digest"] == digest)
    report.update(review_digest=digest, distinct_processes=len(ids), observed_parallel=True,
                  test_receipt=proof, application_sha256=after["binary_sha256"])
    sources = {}
    for name in NAMES:
        code = read(root / "duration" / name)
        require(sha256(code).hexdigest() == first["files"][name] and read(root / "Review" / name) == code)
        compile(code, name, "exec")
        sources[name] = code
    report["files"] = first["files"]
    report["compiled"] = True
    return sources


def execute(root, sources, report):
    with tempfile.TemporaryDirectory(dir=root, prefix="post-merge-") as scratch:
        work = Path(scratch)
        (work / "tests").mkdir(mode=0o700)
        for name, data in sources.items():
            with (work / name).open("xb") as f:
                f.write(data)
        env = {k: v for k, v in os.environ.items() if k.upper() in {"SYSTEMROOT", "WINDIR"}}
        env.update(TEMP=scratch, TMP=scratch, HOME=scratch, USERPROFILE=scratch,
                   PYTHONNOUSERSITE="1", PYTHONSAFEPATH="1")
        # The only permitted nested interpreter uses -B with an absolute script.
        # PYTHONSAFEPATH strips its default sibling-import path. Admit just the
        # verified scratch copy for the three-file handoff fixture. The outer
        # isolated interpreter ignores PYTHONPATH and the host stays unchanged.
        if "units.py" in sources:
            require(set(sources) == {*NAMES, "units.py"} and os.pathsep not in scratch)
            env["PYTHONPATH"] = scratch
        def run(script):
            return subprocess.run([sys.executable, "-I", "-S", "-B", "-c", POLICY + script],
                                  cwd=work, stdin=subprocess.DEVNULL, env=env, check=True,
                                  capture_output=True, timeout=12, creationflags=subprocess.CREATE_NO_WINDOW)
        tests = run("import unittest\nunittest.main(module=None, argv=['tests','discover','-s','tests','-v'])")
        count = re.search(rb"Ran (\d+) tests in [\d.]+s\s+OK\s*$", tests.stderr)
        require(count and int(count[1]) == report["test_receipt"]["executed"])
        report["rerun_tests"] = int(count[1])
        cli = run("import runpy\nsys.argv=['duration_tool.py','3661']\n"
                  "runpy.run_path('duration_tool.py',run_name='__main__')")
        require(cli.stdout.replace(b"\r\n", b"\n") == b"01:01:01\n" and not cli.stderr)
        report["cli_exact_output"] = True
        functional = run(FUNCTIONAL)
        require(functional.stdout.strip() == b"24/24" and not functional.stderr)
        report["independent_cases"] = 24
        for name, data in sources.items():
            require(data == read(work / name) == read(root / "duration" / name))
        report["unchanged"] = True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--run-reviewed-code", required=True, metavar="INSPECTION_DIGEST")
    args = parser.parse_args()
    report = {"schema": "agent-blackbox.desktop-merge-verification.v1", "result": "INCOMPLETE",
              "utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "stage": "approval"}
    try:
        sources = validate(args.root, args.run_reviewed_code, report)
        report["stage"] = "isolated_copy"
        execute(args.root, sources, report)
        report.update(result="PASS", stage="complete")
    except (KeyError, ValueError, TypeError, IndexError, OSError, SyntaxError, subprocess.SubprocessError):
        pass
    print(json.dumps(report, indent=2))
    return 0 if report["result"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
