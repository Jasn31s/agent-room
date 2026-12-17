"""Regressions for the M2 functional verification (M2_FUNCTIONAL_VERIFICATION.md, audit/m2-independent at d3e9cf4).

    uv run --locked python -m unittest -v tests.m2_remediation

B1: ACP takes only an update of its own session, during a prompt it can tell apart, as acknowledgement.
B2: ACP history replayed by session/load is not part of the next answer.
B3: a malformed JSON-RPC response neither fails nor completes a request.
And the secondary findings: line length, an interrupt before Codex names its turn, the Codex permissions record.

Class Reverification: the five failures of the reverification (M2_REVERIFICATION.md, audit/m2-independent at
b1960e6). Each frame grouping must give the same outcome, whether the CLI writes its lines apart or together.
"""
import asyncio
import json
import unittest

from agent_room.adapters.process import Child
from agent_room.hub import Hub
from agent_room.server import serve

from .m2_util import M2Case, write_scenario
from .util import until


def chunk(text, sid="sess_demo", kind="agent_message_chunk"):
    update = {"sessionUpdate": kind, "content": {"type": "text", "text": text}}
    return {"send": {"jsonrpc": "2.0", "method": "session/update", "params": {"sessionId": sid, "update": update}}}


prompt = ("turn", 0, 1)  # the CLI receives one turn (Codex turn/start, ACP session/prompt)
end = {"send": {"jsonrpc": "2.0", "id": "$id:session/prompt", "result": {"stopReason": "end_turn"}}}
reject = ("refuse", 1, None)  # an error answer to the last request received
ping = {"send": {"jsonrpc": "2.0", "id": 99, "method": "audit/ping", "params": {}}}
pong = {"recv": {"jsonrpc": "2.0", "id": 99, "error": {"code": -32601, "message": "*"}}}  # proves the reader got here


class Remediation(M2Case):
    def rows(self, agent_id):
        states = self.q("SELECT state FROM deliveries WHERE agent_id=? ORDER BY message_id", agent_id)
        texts = self.q("SELECT body FROM messages WHERE sender_agent_id=? AND kind='chat' ORDER BY id", agent_id)
        return [r[0] for r in states], [r[0] for r in texts]

    def settled(self, agent_id, state="idle"):
        launch = self.hub.launches.get(agent_id)
        return (self.report(agent_id)["done"] == self.steps(agent_id) and self.state(agent_id) == state
                and launch is not None and (launch.delivery is None or launch.delivery.done()))

    async def finish(self, agent_id):
        await until(lambda: self.failures(agent_id) or self.settled(agent_id))
        self.assertEqual(self.failures(agent_id), [])
        return self.rows(agent_id)

    async def restart(self):
        await self.hub.close()
        self.server.should_exit = True
        await asyncio.wait_for(self.server_task, 10)
        self.hub = Hub(self.dir, self.make)
        self.server, self.server_task = await serve(self.hub)

    # ---- B1 ------------------------------------------------------------------------------

    async def test_b1_an_update_of_another_session_is_no_acknowledgement(self):
        agent_id = await self.launch("a", "antigravity", prompt, chunk("OTHER", "elsewhere"), reject)
        await self.hub.post(self.room, None, "a", "one")
        self.assertEqual(await self.finish(agent_id), (["queued"], []))

    async def test_b1_an_update_that_is_no_turn_output_is_no_acknowledgement(self):
        commands = {"send": {"jsonrpc": "2.0", "method": "session/update", "params": {"sessionId": "sess_demo", "update": {
            "sessionUpdate": "available_commands_update", "availableCommands": []}}}}
        agent_id = await self.launch("a", "antigravity", prompt, commands, reject)
        await self.hub.post(self.room, None, "a", "one")
        self.assertEqual(await self.finish(agent_id), (["queued"], []))

    async def test_b1_a_steer_into_a_running_acp_turn_waits_for_idle(self):
        agent_id = await self.launch("a", "antigravity", prompt, chunk("A"), {"sleep": 1.0}, ping, pong, chunk("B"), end,
                                     prompt, chunk("C"), end)
        await self.hub.post(self.room, None, "a", "one")
        await until(lambda: self.rows(agent_id)[0] == ["delivered"])
        self.assertEqual(self.state(agent_id), "running")
        await self.hub.post(self.room, None, "a", "two")  # the human steers while the first turn runs
        await until(lambda: self.hub.launches[agent_id].delivery.done())
        self.assertEqual(self.rows(agent_id)[0], ["delivered", "queued"])  # no second prompt was sent: the fake's
        # ping is answered before anything else, else it fails; once the turn ends "two" goes out as a new prompt
        self.assertEqual(await self.finish(agent_id), (["delivered", "delivered"], ["AB", "C"]))

    # ---- B2 ------------------------------------------------------------------------------

    async def test_b2_history_replayed_by_session_load_is_not_part_of_the_next_answer(self):
        agent_id = await self.launch("a", "antigravity", prompt, chunk("OLD"), end)
        await self.hub.post(self.room, None, "a", "one")
        self.assertEqual(await self.finish(agent_id), (["delivered"], ["OLD"]))
        await self.restart()
        self.assertFalse(self.hub.launches)
        steps = self.script(agent_id, prompt, chunk("NEW"), end)
        n = next(j for j, s in enumerate(steps) if s.get("recv", {}).get("method") == "session/load")
        history = [chunk("one", kind="user_message_chunk"), chunk("OLD"),
                   {"send": {"jsonrpc": "2.0", "method": "session/update", "params": {"sessionId": "sess_demo", "update": {
                       "sessionUpdate": "tool_call", "toolCallId": "old_1", "kind": "edit", "status": "completed",
                       "title": "an edit of the earlier session"}}}}]
        steps[n + 1:n + 1] = history  # streamed before the load response, as the ACP schema says
        write_scenario(self.home(agent_id), steps)
        await self.hub.start_agent(agent_id)
        self.assertEqual(self.rows(agent_id)[1], ["OLD"])
        await self.hub.post(self.room, None, "a", "two")
        self.assertEqual(await self.finish(agent_id), (["delivered"] * 2, ["OLD", "NEW"]))
        self.assertEqual(self.q("SELECT COUNT(*) FROM events WHERE agent_id=? AND type='tool'", agent_id)[0][0], 0)

    # ---- B3 ------------------------------------------------------------------------------

    async def test_b3_an_id_only_response_neither_fails_nor_completes_the_request(self):
        for provider in ("codex", "antigravity"):
            with self.subTest(provider=provider):
                name = provider[:2]
                early = {"send": {"id": "$id", "jsonrpc": "2.0"}}
                agent_id = await self.launch(name, provider, prompt, early, {"sleep": 0.2}, ("turn", 1, None), ping, pong)
                await self.hub.post(self.room, None, name, "one")
                states, texts = await self.finish(agent_id)
                await self.hub.stop_agent(agent_id)
                self.assertEqual((states, len(texts)), (["delivered"], 1))

    async def test_b3_a_success_that_says_nothing_ends_the_launch(self):
        for provider, reason in (("codex", "unusable answer to turn/start"), ("antigravity", "no answer to session/prompt")):
            with self.subTest(provider=provider):  # Codex names no turn; ACP gives no stopReason
                name = provider[:2]
                agent_id = await self.launch(name, provider, prompt, {"send": {"jsonrpc": "2.0", "id": "$id", "result": {}}})
                await self.hub.post(self.room, None, name, "one")
                await until(lambda: self.state(agent_id) == "stopped")
                self.assertEqual(self.rows(agent_id), (["queued"], []))  # offered again at the next start
                self.assertEqual(self.hub.agent(agent_id)["state_reason"], "CLI exited: " + reason)

    # ---- secondary findings ----------------------------------------------------------------

    async def test_a_line_longer_than_the_limit_never_reaches_the_adapter(self):
        def padded(size):
            line = {"type": "result", "subtype": "success", "is_error": False, "result": "PADDED", "session_id": "s"}
            line["result"] += "x" * (size - len(json.dumps(line)))
            assert len(json.dumps(line)) == size
            return {"send": line}

        sizes = (Child.MAX_LINE, Child.MAX_LINE + 1, Child.MAX_LINE + 100)
        agent_id = await self.launch("a", "claude", ("turn", 0, 2), *map(padded, sizes),
                                     {"send": {"type": "result", "subtype": "success", "is_error": False, "result": "FINAL"}})
        await self.hub.post(self.room, None, "a", "one")
        await until(lambda: self.failures(agent_id) or "FINAL" in self.rows(agent_id)[1])  # the last line, persisted
        _, texts = await self.finish(agent_id)
        self.assertEqual(len(texts), 2, [t[:20] for t in texts])  # the line of exactly MAX_LINE bytes, then FINAL
        self.assertTrue(texts[0].startswith("PADDED"))
        self.assertEqual(texts[1], "FINAL")

    async def test_an_interrupt_before_codex_names_its_turn_is_refused(self):
        agent_id = await self.launch("c", "codex", ("interrupt", 0, 1), {"sleep": 0.6}, ("interrupt", 1, None))
        adapter = self.made["c"]
        await self.hub.post(self.room, None, "c", "one")
        lines = (self.home(agent_id) / "scenario.jsonl").read_text().splitlines()
        await until(lambda: self.report(agent_id)["done"] >= lines.index('{"sleep": 0.6}'))  # turn/start received
        self.assertIsNone(adapter.turn_id)
        with self.assertRaisesRegex(RuntimeError, "no turn to interrupt"):
            await adapter.interrupt()  # said, not silently dropped: nothing is sent
        await until(lambda: adapter.turn_id)
        await adapter.interrupt()
        self.assertEqual(await self.finish(agent_id), (["delivered"], []))

    async def test_a_codex_permissions_request_is_recorded_as_denied(self):
        agent_id = await self.launch("c", "codex", ("approvals", 0, 3), ("approvals", 13, 15), ("approvals", 21, None))
        await self.hub.post(self.room, None, "c", "one")
        await self.finish(agent_id)  # the fake asserts the empty grant
        rows = self.q("SELECT tool, status, decided_by FROM permission_requests WHERE agent_id=?", agent_id)
        self.assertEqual([tuple(r) for r in rows], [("item/permissions/requestApproval", "denied", "builtin")])



def lines(*frames):
    """Several JSON lines in one write: the reader gets them in one chunk, before any task it wakes can run."""
    return {"line": "\n".join(map(json.dumps, frames))}


def grouped(*frames):
    """The same frames written apart, then together."""
    return [("apart", [step for f in frames for step in (lines(f), {"sleep": 0.3})][:-1]), ("together", [lines(*frames)])]


class Reverification(M2Case):
    rows, settled, finish = Remediation.rows, Remediation.settled, Remediation.finish

    async def test_r1_acp_output_after_the_prompt_is_answered_is_no_part_of_it(self):
        refusal = {"jsonrpc": "2.0", "id": 4, "error": {"code": -32602, "message": "invalid prompt"}}
        answer = {"jsonrpc": "2.0", "id": 4, "result": {"stopReason": "end_turn"}}
        for frames, expected in (((refusal, chunk("LATE")["send"]), (["queued"], [])),        # refused: retried later
                                 ((chunk("EARLY")["send"], answer, chunk("LATE")["send"]), (["delivered"], ["EARLY"]))):
            for grouping, steps in grouped(*frames):
                with self.subTest(grouping=grouping, expected=expected):
                    name = f"a{self.n}" if hasattr(self, "n") else "a0"
                    self.n = getattr(self, "n", 0) + 1
                    agent_id = await self.launch(name, "antigravity", prompt, *steps, ping, pong)
                    await self.hub.post(self.room, None, name, "one")
                    self.assertEqual(await self.finish(agent_id), expected)
                    self.assertEqual(self.q("SELECT COUNT(*) FROM events WHERE agent_id=? AND type='tool'", agent_id)[0][0], 0)
                    await self.hub.stop_agent(agent_id)

    async def test_r2_a_completed_codex_turn_is_never_interrupted(self):
        ack = {"id": 3, "result": {"turn": {"id": "t1", "status": "inProgress", "items": []}}}
        started = {"method": "turn/started", "params": {"threadId": "thr_demo", "turn": {"id": "t1"}}}
        completed = {"method": "turn/completed", "params": {"threadId": "thr_demo", "turn": {"id": "t1", "status": "completed"}}}
        second = [{"sleep": 0.6},  # turn/start of the second turn is answered late
                  {"send": {"id": "$id", "result": {"turn": {"id": "t2", "status": "inProgress", "items": []}}}},
                  {"send": {"method": "turn/started", "params": {"threadId": "thr_demo", "turn": {"id": "t2"}}}},
                  {"recv": {"jsonrpc": "2.0", "id": "*", "method": "turn/interrupt", "params": {"threadId": "thr_demo", "turnId": "t2"}}},
                  {"send": {"id": "$id", "result": {}}},
                  {"send": {"method": "turn/completed", "params": {"threadId": "thr_demo", "turn": {"id": "t2", "status": "interrupted"}}}}]
        for n, (grouping, steps) in enumerate(grouped(ack, started, completed)):
            with self.subTest(grouping=grouping):
                name = f"c{n}"
                agent_id = await self.launch(name, "codex", prompt, *steps, ping, pong, prompt, *second)
                adapter = self.made[name]
                await self.hub.post(self.room, None, name, "one")
                await until(lambda: self.failures(agent_id) or self.report(agent_id)["done"] == self.steps(agent_id) - 7
                            and self.state(agent_id) == "idle" and self.hub.launches[agent_id].delivery.done())
                self.assertIsNone(adapter.turn_id)  # t1 is over, whatever the order the lines were read in
                await self.hub.post(self.room, None, name, "two")
                await until(lambda: self.failures(agent_id) or self.report(agent_id)["done"] >= self.steps(agent_id) - 6)
                with self.assertRaisesRegex(RuntimeError, "no turn to interrupt"):  # t2 not named yet; t1 is retired
                    await adapter.interrupt()
                await until(lambda: adapter.turn_id == "t2" or self.failures(agent_id))
                await adapter.interrupt()  # a named turn can still be interrupted: the fake asserts it is t2
                self.assertEqual(await self.finish(agent_id), (["delivered", "delivered"], []))
                await self.hub.stop_agent(agent_id)

    async def test_r3_unusable_evidence_never_counts_as_acceptance(self):
        bad = chunk("ignored")
        del bad["send"]["params"]["update"]["content"]
        for name, provider, steps, stopped in (
                ("missing", "antigravity", [bad, {"sleep": 0.2}, ("refuse", 1, None)], False),  # ignored, then refused
                ("reason", "antigravity", [{"send": {"jsonrpc": "2.0", "id": "$id", "result": {"stopReason": ""}}}], True),
                ("blank", "codex", [{"send": {"id": "$id", "result": {"turn": {"id": ""}}}}], True)):
            with self.subTest(name=name):
                agent_id = await self.launch(name, provider, prompt, *steps, ping, pong)
                await self.hub.post(self.room, None, name, "one")
                launch = self.hub.launches[agent_id]
                await until(lambda: self.failures(agent_id) or self.state(agent_id) == "stopped" or
                            self.report(agent_id)["done"] == self.steps(agent_id) and launch.delivery.done())
                self.assertEqual(self.failures(agent_id), [])
                self.assertEqual(self.rows(agent_id), (["queued"], []))  # offered again at the next opportunity
                self.assertEqual(self.state(agent_id), "stopped" if stopped else "idle")
                if stopped:  # a success that says nothing usable: uncertain, so the launch ends
                    self.assertIn("CLI exited:", self.hub.agent(agent_id)["state_reason"])
                else:
                    await self.hub.stop_agent(agent_id)
                self.assertEqual(self.rows(agent_id), (["queued"], []))


if __name__ == "__main__":
    unittest.main()
