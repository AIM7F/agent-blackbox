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
from unittest.mock import MagicMock, Mock, patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import upgrade_library as upgrade
import verify_first_use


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

    def test_summary_transition_binds_the_reviewed_package_and_measured_service(self):
        transition = "consent-to-summary"
        args = upgrade.options(["--transition", transition, "--before", "first.zip", "--after", "second.zip"])
        first, second = upgrade.TRANSITIONS[args.transition]
        self.assertEqual((first, second), (upgrade.CONSENT, upgrade.SUMMARY))
        self.assertEqual((first.version, second.version), ("0.1.2", "0.1.3"))
        self.assertEqual(first.archive, self.record("consent-package")["portable_sha256"])
        self.assertEqual(first.source, self.record("consent-packed")["source_sha256"])
        self.assertEqual(second.archive, verify_first_use.SUMMARY_PACKAGE["portable_sha256"])
        self.assertEqual(second.size, verify_first_use.SUMMARY_PACKAGE["portable_bytes"])
        self.assertEqual(second.source, "39435cf41af52ad6cb6be65e6a773e221fee0b5312d4ef6078bfa8ed43f11d90")
        self.assertNotEqual(first.archive, second.archive)
        self.assertNotEqual(first.source, second.source)
        report = upgrade.receipt_for(transition)
        self.assertEqual((report["result"], report["checks"]), ("FAIL", []))
        self.assertEqual((report["updated_zip"], report["updated_source"]), (second.archive, second.source))
        self.client.assert_not_called()

    def test_move_transition_requires_both_reviewed_archives_and_services(self):
        args = upgrade.options(["--transition", "summary-to-move", "--before", "old.zip", "--after", "new.zip"])
        old, new = upgrade.TRANSITIONS[args.transition]
        self.assertEqual(old, upgrade.SUMMARY)
        self.assertEqual((old.version, old.size, old.archive), ("0.1.3", 169893230,
                         "b3d26ffea36a247cb1e2d99ac7c1e69631a9fc913f060256f071f60fed8d24b5"))
        self.assertEqual(new, upgrade.Build(
            "0.1.4", "4953492bd13fb9296c67820a092711081e3163c9b017b99d1b2f4d906c95f1ac",
            "e89cf1e3767d5e4b70870684721f8d6a311168b89acc9ccb6b1095acdca60ad6", 169920515))
        report = upgrade.receipt_for(args.transition)
        self.assertEqual((report["result"], report["checks"]), ("FAIL", []))
        for stage, build in (("previous", old), ("updated", new)):
            self.assertEqual((report[stage + "_zip"], report[stage + "_source"], report[stage + "_version"]),
                             (build.archive, build.source, build.version))
        self.client.assert_not_called()

    def test_active_or_paused_profile_cannot_silently_change(self):
        profile = Path("Blue")
        row = dict(id="p", agent="codex", profile=str(profile), profile_label="Blue",
                   archived=False, error=None, active=True)
        for active in (True, False):
            expected = row | {"active": active}
            upgrade.verify_bound_project([expected], "p", profile, active=active)
            for change in ({"id": "q"}, {"agent": "gemini"}, {"profile": None}, {"profile_label": "Red"},
                           {"active": not active}, {"archived": True}, {"error": "unknown"}):
                with self.subTest(change=change, active=active), self.assertRaisesRegex(AssertionError, "profile"):
                    upgrade.verify_bound_project([expected | change], "p", profile, active=active)

    def test_recovery_requires_a_reviewed_copy_and_independent_new_history(self):
        def verify(*, refusal="confirmation", replay="rescue_stale", changes=None, content=b"9",
                   project="new", events=None, old_history="last"):
            # Only the child names and bytes visible to the verifier. No real filesystem.
            parent, target, sub, empty = Mock(), MagicMock(), MagicMock(), Mock()
            target.parent = parent
            parent.iterdir.side_effect = [[], [], [target]]
            target.iterdir.return_value = [SimpleNamespace(name=n) for n in ("empty", "Menu.md", "sub")]
            empty.iterdir.return_value = []
            sub.iterdir.return_value = [SimpleNamespace(name="Hours.md")]
            (sub / "Hours.md").read_bytes.return_value = content
            menu = Mock()
            menu.read_bytes.return_value = b"Tea 5"
            children = {"Menu.md": menu, "empty": empty, "sub": sub, "sub/Hours.md": sub / "Hours.md"}
            target.__truediv__.side_effect = children.__getitem__
            plan = dict(destination="output", snapshot="first", files=2, paths=["Menu.md", "sub/Hours.md"],
                        bytes=6, skipped=1, proof="new-proof") | (changes or {})
            app = Mock()
            app.call.side_effect = [
                "root_changed", "root_changed", {"proof": "unused"}, refusal, plan, plan | {"proof": ""}, replay,
                dict(id=project, active=True, session_linked=False, latest=dict(id="copy")), events or [], [],
                dict(after="Tea 5", after_hash=sha256(b"Tea 5").hexdigest()), [{"id": old_history}],
            ]
            with patch.object(upgrade, "Path", return_value=target):
                upgrade.verify_rescue_copy(app, "old", "first", parent, ["last"])
            app.call.assert_any_call("rescue_save", project="old", snapshot="first", proof="unused", reject=True)
            app.call.assert_any_call("rescue_save", project="old", snapshot="first", proof="new-proof", confirmed=True)
            app.call.assert_any_call("history", project="old", saved=True)

        verify()
        for invalid in (dict(refusal="invalid_request"), dict(replay="confirmation"),
                        dict(changes={"skipped": 0}), dict(changes={"paths": ["Menu.md", "OldNote.md"]}),
                        dict(content=b"10"), dict(project="old"), dict(events=[{"id": "foreign"}]),
                        dict(old_history="new")):
            with self.subTest(case=invalid), self.assertRaises(AssertionError):
                verify(**invalid)

    def test_saved_summary_requires_context_and_no_live_access(self):
        packet = {"extensions": {"org.agentblackbox.history": "saved-only"}, "runs": [], "target": None,
                  "project": {"goal": "Cafe revision check"}, "snapshot": {"paths": ["Menu.md"]},
                  "recent_changes": [], "events": [{"kind": "decision", "text": "Keep the revised hours."}]}
        text = "Saved records only. Keep the revised hours."
        note = "协作队列和当前工程目录的实时状态未知"

        def verify(*, live="root_changed", team="root_changed", saved=True, edit=None, markdown=text,
                   local=None, warning=note, history="last"):
            data = dict(packet, **(edit or {}))
            view = dict(packet=data, markdown=markdown, json=json.dumps(data), saved_only=saved)
            inspected = dict(packet=data, markdown=warning, **(local or {}))
            app = Mock()
            app.call.side_effect = [live, team, view, inspected, [{"id": history}]]
            upgrade.verify_saved_summary(app, "key", ["last"])
            app.call.assert_any_call("packet", project="key", saved=True, target=None, language="en")
            self.assertEqual([call.args[0] for call in app.call.call_args_list],
                             ["packet", "team_brief", "packet", "inspect_packet", "history"])

        verify()
        for wrong in (dict(live="paused"), dict(team="invalid_request"), dict(saved=1),
                      dict(edit={"extensions": {}}), dict(edit={"events": []}), dict(edit={"target": "codex"}),
                      dict(edit={"runs": [{"id": "other"}]}), dict(edit={"project": {"goal": "foreign"}}),
                      dict(edit={"snapshot": {"paths": ["Menu.md", "OldNote.md"]}}),
                      dict(markdown="Keep the revised hours."), dict(local={"saved_only": True}),
                      dict(warning=""), dict(history="different")):
            with self.subTest(case=wrong), self.assertRaises(AssertionError):
                verify(**wrong)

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
