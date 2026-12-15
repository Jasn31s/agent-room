"""A scripted stand-in for a vendor CLI, used by tests (ARCHITECTURE §10.2).

Each turn runs `behavior(adapter, text)`, which talks to the hub the way a real CLI's model would:
over the real MCP HTTP transport, authenticated by its launch token.
"""
import asyncio
import json
import uuid

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client


async def mcp_call(base_url, token, tool, args=None, endpoint="room"):
    """Call one MCP tool as an agent. Returns the parsed JSON result; raises on a tool error."""
    async with httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"}, timeout=None) as http:
        async with Client(streamable_http_client(f"{base_url}/mcp/{endpoint}", http_client=http)) as client:
            result = await client.call_tool(tool, args or {})
    text = "".join(getattr(c, "text", "") for c in result.content)
    if result.is_error:
        raise RuntimeError(text)
    return json.loads(text)


class FakeAdapter:
    def __init__(self, hub, agent, behavior=None, report=lambda mode: {"mode": mode}):
        self.hub, self.agent_id = hub, agent["id"]
        self.behavior = behavior
        self.report = report      # what the "CLI" reports at startup; tests vary it to exercise §9
        self.turns, self.steers, self.errors = [], [], []
        self.resumed_from = None
        self.stopped = False
        self._task = None

    def expected_config(self, mode):
        return {"mode": mode}

    async def start(self, *, mode, resume_id, token, base_url):
        self.token, self.base_url, self.resumed_from = token, base_url, resume_id
        await self.hub.emit(self.agent_id, {"type": "session", "session_id": resume_id or f"fake-{uuid.uuid4()}"})
        return self.report(mode)

    async def send(self, text, steer=False):
        if steer:
            self.steers.append(text)
            return
        self.turns.append(text)
        self._task = asyncio.create_task(self._turn(text))

    async def _turn(self, text):
        await self.hub.emit(self.agent_id, {"type": "state", "state": "running"})
        try:
            reply = await self.behavior(self, text) if self.behavior else None
            if reply:
                await self.hub.emit(self.agent_id, {"type": "text", "text": reply})
        except Exception as e:
            self.errors.append(repr(e))
        finally:
            await self.hub.emit(self.agent_id, {"type": "state", "state": "idle"})

    async def call(self, tool, endpoint="room", **args):
        return await mcp_call(self.base_url, self.token, tool, args, endpoint)

    async def interrupt(self):
        if self._task:
            self._task.cancel()

    async def stop(self):
        self.stopped = True
        if self._task and self._task is not asyncio.current_task():
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)  # finish before the hub closes its db
