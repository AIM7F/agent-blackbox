"""Initialize only this user's portable Windows library, before Chromium starts."""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import hashlib
import os
from pathlib import Path
import re
import stat
import sys

from .jobs_windows import process_sid, sid_text
from .storage import local_folder

MARKER = b"Agent Blackbox Portable 1\n"
_DATA_DIRS = ("Scratch", "Browser", "Logs", "CrashDumps", "Library")
_DISALLOWED = (
    stat.FILE_ATTRIBUTE_REPARSE_POINT | stat.FILE_ATTRIBUTE_OFFLINE
    | 0x00040000 | 0x00400000  # FILE_ATTRIBUTE_RECALL_ON_OPEN / RECALL_ON_DATA_ACCESS
)


def _ntfs(root: Path) -> bool:
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    info = kernel.GetVolumeInformationW
    info.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD,
                     ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.DWORD),
                     ctypes.POINTER(wintypes.DWORD), wintypes.LPWSTR, wintypes.DWORD]
    info.restype = wintypes.BOOL
    drive = kernel.GetDriveTypeW
    drive.argtypes = [wintypes.LPCWSTR]
    drive.restype = wintypes.UINT
    name = ctypes.create_unicode_buffer(64)
    return (drive(root.anchor) in (2, 3)
            and bool(info(root.anchor, None, 0, None, None, None, name, len(name)))
            and name.value.upper() == "NTFS")


def _security_descriptor(path: Path) -> str:
    """Read one descriptor. Use the numeric owner SID and preserve the complete DACL."""
    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    ptr = ctypes.POINTER(wintypes.LPVOID)
    fetch = advapi.GetNamedSecurityInfoW
    fetch.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ptr, ptr, ptr, ptr, ptr]
    fetch.restype = wintypes.DWORD
    stringify = advapi.ConvertSecurityDescriptorToStringSecurityDescriptorW
    stringify.argtypes = [
        wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(wintypes.LPWSTR),
        ctypes.POINTER(wintypes.DWORD),
    ]
    stringify.restype = wintypes.BOOL
    free = kernel.LocalFree
    free.argtypes = [wintypes.LPVOID]
    free.restype = wintypes.LPVOID

    owner, dacl, descriptor = wintypes.LPVOID(), wintypes.LPVOID(), wintypes.LPVOID()
    wanted = 0x01 | 0x04  # OWNER_SECURITY_INFORMATION | DACL_SECURITY_INFORMATION
    status = fetch(str(path), 1, wanted, ctypes.byref(owner), None, ctypes.byref(dacl),
                   None, ctypes.byref(descriptor))  # SE_FILE_OBJECT
    if status:
        raise ctypes.WinError(status)
    try:
        if not owner or not dacl or not descriptor:
            raise ValueError("invalid_portable_permissions")
        value = wintypes.LPWSTR()
        # SDDL can abbreviate a well-known owner even when the user SID is
        # identical. Read that SID directly from the same descriptor, leaving
        # every ACE and inheritance flag for the existing policy to inspect.
        identity = sid_text(owner)
        if not stringify(descriptor, 1, 0x04, ctypes.byref(value), None):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            acl = value.value or ""
            if not acl.startswith("D:"):
                raise ValueError("invalid_portable_permissions")
            return f"O:{identity}{acl}"
        finally:
            free(value)
    finally:
        free(descriptor)


def _private(sddl: str, owner: str, *, folder: bool) -> bool:
    """Accept a narrow subset of ACLs, including Python 3.13's Windows 0700 ACL."""
    prefix = f"O:{owner}D:"
    if not sddl.startswith(prefix):
        return False
    flags, separator, body = sddl[len(prefix):].partition("(")
    if not separator or not body.endswith(")") or not re.fullmatch(r"(?:P|AI|AR)*", flags):
        return False
    # A copied directory must never start inheriting a broader parent's permissions.
    if folder and "P" not in flags:
        return False
    effective = files = directories = False
    for entry in body[:-1].split(")("):
        fields = entry.split(";")
        if len(fields) != 6:
            return False
        kind, inheritance, rights, obj, parent, principal = fields
        if (kind != "A" or obj or parent or rights != "FA"
                or not re.fullmatch(r"(?:CI|OI|IO|ID)*", inheritance)):
            return False
        # System and local Administrators also receive full control on 0700.
        if principal in ("SY", "BA"):
            continue
        if principal not in (owner, "OW", "CO"):
            return False
        # OWNER RIGHTS covers a newly created directory. Older creator-owner
        # entries can supply inheritance only, alongside a direct user grant.
        effective |= principal != "CO" and "IO" not in inheritance
        files |= "OI" in inheritance
        directories |= "CI" in inheritance
    return effective and (not folder or (files and directories))


def _local_stat(path: Path) -> os.stat_result:
    details = path.lstat()
    if getattr(details, "st_file_attributes", 0) & _DISALLOWED or stat.S_ISLNK(details.st_mode):
        raise ValueError("invalid_portable_layout")
    return details


def _check_private(path: Path, owner: str, *, folder: bool) -> None:
    details = _local_stat(path)
    if folder:
        if not stat.S_ISDIR(details.st_mode) or local_folder(str(path)) != path:
            raise ValueError("invalid_portable_layout")
    elif not stat.S_ISREG(details.st_mode) or details.st_nlink != 1:
        raise ValueError("invalid_portable_owner")
    if (not _private(_security_descriptor(path), owner, folder=folder)
            or not os.path.samestat(details, _local_stat(path))):
        raise ValueError("invalid_portable_permissions")


def exact_file(path: Path, content: bytes) -> bool:
    details = _local_stat(path)
    if not stat.S_ISREG(details.st_mode) or details.st_nlink != 1 or details.st_size != len(content):
        return False
    with path.open("rb") as stream:
        opened = os.fstat(stream.fileno())
        return (os.path.samestat(details, opened) and opened.st_nlink == 1
                and stream.read(len(content) + 1) == content)


def initialize(executable: Path, owner: str) -> Path:
    if (not executable.is_absolute() or executable.drive.startswith("\\") or ".." in executable.parts
            or not re.fullmatch(r"S-1-\d+(?:-\d+)+", owner) or not _ntfs(executable)):
        raise ValueError("invalid_portable_layout")
    for ancestor in reversed(executable.parents):
        _local_stat(ancestor)
    runtime = local_folder(str(executable.parent))
    app = runtime.parent.parent
    container = local_folder(str(app.parent))
    if (app.name != "App" or runtime.name != "runtime" or runtime.parent.name != "resources"
            or not exact_file(runtime.parent / "portable.mode", MARKER)):
        raise ValueError("invalid_portable_layout")
    data = container / "UserData"
    owner_file = data / ".agent-blackbox-owner"
    proof = hashlib.sha256(("Agent Blackbox Portable v1/" + owner).encode("ascii")).hexdigest().encode()
    fresh = False
    try:
        data.mkdir(mode=0o700)
    except FileExistsError:
        pass
    else:
        fresh = True
    # Validate, never repair permissions on a user's existing folders.
    _check_private(data, owner, folder=True)
    if fresh:
        with owner_file.open("xb") as file:
            file.write(proof)
            file.flush()
            os.fsync(file.fileno())
    _check_private(owner_file, owner, folder=False)
    if not exact_file(owner_file, proof):
        raise ValueError("invalid_portable_owner")
    missing = []
    for sub in _DATA_DIRS:
        path = data / sub
        try:
            _local_stat(path)
        except FileNotFoundError:
            missing.append(path)
        else:
            _check_private(path, owner, folder=True)
    for path in missing:
        path.mkdir(mode=0o700)
        _check_private(path, owner, folder=True)
    return data


if __name__ == "__main__":
    try:
        initialize(Path(sys.executable), process_sid())
    except (OSError, ValueError, RuntimeError):
        sys.exit(2)
