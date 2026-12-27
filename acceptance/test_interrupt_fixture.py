"""Local guard tests. No processes, agents, sign-ins or host changes."""
from copy import deepcopy
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from interrupt_fixture import exact_child, SoleTestChild
    from verify_mixed import uninterrupted_peer
else:
    from .interrupt_fixture import exact_child, SoleTestChild
    from .verify_mixed import uninterrupted_peer


def record():
    def stamp(n):
        return f"2026-01-01T00:00:{n:02d}+00:00"

    def proc(role, attempt, pid):
        return dict(role=role, attempt=attempt, pid=pid, identity=str(pid), seen=stamp(pid))
    return {
        "processes": [proc("implementation", 1, 1), proc("tests", 1, 2),
                      proc("tests", 2, 6), proc("review", 1, 10)],
        "tasks": [dict(role="tests", attempt=2, finished=stamp(9)),
                  dict(role="implementation", attempt=1, finished=stamp(8)), dict(role="review", attempt=1)],
        "observations": [{"at": stamp(3), "tasks": [
            ["implementation", "antigravity", 1, "running", 1, None, "launch", 0],
            ["tests", "codex", 1, "running", 2, None, "connected", 0]
        ]}],
        "overlap": [["1", "2"], ["1", "6"]],
        "interruption": {
            "role": "tests", "activity": "connected", "identity": "2", "peer": "1",
            "peer_continued": True, "retained_child_handle": True, "attempt": 1, "exit_code": 1,
            "at": stamp(3), "confirmed_at": stamp(4), "attempts": [
                dict(agent="codex", attempt=1, status="failed", error="interrupted",
                     exit_code=1, finished_at=stamp(5)),
                dict(agent="codex", attempt=2, status="done", error=None,
                     exit_code=0, finished_at=stamp(9)),
            ],
        },
    }


class Boundaries(unittest.TestCase):
    def test_restrict_fault_to_the_first_codex_test_worker(self):
        root = Path.cwd()
        folder = root / ("a" * 32) / "tests-1"
        cli = root / "codex.exe"
        args = [str(cli), "exec", "--json", "--sandbox", "workspace-write",
                "--skip-git-repo-check", "--cd", str(folder), "-"]
        self.assertTrue(exact_child(args, folder, root, cli))
        for fake in ([], args[:-1], [str(root / "agy.exe"), *args[1:]], args + ["--help"],
                     [*args[:4], "read-only", *args[5:]], [*args[:7], str(folder.parent), "-"]):
            self.assertFalse(exact_child(fake, folder, root, cli))
        for sibling in ("tests-2", "implementation-1", "review-1", "tests-01"):
            other = folder.with_name(sibling)
            self.assertFalse(exact_child([*args[:7], str(other), "-"], other, root, cli))
        self.assertFalse(exact_child(args, folder, root.parent, cli))
        self.assertFalse(exact_child(args, folder, root, cli.with_name("other.exe")))

    def test_unretained_pid_cannot_be_targeted(self):
        guard = SoleTestChild(Path.cwd(), Path.cwd() / "codex.exe")
        guard.child = SimpleNamespace(pid=10)
        with self.assertRaises(ValueError):
            guard.interrupt("a" * 32, {"pid": 10}, "irrelevant", None, None)

    def test_interruption_must_have_complete_trajectory(self):
        sample = record()
        self.assertTrue(uninterrupted_peer(sample))
        for field, value in (("activity", "launch"), ("peer_continued", False), ("attempt", True),
                             ("role", "review"), ("identity", "6"), ("exit_code", 0), ("peer", "3"),
                             ("retained_child_handle", 1), ("confirmed_at", "2026-01-01T00:00:09+00:00")):
            change = deepcopy(sample)
            change["interruption"][field] = value
            self.assertFalse(uninterrupted_peer(change), field)
        for i in (0, 1):
            change = deepcopy(sample)
            change["overlap"].pop(i)
            self.assertFalse(uninterrupted_peer(change))
            change = deepcopy(sample)
            change["interruption"]["attempts"][i]["error"] = "quota"
            self.assertFalse(uninterrupted_peer(change))
        change = deepcopy(sample)
        change["observations"][0]["tasks"][1][4] = 99
        self.assertFalse(uninterrupted_peer(change))


if __name__ == "__main__":
    unittest.main()
