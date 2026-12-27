"""Opt-in fault for one fresh live_mixed test child only.

Retain a reference to the process the scheduler created in this Python
interpreter. No looking up an existing process for termination, no proxy,
authentication or desktop configuration changes. No control over other jobs.
"""
from contextlib import contextmanager
import os
from pathlib import Path
import re
import subprocess
import threading


def exact_child(argv, cwd, parent, binary):
    """Only a first-attempt native Codex test job in this private run."""
    return (
        type(argv) is list and bool(argv) and all(type(v) is str for v in argv)
        and Path(argv[0]) == binary and binary.is_absolute() and binary.name.casefold() == "codex.exe"
        and cwd.is_absolute() and cwd.name == "tests-1" and cwd.parent.parent == parent
        and bool(re.fullmatch("[0-9a-f]{32}", cwd.parent.name))
        and argv[1:] == ["exec", "--json", "--sandbox", "workspace-write", "--skip-git-repo-check",
                         "--cd", str(cwd), "-"]
    )


class SoleTestChild:
    def __init__(self, directory, executable):
        self.directory = directory
        self.binary = executable
        self.owner = os.getpid()
        self.child = self.cwd = None
        self.used = self.duplicate = False
        self.lock = threading.Lock()

    @contextmanager
    def track(self):
        # Test-local observation only. The real constructor still creates the
        # suspended child, attaches its Windows job and resumes it unchanged.
        from blackbox import jobs_process
        constructor = jobs_process._OwnedTree

        def remember(argv, cwd, env):
            tree = constructor(argv, cwd, env)
            folder = Path(cwd)
            if exact_child(argv, folder, self.directory, self.binary):
                with self.lock:
                    if self.child is not None:
                        self.duplicate = True
                    elif tree.handle:
                        self.child, self.cwd = tree.process, folder
            return tree

        jobs_process._OwnedTree = remember
        try:
            yield
        finally:
            jobs_process._OwnedTree = constructor

    def interrupt(self, run, task, identity, native_identity, now):
        with self.lock:
            child = self.child
            if (os.name != "nt" or os.getpid() != self.owner or self.used or self.duplicate
                    or not isinstance(child, subprocess.Popen) or not identity
                    or task["id"] != "tests" or task["agent"] != "codex" or task["status"] != "running"
                    or task["attempt"] != 1 or task["pid"] != child.pid
                    or self.cwd != self.directory / run / "tests-1"
                    or str(self.cwd) != task["workspace"] or self.cwd.resolve(strict=True) != self.cwd
                    or not exact_child(child.args, self.cwd, self.directory, self.binary)
                    or child.poll() is not None or native_identity(child.pid, self.binary) != identity):
                raise ValueError("unconfirmed_disposable_worker")
            self.used = True
            started = now()
            # Popen on Windows targets its retained process handle. Never
            # select a process by image, window, port, command line or PID.
            child.terminate()
            code = child.wait(timeout=10)
            if code != 1:
                raise ValueError("interruption_not_observed")
            return {"at": started, "confirmed_at": now(), "exit_code": code, "identity": identity,
                    "role": "tests", "attempt": 1, "retained_child_handle": True}
