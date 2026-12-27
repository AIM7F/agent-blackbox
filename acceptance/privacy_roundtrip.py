"""Offline, in-process privacy acceptance. Run python -I -B acceptance/privacy_roundtrip.py.

Only the input transcripts and rejected source fixtures intentionally contain
synthetic secrets. The report never contains their values, file names or text.
"""
from contextlib import closing, redirect_stderr, redirect_stdout
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import secrets
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import quote, urlunsplit
from uuid import uuid4

HERE = Path(__file__).resolve().parent
if not __package__:
    sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
from inspection import inspect_storage
from client import require
sys.path.pop(0)


def cases():
    templates = (
        "DB_PASSWORD" + "=&{}", "password" + "=part;{}", "API_KEY" + "=,{}",
        "Bearer {}", "Authorization: Basic {}", "Cookie: session={}",
        "sk-" + "proj-{}", "github_" + "pat_{}", urlunsplit(("https", "reader:{}@example.invalid", "/", "", "")),
        "https://example.invalid/?access_token={}&limit=5", "tool --password '{}'",
        "-----BEGIN " + "PRIVATE KEY-----\n{}\n-----END " + "PRIVATE KEY-----",
        quote(quote("token" + "=")) + "{}",
    )
    markers = [secrets.token_hex(18) for _ in templates]
    return markers, [fmt.format(value) for fmt, value in zip(templates, markers)]


def transcript(base, root, agent, messages):
    """All provider inputs are local fixtures. No CLI is involved."""
    sid = str(uuid4())
    if agent == "codex":
        log = base / agent / "sessions" / "2026" / f"rollout-2026-01-01T10-00-00-{sid}.jsonl"
        rows = [{"type": "session_meta", "payload": {"id": sid, "cwd": str(root)}}]
        rows += [{"type": "event_msg", "payload": {"type": "user_message", "message": text}}
                 for text in messages]
    elif agent == "claude":
        log = base / agent / "projects" / "sample" / f"{sid}.jsonl"
        rows = [{"sessionId": sid, "cwd": str(root), "type": "user", "message": {"content": text}}
                for text in messages]
    else:
        log = base / agent / ".gemini/tmp/sample/chats" / f"session-2026-{sid[:8]}.json"
        rows = [{"sessionId": sid, "projectHash": sha256(str(root).encode()).hexdigest(),
                 "messages": [{"type": "user", "id": str(i), "content": [{"text": text}]}
                              for i, text in enumerate(messages)]}]
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    return log


def exercise(base, report):
    from blackbox.service import Service

    tokens, values = cases()
    # Identify partial exposure as well as an intact value. Each half has
    # 72 random bits and stays unchanged in the tested query encodings.
    markers = [segment for token in tokens for segment in (token[:18], token[18:])]
    data = base / "library"
    agents = ("codex", "claude", "gemini")
    controls = ["Build a basic calculator. " + secrets.token_hex(10) for _ in agents]

    def clean(text):
        require(not any(marker in text for marker in markers), "private marker found")

    with closing(Service(data)) as app:
        dest = base / "destination"
        dest.mkdir()
        (dest / "index.py").write_text("VALUE = 1\n", encoding="utf-8")
        receiver = app.request("protect", {"root": str(dest), "agent": "gemini"})["id"]
        for index, agent in enumerate(agents):
            report["check"] = agent + "-capture"
            root = base / ("project-" + agent)
            root.mkdir()
            (root / "normal.txt").write_text(controls[index], encoding="utf-8")
            for n, value in enumerate(values):
                (root / f"sample{n}.txt").write_text(value, encoding="utf-16" if n % 2 else "utf-8")
            messages = [controls[index]] + [f"Sample {n} {v}" for n, v in enumerate(values)]
            log = transcript(base, root, agent, messages)
            project = app.request("protect", {"root": str(root), "agent": agent})["id"]
            snapshot = app.request("history", {"project": project})[0]
            paths = app.request("files", {"project": project, "snapshot": snapshot["id"]})
            require(paths == ["normal.txt"], "source exclusions or control failed")
            report["check"] = agent + "-session"
            app.request("link_session", {"project": project, "log": str(log), "confirmed": True})
            events = app.request("events", {"project": project})
            clean(json.dumps(events))
            require(len(events) == len(messages) and any(e["text"] == controls[index] for e in events),
                    "missing session events or control")
            report["check"] = agent + "-export"
            for language in ("zh", "en"):
                out = app.request("packet", {"project": project, "language": language, "target": "gemini"})
                for fmt, field in (("json", "json"), ("md", "markdown")):
                    path = base / f"{agent}-{language}.{fmt}"
                    app.request("write_export", {"file": str(path), "text": out[field], "format": fmt,
                                                 "confirmed": True})
                    text = path.read_text(encoding="utf-8")
                    clean(text)
                    require(text == out[field] and controls[index] in text, "export control failed")
                    if fmt == "json":
                        preview = app.request("inspect_file", {"file": str(path), "language": language})
                        require(preview["json"] == text, "serialized packet changed")
            report["check"] = agent + "-import"
            app.request("import_packet", {"project": receiver, "text": preview["json"], "confirmed": True})
        # Windows holds the library lock and shared-memory bytes exclusively.
        # Scan transaction journals while open, then the full tree after close.
        report["check"] = "live-journals"
        raw = (data / "library.sqlite-wal").read_bytes()
        require(raw and not any(marker.encode(codec) in raw for marker in markers
                                for codec in ("utf-8", "utf-16le")), "journal marker found")
        report["registry_wal_scanned"] = True
    report["check"] = "reopened-library"
    with closing(Service(data)) as app:
        report["check"] = "imported-notes"
        notes = app.request("events", {"project": receiver})
        require(len(notes) == len(agents) and all(n["kind"] == "note" and n["source"] == "import"
                                                 for n in notes), "unexpected import provenance")
        report["check"] = "forwarding"
        forwarded = app.request("packet", {"project": receiver, "target": "codex"})
        report["controls_preserved"] = {}
        for stage, text in (("events", json.dumps(notes)), ("json", forwarded["json"]),
                            ("markdown", forwarded["markdown"])):
            report["check"] = "reopened-safety-" + stage
            clean(text)
            report["controls_preserved"][stage] = sum(control in text for control in controls)
        report["fully_withheld_notes"] = sum(e["text"] == "[private]" for e in forwarded["packet"]["events"])
    report["check"] = "closed-storage"
    report["storage"] = inspect_storage(data, markers)
    report["log_files"] = sum(p.is_file() for p in data.rglob("*.log"))
    report.update(formats=len(tokens), adapters=list(agents), exports=4 * len(agents), imports=len(notes))
    return markers


def verify():
    report = {"schema": "agent-blackbox.privacy-roundtrip.v1", "result": "FAIL", "check": "isolation",
              "scope": "Synthetic source service. Linked user messages, text and JSON, reimport, SQLite, "
                       "zlib blocks, library files and captured Python output. No desktop or provider traffic. "
                       "No assurance for untested formats, transformed fragments or external logs."}
    output = StringIO()
    try:
        with TemporaryDirectory(dir=HERE) as tmp, redirect_stdout(output), redirect_stderr(output):
            base = Path(tmp)
            home = str(base / "home")
            env = {"HOME": home, "USERPROFILE": home, "CODEX_HOME": str(base / "codex"),
                   "CLAUDE_CONFIG_DIR": str(base / "claude"), "GEMINI_CLI_HOME": str(base / "gemini")}
            with patch.object(os, "environ", env):
                markers = exercise(base, report)
            report["check"] = "captured-output"
            require(not any(value in output.getvalue() for value in markers), "unexpected output")
            report["no_sentinel_found"] = True
            report["check"] = "control-retention"
            require(all(n == report["imports"] for n in report["controls_preserved"].values()),
                    "imported control was lost")
        report.update(result="PASS", check="complete")
    except Exception as exc:
        # Do not include input, exception text or traceback in the public receipt.
        report["failure"] = ("assertion" if isinstance(exc, AssertionError) else
                             "io" if isinstance(exc, OSError) else "operation")
    return report


if __name__ == "__main__":
    evidence = verify()
    print(json.dumps(evidence, indent=2))
    sys.exit(int(evidence["result"] != "PASS"))
