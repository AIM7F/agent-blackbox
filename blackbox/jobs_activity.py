"""Reduce streamed provider output to a fixed, non-content-bearing activity vocabulary."""
from __future__ import annotations

import hashlib
import json
import re
import threading

from .storage import utc


_ISSUES = (
    ("approval_required", r"\b(?:command|tool|action|tool calls?)\s+(?:requires?|required|needs?|requested)\s+(?:explicit )?(?:permission|approval)\b"
                          r"|\bpermission\b[\s\S]{0,150}\b(?:print|headless|non-interactive) mode\b[\s\S]{0,150}\bdenied\b"),
    ("quota", r"quota|rate.?limit|credit balance|usage limit|too many requests|\b429\b|额度|配額"),
    ("access", r"sign.?in|not.logged.in|log.?in|authenticat|reauth|unauthorized|forbidden|\b40[13]\b"),
    ("configuration", r"unknown (argument|option)|invalid (argument|option)|unrecognized|invalid config|not supported"),
    ("permissions", r"access is denied|access denied|permission denied|requires approval|sandbox (?:error|failed)"),
    # Neutral progress text ("connection established", "temporary file")
    # must not by itself authorize automatic reassignment to another provider.
    ("offline", r"\b(?:econn(?:reset|refused|aborted)|enetunreach|ehostunreach|etimedout)\b"
                r"|\bconnection\s+(?:error|reset|lost|dropped|failed|failure|aborted|refused|closed|timed? ?out)\b"
                r"|\b(?:failed|unable|cannot|could not) to connect\b|\breset by peer\b|\breconnecting\b"
                r"|\b(?:network|host|server|service|api|endpoint|transport|proxy|dns|upstream)\b"
                r"[^\r\n]{0,48}\b(?:unreachable|unavailable|offline|error|timeout|timed out)\b"
                r"|\b(?:request|connect|read|write)\s+timed? ?out\b|\b(?:http(?:/\d(?:\.\d)?)?|status)\s*[:=]?\s*50[0234]\b"),
)
_PATTERNS = [(key, re.compile(pattern, re.I)) for key, pattern in _ISSUES]
_MAX_LINE = 128 * 1024


def category(message: str) -> str | None:
    for key, pattern in _PATTERNS:
        if pattern.search(message):
            return key
    return None


class Activity:
    """The two pipe readers publish only counters, coarse state and a run-scoped pseudonym."""

    def __init__(self, run_id: str):
        self._run = run_id
        self._lock = threading.Lock()
        self._pending = [bytearray(), bytearray()]
        self._truncated = [False, False]
        self._commands: set[str] = set()
        self._state = {"at": utc(), "kind": "launch", "commands": 0, "session": None, "issue": None}
        self._dirty = True

    def latest(self) -> dict | None:
        with self._lock:
            if self._dirty:
                self._dirty = False
                return dict(self._state)
        return None

    def feed(self, stream: int, data: bytes) -> None:
        with self._lock:
            buffer = self._pending[stream]
            for item in data.splitlines(keepends=True):
                if len(buffer) + len(item) > _MAX_LINE:
                    self._truncated[stream] = True
                if not self._truncated[stream]:
                    buffer.extend(item)
                if item.endswith((b"\n", b"\r")):
                    if not self._truncated[stream] and buffer.strip():
                        self._line(stream, bytes(buffer))
                    self._truncated[stream] = False
                    buffer.clear()

    def _update(self, kind: str, issue: str | None = None) -> None:
        self._state.update(at=utc(), kind=kind, issue=issue)
        self._dirty = True

    def _command(self, identifier: object, started: bool = True) -> None:
        if isinstance(identifier, str) and 0 < len(identifier) <= 200:
            if identifier in self._commands:
                self._update("command")
                return
            if len(self._commands) < 4000:
                self._commands.add(identifier)
        elif not started:
            return
        self._state["commands"] += 1
        self._update("command")

    def _line(self, stream: int, line: bytes) -> None:
        if stream == 1:
            # Never expose provider debugging, private paths, HTTP errors or raw stderr.
            diagnostic = line.decode("utf-8", "replace")
            if re.search(r"\b(error|failed|reconnecting|unauthorized|denied|permission|403|401|429)\b", diagnostic, re.I):
                issue = category(diagnostic)
                if issue:
                    self._update("error", issue)
            return
        try:
            row = json.loads(line)
        except (ValueError, RecursionError, UnicodeError):
            self._update("output")
            return
        if not isinstance(row, dict):
            return
        event = row.get("type") or row.get("event")
        if event in ("thread.started", "init", "system"):
            session = row.get("thread_id") or row.get("session_id") or row.get("conversation_id")
            if isinstance(session, str) and len(session) <= 200:
                self._state["session"] = hashlib.sha256(
                    (self._run + ":" + session).encode("utf-8", errors="replace")
                ).hexdigest()[:12]
            self._update("connected")
        elif event == "step_update" and isinstance(row.get("step_update"), dict):
            step = row["step_update"]
            if step.get("tool_name") == "run_command" and type(step.get("step_index")) is int:
                self._command(f"step-{step['step_index']}")
            else:
                self._update("tool" if step.get("step_type") == "tool" else "message")
        elif event == "result" and row.get("event") == "result":
            final = row.get("result")
            if isinstance(final, dict) and final.get("status") == "SUCCESS":
                self._update("completed")
            else:
                self._update("error", category(line.decode("utf-8", "replace")) or "failed")
        elif event in ("turn.failed", "error") or (
            event == "result" and (row.get("is_error") or row.get("status") == "error")
        ):
            self._update("error", category(line.decode("utf-8", "replace")) or "failed")
        elif event in ("turn.completed", "result"):
            self._update("completed")
        elif event == "turn.started":
            self._update("waiting")
        elif event in ("item.started", "item.completed"):
            item = row.get("item")
            if not isinstance(item, dict):
                return
            kind = item.get("type")
            if kind == "command_execution":
                self._command(item.get("id"), event == "item.started")
            elif kind == "error":
                self._update("error", category(line.decode("utf-8", "replace")) or "failed")
            elif kind == "reasoning":
                self._update("thinking")
            else:
                self._update("message" if kind == "agent_message" else "tool")
        elif event == "tool_use" and row.get("tool_name") == "run_shell_command":
            self._command(row.get("tool_id"))
        elif event in ("message", "assistant"):
            self._update("message")
            message = row.get("message")
            blocks = message.get("content") if isinstance(message, dict) else None
            if isinstance(blocks, list):
                for block in blocks:
                    if isinstance(block, dict) and block.get("type") == "tool_use":
                        if block.get("name") in ("Bash", "PowerShell"):
                            self._command(block.get("id"))
                        else:
                            self._update("tool")
        elif event in ("tool_use", "tool_result"):
            self._update("tool")
