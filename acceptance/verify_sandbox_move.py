"""Check the fixed 0.1.4 portable-to-portable exercise in one offline sandbox.

    python -I -B acceptance/verify_sandbox_move.py --package-report package.json --lab lab.json move.json

Only the three explicit, bounded JSON files are read. No desktop or guest starts.
"""
from __future__ import annotations

from datetime import timedelta
from pathlib import Path
import re
import sys

if __package__:
    from . import verify_sandbox_window as window
else:
    sys.path.insert(0, str(Path(__file__).absolute().parent))
    import verify_sandbox_window as window


first = window.first
require = first.require
SCHEMA = "agent-blackbox.relocated-desktop-review.v1"
LAB_SCHEMA = "agent-blackbox.relocated-lab.v1"
FORMAT = "agent-blackbox.relocated-desktop.v1"
TOOLS = {
    "driver_sha256": "a4fb631619ea73e215eb99453e01d4b6f00a9d776f8794c483c97bc93a65e857",
    "node_sha256": "3602f2bb1a10f2cbab4c36886218a33c1ab3db87290e73b033c46c77147d0237",
}
INPUT_HASHES = ("portable_sha256", *TOOLS)
LAB_FIELDS = window.LAB_FIELDS | {"job_ms", *INPUT_HASHES}
COUNTS = {
    "launches": 4, "quit_count": 4, "inventory_checks": 10, "sender_versions": 4,
    "receiver_versions": 1, "protected_projects": 2, "imported_events": 1,
}
FALSE_FIELDS = ("interactive_user_verified", "separate_physical_machines_verified", "provider_launch_requested")
FIELDS = {
    "format", "status", "stage", "context", "session", "substitutions", "checks", "version",
    "offline_start", "offline_end", "nonce_sha256", "inventory_files", "tree_digest", "binary_sha256",
    "transfer_sha256", "elapsed_ms", *INPUT_HASHES, *COUNTS, *FALSE_FIELDS,
}
PICKERS = ["native folder selection", "native JSON save selection", "native JSON open selection"]
SEQUENCE = [
    "two_fresh_verified_copies_with_unicode_and_spaces",
    "sender_initial_empty_library_and_protection",
    "sender_automatic_save",
    "restore_cancel_preserved_edit",
    "restore_with_verified_backup",
    "reviewed_json_written_by_sender",
    "sender_initial_verified_versions_events_and_zero_runs",
    "sender_initial_clean_quit_and_private_storage",
    "receiver_initial_empty_library_and_protection",
    "import_cancel_preserved_receiver",
    "confirmed_import_marked_unverified",
    "receiver_initial_verified_versions_events_and_zero_runs",
    "receiver_initial_clean_quit_and_private_storage",
    "sender_reopen_verified_versions_events_and_zero_runs",
    "sender_reopen_clean_quit_and_private_storage",
    "receiver_reopen_verified_versions_events_and_zero_runs",
    "receiver_reopen_clean_quit_and_private_storage",
    "independent_reopens_and_transfer_preserved",
]


def verify(package_bytes, lab_bytes, exercise_bytes):
    package, lab, trial, digests = window.bound_inputs(
        package_bytes, lab_bytes, exercise_bytes, version="0.1.4", schema=LAB_SCHEMA, fields=LAB_FIELDS)
    require(trial.keys() == FIELDS, "move_fields")
    require(trial["format"] == FORMAT and trial["version"] == "0.1.4" and
            trial["stage"] == "complete" and trial["status"] == "PASS", "move_status")
    require(trial["session"] == lab["session"] and trial["context"] == "offline-session-zero" and
            trial["offline_start"] is True and trial["offline_end"] is True, "exercise_session")
    require(all(trial[k] is False for k in FALSE_FIELDS) and trial["substitutions"] == PICKERS, "move_scope")
    first.check_package(package, trial, version="0.1.4")
    require(all(trial[k] == lab[k] for k in INPUT_HASHES) and
            all(trial[k] == v for k, v in TOOLS.items()) and
            trial["portable_sha256"] == package["portable_sha256"], "move_inputs")
    # A transfer hash may vary between runs. It cannot be recomputed from
    # the public evidence because that would require the private JSON export.
    hashes = [*digests.values(), *(package[k] for k in first.PACKAGE_HASHES),
              *(trial[k] for k in ("node_sha256", "driver_sha256", "transfer_sha256", "nonce_sha256"))]
    require(all(type(h) is str and re.fullmatch("[0-9a-f]{64}", h) and h != "0"*64 for h in hashes) and
            len(set(hashes)) == len(hashes), "move_digests")
    require(trial["checks"] == SEQUENCE, "move_sequence")
    require(all(first.positive(trial[k]) and trial[k] == value for k, value in COUNTS.items()), "move_counts")
    require(first.positive(trial["elapsed_ms"]) and first.positive(lab["job_ms"]) and
            trial["elapsed_ms"] <= lab["job_ms"], "job_duration")
    require(window.utc(lab["finished"]) - window.utc(lab["started"]) >=
            timedelta(milliseconds=lab["job_ms"]), "lab_duration")
    return {
        "schema": SCHEMA, "result": "PASS", "version": "0.1.4", "exercise": FORMAT,
        "session": "guest-local-system", "context": "offline-session-zero",
        "offline_boundaries": True, "guest_stopped": True, "same_run_marker": True,
        "receipt_sha256": digests, "checks": len(SEQUENCE), "executable_and_tree_match": True,
        "portable_digest_match": True, "driver_and_node_digest_match": True,
        "same_name_projects_verified": False, "job_ms": lab["job_ms"],
        **{k: trial[k] for k in (*COUNTS, *FALSE_FIELDS, "inventory_files", "elapsed_ms")},
        "scope": "Two portable copies, a reviewed JSON transfer and independent reopens in one offline Windows Sandbox.",
        "limits": [
            "The pinned driver uses different project names. Same-name project migration was not exercised.",
            "The harness substituted the folder, JSON save and JSON open pickers.",
            "The imported item is an unverified note. This does not transfer source files or a native session.",
            "The trial did not verify separate computers, signed-in users, a live provider or a system reboot.",
            "Receipts cannot independently prove the transfer contents, authenticity, replay resistance or continuous network isolation.",
        ],
    }


def review(argv):
    return verify(*window.read_inputs(argv))


def main(argv=None):
    return window.render(SCHEMA, review, argv)


if __name__ == "__main__":
    raise SystemExit(main())
