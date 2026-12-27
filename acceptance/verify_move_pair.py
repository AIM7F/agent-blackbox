"""Check two independent offline Windows 0.1.4 installation receipts against this checkout.

    python -I -B acceptance/verify_move_pair.py --package-report docs/acceptance-results/windows-move-package.json \
        --run first/report.json first/input/unit.zip --run second/report.json second/input/unit.zip

Read-only. Never extract, import or run guest inputs. This verifies recorded
evidence, not the origin of the receipts or the hardware behind a guest.
"""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

if __package__:
    from . import delivery_guest as audit, verify_archive_pair as archive
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import delivery_guest as audit
    import verify_archive_pair as archive

guest, stage, previous = audit.guest, audit.stage, audit.previous
require, delivery = previous.require, previous.delivery_checks
ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "agent-blackbox.move-pair.v1"
VERSION = "0.1.4"
TOTAL = 443
# Review pins identify the inputs only. There is no allowlist of run IDs,
# timestamps, nonces, history keys, report digests or raw timestamped ZIPs.
PACKAGE_SHA = "8fc72e9df50261450a1c00944fb7e142655bfbcb311408306acd02c1cffb7e64"
INSTALLER = "fab73b81e4fd5fa1c80bdf42481f24d8e664ed7e4d64eaac61ccf71fa57f131a"
PORTABLE = "4953492bd13fb9296c67820a092711081e3163c9b017b99d1b2f4d906c95f1ac"
HELPER_CONTENTS = "f60b1463deceab9cc1ac287be86300e16a3c9ae0be53d6e557d4a6fd9881a96a"
UNIT_CONTENTS = "b39b4a60544f02379e9fddc97587834b6802d1a40f26b86b91cae5fc94f8919d"
UNINSTALLER = "30ebf6da238360480ab42db15b7e44d7379a35d54e89ad61f5ef52a0de27675e"


def check_package(raw):
    require(sha256(raw).hexdigest() == PACKAGE_SHA)
    package = audit.document(raw)
    require(package.keys() == audit.PACKAGE_KEYS)
    delivery._fields(package, version=VERSION, result="PASS", source="git-index", service_smoke="passed",
                     files=151, portable_members=153, python_sources=32, asar_members=10,
                     installer_sha256=INSTALLER, portable_sha256=PORTABLE)
    hashes = [package[k] for k in audit.DIGESTS] + [archive.RUNTIME, UNINSTALLER]
    require(all(guest.digest(h) for h in hashes) and len(set(hashes)) == len(hashes))
    require(all(guest.number(package[k], 1) for k in audit.COUNTS)
            and audit.MIN_INSTALLER <= package["installer_bytes"] <= 200 * audit.MIB
            and package["portable_bytes"] <= 550 * audit.MIB
            and max(package["installer_bytes"], package["portable_bytes"]) < package["unpacked_bytes"])
    return package


def current_sources():
    """The staged files are Git blobs. Only allow a checkout's text line-ending conversion."""
    require(stage.WINDOWS_VERSION == guest.WINDOWS_SUITE["version"] == VERSION
            and len(guest.WINDOWS_CASES) == len(stage.MODULES) == 26
            and guest.WINDOWS_CASES.keys() == {"test_" + name for name in stage.MODULES}
            and sum(guest.WINDOWS_CASES.values()) == TOTAL
            and len(audit.MEMBERS) == len(set(audit.MEMBERS)) == 61
            and len(stage.BACKEND) == 32 and len(audit.HELPERS) == 6
            and stage.GIT_TEST == guest.GIT_CASE and stage.GIT_MANIFEST == guest.GIT_MANIFEST
            and stage.POSIX_ONLY == {"tests/test_publish_portability.py"}
            and not stage.POSIX_ONLY.intersection(audit.MEMBERS))
    def read(name):
        path = ROOT / name
        return previous.read_file(path, path.suffix, 2 * audit.MIB)

    stage.check_version(read)
    helpers = {name: sha256(read("acceptance/" + name)).hexdigest() for name in audit.HELPERS}
    require(previous.manifest(helpers) == HELPER_CONTENTS and helpers["guest_tests.py"] == guest.WINDOWS_HELPER)
    sources = {n: stage.normalized(read(n)) for n in stage.WINDOWS_FIXTURES | stage.BACKEND | stage.POSIX_ONLY}
    return helpers, sources


def inspect(proof, digest, package, helpers):
    """Keep the exact headless shape, including this release's additional Windows suite label."""
    require(proof.keys() == previous.HOST_FIELDS)
    delivery._fields(proof, result="PASS", core_result="PASS", stopped=True, units_requested=True,
                     network="Disable", input_read_only=True, requested_memory_mb=4096,
                     entry="session-zero", session="guest-local-system")
    worker = proof["worker_status"]
    require(worker == {"status": "running"} or
            (worker == {"status": "zero", "exit_code": 0} and guest.success(worker["exit_code"])))
    files = proof["artifacts"]
    require(files.keys() == previous.ARTIFACTS and all(guest.digest(v) for v in files.values())
            and len(set(files.values())) == len(files) and files["runtime"] == archive.RUNTIME
            and {n: files[n] for n in audit.HELPERS} == helpers)
    host, service, unit = proof["guest"], proof["offline_service"], proof["unit_suite"]
    require(host.keys() == {"result", "nonce_sha256", "stage", "checks", "details"}
            and host["checks"].keys() == archive.CHECKS and host["details"].keys() == archive.DETAILS)
    require(service.keys() == archive.SERVICE_FIELDS and service["checks"].keys() == guest.core_checks(proof)
            and service["network_verification"] == "external_vm_configuration_required")
    require(unit.keys() == archive.UNIT_FIELDS | {"windows_suite"}
            and unit["checks"].keys() == {"offline_at_start", "offline_at_end", "runtime_and_source", "suite_complete"}
            and guest.suite_matches(unit, files, version=VERSION))
    delivery._same(proof["unit_summary"], dict(result="PASS", planned=TOTAL, tests_run=TOTAL,
                                               passed=TOTAL, failures=0, errors=0, skips=0))
    require(proof["history"].keys() == {"seed", "reopen"} and all(
        row.keys() == {"phase", "nonce_sha256", "binding", "versions", "verified", "at"}
        for row in proof["history"].values()))
    require(all(row.keys() == {"schema", "phase", "result", "nonce_sha256", "portable_sha256",
                               "desktop_sha256", "uninstaller_sha256", "files", "tree_digest"}
                for row in proof["payload"].values()))
    review = guest.assess_service(proof, headless=True, require_git=True)
    payload = guest.verify_payload(proof, package)
    require(payload and payload["uninstaller_sha256"] == UNINSTALLER)
    flags = guest.bound_ownership_flags(proof)
    review["checks"]["payload_matches_package"] = True
    review.update(payload=payload, evidence_sha256=digest, portable_diagnostics_bound=flags is not None,
                  portable_diagnostics=flags)
    delivery._guest(review, package, TOTAL)
    return previous.timeline(proof)


def verify(package_path, runs):
    require(len(runs) == 2 and all(len(pair) == 2 for pair in runs))
    require(len({p.absolute() for p in [package_path, *(p for pair in runs for p in pair)]}) == 5)
    package = check_package(previous.read_file(package_path, ".json", 32768))
    helpers, sources = current_sources()
    records, intervals, identities = [], [], set()
    for report, archive_path in runs:
        raw = previous.read_file(report, ".json", 262144)
        proof, digest = audit.document(raw), sha256(raw).hexdigest()
        intervals.append(inspect(proof, digest, package, helpers))
        zip_sha = proof["artifacts"]["unit.zip"]
        unit = previous.read_file(archive_path, ".zip", 8 * audit.MIB)
        require(audit.unit_archive(unit, zip_sha, sources) == UNIT_CONTENTS)
        identities.update((digest, proof["guest"]["nonce_sha256"], proof["history"]["seed"]["binding"], zip_sha))
        records.append(dict(receipt_sha256=digest, unit_zip_sha256=zip_sha,
                            service_checks=len(proof["offline_service"]["checks"]),
                            passed=proof["unit_summary"]["passed"], skipped=proof["unit_summary"]["skips"],
                            disposed=proof["stopped"]))
    require(intervals[0][1] <= intervals[1][0] and len(identities) == 8)
    return {
        "schema": SCHEMA, "version": VERSION, "result": "PASS", "package_report_sha256": PACKAGE_SHA,
        **{k: package[k] for k in delivery.HASHES}, "uninstaller_sha256": UNINSTALLER,
        "runtime_sha256": archive.RUNTIME, "session": "guest-local-system", "entry": "session-zero",
        "requested_memory_mb": 4096, "network": "Disable", "runs": records,
        "unit_entries": len(audit.MEMBERS), "windows_modules": len(guest.WINDOWS_CASES),
        "unit_content_sha256": UNIT_CONTENTS, "helper_content_sha256": HELPER_CONTENTS,
        "backend_sha256": previous.manifest({n: sources[n] for n in stage.BACKEND}),
        "fixture_sha256": previous.manifest({n: sources[n] for n in stage.WINDOWS_FIXTURES}),
        "git_fixture": guest.GIT_MANIFEST, "distinct_runs": True, "non_overlapping": True,
        "same_unit_contents": True,
        "scope": "Consistency of two offline Session 0 installation records. Earlier failures stand. "
                 "No receipt authentication, measured RAM, continuous network observation, "
                 "interactive UI, ordinary user, POSIX or live provider claim.",
    }


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError("arguments")


def main(argv=None):
    parser = Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--package-report", type=Path, required=True, action="append")
    parser.add_argument("--run", nargs=2, type=Path, required=True, action="append",
                        metavar=("REPORT", "UNIT_ZIP"), help="Supply twice in chronological order.")
    try:
        args = parser.parse_args(argv)
        require(len(args.package_report) == 1)
        result = verify(args.package_report[0], args.run)
    except archive.INVALID:
        result = {"schema": SCHEMA, "result": "FAIL",
                  "reason": "Missing, unsafe, inconsistent or unsuccessful Windows pair evidence."}
    print(json.dumps(result, indent=2))
    return int(result["result"] != "PASS")


if __name__ == "__main__":
    sys.exit(main())
