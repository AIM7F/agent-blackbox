"""Offline tests for sandbox proof association. These tests never create a VM."""
import ast
from contextlib import nullcontext, redirect_stdout
from copy import deepcopy
from hashlib import sha256
from io import BytesIO, StringIO
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch
from xml.etree import ElementTree

from acceptance import guest_payload, verify_guest, windows_sandbox


def unit_fixture(skipped=False):
    return {
        "unit_sha256": "a" * 64, "tests_run": 8, "planned": 8, "successful": 7 if skipped else 8,
        "error_count": 0, "failure_count": 0, "skip_count": int(skipped),
        "skipped": [verify_guest.GIT_CASE] if skipped else [], "failures": [], "errors": [],
        "stage": "finished", "passed": True, "full_pass": not skipped, "worker_exit": 0,
        "result": "PASS_WITH_SKIPS" if skipped else "PASS", "checks": {
            "offline_at_start": True, "offline_at_end": True, "runtime_and_source": True, "suite_complete": True,
        },
    }


def ready_fixture():
    return {"stage": "desktop-ready", "result": "READY", "nonce_sha256": sha256(b"1" * 32).hexdigest()}


def case(desktop=False):
    def digest(value):
        return sha256(value.encode()).hexdigest()
    nonce = digest("receipt")
    phases = ("installed", "portable" if desktop else "reinstalled")
    pkg = {
        "version": "0.1.0", "result": "PASS", "service_smoke": "passed", "files": 151,
        "portable_members": 153, "desktop_sha256": digest("app"), "portable_sha256": digest("zip"),
        "installer_sha256": digest("installer"), "tree_digest": digest("files"),
    }
    proof = {
        "session": "guest-desktop" if desktop else "guest-local-system",
        "entry": "existing-login" if desktop else "session-zero",
        "artifacts": {"binary": digest("app"), "setup.exe": digest("installer"),
                      "portable.zip": digest("zip"), "guest_payload.py": digest("check")},
        "guest": {"nonce_sha256": nonce, "checks": {"hash_guest_payload.py": True}},
        "offline_service": {"checks": {"fresh_library_launch_policy": True}},
        "payload": {},
    }
    if desktop:
        proof["ready"] = {"result": "READY", "stage": "desktop-ready", "nonce_sha256": nonce}
    for phase in phases:
        proof["guest"]["checks"].update({"payload-" + phase: True, "runtime_" + phase: True})
        proof["payload"][phase] = {
            "schema": "agent-blackbox.guest-payload.v1", "phase": phase, "result": "PASS",
            "nonce_sha256": nonce, "files": 151,
            **{k: pkg[k] for k in ("desktop_sha256", "tree_digest", "portable_sha256")},
            "uninstaller_sha256": None if phase == "portable" else digest("uninstall"),
        }
    return proof, pkg


def complete_fixture(desktop, skips=None):
    """Synthetic timing, hashes and counters for the two independent review modes."""
    proof, pkg = case(desktop)
    guest = proof["guest"]
    nonce = guest["nonce_sha256"]
    times = [f"2020-01-01T00:00:0{i}+00:00" for i in range(6)]
    proof.update(started=times[0], finished=times[5], stopped=True, result="PASS", network="Disable",
                 input_read_only=True, output="separate new directory", units_requested=skips is not None,
                 core_result="PASS", unit_summary=windows_sandbox.unit_summary(None, None))
    files = proof["artifacts"]
    for name in verify_guest.ARTIFACTS | {"guest_records.py"}:
        files.setdefault(name, sha256(name.encode()).hexdigest())
    proof["offline_service"].update(schema="agent-blackbox.guest.v1", result="PASS", passed=True,
                                    started_utc=times[1], finished_utc=times[2], nonce_sha256=nonce,
                                    guest_account="wdag-interactive" if desktop else "system-session0",
                                    provider_launches_requested=0, sqlite_databases_checked=3, blocks_inflated=5,
                                    checks=dict.fromkeys(windows_sandbox.CORE_CHECKS, True))
    details = dict(session_zero=not desktop, ui_attempted=desktop, custom_destination=not desktop,
                   os_build=1, core_exit=0, setup_exit=0, uninstall_exit=0)
    guest.update(result="PASS", stage="finished", details=details)
    guest["checks"].update(dict.fromkeys(verify_guest.GUEST_CHECKS if desktop else verify_guest.HEADLESS_CHECKS, True))
    if desktop:
        for mode in ("installed", "portable"):
            details[mode] = dict(dict.fromkeys(verify_guest.UI_CHECKS, True), stage="complete", mode=mode,
                                 language="en", tray_before="On", elapsed_ms=1, exit_code=0)
    else:
        details.update(seed_exit=0, reopen_exit=0, reinstall_exit=0)
        proof["history"] = {phase: dict(phase=phase, at=at, verified=True, versions=2,
                                        nonce_sha256=nonce, binding=sha256(b"fixture").hexdigest())
                            for phase, at in zip(("seed", "reopen"), times[3:5])}
    if skips is not None:
        files.update({"unit.zip": "a" * 64, "guest_tests.py": verify_guest.ARCHIVE_HELPER})
        details["unit_exit"] = 0
        guest["checks"].update({"unit_suite": True, "hash_unit.zip": True, "hash_guest_tests.py": True})
        count = len(verify_guest.UNIT_MODULES)
        unit = unit_fixture(skips)
        unit.update(planned=count, tests_run=count, successful=count - int(skips), nonce_sha256=nonce,
                    account="WDAGUtilityAccount" if desktop else "SYSTEM", modules=dict.fromkeys(
                        verify_guest.UNIT_MODULES, 1))
        proof.update(unit_suite=unit, result=unit["result"],
                     unit_summary=windows_sandbox.unit_summary(unit, files["unit.zip"]))
    return proof, pkg


def diagnostics_fixture(desktop, *, errors=True):
    """Synthetic worker completed, with an optional three-case failure in the suite."""
    from acceptance.guest_tests import PORTABLE_FIELDS

    proof, _ = complete_fixture(desktop, True)
    unit = proof["unit_suite"]
    unit["portable_diagnostics"] = dict.fromkeys(PORTABLE_FIELDS, None)
    unit["portable_diagnostics"].update(elevated=True, directory_owner_is_user=False)
    if errors:
        unit["modules"]["test_portable"] = 7
        planned = sum(unit["modules"].values())
        unit.update(result="FAIL", passed=False, error_count=3, errors=[{"type": "ValueError"} for _ in range(3)],
                    planned=planned, tests_run=planned, successful=planned - 4)
        proof["result"] = proof["guest"]["result"] = "FAIL"
        proof["guest"]["checks"]["unit_suite"] = False
        proof["guest"]["details"]["unit_exit"] = 1
        proof["unit_summary"] = windows_sandbox.unit_summary(unit, proof["artifacts"]["unit.zip"])
    return proof


def git_fixture(*, desktop=False, skipped=False):
    """Synthetic receipts for the optional, fixed five-file offline Git input."""
    proof, package = complete_fixture(desktop, skipped)
    manifest = "0a73effd185b8f9c4e1dbee418076f561d88ed54f73db4b4c978dc040b1fa7bd"
    proof["artifacts"]["git_fixture"] = manifest
    proof["unit_suite"]["git_fixture"] = {
        "manifest": manifest, "calls": {"init": 1, "add": 2, "commit": 1, "rev-parse": 1, "config": 2, "status": 5},
        "modified": True, "staged": True, "unchanged": True,
    }
    return proof, package


def windows_fixture(with_git=True):
    proof, package = git_fixture() if with_git else complete_fixture(False, True)
    package["version"] = "0.1.4"
    proof["artifacts"]["guest_tests.py"] = verify_guest.WINDOWS_HELPER
    unit = proof["unit_suite"]
    unit.update(python="3.13.15", modules=verify_guest.WINDOWS_CASES.copy(),
                windows_suite=deepcopy(verify_guest.WINDOWS_SUITE), planned=443, tests_run=443,
                successful=443 - unit["skip_count"])
    proof["unit_summary"] = windows_sandbox.unit_summary(unit, unit["unit_sha256"])
    return proof, package


def review_fixture(proof, *args, package=None):
    """Test only the verifier's JSON output with in-memory input."""
    output = StringIO()
    receipts = [(proof, "b" * 64)]
    if package is not None:
        args = (*args, "--package-report", "synthetic-package.json")
        receipts.append((package, "c" * 64))
    with (patch.object(sys, "argv", ["verify_guest.py", "synthetic.json", *args]),
          patch.object(verify_guest, "receipt", side_effect=receipts),
          redirect_stdout(output)):
        code = verify_guest.main()
    return code, json.loads(output.getvalue())


class GuestInventory(unittest.TestCase):
    def test_windows_inventory_is_complete_and_posix_cases_stay_separate(self):
        from acceptance import guest_tests as stage, verify_guest_repeats as previous
        root = stage.HERE.parents[1]
        self.assertEqual(sha256(stage.HERE.read_bytes()).hexdigest(), verify_guest.WINDOWS_HELPER)
        self.assertEqual(stage.WINDOWS_VERSION, verify_guest.WINDOWS_SUITE["version"])
        self.assertEqual(stage.POSIX_ONLY, {"tests/test_publish_portability.py"})
        self.assertEqual({Path(p).stem for p in stage.POSIX_ONLY}, set(verify_guest.WINDOWS_SUITE["posix_only"]))
        self.assertFalse(stage.WINDOWS_FIXTURES & stage.POSIX_ONLY)
        self.assertEqual(stage.WINDOWS_FIXTURES - stage.FIXTURES, {
            "tests/test_portable_discovery.py", "tests/test_relocated_jobs.py", "desktop/display.cjs",
            "tests/test_restore_ownership.py", "tests/test_review_drift.py", "tests/test_exit_save.py",
            "tests/test_library_owner.py", "tests/test_review_targets.py", "tests/test_task_scopes.py",
        })
        self.assertEqual(stage.FIXTURES | {"backend.json"} | previous.TOOLS, previous.MEMBERS)
        self.assertEqual(len(previous.MEMBERS), 52)
        self.assertEqual(len(stage.WINDOWS_FIXTURES | {"backend.json"} | previous.TOOLS), 61)
        self.assertEqual(previous.UNIT_HELPER, verify_guest.ARCHIVE_HELPER)
        self.assertNotEqual(previous.UNIT_HELPER, verify_guest.WINDOWS_HELPER)
        tests = {(p.relative_to(root)).as_posix() for p in (root / "tests").glob("test_*.py")}
        # Exercise newer platform fixtures in source CI while verifying the
        # archived 0.1.4 guest against the original 26-module receipt.
        extra_source = {"test_macos_git": 6, "test_macos_paths": 8}
        self.assertEqual(tests, stage.POSIX_ONLY | {f"tests/test_{n}.py" for n in stage.MODULES}
                         | {f"tests/{name}.py" for name in extra_source})
        for folder, pattern, expected in (("desktop", "*.cjs", stage.WINDOWS_FIXTURES),
                                          ("blackbox", "**/*.py", stage.BACKEND)):
            names = {p.relative_to(root).as_posix() for p in (root / folder).glob(pattern)}
            self.assertEqual(names, {p for p in expected if p.startswith(folder + "/")})
        counts = {}
        for file in tests:
            tree = ast.parse((root / file).read_text(encoding="utf-8"))
            counts[Path(file).stem] = sum(isinstance(n, ast.FunctionDef) and n.name.startswith("test_")
                                          for n in ast.walk(tree))
        self.assertEqual(counts.pop("test_publish_portability"), 10)
        for name, expected_count in extra_source.items():
            self.assertEqual(counts.pop(name), expected_count)
        self.assertEqual(counts, verify_guest.WINDOWS_CASES)
        self.assertEqual((len(counts), sum(counts.values())), (26, 443))
        stage.check_version(lambda name: (root / name).read_bytes())

    def test_staging_rejects_mismatched_package_or_embedded_version(self):
        from acceptance import guest_tests as stage
        sources = {"package.json": b'{"version":"0.1.4"}',
                   "package-lock.json": b'{"version":"0.1.4","packages":{"":{"version":"0.1.4"}}}',
                   "blackbox/__init__.py": b'__version__ = "0.1.4"'}
        stage.check_version(sources.__getitem__)
        for key, raw in sources.items():
            with self.subTest(key=key), self.assertRaises(ValueError):
                stage.check_version({**sources, key: raw.replace(b"0.1.4", b"0.1.3")}.__getitem__)

    def test_current_windows_scope_and_optional_git_are_explicit(self):
        for git in (True, False):
            proof, pkg = windows_fixture(git)
            code, result = review_fixture(proof, "--headless", package=pkg)
            self.assertEqual((code, result["result"]), (0, "PASS" if git else "PASS_WITH_SKIPS"))
            self.assertEqual(result["windows_suite"], {**verify_guest.WINDOWS_SUITE, "modules": 26})
            self.assertEqual(result["unit_counts"]["successful"], 443 if git else 442)
            code, _ = review_fixture(proof, "--headless", "--require-git", package=pkg)
            self.assertEqual(code, 0 if git else 1)

    def test_previous_candidate_and_redistributed_tests_are_rejected(self):
        added = {"test_restore_ownership": 13, "test_review_drift": 9, "test_exit_save": 10,
                 "test_library_owner": 8, "test_review_targets": 12, "test_task_scopes": 17}
        proof, pkg = windows_fixture()
        unit = proof["unit_suite"]
        modules = unit["modules"]
        for name, amount in added.items():
            self.assertEqual(modules[name], amount)
            moved = {**modules, name: amount - 1, "test_vault": modules["test_vault"] + 1}
            with self.subTest(module=name):
                self.assertFalse(verify_guest.suite_matches(dict(unit, modules=moved), proof["artifacts"]))
        # The earlier 0.1.4 candidate also reported its package version as 0.1.4.
        # Make its 374-test counters internally consistent to test the actual release gate.
        for name in added:
            del modules[name]
        self.assertEqual((len(modules), sum(modules.values())), (20, 374))
        unit.update(planned=374, tests_run=374, successful=374)
        proof["unit_summary"] = windows_sandbox.unit_summary(unit, unit["unit_sha256"])
        for helper in (verify_guest.WINDOWS_HELPER,
                       "fc0c6cda287c57ae836b6794b0ca28790a4905709e9648f9d59d40f00f8f1155"):
            proof["artifacts"]["guest_tests.py"] = helper
            code, report = review_fixture(proof, "--headless", "--require-git", package=pkg)
            self.assertEqual((code, report["result"]), (1, "FAIL"))
            self.assertFalse(report["checks"]["unit_counts_match"])
            self.assertNotIn("windows_suite", report)

    def test_no_missing_or_exchanged_cases_or_downgrade_under_current_helper(self):
        clean, pkg = windows_fixture()
        for change in ("no_scope", "fake_target", "posix", "drop", "redistribute", "unknown_helper",
                       "archive_helper", "boolean", "bad_python", "unreported_git_skip"):
            proof = deepcopy(clean)
            unit = proof["unit_suite"]
            counts = unit["modules"]
            with self.subTest(change=change):
                if change == "no_scope":
                    del unit["windows_suite"]
                elif change == "fake_target":
                    unit["windows_suite"]["target"] = "posix"
                elif change == "posix":
                    counts["test_publish_portability"] = counts.pop("test_portable_discovery")
                elif change == "drop":
                    counts["test_service"] += counts.pop("test_relocated_jobs")
                elif change == "redistribute":
                    counts["test_portable_discovery"] -= 1
                    counts["test_relocated_jobs"] += 1
                elif change == "unknown_helper":
                    proof["artifacts"]["guest_tests.py"] = "7" * 64
                elif change == "archive_helper":
                    proof["artifacts"]["guest_tests.py"] = verify_guest.ARCHIVE_HELPER
                elif change == "boolean":
                    counts["test_vault_stress"] = True
                elif change == "bad_python":
                    unit["python"] = "3.13.14"
                elif change == "unreported_git_skip":
                    del proof["artifacts"]["git_fixture"], unit["git_fixture"]
                code, report = review_fixture(proof, "--headless", package=pkg)
                self.assertEqual((code, report["result"]), (1, "FAIL"))
                self.assertNotIn("git_fixture", report)
                self.assertNotIn("windows_suite", report)

    def test_old_modules_only_for_old_package_and_helper(self):
        old, old_pkg = git_fixture()
        new, new_pkg = windows_fixture()
        old_pkg["version"] = "0.1.3"
        for proof, package in ((old, old_pkg), (new, new_pkg)):
            self.assertIsNotNone(verify_guest.verify_payload(proof, package))
        for proof, package in ((old, new_pkg), (new, old_pkg)):
            code, report = review_fixture(proof, "--headless", "--require-git", package=package)
            self.assertEqual((code, report["result"]), (1, "FAIL"))
            self.assertFalse(report["checks"]["payload_matches_package"])
        old["artifacts"]["guest_tests.py"] = verify_guest.WINDOWS_HELPER
        self.assertEqual(verify_guest.assess_service(old, headless=True)["result"], "FAIL")

    def test_git_summary_only_for_a_complete_offline_headless_run(self):
        proof, package = git_fixture()
        for mode in (["--headless"], ["--headless", "--require-git"]):
            code, report = review_fixture(proof, *mode, package=package)
            self.assertEqual((code, report["result"]), (0, "PASS"))
            self.assertTrue(report["checks"]["unit_git_fixture"])
            self.assertEqual(report["git_fixture"], proof["unit_suite"]["git_fixture"])
            self.assertEqual(report["unit_counts"]["skip_count"], 0)
            self.assertEqual(report["strict_gui_result"], "FAIL")
        code, report = review_fixture(proof, "--service-only")
        self.assertEqual((code, report["result"]), (1, "PARTIAL"))
        self.assertNotIn("git_fixture", report)
        for args in (["--service-only", "--require-git"], ["--require-git"], ["--require-units"]):
            code, report = review_fixture(proof, *args)
            self.assertEqual((code, report["result"]), (1, "FAIL"))
            self.assertNotIn("git_fixture", report)
        wrong = dict(package, installer_sha256="9" * 64)
        code, report = review_fixture(proof, "--headless", "--require-git", package=wrong)
        self.assertEqual((code, report["result"]), (1, "FAIL"))
        self.assertNotIn("git_fixture", report)

    def test_git_is_optional_only_if_both_fields_are_absent(self):
        for skipped in (None, False, True):
            proof, _ = complete_fixture(False, skipped)
            code, report = review_fixture(proof, "--headless")
            self.assertEqual((code, report["result"]), (0, "PASS_WITH_SKIPS" if skipped else "PASS"))
            self.assertNotIn("git_fixture", report)
            code, report = review_fixture(proof, "--headless", "--require-git")
            self.assertEqual((code, report["result"]), (1, "FAIL"))
            self.assertFalse(report["checks"]["unit_git_fixture"])
            self.assertNotIn("git_fixture", report)
        for origin in ("artifacts", "unit_suite"):
            proof, _ = git_fixture()
            del proof[origin]["git_fixture"]
            for args in (["--headless"], ["--service-only"]):
                code, report = review_fixture(proof, *args)
                self.assertEqual((code, report["result"]), (1, "FAIL"))
                self.assertNotIn("git_fixture", report)
        proof, _ = complete_fixture(False)
        proof["artifacts"]["git_fixture"] = None
        self.assertEqual(review_fixture(proof, "--headless")[0], 1)

    def test_git_manifest_counts_and_result_flags_are_strict_and_redacted(self):
        proof, _ = git_fixture()
        fixture = proof["unit_suite"]["git_fixture"]
        calls = fixture["calls"]
        bad = [None, False, "private-fixture", [], {}, dict(fixture, extra="private-fixture"),
               dict(fixture, manifest="a" * 64), dict(fixture, calls=None),
               dict(fixture, calls=dict(calls, extra="private-fixture"))]
        bad.extend({k: v for k, v in fixture.items() if k != missing} for missing in fixture)
        for key in ("staged", "modified", "unchanged"):
            bad.extend({**fixture, key: wrong} for wrong in (False, 1, None))
        for key, count in calls.items():
            bad.append(dict(fixture, calls={k: v for k, v in calls.items() if k != key}))
            bad.extend(dict(fixture, calls={**calls, key: wrong})
                       for wrong in (True, count + 1, float(count), str(count)))
        for i, wrong in enumerate(bad):
            with self.subTest(index=i):
                changed = deepcopy(proof)
                changed["unit_suite"]["git_fixture"] = wrong
                code, report = review_fixture(changed, "--headless")
                self.assertEqual((code, report["result"]), (1, "FAIL"))
                self.assertFalse(report["checks"]["unit_git_fixture"])
                self.assertNotIn("git_fixture", report)
                self.assertNotIn("private-fixture", json.dumps(report))
        proof["artifacts"]["git_fixture"] = "d" * 64
        self.assertEqual(review_fixture(proof, "--headless")[0], 1)
        fixture["manifest"] = "d" * 64  # Two matching but untrusted digests.
        self.assertEqual(review_fixture(proof, "--headless")[0], 1)

    def test_git_requires_the_same_system_run_and_zero_skips(self):
        for desktop, skipped in ((True, False), (False, True)):
            proof, _ = git_fixture(desktop=desktop, skipped=skipped)
            args = [] if desktop else ["--headless"]
            code, report = review_fixture(proof, *args)
            self.assertEqual((code, report["result"]), (1, "FAIL"))
            self.assertFalse(report["checks"]["unit_git_fixture"])
            self.assertNotIn("git_fixture", report)
        proof, _ = git_fixture()
        changes = {
            "entry": None, "units_requested": False, "network": "Enable", "input_read_only": False,
            "offline_service.guest_account": "wdag-interactive", "guest.details.session_zero": False,
            "guest.checks.offline_at_end": False, "guest.checks.hash_unit.zip": False,
            "guest.details.unit_exit": 1, "unit_suite.worker_exit": 1, "unit_suite.account": "WDAGUtilityAccount",
            "unit_suite.nonce_sha256": "a" * 64, "unit_suite.checks.offline_at_end": False,
            "unit_suite.full_pass": False, "unit_suite.skipped": [verify_guest.GIT_CASE],
            "unit_suite.error_count": 1, "unit_suite.failure_count": 1, "unit_suite.skip_count": False,
            "unit_suite.successful": 1, "unit_summary.skips": 1, "unit_summary.result": "PASS_WITH_SKIPS",
            "artifacts.unit.zip": [], "artifacts.guest_tests.py": proof["artifacts"]["git_fixture"],
        }
        for field, value in changes.items():
            with self.subTest(field=field):
                changed = deepcopy(proof)
                branch, key = changed, field
                while key not in branch:
                    parent, key = key.split(".", 1)
                    branch = branch[parent]
                branch[key] = value
                code, report = review_fixture(changed, "--headless")
                self.assertEqual((code, report["result"]), (1, "FAIL"))
                self.assertFalse(report["checks"]["unit_git_fixture"])
                self.assertNotIn("git_fixture", report)

    def test_system_identity_cannot_claim_gui_even_with_complete_ui_fields(self):
        proof, _ = complete_fixture(True)
        proof.update(session="guest-local-system", entry="session-zero")
        del proof["ready"]
        proof["guest"]["details"]["session_zero"] = True
        proof["offline_service"]["guest_account"] = "system-session0"
        result = verify_guest.assess(proof)
        self.assertEqual(result["result"], "FAIL")
        self.assertEqual([k for k, v in result["checks"].items() if not v], ["interactive_desktop_install"])
        for key, value in (("custom_destination", True), ("custom_destination", 0), ("ui_attempted", False),
                           ("ui_attempted", 1), ("session_zero", 0)):
            changed, _ = complete_fixture(True)
            changed["guest"]["details"][key] = value
            result = verify_guest.assess(changed)
            self.assertFalse(result["checks"]["interactive_desktop_install"])
            self.assertEqual(result["result"], "FAIL")

    def test_bound_diagnostics_can_explain_failed_tests_without_granting_credit(self):
        for desktop, mode in ((True, []), (False, ["--headless"]), (False, ["--service-only"])):
            proof = diagnostics_fixture(desktop)
            code, report = review_fixture(proof, *mode)
            self.assertEqual(code, 1)
            self.assertEqual(report["result"], "PARTIAL" if "--service-only" in mode else "FAIL")
            self.assertTrue(report["portable_diagnostics_bound"])
            self.assertEqual(report["portable_diagnostics"], proof["unit_suite"]["portable_diagnostics"])
            self.assertNotIn("ValueError", json.dumps(report))
            # A later UI error can prevent the guest's final check. The two
            # independent, successful unit-stage offline checks still bind.
            del proof["guest"]["checks"]["offline_at_end"]
            self.assertIsNotNone(verify_guest.bound_ownership_flags(proof))

    def test_unbound_failure_diagnostics_are_never_exported(self):
        proof = diagnostics_fixture(False)
        bad = {
            "units_requested": False, "input_read_only": False, "network": "Enable", "entry": "logon",
            "guest.details.session_zero": False, "guest.details.custom_destination": False,
            "guest.details.unit_exit": 0, "guest.checks.unit_suite": True, "guest.checks.hash_unit.zip": False,
            "guest.checks.hash_guest_tests.py": False, "guest.checks.installed_runtime": False,
            "guest.checks.offline_at_start": False, "guest.checks.offline_at_end": False,
            "offline_service.guest_account": "wdag-interactive", "offline_service.nonce_sha256": "1" * 64,
            "guest.nonce_sha256": "2" * 64, "unit_suite.nonce_sha256": "3" * 64,
            "artifacts.guest_tests.py": "invalid", "artifacts.unit.zip": "4" * 64,
            "unit_suite.account": "WDAGUtilityAccount", "unit_suite.unit_sha256": "5" * 64,
            "unit_suite.worker_exit": False, "unit_suite.worker_error": {"line": 1}, "unit_suite.stage": "worker",
            "unit_suite.checks.offline_at_end": False, "unit_suite.checks.offline_at_start": False,
            "unit_suite.checks.suite_complete": False, "unit_suite.checks.runtime_and_source": False,
            "unit_suite.passed": True, "unit_suite.full_pass": True, "unit_suite.result": "PASS",
            "unit_summary.errors": 0, "unit_summary.result": "PASS",
        }
        for name, value in bad.items():
            with self.subTest(name=name):
                changed = deepcopy(proof)
                branch, key = changed, name
                while key not in branch and "." in key:
                    parent, key = key.split(".", 1)
                    branch = branch[parent]
                branch[key] = value
                code, report = review_fixture(changed, "--service-only")
                self.assertEqual(code, 1)
                self.assertFalse(report["portable_diagnostics_bound"])
                self.assertNotIn("portable_diagnostics", report)
        desktop = diagnostics_fixture(True)
        desktop["ready"]["nonce_sha256"] = "1" * 64
        self.assertIsNone(verify_guest.bound_ownership_flags(desktop))

    def test_ambiguous_diagnostic_inputs_prevent_positive_result(self):
        proof = diagnostics_fixture(False, errors=False)
        code, report = review_fixture(proof, "--headless")
        self.assertEqual(code, 0)
        self.assertEqual(report["result"], "PASS_WITH_SKIPS")
        self.assertTrue(report["portable_diagnostics_bound"])
        proof["artifacts"]["guest_tests.py"] = proof["artifacts"]["unit.zip"]
        code, report = review_fixture(proof, "--headless")
        self.assertEqual(code, 1)
        self.assertEqual(report["result"], "FAIL")
        self.assertFalse(report["portable_diagnostics_bound"])
        self.assertNotIn("portable_diagnostics", report)

    def test_legacy_service_failure_receipt_keeps_only_service_credit(self):
        proof = diagnostics_fixture(False)
        for key in ("entry", "payload", "core_result", "unit_summary"):
            del proof[key]
        del proof["artifacts"]["guest_payload.py"]
        del proof["offline_service"]["checks"]["fresh_library_launch_policy"]
        del proof["guest"]["checks"]["offline_at_end"]
        del proof["unit_suite"]["portable_diagnostics"]
        proof["stages"] = ["offline-service", "unit-suite"]
        code, report = review_fixture(proof, "--service-only")
        self.assertEqual((code, report["result"], report["service_result"]), (1, "PARTIAL", "PASS"))
        self.assertEqual(report["unit_result"], "FAIL")
        self.assertEqual(report["unit_counts"]["error_count"], 3)
        self.assertEqual(report["post_service_network_observation"], "following_unit_phase")
        self.assertNotIn("portable_diagnostics_bound", report)
        self.assertNotIn("portable_diagnostics", report)

    def test_headless_and_desktop_outcomes_never_mix_or_upgrade_skips(self):
        for desktop in (False, True):
            for skipped in (None, False, True):
                with self.subTest(desktop=desktop, skipped=skipped):
                    proof, pkg = complete_fixture(desktop, skipped)
                    expected = "PASS_WITH_SKIPS" if skipped else "PASS"
                    ui = verify_guest.assess(proof)
                    headless = verify_guest.assess_service(proof, headless=True)
                    result, other = (ui, headless) if desktop else (headless, ui)
                    self.assertEqual(result["result"], expected)
                    self.assertEqual(other["result"], "FAIL")
                    self.assertIsNotNone(verify_guest.verify_payload(proof, pkg))
                    self.assertEqual("unit_counts" in result, skipped is not None)
                    if skipped is None:
                        self.assertEqual(verify_guest.assess(proof, require_units=True)["result"], "FAIL")
                    else:
                        counts = result["unit_counts"]
                        self.assertEqual(counts["successful"] + counts["skip_count"], counts["planned"])
                        self.assertEqual(counts["skip_count"], int(skipped))

    def test_pre_inventory_headless_evidence_retains_its_original_scope(self):
        proof, package = complete_fixture(False)
        for key in ("entry", "payload", "core_result", "unit_summary"):
            del proof[key]
        del proof["artifacts"]["guest_payload.py"]
        del proof["offline_service"]["checks"]["fresh_library_launch_policy"]
        proof["guest"]["checks"] = dict.fromkeys(verify_guest.HEADLESS_CHECKS, True)
        result = verify_guest.assess_service(proof, headless=True)
        self.assertEqual(result["result"], "PASS")
        self.assertEqual(result["core"]["required_checks"], 13)
        self.assertEqual(result["strict_gui_result"], "FAIL")
        self.assertIsNone(verify_guest.verify_payload(proof, package))

    def test_helper_uses_only_the_adjacent_file_under_isolated_python(self):
        # No git, stage_inputs, __main__ or worker entry point is called.
        before = list(sys.path)
        with (patch.dict(sys.modules, {"guest_tests": None, "acceptance.guest_tests": None}),
              patch.object(windows_sandbox, "__package__", None),
              patch.object(subprocess, "Popen", side_effect=AssertionError("Unexpected launch"))):
            helper = windows_sandbox.unit_helper()
            self.assertEqual(Path(helper.__file__), windows_sandbox.HERE / "guest_tests.py")
            self.assertEqual(helper.GIT_TEST, verify_guest.GIT_CASE)
            self.assertEqual({"test_" + n for n in helper.MODULES}, verify_guest.WINDOWS_CASES.keys())
            self.assertEqual({"test_" + n for n in helper.ARCHIVE_MODULES}, verify_guest.ARCHIVE_MODULES)
            self.assertEqual(windows_sandbox.unit_summary(unit_fixture(True), "a"*64)["result"],
                             "PASS_WITH_SKIPS")
            self.assertEqual(sys.path, before)

    def test_input_failure_writes_nothing_and_post_guard_failures_are_bound(self):
        with (patch.object(guest_payload, "arguments", side_effect=ValueError("private-fixture")),
              patch.object(Path, "open") as opened):
            self.assertEqual(guest_payload.main(), 2)
            opened.assert_not_called()
        self.assertEqual(guest_payload.FAILURE_CODES, verify_guest.PAYLOAD_ERRORS)
        for desktop, phase in ((True, "installed"), (False, "reinstalled"), (True, "portable")):
            proof, package = case(desktop)
            nonce = proof["guest"]["nonce_sha256"]
            proof["guest"]["checks"].update({"hash_portable.zip": True, "payload-" + phase: False})
            for error, code in ((guest_payload.Invalid("tree_changed"), "tree_changed"),
                                (guest_payload.Invalid("private-fixture"), "verification_incomplete"),
                                (OSError("private-fixture"), "verification_incomplete")):
                sink = StringIO()
                target = MagicMock()
                target.open.return_value = nullcontext(sink)
                args = (Path("fixture"), phase, target, proof["artifacts"], nonce)
                with (patch.object(guest_payload, "arguments", return_value=args),
                      patch.object(guest_payload, "portable_reference", side_effect=error)):
                    self.assertEqual(guest_payload.main(), 1)
                target.open.assert_called_once_with("x", encoding="ascii")
                self.assertNotIn("private-fixture", sink.getvalue())
                item = proof["payload"][phase] = json.loads(sink.getvalue())
                self.assertNotIn("tree_digest", item)
                self.assertNotIn("portable_sha256", item)
                self.assertEqual(verify_guest.payload_failures(proof), {phase: code})
                self.assertIsNone(verify_guest.verify_payload(proof, package))
                for key in item:
                    changed = deepcopy(proof)
                    changed["payload"][phase][key] = "private-fixture"
                    self.assertEqual(verify_guest.payload_failures(changed), {})
                for key in ("runtime_" + phase, "hash_guest_payload.py", "hash_portable.zip"):
                    changed = deepcopy(proof)
                    changed["guest"]["checks"][key] = False
                    self.assertEqual(verify_guest.payload_failures(changed), {})

    def test_controller_accepts_bound_failure_and_rejects_conflicting_receipts(self):
        marker = "1" * 32
        nonce = ready_fixture()["nonce_sha256"]
        row = {"nonce_sha256": nonce, "result": "FAIL", "error": "tree_changed"}
        path = MagicMock()
        path.is_symlink.return_value = False
        path.is_file.return_value = True
        path.stat.return_value.st_nlink = 1
        for raw, expected in ((json.dumps(row), row), ('{"error":"tree_changed"}', None),
                              (json.dumps(row)[:-1] + ',"result":"PASS"}', None),
                              (json.dumps(row).replace(nonce, "0" * 64), None),
                              (json.dumps(row) + " " * 65536, None)):
            path.open.return_value = BytesIO(raw.encode())
            self.assertEqual(windows_sandbox.read_receipt(path, marker), expected)
        path.stat.side_effect = FileNotFoundError("disappeared")
        self.assertIsNone(windows_sandbox.read_receipt(path, marker))

    def test_no_units_means_no_counts_or_unit_artifacts(self):
        summary = windows_sandbox.unit_summary(None, None)
        proof = dict(result="PASS", units_requested=False, unit_summary=summary, core_result="PASS")
        self.assertTrue(verify_guest.host_completed(proof))
        self.assertTrue(verify_guest.host_completed({"result": "PASS"}))  # Legacy no summary.
        self.assertTrue(verify_guest.host_completed({"result": "PASS", "units_requested": False}))
        for change in ({"units_requested": 0}, {"units_requested": True}, {"unit_summary": None},
                       {"core_result": "FAIL"}, {"unit_suite": None}, {"artifacts": {"unit.zip": "a"*64}},
                       {"guest": {"checks": {"unit_suite": True}}}, {"guest": {"details": {"unit_exit": 0}}},
                       {"unit_summary": dict(summary, result="PASS")}, {"unit_summary": dict(summary, passed=0)},
                       {"unit_summary": dict(summary, extra=None)}, {"unit_summary": {"result": "NOT_REQUESTED"}},
                       {"result": "PASS_WITH_SKIPS"}):
            with self.subTest(change=change):
                self.assertFalse(verify_guest.host_completed(dict(proof, **change)))
        for key in ("unit_summary", "core_result", "units_requested"):
            self.assertFalse(verify_guest.host_completed({k: v for k, v in proof.items() if k != key}))
        self.assertEqual(verify_guest.core_checks({}), verify_guest.CORE_CHECKS)
        self.assertEqual(verify_guest.core_checks(proof), windows_sandbox.CORE_CHECKS)

    def test_existing_login_binding_is_required_without_package_comparison(self):
        proof, _ = case(True)
        proof.update(result="PASS", units_requested=False, core_result="PASS",
                     unit_summary=windows_sandbox.unit_summary(None, None))
        self.assertTrue(verify_guest.assess(proof)["checks"]["host_report_completed"])
        for change in ({"ready": None}, {"ready": dict(proof["ready"], nonce_sha256="f"*64)},
                       {"ready": dict(proof["ready"], result="PASS")},
                       {"ready": dict(proof["ready"], stage="finished")},
                       {"entry": "logon"}, {"session": "guest-local-system"}):
            self.assertFalse(verify_guest.assess(dict(proof, **change))["checks"]["host_report_completed"])
        del proof["entry"]
        self.assertFalse(verify_guest.host_completed(proof))
        del proof["ready"]
        proof["entry"] = "logon"
        self.assertTrue(verify_guest.host_completed(proof))

    def test_missing_or_altered_file_receipts_are_never_accepted(self):
        for desktop in (False, True):
            proof, pkg = case(desktop)
            valid = verify_guest.verify_payload(proof, pkg)
            self.assertEqual(valid["files"], 151)
            self.assertEqual(valid["phases"], list(proof["payload"]))
            for phase, record in proof["payload"].items():
                for field in record:
                    with self.subTest(phase=phase, field=field, desktop=desktop):
                        changed = deepcopy(proof)
                        del changed["payload"][phase][field]
                        self.assertIsNone(verify_guest.verify_payload(changed, pkg))
                        changed["payload"][phase][field] = "8" * 64
                        if desktop and phase == "installed" and field == "uninstaller_sha256":
                            # A single install has no second uninstaller to compare.
                            continue
                        self.assertIsNone(verify_guest.verify_payload(changed, pkg))

    def test_scope_and_package_mismatch(self):
        proof, pkg = case(True)
        for key in ("files", "portable_members", "result", "version", "tree_digest", "desktop_sha256",
                    "installer_sha256", "portable_sha256", "service_smoke"):
            self.assertIsNone(verify_guest.verify_payload(proof, {**pkg, key: None}), key)
        for key in ("session", "entry", "artifacts", "ready", "payload", "offline_service"):
            self.assertIsNone(verify_guest.verify_payload({**proof, key: {}}, pkg), key)
        proof["ready"]["nonce_sha256"] = "0" * 64
        self.assertIsNone(verify_guest.verify_payload(proof, pkg))

    def test_readiness_is_required_before_dispatch(self):
        proof = {}
        with (patch.object(windows_sandbox, "is_running", return_value=True),
              patch.object(windows_sandbox, "command", return_value="") as probe,
              patch.object(windows_sandbox, "read_receipt", side_effect=[None, None, ready_fixture()]),
              patch.object(windows_sandbox.time, "sleep"),
              patch.object(windows_sandbox.subprocess, "Popen") as client):
            windows_sandbox.existing_login("case", "1" * 32, Path("fixture"), None, proof)
        self.assertEqual(proof["ready"], ready_fixture())
        self.assertEqual(proof["login_probes"], [{"status": "zero", "exit_code": 0}] * 2)
        self.assertEqual(probe.call_count, 2)
        self.assertTrue(all(c.args[-1].endswith("-ProbeDesktop") for c in probe.call_args_list))
        client.assert_called_once()
        command = client.call_args.args[0]
        self.assertEqual(command[1:7], ["exec", "--id", "case", "--run-as", "ExistingLogin", "--command"])
        self.assertNotIn("-ProbeDesktop", command[7])
        with (patch.object(windows_sandbox, "is_running", return_value=True),
              patch.object(windows_sandbox, "command", return_value=""),
              patch.object(windows_sandbox, "read_receipt", return_value=None),
              patch.object(windows_sandbox.time, "sleep"),
              patch.object(windows_sandbox.subprocess, "Popen") as client):
            with self.assertRaises(RuntimeError):
                windows_sandbox.existing_login("case", "1" * 32, Path("fixture"), None, {})
            client.assert_not_called()

    def test_unavailable_guest_never_dispatches_and_inputs_are_read_only(self):
        with (patch.object(windows_sandbox, "is_running", return_value=False),
              patch.object(windows_sandbox, "command") as invoke):
            with self.assertRaises(RuntimeError):
                windows_sandbox.existing_login("case", "1" * 32, Path("fixture"), None, {})
            invoke.assert_not_called()
        config = ElementTree.fromstring(windows_sandbox.configuration("input", "output", "1" * 32))
        for name in ("Networking", "AudioInput", "VideoInput", "ClipboardRedirection", "VGpu"):
            self.assertEqual(config.findtext(name), "Disable")
        self.assertEqual([(p.findtext("HostFolder"), p.findtext("ReadOnly"))
                          for p in config.findall("MappedFolders/MappedFolder")],
                         [("input", "true"), ("output", "false")])

    def test_delayed_first_ready_survives_dispatch_failure_without_raw_host_data(self):
        proof = {}
        private = "sensitive-fixture"
        ready = dict(ready_fixture(), extra=private)
        with (patch.object(windows_sandbox, "is_running", return_value=True),
              patch.object(windows_sandbox, "command", side_effect=subprocess.TimeoutExpired(private, 8)) as probe,
              patch.object(windows_sandbox, "read_receipt", side_effect=[None, ready]) as reads,
              patch.object(windows_sandbox.time, "sleep"),
              patch.object(windows_sandbox.subprocess, "Popen", side_effect=PermissionError(private)) as launch):
            with self.assertRaisesRegex(windows_sandbox.SandboxFailure, "^dispatch_failed$"):
                windows_sandbox.existing_login(private, "1" * 32, Path("fixture"), None, proof)
        probe.assert_called_once()
        launch.assert_called_once()
        self.assertEqual(reads.call_count, 2)
        self.assertEqual(proof, {"ready": ready_fixture(), "login_probes": [{"status": "timeout"}],
                                 "worker_status": {"status": "permission_denied"}})
        self.assertNotIn(private, json.dumps(proof))

    def test_wrong_receipt_and_cli_failures_cannot_start_setup(self):
        proof = {}
        private = "sensitive-fixture"
        failures = [windows_sandbox.CommandExit(13), subprocess.CalledProcessError(17, private),
                    FileNotFoundError(private), PermissionError(private), OSError(private), RuntimeError(private)]
        with (patch.object(windows_sandbox, "is_running", return_value=True),
              patch.object(windows_sandbox, "command", side_effect=failures * 2),
              patch.object(windows_sandbox, "read_receipt", return_value=dict(ready_fixture(), nonce_sha256="0"*64)),
              patch.object(windows_sandbox.time, "sleep"),
              patch.object(windows_sandbox.subprocess, "Popen") as launch):
            with self.assertRaisesRegex(windows_sandbox.SandboxFailure, "^no_verified_desktop$"):
                windows_sandbox.existing_login(private, "1" * 32, Path("fixture"), None, proof)
        launch.assert_not_called()
        self.assertNotIn("ready", proof)
        self.assertNotIn(private, json.dumps(proof))
        self.assertEqual(proof["login_probes"], [
            {"status": "nonzero", "exit_code": 13}, {"status": "nonzero", "exit_code": 17},
            {"status": "not_found"}, {"status": "permission_denied"},
            {"status": "os_error"}, {"status": "runtime_error"}] * 2)

    def test_skip_mismatch_cannot_upgrade_guest_or_host_verdict(self):
        unit = unit_fixture(skipped=True)
        summary = windows_sandbox.unit_summary(unit, "a" * 64)
        proof = dict(result="PASS_WITH_SKIPS", units_requested=True, unit_suite=unit,
                     core_result="PASS", unit_summary=summary)
        self.assertTrue(verify_guest.host_completed(proof))
        for wrong in ({"result": "PASS"}, {"core_result": "FAIL"},
                      {"unit_summary": {**summary, "passed": 8}},
                      {"unit_summary": {**summary, "skips": True}},
                      {"unit_summary": {**summary, "result": "PASS"}},
                      {"unit_suite": {**unit, "skipped": []}},
                      {"error": "incomplete"}):
            self.assertFalse(verify_guest.host_completed({**proof, **wrong}))
        self.assertFalse(verify_guest.host_completed({"result": "PASS_WITH_SKIPS"}))

    def test_guest_diagnostics_use_boolean_fields_only(self):
        from acceptance.guest_tests import PORTABLE_FIELDS
        safe = dict.fromkeys(PORTABLE_FIELDS, None)
        safe["elevated"] = True
        self.assertEqual(verify_guest.ownership_flags({"portable_diagnostics": safe}), safe)
        for invalid in ({"extra": False}, {"elevated": 1}, {"elevated": "other"}):
            self.assertIsNone(verify_guest.ownership_flags({"portable_diagnostics": {**safe, **invalid}}))

    def test_unit_counts_and_integrity(self):
        digest = "a" * 64
        status = windows_sandbox.unit_summary
        self.assertEqual(status(None, None)["result"], "NOT_REQUESTED")
        self.assertEqual(status(None, digest)["result"], "INCOMPLETE")
        self.assertIsNone(status(unit_fixture(), "b" * 64)["passed"])
        self.assertEqual(status(unit_fixture(), digest)["result"], "PASS")
        self.assertEqual(status(unit_fixture(True), digest),
                         {"result": "PASS_WITH_SKIPS", "planned": 8, "tests_run": 8, "passed": 7,
                          "skips": 1, "errors": 0, "failures": 0})
        bad = dict(unit_fixture(True), error_count=3, successful=4, passed=False, result="FAIL")
        self.assertEqual(status(bad, digest),
                         {"result": "FAIL", "planned": 8, "tests_run": 8, "passed": 4,
                          "skips": 1, "errors": 3, "failures": 0})
        for change in ({"planned": True}, {"successful": 8}, {"result": "PASS"}, {"skip_count": 0},
                       {"skipped": ["other"]}, {"worker_exit": False}, {"checks": {}}, {"errors": [{}]},
                       {"full_pass": True}, {"skipped": []}, {"tests_run": 0}, {"failure_count": -1}):
            with self.subTest(change=change):
                self.assertEqual(status(dict(unit_fixture(True), **change), digest)["result"], "INCOMPLETE")

    def test_core_and_whole_run_distinguish_skips_and_failures(self):
        core = {"schema": "agent-blackbox.guest.v1", "passed": True, "result": "PASS",
                "checks": dict.fromkeys(verify_guest.CORE_CHECKS | {"fresh_library_launch_policy"}, True)}
        for requested, units, expected in (
                (False, None, "PASS"), (True, None, "FAIL"), (True, unit_fixture(), "PASS"),
                (True, unit_fixture(True), "PASS_WITH_SKIPS"), (True, dict(unit_fixture(), error_count=3), "FAIL")):
            proof = {"units_requested": requested, "artifacts": {"unit.zip": "a" * 64}}
            with patch.object(windows_sandbox, "read_receipt", side_effect=[core, units]):
                windows_sandbox.collect_subreports(proof, Path("fixture"), "nonce")
            self.assertEqual(proof["core_result"], "PASS")
            self.assertEqual(windows_sandbox.overall_result(proof, True), expected)
            self.assertEqual(windows_sandbox.overall_result(proof, False), "FAIL")
        for partial in (None, dict(core, passed=False), dict(core, checks={"fresh_library_launch_policy": True})):
            proof = {"units_requested": False}
            with patch.object(windows_sandbox, "read_receipt", return_value=partial):
                windows_sandbox.collect_subreports(proof, Path("fixture"), "nonce")
            self.assertNotEqual(proof["core_result"], "PASS")
            self.assertEqual(windows_sandbox.overall_result(proof, True), "FAIL")

    def test_controller_waits_for_guest_after_zero_host_exit(self):
        # No actual subprocess, filesystem write, host identity or guest in this scenario.
        controller = windows_sandbox
        work, client, output = MagicMock(), MagicMock(), StringIO()
        client.poll.return_value = 0
        hashes = {"binary": "b", "portable.zip": "p", "unit.zip": "a" * 64}
        guest = {"result": "PASS", "stage": "finished", "checks": {
            "offline_at_start": True, "offline_at_end": True, "offline_core": True, "unit_suite": True}}
        core = {"schema": "agent-blackbox.guest.v1", "passed": True, "result": "PASS",
                "checks": dict.fromkeys(controller.CORE_CHECKS, True)}
        receipts = {"ready.json": [ready_fixture()], "state.json": [None, {"stage": "finished"}],
                    "result.json": [None, guest], "offline.json": [core], "unit.json": [unit_fixture(True)]}
        for phase in ("installed", "portable"):
            receipts[f"payload-{phase}.json"] = [{"phase": phase, "result": "PASS",
                                                  "portable_sha256": "p", "desktop_sha256": "b"}]

        def read(path, nonce):
            return receipts[path.name].pop(0)

        with (patch.object(controller, "stage", return_value=(Path("in"), Path("out"), hashes)),
              patch.object(controller.uuid, "uuid4", side_effect=[SimpleNamespace(hex="1"*32), "case"]),
              patch.object(controller, "is_running", side_effect=[False, True, True, True, False]),
              patch.object(controller, "command", side_effect=['{"Id":"case"}', "", ""]),
              patch.object(controller, "read_receipt", side_effect=read),
              patch.object(controller.time, "sleep") as wait,
              patch.object(subprocess, "Popen", return_value=client),
              patch.object(subprocess, "STARTUPINFO", return_value=SimpleNamespace(dwFlags=0), create=True),
              patch.object(subprocess, "STARTF_USESHOWWINDOW", 1, create=True),
              patch.object(subprocess, "SW_HIDE", 0, create=True), redirect_stdout(output)):
            self.assertEqual(controller.exercise(work, 30, include_units=True, active_desktop=True), 1)
        proof = json.loads(work.__truediv__.return_value.write_text.call_args.args[0])
        wait.assert_called_once_with(1)
        self.assertTrue(proof["stopped"])
        self.assertEqual(proof["ready"], ready_fixture())
        self.assertEqual(proof["connect_status"], {"status": "zero", "exit_code": 0})
        self.assertEqual(proof["worker_status"], {"status": "zero", "exit_code": 0})
        self.assertEqual(proof["result"], "PASS_WITH_SKIPS")
        self.assertIn('"passed": 7', output.getvalue())
        self.assertIn('"skips": 1', output.getvalue())


if __name__ == "__main__":
    unittest.main()
