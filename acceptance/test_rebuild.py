"""Synthetic, offline release receipts. Never run a build or a packaged program."""
from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
from io import BytesIO, StringIO
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from . import verify_delivery as delivery
from . import verify_rebuild as rebuild


def digest(data):
    return sha256(data).hexdigest()


def portable_zip(payload):
    stream = BytesIO()
    with ZipFile(stream, "w") as archive:
        for name, data in payload.items():
            entry = ZipInfo(name)
            entry.create_system = 0
            entry.external_attr = 0x20
            archive.writestr(entry, data, compress_type=ZIP_DEFLATED)
    return stream.getvalue()


class RebuildTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.folder = self.root / "delivery"
        self.folder.mkdir()
        self.release = self.root / "package.json"
        self.rebuilt = self.root / "rebuilt.json"
        self.manifest = self.root / "SOURCE-MANIFEST.json"
        self.inputs = self.release, self.rebuilt, self.folder, self.manifest
        self.setup, self.portable, source, _ = delivery.layout(delivery.VERSION)
        self.files = delivery.fixtures()
        with ZipFile(BytesIO(self.files[source])) as archive:
            self.manifest.write_bytes(archive.read(f"agent-blackbox-{delivery.VERSION}/SOURCE-MANIFEST.json"))
        with ZipFile(BytesIO(self.files[self.portable])) as archive:
            self.app = {name: archive.read(name) for name in archive.namelist()}
        # A single inert ASAR record and a sibling whose lexical order differs
        # from desktop directory traversal order.
        header = json.dumps({"files": {"x": {"size": 1, "offset": "0", "integrity": {}}}}).encode()
        padded = header + b"\0" * (-len(header) % 4)
        prefix = struct.pack("<4I", 4, len(padded) + 8, len(padded) + 4, len(header))
        self.app[delivery.APP + "resources/app.asar"] = prefix + padded + b"x"
        self.app[delivery.APP + "resources.bin"] = b"sibling"
        self.files[self.portable] = portable_zip(self.app)
        self.publish_fixtures()
        payload = {key[len(delivery.APP):]: data for key, data in self.app.items() if key != delivery.README}
        rows = [(name, digest(payload[name])) for name in sorted(payload, key=lambda p: p.split("/"))]
        self.original = {
            "source": "git-index", "result": "PASS", "version": delivery.VERSION, "service_smoke": "passed",
            "files": len(payload) - 1, "unpacked_bytes": sum(map(len, payload.values())) - len(delivery.MARKER),
            "installer_bytes": len(self.files[self.setup]), "installer_sha256": digest(self.files[self.setup]),
            "desktop_sha256": digest(payload["Agent Blackbox.exe"]), "asar_members": 1,
            "python_sources": sum(n.startswith("resources/runtime/blackbox/") for n in payload),
            "portable_bytes": len(self.files[self.portable]), "portable_members": len(self.app),
            "portable_sha256": digest(self.files[self.portable]),
            "tree_digest": digest(json.dumps(rows, separators=(",", ":")).encode()),
        }
        self.repeat = dict(self.original, source="source-manifest", installer_sha256=digest(b"other setup"))
        self.receipts()
        # The fixture PE describes a header only. Real setup files require at least 60 MiB.
        self.enterContext(patch.object(rebuild, "MIN_SETUP", 1))

    def publish_fixtures(self):
        self.files[delivery.SUMS] = "".join(
            f"{digest(data)}  {name}\n" for name, data in sorted(self.files.items()) if name != delivery.SUMS
        ).encode()
        for name, data in self.files.items():
            (self.folder / name).write_bytes(data)

    def receipts(self, first=None, second=None):
        self.release.write_bytes(json.dumps(first or self.original).encode())
        self.rebuilt.write_bytes(json.dumps(second or self.repeat).encode())

    def test_verified_manifest_and_nonidentical_setup_are_distinct(self):
        before = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        report = rebuild.verify(*self.inputs)
        self.assertEqual(report["result"], "PASS", report)
        self.assertEqual(report["rebuilt_manifest_commit"], report["commit"])
        self.assertTrue(report["rebuilt_manifest_matched"])
        self.assertEqual(report["payload"]["tree_digest"], self.original["tree_digest"])
        self.assertFalse(report["installer"]["reported_hashes_match"])
        self.assertIn("cause is unverified", report["installer"]["assessment"])
        self.assertNotIn(str(self.root), json.dumps(report))
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()})

    def test_no_commit_claim_from_payloads_alone(self):
        self.receipts(second=dict(self.original, source="source-manifest"))
        report = rebuild.verify(*self.inputs[:3])
        self.assertEqual(report["result"], "PASS", report)
        self.assertTrue(report["installer"]["reported_hashes_match"])
        self.assertIsNone(report["rebuilt_manifest_matched"])
        self.assertIsNone(report["rebuilt_manifest_commit"])
        self.assertIn("Payload comparison only", report["source_evidence"])

    def test_missing_duplicate_untrusted_or_stale_evidence(self):
        for path in (self.release, self.rebuilt, self.manifest, self.folder / delivery.BUILD):
            raw = path.read_bytes()
            first_key = next(iter(json.loads(raw)))
            # The second value is valid. Last-key-wins parsing would silently accept it.
            duplicate = json.dumps({first_key: "never-print-this"}).encode()[:-1] + b"," + raw[1:]
            for bad in (b"", b"{", duplicate):
                with self.subTest(file=path.name, size=len(bad)):
                    path.write_bytes(bad)
                    report = rebuild.verify(*self.inputs)
                    self.assertEqual(report["result"], "FAIL")
                    self.assertNotIn("never-print-this", json.dumps(report))
            path.write_bytes(raw)
        self.manifest.write_bytes(self.manifest.read_bytes().replace(b"a" * 40, b"b" * 40))
        self.assertEqual(rebuild.verify(*self.inputs)["check"], "extracted-manifest")
        self.rebuilt.unlink()
        self.assertEqual(rebuild.verify(*self.inputs)["check"], "rebuild-receipt")

    def test_distinct_receipt_roles_and_evidence_required(self):
        self.receipts(self.repeat, self.original)
        self.assertEqual(rebuild.verify(*self.inputs)["result"], "FAIL")
        for row in (dict(self.repeat, source="git-index"), dict(self.repeat, service_smoke="not run"),
                    dict(self.repeat, result="FAIL"), dict(self.repeat, asar_members=True),
                    dict(self.repeat, version="9.0.0"), dict(self.repeat, installer_sha256="not-a-digest"),
                    dict(self.repeat, extra="never-print-this"),
                    dict(self.repeat, installer_sha256=self.original["installer_sha256"], installer_bytes=1000)):
            self.receipts(second=row)
            self.assertEqual(rebuild.verify(*self.inputs)["result"], "FAIL")
        for field in self.repeat:
            with self.subTest(missing=field):
                self.receipts(second={k: v for k, v in self.repeat.items() if k != field})
                self.assertEqual(rebuild.verify(*self.inputs)["result"], "FAIL")

    def test_matching_fabricated_receipts_do_not_override_the_actual_zip(self):
        for field in ("desktop_sha256", "tree_digest", "portable_sha256", "unpacked_bytes", "python_sources",
                      "portable_bytes", "asar_members", "installer_bytes", "installer_sha256"):
            with self.subTest(field=field):
                fake = "d" * 64 if isinstance(self.original[field], str) else self.original[field] + 1
                wrong = {field: fake}
                self.receipts(dict(self.original, **wrong), dict(self.repeat, **wrong))
                self.assertEqual(rebuild.verify(*self.inputs)["result"], "FAIL")
        self.app[delivery.APP + "resources.bin"] = b"changed"
        self.files[self.portable] = portable_zip(self.app)
        self.publish_fixtures()
        current = {"portable_sha256": digest(self.files[self.portable]), "portable_bytes": len(self.files[self.portable])}
        self.receipts(dict(self.original, **current), dict(self.repeat, **current))
        self.assertEqual(rebuild.verify(*self.inputs)["check"], "portable-payload")

    def test_one_rebuilt_difference_is_not_an_installer_exception(self):
        for field in ("desktop_sha256", "portable_sha256", "tree_digest"):
            with self.subTest(field=field):
                self.receipts(second=dict(self.repeat, **{field: "d" * 64}))
                self.assertEqual(rebuild.verify(*self.inputs)["check"], "reported-payload")

    def test_checksum_and_commit_are_independently_enforced(self):
        (self.folder / delivery.SUMS).write_bytes(b"spoiled")
        self.assertEqual(rebuild.verify(*self.inputs)["check"], "delivery-inventory")
        self.files[delivery.BUILD] = self.files[delivery.BUILD].replace(b"a" * 40, b"b" * 40)
        self.publish_fixtures()
        self.assertEqual(rebuild.verify(*self.inputs)["result"], "FAIL")

    def test_cli_outputs_only_safe_json(self):
        valid = ["--package-report", str(self.release), "--rebuilt", str(self.rebuilt),
                 "--delivery", str(self.folder), "--rebuilt-manifest", str(self.manifest)]
        for args, code in [(valid, 0), ([], 1), (valid + ["--rebuilt", "never-print-this"], 1),
                           (valid + ["--never-print-this"], 1), (valid[:-1] + [str(self.root / "never-print-this")], 1)]:
            output, errors = StringIO(), StringIO()
            with redirect_stdout(output), redirect_stderr(errors):
                self.assertEqual(rebuild.main(args), code)
            self.assertEqual(errors.getvalue(), "")
            self.assertEqual(json.loads(output.getvalue())["result"], "FAIL" if code else "PASS")
            self.assertNotIn("never-print-this", output.getvalue())
            self.assertNotIn(self.root.name, output.getvalue())
