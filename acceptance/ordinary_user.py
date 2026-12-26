"""Opt-in Windows non-elevated portable storage and Git fixture checks.

Run with CPython 3.13 -I -S -B. Supply --work (a new abx-ordinary-* folder
on a local NTFS D: drive), --git (a reviewed local git.exe) and
--source-sha256 (the independent source manifest digest). The digest covers
sorted UTF-8 lines of 'relative/name.py SHA256\n', with CRLF normalized to
LF inside each source file. The runner records its own digest separately.

Only the listed tests run. No user data, application startup, provider CLI,
credential access, VM operation, identity switch or Internet test is needed.
An ordinary process with a filtered UAC token is identified separately from
a process with a default token. Neither claim proves account group membership.
"""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import redirect_stderr, redirect_stdout
import ctypes
from ctypes import wintypes as w
from datetime import datetime, timezone
from hashlib import sha256
import importlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest


HERE = Path(__file__).absolute()
ROOT = HERE.parents[1]
SOURCES = sorted((
    "blackbox/__init__.py", "blackbox/jobs_windows.py", "blackbox/portable.py",
    "blackbox/privacy.py", "blackbox/storage.py", "blackbox/vault.py",
    "blackbox/vault_git.py", "blackbox/vault_io.py", "blackbox/vault_paths.py",
    "tests/__init__.py", "tests/test_portable.py", "tests/test_vault.py",
))
POLICY = "tests.test_portable.PortablePolicyTests."
STORAGE = "tests.test_portable.PortableStorageTests."
GIT_CASE = "tests.test_vault.ProjectTest.test_git_evidence_staged_worktree_no_config_execution"
CASES = (
    POLICY + "test_python_private_directory_and_inherited_marker",
    POLICY + "test_wrong_owner_public_and_unknown_access_are_rejected",
    POLICY + "test_reparse_and_offline_entries_rejected_before_content",
    STORAGE + "test_user_and_file_owner_use_same_numeric_format",
    STORAGE + "test_private_layout_is_reusable_without_changing_acls",
    STORAGE + "test_reject_wrong_account_and_hardlinked_marker",
    STORAGE + "test_no_adoption_of_an_unmarked_private_folder",
    STORAGE + "test_matching_marker_cannot_override_a_public_acl",
    GIT_CASE,
)
EXPECTED_GIT = {"init": 1, "add": 2, "commit": 1, "rev-parse": 1, "config": 2, "status": 5}
GIT_SETUP = {
    ("init", "--quiet", "-b", "main"): "init",
    ("add", "task.py"): "add",
    ("-c", "user.name=Local Fixture", "-c", "user.email=local@example.invalid",
     "commit", "--quiet", "-m", "initial test input"): "commit",
    ("rev-parse", "HEAD"): "rev-parse",
    ("config", "filter.untrusted.clean", "touch executed.txt"): "config",
    ("config", "core.fsmonitor", "touch executed.txt"): "config",
}
FORBIDDEN = {".git", "userdata", ".agent-blackbox", "agent blackbox", ".codex",
             ".gemini", ".claude", ".antigravity", "appdata", "users", "programdata"}
UNSAFE = stat.FILE_ATTRIBUTE_REPARSE_POINT | stat.FILE_ATTRIBUTE_OFFLINE | 0x40000 | 0x400000


class Refused(Exception):
    """No exception text, paths, command lines or account details go into receipts."""


def require(ok):
    if not ok:
        raise Refused


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def api(lib, name, result, *args):
    fn = getattr(lib, name)
    fn.restype = result
    fn.argtypes = args
    return fn


def check_process():
    """Query this process only. Refuse ambiguous, elevated or impersonated contexts."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    security = ctypes.WinDLL("advapi32", use_last_error=True)
    close = api(kernel, "CloseHandle", w.BOOL, w.HANDLE)
    process = api(kernel, "GetCurrentProcess", w.HANDLE)
    thread = api(kernel, "GetCurrentThread", w.HANDLE)
    output = ctypes.POINTER(w.HANDLE)
    query = 0x0008  # TOKEN_QUERY
    probe = w.HANDLE()
    open_thread = api(security, "OpenThreadToken", w.BOOL, w.HANDLE, w.DWORD, w.BOOL, output)
    if open_thread(thread(), query, True, ctypes.byref(probe)):
        close(probe)
        raise Refused
    require(ctypes.get_last_error() == 1008)  # ERROR_NO_TOKEN
    open_process = api(security, "OpenProcessToken", w.BOOL, w.HANDLE, w.DWORD, output)
    token = w.HANDLE()
    require(open_process(process(), query, ctypes.byref(token)))
    try:
        info = api(security, "GetTokenInformation", w.BOOL, w.HANDLE, w.INT, w.LPVOID,
                   w.DWORD, ctypes.POINTER(w.DWORD))

        def value(kind):
            item, length = w.DWORD(), w.DWORD()
            require(info(token, kind, ctypes.byref(item), ctypes.sizeof(item), ctypes.byref(length)))
            require(length.value == ctypes.sizeof(item))
            return item.value

        def member(sid_text):
            convert = api(security, "ConvertStringSidToSidW", w.BOOL, w.LPCWSTR,
                          ctypes.POINTER(w.LPVOID))
            check = api(security, "CheckTokenMembership", w.BOOL, w.HANDLE, w.LPVOID,
                        ctypes.POINTER(w.BOOL))
            free = api(kernel, "LocalFree", w.LPVOID, w.LPVOID)
            sid, enabled = w.LPVOID(), w.BOOL()
            require(convert(sid_text, ctypes.byref(sid)))
            try:
                require(check(None, sid, ctypes.byref(enabled)))
                return bool(enabled.value)
            finally:
                free(sid)

        elevation_type = value(18)  # TokenElevationType
        require(elevation_type in (1, 3) and value(20) == 0)  # TokenElevation
        require(value(12) > 0 and value(26) == 0)  # TokenSessionId, TokenUIAccess
        require(member("S-1-5-4") and not member("S-1-5-32-544"))  # Interactive, Administrators
        owner, length = ctypes.create_string_buffer(256), w.DWORD()
        require(info(token, 1, owner, len(owner), ctypes.byref(length)))  # TokenUser
        well_known = api(security, "IsWellKnownSid", w.BOOL, w.LPVOID, w.INT)
        sid = w.LPVOID.from_buffer(owner)
        require(sid.value and not any(well_known(sid, kind) for kind in (22, 23, 24)))  # Service accounts
        level, length = ctypes.create_string_buffer(256), w.DWORD()
        require(info(token, 25, level, len(level), ctypes.byref(length)))  # TokenIntegrityLevel
        medium = w.LPVOID()
        convert = api(security, "ConvertStringSidToSidW", w.BOOL, w.LPCWSTR, ctypes.POINTER(w.LPVOID))
        free = api(kernel, "LocalFree", w.LPVOID, w.LPVOID)
        require(convert("S-1-16-8192", ctypes.byref(medium)))
        try:
            equal = api(security, "EqualSid", w.BOOL, w.LPVOID, w.LPVOID)
            label = w.LPVOID.from_buffer(level)
            require(label.value and equal(label, medium))
        finally:
            free(medium)
        return {"interactive": True, "session_nonzero": True, "elevated": False,
                "administrator_enabled": False, "integrity": "medium", "ui_access": False,
                "token_type": "uac_filtered" if elevation_type == 3 else "default"}
    finally:
        close(token)


def directory(path: Path, *, ntfs=False):
    """Check ancestors first. Reject mapped, redirected and cloud-only locations."""
    require(path.is_absolute() and re.fullmatch("[A-Za-z]:", path.drive) and ".." not in path.parts)
    kernel = ctypes.WinDLL("kernel32")
    require(api(kernel, "GetDriveTypeW", w.UINT, w.LPCWSTR)(path.anchor) == 3)
    if ntfs:
        volume = api(kernel, "GetVolumeInformationW", w.BOOL, w.LPCWSTR, w.LPWSTR, w.DWORD,
                     w.LPVOID, w.LPVOID, w.LPVOID, w.LPWSTR, w.DWORD)
        name = ctypes.create_unicode_buffer(64)
        require(volume(path.anchor, None, 0, None, None, None, name, len(name)))
        require(name.value.upper() == "NTFS")
    for item in (*reversed(path.parents), path):
        require(item == Path(item.anchor) or not os.path.isreserved(item.name))
        details = item.lstat()
        require(stat.S_ISDIR(details.st_mode) and not details.st_file_attributes & UNSAFE)
    require(path.resolve(strict=True) == path)
    return details


def read(path, limit=2 * 1024 * 1024):
    directory(path.parent)
    before = path.lstat()
    require(stat.S_ISREG(before.st_mode) and before.st_nlink == 1
            and not before.st_file_attributes & UNSAFE and 0 < before.st_size <= limit)
    with path.open("rb") as stream:
        require(os.path.samestat(before, os.fstat(stream.fileno())))
        data = stream.read(limit + 1)
    after = path.lstat()
    require(len(data) == before.st_size == after.st_size and os.path.samestat(before, after)
            and before.st_mtime_ns == after.st_mtime_ns)
    return data


def inputs(root):
    contents = {name: read(root / name) for name in SOURCES}
    hashes = {name: sha256(data.replace(b"\r\n", b"\n")).hexdigest() for name, data in contents.items()}
    manifest = "".join(f"{name} {hashes[name]}\n" for name in SOURCES)
    return contents, sha256(manifest.encode()).hexdigest()


def private_environment(scratch, git):
    system = ctypes.create_unicode_buffer(32768)
    kernel = ctypes.WinDLL("kernel32")
    windows = api(kernel, "GetWindowsDirectoryW", w.UINT, w.LPWSTR, w.UINT)
    require(0 < windows(system, len(system)) < len(system))
    home, temporary = scratch / "home", scratch / "temp"
    for path in (home, temporary, home / "local", home / "roaming", home / "config", scratch / "templates"):
        path.mkdir(mode=0o700)
    os.environ.clear()
    os.environ.update(
        SYSTEMROOT=system.value, WINDIR=system.value, PATH=str(git.parent), PATHEXT=".EXE",
        HOME=str(home), USERPROFILE=str(home), HOMEDRIVE=home.drive, HOMEPATH=str(home)[2:],
        APPDATA=str(home / "roaming"), LOCALAPPDATA=str(home / "local"),
        XDG_CONFIG_HOME=str(home / "config"), TEMP=str(temporary), TMP=str(temporary),
        TMPDIR=str(temporary), GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
        GIT_ATTR_NOSYSTEM="1", GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="",
        GIT_TERMINAL_PROMPT="0", GIT_TEMPLATE_DIR=str(scratch / "templates"),
        GIT_CEILING_DIRECTORIES=str(scratch), NoDefaultCurrentDirectoryInExePath="1",
    )
    tempfile.tempdir = str(temporary)
    require(Path.home() == home and Path(tempfile.gettempdir()) == temporary)
    require(Path(shutil.which("git") or "") == git and Path(shutil.which("git.exe") or "") == git)
    return temporary


class GitEvidence:
    """Pin bare git commands to the approved executable. Check real results without logging output."""
    def __init__(self, binary, temp):
        self.binary = binary
        self.temp = temp
        self.original = subprocess.run
        self.calls = Counter()
        self.modified = self.staged = False
        self.active = False
        self.project = None

    def run(self, args, **kw):
        require(self.active and type(args) is list and not kw.get("shell") and "executable" not in kw)
        require(args[0] == "git" or Path(args[0]) == self.binary)
        cwd = Path(kw["cwd"])
        require(cwd.is_relative_to(self.temp))
        directory(cwd)
        env = kw["env"]
        require(env.get("GIT_CONFIG_GLOBAL") == os.devnull and env.get("GIT_CONFIG_NOSYSTEM") == "1")
        if args[1] == "--no-pager":
            require(self.project and cwd.parent == self.project.parent / "private store"
                    and cwd.name.startswith("git-status-"))
            require(args[1:] == [
                "--no-pager", "--git-dir", str(cwd), "--work-tree", str(self.project),
                "-c", "core.fsmonitor=false", "-c", "core.hooksPath=" + os.devnull,
                "-c", "core.filemode=false", "status", "--porcelain=v1", "-z",
                "--untracked-files=normal", "--no-renames", "--ignore-submodules=all",
            ])
            repo = self.project / ".git"
            require(Path(env["GIT_INDEX_FILE"]) == repo / "index"
                    and Path(env["GIT_OBJECT_DIRECTORY"]) == repo / "objects")
            require(env.get("GIT_ALLOW_PROTOCOL") == "" and env.get("GIT_NO_LAZY_FETCH") == "1")
            operation = "status"
        else:
            operation = GIT_SETUP.get(tuple(args[1:]))
            require(operation and cwd.parent.parent == self.temp and cwd.name == "demo project")
            if operation == "init":
                require(self.project is None)
                self.project = cwd
            require(self.project == cwd)
        # The product deliberately omits profile paths from Git status. Supply
        # only synthetic profile defaults so Git cannot consult a real home.
        kw["env"] = {**os.environ, **env}
        result = self.original([str(self.binary), *args[1:]], executable=str(self.binary), **kw)
        require(result.returncode == 0)
        self.calls[operation] += 1
        if operation == "status":
            records = result.stdout.split(b"\0")
            self.modified |= b" M task.py" in records
            self.staged |= b"M  task.py" in records
        return result


class FixtureGuard:
    """Additional checks at Python boundaries. These do not sandbox native code."""
    def __init__(self, scratch, evidence):
        self.live = True
        self.scratch = scratch
        self.evidence = evidence
        self.library = [Path(entry) for entry in sys.path
                        if Path(entry).is_relative_to(Path(sys.base_prefix))]
        self.violations = 0

    def path(self, name, *, read_only=False):
        if isinstance(name, int) or name == os.devnull:
            return
        path = Path(os.path.abspath(os.fsdecode(name)))
        require(path.is_relative_to(self.scratch)
                or read_only and any(path.is_relative_to(p) for p in self.library))

    def __call__(self, event, args):
        if not self.live:
            return
        try:
            if event.startswith("socket.") or event in (
                "os.system", "os.startfile", "os.exec", "os.spawn", "os.symlink",
            ):
                raise Refused
            if event == "subprocess.Popen":
                require(self.evidence.active and args[0] == str(self.evidence.binary))
                self.path(args[2])
            elif event == "open":
                writable = args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND)
                self.path(args[0], read_only=not writable)
            elif event in ("os.listdir", "os.scandir"):
                self.path(args[0] or ".", read_only=True)
            elif event in ("os.rename", "os.link"):
                self.path(args[0])
                self.path(args[1])
            elif event in ("os.remove", "os.rmdir", "os.mkdir", "os.chdir", "os.chmod", "os.utime"):
                self.path(args[0])
        except Exception:
            self.violations += 1
            raise Refused from None


class Cases(unittest.TestResult):
    """Require exact in-order execution and positive success events. Never serialize traceback text."""
    def __init__(self, evidence):
        super().__init__()
        self.evidence = evidence
        self.rows = {}

    def startTest(self, test):
        require(self.testsRun < len(CASES) and test.id() == CASES[self.testsRun])
        super().startTest(test)
        self.evidence.active = test.id() == GIT_CASE
        self.rows[test.id()] = "INCOMPLETE"

    def stopTest(self, test):
        self.evidence.active = False
        super().stopTest(test)

    def addSuccess(self, test):
        require(self.rows[test.id()] == "INCOMPLETE")
        self.rows[test.id()] = "PASS"

    def failed(self, test, status):
        # A setup/import failure may identify a synthetic test by a path or exception.
        if test.id() not in self.rows:
            self.stop()
            return
        self.rows[test.id()] = status

    def addError(self, test, err):
        self.failed(test, "ERROR")

    def addFailure(self, test, err):
        self.failed(test, "FAIL")

    def addSkip(self, test, reason):
        self.failed(test, "SKIPPED")

    def addSubTest(self, test, subtest, err):
        if err:
            self.failed(test, "FAIL")


class Silent:
    """Keep accidental stdout and stderr out of JSON, without saving their contents."""
    def __init__(self):
        self.count = 0

    def write(self, text):
        self.count += len(text)
        return len(text)

    def flush(self):
        pass


def execute(scratch, source, git, report):
    temp = private_environment(scratch, git)
    evidence = GitEvidence(git, temp)
    guard = FixtureGuard(scratch, evidence)
    monitor = Silent()
    require(not any(key.split(".")[0] in ("blackbox", "tests") for key in sys.modules))
    sys.path.insert(0, str(source))
    sys.addaudithook(guard)
    subprocess.run = evidence.run
    try:
        report["stage"] = "load_fixtures"
        with redirect_stdout(monitor), redirect_stderr(monitor):
            portable = importlib.import_module("tests.test_portable")
            vault = importlib.import_module("tests.test_vault")
            loaded = {}
            for key, module in tuple(sys.modules.items()):
                if key.split(".")[0] in ("blackbox", "tests"):
                    path = Path(module.__file__).resolve(strict=True)
                    loaded[key] = path.relative_to(source).as_posix()
            require(set(loaded.values()) == set(SOURCES))
            storage_cases = {item.id() for cls in (portable.PortablePolicyTests, portable.PortableStorageTests)
                             for item in unittest.defaultTestLoader.loadTestsFromTestCase(cls)}
            require(storage_cases == set(CASES[:-1]))
            require(not getattr(vault.ProjectTest, "__unittest_skip__", False))
            suite = unittest.defaultTestLoader.loadTestsFromNames(CASES)
            require(suite.countTestCases() == len(CASES))
            report["checks"]["exact_modules_and_cases"] = True
            report["stage"] = "run_fixtures"
            result = Cases(evidence)
            suite.run(result)
        report["cases"] = result.rows
        report["tests_run"] = result.testsRun
        report["successful"] = list(result.rows.values()).count("PASS")
        report["git_calls"] = dict(evidence.calls)
        report["checks"].update(
            ordered_suite=tuple(result.rows) == CASES and result.testsRun == len(CASES),
            all_cases_passed=(report["successful"] == len(CASES) and not result.expectedFailures
                              and not result.unexpectedSuccesses and not result.shouldStop),
            git_commands=evidence.calls == EXPECTED_GIT,
            git_status_output=evidence.modified and evidence.staged,
            python_guard=not guard.violations,
            no_console_output=monitor.count == 0,
            no_fixture_residue=not any(temp.iterdir()),
        )
    finally:
        subprocess.run = evidence.original
        guard.live = False


class Arguments(argparse.ArgumentParser):
    def error(self, message):
        raise Refused


def exercise(report):
    report["stage"] = "isolation"
    require(os.name == "nt" and sys.version_info[:2] == (3, 13) and sys.implementation.name == "cpython")
    require(sys.flags.isolated and sys.flags.no_site and sys.flags.dont_write_bytecode)
    report["python"] = sys.version.split()[0]
    report["stage"] = "non_elevated_interactive_process"
    report["identity"] = check_process()
    report["checks"]["non_elevated"] = True
    report["stage"] = "arguments"
    parser = Arguments(allow_abbrev=False, add_help=False)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--git", type=Path, required=True)
    parser.add_argument("--source-sha256", required=True)
    args = parser.parse_args()
    work, git = args.work, args.git
    require(re.fullmatch("[0-9a-f]{64}", args.source_sha256))
    require(work.drive.lower() == "d:" and re.fullmatch(r"abx-ordinary-[A-Za-z0-9_-]{1,64}", work.name))
    require(not any(part.casefold() in FORBIDDEN for p in (work, git, ROOT) for part in p.parts))
    require(not work.is_relative_to(ROOT) and not work.is_relative_to(git.parent))
    report["stage"] = "fresh_local_ntfs_parent"
    directory(work.parent, ntfs=True)
    require(not os.path.lexists(work) and shutil.disk_usage(work.parent).free >= 1024**3)
    report["stage"] = "git_binary"
    require(git.name.casefold() == "git.exe" and git.is_absolute() and not git.is_relative_to(ROOT))
    report["git_exe_sha256"] = sha256(read(git, 32 * 1024 * 1024)).hexdigest()
    report["stage"] = "reviewed_source"
    report["runner_sha256"] = sha256(read(HERE)).hexdigest()
    contents, manifest = inputs(ROOT)
    report["source_sha256"] = manifest
    require(manifest == args.source_sha256)
    report["checks"]["source_digest_match"] = True
    report["stage"] = "fresh_work"
    work.mkdir(mode=0o700)
    identity = directory(work, ntfs=True)
    require(not any(work.iterdir()))
    os.chdir(work)
    tempfile.tempdir = str(work)
    try:
        with tempfile.TemporaryDirectory(prefix="fixture-", dir=work) as base:
            scratch = Path(base)
            source = scratch / "source"
            report["stage"] = "stage_sources"
            for name, data in contents.items():
                target = source / name
                target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                with target.open("xb") as stream:
                    stream.write(data)
            require(inputs(source) == (contents, manifest))
            report["checks"]["staged_source_exact"] = True
            os.chdir(scratch)
            try:
                execute(scratch, source, git, report)
                report["stage"] = "recheck"
                report["checks"]["fixture_sources_unchanged"] = inputs(source) == (contents, manifest)
            finally:
                os.chdir(work)
        report["checks"]["source_unchanged"] = inputs(ROOT) == (contents, manifest)
        report["checks"]["git_binary_unchanged"] = (
            sha256(read(git, 32 * 1024 * 1024)).hexdigest() == report["git_exe_sha256"])
        report["checks"]["runner_unchanged"] = sha256(read(HERE)).hexdigest() == report["runner_sha256"]
        report["checks"]["process_unchanged"] = check_process() == report["identity"]
        report["checks"]["workspace_cleaned"] = not any(work.iterdir())
        report["stage"] = "finished"
        report["passed"] = all(report["checks"].values())
        report["result"] = "PASS" if report["passed"] else "FAIL"
    except Refused:
        report["result"] = "REFUSED"
    except Exception:
        report["result"] = "INCOMPLETE"
    report["finished_utc"] = now()
    require(os.path.samestat(identity, directory(work, ntfs=True)))
    partial = work / "report.partial"
    with partial.open("x", encoding="ascii") as stream:
        json.dump(report, stream, ensure_ascii=True, indent=2, sort_keys=True)
        stream.flush()
        os.fsync(stream.fileno())
    partial.rename(work / "report.json")  # Windows rename refuses an existing destination.


def main():
    report = {"schema": "agent-blackbox.ordinary-user.v1", "started_utc": now(), "passed": False,
              "result": "INCOMPLETE", "planned": len(CASES), "checks": {},
              "scope": "Synthetic portable storage and local Git only. No UI, VM or network-isolation claim."}
    try:
        exercise(report)
    except Refused:
        report.update(passed=False, result="REFUSED")
    except (Exception, KeyboardInterrupt):
        report.update(passed=False, result="INCOMPLETE")
    print(json.dumps(report, ensure_ascii=True, sort_keys=True))
    return 0 if report["result"] == "PASS" and report["passed"] is True else 1


if __name__ == "__main__":
    raise SystemExit(main())
