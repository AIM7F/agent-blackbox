"""Check saved Windows soak receipts without starting the software or inspecting the host.

Examples:
    python -I -B acceptance/verify_soak.py --self-test
    python -I -B acceptance/verify_soak.py --service service.json --expect-seconds 5400
    python -I -B acceptance/verify_soak.py service.json desktop.json --package-report package.json

The service and desktop runs use distinct fixtures, clocks and CPU denominators.
Only the desktop inventory is comparable to a separate portable package report.
The output describes consistency of reported observations, not artifact authenticity.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
from datetime import datetime, timedelta
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
import stat
import sys


FORMAT = "agent-blackbox.soak-review.v1"
SCOPES = (
    "Generated projects and transcript fixtures. No real agent runs or account logins.",
    "Restart means relaunching the service against its existing data, not rebooting Windows.",
    "Process metrics exclude Electron, agent CLIs, Git and the test runner.",
    "Sentinels cover known examples and do not establish universal secret detection.",
)
NETWORK = "no operating-system or per-process network denial injected"
SOURCE_GUARD = "CPython socket audit guard in the service process only, verified with a loopback probe"
SOURCE_NO_PROBE = "CPython service child audit guard only, calibration skipped"
ELECTRON = "Electron app.getAppMetrics only. Python and test runner excluded. GPU process memory is host RAM."
DISK = "Logical bytes under portable UserData, including Library. Project and harness excluded."
DESKTOP_CHECKS = """
    fresh_extraction_and_binary first_portable_paths welcome_private_library_manual_startup
    first_save_and_exclusion desktop_soak_and_verified_automatic_saves tray_background_and_window_return
    watched_both_edits first_clean_quit_and_stored_databases reopen_portable_paths
    reopened_same_project_and_versions cancel_preserved_files selected_restore_and_backup_bytes
    moved_project_preview_and_cancel rescued_original_version_with_no_overwrite
    reopen_clean_quit_and_stored_databases
""".split()
GROUPS = ("main", "renderer", "gpu", "other", "electron_total")
MEASURES = ("first", "last", "mean", "p50", "p95", "max")
MAX_BYTES = 256 * 1024


class Invalid(ValueError):
    """Only static reason codes from this module may be shown."""


def require(ok, code):
    if not ok:
        raise Invalid(code)


def number(value, minimum=0, *, integer=False):
    return (type(value) is int or (not integer and type(value) is float and math.isfinite(value))) and (
        minimum <= value < 2**53)


def count(value, minimum=0):
    return number(value, minimum, integer=True)


def digest(value):
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value) is not None


def utc(text):
    require(isinstance(text, str) and len(text) <= 40, "timestamp")
    value = datetime.fromisoformat(text)
    require(value.utcoffset() == timedelta(0), "timestamp")
    return value


def unique(items):
    result = dict(items)
    require(len(result) == len(items), "duplicate_field")
    return result


def finite(text):
    value = float(text)
    require(math.isfinite(value), "nonfinite_value")
    return value


def parse(raw):
    require(0 < len(raw) <= MAX_BYTES, "report_size")
    row = json.loads(raw, object_pairs_hook=unique, parse_float=finite, parse_constant=finite)
    require(isinstance(row, dict), "report_shape")
    return row


def read(path):
    """Read a single bounded local file. Never follow links or open paths supplied inside it."""
    require(not str(path).startswith(("\\\\", "//")) and ".." not in path.parts
            and path.suffix.lower() == ".json", "report_path")
    if os.name == "nt":
        import ctypes
        require(not (path.drive and not path.is_absolute()) and not path.drive.startswith("\\")
                and not os.path.isreserved(path), "report_path")
        drive = ctypes.WinDLL("kernel32.dll", winmode=0x800).GetDriveTypeW
        drive.argtypes = [ctypes.c_wchar_p]
        drive.restype = ctypes.c_uint
        require(drive(path.absolute().anchor) in (2, 3, 6), "report_drive")
    file = path.absolute()
    for part in (*reversed(file.parents), file):
        info = part.lstat()
        require(not stat.S_ISLNK(info.st_mode) and not getattr(info, "st_file_attributes", 0) & (
            stat.FILE_ATTRIBUTE_REPARSE_POINT | stat.FILE_ATTRIBUTE_OFFLINE | 0x40000 | 0x400000),
            "report_redirected")
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and 0 < info.st_size <= MAX_BYTES,
            "report_file")

    def identity(s):
        return s.st_dev, s.st_ino, s.st_nlink, s.st_size, s.st_mtime_ns

    with file.open("rb") as stream:
        require(identity(os.fstat(stream.fileno())) == identity(info), "report_changed")
        raw = stream.read(MAX_BYTES + 1)
    require(len(raw) == info.st_size and identity(file.lstat()) == identity(info), "report_changed")
    return parse(raw), sha256(raw).hexdigest()


def phase_check(row, active, span, legacy):
    require(row["workload"] == ("periodic writes" if active else "idle"), "service_workload")
    elapsed, samples, saves = row["elapsed_seconds"], row["samples"], row["autosaves_observed"]
    require(number(elapsed, span) and count(samples, 3) and samples <= math.ceil(span / 2) + 3
            and count(saves) and saves <= min(samples - 2, math.ceil(span / 15)), "service_samples")
    slowest = row["slowest_observation_seconds"]
    p50, p95 = row.get("p50_observation_seconds"), row.get("p95_observation_seconds")
    if active:
        require(saves and number(slowest) and slowest <= 30.5, "service_autosave")
        if not legacy or p50 is not None or p95 is not None:
            require(number(p50) and number(p95) and p50 <= p95 <= slowest
                    and (saves >= 20 or p95 == slowest), "service_latency")
    else:
        require(saves == 0 and slowest is None and p50 is None and p95 is None, "idle_writes")
    # Evidence quality gate. Allow two extra polling periods per observation,
    # plus the reported maximum write latency, without credit for long gaps.
    require(elapsed <= span + 4 + (slowest or 0)
            and (samples - 2) * 6 + saves * (slowest or 0) >= span
            and (not active or saves * (21 + slowest) >= span), "service_coverage")
    cpu, percent = row["cpu_seconds"], row["percent_one_core"]
    require(number(cpu) and number(percent), "service_cpu")
    # The producer rounds CPU seconds to 4 decimals, wall time and percent to 3.
    require(abs(cpu * 100 - percent * elapsed) <= 0.0051 + 0.000501 * (percent + elapsed),
            "service_cpu_ratio")
    rss = [row[k + "_rss_bytes"] for k in ("initial", "peak_sampled", "final")]
    sizes = [row[k + "_data_bytes"] for k in ("initial", "peak_sampled", "final")]
    # The final disk observation happens after the sampling loop. It may exceed its peak.
    require(all(count(n, 1) for n in rss + sizes) and rss[1] == max(rss) and sizes[1] >= sizes[0],
            "service_memory_or_disk")
    private = ("initial_private_commit_bytes", "final_private_commit_bytes", "process_peak_rss_to_date_bytes")
    if any(k in row for k in private):
        require(all(count(row.get(k), 1) for k in private) and row[private[-1]] >= rss[1], "service_peak")


def service(row, expect=None):
    mode = row["mode"]
    packaged = mode == "packaged-interpreter"
    require(row["schema"] == "agent-blackbox.acceptance.v1" and row["result"] == "PASS"
            and (packaged or mode == "source-process") and row["host"]["os"] == "Windows"
            and count(row["stderr_lines"]) and row["stderr_lines"] == 0, "service_status")
    require("cleanup_observation" not in row and "cleanup_warning" not in row, "service_cleanup")
    no_faults = row.get("no_faults", False)
    expected_scope = NETWORK if packaged else (SOURCE_NO_PROBE if no_faults else SOURCE_GUARD)
    require(type(no_faults) is bool and row["network_scope"] == expected_scope
            and row["limits"] == list(SCOPES), "service_scope")
    limits = ["No independent service artifact binding. Resource measurements cover the service process only."]
    if not packaged:
        limits.append("Source process only. No packaged service measurement.")
    source = row.get("source_sha256")
    unchanged = row.get("sources_unchanged_on_disk")
    require(unchanged is None or type(unchanged) is bool, "source_status")
    if source is None:
        limits.append("No service source digest recorded.")
    else:
        require(digest(source), "source_digest")
        if unchanged is not True:
            require(not packaged or unchanged is None, "packaged_source_changed")
            limits.append("Unchanged service sources on disk were not established.")
    cases = row["cases"]
    require([case["case"] for case in cases] == ["resource_observation", "shutdown_integrity_and_secret_scan"]
            and all(case["result"] == "PASS" and number(case["seconds"]) for case in cases), "service_cases")
    wall = (utc(row["finished_utc"]) - utc(row["started_utc"])).total_seconds()
    require(wall + 1.01 >= sum(case["seconds"] for case in cases), "service_clock")
    data = row["soak"]
    seconds, initial, phases = data["requested_seconds"], data["initial_files"], data["phases"]
    require(count(seconds, 3) and (expect is None or seconds == expect) and count(initial, 2), "service_duration")
    legacy = not packaged and "active_throughout" not in data and "writes_verified" not in data
    if legacy:
        limits.append("Legacy service receipt. Saves counted from phases only.")
    active = False if legacy else data["active_throughout"]
    require(type(active) is bool and len(phases) == (3 if active else 2), "service_phases")
    third = seconds // 3
    previous_peak = 0
    for i, phase in enumerate(phases):
        span = third if i < len(phases) - 1 else seconds - i * third
        phase_check(phase, active or i > 0, span, legacy)
        peak = phase.get("process_peak_rss_to_date_bytes", 0)
        require(peak >= previous_peak, "service_cumulative_peak")
        previous_peak = peak
    saves = sum(p["autosaves_observed"] for p in phases)
    elapsed = sum(p["elapsed_seconds"] for p in phases)
    first = row.get("first_protection_seconds", 0 if legacy else None)
    require(number(first) and elapsed + first <= cases[0]["seconds"] + 0.003, "service_timing")
    require(legacy or (count(data["writes_verified"], 1) and data["writes_verified"] == saves),
            "service_save_count")
    storage = row["storage_scan"]
    require(all(count(storage[k], 1) for k in ("files", "databases", "rows", "decompressed_blocks"))
            and storage["files"] >= storage["databases"] >= 2
            and storage["rows"] >= storage["decompressed_blocks"] >= initial + saves, "service_storage")
    cpu = sum(p["cpu_seconds"] for p in phases)
    return dict(mode=mode, requested_seconds=seconds, observed_seconds=round(elapsed, 3),
                source_digest_recorded=source is not None, sources_unchanged_on_disk=unchanged,
                active_throughout=active, initial_files=initial, samples=sum(p["samples"] for p in phases),
                saves=saves, slowest_save_seconds=max(p["slowest_observation_seconds"] or 0 for p in phases),
                cpu_seconds=round(cpu, 4), percent_one_core=round(cpu * 100 / elapsed, 3),
                peak_sampled_rss_bytes=max(p["peak_sampled_rss_bytes"] for p in phases),
                peak_sampled_data_bytes=max(p["peak_sampled_data_bytes"] for p in phases),
                final_data_bytes=phases[-1]["final_data_bytes"], limitations=limits)


def summary(row, n, *, integral=False):
    """Check feasibility of nearest-rank percentiles without inventing missing observations."""
    require(count(n, 1) and count(row["count"], 1) and row["count"] == n
            and all(number(row[k], integer=integral and k != "mean") for k in MEASURES), "summary_count_or_type")
    a, b, mean, median, p95, high = (row[k] for k in MEASURES)
    mid, tail = (n + 1) // 2, math.ceil(n * 0.95)
    require(median <= p95 <= high and max(a, b) <= high and (tail < n or p95 == high)
            and (n > 1 or a == b == median == high) and (n != 2 or (min(a, b) == median and max(a, b) == high)),
            "summary_quantiles")
    low_sum = median * (tail - mid) + p95 * (n - tail) + high
    high_sum = median * mid + p95 * (tail - mid) + high * (n - tail)
    if n >= 2:
        low_sum = max(low_sum, a + b)
        high_sum = min(high_sum, a + b + (n - 2) * high)
    require(low_sum / n - 0.000051 <= mean <= high_sum / n + 0.000051, "summary_mean")


def processes(groups, n):
    """First CPU interval is discarded. GPU and utility processes can come and go."""
    require(groups.keys() == set(GROUPS), "desktop_process_groups")
    for name, group in groups.items():
        mem, cpu = group["working_set_KiB"], group["cpu_percent"]
        required = name in ("main", "renderer", "electron_total")
        if mem is None:
            require(not required and cpu is None, "desktop_process_missing")
            continue
        observed = mem["count"]
        summary(mem, observed)
        intervals = 0 if cpu is None else cpu["count"]
        require(count(intervals) and observed <= n and intervals <= n - 1
                and observed - intervals in (0, 1)
                and (not required or (observed == n and mem["max"] > 0)), "desktop_process_observations")
        if cpu is not None:
            summary(cpu, intervals)
    for field in ("working_set_KiB", "cpu_percent"):
        total = groups["electron_total"][field]
        parts = [groups[k][field] for k in GROUPS[:-1] if groups[k][field] is not None]
        full = [m for m in parts if m["count"] == total["count"]]
        # The producer rounds CPU samples and all means to four decimals.
        tolerance = 0.00051 if field == "cpu_percent" else 0.00026
        combined = sum(m["mean"] * m["count"] for m in parts) / total["count"]
        require(abs(total["mean"] - combined) <= tolerance
                and max(m["max"] for m in parts) <= total["max"] + tolerance
                and total["max"] <= sum(m["max"] for m in parts) + tolerance, "desktop_process_total")
        for key in ("first", "last"):
            lower = sum(m[key] for m in full)
            upper = lower + sum(m["max"] for m in parts if m["count"] != total["count"])
            require(lower - tolerance <= total[key] <= upper + tolerance, "desktop_process_endpoints")
        for key in ("p50", "p95"):
            require(max(m[key] for m in full) <= total[key] + tolerance, "desktop_process_percentiles")


def inventory(row, package, limits):
    require(digest(row["binary_sha256"]), "desktop_executable")
    tree, files, checks = (row.get(k) for k in ("tree_digest", "inventory_files", "inventory_checks"))
    require((tree is None or digest(tree)) and (files is None or count(files, 1))
            and (checks is None or (count(checks) and checks == 3)), "desktop_inventory")
    if None in (tree, files, checks):
        require(package is None, "desktop_inventory_required")
        limits.append("Desktop receipt lacks a complete application tree inventory.")
    if package is None:
        limits.append("No independent portable package report compared.")
        return
    require(package["result"] == "PASS" and package["service_smoke"] == "passed"
            and digest(package["portable_sha256"]) and count(package["files"], 1)
            and count(package["portable_members"], 3)
            and package["portable_members"] == package["files"] + 2
            and row["inventory_files"] == package["files"] + 1
            and row["binary_sha256"] == package["desktop_sha256"]
            and row["tree_digest"] == package["tree_digest"], "desktop_package_match")


def desktop(row, expect=None, package=None):
    require(row["format"] == "agent-blackbox.portable-desktop.v1" and row["status"] == "PASS"
            and row["stage"] == "complete" and not row.get("reason")
            and row["provider_launch_requested"] is False and row["substitutions"] == ["native folder selection"],
            "desktop_status")
    require(isinstance(row.get("soak"), dict), "desktop_soak_missing")
    require(row["checks"] == DESKTOP_CHECKS and count(row["quit_count"]) and row["quit_count"] == 2,
            "desktop_exit_or_recovery")
    limits = ["Electron only. GPU process working set is host RAM. UserData includes the library."]
    inventory(row, package, limits)
    data = row["soak"]
    utc(data["started"])
    seconds, elapsed = data["requested_seconds"], data["elapsed_ms"]
    require(count(seconds, 60) and seconds <= 7200 and (expect is None or seconds == expect)
            and count(elapsed, seconds * 1000) and count(row["elapsed_ms"], elapsed)
            and elapsed <= seconds * 1000 + 30000, "desktop_duration")
    require(data["scope"] == ELECTRON and data["disk_scope"] == DISK
            and all(count(data[k]) and data[k] == v for k, v in (
                ("sample_ms", 15000), ("write_ms", 30000), ("poll_ms", 500))), "desktop_scope")
    n = math.ceil(seconds / 15) + 1
    saves = (seconds + 15) // 30
    require(count(data["samples"]) and data["samples"] == n and count(data["saved"]) and data["saved"] == saves,
            "desktop_save_or_sample_count")
    gaps, latency = data["sample_gap_ms"], data["save_latency_ms"]
    summary(gaps, n - 1, integral=True)
    summary(latency, saves, integral=True)
    observed = gaps["mean"] * (n - 1)
    require(gaps["max"] < 20000 and abs(gaps["first"] - 15000) <= 5000
            and abs(gaps["last"] - (seconds % 15 or 15) * 1000) <= 5000
            and abs(observed - seconds * 1000) <= 5001 and observed <= elapsed + 1, "desktop_sample_gaps")
    require(latency["max"] <= 25000, "desktop_save_timeout")
    user, library = data["user_data_bytes"], data["library_bytes"]
    for disk in (user, library):
        summary(disk, n, integral=True)
        require(count(disk["growth"], -(2**53)) and disk["growth"] == disk["last"] - disk["first"],
                "desktop_disk_growth")
    require(all(user[k] >= library[k] > 0 for k in MEASURES), "desktop_disk_subset")
    processes(data["processes"], n)
    total = data["processes"]["electron_total"]
    return dict(requested_seconds=seconds, observed_seconds=elapsed / 1000, samples=n, saves=saves,
                largest_sample_gap_ms=gaps["max"], p95_save_ms=latency["p95"], slowest_save_ms=latency["max"],
                cpu_intervals=total["cpu_percent"]["count"],
                mean_cpu_percent=total["cpu_percent"]["mean"], peak_working_set_KiB=total["working_set_KiB"]["max"],
                final_user_data_bytes=user["last"], final_library_bytes=library["last"],
                user_data_growth_bytes=user["growth"], library_growth_bytes=library["growth"], clean_exits=2,
                inventory_checks=row.get("inventory_checks"), inventory_files=row.get("inventory_files"),
                package_compared=package is not None, limitations=limits)


def synthetic():
    """Small constant observations for parser tests only. Never write test receipts."""
    stamp = "2020-01-01T00:00:00Z"
    phase = dict(workload="periodic writes", elapsed_seconds=20, samples=10, autosaves_observed=2,
                 slowest_observation_seconds=2, p50_observation_seconds=1, p95_observation_seconds=2,
                 initial_data_bytes=5000, peak_sampled_data_bytes=6000, final_data_bytes=5900,
                 cpu_seconds=1, percent_one_core=5, initial_rss_bytes=11000, peak_sampled_rss_bytes=14000,
                 final_rss_bytes=12000, process_peak_rss_to_date_bytes=15000,
                 initial_private_commit_bytes=9000, final_private_commit_bytes=10000)
    service_data = dict(schema="agent-blackbox.acceptance.v1", result="PASS", mode="packaged-interpreter",
                        host={"os": "Windows"}, network_scope=NETWORK, no_faults=True, limits=list(SCOPES),
                        stderr_lines=0, source_sha256=None, started_utc=stamp, finished_utc="2020-01-01T00:01:03Z",
                        first_protection_seconds=1, cases=[
                            dict(case="resource_observation", result="PASS", seconds=62),
                            dict(case="shutdown_integrity_and_secret_scan", result="PASS", seconds=0.5)],
                        storage_scan=dict(files=4, databases=2, rows=51, decompressed_blocks=17),
                        soak=dict(requested_seconds=60, initial_files=11, active_throughout=True, writes_verified=6,
                                  phases=[phase.copy() for _ in range(3)]))

    def constant(n, value):
        return dict(count=n, **dict.fromkeys(MEASURES, value))

    groups = {name: dict(working_set_KiB=constant(5, value), cpu_percent=constant(4, value / 1000))
              for name, value in (("main", 3000), ("renderer", 2000), ("electron_total", 5000))}
    for name in ("gpu", "other"):
        groups[name] = dict(working_set_KiB=None, cpu_percent=None)
    stats = dict(requested_seconds=60, started=stamp, elapsed_ms=60030, poll_ms=500, sample_ms=15000,
                 write_ms=30000, scope=ELECTRON, disk_scope=DISK, saved=2, samples=5, processes=groups,
                 sample_gap_ms=constant(4, 15000), save_latency_ms=constant(2, 500),
                 user_data_bytes=dict(constant(5, 20000), growth=0), library_bytes=dict(constant(5, 8000), growth=0))
    app = dict(format="agent-blackbox.portable-desktop.v1", status="PASS", stage="complete",
               substitutions=["native folder selection"], provider_launch_requested=False, quit_count=2,
               checks=DESKTOP_CHECKS.copy(), binary_sha256="a" * 64, tree_digest="b" * 64,
               inventory_checks=3, inventory_files=152, soak=stats, elapsed_ms=75000)
    pkg = dict(result="PASS", service_smoke="passed", files=151, portable_members=153,
               desktop_sha256="a" * 64, tree_digest="b" * 64, portable_sha256="c" * 64)
    return service_data, app, pkg


def self_test():
    svc, app, package = synthetic()
    require(service(svc, 60)["saves"] == 6 and desktop(app, 60, package)["saves"] == 2,
            "synthetic_positive")
    legacy = {k: v for k, v in app.items() if k not in ("tree_digest", "inventory_files", "inventory_checks")}
    require(desktop(legacy)["package_compared"] is False and len(desktop(legacy)["limitations"]) >= 3,
            "legacy_disclosure")
    # Non-multiple of 15 s. One group appears late, another only at the first
    # memory sample. Cache shrinkage can coexist with a growing library.
    def series(values):
        if not values:
            return None
        ordered = sorted(values)
        n = len(values)
        return dict(count=n, first=values[0], last=values[-1], mean=round(sum(values) / n, 4),
                    p50=ordered[math.ceil(n / 2) - 1], p95=ordered[math.ceil(n * 0.95) - 1], max=ordered[-1])

    varied = deepcopy(app)
    obs = varied["soak"]
    obs.update(requested_seconds=61, elapsed_ms=61020, samples=6,
               sample_gap_ms=series([15000, 15000, 14990, 15010, 1005]),
               user_data_bytes=dict(series([21000, 21010, 20500, 19900, 19980, 20000]), growth=-1000),
               library_bytes=dict(series([8100, 8200, 8200, 8300, 8300, 8500]), growth=400))
    memory = {"main": [1000] * 6, "renderer": [2010, 2020, 2011, 2024, 2029, 2030],
              "gpu": [None, 64, None, 256, 20, 512], "other": [80, None, None, None, None, None]}
    memory["electron_total"] = [sum(v or 0 for v in row) for row in zip(*memory.values())]
    for key, values in memory.items():
        obs["processes"][key] = dict(working_set_KiB=series([v for v in values if v]),
                                     cpu_percent=series([v / 1000 for v in values[1:] if v]))
    require(desktop(varied, 61, package)["cpu_intervals"] == 5, "sparse_groups")
    rejected = 0

    def reject(fn, *args):
        nonlocal rejected
        try:
            fn(*args)
        except Invalid:
            rejected += 1
        else:
            raise Invalid("self_test_missed_mutation")

    def mutate(target, fn, pairs):
        for path, value in pairs:
            copy = branch = deepcopy(target)
            *keys, last = path.split(".")
            for key in keys:
                branch = branch[int(key) if key.isdigit() else key]
            branch[int(last) if last.isdigit() else last] = value
            reject(fn, copy)

    reject(service, svc, 61)
    reject(desktop, app, 61)
    reject(desktop, legacy, 60, package)
    reject(desktop, dict(app, tree_digest=None), 60, package)
    for blob in (b'{"status":1,"status":2}', b'{"n":NaN}', b'{"n":1e999}', b'[]', b' ' * (MAX_BYTES + 1)):
        reject(parse, blob)
    reject(service, dict(svc, cleanup_warning="TimeoutError"))
    reject(service, dict(svc, cleanup_observation={"forced_by_harness": True}))
    mutate(svc, service, (
        ("result", "FAIL"), ("mode", "desktop"), ("network_scope", SOURCE_GUARD), ("limits", []),
        ("source_sha256", "private-fixture"), ("stderr_lines", False), ("cases.1.result", "FAIL"),
        ("cases.0.seconds", 59), ("finished_utc", svc["started_utc"]), ("soak.active_throughout", 1),
        ("soak.writes_verified", 5), ("soak.phases.1.percent_one_core", 5.1), ("soak.phases.0.samples", 2),
        ("soak.phases.0.elapsed_seconds", 19.9), ("soak.phases.2.peak_sampled_data_bytes", 1000),
        ("soak.phases.0.peak_sampled_rss_bytes", 10000), ("soak.phases.1.p95_observation_seconds", 3),
        ("soak.phases.1.process_peak_rss_to_date_bytes", 14100), ("storage_scan.decompressed_blocks", 11),
    ))
    mutate(app, lambda row: desktop(row, 60, package), (
        ("status", "FAIL"), ("stage", "protect"), ("provider_launch_requested", 0), ("quit_count", 1),
        ("checks.9", "skipped"), ("checks.14", "skipped"), ("binary_sha256", "d" * 64),
        ("tree_digest", "d" * 64), ("inventory_checks", 2), ("inventory_files", 151), ("elapsed_ms", 59000),
        ("soak.scope", "other"), ("soak.disk_scope", "other"), ("soak.saved", True), ("soak.samples", 4),
        ("soak.elapsed_ms", 59999), ("soak.write_ms", 1000), ("soak.sample_gap_ms.count", 3),
        ("soak.save_latency_ms.max", 27000), ("soak.save_latency_ms.p95", 400),
        ("soak.processes.electron_total.cpu_percent.count", 5),
        ("soak.processes.main.working_set_KiB.mean", 100), ("soak.processes.renderer.cpu_percent", None),
        ("soak.user_data_bytes.growth", 2), ("soak.library_bytes", dict(app["soak"]["user_data_bytes"],
                                                                    first=30000, max=30000, growth=-10000)),
    ))
    mutate(varied, desktop, (
        ("soak.processes.gpu.cpu_percent", None), ("soak.processes.gpu.working_set_KiB", None),
        ("soak.sample_gap_ms.last", 14000), ("soak.library_bytes.growth", -400),
        ("soak.processes.main.cpu_percent", series([2] * 5)),
        ("soak.library_bytes", dict(series([30000] * 6), growth=0)),
    ))
    mutate(package, lambda row: desktop(app, 60, row), (
        ("result", "FAIL"), ("service_smoke", "missing"), ("files", False), ("portable_members", 152),
        ("desktop_sha256", "b" * 64), ("tree_digest", "a" * 64), ("portable_sha256", "invalid"),
    ))
    return dict(schema=FORMAT, result="PASS", scope="In-memory synthetic checks only.", rejected_mutations=rejected)


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # argparse's default diagnostic can contain an untrusted path or other private input.
        raise Invalid("arguments")


def review(argv):
    parser = Parser(prog="verify_soak.py", description=__doc__, allow_abbrev=False,
                    formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("reports", type=Path, nargs="*", help="service.json desktop.json, in that order")
    parser.add_argument("--service", type=Path)
    parser.add_argument("--desktop", type=Path)
    parser.add_argument("--package-report", type=Path, help="compare the desktop to a trusted portable package report")
    parser.add_argument("--expect-seconds", type=int, help="require each supplied test's requested duration")
    parser.add_argument("--self-test", action="store_true", help="run only synthetic in-memory mutation checks")
    opts = parser.parse_args(argv)
    if opts.self_test:
        require(not opts.reports and not (opts.service or opts.desktop or opts.package_report)
                and opts.expect_seconds is None, "arguments")
        return self_test()
    if opts.reports:
        require(len(opts.reports) == 2 and not (opts.service or opts.desktop), "arguments")
        opts.service, opts.desktop = opts.reports
    require((opts.service or opts.desktop) and (not opts.package_report or opts.desktop)
            and (opts.expect_seconds is None or count(opts.expect_seconds, 1)), "arguments")
    hashes = {}
    result = dict(schema=FORMAT, result="PASS", receipt_sha256=hashes,
                  scope="Reported measurements only. No authentication, provider run or network isolation verified.")
    if opts.service:
        row, hashes["service"] = read(opts.service)
        result["service"] = service(row, opts.expect_seconds)
    if opts.desktop:
        package = None
        if opts.package_report:
            package, hashes["package_report"] = read(opts.package_report)
        row, hashes["desktop"] = read(opts.desktop)
        result["desktop"] = desktop(row, opts.expect_seconds, package)
    return result


def main():
    try:
        report = review(sys.argv[1:])
    except Invalid as exc:
        report = dict(schema=FORMAT, result="FAIL", reason=str(exc))
    except (AttributeError, IndexError, KeyError, OSError, OverflowError, RecursionError, RuntimeError,
            TypeError, ValueError):
        report = dict(schema=FORMAT, result="FAIL", reason="unreadable_or_incomplete_receipt")
    print(json.dumps(report, indent=2, allow_nan=False))
    return 0 if report["result"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
