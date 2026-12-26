"""Exercise same-size edits with an intentionally repeated Windows file stamp.

Use the previously verified bundled Python (--packaged-runtime) or run from
the repository. No model, credentials, network calls or process interruptions.
This does not recreate the specific clock or process conditions of a VM.
"""
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
import tempfile
from time import monotonic, sleep

PACKAGED = ["--packaged-runtime"]
ROUNDS = 12
WRITES = 5


def check(ok):
    if not ok:
        raise ValueError


def main():
    report = {"schema": "agent-blackbox.rapid-edits.v1", "result": "FAIL", "stage": "setup",
              "scope": "Windows synthetic fixture with timestamps set back to the first write of each batch."}
    try:
        check(sys.flags.isolated and sys.flags.dont_write_bytecode and os.name == "nt")
        args = sys.argv[1:]
        spaced = args[-1:] == ["--spaced"]
        if spaced:
            args = args[:-1]
        check(args in ([], PACKAGED))
        packaged = args == PACKAGED
        rounds = 1 if spaced else ROUNDS
        folder = Path(sys.executable).parent if packaged else Path(__file__).resolve().parents[1]
        if not packaged:
            sys.path.insert(0, str(folder))
        from blackbox.vault import Vault
        from blackbox.vault_paths import stamp
        sources = folder / "blackbox"
        check(Path(sys.modules[Vault.__module__].__file__).resolve() == sources / "vault.py")
        identity = sha256()
        for path in sorted(sources.rglob("*.py")):
            check(path.resolve(strict=True) == path and not path.is_symlink())
            identity.update(path.relative_to(sources).as_posix().encode() + b"\0")
            identity.update(sha256(path.read_bytes()).digest())
        report.update(mode="packaged-interpreter" if packaged else "source-process",
                      source_sha256=identity.hexdigest(), rounds=rounds, writes_per_round=WRITES,
                      writes=0, identical_stamp_pairs=0, snapshots=0, missing=0, wrong_bytes=0,
                      pagination_matches=0, stable_polls=0)
        if spaced:
            report["delay_between_writes_ms"] = 4000
        report["stage"] = "capture"
        start = monotonic()
        with tempfile.TemporaryDirectory(prefix="abx-short-edits-") as work:
            base = Path(work).resolve(strict=True)
            for i in range(rounds):
                folder = base / f"project{i}"
                folder.mkdir()
                vault = Vault(folder, base / f"vault{i}")
                file = folder / "page.py"
                recorded = []
                previous = None
                for j in range(WRITES):
                    if j and spaced:
                        sleep(4)
                    data = (f"x = {j}\n").encode("ascii")
                    file.write_bytes(data)
                    if not j:
                        reference = file.stat().st_mtime_ns
                    else:
                        os.utime(file, ns=(reference, reference))
                    current = file.stat()
                    check(current.st_mtime_ns == reference and current.st_size == len(data))
                    marker = stamp(current)
                    report["identical_stamp_pairs"] += int(marker == previous)
                    previous = marker
                    report["writes"] += 1
                    snap = vault.capture()
                    if snap is None:
                        report["missing"] += 1
                        continue
                    report["snapshots"] += 1
                    recorded.append(snap)
                    digest = vault.manifest(snap["id"])["page.py"]
                    wrong = digest != sha256(data).hexdigest()
                    with vault.reader() as read:
                        wrong = wrong or read(digest) != data
                    report["wrong_bytes"] += int(wrong)
                pages = [row for page in range(0, WRITES, 2) for row in vault.history(2, offset=page)]
                report["pagination_matches"] += int(pages == recorded[::-1])
                report["stable_polls"] += int(vault.capture() is None)
        report["elapsed_ms"] = round((monotonic() - start) * 1000)
        report["stage"] = "complete"
        if (report["writes"] == report["snapshots"] == rounds * WRITES
                and report["identical_stamp_pairs"] == rounds * (WRITES - 1)
                and report["missing"] == report["wrong_bytes"] == 0
                and report["pagination_matches"] == report["stable_polls"] == rounds):
            report["result"] = "PASS"
    except Exception:
        report["result"] = "FAIL"
    print(json.dumps(report, indent=2))
    return 0 if report["result"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
