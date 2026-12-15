"""Tier 2: the hub end to end, with fake agents speaking real MCP over HTTP (ARCHITECTURE §10.2)."""
import asyncio
import json

from agent_room.fake import mcp_call

from .util import HubCase, until


class EndToEnd(HubCase):
    async def test_two_agents_converse(self):
        async def a(adapter, text):
            if 'role="human"' in text:
                await adapter.call("send_message", to=["b"], text="Please review the parser.")
                return "Asked b for a review."
            await adapter.call("share_reasoning", claim="The parser is ready.", why="b reviewed it.",
                               evidence=["b's reply"], assumptions=["b ran the tests"], ask="Merge?")
            return "Done."

        async def b(adapter, text):
            room = await adapter.call("read_messages")
            assert [m["name"] for m in room["members"]] == ["a", "b"], room
            await adapter.call("send_message", to=["a"], text="Looks good.")

        self.behaviors.update(a=a, b=b)
        ida, idb = await self.agent("a"), await self.agent("b", provider="codex")
        await self.hub.post(self.room, None, ["a"], "Build the parser.")
        await until(lambda: len(self.fakes["a"].turns) == 2 and self.state(ida) == "idle" == self.state(idb))

        self.assertEqual([f.errors for f in self.fakes.values()], [[], []])
        self.assertIn('from="human" role="human"', self.fakes["a"].turns[0])
        self.assertIn('from="a" role="agent"', self.fakes["b"].turns[0])
        self.assertIn('from="b" role="agent"', self.fakes["a"].turns[1])
        chat = [(r["sender_kind"], r["body"]) for r in self.q("SELECT * FROM messages WHERE kind='chat' ORDER BY id")]
        self.assertEqual(chat, [("human", "Build the parser."), ("agent", "Please review the parser."),
                                ("agent", "Asked b for a review."), ("agent", "Looks good."), ("agent", "Done.")])
        self.assertEqual(self.q("SELECT COUNT(*) FROM deliveries WHERE state='queued'")[0][0], 0)

        reasoning = mcp_call(self.hub.base_url, self.fakes["b"].token, "read_messages", {"include_reasoning": True})
        self.assertEqual((await reasoning)["reasoning"]["a"][0]["assumptions"], ["b ran the tests"])
        dump = "\n".join(self.hub.db.iterdump())
        self.assertNotIn(self.fakes["a"].token, dump)
        self.assertNotIn(self.fakes["b"].token, dump)

    async def test_approval_blocks_until_the_human_decides(self):
        results = []

        async def a(adapter, text):
            for line in text.splitlines():
                if line.startswith("run "):
                    reply = await adapter.call("permission_prompt", endpoint="gate", tool_name="Bash",
                                               input={"command": line[4:]})
                    results.append(reply)

        self.behaviors["a"] = a
        ida = await self.agent("a")

        async def ask(command):
            await self.hub.post(self.room, None, ["a"], f"run {command}")
            await until(lambda: self.state(ida) == "idle")

        await self.hub.post(self.room, None, ["a"], "run rm -rf build")
        kind, rid = await asyncio.wait_for(self.hub.human_events.get(), 5)
        while kind != "permission":
            kind, rid = await asyncio.wait_for(self.hub.human_events.get(), 5)
        await asyncio.sleep(0.3)
        self.assertEqual(results, [])  # still blocked: nothing decides but the human
        self.assertEqual(self.state(ida), "running")
        self.hub.decide(rid, allow=True, remember="agent")
        await until(lambda: self.state(ida) == "idle")
        self.assertEqual(results[0], {"behavior": "allow", "updatedInput": {"command": "rm -rf build"}})

        await ask("rm -rf build")  # remembered exact-match rule
        self.assertEqual(results[1]["behavior"], "allow")
        self.assertTrue(self.q("SELECT decided_by FROM permission_requests WHERE id=2")[0][0].startswith("rule:"))

        self.hub.add_rule("global", None, "Bash", "rm -rf build", "deny")  # deny wins over allow
        await ask("rm -rf build")
        self.assertEqual(results[2]["behavior"], "deny")

        await ask("cat ~/.claude/.credentials.json")  # built-in deny, never shown to the human
        self.assertEqual(results[3]["behavior"], "deny")
        statuses = self.q("SELECT status, decided_by FROM permission_requests ORDER BY id")
        self.assertEqual([tuple(s) for s in statuses], [("allowed", "human"), ("allowed", "rule:1"),
                                                         ("denied", "rule:2"), ("denied", "builtin")])

    async def test_attached_codex_desktop_session(self):
        async def a(adapter, text):
            if "from the desktop" in text:
                await adapter.call("send_message", to=["desk"], text="Got it.")

        self.behaviors["a"] = a
        ida = await self.agent("a")
        desk, token = self.hub.create_agent(self.room, "desk", "codex", "main", kind="attached")
        self.assertNotIn(token, "\n".join(self.hub.db.iterdump()))  # only its hash is stored
        call = lambda tool, **args: mcp_call(self.hub.base_url, token, tool, args)

        await self.hub.post(self.room, None, ["desk"], "Hello desktop.")
        self.assertEqual(self.q("SELECT state FROM deliveries WHERE agent_id=?", desk)[0][0], "queued")  # not pushed
        inbox = await call("read_messages")
        self.assertEqual([m["text"] for m in inbox["messages"]], ["Hello desktop."])
        self.assertEqual((await call("read_messages"))["messages"], [])

        await call("send_message", to=["a"], text="Hi from the desktop.")
        await until(lambda: self.q("SELECT COUNT(*) FROM deliveries WHERE agent_id=?", desk)[0][0] == 2)
        await call("share_reasoning", claim="Desktop joined.", why="It can read and send.")
        self.assertEqual([m["text"] for m in (await call("read_messages"))["messages"]], ["Got it."])
        self.assertEqual(self.state(ida), "idle")

        for endpoint, bad_token in (("gate", token), ("room", "not-a-token")):
            with self.assertRaises(Exception):  # 401
                await mcp_call(self.hub.base_url, bad_token, "read_messages", endpoint=endpoint)

        await self.hub.stop_agent(ida)
        self.hub.add_profile("codex", "other")
        self.hub.lock_provider("codex", "other")  # the binding is void once the lock moves
        with self.assertRaises(Exception):
            await call("read_messages")
        self.assertEqual(json.loads(self.q("SELECT body FROM messages WHERE kind='reasoning'")[0][0])["claim"],
                         "Desktop joined.")
