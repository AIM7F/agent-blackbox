"""Explicit Windows-only source exercise for Antigravity CLI and Codex CLI.

The first invocation collects independent observations and stops at inspection.
A second invocation with the exact reviewed digest approves this fixture alone.
Only --codex-lead links a transcript, limited to this fixture's new Codex lead.
The harness neither supplies credentials nor initiates login.
"""
from __future__ import annotations

import argparse
from contextlib import nullcontext
import ast
import ctypes
from ctypes import wintypes
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import time
from uuid import uuid4


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from acceptance.live_codex import REQUEST, verify_build  # noqa: E402
from acceptance import live_handoff  # noqa: E402
from blackbox import continuity  # noqa: E402
from blackbox.connections import launch_config  # noqa: E402
from blackbox.service import Service  # noqa: E402
from blackbox.storage import local_folder  # noqa: E402
from blackbox.vault_paths import decode_source, read_regular  # noqa: E402


SCENARIO = "live-mixed-handoff-v1"
LEAD_SCENARIO = "live-mixed-lead-v1"
UNITS = {"SECONDS_PER_MINUTE", "MINUTES_PER_HOUR"}
AUTHORS = {"implementation": "antigravity", "tests": "codex", "review": "codex"}
BINARIES = {"antigravity": "agy.exe", "codex": "codex.exe"}
SOURCE = "duration_tool.py"
TEST = "tests/test_duration_tool.py"
ALLOWED = {SOURCE, TEST, "tests/__init__.py"}
GUARDS = ("BLACKBOX_AGY_MODEL", "BLACKBOX_AGY_PROXY_PORT",
          "BLACKBOX_AGY_EXPECTED_EXIT", "BLACKBOX_AGY_UPSTREAM_PORT")
HANDOFF = "Continue the unfinished project task described in the reviewed handoff."


class Incomplete(Exception):
    """Messages here are fixed public codes, never provider output or local paths."""


def require(condition, code):
    if not condition:
        raise Incomplete(code)


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def digest(data: bytes):
    return sha256(data).hexdigest()


def guarded():
    require(all(os.environ.get(key) for key in GUARDS), "all_four_guard_fields_required")
    try:
        policy = launch_config("antigravity", "live exercise")
    except Exception:
        raise Incomplete("route_preflight_failed") from None
    require(policy.get("model") == os.environ[GUARDS[0]]
            and policy.get("proxy") == "http://127.0.0.1:" + os.environ[GUARDS[1]],
            "incomplete_route_policy")


def write_receipt(path, receipt):
    temporary = path.with_name("observation-" + uuid4().hex + ".tmp")
    with temporary.open("x", encoding="utf-8") as stream:
        json.dump(receipt, stream, indent=2, ensure_ascii=True)
        stream.flush()
        os.fsync(stream.fileno())
    temporary.replace(path)


def valid_units(data: bytes) -> bool:
    """Allow only a docstring and the two expected integer assignments."""
    items = ast.parse(data.decode("utf-8-sig")).body
    if (items and isinstance(items[0], ast.Expr) and isinstance(items[0].value, ast.Constant)
            and isinstance(items[0].value.value, str)):
        items = items[1:]
    names = set()
    for item in items:
        if (not isinstance(item, ast.Assign) or len(item.targets) != 1
                or not isinstance(item.targets[0], ast.Name) or not isinstance(item.value, ast.Constant)
                or type(item.value.value) is not int or item.value.value != 60):
            return False
        names.add(item.targets[0].id)
    return names == UNITS and len(items) == len(UNITS)


def uses_units(tree) -> bool:
    """Require actual loads of both imported names, beyond a bare import."""
    names, modules, used = {}, set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module == "units":
            names.update({a.asname or a.name: a.name for a in node.names if a.name in UNITS})
        if isinstance(node, ast.Import):
            modules.update(a.asname or a.name for a in node.names if a.name == "units")
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id in names:
            used.add(names[node.id])
        if (isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load)
                and isinstance(node.value, ast.Name) and node.value.id in modules and node.attr in UNITS):
            used.add(node.attr)
    return used == UNITS


def fixture(project: Path, approved: dict | None = None, *, lead: dict | None = None):
    """No other project files, symlinks, hard links, caches or executable startup files."""
    approved = approved or {}
    local_folder(str(project), project=True)
    require(set(approved) <= ALLOWED, "unknown_output")
    expected = {"units.py" if lead is not None else "SPEC.md"} | ({"tests", SOURCE} if approved else set())
    require({x.name for x in project.iterdir()} == expected, "unexpected_project_tree")
    if lead is not None:
        units = read_regular(project / "units.py", 2048)[0]
        require(lead["lead_file"] == "units.py" and digest(units) == lead["lead_sha256"]
                and valid_units(units) and lead["marker"].encode() not in units, "lead_changed")
    else:
        spec = read_regular(project / "SPEC.md", 4096)[0]
        require(spec == (REQUEST + "\n").encode(), "specification_changed")
    if approved:
        folder = local_folder(str(project / "tests"))
        require({"tests/" + x.name for x in folder.iterdir()} == set(approved) - {SOURCE},
                "unexpected_test_tree")
        for name, value in approved.items():
            require(digest(read_regular(project / name, 100_000)[0]) == value, "published_hash_changed")


def open_existing(work: Path, token: str, *, codex_lead=False, recovered=False):
    """Bind a second invocation to the earlier successful preflight before opening Service."""
    local_folder(str(work))
    state = local_folder(str(work / "state"))
    inspection = "review-again.json" if recovered else "evidence.json"
    evidence = json.loads(read_regular(work / inspection, 2 * 1024 * 1024)[0])
    scenario = LEAD_SCENARIO if codex_lead else SCENARIO
    require(evidence.get("scenario") == scenario and ("handoff" in evidence) == codex_lead
            and evidence.get("stage") == "inspection"
            and not evidence.get("integrated") and token == evidence["approval_digest"]
            and re.fullmatch("[a-f0-9]{64}", token)
            and all(re.fullmatch("[a-f0-9]{32}", evidence[key]) for key in ("project", "run")),
            "unrecognized_approval")
    fixture(work / "duration", lead=evidence.get("handoff"))
    db_path = state / "library.sqlite"
    read_regular(db_path, 8 * 1024 * 1024)
    db = sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)
    try:
        db.execute("PRAGMA query_only=ON")
        rows = db.execute("SELECT id,root,agent,profile IS NULL,log_path IS NULL,session_id IS NULL "
                          "FROM projects LIMIT 2").fetchall()
        require(rows == [(evidence["project"], str(work / "duration"), "codex", 1, 1, 1)],
                "not_an_isolated_project")
    finally:
        db.close()
    return evidence


def native_identity(pid: int, executable: Path) -> str | None:
    """Query a specific scheduler-reported PID only, without opening anyone's command line."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)

    def bind(name, result, *types):
        fn = getattr(kernel, name)
        fn.restype, fn.argtypes = result, types
        return fn

    handle_type, dword = wintypes.HANDLE, wintypes.DWORD
    open_process = bind("OpenProcess", handle_type, dword, wintypes.BOOL, dword)
    query = bind("QueryFullProcessImageNameW", wintypes.BOOL, handle_type, dword,
                 wintypes.LPWSTR, ctypes.POINTER(dword))
    wait = bind("WaitForSingleObject", dword, handle_type, dword)
    times = bind("GetProcessTimes", wintypes.BOOL, handle_type, *([ctypes.POINTER(wintypes.FILETIME)] * 4))
    close = bind("CloseHandle", wintypes.BOOL, handle_type)
    handle = open_process(0x00101000, False, pid)  # SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return None
    try:
        buffer, length = ctypes.create_unicode_buffer(32768), dword(32768)
        fields = [wintypes.FILETIME() for _ in range(4)]
        if (not query(handle, 0, buffer, ctypes.byref(length))
                or not times(handle, *(ctypes.byref(v) for v in fields))
                or Path(buffer.value).resolve() != executable.resolve() or wait(handle, 0) != 258):
            return None
        started = (fields[0].dwHighDateTime << 32) | fields[0].dwLowDateTime
        return digest(f"{pid}/{started}".encode())[:20]
    finally:
        close(handle)


def observe_spawns(directory: Path, binaries: dict) -> dict:
    """Observe the source service's actual child launch boundary, never logging argv or env."""
    launches = {}

    def audit(event, args):
        if event != "subprocess.Popen":
            return
        executable, line, cwd, env = args
        if not isinstance(line, str):
            return
        for provider, binary in binaries.items():
            if not line.casefold().startswith((subprocess.list2cmdline([str(binary)]) + " ").casefold()):
                continue
            folder = Path(cwd)
            relative = folder.relative_to(directory)
            role, _, attempt = folder.name.partition("-")
            if (len(relative.parts) != 2 or not re.fullmatch("[0-9a-f]{32}", relative.parts[0])
                    or AUTHORS.get(role) != provider or not re.fullmatch("[1-9][0-9]*", attempt)
                    or not isinstance(env, dict) or "--sandbox" not in line
                    or (executable and Path(executable) != binary)):
                raise PermissionError("unexpected_worker")
            if provider == "antigravity":
                required = "http://127.0.0.1:" + os.environ[GUARDS[1]]
                if (not all(env.get(k) == required for k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"))
                        or env.get("NO_PROXY") != "localhost,127.0.0.1,::1" or "--no-server" not in line
                        or "--model " + os.environ[GUARDS[0]] not in line):
                    raise PermissionError("unexpected_route")
            if provider == "codex" and ("--cd" not in line or str(folder) not in line
                                         or (role == "review" and "read-only" not in line)):
                raise PermissionError("unexpected_codex_scope")
            launches[(relative.parts[0], role, int(attempt))] = (provider, now())

    sys.addaudithook(audit)
    return launches


def active(run):
    return run["status"] == "queued" or any(
        t["status"] in ("running", "collecting") for t in run["tasks"]
    )


def observe(service, record, work, binaries, launches, save, fault=None):
    previous, identities = None, {}
    while True:
        [run] = service.request("runs", {"project": record["project"]})
        require(run["id"] == record["run"], "different_run")
        sample, alive = [], {}
        for task in run["tasks"]:
            role, provider = task["id"], task["agent"]
            attempt, pid = task["attempt"], task.get("pid")
            activity = task.get("activity") or {}
            sample.append([role, provider, attempt, task["status"], pid, task.get("error"),
                           activity.get("kind"), activity.get("commands", 0)])
            if not pid or task["status"] != "running" or provider != AUTHORS[role]:
                continue
            folder = (work / "state/projects" / record["project"] / "collaboration/work"
                      / run["id"] / f"{role}-{attempt}")
            require(Path(task["workspace"]) == folder and local_folder(str(folder)) == folder,
                    "unexpected_workspace")
            seen = launches.get((run["id"], role, attempt))
            identity = native_identity(pid, binaries[provider])
            if not identity or not seen or seen[0] != provider:
                continue
            alive[role] = identity
            if identity not in identities:
                item = {"provider": provider, "role": role, "pid": pid, "identity": identity,
                        "attempt": attempt, "folder": folder.name, "spawned": seen[1], "seen": now(),
                        "image_and_workspace_verified": True}
                identities[identity] = item
                record["processes"].append(item)
        if set(alive) == {"implementation", "tests"} and len(set(alive.values())) == 2:
            overlap = [alive["implementation"], alive["tests"]]
            if overlap not in record["overlap"]:
                record["overlap"].append(overlap)
        if previous != sample:
            record["observations"].append({"at": now(), "tasks": sample})
            previous = sample
            save()
            print(now(), " ".join(f"{s[0]}={s[3]}({s[2]})" for s in sample), flush=True)
        if fault and not fault.used and set(alive) == {"implementation", "tests"}:
            tasks = {t["id"]: t for t in run["tasks"]}
            target = tasks["tests"]
            signal = (target.get("activity") or {}).get("kind")
            if signal in ("connected", "waiting", "message", "command", "tool") and target["attempt"] == 1:
                proof = fault.interrupt(run["id"], target, alive["tests"], native_identity, now)
                neighbor = native_identity(tasks["implementation"]["pid"], binaries["antigravity"])
                proof.update(activity=signal, peer_continued=bool(neighbor and neighbor == alive["implementation"]),
                             peer=alive["implementation"])
                record["interruption"] = proof
                save()
        if not active(run):
            if fault:
                require(fault.used and record["interruption"]["peer_continued"], "fault_not_observed")
                task = next(t for t in run["tasks"] if t["id"] == "tests")
                attempts = task["attempts"]
                record["interruption"]["attempts"] = [
                    {k: a.get(k) for k in ("agent", "attempt", "status", "error", "exit_code", "finished_at")}
                    for a in attempts
                ]
                save()
                require(len(attempts) == 2 and attempts[0]["error"] == "interrupted"
                        and attempts[0]["status"] == "failed" and attempts[0]["exit_code"] == 1
                        and attempts[1]["status"] == "done" and attempts[1]["exit_code"] == 0,
                        "interrupted_worker_not_recovered")
            return run
        time.sleep(0.6)


def verify_trajectory(record, run):
    require(run["id"] == record["run"] and run["goal"] == HANDOFF, "unexpected_run")
    tasks = {t["id"]: t for t in run["tasks"]}
    require(set(tasks) == set(AUTHORS) and len(run["tasks"]) == 3, "unexpected_roles")
    record["tasks"] = [{
        "role": t["id"], "provider": t["agent"], "status": t["status"], "attempt": t["attempt"],
        "started": t.get("launched_at"), "finished": t.get("finished_at"), "error": t.get("error"),
        "exit_code": t.get("exit_code"), "tool_events": len(t["evidence"]),
        "files": [p for p in t["files"] if p in ALLOWED],
    } for t in run["tasks"]]
    verdict = run["review"]
    reviewed = verdict["reviewed_files"]
    require(isinstance(reviewed, list) and all(path in ALLOWED for path in reviewed)
            and len(reviewed) == len(set(reviewed)), "unexpected_review_paths")
    record["review"] = {"verdict": verdict["verdict"], "tests": verdict["tests"],
                        "reviewed_files": sorted(reviewed), "conflict_count": len(run["conflicts"])}
    require(run["status"] == "ready" and not run["conflicts"]
            and verdict["verdict"] == "approve" and verdict["tests"] == "passed", "review_not_ready")
    final = {}
    for role, task in tasks.items():
        require(task["agent"] == AUTHORS[role] and task["status"] == "done"
                and task["exit_code"] == 0 and not task["error"], "worker_not_complete")
        matches = [p for p in record["processes"]
                   if (p["role"], p["attempt"], p["provider"]) == (role, task["attempt"], AUTHORS[role])]
        require(len(matches) == 1 and matches[0]["image_and_workspace_verified"], "missing_process_observation")
        final[role] = matches[0]["identity"]
    require(len(set(final.values())) == 3 and [final["implementation"], final["tests"]] in record["overlap"],
            "parallel_execution_not_observed")
    require(all(tasks[k]["finished_at"] <= tasks["review"]["launched_at"] for k in ("implementation", "tests"))
            and tasks["review"]["evidence"], "independent_review_not_observed")
    outputs = set(tasks["implementation"]["files"]) | set(tasks["tests"]["files"])
    require(tasks["implementation"]["files"] == [SOURCE] and TEST in tasks["tests"]["files"]
            and set(tasks["tests"]["files"]) <= ALLOWED - {SOURCE} and not tasks["review"]["files"]
            and set(verdict["reviewed_files"]) == outputs, "unexpected_file_ownership")
    record["parallel"] = record["independent_review"] = True
    return outputs


def inspect(service, project, run, receipt):
    lead = receipt.get("handoff")
    fixture(project, lead=lead)
    wanted = verify_trajectory(receipt, run)
    ref = {"project": receipt["project"], "run": run["id"]}
    changes = service.request("proposals", ref)
    require({c["path"] for c in changes} == wanted and len(changes) == len(wanted), "unexpected_proposal")
    reviewer = run["tasks"][-1]
    folder = local_folder(reviewer["workspace"])
    expected = (project.parent / "state/projects" / receipt["project"] / "collaboration/work"
                / run["id"] / f"review-{reviewer['attempt']}")
    require(folder == expected, "unexpected_reviewer_workspace")
    blobs = {}
    for change in changes:
        path = change["path"]
        require(change["before"] is None and change["kind"] == "added" and not change["conflict"],
                "existing_or_conflicting_file")
        view = service.request("proposal_preview", {**ref, "path": path})
        local_folder(str((folder / path).parent))
        data = read_regular(folder / path, 100_000)[0]
        require(not view["truncated"] and not view["conflict"] and view["before"] is None
                and view["after"] == decode_source(data) and digest(data) == change["after"],
                "preview_failed_integrity_check")
        blobs[path] = data
    source = ast.parse(decode_source(blobs[SOURCE]))
    markers = [
        item.value.value for item in source.body if isinstance(item, (ast.Assign, ast.AnnAssign))
        and isinstance(item.value, ast.Constant) and isinstance(item.value.value, str)
        and any(isinstance(target, ast.Name) and target.id == "FORMAT_ID"
                for target in (item.targets if isinstance(item, ast.Assign) else [item.target]))
    ]
    require(len(markers) == 1 and digest(markers[0].encode()) == receipt["decision_digest"]
            and markers[0].encode() in blobs[TEST] and b"FORMAT_ID" in blobs[TEST],
            "shared_decision_not_recovered")
    approved = {c["path"]: c["after"] for c in changes}
    receipt["shared_decision_in_source_and_tests"] = True
    payload = {**ref, "brief": receipt["brief_digest"], "approved": approved}
    if receipt["scenario"] == LEAD_SCENARIO:
        require(lead and lead["marker"] == markers[0] and lead["brief_digest"] == receipt["brief_digest"],
                "lead_brief_changed")
        lead["lead_unchanged"] = digest(read_regular(folder / "units.py", 2048)[0]) == lead["lead_sha256"]
        lead["recipient_uses_lead"] = uses_units(source)
        lead["marker_in_tests"] = markers[0].encode() in blobs[TEST]
        lead["distinct_recipients"] = all(
            p["pid"] != lead["lead_pid"] and p["identity"] != lead["lead_identity"]
            for p in receipt["processes"])
        require(lead["lead_unchanged"] and lead["recipient_uses_lead"] and lead["distinct_recipients"],
                "lead_not_preserved_or_reused")
        payload["lead"] = lead["lead_sha256"]
    token = digest(json.dumps(payload, sort_keys=True).encode())
    return approved, token


def prepare_lead(service, project, key, receipt, save, binary):
    """Use only the live lead's UUID and remove the link before any recipient can start."""
    class LeadClient:
        def call(self, method, **params):
            return service.request(method, params)

    def observe_lead():
        lead = receipt["handoff"]
        if "lead_identity" not in lead:
            lead["lead_identity"] = native_identity(lead["lead_pid"], binary)
        save()

    guarded()
    receipt.update(stage="lead", route_preflight=True)
    live_handoff.prepare(LeadClient(), project, key, receipt, observe_lead, binary, timeout=None)
    lead = receipt["handoff"]
    [row] = service.request("state", {})["projects"]
    require(row["id"] == key and not row["session_linked"] and lead.get("native_eligible")
            and lead.get("lead_recorded") and lead["lead_identity"] and lead["marker_absent_in_lead"],
            "lead_session_not_confirmed")
    fixture(project, lead=lead)
    marker = lead["marker"]
    decision = (row["next_steps"] + " Keep units.py unchanged. Import and use both SECONDS_PER_MINUTE "
                "and MINUTES_PER_HOUR from units.py in duration_tool.py. Include a unittest asserting "
                "FORMAT_ID equals the exact string literal above.")
    service.request("edit", {"project": key, "fields": {"next_steps": decision}})
    return marker, decision


def lead_brief(packet):
    """Forward only a real historical request excerpt. Never relay terminal output or obsolete role limits."""
    excerpt = "You are the first author of a small Python duration library."
    matches = [e for e in packet["events"] if e["kind"] == "request"
               and re.fullmatch(r"codex:[1-9][0-9]*", e.get("source") or "")
               and excerpt in e["text"] and "units.py" in e["text"]]
    require(len(matches) == 1, "lead_record_not_recovered")
    coverage = dict(packet["coverage"])
    coverage["events_omitted"] += len(packet["events"]) - 1
    coverage["fields_shortened"] += 1
    safe = dict(packet, events=[dict(matches[0], text=excerpt)], coverage=coverage)
    brief = continuity.render_packet(safe, "en")
    require(matches[0]["ref"] in brief and excerpt in brief and "units.py" in brief,
            "lead_reference_missing")
    return brief


def run_live(work, receipt, save, *, interrupt_test_worker=False):
    project, library = work / "duration", work / "state"
    with_lead = receipt["scenario"] == LEAD_SCENARIO
    if with_lead:
        from blackbox.jobs_windows import create_attempt
        # Use the same private, inheritable controller ACL as production workers.
        # Rename only this newly-created, still-empty directory on the same volume.
        parent = work / "work" / uuid4().hex
        parent.mkdir(mode=0o700, parents=True)
        pending = parent / "implementation-1"
        create_attempt(pending)
        pending.rename(project)
        require(not any(project.iterdir()), "lead_directory_not_empty")
    else:
        project.mkdir(mode=0o700)
        (project / "SPEC.md").write_bytes((REQUEST + "\n").encode())
        fixture(project)
    service = Service(library)
    try:
        service.request("settings", {"fields": {"language": "en", "blocked_agents": ["claude", "gemini"]}})
        state = service.request("state", {})
        binaries = {entry["id"]: Path(entry["path"]) for entry in state["agents"]
                    if entry["id"] in BINARIES and entry["available"]}
        require(set(binaries) == set(BINARIES) and all(
            path.name.lower() == BINARIES[name] and not path.resolve().is_relative_to(work)
            for name, path in binaries.items()), "native_executables_required")
        key = service.request("protect", {"agent": "codex", "root": str(project), "goal": REQUEST})["id"]
        receipt["project"] = key
        if with_lead:
            marker, decision = prepare_lead(service, project, key, receipt, save, binaries["codex"])
        else:
            marker = "decision_" + uuid4().hex[:12]
            decision = ("In addition to the specification, declare a top-level string constant FORMAT_ID "
                        "in duration_tool.py with the exact literal value " + marker +
                        ". Include a unittest asserting FORMAT_ID equals that exact string literal.")
            service.request("edit", {"project": key, "fields": {"next_steps": decision}})
        receipt["decision_digest"] = digest(marker.encode())
        require(marker not in REQUEST, "marker_already_present")
    finally:
        service.close()
    service = Service(library)
    launched = False
    try:
        fixture(project, lead=receipt.get("handoff"))
        packet = service.request("packet", {"project": key, "target": "antigravity", "language": "en"})
        brief = lead_brief(packet["packet"]) if with_lead else packet["markdown"]
        require(packet["packet"]["project"]["goal"] == REQUEST
                and packet["packet"]["project"]["next_steps"] == decision
                and marker in brief and "format_duration" in brief and not packet["packet"]["runs"],
                "reviewed_brief_incomplete")
        receipt.update(brief_digest=digest(brief.encode()), decision_only_in_brief=True,
                       source="codex_synthetic_session" if with_lead else "codex_project_metadata",
                       recipient="antigravity", recovered_after_restart=True)
        launches = observe_spawns(library / "projects" / key / "collaboration/work", binaries)
        guarded()
        receipt.update(route_preflight=True, stage="running")
        if with_lead:
            receipt["handoff"].update(brief_digest=receipt["brief_digest"], recovered_after_service_restart=True,
                                      recipient_started=now())
        save()
        fault = None
        if interrupt_test_worker:
            from acceptance.interrupt_fixture import SoleTestChild
            fault = SoleTestChild(library / "projects" / key / "collaboration/work", binaries["codex"])
        launched = True
        with fault.track() if fault else nullcontext():
            run = service.request("handoff", {"project": key, "target": {"id": "antigravity"},
                                             "partners": [{"id": "codex"}], "language": "en",
                                             "text": brief, "confirmed": True})
            receipt["run"] = run["id"]
            run = observe(service, receipt, work, binaries, launches, save, fault)
        approved, token = inspect(service, project, run, receipt)
        receipt.update(stage="inspection", proposed=approved, approval_digest=token,
                       original_intact=True, inspected_at=now())
        print("Proposals ready for human inspection. Inspect every listed file in the review copy.")
        print("Review folder relative to the exercise:", "state/projects/" + key + "/collaboration/work/"
              + run["id"] + "/review-" + str(run["tasks"][-1]["attempt"]))
        print("Files:", *sorted(set(approved) | ({"units.py"} if with_lead else set())))
        flags = "--codex-lead --integrate" if with_lead else "--integrate"
        print("After inspection, approve with", flags, token)
    finally:
        if launched:
            # A failed observation does not authorize stopping a live provider.
            while any(active(r) for r in service.request("runs", {"project": key})):
                time.sleep(1)
        service.close()


def integrate(work, receipt, token, save):
    project = work / "duration"
    lead = receipt.get("handoff")
    service = Service(work / "state")
    try:
        ref = {"project": receipt["project"], "run": receipt["run"]}
        [run] = service.request("runs", {"project": ref["project"]})
        approved, current = inspect(service, project, run, receipt)
        require(approved == receipt["proposed"] and current == token, "approval_changed")
        response = service.request("integrate", {**ref, "paths": sorted(approved),
                                   "expected": dict.fromkeys(approved), "proposed": approved, "confirmed": True})
        require(response["run"]["status"] == "integrated", "integration_incomplete")
        fixture(project, approved, lead=lead)
        receipt.update(integrated=True, integrated_at=now(), stage="verification", output_digests=approved)
        save()
    finally:
        service.close()
    fixture(project, approved, lead=lead)
    if lead is not None:
        # live_handoff uses a shorter task tuple with the PID at index 3.
        assessment = {"handoff": dict(lead), "observations": [{"tasks": [
            [p["role"], "running", p["attempt"], p["pid"]] for p in receipt["processes"]]}]}
        passed = live_handoff.assess(project, assessment)
        receipt["lead_verification"] = {
            k: assessment["handoff"][k] for k in ("lead_unchanged", "recipient_uses_lead",
                                                  "marker_in_tests", "marker_in_runtime", "distinct_recipients")}
        require(passed, "runtime_handoff_not_verified")
        receipt["handoff_verified"] = True
        fixture(project, approved, lead=lead)
    checks = verify_build(project)
    receipt["build_and_execution"] = checks
    require(len(checks) == 4 and all(c["passed"] for c in checks), "independent_build_or_execution_failed")
    receipt.update(stage="complete", passed=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live-codex-and-agy", action="store_true", required=True,
                        help="Authorize this isolated exercise with existing signed-in CLIs and quota")
    parser.add_argument("--work", type=Path, required=True, help="Fresh local D: folder outside this repository")
    parser.add_argument("--codex-lead", action="store_true",
                        help="Run an extra Codex author and link only this new fixture session")
    parser.add_argument("--integrate", metavar="DIGEST", help="Approve already inspected fixture files by digest")
    parser.add_argument("--interrupt-test-worker", action="store_true",
                        help="Once only. Terminate the first test worker created in this disposable exercise.")
    args = parser.parse_args()
    if args.interrupt_test_worker and (args.integrate is not None or args.codex_lead):
        parser.error("Interruption requires a fresh exercise without a lead or integration.")
    work = args.work
    if os.name != "nt" or not work.is_absolute() or work.drive.upper() != "D:" or ".." in work.parts:
        parser.error("Use a new absolute Windows directory on D:.")
    receipt = {"scenario": LEAD_SCENARIO if args.codex_lead else SCENARIO,
               "started": now(), "observations": [], "processes": [],
               "overlap": [], "stage": "preflight", "passed": False, "integrated": False}
    destination = None
    try:
        require(not work.is_relative_to(ROOT) and not ROOT.is_relative_to(work), "choose_external_work_folder")
        local_folder(str(work.parent))
        if args.integrate is not None:
            receipt = open_existing(work, args.integrate, codex_lead=args.codex_lead)
            output = work / "integration.json"
            require(not output.exists() and not output.is_symlink() and not output.is_junction(),
                    "integration_receipt_already_exists")
            destination = output
        else:
            require(all(os.environ.get(key) for key in GUARDS), "all_four_guard_fields_required")
            work.mkdir(mode=0o700, exist_ok=False)
            destination = work / "evidence.json"
        scratch = work / ("scratch-" + uuid4().hex)
        scratch.mkdir(mode=0o700)
        os.environ.update({k: str(scratch) for k in ("TMP", "TEMP", "TMPDIR")})
        def save():
            write_receipt(destination, receipt)

        if args.integrate is None:
            run_live(work, receipt, save, interrupt_test_worker=args.interrupt_test_worker)
        else:
            integrate(work, receipt, args.integrate, save)
        receipt["finished"] = now()
        save()
        print("Stage:", receipt["stage"], "Full acceptance:", "passed" if receipt["passed"] else "pending")
        return 0
    except Exception as exc:
        code = str(exc) if isinstance(exc, Incomplete) else type(exc).__name__
        if destination is not None:
            receipt.update(failure=code, finished=now(), passed=False)
            write_receipt(destination, receipt)
        print("Incomplete:", code)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
