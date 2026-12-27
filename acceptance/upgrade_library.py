"""Check a synthetic library across a pinned pair of Windows builds.

The default repeats the historical 57c8240 to audited 0.1.0 check.
The consent-to-summary and summary-to-move transitions exercise a relocated
synthetic checkout. The latter also checks a pre-upgrade backup, a replaced
synthetic profile and saving a separate copy without the original checkout.
No real account, user project, library, GUI or external agent is opened.
"""
import argparse
from contextlib import contextmanager
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path, PurePosixPath
import secrets
import stat
import sys
import tempfile
from typing import NamedTuple
from zipfile import ZipFile

HERE = Path(__file__).absolute().parent
sys.path.insert(0, str(HERE))
from client import Client, require
from run import fingerprint


class Build(NamedTuple):
    version: str
    archive: str
    source: str
    size: int | None = None


# Keep these pins independent of the supplied files. The portable archive
# checksums come from windows-{audit,patch,consent}-package.json and service source
# digests from windows-{audit,patch,consent}-packed.json in docs/acceptance-results.
BASE = Build("0.1.0", "67d295712ec1c22db6434a841a68e9a1d9369edcd3a24ad90232453b836290d2",
             "2b41a043c3d7f28e5322bfae6ba2ffdeea24cca194e4b0d4802021848c73566c")
AUDIT = Build("0.1.0", "fc853e22d13acee22c6070d0cb6a940212ebe3e5e567c26c6a638b6583cca892",
              "5626b34c963c4d698db135556b2ecab6b900d7a06fce2fad83596ea0ff8695b6", 169885797)
PATCH = Build("0.1.1", "29c2474e1f3eb8ba89856c62fd1fa8c41f6a4eb0b782cfada08d41088044394f",
              "a7a88612f1bbcaf8e5aaec52a4f4848f9f893e2dc8d493900bcc471583930c44", 169888331)
CONSENT = Build("0.1.2", "f4fd7eed2091df5502d64350bc2a4dd2af6b40865e7479abc6b434dd9b5755a8",
                "d591cbb934f94e1890912d04270ea6df4767364b488bb0c0493ab25cbf465887", 169891130)
# Independently measured 0.1.3 portable archive and packaged-interpreter sources.
SUMMARY = Build("0.1.3", "b3d26ffea36a247cb1e2d99ac7c1e69631a9fc913f060256f071f60fed8d24b5",
                "39435cf41af52ad6cb6be65e6a773e221fee0b5312d4ef6078bfa8ed43f11d90", 169893230)
# Reviewed 0.1.4 check_package receipt and packaged-interpreter source digest.
MOVE = Build("0.1.4", "41798fd6b7b2490602d752caf302d29aa0b69aff6db1c439638745e53de99eb0",
             "e89cf1e3767d5e4b70870684721f8d6a311168b89acc9ccb6b1095acdca60ad6", 169918040)
TRANSITIONS = {
    "base-to-audit": (BASE, AUDIT), "audit-to-patch": (AUDIT, PATCH),
    "audit-to-consent": (AUDIT, CONSENT), "patch-to-consent": (PATCH, CONSENT),
    "consent-to-summary": (CONSENT, SUMMARY),
    "summary-to-move": (SUMMARY, MOVE),
}
PREFIX = "Agent Blackbox/App/resources/runtime/"


def verified_runtime(archive, expected, directory):
    require(not archive.drive.startswith("\\\\") and archive.resolve(strict=True) == archive, "path")
    info = archive.lstat()
    require(stat.S_ISREG(info.st_mode) and 0 < info.st_size < 200 * 2**20
            and expected.size in (None, info.st_size), "package size")
    with archive.open("rb") as stream:
        require(os.path.samestat(info, os.fstat(stream.fileno())), "identity")
        require(file_digest(stream, "sha256").hexdigest() == expected.archive, "package hash")
        stream.seek(0)
        directory.mkdir()
        with ZipFile(stream) as zipped:
            require(len(zipped.infolist()) == 153, "package inventory")
            for item in zipped.infolist():
                if not item.filename.startswith(PREFIX):
                    continue
                name = item.filename[len(PREFIX):]
                leaf = PurePosixPath(name)
                require(name and leaf.as_posix() == name and not leaf.is_absolute() and ".." not in leaf.parts
                        and not any(c in name for c in (":", "\\")) and not item.is_dir(), "runtime entry")
                target = directory.joinpath(*leaf.parts)
                require(target.resolve().is_relative_to(directory), "target")
                target.parent.mkdir(exist_ok=True, parents=True)
                with target.open("xb") as output:
                    output.write(zipped.read(item))
        stream.seek(0)
        require(file_digest(stream, "sha256").hexdigest() == expected.archive, "package changed")
    require(fingerprint(directory / "blackbox") == expected.source, "runtime digest")
    return directory / "python.exe"


@contextmanager
def session(scope, python, markers, version):
    service = Client(scope, markers, python)
    try:
        state = service.call("state")
        require(state["version"] == version, "runtime version")
        require(not state["interrupted"] and not any(a["available"] for a in state["agents"]), "agent detection")
        yield service, state["projects"]
    finally:
        service.close()
        require(not service.violations and not service.stderr_lines and not service.forced_cleanup, "output")


def verify_pause(app, projects, key, versions, decision):
    require(len(projects) == 1 and projects[0]["id"] == key and not projects[0]["active"]
            and not projects[0]["archived"] and not projects[0]["error"], "paused project")
    require([row["id"] for row in app.call("history", project=key, saved=True)] == versions,
            "paused history changed")
    require(decision in app.call("events", project=key), "earlier decision")


def verify_menu(app, key, version, price):
    view = app.call("preview", project=key, snapshot=version, saved=True, path="Menu.md")
    require(view["after"] == price and view["after_hash"] == sha256(price.encode()).hexdigest(), "prior menu")


def verify_saved_summary(app, key, versions):
    """The ordinary packet and team path must stay closed for a missing checkout."""
    require(app.call("packet", project=key, reject=True) == "root_changed", "live summary")
    require(app.call("team_brief", project=key, saved=True, reject=True) == "root_changed", "team summary")
    view = app.call("packet", project=key, saved=True, target=None, language="en")
    packet = view["packet"]
    require(view.get("saved_only") is True and packet["extensions"] == {"org.agentblackbox.history": "saved-only"}
            and packet["runs"] == [] and packet["target"] is None, "archive scope")
    require(packet["project"]["goal"] == "Cafe revision check"
            and any(event["kind"] == "decision" and event["text"] == "Keep the revised hours."
                    for event in packet["events"]), "archive context")
    require("Saved records only" in view["markdown"] and "Keep the revised hours." in view["markdown"]
            and any("Menu.md" in record["paths"] for record in [packet["snapshot"], *packet["recent_changes"]]),
            "archive content")
    require(json.loads(view["json"]) == packet and "OldNote.md" not in view["json"]
            and "OldNote.md" not in view["markdown"], "archive exclusion")
    inspected = app.call("inspect_packet", text=view["json"], language="zh")
    require(inspected["packet"] == packet and "saved_only" not in inspected
            and "协作队列和当前工程目录的实时状态未知" in inspected["markdown"], "archive round trip")
    history = app.call("history", project=key, saved=True)
    require([row["id"] for row in history] == versions, "archive history changed")


def restore_menu(app, key, version, before, expected_paths, menu):
    ref = dict(project=key, snapshot=version)
    edits = app.call("diff", **ref)
    require(sorted(x["path"] for x in edits) == expected_paths, "selection")
    selected = next(x for x in edits if x["path"] == "Menu.md")
    require(selected["kind"] == "modified" and selected["before"] == sha256(before).hexdigest(), "before")
    request = dict(**ref, paths=["Menu.md"], expected={"Menu.md": selected["before"]})
    require(app.call("restore", reject=True, **request) == "confirmation" and menu.read_bytes() == before,
            "approval")
    restored = app.call("restore", **request, confirmed=True)
    require(restored["restored"] == 1 and restored["backup"]["reason"] == "before-restore", "backup")
    backup, applied = restored["backup"]["id"], restored["snapshot"]["id"]
    require(len({version, backup, applied}) == 3, "version identities")
    return backup, applied


def verify_bound_project(projects, key, profile, *, active):
    require(len(projects) == 1 and projects[0]["id"] == key and projects[0]["agent"] == "codex"
            and projects[0]["profile"] == str(profile) and projects[0]["profile_label"] == "Blue"
            and projects[0]["active"] is active and not projects[0]["archived"] and not projects[0]["error"],
            "profile or protection changed")


def verify_active_upgrade(scope, previous, current, receipt):
    """A second library starts active, with a real backup made by the older service."""
    receipt["stage"] = "old_active_backup"
    profile, folder = scope / "Blue", scope / "Bistro"
    profile.mkdir(parents=True)
    folder.mkdir()
    menu = folder / "Menu.md"
    menu.write_bytes(b"Tea 3")
    with session(scope, previous, [], SUMMARY.version) as (app, projects):
        require(projects == [], "active fixture not empty")
        app.call("add_profile", agent="codex", label="Blue", profile=str(profile))
        row = app.call("protect", root=str(folder), agent="codex", profile=str(profile))
        key, initial = row["id"], row["latest"]["id"]
        verify_bound_project([row], key, profile, active=True)
        menu.write_bytes(b"Tea 8")
        backup, applied = restore_menu(app, key, initial, b"Tea 8", ["Menu.md"], menu)
        require(menu.read_bytes() == b"Tea 3", "old restore")
        verify_menu(app, key, backup, "Tea 8")
    receipt["stage"] = "new_active_backup"
    with session(scope, current, [], MOVE.version) as (app, projects):
        verify_bound_project(projects, key, profile, active=True)
        for version, value in ((initial, "Tea 3"), (backup, "Tea 8"), (applied, "Tea 3")):
            verify_menu(app, key, version, value)
        undo, restored = restore_menu(app, key, backup, b"Tea 3", ["Menu.md"], menu)
        require(menu.read_bytes() == b"Tea 8", "old backup restore")
        verify_menu(app, key, undo, "Tea 3")
        verify_bound_project([app.call("pause", project=key)], key, profile, active=False)
    receipt["checks"].append("active_named_profile_and_pre_upgrade_backup_restored")

    # Move only this fixture's empty directory, while both services are closed.
    # A new directory with the same spelling must not inherit its authority.
    receipt["stage"] = "replaced_profile"
    original = scope / "OriginalBlue"
    profile.rename(original)
    profile.mkdir()
    with session(scope, current, [], MOVE.version) as (app, projects):
        verify_bound_project(projects, key, profile, active=False)
        for method in ("session_directory", "resume"):
            require(app.call(method, project=key, reject=True) == "profile_changed", "replacement accepted")
        verify_bound_project(app.call("state")["projects"], key, profile, active=False)
        verify_menu(app, key, restored, "Tea 8")
        require(not any(profile.iterdir()) and menu.read_bytes() == b"Tea 8", "replacement touched")
    profile.rename(scope / "OtherBlue")
    original.rename(profile)
    with session(scope, current, [], MOVE.version) as (app, projects):
        verify_bound_project(projects, key, profile, active=False)
        verify_bound_project([app.call("resume", project=key)], key, profile, active=True)
        verify_menu(app, key, backup, "Tea 8")
    receipt["checks"].append("replaced_profile_rejected_original_identity_resumed")


def verify_rescue_copy(app, key, snapshot, parent, versions):
    """Recover an older version into an empty sibling, never into the missing checkout."""
    ref = dict(project=key, snapshot=snapshot)
    require(app.call("diff", **ref, reject=True) == "root_changed", "in-place diff")
    require(app.call("resume", project=key, reject=True) == "root_changed", "missing resume")
    parent.mkdir()
    plan = app.call("rescue_preview", **ref, parent=str(parent))
    require(app.call("rescue_save", **ref, proof=plan["proof"], reject=True) == "confirmation"
            and not any(parent.iterdir()), "unconfirmed copy")
    plan = app.call("rescue_preview", **ref, parent=str(parent))
    target = Path(plan["destination"])
    require(target.parent == parent and not any(parent.iterdir()) and plan["snapshot"] == snapshot
            and plan["files"] == 2 and plan["paths"] == ["Menu.md", "sub/Hours.md"]
            and plan["bytes"] == 6 and plan["skipped"] >= 1 and plan["proof"], "rescue plan")
    grant = dict(**ref, proof=plan["proof"], confirmed=True)
    saved = app.call("rescue_save", **grant)
    require(saved == {**plan, "proof": ""} and app.call("rescue_save", **grant, reject=True) == "rescue_stale",
            "copy confirmation")
    require(list(parent.iterdir()) == [target] and sorted(x.name for x in target.iterdir()) ==
            ["Menu.md", "empty", "sub"] and not any((target / "empty").iterdir())
            and [p.name for p in (target / "sub").iterdir()] == ["Hours.md"]
            and (target / "Menu.md").read_bytes() == b"Tea 5"
            and (target / "sub/Hours.md").read_bytes() == b"9", "recovered tree")
    new = app.call("protect", root=str(target), agent="codex")
    require(new["id"] != key and new["active"] and not new["session_linked"]
            and not app.call("events", project=new["id"]) and not app.call("runs", project=new["id"]),
            "separate project")
    verify_menu(app, new["id"], new["latest"]["id"], "Tea 5")
    require([row["id"] for row in app.call("history", project=key, saved=True)] == versions,
            "original history changed")


def trial(files, receipt):
    require(os.name == "nt", "Windows only")
    before, after = TRANSITIONS[files.transition]
    patch_upgrade = before != BASE
    with tempfile.TemporaryDirectory(prefix="abx-transition-") as scratch:
        temp = Path(scratch).resolve(strict=True)
        previous = verified_runtime(files.before.absolute(), before, temp / "old")
        current = verified_runtime(files.after.absolute(), after, temp / "new")
        receipt["stage"] = "fixture"
        scope = temp / "practice"
        folder = scope / "Cafe"
        menu = folder / "Menu.md"
        hours = folder / "sub" / "Hours.md"
        note = folder / "OldNote.md"
        hours.parent.mkdir(parents=True)
        (folder / "empty").mkdir()
        menu.write_bytes(b"Tea 5")
        hours.write_bytes(b"9")
        marker = secrets.token_hex(18)
        note.write_text("DB_PASSWORD=" + "&" + marker, encoding="utf8")
        old_note_sha = sha256(note.read_bytes()).digest()
        receipt["stage"] = "old_capture"
        # Only the original pre-audit version admits the synthetic note.
        with session(scope, previous, [marker], before.version) as (app, projects):
            require(projects == [], "library not empty")
            protected = app.call("protect", agent="codex", root=str(folder), goal="Cafe revision check")
            key = protected["id"]
            first = protected["latest"]["id"]
            regular = ["Menu.md", "sub/Hours.md"]
            visible = regular if patch_upgrade else sorted(regular + ["OldNote.md"])
            require(sorted(app.call("files", project=key, snapshot=first, saved=True)) == visible, "old version")
            menu.write_bytes(b"Tea 7")
            hours.write_bytes(b"10")
            app.call("capture", project=key)
            newer = app.call("history", project=key, limit=1)[0]["id"]
            require(first != newer and app.call("runs", project=key) == [], "old history")
            if patch_upgrade:
                decision = app.call("add_note", project=key, kind="decision", text="Keep the revised hours.")
                paused = app.call("pause", project=key)
                versions = [row["id"] for row in app.call("history", project=key, saved=True)]
                require(versions[0] == newer and first in versions, "earlier history")
                menu.write_bytes(b"Tea 11")
                verify_pause(app, [paused], key, versions, decision)
        receipt["checks"].append("earlier_runtime_saved_two_versions")
        if patch_upgrade:
            receipt["stage"] = "old_paused_reopen"
            with session(scope, previous, [marker], before.version) as (app, projects):
                verify_pause(app, projects, key, versions, decision)
                require(menu.read_bytes() == b"Tea 11", "paused edit")
            receipt["checks"].append("paused_edit_and_decision_survive_earlier_reopen")
        receipt["stage"] = "new_open"
        with session(scope, current, [marker], after.version) as (app, projects):
            if patch_upgrade:
                verify_pause(app, projects, key, versions, decision)
                require(menu.read_bytes() == b"Tea 11", "paused edit at upgrade")
                receipt["checks"].append("upgrade_preserves_pause_history_and_decision")
            else:
                require(len(projects) == 1 and projects[0]["id"] == key and projects[0]["active"], "project")
            ref = dict(project=key, snapshot=first)
            require(sorted(app.call("files", **ref, saved=True)) == regular, "new policy")
            require(app.call("preview", **ref, path="OldNote.md", saved=True, reject=True)
                    == "rescue_unavailable", "excluded note")
            for version, price in ((first, "Tea 5"), (newer, "Tea 7")):
                verify_menu(app, key, version, price)
            if patch_upgrade:
                receipt["checks"].append("prior_versions_read_excluded_note_stays_hidden")
                receipt["stage"] = "resume"
                resumed = app.call("resume", project=key)
                resumed_id = resumed["latest"]["id"]
                require(resumed["active"] and resumed_id not in versions, "resume")
                verify_menu(app, key, resumed_id, "Tea 11")
                receipt["checks"].append("explicit_resume_captures_paused_edit")
            else:
                receipt["checks"].append("old_versions_read_newly_sensitive_note_rejected")
            receipt["stage"] = "review"
            previous_menu = b"Tea 11" if patch_upgrade else b"Tea 7"
            backup, applied = restore_menu(app, key, first, previous_menu, regular, menu)
            require(menu.read_bytes() == b"Tea 5" and hours.read_bytes() == b"10", "restore")
            require(sha256(note.read_bytes()).digest() == old_note_sha, "excluded note changed")
            receipt["checks"].append("consent_backup_and_one_file_restore")
        receipt["stage"] = "reopen"
        with session(scope, current, [marker], after.version) as (app, projects):
            require(len(projects) == 1 and projects[0]["id"] == key and projects[0]["active"], "new project")
            history = app.call("history", project=key, saved=True)
            require({first, newer, backup, applied}.issubset(row["id"] for row in history), "history")
            verify_menu(app, key, backup, previous_menu.decode())
            verify_menu(app, key, applied, "Tea 5")
            require(menu.read_bytes() == b"Tea 5" and hours.read_bytes() == b"10"
                    and sha256(note.read_bytes()).digest() == old_note_sha and not app.call("runs", project=key),
                    "reopen")
            receipt["checks"].append("reopened_library_backup_and_untouched_hours")
            if patch_upgrade:
                receipt["stage"] = "restore_backup"
                undo_backup, undone = restore_menu(app, key, backup, b"Tea 5", ["Menu.md"], menu)
                require(menu.read_bytes() == previous_menu, "backup restored")
                app.call("pause", project=key)
                final = [row["id"] for row in app.call("history", project=key, saved=True)]
                require({*versions, resumed_id, backup, applied, undo_backup, undone} <= set(final), "full history")
        if patch_upgrade:
            receipt["stage"] = "final_reopen"
            with session(scope, current, [marker], after.version) as (app, projects):
                verify_pause(app, projects, key, final, decision)
                verify_menu(app, key, undone, "Tea 11")
                verify_menu(app, key, undo_backup, "Tea 5")
                require(menu.read_bytes() == previous_menu and hours.read_bytes() == b"10"
                        and sha256(note.read_bytes()).digest() == old_note_sha, "untouched work")
            receipt["checks"].append("restored_backup_and_reopened_paused_library")
        if files.transition in {"consent-to-summary", "summary-to-move"}:
            # Both services are closed. Only this run's generated fixture is moved.
            receipt["stage"] = "saved_summary_after_move"
            moved = scope / "RelocatedCafe"
            folder.rename(moved)
            with session(scope, current, [marker], after.version) as (app, projects):
                require(len(projects) == 1 and projects[0]["id"] == key and projects[0]["active"] is False,
                        "moved paused project")
                verify_saved_summary(app, key, final)
                if after == MOVE:
                    receipt["stage"] = "saved_copy_after_move"
                    verify_rescue_copy(app, key, first, scope / "Recovered", final)
                    receipt["checks"].append("old_snapshot_offline_copy_consent_and_separate_protection")
            require(not folder.exists() and (moved / "Menu.md").read_bytes() == previous_menu
                    and (moved / "sub/Hours.md").read_bytes() == b"10"
                    and sha256((moved / "OldNote.md").read_bytes()).digest() == old_note_sha, "moved fixture")
            receipt["checks"].append("moved_project_saved_summary_round_trip_without_live_or_team_access")
        if after == MOVE:
            verify_active_upgrade(temp / "active", previous, current, receipt)
    receipt.update(stage="complete", result="PASS")


def options(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--transition", choices=TRANSITIONS, default="base-to-audit")
    parser.add_argument("--before", type=Path, required=True)
    parser.add_argument("--after", type=Path, required=True)
    return parser.parse_args(argv)


def receipt_for(transition):
    before, after = TRANSITIONS[transition]
    return dict(schema="agent-blackbox.upgrade.v1", result="FAIL", stage="archives", checks=[],
                transition=transition, previous_version=before.version, updated_version=after.version,
                previous_zip=before.archive, updated_zip=after.archive,
                previous_source=before.source, updated_source=after.source,
                scope="Synthetic library and private IPC with packaged runtimes. No user database or provider. "
                      "Older records remain on disk. This is not a retroactive secret purge.")


if __name__ == "__main__":
    args = options()
    report = receipt_for(args.transition)
    try:
        trial(args, report)
    except Exception as exc:
        trace = exc.__traceback__
        while trace and trace.tb_next and trace.tb_next.tb_frame.f_code.co_filename == __file__:
            trace = trace.tb_next
        report.update(error_class=type(exc).__name__, line=trace.tb_lineno if trace else 0)
    print(json.dumps(report, indent=2))
    raise SystemExit(0 if report["result"] == "PASS" else 1)
