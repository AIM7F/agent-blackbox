"""Single diagnostic in a fresh offline Session 0 guest after the install inventory.

This is separate evidence, never a replacement for the uninstrumented unit test.
Only fixed stage names and timer values travel over the PowerShell output pipe.
"""
from __future__ import annotations

from contextlib import contextmanager
import ctypes
from hashlib import file_digest, sha256
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import time
from zipfile import ZipFile


ROOT = Path(r"C:\BlackboxExercise")
INPUT = Path(r"C:\ABXInput")
OUTPUT = Path(r"C:\ABXResult")
TARGET = OUTPUT / "acl.json"
RUNTIME = ROOT / "Installed/resources/runtime/python.exe"
SHELL = Path(r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe")
DEADLINE = 12
MARKS = ("powershell_start", "identity", "root_acl", "child_acl", "file_acl")
CHECKS = ("guest_identity", "installed_payload", "offline_start", "attempt_created", "nested_created",
          "controller_identity", *MARKS, "powershell_exit", "within_12s", "duplicate_rejected",
          "cleanup", "offline_end")

OFFLINE = r"""
$ErrorActionPreference = 'Stop'
$vm = Get-CimInstance -ClassName Win32_ComputerSystem
if ($vm.Manufacturer -ne 'Microsoft Corporation' -or $vm.Model -ne 'Virtual Machine') {exit 41}
if (-not [System.Security.Principal.WindowsIdentity]::GetCurrent().IsSystem) {exit 42}
if (@(Get-NetAdapter -ErrorAction Stop | Where-Object { $_.Status -eq 'Up' }).Count -ne 0) {exit 43}
if (@(Get-NetRoute -ErrorAction Stop | Where-Object { $_.DestinationPrefix -in '::/0','0.0.0.0/0' }).Count -ne 0) {exit 44}
[Console]::Out.WriteLine('isolated')
exit 0
"""

# Same predicate, ordering, three paths and independent implementation as
# tests.test_scheduler.EvidenceTests.test_controller_sid_inherits_to_new_nested_files.
# Stopwatch timestamps are Windows QPC ticks, sampled before flushing each mark.
PROBE = r"""
$ErrorActionPreference = 'Stop'
[Console]::Out.WriteLine('powershell_start:' + [System.Diagnostics.Stopwatch]::GetTimestamp())
[Console]::Out.Flush()
$sid = [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value
if ($sid -ne $env:ABX_USER_SID) { throw 'Token mismatch' }
[Console]::Out.WriteLine('identity:' + [System.Diagnostics.Stopwatch]::GetTimestamp())
[Console]::Out.Flush()
$paths = $env:ABX_ATTEMPT, (Join-Path $env:ABX_ATTEMPT 'tests'), (Join-Path $env:ABX_ATTEMPT 'tests/test_example.py')
$labels = 'root_acl', 'child_acl', 'file_acl'
$i = 0
foreach ($item in $paths) {
    $entries = (Get-Acl -LiteralPath $item).GetAccessRules($true,$true,[System.Security.Principal.SecurityIdentifier])
    $own = @($entries | Where-Object {
        $_.IdentityReference.Value -eq $sid -and $_.AccessControlType -eq 'Allow' -and
        $_.FileSystemRights -eq 'FullControl'
    })
    if ($own.Count -lt 1) { throw 'Missing own access' }
    if ($item -eq $env:ABX_ATTEMPT) {
        if (-not ($own | Where-Object { -not $_.IsInherited -and [int]$_.InheritanceFlags -eq 3 })) {
            throw 'Missing inheritable access'
        }
    } elseif (-not ($own | Where-Object IsInherited)) {
        throw 'Descendant did not inherit controller access'
    }
    [Console]::Out.WriteLine($labels[$i] + ':' + [System.Diagnostics.Stopwatch]::GetTimestamp())
    [Console]::Out.Flush()
    $i++
}
exit 0
"""


def require(condition):
    if not condition:
        raise ValueError


def regular(path, limit):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and 0 < info.st_size <= limit
            and not info.st_file_attributes & (stat.FILE_ATTRIBUTE_REPARSE_POINT | stat.FILE_ATTRIBUTE_OFFLINE))


def local(path):
    for part in (*reversed(path.parents), path):
        info = part.lstat()
        require(stat.S_ISDIR(info.st_mode) and not info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)
    require(path.resolve(strict=True) == path)


def digest(path, limit=8 << 20):
    regular(path, limit)
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def read_json(path):
    def unique(items):
        data = dict(items)
        require(len(data) == len(items))
        return data

    regular(path, 65536)
    return json.loads(path.read_bytes().decode("utf-8-sig"), object_pairs_hook=unique)


def arguments():
    require(os.name == "nt" and sys.version_info[:3] == (3, 13, 15)
            and sys.flags.isolated and sys.flags.dont_write_bytecode
            and Path(__file__) == ROOT / "guest_acl.py" and os.environ.get("ABX_WSB_SESSION0") == "1")
    require(len(sys.argv) == 5 and sys.argv[1::2] == ["--runtime", "--report"]
            and Path(sys.argv[2]) == RUNTIME == Path(sys.executable) and Path(sys.argv[4]) == TARGET
            and OUTPUT.is_dir() and not os.path.lexists(TARGET))
    local(RUNTIME.parent)
    meta = read_json(INPUT / "build.json")
    helper = ROOT / "guest_offline.py"
    require(all(re.fullmatch("[a-f0-9]{64}", meta[k]) for k in
                ("guest_acl.py", "guest_offline.py", "binary", "runtime", "portable.zip")))
    require(digest(Path(__file__)) == meta["guest_acl.py"] and digest(helper) == meta["guest_offline.py"]
            and digest(RUNTIME) == meta["runtime"])
    nonce = os.environ.get("ABX_GUEST_NONCE", "")
    regular(INPUT / "nonce.txt", 32)
    spec = spec_from_file_location("_abx_guest_offline", helper)
    require(spec is not None and spec.loader is not None and not os.path.lexists(ROOT / "__pycache__"))
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    module.verify_session_zero(nonce)
    return meta, sha256(nonce.encode("ascii")).hexdigest()


def installed(meta, nonce_hash):
    payload = read_json(OUTPUT / "payload-installed.json")
    require(payload["schema"] == "agent-blackbox.guest-payload.v1" and payload["phase"] == "installed"
            and payload["result"] == "PASS" and payload["nonce_sha256"] == nonce_hash
            and payload["desktop_sha256"] == meta["binary"] and payload["portable_sha256"] == meta["portable.zip"]
            and payload["files"] == 151 and re.fullmatch("[0-9a-f]{64}", payload["tree_digest"]))
    # Bind the two files imported by this diagnostic to the same staged release.
    archive = ROOT / "portable.zip"
    require(digest(archive, 550 << 20) == meta["portable.zip"])
    folder = RUNTIME.parent / "blackbox"
    local(folder)
    with ZipFile(archive) as library:
        for name in ("__init__.py", "jobs_windows.py"):
            reference = library.getinfo("Agent Blackbox/App/resources/runtime/blackbox/" + name)
            require(0 < reference.file_size < 2 << 20)
            require(digest(folder / name) == sha256(library.read(reference)).hexdigest())
    return payload["tree_digest"]


def offline():
    result = subprocess.run([str(SHELL), "-NoProfile", "-NonInteractive", "-Command", OFFLINE],
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            timeout=30, creationflags=subprocess.CREATE_NO_WINDOW)
    require(result.returncode == 0 and result.stdout.strip() == b"isolated")


@contextmanager
def measure(report, stage):
    report["stage"] = stage
    start = time.perf_counter_ns()
    try:
        yield
        report["checks"][stage] = True
    finally:
        report["timings_ms"][stage] = round((time.perf_counter_ns() - start) / 1e6, 3)


def ticks(fn):
    value = ctypes.c_longlong()
    require(fn(ctypes.byref(value)) and value.value > 0)
    return value.value


def check_permissions(report, env, cwd):
    report["stage"] = "powershell_start"
    kernel = ctypes.WinDLL("kernel32.dll", winmode=0x800)
    rate = ticks(kernel.QueryPerformanceFrequency)
    counter = kernel.QueryPerformanceCounter
    start = ticks(counter)
    try:
        process = subprocess.run([str(SHELL), "-NoProfile", "-Command", PROBE], env=env, cwd=cwd,
                                 stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                 creationflags=subprocess.CREATE_NO_WINDOW, timeout=DEADLINE)
        output, exited = process.stdout, process.returncode == 0
    except subprocess.TimeoutExpired as exc:
        # On Windows subprocess.run collects the pipe from its own child after
        # a timeout. Never include any raw output or exception in the report.
        report["timed_out"] = True
        output, exited = exc.stdout or b"", False
    end = ticks(counter)
    times, checks = report["timings_ms"], report["checks"]
    times["powershell_total"] = round((end - start) * 1000 / rate, 3)
    checks["within_12s"] = not report["timed_out"] and 0 <= end - start <= DEADLINE * rate
    checks["powershell_exit"] = exited
    require(len(output) <= 1024)
    records, previous = output.splitlines(), start
    for index, name in enumerate(MARKS):
        report["stage"] = name
        if index >= len(records):
            break
        match = re.fullmatch(name.encode("ascii") + rb":([0-9]{1,20})", records[index])
        require(match is not None)
        observed = int(match[1])
        require(previous <= observed <= end)
        times[name] = round((observed - previous) * 1000 / rate, 3)
        checks[name] = True
        previous = observed
    else:
        report["stage"] = "powershell_exit"
    times["after_last_mark"] = round((end - previous) * 1000 / rate, 3)
    require(exited and len(records) == len(MARKS) and all(checks[name] for name in MARKS))


def exercise(report):
    report["stage"] = "attempt_created"
    from blackbox import jobs_windows
    require(Path(jobs_windows.__file__) == RUNTIME.parent / "blackbox/jobs_windows.py")
    scratch = tempfile.TemporaryDirectory(dir=ROOT, prefix="acl-")
    try:
        base = Path(scratch.name)
        folder = base / "work" / ("a" * 32) / "implementation-1"
        folder.parent.mkdir(parents=True)
        with measure(report, "attempt_created"):
            jobs_windows.create_attempt(folder)
        with measure(report, "nested_created"):
            nested = folder / "tests"
            nested.mkdir()
            (nested / "test_example.py").write_text("# fixture")
        home = base / "home"
        for name in ("Local", "Roaming"):
            (home / name).mkdir(mode=0o700, parents=True)
        env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "COMSPEC", "PATHEXT", "SYSTEMDRIVE")
               if k in os.environ}
        env.update(PATH=os.pathsep.join((str(SHELL.parent), str(SHELL.parents[2]))),
                   PSModulePath=str(SHELL.parent / "Modules"), HOME=str(home), USERPROFILE=str(home),
                   APPDATA=str(home / "Roaming"), LOCALAPPDATA=str(home / "Local"),
                   TEMP=str(base), TMP=str(base), TMPDIR=str(base), ABX_ATTEMPT=str(folder))
        with measure(report, "controller_identity"):
            env["ABX_USER_SID"] = jobs_windows.process_sid()
        check_permissions(report, env, base)
        with measure(report, "duplicate_rejected"):
            try:
                jobs_windows.create_attempt(folder)
            except FileExistsError:
                pass
            else:
                raise AssertionError
        report["stage"] = "within_12s"
        require(report["checks"]["within_12s"])
    finally:
        stage = report["stage"]
        with measure(report, "cleanup"):
            scratch.cleanup()
        report["stage"] = stage


def main():
    try:
        meta, nonce_hash = arguments()
    except Exception:
        return 2  # Never write a receipt for an untrusted destination or guest.
    report = dict(schema="agent-blackbox.guest-acl.v1", result="FAIL", stage="installed_payload",
                  nonce_sha256=nonce_hash, script_sha256=meta["guest_acl.py"], runtime_sha256=meta["runtime"],
                  desktop_sha256=meta["binary"], tree_digest=None, deadline_ms=DEADLINE * 1000,
                  timed_out=False, timings_ms={}, checks=dict.fromkeys(CHECKS))
    checks = report["checks"]
    checks["guest_identity"] = True
    try:
        with measure(report, "installed_payload"):
            report["tree_digest"] = installed(meta, nonce_hash)
        with measure(report, "offline_start"):
            offline()
        try:
            exercise(report)
        finally:
            stage = report["stage"]
            with measure(report, "offline_end"):
                offline()
            report["stage"] = stage
        require(all(value is True for value in checks.values()))
        report.update(stage="complete", result="PASS")
    except Exception as exc:
        report["error"] = ("timeout" if report["timed_out"] or isinstance(exc, subprocess.TimeoutExpired)
                           else "check_failed")
        checks[report["stage"]] = False
    try:
        with TARGET.open("x", encoding="ascii") as output:
            json.dump(report, output, separators=(",", ":"))
    except OSError:
        return 3
    return 0 if report["result"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
