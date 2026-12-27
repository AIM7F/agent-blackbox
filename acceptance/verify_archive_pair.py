"""Verify two distinct 0.1.3 offline Session 0 runs against the reviewed code and package.

    python -I -B acceptance/verify_archive_pair.py --package-report check-package-013.json \
        --run first/report.json first/input/unit.zip --run second/report.json second/input/unit.zip

Read-only. No Git, Sandbox or guest process is started. Never extract or import
ZIP entries. The original 0.1.2 pins and verifier remain separate.
"""
from __future__ import annotations

import argparse
import ast
from datetime import datetime
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import struct
import sys
from typing import NamedTuple
from zipfile import ZipFile, ZipInfo, ZIP_STORED

if __package__:
    from . import guest_tests as staging, verify_guest_repeats as previous
else:
    sys.path.insert(0, str(Path(__file__).absolute().parent))
    import guest_tests as staging
    import verify_guest_repeats as previous


guest, delivery = previous.guest, previous.delivery_checks
require, parse, manifest = previous.require, previous.verify_soak.parse, previous.manifest
MIB = previous.MIB
ROOT = Path(__file__).absolute().parents[1]
FORMAT = "agent-blackbox.archive-pair.v1"
VERSION = "0.1.3"
TOTAL = 349 + 11
# Fixed review inputs. Neither report.json nor the raw timestamped archives
# are pinned, so new independent runs of the exact same build are verifiable.
# Exact UTF-8, LF receipt committed in docs/acceptance-results. Windows
# console captures can use UTF-16 and must not replace this reference file.
PACKAGE_SHA = "bcde25eff9e2a674edfa5a3cdfe9c372a7022f7d3e86c103d6f9437040b31452"
UNIT_CONTENTS = "d5db2215bcd749c186811ac60ed461681647e8eb81e2b2992f3c9f4bd55f8e5c"
HELPER_CONTENTS = "0a333d195087ad33d1e1af8b433615855b39d392721115bdb5237a1c0b554ced"
RUNTIME = "85b71d8c6ec1905935f74be0c9869aae198d00e98f39df699ec66f9c5a84cecd"
UNINSTALLER = "277f7f1b4b62fb4d3f26ba8a35594f2cbb33c344d8432548a76a4b3a6d70261c"
UNIT_HELPER = "a388fca08117099b7b765f223bfb94e062558f9cb7d6925f1efec25c82149439"

HELPERS = frozenset(name for name in previous.ARTIFACTS if name.startswith("guest"))
MEMBERS = (*sorted(staging.FIXTURES), "backend.json", *("tools/" + n for n in staging.GIT_FILES))
INVALID = previous.INVALID + (SyntaxError,)
UNIT_FIELDS = set("""nonce_sha256 unit_sha256 account python result passed full_pass checks stage worker_exit
    planned tests_run modules successful failures errors skipped failure_count error_count skip_count seconds
    portable_diagnostics git_fixture""".split())
SERVICE_FIELDS = set("""schema nonce_sha256 guest_account started_utc finished_utc checks passed result
    provider_launches_requested network_verification sqlite_databases_checked blocks_inflated""".split())
DETAILS = set("""os_build session_zero ui_attempted custom_destination setup_exit core_exit unit_exit seed_exit
    uninstall_exit reinstall_exit reopen_exit""".split())
CHECKS = guest.HEADLESS_CHECKS | {
    "hash_guest_payload.py", "hash_unit.zip", "hash_guest_tests.py", "unit_suite",
    "payload-installed", "runtime_installed", "payload-reinstalled", "runtime_reinstalled",
}


class Sources(NamedTuple):
    fixtures: dict[str, str]
    backend: dict[str, str]
    helpers: dict[str, str]
    modules: dict[str, int]


def current_sources():
    """Compare staged blobs to checked-out text, allowing Git's CRLF conversion only."""
    def source(name):
        path = ROOT / name
        return previous.read_file(path, path.suffix, 2 * MIB)

    require(set(MEMBERS) == previous.MEMBERS and len(MEMBERS) == 52 and len(staging.BACKEND) == 32)
    require(staging.GIT_MANIFEST == guest.GIT_MANIFEST and staging.GIT_TEST == guest.GIT_CASE)
    helpers = {n: sha256(source("acceptance/" + n)).hexdigest() for n in HELPERS}
    require(manifest(helpers) == HELPER_CONTENTS and helpers["guest_tests.py"] == UNIT_HELPER)
    fixtures, modules = {}, {}
    for name in staging.FIXTURES:
        data = source(name)
        fixtures[name] = staging.normalized(data)
        if name.startswith("tests/test_"):
            # Same counting rule as the guest, on *local* source only.
            tree = ast.parse(data.decode("utf-8"))
            modules[Path(name).stem] = sum(isinstance(node, ast.FunctionDef) and node.name.startswith("test_")
                                            for node in ast.walk(tree))
    require(modules.keys() == guest.UNIT_MODULES and sum(modules.values()) == TOTAL and min(modules.values()) > 0)
    backend = {n: staging.normalized(source(n)) for n in staging.BACKEND}
    return Sources(fixtures, backend, helpers, modules)


def check_package(raw):
    require(sha256(raw).hexdigest() == PACKAGE_SHA and PACKAGE_SHA != previous.PACKAGE_SHA)
    package = parse(raw)
    sizes = ("unpacked_bytes", "installer_bytes", "portable_bytes")
    require(package.keys() == set(delivery.HASHES + sizes) | {
        "result", "service_smoke", "source", "version", "files", "portable_members", "asar_members", "python_sources"})
    delivery._fields(package, result="PASS", service_smoke="passed", source="git-index", version=VERSION,
                     files=151, portable_members=153, asar_members=9, python_sources=32)
    hashes = [package[name] for name in delivery.HASHES] + [UNINSTALLER, RUNTIME]
    require(all(guest.digest(h) for h in hashes) and len(set(hashes)) == len(hashes))
    require(all(guest.number(package[n], 1) for n in sizes)
            and 60 * MIB <= package["installer_bytes"] <= 200 * MIB and package["portable_bytes"] <= 550 * MIB
            and max(package["installer_bytes"], package["portable_bytes"]) < package["unpacked_bytes"])
    return package


def check_bundle(raw, expected, sources):
    """Only the exact stored archive emitted by stage_inputs, except creation timestamps."""
    require(22 <= len(raw) <= 8 * MIB and sha256(raw).hexdigest() == expected)
    # Bound central directory allocation. Identical re-encoding checks both
    # headers, order, flags, local names, comments, attributes and all gaps.
    end = struct.unpack_from("<4s4H2IH", raw, len(raw) - 22)
    require(end[:5] == (b"PK\x05\x06", 0, 0, len(MEMBERS), len(MEMBERS)) and end[7] == 0)
    require(end[5] == sum(46 + len(k) for k in MEMBERS) and end[5] + end[6] == len(raw) - 22)
    # A forged ZIP64 locator could otherwise override the prior size bounds.
    require(raw[-42:-38] != b"PK\x06\x07")
    rebuilt, rows = BytesIO(), {}
    with ZipFile(BytesIO(raw)) as archive, ZipFile(rebuilt, "w") as canonical:
        require(tuple(archive.namelist()) == MEMBERS and archive.start_dir == end[6])
        for entry in archive.infolist():
            name = entry.filename
            limit = (5 if name in previous.TOOLS else 2) * MIB
            require(name == entry.orig_filename and entry.compress_type == ZIP_STORED and not entry.flag_bits
                    and 0 < entry.file_size == entry.compress_size <= limit)
            data = archive.read(entry)
            require(len(data) == entry.file_size)
            rows[name] = sha256(data).hexdigest()
            info = ZipInfo(name, datetime(*entry.date_time).timetuple()[:6])
            info.create_system = 0  # CPython on Windows
            info.external_attr = 0o600 << 16
            canonical.writestr(info, data)
            if name == "backend.json":
                require(data == json.dumps(sources.backend, sort_keys=True).encode("ascii"))
            elif name not in previous.TOOLS:
                require(staging.normalized(data) == sources.fixtures[name])
                if name == "package.json":
                    require(parse(data)["version"] == VERSION)
    require(rebuilt.getvalue() == raw and manifest(rows) == UNIT_CONTENTS)
    require(manifest({k[6:]: rows[k] for k in previous.TOOLS}) == guest.GIT_MANIFEST)
    return rows


def check_run(proof, fingerprint, package, sources):
    """Use the original lifecycle and service predicates, with this version's tighter input bindings."""
    require(proof.keys() == previous.HOST_FIELDS and guest.digest(fingerprint) and fingerprint != previous.PREVIOUS)
    delivery._fields(proof, requested_memory_mb=4096, stopped=True, entry="session-zero", network="Disable",
                     session="guest-local-system", result="PASS", core_result="PASS", units_requested=True)
    # The controller polls the worker before it stops and confirms guest disposal.
    worker = proof["worker_status"]
    require(worker == {"status": "running"} or
            (worker == {"status": "zero", "exit_code": 0} and guest.success(worker["exit_code"])))
    files = proof["artifacts"]
    require(files.keys() == previous.ARTIFACTS and all(guest.digest(h) for h in files.values())
            and len(set(files.values())) == len(files) and files["runtime"] == RUNTIME)
    require({name: files[name] for name in HELPERS} == sources.helpers)
    result, service, unit = proof["guest"], proof["offline_service"], proof["unit_suite"]
    require(result.keys() == {"result", "nonce_sha256", "stage", "checks", "details"}
            and result["details"].keys() == DETAILS and result["checks"].keys() == CHECKS)
    require(service.keys() == SERVICE_FIELDS and service["checks"].keys() == guest.core_checks(proof)
            and service["network_verification"] == "external_vm_configuration_required")
    require(unit.keys() == UNIT_FIELDS and unit["python"] == "3.13.15" and unit["checks"].keys() == {
        "offline_at_start", "offline_at_end", "runtime_and_source", "suite_complete"})
    delivery._same(unit["modules"], sources.modules)
    require(proof["history"].keys() == {"seed", "reopen"} and all(
        item.keys() == {"phase", "nonce_sha256", "binding", "versions", "verified", "at"}
        for item in proof["history"].values()))
    require(all(item.keys() == {"schema", "phase", "result", "nonce_sha256", "portable_sha256",
                                 "desktop_sha256", "uninstaller_sha256", "files", "tree_digest"}
                for item in proof["payload"].values()))
    review = guest.assess_service(proof, headless=True, require_git=True)
    payload = guest.verify_payload(proof, package)
    require(payload and payload["uninstaller_sha256"] == UNINSTALLER)
    diagnostics = guest.bound_ownership_flags(proof)
    review["checks"]["payload_matches_package"] = True
    review.update(payload=payload, evidence_sha256=fingerprint,
                  portable_diagnostics_bound=diagnostics is not None, portable_diagnostics=diagnostics)
    delivery._guest(review, package, TOTAL)
    return previous.timeline(proof)


def verify(package_path, runs):
    require(len(runs) == 2 and all(len(pair) == 2 for pair in runs))
    paths = [package_path, *(p for pair in runs for p in pair)]
    require(len({p.absolute() for p in paths}) == 5)
    package = check_package(previous.read_file(package_path, ".json", 32768))
    sources = current_sources()
    records, windows, rows, identities = [], [], [], set()
    for report, archive in runs:
        raw = previous.read_file(report, ".json", 262144)
        proof, fingerprint = parse(raw), sha256(raw).hexdigest()
        windows.append(check_run(proof, fingerprint, package, sources))
        expected = proof["artifacts"]["unit.zip"]
        rows.append(check_bundle(previous.read_file(archive, ".zip", 8 * MIB), expected, sources))
        nonce = proof["guest"]["nonce_sha256"]
        identities.update((nonce, fingerprint, proof["history"]["seed"]["binding"], expected))
        records.append({"receipt_sha256": fingerprint, "unit_zip_sha256": expected, "nonce_sha256": nonce,
                        "service_checks": len(proof["offline_service"]["checks"]),
                        "passed": proof["unit_summary"]["passed"], "skipped": proof["unit_summary"]["skips"],
                        "disposed": proof["stopped"]})
    require(windows[0][1] <= windows[1][0] and len(identities) == 8 and rows[0] == rows[1])
    return {
        "schema": FORMAT, "result": "PASS", "package_report_sha256": PACKAGE_SHA, "version": VERSION,
        **{k: package[k] for k in delivery.HASHES}, "runtime_sha256": RUNTIME, "uninstaller_sha256": UNINSTALLER,
        "entry": "session-zero", "session": "guest-local-system", "requested_memory_mb": 4096, "network": "Disable",
        "runs": records, "unit_entries": len(rows[0]), "unit_content_sha256": UNIT_CONTENTS,
        "helper_content_sha256": HELPER_CONTENTS, "backend_sha256": manifest(sources.backend),
        "fixture_sha256": manifest(sources.fixtures), "git_fixture": guest.GIT_MANIFEST,
        "distinct_runs": True, "non_overlapping": True, "same_unit_contents": True,
        "scope": "Two reported offline Session 0 runs only. Earlier failures stand. "
                 "No proof of origin, measured RAM, continuous isolation, interactive UX or live providers.",
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--package-report", type=Path, required=True)
    parser.add_argument("--run", type=Path, action="append", required=True, nargs=2,
                        metavar=("REPORT", "UNIT_ZIP"), help="Provide twice, in chronological order.")
    args = parser.parse_args(argv)
    try:
        report = verify(args.package_report, args.run)
    except INVALID:
        report = {"schema": FORMAT, "result": "FAIL",
                  "reason": "Missing, unsafe, inconsistent or unsuccessful archive pair evidence."}
    print(json.dumps(report, indent=2))
    return int(report["result"] != "PASS")


if __name__ == "__main__":
    raise SystemExit(main())
