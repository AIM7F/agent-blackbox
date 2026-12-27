"""Exercise a trusted packaged service in a disposable workspace, without the GUI.

python -ISB acceptance/native_smoke.py --resources <resources> [--scratch <existing-dir>]

Suitable for an offline CI guest. No imports from the source checkout. A private
environment limits discovery, but is not an OS sandbox for untrusted binaries.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
import threading


SCHEMA = "native-smoke-v1"
LIMIT = 1024 * 1024
MARKER = ".agent-blackbox-native-smoke"
# Deliberately omit state, which would search for installed provider binaries.
METHODS = frozenset({
    "protect", "pause", "capture", "history", "diff", "preview", "restore", "packet",
    "write_export", "inspect_file", "project_path", "shutdown",
})
GOAL = "Check a selective recovery."
FILE, OTHER = "calc.py", "notes.txt"
ORIGINAL = {FILE: "VALUE = 1\n", OTHER: "First draft\n"}
EDITED = {FILE: "VALUE = 25\n", OTHER: "保留这次修改\n"}
RESTORED = {**EDITED, FILE: ORIGINAL[FILE]}


def require(ok):
    if not ok:
        raise ValueError("native_smoke")


class Arguments(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError("arguments")


def local_directory(value):
    path = Path(value)
    require(not str(path).startswith(("//", "\\\\")))
    directory = path.resolve(strict=True)
    require(directory.is_dir() and not str(directory).startswith(("//", "\\\\")))
    return directory


def package(resources):
    runtime = resources / "runtime"
    executable = runtime / ("python.exe" if os.name == "nt" else "bin/python3.13")
    require(local_directory(runtime) == runtime)
    for path in (executable, runtime / "blackbox/__main__.py", runtime / "blackbox/__init__.py"):
        require(path.resolve(strict=True).is_relative_to(runtime) and path.is_file())
    require(os.access(executable, os.X_OK))
    return runtime, executable


def _regular(path, size):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size == size)
    return path.read_bytes()


@contextmanager
def workspace(parent, resources):
    # Never reuse a caller-supplied directory as the test workspace. Only the
    # fresh child carrying our original marker is eligible for removal.
    require(not parent.is_relative_to(resources) and os.pathsep not in str(parent))
    root = Path(tempfile.mkdtemp(prefix="abb-smoke-", dir=parent))
    identity = root.lstat()
    marker = root / MARKER
    proof = secrets.token_bytes(32)
    with marker.open("xb") as stream:
        stream.write(proof)
    try:
        require(root.parent == parent and root.resolve(strict=True) == root)
        require(os.name == "nt" or not identity.st_mode & 0o077)
        yield root
    finally:
        require(root.parent == parent and root.resolve(strict=True) == root)
        require(os.path.samestat(identity, root.lstat()) and _regular(marker, len(proof)) == proof)
        shutil.rmtree(root)


def environment(root):
    home = root / "home"
    for name in ("home", "empty-bin", "temporary", "config", "cache", "local", "roaming", "state"):
        (root / name).mkdir(mode=0o700)
    require(os.name == "nt" or not home.lstat().st_mode & 0o077)
    # No inherited PATH, user profile selectors, proxies, Python flags or keys.
    env = {
        "PATH": str(root / "empty-bin"), "HOME": str(home), "USERPROFILE": str(home),
        "APPDATA": str(root / "roaming"), "LOCALAPPDATA": str(root / "local"),
        "XDG_CONFIG_HOME": str(root / "config"), "XDG_DATA_HOME": str(root / "local"),
        "XDG_STATE_HOME": str(root / "state"), "XDG_CACHE_HOME": str(root / "cache"),
        "LANG": "C", "LC_ALL": "C", "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0",
    }
    env.update(dict.fromkeys(("TMPDIR", "TEMP", "TMP"), str(root / "temporary")))
    if os.name == "nt":
        env["SYSTEMROOT"] = env["WINDIR"] = os.environ["SYSTEMROOT"]
        env["HOMEDRIVE"], env["HOMEPATH"] = os.path.splitdrive(str(home))
    return env


def unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs))
    return result


def decode(data):
    return json.loads(data.decode("utf-8"), object_pairs_hook=unique,
                      parse_constant=lambda _: require(False))


class RPC:
    def __init__(self, child):
        self.child = child
        self.count = 0

    def __call__(self, method, *, reject=None, **params):
        require(method in METHODS)
        self.count += 1
        request = {"id": self.count, "method": method, "params": params}
        frame = json.dumps(request, allow_nan=False).encode() + b"\n"
        require(len(frame) <= LIMIT)
        self.child.stdin.write(frame)
        self.child.stdin.flush()
        line = self.child.stdout.readline(LIMIT + 1)
        require(len(line) <= LIMIT and line.endswith(b"\n"))
        reply = decode(line)
        require(type(reply) is dict and type(reply.get("id")) is int and reply["id"] == self.count)
        if reject is not None:
            require(set(reply) == {"id", "error"} and reply["error"]["code"] == reject)
            return
        require(set(reply) == {"id", "result"})
        return reply["result"]


@contextmanager
def session(runtime, executable, root, env):
    argv = [str(executable), "-E", "-s", "-B", "-S", "-u", "-m", "blackbox",
            "--data", str(root / "library")]
    with subprocess.Popen(
        argv, cwd=runtime, env=env, shell=False, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    ) as child:
        # A blocked read/write or shutdown must not wedge CI indefinitely.
        # Only this specific child is owned, never any unrelated local process.
        watchdog = threading.Timer(90, child.kill)
        watchdog.daemon = True
        watchdog.start()
        try:
            rpc = RPC(child)
            yield rpc
            require(rpc("shutdown") is True)
            child.stdin.close()
            require(child.stdout.read(1) == b"" and child.wait(timeout=10) == 0)
        finally:
            watchdog.cancel()
            watchdog.join()
            if child.poll() is None:
                child.kill()


def check_files(project, expected):
    require({p.name for p in project.iterdir()} == set(expected))
    for name, value in expected.items():
        data = value.encode()
        require(_regular(project / name, len(data)) == data)


def compare(rpc, key, snapshot):
    changes = rpc("diff", project=key, snapshot=snapshot)
    require(len(changes) == 2 and {item["path"] for item in changes} == set(ORIGINAL))
    for change in changes:
        name = change["path"]
        require(change["kind"] == "modified")
        require(change["before"] == sha256(EDITED[name].encode()).hexdigest())
        require(change["after"] == sha256(ORIGINAL[name].encode()).hexdigest())
    preview = rpc("preview", project=key, snapshot=snapshot, path=FILE)
    require(preview["before"] == EDITED[FILE] and preview["after"] == ORIGINAL[FILE])
    require(preview["before_hash"] == sha256(EDITED[FILE].encode()).hexdigest())
    return {"project": key, "snapshot": snapshot, "paths": [FILE], "expected": {FILE: preview["before_hash"]}}


def check_history(rpc, key, ids):
    rows = rpc("history", project=key, saved=True)
    require([r["id"] for r in rows] == ids)
    require([r["reason"] for r in rows] == ["restore", "before-restore", "manual", "initial"])
    for index, contents in enumerate((RESTORED, EDITED, ORIGINAL)):
        for path, text in contents.items():
            item = rpc("preview", project=key, snapshot=ids[index], path=path, saved=True)
            require(item["after"] == text and item["after_hash"] == sha256(text.encode()).hexdigest())


def export_summary(rpc, key, file):
    view = rpc("packet", project=key, saved=True, language="en")
    packet, body = view["packet"], view["json"]
    require(view["saved_only"] is True and packet["extensions"]["org.agentblackbox.history"] == "saved-only")
    require(packet["format"] == "agent-blackbox.continuity" and packet["version"] == "1.0")
    require(packet["project"]["goal"] == GOAL and packet["runs"] == [])
    require(packet["snapshot"]["reason"] == "restore" and packet["snapshot"]["files"] == 2)
    require(file.parent.name not in body and decode(body.encode()) == packet)
    require(rpc("write_export", confirmed=True, file=str(file), format="json", text=body) is True)
    require(_regular(file, len(body.encode())) == body.encode())
    return packet


def exercise(runtime, executable, root, report):
    env = environment(root)
    project = root / "Sample 工程"
    project.mkdir(mode=0o700)
    file = root / "summary.json"
    for name, text in ORIGINAL.items():
        (project / name).write_bytes(text.encode())
    report["stage"] = "protect"
    with session(runtime, executable, root, env) as first:
        enrolled = first("protect", root=str(project), goal=GOAL)
        key = enrolled["id"]
        require(enrolled["active"] is True and enrolled["latest"]["files"] == 2)
        # Pause automatic polling to make the exact manual history deterministic.
        require(first("pause", project=key)["active"] is False)
        saved = first("capture", project=key)
        require(saved["reason"] == "manual" and saved["files"] == 2)
        for name, text in EDITED.items():
            (project / name).write_bytes(text.encode())
        report["stage"] = "cancel"
        request = compare(first, key, saved["id"])
        first("restore", reject="confirmation", confirmed=False, **request)
        check_files(project, EDITED)
        require(len(first("history", project=key)) == 2)
        report["stage"] = "restore"
        require(compare(first, key, saved["id"]) == request)
        result = first("restore", confirmed=True, **request)
        require(type(result["restored"]) is int and result["restored"] == 1)
        check_files(project, RESTORED)
        ids = [result["snapshot"]["id"], result["backup"]["id"], saved["id"], enrolled["latest"]["id"]]
        require(len(set(ids)) == 4)
        report["stage"] = "backup"
        check_history(first, key, ids)
        report["stage"] = "export"
        packet = export_summary(first, key, file)
        report["stage"] = "shutdown"
    report["stage"] = "reopen"
    with session(runtime, executable, root, env) as second:
        require(Path(second("project_path", project=key)) == project)
        check_history(second, key, ids)
        require(second("inspect_file", file=str(file))["packet"] == packet)
        require(second("packet", project=key, saved=True)["packet"] == packet)
        check_files(project, RESTORED)
        report["stage"] = "shutdown"
    report.update(rpc_calls=first.count + second.count, clean_exits=2, snapshots=len(ids),
                  restored=result["restored"], cancelled=True, backup_verified=True,
                  summary_verified=True, reopened=True)


def main(argv=None):
    report = {"schema": SCHEMA, "status": "failed", "stage": "arguments"}
    try:
        parser = Arguments(add_help=False, allow_abbrev=False)
        parser.add_argument("--resources", required=True)
        parser.add_argument("--scratch")
        options = parser.parse_args(argv)
        report["stage"] = "package"
        resources = local_directory(options.resources)
        runtime, executable = package(resources)
        report["stage"] = "workspace"
        scratch = options.scratch or (os.environ.get("TEMP") if os.name == "nt" else os.environ.get("TMPDIR") or "/tmp")
        with workspace(local_directory(scratch), resources) as root:
            exercise(runtime, executable, root, report)
            report["stage"] = "cleanup"
        report.update(status="passed", stage="complete")
    except (Exception, KeyboardInterrupt):
        # Nothing from a path, a provider, stderr or an RPC failure is public.
        report = {"schema": SCHEMA, "status": "failed", "stage": report["stage"]}
    print(json.dumps(report, sort_keys=True))
    return int(report["status"] != "passed")


if __name__ == "__main__":
    sys.exit(main())
