"""Read-only verifier of the fixed 0.1.2 Windows consent and recovery evidence.

    python -I -B acceptance/verify_consent.py --self-test
    python -I -B acceptance/verify_consent.py --match-source

Only named public JSON records are opened by default. Optional source matching
reads the Python service files as data. No trial, installer, agent or VM runs.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

if __package__:
    from . import verify_patch as patch
else:
    sys.path.insert(0, str(Path(__file__).absolute().parent))
    import verify_patch as patch

prior, require, equal = patch.prior, patch.require, patch.equal
VERSION = "0.1.2"
SOURCE = "d591cbb934f94e1890912d04270ea6df4767364b488bb0c0493ab25cbf465887"
INSTALLER = "8adc308d2c335bc256bd61bd067ea6b509ede9deecea1f3c45c83187ddfc74c4"
PORTABLE = "f4fd7eed2091df5502d64350bc2a4dd2af6b40865e7479abc6b434dd9b5755a8"
ASSETS = "30e18e3693aed5ce1b47e6385193cb69dd64f49db372a5b82143d75f67a3ac94"
UI = {
    **patch.UI,
    "ui-beginner": (12, "11f5dcff677f8f90064552ab5c5b166e496c19b83b481596c36ac5ae9492c1be"),
    "ui-requirements": (6, "f6aafc066454ba06a28a5843607a8237cd70cb1a210d37125a2b59f1500f9dc5"),
}
BOUNDARIES = {
    "account": (8, "217e85d89f28c3fbf863b9a5cb94930638453c512412409111a9aa57fd677eb6"),
    "queue": (8, "636dba3151bf9fd10b51d47514f7574e4a7a5268b126b323a093129461e287e6"),
    "transfer": (6, "0037f3323fbcbf7687bb1782d99f258c61d3d578abb66e0ef2210f14fbe72306"),
}
PREVIOUS = {
    "audit": ("0.1.0", "fc853e22d13acee22c6070d0cb6a940212ebe3e5e567c26c6a638b6583cca892",
              "5626b34c963c4d698db135556b2ecab6b900d7a06fce2fad83596ea0ff8695b6"),
    "patch": (patch.VERSION, "29c2474e1f3eb8ba89856c62fd1fa8c41f6a4eb0b782cfada08d41088044394f", patch.SOURCE),
}
UPGRADE_STEPS = """
    earlier_runtime_saved_two_versions paused_edit_and_decision_survive_earlier_reopen
    upgrade_preserves_pause_history_and_decision prior_versions_read_excluded_note_stays_hidden
    explicit_resume_captures_paused_edit consent_backup_and_one_file_restore
    reopened_library_backup_and_untouched_hours restored_backup_and_reopened_paused_library
""".split()
BASE = ("package", "source", "packed", "boundaries", "privacy", "rapid", "spaced", *UI)
FIXED = (*BASE, "guest", "application-restart", "first-use", "first-use-review", "multi",
         "upgrade-audit", "upgrade-patch")
EXCLUDED = ("guest-incomplete", "guest-timeout", "guest-failures", "guest-precheck", "guest-repeat")
# Only the 21 selected summaries contribute to the verdict. Pin both the exact
# file digests and the structured values supplied to verify().
GUEST_TESTS = 349
RECORD_SET = "1ba6a5b25ebed7818a07ef84545e513125f8ee8568aa3ec7f44442348e3a0b5b"
CONTENTS = "230101ce694a014fc9c2bbb93cc37556a108392e5d3beacf5d9c3cbf84148f2c"


def read_records(*, base_only=False):
    rows, hashes = {}, {}
    for name in BASE if base_only else FIXED:
        rows[name], hashes[name] = prior.verify_soak.read(prior.FOLDER / f"windows-consent-{name}.json")
    return rows, hashes


def inspect_boundaries(row):
    equal([row["schema"], row["result"], row["source_sha256"]],
          ["agent-blackbox.boundaries.v1", "PASS", SOURCE])
    require(prior.verify_soak.utc(row["started"]) < prior.verify_soak.utc(row["finished"]))
    require("No provider, human or live-account claim." in row["scope"])
    equal(row["checks"], {
        role: dict(result="PASS", test_sha256=test_hash, planned=n, methods=n,
                   failures_including_subtests=0, errors=0, skipped=0, expected_failures=0, unexpected_successes=0)
        for role, (n, test_hash) in BOUNDARIES.items()
    })


def inspect_writes(row, *, rounds):
    # These are source-mode trials. The earlier release's packaged write results cannot substitute.
    delay = 4000 if rounds == 1 else 0
    require(prior.verify_soak.count(row["elapsed_ms"], max(1, 4 * delay)))
    equal(row, dict(
        schema="agent-blackbox.rapid-edits.v1", stage="complete", result="PASS", source_sha256=SOURCE,
        scope="Windows synthetic fixture with timestamps set back to the first write of each batch.",
        mode="source-process", rounds=rounds, writes_per_round=5, writes=5*rounds, snapshots=5*rounds,
        identical_stamp_pairs=4*rounds, missing=0, wrong_bytes=0, pagination_matches=rounds,
        stable_polls=rounds, elapsed_ms=row["elapsed_ms"], **({"delay_between_writes_ms": delay} if delay else {}),
    ))


def inspect_base(rows, hashes):
    patch.inspect_set(rows, hashes, BASE)
    patch.inspect_services(rows, version=VERSION, installer=INSTALLER, source=SOURCE)
    equal(rows["package"]["portable_sha256"], PORTABLE)
    inspect_boundaries(rows["boundaries"])
    inspect_writes(rows["rapid"], rounds=12)
    inspect_writes(rows["spaced"], rounds=1)
    patch.inspect_ui(rows, ui=UI, assets=ASSETS)
    prior.delivery_checks._fields(rows["ui-beginner"], source_version=VERSION, liveProvider=False,
                                  unexpectedIpc=0, failures=[], rejected_replays=[])


def inspect_upgrade(row, origin):
    version, archive, source = PREVIOUS[origin]
    equal(row, dict(
        schema="agent-blackbox.upgrade.v1", result="PASS", stage="complete", checks=UPGRADE_STEPS,
        transition=origin + "-to-consent", previous_version=version, updated_version=VERSION,
        previous_zip=archive, updated_zip=PORTABLE, previous_source=source, updated_source=SOURCE,
        scope="Synthetic library and private IPC with packaged runtimes. No user database or provider. "
              "Older records remain on disk. This is not a retroactive secret purge.",
    ))


def inspect(rows, hashes):
    patch.inspect_set(rows, hashes, FIXED)
    inspect_base({k: rows[k] for k in BASE}, {k: hashes[k] for k in BASE})
    patch.inspect_guest(rows, unit_total=GUEST_TESTS)
    patch.inspect_portable(rows, hashes, version=VERSION)
    for origin in PREVIOUS:
        inspect_upgrade(rows["upgrade-" + origin], origin)


def verify(rows, hashes, *, match_source=False):
    inspect(rows, hashes)
    patch.check_fingerprints(rows, hashes, record_set=RECORD_SET, contents=CONTENTS, source=SOURCE,
                             match_source=match_source)
    result = patch.summary(
        rows, schema="agent-blackbox.consent-check.v1", version=VERSION, ui=UI,
        record_set=RECORD_SET, match_source=match_source,
        scope="Consistency of the selected 0.1.2 Windows records only. No receipt authentication, "
              "live agents, long runs, OS reboot, interactive installer or human usability claims.",
    )
    result["boundary_methods"] = {k: v["methods"] for k, v in rows["boundaries"]["checks"].items()}
    result["source_write_snapshots"] = {k: rows[k]["snapshots"] for k in ("rapid", "spaced")}
    result["synthetic_upgrade_origins"] = [rows["upgrade-" + k]["previous_version"] for k in PREVIOUS]
    result["excluded_attempts"] = list(EXCLUDED)
    result["limits"].extend([
        "Failed or incomplete attempts, including a failed repeat, are excluded. "
        "The guest count describes one successful run and does not establish repeatability.",
        "The guest summary reports counts, not guest RAM or individual test file hashes.",
        "Account boundaries used synthetic inputs. Upgrades used synthetic libraries and packaged runtimes.",
        "Rapid and spaced writes used the source service with a scan after each write.",
    ])
    return result


def reject_changes(rows, hashes, *, base_only=False):
    changes = patch.negative_controls(rows, BASE if base_only else FIXED, UI)
    changes.extend([
        ("package", "portable_sha256", PREVIOUS["audit"][1]),
        ("boundaries", "source_sha256", patch.SOURCE), ("boundaries", "checks.queue.methods", 7),
        ("boundaries", "checks.transfer.skipped", False), ("boundaries", "checks.account.errors", 1),
        ("boundaries", "checks.queue.test_sha256", BOUNDARIES["account"][1]),
        ("rapid", "mode", "packaged-interpreter"), ("rapid", "snapshots", 59), ("rapid", "wrong_bytes", False),
        ("spaced", "rounds", True), ("spaced", "elapsed_ms", 15999), ("spaced", "delay_between_writes_ms", 0),
        ("ui-beginner", "source_version", patch.VERSION), ("ui-beginner", "liveProvider", 0),
        ("ui-beginner", "unexpectedIpc", False), ("ui-beginner", "failures", ["fail"]),
        ("ui-beginner", "rejected_replays", ["replay"]),
    ])
    if base_only:
        changes = [c for c in changes if c[0] in BASE]
        return patch.check_rejections(rows, hashes, changes, inspect_base)
    changes.extend([
        ("guest", "unit_counts.successful", 344), ("guest", "unit_counts.planned", 340),
        ("guest", "unit_counts.tests_run", 349.0), ("guest", "unit_counts.skip_count", 1),
    ])
    for origin in PREVIOUS:
        name = "upgrade-" + origin
        other = "patch" if origin == "audit" else "audit"
        changes.extend([(name, "previous_zip", PREVIOUS[other][1]), (name, "updated_source", PREVIOUS[origin][2]),
                        (name, "checks", UPGRADE_STEPS[:-1]), (name, "stage", "reopen")])
    return patch.check_rejections(rows, hashes, changes, inspect)


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument("--self-test", action="store_true", help="Reject in-memory changes to the summaries.")
    cli.add_argument("--match-source", action="store_true", help="Require the tested Python service sources.")
    args = cli.parse_args(argv)
    try:
        rows, hashes = read_records()
        result = verify(rows, hashes, match_source=args.match_source)
        if args.self_test:
            result["rejected_in_memory_changes"] = reject_changes(rows, hashes)
    except prior.INVALID:
        result = {"result": "FAIL", "reason": "Missing, unreadable or inconsistent 0.1.2 receipts or source."}
    print(json.dumps(result, indent=2))
    return int(result["result"] != "PASS")


if __name__ == "__main__":
    raise SystemExit(main())
