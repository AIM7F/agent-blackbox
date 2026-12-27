"""Offline Windows delivery inspection. Python 3.13+, standard library only.

    python -I -B acceptance/verify_delivery.py DIRECTORY [--sums-sha256 HEX]
    python -I -B acceptance/verify_delivery.py DIRECTORY --require-guest-units
        --package-report PACKAGE.json --guest-receipt REPORT.json --unit-zip UNIT.zip
    python -I -B acceptance/verify_delivery.py --self-test

Run a trusted copy. Nothing is extracted, imported or executed from a delivery.
Compare SHA256SUMS with a digest obtained separately from the distributor.
Internal agreement alone does not authenticate a publisher, prove the installer
payload, verify Git object history or establish that executable code is safe.
"""
from __future__ import annotations

import argparse
from contextlib import ExitStack, contextmanager
from datetime import datetime, timedelta
import hashlib
import io
import json
import math
import ntpath
import os
from pathlib import Path, PureWindowsPath
import re
import stat
import struct
import sys
import tempfile
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile, ZipInfo


MIB = 1 << 20
VERSION = "0.1.4"
SEMVER = r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)(?:-[a-zA-Z0-9]+(?:[.-][a-zA-Z0-9]+)*)?"
OID = r"[0-9a-f]{40}(?:[0-9a-f]{24})?"
DIGEST = r"[0-9a-f]{64}"
SUMS = "SHA256SUMS"
BUILD = "BUILD.json"
REPORTS = {"windows-source.json": "source-process", "windows-packaged.json": "packaged-interpreter"}
# Trusted ordered contract for the two Windows CI invocations of run.py.
# Never import the harness or derive a passing inventory from the reviewed ZIP.
_BOTH = tuple("""
initial_capture_git_and_exclusions library_lock_and_frame_recovery private_directory_selection
concurrent_projects_pause_and_resume preview_selective_restore_and_undo
review_required_in_the_current_process argument_and_local_path_boundaries
directory_identity_after_replacement same_folder_profile_isolation archive_preferences_and_launch_consent
authorized_synthetic_session synthetic_claude_and_gemini_sessions experimental_project_and_export_only
bounded_history_after_detaching_transcript portable_handoff_import_consent private_location_export_filter
basic_auth_without_losing_normal_instructions reject_replaced_account_directory
reject_replaced_default_configuration rescue_snapshot_as_a_new_project rescue_after_project_folder_loss
forced_service_exit_and_restart unexpected_desktop_pipe_loss
""".split())
_SOURCE_ONLY = (
    "windows_resume_arguments_intercepted_before_launch", "transient_source_access_failure",
    "file_locked_mid_restore", "forced_exit_between_file_replacements",
    "interrupted_restore_preserves_newer_user_edit",
)
_FINAL = ("shutdown_integrity_and_secret_scan",)
CI_CASES = {"source-process": _BOTH + _SOURCE_ONLY + _FINAL, "packaged-interpreter": _BOTH + _FINAL}
_SCOPE = {
    "source-process": "CPython socket audit guard in the service process only, verified with a loopback probe",
    "packaged-interpreter": "no operating-system or per-process network denial injected",
}
MANIFEST = "SOURCE-MANIFEST.json"
APP = "Agent Blackbox/App/"
README = "Agent Blackbox/Readme.txt"
MARKER = b"Agent Blackbox Portable 1\n"
SOURCE_REQUIRED = {
    "LICENSE", "NOTICE", "package.json", "package-lock.json", "tsconfig.json", "vite.config.mjs",
    "assets/icon.png", "assets/icon.ico", "ui/index.html", "ui/src/main.tsx", "desktop/main.cjs",
    "desktop/bridge.cjs", "desktop/preload.cjs", "blackbox/__main__.py", "blackbox/__init__.py",
    "acceptance/check_package.py", "acceptance/check_release.py", "scripts/portable.py", "scripts/runtime.py",
    "scripts/check_licenses.py", "scripts/handbook.py", "docs/start.html", "README.md", "README.en.md",
    "ui/src/api.ts", "ui/src/app-context.ts", "ui/src/base.css", "ui/src/changes.tsx", "ui/src/collaboration.tsx",
    "ui/src/diff.ts", "ui/src/layout.css", "ui/src/locale.ts", "ui/src/overview.tsx", "ui/src/recovery.tsx",
    "ui/src/settings.tsx", "ui/src/shared.tsx", "ui/src/timeline.tsx", "ui/src/workspace.css",
}
PLATFORM_SOURCES = {"desktop/display.cjs", "scripts/posix_bundle.py", "acceptance/native_smoke.py"}
PORTABLE_REQUIRED = {
    "Agent Blackbox.exe", "resources/app.asar", "resources/icon.png", "resources/portable.mode",
    "resources/notices/components.json", "resources/runtime/python.exe", "resources/runtime/python313.zip",
    "resources/runtime/python313._pth", "resources/runtime/LICENSE.txt",
}
PRIVATE = re.compile(
    r"(?i)(?:^|/)(?:userdata|\.agent-blackbox(?:-owner)?|\.git|\.ssh|\.aws|\.codex|\.claude|\.gemini|"
    r"\.env(?:\..*)?|\.venv|\.npmrc|\.netrc|__pycache__|node_modules|auth\.json|credentials\.json|"
    r"tokens?\.json|antigravity-routing\.json)(?:/|$)|\.(?:db|sqlite\d*)(?:-\w+)?$|"
    r"\.(?:key|pem|pfx|p12|log|dmp|har|jsonl|bundle)$"
)


class Invalid(ValueError):
    """Only fixed messages, never names or bytes from untrusted input."""


def check(condition, reason):
    if not condition:
        raise Invalid(reason)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def document(data):
    def unique(items):
        obj = dict(items)
        check(len(items) == len(obj), "duplicate JSON key")
        return obj

    def invalid_number(_):
        raise Invalid("invalid JSON number")

    value = json.loads(data.decode("utf-8-sig"), object_pairs_hook=unique, parse_constant=invalid_number)
    check(isinstance(value, dict), "expected a JSON object")
    return value


def layout(version):
    check(isinstance(version, str) and len(version) <= 60 and re.fullmatch(SEMVER, version),
          "invalid version")
    prefix = f"Agent-Blackbox-{version}"
    return (prefix + "-x64-Setup.exe", prefix + "-x64-Portable.zip",
            prefix + "-source.zip", prefix + "-history.bundle")


def identity(info, directory=False):
    check(not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT,
          "reparse point refused")
    # Windows lstat infers execute bits from ".exe" while fstat sees no name.
    key = (info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode))
    if directory:
        check(stat.S_ISDIR(info.st_mode), "linked or invalid directory")
        return key
    check(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "linked or non-regular file")
    return (*key, info.st_size, info.st_mtime_ns)


def parents(root):
    return tuple(identity(p.lstat(), True) for p in (*reversed(root.parents), root))


def inventory(root, limits):
    found = {}
    for path in root.iterdir():
        check(path.name in limits and path.name not in found, "unexpected delivery entry")
        info = path.lstat()
        found[path.name] = identity(info)
        check(0 < info.st_size <= limits[path.name], "delivery file outside size limit")
    return found


@contextmanager
def opened(directory, version):
    path = Path(directory)
    check(".." not in path.parts and not str(path).startswith(("\\\\", "//")), "local directory required")
    root = path.absolute()
    if os.name == "nt":
        import ctypes
        check(re.fullmatch(r"[A-Za-z]:", root.drive) and not ntpath.isreserved(str(root)),
              "local directory required")
        system = ctypes.WinDLL("kernel32.dll", winmode=0x800)
        check(system.GetDriveTypeW(root.anchor) in {2, 3, 6}, "local drive required")
    setup, portable, source, history = layout(version)
    limits = {SUMS: 4096, BUILD: 4096, setup: 256 * MIB, portable: 550 * MIB,
              source: 100 * MIB, history: 256 * MIB, **{name: MIB for name in REPORTS}}
    chain = parents(root)
    before = inventory(root, limits)
    check({SUMS, BUILD, setup, portable, source} <= before.keys(), "missing delivery files")
    with ExitStack() as stack:
        handles = {}
        for name, expected in before.items():
            flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
            handle = stack.enter_context(os.fdopen(os.open(root / name, flags), "rb"))
            check(identity(os.fstat(handle.fileno())) == expected, "file changed during opening")
            handles[name] = handle
        check(parents(root) == chain, "directory changed during opening")
        yield handles
        for name, handle in handles.items():
            check(identity(os.fstat(handle.fileno())) == before[name], "delivery file changed")
        check(parents(root) == chain and inventory(root, limits) == before, "delivery changed during review")


def checksums(handles, trusted):
    body = handles[SUMS].read(4097)
    digest = sha(body)
    if trusted is not None:
        check(re.fullmatch(DIGEST, trusted) and digest == trusted, "external checksum mismatch")
    rows = {}
    for line in body.decode("ascii").replace("\r\n", "\n").removesuffix("\n").split("\n"):
        match = re.fullmatch(r"([0-9a-f]{64})  ([a-zA-Z0-9_.-]+)", line)
        check(match and match[2] not in rows, "invalid or duplicate checksum row")
        rows[match[2]] = match[1]
    check(set(rows) == set(handles) - {SUMS}, "checksum inventory mismatch")
    for name, wanted in rows.items():
        stream = handles[name]
        check(hashlib.file_digest(stream, "sha256").hexdigest() == wanted, "delivery digest mismatch")
        stream.seek(0)
    return digest


def ci_report(report, mode, build):
    """Check a default Windows acceptance run, not a soak, a partial run or a summary."""
    host, cases = report.get("host"), report.get("cases")
    expected = CI_CASES[mode]
    source = report.get("source_sha256")
    check(report.get("schema") == "agent-blackbox.acceptance.v1" and report.get("mode") == mode
          and report.get("result") == "PASS" and report.get("no_faults") is False
          and report.get("sources_unchanged_on_disk") is True
          and isinstance(source, str) and re.fullmatch(DIGEST, source)
          and isinstance(host, dict) and host.get("os") == "Windows"
          and isinstance(host.get("harness_python"), str) and "Python " + host["harness_python"] == build["python"]
          and report.get("network_scope") == _SCOPE[mode]
          and (report.get("frozen_source") is True if mode == "source-process" else "frozen_source" not in report),
          "invalid CI run identity or source state")
    check(not any("warning" in name.lower() for name in report)
          and not {"cleanup_observation", "stress", "soak", "error_type", "error"} & report.keys()
          and type(report.get("stderr_lines")) is int and report["stderr_lines"] == 0,
          "CI diagnostics or alternate suite present")
    scan = report.get("storage_scan")
    check(report.get("git_fixture") == "empty Git repository, no commits"
          and type(report.get("crash_storage_files")) is int and report["crash_storage_files"] > 0
          and isinstance(scan, dict) and all(type(scan.get(k)) is int and scan[k] > 0
                                            for k in ("files", "databases", "rows", "decompressed_blocks")),
          "missing CI fixture, interruption or storage evidence")
    check(isinstance(cases, list) and len(cases) == len(expected) == len(set(expected)),
          "incomplete CI suite")
    elapsed = 0.0
    for case, name in zip(cases, expected, strict=True):
        check(isinstance(case, dict) and case.keys() == {"case", "result", "seconds"}
              and case["case"] == name and case["result"] == "PASS", "unexpected or unsuccessful CI case")
        duration = case["seconds"]
        check(type(duration) in (int, float) and 0 < duration < 86400 and math.isfinite(duration),
              "invalid CI case duration")
        elapsed += duration
    try:
        start, end = (datetime.fromisoformat(report[k]) for k in ("started_utc", "finished_utc"))
    except (ValueError, KeyError, TypeError, OverflowError):
        raise Invalid("invalid CI timestamps") from None
    # run.py records UTC whole seconds and rounds individual durations to milliseconds.
    check(start.utcoffset() == end.utcoffset() == timedelta(0) and start < end
          and elapsed <= (end - start).total_seconds() + 1.1, "inconsistent CI elapsed time")
    return source


def metadata(handles, version, expected_commit):
    setup, portable, source, history = layout(version)
    build = document(handles[BUILD].read(4097))
    fields = {"tag", "commit", "node", "npm", "python", "lock_sha256"}
    extras = set(handles) - {setup, portable, source, BUILD, SUMS}
    local = "channel" in build
    if local:
        check(build.keys() == fields | {"version", "channel"} and build["channel"] == "local-review"
              and build["version"] == version and build["tag"] is None and extras <= {history},
              "invalid local review contract")
    else:
        check(build.keys() == fields and build["tag"] == "v" + version and extras == REPORTS.keys(),
              "invalid CI review contract")
        fingerprints = {ci_report(document(handles[name].read(MIB + 1)), mode, build)
                        for name, mode in REPORTS.items()}
        check(len(fingerprints) == 1, "CI reports tested different application sources")
        build["source_sha256"] = fingerprints.pop()
    for field, pattern in (("commit", OID), ("node", "v" + SEMVER), ("npm", SEMVER),
                           ("python", "Python " + SEMVER), ("lock_sha256", DIGEST)):
        check(isinstance(build[field], str) and re.fullmatch(pattern, build[field]), "invalid build metadata")
    check(expected_commit is None or build["commit"] == expected_commit, "external commit mismatch")
    return build


def zip_entries(stream, portable):
    # Bound the central directory before ZipFile creates one Python object per entry.
    length = stream.seek(0, 2)
    stream.seek(max(0, length - 65557))
    tail = stream.read(65557)
    index = tail.rfind(b"PK\x05\x06")
    check(index >= 0 and index + 22 <= len(tail), "invalid ZIP footer")
    disk, first, local, count, size, offset, comment = struct.unpack_from("<4H2IH", tail, index + 4)
    check(disk == first == 0 and local == count and 0 < count <= (512 if portable else 8192)
          and 46 * count <= size <= 8 * MIB and index + 22 + comment == len(tail)
          and offset + size + 22 + comment == length, "unsupported ZIP structure")
    stream.seek(0)
    check(stream.read(4) == b"PK\x03\x04", "ZIP prefix refused")
    aliases, seen = {}, set()
    budget = (550 if portable else 96) * MIB
    with ZipFile(stream) as archive:
        check(len(archive.infolist()) == count, "ZIP entry count mismatch")
        for info in archive.infolist():
            folder = info.is_dir()
            name = info.filename.removesuffix("/")
            parts = name.split("/")
            mode = stat.S_IFMT(info.external_attr >> 16)
            check(info.orig_filename == info.filename and 0 < len(name) <= 512 and len(parts) <= 32
                  and name not in seen and not PRIVATE.search(name) and not ntpath.isreserved(name)
                  and all(re.fullmatch(r"[\w. -]{1,255}", p) and p[-1] not in " ." for p in parts),
                  "unsafe, private or duplicate ZIP entry")
            for i in range(1, len(parts) + 1):
                path = "/".join(parts[:i])
                key = (path, i < len(parts) or folder)
                check(aliases.setdefault(path.casefold(), key) == key, "ambiguous ZIP path")
            seen.add(name)
            check(mode in {0, stat.S_IFDIR if folder else stat.S_IFREG}
                  and not info.external_attr & stat.FILE_ATTRIBUTE_REPARSE_POINT
                  and not info.flag_bits & 1 and not info.comment
                  and info.compress_type in {ZIP_STORED, ZIP_DEFLATED}
                  and 0 <= info.file_size <= min(budget, 320 * MIB if portable else 16 * MIB)
                  and (not folder or info.file_size == 0), "unsafe ZIP metadata or oversized payload")
            if portable:
                check(not folder and not info.extra and info.create_system == 0 and info.external_attr == 0x20
                      and info.compress_type == ZIP_DEFLATED, "unexpected portable ZIP metadata")
            budget -= info.file_size
            with archive.open(info) as entry:
                yield name, folder, entry, info.file_size, archive.comment


def fingerprint(code):
    """Mirror run.fingerprint on Windows, including path-part order and raw digest bytes."""
    digest = hashlib.sha256()
    for name in sorted(code, key=PureWindowsPath):
        digest.update(name.removeprefix("blackbox/").encode("utf-8") + b"\x00")
        digest.update(bytes.fromhex(code[name]))
    return digest.hexdigest()


def required_sources(version):
    # Early deliveries predate the display helper and native build targets.
    if version in ("0.1.0", "0.1.1", "0.1.2", "0.1.3"):
        return SOURCE_REQUIRED
    return SOURCE_REQUIRED | PLATFORM_SOURCES


def source_files(stream, version, build, *, inventory_out=None):
    prefix = "agent-blackbox-" + version
    files, code, folders, used = {}, {}, set(), set()
    manifest = None
    for name, directory, entry, size, comment in zip_entries(stream, False):
        check(comment in (b"", build["commit"].encode("ascii")), "source archive commit mismatch")
        check(name.startswith(prefix + "/") or (directory and name == prefix), "unexpected source root")
        if directory:
            folders.add(name)
            continue
        relative = name[len(prefix)+1:]
        check(re.fullmatch(r"[\w./-]+", relative) and not relative.startswith(("out/", "release/", "acceptance/results/"))
              and not relative.lower().endswith((".exe", ".dll", ".zip", ".pyd", ".7z", ".pyc")),
              "unexpected source file")
        used.update(name.rsplit("/", i)[0] for i in range(1, name.count("/") + 1))
        raw = entry.read(size + 1)
        check(len(raw) == size, "truncated source file")
        if relative == MANIFEST:
            check(size <= MIB, "source manifest too large")
            manifest = document(raw)
            continue
        files[relative] = sha(raw)
        if relative == "package.json":
            package = document(raw)
            check(package["name"] == "agent-blackbox-desktop" and package["version"] == version,
                  "unexpected package identity")
        if relative == "package-lock.json":
            lock = document(raw)
            check(files[relative] == build["lock_sha256"] and lock["version"] == version
                  and lock["packages"][""]["version"] == version, "lockfile mismatch")
        if relative.startswith("blackbox/") and relative.lower().endswith(".py"):
            # Local review historically allowed checkout CRLF conversions.
            # CI's fingerprint instead identifies the exact bytes that were run.
            code[relative] = files[relative] if "source_sha256" in build else sha(raw.replace(b"\r\n", b"\n"))
    check(manifest and set(manifest) == {"format", "commit", "files"}
          and manifest["format"] == "agent-blackbox.source.v1" and manifest["commit"] == build["commit"]
          and manifest["files"] == files and required_sources(version) <= files.keys() and folders <= used,
          "source manifest or inventory mismatch")
    if inventory_out is not None:
        inventory_out.update(files)
    if "source_sha256" in build:
        check(fingerprint(code) == build["source_sha256"], "CI source fingerprint differs from source ZIP")
    return code, len(files)


def portable_files(stream, code, *, exact=False):
    payload, modules = set(), set()
    readme = False
    ordinary = re.compile(
        r"(?:[\w-]+\.(?:dll|pak|bin|dat|json)|LICENSES\.chromium\.html|LICENSE\.electron\.txt|"
        r"locales/[\w-]+\.pak|resources/notices/[\w-]+\.txt|"
        r"resources/runtime/(?:[\w-]+\.(?:dll|pyd|cat)|pythonw\.exe))"
    )
    for name, _, entry, size, comment in zip_entries(stream, True):
        check(not comment and (name == README or name.startswith(APP)), "unexpected portable root")
        if name == README:
            check(0 < size <= 64 * 1024 and entry.read().startswith(b"Agent Blackbox"), "invalid portable readme")
            readme = True
            continue
        relative = name[len(APP):]
        payload.add(relative)
        if relative.startswith("resources/runtime/blackbox/"):
            key = relative.removeprefix("resources/runtime/")
            check(key in code and size <= 16 * MIB, "unexpected portable backend module")
            raw = entry.read(size + 1)
            check(len(raw) == size and sha(raw if exact else raw.replace(b"\r\n", b"\n")) == code[key],
                  "portable backend differs from source ZIP")
            modules.add(key)
        elif relative == "resources/portable.mode":
            check(size == len(MARKER) and entry.read() == MARKER, "invalid portable marker")
        else:
            check(relative in PORTABLE_REQUIRED or ordinary.fullmatch(relative), "unexpected portable file")
            # Drain every member to check its CRC without loading large binaries.
            consumed = 0
            while chunk := entry.read(MIB):
                consumed += len(chunk)
            check(consumed == size, "truncated portable member")
    check(readme and PORTABLE_REQUIRED <= payload and modules == code.keys(), "incomplete portable ZIP")
    return len(payload) + 1


def installer(stream):
    header = stream.read(64)
    check(len(header) == 64 and header[:2] == b"MZ", "invalid installer header")
    pos, = struct.unpack_from("<I", header, 60)
    check(64 <= pos <= MIB, "invalid installer offset")
    stream.seek(pos)
    check(stream.read(4) == b"PE\0\0" and stream.read(2) in (b"\x4c\x01", b"\x64\x86"),
          "invalid Windows executable signature")


def bundle(stream, commit):
    # A header and a PACK checksum cannot prove graph connectivity or content.
    version = stream.readline(80)
    check(version in (b"# v2 git bundle\n", b"# v3 git bundle\n"), "invalid history header")
    algorithm = "sha1" if len(commit) == 40 else "sha256"
    if version.startswith(b"# v3"):
        check(stream.readline(80) == b"@object-format=" + algorithm.encode() + b"\n", "unsupported history format")
    else:
        check(algorithm == "sha1", "inconsistent history format")
    refs = {}
    for _ in range(4096):
        line = stream.readline(512)
        if line == b"\n":
            break
        ref = re.fullmatch(r"(" + OID + r") (HEAD|refs/(?:heads|tags)/[\w./-]+)\n", line.decode("ascii"))
        check(ref and len(ref[1]) == len(commit) and ref[2] not in refs, "invalid or incomplete history refs")
        refs[ref[2]] = ref[1]
    check(commit in refs.values() and refs.get("HEAD", commit) == commit, "missing history revision")
    offset = stream.tell()
    header = stream.read(12)
    check(header[:4] == b"PACK" and len(header) == 12, "missing history pack")
    version, count = struct.unpack_from(">II", header, 4)
    check(version in {2, 3} and count > 0, "invalid history pack")
    digest = hashlib.new(algorithm, usedforsecurity=False)
    remaining = stream.seek(0, 2) - offset - digest.digest_size
    check(remaining > 12, "empty history pack")
    stream.seek(offset)
    while remaining > 0:
        chunk = stream.read(min(MIB, remaining))
        check(chunk, "truncated history pack")
        digest.update(chunk)
        remaining -= len(chunk)
    check(stream.read(digest.digest_size + 1) == digest.digest(), "history pack checksum mismatch")


def _guest_review(**inputs):
    # The regular historical verifier remains stand-alone. Only opt-in strict
    # verification needs trusted helpers next to this script, never in the ZIP.
    if __package__:
        from . import delivery_guest
    else:
        before = sys.path[:]
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        try:
            import delivery_guest
        finally:
            sys.path[:] = before
    try:
        return delivery_guest.review(**inputs)
    except delivery_guest.Mismatch as exc:
        raise Invalid(str(exc)) from None
    except Exception:
        raise Invalid("unreadable or invalid offline installation evidence") from None


def verify(directory, version=VERSION, commit=None, sums_sha256=None, *,
           require_guest_units=False, package_report=None, guest_receipt=None, unit_zip=None):
    evidence = (package_report, guest_receipt, unit_zip)
    if require_guest_units:
        check(version == VERSION and all(p is not None for p in evidence),
              "strict local review requires the current version, package report, guest receipt and unit ZIP")
    else:
        check(all(p is None for p in evidence), "supply --require-guest-units to review guest evidence")
    setup, portable, source, history = layout(version)
    with opened(directory, version) as files:
        digest = checksums(files, sums_sha256)
        build = metadata(files, version, commit)
        check(not require_guest_units or (build.get("channel") == "local-review" and history in files),
              "strict installation review requires a complete local delivery with history")
        installer(files[setup])
        inventory_out = {} if require_guest_units else None
        code, count = source_files(files[source], version, build, inventory_out=inventory_out)
        ci = "source_sha256" in build
        members = portable_files(files[portable], code, exact=ci)
        if history in files:
            bundle(files[history], build["commit"])
        result = {
            "result": "PASS", "version": version, "channel": build.get("channel", "ci-review"),
            "commit": build["commit"], "sha256sums": digest, "external_checksum": sums_sha256 is not None,
            "artifacts": len(files) - 1, "source_files": count, "portable_members": members,
            "backend_sources_matched": len(code),
            "ci_evidence": ({"source_sha256": build["source_sha256"],
                             "case_counts": {k: len(v) for k, v in CI_CASES.items()}} if ci else None),
            "history": "refs and PACK digest only" if history in files else "not included",
            "scope": ("Static consistency only. No tests run, publisher authentication, "
                      "installer execution or Git graph verification."),
        }
        if require_guest_units:
            result["guest_units"] = _guest_review(
                package_report=Path(package_report), guest_receipt=Path(guest_receipt), unit_zip=Path(unit_zip),
                manifest=inventory_out, version=version, setup=files[setup], portable=files[portable],
                entries=zip_entries(files[portable], True))
            result["scope"] = ("Static delivery plus matching reported offline Windows installation and units. "
                               "No execution by this verifier, interactive user, live provider or publisher identity claim.")
        return result


def _fixture_report(mode, source):
    """Inert, synthetic report for inspection tests. No functional acceptance claim."""
    report = {
        "schema": "agent-blackbox.acceptance.v1", "mode": mode, "result": "PASS", "no_faults": False,
        "host": {"os": "Windows", "harness_python": "3.13.15"},
        "source_sha256": source, "sources_unchanged_on_disk": True, "network_scope": _SCOPE[mode],
        "started_utc": "2026-01-01T00:00:00+00:00", "finished_utc": "2026-01-01T00:00:10+00:00",
        "stderr_lines": 0, "git_fixture": "empty Git repository, no commits", "crash_storage_files": 4,
        "storage_scan": {"files": 4, "databases": 1, "rows": 8, "decompressed_blocks": 2},
        "cases": [{"case": case, "result": "PASS", "seconds": 0.25} for case in CI_CASES[mode]],
    }
    if mode == "source-process":
        report["frozen_source"] = True
    return report


def fixtures(ci=False, fault="", *, version=VERSION):
    """Build inert in-memory bytes. No nested Python or executable payload is ever run."""
    setup, portable, source, history = layout(version)
    commit = "a" * 40

    def encode(obj):
        return json.dumps(obj).encode()

    def zipped(items, app=False):
        raw = io.BytesIO()
        with ZipFile(raw, "w", compression=ZIP_DEFLATED) as archive:
            if not app:
                archive.comment = commit.encode()
            for name, data in items.items():
                info = ZipInfo(name)
                if app:
                    info.create_system, info.external_attr = 0, 0x20
                elif name.endswith("/"):
                    info.external_attr = 0x10
                if fault == "zip-link" and name.endswith("/LICENSE"):
                    info.create_system, info.external_attr = 3, (stat.S_IFLNK | 0o777) << 16
                archive.writestr(info, data, compress_type=ZIP_DEFLATED)
        return raw.getvalue()

    sources = {n: b"synthetic\n" for n in required_sources(version)}
    sources["package.json"] = encode({"name": "agent-blackbox-desktop", "version": version})
    sources["package-lock.json"] = encode({"version": version, "packages": {"": {"version": version}}})
    if fault == "missing-screen":
        del sources["ui/src/overview.tsx"]
    if fault == "missing-audit":
        del sources["scripts/check_licenses.py"]
    if fault == "missing-display":
        del sources["desktop/display.cjs"]
    if fault == "missing-native-builder":
        del sources["scripts/posix_bundle.py"]
    if fault == "zip-traversal":
        sources["docs/../copy"] = b"bad"
    if fault == "source-private":
        sources["docs/UserData/keep"] = b"bad"
    if fault == "zip-case":
        sources["Desktop/Main.cjs"] = b"bad"
    manifest = {"format": "agent-blackbox.source.v1", "commit": commit,
                "files": {name: sha(body) for name, body in sources.items()}}
    if fault == "commit":
        manifest["commit"] = "b" * 40
    if fault == "manifest":
        manifest["files"]["NOTICE"] = "c" * 64
    if fault == "unlisted":
        sources["extra.txt"] = b"bad"
    prefix = f"agent-blackbox-{version}/"
    archive = {prefix: b"", prefix + "desktop/": b"", prefix + MANIFEST: encode(manifest)}
    archive.update({prefix + k: body for k, body in sources.items()})
    app = {APP + name: b"payload" for name in PORTABLE_REQUIRED}
    app.update({APP + "resources/runtime/" + name: body for name, body in sources.items()
                if name.startswith("blackbox/")})
    app[README], app[APP + "resources/portable.mode"] = b"Agent Blackbox test", MARKER
    if fault == "userdata":
        app[APP + "resources/runtime/UserData/notes.py"] = b"bad"
    if fault == "backend":
        app[APP + "resources/runtime/blackbox/__main__.py"] = b"modified"
    if fault in ("ci-crlf", "local-crlf"):
        app[APP + "resources/runtime/blackbox/__main__.py"] = b"synthetic\r\n"
    if fault == "marker":
        del app[APP + "resources/portable.mode"]
    build = {"commit": commit, "lock_sha256": sha(sources["package-lock.json"]), "node": "v24.19.0",
             "npm": "11.0.0", "python": "Python 3.13.15", "tag": "v" + version}
    if fault == "lock":
        build["lock_sha256"] = "e" * 64
    pe = b"MZ" + b"\0" * 58 + struct.pack("<I", 64) + b"PE\0\0\x4c\x01"
    files = {setup: pe, source: zipped(archive), portable: zipped(app, True)}
    if ci:
        backend = fingerprint({k: sha(v) for k, v in sources.items()
                               if k.startswith("blackbox/") and k.endswith(".py")})
        for name, mode in REPORTS.items():
            report = _fixture_report(mode, backend)
            if fault == "ci-single":
                report["cases"] = [{"result": "PASS"}]
            elif fault == "ci-duplicate":
                report["cases"][1] = report["cases"][0]
            elif fault == "ci-missing":
                report["cases"].pop()
            elif fault == "ci-not-run":
                report["cases"][-1]["result"] = "NOT_RUN"
            elif fault == "ci-warning":
                report["cleanup_warning"] = "TimeoutExpired"
            elif fault == "ci-stale" or (fault == "ci-mismatch" and mode == "packaged-interpreter"):
                report["source_sha256"] = "d" * 64
            files[name] = encode(report)
        if fault == "reports":
            del files["windows-packaged.json"]
    else:
        build.update(channel="local-review", version=version, tag=None)
        if fault != "no-history":
            header = b"# v2 git bundle\n" + commit.encode() + b" HEAD\n\n"
            pack = b"PACK" + struct.pack(">II", 2, 1) + b"fixture"
            files[history] = header + pack + hashlib.sha1(pack, usedforsecurity=False).digest()
            if fault == "pack":
                files[history] += b"x"
    files[BUILD] = encode(build)
    if fault == "json-duplicate":
        files[BUILD] = b'{"commit":"bad",' + files[BUILD][1:]
    files[SUMS] = b"".join(f"{sha(data)}  {name}\r\n".encode() for name, data in sorted(files.items()))
    if fault == "digest":
        files[setup] += b"x"
    if fault == "duplicate":
        files[SUMS] += files[SUMS].splitlines(keepends=True)[0]
    if fault == "path":
        files[SUMS] = files[SUMS].replace(b"  BUILD.json", b"  ../BUILD.json")
    if fault == "extra":
        files["extra.txt"] = b"x"
    return files


def self_test():
    passed = []
    failures = ("digest", "duplicate", "path", "extra", "json-duplicate", "lock", "manifest",
                "commit", "unlisted", "zip-link", "zip-case", "zip-traversal", "source-private",
                "missing-screen", "missing-audit", "missing-display", "missing-native-builder",
                "userdata", "marker", "backend", "pack", "reports", "pin", "hardlink", "directory",
                "ci-single", "ci-duplicate", "ci-missing", "ci-not-run", "ci-warning", "ci-crlf",
                "ci-mismatch", "ci-stale")
    with tempfile.TemporaryDirectory(prefix="abx-delivery-") as temporary:
        base = Path(temporary)
        for case in ("local", "local-crlf", "no-history", "ci", *failures):
            folder = base / case
            folder.mkdir()
            ci = case in {"ci", "reports"} or case.startswith("ci-")
            version = "0.1.2" if case == "local-crlf" else VERSION
            content = fixtures(ci, case, version=version)
            for name, data in content.items():
                (folder / name).write_bytes(data)
            if case == "hardlink":
                os.link(folder / BUILD, base / "link")
            if case == "directory":
                (folder / "UserData").mkdir()
            try:
                pin = "0" * 64 if case == "pin" else sha(content[SUMS])
                result = verify(folder, version=version, commit="a" * 40, sums_sha256=pin)
            except Invalid:
                check(case in failures, "rejected valid synthetic sample")
            else:
                check(case not in failures, "accepted invalid synthetic sample")
                check((result["ci_evidence"] is not None) == ci, "incorrect CI evidence scope")
            passed.append(case)
    return {"result": "PASS", "synthetic_only": True, "passed": len(passed), "checks": passed}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
                                     allow_abbrev=False)
    parser.add_argument("directory", nargs="?", type=Path, help="local directory containing only the delivery")
    parser.add_argument("--version", default=VERSION, help="expected release version, default %(default)s")
    parser.add_argument("--commit", help="expected commit from another trusted source")
    parser.add_argument("--sums-sha256", help="expected lowercase SHA-256 of SHA256SUMS from another trusted source")
    parser.add_argument("--self-test", action="store_true", help="use new synthetic temporary files only")
    parser.add_argument("--require-guest-units", action="store_true", help="require a matching full offline Windows installation and Git suite")
    parser.add_argument("--package-report", type=Path, help="check_package.py --portable report from the reviewed build")
    parser.add_argument("--guest-receipt", type=Path, help="original local Session 0 report.json, not a summary")
    parser.add_argument("--unit-zip", type=Path, help="original input/unit.zip from that same Windows Sandbox run")
    args = parser.parse_args()
    if args.self_test == bool(args.directory):
        parser.error("provide a delivery directory or --self-test")
    if args.self_test and (args.require_guest_units or args.package_report or args.guest_receipt or args.unit_zip):
        parser.error("a synthetic self-test cannot verify guest evidence")
    try:
        result = self_test() if args.self_test else verify(
            args.directory, args.version, args.commit, args.sums_sha256,
            require_guest_units=args.require_guest_units, package_report=args.package_report,
            guest_receipt=args.guest_receipt, unit_zip=args.unit_zip)
    except Exception as exc:
        # A path, document value or untrusted archive name may occur in a library exception.
        result = {"result": "FAIL", "error": str(exc) if isinstance(exc, Invalid) else type(exc).__name__}
    print(json.dumps(result, indent=2))
    return int(result["result"] != "PASS")


if __name__ == "__main__":
    raise SystemExit(main())
