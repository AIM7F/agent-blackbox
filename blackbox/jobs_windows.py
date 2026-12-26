"""Prepare private new attempt directories for tools running under a sandbox identity."""
from __future__ import annotations

import ctypes
from ctypes import wintypes as w
from pathlib import Path
import re
import subprocess


def _api(library, name, result, *args):
    function = getattr(library, name)
    function.argtypes = args
    function.restype = result
    return function


def sid_text(address: w.LPVOID) -> str:
    """Use one numeric representation for token and file-owner SIDs."""
    if not address:
        raise ValueError("Missing Windows identity.")
    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    stringify = _api(advapi, "ConvertSidToStringSidW", w.BOOL, w.LPVOID, ctypes.POINTER(w.LPWSTR))
    free = _api(kernel, "LocalFree", w.LPVOID, w.LPVOID)
    sid = w.LPWSTR()
    if not stringify(address, ctypes.byref(sid)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        result = sid.value or ""
        if not re.fullmatch(r"S-1-\d+(?:-\d+)+", result):
            raise ValueError("Invalid Windows identity.")
        return result
    finally:
        free(sid)


def process_sid() -> str:
    """Read only the Windows account SID of this process. No profile or credential access."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    current = _api(kernel, "GetCurrentProcess", w.HANDLE)
    open_token = _api(advapi, "OpenProcessToken", w.BOOL, w.HANDLE, w.DWORD, ctypes.POINTER(w.HANDLE))
    info = _api(advapi, "GetTokenInformation", w.BOOL, w.HANDLE, w.INT, w.LPVOID,
                w.DWORD, ctypes.POINTER(w.DWORD))
    close = _api(kernel, "CloseHandle", w.BOOL, w.HANDLE)
    token = w.HANDLE()
    if not open_token(current(), 0x0008, ctypes.byref(token)):  # TOKEN_QUERY
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        size = w.DWORD()
        info(token, 1, None, 0, ctypes.byref(size))  # TokenUser
        if not 0 < size.value < 65536:
            raise OSError("Cannot obtain the Windows user identity.")
        record = ctypes.create_string_buffer(size.value)
        if not info(token, 1, record, size, ctypes.byref(size)):
            raise ctypes.WinError(ctypes.get_last_error())
        return sid_text(ctypes.c_void_p.from_buffer(record))
    finally:
        close(token)


def create_attempt(path: Path) -> None:
    """Never change an existing directory's ACL. The parent already validated the run path."""
    if not path.is_absolute() or not re.fullmatch(r"(implementation|tests|review)-[1-9]\d*", path.name):
        raise ValueError("Invalid work folder.")
    if not re.fullmatch("[a-f0-9]{32}", path.parent.name) or path.parent.parent.name != "work":
        raise ValueError("Invalid run folder.")
    sid = process_sid()
    if not re.fullmatch(r"S-1-\d+(?:-\d+)+", sid):
        raise OSError("Invalid Windows user identity.")
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    system = _api(kernel, "GetSystemDirectoryW", w.UINT, w.LPWSTR, w.UINT)
    buffer = ctypes.create_unicode_buffer(32768)
    if not 0 < system(buffer, len(buffer)) < len(buffer):
        raise ctypes.WinError(ctypes.get_last_error())
    path.mkdir(mode=0o700, exist_ok=False)
    # 0700 may rely on CREATOR OWNER, which resolves to the CLI sandbox principal
    # for its newly created files. Pin the controller's own SID on this copy only.
    result = subprocess.run(
        [str(Path(buffer.value) / "icacls.exe"), str(path), "/grant", f"*{sid}:(OI)(CI)F", "/L", "/Q"],
        shell=False, timeout=10, creationflags=subprocess.CREATE_NO_WINDOW,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    if result.returncode:
        raise OSError("Could not set private working-copy permissions.")
