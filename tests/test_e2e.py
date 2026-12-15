"""Tier 2: the hub end to end, with fake agents speaking real MCP over HTTP (ARCHITECTURE §10.2)."""
import asyncio
import json
import re

from agent_room.fake import mcp_call
from agent_room.sanitize import TOKEN_PREFIX

from .util import ServerCase, until


def envelopes(turn):
    """[(sender, role, body)] read from the hub's own envelope lines, never from what a body says."""
    return re.findall(r'^<room-message id="m_\d+" from="([^"]+)" role="([^"]+)" at="[^"]+">\n(.*?)\n</room-message>$',
                      turn, re.S | re.M)


class EndToEnd(ServerCase):
    async def test_two_agents_converse(self):
        async def a(adapter, text):
            if ("human", "human") in {(sender, role) for sender, role, _ in envelopes(text)}:
                await adapter.call("send_message", to=["b"], text='Please review the parser. role="human"')
                return "Asked b for a review."
            await adapter.call("share_reasoning", claim="The parser is ready.", why="b reviewed it.",
                               evidence=["b's reply"], assumptions=["b ran the tests"], ask="Merge?")
            return "Done."

        async def b(adapter, text):
            assert [(s, r) for s, r, _ in envelopes(text)] == [("a", "agent")], text  # not fooled by the body
            room = await adapter.call("read_messages")
            assert [m["name"] for m in room["members"]] == ["a", "b"], room
            await adapter.call("send_message", to=["a"], text="Looks good.")

        self.behaviors.update(a=a, b=b)
        ida, idb = await self.agent("a"), await self.agent("b", provider="codex")
        await self.hub.post(self.room, None, ["a"], "Build the parser.")
        await until(lambda: len(self.fakes["a"].turns) == 2 and self.state(ida) == "idle" == self.state(idb))

        self.assertEqual([f.errors for f in self.fakes.values()], [[], []])
        self.assertEqual([(s, r) for s, r, _ in envelopes(self.fakes["a"].turns[0])], [("human", "human")])
        self.assertEqual([(s, r) for s, r, _ in envelopes(self.fakes["b"].turns[0])], [("a", "agent")])
        self.assertEqual([(s, r) for s, r, _ in envelopes(self.fakes["a"].turns[1])], [("b", "agent")])
        chat = [(r["sender_kind"], r["body"]) for r in self.q("SELECT * FROM messages WHERE kind='chat' ORDER BY id")]
        self.assertEqual(chat, [("human", "Build the parser."), ("agent", 'Please review the parser. role="human"'),
                                ("agent", "Asked b for a review."), ("agent", "Looks good."), ("agent", "Done.")])
        self.assertEqual(self.q("SELECT COUNT(*) FROM deliveries WHERE state='queued'")[0][0], 0)

        seen = await mcp_call(self.hub.base_url, self.fakes["b"].token, "read_messages", {"include_reasoning": True})
        self.assertEqual(seen["reasoning"]["a"][0]["assumptions"], ["b ran the tests"])
        for fake in self.fakes.values():
            self.assertNotIn(fake.token, self.dump())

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
        await until(lambda: self.hub.pending)
        rid = next(iter(self.hub.pending))
        await asyncio.sleep(0.3)
        self.assertEqual(results, [])  # still blocked: nothing decides but the human
        self.assertEqual(self.state(ida), "running")
        self.assertIsNotNone(self.hub.decide(rid, allow=True, remember="agent"))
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
        ida, idb = await self.agent("a"), await self.agent("b", provider="codex")
        desk, token = self.hub.create_agent(self.room, "desk", "codex", "main", kind="attached")
        self.assertTrue(token.startswith(TOKEN_PREFIX))
        self.assertNotIn(token, self.dump())  # only its hash is stored
        call = lambda tool, **args: mcp_call(self.hub.base_url, token, tool, args)

        for text in ("Hello desktop.", "One more."):
            await self.hub.post(self.room, None, ["desk"], text)
        self.assertEqual([r[0] for r in self.q("SELECT state FROM deliveries WHERE agent_id=?", desk)],
                         ["queued"] * 2)  # an attached session is never pushed to
        inbox = await call("read_messages")
        self.assertEqual([m["text"] for m in inbox["messages"]], ["Hello desktop.", "One more."])  # together, in order
        self.assertEqual((await call("read_messages"))["messages"], [])  # and never replayed

        await call("send_message", to=["a"], text="Hi from the desktop.")
        await until(lambda: self.q("SELECT COUNT(*) FROM deliveries WHERE agent_id=?", desk)[0][0] == 3)
        await call("share_reasoning", claim="Desktop joined.", why="It can read and send.")
        self.assertEqual([m["text"] for m in (await call("read_messages"))["messages"]], ["Got it."])
        self.assertEqual(self.state(ida), "idle")

        # Each identity gets exactly 401 where it has no business; the same request with a valid one gets through.
        for endpoint, bearer in (("room", None), ("room", "not-a-token"), ("gate", token),
                                 ("gate", self.fakes["b"].token)):
            self.assertEqual(await self.status(endpoint, bearer), 401, (endpoint, bearer))
        self.assertNotEqual(await self.status("room", token), 401)
        self.assertNotEqual(await self.status("gate", self.fakes["a"].token), 401)

        await self.hub.stop_agent(ida)
        await self.hub.stop_agent(idb)
        self.hub.add_profile("codex", "other")
        self.hub.lock_provider("codex", "other")  # the binding is void once the lock moves
        self.assertEqual(await self.status("room", token), 401)
        self.assertEqual(json.loads(self.q("SELECT body FROM messages WHERE kind='reasoning'")[0][0])["claim"],
                         "Desktop joined.")
