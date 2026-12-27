"""Read-only checks of published backend summaries for the Windows 0.1.0 delivery."""
from datetime import datetime, timedelta
import math
import re


GUEST = """
dedicated_folders offline_configuration guest_disposed artifact_digests same_run_marker same_guest_identity
time_order installed_runtime_checked service_completed service_checks_present_and_passed
sqlite_and_content_blocks_inspected guest_local_system_custom_install offline_before_service
offline_observed_after_service headless_run_finished no_ui_claims records_script_digest
same_history_across_reinstall all_headless_checks guest_final_offline_check lifecycle_exit_codes
unit_suite_requested_and_reported unit_inputs_and_account_match unit_counts_match
unit_failures_and_errors_absent unit_skips_explicit unit_git_fixture payload_matches_package
""".split()
RESTART = """
headless_install_lifecycle installed_and_reinstalled_match_package session_zero_disposed units_not_requested
application_trial_completed relaunch_receipt_complete same_guest_run same_reopened_history
same_installed_application same_relaunch_helper saved_version_progression two_launches_one_interruption
all_relaunch_checks receipt_digest
""".split()
CASES = """
initial_capture_git_and_exclusions private_directory_selection concurrent_projects_pause_and_resume
preview_selective_restore_and_undo review_required_in_the_current_process argument_and_local_path_boundaries
directory_identity_after_replacement same_folder_profile_isolation archive_preferences_and_launch_consent
authorized_synthetic_session synthetic_claude_and_gemini_sessions experimental_project_and_export_only
bounded_history_after_detaching_transcript portable_handoff_import_consent private_location_export_filter
basic_auth_without_losing_normal_instructions reject_replaced_account_directory
reject_replaced_default_configuration rescue_snapshot_as_a_new_project rescue_after_project_folder_loss
shutdown_integrity_and_secret_scan
""".split()
HASHES = ("tree_digest", "desktop_sha256", "portable_sha256", "installer_sha256")


def _require(ok):
    if not ok:
        raise ValueError("Inconsistent backend delivery evidence")


def _same(value, expected):
    """JSON scalars must have the same type, including nested counts and flags."""
    _require(type(value) is type(expected))
    if type(expected) is dict:
        _require(value.keys() == expected.keys())
        _fields(value, **expected)
    elif type(expected) is list:
        _require(len(value) == len(expected))
        for item, target in zip(value, expected):
            _same(item, target)
    else:
        _require(value == expected)


def _fields(row, **expected):
    _require(type(row) is dict)
    for key, value in expected.items():
        _same(row[key], value)


def _digest(value):
    _require(type(value) is str and re.fullmatch("[0-9a-f]{64}", value))


def _packages(package, rebuild):
    for row, source in ((package, "git-index"), (rebuild, "source-manifest")):
        _fields(row, result="PASS", service_smoke="passed", source=source, version="0.1.0",
                files=151, portable_members=153, asar_members=9, python_sources=32)
        for name in HASHES:
            _digest(row[name])
        _require(len({row[name] for name in HASHES}) == len(HASHES))
        for name in ("installer_bytes", "portable_bytes", "unpacked_bytes"):
            _require(type(row[name]) is int and row[name] > 0)
        _require(max(row["installer_bytes"], row["portable_bytes"]) < row["unpacked_bytes"])
    # NSIS containers can differ across builds. Compare the application and portable archive.
    for name in (*HASHES[:-1], "unpacked_bytes", "portable_bytes"):
        _same(package[name], rebuild[name])
    if package["installer_sha256"] == rebuild["installer_sha256"]:
        _same(package["installer_bytes"], rebuild["installer_bytes"])


def _guest(row, package, unit_total):
    _digest(row["evidence_sha256"])
    _fields(row, schema="agent-blackbox.guest-headless-verification.v1", mode="headless-install-lifecycle",
            result="PASS", original_guest_result="PASS", service_result="PASS", unit_result="PASS",
            strict_gui_result="FAIL", post_service_network_observation="guest_final",
            checks=dict.fromkeys(GUEST, True), history_versions=dict(seed=2, reopen=2),
            core=dict(required_checks=14, databases=3, inflated_blocks=7), portable_diagnostics_bound=True,
            unit_counts=dict(planned=unit_total, tests_run=unit_total, successful=unit_total,
                             failure_count=0, error_count=0, skip_count=0),
            git_fixture=dict(manifest="0a73effd185b8f9c4e1dbee418076f561d88ed54f73db4b4c978dc040b1fa7bd",
                             calls={"init": 1, "add": 2, "commit": 1, "rev-parse": 1, "config": 2, "status": 5},
                             modified=True, staged=True, unchanged=True))
    acl = dict(elevated=True, token_owner_is_user=True)
    for item in ("directory", "marker"):
        for field in ("dacl_matches_policy", "dacl_protected", "owner_alias", "owner_is_token_owner",
                      "owner_is_user", "owner_text_is_user", "policy_accepts"):
            key = f"{item}_{field}"
            acl[key] = field != "owner_alias" and key != "marker_dacl_protected"
    _same(row["portable_diagnostics"], acl)
    uninstaller = row["payload"]["uninstaller_sha256"]
    _digest(uninstaller)
    _require(uninstaller not in {package[k] for k in HASHES})
    _same(row["payload"], dict({k: package[k] for k in (*HASHES, "version", "files")},
                               phases=["installed", "reinstalled"], entry="session-zero",
                               fresh_library_launch_policy=True, uninstaller_sha256=uninstaller))


def _restart(row):
    # The public verification receipt carries no executable digest to rebind here.
    _digest(row["evidence_sha256"])
    _require(row.keys() == {"schema", "result", "scope", "checks", "evidence_sha256", "counts"})
    _fields(row, schema="agent-blackbox.relaunch-verification.v1", result="PASS",
            checks=dict.fromkeys(RESTART, True),
            counts=dict(launches=2, forced_exits=1, versions=[2, 3, 4], relaunch_checks=14))
    _require("LocalSystem Session 0" in row["scope"] and "Excludes interactive UI controls" in row["scope"])


def _seconds(value):
    _require(type(value) in (int, float) and math.isfinite(value) and value > 0)
    return value


def _service(row, source, packed):
    _fields(row, schema="agent-blackbox.acceptance.v1", result="PASS", source_sha256=source,
            mode="packaged-interpreter" if packed else "source-process",
            no_faults=True, sources_unchanged_on_disk=True, stderr_lines=0,
            network_scope=("no operating-system or per-process network denial injected" if packed
                           else "CPython service child audit guard only, calibration skipped"),
            excluded_roots=12, invalid_packet_variants_rejected=15,
            bounded_history=dict(fixture_events=4101, manual_decisions=1, library_events=4001, exported_events=32,
                                 session_partial=True, earlier_decision_in_export=True))
    _fields(row["host"], os="Windows", release="11", machine="AMD64")
    _require(("frozen_source" not in row) if packed else row["frozen_source"] is True)
    _same([case["case"] for case in row["cases"]], CASES)
    start, end = (datetime.fromisoformat(row[k]) for k in ("started_utc", "finished_utc"))
    _require(start.utcoffset() == end.utcoffset() == timedelta(0) and start < end)
    for case in row["cases"]:
        _fields(case, result="PASS")
    elapsed = sum(_seconds(case["seconds"]) for case in row["cases"])
    _require(elapsed <= (end - start).total_seconds() + 1.1)
    _require(_seconds(row["first_protection_seconds"]) <= row["cases"][0]["seconds"])
    _require(_seconds(row["both_autosaved_seconds"]) <= row["cases"][2]["seconds"])
    for key, replacement in (("present", None), ("missing", True)):
        _same(row["rescue"][key], dict(files_verified=43, skipped=2, paths_outside_preview=3,
                                       directories_verified=2, saved_preview_present_or_missing=True,
                                       saved_preview_with_replacement=replacement))
    for name in ("files", "databases", "rows", "decompressed_blocks"):
        count = row["storage_scan"][name]
        _require(type(count) is int and count > 0)


def _writes(row, source, rounds):
    total = rounds * 5
    _fields(row, schema="agent-blackbox.rapid-edits.v1", result="PASS", stage="complete",
            mode="packaged-interpreter", source_sha256=source, rounds=rounds, writes_per_round=5,
            writes=total, identical_stamp_pairs=total - rounds, snapshots=total, missing=0, wrong_bytes=0,
            pagination_matches=rounds, stable_polls=rounds)
    _require(type(row["elapsed_ms"]) is int and row["elapsed_ms"] > 0)
    if rounds == 1:
        _fields(row, delay_between_writes_ms=4000)
        _require(row["elapsed_ms"] >= (total - 1) * row["delay_between_writes_ms"])
    else:
        _require("delay_between_writes_ms" not in row)


def inspect_backend(records: dict, *, audit=False) -> None:
    """Verify the eight summaries against the expected suite for their build."""
    try:
        _require(type(audit) is bool)
        _packages(records["package"], records["rebuild"])
        _guest(records["guest"], records["package"], 331 if audit else 316)
        _restart(records["application-restart"])
        _require(records["guest"]["evidence_sha256"] != records["application-restart"]["evidence_sha256"])
        source = records["source"]["source_sha256"]
        _digest(source)
        _service(records["source"], source, False)
        _service(records["packed"], source, True)
        _writes(records["rapid"], source, 12)
        _writes(records["spaced"], source, 1)
    except (AttributeError, IndexError, KeyError, OverflowError, TypeError, ValueError):
        raise ValueError("Invalid backend delivery evidence") from None
