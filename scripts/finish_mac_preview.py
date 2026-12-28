"""Add the offline handbook beside an already ad hoc signed Mac app.

An input is a trusted signed ZIP from the packaging environment. Ordinary
ZIP readers do not preserve macOS framework links on Windows. Copy the
original bytes and add one file without extracting or updating the app.
"""
from __future__ import annotations

import argparse
import base64
from hashlib import file_digest, sha256
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import shutil
import stat
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "acceptance")]
import check_mac_bundle
import check_mac_seals
from mac_preview import MANUAL, MiB, local, require, zip_item

CHIPS = {"arm64": ("Apple Silicon", "苹果 M 系列芯片的 Mac"),
         "x64": ("Intel", "配备 Intel 处理器的 Mac")}


class OfflineGuide(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids, self.targets, self.images = set(), set(), 0

    def handle_starttag(self, tag, attrs):
        require(tag in {"html", "head", "body", "meta", "title", "style", "main", "header", "footer",
                        "div", "span", "img", "a", "small", "h1", "h2", "h3", "p", "b", "nav", "section",
                        "article", "details", "summary", "ol", "ul", "li", "code", "kbd", "br", "aside",
                        "figure", "figcaption"}, "Unsupported element in the guide.")
        members = dict(attrs)
        require(len(members) == len(attrs) and all(k in {"lang", "charset", "name", "content", "http-equiv",
                "id", "class", "src", "width", "height", "alt", "href", "aria-label", "open"} for k in members),
                "Unexpected manual attributes.")
        if "http-equiv" in members:
            require(members["http-equiv"].lower() == "content-security-policy"
                    and "default-src 'none'" in members.get("content", ""), "Invalid guide policy.")
        if "id" in members:
            require(members["id"] not in self.ids, "Duplicate manual section.")
            self.ids.add(members["id"])
        if tag == "a":
            require(members["href"].startswith("#"), "Unexpected manual link.")
            self.targets.add(members["href"][1:])
        if tag == "img":
            require(members["src"].startswith("data:image/png;base64,"), "Unexpected manual image.")
            self.images += 1


def guide(arch, version):
    cpu, match = CHIPS[arch]
    text = local(ROOT / "docs/mac-guide.template.html", MiB).read_text(encoding="utf-8-sig")
    require("0.1.4" in text and version == "0.1.4" and "default-src 'none'" in text
            and not re.search(r"(?i)https?:|file:|@import|url\s*\(|[a-z]:\\", text), "Review manual and version.")
    for key, path in [("icon", "assets/icon.png"), ("timeline", "docs/images/timeline-zh-CN.png")]:
        b = local(ROOT / path, MiB).read_bytes()
        require(b.startswith(b"\x89PNG\r\n\x1a\n") and b.endswith(b"IEND\xaeB\x60\x82"), "Invalid image.")
        text = text.replace("@@" + key + "@@", "data:image/png;base64," + base64.b64encode(b).decode("ascii"))
    text = text.replace("@@cpu@@", cpu).replace("@@match@@", match)
    check = OfflineGuide()
    check.feed(text)
    check.close()
    require("@@" not in text and check.images == 2 and len(check.targets) >= 7 and check.targets <= check.ids,
            "Broken guide or missing section.")
    return text.encode("utf-8")


def finish(archive, arch, output):
    archive = local(archive.absolute(), 550 * MiB)
    output = output.absolute()
    require(output.resolve() == output and not str(output).startswith(("//", "\\\\")), "Use a local output folder.")
    output.mkdir(exist_ok=True, parents=True)
    original = check_mac_bundle.verify(archive, arch)
    require(not original["manual"], "Input already contains a manual.")
    version = original["version"]
    manual = guide(arch, version)
    title = CHIPS[arch][0].replace(" ", "-")
    dest = output / f"Agent-Blackbox-{version}-macOS-{title}.zip"
    require(not os.path.lexists(dest), "Use a new output directory.")
    with tempfile.TemporaryDirectory(dir=output, prefix=".checked-") as scratch:
        tmp = Path(scratch) / dest.name
        with archive.open("rb") as src, tmp.open("xb") as dst:
            shutil.copyfileobj(src, dst, MiB)
        with tmp.open("rb") as src:
            require(file_digest(src, "sha256").hexdigest() == original["archive_sha256"],
                    "Input changed.")
        with zipfile.ZipFile(tmp, "a", allowZip64=False) as z:
            zip_item(z, MANUAL, manual, stat.S_IFREG | 0o644)
        result = check_mac_bundle.verify(tmp, arch)
        with zipfile.ZipFile(tmp) as z:
            require(result["manual"] and result["entries"] == original["entries"] + 1
                    and z.read(MANUAL) == manual, "Unexpected payload.")
            seals = check_mac_seals.inspect(z)
        # Exclusive creation on every platform. Never replace an existing delivery.
        if os.name == "nt":
            tmp.rename(dest)
        else:
            os.link(tmp, dest)
            tmp.unlink()
    return dict(name=dest.name, **result, **seals, manual_sha256=sha256(manual).hexdigest(),
                ad_hoc=True, developer_id=False, apple_notarized=False, macos_launched=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--signed", type=Path, required=True)
    parser.add_argument("--arch", choices=CHIPS, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(finish(args.signed, args.arch, args.out), sort_keys=True))
