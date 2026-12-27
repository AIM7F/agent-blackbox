"""Read five bounded JSON receipts. Never open the transfer or start either application.

    python -I -B acceptance/verify_two_guests.py --package-report package.json \
        --sender sender-lab.json sender.json --receiver receiver-lab.json receiver.json
"""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
import re
import sys

if __package__:
    from . import verify_sandbox_move as move
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import verify_sandbox_move as move

window, first, require = move.window, move.first, move.require
SCHEMA = "agent-blackbox.two-guests-review.v1"
LAB_SCHEMA = "agent-blackbox.relocated-role-lab.v1"
FORMAT = "agent-blackbox.relocated-role.v1"
DRIVER_SHA256 = "8e9440f78a2f1e9cda4491aeaf3b76f0e85536872724a6cf62b181758db70d39"
PROJECT = sha256("展厅 演练".encode("utf-8")).hexdigest()
FIELDS = (move.FIELDS - {"sender_versions", "receiver_versions"}) | {
    "role", "versions", "project_name_sha256", "project_ref_sha256", "transfer_project_ref_sha256", "transfer_bytes",
}
FRESH = "fresh_verified_copy_with_unicode_and_spaces"
SEQUENCE = {
    "sender": [
        FRESH, "sender_initial_empty_library_and_protection", "sender_automatic_save",
        "restore_cancel_preserved_edit", "restore_with_verified_backup", "reviewed_json_written_by_sender",
        "sender_initial_verified_versions_events_and_zero_runs", "sender_initial_clean_quit_and_private_storage",
        "sender_reopen_verified_versions_events_and_zero_runs", "sender_reopen_clean_quit_and_private_storage",
        "allowlisted_fixture_published",
    ],
    "receiver": [
        FRESH, "allowlisted_fixture_hash_verified", "receiver_initial_empty_library_and_protection",
        "import_cancel_preserved_receiver", "confirmed_import_marked_unverified",
        "receiver_initial_verified_versions_events_and_zero_runs", "receiver_initial_clean_quit_and_private_storage",
        "receiver_reopen_verified_versions_events_and_zero_runs", "receiver_reopen_clean_quit_and_private_storage",
        "reviewed_fixture_and_history_preserved",
    ],
}


def ticks(stamp):
    """Keep the seventh fractional digit in Windows UTC timestamps for ordering."""
    delta = window.utc(stamp) - datetime(1970, 1, 1, tzinfo=timezone.utc)
    last = re.search(r"\.\d{6}(\d)(?:Z|\+00:00)$", stamp)
    return (delta // timedelta(microseconds=1)) * 10 + (int(last[1]) if last else 0)


def role_inputs(package_raw, lab_raw, trial_raw, role):
    package, lab, trial, digests = window.bound_inputs(
        package_raw, lab_raw, trial_raw, version="0.1.4", schema=LAB_SCHEMA, fields=move.LAB_FIELDS)
    require(trial.keys() == FIELDS and trial["format"] == FORMAT and trial["role"] == role
            and trial["version"] == "0.1.4" and trial["status"] == "PASS" and trial["stage"] == "complete",
            "role_identity")
    first.check_package(package, trial, version="0.1.4")
    require(all(trial[k] == lab[k] for k in move.INPUT_HASHES)
            and trial["portable_sha256"] == package["portable_sha256"] and trial["driver_sha256"] == DRIVER_SHA256
            and DRIVER_SHA256 != move.TOOLS["driver_sha256"] and trial["node_sha256"] == move.TOOLS["node_sha256"],
            "role_tools")
    require(trial["context"] == "offline-session-zero" and trial["session"] == lab["session"]
            and trial["offline_start"] is True and trial["offline_end"] is True
            and all(trial[k] is False for k in move.FALSE_FIELDS), "role_scope")
    sender = role == "sender"
    require(trial["checks"] == SEQUENCE[role]
            and trial["substitutions"] == [move.PICKERS[0], move.PICKERS[1 if sender else 2]], "role_controls")
    counts = dict(launches=2, quit_count=2, inventory_checks=5, protected_projects=1,
                  versions=4 if sender else 1, imported_events=0 if sender else 1)
    require(all(type(trial[k]) is int and trial[k] == n for k, n in counts.items()), "role_counts")
    require(trial["project_name_sha256"] == PROJECT and first.positive(trial["transfer_bytes"])
            and trial["transfer_bytes"] <= 8192, "fixture")
    start, end = ticks(lab["started"]), ticks(lab["finished"])
    require(first.positive(trial["elapsed_ms"]) and first.positive(lab["job_ms"])
            and trial["elapsed_ms"] <= lab["job_ms"] and lab["job_ms"] * 10_000 <= end - start, "duration")
    return trial, digests, start, end, lab["job_ms"]


def verify(package, sender_lab, sender, receiver_lab, receiver):
    a, left, _, stop, first_job = role_inputs(package, sender_lab, sender, "sender")
    b, right, start, _, second_job = role_inputs(package, receiver_lab, receiver, "receiver")
    require(stop <= start, "overlapping_guests")
    require(a["transfer_sha256"] == b["transfer_sha256"] and a["transfer_bytes"] == b["transfer_bytes"]
            and a["project_ref_sha256"] == a["transfer_project_ref_sha256"] == b["transfer_project_ref_sha256"]
            and b["project_ref_sha256"] != a["project_ref_sha256"], "transfer_binding")
    receipts = dict(package_report=left["package_report"], sender_lab=left["lab"], sender=left["exercise"],
                    receiver_lab=right["lab"], receiver=right["exercise"])
    hashes = [*receipts.values(), *(first.MOVE_PACKAGE[k] for k in first.PACKAGE_HASHES), PROJECT,
              DRIVER_SHA256, a["node_sha256"], a["transfer_sha256"], a["project_ref_sha256"], b["project_ref_sha256"],
              a["nonce_sha256"], b["nonce_sha256"]]
    require(all(type(h) is str and re.fullmatch("[0-9a-f]{64}", h) and h != "0" * 64 for h in hashes)
            and len(set(hashes)) == len(hashes), "digest_or_reused_marker")
    return {
        "schema": SCHEMA, "result": "PASS", "version": "0.1.4", "exercise": FORMAT,
        "session": "guest-local-system", "context": "offline-session-zero", "receipt_sha256": receipts,
        "driver_sha256": DRIVER_SHA256, "distinct_run_markers": True, "non_overlapping": True,
        "offline_boundaries": True, "both_guests_stopped": True, "same_name_distinct_project_refs": True,
        "transfer_digest_and_length_match": True, "unverified_notes_imported": b["imported_events"],
        **{k: False for k in move.FALSE_FIELDS},
        "roles": {r["role"]: dict(checks=len(r["checks"]), versions=r["versions"], elapsed_ms=r["elapsed_ms"],
                                  job_ms=job, launches=r["launches"], quit_count=r["quit_count"])
                  for r, job in ((a, first_job), (b, second_job))},
        "scope": "Two reported offline Windows Sandbox sessions using the portable desktop and a synthetic handoff.",
        "limits": [
            "Folder and JSON pickers were automated. No ordinary user, separate physical machines or live provider.",
            "One unverified note was imported. No source files or native session were transferred.",
            "The five receipts cannot prove transfer contents, authenticity, absence of replay or continuous isolation.",
        ],
    }


def review(argv):
    require(len(argv) == 8 and argv[0] == "--package-report" and argv[2] == "--sender"
            and argv[5] == "--receiver", "arguments")
    names = [argv[i] for i in (1, 3, 4, 6, 7)]
    require(all(n and not n.startswith("-") for n in names), "arguments")
    paths = [Path(n) for n in names]
    require(len({p.absolute() for p in paths}) == 5, "distinct_inputs")
    return verify(*(first.read(p) for p in paths))


def main(argv=None):
    return window.render(SCHEMA, review, argv)


if __name__ == "__main__":
    raise SystemExit(main())
