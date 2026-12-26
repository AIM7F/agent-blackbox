"""Independent checks of persisted files and SQLite rows, including compressed blobs."""

from __future__ import annotations

from pathlib import Path
import sqlite3
import zlib

from client import require


def inspect_storage(root: Path, markers: list[str], *, raw_only: bool = False) -> dict[str, int]:
    patterns = [item.encode(enc) for item in markers for enc in ("utf-8", "utf-16le")]
    overlap = max(len(pat) for pat in patterns) - 1
    totals = {"files": 0, "databases": 0, "rows": 0, "decompressed_blocks": 0}

    def check(data: bytes) -> None:
        require(
            all(pattern not in data for pattern in patterns),
            "a credential sentinel reached persisted data",
        )

    for file in root.rglob("*"):
        if not file.is_file() or file.is_symlink():
            continue
        totals["files"] += 1
        check(file.name.encode("utf-8"))
        with file.open("rb") as stream:
            is_db = stream.read(16) == b"SQLite format 3\x00"
            stream.seek(0)
            tail = b""
            while chunk := stream.read(1 << 20):
                data = tail + chunk
                check(data)
                tail = data[-overlap:]
        if not is_db or raw_only:
            continue
        totals["databases"] += 1
        conn = sqlite3.connect(file.as_uri() + "?mode=ro", uri=True)
        try:
            require(conn.execute("PRAGMA integrity_check").fetchall() == [("ok",)],
                    "SQLite reported a failed integrity check")
            require(conn.execute("PRAGMA foreign_key_check").fetchone() is None,
                    "SQLite reported a dangling reference")
            tables = conn.execute(
                "SELECT name FROM sqlite_schema WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
            for (name,) in tables:
                quoted = '"' + name.replace('"', '""') + '"'
                for row in conn.execute("SELECT * FROM " + quoted):
                    totals["rows"] += 1
                    for field in row:
                        if isinstance(field, str):
                            check(field.encode("utf-8"))
                        elif isinstance(field, bytes):
                            check(field)
                            try:
                                decoded = zlib.decompress(field)
                            except zlib.error:
                                continue
                            check(decoded)
                            totals["decompressed_blocks"] += 1
        finally:
            conn.close()
    if not raw_only:
        require(totals["databases"] > 0, "no service database found for inspection")
        require(totals["decompressed_blocks"] > 0, "no compressed project blocks inspected")
    return totals
