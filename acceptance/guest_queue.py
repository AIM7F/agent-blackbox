"""Session-0 Windows Sandbox only. Real queue, disposable synthetic workers.

The normal guest controller stages this script beside guest_offline.py after
checking the installed payload. No provider, account, shell command from an
agent, or arbitrary input project is accepted. The interruption is a worker
exiting itself abruptly, not a machine crash or an operator killing a model.
"""
from __future__ import annotations

import ctypes as ct
from hashlib import file_digest, sha256
import importlib.util
import json
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import sys
import time
from uuid import uuid4


ROOT = Path(r"C:\BlackboxExercise")
INPUT = Path(r"C:\ABXInput")
REPORT = Path(r"C:\ABXResult\queue.json")
RUNTIME = ROOT / "Installed/resources/runtime/python.exe"
HERE = ROOT / "guest_queue.py"
AUTHOR, FIRST, SECOND, REVIEW = ("implementation-1", "tests-1", "tests-2", "review-1")
ATTEMPTS = (AUTHOR, FIRST, SECOND, REVIEW)
TEST = "tests/test_duration.py"
SOURCE = "duration.py"
GOAL = "Format nonnegative whole seconds as HH:MM:SS without wrapping at 24 hours. Test boundary values."
INITIAL = {"SPEC.md": (GOAL + "\n").encode(), SOURCE: b"def duration(seconds):\n    return None\n"}
CHANGES = {
    SOURCE: b"""def duration(seconds):
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02}"
""",
    TEST: b"""from pathlib import Path
from runpy import run_path
import unittest

duration = run_path(str(Path(__file__).resolve().parents[1] / 'duration.py'))['duration']


class DurationTests(unittest.TestCase):
    def test_zero(self):
        self.assertEqual(duration(0), '00:00:00')

    def test_seconds(self):
        self.assertEqual(duration(59), '00:00:59')

    def test_minute(self):
        self.assertEqual(duration(60), '00:01:00')

    def test_last_minute(self):
        self.assertEqual(duration(3599), '00:59:59')

    def test_hour(self):
        self.assertEqual(duration(3600), '01:00:00')

    def test_day(self):
        self.assertEqual(duration(86400), '24:00:00')
""",
}
FINAL = INITIAL | CHANGES
COMMAND = "python -B -m unittest discover -s tests -v"


def require(condition):
    if not condition:
        raise ValueError("queue_fixture_incomplete")


def safe_directory(path):
    require(path.resolve(strict=True) == path and path.is_dir()
            and not path.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def digest(path):
    before = path.lstat()
    require(stat.S_ISREG(before.st_mode) and before.st_nlink == 1
            and not before.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
            and path.resolve(strict=True) == path)
    with path.open("rb") as stream:
        require(os.path.samestat(before, os.fstat(stream.fileno())))
        value = file_digest(stream, "sha256").hexdigest()
    require(os.path.samestat(before, path.lstat()))
    return value


def deny_socket(event, _args):
    if event.startswith("socket."):
        raise PermissionError("network_disabled")


def offline():
    """Inspect local adapter and route tables without spawning a second shell.

    guest.ps1 independently checks the hypervisor, Session 0, adapters and
    routes. Refuse unknown layouts. Never print interface or routing details.
    """
    import winreg

    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\BIOS") as bios:
        require(winreg.QueryValueEx(bios, "SystemManufacturer")[0] == "Microsoft Corporation")
        require(winreg.QueryValueEx(bios, "SystemProductName")[0] == "Virtual Machine")
    require(ct.sizeof(ct.c_void_p) == 8)
    byte, word, dword, ptr = ct.c_uint8, ct.c_uint16, ct.c_uint32, ct.c_void_p

    # Windows SDK iptypes.h, IP_ADAPTER_ADDRESSES_LH through OperStatus.
    class Adapter(ct.Structure):
        _fields_ = [("length", dword), ("index", dword), ("next", ptr),
                    ("pointers", ptr * 8), ("physical", byte * 8), ("physical_length", dword),
                    ("flags", dword), ("mtu", dword), ("type", dword), ("status", dword)]

    # netioapi.h, MIB_IPFORWARD_TABLE2. SOCKADDR_INET is 28 bytes on x64.
    class Prefix(ct.Structure):
        _fields_ = [("address", dword * 7), ("length", byte)]

    class Route(ct.Structure):
        _fields_ = [("luid", ct.c_uint64), ("index", dword), ("prefix", Prefix),
                    ("next_hop", dword * 7), ("site_prefix", byte), ("lifetime", dword * 2),
                    ("metric", dword), ("protocol", dword), ("flags", byte * 4),
                    ("age", dword), ("origin", dword)]

    class Table(ct.Structure):
        _fields_ = [("count", dword), ("first", Route)]

    require(Adapter.status.offset == 104 and ct.sizeof(Route) == 104 and Table.first.offset == 8)
    api = ct.WinDLL("iphlpapi.dll", winmode=0x800)
    adapters = api.GetAdaptersAddresses
    adapters.argtypes, adapters.restype = [dword, dword, ptr, ptr, ct.POINTER(dword)], dword
    size = dword(65536)
    buffer = ct.create_string_buffer(size.value)
    start, end = ct.addressof(buffer), ct.addressof(buffer) + ct.sizeof(buffer)
    require(adapters(0, 0, None, start, ct.byref(size)) == 0)
    seen, loopback = set(), False
    address = start
    while address:
        require(start <= address <= end - ct.sizeof(Adapter) and address not in seen)
        seen.add(address)
        item = Adapter.from_address(address)
        require(ct.sizeof(Adapter) <= item.length <= end - address)
        if item.status == 1:  # IfOperStatusUp
            require(item.type == 24)  # IF_TYPE_SOFTWARE_LOOPBACK
            loopback = True
        address = item.next
    require(loopback)

    get_routes, release = api.GetIpForwardTable2, api.FreeMibTable
    get_routes.argtypes, get_routes.restype = [word, ct.POINTER(ptr)], dword
    release.argtypes, release.restype = [ptr], None
    pointer = ptr()
    require(get_routes(0, ct.byref(pointer)) == 0 and pointer.value)
    try:
        count = Table.from_address(pointer.value).count
        require(0 < count <= 65536)
        for row in (Route * count).from_address(pointer.value + Table.first.offset):
            family = row.prefix.address[0] & 0xffff
            require(family in (2, 23) and 0 < row.prefix.length <= (32 if family == 2 else 128))
    finally:
        release(pointer)


def guard():
    # Reject even an isolated host interpreter before importing any product code,
    # starting a subprocess, preparing the fixture, or creating a result file.
    require(os.name == "nt" and sys.flags.isolated and sys.flags.dont_write_bytecode
            and sys.version_info[:3] == (3, 13, 15) and Path(sys.executable) == RUNTIME
            and Path(__file__) == HERE and os.environ.get("ABX_WSB_SESSION0") == "1"
            and os.environ.get("ABX_QUEUE_WORKER") in (None, "1")
            and re.fullmatch("[a-f0-9]{32}", os.environ.get("ABX_GUEST_NONCE", ""))
            and Path(r"C:\Users\WDAGUtilityAccount").is_dir() and not os.path.lexists(REPORT))
    safe_directory(ROOT)
    safe_directory(RUNTIME.parent)
    sys.addaudithook(deny_socket)
    meta = json.loads((INPUT / "build.json").read_text(encoding="utf-8-sig"))
    helper = ROOT / "guest_offline.py"
    require(digest(HERE) == meta[HERE.name] and digest(helper) == meta[helper.name]
            and digest(RUNTIME) == meta["runtime"])
    spec = importlib.util.spec_from_file_location("guest_offline", helper)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    runtime, target, nonce_hash, account = module.guest_arguments()
    require(runtime == RUNTIME and target == REPORT and account == "system-session0")
    installed = json.loads((REPORT.parent / "payload-installed.json").read_text(encoding="utf-8-sig"))
    require(installed["phase"] == "installed" and installed["result"] == "PASS"
            and installed["nonce_sha256"] == nonce_hash and installed["desktop_sha256"] == meta["binary"]
            and installed["portable_sha256"] == meta["portable.zip"]
            and re.fullmatch("[a-f0-9]{64}", installed["tree_digest"]))
    return module, dict(schema="agent-blackbox.guest-queue.v1", synthetic_only=True,
                        result="INCOMPLETE", stage="guard", checks={}, nonce_sha256=nonce_hash,
                        desktop_sha256=meta["binary"], tree_digest=installed["tree_digest"],
                        runtime_sha256=meta["runtime"], script_sha256=meta[HERE.name])


def hashes(files):
    return {name: sha256(data).hexdigest() for name, data in files.items()}


def exact_tree(folder, files):
    """No extra files, directory aliases or hard links, including in the review copy."""
    safe_directory(folder)
    expected = set(files)
    if TEST in expected:
        expected.add("tests")
        safe_directory(folder / "tests")
        require([entry.name for entry in (folder / "tests").iterdir()] == ["test_duration.py"])
    require({entry.name for entry in folder.iterdir()} == {s for s in expected if "/" not in s})
    require({name: digest(folder / name) for name in files} == hashes(files))


def run_suite(folder):
    # Only these exact fixture bytes may run. argv[0] is the ordinary runner
    # name in the receipt, CreateProcess gets the pinned absolute image path.
    exact_tree(folder, FINAL)
    proc = subprocess.run(COMMAND.split(), executable=str(RUNTIME), cwd=folder,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                          timeout=15, creationflags=subprocess.CREATE_NO_WINDOW)
    output = proc.stdout.decode("ascii").replace("\r\n", "\n")
    require(proc.returncode == 0 and len(output) <= 1100 and output.count(" ... ok") == 6
            and re.search(r"^Ran 6 tests in [0-9.]+s\s+OK\s*\Z", output, re.M))
    exact_tree(folder, FINAL)
    return output, proc.returncode


def signal(base, name, **info):
    # Private local synchronization files, never copied into the public evidence.
    path = base / "events" / name
    with path.with_suffix(".part").open("x", encoding="ascii") as stream:
        json.dump(dict(pid=os.getpid(), at=time.monotonic_ns(), **info), stream)
    path.with_suffix(".part").rename(path)


def wait_for(base, name):
    deadline = time.monotonic() + 65
    while not (base / "events" / name).exists():
        require(time.monotonic() < deadline)
        time.sleep(0.04)


def emit(kind, **fields):
    print(json.dumps({"type": kind, **fields}), flush=True)


def worker():
    """One generated participant. No inputs specifying files, executable or text to run."""
    folder = Path.cwd()
    base = folder.parents[3]
    require(base.parent == ROOT and re.fullmatch("Queue-[a-f0-9]{16}", base.name)
            and folder.parent.parent == base / "queue/work"
            and re.fullmatch("[a-f0-9]{32}", folder.parent.name) and folder.name in ATTEMPTS)
    for directory in (base, base / "events", folder, folder.parent):
        safe_directory(directory)
    key = sys.stdin.buffer.read(128)
    require(re.fullmatch(rb"[a-f0-9]{32}", key)
            and (base / "owner").read_bytes() == str(os.getppid()).encode() + b":" + sha256(key).hexdigest().encode())
    temp = Path(os.environ["TMP"])
    require(temp.parent == folder.parent and temp.name.startswith(".tmp-" + folder.name + "-")
            and temp == Path(os.environ["TEMP"]) == Path(os.environ["TMPDIR"])
            and Path(os.environ["CODEX_HOME"]) == base / "empty-profile")
    safe_directory(temp)
    scratch = sha256(os.fsencode(temp)).hexdigest()
    emit("thread.started", thread_id=str(uuid4()))
    emit("turn.started")
    answer = "Synthetic worker completed."
    if folder.name == AUTHOR:
        exact_tree(folder, INITIAL)
        (folder / SOURCE).write_bytes(CHANGES[SOURCE])
        signal(base, AUTHOR, scratch=scratch)
        wait_for(base, SECOND)
        exact_tree(folder, INITIAL | {SOURCE: CHANGES[SOURCE]})
        signal(base, "sibling-continued")
        wait_for(base, "finish")
    elif folder.name == FIRST:
        exact_tree(folder, INITIAL)
        (folder / "tests").mkdir()
        draft = b"# interrupted work " + secrets.token_hex(8).encode() + b"\n"
        (folder / TEST).write_bytes(draft)
        signal(base, FIRST, scratch=scratch, draft=digest(folder / TEST))
        wait_for(base, "interrupt")
        signal(base, "self-exit")
        os._exit(9)  # This exact synthetic worker only. No other PID is addressed.
    elif folder.name == SECOND:
        draft = (folder / TEST).read_bytes()
        require(re.fullmatch(rb"# interrupted work [a-f0-9]{16}\n", draft))
        exact_tree(folder, INITIAL | {TEST: draft})
        (folder / TEST).write_bytes(CHANGES[TEST])
        signal(base, SECOND, scratch=scratch, draft=sha256(draft).hexdigest())
        wait_for(base, "finish")
    else:
        output, code = run_suite(folder)
        emit("item.completed", item=dict(type="command_execution", id="suite", command=COMMAND,
                                         aggregated_output=output, exit_code=code, status="completed"))
        answer = json.dumps(dict(verdict="approve", reviewed_files=sorted(CHANGES),
                                 reason="Exact synthetic files and six duration checks verified."))
        signal(base, REVIEW, scratch=scratch)
    emit("item.completed", item=dict(type="agent_message", text=answer))
    emit("turn.completed")


def schedule(base, env, report):
    from blackbox import adapters
    from blackbox.scheduler import Scheduler
    from blackbox.vault import Vault

    require(Path(adapters.__file__).resolve().is_relative_to(RUNTIME.parent / "blackbox"))
    project, profile = base / "project", base / "empty-profile"
    for folder in (project, profile, base / "events"):
        folder.mkdir(mode=0o700)
    for name, data in INITIAL.items():
        (project / name).write_bytes(data)
    key = secrets.token_hex(16)
    (base / "owner").write_bytes(str(os.getpid()).encode() + b":" + sha256(key.encode()).hexdigest().encode())
    checks = report["checks"]
    started = time.monotonic_ns()
    deadline = time.monotonic() + 98
    vault = Vault(project, base / "history")
    label = "Synthetic offline protocol"

    def job(provider, folder, prompt, selected, *, read_only):
        require(provider == "codex" and selected == profile and prompt and folder.name in ATTEMPTS
                and folder.parent.parent == base / "queue/work" and read_only == (folder.name == REVIEW))
        return dict(argv=[str(RUNTIME), "-I", "-B", "-u", str(HERE), *sys.argv[1:]],
                    env={"CODEX_HOME": str(profile)}, stdin=key)

    def child_env(overrides):
        require(overrides == {"CODEX_HOME": str(profile)})
        return {**env, **overrides, "ABX_QUEUE_WORKER": "1", "ABX_WSB_SESSION0": "1",
                "ABX_GUEST_NONCE": os.environ["ABX_GUEST_NONCE"]}

    # Substitute only the provider boundary in this disposable interpreter.
    # The product creates, supervises, parses and records the real subprocesses.
    adapters.build_job, adapters.child_environment = job, child_env

    def open_queue():
        return Scheduler(project, base / "queue", vault, max_workers=2, timeout=85,
                         authorize=lambda provider, name: (provider, name) == ("codex", label))

    def marker(name):
        return json.loads((base / "events" / name).read_text(encoding="ascii"))

    queue = open_queue()
    report["stage"] = "launch"
    try:
        run = queue.start(GOAL, [{"id": "codex", "profile": str(profile), "label": label}])
        rid = run["id"]
        work = base / "queue/work" / rid

        def until(name):
            while True:
                state = queue.get(rid)
                tasks = {row["id"]: row for row in state["tasks"]}
                if state["status"] in {"blocked", "paused", "stopped"} or time.monotonic() > deadline:
                    report["task_status"] = {role: [t["attempt"], t["status"], t.get("exit_code")]
                                             for role, t in tasks.items()}
                    raise ValueError("did_not_progress")
                if name == "ready":
                    if tasks["review"]["status"] == "done":
                        require(state["status"] == "ready")
                        return state
                elif (base / "events" / name).exists():
                    return tasks
                time.sleep(0.05)

        def overlap(attempt):
            until(AUTHOR if attempt == FIRST else "sibling-continued")
            until(attempt)
            tasks = {t["id"]: t for t in queue.get(rid)["tasks"]}
            for role, name in (("implementation", AUTHOR), ("tests", attempt)):
                task = tasks[role]
                require(task["status"] == "running" and task["pid"] == marker(name)["pid"]
                        and Path(task["workspace"]) == work / name)
            require(tasks["review"]["status"] == "queued" and marker(AUTHOR)["pid"] != marker(attempt)["pid"])
            exact_tree(project, INITIAL)

        report["stage"] = "parallel"
        overlap(FIRST)
        checks["parallel_workers"] = True
        signal(base, "interrupt")
        report["stage"] = "retry"
        overlap(SECOND)
        require(marker("self-exit")["pid"] == marker(FIRST)["pid"]
                and marker("sibling-continued")["pid"] == marker(AUTHOR)["pid"])
        require(marker(FIRST)["draft"] == marker(SECOND)["draft"] == digest(work / FIRST / TEST))
        checks.update(peer_continued=True, retained_draft=True, original_unchanged=True)
        signal(base, "finish")
        report["stage"] = "review"
        ready = until("ready")
        require(not ready["conflicts"] and ready["changes"] == 2)
        attempts = {f"{t['id']}-{a['attempt']}": a for t in ready["tasks"] for a in t["attempts"]}
        require(set(attempts) == set(ATTEMPTS) and sum(len(t["attempts"]) for t in ready["tasks"]) == 4)
        require(len({marker(n)["scratch"] for n in ATTEMPTS}) == 4)
        require(len({marker(n)["pid"] for n in ATTEMPTS}) == 4)
        report["attempts"] = []
        for name in ATTEMPTS:
            item = attempts[name]
            status = ("failed", "interrupted", 9) if name == FIRST else ("done", None, 0)
            require(item["pid"] == marker(name)["pid"]
                    and (item["status"], item["error"], item["exit_code"]) == status
                    and item["launched_at"] and item["finished_at"] and not item["temp_retained"])
            report["attempts"].append(dict(role=name, status=item["status"], exit_code=item["exit_code"],
                                           error=item["error"], launched_at=item["launched_at"],
                                           finished_at=item["finished_at"]))
        stages = (AUTHOR, FIRST, "interrupt", "self-exit", SECOND, "sibling-continued", "finish", REVIEW)
        ticks = {stage: marker(stage)["at"] - started for stage in stages}
        require(min(ticks.values()) >= 0 and max(ticks[AUTHOR], ticks[FIRST]) < ticks["interrupt"]
                and all(ticks[a] <= ticks[b] for a, b in zip(stages[2:], stages[3:])))
        report["elapsed_us"] = {k: v // 1000 for k, v in ticks.items()}
        exact_tree(work / AUTHOR, INITIAL | {SOURCE: CHANGES[SOURCE]})
        exact_tree(work / SECOND, INITIAL | {TEST: CHANGES[TEST]})
        exact_tree(work / REVIEW, FINAL)
        exact_tree(project, INITIAL)
        checks.update(distinct_processes=True, isolated_workspaces=True, distinct_scratch=True,
                      one_self_interruption=True, single_retry=True)
        review = ready["review"]
        expected = dict(runner="unittest", executed=6, binding="listed", matched_files=[TEST])
        require(review["verdict"] == "approve" and review["tests"] == "passed"
                and review["reviewed_files"] == sorted(CHANGES) and review["test_receipt"] == expected)
        evidence, = next(t for t in ready["tasks"] if t["id"] == "review")["evidence"]
        require(evidence["command"] == COMMAND and evidence["exit_code"] == 0 and not evidence["truncated"])
        report["review"] = dict(verdict=review["verdict"], tests=review["tests"], test_receipt=expected,
                                reviewed_files=sorted(CHANGES), conflict_count=len(ready["conflicts"]))
        checks["review_bound"] = True
    finally:
        queue.shutdown()

    report["stage"] = "reopen"
    queue = open_queue()
    try:
        require(queue.get(rid) == ready and queue.busy_id() is None)
        checks["ready_persisted"] = True
        paths = sorted(CHANGES)
        before = {p: hashes(INITIAL).get(p) for p in paths}
        approved = hashes(CHANGES)
        report["stage"] = "confirm"
        for case in ("missing_preview", "wrong_digest"):
            if case == "wrong_digest":
                rows = queue.preview(rid)
                require(len(rows) == len(paths) and all(not r["conflict"] for r in rows)
                        and {r["path"]: r["before"] for r in rows} == before
                        and {r["path"]: r["after"] for r in rows} == approved)
            proposed = approved if case == "missing_preview" else approved | {TEST: "0" * 64}
            try:
                queue.integrate(rid, paths, before, proposed=proposed)
            except ValueError:
                exact_tree(project, INITIAL)
                require(queue.get(rid)["status"] == "ready")
                checks[case + "_rejected"] = True
            else:
                raise ValueError("invalid_confirmation_accepted")
        queue.preview(rid)
        for name in paths:
            diff = queue.proposal_preview(rid, name)
            require(not diff["conflict"] and not diff["truncated"]
                    and diff["before"] == (INITIAL[name].decode() if name in INITIAL else None)
                    and diff["after"] == CHANGES[name].decode())
        report["stage"] = "fixture_merge"
        # The only approved content is the two fixed files above. This does not
        # exercise the desktop confirmation dialog or authorize any other project.
        result = queue.integrate(rid, paths, before, proposed=approved)
        merged = queue.get(rid)
        require(merged["status"] == "integrated" and merged["integrated_files"] == paths
                and result["restored"] == 2 and queue.busy_id() is None)
        backup, after = result["backup"]["id"], result["snapshot"]["id"]
        require(backup != after and vault.manifest(backup) == hashes(INITIAL)
                and vault.manifest(after) == hashes(FINAL))
        require(all(vault.content(value) == INITIAL[name] for name, value in vault.manifest(backup).items()))
        checks.update(preview_bound=True, backup_verified=True, approved_files_only=True)
        report["stage"] = "merged_tests"
        output, exit_code = run_suite(project)
        report["merge"] = dict(status=merged["status"], confirmation="fixture_allowlist",
                               before=before, after=approved, backup=hashes(INITIAL),
                               executed=output.count(" ... ok"), exit_code=exit_code)
        checks["merged_suite"] = True
        require(not any(profile.iterdir()))
    finally:
        queue.shutdown()


def main():
    try:
        helper, report = guard()
        if os.environ.get("ABX_QUEUE_WORKER") == "1":
            # A child must also hold the live controller's one-run stdin key
            # and occupy its exact private attempt folder before doing work.
            worker()
            return 0
        offline()
    except Exception:
        return 12  # Fail closed before the first test or output write.
    try:
        report["checks"].update(guest_identity=True, installed_payload=True, offline_start=True)
        report["stage"] = "fixture"
        base = ROOT / ("Queue-" + secrets.token_hex(8))
        base.mkdir(mode=0o700)
        safe_directory(base)
        schedule(base, helper.environment(base), report)
        report["stage"] = "offline_end"
        offline()
        report["checks"]["offline_end"] = True
        report.update(stage="complete", result="PASS")
    except Exception as exc:
        report["failure_type"] = type(exc).__name__
        frame = exc.__traceback__
        while frame:
            if Path(frame.tb_frame.f_code.co_filename) == HERE:
                report["failure_line"] = frame.tb_lineno
            frame = frame.tb_next
        report["result"] = "FAIL"
    with REPORT.open("x", encoding="ascii") as stream:
        json.dump(report, stream, sort_keys=True)
    return 0 if report["result"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
