"""In-memory synthetic data. No guest, app, transfer or user files."""
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
import json
import unittest
from unittest.mock import patch

from acceptance import verify_two_guests as check
from acceptance.test_sandbox_move import encode


def digest(raw):
    return sha256(raw).hexdigest()


class TwoGuests(unittest.TestCase):
    def setUp(self):
        self.package = encode(check.first.MOVE_PACKAGE)
        self.rows = []
        self.labs = []
        for i, role in enumerate(("sender", "receiver")):
            tools = dict(portable_sha256=check.first.MOVE_PACKAGE["portable_sha256"],
                         driver_sha256=check.DRIVER_SHA256, node_sha256=check.move.TOOLS["node_sha256"])
            common = dict(nonce_sha256=digest(role.encode()), session="guest-local-system",
                          offline_start=True, offline_end=True, **tools)
            self.rows.append(dict(
                format="agent-blackbox.relocated-role.v1", status="PASS", stage="complete", role=role,
                version="0.1.4", context="offline-session-zero", checks=check.SEQUENCE[role][:],
                substitutions=["native folder selection", ("native JSON save selection", "native JSON open selection")[i]],
                interactive_user_verified=False, separate_physical_machines_verified=False, provider_launch_requested=False,
                inventory_files=152, binary_sha256=check.first.MOVE_PACKAGE["desktop_sha256"],
                tree_digest=check.first.MOVE_PACKAGE["tree_digest"], launches=2, inventory_checks=5, quit_count=2,
                versions=(4, 1)[i], protected_projects=1, imported_events=i, elapsed_ms=11_000,
                project_name_sha256=digest("展厅 演练".encode()), project_ref_sha256=digest((role + "-ref").encode()),
                transfer_project_ref_sha256=digest(b"sender-ref"), transfer_bytes=1511,
                transfer_sha256=digest(b"inert synthetic transfer"), **common))
            self.labs.append(dict(
                schema="agent-blackbox.relocated-role-lab.v1", network="Disable", stopped=True, exit_code=0,
                started=("2026-01-01T00:00:00Z", "2026-01-01T00:00:20.0000003Z")[i],
                finished=("2026-01-01T00:00:20.0000002Z", "2026-01-01T00:00:40.0000003+00:00")[i],
                job_ms=15_000, package_sha256=digest(self.package), **common))

    def inputs(self):
        data = [self.package]
        for lab, row in zip(self.labs, self.rows, strict=True):
            trial = encode(row)
            data.extend((encode(dict(lab, exercise_sha256=digest(trial))), trial))
        return data

    def reject(self):
        with self.assertRaises((ValueError, KeyError)):
            check.verify(*self.inputs())

    def test_pair_scope_and_separate_input_digests(self):
        data = self.inputs()
        report = check.verify(*data)
        self.assertEqual(report["result"], "PASS")
        self.assertEqual(set(report["receipt_sha256"].values()), set(map(digest, data)))
        self.assertEqual(tuple(r["checks"] for r in report["roles"].values()), (11, 10))
        self.assertEqual(report["unverified_notes_imported"], 1)
        self.assertTrue(all(report[k] is False for k in check.move.FALSE_FIELDS))
        for key in ("nonce_sha256", "project_ref_sha256", "transfer_sha256"):
            self.assertNotIn(self.rows[0][key], json.dumps(report))

    def test_independent_guest_markers_order_and_transfer(self):
        for k in ("nonce_sha256", *check.move.INPUT_HASHES):
            other = self.rows[0][k] if k == "nonce_sha256" else digest(b"other")
            with patch.dict(self.rows[1], {k: other}), patch.dict(self.labs[1], {k: other}):
                self.reject()
        for k, v in (("transfer_sha256", digest(b"changed")), ("transfer_bytes", 1512),
                     ("project_ref_sha256", self.rows[0]["project_ref_sha256"]),
                     ("transfer_project_ref_sha256", self.rows[1]["project_ref_sha256"]),
                     ("project_name_sha256", digest(b"other"))):
            with self.subTest(field=k), patch.dict(self.rows[1], {k: v}):
                self.reject()
        for k, v in (("transfer_bytes", 8193), ("transfer_sha256", "0" * 64),
                     ("transfer_sha256", self.rows[0]["nonce_sha256"]), ("project_name_sha256", digest(b"other")),
                     ("transfer_project_ref_sha256", digest(b"unbound"))):
            with patch.dict(self.rows[0], {k: v}), patch.dict(self.rows[1], {k: v}):
                self.reject()
        p, a, x, b, y = self.inputs()
        for args in ((p, b, y, a, x), (p, a, x, a, x), (p, a, y, b, x), (p, a, x, b, y+b" ")):
            with self.assertRaises(ValueError):
                check.verify(*args)

    def test_the_earlier_one_guest_driver_cannot_authorize_the_pair(self):
        prior = check.move.TOOLS["driver_sha256"]
        for record in self.rows + self.labs:
            record["driver_sha256"] = prior
        with patch.object(check, "DRIVER_SHA256", prior):
            self.reject()

    def test_strict_lab_window_and_exercise_boundaries(self):
        for i in (0, 1):
            for k, v in (("schema", check.move.LAB_SCHEMA), ("exit_code", False), ("network", "Enable"),
                         ("session", "interactive"), ("stopped", 1), ("offline_end", False), ("job_ms", 10_999),
                         ("job_ms", 20_001), ("job_ms", True), ("package_sha256", "a"*64), ("extra", "PRIVATE")):
                with self.subTest(lab=i, field=k), patch.dict(self.labs[i], {k: v}):
                    self.reject()
            row = self.rows[i]
            for k, v in (("role", self.rows[1-i]["role"]), ("format", check.move.FORMAT), ("version", "0.1.3"),
                         ("status", "FAIL"), ("stage", "unfinished"), ("provider_launch_requested", 0),
                         ("separate_physical_machines_verified", True), ("interactive_user_verified", True),
                         ("offline_start", 1), ("elapsed_ms", 15_001), ("imported_events", bool(i)),
                         ("protected_projects", True), ("versions", 3), ("inventory_checks", 4), ("launches", 1),
                         ("quit_count", 1), ("inventory_files", 151), ("binary_sha256", "a"*64),
                         ("tree_digest", "b"*64), ("checks", row["checks"][::-1]), ("checks", row["checks"][:-1]),
                         ("substitutions", self.rows[1-i]["substitutions"]), ("extra", "PRIVATE")):
                with self.subTest(trial=i, field=k), patch.dict(row, {k: v}):
                    self.reject()
        with patch.dict(self.labs[1], started="2026-01-01T00:00:20.0000001Z"):
            self.reject()
        self.package += b"\n"
        for lab in self.labs:
            lab["package_sha256"] = digest(self.package)
        self.reject()

    def test_cli_does_not_echo_receipts_paths_or_unknown_fields(self):
        argv = ["--package-report", "PRIVATE-package.json", "--sender", "a.json", "x.json",
                "--receiver", "b.json", "y.json"]
        data = self.inputs()
        duplicate = b'{"\\u0072ole":"receiver",' + data[-1][1:]
        adjusted = encode(dict(self.labs[1], exercise_sha256=digest(duplicate)))
        for args, files, status in ((argv, data, 0), (argv, [*data[:3], adjusted, duplicate], 1),
                                    (argv, [*data[:4], b"PRIVATE"], 1), (argv[:-1], [], 1),
                                    (argv[:-1]+[argv[1]], [], 1)):
            stream = StringIO()
            with patch.object(check.first, "read", side_effect=files) as read, redirect_stdout(stream):
                self.assertEqual(check.main(args), status)
            self.assertEqual(read.call_count, len(files))
            self.assertNotIn("PRIVATE", stream.getvalue())
            self.assertEqual(json.loads(stream.getvalue())["result"], "PASS" if not status else "FAIL")
