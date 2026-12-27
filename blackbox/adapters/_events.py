"""Small common vocabulary for public messages and observed shell events."""

from collections import deque
from datetime import datetime, timezone
import re
from typing import Any

from ..privacy import is_sensitive_path, redact


MAX_EVENTS = 4000
MAX_TEXT = 16_384
_TEST = re.compile(
    r"^(?:(?:[\w .:/\\-]+[/\\])?python(?:3(?:\.\d+)?)?(?:\.exe)?(?:\s+-[BIuE]+)*\s+-m\s+(?:pytest|unittest)"
    r"|(?:py(?:\.exe)?\s+(?:-3\s+)?-m\s+)?(?:pytest|unittest)"
    r"|(?:npm|yarn|pnpm|go|cargo|dotnet|bun)\s+(?:run\s+)?test|node\s+--test|(?:npx\s+)?(?:jest|vitest))"
    r"(?:\s|$)", re.I,
)
_SHELL = re.compile(
    r"^(?:.*[/\\])?(?:powershell|pwsh|bash|zsh|sh|cmd)(?:\.exe)?[\"']?\s+"
    r".*?(?:-command|-c|-lc|/c)\s+", re.I,
)
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_ANSI_COLOR = re.compile(r"\x1b\[[0-9;:]*m")
_ENV_OR_SECRET = re.compile(
    r"(?:\bprintenv\b|\b(?:get-childitem|gci|dir|ls)\s+env:|\bprocess\.env\b|\bos\.environ\b"
    r"|\b(?:get-credential|cmdkey|security\s+find-[\w-]+password)\b"
    r"|(?:\$env:|\$\{?|%)[\w-]*(?:password|passwords|token|api_?key|secret|credentials?)\b"
    r"|\b(?:auth|config)\s+(?:list|show|status|token)\b)", re.I,
)


def _unsafe_capture(command: str) -> bool:
    """Suppress the entire output when a command could print an unlabelled credential."""
    if not command.strip() or len(command) > MAX_TEXT or _ENV_OR_SECRET.search(command):
        return True
    tokens = re.findall(r"[^\s'\"|();<>]+", command)
    return any(is_sensitive_path(part) for part in tokens if part not in (".", "..", "/", "\\"))


def clean(value: object) -> str:
    if not isinstance(value, str):
        return ""
    # Unpaired surrogates are legal JSON escapes, but cannot be persisted to UTF-8 SQLite.
    value = _CONTROL.sub("", _ANSI_COLOR.sub("", value)).encode("utf-8", errors="replace").decode("utf-8")
    return redact(value).strip()


def text_parts(value: Any) -> str:
    """Select public, textual blocks only. Never serialize provider payloads wholesale."""
    if isinstance(value, str):
        return value
    parts = value if isinstance(value, list) else [value]
    texts = []
    for part in parts:
        if isinstance(part, str):
            texts.append(part)
        elif isinstance(part, dict) and not part.get("thought"):
            if part.get("type") in (None, "text", "input_text", "output_text"):
                if isinstance(part.get("text"), str):
                    texts.append(part["text"])
    return "\n".join(texts)


def command_text(value: object) -> str:
    if isinstance(value, list) and all(isinstance(arg, str) for arg in value):
        return " ".join(value)
    return value if isinstance(value, str) else ""


def iso_timestamp(value: object) -> str | None:
    if isinstance(value, str) and len(value) <= 50:
        try:
            parsed = datetime.fromisoformat(value)
            if parsed.tzinfo:
                return parsed.astimezone(timezone.utc).isoformat()
        except (ValueError, OverflowError):
            pass
    return None


class Events:
    """Retain the initial requirement and most recent evidence within a bounded budget."""

    def __init__(self, agent: str):
        self.agent = agent
        self.first_request: dict | None = None
        self.items: deque[dict] = deque()
        self.partial = False
        self.pending_tail = False
        self.evicted = False
        self.size = 0

    def add(self, line: int, kind: str, value: object, at: object = None, **extra: Any) -> None:
        text = clean(value)
        if not text:
            return
        truncated = extra.pop("clipped", False) or len(text) > MAX_TEXT
        item = {
            "kind": kind, "text": text[:MAX_TEXT], "at": iso_timestamp(at),
            "source": f"{self.agent}:{line}", "truncated": bool(truncated), **extra,
        }
        if truncated:
            self.partial = True
        if kind == "request" and self.first_request is None:
            self.first_request = item
        self.items.append(item)
        self.size += len(item["text"])
        while len(self.items) > MAX_EVENTS or self.size > 2_000_000:
            self.size -= len(self.items.popleft()["text"])
            self.partial = True
            self.evicted = True

    def result(
        self, line: int, command: str, output: str, code: object = None,
        *, failed: bool = False, at: object = None, classify_test: bool = True,
    ) -> None:
        exit_code = code if type(code) is int else None
        suppressed = _unsafe_capture(command)
        command = clean(command)
        output = "[REDACTED]" if suppressed else clean(output)
        if failed or exit_code not in (None, 0):
            kind = "error"
        elif classify_test and _TEST.match(_SHELL.sub("", command[:1024]).strip("\"' ")):
            kind = "test"
        else:
            kind = "result"
        self.add(
            line, kind, output or command, at,
            command=command[:MAX_TEXT], output=output[:MAX_TEXT], exit_code=exit_code,
            clipped=suppressed or len(output) > MAX_TEXT or len(command) > MAX_TEXT,
        )

    def export(self) -> list[dict]:
        rows = list(self.items)
        if self.first_request and self.first_request not in rows:
            rows = [self.first_request, *rows[-(MAX_EVENTS - 1):]]
        return rows
