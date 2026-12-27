"""Synthetic in-memory controls only. No VM, subprocess, provider, installation or ZIP extraction."""
from __future__ import annotations

from contextlib import redirect_stdout
from copy import deepcopy
from hashlib import sha256
from io import BytesIO, StringIO
import json
from pathlib import Path
import stat
import unittest
from zipfile import ZipFile, ZipInfo

from acceptance import verify_guest_repeats as check


def digest(name):
    return sha256(name.encode()).hexdigest()


def bundle(year=2024, *, rename=None, link=False, replace=None):
    data = {
        "backend.json": json.dumps({f"blackbox/{'a' * i}.py": digest(str(i)) for i in range(1, 33)}),
        "package.json": '{"version":"0.1.2"}',
    }
    data.update(replace or {})
    memory = BytesIO()
    with ZipFile(memory, "w") as archive:
        for name in sorted(check.MEMBERS):
            info = ZipInfo(rename if rename and name == "LICENSE" else name, (year, 2, 1, 0, 0, 0))
            if link and name == "LICENSE":
                info.external_attr = (stat.S_IFLNK | 0o777) << 16
            archive.writestr(info, data.get(name, "synthetic input"))
    return memory.getvalue()


def trial(package, summary, day):
    """Build the shape of a controller result. These do not include a trusted unit archive."""
    def stamp(second):
        return f"2025-01-{day:02}T00:00:{second:02}+00:00"

    key = digest("run-" + str(day))
    hashes = {name: digest(name) for name in check.ARTIFACTS}
    hashes.update({"setup.exe": package["installer_sha256"], "portable.zip": package["portable_sha256"],
                   "binary": package["desktop_sha256"], "guest_tests.py": check.UNIT_HELPER,
                   "git_fixture": check.guest.GIT_MANIFEST, "unit.zip": digest("archive-" + str(day))})
    modules = dict.fromkeys(sorted(check.guest.UNIT_MODULES), 1)
    modules["test_vault"] += 349 - sum(modules.values())
    payload = {}
    checks = dict.fromkeys(check.guest.HEADLESS_CHECKS | {
        "hash_guest_payload.py", "hash_unit.zip", "hash_guest_tests.py", "unit_suite"}, True)
    for phase in ("installed", "reinstalled"):
        checks["payload-" + phase] = checks["runtime_" + phase] = True
        payload[phase] = {
            "schema": "agent-blackbox.guest-payload.v1", "phase": phase, "result": "PASS",
            "nonce_sha256": key, "uninstaller_sha256": check.UNINSTALLER,
            **{n: package[n] for n in ("files", "tree_digest", "desktop_sha256", "portable_sha256")},
        }
    proof = dict(
        started=stamp(0), finished=stamp(10), stopped=True, session="guest-local-system", entry="session-zero",
        input_read_only=True, output="separate new directory", units_requested=True, requested_memory_mb=4096,
        network="Disable", worker_status={"status": "zero", "exit_code": 0}, result="PASS", core_result="PASS",
        stages=check.STAGES[:], artifacts=hashes, payload=payload,
        guest=dict(nonce_sha256=key, checks=checks, result="PASS", stage="finished",
                   details=dict(os_build=1, core_exit=0, unit_exit=0, setup_exit=0, seed_exit=0, reopen_exit=0,
                                uninstall_exit=0, reinstall_exit=0, session_zero=True, custom_destination=True,
                                ui_attempted=False)),
        offline_service=dict(schema="agent-blackbox.guest.v1", nonce_sha256=key, guest_account="system-session0",
                             started_utc=stamp(1), finished_utc=stamp(2), provider_launches_requested=0,
                             sqlite_databases_checked=3, blocks_inflated=7, passed=True, result="PASS",
                             checks=dict.fromkeys(check.guest.CORE_CHECKS | {"fresh_library_launch_policy"}, True)),
        history={phase: dict(phase=phase, nonce_sha256=key, binding=digest("binding" + key), verified=True,
                             versions=2, at=stamp(time)) for phase, time in (("seed", 7), ("reopen", 9))},
        unit_summary=dict(result="PASS", passed=349, tests_run=349, planned=349, failures=0, skips=0, errors=0),
        unit_suite=dict(nonce_sha256=key, unit_sha256=hashes["unit.zip"], account="SYSTEM", python="3.13.15",
                        checks=dict(offline_at_start=True, offline_at_end=True, runtime_and_source=True,
                                    suite_complete=True), worker_exit=0, stage="finished", result="PASS",
                        modules=modules, errors=[], failures=[], skipped=[], seconds=2.25, passed=True,
                        full_pass=True, git_fixture=deepcopy(summary["git_fixture"]),
                        portable_diagnostics=deepcopy(summary["portable_diagnostics"]), **summary["unit_counts"]),
    )
    return proof, digest("receipt-" + key), {}


class GuestRepeats(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base = Path(__file__).absolute().parents[1] / "docs" / "acceptance-results"
        cls.package, cls.baseline = check.verify_soak.read(base / "windows-consent-package.json")
        cls.summary, _ = check.verify_soak.read(base / "windows-consent-guest.json")
        cls.first = trial(cls.package, cls.summary, 1)
        cls.second = trial(cls.package, cls.summary, 2)

    def test_independent_reports_still_need_trusted_archives(self):
        self.assertEqual(self.baseline, check.PACKAGE_SHA)
        self.assertEqual(self.summary["evidence_sha256"], check.PREVIOUS)
        self.assertIsNone(check.check_runs(self.first, self.second, self.package))
        other = deepcopy(self.second)
        other[0]["worker_status"] = {"status": "running"}
        self.assertIsNone(check.check_runs(self.first, other, self.package))
        with self.assertRaises(ValueError):
            check.check_pair(self.first, other, self.package)

    def test_historical_pair_rejects_new_version_modules_and_coverage(self):
        self.assertEqual(len(check.MEMBERS), 52)
        self.assertFalse(check.MEMBERS & {"desktop/display.cjs", "tests/test_relocated_jobs.py",
                                          "tests/test_portable_discovery.py", "tests/test_publish_portability.py",
                                          "tests/test_review_drift.py", "tests/test_restore_ownership.py",
                                          "tests/test_exit_save.py", "tests/test_library_owner.py",
                                          "tests/test_review_targets.py", "tests/test_task_scopes.py"})
        with self.assertRaises(ValueError):
            check.check_runs(self.first, self.second, dict(self.package, version="0.1.4"))
        for field, value in (("windows_suite", dict(check.guest.WINDOWS_SUITE)),
                             ("modules", dict(check.guest.WINDOWS_CASES))):
            other = deepcopy(self.second)
            other[0]["unit_suite"][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                check.check_runs(self.first, other, self.package)

    def test_failures_skips_payload_and_identity_cannot_be_overridden(self):
        for field, value in (
            ("requested_memory_mb", 4096.0), ("requested_memory_mb", 2304), ("result", "FAIL"),
            ("worker_status", {"status": "nonzero", "exit_code": 1}),
            ("worker_status", {"status": "zero", "exit_code": False}),
            ("network", "Enable"), ("stopped", False), ("session", "guest-desktop"),
            ("guest.details.session_zero", False), ("guest.details.unit_exit", True),
            ("guest.checks.offline_at_end", False), ("unit_suite.account", "WDAGUtilityAccount"),
            ("unit_suite.skipped", [check.guest.GIT_CASE]), ("unit_suite.skip_count", 1),
            ("unit_suite.error_count", 1), ("unit_suite.successful", 348), ("unit_summary.passed", 348),
            ("unit_suite.git_fixture.calls.commit", True), ("unit_suite.git_fixture.modified", False),
            ("unit_suite.seconds", float("nan")), ("unit_suite.seconds", 30),
            ("offline_service.checks.watcher_resumed", False), ("unit_suite.unit_sha256", "1"*64),
            ("payload.installed.tree_digest", "5"*64), ("payload.reinstalled.uninstaller_sha256", "1"*64),
            ("unit_suite.portable_diagnostics.elevated", False), ("artifacts.runtime", "2"*64),
            ("history.reopen.versions", 3), ("stages", check.STAGES[::-1]),
            ("started", self.first[0]["started"]), ("started", "2025-01-02T00:00:00"),
        ):
            other = deepcopy(self.second)
            parent = other[0]
            *parents, name = field.split(".")
            for part in parents:
                parent = parent[part]
            parent[name] = value
            with self.subTest(field=field), self.assertRaises(check.INVALID):
                check.check_runs(self.first, other, self.package)

    def test_replay_and_reordered_reports(self):
        for pair in ((self.first, self.first), (self.second, self.first),
                     (self.first, (self.second[0], self.first[1], {})),
                     (self.first, (self.second[0], check.PREVIOUS, {}))):
            with self.assertRaises(ValueError):
                check.check_runs(*pair, self.package)
        duplicate = deepcopy(self.second)
        for phase in ("reopen", "seed"):
            duplicate[0]["history"][phase]["binding"] = self.first[0]["history"][phase]["binding"]
        with self.assertRaises(ValueError):
            check.check_runs(self.first, duplicate, self.package)
        cloned = json.loads(json.dumps(self.second[0]).replace(
            self.second[0]["guest"]["nonce_sha256"], self.first[0]["guest"]["nonce_sha256"]))
        with self.assertRaises(ValueError):
            check.check_runs(self.first, (cloned, self.second[1], {}), self.package)

    def test_stored_zip_timestamps_do_not_hide_content_changes(self):
        first, second = bundle(), bundle(2026)
        self.assertNotEqual(first, second)
        entries = check.inventory(first)
        self.assertEqual(len(entries), 52)
        self.assertEqual(entries, check.inventory(second))
        self.assertNotEqual(entries, check.inventory(bundle(replace={"NOTICE": "changed"})))
        with self.assertRaises(ValueError):
            check.check_bundle(first, sha256(first).hexdigest())  # Same raw hash, untrusted contents.
        with self.assertRaises(ValueError):
            check.check_bundle(first, sha256(second).hexdigest())

    def test_unsafe_archive_layout_and_duplicate_keys(self):
        good = bundle()
        bad = [bundle(link=True), bundle(rename="../file"), bundle(rename="licEnse"),
               bundle(rename="a\\b.txt"), bundle(rename="file:xs"), good[:-1], good + b"extra",
               b"prefix" + good, good.replace(b"LICENSE", b"LIC\x00NSE"),
               good.replace(b"LICENSE", b"LICENSe", 1),
               good.replace(b"tests/test_privacy.py", b"tests/test_service.py"),
               bundle(replace={"package.json": '{"version":"0.1.2","version":"0.1.2"}'}),
               bundle(replace={"backend.json": '{"a":1,"a":2}'})]
        for n, sample in enumerate(bad):
            with self.subTest(index=n), self.assertRaises(check.INVALID):
                check.inventory(sample)
        with self.assertRaises(ValueError):
            check.verify_soak.parse(b'{"result":"FAIL","result":"PASS"}')

    def test_failure_cli_redacts_paths_and_rejects_reused_inputs_before_read(self):
        output = StringIO()
        with redirect_stdout(output):
            result = check.main(["--package-report", "private-fixture.json"] +
                                ["--run", "private-report.json", "private-unit.zip"] * 2)
        self.assertEqual(result, 1)
        self.assertEqual(json.loads(output.getvalue())["result"], "FAIL")
        self.assertNotIn("private", output.getvalue())


if __name__ == "__main__":
    unittest.main()
