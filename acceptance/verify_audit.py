"""Offline consistency checks for the post-audit Windows build.

Do not transfer the older build's live-provider results to this revision.
No code in a receipt, agent process or external service is invoked.
"""
import argparse
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import sys

if __package__:
    from . import verify_evidence as prior
else:
    sys.path.insert(0, str(Path(__file__).absolute().parent))
    import verify_evidence as prior

require, equal = prior.require, prior.equal
UI = {
    "ui-states": ("states", 29, "6370b4bb5e3c4bfdb5d91f4805f1f410add562d8242deb942882b404f2ee5bb2"),
    "ui-recovery": ("recovery", 19, "ed4e837b938fba604b540cb7ca2c0cfd27b395717a1e6c54ac2f8c8839a8dd6a"),
    "ui-selection": ("selection", 7, "91e859dd63abaa740daa6f855d5089367c58f81946443dc8b040ae189d9c98b6"),
    "notices": ("notice", 7, "40a88c1ce73688a47e0f6557808a48ad463968121fbfa2bd6f3c292f4d7b6812"),
}
FIXED = ("package", "rebuild", "guest", "application-restart", "source", "packed", "rapid", "spaced",
         "first-use", "first-use-review", "multi", "upgrade", *UI,
         "mixed", "mixed-build", "mixed-isolation")
SOAK = ("desktop-120", "desktop-120-review", "workday", "workday-review")
PACKAGE = "e1520897012167617cd7eb265ef0e65a79f70c129aa30f7c8a462fa691a4cfc1"
SOURCE = "5626b34c963c4d698db135556b2ecab6b900d7a06fce2fad83596ea0ff8695b6"


def fingerprint(obj):
    return sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def read_records(soak):
    rows, hashes = {}, {}
    for name in FIXED + (SOAK if soak else ()):
        file = prior.FOLDER / ("windows-audit-" + name + ".json")
        rows[name], hashes[name] = prior.verify_soak.read(file)
    return rows, hashes


def verify(rows, hashes, *, soak=False, match_source=False):
    expected = FIXED + (SOAK if soak else ())
    require(set(rows) == set(hashes) == set(expected))
    require(len(set(hashes.values())) == len(expected) and all(prior.verify_soak.digest(h) for h in hashes.values()))
    prior.delivery_checks.inspect_backend(rows, audit=True)
    package = rows["package"]
    equal(package["installer_sha256"], PACKAGE)
    equal(rows["packed"]["source_sha256"], SOURCE)
    if match_source:
        equal(prior.source_digest(), SOURCE)
    first = prior.verify_first_use.verify(package, rows["first-use"])
    first["receipt_sha256"] = {"package_report": hashes["package"], "first_use": hashes["first-use"]}
    equal(first, rows["first-use-review"])
    prior.multi_receipt.inspect_multi(rows["multi"], package)
    upgrade = rows["upgrade"]
    require(upgrade["schema"] == "agent-blackbox.upgrade.v1" and upgrade["result"] == "PASS"
            and upgrade["stage"] == "complete")
    equal(upgrade["previous_zip"], "67d295712ec1c22db6434a841a68e9a1d9369edcd3a24ad90232453b836290d2")
    equal(upgrade["previous_source"], "2b41a043c3d7f28e5322bfae6ba2ffdeea24cca194e4b0d4802021848c73566c")
    equal(upgrade["updated_zip"], package["portable_sha256"])
    equal(upgrade["updated_source"], SOURCE)
    equal(upgrade["checks"], ["earlier_runtime_saved_two_versions", "old_versions_read_newly_sensitive_note_rejected",
                              "consent_backup_and_one_file_restore", "reopened_library_backup_and_untouched_hours"])
    resources = rows["notices"]["ui_sha256"]
    require(len(resources) == 3 and "index.html" in resources)
    require(all(prior.verify_soak.digest(h) for h in resources.values()))
    require(rows["ui-states"]["liveProvider"] is False)
    for name, (kind, total, digest) in UI.items():
        row = rows[name]
        require(row["status"] == "PASS" and row["fixture"] == "synthetic IPC")
        equal(row["format"], "agent-blackbox.renderer-" + kind + ".v1")
        equal(row["unexpectedRequests"], 0)
        equal(row["ui_sha256"], resources)
        require(len(row["checks"]) == total and fingerprint(row["checks"]) == digest)
    mixed, build, first_try = (rows[name] for name in ("mixed", "mixed-build", "mixed-isolation"))
    equal(mixed["schema"], "agent-blackbox.mixed-verification.v1")
    equal(mixed["result"], "PASS")
    equal(fingerprint(mixed["checks"]), "f6f3c7a825dd0c93806cabf662d2a399786663c790812fd1cbb21ba4939ca2e4")
    for key, digest in (
        ("inspection_sha256", "6154d5e77b9b046d806db5ca5f15fa558e9e00438ea2562fcaeab8296b0343a7"),
        ("integration_sha256", "27797eca7112f7d196b3f37988b7a014e83d4a769af2aa417373658cd91d39a0"),
    ):
        for row in (mixed, build, first_try):
            equal(row[key], digest)
    for row in (build, first_try):
        equal(row["schema"], "agent-blackbox.mixed-build.v1")
        equal(row["separate_processes"], 4)
        equal(row["observed_parallel"], True)
        equal(row["compiled"], True)
        equal(row["receipt_checks"], 20)
        equal(row["test_receipt"], {"executed": 5})
        equal(row["files"], {
            "duration_tool.py": "af5daac1bb9fe6e9edf78797c1e0a944858f1226e1523597a9a42ea2d515445d",
            "tests/test_duration_tool.py": "efd55c0be0593ad1093d04fb2365dd4860b75678f082bc96dffc6a4db6198d8d",
            "units.py": "8c0aa3b69559d7a87f6e6c0dd8e484b584e49510c326ef03329e2edda8a515a2",
        })
    equal(first_try["result"], "INCOMPLETE")
    equal(first_try["stage"], "isolated_copy")
    require("rerun_tests" not in first_try)
    require(prior.verify_soak.utc(first_try["utc"]) < prior.verify_soak.utc(build["utc"]))
    equal([build[k] for k in ("result", "stage", "rerun_tests", "independent_cases",
                               "cli_exact_output", "unchanged")], ["PASS", "complete", 5, 24, True, True])
    if soak:
        desktop = prior.verify_soak.desktop(rows["desktop-120"], 7200, package)
        require(desktop["saves"] == 240 and desktop["package_compared"] is True)
        workload = rows["workday"]
        equal(workload["source_sha256"], SOURCE)
        require(workload["mode"] == "packaged-interpreter")
        service = prior.verify_soak.service(workload, 28800)
        require(service["active_throughout"] is True and service["initial_files"] == 5001)
        for name, key, record, inputs in (
            ("desktop-120", "desktop", desktop, {"desktop": hashes["desktop-120"], "package_report": hashes["package"]}),
            ("workday", "service", service, {"service": hashes["workday"]}),
        ):
            review = rows[name + "-review"]
            require(review["schema"] == prior.verify_soak.FORMAT and review["result"] == "PASS")
            equal(review["receipt_sha256"], inputs)
            equal(review[key], record)
    return {
        "schema": "agent-blackbox.post-audit-check.v1", "result": "PASS", "receipts": len(expected),
        "guest_tests": rows["guest"]["unit_counts"]["successful"],
        "renderer_checks": sum(len(rows[k]["checks"]) for k in UI),
        "long_runs_checked": soak, "current_python_matches": True if match_source else None,
        "record_set_sha256": fingerprint(hashes),
        "real_handoff_receipt_checks": build["receipt_checks"],
        "scope": "Receipt consistency only. This verification starts no agent, OS reboot or interactive installer. "
                 "The restart summary does not itself include the installer hash. Renderer checks use synthetic IPC.",
    }


def reject_changes(rows, hashes, soak):
    cases = [(key, None, None) for key in rows]
    cases += [
        ("package", "installer_sha256", "0" * 64), ("packed", "source_sha256", "1" * 64),
        ("guest", "unit_counts", dict(rows["guest"]["unit_counts"], successful=316)),
        ("first-use-review", "receipt_sha256", {}), ("ui-states", "liveProvider", True),
        ("upgrade", "updated_zip", rows["upgrade"]["previous_zip"]),
        ("notices", "checks", ["reported"] * 7), ("ui-recovery", "unexpectedRequests", False),
        ("ui-selection", "ui_sha256", {}), ("multi", "quit_count", 1),
        ("mixed", "checks", {}), ("mixed-build", "observed_parallel", 1),
        ("mixed-build", "inspection_sha256", "1" * 64), ("mixed-build", "rerun_tests", 4),
        ("mixed-build", "files", {}), ("mixed-isolation", "result", "PASS"),
    ]
    if soak:
        cases += [("workday", "source_sha256", "2" * 64), ("desktop-120-review", "receipt_sha256", {})]
    for key, field, value in cases:
        changed = rows.copy()
        changed[key] = {} if field is None else {**deepcopy(rows[key]), field: value}
        try:
            verify(changed, hashes, soak=soak)
        except prior.INVALID:
            continue
        raise ValueError("unexpected_acceptance")
    return len(cases)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--long-runs", action="store_true")
    parser.add_argument("--match-source", action="store_true")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    try:
        rows, hashes = read_records(args.long_runs)
        result = verify(rows, hashes, soak=args.long_runs, match_source=args.match_source)
        if args.self_test:
            result["rejected_in_memory_changes"] = reject_changes(rows, hashes, args.long_runs)
    except prior.INVALID:
        print(json.dumps({"result": "FAIL", "reason": "Missing or inconsistent post-audit receipts."}))
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
