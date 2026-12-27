"""End-to-end storage and restore tests use disposable folders and real SQLite files."""

from concurrent.futures import ThreadPoolExecutor
import errno
import hashlib
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zlib

from blackbox.vault import RescueVault, Vault, _SPACE_FLOOR, _SPACE_MARGIN, validate_path
from blackbox.vault_io import ProjectFiles
from blackbox.vault_paths import MAX_FILE_BYTES, TEMP_PREFIX


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class ProjectTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root = self.base / "demo project"
        self.root.mkdir()
        self.store = self.base / "private store"
        self.vault = Vault(self.root, self.store)

    def write(self, relative, content):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return path

    def db(self):
        db = sqlite3.connect(self.store / "vault.sqlite3")
        self.addCleanup(db.close)
        return db

    def restore(self, snap, select=None):
        changes = self.vault.diff(snap["id"])
        expected = {d["path"]: d["before"] for d in changes if select is None or d["path"] in select}
        return self.vault.restore(snap["id"], list(expected), expected)

    def rescue(self):
        info = self.root.stat()
        return RescueVault(self.store, os.path.normcase(str(self.root)), str(info.st_dev), str(info.st_ino))

    def test_policy_six_rechecks_both_cached_values_and_skips_on_first_save(self):
        ordinary = b"const token = process.env.GITHUB_TOKEN;\n"
        fallback = b"const token = process.env.EXAMPLE || 'SyntheticOnly';\n"
        for name, data in (("ordinary.js", ordinary), ("fallback.js", fallback)):
            file = self.write(name, data)
            old_time = file.stat().st_mtime - 300
            os.utime(file, (old_time, old_time))
        # Reproduce policy five's decisions for both files without reading
        # environment variables or changing the application's stored data.
        with patch("blackbox.vault._CACHE_POLICY", b"source-policy-5\0"), \
             patch("blackbox.vault_paths.contains_secret", side_effect=lambda text: "GITHUB_TOKEN" in text):
            old = self.vault.capture()
            self.assertEqual(self.vault.manifest(old["id"]), {"fallback.js": sha(fallback)})
        entries = self.db().execute("SELECT verified_at FROM cache").fetchall()
        self.assertEqual(len(entries), 2)
        self.assertTrue(all(row[0] > 0 for row in entries))
        fresh = self.vault.capture()
        self.assertIsNotNone(fresh)
        self.assertEqual(self.vault.manifest(fresh["id"]), {"ordinary.js": sha(ordinary)})
        self.assertEqual((self.root / "fallback.js").read_bytes(), fallback)
        self.assertEqual((self.root / "ordinary.js").read_bytes(), ordinary)

    def test_case_rename_cannot_be_selected_as_a_deletion(self):
        original = self.write("ReadMe.txt", b"same notes")
        snapshot = self.vault.capture()
        renamed = original.rename(self.root / "readme.txt")
        with patch.object(ProjectFiles, "write", side_effect=AssertionError("unexpected write")):
            with self.assertRaisesRegex(ValueError, "snapshot_alias"):
                self.vault.diff(snapshot["id"])
            with self.assertRaisesRegex(ValueError, "snapshot_alias"):
                self.vault.preview(snapshot["id"], renamed.name)
            with self.assertRaisesRegex(ValueError, "snapshot_alias"):
                self.vault.restore(snapshot["id"], [renamed.name], {renamed.name: sha(b"same notes")})
        self.assertEqual(renamed.read_bytes(), b"same notes")
        self.assertEqual(self.vault.history(), [snapshot])

    def test_directory_and_unicode_aliases_do_not_erase_a_subtree(self):
        old = self.write("caf\u00e9/src.py", b"old")
        snapshot = self.vault.capture()
        moved = old.parent.rename(self.root / "cafe\u0301")
        new = moved / "work.py"
        new.write_bytes(b"new")
        current_name = new.relative_to(self.root).as_posix()
        with self.assertRaisesRegex(ValueError, "snapshot_alias"):
            self.vault.diff(snapshot["id"])
        with self.assertRaisesRegex(ValueError, "snapshot_alias"):
            self.vault.restore(snapshot["id"], [current_name], {current_name: sha(b"new")})
        self.assertEqual(new.read_bytes(), b"new")

    def test_rescue_after_moving_original_preserves_every_eligible_byte(self):
        body = "Saved notes.\r\n".encode("utf-16")
        self.write("src/info.md", body)
        self.write(".env", b"omitted")
        for index in range(41):
            self.write(f"notes/{index}.txt", b"")
        (self.root / "empty").mkdir()
        snapshot = self.vault.capture()
        history = self.rescue()
        expected = self.vault.manifest(snapshot["id"])
        prior = (self.store / "vault.sqlite3").read_bytes()
        moved = self.root.rename(self.base / "moved")
        with self.assertRaises(FileNotFoundError):
            self.vault.history()
        self.assertEqual(history.history(1), [snapshot])
        self.assertEqual(history.history(1, offset=1), [])
        self.assertEqual(history.manifest(snapshot["id"]), expected)
        parent = self.base / "new home"
        parent.mkdir()
        preview = history.preview(snapshot["id"], parent)
        self.assertEqual(list(parent.iterdir()), [])
        self.assertEqual(preview["files"], 42)
        self.assertEqual(preview["bytes"], len(body))
        self.assertEqual(preview["skipped"], 1)
        self.assertEqual(preview["policy_skipped"], 0)
        self.assertEqual(len(preview["paths"]), 40)
        self.assertEqual(preview["paths_omitted"], 2)
        receipt = history.save_as(snapshot["id"], parent, preview.pop("proof"))
        self.assertEqual(receipt, preview)
        output = Path(receipt["destination"])
        self.assertEqual(output.parent, parent)
        self.assertTrue((output / "empty").is_dir())
        self.assertEqual({p.relative_to(output).as_posix(): sha(p.read_bytes())
                          for p in output.rglob("*") if p.is_file()}, expected)
        self.assertFalse(self.root.exists())
        self.assertEqual((moved / "src/info.md").read_bytes(), body)
        self.assertEqual((self.store / "vault.sqlite3").read_bytes(), prior)
        self.assertEqual(list(parent.iterdir()), [output])

    def test_saved_preview_never_opens_a_missing_or_replaced_project(self):
        text = "原稿\r\n" + "a" * (128 * 1024)
        raw = text.encode("utf-16")
        self.write("src/file.txt", raw)
        self.write("empty.py", b"")
        first = self.vault.capture()["id"]
        self.write("src/file.txt", b"later")
        latest = self.vault.capture()["id"]
        archive = self.rescue()
        prior = (self.store / "vault.sqlite3").read_bytes()
        self.root.rename(self.base / "moved")
        original_stat = Path.stat

        def only_archive(path, *args, **kwargs):
            if path.is_relative_to(self.root):
                raise AssertionError("inspected the working tree")
            return original_stat(path, *args, **kwargs)

        for replaced in (False, True):
            if replaced:
                self.write("src/file.txt", b"another project")
            with patch.object(Path, "stat", only_archive), \
                 patch.object(ProjectFiles, "read", side_effect=AssertionError("read working file")), \
                 patch.object(Vault, "_recover", side_effect=AssertionError("replayed journal")):
                saved = archive.preview_file(first, "src/file.txt")
                self.assertEqual(saved, {
                    "path": "src/file.txt", "before": None, "before_hash": None,
                    "after": text[:128 * 1024], "after_hash": sha(raw),
                    "truncated": True, "binary": False,
                })
                empty = archive.preview_file(first, "empty.py")
                self.assertEqual(empty["after"], "")
                self.assertFalse(empty["truncated"])
                self.assertEqual(archive.preview_file(latest, "src/file.txt")["after"], "later")
            self.assertEqual(self.root.exists(), replaced)
        self.assertEqual((self.root / "src/file.txt").read_bytes(), b"another project")
        self.assertEqual((self.store / "vault.sqlite3").read_bytes(), prior)

    def test_saved_preview_refuses_unverified_or_out_of_scope_files(self):
        self.write("readme.md", b"stored")
        identifier = self.vault.capture()["id"]
        archive = self.rescue()
        for key, name in ((identifier, "README.md"), (identifier, "../readme.md"),
                          (identifier, "absent"), (identifier, ".env"), ("other", "readme.md")):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "^rescue_unavailable$"):
                archive.preview_file(key, name)
        db = self.db()
        with db:
            db.execute("UPDATE blocks SET compressed=?", (zlib.compress(b"edited"),))
        with self.assertRaisesRegex(ValueError, "^rescue_unavailable$"):
            archive.preview_file(identifier, "readme.md")

    def test_rescue_does_not_overwrite_occupied_destination_or_follow_relocated_project(self):
        self.write("source.py", b"print(1)")
        first = self.vault.capture()
        second = self.vault.capture(force=True)
        history = self.rescue()
        parent = self.base / "chosen"
        parent.mkdir()
        preview = history.preview(first["id"], parent)
        proof = preview["proof"]
        with self.assertRaisesRegex(ValueError, "rescue_stale"):
            history.save_as(second["id"], parent, proof)
        with self.assertRaisesRegex(ValueError, "rescue_stale"):
            history.save_as(first["id"], self.base, proof)
        with self.assertRaisesRegex(ValueError, "rescue_stale"):
            history.save_as(first["id"], parent, "")
        self.assertEqual(list(parent.iterdir()), [])
        moved = self.root.rename(self.base / "relocated")
        for forbidden in (moved, self.root, self.store, self.base / ".."):
            with self.assertRaisesRegex(ValueError, "rescue_destination"):
                history.preview(first["id"], forbidden)
        occupied = Path(preview["destination"])
        occupied.mkdir()
        marker = occupied / "local.txt"
        marker.write_bytes(b"untouched")
        with self.assertRaisesRegex(ValueError, "rescue_destination"):
            history.save_as(first["id"], parent, proof)
        self.assertEqual(list(occupied.iterdir()), [marker])
        self.assertEqual(marker.read_bytes(), b"untouched")

    def test_rescue_checks_binding_and_all_blocks_before_creating_output(self):
        self.write("first.py", b"first")
        self.write("last.py", b"last")
        snap = self.vault.capture()
        wrong = RescueVault(self.store, os.path.normcase(str(self.root)), "0", "0")
        with self.assertRaisesRegex(ValueError, "rescue_unavailable"):
            wrong.history()
        target = self.base / "new"
        target.mkdir()
        history = self.rescue()
        preview = history.preview(snap["id"], target)
        with patch("blackbox.vault._content", side_effect=[b"first", ValueError("invalid")]):
            with self.assertRaisesRegex(ValueError, "rescue_unavailable"):
                history.save_as(snap["id"], target, preview["proof"])
        with patch("blackbox.vault.shutil.disk_usage", return_value=SimpleNamespace(free=0)):
            with self.assertRaises(OSError) as caught:
                history.save_as(snap["id"], target, preview["proof"])
            self.assertEqual(caught.exception.errno, errno.ENOSPC)
        self.assertEqual(list(target.iterdir()), [])

    def test_rescue_reads_latest_committed_wal_and_never_checkpoints_source(self):
        history = self.rescue()
        target = self.base / "restore"
        target.mkdir()

        def fingerprint():
            return {p.name: sha(p.read_bytes()) for p in self.store.glob("vault.sqlite3*")}

        with self.vault._open(write=True) as db:
            self.write("active.py", b"value = 1")
            with db:
                snapshot = self.vault._capture(db, "manual", True)
            original = fingerprint()
            self.assertGreater((self.store / "vault.sqlite3-wal").stat().st_size, 0)
            self.assertEqual(history.history(1), [snapshot])
            preview = history.preview(snapshot["id"], target)
            receipt = history.save_as(snapshot["id"], target, preview["proof"])
            self.assertEqual((Path(receipt["destination"]) / "active.py").read_bytes(), b"value = 1")
            self.assertEqual(fingerprint(), original)
            self.assertEqual(list(self.base.glob(".vault-read-*")), [])

    def test_rescue_waits_for_background_capture_and_can_publish_while_active(self):
        history = self.rescue()
        self.write("example.py", b"old")
        self.vault.capture()
        parent = self.base / "new"
        parent.mkdir()
        self.write("example.py", b"current work")
        started = threading.Event()

        def prepare(key):
            started.set()
            return history.preview(key, parent)

        with ThreadPoolExecutor(max_workers=1) as pool:
            with self.vault._open(write=True) as db:
                with db:
                    current = self.vault._capture(db, "auto", False)
                    pending = pool.submit(prepare, current["id"])
                    self.assertTrue(started.wait(5))
                    self.assertFalse(pending.done())
            plan = pending.result(timeout=10)
        # A newer, unrelated checkpoint does not invalidate the reviewed snapshot.
        self.write("extra.py", b"later work")
        self.vault.capture()
        receipt = history.save_as(current["id"], parent, plan["proof"])
        output = Path(receipt["destination"])
        self.assertEqual((output / "example.py").read_bytes(), b"current work")
        self.assertFalse((output / "extra.py").exists())
        self.assertEqual((self.root / "extra.py").read_bytes(), b"later work")

    def test_rescue_empty_archive_and_changed_parent_are_refused(self):
        history = self.rescue()
        self.write("photo.jpg", b"image fixture")
        snap = self.vault.capture()
        parent = self.base / "new"
        parent.mkdir()
        with self.assertRaisesRegex(ValueError, "rescue_empty"):
            history.preview(snap["id"], parent)
        self.write("src/entry.txt", b"data")
        latest = self.vault.capture()
        checked = history.preview(latest["id"], parent)
        previous = parent.rename(self.base / "previous")
        parent.mkdir()
        with self.assertRaisesRegex(ValueError, "rescue_stale"):
            history.save_as(latest["id"], parent, checked["proof"])
        self.assertEqual(list(previous.iterdir()), [])
        self.assertEqual(list(parent.iterdir()), [])

    def test_rescue_refuses_unreviewed_files_before_publication(self):
        self.write("entry.txt", b"project")
        snap = self.vault.capture()
        parent = self.base / "new"
        parent.mkdir()
        history = self.rescue()
        plan = history.preview(snap["id"], parent)
        original = ProjectFiles.write

        def include_other_note(files, *args):
            original(files, *args)
            (files.root / "other.txt").write_bytes(b"keep me")

        with patch.object(ProjectFiles, "write", include_other_note):
            with self.assertRaisesRegex(ValueError, "rescue_incomplete"):
                history.save_as(snap["id"], parent, plan["proof"])
        self.assertFalse(Path(plan["destination"]).exists())
        staging = Path(plan["destination"] + ".incomplete")
        self.assertEqual((staging / "other.txt").read_bytes(), b"keep me")
        self.assertEqual((self.root / "entry.txt").read_bytes(), b"project")

    def test_incremental_history_and_sparse_storage(self):
        self.assertEqual(self.vault.history(), [])
        self.assertIsNone(self.vault.status()["latest"])
        # Only stable stamps are eligible for zero-byte warm scans.
        for name in ("one.py", "two.py"):
            file = self.write(name, b"old")
            saved = file.stat().st_mtime - 10
            os.utime(file, (saved, saved))
        (self.root / "empty").mkdir()
        initial = self.vault.capture("protect")
        self.assertEqual(self.vault.directories(initial["id"]), ["empty"])
        self.assertEqual(initial["changes"], 2)
        with patch("blackbox.vault.git_status", side_effect=AssertionError("poll invoked Git")):
            with patch("blackbox.vault.read_regular", side_effect=AssertionError("poll read content")):
                self.assertIsNone(self.vault.capture())
        self.assertIsNotNone(self.vault.capture(force=True))
        self.write("two.py", b"updated")
        latest = self.vault.capture()
        self.assertEqual(latest["changes"], 1)
        self.assertEqual(latest["paths"], ["two.py"])
        self.assertEqual(self.vault.history(1), [latest])
        self.assertEqual(self.vault.manifest(initial["id"])["two.py"], sha(b"old"))
        self.assertEqual(self.vault.manifest(latest["id"])["two.py"], sha(b"updated"))
        with self.vault.reader() as read:
            self.assertEqual(read(sha(b"updated")), b"updated")
        db = self.db()
        self.assertEqual(db.execute("SELECT count(*) FROM versions").fetchone()[0], 3)
        self.assertEqual(db.execute("SELECT count(*) FROM blocks").fetchone()[0], 2)
        self.assertEqual(db.execute("SELECT count(*) FROM coverage").fetchone()[0], 1)
        self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")

    def test_rapid_same_stamp_replacement_is_checked_on_the_next_poll_then_cacheable(self):
        path = self.write("fresh.py", b"aaaa")
        modified = path.stat().st_mtime
        # Model a coarse clock on every platform, even where ctime tracks edits.
        with patch("blackbox.vault.stamp", return_value="indistinguishable"):
            with patch("blackbox.vault.time.time", return_value=modified):
                a = self.vault.capture()
                path.write_bytes(b"bbbb")
                os.utime(path, (modified, modified))
                b = self.vault.capture()
                self.assertIsNotNone(b)
                path.write_bytes(b"cccc")
                os.utime(path, (modified, modified))
            with patch("blackbox.vault.time.time", return_value=modified + 8):
                c = self.vault.capture()
                self.assertIsNotNone(c)
                path.write_bytes(b"dddd")
                os.utime(path, (modified, modified))
            with patch("blackbox.vault.time.time", return_value=modified + 16):
                d = self.vault.capture()
                self.assertIsNotNone(d)
                self.assertIsNone(self.vault.capture())  # settle the repeated stamp
                with patch("blackbox.vault.read_regular", side_effect=AssertionError("stable file reread")):
                    self.assertIsNone(self.vault.capture())
        for snapshot, data in ((a, b"aaaa"), (b, b"bbbb"), (c, b"cccc"), (d, b"dddd")):
            self.assertEqual(self.vault.manifest(snapshot["id"])["fresh.py"], sha(data))
        self.assertEqual(self.vault.history(4), [d, c, b, a])

    def test_staggered_recheck_catches_restored_timestamp(self):
        path = self.write("same.txt", b"aaaa")
        saved = path.stat().st_mtime - 10
        os.utime(path, (saved, saved))
        with patch("blackbox.vault.stamp", return_value="unchanged"):
            self.vault.capture()
            first = path.stat()
            path.write_bytes(b"bbbb")
            os.utime(path, ns=(first.st_atime_ns, first.st_mtime_ns))
            self.assertIsNone(self.vault.capture())
            with patch("blackbox.vault.time.time", return_value=first.st_mtime + 300):
                new = self.vault.capture()
        self.assertEqual(new["changes"], 1)
        self.assertEqual(self.vault.manifest(new["id"])["same.txt"], sha(b"bbbb"))

    def test_history_pagination_and_invalid_pages(self):
        snapshots = []
        for value in "abcde":
            self.write("page.py", value.encode())
            current = self.vault.capture()
            self.assertIsNotNone(current, "same-size edit missed before pagination")
            snapshots.append(current)
        for item, value in zip(snapshots, "abcde", strict=True):
            self.assertEqual(self.vault.manifest(item["id"])["page.py"], sha(value.encode()))
        self.assertEqual(self.vault.history(2, offset=0), snapshots[::-1][:2])
        self.assertEqual(self.vault.history(2, offset=2), snapshots[::-1][2:4])
        self.assertEqual(self.vault.history(2, offset=4), snapshots[:1])
        self.assertEqual(self.vault.history(2, offset=5), [])
        for limit, offset in ((-1, 0), (1001, 0), (False, 0), (50, -1), (50, 2**64), (50, "1")):
            with self.assertRaises(ValueError):
                self.vault.history(limit, offset)

    def test_add_modify_delete_preview_restore_and_undo(self):
        original = self.write("docs/原稿.md", "起點\r\n".encode("utf-16"))
        self.write("main.py", b"one\r\n")
        self.write("empty.txt", b"")
        first = self.vault.capture()
        original.unlink()
        original.parent.rmdir()
        self.write("main.py", b"two\n")
        self.write("added.txt", b"new")
        self.write("empty.txt", b"now")
        actions = {d["path"]: d["kind"] for d in self.vault.diff(first["id"])}
        self.assertEqual(actions, {"docs/原稿.md": "added", "added.txt": "deleted",
                                   "main.py": "modified", "empty.txt": "modified"})
        preview = self.vault.preview(first["id"], "docs/原稿.md")
        self.assertIsNone(preview["before"])
        self.assertEqual(preview["after"], "起點\r\n")
        self.assertEqual(self.vault.preview(first["id"], "empty.txt")["after"], "")
        result = self.restore(first, {"main.py", "added.txt", "docs/原稿.md"})
        self.assertEqual(result["restored"], 3)
        self.assertEqual(result["backup"]["reason"], "before-restore")
        self.assertEqual(result["snapshot"]["reason"], "restore")
        self.assertEqual((self.root / "main.py").read_bytes(), b"one\r\n")
        self.assertEqual((self.root / "empty.txt").read_bytes(), b"now")
        self.assertEqual(original.read_bytes(), "起點\r\n".encode("utf-16"))
        self.assertFalse((self.root / "added.txt").exists())
        self.restore(result["backup"])
        self.assertFalse(original.exists())
        self.assertEqual((self.root / "added.txt").read_bytes(), b"new")
        self.assertEqual((self.root / "main.py").read_bytes(), b"two\n")

    def test_prune_leaves_exact_retained_states(self):
        self.write("a", b"1")
        self.write("long-lived", b"unchanged")
        first = self.vault.capture()
        self.write("a", b"2")
        second = self.vault.capture()
        self.write("a", b"3")
        third = self.vault.capture()
        self.assertEqual(self.vault.prune(2), {"snapshots": 1, "blocks": 1})
        self.assertEqual(self.vault.history(), [third, second])
        with self.assertRaises(ValueError):
            self.vault.manifest(first["id"])
        self.assertEqual(self.vault.manifest(second["id"])["long-lived"], sha(b"unchanged"))
        self.restore(second)
        self.assertEqual((self.root / "a").read_bytes(), b"2")
        with self.assertRaises(ValueError):
            self.vault.prune(0)

    def test_sensitive_opaque_and_ignored_data_never_persist(self):
        marker = b"local-qa-canary-1640"
        self.write(".env.local", marker)
        self.write(".codex/auth.json", marker)
        self.write(".aws/config", marker)
        self.write(".gemini/antigravity-cli/settings.json", marker)
        self.write("copy/.antigravity/notes.json", marker)
        self.write(".antigravity-cli/backups/request.md", marker)
        self.write(".antigravity-server/agent.md", marker)
        self.write("notes.md", b'password="' + marker + b'"')
        self.write("utf16.md", ("password=" + marker.decode()).encode("utf-16"))
        self.write("opaque", b"\0" + marker)
        self.write("large.txt", b"q" * (MAX_FILE_BYTES + 1))
        self.write("asset.png", marker)
        self.write(".blackboxignore", b"ignored/\n**/omit-*.py\n")
        self.write("ignored/example.py", marker)
        self.write("src/omit-2.py", marker)
        self.write("src/ok.py", b"print(1)")
        record = self.vault.capture()
        self.assertEqual(set(self.vault.manifest(record["id"])), {"src/ok.py"})
        self.assertEqual(record["skipped_reasons"]["sensitive_content"], 2)
        self.assertEqual(record["skipped_reasons"]["ignored"], 2)
        self.assertEqual(record["skipped_reasons"]["too_large"], 1)
        db = self.db()
        for (compressed,) in db.execute("SELECT compressed FROM blocks"):
            self.assertNotIn(marker, zlib.decompress(compressed))
        for path in self.store.iterdir():
            if path.is_file():
                self.assertNotIn(marker, path.read_bytes())
        with self.assertRaises(ValueError):
            self.vault.apply_changes({"write.py": b"secret=" + marker}, {"write.py": None})
        self.assertFalse((self.root / "write.py").exists())

    def test_preview_is_bounded_without_clipping_restore(self):
        data = b"a" * 180_000
        path = self.write("long.txt", data)
        initial = self.vault.capture()
        path.write_bytes(b"short")
        preview = self.vault.preview(initial["id"], "long.txt")
        self.assertTrue(preview["truncated"])
        self.assertLess(len(preview["after"]), len(data))
        self.assertEqual(preview["after_hash"], sha(data))
        self.restore(initial)
        self.assertEqual(path.read_bytes(), data)

    def test_copied_agent_logs_excluded_before_file_open(self):
        names = (
            "old/.claude.json", "profiles/history.jsonl", "session_index.jsonl",
            "saved/rollout-2026-01-01-123.jsonl", "sessions/2026/01/02/unrecognized.jsonl",
            "profiles/projects/example/11111111-1111-1111-1111-111111111111.jsonl",
            "subagents/agent-ccf123.jsonl", "tmp/project/chats/copied.json",
            "tmp/project/logs.json", "gemini-session-copy.json", "TRANSCRIPT.JSONL",
            "agy-session-copy.json", "antigravity.jsonl",
        )
        for name in names:
            self.write(name, b"not user-selected")
        with patch("blackbox.vault.read_regular", side_effect=AssertionError("opened a private log")):
            record = self.vault.capture()
        self.assertEqual(record["files"], 0)
        self.assertEqual(record["skipped_reasons"]["sensitive_path"], len(names))
        for name in names:
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.vault.apply_changes({name: b"replacement"}, {name: sha(b"not user-selected")})

    def test_blackbox_export_names_and_incomplete_siblings_are_never_read(self):
        names = (
            "handoffs/Agent-Blackbox-2026-05-01T22-07-03.json",
            "Agent-Blackbox-2026-05-01T22-07-03.MD",
            "copy/.blackbox-export-0dd27abd-0ea7-4d2a-baf3-7eecb12a5051",
        )
        for name in names:
            self.write(name, b"An incomplete or edited export")
        with patch("blackbox.vault.read_regular", side_effect=AssertionError("opened an export")):
            snapshot = self.vault.capture(force=True)
        self.assertEqual(snapshot["files"], 0)
        self.assertEqual(snapshot["skipped_reasons"]["sensitive_path"], len(names))

    def test_renamed_blackbox_packets_and_briefs_excluded_but_related_source_kept(self):
        from blackbox.continuity import build_packet, dump_packet, render_packet

        marker = "synthetic-handoff-history"
        packet = build_packet({"id": "sample", "goal": marker}, [], [], [])
        body = dump_packet(packet)
        exports = {
            "renamed.json": body.encode(),
            "notes.txt": body.replace('"format"', r'"\u0066ormat"').encode("utf-16"),
            "notes/en": render_packet(packet, "en").replace("\n", "\r\n").encode("utf-8-sig"),
            "notes/zh.md": render_packet(packet, "zh").encode("utf-32"),
        }
        source = {
            "Agent-Blackbox-2026-05-01.md": b"Release notes",
            "docs/agent-blackbox.md": b"# Agent Blackbox\nHand off tasks.",
            "schema.json": b'{"properties":{"format":{"const":"agent-blackbox.continuity"}}}',
            "other.json": b'{"format":"agent-blackbox.continuity-extension","project":{}}',
            "example.py": b'example = ' + body.replace(marker, "demo").encode(),
            "guide.txt": "Read this first.\nAgent Blackbox · Project continuity brief · 1.0\n".encode(),
        }
        for name, raw in {**exports, **source}.items():
            self.write(name, raw)
        snapshot = self.vault.capture(force=True)
        self.assertEqual(self.vault.manifest(snapshot["id"]), {k: sha(v) for k, v in source.items()})
        self.assertEqual(snapshot["skipped_reasons"]["sensitive_content"], len(exports))
        for name, raw in exports.items():
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.vault.apply_changes({"proposal.txt": raw}, {"proposal.txt": None})
        db = self.db()
        for (compressed,) in db.execute("SELECT compressed FROM blocks"):
            self.assertIn(zlib.decompress(compressed), source.values())
        self.assertNotIn(marker, "\n".join(db.iterdump()))

    def test_legacy_export_blocks_rechecked_before_reuse_and_restore(self):
        from blackbox.continuity import build_packet, dump_packet
        from blackbox.jobs_workspace import Workspaces
        from blackbox.vault_paths import IgnoreRules

        name = "old-notes.txt"
        raw = dump_packet(build_packet({"id": "sample", "goal": "Private context"}, [], [], [])).encode()
        path = self.write(name, raw)
        # Create a disposable archive with the old eligibility policy and cache.
        with patch("blackbox.vault._CACHE_POLICY", b"source-policy-4\0"), \
             patch("blackbox.vault_paths._agent_records", return_value=False):
            old = self.vault.capture(force=True)
        files = self.vault.manifest(old["id"])
        self.assertEqual(files, {name: sha(raw)})
        current = self.vault.capture()
        self.assertEqual(self.vault.manifest(current["id"]), {})
        self.assertEqual(current["paths"], [])
        self.assertEqual(path.read_bytes(), raw)
        # The same staging pass used by the scheduler, without starting a process.
        work = Workspaces(self.root, self.base / "work", self.vault)
        destination = self.base / "attempt"
        destination.mkdir()
        with self.vault.reader() as content, self.assertRaisesRegex(ValueError, "sensitive_content"):
            work._materialize_files(files, {}, destination, IgnoreRules(self.root), threading.Event(), content)
        self.assertEqual(list(destination.iterdir()), [])
        parent = self.base / "new home"
        parent.mkdir()
        with self.assertRaisesRegex(ValueError, "rescue_unavailable"):
            self.rescue().preview(old["id"], parent)
        self.assertEqual(list(parent.iterdir()), [])
        path.write_bytes(b"current")
        with self.assertRaises(ValueError):
            self.vault.preview(old["id"], name)
        with self.assertRaises(ValueError):
            self.vault.restore(old["id"], [name], {name: sha(b"current")})
        self.assertEqual(path.read_bytes(), b"current")
        self.assertEqual(self.vault.history(), [current, old])

    def _legacy_mix(self):
        """One old snapshot, including files the current rules would not admit."""
        source = {"src/main.py": b"print(1)\r\n", "notes.md": b""}
        restricted = {
            "Agent-Blackbox-2026-05-01T10-20-30.json": b"partial export",
            "earlier.txt": b'{"format":"agent-blackbox.continuity","note":"fixture"}',
            "src/old.txt": b"pass" + b'word = "synthetic-placeholder"',
        }
        for name, raw in {**source, **restricted, ".env": b"never stored"}.items():
            self.write(name, raw)
        with patch("blackbox.vault._CACHE_POLICY", b"source-policy-4\0"), \
             patch("blackbox.vault_paths._agent_log_path", return_value=False), \
             patch("blackbox.vault_paths._agent_records", return_value=False), \
             patch("blackbox.vault_paths.contains_secret", return_value=False):
            old = self.vault.capture(force=True)
        self.assertEqual(old["files"], len(source) + len(restricted))
        self.assertEqual(old["skipped"], 1)
        archive = self.rescue()
        self.root.rename(self.base / "moved")
        parent = self.base / "new home"
        parent.mkdir()
        return archive, old["id"], parent, source, restricted

    def test_legacy_rescue_omits_only_private_items_and_reports_the_safe_copy(self):
        archive, version, parent, source, restricted = self._legacy_mix()
        prior = (self.store / "vault.sqlite3").read_bytes()
        self.assertEqual(archive.manifest(version), {p: sha(raw) for p, raw in source.items()})
        preview = archive.preview(version, parent)
        self.assertFalse(self.root.exists())
        self.assertEqual(list(parent.iterdir()), [])
        self.assertEqual(preview["skipped"], len(restricted) + 1)
        self.assertEqual(preview["policy_skipped"], len(restricted))
        self.assertEqual(preview["paths"], sorted(source))
        self.assertEqual(preview["files"], len(source))
        self.assertEqual(preview["bytes"], sum(map(len, source.values())))
        self.assertEqual(preview["paths_omitted"], 0)
        for name, raw in restricted.items():
            with self.assertRaisesRegex(ValueError, "^rescue_unavailable$"):
                archive.preview_file(version, name)
            self.assertNotIn(name, str(preview))
            self.assertNotIn(sha(raw), str(preview))
            self.assertNotIn(raw.decode(), str(preview))
        receipt = archive.save_as(version, parent, preview.pop("proof"))
        self.assertEqual(receipt, preview)
        target = Path(receipt["destination"])
        self.assertEqual({p.relative_to(target).as_posix(): p.read_bytes()
                          for p in target.rglob("*") if p.is_file()}, source)
        self.assertEqual((self.store / "vault.sqlite3").read_bytes(), prior)
        self.assertFalse(self.root.exists())

    def test_legacy_rescue_rejects_stale_hidden_scope_and_changed_hidden_blocks(self):
        archive, version, parent, _, restricted = self._legacy_mix()
        preview = archive.preview(version, parent)
        original = "earlier.txt"
        raw = restricted[original]
        changed = raw.replace(b"fixture", b"changed")
        db = self.db()
        for path, content in (("another.txt", raw), (original, changed)):
            with db:
                db.execute("INSERT OR IGNORE INTO blocks VALUES(?,?,?)",
                           (sha(content), len(content), zlib.compress(content)))
                db.execute("UPDATE versions SET path=?,digest=? WHERE path IN ('earlier.txt','another.txt')",
                           (path, sha(content)))
            # The shown count, copied paths and total bytes are all unchanged.
            with self.assertRaisesRegex(ValueError, "rescue_stale"):
                archive.save_as(version, parent, preview["proof"])
            self.assertEqual(list(parent.iterdir()), [])

    def test_legacy_rescue_checks_integrity_and_encoding_even_for_a_hidden_export(self):
        archive, version, parent, _, restricted = self._legacy_mix()
        preview = archive.preview(version, parent)
        name = next(iter(restricted))
        raw = restricted[name]
        db = self.db()
        for data, key in ((b"x" * len(raw), sha(raw)), (b"\xff" * len(raw), sha(b"\xff" * len(raw)))):
            with db:
                db.execute("INSERT OR REPLACE INTO blocks VALUES(?,?,?)", (key, len(data), zlib.compress(data)))
                db.execute("UPDATE versions SET digest=? WHERE path=?", (key, name))
            with self.assertRaisesRegex(ValueError, "rescue_unavailable"):
                archive.preview(version, parent)
            with self.assertRaisesRegex(ValueError, "rescue_unavailable"):
                archive.save_as(version, parent, preview["proof"])
            self.assertEqual(list(parent.iterdir()), [])

    def test_legacy_rescue_rejects_unsafe_names_or_aliases_before_filtering(self):
        archive, version, parent, _, restricted = self._legacy_mix()
        name = next(iter(restricted))
        previous = "earlier.txt"
        db = self.db()
        for path in ("../" + name, name.upper(), ".env", "src", "unregistered/" + name):
            with db:
                db.execute("UPDATE versions SET path=? WHERE path=?", (path, previous))
            previous = path
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, "rescue_unavailable"):
                archive.preview(version, parent)
            self.assertEqual(list(parent.iterdir()), [])

    def test_portable_history_and_browser_cache_are_private(self):
        marker = self.write("copy/UserData/.agent-blackbox-owner", b"synthetic owner")
        for child in ("Browser", "Library", "Logs", "Scratch", "CrashDumps"):
            self.write(f"copy/UserData/{child}/nested/private.txt", b"copied portable profile")
        with patch("blackbox.vault.read_regular", side_effect=AssertionError("opened portable data")):
            snap = self.vault.capture()
        self.assertEqual(self.vault.manifest(snap["id"]), {})
        self.assertEqual(snap["skipped_reasons"]["sensitive_path"], 1)
        self.assertEqual(self.vault.directories(snap["id"]), ["copy"])
        with self.assertRaisesRegex(ValueError, "private_folder"):
            Vault(marker.parent / "Browser/nested", self.base / "another-vault")
        self.assertFalse((self.base / "another-vault").exists())
        path = "copy/UserData/Library/new.txt"
        with self.assertRaises(ValueError):
            self.vault.apply_changes({path: b"not approved"}, {path: None})
        self.assertFalse((self.root / path).exists())

    def test_unmarked_userdata_is_ordinary_source_until_marked(self):
        path = "src/UserData/Browser/model.ts"
        self.write(path, b"export const version = 1")
        snap = self.vault.capture()
        self.assertEqual(set(self.vault.manifest(snap["id"])), {path})
        self.write("src/UserData/.agent-blackbox-owner", b"synthetic owner")
        self.write(path, b"now part of an application profile")
        self.assertEqual(self.vault.diff(snap["id"]), [])
        with self.assertRaises(ValueError):
            self.vault.preview(snap["id"], path)
        hidden = self.vault.capture()
        self.assertEqual(self.vault.manifest(hidden["id"]), {})

    def test_agent_record_signatures_keep_ordinary_project_data(self):
        allowed = {
            "datasets/events.jsonl": b'{"type":"user","name":"example"}\n{"type":"count","item":1}\n',
            "sessions/feature.json": b'{"active":true,"message":"ok","role":"user"}',
            "messages.json": b'{"messages":{"saved":"Saved successfully"}}',
            "rollout-plan.json": b'{"payload":{"stage":"staging"}}',
            "chats/schema.json": b'{"properties":{"role":{"type":"string"},"content":{"type":"string"}}}',
        }
        for name, content in allowed.items():
            self.write(name, content)
        marker = "unsolicited-dialogue-fixture"
        records = (
            '{"type":"session_meta","payload":{"cwd":"X","id":"$"}}',
            '{"type":"event_msg","payload":{"type":"user_message","message":"$"}}\n{"type":"partial',
            '{"type":"response_item","payload":{"type":"message","content":"$"}}',
            '{"type":"thread.started","thread_id":"$"}',
            '{"type":"item.completed","item":{"type":"agent_message","text":"$"}}',
            '{"type":"user","cwd":"X","message":{"role":"user","content":"$"}}',
            '{"display":"$","pastedContents":{},"timestamp":1234}',
            '{"$set":{"sessionId":"$","projectHash":"local"}}',
            '{"type":"gemini","content":[{"text":"$"}],"toolCalls":[]}',
            '{"messages":[{"role":"assistant","content":"$"}]}',
            '{"event":"agent","conversation_id":"local","content":"$"}',
            r'{"\u0074ype":"event_msg","payload":{"message":"$"}}',
        )
        for index, body in enumerate(records):
            extension = ("json", "jsonl", "txt")[index % 3]
            text = body.replace("$", marker)
            raw = text.encode(("utf-8", "utf-16", "utf-32")[index % 3])
            self.write(f"{marker}-{index}.{extension}", raw)
            with self.subTest(index=index), self.assertRaises(ValueError):
                self.vault.apply_changes({"proposal.jsonl": raw}, {"proposal.jsonl": None})
        snap = self.vault.capture()
        self.assertEqual(self.vault.manifest(snap["id"]), {n: sha(b) for n, b in allowed.items()})
        self.assertEqual(snap["skipped_reasons"]["sensitive_content"], len(records))
        self.assertIsNone(self.vault.capture())
        db = self.db()
        for (compressed,) in db.execute("SELECT compressed FROM blocks"):
            self.assertNotIn(marker.encode(), zlib.decompress(compressed))
        self.assertNotIn(marker, "\n".join(db.iterdump()))
        # A file that becomes a transcript cannot be previewed or overwritten.
        edited = self.write("messages.json", records[2].encode())
        self.assertEqual(self.vault.diff(snap["id"]), [])
        with self.assertRaises(ValueError):
            self.vault.preview(snap["id"], "messages.json")
        with self.assertRaises(ValueError):
            self.vault.restore(snap["id"], ["messages.json"], {"messages.json": sha(edited.read_bytes())})
        self.assertEqual(edited.read_bytes(), records[2].encode())

    def test_low_storage_preserves_history_and_read_access(self):
        original = self.write("task.py", b"before")
        first = self.vault.capture()
        original.write_bytes(b"after")
        with patch("blackbox.vault.shutil.disk_usage", return_value=SimpleNamespace(free=0)):
            with self.assertRaises(OSError) as error:
                self.vault.capture()
            self.assertEqual(error.exception.errno, errno.ENOSPC)
            # Reads work on a reopened vault. Creating a new database waits.
            second = Vault(self.root, self.store)
            self.assertEqual(second.history(), [first])
            self.assertEqual(second.diff(first["id"])[0]["before"], sha(b"after"))
            self.assertEqual(second.preview(first["id"], "task.py")["after"], "before")
            with self.assertRaises(OSError):
                Vault(self.root, self.base / "no space")
            self.assertFalse((self.base / "no space/vault.sqlite3").exists())
        self.assertEqual(self.vault.capture()["changes"], 1)

    def test_data_or_restore_volume_below_budget_changes_nothing(self):
        original = self.write("task.py", b"before")
        first = self.vault.capture()
        original.write_bytes(b"after")
        for limited in (self.store, self.root):
            def disk(path):
                return SimpleNamespace(free=100 if Path(path) == limited else 10**10)
            with self.subTest(limited=limited.name), patch("blackbox.vault.shutil.disk_usage", disk):
                with self.assertRaises(OSError) as error:
                    self.restore(first)
                self.assertEqual(error.exception.errno, errno.ENOSPC)
                with self.assertRaises(OSError):
                    self.vault.apply_changes({"result.py": b"new"}, {"result.py": None})
            self.assertEqual(original.read_bytes(), b"after")
            self.assertFalse((self.root / "result.py").exists())
            self.assertFalse(self.vault.status()["pending_recovery"])
            self.assertEqual(self.vault.history(), [first])

    def test_capture_reserves_space_for_database_and_wal(self):
        first = self.vault.capture()
        self.write("a", b"short")
        self.write("b", b"another file")
        # Enough for one tiny block but insufficient once the second is priced.
        free = _SPACE_FLOOR + _SPACE_MARGIN + 3000
        with patch("blackbox.vault.shutil.disk_usage", return_value=SimpleNamespace(free=free)):
            with self.assertRaises(OSError) as error:
                self.vault.capture()
            self.assertEqual(error.exception.errno, errno.ENOSPC)
        self.assertEqual(self.vault.history(), [first])
        self.assertEqual(self.db().execute("SELECT count(*) FROM blocks").fetchone()[0], 0)
        self.assertEqual(self.vault.capture()["files"], 2)

    def test_space_loss_after_write_rolls_back_even_below_reserve(self):
        file = self.write("result", b"old")
        self.vault.capture()
        available = SimpleNamespace(free=10**10)
        write = ProjectFiles.write

        def run_out(*args, **kwargs):
            write(*args, **kwargs)
            available.free = 0

        with patch("blackbox.vault.shutil.disk_usage", return_value=available), \
                patch.object(ProjectFiles, "write", run_out):
            with self.assertRaises(OSError) as error:
                self.vault.apply_changes({"result": b"new"}, {"result": sha(b"old")})
            self.assertEqual(error.exception.errno, errno.ENOSPC)
        self.assertEqual(file.read_bytes(), b"old")
        self.assertFalse(self.vault.status()["pending_recovery"])
        self.assertEqual(self.vault.history()[0]["reason"], "before-merge")

    def test_unfinished_rollback_is_not_reported_as_a_stale_comparison(self):
        from blackbox.messages import code_for, message
        result = self.write("result.txt", b"original")
        archive = self.rescue()
        write = ProjectFiles.write

        def refuse_undo(files, name, raw, *args):
            if raw == b"original":
                raise PermissionError("synthetic write denial")
            write(files, name, raw, *args)
            raise OSError(errno.ENOSPC, "synthetic low space")

        with patch.object(ProjectFiles, "write", refuse_undo):
            with self.assertRaisesRegex(ValueError, "^pending_recovery$") as caught:
                self.vault.apply_changes({"result.txt": b"changed"}, {"result.txt": sha(b"original")})
            for method in ("restore", "integrate"):
                self.assertEqual(code_for(caught.exception, method), "pending_recovery")
            with self.assertRaisesRegex(ValueError, "^pending_recovery$"):
                self.vault.capture()
        self.assertIn("另存为新工程副本", message("pending_recovery", "zh"))
        self.assertIn("Save a new project copy", message("pending_recovery", "en"))
        self.assertTrue(self.vault.status()["pending_recovery"])
        with patch.object(Vault, "_recover", side_effect=AssertionError("unexpected rollback")), \
             patch.object(ProjectFiles, "write", side_effect=AssertionError("unexpected write")):
            backup = archive.history()[0]
            self.assertEqual(backup["reason"], "before-merge")
            self.assertEqual(archive.preview_file(backup["id"], "result.txt")["after"], "original")
        self.assertEqual(result.read_bytes(), b"changed")
        self.assertTrue(self.vault.status()["pending_recovery"])

    def test_scan_limit_failure_does_not_save_partial_state(self):
        self.write("simple.txt", b"before")
        before = self.vault.capture()
        self.write("simple.txt", b"after")
        self.write("another.txt", b"additional")
        with patch("blackbox.vault.MAX_ENTRIES", 1), self.assertRaises(ValueError):
            self.vault.capture()
        self.assertEqual(self.vault.history(), [before])
        self.assertEqual(self.db().execute("SELECT count(*) FROM blocks").fetchone()[0], 1)
        self.assertEqual(self.vault.capture()["changes"], 2)

    def test_excluded_bytes_never_become_implicit_deletions(self):
        target = self.write("src/runtime.cfg", b"secret=value123")
        secret = self.vault.capture()
        target.write_bytes(b"normal configuration")
        clean = self.vault.capture()
        self.assertEqual(self.vault.diff(secret["id"]), [])
        with self.assertRaises(ValueError):
            self.vault.restore(secret["id"], ["src/runtime.cfg"], {"src/runtime.cfg": sha(target.read_bytes())})
        self.write(".blackboxignore", b"src/\n")
        ignored = self.vault.capture()
        self.assertEqual(self.vault.diff(clean["id"]), [])
        (self.root / ".blackboxignore").unlink()
        self.assertEqual(self.vault.diff(ignored["id"]), [])
        target.write_bytes(b"secret=other")
        self.assertEqual(self.vault.diff(clean["id"]), [])
        with self.assertRaises(ValueError):
            self.vault.preview(clean["id"], "src/runtime.cfg")
        with self.assertRaises(ValueError):
            self.vault.restore(clean["id"], ["src/runtime.cfg"], {"src/runtime.cfg": None})
        self.assertEqual(target.read_bytes(), b"secret=other")

    def test_unsupported_ignore_aborts_without_new_snapshot(self):
        self.write("file", b"first")
        first = self.vault.capture()
        self.write(".blackboxignore", b"!include-all\n")
        with self.assertRaises(ValueError):
            self.vault.capture()
        self.assertEqual(self.vault.history(), [first])

    def test_stale_preview_invalid_ids_and_scope(self):
        file = self.write("one", b"1")
        first = self.vault.capture()
        file.write_bytes(b"2")
        row = self.vault.diff(first["id"])[0]
        file.write_bytes(b"3")
        with self.assertRaises(ValueError):
            self.vault.restore(first["id"], ["one"], {"one": row["before"]})
        self.assertEqual(file.read_bytes(), b"3")
        for selected, expected in ((["one"], {}), ([], {}), (["one", "one"], {"one": sha(b"3")}),
                                   (["one"], {"one": sha(b"3"), "extra": None})):
            with self.assertRaises(ValueError):
                self.vault.restore(first["id"], selected, expected)
        with self.assertRaises(ValueError):
            self.vault.restore("foreign", ["one"], {"one": sha(b"3")})
        self.assertEqual(self.vault.history(), [first])
        other = self.base / "other"
        other.mkdir()
        with self.assertRaises(ValueError):
            Vault(other, self.store)
        with self.assertRaises(ValueError):
            Vault(self.root, self.root / "vault")
        self.assertFalse((self.root / "vault").exists())

    def test_unsafe_names_and_conflicting_writes(self):
        for path in ("../file", "", "a/../file", "/absolute", "d:/demo/file", "\\\\server\\share",
                     "//server/share", "a//b", "a/./b", "sub\\bad", "file.txt:extra", ".git/config",
                     "con", "Con.txt", "x/AUX.", "PRN.log", "com¹.txt", "LPT1", "foo ", "a.",
                     "source/\0test", "FILE~1.TXT", "NUL", "x/<bad>", ".env", ".ssh/id_rsa"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                validate_path(path)
        for names in (["A", "a"], ["file", "file/child.py"], ["café", "cafe\u0301"]):
            with self.assertRaises(ValueError):
                self.vault.apply_changes(dict.fromkeys(names, b"hi"), dict.fromkeys(names))
        self.assertEqual(list(self.root.iterdir()), [])

    def test_hard_links_are_outside_scope(self):
        outside = self.base / "private.txt"
        outside.write_bytes(b"private")
        os.link(outside, self.root / "inside")
        record = self.vault.capture()
        self.assertEqual(record["files"], 0)
        with self.assertRaises(ValueError):
            self.vault.apply_changes({"inside": b"change"}, {"inside": sha(b"private")})
        self.assertEqual(outside.read_bytes(), b"private")

    def test_linked_directory_never_read_or_written(self):
        external = self.base / "other-project"
        external.mkdir()
        (external / "example.py").write_bytes(b"other project")
        link = self.root / "src"
        if os.name == "nt":
            # Windows directory junctions work without enabling Developer Mode.
            subprocess.run(["powershell.exe", "-NoProfile", "-Command",
                            "New-Item -ItemType Junction -Path $env:AB_LINK -Target $env:AB_OTHER | Out-Null"],
                           env={**os.environ, "AB_LINK": str(link), "AB_OTHER": str(external)},
                           check=True, timeout=10)
            self.assertTrue(link.is_junction())
        else:
            link.symlink_to(external, target_is_directory=True)
        snapshot = self.vault.capture()
        self.assertEqual(snapshot["skipped_reasons"]["link_or_special"], 1)
        self.assertEqual(self.vault.manifest(snapshot["id"]), {})
        with self.assertRaises(ValueError):
            self.vault.apply_changes({"src/example.py": b"new"}, {"src/example.py": None})
        self.assertEqual((external / "example.py").read_bytes(), b"other project")
        self.write("ordinary.txt", b"in scope")
        latest = self.vault.capture()
        with self.assertRaisesRegex(ValueError, "rescue_destination"):
            self.rescue().preview(latest["id"], link)
        self.assertEqual(list(external.iterdir()), [external / "example.py"])

    def test_corrupt_target_refuses_restore_without_file_changes(self):
        path = self.write("one", b"expected")
        first = self.vault.capture()
        path.write_bytes(b"current")
        db = self.db()
        with db:
            db.execute("UPDATE blocks SET compressed=?", (zlib.compress(b"corrupted"),))
        with self.assertRaises(ValueError):
            self.restore(first)
        with self.assertRaisesRegex(ValueError, "rescue_unavailable"):
            self.rescue().preview(first["id"], self.base)
        self.assertEqual(path.read_bytes(), b"current")
        self.assertEqual(len(self.vault.history()), 1)

    def test_missing_version_never_becomes_a_delete_or_a_partial_restore(self):
        file = self.write("main.txt", b"keep")
        other = self.write("src/other.py", b"original")
        first = self.vault.capture()
        other.write_bytes(b"changed")
        reviewed = self.vault.diff(first["id"])
        self.assertEqual([row["path"] for row in reviewed], ["src/other.py"])
        db = self.db()
        with db:
            db.execute("DELETE FROM versions WHERE path='main.txt'")
        with patch.object(ProjectFiles, "write", side_effect=AssertionError("unexpected write")):
            for method in (self.vault.diff, self.vault.manifest, self.vault.directories):
                with self.assertRaisesRegex(ValueError, "^snapshot_invalid$"):
                    method(first["id"])
            with self.assertRaisesRegex(ValueError, "^snapshot_invalid$"):
                self.vault.preview(first["id"], "main.txt")
            for name, expected in (("main.txt", sha(b"keep")), ("src/other.py", reviewed[0]["before"])):
                with self.assertRaisesRegex(ValueError, "^snapshot_invalid$"):
                    self.vault.restore(first["id"], [name], {name: expected})
            with self.assertRaisesRegex(ValueError, "^rescue_unavailable$"):
                self.rescue().manifest(first["id"])
        self.assertEqual(file.read_bytes(), b"keep")
        self.assertEqual(other.read_bytes(), b"changed")
        self.assertEqual(self.vault.history(), [first])

    def test_tampered_omissions_cannot_offer_deletion(self):
        self.write("main.txt", b"kept")
        self.write(".blackboxignore", b"private.txt\n")
        private = self.write("private.txt", b"user edit")
        old = self.vault.capture()
        (self.root / ".blackboxignore").unlink()
        self.assertEqual(self.vault.diff(old["id"]), [])
        db = self.db()
        with db:
            db.execute("UPDATE coverage SET omitted='[]'")
        with self.assertRaisesRegex(ValueError, "^snapshot_invalid$"):
            self.vault.diff(old["id"])
        with self.assertRaisesRegex(ValueError, "^snapshot_invalid$"):
            self.vault.restore(old["id"], ["private.txt"], {"private.txt": sha(b"user edit")})
        self.assertEqual(private.read_bytes(), b"user edit")

    def test_forced_capture_repairs_only_from_exact_matching_source_bytes(self):
        raw = b"verified copy"
        path = self.write("main.txt", raw)
        first = self.vault.capture()
        db = self.db()
        with db:
            db.execute("UPDATE blocks SET compressed=?", (zlib.compress(b"broken block!"),))
        path.write_bytes(b"different")
        newer = self.vault.capture(force=True)
        self.assertEqual(self.vault.content(sha(b"different")), b"different")
        with self.assertRaisesRegex(ValueError, "integrity"):
            self.vault.restore(first["id"], ["main.txt"], {"main.txt": sha(b"different")})
        with self.assertRaisesRegex(ValueError, "^rescue_unavailable$"):
            self.rescue().manifest(first["id"])
        self.assertEqual(path.read_bytes(), b"different")
        # Another eligible copy can repair the shared address, without rolling
        # back the newer checkout or altering the meaning of either snapshot.
        self.write("copy.txt", raw)
        repaired = self.vault.capture(force=True)
        self.assertEqual(self.rescue().manifest(first["id"]), {"main.txt": sha(raw)})
        self.assertEqual(self.rescue().manifest(newer["id"]), {"main.txt": sha(b"different")})
        self.assertEqual(self.rescue().manifest(repaired["id"])["copy.txt"], sha(raw))
        self.assertEqual(path.read_bytes(), b"different")
        with db:
            db.execute("UPDATE blocks SET compressed=x'01', size=-1 WHERE digest=?", (sha(raw),))
        checkpoint = self.vault.capture(force=True)
        self.assertEqual(self.rescue().preview_file(checkpoint["id"], "copy.txt")["after"], raw.decode())
        self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_block_repair_cannot_use_a_now_ignored_source(self):
        self.write("entry.py", b"main")
        self.write("hidden.txt", b"sample")
        first = self.vault.capture()
        db = self.db()
        with db:
            db.execute("UPDATE blocks SET compressed=x'01' WHERE digest=?", (sha(b"sample"),))
        self.write(".blackboxignore", b"hidden.txt\n")
        latest = self.vault.capture(force=True)
        self.assertEqual(self.rescue().manifest(latest["id"]), {"entry.py": sha(b"main")})
        with self.assertRaisesRegex(ValueError, "^rescue_unavailable$"):
            self.rescue().manifest(first["id"])
        self.assertEqual(db.execute("SELECT compressed FROM blocks WHERE digest=?", (sha(b"sample"),))
                         .fetchone()[0], b"\x01")

    def test_simultaneous_scans_create_single_snapshot(self):
        self.write("one", b"first")
        with ThreadPoolExecutor(max_workers=4) as pool:
            captures = list(pool.map(lambda _: Vault(self.root, self.store).capture(), range(8)))
        self.assertEqual(sum(s is not None for s in captures), 1)
        self.assertEqual(len(self.vault.history()), 1)

    def test_another_profile_cannot_capture_half_an_application(self):
        self.write("a", b"old")
        self.write("b", b"old")
        other = Vault(self.root, self.base / "other profile")
        other.capture()
        proceed = threading.Event()
        half_written = threading.Event()
        other_waiting = threading.Event()
        real_write = ProjectFiles.write

        def slow_write(files, path, *args):
            real_write(files, path, *args)
            if path == "a":
                half_written.set()
                self.assertTrue(proceed.wait(5))

        def concurrent_reader():
            other_waiting.set()
            return other.capture()

        with ThreadPoolExecutor(max_workers=2) as pool, patch.object(ProjectFiles, "write", slow_write):
            change = pool.submit(self.vault.apply_changes, {"a": b"new", "b": b"new"},
                                 {"a": sha(b"old"), "b": sha(b"old")})
            self.assertTrue(half_written.wait(5))
            reader = pool.submit(concurrent_reader)
            try:
                self.assertTrue(other_waiting.wait(5))
                self.assertFalse(reader.done())
            finally:
                proceed.set()
            self.assertEqual(change.result(timeout=5)["restored"], 2)
            snapshot = reader.result(timeout=5)
        self.assertEqual(snapshot["changes"], 2)
        self.assertNotEqual(self.vault.history()[0]["id"], snapshot["id"])
        self.assertEqual(other.manifest(snapshot["id"]), {"a": sha(b"new"), "b": sha(b"new")})

    def test_post_write_capture_failure_restores_all_before_images(self):
        self.write("main", b"base")
        self.write("remove", b"base")
        real_capture = self.vault._capture

        def error_after_changes(db, reason, force):
            record = real_capture(db, reason, force)
            if reason == "merge":
                raise sqlite3.OperationalError("simulated commit failure")
            return record

        with patch.object(self.vault, "_capture", error_after_changes), self.assertRaises(sqlite3.OperationalError):
            self.vault.apply_changes(
                {"main": b"new", "remove": None, "dir/new": b"added"},
                {"main": sha(b"base"), "remove": sha(b"base"), "dir/new": None},
            )
        self.assertEqual((self.root / "main").read_bytes(), b"base")
        self.assertEqual((self.root / "remove").read_bytes(), b"base")
        self.assertFalse((self.root / "dir").exists())
        self.assertEqual(len(self.vault.history()), 1)
        self.assertFalse(self.vault.status()["pending_recovery"])

    def test_partial_failure_rolls_back_new_and_existing_files(self):
        self.write("a", b"original")
        self.write("z", b"last")
        original_write = ProjectFiles.write

        def fail_last(files, path, content, expected, mode, nonce):
            if path == "z":
                raise PermissionError("QA write failure")
            return original_write(files, path, content, expected, mode, nonce)

        with patch.object(ProjectFiles, "write", fail_last), self.assertRaises(PermissionError):
            self.vault.apply_changes(
                {"a": None, "new/file": b"created", "z": b"changed"},
                {"a": sha(b"original"), "new/file": None, "z": sha(b"last")},
            )
        self.assertEqual((self.root / "a").read_bytes(), b"original")
        self.assertEqual((self.root / "z").read_bytes(), b"last")
        self.assertFalse((self.root / "new").exists())
        self.assertFalse(self.vault.status()["pending_recovery"])
        self.assertEqual(self.vault.history()[0]["reason"], "before-merge")

    def _crash_after_write(self):
        self.write("a", b"original")
        self.write("b", b"original")
        code = """
from blackbox.vault import Vault
from blackbox.vault_io import ProjectFiles
import os, sys
vault = Vault(sys.argv[1], sys.argv[2])
real = ProjectFiles.write
def before_crash(*args, **kwargs):
    real(*args, **kwargs)
    os._exit(47)
ProjectFiles.write = before_crash
vault.apply_changes({'a': b'new', 'b': b'new'}, {'a': sys.argv[3], 'b': sys.argv[3]})
"""
        result = subprocess.run([sys.executable, "-c", code, str(self.root), str(self.store), sha(b"original")],
                                cwd=Path(__file__).resolve().parents[1], timeout=20)
        self.assertEqual(result.returncode, 47)
        self.assertEqual((self.root / "a").read_bytes(), b"new")
        self.assertEqual((self.root / "b").read_bytes(), b"original")

    def test_ungraceful_exit_recovers_on_reopen(self):
        self._crash_after_write()
        with patch("blackbox.vault.shutil.disk_usage", return_value=SimpleNamespace(free=0)):
            recovered = Vault(self.root, self.store)
        self.assertFalse(recovered.status()["pending_recovery"])
        self.assertEqual((self.root / "a").read_bytes(), b"original")
        self.assertFalse(list(self.root.glob(TEMP_PREFIX + "*")))
        self.assertEqual(self.db().execute("PRAGMA integrity_check").fetchone()[0], "ok")

    def test_ungraceful_exit_never_overwrites_third_party_edit(self):
        self._crash_after_write()
        edited = self.write("a", b"edited after crash")
        recovered = Vault(self.root, self.store)
        self.assertTrue(recovered.status()["pending_recovery"])
        self.assertEqual(edited.read_bytes(), b"edited after crash")
        with self.assertRaises(ValueError):
            recovered.capture()
        self.assertEqual(recovered.history()[0]["reason"], "before-merge")
        edited.write_bytes(b"original")
        self.assertFalse(Vault(self.root, self.store).status()["pending_recovery"])

    @unittest.skipUnless(shutil.which("git"), "Git not installed")
    def test_git_evidence_staged_worktree_no_config_execution(self):
        def git(*args):
            return subprocess.run(["git", *args], cwd=self.root, check=True, capture_output=True,
                                  timeout=10, env={**os.environ, "GIT_CONFIG_GLOBAL": os.devnull,
                                                   "GIT_CONFIG_NOSYSTEM": "1"}).stdout

        git("init", "--quiet", "-b", "main")
        self.write("task.py", b"print(2)\n")
        git("add", "task.py")
        git("-c", "user.name=Local Fixture", "-c", "user.email=local@example.invalid",
            "commit", "--quiet", "-m", "initial test input")
        head = git("rev-parse", "HEAD").decode().strip()
        clean = self.vault.capture()
        self.assertTrue(clean["git"]["available"])
        self.assertEqual(clean["git"]["head"], head)
        self.assertFalse(clean["git"]["dirty"])
        self.write("unselected-copy.jsonl", b'{"type":"session_meta","payload":{"id":"not selected"}}')
        hidden = self.vault.capture()
        self.assertFalse(hidden["git"]["dirty"])
        self.assertNotIn("unselected-copy", str(hidden["git"]))
        self.write("task.py", b"print(3)\n")
        modified = self.vault.capture()
        self.assertIn({"status": " M", "path": "task.py"}, modified["git"]["changes"])
        git("add", "task.py")
        staged = self.vault.capture()
        self.assertIn({"status": "M ", "path": "task.py"}, staged["git"]["changes"])
        git("config", "filter.untrusted.clean", "touch executed.txt")
        git("config", "core.fsmonitor", "touch executed.txt")
        self.write(".gitattributes", b"*.py filter=untrusted\n")
        self.write("task.py", b"print(4)\n")
        self.vault.capture()
        self.assertFalse((self.root / "executed.txt").exists())


if __name__ == "__main__":
    unittest.main()
