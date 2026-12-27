"""Mutation tests of copies of the eight published, sanitized delivery summaries."""
from copy import deepcopy
import json
from pathlib import Path
import unittest

from acceptance.delivery_checks import inspect_backend


class DeliveryChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(__file__).resolve().parents[1] / "docs" / "acceptance-results"
        cls.records = {
            key: json.loads((root / f"windows-delivery-{key}.json").read_text(encoding="utf-8"))
            for key in ("package", "rebuild", "guest", "application-restart", "source", "packed", "rapid", "spaced")
        }

    def reject(self, field, replacement):
        with self.subTest(field=field, replacement=replacement):
            row = changed = deepcopy(self.records)
            *keys, last = field.split(".")
            for key in keys:
                row = row[int(key) if key.isdigit() else key]
            row[last] = replacement
            with self.assertRaises(ValueError):
                inspect_backend(changed)

    def test_read_only_and_requires_each_summary(self):
        records = deepcopy(self.records)
        self.assertIsNone(inspect_backend(records))
        self.assertEqual(records, self.records)
        for key in records:
            with self.assertRaises(ValueError):
                inspect_backend({k: v for k, v in records.items() if k != key})
            self.reject(f"{key}.result", "FAIL")

    def test_package_and_guest_bindings(self):
        for key in ("tree_digest", "desktop_sha256", "portable_sha256"):
            self.reject(f"rebuild.{key}", "c" * 64)
            self.reject(f"guest.payload.{key}", "c" * 64)
        self.reject("guest.payload.installer_sha256", self.records["rebuild"]["installer_sha256"])
        self.reject("guest.payload.phases", ["installed", "installed"])
        self.reject("guest.payload.fresh_library_launch_policy", 1)
        self.reject("rebuild.source", "git-index")
        self.reject("rebuild.service_smoke", "failed")
        self.reject("package.portable_members", 153.0)
        self.reject("guest.strict_gui_result", "PASS")
        self.reject("guest.history_versions.reopen", 1)
        self.reject("guest.unit_counts.successful", 315)
        self.reject("guest.unit_counts.skip_count", False)
        self.reject("guest.git_fixture.calls.commit", True)
        self.reject("guest.git_fixture.manifest", "0" * 64)
        self.reject("guest.portable_diagnostics.marker_policy_accepts", False)

    def test_no_missing_checks_or_relaunch_overclaim(self):
        for key in ("guest", "application-restart"):
            checks = self.records[key]["checks"]
            for name in checks:
                self.reject(f"{key}.checks.{name}", 1)
            self.reject(f"{key}.checks", dict(list(checks.items())[1:]))
        self.reject("application-restart.counts.versions", [2, 4, 4])
        self.reject("application-restart.counts.forced_exits", True)
        self.reject("application-restart.desktop_sha256", self.records["package"]["desktop_sha256"])
        self.reject("application-restart.evidence_sha256", self.records["guest"]["evidence_sha256"])

    def test_service_modes_and_write_counts(self):
        for key in ("source", "packed", "rapid", "spaced"):
            self.reject(f"{key}.source_sha256", "a" * 64)
        for key in ("source", "packed"):
            self.reject(f"{key}.cases.0.case", self.records[key]["cases"][1]["case"])
            self.reject(f"{key}.cases.20.result", "SKIP")
            self.reject(f"{key}.cases.1.seconds", True)
            self.reject(f"{key}.cases.1.seconds", float("nan"))
            self.reject(f"{key}.sources_unchanged_on_disk", 1)
            self.reject(f"{key}.rescue.missing.saved_preview_with_replacement", None)
        self.reject("packed.mode", "source-process")
        self.reject("rapid.snapshots", 59)
        self.reject("rapid.identical_stamp_pairs", 47)
        self.reject("spaced.wrong_bytes", False)
        self.reject("spaced.rounds", True)
        self.reject("spaced.elapsed_ms", 15999)
