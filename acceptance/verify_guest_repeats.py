"""Offline comparison of two fresh 0.1.2 Session 0 receipts and their unit inputs.

    python -I -B acceptance/verify_guest_repeats.py --package-report docs/acceptance-results/windows-consent-package.json --run vm30/report.json vm30/input/unit.zip --run vm31/report.json vm31/input/unit.zip

The files must be local. No guest, Git binary or source in a ZIP is executed.
Only the two named runs are assessed. Historical failures remain failures.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta
from hashlib import sha256
from io import BytesIO
import json
import math
import os
from pathlib import Path
import re
import stat
import struct
import sys
from zipfile import BadZipFile, ZipFile, ZIP_STORED

if __package__:
    from . import delivery_checks, verify_guest as guest, verify_soak
else:
    sys.path.insert(0, str(Path(__file__).absolute().parent))
    import delivery_checks
    import verify_guest as guest
    import verify_soak


FORMAT = "agent-blackbox.guest-repeats.v1"
MIB = 1 << 20
PACKAGE_SHA = "646f9e2dd10500d014b1ffd5420f077490e02c324854a1fe5942d12cd3222cf1"
PREVIOUS = "3e56ce501341b5f72570ab6735cfd444319d78fe2944c0e16032286351f0ddc6"
UNINSTALLER = "891efb2de2cb572cbb8c07cc12687e4f05a99e78802c0d72d4a40e87ace6c6ba"
UNIT_HELPER = "a388fca08117099b7b765f223bfb94e062558f9cb7d6925f1efec25c82149439"
UNIT_CONTENTS = "b6a940ed272d7d8753060f706aaeca932c465d74baf13449626f447de1e3feab"
TOOLS = {"tools/" + name for name in ("git.exe", "libiconv-2.dll", "libintl-8.dll", "libpcre2-8-0.dll", "zlib1.dll")}
# This verifier is pinned to 0.1.2. Never follow current Windows discovery.
MEMBERS = TOOLS | {f"tests/{name}.py" for name in guest.ARCHIVE_MODULES} | set("""
    acceptance/live_codex.py acceptance/live_handoff.py acceptance/live_mixed.py acceptance/ordinary_user.py
    LICENSE NOTICE package.json package-lock.json tests/__init__.py scripts/runtime.py scripts/check_licenses.py
    schemas/continuity-1.0.schema.json schemas/continuity-1.0.example.json
    desktop/bridge.cjs desktop/main.cjs desktop/preload.cjs ui/src/api.ts ui/src/app-context.ts
    ui/src/diff.ts ui/src/locale.ts ui/src/changes.tsx ui/src/collaboration.tsx ui/src/main.tsx
    ui/src/overview.tsx ui/src/recovery.tsx ui/src/settings.tsx ui/src/shared.tsx ui/src/timeline.tsx backend.json
""".split())
STAGES = """preflight integrity install offline-service unit-suite seed-history uninstall
            reinstall reopen-history finished""".split()
ARTIFACTS = guest.ARTIFACTS | {"guest_records.py", "guest_payload.py", "guest_tests.py", "unit.zip", "git_fixture"}
HOST_FIELDS = set("""started finished artifacts result network input_read_only output stopped stages
                     requested_memory_mb session entry units_requested core_result unit_summary offline_service
                     unit_suite guest payload history worker_status""".split())
INVALID = (AttributeError, IndexError, KeyError, OSError, OverflowError, RecursionError, RuntimeError,
           TypeError, ValueError, BadZipFile, struct.error)


def require(ok):
    if not ok:
        raise ValueError("inconsistent_repeat")


def read_file(path, extension, limit):
    """Reject redirected parents, hard links, special files and remote drives before reading."""
    require(path.suffix == extension and not str(path).startswith(("//", "\\\\")) and ".." not in path.parts)
    require(not path.drive.startswith("\\") and not (path.drive and not path.is_absolute()))
    file = path.absolute()
    if os.name == "nt":
        import ctypes
        require(not os.path.isreserved(file))
        drive = ctypes.WinDLL("kernel32.dll", winmode=0x800).GetDriveTypeW
        drive.argtypes = [ctypes.c_wchar_p]
        drive.restype = ctypes.c_uint
        require(drive(file.anchor) in (2, 3, 6))
    for part in (*reversed(file.parents), file):
        info = part.lstat()
        require(not stat.S_ISLNK(info.st_mode) and not getattr(info, "st_file_attributes", 0) & (
            stat.FILE_ATTRIBUTE_REPARSE_POINT | stat.FILE_ATTRIBUTE_OFFLINE | 0x40000 | 0x400000))
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and 0 < info.st_size <= limit)
    with file.open("rb") as stream:
        require(os.path.samestat(info, os.fstat(stream.fileno())))
        raw = stream.read(limit + 1)
        for after in (os.fstat(stream.fileno()), file.lstat()):
            require(os.path.samestat(info, after) and after.st_nlink == 1 and
                    len(raw) == info.st_size == after.st_size and info.st_mtime_ns == after.st_mtime_ns)
    return raw


def manifest(entries):
    lines = "".join(f"{key} {entries[key]}\n" for key in sorted(entries))
    return sha256(lines.encode("ascii")).hexdigest()


def inventory(raw):
    """Accept exactly the controller's flat, stored ZIP layout. Read bytes in memory only."""
    require(22 <= len(raw) <= 8 * MIB and len(MEMBERS) == 52)
    # Bound the central directory before allowing ZipFile to allocate entry objects.
    end = struct.unpack_from("<4s4H2IH", raw, len(raw) - 22)
    require(end[:5] == (b"PK\x05\x06", 0, 0, 52, 52) and end[7] == 0)
    require(end[5] == sum(46 + len(k) for k in MEMBERS) and end[5] + end[6] == len(raw) - 22)
    rows = {}
    offset = 0
    with ZipFile(BytesIO(raw)) as archive:
        require(len(archive.infolist()) == 52 and archive.start_dir == end[6] and not archive.comment)
        for entry in sorted(archive.infolist(), key=lambda i: i.header_offset):
            name = entry.filename
            require(name == entry.orig_filename and name in MEMBERS and name not in rows)
            require(not entry.extra and not entry.comment and not entry.flag_bits and not entry.volume)
            require(stat.S_IFMT(entry.external_attr >> 16) in (0, stat.S_IFREG) and
                    not entry.external_attr & (stat.FILE_ATTRIBUTE_DIRECTORY | stat.FILE_ATTRIBUTE_REPARSE_POINT))
            require(entry.compress_type == ZIP_STORED and entry.header_offset == offset)
            require(0 < entry.file_size == entry.compress_size <= (5 if name in TOOLS else 2) * MIB)
            header = struct.unpack_from("<4s5H3I2H", raw, offset)
            require(header[0] == b"PK\x03\x04" and header[2:4] == (0, ZIP_STORED)
                    and header[6:] == (entry.CRC, entry.file_size, entry.file_size, len(name), 0))
            offset += 30 + len(name) + entry.file_size
            data = archive.read(entry)  # Includes local name and CRC verification.
            require(len(data) == entry.file_size)
            rows[name] = sha256(data).hexdigest()
            if name == "backend.json":
                backend = verify_soak.parse(data)
                require(len(backend) == 32 and all(re.fullmatch(r"blackbox/(?:adapters/)?[a-z_]+\.py", k)
                                                   and guest.digest(v) for k, v in backend.items()))
            if name == "package.json":
                require(verify_soak.parse(data)["version"] == "0.1.2")
    require(offset == end[6] and rows.keys() == MEMBERS)
    return rows


def check_bundle(raw, expected):
    require(guest.digest(expected) and sha256(raw).hexdigest() == expected)
    rows = inventory(raw)
    require(manifest({k[6:]: rows[k] for k in TOOLS}) == guest.GIT_MANIFEST)
    require(manifest(rows) == UNIT_CONTENTS)
    return rows


def timeline(proof):
    stamps = [proof["started"], proof["offline_service"]["started_utc"], proof["offline_service"]["finished_utc"],
              proof["history"]["seed"]["at"], proof["history"]["reopen"]["at"], proof["finished"]]
    require(all(isinstance(t, str) and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?\+00:00", t)
                for t in stamps))
    start, before, after, seed, reopened, finish = map(datetime.fromisoformat, stamps)
    seconds = proof["unit_suite"]["seconds"]
    require(type(seconds) in (int, float) and math.isfinite(seconds) and 0 < seconds <= 195)
    require(start <= before < after < seed < reopened <= finish + timedelta(seconds=1))
    require(seconds <= (seed - after).total_seconds() + 0.001)
    observed = proof["stages"]
    # Polling may miss individual short stages. Never treat a poll as the final result.
    require(isinstance(observed, list) and "unit-suite" in observed
            and observed == [s for s in STAGES if s in observed])
    return start, max(finish, reopened)


def check_run(proof, fingerprint, package):
    require(package.get("version") == "0.1.2" and "windows_suite" not in proof["unit_suite"]
            and proof["unit_suite"]["modules"].keys() == guest.ARCHIVE_MODULES)
    require(guest.digest(fingerprint) and fingerprint != PREVIOUS)
    require(proof.keys() == HOST_FIELDS and guest.number(proof["requested_memory_mb"])
            and proof["requested_memory_mb"] == 4096)
    worker = proof["worker_status"]
    require(worker == {"status": "running"} or
            (worker == {"status": "zero", "exit_code": 0} and guest.success(worker["exit_code"])))
    files = proof["artifacts"]
    require(files.keys() == ARTIFACTS and all(guest.digest(h) for h in files.values())
            and len(set(files.values())) == len(files) and files["guest_tests.py"] == UNIT_HELPER)
    require(proof["offline_service"]["checks"].keys() == guest.core_checks(proof))
    require(proof["unit_suite"]["python"] == "3.13.15")
    review = guest.assess_service(proof, headless=True, require_git=True)
    payload = guest.verify_payload(proof, package)
    require(payload and payload["uninstaller_sha256"] == UNINSTALLER)
    diagnostics = guest.bound_ownership_flags(proof)
    review["checks"]["payload_matches_package"] = True
    review.update(payload=payload, evidence_sha256=fingerprint,
                  portable_diagnostics_bound=diagnostics is not None, portable_diagnostics=diagnostics)
    # Apply the same counters, diagnostics, history, Git and lifecycle requirements
    # used for the pinned 0.1.2 public guest summary, independently for each run.
    delivery_checks._guest(review, package, 349)
    return timeline(proof)


def check_runs(first, second, package):
    """Check receipt evidence independent of the separately required ZIP comparison."""
    windows = []
    for proof, fingerprint, _ in (first, second):
        windows.append(check_run(proof, fingerprint, package))
    a, b = first[0], second[0]
    require(windows[0][1] <= windows[1][0] and first[1] != second[1])
    require(a["guest"]["nonce_sha256"] != b["guest"]["nonce_sha256"])
    require(a["history"]["seed"]["binding"] != b["history"]["seed"]["binding"])
    require(a["unit_suite"]["modules"] == b["unit_suite"]["modules"])
    require(all(a["artifacts"][key] == b["artifacts"][key] for key in ARTIFACTS - {"unit.zip"}))


def check_pair(first, second, package):
    check_runs(first, second, package)
    require(first[2] == second[2] and manifest(first[2]) == UNIT_CONTENTS)
    return {
        "schema": FORMAT, "result": "PASS", "package_report_sha256": PACKAGE_SHA,
        "version": package["version"], "installer_sha256": package["installer_sha256"],
        "portable_sha256": package["portable_sha256"], "tree_digest": package["tree_digest"],
        "entry": "session-zero", "session": "guest-local-system", "requested_memory_mb": 4096,
        "runs": [{"receipt_sha256": digest, "unit_zip_sha256": proof["artifacts"]["unit.zip"],
                  "service_checks": len(proof["offline_service"]["checks"]),
                  "passed": proof["unit_summary"]["passed"], "skipped": proof["unit_summary"]["skips"]}
                 for proof, digest, _ in (first, second)],
        "unit_entries": len(first[2]), "unit_content_sha256": UNIT_CONTENTS, "git_fixture": guest.GIT_MANIFEST,
        "distinct_runs": True, "non_overlapping": True, "same_unit_contents": True,
        "scope": "Consistency of two selected offline headless records only. Earlier failures stand. "
                 "No authentication, measured RAM, interactive desktop, live agent or reliability claim.",
    }


def verify(package_path, runs):
    require(len(runs) == 2)
    files = [package_path, *(p for pair in runs for p in pair)]
    require(len(set(files)) == len({p.absolute() for p in files}) == 5)
    raw = read_file(package_path, ".json", 32768)
    require(sha256(raw).hexdigest() == PACKAGE_SHA)
    package = verify_soak.parse(raw)
    checked = []
    for report, archive in runs:
        raw = read_file(report, ".json", 262144)
        proof = verify_soak.parse(raw)
        rows = check_bundle(read_file(archive, ".zip", 8 * MIB), proof["artifacts"]["unit.zip"])
        checked.append((proof, sha256(raw).hexdigest(), rows))
    return check_pair(*checked, package)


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
                  "reason": "Missing, unsafe, inconsistent or unsuccessful repeat evidence."}
    print(json.dumps(report, indent=2))
    return int(report["result"] != "PASS")


if __name__ == "__main__":
    raise SystemExit(main())
