"""Black-box local acceptance. Run with `python acceptance/run.py --help`."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import sys
import subprocess
import tempfile
import threading
import time
import traceback

from scenarios import Scenarios


def timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class HarnessPulse:
    """Measure scheduling gaps in the tester without reading any project or service data."""

    def __init__(self, report):
        self.row = report["harness_timing"] = {"samples": 0, "max_gap_s": 0, "over_5s": 0}
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.observe, daemon=True)

    def observe(self):
        previous = time.monotonic()
        while True:
            done = self.stop.wait(1)
            now = time.monotonic()
            gap = round(now - previous, 4)
            self.row["samples"] += 1
            self.row["over_5s"] += int(gap > 5)
            if gap >= self.row["max_gap_s"]:
                self.row.update(max_gap_s=gap, end_unix_s=int(time.time()))
            if done:
                break
            previous = now

    def finish(self):
        self.stop.set()
        self.thread.join()


def fingerprint(folder: Path, *, copy_to: Path | None = None) -> str:
    digest = sha256()
    for path in sorted(folder.rglob("*.py")):
        if path.is_symlink() or path.resolve(strict=True) != path:
            raise ValueError("unexpected link in application source")
        relative = path.relative_to(folder)
        data = path.read_bytes()
        digest.update(relative.as_posix().encode("utf-8") + b"\x00")
        digest.update(sha256(data).digest())
        if copy_to is not None:
            target = copy_to / relative
            target.parent.mkdir(exist_ok=True, parents=True)
            with target.open("xb") as stream:
                stream.write(data)
    return digest.hexdigest()


def options() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, help="write a new, path-free JSON report")
    parser.add_argument("--scratch", type=Path, help="existing parent for a disposable temporary directory")
    parser.add_argument("--packaged-python", type=Path, help="exercise an embedded release interpreter")
    parser.add_argument("--no-faults", action="store_true",
                        help="skip deliberate interruptions, malformed frames and source fault probes")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--soak-seconds", type=int, default=0,
                      help="run a standalone idle and periodic-write benchmark (minimum 30 seconds)")
    parser.add_argument("--active-throughout", action="store_true",
                        help="write and verify a changed file every ~15 seconds in all three phases")
    mode.add_argument("--stress-cycles", type=int, default=0,
                      help="repeatedly kill/relaunch during a 26-path restore (1-100 cycles)")
    parser.add_argument("--files", type=int, default=250, help="fixture modules in the benchmark")
    args = parser.parse_args()
    if args.soak_seconds and args.soak_seconds < 30:
        parser.error("--soak-seconds must be zero or at least 30")
    if args.active_throughout and not args.soak_seconds:
        parser.error("--active-throughout requires --soak-seconds")
    if args.no_faults and args.stress_cycles:
        parser.error("--no-faults excludes --stress-cycles")
    if not 0 <= args.stress_cycles <= 100:
        parser.error("--stress-cycles must be from 0 to 100")
    if not 1 <= args.files <= 20_000:
        parser.error("--files must be between 1 and 20000")
    if args.report and (args.report.suffix.lower() != ".json" or args.report.exists()):
        parser.error("--report must be a new .json file")
    if args.scratch and not args.scratch.is_dir():
        parser.error("--scratch must be an existing directory")
    if args.packaged_python:
        args.packaged_python = args.packaged_python.resolve(strict=True)
        if not args.packaged_python.is_file():
            parser.error("--packaged-python must point to an interpreter file")
    return args


def run_suite(suite: Scenarios, args: argparse.Namespace, report: dict) -> None:
    if args.soak_seconds:
        cases = [("resource_observation",
                  lambda: suite.soak(args.soak_seconds, args.files, args.active_throughout))]
    elif args.stress_cycles:
        cases = [("repeated_restore_crashes", lambda: suite.churn(args.stress_cycles))]
    else:
        cases = [
            ("initial_capture_git_and_exclusions", suite.initial_capture),
            ("private_directory_selection", suite.private_roots),
            ("concurrent_projects_pause_and_resume", suite.simultaneous_edits),
            ("preview_selective_restore_and_undo", suite.restore_review),
            ("review_required_in_the_current_process", suite.review_required),
            ("argument_and_local_path_boundaries", suite.argument_and_path_boundaries),
            ("directory_identity_after_replacement", suite.changed_folder),
            ("same_folder_profile_isolation", suite.profiles),
            ("archive_preferences_and_launch_consent", suite.lifecycle),
            ("authorized_synthetic_session", suite.link_fixture),
            ("synthetic_claude_and_gemini_sessions", suite.additional_adapters),
            ("experimental_project_and_export_only", suite.experimental_provider_boundaries),
            ("bounded_history_after_detaching_transcript", suite.bounded_context),
            ("portable_handoff_import_consent", suite.import_export),
            ("private_location_export_filter", suite.private_locations),
            ("basic_auth_without_losing_normal_instructions", suite.basic_auth_and_prose),
            ("reject_replaced_account_directory", suite.changed_profile),
            ("reject_replaced_default_configuration", suite.default_profile_pin),
            ("rescue_snapshot_as_a_new_project", lambda: suite.rescue_copy(missing=False)),
            ("rescue_after_project_folder_loss", lambda: suite.rescue_copy(missing=True)),
        ]
        if not args.no_faults:
            cases.insert(1, ("library_lock_and_frame_recovery", suite.process_boundary))
            cases.append(("forced_service_exit_and_restart", suite.abrupt_exit))
            cases.append(("unexpected_desktop_pipe_loss", suite.desktop_pipe_loss))
        if not args.packaged_python and not args.no_faults:
            if os.name == "nt":
                cases.append(("windows_resume_arguments_intercepted_before_launch", suite.windows_intercept))
            cases.append(("transient_source_access_failure", suite.transient_read_failure))
            cases.append(("file_locked_mid_restore", lambda: suite.interrupt_restore(denied_write=True)))
            cases.append(("forced_exit_between_file_replacements", suite.interrupt_restore))
            cases.append(("interrupted_restore_preserves_newer_user_edit",
                          lambda: suite.interrupt_restore(external_edit=True)))
    cases.append(("shutdown_integrity_and_secret_scan", suite.finish))
    for name, execute in cases:
        case = {"case": name, "result": "FAIL"}
        report["cases"].append(case)
        began = time.monotonic()
        try:
            execute()
        except Exception as exc:
            # Avoid including exception payloads, paths or service replies in a
            # report which might later be committed to a public repository.
            case["error_type"] = type(exc).__name__
            if isinstance(exc, (AssertionError, TimeoutError)):
                case["reason"] = str(exc)
            frame = traceback.extract_tb(exc.__traceback__)[-1]
            case["location"] = f"{Path(frame.filename).name}:{frame.lineno}"
            break
        else:
            case["result"] = "PASS"
        finally:
            case["seconds"] = round(time.monotonic() - began, 3)
            print(f'{case["result"]} {name} ({case["seconds"]}s)', file=sys.stderr, flush=True)
    for name, _ in cases[len(report["cases"]):]:
        report["cases"].append({"case": name, "result": "NOT_RUN"})


def main() -> int:
    args = options()
    source = Path(__file__).resolve().parents[1] / "blackbox"
    if args.packaged_python:
        source = args.packaged_python.parent / "blackbox"
        if not (source / "__main__.py").is_file() or source.resolve(strict=True) != source:
            raise ValueError("Use the embedded interpreter next to the reviewed blackbox directory.")
    report = {
        "schema": "agent-blackbox.acceptance.v1",
        "started_utc": timestamp(),
        "mode": "packaged-interpreter" if args.packaged_python else "source-process",
        "no_faults": args.no_faults,
        "host": {"os": platform.system(), "release": platform.release(), "version": platform.version(),
                 "machine": platform.machine(), "harness_python": platform.python_version()},
        "source_sha256": fingerprint(source),
        "network_scope": (
            "no operating-system or per-process network denial injected"
            if args.packaged_python else
            "CPython service child audit guard only, calibration skipped"
            if args.no_faults else
            "CPython socket audit guard in the service process only, verified with a loopback probe"
        ),
        "limits": [
            "Generated projects and transcript fixtures. No real agent runs or account logins.",
            "Restart means relaunching the service against its existing data, not rebooting Windows.",
            "Process metrics exclude Electron, agent CLIs, Git and the test runner.",
            "Sentinels cover known examples and do not establish universal secret detection.",
        ],
        "stderr_lines": 0,
        "cases": [],
    }
    with tempfile.TemporaryDirectory(prefix="blackbox-acceptance-", dir=args.scratch) as directory:
        suite = Scenarios(Path(directory).resolve(strict=True), args.packaged_python, report)
        if args.no_faults:
            (suite.probe / "no-faults").touch()
        if not args.packaged_python:
            # Relaunch the same bytes after every deliberate crash, even while
            # teammates change files in a checkout during a long soak.
            frozen = suite.base / "source" / "blackbox"
            if fingerprint(source, copy_to=frozen) != report["source_sha256"]:
                raise RuntimeError("source changed while preparing the acceptance fixture")
            report["frozen_source"] = True
        pulse = HarnessPulse(report) if args.soak_seconds else None
        if pulse:
            pulse.thread.start()
        try:
            run_suite(suite, args, report)
        finally:
            if pulse:
                pulse.finish()
            if suite.client:
                try:
                    suite.close(crash=not args.no_faults)
                except (AssertionError, OSError, ValueError, subprocess.TimeoutExpired) as exc:
                    report["cleanup_warning"] = type(exc).__name__
        if not args.packaged_python and fingerprint(frozen) != report["source_sha256"]:
            raise RuntimeError("protected copy of application source changed during testing")
    report["finished_utc"] = timestamp()
    report["sources_unchanged_on_disk"] = report["source_sha256"] == fingerprint(source)
    passed = all(case["result"] == "PASS" for case in report["cases"])
    passed = passed and (not args.packaged_python or report["sources_unchanged_on_disk"])
    passed = passed and "cleanup_warning" not in report and "cleanup_observation" not in report
    report["result"] = "PASS" if passed else "FAIL"
    output = json.dumps(report, indent=2, ensure_ascii=True) + "\n"
    if args.report:
        args.report.parent.mkdir(exist_ok=True, parents=True)
        with args.report.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(output)
    print(output, end="")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
