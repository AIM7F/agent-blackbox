"""Storage checks in tiny, disposable local fixtures. No VM, accounts, network or product binaries."""
from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from acceptance import windows_sandbox as lab


class GuestInventory(unittest.TestCase):
    own = "d3189bd9-323b-4030-9f67-4c99e9e8cc72"
    other = "b08ec57d-e4d2-421e-8f2c-9825a61ccfc1"

    def test_exact_id_only_even_when_guest_description_contains_it(self):
        foreign = {"Id": self.other, "Description": self.own}
        for entries, running in (([], False), ([foreign], False),
                                 ([foreign, {"Id": self.own.upper()}], True)):
            snapshot = json.dumps({"WindowsSandboxEnvironments": entries})
            with patch.object(lab, "command", return_value=snapshot):
                self.assertIs(lab.is_running(self.own), running)

    def test_invalid_inventory_is_never_a_stop_receipt(self):
        mine = {"Id": self.own}
        for entries in ({}, None, "", [None], [{}], [{"Id": None}], [{"Id": "bad"}],
                        [mine, {"Id": self.own.upper()}], [mine, {"Description": "unknown"}]):
            snapshot = json.dumps({"WindowsSandboxEnvironments": entries})
            with (self.subTest(entries=entries), patch.object(lab, "command", return_value=snapshot),
                  self.assertRaises(lab.SandboxFailure)):
                lab.is_running(self.own)


class SandboxStorage(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.origin = self.base / "release"
        self.origin.mkdir()
        self.sources = {name: self.origin / name for name in lab.PACKAGES}
        self.data = {name: ("inert text " + name).encode() for name in lab.PACKAGES}
        for name, path in self.sources.items():
            path.write_bytes(self.data[name])
        self.enterContext(patch.object(lab, "RELEASE", self.origin))
        self.enterContext(patch.object(lab, "_packages", return_value=self.sources))
        self.enterContext(patch.object(lab.os, "environ", {"SystemRoot": str(self.base)}))
        self.space = self.enterContext(patch.object(lab.shutil, "disk_usage", return_value=SimpleNamespace(free=10**10)))
        self.size = sum(map(len, self.data.values()))

    def test_start_timeout_with_no_observation_keeps_inputs_and_marks_unknown(self):
        work = self.base / "unconfirmed"

        def stage(*args, copies, **kwargs):
            return work / "input", work / "output", copies.prepare()

        def no_start(operation, *args, **kwargs):
            if operation == "start":
                raise TimeoutError
            if operation == "list":
                return '{"WindowsSandboxEnvironments":[]}'
            self.fail("An unobserved guest must not receive any commands.")

        with (patch.object(lab, "stage", side_effect=stage), redirect_stdout(StringIO()),
              patch.object(lab, "command", side_effect=no_start) as command):
            self.assertEqual(lab.exercise(work, 1), 1)
            self.assertNotIn("stop", [call.args[0] for call in command.call_args_list])
        proof = json.loads((work / "report.json").read_bytes())
        self.assertIs(proof["stopped"], False)
        self.assertEqual(proof["result"], "INCOMPLETE")
        for name, payload in self.data.items():
            self.assertEqual((work / "input" / name).read_bytes(), payload)

    def fixture(self, name="fresh"):
        copies = lab._Copies(self.base / name)
        proof = dict(artifacts=copies.prepare(), result="PASS", stopped=True)
        (copies.incoming / "unit.zip").write_bytes(b"unit fixture")
        (copies.incoming / "other.zip").write_bytes(b"keep")
        (copies.work / "output" / "trial.json").write_text("{}", encoding="ascii")
        return copies, proof

    def finish(self, copies, proof, *, keep=False, complete=True):
        out = StringIO()
        with redirect_stdout(out):
            storage_ok = copies.finish(proof, keep=keep, complete=complete)
        expected = lab.RETAINED not in out.getvalue()
        self.assertIs(storage_ok, expected)
        self.assertEqual(lab._run_exit("PASS", storage_ok), 0 if expected else 3)
        self.assertEqual(lab._run_exit("INCOMPLETE", storage_ok), 1)
        self.assertEqual(lab._run_exit("FAIL", storage_ok), 1)
        self.assertEqual(lab._run_exit("PASS", None), 3)
        self.assertEqual(json.loads((copies.work / "report.json").read_bytes()), proof)
        self.assertEqual((copies.incoming / "unit.zip").read_bytes(), b"unit fixture")
        self.assertEqual((copies.incoming / "other.zip").read_bytes(), b"keep")
        self.assertEqual((copies.work / "output" / "trial.json").read_bytes(), b"{}")
        return out.getvalue()

    def retained(self, copies):
        for name in lab.PACKAGES:
            self.assertTrue((copies.incoming / name).is_file())

    def test_capacity_accounts_for_actual_package_sizes_and_both_volumes(self):
        reserve, budget = lab.SYSTEM_RESERVE, lab.INPUT_RESERVE + self.size
        lab._reserve(budget, reserve, self.size, False)
        lab._reserve(reserve + budget, reserve + budget, self.size, True)
        for work, system, same in ((budget - 1, reserve, False), (budget, reserve - 1, False),
                                   (reserve + budget - 1, reserve + budget, True),
                                   (reserve + budget, reserve + budget - 1, True)):
            with self.assertRaisesRegex(lab.SandboxFailure, "insufficient_staging_space"):
                lab._reserve(work, system, self.size, same)
        for low in (0, 1):
            free = [10**10, 10**10]
            free[low] = (budget, reserve)[low] - 1
            self.space.side_effect = [SimpleNamespace(free=n) for n in free]
            missing = self.base / "missing" / "new"
            with self.assertRaisesRegex(lab.SandboxFailure, "insufficient_staging_space"):
                lab._Copies(missing).prepare()
            self.assertFalse(missing.parent.exists())
        self.space.side_effect = OSError("unavailable")
        with self.assertRaises(OSError):
            lab._Copies(missing).prepare()
        self.assertFalse(missing.parent.exists())

    def test_existing_work_directory_and_unrelated_files_untouched(self):
        old = self.base / "previous"
        old.mkdir()
        sentinel = old / "report.json"
        sentinel.write_bytes(b"previous")
        with self.assertRaises(FileExistsError):
            lab._Copies(old).prepare()
        with self.assertRaises(lab.SandboxFailure):
            lab._Copies(old).finish({}, keep=False, complete=True)
        self.assertEqual(sentinel.read_bytes(), b"previous")
        self.assertEqual(list(old.iterdir()), [sentinel])

    @unittest.skipUnless(os.name == "nt", "Requires Windows handle-based cleanup")
    def test_only_two_new_duplicates_released_after_receipt_is_persisted(self):
        old, _ = self.fixture("old")
        copies, proof = self.fixture()
        before = lab._disposition
        markers = []

        def mark(stream, remove):
            self.assertEqual(json.loads((copies.work / "report.json").read_bytes()), proof)
            markers.append(remove)
            return before(stream, remove)

        with patch.object(lab, "_disposition", side_effect=mark):
            self.assertNotIn(lab.RETAINED, self.finish(copies, proof))
        self.assertEqual(markers, [True, True])
        self.retained(old)
        for name in lab.PACKAGES:
            self.assertFalse((copies.incoming / name).exists())
            self.assertEqual(self.sources[name].read_bytes(), self.data[name])

    def test_keep_switch_failed_torn_or_unstopped_runs_never_release(self):
        pending, ok = self.fixture("still-present")
        with patch.object(pending, "_release", return_value=None):
            self.assertIn(lab.RETAINED, self.finish(pending, ok))
        self.retained(pending)
        for i, (keep, complete, change) in enumerate((
            (True, True, {}), (False, False, {}), (False, True, {"stopped": False}),
            (False, True, {"stopped": 1}), (False, True, {"result": "INCOMPLETE"}),
            (False, True, {"result": "FAIL"}), (False, True, {"result": "PASS_WITH_SKIPS"}),
            (False, True, {"artifacts": {}}), (False, True, {"error": "uncertain"}),
        )):
            copies, proof = self.fixture(str(i))
            proof.update(change)
            with patch.object(copies, "_release") as release:
                text = self.finish(copies, proof, keep=keep, complete=complete)
                self.assertIn("retained by request" if keep else lab.RETAINED, text)
                release.assert_not_called()
            self.retained(copies)

    def test_occupied_or_unsynced_receipt_prevents_cleanup(self):
        a, proof = self.fixture("occupied")
        receipt = a.work / "report.json"
        receipt.write_bytes(b"unrelated")
        with redirect_stdout(StringIO()), self.assertRaises(FileExistsError):
            a.finish(proof, keep=False, complete=True)
        self.assertEqual(receipt.read_bytes(), b"unrelated")
        self.retained(a)
        b, proof = self.fixture("io-error")
        with (patch.object(lab.os, "fsync", side_effect=OSError("fixture")),
              redirect_stdout(StringIO()), self.assertRaises(OSError)):
            b.finish(proof, keep=False, complete=True)
        self.retained(b)

    def test_moved_work_does_not_write_a_receipt_to_its_replacement(self):
        copies, proof = self.fixture()
        parked = self.base / "previous"
        copies.work.rename(parked)
        copies.work.mkdir()
        with redirect_stdout(StringIO()), self.assertRaises(lab.SandboxFailure):
            copies.finish(proof, keep=False, complete=True)
        self.assertEqual(list(copies.work.iterdir()), [])
        for name in lab.PACKAGES:
            self.assertEqual((parked / "input" / name).read_bytes(), self.data[name])

    def test_moved_input_directory_and_redirected_metadata_prevent_release(self):
        copies, proof = self.fixture("directory")
        original = copies.incoming
        parked = copies.work / "saved"
        original.rename(parked)
        original.mkdir()
        # Preserve the same file identities. The containing directory changed.
        for file in list(parked.iterdir()):
            file.rename(original / file.name)
        with patch.object(lab, "_disposition") as mark:
            self.assertIn(lab.RETAINED, self.finish(copies, proof))
            self.retained(copies)
            mark.assert_not_called()
        copies, proof = self.fixture("redirect")
        before = Path.lstat

        def redirect(path):
            if path == copies.incoming:
                return SimpleNamespace(st_ino=1, st_file_attributes=0x400)
            return before(path)

        with patch.object(Path, "lstat", redirect), patch.object(lab, "_disposition") as mark:
            self.assertIn(lab.RETAINED, self.finish(copies, proof))
            mark.assert_not_called()
        self.retained(copies)

    @unittest.skipUnless(os.name == "nt", "Requires Windows handle-based cleanup")
    def test_same_bytes_replacement_hardlink_or_same_size_edit_blocks_both(self):
        for i, action in enumerate(("replacement", "link", "edited", "original")):
            copies, proof = self.fixture(str(i))
            file = (self.origin if action == "original" else copies.incoming) / "portable.zip"
            if action == "replacement":
                file.rename(copies.work / "parked.zip")
                file.write_bytes(self.data[file.name])
            elif action == "link":
                os.link(file, copies.work / "alias.zip")
            else:
                info = file.stat()
                file.write_bytes(b"x" * info.st_size)
                os.utime(file, ns=(info.st_atime_ns, info.st_mtime_ns))
            with self.subTest(action=action), patch.object(lab, "_disposition") as mark:
                self.assertIn(lab.RETAINED, self.finish(copies, proof))
                self.retained(copies)
                mark.assert_not_called()

    @unittest.skipUnless(os.name == "nt", "Requires Windows handle-based cleanup")
    def test_second_mark_failure_cancels_first_before_closing_either_handle(self):
        copies, proof = self.fixture()
        before = lab._disposition
        markers = []

        def mark(stream, remove):
            markers.append(remove)
            if markers == [True, True]:
                raise PermissionError("temporary refusal")
            return before(stream, remove)

        with patch.object(lab, "_disposition", side_effect=mark):
            self.assertIn(lab.RETAINED, self.finish(copies, proof))
        self.assertEqual(markers, [True, True, False])
        self.retained(copies)
