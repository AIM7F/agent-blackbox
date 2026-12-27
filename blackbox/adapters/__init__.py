"""Public adapter API. No provider SDK, credential inspection or implicit session scanning."""

from pathlib import Path

from ._antigravity import AntigravityReader
from ._claude import ClaudeReader
from ._codex import CodexReader
from ._gemini import GeminiReader
from ._launch import (
    build_job, build_resume, check_agent, child_environment, detect, directory,
    invalid_profile_scopes, profile_home, session_directory,
)

__all__ = [
    "build_job", "build_resume", "child_environment", "detect", "parse_output",
    "invalid_profile_scopes", "profile_home", "read_session", "session_directory",
]

_READERS = {
    "codex": CodexReader, "claude": ClaudeReader, "gemini": GeminiReader,
    "antigravity": AntigravityReader,
}


def read_session(
    agent: str, log: Path, root: Path, profile: Path | None = None, *,
    prefix: tuple[str, int, str] | None = None,
) -> dict:
    """Parse only this selected log. Native resume additionally requires matching profile storage."""
    check_agent(agent)
    if agent == "antigravity":
        raise ValueError("native_unavailable")
    return _READERS[agent](agent, directory(root)).transcript(Path(log), profile, prefix)


def parse_output(agent: str, stdout: str, *, workspace: Path | None = None, model: str | None = None) -> dict:
    """Normalize an owned CLI run's JSON stream. The caller also checks the OS exit status."""
    check_agent(agent)
    if agent == "antigravity":
        reader = AntigravityReader(agent, workspace)
        reader.requested_model = model
        return reader.output(stdout)
    return _READERS[agent](agent).output(stdout)
