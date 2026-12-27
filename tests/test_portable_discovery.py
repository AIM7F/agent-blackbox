"""Synthetic installation and account locations only. Never launch a provider."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from blackbox import adapters, projects
from blackbox.adapters import _launch
from blackbox.storage import Registry


class PortableDiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.home = self.base / "Test account 用户"
        self.cwd = self.base / "runtime"
        self.source = self.home / "Project 工程"
        self.source.mkdir(parents=True)
        self.cwd.mkdir()
        (self.source / "draft.txt").write_text("initial", encoding="utf-8")
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        self.enterContext(patch.object(Path, "cwd", return_value=self.cwd))
        self.enterContext(patch.dict(os.environ, dict.fromkeys(_launch._CONFIG.values(), "")))
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("child process")))
        self.enterContext(patch.object(projects.Projects, "_watch", return_value=None))
        self.enterContext(patch.object(projects, "DirectoryObserver"))
        self.db = Registry(self.base / "library")
        self.addCleanup(self.db.close)
        self.library = projects.Projects(self.base / "library", self.db)
        self.addCleanup(self.library.close)

    def test_no_installed_tools_and_unrelated_invalid_selectors(self):
        os.environ.update(CLAUDE_CONFIG_DIR="profiles/office", GEMINI_CLI_HOME="//unused.invalid/share")
        with patch.object(_launch, "_locations", return_value=[]), \
             patch.object(Path, "resolve", side_effect=AssertionError("resolved a profile")), \
             patch.object(Path, "open", side_effect=AssertionError("opened a profile")):
            found = {row["id"]: row for row in adapters.detect()}
        self.assertFalse(any(row["available"] for row in found.values()))
        self.assertEqual({k for k, v in found.items() if v["default_profile_valid"]},
                         {"codex", "antigravity"})
        key = self.library.protect(str(self.source))
        self.assertEqual(self.library.root(self.db.project(key)), self.source)
        self.assertEqual(self.db.project(key)["snapshots"], 1)
        self.assertFalse((self.home / ".codex").exists())
        self.library.deactivate(key)
        self.library.activate(key)
        self.assertTrue(self.db.project(key)["active"])

    def test_disabled_default_does_not_authorize_a_fallback_but_named_is_still_usable(self):
        named = self.base / "Independent"
        named.mkdir()
        self.library.add_profile("codex", "Work", str(named))
        os.environ["CODEX_HOME"] = "profiles/invalid"
        with patch.object(_launch, "_resolve", return_value=["example-cli"]):
            codex = next(a for a in adapters.detect() if a["id"] == "codex")
            self.assertTrue(codex["available"])
            self.assertFalse(codex["default_profile_valid"])
            with self.assertRaisesRegex(ValueError, "^invalid_directory$"):
                adapters.build_job("codex", self.source, "Do work")
            with self.assertRaisesRegex(ValueError, "^invalid_directory$"):
                self.library.protect(str(self.source))
            key = self.library.protect(str(self.source), "codex", str(named))
            selected = self.library.profile(self.db.project(key))
            self.assertEqual(selected, named)
            spec = adapters.build_job("codex", self.source, "Do work", selected)
            self.assertEqual(spec["env"], {"CODEX_HOME": str(named)})
        self.assertEqual(os.environ["CODEX_HOME"], "profiles/invalid")

    def test_old_directory_remains_reserved_if_default_becomes_invalid(self):
        old = self.base / "Design tools"
        old.mkdir()
        os.environ["CLAUDE_CONFIG_DIR"] = str(old)
        key = self.library.protect(str(self.source), "claude")
        before = self.db.project(key)
        os.environ["CLAUDE_CONFIG_DIR"] = "profiles/office"
        with self.assertRaisesRegex(ValueError, "^invalid_directory$"):
            self.library.profile(before, confirmed=True)
        self.assertEqual(self.db.project(key), before)
        for possible in (old, self.home / ".claude", self.home / "profiles/office",
                         self.cwd / "profiles/office", self.base / "other/profiles/office/logs"):
            with self.subTest(path=possible), self.assertRaisesRegex(ValueError, "^overlap$"):
                self.library.check_profile_scopes(possible)
        self.library.check_profile_scopes(self.home / "profiles/personal")
        os.environ["CLAUDE_CONFIG_DIR"] = str(old)
        self.assertIsNone(self.library.profile(before))

        # A valid switch must retain exactly the same boundaries. Exercise
        # the real export/rescue gate without creating a second service.
        from blackbox.service import Service

        gate = Service.__new__(Service)
        gate.data, gate.db, gate.projects = self.library.data, self.db, self.library
        replacement = self.base / "Different tools"
        replacement.mkdir()
        os.environ["CLAUDE_CONFIG_DIR"] = str(replacement)
        with self.assertRaisesRegex(ValueError, "^profile_changed$"):
            self.library.profile(before, confirmed=True)
        with self.assertRaisesRegex(ValueError, "^overlap$"):
            self.library.add_profile("codex", "Not the original provider", str(old))
        with self.assertRaisesRegex(ValueError, "^overlap$"):
            self.library.protect(str(old), "gemini")
        with self.assertRaisesRegex(ValueError, "^rescue_destination$"):
            gate._check_rescue_folder(old, old / "summary.json")
        other = self.library.protect(str(self.source), "codex")
        with patch.object(adapters, "read_session", side_effect=AssertionError("opened another account")), \
             self.assertRaisesRegex(ValueError, "^session_profile_mismatch$"):
            self.library.link(self.db.project(other), old / "ordinary.jsonl")
        moved = old.rename(self.base / "Moved tools")
        child = moved / "notes"
        child.mkdir()
        for candidate in (moved, child):
            with self.subTest(renamed=candidate.name):
                with self.assertRaisesRegex(ValueError, "^overlap$"):
                    self.library.add_profile("codex", "Foreign", str(candidate))
                with patch.object(adapters, "read_session", side_effect=AssertionError("opened moved account")), \
                     self.assertRaisesRegex(ValueError, "^session_profile_mismatch$"):
                    self.library.link(self.db.project(other), candidate / "ordinary.jsonl")
        self.assertFalse(self.db.rows("SELECT 1 FROM profiles"))
        with self.assertRaisesRegex(ValueError, "^overlap$"):
            self.library.protect(str(child), "gemini")
        with self.assertRaisesRegex(ValueError, "^rescue_destination$"):
            gate._check_rescue_folder(child, child / "recovered")
        gate._check_rescue_folder(self.home, self.home / "unrelated")
        self.assertEqual(self.db.project(key), before)

    def test_relative_subtree_created_later_is_not_captured(self):
        os.environ["CLAUDE_CONFIG_DIR"] = "profiles/office"
        (self.source / "profiles/public").mkdir(parents=True)
        key = self.library.protect(str(self.source))
        (self.source / "profiles/office").mkdir(parents=True)
        with self.assertRaisesRegex(ValueError, "^overlap$"):
            self.library.root(self.db.project(key))
        self.assertEqual(self.db.project(key)["snapshots"], 1)

    def test_other_agent_can_link_native_session_and_add_independent_profile(self):
        os.environ["GEMINI_CLI_HOME"] = "profiles/office"
        profile = self.home / "profiles/office/tools"
        profile.mkdir(parents=True)
        self.library.add_profile("codex", "Team", str(profile))
        self.library.check_profile_scopes(self.home / "profiles/office/src")
        with self.assertRaisesRegex(ValueError, "^overlap$"):
            self.library.check_profile_scopes(self.home / "profiles/office/.gemini/tmp")
        key = self.library.protect(str(self.source), "codex", str(profile))
        session = str(uuid4())
        log = profile / "sessions" / f"rollout-local-{session}.jsonl"
        log.parent.mkdir()
        rows = [
            {"type": "session_meta", "payload": {"id": session, "cwd": str(self.source)}},
            {"type": "event_msg", "payload": {"type": "user_message", "message": "Continue"}},
        ]
        log.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
        self.library.link(self.db.project(key), log)
        self.assertTrue(self.db.project(key)["session_native"])

    def test_homebrew_search_is_a_fallback_only_and_never_used_for_agy(self):
        preferred = self.base / "Explicit toolchain"
        with patch.object(_launch.sys, "platform", "darwin"), \
             patch.object(os, "get_exec_path", return_value=[str(preferred)]), \
             patch.dict(os.environ, {}, clear=True):
            self.assertEqual(list(_launch._locations())[-3:],
                             [preferred, Path("/opt/homebrew/bin"), Path("/usr/local/bin")])
            self.assertEqual(list(_launch._locations(path_only=True)), [preferred])
