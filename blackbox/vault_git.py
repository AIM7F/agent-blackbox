"""Read-only Git evidence without loading project hooks, helpers or filters."""

from __future__ import annotations

from collections.abc import Callable
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile

from .vault_paths import Excluded, IgnoreRules, check_regular, is_link, read_regular, stamp
from .privacy import redact


_OID = re.compile(r"^[0-9a-f]{40}$")
_MAC_SYSTEM_BIN = Path("/usr/bin")
_MAC_GIT_BINS = (
    Path("/opt/homebrew/bin"), Path("/usr/local/bin"), Path("/opt/local/bin"),
    Path("/usr/local/git/bin"), Path("/Library/Developer/CommandLineTools/usr/bin"),
    Path("/Applications/Xcode.app/Contents/Developer/usr/bin"),
)
_MACH_HEADERS = {
    bytes.fromhex(magic) for magic in (
        "feedfacf", "cffaedfe", "cafebabe", "bebafeca", "cafebabf", "bfbafeca",
    )
}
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


def _mac_git(root: Path) -> tuple[Path, Path] | None:
    """Locate an installed binary and its helpers without running Apple's installer shims."""
    launchers = []
    for tool in ("git", "xcrun"):
        try:
            launchers.append((_MAC_SYSTEM_BIN / tool).stat())
        except FileNotFoundError:
            pass
    # Finder normally omits package managers from PATH. Never source shell startup files.
    search = [Path(entry) for entry in os.environ.get("PATH", "").split(os.pathsep) if entry]
    for directory in dict.fromkeys([*search, *_MAC_GIT_BINS]):
        if not directory.is_absolute() or directory == _MAC_SYSTEM_BIN or directory.is_relative_to(root):
            continue
        try:
            git = (directory / "git").resolve(strict=True)
            if git.name != "git" or git.parent.name != "bin" or git.is_relative_to(root):
                continue
            info = git.stat()
            if (not stat.S_ISREG(info.st_mode) or not os.access(git, os.X_OK)
                    or any(os.path.samestat(info, shim) for shim in launchers)):
                continue
            # Apple's Git can call xcrun to locate its helpers. Supply the same
            # installation's git-core explicitly and ignore inherited GIT_EXEC_PATH.
            prefix = git.parent.parent
            helpers = (prefix / "libexec/git-core").resolve(strict=True)
            if not helpers.is_relative_to(prefix) or helpers.is_relative_to(root) or not helpers.is_dir():
                continue
            with git.open("rb", buffering=0) as stream:
                if stream.read(4) in _MACH_HEADERS:  # Skip scripts that may call /usr/bin/git.
                    return git, helpers
        except (OSError, ValueError):
            continue
    return None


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
    repo = root / ".git"
    try:
        if not _directory(repo / "objects") or (repo / "objects/info/alternates").exists():
            return result
        helpers = None
        if sys.platform == "darwin":
            installed = _mac_git(root)
            if installed is None:
                return result
            executable, helpers = installed
        else:
            executable = shutil.which("git.exe" if os.name == "nt" else "git")
            if not executable or Path(executable).resolve().is_relative_to(root):
                return result
        with tempfile.TemporaryDirectory(dir=data, prefix="git-status-") as shadow:
            private = Path(shadow)
            (private / "refs").mkdir()
            (private / "objects").mkdir()
            (private / "HEAD").write_text((facts.get("head") or "ref: refs/heads/empty") + "\n",
                                          encoding="ascii")
            env = {key: os.environ[key] for key in ("SystemRoot", "WINDIR", "PATH", "TEMP", "TMP")
                   if key in os.environ}
            if helpers is not None:
                env["GIT_EXEC_PATH"] = str(helpers)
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
