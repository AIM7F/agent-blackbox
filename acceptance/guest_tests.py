"""Stage indexed fixtures and run the Windows Python suite in an offline Sandbox.

The controller imports stage_inputs. Executing this file directly is guest-only.
No tests, product modules, provider binaries or account folders are loaded at import.
Native Linux/macOS publishing cases run separately, never as skipped Windows tests.
"""
from __future__ import annotations

import ast
import ctypes
from hashlib import file_digest, sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import time
from zipfile import ZipFile


HERE = Path(__file__).resolve()
INPUT = Path(r"C:\ABXInput")
ROOT = Path(r"C:\BlackboxExercise")
OUTPUT = Path(r"C:\ABXResult\unit.json")
WORK = ROOT / "UnitWork"
SOURCE = WORK / "src"
INTERPRETER = WORK / "python"
SHELL = Path(r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe")
GIT_TEST = "tests.test_vault.ProjectTest.test_git_evidence_staged_worktree_no_config_execution"
MIB = 1024 * 1024
# verify_archive_pair.py reads FIXTURES to reconstruct the *historical* 0.1.3
# archive layout. It must never silently expand when the Windows suite grows.
ARCHIVE_MODULES = ("adapters", "connections", "continuity", "handoff_scope", "licenses", "mixed_lead",
                   "portable", "privacy", "privacy_assignments", "history_contention", "project_boundaries",
                   "jobs_evidence", "scheduler", "scheduler_finalization", "service", "session_binding",
                   "vault", "vault_stress")
ADDED_MODULES = (
    "portable_discovery", "relocated_jobs", "restore_ownership", "review_drift",
    "exit_save", "library_owner", "review_targets", "task_scopes",
)
MODULES = ARCHIVE_MODULES + ADDED_MODULES
POSIX_ONLY = frozenset({"tests/test_publish_portability.py"})
WINDOWS_VERSION = "0.1.4"
# Imported by offline checks. Never invoke CLI entry points or profile access.
LEAD_HELPERS = ("acceptance/live_codex.py", "acceptance/live_handoff.py", "acceptance/live_mixed.py",
                "acceptance/ordinary_user.py")
# Opt-in, fixed Git for Windows 2.55.0.windows.5 x64. No config, credential
# helpers, templates, shells or tools from the user's profile are ever copied.
GIT_SOURCE = Path("C:/Program Files/Git/mingw64/bin")
GIT_DIR = WORK / "tools"
GIT_FILES = ("git.exe", "libiconv-2.dll", "libintl-8.dll", "libpcre2-8-0.dll", "zlib1.dll")
GIT_MANIFEST = "0a73effd185b8f9c4e1dbee418076f561d88ed54f73db4b4c978dc040b1fa7bd"
FIXTURES = frozenset({
    *LEAD_HELPERS,
    "LICENSE", "NOTICE", "package.json", "package-lock.json", "tests/__init__.py",
    "scripts/runtime.py", "scripts/check_licenses.py",
    "schemas/continuity-1.0.schema.json", "schemas/continuity-1.0.example.json",
    "desktop/bridge.cjs", "desktop/main.cjs", "desktop/preload.cjs",
    "ui/src/api.ts", "ui/src/app-context.ts", "ui/src/diff.ts", "ui/src/locale.ts",
    "ui/src/changes.tsx", "ui/src/collaboration.tsx", "ui/src/main.tsx", "ui/src/overview.tsx",
    "ui/src/recovery.tsx", "ui/src/settings.tsx", "ui/src/shared.tsx", "ui/src/timeline.tsx",
    *(f"tests/test_{name}.py" for name in ARCHIVE_MODULES),
})
WINDOWS_FIXTURES = FIXTURES | {"desktop/display.cjs", *(f"tests/test_{name}.py" for name in ADDED_MODULES)}
BACKEND = {
    *(f"blackbox/{name}.py" for name in (
        "__init__", "__main__", "connections", "continuity", "continuity_contract", "continuity_render",
        "jobs_activity", "jobs_evidence", "jobs_plan", "jobs_process", "jobs_windows", "jobs_workspace", "messages",
        "observer", "portable", "privacy", "projects", "scheduler", "service", "storage", "vault",
        "vault_git", "vault_io", "vault_paths")),
    *(f"blackbox/adapters/{name}.py" for name in (
        "__init__", "_antigravity", "_claude", "_codex", "_events", "_gemini", "_launch", "_reader")),
}

# The 34 original entries in the pinned python-3.13.15-embed-amd64.zip in scripts/runtime.py.
# MANIFEST hashes lines of "name SHA256\n" sorted by exact name. Re-review on a Python update.
RUNTIME = """LICENSE.txt _asyncio.pyd _bz2.pyd _ctypes.pyd _decimal.pyd _elementtree.pyd
_hashlib.pyd _lzma.pyd _multiprocessing.pyd _overlapped.pyd _queue.pyd _socket.pyd _sqlite3.pyd
_ssl.pyd _uuid.pyd _wmi.pyd _zoneinfo.pyd libcrypto-3.dll libffi-8.dll libssl-3.dll pyexpat.pyd
python.cat python.exe python3.dll python313._pth python313.dll python313.zip pythonw.exe select.pyd
sqlite3.dll unicodedata.pyd vcruntime140.dll vcruntime140_1.dll winsound.pyd""".split()
MANIFEST = "ee2ea8d4b37d66db34e7230e40f62c949e3f3c31ab06b69a000f6cce2d0c7591"


def require(condition):
    if not condition:
        raise ValueError("guest_unit_precondition")


def regular(path: Path, limit: int = 8 * MIB):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and 0 < info.st_size <= limit)
    require(not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def digest(path: Path):
    regular(path)
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def normalized(data: bytes):
    return sha256(data.replace(b"\r\n", b"\n")).hexdigest()


def check_version(read):
    """Bind both the staged project and the guest's installed sources to this suite."""
    package = json.loads(read("package.json"))
    lock = json.loads(read("package-lock.json"))
    tree = ast.parse(read("blackbox/__init__.py").decode("utf-8"))
    versions = [node.value.value for node in tree.body if isinstance(node, ast.Assign)
                and isinstance(node.value, ast.Constant)
                and any(isinstance(t, ast.Name) and t.id == "__version__" for t in node.targets)]
    require(package["version"] == lock["version"] == lock["packages"][""]["version"] == WINDOWS_VERSION
            and versions == [WINDOWS_VERSION])


def _indexed():
    """Read regular Git blobs only. Never copy the checkout, an installed home or a cache."""
    root = HERE.parents[1]
    env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "PATH", "PATHEXT") if k in os.environ}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_NO_LAZY_FETCH="1",
               GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0")

    def git(*args, data=b""):
        return subprocess.run(["git", "--no-replace-objects", *args], cwd=root, input=data, env=env,
                              capture_output=True, check=True, timeout=30).stdout

    rows = git("ls-files", "--stage", "-z", "--", "tests", "blackbox", "desktop", "ui/src",
               "scripts/check_licenses.py", "scripts/runtime.py", "package.json", "package-lock.json",
               "LICENSE", "NOTICE", "schemas", *LEAD_HELPERS)
    selected, separate = {}, set()
    for entry in rows.rstrip(b"\0").split(b"\0"):
        metadata, name = entry.split(b"\t", 1)
        name = name.decode("utf-8")
        mode, oid, stage = metadata.split()
        if name in POSIX_ONLY:
            require(mode in (b"100644", b"100755") and stage == b"0" and name not in separate)
            separate.add(name)
            continue
        if name not in WINDOWS_FIXTURES and name not in BACKEND:
            # Don't silently leave out new test modules or source files used by the license check.
            require(not name.endswith((".py", ".ts", ".tsx", ".cjs")))
            continue
        require(mode in (b"100644", b"100755") and stage == b"0" and name not in selected)
        selected[name] = oid
    require(selected.keys() == WINDOWS_FIXTURES | BACKEND and separate == POSIX_ONLY)
    request = b"".join(v + b"\n" for v in selected.values())
    sizes = git("cat-file", "--batch-check", data=request).splitlines()
    total = 0
    for oid, row in zip(selected.values(), sizes, strict=True):
        key, kind, length = row.split()
        require(oid == key and kind == b"blob" and 0 < int(length) <= 2 * MIB)
        total += int(length)
    require(total <= 16 * MIB)
    blobs = BytesIO(git("cat-file", "--batch", data=request))
    for name, oid in selected.items():
        key, kind, length = blobs.readline().split()
        require(oid == key and kind == b"blob" and 0 < int(length) <= 2 * MIB)
        selected[name] = blobs.read(int(length))
        require(blobs.read(1) == b"\n")
    check_version(selected.__getitem__)
    return selected


def git_fixture_files(directory):
    """Read five fixed NTFS program files and pin both their names and their bytes."""
    require(directory in (GIT_SOURCE, GIT_DIR) and directory.resolve(strict=True) == directory)
    for parent in (directory, *directory.parents):
        info = parent.lstat()
        require(stat.S_ISDIR(info.st_mode)
                and not info.st_file_attributes & (stat.FILE_ATTRIBUTE_REPARSE_POINT | stat.FILE_ATTRIBUTE_OFFLINE))
    if directory == GIT_DIR:
        require({f.name for f in directory.iterdir()} == set(GIT_FILES))
    files = {}
    for name in GIT_FILES:
        path = directory / name
        before = path.lstat()
        require(stat.S_ISREG(before.st_mode) and 0 < before.st_size <= 5 * MIB
                and not before.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)
        # The system installation deliberately uses hard links. The guest's copies must not.
        require(directory == GIT_SOURCE or before.st_nlink == 1)
        require(not before.st_file_attributes & stat.FILE_ATTRIBUTE_OFFLINE)
        with path.open("rb") as stream:
            require(os.path.samestat(before, os.fstat(stream.fileno())))
            data = stream.read(5 * MIB + 1)
            require(len(data) == before.st_size and os.path.samestat(before, path.lstat()))
        files[name] = data
    rows = "".join(f"{n} {sha256(data).hexdigest()}\n" for n, data in sorted(files.items()))
    require(sha256(rows.encode("ascii")).hexdigest() == GIT_MANIFEST)
    return files


def stage_inputs(incoming: Path, *, include_git=False) -> dict[str, str]:
    """Controller helper. Create exactly two previously absent files in its private input folder."""
    require(os.name == "nt" and incoming.is_absolute() and incoming.is_dir()
            and not incoming.drive.startswith("\\") and ".." not in incoming.parts)
    require(not any(p.is_symlink() or p.is_junction() for p in (incoming, *incoming.parents)))
    bundle = incoming / "unit.zip"
    script = incoming / "guest_tests.py"
    require(not bundle.exists() and not script.exists())
    selected = _indexed()
    backend = {n: normalized(selected[n]) for n in sorted(BACKEND)}
    payload = BytesIO()
    with ZipFile(payload, "w") as archive:
        for name in sorted(WINDOWS_FIXTURES):
            archive.writestr(name, selected[name])
        archive.writestr("backend.json", json.dumps(backend, sort_keys=True))
        if include_git:
            for name, data in git_fixture_files(GIT_SOURCE).items():
                archive.writestr("tools/" + name, data)
    require(payload.tell() <= 8 * MIB)
    regular(HERE)
    with script.open("xb") as output:
        output.write(HERE.read_bytes())
    with bundle.open("xb") as output:
        output.write(payload.getbuffer())
    require(digest(script) == digest(HERE) and digest(bundle) == sha256(payload.getbuffer()).hexdigest())
    evidence = {p.name: digest(p) for p in (script, bundle)}
    if include_git:
        evidence["git_fixture"] = GIT_MANIFEST
    return evidence


def guest_identity():
    """Require a real guest account, a per-run nonce and the controller's fixed locations."""
    require(os.name == "nt" and sys.version_info[:3] == (3, 13, 15) and sys.flags.isolated)
    require(HERE == ROOT / "guest_tests.py" and ROOT.resolve(strict=True) == ROOT)
    name = ctypes.create_unicode_buffer(257)
    length, session = ctypes.c_uint32(len(name)), ctypes.c_uint32()
    require(ctypes.WinDLL("advapi32").GetUserNameW(name, ctypes.byref(length)))
    require(ctypes.WinDLL("kernel32").ProcessIdToSessionId(os.getpid(), ctypes.byref(session)))
    account = name.value.casefold()
    if account == "system":
        require(os.environ.get("ABX_WSB_SESSION0") == "1" and session.value == 0)
        require((Path("C:/Users") / "WDAGUtilityAccount").is_dir())
    else:
        require(account == "wdagutilityaccount" and session.value != 0)
    nonce = os.environ.get("ABX_GUEST_NONCE", "")
    require(re.fullmatch("[0-9a-f]{32}", nonce) and (INPUT / "nonce.txt").read_bytes() == nonce.encode())
    require(OUTPUT.parent.is_dir() and not OUTPUT.exists())
    meta = json.loads((INPUT / "build.json").read_text(encoding="utf-8-sig"))
    require(digest(HERE) == meta["guest_tests.py"] and digest(ROOT / "unit.zip") == meta["unit.zip"])
    if "git_fixture" in meta:
        require(account == "system" and meta["git_fixture"] == GIT_MANIFEST)
    return meta, ("SYSTEM" if account == "system" else "WDAGUtilityAccount"), nonce


def offline(account):
    """Read only guest network and machine metadata. No outbound connection or active probe."""
    command = r"""
    $ErrorActionPreference = 'Stop'
    $computer = Get-CimInstance -ClassName Win32_ComputerSystem
    if ($computer.Manufacturer -ne 'Microsoft Corporation' -or $computer.Model -ne 'Virtual Machine') {exit 41}
    $system = [System.Security.Principal.WindowsIdentity]::GetCurrent().IsSystem
    if ($system -ne EXPECTED_SYSTEM) {exit 42}
    if (@(Get-NetAdapter | Where-Object { $_.Status -eq 'Up' }).Count -gt 0) {exit 43}
    if (@(Get-NetRoute | Where-Object { $_.DestinationPrefix -in '::/0','0.0.0.0/0' }).Count -gt 0) {exit 44}
    exit 0
    """.replace("EXPECTED_SYSTEM", "$true" if account == "SYSTEM" else "$false")
    args = [str(SHELL), "-NoProfile", "-NonInteractive", "-Command", command]
    return subprocess.run(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                          timeout=30, creationflags=subprocess.CREATE_NO_WINDOW).returncode == 0


def prepare(runtime: Path, with_git=False):
    """Make a new guest-only fixture tree. The installed runtime remains entirely unchanged."""
    require(not WORK.exists() and shutil.disk_usage(ROOT).free > 1024 * MIB)
    require(runtime.resolve(strict=True) == runtime and runtime.drive.casefold() == "c:"
            and tuple(s.lower() for s in runtime.parts[-3:]) == ("resources", "runtime", "python.exe"))
    parent = runtime.parent
    verified = {n: digest(parent / n) for n in RUNTIME}
    proof = "".join(f"{n} {verified[n]}\n" for n in sorted(verified)).encode()
    require(sha256(proof).hexdigest() == MANIFEST)
    WORK.mkdir(mode=0o700)
    for directory in (INTERPRETER, SOURCE, WORK / "home", WORK / "tmp"):
        directory.mkdir(mode=0o700)
    # The standard nested 'python -m unittest' fixture imports its own app.py
    # from its working directory. Keep the product's isolated _pth intact and
    # use standard Windows cwd semantics only in this disposable interpreter.
    for name in RUNTIME:
        if name == "python313._pth":
            continue
        target = INTERPRETER / name
        shutil.copyfile(parent / name, target)
        require(digest(target) == verified[name])

    def save(name, data):
        dest = SOURCE / name
        dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with dest.open("xb") as stream:
            stream.write(data)

    with ZipFile(ROOT / "unit.zip") as archive:
        binaries = {"tools/" + name for name in GIT_FILES} if with_git else set()
        allowed = WINDOWS_FIXTURES | {"backend.json"} | binaries
        require(set(archive.namelist()) == allowed and len(archive.infolist()) == len(allowed))
        require(all(0 < i.file_size <= (5 if i.filename in binaries else 2) * MIB
                    and not i.compress_type for i in archive.infolist()))
        if with_git:
            GIT_DIR.mkdir(mode=0o700)
            for name in GIT_FILES:
                with (GIT_DIR / name).open("xb") as destination:
                    destination.write(archive.read("tools/" + name))
            git_fixture_files(GIT_DIR)
        for name in sorted(WINDOWS_FIXTURES):
            save(name, archive.read(name))
        checked = json.loads(archive.read("backend.json"))
    require(checked.keys() == BACKEND)
    for name in sorted(BACKEND):
        path = parent / name
        regular(path, 2 * MIB)
        require(path.resolve(strict=True) == path)
        content = path.read_bytes()
        require(normalized(content) == checked[name])
        save(name, content)
    check_version(lambda name: (SOURCE / name).read_bytes())


def environment(nonce, account):
    home, temp = WORK / "home", WORK / "tmp"
    for name in ("Local", "Roaming"):
        (home / name).mkdir(mode=0o700)
    env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "COMSPEC", "PATHEXT", "SYSTEMDRIVE")
           if k in os.environ}
    env.update(PATH=os.pathsep.join((str(SHELL.parent), str(SHELL.parents[2]))),
               PSModulePath=str(SHELL.parent / "Modules"),
               HOME=str(home), USERPROFILE=str(home), APPDATA=str(home / "Roaming"),
               LOCALAPPDATA=str(home / "Local"), TEMP=str(temp), TMP=str(temp), TMPDIR=str(temp),
               PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1", PYTHONNOUSERSITE="1",
               GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0",
               ABX_GUEST_NONCE=nonce)
    if account == "SYSTEM":
        env["ABX_WSB_SESSION0"] = "1"
    return env


PORTABLE_FIELDS = frozenset({"elevated", "token_owner_is_user"} | {
    f"{object_type}_{field}" for object_type in ("directory", "marker")
    for field in ("owner_is_user", "owner_is_token_owner", "owner_alias", "owner_text_is_user",
                  "dacl_protected", "dacl_matches_policy", "policy_accepts")
})


def check_portable_diagnostics(values):
    require(type(values) is dict and values.keys() == PORTABLE_FIELDS
            and all(value is None or type(value) is bool for value in values.values()))


def describe_permissions(values, kind, sddl, account, policy):
    """Separate a literal owner-prefix mismatch from the remaining access rules."""
    folder = kind == "directory"
    values[f"{kind}_policy_accepts"] = policy(sddl, account, folder=folder)
    match = re.fullmatch(r"O:([A-Z]{2}|S-[0-9-]+)D:(.*)", sddl)
    if match:
        owner, dacl = match.groups()
        values[f"{kind}_owner_alias"] = len(owner) == 2
        values[f"{kind}_owner_text_is_user"] = owner == account
        values[f"{kind}_dacl_protected"] = "P" in dacl.partition("(")[0]
        # Hypothetical text only. Never apply a descriptor or alter a test verdict.
        values[f"{kind}_dacl_matches_policy"] = policy(f"O:{account}D:{dacl}", account, folder=folder)


def portable_diagnostics():
    """Inspect this offline worker's token and two disposable objects. No identity leaves this function."""
    values = dict.fromkeys(sorted(PORTABLE_FIELDS))
    try:
        from ctypes import wintypes as w
        from blackbox import portable

        advapi = ctypes.WinDLL("advapi32.dll", winmode=0x800)
        kernel = ctypes.WinDLL("kernel32.dll", winmode=0x800)
        ptr = ctypes.POINTER(w.LPVOID)
        advapi.OpenProcessToken.argtypes = [w.HANDLE, w.DWORD, ctypes.POINTER(w.HANDLE)]
        advapi.GetTokenInformation.argtypes = [w.HANDLE, w.INT, w.LPVOID, w.DWORD, ctypes.POINTER(w.DWORD)]
        advapi.EqualSid.argtypes = [w.LPVOID, w.LPVOID]
        advapi.GetNamedSecurityInfoW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, ptr, ptr, ptr, ptr, ptr]
        advapi.GetNamedSecurityInfoW.restype = w.DWORD
        kernel.CloseHandle.argtypes = [w.HANDLE]
        kernel.LocalFree.argtypes = [w.LPVOID]
        kernel.LocalFree.restype = w.LPVOID
        token = w.HANDLE()

        def token_info(number):
            length = w.DWORD()
            advapi.GetTokenInformation(token, number, None, 0, ctypes.byref(length))
            require(0 < length.value < 65536)
            data = ctypes.create_string_buffer(length.value)
            require(advapi.GetTokenInformation(token, number, data, length, ctypes.byref(length)))
            return data

        require(advapi.OpenProcessToken(w.HANDLE(-1), 0x0008, ctypes.byref(token)))  # TOKEN_QUERY
        try:
            values["elevated"] = bool(w.DWORD.from_buffer(token_info(20)).value)  # TokenElevation
            user_data, owner_data = token_info(1), token_info(4)  # TokenUser, TokenOwner
            user, default_owner = w.LPVOID.from_buffer(user_data), w.LPVOID.from_buffer(owner_data)
            require(user and default_owner)
            values["token_owner_is_user"] = bool(advapi.EqualSid(user, default_owner))
        finally:
            kernel.CloseHandle(token)
        account = portable.process_sid()

        def inspect(path, kind):
            owner, descriptor = w.LPVOID(), w.LPVOID()
            # Compare binary identities independently of Windows' canonical SDDL abbreviations.
            if not advapi.GetNamedSecurityInfoW(str(path), 1, 1, ctypes.byref(owner), None, None,
                                                None, ctypes.byref(descriptor)):
                try:
                    if owner:
                        values[f"{kind}_owner_is_user"] = bool(advapi.EqualSid(owner, user))
                        values[f"{kind}_owner_is_token_owner"] = bool(advapi.EqualSid(owner, default_owner))
                finally:
                    kernel.LocalFree(descriptor)
            describe_permissions(values, kind, portable._security_descriptor(path), account, portable._private)

        scratch = WORK / "tmp" / "owner-probe"
        require(scratch.parent.resolve(strict=True) == scratch.parent)
        scratch.mkdir(mode=0o700)
        try:
            inspect(scratch, "directory")
            marker = scratch / "probe"
            with marker.open("xb"):
                pass
            try:
                inspect(marker, "marker")
            finally:
                marker.unlink()
        finally:
            scratch.rmdir()
    except Exception:
        # Unavailable observations remain null. Never serialize an exception, SID, path or SDDL.
        pass
    check_portable_diagnostics(values)
    return values


def run_tests(with_git=False):
    """Run only the complete Windows suite and emit sanitized identifiers."""
    import unittest

    expected = INTERPRETER / "python.exe"
    require(Path(sys.executable) == expected and Path.cwd() == SOURCE and sys.flags.no_site)
    require(Path.home() == WORK / "home" and Path(os.environ["TEMP"]) == WORK / "tmp")
    require(all(Path(item).is_relative_to(INTERPRETER) for item in sys.path))
    require(not any(shutil.which(n) for n in ("git", "codex", "claude", "gemini", "agy", "node")))
    sys.path.insert(0, str(SOURCE))
    permitted = {expected, SHELL, SHELL.parents[2] / "icacls.exe"}
    git = None
    original_path = os.environ["PATH"]
    if with_git:
        from acceptance.ordinary_user import GitEvidence, EXPECTED_GIT
        git_fixture_files(GIT_DIR)
        git = GitEvidence(GIT_DIR / "git.exe", WORK / "tmp")

    def expose_git():
        os.environ["PATH"] = str(GIT_DIR) + os.pathsep + original_path
        require(Path(shutil.which("git") or "") == git.binary and Path(shutil.which("git.exe") or "") == git.binary)

    def restrict(event, args):
        if event in ("socket.connect", "socket.getaddrinfo", "socket.sendto", "socket.bind", "os.system"):
            raise PermissionError("offline_fixture_only")
        if event == "subprocess.Popen":
            # CPython on Windows audits (None, command_line, cwd, env) for
            # ordinary argv lists. Each authorized executable has a fixed
            # space-free path, so reject ambiguous quotes and relative names.
            override, command = args[:2]
            require(isinstance(command, str))
            program, _, _ = command.partition(" ")
            if program.casefold() == "powershell.exe":
                program = shutil.which("powershell.exe") or ""
            if git and git.active and program.casefold() == str(git.binary).casefold():
                require(override == str(git.binary))
            else:
                require(program.casefold() in {str(p).casefold() for p in permitted})
            require(override is None or override.casefold() == program.casefold())

    sys.addaudithook(restrict)
    # Discovery needs to see Git for its availability decorator. Only the
    # designated fixture can actually run it and only with the approved argv.
    if git:
        expose_git()
    try:
        suite = unittest.defaultTestLoader.discover(str(SOURCE / "tests"), top_level_dir=str(SOURCE))
    finally:
        os.environ["PATH"] = original_path
    permissions = portable_diagnostics()
    planned = suite.countTestCases()
    expected_cases = {}
    for module in MODULES:
        tree = ast.parse((SOURCE / "tests" / f"test_{module}.py").read_text(encoding="utf-8"))
        expected_cases["test_" + module] = sum(
            isinstance(node, ast.FunctionDef) and node.name.startswith("test_") for node in ast.walk(tree))
    errors, failures, skipped = [], [], []
    modules = {}

    def ident(test):
        value = test.id()
        return value if re.fullmatch(r"[a-zA-Z0-9._]{1,180}", value) else "unknown"

    def problem(test, error):
        cls, _, frame = error
        item = {"test": ident(test), "type": cls.__name__[:64]}
        while frame:
            location = Path(frame.tb_frame.f_code.co_filename)
            if location.is_relative_to(SOURCE) and location.relative_to(SOURCE).as_posix() in WINDOWS_FIXTURES | BACKEND:
                item.update(source=location.relative_to(SOURCE).as_posix(), line=frame.tb_lineno)
            frame = frame.tb_next
        return item

    class Result(unittest.TestResult):
        successful = 0

        def startTest(self, test):
            super().startTest(test)
            name = test.__class__.__module__.split(".")[-1]
            modules[name] = modules.get(name, 0) + 1
            if git and ident(test) == GIT_TEST:
                expose_git()
                git.active = True
                subprocess.run = git.run

        def stopTest(self, test):
            if git and git.active:
                git.active = False
                subprocess.run = git.original
                os.environ["PATH"] = original_path
            super().stopTest(test)

        def addSuccess(self, test):
            self.successful += 1

        def addFailure(self, test, err):
            failures.append(problem(test, err))

        def addError(self, test, err):
            errors.append(problem(test, err))

        def addSubTest(self, test, subtest, err):
            if err is not None:
                (failures if issubclass(err[0], test.failureException) else errors).append(problem(test, err))

        def addSkip(self, test, reason):
            skipped.append(ident(test))

    result = Result()
    started = time.monotonic()
    suite.run(result)
    complete = (planned == sum(expected_cases.values()) == result.testsRun
                and modules == expected_cases and min(expected_cases.values()) > 0)
    evidence = {}
    if git:
        git_fixture_files(GIT_DIR)
        require(not git.active and subprocess.run == git.original and os.environ["PATH"] == original_path)
        evidence["git_fixture"] = dict(manifest=GIT_MANIFEST, calls=dict(git.calls), modified=git.modified,
                                       staged=git.staged, unchanged=True)
    passed = (complete and not errors and not failures and skipped in ([], [GIT_TEST])
              and (not git or (not skipped and git.calls == EXPECTED_GIT and git.staged and git.modified))
              and result.successful + len(skipped) == planned and not result.unexpectedSuccesses
              and not result.expectedFailures)
    return dict(planned=planned, tests_run=result.testsRun, modules=modules, successful=result.successful,
                failures=failures[:32], errors=errors[:32], skipped=skipped[:32],
                failure_count=len(failures), error_count=len(errors), skip_count=len(skipped),
                seconds=round(time.monotonic() - started, 3), complete=complete,
                passed=passed, full_pass=bool(passed and not skipped), portable_diagnostics=permissions, **evidence)


def diagnostic(exc):
    """Return only a controlled code location. Never forward exceptions, argv or console logs."""
    frame, line = exc.__traceback__, 0
    while frame:
        if frame.tb_frame.f_code is not require.__code__ and Path(frame.tb_frame.f_code.co_filename) == HERE:
            line = frame.tb_lineno
        frame = frame.tb_next
    return {"error_type": type(exc).__name__[:64], "line": line}


def main():
    try:
        meta, account, nonce = guest_identity()
        with_git = "git_fixture" in meta
        if sys.argv[1:] == ["--worker"]:
            require(Path(sys.executable) == INTERPRETER / "python.exe"
                    and digest(Path(sys.executable)) == meta["runtime"] and offline(account))
            print(json.dumps(run_tests(with_git), separators=(",", ":")))
            return 0
        require(len(sys.argv) == 5 and sys.argv[1] == "--runtime" and sys.argv[3] == "--report")
        runtime = Path(sys.argv[2])
        require(Path(sys.argv[4]) == OUTPUT and runtime == Path(sys.executable)
                and digest(runtime) == meta["runtime"])
    except Exception as exc:
        if sys.argv[1:] == ["--worker"]:
            print(json.dumps(diagnostic(exc)))
        return 12
    report = {"nonce_sha256": sha256(nonce.encode()).hexdigest(), "unit_sha256": meta["unit.zip"],
              "account": account, "python": sys.version.split()[0], "result": "INCOMPLETE",
              "passed": False, "full_pass": False, "checks": {}, "stage": "offline_at_start"}
    checks = report["checks"]
    try:
        checks["offline_at_start"] = offline(account)
        require(checks["offline_at_start"])
        report["stage"] = "prepare"
        prepare(runtime, with_git)
        report["windows_suite"] = {"version": WINDOWS_VERSION, "target": "win32-x64",
                                   "posix_only": sorted(Path(name).stem for name in POSIX_ONLY)}
        checks["runtime_and_source"] = True
        report["stage"] = "worker"
        done = subprocess.run([str(INTERPRETER / "python.exe"), "-I", "-S", "-B", "-u", "-X", "utf8",
                               str(HERE), "--worker"], cwd=SOURCE, env=environment(nonce, account),
                              stdin=subprocess.DEVNULL, capture_output=True, timeout=195,
                              creationflags=subprocess.CREATE_NO_WINDOW)
        report["worker_exit"] = done.returncode
        if done.returncode == 12 and len(done.stdout) <= 256:
            issue = json.loads(done.stdout)
            if type(issue.get("line")) is int and re.fullmatch("[A-Za-z0-9_]{1,64}", issue["error_type"]):
                report["worker_error"] = {"line": issue["line"], "error_type": issue["error_type"]}
        require(done.returncode == 0 and len(done.stdout) <= 48000)
        result = json.loads(done.stdout)
        require(result.keys() == {"complete", "passed", "full_pass", "tests_run", "planned", "successful",
                                  "failures", "errors", "skipped", "modules", "error_count", "failure_count",
                                  "skip_count", "seconds", "portable_diagnostics"} | ({"git_fixture"} if with_git else set()))
        check_portable_diagnostics(result["portable_diagnostics"])
        report["stage"] = "offline_at_end"
        checks["offline_at_end"] = offline(account)
        require(checks["offline_at_end"])
        checks["suite_complete"] = result.pop("complete")
        report.update(result)
        report["result"] = "PASS" if report["full_pass"] else "PASS_WITH_SKIPS" if report["passed"] else "FAIL"
        report["stage"] = "finished"
    except Exception as exc:
        report.update(diagnostic(exc))
    with OUTPUT.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, separators=(",", ":"))
    return 0 if report["passed"] is True else 1


if __name__ == "__main__":
    raise SystemExit(main())
