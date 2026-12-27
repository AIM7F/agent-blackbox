"""Verify the fixed initial 0.1.1 Windows summaries offline.

    python -I -B acceptance/verify_patch.py --self-test
    python -I -B acceptance/verify_patch.py --match-source

Only the named public receipts are inputs. Optional matching reads the repository's
Python service sources as data. No app, provider, VM or test from a receipt runs.
"""
from __future__ import annotations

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
VERSION = "0.1.1"
SOURCE = "a7a88612f1bbcaf8e5aaec52a4f4848f9f893e2dc8d493900bcc471583930c44"
INSTALLER = "4c61676025d082cc9bbbadf908d2cc0cf34bfaf56699a77e7b4c9407513821d5"
ASSETS = "2f664111edc5c02ae363e813479726cef4f49c79e743a1ace45d8d464cf96e9b"
# Pin this particular collection, including standalone receipts without product hashes.
RECORD_SET = "e531301ddb04641834427f0d346d631b17ab5544b2b9668c3d44476abc0f6be0"
CONTENTS = "55730993f95531b01af4c38a102a9de44390f5dd617e39c60420a3bddfe7dd00"
UI = {
    "ui-notice": (7, "40a88c1ce73688a47e0f6557808a48ad463968121fbfa2bd6f3c292f4d7b6812"),
    "ui-pending": (9, "b9d30cc45ac12ccf9e1f70a808de11933e963ca660b71c582cf6668bfddcc0d9"),
    "ui-recovery": (19, "ed4e837b938fba604b540cb7ca2c0cfd27b395717a1e6c54ac2f8c8839a8dd6a"),
    "ui-requirements": (5, "0a52ec3b452cd69b1d026f8cd95b48cf3e96bc80e2d48697bca64db0c89a10bd"),
    "ui-selection": (7, "91e859dd63abaa740daa6f855d5089367c58f81946443dc8b040ae189d9c98b6"),
    "ui-states": (29, "6370b4bb5e3c4bfdb5d91f4805f1f410add562d8242deb942882b404f2ee5bb2"),
}
FIXED = ("package", "source", "packed", "guest", "application-restart", "first-use",
         "first-use-review", "multi", "privacy", *UI)


def fingerprint(data):
    return sha256(json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def read_records():
    rows, hashes = {}, {}
    for key in FIXED:
        rows[key], hashes[key] = prior.verify_soak.read(prior.FOLDER / f"windows-patch-{key}.json")
    return rows, hashes


def inspect_services(rows, *, version, installer, source):
    """Shared package, service and round-trip invariants. Callers pin the build."""
    package = rows["package"]
    prior.delivery_checks._fields(package, version=version, installer_sha256=installer,
                                 result="PASS", service_smoke="passed", source="git-index")
    equal([package[k] for k in ("files", "portable_members", "asar_members", "python_sources")],
          [151, 153, 9, 32])
    require(all(prior.verify_soak.digest(package[k]) for k in prior.delivery_checks.HASHES))
    require(len({package[k] for k in prior.delivery_checks.HASHES}) == 4)
    require(all(prior.verify_soak.count(package[k], 1) for k in
                ("installer_bytes", "portable_bytes", "unpacked_bytes")))
    require(max(package["installer_bytes"], package["portable_bytes"]) < package["unpacked_bytes"])
    for key in ("source", "packed"):
        service = rows[key]
        prior.delivery_checks._service(service, source, key == "packed")
        require(len(service["cases"]) == 21 and "cleanup_warning" not in service)
        equal(service["limits"], list(prior.verify_soak.SCOPES))
        equal(service["storage_scan"], dict(files=26, databases=13, rows=4481, decompressed_blocks=109))
    equal(rows["source"]["host"], rows["packed"]["host"])
    privacy = rows["privacy"]
    prior.delivery_checks._fields(
        privacy, schema="agent-blackbox.privacy-roundtrip.v1", result="PASS", check="complete",
        registry_wal_scanned=True, no_sentinel_found=True, fully_withheld_notes=0, log_files=0,
        adapters=["codex", "claude", "gemini"], exports=12, imports=3, formats=13,
        controls_preserved=dict(events=3, json=3, markdown=3),
        storage=dict(files=10, databases=5, rows=126, decompressed_blocks=4),
    )
    require(privacy["scope"].startswith("Synthetic source service.") and "No desktop or provider traffic." in
            privacy["scope"])


def inspect_guest(rows, *, unit_total):
    require(prior.verify_soak.count(unit_total, 1))
    prior.delivery_checks._guest(rows["guest"], rows["package"], unit_total)
    prior.delivery_checks._restart(rows["application-restart"])
    require(rows["guest"]["evidence_sha256"] != rows["application-restart"]["evidence_sha256"])


def inspect_portable(rows, hashes, *, version):
    package = rows["package"]
    first = prior.verify_first_use.verify(package, rows["first-use"], version=version)
    first["receipt_sha256"] = {"package_report": hashes["package"], "first_use": hashes["first-use"]}
    equal(first, rows["first-use-review"])
    prior.multi_receipt.inspect_multi(rows["multi"], package, version=version)


def inspect_ui(rows, *, ui, assets):
    resources = rows["ui-notice"]["ui_sha256"]
    require(fingerprint(resources) == assets)
    for key, (size, expected) in ui.items():
        row = rows[key]
        fixture = {"ui-beginner": "synthetic IPC, single-use picker grants",
                   "ui-pending": "synthetic IPC and virtual clock",
                   "ui-requirements": "synthetic read-only IPC"}.get(key, "synthetic IPC")
        equal(row["format"], "agent-blackbox.renderer-" + key[3:] + ".v1")
        equal([row["status"], row["fixture"], row["unexpectedRequests"]], ["PASS", fixture, 0])
        equal(row["ui_sha256"], resources)
        equal(row["browser"], rows["ui-notice"]["browser"])
        require(len(row["checks"]) == size and fingerprint(row["checks"]) == expected)
        if key in {"ui-notice", "ui-pending", "ui-beginner"}:
            require(prior.verify_soak.utc(row["started"]) < prior.verify_soak.utc(row["finished"]))
    equal(rows["ui-states"]["liveProvider"], False)
    equal(rows["ui-states"]["startup"], "not modified")
    equal(rows["ui-requirements"]["liveProvider"], False)
    equal(rows["ui-requirements"]["unexpectedIpc"], 0)
    equal(rows["ui-pending"]["peak_reads"], 1)
    equal(rows["ui-pending"]["retry_ms"], [1000, 2000, 4000, 5000, 5000])


def inspect_set(rows, hashes, names):
    require(set(rows) == set(hashes) == set(names))
    require(all(prior.verify_soak.digest(h) for h in hashes.values()) and len(set(hashes.values())) == len(names))


def inspect_backend(rows):
    inspect_services(rows, version=VERSION, installer=INSTALLER, source=SOURCE)
    inspect_guest(rows, unit_total=340)


def inspect_desktop(rows, hashes):
    inspect_portable(rows, hashes, version=VERSION)
    inspect_ui(rows, ui=UI, assets=ASSETS)


def inspect(rows, hashes):
    inspect_set(rows, hashes, FIXED)
    inspect_backend(rows)
    inspect_desktop(rows, hashes)


def check_fingerprints(rows, hashes, *, record_set, contents, source, match_source):
    require(type(match_source) is bool)
    equal(fingerprint(hashes), record_set)
    equal(fingerprint(rows), contents)
    if match_source:
        equal(prior.source_digest(), source)


def summary(rows, *, schema, version, ui, record_set, match_source, scope):
    return {
        "schema": schema, "result": "PASS", "version": version,
        "receipts": len(rows), "record_set_sha256": record_set,
        "current_python_matches": True if match_source else None,
        "service_checks": {k: len(rows[k]["cases"]) for k in ("source", "packed")},
        "guest_tests": rows["guest"]["unit_counts"]["successful"],
        "headless_relaunch_versions": rows["application-restart"]["counts"]["versions"][:],
        "automated_first_use_actions": rows["first-use"]["first_use"]["primary_actions"],
        "automated_projects_reopened": rows["multi"]["multi_project"]["reopened_projects"],
        "renderer_suites": len(ui), "renderer_checks": sum(len(rows[k]["checks"]) for k in ui),
        "synthetic_privacy_formats": rows["privacy"]["formats"],
        "scope": scope,
        "limits": [
            "Installer testing used guest LocalSystem in Session 0. The restart summary has no installer hash.",
            "First use and two projects used automated portable desktop runs with substituted file pickers.",
            "The renderer suites used synthetic IPC. Their shared asset hashes do not bind them to a package.",
            "Privacy samples have no source or package digest. They cannot establish universal secret filtering.",
            "Optional source matching covers the Python service files only.",
        ],
    }


def verify(rows, hashes, *, match_source=False):
    inspect(rows, hashes)
    check_fingerprints(rows, hashes, record_set=RECORD_SET, contents=CONTENTS, source=SOURCE,
                       match_source=match_source)
    return summary(rows, schema="agent-blackbox.patch-check.v1", version=VERSION, ui=UI,
                   record_set=RECORD_SET, match_source=match_source,
                   scope="Consistency of the initial 0.1.1 Windows records only. No receipt authentication, "
                         "live agents, upgrades, long runs, OS reboot, interactive installer or human usability claims.")


def negative_controls(rows, names, ui):
    changes = [(k, "", None) for k in names] + [
        ("package", "version", "0.1.0"), ("package", "installer_sha256", "f"*64),
        ("guest", "payload.version", "0.1.0"), ("guest", "unit_counts.successful", 0),
        ("guest", "unit_counts.skip_count", False), ("guest", "strict_gui_result", "PASS"),
        ("guest", "git_fixture.calls.commit", True), ("guest", "checks.payload_matches_package", False),
        ("application-restart", "counts.versions", [2, 3, 3]), ("application-restart", "counts.forced_exits", True),
        ("application-restart", "checks.same_guest_run", False),
        ("source", "source_sha256", "0"*64), ("packed", "source_sha256", "1"*64),
        ("source", "frozen_source", False), ("packed", "storage_scan.decompressed_blocks", 0),
        ("packed", "cases", rows["packed"]["cases"][:-1]), ("packed", "cleanup_warning", "failed"),
        ("first-use", "provider_launch_requested", True), ("first-use-review", "receipt_sha256", {}),
        ("first-use-review", "first_use.reopened_versions", 1), ("multi", "quit_count", 1),
        ("multi", "tree_digest", "c"*64), ("multi", "multi_project.imported_events", True),
        ("privacy", "controls_preserved.events", 2), ("privacy", "registry_wal_scanned", False),
        ("privacy", "no_sentinel_found", 1), ("privacy", "log_files", False),
        ("ui-pending", "retry_ms", [1000]), ("ui-pending", "peak_reads", True),
        ("ui-states", "startup", "modified"), ("ui-requirements", "unexpectedIpc", False),
        ("ui-states", "liveProvider", True), ("ui-requirements", "liveProvider", True),
    ]
    for key in ui:
        changes.extend([(key, "checks", rows[key]["checks"][::-1]), (key, "ui_sha256", {}),
                        (key, "unexpectedRequests", False)])
    return changes


def check_rejections(rows, hashes, changes, inspect_records):
    """Check substantive assertions without relying on the fixed set fingerprints."""
    inspect_records(rows, hashes)
    for key, field, value in changes:
        changed = rows.copy()
        if field:
            item = changed[key] = deepcopy(rows[key])
            *parts, last = field.split(".")
            for part in parts:
                item = item[part]
            item[last] = value
        else:
            del changed[key]
        try:
            inspect_records(changed, hashes)
        except prior.INVALID:
            continue
        raise ValueError("unexpected_acceptance")
    return len(changes)


def reject_changes(rows, hashes):
    return check_rejections(rows, hashes, negative_controls(rows, FIXED, UI), inspect)


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument("--self-test", action="store_true", help="Reject in-memory changes to the public summaries.")
    cli.add_argument("--match-source", action="store_true", help="Require the tested Python service sources.")
    args = cli.parse_args(argv)
    try:
        rows, hashes = read_records()
        result = verify(rows, hashes, match_source=args.match_source)
        if args.self_test:
            result["rejected_in_memory_changes"] = reject_changes(rows, hashes)
    except prior.INVALID:
        result = {"result": "FAIL", "reason": "Missing, unreadable or inconsistent 0.1.1 receipts or source."}
    print(json.dumps(result, indent=2))
    return int(result["result"] != "PASS")


if __name__ == "__main__":
    raise SystemExit(main())
