"""In-memory receipt tests. No software launches or files from real runs."""
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
import hashlib
import io
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from acceptance import verify_first_use as verifier


def example():
    package = {
        "result": "PASS", "service_smoke": "passed", "source": "git-index", "version": "0.1.0",
        "desktop_sha256": "1" * 64, "tree_digest": "2" * 64, "installer_sha256": "a" * 64,
        "portable_sha256": "b" * 64, "unpacked_bytes": 100000, "installer_bytes": 60000,
        "portable_bytes": 80000, "files": 121, "portable_members": 123, "python_sources": 30,
        "asar_members": 10,
    }
    steps = [
        "first_use_three_actions_saved",
        "first_use_both_saved_files_browsed",
        "first_use_loss_and_hours_autosaved",
        "first_use_confirmed_only_one_creation",
        "first_use_menu_restored_hours_preserved_and_backed_up",
        "first_use_local_text_export_without_launch",
        "first_use_reopened_original_loss_backup_and_restore",
        "first_use_export_stayed_out_of_new_handoff",
        "first_use_reopened_only_test_project_and_zero_runs",
    ]
    trial = {
        "format": "agent-blackbox.first-use.v1", "status": "PASS", "stage": "complete",
        "checks": ["fresh_extraction_and_binary", "first_portable_paths", *steps[:6],
                   "first_clean_quit_and_stored_databases", "reopen_portable_paths", *steps[6:],
                   "reopen_clean_quit_and_stored_databases"],
        "substitutions": ["native folder selection", "native Markdown selection"],
        "provider_launch_requested": False, "inventory_checks": 3, "quit_count": 2,
        "inventory_files": 122, "binary_sha256": "1" * 64, "tree_digest": "2" * 64,
        "elapsed_ms": 21500,
        "first_use": {
            "automated": True, "chinese_ui": True, "primary_actions": 3, "checks": steps,
            "first_save_ms": 850, "initial_files": 2, "autosave_ms": 1650,
            "reviewed_files": 1, "restore_ms": 3500, "folder_picks": 1,
            "markdown_picks": 1, "handoff_ms": 650, "welcome_to_export_ms": 5400,
            "reopened_versions": 4,
        },
    }
    return package, trial


def payload(item):
    return json.dumps(item).encode()


class FirstUseReceipt(unittest.TestCase):
    def setUp(self):
        self.package, self.trial = example()
        self.stats = self.trial["first_use"]

    def reject(self, source, changes):
        for key, values in changes.items():
            for value in values:
                with self.subTest(field=key, value=value):
                    with patch.dict(source, {key: value}):
                        with self.assertRaises(verifier.Invalid):
                            verifier.verify(self.package, self.trial)

    def invoke(self, pkg, trial, args=None, error=None):
        # All arguments are synthetic. Even invalid cases must print one JSON
        # object without leaking paths, unchecked values or exception detail.
        if args is None:
            args = ["--package-report", "PRIVATE-pkg.json", "PRIVATE-trial.json"]
        out, err = io.StringIO(), io.StringIO()
        with patch.object(verifier, "read", side_effect=error or [pkg, trial]), \
                redirect_stdout(out), redirect_stderr(err):
            code = verifier.main(args)
        self.assertFalse(err.getvalue())
        self.assertNotIn("PRIVATE", out.getvalue())
        result = json.loads(out.getvalue())
        self.assertIn(code, (0, 1))
        self.assertEqual(result["result"], "PASS" if code == 0 else "FAIL")
        return result

    def test_cli_with_matching_receipts(self):
        pkg = b"\xef\xbb\xbf" + payload(self.package)
        trial = payload(self.trial)
        out = self.invoke(pkg, trial)
        self.assertEqual(out["result"], "PASS")
        self.assertEqual(out["checks"], 14)
        self.assertIs(out["provider_launch_requested"], False)
        self.assertIs(out["executable_and_tree_match"], True)
        self.assertEqual(out["inventory_checks"], 3)
        self.assertEqual(out["first_use"]["reopened_versions"], 4)
        self.assertEqual(out["receipt_sha256"], {
            "package_report": hashlib.sha256(pkg).hexdigest(),
            "first_use": hashlib.sha256(trial).hexdigest(),
        })
        self.assertTrue(out["scope"] and out["limits"])

    def test_every_field_required_and_no_foreign_fields(self):
        for obj in (self.package, self.trial, self.stats):
            for key in list(obj):
                with self.subTest(missing=key), patch.dict(obj):
                    obj.pop(key)
                    with self.assertRaises(verifier.Invalid):
                        verifier.verify(self.package, self.trial)
            self.reject(obj, {"unexpected": [True]})

    def test_release_mismatch(self):
        self.reject(self.package, {
            "result": ["FAIL"], "service_smoke": ["skipped"], "version": ["0.1.1", 1],
            "source": ["working-copy"], "desktop_sha256": ["7" * 64], "tree_digest": ["7" * 64],
            "files": [True, 120], "portable_members": [122, 124],
            "installer_bytes": [None, 0], "unpacked_bytes": [True, -1], "portable_bytes": [0],
            "python_sources": [0], "asar_members": [1.5],
        })
        self.reject(self.trial, {
            "binary_sha256": ["0" * 64], "tree_digest": ["9" * 64],
            "inventory_files": [121, 123, 122.0], "inventory_checks": [2, 4, 3.0],
            "format": ["agent-blackbox.first-use.v2", "agent-blackbox.portable-desktop.v1"],
        })
        self.reject(self.package, {key: [None, "A" * 64, "0" * 63, "1" * 64 + "\n"]
                                   for key in ("desktop_sha256", "tree_digest",
                                               "portable_sha256", "installer_sha256")})

    def test_summary_build_must_be_explicit_and_pinned(self):
        args = ["--version", "0.1.3", "--package-report", "PRIVATE-pkg.json", "PRIVATE-trial.json"]
        relabelled = dict(self.package, version="0.1.3")
        rejected = self.invoke(payload(relabelled), payload(self.trial), args)
        self.assertEqual(rejected["reason"], "unrecognized_build")
        package = verifier.SUMMARY_PACKAGE.copy()
        trial = dict(self.trial, binary_sha256=package["desktop_sha256"], tree_digest=package["tree_digest"],
                     inventory_files=package["files"] + 1)
        accepted = self.invoke(payload(package), payload(trial), args)
        self.assertEqual(accepted["result"], "PASS")
        self.assertEqual(self.invoke(payload(package), payload(trial))["result"], "FAIL")
        for key in verifier.PACKAGE_HASHES:
            changed = dict(package, **{key: "8"*64})
            same_pair = dict(trial, binary_sha256=changed["desktop_sha256"], tree_digest=changed["tree_digest"])
            with self.subTest(field=key), self.assertRaisesRegex(verifier.Invalid, "unrecognized_build"):
                verifier.verify(changed, same_pair, version="0.1.3")
        for key in verifier.PACKAGE_COUNTS:
            for bad in (package[key] + 1, float(package[key]), True):
                with self.subTest(field=key, value=bad), self.assertRaises(verifier.Invalid):
                    verifier.verify(dict(package, **{key: bad}), trial, version="0.1.3")
        with self.assertRaisesRegex(verifier.Invalid, "different_build"):
            verifier.verify(package, self.trial, version="0.1.3")
        with self.assertRaisesRegex(verifier.Invalid, "unsupported_version"):
            verifier.verify(dict(package, version="0.1.5"), trial, version="0.1.5")

    def test_move_build_requires_its_own_explicit_version_and_exact_inventory(self):
        args = ["--version", "0.1.4", "--package-report", "PRIVATE-pkg.json", "PRIVATE-trial.json"]
        package = verifier.MOVE_PACKAGE.copy()
        trial = dict(self.trial, binary_sha256=package["desktop_sha256"], tree_digest=package["tree_digest"],
                     inventory_files=package["files"] + 1)
        self.assertEqual(self.invoke(payload(package), payload(trial), args)["result"], "PASS")
        self.assertEqual(self.invoke(payload(package), payload(trial))["result"], "FAIL")
        for version in ("0.1.3", "0.1.4"):
            older = dict(verifier.SUMMARY_PACKAGE, version="0.1.4")
            with self.subTest(version=version), self.assertRaises(verifier.Invalid):
                verifier.verify(older if version == "0.1.4" else package, trial, version=version)
        with self.assertRaisesRegex(verifier.Invalid, "different_build"):
            verifier.verify(package, self.trial, version="0.1.4")
        for field in (*verifier.PACKAGE_HASHES, *verifier.PACKAGE_COUNTS):
            changed = dict(package)
            changed[field] = "9"*64 if field in verifier.PACKAGE_HASHES else changed[field] + 1
            paired = dict(trial, binary_sha256=changed["desktop_sha256"],
                          tree_digest=changed["tree_digest"], inventory_files=changed["files"] + 1)
            with self.subTest(field=field), self.assertRaisesRegex(verifier.Invalid, "unrecognized_build"):
                verifier.verify(changed, paired, version="0.1.4")
        with self.assertRaisesRegex(verifier.Invalid, "check_sequence"):
            verifier.verify(package, dict(trial, checks=trial["checks"][:-1]), version="0.1.4")
        self.invoke(None, None, ["--version", "0.1.5", *args[2:]], AssertionError("unexpected read"))

    def test_check_order_in_both_levels(self):
        for obj in (self.trial, self.stats):
            checks = obj["checks"]
            # Removing, duplicating or swapping any single milestone must fail.
            for i in range(len(checks)):
                swapped = checks.copy()
                swapped[i], swapped[i - 1] = swapped[i - 1], swapped[i]
                self.reject(obj, {"checks": [
                    checks[:i] + checks[i + 1:], checks[:i] + [checks[i]] + checks[i:], swapped,
                ]})
        # Matching inner/outer lists are insufficient if both omit a stage.
        self.stats["checks"].pop()
        self.trial["checks"].pop(-2)
        with self.assertRaises(verifier.Invalid):
            verifier.verify(self.package, self.trial)

    def test_scope_and_exact_counts(self):
        self.reject(self.trial, {
            "provider_launch_requested": [True, 0, "false"], "status": ["FAIL"], "stage": ["reopen"],
            "quit_count": [1, 3, 2.0], "substitutions": [[], self.trial["substitutions"][::-1]],
            "first_use": [None, [], "PRIVATE"],
        })
        self.reject(self.stats, {
            "automated": [False, 1], "chinese_ui": [False, 1],
            "primary_actions": [2, 4, 3.0], "initial_files": [1, 3], "reviewed_files": [True, 0, 2],
            "folder_picks": [True, 0, 2], "markdown_picks": [True, 0, 2], "reopened_versions": [3, 5, 4.0],
        })

    def test_nested_automatic_save_and_five_minute_limit(self):
        self.reject(self.stats, {key: [False, 0, -1, 100.0, "500", None, 2**53] for key in (
            "first_save_ms", "autosave_ms", "restore_ms", "handoff_ms", "welcome_to_export_ms")})
        self.reject(self.stats, {"autosave_ms": [3500, 3600], "restore_ms": [1000, 5000],
                                 "welcome_to_export_ms": [4999, 21500]})
        self.reject(self.trial, {"elapsed_ms": [5400, -1, True, 5401.0]})
        # Autosave is inside restore_ms and must not be added twice.
        self.stats["welcome_to_export_ms"] = 5000
        verifier.verify(self.package, self.trial)
        self.trial["elapsed_ms"] = 325000
        self.stats["welcome_to_export_ms"] = 300000
        verifier.verify(self.package, self.trial)
        self.reject(self.stats, {"welcome_to_export_ms": [300001]})

    def test_duplicate_keys_even_with_escaped_names(self):
        pkg, trial = payload(self.package), payload(self.trial)
        for left, right in (
            (b'{"result":"FAIL",' + pkg[1:], trial),
            (pkg, b'{"stage":"PRIVATE",' + trial[1:]),
            (pkg, trial.replace(b'"folder_picks": 1', b'"\\u0066older_picks": 2,"folder_picks": 1')),
        ):
            self.assertEqual(self.invoke(left, right)["reason"], "duplicate_key")

    def test_unreadable_or_hostile_input(self):
        pkg, trial = payload(self.package), payload(self.trial)
        for raw in (b'', b'not PRIVATE JSON', b'\xff', b'null', b'[]', b"[" * 2000,
                    b'{"n":NaN}', b'{"n":Infinity}', b'{"n":1e999}', b" " * 65537):
            self.assertEqual(self.invoke(pkg, raw)["result"], "FAIL")
            self.assertEqual(self.invoke(raw, trial)["result"], "FAIL")
        contaminated = deepcopy(self.trial)
        contaminated["first_use"]["private_note"] = "PRIVATE"
        self.assertEqual(self.invoke(pkg, payload(contaminated))["result"], "FAIL")
        self.assertEqual(self.invoke(pkg, trial, error=OSError("PRIVATE"))["result"], "FAIL")
        self.assertEqual(self.invoke(trial, pkg)["result"], "FAIL")

    def test_invalid_arguments_do_not_read(self):
        for args in ([], ["--help"], ["PRIVATE.json"], ["--package-report", "a.json"],
                     ["--package-report", "a.json", "a.json"],
                     ["--package-report", "a.json", "--package-report", "b.json", "c.json"]):
            with self.subTest(args=args):
                self.assertEqual(self.invoke(None, None, args, AssertionError("unexpected read"))["result"], "FAIL")
        with patch.object(Path, "lstat", side_effect=AssertionError("unexpected read")):
            for filename in (r"\\server\share\PRIVATE.json", "../PRIVATE.json", "PRIVATE.txt"):
                with self.assertRaises(verifier.Invalid):
                    verifier.read(Path(filename))


if __name__ == "__main__":
    unittest.main()
