"""User-local registry, single-instance ownership and durable, scoped evidence."""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import threading
from datetime import datetime, timezone
from uuid import uuid4

from .privacy import is_sensitive_path, redact


def utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def fresh_id() -> str:
    return uuid4().hex


def dump(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def local_folder(raw: str, *, project: bool = False) -> Path:
    """Validate selected folders without implicitly following links to a different scope."""
    if not isinstance(raw, str) or not raw or raw.startswith(("\\\\", "//")) or "\0" in raw:
        raise ValueError("invalid_directory")
    path = Path(raw)
    if not path.is_absolute() or ".." in path.parts:
        raise ValueError("invalid_directory")
    if os.name == "nt" and (":" in raw[2:] or not path.drive or path.drive.startswith("\\")):
        raise ValueError("invalid_directory")
    if any(parent.is_symlink() or parent.is_junction() for parent in (path, *path.parents)):
        raise ValueError("linked_folder")
    if not path.is_dir():
        raise ValueError("invalid_directory")
    root = path.resolve(strict=True)
    if root == Path(root.anchor) or (project and root == Path.home().resolve()):
        raise ValueError("broad_folder")
    # The vault normally sees relative paths. Check all ancestors here as
    # well, so selecting a directory *within* a credential store cannot make
    # its contents appear like ordinary source files.
    if project and is_sensitive_path(str(root / "scope.txt")):
        raise ValueError("private_folder")
    return root


def overlaps(a: Path, b: Path) -> bool:
    return a.is_relative_to(b) or b.is_relative_to(a)


class InstanceLock:
    """An abandoned OS lock is released even when both application processes die."""
    def __init__(self, path: Path):
        self.file = path.open("a+b")
        try:
            if os.name == "nt":
                import msvcrt
                self.file.seek(0)
                msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            self.file.close()
            raise RuntimeError("library_busy") from exc

    def close(self):
        self.file.close()


_COMPLETE_TAIL = "complete_session_tail/"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    name TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS profiles (
    agent TEXT NOT NULL,
    label TEXT NOT NULL,
    folder TEXT NOT NULL,
    identity TEXT NOT NULL,
    PRIMARY KEY (agent,identity),
    UNIQUE (agent,label COLLATE NOCASE)
);
CREATE TABLE IF NOT EXISTS profile_bindings (
    agent TEXT NOT NULL,
    identity TEXT NOT NULL,
    device TEXT NOT NULL,
    folder_number TEXT NOT NULL,
    PRIMARY KEY (agent,identity),
    FOREIGN KEY (agent,identity) REFERENCES profiles(agent,identity) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY,
    root TEXT NOT NULL,
    root_key TEXT NOT NULL,
    root_device TEXT NOT NULL,
    root_number TEXT NOT NULL,
    agent TEXT NOT NULL,
    profile TEXT,
    profile_key TEXT NOT NULL,
    profile_label TEXT NOT NULL,
    active INTEGER NOT NULL,
    archived INTEGER NOT NULL DEFAULT 0,
    created TEXT NOT NULL,
    fields TEXT NOT NULL,
    last_checked TEXT,
    last_saved TEXT,
    latest TEXT,
    snapshots INTEGER NOT NULL DEFAULT 0,
    error TEXT,
    log_path TEXT,
    log_stamp TEXT,
    session_id TEXT,
    session_native INTEGER NOT NULL DEFAULT 0,
    session_error TEXT,
    UNIQUE (root_key,agent,profile_key)
);
CREATE TABLE IF NOT EXISTS events (
    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
    project TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    id TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL,
    text TEXT NOT NULL,
    at TEXT NOT NULL,
    source TEXT NOT NULL,
    dedupe TEXT,
    UNIQUE (project,dedupe)
);
CREATE TABLE IF NOT EXISTS project_bindings (
    project TEXT PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
    device TEXT NOT NULL,
    folder_number TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS session_capture (
    project TEXT PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
    partial INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS codex_bindings (
    project TEXT PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
    account_digest TEXT NOT NULL,
    user_digest TEXT NOT NULL,
    session_id TEXT NOT NULL,
    prefix_size INTEGER NOT NULL,
    prefix_digest TEXT NOT NULL
);
-- Old libraries cannot establish the original owner from the current file.
-- Retain saved events but require a confirmed re-selection before reading it.
UPDATE projects SET session_native=0, session_error='session_changed'
WHERE agent='codex' AND log_path IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM codex_bindings WHERE project=projects.id AND session_id=projects.session_id
);
CREATE INDEX IF NOT EXISTS by_project ON events(project,sequence DESC);
CREATE INDEX IF NOT EXISTS by_project_kind ON events(project,kind,sequence DESC);
PRAGMA user_version = 1;
"""


class Registry:
    def __init__(self, data: Path):
        data.mkdir(parents=True, mode=0o700, exist_ok=True)
        self.instance = InstanceLock(data / "library.lock")
        self.mutex = threading.RLock()
        self.conn = sqlite3.connect(data / "library.sqlite", check_same_thread=False, timeout=8)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=FULL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.execute("PRAGMA trusted_schema=OFF")
        if self.conn.execute("PRAGMA user_version").fetchone()[0] > 1:
            raise RuntimeError("newer_version")
        self.conn.executescript(_SCHEMA)
        self.interrupted = self.setting("open", False) or self.setting("interrupted", False)
        self.set_values(open=True, interrupted=self.interrupted)

    @contextlib.contextmanager
    def transaction(self):
        with self.mutex, self.conn:
            yield self.conn

    def rows(self, sql: str, params=()) -> list[dict]:
        with self.mutex:
            return [dict(r) for r in self.conn.execute(sql, params)]

    def execute(self, sql: str, params=()):
        with self.transaction() as conn:
            conn.execute(sql, params)

    def setting(self, name, default):
        values = self.rows("SELECT value FROM meta WHERE name=?", (name,))
        return json.loads(values[0]["value"]) if values else default

    def set_values(self, **values):
        with self.transaction() as conn:
            conn.executemany(
                "INSERT INTO meta(name,value) VALUES(?,?) "
                "ON CONFLICT(name) DO UPDATE SET value=excluded.value",
                [(key, dump(value)) for key, value in values.items()],
            )

    def project(self, key: str) -> dict:
        items = self.rows("SELECT * FROM projects WHERE id=?", (key,))
        if not items:
            raise ValueError("unknown_project")
        return items[0]

    def projects(self, active_only=False) -> list[dict]:
        if active_only:
            return self.rows("SELECT id FROM projects WHERE active=1 AND archived=0")
        return self.rows(
            "SELECT p.*,(SELECT COUNT(*) FROM events e WHERE e.project=p.id) AS event_count "
            "FROM projects p ORDER BY created DESC, rowid DESC"
        )

    def events(self, key: str, limit: int, offset: int = 0) -> list[dict]:
        return self.rows("SELECT id,kind,text,at,source FROM events WHERE project=? "
                         "ORDER BY sequence DESC LIMIT ? OFFSET ?", (key, limit, offset))

    def context_events(self, key: str) -> list[dict]:
        """Retain sparse evidence even after hundreds of more recent log messages."""
        return self.rows(
            "WITH chosen(n) AS ("
            "SELECT sequence FROM (SELECT sequence FROM events WHERE project=? "
            "ORDER BY sequence DESC LIMIT 250) "
            "UNION SELECT MIN(sequence) FROM events WHERE project=? AND kind='request' "
            "UNION SELECT MAX(sequence) FROM events WHERE project=? GROUP BY kind) "
            "SELECT id,kind,text,at,source FROM events WHERE project=? AND sequence IN "
            "(SELECT n FROM chosen) ORDER BY sequence ASC", (key, key, key, key))

    def record(self, key, kind, text, *, source="manual", at=None) -> dict:
        event = {"id": fresh_id(), "at": at or utc(), "source": source, "kind": kind,
                 "text": redact(text).strip()[:16000]}
        if not event["text"]:
            raise ValueError("empty_text")
        self.execute("INSERT INTO events(project,id,kind,text,at,source) VALUES(?,?,?,?,?,?)",
                     (key, event["id"], kind, event["text"], event["at"], source))
        return event

    def codex_prefix(self, key: str) -> tuple[str, int, str] | None:
        rows = self.rows("SELECT session_id,prefix_size,prefix_digest FROM codex_bindings "
                         "WHERE project=?", (key,))
        if rows:
            return rows[0]["session_id"], rows[0]["prefix_size"], rows[0]["prefix_digest"]
        return None

    @staticmethod
    def _bind_codex(conn, key: str, result: dict):
        # Scope includes all retained history, including events from unlinked
        # sessions. The random project identifier keeps digests local to it.
        scope = result["_scope"]
        owner = tuple(
            hashlib.sha256(dump([key, field, scope[field]]).encode()).hexdigest() if scope.get(field) else ""
            for field in ("creator_account_id", "creator_user_id")
        )
        previous = conn.execute("SELECT account_digest,user_digest FROM codex_bindings "
                                "WHERE project=?", (key,)).fetchone()
        if previous and any(old and old != new for old, new in zip(previous, owner)):
            raise ValueError("session_profile_mismatch")
        conn.execute("INSERT INTO codex_bindings VALUES (?,?,?,?,?,?) ON CONFLICT(project) DO UPDATE SET "
                     "account_digest=excluded.account_digest,user_digest=excluded.user_digest,"
                     "session_id=excluded.session_id,prefix_size=excluded.prefix_size,"
                     "prefix_digest=excluded.prefix_digest",
                     (key, *owner, result["session_id"], *result["_prefix"]))

    def session_tail_confirmed(self, row: dict) -> bool:
        """A legacy partial capture without proof stays unconfirmed until the next read."""
        key = row["id"]
        flags = self.rows("SELECT partial FROM session_capture WHERE project=?", (key,))
        if not flags or not row["log_stamp"]:
            return False
        if flags[0]["partial"] == 0:
            return True
        return self.setting(_COMPLETE_TAIL + key, None) == row["log_stamp"]

    def append_session(self, key: str, log: Path, stamp: str, result: dict):
        rows = []
        for event in result["events"]:
            parts = []
            command = event.get("command")
            if command and command != event["text"]:
                parts.append("$ " + redact(command)[:1500])
            if type(event.get("exit_code")) is int:
                parts.append(f"[exit {event['exit_code']}]")
            if event.get("truncated"):
                parts.append("[…]")
            parts.append(event["text"])
            text = redact("\n".join(parts)).strip()[:16000]
            if not text:
                continue
            source = redact(str(event.get("source", "session")))[:150]
            fingerprint = dump([result["session_id"], event["kind"], source, text])
            digest = hashlib.sha256(fingerprint.encode("utf-8")).hexdigest()
            rows.append((key, fresh_id(), event["kind"], text, event.get("at") or utc(), source, digest))
        with self.transaction() as conn:
            if result["agent"] == "codex":
                self._bind_codex(conn, key, result)
            conn.executemany(
                "INSERT INTO events(project,id,kind,text,at,source,dedupe) VALUES(?,?,?,?,?,?,?) "
                "ON CONFLICT(project,dedupe) DO NOTHING", rows,
            )
            conn.execute(
                "UPDATE projects SET log_path=?,log_stamp=?,session_id=?,session_native=?,session_error=NULL "
                "WHERE id=?", (str(log), stamp, result["session_id"], bool(result.get("native")), key)
            )
            conn.execute("INSERT INTO session_capture VALUES (?,?) ON CONFLICT(project) "
                         "DO UPDATE SET partial=excluded.partial", (key, bool(result.get("partial"))))
            # Keep the older partial bit and schema intact. Only a completed but
            # truncated capture needs an exception, bound to this exact log stamp.
            if result.get("partial") and result.get("_tail_complete") is True:
                conn.execute("INSERT INTO meta(name,value) VALUES(?,?) ON CONFLICT(name) "
                             "DO UPDATE SET value=excluded.value", (_COMPLETE_TAIL + key, dump(stamp)))
            else:
                conn.execute("DELETE FROM meta WHERE name=?", (_COMPLETE_TAIL + key,))

    def close(self, *, clean=True):
        try:
            self.set_values(open=not clean)
            with self.mutex:
                self.conn.close()
        finally:
            self.instance.close()
