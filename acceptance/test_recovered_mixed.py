"""In-memory exercise of the separate mixed recovery verifier. No provider, file or network I/O."""
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from hashlib import sha256
from io import StringIO
import json
import unittest
from unittest.mock import patch

from acceptance import verify_recovered_mixed as verifier


def stamp(second):
    return f"2026-01-01T00:00:{second:02d}.000Z"


def digest(row):
    return sha256(json.dumps(row, sort_keys=True).encode()).hexdigest()


def process(role, attempt, pid, when):
    return dict(role=role, provider=verifier.mixed.ROLES[role], attempt=attempt, pid=pid,
                identity=digest(pid)[:20], folder=f"{role}-{attempt}", spawned=stamp(when),
                seen=stamp(when+1), image_and_workspace_verified=True)


def example():
    impl = process("implementation", 1, 101, 1)
    initial = process("tests", 1, 102, 1)
    test = process("tests", 2, 103, 6)
    review = process("review", 2, 104, 14)

    def frame(at, author=None, tests=None, r=0, status="queued", pid=None, err=None):
        return dict(at=stamp(at), tasks=[
            ["implementation", "antigravity", 1, "running" if author else "done", author, None, None, 0],
            ["tests", "codex", 1 if at < 5 else 2, "running" if tests else "done", tests, None, "connected", 0],
            ["review", "codex", r, status, pid, err, None, 0],
        ])

    original = dict(
        scenario="live-mixed-handoff-v1", started=stamp(0), finished=stamp(12), stage="running",
        integrated=False, passed=False, failure="interrupted_worker_not_recovered",
        project="a"*32, run="b"*32, recipient="antigravity", source="codex_project_metadata",
        decision_digest=digest("decision"), brief_digest=digest("brief"),
        decision_only_in_brief=True, recovered_after_restart=True, route_preflight=True,
        observations=[frame(2, 101, 102), frame(7, 101, 103), frame(10, r=1, status="running"),
                      frame(11, r=1, status="failed", err="worker")],
        processes=[impl, initial, test],
        overlap=[[impl["identity"], item["identity"]] for item in (initial, test)],
        interruption=dict(at=stamp(3), confirmed_at=stamp(4), retained_child_handle=True,
                          exit_code=1, role="tests", attempt=1, activity="connected",
                          identity=initial["identity"], peer=impl["identity"], peer_continued=True,
                          attempts=[dict(agent="codex", attempt=1, status="failed", error="offline",
                                         exit_code=1, finished_at=stamp(5)),
                                    dict(agent="codex", attempt=2, status="done", error=None,
                                         exit_code=0, finished_at=stamp(9))]),
    )
    proposed = {verifier.mixed.SOURCE: digest("code"), verifier.mixed.TEST: digest("checks")}
    approval = dict(project=original["project"], run=original["run"], brief=original["brief_digest"],
                    approved=proposed)
    tasks = [dict(role=p["role"], provider=p["provider"], attempt=p["attempt"], status="done",
                  exit_code=0, error=None, files=files, started=p["spawned"], finished=stamp(end),
                  tool_events=2) for p, files, end in ((impl, [verifier.mixed.SOURCE], 8),
                                                       (test, [verifier.mixed.TEST], 9), (review, [], 16))]
    before = deepcopy(original)
    before.pop("failure")
    before["observations"].extend([frame(15, r=2, status="running", pid=104), frame(17, r=2, status="done")])
    before["processes"].append(review)
    before.update(stage="inspection", parallel=True, tasks=tasks, independent_review=True,
                  inspected_at=stamp(18), finished=stamp(19), shared_decision_in_source_and_tests=True,
                  proposed=proposed, original_intact=True, approval_digest=digest(approval),
                  review=dict(verdict="approve", tests="passed", conflict_count=0, reviewed_files=list(proposed)),
                  recovery=dict(previous_sha256=digest(original), started=stamp(13), manual_review_retry=True,
                                previous_review=dict(attempt=1, status="failed", error="worker",
                                                     launched_at=None, exit_code=None),
                                preserved=dict(proposed)))
    after = deepcopy(before)
    after.update(stage="complete", finished=stamp(21), integrated=True, passed=True,
                 integrated_at=stamp(20), output_digests=dict(proposed),
                 build_and_execution=[dict(check=deepcopy(cmd), passed=True, exit_code=0)
                                      for cmd in verifier.mixed.COMMANDS])
    return original, before, after


def cli(rows):
    inputs = [(row, digest(row)) for row in rows]
    output, error = StringIO(), StringIO()
    with (patch.object(verifier.mixed, "receipt", side_effect=inputs),
          redirect_stdout(output), redirect_stderr(error)):
        code = verifier.main(["evidence.json", "review-again.json", "recovery-integration.json"])
    return code, json.loads(output.getvalue() or "{}"), error.getvalue()


class RecoveryVerification(unittest.TestCase):
    def test_recovery_never_changes_the_first_or_strict_verdict(self):
        rows = example()
        snapshot = deepcopy(rows)
        strict = verifier.mixed.assess(*rows[1:], require_interruption=True)
        self.assertEqual(strict["result"], "FAIL")
        self.assertEqual([k for k, v in strict["checks"].items() if not v],
                         ["interrupted_worker_replaced_while_peer_continued"])
        code, result, _ = cli(rows)
        self.assertEqual((code, result["result"]), (0, "RECOVERED_WITH_REVIEW_RETRY"))
        self.assertEqual((result["initial_result"], result["strict_interruption_result"]), ("FAIL", "FAIL"))
        self.assertEqual(result["test_interruption"]["recorded_error"], "offline")
        self.assertTrue(result["test_interruption"]["classification_pending_investigation"])
        self.assertTrue(result["review_retry"]["manual"])
        self.assertFalse(result["review_retry"]["first_launch_observed"])
        self.assertEqual(rows, snapshot)
        self.assertTrue(all(v is True for v in result["checks"].values()))
        for hidden in (rows[0]["project"], rows[0]["run"], rows[0]["processes"][0]["identity"],
                       rows[1]["brief_digest"], verifier.mixed.SOURCE):
            self.assertNotIn(hidden, json.dumps(result))

    def reject(self, paths, *, rebind=False):
        rows = example()
        for position, key, replacement in paths:
            row = rows[position]
            *keys, last = key.split("/")
            for name in keys:
                row = row[int(name) if name.isdigit() else name]
            row[int(last) if last.isdigit() else last] = replacement
        if rebind:
            for receipt in rows[1:]:
                receipt["recovery"]["previous_sha256"] = digest(rows[0])
        code, report, error = cli(rows)
        self.assertNotEqual(code, 0)
        self.assertNotIn("test_interruption", report)
        self.assertNotIn("review_retry", report)
        self.assertNotEqual(report.get("result"), verifier.RECOVERED)
        self.assertNotIn("sensitive-fixture", json.dumps(report) + error)

    def test_original_evidence_is_immutable_even_with_recomputed_hash(self):
        for key, wrong in (
            ("failure", "sensitive-fixture"), ("passed", True), ("integrated", True),
            ("interruption/attempts/0/error", "interrupted"), ("interruption/attempts/0/exit_code", True),
            ("interruption/attempts/1/exit_code", 1), ("interruption/retained_child_handle", 1),
            ("interruption/peer_continued", False), ("interruption/confirmed_at", stamp(7)),
            ("observations/0/tasks/1/6", "launch"), ("observations/1/tasks/0/4", None),
            ("observations/0/at", stamp(0)), ("observations/1/at", stamp(6)),
            ("observations/3/tasks/2/5", "offline"), ("observations/2/tasks/2/4", 104),
            ("processes/1/image_and_workspace_verified", False), ("processes/2/pid", 102),
            ("overlap", []),
        ):
            with self.subTest(key=key):
                targets = (0,) if key in {"failure", "passed", "integrated"} else (0, 1, 2)
                self.reject([(i, key, wrong) for i in targets], rebind=True)
        self.reject([(0, "finished", stamp(11))])

    def test_a_partial_retry_cannot_be_used_for_integration(self):
        first, before, after = example()
        for field in ("observations", "tasks", "recovery", "approved", "inspection"):
            partial = {"observations": first["observations"], "stage": "running", field: []}
            code, report, _ = cli((first, dict(before, **partial), after))
            self.assertNotEqual(code, 0)
            self.assertNotIn("review_retry", report)

    def test_retry_requires_preserved_workers_independent_review_and_real_approval(self):
        for key, wrong in (
            ("recovery/previous_sha256", "0"*64), ("recovery/started", stamp(10)),
            ("recovery/manual_review_retry", 1), ("recovery/previous_review/attempt", True),
            ("recovery/previous_review/launched_at", stamp(9)), ("recovery/previous_review/exit_code", 0),
            ("recovery/preserved", {}), ("observations/0/tasks/1/6", "waiting"),
            ("observations/4/tasks/0/3", "running"), ("processes/3/attempt", 1),
            ("processes/3/identity", digest(101)[:20]), ("tasks/2/tool_events", 0),
            ("tasks/1/attempt", 1), ("tasks/1/error", "worker"), ("approval_digest", "0"*64),
            ("review/reviewed_files", []), ("review/tests", "unknown"), ("review/conflict_count", False),
            ("original_intact", False), ("shared_decision_in_source_and_tests", False),
        ):
            with self.subTest(key=key):
                self.reject([(1, key, wrong), (2, key, wrong)])

    def test_final_integration_cannot_replace_preapproval_or_drop_checks(self):
        for key, wrong in (
            ("output_digests", {}), ("integrated", False), ("integrated_at", stamp(18)),
            ("recovery", {}), ("failure", "sensitive-fixture"), ("build_and_execution", []),
            ("build_and_execution/0/exit_code", False), ("build_and_execution/3/passed", False),
            ("observations", []), ("interruption/attempts/0/error", "sensitive-fixture"),
        ):
            with self.subTest(key=key):
                self.reject([(2, key, wrong)])
