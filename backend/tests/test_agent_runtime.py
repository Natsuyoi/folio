import asyncio
import unittest
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import patch

from test_platform import app, TestClient
from app.agent_runtime import StateMachine, Limits


class FakeRegistry:
    def schemas(self):
        return []

    async def execute(self, name, args, context):
        if name == "list_documents":
            return {"refs": [], "summary": "3 documents", "data": {"files": [
                {"id": str(i), "name": f"采购方案{i}", "state": "ready"} for i in range(3)]}}
        return {"refs": [], "summary": name, "data": {"verified": True}}


class AgentRuntimeTests(unittest.TestCase):
    def test_observation_driven_comparison(self):
        async def run():
            machine = StateMachine("比较采购方案的付款条件并生成报告", FakeRegistry(), SimpleNamespace(), use_model=False)
            events = [e async for e in machine.run()]
            tools = [e["data"]["tool_name"] for e in events if e["event"] == "tool_start"]
            self.assertEqual(tools, ["list_documents", "compare_documents", "generate_report"])
            self.assertTrue(all(e["data"]["elapsed_ms"] >= 0 for e in events if e["event"] == "tool_end"))
        asyncio.run(run())

    def test_no_silent_field_or_document_substitution(self):
        async def run():
            machine = StateMachine("比较采购方案的保密义务", FakeRegistry(), SimpleNamespace(), use_model=False)
            events = [e async for e in machine.run()]
            self.assertEqual([e["data"]["tool_name"] for e in events if e["event"] == "tool_start"], ["list_documents"])
            self.assertFalse(machine.complete())
            class Four(FakeRegistry):
                async def execute(self, name, args, ctx):
                    result = await super().execute(name, args, ctx)
                    if name == "list_documents":
                        result["data"]["files"].append({"id":"4", "name":"采购方案4", "state":"ready"})
                    return result
            machine = StateMachine("比较采购方案的付款条件", Four(), SimpleNamespace(), use_model=False)
            events = [e async for e in machine.run()]
            self.assertEqual([e["data"]["tool_name"] for e in events if e["event"] == "tool_start"], ["list_documents"])
            self.assertFalse(machine.complete())
        asyncio.run(run())

    def test_advanced_rewrite_respects_switch_for_task(self):
        import json
        from app.agent_tasks import run_task
        async def ask(rewrite):
            with patch.dict("os.environ", {"ADVANCED_RAG": "true", "RAG_REWRITE": rewrite, "AGENT_PLANNER": "false"}), \
                 patch("app.agent_tasks.registry", FakeRegistry()), patch("app.agent_tasks.DB"):
                events = [event async for event in run_task("id", "owner", "lib", "那五年呢？", [{"q": "员工满三年年假多少天？"}])]
            start = next(e for e in events if "event: tool_start" in e)
            return json.loads(next(line[6:] for line in start.splitlines() if line.startswith("data: ")))["arguments"]["query"]
        self.assertEqual(asyncio.run(ask("false")), "那五年呢？")
        self.assertIn("员工满三年年假", asyncio.run(ask("true")))

    def test_limits_and_failure(self):
        async def run():
            machine = StateMachine("比较合同", FakeRegistry(), SimpleNamespace(), Limits(1, 10, 0), False)
            events = [e async for e in machine.run()]
            self.assertEqual(events[-1]["data"]["code"], "step_limit")
            class Slow(FakeRegistry):
                async def execute(self, *args):
                    await asyncio.sleep(1)
            machine = StateMachine("统计文档", Slow(), SimpleNamespace(), Limits(3, .02, 0), False)
            events = [e async for e in machine.run()]
            self.assertEqual(events[-1]["data"]["code"], "run_timeout")
            self.assertEqual(events[-2]["data"]["status"], "failed")
        asyncio.run(run())

    def test_cancel_and_close_at_tool_boundaries(self):
        from app.agent_tasks import run_task

        class MemoryDB:
            def __init__(self):
                self.row = SimpleNamespace(answer="existing", refs=[{"id": "old", "text": "old"}],
                                           trace={"previous": True}, mode="pending", state="running")
                self.run = None

            @contextmanager
            def begin(self):
                yield self

            def get(self, model, key):
                return self.row if model.__name__ == "Turn" else self.run

            def add(self, item):
                self.run = item

        async def check(boundary, cancel=False):
            db = MemoryDB()
            entered = asyncio.Event()
            class Blocking(FakeRegistry):
                async def execute(self, name, args, context):
                    entered.set()
                    await asyncio.Event().wait()
            registry = Blocking() if cancel else FakeRegistry()
            emitted = []
            with patch("app.agent_tasks.DB", db), patch("app.agent_tasks.registry", registry), \
                 patch.dict("os.environ", AGENT_PLANNER="false"):
                stream = run_task("id", "owner", "lib", "统计文档", [])
                while True:
                    event = await anext(stream)
                    emitted.append(event)
                    if f"event: {boundary}" in event:
                        break
                if cancel:
                    task = asyncio.create_task(anext(stream))
                    await entered.wait()
                    task.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await task
                else:
                    await stream.aclose()
            tool = db.run.steps[-1]["tool"]
            self.assertEqual(db.row.state, "interrupted")
            self.assertEqual(tool["status"], "cancelled" if boundary == "tool_start" else "success")
            self.assertEqual(db.row.trace, tool)
            self.assertEqual(db.row.answer, "existing")
            self.assertEqual(db.row.refs, [{"id": "old", "text": "old"}])
            self.assertEqual(sum("event: tool_end" in e for e in emitted), int(boundary == "tool_end"))
            self.assertFalse(any("event: step" in e for e in emitted))

        asyncio.run(check("tool_start"))
        asyncio.run(check("tool_start", cancel=True))
        asyncio.run(check("tool_end"))

    def test_completed_tool_citations_survive_interruption(self):
        from app.agent_tasks import run_task
        class MemoryDB:
            row = SimpleNamespace(answer="", refs=[], trace=None, mode="pending", state="running")
            run = None
            @contextmanager
            def begin(self):
                yield self
            def get(self, model, key):
                return self.row if model.__name__ == "Turn" else self.run
            def add(self, item):
                self.run = item
        class Cited(FakeRegistry):
            async def execute(self, *args):
                return {"summary": "found", "data": {}, "refs": [{"id": "a", "text": "source"}]}
        async def run():
            db = MemoryDB()
            with patch("app.agent_tasks.DB", db), patch("app.agent_tasks.registry", Cited()), \
                 patch.dict("os.environ", AGENT_PLANNER="false"):
                stream = run_task("id", "owner", "lib", "search", [])
                while "event: tool_end" not in await anext(stream):
                    pass
                await stream.aclose()
            self.assertEqual(db.row.refs, [{"id": "a", "text": "source"}])
            self.assertEqual(len(db.run.steps), 1)
            self.assertEqual(db.run.steps[0]["tool"]["status"], "success")
        asyncio.run(run())

    def test_task_sse_and_history(self):
        with TestClient(app) as client:
            auth = client.post("/api/auth/guest").json()
            headers = {"Authorization": "Bearer " + auth["token"]}
            lid = client.get("/api/libraries", headers=headers).json()[0]["id"]
            tid = client.post(f"/api/libraries/{lid}/threads", headers=headers, json={"name": "Agent task"}).json()["id"]
            with patch.dict("os.environ", AGENT_PLANNER="false"):
                response = client.post(f"/api/threads/{tid}/stream", headers=headers,
                                       json={"question": "比较三份采购方案的付款条件、交付周期和违约责任并生成报告", "agent_mode": True})
            self.assertEqual(response.status_code, 200)
            self.assertIn("event: done", response.text)
            self.assertIn("compare_documents", response.text)
            self.assertIn("generate_report", response.text)
            history = client.get(f"/api/threads/{tid}/turns", headers=headers).json()[-1]
            self.assertEqual(history["state"], "complete")
            self.assertGreaterEqual(len(history["steps"]), 4)
            self.assertTrue(history["refs"])
            runs = client.get("/api/monitoring/runs", headers=headers).json()["runs"]
            self.assertEqual(runs[0]["trace_id"], history["id"])
            trace = client.get(f"/api/monitoring/traces/{history['id']}", headers=headers).json()["events"]
            tools = [event["tool"] for event in trace if event["kind"] == "tool"]
            self.assertEqual(tools, ["list_documents", "compare_documents", "generate_report"])
            self.assertNotIn("付款条件", str(trace))
            client.delete("/api/auth/guest", headers=headers)
            from app.db import DB
            from app.observability import RunEvent
            from sqlalchemy import select
            with DB() as db:
                self.assertFalse(db.scalars(select(RunEvent).where(RunEvent.trace_id == history["id"])).all())
