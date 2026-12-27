"""Strict local release evidence. Read bytes only; no launch, extraction or network.

Imports are trusted review tools in this checkout. Never import a module from
the input delivery, the guest report or the supplemental unit ZIP.
"""
from __future__ import annotations

from datetime import datetime
from hashlib import file_digest, sha256
from io import BytesIO
import json
from pathlib import Path
import re
import struct
from zipfile import ZIP_STORED, ZipFile, ZipInfo

if __package__:
    from . import check_package as package, guest_tests as stage, verify_guest as guest
    from . import verify_guest_repeats as previous
else:
    import check_package as package
    import guest_tests as stage
    import verify_guest as guest
    import verify_guest_repeats as previous

MIB = 1 << 20
MIN_INSTALLER = 60 * MIB
COUNTS = {"files", "unpacked_bytes", "installer_bytes", "portable_bytes", "portable_members",
          "asar_members", "python_sources"}
DIGESTS = {"tree_digest", "portable_sha256", "desktop_sha256", "installer_sha256"}
PACKAGE_KEYS = COUNTS | DIGESTS | {"source", "result", "service_smoke", "version"}
HELPERS = frozenset(n for n in previous.ARTIFACTS if n.startswith("guest"))
MEMBERS = (*sorted(stage.WINDOWS_FIXTURES), "backend.json", *("tools/" + n for n in stage.GIT_FILES))


class Mismatch(ValueError):
    """Only fixed labels are suitable for public errors."""


def require(ok, reason):
    if not ok:
        raise Mismatch(reason)


def document(data):
    value = json.loads(data.decode("utf-8"), object_pairs_hook=guest.unique, parse_constant=guest.invalid_constant)
    require(type(value) is dict, "invalid guest evidence document")
    return value


def fingerprint(stream):
    size = stream.seek(0, 2)
    stream.seek(0)
    return size, file_digest(stream, "sha256").hexdigest()


def unit_archive(raw, expected, sources):
    """Verify the one original WSB unit.zip. Do not trust paths or open any of its members on disk."""
    require(42 <= len(raw) <= 8 * MIB and sha256(raw).hexdigest() == expected,
            "unit ZIP does not match the reported run")
    # Bound ZipFile's central-directory allocation, including the ZIP64 locator.
    end = struct.unpack_from("<4s4H2IH", raw, len(raw) - 22)
    require(end[:5] == (b"PK\x05\x06", 0, 0, len(MEMBERS), len(MEMBERS)) and end[7] == 0
            and end[5] == sum(46 + len(n) for n in MEMBERS)
            and end[5] + end[6] == len(raw) - 22 and raw[-42:-38] != b"PK\x06\x07",
            "unexpected Windows unit ZIP layout")
    # The source manifest has already been checked against every source ZIP member.
    expected_tests = {f"tests/{name}.py" for name in guest.WINDOWS_CASES} | stage.POSIX_ONLY
    selected = {n for n in sources if n.startswith(("tests/", "desktop/", "ui/src/"))
                and n.endswith((".py", ".ts", ".tsx", ".cjs"))}
    require({n for n in sources if n.startswith("tests/test_") and n.endswith(".py")} == expected_tests
            and selected <= stage.WINDOWS_FIXTURES | stage.POSIX_ONLY
            and {n for n in sources if n.startswith("blackbox/") and n.endswith(".py")} == stage.BACKEND
            and stage.WINDOWS_FIXTURES <= sources.keys(), "different released test or backend inventory")
    backend = {name: sources[name] for name in stage.BACKEND}
    rebuilt, git_files, rows = BytesIO(), {}, {}
    with ZipFile(BytesIO(raw)) as archive, ZipFile(rebuilt, "w") as canonical:
        require(tuple(archive.namelist()) == MEMBERS and archive.start_dir == end[6],
                "missing, additional or reordered guest test input")
        for entry in archive.infolist():
            name = entry.filename
            limit = (5 if name in previous.TOOLS else 2) * MIB
            require(entry.orig_filename == name and entry.compress_type == ZIP_STORED and entry.flag_bits == 0
                    and 0 < entry.file_size == entry.compress_size <= limit, "invalid guest test member")
            data = archive.read(entry)
            require(len(data) == entry.file_size, "truncated guest test input")
            rows[name] = sha256(data).hexdigest()
            # Exact CPython/Windows layout. Reject links, duplicate local headers,
            # unlisted bytes, comments, extra attributes and ambiguous aliases.
            z = ZipInfo(name, datetime(*entry.date_time).timetuple()[:6])
            z.create_system = 0
            z.external_attr = 0o600 << 16
            canonical.writestr(z, data)
            if name == "backend.json":
                require(data == json.dumps(backend, sort_keys=True).encode("ascii"),
                        "guest backend differs from the source ZIP")
            elif name in previous.TOOLS:
                git_files[name.removeprefix("tools/")] = rows[name]
            else:
                require(rows[name] == sources[name], "unit fixture differs from the source ZIP")
    require(rebuilt.getvalue() == raw, "noncanonical guest test ZIP")
    require(previous.manifest(git_files) == stage.GIT_MANIFEST == guest.GIT_MANIFEST,
            "unrecognized offline Git fixture")
    return previous.manifest(rows)


def check_app(raw, sources, version):
    files = package.asar_bytes(raw)
    desktop = {n for n in sources if re.fullmatch(r"desktop/[\w-]+\.cjs", n)}
    inputs = desktop | {"LICENSE", "NOTICE"}
    require({"desktop/display.cjs", "desktop/main.cjs", "desktop/bridge.cjs", "desktop/preload.cjs"} <= desktop
            and inputs <= files.keys() and all(sha256(files[n]).hexdigest() == sources[n] for n in inputs),
            "packaged desktop differs from the delivered source")
    metadata = document(files["package.json"])
    require(metadata.get("version") == version and metadata.get("main") == "desktop/main.cjs"
            and metadata.get("name") == "agent-blackbox-desktop", "embedded application version mismatch")
    assets = files.keys() - inputs - {"package.json", "out/ui/index.html"}
    require("out/ui/index.html" in files and any(n.endswith(".js") for n in assets)
            and all(re.fullmatch(r"out/ui/assets/[\w-]+\.(js|css)", n) for n in assets),
            "incomplete or unexpected desktop assets")
    return len(files)


def measure(setup, portable, entries, sources, version):
    """Measure the actual delivery streams, never just the report about them."""
    installer_bytes, installer_sha = fingerprint(setup)
    portable_bytes, portable_sha = fingerprint(portable)
    require(MIN_INSTALLER <= installer_bytes <= 200 * MIB and 0 < portable_bytes <= 550 * MIB,
            "unexpected package size")
    payload, embedded, runtime = {}, {}, {}
    unpacked = asar_members = 0
    for name, _, entry, size, _ in entries:
        if name == package.README:
            continue
        rel = name.removeprefix(package.APP_PREFIX)
        if name != package.MARKER:
            unpacked += size
        if rel == "resources/runtime/blackbox/__init__.py":
            require(0 < size <= 4096, "unexpected backend metadata size")
            data = entry.read(size + 1)
            require(len(data) == size and re.findall(
                rb"(?m)^__version__\s*=\s*['\"]([0-9.]+)['\"]\s*$", data) == [version.encode("ascii")],
                "embedded backend version mismatch")
            payload[rel] = sha256(data).hexdigest()
        elif rel == "resources/app.asar":
            require(16 < size <= 16 * MIB, "oversized desktop archive")
            data = entry.read(size + 1)
            require(len(data) == size, "truncated desktop archive")
            asar_members = check_app(data, sources, version)
            payload[rel] = sha256(data).hexdigest()
        else:
            payload[rel] = file_digest(entry, "sha256").hexdigest()
        if rel.startswith("resources/runtime/"):
            key = rel.removeprefix("resources/runtime/")
            (embedded if key.startswith("blackbox/") else runtime)[key] = payload[rel]
    require(embedded == {n: sources[n] for n in stage.BACKEND},
            "installed backend must match the source ZIP byte for byte")
    require(set(runtime) == set(stage.RUNTIME) and previous.manifest(runtime) == stage.MANIFEST,
            "embedded interpreter differs from the guest runtime")
    rows = sorted(payload.items(), key=lambda kv: tuple(s.encode("utf-16-be") for s in kv[0].split("/")))
    tree = sha256(json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
    return dict(files=len(payload) - 1, unpacked_bytes=unpacked, installer_bytes=installer_bytes,
                portable_bytes=portable_bytes, portable_members=len(payload) + 1, asar_members=asar_members,
                python_sources=len(embedded), tree_digest=tree, portable_sha256=portable_sha,
                desktop_sha256=payload["Agent Blackbox.exe"], installer_sha256=installer_sha), runtime["python.exe"]


def inspect_receipt(proof, original, measured, runtime, sources, version):
    require(version == stage.WINDOWS_VERSION == guest.WINDOWS_SUITE["version"]
            and original.keys() == PACKAGE_KEYS and original.get("version") == version
            and original["result"] == "PASS" and original["service_smoke"] == "passed"
            and original["source"] == "git-index"
            and all(guest.number(original[k], 1) for k in COUNTS)
            and all(guest.digest(original[k]) for k in DIGESTS)
            and all(original[k] == measured[k] for k in COUNTS | DIGESTS), "delivery package report mismatch")
    require(proof.keys() == previous.HOST_FIELDS and proof["session"] == "guest-local-system"
            and proof["entry"] == "session-zero" and proof["units_requested"] is True
            and proof["result"] == proof["core_result"] == "PASS" and proof["stopped"] is True
            and guest.number(proof["requested_memory_mb"], 1), "incomplete or wrong Sandbox run")
    worker = proof["worker_status"]
    require(worker == {"status": "running"} or
            (worker == {"status": "zero", "exit_code": 0} and guest.success(worker["exit_code"])),
            "Sandbox worker reported an error")
    files = proof["artifacts"]
    require(files.keys() == previous.ARTIFACTS and all(guest.digest(d) for d in files.values())
            and len(set(files.values())) == len(files) and files["runtime"] == runtime
            and all(files[n] == sources["acceptance/" + n] for n in HELPERS),
            "different guest scripts, runtime or artifacts")
    require(guest.verify_payload(proof, original) is not None, "installed and reinstalled inventories must match")
    report = guest.assess_service(proof, headless=True, require_git=True)
    counts = report.get("unit_counts", {})
    require(report["result"] == report.get("unit_result") == "PASS" and report["strict_gui_result"] == "FAIL"
            and report["checks"].get("unit_git_fixture") is True
            and counts.get("successful") == counts.get("tests_run") == counts.get("planned")
            == sum(guest.WINDOWS_CASES.values()) and counts.get("skip_count") == 0
            and counts.get("failure_count") == counts.get("error_count") == 0
            and guest.bound_ownership_flags(proof) is not None,
            "offline installation or Windows tests did not fully pass")
    previous.timeline(proof)
    return counts


def review(*, package_report, guest_receipt, unit_zip, version, manifest, setup, portable, entries):
    require(len({p.absolute() for p in (package_report, guest_receipt, unit_zip)}) == 3,
            "use separate package and guest reports and the original unit ZIP")
    package_raw = previous.read_file(package_report, ".json", 32768)
    proof_raw = previous.read_file(guest_receipt, ".json", 262144)
    original, proof = document(package_raw), document(proof_raw)
    measured, runtime = measure(setup, portable, entries, manifest, version)
    counts = inspect_receipt(proof, original, measured, runtime, manifest, version)
    archive = previous.read_file(unit_zip, ".zip", 8 * MIB)
    expected = proof["artifacts"]["unit.zip"]
    units = unit_archive(archive, expected, manifest)
    return {
        "schema": "agent-blackbox.delivery-guest.v1", "result": "PASS", "version": version,
        "session": "guest-local-system", "entry": "session-zero", "network": "Disable",
        "receipt_sha256": sha256(proof_raw).hexdigest(), "package_report_sha256": sha256(package_raw).hexdigest(),
        "unit_zip_sha256": expected, "unit_content_sha256": units, "unit_entries": len(MEMBERS),
        "windows_modules": len(guest.WINDOWS_CASES), "unit_counts": counts, **measured,
        "scope": ("Reported Windows Sandbox install, uninstall and reinstall with the delivered sources, "
                  "offline Git fixture and complete Windows unit results. No POSIX, interactive desktop, "
                  "ordinary user, live provider or independent authentication of reports."),
    }
