"""Run the current Windows build in a fresh, network-disabled Windows Sandbox.

An opt-in local check for the Windows Sandbox CLI. This script has no code path
for installing the product, changing network settings or stopping other guests
on the host. The disposable guest receives build files and test code only.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time
import uuid
import xml.etree.ElementTree as ET

HERE = Path(__file__).resolve().parent
RELEASE = HERE.parent / "release"
WSB = Path(os.getenv("LOCALAPPDATA", "")) / "Microsoft/WindowsApps/wsb.exe"


def digest(file: Path):
    if file.is_symlink() or not file.is_file() or file.stat().st_nlink != 1:
        raise ValueError("Expected one local regular file")
    with file.open("rb") as source:
        return file_digest(source, "sha256").hexdigest()


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def command(*args: str, timeout=80):
    done = subprocess.run([str(WSB), *args, "--raw"], capture_output=True, stdin=subprocess.DEVNULL,
                          timeout=timeout, creationflags=subprocess.CREATE_NO_WINDOW, shell=False)
    output = (done.stdout + done.stderr).decode("utf-8-sig", errors="replace").strip()
    if done.returncode:
        # Never record host contexts, object identifiers or console text.
        codes = re.findall(r"0x[0-9A-Fa-f]+", output)
        raise RuntimeError(f"Sandbox {args[0]} exited {done.returncode} {','.join(codes)}")
    return output


def is_running(guest_id):
    listing = json.loads(command("list", timeout=15))
    return any(guest_id in json.dumps(entry).lower() for entry in listing["WindowsSandboxEnvironments"])


def configuration(incoming, outgoing, nonce, memory=2304):
    config = ET.Element("Configuration")
    for key in ("Networking", "AudioInput", "VideoInput", "ClipboardRedirection", "PrinterRedirection", "VGpu"):
        ET.SubElement(config, key).text = "Disable"
    ET.SubElement(config, "MemoryInMB").text = str(memory)
    shares = ET.SubElement(config, "MappedFolders")
    for folder, name, readonly in ((incoming, "ABXInput", "true"), (outgoing, "ABXResult", "false")):
        share = ET.SubElement(shares, "MappedFolder")
        ET.SubElement(share, "HostFolder").text = str(folder)
        ET.SubElement(share, "SandboxFolder").text = "C:\\" + name
        ET.SubElement(share, "ReadOnly").text = readonly
    cmd = (r"powershell.exe -NoLogo -NoProfile -NonInteractive -WindowStyle Hidden "
           r"-ExecutionPolicy RemoteSigned -File C:\ABXInput\guest.ps1 -Nonce " + nonce)
    ET.SubElement(ET.SubElement(config, "LogonCommand"), "Command").text = cmd
    return ET.tostring(config, encoding="unicode")


def read_receipt(file: Path, nonce):
    if file.is_symlink() or not file.is_file() or file.stat().st_nlink != 1 or file.stat().st_size > 65536:
        return None
    try:
        obj = json.loads(file.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, ValueError):
        return None
    if not isinstance(obj, dict) or obj.get("nonce_sha256") != sha256(nonce.encode()).hexdigest():
        return None
    return obj


def stage(work, nonce, include_units=False):
    if not work.is_absolute() or work.drive.startswith("\\") or ".." in work.parts:
        raise ValueError("Use a new local folder.")
    for parent in work.parents:
        if parent.is_symlink() or parent.is_junction():
            raise ValueError("Use a local path without reparse points.")
    work.mkdir(parents=True, exist_ok=False, mode=0o700)
    incoming = work / "input"
    outgoing = work / "output"
    for folder in (incoming, outgoing):
        folder.mkdir(mode=0o700)
    version = json.loads((HERE.parent / "package.json").read_text(encoding="utf-8"))["version"]
    prefix = f"Agent-Blackbox-{version}-x64-"
    names = {
        "setup.exe": RELEASE / (prefix + "Setup.exe"),
        "portable.zip": RELEASE / (prefix + "Portable.zip"),
        **{name: HERE / name for name in ("guest.ps1", "guest_ui.ps1", "guest_offline.py", "guest_records.py",
                                         "guest_payload.py")},
    }
    evidence = {}
    for name, source in names.items():
        expected = digest(source)
        path = incoming / name
        shutil.copyfile(source, path)
        if digest(path) != expected:
            raise ValueError("Staged input mismatch")
        evidence[name] = expected
    evidence["binary"] = digest(RELEASE / "win-unpacked" / "Agent Blackbox.exe")
    evidence["runtime"] = digest(RELEASE / "win-unpacked/resources/runtime/python.exe")
    if include_units:
        if __package__:
            from .guest_tests import stage_inputs
        else:
            from guest_tests import stage_inputs
        evidence.update(stage_inputs(incoming))
    (incoming / "build.json").write_text(json.dumps(evidence), encoding="ascii")
    (incoming / "nonce.txt").write_text(nonce, encoding="ascii")
    return incoming, outgoing, evidence


def existing_login(guest_id, nonce, outgoing, startup):
    """Probe only the WDAG desktop we just connected. Dispatch setup at most once."""
    base = ["exec", "--id", guest_id, "--run-as", "ExistingLogin", "--command"]
    line = (r"powershell.exe -NoLogo -NoProfile -NonInteractive -WindowStyle Hidden "
            r"-ExecutionPolicy RemoteSigned -File C:\ABXInput\guest.ps1 -Nonce " + nonce)
    for attempt in range(12):
        if not is_running(guest_id):
            raise RuntimeError("Test guest exited before a user session was available.")
        try:
            command(*base, line + " -ProbeDesktop", timeout=22)
        except (RuntimeError, subprocess.TimeoutExpired):
            pass  # Still require a receipt even if exec itself returned success.
        ready = read_receipt(outgoing / "ready.json", nonce)
        if ready and ready.get("stage") == "desktop-ready" and ready.get("result") == "READY":
            return subprocess.Popen([str(WSB), *base, line, "--raw"], stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    startupinfo=startup, shell=False)
        if attempt != 11:
            time.sleep(4)
    raise RuntimeError("Offline foreground guest profile could not be verified. Setup was not requested.")


def exercise(work, seconds, session_zero=False, include_units=False, active_desktop=False):
    if session_zero and active_desktop:
        raise ValueError("Choose a single guest identity.")
    nonce = uuid.uuid4().hex
    guest_id = str(uuid.uuid4())
    incoming, outgoing, hashes = stage(work, nonce, include_units)
    config = configuration(incoming, outgoing, nonce)
    if session_zero or active_desktop:
        xml = ET.fromstring(config)
        xml.remove(xml.find("LogonCommand"))
        config = ET.tostring(xml, encoding="unicode")
    proof = {"started": now(), "artifacts": hashes, "result": "INCOMPLETE", "network": "Disable",
             "input_read_only": True, "output": "separate new directory", "stopped": False, "stages": []}
    proof["session"] = "guest-local-system" if session_zero else "guest-desktop"
    proof["entry"] = "existing-login" if active_desktop else ("session-zero" if session_zero else "logon")
    proof["units_requested"] = include_units
    if is_running(guest_id):
        raise RuntimeError("Unexpected existing sandbox ID.")
    created = False
    try:
        print(now(), "Starting a new offline Windows Sandbox", flush=True)
        created = True
        raw = command("start", "--id", guest_id, "--config", config, timeout=150)
        if json.loads(raw).get("Id", "").lower() != guest_id or not is_running(guest_id):
            raise RuntimeError("Could not identify the newly created test sandbox.")
        # A desktop connection is required by the Sandbox CLI for the guest's
        # WDAGUtilityAccount session. Connect only to the nonce-bound new guest.
        start = subprocess.STARTUPINFO()
        start.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        start.wShowWindow = subprocess.SW_HIDE
        action = ["connect", "--id", guest_id]
        if session_zero:
            # Guest LocalSystem is an alternate test environment for headless
            # CI. Never launch the command directly or request host privilege.
            action = ["exec", "--id", guest_id, "--run-as", "System", "--command",
                      r"powershell.exe -NoLogo -NoProfile -NonInteractive "
                      r"-ExecutionPolicy RemoteSigned -File C:\ABXInput\guest.ps1 -SessionZero -Nonce " + nonce]
        desktop = subprocess.Popen([str(WSB), *action, "--raw"],
                                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, startupinfo=start, shell=False)
        if active_desktop:
            # LogonCommand was removed. The readiness probe never invokes the installer.
            worker = existing_login(guest_id, nonce, outgoing, start)
            proof["ready"] = read_receipt(outgoing / "ready.json", nonce)
        else:
            worker = desktop
        end = time.monotonic() + seconds
        login = time.monotonic() + 100
        while time.monotonic() < end:
            state = read_receipt(outgoing / "state.json", nonce)
            if state and (not proof["stages"] or state["stage"] != proof["stages"][-1]):
                proof["stages"].append(state["stage"])
                print(now(), "Guest phase:", state["stage"], flush=True)
            result = read_receipt(outgoing / "result.json", nonce)
            if result:
                core = read_receipt(outgoing / "offline.json", nonce)
                proof["guest"] = result
                proof["offline_service"] = core
                phases = ("installed", "reinstalled" if session_zero else "portable")
                proof["payload"] = {p: read_receipt(outgoing / f"payload-{p}.json", nonce) for p in phases}
                payload_ok = all(item and item.get("phase") == phase and item.get("result") == "PASS"
                                 and item.get("portable_sha256") == hashes["portable.zip"]
                                 and item.get("desktop_sha256") == hashes["binary"]
                                 for phase, item in proof["payload"].items())
                history_ok = not session_zero
                if session_zero:
                    first = read_receipt(outgoing / "seed.json", nonce)
                    last = read_receipt(outgoing / "reopen.json", nonce)
                    proof["history"] = {"seed": first, "reopen": last}
                    history_ok = (first and last and first.get("verified") is True and last.get("verified") is True
                                  and first.get("binding") == last.get("binding") and first.get("versions", 0) >= 2
                                  and last.get("versions", 0) >= 2)
                units_ok = not include_units
                if include_units:
                    units = read_receipt(outgoing / "unit.json", nonce)
                    proof["unit_suite"] = units
                    units_ok = (units and units.get("passed") is True and units.get("tests_run", 0) > 0
                                and units.get("unit_sha256") == hashes["unit.zip"])
                proof["result"] = "PASS" if (
                    result.get("result") == "PASS" and result.get("checks", {}).get("offline_at_start")
                    and result["checks"].get("offline_at_end") and all(result["checks"].values())
                    and core and core.get("passed") is True and core.get("checks")
                    and all(core["checks"].values()) and units_ok and history_ok and payload_ok
                ) else "FAIL"
                break
            if not proof["stages"] and (time.monotonic() >= login or
                                        ((session_zero or active_desktop) and worker.poll() is not None)):
                proof["connect_status"] = worker.poll()
                raise RuntimeError("No signed-in sandbox guest report.")
            time.sleep(1)
        if proof["result"] == "INCOMPLETE":
            raise RuntimeError("Guest acceptance timed out.")
    except Exception as exc:
        proof["error"] = str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__
        print("Incomplete:", proof["error"], flush=True)
    finally:
        if created:
            for attempt in range(2):
                try:
                    if is_running(guest_id):
                        command("stop", "--id", guest_id, timeout=120)
                    proof["stopped"] = not is_running(guest_id)
                    if proof["stopped"]:
                        break
                except Exception:
                    proof["stopped"] = False
        proof["finished"] = now()
        if not proof["stopped"]:
            proof["result"] = "INCOMPLETE"
            print("Check disposal of only this new sandbox:", guest_id, flush=True)
        (work / "report.json").write_text(json.dumps(proof, indent=2), encoding="utf-8")
    print("Guest acceptance:", proof["result"], "Disposed:", proof["stopped"], flush=True)
    return 0 if proof["result"] == "PASS" else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline-sandbox", required=True, action="store_true")
    parser.add_argument("--work", type=Path, required=True, help="A new private path on a local volume")
    parser.add_argument("--timeout", type=int, default=480)
    identity = parser.add_mutually_exclusive_group()
    identity.add_argument("--session-zero", action="store_true",
                          help="Headless test as guest LocalSystem. No desktop or ordinary user claim.")
    identity.add_argument("--existing-login", action="store_true",
                          help="Connect the new guest, verify its interactive WDAG session and dispatch once.")
    parser.add_argument("--unit", action="store_true", help="Verify indexed unit fixtures inside the guest too.")
    args = parser.parse_args()
    if os.name != "nt" or not WSB.is_file():
        parser.error("Requires an existing Windows Sandbox installation and wsb CLI.")
    if shutil.disk_usage(os.environ["SystemRoot"]).free < 4 * 1024**3:
        parser.error("Insufficient host system drive headroom for a Windows Sandbox.")
    raise SystemExit(exercise(args.work, args.timeout, args.session_zero, args.unit, args.existing_login))
