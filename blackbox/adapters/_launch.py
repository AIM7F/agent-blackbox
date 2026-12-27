"""Resolve installed CLIs and build argv without running a shell or reading credentials."""

import json
import os
from pathlib import Path
import re
import sys
from typing import Iterable
from uuid import UUID

from ..vault_paths import is_link


NAMES = {
    "codex": "Codex CLI", "claude": "Claude Code", "gemini": "Gemini CLI",
    "antigravity": "Antigravity CLI",
}
_CONFIG = {"codex": "CODEX_HOME", "claude": "CLAUDE_CONFIG_DIR", "gemini": "GEMINI_CLI_HOME"}
_NPM_ENTRY = {
    "codex": "@openai/codex/bin/codex.js",
    "claude": "@anthropic-ai/claude-code/cli.js",
    "gemini": "@google/gemini-cli/dist/index.js",
}
_PACKAGES = {tuple(entry.split("/")[:2]): agent for agent, entry in _NPM_ENTRY.items()}
_TOOL_NAMES = {agent: agent for agent in NAMES} | {"agy": "antigravity", "node": "node", "nodejs": "node"}
_DEFAULT_HOME = {"codex": ".codex", "claude": ".claude", "gemini": ""}


def check_agent(agent: str) -> None:
    if not isinstance(agent, str) or agent not in NAMES:
        raise ValueError("unsupported_agent")


def session_uuid(value: object) -> str:
    if isinstance(value, str) and len(value) == 36:
        try:
            parsed = UUID(value)
            if parsed.int and str(parsed) == value.lower():
                return str(parsed)
        except ValueError:
            pass
    raise ValueError("invalid_session_id")


def local_path(path: Path) -> bool:
    return path.is_absolute() and not str(path).startswith(("\\\\", "//"))


def directory(path: Path) -> Path:
    try:
        path = Path(path)
        if local_path(path) and path.is_dir():
            resolved = path.resolve(strict=True)
            if local_path(resolved):
                return resolved
    except (OSError, ValueError, TypeError):
        pass
    raise ValueError("invalid_directory")


def _locations(*, path_only: bool = False) -> Iterable[Path]:
    """Only absolute install locations. Empty/relative PATH entries can shadow the real CLI."""
    if not path_only:
        if os.name == "nt":
            local = os.environ.get("LOCALAPPDATA")
            if local:
                yield Path(local) / "Programs/OpenAI/Codex/bin"
        yield Path.home() / ".local/bin"
        if os.name == "nt":
            for key, suffix in (("APPDATA", "npm"), ("ProgramFiles", "nodejs")):
                if base := os.environ.get(key):
                    yield Path(base) / suffix
    for entry in os.get_exec_path():
        yield Path(entry.strip('"'))
    # Finder-launched apps often lack the shell's Homebrew PATH. Prefer an
    # existing PATH installation, and retain agy's explicit PATH-only policy.
    if not path_only and sys.platform == "darwin":
        yield Path("/opt/homebrew/bin")
        yield Path("/usr/local/bin")


def _inside(path: Path, root: Path | None) -> bool:
    return root is not None and (path == root or path.is_relative_to(root))


def _matches_target(resolved: Path, expected: str) -> bool:
    """Reject recognizable cross-tool aliases without authenticating arbitrary binaries."""
    parts = tuple(part.casefold() for part in resolved.parts)
    name = parts[-1]
    # Some native launchers link directly to an extensionless version number.
    if len(parts) >= 3 and parts[-2] == "versions" and re.match(r"v?[0-9]", name):
        name = parts[-3].lstrip(".")
    tool = _TOOL_NAMES.get(re.split(r"[._@+-]", name, maxsplit=1)[0])
    if tool and tool != expected:
        return False
    if not tool or resolved.suffix.casefold() in {".js", ".cjs", ".mjs"}:
        # cli.js and index.js are ambiguous. Match the innermost known npm
        # package, including versioned store layouts and directory links.
        for i in range(len(parts) - 2, 0, -1):
            package = _PACKAGES.get((parts[i - 1], parts[i].partition("@")[0]))
            if package:
                return package == expected
    return True


def _executable(path: Path, root: Path | None, expected: str, *, script: bool = False) -> bool:
    try:
        if not local_path(path) or _inside(path, root) or not path.is_file():
            return False
        resolved = path.resolve(strict=True)
        return (
            local_path(resolved)
            and not _inside(resolved, root)
            and _matches_target(resolved, expected)
            and (script or os.access(path, os.X_OK))
        )
    except (OSError, ValueError):
        return False


def _resolve(agent: str, root: Path | None = None) -> list[str]:
    check_agent(agent)
    executable = "agy" if agent == "antigravity" else agent
    locations = list(dict.fromkeys(
        p for p in _locations(path_only=agent == "antigravity")
        if local_path(p) and p != Path.cwd() and not _inside(p, root)
    ))
    for place in locations:
        program = place / (executable + ".exe" if os.name == "nt" else executable)
        if _executable(program, root, agent):
            return [str(program)]
    if os.name == "nt" and agent in _NPM_ENTRY:
        # npm.cmd interpolates arguments into cmd.exe. Launch the known package entry
        # with Node directly, without parsing or executing any .cmd/.ps1 wrapper.
        node = next((p / "node.exe" for p in locations if _executable(p / "node.exe", root, "node")), None)
        if node:
            for place in locations:
                entry = place / "node_modules" / _NPM_ENTRY[agent]
                if _executable(entry, root, agent, script=True):
                    return [str(node), str(entry)]
    raise ValueError("agent_unavailable")


def detect() -> list[dict]:
    """Filesystem-only discovery. Presence does not certify sign-in, quota, or usability."""
    agents = []
    for agent, name in NAMES.items():
        try:
            argv = _resolve(agent)
        except ValueError:
            argv = []
        # Do not probe account folders or conflate an invalid *default* with
        # the absence of a CLI usable with a separately authorized profile.
        try:
            _default_path(agent)
            valid = True
        except ValueError:
            valid = False
        agents.append({
            "id": agent, "name": name, "available": bool(argv),
            "path": argv[-1] if argv else None, "default_profile_valid": valid,
        })
    return agents


def _default_path(agent: str) -> Path:
    """A selector must be absolute and local. Check syntax only, never sign-in."""
    if agent == "antigravity":
        path = Path.home() / ".gemini" / "antigravity-cli"
    else:
        custom = os.environ.get(_CONFIG[agent])
        path = Path(custom) if custom else Path.home() / _DEFAULT_HOME[agent]
    if not local_path(path):
        raise ValueError("invalid_directory")
    return path


def invalid_profile_scopes(agent: str, folder: Path, *, project: bool = False) -> Iterable[Path]:
    """Reserve possible private paths for a rejected selector, never use them to launch.

    Only recover from a syntactically unusable override. Do not hide errors
    resolving an otherwise valid account. Don't follow or stat UNC paths.
    """
    value = os.environ.get(_CONFIG[agent]) if agent in _CONFIG else None
    if not value or local_path(Path(value)):
        raise ValueError("invalid_directory")
    home = Path.home()
    if not local_path(home):
        raise ValueError("invalid_directory")
    yield home / _DEFAULT_HOME[agent]
    relative = Path(value)
    if str(relative).startswith(("\\\\", "//")):
        # Windows verbatim local paths and POSIX double slashes can still
        # refer to a local directory despite being refused as selectors.
        if os.name != "nt":
            yield Path("/" + str(relative).lstrip("/"))
        elif str(relative).startswith(("\\\\?\\", "\\\\.\\")):
            local = Path(str(relative)[4:])
            if not local_path(local):
                raise ValueError("invalid_directory")
            yield local
        return
    # A malformed launcher setting can have been interpreted relative to
    # the original working directory, user home, or selected checkout.
    for base in (Path.cwd(), home):
        candidate = Path(os.path.normpath(base / relative))
        if local_path(candidate):
            yield candidate
    if relative.parts[:1] == ("~",):
        yield Path(os.path.normpath(home.joinpath(*relative.parts[1:])))
    parts = relative.parts[1:] if relative.anchor else relative.parts
    if ".." in parts:
        parts = parts[len(parts) - parts[::-1].index(".."):]
    if not parts or os.name == "nt" and any(os.path.isreserved(p) for p in parts):
        return
    # A relative location may have been created by an external CLI in
    # another working directory. Guard a matching suffix or a parent of it.
    suffix = Path(*parts)
    for parent in (folder, *folder.parents):
        if Path(*parent.parts[-len(parts):]) == suffix:
            yield parent
    for n in range(1, min(len(parts), len(folder.parts) + 1)):
        if Path(*folder.parts[-n:]) == Path(*parts[:n]):
            yield folder.joinpath(*parts[n:])
    # Only inspect metadata inside a verified project root. In particular
    # never follow a pending restore destination or a renamed old checkout.
    if not project:
        return
    candidate = folder
    for part in parts:
        candidate /= part
        try:
            info = candidate.lstat()
        except (FileNotFoundError, NotADirectoryError):
            return
        if is_link(info):
            # Keep the possible scope reserved, without following the link.
            break
    yield folder.joinpath(*parts)


def profile_home(agent: str, profile: Path | None = None) -> Path:
    """Gemini's selector points to a home, the other selectors to config directories."""
    check_agent(agent)
    if profile is not None:
        if agent == "antigravity":
            raise ValueError("invalid_profile")
        return directory(profile)
    resolved = _default_path(agent).resolve()
    if not local_path(resolved):
        raise ValueError("invalid_directory")
    return resolved


def session_directory(agent: str, root: Path, profile: Path | None = None) -> Path:
    """Suggest a file-picker location; never enumerate or open any neighboring log."""
    if agent == "antigravity":
        raise ValueError("native_unavailable")
    base = profile_home(agent, profile)
    root = directory(root)
    if agent == "claude":
        base = base / "projects"
        project = base / re.sub("[^a-zA-Z0-9]", "-", str(root))
        return project if project.is_dir() else base
    if agent == "gemini":
        return base / ".gemini/tmp"
    return base / "sessions"


def _profile_overrides(agent: str, root: Path, profile: Path | None) -> dict[str, str]:
    home = profile_home(agent, profile)
    config = home / ".gemini" if agent == "gemini" else home
    if _inside(config.resolve(), root):
        raise ValueError("profile_inside_workspace")
    if agent == "antigravity":
        return {}
    if profile is not None and agent == "gemini" and not config.is_dir():
        raise ValueError("gemini_home_required")
    # Keep the CLI's default discovery when no selector was supplied.
    if profile is None and not os.environ.get(_CONFIG[agent]):
        return {}
    return {_CONFIG[agent]: str(home)}


def child_environment(overrides: dict[str, str]) -> dict[str, str]:
    """Copy operational settings only. CLI credentials remain in the vendor's store."""
    allowed = {
        "PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC", "PROGRAMDATA",
        "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432", "SYSTEMDRIVE",
        "USERPROFILE", "USERNAME", "APPDATA", "LOCALAPPDATA", "HOMEDRIVE", "HOMEPATH",
        "HOME", "USER", "TMP", "TEMP", "TMPDIR", "LANG", "LANGUAGE", "LC_ALL",
        "LC_CTYPE", "TERM", "COLORTERM", "TZ", "HTTP_PROXY", "HTTPS_PROXY",
        "ALL_PROXY", "NO_PROXY", "SSL_CERT_FILE", "SSL_CERT_DIR", "NODE_EXTRA_CA_CERTS",
    }
    if len(overrides) > 1 or set(overrides).difference(_CONFIG.values()):
        raise ValueError("invalid_profile_override")
    env = {key: os.environ[key] for key in os.environ if key.upper() in allowed}
    for key, value in overrides.items():
        env[key] = str(directory(Path(value)))
    return env


def build_job(
    agent: str, root: Path, prompt: str, profile: Path | None = None, *,
    read_only: bool = False, model: str | None = None,
) -> dict:
    """Return a subprocess specification. The caller must use cwd=root and shell=False."""
    check_agent(agent)
    root = directory(root)
    if not isinstance(prompt, str) or not prompt.strip() or "\0" in prompt:
        raise ValueError("invalid_prompt")
    if model is not None and (
        agent != "antigravity" or not isinstance(model, str) or len(model) > 96
        or not re.fullmatch(r"gemini-[a-z0-9]+(?:[.-][a-z0-9]+)*", model)
    ):
        raise ValueError("invalid_model")
    env = _profile_overrides(agent, root, profile)
    argv = _resolve(agent, root)
    if agent == "codex":
        argv += [
            "exec", "--json", "--sandbox", "read-only" if read_only else "workspace-write",
            "--skip-git-repo-check", "--cd", str(root), "-",
        ]
    elif agent == "claude":
        # Keep authorized user settings (including proxy settings). Do not load
        # project-local permissions or grant shell access to unattended tasks.
        tools = "Read,Glob,Grep" if read_only else "Read,Glob,Grep,Edit,Write"
        argv += [
            "--print", "--output-format", "stream-json", "--verbose",
            "--setting-sources", "user", "--strict-mcp-config",
            "--permission-mode", "plan" if read_only else "acceptEdits", "--tools", tools,
        ]
    elif agent == "gemini":
        argv += [
            "--output-format", "stream-json", "--approval-mode", "plan" if read_only else "auto_edit",
            "--prompt", "Follow the task supplied on standard input.",
        ]
    else:
        # Never attach to a shared daemon with a different environment. The
        # one-turn stream keeps the prompt outside the command line and sends
        # only a user message, even if its text contains newlines or JSON.
        argv += [
            "--no-server", "--disable-slash-commands", "--sandbox",
            "--mode", "plan" if read_only else "accept-edits",
            "--settings", '{"toolPermission":"request-review","useG1Credits":false}',
            "--input-format", "stream-json", "--output-format", "stream-json",
        ]
        if model is not None:
            argv += ["--model", model]
        prompt = json.dumps({"event": "user", "message": {"content": prompt}}, ensure_ascii=False) + "\n"
    return {"argv": argv, "env": env, "stdin": prompt}


def build_resume(agent: str, root: Path, session_id: str, profile: Path | None = None) -> dict:
    """Build an interactive resume request for a specific verified vendor session."""
    if agent == "antigravity":
        raise ValueError("native_unavailable")
    session_id = session_uuid(session_id)
    root = directory(root)
    argv = _resolve(agent, root)
    env = _profile_overrides(agent, root, profile)
    if agent == "codex":
        argv += ["resume", "--cd", str(root), "--sandbox", "workspace-write", session_id]
    elif agent == "claude":
        argv += ["--resume", session_id, "--permission-mode", "default"]
    else:
        argv += ["--resume", session_id, "--approval-mode", "default"]
    return {"argv": argv, "env": env, "stdin": None}
