"""Synthetic archive and receipt controls. No Windows, Git, installed package or disk inputs."""
from __future__ import annotations

from contextlib import redirect_stdout
from copy import deepcopy
from hashlib import sha256
from io import BytesIO, StringIO
import json
from pathlib import Path
import stat
import unittest
from unittest.mock import patch
from zipfile import ZipFile, ZipInfo

from acceptance import test_guest_repeats as historical
from acceptance import verify_archive_pair as check


def encode(row):
    return json.dumps(row, sort_keys=True).encode("ascii")


def digest(data):
    return sha256(data).hexdigest()


def content(entries):
    return check.previous.manifest({name: digest(raw) for name, raw in entries.items()})


def archive(entries, day, *, rename=False, link=False, comment=False, reverse=False):
    memory = BytesIO()
    with ZipFile(memory, "w") as zipped:
        for name in (reversed(check.MEMBERS) if reverse else check.MEMBERS):
            info = ZipInfo("../LICENSE" if name == "LICENSE" and rename else name, (2025, 1, day, 0, 0, 0))
            info.create_system = 0
            info.external_attr = 0o600 << 16
            if name == "LICENSE" and link:
                info.external_attr = (stat.S_IFLNK | 0o600) << 16
            zipped.writestr(info, entries[name])
        if comment:
            zipped.comment = b"extra"
    return memory.getvalue()


class ArchivePair(unittest.TestCase):
    def setUp(self):
        self.package_path = Path("private-fixture/package.json")
        self.runs = [(Path(f"private-{i}/report.json"), Path(f"private-{i}/input/unit.zip")) for i in (1, 2)]
        self.package = dict(version="0.1.3", source="git-index", result="PASS", service_smoke="passed",
                            files=151, portable_members=153, python_sources=32, asar_members=9,
                            unpacked_bytes=210 * check.MIB, installer_bytes=70 * check.MIB,
                            portable_bytes=80 * check.MIB,
                            **{k: historical.digest(k) for k in check.delivery.HASHES})
        self.files = {self.package_path: encode(self.package)}
        backend = {name: name.encode() for name in check.staging.BACKEND}
        helpers = {name: name.encode() for name in check.HELPERS}
        data = {name: name.encode() for name in check.staging.FIXTURES}
        modules = dict.fromkeys(check.guest.UNIT_MODULES, 20)
        for name, count in modules.items():
            data[f"tests/{name}.py"] = b"".join(f"def test_{i}(): pass\n".encode() for i in range(count))
        data["package.json"] = encode({"version": "0.1.3"})
        self.files.update({check.ROOT / n: raw for n, raw in {**data, **backend}.items()})
        self.files.update({check.ROOT / "acceptance" / n: raw for n, raw in helpers.items()})
        data["backend.json"] = encode({n: digest(raw) for n, raw in backend.items()})
        git = {n: historical.digest(n) for n in check.staging.GIT_FILES}
        data.update({n: n[6:].encode() for n in check.previous.TOOLS})
        self.entries = data

        # Production code always uses the pinned Git hash. Only this in-memory
        # fixture maps five exact placeholder byte strings to that trusted hash.
        def synthetic_manifest(rows):
            if rows == git:
                return check.guest.GIT_MANIFEST
            return check.previous.manifest(rows)

        def read(path, suffix, limit):
            self.assertEqual(path.suffix, suffix)
            self.assertLessEqual(len(self.files[path]), limit)
            return self.files[path]

        self.enterContext(patch.object(check.previous, "read_file", read))
        self.enterContext(patch.object(check.guest, "ARCHIVE_HELPER", historical.digest("guest_tests.py")))
        self.enterContext(patch.multiple(check, PACKAGE_SHA=digest(self.files[self.package_path]),
                                         HELPER_CONTENTS=content(helpers), UNIT_CONTENTS=content(data),
                                         UNIT_HELPER=historical.digest("guest_tests.py"),
                                         RUNTIME=historical.digest("runtime"), UNINSTALLER=historical.digest("uninstaller"),
                                         manifest=synthetic_manifest))
        ownership = dict(elevated=True, token_owner_is_user=True)
        for item in ("directory", "marker"):
            for field in ("owner_is_user", "owner_is_token_owner", "owner_alias", "owner_text_is_user",
                          "dacl_protected", "dacl_matches_policy", "policy_accepts"):
                key = f"{item}_{field}"
                ownership[key] = field != "owner_alias" and key != "marker_dacl_protected"
        summary = dict(git_fixture=dict(manifest=check.guest.GIT_MANIFEST, calls=check.guest.GIT_CALLS.copy(),
                                        modified=True, staged=True, unchanged=True),
                       portable_diagnostics=ownership,
                       unit_counts=dict(planned=360, tests_run=360, successful=360, failure_count=0,
                                        error_count=0, skip_count=0))
        self.proofs = []
        for day, (report, bundle) in enumerate(self.runs, 1):
            proof, _, _ = historical.trial(self.package, summary, day)
            self.files[bundle] = archive(data, day)
            proof["artifacts"].update({n: digest(raw) for n, raw in helpers.items()})
            proof["artifacts"]["unit.zip"] = digest(self.files[bundle])
            proof["unit_suite"].update(unit_sha256=proof["artifacts"]["unit.zip"], modules=modules.copy())
            proof["unit_summary"].update(passed=360, planned=360, tests_run=360)
            proof["offline_service"]["network_verification"] = "external_vm_configuration_required"
            for item in proof["payload"].values():
                item["uninstaller_sha256"] = check.UNINSTALLER
            self.files[report] = encode(proof)
            self.proofs.append(proof)

    def verify(self):
        return check.verify(self.package_path, self.runs)

    def test_fresh_pair_bound_to_current_code_without_changing_the_historical_verifier(self):
        self.assertNotEqual(self.files[self.runs[0][1]], self.files[self.runs[1][1]])
        result = self.verify()
        self.assertEqual(result["result"], "PASS")
        self.assertEqual(result["unit_entries"], 52)
        self.assertEqual(result["version"], "0.1.3")
        self.assertNotIn("private-", json.dumps(result))
        for record, (report, bundle) in zip(result["runs"], self.runs, strict=True):
            self.assertEqual(record["receipt_sha256"], digest(self.files[report]))
            self.assertEqual(record["unit_zip_sha256"], digest(self.files[bundle]))
            self.assertEqual((record["passed"], record["skipped"], record["service_checks"]), (360, 0, 14))
        with self.assertRaises(ValueError):
            check.previous.inventory(self.files[self.runs[0][1]])
        self.assertEqual(len(check.previous.inventory(historical.bundle())), 52)
        self.files[self.runs[1][0]] = encode(dict(self.proofs[1], worker_status={"status": "running"}))
        self.assertEqual(self.verify()["result"], "PASS")

    def test_strict_package_and_source_pins(self):
        for key, value in (("version", "0.1.2"), ("files", 151.0), ("service_smoke", "not run"),
                           ("source", "source-manifest"), ("portable_members", 150), ("error", "mixed")):
            raw = encode(dict(self.package, **{key: value}))
            with self.subTest(key=key), patch.object(check, "PACKAGE_SHA", digest(raw)), self.assertRaises(ValueError):
                check.check_package(raw)
        with self.assertRaises(ValueError):
            check.check_package(self.files[self.package_path] + b" ")
        for name in ("tests/test_scheduler.py", "blackbox/service.py", "desktop/bridge.cjs", "acceptance/guest.ps1"):
            path = check.ROOT / name
            with self.subTest(name=name), patch.dict(self.files, {path: self.files[path] + b"\n"}):
                with self.assertRaises(ValueError):
                    self.verify()
        path = check.ROOT / "tests/test_scheduler.py"
        with patch.dict(self.files, {path: self.files[path].replace(b"\n", b"\r\n")}):
            self.assertEqual(self.verify()["result"], "PASS")

    def test_failures_skips_disposal_ownership_or_extra_fields_do_not_pass(self):
        for field, value in (
            ("requested_memory_mb", 4096.0), ("requested_memory_mb", 2304), ("result", "FAIL"),
            ("stopped", False), ("entry", "existing-login"), ("network", "Enable"), ("core_result", "FAIL"),
            ("worker_status", {"status": "zero", "exit_code": False}), ("guest.details.session_zero", False),
            ("guest.checks.offline_at_end", False), ("guest.details.ui_attempted", True),
            ("unit_suite.checks.offline_at_start", False), ("unit_suite.planned", 349),
            ("unit_suite.successful", 359), ("unit_suite.skip_count", 1), ("unit_suite.failure_count", 1),
            ("unit_suite.skipped", [check.guest.GIT_CASE]), ("unit_suite.error_count", True),
            ("unit_suite.git_fixture.calls.commit", True), ("unit_suite.git_fixture.staged", False),
            ("unit_suite.portable_diagnostics.directory_policy_accepts", False),
            ("unit_suite.seconds", 100), ("unit_suite.seconds", float("nan")),
            ("unit_suite.python", "3.13.14"), ("unit_suite.unit_sha256", "d" * 64),
            ("unit_summary.passed", 349), ("offline_service.checks.selective_restore", False),
            ("offline_service.checks.extra", True), ("offline_service.blocks_inflated", 6),
            ("offline_service.provider_launches_requested", 1), ("history.reopen.versions", 3),
            ("payload.installed.tree_digest", "d" * 64), ("payload.reinstalled.uninstaller_sha256", "f" * 64),
            ("artifacts.runtime", "7" * 64), ("artifacts.guest_records.py", "d" * 64),
            ("guest.details.unexpected", 1), ("unit_suite.worker_error", {}), ("stages", check.previous.STAGES[::-1]),
        ):
            row = deepcopy(self.proofs[1])
            section, _, key = field.partition(".")
            parent = row
            if section == "artifacts":
                parent = row["artifacts"]
            else:
                *parents, key = field.split(".")
                for name in parents:
                    parent = parent[name]
            parent[key] = value
            self.files[self.runs[1][0]] = encode(row)
            with self.subTest(field=field), self.assertRaises(check.INVALID):
                self.verify()

    def test_replay_rerouting_or_module_redistribution(self):
        first, other = self.proofs
        second, bundle = self.runs[1]
        original = self.files[second]
        nonce = other["guest"]["nonce_sha256"]
        bound = other["history"]["seed"]["binding"]
        redistributed = deepcopy(other)
        redistributed["unit_suite"]["modules"]["test_vault"] += 1
        redistributed["unit_suite"]["modules"]["test_scheduler"] -= 1
        for altered in (
            original.replace(nonce.encode(), first["guest"]["nonce_sha256"].encode()),
            original.replace(bound.encode(), first["history"]["seed"]["binding"].encode()),
            original.replace(b"2025-01-02", b"2025-01-01"), encode(redistributed),
            original.replace(b'"passed": true', b'"passed": false, "passed": true', 1),
        ):
            with patch.dict(self.files, {second: altered}), self.assertRaises(check.INVALID):
                self.verify()
        with patch.dict(self.files, {bundle: self.files[self.runs[0][1]]}), self.assertRaises(ValueError):
            self.verify()
        reused = original.replace(other["artifacts"]["unit.zip"].encode(), first["artifacts"]["unit.zip"].encode())
        with patch.dict(self.files, {second: reused, bundle: self.files[self.runs[0][1]]}), self.assertRaises(ValueError):
            self.verify()
        with self.assertRaises(ValueError):
            check.verify(self.package_path, self.runs[::-1])

    def test_malformed_or_rebound_archives(self):
        sources = check.current_sources()
        good = self.files[self.runs[0][1]]
        invalid = [good[:-1], b"prefix" + good, good + b"extra", historical.bundle()]
        invalid += [archive(self.entries, 1, **{k: True}) for k in ("rename", "link", "comment", "reverse")]
        for i, data in enumerate(invalid):
            with self.subTest(index=i), self.assertRaises(check.INVALID):
                check.check_bundle(data, digest(data), sources)
        for name in ("backend.json", "tools/git.exe", "tests/test_scheduler.py", "NOTICE"):
            entries = dict(self.entries, **{name: self.entries[name] + b" "})
            raw = archive(entries, 1)
            with self.subTest(name=name), patch.object(check, "UNIT_CONTENTS", content(entries)):
                with self.assertRaises(check.INVALID):
                    check.check_bundle(raw, digest(raw), sources)

    def test_cli_refuses_reused_inputs_without_exposing_paths(self):
        stdout = StringIO()
        with redirect_stdout(stdout):
            code = check.main(["--package-report", str(self.package_path)] +
                              ["--run", str(self.runs[0][0]), str(self.runs[0][1])] * 2)
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(stdout.getvalue())["result"], "FAIL")
        self.assertNotIn("private-", stdout.getvalue())


if __name__ == "__main__":
    unittest.main()
