"""Tool contracts, provenance, tenancy and bounded execution (no model/network)."""
import asyncio
from copy import deepcopy
import unittest
from unittest.mock import AsyncMock, patch

from test_platform import app  # Shared isolated DATA_DIR and import path.
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import delete, select
from app.db import Base, DB, Chunk, Document, Library, User, engine, uid
from app import tools


class ToolTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        Base.metadata.create_all(engine)
        with DB.begin() as db:
            self.owner, self.other = uid(), uid()
            db.add_all([User(id=self.owner, name=uid(), password="test"),
                        User(id=self.other, name=uid(), password="test")])
            db.flush()
            self.library, self.foreign = uid(), uid()
            db.add_all([Library(id=self.library, owner=self.owner, name="tools"),
                        Library(id=self.foreign, owner=self.other, name="foreign")])
            db.flush()
            self.ids = [uid(), uid(), uid()]
            db.add_all([Document(id=did, library=self.library if i < 2 else self.foreign,
                                name=f"{i}.md", state="ready", count=1, space="fts-only")
                        for i, did in enumerate(self.ids)])
            db.flush()
            self.chunks = [uid(), uid(), uid()]
            for i, did in enumerate(self.ids):
                body = ["交付周期：30天。质保期：一年。\n这是采购方案原文。",
                        "交付周期：45天。质保期：一年。", "秘密字段：不可访问。"][i]
                db.add(Chunk(id=self.chunks[i], doc=did, page=1, seq=1, body=body, vector=b""))
        self.ctx = tools.ToolContext(self.owner, self.library)

    def tearDown(self):
        with DB.begin() as db:
            db.execute(delete(User).where(User.id.in_([self.owner, self.other])))

    async def run_tool(self, name, args=None, ctx=None):
        return await tools.registry.execute(name, args or {}, ctx or self.ctx)

    async def test_schemas_and_strict_parameters(self):
        schemas = tools.registry.schemas()
        self.assertEqual(len(schemas), 7)
        for schema in schemas:
            params = schema["function"]["parameters"]
            self.assertFalse(params["additionalProperties"])
            self.assertNotIn("owner", params["properties"])
            self.assertNotIn("library", params["properties"])
            with self.assertRaises(ValidationError):
                await self.run_tool(schema["function"]["name"], {"owner": self.owner})
        for query in (" ", 12, "a" * 301):
            with self.assertRaises(ValidationError):
                await self.run_tool("search_knowledge", {"query": query})
        with self.assertRaises(ValueError):
            await self.run_tool("unregistered")
        self.assertEqual(self.ctx.artifacts, [])

    async def test_inventory_and_stats_read_only(self):
        files = await self.run_tool("list_documents")
        self.assertEqual({d["id"] for d in files["data"]["files"]}, set(self.ids[:2]))
        stats = await self.run_tool("library_stats")
        self.assertEqual(stats["data"], {"documents": 2, "ready": 2, "chunks": 2})
        for result in (files, stats):
            self.assertEqual(set(result), {"refs", "summary", "data"})
            self.assertIsInstance(result["refs"], list)
            self.assertIsInstance(result["summary"], str)
            self.assertIsInstance(result["data"], dict)
        with DB() as db:
            self.assertEqual(len(db.scalars(select(Document).where(Document.library == self.library)).all()), 2)

    async def test_every_tool_checks_library(self):
        bad = tools.ToolContext(self.other, self.library)
        calls = [("list_documents", {}), ("library_stats", {}),
                 ("search_knowledge", {"query": "交付"}),
                 ("summarize_document", {"document": self.ids[0]}),
                 ("extract_information", {"document": self.ids[0], "fields": ["交付周期"]}),
                 ("compare_documents", {"documents": self.ids[:2], "fields": ["交付周期"]}),
                 ("generate_report", {})]
        for name, args in calls:
            with self.subTest(name=name), self.assertRaises(HTTPException) as caught:
                await self.run_tool(name, args, bad)
            self.assertEqual(caught.exception.status_code, 403)
        self.assertEqual(bad.artifacts, [])

    async def test_document_scope_and_readiness(self):
        for name, args in [("summarize_document", {"document": self.ids[2]}),
                           ("extract_information", {"document": self.ids[2], "fields": ["秘密字段"]}),
                           ("compare_documents", {"documents": [self.ids[0], self.ids[2]], "fields": ["质保期"]})]:
            with self.assertRaises(HTTPException) as caught:
                await self.run_tool(name, args)
            self.assertEqual(caught.exception.status_code, 404)
        with DB.begin() as db:
            db.get(Document, self.ids[0]).state = "processing"
        with self.assertRaises(HTTPException) as caught:
            await self.run_tool("summarize_document", {"document": self.ids[0]})
        self.assertEqual(caught.exception.status_code, 409)

    async def test_original_sentence_extraction_and_compare(self):
        summary = await self.run_tool("summarize_document", {"document": self.ids[0], "max_sentences": 2})
        self.assertEqual(summary["data"]["method"], "extractive")
        self.assertIn("非模型生成", summary["summary"])
        self.assertEqual(len(summary["data"]["sentences"]), 2)
        extract = await self.run_tool("extract_information", {"document": self.ids[0], "fields": ["交付周期", "未提及字段"]})
        self.assertEqual(extract["data"]["rows"][0]["cells"][0]["value"], "30天")
        self.assertIsNone(extract["data"]["rows"][1]["cells"][0])
        compare = await self.run_tool("compare_documents", {"documents": self.ids[:2], "fields": ["交付周期", "质保期"]})
        self.assertEqual([r["status"] for r in compare["data"]["rows"]], ["不同", "相同"])
        for result in (summary, extract, compare):
            with DB() as db:
                for ref in result["refs"]:
                    self.assertIn(ref["text"], db.get(Chunk, ref["id"]).body)
        for args in ({"documents": [self.ids[0]] * 2, "fields": ["a"]},
                     {"documents": self.ids[:2], "fields": ["a", "a"]}):
            with self.assertRaises(ValidationError):
                await self.run_tool("compare_documents", args)

    async def test_search_validates_returned_source(self):
        hit = dict(id=self.chunks[0], doc_id=self.ids[0], source="0.md", chunk=1, page=1,
                   text="交付周期：30天。", reasoning="must not leak")
        with patch.object(tools.rag, "search", new=AsyncMock(return_value=[hit])):
            result = await self.run_tool("search_knowledge", {"query": "交付周期"})
        self.assertNotIn("reasoning", str(result))
        hit["text"] = "捏造的句子"
        with patch.object(tools.rag, "search", new=AsyncMock(return_value=[hit])):
            with self.assertRaises(HTTPException):
                await self.run_tool("search_knowledge", {"query": "交付周期"})
        self.assertEqual(len(self.ctx.artifacts), 1)

    async def test_advanced_neighbors_are_independent_tool_refs(self):
        from app import advanced_rag, hybrid, rag
        neighbor = uid()
        with DB.begin() as db:
            db.get(Document, self.ids[0]).count = 2
            db.add(Chunk(id=neighbor, doc=self.ids[0], page=2, seq=2,
                         body="后续条款：验收后付款。", vector=b""))
        hit = dict(id=self.chunks[0], doc_id=self.ids[0], source="0.md", chunk=1, page=1,
                   text="交付周期：30天。质保期：一年。\n这是采购方案原文。", score=.8, channels=["bm25"])
        with patch.dict("os.environ", {"ADVANCED_RAG": "true", "RAG_CONFIDENCE": "false"}), \
             patch.object(hybrid, "ranked", return_value=[hit]), \
             patch.object(rag, "vectors", new=AsyncMock(return_value=[None])):
            result = await self.run_tool("search_knowledge", {"query": "交付"})
        self.assertEqual([r["id"] for r in result["refs"]], [self.chunks[0], neighbor])
        self.assertEqual(result["refs"][1]["text"], "后续条款：验收后付款。")
        self.assertEqual(result["refs"][1]["page"], 2)
        self.assertNotIn(result["refs"][1]["text"], result["refs"][0]["text"])
        self.assertEqual(result["data"]["matches"], result["refs"])

    async def test_ordinary_generation_receives_separate_neighbor_refs(self):
        from app import agent, hybrid, rag
        neighbor = uid()
        with DB.begin() as db:
            db.get(Document, self.ids[0]).count = 2
            db.add(Chunk(id=neighbor, doc=self.ids[0], page=2, seq=2,
                         body="验收后付款。", vector=b""))
        hit = dict(id=self.chunks[0], doc_id=self.ids[0], source="0.md", chunk=1, page=1,
                   text="交付周期：30天。质保期：一年。\n这是采购方案原文。", score=.8, channels=["bm25"])
        observed = []
        async def generate(question, refs, trace, history):
            observed.extend(refs)
            yield "交付周期30天 [1]，验收后付款 [2]。"
        with patch.dict("os.environ", {"ADVANCED_RAG": "true", "RAG_CONFIDENCE": "false"}), \
             patch.object(hybrid, "ranked", return_value=[hit]), \
             patch.object(rag, "vectors", new=AsyncMock(return_value=[None])), \
             patch.object(rag, "KEY", "test"), patch.object(agent, "model_tokens", generate):
            events = [event async for event in agent.run_turn(uid(), self.owner, self.library, "交付", False, [])]
        self.assertEqual([r["id"] for r in observed], [self.chunks[0], neighbor])
        self.assertTrue(any("交付周期30天 [1]，验收后付款 [2]" in event for event in events))
        self.assertEqual(observed[1]["text"], "验收后付款。")

    async def test_report_accepts_only_successful_untampered_artifacts(self):
        with self.assertRaises(HTTPException):
            await self.run_tool("generate_report")
        summary = await self.run_tool("summarize_document", {"document": self.ids[0]})
        # Returning a mutable result must not expose the trusted receipt.
        summary["refs"][0]["text"] = "forged"
        report = await self.run_tool("generate_report", {"title": "采购报告", "artifact_indices": [0]})
        self.assertIn("[1]", report["summary"])
        self.assertNotIn("forged", str(report))
        self.assertEqual(report["data"]["method"], "verified_tool_results")
        forged = tools.ToolContext(self.owner, self.library, artifacts=deepcopy(self.ctx.artifacts))
        with self.assertRaises(HTTPException):
            await self.run_tool("generate_report", {"artifact_indices": [0]}, forged)
        self.ctx.artifacts[0]["result"]["summary"] = "changed"
        with self.assertRaises(HTTPException):
            await self.run_tool("generate_report", {"artifact_indices": [0]})
        with self.assertRaises(ValidationError):
            await self.run_tool("generate_report", {"evidence": report["refs"]})

    async def test_report_markdown_quotes_missing_fields_and_citation_numbers(self):
        with DB.begin() as db:
            db.get(Document, self.ids[0]).name = "供应|商\nA.md"
        await self.run_tool("compare_documents", {"documents": self.ids[:2],
                                                 "fields": ["交付周期", "未提供"]})
        report = await self.run_tool("generate_report", {"title": "对比|报告"})
        markdown = report["data"]["markdown"]
        self.assertIn("供应&#124;商<br>A.md", markdown)
        self.assertIn("| 字段 |", markdown)
        self.assertIn("未找到明确原句", markdown)
        self.assertIn("待人工风险复核", markdown)
        self.assertEqual(report["data"]["risk_assessment"], "not_implemented")
        self.assertEqual(len(report["data"]["missing"]), 2)
        for i, ref in enumerate(report["refs"], 1):
            self.assertIn(f"[{i}]", markdown)
            self.assertEqual(ref["score"], 0.)
            self.assertEqual(ref["channels"], ["extractive"])
            self.assertIn(ref["text"], markdown)

    async def test_conflicting_field_kept_unresolved(self):
        with DB.begin() as db:
            db.get(Chunk, self.chunks[0]).body = "交付周期：30天。交付周期：45天。"
        result = await self.run_tool("extract_information", {"document": self.ids[0], "fields": ["交付周期"]})
        self.assertIsNone(result["data"]["rows"][0]["cells"][0])
        self.assertEqual(result["refs"], [])

    async def test_report_revalidates_deleted_or_changed_evidence(self):
        await self.run_tool("summarize_document", {"document": self.ids[0]})
        with DB.begin() as db:
            db.get(Chunk, self.chunks[0]).body = "原文已更新"
        with self.assertRaises(HTTPException) as caught:
            await self.run_tool("generate_report")
        self.assertEqual(caught.exception.status_code, 409)

    async def test_timeout_and_finite_retry(self):
        slow = AsyncMock(side_effect=lambda *_: None)
        async def wait(*_):
            await asyncio.sleep(.1)
        slow.side_effect = wait
        # Scope validation also shares the timeout; isolate the slow handler so
        # machine load cannot consume the budget before the mocked search starts.
        with patch.object(tools, "_scope"), patch.object(tools, "TOOL_TIMEOUT", .05), patch.object(tools.rag, "search", new=slow):
            with self.assertRaises(TimeoutError):
                await self.run_tool("search_knowledge", {"query": "交付"})
        self.assertEqual(slow.await_count, tools.MAX_RETRIES + 1)
        self.assertEqual(self.ctx.artifacts, [])
        retry = AsyncMock(side_effect=[TimeoutError(), []])
        with patch.object(tools.rag, "search", new=retry):
            result = await self.run_tool("search_knowledge", {"query": "交付"})
        self.assertEqual(retry.await_count, 2)
        self.assertEqual(result["refs"], [])
        self.assertEqual(len(self.ctx.artifacts), 1)

    async def test_thread_timeout_is_not_retried(self):
        import time
        calls = []
        def slow_handler(*_):
            calls.append(1)
            time.sleep(.1)
            return {"refs": [], "summary": "", "data": {}}
        registry = tools.ToolRegistry()
        registry._tools["library_stats"] = (tools.Empty, slow_handler, "test")
        with patch.object(tools, "_scope"), patch.object(tools, "TOOL_TIMEOUT", .03):
            with self.assertRaises(TimeoutError):
                await registry.execute("library_stats", {}, self.ctx)
        self.assertEqual(len(calls), 1)
        self.assertEqual(self.ctx.artifacts, [])

    async def test_authorization_rechecked_after_async_search(self):
        async def revoke(*_):
            with DB.begin() as db:
                db.get(Library, self.library).owner = self.other
            return []
        with patch.object(tools.rag, "search", new=revoke):
            with self.assertRaises(HTTPException) as caught:
                await self.run_tool("search_knowledge", {"query": "交付"})
        self.assertEqual(caught.exception.status_code, 403)
        self.assertEqual(self.ctx.artifacts, [])
