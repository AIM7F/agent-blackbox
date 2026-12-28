"""Shared source-file policy and bounded I/O for snapshots and isolated jobs."""

from __future__ import annotations

import codecs
import fnmatch
import hashlib
import os
from pathlib import Path
import re
import stat
import sys
import unicodedata

from .privacy import contains_secret, is_sensitive_path


MAX_FILE_BYTES = 4 * 1024 * 1024
MAX_PROJECT_BYTES = 256 * 1024 * 1024
MAX_ENTRIES = 50_000
MAX_IGNORE_BYTES = 64 * 1024
TEMP_PREFIX = ".agent-blackbox-write-"

# Never take a copy of provider profiles, credentials, dependency caches, or our
# own staging files, even if a project ignore file requests their inclusion.
_EXCLUDED = frozenset({
    ".git", ".hg", ".svn", ".bzr", ".idea", ".vscode", ".vs", ".history",
    ".agent-blackbox", ".agent-blackbox-owner", ".blackbox", ".blackboxignore", ".codex", ".claude",
    ".gemini", ".antigravity", ".antigravity-cli", ".antigravity-server",
    ".ssh", ".gnupg", ".aws", ".azure", ".kube", ".docker",
    ".terraform", "node_modules", "bower_components", ".pnpm-store", ".npm",
    ".venv", "venv", "__pycache__", ".mypy_cache", ".pytest_cache", ".tox",
    ".ruff_cache", ".gradle", ".next", ".nuxt", ".cache", ".turbo",
    "dist", "build", "target", "coverage", ".coverage", ".nyc_output",
    "$recycle.bin", "system volume information",
})
_OPAQUE = frozenset({
    ".7z", ".apk", ".avi", ".bak", ".bin", ".bmp", ".class", ".db",
    ".dll", ".doc", ".docx", ".dylib", ".exe", ".gif", ".gz", ".ico",
    ".jar", ".jpeg", ".jpg", ".log", ".mov", ".mp3", ".mp4", ".o",
    ".obj", ".otf", ".pdf", ".png", ".pptx", ".pyc", ".pyo", ".rar",
    ".so", ".sqlite", ".sqlite3", ".tar", ".tgz", ".ttf", ".wasm", ".wav",
    ".webp", ".woff", ".woff2", ".xlsx", ".xz", ".zip",
})
_WINDOWS_RESERVED = re.compile(
    r'^(?:CON|PRN|AUX|NUL|CLOCK\$|CONIN\$|CONOUT\$|(?:COM|LPT)[0-9¹²³])(?: *\.|$)',
    re.IGNORECASE,
)
_UNSAFE_CHARACTERS = re.compile(r'[\\:*?"<>|\x00-\x1f\x7f\ud800-\udfff]')
_SHORT_ALIAS = re.compile(r"^[^.]{1,6}~[0-9]+(?:\.|$)", re.IGNORECASE)
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0e-\x1f\x7f]")

# A project can contain a copied profile or transcript outside the provider's
# usual hidden folder. Only the separate, explicitly selected log reader may
# import conversation records. Ordinary JSON and JSONL remain eligible.
_PRIVATE_LOG_NAMES = frozenset({
    ".claude.json", "google_accounts.json", "history.jsonl", "session_index.jsonl",
    "sessions-index.json", "transcript.jsonl", "transcript.json", "session.jsonl",
    "codex.jsonl", "claude.jsonl", "gemini.jsonl", "antigravity.jsonl", "agy.jsonl",
})
_SESSION_NAME = re.compile(
    r"rollout-[^/]+\.jsonl$|(?:session-\d{4}-\d\d-\d\d[^/]*|"
    r"(?:codex|claude(?:-code)?|gemini(?:-cli)?|antigravity|agy)[-_.](?:sessions?|transcripts?|history|chat)"
    r"(?:[-_.][^/]*)?)\.jsonl?$"
)
_SESSION_PATH = re.compile(
    r"(?:^|/)(?:projects/[^/]+/[a-f0-9-]{36}\.jsonl|"
    r"subagents/agent-[a-z0-9-]+\.jsonl|"
    r"(?:archived_sessions|sessions/\d{4}/\d\d/\d\d)/[^/]+\.jsonl|"
    r"tmp/[^/]+/(?:chats/[^/]+\.jsonl?|logs\.json))$"
)
# Desktop exports and their temporary siblings can be copied into a different
# project. A partial write need not yet contain a recognizable packet header.
_EXPORT_NAME = re.compile(r"agent-blackbox-[0-9]{4}-[0-9]{2}-[0-9]{2}t[0-9]{2}-[0-9]{2}-[0-9]{2}\.(?:json|md)")
_PACKET_FORMAT = re.compile(r'"format"\s*:\s*"agent-blackbox\.continuity"')
_BRIEF_HEADER = re.compile(
    r"Agent Blackbox · (?:Project continuity brief|工程交接与恢复摘要) · [0-9]+\.[0-9]+[ \t]*(?:[\r\n]|\Z)"
)
_JSON_ASCII = re.compile(r"\\u00([0-7][0-9a-fA-F])")
_RECORD_FIELDS = re.compile(
    r'"(type|role|event)"\s*:\s*"([A-Za-z._]{1,40})"|'
    r'"(payload|thread_id|item|sessionId|projectHash|messages|message|content|toolCalls|conversation_id|'
    r'displayContent|pastedContents|display|timestamp|cwd|parentUuid|isSidechain)"\s*:'
)


def _agent_log_path(relative: str) -> bool:
    name = relative.rsplit("/", 1)[-1].casefold()
    if name.startswith(".blackbox-export-"):
        return True
    if not name.endswith((".jsonl", ".json", ".md")):
        return False
    path = unicodedata.normalize("NFKC", relative).casefold()
    name = path.rsplit("/", 1)[-1]
    return bool(name in _PRIVATE_LOG_NAMES or _EXPORT_NAME.fullmatch(name)
                or _SESSION_NAME.fullmatch(name) or _SESSION_PATH.search(path))


def _agent_records(text: str) -> bool:
    """Look for known field combinations without deserializing untrusted JSON.

    JSONL may have a torn last record. Match intact signatures anywhere in the
    file, including escaped keys, without expanding large arrays into objects.
    """
    # Detect renamed exports independently of file extension. A mention in
    # source code or a quoted heading within documentation is not a brief.
    text = text.lstrip()
    if _BRIEF_HEADER.match(text):
        return True
    if not text.startswith(("{", "[")):
        return False
    if "\\u00" in text:
        text = _JSON_ASCII.sub(lambda m: chr(int(m[1], 16)), text)
    if "agent-blackbox.continuity" in text and _PACKET_FORMAT.search(text):
        return True
    fields, types, roles = set(), set(), set()
    for item in _RECORD_FIELDS.finditer(text):
        if item[1] == "type":
            if item[2] in {"session_meta", "turn_context", "event_msg", "response_item",
                           "thread.started", "item.started", "item.completed",
                           "message", "assistant", "user", "gemini"}:
                types.add(item[2])
        elif item[1] == "role":
            if item[2] in {"assistant", "user"}:
                roles.add(item[2])
        elif item[1] == "event":
            if item[2] in {"init", "agent", "result"}:
                fields.add("provider_event")
        else:
            fields.add(item[3])
    return bool(
        ("payload" in fields and types & {"session_meta", "turn_context", "event_msg", "response_item"})
        or ("thread_id" in fields and "thread.started" in types)
        or ("item" in fields and types & {"item.started", "item.completed"})
        or {"projectHash", "sessionId"} <= fields
        or {"conversation_id", "provider_event"} <= fields
        or {"display", "pastedContents", "timestamp"} <= fields
        or ("gemini" in types and fields & {"content", "toolCalls", "displayContent"})
        or (types & {"assistant", "user"} and "message" in fields
            and fields & {"content", "cwd", "sessionId", "isSidechain", "parentUuid"})
        or (roles and "content" in fields and
            ("messages" in fields or "message" in types or len(roles) == 2))
    )


class Excluded(ValueError):
    """A deliberately unprotected entry. Never include its path or text in errors."""

    def __init__(self, reason: str):
        super().__init__(f"File excluded by protection policy ({reason}).")
        self.reason = reason


def path_key(relative: str) -> str:
    """Detect case and Unicode aliases before a cross-platform write."""
    return unicodedata.normalize("NFC", relative).casefold()


def validate_path(relative: str) -> str:
    """Accept one canonical, portable, source-relative path; do not normalize input."""
    if not isinstance(relative, str) or not relative or len(relative) > 2048:
        raise Excluded("unsafe_path")
    parts = relative.split("/")
    if len(parts) > 96 or _UNSAFE_CHARACTERS.search(relative):
        raise Excluded("unsafe_path")
    for part in parts:
        if (not part or len(part) > 255 or part.endswith((" ", "."))
                or _WINDOWS_RESERVED.match(part) or _SHORT_ALIAS.match(part)):
            raise Excluded("unsafe_path")
        if part.casefold() in _EXCLUDED or part.casefold().startswith(TEMP_PREFIX):
            raise Excluded("excluded")
    if _agent_log_path(relative) or any(is_sensitive_path(part) for part in parts) or contains_secret(relative):
        raise Excluded("sensitive_path")
    if Path(parts[-1]).suffix.casefold() in _OPAQUE:
        raise Excluded("opaque")
    return relative


def decode_source(data: bytes) -> str:
    """Decode without replacement. Store and restore original bytes, including BOM."""
    if len(data) > MAX_FILE_BYTES:
        raise Excluded("too_large")
    if data.startswith((codecs.BOM_UTF32_LE, codecs.BOM_UTF32_BE)):
        encoding = "utf-32"
    elif data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        encoding = "utf-16"
    else:
        encoding = "utf-8-sig"
    try:
        text = data.decode(encoding)
    except UnicodeError:
        raise Excluded("unknown_encoding") from None
    if _CONTROL.search(text):
        raise Excluded("opaque")
    if _agent_records(text) or contains_secret(text):
        raise Excluded("sensitive_content")
    return text


def validate_content(path: str, data: bytes) -> None:
    validate_path(path)
    if not isinstance(data, bytes):
        raise ValueError("Expected file bytes.")
    decode_source(data)


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def is_link(st: os.stat_result) -> bool:
    """Every Windows reparse point is out of scope, not just symbolic links."""
    return (stat.S_ISLNK(st.st_mode)
            or bool(getattr(st, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT))


def _portable_data(directory: Path) -> bool:
    """Check marker presence only. Never open the owner proof or any cache files."""
    if directory.name.casefold() != "userdata":
        return False
    try:
        (directory / ".agent-blackbox-owner").lstat()
    except FileNotFoundError:
        return False
    except OSError:
        return True  # inaccessible or ambiguous marker
    return True


def check_project_root(root: Path) -> None:
    """The selected root itself may be inside another portable copy's browser cache."""
    if any(_portable_data(p) for p in (root, *root.parents)):
        raise ValueError("private_folder")


def check_portable_tree(root: Path, relative: str) -> None:
    """Check only UserData ancestors, refusing to probe through a linked parent."""
    if "userdata" not in relative.casefold():
        return
    parts = relative.split("/")
    last = max((i for i, name in enumerate(parts) if name.casefold() == "userdata"), default=-1)
    directory = root
    for part in parts[:last + 1]:
        directory /= part
        try:
            info = directory.lstat()
        except FileNotFoundError:
            return
        if is_link(info):
            raise Excluded("link_or_special")
        if not stat.S_ISDIR(info.st_mode):
            return
        if _portable_data(directory):
            raise Excluded("sensitive_path")


def check_regular(st: os.stat_result) -> None:
    if is_link(st) or not stat.S_ISREG(st.st_mode) or st.st_nlink > 1:
        raise Excluded("link_or_special")


def identity(st: os.stat_result) -> tuple[int, int]:
    return st.st_dev, st.st_ino


def stamp(st: os.stat_result) -> str:
    return f"{st.st_dev}:{st.st_ino}:{st.st_mtime_ns}:{st.st_ctime_ns}:{st.st_size}:{st.st_mode}"


def read_regular(path: Path, limit: int = MAX_FILE_BYTES) -> tuple[bytes, os.stat_result]:
    """Bound reads and recheck the opened file, including replacement during I/O."""
    initial = path.lstat()
    check_regular(initial)
    if initial.st_size > limit:
        raise Excluded("too_large")
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    flags |= getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        opened = os.fstat(stream.fileno())
        check_regular(opened)
        if identity(initial) != identity(opened) or path.resolve(strict=True) != path.absolute():
            raise OSError("A file was replaced during capture. Retry once it is stable.")
        data = stream.read(min(opened.st_size, limit) + 1)
        final = os.fstat(stream.fileno())
    if len(data) > limit:
        raise Excluded("too_large")
    if len(data) != opened.st_size or stamp(opened) != stamp(final) or stamp(path.lstat()) != stamp(initial):
        raise OSError("A file changed during capture. Retry once it is stable.")
    return data, initial


class IgnoreRules:
    """Root-level .blackboxignore, additive only. A broken policy aborts the scan."""

    def __init__(self, root: Path):
        check_project_root(root)
        self.root = root
        self._children: dict[Path, str] = {}
        try:
            raw, _ = read_regular(root / ".blackboxignore", MAX_IGNORE_BYTES)
        except FileNotFoundError:
            raw = b""
        except (OSError, Excluded):
            raise ValueError("Cannot safely read the project's .blackboxignore.") from None
        try:
            lines = raw.decode("utf-8-sig").splitlines()
        except UnicodeError:
            raise ValueError("Save .blackboxignore as UTF-8.") from None
        self.fingerprint = digest(raw)
        self.patterns: list[tuple[bool, str]] = []
        for line in lines:
            rule = line.strip().replace("\\", "/").casefold().rstrip("/")
            if not rule or rule.startswith("#"):
                continue
            if rule.startswith("!") or len(rule) > 512 or len(self.patterns) >= 256:
                raise ValueError("Use up to 256 exclusion patterns without negation in .blackboxignore.")
            self.patterns.append(("/" in rule, rule.lstrip("/")))

    def excludes(self, relative: str) -> bool:
        """Match basename patterns at any depth and slash patterns from the root."""
        if not self.patterns:
            return False
        parts = relative.casefold().split("/")
        for index, part in enumerate(parts, 1):
            for anchored, pattern in self.patterns:
                candidate = "/".join(parts[:index]) if anchored else part
                if fnmatch.fnmatchcase(candidate, pattern):
                    return True
                # APFS may return a different canonically equivalent spelling
                # than the ignore file. Preserve the original glob semantics
                # (especially ? and character classes) and only add exclusions.
                if sys.platform == "darwin" and not (candidate.isascii() and pattern.isascii()):
                    for form in ("NFC", "NFD"):
                        if fnmatch.fnmatchcase(unicodedata.normalize(form, candidate),
                                               unicodedata.normalize(form, pattern)):
                            return True
        return False

    def check_entry(self, relative: str) -> str:
        """For a scanner already inside a checked directory."""
        validate_path(relative)
        if self.excludes(relative):
            raise Excluded("ignored")
        check_portable_tree(self.root, relative)
        return relative

    def check_directory(self, directory: Path, *, refresh: bool = False) -> None:
        """Another project's policy marks a boundary. Never open it or copy its subtree."""
        info = directory.lstat()
        if is_link(info) or not stat.S_ISDIR(info.st_mode):
            raise Excluded("link_or_special")
        version = stamp(info)
        if not refresh and self._children.get(directory) == version:
            return
        # Check names, including dangling links and case variants, before opening
        # a single child file. Do not interpret the other project's rules.
        with os.scandir(directory) as entries:
            for count, entry in enumerate(entries, 1):
                if entry.name.casefold().rstrip(" .") == ".blackboxignore":
                    raise Excluded("ignored")
                if count > MAX_ENTRIES:
                    raise ValueError("Project exceeds the entry limit. Exclude generated directories.")
        self._children[directory] = version

    def verify_directories(self) -> None:
        # Parents were checked first. A new marker or redirected directory
        # during a scan invalidates the whole pending capture.
        for directory in self._children:
            self.check_directory(directory, refresh=True)

    def check(self, relative: str) -> str:
        """Guard individual previews, writes and work from older snapshots, too."""
        self.check_entry(relative)
        folder = self.root
        for part in relative.split("/")[:-1]:
            folder /= part
            try:
                self.check_directory(folder)
            except FileNotFoundError:
                break
        return relative
