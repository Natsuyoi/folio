"""Recover the pre-upgrade source files and SQLite snapshot to a NEW directory.
Never changes the active database or replaces a running user's later work.
"""
import hashlib
import sqlite3
import sys
from pathlib import Path
from zipfile import ZipFile

home=Path(__file__).resolve().parents[1]
snap=home/".run/v13"
out=Path(sys.argv[1]).resolve()
out.mkdir(exist_ok=False)
def copy_bytes(dest,data):
    dest.parent.mkdir(parents=True,exist_ok=True)
    dest.write_bytes(data)
    digest=lambda b:hashlib.sha256(b).hexdigest()
    original,restored=digest(data),digest(dest.read_bytes())
    print(dest.relative_to(out),original,restored,original==restored)
    assert original==restored

with ZipFile(snap/"baseline.zip") as source:
    for name in source.namelist():
        target=(out/name).resolve()
        if not target.is_relative_to(out):raise ValueError("unsafe target")
        copy_bytes(target,source.read(name))
db=out/"data/folio.sqlite3"
copy_bytes(db,(snap/"before.sqlite").read_bytes())
with sqlite3.connect(db.as_uri()+"?mode=ro",uri=True) as conn:
    assert conn.execute("pragma integrity_check").fetchone()==("ok",)
print("PASS byte-identical restoration and SQLite integrity_check")
