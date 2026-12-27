"""Verify deferred and blocking reads racing an ordinary observer transaction.

Use a deterministic gate immediately before commit. No sleeps, installed agents,
external Git, test runner subprocesses, user projects or live service transports.
"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, local
import unittest
from unittest.mock import Mock, patch

from blackbox import adapters
from blackbox.service import Service


class HistoryContentionTests(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(Path, "home", return_value=base))
        self.enterContext(patch.object(adapters, "profile_home",
                                       side_effect=lambda agent, profile=None: base / agent))
        self.enterContext(patch("blackbox.service.requires_proxy", return_value=False))
        self.enterContext(patch("blackbox.service.library_route", return_value=None))
        self.enterContext(patch("blackbox.vault.git_stamp", return_value={"available": False}))
        self.enterContext(patch("blackbox.vault.git_status", return_value={"available": False}))
        for target in ("subprocess.Popen", "socket.socket.connect", "socket.create_connection",
                       "socket.getaddrinfo", "blackbox.adapters.detect", "blackbox.scheduler.execute"):
            guard = self.enterContext(patch(target, side_effect=AssertionError(target)))
            self.addCleanup(guard.assert_not_called)
        self.root = base / "notes"
        self.root.mkdir()
        self.file = self.root / "notes.txt"
        self.file.write_bytes(b"committed")
        self.app = Service(base / "library")
        self.addCleanup(self.app.close)
        self.project = self.app.request("protect", {"root": str(self.root)})

    def test_auto_capture_defers_opted_in_polls_and_preserves_blocking_reads(self):
        projects = self.app.projects
        key = self.project["id"]
        vault = projects.vault(self.app.db.project(key))
        original = self.project["latest"]
        self.app.request("add_note", {"project": key, "text": "only after acquiring the project lock"})
        events = self.app.request("events", {"project": key})
        self.assertEqual(len(events), 1)
        deferred = {"project": key, "defer_if_busy": True, "limit": 2}
        polls = (("history", deferred), ("history", {**deferred, "saved": True}), ("events", deferred))
        real_capture, real_lock = vault._capture, projects.lock
        staged, release = Event(), Event()
        reader_context = local()
        contended = {False: Event(), True: Event()}
        pending = []

        def gate(db, reason, force):
            snapshot = real_capture(db, reason, force)
            if reason == "auto" and snapshot is not None:
                pending.append((snapshot, db.in_transaction))
                staged.set()
                if not release.wait(20):
                    raise AssertionError("Observer gate was not released")
            return snapshot

        def observe_lock(project):
            # Observe contention in the requesting thread, then hand the real
            # RLock back unchanged. The observer takes it in Projects._watch.
            lock = real_lock(project)
            reader = getattr(reader_context, "saved", None)
            if project == key and reader is not None:
                if lock.acquire(blocking=False):
                    lock.release()
                    raise AssertionError("Project lock was unexpectedly available")
                contended[reader].set()
            return lock

        def request(saved):
            reader_context.saved = saved
            return self.app.request("history", {"project": key, "saved": saved, "limit": 2})

        observer = projects._observers[key]
        with patch.object(vault, "_capture", side_effect=gate), \
             patch.object(projects, "lock", side_effect=observe_lock), \
             patch.object(observer, "due", return_value=True), \
             ThreadPoolExecutor(max_workers=5) as readers:
            try:
                self.file.write_bytes(b"second committed version")
                self.assertTrue(staged.wait(10), "No staged observer capture")
                self.assertTrue(pending[0][1], "Gate was outside the transaction")
                responses = {saved: readers.submit(request, saved) for saved in contended}
                for saved, entered in contended.items():
                    self.assertTrue(entered.wait(5), f"History did not reach the lock (saved={saved})")
                # A separate bound, query-only SQLite reader can see the earlier
                # committed snapshot even though both controller requests wait.
                self.assertEqual(vault.history(2), [original])
                with patch.object(self.app, "_project_action", side_effect=AssertionError("unexpected read")):
                    responses_now = [readers.submit(self.app.request, method, params) for method, params in polls]
                    for response in responses_now:
                        self.assertEqual(response.result(timeout=5), {"pending": True})
                self.assertTrue(all(not result.done() for result in responses.values()))
            finally:
                release.set()
            for response in responses.values():
                self.assertEqual(response.result(timeout=10), [pending[0][0], original])
        self.assertEqual(self.app.db.project(key)["snapshots"], 2)
        for method, params in polls:
            expected = events if method == "events" else [pending[0][0], original]
            self.assertEqual(self.app.request(method, params), expected)

    def test_only_boolean_true_for_timeline_reads_can_defer(self):
        key = self.project["id"]
        self.app.request("pause", {"project": key})
        args = {"project": key, "snapshot": self.project["latest"]["id"]}
        cases = (
            ("history", {"defer_if_busy": 1}, [self.project["latest"]]),
            ("history", {"defer_if_busy": "true"}, [self.project["latest"]]),
            ("events", {}, []),
            ("events", {"defer_if_busy": False}, []),
            ("files", {"defer_if_busy": True}, ["notes.txt"]),
        )
        lock = self.app.projects.lock(key)
        with ThreadPoolExecutor(max_workers=len(cases) + 1) as readers:
            with lock:
                replies = [readers.submit(self.app.request, method, args | params) for method, params, _ in cases]
                probe = readers.submit(self.app.request, "history", args | {"defer_if_busy": True})
                self.assertEqual(probe.result(timeout=5), {"pending": True})
                self.assertTrue(all(not reply.done() for reply in replies))
            for reply, (_, _, expected) in zip(replies, cases):
                self.assertEqual(reply.result(timeout=5), expected)

    def test_requested_timeout_is_bounded_without_releasing_another_threads_lock(self):
        key = self.project["id"]
        self.app.request("pause", {"project": key})
        args = {"project": key, "defer_if_busy": True}
        lock = self.app.projects.lock(key)
        with ThreadPoolExecutor(max_workers=1) as reader, lock:
            for method in ("history", "events"):
                # Observe the actual timeout argument instead of timing an OS
                # thread, which could run late on a loaded test machine.
                observed = Mock(wraps=lock)
                with patch.object(self.app.projects, "lock", return_value=observed):
                    result = reader.submit(self.app.request, method, args).result(timeout=5)
                self.assertEqual(result, {"pending": True})
                observed.acquire.assert_called_once()
                timeout = observed.acquire.call_args.kwargs["timeout"]
                self.assertGreaterEqual(timeout, 0.100)
                self.assertLessEqual(timeout, 0.150)
                observed.release.assert_not_called()

    def test_free_lock_checks_scope_and_releases_on_validation_errors(self):
        self.app.request("pause", {"project": self.project["id"]})
        for method in ("history", "events"):
            with self.assertRaisesRegex(ValueError, "^unknown_project$"):
                self.app.request(method, {"project": "0" * 32, "defer_if_busy": True})
            args = {"project": self.project["id"], "defer_if_busy": True}
            with self.assertRaisesRegex(ValueError, "^invalid_request$"):
                self.app.request(method, args | {"limit": 0})
            # A leaked RLock would allow re-entry from this thread only.
            with ThreadPoolExecutor(max_workers=1) as reader:
                actual = reader.submit(self.app.request, method, args).result(timeout=5)
            self.assertEqual(actual, [self.project["latest"]] if method == "history" else [])

    def test_bound_history_rejects_replaced_root_but_saved_history_stays_readable(self):
        key = self.project["id"]
        self.app.request("pause", {"project": key})
        self.root.rename(self.root.with_name("moved"))
        self.root.mkdir()
        self.file.write_bytes(b"unrelated")
        for args in ({"project": key}, {"project": key, "defer_if_busy": True}):
            with self.assertRaisesRegex(ValueError, "^root_changed$"):
                self.app.request("history", args)
            self.assertEqual(self.app.request("history", args | {"saved": True}), [self.project["latest"]])
