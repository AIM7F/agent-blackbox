"""Check the proposed Git index and local history for files unsafe to publish."""

from __future__ import annotations

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
GIT_ENV = {**os.environ, "GIT_NO_LAZY_FETCH": "1", "GIT_TERMINAL_PROMPT": "0"}
MAX_BYTES = 16 * 1024 * 1024
EXCLUDED = re.compile(
    r"(?i)(?:^|/)(?:\.env(?:\..*)?|\.ssh|\.aws|\.gnupg|\.codex|\.gemini|\.claude|"
    r"\.agent-blackbox|node_modules|\.venv|__pycache__|auth\.json|credentials\.json|"
    r"tokens?\.json|settings\.local\.json|id_rsa|id_ed25519|\.npmrc|\.netrc|"
    r"cookies\.txt|login data|antigravity-routing\.json|UserData|SOURCE-MANIFEST\.json)(?:/|$)|"
    r"\.(?:sqlite\d*|db)(?:-(?:wal|shm|journal))?$|\.bundle$|"
    r"\.(?:key|pem|pfx|p12|p7b|dpapi|kdbx|har|log|pyc|dmp|exe|msi|dll|pyd|7z|zip|tgz)$"
)
SIGNATURES = {
    "provider-token": re.compile(
        rb"(?<![A-Za-z0-9])(?:sk-(?:proj-|ant-|admin-)?[A-Za-z0-9_-]{30,}|"
        rb"gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,}|"
        rb"glpat-[A-Za-z0-9_-]{19,}|AIza[A-Za-z0-9_-]{35}|"
        rb"AKIA[A-Z0-9]{16}|npm_[A-Za-z0-9]{30,}|xox[baprs]-[A-Za-z0-9-]{24,})"
    ),
    "private-key": re.compile(rb"-----BEGIN (?:[A-Z0-9 ]{1,60} )?PRIVATE KEY-----"),
    "embedded-url-access": re.compile(rb"(?i)://[^ /<>@\r\n:]{1,200}:[^ /<>@\r\n]{2,200}@"),
    "auth-header": re.compile(rb"(?i)\bauthorization:\s*(?:basic|bearer)\s+[A-Za-z0-9_.+/=-]{24,}"),
    "signed-token": re.compile(rb"\beyJ[\w-]{9,}\.[\w-]{12,}\.[\w-]{15,}"),
    "home-path": re.compile(
        rb"(?i)(?:[A-Z]:[/\\]+(?:users|documents and settings)[/\\]+|/(?:Users|home)/)"
        rb"(?!<|\$|%|\{)[A-Za-z0-9_.-]{2,}[/\\]+"
    ),
    "credential-assignment": re.compile(
        rb"(?i)\b(?:password|private_key|auth_token|client_secret|api_?key|secret_access_key)"
        rb"['\"]?\s*[:=]\s*['\"]?[0-9a-z_.+/=-]{20,}"
    ),
}


def git(*args: str) -> bytes:
    return subprocess.run(
        ["git", "--no-replace-objects", *args], cwd=ROOT, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, check=True, env=GIT_ENV,
    ).stdout


def tree_entries(data: bytes, hash_bytes: int):
    """Read binary Git trees, including every alias for one reused object."""
    if hash_bytes not in {20, 32}:
        raise ValueError("unknown Git object format")
    pos = 0
    while pos < len(data):
        split = data.index(b" ", pos)
        stop = data.index(b"\x00", split + 1)
        mode = data[pos:split]
        name = data[split + 1:stop].decode("utf-8", "replace")
        pos = stop + 1 + hash_bytes
        if pos > len(data) or not name or "/" in name:
            raise ValueError("invalid Git tree")
        yield mode, name


def unsafe_name(name: str) -> bool:
    raw = name.encode("utf-8")
    return any(pattern.search(raw) for pattern in SIGNATURES.values())


def reviewed_historical_example(name, code, line, data, *, indexed):
    """One past, hand-reviewed alias test used a fictional home named 'test'.

    Match its exact unmodified bytes. An indexed copy, another file, an edit
    or any other rule is still a blocking finding. Keep the match in reports.
    """
    return (not indexed and name == "tests/test_macos_paths.py" and code == "home-path"
            and line == 60 and sha256(data).hexdigest() ==
            "d1f9a919f965112313e34863b96ee204658021d828dd7257f23d012f694c6a5e")


def check_index(history: bool) -> dict:
    if not (ROOT / ".git").exists():
        raise ValueError("run this check from the repository's source checkout")
    entries = git("ls-files", "--stage", "-z").split(b"\x00")
    files: dict[str, str] = {}
    issues = []
    count = 0

    def issue(rule: str, name: str, oid: str, line: int | None = None) -> None:
        # The matched value is never part of the report.
        if unsafe_name(name):
            name = "<sensitive filename>"
        record = {"rule": rule, "file": name, "object": oid[:12]}
        if line is not None:
            record["line"] = line
        if record not in issues:
            issues.append(record)

    for entry in entries:
        if not entry:
            continue
        meta, path = entry.split(b"\t", 1)
        mode, oid, stage = meta.decode("ascii").split()
        name = path.decode("utf-8", "replace")
        count += 1
        if stage != "0" or mode not in {"100644", "100755"}:
            issue("unmerged-or-nonregular-entry", name, oid)
        if EXCLUDED.search(name):
            issue("private-or-generated-filename", name, oid)
        if unsafe_name(name):
            issue("sensitive-filename", name, oid)
        files[oid] = name
    if count == 0:
        raise ValueError("empty Git index")
    indexed_objects = frozenset(files)
    reviewed_examples = []
    if history:
        for row in git("rev-list", "--objects", "--all").splitlines():
            raw_id, _, raw_name = row.partition(b" ")
            oid, name = raw_id.decode("ascii"), raw_name.decode("utf-8", "replace")
            if EXCLUDED.search(name):
                issue("private-or-generated-filename", name, oid)
            files.setdefault(oid, name or "<revision>")
    # A batch process avoids spawning one Git subprocess per tracked file.
    checked = 0
    with subprocess.Popen(
        ["git", "--no-replace-objects", "cat-file", "--batch"], cwd=ROOT,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=GIT_ENV,
    ) as child:
        try:
            for oid, name in files.items():
                child.stdin.write(oid.encode("ascii") + b"\n")
                child.stdin.flush()
                header = child.stdout.readline().split()
                if len(header) != 3 or header[0] != oid.encode("ascii"):
                    raise ValueError("unable to read a Git object")
                length = int(header[2])
                if length > MAX_BYTES:
                    issue("oversize-object", name, oid)
                    remaining = length
                    while remaining:
                        chunk = child.stdout.read(min(1 << 20, remaining))
                        if not chunk:
                            raise ValueError("short Git object")
                        remaining -= len(chunk)
                    child.stdout.read(1)
                    continue
                data = child.stdout.read(length)
                if len(data) != length or child.stdout.read(1) != b"\n":
                    raise ValueError("truncated Git object")
                checked += 1
                if header[1] == b"tree":
                    for mode, component in tree_entries(data, len(oid) // 2):
                        path = component if name == "<revision>" else name.rstrip("/") + "/" + component
                        if mode not in {b"40000", b"100644", b"100755"}:
                            issue("nonregular-history-entry", path, oid)
                        if EXCLUDED.search(component):
                            issue("private-or-generated-filename", path, oid)
                        if unsafe_name(component):
                            issue("sensitive-filename", path, oid)
                    continue
                if data.startswith(b"SQLite format 3\x00"):
                    issue("sqlite-database", name, oid)
                if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
                    data = data.decode("utf-16", "replace").encode("utf-8")
                for code, pattern in SIGNATURES.items():
                    found = pattern.search(data)
                    if found:
                        line = data.count(b"\n", 0, found.start()) + 1
                        if header[1] == b"blob" and reviewed_historical_example(
                                name, code, line, data, indexed=oid in indexed_objects):
                            reviewed_examples.append({"rule": code, "file": name, "object": oid[:12],
                                                      "line": line, "reason": "synthetic macOS path fixture"})
                        else:
                            issue(code, name, oid, line)
        finally:
            child.stdin.close()
        if child.wait(timeout=10):
            raise ValueError("git cat-file failed")
    return {
        "result": "FAIL" if issues else "PASS",
        "index_entries": count,
        "checked_objects": checked,
        "include_history": history,
        "reviewed_historical_examples": reviewed_examples,
        "issues": issues,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index-only", action="store_true", help="skip objects reachable from local refs")
    args = parser.parse_args()
    try:
        result = check_index(history=not args.index_only)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        print(f"Incomplete Git scan ({type(exc).__name__}).", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return 0 if result["result"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
