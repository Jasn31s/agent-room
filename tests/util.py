import asyncio
import logging
import tempfile
from unittest import IsolatedAsyncioTestCase

import httpx2

from agent_room.fake import FakeAdapter
from agent_room.hub import Hub
from agent_room.server import serve

logging.disable(logging.INFO)


async def until(pred, timeout=10.0):
    for _ in range(int(timeout / 0.02)):
        if pred():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("condition not met in time")


class Held(FakeAdapter):
    """A fake whose start, send and stop can each be held open at a known point, or made to fail."""

    def __init__(self, hub, agent, behavior=None, **kwargs):
        super().__init__(hub, agent, behavior, **kwargs)
        self.entered = {phase: asyncio.Event() for phase in ("start", "send", "stop")}
        self.release = {phase: asyncio.Event() for phase in self.entered}
        for event in self.release.values():
            event.set()
        self.fail = set()

    async def _gate(self, phase):
        self.entered[phase].set()
        await self.release[phase].wait()
        if phase in self.fail:
            raise RuntimeError(f"simulated {phase} failure")

    async def start(self, **kwargs):
        report = await super().start(**kwargs)
        await self._gate("start")
        return report

    async def send(self, text, steer=False):
        await self._gate("send")
        await super().send(text, steer)

    async def stop(self):
        await self._gate("stop")
        await super().stop()


class HubCase(IsolatedAsyncioTestCase):
    """A hub on a private temp dir: claude/main and codex/main locked, room `demo`. No HTTP."""

    http = False        # ServerCase turns the MCP endpoints on
    adapter = FakeAdapter

    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.behaviors, self.reports, self.fakes = {}, {}, {}
        self.hub = Hub(self.dir, self.factory)
        self.addAsyncCleanup(self._shutdown)
        if self.http:
            self.server, self.server_task = await serve(self.hub)
        for provider in ("claude", "codex"):
            self.hub.add_profile(provider, "main")
            self.hub.lock_provider(provider, "main")
        self.room = self.hub.create_room("demo", self.dir)

    def factory(self, hub, agent):
        kwargs = {"report": self.reports[agent["name"]]} if agent["name"] in self.reports else {}
        fake = self.adapter(hub, agent, self.behaviors.get(agent["name"]), **kwargs)
        self.fakes[agent["name"]] = fake
        return fake

    async def _shutdown(self):
        for fake in self.fakes.values():  # nothing may stay held open past the test
            for event in getattr(fake, "release", {}).values():
                event.set()
        try:
            await self.hub.close()  # first: it denies blocked approvals, which lets the server exit
        finally:
            if self.http:
                self.server.should_exit = True
                await asyncio.wait_for(self.server_task, 10)

    def q(self, sql, *args):
        return self.hub.db.execute(sql, args).fetchall()

    def state(self, agent_id):
        return self.hub.agent(agent_id)["state"]

    def dump(self):
        return "\n".join(self.hub.db.iterdump())

    async def agent(self, name, provider="claude", mode="strict", start=True):
        agent_id, _ = self.hub.create_agent(self.room, name, provider, "main", mode)
        if start:
            await self.hub.start_agent(agent_id)
        return agent_id

    async def send(self, sender_id, to, text):
        """Post a message. A sender never waits on a recipient, so this fails fast if it would."""
        return await asyncio.wait_for(self.hub.post(self.room, sender_id, to, text), 2)

    async def answer(self, agent_id, tool, tool_input):
        """A permission answer that must not need the human. Fails fast instead of waiting for one."""
        return await asyncio.wait_for(self.hub.request_permission(agent_id, tool, tool_input), 2)

    async def ask(self, agent_id, tool="Bash", **tool_input):
        """Start a permission request and return (task, request id) once the human would see it."""
        before = set(self.hub.pending)
        task = asyncio.create_task(self.hub.request_permission(agent_id, tool, tool_input))
        await asyncio.sleep(0)
        new = set(self.hub.pending) - before
        return task, (new.pop() if new else None)


class ServerCase(HubCase):
    http = True

    async def status(self, endpoint, bearer=None):
        """The HTTP status the endpoint gives an identity, before any MCP handling."""
        headers = {"Authorization": "Bearer " + bearer} if bearer else {}
        async with httpx2.AsyncClient(base_url=self.hub.base_url, trust_env=False) as client:
            return (await client.post("/mcp/" + endpoint, headers=headers, json={})).status_code
