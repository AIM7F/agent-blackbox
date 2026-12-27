"""Check one automated offline Session 0 first-use trial, without launching anything.

    python -I -B acceptance/verify_sandbox_window.py --package-report package.json --lab lab.json first-use.json

Defaults to 0.1.3. Pass --version 0.1.4 before --package-report for the later build.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

if __package__:
    from . import verify_first_use as first
else:
    sys.path.insert(0, str(Path(__file__).absolute().parent))
    import verify_first_use as first


SCHEMA = "agent-blackbox.sandbox-window-review.v1"
LAB_SCHEMA = "agent-blackbox.window-lab.v1"
LAB_FIELDS = set("""schema network stopped offline_start offline_end session nonce_sha256
                    exercise_sha256 package_sha256 exit_code started finished""".split())
MOVE_RECEIPT_SHA256 = "8fc72e9df50261450a1c00944fb7e142655bfbcb311408306acd02c1cffb7e64"
require = first.require


def utc(value):
    require(type(value) is str and re.fullmatch(
        r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,7})?(?:Z|\+00:00)", value, re.ASCII), "utc_time")
    return datetime.fromisoformat(value)


def bound_inputs(package_bytes, lab_bytes, exercise_bytes, *, version, schema, fields):
    """Validate common lab fields without confusing two different exercises."""
    require(version in ("0.1.3", "0.1.4"), "unsupported_version")
    for raw in (package_bytes, exercise_bytes):
        require(type(raw) is bytes and not raw.startswith(b"\xef\xbb\xbf") and b"\r" not in raw, "lf_utf8")
    package, lab, exercise = map(first.parse, (package_bytes, lab_bytes, exercise_bytes))
    require(lab.keys() == fields and lab["schema"] == schema, "lab_fields")
    require(lab["session"] == "guest-local-system" and lab["network"] == "Disable" and
            all(lab[k] is True for k in ("stopped", "offline_start", "offline_end")), "offline_session")
    require(type(lab["exit_code"]) is int and lab["exit_code"] == 0, "exit_code")
    digests = {"package_report": sha256(package_bytes).hexdigest(), "lab": sha256(lab_bytes).hexdigest(),
               "exercise": sha256(exercise_bytes).hexdigest()}
    require(lab["package_sha256"] == digests["package_report"] and
            lab["exercise_sha256"] == digests["exercise"], "receipt_digest")
    if version == "0.1.4":
        require(digests["package_report"] == MOVE_RECEIPT_SHA256, "unrecognized_package_receipt")
    marker = lab["nonce_sha256"]
    require(type(marker) is str and re.fullmatch("[0-9a-f]{64}", marker) and marker != "0"*64
            and marker == exercise["nonce_sha256"] and marker not in digests.values(), "run_marker")
    return package, lab, exercise, digests


def verify(package_bytes, lab_bytes, exercise_bytes, *, version="0.1.3"):
    """Bind exact file bytes before sharing the ordinary trial's field checks."""
    package, lab, exercise, digests = bound_inputs(
        package_bytes, lab_bytes, exercise_bytes, version=version, schema=LAB_SCHEMA, fields=LAB_FIELDS)
    require(exercise["format"] == "agent-blackbox.sandbox-window.v1" and
            exercise["exercise"] == "agent-blackbox.first-use.v1" and
            exercise["context"] == "offline-session-zero", "exercise_scope")
    # Preserve the input. Unknown fields still reach the strict shared validator.
    shared = exercise.copy()
    shared["format"] = shared.pop("exercise")
    del shared["context"], shared["nonce_sha256"]
    metrics = first.verify(package, shared, version=version)
    elapsed = utc(lab["finished"]) - utc(lab["started"])
    require(elapsed >= timedelta(milliseconds=metrics["elapsed_ms"]), "lab_duration")
    return {
        "schema": SCHEMA, "result": "PASS", "version": package["version"],
        "session": "guest-local-system", "context": "offline-session-zero",
        "exercise": "agent-blackbox.first-use.v1", "interactive_user_verified": False,
        "offline_boundaries": True, "guest_stopped": True, "same_run_marker": True,
        "receipt_sha256": digests,
        **{key: metrics[key] for key in ("checks", "inventory_files", "inventory_checks", "quit_count",
                                         "provider_launch_requested", "executable_and_tree_match",
                                         "elapsed_ms", "first_use")},
        "scope": "Automated portable desktop exercise in offline Windows Sandbox, LocalSystem Session 0 only.",
        "limits": [
            "This is not an ordinary signed-in user trial, an installer test or a human usability measurement.",
            "The folder and Markdown pickers were substituted. Timings exclude installation.",
            "Receipt consistency cannot prove authenticity, prevent replay of a complete set or monitor network traffic.",
        ],
    }


def read_inputs(argv):
    require(len(argv) == 5 and argv[0] == "--package-report" and argv[2] == "--lab"
            and all(v and not v.startswith("-") for v in (argv[1], argv[3], argv[4])), "arguments")
    files = [Path(argv[i]) for i in (1, 3, 4)]
    require(len({p.absolute() for p in files}) == 3, "distinct_inputs")
    return tuple(first.read(p) for p in files)


def review(argv):
    version = "0.1.3"
    if len(argv) >= 2 and argv[0] == "--version":
        version, argv = argv[1], argv[2:]
    require(version in ("0.1.3", "0.1.4"), "unsupported_version")
    return verify(*read_inputs(argv), version=version)


def render(schema, reviewer, argv):
    try:
        result = reviewer(sys.argv[1:] if argv is None else argv)
    except first.Invalid as exc:
        result = {"schema": schema, "result": "FAIL", "reason": str(exc)}
    except (AttributeError, KeyError, OSError, OverflowError, RuntimeError, TypeError, ValueError):
        result = {"schema": schema, "result": "FAIL", "reason": "unreadable_input"}
    print(json.dumps(result, indent=2, allow_nan=False))
    return int(result["result"] != "PASS")


def main(argv=None):
    return render(SCHEMA, review, argv)


if __name__ == "__main__":
    raise SystemExit(main())
