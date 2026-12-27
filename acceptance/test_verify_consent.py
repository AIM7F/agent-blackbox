"""Exercise the consent verifier against public receipts and in-memory changes only."""
from copy import deepcopy
import unittest

from acceptance import verify_consent as check


def read_public(name):
    return check.prior.verify_soak.read(check.prior.FOLDER / ("windows-" + name + ".json"))


class ConsentEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base, cls.digests = check.read_records(base_only=True)

    def test_base_scope_and_negative_controls_are_read_only(self):
        rows = deepcopy(self.base)
        self.assertEqual(len(rows), 14)
        self.assertEqual(len(check.UI), 7)
        self.assertEqual(sum(len(rows[k]["checks"]) for k in check.UI), 89)
        self.assertEqual(sum(v["methods"] for v in rows["boundaries"]["checks"].values()), 22)
        self.assertIsNone(check.inspect_base(rows, self.digests))
        self.assertGreaterEqual(check.reject_changes(rows, self.digests, base_only=True), 70)
        self.assertEqual(rows, self.base)
        with self.assertRaises(ValueError):
            check.verify(rows, self.digests)

    def test_coordinated_substitutions_do_not_create_a_new_baseline(self):
        for group in (("source", "packed", "rapid", "spaced", "boundaries"), check.UI):
            rows = deepcopy(self.base)
            for key in group:
                if key in check.UI:
                    rows[key]["ui_sha256"]["index.html"] = "d"*64
                else:
                    rows[key]["source_sha256"] = check.patch.SOURCE
            with self.assertRaises(ValueError):
                check.inspect_base(rows, self.digests)
        for key in ("package", "source", "packed", "ui-requirements", "ui-states"):
            old, digest = read_public("patch-" + key)
            with self.subTest(key=key), self.assertRaises(ValueError):
                check.inspect_base({**self.base, key: old}, {**self.digests, key: digest})

    def test_source_write_trials_are_not_packaged_trials(self):
        for key, rounds in (("rapid", 12), ("spaced", 1)):
            row = self.base[key]
            self.assertEqual(row["mode"], "source-process")
            self.assertEqual(row["snapshots"], 5 * rounds)
            for field, bad in (("mode", "packaged-interpreter"), ("writes", 5.0*rounds),
                               ("missing", False), ("wrong_bytes", 1), ("stable_polls", True)):
                with self.subTest(key=key, field=field), self.assertRaises(ValueError):
                    check.inspect_writes({**row, field: bad}, rounds=rounds)

    def test_upgrade_origins_match_the_two_distinct_archives(self):
        for origin in ("audit", "patch"):
            package, _ = read_public(origin + "-package")
            service, _ = read_public(origin + "-packed")
            expected = (package["version"], package["portable_sha256"], service["source_sha256"])
            self.assertEqual(check.PREVIOUS[origin], expected)
        historical, _ = read_public("audit-upgrade")
        for origin in check.PREVIOUS:
            with self.assertRaises(ValueError):
                check.inspect_upgrade(historical, origin)

    def test_earlier_patch_still_matches_its_independent_pins(self):
        rows, hashes = check.patch.read_records()
        report = check.patch.verify(rows, hashes)
        self.assertEqual((report["version"], report["receipts"], report["guest_tests"]), ("0.1.1", 15, 340))
        self.assertEqual(report["renderer_checks"], 76)
        self.assertEqual(check.patch.reject_changes(rows, hashes), 66)


class FinalConsentEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows, cls.digests = check.read_records()

    def test_pinned_verdict_and_structural_controls_are_read_only(self):
        rows, digests = deepcopy(self.rows), self.digests.copy()
        report = check.verify(rows, digests)
        self.assertEqual((report["version"], report["result"], report["receipts"]), ("0.1.2", "PASS", 21))
        self.assertIsNone(report["current_python_matches"])
        self.assertEqual(report["service_checks"], {"source": 21, "packed": 21})
        self.assertEqual(report["guest_tests"], 349)
        self.assertEqual(report["headless_relaunch_versions"], [2, 3, 4])
        self.assertEqual(report["automated_first_use_actions"], 3)
        self.assertEqual(report["automated_projects_reopened"], 2)
        self.assertEqual((report["renderer_suites"], report["renderer_checks"]), (7, 89))
        self.assertEqual(report["boundary_methods"], {"account": 8, "queue": 8, "transfer": 6})
        self.assertEqual(report["source_write_snapshots"], {"rapid": 60, "spaced": 5})
        self.assertEqual(report["synthetic_upgrade_origins"], ["0.1.0", "0.1.1"])
        self.assertEqual(report["excluded_attempts"], list(check.EXCLUDED))
        self.assertGreaterEqual(check.reject_changes(rows, digests), 104)
        self.assertEqual((rows, digests), (self.rows, self.digests))

    def test_excluded_attempts_cannot_supplement_or_replace_the_selected_guest(self):
        self.assertEqual(set(check.EXCLUDED),
                         {"guest-incomplete", "guest-timeout", "guest-failures", "guest-precheck", "guest-repeat"})
        self.assertFalse(set(self.rows).intersection(check.EXCLUDED))
        for key in check.EXCLUDED:
            row, digest = read_public("consent-" + key)
            self.assertIn(row["result"], {"FAIL", "INCOMPLETE"})
            self.assertIn(row["unit"]["result"], {"FAIL", "INCOMPLETE"})
            for target in (key, "guest"):
                with self.subTest(key=key, target=target), self.assertRaises(check.prior.INVALID):
                    check.inspect({**self.rows, target: row}, {**self.digests, target: digest})

    def test_failed_repeat_on_the_same_package_is_a_separate_attempt(self):
        repeat, _ = read_public("consent-guest-repeat")
        selected = self.rows["guest"]
        self.assertEqual(repeat["artifacts"]["setup.exe"], selected["payload"]["installer_sha256"])
        self.assertEqual(repeat["artifacts"]["portable.zip"], selected["payload"]["portable_sha256"])
        self.assertNotEqual(repeat["receipt_sha256"], selected["evidence_sha256"])
        self.assertEqual((repeat["stage"], repeat["core"], repeat["result"]), ("finished", "PASS", "FAIL"))
        self.assertEqual(repeat["unit"], dict(planned=349, tests_run=349, passed=348, errors=1,
                                              failures=0, skips=0, result="FAIL"))
        self.assertEqual([e["type"] for e in repeat["errors"]], ["TimeoutExpired"])
        # The success envelope alone must not turn the repeat's counts into a pass.
        guest = deepcopy(selected)
        guest["unit_counts"].update(successful=repeat["unit"]["passed"], error_count=repeat["unit"]["errors"])
        with self.assertRaises(ValueError):
            check.inspect({**self.rows, "guest": guest}, self.digests)

    def test_digests_and_contents_are_pinned_independently(self):
        for key in check.FIXED:
            with self.subTest(key=key), self.assertRaises(ValueError):
                check.verify(self.rows, {**self.digests, key: "8"*64})
        for key in ("guest", "application-restart"):
            rows = deepcopy(self.rows)
            rows[key]["evidence_sha256"] = "9"*64
            with self.subTest(key=key), self.assertRaises(ValueError):
                check.verify(rows, self.digests)
        with self.assertRaises(ValueError):
            check.verify(self.rows, self.digests, match_source=0)

    def test_cross_release_substitutions_and_swapped_origins_are_rejected(self):
        for key in ("guest", "first-use", "first-use-review", "multi", "application-restart"):
            old, digest = read_public("patch-" + key)
            with self.subTest(key=key), self.assertRaises(ValueError):
                check.verify({**self.rows, key: old}, {**self.digests, key: digest})
        left, right = "upgrade-audit", "upgrade-patch"
        for data in (self.rows, self.digests):
            self.assertNotEqual(data[left], data[right])
        with self.assertRaises(ValueError):
            check.inspect({**self.rows, left: self.rows[right], right: self.rows[left]},
                          {**self.digests, left: self.digests[right], right: self.digests[left]})


if __name__ == "__main__":
    unittest.main()
