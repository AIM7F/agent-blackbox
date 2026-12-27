"""Independently rebuild a reviewed live_mixed.py lead or interruption exercise.

Run only after inspecting all approved files. Use the digest from inspection and
the observed test count, not a digest or a count supplied by the exercise.
Only a fresh copy of the exact approved files is executed.
"""
from datetime import datetime, timezone
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import verify_desktop_merge as checker
    import verify_mixed as mixed
else:
    from . import verify_desktop_merge as checker
    from . import verify_mixed as mixed


def checked_sources(root, approved, report, *, interruption=False):
    checker.require(sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode)
    checker.require(os.name == "nt" and root.is_absolute() and root.drive.upper() == "D:"
                    and ".." not in root.parts and len(root.parts) >= 3)
    checker.require(re.fullmatch("[0-9a-f]{64}", approved))
    checker.directory(root)
    before, first = mixed.receipt(root / "evidence.json", 2 * 1024 * 1024)
    after, second = mixed.receipt(root / "integration.json", 2 * 1024 * 1024)
    checker.require(before["approval_digest"] == approved)
    verified = mixed.assess(before, after, require_lead=not interruption, require_interruption=interruption)
    checker.require(verified["result"] == "PASS" and all(verified["checks"].values()))
    hashes = dict(after["proposed"])
    checker.require(set(hashes) == set(checker.NAMES))
    if not interruption:
        hashes["units.py"] = after["handoff"]["lead_sha256"]
    sources = {}
    for name, expected in hashes.items():
        code = checker.read(root / "duration" / name)
        checker.require(sha256(code).hexdigest() == expected)
        compile(code, name, "exec")
        sources[name] = code
    report.update(inspection_sha256=first, integration_sha256=second, files=hashes,
                  separate_processes=int(not interruption) + len(after["processes"]), observed_parallel=True,
                  receipt_checks=len(verified["checks"]), compiled=True)
    return sources


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--run-reviewed-code", required=True, metavar="INSPECTION_DIGEST")
    parser.add_argument("--expected-tests", type=int, required=True)
    parser.add_argument("--require-interruption", action="store_true")
    args = parser.parse_args()
    report = {"schema": "agent-blackbox.mixed-build.v1", "result": "INCOMPLETE",
              "utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "stage": "approval"}
    try:
        checker.require(1 <= args.expected_tests <= 1000)
        sources = checked_sources(args.root, args.run_reviewed_code, report, interruption=args.require_interruption)
        report["test_receipt"] = {"executed": args.expected_tests}
        report["stage"] = "isolated_copy"
        checker.execute(args.root, sources, report)
        report.update(result="PASS", stage="complete")
    except (KeyError, ValueError, TypeError, AttributeError, IndexError, OSError, SyntaxError,
            RecursionError, OverflowError, subprocess.SubprocessError):
        pass
    print(json.dumps(report, indent=2))
    return 0 if report["result"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
