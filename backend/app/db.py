import os
from pathlib import Path
from uuid import uuid4
from datetime import datetime, timezone

import sqlite_vec
from sqlalchemy import (create_engine, event, ForeignKey, String, Text, JSON,
                        LargeBinary, Integer, Float)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

ROOT = Path(os.getenv("DATA_DIR", "data")).resolve()
ROOT.mkdir(parents=True, exist_ok=True)
PATH = ROOT / "folio.sqlite3"
engine = create_engine("sqlite:///" + PATH.as_posix(), connect_args={"timeout": 5})
DB = sessionmaker(engine, expire_on_commit=False)

@event.listens_for(engine, "connect")
def configure(conn, _):
    conn.enable_load_extension(True)
    try:
        sqlite_vec.load(conn)
    finally:
        conn.enable_load_extension(False)
    conn.execute("PRAGMA foreign_keys=ON")

def uid():
    return uuid4().hex

def now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")

class Base(DeclarativeBase):
    pass

class Identity:
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    created: Mapped[str] = mapped_column(default=now)

class User(Identity, Base):
    __tablename__ = "users"
    name: Mapped[str] = mapped_column(unique=True)
    password: Mapped[str]

class Library(Identity, Base):
    __tablename__ = "libraries"
    owner: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str]

class Document(Identity, Base):
    __tablename__ = "documents"
    library: Mapped[str] = mapped_column(ForeignKey("libraries.id", ondelete="CASCADE"), index=True)
    name: Mapped[str]
    state: Mapped[str] = mapped_column(default="pending", index=True)
    raw: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True)
    error: Mapped[str | None]
    count: Mapped[int] = mapped_column(default=0)
    space: Mapped[str | None]

class Chunk(Identity, Base):
    __tablename__ = "chunks"
    doc: Mapped[str] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    seq: Mapped[int]
    page: Mapped[int]
    body: Mapped[str] = mapped_column(Text)
    vector: Mapped[bytes] = mapped_column(LargeBinary)

class DocumentJob(Base):
    """Additive migration. V1.1 documents and conversation snapshots stay intact."""
    __tablename__ = "document_jobs"
    doc: Mapped[str] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), primary_key=True)
    digest: Mapped[str | None] = mapped_column(index=True)
    text_digest: Mapped[str | None] = mapped_column(index=True)
    size: Mapped[int | None]
    kind: Mapped[str] = mapped_column(default="parse")
    progress: Mapped[int] = mapped_column(default=0)
    attempt: Mapped[int] = mapped_column(default=1)
    updated: Mapped[str] = mapped_column(default=now, onupdate=now)

class Thread(Identity, Base):
    __tablename__ = "threads"
    library: Mapped[str] = mapped_column(ForeignKey("libraries.id", ondelete="CASCADE"), index=True)
    title: Mapped[str]

class TurnRun(Base):
    __tablename__ = "turn_runs"
    turn: Mapped[str] = mapped_column(ForeignKey("turns.id", ondelete="CASCADE"), primary_key=True)
    steps: Mapped[list] = mapped_column(JSON)


class Turn(Identity, Base):
    __tablename__ = "turns"
    thread: Mapped[str] = mapped_column(ForeignKey("threads.id", ondelete="CASCADE"), index=True)
    question: Mapped[str]
    answer: Mapped[str] = mapped_column(Text, default="")
    refs: Mapped[list] = mapped_column(JSON, default=list)
    trace: Mapped[dict | None] = mapped_column(JSON)
    state: Mapped[str] = mapped_column(default="running")
    mode: Mapped[str] = mapped_column(default="pending")
