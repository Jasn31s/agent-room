"""Regressions for the M2 functional verification (M2_FUNCTIONAL_VERIFICATION.md, audit/m2-independent at d3e9cf4).

    uv run --locked python -m unittest -v tests.m2_remediation

B1: ACP takes only an update of its own session, during a prompt it can tell apart, as acknowledgement.
B2: ACP history replayed by session/load is not part of the next answer.
B3: a malformed JSON-RPC response neither fails nor completes a request.
And the secondary findings: line length, an interrupt before Codex names its turn, the Codex permissions record.

Class Reverification: the five failures of the reverification (M2_REVERIFICATION.md, audit/m2-independent at
b1960e6). Each frame grouping must give the same outcome, whether the CLI writes its lines apart or together.

Class Reverification2: the two blockers of the second reverification (M2_REVERIFICATION_2.md, audit/m2-independent
at 7f22802). R4: a Codex completion of an older turn leaves the current one. R5: an ACP update without what the
pinned schema requires of its kind acknowledges nothing, so a refused message stays queued across a hub restart.

Class Reverification3: the two blockers of the third reverification (M2_REVERIFICATION_3.md, audit/m2-independent
at dfe17fd), from its independent probes A and B. R6: only the turn/start answer names a Codex turn; a completion read
before it is held, and ends the turn only if it names that turn, also on a resumed thread whose adapter has retired
nothing; a peer message waits for the real completion. R7: only an ACP update valid by the pinned schema is evidence,
and line order decides: such an update read before the prompt's answer acknowledges it, even if the answer is a
refusal, in every grouping. R9 (M2_REMEDIATION_4B.md): a Codex item acts only for the turn it names.

Class Reverification4: the blocker of the fourth reverification (M2_REVERIFICATION_4.md, audit/m2-independent at
6ee6444), from its independent replay reproducer. R10: a Codex action this agent's CLI already reported, replayed on a
resumed read-only thread, adds no record and stops nothing; one that is new, or that names no item, is still reported
at once, also during startup and while turn/start is unanswered. Each record is made once (M2_REMEDIATION_5.md): a
violation whose record was lost after its tool record is reported again, and an item id read under another turn is new.
"""
import asyncio
import json
import sqlite3
import unittest

from agent_room.adapters.process import Child
from agent_room.hub import Hub
from agent_room.server import serve

from .m2_util import TOLD, M2Case, write_scenario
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

    async def read_through(self, agent_id, rest=0):
        """Wait until the fake has run all but its last `rest` steps and the delivery is over, then assert directly: a
        state that never comes fails at once instead of in a poll (R2a)."""
        await until(lambda: self.failures(agent_id) or self.report(agent_id)["done"] == self.steps(agent_id) - rest
                    and self.hub.launches[agent_id].delivery.done())
        self.assertEqual(self.failures(agent_id), [])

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
    rows, settled, finish, read_through = Remediation.rows, Remediation.settled, Remediation.finish, Remediation.read_through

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
                await self.read_through(agent_id, 7)
                self.assertEqual((adapter.turn_id, self.state(agent_id)), (None, "idle"))  # t1 is over, in either order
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
                await until(lambda: self.failures(agent_id) or (self.state(agent_id) == "stopped" if stopped else
                            self.report(agent_id)["done"] == self.steps(agent_id) and launch.delivery.done()))
                self.assertEqual(self.failures(agent_id), [])
                self.assertEqual(self.rows(agent_id), (["queued"], []))  # offered again at the next opportunity
                self.assertEqual(self.state(agent_id), "stopped" if stopped else "idle")
                if stopped:  # a success that says nothing usable: uncertain, so the launch ends
                    self.assertIn("CLI exited:", self.hub.agent(agent_id)["state_reason"])
                else:
                    await self.hub.stop_agent(agent_id)
                self.assertEqual(self.rows(agent_id), (["queued"], []))


def named(turn, rid):
    """Codex names a turn: its answer to turn/start request `rid`, then turn/started."""
    return [{"id": rid, "result": {"turn": {"id": turn, "status": "inProgress", "items": []}}},
            {"method": "turn/started", "params": {"threadId": "thr_demo", "turn": {"id": turn}}}]


def completed(turn, status="completed"):
    return {"method": "turn/completed", "params": {"threadId": "thr_demo", "turn": {"id": turn, "status": status}}}


def update(**fields):
    return {"jsonrpc": "2.0", "method": "session/update", "params": {"sessionId": "sess_demo", "update": fields}}


class Reverification2(M2Case):
    rows, settled, finish, restart = Remediation.rows, Remediation.settled, Remediation.finish, Remediation.restart
    read_through = Remediation.read_through

    async def test_r4_an_older_codex_completion_leaves_the_current_turn(self):
        item = {"method": "item/completed", "params": {"threadId": "thr_demo", "turnId": "t2", "item": {
            "type": "agentMessage", "id": "msg2", "text": "SECOND"}}}
        steer = {"recv": {"jsonrpc": "2.0", "method": "turn/steer", "id": "*", "params": {
            "threadId": "thr_demo", "expectedTurnId": "t2", "input": [{"type": "text", "text": "check"}]}}}
        ok = {"send": {"id": "$id", "result": {}}}
        takes = {"send": {"method": "item/started", "params": {"threadId": "thr_demo", "turnId": "t2", "item": {
            "type": "userMessage", "id": "msg1", "content": [{"type": "text", "text": "check"}]}}}}
        interrupt = {"recv": {"jsonrpc": "2.0", "id": "*", "method": "turn/interrupt",
                              "params": {"threadId": "thr_demo", "turnId": "t2"}}}
        t2 = [lines(*named("t2", 4))]  # the second turn/start is request 4
        cases = [("control", t2, [lines(item)])]  # (case, the steps naming t2, the steps after the steer)
        cases += [(f"after{g}", t2, steps) for g, steps in grouped(item, completed("t1"))]  # the audit's probe
        cases += [(f"before{g}", steps, [lines(item)]) for g, steps in grouped(completed("t1"), *named("t2", 4))]
        cases += [("unseen", t2, [lines(item, completed("t0"))])]  # a turn this launch never named
        for name, naming, late in cases:
            with self.subTest(case=name):
                second = [*naming, steer, ok, takes, *late, ping, pong, interrupt, ok, {"send": completed("t2", "interrupted")}]
                agent_id = await self.launch(name, "codex", prompt, lines(*named("t1", 3)), lines(completed("t1")),
                                             ping, pong, prompt, *second)
                adapter = self.made[name]
                await self.hub.post(self.room, None, name, "one")
                await until(lambda: self.failures(agent_id) or self.state(agent_id) == "idle" and self.hub.launches[
                    agent_id].delivery.done() and self.report(agent_id)["done"] == self.steps(agent_id) - len(second) - 1)
                self.assertIsNone(adapter.turn_id)
                await self.hub.post(self.room, None, name, "two")
                await until(lambda: self.failures(agent_id) or adapter.turn_id == "t2" and self.hub.launches[
                    agent_id].delivery.done())
                await adapter.send("check", steer=True)  # the fake asserts expectedTurnId t2
                await until(lambda: self.failures(agent_id) or self.report(agent_id)["done"] == self.steps(agent_id) - 3)
                self.assertEqual(self.failures(agent_id), [])  # the reader has read every frame up to the ping
                self.assertEqual((adapter.turn_id, "t2" in adapter.finished, self.state(agent_id), self.rows(agent_id)),
                                 ("t2", False, "running", (["delivered"] * 2, ["SECOND"])))
                await asyncio.wait_for(adapter.interrupt(), 3)  # the fake asserts turnId t2
                self.assertEqual(await self.finish(agent_id), (["delivered"] * 2, ["SECOND"]))  # published once
                await self.hub.stop_agent(agent_id)

    async def test_r4_a_completion_read_before_its_start_answer_stays_retired(self):
        for grouping, steps in grouped(completed("t1"), *named("t1", 3)):
            with self.subTest(grouping=grouping):
                agent_id = await self.launch(grouping, "codex", prompt, *steps, ping, pong)
                adapter = self.made[grouping]
                await self.hub.post(self.room, None, grouping, "one")
                await self.read_through(agent_id)
                self.assertEqual((self.rows(agent_id), self.state(agent_id), adapter.turn_id, "t1" in adapter.finished),
                                 ((["delivered"], []), "idle", None, True))
                with self.assertRaisesRegex(RuntimeError, "no turn to interrupt"):
                    await adapter.interrupt()
                await self.hub.stop_agent(agent_id)

    async def test_r5_an_acp_update_without_usable_content_never_acknowledges(self):
        refusal = {"jsonrpc": "2.0", "id": 4, "error": {"code": -32602, "message": "invalid prompt"}}
        message = "agent_message_chunk"
        audit = [{}, {"type": "text"}, {"type": ""}]  # the audit's three, in both groupings
        more = [{"type": "text", "text": 5}, {"type": "html", "text": "x"}, {"type": "image", "data": "AA=="},
                {"type": "resource", "resource": {"text": "x"}}, {"type": ["text"]}]
        cases = [(update(sessionUpdate=message, content=c), g) for c in audit for g in ("apart", "together")]
        cases += [(update(sessionUpdate=message, content=c), "together") for c in more]
        cases += [(update(sessionUpdate="agent_thought_chunk", content={"type": "text"}), "together"),
                  (update(sessionUpdate="plan", entries=[{}]), "together")]
        agents = []
        for n, (bad, grouping) in enumerate(cases):
            with self.subTest(update=bad["params"]["update"], grouping=grouping):
                steps = dict(grouped(bad, refusal))[grouping]
                agent_id = await self.launch(f"e{n}", "antigravity", prompt, *steps, ping, pong)
                agents.append(agent_id)  # retried after the restart whatever happens here
                await self.hub.post(self.room, None, f"e{n}", "one")
                observed = await self.finish(agent_id)
                await self.hub.stop_agent(agent_id)
                self.assertEqual(observed, (["queued"], []))  # refused, so offered again
        await self.restart()
        for agent_id in agents:  # the refused message survives the restart and goes out at the next start
            with self.subTest(retry=agent_id):
                self.assertEqual([row["body"] for row in self.hub._queued(agent_id)], ["one"])
                self.script(agent_id, prompt, chunk("RETRY"), end, text={"$re": f"{TOLD}<room-message [^>]*>\none\n</room-message>"})
                await self.hub.start_agent(agent_id)
                self.assertEqual(await self.finish(agent_id), (["delivered"], ["RETRY"]))
                await self.hub.stop_agent(agent_id)

    async def test_r5_each_well_formed_kind_still_acknowledges(self):
        message = "agent_message_chunk"
        cancel = {"recv": {"jsonrpc": "2.0", "method": "session/cancel", "params": {"sessionId": "sess_demo"}}}
        cancelled = {"send": {"jsonrpc": "2.0", "id": "$id:session/prompt", "result": {"stopReason": "cancelled"}}}
        good = [update(sessionUpdate=message, content={"type": "image", "data": "AA==", "mimeType": "image/png"}),
                update(sessionUpdate=message, content={"type": "audio", "data": "AA==", "mimeType": "audio/wav"}),
                update(sessionUpdate=message, content={"type": "resource_link", "name": "a", "uri": "file:///a"}),
                update(sessionUpdate=message, content={"type": "resource", "resource": {"uri": "file:///a", "text": "x"}}),
                update(sessionUpdate=message, content={"type": "resource", "resource": {"uri": "file:///a", "blob": "AA=="}}),
                update(sessionUpdate="plan", entries=[{"content": "x", "priority": "high", "status": "pending"}])]
        for n, ok in enumerate(good):
            with self.subTest(update=ok["params"]["update"]):
                agent_id = await self.launch(f"g{n}", "antigravity", prompt, {"send": ok}, cancel, cancelled)
                await self.hub.post(self.room, None, f"g{n}", "one")
                await until(lambda: self.failures(agent_id) or self.hub.launches[agent_id].delivery.done())
                # the prompt is unanswered (the fake waits for the cancel), so only the update can have acknowledged it
                self.assertEqual((self.rows(agent_id), self.state(agent_id)), ((["delivered"], []), "running"))
                await self.made[f"g{n}"].interrupt()
                self.assertEqual(await self.finish(agent_id), (["delivered"], []))
                await self.hub.stop_agent(agent_id)


def started(turn):
    return {"method": "turn/started", "params": {"threadId": "thr_demo", "turn": {"id": turn}}}


def agent_message(turn, text):
    return {"method": "item/completed", "params": {"threadId": "thr_demo", "turnId": turn, "item": {
        "type": "agentMessage", "id": f"msg_{turn}", "text": text}}}


PEER = '<room-message id="m_[0-9]+" from="peer" role="agent" at="[^"]+">\nPEER\n</room-message>'
peer_turn = [{"recv": {"jsonrpc": "2.0", "id": "*", "method": "turn/start", "params": {"threadId": "thr_demo", "input": [
                 {"type": "text", "text": {"$re": PEER}}], "summary": "auto"}}},  # the peer message, as a new turn
             {"send": {"id": "$id", "result": {"turn": {"id": "t3", "status": "inProgress", "items": []}}}},
             {"send": completed("t3")}, ping, pong]


class Reverification3(M2Case):
    rows, settled, finish, restart = Remediation.rows, Remediation.settled, Remediation.finish, Remediation.restart
    read_through = Remediation.read_through

    async def resumed(self, name):
        """A Codex agent whose first launch ran t1 to completion, then a hub restart: its next start resumes thr_demo
        with a fresh adapter that has retired no turn."""
        agent_id = await self.launch(name, "codex", prompt, lines(*named("t1", 3)), ping, pong, lines(completed("t1")),
                                     ping, pong)  # t1 is named, then completed: the setup needs no fast completion
        await self.hub.post(self.room, None, name, "one")
        self.assertEqual(await self.finish(agent_id), (["delivered"], []))
        self.assertIn("t1", self.made[name].finished)
        await self.restart()
        self.assertFalse(self.hub.launches)
        return agent_id

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.peer, _ = self.hub.create_agent(self.room, "peer", "claude", "sim", "strict")  # never started: it only posts

    async def turn_two(self, frames):
        """Each grouping of `frames` as what Codex writes for turn t2 on the resumed thread; then t2 must be the running
        turn with SECOND published and nothing of t1's stored, a peer message must wait for t2's real completion, and
        that completion must not publish SECOND again before the peer message goes out as turn t3."""
        interrupt = {"recv": {"jsonrpc": "2.0", "id": "*", "method": "turn/interrupt",
                              "params": {"threadId": "thr_demo", "turnId": "t2"}}}
        for case, frames in frames.items():
            for grouping, writes in grouped(*frames):
                name = case + grouping
                with self.subTest(case=name):
                    agent_id = await self.resumed(name)
                    tail = [interrupt, {"send": {"id": "$id", "result": {}}},  # t2 completes twice: published once
                            lines(completed("t2", "interrupted"), completed("t2", "interrupted")), *peer_turn]
                    self.script(agent_id, prompt, *writes, ping, pong, *tail)
                    await self.hub.start_agent(agent_id)
                    adapter = self.made[name]
                    self.assertEqual((adapter.thread_id, adapter.finished), ("thr_demo", set()))
                    await self.hub.post(self.room, None, name, "two")
                    await self.read_through(agent_id, len(tail))  # the reader has read every frame up to the ping
                    with self.subTest(check="running"):  # t2 is the turn, its words are in the room, the agent running
                        self.assertEqual((adapter.turn_id, "t2" in adapter.finished, self.state(agent_id),
                                          self.rows(agent_id), self.q("SELECT COUNT(*) FROM messages WHERE kind='reasoning'"
                                                                      " AND sender_agent_id=?", agent_id)[0][0]),
                                         ("t2", False, "running", (["delivered"] * 2, ["SECOND"]), 0))
                    with self.subTest(check="peer"):
                        launch = self.hub.launches[agent_id]
                        await self.hub.post(self.room, self.peer, name, "PEER")  # t2 runs: a peer message waits
                        await until(lambda: launch.delivery.done())
                        self.assertEqual((self.rows(agent_id), self.failures(agent_id)),
                                         ((["delivered", "delivered", "queued"], ["SECOND"]), []))
                        await asyncio.wait_for(adapter.interrupt(), 3)  # the fake asserts no turn/start came before it
                        # t2's real completion does not publish SECOND again; then the peer message goes out as turn t3
                        self.assertEqual(await self.finish(agent_id), (["delivered"] * 3, ["SECOND"]))
                    await self.hub.stop_agent(agent_id)

    async def test_r6_a_completion_read_before_codex_names_the_turn_never_ends_another(self):
        old, replay = completed("t1"), started("t1")  # what t1 sent, replayed after the resume
        missing = completed("t1")
        del missing["params"]["turn"]["id"]
        answer, start = named("t2", 4)
        item = agent_message("t2", "SECOND")
        await self.turn_two({"control": [answer, start, item], "named": [answer, start, item, old],
                             "missing": [answer, start, item, missing], "pending": [old, answer, start, item],
                             "answered": [answer, item, old, start], "replayed": [replay, old, answer, start, item]})

    async def test_r9_an_item_of_an_older_turn_never_changes_the_reply(self):
        answer, start = named("t2", 4)
        item, stale = agent_message("t2", "SECOND"), agent_message("t1", "STALE")  # STALE: t1's, replayed after the resume
        thought = {"method": "item/completed", "params": {"threadId": "thr_demo", "turnId": "t1", "item": {
            "type": "reasoning", "id": "rs_t1", "summary": ["OLD"]}}}
        await self.turn_two({"after": [answer, start, item, stale, thought], "before": [stale, thought, answer, start, item],
                             "answered": [answer, item, stale, thought, start]})

    async def test_r9_a_read_only_violation_is_reported_whatever_turn_it_names(self):
        change = {"method": "item/completed", "params": {"threadId": "thr_demo", "turnId": "t0", "item": {
            "type": "fileChange", "id": "fc_0", "status": "completed", "changes": [{"path": "/w/a.py", "kind": "update"}]}}}
        after = agent_message("t1", "AFTER")  # t1's own, after the change: published only if the launch went on
        for case, frames in {"named": [*named("t1", 3), change, after], "pending": [change, *named("t1", 3), after]}.items():
            for grouping, writes in grouped(*frames):
                name = case + grouping
                with self.subTest(case=name):  # the item names no turn of this launch's: a violation all the same (§9)
                    agent_id = await self.launch(name, "codex", prompt, *writes, mode="read-only")
                    await self.hub.post(self.room, None, name, "one")
                    await until(lambda: self.failures(agent_id) or self.state(agent_id) == "refused" or self.rows(agent_id)[1])
                    self.assertEqual((self.failures(agent_id), self.hub.agent(agent_id)["state_reason"]),
                                     ([], "unsupervised action: a file was changed in read-only mode"))

    async def test_r6_a_resumed_turn_answered_after_its_own_completion_still_ends(self):
        item = agent_message("t2", "SECOND")
        answer, start = named("t2", 4)
        for case, frames in {"early": [item, completed("t2"), answer, start],
                             "quick": [answer, start, item, completed("t2")]}.items():
            for grouping, writes in grouped(*frames):
                name = case + grouping
                with self.subTest(case=name):
                    agent_id = await self.resumed(name)
                    self.script(agent_id, prompt, *writes, ping, pong, *peer_turn)
                    await self.hub.start_agent(agent_id)
                    adapter = self.made[name]
                    await self.hub.post(self.room, None, name, "two")
                    await self.read_through(agent_id, len(peer_turn))
                    self.assertEqual((adapter.turn_id, "t2" in adapter.finished, self.state(agent_id), self.rows(agent_id)),
                                     (None, True, "idle", (["delivered"] * 2, ["SECOND"])))
                    with self.assertRaisesRegex(RuntimeError, "no turn to interrupt"):
                        await adapter.interrupt()
                    await self.hub.post(self.room, self.peer, name, "PEER")  # idle: the peer message is a new turn
                    self.assertEqual(await self.finish(agent_id), (["delivered"] * 3, ["SECOND"]))
                    await self.hub.stop_agent(agent_id)

    async def test_r7_a_schema_valid_update_read_before_the_answer_acknowledges(self):
        refusal = {"jsonrpc": "2.0", "id": 4, "error": {"code": -32602, "message": "invalid prompt"}}
        text = {"type": "text", "text": "PARTIAL"}
        # (case, the update, whether it is valid by the pinned schema)
        cases = [("absent", update(sessionUpdate="tool_call_update", status="bogus"), False),
                 ("bad", update(sessionUpdate="tool_call_update", toolCallId="i", status="bogus"), False),  # the audit's
                 ("annotated", update(sessionUpdate="agent_message_chunk", content={**text, "annotations": 7}), False),
                 ("plan", update(sessionUpdate="plan", entries=[{}]), False),  # R5's, in both groupings
                 ("resource", update(sessionUpdate="agent_message_chunk", content={"type": "resource", "resource": {"text": "x"}}),
                  False),
                 ("minimal", update(sessionUpdate="tool_call_update", toolCallId="i"), True),
                 ("text", update(sessionUpdate="agent_message_chunk", content=text), True)]
        agents = []
        for case, frame, valid in cases:
            for grouping, steps in grouped(frame, refusal):
                name = case + grouping
                with self.subTest(case=name):
                    agent_id = await self.launch(name, "antigravity", prompt, *steps, ping, pong)
                    first = await self.hub.post(self.room, None, name, "FIRST")
                    # line order decides, never grouping: a valid update read before the refusal acknowledged the
                    # prompt, and its text is the turn's; one that is not valid is nothing, so the refusal leaves it queued
                    acknowledged, published = valid, ["PARTIAL"] if case == "text" else []
                    agents.append((name, agent_id, first, acknowledged, published))  # retried after the restart anyway
                    self.assertEqual(await self.finish(agent_id), (["delivered" if acknowledged else "queued"], published))
                    self.assertEqual(self.q("SELECT COUNT(*) FROM events WHERE agent_id=? AND type='tool'", agent_id)[0][0], 0)
                    await self.hub.stop_agent(agent_id)
        await self.restart()
        for name, agent_id, first, acknowledged, published in agents:  # what was refused survives the restart and goes out again
            with self.subTest(retry=name):
                self.assertEqual([r["body"] for r in self.hub._queued(agent_id)], [] if acknowledged else ["FIRST"])
                second = await self.hub.post(self.room, None, name, "SECOND")
                envelope = '<room-message id="m_{}" [^>]*>\n{}\n</room-message>'
                offered = ("" if acknowledged else envelope.format(first, "FIRST") + "\n\n") + envelope.format(second, "SECOND")
                self.script(agent_id, prompt, chunk("RETRY"), end, ping, pong, text={"$re": TOLD + offered})
                await self.hub.start_agent(agent_id)  # the fake asserts what is offered
                self.assertEqual(await self.finish(agent_id), (["delivered"] * 2, [*published, "RETRY"]))
                await self.hub.stop_agent(agent_id)

    async def test_r7_every_schema_valid_kind_still_acknowledges(self):
        cancel = {"recv": {"jsonrpc": "2.0", "method": "session/cancel", "params": {"sessionId": "sess_demo"}}}
        cancelled = {"send": {"jsonrpc": "2.0", "id": "$id:session/prompt", "result": {"stopReason": "cancelled"}}}
        blocks = [{"type": "text", "text": "OK"}, {"type": "image", "data": "AA==", "mimeType": "image/png"},
                  {"type": "audio", "data": "AA==", "mimeType": "audio/wav"},
                  {"type": "resource_link", "name": "a", "uri": "file:///a"},
                  {"type": "resource", "resource": {"uri": "file:///a", "text": "x"}},
                  {"type": "resource", "resource": {"uri": "file:///a", "blob": "AA=="}}]
        good = [update(sessionUpdate=kind, content=b) for kind in ("agent_message_chunk", "agent_thought_chunk") for b in blocks]
        good += [update(sessionUpdate="plan", entries=[{"content": f"{p} {s}", "priority": p, "status": s}
                                                       for p in ("high", "medium", "low")
                                                       for s in ("pending", "in_progress", "completed")]),
                 update(sessionUpdate="plan", entries=[]),
                 update(sessionUpdate="tool_call", toolCallId="i", title="read a file"),
                 update(sessionUpdate="tool_call_update", toolCallId="i")]  # the minimal tool update
        for n, ok in enumerate(good):
            with self.subTest(update=ok["params"]["update"]):
                agent_id = await self.launch(f"v{n}", "antigravity", prompt, {"send": ok}, cancel, cancelled)
                await self.hub.post(self.room, None, f"v{n}", "one")
                await until(lambda: self.failures(agent_id) or self.hub.launches[agent_id].delivery.done())
                # the prompt is unanswered (the fake waits for the cancel), so only the update can have acknowledged it
                self.assertEqual((self.rows(agent_id), self.state(agent_id)), ((["delivered"], []), "running"))
                await self.made[f"v{n}"].interrupt()
                self.assertEqual(await self.finish(agent_id), (["delivered"], ["OK"] if n == 0 else []))
                await self.hub.stop_agent(agent_id)


def change(turn, item="fc1"):
    """A completed Codex fileChange on thr_demo: a violation in read-only mode (§9). None leaves that id out."""
    params = {"threadId": "thr_demo", "turnId": turn, "item": {"id": item, "type": "fileChange", "status": "completed",
                                                               "changes": [{"kind": "update", "path": "/workspace/a.py"}]}}
    if turn is None:
        del params["turnId"]
    if item is None:
        del params["item"]["id"]
    return {"method": "item/completed", "params": params}


gate = {"recv": {"jsonrpc": "2.0", "method": "audit/release"}}  # the fake waits here until the test releases it
REFUSED = "unsupervised action: a file was changed in read-only mode"


class Reverification4(M2Case):
    rows, settled, finish, restart = Remediation.rows, Remediation.settled, Remediation.finish, Remediation.restart
    read_through = Remediation.read_through

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.peer, _ = self.hub.create_agent(self.room, "peer", "claude", "sim", "strict")  # never started: it only posts

    def actions(self, agent_id):
        return [r[0] for r in self.q("SELECT type FROM events WHERE agent_id=? AND type IN ('tool', 'violation') "
                                     "ORDER BY id", agent_id)]

    async def reported(self, name, first):
        """The audit's setup: a read-only Codex agent names t1 on thr_demo, then reports the file change `first` and is
        refused (§9). The hub restarts and relaunches nothing."""
        agent_id = await self.launch(name, "codex", prompt, lines(*named("t1", 3)), ping, pong, gate, lines(first),
                                     mode="read-only")
        await self.hub.post(self.room, None, name, "one")
        await self.read_through(agent_id, 2)
        self.assertEqual(self.made[name].turn_id, "t1")
        await self.made[name].rpc.notify("audit/release")
        await until(lambda: agent_id not in self.hub.launches)
        self.assertEqual((self.state(agent_id), self.actions(agent_id)), ("refused", ["tool", "violation"]))
        await self.restart()
        self.assertFalse(self.hub.launches)
        return agent_id

    async def reached(self, agent_id, rest=0):
        """Wait until the launch is gone, or the fake has run all but its last `rest` steps and the delivery is over. The
        test then asserts what it finds: a launch refused when it should run, or the reverse, fails at once (as R2a)."""
        await until(lambda: agent_id not in self.hub.launches or self.failures(agent_id) or (
            self.report(agent_id)["done"] == self.steps(agent_id) - rest and self.hub.launches[agent_id].delivery.done()))

    def refused(self, agent_id, before=(), actions=("tool", "violation") * 2):
        """A second report: one more tool record and violation (or only the `actions` given), and the launch refused."""
        return ((self.failures(agent_id), self.state(agent_id), self.hub.agent(agent_id)["state_reason"],
                 self.actions(agent_id), *before),
                ([], "refused", REFUSED, list(actions), *((["delivered", "queued"], []) for _ in before)))

    async def test_r10_an_action_already_reported_never_stops_the_resumed_turn(self):
        # (case, what the first launch reported, what the resumed launch reads, whether that is new)
        cases = [("control", change("t1"), None, False),
                 ("named", change("t1"), change("t1"), False),           # the audit's exact replay of t1/fc1
                 ("idless", change(None), change(None), False),          # the same with no turnId on either
                 ("fresh", change("t1"), change("t2", "fc2"), True),     # t2's own change: a violation
                 ("older", change("t1"), change("t1", "fc0"), True),     # first report of another t1 item
                 ("noitem", change("t1", None), change("t1", None), True),  # no item id: cannot be known, so reported
                 ("reused", change("t1"), change("t2"), True),           # fc1's id under t2: not the item on record
                 ("lost", change("t1"), change("t1"), "lost")]           # the replay of an item whose violation was lost
        answer, start = named("t2", 4)
        item = agent_message("t2", "SECOND")
        for case, first, replay, new in cases:
            for placement in ("after", "before"):  # read after the turn/start answer, or while it is unanswered
                frames = ([] if replay is None else [replay]) + ([completed("t2")] if placement == "after"
                                                                 else [answer, start, item])
                for grouping, writes in grouped(*frames):
                    name = case + placement + grouping
                    with self.subTest(case=name):
                        agent_id = await self.reported(name, first)
                        if new == "lost":  # what a hub that died between t1/fc1's tool record and its violation leaves
                            self.hub.db.execute("DELETE FROM events WHERE agent_id=? AND type='violation'", (agent_id,))
                        kept = ["tool"] if new == "lost" else ["tool", "violation"]  # on record from the first launch
                        made = kept + ["violation"] if new == "lost" else kept * 2  # a second report adds what is missing
                        if placement == "after":
                            head, tail = [lines(answer, start, item), ping, pong], [gate, *writes, *peer_turn]
                        else:
                            head, tail = [*writes, ping, pong], [gate, lines(completed("t2")), *peer_turn]
                        self.script(agent_id, prompt, *head, *tail)
                        await self.hub.start_agent(agent_id)  # explicit: it resumes thr_demo in read-only mode
                        adapter = self.made[name]
                        await self.hub.post(self.room, None, name, "two")
                        await self.reached(agent_id, len(tail))
                        if new and placement == "before":  # reported at once, before Codex names t2: "two" stays queued
                            self.assertEqual(*self.refused(agent_id, [self.rows(agent_id)], made))
                            continue
                        self.assertEqual((adapter.thread_id, adapter.turn_id, self.state(agent_id),
                                          self.rows(agent_id), self.actions(agent_id)),
                                         ("thr_demo", "t2", "running", (["delivered"] * 2, ["SECOND"]),
                                          kept))  # a replay read before the answer added nothing
                        await self.hub.post(self.room, self.peer, name, "PEER")  # t2 runs: a peer message waits
                        await until(lambda: self.hub.launches[agent_id].delivery.done())
                        self.assertEqual(self.rows(agent_id), (["delivered", "delivered", "queued"], ["SECOND"]))
                        await adapter.rpc.notify("audit/release")
                        await self.reached(agent_id)
                        if new:  # a new change while t2 runs: reported, and the launch is refused at once
                            self.assertEqual(*self.refused(agent_id, actions=made))
                            continue
                        # nothing new: t2 ran to its real completion, SECOND was published once, PEER went out as t3
                        self.assertEqual((self.failures(agent_id), self.state(agent_id), self.rows(agent_id),
                                          self.actions(agent_id)),
                                         ([], "idle", (["delivered"] * 3, ["SECOND"]), ["tool", "violation"]))
                        await self.hub.stop_agent(agent_id)

    async def test_r10_a_new_change_is_reported_during_startup_and_with_no_start_answer(self):
        """The record never delays a change that is not on it: one read while thread/resume is unanswered, or while a
        turn/start answer never comes, refuses the launch at once. A replay of t1/fc1 during startup adds nothing,
        unless the record cannot be read: then it is reported again."""
        for case in ("startupnew", "startupreplay", "unreadable", "unanswered"):
            with self.subTest(case=case):
                agent_id = await self.reported(case, change("t1"))
                if case == "unanswered":  # the fake never answers turn/start: only the change can end the launch
                    self.script(agent_id, prompt, lines(change("t1", "fc0")), ping, pong)
                else:
                    steps = self.script(agent_id, prompt, lines(*named("t2", 4), agent_message("t2", "SECOND"),
                                                                completed("t2")), ping, pong)
                    n = next(j for j, s in enumerate(steps) if s.get("recv", {}).get("method") == "thread/resume")
                    steps.insert(n + 1, lines(change("t1", "fc0" if case == "startupnew" else "fc1")))  # before its answer
                    write_scenario(self.home(agent_id), steps)
                if case in ("startupnew", "unreadable"):
                    if case == "unreadable":  # the one read of the record fails
                        self.hub.db.set_authorizer(lambda op, arg1, arg2, *rest: sqlite3.SQLITE_DENY if (
                            op == sqlite3.SQLITE_FUNCTION and arg2 == "json_extract") else sqlite3.SQLITE_OK)
                    try:
                        with self.assertRaisesRegex(Exception, "halted while starting"):
                            await self.hub.start_agent(agent_id)
                        await until(lambda: agent_id not in self.hub.launches)
                    finally:
                        self.hub.db.set_authorizer(None)
                    self.assertEqual(*self.refused(agent_id))
                    continue
                await self.hub.start_agent(agent_id)
                await self.hub.post(self.room, None, case, "two")
                if case == "startupreplay":
                    await self.reached(agent_id)
                    self.assertEqual((self.failures(agent_id), self.state(agent_id), self.rows(agent_id),
                                      self.actions(agent_id)),
                                     ([], "idle", (["delivered"] * 2, ["SECOND"]), ["tool", "violation"]))
                    await self.hub.stop_agent(agent_id)
                    continue
                # the change is read before the ping is answered, so this ends at once either way, well before the
                # 30 s answer limit: the launch is gone, or the fake ran through and the test sees what it left
                await until(lambda: agent_id not in self.hub.launches or self.failures(agent_id)
                            or self.report(agent_id)["done"] == self.steps(agent_id))
                self.assertEqual(*self.refused(agent_id, [self.rows(agent_id)]))

    async def test_r10_a_tool_record_names_its_item_by_digest_only(self):
        """§7: what the records keep of a Codex item is a SHA-256 of its ids, never the ids or the item."""
        agent_id = await self.reported("digest", change("t1", "fc-ITEM"))  # not hex: no digest can contain it
        payloads = [json.loads(r[0]) for r in self.q("SELECT payload_json FROM events WHERE agent_id=? AND type IN "
                                                     "('tool', 'violation') ORDER BY id", agent_id)]
        self.assertEqual([sorted(p) for p in payloads], [["action", "ref", "tool", "type"], ["detail", "ref", "type"]])
        self.assertRegex(payloads[0]["ref"], "^[0-9a-f]{64}$")
        self.assertEqual(payloads[1]["ref"], payloads[0]["ref"])  # the violation names the same item
        dump = "\n".join(self.hub.db.iterdump())
        for raw in ("fc-ITEM", "/workspace/a.py"):
            self.assertNotIn(raw, dump)


if __name__ == "__main__":
    unittest.main()
