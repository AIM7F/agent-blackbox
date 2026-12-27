"""Synthetic consistency checks only. No guest, launcher, private files or network."""
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
import json
import unittest
from unittest.mock import patch

from acceptance import verify_sandbox_move as check


def encode(row):
    return (json.dumps(row, indent=2) + "\n").encode("utf-8")


class SandboxMove(unittest.TestCase):
    def setUp(self):
        self.package = check.first.MOVE_PACKAGE.copy()
        marker = sha256(b"fixture only").hexdigest()
        archive = self.package["portable_sha256"]
        self.exercise = dict(
            format="agent-blackbox.relocated-desktop.v1", status="PASS", stage="complete",
            context="offline-session-zero", session="guest-local-system",
            interactive_user_verified=False, separate_physical_machines_verified=False,
            substitutions=["native folder selection", "native JSON save selection", "native JSON open selection"],
            provider_launch_requested=False, launches=4, quit_count=4, inventory_checks=10,
            checks=check.SEQUENCE[:], offline_start=True, nonce_sha256=marker,
            portable_sha256=archive, inventory_files=152, tree_digest=self.package["tree_digest"],
            binary_sha256=self.package["desktop_sha256"], version="0.1.4",
            sender_versions=4, receiver_versions=1, protected_projects=2, imported_events=1,
            transfer_sha256=sha256(b"synthetic transfer").hexdigest(), offline_end=True, elapsed_ms=29_650,
            **check.TOOLS,
        )
        self.lab = dict(schema="agent-blackbox.relocated-lab.v1", network="Disable", stopped=True,
                        offline_start=True, offline_end=True, session="guest-local-system",
                        nonce_sha256=marker, exit_code=0, started="2026-01-02T01:02:03Z",
                        finished="2026-01-02T01:02:33.0000000+00:00", job_ms=30_000,
                        portable_sha256=archive, **check.TOOLS)

    def inputs(self, *, package=None, exercise=None, **lab_changes):
        package_bytes = encode(self.package if package is None else package)
        trial_bytes = encode(self.exercise if exercise is None else exercise)
        bound = dict(self.lab, package_sha256=sha256(package_bytes).hexdigest(),
                     exercise_sha256=sha256(trial_bytes).hexdigest())
        return package_bytes, encode({**bound, **lab_changes}), trial_bytes

    def test_exact_final_build_and_narrow_scope(self):
        raw = self.inputs()
        result = check.verify(*raw)
        self.assertEqual(result["result"], "PASS")
        self.assertEqual(result["version"], "0.1.4")
        self.assertNotEqual(result["schema"], check.window.SCHEMA)
        self.assertEqual(result["receipt_sha256"]["package_report"], check.window.MOVE_RECEIPT_SHA256)
        self.assertEqual((result["checks"], result["sender_versions"], result["receiver_versions"]), (18, 4, 1))
        self.assertEqual((result["quit_count"], result["inventory_checks"], result["inventory_files"]), (4, 10, 152))
        self.assertEqual((result["job_ms"], result["elapsed_ms"]), (30_000, 29_650))
        self.assertIs(result["driver_and_node_digest_match"], True)
        for field in ("interactive_user_verified", "separate_physical_machines_verified",
                      "provider_launch_requested", "same_name_projects_verified"):
            self.assertIs(result[field], False)
        for field in ("nonce_sha256", "transfer_sha256"):
            self.assertNotIn(self.exercise[field], json.dumps(result))
        with self.assertRaises(check.first.Invalid):
            check.window.verify(*raw, version="0.1.4")
        # Different run markers and transfer digests are expected on fresh runs.
        nonce = sha256(b"other synthetic run").hexdigest()
        other = dict(self.exercise, nonce_sha256=nonce, transfer_sha256=sha256(b"other note").hexdigest())
        self.assertEqual(check.verify(*self.inputs(exercise=other, nonce_sha256=nonce))["result"], "PASS")

    def test_exact_order_and_integer_counts(self):
        sequence = self.exercise["checks"]
        for i, step in enumerate(sequence):
            swapped = sequence.copy()
            swapped[i], swapped[i-1] = swapped[i-1], swapped[i]
            for bad in (swapped, sequence[:i] + sequence[i+1:], [*sequence, step]):
                with self.subTest(step=step), self.assertRaises(check.first.Invalid):
                    check.verify(*self.inputs(exercise=dict(self.exercise, checks=bad)))
        for field in (*check.COUNTS, "inventory_files"):
            for bad in (self.exercise[field]+1, True, float(self.exercise[field]), "1", 0):
                with self.subTest(field=field, value=bad), self.assertRaises(ValueError):
                    check.verify(*self.inputs(exercise=dict(self.exercise, **{field: bad})))

    def test_no_field_omissions_or_extra_fields(self):
        for i, data in enumerate(self.inputs()):
            obj = json.loads(data)
            for key in [*obj, "PRIVATE"]:
                edited = obj.copy()
                if key in obj:
                    del edited[key]
                else:
                    edited[key] = "unexpected"
                with self.subTest(index=i, key=key), self.assertRaises((ValueError, KeyError)):
                    if i == 0:
                        check.verify(*self.inputs(package=edited))
                    elif i == 1:
                        p, _, e = self.inputs()
                        check.verify(p, encode(edited), e)
                    else:
                        check.verify(*self.inputs(exercise=edited))

    def test_rebinding_inputs_does_not_accept_other_binaries_or_tools(self):
        for field in check.first.PACKAGE_HASHES:
            changed = dict(self.package, **{field: "c"*64})
            trial = dict(self.exercise, portable_sha256=changed["portable_sha256"],
                         tree_digest=changed["tree_digest"], binary_sha256=changed["desktop_sha256"])
            with self.subTest(field=field), self.assertRaises(check.first.Invalid):
                check.verify(*self.inputs(package=changed, exercise=trial, portable_sha256=trial["portable_sha256"]))
        for key in check.INPUT_HASHES:
            trial = dict(self.exercise, **{key: "b"*64})
            for exercise in (trial, self.exercise):
                with self.subTest(field=key), self.assertRaises(check.first.Invalid):
                    check.verify(*self.inputs(exercise=exercise, **{key: "b"*64}))
        for marker in ("0"*64, "A"*64, "b"*63, self.exercise["transfer_sha256"], 1):
            with self.subTest(marker=marker), self.assertRaises(check.first.Invalid):
                check.verify(*self.inputs(exercise=dict(self.exercise, nonce_sha256=marker), nonce_sha256=marker))

    def test_job_bounds_scope_and_failure_claims(self):
        for key, value in (("job_ms", 29_649), ("job_ms", 30_001), ("job_ms", True),
                           ("started", "2026-01-02T01:02:03"), ("finished", "2026-01-02T01:02:32.999Z"),
                           ("nonce_sha256", "a"*64), ("network", "Enable"), ("stopped", 1),
                           ("session", "interactive"), ("offline_start", False), ("offline_end", 1),
                           ("exit_code", False), ("exit_code", 1), ("schema", check.window.LAB_SCHEMA)):
            with self.subTest(lab_field=key, value=value), self.assertRaises(ValueError):
                check.verify(*self.inputs(**{key: value}))
        for key, value in (("format", "agent-blackbox.sandbox-window.v1"), ("status", "FAIL"),
                           ("version", "0.1.3"), ("stage", "reopen"), ("context", "interactive"),
                           ("session", "ordinary-user"), ("substitutions", check.PICKERS[::-1]),
                           ("offline_start", 1), ("offline_end", False), ("interactive_user_verified", 0),
                           ("separate_physical_machines_verified", True), ("provider_launch_requested", 0),
                           ("binary_sha256", "b"*64), ("tree_digest", "a"*64), ("transfer_sha256", "0"*64),
                           ("transfer_sha256", "A"*64), ("transfer_sha256", self.exercise["tree_digest"]),
                           ("elapsed_ms", 0), ("elapsed_ms", 30_001), ("elapsed_ms", False)):
            with self.subTest(field=key, value=value), self.assertRaises(ValueError):
                check.verify(*self.inputs(exercise=dict(self.exercise, **{key: value})))

    def test_exact_bytes_duplicate_keys_and_redacted_cli(self):
        p, lab, e = self.inputs()
        for parts in ((p+b" ", lab, e), (p, lab, e+b"\n"), (p, b'{"exit_code":0,'+lab[1:], e),
                      (p, lab, b"\xef\xbb\xbf"+e), (p, lab, e.replace(b"\n", b"\r\n"))):
            with self.assertRaises(check.first.Invalid):
                check.verify(*parts)
        duplicate = b'{"\\u0073tatus":"PASS",' + e[1:]
        adjusted = dict(json.loads(lab), exercise_sha256=sha256(duplicate).hexdigest())
        with self.assertRaisesRegex(check.first.Invalid, "duplicate_key"):
            check.verify(p, encode(adjusted), duplicate)
        argv = ["--package-report", "PRIVATE-package.json", "--lab", "PRIVATE-lab.json", "PRIVATE-move.json"]
        for args, data, status, reads in ((argv, (p, lab, e), 0, 3),
                                          (argv, (p, lab, b"PRIVATE"), 1, 3),
                                          (argv[:-1], (), 1, 0),
                                          (argv[:-1]+[argv[1]], (), 1, 0),
                                          (["--version", "0.1.4", *argv], (), 1, 0)):
            out = StringIO()
            with patch.object(check.first, "read", side_effect=data) as read, redirect_stdout(out):
                self.assertEqual(check.main(args), status)
            self.assertEqual(read.call_count, reads)
            self.assertNotIn("PRIVATE", out.getvalue())
            self.assertEqual(json.loads(out.getvalue())["result"], "PASS" if status == 0 else "FAIL")


if __name__ == "__main__":
    unittest.main()
