"""Read only an existing Windows Sandbox receipt. Never create or control a VM."""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta
from hashlib import sha256
import json
from pathlib import Path
import re
import sys


ARTIFACTS = {"setup.exe", "portable.zip", "guest.ps1", "guest_ui.ps1", "guest_offline.py", "binary", "runtime"}
GUEST_CHECKS = {
    "offline_at_start", "offline_at_end", "fresh_guest", "installer_finished", "per_user_install",
    "installed_binary", "installed_runtime", "installed_ui", "offline_core", "uninstaller_present",
    "installed_ui_closed", "uninstall", "history_retained", "portable_binary", "fresh_portable",
    "portable_ui", "portable_history", "portable_ownership", "libraries_separate",
    "hash_setup.exe", "hash_portable.zip", "hash_guest_ui.ps1", "hash_guest_offline.py",
}
CORE_CHECKS = {
    "fresh_fixture", "empty_library", "protect_and_capture", "bad_edit_preview",
    "selective_restore", "pre_restore_backup", "local_handoff_import", "automatic_capture",
    "interrupt_owned_service", "restart_and_recover", "watcher_resumed", "clean_reopen",
    "sqlite_integrity_and_sentinel",
}
HEADLESS_CHECKS = {
    "offline_at_start", "offline_at_end", "fresh_guest", "installer_finished", "per_user_install",
    "installed_binary", "installed_runtime", "offline_core", "history_seeded", "uninstaller_present",
    "no_running_ui", "uninstall", "history_retained", "reinstall", "reopened_records", "hash_setup.exe",
    "hash_portable.zip", "hash_guest_ui.ps1", "hash_guest_offline.py", "hash_guest_records.py",
}
UI_CHECKS = {
    "view_found", "cta_found", "settings_found", "claude_disabled", "antigravity_disabled",
    "tray_disabled", "close_requested", "closed", "passed",
}
LEGACY_MODULES = {
    "test_adapters", "test_connections", "test_continuity", "test_licenses", "test_portable",
    "test_privacy", "test_scheduler", "test_service", "test_vault", "test_vault_stress",
}
PREVIOUS_MODULES = LEGACY_MODULES | {"test_mixed_lead", "test_session_binding"}
REVIEW_MODULES = PREVIOUS_MODULES | {"test_jobs_evidence", "test_scheduler_finalization"}
DELIVERY_MODULES = REVIEW_MODULES | {"test_handoff_scope", "test_project_boundaries"}
AUDIT_MODULES = DELIVERY_MODULES | {"test_privacy_assignments"}
# Public compatibility names used by the read-only 0.1.2/0.1.3 pair auditors.
ARCHIVE_MODULES = frozenset(AUDIT_MODULES | {"test_history_contention"})
UNIT_MODULES = ARCHIVE_MODULES
ARCHIVE_HELPER = "a388fca08117099b7b765f223bfb94e062558f9cb7d6925f1efec25c82149439"
WINDOWS_HELPER = "4edad5900a8b7242780b277bd177d55cbf9af86e6af0263518710e9112fc64e9"
WINDOWS_SUITE = {"version": "0.1.4", "target": "win32-x64", "posix_only": ["test_publish_portability"]}
# Pinned independently of guest discovery. A missing case cannot be "replaced"
# by a second execution of an unrelated module to reach the same total.
WINDOWS_CASES = {
    "test_adapters": 33, "test_connections": 13, "test_continuity": 44, "test_exit_save": 10,
    "test_handoff_scope": 16, "test_history_contention": 5, "test_jobs_evidence": 15,
    "test_library_owner": 8, "test_licenses": 3, "test_mixed_lead": 5,
    "test_portable": 8, "test_portable_discovery": 6, "test_privacy": 9, "test_privacy_assignments": 6,
    "test_project_boundaries": 25, "test_relocated_jobs": 8, "test_restore_ownership": 13,
    "test_review_drift": 9, "test_review_targets": 12, "test_scheduler": 49,
    "test_scheduler_finalization": 19, "test_service": 48, "test_session_binding": 6,
    "test_task_scopes": 17, "test_vault": 55, "test_vault_stress": 1,
}
GIT_CASE = "tests.test_vault.ProjectTest.test_git_evidence_staged_worktree_no_config_execution"
GIT_MANIFEST = "0a73effd185b8f9c4e1dbee418076f561d88ed54f73db4b4c978dc040b1fa7bd"
GIT_CALLS = {"init": 1, "add": 2, "commit": 1, "rev-parse": 1, "config": 2, "status": 5}
UNIT_TOTALS = {"planned": "planned", "tests_run": "tests_run", "passed": "successful",
               "errors": "error_count", "failures": "failure_count", "skips": "skip_count"}
PAYLOAD_ERRORS = frozenset("""
    redirected folder regular_file not_local file_changed zip_digest zip_size zip_metadata
    readme zip_scope zip_path marker zip_inventory unexpected_entry tree_size inventory
    nsis_header phase payload_mismatch tree_changed build python_manifest verification_incomplete
""".split())


def digest(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def number(value, minimum=0):
    return type(value) is int and value >= minimum


def success(value):
    return number(value) and value == 0


def flags(row, required):
    return isinstance(row, dict) and required <= row.keys() and all(v is True for v in row.values())


def ui(details, mode):
    entry = details.get(mode) or {}
    return (
        entry.get("stage") == "complete" and entry.get("mode") == mode
        and entry.get("language") in ("zh", "en") and entry.get("tray_before") in ("On", "Off")
        and number(entry.get("elapsed_ms"), 1) and success(entry.get("exit_code"))
        and all(entry.get(k) is True for k in UI_CHECKS)
    )


def ordered(proof, core):
    timestamps = (proof.get("started"), core.get("started_utc"), core.get("finished_utc"), proof.get("finished"))
    if not all(isinstance(t, str) for t in timestamps):
        return False
    start, before, after, end = [datetime.fromisoformat(t) for t in timestamps]
    if any(t.utcoffset() is None for t in (start, before, after, end)):
        return False
    # Host timestamps have whole-second precision. Allow small guest clock skew.
    tolerance = timedelta(seconds=3)
    return start < end and start - tolerance <= before < after <= end + tolerance


def entry_matches(proof):
    """Do not need a package report to check the first desktop receipt."""
    if "entry" not in proof:
        # Older receipts predate the separate login mode and payload checks.
        return (not {"login_probes", "ready", "payload"}.intersection(proof)
                and "guest_payload.py" not in (proof.get("artifacts") or {}))
    if proof["entry"] != "existing-login":
        return ("ready" not in proof and "login_probes" not in proof
                and (proof.get("session"), proof["entry"]) in (
                    ("guest-local-system", "session-zero"), ("guest-desktop", "logon")))
    nonce = (proof.get("guest") or {}).get("nonce_sha256")
    ready = proof.get("ready")
    return (proof.get("session") == "guest-desktop" and digest(nonce) and isinstance(ready, dict)
            and ready.get("nonce_sha256") == nonce and ready.get("result") == "READY"
            and ready.get("stage") == "desktop-ready")


def host_completed(proof):
    """A skip must be reflected at both ends of the same guest run."""
    if proof.get("error") or not entry_matches(proof):
        return False
    unit = proof.get("unit_suite") or {}
    actual = proof.get("result")
    if not {"unit_summary", "core_result", "login_probes"}.intersection(proof):
        # Earlier controllers lacked a summary. Independent unit checks below
        # still force any observed skip to appear in the final classification.
        return actual == "PASS"
    summary = proof.get("unit_summary")
    if (type(proof.get("units_requested")) is not bool or proof.get("core_result") != "PASS"
            or not isinstance(summary, dict) or summary.keys() != UNIT_TOTALS.keys() | {"result"}):
        return False
    if not proof["units_requested"]:
        guest = proof.get("guest") or {}
        return (actual == "PASS" and summary["result"] == "NOT_REQUESTED"
                and all(summary[k] is None for k in UNIT_TOTALS) and "unit_suite" not in proof
                and not {"unit.zip", "guest_tests.py"}.intersection(proof.get("artifacts") or {})
                and not {"unit_suite", "hash_unit.zip", "hash_guest_tests.py"}.intersection(guest.get("checks") or {})
                and "unit_exit" not in (guest.get("details") or {}))
    requested = "PASS_WITH_SKIPS" if unit.get("skipped") == [GIT_CASE] else "PASS"
    return (actual == requested == unit.get("result") == summary["result"]
            and all(number(summary[k]) and summary[k] == unit.get(v) for k, v in UNIT_TOTALS.items()))


def core_checks(proof):
    if "core_result" in proof or "guest_payload.py" in (proof.get("artifacts") or {}):
        return CORE_CHECKS | {"fresh_library_launch_policy"}
    return CORE_CHECKS


def ownership_flags(unit):
    """Export only fixed boolean measurements, never paths, raw ACLs or identities."""
    fields = {"elevated", "token_owner_is_user"} | {
        f"{item}_{field}" for item in ("directory", "marker")
        for field in ("owner_is_user", "owner_is_token_owner", "owner_alias", "owner_text_is_user",
                      "dacl_protected", "dacl_matches_policy", "policy_accepts")
    }
    raw = unit.get("portable_diagnostics")
    if not isinstance(raw, dict) or raw.keys() != fields or any(
            value is not None and type(value) is not bool for value in raw.values()):
        return None
    return {key: raw[key] for key in sorted(fields)}


def guest_identity(proof, core, details):
    system = proof.get("session") == "guest-local-system"
    return (proof.get("session") in ("guest-local-system", "guest-desktop")
            and details.get("session_zero") is system
            and core.get("guest_account") == ("system-session0" if system else "wdag-interactive"))


def suite_matches(unit, files, *, version=None):
    """Select one exact release profile. A current helper can never claim legacy coverage."""
    modules = unit.get("modules")
    if not isinstance(modules, dict) or not all(number(n, 1) for n in modules.values()):
        return False
    if files.get("guest_tests.py") == ARCHIVE_HELPER:
        return (version in (None, "0.1.0", "0.1.1", "0.1.2", "0.1.3")
                and "windows_suite" not in unit and modules.keys() == ARCHIVE_MODULES)
    return (version in (None, WINDOWS_SUITE["version"]) and files.get("guest_tests.py") == WINDOWS_HELPER
            and unit.get("windows_suite") == WINDOWS_SUITE and unit.get("python") == "3.13.15"
            and modules == WINDOWS_CASES)


def unit_checks(proof, nonce, system, files, outcomes, details):
    unit = proof.get("unit_suite") or {}
    modules = unit.get("modules") or {}
    skipped = unit.get("skipped")
    count = unit.get("tests_run")
    return {
        "unit_suite_requested_and_reported": (
            proof.get("units_requested") is True and success(details.get("unit_exit"))
            and all(outcomes.get(k) is True for k in ("unit_suite", "hash_guest_tests.py", "hash_unit.zip"))
            and success(unit.get("worker_exit")) and unit.get("passed") is True
            and unit.get("stage") == "finished" and not unit.get("worker_error")
        ),
        "unit_inputs_and_account_match": (
            unit.get("account") == ("SYSTEM" if system else "WDAGUtilityAccount")
            and digest(nonce) and unit.get("nonce_sha256") == nonce
            and digest(files.get("guest_tests.py")) and digest(files.get("unit.zip"))
            and unit.get("unit_sha256") == files["unit.zip"]
            and flags(unit.get("checks"), {"offline_at_start", "offline_at_end", "runtime_and_source",
                                           "suite_complete"})
        ),
        "unit_counts_match": (
            number(count, 1) and number(unit.get("planned"), 1) and unit["planned"] == count
            and suite_matches(unit, files)
            and sum(modules.values()) == count and number(unit.get("successful"), 1)
            and number(unit.get("skip_count")) and unit["successful"] + unit["skip_count"] == count
        ),
        "unit_failures_and_errors_absent": (
            success(unit.get("failure_count")) and success(unit.get("error_count"))
            and unit.get("errors") == [] and unit.get("failures") == []
        ),
        "unit_skips_explicit": (
            skipped in ([], [GIT_CASE]) and unit.get("skip_count") == len(skipped)
            and (files.get("guest_tests.py") != WINDOWS_HELPER
                 or skipped == ([] if "git_fixture" in files else [GIT_CASE]))
            and unit.get("full_pass") is (not skipped)
            and unit.get("result") == ("PASS_WITH_SKIPS" if skipped else "PASS")
        ),
    }


def git_fixture_matches(proof, checks):
    """Bind the optional offline Git case to an unskipped Session 0 suite."""
    files = proof.get("artifacts") or {}
    unit = proof.get("unit_suite") or {}
    fixture = unit.get("git_fixture")
    if not isinstance(fixture, dict) or fixture.keys() != {"manifest", "calls", "modified", "staged", "unchanged"}:
        return False
    calls = fixture["calls"]
    return (
        files.get("git_fixture") == fixture["manifest"] == GIT_MANIFEST
        and isinstance(calls, dict) and calls.keys() == GIT_CALLS.keys()
        and all(number(calls[k]) and calls[k] == n for k, n in GIT_CALLS.items())
        and all(fixture[k] is True for k in ("modified", "staged", "unchanged"))
        and proof.get("session") == "guest-local-system" and proof.get("entry") == "session-zero"
        and proof.get("units_requested") is True and unit.get("account") == "SYSTEM"
        and proof.get("core_result") == "PASS" and proof.get("result") == "PASS"
        and unit.get("full_pass") is True and success(unit.get("skip_count"))
        and unit.get("skipped") == [] and unit.get("successful") == unit.get("tests_run")
        and all(checks[k] for k in (
            "host_report_completed", "same_run_marker", "same_guest_identity", "offline_configuration",
            "offline_at_both_boundaries", "guest_completed", "dedicated_folders", "installed_runtime_checked",
            "unit_suite_requested_and_reported", "unit_inputs_and_account_match", "unit_counts_match",
            "unit_failures_and_errors_absent", "unit_skips_explicit",
        ))
        and len({GIT_MANIFEST, files["unit.zip"], files["guest_tests.py"]}) == 3
    )


def assess(proof, *, require_units=False, require_git=False):
    guest = proof.get("guest") or {}
    outcomes = guest.get("checks") or {}
    details = guest.get("details") or {}
    core = proof.get("offline_service") or {}
    files = proof.get("artifacts") or {}
    nonce = guest.get("nonce_sha256")
    system = proof.get("session") == "guest-local-system"
    scope = "Reported Sandbox evidence only. Excludes OS reboot, power loss and live providers."
    if system:
        scope += (" Guest LocalSystem in Session 0 cannot establish ordinary user permissions, "
                  "default install location or interactive UX.")
    else:
        scope += " Desktop login alone does not demonstrate a non-elevated token."
    checks = {
        "host_report_completed": host_completed(proof),
        "dedicated_folders": (
            proof.get("input_read_only") is True and proof.get("output") == "separate new directory"
        ),
        "offline_configuration": proof.get("network") == "Disable",
        "guest_disposed": proof.get("stopped") is True,
        "artifact_digests": (
            ARTIFACTS <= files.keys() and all(digest(files[k]) for k in ARTIFACTS)
            and len({files[k] for k in ARTIFACTS}) == len(ARTIFACTS)
        ),
        "same_run_marker": digest(nonce) and core.get("nonce_sha256") == nonce,
        "same_guest_identity": guest_identity(proof, core, details),
        # This check is deliberately outside the headless/service-only subset.
        "interactive_desktop_install": (
            proof.get("session") == "guest-desktop" and proof.get("entry") in ("logon", "existing-login")
            and details.get("session_zero") is False and details.get("custom_destination") is False
            and details.get("ui_attempted") is True and core.get("guest_account") == "wdag-interactive"
        ),
        "time_order": ordered(proof, core),
        "guest_completed": (
            guest.get("result") == "PASS" and guest.get("stage") == "finished"
            and not details.get("error_type") and number(details.get("os_build"), 1)
        ),
        "guest_checks_present_and_passed": flags(outcomes, GUEST_CHECKS),
        "offline_at_both_boundaries": all(
            outcomes.get(k) is True for k in ("offline_at_start", "offline_at_end")
        ),
        "installed_runtime_checked": all(
            outcomes.get(k) is True for k in ("fresh_guest", "installer_finished", "per_user_install",
                                              "installed_binary", "installed_runtime", "hash_setup.exe",
                                              "hash_guest_offline.py")
        ) and success(details.get("setup_exit")),
        "uninstall_and_retained_history": all(
            outcomes.get(k) is True for k in ("uninstaller_present", "installed_ui_closed", "uninstall",
                                              "history_retained")
        ) and success(details.get("uninstall_exit")),
        "portable_library_separate": all(
            outcomes.get(k) is True for k in ("hash_portable.zip", "portable_binary", "fresh_portable",
                                              "portable_history", "portable_ownership", "libraries_separate")
        ),
        "installed_ui_controls_and_exit": ui(details, "installed"),
        "portable_ui_controls_and_exit": ui(details, "portable"),
        "exit_codes": all(success(details.get(k)) for k in ("setup_exit", "core_exit", "uninstall_exit")),
        "service_completed": (
            core.get("schema") == "agent-blackbox.guest.v1" and core.get("result") == "PASS"
            and core.get("passed") is True and not core.get("failure_step") and not core.get("exception_type")
            and success(core.get("provider_launches_requested")) and success(details.get("core_exit"))
            and outcomes.get("offline_core") is True
        ),
        "service_checks_present_and_passed": flags(core.get("checks"), core_checks(proof)),
        "sqlite_and_content_blocks_inspected": (
            number(core.get("sqlite_databases_checked"), 3) and number(core.get("blocks_inflated"), 3)
        ),
    }
    include_git = (require_git or "git_fixture" in files or "git_fixture" in (proof.get("unit_suite") or {}))
    include_units = (require_units or include_git or proof.get("units_requested") is True or "unit_suite" in proof
                     or "unit.zip" in files or "unit_suite" in outcomes)
    if include_units:
        checks.update(unit_checks(proof, nonce, system, files, outcomes, details))
    if include_git:
        checks["unit_git_fixture"] = git_fixture_matches(proof, checks)
    report = {
        "schema": "agent-blackbox.guest-verification.v1",
        "result": "PASS" if all(checks.values()) else "FAIL",
        "checks": checks,
        "scope": scope,
    }
    if include_units and report["result"] == "PASS":
        unit = proof["unit_suite"]
        report["unit_counts"] = {k: unit[k] for k in ("planned", "tests_run", "successful", "skip_count")}
        if unit["skipped"]:
            report["result"] = "PASS_WITH_SKIPS"
            report["scope"] += " One Git-dependent test was skipped."
    return report


def unit_breakdown(unit):
    """Allow explicit failure counts, without printing any test names or exception messages."""
    modules = unit.get("modules") or {}
    values = ("planned", "tests_run", "successful", "failure_count", "error_count", "skip_count")
    if (not all(number(unit.get(k)) for k in values)
            or modules.keys() not in (WINDOWS_CASES.keys(), ARCHIVE_MODULES, AUDIT_MODULES,
                                      DELIVERY_MODULES, REVIEW_MODULES, PREVIOUS_MODULES, LEGACY_MODULES)
            or not all(number(n, 1) for n in modules.values())
            or not unit["planned"] == unit["tests_run"] == sum(modules.values())
            or unit["tests_run"] != sum(unit[k] for k in values[2:])
            or unit["skipped"] not in ([], [GIT_CASE])
            or any(not isinstance(unit[k], list) or len(unit[k]) != unit[n]
                   for k, n in (("skipped", "skip_count"), ("errors", "error_count"),
                                ("failures", "failure_count")))):
        return None
    return {k: unit[k] for k in values}


def bound_ownership_flags(proof):
    """A completed worker can report genuine test errors. Do not require a passing suite."""
    unit = proof.get("unit_suite") or {}
    guest = proof.get("guest") or {}
    details, outcomes = guest.get("details") or {}, guest.get("checks") or {}
    files = proof.get("artifacts") or {}
    core = proof.get("offline_service") or {}
    system = proof.get("session") == "guest-local-system"
    nonce = guest.get("nonce_sha256")
    counts = unit_breakdown(unit)
    if not (
        counts and proof.get("units_requested") is True and "entry" in proof and entry_matches(proof)
        and (("windows_suite" not in unit and files.get("guest_tests.py") != WINDOWS_HELPER
              and unit["modules"].keys() != WINDOWS_CASES.keys()) or suite_matches(unit, files))
        and guest_identity(proof, core, details) and details.get("custom_destination") is system
        and core.get("schema") == "agent-blackbox.guest.v1" and core.get("nonce_sha256") == nonce
        and proof.get("network") == "Disable" and proof.get("input_read_only") is True
        and outcomes.get("offline_at_start") is True
        and ("offline_at_end" not in outcomes or outcomes["offline_at_end"] is True)
        and unit_checks(proof, nonce, system, files, outcomes, details)["unit_inputs_and_account_match"]
        and files["guest_tests.py"] != files["unit.zip"]
        and all(outcomes.get(k) is True for k in ("hash_guest_tests.py", "hash_unit.zip", "installed_runtime"))
        and success(unit.get("worker_exit")) and unit.get("stage") == "finished" and not unit.get("worker_error")
    ):
        return None
    # guest_tests.py exits 1 for assertion failures or errors after the worker
    # successfully returned its counts and both of its own offline checks.
    passed = not (counts["error_count"] or counts["failure_count"])
    result = ("PASS_WITH_SKIPS" if counts["skip_count"] else "PASS") if passed else "FAIL"
    summary = proof.get("unit_summary") or {}
    if not (
        number(details.get("unit_exit")) and details["unit_exit"] == (0 if passed else 1)
        and outcomes.get("unit_suite") is passed and unit.get("passed") is passed
        and unit.get("full_pass") is (result == "PASS") and unit.get("result") == result
        and summary.get("result") == result
        and all(number(summary.get(k)) and summary[k] == counts[v] for k, v in UNIT_TOTALS.items())
    ):
        return None
    return ownership_flags(unit)


def matching_history(proof, service):
    history = proof.get("history") or {}
    seed, reopened = history.get("seed") or {}, history.get("reopen") or {}
    nonce = service.get("nonce_sha256")
    if not digest(nonce) or not digest(seed.get("binding")) or seed.get("binding") != reopened.get("binding"):
        return False
    for expected, item in (("seed", seed), ("reopen", reopened)):
        if (item.get("phase") != expected or item.get("nonce_sha256") != nonce
                or item.get("verified") is not True or not number(item.get("versions"), 2)):
            return False
    times = [datetime.fromisoformat(t) for t in (service["finished_utc"], seed["at"], reopened["at"],
                                                 proof["finished"])]
    return (all(t.utcoffset() is not None for t in times)
            and times[0] <= times[1] < times[2] <= times[3] + timedelta(seconds=3)
            and reopened["versions"] >= seed["versions"])


def assess_service(proof, *, headless=False, require_git=False):
    """Verify a narrower claim without assigning any UI or overall unit-suite credit."""
    full = assess(proof, require_git=require_git)
    strict = full["checks"]
    guest = proof.get("guest") or {}
    details = guest.get("details") or {}
    outcomes = guest.get("checks") or {}
    service = proof.get("offline_service") or {}
    units = proof.get("unit_suite") or {}
    files = proof.get("artifacts") or {}
    stages = proof.get("stages") or []
    counts = unit_breakdown(units) if units else None
    # A later phase can establish a second offline observation for the service
    # only. Never use this substitute for whole-guest end-of-run verification.
    later_observation = (
        proof.get("units_requested") is True and strict.get("unit_inputs_and_account_match") is True
        and success(units.get("worker_exit")) and units.get("stage") == "finished" and counts is not None
        and outcomes.get("hash_guest_tests.py") is True and outcomes.get("hash_unit.zip") is True
        and "offline-service" in stages and "unit-suite" in stages
        and stages.index("offline-service") < stages.index("unit-suite")
    )
    end = outcomes.get("offline_at_end") is True
    checks = {k: strict[k] for k in (
        "dedicated_folders", "offline_configuration", "guest_disposed", "artifact_digests",
        "same_run_marker", "same_guest_identity", "time_order", "installed_runtime_checked",
        "service_completed", "service_checks_present_and_passed", "sqlite_and_content_blocks_inspected",
    )}
    checks.update({
        "guest_local_system_custom_install": (
            proof.get("session") == "guest-local-system" and details.get("custom_destination") is True
            and number(details.get("os_build"), 1)
        ),
        "offline_before_service": outcomes.get("offline_at_start") is True,
        "offline_observed_after_service": end or later_observation,
    })
    service_passed = all(checks.values())
    if headless:
        checks.update({
            "headless_run_finished": strict["host_report_completed"] and strict["guest_completed"],
            "no_ui_claims": (
                details.get("ui_attempted") is False and "installed" not in details and "portable" not in details
                and not {"installed_ui", "portable_ui", "installed_ui_closed"}.intersection(outcomes)
            ),
            "records_script_digest": digest(files.get("guest_records.py")),
            "same_history_across_reinstall": matching_history(proof, service),
            "all_headless_checks": flags(outcomes, HEADLESS_CHECKS),
            "guest_final_offline_check": end,
            "lifecycle_exit_codes": all(success(details.get(k)) for k in (
                "setup_exit", "core_exit", "seed_exit", "uninstall_exit", "reinstall_exit", "reopen_exit"
            )),
        })
        if proof.get("units_requested") or units or "unit.zip" in files or "unit_git_fixture" in strict:
            checks.update({k: v for k, v in strict.items() if k.startswith("unit_")})
    elif require_git or strict.get("unit_git_fixture") is False:
        # Partial service review cannot satisfy a request for Git verification.
        checks["unit_git_fixture"] = False
    result = "PASS" if all(checks.values()) else "FAIL"
    if result == "PASS" and not headless:
        result = "PARTIAL"
    if result == "PASS" and counts and counts["skip_count"]:
        result = "PASS_WITH_SKIPS"
    report = {
        "schema": "agent-blackbox.guest-headless-verification.v1",
        "mode": "headless-install-lifecycle" if headless else "service-only",
        "result": result,
        "original_guest_result": proof.get("result") if proof.get("result") in ("PASS", "PASS_WITH_SKIPS", "FAIL") else "INCOMPLETE",
        "service_result": "PASS" if service_passed else "FAIL",
        "strict_gui_result": full["result"],
        "checks": checks,
        "post_service_network_observation": (
            "guest_final" if end else "following_unit_phase" if later_observation else "absent"
        ),
        "scope": ("Guest LocalSystem, Session 0, explicit destination. No ordinary user, default path, "
                  "interactive desktop, portable UI, first-use, reboot, power loss or live agent claim."),
    }
    if service_passed:
        report["core"] = {"required_checks": len(core_checks(proof)), "databases": service["sqlite_databases_checked"],
                          "inflated_blocks": service["blocks_inflated"]}
    if headless and checks["same_history_across_reinstall"]:
        report["history_versions"] = {phase: proof["history"][phase]["versions"] for phase in ("seed", "reopen")}
    if counts:
        report["unit_counts"] = counts
        report["unit_result"] = (units["result"] if units.get("result") in ("PASS", "PASS_WITH_SKIPS", "FAIL")
                                 else "INCOMPLETE")
    if headless and result == "PASS" and checks.get("unit_git_fixture") is True:
        # Reconstruct a fixed public summary. Never copy the guest's input object.
        report["git_fixture"] = {"manifest": GIT_MANIFEST, "calls": dict(GIT_CALLS),
                                 "modified": True, "staged": True, "unchanged": True}
    return report


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError
    return result


def invalid_constant(_):
    raise ValueError


def receipt(path, max_bytes):
    if (path.drive.startswith("\\") or path.is_symlink() or not path.is_file()
            or path.stat().st_nlink != 1):
        raise ValueError
    with path.open("rb") as stream:
        raw = stream.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise ValueError
    return json.loads(raw, object_pairs_hook=unique, parse_constant=invalid_constant), sha256(raw).hexdigest()


def payload_failures(proof):
    """Export only a fixed code from a failed phase bound to this run and these inputs."""
    guest = proof.get("guest") or {}
    checks = guest.get("checks") or {}
    nonce = guest.get("nonce_sha256")
    files = proof.get("artifacts") or {}
    records = proof.get("payload") or {}
    if (not digest(nonce) or not entry_matches(proof) or "entry" not in proof
            or not all(digest(files.get(k)) and checks.get("hash_" + k) is True
                       for k in ("guest_payload.py", "portable.zip"))):
        return {}
    failures = {}
    for phase in ("installed", "reinstalled" if proof["session"] == "guest-local-system" else "portable"):
        item = records.get(phase) or {}
        if (checks.get("runtime_" + phase) is True and checks.get("payload-" + phase) is False
                and item.get("schema") == "agent-blackbox.guest-payload.v1" and item.get("phase") == phase
                and item.get("result") == "FAIL" and item.get("nonce_sha256") == nonce
                and item.get("expected_portable_sha256") == files["portable.zip"]
                and item.get("helper_sha256") == files["guest_payload.py"]
                and isinstance(item.get("error"), str) and item["error"] in PAYLOAD_ERRORS):
            failures[phase] = item["error"]
    return failures


def verify_payload(proof, package):
    """Relate two guest file inventories to a separately verified local build."""
    headless = proof.get("session") == "guest-local-system"
    phases = ("installed", "reinstalled" if headless else "portable")
    records = proof.get("payload") or {}
    guest = proof.get("guest") or {}
    checks = guest.get("checks") or {}
    hashes = proof.get("artifacts") or {}
    nonce = guest.get("nonce_sha256")
    version = package.get("version")
    # The package identifies the release even if a forged receipt strips its
    # Windows coverage label, substitutes the old helper and edits all totals.
    if "unit_suite" in proof and not suite_matches(proof["unit_suite"], hashes, version=version):
        return None
    if not (
        proof.get("session") in ("guest-desktop", "guest-local-system")
        and package.get("result") == "PASS" and package.get("service_smoke") == "passed"
        and isinstance(version, str) and re.fullmatch(r"\d+\.\d+\.\d+(?:-[\w.-]+)?", version)
        and number(package.get("files"), 1) and package.get("portable_members") == package["files"] + 2
        and all(digest(package.get(k)) for k in (
            "tree_digest", "desktop_sha256", "installer_sha256", "portable_sha256"))
        and hashes.get("setup.exe") == package["installer_sha256"]
        and hashes.get("binary") == package["desktop_sha256"]
        and hashes.get("portable.zip") == package["portable_sha256"]
        and digest(hashes.get("guest_payload.py")) and checks.get("hash_guest_payload.py") is True
        and digest(nonce) and records.keys() == set(phases)
        and (proof.get("offline_service") or {}).get("checks", {}).get("fresh_library_launch_policy") is True
        and "entry" in proof and entry_matches(proof)
    ):
        return None
    for phase in phases:
        record = records[phase] or {}
        if not (
            checks.get("runtime_" + phase) is True and checks.get("payload-" + phase) is True
            and record.get("schema") == "agent-blackbox.guest-payload.v1"
            and record.get("phase") == phase and record.get("result") == "PASS"
            and record.get("nonce_sha256") == nonce and number(record.get("files"), 1)
            and record["files"] == package["files"]
            and all(record.get(k) == package[k] for k in ("desktop_sha256", "portable_sha256", "tree_digest"))
            and "uninstaller_sha256" in record and (record["uninstaller_sha256"] is None
                if phase == "portable" else digest(record["uninstaller_sha256"]))
        ):
            return None
    if headless and records["installed"]["uninstaller_sha256"] != records["reinstalled"]["uninstaller_sha256"]:
        return None
    return {**{k: package[k] for k in ("version", "files", "tree_digest", "desktop_sha256",
                                        "installer_sha256", "portable_sha256")},
            "phases": list(phases), "entry": proof["entry"],
            "fresh_library_launch_policy": True, "uninstaller_sha256": records["installed"]["uninstaller_sha256"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("receipt", type=Path)
    parser.add_argument("--package-report", type=Path,
                        help="require both file inventories to match a trusted check_package.py --portable report")
    parser.add_argument("--require-git", action="store_true",
                        help="require --headless with the pinned offline Git fixture and zero skipped tests")
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--require-units", action="store_true", help="require the optional offline unit report")
    scope.add_argument("--service-only", action="store_true",
                       help="review partial Session 0 service evidence, never grant an overall pass")
    scope.add_argument("--headless", action="store_true",
                       help="require a complete Session 0 install, uninstall and history reopen without UI")
    args = parser.parse_args()
    try:
        proof, fingerprint = receipt(args.receipt, 262144)
        if args.service_only or args.headless:
            report = assess_service(proof, headless=args.headless, require_git=args.require_git)
        else:
            report = assess(proof, require_units=args.require_units, require_git=args.require_git)
        if args.package_report:
            package, _ = receipt(args.package_report, 32768)
            matched = verify_payload(proof, package)
            report["checks"]["payload_matches_package"] = bool(matched)
            if matched:
                report["payload"] = matched
            else:
                report["result"] = "FAIL"
        failures = payload_failures(proof)
        if failures:
            report["payload_failures"] = failures
        units = proof.get("unit_suite") or {}
        if "portable_diagnostics" in units:
            if ownership_flags(units) is None:
                raise ValueError
            observed = bound_ownership_flags(proof)
            report["portable_diagnostics_bound"] = observed is not None
            if observed is not None:
                report["portable_diagnostics"] = observed
            elif report["result"] in ("PASS", "PASS_WITH_SKIPS"):
                report["result"] = "FAIL"
        if report["result"] != "PASS":
            report.pop("git_fixture", None)
        if (report["result"] in ("PASS", "PASS_WITH_SKIPS") and "windows_suite" in units
                and report["checks"].get("unit_counts_match") is True):
            report["windows_suite"] = {**WINDOWS_SUITE, "modules": len(WINDOWS_CASES)}
        report["evidence_sha256"] = fingerprint
    except (AttributeError, KeyError, OSError, OverflowError, RecursionError, TypeError, ValueError):
        print("Unsupported or unreadable Sandbox receipt.", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    return 0 if report["result"] in {"PASS", "PASS_WITH_SKIPS"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
