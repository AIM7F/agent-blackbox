"""Headless Windows Sandbox only. Validate persistent, usable data across reinstall."""
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import sys


def main():
    root = Path(r"C:\BlackboxExercise")
    inputs = Path(r"C:\ABXInput")
    if (os.name != "nt" or not sys.flags.isolated or Path(__file__) != root / "guest_records.py"
            or os.environ.get("ABX_WSB_SESSION0") != "1"):
        return 2
    meta = json.loads((inputs / "build.json").read_text(encoding="utf-8"))
    helper = root / "guest_offline.py"
    if sha256(helper.read_bytes()).hexdigest() != meta[helper.name]:
        return 2
    sys.path.append(str(root))
    from guest_offline import guest_arguments, require
    runtime, target, nonce_hash, account = guest_arguments()
    require(account == "system-session0" and runtime == root / "Installed/resources/runtime/python.exe")
    require(target.name in {"seed.json", "reopen.json"})
    from blackbox.service import Service
    from blackbox.storage import local_folder
    phase = target.stem
    appdata = local_folder(os.environ["APPDATA"])
    require(appdata.is_relative_to(Path(os.environ["SystemRoot"])))
    data = appdata / "Agent Blackbox" / "Library"
    repo = root / "History Fixture"
    file = repo / "greeting.py"
    original = "print('first version')\n"
    latest = "print('second version')\n"
    note = "Keep this decision across installation"
    if phase == "seed":
        require(not data.exists() and not repo.exists())
        repo.mkdir()
        file.write_bytes(original.encode())
    else:
        require((data / "library.sqlite").is_file() and file.read_bytes() == latest.encode())
        initial = json.loads((target.parent / "seed.json").read_text(encoding="ascii"))
        require(initial["nonce_sha256"] == nonce_hash and initial["verified"])
    store = Service(data)
    try:
        state = store.request("state", {})
        require(not state["interrupted"])
        if phase == "seed":
            require(not state["projects"])
            row = store.request("protect", {"root": str(repo), "agent": "codex", "goal": "Offline exercise"})
            key = row["id"]
            store.request("add_note", {"project": key, "kind": "decision", "text": note})
            file.write_bytes(latest.encode())
            store.request("capture", {"project": key})
        else:
            [row] = state["projects"]
            key = row["id"]
            require(row["active"] and row["root"] == str(repo))
        require(not store.request("runs", {"project": key}))
        versions = store.request("history", {"project": key})
        require(len(versions) >= 2)
        for snap, text in ((versions[0], latest), (versions[-1], original)):
            item = store.request("preview", {"project": key, "snapshot": snap["id"], "path": file.name})
            require(item["after"] == text)
        require(any(event["text"] == note for event in store.request("events", {"project": key})))
        binding = sha256((key + "|" + versions[-1]["id"] + "|" + note).encode()).hexdigest()
        if phase == "reopen":
            require(initial["binding"] == binding)
        proof = dict(phase=phase, nonce_sha256=nonce_hash, binding=binding, versions=len(versions),
                     verified=True, at=datetime.now(timezone.utc).isoformat())
    finally:
        store.close()
    with target.open("x", encoding="ascii") as stream:
        json.dump(proof, stream)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
