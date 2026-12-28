"""Finder-style Git discovery with synthetic installations and no child processes."""

import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from blackbox import vault_git
from blackbox.vault import Vault


class MacGitTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        self.root = self.base / "工程 A"
        (self.root / ".git/objects").mkdir(parents=True)
        (self.root / ".git/HEAD").write_text("a" * 40 + "\n", encoding="ascii")
        (self.root / "task.py").write_text("x = 1\n", encoding="utf-8")
        self.system = self.base / "usr/bin"
        self.brew = self.base / "Homebrew 安装/bin"
        self.clt = self.base / "Developer/CommandLineTools/usr/bin"
        self.install(self.system)
        self.install(self.system, name="xcrun")
        self.enterContext(patch.object(vault_git, "sys", SimpleNamespace(platform="darwin")))
        self.enterContext(patch.object(vault_git, "_MAC_SYSTEM_BIN", self.system))
        self.enterContext(patch.object(vault_git, "_MAC_GIT_BINS", (self.brew, self.clt)))
        self.enterContext(patch.dict(os.environ, PATH=str(self.system),
                                     GIT_EXEC_PATH=str(self.root / "untrusted")))
        self.run_git = self.enterContext(patch.object(vault_git.subprocess, "run"))
        self.run_git.return_value.stdout = b" M task.py\0"
        self.vault = Vault(self.root, self.base / "private")

    def install(self, folder, name="git", *, content=b"\xcf\xfa\xed\xfe", helpers=True):
        folder.mkdir(parents=True, exist_ok=True)
        binary = folder / name
        binary.write_bytes(content)
        binary.chmod(0o755)
        if helpers:
            (folder.parent / "libexec/git-core").mkdir(parents=True, exist_ok=True)
        return binary

    def assert_unknown(self):
        snapshot = self.vault.capture()
        self.assertIn("task.py", snapshot["paths"])
        self.assertEqual(snapshot["git"]["head"], "a" * 40)
        self.assertIsNone(snapshot["git"]["dirty"])
        self.run_git.assert_not_called()

    def assert_uses(self, folder):
        snapshot = self.vault.capture()
        self.assertEqual(snapshot["git"]["changes"], [{"path": "task.py", "status": " M"}])
        self.run_git.assert_called_once()
        args, kwargs = self.run_git.call_args
        self.assertEqual(args[0][0], str(folder / "git"))
        self.assertIn(str(self.root), args[0])
        self.assertEqual(kwargs["env"]["GIT_EXEC_PATH"], str(folder.parent / "libexec/git-core"))
        self.assertEqual(kwargs["env"]["GIT_TERMINAL_PROMPT"], "0")

    def test_finder_with_only_system_launchers_still_captures(self):
        self.assert_unknown()

    def test_launcher_aliases_cannot_masquerade_as_git(self):
        for folder, name in ((self.brew, "git"), (self.clt, "xcrun")):
            folder.mkdir(parents=True)
            (folder / "git").hardlink_to(self.system / name)
            (folder.parent / "libexec/git-core").mkdir(parents=True)
        self.assert_unknown()

    def test_incomplete_install_and_wrapper_cannot_trigger_installer(self):
        self.install(self.brew, content=b"#!/bin/sh\nexec /usr/bin/git\n")
        self.install(self.clt, helpers=False)
        self.assert_unknown()

    def test_finder_uses_homebrew_with_matching_helpers(self):
        self.install(self.brew, content=b"\xca\xfe\xba\xbe")
        self.install(self.clt)
        self.assert_uses(self.brew)

    def test_project_binary_and_relative_paths_do_not_shadow_developer_tools(self):
        self.install(self.root / "bin")
        self.install(self.clt)
        os.environ["PATH"] = os.pathsep.join(("", "bin", str(self.root / "bin"), str(self.system)))
        self.assert_uses(self.clt)

    def test_explicit_installed_git_precedes_finder_fallbacks(self):
        custom = self.base / "Git Tools/bin"
        self.install(custom)
        self.install(self.brew)
        os.environ["PATH"] = os.pathsep.join((str(self.system), str(custom)))
        self.assert_uses(custom)
