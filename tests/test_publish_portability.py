"""POSIX-only publication checks. All files, including competing entries, are fixtures."""
from __future__ import annotations

import ctypes
import os
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from blackbox import vault_io as files
from blackbox.vault_paths import TEMP_PREFIX, digest


@unittest.skipUnless(os.name == "posix" and sys.platform in {"linux", "darwin"},
                     "Requires native Linux or macOS directory descriptors")
class PublishPortability(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve(strict=True)
        self.root = self.base / "checkout"
        self.root.mkdir(mode=0o700)
        self.project = files.ProjectFiles(self.root)

    def write(self, name, body, expected=None, mode=0o644):
        self.project.write(name, body, None if expected is None else digest(expected), mode, uuid4().hex)

    def test_new_file_is_private_before_and_after_one_exclusive_rename(self):
        sync = os.fsync
        staged = []

        def observe(fd):
            item = os.fstat(fd)
            if stat.S_ISREG(item.st_mode):
                staged.append((stat.S_IMODE(item.st_mode), item.st_nlink))
            sync(fd)

        with patch.object(os, "fsync", observe), patch.object(os, "link", side_effect=AssertionError("hard link")):
            self.write("nested/note.txt", b"private")
            self.write("nested/script.py", b"print(1)", mode=0o755)
        note, script = self.root / "nested/note.txt", self.root / "nested/script.py"
        self.assertEqual(note.read_bytes(), b"private")
        self.assertEqual(staged, [(0o600, 1), (0o600, 1), (0o700, 1)])
        self.assertEqual(stat.S_IMODE(note.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(script.stat().st_mode), 0o700)
        self.assertEqual(set(note.parent.iterdir()), {note, script})

    def test_no_content_written_if_private_mode_cannot_be_verified(self):
        def reject(fd, mode):
            self.assertEqual((os.fstat(fd).st_size, mode), (0, 0o600))
            raise PermissionError

        with patch.object(os, "fchmod", reject), self.assertRaises(PermissionError):
            self.write("note.txt", b"private")
        self.assertEqual(list(self.root.iterdir()), [])

    def test_replacement_does_not_add_permissions_and_delete_rechecks_bytes(self):
        target = self.root / "note.txt"
        target.write_bytes(b"before")
        target.chmod(0o600)
        self.write(target.name, b"after", b"before", mode=0o777)
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)
        with self.assertRaises(ValueError):
            self.write(target.name, b"conflict", b"before")
        with self.assertRaises(ValueError):
            self.write(target.name, None, b"before")
        self.assertEqual(target.read_bytes(), b"after")
        self.write(target.name, None, b"after")
        self.assertEqual(list(self.root.iterdir()), [])

    def test_change_after_digest_check_survives_replacement_and_deletion(self):
        target = self.root / "note.txt"
        read = files._current_at

        def edit(*args):
            current = read(*args)
            target.write_bytes(b"edited after verification")
            return current

        for body in (b"from history", None):
            with self.subTest(body=body):
                target.write_bytes(b"old")
                with patch.object(files, "_current_at", edit), self.assertRaises(ValueError):
                    self.write(target.name, body, b"old")
                self.assertEqual(target.read_bytes(), b"edited after verification")
                self.assertEqual(list(self.root.iterdir()), [target])

    def test_same_name_created_during_publish_wins(self):
        target = self.root / "note.txt"
        publish = files._publish_new

        def race(staging, destination, *, directory):
            self.assertEqual(destination, Path(target.name))
            self.assertEqual(files.identity(os.fstat(directory)), self.project.identity)
            target.write_bytes(b"concurrent")
            publish(staging, destination, directory=directory)

        with patch.object(files, "_publish_new", race), self.assertRaises(FileExistsError):
            self.write(target.name, b"mine")
        self.assertEqual(list(self.root.iterdir()), [target])
        self.assertEqual(target.read_bytes(), b"concurrent")

    def test_no_unsafe_fallback_when_exclusive_rename_unavailable(self):
        with patch.object(ctypes, "CDLL", return_value=object()), \
                patch.object(os, "rename", side_effect=AssertionError("unsafe rename")), \
                patch.object(os, "replace", side_effect=AssertionError("unsafe replace")), \
                self.assertRaisesRegex(ValueError, "rescue_incomplete"):
            self.write("note.txt", b"private")
        self.assertEqual(list(self.root.iterdir()), [])

    def test_changed_parent_cannot_redirect_creation_replacement_or_deletion(self):
        original = files._write_at
        for action, body, before in (("create", b"new", None), ("replace", b"new", b"old"),
                                     ("delete", None, b"old")):
            with self.subTest(action=action):
                parent = self.root / action
                parked, outsider = self.base / (action + "-parked"), self.base / (action + "-outside")
                parent.mkdir()
                outsider.mkdir()
                if before is not None:
                    (parent / "note").write_bytes(before)
                    (outsider / "note").write_bytes(before)

                def redirect(*args):
                    parent.rename(parked)
                    parent.symlink_to(outsider, target_is_directory=True)
                    original(*args)

                with patch.object(files, "_write_at", redirect), self.assertRaises((OSError, ValueError)):
                    self.write(f"{action}/note", body, before)
                for location in (parked, outsider):
                    expected = {} if before is None else {"note": before}
                    self.assertEqual({p.name: p.read_bytes() for p in location.iterdir()}, expected)

    def test_swap_at_replace_syscall_cannot_target_another_directory(self):
        parent, outsider, parked = self.root / "src", self.base / "outside", self.base / "parked"
        for folder in (parent, outsider):
            folder.mkdir()
            (folder / "note").write_bytes(b"old")
        replace = os.replace

        def redirect(source, destination, *, src_dir_fd, dst_dir_fd):
            self.assertEqual(src_dir_fd, dst_dir_fd)
            parent.rename(parked)
            parent.symlink_to(outsider, target_is_directory=True)
            replace(source, destination, src_dir_fd=src_dir_fd, dst_dir_fd=dst_dir_fd)

        with patch.object(os, "replace", redirect), self.assertRaises(ValueError):
            self.write("src/note", b"new", b"old")
        self.assertEqual((outsider / "note").read_bytes(), b"old")
        self.assertEqual((parked / "note").read_bytes(), b"new")

    def test_cleanup_leaves_another_writers_temporary_entry_alone(self):
        def replace_temp(staging, destination, *, directory):
            temp = self.root / staging.name
            self.assertTrue(temp.name.startswith(TEMP_PREFIX))
            temp.rename(self.root / "parked")
            temp.write_bytes(b"unrelated")
            raise PermissionError

        with patch.object(files, "_publish_new", replace_temp), self.assertRaises(PermissionError):
            self.write("note.txt", b"staged")
        self.assertEqual((self.root / "parked").read_bytes(), b"staged")
        [other] = self.root.glob(TEMP_PREFIX + "*")
        self.assertEqual(other.read_bytes(), b"unrelated")

    def test_rescue_concurrent_empty_directory_is_not_replaced(self):
        destination = self.base / "Recovered"
        with self.assertRaisesRegex(ValueError, "rescue_incomplete"):
            with files.new_project(destination, files.directory_identity(self.base)) as staging:
                files.ProjectFiles(staging).make_directory("src")
                destination.mkdir()
                created = files.directory_identity(destination)
        self.assertEqual(files.directory_identity(destination), created)
        self.assertEqual(list(destination.iterdir()), [])
        self.assertTrue((staging / "src").is_dir())


if __name__ == "__main__":
    unittest.main()
