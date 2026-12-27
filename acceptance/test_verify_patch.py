"""Read-only regression tests for the fixed 0.1.1 public records."""
from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
import json
import unittest
from unittest.mock import patch

from acceptance import verify_patch as check


class PatchEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows, cls.hashes = check.read_records()

    def test_scope_and_structural_negative_controls(self):
        records = deepcopy(self.rows)
        report = check.verify(records, self.hashes)
        self.assertEqual((report["version"], report["result"], report["receipts"]), ("0.1.1", "PASS", 15))
        self.assertEqual(report["service_checks"], {"source": 21, "packed": 21})
        self.assertEqual(report["guest_tests"], 340)
        self.assertEqual(report["headless_relaunch_versions"], [2, 3, 4])
        self.assertEqual(report["automated_first_use_actions"], 3)
        self.assertEqual(report["automated_projects_reopened"], 2)
        self.assertEqual((report["renderer_suites"], report["renderer_checks"]), (6, 76))
        self.assertEqual(report["synthetic_privacy_formats"], 13)
        self.assertIsNone(report["current_python_matches"])
        self.assertGreaterEqual(check.reject_changes(records, self.hashes), 66)
        self.assertEqual(records, self.rows)

    def test_only_the_fixed_public_files_are_read(self):
        with patch.object(check.prior.verify_soak, "read", wraps=check.prior.verify_soak.read) as read:
            self.assertEqual(check.read_records(), (self.rows, self.hashes))
        paths = [call.args[0] for call in read.call_args_list]
        self.assertEqual(paths, [check.prior.FOLDER / f"windows-patch-{key}.json" for key in check.FIXED])
        for unknown in ("upgrade", "live", "desktop-120"):
            with self.assertRaises(ValueError):
                check.verify({**self.rows, unknown: {}}, {**self.hashes, unknown: "3"*64})

    def test_missing_or_replaced_digests_cannot_rebind_public_data(self):
        for key in check.FIXED:
            with self.subTest(key=key):
                changed = {**self.hashes, key: "a"*64}
                with self.assertRaises(ValueError):
                    check.verify(self.rows, changed)
        # Even a well-formed replacement fingerprint cannot silently substitute
        # a different guest's restart summary or a different test environment.
        for key, field, replacement in (
            ("application-restart", "evidence_sha256", "9"*64),
            ("guest", "evidence_sha256", "e"*64),
            ("ui-selection", "browser", "1.0"),
            ("privacy", "scope", "Synthetic source service. No desktop or provider traffic."),
        ):
            with self.subTest(key=key), self.assertRaises(ValueError):
                rows = deepcopy(self.rows)
                rows[key][field] = replacement
                check.verify(rows, self.hashes)

    def test_cross_build_and_coordinated_substitutions(self):
        for key in ("package", "packed", "guest", "first-use", "multi", "application-restart"):
            old, raw_hash = check.prior.verify_soak.read(check.prior.FOLDER / f"windows-delivery-{key}.json")
            with self.subTest(key=key), self.assertRaises(ValueError):
                check.verify({**self.rows, key: old}, {**self.hashes, key: raw_hash})
        rows = deepcopy(self.rows)
        rows["source"]["source_sha256"] = rows["packed"]["source_sha256"] = "2"*64
        with self.assertRaises(ValueError):
            check.inspect(rows, self.hashes)
        rows = deepcopy(self.rows)
        for key in check.UI:
            rows[key]["ui_sha256"]["index.html"] = "1"*64
        with self.assertRaises(ValueError):
            check.inspect(rows, self.hashes)
        rows = deepcopy(self.rows)
        rows["first-use"]["first_use"]["first_save_ms"] -= 1
        with self.assertRaises(ValueError):
            check.inspect(rows, self.hashes)

    def test_source_check_is_optional_and_cli_redacts_errors(self):
        with patch.object(check.prior, "source_digest", return_value="c"*64) as source:
            check.verify(self.rows, self.hashes)
            source.assert_not_called()
            with self.assertRaises(ValueError):
                check.verify(self.rows, self.hashes, match_source=True)
            source.assert_called_once_with()
            source.return_value = check.SOURCE
            self.assertIs(check.verify(self.rows, self.hashes, match_source=True)["current_python_matches"], True)
        output = StringIO()
        with (patch.object(check, "read_records", side_effect=OSError("private-sample")),
              redirect_stdout(output)):
            self.assertEqual(check.main(["--self-test"]), 1)
        self.assertEqual(json.loads(output.getvalue())["result"], "FAIL")
        self.assertNotIn("private-sample", output.getvalue())


if __name__ == "__main__":
    unittest.main()
