"""Pure checks for the optional live exercise. No CLI, provider or file access."""
import ast
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from acceptance import live_mixed as mixed
from blackbox import continuity


class LeadPolicyTests(unittest.TestCase):
    def test_failed_route_preflight_cannot_dispatch_lead(self):
        with (patch.object(mixed, "guarded", side_effect=mixed.Incomplete("offline")),
              patch.object(mixed.live_handoff, "prepare") as launch):
            with self.assertRaisesRegex(mixed.Incomplete, "offline"):
                mixed.prepare_lead(None, None, None, {}, None, None)
            launch.assert_not_called()

    def test_approval_cannot_change_scenarios(self):
        for scenario, flag in ((mixed.LEAD_SCENARIO, False), (mixed.SCENARIO, True)):
            data = json.dumps({"scenario": scenario}).encode()
            with (patch.object(mixed, "local_folder"), patch.object(mixed, "read_regular", return_value=(data, None)),
                  patch.object(mixed.sqlite3, "connect") as connect):
                with self.assertRaisesRegex(mixed.Incomplete, "unrecognized_approval"):
                    mixed.open_existing(Path("fixture"), "f" * 64, codex_lead=flag)
                connect.assert_not_called()

    def test_exact_lead_content(self):
        units = b'SECONDS_PER_MINUTE = 60\nMINUTES_PER_HOUR = 60\n'
        self.assertTrue(mixed.valid_units(b'"""Units."""\n' + units))
        for changed in (units + b'pass', units + units, units.replace(b'60', b'60.0'),
                        units.replace(b'60', b'59'), b'import sys\n' + units):
            self.assertFalse(mixed.valid_units(changed))

    def test_both_names_must_be_loaded(self):
        names = 'from units import SECONDS_PER_MINUTE, MINUTES_PER_HOUR as hours\n'
        self.assertFalse(mixed.uses_units(ast.parse(names)))
        self.assertFalse(mixed.uses_units(ast.parse(names + 'x = hours')))
        self.assertTrue(mixed.uses_units(ast.parse(names + 'x = SECONDS_PER_MINUTE * hours')))
        self.assertTrue(mixed.uses_units(ast.parse(
            'import units as u\nx = u.SECONDS_PER_MINUTE * u.MINUTES_PER_HOUR')))

    def test_only_scoped_codex_request_excerpt_is_forwarded(self):
        project = {"name": "duration", "agent": "codex", "goal": mixed.REQUEST,
                   "next_steps": "Keep units.py unchanged. Include journal_0123456789."}
        events = [
            {"kind": "request", "source": "codex:10",
             "text": "You are the first author of a small Python duration library. Write units.py ONLY."},
            {"kind": "command", "source": "codex:11", "text": "unrelated-command"},
        ]
        packet = continuity.build_packet(project, events, [], [], "antigravity")
        text = mixed.lead_brief(packet)
        self.assertIn("codex:10", text)
        self.assertIn("journal_0123456789", text)
        self.assertNotIn("unrelated-command", text)
        self.assertNotIn("ONLY", text)
        self.assertEqual(len(packet["events"]), 2)
        packet["events"][0]["source"] = "manual"
        with self.assertRaises(mixed.Incomplete):
            mixed.lead_brief(packet)
