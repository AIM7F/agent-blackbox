"""Review transcript checks. No command in any fixture is executed."""
import json
import unittest

from blackbox.jobs_plan import review_result

ROOT = r"D:\Review Lab\standalone-3"
CMD = "python -B -m unittest discover -s tests -v"
ABS = r'python -B -m unittest discover -s "D:\Review Lab\standalone-3\tests" -v'
FILES = ["duration.py", "tests/test_duration.py"]
OUT = """test_zero (test_duration.DurationTests.test_zero) ... ok
test_hours (test_duration.DurationTests.test_hours) ... ok

----------------------------------------------------------------------
Ran 2 tests in 0.078s

OK
"""
PYTEST = """================== test session starts ===================
tests/test_duration.py::test_zero PASSED              [ 50%]
tests/test_duration.py::test_hours PASSED             [100%]

================== 2 passed in 0.08s ===================
"""


def result(command=CMD, output=OUT, **kwargs):
    return {"command": command, "output": output, "kind": "test", "exit_code": 0, **kwargs}


def review(*events, files=FILES):
    claim = json.dumps({"reason": "looked at all files", "verdict": "approve", "reviewed_files": files})
    return review_result(claim, list(events), files, workspace=ROOT)


class TranscriptTests(unittest.TestCase):
    def test_bind_changed_file_and_distinct_methods(self):
        for command, binding in [(CMD, "listed"), (ABS, "absolute"),
                                 (r'"C:\\WINDOWS\\system32\\cmd.exe" /c ' + "'" + CMD + "'", "listed"),
                                 ("powershell.exe -Command '" + ABS + "'", "absolute")]:
            with self.subTest(command=command):
                checked = review(result(command))
                self.assertEqual(checked["verdict"], "approve", checked)
                self.assertEqual(checked["test_receipt"], {
                    "runner": "unittest", "executed": 2, "binding": binding,
                    "matched_files": ["tests/test_duration.py"]})
                self.assertNotIn("Review Lab", json.dumps(checked))

    def test_unique_method_count_and_skips(self):
        out = OUT.replace("test_hours (test_duration.DurationTests.test_hours) ... ok",
                          "test_hours (test_duration.DurationTests.test_hours) ... skipped 'offline'")
        self.assertEqual(review(result(output=out))["verdict"], "unverified")
        self.assertEqual(review(result(output=out.replace("OK", "OK (skipped=1)")))
                         ["test_receipt"]["executed"], 1)
        self.assertEqual(review(result(output=OUT.replace("test_hours", "test_zero")))["tests"], "unverified")
        self.assertEqual(review(result(output=OUT.replace("Ran 2", "Ran 10")))["tests"], "unverified")

    def test_older_unittest_and_docstrings(self):
        out = OUT.replace(".test_hours)", ")").replace(".test_zero)", ")")
        out = out.replace("test_zero (test_duration.DurationTests) ... ok",
                          "test_zero (test_duration.DurationTests)\nZero is a valid duration. ... ok")
        self.assertEqual(review(result(output=out.replace("\n", "\r\n")))["verdict"], "approve")

    def test_unrelated_or_incomplete_modules_do_not_tally(self):
        for transcript in ["Ran 5 tests in 1s\n\nOK\n", OUT.replace("test_duration", "test_unrelated"),
                           OUT.replace("(test_duration.", "(other.test_duration."), OUT + "other task",
                           OUT.replace(" ... ok", " ... skipped")]:
            with self.subTest(transcript=transcript):
                self.assertEqual(review(result(output=transcript))["tests"], "unverified")
        self.assertEqual(review(result(), files=FILES + ["tests/test_extra.py"])["verdict"], "unverified")
        self.assertEqual(review(result(), result(output=OUT.replace("test_duration", "test_extra")),
                                files=FILES + ["tests/test_extra.py"])["verdict"], "unverified")

    def test_foreign_paths_traversal_and_wrappers_refused(self):
        for command in [ABS.replace("standalone-3", "standalone-30"), ABS.replace("D:", "F:"),
                        CMD.replace("tests", "../tests"), CMD.replace("tests", r"unused\..\tests"),
                        CMD.replace("tests", r"\\remote\folder"), r"X:\tools\python -m unittest",
                        CMD + " -p test_other.py", CMD + " -s tests", CMD + " | more",
                        CMD.replace("-v", "-q"), "pytest -v", "node --test"]:
            with self.subTest(command=command):
                self.assertNotEqual(review(result(command))["tests"], "passed")

    def test_pytest_case_paths_and_counts(self):
        command = "python -B -m pytest -v"
        self.assertEqual(review(result(command, PYTEST))["test_receipt"]["executed"], 2)
        for replacement in ["other/extra.py", "tests/test_other.py", "../tests/test_duration.py"]:
            self.assertEqual(review(result(command, PYTEST.replace(FILES[1], replacement)))["tests"], "unverified")
        for args in [" -k zero", " ../tests", " other", " --rootdir=other"]:
            self.assertEqual(review(result(command + args, PYTEST))["tests"], "unverified")
        self.assertEqual(review(result(command, PYTEST.replace("2 passed", "1 passed")))["tests"], "unverified")

    def test_structured_receipts_only(self):
        for event in [result(exit_code=False), result(kind="claim"), result(exit_code=None), result(truncated=True)]:
            self.assertEqual(review(event)["verdict"], "unverified")
        self.assertEqual(review(result(), result(exit_code=1))["verdict"], "changes_requested")
        self.assertEqual(review(result(exit_code=1), result())["tests"], "failed")
        self.assertEqual(review(result(ABS, output=""))["tests"], "unverified")

    def test_nested_directory_match(self):
        files = ["duration.py", "tests/unit/test_duration.py"]
        self.assertEqual(review(result(), files=files)["tests"], "unverified")
        transcript = OUT.replace("(test_duration.", "(unit.test_duration.")
        self.assertEqual(review(result(output=transcript), files=files)["tests"], "passed")
        self.assertEqual(review(result(CMD.replace("tests", "tests/unit")), files=files)["tests"], "passed")
