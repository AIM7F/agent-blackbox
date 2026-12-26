"""Check one fixed set of four redacted Windows acceptance records.

    python -B acceptance/verify_published_live.py --self-test
    python -B acceptance/verify_published_live.py --current --self-test
    python -B acceptance/verify_published_live.py --handoff-fix --self-test

    python -B acceptance/verify_published_live.py --delivery --self-test

The delivery run has 10 generated tests, earlier runs 11, plus 24 independent cases. No
workers, applications, tests from the fixture, archives or private receipts
are opened. Matching records do not independently authenticate a live run.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime
import json
import os
from pathlib import Path
import re
import stat
import sys


NAMES = (
    "windows-live-desktop-inspection.json", "windows-live-desktop-integrated.json",
    "windows-desktop-merge-verification.json", "windows-package-verification.json",
)
CURRENT = (
    "windows-current-inspection.json", "windows-current-integrated.json",
    "windows-current-merge.json", "windows-current-package.json",
)
HANDOFF_FIX = tuple(name.replace("windows-current-", "windows-final-") for name in CURRENT)
DELIVERY = tuple(name.replace("windows-current-", "windows-delivery-") for name in CURRENT)
ROLES = ("implementation", "tests", "review")
PROVIDERS = ("antigravity", "codex", "codex")
FILES = ("duration_tool.py", "tests/test_duration_tool.py")
PHASES = ("queued", "running", "collecting", "done")
START = [
    "process_image_and_creation_self_check", "complete_matching_portable_package",
    "guarded_antigravity_preflight", "packaged_application_and_fresh_private_scope",
]
DIFF = "review_observed_and_two_complete_diffs_checked"
END = "clean_exit_unchanged_package_and_project_scope"
INSPECT = START + [
    "experimental_provider_enabled_in_settings", "project_protected_through_user_gestures",
    "agent_selection_and_role_swap", "three_native_workers_with_parallel_authors", DIFF, END,
]
MERGE = START + [DIFF, "approved_bytes_and_before_merge_safety_snapshot", END]
DESKTOP = ("format status stage phase checks observations clean_exit integrated substitutions "
           "binary_sha256 tree_digest process_refs overlap test_receipt review_digest files")
SCOPE = "published_record_consistency_only"


class Mismatch(ValueError):
    """Messages are fixed labels. Never print data from an unexpected field."""


def need(condition, label):
    if not condition:
        raise Mismatch(label)


def unique(items):
    result = dict(items)
    need(len(items) == len(result), "duplicate_json_key")
    return result


def load(names=NAMES):
    """Fixed paths only, no CLI-provided filenames or links to other reports."""
    docs = Path(__file__).absolute().parents[1] / "docs"
    folder = docs / "acceptance-results"
    for parent in (docs, folder):
        info = parent.lstat()
        need(stat.S_ISDIR(info.st_mode) and not getattr(info, "st_file_attributes", 0)
             & stat.FILE_ATTRIBUTE_REPARSE_POINT, "unexpected_directory")
    reports = []
    for name in names:
        path = folder / name
        info = path.lstat()
        need(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= 131072
             and not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT,
             "unexpected_file")
        with path.open("rb") as source:
            need(os.path.samestat(info, os.fstat(source.fileno())), "report_replaced")
            data = source.read(131073)
            need(len(data) == info.st_size and os.fstat(source.fileno()).st_mtime_ns == info.st_mtime_ns,
                 "report_changed")
        reports.append(json.loads(data.decode("utf-8"), object_pairs_hook=unique))
    return reports


def fields(record, names):
    need(type(record) is dict and set(record) == set(names.split()), "record_fields")


def digest(value, length=64):
    return type(value) is str and re.fullmatch(r"[a-f0-9]{%d}" % length, value) is not None


def stamp(value):
    need(type(value) is str and re.fullmatch(
        r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|\+00:00)", value), "utc_timestamp")
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise Mismatch("utc_timestamp") from None


def trajectory(samples):
    """The reports contain scheduler observations, not OS process start times."""
    need(type(samples) is list and 3 <= len(samples) <= 100, "observation_count")
    previous = (-1, -1, -1)
    when = None
    simultaneous = reviewing = False
    for sample in samples:
        fields(sample, "at tasks")
        now = stamp(sample["at"])
        need(when is None or now > when, "observation_order")
        when = now
        tasks = sample["tasks"]
        need(type(tasks) is list and len(tasks) == 3, "task_count")
        for task, role, provider in zip(tasks, ROLES, PROVIDERS):
            need(type(task) is list and len(task) == 4 and task[:2] == [role, provider]
                 and task[3] in PHASES, "role_and_provider")
            need(type(task[2]) is int and task[2] == (0 if task[3] == "queued" else 1), "attempt")
        current = tuple(PHASES.index(task[3]) for task in tasks)
        need(current != previous and all(a <= b for a, b in zip(previous, current)), "task_progression")
        previous = current
        first, second, review = (t[3] for t in tasks)
        simultaneous |= first == second == "running"
        if review != "queued":
            need(first == second == "done", "review_dependency")
            reviewing |= review == "running"
    need(simultaneous and reviewing and all(t[3] == "done" for t in samples[-1]["tasks"]),
         "parallel_authors_then_review")
    return when


def check_desktop(row, integrated):
    fields(row, DESKTOP if integrated else DESKTOP + " observed_roles")
    need(row["format"] == "agent-blackbox.live-desktop.v1" and row["clean_exit"] is True
         and row["integrated"] is integrated and row["substitutions"] == ["native folder selection"],
         "desktop_scope")
    expected = ("integration", "complete", "PASS", MERGE) if integrated else (
        "inspection", "inspection", "AWAITING_HUMAN_REVIEW", INSPECT)
    need((row["phase"], row["stage"], row["status"], row["checks"]) == expected, "review_boundary")
    if integrated:
        need(row["observations"] == [], "integration_did_not_replay")
    else:
        need(row["observed_roles"] == list(ROLES), "observed_roles")
    refs = row["process_refs"]
    need(type(refs) is list and len(refs) == 3 and all(digest(x, 20) for x in refs)
         and len(set(refs)) == 3 and row["overlap"] == refs[:2], "distinct_author_overlap")


def verify(inspection, integrated, merge, package, *, tests=11):
    check_desktop(inspection, False)
    check_desktop(integrated, True)
    latest = trajectory(inspection["observations"])
    fields(merge, "schema result utc stage review_digest distinct_processes observed_parallel test_receipt "
                  "application_sha256 files compiled rerun_tests cli_exact_output independent_cases unchanged")
    need(merge["schema"] == "agent-blackbox.desktop-merge-verification.v1" and merge["result"] == "PASS"
         and merge["stage"] == "complete" and stamp(merge["utc"]) >= latest, "merge_verification_order")
    need(all(merge[k] is True for k in ("observed_parallel", "compiled", "unchanged", "cli_exact_output")),
         "merge_checks")
    for key, count in (("distinct_processes", 3), ("rerun_tests", tests), ("independent_cases", 24)):
        need(type(merge[key]) is int and merge[key] == count, "verification_counts")
    for record in (inspection, integrated, merge):
        receipt = record["test_receipt"]
        fields(receipt, "runner executed binding matched_files attempt")
        need(receipt["runner"] == "unittest" and receipt["binding"] == "listed"
             and receipt["matched_files"] == [FILES[1]] and type(receipt["attempt"]) is int
             and receipt["attempt"] == 1 and type(receipt["executed"]) is int
             and receipt["executed"] == merge["rerun_tests"], "review_test_binding")
        fields(record["files"], " ".join(FILES))
        need(record["files"] == inspection["files"] and record["review_digest"] == inspection["review_digest"],
             "approved_content_identity")
    need(inspection["process_refs"] == integrated["process_refs"], "process_continuity")

    fields(package, "result service_smoke files unpacked_bytes source version installer_bytes installer_sha256 "
                    "asar_members python_sources portable_bytes portable_members portable_sha256 desktop_sha256 tree_digest")
    need(package["result"] == "PASS" and package["service_smoke"] == "passed" and package["source"] == "git-index"
         and type(package["version"]) is str and re.fullmatch(r"\d+\.\d+\.\d+", package["version"]), "package_checks")
    for key in ("files", "unpacked_bytes", "installer_bytes", "portable_bytes", "asar_members",
                "python_sources", "portable_members"):
        need(type(package[key]) is int and package[key] > 0, "package_count")
    need(package["portable_members"] == package["files"] + 2 and package["python_sources"] < package["files"],
         "portable_inventory")
    need(inspection["binary_sha256"] == integrated["binary_sha256"] == merge["application_sha256"]
         == package["desktop_sha256"] and inspection["tree_digest"] == integrated["tree_digest"]
         == package["tree_digest"], "package_identity")
    hashes = [package[k] for k in ("desktop_sha256", "tree_digest", "installer_sha256", "portable_sha256")]
    hashes.extend([inspection["review_digest"], *inspection["files"].values()])
    need(all(digest(value) for value in hashes) and len(set(hashes)) == len(hashes), "digest_format_or_alias")
    return {
        "result": "CONSISTENT", "scope": SCOPE, "records": 4, "reported_distinct_workers": 3,
        "reported_tests": merge["rerun_tests"], "reported_independent_cases": merge["independent_cases"],
        "limitations": [
            "No independent authentication or process replay. Parallelism is reported by scheduler samples.",
            "Listed test names do not prove the shell working directory.",
            "Review and package digests are compared, not recomputed from private inputs or binaries.",
            "The reports cannot establish who reviewed the files or granted approval.",
        ],
    }


def self_test(records, tests):
    """Mutate private in-memory copies only. Never write back to any report."""
    changes = [
        (0, ("integrated",), True), (0, ("substitutions",), []), (1, ("checks",), []),
        (0, ("observations", 0, "tasks", 0, 1), "codex"), (0, ("observations", 0, "tasks", 1, 2), True),
        (0, ("observations", 0, "at"), records[0]["observations"][-1]["at"]),
        (0, ("observations", 0, "tasks", 2), ["review", "codex", 1, "running"]),
        (1, ("observations",), records[0]["observations"]),
        (0, ("process_refs", 2), records[0]["process_refs"][0]),
        (1, ("overlap", 1), records[1]["process_refs"][2]),
        (1, ("test_receipt", "attempt"), True), (0, ("test_receipt", "binding"), "absolute"),
        (2, ("test_receipt", "matched_files"), [FILES[0]]), (2, ("utc",), "2000-01-01T00:00:00Z"),
        (2, ("rerun_tests",), tests - 1), (2, ("independent_cases",), 23), (2, ("compiled",), 1),
        (2, ("observed_parallel",), False), (2, ("cli_exact_output",), False), (2, ("unchanged",), False),
        (1, ("files", FILES[0]), records[0]["files"][FILES[1]]),
        (2, ("review_digest",), records[0]["binary_sha256"]), (3, ("tree_digest",), records[0]["binary_sha256"]),
        (3, ("desktop_sha256",), records[3]["portable_sha256"]), (3, ("service_smoke",), "unknown"),
        (3, ("portable_members",), records[3]["files"]), (3, ("installer_sha256",), "bad"),
        (1, ("unexpected_field",), "unrecognized"),
    ]
    for index, keys, value in changes:
        altered = deepcopy(records)
        target = altered[index]
        for key in keys[:-1]:
            target = target[key]
        target[keys[-1]] = value
        try:
            verify(*altered, tests=tests)
        except Mismatch:
            continue
        raise Mismatch("negative_case_accepted")
    return len(changes)


def main():
    try:
        args = sys.argv[1:]
        choices = {"--current": CURRENT, "--handoff-fix": HANDOFF_FIX, "--delivery": DELIVERY}
        versions = [value for flag, value in choices.items() if flag in args]
        need(len(set(args)) == len(args) and set(args) <= {*choices, "--self-test"}
             and len(versions) <= 1, "arguments")
        records = load(versions[0] if versions else NAMES)
        tests = 10 if "--delivery" in args else 11
        result = verify(*records, tests=tests)
        if versions:
            result["reports"] = list(versions[0])
        if "--self-test" in args:
            result["rejected_in_memory_mutations"] = self_test(records, tests)
            if versions:
                earlier = load({DELIVERY: HANDOFF_FIX, HANDOFF_FIX: CURRENT}.get(versions[0], NAMES))
                verify(*earlier)
                for index in range(4):
                    altered = records.copy()
                    altered[index] = earlier[index]
                    try:
                        verify(*altered, tests=tests)
                    except Mismatch:
                        continue
                    raise Mismatch("mixed_receipts_accepted")
                result["rejected_cross_build_substitutions"] = 4
    except (OSError, ValueError, RecursionError, UnicodeError) as error:
        print(json.dumps({"result": "NOT_VERIFIED", "scope": SCOPE,
                          "check": str(error) if isinstance(error, Mismatch) else "invalid_input"}))
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
