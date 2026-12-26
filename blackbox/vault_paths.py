"""Shared source-file policy and bounded I/O for snapshots and isolated jobs."""

from __future__ import annotations

import codecs
import fnmatch
import hashlib
import os
from pathlib import Path
import re
import stat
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
    ".agent-blackbox", ".blackbox", ".blackboxignore", ".codex", ".claude",
    ".gemini", ".ssh", ".gnupg", ".aws", ".azure", ".kube", ".docker",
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
    if any(is_sensitive_path(part) for part in parts) or contains_secret(relative):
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
    if contains_secret(text):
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
        return False

    def check(self, relative: str) -> str:
        validate_path(relative)
        if self.excludes(relative):
            raise Excluded("ignored")
        return relative
