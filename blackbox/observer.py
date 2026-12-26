"""Passive directory notifications with a cheap polling fallback and a bounded debounce."""
from __future__ import annotations

import os
from pathlib import Path
import time


if os.name == "nt":
    import ctypes
    from ctypes import wintypes

    _kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    _start = _kernel.FindFirstChangeNotificationW
    _start.argtypes = (wintypes.LPCWSTR, wintypes.BOOL, wintypes.DWORD)
    _start.restype = wintypes.HANDLE
    _next = _kernel.FindNextChangeNotification
    _next.argtypes = (wintypes.HANDLE,)
    _next.restype = wintypes.BOOL
    _close = _kernel.FindCloseChangeNotification
    _close.argtypes = (wintypes.HANDLE,)
    _close.restype = wintypes.BOOL
    _wait = _kernel.WaitForSingleObject
    _wait.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    _wait.restype = wintypes.DWORD


class DirectoryObserver:
    """One Windows kernel handle per active project. A sweep also covers missed signals."""
    def __init__(self, root: Path):
        self.handle = None
        if os.name == "nt":
            handle = _start(str(root), True, 0x01 | 0x02 | 0x08 | 0x10 | 0x40)
            if handle and handle != wintypes.HANDLE(-1).value:
                self.handle = handle
        self.next_sweep = 0.0
        self.dirty_at = self.last_change = None
        self.next_log = 0.0

    def due(self) -> bool:
        now = time.monotonic()
        if self.handle:
            signal = _wait(self.handle, 0)
            if signal == 0:
                self.dirty_at = self.dirty_at or now
                self.last_change = now
                if not _next(self.handle):
                    self.close()
                    self.next_sweep = 0.0
            elif signal != 258:
                self.close()
                self.next_sweep = 0.0
        idle_enough = self.last_change is not None and now - self.last_change >= 0.55
        waited = self.dirty_at is not None and now - self.dirty_at >= 5
        if now >= self.next_sweep or idle_enough or waited:
            self.dirty_at = self.last_change = None
            self.next_sweep = now + (60 if self.handle else 3)
            return True
        return False

    def log_due(self) -> bool:
        now = time.monotonic()
        if now < self.next_log:
            return False
        self.next_log = now + 3
        return True

    def close(self):
        if self.handle:
            _close(self.handle)
            self.handle = None
