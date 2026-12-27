"""Synthetic, in-memory tests only. No desktop, VM, provider or recorded inputs."""
from contextlib import redirect_stdout
from copy import deepcopy
from hashlib import sha256
from io import StringIO
import json
import unittest
from unittest.mock import patch

from acceptance import verify_sandbox_window as check


def encode(row):
    return (json.dumps(row, indent=2) + "\n").encode("utf-8")


class SandboxWindow(unittest.TestCase):
    def setUp(self):
        self.package = check.first.SUMMARY_PACKAGE.copy()
        nonce = sha256(b"synthetic-window").hexdigest()
        self.exercise = dict(
            format="agent-blackbox.sandbox-window.v1", exercise="agent-blackbox.first-use.v1",
            context="offline-session-zero", nonce_sha256=nonce, status="PASS", stage="complete",
            checks=check.first.SEQUENCE[:], inventory_files=self.package["files"] + 1, inventory_checks=3,
            binary_sha256=self.package["desktop_sha256"], tree_digest=self.package["tree_digest"],
            substitutions=["native folder selection", "native Markdown selection"], quit_count=2,
            provider_launch_requested=False, elapsed_ms=30_000,
            first_use=dict(automated=True, chinese_ui=True, checks=[*check.first.FIRST, *check.first.REOPEN],
                           first_save_ms=800, autosave_ms=1000, restore_ms=2400, handoff_ms=500,
                           welcome_to_export_ms=5000, **check.first.COUNTS),
        )
        self.lab = dict(schema="agent-blackbox.window-lab.v1", network="Disable", stopped=True,
                        offline_start=True, offline_end=True, session="guest-local-system",
                        nonce_sha256=nonce, exit_code=0, started="2025-01-01T01:02:03Z",
                        finished="2025-01-01T01:02:33.0000000+00:00")

    def inputs(self, *, package=None, exercise=None, **changes):
        p = encode(self.package if package is None else package)
        e = encode(self.exercise if exercise is None else exercise)
        lab = dict(self.lab, package_sha256=sha256(p).hexdigest(), exercise_sha256=sha256(e).hexdigest())
        return p, encode({**lab, **changes}), e

    def test_session_zero_only_and_same_build(self):
        raw = self.inputs()
        result = check.verify(*raw)
        self.assertEqual((result["result"], result["schema"]), ("PASS", check.SCHEMA))
        self.assertNotEqual(result["schema"], check.first.SCHEMA)
        self.assertIs(result["interactive_user_verified"], False)
        self.assertEqual((result["checks"], result["first_use"]["primary_actions"]), (14, 3))
        self.assertEqual(result["receipt_sha256"]["lab"], sha256(raw[1]).hexdigest())
        self.assertNotIn(self.lab["nonce_sha256"], json.dumps(result))
        with self.assertRaises(check.first.Invalid):
            check.first.verify(self.package, self.exercise, version="0.1.3")
        # Matching future runs of this build need a fresh, mutually bound marker.
        nonce = sha256(b"other-fixture").hexdigest()
        new = dict(self.exercise, nonce_sha256=nonce)
        self.assertEqual(check.verify(*self.inputs(exercise=new, nonce_sha256=nonce))["result"], "PASS")

    def test_lab_arguments_and_time_bounds(self):
        for name, value in (("network", "Enable"), ("stopped", 1), ("offline_start", False),
                            ("offline_end", 1), ("session", "guest-desktop"), ("exit_code", False),
                            ("exit_code", 1), ("schema", "agent-blackbox.window-lab.v2"),
                            ("started", "2025-01-01T01:02:03"), ("started", "2025-01-01T02:02:03+01:00"),
                            ("finished", "2025-01-01T01:02:02Z"), ("finished", "2025-01-01T01:02:32.999Z"),
                            ("extra", "private"), ("nonce_sha256", "a"*64)):
            with self.subTest(name=name, value=value), self.assertRaises(ValueError):
                check.verify(*self.inputs(**{name: value}))
        for value in (True, "A"*64, "a"*63, "0"*64, "a"*64 + "\n"):
            with self.subTest(marker=value), self.assertRaises(ValueError):
                check.verify(*self.inputs(exercise=dict(self.exercise, nonce_sha256=value), nonce_sha256=value))

    def test_014_is_explicit_bound_to_final_package_and_separate_from_013(self):
        package = check.first.MOVE_PACKAGE.copy()
        trial = dict(self.exercise, binary_sha256=package["desktop_sha256"],
                     tree_digest=package["tree_digest"], inventory_files=package["files"] + 1)
        data = self.inputs(package=package, exercise=trial)
        self.assertEqual(sha256(data[0]).hexdigest(), check.MOVE_RECEIPT_SHA256)
        result = check.verify(*data, version="0.1.4")
        self.assertEqual((result["version"], result["result"], result["checks"]), ("0.1.4", "PASS", 14))
        self.assertFalse(result["interactive_user_verified"])
        self.assertEqual(check.verify(*self.inputs(), version="0.1.3")["version"], "0.1.3")
        for pair, version in ((data, "0.1.3"), (self.inputs(), "0.1.4"), (data, "0.1.5"),
                              (self.inputs(package=package), "0.1.4"),
                              (self.inputs(package=package, exercise=dict(trial, checks=[])), "0.1.4")):
            with self.subTest(version=version), self.assertRaises(check.first.Invalid):
                check.verify(*pair, version=version)
        # A matching label and re-hashed lab cannot authorize a different build.
        changed = dict(package, installer_sha256="6"*64)
        with self.assertRaises(check.first.Invalid):
            check.verify(*self.inputs(package=changed, exercise=trial), version="0.1.4")
        argv = ["--package-report", "PRIVATE-pkg.json", "--lab", "PRIVATE-lab.json", "PRIVATE-trial.json"]
        for prefix, expected, reads in (([], 1, 3), (["--version", "0.1.4"], 0, 3),
                                        (["--version", "0.1.5"], 1, 0)):
            out = StringIO()
            with patch.object(check.first, "read", side_effect=data) as read, redirect_stdout(out):
                self.assertEqual(check.main(prefix + argv), expected)
            self.assertEqual(read.call_count, reads)
            self.assertNotIn("PRIVATE", out.getvalue())
            self.assertEqual(json.loads(out.getvalue())["result"], "PASS" if expected == 0 else "FAIL")

    def test_rebound_package_and_exercise_cannot_relax_the_shared_contract(self):
        for field in check.first.PACKAGE_HASHES:
            package = dict(self.package, **{field: "1"*64})
            exercise = dict(self.exercise, tree_digest=package["tree_digest"], binary_sha256=package["desktop_sha256"])
            with self.subTest(field=field), self.assertRaises(ValueError):
                check.verify(*self.inputs(package=package, exercise=exercise))
        for key, value in (("format", "agent-blackbox.first-use.v1"), ("context", "ordinary-user"),
                           ("exercise", "agent-blackbox.multi-project.v1"), ("provider_launch_requested", 0),
                           ("checks", self.exercise["checks"][:-1]), ("binary_sha256", "7"*64),
                           ("tree_digest", "2"*64), ("inventory_checks", True), ("stage", "interrupted"),
                           ("substitutions", []), ("status", "FAIL"), ("quit_count", 1), ("extra", "private"),
                           ("first_use.automated", 1), ("first_use.primary_actions", 4),
                           ("first_use.autosave_ms", 2401), ("first_use.checks", [])):
            altered = deepcopy(self.exercise)
            parent = altered["first_use"] if "." in key else altered
            parent[key.split(".")[-1]] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                check.verify(*self.inputs(exercise=altered))

    def test_file_digests_missing_fields_and_duplicate_keys(self):
        p, lab, e = self.inputs()
        for i, data in enumerate((p, lab, e)):
            for key in json.loads(data):
                changed = json.loads(data)
                del changed[key]
                parts = [p, lab, e]
                parts[i] = encode(changed)
                with self.subTest(i=i, field=key), self.assertRaises((ValueError, KeyError)):
                    check.verify(*parts)
        for args in ((p+b" ", lab, e), (p, lab, e+b"\n"), (p, b'{"exit_code":0,'+lab[1:], e),
                     (p.replace(b"\n", b"\r\n"), lab, e), (p, lab, b"\xef\xbb\xbf"+e)):
            with self.assertRaises(ValueError):
                check.verify(*args)

    def test_cli_strict_order_redaction_and_no_duplicate_inputs(self):
        argv = ["--package-report", "PRIVATE-package.json", "--lab", "PRIVATE-lab.json", "PRIVATE-use.json"]
        for args, expected in ((argv, 0), (argv[:-1], 1), (argv[:-1]+[argv[1]], 1), (argv+["extra"], 1)):
            output = StringIO()
            with patch.object(check.first, "read", side_effect=self.inputs()) as read, redirect_stdout(output):
                self.assertEqual(check.main(args), expected)
            self.assertEqual(read.call_count, 3 if expected == 0 else 0)
            self.assertNotIn("PRIVATE", output.getvalue())
            self.assertEqual(json.loads(output.getvalue())["result"], "PASS" if expected == 0 else "FAIL")


if __name__ == "__main__":
    unittest.main()
