"""Isolated POSIX acceptance. Run with python3 -I -S -B acceptance/posix_lifetime.py.

Only new temporary fixtures run. No agent, shell, account, PID lookup, external
program, network, system configuration or existing project is involved. The one
forced stop targets a still-owned synthetic controller via its Popen object.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time


# Keep fixture roles private to the freshly created directory. Neither this
# script nor a child accepts external commands or process IDs as arguments.
_WORKER = r'''
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

mode = sys.argv[1]
role = sys.argv[2]
if role == "leader":
    if not (os.getpid() == os.getpgrp() == os.getsid(0)):
        sys.exit(91)
    if sys.stdin.buffer.read() != b"synthetic prompt" * 6000:
        sys.exit(92)
    if os.getenv("CONTROLLER_ONLY") or os.getenv("SAMPLE") != "Z" * 70000:
        sys.exit(93)
    try:
        os.fstat(int(os.environ["SENTINEL_FD"]))
    except OSError:
        pass
    else:
        sys.exit(94)
    print(os.getpid(), flush=True)
    print("fixture error stream", file=sys.stderr, flush=True)
if role in ("leader", "child"):
    next_role = "child" if role == "leader" else "grandchild"
    subprocess.Popen([sys.executable, "-I", "-S", "-B", __file__, mode, next_role],
                     stdin=subprocess.DEVNULL, close_fds=True)

deadline = time.monotonic() + 18
with open(role, "xb", buffering=0) as beat:
    while not Path("stop").exists() and time.monotonic() < deadline:
        beat.write(b".")
        if role == "leader" and mode in ("normal", "signalled") and Path("finish").exists():
            if mode == "normal":
                sys.exit(23)
            os.kill(os.getpid(), signal.SIGTERM)
        time.sleep(0.025)
sys.exit(0 if role == "independent" else 95)
'''


_CONTROLLER = r'''
import fcntl
import os
from pathlib import Path
import signal
import sys
import threading
import time

sys.path.insert(0, os.environ["FIXTURE_SOURCE"])
from blackbox.jobs_process import execute

mode = sys.argv[1]
event = threading.Event()
started = []
guards = []
# A deliberately inheritable descriptor and a controller-only variable must
# not leak to the task. No machine environment or profile is required.
fd = fcntl.fcntl(0, fcntl.F_DUPFD, 48)
os.set_inheritable(fd, True)
env = {"SENTINEL_FD": str(fd), "SAMPLE": "Z" * 70000, "HOME": str(Path.cwd())}

def audit(name, args):
    if name == "subprocess.Popen":
        program, argv, cwd, guard_env = args
        if (program != sys.executable or argv[1:5] != ["-I", "-S", "-B", "-u"]
                or len(argv) != 9 or argv[6] != "--guard" or not all(s.isdigit() for s in argv[7:])
                or Path(argv[5]).name != "jobs_process.py" or cwd != "/" or guard_env != {}):
            raise RuntimeError
        guards.append(True)

sys.addaudithook(audit)
if mode == "cancelled":
    def cancel():
        deadline = time.monotonic() + 10
        while not Path("finish").exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        event.set()
    threading.Thread(target=cancel, daemon=True).start()
if mode == "pre_cancelled":
    event.set()
try:
    result = execute([sys.executable, "-I", "-S", "-B", str(Path("worker.py").absolute()), mode, "leader"],
                     Path.cwd(), env, "synthetic prompt" * 6000, event, started.append,
                     timeout=2.5 if mode == "timeout" else 12)
finally:
    os.close(fd)

if mode == "pre_cancelled":
    sys.exit(0 if not guards and not started and result.cancelled and result.code == -1 else 96)
codes = {"normal": 23, "signalled": -signal.SIGTERM, "cancelled": -signal.SIGKILL, "timeout": -signal.SIGKILL}
if (guards != [True] or len(started) != 1 or result.code != codes.get(mode)
        or result.timed_out != (mode == "timeout") or result.cancelled != (mode == "cancelled")
        or result.truncated or result.stdout != str(started[0]) + "\n"
        or result.stderr != "fixture error stream\n"):
    sys.exit(97)
'''


def _start(folder, script, *args):
    return subprocess.Popen(
        [sys.executable, "-I", "-S", "-B", str(folder / script), *args],
        cwd=folder, env={"FIXTURE_SOURCE": str(Path(__file__).resolve().parents[1]),
                        "CONTROLLER_ONLY": "synthetic", "HOME": str(folder)},
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        start_new_session=True, close_fds=True,
    )


def _beats(paths):
    return tuple(path.stat().st_size if path.exists() else 0 for path in paths)


def _check(folder: Path, mode: str) -> None:
    folder.mkdir(mode=0o700)
    (folder / "controller.py").write_text(_CONTROLLER, encoding="utf-8")
    (folder / "worker.py").write_text(_WORKER, encoding="utf-8")
    # Running the guard with the task's working directory on sys.path would
    # load this shadow module and fail the acceptance run.
    (folder / "json.py").write_text("raise RuntimeError('unexpected project import')\n", encoding="utf-8")
    tasks = [folder / name for name in ("leader", "child", "grandchild")]
    witness = folder / "independent"
    with _start(folder, "worker.py", mode, "independent") as peer:
        try:
            with _start(folder, "controller.py", mode) as controller:
                try:
                    if mode == "pre_cancelled":
                        if controller.wait(timeout=5) != 0 or any(_beats(tasks)):
                            raise RuntimeError
                        return
                    deadline = time.monotonic() + 8
                    while min(_beats([*tasks, witness])) < 4:
                        if (controller.poll() is not None or peer.poll() is not None
                                or time.monotonic() >= deadline):
                            raise RuntimeError
                        time.sleep(0.02)
                    if mode == "controller_killed":
                        controller.kill()
                        expected = -signal.SIGKILL
                    else:
                        (folder / "finish").touch(exist_ok=False)
                        expected = 0
                    if controller.wait(timeout=7) != expected:
                        raise RuntimeError
                    # Allow EOF detection, then require every task heartbeat to
                    # stay stopped while the independent peer keeps advancing.
                    time.sleep(0.35)
                    initial = _beats(tasks)
                    pulse = witness.stat().st_size
                    time.sleep(0.4)
                    if (initial != _beats(tasks) or peer.poll() is not None
                            or witness.stat().st_size <= pulse):
                        raise RuntimeError
                finally:
                    (folder / "stop").touch()
        finally:
            (folder / "stop").touch()
            peer.wait(timeout=3)


def main() -> int:
    checks = {}
    stage = "environment"
    passed = False
    try:
        if (sys.platform not in ("linux", "darwin") or len(sys.argv) != 1
                or not sys.flags.isolated or not sys.flags.no_site or not sys.dont_write_bytecode):
            raise RuntimeError
        with tempfile.TemporaryDirectory(prefix="blackbox-lifetime-") as raw:
            root = Path(raw).resolve(strict=True)
            for stage in ("pre_cancelled", "normal", "signalled", "cancelled", "timeout", "controller_killed"):
                _check(root / stage, stage)
                checks[stage] = True
        stage, passed = "complete", True
    except Exception:
        checks[stage] = False
    print(json.dumps({"schema": "agent-blackbox.posix-lifetime.v1", "platform": sys.platform,
                      "stage": stage, "result": "PASS" if passed else "FAIL", "checks": checks}))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
