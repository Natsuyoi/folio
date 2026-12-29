"""Check original rows in two online Folio SQLite backups without logging user data."""
from contextlib import closing
from pathlib import Path
import sqlite3
import sys


def open_snapshot(path):
    return sqlite3.connect(Path(path).resolve(strict=True).as_uri() + "?mode=ro", uri=True)


def check(before, after):
    with closing(open_snapshot(before)) as a, closing(open_snapshot(after)) as b:
        for db in (a, b):
            assert db.execute("pragma integrity_check").fetchall() == [("ok",)]
            assert db.execute("pragma foreign_key_check").fetchall() == []
        for table in ("users", "libraries", "documents", "chunks", "threads", "turns"):
            old = a.execute(f"SELECT * FROM {table}")
            cols = [col[0] for col in old.description]
            pk = cols.index("id")
            count = 0
            for row in old:
                current = b.execute(f"SELECT * FROM {table} WHERE id=?", (row[pk],))
                assert cols == [col[0] for col in current.description]
                assert current.fetchone() == row, f"{table}: missing or changed original row"
                count += 1
            total = b.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
            print(f"PASS {table}: {count} original rows unchanged (all fields); now {total}")
        assert not b.execute("SELECT id FROM documents EXCEPT SELECT doc FROM document_jobs").fetchone()
        for x, y in (("chunks", "folio_fts"), ("folio_fts", "chunks")):
            assert not b.execute(f"SELECT rowid FROM {x} EXCEPT SELECT rowid FROM {y}").fetchone()
        print("PASS SQLite integrity, foreign keys, document job coverage and FTS row IDs")


if __name__ == "__main__":
    check(*sys.argv[1:])
