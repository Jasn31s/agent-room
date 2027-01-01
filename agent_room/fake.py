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
    headers = {"Authorization": f"Bearer {token}"}
    async with httpx2.AsyncClient(headers=headers, timeout=None, trust_env=False) as http:  # loopback: never a proxy
        async with Client(streamable_http_client(f"{base_url}/mcp/{endpoint}", http_client=http)) as client:
            await client.list_tools()  # as a real CLI does on connecting; the client checks results against it
            result = await client.call_tool(tool, args or {})
    text = "".join(getattr(c, "text", "") for c in result.content)
    if result.is_error:
        raise RuntimeError(text)
    return json.loads(text)


class FakeAdapter:
    def __init__(self, hub, agent, behavior=None, report=None):
        self.hub, self.agent_id = hub, agent["id"]
        self.behavior = behavior
        self.report = report or self.expected_config  # what the "CLI" reports at startup; tests vary it (§9)
        self.turns, self.steers, self.errors = [], [], []
        self.resumed_from = None
        self.stopped = False
        self._task = None

    def expected_config(self, mode):
        return {"version": "fake-1", "mode": mode}

    async def start(self, *, mode, resume_id, token, base_url, emit, ask):
        """`emit` and `ask` are bound to this launch: once it ends, the hub ignores the one and denies the other."""
        self.token, self.base_url, self.resumed_from, self.emit, self.ask = token, base_url, resume_id, emit, ask
        await emit({"type": "session", "session_id": resume_id or f"fake-{uuid.uuid4()}"})
        return self.report(mode)

    async def think(self, model=None, effort=None):
        self.brain = (model, effort)

    async def send(self, text, steer=False):
        """Returning means the turn was accepted; raising means it definitely was not (§3)."""
        if steer:
            self.steers.append(text)
            return
        self.turns.append(text)
        self._task = asyncio.create_task(self._turn(text))

    async def _turn(self, text):
        await self.emit({"type": "state", "state": "running"})
        try:
            reply = await self.behavior(self, text) if self.behavior else None
            if reply:
                await self.emit({"type": "text", "text": reply})
        except Exception as e:
            self.errors.append(repr(e))
        finally:
            await self.emit({"type": "state", "state": "idle"})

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
