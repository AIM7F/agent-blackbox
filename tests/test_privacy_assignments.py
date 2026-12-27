"""Synthetic regressions for punctuation in unquoted credentials."""
import json
import unittest

from blackbox.continuity import build_packet, dump_packet, load_packet, render_packet
from blackbox.privacy import REDACTED, contains_secret, redact


class AssignmentPrivacyTests(unittest.TestCase):
    def test_punctuation_is_not_a_password_boundary(self):
        for label in ("DB_PASSWORD", "token", "密码", "API_KEY"):
            for punctuation in "&;,<>]}":
                for prefix in ("", "part", REDACTED):
                    with self.subTest(label=label, punctuation=punctuation, prefix=prefix):
                        start = label + "="
                        source = start + prefix + punctuation + "SyntheticOnly end"
                        safe = redact(source)
                        self.assertTrue(contains_secret(source))
                        self.assertEqual(safe, start + REDACTED + " end")
                        self.assertFalse(contains_secret(safe))
        # '&name=' only establishes a new parameter in a query.
        for suffix in ("&mode=hidden", "x&mode=hidden", ",user=hidden", ";user=hidden"):
            self.assertEqual(redact("password" + "=" + suffix), "password=" + REDACTED)

    def test_preserve_unrelated_query_parameters(self):
        for field in ("access_token", "password", "key"):
            for prefix in ("?", "?page=2&"):
                for part in ("&SyntheticOnly", "a&SyntheticOnly", ";SyntheticOnly", "a;SyntheticOnly",
                             "<SyntheticOnly>", "a,SyntheticOnly", "a]SyntheticOnly"):
                    start = "https://example.invalid/" + prefix + field + "="
                    end = "&limit=10&names[]=abc#frag"
                    safe = redact(start + part + end)
                    self.assertEqual(safe, start + REDACTED + end)
                    self.assertFalse(contains_secret(safe))
        raw = "?token=x&sort=asc&password=y&page=1"
        self.assertEqual(redact(raw), f"?token={REDACTED}&sort=asc&password={REDACTED}&page=1")
        for ordinary in ("?key=&limit=2", "?page=2&sort=a", "key=normal", "primary_key=normal",
                         "password = os.environ['EXAMPLE']", 'password = os.environ.get("EXAMPLE")',
                         "password" + " = process.env.PASSWORD"):
            self.assertEqual(redact(ordinary), ordinary)

    def test_reference_syntax_can_be_saved_without_reading_any_environment(self):
        for snippet in (
            "const token = process.env.GITHUB_TOKEN;",
            'client = OpenAI(api_key=os.environ["OPENAI_API_KEY"])',
            'client = OpenAI(api_key=os.environ.get("OPENAI_API_KEY"))',
            "ctx = dict(api_key=os.environ['OPENAI_API_KEY'], other=42)",
            "cfg = [dict(password=os.getenv('EXAMPLE'))]",
            "headers = {token: process.env.FIRST_TOKEN};",
        ):
            with self.subTest(snippet=snippet):
                self.assertEqual(redact(snippet), snippet)
                self.assertFalse(contains_secret(snippet))

    def test_only_the_whole_reference_can_bypass_redaction(self):
        marker = "SyntheticOnly"
        for raw in (
            'os.environ["EXAMPLE"]' + ")+ " + marker,
            'os.environ["EXAMPLE"]' + ";" + marker,
            'os.environ.get("EXAMPLE", "' + marker + '")',
            "os.getenv('EXAMPLE','" + marker + "')",
            'os.environ["EXAMPLE"] or "' + marker + '"',
            'process.env.EXAMPLE + "' + marker + '"',
            'process.env.EXAMPLE?? "' + marker + '"',
            "process.env.EXAMPLE \n || '" + marker + "'",
            "process.env.EXAMPLE," + marker,
            "process.env.EXAMPLE;" + marker,
        ):
            with self.subTest(raw=raw):
                before = "token" + " = " + raw
                self.assertTrue(contains_secret(before))
                self.assertNotIn(marker, redact(before))
                self.assertEqual(redact(redact(before)), redact(before))
        for text in (
            "token" + '="process.env.EXAMPLE;"',
            "https://example.invalid/?token" + "=process.env.EXAMPLE;",
            "tool --password process.env.EXAMPLE",
        ):
            self.assertTrue(contains_secret(text))
            self.assertNotIn("EXAMPLE", redact(text))

    def test_json_neighbors_and_rendered_quotes_survive_refiltering(self):
        raw = json.dumps({"password": "&SyntheticOnly", "visible": "ok", "token": "x;SyntheticOnly"},
                         separators=(",", ":"))
        safe = redact(raw)
        self.assertNotIn("SyntheticOnly", safe)
        self.assertIn('"visible":"ok"', safe)
        self.assertEqual(redact(safe), safe)
        self.assertFalse(contains_secret('Note · "password=' + REDACTED + '"'))
        self.assertFalse(contains_secret(json.dumps({"token": None})))
        for delimiter in (";", ",", "&"):
            tail = delimiter + "mode=normal"
            safe = redact("password" + "='SyntheticOnly'" + tail)
            self.assertNotIn("SyntheticOnly", safe)
            self.assertTrue(safe.endswith(tail))
            self.assertEqual(redact(safe), safe)

    def test_unredacted_handoff_rejected_and_sanitized_packet_round_trips(self):
        for value in ("&SyntheticOnly", "x;SyntheticOnly"):
            unsafe = "Keep the console. DB_PASSWORD" + "=" + value
            project = {"id": "fixture", "name": "Example", "notes": unsafe}
            packet = build_packet(project, [{"kind": "note", "text": redact(unsafe)}], [], [])
            for text in (dump_packet(packet), render_packet(packet, "zh"), render_packet(packet, "en")):
                self.assertNotIn("SyntheticOnly", text)
                self.assertIn("Keep the console.", text)
                self.assertFalse(contains_secret(text))
            self.assertEqual(load_packet(dump_packet(packet)), packet)
            packet["project"]["notes"] = unsafe
            with self.assertRaises(ValueError):
                load_packet(json.dumps(packet))
            with self.assertRaises(ValueError):
                dump_packet(packet)
