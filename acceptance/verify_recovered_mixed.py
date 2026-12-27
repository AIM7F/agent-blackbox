"""Check three saved mixed-agent receipts. The original interruption verdict remains failed."""
from __future__ import annotations

import argparse
from datetime import timedelta
import json
from pathlib import Path
import sys

if __package__:
    from . import verify_mixed as mixed
else:
    # Isolated Python omits the script directory. Do not search a receipt's directory.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    try:
        import verify_mixed as mixed
    finally:
        del sys.path[0]


RECOVERED = "RECOVERED_WITH_REVIEW_RETRY"
ORIGINAL = set("""
    scenario started observations processes overlap stage passed integrated project decision_digest
    brief_digest decision_only_in_brief source recipient recovered_after_restart route_preflight run
    interruption failure finished
""".split())
COMMON = """
    separate_preintegration_receipt integration_complete recovered_metadata_and_decision
    route_preflight_recorded tasks_completed separate_processes_and_overlapping_workers file_ownership
    review_and_tests recorded_review_files recorded_conflict_count original_preserved_until_approval
    approval_bound_to_project_run_brief_and_files approved_content_integrated compile_unit_runtime_and_boundaries
""".split()
PREVIOUS = dict(attempt=1, status="failed", error="worker", launched_at=None, exit_code=None)
INPUT_ERRORS = (AttributeError, IndexError, KeyError, OSError, OverflowError, RecursionError, TypeError, ValueError)


def same(left, right):
    """Compare JSON types too. Python otherwise treats True, 1 and 1.0 as equal."""
    return json.dumps(left, sort_keys=True, allow_nan=False) == json.dumps(right, sort_keys=True, allow_nan=False)


def utc(value):
    instant = mixed.when(value)
    if instant.utcoffset() != timedelta(0):
        raise ValueError
    return instant


def initial_failure(first):
    if not (
        first.keys() == ORIGINAL and first["scenario"] == "live-mixed-handoff-v1"
        and first["stage"] == "running" and first["failure"] == "interrupted_worker_not_recovered"
        and first["passed"] is False and first["integrated"] is False and first["project"] != first["run"]
        and utc(first["started"]) < utc(first["observations"][-1]["at"]) <= utc(first["finished"])
        and len(first["processes"]) == 3 and all(p["role"] != "review" for p in first["processes"])
    ):
        return False
    for frame in first["observations"]:
        reviewer = next((row for row in frame["tasks"] if row[0] == "review"), None)
        if not reviewer or not any(same(reviewer[2:], item) for item in (
            [0, "queued", None, None, None, 0], [1, "running", None, None, None, 0],
            [1, "failed", None, "worker", None, 0],
        )):
            return False
    final = {row[0]: row for row in first["observations"][-1]["tasks"]}
    return (same(final["implementation"][2:6], [1, "done", None, None])
            and same(final["tests"][2:6], [2, "done", None, None])
            and same(final["review"][2:], [1, "failed", None, "worker", None, 0]))


def linked(first, before, fingerprint):
    recovery = before["recovery"]
    immutable = ORIGINAL - {"stage", "failure", "finished", "observations", "processes", "overlap"}
    return (
        mixed.digest(fingerprint) and recovery["previous_sha256"] == fingerprint
        and recovery.keys() == {"previous_sha256", "started", "manual_review_retry", "previous_review", "preserved"}
        and recovery["manual_review_retry"] is True and same(recovery["previous_review"], PREVIOUS)
        and "failure" not in before and all(same(first[key], before[key]) for key in immutable)
        and all(same(first[k], before[k][:len(first[k])]) for k in ("processes", "observations", "overlap"))
        and len(first["observations"]) < len(before["observations"])
        and utc(first["finished"]) <= utc(recovery["started"]) <= utc(before["inspected_at"])
    )


def process_map(before):
    processes = before["processes"]
    keys = {(p["role"], p["attempt"]): p for p in processes}
    if (len(processes) != 4 or len({p["identity"] for p in processes}) != 4
            or len({p["pid"] for p in processes}) != 4
            or set(keys) != {("implementation", 1), ("tests", 1), ("tests", 2), ("review", 2)}):
        raise ValueError
    return keys


def interrupted(first, workers, tasks):
    fault = first["interruption"]
    initial, replacement = workers["tests", 1], workers["tests", 2]
    peer = workers["implementation", 1]
    old, new = fault["attempts"]
    return (
        same(old, dict(agent="codex", attempt=1, status="failed", error="offline", exit_code=1,
                       finished_at=old["finished_at"]))
        and same(new, dict(agent="codex", attempt=2, status="done", error=None, exit_code=0,
                           finished_at=tasks["tests"]["finished"]))
        and fault["role"] == "tests" and same(fault["attempt"], 1) and same(fault["exit_code"], 1)
        and fault["activity"] == "connected" and fault["retained_child_handle"] is True
        and fault["identity"] == initial["identity"] and fault["peer"] == peer["identity"]
        and fault["peer_continued"] is True
        and max(utc(initial["seen"]), utc(peer["seen"])) <= utc(fault["at"])
        <= utc(fault["confirmed_at"]) <= utc(old["finished_at"]) <= utc(replacement["spawned"])
        <= utc(replacement["seen"]) < utc(tasks["implementation"]["finished"]) <= utc(first["finished"])
        and utc(replacement["seen"]) < utc(new["finished_at"]) <= utc(first["finished"])
    )


def overlaps(first, before, workers, tasks):
    peer = workers["implementation", 1]
    pairs = [[peer["identity"], workers["tests", i]["identity"]] for i in (1, 2)]
    if not same(first["overlap"], pairs) or any(pair not in pairs for pair in before["overlap"]):
        return False
    observed = set()
    for frame in first["observations"]:
        current = {t[0]: t for t in frame["tasks"]}
        impl, test = current["implementation"], current["tests"]
        for row in (impl, test):
            worker = workers[row[0], row[2]]
            if row[4] is not None and row[4] != worker["pid"]:
                return False
        if impl[3:5] != ["running", peer["pid"]] or test[3] != "running" or test[4] is None:
            continue
        at = utc(frame["at"])
        if not max(utc(peer["seen"]), utc(workers["tests", test[2]]["seen"])) <= at <= utc(
                tasks["implementation"]["finished"]):
            return False
        if test[2] == 1 and test[6] == "connected" and at <= utc(first["interruption"]["at"]):
            observed.add(1)
        if test[2] == 2 and at >= utc(first["interruption"]["confirmed_at"]):
            observed.add(2)
    return observed == {1, 2}


def manual_retry(first, before, workers, tasks):
    since = utc(before["recovery"]["started"])
    reviewer = workers["review", 2]
    frames = before["observations"][len(first["observations"]):]
    if not (
        frames and same({r: t["attempt"] for r, t in tasks.items()}, {"implementation": 1, "tests": 2, "review": 2})
        and before["processes"][-1] == reviewer and since <= utc(reviewer["spawned"])
        and all(t["error"] is None for t in tasks.values())
        and mixed.trajectory(before, tasks)
    ):
        return False
    seen = False
    for frame in frames:
        current = {t[0]: t for t in frame["tasks"]}
        at = utc(frame["at"])
        if at < since or any(not same(current[r][2:6], [tasks[r]["attempt"], "done", None, None])
                             for r in ("implementation", "tests")):
            return False
        row = current["review"]
        if row[4] is not None:
            if row[4] != reviewer["pid"] or row[2] != 2 or row[5] is not None:
                return False
            seen |= row[3] == "running" and utc(reviewer["spawned"]) <= at <= utc(tasks["review"]["finished"])
    return seen and same(current["review"][2:6], [2, "done", None, None])


def assess(first, before, after, fingerprint):
    """Keep the original strict verdict, and evaluate a separate recovery claim."""
    strict = mixed.assess(before, after, require_interruption=True)
    expected = dict.fromkeys(COMMON, True)
    expected["interrupted_worker_replaced_while_peer_continued"] = False
    workers = process_map(before)
    tasks = {t["role"]: t for t in before["tasks"]}
    preserved = before["recovery"]["preserved"]
    checks = {
        "initial_failure_and_unlaunched_review": initial_failure(first),
        "bound_original_receipt_and_unchanged_prefix": linked(first, before, fingerprint),
        "connected_worker_exit_and_recorded_offline_classification": interrupted(first, workers, tasks),
        "same_peer_observed_with_both_test_workers": overlaps(first, before, workers, tasks),
        "manual_second_review_and_unchanged_author_attempts": manual_retry(first, before, workers, tasks),
        "both_retry_proposals_reviewed_and_integrated": (
            preserved.keys() == {mixed.SOURCE, mixed.TEST}
            and preserved == before["proposed"] == after["output_digests"]
            and all(mixed.digest(value) for value in preserved.values())
        ),
        "original_strict_verdict_retained_and_every_common_check_passed": (
            strict["result"] == "FAIL" and same(strict["checks"], expected)
            and "failure" not in after and same(before["recovery"], after["recovery"])
            and same(first["interruption"], after["interruption"])
        ),
        **{name: strict["checks"].get(name) is True for name in COMMON},
    }
    recovered = all(v is True for v in checks.values())
    report = {
        "schema": "agent-blackbox.recovered-mixed-verification.v1",
        "result": RECOVERED if recovered else "FAIL",
        "initial_result": "FAIL" if checks["initial_failure_and_unlaunched_review"] else "UNVERIFIED",
        "strict_interruption_result": "FAIL" if strict["result"] == "FAIL" else "UNVERIFIED",
        "checks": checks,
        "scope": ("Recovery after a manually requested review retry only. The original run failed. "
                  "The interrupted test worker was recorded as offline. Possible misclassification remains open. "
                  "Proposal hashes start at the retry checkpoint. No proof of original file bytes, "
                  "network path, operator identity or receipt authenticity."),
    }
    if recovered:
        report["test_interruption"] = {
            "attempt": 1, "activity": "connected", "exit_code": 1, "recorded_error": "offline",
            "classification_pending_investigation": True, "replacement_attempt": 2,
        }
        report["review_retry"] = {
            "first_status": "failed", "first_error": "worker", "first_launch_observed": False,
            "manual": True, "attempt": 2, "files_verified": 2,
        }
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    for name in ("original", "inspection", "integration"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args(argv)
    try:
        first, original = mixed.receipt(args.original, 2 * 1024 * 1024)
        before, inspection = mixed.receipt(args.inspection, 2 * 1024 * 1024)
        after, integration = mixed.receipt(args.integration, 2 * 1024 * 1024)
        report = assess(first, before, after, original)
        report.update(original_sha256=original, inspection_sha256=inspection, integration_sha256=integration)
    except INPUT_ERRORS:
        print("Incomplete or unsupported recovery receipts.", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    return 0 if report["result"] == RECOVERED else 1


if __name__ == "__main__":
    raise SystemExit(main())
