"""Synthetic macOS path rules. Filesystem operations use only a new temporary tree."""
from pathlib import Path, PurePosixPath
import stat
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from blackbox import adapters, projects, service, storage, vault, vault_paths
from blackbox.continuity import build_packet, dump_packet


class MacPaths(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.home = self.base / "Home"
        self.home.mkdir()
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        # Exercise the policy, never substitute a fake macOS syscall implementation
        # for the native OS when the test writes actual files.
        for module in (storage, projects, service, vault_paths):
            self.enterContext(patch.object(module, "sys", SimpleNamespace(platform="darwin")))
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("unexpected process")))
        self.enterContext(patch.object(vault, "git_stamp", return_value=None))
        self.enterContext(patch.object(vault, "git_status", return_value={}))
        self.enterContext(patch.object(projects.Projects, "_watch", return_value=None))
        self.enterContext(patch.object(projects, "DirectoryObserver"))
        self.homes = {agent: self.home / agent for agent in projects.AGENTS}
        self.enterContext(patch.object(adapters, "profile_home",
                                       side_effect=lambda a, p=None: Path(p) if p else self.homes[a]))
        self.enterContext(patch.object(service, "library_route", return_value=None))
        self.enterContext(patch.object(service, "requires_proxy", return_value=False))

    def open_service(self):
        app = service.Service(self.base / "Café Library")
        self.addCleanup(app.close)
        return app

    def test_only_exact_system_targets_are_admitted(self):
        # No calls to the host's actual /var, /tmp or account.
        system = Mock()
        system.lstat.return_value = SimpleNamespace(st_mode=stat.S_IFLNK, st_uid=0)
        with patch.object(storage, "os", system):
            for name in ("var", "tmp"):
                path = PurePosixPath("/", name, "folders/示例")
                for target in ("private/" + name, "/private/" + name):
                    system.readlink.return_value = target
                    self.assertEqual(storage._mac_alias(path), PurePosixPath("/private", name, "folders/示例"))
                    system.lstat.assert_called_with(PurePosixPath("/", name))
                for target in ("/private/elsewhere", "../private/" + name, "/private/" + name + "/extra"):
                    system.readlink.return_value = target
                    with self.assertRaisesRegex(ValueError, "linked_folder"):
                        storage._mac_alias(path)
            system.readlink.return_value = "private/var"
            system.lstat.return_value = SimpleNamespace(st_mode=stat.S_IFLNK, st_uid=501)
            with self.assertRaisesRegex(ValueError, "linked_folder"):
                storage._mac_alias(PurePosixPath("/var"))
            system.reset_mock()
            for value in ("/private/var/x", "/tmp-other/x", "/Users/<fixture>/tmp", "/"):
                self.assertEqual(storage._mac_alias(PurePosixPath(value)), PurePosixPath(value))
            system.lstat.assert_not_called()

    def test_nested_link_rejected_before_creating_library_or_opening_project(self):
        link = self.base / "nested"
        link.mkdir()
        with patch.object(Path, "is_symlink", autospec=True, side_effect=lambda p: p == link):
            with self.assertRaisesRegex(ValueError, "linked_folder"):
                service.Service(link / "library")
            with self.assertRaisesRegex(ValueError, "linked_folder"):
                storage.local_folder(str(link), project=True)
        self.assertEqual(list(link.iterdir()), [])

    def test_home_physical_alias_and_system_spelling(self):
        project = self.base / "other"
        project.mkdir()
        # Native Mac runners whose temp tree is under /private/var or
        # /private/tmp can also verify the OS's actual spelling of this fixture.
        if (sys.platform == "darwin" and project.parts[:2] == ("/", "private")
                and project.parts[2] in {"var", "tmp"}):
            native_alias = Path("/").joinpath(*project.parts[2:])
            self.assertEqual(storage.local_folder(str(native_alias), project=True), project)
        with patch.object(Path, "samefile", return_value=True):
            with self.assertRaisesRegex(ValueError, "broad_folder"):
                storage.local_folder(str(project), project=True)
        first = PurePosixPath("/var/folders/Café")
        second = PurePosixPath("/private/var/folders/CAFE\u0301/資料")
        self.assertTrue(storage.overlaps(first, second))
        self.assertFalse(storage.overlaps(first, PurePosixPath("/private/var/folders/Café-2")))
        with patch.object(storage, "sys", SimpleNamespace(platform="linux")):
            self.assertFalse(storage.overlaps(first, second))
            self.assertFalse(storage.overlaps(first, PurePosixPath("/var/folders/café")))

    def test_profile_and_library_case_and_unicode_aliases_are_reserved(self):
        app = self.open_service()
        root = self.base / "工作"
        root.mkdir()
        self.homes["claude"] = root / "Café"
        for folder in (self.base / "CAFE\u0301 LIBRARY" / "子目录", root / "CAFE\u0301" / "子目录"):
            folder.mkdir(parents=True)
            with self.assertRaisesRegex(ValueError, "^overlap$"):
                app.projects._check_location(folder)
            with self.assertRaisesRegex(ValueError, "^rescue_destination$"):
                app._check_rescue_folder(folder, folder / "file.md")
        (root / "Café-2").mkdir()
        app.projects._check_location(root / "Café-2")
        # Even a second mount name that defeats all string comparisons must
        # not grant access to the app library through a selected descendant.
        child = app.data / "internal"
        child.mkdir()
        with patch.object(storage, "within_scope", return_value=False):
            with self.assertRaisesRegex(ValueError, "^overlap$"):
                app.projects._check_location(child)
            with self.assertRaisesRegex(ValueError, "^rescue_destination$"):
                app._check_rescue_folder(child, child / "file.md")
        self.assertEqual(app.db.projects(), [])

    def test_an_alias_must_not_fork_an_archived_history_or_merge_different_inodes(self):
        app = self.open_service()
        folder = self.base / "Café"
        folder.mkdir()
        (folder / "原稿.md").write_text("内容", encoding="utf-8")
        key = app.projects.protect(str(folder))
        app.projects.deactivate(key, archive=True)
        old = app.db.project(key)
        alias = self.base / "CAFE\u0301"
        with self.assertRaisesRegex(ValueError, "project_profile_alias"):
            projects._separate_projects(alias, [old], adding=True, selected_info=folder.stat())
        projects._separate_projects(alias, [old], adding=True, selected_info=self.home.stat())
        self.assertEqual(app.db.project(key), old)

    def test_ignore_patterns_add_canonical_matches_without_weakening_existing_globs(self):
        (self.base / ".blackboxignore").write_text(
            "目录/Café/*.md\ncafe\u0301.txt\nprefix-??.py\n", encoding="utf-8")
        rules = vault_paths.IgnoreRules(self.base)
        self.assertTrue(rules.excludes("目录/CAFE\u0301/记录.md"))
        self.assertTrue(rules.excludes("other/café.txt"))
        self.assertTrue(rules.excludes("prefix-e\u0301.py"))
        self.assertFalse(rules.excludes("目录/Café/可用.txt"))
        with patch.object(vault_paths, "sys", SimpleNamespace(platform="linux")):
            self.assertFalse(rules.excludes("other/café.txt"))
            self.assertTrue(rules.excludes("prefix-e\u0301.py"))

    def test_file_selection_and_export_use_the_validated_path(self):
        app = self.open_service()
        folder = self.base / "目标"
        folder.mkdir()
        alias = self.base / "picker-alias"
        saved = dump_packet(build_packet({"id": "sample", "goal": "本地验证"}, [], [], []))
        with patch.object(storage, "_mac_alias", side_effect=lambda p: folder if p == alias else p):
            name = str(alias / "记录.json")
            app._write_export(name, "json", saved)
            self.assertEqual(app.request("inspect_file", {"file": name})["json"], saved)
        self.assertFalse(alias.exists())
        self.assertEqual((folder / "记录.json").read_bytes(), saved.encode())

    def test_chinese_project_selective_restore_and_ignored_file(self):
        app = self.open_service()
        root = self.base / "首个 工程"
        root.mkdir()
        (root / ".blackboxignore").write_text("café.txt\n", encoding="utf-8")
        ignored = root / "cafe\u0301.txt"
        ignored.write_bytes(b"excluded")
        target = root / "原稿.md"
        target.write_bytes("旧内容".encode())
        key = app.projects.protect(str(root))
        store = app.projects.vault(app.db.project(key))
        original = store.history()[0]["id"]
        self.assertEqual(set(store.manifest(original)), {"原稿.md"})
        target.write_bytes("新内容".encode())
        [change] = store.diff(original)
        result = store.restore(original, [target.name], {target.name: change["before"]})
        self.assertEqual(target.read_bytes(), "旧内容".encode())
        self.assertEqual(ignored.read_bytes(), b"excluded")
        self.assertEqual(store.preview(result["backup"]["id"], target.name)["after"], "新内容")


if __name__ == "__main__":
    unittest.main()
