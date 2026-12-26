"""Synthetic relaunch receipts only. All receipt I/O is in memory."""
from contextlib import redirect_stdout
from copy import deepcopy
from hashlib import sha256
from importlib import util
from io import BytesIO, StringIO
import json
from pathlib import Path
import unittest
from unittest.mock import MagicMock, patch

from acceptance import verify_relaunch
from acceptance.test_guest_inventory import complete_fixture


MARKER = "sensitive-fixture"
FINGERPRINT = sha256(b"receipt bytes").hexdigest()


def fixture(*, desktop=False, units=None):
    proof, package = complete_fixture(desktop, units)
    script = sha256(b"synthetic helper").hexdigest()
    proof["artifacts"]["guest_relaunch.py"] = script
    proof["guest"]["checks"].update({"hash_guest_relaunch.py": True, "application_isolated": True,
                                     "application_restart": True})
    proof["guest"]["details"].update(application_trial=True, relaunch_exit=0)
    proof["relaunch"] = {
        "schema": "agent-blackbox.relaunch.v1", "stage": "complete", "result": "PASS",
        "nonce_sha256": proof["guest"]["nonce_sha256"],
        "binding": proof.get("history", {}).get("reopen", {}).get("binding", "b" * 64),
        "desktop_sha256": proof["artifacts"]["binary"], "script_sha256": script,
        "versions": [2, 3, 4], "launches": 2, "forced_exits": 1,
        "checks": dict.fromkeys((
            "identity", "offline_start", "artifact", "seeded", "first_open", "first_saved", "parent_interrupted",
            "distinct_relaunch", "interruption_reported", "original_versions_retained", "second_saved",
            "decision_retained", "integrity", "offline_end",
        ), True),
    }
    return proof, package


def review_cli(module, inputs):
    output = StringIO()
    with (patch.object(module.verify_guest, "receipt", side_effect=inputs) as read, redirect_stdout(output)):
        code = module.main(["--package-report", "package.json", "receipt.json"])
    return code, json.loads(output.getvalue()), read


class RelaunchReview(unittest.TestCase):
    def rejected(self, proof, package, digest=FINGERPRINT):
        report = verify_relaunch.assess(proof, package, digest)
        self.assertEqual(report["result"], "FAIL")
        self.assertIn(False, report["checks"].values())
        self.assertEqual(report["counts"], {})
        self.assertNotIn(MARKER, json.dumps(report))

    def test_isolated_loader_and_redacted_cli_summary(self):
        # Exercise the same adjacent-module resolution as python -I without
        # running another interpreter or opening any actual receipt.
        spec = util.spec_from_file_location("isolated_verifier", verify_relaunch.__file__)
        module = util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.assertEqual(Path(module.verify_guest.__file__).resolve(), Path(__file__).with_name("verify_guest.py").resolve())
        proof, package = fixture()
        proof["unrelated"] = package["metadata"] = MARKER
        code, report, read = review_cli(module, [(proof, FINGERPRINT), (package, "e" * 64)])
        self.assertEqual((code, report["result"]), (0, "PASS"))
        self.assertEqual(read.call_args_list[0].args, (Path("receipt.json"), 262144))
        self.assertEqual(read.call_args_list[1].args, (Path("package.json"), 32768))
        self.assertEqual(report["schema"], "agent-blackbox.relaunch-verification.v1")
        self.assertEqual(report["evidence_sha256"], FINGERPRINT)
        self.assertTrue(all(v is True for v in report["checks"].values()))
        self.assertEqual(report["counts"], {"launches": 2, "forced_exits": 1, "versions": [2, 3, 4],
                                            "relaunch_checks": 14})
        self.assertEqual(set(report), {"schema", "result", "evidence_sha256", "checks", "scope", "counts"})
        for hidden in (MARKER, *proof["artifacts"].values(), proof["relaunch"]["binding"],
                       proof["relaunch"]["nonce_sha256"]):
            self.assertNotIn(hidden, json.dumps(report))

    def test_every_record_field_and_step_is_mandatory(self):
        proof, package = fixture()
        for key in proof["relaunch"]:
            with self.subTest(key=key):
                bad = deepcopy(proof)
                del bad["relaunch"][key]
                self.rejected(bad, package)
        for key in proof["relaunch"]["checks"]:
            with self.subTest(key=key):
                bad = deepcopy(proof)
                flags = bad["relaunch"]["checks"]
                del flags[key]
                self.rejected(bad, package)
                for invalid in (False, 1, MARKER, None):
                    flags[key] = invalid
                    self.rejected(bad, package)
        for nested in (False, True):
            bad = deepcopy(proof)
            row = bad["relaunch"]["checks"] if nested else bad["relaunch"]
            row[MARKER] = True
            self.rejected(bad, package)

    def test_counter_types_history_and_digests(self):
        proof, package = fixture()
        for key, wrong in (
            ("schema", "agent-blackbox.relaunch.v2"), ("stage", "opening"), ("result", "FAIL"),
            ("forced_exits", True), ("forced_exits", 1.0), ("forced_exits", 2), ("launches", 2.0),
            ("launches", 1), ("versions", [2, 4]), ("versions", [2, 3, 4.0]), ("versions", [1, 2, 3]),
            ("versions", [2, 3, 3]), ("versions", [2, 3, 4, 5]), ("versions", ["2", 3, 4]),
            ("binding", "a" * 64), ("nonce_sha256", "c" * 64), ("script_sha256", "5" * 64),
            ("desktop_sha256", "0" * 64), ("checks", [True]),
        ):
            with self.subTest(key=key, wrong=wrong):
                bad = deepcopy(proof)
                bad["relaunch"][key] = wrong
                self.rejected(bad, package)
        for key in ("seed", "reopen"):
            for field, invalid in (("versions", 3), ("versions", 2.0), ("binding", "1" * 64),
                                   ("nonce_sha256", "2" * 64), ("verified", 1)):
                bad = deepcopy(proof)
                bad["history"][key][field] = invalid
                self.rejected(bad, package)
        bad = deepcopy(proof)
        for record in bad["history"].values():
            record["versions"] = 3
        self.rejected(bad, package)
        bad["relaunch"]["versions"] = [3, 4, 5]
        self.rejected(bad, package)
        for value in (MARKER, proof["artifacts"]["guest_offline.py"]):
            bad = deepcopy(proof)
            bad["relaunch"]["script_sha256"] = bad["artifacts"]["guest_relaunch.py"] = value
            self.rejected(bad, package)
        self.rejected(proof, package, MARKER)

    def test_no_desktop_unit_or_incomplete_install_credit(self):
        self.rejected(*fixture(desktop=True))
        for skipped in (True, False):
            self.rejected(*fixture(units=skipped))
        proof, package = fixture()
        changes = {
            "session": "guest-desktop", "entry": "logon", "stopped": 1, "network": "Enable",
            "input_read_only": False, "result": "PASS_WITH_SKIPS", "core_result": "FAIL",
            "units_requested": 0, "unit_summary.result": "PASS", "unit_suite": None,
            "artifacts.guest_relaunch.py": "d" * 64, "artifacts.git_fixture": "a" * 64,
            "guest.checks.hash_guest_relaunch.py": 1, "guest.checks.application_restart": False,
            "guest.checks.application_isolated": None,
            "guest.checks.reopened_records": False, "guest.checks.offline_at_end": False,
            "guest.details.application_trial": 1, "guest.details.relaunch_exit": False,
            "guest.details.ui_attempted": True, "guest.details.reinstall_exit": 1,
            "guest.details.session_zero": False, "guest.details.custom_destination": False,
            "offline_service.guest_account": "wdag-interactive", "offline_service.provider_launches_requested": 1,
            "offline_service.checks.restart_and_recover": False, "payload.reinstalled.result": "FAIL",
            "payload.installed.desktop_sha256": "0" * 64, "payload.reinstalled.tree_digest": "3" * 64,
        }
        for field, value in changes.items():
            with self.subTest(field=field):
                bad = deepcopy(proof)
                branch, key = bad, field
                while key not in branch and "." in key:
                    parent, key = key.split(".", 1)
                    branch = branch[parent]
                branch[key] = value
                self.rejected(bad, package)
        for key in ("unit_summary", "artifacts", "guest", "relaunch", "payload", "history", "offline_service"):
            self.rejected({k: v for k, v in proof.items() if k != key}, package)
        for key in ("result", "service_smoke", "installer_sha256", "desktop_sha256", "portable_sha256",
                    "tree_digest", "portable_members", "files"):
            self.rejected(proof, {**package, key: MARKER})
        self.rejected(proof, {**package, "portable_members": 153.0})

    def test_malformed_and_duplicate_receipts_do_not_disclose_inputs(self):
        proof, package = fixture()
        for invalid in (None, [], MARKER, {"guest": []}):
            self.rejected(invalid, package)
            self.rejected(proof, invalid)
        for error in (ValueError(MARKER), FileNotFoundError(MARKER)):
            for reads in ([error], [(proof, FINGERPRINT), error]):
                code, report, _ = review_cli(verify_relaunch, reads)
                self.assertEqual((code, report["result"]), (2, "FAIL"))
                self.assertNotIn(MARKER, json.dumps(report))
        proof["relaunch"]["versions"] = [2, 4]
        code, report, _ = review_cli(verify_relaunch, [(proof, FINGERPRINT), (package, "f" * 64)])
        self.assertEqual((code, report["result"]), (1, "FAIL"))
        path = MagicMock()
        path.drive = ""
        path.is_symlink.return_value = False
        path.is_file.return_value = True
        path.stat.return_value.st_nlink = 1
        for data in (b'{"relaunch":{"launches":2,"launches":2}}', b'{"launches":NaN}', b"x" * 101):
            path.open.return_value = BytesIO(data)
            with self.assertRaises(ValueError):
                verify_relaunch.verify_guest.receipt(path, 100)


if __name__ == "__main__":
    unittest.main()
