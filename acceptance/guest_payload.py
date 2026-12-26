"""Compare a fresh Windows Sandbox install against the staged, reviewed portable ZIP.

The guest controller checks isolation, the copied script and the interpreter
before invocation. This helper never extracts an archive or launches a process.
Only the phase-specific, previously absent receipt may be written.
"""
from __future__ import annotations

from contextlib import contextmanager
import ctypes
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import re
import stat
import sys
from zipfile import ZIP_DEFLATED, ZipFile


ROOT = Path(r"C:\BlackboxExercise")
INPUT = Path(r"C:\ABXInput")
OUTPUT = Path(r"C:\ABXResult")
GUEST = Path(r"C:\Users\WDAGUtilityAccount")
PHASES = ("installed", "reinstalled", "portable")
SCHEMA = "agent-blackbox.guest-payload.v1"
FAILURE_CODES = frozenset("""
    redirected folder regular_file not_local file_changed zip_digest zip_size zip_metadata
    readme zip_scope zip_path marker zip_inventory unexpected_entry tree_size inventory
    nsis_header phase payload_mismatch tree_changed build python_manifest verification_incomplete
""".split())
DESKTOP = "Agent Blackbox.exe"
RUNTIME = "resources/runtime/python.exe"
PREFIX = "Agent Blackbox/App/"
README = "Agent Blackbox/Readme.txt"
MARKER = "resources/portable.mode"
MARKER_BYTES = b"Agent Blackbox Portable 1\n"
FOLDERS = {"locales", "resources", "resources/notices", "resources/runtime",
           "resources/runtime/blackbox", "resources/runtime/blackbox/adapters"}
# Same pinned CPython 3.13.15 embed directory as guest_tests.py.
PYTHON_MANIFEST = "ee2ea8d4b37d66db34e7230e40f62c949e3f3c31ab06b69a000f6cce2d0c7591"
MIB = 1 << 20
MAX_BYTES = 550 * MIB
UNSAFE = stat.FILE_ATTRIBUTE_REPARSE_POINT | stat.FILE_ATTRIBUTE_OFFLINE | 0x40000 | 0x400000


class Invalid(Exception):
    """The argument is a fixed stage code, never a path or exception string."""


def require(condition, code):
    if not condition:
        raise Invalid(code)


def stamp(path, *, directory=False, limit=MAX_BYTES):
    info = path.lstat()
    require(not getattr(info, "st_file_attributes", 0) & UNSAFE, "redirected")
    if directory:
        require(stat.S_ISDIR(info.st_mode), "folder")
    else:
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and 0 < info.st_size <= limit,
                "regular_file")
    return info.st_dev, info.st_ino, info.st_mtime_ns, info.st_size


def local_tree(path):
    require(path.is_absolute() and ".." not in path.parts, "not_local")
    for component in (*reversed(path.parents), path):
        stamp(component, directory=True)
    require(path.resolve(strict=True) == path, "redirected")


@contextmanager
def stable_file(path, limit=MAX_BYTES):
    before = stamp(path, limit=limit)
    with path.open("rb") as stream:
        opened = os.fstat(stream.fileno())
        require((opened.st_dev, opened.st_ino) == before[:2] and opened.st_nlink == 1, "file_changed")
        yield stream
    require(stamp(path, limit=limit) == before, "file_changed")


def fingerprint(path, limit=MAX_BYTES):
    with stable_file(path, limit) as stream:
        return file_digest(stream, "sha256").hexdigest()


def tree_digest(files):
    # check_package.check_portable uses the desktop's component-wise UTF-16 sort.
    rows = sorted(files.items(), key=lambda pair: tuple(part.encode("utf-16-be") for part in pair[0].split("/")))
    return sha256(json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def portable_reference(path, expected_hash):
    """Read only staged ZIP members. No archive-supplied path is ever opened on disk."""
    files, seen = {}, set()
    readme = None
    with stable_file(path) as source:
        require(file_digest(source, "sha256").hexdigest() == expected_hash, "zip_digest")
        source.seek(0)
        with ZipFile(source) as archive:
            members = archive.infolist()
            require(not archive.comment and len(members) <= 512
                    and sum(m.file_size for m in members) <= MAX_BYTES, "zip_size")
            for member in members:
                name = member.filename
                require(name == member.orig_filename and name.casefold() not in seen
                        and member.compress_type == ZIP_DEFLATED and member.create_system == 0
                        and member.external_attr == 0x20 and not (member.flag_bits & 1)
                        and not member.extra and not member.comment and member.file_size > 0, "zip_metadata")
                seen.add(name.casefold())
                if name == README:
                    require(member.file_size <= 64 * 1024, "readme")
                    readme = sha256(archive.read(member)).hexdigest()
                    continue
                require(name.startswith(PREFIX), "zip_scope")
                relative = name[len(PREFIX):]
                parts = relative.split("/")
                require(all(re.fullmatch(r"[\w. -]+", part) and not part.endswith((" ", "."))
                            and not os.path.isreserved(part) for part in parts)
                        and (len(parts) == 1 or "/".join(parts[:-1]) in FOLDERS)
                        and not relative.casefold().startswith("uninstall"), "zip_path")
                if relative == MARKER:
                    require(member.file_size == len(MARKER_BYTES) and archive.read(member) == MARKER_BYTES,
                            "marker")
                with archive.open(member) as stream:
                    files[relative] = file_digest(stream, "sha256").hexdigest()
    require(readme and {DESKTOP, RUNTIME, MARKER, "resources/app.asar"} <= files.keys()
            and len(files) - 1 == 151, "zip_inventory")
    return files, readme


def inventory(root, expected, portable):
    """Reject extra directories before descent, including empty ones."""
    pending = [root]
    directories, files = {}, {}
    uninstaller = None
    total = 0
    while pending:
        parent = pending.pop()
        directories[parent.relative_to(root).as_posix()] = stamp(parent, directory=True)
        with os.scandir(parent) as entries:
            for entry in entries:
                child = parent / entry.name
                relative = child.relative_to(root).as_posix()
                if relative in FOLDERS:
                    stamp(child, directory=True)
                    pending.append(child)
                    continue
                if relative not in expected:
                    require(not portable and parent == root and not uninstaller
                            and re.fullmatch(r"Uninstall[\w ()\-\.]{0,100}\.exe", entry.name), "unexpected_entry")
                    uninstaller = relative
                record = stamp(child)
                total += record[-1]
                require(total <= MAX_BYTES, "tree_size")
                files[relative] = record
    require(directories.keys() == FOLDERS | {"."} and expected <= files.keys()
            and portable == (uninstaller is None), "inventory")
    return directories, files, uninstaller


def uninstall_digest(path):
    """Identify the one permitted NSIS executable, without running it."""
    with stable_file(path, 32 * MIB) as stream:
        data = stream.read(32 * MIB + 1)
    offset = int.from_bytes(data[60:64], "little")
    require(len(data) <= 32 * MIB and data[:2] == b"MZ" and offset >= 64
            and data[offset:offset + 4] == b"PE\0\0" and b"\xef\xbe\xad\xdeNullsoftInst" in data,
            "nsis_header")
    return sha256(data).hexdigest()


def compare(root, phase, reference, readme):
    require(phase in PHASES, "phase")
    local_tree(root)
    portable = phase == "portable"
    expected = set(reference)
    if portable:
        require({p.name for p in root.parent.iterdir()} == {"App", "Readme.txt"}
                and fingerprint(root.parent / "Readme.txt", 64 * 1024) == readme, "readme")
    else:
        expected.remove(MARKER)
    baseline = inventory(root, expected, portable)
    actual = {}
    for relative in sorted(expected):
        file = root / relative
        require(stamp(file) == baseline[1][relative], "file_changed")
        actual[relative] = fingerprint(file)
        require(actual[relative] == reference[relative], "payload_mismatch")
    uninstall = uninstall_digest(root / baseline[2]) if baseline[2] else None
    require(inventory(root, expected, portable) == baseline, "tree_changed")
    # An install must lack the marker on disk. Add the ZIP's already verified
    # marker ONLY to the digest so all three phases bind to the same App tree.
    if not portable:
        actual[MARKER] = reference[MARKER]
    require(actual == reference, "payload_mismatch")
    return dict(files=len(actual) - 1, tree_digest=tree_digest(actual),
                desktop_sha256=actual[DESKTOP], uninstaller_sha256=uninstall)


def guest_account():
    kernel = ctypes.WinDLL("kernel32")
    security = ctypes.WinDLL("advapi32")
    session = ctypes.c_uint32(0xFFFFFFFF)
    require(kernel.ProcessIdToSessionId(os.getpid(), ctypes.byref(session)), "session")
    if os.environ.get("ABX_WSB_SESSION0") != "1":
        account = ctypes.create_unicode_buffer(257)
        length = ctypes.c_uint32(len(account))
        require(session.value != 0 and security.GetUserNameW(account, ctypes.byref(length))
                and account.value.casefold() == "wdagutilityaccount", "interactive")
        return "interactive"
    require(session.value == 0, "session")
    token = ctypes.c_void_p()
    require(security.OpenProcessToken(ctypes.c_void_p(-1), 0x0008, ctypes.byref(token)), "token")
    try:
        size = ctypes.c_uint32()
        security.GetTokenInformation(token, 1, None, 0, ctypes.byref(size))
        require(ctypes.sizeof(ctypes.c_void_p) <= size.value <= 4096, "token")
        info = ctypes.create_string_buffer(size.value)
        require(security.GetTokenInformation(token, 1, info, len(info), ctypes.byref(size)), "token")
        sid = ctypes.c_void_p.from_buffer(info)
        require(sid.value and security.IsWellKnownSid(sid, 22), "system")
    finally:
        kernel.CloseHandle(token)
    return "system"


def mapped(name, maximum):
    # The controller explicitly maps the input and report roots. Only these
    # two small files may be read over the read-only mapping.
    file = INPUT / name
    stamp(file, limit=maximum)
    with file.open("rb") as stream:
        data = stream.read(maximum + 1)
    require(0 < len(data) <= maximum, "metadata")
    return data


def unique(items):
    result = dict(items)
    require(len(items) == len(result), "metadata")
    return result


def arguments():
    require(os.name == "nt" and sys.version_info[:3] == (3, 13, 15)
            and sys.flags.isolated and sys.flags.dont_write_bytecode
            and Path(__file__) == ROOT / "guest_payload.py", "guest_only")
    require(len(sys.argv) == 7 and sys.argv[1::2] == ["--runtime", "--phase", "--report"], "arguments")
    runtime, phase, report = Path(sys.argv[2]), sys.argv[4], Path(sys.argv[6])
    require(phase in PHASES and report == OUTPUT / f"payload-{phase}.json"
            and runtime.is_absolute() and runtime.drive.lower() == "c:" and ".." not in runtime.parts
            and Path(sys.executable) == runtime and len(runtime.parts) >= 5, "arguments")
    nonce = os.environ.get("ABX_GUEST_NONCE", "")
    require(re.fullmatch("[a-f0-9]{32}", nonce), "nonce")
    account = guest_account()
    require(GUEST.is_dir() and mapped("nonce.txt", 32) == nonce.encode("ascii"), "nonce")
    local_tree(ROOT)
    app = runtime.parents[2]
    if phase == "portable":
        require(app == ROOT / "Agent Blackbox" / "App", "portable_location")
    elif account == "system":
        require(app == ROOT / "Installed", "install_location")
    else:
        local = GUEST / "AppData/Local"
        require(Path(os.environ["LOCALAPPDATA"]) == local and app.parent == local / "Programs",
                "install_location")
    require(runtime == app / RUNTIME, "runtime_location")
    local_tree(runtime.parent)
    require(OUTPUT.is_dir() and not os.path.lexists(report), "report_location")
    meta = json.loads(mapped("build.json", 64 * 1024).decode("utf-8-sig"), object_pairs_hook=unique)
    require(all(re.fullmatch("[a-f0-9]{64}", meta[k]) for k in
                ("guest_payload.py", "portable.zip", "runtime", "binary")), "metadata")
    require(fingerprint(ROOT / "guest_payload.py", MIB) == meta["guest_payload.py"]
            and fingerprint(runtime, 8 * MIB) == meta["runtime"], "runtime_binding")
    return app, phase, report, meta, sha256(nonce.encode("ascii")).hexdigest()


def main():
    try:
        app, phase, target, meta, nonce_hash = arguments()
    except Exception:
        return 2  # No writes without the full guest and destination checks.
    # Bind failures to the validated inputs, without presenting expected hashes
    # as measurements of any files that could not be verified.
    report = dict(schema=SCHEMA, phase=phase, result="FAIL", nonce_sha256=nonce_hash,
                  expected_portable_sha256=meta["portable.zip"], helper_sha256=meta["guest_payload.py"],
                  error="verification_incomplete")
    try:
        reference, readme = portable_reference(ROOT / "portable.zip", meta["portable.zip"])
        require(reference[DESKTOP] == meta["binary"] and reference[RUNTIME] == meta["runtime"], "build")
        runtime = {p.removeprefix("resources/runtime/"): h for p, h in reference.items()
                   if p.rpartition("/")[0] == "resources/runtime"}
        rows = "".join(f"{name} {runtime[name]}\n" for name in sorted(runtime))
        require(sha256(rows.encode()).hexdigest() == PYTHON_MANIFEST, "python_manifest")
        evidence = compare(app, phase, reference, readme)
        report = dict(schema=SCHEMA, phase=phase, result="PASS",
                      nonce_sha256=nonce_hash, portable_sha256=meta["portable.zip"], **evidence)
    except Invalid as exc:
        if str(exc) in FAILURE_CODES:
            report["error"] = str(exc)
    except Exception:
        pass  # No raw exception text in guest evidence.
    try:
        with target.open("x", encoding="ascii") as stream:
            json.dump(report, stream, separators=(",", ":"))
    except Exception:
        return 3
    return 0 if report.get("result") == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
