"""Project-local, content-addressed history with rollback-safe, confirmed writes."""

from __future__ import annotations

from collections import Counter, deque
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager, nullcontext
from dataclasses import dataclass, field
from datetime import datetime, timezone
import errno
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import stat
import tempfile
import threading
import time
from typing import Iterator
import uuid
from weakref import WeakValueDictionary
import zlib

from .privacy import is_sensitive_path, redact
from .vault_git import git_stamp, git_status
from .vault_io import (
    ProjectFiles, directory_identity, folder_proof, new_project, trusted_directory, windows_proof, writer_lock,
)
from .vault_paths import (
    MAX_ENTRIES, MAX_FILE_BYTES, MAX_PROJECT_BYTES, TEMP_PREFIX, Excluded,
    IgnoreRules, _agent_log_path, check_project_root, check_regular, decode_source, digest, identity, is_link, path_key,
    read_regular, stamp, validate_content, validate_path,
)


__all__ = ["Vault", "RescueVault", "validate_path", "validate_content", "available_space"]

_HASH = re.compile(r"[a-f0-9]{64}")
_PREVIEW_CHARS = 128 * 1024
# Change this namespace whenever admission rules change. Old cache entries must
# not let an unchanged file skip a new privacy check. Omitted names stay hashed.
_CACHE_POLICY = b"source-policy-6\0"
_SPACE_FLOOR = 512 * 1024 * 1024
_SPACE_MARGIN = 4 * 1024 * 1024
_ROOTS: WeakValueDictionary = WeakValueDictionary()
_ROOTS_LOCK = threading.Lock()
_SCHEMA = """
CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS blocks (
    digest TEXT PRIMARY KEY, size INTEGER NOT NULL, compressed BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS snapshots (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT UNIQUE NOT NULL, detail TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS coverage (
    start INTEGER PRIMARY KEY, fingerprint TEXT NOT NULL, dirs TEXT NOT NULL, omitted TEXT NOT NULL
);
-- An unchanged file has one row over any number of snapshots. The end is exclusive.
CREATE TABLE IF NOT EXISTS versions (
    path TEXT NOT NULL, start INTEGER NOT NULL, end INTEGER,
    digest TEXT NOT NULL REFERENCES blocks, mode INTEGER NOT NULL,
    PRIMARY KEY(path, start)
);
CREATE UNIQUE INDEX IF NOT EXISTS current_path ON versions(path) WHERE end IS NULL;
CREATE INDEX IF NOT EXISTS previous_versions ON versions(end, start);
CREATE TABLE IF NOT EXISTS cache (
    path TEXT PRIMARY KEY, stamp TEXT NOT NULL, digest TEXT, mode INTEGER, exclusion TEXT,
    verified_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS recovery (
    singleton INTEGER PRIMARY KEY CHECK(singleton=1), journal TEXT NOT NULL
);
"""


def _pack(value: object) -> str:
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False, sort_keys=True)


def _folder_binding(root_key: str, folder: tuple[int, int]) -> str:
    return digest(_pack([root_key, folder]).encode())


def _shared_lock(folder: tuple[int, int]):
    with _ROOTS_LOCK:
        return _ROOTS.setdefault(folder, threading.RLock())


def _history(db: sqlite3.Connection, limit: int, offset: int) -> list[dict]:
    if (type(limit) is not int or not 0 <= limit <= 1000
            or type(offset) is not int or not 0 <= offset <= 2**63 - 1):
        raise ValueError("Invalid history page.")
    return [json.loads(row[0]) for row in db.execute(
        "SELECT detail FROM snapshots ORDER BY seq DESC LIMIT ? OFFSET ?", (limit, offset))]


def available_space(directory: Path, required: int = 0) -> int:
    """Keep headroom on the actual target volume. No reservation is written to disk."""
    remaining = shutil.disk_usage(directory).free - _SPACE_FLOOR - _SPACE_MARGIN
    if remaining < required:
        raise OSError(errno.ENOSPC, "storage_full")
    return remaining


class _CaptureBudget:
    """Conservative WAL plus checkpoint estimate, with periodic live free-space checks."""

    def __init__(self, directory: Path):
        self.directory = directory
        self.available = available_space(directory)
        self.estimate = 0
        self.next_check = _SPACE_MARGIN

    def reserve(self, size: int) -> None:
        self.estimate += size
        if self.estimate * 2 > self.available:
            raise OSError(errno.ENOSPC, "storage_full")
        if self.estimate >= self.next_check:
            self.verify()
            self.next_check = self.estimate + _SPACE_MARGIN

    def verify(self) -> None:
        # Pending pages may have reached the WAL. Leave room for the checkpoint.
        available_space(self.directory, self.estimate)


def _utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _metadata(db: sqlite3.Connection, key: str) -> str | None:
    row = db.execute("SELECT value FROM metadata WHERE key=?", (key,)).fetchone()
    return row[0] if row else None


def _latest(db: sqlite3.Connection) -> dict | None:
    row = db.execute("SELECT detail FROM snapshots ORDER BY seq DESC LIMIT 1").fetchone()
    return json.loads(row[0]) if row else None


def _registered_history(db: sqlite3.Connection, checkpoint: str, other_ids: tuple[str, ...]) -> bool:
    """A vault can be ahead of the index after a crash. Find its last known commit."""
    try:
        registered = json.loads(checkpoint)
        anchor = registered.get("id") if isinstance(registered, dict) else None
        if not isinstance(anchor, str) or not re.fullmatch("[0-9a-f]{32}", anchor):
            return False
        rows = db.execute("SELECT detail FROM snapshots WHERE id=? LIMIT 2", (anchor,)).fetchall()
        if len(rows) != 1 or json.loads(rows[0][0]) != registered:
            return False
        return all(isinstance(key, str) and re.fullmatch("[0-9a-f]{32}", key)
                   and not db.execute("SELECT 1 FROM snapshots WHERE id=? LIMIT 1", (key,)).fetchone()
                   for key in other_ids)
    except (ValueError, TypeError, RecursionError):
        return False


def _versions(db: sqlite3.Connection, snapshot_id: str | None = None) -> dict[str, tuple[str, int]]:
    if snapshot_id is not None:
        return _snapshot_index(db, snapshot_id)[0]
    rows = db.execute("SELECT path,digest,mode FROM versions WHERE end IS NULL")
    return {path: (key, mode) for path, key, mode in rows}


def _cleanup_waiting(db):
    """For status only. Journal replay separately verifies every receipt."""
    row = db.execute("SELECT journal FROM recovery WHERE singleton=1").fetchone()
    if row:
        try:
            journal = json.loads(row[0])
            latest = db.execute("SELECT id FROM snapshots ORDER BY seq DESC LIMIT 1").fetchone()
            if (not latest or journal.get("protocol") != 3 or journal.get("committed") != latest[0]
                    or not isinstance(journal["items"], list) or not 0 < len(journal["items"]) <= MAX_ENTRIES):
                return False
            for op in journal["items"]:
                step = _Publication(db, journal["backup"], op)
                step.load()
                if step.record["state"] != "retired" or step.record["snapshot"] != latest[0]:
                    return False
            return True
        except (ValueError, TypeError, AttributeError, KeyError, RecursionError, OverflowError, IndexError):
            pass
    return False


def _snapshot_index(db: sqlite3.Connection, snapshot_id: str) -> tuple[dict, list[str], set[str], dict]:
    """A missing version row must never be interpreted as evidence for a deletion."""
    row = db.execute("SELECT seq,detail FROM snapshots WHERE id=?", (snapshot_id,)).fetchone()
    if not row:
        raise ValueError("Snapshot not found in this project.")
    seq = row[0]
    coverage = db.execute("SELECT dirs,omitted,fingerprint FROM coverage WHERE start<=? "
                          "ORDER BY start DESC LIMIT 1", (seq,)).fetchone()
    if not coverage:
        raise ValueError("snapshot_invalid")
    try:
        metadata = json.loads(row[1])
        dirs, missing = json.loads(coverage[0]), json.loads(coverage[1])
    except (ValueError, TypeError, RecursionError):
        raise ValueError("snapshot_invalid") from None
    if (not isinstance(metadata, dict) or metadata.get("id") != snapshot_id
            or any(type(metadata.get(k)) is not int for k in ("files", "directories", "bytes", "skipped"))
            or not isinstance(dirs, list) or not isinstance(missing, list)
            or not 0 <= metadata["files"] <= MAX_ENTRIES - len(dirs)
            or not len(missing) <= metadata["skipped"] <= MAX_ENTRIES
            or not 0 <= metadata["bytes"] <= MAX_PROJECT_BYTES
            or metadata["directories"] != len(dirs)
            or any(not isinstance(p, str) for p in dirs) or dirs != sorted(set(dirs))
            or any(not isinstance(k, str) or not _HASH.fullmatch(k) for k in missing)
            or missing != sorted(set(missing))
            or coverage[2] != digest((_pack(dirs) + _pack(missing)).encode())):
        raise ValueError("snapshot_invalid")
    rows = db.execute("SELECT v.path,v.digest,v.mode,b.size FROM versions v "
                      "LEFT JOIN blocks b ON b.digest=v.digest WHERE v.start<=? AND (v.end IS NULL OR v.end>?) "
                      "ORDER BY v.path LIMIT ?", (seq, seq, metadata["files"] + 1))
    files, total = {}, 0
    for path, key, mode, size in rows:
        if (not isinstance(path, str) or path in files or not isinstance(key, str) or not _HASH.fullmatch(key)
                or type(mode) is not int or not 0 <= mode <= 0o777
                or type(size) is not int or not 0 <= size <= MAX_FILE_BYTES):
            raise ValueError("snapshot_invalid")
        files[path] = (key, mode)
        total += size
    if len(files) != metadata["files"] or total != metadata["bytes"]:
        raise ValueError("snapshot_invalid")
    _check_names(files, dirs)
    folders, omitted = set(dirs), set(missing)
    for path in [*dirs, *files]:
        if ("/" in path and path.rpartition("/")[0] not in folders) or _omitted(path, omitted):
            raise ValueError("snapshot_invalid")
    return files, dirs, omitted, metadata


def _omitted(path: str, boundaries: set[str]) -> bool:
    """An excluded file in an older snapshot is unknown, never evidence of deletion."""
    parts = path_key(path).split("/")
    return any(digest("/".join(parts[:i]).encode()) in boundaries for i in range(1, len(parts) + 1))


def _check_names(files, directories, other_files=(), other_dirs=()) -> None:
    """A case-only rename must never become an independently actionable deletion."""
    seen = {}
    for paths, folder in ((files, False), (directories, True), (other_files, False), (other_dirs, True)):
        for path in paths:
            entry = (path, folder)
            # Include names that can share a Windows uppercase spelling even
            # when Unicode casefold() alone keeps them distinct.
            if seen.setdefault(path_key(path).upper(), entry) != entry:
                raise ValueError("snapshot_alias")


def _check_snapshot_paths(files, directories, paths) -> None:
    # Check the selected spelling and all of its parent names even for a
    # direct API call that did not come from this version of the comparison.
    parents = set()
    for path in paths:
        parent = path.rpartition("/")[0]
        while parent:
            parents.add(parent)
            parent = parent.rpartition("/")[0]
    _check_names(files, directories, paths, parents)


class _RestrictedBlock(Excluded):
    """An intact block rejected only by the current content privacy policy."""

    def __init__(self, size: int):
        super().__init__("sensitive_content")
        self.size = size


def _block(db: sqlite3.Connection, key: str) -> tuple | None:
    return db.execute("SELECT size,compressed FROM blocks WHERE digest=? "
                      "AND typeof(compressed)='blob' AND length(compressed)<=?",
                      (key, MAX_FILE_BYTES + 65536)).fetchone()


def _unpack_block(row: tuple | None) -> bytes:
    if not row or type(row[0]) is not int or not 0 <= row[0] <= MAX_FILE_BYTES:
        raise ValueError("Snapshot data unavailable.")
    try:
        decoder = zlib.decompressobj()
        content = decoder.decompress(row[1], row[0] + 1)
    except zlib.error:
        raise ValueError("Snapshot data failed integrity verification.") from None
    if len(content) != row[0] or not decoder.eof or decoder.unused_data:
        raise ValueError("Snapshot data failed integrity verification.")
    return content


def _content(db: sqlite3.Connection, key: str) -> bytes:
    if not isinstance(key, str) or not _HASH.fullmatch(key):
        raise ValueError("Invalid content identifier.")
    content = _unpack_block(_block(db, key))
    if digest(content) != key:
        raise ValueError("Snapshot data failed integrity verification.")
    try:
        decode_source(content)
    except Excluded as exc:
        if exc.reason != "sensitive_content":
            raise
        # A legacy rescue can count these bytes towards the original total.
        # Never return the contents, even to a caller preparing a new copy.
        raise _RestrictedBlock(len(content)) from None
    return content


def _admit_block(db: sqlite3.Connection, budget: _CaptureBudget | None,
                 raw: bytes, verified: set[str]) -> str:
    """Only freshly read, admitted bytes can heal the exact same content address."""
    key = digest(raw)
    if key in verified:
        return key
    decode_source(raw)
    if not budget:
        return key
    row = _block(db, key)
    if row is not None:
        try:
            if _unpack_block(row) == raw:
                verified.add(key)
                return key
        except ValueError:
            pass  # Malformed local block. The caller still has the original bytes.
    compressed = zlib.compress(raw, 3)
    budget.reserve(len(compressed) + 512)
    db.execute("INSERT INTO blocks VALUES(?,?,?) ON CONFLICT(digest) DO UPDATE "
               "SET size=excluded.size,compressed=excluded.compressed", (key, len(raw), compressed))
    verified.add(key)
    return key


@dataclass
class _Scan:
    files: dict[str, tuple[str, int]] = field(default_factory=dict)
    skipped: Counter = field(default_factory=Counter)
    excluded: set[str] = field(default_factory=set)
    directories: list[str] = field(default_factory=list)
    size: int = 0

    def blocked(self, path: str) -> bool:
        parts = path.split("/")
        return any(path_key("/".join(parts[:n])) in self.excluded for n in range(1, len(parts) + 1))

    def skip(self, path: str, reason: str) -> None:
        self.skipped[reason] += 1
        self.excluded.add(path_key(path))

    def add(self, path: str, key: str, mode: int, size: int) -> None:
        self.size += size
        if self.size > MAX_PROJECT_BYTES:
            raise ValueError("Source exceeds the project size limit. Exclude generated files.")
        self.files[path] = (key, mode)


def _publishing_deletions(db, rules):
    """Only the final Windows snapshot can see witnesses from the active write."""
    row = db.execute("SELECT journal FROM recovery WHERE singleton=1").fetchone()
    if not row:
        return {}
    log = json.loads(row[0])
    if (log.get("protocol") != 3 or "committed" in log
            or log.get("ignore") != _Publication.PREFIX + rules.fingerprint):
        raise ValueError("pending_recovery")
    parked = {}
    for op in log["items"]:
        if op["after"] is not None:
            continue
        step = _Publication(db, log["backup"], op)
        step.load()
        if (step.record["state"] != "published" or not step.record.get("parked")
                or not re.fullmatch("[0-9a-f]{32}", op["nonce"])):
            raise ValueError("pending_recovery")
        parent = rules.check(op["path"]).rpartition("/")
        parked[parent[0] + parent[1] + TEMP_PREFIX + op["nonce"]] = step
    return parked


def _candidates(root: Path, rules: IgnoreRules, result: _Scan,
                parked: dict) -> Iterator[tuple[str, Path, os.stat_result]]:
    """Reject excluded paths and unsafe file types before scheduling any reads."""
    directory_stack = [(root, "")]
    device = directory_identity(root)[0]
    seen: set[str] = set()
    count = 0
    while directory_stack:
        folder, prefix = directory_stack.pop()
        if directory_identity(folder)[0] != device:
            raise ValueError("The project contains a nested filesystem.")
        with os.scandir(folder) as iterator:
            for item in iterator:
                relative = prefix + item.name
                # A deletion holds the original until the batch commits. It
                # belongs to neither the final tree nor its exclusion counts.
                # Leave every unrelated lookalike under the usual policy.
                removal = parked.pop(relative, None)
                if removal is not None:
                    removal.verify_parked(folder / item.name)
                    continue
                count += 1
                if count > MAX_ENTRIES:
                    raise ValueError("Project exceeds the entry limit. Exclude generated directories.")
                try:
                    rules.check_entry(relative)
                    name_key = path_key(relative)
                    if name_key in seen:
                        raise ValueError("File names differ only in case or Unicode normalization.")
                    seen.add(name_key)
                    info = item.stat(follow_symlinks=False)
                    if is_link(info):
                        raise Excluded("link_or_special")
                    if stat.S_ISDIR(info.st_mode):
                        rules.check_directory(folder / item.name)
                        result.directories.append(relative)
                        directory_stack.append((folder / item.name, relative + "/"))
                        continue
                    check_regular(info)
                    if info.st_size > MAX_FILE_BYTES:
                        raise Excluded("too_large")
                    # Windows DirEntry returns zero identity fields. Use the actual
                    # file record when detecting replacements and multiple links.
                    path = folder / item.name
                    if os.name == "nt":
                        info = path.lstat()
                        check_regular(info)
                    yield relative, path, info
                except Excluded as exc:
                    result.skip(relative, exc.reason)
    if parked:
        raise ValueError("pending_recovery")


def _scan(root: Path, db: sqlite3.Connection, rules: IgnoreRules,
          *, budget: _CaptureBudget | None, force: bool) -> _Scan:
    cache = {}
    if budget:
        cache = {p: (s, key, mode, skip, at) for p, s, key, mode, skip, at in db.execute(
            "SELECT path,stamp,digest,mode,exclusion,verified_at FROM cache")}
    now = int(time.time())
    result = _Scan()
    pending = deque()
    verified = set()
    queued_bytes = 0

    def consume() -> None:
        nonlocal queued_bytes
        relative, cache_key, prior, size, job = pending.popleft()
        queued_bytes -= size
        try:
            raw, info = job.result()
        except Excluded as exc:
            result.skip(relative, exc.reason)
            if budget:
                db.execute("DELETE FROM cache WHERE path=?", (cache_key,))
            return
        mode = info.st_mode & 0o777
        try:
            key = _admit_block(db, budget, raw, verified)
        except Excluded as exc:
            key, exclusion = None, exc.reason
            result.skip(relative, exclusion)
        else:
            exclusion = None
            result.add(relative, key, mode, info.st_size)
        if budget:
            budget.reserve(768)  # scan cache and index entry
            marker = stamp(info)
            checked = int(time.time())
            # The scan may have taken seconds. Include writes near the start
            # and during it. When a repeated stamp concealed a change, keep
            # checking that path until one pass observes stable content.
            recent = now - 2 <= info.st_mtime_ns // 1_000_000_000 <= checked + 2
            collision = prior and prior[0] == marker and (prior[1], prior[3]) != (key, exclusion)
            db.execute("INSERT OR REPLACE INTO cache VALUES(?,?,?,?,?,?)",
                       (cache_key, marker, key, mode, exclusion, 0 if recent or collision else checked))

    # Cold Windows opens can block for milliseconds. Keep a small amount of I/O
    # in flight while one owner validates content and writes the transaction.
    parked = _publishing_deletions(db, rules) if os.name == "nt" and budget is not None and force else {}
    with ThreadPoolExecutor(max_workers=6, thread_name_prefix="source-read") as pool:
        for relative, path, info in _candidates(root, rules, result, parked):
            cache_key = digest(_CACHE_POLICY + relative.encode())
            prior = cache.pop(cache_key, None)
            # NTFS creation time can survive an in-place edit. Stagger byte
            # rechecks even when size and modification time were preserved.
            ttl = 120 + zlib.crc32(relative.encode()) % 120
            # A zero verification time explicitly requests another byte check.
            if (prior and not force and prior[4] > 0 and stamp(info) == prior[0]
                    and 0 <= now - prior[4] < ttl):
                _, key, mode, exclusion, _ = prior
                if exclusion:
                    result.skip(relative, exclusion)
                else:
                    result.add(relative, key, mode, info.st_size)
                continue
            while pending and (len(pending) >= 12 or queued_bytes + info.st_size > 8 * 1024 * 1024):
                consume()
            pending.append((relative, cache_key, prior, info.st_size, pool.submit(read_regular, path)))
            queued_bytes += info.st_size
        while pending:
            consume()
    if budget:
        budget.reserve(256 * len(cache))
        db.executemany("DELETE FROM cache WHERE path=?", ((p,) for p in cache))
    rules.verify_directories()
    if IgnoreRules(root).fingerprint != rules.fingerprint:
        raise ValueError("The project exclusion rules changed. Retry the operation.")
    return result


class _Publication:
    """One durable witness per operation. A matching digest alone proves no ownership."""

    PREFIX = "publication-v2:"

    def __init__(self, db, backup, op):
        self.db, self.op = db, op
        self.key = self.PREFIX + op["nonce"]
        self.binding = digest(_pack([backup, op]).encode())
        self.record = {"state": "planned", "directories": {}}

    def encoded(self) -> str:
        # Bind the receipt to the exact backup, operation and state. Detect a
        # missing/swapped/partially corrupted row before attempting any undo.
        return _pack([digest(_pack([self.binding, self.record]).encode()), self.record])

    def load(self) -> None:
        value = _metadata(self.db, self.key)
        _, self.record = json.loads(value)
        if (self.encoded() != value or self.record["state"] not in
                ("planned", "reserved", "prepared", "collision", "unconfirmed", "published", "settled",
                 "retired")):
            raise ValueError("pending_recovery")
        for path, proof in self.record["directories"].items():
            if not self.op["path"].startswith(validate_path(path) + "/") or len(proof) != 3 or not proof[1]:
                raise ValueError("pending_recovery")

    def _save(self, state: str) -> None:
        # Each transition commits separately with synchronous=FULL. In
        # particular, never commit the final snapshot from a callback.
        if self.db.in_transaction:
            raise ValueError("pending_recovery")
        self.record["state"] = state
        with self.db:
            if self.db.execute("UPDATE metadata SET value=? WHERE key=?",
                               (self.encoded(), self.key)).rowcount != 1:
                raise ValueError("pending_recovery")

    @staticmethod
    def _file_stamp(info):
        if info is None:
            return None
        check_regular(info)
        if not info.st_ino or info.st_nlink != 1:
            raise ValueError("pending_recovery")
        return stamp(info)

    def observe(self, event, parent, current, staged):
        state = self.record["state"]
        if event == "directory" and state == "planned":
            if not current.st_ino or not self.op["path"].startswith(validate_path(parent) + "/"):
                raise ValueError("pending_recovery")
            self.record["directories"][parent] = folder_proof(current)
            self._save(state)
            return
        if event == "reserved" and state == "planned" and os.name == "nt":
            if not parent[1] or self.op["after"] is None:
                raise ValueError("pending_recovery")
            self.record.update(parent=list(parent), reservation=windows_proof(staged))
        elif event == "prepared" and state in ("planned", "reserved"):
            if (not parent[1] or (current is None) != (self.op["before"] is None)
                    or (staged is None) != (self.op["after"] is None)):
                raise ValueError("pending_recovery")
            if os.name == "nt":
                if staged is None:
                    self.record["parked"] = windows_proof(current)
                elif (state != "reserved" or self.record["parent"] != list(parent)
                      or self.record["reservation"] != windows_proof(staged)):
                    raise ValueError("pending_recovery")
            self._file_stamp(current)
            self.record.update(parent=list(parent), temporary=self._file_stamp(staged),
                               staged_id=list(identity(staged)) if staged is not None else None)
        elif event == "unconfirmed" and state in ("prepared", "published"):
            if list(parent) != self.record["parent"]:
                raise ValueError("pending_recovery")
        elif state == "prepared" and list(parent) == self.record["parent"]:
            if event == "published":
                if (list(identity(current)) if current is not None else None) != self.record["staged_id"]:
                    raise ValueError("pending_recovery")
                self.record["final"] = self._file_stamp(current)
            elif event != "collision" or self.op["before"] is not None:
                raise ValueError("pending_recovery")
        else:
            raise ValueError("pending_recovery")
        self._save(event)

    def _verify(self, parent, current):
        if (self.record["state"] != "published" or list(parent) != self.record["parent"]
                or self._file_stamp(current) != self.record["final"]):
            raise ValueError("pending_recovery")

    def verify(self, files: ProjectFiles):
        target = files.target(self.op["path"])
        try:
            info = target.lstat()
        except FileNotFoundError:
            info = None
        self._verify(directory_identity(target.parent), info)

    def _undo_check(self, event, parent, current, staged):
        if os.name == "nt" and event in ("reserved", "prepared"):
            if list(parent) != self.record["parent"]:
                raise ValueError("pending_recovery")
            if event == "reserved":
                self.record["undo_reservation"] = windows_proof(staged)
                self._save("published")
                return
            if staged is not None and windows_proof(staged) != self.record.get("undo_reservation"):
                raise ValueError("pending_recovery")
        if event == "prepared":
            # Recheck under the writer's pinned parent just before mutation.
            self._verify(parent, current)
            if os.name == "nt" and staged is None:
                self.record["undo_parked"] = windows_proof(current)
                self._save("published")

    def _clean_reservation(self, files, target, *, undo=False):
        """Only remove a single-link sibling with the committed identity AND bytes."""
        sibling = target.with_name(TEMP_PREFIX + self.op["nonce"] + ("-undo" if undo else ""))
        try:
            sibling.lstat()
        except FileNotFoundError:
            return False
        raw, info = read_regular(sibling)
        if undo and "undo_parked" in self.record:
            matched = windows_proof(info) == self.record["undo_parked"]
            expected = self.op["after"]
        else:
            key = "undo_reservation" if undo else "reservation"
            matched = windows_proof(info) == self.record[key]
            expected = self.op["before" if undo else "after"]
        if not matched or digest(raw) != expected:
            raise ValueError("pending_recovery")
        files.cleanup_entry(sibling, self._file_stamp(info), content_key=expected, owner=self.record["parent"])
        return True

    def _confirm_interruption(self, target, actual, removed_staging):
        # A v2 receipt or a byte-identical competitor is never enough. A v3
        # Windows rename carries the independently reserved identity to the
        # target. Check both names, the parent, metadata and exact content.
        if (os.name != "nt" or removed_staging or "reservation" not in self.record
                or actual is None or actual != self.op["after"]):
            raise ValueError("pending_recovery")
        data, info = read_regular(target)
        if (digest(data) != actual or self.record["reservation"] != windows_proof(info)
                or self.record["staged_id"] != list(identity(info))
                or list(directory_identity(target.parent)) != self.record["parent"]):
            raise ValueError("pending_recovery")
        try:
            target.with_name(TEMP_PREFIX + self.op["nonce"]).lstat()
        except FileNotFoundError:
            self.record["final"] = self._file_stamp(info)
            self._save("published")
            return
        raise ValueError("pending_recovery")

    def verify_parked(self, sibling):
        if (list(directory_identity(sibling.parent)) != self.record["parent"]
                or windows_proof(sibling.lstat()) != self.record["parked"]):
            raise ValueError("pending_recovery")
        raw, info = read_regular(sibling)
        if windows_proof(info) != self.record["parked"] or digest(raw) != self.op["before"]:
            raise ValueError("pending_recovery")

    def retire(self, files: ProjectFiles, rules: IgnoreRules):
        """Post-commit cleanup may touch a verified sibling, never the final target."""
        target = files.target(rules.check(self.op["path"]))
        parent = self.record["parent"]
        if list(directory_identity(target.parent)) != parent:
            raise ValueError("pending_recovery")
        sibling = target.with_name(TEMP_PREFIX + self.op["nonce"])
        try:
            info = sibling.lstat()
        except FileNotFoundError:
            return  # The previous pass already discarded it.
        if windows_proof(info) != self.record["parked"]:
            raise ValueError("pending_recovery")
        files.cleanup_entry(sibling, self._file_stamp(info), content_key=self.op["before"], owner=parent)

    def rollback(self, files: ProjectFiles, rules: IgnoreRules):
        state = self.record["state"]
        if state == "settled":
            return
        op = self.op
        if state == "planned":
            # A crash while staging may leave bytes with no identity receipt.
            # Never adopt a sibling or even look at the unstarted target.
            try:
                files.target(rules.check(op["path"])).with_name(TEMP_PREFIX + op["nonce"]).lstat()
            except FileNotFoundError:
                return
            raise ValueError("pending_recovery")
        path = rules.check(op["path"])
        target = files.target(path)
        if list(directory_identity(target.parent)) != self.record["parent"]:
            # A replacement folder can make a moved file look like a successful undo.
            raise ValueError("pending_recovery")
        if state == "unconfirmed":
            raise ValueError("pending_recovery")
        removed_staging = False
        if state in ("reserved", "prepared", "collision") and "reservation" in self.record:
            removed_staging = self._clean_reservation(files, target)
            if state == "reserved":
                # The target was never touched. A concurrent owner may have
                # created their own file since the preview.
                self._save("settled")
                return
        elif state in ("prepared", "collision") and self.record["temporary"] is not None:
            try:
                files.cleanup_entry(target.with_name(TEMP_PREFIX + op["nonce"]), self.record["temporary"],
                                    content_key=op["after"], owner=self.record["parent"])
            except FileNotFoundError:
                pass
        if state == "collision":
            return  # Exclusive publication failed. The winning file belongs to someone else.
        if "undo_reservation" in self.record or "undo_parked" in self.record:
            self._clean_reservation(files, target, undo=True)
        if "parked" in self.record:
            try:
                target.with_name(TEMP_PREFIX + op["nonce"]).lstat()
            except FileNotFoundError:
                pass
            else:
                files.undo_removal(path, op["nonce"], self.record["parent"],
                                   self.record["parked"], op["before"])
        actual, _ = files.current(path)
        if actual != op["before"]:
            if state == "prepared":
                self._confirm_interruption(target, actual, removed_staging)
            if self.record["state"] != "published" or actual != op["after"]:
                raise ValueError("pending_recovery")
            self.verify(files)
            raw = None if op["before"] is None else _content(self.db, op["before"])
            with files.publication(self._undo_check, undo=True):
                suffix = "-undo" if os.name == "nt" else ""
                files.write(path, raw, actual, op["mode"], op["nonce"] + suffix)
            if files.current(path)[0] != op["before"]:
                raise ValueError("pending_recovery")
        self._save("settled")


class Vault:
    """A vault is permanently bound to one project root and one private data directory."""

    def __init__(self, root: Path, data: Path, *, project_id: str | None = None,
                 checkpoint: str | None = None, other_ids: tuple[str, ...] = ()):
        root, data = Path(root).absolute(), Path(data).absolute()
        self.project_id = project_id
        self._checkpoint = checkpoint
        self._other_ids = other_ids
        if project_id is not None and not re.fullmatch("[0-9a-f]{32}", project_id):
            raise ValueError("history_mismatch")
        if checkpoint is not None:
            # A missing indexed database must never be replaced by a blank library.
            try:
                check_regular((data / "vault.sqlite3").lstat())
            except FileNotFoundError:
                raise ValueError("history_mismatch") from None
        directory_identity(root)
        self.root = root.resolve(strict=True)
        check_project_root(self.root)
        self.data = data.resolve()
        if self.root.is_relative_to(self.data) or self.data.is_relative_to(self.root):
            raise ValueError("Keep Blackbox storage separate from the protected project.")
        if os.name == "nt" and (self.root.drive.startswith("\\\\") or self.data.drive.startswith("\\\\")):
            raise ValueError("Choose a local project folder.")
        data.mkdir(parents=True, mode=0o700, exist_ok=True)
        self._data_identity = directory_identity(data)
        self._files = ProjectFiles(self.root)
        # Two explicitly selected account scopes can point at the same checkout.
        # They share only this lock, never snapshots, events or app configuration.
        self._root_lock = _shared_lock(self._files.identity)
        self._database = self.data / "vault.sqlite3"
        if not self._database.exists():
            available_space(self.data)
        with self._open(write=True, setup=True) as db:
            self._recover(db)

    @contextmanager
    def _open(self, *, write: bool = False, setup: bool = False) -> Iterator[sqlite3.Connection]:
        self._files.verify()
        if directory_identity(self.data) != self._data_identity:
            raise ValueError("Storage directory changed.")
        with (self._root_lock if write else nullcontext()), (
            writer_lock(self.data / "vault.lock") if write else nullcontext()
        ):
            for suffix in ("", "-wal", "-shm", "-journal"):
                try:
                    check_regular(Path(str(self._database) + suffix).lstat())
                except FileNotFoundError:
                    if not suffix and self._checkpoint is not None:
                        raise ValueError("history_mismatch") from None
                    if not suffix and not setup:
                        raise OSError("Project history is unavailable.") from None
            if not setup or self._checkpoint is not None:
                db = sqlite3.connect(self._database.as_uri() + "?mode=rw", uri=True, timeout=30)
            else:
                db = sqlite3.connect(self._database, timeout=30)
            try:
                db.execute("PRAGMA foreign_keys=ON")
                db.execute("PRAGMA trusted_schema=OFF")
                db.execute("PRAGMA synchronous=FULL")
                if setup:
                    version = db.execute("PRAGMA user_version").fetchone()[0]
                    if version not in (0, 1):
                        raise ValueError("This vault requires a newer Agent Blackbox version.")
                    if version == 0:
                        if self._checkpoint is not None:
                            raise ValueError("history_mismatch")
                        db.execute("PRAGMA journal_mode=WAL")
                        db.executescript(_SCHEMA)
                        with db:
                            db.execute("INSERT OR IGNORE INTO metadata VALUES('binding', ?)", (self._binding(),))
                            if self.project_id is not None:
                                db.execute("INSERT INTO metadata VALUES('project_id', ?)", (self.project_id,))
                            db.execute("PRAGMA user_version=1")
                if _metadata(db, "binding") != self._binding():
                    raise ValueError("This vault belongs to a different project or directory.")
                # Different account registrations can use the exact same checkout.
                # Prove the owner BEFORE replaying any recovery journal.
                if self.project_id is not None:
                    owner = _metadata(db, "project_id")
                    if self._checkpoint is not None and not _registered_history(
                            db, self._checkpoint, self._other_ids):
                        raise ValueError("history_mismatch")
                    if setup:
                        if owner is None:
                            if self._checkpoint is None and (
                                    db.execute("SELECT 1 FROM snapshots LIMIT 1").fetchone()
                                    or db.execute("SELECT 1 FROM recovery LIMIT 1").fetchone()):
                                raise ValueError("history_mismatch")
                            with db:
                                db.execute("INSERT INTO metadata VALUES('project_id', ?)", (self.project_id,))
                            owner = _metadata(db, "project_id")
                    if owner != self.project_id:
                        raise ValueError("history_mismatch")
                if not write:
                    db.execute("PRAGMA query_only=ON")
                    db.execute("BEGIN")
                elif not setup and not self._recover(db):
                    raise ValueError("cleanup_pending" if _cleanup_waiting(db) else "pending_recovery")
                yield db
            finally:
                db.close()

    def _binding(self) -> str:
        return _folder_binding(os.path.normcase(str(self.root)), self._files.identity)

    def capture(self, reason: str = "auto", force: bool = False) -> dict | None:
        """Return None on unchanged polls. A forced capture always creates a checkpoint."""
        with self._open(write=True) as db, db:
            return self._capture(db, reason, force)

    def _capture(self, db: sqlite3.Connection, reason: str, force: bool) -> dict | None:
        budget = _CaptureBudget(self.data)
        rules = IgnoreRules(self.root)
        current = _scan(self.root, db, rules, budget=budget, force=force)
        self._files.verify()
        previous = _versions(db)
        changed = sorted(path for path in current.files.keys() | previous.keys()
                         if current.files.get(path) != previous.get(path))
        git = git_stamp(self.root)
        # Only hashed boundaries are retained for sensitive or skipped names.
        dirs = _pack(sorted(current.directories))
        omissions = _pack(sorted(digest(path.encode("utf-8", "surrogatepass"))
                                  for path in current.excluded))
        structure = digest((dirs + omissions).encode())
        signature = _pack([git, structure, rules.fingerprint, current.skipped])
        if not force and not changed and _metadata(db, "scan") == signature:
            if budget.estimate:
                budget.verify()
            return None
        # End the old version interval, but don't label newly excluded paths
        # as deletions or publish their names in new handoff summaries.
        visible = [path for path in changed if not current.blocked(path)]
        metadata = {
            "id": uuid.uuid4().hex, "at": _utc(), "reason": redact(reason)[:80],
            "files": len(current.files), "changes": len(visible), "paths": visible[:40],
            "paths_omitted": max(len(visible) - 40, 0), "bytes": current.size,
            "directories": len(current.directories), "skipped": sum(current.skipped.values()),
            "skipped_reasons": dict(current.skipped),
            "git": git_status(self.root, self.data, rules, git, current.blocked),
        }
        detail = _pack(metadata)
        budget.reserve(len(detail.encode()) + sum(768 + len(p.encode()) * 2 for p in changed))
        seq = db.execute("INSERT INTO snapshots(id,detail) VALUES(?,?)",
                         (metadata["id"], detail)).lastrowid
        latest = db.execute("SELECT fingerprint FROM coverage ORDER BY start DESC LIMIT 1").fetchone()
        if not latest or latest[0] != structure:
            budget.reserve(len(dirs.encode()) + len(omissions))
            db.execute("INSERT INTO coverage VALUES(?,?,?,?)", (seq, structure, dirs, omissions))
        db.executemany("UPDATE versions SET end=? WHERE path=? AND end IS NULL",
                       ((seq, path) for path in changed if path in previous))
        db.executemany("INSERT INTO versions(path,start,digest,mode) VALUES(?,?,?,?)",
                       ((path, seq, *current.files[path]) for path in changed if path in current.files))
        db.execute("INSERT OR REPLACE INTO metadata VALUES('scan',?)", (signature,))
        budget.verify()
        return metadata

    def indexed(self, checkpoint: str) -> None:
        # Update only after the registry commit. An older backup of this
        # same account is not permitted to rewind an indexed live history.
        self._checkpoint = checkpoint

    def require_queue_history(self, checkpoints) -> None:
        """Bind a legacy unlabelled queue to the selected library before resuming it."""
        with self._open() as db:
            for key in checkpoints:
                if (not isinstance(key, str) or not re.fullmatch("[0-9a-f]{32}", key)
                        or not db.execute("SELECT 1 FROM snapshots WHERE id=? LIMIT 1", (key,)).fetchone()):
                    raise ValueError("history_mismatch")

    def history(self, limit: int = 100, offset: int = 0) -> list[dict]:
        with self._open() as db:
            return _history(db, limit, offset)

    def manifest(self, snapshot_id: str) -> dict[str, str]:
        if not snapshot_id:
            raise ValueError("Choose a stored snapshot.")
        with self._open() as db:
            return {path: key for path, (key, _) in _versions(db, snapshot_id).items()}

    def directories(self, snapshot_id: str) -> list[str]:
        with self._open() as db:
            return _snapshot_index(db, snapshot_id)[1]

    def content(self, key: str) -> bytes:
        with self._open() as db:
            return _content(db, key)

    @contextmanager
    def reader(self) -> Iterator[Callable[[str], bytes]]:
        """Hold one read transaction during materialization; each block is verified."""
        with self._open() as db:
            yield lambda key: _content(db, key)

    def status(self) -> dict:
        with self._open() as db:
            latest = _latest(db)
            return {
                "latest": latest,
                "snapshots": db.execute("SELECT count(*) FROM snapshots").fetchone()[0],
                "skipped": latest["skipped"] if latest else 0,
                "skipped_reasons": latest["skipped_reasons"] if latest else {},
                "pending_recovery": bool(db.execute(
                    "SELECT 1 FROM recovery UNION ALL SELECT 1 FROM metadata WHERE key GLOB ? LIMIT 1",
                    (_Publication.PREFIX + "*",)).fetchone()),
                "cleanup_pending": _cleanup_waiting(db),
                "database_bytes": self._database.stat().st_size,
            }

    def checked_manifest(self) -> dict[str, str]:
        """Fresh hashes for deferred queue reconciliation without Git or a new snapshot."""
        with self._root_lock, self._open() as db:
            if db.execute("SELECT 1 FROM recovery UNION ALL SELECT 1 FROM metadata "
                          "WHERE key GLOB ? LIMIT 1", (_Publication.PREFIX + "*",)).fetchone():
                raise ValueError("pending_recovery")
            current = _scan(self.root, db, IgnoreRules(self.root), budget=None, force=True)
            return {name: values[0] for name, values in current.files.items()}

    def diff(self, snapshot_id: str) -> list[dict]:
        """List visible, restorable actions from today's files to the chosen snapshot."""
        if not snapshot_id:
            raise ValueError("Choose a stored snapshot.")
        with self._root_lock, self._open() as db:
            target, directories, omitted, _ = _snapshot_index(db, snapshot_id)
            rules = IgnoreRules(self.root)
            current = _scan(self.root, db, rules, budget=None, force=True)
            _check_names(target, directories, current.files, current.directories)
            result = []
            for path in sorted(current.files.keys() | target.keys()):
                if path not in current.files and (rules.excludes(path) or current.blocked(path)):
                    continue
                if path not in target and _omitted(path, omitted):
                    continue
                before = current.files.get(path, (None,))[0]
                after = target.get(path, (None,))[0]
                if before == after:
                    continue
                kind = "added" if before is None else "deleted" if after is None else "modified"
                result.append({"path": path, "kind": kind, "before": before, "after": after})
            return result

    def preview(self, snapshot_id: str, path: str) -> dict:
        with self._root_lock, self._open() as db:
            IgnoreRules(self.root).check(path)
            before, _ = self._files.read(path)
            files, directories, omitted, _ = _snapshot_index(db, snapshot_id)
            if _omitted(path, omitted):
                raise ValueError("This file was outside the snapshot's coverage.")
            _check_snapshot_paths(files, directories, [path])
            target = files.get(path, (None,))[0]
            new = decode_source(_content(db, target)) if target is not None else None
        old = decode_source(before) if before is not None else None
        return {
            "path": path, "before": old[:_PREVIEW_CHARS] if old is not None else None,
            "after": new[:_PREVIEW_CHARS] if new is not None else None,
            "before_hash": digest(before) if before is not None else None, "after_hash": target,
            "truncated": any(len(text or "") > _PREVIEW_CHARS for text in (old, new)),
            "binary": False,
        }

    @staticmethod
    def _check_selection(paths: list[str], expected: dict) -> None:
        if not isinstance(paths, list) or not paths or not isinstance(expected, dict):
            raise ValueError("Choose one or more files from the preview.")
        aliases = {path_key(validate_path(path)) for path in paths}
        if len(aliases) != len(paths) or set(expected) != set(paths):
            raise ValueError("The selected files differ from the confirmed preview.")
        if any(value is not None and (not isinstance(value, str) or not _HASH.fullmatch(value))
               for value in expected.values()):
            raise ValueError("The preview contains an invalid file identifier.")
        for key in aliases:
            parts = key.split("/")
            if any("/".join(parts[:i]) in aliases for i in range(1, len(parts))):
                raise ValueError("A file conflicts with a directory. Resolve the conflict first.")

    def restore(self, snapshot_id: str, paths: list[str], expected: dict) -> dict:
        """Apply only the exact paths and before-hashes the user reviewed."""
        self._check_selection(paths, expected)
        if not snapshot_id:
            raise ValueError("Choose a stored snapshot.")
        with self._open(write=True) as db:
            target, directories, omitted, _ = _snapshot_index(db, snapshot_id)
            _check_snapshot_paths(target, directories, paths)
            if any(_omitted(path, omitted) for path in paths):
                raise ValueError("A selected file was outside the snapshot's coverage.")
            desired = {path: target.get(path, (None, None)) for path in paths}
            return self._apply(db, desired, expected, "restore", {})

    def apply_changes(self, changes: dict[str, bytes | None], expected: dict,
                      reason: str = "merge", *, expected_manifest: dict[str, str] | None = None) -> dict:
        """Apply reviewed scheduler output through the same guarded transaction."""
        if not isinstance(changes, dict):
            raise ValueError("The proposed file set is invalid.")
        if expected_manifest is not None:
            if type(expected_manifest) is not dict:
                raise ValueError("review_drift")
            expected_manifest = expected_manifest.copy()
        self._check_selection(list(changes), expected)
        desired = {}
        new_content = {}
        for path, content in changes.items():
            if content is None:
                desired[path] = (None, None)
            else:
                validate_content(path, content)
                key = digest(content)
                new_content[key] = content
                desired[path] = (key, None)
        with self._open(write=True) as db:
            return self._apply(db, desired, expected, reason, new_content, expected_manifest)

    def _apply(self, db: sqlite3.Connection, desired: dict, expected: dict, reason: str,
               new_content: dict[str, bytes], expected_manifest: dict[str, str] | None = None) -> dict:
        """Commit a backup and undo log *before* touching any project file."""
        rules = IgnoreRules(self.root)
        operations = []
        write_size = 0
        for path, (key, mode) in sorted(desired.items()):
            rules.check(path)
            before, previous_mode = self._files.current(path)
            if before != expected[path]:
                if expected_manifest is not None:
                    raise ValueError("review_drift")
                raise ValueError("A file changed after preview. Review the changes again.")
            if before == key:
                continue
            if os.name == "nt" and before is not None:
                info = self._files.target(path).lstat()
                if info.st_file_attributes & stat.FILE_ATTRIBUTE_READONLY:
                    raise PermissionError("This file is read-only. No changes were applied.")
            if key is not None:
                raw = new_content[key] if key in new_content else _content(db, key)
                write_size += len(raw)
                if write_size > MAX_PROJECT_BYTES:
                    raise ValueError("Too many bytes for one operation.")
            operations.append({
                "path": path, "before": before, "after": key,
                "mode": previous_mode, "new_mode": mode if mode is not None else previous_mode,
                "nonce": uuid.uuid4().hex,
            })
        if not operations:
            raise ValueError("No changes remain to apply.")
        # One previous file may need sibling staging during rollback. A merge
        # also needs space to record the new proposal on the library volume.
        target_space = write_size + MAX_FILE_BYTES
        library_space = 2 * sum(map(len, new_content.values()))
        shared = self._files.identity[0] == self._data_identity[0]
        available_space(self.root, target_space)
        available_space(self.data, library_space + (target_space if shared else 0))
        with db:
            backup = self._capture(db, "before-" + reason, True)
            originals, directories, _, _ = _snapshot_index(db, backup["id"])
            if expected_manifest is not None and {p: item[0] for p, item in originals.items()} != expected_manifest:
                raise ValueError("review_drift")
            _check_snapshot_paths(originals, directories, desired)
            for op in operations:
                if originals.get(op["path"], (None,))[0] != op["before"]:
                    raise ValueError("The backup differs from the preview. No files were changed.")
                if op["before"] is not None:
                    _content(db, op["before"])  # Verify old, possibly deduplicated bytes.
            # Prefix the policy fingerprint so an older binary also refuses to
            # replay this journal using its former digest-only rollback.
            steps = [_Publication(db, backup["id"], op) for op in operations]
            log = {"protocol": 3 if os.name == "nt" else 2, "backup": backup["id"], "items": operations,
                   "ignore": _Publication.PREFIX + rules.fingerprint}
            journal = _pack(log)
            available_space(self.data, 2 * len(journal.encode()) + len(steps) * 2048
                            + library_space + (target_space if shared else 0))
            db.execute("INSERT INTO recovery VALUES(1,?)", (journal,))
            db.executemany("INSERT INTO metadata VALUES(?,?)", ((s.key, s.encoded()) for s in steps))

        try:
            # The safety snapshot may have consumed some of the target volume.
            # Recheck before publishing. Recovery never waits for the reserve.
            available_space(self.data, library_space + (target_space if shared else 0))
            checked = 0
            for index, op in enumerate(operations):
                key = op["after"]
                raw = None if key is None else (new_content[key] if key in new_content else _content(db, key))
                if index % 128 == 0 or checked >= _SPACE_MARGIN:
                    available_space(self.root, target_space)
                    checked = 0
                current_rules = IgnoreRules(self.root)
                if current_rules.fingerprint != rules.fingerprint:
                    raise ValueError("Exclusions changed during the file operation.")
                current_rules.check(op["path"])
                with self._files.publication(steps[index].observe):
                    self._files.write(op["path"], raw, op["before"], op["new_mode"], op["nonce"])
                steps[index].verify(self._files)
                if raw is not None:
                    target_space -= len(raw)
                    checked += len(raw)
            with db:
                after = self._capture(db, reason, True)
                verified = _versions(db, after["id"])
                for step in steps:
                    op = step.op
                    if verified.get(op["path"], (None,))[0] != op["after"]:
                        raise ValueError("File contents changed during application.")
                    step.verify(self._files)
                if expected_manifest is not None:
                    # A dependency outside the selection may have changed after
                    # the backup. Keep the undo journal until the entire covered
                    # tree matches the reviewed base plus this selection.
                    expected_after = expected_manifest.copy()
                    for op in operations:
                        if op["after"] is None:
                            expected_after.pop(op["path"], None)
                        else:
                            expected_after[op["path"]] = op["after"]
                    if {p: item[0] for p, item in verified.items()} != expected_after:
                        raise ValueError("review_drift")
                # Publish the snapshot and change the recovery direction in
                # ONE durable transaction. Until then every removed Windows
                # file is still available, even if the next write is refused.
                retained = [step for step in steps if "parked" in step.record]
                if retained:
                    for step in retained:
                        step.record.update(state="retired", snapshot=after["id"])
                    db.executemany("UPDATE metadata SET value=? WHERE key=?",
                                   ((s.encoded(), s.key) for s in retained))
                    db.executemany("DELETE FROM metadata WHERE key=?",
                                   ((s.key,) for s in steps if "parked" not in s.record))
                    final_log = dict(log, committed=after["id"], items=[s.op for s in retained])
                    db.execute("UPDATE recovery SET journal=? WHERE singleton=1", (_pack(final_log),))
                else:
                    db.executemany("DELETE FROM metadata WHERE key=?", ((s.key,) for s in steps))
                    db.execute("DELETE FROM recovery")
        except BaseException:
            # The backup and undo journal have committed. If rollback cannot
            # finish, never tell the user that a comparison refresh is enough.
            try:
                recovered = self._recover(db)
            except (OSError, sqlite3.Error, ValueError):
                recovered = False
            if not recovered:
                raise ValueError("pending_recovery") from None
            raise
        receipt = {"backup": backup, "snapshot": after, "restored": len(operations)}
        if retained and not self._recover(db):
            # The reviewed bytes and snapshot are already durable. In
            # particular, the scheduler must account for a partial merge.
            receipt["cleanup_pending"] = True
        return receipt

    def _recover(self, db: sqlite3.Connection) -> bool:
        """Undo only proven publications, retaining ambiguous work for safe recovery."""
        errors = (OSError, sqlite3.Error, ValueError, TypeError, KeyError, AttributeError,
                  IndexError, OverflowError, RecursionError)
        try:
            row = db.execute("SELECT journal FROM recovery WHERE singleton=1").fetchone()
            receipts = db.execute("SELECT count(*) FROM metadata WHERE key GLOB ?",
                                  (_Publication.PREFIX + "*",)).fetchone()[0]
            if row is None:
                return receipts == 0
            journal = json.loads(row[0])
            legacy = "protocol" not in journal
            rules = IgnoreRules(self.root)
            prefix = "" if legacy else _Publication.PREFIX
            items = journal["items"]
            # Undo is still bound to the original policy. A committed batch
            # may only retire the exact originals, each rechecked under the
            # current rules. An unrelated policy edit must not wedge cleanup.
            committed = os.name == "nt" and journal.get("protocol") == 3 and "committed" in journal
            if (not isinstance(journal["ignore"], str) or not journal["ignore"].startswith(prefix)
                    or not _HASH.fullmatch(journal["ignore"][len(prefix):])
                    or (not committed and journal["ignore"] != prefix + rules.fingerprint)
                    or not isinstance(items, list) or not 0 < len(items) <= MAX_ENTRIES
                    or (not legacy and journal["protocol"] not in ((2, 3) if os.name == "nt" else (2,)))
                    or receipts != (0 if legacy else len(items))):
                return False
            backup = _versions(db, journal["backup"])
            self._check_selection([op["path"] for op in items], {op["path"]: op["before"] for op in items})
            steps = []
            for op in items:
                path = op["path"]
                if (not re.fullmatch("[0-9a-f]{32}", op["nonce"])
                        or backup.get(path, (None,))[0] != op["before"]):
                    return False
                if legacy:
                    # Legacy journals contain the whole plan with no evidence
                    # that any one item was published. Never infer a write.
                    target = self._files.target(rules.check(path))
                    try:
                        target.with_name(TEMP_PREFIX + op["nonce"]).lstat()
                    except FileNotFoundError:
                        pass
                    else:
                        return False
                    if self._files.current(path)[0] != op["before"]:
                        return False
                else:
                    step = _Publication(db, journal["backup"], op)
                    step.load()
                    steps.append(step)
            if len({s.key for s in steps}) != len(steps):
                return False
            if "committed" in journal or any(s.record["state"] == "retired" for s in steps):
                # No code below this branch may undo a committed batch, even
                # when some cleanup already ran before a second interruption.
                snapshot = journal["committed"]
                if (os.name != "nt" or journal["protocol"] != 3 or not steps
                        or not isinstance(snapshot, str) or snapshot == journal["backup"]):
                    return False
                versions = _versions(db, snapshot)
                for step in steps:
                    if (step.record["state"] != "retired" or step.record["snapshot"] != snapshot
                            or not step.record["parked"] or step.op["after"] is not None
                            or step.op["before"] is None or step.op["path"] in versions):
                        return False
                for step in steps:
                    rules.check(step.op["path"])
                for step in steps:
                    step.retire(self._files, rules)
                with db:
                    db.executemany("DELETE FROM metadata WHERE key=?", ((s.key,) for s in steps))
                    db.execute("DELETE FROM recovery")
                return True
            if os.name == "nt" and not legacy and journal["protocol"] == 2:
                # A v2 prepared record cannot prove an unacknowledged rename.
                # Leave ambiguous legacy transactions intact. For an actual
                # replay, fence off older readers before writing v3 undo data.
                for step in steps:
                    if (step.record["state"] == "prepared"
                            and self._files.current(rules.check(step.op["path"]))[0] != step.op["before"]):
                        return False
                if any(s.record["state"] == "published" for s in steps):
                    with db:
                        upgraded = _pack(dict(journal, protocol=3))
                        db.execute("UPDATE recovery SET journal=? WHERE singleton=1", (upgraded,))
        except errors:
            return False

        complete = True
        created = {}
        for step in reversed(steps):
            try:
                step.rollback(self._files, rules)
                created.update(step.record["directories"])
            except errors:
                complete = False
        if not complete:
            return False
        for path in sorted(created, key=lambda d: (d.count("/"), d), reverse=True):
            try:
                self._files.cleanup_entry(self._files.target(rules.check(path)), created[path], folder=True)
            except (OSError, ValueError):
                # A replaced or occupied directory is no longer ours to remove.
                pass
        with db:
            db.executemany("DELETE FROM metadata WHERE key=?", ((s.key,) for s in steps))
            db.execute("DELETE FROM recovery")
        return True

    def prune(self, keep: int) -> dict:
        """Explicit retention, never automatic. Reclaim only unreferenced blocks."""
        if type(keep) is not int or keep < 1:
            raise ValueError("Keep at least one snapshot.")
        with self._open(write=True) as db, db:
            row = db.execute("SELECT seq FROM snapshots ORDER BY seq DESC LIMIT 1 OFFSET ?",
                             (keep - 1,)).fetchone()
            if not row:
                return {"snapshots": 0, "blocks": 0}
            removed = db.execute("DELETE FROM snapshots WHERE seq<?", row).rowcount
            db.execute("DELETE FROM versions WHERE end<=?", row)
            db.execute("DELETE FROM coverage WHERE start < "
                       "(SELECT max(start) FROM coverage WHERE start <= ?)", row)
            blocks = db.execute("DELETE FROM blocks WHERE digest NOT IN (SELECT digest FROM versions)").rowcount
            return {"snapshots": removed, "blocks": blocks}


def _archive_parts(database: Path) -> dict[Path, str]:
    """Do not pass a linked, shared, offline or hot rollback file to SQLite."""
    parts = {}
    for suffix in ("", "-wal", "-shm", "-journal"):
        path = database.with_name(database.name + suffix)
        try:
            info = path.lstat()
        except FileNotFoundError:
            if not suffix:
                raise
            continue
        check_regular(info)
        if (info.st_nlink != 1 or getattr(info, "st_file_attributes", 0) & (
                stat.FILE_ATTRIBUTE_OFFLINE | 0x00040000 | 0x00400000)):
            raise ValueError("rescue_unavailable")
        if suffix == "-journal" and info.st_size:
            raise ValueError("rescue_unavailable")
        if not suffix or (suffix == "-wal" and info.st_size):
            parts[path] = stamp(info)
    return parts


@contextmanager
def _archive_uri(database: Path) -> Iterator[str]:
    """An immutable read needs no sidecars. Never ignore a committed WAL."""
    before = _archive_parts(database)
    if len(before) == 1:
        yield database.as_uri() + "?mode=ro&immutable=1"
    else:
        # SQLite can rebuild a WAL index even on a read-only database. Let it
        # create that index only on a private copy, never alongside the original.
        scratch = database.parent.parent
        sizes = {p: p.lstat().st_size for p in before}
        available_space(scratch, sum(sizes.values()) + max(sizes.values()) // 32)
        with tempfile.TemporaryDirectory(prefix=".vault-read-", dir=scratch) as tmp:
            for path, size in sizes.items():
                with path.open("rb") as source, (Path(tmp) / path.name).open("xb") as target:
                    opened = os.fstat(source.fileno())
                    check_regular(opened)
                    if identity(opened) != identity(path.lstat()) or opened.st_size != size:
                        raise ValueError("rescue_unavailable")
                    while size:
                        block = source.read(min(size, 1024 * 1024))
                        if not block:
                            raise ValueError("rescue_unavailable")
                        target.write(block)
                        size -= len(block)
                    if stamp(os.fstat(source.fileno())) != stamp(opened):
                        raise ValueError("rescue_unavailable")
            if _archive_parts(database) != before:
                raise ValueError("rescue_unavailable")
            yield (Path(tmp) / database.name).as_uri() + "?mode=ro"
    if _archive_parts(database) != before:
        raise ValueError("rescue_unavailable")


@dataclass
class _RescuePlan:
    files: dict[str, str]
    directories: list[str]
    summary: dict
    policy_scope: str

    @classmethod
    def load(cls, db: sqlite3.Connection, snapshot_id: str):
        """Check the entire archive, including entries now withheld from a copy."""
        if not isinstance(snapshot_id, str) or not re.fullmatch("[a-f0-9]{32}", snapshot_id):
            raise ValueError("rescue_unavailable")
        records, dirs, _, metadata = _snapshot_index(db, snapshot_id)
        files, restricted = {}, {}
        for path, (key, _) in records.items():
            try:
                validate_path(path)
            except Excluded as exc:
                # Only a recognized export or agent log can use this exception.
                # Unsafe components, private directories and aliases stay fatal.
                if exc.reason != "sensitive_path" or not _agent_log_path(path):
                    raise
                restricted[path] = (key, exc.reason)
            files[path] = key
        for path in dirs:
            validate_path(path)
        total = size = 0
        eligible = {}
        for path, key in files.items():
            try:
                length = len(_content(db, key))
            except _RestrictedBlock as exc:
                length = exc.size
                restricted[path] = (key, exc.reason)
            total += length
            if total > MAX_PROJECT_BYTES:
                raise ValueError("rescue_unavailable")
            if path not in restricted:
                eligible[path] = key
                size += length
        if total != metadata["bytes"]:
            raise ValueError("rescue_unavailable")
        summary = {"snapshot": snapshot_id, "files": len(eligible), "directories": len(dirs),
                   "bytes": size, "skipped": metadata["skipped"] + len(restricted),
                   "policy_skipped": len(restricted), "paths": list(eligible)[:40],
                   "paths_omitted": max(len(eligible) - 40, 0)}
        # A changed exclusion must invalidate consent, even with identical counts.
        # Keep the withheld names and block identifiers out of the public receipt.
        return cls(eligible, dirs, summary, digest(_pack(restricted).encode()))

    def materialize(self, db: sqlite3.Connection, output: Path) -> None:
        """Stage and check the exact file and directory set before publishing."""
        target = ProjectFiles(output)
        identities = {"": target.identity}
        remaining = self.summary["bytes"] + 4096 * (len(self.files) + len(self.directories))
        for index, name in enumerate(self.directories):
            if index % 128 == 0:
                available_space(output, remaining)
            identities[name] = target.make_directory(name)
            remaining -= 4096
        checked = 0
        for index, (name, key) in enumerate(self.files.items()):
            if index % 128 == 0 or checked >= _SPACE_MARGIN:
                available_space(output, remaining)
                checked = 0
            data = _content(db, key)
            target.write(name, data, None, 0o600, uuid.uuid4().hex)
            remaining -= len(data) + 4096
            checked += len(data)
        verified = set()
        for folder, expected in identities.items():
            location = output / folder
            if directory_identity(location) != expected:
                raise ValueError("rescue_incomplete")
            with os.scandir(location) as entries:
                for item in entries:
                    name = f"{folder}/{item.name}" if folder else item.name
                    if name in identities:
                        continue
                    if name not in self.files or target.current(name)[0] != self.files[name]:
                        raise ValueError("rescue_incomplete")
                    verified.add(name)
        if verified != self.files.keys():
            raise ValueError("rescue_incomplete")


class RescueVault:
    """Read registered snapshots without opening, recreating or repairing a lost checkout."""

    def __init__(self, data: Path, root_key: str, root_device: str, root_number: str, *,
                 checkpoint: str | None = None, other_ids: tuple[str, ...] = (),
                 project_id: str | None = None):
        try:
            self.data = Path(data)
            self._project_id = project_id
            self._data_identity = trusted_directory(self.data)
            self._original = Path(root_key)
            self._folder = (int(root_device), int(root_number))
            self._expected = _folder_binding(root_key, self._folder)
            self._root_lock = _shared_lock(self._folder)
            self._checkpoint = checkpoint
            self._other_ids = other_ids
        except (ValueError, TypeError, OSError):
            raise ValueError("rescue_unavailable") from None

    def _check_registration(self, db: sqlite3.Connection) -> None:
        # A vault commit can precede the registry update, including two
        # snapshots for a restore. Match the last indexed snapshot anywhere
        # in this transaction, never require it to still be the newest.
        if not _registered_history(db, self._checkpoint, self._other_ids):
            raise ValueError("rescue_unavailable")

    @contextmanager
    def _read(self) -> Iterator[sqlite3.Connection]:
        try:
            with self._root_lock:
                if trusted_directory(self.data) != self._data_identity:
                    raise ValueError("rescue_unavailable")
                with _archive_uri(self.data / "vault.sqlite3") as uri:
                    db = sqlite3.connect(uri, uri=True, timeout=5)
                    try:
                        db.execute("PRAGMA query_only=ON")
                        db.execute("PRAGMA trusted_schema=OFF")
                        db.execute("PRAGMA temp_store=MEMORY")
                        db.execute("BEGIN")
                        if (db.execute("PRAGMA user_version").fetchone()[0] != 1
                                or _metadata(db, "binding") != self._expected):
                            raise ValueError("rescue_unavailable")
                        if self._project_id is not None and _metadata(db, "project_id") not in (None, self._project_id):
                            raise ValueError("rescue_unavailable")
                        if self._checkpoint is not None:
                            self._check_registration(db)
                        yield db
                    finally:
                        db.close()
        except OSError as exc:
            if exc.errno == errno.ENOSPC:
                raise
            raise ValueError("rescue_unavailable") from None
        except (sqlite3.Error, KeyError, TypeError, RecursionError, IndexError):
            raise ValueError("rescue_unavailable") from None
        except ValueError as exc:
            if str(exc) in {"rescue_stale", "rescue_empty", "rescue_destination", "rescue_incomplete"}:
                raise
            raise ValueError("rescue_unavailable") from None

    def history(self, limit: int = 100, offset: int = 0) -> list[dict]:
        with self._read() as db:
            return _history(db, limit, offset)

    def manifest(self, snapshot_id: str) -> dict[str, str]:
        with self._read() as db:
            return _RescuePlan.load(db, snapshot_id).files

    def preview_file(self, snapshot_id: str, path: str) -> dict:
        """Show only verified historical text. The working tree is never consulted."""
        with self._read() as db:
            validate_path(path)
            # Bind the exact path to this version's eligible manifest. Do not
            # accept a caller-supplied digest or an alias for a saved file.
            key = _RescuePlan.load(db, snapshot_id).files[path]
            text = decode_source(_content(db, key))
        # None on the current side means unobserved, not evidence of deletion.
        return {"path": path, "before": None, "after": text[:_PREVIEW_CHARS],
                "before_hash": None, "after_hash": key,
                "truncated": len(text) > _PREVIEW_CHARS, "binary": False}

    def _destination(self, parent: Path, plan: _RescuePlan, nonce: str):
        if not plan.files:
            if plan.summary["policy_skipped"]:
                raise ValueError("rescue_unavailable")
            raise ValueError("rescue_empty")
        try:
            parent = Path(parent)
            owner = trusted_directory(parent)
            check_project_root(parent)
            output = parent / ("Recovered-" + plan.summary["snapshot"][:10] + "-" + nonce[:10])
            if (is_sensitive_path(str(parent / "scope.txt"))
                    or any(output.is_relative_to(p) or p.is_relative_to(output)
                           for p in (self.data, self._original))
                    or any(directory_identity(p) == self._folder for p in (parent, *parent.parents))
                    or os.path.lexists(output) or os.path.lexists(output.with_name(output.name + ".incomplete"))):
                raise ValueError("rescue_destination")
        except (OSError, ValueError, TypeError):
            raise ValueError("rescue_destination") from None
        # Include directory entries and every file digest, not just the visible sample.
        proof = nonce + digest(_pack([self._expected, nonce, str(output), owner, plan.summary,
                                     plan.files, plan.directories, plan.policy_scope]).encode())
        return output, owner, proof

    @staticmethod
    def _space(parent: Path, plan: _RescuePlan) -> None:
        available_space(parent, plan.summary["bytes"] + 4096 * (1 + len(plan.files) + len(plan.directories)))

    def preview(self, snapshot_id: str, parent: Path) -> dict:
        with self._read() as db:
            plan = _RescuePlan.load(db, snapshot_id)
            output, _, proof = self._destination(parent, plan, uuid.uuid4().hex)
            self._space(output.parent, plan)
            return dict(plan.summary, destination=str(output), proof=proof)

    def save_as(self, snapshot_id: str, parent: Path, proof: str) -> dict:
        """Require a reviewed plan and a new exclusive child of the selected directory."""
        if not isinstance(proof, str) or not re.fullmatch("[a-f0-9]{96}", proof):
            raise ValueError("rescue_stale")
        # Close the read transaction and perform its last consistency check
        # before publishing the fresh directory under the reviewed name.
        with ExitStack() as publish:
            with self._read() as db:
                plan = _RescuePlan.load(db, snapshot_id)
                output, owner, reviewed = self._destination(parent, plan, proof[:32])
                if proof != reviewed:
                    raise ValueError("rescue_stale")
                self._space(output.parent, plan)
                staging = publish.enter_context(new_project(output, owner))
                plan.materialize(db, staging)
        return dict(plan.summary, destination=str(output))
