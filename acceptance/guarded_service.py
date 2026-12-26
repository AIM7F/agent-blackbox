"""Launch the source service with process-local, externally observable fault probes.

The release service has no test switch. This launcher only runs in the source
acceptance suite. The worker receives an isolated fixture directory and starts
the same package entry point as the desktop application.
"""

from __future__ import annotations

import ctypes
import json
import os
from pathlib import Path
import runpy
import shutil
import socket
import subprocess
import sys
import time


def windows_resume_check(args: tuple, expected: dict) -> bool:
    """Inspect a synthetic Windows request just before it would reach CreateProcess."""
    from ctypes import wintypes as w

    program, command, cwd, env = args
    if not isinstance(command, str) or not command or not isinstance(env, dict):
        return False
    split = ctypes.WinDLL("shell32").CommandLineToArgvW
    split.argtypes = (w.LPCWSTR, ctypes.POINTER(ctypes.c_int))
    split.restype = ctypes.POINTER(w.LPWSTR)
    free = ctypes.WinDLL("kernel32").LocalFree
    free.argtypes, free.restype = (w.HLOCAL,), w.HLOCAL
    count = ctypes.c_int()
    raw = split(command, ctypes.byref(count))
    if not raw:
        return False
    try:
        argv = raw[:count.value]
    finally:
        free(raw)
    scopes = {"CODEX_HOME", "CLAUDE_CONFIG_DIR", "GEMINI_CLI_HOME"}
    private = {"OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY", "BLACKBOX_QA_AMBIENT"}
    return (
        argv == expected["argv"] and (not program or program == expected["argv"][0])
        and str(cwd) == expected["cwd"]
        and {name.upper(): value for name, value in env.items() if name.upper() in scopes}
        == expected["selectors"]
        and not {name.upper() for name in env} & private
    )


def main() -> None:
    fixture = Path(sys.argv[1]).resolve(strict=True)
    if not (fixture / ".acceptance-fixture").is_file():
        raise RuntimeError("expected an independent acceptance fixture")
    evidence = fixture / "probe"
    git = shutil.which("git.exe" if os.name == "nt" else "git")
    expected_git = os.path.normcase(os.path.realpath(git)) if git else None
    block_network = {
        "socket.connect",
        "socket.bind",
        "socket.sendto",
        "socket.sendmsg",
        "socket.gethostbyaddr",
        "socket.gethostbyname",
        "socket.getaddrinfo",
        "socket.getnameinfo",
    }
    # Interrupt only a prepared restore of two ordinary files in this fixture.
    armed = evidence / "interrupt"
    reject_write = evidence / "reject-write"
    reject_read = evidence / "reject-read"
    lock_target = os.path.normcase(str(fixture / "transient" / "locked.py"))
    first_write = evidence / "first-write"
    second_write = evidence / "second-write"
    controlled_targets = {
        os.path.normcase(str(fixture / "crash" / name))
        for name in ("one.py", "two.py")
    }
    private_names = {".env.local", "auth.json", "credentials.json", ".credentials.json"}
    self_test = True

    def audit(event: str, args: tuple) -> None:
        if event == "open" and isinstance(args[0], (bytes, str)):
            name = os.path.basename(os.fsdecode(args[0])).casefold()
            if name in private_names:
                (evidence / "private-open").touch()
                raise PermissionError("credential container access refused by acceptance probe")
            if (name == "locked.py" and reject_read.exists()
                    and os.path.normcase(os.path.abspath(os.fsdecode(args[0]))) == lock_target):
                (evidence / "read-attempt").touch()
                raise PermissionError("simulated inaccessible source file")
        if event in block_network:
            if not self_test:
                with (evidence / "network-attempts").open("a", encoding="ascii") as log:
                    log.write(event + "\n")
            raise PermissionError("network unavailable in source acceptance process")
        if event in {"os.system", "os.exec", "os.posix_spawn", "subprocess.Popen"}:
            name = os.fsdecode(args[0]) if args and args[0] else ""
            # Windows Popen emits a command-line string and an empty explicit
            # executable for a list invocation. Match only the exact Git prefix.
            if os.name == "nt" and git and event == "subprocess.Popen" and not name:
                prefix = subprocess.list2cmdline([git]) + " --no-pager --git-dir "
                if isinstance(args[1], str) and args[1].casefold().startswith(prefix.casefold()):
                    name = git
            executable = shutil.which(name) if name and event == "subprocess.Popen" else None
            if not (
                expected_git
                and executable
                and os.path.normcase(os.path.realpath(executable)) == expected_git
            ):
                resume = evidence / "expected-resume.json"
                if os.name == "nt" and event == "subprocess.Popen" and resume.is_file():
                    expected = json.loads(resume.read_text(encoding="utf-8"))
                    if windows_resume_check(args, expected):
                        (evidence / "resume-intercepted").touch()
                        raise PermissionError("fixture resume intercepted before process creation")
                (evidence / "unexpected-child").touch()
                raise PermissionError("unexpected child process in offline acceptance")
        # CPython emits this event immediately before both replace and rename.
        if event == "os.rename" and armed.exists():
            target = os.path.normcase(os.path.abspath(os.fsdecode(args[1])))
            if target in controlled_targets:
                if first_write.exists():
                    second_write.touch()
                    if reject_write.is_file():
                        # Reject exactly one replacement. Recovery remains able
                        # to write back all files which had already changed.
                        reject_write.unlink()
                        armed.unlink()
                        raise PermissionError("simulated locked replacement target")
                    # Only the parent can kill its own child. A watchdog protects
                    # developers if the harness itself exits unexpectedly.
                    deadline = time.monotonic() + 30
                    while armed.exists() and time.monotonic() < deadline:
                        time.sleep(0.05)
                else:
                    first_write.touch()

    sys.addaudithook(audit)
    if not (evidence / "no-faults").is_file():
        try:
            # Probe a loopback address only. A successful block occurs before connect.
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
                probe.connect(("127.0.0.1", 9))
        except PermissionError as exc:
            if str(exc) != "network unavailable in source acceptance process":
                raise
            (evidence / "network-block-verified").touch()
        else:
            raise RuntimeError("process-local network probe did not intercept connect")
    self_test = False
    # Synthetic values in this isolated child only. No host account data is
    # forwarded by the parent. Provider requests must not inherit these keys.
    if (evidence / "test-ambient").exists():
        for key in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY", "BLACKBOX_QA_AMBIENT"):
            os.environ[key] = "fictional-fixture"
    source = fixture / "source"
    if not (source / "blackbox" / "__main__.py").is_file():
        raise RuntimeError("missing test source snapshot")
    sys.path.insert(0, str(source))
    sys.argv = ["blackbox", "--data", str(fixture / "data")]
    runpy.run_module("blackbox", run_name="__main__", alter_sys=True)


if __name__ == "__main__":
    main()
