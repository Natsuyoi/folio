"""Upgrade races use an isolated temporary database, never application data."""
import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import create_engine, delete, event, select
from sqlalchemy.orm import sessionmaker

from test_platform import app  # Set the isolated application import path.
from app import hybrid
from app.db import Base, Chunk, Document, Library, User


class UpgradeRace(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.engine = create_engine("sqlite:///" + (Path(self.tmp.name) / "race.sqlite3").as_posix())
        self.db = sessionmaker(self.engine, expire_on_commit=False)
        Base.metadata.create_all(self.engine)
        self.patch = patch.object(hybrid, "DB", self.db)
        self.patch.start()
        with self.db.begin() as db:
            db.add(User(id="user", name="user", password="unused"))
            db.add(Library(id="lib", owner="user", name="library"))
            db.add(Document(id="doc", library="lib", name="doc", state="ready", count=2, space="old"))
            db.add_all([Chunk(id="a", doc="doc", seq=1, page=1, body="old a", vector=b"a"),
                        Chunk(id="b", doc="doc", seq=2, page=1, body="old b", vector=b"b")])

    def tearDown(self):
        self.patch.stop()
        self.engine.dispose()
        self.tmp.cleanup()

    def state(self):
        with self.db() as db:
            doc = db.get(Document, "doc")
            rows = db.execute(select(Chunk.id, Chunk.seq, Chunk.page, Chunk.body, Chunk.vector)
                              .where(Chunk.doc == "doc").order_by(Chunk.id)).all()
            return doc.space, doc.count, rows

    async def race(self, mutate):
        entered, release = asyncio.Event(), asyncio.Event()
        async def embed(bodies):
            self.assertEqual(bodies, ["old a", "old b"])
            entered.set()
            await release.wait()
            return [b"new a", b"new b"]
        task = asyncio.create_task(hybrid.upgrade_one("target", embed))
        try:
            await asyncio.wait_for(entered.wait(), 2)
            with self.db.begin() as db:
                mutate(db)
            expected = self.state()
        finally:
            release.set()
        self.assertTrue(await asyncio.wait_for(task, 2))
        self.assertEqual(self.state(), expected)

    async def test_failed_document_backs_off_and_other_document_progresses(self):
        hybrid._upgrade_failures.clear()
        with self.db.begin() as db:
            db.add(Document(id="next", library="lib", name="next", state="ready", count=1, space="old"))
            db.add(Chunk(id="next-chunk", doc="next", seq=1, page=1, body="second", vector=b"old"))
        async def embed(bodies):
            if "old a" in bodies:
                raise ValueError("private provider error")
            return [b"new"] * len(bodies)
        try:
            self.assertTrue(await hybrid.upgrade_one("target", embed))
            self.assertTrue(await hybrid.upgrade_one("target", embed))
            with self.db() as db:
                self.assertEqual(db.get(Document, "doc").space, "old")
                self.assertEqual(db.get(Document, "next").space, "target")
            self.assertFalse(await hybrid.upgrade_one("target", embed))
            count, _ = hybrid._upgrade_failures[("target", "doc")]
            hybrid._upgrade_failures[("target", "doc")] = (count, 0)
            async def recovered(bodies):
                return [b"new"] * len(bodies)
            self.assertTrue(await hybrid.upgrade_one("target", recovered))
            self.assertNotIn(("target", "doc"), hybrid._upgrade_failures)
        finally:
            hybrid._upgrade_failures.clear()

    async def test_replaced_chunks_are_untouched(self):
        def replace(db):
            db.execute(delete(Chunk).where(Chunk.doc == "doc"))
            db.add(Chunk(id="c", doc="doc", seq=1, page=2, body="replacement", vector=b"replacement vector"))
            # Keep document metadata unchanged to exercise the chunk-set check.
            db.add(Chunk(id="d", doc="doc", seq=2, page=2, body="replacement 2", vector=b"replacement vector 2"))
        await self.race(replace)

    async def test_existing_space_change_is_untouched(self):
        def change(db):
            db.get(Document, "doc").space = "other-space"
        await self.race(change)

    async def test_same_ids_changed_body_or_vector_are_untouched(self):
        for field, value in [("body", "reparsed"), ("vector", b"concurrent"), ("page", 9)]:
            with self.subTest(field=field):
                with self.db.begin() as db:
                    chunk = db.get(Chunk, "a")
                    chunk.body, chunk.vector, chunk.page = "old a", b"a", 1
                await self.race(lambda db: setattr(db.get(Chunk, "a"), field, value))

    async def test_success_and_atomic_rollback(self):
        async def embed(bodies):
            return [b"new a", b"new b"]
        def reject_second(conn, cursor, statement, parameters, context, many):
            if statement.startswith("UPDATE chunks SET vector") and parameters[1] == "b":
                raise RuntimeError("injected update failure")
        event.listen(self.engine, "before_cursor_execute", reject_second)
        before = self.state()
        try:
            with self.assertRaisesRegex(RuntimeError, "injected"):
                await hybrid.upgrade_one("target", embed)
        finally:
            event.remove(self.engine, "before_cursor_execute", reject_second)
        self.assertEqual(self.state(), before)
        self.assertTrue(await hybrid.upgrade_one("target", embed))
        space, count, rows = self.state()
        self.assertEqual((space, count), ("target", 2))
        self.assertEqual([r.vector for r in rows], [b"new a", b"new b"])
        self.assertFalse(await hybrid.upgrade_one("target", embed))
