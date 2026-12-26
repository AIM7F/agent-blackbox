"""Synthetic project boundaries. No real watchers, profiles, providers, Git or OS links."""
import os
from pathlib import Path
import stat
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from blackbox import adapters, projects, vault
from blackbox.jobs_workspace import Workspaces
from blackbox.storage import Registry
from blackbox.vault_paths import Excluded, IgnoreRules, digest


class ProjectBoundaries(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(Path, "home", return_value=self.base))
        self.enterContext(patch.object(adapters, "profile_home", side_effect=lambda a, p=None: self.base / a))
        self.enterContext(patch.object(projects.Projects, "_watch", return_value=None))
        self.enterContext(patch.object(projects, "DirectoryObserver"))
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("unexpected process")))
        self.outer = self.base / "Source"
        self.inner = self.outer / "Module"
        self.inner.mkdir(parents=True)
        (self.outer / "main.py").write_bytes(b"main")
        self.note = self.inner / "draft.txt"
        self.note.write_bytes(b"local notes")
        self.marker = self.inner / ".blackboxignore"
        self.data = self.base / "local-library"
        self.db = Registry(self.data)
        self.addCleanup(self.db.close)
        self.library = projects.Projects(self.data, self.db)
        self.addCleanup(self.library.close)

    def test_reject_registered_parent_or_child_even_when_archived(self):
        key = self.library.protect(str(self.inner))
        self.library.deactivate(key, archive=True)
        later = self.inner / "other"
        later.mkdir()
        for candidate in (self.outer, later):
            with self.subTest(candidate=candidate.name), self.assertRaisesRegex(ValueError, "project_overlap"):
                self.library.protect(str(candidate), agent="gemini")
        self.assertEqual([r["id"] for r in self.db.projects()], [key])
        self.assertTrue(self.db.project(key)["archived"])
        self.assertEqual([p.name for p in (self.data / "projects").iterdir()], [key])

    def test_same_checkout_separate_profiles_and_component_boundaries(self):
        first = self.library.protect(str(self.inner))
        second = self.library.protect(str(self.inner), agent="gemini")
        self.assertNotEqual(first, second)
        sibling = self.outer / "Module2"
        sibling.mkdir()
        self.library.protect(str(sibling))
        self.assertEqual(len(self.db.projects()), 3)
        for candidate in (self.base / "source", self.outer / "MODULE" / "More"):
            with self.assertRaisesRegex(ValueError, "project_overlap"):
                projects._separate_projects(candidate, self.db.projects(), adding=True)

    def test_preexisting_overlap_preserves_history_and_does_not_block_child(self):
        # The previous version accepted this exact pair. Only bypass the guard
        # while creating those synthetic legacy rows, then exercise current APIs.
        with patch.object(projects, "_separate_projects"):
            parent = self.library.protect(str(self.outer))
            child = self.library.protect(str(self.inner), agent="gemini")
        row = self.db.project(parent)
        original = self.library._vaults[parent].history()
        self.marker.write_bytes(b"draft.txt\n")
        with self.assertRaisesRegex(ValueError, "project_overlap"):
            self.library.root(row)
        with self.assertRaisesRegex(ValueError, "project_overlap"):
            self.library.capture(row, "before-run")
        with self.assertRaisesRegex(ValueError, "project_overlap"):
            self.library.activate(parent)
        view = vault.RescueVault(self.library.project_dir(parent) / "history", row["root_key"],
                                 row["root_device"], row["root_number"])
        self.assertEqual(view.history(), original)
        self.assertIn("Module/draft.txt", view.manifest(original[0]["id"]))
        self.assertEqual(self.library.capture(self.db.project(child), "manual", True)["files"], 0)
        self.assertEqual(self.note.read_bytes(), b"local notes")

    def test_nested_policy_is_never_opened_or_copied_as_parent_source(self):
        self.marker.with_name(".BlackBoxIgnore").write_bytes(b"draft.txt\n")
        plain = self.outer / "Other"
        plain.mkdir()
        (plain / "ok.py").write_bytes(b"ordinary")
        history = vault.Vault(self.outer, self.base / "vault")
        with patch.object(vault, "read_regular", wraps=vault.read_regular) as read:
            info = history.capture()
        self.assertEqual({c.args[0].name for c in read.call_args_list}, {"ok.py", "main.py"})
        self.assertEqual(history.directories(info["id"]), ["Other"])
        self.assertEqual(info["skipped_reasons"], {"ignored": 1})
        self.assertEqual(info["paths"], ["Other/ok.py", "main.py"])

    def test_old_selection_and_task_cannot_reenter_newly_excluded_tree(self):
        history = vault.Vault(self.outer, self.base / "vault")
        old = history.capture()
        name = "Module/draft.txt"
        self.note.write_bytes(b"new draft")
        before = {name: digest(b"new draft")}
        self.assertEqual([d["path"] for d in history.diff(old["id"])], [name])
        self.marker.write_bytes(b"draft.txt\n")
        hidden = history.capture()
        self.assertEqual(hidden["changes"], 0)
        self.assertEqual(hidden["paths"], [])
        self.assertNotIn(name, history.manifest(hidden["id"]))
        self.assertEqual(history.diff(old["id"]), [])
        with self.assertRaises(Excluded):
            history.preview(old["id"], name)
        with self.assertRaises(Excluded):
            history.restore(old["id"], [name], before)
        with self.assertRaises(Excluded):
            history.apply_changes({name: None}, before)
        work = Workspaces(self.outer, self.base / "queue", history)
        destination = self.base / "attempt"
        destination.mkdir()
        with self.assertRaises(Excluded):
            work._materialize_files(history.manifest(old["id"]), {}, destination, IgnoreRules(self.outer),
                                    Event(), history.content)
        self.assertFalse((destination / name).exists())
        self.marker.unlink()
        self.assertEqual(history.diff(hidden["id"]), [])
        with self.assertRaisesRegex(ValueError, "outside"):
            history.restore(hidden["id"], [name], before)
        self.assertEqual(self.note.read_bytes(), b"new draft")

    def test_redirected_ancestor_is_rejected_before_enumeration(self):
        for mode, flags in ((stat.S_IFLNK, 0), (stat.S_IFDIR, stat.FILE_ATTRIBUTE_REPARSE_POINT)):
            policy = IgnoreRules(self.outer)
            entry = SimpleNamespace(st_mode=mode, st_file_attributes=flags)
            with patch.object(Path, "lstat", return_value=entry), patch.object(
                os, "scandir", side_effect=AssertionError("redirected directory enumerated")
            ), self.assertRaises(Excluded):
                policy.check("Module/draft.txt")

    def test_marker_appearing_during_capture_rolls_back_only_the_pending_version(self):
        history = vault.Vault(self.outer, self.base / "vault")
        first = history.capture()
        original = vault.read_regular

        def read(path):
            content = original(path)
            if path == self.note:
                self.marker.write_bytes(b"draft.txt\n")
            return content

        with patch.object(vault, "read_regular", side_effect=read), self.assertRaises(Excluded):
            history.capture(force=True)
        self.assertEqual(history.history(), [first])
        self.assertEqual(self.note.read_bytes(), b"local notes")


if __name__ == "__main__":
    unittest.main()
