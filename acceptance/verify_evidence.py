"""Verify the public 0.1.0 Windows evidence together without running any provider.

Only adjacent, checked-in JSON records are read. No sessions, app data, credentials,
programs, network or guest images are opened. A PASS is a consistency result.
"""
import argparse
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import stat
import sys

HERE = Path(__file__).absolute().parent
if __package__:
    from . import delivery_checks, multi_receipt, verify_first_use, verify_published_live, verify_soak
else:
    sys.path.insert(0, str(HERE))
    import delivery_checks
    import multi_receipt
    import verify_first_use
    import verify_published_live
    import verify_soak

FOLDER = HERE.parent / "docs/acceptance-results"
FIXED = ("package", "rebuild", "guest", "application-restart", "source", "packed", "rapid", "spaced",
         "first-use", "first-use-review", "multi", "desktop-120", "desktop-120-review",
         "inspection", "integrated", "merge")
DAY = ("twelve-hour", "twelve-hour-review")
INVALID = (AttributeError, KeyError, IndexError, OSError, OverflowError, RecursionError, RuntimeError,
           TypeError, ValueError)


def require(ok):
    if not ok:
        raise ValueError("inconsistent_receipts")


def read_records(day=False):
    rows, hashes = {}, {}
    for name in FIXED + (DAY if day else ()):
        rows[name], hashes[name] = verify_soak.read(FOLDER / ("windows-delivery-" + name + ".json"))
    return rows, hashes


def equal(first, second):
    """JSON values of different types must never compare equal, including 1 and true."""
    def canonical(value):
        return json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":"))
    require(canonical(first) == canonical(second))


def source_digest():
    """Use the same per-file ordering and byte representation as the service harness."""
    base = HERE.parent / "blackbox"
    digest = sha256()
    require(base.resolve(strict=True) == base)
    pending, files = [base], []
    while pending:
        folder = pending.pop()
        for path in folder.iterdir():
            info = path.lstat()
            require(not stat.S_ISLNK(info.st_mode)
                    and not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)
            if stat.S_ISDIR(info.st_mode):
                if path.name != "__pycache__":
                    pending.append(path)
            elif path.suffix == ".py":
                require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size < 2**20)
                files.append(path)
    require(len(files) == 32)
    for path in sorted(files):
        digest.update(path.relative_to(base).as_posix().encode() + b"\0")
        digest.update(sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def assess(rows, hashes, *, day=False, match_source=False):
    names = FIXED + (DAY if day else ())
    require(set(rows) == set(hashes) == set(names))
    require(all(verify_soak.digest(value) for value in hashes.values()) and len(set(hashes.values())) == len(names))
    delivery_checks.inspect_backend(rows)
    package = rows["package"]
    source = rows["packed"]["source_sha256"]
    if match_source:
        require(source_digest() == source)
    trial = verify_first_use.verify(package, rows["first-use"])
    trial["receipt_sha256"] = {"package_report": hashes["package"], "first_use": hashes["first-use"]}
    equal(trial, rows["first-use-review"])
    multi_receipt.inspect_multi(rows["multi"], package)
    desktop = verify_soak.desktop(rows["desktop-120"], 7200, package)
    require(desktop["saves"] == 240 and desktop["package_compared"] is True)
    desktop_review = rows["desktop-120-review"]
    require(desktop_review["schema"] == verify_soak.FORMAT and desktop_review["result"] == "PASS")
    equal(desktop_review["desktop"], desktop)
    equal(desktop_review["receipt_sha256"], {
        "package_report": hashes["package"], "desktop": hashes["desktop-120"]})
    live = verify_published_live.verify(rows["inspection"], rows["integrated"], rows["merge"], package, tests=10)
    require(live["result"] == "CONSISTENT")
    if day:
        service = rows["twelve-hour"]
        review = rows["twelve-hour-review"]
        require(review["schema"] == verify_soak.FORMAT and review["result"] == "PASS")
        require(service["source_sha256"] == source and service["mode"] == "packaged-interpreter")
        equal(review["service"], verify_soak.service(service, 43200))
        equal(review["receipt_sha256"], {"service": hashes["twelve-hour"]})
    return {
        "schema": "agent-blackbox.evidence-check.v1", "result": "PASS", "reports": len(names),
        "backend_source_compared": match_source, "twelve_hour_service_compared": day,
        "record_set_sha256": sha256(json.dumps(hashes, sort_keys=True, separators=(",", ":")).encode()).hexdigest(),
        "scope": "Consistency of recorded results only. No program execution, machine reboot or publisher verification.",
        "restart_limit": "The public restart summary records a prior independent check. It does not embed an installer hash.",
    }


def reject_changes(rows, hashes, day):
    rejected = 0
    for name in rows:
        altered = dict(rows)
        altered[name] = {}
        try:
            assess(altered, hashes, day=day)
        except INVALID:
            rejected += 1
        else:
            raise ValueError("empty_record_accepted")
    changes = [
        ("package", "desktop_sha256", "1" * 64), ("rebuild", "tree_digest", "2" * 64),
        ("guest", "unit_result", "FAIL"), ("packed", "source_sha256", "3" * 64),
        ("application-restart", "result", "FAIL"), ("rapid", "missing", True),
        ("multi", "quit_count", 1), ("first-use-review", "inventory_checks", True),
        ("desktop-120-review", "receipt_sha256", {}), ("inspection", "process_refs", []),
        ("integrated", "integrated", 1), ("merge", "rerun_tests", 11),
    ]
    if day:
        changes.append(("twelve-hour", "source_sha256", "4" * 64))
    for name, field, value in changes:
        altered = deepcopy(rows)
        altered[name][field] = value
        try:
            assess(altered, hashes, day=day)
        except INVALID:
            rejected += 1
        else:
            raise ValueError("inconsistent_record_accepted")
    return rejected


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument("--self-test", action="store_true")
    cli.add_argument("--match-source", action="store_true", help="Require the exact tested Python sources.")
    cli.add_argument("--twelve-hour", action="store_true", help="Also require the 12-hour test of this package.")
    args = cli.parse_args()
    try:
        records, hashes = read_records(args.twelve_hour)
        report = assess(records, hashes, day=args.twelve_hour, match_source=args.match_source)
        if args.self_test:
            report["rejected_in_memory_changes"] = reject_changes(records, hashes, args.twelve_hour)
    except INVALID:
        report = {"result": "FAIL", "reason": "Missing, inconsistent or unreadable records or source."}
    print(json.dumps(report, indent=2))
    return int(report["result"] != "PASS")


if __name__ == "__main__":
    raise SystemExit(main())
