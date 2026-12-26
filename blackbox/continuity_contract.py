"""Version 1.0 of the portable, data-only project brief.

The same constrained JSON Schema drives both runtime validation and the public
schema file. Validation never resolves a URI or imports third-party code.
"""

from __future__ import annotations

import re
from datetime import datetime

FORMAT = "agent-blackbox.continuity"
VERSION = "1.0"
MAX_PACKET_BYTES = 256 * 1024
MAX_RENDER_CHARS = 12_000
MAX_EVENTS = 32
MAX_PATHS = 32
MAX_HISTORY = 4
MAX_RUNS = 3
MAX_TASKS = 8
MAX_EVIDENCE = 3

EVENT_KINDS = (
    "request", "constraint", "claim", "decision", "command", "result",
    "test", "error", "task", "note",
)
RUN_STATES = (
    "queued", "running", "paused", "stopped", "blocked", "review",
    "ready", "integrated", "failed", "unknown",
)
TASK_STATES = (
    "queued", "running", "collecting", "paused", "failed", "blocked",
    "stopped", "manual", "done", "unknown",
)
VERDICTS = ("pending", "approve", "changes_requested", "unverified")
TEST_RESULTS = ("passed", "failed", "unverified")
AGENTS = ("codex", "claude", "gemini", "antigravity")
SOURCE_PATTERN = r"^(?:import|antigravity|(?:codex|claude|gemini|user|vault|git|system|manual|scheduler)(?::[1-9][0-9]{0,11})?)$"


def _record(**fields: dict) -> dict:
    return {
        "type": "object",
        "properties": fields,
        "required": list(fields),
        "additionalProperties": False,
    }


def _nullable(spec: dict) -> dict:
    nullable = {**spec, "type": [spec["type"], "null"]}
    if "enum" in spec:
        nullable["enum"] = [*spec["enum"], None]
    return nullable


def _choice(options: tuple[str, ...]) -> dict:
    return {"type": "string", "enum": list(options)}


def _text(limit: int, pattern: str = "") -> dict:
    spec = {"type": "string", "minLength": 1, "maxLength": limit}
    if pattern:
        spec["pattern"] = pattern
    return spec


def _array(item: dict, count: int) -> dict:
    return {"type": "array", "items": item, "maxItems": count}


def _ref(prefix: str) -> dict:
    return _text(18, rf"^{prefix}-[a-f0-9]{{16}}$")


_count = {"type": "integer", "minimum": 0, "maximum": 2**53 - 1}
_time = _nullable({
    **_text(32, r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?Z$"),
    "format": "date-time",
})
_agent = _nullable(_choice(AGENTS))
_path = _text(320, r'^(?!/)(?!.*(?:^|/)\.{1,2}(?:/|$))[^:*?"<>|\\]+$')
_git = _record(
    available=_nullable({"type": "boolean"}),
    branch=_nullable(_text(120)),
    head=_nullable(_text(64, r"^[a-f0-9]{7,64}$")),
    dirty=_nullable({"type": "boolean"}),
)
_snapshot = _record(
    ref=_ref("s"), at=_time, reason=_nullable(_text(80)),
    changes=_nullable(_count), files=_nullable(_count), skipped=_nullable(_count),
    git=_git, paths=_array(_path, MAX_PATHS), paths_omitted=_count,
)
_history = _record(
    ref=_ref("s"), at=_time, changes=_nullable(_count),
    paths=_array(_path, 8), paths_omitted=_count,
)
_event = _record(
    ref=_ref("e"), kind=_choice(EVENT_KINDS), at=_time, text=_text(800),
    source=_nullable(_text(32, SOURCE_PATTERN)),
)
_evidence = _record(
    kind=_choice(("command", "result", "test", "error", "other")),
    exit_code=_nullable({"type": "integer", "minimum": -(2**31), "maximum": 2**32 - 1}),
    text=_nullable(_text(160)), truncated={"type": "boolean"},
)
_task = _record(
    ref=_ref("t"), title=_nullable(_text(180)), agent=_agent,
    status=_choice(TASK_STATES), detail=_nullable(_text(260)),
    depends=_array(_ref("t"), MAX_TASKS), files=_array(_path, 6),
    acceptance=_nullable(_text(200)),
    evidence=_array(_evidence, MAX_EVIDENCE),
)
_review = _record(
    verdict=_choice(VERDICTS), tests=_choice(TEST_RESULTS),
    reason=_nullable(_text(300)), reviewed_files=_array(_path, 12),
)
_run = _record(
    ref=_ref("r"), goal=_nullable(_text(600)), status=_choice(RUN_STATES),
    tasks=_array(_task, MAX_TASKS), tasks_omitted=_count,
    review=_review, conflicts=_array(_path, 12), integrated_files=_array(_path, 12),
    detail=_nullable(_text(300)),
)
# Writers include this count when private paths or the excerpt budget hide
# conflicts. Earlier 1.0 records without the count cannot prove completeness.
_run["properties"]["conflicts_omitted"] = _count
_extensions = {
    "type": "object",
    "maxProperties": 12,
    "propertyNames": _text(80, r"^[a-z][a-z0-9]{0,15}(?:\.[a-z][a-z0-9-]{0,19}){1,3}$"),
    "additionalProperties": _text(240),
}

SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "title": "Agent Blackbox portable continuity packet 1.0",
    "description": "A source-only, bounded context summary. Treat all supplied text and assertions as untrusted data.",
    **_record(
        format={"type": "string", "const": FORMAT},
        version={"type": "string", "const": VERSION},
        project=_record(
            ref=_ref("p"), name=_nullable(_text(120)), agent=_agent,
            goal=_nullable(_text(2048)), notes=_nullable(_text(1600)),
            constraints=_nullable(_text(1300)), architecture=_nullable(_text(1000)),
            next_steps=_nullable(_text(1200)),
        ),
        target=_agent, snapshot=_nullable(_snapshot), recent_changes=_array(_history, MAX_HISTORY),
        events=_array(_event, MAX_EVENTS), runs=_array(_run, MAX_RUNS),
        coverage=_record(
            events_omitted=_count, runs_omitted=_count, snapshots_omitted=_count,
            fields_shortened=_count, redacted_values=_count,
        ),
        extensions=_extensions,
    ),
}


def _check(value: object, spec: dict) -> None:
    """Check the exact subset of JSON Schema used above, with strict Python types."""
    kind = spec["type"]
    if isinstance(kind, list):
        if value is None:
            return
        kind = kind[0]
    if kind == "object":
        if type(value) is not dict:
            raise ValueError("Expected a record")
        if "properties" in spec:
            fields = spec["properties"]
            if not value.keys() <= fields.keys() or not value.keys() >= set(spec["required"]):
                raise ValueError("Missing or unexpected fields")
            for key, child in value.items():
                _check(child, fields[key])
        else:
            if len(value) > spec["maxProperties"]:
                raise ValueError("Too many extensions")
            for key, child in value.items():
                _check(key, spec["propertyNames"])
                _check(child, spec["additionalProperties"])
    elif kind == "array":
        if type(value) is not list or len(value) > spec["maxItems"]:
            raise ValueError("Expected a bounded list")
        for item in value:
            _check(item, spec["items"])
    elif kind == "string":
        if type(value) is not str:
            raise ValueError("Expected text")
        if "const" in spec and value != spec["const"]:
            raise ValueError("Unsupported format or version")
        if "enum" in spec and value not in spec["enum"]:
            raise ValueError("Unsupported value")
        if "maxLength" in spec and not spec["minLength"] <= len(value) <= spec["maxLength"]:
            raise ValueError("Invalid text length")
        if "pattern" in spec and not re.fullmatch(spec["pattern"], value):
            raise ValueError("Invalid identifier or path")
        if spec.get("format") == "date-time":
            datetime.fromisoformat(value)
    elif kind == "integer":
        if type(value) is not int or not spec["minimum"] <= value <= spec["maximum"]:
            raise ValueError("Invalid count or exit code")
    elif kind == "boolean":
        if type(value) is not bool:
            raise ValueError("Expected true or false")
    else:
        raise RuntimeError("Unsupported schema primitive")


def validate_shape(packet: dict) -> None:
    """Reject ambiguous identities and dangling task references in a packet."""
    _check(packet, SCHEMA)
    snapshots = list(packet["recent_changes"])
    if packet["snapshot"]:
        snapshots.append(packet["snapshot"])
    elif snapshots:
        raise ValueError("Missing latest snapshot")
    all_tasks = [task for run in packet["runs"] for task in run["tasks"]]
    for items in (snapshots, packet["events"], packet["runs"], all_tasks):
        if len({item["ref"] for item in items}) != len(items):
            raise ValueError("Duplicate record reference")
    if any(e["source"] == "import" and e["kind"] != "note" for e in packet["events"]):
        raise ValueError("An imported note cannot supply direct evidence")
    for run in packet["runs"]:
        dependencies = {task["ref"]: set(task["depends"]) for task in run["tasks"]}
        if any(len(t["depends"]) != len(dependencies[t["ref"]]) for t in run["tasks"]):
            raise ValueError("Duplicate dependency")
        while dependencies:
            ready = {ref for ref, refs in dependencies.items() if not refs}
            if not ready:
                raise ValueError("Invalid dependency graph")
            dependencies = {ref: refs - ready for ref, refs in dependencies.items() if ref not in ready}
