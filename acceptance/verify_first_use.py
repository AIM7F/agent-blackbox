"""Check two supplied receipts without running the app or opening its files.

    python -I -B acceptance/verify_first_use.py --package-report package.json trial.json

Defaults to 0.1.0 for historical records. Use --version 0.1.3 or --version 0.1.4
before --package-report to select the corresponding reviewed build.
The trial has no separate version or ZIP digest. Its bindings are the executable,
portable application tree and counts, against a caller-supplied trusted receipt.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys


SCHEMA = "agent-blackbox.first-use-review.v1"
MAX_BYTES = 64 * 1024
FIRST = (
    "first_use_three_actions_saved",
    "first_use_both_saved_files_browsed",
    "first_use_loss_and_hours_autosaved",
    "first_use_confirmed_only_one_creation",
    "first_use_menu_restored_hours_preserved_and_backed_up",
    "first_use_local_text_export_without_launch",
)
REOPEN = (
    "first_use_reopened_original_loss_backup_and_restore",
    "first_use_export_stayed_out_of_new_handoff",
    "first_use_reopened_only_test_project_and_zero_runs",
)
SEQUENCE = [
    "fresh_extraction_and_binary", "first_portable_paths", *FIRST,
    "first_clean_quit_and_stored_databases", "reopen_portable_paths", *REOPEN,
    "reopen_clean_quit_and_stored_databases",
]
COUNTS = {
    "primary_actions": 3, "initial_files": 2, "reviewed_files": 1,
    "folder_picks": 1, "markdown_picks": 1, "reopened_versions": 4,
}
TIMES = ("first_save_ms", "autosave_ms", "restore_ms", "handoff_ms", "welcome_to_export_ms")
PACKAGE_HASHES = ("desktop_sha256", "tree_digest", "installer_sha256", "portable_sha256")
PACKAGE_COUNTS = ("files", "portable_members", "python_sources", "asar_members", "unpacked_bytes",
                  "installer_bytes", "portable_bytes")
# Independent 0.1.3 pin. An unreviewed build must never authorize itself through
# a pair of matching package and desktop reports.
SUMMARY_PACKAGE = {
    "result": "PASS", "service_smoke": "passed", "source": "git-index", "version": "0.1.3",
    "files": 151, "portable_members": 153, "python_sources": 32, "asar_members": 9,
    "unpacked_bytes": 397443137, "installer_bytes": 131158244, "portable_bytes": 169893230,
    "installer_sha256": "69ea17ec45a9ee06acf53b915007a6c1226e4f880161e923b148ae7b6ef36559",
    "desktop_sha256": "c44efd07e4e99849ee9cedf9c4a91bea89a0f4859cb098b5bd4d20342120086c",
    "tree_digest": "aa4e224b389c537f24cf116d714b5cf62b215371c8eb399702822280043c6aa7",
    "portable_sha256": "b3d26ffea36a247cb1e2d99ac7c1e69631a9fc913f060256f071f60fed8d24b5",
}
# Pin the final build independently of all trials. Earlier candidates used
# the same version label but different executable, archive and tree digests.
MOVE_PACKAGE = {
    "result": "PASS", "service_smoke": "passed", "files": 151, "unpacked_bytes": 397544971,
    "source": "git-index", "version": "0.1.4", "installer_bytes": 131182136,
    "installer_sha256": "fab73b81e4fd5fa1c80bdf42481f24d8e664ed7e4d64eaac61ccf71fa57f131a",
    "desktop_sha256": "4e22a7ea4f490c4108631b230941f0f603f29db114a9761ecc29b586b0a02cd3",
    "asar_members": 10, "python_sources": 32,
    "tree_digest": "65ee93b7e30bd09460deac444a755f8db59dcb4fd97041264c602b176fae32ae",
    "portable_bytes": 169920515, "portable_members": 153,
    "portable_sha256": "4953492bd13fb9296c67820a092711081e3163c9b017b99d1b2f4d906c95f1ac",
}
PINNED_PACKAGES = {"0.1.3": SUMMARY_PACKAGE, "0.1.4": MOVE_PACKAGE}
VERSIONS = ("0.1.0", "0.1.1", "0.1.2", *PINNED_PACKAGES)


class Invalid(ValueError):
    """All reasons are fixed strings and never include input data."""


def require(ok, reason):
    if not ok:
        raise Invalid(reason)


def positive(value):
    return type(value) is int and 0 < value < 2**53


def unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), "duplicate_key")
    return result


def bad_number(_):
    raise Invalid("invalid_number")


def parse(raw):
    require(0 < len(raw) <= MAX_BYTES, "size")
    data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique,
                      parse_constant=bad_number, parse_float=bad_number)
    require(type(data) is dict, "object_required")
    return data


def read(path):
    """Bounded local JSON inputs only. Ignore any location named inside a receipt."""
    require(path.suffix.lower() == ".json" and ".." not in path.parts and
            not str(path).startswith(("\\\\", "//")), "path")
    file = path.absolute()
    if os.name == "nt":
        import ctypes
        require(not (path.drive and not path.is_absolute()) and
                re.fullmatch(r"[a-zA-Z]:", file.drive), "path")
        reserved = (os.path.isreserved(file) if hasattr(os.path, "isreserved") else
                    any(Path(part).is_reserved() or ":" in part for part in file.parts[1:]))
        require(not reserved, "path")
        drive = ctypes.WinDLL("kernel32.dll", winmode=0x800).GetDriveTypeW
        drive.argtypes = [ctypes.c_wchar_p]
        drive.restype = ctypes.c_uint
        require(drive(file.anchor) in (2, 3, 6), "drive")
    for part in (*reversed(file.parents), file):
        info = part.lstat()
        # Windows reparse point, offline, recall-on-open and recall-on-data-access.
        attributes = getattr(info, "st_file_attributes", 0)
        require(not stat.S_ISLNK(info.st_mode) and not (attributes & (0x400 | 0x1000 | 0x40000 | 0x400000)),
                "redirected_input")
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and 0 < info.st_size <= MAX_BYTES, "file")

    def identity(s):
        return s.st_dev, s.st_ino, s.st_size, s.st_nlink, s.st_mtime_ns

    with file.open("rb") as stream:
        require(identity(os.fstat(stream.fileno())) == identity(info), "input_changed")
        raw = stream.read(MAX_BYTES + 1)
    require(identity(file.lstat()) == identity(info) and len(raw) == info.st_size, "input_changed")
    return raw


def check_package(package, trial, *, version="0.1.0"):
    require(version in VERSIONS, "unsupported_version")
    require(set(package) == {"result", "service_smoke", "source", "version",
                              *PACKAGE_HASHES, *PACKAGE_COUNTS}, "package_fields")
    if version in PINNED_PACKAGES:
        require(package == PINNED_PACKAGES[version], "unrecognized_build")
    else:
        require(package["source"] == "git-index", "package_status")
    require(package["result"] == "PASS" and package["service_smoke"] == "passed" and
            package["version"] == version, "package_status")
    require(all(positive(package[k]) for k in PACKAGE_COUNTS), "package_counts")
    require(all(type(package[k]) is str and re.fullmatch("[0-9a-f]{64}", package[k])
                for k in PACKAGE_HASHES), "package_hash")
    require(trial["binary_sha256"] == package["desktop_sha256"] and
            trial["tree_digest"] == package["tree_digest"], "different_build")
    # The portable marker is inside App. Readme.txt is outside App in the ZIP.
    require(positive(trial["inventory_files"]) and trial["inventory_files"] <= 2048 and
            package["portable_members"] == package["files"] + 2 and
            trial["inventory_files"] == package["files"] + 1, "inventory_size")


def verify(package, trial, *, version="0.1.0"):
    require(set(trial) == {"format", "status", "stage", "checks", "quit_count", "substitutions",
                            "provider_launch_requested", "binary_sha256", "tree_digest",
                            "inventory_files", "inventory_checks", "first_use", "elapsed_ms"}, "trial_fields")
    require(trial["format"] == "agent-blackbox.first-use.v1" and
            trial["stage"] == "complete" and trial["status"] == "PASS", "trial_status")
    check_package(package, trial, version=version)
    require(positive(trial["inventory_checks"]) and trial["inventory_checks"] == 3 and
            positive(trial["quit_count"]) and trial["quit_count"] == 2, "launch_inventory")
    require(trial["provider_launch_requested"] is False and
            trial["substitutions"] == ["native folder selection", "native Markdown selection"],
            "trial_scope")
    stats = trial["first_use"]
    require(type(stats) is dict and set(stats) == {"automated", "chinese_ui", "checks", *COUNTS, *TIMES},
            "trial_details")
    require(stats["automated"] is True and stats["chinese_ui"] is True, "trial_mode")
    require(trial["checks"] == SEQUENCE and stats["checks"] == [*FIRST, *REOPEN], "check_sequence")
    require(all(positive(stats[k]) and stats[k] == expected for k, expected in COUNTS.items()),
            "exercise_counts")
    require(positive(trial["elapsed_ms"]) and all(positive(stats[k]) for k in TIMES), "timing_type")
    first, watched, restored, handoff, total = (stats[k] for k in TIMES)
    # The restore clock begins at loss. Automatic save is inside that span.
    # Browsing and assertions add time outside the three named phases.
    require(watched < restored and first + restored + handoff <= total <= 300_000 and
            total < trial["elapsed_ms"], "timing_order")
    return {
        "schema": SCHEMA, "result": "PASS",
        "scope": "Consistency of the supplied package and automated Chinese first-use receipts only.",
        "limits": [
            "The trial identifies the executable and application tree. It cannot authenticate the "
            "package, ZIP, version label or receipts.",
            "Two native pickers were substituted. Timing excludes installation and human selection.",
            "Four versions are evidenced by the harness count and checks. The receipt omits their IDs and contents.",
            "The harness reported no agent launch request and zero project runs. Host activity, "
            "network isolation and human usability were not independently observed.",
        ],
        "checks": len(SEQUENCE), "inventory_files": trial["inventory_files"],
        "inventory_checks": trial["inventory_checks"], "provider_launch_requested": False,
        "executable_and_tree_match": True,
        "quit_count": trial["quit_count"], "elapsed_ms": trial["elapsed_ms"],
        "first_use": {k: stats[k] for k in (*COUNTS, *TIMES)},
    }


def review(argv):
    version = "0.1.0"
    if len(argv) >= 2 and argv[0] == "--version":
        version, argv = argv[1], argv[2:]
    require(version in VERSIONS, "unsupported_version")
    require(len(argv) == 3 and argv[0] == "--package-report" and
            all(s and not s.startswith("-") for s in argv[1:]), "arguments")
    package, trial = map(Path, argv[1:])
    require(package != trial, "distinct_inputs")
    pkg = read(package)
    data = read(trial)
    report = verify(parse(pkg), parse(data), version=version)
    report["receipt_sha256"] = {
        "package_report": hashlib.sha256(pkg).hexdigest(),
        "first_use": hashlib.sha256(data).hexdigest(),
    }
    return report


def main(argv=None):
    try:
        report = review(sys.argv[1:] if argv is None else argv)
    except Invalid as exc:
        report = {"schema": SCHEMA, "result": "FAIL", "reason": str(exc)}
    except (AttributeError, KeyError, OSError, OverflowError, RuntimeError, TypeError, ValueError):
        report = {"schema": SCHEMA, "result": "FAIL", "reason": "unreadable_input"}
    print(json.dumps(report, allow_nan=False, indent=2))
    return 0 if report["result"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
