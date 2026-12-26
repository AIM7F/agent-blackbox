"""Cross-check live_codex.py's saved evidence without launching a provider."""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta
from hashlib import sha256
import json
from pathlib import Path
import re
import sys


ROLES = {"implementation", "tests", "review"}
SOURCE = "duration_tool.py"
TEST = "tests/test_duration_tool.py"


def utc(value: str) -> datetime:
    stamp = datetime.fromisoformat(value)
    if stamp.utcoffset() is None:
        raise ValueError("missing UTC offset")
    return stamp


def digest(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value) is not None


def assess(record: dict, *, interruption: bool, require_handoff: bool = False) -> dict:
    if record.get("scenario") != "live-codex":
        raise ValueError("unexpected scenario")
    started = utc(record["started"])
    end = utc(record["finished"]) if record.get("finished") else None
    samples = []
    times = []
    last = started
    for observation in record["observations"]:
        now = utc(observation["time"])
        if now < last or (end and end < now):
            raise ValueError("nonmonotonic observation")
        last = now
        tasks = {}
        for role, status, attempt, pid, _ in observation["tasks"]:
            if role in tasks or role not in ROLES or type(attempt) is not int or attempt < 0:
                raise ValueError("unexpected attempt")
            if pid is not None and (type(pid) is not int or pid <= 0):
                raise ValueError("invalid process identifier")
            tasks[role] = (status, attempt, pid)
        if set(tasks) != ROLES:
            raise ValueError("incomplete observation")
        if samples and any(tasks[role][1] < samples[-1][role][1] for role in ROLES):
            raise ValueError("attempt counter reversed")
        times.append(now)
        samples.append(tasks)

    overlaps = []
    reviewers = set()
    worker_pids = set()
    restarted = False
    early_review = False
    worker_persisted = False
    simultaneous_alias = False
    for tasks in samples:
        imp, tests, review = tasks["implementation"], tasks["tests"], tasks["review"]
        active = [row[2] for row in tasks.values() if row[2]]
        simultaneous_alias |= len(set(active)) != len(active)
        if imp[2]:
            worker_pids.add(imp[2])
        if tests[2]:
            worker_pids.add(tests[2])
            for previous, previous_tests in overlaps:
                if tests[1] > previous_tests[1] and tests[2] != previous_tests[2]:
                    restarted = True
                    worker_persisted |= imp[2] == previous[2] or imp[0] == "done"
        if (imp[0] == tests[0] == "running" and imp[2] and tests[2] and imp[2] != tests[2]):
            overlaps.append((imp, tests))
        if review[2]:
            reviewers.add(review[2])
        if review[0] in ("running", "collecting") and (imp[0] != "done" or tests[0] != "done"):
            early_review = True

    final = {task["role"]: task for task in record.get("tasks", [])}
    completed = (set(final) == ROLES and len(record.get("tasks", [])) == len(ROLES)
                 and all(t["provider"] == "codex" and t["status"] == "done"
                         and type(t.get("attempts")) is int and t["attempts"] > 0
                         and type(t.get("tool_events")) is int and t["tool_events"] > 0
                         and type(t.get("exit_code")) is int and t["exit_code"] == 0
                         and not t.get("error") for t in final.values()))
    final_states = bool(samples and completed and all(
        samples[-1][role] == ("done", final[role]["attempts"], None) for role in ROLES
    ))
    # A PID can be recycled after a process exits. An earlier, unsuccessful
    # review with a recycled ID can never count as independent approval.
    # Require an entirely new final reviewer plus a matching process receipt.
    last_attempt = final.get("review", {}).get("attempts")
    recent = [(ts, obs["review"][2]) for ts, obs in zip(times, samples)
              if obs["review"][:2] == ("running", last_attempt) and obs["review"][2]]
    prior_reviewers = {obs["review"][2] for obs in samples
                       if obs["review"][1] != last_attempt and obs["review"][2]}
    last_pids = {pid for _, pid in recent}
    fresh_review = len(last_pids) == 1 and not last_pids & (worker_pids | prior_reviewers)
    historical_overlap = worker_pids & reviewers
    reuse_separated = True
    for pid in historical_overlap:
        for role in ("implementation", "tests"):
            worker = [i for i, obs in enumerate(samples) if obs[role][2] == pid]
            reviewer = [i for i, obs in enumerate(samples) if obs["review"][2] == pid]
            if worker:
                reuse_separated &= any(
                    samples[i][role][0] == "done" and samples[i][role][2] is None
                    and times[i] < times[min(reviewer)]
                    for i in range(max(worker) + 1, min(reviewer))
                )
    reopened = record.get("review_reopened")
    prior = record.get("prior_review", {})
    reopened_ok = not historical_overlap
    if historical_overlap and reopened and prior and recent:
        reopened_ok = bool(
            prior.get("failure") == "not_ready_review"
            and prior.get("review", {}).get("verdict") != "approve"
            and utc(prior["finished"]) < utc(reopened) <= recent[0][0]
            and historical_overlap <= prior_reviewers and reuse_separated
        )
    receipt_ok = any(
        recent and type(receipt["pid"]) is int and receipt["pid"] in last_pids
        and type(receipt["attempt"]) is int and receipt["attempt"] == last_attempt
        and receipt.get("provider") == "codex"
        and receipt.get("parent_and_workspace") is True and receipt.get("distinct_workspace") is True
        and recent[0][0] <= utc(receipt["time"]) <= times[-1]
        for receipt in record.get("review_process_checks", [])
    )
    implementation = set(final.get("implementation", {}).get("files", []))
    tests = set(final.get("tests", {}).get("files", []))
    files = implementation | tests
    owned = (implementation == {SOURCE} and TEST in tests
             and tests <= {TEST, "tests/__init__.py"} and not implementation & tests
             and final.get("review", {}).get("files") == [])
    digests = record.get("output_digests", {})
    invariant = record.get("invariants", {})
    review = record.get("review", {})
    commands = record.get("build_and_execution", [])
    expected_commands = {
        "compile": False, "unit": False, "command_line": False, "boundary_values": False,
    }
    complete_execution = len(commands) == len(expected_commands)
    for run in commands:
        if run.get("passed") is not True or type(run.get("exit_code")) is not int or run["exit_code"] != 0:
            complete_execution = False
            continue
        check = run.get("check")
        if check == "py_compile":
            expected_commands["compile"] = True
        elif check == ["-m", "unittest"]:
            expected_commands["unit"] = True
        elif check == [SOURCE, "3661"]:
            expected_commands["command_line"] = True
        elif check == ["-c", "from duration_tool import format_duration as f; print(f(360001), f(0))"]:
            expected_commands["boundary_values"] = True

    checks = {
        "finished": bool(end and end >= started and not record.get("failure")
                         and record.get("passed") is True and complete_execution),
        "cli_identified": bool(re.fullmatch(r"codex(?:-cli)?\s+\S+", str(record.get("cli", "")))),
        "distinct_workers_observed_together": bool(overlaps) and record.get("parallel") is True,
        "workspace_check_recorded": record.get("workspaces_distinct") is True,
        "all_tasks_completed": final_states,
        "files_owned_by_separate_workers": owned,
        "review_process_after_workers": fresh_review and not early_review and not simultaneous_alias,
        "final_reviewer_parent_and_workspace_verified": receipt_ok,
        "no_unresolved_process_identity_overlap": reopened_ok,
        "review_includes_all_files_and_tests": (
            bool(files) and review.get("tests") == "passed" and review.get("verdict") == "approve"
            and set(review.get("reviewed_files", [])) == files
            and final.get("review", {}).get("tool_events", 0) > 0
        ),
        "project_intact_before_confirmation": invariant.get("original_untouched_before_consent") is True,
        "conflict_free_integration": (
            type(invariant.get("conflicts")) is int and invariant["conflicts"] == 0
            and record.get("integrated") is True
        ),
        "integrated_hashes_present": (
            bool(files) and set(digests) == files
            and all(digest(h) for h in digests.values()) and len(set(digests.values())) == len(files)
        ),
        **expected_commands,
    }
    if interruption:
        checks["owned_test_worker_interrupted"] = record.get("interrupted_worker") is True
        checks["new_test_attempt_with_new_pid"] = restarted
        checks["other_worker_continued_or_completed"] = worker_persisted
    if require_handoff or "handoff" in record or "handoff_verified" in record:
        lead = record.get("handoff", {})
        lead_pid = lead.get("lead_pid")
        order = False
        if lead and times:
            # Task observations are rounded down to the second. Lead events
            # include microseconds, so compare using that second's upper bound.
            order = (started <= utc(lead["lead_started"]) < utc(lead["lead_finished"])
                     <= utc(lead["recipient_started"]) < times[0] + timedelta(seconds=1))
        checks.update({
            "separate_codex_lead": (
                lead.get("lead_provider") == "codex" and type(lead_pid) is int and lead_pid > 0
                and lead_pid not in worker_pids | reviewers and lead.get("distinct_recipients") is True
                and type(lead.get("lead_exit")) is int and lead.get("lead_exit") == 0
            ),
            "lead_finished_before_handoff": order,
            "lead_session_recorded": lead.get("lead_recorded") is True and lead.get("native_eligible") is True,
            "lead_output_preserved_and_reused": (
                lead.get("lead_file") == "units.py" and digest(lead.get("lead_sha256"))
                and lead["lead_sha256"] not in digests.values()
                and lead.get("lead_unchanged") is True and lead.get("recipient_uses_lead") is True
            ),
            "brief_recovered_after_service_restart": (
                digest(lead.get("brief_digest")) and lead.get("recovered_after_service_restart") is True
                and lead.get("brief_digest") != lead.get("lead_sha256")
            ),
            "new_decision_present_in_runtime_and_tests": (
                re.fullmatch(r"journal_[a-f0-9]{10}", lead.get("marker", "")) is not None
                and all(lead.get(k) is True for k in ("marker_absent_in_lead", "marker_in_tests",
                                                      "marker_in_runtime"))
                and record.get("handoff_verified") is True
            ),
        })
    return {
        "result": "PASS" if all(checks.values()) else "INCOMPLETE",
        "checks": checks,
        "observations": len(samples),
        "warnings": (["A worker PID also appeared in a review attempt. The final reviewer must be new,"
                      " independently checked, and separate in time."] if historical_overlap else []),
        "scope": "Consistency of recorded Windows Codex evidence only. No process launch or authentication.",
    }


def _no_duplicates(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise ValueError("duplicate key")
        result[name] = value
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("--without-interruption", action="store_true",
                        help="omit the separate crash/retry acceptance criteria")
    parser.add_argument("--require-handoff", action="store_true",
                        help="require an independent lead, a durable brief and a transferred decision")
    args = parser.parse_args()
    try:
        if not args.evidence.is_file() or args.evidence.is_symlink():
            raise ValueError("expected an evidence file")
        with args.evidence.open("rb") as stream:
            data = stream.read(2_000_001)
        if len(data) > 2_000_000:
            raise ValueError("oversize evidence")
        record = json.loads(data, object_pairs_hook=_no_duplicates)
        report = assess(record, interruption=not args.without_interruption,
                        require_handoff=args.require_handoff)
        report["evidence_sha256"] = sha256(data).hexdigest()
    except (OSError, ValueError, TypeError, AttributeError, KeyError, RecursionError):
        print("The evidence is unreadable or has an unsupported structure.", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    return 0 if report["result"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
