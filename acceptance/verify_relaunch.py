"""Read and cross-check an offline installed-app relaunch receipt and a trusted package report."""
from __future__ import annotations

import argparse
from importlib import util
import json
from pathlib import Path


if __package__:
    from . import verify_guest
else:
    # Isolated Python omits the script directory. Load only the adjacent
    # repository verifier, never a path supplied by either JSON file.
    spec = util.spec_from_file_location("verify_guest", Path(__file__).resolve().with_name("verify_guest.py"))
    if spec is None or spec.loader is None:
        raise ImportError("Missing guest receipt verifier")
    verify_guest = util.module_from_spec(spec)
    spec.loader.exec_module(verify_guest)


FIELDS = {
    "schema", "nonce_sha256", "result", "stage", "binding", "desktop_sha256", "script_sha256",
    "versions", "launches", "forced_exits", "checks",
}
REQUIRED = {
    "identity", "offline_start", "artifact", "seeded", "first_open", "first_saved", "parent_interrupted",
    "distinct_relaunch", "interruption_reported", "original_versions_retained", "second_saved",
    "decision_retained", "integrity", "offline_end",
}
SCOPE = (
    "Receipt consistency for an installed desktop application's main-process interruption and relaunch "
    "in offline Windows Sandbox, LocalSystem Session 0. Excludes interactive UI controls, ordinary user "
    "sessions, machine reboot, power loss and live agents. Receipts are not independently authenticated."
)
INVALID = (AttributeError, KeyError, OSError, OverflowError, RecursionError, TypeError, ValueError)


def checks_for(proof, package):
    lifecycle = verify_guest.assess_service(proof, headless=True)
    payload = verify_guest.verify_payload(proof, package)
    guest = proof["guest"]
    details, checks = guest["details"], guest["checks"]
    files = proof["artifacts"]
    history = proof["history"]
    seed, reopened = history["seed"], history["reopen"]
    record = proof.get("relaunch", {})
    flags = record.get("checks")
    versions = record.get("versions")
    script = files.get("guest_relaunch.py")
    return {
        "headless_install_lifecycle": (
            lifecycle["result"] == "PASS" and lifecycle["service_result"] == "PASS"
            and proof.get("result") == "PASS" and proof.get("core_result") == "PASS"
        ),
        "installed_and_reinstalled_match_package": (
            payload is not None and payload["phases"] == ["installed", "reinstalled"]
            and verify_guest.number(package.get("portable_members"), 1)
        ),
        "session_zero_disposed": (
            proof.get("session") == "guest-local-system" and proof.get("entry") == "session-zero"
            and details.get("session_zero") is True and details.get("ui_attempted") is False
            and proof.get("stopped") is True
        ),
        "units_not_requested": (
            proof.get("units_requested") is False and "unit_suite" not in proof
            and proof.get("unit_summary", {}).get("result") == "NOT_REQUESTED"
            and "git_fixture" not in files
        ),
        "application_trial_completed": (
            details.get("application_trial") is True and verify_guest.success(details.get("relaunch_exit"))
            and checks.get("application_isolated") is True and checks.get("application_restart") is True
        ),
        "relaunch_receipt_complete": (
            record.keys() == FIELDS and record.get("schema") == "agent-blackbox.relaunch.v1"
            and record.get("result") == "PASS" and record.get("stage") == "complete"
        ),
        "same_guest_run": (
            verify_guest.digest(record.get("nonce_sha256"))
            and record["nonce_sha256"] == guest.get("nonce_sha256")
        ),
        "same_reopened_history": (
            verify_guest.digest(record.get("binding"))
            and record["binding"] == seed.get("binding") == reopened.get("binding")
        ),
        "same_installed_application": (
            verify_guest.digest(record.get("desktop_sha256"))
            and record["desktop_sha256"] == files.get("binary") == package.get("desktop_sha256")
        ),
        "same_relaunch_helper": (
            verify_guest.digest(script) and record.get("script_sha256") == script
            and checks.get("hash_guest_relaunch.py") is True
            and all(value != script for name, value in files.items() if name != "guest_relaunch.py")
        ),
        "saved_version_progression": (
            versions == [2, 3, 4] and all(verify_guest.number(n) for n in versions)
            and verify_guest.number(seed.get("versions")) and verify_guest.number(reopened.get("versions"))
            and versions[0] == seed["versions"] == reopened["versions"]
        ),
        "two_launches_one_interruption": (
            verify_guest.number(record.get("launches")) and record["launches"] == 2
            and verify_guest.number(record.get("forced_exits")) and record["forced_exits"] == 1
        ),
        "all_relaunch_checks": (
            isinstance(flags, dict) and flags.keys() == REQUIRED and all(v is True for v in flags.values())
        ),
    }


def assess(proof, package, fingerprint):
    """Return a fixed vocabulary only. Never include identities, bindings, paths or raw errors."""
    valid_hash = verify_guest.digest(fingerprint)
    try:
        checks = checks_for(proof, package)
    except INVALID:
        checks = {"receipt_structure": False}
    checks["receipt_digest"] = valid_hash
    passed = all(v is True for v in checks.values())
    return {
        "schema": "agent-blackbox.relaunch-verification.v1",
        "result": "PASS" if passed else "FAIL",
        "evidence_sha256": fingerprint if valid_hash else None,
        "checks": checks,
        "counts": {"launches": 2, "forced_exits": 1, "versions": [2, 3, 4],
                   "relaunch_checks": len(REQUIRED)} if passed else {},
        "scope": SCOPE,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--package-report", required=True, type=Path)
    parser.add_argument("receipt", type=Path)
    args = parser.parse_args(argv)
    fingerprint = None
    try:
        proof, fingerprint = verify_guest.receipt(args.receipt, 262144)
        package, _ = verify_guest.receipt(args.package_report, 32768)
    except INVALID:
        print(json.dumps(assess(None, None, fingerprint), indent=2))
        return 2
    report = assess(proof, package, fingerprint)
    print(json.dumps(report, indent=2))
    return 0 if report["result"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
