"""SSE task adapter; saves only executed actions, evidence and the final answer."""
import asyncio
import re
import time
from contextlib import aclosing

from . import agent, rag, observability
from .agent_runtime import StateMachine
from .db import DB, Turn, TurnRun
from .tools import ToolContext, registry


async def run_task(tid, owner, lib, question, history):
    answer, refs, steps, trace = "", [], [], None
    mode, state = "extract", "interrupted"
    context = ToolContext(owner=owner, library=lib)
    # Advanced rewrite is independently configurable; preserve legacy behavior
    # when that path is disabled. Tool queries remain bounded and explicit.
    from . import advanced_rag
    advanced = rag.advanced_enabled()
    task_question = (advanced_rag.queries(question, history or [], advanced_rag.RetrievalOptions.environment())[0]
                     if advanced else agent.rewrite(question, history))
    machine = StateMachine(task_question, registry, context)
    started = time.perf_counter()
    try:
        yield agent.sse("start", {"id": tid, "trace_id": tid})
        async with aclosing(machine.run()) as stream:
            async for item in stream:
                event, data = item["event"], item["data"]
                if event == "step":
                    steps.append(data)
                if event == "tool_end":
                    trace = data
                yield agent.sse(event, data)
        seen = set()
        for result in machine.results:
            for ref in result.get("refs", []):
                key = (ref["id"], ref["text"])
                if key not in seen:
                    seen.add(key)
                    refs.append(ref)
        refs = refs[:24]
        yield agent.sse("citations", refs)
        # Reports are already assembled from validated evidence; don't ask a model to invent one.
        reports = [r for o, r in zip(machine.observations, machine.results)
                   if o["tool"] == "generate_report" and o["status"] == "success"]
        report = reports[-1].get("data", {}) if reports else {}
        answer = report.get("markdown", report.get("report", ""))
        if answer and reports:
            refs = reports[-1].get("refs", refs)
            yield agent.sse("citations", refs)
        valid_results = [r for o, r in zip(machine.observations, machine.results)
                         if o["status"] == "success" and (o["tool"] != "search_knowledge" or r.get("refs"))]
        if not machine.complete():
            mode = "low_score"
            answer = "任务未完成：请明确指定两至三份已就绪文档和需要比较的具体字段；未取得的结果不会被视为已完成。"
            if machine.kind not in ("compare", "extract", "summarize"):
                answer = "任务未完成：没有取得足够的工具结果，请补充资料或重试。"
            yield agent.sse("notice", {"message": "任务目标尚未满足，已保留已执行的步骤。"})
        if not answer and (rag.KEY or rag.PROVIDER == "ollama") and (refs or valid_results):
            try:
                mode = "model"
                safe_trace = {"result": {"observations": [{"summary": r.get("summary"), "data": r.get("data")} for r in valid_results]}}
                remaining = machine.limits.seconds - (time.perf_counter() - started)
                if remaining <= 0:
                    raise TimeoutError("task deadline")
                async with asyncio.timeout(remaining):
                    async for token in agent.model_tokens(question, refs, safe_trace, history):
                        answer += token
                        yield agent.sse("delta", {"text": token})
                if not answer.strip():
                    raise ValueError("empty answer")
                clean = re.sub(r"\[(\d{1,8})\]", lambda m: m[0] if 0 < int(m[1]) <= len(refs) else "", answer)
                if clean != answer:
                    answer = clean
                    yield agent.sse("reset", {"message": "已移除越界引用编号；不等于完成语义事实核验。"})
                    yield agent.sse("delta", {"text": answer})
            except Exception:
                mode, answer = "fallback", ""
                yield agent.sse("reset", {"message": "模型不可用，返回已执行工具的真实结果。"})
        if not answer:
            if valid_results:
                answer = "\n\n".join(r.get("summary", "") for r in valid_results)
                if refs:
                    answer += "\n\n" + "\n\n".join(f"{r['text'][:320]} [{i}]" for i, r in enumerate(refs[:6], 1))
            else:
                mode = "low_score"
                answer = "未取得足够依据，无法完成此任务。请明确所选文档或补充资料。"
            yield agent.sse("delta", {"text": answer})
        elif mode != "model":
            yield agent.sse("delta", {"text": answer})
        summary = {"stage": "回答", "detail": "任务目标未完成" if not machine.complete() else "基于已执行工具生成" if mode == "model" else "已验证原句与工具结果",
                   "ms": round((time.perf_counter()-started)*1000, 2) - sum(s["ms"] for s in steps),
                   "degraded": mode in ("fallback", "low_score")}
        summary["ms"] = max(0, round(summary["ms"], 2))
        steps.append(summary)
        yield agent.sse("step", summary)
        state = "complete"
    except asyncio.CancelledError:
        raise
    except Exception:
        state = "failed"
        yield agent.sse("error", {"error": {"code": "task_failed", "message": "任务未完成，已保留执行记录。"}})
    finally:
        # A tool may finish after tool_start but before its step is delivered, or
        # be cancelled while executing. Persist its actual state without inventing
        # stream events. Completed results can also contain citations not yet sent.
        recorded = {s.get("tool", {}).get("step") for s in steps if isinstance(s.get("tool"), dict)}
        for tool in machine.events:
            if tool["step"] not in recorded:
                steps.append({"stage": f"工具 {tool['step']}",
                              "detail": tool["tool_name"] + " · " + tool["summary"][:200],
                              "ms": tool["elapsed_ms"], "degraded": tool["status"] != "success",
                              "tool": tool})
        if machine.events:
            trace = machine.events[-1]
        if not refs:
            seen = set()
            for result in machine.results:
                for ref in result.get("refs", []):
                    key = (ref["id"], ref["text"])
                    if key not in seen:
                        seen.add(key)
                        refs.append(ref)
            refs = refs[:24]
        with DB.begin() as db:
            row = db.get(Turn, tid)
            if row:
                row.answer = answer or row.answer
                row.refs = refs or row.refs
                row.trace = trace if trace is not None else row.trace
                row.mode, row.state = mode, state
                existing = db.get(TurnRun, tid)
                if existing:
                    existing.steps = (existing.steps or []) + steps
                else:
                    db.add(TurnRun(turn=tid, steps=steps))
    if state == "complete":
        yield agent.sse("done", {"id": tid, "trace_id": tid, "mode": mode})
