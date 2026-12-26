"""Optional real lead for live_codex. Only the newly created exercise is in scope."""
from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
import ast
import os
from pathlib import Path
import subprocess
import sys
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from blackbox import adapters  # noqa: E402


def run_lead(project: Path, result: dict, save, expected_exe: Path, *, timeout: float | None = 600):
    """Generate a genuine first milestone instead of pre-populating any source."""
    prompt = (
        "You are the first author of a small Python duration library. Implement ONLY the first "
        "milestone in this empty disposable directory. Create just one file named units.py "
        "with two top-level integer assignments SECONDS_PER_MINUTE = 60 and MINUTES_PER_HOUR = 60 "
        "and an optional short module docstring. No imports or other code. No formatter and "
        "no tests. The remaining implementation and tests belong to another team. Do not use "
        "external services, credentials, other folders or git. Stop once this file exists."
    )
    spec = adapters.build_job("codex", project, prompt)
    if Path(spec["argv"][0]) != expected_exe:
        raise RuntimeError("provider_changed")
    dates = {datetime.now(timezone.utc).date(), datetime.now().date()}
    with subprocess.Popen(spec["argv"], cwd=project, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, shell=False, env=adapters.child_environment(spec["env"]),
                          creationflags=subprocess.CREATE_NO_WINDOW) as process:
        result["handoff"] = {"lead_pid": process.pid, "lead_provider": "codex",
                              "lead_started": datetime.now(timezone.utc).isoformat()}
        save()
        try:
            out, _ = process.communicate(spec["stdin"].encode(), timeout=timeout)
        except subprocess.TimeoutExpired:
            if timeout is None:
                raise
            process.kill()
            process.wait(timeout=15)
            raise RuntimeError("lead_timeout") from None
    evidence = result["handoff"]
    evidence.update(lead_exit=process.returncode, lead_finished=datetime.now(timezone.utc).isoformat())
    parsed = adapters.parse_output("codex", out.decode("utf-8"))
    if process.returncode or parsed["failed"] or not parsed["session_id"]:
        raise RuntimeError("lead_incomplete")
    file = project / "units.py"
    if (list(project.iterdir()) != [file] or not file.is_file() or file.is_symlink()
            or file.stat().st_nlink != 1 or file.stat().st_size > 2048):
        raise RuntimeError("unexpected_lead_output")
    symbols = {}
    for item in ast.parse(file.read_text(encoding="utf-8-sig")).body:
        if isinstance(item, ast.Expr) and isinstance(item.value, ast.Constant) and isinstance(item.value.value, str):
            continue
        if isinstance(item, ast.Assign) and len(item.targets) == 1 and isinstance(item.targets[0], ast.Name):
            symbols[item.targets[0].id] = ast.literal_eval(item.value)
        else:
            raise RuntimeError("unexpected_lead_syntax")
    if symbols != {"SECONDS_PER_MINUTE": 60, "MINUTES_PER_HOUR": 60}:
        raise RuntimeError("missing_lead_milestone")
    evidence.update(lead_file=file.name, lead_sha256=sha256(file.read_bytes()).hexdigest())
    save()
    # Exact UUID match in the expected date buckets of this test only. Never
    # read any other transcript, list accounts or copy authentication material.
    sid = str(uuid.UUID(parsed["session_id"]))
    dates.update({datetime.now(timezone.utc).date(), datetime.now().date()})
    sessions = adapters.session_directory("codex", project)
    for date in sorted(dates):
        bucket = sessions / date.strftime("%Y/%m/%d")
        matches = list(bucket.glob("rollout-*-" + sid + ".jsonl"))
        if len(matches) == 1:
            return matches[0]
    return None


def prepare(client, project, key, result, save, expected_exe, *, timeout: float | None = 600):
    log = run_lead(project, result, save, expected_exe, timeout=timeout)
    ev = result["handoff"]
    client.call("capture", project=key)
    if log:
        try:
            updated = client.call("link_session", project=key, log=str(log), confirmed=True)
            ev["native_eligible"] = bool(updated["session_native"])
            ev["lead_recorded"] = any(e["kind"] == "request" and "duration library" in e["text"]
                                      for e in client.call("events", project=key))
            client.call("unlink_session", project=key)
        except RuntimeError:
            ev["lead_recorded"] = False
    else:
        ev["lead_recorded"] = None
    # This decision is made *after* the lead exits, and never appears in a source file.
    # Each run gets a new value. A clean recipient can learn it only from the brief.
    marker = "journal_" + uuid.uuid4().hex[:10]
    client.call("edit", project=key, fields={
        "architecture": "Reuse units.py and import its two constants in duration_tool.py. Keep units.py intact.",
        "next_steps": "The units milestone is finished. Complete the formatter, CLI and tests. "
                      "The implementation module must additionally declare a constant FORMAT_ID with "
                      "the exact string value " + marker + ". Include a test for FORMAT_ID.",
    })
    ev["marker"] = marker
    ev["marker_absent_in_lead"] = marker.encode() not in (project / "units.py").read_bytes()
    save()


def handoff(client, key, result):
    packet = client.call("packet", project=key, target="codex", language="en")
    brief = packet["markdown"]
    evidence = result["handoff"]
    if evidence["marker"] not in brief or "format_duration" not in brief or "units.py" not in brief:
        raise RuntimeError("brief_incomplete")
    evidence["recovered_after_service_restart"] = True
    evidence["brief_digest"] = sha256(brief.encode()).hexdigest()
    evidence["recipient_started"] = datetime.now(timezone.utc).isoformat()
    return client.call("handoff", project=key, target={"id": "codex", "profile": None},
                       language="en", text=brief, confirmed=True)


def assess(project, result):
    evidence = result["handoff"]
    implementation = ast.parse((project / "duration_tool.py").read_text(encoding="utf-8-sig"))
    imported = any((isinstance(i, ast.ImportFrom) and i.module == "units") or
                   (isinstance(i, ast.Import) and any(a.name == "units" for a in i.names))
                   for i in ast.walk(implementation))
    marker = evidence["marker"]
    evidence["recipient_uses_lead"] = imported
    evidence["lead_unchanged"] = sha256((project / "units.py").read_bytes()).hexdigest() == evidence["lead_sha256"]
    evidence["marker_in_tests"] = marker in (project / "tests" / "test_duration_tool.py").read_text("utf-8-sig")
    env = {k: v for k, v in os.environ.items() if k.upper() in {"SYSTEMROOT", "WINDIR", "TEMP", "TMP"}}
    check = subprocess.run([sys.executable, "-E", "-s", "-B", "-c",
                            "import duration_tool as d; print(d.FORMAT_ID)"],
                           cwd=project, env=env, capture_output=True, timeout=15)
    evidence["marker_in_runtime"] = check.returncode == 0 and check.stdout.strip() == marker.encode()
    evidence["distinct_recipients"] = all(
        t[3] != evidence["lead_pid"] for o in result["observations"] for t in o["tasks"] if t[3])
    return all(evidence[name] for name in ("lead_unchanged", "marker_in_runtime", "marker_in_tests",
               "marker_absent_in_lead", "recipient_uses_lead", "distinct_recipients",
               "recovered_after_service_restart"))
