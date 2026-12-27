"""Independent JSON-lines client. No imports from the product under test."""

from __future__ import annotations

import json
import os
from pathlib import Path
import queue
import shutil
import subprocess
import sys
import threading
import time
from typing import Any


def isolated_environment(folder: Path) -> dict[str, str]:
    """Start with an allowlist, never forwarding provider keys, tokens or proxies."""
    env = {
        key.upper(): value
        for key, value in os.environ.items()
        if key.upper() in {"SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "LANG", "LC_ALL"}
    }
    profile = folder / "test-user"
    profile.mkdir(exist_ok=True)
    scratch = folder / "scratch"
    scratch.mkdir(exist_ok=True)
    git = shutil.which("git")
    search = [str(Path(git).parent)] if git else []
    if os.name == "nt":
        search.append(str(Path(env["SYSTEMROOT"]) / "System32"))
    env.update({
        "PATH": os.pathsep.join(search),
        "USERPROFILE": str(profile),
        "HOME": str(profile),
        "APPDATA": str(profile / "Roaming"),
        "LOCALAPPDATA": str(profile / "Local"),
        "XDG_CONFIG_HOME": str(profile / "config"),
        "XDG_DATA_HOME": str(profile / "data"),
        "TEMP": str(scratch),
        "TMP": str(scratch),
        "TMPDIR": str(scratch),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_TERMINAL_PROMPT": "0",
        "PYTHONUTF8": "1",
        "PYTHONNOUSERSITE": "1",
    })
    return env


def require(condition: object, message: str) -> None:
    if not condition:
        raise AssertionError(message)


class Client:
    def __init__(self, folder: Path, markers: list[str], packaged_python: Path | None):
        self.folder = folder
        self.markers = [marker.encode("ascii") for marker in markers]
        self.number = 0
        self.outstanding: int | None = None
        self.timeout_diagnostic: dict | None = None
        self.forced_cleanup = False
        self.out: queue.Queue[bytes] = queue.Queue()
        self.stderr_lines = 0
        self.violations = 0
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        if packaged_python:
            # Keep the packaged invocation in sync with desktop/bridge.cjs.
            args = [str(packaged_python), "-E", "-s", "-B", "-u", "-m", "blackbox",
                    "--data", str(folder / "data")]
            cwd = packaged_python.parent
        else:
            launcher = Path(__file__).resolve().with_name("guarded_service.py")
            args = [sys.executable, "-I", "-B", "-u", "-X", "utf8", str(launcher), str(folder)]
            cwd = folder
        self.cwd = cwd
        self.child = subprocess.Popen(
            args,
            cwd=cwd,
            env=isolated_environment(folder),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=flags,
        )
        self.readers = [
            threading.Thread(target=self._read, args=(self.child.stdout, True), daemon=True),
            threading.Thread(target=self._read, args=(self.child.stderr, False), daemon=True),
        ]
        for reader in self.readers:
            reader.start()

    def _read(self, stream, is_out: bool) -> None:
        try:
            for line in stream:
                if any(marker in line for marker in self.markers):
                    self.violations += 1
                if is_out:
                    self.out.put(line)
                else:
                    self.stderr_lines += 1
        finally:
            if is_out:
                self.out.put(b"")

    def send(self, method: str, **params: Any) -> None:
        self.number += 1
        request = {"id": self.number, "method": method, "params": params}
        self.child.stdin.write(json.dumps(request, ensure_ascii=False).encode("utf-8") + b"\n")
        self.child.stdin.flush()

    def call(self, method: str, *, reject: bool = False, response_timeout: int = 30, **params: Any) -> Any:
        # Never retry a timed-out command. Shutdown is the only permitted
        # follow-up, and it may receive the original late frame before its own.
        require(self.outstanding is None or method == "shutdown", "an earlier reply remains outstanding")
        self.send(method, **params)
        start = time.monotonic()
        while True:
            try:
                line = self.out.get(timeout=max(0, response_timeout - (time.monotonic() - start)))
            except queue.Empty as exc:
                if self.timeout_diagnostic is None:
                    self.outstanding = self.number
                    self.timeout_diagnostic = {
                        "at_unix_s": int(time.time()),
                        "wait_s": round(time.monotonic() - start, 3),
                        "child_running": self.child.poll() is None,
                        "reader_alive": self.readers[0].is_alive(),
                        "frames_queued": self.out.qsize(),
                        "late_reply_during_shutdown": False,
                    }
                raise TimeoutError(f"{method} received no reply within {response_timeout} seconds") from exc
            require(line, f"service closed during {method} (stderr lines: {self.stderr_lines})")
            require(not self.violations, "a credential sentinel appeared in a service reply or diagnostic")
            reply = json.loads(line)
            ident = reply.get("id")
            require(type(ident) is int, "invalid reply ID")
            if self.outstanding is not None and ident == self.outstanding:
                self.outstanding = None
                self.timeout_diagnostic["late_reply_during_shutdown"] = True
                continue
            require(self.outstanding is None and ident == self.number, f"{method} reply had the wrong request ID")
            break
        if reject:
            require("error" in reply and "result" not in reply, f"{method} accepted a rejected input")
            require(isinstance(reply["error"], dict), f"{method} returned an invalid error envelope")
            return reply["error"].get("code")
        if "error" in reply:
            code = str(reply["error"].get("code", "unknown"))
            code = code if code.replace("_", "").isalnum() and len(code) < 48 else "unknown"
            raise AssertionError(f"{method} unexpectedly failed with {code}")
        require("result" in reply, f"{method} had no result")
        return reply["result"]

    def assert_frame_rejected(self, raw: bytes) -> None:
        self.child.stdin.write(raw + b"\n")
        self.child.stdin.flush()
        try:
            line = self.out.get(timeout=12)
        except queue.Empty as exc:
            raise AssertionError("service stalled on an invalid frame") from exc
        require(line, "malformed input terminated the service")
        reply = json.loads(line)
        require("error" in reply and "result" not in reply, "invalid frame was accepted")

    def check_exclusive_access(self) -> None:
        # If locking regresses, send a shutdown to the duplicate child only.
        request = b'{"id":1,"method":"state"}\n{"id":2,"method":"shutdown"}\n'
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        duplicate = subprocess.run(
            self.child.args, cwd=self.cwd, env=isolated_environment(self.folder),
            input=request, capture_output=True, timeout=12, creationflags=flags,
        )
        require(duplicate.returncode != 0 and not duplicate.stdout,
                "a second service obtained the same library")
        require(not any(m in duplicate.stderr for m in self.markers),
                "credential sentinel leaked into a startup diagnostic")

    def close(self, *, crash: bool = False, lost_parent: bool = False) -> None:
        try:
            if lost_parent:
                require(self.child.poll() is None, "service exited before simulated desktop failure")
                self.child.stdin.close()
                require(self.child.wait(timeout=12) == 0, "an abandoned service failed to release its lock")
            elif self.child.poll() is None and not crash:
                self.call("shutdown")
                require(self.child.wait(timeout=12) == 0, "unclean service exit after shutdown")
            elif crash:
                require(self.child.poll() is None, "child exited before deliberate interruption")
            else:
                raise AssertionError("service exited unexpectedly")
        finally:
            if self.child.poll() is None:
                self.forced_cleanup = not crash
                self.child.kill()
                self.child.wait(timeout=10)
            for reader in self.readers:
                reader.join(timeout=3)
            for stream in (self.child.stdin, self.child.stdout, self.child.stderr):
                stream.close()
            require(not self.violations, "credential visible on a service output stream")
