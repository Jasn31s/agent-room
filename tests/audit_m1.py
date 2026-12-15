"""Independent M1 invariants. Run explicitly with
uv run --locked python -m unittest -v tests.audit_m1

Failures flag unmet invariants. All data is disposable, actions are inert strings.
The only HTTP traffic is to this test's loopback MCP server.
"""
import asyncio
from contextlib import suppress
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import httpx2

from agent_room.fake import FakeAdapter, mcp_call
from agent_room.hub import Hub, HubError
from agent_room.server import serve


class Probe(FakeAdapter):
    """Hold handshakes, send acknowledgements or termination at a known boundary."""
    def __init__(self, hub, agent):
        super().__init__(hub, agent)
        self.entered = {phase: asyncio.Event() for phase in ("start", "send", "stop")}
        self.release = {phase: asyncio.Event() for phase in self.entered}
        for event in self.release.values():
            event.set()
        self.fail = set()

    async def barrier(self, phase):
        self.entered[phase].set()
        await self.release[phase].wait()
        if phase in self.fail:
            raise RuntimeError(f"simulated {phase} failure")

    async def start(self, **kwargs):
        report = await super().start(**kwargs)
        await self.barrier("start")
        return report

    async def send(self, text, steer=False):
        await self.barrier("send")
        (self.steers if steer else self.turns).append(text)

    async def stop(self):
        await self.barrier("stop")
        await super().stop()


class Audit(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        self.h = Hub(self.home, Probe)
        self.servers = []
        self.jobs = []
        for provider in ("claude", "codex"):
            self.h.add_profile(provider, "main")
            self.h.lock_provider(provider, "main")
        self.h.add_profile("claude", "alt")
        self.room = self.h.create_room("lab", str(self.home), auto_turn_budget=1)
        self.a, _ = self.h.create_agent(self.room, "a", "claude", "main")
        self.b, _ = self.h.create_agent(self.room, "b", "codex", "main")
        self.fake = Probe(self.h, self.h.agent(self.a))
        self.h.adapter_factory = lambda h, a: self.fake if a["id"] == self.a else Probe(h, a)

    async def asyncTearDown(self):
        for event in self.fake.release.values():
            event.set()
        for task in self.jobs:
            if not task.done():
                task.cancel()
        await asyncio.gather(*self.jobs, return_exceptions=True)
        for server, task in self.servers:
            server.should_exit = True
            await asyncio.wait_for(task, 5)
        if self.h:
            await self.h.close()

    async def server(self):
        self.servers.append(await serve(self.h))

    def job(self, coro):
        task = asyncio.create_task(coro)
        self.jobs.append(task)
        return task

    def one(self, sql):
        return self.h.db.execute(sql).fetchone()[0]

    def dump_contains(self, sentinel):
        return sentinel in "\n".join(self.h.db.iterdump())

    async def hold(self, phase, coro):
        self.fake.release[phase].clear()
        task = self.job(coro)
        await asyncio.wait_for(self.fake.entered[phase].wait(), 3)
        return task

    async def pending(self, command="check"):
        task = self.job(self.h.request_permission(self.a, "Bash", {"command": command}))
        await asyncio.sleep(0)
        self.assertEqual(len(self.h.pending), 1)
        return task, next(iter(self.h.pending))

    async def test_control_http_identity(self):
        await self.server()
        await self.h.start_agent(self.a)
        await self.h.start_agent(self.b)
        _, desk = self.h.create_agent(self.room, "desk", "codex", "main", kind="attached")
        async with httpx2.AsyncClient(base_url=self.h.base_url, trust_env=False) as client:
            for endpoint, token in (("room", None), ("room", "invalid"), ("gate", desk),
                                    ("gate", self.h.adapters[self.b].token)):
                headers = {"Authorization": "Bearer " + token} if token else {}
                response = await client.post("/mcp/" + endpoint, headers=headers, json={})
                self.assertEqual(response.status_code, 401)
            await self.fake.call("send_message", to=["desk"], text="receipt")
            inbox = await mcp_call(self.h.base_url, desk, "read_messages")
            self.assertEqual([(x["from"], x["role"]) for x in inbox["messages"]], [("a", "agent")])
            await self.h.stop_agent(self.a)
            response = await client.post("/mcp/room", headers={"Authorization": "Bearer " + self.fake.token}, json={})
            self.assertEqual(response.status_code, 401)

    async def test_control_reopen_real_http(self):
        await self.server()
        await self.h.start_agent(self.a)
        old = self.fake.token
        session = self.h.agent(self.a)["provider_session_id"]
        _, desk = self.h.create_agent(self.room, "desk", "codex", "main", kind="attached")
        for text in ("one", "two"):
            await self.h.post(self.room, None, "desk", text)
        server, task = self.servers.pop()
        server.should_exit = True
        await task
        await self.h.close()
        self.h = Hub(self.home, Probe)
        await self.server()
        self.assertEqual(self.h.adapters, {})
        self.assertIsNone(self.h.agent_for_token(old))
        inbox = await mcp_call(self.h.base_url, desk, "read_messages")
        self.assertEqual([x["text"] for x in inbox["messages"]], ["one", "two"])
        await self.h.start_agent(self.a)
        self.assertEqual(self.h.adapters[self.a].resumed_from, session)
        self.assertFalse(old == self.h.adapters[self.a].token)
        self.assertEqual(self.one("PRAGMA foreign_keys"), 1)
        self.assertEqual(self.one("PRAGMA journal_mode"), "wal")
        self.assertEqual(self.one("PRAGMA integrity_check"), "ok")

    async def test_control_reasoning_and_redaction(self):
        await self.h.start_agent(self.a)
        await self.h.emit(self.a, {"type": "raw", "value": self.fake.token,
                                  "password": "SENTINEL", "item": {"type": "reasoning",
                                  "content": ["SENTINEL"], "summary": ["kept"]}})
        for n in range(6):
            self.h.share_reasoning(self.a, str(n), "why", ["check"], ["assumption"], "ask")
        rows = self.h.read_messages(self.b, True)["reasoning"]["a"]
        self.assertEqual([r["claim"] for r in rows], list("12345"))
        self.assertEqual(rows[-1]["ask"], "ask")
        self.assertFalse(self.dump_contains(self.fake.token) or self.dump_contains("SENTINEL"))
        self.assertTrue(self.dump_contains("kept"))

    async def test_control_cancellation_and_lock(self):
        await self.h.start_agent(self.a)
        with self.assertRaises(HubError):
            self.h.lock_provider("claude", "alt")
        task, rid = await self.pending()
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual(self.one("SELECT status FROM permission_requests"), "expired")
        self.assertFalse(self.h.pending)
        with self.assertRaises(HubError):
            self.h.decide(rid, True)

    async def test_distinct_subjects_stay_distinct(self):
        await self.h.start_agent(self.a)
        task, rid = await self.pending("inspect Bearer SAMPLE_ALPHA")
        self.h.decide(rid, True, remember="agent")
        self.assertTrue((await task)[0])
        other = self.job(self.h.request_permission(self.a, "Bash", {"command": "inspect Bearer SAMPLE_BRAVO"}))
        await asyncio.sleep(0)
        self.assertFalse(other.done() and other.result()[0], "different command inherited allow")

    async def test_builtin_deny_precedence(self):
        await self.h.start_agent(self.a)
        tool = "mcp__room__send_message"
        request = {"to": ["human"], "text": "status"}
        self.h.add_rule("agent", self.a, tool, json.dumps(request, sort_keys=True), "deny")
        one = await self.h.request_permission(self.a, tool, request)
        two = await self.h.request_permission(self.a, tool, {"to": ["human"], "text": str(self.home)})
        self.assertEqual((one[0], two[0]), (False, False))

    async def test_malformed_subject_denied(self):
        await self.h.start_agent(self.a)
        answers = []
        for tool, data in (("", {}), ("Bash", {"command": []})):
            task = self.job(self.h.request_permission(self.a, tool, data))
            await asyncio.sleep(0)
            answers.append("pending" if not task.done() else task.result()[0])
        self.assertEqual(answers, [False, False])

    async def test_read_only_change_request(self):
        reviewer, _ = self.h.create_agent(self.room, "review", "codex", "main", mode="read-only")
        await self.h.start_agent(reviewer)
        self.h.add_rule("global", None, "fileChange", "sample.txt", "allow")
        answer = await self.h.request_permission(reviewer, "fileChange", {"path": "sample.txt"})
        self.assertIs(answer[0], False)

    async def test_broker_error_record(self):
        await self.h.start_agent(self.a)
        with patch.object(self.h, "_decide_by_rule", side_effect=ValueError), self.assertLogs("agent_room"):
            reply = await self.h.request_permission(self.a, "Bash", {"command": "check"})
        self.assertFalse(reply[0])
        self.assertEqual(self.one("SELECT status FROM permission_requests"), "denied")

    async def test_failed_record_leaves_no_rule_or_orphan(self):
        await self.h.start_agent(self.a)
        task, rid = await self.pending()
        self.h.db.execute("""CREATE TEMP TRIGGER offline BEFORE UPDATE ON permission_requests
                          BEGIN SELECT RAISE(ABORT, 'simulated write failure'); END""")
        try:
            with suppress(sqlite3.Error, HubError):
                self.h.decide(rid, True, remember="room")
        finally:
            self.h.db.execute("DROP TRIGGER offline")
        await asyncio.sleep(0)
        self.assertEqual((self.one("SELECT count(*) FROM permission_rules"), task.done(),
                          rid in self.h.pending), (0, True, False))
        self.assertFalse(task.result()[0])

    async def test_cancel_racing_decision(self):
        await self.h.start_agent(self.a)
        task, rid = await self.pending()
        task.cancel()
        with suppress(HubError):
            self.h.decide(rid, True, remember="global")
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual((self.one("SELECT status FROM permission_requests"),
                          self.one("SELECT count(*) FROM permission_rules")), ("expired", 0))

    async def test_refused_launch_had_no_room_effect(self):
        await self.server()
        self.fake.report = lambda mode: None
        launch = await self.hold("start", self.h.start_agent(self.a))
        try:
            await asyncio.wait_for(self.fake.call("share_reasoning", claim="start", why="fixture"), 5)
        except RuntimeError as refusal:
            self.assertRegex(str(refusal).lower(), "authoriz|refus|permission|verif|startup|starting")
        self.fake.release["start"].set()
        with self.assertRaises(HubError):
            await launch
        self.assertEqual(self.h.agent(self.a)["state"], "refused")
        self.assertEqual(self.one("SELECT count(*) FROM messages WHERE kind='reasoning'"), 0)

    async def test_cancel_during_start(self):
        launch = await self.hold("start", self.h.start_agent(self.a))
        launch.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await launch
        self.assertEqual((self.h.agent(self.a)["state"], self.fake.stopped,
                          self.h.agent_for_token(self.fake.token) is None), ("stopped", True, True))

    async def test_stop_during_start(self):
        await self.h.post(self.room, None, "a", "pending")
        launch = await self.hold("start", self.h.start_agent(self.a))
        await self.h.stop_agent(self.a)
        try:
            self.h.lock_provider("claude", "alt")
        except HubError:
            pass  # Continuing to reserve the old account until start unwinds is safe.
        else:
            self.assertEqual(self.one("SELECT profile_id FROM provider_locks WHERE provider='claude'"),
                             self.one("SELECT id FROM profiles WHERE name='alt'"))
        self.fake.release["start"].set()
        with suppress(HubError, asyncio.CancelledError):
            await launch
        state = self.h.agent(self.a)["state"]
        self.assertEqual((state, self.a in self.h.adapters, len(self.fake.turns)), ("stopped", False, 0))

    async def test_stop_retains_provider_reservation(self):
        await self.h.start_agent(self.a)
        stop = await self.hold("stop", self.h.stop_agent(self.a))
        try:
            with self.assertRaises(HubError):
                self.h.lock_provider("claude", "alt")
        finally:
            self.fake.release["stop"].set()
            await stop

    async def test_failed_stop_retains_provider_reservation(self):
        await self.h.start_agent(self.a)
        self.fake.fail.add("stop")
        with self.assertLogs("agent_room"), suppress(HubError):
            await self.h.stop_agent(self.a)
        self.fake.fail.clear()
        self.assertFalse(self.fake.stopped)
        with self.assertRaises(HubError):
            self.h.lock_provider("claude", "alt")

    async def test_violation_during_start(self):
        launch = await self.hold("start", self.h.start_agent(self.a))
        await self.h.emit(self.a, {"type": "violation", "detail": "fixture"})
        self.fake.release["start"].set()
        with suppress(HubError, asyncio.CancelledError):
            await launch
        self.assertEqual(self.h.agent(self.a)["state"], "refused")

    async def test_violation_fences_delivery_immediately(self):
        await self.h.start_agent(self.a)
        await self.h.emit(self.a, {"type": "violation", "detail": "fixture"})
        active = self.h.agent_for_token(self.fake.token) is not None
        await self.h.post(self.room, None, "a", "late")
        await asyncio.gather(*self.h._bg)
        self.assertEqual((active, len(self.fake.turns)), (False, 0))

    async def test_close_drains_background_work(self):
        await self.h.start_agent(self.a)
        await self.h.emit(self.a, {"type": "exit"})
        tasks = list(self.h._bg)
        await self.h.close()
        self.h = None
        results = await asyncio.gather(*tasks, return_exceptions=True)
        self.assertEqual([str(e) for e in results if isinstance(e, Exception)], [])

    async def test_second_owner_cannot_reset_live_state(self):
        await self.h.start_agent(self.a)
        try:
            second = Hub(self.home, Probe)
        except (HubError, OSError, sqlite3.OperationalError):
            return
        try:
            with self.assertRaises(HubError):
                second.lock_provider("claude", "alt")
        finally:
            await second.close()

    async def test_existing_home_is_private(self):
        other = self.home / "existing"
        other.mkdir()
        other.chmod(0o755)
        try:
            h = Hub(other, Probe)
        except (HubError, PermissionError):
            return
        try:
            self.assertEqual(oct(other.stat().st_mode & 0o777), "0o700")
        finally:
            await h.close()

    async def test_state_reason_and_exception_redacted(self):
        def fail(mode):
            raise RuntimeError("fixture " + self.fake.token)
        self.fake.report = fail
        with self.assertRaises(HubError):
            await self.h.start_agent(self.a)
        self.assertFalse(self.dump_contains(self.fake.token), "launch value persisted in state_reason")

    async def test_refusal_does_not_retain_secret(self):
        self.fake.report = lambda mode: {"token": self.fake.token}
        with self.assertRaises(HubError) as exc:
            await self.h.start_agent(self.a)
        self.assertEqual((self.dump_contains(self.fake.token), self.fake.token in str(exc.exception)),
                         (False, False), "refusal persisted or returned the launch value")

    async def test_permission_metadata_scrubbed(self):
        await self.h.start_agent(self.a)
        task, rid = await self.pending()
        self.h.decide(rid, False, note="Bearer AUDIT_NOTE_VALUE")
        answer = await task
        self.h.add_rule("agent", self.a, "Bearer AUDIT_TOOL_VALUE", "example", "deny")
        self.assertEqual((self.dump_contains("AUDIT_NOTE_VALUE"), "AUDIT_NOTE_VALUE" in answer[1],
                          self.dump_contains("AUDIT_TOOL_VALUE")), (False, False, False))

    async def test_attached_secret_in_text(self):
        desk, token = self.h.create_agent(self.room, "desk", "codex", "main", kind="attached")
        self.assertFalse(self.dump_contains(token))
        await self.h.post(self.room, desk, "b", "fixture " + token)
        inbox = self.h.read_messages(self.b)
        self.assertEqual((self.dump_contains(token), any(token in m["text"] for m in inbox["messages"])),
                         (False, False))

    async def test_raw_event_variants(self):
        await self.h.start_agent(self.a)
        await self.h.emit(self.a, {"type": "raw", "delta": {"type": "thinking_delta",
                                                            "thinking": "UNCLASSIFIED_DELTA"},
                                  "item": {"type": "reasoning", "encryptedContent": "OPAQUE_FIELD"},
                                  "meta": {self.fake.token: "value"},
                                  "message": "bearer CASE_VARIANT_VALUE"})
        self.assertEqual([self.dump_contains(s) for s in
                          ("UNCLASSIFIED_DELTA", "OPAQUE_FIELD", self.fake.token, "CASE_VARIANT_VALUE")],
                         [False] * 4)

    async def test_peer_reasoning_total_limit(self):
        self.h.share_reasoning(self.a, "c", "w" * 2000, ["ev"], ["a"], "question")
        record = self.h.read_messages(self.b, True)["reasoning"]["a"][0]
        size = sum(len(record[k]) for k in ("claim", "why", "ask"))
        size += sum(map(len, record["evidence"] + record["assumptions"]))
        self.assertLessEqual(size, 2000)

    async def test_control_bounded_ping_over_http(self):
        await self.server()
        done = asyncio.Event()
        sent = []

        async def ping(adapter, text):
            peer = "b" if adapter.agent_id == self.a else "a"
            sent.append(peer)
            if len(sent) <= 4:  # independent bound even if the product guard breaks
                await adapter.call("send_message", to=[peer], text="ping")
            if adapter.agent_id == self.b:
                done.set()

        self.h.adapter_factory = lambda h, a: FakeAdapter(h, a, ping)
        await self.h.start_agent(self.a)
        await self.h.start_agent(self.b)
        await self.h.post(self.room, None, "a", "go")
        await asyncio.wait_for(done.wait(), 6)
        async with asyncio.timeout(5):
            while any(self.h.agent(a)["state"] != "idle" for a in (self.a, self.b)):
                await asyncio.sleep(.01)
        self.assertEqual(sent, ["b", "a"])
        self.assertEqual(self.one("SELECT paused FROM rooms"), 1)
        self.assertEqual(self.one("SELECT count(*) FROM deliveries WHERE state='queued'"), 1)
        self.assertFalse(any(f.errors for f in self.h.adapters.values()))

    async def test_duplicate_recipients_atomic(self):
        rejected = False
        try:
            await self.h.post(self.room, None, ["a", "a", "b"], "once")
        except (HubError, sqlite3.IntegrityError):
            rejected = True
        counts = (self.one("SELECT count(*) FROM messages"), self.one("SELECT count(*) FROM deliveries"))
        self.assertEqual(counts, (0, 0) if rejected else (1, 2))

    async def test_cross_room_sender(self):
        other = self.h.create_room("other", str(self.home))
        agent, _ = self.h.create_agent(other, "visitor", "claude", "main")
        with suppress(HubError):
            await self.h.post(self.room, agent, "b", "wrong room")
        self.assertEqual(self.h.read_messages(self.b)["messages"], [])

    async def test_cancelled_send_recovers(self):
        await self.h.start_agent(self.a)
        send = await self.hold("send", self.h.post(self.room, None, "a", "waiting"))
        send.cancel()
        with suppress(asyncio.CancelledError):
            await send
        self.assertEqual(self.one("SELECT state FROM deliveries"), "queued")
        self.assertFalse(self.h.agent(self.a)["state"] == "running" and
                         not self.h._bg and not self.fake.turns, "no accepted turn or recovery task")

    async def test_failed_send_preserves_turn_credit(self):
        await self.h.start_agent(self.a)
        await self.h.start_agent(self.b)
        self.fake.fail.add("send")
        with self.assertLogs("agent_room"):
            await self.h.post(self.room, self.b, "a", "first")
        self.fake.fail.clear()
        await self.h.post(self.room, self.b, "a", "second")
        self.assertEqual((len(self.fake.turns), self.one("SELECT paused FROM rooms")), (1, 0))

    async def test_room_call_independent_of_ack(self):
        await self.h.start_agent(self.a)
        await self.h.start_agent(self.b)
        send = await self.hold("send", self.h.post(self.room, self.b, "a", "slow"))
        try:
            self.assertEqual(self.one("SELECT state FROM deliveries"), "queued")
            self.assertTrue(send.done(), "sender waiting on recipient acknowledgement")
        finally:
            self.fake.release["send"].set()
            await send

    async def paused_pair(self):
        await self.h.start_agent(self.a)
        await self.h.start_agent(self.b)
        await self.h.post(self.room, self.b, "a", "first")
        await self.h.emit(self.a, {"type": "state", "state": "idle"})
        await self.h.post(self.room, self.b, "a", "held")
        self.assertEqual(self.one("SELECT paused FROM rooms"), 1)

    async def test_paused_room_holds_pulls(self):
        await self.paused_pair()
        self.assertEqual(self.h.read_messages(self.a)["messages"], [])

    async def test_human_reset_wakes_other_inboxes(self):
        await self.paused_pair()
        await self.h.post(self.room, None, "b", "continue")
        self.assertEqual(self.one("SELECT paused FROM rooms"), 0)
        self.assertEqual(len(self.fake.turns), 2)

    async def test_budget_must_be_finite(self):
        try:
            room = self.h.create_room("unbounded", str(self.home), auto_turn_budget=float("inf"))
        except (HubError, ValueError, sqlite3.IntegrityError):
            return
        sender, _ = self.h.create_agent(room, "s", "claude", "main")
        target, _ = self.h.create_agent(room, "t", "codex", "main")
        await self.h.start_agent(sender)
        await self.h.start_agent(target)
        before = self.one("SELECT auto_turns_left FROM rooms WHERE name='unbounded'")
        await self.h.post(room, sender, "t", "one")
        after = self.one("SELECT auto_turns_left FROM rooms WHERE name='unbounded'")
        self.assertLess(after, before)

    async def test_control_steer_failure_and_recovery(self):
        await self.h.start_agent(self.a)
        await self.h.post(self.room, None, "a", "start")
        self.fake.fail.add("send")
        with self.assertLogs("agent_room"):
            await self.h.post(self.room, None, "a", "follow-up")
        self.fake.fail.clear()
        self.assertEqual(self.one("SELECT count(*) FROM deliveries WHERE state='queued'"), 1)
        await self.h.emit(self.a, {"type": "state", "state": "idle"})
        self.assertIn("follow-up", self.fake.turns[-1])
        self.assertEqual(self.one("SELECT count(*) FROM deliveries WHERE state='queued'"), 0)

    async def test_literal_profile_path(self):
        await self.h.start_agent(self.a)
        profile = str(self.home.parent / "audit-café")
        self.h.add_profile("codex", "extra", config_dir=profile)
        self.h.add_rule("agent", self.a, "Read", profile, "allow")
        result = await self.h.request_permission(self.a, "Read", {"file_path": profile})
        self.assertIs(result[0], False)

    async def test_decision_type_validation(self):
        await self.h.start_agent(self.a)
        task, rid = await self.pending()
        with suppress(HubError, ValueError, TypeError):
            self.h.decide(rid, "false")
        await asyncio.sleep(0)
        self.assertFalse(task.done() and bool(task.result()[0]), "non-boolean decision granted")

    async def test_close_during_start(self):
        hub = self.h
        launch = await self.hold("start", hub.start_agent(self.a))
        await hub.close()
        self.h = None
        self.fake.release["start"].set()
        result, = await asyncio.gather(launch, return_exceptions=True)
        self.assertEqual((isinstance(result, sqlite3.ProgrammingError), self.fake.stopped,
                          self.a in hub.adapters, bool(hub.tokens)), (False, True, False, False))

    async def test_control_permission_scopes(self):
        await self.h.start_agent(self.a)
        self.h.add_rule("agent", self.a, "Bash", "check", "allow")
        self.h.add_rule("room", self.room, "Bash", "check", "deny")
        self.assertFalse((await self.h.request_permission(self.a, "Bash", {"command": "check"}))[0])
        task, rid = await self.pending("check more")
        self.h.decide(rid, False)
        self.assertFalse((await task)[0])
        self.assertEqual(self.one("SELECT count(*) FROM permission_requests WHERE status='denied'"), 2)

    async def test_control_empty_queue_restart_and_token_scope(self):
        await self.h.start_agent(self.a)
        original = self.fake.token
        await self.h.stop_agent(self.a)
        self.h.adapter_factory = Probe
        await self.h.start_agent(self.a)
        self.assertIsNone(self.h.agent_for_token(original))
        self.assertFalse(self.h.adapters[self.a].turns)
        _, desk = self.h.create_agent(self.room, "desk", "codex", "main", kind="attached")
        self.h.add_profile("codex", "alt")
        self.h.lock_provider("codex", "alt")
        self.assertIsNone(self.h.agent_for_token(desk))
