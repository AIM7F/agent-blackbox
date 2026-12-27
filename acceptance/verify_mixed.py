"""Read the two live_mixed.py receipts, without using either CLI or any private workspace."""
from __future__ import annotations

import argparse
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

if __package__:
    from .verify_guest import digest, number, receipt, success
else:
    from verify_guest import digest, number, receipt, success


ROLES = {"implementation": "antigravity", "tests": "codex", "review": "codex"}
SOURCE = "duration_tool.py"
TEST = "tests/test_duration_tool.py"
COMMANDS = [
    "py_compile", ["-m", "unittest"], [SOURCE, "3661"],
    ["-c", "from duration_tool import format_duration as f; print(f(360001), f(0))"],
]


def when(value):
    result = datetime.fromisoformat(value)
    if result.utcoffset() is None:
        raise ValueError
    return result


def same_payload(before, after):
    mutable = {"stage", "finished", "integrated", "passed"}
    snapshot = {k: v for k, v in before.items() if k not in mutable}
    compared = {k: after[k] for k in snapshot}
    return json.dumps(snapshot, sort_keys=True) == json.dumps(compared, sort_keys=True)


def trajectory(record, tasks):
    start, end = when(record["started"]), when(record["inspected_at"])
    workers = {}
    for item in record["processes"]:
        role = item["role"]
        if (item["provider"] != ROLES[role] or not number(item["pid"], 1)
                or not number(item["attempt"], 1) or item.get("image_and_workspace_verified") is not True
                or not re.fullmatch("[a-f0-9]{20}", item["identity"])
                or item["folder"] != f"{role}-{item['attempt']}"
                or not start <= when(item["spawned"]) <= when(item["seen"]) <= end):
            return False
        if item["attempt"] == tasks[role]["attempt"]:
            if role in workers:
                return False
            workers[role] = item
    if set(workers) != ROLES.keys() or len({p["identity"] for p in workers.values()}) != 3:
        return False
    if any(not (when(p["spawned"]) <= when(tasks[r]["started"]) <= when(p["seen"])
                <= when(tasks[r]["finished"]) <= end) for r, p in workers.items()):
        return False
    ids = [workers[role]["identity"] for role in ("implementation", "tests")]
    if ids not in record["overlap"]:
        return False
    last, previous = start, dict.fromkeys(ROLES, 0)
    overlapping = reviewed = False
    latest = {}
    for frame in record["observations"]:
        stamp = when(frame["at"])
        if not last <= stamp <= end:
            return False
        last, latest, pids = stamp, {}, set()
        for role, provider, attempt, status, pid, error, kind, commands in frame["tasks"]:
            if (role in latest or ROLES[role] != provider or not number(attempt, previous[role])
                    or (pid is not None and (not number(pid, 1) or pid in pids))):
                return False
            if pid is not None:
                pids.add(pid)
            previous[role] = attempt
            latest[role] = (status, attempt, pid)
        if latest.keys() != ROLES.keys():
            return False
        running = {r for r, p in workers.items() if latest[r] == ("running", p["attempt"], p["pid"])}
        if latest["review"][0] in {"running", "collecting"} and any(
                latest[r][0] != "done" for r in ("implementation", "tests")):
            return False
        overlapping |= {"implementation", "tests"} <= running
        reviewed |= "review" in running
    if not overlapping or not reviewed or any(
            latest[r] != ("done", t["attempt"], None) for r, t in tasks.items()):
        return False
    first = [tasks[r] for r in ("implementation", "tests")]
    return (max(when(t["started"]) for t in first) < min(when(t["finished"]) for t in first)
            and max(when(t["finished"]) for t in first) <= when(tasks["review"]["started"]))


def lead_checks(before, after):
    lead = after["handoff"]
    marker = lead["marker"]
    verified = after["lead_verification"]
    processes = after["processes"]
    return {
        "separate_native_lead": (
            lead["lead_provider"] == "codex" and success(lead["lead_exit"]) and number(lead["lead_pid"], 1)
            and re.fullmatch("[a-f0-9]{20}", lead["lead_identity"]) is not None
            and all(lead["lead_pid"] != p["pid"] and lead["lead_identity"] != p["identity"] for p in processes)
            and lead["lead_recorded"] is True and lead["native_eligible"] is True
        ),
        "lead_finished_before_recipients": (
            when(after["started"]) <= when(lead["lead_started"]) < when(lead["lead_finished"])
            <= when(lead["recipient_started"]) <= min(when(p["spawned"]) for p in processes)
        ),
        "lead_preserved": (
            lead["lead_file"] == "units.py" and digest(lead["lead_sha256"])
            and lead["lead_sha256"] not in after["output_digests"].values()
            and lead["lead_unchanged"] is True and lead["recipient_uses_lead"] is True
            and lead["distinct_recipients"] is True
        ),
        "lead_brief_recovered": (
            lead.get("brief_digest") == after["brief_digest"] and lead["recovered_after_service_restart"] is True
            and lead["lead_sha256"] != lead["brief_digest"]
        ),
        "decision_added_after_lead": (
            re.fullmatch(r"journal_[a-f0-9]{10}", marker) is not None
            and sha256(marker.encode("ascii")).hexdigest() == after["decision_digest"]
            and lead["marker_absent_in_lead"] is True and lead["marker_in_tests"] is True
        ),
        "lead_and_decision_confirmed_after_integration": (
            "lead_verification" not in before and "handoff_verified" not in before
            and after["handoff_verified"] is True and all(verified.get(k) is True for k in (
                "lead_unchanged", "recipient_uses_lead", "marker_in_tests", "marker_in_runtime",
                "distinct_recipients"))
        ),
    }


def uninterrupted_peer(record):
    """Verify two overlapping pairs and a single replacement test worker."""
    fault = record["interruption"]
    tasks = {t["role"]: t for t in record["tasks"]}
    by_attempt = {(p["role"], p["attempt"]): p for p in record["processes"]}
    if (len(record["processes"]) != 4
            or len({p["identity"] for p in record["processes"]}) != 4
            or set(by_attempt) != {("implementation", 1), ("tests", 1), ("tests", 2), ("review", 1)}):
        return False
    impl, initial, replacement = (by_attempt[key] for key in (("implementation", 1), ("tests", 1),
                                                              ("tests", 2)))
    attempts = fault["attempts"]
    if len(attempts) != 2:
        return False
    first, second = attempts
    overlap = False
    for observation in record["observations"]:
        current = {t[0]: t for t in observation["tasks"]}
        if (current["tests"][2:5] == [1, "running", initial["pid"]]
                and current["implementation"][2:5] == [1, "running", impl["pid"]]
                and current["tests"][6] == fault["activity"] and when(observation["at"]) <= when(fault["at"])):
            overlap = True
    return bool(overlap and fault["activity"] in ("connected", "waiting", "message", "command", "tool")
                and fault["retained_child_handle"] is True and fault["peer_continued"] is True
                and fault["role"] == "tests" and type(fault["attempt"]) is int and fault["attempt"] == 1
                and fault["identity"] == initial["identity"] and fault["peer"] == impl["identity"]
                and [impl["identity"], initial["identity"]] in record["overlap"]
                and [impl["identity"], replacement["identity"]] in record["overlap"]
                and first["agent"] == second["agent"] == "codex"
                and type(first["attempt"]) is int and first["attempt"] == 1 and second["attempt"] == 2
                and first["status"] == "failed" and first["error"] == "interrupted"
                and type(first["exit_code"]) is int and first["exit_code"] == 1
                and type(fault["exit_code"]) is int and fault["exit_code"] == first["exit_code"]
                and second["status"] == "done" and not second["error"] and success(second["exit_code"])
                and second["finished_at"] == tasks["tests"]["finished"]
                and tasks["implementation"]["attempt"] == tasks["review"]["attempt"] == 1
                and tasks["tests"]["attempt"] == 2
                and max(when(initial["seen"]), when(impl["seen"])) <= when(fault["at"])
                <= when(fault["confirmed_at"]) <= when(tasks["implementation"]["finished"])
                and when(fault["at"]) <= when(first["finished_at"]) <= when(replacement["seen"]))


def assess(before, after, *, require_lead=False, require_interruption=False):
    lead = before.get("scenario") == "live-mixed-lead-v1"
    if (before.get("scenario") not in ("live-mixed-handoff-v1", "live-mixed-lead-v1")
            or after.get("scenario") != before["scenario"]
            or len(after.get("tasks", [])) != 3):
        raise ValueError
    tasks = {item["role"]: item for item in after["tasks"]}
    if tasks.keys() != ROLES.keys():
        raise ValueError
    implementation, tests = tasks["implementation"]["files"], tasks["tests"]["files"]
    outputs = set(implementation + tests)
    review, proposed = after["review"], after["proposed"]
    request = {"project": after["project"], "run": after["run"],
               "brief": after["brief_digest"], "approved": proposed}
    if lead:
        request["lead"] = after["handoff"]["lead_sha256"]
    expected = sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()
    commands = after["build_and_execution"]
    checks = {
        "separate_preintegration_receipt": (
            before.get("stage") == "inspection" and before.get("passed") is False
            and before.get("integrated") is False and not before.get("failure")
            and not any(k in before for k in ("output_digests", "integrated_at", "build_and_execution"))
            and same_payload(before, after)
        ),
        "integration_complete": (
            after.get("stage") == "complete" and after.get("passed") is True
            and after.get("integrated") is True and not after.get("failure")
            and when(after["started"]) < when(after["inspected_at"]) <= when(before["finished"])
            <= when(after["integrated_at"]) <= when(after["finished"])
        ),
        "recovered_metadata_and_decision": (
            after.get("source") == ("codex_synthetic_session" if lead else "codex_project_metadata")
            and after.get("recipient") == "antigravity"
            and all(after.get(k) is True for k in ("decision_only_in_brief", "recovered_after_restart",
                                                   "shared_decision_in_source_and_tests"))
            and digest(after["brief_digest"]) and digest(after["decision_digest"])
            and after["brief_digest"] != after["decision_digest"]
        ),
        "route_preflight_recorded": after.get("route_preflight") is True,
        "tasks_completed": all(
            t["provider"] == ROLES[r] and number(t["attempt"], 1) and t["status"] == "done"
            and success(t["exit_code"]) and not t["error"] for r, t in tasks.items()
        ),
        "separate_processes_and_overlapping_workers": (
            after.get("parallel") is True and trajectory(after, tasks)
        ),
        "file_ownership": (
            implementation == [SOURCE] and TEST in tests and set(tests) <= {TEST, "tests/__init__.py"}
            and len(tests) == len(set(tests)) and tasks["review"]["files"] == []
        ),
        "review_and_tests": (
            after.get("independent_review") is True and review["verdict"] == "approve"
            and review["tests"] == "passed" and number(tasks["review"]["tool_events"], 1)
        ),
        "recorded_review_files": (
            set(review.get("reviewed_files", [])) == outputs and len(review["reviewed_files"]) == len(outputs)
        ),
        "recorded_conflict_count": success(review.get("conflict_count")),
        "original_preserved_until_approval": after.get("original_intact") is True,
        "approval_bound_to_project_run_brief_and_files": (
            all(re.fullmatch("[0-9a-f]{32}", after[k]) for k in ("project", "run"))
            and after["approval_digest"] == expected and before["approval_digest"] == expected
        ),
        "approved_content_integrated": (
            proposed == after["output_digests"] and proposed.keys() == outputs
            and all(digest(value) for value in proposed.values())
            and len(set(proposed.values())) == len(outputs)
        ),
        "compile_unit_runtime_and_boundaries": (
            [item["check"] for item in commands] == COMMANDS
            and all(success(item["exit_code"]) and item["passed"] is True for item in commands)
        ),
    }
    scope = ("Consistency of saved project metadata and process receipts. No proof of network path, "
             "native session recovery, prior model authorship or human reviewer identity.")
    if lead:
        checks.update(lead_checks(before, after))
        scope = ("Consistency of recorded lead, recipient and integration receipts. No proof of network path, "
                 "native session recovery, account identity or human reviewer identity.")
    elif require_lead:
        checks["separate_native_lead"] = False
    if "interruption" in before or "interruption" in after or require_interruption:
        checks["interrupted_worker_replaced_while_peer_continued"] = (
            not lead and "interruption" in before and "interruption" in after and uninterrupted_peer(after)
        )
    return {
        "schema": "agent-blackbox.mixed-verification.v1",
        "result": "PASS" if all(checks.values()) else "FAIL", "checks": checks,
        "scope": scope,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inspection", type=Path)
    parser.add_argument("integration", type=Path)
    parser.add_argument("--require-lead", action="store_true", help="require the separate live Codex lead scenario")
    parser.add_argument("--require-interruption", action="store_true", help="require both test-worker attempts")
    args = parser.parse_args()
    try:
        before, first = receipt(args.inspection, 2 * 1024 * 1024)
        after, second = receipt(args.integration, 2 * 1024 * 1024)
        report = assess(before, after, require_lead=args.require_lead, require_interruption=args.require_interruption)
        report.update(inspection_sha256=first, integration_sha256=second)
    except (AttributeError, KeyError, OSError, OverflowError, RecursionError, TypeError, ValueError):
        print("Incomplete, unreadable or unsupported mixed-provider evidence.", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    return 0 if report["result"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
