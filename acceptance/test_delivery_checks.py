"""Historical summaries and the separate, full Windows CI delivery contract."""
import ast
from copy import deepcopy
from hashlib import sha256
import io
import json
from pathlib import Path
import unittest

from acceptance import verify_delivery as delivery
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


class WindowsCIContract(unittest.TestCase):
    """Use inert in-memory data. Do not import or launch the application or the CI harness."""

    def test_expected_cases_follow_the_windows_harness(self):
        # Cross-check the trusted source without importing run.py or any scenario.
        # A new case in the standard suite must not slip past a stale verifier.
        tree = ast.parse(Path(__file__).with_name("run.py").read_text(encoding="utf-8"))
        suite = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "run_suite")
        common = next(n.value for n in ast.walk(suite) if isinstance(n, ast.Assign)
                      and isinstance(n.value, ast.List) and len(n.value.elts) > 1)
        additions = sorted((n for n in ast.walk(suite) if isinstance(n, ast.Call)
                            and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name)
                            and n.func.value.id == "cases"), key=lambda n: n.lineno)
        source_only = next(n for n in ast.walk(suite) if isinstance(n, ast.If)
                           and any(isinstance(a, ast.Attribute) and a.attr == "packaged_python"
                                   for a in ast.walk(n.test)))
        for mode, total in (("source-process", 29), ("packaged-interpreter", 24)):
            cases = [n.elts[0].value for n in common.elts]
            for call in additions:
                if mode == "packaged-interpreter" and call in ast.walk(source_only):
                    continue
                name = call.args[-1].elts[0].value
                if call.func.attr == "insert":
                    cases.insert(call.args[0].value, name)
                else:
                    self.assertEqual(call.func.attr, "append")
                    cases.append(name)
            self.assertEqual(len(set(cases)), total)
            self.assertEqual(delivery.CI_CASES[mode], tuple(cases))

    def test_each_report_rejects_incomplete_or_inconsistent_runs(self):
        content = delivery.fixtures(ci=True)
        build = delivery.document(content[delivery.BUILD])
        for name, mode in delivery.REPORTS.items():
            original = delivery.document(content[name])
            self.assertEqual(delivery.ci_report(original, mode, build), original["source_sha256"])

            def reject(**fields):
                with self.subTest(mode=mode, fields=list(fields)), self.assertRaises(delivery.Invalid):
                    delivery.ci_report(original | fields, mode, build)

            cases = original["cases"]
            for replacement in ([], [{"result": "PASS"}], cases[:-1], cases + [cases[0]],
                                [cases[1], *cases[1:]], [cases[1], cases[0], *cases[2:]]):
                reject(cases=replacement)
            for bad in ({"case": "arbitrary"}, {"result": "NOT_RUN"}, {"result": "SKIP"},
                        {"result": "FAIL"}, {"error_type": "TimeoutError"}, {"seconds": 0},
                        {"seconds": False}, {"seconds": float("inf")}, {"seconds": float("nan")}):
                reject(cases=[cases[0] | bad, *cases[1:]])
            for change in ({"cleanup_warning": None}, {"cleanup_observation": {}}, {"warnings": ["warning"]},
                           {"stderr_lines": 1}, {"stderr_lines": False}, {"result": "FAIL"}, {"no_faults": 0},
                           {"frozen_source": False}, {"host": original["host"] | {"os": "Linux"}},
                           {"sources_unchanged_on_disk": 1}, {"source_sha256": None},
                           {"network_scope": "unknown"}, {"git_fixture": "unavailable"},
                           {"crash_storage_files": 0}, {"storage_scan": {}},
                           {"finished_utc": original["started_utc"]}, {"finished_utc": "2026-01-01T00:00:01+00:00"}):
                reject(**change)

    def test_windows_fingerprint_matches_raw_bytes_and_path_part_order(self):
        # Windows compares path components case-insensitively. Sorting POSIX
        # strings would put B.py before a, and a.py before the a/ subdirectory.
        ordered = (("a/child.py", b"one\r\n"), ("a.py", b"two\n"), ("B.py", b"three"))
        expected = sha256()
        for name, body in ordered:
            expected.update(name.encode() + b"\0" + sha256(body).digest())
        hashes = {"blackbox/" + name: sha256(body).hexdigest() for name, body in reversed(ordered)}
        self.assertEqual(delivery.fingerprint(hashes), expected.hexdigest())

    def test_correct_checksums_cannot_hide_stale_reports_or_different_python(self):
        def inspect(fault):
            files = {k: io.BytesIO(v) for k, v in delivery.fixtures(ci=True, fault=fault).items()}
            delivery.checksums(files, None)
            build = delivery.metadata(files, delivery.VERSION, None)
            _, portable, source, _ = delivery.layout(delivery.VERSION)
            code, _ = delivery.source_files(files[source], delivery.VERSION, build)
            delivery.portable_files(files[portable], code, exact=True)

        inspect("")
        for fault in ("ci-mismatch", "ci-stale", "ci-crlf", "backend"):
            with self.subTest(fault=fault), self.assertRaises(delivery.Invalid):
                inspect(fault)
