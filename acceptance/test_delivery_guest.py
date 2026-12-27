"""In-memory delivery fixtures only. No real guest, installation, CLI or Git executable."""
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import struct
import unittest
from unittest.mock import patch
from zipfile import ZipFile, ZipInfo

from acceptance import delivery_guest as audit, verify_delivery as delivery
from acceptance.test_guest_inventory import windows_fixture


def encode(obj):
    return json.dumps(obj, sort_keys=True).encode("ascii")


def digest(data):
    return sha256(data).hexdigest()


def manifest(rows):
    return digest(b"".join((key + " " + digest(data) + "\n").encode("ascii")
                           for key, data in sorted(rows.items())))


def archive(rows, linked=False):
    output = BytesIO()
    with ZipFile(output, "w") as z:
        for name, data in rows.items():
            item = ZipInfo(name, (2026, 1, 1, 0, 0, 0))
            item.create_system = 0
            item.external_attr = (0o120777 if linked and name == "NOTICE" else 0o600) << 16
            z.writestr(item, data)
    return output.getvalue()


def asar(rows):
    header, payload = {"files": {}}, bytearray()
    for key, value in rows.items():
        parent = header
        *parts, name = key.split("/")
        for part in parts:
            parent = parent["files"].setdefault(part, {"files": {}})
        parent["files"][name] = dict(size=len(value), offset=str(len(payload)), integrity={
            "algorithm": "SHA256", "hash": digest(value), "blockSize": 1024, "blocks": [digest(value)]})
        payload.extend(value)
    raw = encode(header)
    padded = raw + bytes(-len(raw) % 4)
    return struct.pack("<4I", 4, 8 + len(padded), 4 + len(padded), len(raw)) + padded + bytes(payload)


class StrictDeliveryTrial(unittest.TestCase):
    def setUp(self):
        self.proof, self.package = windows_fixture()
        self.proof.update(worker_status={"status": "zero", "exit_code": 0}, requested_memory_mb=4096,
                          stages=list(audit.previous.STAGES))
        self.proof["unit_suite"].update(seconds=0.2, portable_diagnostics=dict.fromkeys(
            audit.stage.PORTABLE_FIELDS, True))
        self.setup = b"inert installer fixture"
        self.portable = b"inert portable fixture"
        self.sources = {n: n.encode() for n in audit.stage.WINDOWS_FIXTURES | audit.stage.BACKEND | audit.stage.POSIX_ONLY}
        self.sources["blackbox/__init__.py"] = b'__version__ = "0.1.4"\n'
        self.sources["package.json"] = encode({"name": "agent-blackbox-desktop", "main": "desktop/main.cjs",
                                               "version": "0.1.4"})
        self.artifacts = self.proof["artifacts"]
        self.source_hashes = {name: digest(row) for name, row in self.sources.items()}
        self.source_hashes.update({"acceptance/" + n: self.artifacts[n] for n in audit.HELPERS})
        git = {name: name.encode() for name in audit.stage.GIT_FILES}
        self.members = {name: self.sources[name] for name in sorted(audit.stage.WINDOWS_FIXTURES)}
        self.members["backend.json"] = encode({n: self.source_hashes[n] for n in audit.stage.BACKEND})
        self.members.update({"tools/" + n: data for n, data in git.items()})
        self.bundle = archive(self.members)
        self.artifacts["unit.zip"] = self.proof["unit_suite"]["unit_sha256"] = digest(self.bundle)
        self.artifacts["git_fixture"] = self.proof["unit_suite"]["git_fixture"]["manifest"] = manifest(git)

        app = {n: data for n, data in self.sources.items()
               if n.startswith("desktop/") or n in {"package.json", "NOTICE", "LICENSE"}}
        app.update({"out/ui/index.html": b"<p>Test</p>", "out/ui/assets/ui.js": b"inert"})
        self.app = app
        python = {k: k.encode() for k in audit.stage.RUNTIME}
        self.payload = {"Agent Blackbox.exe": b"inert Windows desktop", "resources/app.asar": asar(app),
                        "resources/portable.mode": audit.package.MARKER_BYTES}
        self.payload.update({"resources/runtime/" + n: self.sources[n] for n in audit.stage.BACKEND})
        self.payload.update({"resources/runtime/" + n: data for n, data in python.items()})
        self.artifacts["binary"] = digest(self.payload["Agent Blackbox.exe"])
        self.artifacts["runtime"] = digest(python["python.exe"])
        self.artifacts["setup.exe"] = digest(self.setup)
        self.artifacts["portable.zip"] = digest(self.portable)
        tree = sorted(((k, digest(b)) for k, b in self.payload.items()), key=lambda pair: pair[0].split("/"))
        self.package.update(source="git-index", files=len(tree) - 1, portable_members=len(tree) + 1,
                            unpacked_bytes=sum(len(v) for k, v in self.payload.items() if k != "resources/portable.mode"),
                            installer_bytes=len(self.setup), portable_bytes=len(self.portable),
                            asar_members=len(app), python_sources=len(audit.stage.BACKEND),
                            installer_sha256=self.artifacts["setup.exe"], portable_sha256=self.artifacts["portable.zip"],
                            desktop_sha256=self.artifacts["binary"],
                            tree_digest=digest(json.dumps(tree, separators=(",", ":")).encode()))
        for phase in self.proof["payload"].values():
            phase.update({k: self.package[k] for k in ("tree_digest", "files", "desktop_sha256", "portable_sha256")})
        # These inert bytes replace only the trusted vendor pins and minimum size,
        # never an evidence check or verification result.
        self.enterContext(patch.object(audit, "MIN_INSTALLER", 1))
        self.enterContext(patch.multiple(audit.stage, MANIFEST=manifest(python), GIT_MANIFEST=manifest(git)))
        self.enterContext(patch.object(audit.guest, "GIT_MANIFEST", manifest(git)))

    def review(self):
        inputs = {"package.json": encode(self.package), "report.json": encode(self.proof), "unit.zip": self.bundle}
        entries = ((audit.package.APP_PREFIX + k, False, BytesIO(v), len(v), b"") for k, v in self.payload.items())
        with patch.object(audit.previous, "read_file", side_effect=lambda p, *_: inputs[p.name]):
            return delivery._guest_review(package_report=Path("package.json"), guest_receipt=Path("report.json"),
                                          unit_zip=Path("unit.zip"), version="0.1.4", manifest=self.source_hashes,
                                          setup=BytesIO(self.setup), portable=BytesIO(self.portable), entries=entries)

    def test_independent_content_and_same_run(self):
        outcome = self.review()
        self.assertEqual(outcome["result"], "PASS")
        self.assertEqual((outcome["windows_modules"], outcome["unit_entries"]), (26, 61))
        self.assertEqual(outcome["unit_counts"]["successful"], 443)
        self.assertEqual(outcome["unit_counts"]["successful"], sum(audit.guest.WINDOWS_CASES.values()))
        self.assertEqual(outcome["unit_zip_sha256"], digest(self.bundle))
        self.assertNotIn("report.json", json.dumps(outcome))
        self.assertNotIn("nonce_sha256", outcome)
        self.assertNotIn("guest_tests.py", outcome)

    def test_no_fallback_if_inputs_missing_or_paired_with_another_version(self):
        for options in (dict(require_guest_units=True), dict(require_guest_units=True, guest_receipt="r.json"),
                        dict(guest_receipt="r.json"), dict(unit_zip="u.zip"), dict(package_report="p.json"),
                        dict(version="0.1.3", require_guest_units=True, package_report="p.json",
                             unit_zip="u.zip", guest_receipt="r.json")):
            with self.subTest(options=options), patch.object(delivery, "opened", side_effect=AssertionError), \
                    self.assertRaises(delivery.Invalid):
                delivery.verify(Path("never-opened"), **options)
        self.assertIn("desktop/display.cjs", delivery.required_sources("0.1.4"))
        self.assertIn("scripts/posix_bundle.py", delivery.required_sources("0.1.4"))
        self.assertNotIn("desktop/display.cjs", delivery.required_sources("0.1.3"))

    def test_guest_failure_skip_unmatched_install_and_stale_versions(self):
        good = deepcopy(self.proof)
        for name, value in (
            ("stopped", False), ("units_requested", False), ("network", "Enable"),
            ("worker_status", {"status": "nonzero", "exit_code": 1}),
            ("artifacts.runtime", "e" * 64), ("artifacts.setup.exe", "8" * 64),
            ("guest.details.reinstall_exit", True), ("payload.reinstalled.tree_digest", "d" * 64),
            ("unit_suite.windows_suite.version", "0.1.3"), ("unit_suite.tests_run", True),
            ("unit_suite.skip_count", 1), ("unit_suite.git_fixture.modified", False),
            ("unit_suite.modules.test_relocated_jobs", 1), ("unit_suite.passed", False),
        ):
            self.proof = deepcopy(good)
            obj = self.proof
            *keys, last = name.split(".", 1) if name.startswith("artifacts.") else name.split(".")
            for key in keys:
                obj = obj[key]
            obj[last] = value
            with self.subTest(name=name), self.assertRaises(delivery.Invalid):
                self.review()

    def test_package_mismatches_rejected_even_if_guest_receipt_is_unchanged(self):
        for name, value in (("version", "0.1.3"), ("files", True), ("source", "source-manifest"),
                            ("installer_sha256", "7" * 64), ("portable_bytes", 1),
                            ("service_smoke", "not run"), ("asar_members", 1)):
            with self.subTest(name=name), patch.dict(self.package, {name: value}), self.assertRaises(delivery.Invalid):
                self.review()
        for name in ("acceptance/guest.ps1", "acceptance/guest_tests.py", "tests/test_portable_discovery.py",
                     "ui/src/main.tsx", "desktop/display.cjs", "blackbox/service.py"):
            with self.subTest(name=name), patch.dict(self.source_hashes, {name: "c" * 64}), \
                    self.assertRaises(delivery.Invalid):
                self.review()

    def test_exact_archive_even_when_the_supplied_hash_is_changed_to_match(self):
        for name in ("desktop/extra.cjs", "tests/test_omitted.py", "ui/src/omitted.ts"):
            with self.subTest(name=name), self.assertRaises(audit.Mismatch):
                audit.unit_archive(self.bundle, digest(self.bundle), {**self.source_hashes, name: "a" * 64})
        for name in ("backend.json", "tests/test_relocated_jobs.py", "tools/git.exe", "desktop/display.cjs",
                     "tests/test_restore_ownership.py", "tests/test_review_drift.py", "tests/test_exit_save.py",
                     "tests/test_library_owner.py", "tests/test_review_targets.py", "tests/test_task_scopes.py"):
            with self.subTest(name=name), self.assertRaises(audit.Mismatch):
                raw = archive({**self.members, name: b"changed"})
                audit.unit_archive(raw, digest(raw), self.source_hashes)
        for raw in (archive(self.members, linked=True), archive(dict(reversed(self.members.items()))),
                    archive({**self.members, "tests/test_publish_portability.py": b"POSIX"}), self.bundle + b"x"):
            with self.assertRaises(audit.Mismatch):
                audit.unit_archive(raw, digest(raw), self.source_hashes)
        with self.assertRaises(audit.Mismatch):
            audit.unit_archive(self.bundle, "c" * 64, self.source_hashes)
        with self.assertRaises(ValueError):
            audit.document(b'{"version": "0.1.4", "version": "0.1.3"}')

    def test_missing_display_script_or_wrong_backend_fails(self):
        without = dict(self.app)
        del without["desktop/display.cjs"]
        with self.assertRaises(audit.Mismatch):
            audit.check_app(asar(without), self.source_hashes, "0.1.4")
        self.payload["resources/runtime/blackbox/__init__.py"] = b'__version__ = "0.1.3"\n'
        with self.assertRaises(delivery.Invalid):
            self.review()
