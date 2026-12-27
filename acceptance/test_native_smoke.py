"""Contract tests for the independent verifier. These never run a package."""

from contextlib import redirect_stderr, redirect_stdout
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from acceptance import native_smoke as smoke


class SmokeContract(unittest.TestCase):
    def setUp(self):
        self.spawn = self.enterContext(patch.object(smoke.subprocess, "Popen"))
        self.spawn.side_effect = AssertionError("no launches in unit tests")
        self.base = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.resources = self.base / "resources"
        self.runtime = self.resources / "runtime"
        self.exe = self.runtime / ("python.exe" if os.name == "nt" else "bin/python3.13")
        self.exe.parent.mkdir(parents=True)
        self.exe.touch(mode=0o700)
        self.exe.chmod(0o700)
        package = self.runtime / "blackbox"
        package.mkdir()
        (package / "__main__.py").touch()
        (package / "__init__.py").touch()

    def test_temporary_account_no_search_path_or_credentials_inherited(self):
        with smoke.workspace(self.base, self.resources) as root:
            self.assertTrue((root / smoke.MARKER).is_file())
            values = {
                "SYSTEMROOT": str(self.base), "PATH": "host", "LANG": "host",
                "CODEX_HOME": "host", "ANTHROPIC_API_KEY": "host", "HTTPS_PROXY": "host",
                "LD_PRELOAD": "host", "PYTHONPATH": "host", "DYLD_LIBRARY_PATH": "host",
            }
            with patch.object(smoke.os, "environ", values):
                env = smoke.environment(root)
            self.assertFalse(set(values).difference({"SYSTEMROOT", "PATH", "LANG"}) & set(env))
            self.assertNotIn("host", env.values())
            self.assertEqual(env["PATH"].split(os.pathsep), [str(root / "empty-bin")])
            self.assertEqual(list(Path(env["PATH"]).iterdir()), [])
            for name in ("HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA", "TMPDIR", "TEMP", "TMP"):
                directory = Path(env[name])
                self.assertTrue(directory.is_dir() and directory.is_relative_to(root))
                if os.name != "nt":
                    self.assertEqual(directory.stat().st_mode & 0o077, 0)
        self.assertFalse(root.exists())
        self.assertTrue(self.exe.exists())

    def test_refuses_to_clean_an_unmarked_or_replaced_workspace(self):
        with self.assertRaises(ValueError):
            with smoke.workspace(self.resources, self.resources):
                self.fail("accepted package directory")
        with self.assertRaises(ValueError):
            with smoke.workspace(self.base, self.resources) as root:
                (root / smoke.MARKER).write_bytes(b"changed")
        self.assertTrue(root.is_dir())
        self.assertTrue(self.exe.exists())

    def test_missing_packaged_interpreter_never_falls_back_to_installed_python(self):
        self.assertEqual(smoke.package(self.resources), (self.runtime, self.exe))
        self.exe.unlink()
        with self.assertRaises((ValueError, OSError)):
            smoke.package(self.resources)
        self.spawn.assert_not_called()

    def test_stdin_allowlist_and_unambiguous_matching_responses(self):
        for frame in (
            b"", b"not-json\n", b'{"id":1,"result":false}', b'{"id":2,"result":1}\n',
            b'{"id":true,"result":1}\n', b'{"id":1,"result":NaN}\n',
            b'{"id":1,"id":1,"result":1}\n', b'{"id":1,"result":true,"error":{}}\n',
            b'{"id":1,"error":{"code":"unexpected"}}\n', b"x" * smoke.LIMIT + b"\n",
        ):
            with self.subTest(size=len(frame)), self.assertRaises(ValueError):
                smoke.RPC(SimpleNamespace(stdin=BytesIO(), stdout=BytesIO(frame)))("history")
        stream = BytesIO()
        replies = b'{"id":1,"error":{"code":"confirmation"}}\n{"id":2,"result":true}\n'
        rpc = smoke.RPC(SimpleNamespace(stdin=stream, stdout=BytesIO(replies)))
        for method in ("state", "settings", "start", "handoff", "link_session", "resume_session", "control"):
            with self.assertRaises(ValueError):
                rpc(method)
        self.assertEqual(stream.getvalue(), b"")
        rpc("restore", reject="confirmation", confirmed=False)
        self.assertIs(rpc("shutdown"), True)
        self.assertEqual([json.loads(row)["id"] for row in stream.getvalue().splitlines()], [1, 2])

    def test_nonzero_exit_extra_output_and_missing_shutdown_ack_fail(self):
        self.spawn.side_effect = None
        child = self.spawn.return_value.__enter__.return_value
        ack = b'{"id":1,"result":true}\n'
        for response, code in ((ack, 1), (ack + b"x", 0), (b'{"id":1,"result":false}\n', 0)):
            child.stdin = BytesIO()
            child.stdout = BytesIO(response)
            child.wait.return_value = child.poll.return_value = code
            with patch.object(smoke.threading, "Timer") as watch, self.assertRaises(ValueError):
                with smoke.session(self.runtime, self.exe, self.base, {}):
                    pass
            watch.return_value.start.assert_called_once()
            watch.return_value.cancel.assert_called_once()
            args = self.spawn.call_args
            self.assertEqual(args.args[0][:8], [str(self.exe), "-E", "-s", "-B", "-S", "-u", "-m", "blackbox"])
            self.assertEqual(args.kwargs["cwd"], self.runtime)
            self.assertFalse(args.kwargs["shell"])

    def test_missing_inputs_and_child_errors_produce_only_fixed_json(self):
        arguments = ["--resources", str(self.resources), "--scratch", str(self.base)]
        for args in (["--bad-option", "private-text"], arguments):
            out, err = StringIO(), StringIO()
            with redirect_stdout(out), redirect_stderr(err), \
                 patch.object(smoke, "exercise", side_effect=RuntimeError("private-text")):
                self.assertEqual(smoke.main(args), 1)
            report = json.loads(out.getvalue())
            self.assertEqual(set(report), {"schema", "status", "stage"})
            self.assertEqual(report["status"], "failed")
            self.assertNotIn("private-text", out.getvalue())
            self.assertNotIn(self.base.name, out.getvalue())
            self.assertEqual(err.getvalue(), "")
        self.assertEqual(list(self.base.iterdir()), [self.resources])
