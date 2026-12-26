"""Offline account/append continuity checks. Only generated files, no CLI discovery."""
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from blackbox import adapters
from blackbox.adapters import _reader
from blackbox.projects import Projects
from blackbox.storage import Registry


class CodexBindings(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.home, self.root, self.data = base / "home", base / "project", base / "data"
        self.home.mkdir()
        self.root.mkdir()
        self.config = self.home / "codex"
        (self.config / "sessions").mkdir(parents=True)
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        for module in (adapters, _reader):
            self.enterContext(patch.object(module, "profile_home", side_effect=lambda agent, profile=None:
                                           Path(profile) if profile else self.home / agent))
        self.enterContext(patch("blackbox.projects.DirectoryObserver"))
        self.enterContext(patch.object(Projects, "_watch"))
        self.enterContext(patch.object(Projects, "capture"))
        self.launch = self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("offline only")))
        self.enterContext(patch.object(adapters, "build_resume", side_effect=AssertionError("no agent")))
        self._open()
        self.addCleanup(self._close)
        self.key = self.projects.protect(str(self.root))
        self.sid = str(uuid4())
        self.owner = {"creator_account_id": "fixture-account-" + uuid4().hex,
                      "creator_user_id": "fixture-user-" + uuid4().hex}

    def _open(self):
        self.db = Registry(self.data)
        self.projects = Projects(self.data, self.db)

    def _close(self):
        self.projects.close()
        self.db.close()

    def row(self):
        return self.db.project(self.key)

    def texts(self):
        return [row["text"] for row in self.db.context_events(self.key)]

    @staticmethod
    def event(text):
        return (json.dumps({"type": "event_msg", "payload": {"type": "user_message",
                             "message": text}}) + "\n").encode()

    def write(self, text="original", owner=None, sid=None, tail=b""):
        sid = sid or self.sid
        meta = {"id": sid, "cwd": str(self.root), **(self.owner if owner is None else owner)}
        path = self.config / "sessions" / f"rollout-fixture-{sid}.jsonl"
        path.write_bytes((json.dumps({"type": "session_meta", "payload": meta}) + "\n").encode()
                         + self.event(text) + tail)
        return path

    def test_same_file_same_uuid_new_owner_cannot_enter_history(self):
        log = self.write()
        before = log.stat().st_ino
        self.projects.link(self.row(), log)
        for owner in [{**self.owner, "creator_account_id": "other"},
                      {**self.owner, "creator_user_id": "different-user"}, {}]:
            self.write("unapproved", owner)
            self.assertEqual(before, log.stat().st_ino)
            self.projects._refresh_session(self.row())
            self.assertEqual(self.row()["session_error"], "session_changed")
            self.assertFalse(self.row()["session_native"])
            with self.assertRaisesRegex(ValueError, "native_unavailable"):
                self.projects.native_resume(self.row())
            self.assertEqual(self.texts(), ["original"])
        self.launch.assert_not_called()

    def test_unchanged_or_rejected_file_is_not_reparsed(self):
        log = self.write(owner={})
        self.projects.link(self.row(), log)
        with patch.object(adapters, "read_session", wraps=adapters.read_session) as read:
            self.projects._refresh_session(self.row())
            read.assert_not_called()
            self.write("replacement without account metadata", {})
            for _ in range(4):
                self.projects._refresh_session(self.row())
            self.assertEqual(read.call_count, 1)
        self.assertEqual(self.row()["session_error"], "session_changed")
        self.assertEqual(self.texts(), ["original"])

    def test_resume_rechecks_even_before_next_observer_tick(self):
        log = self.write()
        self.projects.link(self.row(), log)
        self.write("rewritten")
        with self.assertRaisesRegex(ValueError, "session_changed"):
            self.projects.native_resume(self.row())
        self.assertFalse(self.row()["session_native"])
        self.assertEqual(self.texts(), ["original"])
        self.launch.assert_not_called()

    def test_append_including_partial_json_survives_reopen_without_persisting_identifiers(self):
        event = self.event("continued")
        log = self.write(tail=event[:23])
        self.projects.link(self.row(), log)
        parsed = json.dumps(adapters.read_session("codex", log, self.root))
        self._close()
        self._open()
        with log.open("ab") as stream:
            stream.write(event[23:])
        self.projects._refresh_session(self.row())
        self.assertEqual(self.texts(), ["original", "continued"])
        self.assertTrue(self.row()["session_native"])
        self.assertFalse(self.row()["session_error"])
        for value in self.owner.values():
            self.assertNotIn(value, parsed)
            for file in self.data.glob("library.sqlite*"):
                self.assertNotIn(value.encode(), file.read_bytes())

    def test_unlink_and_another_session_do_not_remove_known_owner(self):
        self.projects.link(self.row(), self.write())
        self.projects.unlink(self.key)
        for owner in ({"creator_account_id": self.owner["creator_account_id"]},
                      {**self.owner, "creator_user_id": "someone-else"},
                      {**self.owner, "creator_account_id": "other"}, {}):
            log = self.write("unapproved", owner, str(uuid4()))
            with self.assertRaisesRegex(ValueError, "session_profile_mismatch"):
                self.projects.link(self.row(), log)
            self.assertIsNone(self.row()["session_id"])
            self.assertEqual(self.texts(), ["original"])
        self.projects.link(self.row(), self.write("approved", sid=str(uuid4())))
        self.assertEqual(self.texts(), ["original", "approved"])

    def test_legacy_library_preserves_events_and_waits_for_explicit_reselection(self):
        log = self.write()
        self.projects.link(self.row(), log)
        self._close()
        db = sqlite3.connect(self.data / "library.sqlite")
        try:
            db.execute("DROP TABLE codex_bindings")
            db.commit()
        finally:
            db.close()
        self._open()
        with log.open("ab") as stream:
            stream.write(self.event("after upgrade"))
        with patch.object(adapters, "read_session", side_effect=AssertionError("no consent")):
            self.projects._refresh_session(self.row())
        self.assertFalse(self.row()["session_native"])
        self.assertEqual(self.row()["session_error"], "session_changed")
        self.assertEqual(self.texts(), ["original"])
        self.projects.link(self.row(), log)
        self.assertTrue(self.row()["session_native"])
        self.assertEqual(self.texts(), ["original", "after upgrade"])
