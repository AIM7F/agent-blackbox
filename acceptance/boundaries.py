"""Independent, offline regression counts. Run with python -I -B acceptance/boundaries.py.

Only synthetic inputs. The exercise records counts and hashes, never exception
strings, source content, profile paths, temporary names or generated values.
"""
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "acceptance")]
from run import fingerprint

SUITES = {"account": 8, "queue": 8, "transfer": 6}


def stamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def file_hash(path):
    return sha256(path.read_bytes()).hexdigest()


def tests():
    observed = {}
    for label, count in SUITES.items():
        module = "test_" + label + "_boundaries"
        path = ROOT / "acceptance" / (module + ".py")
        suite = unittest.defaultTestLoader.loadTestsFromName("acceptance." + module)
        trial = unittest.TestResult()
        with redirect_stderr(StringIO()), redirect_stdout(StringIO()):
            suite.run(trial)
        passed = (trial.wasSuccessful() and not trial.skipped and not trial.expectedFailures
                  and trial.testsRun == count)
        observed[label] = {
            "result": "PASS" if passed else "FAIL",
            "test_sha256": file_hash(path), "planned": count, "methods": trial.testsRun,
            "failures_including_subtests": len(trial.failures), "errors": len(trial.errors),
            "skipped": len(trial.skipped), "expected_failures": len(trial.expectedFailures),
            "unexpected_successes": len(trial.unexpectedSuccesses),
        }
    return observed


def main():
    service = ROOT / "blackbox"
    started, source = stamp(), fingerprint(service)
    checks = tests()
    ok = source == fingerprint(service) and all(entry["result"] == "PASS" for entry in checks.values())
    print(json.dumps({
        "schema": "agent-blackbox.boundaries.v1",
        "result": "PASS" if ok else "FAIL",
        "started": started,
        "finished": stamp(),
        "source_sha256": source,
        "checks": checks,
        "scope": "Synthetic account selectors, stopped-before-launch adapters, a controlled queue, local files, SQLite, rendered briefs and JSON. No provider, human or live-account claim. Failure counts include subtests.",
    }, indent=2))
    return int(not ok)


if __name__ == "__main__":
    raise SystemExit(main())
