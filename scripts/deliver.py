"""Assemble one local Windows review folder without publishing or overwriting files."""
from __future__ import annotations

import argparse
from hashlib import file_digest
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
RELEASE = ROOT / "release"
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "acceptance"))
import verify_delivery as delivery

ENV = os.environ.copy()
for var in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
            "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_CONFIG_PARAMETERS", "GIT_CONFIG_COUNT"):
    ENV.pop(var, None)
ENV.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0",
           GIT_ALLOW_PROTOCOL="file", GIT_NO_LAZY_FETCH="1", GIT_NO_REPLACE_OBJECTS="1",
           PYTHONUTF8="1", NPM_CONFIG_OFFLINE="true", NO_UPDATE_NOTIFIER="1")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def run(*args, cwd=ROOT):
    task = subprocess.run(args, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=ENV,
                          timeout=220, stdin=subprocess.DEVNULL, shell=False)
    require(task.returncode == 0, f"{Path(args[0]).name} did not complete. Check the build instructions.")
    return task.stdout.decode("utf-8-sig").strip()


def git(*args, cwd=ROOT):
    return run("git", "-c", "core.hooksPath=" + os.devnull, "--no-replace-objects", *args, cwd=cwd)


def revision():
    require(git("symbolic-ref", "HEAD") == "refs/heads/main", "Use the reviewed main branch.")
    require(git("rev-parse", "--is-shallow-repository") == "false", "Full history required.")
    require(not git("status", "--porcelain", "--untracked-files=normal"), "Commit reviewed sources first.")
    head = git("rev-parse", "--verify", "HEAD")
    require(re.fullmatch(delivery.OID, head), "Unexpected revision.")
    return head


def checksum(path):
    before = delivery.identity(path.lstat())
    with path.open("rb") as stream:
        require(delivery.identity(os.fstat(stream.fileno())) == before, "Input changed.")
        value = file_digest(stream, "sha256").hexdigest()
    require(delivery.identity(path.lstat()) == before, "Input changed.")
    return value


def history(bundle, proof, head):
    """Verify graph reachability inside a fresh repository without checking out files."""
    git("bundle", "create", str(bundle), "refs/heads/main", "HEAD")
    git("init", "-q", "--bare", "--initial-branch=main", str(proof))
    git("bundle", "verify", str(bundle), cwd=proof)
    git("fetch", "--no-recurse-submodules", "--no-tags", str(bundle),
        "refs/heads/main:refs/heads/main", cwd=proof)
    git("fsck", "--strict", "--full", "--no-progress", cwd=proof)
    require(git("rev-parse", "HEAD", cwd=proof) == head, "History head mismatch.")
    count = git("rev-list", "--count", "HEAD", cwd=proof)
    require(count.isdecimal() and count == git("rev-list", "--count", head), "History count mismatch.")
    return int(count)


def assemble(guest_receipt: Path | None = None, runtime: Path | None = None, *,
             require_guest_units=False, unit_zip: Path | None = None):
    require(not require_guest_units or (guest_receipt is not None and unit_zip is not None),
            "Strict review requires the original --guest-receipt and --unit-zip.")
    require(require_guest_units or unit_zip is None, "Use --require-guest-units with --unit-zip.")
    require(os.name == "nt" and not str(ROOT).startswith("\\\\"), "Use a local Windows checkout.")
    delivery.parents(RELEASE)
    head = revision()
    version = json.loads(git("show", head + ":package.json"))["version"]
    setup, portable, source, bundle = delivery.layout(version)
    dest = RELEASE / ("Agent-Blackbox-" + version)
    require(not os.path.lexists(dest), "Keep the existing delivery. Use a clean output directory.")
    require(shutil.disk_usage(RELEASE).free > 1100 * 1024 ** 2, "Insufficient build disk space.")
    run(sys.executable, "-I", "-B", "acceptance/check_release.py")
    args = ["--runtime-archive", str(runtime.resolve(strict=True))] if runtime else []
    package = json.loads(run(sys.executable, "-I", "-B", "acceptance/check_package.py", "--portable", *args))
    require(package["result"] == "PASS" and package["source"] == "git-index"
            and package["service_smoke"] == "passed" and package["version"] == version,
            "Check the unpacked build and the portable ZIP.")
    run(sys.executable, "-I", "-B", "scripts/check_licenses.py", "--packaged")
    with TemporaryDirectory(dir=RELEASE, prefix=".local-review-") as temporary:
        work = Path(temporary)
        require(work.parent == RELEASE and work.resolve() == work, "Unexpected staging directory.")
        folder = work / "review"
        folder.mkdir(mode=0o700)
        strict = {}
        if guest_receipt:
            checked = work / "package.json"
            checked.write_text(json.dumps(package), encoding="ascii")
        if require_guest_units:
            # Keep all raw VM reports and the Git test fixture outside delivery.
            # The strict verification below binds them to the final source ZIP.
            strict = dict(require_guest_units=True, guest_receipt=guest_receipt,
                          unit_zip=unit_zip, package_report=checked)
        elif guest_receipt:
            verified = json.loads(run(sys.executable, "-I", "-B", "acceptance/verify_guest.py",
                                      "--headless", "--require-git", "--package-report",
                                      str(checked), str(guest_receipt.resolve(strict=True))))
            counts = verified.get("unit_counts", {})
            require(verified["result"] == "PASS" and verified.get("unit_result") == "PASS"
                    and verified.get("checks", {}).get("unit_git_fixture") is True
                    and counts.get("planned", 0) > 0
                    and counts["planned"] == counts.get("tests_run") == counts.get("successful")
                    and all(counts.get(key) == 0 for key in ("error_count", "failure_count", "skip_count"))
                    and verified["payload"]["tree_digest"] == package["tree_digest"],
                    "The offline installation receipt does not match these binaries.")
        for name, key in ((setup, "installer_sha256"), (portable, "portable_sha256")):
            src = RELEASE / name
            require(checksum(src) == package[key], "Binary changed before the copy.")
            with src.open("rb") as data, (folder / name).open("xb") as dest_file:
                shutil.copyfileobj(data, dest_file, 2 ** 20)
            require(checksum(folder / name) == package[key] == checksum(src), "Binary copy mismatch.")
        run(sys.executable, "-I", "-B", "scripts/source.py", "--output", str(folder / source))
        count = history(folder / bundle, work / "proof.git", head)
        node = Path(shutil.which("node.exe") or "").resolve(strict=True)
        cli = node.parent / "node_modules/npm/bin/npm-cli.js"
        require(node.is_file() and cli.is_file(), "The standard Windows Node.js and npm installation is required.")
        build = dict(channel="local-review", version=version, tag=None, commit=head, node=run(str(node), "--version"),
                     npm=run(str(node), str(cli), "--version"), python=run(sys.executable, "--version"),
                     lock_sha256=checksum(ROOT / "package-lock.json"))
        with (folder / delivery.BUILD).open("x", encoding="ascii", newline="\n") as output:
            output.write(json.dumps(build, indent=2) + "\n")
        rows = "".join(f"{checksum(p)}  {p.name}\n" for p in sorted(folder.iterdir(), key=lambda f: f.name))
        with (folder / delivery.SUMS).open("x", encoding="ascii", newline="\n") as output:
            output.write(rows)
        digest = checksum(folder / delivery.SUMS)
        result = delivery.verify(folder, version, head, digest, **strict)
        require(revision() == head and not os.path.lexists(dest), "Changed sources or output destination.")
        require(RELEASE.resolve() == RELEASE and folder.resolve() == folder, "Changed build location.")
        # On Windows rename refuses an existing destination, including an empty directory.
        folder.rename(dest)
    # Check that publication preserved the exact delivery reviewed above.
    # The external raw evidence is deliberately not part of the published directory.
    published = delivery.verify(dest, version, head, digest)
    require(published["sha256sums"] == result["sha256sums"], "Published delivery changed.")
    return {"delivery": result, "commits_in_verified_bundle": count, "checked_guest_payload": bool(guest_receipt),
            "checked_guest_units": "guest_units" in result,
            "source_sha256": checksum(dest / source), "installer_sha256": package["installer_sha256"],
            "portable_sha256": package["portable_sha256"], "tree_digest": package["tree_digest"]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--guest-receipt", type=Path,
                        help="require a matching headless Sandbox proof with Git and zero skipped tests")
    parser.add_argument("--require-guest-units", action="store_true",
                        help="also bind the offline install and Windows suite to all released test inputs")
    parser.add_argument("--unit-zip", type=Path,
                        help="original input/unit.zip for the specified Sandbox report, never distributed")
    parser.add_argument("--runtime-archive", type=Path, help="original embedded Python ZIP if outside TEMP")
    args = parser.parse_args()
    try:
        print(json.dumps(assemble(args.guest_receipt, args.runtime_archive,
                                  require_guest_units=args.require_guest_units, unit_zip=args.unit_zip), indent=2))
    except Exception as error:
        reason = str(error) if type(error) in (ValueError, delivery.Invalid) else type(error).__name__
        print(json.dumps({"result": "FAIL", "reason": reason}))
        sys.exit(1)
