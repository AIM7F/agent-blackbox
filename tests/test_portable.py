"""Portable storage fixtures. No app startup, account login or privilege changes."""

import hashlib
import os
from pathlib import Path
import stat
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from blackbox import portable


_USER = "S-1-5-21-1-2-3-1001"
_SDDL = f"O:{_USER}D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;OICI;FA;;;OW)"


class PortablePolicyTests(unittest.TestCase):
    def test_python_private_directory_and_inherited_marker(self):
        self.assertTrue(portable._private(_SDDL, _USER, folder=True))
        marker = _SDDL.replace("D:P", "D:").replace("OICI", "ID")
        self.assertTrue(portable._private(marker, _USER, folder=False))
        split = _SDDL.replace("(A;OICI;FA;;;OW)", f"(A;;FA;;;{_USER})(A;OICIIO;FA;;;CO)")
        self.assertTrue(portable._private(split, _USER, folder=True))

    def test_wrong_owner_public_and_unknown_access_are_rejected(self):
        for descriptor in (
            "", f"O:{_USER}D:NO_ACCESS_CONTROL", f"O:{_USER}D:P",
            _SDDL.replace(_USER, _USER + "0"), _SDDL.replace("D:P", "D:AI"),
            _SDDL.replace(_USER, "SY"), _SDDL.replace(_USER, "BA"),
            _SDDL.replace(";;;OW)", ";;;CO)"), _SDDL.replace("OICI", "OI"),
            _SDDL.replace("OICI", "OICIIO"), _SDDL + "(A;OICI;FR;;;WD)",
            _SDDL + "(A;OICI;FA;;;AU)", _SDDL + "(A;OICI;FA;;;BU)",
            _SDDL + "(A;OICI;FA;;;S-1-5-21-4-5-6-1002)", _SDDL + "(XA;;FA;;;SY;(True))",
        ):
            with self.subTest(descriptor=descriptor):
                self.assertFalse(portable._private(descriptor, _USER, folder=True))

    def test_reparse_and_offline_entries_rejected_before_content(self):
        for attr in (stat.FILE_ATTRIBUTE_OFFLINE, stat.FILE_ATTRIBUTE_REPARSE_POINT, 0x40000, 0x400000):
            with patch.object(Path, "lstat") as info, patch.object(Path, "open", side_effect=AssertionError):
                info.return_value.st_file_attributes = attr
                with self.assertRaisesRegex(ValueError, "invalid_portable_layout"):
                    portable.exact_file(Path("synthetic"), b"")


@unittest.skipUnless(os.name == "nt" and sys.version_info >= (3, 13), "Requires Windows Python 3.13+")
class PortableStorageTests(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory(prefix="blackbox-portable-")
        self.addCleanup(scratch.cleanup)
        self.base = Path(scratch.name).resolve()
        if not portable._ntfs(self.base):
            self.skipTest("Requires local NTFS")
        self.owner = portable.process_sid()
        self.exe = self.base / "App/resources/runtime/python.exe"
        self.exe.parent.mkdir(parents=True)
        (self.exe.parent.parent / "portable.mode").write_bytes(portable.MARKER)
        self.data = self.base / "UserData"
        self.marker = self.data / ".agent-blackbox-owner"

    def test_user_and_file_owner_use_same_numeric_format(self):
        self.data.mkdir(mode=0o700)
        before = self.data.lstat()
        sddl = portable._security_descriptor(self.data)
        self.assertTrue(sddl.startswith(f"O:{self.owner}D:"))
        self.assertTrue(portable._private(sddl, self.owner, folder=True))
        self.assertFalse(portable._private(sddl, self.owner + "0", folder=True))
        self.assertFalse(portable._private(sddl + "(A;OICI;FA;;;WD)", self.owner, folder=True))
        self.assertTrue(os.path.samestat(before, self.data.lstat()))

    def test_private_layout_is_reusable_without_changing_acls(self):
        self.assertEqual(portable.initialize(self.exe, self.owner), self.data)
        watched = [self.data, self.marker, *(self.data / name for name in portable._DATA_DIRS)]
        def fingerprint():
            return [hashlib.sha256(portable._security_descriptor(p).encode()).digest() for p in watched]
        initial = fingerprint()
        self.assertEqual(portable.initialize(self.exe, self.owner), self.data)
        self.assertEqual(initial, fingerprint())
        self.assertFalse(self.exe.exists())

    def test_reject_wrong_account_and_hardlinked_marker(self):
        portable.initialize(self.exe, self.owner)
        with self.assertRaises(ValueError):
            portable.initialize(self.exe, _USER if self.owner != _USER else _USER + "0")
        os.link(self.marker, self.base / "second-name")
        with self.assertRaises(ValueError):
            portable.initialize(self.exe, self.owner)

    def test_no_adoption_of_an_unmarked_private_folder(self):
        self.data.mkdir(mode=0o700)
        with self.assertRaises((OSError, ValueError)):
            portable.initialize(self.exe, self.owner)
        self.assertEqual(list(self.data.iterdir()), [])

    def test_matching_marker_cannot_override_a_public_acl(self):
        portable.initialize(self.exe, self.owner)
        actual = portable._security_descriptor
        for target in (self.data, self.marker, self.data / "Library", self.data / "Scratch"):
            def public(path):
                return actual(path) + ("(A;OICI;FA;;;WD)" if path == target else "")
            with patch.object(portable, "_security_descriptor", side_effect=public):
                with self.assertRaisesRegex(ValueError, "invalid_portable_permissions"):
                    portable.initialize(self.exe, self.owner)
            # The fake descriptor is gone. No permission was changed on disk.
            self.assertEqual(portable.initialize(self.exe, self.owner), self.data)
