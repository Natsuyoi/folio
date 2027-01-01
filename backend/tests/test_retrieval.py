import os
import unittest
from unittest.mock import patch
from test_platform import TestClient, app, rag
from app import planner


class Retrieval(unittest.TestCase):
    def test_codes(self):
        ids = rag.hybrid.identifiers
        self.assertEqual(ids("型号CX-20、cx-200、CX-20-Pro"), {"cx-20", "cx-200", "cx-20-pro"})
        self.assertEqual(ids("2026-12-24 HTTP 401 中文问题"), set())

    def test_legacy_page_filter_remains_unbounded(self):
        from app.db import DB, Library, Document, Chunk
        from sqlalchemy import select
        with TestClient(app) as c:
            guest = c.post("/api/auth/guest").json()
            headers = {"Authorization": "Bearer " + guest["token"]}
            lid = c.get("/api/libraries", headers=headers).json()[0]["id"]
            with DB.begin() as db:
                owner = db.get(Library, lid).owner
                doc = db.scalar(select(Document).where(Document.library == lid, Document.name.like("%Folio%")))
                chunk = db.scalar(select(Chunk).where(Chunk.doc == doc.id))
                chunk.page = 121
            results = rag.retrieve(owner, lid, "Folio", None, 4, .17)[0]
            self.assertTrue(any(r["page"] == 121 for r in results))
            c.delete("/api/auth/guest", headers=headers)

    def test_guard_and_trace(self):
        with TestClient(app) as c:
            guest = c.post("/api/auth/guest").json()
            c.headers["Authorization"] = "Bearer " + guest["token"]
            lib = "/api/libraries/" + c.get("/api/libraries").json()[0]["id"]

            def probe(question, k=4):
                res=c.post(lib+"/probe",json={"question":question, "k":k})
                self.assertEqual(res.status_code,200)
                return res.json()

            valid=probe("sync-401 同步失败怎么办？")
            self.assertEqual(len(valid["results"]),1)
            self.assertIn("SYNC-401",valid["context"])
            self.assertNotIn("SYNC-403",valid["context"])
            both=probe("对比 SYNC-401 和 SYNC-403")
            self.assertEqual(len(both["results"]),2)
            self.assertEqual(probe("对比 SYNC-401 和 SYNC-403",1)["context"],"")
            with patch.object(rag,"vectors",side_effect=RuntimeError):
                self.assertIn("SYNC-401",probe("SYNC-401")["context"])
            q="SYNC-402 同步失败怎么办？"
            absent=probe(q)
            self.assertTrue(absent["comparison"]["before"])
            self.assertEqual(absent["comparison"]["missing"],["sync-402"])
            self.assertFalse(absent["results"])
            self.assertEqual(c.get(lib+"/threads").json(),[])
            tid=c.post(lib+"/threads",json={"name":"test"}).json()["id"]
            with patch.dict(os.environ, AGENT_PLANNER="true"), patch.object(rag,"KEY","fixture"), patch.object(planner,"choose") as choose:
                r=c.post(f"/api/threads/{tid}/stream",json={"question":q})
                self.assertIn("low_score",r.text)
                choose.assert_not_called()
            self.assertEqual(c.delete("/api/auth/guest").status_code,204)
