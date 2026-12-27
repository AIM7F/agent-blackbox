"""Serialize project writers and guard file-system boundaries during restores."""

from __future__ import annotations

from contextlib import contextmanager, ExitStack
import os
from pathlib import Path
import stat
import sys
import time
from typing import Iterator
from uuid import uuid4

from .vault_paths import (
    Excluded, MAX_FILE_BYTES, TEMP_PREFIX, check_portable_tree, check_regular, decode_source, digest,
    identity, is_link, read_regular, stamp, validate_path,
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


def trusted_directory(path: Path) -> tuple[int, int]:
    """Validate a local path from the volume down before resolving any names."""
    if (not path.is_absolute() or path == Path(path.anchor) or ".." in path.parts
            or path.drive.startswith("\\") or "\0" in str(path)):
        raise ValueError("invalid_directory")
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        drive = ctypes.WinDLL("kernel32").GetDriveTypeW
        drive.argtypes = [wintypes.LPCWSTR]
        drive.restype = wintypes.UINT
        if (not path.drive or drive(path.anchor) not in (2, 3)
                or any(os.path.isreserved(part) for part in path.parts[1:])):
            raise ValueError("invalid_directory")
    for directory in (*reversed(path.parents), path):
        info = directory.lstat()
        if (is_link(info) or not stat.S_ISDIR(info.st_mode)
                or getattr(info, "st_file_attributes", 0) & (
                    stat.FILE_ATTRIBUTE_OFFLINE | 0x00040000 | 0x00400000)):
            raise ValueError("linked_folder")
    if path.resolve(strict=True) != path:
        raise ValueError("invalid_directory")
    return identity(info)


def _publish_new(staging: Path, destination: Path, *, directory: int | None = None) -> None:
    """Publish a completed file or folder without replacing an existing entry."""
    if os.name == "nt":
        os.rename(staging, destination)
        return
    # POSIX os.rename can silently replace an existing empty directory.
    # Use an exclusive rename or leave the new partial copy intact.
    import ctypes

    libc = ctypes.CDLL(None, use_errno=True)
    src, dst = os.fsencode(staging), os.fsencode(destination)
    if directory is not None and any(p.name != str(p) or p.name == ".." for p in (staging, destination)):
        raise ValueError("invalid_directory")
    if sys.platform == "linux" and hasattr(libc, "renameat2"):
        fd = -100 if directory is None else directory  # AT_FDCWD for absolute paths only
        publish, args = libc.renameat2, (fd, src, fd, dst, 1)  # RENAME_NOREPLACE
    elif sys.platform == "darwin" and directory is not None and hasattr(libc, "renameatx_np"):
        publish, args = libc.renameatx_np, (directory, src, directory, dst, 4)  # RENAME_EXCL
    elif sys.platform == "darwin" and directory is None and hasattr(libc, "renamex_np"):
        publish, args = libc.renamex_np, (src, dst, 4)  # RENAME_EXCL
    else:
        raise ValueError("rescue_incomplete")
    pair = (ctypes.c_int, ctypes.c_char_p)
    publish.argtypes = (*pair, *pair, ctypes.c_uint) if len(args) == 5 else (
        ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint)
    publish.restype = ctypes.c_int
    if publish(*args):
        raise OSError(ctypes.get_errno(), "rescue_incomplete")


@contextmanager
def new_project(destination: Path, owner: tuple[int, int]) -> Iterator[Path]:
    """Publish only a verified new tree. Never scrub an unknown or altered directory."""
    parent = destination.parent
    staging = destination.with_name(destination.name + ".incomplete")
    if os.name != "nt":
        if trusted_directory(parent) != owner:
            raise ValueError("rescue_stale")
        with _posix_parent(parent, owner, parent) as (fd, verify):
            try:
                _current_at(fd, destination.name, None)
                os.mkdir(staging.name, 0o700, dir_fd=fd)
            except FileExistsError:
                raise ValueError("rescue_destination") from None
            try:
                initial = os.stat(staging.name, dir_fd=fd, follow_symlinks=False)
                created = identity(initial)
                if (not stat.S_ISDIR(initial.st_mode) or initial.st_dev != owner[0]
                        or initial.st_uid != os.geteuid() or stat.S_IMODE(initial.st_mode) != 0o700):
                    raise ValueError("rescue_incomplete")
                verify()
                if trusted_directory(staging) != created:
                    raise ValueError("rescue_incomplete")
                yield staging
                verify()
                if identity(os.stat(staging.name, dir_fd=fd, follow_symlinks=False)) != created:
                    raise ValueError("rescue_incomplete")
                _publish_new(Path(staging.name), Path(destination.name), directory=fd)
                os.fsync(fd)
                verify()
                if identity(os.stat(destination.name, dir_fd=fd, follow_symlinks=False)) != created:
                    raise ValueError("rescue_incomplete")
            except (ValueError, OSError) as exc:
                raise ValueError("rescue_incomplete") from exc
        return
    with _pin_directory(parent):
        if trusted_directory(parent) != owner:
            raise ValueError("rescue_stale")
        if os.path.lexists(destination) or os.path.lexists(staging):
            raise ValueError("rescue_destination")
        staging.mkdir(mode=0o700)
        try:
            created = directory_identity(staging)
            with _pin_directory(staging):
                if trusted_directory(staging) != created:
                    raise ValueError("rescue_incomplete")
                yield staging
            if trusted_directory(parent) != owner or directory_identity(staging) != created:
                raise ValueError("rescue_incomplete")
            _publish_new(staging, destination)
            sync_directory(parent)
            if directory_identity(destination) != created:
                raise ValueError("rescue_incomplete")
        except (ValueError, OSError) as exc:
            raise ValueError("rescue_incomplete") from exc


def write_new_export(destination: Path, owner: tuple[int, int], body: bytes) -> None:
    """Keep the selected directory fixed, sync the bytes and publish without replacing."""
    parent = destination.parent
    temporary = parent / (".blackbox-export-" + uuid4().hex)
    with _pin_directory(parent):
        if trusted_directory(parent) != owner:
            raise ValueError("export_destination")
        if os.path.lexists(destination):
            raise FileExistsError
        created = None
        try:
            with temporary.open("xb") as stream:
                created = identity(os.fstat(stream.fileno()))
                if os.name != "nt":
                    os.fchmod(stream.fileno(), 0o600)
                stream.write(body)
                stream.flush()
                os.fsync(stream.fileno())
            saved, info = read_regular(temporary)
            if saved != body or identity(info) != created or trusted_directory(parent) != owner:
                raise ValueError("export_destination")
            _publish_new(temporary, destination)
            published, created = created, None
            sync_directory(parent)
            # A different writer can still race a publish in a shared folder.
            # Never remove their destination or report a different file as saved.
            saved, info = read_regular(destination)
            if saved != body or identity(info) != published or trusted_directory(parent) != owner:
                raise ValueError("export_destination")
        finally:
            # Never remove an entry which has been replaced since exclusive creation.
            if created is not None:
                try:
                    if trusted_directory(parent) == owner and identity(temporary.lstat()) == created:
                        temporary.unlink()
                except (OSError, ValueError):
                    pass


@contextmanager
def _posix_parent(root: Path, owner: tuple[int, int], parent: Path, *, create=False, observe=None):
    """Walk from / without following links. Keep every directory open through publication."""
    if (not root.is_absolute() or root == Path("/") or root.anchor != "/" or ".." in parent.parts
            or not parent.is_relative_to(root) or not hasattr(os, "O_NOFOLLOW")
            or not hasattr(os, "O_DIRECTORY")):
        raise ValueError("invalid_directory")
    links = []

    def verify():
        for ancestor, name, expected in links:
            item = os.stat(name, dir_fd=ancestor, follow_symlinks=False)
            if not stat.S_ISDIR(item.st_mode) or identity(item) != expected:
                raise Excluded("link_or_special")

    with ExitStack() as stack:
        flags = os.O_DIRECTORY | os.O_NOFOLLOW
        # Traversing an ancestor only requires search permission on Linux.
        search = flags | getattr(os, "O_PATH", os.O_RDONLY)
        fd = os.open("/", search)
        stack.callback(os.close, fd)
        for depth, name in enumerate(parent.parts[1:], 2):
            inside = depth > len(root.parts)
            access = flags | os.O_RDONLY if depth >= len(root.parts) else search
            made = False
            try:
                child = os.open(name, access, dir_fd=fd)
            except FileNotFoundError:
                if not create or not inside:
                    raise
                verify()
                os.mkdir(name, 0o700, dir_fd=fd)
                made = True
                os.fsync(fd)
                child = os.open(name, access, dir_fd=fd)
            stack.callback(os.close, child)
            current = identity(os.fstat(child))
            if ((depth == len(root.parts) and current != owner)
                    or (inside and current[0] != owner[0])):
                raise Excluded("link_or_special")
            links.append((fd, name, current))
            if made and observe:
                verify()
                observe("directory", "/".join(parent.parts[len(root.parts):depth]), os.fstat(child), None)
            fd = child
        verify()
        yield fd, verify


def _current_at(directory: int, name: str, expected: str | None):
    """Verify the reviewed bytes on the exact directory used for the mutation."""
    try:
        item = os.stat(name, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        if expected is None:
            return None
        raise ValueError("File edited after preview. Review the changes again.") from None
    if expected is None:
        raise FileExistsError
    check_regular(item)
    if item.st_size > MAX_FILE_BYTES:
        raise Excluded("too_large")
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(name, flags, dir_fd=directory), "rb") as stream:
        if stamp(os.fstat(stream.fileno())) != stamp(item):
            raise Excluded("link_or_special")
        data = stream.read(item.st_size + 1)
        if (len(data) != item.st_size or digest(data) != expected
                or stamp(os.fstat(stream.fileno())) != stamp(item)
                or stamp(os.stat(name, dir_fd=directory, follow_symlinks=False)) != stamp(item)):
            raise ValueError("File edited after preview. Review the changes again.")
    decode_source(data)
    return item


def _recheck_at(directory: int, name: str, item: os.stat_result) -> None:
    """Narrow the last race window after checking the directory chain."""
    current = os.stat(name, dir_fd=directory, follow_symlinks=False)
    if current.st_nlink != 1 or stamp(current) != stamp(item):
        raise ValueError("File edited after preview. Review the changes again.")


def _write_at(directory: int, verify, name: str, temp: str, content: bytes | None,
              expected: str | None, mode: int, observe=None) -> None:
    parent = identity(os.fstat(directory))
    if content is None:
        current = _current_at(directory, name, expected)
        if current is not None:
            if observe:
                observe("prepared", parent, current, None)
            verify()
            _recheck_at(directory, name, current)
            os.unlink(name, dir_fd=directory)
            os.fsync(directory)
            verify()
            if observe:
                observe("published", parent, None, None)
        return

    flags = os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    with os.fdopen(os.open(temp, flags, 0o600, dir_fd=directory), "w+b") as stream:
        fd = stream.fileno()
        created = identity(os.fstat(fd))
        published = False
        try:
            # Even a restrictive umask or a volume that ignores Unix mode bits
            # must not make a restored file public while its bytes are staged.
            os.fchmod(fd, 0o600)
            info = os.fstat(fd)
            if (stat.S_IMODE(info.st_mode) != 0o600 or info.st_uid != os.geteuid()
                    or info.st_nlink != 1):
                raise PermissionError("Private file permissions unavailable.")
            stream.write(content)
            stream.flush()
            os.fsync(fd)
            saved = os.fstat(fd)
            stream.seek(0)
            if saved.st_size != len(content) or stream.read(len(content) + 1) != content:
                raise ValueError("Staged bytes failed verification.")
            current = _current_at(directory, name, expected)
            # Restoring content must not add grants or make an existing file
            # executable. Newly created files only retain the owner's bits.
            final_mode = mode & 0o700
            if current is not None:
                if current.st_uid != info.st_uid or (current.st_mode & 0o070 and current.st_gid != info.st_gid):
                    raise PermissionError("Cannot preserve existing file ownership.")
                final_mode = current.st_mode & 0o777
            if not final_mode & 0o400:
                raise PermissionError("Owner read permission is required.")
            if observe:
                observe("prepared", parent, current, saved)
            verify()
            _recheck_at(directory, temp, saved)
            if current is None:
                try:
                    _publish_new(Path(temp), Path(name), directory=directory)
                except FileExistsError:
                    if observe:
                        observe("collision", parent, None, None)
                    raise
            else:
                _recheck_at(directory, name, current)
                os.replace(temp, name, src_dir_fd=directory, dst_dir_fd=directory)
            published = True
            if identity(os.stat(name, dir_fd=directory, follow_symlinks=False)) != created:
                raise Excluded("link_or_special")
            if final_mode != 0o600:
                os.fchmod(fd, final_mode)
                if stat.S_IMODE(os.fstat(fd).st_mode) != final_mode:
                    raise PermissionError("Cannot preserve file permissions.")
                os.fsync(fd)
            os.fsync(directory)
            verify()
            if observe:
                published_info = os.fstat(fd)
                _recheck_at(directory, name, published_info)
                observe("published", parent, published_info, None)
        finally:
            if not published:
                try:
                    if identity(os.stat(temp, dir_fd=directory, follow_symlinks=False)) == created:
                        os.unlink(temp, dir_fd=directory)
                except FileNotFoundError:
                    pass


def folder_proof(item: os.stat_result) -> list[int]:
    # Directory ctime changes for each child. Birth time is available on NTFS and APFS.
    return [*identity(item), getattr(item, "st_birthtime_ns", 0)]


def _windows_current(path: Path, expected: str | None):
    if expected is None:
        try:
            path.lstat()
        except FileNotFoundError:
            return None
        raise FileExistsError
    data, item = read_regular(path)
    decode_source(data)
    if digest(data) != expected:
        raise ValueError("File edited after preview. Review the changes again.")
    return item


def _check_entry(path: Path, item: os.stat_result) -> None:
    now = path.lstat()
    check_regular(now)
    if stamp(now) != stamp(item) or now.st_nlink != 1:
        raise ValueError("File edited after preview. Review the changes again.")


def windows_proof(info: os.stat_result) -> list[int]:
    """Compare an NT file across open, close and a change of extension.

    Windows fstat and lstat may disagree on ctime. CPython also derives
    execute bits from a .cmd/.bat/.com name. Keep the actual read-only bits.
    """
    check_regular(info)
    if not info.st_ino or info.st_nlink != 1 or not info.st_birthtime_ns:
        raise ValueError("pending_recovery")
    return [*identity(info), info.st_birthtime_ns, info.st_mtime_ns, info.st_size, info.st_mode & ~0o111]


def _discard_windows(path: Path, witness, expected):
    """Check and retire one open file. Never unlink a subsequently reused name."""
    import ctypes
    from ctypes import wintypes as w
    import msvcrt

    kernel = ctypes.WinDLL("kernel32.dll", use_last_error=True, winmode=0x800)
    create = kernel.CreateFileW
    create.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE]
    create.restype = w.HANDLE
    kernel.CloseHandle.argtypes = [w.HANDLE]
    dispose = kernel.SetFileInformationByHandle
    dispose.argtypes = [w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD]
    # GENERIC_READ | DELETE, exclusive, OPEN_EXISTING, OPEN_REPARSE_POINT.
    handle = create(str(path), 0x80010000, 0, None, 3, 0x00200000, None)
    if handle == w.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY | os.O_NOINHERIT)
    except BaseException:
        kernel.CloseHandle(handle)
        raise
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if (windows_proof(info) != witness or info.st_size > MAX_FILE_BYTES
                or digest(stream.read(info.st_size + 1)) != expected
                or windows_proof(os.fstat(fd)) != witness):
            raise ValueError("pending_recovery")
        remove = w.BOOL(True)
        if not dispose(handle, 4, ctypes.byref(remove), ctypes.sizeof(remove)):
            raise ctypes.WinError(ctypes.get_last_error())


def _reserve_windows(temp: Path, content: bytes, parent, observe):
    """Keep the unpublished sibling disposable until its identity has committed.

    No open-on-delete handle ever reaches the target name. Even if a volume
    accepts the disposition request but still deletes on close, we must open
    the closed sibling again and prove its identity and bytes before use.
    """
    import ctypes
    from ctypes import wintypes as w
    import msvcrt

    kernel = ctypes.WinDLL("kernel32.dll", use_last_error=True, winmode=0x800)
    create = kernel.CreateFileW
    create.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE]
    create.restype = w.HANDLE
    kernel.CloseHandle.argtypes = [w.HANDLE]
    kernel.GetSystemTimePreciseAsFileTime.argtypes = [ctypes.POINTER(w.FILETIME)]
    kernel.GetSystemTimePreciseAsFileTime.restype = None
    kernel.SetFileTime.argtypes = [w.HANDLE] + [ctypes.POINTER(w.FILETIME)] * 3
    dispose = kernel.SetFileInformationByHandle
    dispose.argtypes = [w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD]
    # READ | WRITE | DELETE, deny other opens, CREATE_NEW, DELETE_ON_CLOSE.
    handle = create(str(temp), 0xC0010000, 0, None, 1, 0x04000080, None)
    if handle == w.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        fd = msvcrt.open_osfhandle(handle, os.O_RDWR | os.O_BINARY | os.O_NOINHERIT)
    except BaseException:
        kernel.CloseHandle(handle)
        raise
    with os.fdopen(fd, "w+b") as stream:
        stream.write(content)
        stream.flush()
        # Set the final write timestamp explicitly. NTFS can otherwise defer
        # the update until this handle closes, after the receipt is durable.
        now = w.FILETIME()
        kernel.GetSystemTimePreciseAsFileTime(ctypes.byref(now))
        if not kernel.SetFileTime(handle, None, None, ctypes.byref(now)):
            raise ctypes.WinError(ctypes.get_last_error())
        os.fsync(fd)
        stream.seek(0)
        if stream.read(len(content) + 1) != content:
            raise ValueError("Staged bytes failed verification.")
        staged = os.fstat(fd)
        witness = windows_proof(staged)
        observe("reserved", parent, None, staged)
        # FileDispositionInfoEx, FILE_DISPOSITION_FLAG_ON_CLOSE without DELETE.
        disposition = w.DWORD(8)
        if not dispose(handle, 21, ctypes.byref(disposition), ctypes.sizeof(disposition)):
            raise ctypes.WinError(ctypes.get_last_error())
    saved, info = read_regular(temp)
    if saved != content or windows_proof(info) != witness:
        raise ValueError("pending_recovery")
    return info


def _confirm_windows(observe, parent, current):
    try:
        observe("published", parent, current, None)
    except Exception:
        # A reported receipt failure is not a silent process interruption.
        # Keep it quarantined for review even if the payload still matches.
        observe("unconfirmed", parent, None, None)
        raise


class ProjectFiles:
    """All writes operate on one unchanged, non-reparse project root."""

    def __init__(self, root: Path):
        self.root = root
        self.identity = directory_identity(root)
        self._observe = None
        self._undo = False

    @contextmanager
    def publication(self, observe, *, undo=False):
        """Only installed by the vault's serialized writer, never by read-only calls."""
        if self._observe is not None:
            raise ValueError("pending_recovery")
        self._observe, self._undo = observe, undo
        try:
            yield
        finally:
            self._observe, self._undo = None, False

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
            made = False
            if create:
                try:
                    directory.mkdir()
                    made = True
                except FileExistsError:
                    pass
            stack.enter_context(_pin_directory(directory))
            if directory_identity(directory)[0] != self.identity[0]:
                raise Excluded("link_or_special")
            if made and self._observe:
                self._observe("directory", directory.relative_to(self.root).as_posix(), directory.lstat(), None)

    def cleanup_entry(self, path: Path, expected, *, folder=False, content_key=None, owner=None) -> None:
        """Clean up only a witnessed entry. Never follow a substituted ancestor."""
        def remove(info, directory=None):
            if folder:
                if is_link(info) or not stat.S_ISDIR(info.st_mode) or folder_proof(info) != expected:
                    raise ValueError("pending_recovery")
                if directory is None:
                    path.rmdir()
                else:
                    os.rmdir(path.name, dir_fd=directory)
            else:
                check_regular(info)
                if stamp(info) != expected or info.st_nlink != 1:
                    raise ValueError("pending_recovery")
                if directory is None:
                    _discard_windows(path, windows_proof(info), content_key)
                else:
                    os.unlink(path.name, dir_fd=directory)

        if os.name != "nt":
            with _posix_parent(self.root, self.identity, path.parent) as (parent, verify):
                verify()
                remove(os.stat(path.name, dir_fd=parent, follow_symlinks=False), parent)
                os.fsync(parent)
                verify()
        else:
            with ExitStack() as stack:
                self._parents(stack, path, create=False)
                if owner is not None and list(directory_identity(path.parent)) != owner:
                    raise ValueError("pending_recovery")
                remove(path.lstat())

    def make_directory(self, relative: str) -> tuple[int, int]:
        """Create one missing rescue directory, never adopt an existing path."""
        path = self.target(relative)
        if os.name != "nt":
            with _posix_parent(self.root, self.identity, path.parent) as (parent, verify):
                os.mkdir(path.name, 0o700, dir_fd=parent)
                os.fsync(parent)
                verify()
                info = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
                if not stat.S_ISDIR(info.st_mode) or info.st_dev != self.identity[0]:
                    raise Excluded("link_or_special")
                return identity(info)
        with ExitStack() as stack:
            self._parents(stack, path, create=False)
            path.mkdir(mode=0o700)
            sync_directory(path.parent)
            return directory_identity(path)

    def undo_removal(self, relative, nonce, parent, witness, expected):
        """Recover the original NTFS entry without ever replacing a new writer."""
        target = self.target(relative)
        parked = target.with_name(TEMP_PREFIX + nonce)
        with ExitStack() as stack:
            self._parents(stack, target, create=False)
            if os.name != "nt" or list(directory_identity(target.parent)) != parent:
                raise ValueError("pending_recovery")
            info = _windows_current(parked, expected)
            if windows_proof(info) != witness:
                raise ValueError("pending_recovery")
            _check_entry(parked, info)
            os.rename(parked, target)  # Fails if the target exists.
            if windows_proof(target.lstat()) != witness:
                raise ValueError("pending_recovery")

    def write(self, relative: str, content: bytes | None, expected: str | None,
              mode: int, nonce: str) -> None:
        """Publish a verified sibling temp file. Never follow a target link."""
        path = self.target(relative)
        create = content is not None and not self._undo
        observe = self._observe
        if os.name != "nt":
            with _posix_parent(self.root, self.identity, path.parent, create=create, observe=observe) as (parent, verify):
                temp = path.with_name(TEMP_PREFIX + nonce)
                _write_at(parent, verify, path.name, temp.name, content, expected, mode, observe)
            return
        with ExitStack() as stack:
            self._parents(stack, path, create=create)
            parent = directory_identity(path.parent)
            temp = path.with_name(TEMP_PREFIX + nonce)
            if content is None:
                current = _windows_current(path, expected)
                if expected is not None:
                    if current.st_file_attributes & stat.FILE_ATTRIBUTE_READONLY:
                        raise PermissionError("This file is read-only. No changes were applied.")
                    if observe:
                        observe("prepared", parent, current, None)
                    _check_entry(path, current)
                    if observe:
                        # A missing target alone cannot prove who removed it.
                        # Retain the original entry until publication commits.
                        os.rename(path, temp)
                        if windows_proof(temp.lstat()) != windows_proof(current):
                            raise ValueError("pending_recovery")
                        _confirm_windows(observe, parent, None)
                        # Forward deletes keep the original until the entire
                        # batch commits. Undoing an addition can retire it now.
                        if self._undo:
                            _discard_windows(temp, windows_proof(current), expected)
                    else:
                        path.unlink()
                return
            created = None
            try:
                if observe:
                    info = _reserve_windows(temp, content, parent, observe)
                else:
                    with temp.open("xb") as stream:
                        created = identity(os.fstat(stream.fileno()))
                        stream.write(content)
                        stream.flush()
                        os.fsync(stream.fileno())
                    saved, info = read_regular(temp)
                    if saved != content or identity(info) != created:
                        raise ValueError("Staged bytes failed verification.")
                # For a journaled writer the recorded proof, not this
                # finally block, owns cleanup from reservation onwards.
                current = _windows_current(path, expected)
                if observe:
                    observe("prepared", parent, current, info)
                _check_entry(temp, info)
                if expected is not None:
                    _check_entry(path, current)
                    os.replace(temp, path)
                else:
                    try:
                        os.rename(temp, path)  # Windows refuses a concurrent new file.
                    except FileExistsError:
                        if observe:
                            observe("collision", parent, None, None)
                        raise
                created = None  # The temporary name no longer belongs to this call.
                sync_directory(path.parent)
                if observe:
                    _confirm_windows(observe, parent, path.lstat())
            finally:
                if created is not None:
                    try:
                        if identity(temp.lstat()) == created:
                            temp.unlink()
                    except FileNotFoundError:
                        pass
