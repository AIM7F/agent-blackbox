"""Offline source ZIP policy tests, independent of Git and external applications."""
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from . import check_package as audit


class SourceTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(audit, "ROOT", self.root))
        self.body = {n: ("fixture " + n).encode() for n in audit.REQUIRED}
        for name, content in self.body.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        self.meta = {"format": "agent-blackbox.source.v1", "commit": "a" * 40,
                     "files": {n: sha256(b).hexdigest() for n, b in self.body.items()}}
        self.output = self.root / "SOURCE-MANIFEST.json"

    def save(self):
        self.output.write_text(json.dumps(self.meta), encoding="utf-8")

    def test_manifest_checks_contents_after_extraction(self):
        self.save()
        self.assertEqual(audit.archived_source(), self.body)
        (self.root / "NOTICE").write_text("replaced", encoding="utf-8")
        with self.assertRaises(audit.Invalid):
            audit.archived_source()

    def test_unavailable_without_manifest_or_alongside_git(self):
        with self.assertRaises(audit.Invalid):
            audit.archived_source()
        self.save()
        (self.root / ".git").mkdir()
        with self.assertRaises(audit.Invalid):
            audit.archived_source()

    def test_no_path_escapes_or_ambiguous_file_names(self):
        for name in ("../unrelated", "C:/outside", "./moved", ".git/HEAD", "file:stream",
                     "release/output", "docs//x", "desktop/MAIN.cjs", "docs/\u0000"):
            with self.subTest(name=name):
                self.meta["files"][name] = "d" * 64
                self.save()
                with self.assertRaises(audit.Invalid):
                    audit.archived_source()
                del self.meta["files"][name]

    def test_invalid_metadata_never_authorizes_inputs(self):
        self.meta["files"].pop("LICENSE")
        self.save()
        with self.assertRaises(audit.Invalid):
            audit.archived_source()
        self.output.write_text('{"files": {}, "files": {}}', encoding="utf-8")
        with self.assertRaises(audit.Invalid):
            audit.archived_source()
