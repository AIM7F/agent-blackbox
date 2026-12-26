"""Offline source ZIP policy tests, independent of Git and external applications."""
from hashlib import sha1, sha256
from io import BytesIO
import json
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch
import warnings
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from . import check_package as audit
from scripts import source


class SourceTreeTests(unittest.TestCase):
    """The exporter sees synthetic Git plumbing output and an in-memory archive only."""

    prefix = "agent-blackbox-0.1.0/"
    files = {"package.json": b'{"version":"0.1.0"}\n', "ui/entry.ts": b"run()\n",
             "ui/图标.png": b"\x89PNG\r\n\x00", "empty": b""}

    def setUp(self):
        self.enterContext(patch.object(source.subprocess, "run", side_effect=AssertionError("no process")))
        self.git = self.enterContext(patch.object(source, "git"))

    @staticmethod
    def row(name, data=b"", *, width=40, mode=b"100644", kind=b"blob"):
        digest = sha1 if width == 40 else sha256
        payload = b"blob %d\0" % len(data) + data
        oid = digest(payload, usedforsecurity=False).hexdigest().encode()
        return b"%s %s %s %7d\t%s\0" % (mode, kind, oid, len(data), name.encode())

    def tree(self, width=40):
        raw = b"".join(self.row(n, data, width=width, mode=b"100755" if n == "ui/entry.ts" else b"100644")
                       for n, data in self.files.items())
        return source.tree_entries("a" * width, raw)

    def verify(self, files, *, width=40, extra=(), mode=None, comment=None):
        stream = BytesIO()
        with ZipFile(stream, "w", compression=ZIP_DEFLATED) as archive:
            archive.comment = comment if comment is not None else b"a" * width
            archive.writestr(self.prefix, b"")
            archive.writestr(self.prefix + "ui/", b"")
            for name, content in files.items():
                item = ZipInfo(self.prefix + name)
                item.external_attr = mode if mode is not None else (
                    ((stat.S_IFREG | 0o755) << 16) if name == "ui/entry.ts" else 0x20)
                archive.writestr(item, content)
            with warnings.catch_warnings():
                warnings.filterwarnings("ignore", "Duplicate name:", UserWarning)
                for name, content in extra:
                    archive.writestr(name, content)
        with ZipFile(stream, "a") as archive:
            manifest = self.prefix + "SOURCE-MANIFEST.json"
            try:
                hashes = source.seal_archive(archive, self.prefix, "a" * width, *self.tree(width))
            except ValueError:
                self.assertNotIn(manifest, archive.namelist())
                raise
        with ZipFile(stream) as archive:
            self.assertIsNone(archive.testzip())
            self.assertEqual(archive.namelist().count(manifest), 1)
            self.assertEqual(json.loads(archive.read(manifest)), {
                "format": "agent-blackbox.source.v1", "commit": "a" * width, "files": hashes})
            return hashes

    def test_two_object_formats_produce_identical_byte_manifest(self):
        expected = {name: sha256(content).hexdigest() for name, content in self.files.items()}
        for width in (40, 64):
            with self.subTest(width=width):
                self.assertEqual(self.verify(self.files, width=width), expected)

    def test_missing_duplicate_extra_or_transformed_files_are_not_manifested(self):
        missing = {name: data for name, data in self.files.items() if name != "empty"}
        for width in (40, 64):
            for label, files, extra in (
                ("export-ignore", missing, ()),
                ("duplicate", self.files, ((self.prefix + "empty", b""),)),
                ("extra", self.files, ((self.prefix + "untracked.txt", b"extra"),)),
                ("outside", self.files, (("another/empty", b""),)),
                ("directory", self.files, ((self.prefix + "untracked/", b""),)),
                ("same-size", {**self.files, "ui/entry.ts": b"end()\n"}, ()),
                ("line-endings", {**self.files, "ui/entry.ts": b"run()\r\n"}, ()),
                ("binary", {**self.files, "ui/图标.png": b"\x89PNG\r\n\x01"}, ()),
            ):
                with self.subTest(width=width, kind=label), self.assertRaises(ValueError):
                    self.verify(files, width=width, extra=extra)

    def test_member_type_revision_and_permissions_are_checked(self):
        for bits in (stat.S_IFLNK << 16, stat.S_IFDIR << 16, stat.FILE_ATTRIBUTE_REPARSE_POINT,
                     stat.S_IFIFO << 16, stat.FILE_ATTRIBUTE_DIRECTORY,
                     (stat.S_IFREG | 0o755) << 16, (stat.S_IFREG | 0o644) << 16):
            with self.subTest(bits=bits), self.assertRaises(ValueError):
                self.verify(self.files, mode=bits)
        with self.assertRaises(ValueError):
            self.verify(self.files, comment=b"b" * 40)

    def test_no_symlinks_gitlinks_unbounded_or_malformed_ls_tree(self):
        normal = self.row("main.py")
        for raw in (b"", normal[:-1], normal + normal, normal + b"\0",
                    self.row("link", b"target", mode=b"120000"),
                    self.row("submodule", mode=b"160000", kind=b"commit"),
                    self.row("folder", mode=b"040000", kind=b"tree"),
                    self.row("main.py", width=64), self.row("main.py", kind=b"commit"),
                    normal.replace(b"      0\t", b"16777217\t"),
                    normal.replace(b"main", b"\xff")):
            with self.subTest(size=len(raw)), self.assertRaises(ValueError):
                source.tree_entries("a" * 40, raw)

    def test_windows_components_and_implicit_directory_aliases_are_refused(self):
        for name in ("../main", ".git/HEAD", "nested/.git/config", "release/build", "out/extra",
                     "acceptance/results/new.json", "node_modules/a.js", "source-manifest.json", "example.jsonl",
                     "SOURCE-MANIFEST.JSON/file", "a//b", "/full", "C:/outside", "data:stream",
                     "con.txt", "test/LPT1.py", "end.", "a./file", "dir\\name", "a\tb", "Ａ.txt",
                     "s" * 256, "name/" * 32 + "entry"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                source.tree_entries("a" * 40, self.row(name))
        for first, second in (("Ui/a.ts", "ui/b.ts"), ("a", "A/b"), ("a/b", "a"), ("a.ts", "A.TS")):
            with self.subTest(first=first), self.assertRaises(ValueError):
                source.tree_entries("a" * 40, self.row(first) + self.row(second))

    def test_export_attributes_on_parent_or_blob_fail_closed(self):
        files, folders = self.tree()
        paths = files.keys() | folders
        names = [path.encode() for path in sorted(paths)]
        flags = (b"export-ignore", b"export-subst", b"filter")
        valid = b"".join(name + b"\0" + key + b"\0unspecified\0" for name in names for key in flags)
        self.git.return_value = valid
        source.check_attributes(paths)
        self.git.assert_called_once_with("check-attr", "--cached", "-z", "--stdin",
                                         "export-ignore", "export-subst", "filter", data=b"\0".join(names) + b"\0")
        for name, key in ((b"ui", b"export-ignore"), (b"ui/entry.ts", b"export-subst"), (b"empty", b"filter")):
            stem = name + b"\0" + key + b"\0"
            self.git.return_value = valid.replace(stem + b"unspecified", stem + b"set")
            with self.subTest(key=key), self.assertRaises(ValueError):
                source.check_attributes(paths)
        for value in (valid[:-1], valid + b"\0", valid.replace(b"empty", b"renamed"), b""):
            self.git.return_value = value
            with self.assertRaises(ValueError):
                source.check_attributes(paths)

    def test_only_clean_full_object_ids_are_accepted(self):
        for width in (40, 64):
            self.git.side_effect = [b"a" * width + b"\n", b"", b""]
            self.assertEqual(source.reviewed_head(), "a" * width)
        for values in ([b"HEAD"], [b"a" * 39], [b"z" * 40],
                       [b"a" * 40, b"dirty\0"], [b"a" * 40, b"", b"staged\0"]):
            self.git.side_effect = values
            with self.assertRaises(ValueError):
                source.reviewed_head()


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
