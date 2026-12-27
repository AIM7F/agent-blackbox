"""Synthetic 0.1.4 receipt mutations. No VM, binary, network, Git or on-disk fixture."""
from contextlib import redirect_stdout
from copy import deepcopy
from io import BytesIO, StringIO
import json
from pathlib import Path
import unittest
from unittest.mock import patch
from zipfile import ZipFile, ZipInfo

from acceptance import verify_move_pair as move
from acceptance.test_delivery_guest import digest, encode, manifest
from acceptance.test_guest_repeats import trial


def bundle(entries, day, link=False):
    stream = BytesIO()
    with ZipFile(stream, "w") as z:
        for name, body in entries.items():
            entry = ZipInfo(name, (2025, 1, day, 0, 0, 0))
            entry.create_system = 0
            entry.external_attr = (0o120777 if link and name == "LICENSE" else 0o600) << 16
            z.writestr(entry, body)
    return stream.getvalue()


class MovePair(unittest.TestCase):
    def setUp(self):
        self.path = Path("private/package.json")
        self.runs = [(Path(f"private/{day}/report.json"), Path(f"private/{day}/input/unit.zip"))
                     for day in (1, 2)]
        package = dict(version="0.1.4", source="git-index", result="PASS", service_smoke="passed",
                       files=151, portable_members=153, asar_members=10, python_sources=32,
                       installer_bytes=70 << 20, portable_bytes=80 << 20, unpacked_bytes=250 << 20,
                       installer_sha256=move.INSTALLER, portable_sha256=move.PORTABLE,
                       tree_digest=digest(b"fixture-tree"), desktop_sha256=digest(b"fixture-app"))
        self.files = {self.path: encode(package)}
        stage = move.stage
        source = {n: n.encode() for n in stage.WINDOWS_FIXTURES | stage.BACKEND | stage.POSIX_ONLY}
        source["package.json"] = encode({"version": "0.1.4"})
        source["package-lock.json"] = encode({"version": "0.1.4", "packages": {"": {"version": "0.1.4"}}})
        source["blackbox/__init__.py"] = b'__version__ = "0.1.4"\n'
        helpers = {n: n.encode() for n in move.audit.HELPERS}
        self.files.update({move.ROOT / n: raw for n, raw in source.items()})
        self.files.update({move.ROOT / "acceptance" / n: raw for n, raw in helpers.items()})
        git = {n: n.encode() for n in stage.GIT_FILES}
        self.entries = {n: source[n] for n in sorted(stage.WINDOWS_FIXTURES)}
        self.entries["backend.json"] = encode({n: digest(source[n]) for n in stage.BACKEND})
        self.entries.update({"tools/" + n: raw for n, raw in git.items()})

        # Substitute only synthetic input pins. Keep all receipt, source and ZIP checks active.
        real_manifest = move.previous.manifest
        inert = {n: digest(raw) for n, raw in git.items()}
        def manifest_for_test(rows):
            return move.guest.GIT_MANIFEST if rows == inert else real_manifest(rows)

        def read(path, ext, limit):
            self.assertEqual(path.suffix, ext)
            self.assertLessEqual(len(self.files[path]), limit)
            return self.files[path]

        self.enterContext(patch.multiple(move.previous, read_file=read, manifest=manifest_for_test))
        self.enterContext(patch.object(move.guest, "WINDOWS_HELPER", digest(helpers["guest_tests.py"])))
        self.enterContext(patch.multiple(move, PACKAGE_SHA=digest(self.files[self.path]),
                                         UNIT_CONTENTS=manifest(self.entries), HELPER_CONTENTS=manifest(helpers)))
        diagnostics = dict.fromkeys(stage.PORTABLE_FIELDS, True)
        diagnostics.update(directory_owner_alias=False, marker_owner_alias=False, marker_dacl_protected=False)
        summary = dict(git_fixture=dict(manifest=move.guest.GIT_MANIFEST, calls=dict(move.guest.GIT_CALLS),
                                        modified=True, staged=True, unchanged=True),
                       portable_diagnostics=diagnostics,
                       unit_counts=dict(planned=443, tests_run=443, successful=443,
                                        failure_count=0, error_count=0, skip_count=0))
        for day, (report, unit) in enumerate(self.runs, 1):
            proof, _, _ = trial(package, summary, day)
            self.files[unit] = bundle(self.entries, day)
            proof["artifacts"].update({n: digest(raw) for n, raw in helpers.items()})
            proof["artifacts"].update({"runtime": move.archive.RUNTIME, "unit.zip": digest(self.files[unit])})
            proof["offline_service"]["network_verification"] = "external_vm_configuration_required"
            proof["unit_summary"].update(passed=443, planned=443, tests_run=443)
            proof["unit_suite"].update(unit_sha256=digest(self.files[unit]),
                                       modules=move.guest.WINDOWS_CASES.copy(),
                                       windows_suite=deepcopy(move.guest.WINDOWS_SUITE))
            for row in proof["payload"].values():
                row["uninstaller_sha256"] = move.UNINSTALLER
            self.files[report] = encode(proof)
        self.report, self.unit = self.runs[1]
        self.proof = json.loads(self.files[self.report])

    def verify(self):
        return move.verify(self.path, self.runs)

    def test_two_disjoint_runs_same_contents(self):
        self.assertNotEqual(self.files[self.unit], self.files[self.runs[0][1]])
        result = self.verify()
        self.assertEqual((result["result"], result["version"]), ("PASS", "0.1.4"))
        self.assertEqual((result["windows_modules"], result["unit_entries"]), (26, 61))
        self.assertEqual(result["unit_content_sha256"], manifest(self.entries))
        for record in result["runs"]:
            self.assertEqual((record["passed"], record["skipped"], record["service_checks"]), (443, 0, 14))
        for protected in ("private", "nonce_sha256", "binding", "SYSTEM", "guest_tests.py"):
            self.assertNotIn(protected, json.dumps(result))
        self.files[self.report] = encode(dict(self.proof, worker_status={"status": "running"}))
        self.assertEqual(self.verify()["result"], "PASS")
        self.assertEqual((move.archive.VERSION, move.archive.TOTAL, len(move.archive.MEMBERS)), ("0.1.3", 360, 52))
        with self.assertRaises(ValueError):
            move.archive.check_package(self.files[self.path])

    def test_reused_nonce_history_or_intersecting_periods_fail(self):
        first = json.loads(self.files[self.runs[0][0]])
        for old, new in ((self.proof["guest"]["nonce_sha256"], first["guest"]["nonce_sha256"]),
                         (self.proof["history"]["seed"]["binding"], first["history"]["seed"]["binding"]),
                         ("2025-01-02", "2025-01-01")):
            changed = self.files[self.report].replace(old.encode(), new.encode())
            with self.subTest(old=old), patch.dict(self.files, {self.report: changed}), self.assertRaises(ValueError):
                self.verify()
        with self.assertRaises(ValueError):
            move.verify(self.path, self.runs[::-1])
        with self.assertRaises(ValueError):
            move.verify(self.path, self.runs[:1] * 2)

    def test_lifecycle_git_module_scope_and_failure_controls(self):
        for field, value in (
            ("stopped", False), ("network", "Enable"), ("requested_memory_mb", 4096.0),
            ("worker_status", {"status": "zero", "exit_code": False}), ("result", "PASS_WITH_SKIPS"),
            ("session", "guest-desktop"), ("guest.details.reinstall_exit", 1), ("guest.details.ui_attempted", True),
            ("guest.checks.offline_at_end", False), ("offline_service.checks.offline_at_end", 1),
            ("offline_service.provider_launches_requested", True), ("history.reopen.versions", 3),
            ("payload.reinstalled.tree_digest", "0" * 64), ("payload.installed.uninstaller_sha256", "0" * 64),
            ("unit_suite.windows_suite.version", "0.1.3"), ("unit_suite.tests_run", 443.0),
            ("unit_suite.seconds", 5.5), ("unit_suite.portable_diagnostics.marker_policy_accepts", False),
            ("unit_suite.git_fixture.calls.init", True), ("unit_suite.git_fixture.modified", False),
            ("unit_summary.passed", 442), ("unit_summary.skips", False), ("unit_suite.full_pass", False),
            ("unit_suite.worker_error", None), ("unit_suite.modules.test_publish_portability", 10),
            ("unit_suite.modules", {**move.guest.WINDOWS_CASES, "test_vault": 56, "test_restore_ownership": 12}),
            ("unit_suite.modules", dict.fromkeys(move.guest.ARCHIVE_MODULES, 20)),
        ):
            altered = deepcopy(self.proof)
            cursor = altered
            *parents, key = field.split(".")
            for parent in parents:
                cursor = cursor[parent]
            cursor[key] = value
            with self.subTest(field=field), patch.dict(self.files, {self.report: encode(altered)}), \
                    self.assertRaises(ValueError):
                self.verify()

    def test_raw_input_pin_and_checkout_changes_fail(self):
        for p in (self.path, move.ROOT / "acceptance/guest.ps1", move.ROOT / "tests/test_review_targets.py",
                  move.ROOT / "blackbox/service.py", move.ROOT / "desktop/display.cjs"):
            with self.subTest(name=p.name), patch.dict(self.files, {p: self.files[p] + b"\n"}), \
                    self.assertRaises(ValueError):
                self.verify()
        for key, value in (("installer_sha256", "a" * 64), ("portable_sha256", "b" * 64),
                           ("version", "0.1.3"), ("service_smoke", "not run"), ("files", 151.0)):
            raw = encode(json.loads(self.files[self.path]) | {key: value})
            with self.subTest(key=key), patch.object(move, "PACKAGE_SHA", digest(raw)), self.assertRaises(ValueError):
                move.check_package(raw)
        with patch.object(move, "UNIT_CONTENTS", "0" * 64), self.assertRaises(ValueError):
            self.verify()

    def test_rehashed_zip_cannot_mask_replay_mutation_or_ambiguity(self):
        for raw in (self.files[self.runs[0][1]], self.files[self.unit] + b"tail", bundle(self.entries, 2, True),
                    bundle(dict(reversed(self.entries.items())), 2),
                    bundle({**self.entries, "tests/test_exit_save.py": b"changed"}, 2),
                    bundle({**self.entries, "backend.json": b"{}"}, 2),
                    bundle({**self.entries, "tools/git.exe": b"changed"}, 2),
                    bundle({**self.entries, "../file": b"not trusted"}, 2)):
            changed = deepcopy(self.proof)
            changed["artifacts"]["unit.zip"] = changed["unit_suite"]["unit_sha256"] = digest(raw)
            with patch.dict(self.files, {self.report: encode(changed), self.unit: raw}), self.assertRaises(ValueError):
                self.verify()

    def test_cli_keeps_invalid_inputs_private(self):
        args = ["--package-report", str(self.path)]
        for a, b in self.runs:
            args.extend(["--run", str(a), str(b)])
        self.files[self.report] = b'{"stopped":true,' + self.files[self.report][1:]
        for options in (args, args[:-3], args + args[:2], ["--unknown", "private"]):
            stream = StringIO()
            with redirect_stdout(stream):
                self.assertEqual(move.main(options), 1)
            self.assertEqual(json.loads(stream.getvalue())["result"], "FAIL")
            self.assertNotIn("private", stream.getvalue())
