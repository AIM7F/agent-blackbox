"""Offline contract tests only. No packaged services, archives or user libraries.

Run with python -I -B acceptance/test_upgrade_library.py.
"""
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from stat import S_IFREG
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import upgrade_library as upgrade


class UpgradeContracts(unittest.TestCase):
    def setUp(self):
        self.client = self.enterContext(patch.object(upgrade, "Client", side_effect=AssertionError("service")))
        self.enterContext(patch.object(upgrade, "ZipFile", side_effect=AssertionError("archive")))
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("process")))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("network")))

    def test_default_preserves_the_two_original_pins(self):
        args = upgrade.options(["--before", "original.zip", "--after", "audit.zip"])
        self.assertEqual(args.transition, "base-to-audit")
        report = upgrade.receipt_for(args.transition)
        old = self.record("audit-upgrade")
        for field in ("previous_zip", "updated_zip", "previous_source", "updated_source", "schema"):
            self.assertEqual(report[field], old[field])
        self.assertEqual(report["result"], "FAIL")
        self.assertEqual(report["checks"], [])

    @staticmethod
    def record(name):
        folder = HERE.parent / "docs" / "acceptance-results"
        return json.loads((folder / f"windows-{name}.json").read_text(encoding="utf-8"))

    def test_both_intermediate_builds_migrate_to_the_consent_build(self):
        target = self.record("consent-package")
        packed = self.record("consent-packed")
        for previous in ("audit", "patch"):
            transition = previous + "-to-consent"
            report = upgrade.receipt_for(transition)
            self.assertEqual(report["previous_zip"], self.record(previous + "-package")["portable_sha256"])
            self.assertEqual(report["previous_source"], self.record(previous + "-packed")["source_sha256"])
            self.assertEqual(report["updated_zip"], target["portable_sha256"])
            self.assertEqual(report["updated_version"], "0.1.2")
            self.assertEqual(upgrade.TRANSITIONS[transition][1].size, target["portable_bytes"])
            self.assertEqual(report["updated_source"], packed["source_sha256"])

    def test_audited_to_patch_binds_both_versions_archives_and_service_trees(self):
        args = upgrade.options(["--transition", "audit-to-patch", "--before", "a.zip", "--after", "b.zip"])
        report = upgrade.receipt_for(args.transition)
        before, after = upgrade.TRANSITIONS[args.transition]
        for stage, name, expected, build in (("previous", "audit", "0.1.0", before),
                                             ("updated", "patch", "0.1.1", after)):
            package = self.record(name + "-package")
            embedded = self.record(name + "-packed")
            self.assertEqual(package["result"], "PASS")
            self.assertEqual(package["service_smoke"], "passed")
            self.assertEqual(embedded["mode"], "packaged-interpreter")
            self.assertEqual((package["version"], report[stage + "_version"]), (expected, expected))
            self.assertEqual(report[stage + "_zip"], package["portable_sha256"])
            self.assertEqual(build.size, package["portable_bytes"])
            self.assertEqual(report[stage + "_source"], embedded["source_sha256"])
        self.assertNotEqual(before.archive, upgrade.BASE.archive)
        self.assertNotEqual(before.archive, after.archive)
        self.assertNotEqual(before.source, after.source)

    def test_wrong_build_or_credential_output_cannot_pass_the_session_gate(self):
        self.client.side_effect = None
        backend = self.client.return_value
        for version, violations, error in (("0.1.0", 0, "runtime version"), ("0.1.1", 1, "output")):
            backend.call.return_value = dict(version=version, interrupted=False, agents=[], projects=[])
            backend.violations, backend.stderr_lines, backend.forced_cleanup = violations, 0, False
            with self.assertRaisesRegex(AssertionError, error):
                with upgrade.session(None, None, [], "0.1.1"):
                    pass
        self.assertEqual(backend.close.call_count, 2)

    def test_synthetic_hash_mismatch_blocks_output_before_unpacking(self):
        # An in-memory byte stream with the right declared size but the wrong
        # digest. There is no ZIP, file descriptor, or on-disk destination.
        stream = BytesIO(b"untrusted contents")
        stream.fileno = lambda: -1
        archive = Mock(drive="D:")
        archive.resolve.return_value = archive
        info = SimpleNamespace(st_mode=S_IFREG, st_size=upgrade.PATCH.size, st_ino=1, st_dev=2)
        archive.lstat.return_value = info
        archive.open.return_value = stream
        destination = Mock()
        with patch.object(upgrade.os, "fstat", return_value=info), self.assertRaisesRegex(AssertionError, "package hash"):
            upgrade.verified_runtime(archive, upgrade.PATCH, destination)
        destination.mkdir.assert_not_called()
        upgrade.ZipFile.assert_not_called()
        self.client.assert_not_called()

    def test_pause_requires_matching_scope_unchanged_history_and_decision(self):
        paused = dict(id="p", active=False, archived=False, error=None)
        decision = dict(id="note", kind="decision", text="Keep hours")
        versions = [{"id": "newer"}, {"id": "earlier"}]
        app = Mock()
        valid = [paused], versions, [decision]

        def check(projects, history, events):
            app.call.side_effect = [history, events]
            upgrade.verify_pause(app, projects, "p", ["newer", "earlier"], decision)

        check(*valid)
        for inputs in (([paused | {"active": True}], versions, [decision]),
                       ([paused | {"id": "other"}], versions, [decision]),
                       ([paused], versions[::-1], [decision]), ([paused], versions, [])):
            with self.assertRaises(AssertionError):
                check(*inputs)

    def test_no_restore_after_a_stale_preview_or_non_consent_error(self):
        menu = Mock()
        menu.read_bytes.return_value = b"Tea 11"
        digest = sha256(b"Tea 11").hexdigest()
        edit = dict(path="Menu.md", kind="modified", before=digest)
        app = Mock()
        for rows, failure in (([edit | {"before": "0" * 64}], "before"), ([edit], "approval"),
                              ([edit, {"path": "extra.md"}], "selection")):
            app.call.reset_mock()
            app.call.side_effect = [rows, "stale"]
            with self.assertRaisesRegex(AssertionError, failure):
                upgrade.restore_menu(app, "p", "original", b"Tea 11", ["Menu.md"], menu)
            self.assertFalse(any(c.kwargs.get("confirmed") for c in app.call.call_args_list))
        app.call.side_effect = [[edit], "confirmation", dict(restored=1, snapshot={"id": "applied"},
                                                             backup={"id": "copy", "reason": "before-restore"})]
        result = upgrade.restore_menu(app, "p", "original", b"Tea 11", ["Menu.md"], menu)
        self.assertEqual(result, ("copy", "applied"))
        app.call.assert_called_with("restore", project="p", snapshot="original", paths=["Menu.md"],
                                    expected={"Menu.md": digest}, confirmed=True)


if __name__ == "__main__":
    unittest.main()
