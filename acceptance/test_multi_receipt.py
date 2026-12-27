"""In-memory mutations of the two public receipts, without a desktop or agents."""
from copy import deepcopy
import json
from pathlib import Path
import unittest

from acceptance.multi_receipt import inspect_multi


_PUBLIC = Path(__file__).resolve().parents[1] / "docs" / "acceptance-results"
_REPORT = json.loads((_PUBLIC / "windows-delivery-multi.json").read_text(encoding="utf-8-sig"))
_PACKAGE = json.loads((_PUBLIC / "windows-delivery-package.json").read_text(encoding="utf-8-sig"))


class MultiReceiptTests(unittest.TestCase):
    def setUp(self):
        self.report, self.package = deepcopy((_REPORT, _PACKAGE))
        self.details = self.report["multi_project"]

    def rejected(self):
        with self.assertRaises(ValueError) as failure:
            inspect_multi(self.report, self.package)
        self.assertRegex(str(failure.exception), r"^multi_[a-z_]+$")

    def test_published_pair_is_accepted_without_modification(self):
        self.assertIsNone(inspect_multi(self.report, self.package))
        self.assertEqual((self.report, self.package), (_REPORT, _PACKAGE))

    def test_exact_fields_and_json_types(self):
        for name, row in (("trial", self.report), ("details", self.details), ("package", self.package)):
            for key, value in list(row.items()):
                with self.subTest(group=name, field=key):
                    del row[key]
                    self.rejected()
                    # Include substitutions that compare equal with loose numeric equality.
                    if type(value) is bool:
                        row[key] = int(value)
                    elif type(value) is int:
                        row[key] = float(value)
                    else:
                        row[key] = "private input!"
                    self.rejected()
                    row[key] = value
            row["unreviewed"] = "private input!"
            self.rejected()
            del row["unreviewed"]

    def test_checks_are_complete_ordered_and_independent(self):
        for sequence in (self.report["checks"], self.details["checks"], self.report["substitutions"]):
            for i in range(len(sequence)):
                with self.subTest(index=i, length=len(sequence)):
                    original = sequence.pop(i)
                    self.rejected()
                    sequence.insert(i, sequence[i - 1])
                    self.rejected()
                    sequence[i] = original
        # Changing both lists together must not validate a confirmation before cancellation.
        for sequence in (self.report["checks"], self.details["checks"]):
            i = sequence.index("json_import_cancel_preserved_destination")
            sequence[i], sequence[i + 1] = sequence[i + 1], sequence[i]
        self.rejected()

    def test_changed_observations_or_build(self):
        for row, keys in (
            (self.report, ("provider_launch_requested", "quit_count", "inventory_files", "inventory_checks")),
            (self.details, ("automated", "chinese_ui", "folder_picks", "json_saves", "json_opens",
                            "projects", "source_versions", "destination_versions", "reopened_projects",
                            "imported_events")),
            (self.package, ("files", "portable_members")),
        ):
            for key in keys:
                with self.subTest(field=key):
                    value = row[key]
                    row[key] = not value if type(value) is bool else value + 1
                    self.rejected()
                    row[key] = value
        for key in ("desktop_sha256", "tree_digest"):
            self.package[key] = "0" * 64
            self.rejected()
            self.package[key] = _PACKAGE[key]
        self.package["desktop_sha256"] = self.report["binary_sha256"] = "private input!"
        self.rejected()

    def test_invalid_durations_and_impossible_inventory(self):
        for key in ("paused_observation_ms", "archived_observation_ms"):
            for invalid in (0, -1, True, 2**53):
                self.details[key] = invalid
                self.rejected()
            self.details[key] = _REPORT["multi_project"][key]
        self.report["elapsed_ms"] = self.details["paused_observation_ms"] + self.details["archived_observation_ms"]
        self.rejected()
        self.report["elapsed_ms"] = _REPORT["elapsed_ms"]
        self.package["files"], self.report["inventory_files"], self.package["portable_members"] = 2048, 2049, 2050
        self.rejected()
