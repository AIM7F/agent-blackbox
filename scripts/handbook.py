"""Create a single offline quick start using only the reviewed public images."""
from __future__ import annotations

import argparse
from base64 import b64encode
from hashlib import sha256
from html.parser import HTMLParser
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
ASSETS = {
    "../assets/icon.png": "c40c9955a4267b830a1ae92d92b6a2bc003aa6d526af6cdc582ae962f4963719",
    "images/timeline-zh-CN.png": "34704f8d5a63dd0a98ac74d2e9231ca3082cebb070eaf4c82a68ebff317d1670",
    "images/timeline-en.png": "100386c02dc7e1d04ba0d915d4eaf794efeff58a7feea7f868577ce3be134cb9",
}


class Guide(HTMLParser):
    def __init__(self):
        super().__init__()
        self.images = []
        self.guarded = False
        self.languages = []

    def handle_starttag(self, tag, attrs):
        if tag not in ("html head meta title style body input header div img span b label main article "
                       "section p h1 ol li strong figure figcaption aside h2 details summary footer").split():
            raise ValueError("Unexpected guide element.")
        fields = dict(attrs)
        if len(fields) != len(attrs) or any(k.startswith("on") or k in ("srcset", "style", "href") for k in fields):
            raise ValueError("Unexpected guide attribute.")
        if tag == "meta" and "http-equiv" in fields:
            if fields["http-equiv"].lower() != "content-security-policy":
                raise ValueError("Unexpected HTTP directive.")
            self.guarded = fields.get("content") == (
                "default-src 'none'; img-src 'self' data:; style-src 'unsafe-inline'; "
                "base-uri 'none'; form-action 'none'; connect-src 'none'")
        if tag == "article":
            self.languages.append(fields.get("lang"))
        if tag == "img":
            self.images.append(fields.get("src"))
        elif "src" in fields:
            raise ValueError("Unexpected guide resource.")


def render() -> bytes:
    template = (ROOT / "docs/start.html").read_text(encoding="utf-8")
    parser = Guide()
    parser.feed(template)
    parser.close()
    if (not parser.guarded or parser.images != list(ASSETS) or parser.languages != ["zh-Hant", "en"]
            or re.search(r"url\s*\(|@import|https?://|file:/", template, re.I)):
        raise ValueError("Review offline resource policy and language coverage.")
    for name, digest in ASSETS.items():
        item = ROOT / "docs" / name
        if not item.resolve(strict=True).is_relative_to(ROOT) or item.stat().st_size > 2**20:
            raise ValueError("Unexpected guide image.")
        data = item.read_bytes()
        if sha256(data).hexdigest() != digest:
            raise ValueError("Recheck the image for private data before updating the digest.")
        encoded = b64encode(data).decode("ascii")
        template = template.replace(f'src="{name}"', f'src="data:image/png;base64,{encoded}"')
    return template.replace("img-src 'self' data:", "img-src data:").encode("utf-8")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--output", type=Path, help="new local .html file, never overwritten")
    args = cli.parse_args()
    content = render()
    if args.output:
        if args.output.suffix.lower() != ".html":
            cli.error("Choose a new HTML file.")
        with args.output.open("xb") as target:
            target.write(content)
    print(f"Offline guide verified, {len(content)} bytes, SHA-256 {sha256(content).hexdigest()}")
