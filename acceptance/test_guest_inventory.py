"""Offline tests for sandbox proof association. These tests never create a VM."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import unittest
from unittest.mock import patch
from xml.etree import ElementTree

from acceptance import verify_guest, windows_sandbox


def case(desktop=False):
    def digest(value):
        return sha256(value.encode()).hexdigest()
    nonce = digest("receipt")
    phases = ("installed", "portable" if desktop else "reinstalled")
    pkg = {
        "version": "0.1.0", "result": "PASS", "service_smoke": "passed", "files": 151,
        "portable_members": 153, "desktop_sha256": digest("app"), "portable_sha256": digest("zip"),
        "installer_sha256": digest("installer"), "tree_digest": digest("files"),
    }
    proof = {
        "session": "guest-desktop" if desktop else "guest-local-system",
        "entry": "existing-login" if desktop else "session-zero",
        "artifacts": {"binary": digest("app"), "setup.exe": digest("installer"),
                      "portable.zip": digest("zip"), "guest_payload.py": digest("check")},
        "guest": {"nonce_sha256": nonce, "checks": {"hash_guest_payload.py": True}},
        "offline_service": {"checks": {"fresh_library_launch_policy": True}},
        "payload": {},
    }
    if desktop:
        proof["ready"] = {"result": "READY", "stage": "desktop-ready", "nonce_sha256": nonce}
    for phase in phases:
        proof["guest"]["checks"].update({"payload-" + phase: True, "runtime_" + phase: True})
        proof["payload"][phase] = {
            "schema": "agent-blackbox.guest-payload.v1", "phase": phase, "result": "PASS",
            "nonce_sha256": nonce, "files": 151,
            **{k: pkg[k] for k in ("desktop_sha256", "tree_digest", "portable_sha256")},
            "uninstaller_sha256": None if phase == "portable" else digest("uninstall"),
        }
    return proof, pkg


class GuestInventory(unittest.TestCase):
    def test_missing_or_altered_file_receipts_are_never_accepted(self):
        for desktop in (False, True):
            proof, pkg = case(desktop)
            valid = verify_guest.verify_payload(proof, pkg)
            self.assertEqual(valid["files"], 151)
            self.assertEqual(valid["phases"], list(proof["payload"]))
            for phase, record in proof["payload"].items():
                for field in record:
                    with self.subTest(phase=phase, field=field, desktop=desktop):
                        changed = deepcopy(proof)
                        del changed["payload"][phase][field]
                        self.assertIsNone(verify_guest.verify_payload(changed, pkg))
                        changed["payload"][phase][field] = "8" * 64
                        if desktop and phase == "installed" and field == "uninstaller_sha256":
                            # A single install has no second uninstaller to compare.
                            continue
                        self.assertIsNone(verify_guest.verify_payload(changed, pkg))

    def test_scope_and_package_mismatch(self):
        proof, pkg = case(True)
        for key in ("files", "portable_members", "result", "version", "tree_digest", "desktop_sha256",
                    "installer_sha256", "portable_sha256", "service_smoke"):
            self.assertIsNone(verify_guest.verify_payload(proof, {**pkg, key: None}), key)
        for key in ("session", "entry", "artifacts", "ready", "payload", "offline_service"):
            self.assertIsNone(verify_guest.verify_payload({**proof, key: {}}, pkg), key)
        proof["ready"]["nonce_sha256"] = "0" * 64
        self.assertIsNone(verify_guest.verify_payload(proof, pkg))

    def test_readiness_is_required_before_dispatch(self):
        ready = {"stage": "desktop-ready", "result": "READY"}
        with (patch.object(windows_sandbox, "is_running", return_value=True),
              patch.object(windows_sandbox, "command", return_value="") as probe,
              patch.object(windows_sandbox, "read_receipt", side_effect=[None, ready]),
              patch.object(windows_sandbox.time, "sleep"),
              patch.object(windows_sandbox.subprocess, "Popen") as client):
            windows_sandbox.existing_login("case", "1" * 32, Path("fixture"), None)
        self.assertEqual(probe.call_count, 2)
        self.assertTrue(all(c.args[-1].endswith("-ProbeDesktop") for c in probe.call_args_list))
        client.assert_called_once()
        command = client.call_args.args[0]
        self.assertEqual(command[1:7], ["exec", "--id", "case", "--run-as", "ExistingLogin", "--command"])
        self.assertNotIn("-ProbeDesktop", command[7])
        with (patch.object(windows_sandbox, "is_running", return_value=True),
              patch.object(windows_sandbox, "command", return_value=""),
              patch.object(windows_sandbox, "read_receipt", return_value=None),
              patch.object(windows_sandbox.time, "sleep"),
              patch.object(windows_sandbox.subprocess, "Popen") as client):
            with self.assertRaises(RuntimeError):
                windows_sandbox.existing_login("case", "1" * 32, Path("fixture"), None)
            client.assert_not_called()

    def test_unavailable_guest_never_dispatches_and_inputs_are_read_only(self):
        with (patch.object(windows_sandbox, "is_running", return_value=False),
              patch.object(windows_sandbox, "command") as invoke):
            with self.assertRaises(RuntimeError):
                windows_sandbox.existing_login("case", "1" * 32, Path("fixture"), None)
            invoke.assert_not_called()
        config = ElementTree.fromstring(windows_sandbox.configuration("input", "output", "1" * 32))
        for name in ("Networking", "AudioInput", "VideoInput", "ClipboardRedirection", "VGpu"):
            self.assertEqual(config.findtext(name), "Disable")
        self.assertEqual([(p.findtext("HostFolder"), p.findtext("ReadOnly"))
                          for p in config.findall("MappedFolders/MappedFolder")],
                         [("input", "true"), ("output", "false")])


if __name__ == "__main__":
    unittest.main()
