"""One producer per HTTP stream. Cancel upstream HTTP iteration, save partial answer."""
import asyncio
import json
import time
from contextlib import aclosing, suppress
from . import agent, observability
active = {}

async def managed_stream(turn_id, owner, *args, agent_mode=False):
    q = asyncio.Queue()
    if agent_mode:
        from .agent_tasks import run_task
        lib, question, _use_tool, history = args
        producer = run_task(turn_id, owner, lib, question, history)
    else:
        producer = agent.run_turn(turn_id, owner, *args)
    async def produce():
        owner_token = observability.owner.set(owner)
        trace_token = observability.trace_id.set(turn_id)
        started = time.perf_counter()
        status = "error"
        try:
            async with aclosing(producer) as stream:
                async for event in stream:
                    # Persist facts from the actual stream, never question/answer content.
                    try:
                        lines = event.splitlines()
                        kind = next(line[6:].strip() for line in lines if line.startswith("event:"))
                        data = json.loads(next(line[5:].strip() for line in lines if line.startswith("data:")))
                        common = {"owner": owner, "trace_id": turn_id}
                        if kind == "tool_end":
                            name = data.get("tool_name")
                            error = data.get("error")
                            observability.record("tool", tool=name, duration_ms=data.get("elapsed_ms"),
                                status="error" if error else "success", **common)
                            if name == "search_knowledge":
                                result = data.get("result") or {}
                                hits = len(result.get("refs", [])) if "refs" in result else result.get("hits")
                                observability.record("retrieval", status="error" if error else "success",
                                    duration_ms=data.get("elapsed_ms"), data={"hits": hits}, **common)
                        elif kind == "notice" and data.get("code") in ("planner_fallback", "run_timeout", "step_limit", "duplicate_action"):
                            observability.record("fallback", status="fallback", **common)
                        elif kind == "reset":
                            observability.record("fallback", status="fallback", **common)
                        elif kind == "error":
                            observability.record("error", status="error", **common)
                        elif kind == "done":
                            status = "cancelled" if data.get("state") == "interrupted" else "success"
                    except (ValueError, TypeError, StopIteration, AttributeError):
                        pass
                    await q.put(event)
        except asyncio.CancelledError:
            status = "cancelled"
            await q.put(agent.sse("done",dict(id=turn_id,state="interrupted",mode="stopped")))
        finally:
            observability.record("run", owner=owner, trace_id=turn_id, status=status,
                                 duration_ms=round((time.perf_counter()-started)*1000, 2))
            observability.owner.reset(owner_token)
            observability.trace_id.reset(trace_token)
            await q.put(None)
    task = asyncio.create_task(produce())
    active[turn_id]=(owner,task)
    try:
        while (event := await q.get()) is not None:
            yield event
    finally:
        active.pop(turn_id,None)
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
