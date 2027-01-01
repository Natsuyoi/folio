import asyncio
from dataclasses import replace
import unittest
from unittest.mock import patch

from test_platform import app, TestClient, rag
from app.advanced_rag import RetrievalOptions, search, queries, compress


class AdvancedRagTests(unittest.TestCase):
    def test_transforms_and_switches(self):
        options = RetrievalOptions()
        q = "报销流程是什么；以及发票需要什么"
        self.assertGreater(len(queries(q, [], options)), 1)
        self.assertEqual(queries(q, [], replace(options, multi_query=False)), [q])
        body = "无关说明。付款条件为收到发票后30天。其他细则。"
        self.assertIn(compress("付款条件", body), body)
        self.assertEqual(queries("那它呢", [{"q": "合同付款"}], replace(options, rewrite=False)), ["那它呢"])
        with self.assertRaises(ValueError):
            RetrievalOptions(page_min=8, page_max=2)

    def test_compression_preserves_adjacent_and_separated_hits(self):
        body = "开头无关。合同适用于正式员工。付款条件为收到发票后30天。逾期须书面通知。其他说明。终止条件需要提前通知。双方应结清费用。结尾无关。"
        result = compress("付款条件 终止条件", body)
        self.assertEqual(result, "合同适用于正式员工。付款条件为收到发票后30天。逾期须书面通知。其他说明。终止条件需要提前通知。双方应结清费用。")
        self.assertIn(result, body)
        self.assertEqual(compress("unmatched", body), body)
        self.assertEqual(compress("付款条件", "前提。付款条件。后果。"), "前提。付款条件。后果。")

    def test_chat_multiturn_rewrite_switch_and_legacy(self):
        from app import advanced_rag
        with TestClient(app) as c:
            auth = c.post("/api/auth/guest").json()
            headers = {"Authorization": "Bearer " + auth["token"]}
            lid = c.get("/api/libraries", headers=headers).json()[0]["id"]
            original_queries = advanced_rag.queries
            for advanced, rewrite in [("false", "false"), ("true", "false"), ("true", "true")]:
                with self.subTest(advanced=advanced, rewrite=rewrite), patch.dict(
                    "os.environ", {"ADVANCED_RAG": advanced, "RAG_REWRITE": rewrite, "RAG_MULTI_QUERY": "false"}
                ), patch.object(advanced_rag, "queries", wraps=original_queries) as observed:
                    thread = c.post(f"/api/libraries/{lid}/threads", headers=headers, json={"name": "rewrite"}).json()["id"]
                    path = f"/api/threads/{thread}/stream"
                    first = "入职满一年有几天假？"
                    follow = "那三年呢？"
                    for q in (first, follow):
                        response = c.post(path, headers=headers, json={"question": q})
                        self.assertEqual(response.status_code, 200)
                        self.assertIn("event: done", response.text)
                    if advanced == "true":
                        question, history, options = observed.call_args.args
                        self.assertEqual(question, follow)
                        self.assertEqual(history[-1]["q"], first)
                        lookup = original_queries(question, history, options)[0]
                        self.assertEqual(lookup, first + "；后续问题：" + follow if rewrite == "true" else follow)
                    else:
                        self.assertFalse(observed.called)
                        self.assertIn("入职满三年有几天假？", response.text)
            c.delete("/api/auth/guest", headers=headers)

    def test_neighbor_scope_order_switch_and_identifier_guard(self):
        from app import hybrid
        from app.db import DB, User, Library, Document, Chunk, uid
        from sqlalchemy import delete
        owner, other, lib, foreign, doc, foreign_doc = [uid() for _ in range(6)]
        ids = [uid() for _ in range(5)]
        try:
            with DB.begin() as db:
                db.add_all([User(id=owner, name=uid(), password="x"), User(id=other, name=uid(), password="x")])
                db.flush()
                db.add_all([Library(id=lib, owner=owner, name="a"), Library(id=foreign, owner=other, name="b")])
                db.flush()
                db.add_all([Document(id=doc, library=lib, name="a.md", state="ready", count=4, space="fts-only"),
                            Document(id=foreign_doc, library=foreign, name="b.md", state="ready", count=1, space="fts-only")])
                db.flush()
                for i in range(4):
                    db.add(Chunk(id=ids[i], doc=doc, seq=i+1, page=1 if i < 2 else 2,
                                 body=["前文", "命中条款", "后续条款", "末尾条款"][i], vector=b""))
                db.add(Chunk(id=ids[4], doc=foreign_doc, seq=3, page=1, body="秘密", vector=b""))
            hit = dict(id=ids[1], doc_id=doc, source="a.md", chunk=2, page=1,
                       text="命中条款", score=.8, channels=["bm25"])
            opt = RetrievalOptions(multi_query=False, confidence=False, compress=False)
            async def run():
                with patch.object(hybrid, "ranked", return_value=[hit]), patch.object(rag, "vectors", return_value=[None]):
                    refs, _ = await search(owner, lib, "条款", opt)
                    self.assertEqual([r["id"] for r in refs], ids[:3][1:2] + ids[:1] + ids[2:3])
                    self.assertEqual([(r["text"], r["page"], r["chunk"]) for r in refs[1:]],
                                     [("前文", 1, 1), ("后续条款", 2, 3)])
                    limited, _ = await search(owner, lib, "条款", replace(opt, page_max=1))
                    self.assertEqual([r["id"] for r in limited], [ids[1], ids[0]])
                    disabled, _ = await search(owner, lib, "条款", replace(opt, parent_child=False))
                    self.assertEqual([r["id"] for r in disabled], [ids[1]])
                    missing, _ = await search(owner, lib, "条款 ZX-123", opt)
                    self.assertEqual(missing, [])
                    isolated, _ = await search(other, lib, "条款", opt)
                    self.assertEqual(isolated, [])
            asyncio.run(run())
        finally:
            with DB.begin() as db:
                db.execute(delete(User).where(User.id.in_([owner, other])))

    def test_scoped_filters_and_legacy(self):
        with TestClient(app) as c:
            a, b = c.post("/api/auth/guest").json(), c.post("/api/auth/guest").json()
            h = {"Authorization": "Bearer " + a["token"]}
            lid = c.get("/api/libraries", headers=h).json()[0]["id"]
            docs = c.get(f"/api/libraries/{lid}/documents", headers=h).json()
            selected = docs[0]["id"]
            async def run():
                hits, diag = await search(a.get("id", "invalid"), lid, "Folio", RetrievalOptions())
                self.assertEqual(hits, [])
                from app.db import DB, Library
                with DB() as db:
                    owner = db.get(Library, lid).owner
                opt = RetrievalOptions(documents=(selected,), confidence=False)
                hits, diag = await search(owner, lid, "Folio", opt)
                self.assertTrue(all(r["doc_id"] == selected for r in hits))
                for ref in hits:
                    from app.db import Chunk
                    with DB() as db:
                        self.assertIn(ref["text"], db.get(Chunk, ref["id"]).body)
                    self.assertNotIn("parent_context", ref)
                empty, _ = await search(owner, lid, "Folio", replace(opt, name_contains="nonexistent"))
                self.assertEqual(empty, [])
                legacy = await rag.search(owner, lid, "Folio")
                self.assertIsInstance(legacy, list)
                self.assertNotIn("parent_context", legacy[0])
            asyncio.run(run())
            for auth in (a, b):
                c.delete("/api/auth/guest", headers={"Authorization": "Bearer " + auth["token"]})
