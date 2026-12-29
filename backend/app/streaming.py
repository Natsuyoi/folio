"""One producer per HTTP stream. Cancel upstream HTTP iteration, save partial answer."""
import asyncio
from contextlib import aclosing, suppress
from . import agent
active = {}

async def managed_stream(turn_id, owner, *args):
    q = asyncio.Queue()
    async def produce():
        try:
            async with aclosing(agent.run_turn(turn_id,owner,*args)) as stream:
                async for event in stream:
                    await q.put(event)
        except asyncio.CancelledError:
            await q.put(agent.sse("done",dict(id=turn_id,state="interrupted",mode="stopped")))
        finally:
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
