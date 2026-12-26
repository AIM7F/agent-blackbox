"""Serialize project writers and guard file-system boundaries during restores."""

from __future__ import annotations

from contextlib import contextmanager, ExitStack
import os
from pathlib import Path
import stat
import time
from typing import Iterator

from .vault_paths import (
    Excluded, TEMP_PREFIX, check_portable_tree, check_regular, decode_source, digest,
    identity, is_link, read_regular, validate_path,
)


def directory_identity(path: Path) -> tuple[int, int]:
    info = path.lstat()
    if is_link(info) or not stat.S_ISDIR(info.st_mode):
        raise Excluded("link_or_special")
    return identity(info)


@contextmanager
def writer_lock(lock: Path) -> Iterator[None]:
    """Process/thread lock retained across the durable backup and final commit."""
    try:
        check_regular(lock.lstat())
    except FileNotFoundError:
        pass
    flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(lock, flags, 0o600), "r+b") as stream:
        check_regular(os.fstat(stream.fileno()))
        if os.name == "nt":
            import msvcrt
            deadline = time.monotonic() + 30
            while True:
                try:
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError("A project operation is still in progress.") from None
                    time.sleep(0.05)
        else:
            import fcntl
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
        # The OS releases the lock even if the Blackbox process is killed.
        yield


@contextmanager
def _pin_directory(path: Path) -> Iterator[None]:
    """On Windows deny rename/delete of this directory until the write completes."""
    if os.name != "nt":
        yield
        return
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    open_dir = kernel.CreateFileW
    open_dir.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                         wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    open_dir.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    # FILE_READ_ATTRIBUTES, FILE_SHARE_READ | FILE_SHARE_WRITE, OPEN_EXISTING,
    # FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT.
    handle = open_dir(str(path), 0x80, 3, None, 3, 0x02200000, None)
    if handle == wintypes.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        yield
    finally:
        kernel.CloseHandle(handle)


def sync_directory(path: Path) -> None:
    if os.name != "nt":
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


class ProjectFiles:
    """All writes operate on one unchanged, non-reparse project root."""

    def __init__(self, root: Path):
        self.root = root
        self.identity = directory_identity(root)

    def verify(self) -> None:
        if directory_identity(self.root) != self.identity:
            raise ValueError("The project directory changed. Choose the correct folder again.")

    def target(self, relative: str) -> Path:
        self.verify()
        path = self.root
        validate_path(relative)
        check_portable_tree(self.root, relative)
        for part in relative.split("/")[:-1]:
            path = path / part
            try:
                if directory_identity(path)[0] != self.identity[0]:
                    raise Excluded("link_or_special")
            except FileNotFoundError:
                break
        return self.root / relative

    def read(self, relative: str) -> tuple[bytes | None, int]:
        path = self.target(relative)
        try:
            data, info = read_regular(path)
        except FileNotFoundError:
            return None, 0o644
        decode_source(data)
        return data, info.st_mode & 0o777

    def current(self, relative: str) -> tuple[str | None, int]:
        content, mode = self.read(relative)
        return (digest(content) if content is not None else None), mode

    def _parents(self, stack: ExitStack, path: Path, *, create: bool) -> None:
        directory = self.root
        stack.enter_context(_pin_directory(directory))
        self.verify()
        for part in path.relative_to(self.root).parts[:-1]:
            directory /= part
            if create:
                directory.mkdir(exist_ok=True)
            stack.enter_context(_pin_directory(directory))
            if directory_identity(directory)[0] != self.identity[0]:
                raise Excluded("link_or_special")

    def write(self, relative: str, content: bytes | None, expected: str | None,
              mode: int, nonce: str) -> None:
        """Publish a verified sibling temp file. Never follow a target link."""
        path = self.target(relative)
        with ExitStack() as stack:
            self._parents(stack, path, create=content is not None)
            if content is None:
                if self.current(relative)[0] != expected:
                    raise ValueError("File edited after preview. Review the changes again.")
                if expected is not None:
                    path.unlink()
                    sync_directory(path.parent)
                return
            temp = path.with_name(TEMP_PREFIX + nonce)
            with temp.open("xb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            try:
                if os.name != "nt":
                    temp.chmod(mode & 0o777, follow_symlinks=False)
                if read_regular(temp)[0] != content:
                    raise ValueError("Staged bytes failed verification.")
                if self.current(relative)[0] != expected:
                    raise ValueError("File edited after preview. Review the changes again.")
                if expected is not None:
                    os.replace(temp, path)
                elif os.name == "nt":
                    os.rename(temp, path)  # Windows refuses a concurrent new file.
                else:
                    os.link(temp, path, follow_symlinks=False)
                    temp.unlink()
                sync_directory(path.parent)
            finally:
                temp.unlink(missing_ok=True)
