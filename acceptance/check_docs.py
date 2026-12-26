"""Offline link checks for top-level Markdown files and the docs tree.

Check paths, including exact case on Windows. Do not fetch external resources or
try to interpret heading fragments. Diagnostics never echo a raw destination.
"""
from __future__ import annotations

import argparse
from html import unescape
import json
from pathlib import Path
import re
import stat
import tempfile
from urllib.parse import unquote


ROOT = Path(__file__).resolve().parents[1]
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
CODE = re.compile(r"(`+).*?\1")
REFERENCE = re.compile(r"^ {0,3}\[[^\]\n]+\]:[ \t]*")
HTML = re.compile(r"""<(img|a)\b[^>]*?\b(?:src|href)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))""", re.I)
REMOTE = re.compile(r"(?i)^(?:https?://|mailto:|tel:)")


def destination(text: str) -> str:
    """Read the URL before an optional title. Keep balanced parentheses in filenames."""
    text = text.lstrip()
    if text.startswith("<"):
        return text[1:].partition(">")[0]
    result = []
    depth = i = 0
    while i < len(text):
        c = text[i]
        if c.isspace() or (c == ")" and depth == 0):
            break
        if c == "\\" and i + 1 < len(text) and text[i + 1] in "()[] ":
            i += 1
            c = text[i]
        elif c in "()":
            depth += 1 if c == "(" else -1
        result.append(c)
        i += 1
    return "".join(result)


def links(markdown: str):
    fence = ""
    for number, row in enumerate(markdown.splitlines(), 1):
        if fence:
            if re.fullmatch(r" {0,3}" + re.escape(fence[0]) + "{%d,}" % len(fence) + r"[ \t]*", row):
                fence = ""
            continue
        if opening := FENCE.match(row):
            fence = opening[1]
            continue
        row = CODE.sub(lambda chunk: " " * len(chunk[0]), row)
        if match := REFERENCE.match(row):
            yield number, match.end() + 1, destination(row[match.end():]), False
        # Inspect both links in a linked image such as [![alt](image)](page).
        labels = []
        for marker in re.finditer(r"(?<!\\)[\[\]]", row):
            if marker[0] == "[":
                labels.append(marker.start() > 0 and row[marker.start() - 1] == "!")
            elif labels:
                image = labels.pop()
                if row.startswith("(", marker.end()):
                    yield number, marker.end() + 2, destination(row[marker.end() + 1:]), image
        for match in HTML.finditer(row):
            field = next(i for i in (2, 3, 4) if match[i] is not None)
            yield number, match.start(field) + 1, match[field], match[1].lower() == "img"


def linked(info) -> bool:
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def problem(root: Path, document: Path, raw: str, image: bool) -> str | None:
    # Remove URL suffixes before decoding so a literal %23 stays part of a filename.
    path = re.split("[?#]", raw, maxsplit=1)[0]
    if not path:
        return "empty-destination"
    try:
        path = unquote(path, errors="strict")
    except UnicodeDecodeError:
        return "invalid-url-encoding"
    if path[0] in "/~$%" or "\\" in path or ":" in path or any(ord(c) < 32 for c in path):
        return "private-or-nonrelative-path"
    location = document.parent
    for name in path.split("/"):
        if not location.is_dir():
            return "not-a-directory"
        if not name or name == ".":
            continue
        if name == "..":
            if location == root:
                return "outside-repository"
            location = location.parent
            continue
        if name.casefold() == ".git" or name.endswith((" ", ".")):
            return "unsafe-path"
        # Path.exists() alone silently accepts misspellings on case-insensitive volumes.
        try:
            names = {item.name for item in location.iterdir()}
            if name not in names:
                if any(name.casefold() == candidate.casefold() for candidate in names):
                    return "wrong-case"
                return "missing-target"
            location = location / name
            mode = location.lstat()
            if linked(mode):
                return "linked-target"
            if not (stat.S_ISREG(mode.st_mode) or stat.S_ISDIR(mode.st_mode)):
                return "nonregular-target"
        except OSError:
            return "unreadable-target"
    if image and not location.is_file():
        return "image-not-file"
    if path.endswith("/") and not location.is_dir():
        return "not-a-directory"
    return None


def check(root: Path) -> dict:
    errors = []
    documents = local = external = 0
    folders = [root]
    while folders:
        folder = folders.pop()
        for source in sorted(folder.iterdir(), key=lambda p: p.name):
            if folder == root and source.name != "docs" and source.suffix.lower() != ".md":
                continue
            relative = source.relative_to(root).as_posix()
            info = source.lstat()
            if linked(info):
                errors.append({"file": relative, "reason": "linked-document-or-folder"})
                continue
            if stat.S_ISDIR(info.st_mode):
                if folder != root or source.name == "docs":
                    folders.append(source)
                continue
            if source.suffix.lower() != ".md":
                continue
            if not stat.S_ISREG(info.st_mode):
                errors.append({"file": relative, "reason": "nonregular-document"})
                continue
            documents += 1
            try:
                body = source.read_text(encoding="utf-8-sig")
            except (UnicodeError, OSError):
                errors.append({"file": relative, "reason": "unreadable-document"})
                continue
            for line, column, target, image in links(body):
                target = unescape(target).strip()
                if REMOTE.match(target):
                    external += 1
                    continue
                if target.startswith("#") and not image:
                    continue
                local += 1
                if error := problem(root, source, target, image):
                    errors.append({"file": relative, "line": line, "column": column, "reason": error})
    if not documents:
        errors.append({"reason": "no-markdown-found"})
    return {"result": "FAIL" if errors else "PASS", "documents": documents,
            "local_targets": local, "external_skipped": external, "errors": errors}


def smoke():
    with tempfile.TemporaryDirectory(prefix="abx-docs-") as scratch:
        root = Path(scratch)
        docs = root / "docs" / "nested"
        docs.mkdir(parents=True)
        (docs / "a (b).png").write_bytes(b"fixture")
        page = docs / "page.md"
        page.write_text('[home](../../README.md#start)\n![image](<a (b).png> "Title")\n', encoding="utf-8")
        entry = root / "README.md"
        entry.write_text('[doc](docs/nested/page.md?q#part)\n[ref]: docs/nested/a%20(b).png\n'
                         '<img src="docs/nested/a%20%28b%29.png">\n[x](https://example.invalid/)\n'
                         '[heading](#top)\n`[code](missing)`\n~~~\n[code](missing)\n~~~\n'
                         '[![preview](docs/nested/a%20(b).png)](docs/nested/)\n', encoding="utf-8")
        good = check(root)
        if (good["result"], good["documents"], good["local_targets"], good["external_skipped"]) != ("PASS", 2, 7, 1):
            raise RuntimeError("valid-link smoke test failed")
        bad = ["docs/Nested/page.md", "missing.md", "%2E%2E/outside", "file:///private",
               "C:/private/file", "//private/share", "~/.config", "docs/", ".git/config"]
        entry.write_text("\n".join(f"![x]({item})" for item in bad), encoding="utf-8")
        errors = check(root)["errors"]
        if [e["line"] for e in errors] != list(range(1, len(bad) + 1)):
            raise RuntimeError("unsafe-link smoke test failed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-test", action="store_true", help="check only disposable link fixtures")
    if parser.parse_args().self_test:
        smoke()
        print("PASS documentation checker smoke tests")
        return 0
    try:
        report = check(ROOT)
    except OSError:
        print("Could not enumerate local documentation.")
        return 2
    print(json.dumps(report, indent=2))
    return 0 if report["result"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
