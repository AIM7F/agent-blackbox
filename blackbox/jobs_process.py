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


class _OwnedTree:
    """Assign before sending the prompt. Never locate or terminate by process name."""

    def __init__(self, argv: list[str], cwd: Path, env: dict[str, str]):
        self.handle = None
        self.closed = False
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
            try:
                os.killpg(self.process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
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
