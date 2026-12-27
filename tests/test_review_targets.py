"""Synthetic tool transcripts only. No runner, agent or project files are opened."""
import json
import unittest

from blackbox import adapters
from blackbox.jobs_plan import current_test_receipt, instructions, review_events, review_result


ROOT = r"D:\Review Lab\copy-1"
NODE = ["src/totals.js", "tests/new.test.js"]
CMD = "node --test tests/new.test.js"
TAP = """TAP version 13
ok 1 - zero
ok 2 - hours
1..2
# tests 2
# suites 0
# pass 2
# fail 0
# cancelled 0
# skipped 0
# todo 0
# duration_ms 8.2
"""
SPEC = """✔ zero (0.19ms)
ℹ tests 1
ℹ suites 0
ℹ pass 1
ℹ fail 0
ℹ cancelled 0
ℹ skipped 0
ℹ todo 0
ℹ duration_ms 7.1
"""


def event(command=CMD, output=TAP, **overrides):
    return {"kind": "test", "command": command, "output": output, "exit_code": 0, **overrides}


def assess(*events, paths=NODE, workspace=ROOT):
    claim = {"verdict": "approve", "reviewed_files": paths, "reason": "All changes inspected."}
    return review_result(json.dumps(claim), list(events), paths, workspace=workspace)


class ReviewTargets(unittest.TestCase):
    def test_old_suite_or_aggregate_cannot_approve_new_test(self):
        for command in ("node --test tests/old.test.js", "node --test", "node --test tests",
                        CMD + " tests/old.test.js", "node --test tests/*.test.js", "npm test"):
            with self.subTest(command=command):
                verdict = assess(event(command))
                self.assertEqual(verdict["tests"], "unverified")
                self.assertEqual(verdict["verdict"], "unverified")
                self.assertNotIn("test_receipt", verdict)

    def test_named_node_test_from_codex_tool_event(self):
        stream = [{"type": "item.completed", "item": {"type": "command_execution", "command": CMD,
                   "aggregated_output": TAP, "exit_code": 0}}, {"type": "turn.completed"}]
        parsed = adapters.parse_output("codex", "\n".join(map(json.dumps, stream)))
        verdict = assess(*review_events(parsed))
        self.assertEqual(verdict["verdict"], "approve")
        self.assertEqual(verdict["test_receipt"], {
            "runner": "node", "binding": "listed", "executed": 2, "matched_files": NODE[1:]})
        self.assertTrue(current_test_receipt(verdict, NODE))

    def test_absolute_spec_target_and_windows_shell(self):
        path = "tests/with space.spec.mjs"
        command = rf"""powershell.exe -Command 'node.exe --test --test-reporter=spec "{ROOT}\tests\with space.spec.mjs"'"""
        result = assess(event(command, SPEC.replace("\n", "\r\n"), kind="result"), paths=[path])
        self.assertEqual(result["test_receipt"], {
            "runner": "node", "binding": "absolute", "executed": 1, "matched_files": [path]})
        self.assertNotIn("Review Lab", json.dumps(result))

    def test_each_changed_node_file_must_have_its_own_pass(self):
        extra = "spec/new.test.cjs"
        paths = [*NODE, extra]
        other = event(r"cmd.exe /c node --test --test-reporter spec .\spec\new.test.cjs", SPEC)
        self.assertEqual(assess(event(), event(), paths=paths)["tests"], "unverified")
        # A duplicate observation cannot inflate the count.
        result = assess(event(), other, event(), paths=paths)
        self.assertEqual(result["test_receipt"]["matched_files"], sorted([extra, NODE[1]]))
        self.assertEqual(result["test_receipt"]["executed"], 3)
        self.assertTrue(current_test_receipt(result, paths))
        self.assertFalse(current_test_receipt(result, NODE))

    def test_no_wrappers_filters_or_unrelated_paths(self):
        for argument in ("../tests/new.test.js", r"temp\..\tests\new.test.js",
                         rf'"{ROOT}0\tests\new.test.js"', r"\\other\share\tests\new.test.js",
                         "different/new.test.js", "--test-name-pattern=zero tests/new.test.js",
                         "--test-only tests/new.test.js", "--test-reporter=dot tests/new.test.js",
                         "tests/new.test.js | more", "--import setup.mjs tests/new.test.js"):
            with self.subTest(argument=argument):
                self.assertEqual(assess(event("node --test " + argument))["tests"], "unverified")
        self.assertEqual(assess(event(), workspace=None)["verdict"], "unverified")

    def test_reject_counts_without_a_consistent_completed_run(self):
        for output in ("# pass 2", "Ran 2 tests in 0.04s\n\nOK", TAP + TAP, TAP.replace("# tests 2", "# tests 3"),
                       TAP.replace("# fail 0", ""), TAP.replace("cancelled 0", "cancelled 2"),
                       TAP.replace("# pass 2", "# pass 0").replace("# skipped 0", "# skipped 2")):
            with self.subTest(output=output):
                self.assertEqual(assess(event(output=output))["verdict"], "unverified")
        some = TAP.replace("pass 2", "pass 1").replace("skipped 0", "skipped 1")
        self.assertEqual(assess(event(output=some))["test_receipt"]["executed"], 1)

    def test_only_observed_complete_receipts_and_failure_dominates(self):
        for override in ({"truncated": True}, {"exit_code": False}, {"exit_code": None}, {"kind": "claim"}):
            with self.subTest(override=override):
                self.assertEqual(assess(event(**override))["tests"], "unverified")
        self.assertEqual(assess(event(exit_code=1), event())["verdict"], "changes_requested")
        self.assertEqual(assess(event(), event(output=TAP.replace("fail 0", "fail 1")))["tests"], "failed")

    def test_prior_approval_without_exact_receipt_is_stale(self):
        result = assess(event())
        self.assertFalse(current_test_receipt({}, NODE))
        for change in ({"runner": "pytest"}, {"executed": True}, {"executed": 0},
                       {"binding": "unknown"}, {"matched_files": ["tests/old.test.js"]}):
            with self.subTest(change=change):
                altered = {"test_receipt": {**result["test_receipt"], **change}}
                self.assertFalse(current_test_receipt(altered, NODE))

    def test_other_languages_and_mixed_suites_need_more_than_aggregate_counts(self):
        for paths in (["math_test.go"], ["tests/cost.rs"], ["Tests/CartTests.cs"], ["tests/example.json"],
                      [*NODE, "tests/test_config.py"], [*NODE, "tests/math_test.go"]):
            with self.subTest(paths=paths):
                result = assess(event(), event("go test ./...", "ok example 0.1s"), paths=paths)
                self.assertEqual(result["verdict"], "unverified")
                self.assertFalse(current_test_receipt(result, paths))

    def test_python_setup_and_fixture_do_not_replace_executed_case(self):
        paths = ["tests/__init__.py", "tests/conftest.py", "fixtures/input.csv", "tests/feature.py"]
        observed = event("python -B -m pytest -v", "tests/feature.py::test_sum PASSED\n1 passed in 0.11s")
        result = assess(observed, paths=paths)
        self.assertEqual(result["test_receipt"]["matched_files"], ["tests/feature.py"])
        self.assertTrue(current_test_receipt(result, paths))
        self.assertEqual(assess(observed, paths=paths[:-1])["tests"], "unverified")
        self.assertEqual(assess(observed, paths=paths + ["tests/test_other.py"])["tests"], "unverified")

    def test_source_only_review_retains_existing_evidence_requirement(self):
        result = assess(event(), paths=["src/totals.js"])
        self.assertEqual(result["verdict"], "approve")
        self.assertTrue(current_test_receipt(result, ["src/totals.js"]))
        self.assertEqual(assess(paths=["src/totals.js"])["verdict"], "unverified")

    def test_reviewer_gets_actionable_node_instructions(self):
        run = {"plan": {}, "goal": "Check the totals."}
        task = {"id": "review", "scope": "Review only.", "acceptance": "Verify each change."}
        prompt = instructions(run, task, workspace=ROOT)
        self.assertIn("node --test", prompt)
        self.assertIn("changed test file path per invocation", prompt)
