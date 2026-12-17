"""M2 tier 2: the hub end to end with the real Claude and Codex adapters and their simulated CLIs (AC-8).

    uv run --locked python -m unittest -v tests.m2_e2e

Mirrors tests/test_e2e.py: the CLIs reach the hub over the real MCP HTTP transport with their
launch tokens; an approval blocks until the human decides; a restart relaunches nothing.
"""
import asyncio
import json
import os

from agent_room.hub import Hub
from agent_room.server import serve

from .m2_util import M2Case
from .util import until


def gone(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


class EndToEnd(M2Case):
    async def test_simulated_claude_and_codex_converse_over_mcp(self):
        ida = await self.launch("a", "claude", "e2e")
        idb = await self.launch("b", "codex", "e2e")
        await self.hub.post(self.room, None, ["a"], "Build the parser.")

        await until(lambda: self.hub.pending or self.failures(idb) or self.failures(ida))  # b asks to run the tests
        rid = next(iter(self.hub.pending))
        await asyncio.sleep(0.3)
        self.assertIn(rid, self.hub.pending)  # still blocked: nothing decides but the human
        self.assertEqual((self.state(idb), self.report(idb)["done"]), ("running", self.steps(idb) - 6))
        self.hub.decide(rid, allow=True)

        await until(lambda: len(self.hub.pending) == 1 and min(self.hub.pending) != rid or self.failures(ida))
        self.hub.decide(min(self.hub.pending), allow=False, note="not yet")  # a asks to push
        for agent_id in (ida, idb):
            await until(lambda: self.report(agent_id)["done"] == self.steps(agent_id) and self.state(agent_id) == "idle"
                        or bool(self.failures(agent_id)))
            self.assertEqual(self.failures(agent_id), [])

        chat = [(r["sender_kind"], r["body"]) for r in self.q("SELECT * FROM messages WHERE kind='chat' ORDER BY id")]
        self.assertEqual(chat, [("human", "Build the parser."), ("agent", "Please review the parser."),
                                ("agent", "Asked b for a review."), ("agent", "Looks good."), ("agent", "Reviewed."),
                                ("agent", "Done; the push was not allowed.")])
        self.assertEqual(self.q("SELECT COUNT(*) FROM deliveries WHERE state='queued'")[0][0], 0)
        self.assertEqual([tuple(r) for r in self.q("SELECT tool, status, decided_by FROM permission_requests ORDER BY id")],
                         [("commandExecution", "allowed", "human"), ("Bash", "denied", "human")])
        reasoning = [(r[0], json.loads(r[1])) for r in self.q("SELECT source, body FROM messages WHERE kind='reasoning' ORDER BY id")]
        self.assertEqual([source for source, _ in reasoning], ["provider", "self"])
        self.assertEqual(reasoning[0][1], {"summary": "The tests pass."})
        self.assertEqual(reasoning[1][1]["assumptions"], ["b ran the tests"])
        dump = "\n".join(self.hub.db.iterdump())
        for agent_id in (ida, idb):
            self.assertNotIn(self.report(agent_id)["env"]["AGENT_ROOM_TOKEN"], dump)

        pids = [self.report(agent_id)["pid"] for agent_id in (ida, idb)]
        await self.hub.close()  # a restart: the processes end with the hub, and the next hub relaunches nothing
        self.server.should_exit = True
        await asyncio.wait_for(self.server_task, 10)
        self.hub = Hub(self.dir, self.make)
        self.server, self.server_task = await serve(self.hub)
        await asyncio.sleep(0.3)
        self.assertTrue(all(gone(pid) for pid in pids))
        self.assertEqual(self.hub.launches, {})
        self.assertEqual([self.state(i) for i in (ida, idb)], ["stopped", "stopped"])
        self.assertEqual([self.report(i)["pid"] for i in (ida, idb)], pids)  # no CLI was started again
        self.assertEqual(self.q("SELECT COUNT(*) FROM permission_requests WHERE status='pending'")[0][0], 0)


if __name__ == "__main__":
    import unittest
    unittest.main()
