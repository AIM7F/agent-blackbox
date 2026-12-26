"""Correlate direct Python test receipts with paths in the assembled review copy.

This validates structured CLI evidence. It does not execute code, follow paths
from a command, or infer a subprocess working directory from a provider claim.
"""
from __future__ import annotations

from pathlib import PurePosixPath, PureWindowsPath
import re


_PYTHON = re.compile(
    r"(?:(?:py(?:thon[0-9.]*)?(?:\.exe)?)\s+(?:-[IBqsEu0-9.]+\s+)*-m\s+"
    r"(?P<module>unittest|pytest)|(?P<program>pytest)(?:\.exe)?)(?:\s+(?P<args>.*))?", re.I
)
_WORD = re.compile(r"""(?:[^\s"']+|"[^"]*"|'[^']*')(?=\s|$)""")
_RESULT = re.compile(r"^Ran ([1-9]\d{0,6}) tests? in [0-9.]+s\s+OK(?: \(skipped=(\d{1,7})\))?\s*\Z", re.M)
_OK = re.compile(r"^(\w+) \(([\w.]+)\)(?:\s*\n[^\n]*)? \.\.\. ok\s*$", re.M)
_PYTEST_CASE = re.compile(r"^([^\r\n:]+\.py)::(\S+) +PASSED(?:\s+\[\s*\d+%\])?\s*$", re.M)
_PYTEST_TOTAL = re.compile(r"\b([1-9]\d{0,6}) passed\b[^\n]*\s*\Z")


def _parts(raw: str, workspace) -> tuple[tuple[str, ...], bool] | None:
    """Lexical binding only. Reject drives, device, network and traversal paths."""
    if not raw or raw.startswith(("\\\\", "//", "~")) or "\x00" in raw:
        return None
    cls = PureWindowsPath if PureWindowsPath(str(workspace)).drive else PurePosixPath
    path = cls(raw)
    root = cls(str(workspace))
    if ".." in path.parts or not root.is_absolute():
        return None
    absolute = path.is_absolute()
    if absolute:
        try:
            path = path.relative_to(root)
        except ValueError:
            return None
    elif path.anchor or path.drive:
        return None
    if any(x.endswith((" ", ".")) or ":" in x for x in path.parts):
        return None
    return path.parts, absolute


def _words(text: str) -> list[str] | None:
    result = []
    offset = 0
    for match in _WORD.finditer(text):
        if text[offset:match.start()].strip():
            return None
        s = match[0]
        result.append(s[1:-1] if s[0] in "\"'" else s)
        offset = match.end()
    if text[offset:].strip() or len(result) > 96:
        return None
    return result


def _unittest(args, output, workspace, expected):
    if args[:1] != ["discover"] or not set(args).intersection(("-v", "--verbose")):
        return None
    root = "."
    found = False
    i = 1
    while i < len(args):
        flag = args[i]
        i += 1
        if flag in ("-s", "--start-directory") and i < len(args) and not found:
            root = args[i]
            found = True
            i += 1
        elif flag not in ("-v", "--verbose", "-b", "--buffer"):
            return None
    parts = _parts(root, workspace)
    match = _RESULT.search(output)
    if parts is None or not match:
        return None
    prefix, absolute = parts
    modules = set()
    for file in expected:
        path = PurePosixPath(file)
        if path.parts[:len(prefix)] != prefix or len(path.parts) <= len(prefix):
            return None
        name = ".".join(path.with_suffix("").parts[len(prefix):])
        if name in modules:
            return None
        modules.add(name)
    executed = int(match[1]) - int(match[2] or 0)
    successful = set()
    reported = set()
    for case in _OK.finditer(output[:match.start()]):
        method, suite = case.groups()
        parts = suite.split(".")
        # CPython versions differ in whether the method appears inside ().
        if parts[-1] == method:
            parts.pop()
        if len(parts) < 2:
            return None
        successful.add((tuple(parts), method))
        reported.add(".".join(parts[:-1]))
    if executed < 1 or len(successful) != executed or not modules.issubset(reported):
        return None
    return executed, absolute


def _pytest(args, output, workspace, expected):
    if not set(args).intersection(("-v", "-vv", "--verbose")):
        return None
    targets = []
    for arg in args:
        if arg in ("-v", "-vv", "--verbose", "-q", "--disable-warnings", "-s", "--no-header",
                   "--color=no", "--tb=short", "--tb=line"):
            continue
        if arg.startswith("-") or (parts := _parts(arg, workspace)) is None:
            return None
        targets.append(parts)
    total = _PYTEST_TOTAL.search(output)
    if not total or re.search(r"\b[1-9]\d* (?:failed|errors?)\b", total[0], re.I):
        return None
    successful, files = set(), set()
    for row in _PYTEST_CASE.finditer(output[:total.start()]):
        local = _parts(row[1], workspace)
        if not local:
            return None
        file = "/".join(local[0])
        successful.add((file, row[2]))
        files.add(file)
    if len(successful) != int(total[1]) or not set(expected).issubset(files):
        return None
    if targets and any(not any(PurePosixPath(name).parts[:len(p)] == p for p, _ in targets)
                       for name in expected):
        return None
    return len(successful), bool(targets and all(is_absolute for _, is_absolute in targets))


def python_tests(changes: list[str]) -> list[str]:
    return sorted({p for p in changes if p.endswith(".py") and
                   (PurePosixPath(p).name.startswith("test") or p.endswith("_test.py"))})


def receipt(command: str, output: str, workspace, files: list[str]) -> dict | None:
    """Accept one complete verbose run. Never combine unrelated tool events."""
    if not files or len(command) > 8192 or len(output) > 128 * 1024:
        return None
    match = _PYTHON.fullmatch(command)
    if not match or (args := _words(match["args"] or "")) is None:
        return None
    runner = (match["module"] or match["program"]).lower()
    check = _unittest if runner == "unittest" else _pytest
    result = check(args, output.replace("\r\n", "\n"), workspace, files)
    if not result:
        return None
    executed, absolute = result
    return {"runner": runner, "executed": executed, "binding": "absolute" if absolute else "listed",
            "matched_files": files}
