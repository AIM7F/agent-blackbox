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
from blackbox.messages import code_for, message
from blackbox.storage import Registry
from blackbox.vault_paths import Excluded, IgnoreRules, digest


# Run one deterministic poll below without creating a real watching thread.
_watch = projects.Projects._watch


class ProjectBoundaries(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(Path, "home", return_value=self.base))
        self.homes = {agent: self.base / agent for agent in projects.AGENTS}
        self.enterContext(patch.object(adapters, "profile_home",
                                       side_effect=lambda a, p=None: Path(p) if p else self.homes[a]))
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

    def test_default_matching_named_profile_requires_an_explicit_choice(self):
        for agent in ("codex", "claude", "gemini"):
            with self.subTest(agent=agent):
                work = self.base / (agent + "-work")
                work.mkdir()
                if agent == "gemini":
                    (work / ".gemini").mkdir()
                selected = self.library.add_profile(agent, "Work", str(work))
                key = self.library.protect(str(self.inner), agent, str(work), goal="Work request")
                self.homes[agent] = work
                before = self.db.project(key)
                self.assertIn(selected, self.library.profiles())
                self.assertEqual(self.library.resolve_profile(agent, str(work)), selected)
                with self.assertRaisesRegex(ValueError, "^default_profile_alias$"):
                    self.library.resolve_profile(agent, None)
                with self.assertRaisesRegex(ValueError, "^default_profile_alias$"):
                    self.library.protect(str(self.inner), agent, goal="Unrelated request")
                self.assertEqual(self.db.project(key), before)
                self.assertEqual(self.library.protect(str(self.inner), agent, str(work)), key)
                self.assertEqual(self.db.events(key, 10)[0]["text"], "Work request")
        self.assertEqual(len(self.db.projects()), 3)

    def test_renamed_profile_is_not_an_unregistered_default(self):
        work = self.base / "work"
        (work / ".gemini").mkdir(parents=True)
        self.library.add_profile("gemini", "Work", str(work))
        self.homes["gemini"] = work.rename(self.base / "relocated")
        with self.assertRaisesRegex(ValueError, "^default_profile_alias$"):
            self.library.protect(str(self.inner), "gemini")
        self.assertFalse(self.db.projects())
        self.assertFalse(self.library._observers)

    def test_default_project_cannot_be_adopted_by_a_named_alias_or_new_default(self):
        old = self.homes["codex"]
        old.mkdir()
        key = self.library.protect(str(self.inner), goal="Original request")
        self.assertEqual(self.library.protect(str(self.inner)), key)
        self.homes["codex"] = self.base / "new-default"
        self.homes["codex"].mkdir()
        self.library.add_profile("codex", "Work", str(old))
        before = self.db.project(key)
        for selector in (None, str(old)):
            with self.subTest(profile=selector), self.assertRaisesRegex(ValueError, "^project_profile_alias$"):
                self.library.protect(str(self.inner), profile=selector)
        self.assertEqual(self.db.projects()[0]["id"], key)
        self.assertEqual(len(self.db.projects()), 1)
        self.assertEqual(self.db.project(key), before)
        # A genuinely separate account can protect the same checkout.
        other = self.base / "other"
        other.mkdir()
        self.library.add_profile("codex", "Other", str(other))
        self.assertNotEqual(self.library.protect(str(self.inner), profile=str(other)), key)
        # Opening the original project by ID still uses its original binding.
        self.homes["codex"] = old
        self.library.activate(key)
        self.assertEqual(self.db.events(key, 10)[0]["text"], "Original request")

    def test_readding_a_paused_or_archived_link_never_restarts_observation(self):
        key = self.library.protect(str(self.inner))
        linked = self.base / "owned-fixture.jsonl"
        linked.write_bytes(b"{}")
        self.db.execute("UPDATE projects SET log_path=?,session_id='linked' WHERE id=?", (str(linked), key))
        for archive, code in ((False, "project_session_paused"), (True, "project_archived")):
            self.library.deactivate(key, archive=archive)
            before = self.db.project(key)
            with patch.object(projects, "DirectoryObserver", side_effect=AssertionError("unexpected observer")), \
                 patch.object(adapters, "read_session", side_effect=AssertionError("unexpected session read")), \
                 self.assertRaisesRegex(ValueError, f"^{code}$"):
                self.library.protect(str(self.inner))
            self.assertEqual(self.db.project(key), before)
            self.assertNotIn(key, self.library._observers)
            self.assertTrue(self.library.public(before, "en")["session_linked"])
            self.library.activate(key)
            self.assertTrue(self.db.project(key)["active"])
            self.assertEqual(self.db.project(key)["log_path"], str(linked))

    def test_archived_projects_require_unarchive_even_without_a_log(self):
        key = self.library.protect(str(self.inner))
        self.library.deactivate(key, archive=True)
        with self.assertRaisesRegex(ValueError, "^project_archived$"):
            self.library.protect(str(self.inner))
        self.assertTrue(self.db.project(key)["archived"])
        self.assertNotIn(key, self.library._observers)
        for code in ("default_profile_alias", "project_profile_alias", "project_archived", "project_session_paused"):
            self.assertEqual(code_for(ValueError(code), "protect"), code)
            for language in ("en", "zh"):
                self.assertNotEqual(message(code, language), message("unavailable", language))

    def fail_initial_capture(self, folder):
        policy = folder / ".blackboxignore"
        policy.write_bytes(b"\xff")
        with self.assertRaisesRegex(ValueError, "UTF-8"):
            self.library.protect(str(folder), goal="Preserve this request")
        [failed] = self.db.projects()
        self.assertFalse(failed["active"])
        self.assertEqual(failed["snapshots"], 0)
        self.assertNotIn(failed["id"], self.library._observers)
        return failed["id"]

    def test_failed_parent_yields_to_correct_child_and_keeps_notes(self):
        key = self.fail_initial_capture(self.outer)
        child = self.library.protect(str(self.inner), agent="gemini")
        self.assertEqual(self.db.project(child)["snapshots"], 1)
        self.assertEqual(self.db.events(key, 10)[0]["text"], "Preserve this request")
        self.assertEqual(self.library.public(self.db.project(key), "en")["goal"], "Preserve this request")
        self.assertTrue(self.library.project_dir(key).is_dir())
        (self.outer / ".blackboxignore").write_bytes(b"")
        for retry in (lambda: self.library.activate(key), lambda: self.library.protect(str(self.outer)),
                      lambda: self.library.capture(self.db.project(key), "manual", True)):
            with self.assertRaisesRegex(ValueError, "project_overlap"):
                retry()
        self.assertNotIn(key, self.library._observers)
        self.assertTrue(self.db.project(child)["active"])
        self.assertEqual(self.note.read_bytes(), b"local notes")

    def test_failed_child_cannot_resume_inside_later_parent_even_when_archived(self):
        key = self.fail_initial_capture(self.inner)
        parent = self.library.protect(str(self.outer))
        self.library.deactivate(parent, archive=True)
        self.marker.write_bytes(b"")
        with self.assertRaisesRegex(ValueError, "project_overlap"):
            self.library.activate(key)
        with self.assertRaisesRegex(ValueError, "project_overlap"):
            self.library.capture(self.db.project(key), "manual", True)
        self.assertTrue(self.db.project(parent)["archived"])
        self.assertFalse(self.db.project(key)["active"])

    def test_retry_reclaims_scope_only_after_checking_current_configuration(self):
        key = self.fail_initial_capture(self.outer)
        with patch.object(adapters, "profile_home", side_effect=lambda a, p=None:
                          self.inner if a == "claude" else self.base / a):
            with self.assertRaisesRegex(ValueError, "overlap"):
                self.library.activate(key)
        with self.assertRaisesRegex(ValueError, "UTF-8"):
            self.library.activate(key)
        (self.outer / ".blackboxignore").write_bytes(b"")
        self.assertEqual(self.library.protect(str(self.outer)), key)
        self.assertEqual(self.db.project(key)["snapshots"], 1)
        self.library.deactivate(key, archive=True)
        with self.assertRaisesRegex(ValueError, "project_overlap"):
            self.library.protect(str(self.inner))

    def test_established_checkout_rechecks_all_provider_locations_before_cached_access(self):
        key = self.library.protect(str(self.outer), agent="claude")
        row = self.db.project(key)
        history = self.library.vault(row).history()
        private = self.inner / "personal"
        private.mkdir()
        (private / "guidance.md").write_bytes(b"other provider's private instructions")
        for provider in projects.AGENTS:
            def changed(agent, profile=None):
                return private if agent == provider else self.base / agent

            with self.subTest(provider=provider), patch.object(adapters, "profile_home", side_effect=changed), \
                 patch.object(vault, "read_regular", side_effect=AssertionError("read private files")):
                for operation in (lambda: self.library.root(row), lambda: self.library.vault(row),
                                  lambda: self.library.capture(row, "manual", True),
                                  lambda: self.library.capture(row, "before-run")):
                    with self.assertRaisesRegex(ValueError, "^overlap$"):
                        operation()
        self.assertEqual(self.library._vaults[key].history(), history)

    def test_changed_account_parent_blocks_existing_checkout_but_not_gemini_home_siblings(self):
        key = self.library.protect(str(self.inner))
        self.library.deactivate(key, archive=True)
        with patch.object(adapters, "profile_home", side_effect=lambda a, p=None:
                          self.outer if a == "claude" else self.base / a):
            with self.assertRaisesRegex(ValueError, "^overlap$"):
                self.library.activate(key)
            self.assertNotIn(key, self.library._observers)
            self.assertTrue(self.db.project(key)["archived"])
        # Gemini's selector names the home. Only its .gemini subdirectory
        # contains account data, so other projects under that home must work.
        with patch.object(adapters, "profile_home", side_effect=lambda a, p=None:
                          self.outer if a == "gemini" else self.base / a):
            self.library.activate(key)
            self.assertTrue(self.db.project(key)["active"])
            self.assertEqual(self.library.root(self.db.project(key)), self.inner)

    def test_poll_pauses_only_conflicting_project_and_keeps_saved_copy_available(self):
        key = self.library.protect(str(self.outer), agent="claude")
        other = self.base / "unrelated"
        other.mkdir()
        sibling = self.library.protect(str(other), agent="claude")
        row = self.db.project(key)
        version = self.library.vault(row).history()[0]["id"]
        private = self.inner / "new-account"
        private.mkdir()
        (private / "notes.md").write_bytes(b"never capture me")
        destination = self.base / "safe copies"
        destination.mkdir()
        with patch.object(adapters, "profile_home", side_effect=lambda a, p=None:
                          private if a == "codex" else self.base / a):
            with patch.object(self.library._exit, "wait", side_effect=[False, True]):
                _watch(self.library)
            self.assertFalse(self.db.project(key)["active"])
            self.assertEqual(self.db.project(key)["error"], "overlap")
            self.assertNotIn(key, self.library._observers)
            self.assertTrue(self.db.project(sibling)["active"])
            self.assertIn(sibling, self.library._observers)
            archive = vault.RescueVault(self.library.project_dir(key) / "history",
                                        row["root_key"], row["root_device"], row["root_number"])
            self.assertEqual([snap["id"] for snap in archive.history()], [version])
            plan = archive.preview(version, destination)
            receipt = archive.save_as(version, destination, plan["proof"])
            copy = Path(receipt["destination"])
            self.assertEqual((copy / "Module/draft.txt").read_bytes(), b"local notes")
            self.assertFalse((copy / "Module/new-account").exists())
            with self.assertRaisesRegex(ValueError, "^overlap$"):
                self.library.activate(key)
        # Once the owner moves the account out, resuming remains an explicit action.
        private.rename(self.base / "codex")
        self.assertFalse(self.db.project(key)["active"])
        self.library.activate(key)
        self.assertTrue(self.db.project(key)["active"])
        self.assertIsNone(self.db.project(key)["error"])

    def test_committed_snapshot_with_stale_registry_never_yields_scope(self):
        with patch.object(self.library, "sync", side_effect=ValueError("registry unavailable")):
            with self.assertRaisesRegex(ValueError, "registry unavailable"):
                self.library.protect(str(self.outer))
        [parent] = self.db.projects()
        self.assertEqual(parent["snapshots"], 0)
        self.assertEqual(self.library.vault(parent).status()["snapshots"], 1)
        with self.assertRaisesRegex(ValueError, "project_overlap"):
            self.library.protect(str(self.inner))

    def test_unreadable_history_does_not_prove_an_empty_initial_capture(self):
        with patch.object(vault.Vault, "status", side_effect=OSError("cannot inspect")):
            with self.assertRaisesRegex(OSError, "cannot inspect"):
                self.library.protect(str(self.outer))
        with self.assertRaisesRegex(ValueError, "project_overlap"):
            self.library.protect(str(self.inner))

    def test_entry_limit_failure_yields_after_reopening_the_registry(self):
        data = self.base / "reopened"
        db = Registry(data)
        library = projects.Projects(data, db)
        try:
            with patch.object(vault, "MAX_ENTRIES", 1), self.assertRaisesRegex(ValueError, "entry limit"):
                library.protect(str(self.outer), goal="Try the module instead")
            [failed] = db.projects()
        finally:
            library.close()
            db.close()
        db = Registry(data)
        self.addCleanup(db.close)
        library = projects.Projects(data, db)
        self.addCleanup(library.close)
        child = library.protect(str(self.inner))
        self.assertTrue(db.project(child)["active"])
        self.assertEqual(db.events(failed["id"], 2)[0]["text"], "Try the module instead")
        with self.assertRaisesRegex(ValueError, "project_overlap"):
            library.activate(failed["id"])

    def test_manual_retry_reserves_scope_even_if_post_commit_sync_fails(self):
        key = self.fail_initial_capture(self.outer)
        (self.outer / ".blackboxignore").write_bytes(b"")
        with patch.object(self.library, "sync", side_effect=ValueError("sync failed")):
            with self.assertRaisesRegex(ValueError, "sync failed"):
                self.library.capture(self.db.project(key), "manual", True)
        self.assertEqual(self.db.project(key)["snapshots"], 0)
        self.assertEqual(self.library._vaults[key].status()["snapshots"], 1)
        with self.assertRaisesRegex(ValueError, "project_overlap"):
            self.library.protect(str(self.inner))

    def test_uncached_checkpoint_invalidates_an_earlier_empty_proof(self):
        key = self.fail_initial_capture(self.outer)
        (self.outer / ".blackboxignore").write_bytes(b"")
        # Mimic a writer that committed the version without updating the registry.
        version = self.library._vaults[key].capture(force=True)
        self.assertEqual(self.db.project(key)["snapshots"], 0)
        with self.assertRaisesRegex(ValueError, "project_overlap"):
            self.library.protect(str(self.inner))
        self.assertEqual(self.library._vaults[key].history(), [version])

    def test_repeat_failure_still_yields_scope_to_other_project(self):
        key = self.fail_initial_capture(self.outer)
        with self.assertRaisesRegex(ValueError, "UTF-8"):
            self.library.protect(str(self.outer))
        self.assertFalse(self.db.project(key)["active"])
        self.assertTrue(self.db.project(self.library.protect(str(self.inner)))["active"])

    def test_legacy_archived_zero_count_still_reserves_scope(self):
        key = self.library.protect(str(self.outer))
        self.library.deactivate(key, archive=True)
        self.db.execute("UPDATE projects SET error='protection',snapshots=0,latest=NULL,"
                        "last_saved=NULL,last_checked=NULL WHERE id=?", (key,))
        with self.assertRaisesRegex(ValueError, "project_overlap"):
            self.library.protect(str(self.inner))
        self.assertEqual(len(self.library._vaults[key].history()), 1)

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
