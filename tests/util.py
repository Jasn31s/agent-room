import asyncio
import logging
import tempfile
from unittest import IsolatedAsyncioTestCase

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


class HubCase(IsolatedAsyncioTestCase):
    """A hub on a temp dir, its MCP server on a free port, claude/main and codex/main locked, room `demo`."""

    async def asyncSetUp(self):
        self.dir = tempfile.mkdtemp()
        self.behaviors, self.reports, self.fakes = {}, {}, {}
        self.hub = Hub(self.dir, self.factory)
        self.server, self.server_task = await serve(self.hub)
        for provider in ("claude", "codex"):
            self.hub.add_profile(provider, "main")
            self.hub.lock_provider(provider, "main")
        self.room = self.hub.create_room("demo", self.dir)

    def factory(self, hub, agent):
        kwargs = {"report": self.reports[agent["name"]]} if agent["name"] in self.reports else {}
        fake = FakeAdapter(hub, agent, self.behaviors.get(agent["name"]), **kwargs)
        self.fakes[agent["name"]] = fake
        return fake

    async def asyncTearDown(self):
        await self.hub.close()
        self.server.should_exit = True
        await self.server_task

    def q(self, sql, *args):
        return self.hub.db.execute(sql, args).fetchall()

    def state(self, agent_id):
        return self.hub.agent(agent_id)["state"]

    async def agent(self, name, provider="claude", mode="strict", start=True):
        agent_id, _ = self.hub.create_agent(self.room, name, provider, "main", mode)
        if start:
            await self.hub.start_agent(agent_id)
        return agent_id
