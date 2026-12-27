"""Synthetic boundary checks only. These tests never launch a guest or a CLI."""
from contextlib import ExitStack
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

from acceptance import windows_portable as replay


class SandboxReplay(unittest.TestCase):
    def setUp(self):
        stack = self.enterContext(ExitStack())
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.command = stack.enter_context(patch.object(replay.sandbox, "command",
                                                         side_effect=AssertionError("unexpected command")))
        self.nonce = "a" * 32

    def test_only_two_folders_and_no_autoexecution(self):
        data = replay.offline_config(self.root / "in", self.root / "out", self.nonce)
        cfg = ET.fromstring(data)
        self.assertIsNone(cfg.find("LogonCommand"))
        for key in ("Networking", "AudioInput", "VideoInput", "ClipboardRedirection", "PrinterRedirection", "VGpu"):
            self.assertEqual(cfg.findtext(key), "Disable")
        self.assertEqual([m.findtext("ReadOnly") for m in cfg.findall("MappedFolders/MappedFolder")],
                         ["true", "false"])
        for bad in (data.replace("Disable", "Enable", 1), data.replace("true", "false", 1)):
            raw = bad.replace("</Configuration>", "<LogonCommand/></Configuration>")
            with patch.object(replay.sandbox, "configuration", return_value=raw), self.assertRaises(ValueError):
                replay.offline_config(self.root / "in", self.root / "out", self.nonce)

    def test_synthetic_tools_reject_extra_names_before_open_and_changed_contents(self):
        module = "playwright"
        folder = self.root / module
        folder.mkdir()
        exe = folder / "index.js"
        exe.write_bytes(b"test")
        name = "playwright/index.js"
        names = sha256((name + "\n").encode()).hexdigest()
        contents = sha256((name + " " + sha256(b"test").hexdigest() + "\n").encode()).hexdigest()
        with patch.dict(replay.TOOLKIT, {module: (1, names, contents)}):
            self.assertEqual(replay.module_files(self.root, module), {name: b"test"})
            exe.write_bytes(b"different")
            with self.assertRaises(ValueError):
                replay.module_files(self.root, module)
            (folder / "unlisted").write_bytes(b"do not read")
            with patch.object(replay, "read_file", side_effect=AssertionError), self.assertRaises(ValueError):
                replay.module_files(self.root, module)

    def test_identity_and_inventory_rechecked_after_preparation(self):
        incoming, outgoing = self.root / "input", self.root / "output"
        incoming.mkdir()
        outgoing.mkdir()
        token = incoming / "test"
        token.write_bytes(b"known")
        owners = replay.mapped_folders(self.root, incoming, outgoing)
        expected = {"test": sha256(b"known").hexdigest()}
        args = (self.root, incoming, outgoing, owners, expected)
        replay.verify_inputs(*args)
        token.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            replay.verify_inputs(*args)
        token.write_bytes(b"known")
        (outgoing / "unexpected").touch()
        with self.assertRaises(ValueError):
            replay.verify_inputs(*args)
        outgoing.rename(self.root / "other")
        outgoing.mkdir()
        with self.assertRaises(ValueError):
            replay.verify_inputs(*args)

    def test_only_the_exact_guest_id_can_be_stopped(self):
        key = "abcdef"
        other = {"Id": "unrelated", "Description": key}
        def listing(*rows):
            return json.dumps({"WindowsSandboxEnvironments": list(rows)})
        self.command.side_effect = [listing(other), listing({"Id": key.upper()}, other), "", listing(other)]
        self.assertFalse(replay.listed(key))
        self.assertTrue(replay.dispose(key, False))
        self.assertEqual([c.args for c in self.command.call_args_list if c.args[0] == "stop"],
                         [("stop", "--id", key)])

    def test_unacknowledged_start_does_not_report_disposal(self):
        with patch.object(replay.time, "sleep"), patch.object(replay, "listed", return_value=False):
            self.assertFalse(replay.dispose("never-observed", False))
        self.command.assert_not_called()

    def test_harness_digests_and_complete_result(self):
        for name in replay.DRIVER:
            self.assertTrue(replay.guest_script(name))
        with patch.object(replay, "read_file", return_value=b"changed"), self.assertRaises(ValueError):
            replay.guest_script("guest_window.ps1")
        result = dict(stage="complete", result="PASS", session="guest-local-system", offline_start=True,
                      offline_end=True, exit_code=0, nonce_sha256=sha256(self.nonce.encode()).hexdigest())
        self.assertTrue(replay.complete(result, self.nonce))
        for updates in ({"stage": "first-use"}, {"result": "FAIL"}, {"offline_end": False},
                        {"exit_code": False}, {"failure_line": 3}, {"session": "other"}, {"nonce_sha256": "0"*64}):
            self.assertFalse(replay.complete({**result, **updates}, self.nonce))
        self.assertFalse(replay.complete(None, self.nonce))


if __name__ == "__main__":
    unittest.main()
