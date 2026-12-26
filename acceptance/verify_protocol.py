"""Check the public 1.0 interchange contract offline with synthetic data.

Run from source with python -I -B acceptance/verify_protocol.py. No providers,
logs, vault, network, user paths or file writes. Historical checks read only
published summaries and do not repeat their service or live-agent exercises.
"""

from __future__ import annotations

import hashlib
import json
import re
import stat
import sys
from copy import deepcopy
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT))

from blackbox.continuity import build_packet, dump_packet, load_packet, render_packet

LIMIT = 262_144
AGENTS = ("codex", "claude", "gemini", "antigravity")
SAMPLE = "schemas/continuity-1.0.example.json"
SCHEMA = "schemas/continuity-1.0.schema.json"
FAKE_HEADER = " ".join(("Authorization" + chr(58), "Bearer", "Q" * 28))
FAKE_PATH = "X:" + "/fictional/local-marker/work.py"


class Failure(Exception):
    """Diagnostics are fixed labels, never serialized input or exception text."""


def check(condition, label):
    if not condition:
        raise Failure(label)


def rejects(label, function, *args, **kwargs):
    try:
        function(*args, **kwargs)
    except ValueError:
        return
    raise Failure(label + " accepted by " + function.__name__)


def published(filename):
    path = ROOT
    for part in Path(filename).parts:
        path /= part
        info = path.lstat()
        linked = getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        check(not stat.S_ISLNK(info.st_mode) and not linked, "linked public fixture")
    check(stat.S_ISREG(info.st_mode) and info.st_size <= LIMIT, "public fixture size")
    with path.open("rb") as handle:
        data = handle.read(LIMIT + 1)
    check(len(data) <= LIMIT, "public fixture changed size")
    return data.decode("utf-8-sig")


def unique(pairs):
    record = dict(pairs)
    check(len(pairs) == len(record), "duplicate public key")
    return record


def reference(kind, *ids):
    data = json.dumps([kind, *ids], ensure_ascii=True, separators=(",", ":")).encode("ascii")
    return kind + "-" + hashlib.sha256(data).hexdigest()[:16]


def shape(value, rule):
    """Only the draft 2020-12 keywords used by this published schema. No URI resolution."""
    kinds = {"object": dict, "array": list, "string": str, "integer": int,
             "boolean": bool, "null": type(None)}
    allowed = rule["type"]
    check(type(value) in [kinds[t] for t in (allowed if type(allowed) is list else [allowed])],
          "public field type")
    check(value == rule.get("const", value) and value in rule.get("enum", [value]), "public enum")
    if type(value) is dict:
        check(value.keys() >= set(rule.get("required", ())), "public required fields")
        check(len(value) <= rule.get("maxProperties", len(value)), "property limit")
        for key, item in value.items():
            if "propertyNames" in rule:
                shape(key, rule["propertyNames"])
            child = rule.get("properties", {}).get(key, rule["additionalProperties"])
            check(type(child) is dict, "extra field")
            shape(item, child)
    elif type(value) is list:
        check(len(value) <= rule["maxItems"], "public array limit")
        for item in value:
            shape(item, rule["items"])
    elif type(value) is str:
        check(rule.get("minLength", 0) <= len(value) <= rule.get("maxLength", len(value)),
              "public string limit")
        if "pattern" in rule:
            check(re.fullmatch(rule["pattern"], value), "public pattern")
        if "format" in rule:
            check(rule["format"] == "date-time" and datetime.fromisoformat(value).tzinfo, "UTC time")
    elif type(value) is int:
        check(rule["minimum"] <= value <= rule["maximum"], "public integer range")


def roundtrip(packet, schema):
    shape(packet, schema)
    encoded = json.dumps(packet, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":"))
    check(len(encoded.encode("utf-8")) <= LIMIT, "encoded byte budget")
    check(dump_packet(packet) == encoded and load_packet(encoded) == packet, "canonical round trip")
    return encoded


def fixture():
    project = {"id": "scope-城市", "name": "Orbit", "agent": "codex", "goal": "Empty input",
               "notes": FAKE_HEADER, "constraints": "Local", "architecture": "Parser and tests",
               "next_steps": "Check inputs", "profile_label": "local-marker",
               "session_id": "local-marker", "root": FAKE_PATH}
    events = [{"id": 1, "kind": "request", "text": "Empty input", "source": "codex:1"},
              {"id": 2, "kind": "decision", "text": "Keep UTF-8", "source": "manual"}]
    events.extend({"id": n, "kind": "claim", "text": f"Step {n}", "source": "antigravity"}
                  for n in range(3, 4002))
    paths = [f"src/file{i}.py" for i in range(35)] + [".env", "../outside", FAKE_PATH]
    snapshots = [{"id": i, "at": f"2026-06-0{8 - i}T10:00:00Z", "paths": paths,
                  "paths_omitted": 2, "changes": 40, "files": 41, "skipped": 1, "reason": "manual",
                  "git": {"available": True, "dirty": False, "head": "abcdef1", "branch": "main"}}
                 for i in range(1, 8)]
    tasks = [{"id": "code", "agent": "antigravity", "status": "done", "files": ["src/main.py"],
              "title": "Implement", "workspace": FAKE_PATH, "output": "local-marker"},
             {"id": "review", "agent": "claude", "status": "blocked", "depends": ["code"],
              "evidence": [{"kind": "test", "text": "测试" * 90, "exit_code": 1},
                           {"kind": "error", "text": "Missing input"}]}]
    runs = [{"id": i, "status": "blocked", "tasks": tasks, "conflicts": ["src/main.py", ".env"],
             "review": {"verdict": "approve", "tests": "failed", "reviewed_files": ["src/main.py"]}}
            for i in range(1, 5)]
    return project, events, snapshots, runs


def check_writer(schema):
    project, events, snapshots, runs = fixture()
    packet = build_packet(project, events, snapshots, runs, "gemini")
    packet["extensions"]["org.example.color"] = "extension-marker"
    text = roundtrip(packet, schema)
    check(all(value not in text for value in ("local-marker", ".env", "Q" * 20, "scope-城市")),
          "private fields")
    check(packet["coverage"] == {"events_omitted": 3969, "snapshots_omitted": 2,
                                 "runs_omitted": 1, "fields_shortened": 3, "redacted_values": 1},
          "loss accounting")
    rows = packet["events"]
    check(len(rows) == 32 and sum(len(row["text"]) for row in rows) <= 6400 and
          [rows[i]["text"] for i in (0, 1, -1)] == ["Empty input", "Keep UTF-8", "Step 4001"],
          "earlier requirement, decision and recent evidence")
    scope = reference("p", project["id"])
    check(packet["project"]["ref"] == scope and rows[0]["ref"] == reference("e", scope, 1),
          "project and event identity")
    for i, snap in enumerate([packet["snapshot"], *packet["recent_changes"]], 1):
        check(snap["ref"] == reference("s", scope, i) and len(snap["paths"]) == (32 if i == 1 else 8)
              and snap["paths_omitted"] + len(snap["paths"]) == 40, "snapshot provenance and loss")
    for i, run in enumerate(packet["runs"], 1):
        ref = reference("r", scope, i)
        code, review = run["tasks"]
        check(run["ref"] == ref and code["ref"] == reference("t", ref, "code") and
              review["ref"] == reference("t", ref, "review") and review["depends"] == [code["ref"]],
              "run-local task identities")
        check(run["conflicts_omitted"] == 1 and review["evidence"][0]["truncated"] and
              review["evidence"][1]["exit_code"] is None, "conflict and evidence loss")
    other = build_packet(dict(project, id="other"), events[:2], snapshots[:1], runs[:1])
    check(other["events"][0]["ref"] != rows[0]["ref"] and
          other["runs"][0]["tasks"][0]["ref"] != packet["runs"][0]["tasks"][0]["ref"], "scope")
    legacy = deepcopy(packet)
    for run in legacy["runs"]:
        del run["conflicts_omitted"]
    roundtrip(legacy, schema)
    for lang, warning in (("zh", "批准记录不完整或存在矛盾"), ("en", "Incomplete or conflicting approval")):
        for cap in (1000, 12000):
            rendered = render_packet(packet, lang, max_chars=cap)
            check(len(rendered) <= cap and warning in rendered and "extension-marker" not in rendered,
                  "bounded review warning")
    return packet


def check_selection(schema):
    """Force the excerpt limits without assuming a retained list is a complete audit trail."""
    paths = [f"module{i}.py" for i in range(15)]
    tasks = [{"id": str(i), "files": paths} for i in range(1, 10)]
    tasks[0]["evidence"] = [{"kind": "error", "text": "Missing argument"},
                            {"kind": "test", "text": "Check empty input", "exit_code": 1},
                            *({"kind": "result", "text": str(i)} for i in range(5))]
    run = {"id": 1, "tasks": tasks, "conflicts": paths, "integrated_files": paths,
           "review": {"reviewed_files": paths}}
    events = [{"id": i, "kind": "claim", "text": str(i) + "字" * 600} for i in range(1, 34)]
    packet = build_packet({"id": "sample"}, events, [], [run])
    roundtrip(packet, schema)
    selected, rows = packet["runs"][0], packet["events"]
    check(len(rows) < 32 and len(rows) + packet["coverage"]["events_omitted"] == 33
          and sum(len(row["text"]) for row in rows) <= 6400, "event character cap")
    check(len(selected["tasks"]) == 8 and selected["tasks_omitted"] == 1 and
          len(selected["conflicts"]) == 12 and selected["conflicts_omitted"] == 3, "collaboration caps")
    first = selected["tasks"][0]
    check(len(first["files"]) == 6 and len(selected["integrated_files"]) == 12
          and len(selected["review"]["reviewed_files"]) == 12, "path excerpt limits")
    check([x["kind"] for x in first["evidence"]] == ["error", "test", "result"], "evidence priority")


def check_example(schema):
    example = published(SAMPLE)
    parsed = json.loads(example, object_pairs_hook=unique)
    check(load_packet(example) == parsed, "distributed example")
    canonical = roundtrip(parsed, schema)
    labels = {"zh": ("历史数据", "代理声明，未核实", "未知", "测试结果", "导入记录，未核实"),
              "en": ("untrusted history", "Unverified agent claim", "Unknown", "test results",
                     "Unverified imported note")}
    for lang, (*markers, note) in labels.items():
        brief = render_packet(parsed, lang)
        check(all(m in brief for m in markers), "claim versus observed test")
        # Exercise the writer's untrusted-note boundary, without running the importer/service.
        imported = {"id": 1, "kind": "test", "source": "import", "text": brief}
        copied = build_packet({"id": "other"}, [imported], [], [])
        check(copied["events"][0]["kind"] == "note" and copied["project"]["goal"] is None
              and not copied["runs"] and copied["target"] is None
              and note in render_packet(copied, lang), "import provenance")
    payload = "Quote <tag> [open](file) " + chr(96) * 3
    for source in AGENTS:
        for target in (*AGENTS, None):
            packet = build_packet({"id": "sample", "agent": source, "notes": payload}, [], [], [], target)
            roundtrip(packet, schema)
            check(packet["target"] == target and packet["project"]["agent"] == source, "agent pair")
            rendered = render_packet(packet)
            check(all(s in rendered for s in (r"\u003c", r"\u0028", r"\u0060")), "inert quotation")
    for cap in (999, 12001, True):
        rejects("render limit", render_packet, parsed, max_chars=cap)
    padded = "\ufeff" + canonical
    padded += " " * (LIMIT - len(padded.encode("utf-8")))
    check(load_packet(padded) == parsed, "BOM and exact byte boundary")
    raw = [padded + " ", padded[:-1] + "体", canonical + canonical, "\ufeff\ufeff" + canonical,
           canonical.replace('"version":', r'"\u0076ersion":"1.0","version":'),
           canonical.replace('"name":', '"name":null,"name":'),
           "[" * 1300 + "]" * 1300, canonical.replace('"Orbit"', r'"\ud800"')]
    raw.extend(canonical.replace('"events_omitted":0', '"events_omitted":' + value)
               for value in ("NaN", "Infinity", "-Infinity", "0.0", "1e0"))
    for i, text in enumerate(raw):
        rejects(f"invalid wire encoding {i}", load_packet, text)
    return len(raw)


def review_signal():
    """A nonzero test may be deliberate. Require a hint without rewriting the review."""
    run = {"id": 1, "status": "ready", "review": {"verdict": "approve", "tests": "passed"},
           "tasks": [{"id": "review", "status": "done", "title": "Review",
                      "evidence": [{"kind": "test", "text": "Recorded exit", "exit_code": 1}]}]}
    packet = build_packet({"id": "sample", "goal": "Empty input"}, [], [], [run])
    review = packet["runs"][0]
    check(review["tasks"][0]["evidence"][0]["exit_code"] == 1 and
          review["review"]["tests"] == "passed", "test and review remain distinct")
    run["tasks"][0]["evidence"].append({"kind": "test", "exit_code": 0})
    rerun = build_packet({"id": "sample", "goal": "Empty input"}, [], [], [run])
    for lang, marker in (("en", "nonzero test exit"), ("zh", "非零测试退出码")):
        check(marker in render_packet(packet, lang, max_chars=1000), "missing nonzero test warning")
        check(marker not in render_packet(rerun, lang), "stale warning after successful rerun")
    return {"warning_for_nonzero_exit_with_reported_pass": True, "same_task_success_clears_warning": True}


def missing_fields(row, rule, path=()):
    """Derive negative cases for every required field, using one row per array."""
    if type(row) is list and row:
        yield from missing_fields(row[0], rule["items"], (*path, 0))
    elif type(row) is dict and "properties" in rule:
        for key in rule["required"]:
            yield (*path, key)
        for key, child in rule["properties"].items():
            yield from missing_fields(row[key], child, (*path, key))


def check_rejections(packet, schema):
    def reject(label, changed):
        rejects(label, load_packet, json.dumps(changed))
        rejects(label, dump_packet, changed)
        rejects(label, render_packet, changed)

    removed = list(missing_fields(packet, schema))
    for path in removed:
        changed = deepcopy(packet)
        row = changed
        for key in path[:-1]:
            row = row[key]
        del row[path[-1]]
        reject("missing " + ".".join(map(str, path)), changed)
    first, second = packet["runs"][:2]
    code, review = first["tasks"]
    cases = [
        ("version", "1.1"), ("version", 1.0), ("format", "other"), ("target", "other"),
        ("$ref", "https://example.invalid/schema"), ("project.profile", "profile"),
        ("runs.0.approval", True), ("coverage.events_omitted", True),
        ("coverage.runs_omitted", 2 ** 53), ("coverage.snapshots_omitted", -1),
        ("events.0.at", "2026-02-30T10:00:00Z"), ("events.1.ref", packet["events"][0]["ref"]),
        ("events.0.source", "import"), ("events.0.source", "antigravity:1"),
        ("events.0.source", "codex:0"), ("events.0.text", "bad\u202evalue"),
        ("project.goal", "bad\x00value"), ("project.notes", FAKE_PATH),
        ("extensions", {"__proto__": "object"}), ("extensions", {"org.example.a": FAKE_HEADER}),
        ("extensions", {"org.example.a": "https%253A%252F%252Fexample.invalid"}),
        ("extensions", {f"org.example.v{i}": "value" for i in range(13)}),
        ("snapshot", None), ("recent_changes.0.ref", packet["snapshot"]["ref"]),
        ("snapshot.paths", ["src/a.py", "SRC/A.py"]), ("recent_changes.0.paths", ["../file.py"]),
        ("runs.0.review.reviewed_files", [".env"]), ("runs.0.integrated_files", [FAKE_PATH]),
        ("runs.0.tasks.0.files", ["node_modules/x.js"]), ("runs.1.ref", first["ref"]),
        ("runs.1.tasks.0.ref", code["ref"]), ("runs.0.tasks.0.depends", [review["ref"]]),
        ("runs.0.tasks.1.depends", [code["ref"]] * 2),
        ("runs.0.tasks.1.depends", [second["tasks"][0]["ref"]]),
        ("runs.0.tasks.1.depends", ["t-" + "0" * 16]),
    ]
    for locator, value in cases:
        changed = deepcopy(packet)
        row = changed
        *steps, key = locator.split(".")
        for part in steps:
            row = row[int(part)] if type(row) is list else row[part]
        row[key] = value
        reject(locator, changed)
    return len(removed), len(cases)


def receipts():
    """An independent cross-check of summary fields, never a rerun or identity proof."""
    modes = {}
    for leaf, mode in (("windows-local-05", "source-process"), ("windows-packaged", "packaged-interpreter")):
        record = json.loads(published(f"docs/acceptance-results/{leaf}.json"), object_pairs_hook=unique)
        cases = {c["case"] for c in record["cases"] if c["result"] == "PASS"}
        check(record["schema"] == "agent-blackbox.acceptance.v1" and record["result"] == "PASS" and
              record["mode"] == mode and {"portable_handoff_import_consent", "private_location_export_filter",
              "same_folder_profile_isolation", "bounded_history_after_detaching_transcript"} <= cases,
              "historical service checks")
        history = record["bounded_history"]
        check(history["session_partial"] is True and history["library_events"] == 4001
              and history["exported_events"] == 32 and history["earlier_decision_in_export"] is True
              and record["invalid_packet_variants_rejected"] == 15, "historical export checks")
        modes[mode] = record["invalid_packet_variants_rejected"]
    for name, checks in (("live", ("brief_recovered_after_service_restart", "lead_finished_before_handoff",
                                   "new_decision_present_in_runtime_and_tests")),
                         ("mixed-lead", ("lead_brief_recovered", "recovered_metadata_and_decision",
                                         "approval_bound_to_project_run_brief_and_files"))):
        row = json.loads(published(f"docs/acceptance-results/windows-{name}-verification.json"),
                         object_pairs_hook=unique)
        check(row["result"] == "PASS" and all(row["checks"][key] is True for key in checks),
              "historical brief checks")
    ui = json.loads(published("docs/acceptance-results/windows-electron-desktop.json"),
                    object_pairs_hook=unique)
    check(ui["verified"] is True and ui["liveProvider"] is False and
          {"target-preview-without-agent-launch", "recovery-preview-copy-export-no-overwrite",
           "second-project-isolated-until-explicit-transfer"} <= set(ui["checks"]),
          "historical desktop preview checks")
    return {"prior_rejections": modes, "prior_brief_summaries": 2, "desktop_preview": True,
            "rerun": False}


def verify():
    for name in ("protocol.md", "protocol.zh-CN.md"):
        doc = published("docs/" + name)
        check(all(term in doc for term in (SAMPLE, SCHEMA, "agent-blackbox.continuity", "262,144",
                                           "conflicts_omitted", "6,400", "1,792", *AGENTS)), "guide contract")
    schema = json.loads(published(SCHEMA), object_pairs_hook=unique)
    check(schema["$schema"] == "https://json-schema.org/draft/2020-12/schema", "schema draft")
    wire = check_example(schema)
    packet = check_writer(schema)
    check_selection(schema)
    missing, invalid = check_rejections(packet, schema)
    return {"result": "PASS", "scope": "offline-synthetic-packet-only", "version": "1.0",
            "agent_labels": len(AGENTS) * (len(AGENTS) + 1), "invalid_wire": wire,
            "missing_fields": missing, "invalid_records": invalid, "previous_reports": receipts(),
            "observation": review_signal()}


if __name__ == "__main__":
    try:
        result = verify()
    except Exception as error:
        print(json.dumps({"result": "FAIL", "reason": str(error) if isinstance(error, Failure)
                          else type(error).__name__}))
        raise SystemExit(1) from None
    print(json.dumps(result, sort_keys=True))
