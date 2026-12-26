"""Resource observations for a single child, with no monitoring dependency."""

from __future__ import annotations

import ctypes
import os
from pathlib import Path
import sys


def _sample_windows(pid: int) -> dict[str, float | int]:
    from ctypes import wintypes

    class MemoryCounters(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("PageFaultCount", wintypes.DWORD),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
            ("PrivateUsage", ctypes.c_size_t),
        ]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel.CloseHandle.restype = wintypes.BOOL
    kernel.GetProcessTimes.argtypes = (wintypes.HANDLE,) + (ctypes.POINTER(wintypes.FILETIME),) * 4
    kernel.GetProcessTimes.restype = wintypes.BOOL
    psapi.GetProcessMemoryInfo.argtypes = (
        wintypes.HANDLE,
        ctypes.POINTER(MemoryCounters),
        wintypes.DWORD,
    )
    psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
    # PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_VM_READ for this one child.
    handle = kernel.OpenProcess(0x1000 | 0x10, False, pid)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        counters = MemoryCounters()
        counters.cb = ctypes.sizeof(counters)
        if not psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
            raise ctypes.WinError(ctypes.get_last_error())
        stamps = [wintypes.FILETIME() for _ in range(4)]
        if not kernel.GetProcessTimes(handle, *(ctypes.byref(item) for item in stamps)):
            raise ctypes.WinError(ctypes.get_last_error())
        cpu_100ns = sum((stamp.dwHighDateTime << 32) + stamp.dwLowDateTime for stamp in stamps[2:])
        return {
            "rss_bytes": counters.WorkingSetSize,
            "peak_rss_bytes": counters.PeakWorkingSetSize,
            "private_commit_bytes": counters.PrivateUsage,
            "cpu_seconds": cpu_100ns / 10_000_000,
        }
    finally:
        kernel.CloseHandle(handle)


def sample(pid: int) -> dict[str, float | int]:
    if os.name == "nt":
        return _sample_windows(pid)
    if sys.platform.startswith("linux"):
        proc = Path("/proc") / str(pid)
        # Process names can contain spaces, so split after the closing parenthesis.
        stats = (proc / "stat").read_text().rsplit(")", 1)[1].split()
        return {
            "rss_bytes": int(stats[21]) * os.sysconf("SC_PAGE_SIZE"),
            "cpu_seconds": (int(stats[11]) + int(stats[12])) / os.sysconf("SC_CLK_TCK"),
        }
    return {}


def disk_bytes(root: Path) -> int:
    total = 0
    for item in root.rglob("*"):
        try:
            if item.is_file() and not item.is_symlink():
                total += item.stat().st_size
        except FileNotFoundError:
            # A concurrent SQLite checkpoint can remove a WAL file.
            continue
    return total
