"""Validate an explicitly chosen local transcript before returning any event."""

from hashlib import sha256
import json
import os
from pathlib import Path
import stat
from typing import Iterator

from ..privacy import is_sensitive_path
from ._events import Events, clean, MAX_TEXT
from ._launch import local_path, profile_home, session_uuid


MAX_LOG_SIZE = 64 * 1024 * 1024
MAX_LINE_SIZE = 8 * 1024 * 1024
MAX_RECORDS = 100_000
MAX_JSON_SEPARATORS = 500_000
_DENIED = {
    "settings.json", "settings.local.json", "config.json", "credentials.json",
    "auth.json", "oauth_creds.json", ".credentials.json", ".claude.json",
    "google_accounts.json", "history.jsonl", "session_index.jsonl",
}


def _native_folder(agent: str, log: Path) -> Path | None:
    """Identify recognizable provider storage by path before opening anything."""
    if agent == "codex":
        return next((p for p in log.parents if p.name.lower() == "sessions"), None)
    if agent == "claude" and log.parent.parent.name.lower() == "projects":
        try:
            session_uuid(log.stem)
        except ValueError:
            return None
        return log.parent.parent
    if agent == "gemini" and log.parent.name == "chats" and log.parent.parent.parent.name == "tmp":
        return log.parent.parent.parent
    return None


def _reject_duplicate_keys(pairs: list[tuple]) -> dict:
    data = {}
    for key, value in pairs:
        if key in data:
            raise ValueError("duplicate_log_field")
        data[key] = value
    return data


def _parse(raw: bytes) -> dict:
    # Bound the cost of a compact record that would expand to millions of
    # Python containers before the provider-specific parser saw any fields.
    if sum(raw.count(mark) for mark in (b",", b"{", b"[")) > MAX_JSON_SEPARATORS:
        raise ValueError("session_too_large")
    row = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_reject_duplicate_keys)
    if not isinstance(row, dict):
        raise ValueError("invalid_session_record")
    return row


def _check_file(log: Path, agent: str) -> os.stat_result:
    allowed = {".jsonl", ".json"} if agent == "gemini" else {".jsonl"}
    if (
        not local_path(log) or log.suffix.lower() not in allowed
        or log.name.lower() in _DENIED or is_sensitive_path(log.name)
        or ":" in log.name or ".." in log.parts
    ):
        raise ValueError("invalid_session_file")
    # Provider configuration roots themselves are private. A native transcript
    # is an explicit, narrow exception, never an exception for credential trees.
    provider_root = _native_folder(agent, log)
    relative = log.relative_to(provider_root) if provider_root else log
    if is_sensitive_path(relative.as_posix()):
        raise ValueError("invalid_session_file")
    # Reject parent links before inspecting any child behind them.
    for path in (*reversed(log.parents), log):
        if path.is_symlink() or path.is_junction():
            raise ValueError("invalid_session_file")
    info = log.stat(follow_symlinks=False)
    attributes = getattr(info, "st_file_attributes", 0)
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or
            attributes & (stat.FILE_ATTRIBUTE_OFFLINE | stat.FILE_ATTRIBUTE_REPARSE_POINT)):
        raise ValueError("invalid_session_file")
    if info.st_size > MAX_LOG_SIZE:
        raise ValueError("session_too_large")
    return info


class _Prefix:
    """Check the previously captured Codex bytes in the existing bounded read pass."""

    def __init__(self, previous: tuple[str, int, str] | None):
        self.previous = previous
        self.size = 0
        self.digest = sha256()
        self.matches = False

    def update(self, raw: bytes) -> None:
        if self.previous and self.size < self.previous[1] <= self.size + len(raw):
            # The previous file may have ended in the middle of a JSONL record.
            boundary = self.previous[1] - self.size
            self.digest.update(memoryview(raw)[:boundary])
            self.matches = self.digest.hexdigest() == self.previous[2]
            self.digest.update(memoryview(raw)[boundary:])
        else:
            self.digest.update(raw)
        self.size += len(raw)

    def finish(self, session_id: str) -> tuple[int, str]:
        if self.previous and self.previous[0] == session_id and not self.matches:
            raise ValueError("session_changed")
        return self.size, self.digest.hexdigest()


def _records(log: Path, events: Events, prefix: _Prefix | None = None) -> Iterator[tuple[int, dict]]:
    info = _check_file(log, events.agent)
    with log.open("rb") as stream:
        opened = os.fstat(stream.fileno())
        if not os.path.samestat(info, opened) or opened.st_nlink != 1:
            raise ValueError("session_file_changed")
        if opened.st_size > MAX_LOG_SIZE:
            raise ValueError("session_too_large")
        if log.suffix.lower() == ".json":
            raw = stream.read(MAX_LOG_SIZE + 1)
            if len(raw) > MAX_LOG_SIZE:
                raise ValueError("session_too_large")
            yield 1, _parse(raw)
            return
        # Bound parsing to this file version. Append-only writes after open
        # become visible on the next read, including a completion of the tail.
        remaining = opened.st_size
        line = 0
        while remaining > 0:
            raw = stream.readline(min(remaining, MAX_LINE_SIZE + 1))
            if not raw:
                raise ValueError("session_file_changed")
            remaining -= len(raw)
            line += 1
            if line > MAX_RECORDS or len(raw) > MAX_LINE_SIZE:
                raise ValueError("session_too_large")
            if prefix is not None:
                prefix.update(raw)
            if not raw.strip():
                continue
            try:
                row = _parse(raw)
            except (json.JSONDecodeError, UnicodeDecodeError):
                if not remaining and not raw.endswith(b"\n"):
                    events.partial = True
                    events.pending_tail = True
                    break
                raise
            yield line, row


class Reader:
    """One reader per file or CLI run. State never crosses projects or accounts."""

    def __init__(self, agent: str, root: Path | None = None):
        self.root = root
        self.events = Events(agent)
        self.session_id: str | None = None
        self.verified = False
        self.complete = False
        self.error = ""
        self.answer = ""
        self.commands: dict[str, str] = {}
        self.scope: dict[str, str] = {}

    def identify(self, session_id: object) -> None:
        current = session_uuid(session_id)
        if self.session_id and self.session_id != current:
            raise ValueError("mixed_session_ids")
        self.session_id = current

    def match_root(self, value: object, *, within: bool = False) -> None:
        # Never resolve paths from untrusted logs, including UNC shares.
        if not isinstance(value, str) or not local_path(Path(value)) or ".." in Path(value).parts:
            raise ValueError("unverified_session_project")
        if Path(value) != self.root and not (within and Path(value).is_relative_to(self.root)):
            raise ValueError("session_project_mismatch")
        if not within:
            self.verified = True

    def command(self, line: int, id_: object, value: str, at: object) -> None:
        if not value:
            return
        if isinstance(id_, str) and id_:
            self.commands[id_] = clean(value)[:MAX_TEXT + 1]
        self.events.add(line, "command", value, at)

    def fail(self, line: int, error: object, at: object = None) -> None:
        if isinstance(error, dict):
            error = error.get("message")
        self.error = clean(error)[:MAX_TEXT] or "agent_failed"
        self.events.add(line, "error", self.error, at)

    def read(self, line: int, row: dict) -> None:
        raise NotImplementedError

    def finish(self) -> None:
        """Resolve provider-specific deferred events, if any."""

    def stream(self, line: int, row: dict) -> None:
        raise NotImplementedError

    def transcript(self, log: Path, profile: Path | None, prefix: tuple[str, int, str] | None = None) -> dict:
        agent = self.events.agent
        relative = {"codex": "sessions", "claude": "projects", "gemini": ".gemini/tmp"}
        native_root = profile_home(agent, profile) / relative[agent]
        native_folder = _native_folder(agent, log)
        if native_folder and native_folder != native_root:
            raise ValueError("session_profile_mismatch")
        history = _Prefix(prefix) if agent == "codex" else None
        try:
            for line, row in _records(log, self.events, history):
                self.read(line, row)
            self.finish()
        except (json.JSONDecodeError, UnicodeError, TypeError, RecursionError, OverflowError) as error:
            raise ValueError("invalid_session_record") from error
        except OSError as error:
            raise ValueError("unreadable_session_file") from error
        if not self.verified or not self.session_id:
            raise ValueError("unverified_session_project")
        stem = log.stem.lower()
        if native_folder:
            expected = {
                "claude": stem == self.session_id,
                "codex": stem.startswith("rollout-") and stem.endswith("-" + self.session_id),
                "gemini": stem.endswith("-" + self.session_id[:8]) or stem == self.session_id,
            }
            if not expected[agent]:
                raise ValueError("session_filename_mismatch")
        result = {
            "agent": agent, "session_id": self.session_id, "verified": True,
            "native": bool(native_folder), "events": self.events.export(), "partial": self.events.partial,
        }
        if self.events.partial:
            # A bounded transcript can still have a fully parsed final record.
            result["_tail_complete"] = not self.events.pending_tail
        if history is not None:
            result["_prefix"] = history.finish(self.session_id)
            result["_scope"] = self.scope
        return result

    def output(self, stdout: str) -> dict:
        if not isinstance(stdout, str) or len(stdout) > MAX_LOG_SIZE:
            raise ValueError("invalid_agent_output")
        try:
            # Unicode line/paragraph separators are legitimate inside a JSON
            # string. Only LF delimits an event on the provider wire.
            for number, line in enumerate(stdout.split("\n"), start=1):
                if number > MAX_RECORDS or len(line) > MAX_LINE_SIZE:
                    self.error = "agent_output_too_large"
                    break
                if not line.strip():
                    continue
                self.stream(number, _parse(line.encode("utf-8")))
        except (ValueError, TypeError, RecursionError, OverflowError):
            self.error = "invalid_agent_output"
        if not self.complete and not self.error:
            self.error = "incomplete_agent_output"
        return {
            "text": clean(self.answer)[:MAX_TEXT], "events": self.events.export(),
            "session_id": self.session_id, "failed": bool(self.error), "error": self.error or None,
            "partial": self.events.partial or len(self.answer) > MAX_TEXT,
            # A shortened display of a file and a missing tool event are different.
            # Never apply this to imported session logs, only to a completed invocation.
            "event_window_complete": not (self.error or self.events.evicted or len(self.answer) > MAX_TEXT),
        }
