"""Read-only Git evidence without loading project hooks, helpers or filters."""

from __future__ import annotations

from collections.abc import Callable
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile

from .vault_paths import Excluded, IgnoreRules, check_regular, is_link, read_regular, stamp
from .privacy import redact


_OID = re.compile(r"^[0-9a-f]{40}$")
_REF = re.compile(r'^refs/heads/[^\x00-\x20\x7f\\:*?"<>|~^\[]+$')


def _directory(path: Path) -> bool:
    st = path.lstat()
    return stat.S_ISDIR(st.st_mode) and not is_link(st)


def _head(repository: Path) -> tuple[str | None, str | None]:
    head = read_regular(repository / "HEAD", 4096)[0].decode("utf-8").strip()
    if _OID.fullmatch(head):
        return None, head
    ref = head.removeprefix("ref: ")
    if not _REF.fullmatch(ref) or any(not p or p.startswith(".") or p.endswith((".", ".lock"))
                                      or (os.name == "nt" and os.path.isreserved(p))
                                      for p in ref.split("/")):
        raise ValueError("Unsupported Git reference.")
    branch = redact(ref.removeprefix("refs/heads/"))[:150]
    location = repository / ref
    try:
        cursor = repository
        for part in ref.split("/")[:-1]:
            cursor = cursor / part
            if not _directory(cursor):
                raise ValueError("Unsafe Git reference.")
        oid = read_regular(location, 256)[0].decode("ascii").strip()
    except FileNotFoundError:
        try:
            packed = read_regular(repository / "packed-refs")[0]
        except FileNotFoundError:
            return branch, None
        for line in packed.splitlines():
            raw, _, name = line.partition(b" ")
            if name == ref.encode("utf-8"):
                oid = raw.decode("ascii")
                break
        else:
            return branch, None
    if not _OID.fullmatch(oid):
        raise ValueError("Unsupported Git object format.")
    return branch, oid


def git_stamp(root: Path) -> dict:
    """Cheap change detector; unchanged polls never start Git."""
    repo = root / ".git"
    try:
        if not _directory(repo):
            return {"available": False, "reason": "external_git_directory"}
        branch, head = _head(repo)
        try:
            index = (repo / "index").lstat()
            check_regular(index)
            index_stamp = stamp(index)
        except FileNotFoundError:
            index_stamp = None
        return {"available": True, "branch": branch, "head": head, "index": index_stamp}
    except FileNotFoundError:
        return {"available": False}
    except (OSError, ValueError):
        return {"available": False, "reason": "unsupported_repository"}


def git_status(root: Path, data: Path, rules: IgnoreRules, facts: dict,
               blocked: Callable[[str], bool]) -> dict:
    """Use a disposable Git directory so an untrusted checkout cannot run commands.

    Reference the real index read-only. Git status may differ from a user's CLI
    when their checkout relies on custom filters, global ignores or LFS.
    """
    result = {k: v for k, v in facts.items() if k != "index"}
    result.update(dirty=None, changes=[], scope="protected")
    if not facts.get("available"):
        return result
    executable = shutil.which("git.exe" if os.name == "nt" else "git")
    if not executable or Path(executable).resolve().is_relative_to(root):
        return result
    repo = root / ".git"
    try:
        if not _directory(repo / "objects") or (repo / "objects/info/alternates").exists():
            return result
        with tempfile.TemporaryDirectory(dir=data, prefix="git-status-") as shadow:
            private = Path(shadow)
            (private / "refs").mkdir()
            (private / "objects").mkdir()
            (private / "HEAD").write_text((facts.get("head") or "ref: refs/heads/empty") + "\n",
                                          encoding="ascii")
            env = {key: os.environ[key] for key in ("SystemRoot", "WINDIR", "PATH", "TEMP", "TMP")
                   if key in os.environ}
            env.update(
                GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_ATTR_NOSYSTEM="1",
                GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="", GIT_OPTIONAL_LOCKS="0",
                GIT_TERMINAL_PROMPT="0", GIT_INDEX_FILE=str(repo / "index"),
                GIT_OBJECT_DIRECTORY=str(repo / "objects"), LC_ALL="C",
            )
            command = [
                str(executable), "--no-pager", "--git-dir", shadow, "--work-tree", str(root),
                "-c", "core.fsmonitor=false", "-c", "core.hooksPath=" + os.devnull,
                "-c", "core.filemode=false" if os.name == "nt" else "core.filemode=true",
                "status", "--porcelain=v1", "-z", "--untracked-files=normal", "--no-renames",
                "--ignore-submodules=all",
            ]
            check = subprocess.run(command, cwd=shadow, env=env, timeout=5, check=True,
                                   stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        changes = []
        total = 0
        for line in check.stdout.split(b"\0"):
            if len(line) < 4:
                continue
            try:
                path = rules.check(line[3:].decode("utf-8").rstrip("/"))
            except (UnicodeError, Excluded):
                continue
            if blocked(path):
                continue
            total += 1
            if len(changes) < 40:
                changes.append({"path": path, "status": line[:2].decode("ascii")})
        result.update(dirty=bool(total), changes=changes, count=total)
    except (OSError, ValueError, subprocess.SubprocessError):
        pass  # No usable Git evidence. Project snapshots remain available.
    return result
