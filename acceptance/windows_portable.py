"""Repeat the 0.1.3 first-use exercise in a fresh, offline Windows Sandbox.

The host launches wsb.exe only. Node, Playwright and the portable executable
run in the disposable guest. No user profile, source tree or installed app is
mapped. The pinned package is a local preview, not a general-purpose launcher.
"""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import time
import uuid
import xml.etree.ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile

if not __package__:
    sys.path.insert(0, str(Path(__file__).absolute().parent))
    import verify_first_use as first
    import verify_sandbox_window as window
    import windows_sandbox as sandbox
    from verify_guest_repeats import read_file
else:
    from . import verify_first_use as first, verify_sandbox_window as window, windows_sandbox as sandbox
    from .verify_guest_repeats import read_file

HERE = Path(__file__).resolve().parent
PACKAGE = HERE.parent / "docs/acceptance-results/windows-archive-package.json"
NODE = "3602f2bb1a10f2cbab4c36886218a33c1ab3db87290e73b033c46c77147d0237"
PACKAGE_SHA = "bcde25eff9e2a674edfa5a3cdfe9c372a7022f7d3e86c103d6f9437040b31452"
DRIVER = {
    "first_use.cjs": "a43761e0570d92b1f58c83b03cb78678ee41706ec312ae2d8ef518ebf8e8c4dd",
    "portable_desktop.cjs": "bdb618f7b272f4540ccd8a88d529cef74fde727fdf8111b96cbe335bc35f5911",
    "guest_window.ps1": "16d0e5e949ce852adc6b93d01b5c10e683015152b44b6d20dac192c583e9caf5",
}
# Windows npm ci with the locked Playwright 1.66.1. Check the complete
# relative name set before reading files, then every byte before staging.
TOOLKIT = {
    "playwright": (60, "127b95b1d87a468429beaa7822fca2c4dd370fa22eca0188d069861637a81244",
                   "674d6a2c048e9af5f35c1c386910594eb565ea4aefc5d208de0cba54663ef81c"),
    "playwright-core": (125, "49daae7ada5a547cad9d41c483eeb3a1d496a32b6cabbdc4152c69257b0d4cf2",
                        "86434eaba4f1877e0de3b98ab817834728e138ccda42d5733b01314e3da43de0"),
    "@playwright/test": (11, "276fc3fb612802b62616c0a67b0d55f37741a14699f40b4c38deff906b81462d",
                         "f49ce5038b08ae2b5e48e5db7b8288fc9aaa1a3d25ce151da5d6e9fc0d452a24"),
}
MIB = 1024 * 1024


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def local(path: Path):
    check(path.is_absolute() and ".." not in path.parts and not path.drive.startswith("\\")
          and not str(path).startswith("//"), "Use an absolute local path.")
    if os.name == "nt":
        import ctypes
        drive = ctypes.WinDLL("kernel32.dll", winmode=0x800).GetDriveTypeW
        drive.argtypes = [ctypes.c_wchar_p]
        drive.restype = ctypes.c_uint
        check(not os.path.isreserved(path) and drive(path.anchor) == 3, "A fixed local drive is required.")


def directory(path):
    for part in (*reversed(path.parents), path):
        info = part.lstat()
        check(stat.S_ISDIR(info.st_mode) and not getattr(info, "st_file_attributes", 0) & (
            stat.FILE_ATTRIBUTE_REPARSE_POINT | stat.FILE_ATTRIBUTE_OFFLINE | 0x40000 | 0x400000),
            "A redirected folder is not allowed.")
    return info.st_dev, info.st_ino


def guest_script(name):
    raw = read_file(HERE / name, Path(name).suffix, 256 * 1024).replace(b"\r\n", b"\n")
    check(sha256(raw).hexdigest() == DRIVER[name], "The first-use harness changed.")
    return raw


def mapped_folders(work, incoming, outgoing):
    return tuple(directory(folder) for folder in (work, incoming, outgoing))


def module_files(root: Path, module: str):
    count, index, expected = TOOLKIT[module]
    pending = [root / module]
    names = []
    budget = 400
    while pending:
        folder = pending.pop()
        directory(folder)
        for path in folder.iterdir():
            budget -= 1
            info = path.lstat()
            check(budget > 0 and not stat.S_ISLNK(info.st_mode)
                  and not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT,
                  "Unexpected tool layout.")
            if stat.S_ISDIR(info.st_mode):
                pending.append(path)
            else:
                names.append(path.relative_to(root).as_posix())
    names.sort()
    check(len(names) == count and sha256(("\n".join(names) + "\n").encode()).hexdigest() == index,
          "Use the exact locked Playwright packages.")
    payload, total, manifest = {}, 0, sha256()
    for name in names:
        path = root / name
        content = read_file(path, path.suffix, 6 * MIB)
        total += len(content)
        check(total <= 24 * MIB, "Unexpected tool size.")
        payload[name] = content
        manifest.update(f"{name} {sha256(content).hexdigest()}\n".encode())
    check(manifest.hexdigest() == expected, "Tool checksum mismatch.")
    return payload


def store(path, raw):
    with path.open("xb") as f:
        f.write(raw)


def encode(obj):
    return (json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()


def prepare(work, node, modules, portable, nonce):
    for path in (work, node, modules, portable):
        local(path)
    directory(work.parent)
    check(not os.path.lexists(work), "Choose an unused output folder.")
    check(modules.name == "node_modules" and node.name == "node.exe", "Check the selected tools.")
    package = read_file(PACKAGE, ".json", 8192)
    check(sha256(package).hexdigest() == PACKAGE_SHA and first.parse(package) == first.SUMMARY_PACKAGE,
          "Unexpected package record. Use the reviewed UTF-8 file with LF endings.")
    work.mkdir(mode=0o700)
    incoming, outgoing = work / "input", work / "output"
    for folder in (incoming, outgoing):
        folder.mkdir(mode=0o700)
    owners = mapped_folders(work, incoming, outgoing)
    for src, name, size, digest in ((node, "node.exe", 160 * MIB, NODE),
                                    (portable, "portable.zip", 200 * MIB, first.SUMMARY_PACKAGE["portable_sha256"])):
        raw = read_file(src, Path(name).suffix, size)
        check(sha256(raw).hexdigest() == digest, "Check the Node or portable ZIP version.")
        store(incoming / name, raw)
        del raw
    with ZipFile(incoming / "tools.zip", "x", compression=ZIP_DEFLATED, compresslevel=1) as kit:
        for module in TOOLKIT:
            for name, content in module_files(modules, module).items():
                kit.writestr("src/node_modules/" + name, content)
        for name in ("portable_desktop.cjs", "first_use.cjs"):
            kit.writestr("src/acceptance/" + name, guest_script(name))
    store(incoming / "guest_window.ps1", guest_script("guest_window.ps1"))
    expected = {"tools.zip": sandbox.digest(incoming / "tools.zip"), "node.exe": NODE,
                "portable.zip": first.SUMMARY_PACKAGE["portable_sha256"]}
    listing = encode(expected)
    store(incoming / "inputs.json", listing)
    store(incoming / "nonce.txt", nonce.encode("ascii"))
    expected.update({"inputs.json": sha256(listing).hexdigest(), "guest_window.ps1": DRIVER["guest_window.ps1"],
                     "nonce.txt": sha256(nonce.encode("ascii")).hexdigest()})
    return package, incoming, outgoing, owners, expected


def verify_inputs(work, incoming, outgoing, owners, expected):
    check(mapped_folders(work, incoming, outgoing) == owners and not any(outgoing.iterdir()),
          "Sandbox work folders changed.")
    check({p.name for p in incoming.iterdir()} == expected.keys(), "Unexpected input file.")
    for name, digest in expected.items():
        check(sandbox.digest(incoming / name) == digest, "Sandbox input changed.")


def offline_config(incoming, outgoing, nonce):
    cfg = ET.fromstring(sandbox.configuration(incoming, outgoing, nonce, memory=4096))
    cfg.remove(cfg.find("LogonCommand"))
    check(all(cfg.findtext(k) == "Disable" for k in ("Networking", "VGpu", "AudioInput", "VideoInput",
                                                       "ClipboardRedirection", "PrinterRedirection")),
          "Sandbox isolation is required.")
    mounts = cfg.findall("MappedFolders/MappedFolder")
    check([(f.findtext("HostFolder"), f.findtext("ReadOnly"), f.findtext("SandboxFolder")) for f in mounts]
          == [(str(incoming), "true", r"C:\ABXInput"), (str(outgoing), "false", r"C:\ABXResult")],
          "Unexpected Sandbox mapping.")
    return ET.tostring(cfg, encoding="unicode")


def listed(run):
    entries = json.loads(sandbox.command("list", timeout=15))["WindowsSandboxEnvironments"]
    check(isinstance(entries, list) and all(isinstance(e, dict) and isinstance(e.get("Id"), str)
                                          for e in entries), "Unexpected Sandbox list.")
    return any(e["Id"].lower() == run for e in entries)


def dispose(run, observed):
    # A slow start can create a guest after the CLI reported a timeout.
    # An empty list alone cannot confirm that such a guest was disposed.
    for attempt in range(12):
        try:
            if listed(run):
                observed = True
                sandbox.command("stop", "--id", run, timeout=120)
            if observed and not listed(run):
                return True
        except (OSError, ValueError, KeyError, subprocess.SubprocessError, sandbox.SandboxFailure):
            pass
        if attempt < 11:
            time.sleep(2)
    return False


def complete(receipt, nonce):
    fields = {"result", "nonce_sha256", "session", "offline_start", "offline_end", "exit_code", "stage"}
    return (type(receipt) is dict and receipt.keys() == fields and receipt["result"] == "PASS"
            and receipt["stage"] == "complete" and receipt["session"] == "guest-local-system"
            and receipt["nonce_sha256"] == sha256(nonce.encode("ascii")).hexdigest()
            and receipt["offline_start"] is True and receipt["offline_end"] is True
            and type(receipt["exit_code"]) is int and receipt["exit_code"] == 0)


def execute(options):
    check(os.name == "nt" and options.offline_sandbox, "Opt in to Windows Sandbox.")
    check(not json.loads(sandbox.command("list"))["WindowsSandboxEnvironments"], "Another Sandbox is open.")
    run, nonce = str(uuid.uuid4()), uuid.uuid4().hex
    work = options.work
    package, incoming, outgoing, owners, expected = prepare(work, options.node, options.modules, options.portable, nonce)
    config = offline_config(incoming, outgoing, nonce)
    verify_inputs(work, incoming, outgoing, owners, expected)
    check(not listed(run), "Unexpected Sandbox identifier.")
    started = sandbox.now()
    print("Starting a fresh offline guest", run, flush=True)
    receipt, stopped, owned = None, False, False
    try:
        result = json.loads(sandbox.command("start", "--id", run, "--config", config, timeout=160))
        owned = result.get("Id", "").lower() == run and listed(run)
        check(owned, "Failed to confirm the new guest.")
        cmd = (r"powershell.exe -NoLogo -NoProfile -NonInteractive -ExecutionPolicy RemoteSigned "
               r"-File C:\ABXInput\guest_window.ps1 -Nonce " + nonce)
        sandbox.command("exec", "--id", run, "--run-as", "System", "--command", cmd, timeout=540)
        deadline = time.monotonic() + 540
        while time.monotonic() < deadline:
            check(mapped_folders(work, incoming, outgoing) == owners, "Sandbox work folders changed.")
            if os.path.lexists(outgoing / "finish.json"):
                receipt = first.parse(read_file(outgoing / "finish.json", ".json", 4096))
                break
            if not listed(run):
                break
            time.sleep(1)
    finally:
        # A delayed response to start may still have created our exact UUID.
        # Never use a broad stop command or attach to a pre-existing guest.
        stopped = dispose(run, owned)
        print("Guest disposal confirmed:", stopped, flush=True)
    check(stopped and owned and complete(receipt, nonce), "Incomplete guest trial.")
    check(mapped_folders(work, incoming, outgoing) == owners, "Sandbox work folders changed.")
    exercise = read_file(outgoing / "first-use.json", ".json", 32768)
    lab = dict(schema="agent-blackbox.window-lab.v1", network="Disable", stopped=stopped,
               offline_start=receipt["offline_start"], offline_end=receipt["offline_end"],
               session=receipt["session"], nonce_sha256=receipt["nonce_sha256"],
               exercise_sha256=sha256(exercise).hexdigest(), package_sha256=sha256(package).hexdigest(),
               exit_code=receipt["exit_code"], started=started, finished=sandbox.now())
    lab_bytes = encode(lab)
    report = window.verify(package, lab_bytes, exercise)
    store(work / "window-lab.json", lab_bytes)
    store(work / "review.json", encode(report))
    print("Automated first-use trial:", report["result"], flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline-sandbox", action="store_true", required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--portable", type=Path, required=True)
    parser.add_argument("--node", type=Path, default=Path(r"C:\Program Files\nodejs\node.exe"))
    parser.add_argument("--modules", type=Path, default=HERE.parent / "node_modules")
    try:
        execute(parser.parse_args())
    except Exception as error:
        print("Incomplete trial:", type(error).__name__, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
