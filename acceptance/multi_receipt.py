"""Check a v1 two-project receipt against a trusted, version-pinned package receipt.

This compares the reported executable, portable tree and observations only.
It cannot authenticate either receipt or independently observe running processes.
"""
import re


_FIRST = [
    "two_projects_protected_and_switched",
    "pause_isolated_peer_autosave_and_resume",
    "archive_isolated_peer_autosave_and_unarchive",
    "local_note_visible_only_in_source",
    "json_export_cancel_then_exact_reviewed_copy",
    "json_import_cancel_preserved_destination",
    "json_import_added_one_note_without_file_or_version_changes",
]
_REOPEN = [
    "reopened_both_projects_with_distinct_histories_and_zero_runs",
    "reopened_separate_note_and_authorized_import",
]
_TRIAL = {
    "format": "agent-blackbox.multi-project.v1", "status": "PASS", "stage": "complete",
    "checks": [
        "fresh_extraction_and_binary", "first_portable_paths", *_FIRST,
        "first_clean_quit_and_stored_databases", "reopen_portable_paths", *_REOPEN,
        "reopen_clean_quit_and_stored_databases",
    ],
    "substitutions": ["native folder selection", "native JSON save selection", "native JSON open selection"],
    "quit_count": 2, "inventory_checks": 3, "provider_launch_requested": False,
}
_DETAILS = {
    "automated": True, "chinese_ui": True, "checks": [*_FIRST, *_REOPEN],
    "folder_picks": 2, "json_saves": 1, "json_opens": 2, "projects": 2,
    "source_versions": 3, "destination_versions": 3, "reopened_projects": 2, "imported_events": 1,
}
_PACKAGE = {"result": "PASS", "service_smoke": "passed", "source": "git-index", "version": "0.1.0"}
_DIGESTS = ("desktop_sha256", "tree_digest", "installer_sha256", "portable_sha256")
_COUNTS = ("files", "portable_members", "python_sources", "asar_members",
           "unpacked_bytes", "installer_bytes", "portable_bytes")


def _fields(row, constants, *variable):
    if (type(row) is not dict or any(type(k) is not str for k in row)
            or row.keys() != constants.keys() | set(variable)):
        raise ValueError("multi_fields")
    for key, expected in constants.items():
        value = row[key]
        # JSON true and 1.0 compare equal to 1 in Python.
        if (type(value) is not type(expected)
                or (type(value) is list and any(type(item) is not str for item in value))
                or value != expected):
            raise ValueError("multi_observations")


def _positive(value):
    return type(value) is int and 0 < value < 2**53


def inspect_multi(report: dict, package: dict, *, version="0.1.0") -> None:
    """Reject incomplete, contradictory or mismatched evidence with fixed error codes."""
    if version not in ("0.1.0", "0.1.1", "0.1.2", "0.1.3"):
        raise ValueError("unsupported_version")
    _fields(package, dict(_PACKAGE, version=version), *_DIGESTS, *_COUNTS)
    if not all(_positive(package[k]) for k in _COUNTS) or not all(
        type(package[k]) is str and re.fullmatch("[0-9a-f]{64}", package[k]) for k in _DIGESTS
    ):
        raise ValueError("multi_package")
    _fields(report, _TRIAL, "binary_sha256", "tree_digest", "inventory_files", "multi_project", "elapsed_ms")
    for key, source in (("binary_sha256", "desktop_sha256"), ("tree_digest", "tree_digest")):
        if type(report[key]) is not str or report[key] != package[source]:
            raise ValueError("multi_build")
    # App contains a portable marker. The ZIP also contains a separate readme.
    files = report["inventory_files"]
    if not (_positive(files) and files <= 2048 and files == package["files"] + 1
            and files + 1 == package["portable_members"]):
        raise ValueError("multi_inventory")
    details = report["multi_project"]
    _fields(details, _DETAILS, "paused_observation_ms", "archived_observation_ms")
    paused, archived = details["paused_observation_ms"], details["archived_observation_ms"]
    elapsed = report["elapsed_ms"]
    # Sequential observations leave additional time for setup, transfer and reopening.
    if not all(map(_positive, (paused, archived, elapsed))) or paused + archived >= elapsed:
        raise ValueError("multi_timing")
