"""Windows Sandbox only. Run with the packaged runtime. No installed tools needed.

The VM operator disables networking before launch. This test opens no sockets and
does not change networking. The one forced interruption targets the exact child
handle created here, never a PID found by looking up another running application.
"""
from __future__ import annotations

from contextlib import closing, contextmanager
import ctypes
from datetime import UTC, datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import queue
import re
import secrets
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import zlib


def require(condition):
    if not condition:
        raise AssertionError


def verify_session_zero(nonce):
    # A service account name can be localized. Validate the current token's
    # actual SID against WinLocalSystemSid instead of trusting an env variable.
    require(re.fullmatch(r"[a-f0-9]{32}", nonce))
    require(Path(r"C:\Users\WDAGUtilityAccount").is_dir())
    with Path(r"C:\ABXInput\nonce.txt").open("rb") as marker:
        require(marker.read(33) == nonce.encode("ascii"))
    kernel = ctypes.WinDLL("kernel32")
    security = ctypes.WinDLL("advapi32")
    session = ctypes.c_uint32(0xFFFFFFFF)
    require(kernel.ProcessIdToSessionId(os.getpid(), ctypes.byref(session)) and session.value == 0)
    token = ctypes.c_void_p()
    require(security.OpenProcessToken(ctypes.c_void_p(-1), 0x0008, ctypes.byref(token)))
    try:
        size = ctypes.c_uint32()
        security.GetTokenInformation(token, 1, None, 0, ctypes.byref(size))
        require(ctypes.sizeof(ctypes.c_void_p) <= size.value <= 4096)
        info = ctypes.create_string_buffer(size.value)
        require(security.GetTokenInformation(token, 1, info, len(info), ctypes.byref(size)))
        sid = ctypes.c_void_p.from_buffer(info)
        require(sid.value and security.IsWellKnownSid(sid, 22))
    finally:
        kernel.CloseHandle(token)


def guest_arguments():
    nonce = os.environ.get("ABX_GUEST_NONCE", "")
    require(os.name == "nt" and nonce.strip())
    if os.environ.get("ABX_WSB_SESSION0") == "1":
        verify_session_zero(nonce)
        account = "system-session0"
    else:
        name = ctypes.create_unicode_buffer(257)
        size = ctypes.c_uint32(len(name))
        require(ctypes.WinDLL("advapi32").GetUserNameW(name, ctypes.byref(size)))
        require(name.value.casefold() == "wdagutilityaccount")
        account = "wdag-interactive"
    require(len(sys.argv) == 5 and set(sys.argv[1::2]) == {"--runtime", "--report"})
    options = dict(zip(sys.argv[1::2], sys.argv[2::2]))
    runtime = Path(options["--runtime"])
    target = Path(options["--report"])
    require(target.parent == Path(r"C:\ABXResult"))
    require(re.fullmatch(r"[\w-]{1,90}\.json", target.name) and not os.path.isreserved(target))
    require(runtime.is_absolute() and runtime.drive.casefold() == "c:")
    require(tuple(s.lower() for s in runtime.parts[-3:]) == ("resources", "runtime", "python.exe"))
    require(".." not in runtime.parts and runtime.is_file() and target.parent.is_dir())
    require(Path(sys.executable).samefile(runtime) and not target.exists())
    return runtime, target, sha256(nonce.encode("utf-8")).hexdigest(), account


def environment(base):
    home, scratch = base / "user", base / "temp"
    for folder in (home, home / "Roaming", home / "Local", scratch):
        folder.mkdir(exist_ok=True)
    env = {k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT") if k in os.environ}
    env.update({
        "PATH": str(Path(env["SYSTEMROOT"]) / "System32"),
        "HOME": str(home), "USERPROFILE": str(home),
        "APPDATA": str(home / "Roaming"), "LOCALAPPDATA": str(home / "Local"),
        "TEMP": str(scratch), "TMP": str(scratch),
    })
    return env


class Channel:
    def __init__(self, child, sentinel):
        self.child = child
        self.sentinel = sentinel
        self.number = 0
        self.inbox = queue.Queue()
        self.reader = threading.Thread(target=self.read, daemon=True)
        self.reader.start()

    def read(self):
        try:
            for line in self.child.stdout:
                self.inbox.put(line)
        finally:
            self.inbox.put(b"")

    def call(self, method, **params):
        self.number += 1
        msg = {"id": self.number, "method": method, "params": params}
        self.child.stdin.write(json.dumps(msg).encode("utf-8") + b"\n")
        self.child.stdin.flush()
        line = self.inbox.get(timeout=30)
        require(line and self.sentinel not in line)
        response = json.loads(line)
        require(response.get("id") == self.number and "error" not in response)
        return response["result"]

    def latest(self, key):
        return self.call("history", project=key, limit=1)[0]

    def await_saved_bytes(self, key, file, raw):
        earlier = self.latest(key)["id"]
        file.write_bytes(raw)
        deadline = time.monotonic() + 25
        while time.monotonic() < deadline:
            current = self.latest(key)["id"]
            if current != earlier:
                preview = self.call("preview", project=key, snapshot=current, path=file.name)
                if preview["after"].encode("utf-8") == raw:
                    return current
            time.sleep(0.25)
        raise TimeoutError

    def interrupt(self):
        require(self.child.poll() is None)
        self.child.kill()
        require(self.child.wait(timeout=10) != 0)

    def shutdown(self):
        require(self.call("shutdown") is True)
        require(self.child.wait(timeout=15) == 0)


@contextmanager
def service(runtime, base, marker):
    args = [str(runtime), "-E", "-s", "-B", "-u", "-m", "blackbox", "--data", str(base / "data")]
    with subprocess.Popen(args, cwd=runtime.parent, env=environment(base), stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          creationflags=subprocess.CREATE_NO_WINDOW) as child:
        try:
            client = Channel(child, marker)
            yield client
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=10)


def inspect(base, marker):
    checked, blocks = 0, 0
    for file in (base / "data").rglob("*"):
        if not file.is_file():
            continue
        raw = file.read_bytes()
        require(marker not in raw and marker.decode("ascii").encode("utf-16le") not in raw)
        if not raw.startswith(b"SQLite format 3\x00"):
            continue
        with closing(sqlite3.connect(file.as_uri() + "?mode=ro", uri=True)) as db:
            require(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)])
            require(db.execute("PRAGMA foreign_key_check").fetchone() is None)
            checked += 1
            if db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='blocks'").fetchone():
                for (blob,) in db.execute("SELECT compressed FROM blocks"):
                    require(marker not in zlib.decompress(blob))
                    blocks += 1
    require(checked and blocks)
    return {"sqlite_databases_checked": checked, "blocks_inflated": blocks}


def exercise(runtime, base, report):
    checks = report["checks"]

    @contextmanager
    def check(name):
        checks[name] = False
        report["failure_step"] = name
        yield
        checks[name] = True
        report.pop("failure_step")

    original, bad = b"value = 1\n", b"value = -1\n"
    marker = secrets.token_hex(18).encode("ascii")
    project, target = base / "Project A", base / "Project B"
    main, keep, private = project / "main.py", project / "keep.txt", project / ".env.local"
    goal = "Prepare the offline calendar"
    decision = "Preserve leap years"
    saved_note = "Inspect the next fixture"
    with check("fresh_fixture"):
        for folder in (base / "data", project, target):
            folder.mkdir()
        main.write_bytes(original)
        keep.write_bytes(b"A\n")
        private.write_bytes(b"OPAQUE=" + marker)
        (target / "target.py").write_bytes(b"keep = True\n")

    with service(runtime, base, marker) as client:
        call = client.call
        with check("empty_library"):
            empty = call("state")
            require(not empty["projects"])
        with check("fresh_library_launch_policy"):
            require({"claude", "antigravity"} <= set(empty["blocked_agents"]))
            require(not any(a["available"] for a in empty["agents"]))
        with check("protect_and_capture"):
            sender = call("protect", root=str(project), agent="codex", goal=goal)
            require(sender["active"])
            key = sender["id"]
            call("capture", project=key)
            snapshot = client.latest(key)
            require(snapshot["files"] == 2 and snapshot["skipped"] >= 1)
            call("add_note", project=key, kind="decision", text=decision)
        with check("bad_edit_preview"):
            main.write_bytes(bad)
            keep.write_bytes(b"B\n")
            call("capture", project=key)
            options = {"project": key, "snapshot": snapshot["id"]}
            rows = {item["path"]: item for item in call("diff", **options)}
            require(set(rows) == {"main.py", "keep.txt"})
            require(rows[main.name]["before"] == sha256(bad).hexdigest())
            preview = call("preview", path=main.name, **options)
            require(preview["before"].encode() == bad and preview["after"].encode() == original)
            older = call("preview", path=main.name, saved=True, **options)
            require(older["before"] is None and older["before_hash"] is None
                    and older["after"].encode() == original and older["after_hash"] == sha256(original).hexdigest())
        with check("selective_restore"):
            result = call("restore", paths=[main.name], expected={main.name: rows[main.name]["before"]},
                          confirmed=True, **options)
            require(result["restored"] == 1 and main.read_bytes() == original)
            require(keep.read_bytes() == b"B\n" and private.read_bytes() == b"OPAQUE=" + marker)
        with check("pre_restore_backup"):
            backup = result["backup"]["id"]
            require(call("preview", project=key, snapshot=backup, path=main.name)["after"].encode() == bad)
        with check("local_handoff_import"):
            packet = call("packet", project=key, target="claude", language="en")
            require(call("inspect_packet", text=packet["json"])["packet"] == packet["packet"])
            require(base.name not in packet["json"] and decision in packet["json"])
            other = call("protect", root=str(target), agent="claude", goal="Receive a local brief")["id"]
            require(other != key)
            call("import_packet", project=other, text=packet["json"], confirmed=True)
            require(goal in json.dumps(call("events", project=other)))
            require((target / "target.py").read_bytes() == b"keep = True\n")
        with check("automatic_capture"):
            saved = client.await_saved_bytes(key, main, b"value = 3\n")
            call("add_note", project=key, kind="decision", text=saved_note)
        with check("interrupt_owned_service"):
            client.interrupt()

    with service(runtime, base, marker) as client:
        with check("restart_and_recover"):
            state = client.call("state")
            require(state["interrupted"])
            require({p["id"] for p in state["projects"] if p["active"]} == {key, other})
            require(client.latest(key)["id"] == saved)
            require(saved_note in json.dumps(client.call("events", project=key)))
            require(goal in json.dumps(client.call("events", project=other)))
            require(client.call("preview", project=key, snapshot=saved, path=main.name)["after"] == "value = 3\n")
            require(client.call("preview", project=key, snapshot=backup, path=main.name)["after"].encode() == bad)
        with check("watcher_resumed"):
            final = client.await_saved_bytes(key, main, b"value = 4\n")
            client.call("acknowledge")
            client.shutdown()

    with service(runtime, base, marker) as client:
        with check("clean_reopen"):
            require(not client.call("state")["interrupted"] and client.latest(key)["id"] == final)
            client.shutdown()
    with check("sqlite_integrity_and_sentinel"):
        report.update(inspect(base, marker))


def main():
    try:
        runtime, target, nonce_hash, account = guest_arguments()
    except Exception:
        return 2
    report = {
        "schema": "agent-blackbox.guest.v1", "nonce_sha256": nonce_hash, "guest_account": account,
        "started_utc": datetime.now(UTC).isoformat(), "checks": {}, "passed": False,
        "result": "FAIL", "provider_launches_requested": 0,
        "network_verification": "external_vm_configuration_required",
    }
    try:
        if account == "system-session0":
            scratch = Path(r"C:\Windows\Temp")
            require(scratch.resolve(strict=True) == scratch and scratch.is_dir())
        else:
            scratch = (Path(os.environ["LOCALAPPDATA"]) / "Temp").resolve(strict=True)
            require(scratch.is_relative_to(Path(r"C:\Users")) and scratch.is_relative_to(Path.home()))
        with tempfile.TemporaryDirectory(prefix="ABX-guest-", dir=scratch) as temp:
            exercise(runtime, Path(temp), report)
        report.update(result="PASS", passed=True)
    except Exception as exc:
        report["exception_type"] = type(exc).__name__
        report.setdefault("failure_step", "guest_setup_or_cleanup")
    report["finished_utc"] = datetime.now(UTC).isoformat()
    try:
        with target.open("x", encoding="utf-8") as stream:
            json.dump(report, stream, indent=2)
            stream.write("\n")
    except OSError:
        return 3
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
