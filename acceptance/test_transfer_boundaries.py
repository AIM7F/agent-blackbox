"""Offline transfer tests using only synthetic strings and a disposable vault."""

import json
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory
import unittest

from blackbox.continuity import build_packet, dump_packet, load_packet, render_packet
from blackbox.privacy import contains_secret, redact
from blackbox.vault import Vault
from blackbox.vault_paths import Excluded, validate_content


REFERENCES = (
    "const token = process.env.GITHUB_TOKEN;",
    'client = OpenAI(api_key=os.environ["OPENAI_API_KEY"])',
    'client = OpenAI(api_key=os.environ.get("OPENAI_API_KEY"))',
    'ctx = dict(api_key=os.environ["OPENAI_API_KEY"], other=42)',
)


def private_inputs(marker):
    return {
        "named.json": json.dumps({"name": "OPENAI_API_KEY", "value": marker}),
        "fallback.js": 'const token = process.env["KEY"] || "' + marker + '";',
        "fallback.py": 'api_key = get_key() or "' + marker + '"',
        "fullwidth.txt": "API_KEY：" + marker,
        "localized.txt": "密码：" + marker,
        "localized-key.txt": "密钥：" + marker,
    }


CONTROLS = {
    "display.json": json.dumps({"name": "DISPLAY_THEME", "value": "Readable"}),
    "options.js": 'const theme = process.env["THEME"] || "Readable";',
    "options.py": 'mode = get_mode() or "Readable"',
    "label.txt": "界面：Readable",
}


def wire_note(text):
    # Compose a 1.0 input without running the current writer on its event text.
    packet = build_packet({"goal": "Check the parser."}, [{"kind": "note", "text": "Short note."}], [], [])
    packet["events"][0]["text"] = text
    return json.dumps(packet, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


class TransferBoundaryTests(unittest.TestCase):
    def test_snapshot_distinguishes_private_config_from_normal_settings(self):
        with TemporaryDirectory(dir=Path(__file__).resolve().parent) as tmp:
            base = Path(tmp)
            source = base / "sample"
            source.mkdir()
            for name, text in {**private_inputs(secrets.token_hex(18)), **CONTROLS}.items():
                (source / name).write_bytes(text.encode("utf-8"))
            vault = Vault(source, base / "library")
            snapshot = vault.capture("manual", force=True)
            recorded = vault.manifest(snapshot["id"])
            self.assertEqual(set(recorded), set(CONTROLS))
            for name, content_id in recorded.items():
                self.assertTrue(vault.content(content_id) == CONTROLS[name].encode("utf-8"))

    def test_plain_settings_survive_two_transfers(self):
        for name, text in CONTROLS.items():
            with self.subTest(case=name):
                self.assertFalse(contains_secret(text))
                original = load_packet(wire_note(text))
                brief = render_packet(original, "zh")
                self.assertTrue("Readable" in brief)
                imported = {"source": "import", "kind": "note", "text": redact(brief)}
                again = build_packet({}, [imported], [], [])
                self.assertTrue("Readable" in dump_packet(again) and "Readable" in render_packet(again, "en"))

    def test_private_values_do_not_escape_in_events_exports_or_relay(self):
        marker = secrets.token_hex(18)
        for name, text in private_inputs(marker).items():
            cleaned = redact(text)
            outgoing = build_packet({}, [{"kind": "note", "text": cleaned}], [], [])
            brief = render_packet(outgoing, "en")
            imported = {"source": "import", "kind": "note", "text": redact(brief)}
            forwarded = build_packet({}, [imported], [], [])
            with self.subTest(case=name, stage="reader"):
                with self.assertRaises(ValueError):
                    load_packet(wire_note(text))
            for stage, actual in (("event", cleaned), ("json", dump_packet(outgoing)), ("text", brief),
                                  ("next-json", dump_packet(forwarded)), ("next-text", render_packet(forwarded))):
                with self.subTest(case=name, stage=stage):
                    self.assertFalse(marker in actual, "a synthetic private value remained")

    def test_symbolic_source_and_existing_packet_survive_validation(self):
        for index, text in enumerate(REFERENCES):
            with self.subTest(case=index, stage="source"):
                try:
                    validate_content("sample.txt", text.encode())
                except Excluded:
                    self.fail("symbolic reference excluded from source")
            with self.subTest(case=index, stage="old-wire"):
                incoming = wire_note(text)
                try:
                    self.assertTrue(dump_packet(load_packet(incoming)) == incoming)
                except ValueError:
                    self.fail("symbolic reference rejected by packet reader")

    def test_both_languages_keep_the_short_note_and_its_unverified_origin(self):
        for index, source in enumerate(REFERENCES):
            for language in ("zh", "en"):
                with self.subTest(case=index, language=language):
                    marker = secrets.token_hex(12)
                    message = marker + " " + source
                    first = build_packet({"goal": "Check the parser."}, [{"kind": "note", "text": message}], [], [])
                    self.assertTrue(marker in dump_packet(first), "initial JSON lost the note")
                    brief = render_packet(first, language)
                    self.assertTrue(marker in brief, "quoted summary lost the note")
                    self.assertFalse(contains_secret(brief), "text export would reject the summary")
                    self.assertLess(len(brief), 800)
                    note = {"kind": "note", "source": "import", "text": redact(brief)}
                    again = build_packet({}, [note], [], [])
                    self.assertIsNone(again["project"]["goal"])
                    self.assertEqual(again["events"][0]["source"], "import")
                    self.assertTrue(marker in dump_packet(again), "next JSON lost the imported note")
                    self.assertTrue(marker in render_packet(again, language), "next summary lost the imported note")

    def test_literals_fallbacks_and_query_values_stay_private_even_when_quoted(self):
        marker = secrets.token_hex(18)
        for index, text in enumerate((
            'client(api_key=os.environ.get("KEY", "' + marker + '"))',
            'const token = process.env.KEY || "' + marker + '";',
            'token = process.env.KEY + "' + marker + '"',
            "token = " + marker + ";",
            "?token=process.env.API_" + marker + "&page=1",
            "API_KEY" + "=&" + marker,
        )):
            for level in range(3):
                with self.subTest(case=index, quote_level=level):
                    self.assertFalse(marker in redact(text), "credential survived redaction")
                    with self.assertRaises(Excluded):
                        validate_content("example.txt", text.encode())
                    with self.assertRaises(ValueError):
                        load_packet(wire_note(text))
                    packet = build_packet({}, [{"kind": "note", "text": text}], [], [])
                    self.assertFalse(marker in dump_packet(packet))
                    self.assertFalse(marker in render_packet(packet))
                text = json.dumps(text)
