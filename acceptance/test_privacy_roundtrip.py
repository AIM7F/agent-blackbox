"""Synthetic controls for the local privacy acceptance run."""
from pathlib import Path
import secrets
import sqlite3
from tempfile import TemporaryDirectory
import unittest
import zlib

from . import privacy_roundtrip as audit


class PrivacyRoundtripTests(unittest.TestCase):
    def test_offline_service_and_exports(self):
        report = audit.verify()
        self.assertEqual(report["result"], "PASS", report["check"])
        self.assertEqual(report["adapters"], ["codex", "claude", "gemini"])
        self.assertEqual((report["imports"], report["exports"]), (3, 12))
        self.assertGreaterEqual(report["formats"], 12)
        self.assertGreaterEqual(report["storage"]["decompressed_blocks"], 4)

    def test_filtered_header_followed_by_another_record_preserves_the_goal(self):
        from blackbox.continuity import build_packet, render_packet

        control = secrets.token_hex(12)
        for header in ("ordinary", "Authorization", "Cookie"):
            for language in ("zh", "en"):
                with self.subTest(header=header, language=language):
                    records = [{"kind": "request", "text": header + ": [REDACTED]"},
                               {"kind": "request", "text": "Next"}]
                    brief = render_packet(build_packet({"goal": control}, records, [], []), language)
                    self.assertLess(len(brief), 800)
                    self.assertTrue(control in brief)
                    note = {"kind": "note", "source": "import", "text": brief}
                    out = build_packet({}, [note], [], [])
                    self.assertTrue(control in out["events"][0]["text"])
                    self.assertIsNone(out["project"]["goal"])

    def test_synthetic_markers_are_present_in_each_input(self):
        markers, inputs = audit.cases()
        self.assertEqual(len(set(markers)), len(inputs))
        self.assertTrue(all(m in text for m, text in zip(markers, inputs)))
        self.assertTrue(set(markers).isdisjoint(audit.cases()[0]))

    def test_independent_scanner_detects_utf16_log_and_compressed_canary(self):
        markers, _ = audit.cases()
        with TemporaryDirectory(dir=audit.HERE) as folder:
            base = Path(folder)
            log = base / "synthetic.log"
            log.write_text(markers[0], encoding="utf-16")
            with self.assertRaises(AssertionError):
                audit.inspect_storage(base, markers, raw_only=True)
            log.unlink()
            db = sqlite3.connect(base / "synthetic.db")
            try:
                db.execute("CREATE TABLE blocks (content BLOB)")
                db.execute("INSERT INTO blocks VALUES (?)", (zlib.compress(markers[1].encode()),))
                db.commit()
            finally:
                db.close()
            self.assertFalse(markers[1].encode() in (base / "synthetic.db").read_bytes())
            with self.assertRaisesRegex(AssertionError, "credential sentinel"):
                audit.inspect_storage(base, markers)
