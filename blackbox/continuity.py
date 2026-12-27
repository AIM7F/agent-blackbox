"""Bounded, offline project summaries. No session, account or file operations."""

from __future__ import annotations

import hashlib
from html import unescape
import json
import re
import unicodedata
from datetime import UTC, datetime
from typing import Iterable
from urllib.parse import unquote

from .continuity_contract import (
    AGENTS, EVENT_KINDS, FORMAT, MAX_EVENTS, MAX_EVIDENCE, MAX_HISTORY, MAX_PACKET_BYTES,
    MAX_PATHS, MAX_RENDER_CHARS, MAX_RUNS, MAX_TASKS, RUN_STATES, SOURCE_PATTERN, TASK_STATES,
    TEST_RESULTS, VERDICTS, VERSION, validate_shape,
)
from .continuity_render import HISTORY_SCOPE, SAVED_ONLY, _quote, render
from .privacy import contains_secret
from .vault_paths import Excluded, path_key, validate_path

_SOURCE = re.compile(SOURCE_PATTERN)
_PATH_START = r"""(?:
    [a-z]:[\\/]
    | \\\\ | (?:~|\.\.|\$(?:HOME|USERPROFILE|env:\w+)|\$\{(?:HOME|USERPROFILE|env:\w+)\})[\\/]
    | (?<![\w./\\])[\\/](?=\S)
    | (?<![a-z0-9._/-])/(?:home|users|private|tmp|var|root|opt|mnt|etc|volumes)/
    | %[a-z0-9_]+%[\\/]
    | (?<![\w.\\/-])[\w.$-]{1,63}\\(?=\S)
)"""
_REMOTE_START = r"""(?:
    (?:[a-z][a-z0-9+.\-]{1,20}://|mailto:|data:[a-z]+/|javascript:|www\.)
    | (?<![\w.+\-])[\w.+\-]{1,128}@[\w.\-]{1,253}\.[^\W\d_][\w-]{0,62}
)"""
# Commands often contain unquoted home paths with spaces, punctuation or
# localized names. Look ahead to a bounded final separator before trimming
# trailing prose. Bare Windows account names have the same form as a relative
# backslash path. Structured file lists use normalized forward slashes.
_LOCAL_OR_REMOTE = re.compile(
    rf"""(?ix)
    (["'])(?:{_PATH_START}|{_REMOTE_START})[^"<>]{{0,2048}}?\1
    | {_PATH_START} (?:[^"\r\n<>]{{0,2048}}[\\/])?[^\s"<>，。；、,;]*
    | {_REMOTE_START} [^\s"'<>，。；、,;]*
    """
)
_REDACTED = "[private]"
# Only a masked header, assignment or option ending a quoted field in a
# rendered brief. Suffixes and indented continuations are never boundaries.
_MASKED_FIELD = re.compile(
    r"""(?<![^\s'"])(?:[\w.-]{1,96}[ \t]*[:=][ \t]*|--?[\w.-]{1,96}[ \t]+)"""
    r"""\[REDACTED\](?="(?: · e-[0-9a-f]{16})?(?:\r?\n\S[^\r\n]{0,63} · |\Z))"""
)
_BRIEF_TITLES = {"Agent Blackbox · " + label + " · " + VERSION
                 for label in ("工程交接与恢复摘要", "Project continuity brief")}
_ORIGIN = re.compile(r" · e-[0-9a-f]{16}\Z")
_MAX_EVENT_CHARS = 6_400
_ENCODING = re.compile(r"%(?:[0-9A-Fa-f]{2})|&(?:#[0-9]{1,8}|#[xX][a-fA-F0-9]{1,8}|[A-Za-z]{2,24});")


def _list(value: object) -> list:
    return value if isinstance(value, list) else []


def _choice(value: object, allowed: tuple[str, ...], default: str | None = None) -> str | None:
    option = value.lower() if isinstance(value, str) else None
    return option if option in allowed else default


def _count(value: object) -> int | None:
    return value if type(value) is int and 0 <= value < 2**53 else None


def _iso(value: object) -> str | None:
    if not isinstance(value, str) or len(value) > 40:
        return None
    try:
        stamp = datetime.fromisoformat(value)
        if stamp.tzinfo is not None:
            return stamp.astimezone(UTC).isoformat().replace("+00:00", "Z")
    except (ValueError, OverflowError):
        pass
    return None


def _ref(prefix: str, *keys: object) -> str:
    # Pseudonymous references do not expose user paths, account IDs or native
    # resume handles. Re-exporting the same source record yields the same ref.
    text = json.dumps([prefix, *keys], ensure_ascii=True, separators=(",", ":"), default=str)
    return prefix + "-" + hashlib.sha256(text.encode("ascii")).hexdigest()[:16]


def _import_quotes(text: str) -> str:
    """Unpack one verified layer of JSON quoting in an imported display brief."""
    if len(text) > MAX_RENDER_CHARS or text.partition("\n")[0] not in _BRIEF_TITLES:
        return _REDACTED
    # A literal backslash, drive prefix or real location must never acquire
    # an exemption just because another part of the note contains a quote.
    if (r"\\" in text or re.search(r"(?i)(?<!\w)[a-z]:[\\/]", text)
            or _LOCAL_OR_REMOTE.search(text.replace(r'\"', '"'))):
        return _REDACTED
    lines = []
    for line in text.split("\n"):
        if r'\"' not in line:
            lines.append(line)
            continue
        label, separator, body = line.partition(' · "')
        if not separator or not label or '"' in label or "\\" in label:
            return _REDACTED
        tail = _ORIGIN.search(body)
        origin = tail[0] if tail else ""
        encoded = '"' + body.removesuffix(origin)
        try:
            field = json.loads(encoded)
        except ValueError:
            return _REDACTED
        # Refuse non-canonical escapes, nested escape layers and anything
        # unsafe when considered independently of its surrounding record.
        if ("\\" in field or _quote(field, 1200) != encoded or _filtered(field) != field):
            return _REDACTED
        lines.append(label + " · " + field + origin)
    return "\n".join(lines)


def _filtered(text: str, *, imported: bool = False) -> str:
    # Filter before clipping so a truncated token can never evade detection.
    if len(text) > 32_768 or contains_secret(text):
        return _REDACTED
    # Folding headers into one line can absorb the next record. Quoting an
    # assignment again can make an escaped quote look like a new value.
    # Remove only the already filtered field, then run all ordinary checks.
    if imported and text.startswith("Agent Blackbox · "):
        text = _MASKED_FIELD.sub(_REDACTED, text)
        if r'\"' in text:
            text = _import_quotes(text)
            if contains_secret(text):
                return _REDACTED
    visible = "".join(
        " " if ch.isspace() else ch for ch in text
        if ch.isspace() or unicodedata.category(ch) not in {"Cf", "Cc", "Cs"}
    )
    visible = unicodedata.normalize("NFC", " ".join(visible.split()))
    if visible != text and contains_secret(visible):
        return _REDACTED
    clean = _LOCAL_OR_REMOTE.sub(_REDACTED, visible).strip()
    decoded = unicodedata.normalize("NFKC", clean)
    for _ in range(4):
        if not _ENCODING.search(decoded):
            break
        before = decoded
        decoded = unicodedata.normalize("NFKC", unescape(unquote(decoded)))
        if decoded == before:
            break
    else:
        # Repeatedly wrapped values that exceed the decoding budget cannot
        # safely be certified for sharing.
        if _ENCODING.search(decoded):
            return _REDACTED
    if decoded != visible and (contains_secret(decoded) or _LOCAL_OR_REMOTE.search(decoded)):
        return _REDACTED
    return clean


def _relative(path: object) -> str | None:
    if not isinstance(path, str) or not 0 < len(path) <= 320:
        return None
    path = path.replace("\\", "/")
    if _filtered(path) != path:
        return None
    try:
        normalized = unicodedata.normalize("NFKC", path)
        if normalized != path:
            validate_path(normalized)
        return validate_path(path)
    except Excluded:
        return None


def _paths(values: object, cap: int, budget: int) -> list[str]:
    selected: list[str] = []
    seen: set[str] = set()
    for raw in _list(values)[:1024]:
        path = _relative(raw)
        if path and path_key(path) not in seen and len(path) <= budget:
            selected.append(path)
            seen.add(path_key(path))
            budget -= len(path)
            if len(selected) == cap:
                break
    return selected


class _Summary:
    """One export context. The only data crossing the boundary is allowlisted."""

    def __init__(self, project: dict) -> None:
        self.project_ref = _ref("p", project.get("id") or project.get("name"))
        self.shortened = 0
        self.redacted = 0

    def text(self, raw: object, limit: int, *, imported: bool = False) -> str | None:
        if isinstance(raw, list):
            raw = "\n".join(v for v in raw[:40] if isinstance(v, str))
        if not isinstance(raw, str):
            return None
        clean = _filtered(raw, imported=imported)
        if _REDACTED in clean and clean != raw:
            self.redacted += 1
        if len(clean) > limit:
            clean = clean[:limit-1].rstrip() + "…"
            self.shortened += 1
            if _filtered(clean) != clean:
                clean = _REDACTED
                self.redacted += 1
        return clean or None

    def project(self, row: dict) -> dict:
        return {
            "ref": self.project_ref, "name": self.text(row.get("name"), 120),
            "agent": _choice(row.get("agent"), AGENTS),
            "goal": self.text(row.get("goal"), 2048),
            "notes": self.text(row.get("notes"), 1600),
            "constraints": self.text(row.get("constraints"), 1300),
            "architecture": self.text(row.get("architecture"), 1000),
            "next_steps": self.text(row.get("next_steps"), 1200),
        }

    def change_record(self, row: dict, latest: bool = False) -> dict:
        paths = _paths(row.get("paths"), MAX_PATHS if latest else 8, 2300 if latest else 480)
        omitted = _count(row.get("paths_omitted")) or 0
        return {
            "ref": _ref("s", self.project_ref, row.get("id") or row.get("at")),
            "at": _iso(row.get("at")), "changes": _count(row.get("changes")),
            "paths": paths, "paths_omitted": omitted + len(_list(row.get("paths"))) - len(paths),
        }

    def snapshot(self, row: dict) -> dict:
        git = row.get("git") if isinstance(row.get("git"), dict) else {}
        head = git.get("head")
        return {
            **self.change_record(row, latest=True),
            "reason": self.text(row.get("reason"), 80), "files": _count(row.get("files")),
            "skipped": _count(row.get("skipped")),
            "git": {
                "available": git.get("available") if type(git.get("available")) is bool else None,
                "branch": self.text(git.get("branch"), 120),
                "head": head.lower() if isinstance(head, str) and re.fullmatch("[a-fA-F0-9]{7,64}", head) else None,
                "dirty": git.get("dirty") if type(git.get("dirty")) is bool else None,
            },
        }

    def earlier_changes(self, rows: list[dict], latest: dict | None) -> list[dict]:
        seen = {latest["ref"]} if latest else set()
        result = []
        for row in rows[1:101]:
            if not row.get("paths"):
                continue
            item = self.change_record(row)
            if item["paths"] and item["ref"] not in seen:
                result.append(item)
                seen.add(item["ref"])
                if len(result) == MAX_HISTORY:
                    break
        return result

    def events(self, rows: list[dict]) -> list[dict]:
        # Keep the initial request and reserve space for each evidence type
        # before recent chat can consume the entire budget.
        sample = rows if len(rows) <= 2048 else rows[:256] + rows[-1792:]
        entries = []
        for row in sample:
            if not isinstance(row, dict) or row.get("kind") not in EVENT_KINDS:
                continue
            source = row.get("source")
            if isinstance(source, str) and source.partition(":")[0] == "import":
                # A copied note must not become a new request or test record
                # if a caller supplies the wrong kind.
                row = dict(row, kind="note", source="import")
            entries.append(row)
        if entries and all(_iso(r.get("at")) for r in entries):
            entries.sort(key=lambda r: datetime.fromisoformat(r["at"]))
        first = next((i for i, r in enumerate(entries) if r["kind"] == "request"), None)
        latest = {r["kind"]: i for i, r in enumerate(entries)}
        wanted = ("constraint", "error", "test", "decision", "request", "result", "task", "command", "claim", "note")
        order = [first] if first is not None else []
        order.extend(latest[k] for k in wanted if k in latest)
        order.extend(reversed(range(len(entries))))
        selected = {}
        refs, dedup, raw_seen = set(), set(), set()
        remaining = _MAX_EVENT_CHARS
        scan_budget = 500_000
        for i in dict.fromkeys(order):
            row = entries[i]
            kind = row["kind"]
            raw = row.get("text")
            imported = row.get("source") == "import"
            if not isinstance(raw, str) or (kind, imported, raw) in raw_seen:
                continue
            if len(raw) > scan_budget:
                continue
            scan_budget -= len(raw)
            raw_seen.add((kind, imported, raw))
            limit = 800 if i == first or imported else 510
            text = self.text(raw, min(limit, remaining), imported=imported)
            if not text or (kind, imported, text) in dedup:
                continue
            at = _iso(row.get("at"))
            source = row.get("source")
            if not isinstance(source, str) or not _SOURCE.fullmatch(source):
                source = None
            ref = _ref("e", self.project_ref, row.get("id") or [kind, source, at, text])
            if ref in refs:
                continue
            selected[i] = {"ref": ref, "kind": kind, "at": at, "text": text, "source": source}
            refs.add(ref)
            dedup.add((kind, imported, text))
            remaining -= len(text)
            if len(selected) == MAX_EVENTS or remaining < 80:
                break
        return [selected[i] for i in sorted(selected)]

    def evidence(self, task: dict) -> list[dict]:
        records = [item for item in _list(task.get("evidence"))[-24:] if isinstance(item, dict)]
        priority = {item["kind"]: i for i, item in enumerate(records) if item.get("kind") in ("error", "test")}
        indexes = [*priority.values(), *reversed(range(len(records)))]
        rows = []
        for i in sorted(list(dict.fromkeys(indexes))[:MAX_EVIDENCE]):
            item = records[i]
            code = item.get("exit_code")
            raw = item.get("text")
            rows.append({
                "kind": _choice(item.get("kind"), ("command", "result", "test", "error"), "other"),
                "exit_code": code if type(code) is int and -(2**31) <= code < 2**32 else None,
                "text": self.text(raw, 160),
                "truncated": bool(item.get("truncated")) or (isinstance(raw, str) and len(raw) > 160),
            })
        return rows

    def run(self, row: dict, index: int) -> dict:
        ref = _ref("r", self.project_ref, row.get("id") or [row.get("at"), index])
        review = row.get("review") if isinstance(row.get("review"), dict) else {}
        all_tasks = _list(row.get("tasks"))
        tasks = []
        ids = {}
        for pos, task in enumerate(all_tasks[:MAX_TASKS]):
            if not isinstance(task, dict):
                continue
            key = str(task.get("id") or pos)
            if key in ids:
                continue
            ids[key] = _ref("t", ref, key)
            tasks.append({
                "ref": ids[key], "title": self.text(task.get("title"), 180),
                "agent": _choice(task.get("agent"), AGENTS),
                "status": _choice(task.get("status"), TASK_STATES, "unknown"),
                "detail": self.text(task.get("detail"), 260),
                "acceptance": self.text(task.get("acceptance"), 200),
                "files": _paths(task.get("files"), 6, 320),
                "depends": _list(task.get("depends") or task.get("depends_on")),
                "evidence": self.evidence(task),
            })
        for task in tasks:
            task["depends"] = list(dict.fromkeys(
                ids[str(key)] for key in task["depends"] if str(key) in ids
            ))
        supplied_conflicts = _list(row.get("conflicts"))
        conflicts = _paths(supplied_conflicts, 12, 840)
        return {
            "ref": ref, "status": _choice(row.get("status"), RUN_STATES, "unknown"),
            "goal": self.text(row.get("goal"), 600), "tasks": tasks,
            "tasks_omitted": len(all_tasks) - len(tasks),
            "detail": self.text(row.get("detail"), 300),
            "conflicts": conflicts, "conflicts_omitted": len(supplied_conflicts) - len(conflicts),
            "integrated_files": _paths(row.get("integrated_files"), 12, 840),
            "review": {
                "verdict": _choice(review.get("verdict"), VERDICTS, "unverified"),
                "tests": _choice(review.get("tests"), TEST_RESULTS, "unverified"),
                "reason": self.text(review.get("reason"), 300),
                "reviewed_files": _paths(review.get("reviewed_files"), 12, 960),
            },
        }


def build_packet(
    project: dict, events: list[dict], snapshots: list[dict], runs: list[dict],
    target: str | None = None, *, saved_only: bool = False,
) -> dict:
    """Build one project's brief. Snapshots and runs are newest first."""
    if target is not None and target not in AGENTS:
        raise ValueError("Unknown target agent")
    if saved_only and runs:
        raise ValueError("An archive-only brief cannot include a live queue")
    summary = _Summary(project)
    selection = summary.events(events)
    selected_runs = [
        summary.run(row, i) for i, row in enumerate(runs[:MAX_RUNS]) if isinstance(row, dict)
    ]
    snapshot = summary.snapshot(snapshots[0]) if snapshots else None
    history = summary.earlier_changes(snapshots, snapshot)
    event_count = max(len(events), _count(project.get("events")) or 0)
    snapshot_count = max(len(snapshots), _count(project.get("snapshots")) or 0)
    packet = {
        "format": FORMAT, "version": VERSION,
        "project": summary.project(project), "target": target,
        "snapshot": snapshot, "recent_changes": history, "events": selection, "runs": selected_runs,
        "coverage": {
            "events_omitted": event_count - len(selection),
            "runs_omitted": len(runs) - len(selected_runs),
            "snapshots_omitted": snapshot_count - int(snapshot is not None) - len(history),
            "fields_shortened": summary.shortened,
            "redacted_values": summary.redacted,
        },
        "extensions": {HISTORY_SCOPE: SAVED_ONLY} if saved_only else {},
    }
    # Non-BMP text and escaped quotes can encode much larger than their display
    # length. Prefer the newest run over an oversized, unusable file.
    while len(packet["runs"]) > 1 and len(_encode(packet).encode("utf-8")) > MAX_PACKET_BYTES:
        packet["runs"].pop()
        packet["coverage"]["runs_omitted"] += 1
    dump_packet(packet)
    return packet


def _strings(value: object) -> Iterable[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for child in value.values():
            yield from _strings(child)
    elif isinstance(value, list):
        for child in value:
            yield from _strings(child)


def _validate(packet: dict) -> None:
    validate_shape(packet)
    if any(contains_secret(key + "=" + value) for key, value in packet["extensions"].items()):
        raise ValueError("Unsafe extension")
    if any(_filtered(text) != text for text in _strings(packet)):
        raise ValueError("Unsafe text")
    path_groups = [record["paths"] for record in packet["recent_changes"]]
    if packet["snapshot"]:
        path_groups.append(packet["snapshot"]["paths"])
    for run in packet["runs"]:
        path_groups.extend((run["conflicts"], run["review"]["reviewed_files"], run["integrated_files"]))
        path_groups.extend(task["files"] for task in run["tasks"])
    for paths in path_groups:
        if len({path_key(path) for path in paths}) != len(paths) or any(_relative(path) != path for path in paths):
            raise ValueError("Unsafe or ambiguous path")


def _encode(packet: dict) -> str:
    return json.dumps(packet, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def dump_packet(packet: dict) -> str:
    """Return canonical UTF-8 JSON text. Refuse unsupported or unsafe inputs."""
    try:
        _validate(packet)
        text = _encode(packet)
        if len(text.encode("utf-8")) > MAX_PACKET_BYTES:
            raise ValueError("Too large")
        return text
    except (ValueError, TypeError, OverflowError, RecursionError):
        raise ValueError("Invalid or unsafe Agent Blackbox continuity packet") from None


def _unique(pairs: list[tuple[str, object]]) -> dict:
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("Duplicate property")
    return data


def _invalid_number(_: str) -> None:
    raise ValueError("Only integers are permitted")


def load_packet(text: str) -> dict:
    """Parse data only. No file I/O, URL resolution, process launch or writes."""
    try:
        if not isinstance(text, str) or len(text) > MAX_PACKET_BYTES or len(text.encode("utf-8")) > MAX_PACKET_BYTES:
            raise ValueError("Invalid size")
        packet = json.loads(
            text.removeprefix("\ufeff"), object_pairs_hook=_unique,
            parse_float=_invalid_number, parse_constant=_invalid_number,
        )
        _validate(packet)
        return packet
    except (ValueError, TypeError, OverflowError, RecursionError):
        raise ValueError("Invalid or unsafe Agent Blackbox continuity packet") from None


def render_packet(packet: dict, language: str = "zh", *, max_chars: int = MAX_RENDER_CHARS) -> str:
    """Render a non-executable, quoted brief. This does not resume an agent."""
    dump_packet(packet)
    if type(max_chars) is not int or not 1000 <= max_chars <= MAX_RENDER_CHARS:
        raise ValueError("Choose a limit between 1000 and 12000 characters")
    return render(packet, language, max_chars)
