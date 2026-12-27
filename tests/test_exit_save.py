"""A synthetic, quiet observer makes the final debounce interval deterministic."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from blackbox import adapters, connections
from blackbox.adapters import _launch, _reader
from blackbox.projects import Projects
from blackbox.service import Service


class ExitSaveTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(Path, "home", return_value=self.base))
        self.enterContext(patch.object(Projects, "_watch", return_value=None))
        self.enterContext(patch("blackbox.projects.DirectoryObserver"))
        self.enterContext(patch.object(connections, "os", SimpleNamespace(environ={})))
        self.home = self.base / "codex"
        self.home.mkdir()
        for module in (adapters, _launch, _reader):
            self.enterContext(patch.object(module, "profile_home",
                                           side_effect=lambda agent, profile=None: self.base / agent))
        for name in ("subprocess.Popen", "blackbox.adapters.detect", "blackbox.adapters.build_job",
                     "blackbox.adapters.build_resume", "blackbox.connections.HTTPSConnection"):
            guard = self.enterContext(patch(name, side_effect=AssertionError(name)))
            self.addCleanup(guard.assert_not_called)
        self.data = self.base / "library"
        self.app = Service(self.data)
        self.addCleanup(lambda: self.app.close())
        self.root = self.base / "exercise"
        self.root.mkdir()
        self.file = self.root / "value.py"
        self.file.write_bytes(b"n = 1\n")
        self.key = self.app.request("protect", {"root": str(self.root)})["id"]

    def check(self):
        return self.app.request("prepare_quit", {"confirmed": True, "expires": int(time.time() * 1000) + 12000})

    def link(self):
        path = self.base / "selected.jsonl"
        row = {"type": "session_meta", "payload": {"id": str(uuid4()), "cwd": str(self.root)}}
        path.write_bytes((json.dumps(row) + "\n").encode())
        self.app.request("link_session", {"project": self.key, "confirmed": True, "log": str(path)})
        return path

    def test_last_disk_edit_is_durable_and_unchanged_quit_does_not_add_versions(self):
        self.file.write_bytes(b"n = 42\n")
        (self.root / ".env").write_bytes(b"SKIP_THIS=1\n")
        self.assertEqual(self.check(), {"checked": 1, "unconfirmed": 0})
        self.assertEqual(self.check(), {"checked": 1, "unconfirmed": 0})
        self.app.close()
        self.app = Service(self.data)
        row = self.app.db.project(self.key)
        self.assertEqual(row["snapshots"], 2)
        vault = self.app.projects.vault(row)
        files = vault.manifest(json.loads(row["latest"])["id"])
        self.assertEqual(list(files), ["value.py"])
        self.assertEqual(vault.content(files["value.py"]), b"n = 42\n")

    def test_linked_tail_is_included_once_and_unlink_stops_reading(self):
        path = self.link()
        tail = {"type": "event_msg", "payload": {"type": "user_message", "message": "Check the new edge case."}}
        with path.open("ab") as stream:
            stream.write((json.dumps(tail) + "\n").encode())
        self.assertEqual(self.check()["unconfirmed"], 0)
        self.assertEqual(self.check()["unconfirmed"], 0)
        self.assertEqual([e["text"] for e in self.app.db.events(self.key, 10)], [tail["payload"]["message"]])
        self.app.request("unlink_session", {"project": self.key})
        with patch.object(self.app.projects, "_refresh_session") as load:
            self.assertEqual(self.check()["checked"], 1)
            load.assert_not_called()

    def test_partial_final_record_does_not_count_as_a_verified_tail(self):
        path = self.link()
        pending = {"checked": 0, "unconfirmed": 1}
        saved = {"checked": 1, "unconfirmed": 0}

        def append(raw):
            with path.open("ab") as stream:
                stream.write(raw)

        def reopen():
            self.app.close()
            self.app = Service(self.data)

        with self.subTest("quit twice with an unchanged unfinished record"):
            append(b'{"type":"event_msg"')
            self.assertEqual(self.check(), pending)
            self.assertEqual(self.check(), pending)
            reopen()
            self.assertEqual(self.check(), pending)
            self.assertFalse(self.app.db.events(self.key, 10))
            append(b',"payload":{"type":"user_message","message":"Original goal"}}\n')
            self.assertEqual(self.check(), saved)
            self.assertEqual([e["text"] for e in self.app.db.events(self.key, 10)], ["Original goal"])

        with patch("blackbox.adapters._events.MAX_EVENTS", 3):
            with self.subTest("old entries clipped but the last record was complete"):
                for index in range(4):
                    append((json.dumps({"type": "event_msg", "payload": {
                        "type": "agent_message", "message": f"step {index}"}}) + "\n").encode())
                self.assertEqual(self.check(), saved)
                self.assertTrue(self.app.projects.public(self.app.db.project(self.key), "en")["session_partial"])
                reopen()
                self.assertEqual(self.check(), saved)

            with self.subTest("observer saw a split UTF-8 record before quit"):
                tail = '{"type":"event_msg","payload":{"type":"user_message","message":"完成"}}'.encode()
                split = tail.index("完".encode()) + 1
                append(tail[:split])
                self.app.projects._refresh_session(self.app.db.project(self.key))
                self.assertEqual(self.check(), pending)
                self.assertEqual(self.check(), pending)
                append(tail[split:])
                self.assertEqual(self.check(), saved)
                self.assertEqual(self.check(), saved)
                messages = [event["text"] for event in self.app.db.events(self.key, 10)]
                self.assertEqual(messages.count("完成"), 1)

            with self.subTest("older partial capture lacks proof until refreshed"):
                self.app.db.execute("DELETE FROM meta WHERE name=?", ("complete_session_tail/" + self.key,))
                reopen()
                self.assertEqual(self.check(), pending)
                append(b"\n")
                self.assertEqual(self.check(), saved)

    def test_pause_and_archive_exclude_even_a_stale_list_entry(self):
        self.link()
        for archived in (False, True):
            self.app.projects.deactivate(self.key, archive=archived)
            with patch.object(self.app.db, "projects", return_value=[{"id": self.key}]), \
                    patch.object(self.app.projects, "profile") as profile, \
                    patch.object(self.app.projects, "capture") as capture, \
                    patch.object(self.app.projects, "_refresh_session") as load:
                self.assertEqual(self.check(), {"checked": 0, "unconfirmed": 0})
                for guard in (profile, capture, load):
                    guard.assert_not_called()

    def test_replaced_folder_is_not_read_as_the_old_checkout(self):
        self.root.rename(self.base / "original")
        self.root.mkdir()
        self.file.write_bytes(b"unrelated = 1\n")
        with patch("blackbox.vault.Vault.capture") as capture:
            self.assertEqual(self.check(), {"checked": 0, "unconfirmed": 1})
            capture.assert_not_called()
        self.assertEqual(self.app.db.project(self.key)["snapshots"], 1)

    def test_replaced_profile_does_not_authorize_a_new_capture_or_log(self):
        self.link()
        self.home.rename(self.base / "old-profile")
        self.home.mkdir()
        with patch.object(self.app.projects, "capture") as capture, \
                patch.object(self.app.projects, "_refresh_session") as read:
            self.assertEqual(self.check()["unconfirmed"], 1)
            capture.assert_not_called()
            read.assert_not_called()

    def test_expiry_and_private_action_confirmation_precede_any_new_read(self):
        with patch.object(self.app.db, "projects") as lookup:
            for params in ({}, {"confirmed": 1}, {"confirmed": True, "expires": 1},
                           {"confirmed": True, "expires": True},
                           {"confirmed": True, "expires": 2**52, "project": self.key}):
                with self.assertRaises(ValueError):
                    self.app.request("prepare_quit", params)
            lookup.assert_not_called()
        clock = SimpleNamespace(time=time.time, monotonic=Mock(side_effect=[0, 0, 0, 11]))
        with patch("blackbox.projects.time", clock), patch.object(self.app.projects, "capture") as capture:
            self.assertEqual(self.check(), {"checked": 0, "unconfirmed": 1})
            capture.assert_not_called()

    def test_busy_project_is_reported_without_waiting_for_an_unbounded_lock(self):
        lock = Mock()
        lock.acquire.return_value = False
        with patch.object(self.app.projects, "lock", return_value=lock), \
                patch.object(self.app.projects, "capture") as capture:
            self.assertEqual(self.check(), {"checked": 0, "unconfirmed": 1})
            self.assertLessEqual(lock.acquire.call_args.kwargs["timeout"], 0.5)
            lock.release.assert_not_called()
            capture.assert_not_called()

    def test_one_unavailable_scope_does_not_hide_a_good_save_or_expose_details(self):
        second = self.base / "exercise-two"
        second.mkdir()
        other = self.app.request("protect", {"root": str(second)})["id"]
        (second / "new.py").write_bytes(b"n = 2\n")
        capture = self.app.projects.capture

        def save(row, reason):
            if row["id"] == self.key:
                raise OSError("Synthetic unavailable volume")
            return capture(row, reason)

        with patch.object(self.app.projects, "capture", side_effect=save):
            self.assertEqual(self.check(), {"checked": 1, "unconfirmed": 1})
        self.assertEqual(self.app.db.project(other)["snapshots"], 2)

    def test_common_close_and_interrupted_cleanup_do_not_read_projects(self):
        for clean in (True, False):
            with patch.object(self.app.projects, "prepare_quit") as check, \
                    patch.object(self.app.projects, "capture") as capture:
                self.app.close(clean=clean)
                check.assert_not_called()
                capture.assert_not_called()
            if clean:
                self.app = Service(self.data)
