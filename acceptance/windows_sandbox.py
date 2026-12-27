"""Run the current Windows build in a fresh, network-disabled Windows Sandbox.

An opt-in local check for the Windows Sandbox CLI. This script has no code path
for installing the product, changing network settings or stopping other guests
on the host. The disposable guest receives build files and test code only.
"""
from __future__ import annotations

import argparse
from contextlib import ExitStack, contextmanager
from datetime import datetime, timezone
from hashlib import file_digest, sha256
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import time
import uuid
import xml.etree.ElementTree as ET

HERE = Path(__file__).resolve().parent
RELEASE = HERE.parent / "release"
WSB = Path(os.getenv("LOCALAPPDATA", "")) / "Microsoft/WindowsApps/wsb.exe"
STAGES = frozenset(("preflight", "integrity", "install", "offline-service", "unit-suite", "seed-history",
                    "queue", "acl",
                    "installed-ui", "uninstall", "reinstall", "reopen-history", "portable-extract",
                    "portable-ui", "application-restart", "finished"))
CORE_CHECKS = frozenset(("fresh_fixture", "empty_library", "fresh_library_launch_policy", "protect_and_capture",
                         "bad_edit_preview", "selective_restore", "pre_restore_backup", "local_handoff_import",
                         "automatic_capture", "interrupt_owned_service", "restart_and_recover",
                         "watcher_resumed", "clean_reopen", "sqlite_integrity_and_sentinel"))


class SandboxFailure(RuntimeError):
    """Only controller-owned labels belong in the host report."""


class CommandExit(SandboxFailure):
    def __init__(self, code):
        self.returncode = code
        super().__init__("cli_nonzero")


def cli_status(code=None, *, error=None):
    """Classify the host CLI, never infer a guest exit code from its console output."""
    if isinstance(error, (CommandExit, subprocess.CalledProcessError)):
        code = error.returncode
    elif error is not None:
        for cls, label in ((subprocess.TimeoutExpired, "timeout"), (PermissionError, "permission_denied"),
                           (FileNotFoundError, "not_found"), (OSError, "os_error"),
                           (RuntimeError, "runtime_error")):
            if isinstance(error, cls):
                return {"status": label}
        return {"status": "unexpected_error"}
    if code is None:
        return {"status": "running"}
    if type(code) is not int or not -(2**31) <= code < 2**32:
        return {"status": "unknown_exit"}
    return {"status": "nonzero" if code else "zero", "exit_code": code}


def digest(file: Path):
    if file.is_symlink() or not file.is_file() or file.stat().st_nlink != 1:
        raise ValueError("Expected one local regular file")
    with file.open("rb") as source:
        return file_digest(source, "sha256").hexdigest()


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def command(*args: str, timeout=80):
    done = subprocess.run([str(WSB), *args, "--raw"], capture_output=True, stdin=subprocess.DEVNULL,
                          timeout=timeout, creationflags=subprocess.CREATE_NO_WINDOW, shell=False)
    if done.returncode:
        raise CommandExit(done.returncode)
    return (done.stdout + done.stderr).decode("utf-8-sig", errors="replace").strip()


def is_running(guest_id):
    listing = json.loads(command("list", timeout=15))
    entries = listing.get("WindowsSandboxEnvironments") if isinstance(listing, dict) else None
    if not isinstance(entries, list):
        raise SandboxFailure("unrecognized_guest_inventory")
    identifiers = set()
    for entry in entries:
        key = entry.get("Id") if isinstance(entry, dict) else None
        if (not isinstance(key, str)
                or not re.fullmatch(r"[a-fA-F0-9]{8}-(?:[a-fA-F0-9]{4}-){3}[a-fA-F0-9]{12}", key)
                or key.lower() in identifiers):
            raise SandboxFailure("unrecognized_guest_identifier")
        identifiers.add(key.lower())
    return guest_id.lower() in identifiers


def configuration(incoming, outgoing, nonce, memory=2304):
    config = ET.Element("Configuration")
    for key in ("Networking", "AudioInput", "VideoInput", "ClipboardRedirection", "PrinterRedirection", "VGpu"):
        ET.SubElement(config, key).text = "Disable"
    ET.SubElement(config, "MemoryInMB").text = str(memory)
    shares = ET.SubElement(config, "MappedFolders")
    for folder, name, readonly in ((incoming, "ABXInput", "true"), (outgoing, "ABXResult", "false")):
        share = ET.SubElement(shares, "MappedFolder")
        ET.SubElement(share, "HostFolder").text = str(folder)
        ET.SubElement(share, "SandboxFolder").text = "C:\\" + name
        ET.SubElement(share, "ReadOnly").text = readonly
    cmd = (r"powershell.exe -NoLogo -NoProfile -NonInteractive -WindowStyle Hidden "
           r"-ExecutionPolicy RemoteSigned -File C:\ABXInput\guest.ps1 -Nonce " + nonce)
    ET.SubElement(ET.SubElement(config, "LogonCommand"), "Command").text = cmd
    return ET.tostring(config, encoding="unicode")


def read_receipt(file: Path, nonce):
    def unique(items):
        row = dict(items)
        if len(row) != len(items):
            raise ValueError
        return row

    try:
        if file.is_symlink() or not file.is_file() or file.stat().st_nlink != 1:
            return None
        with file.open("rb") as stream:
            raw = stream.read(65537)
        if len(raw) > 65536:
            return None
        obj = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique)
    except (OSError, UnicodeError, ValueError, RecursionError):
        return None
    if not isinstance(obj, dict) or obj.get("nonce_sha256") != sha256(nonce.encode()).hexdigest():
        return None
    return obj


def unit_helper():
    """Load only the adjacent helper even under python -I. Never add a directory to sys.path."""
    path = HERE / "guest_tests.py"
    if path.is_symlink() or not path.is_file() or path.resolve(strict=True) != path or path.stat().st_nlink != 1:
        raise SandboxFailure("invalid_unit_helper")
    spec = importlib.util.spec_from_file_location("_blackbox_guest_tests", path)
    if spec is None or spec.loader is None:
        raise SandboxFailure("missing_unit_helper")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


DRILLS = ("queue", "acl")
SYSTEM_RESERVE = 4 * 1024**3
INPUT_RESERVE = 64 * 1024**2
PACKAGES = ("setup.exe", "portable.zip")
RETAINED = "Storage warning: package cleanup not confirmed. Preserve this run for local review."


def _packages():
    version = json.loads((HERE.parent / "package.json").read_text(encoding="utf-8"))["version"]
    if not re.fullmatch(r"\d+\.\d+\.\d+(?:-[\w.-]+)?", version):
        raise SandboxFailure("invalid_package_version")
    prefix = f"Agent-Blackbox-{version}-x64-"
    return {"setup.exe": RELEASE / (prefix + "Setup.exe"), "portable.zip": RELEASE / (prefix + "Portable.zip")}


def _identity(info, *, folder=False):
    # Reject reparse points, offline/recall-on-access files and aliases.
    if (not info.st_ino or getattr(info, "st_file_attributes", 0) & (0x400 | 0x1000 | 0x40000 | 0x400000)
            or not (stat.S_ISDIR(info.st_mode) if folder else stat.S_ISREG(info.st_mode) and info.st_nlink == 1)):
        raise SandboxFailure("unsafe_staging_entry")
    return info.st_dev, info.st_ino, getattr(info, "st_birthtime_ns", None)


def _chain(folder, *, allow_missing=False):
    if not folder.is_absolute() or folder.drive.startswith("\\") or ".." in folder.parts:
        raise SandboxFailure("local_storage_required")
    if os.name == "nt":
        import ctypes
        kind = ctypes.WinDLL("kernel32.dll", winmode=0x800).GetDriveTypeW
        kind.argtypes, kind.restype = [ctypes.c_wchar_p], ctypes.c_uint
        if kind(folder.anchor) not in (2, 3, 6) or os.path.isreserved(folder):
            raise SandboxFailure("local_storage_required")
    chain = {}
    for part in (*reversed(folder.parents), folder):
        try:
            chain[part] = _identity(part.lstat(), folder=True)
        except FileNotFoundError:
            if allow_missing and chain:
                break
            raise
    return chain


def _stamp(info):
    return _identity(info), info.st_size, info.st_mtime_ns


def _reserve(work_free, system_free, package_bytes, same_volume):
    budget = INPUT_RESERVE + package_bytes
    if (type(work_free) is not int or type(system_free) is not int or system_free < SYSTEM_RESERVE
            or work_free < budget or (same_volume and min(work_free, system_free) < SYSTEM_RESERVE + budget)):
        raise SandboxFailure("insufficient_staging_space")


def _space_check(work, sources):
    """Do not create the work directory until both volumes have sufficient free bytes."""
    if not work.name or work.name == ".." or (os.name == "nt" and os.path.isreserved(work)):
        raise SandboxFailure("local_storage_required")
    ancestors = _chain(work.parent, allow_missing=True)
    parent = next(reversed(ancestors))
    system = Path(os.environ["SystemRoot"]) if os.name == "nt" else Path(work.anchor)
    system_id = _chain(system)[system][0]
    _chain(RELEASE)
    stamps = {name: _stamp(sources[name].lstat()) for name in PACKAGES}
    if any(size <= 0 for _, size, _ in stamps.values()):
        raise SandboxFailure("empty_package")
    _reserve(shutil.disk_usage(parent).free, shutil.disk_usage(system).free,
             sum(size for _, size, _ in stamps.values()), ancestors[parent][0] == system_id)
    return stamps


@contextmanager
def _locked(path, *, folder=False, removable=False):
    """Hold the Windows object through validation. Never remove an object by a later path lookup."""
    if os.name != "nt":
        raise SandboxFailure("unsupported_cleanup")
    import ctypes
    from ctypes import wintypes
    import msvcrt

    kernel = ctypes.WinDLL("kernel32.dll", use_last_error=True, winmode=0x800)
    create = kernel.CreateFileW
    create.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                       wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    create.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    # OPEN_EXISTING, OPEN_REPARSE_POINT. No share-delete. Files deny writers as well.
    access = 0x80 if folder else 0x80000000 | (0x10000 if removable else 0)
    handle = create(str(path), access, 3 if folder else 1, None, 3, 0x02200000 if folder else 0x00200000, None)
    if handle == wintypes.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if folder:
            yield None
            return
        fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
        handle = None  # The file descriptor now owns it.
        with os.fdopen(fd, "rb") as stream:
            yield stream
    finally:
        if handle is not None:
            kernel.CloseHandle(handle)


def _disposition(stream, remove):
    import ctypes
    from ctypes import wintypes
    import msvcrt

    flag = wintypes.BOOL(remove)
    set_info = ctypes.WinDLL("kernel32.dll", use_last_error=True, winmode=0x800).SetFileInformationByHandle
    set_info.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
    set_info.restype = wintypes.BOOL
    if not set_info(msvcrt.get_osfhandle(stream.fileno()), 4, ctypes.byref(flag), ctypes.sizeof(flag)):
        raise ctypes.WinError(ctypes.get_last_error())


class _Copies:
    """Deletion authority lives in memory for one staging call only, never in a guest receipt."""
    def __init__(self, work):
        self.work = work
        self.incoming = work / "input"
        self.files = {}

    def prepare(self):
        if self.files or hasattr(self, "input_dirs"):
            raise SandboxFailure("staging_already_started")
        sources = _packages()
        stamps = _space_check(self.work, sources)
        self.original_dirs = _chain(RELEASE)
        self.work.mkdir(parents=True, exist_ok=False, mode=0o700)
        self.parents = _chain(self.work)
        self.incoming.mkdir(mode=0o700)
        self.input_dirs = _chain(self.incoming)
        (self.work / "output").mkdir(mode=0o700)
        for name in PACKAGES:
            original, target = sources[name], self.incoming / name
            with original.open("rb") as src, target.open("xb") as dst:
                if _stamp(os.fstat(src.fileno())) != stamps[name]:
                    raise SandboxFailure("changed_package")
                remaining = stamps[name][1]
                hasher = sha256()
                while remaining:
                    block = src.read(min(remaining, 1024**2))
                    if not block:
                        raise SandboxFailure("truncated_package")
                    hasher.update(block)
                    dst.write(block)
                    remaining -= len(block)
                created = _identity(os.fstat(dst.fileno()))
            staged = _stamp(target.lstat())
            if (staged[0] != created or staged[1] != stamps[name][1] or _stamp(original.lstat()) != stamps[name]
                    or digest(target) != hasher.hexdigest() or digest(original) != hasher.hexdigest()):
                raise SandboxFailure("changed_staged_package")
            self.files[name] = (original, stamps[name], staged, hasher.hexdigest())
        return {name: self.files[name][3] for name in PACKAGES}

    def _release(self, receipt, receipt_stamp, payload):
        with ExitStack() as stack:
            for folder, expected in ((self.work, self.parents), (self.incoming, self.input_dirs),
                                     (RELEASE, self.original_dirs)):
                if _chain(folder) != expected:
                    raise SandboxFailure("changed_staging_directory")
                stack.enter_context(_locked(folder, folder=True))

            held = []

            def checked(path, stamp, expected, removable=False):
                if _stamp(path.lstat()) != stamp:
                    raise SandboxFailure("changed_staging_file")
                stream = stack.enter_context(_locked(path, removable=removable))
                if (_stamp(os.fstat(stream.fileno())) != stamp or file_digest(stream, "sha256").hexdigest() != expected
                        or _stamp(os.fstat(stream.fileno())) != stamp or _stamp(path.lstat()) != stamp):
                    raise SandboxFailure("changed_staging_file")
                held.append((path, stream, stamp))
                return stream

            checked(receipt, receipt_stamp, sha256(payload).hexdigest())
            targets = []
            for name in PACKAGES:
                original, before, staged, expected = self.files[name]
                checked(original, before, expected)
                targets.append(checked(self.incoming / name, staged, expected, removable=True))
            if _chain(self.incoming) != self.input_dirs or _chain(RELEASE) != self.original_dirs:
                raise SandboxFailure("changed_staging_directory")
            if any(_stamp(os.fstat(stream.fileno())) != stamp or _stamp(path.lstat()) != stamp
                   for path, stream, stamp in held):
                raise SandboxFailure("changed_staging_file")
            # Mark only the two pinned copies. If marking the second fails,
            # cancel the first request while both handles are still open.
            _disposition(targets[0], True)
            try:
                _disposition(targets[1], True)
            except BaseException:
                _disposition(targets[0], False)
                raise

    def finish(self, proof, *, keep, complete):
        receipt = self.work / "report.json"
        text = json.dumps(proof, indent=2)
        if not self.files:
            # A custom in-memory receipt sink does not imply authority over any actual directory.
            if isinstance(receipt, Path):
                raise SandboxFailure("unowned_staging_directory")
            receipt.write_text(text, encoding="utf-8")
            return True
        try:
            if _chain(self.work) != self.parents:
                raise SandboxFailure("changed_receipt_directory")
            payload = text.replace("\n", os.linesep).encode("utf-8")
            with ExitStack() as stack:
                if os.name == "nt":
                    stack.enter_context(_locked(self.work, folder=True))
                if _chain(self.work) != self.parents:
                    raise SandboxFailure("changed_receipt_directory")
                with receipt.open("xb") as stream:
                    stream.write(payload)
                    stream.flush()
                    os.fsync(stream.fileno())
                    created = _identity(os.fstat(stream.fileno()))
            stamp = _stamp(receipt.lstat())
            if stamp[0] != created or stamp[1] != len(payload):
                raise SandboxFailure("changed_receipt_file")
        except Exception:
            print(RETAINED, flush=True)
            raise
        if keep:
            print("Package copies retained by request.", flush=True)
            return True
        try:
            if (complete is not True or proof.get("stopped") is not True or proof.get("result") != "PASS"
                    or "error" in proof or "cli_failure" in proof
                    or any(proof["artifacts"][n] != self.files[n][3] for n in PACKAGES)):
                raise SandboxFailure("unconfirmed_run")
            self._release(receipt, stamp, payload)
            # A close may leave deletion pending. Never retry by name. An unknown
            # outcome must stop a batch even if the guest evidence itself passed.
            if _chain(self.incoming) != self.input_dirs:
                raise SandboxFailure("changed_staging_directory")
            for name in PACKAGES:
                try:
                    (self.incoming / name).lstat()
                except FileNotFoundError:
                    continue
                raise SandboxFailure("staging_copy_present")
            return True
        except Exception:
            # Storage diagnostics must never alter the original acceptance verdict.
            print(RETAINED, flush=True)
            return False


def _run_exit(result, storage_ok):
    """Keep failed trials distinct from successful trials with unconfirmed cleanup."""
    if result != "PASS":
        return 1
    return 0 if storage_ok is True else 3


def stage(work, nonce, include_units=False, include_git=False, restart=False, drill=None, *, copies=None):
    copies = copies if copies is not None else _Copies(work)
    evidence = copies.prepare()
    incoming, outgoing = work / "input", work / "output"
    names = {name: HERE / name for name in ("guest.ps1", "guest_ui.ps1", "guest_offline.py", "guest_records.py",
                                           "guest_payload.py")}
    if restart:
        names["guest_relaunch.py"] = HERE / "guest_relaunch.py"
    if drill is not None:
        if drill not in DRILLS:
            raise ValueError("Unknown guest exercise.")
        helper = f"guest_{drill}.py"
        names[helper] = HERE / helper
    for name, source in names.items():
        expected = digest(source)
        path = incoming / name
        with source.open("rb") as src, path.open("xb") as dst:
            shutil.copyfileobj(src, dst)
        if digest(path) != expected:
            raise ValueError("Staged input mismatch")
        evidence[name] = expected
    evidence["binary"] = digest(RELEASE / "win-unpacked" / "Agent Blackbox.exe")
    evidence["runtime"] = digest(RELEASE / "win-unpacked/resources/runtime/python.exe")
    if include_units:
        evidence.update(unit_helper().stage_inputs(incoming, include_git=include_git))
    with (incoming / "build.json").open("x", encoding="ascii") as out:
        out.write(json.dumps(evidence))
    with (incoming / "nonce.txt").open("x", encoding="ascii") as out:
        out.write(nonce)
    return incoming, outgoing, evidence


def existing_login(guest_id, nonce, outgoing, startup, proof):
    """Probe only the WDAG desktop we just connected. Dispatch setup at most once."""
    base = ["exec", "--id", guest_id, "--run-as", "ExistingLogin", "--command"]
    line = (r"powershell.exe -NoLogo -NoProfile -NonInteractive -WindowStyle Hidden "
            r"-ExecutionPolicy RemoteSigned -File C:\ABXInput\guest.ps1 -Nonce " + nonce)
    probes = proof["login_probes"] = []

    def ready():
        receipt = read_receipt(outgoing / "ready.json", nonce)
        if (receipt and receipt.get("stage") == "desktop-ready" and receipt.get("result") == "READY"
                and receipt.get("nonce_sha256") == sha256(nonce.encode()).hexdigest()):
            # Keep the first valid observation even if dispatch fails or a late probe rewrites the file.
            proof["ready"] = {key: receipt[key] for key in ("stage", "result", "nonce_sha256")}
            return True
        return False

    for attempt in range(12):
        if not is_running(guest_id):
            raise SandboxFailure("guest_ended_before_login")
        if attempt and ready():  # A previous probe may finish after the CLI times out.
            break
        try:
            command(*base, line + " -ProbeDesktop", timeout=22)
            probes.append(cli_status(0))
        except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
            probes.append(cli_status(error=exc))
        if ready():
            break
        if attempt != 11:
            time.sleep(4)
    else:
        raise SandboxFailure("no_verified_desktop")
    try:
        return subprocess.Popen([str(WSB), *base, line, "--raw"], stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                startupinfo=startup, shell=False)
    except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
        proof["worker_status"] = cli_status(error=exc)
        raise SandboxFailure("dispatch_failed") from None


def unit_summary(units, expected):
    """Count successful test cases, never infer passes from tests_run or the process exit code."""
    fields = {"planned": "planned", "tests_run": "tests_run", "passed": "successful", "errors": "error_count",
              "failures": "failure_count", "skips": "skip_count"}
    summary = dict.fromkeys(fields)
    summary["result"] = "INCOMPLETE" if expected else "NOT_REQUESTED"
    if not expected or not units or units.get("unit_sha256") != expected:
        return summary
    for key, field in fields.items():
        count = units.get(field)
        if type(count) is int and 0 <= count < 2**31:
            summary[key] = count
    if units.get("result") == "FAIL" or summary["errors"] or summary["failures"]:
        summary["result"] = "FAIL"
        return summary
    checks = units.get("checks")
    skipped = units.get("skipped")
    if (None in summary.values() or not summary["passed"] or summary["tests_run"] != summary["planned"]
            or summary["passed"] + summary["skips"] != summary["tests_run"]
            or units.get("errors") != [] or units.get("failures") != [] or not isinstance(skipped, list)
            or summary["skips"] != len(skipped) or units.get("passed") is not True
            or units.get("full_pass") is not (not skipped) or units.get("stage") != "finished"
            or type(units.get("worker_exit")) is not int or units["worker_exit"] != 0
            or not isinstance(checks, dict) or not all(v is True for v in checks.values())
            or not all(checks.get(key) is True for key in (
                "offline_at_start", "offline_at_end", "runtime_and_source", "suite_complete"))):
        return summary
    if skipped:
        if skipped == [unit_helper().GIT_TEST] and units.get("result") == "PASS_WITH_SKIPS":
            summary["result"] = "PASS_WITH_SKIPS"
    elif units.get("result") == "PASS":
        summary["result"] = "PASS"
    return summary


def collect_subreports(proof, outgoing, nonce):
    """Keep the offline service and unit evidence even if a later UI phase times out."""
    if "guest_relaunch.py" in proof.get("artifacts", {}):
        proof["relaunch"] = read_receipt(outgoing / "relaunch.json", nonce)
    for drill in DRILLS:
        if f"guest_{drill}.py" in proof.get("artifacts", {}):
            proof[drill] = read_receipt(outgoing / f"{drill}.json", nonce)
    core = read_receipt(outgoing / "offline.json", nonce)
    proof["offline_service"] = core
    proof["core_result"] = "INCOMPLETE"
    if core:
        checks = core.get("checks")
        if (core.get("schema") == "agent-blackbox.guest.v1" and core.get("result") == "PASS"
                and core.get("passed") is True and isinstance(checks, dict) and CORE_CHECKS <= checks.keys()
                and all(v is True for v in checks.values())):
            proof["core_result"] = "PASS"
        elif core.get("result") == "FAIL" or core.get("passed") is False:
            proof["core_result"] = "FAIL"
    if proof["units_requested"]:
        units = read_receipt(outgoing / "unit.json", nonce)
        proof["unit_suite"] = units
        proof["unit_summary"] = unit_summary(units, proof["artifacts"]["unit.zip"])
    else:
        proof["unit_summary"] = unit_summary(None, None)


def overall_result(proof, lifecycle_ok):
    if not lifecycle_ok or proof["core_result"] != "PASS":
        return "FAIL"
    status = proof["unit_summary"]["result"]
    if not proof["units_requested"]:
        return "PASS" if status == "NOT_REQUESTED" else "FAIL"
    return status if status in ("PASS", "PASS_WITH_SKIPS") else "FAIL"


def drill_complete(proof, name):
    """The additional exercise must belong to this specific installed copy."""
    item = proof.get(name)
    if name not in DRILLS or not isinstance(item, dict):
        return False
    hashes = proof["artifacts"]
    installed = proof["payload"]["installed"] or {}
    checks = item.get("checks")
    required = {"offline_start", "offline_end", "guest_identity", "installed_payload"}
    if name == "queue":
        required.update(("parallel_workers", "peer_continued", "review_bound", "retained_draft",
                         "ready_persisted", "preview_bound", "merged_suite", "isolated_workspaces"))
    else:
        required.update(("attempt_created", "nested_created", "controller_identity", "powershell_start",
                         "identity", "root_acl", "child_acl", "file_acl", "powershell_exit",
                         "within_12s", "duplicate_rejected", "cleanup"))
        if item.get("deadline_ms") != 12000 or item.get("timed_out") is not False:
            return False
    return (item.get("schema") == f"agent-blackbox.guest-{name}.v1"
            and item.get("result") == "PASS" and item.get("stage") == "complete"
            and (name != "queue" or item.get("synthetic_only") is True)
            and item.get("script_sha256") == hashes.get(f"guest_{name}.py")
            and item.get("desktop_sha256") == hashes["binary"]
            and item.get("runtime_sha256") == hashes["runtime"]
            and bool(item.get("tree_digest")) and item["tree_digest"] == installed.get("tree_digest")
            and bool(item.get("nonce_sha256")) and item["nonce_sha256"] == installed.get("nonce_sha256")
            and isinstance(checks, dict) and required <= checks.keys()
            and all(v is True for v in checks.values()))


def exercise(work, seconds, session_zero=False, include_units=False, active_desktop=False,
             include_git=False, restart=False, memory_mb=2304, drill=None, keep_packages=False):
    if type(memory_mb) is not int or memory_mb not in (2304, 4096):
        raise ValueError("Select a supported memory size for this disposable guest.")
    if restart and (not session_zero or include_units):
        raise ValueError("Application restart is a separate, Session 0 only trial.")
    if include_git and not (session_zero and include_units):
        raise ValueError("The optional Git fixture requires --unit and --session-zero.")
    if session_zero and active_desktop:
        raise ValueError("Choose a single guest identity.")
    if drill is not None and (drill not in DRILLS or not session_zero or include_units or restart):
        raise ValueError("Run one supplemental drill in a fresh Session 0 guest.")
    nonce = uuid.uuid4().hex
    guest_id = str(uuid.uuid4())
    copies = _Copies(work)
    try:
        incoming, outgoing, hashes = stage(work, nonce, include_units, include_git, restart, drill, copies=copies)
    except Exception:
        if hasattr(copies, "input_dirs"):
            print(RETAINED, flush=True)
        raise
    config = configuration(incoming, outgoing, nonce, memory=memory_mb)
    if session_zero or active_desktop:
        xml = ET.fromstring(config)
        xml.remove(xml.find("LogonCommand"))
        config = ET.tostring(xml, encoding="unicode")
    proof = {"started": now(), "artifacts": hashes, "result": "INCOMPLETE", "network": "Disable",
             "input_read_only": True, "output": "separate new directory", "stopped": False, "stages": []}
    proof["requested_memory_mb"] = memory_mb
    proof["session"] = "guest-local-system" if session_zero else "guest-desktop"
    proof["entry"] = "existing-login" if active_desktop else ("session-zero" if session_zero else "logon")
    proof["units_requested"] = include_units
    proof["core_result"] = "INCOMPLETE"
    proof["unit_summary"] = unit_summary(None, hashes.get("unit.zip"))
    created = False
    observed = False
    complete = False
    desktop = worker = None
    try:
        if is_running(guest_id):
            raise SandboxFailure("unexpected_existing_guest")
        print(now(), "Starting a new offline Windows Sandbox", flush=True)
        created = True
        raw = command("start", "--id", guest_id, "--config", config, timeout=150)
        if json.loads(raw).get("Id", "").lower() != guest_id or not is_running(guest_id):
            raise SandboxFailure("new_guest_not_identified")
        observed = True
        # A desktop connection is required by the Sandbox CLI for the guest's
        # WDAGUtilityAccount session. Connect only to the nonce-bound new guest.
        start = subprocess.STARTUPINFO()
        start.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        start.wShowWindow = subprocess.SW_HIDE
        action = ["connect", "--id", guest_id]
        if session_zero:
            # Guest LocalSystem is an alternate test environment for headless
            # CI. Never launch the command directly or request host privilege.
            action = ["exec", "--id", guest_id, "--run-as", "System", "--command",
                      r"powershell.exe -NoLogo -NoProfile -NonInteractive "
                      r"-ExecutionPolicy RemoteSigned -File C:\ABXInput\guest.ps1 -SessionZero -Nonce " + nonce]
        desktop = subprocess.Popen([str(WSB), *action, "--raw"],
                                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, startupinfo=start, shell=False)
        if active_desktop:
            # LogonCommand was removed. The readiness probe never invokes the installer.
            worker = existing_login(guest_id, nonce, outgoing, start, proof)
        else:
            worker = desktop
        end = time.monotonic() + seconds
        login = time.monotonic() + 100
        while time.monotonic() < end:
            state = read_receipt(outgoing / "state.json", nonce)
            if (state and isinstance(state.get("stage"), str) and state["stage"] in STAGES
                    and (not proof["stages"] or state["stage"] != proof["stages"][-1])):
                proof["stages"].append(state["stage"])
                print(now(), "Guest phase:", state["stage"], flush=True)
            result = read_receipt(outgoing / "result.json", nonce)
            if result:
                collect_subreports(proof, outgoing, nonce)
                proof["guest"] = result
                phases = ("installed", "reinstalled" if session_zero else "portable")
                proof["payload"] = {p: read_receipt(outgoing / f"payload-{p}.json", nonce) for p in phases}
                payload_ok = all(item and item.get("phase") == phase and item.get("result") == "PASS"
                                 and item.get("portable_sha256") == hashes["portable.zip"]
                                 and item.get("desktop_sha256") == hashes["binary"]
                                 for phase, item in proof["payload"].items())
                history_ok = not session_zero
                if session_zero:
                    first = read_receipt(outgoing / "seed.json", nonce)
                    last = read_receipt(outgoing / "reopen.json", nonce)
                    proof["history"] = {"seed": first, "reopen": last}
                    history_ok = (first and last and first.get("verified") is True and last.get("verified") is True
                                  and first.get("binding") == last.get("binding") and first.get("versions", 0) >= 2
                                  and last.get("versions", 0) >= 2)
                checks = result.get("checks")
                proof["result"] = overall_result(proof, (
                    result.get("result") == "PASS" and result.get("stage") == "finished"
                    and isinstance(checks, dict) and checks.get("offline_at_start") is True
                    and checks.get("offline_at_end") is True and checks.get("offline_core") is True
                    and (not include_units or checks.get("unit_suite") is True)
                    and (drill is None or (checks.get(drill) is True and drill_complete(proof, drill)))
                    and (not restart or (checks.get("application_restart") is True
                                         and (proof.get("relaunch") or {}).get("result") == "PASS"))
                    and all(v is True for v in checks.values()) and history_ok and payload_ok
                ))
                break
            # Host wsb exec may exit before the guest writes its first receipt.
            if not proof["stages"] and time.monotonic() >= login:
                raise SandboxFailure("no_guest_report")
            time.sleep(1)
        if proof["result"] == "INCOMPLETE":
            raise SandboxFailure("guest_timeout")
        complete = proof["result"] == "PASS"
    except Exception as exc:
        proof["error"] = str(exc) if isinstance(exc, SandboxFailure) else cli_status(error=exc)["status"]
        if isinstance(exc, CommandExit):
            proof["cli_failure"] = cli_status(error=exc)
        print("Incomplete:", proof["error"], flush=True)
    finally:
        for label, process in (("connect_status", None if session_zero else desktop),
                               ("worker_status", worker if active_desktop or session_zero else None)):
            if process is not None:
                try:
                    proof[label] = cli_status(process.poll())
                except Exception as exc:
                    proof[label] = cli_status(error=exc)
                if proof[label]["status"] not in ("zero", "running"):
                    complete = False
        if proof["result"] == "INCOMPLETE":
            try:
                collect_subreports(proof, outgoing, nonce)
            except Exception:
                # Receipt trouble must never prevent disposal of this new guest.
                proof["subreports_unavailable"] = True
        if created:
            for attempt in range(2):
                try:
                    if is_running(guest_id):
                        observed = True
                        command("stop", "--id", guest_id, timeout=120)
                    # A timed-out start may create a guest later. An empty list
                    # cannot prove disposal if this ID was never seen running.
                    proof["stopped"] = observed and not is_running(guest_id)
                    if proof["stopped"]:
                        break
                except Exception:
                    complete = False
                    proof["stopped"] = False
        proof["finished"] = now()
        if not proof["stopped"]:
            proof["result"] = "INCOMPLETE"
            print("Disposal of this test sandbox could not be verified.", flush=True)
        storage_ok = copies.finish(proof, keep=keep_packages, complete=complete)
    print("Offline core:", proof["core_result"], "Unit suite:", json.dumps(proof["unit_summary"]), flush=True)
    print("Guest acceptance:", proof["result"], "Disposed:", proof["stopped"], flush=True)
    return _run_exit(proof["result"], storage_ok)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline-sandbox", required=True, action="store_true")
    parser.add_argument("--work", type=Path, required=True, help="A new private path on a local volume")
    parser.add_argument("--keep-packages", action="store_true",
                        help="Keep both staged package copies after verification. Evidence is always retained.")
    parser.add_argument("--timeout", type=int, default=480)
    parser.add_argument("--memory-mb", type=int, choices=(2304, 4096), default=2304,
                        help="RAM requested for this guest only. All checks and deadlines stay unchanged.")
    identity = parser.add_mutually_exclusive_group()
    identity.add_argument("--session-zero", action="store_true",
                          help="Headless test as guest LocalSystem. No desktop or ordinary user claim.")
    identity.add_argument("--existing-login", action="store_true",
                          help="Connect the new guest, verify its interactive WDAG session and dispatch once.")
    parser.add_argument("--unit", action="store_true", help="Verify indexed unit fixtures inside the guest too.")
    parser.add_argument("--drill", choices=DRILLS,
                        help="Session 0 only. Synthetic collaboration or an instrumented ACL probe.")
    parser.add_argument("--unit-git", action="store_true",
                        help="Stage only the pinned Git for Windows fixture for --unit --session-zero.")
    parser.add_argument("--application-restart", action="store_true",
                        help="In a fresh offline Session 0 guest interrupt one newly launched application and reopen.")
    args = parser.parse_args()
    if args.drill and (not args.session_zero or args.unit or args.application_restart):
        parser.error("--drill requires --session-zero without --unit or --application-restart")
    if args.application_restart and (not args.session_zero or args.unit):
        parser.error("--application-restart must be used with --session-zero without --unit")
    if args.unit_git and not (args.session_zero and args.unit):
        parser.error("--unit-git requires --session-zero and --unit")
    if os.name != "nt" or not WSB.is_file():
        parser.error("Requires an existing Windows Sandbox installation and wsb CLI.")
    try:
        raise SystemExit(exercise(args.work, args.timeout, args.session_zero, args.unit, args.existing_login,
                                  args.unit_git, args.application_restart, args.memory_mb, args.drill,
                                  keep_packages=args.keep_packages))
    except SandboxFailure as exc:
        if str(exc) == "insufficient_staging_space":
            parser.error("Insufficient space. Reserve 4 GiB for Windows Sandbox plus both packages and 64 MiB "
                         "on the work volume. The reserves add up on one volume.")
        parser.error("Cannot safely stage the guest inputs or retain the receipt. Check local files and storage.")
