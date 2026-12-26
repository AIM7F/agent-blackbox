"""Deterministic model-based stress checks, independent of the SQLite implementation."""

import hashlib
import os
from pathlib import Path
import random
import sqlite3
import tempfile
import unittest

from blackbox.vault import Vault


def hashes(files):
    return {name: hashlib.sha256(contents).hexdigest() for name, contents in files.items()}


class VersionStress(unittest.TestCase):
    def test_reopen_restore_and_prune_random_histories(self):
        """Compare every restored file and retained snapshot with an independent model."""
        rounds = int(os.environ.get("BLACKBOX_TEST_VAULT_ROUNDS", "35"))
        self.assertGreater(rounds, 0)
        randomizer = random.Random(81071)
        names = [f"folder_{i % 4}/item_{i}.txt" for i in range(20)]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "project"
            root.mkdir()
            data = Path(tmp) / "vault"
            store = Vault(root, data)
            live = {}
            records = {}
            for i in range(rounds):
                name = randomizer.choice(names)
                file = root / name
                if name in live and randomizer.randrange(5) == 0:
                    del live[name]
                    file.unlink()
                else:
                    file.parent.mkdir(exist_ok=True)
                    live[name] = f"{i}/test\r\n".encode()
                    file.write_bytes(live[name])
                snapshot = store.capture()
                self.assertIsNotNone(snapshot)
                records[snapshot["id"]] = dict(live)
                if i % 3 == 1:
                    target_id = randomizer.choice(list(records))
                    target = records[target_id]
                    expected = hashes(live)
                    actions = {p for p in live.keys() | target.keys() if target.get(p) != live.get(p)}
                    actual = store.diff(target_id)
                    self.assertEqual({row["path"] for row in actual}, actions)
                    if actions:
                        selected = randomizer.sample(sorted(actions), randomizer.randint(1, len(actions)))
                        before = {p: expected.get(p) for p in selected}
                        receipt = store.restore(target_id, selected, before)
                        records[receipt["backup"]["id"]] = dict(live)
                        for path in selected:
                            if path in target:
                                live[path] = target[path]
                            else:
                                del live[path]
                        records[receipt["snapshot"]["id"]] = dict(live)
                if i % 7 == 1:
                    store = Vault(root, data)
                if i % 15 == 0:
                    store.prune(12)
                    records = dict(list(records.items())[-12:])
                current_files = {p.relative_to(root).as_posix(): p.read_bytes()
                                 for p in root.rglob("*") if p.is_file()}
                self.assertEqual(current_files, live)
                self.assertEqual(store.manifest(next(reversed(records))), hashes(live))
                self.assertIsNone(store.capture())
            for snapshot_id, files in records.items():
                self.assertEqual(store.manifest(snapshot_id), hashes(files))
            db = sqlite3.connect(data / "vault.sqlite3")
            try:
                self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
                self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
            finally:
                db.close()


if __name__ == "__main__":
    unittest.main()
