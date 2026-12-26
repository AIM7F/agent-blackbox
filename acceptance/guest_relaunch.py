"""One interruption of an owned installed desktop process in a fresh offline Sandbox only.

The first child is always addressed by its creation handle, never by a
PID lookup. The second stays in the guest until the controller disposes it.
"""
from contextlib import closing
from hashlib import sha256, file_digest
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import subprocess
import sys
import time
import zlib

ROOT = Path(r"C:\BlackboxExercise")
INPUT = Path(r"C:\ABXInput")
OUTPUT = Path(r"C:\ABXResult")
EXE = ROOT / "Installed/Agent Blackbox.exe"
RUNTIME = EXE.parent / "resources/runtime/python.exe"
FILE = ROOT / "History Fixture/greeting.py"
NOTE = "Keep this decision across installation"
VERSIONS = [f"print('{step} version')\n".encode() for step in ("first", "second", "third", "fourth")]


def require(ok):
    if not ok:
        raise ValueError("guest_relaunch_incomplete")


def regular(path):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size > 0
            and not info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
            and path.resolve(strict=True) == path)
    return info


def digest(path):
    before = regular(path)
    with path.open("rb") as stream:
        require(os.path.samestat(before, os.fstat(stream.fileno())))
        result = file_digest(stream, "sha256").hexdigest()
    require(os.path.samestat(before, regular(path)))
    return result


def offline():
    command = r"""
    $ErrorActionPreference = 'Stop'
    $machine = Get-CimInstance Win32_ComputerSystem
    if (![Security.Principal.WindowsIdentity]::GetCurrent().IsSystem -or
        $machine.Manufacturer -ne 'Microsoft Corporation' -or $machine.Model -ne 'Virtual Machine' -or
        @(Get-NetAdapter | Where-Object Status -eq 'Up').Count -or
        @(Get-NetRoute | Where-Object { $_.DestinationPrefix -in '0.0.0.0/0','::/0' }).Count) {exit 41}
    """
    shell = Path(r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe")
    require(subprocess.run([str(shell), "-NoProfile", "-NonInteractive", "-Command", command],
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           timeout=24, creationflags=subprocess.CREATE_NO_WINDOW).returncode == 0)


def database(path):
    regular(path)
    return closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=3))


def observe(library):
    with database(library / "library.sqlite") as db:
        state = {key: json.loads(v) for key, v in db.execute(
            "SELECT name,value FROM meta WHERE name IN ('open','interrupted')")}
        row, = db.execute("SELECT id,root,active,snapshots,error FROM projects").fetchall()
        key, location, active, count, error = row
        require(Path(location) == FILE.parent and re.fullmatch("[0-9a-f]{32}", key)
                and active == 1 and error is None)
        require(db.execute("SELECT 1 FROM events WHERE project=? AND text=?", (key, NOTE)).fetchone())
    return key, count, state["open"], state["interrupted"]


def verify(library, project, n, binding):
    vault = library / "projects" / project / "history/vault.sqlite3"
    with database(vault) as db:
        history = db.execute("SELECT id FROM snapshots ORDER BY seq").fetchall()
        require(len(history) == n and len(set(history)) == n)
        require(sha256((project + "|" + history[0][0] + "|" + NOTE).encode()).hexdigest() == binding)
        rows = db.execute(
            "SELECT b.digest,b.size,b.compressed FROM snapshots s JOIN versions v ON "
            "s.seq>=v.start AND (v.end IS NULL OR s.seq<v.end) JOIN blocks b ON b.digest=v.digest "
            "WHERE v.path=? AND length(b.compressed)<512 ORDER BY s.seq", (FILE.name,)).fetchall()
        require(len(rows) == n)
        for (fingerprint, size, block), expected in zip(rows, VERSIONS[:n], strict=True):
            decoder = zlib.decompressobj()
            require(fingerprint == sha256(expected).hexdigest() and size == len(expected)
                    and decoder.decompress(block, size + 1) == expected
                    and decoder.eof and not decoder.unused_data)
    for path in (vault, library / "library.sqlite"):
        with database(path) as db:
            require(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
                    and db.execute("PRAGMA foreign_key_check").fetchone() is None)
    require(FILE.read_bytes() == VERSIONS[n - 1])


def wait_for(child, library, expected):
    deadline = time.monotonic() + 27
    while time.monotonic() < deadline:
        require(child.poll() is None)
        if observe(library) == expected:
            return
        time.sleep(.25)
    raise TimeoutError


def edit(n):
    before = regular(FILE)
    with FILE.open("r+b") as stream:
        require(os.path.samestat(before, os.fstat(stream.fileno())) and stream.read() == VERSIONS[n - 2])
        stream.seek(0)
        stream.write(VERSIONS[n - 1])
        stream.truncate()
        stream.flush()
        os.fsync(stream.fileno())


def main():
    script = Path(__file__)
    if (os.name != "nt" or not sys.flags.isolated or not sys.flags.dont_write_bytecode
            or script != ROOT / "guest_relaunch.py" or os.environ.get("ABX_WSB_SESSION0") != "1"
            or Path(sys.executable) != RUNTIME):
        return 12
    meta = json.loads((INPUT / "build.json").read_text(encoding="ascii"))
    require(digest(script) == meta[script.name] and digest(ROOT / "guest_offline.py") == meta["guest_offline.py"])
    sys.path.append(str(ROOT))
    from guest_offline import guest_arguments, verify_session_zero
    runtime, target, nonce_hash, account = guest_arguments()
    require(account == "system-session0" and target == OUTPUT / "relaunch.json"
            and runtime == RUNTIME and "unit.zip" not in meta)
    result = dict(schema="agent-blackbox.relaunch.v1", nonce_sha256=nonce_hash, result="INCOMPLETE",
                  stage="start", checks={}, versions=[], launches=0, forced_exits=0,
                  desktop_sha256=meta["binary"], script_sha256=meta[script.name])

    def done(label):
        result["checks"][label] = True
        result["stage"] = label

    def launch():
        require(digest(EXE) == meta["binary"])
        child = subprocess.Popen([str(EXE), "--background"], executable=str(EXE), cwd=EXE.parent,
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                 creationflags=subprocess.CREATE_NO_WINDOW)
        result["launches"] += 1
        return child

    try:
        done("identity")
        offline()
        done("offline_start")
        require(digest(EXE) == meta["binary"] and digest(RUNTIME) == meta["runtime"])
        done("artifact")
        library = Path(os.environ["APPDATA"]) / "Agent Blackbox" / "Library"
        require(library.is_relative_to(Path(os.environ["SystemRoot"])))
        prior = json.loads((OUTPUT / "reopen.json").read_text(encoding="ascii"))
        require(prior["verified"] is True and prior["nonce_sha256"] == nonce_hash and prior["versions"] == 2)
        project, count, opened, interrupted = observe(library)
        require(count == 2 and opened is False and interrupted is False)
        result["binding"] = prior["binding"]
        verify(library, project, 2, prior["binding"])
        result["versions"].append(2)
        done("seeded")
        first = launch()
        wait_for(first, library, (project, 2, True, False))
        done("first_open")
        edit(3)
        wait_for(first, library, (project, 3, True, False))
        verify(library, project, 3, prior["binding"])
        result["versions"].append(3)
        done("first_saved")
        verify_session_zero(os.environ["ABX_GUEST_NONCE"])
        require(first.poll() is None and digest(EXE) == meta["binary"])
        first.kill()
        require(first.wait(timeout=15) != 0)
        result["forced_exits"] += 1
        done("parent_interrupted")
        time.sleep(3)
        again = launch()
        require(again.pid != first.pid and first.returncode is not None)
        done("distinct_relaunch")
        wait_for(again, library, (project, 3, True, True))
        done("interruption_reported")
        verify(library, project, 3, prior["binding"])
        done("original_versions_retained")
        edit(4)
        wait_for(again, library, (project, 4, True, True))
        result["versions"].append(4)
        done("second_saved")
        require(observe(library) == (project, 4, True, True))
        done("decision_retained")
        verify(library, project, 4, prior["binding"])
        require(digest(EXE) == meta["binary"])
        done("integrity")
        offline()
        require(again.poll() is None)
        done("offline_end")
        result.update(stage="complete", result="PASS")
    except Exception as exc:
        frame = exc.__traceback__
        while frame:
            if Path(frame.tb_frame.f_code.co_filename) == script:
                result["failure_line"] = frame.tb_lineno
            frame = frame.tb_next
        result["result"] = "FAIL"
    with target.open("x", encoding="ascii") as stream:
        json.dump(result, stream)
    return 0 if result["result"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
