"""Bounded, shell-free CLI execution with ownership of *only* our child tree."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import os
from pathlib import Path
import signal
import subprocess
import threading
import time

if __name__ != "__main__" or os.name == "nt":
    from .jobs_activity import Activity


@dataclass(frozen=True)
class Execution:
    code: int
    stdout: str
    stderr: str
    timed_out: bool
    cancelled: bool
    truncated: bool


if os.name == "nt":
    import ctypes
    from ctypes import wintypes as w

    class _BasicLimits(ctypes.Structure):
        _fields_ = [
            ("process_time", ctypes.c_int64), ("job_time", ctypes.c_int64),
            ("flags", w.DWORD), ("min_size", ctypes.c_size_t), ("max_size", ctypes.c_size_t),
            ("processes", w.DWORD), ("affinity", ctypes.c_size_t),
            ("priority", w.DWORD), ("scheduling", w.DWORD),
        ]

    class _ExtendedLimits(ctypes.Structure):
        _fields_ = [
            ("basic", _BasicLimits), ("io", ctypes.c_uint64 * 6),
            ("memory", ctypes.c_size_t * 4),
        ]

    class _ThreadEntry(ctypes.Structure):
        _fields_ = [
            ("size", w.DWORD), ("usage", w.DWORD), ("tid", w.DWORD),
            ("pid", w.DWORD), ("base", w.LONG), ("delta", w.LONG),
            ("flags", w.DWORD),
        ]

    _kernel = ctypes.WinDLL("kernel32", use_last_error=True)

    def _bind(name, output, *args):
        function = getattr(_kernel, name)
        function.argtypes = args
        function.restype = output
        return function

    _create_job = _bind("CreateJobObjectW", w.HANDLE, w.LPVOID, w.LPCWSTR)
    _set_limits = _bind("SetInformationJobObject", w.BOOL, w.HANDLE, w.INT, w.LPVOID, w.DWORD)
    _assign = _bind("AssignProcessToJobObject", w.BOOL, w.HANDLE, w.HANDLE)
    _snapshot = _bind("CreateToolhelp32Snapshot", w.HANDLE, w.DWORD, w.DWORD)
    _first = _bind("Thread32First", w.BOOL, w.HANDLE, ctypes.POINTER(_ThreadEntry))
    _next = _bind("Thread32Next", w.BOOL, w.HANDLE, ctypes.POINTER(_ThreadEntry))
    _open_thread = _bind("OpenThread", w.HANDLE, w.DWORD, w.BOOL, w.DWORD)
    _resume = _bind("ResumeThread", w.DWORD, w.HANDLE)
    _close = _bind("CloseHandle", w.BOOL, w.HANDLE)

    def _resume_owned_child(process: subprocess.Popen) -> None:
        # Python closes the primary thread handle on creation. Resume only our
        # still-suspended child, after assignment to the kill-on-close job.
        snapshot = _snapshot(0x00000004, 0)  # TH32CS_SNAPTHREAD
        if snapshot == w.HANDLE(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            entry = _ThreadEntry()
            entry.size = ctypes.sizeof(entry)
            found = _first(snapshot, ctypes.byref(entry))
            while found:
                if entry.pid == process.pid and process.poll() is None:
                    handle = _open_thread(0x0002, False, entry.tid)  # THREAD_SUSPEND_RESUME
                    if handle:
                        try:
                            if _resume(handle) != 0xFFFFFFFF:
                                return
                        finally:
                            _close(handle)
                found = _next(snapshot, ctypes.byref(entry))
            raise OSError("The isolated worker failed to start.")
        finally:
            _close(snapshot)


if os.name == "posix":
    from contextlib import ExitStack
    import json
    import selectors
    import stat
    import sys

    _START_LIMIT = 8 * 1024 * 1024
    _FAILED = "Task supervision is unavailable. No successful exit was confirmed."

    def _receive(fd: int, size: int) -> bytes:
        data = bytearray()
        while len(data) < size:
            part = os.read(fd, min(65536, size - len(data)))
            if not part:
                raise OSError(_FAILED)
            data += part
        return bytes(data)

    def _send_request(lease: int, status: int, data: bytes) -> int:
        """Bound startup, including an oversized environment and a stalled interpreter."""
        deadline = time.monotonic() + 10
        os.set_blocking(lease, False)
        pending = memoryview(len(data).to_bytes(4, "big") + data)
        with selectors.DefaultSelector() as ready:
            ready.register(lease, selectors.EVENT_WRITE)
            while pending:
                if not ready.select(max(0, deadline - time.monotonic())):
                    raise TimeoutError(_FAILED)
                try:
                    pending = pending[os.write(lease, pending):]
                except BlockingIOError:
                    continue
            ready.unregister(lease)
            ready.register(status, selectors.EVENT_READ)
            if not ready.select(max(0, deadline - time.monotonic())):
                raise TimeoutError(_FAILED)
            # The guard sends exactly one atomic four-byte start notification.
            return int.from_bytes(_receive(status, 4), "big", signed=True)

    class _PosixTask:
        """Expose the worker's pipes, PID and signed return code, never a historical PID."""

        def __init__(self, argv, cwd, env):
            script = Path(__file__)
            if (sys.platform not in ("linux", "darwin") or not script.is_absolute()
                    or not Path(sys.executable).is_absolute() or script.suffix != ".py"):
                raise OSError(_FAILED)
            packet = json.dumps([[os.fsdecode(x) for x in argv], str(Path(cwd).absolute()), env],
                                separators=(",", ":"), ensure_ascii=True).encode("ascii")
            if len(packet) > _START_LIMIT:
                raise ValueError(_FAILED)
            self.returncode = None
            # Only the controller owns the write end of this pipe. EOF is both
            # the normal stop request and the crash notification, independent
            # of prompt EOF. No command, profile or credential in guard argv.
            with ExitStack() as owner, ExitStack() as borrowed:
                control, lease = os.pipe()
                borrowed.callback(os.close, control)
                self._lease = owner.enter_context(os.fdopen(lease, "wb", buffering=0))
                status, report = os.pipe()
                owner.callback(os.close, status)
                borrowed.callback(os.close, report)
                if min(control, lease, status, report) < 3:
                    raise OSError(_FAILED)
                helper = subprocess.Popen(
                    [sys.executable, "-I", "-S", "-B", "-u", str(script),
                     "--guard", str(control), str(report)],
                    cwd="/", env={}, start_new_session=True, close_fds=True,
                    pass_fds=(control, report), stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                )
                try:
                    borrowed.close()
                    self.pid = _send_request(lease, status, packet)
                    if self.pid <= 0:
                        raise OSError(_FAILED)
                except BaseException:
                    owner.close()
                    for stream in (helper.stdin, helper.stdout, helper.stderr):
                        stream.close()
                    helper.wait(timeout=5)
                    raise
                self._fds = owner.pop_all()
                self._status, self._helper = status, helper
                self.stdin, self.stdout, self.stderr = helper.stdin, helper.stdout, helper.stderr

        def poll(self):
            if self._helper.poll() is None:
                return None
            return self.wait()

        def wait(self, timeout=None):
            if self.returncode is None:
                if self._helper.wait(timeout=timeout) != 0:
                    raise OSError(_FAILED)
                self.returncode = int.from_bytes(_receive(self._status, 4), "big", signed=True)
            return self.returncode

        def close(self):
            # Close the lease first. Keep the status pipe until the worker is
            # reaped, so cancellation and timeout still get its real exit code.
            try:
                self._lease.close()
                self.wait(timeout=5)
            finally:
                self._fds.close()

    def _supervise(control: int, report: int) -> None:
        """Single-purpose isolated interpreter. No service threads or application imports."""
        if (sys.platform not in ("linux", "darwin") or not sys.flags.isolated
                or not sys.flags.no_site or os.getsid(0) != os.getpid()
                or control == report or min(control, report) < 3):
            raise OSError(_FAILED)
        for fd in (control, report):
            if not stat.S_ISFIFO(os.fstat(fd).st_mode):
                raise OSError(_FAILED)
            os.set_inheritable(fd, False)
        signal.signal(signal.SIGCHLD, signal.SIG_DFL)
        # Require a non-reaping check before granting any worker permission
        # to run. An unreaped leader pins its numeric group ID until cleanup.
        flags = os.WEXITED | os.WNOHANG | os.WNOWAIT
        try:
            os.waitid(os.P_PID, os.getpid(), flags)
        except ChildProcessError:
            pass
        else:
            raise OSError(_FAILED)
        if sys.platform == "linux":
            # Reap ordinary orphans here too, including in containers without
            # a reaping PID 1. This only affects this fresh guard's descendants.
            import ctypes
            if ctypes.CDLL(None).prctl(36, *(ctypes.c_ulong(v) for v in (1, 0, 0, 0))):  # PR_SET_CHILD_SUBREAPER
                raise OSError(_FAILED)
        length = int.from_bytes(_receive(control, 4), "big")
        if not 0 < length <= _START_LIMIT:
            raise ValueError(_FAILED)
        argv, cwd, env = json.loads(_receive(control, length))
        if not Path(argv[0]).is_absolute() or not Path(cwd).is_absolute():
            raise ValueError(_FAILED)
        with selectors.DefaultSelector() as ready:
            ready.register(control, selectors.EVENT_READ)
            if ready.select(0):
                return  # Controller already closed its lease during setup.
            worker = subprocess.Popen(argv, cwd=cwd, env=env, stdin=0, stdout=1, stderr=2,
                                      close_fds=True, start_new_session=True)
            try:
                for fd in (0, 1, 2):
                    os.close(fd)
                os.write(report, worker.pid.to_bytes(4, "big", signed=True))
                while os.waitid(os.P_PID, worker.pid, flags) is None:
                    if ready.select(0.05):
                        break
            finally:
                # Never wait(), poll(), signal by name or consult saved PIDs
                # before cleanup. Even a fast-exiting leader is still our child.
                os.waitid(os.P_PID, worker.pid, flags)
                try:
                    os.killpg(worker.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                code = worker.wait(timeout=3)
                if sys.platform == "linux":
                    deadline = time.monotonic() + 0.5
                    while time.monotonic() < deadline:
                        try:
                            if not os.waitpid(-1, os.WNOHANG)[0]:
                                time.sleep(0.01)
                        except ChildProcessError:
                            break
            os.write(report, code.to_bytes(4, "big", signed=True))

    if __name__ == "__main__":
        try:
            if len(sys.argv) != 4 or sys.argv[1] != "--guard":
                raise ValueError
            _supervise(int(sys.argv[2]), int(sys.argv[3]))
        except BaseException:
            # Tracebacks may include argv or environment values. The service
            # treats a missing/unsuccessful guard acknowledgement as failure.
            os._exit(1)
        os._exit(0)


class _OwnedTree:
    """Assign before sending the prompt. Never locate or terminate by process name."""

    def __init__(self, argv: list[str], cwd: Path, env: dict[str, str]):
        self.handle = None
        self.closed = False
        if os.name != "nt":
            if os.name != "posix":
                raise OSError("Task supervision is unavailable.")
            self.process = _PosixTask(argv, cwd, env)
            return
        self.process = subprocess.Popen(
            argv, cwd=cwd, env=env, shell=False, close_fds=True,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            start_new_session=os.name != "nt",
            creationflags=(subprocess.CREATE_NO_WINDOW | 0x00000004) if os.name == "nt" else 0,
        )
        if os.name == "nt":
            try:
                limits = _ExtendedLimits()
                limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
                self.handle = _create_job(None, None)
                if not self.handle or not _set_limits(
                    self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)
                ):
                    raise ctypes.WinError(ctypes.get_last_error())
                if not _assign(self.handle, int(self.process._handle)):
                    raise ctypes.WinError(ctypes.get_last_error())
                _resume_owned_child(self.process)
            except BaseException:
                self.process.kill()
                self.close()
                for stream in (self.process.stdin, self.process.stdout, self.process.stderr):
                    stream.close()
                raise

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        if os.name == "nt":
            if self.handle:
                _close(self.handle)
        else:
            self.process.close()
            return
        try:
            self.process.wait(timeout=4)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait(timeout=4)


def execute(
    argv: list[str],
    cwd: Path,
    env: dict[str, str],
    prompt: str | None,
    cancelled: threading.Event,
    on_start: Callable[[int], None],
    timeout: float = 1200,
    limit: int = 8 * 1024 * 1024,
    activity: Activity | None = None,
    on_activity: Callable[[dict], None] | None = None,
) -> Execution:
    """Drain both pipes concurrently; credentials and raw CLI bytes never go to disk."""
    if cancelled.is_set():
        return Execution(-1, "", "", False, True, False)
    if not argv or not Path(argv[0]).is_absolute():
        raise ValueError("The executable must have an approved absolute path.")
    tree = _OwnedTree(argv, cwd, env)
    process = tree.process
    buffers = [bytearray(), bytearray()]
    clipped = threading.Event()
    streams = (process.stdin, process.stdout, process.stderr)

    def read(stream, index: int, cap: int):
        buffer = buffers[index]
        with stream:
            while chunk := stream.read1(64 * 1024):
                remaining = cap - len(buffer)
                buffer.extend(chunk[:remaining])
                if activity is not None and remaining:
                    activity.feed(index, chunk[:remaining])
                if len(chunk) > remaining:
                    clipped.set()

    def write():
        try:
            with process.stdin:
                if prompt:
                    process.stdin.write(prompt.encode("utf-8"))
        except BrokenPipeError:
            pass

    threads = [
        threading.Thread(target=read, args=(process.stdout, 0, limit), daemon=True),
        threading.Thread(target=read, args=(process.stderr, 1, min(limit, 512 * 1024)), daemon=True),
        threading.Thread(target=write, daemon=True),
    ]
    deadline = time.monotonic() + timeout
    next_activity = time.monotonic()
    expired = False

    def publish():
        if activity is not None and on_activity is not None:
            sample = activity.latest()
            if sample:
                on_activity(sample)

    try:
        on_start(process.pid)
        for thread in threads:
            thread.start()
        while process.poll() is None:
            if cancelled.is_set() or clipped.is_set():
                break
            if time.monotonic() >= deadline:
                expired = True
                break
            if time.monotonic() >= next_activity:
                publish()
                next_activity = time.monotonic() + 1
            try:
                process.wait(timeout=0.1)
            except subprocess.TimeoutExpired:
                continue
    finally:
        tree.close()
        for thread in threads:
            if thread.ident is not None:
                thread.join(timeout=3)
        for stream in streams:
            if not stream.closed:
                stream.close()
    publish()
    stdout, stderr = (buf.decode("utf-8", errors="replace") for buf in buffers)
    return Execution(process.returncode, stdout, stderr, expired, cancelled.is_set(), clipped.is_set())
