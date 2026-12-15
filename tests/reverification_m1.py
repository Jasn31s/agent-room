"""Independent checks for f8ca474. Run at that revision, using test-only temp homes."""
import asyncio
from contextlib import suppress
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from agent_room.hub import Hub, HubError
from agent_room.sanitize import persistable
from tests.test_hub import HUB_TOKEN  # constant, never issued
from tests.util import Held, HubCase, ServerCase, until


class Recheck(HubCase):
    adapter = Held

    async def test_r01_commit_failure(self):
        a = await self.agent("a")
        db = self.hub.db
        task, rid = await self.ask(a, command="review")
        def block_commit(op, arg, *rest):
            deny = op == sqlite3.SQLITE_TRANSACTION and arg == "COMMIT"
            return sqlite3.SQLITE_DENY if deny else sqlite3.SQLITE_OK
        db.set_authorizer(block_commit)
        try:
            with self.assertRaises(sqlite3.DatabaseError):
                self.hub.decide(rid, True, remember="agent")
        finally:
            db.set_authorizer(None)
        self.assertFalse((await task)[0])
        try:
            again, next_id = await self.ask(a, command="review")
            if next_id is not None:
                self.hub.decide(next_id, False)
            observed = (db.in_transaction, len(self.q("SELECT id FROM permission_rules")),
                        self.q("SELECT status FROM permission_requests WHERE id=?", rid)[0][0],
                        (await again)[0])
        finally:
            db.rollback()  # confined to the disposable database
        self.assertEqual(observed, (False, 0, "denied", False))

    async def test_r02_violation_record_failure(self):
        a = await self.agent("a")
        fake = self.fakes["a"]
        task, _ = await self.ask(a, command="review")
        self.hub.db.execute("""CREATE TEMP TRIGGER busy BEFORE INSERT ON events
                            BEGIN SELECT RAISE(ABORT,'fixture'); END""")
        try:
            with suppress(sqlite3.Error, HubError):
                await fake.emit({"type": "violation", "detail": "fixture"})
        finally:
            self.hub.db.execute("DROP TRIGGER busy")
        observed = (self.hub.agent_for_token(fake.token) is not None,
                    a in self.hub.adapters, len(self.hub.pending))
        self.hub.deny_pending("cleanup")
        await task
        self.assertEqual(observed, (False, False, 0))

    async def test_r03_shutdown_stop_failure(self):
        await self.agent("a")
        old = self.fakes["a"]
        old.fail.add("stop")
        self.hub.add_profile("claude", "other")
        moved = False
        try:
            with suppress(HubError):
                await self.hub.close()
            with suppress(HubError):
                other = Hub(self.dir, Held)
                try:
                    other.lock_provider("claude", "other")
                    moved = True
                finally:
                    await other.close()
            self.assertFalse(moved and not old.stopped, "lock moved before exit confirmation")
        finally:
            old.fail.clear()

    async def test_r04_persistence(self):
        a = await self.agent("a")
        fake = self.fakes["a"]
        await fake.emit({"type": "usage", "counts": {HUB_TOKEN: 1}})
        usage = self.q("SELECT payload_json FROM events WHERE type='usage'")
        await self.hub.stop_agent(a, reason="fixture " + HUB_TOKEN)
        self.assertEqual((any(HUB_TOKEN in row[0] for row in usage),
                          HUB_TOKEN in (self.hub.agent(a)["state_reason"] or "")), (False, False))

    async def test_r05_raw_boundaries(self):
        a = await self.agent("a")
        nested = {"type": "reasoning", "summary": ["PRIVATE_FIXTURE"]}
        await self.fakes["a"].emit({"type": "raw", "item": {
            "type": "reasoning", "summary": ["PUBLIC_FIXTURE"], "content": [nested]}})
        self.assertIn("PUBLIC_FIXTURE", self.dump())
        self.assertFalse("PRIVATE_FIXTURE" in self.dump(), "nested content reached SQLite")

    def test_r06_scalar_usage(self):
        try:
            persistable({"type": "raw", "usage": 1})
        except TypeError as exc:
            self.fail(f"scalar usage raised {exc!r}")

    async def test_r07_refund_after_pause(self):
        self.hub.db.execute("UPDATE rooms SET auto_turn_budget=1,auto_turns_left=1")
        await self.agent("a")
        sender = await self.agent("s", start=False)
        desk, _ = self.hub.create_agent(self.room, "desk", "codex", "main", kind="attached")
        a = self.fakes["a"]
        a.release["send"].clear()
        a.fail.add("send")
        await self.send(sender, ["a", "desk"], "fixture")
        await asyncio.wait_for(a.entered["send"].wait(), 2)
        self.assertFalse(self.hub.read_messages(desk)["messages"])
        a.release["send"].set()
        await until(lambda: not self.hub._delivering)
        before = tuple(self.q("SELECT auto_turns_left,paused FROM rooms")[0])
        count = len(self.hub.read_messages(desk)["messages"])
        self.assertEqual((before, count), ((1, 0), 1))

    async def test_r08_action_identity(self):
        a = await self.agent("a")
        structured = {"command": "fixture", "tag": "sample"}
        literal = json.dumps(structured, sort_keys=True)
        first, rid = await self.ask(a, command=literal)
        self.hub.decide(rid, True, remember="agent")
        self.assertTrue((await first)[0])
        second, next_id = await self.ask(a, **structured)
        if next_id is not None:
            self.hub.decide(next_id, False)
        self.assertFalse((await second)[0], "two forms shared a rule")

    async def test_r09_classification(self):
        a = await self.agent("a")
        results = []
        for tool in ("mcp__", "mcp__unqualified"):
            task, rid = await self.ask(a, tool)
            if rid is not None:
                self.hub.decide(rid, False)
            value, _ = await task
            results.append("queued" if rid else value)
        self.assertEqual(results, [False, False])

    async def test_r10_blank_settings(self):
        def factory(hub, agent):
            fake = Held(hub, agent)
            fake.expected_config = fake.report = lambda mode: {"version": " ", "": " "}
            return fake
        self.hub.adapter_factory = factory
        with self.assertRaises(HubError):
            await self.agent("blank")

    async def test_r11_upgrade_path(self):
        with tempfile.TemporaryDirectory() as home:
            with sqlite3.connect(Path(home) / "agent-room.db") as db:
                db.executescript(Path("agent_room/migrations/001_init.sql").read_text())
                db.execute("PRAGMA user_version=1")
                db.execute("INSERT INTO profiles(provider,name,config_dir) VALUES('codex','p','relative-fixture')")
            db.close()
            upgraded = Hub(home, Held)
            try:
                stored = upgraded.db.execute("SELECT config_dir FROM profiles").fetchone()[0]
                rejected = upgraded._touches_protected({"command": "note relative-fixture"})
                self.assertEqual((Path(stored).is_absolute(), rejected), (True, False))
            finally:
                await upgraded.close()

    async def test_r12_closed_api(self):
        await self.hub.close()
        with self.assertRaises(HubError):
            try:
                self.hub.create_room("late", self.dir)
            except sqlite3.ProgrammingError as exc:
                self.fail(str(exc))

    async def test_r14_start_write_failure(self):
        a = await self.agent("a", start=False)
        db = self.hub.db
        db.execute("""CREATE TEMP TRIGGER no_start BEFORE UPDATE OF state ON agents
                   WHEN new.state='starting' BEGIN SELECT RAISE(ABORT,'fixture'); END""")
        try:
            with suppress(sqlite3.Error, HubError):
                await self.hub.start_agent(a)
        finally:
            db.execute("DROP TRIGGER no_start")
        leftover = (len(self.hub.launches), len(self.hub.tokens))
        failure = None
        if a in self.hub.launches:
            try:
                await self.hub.stop_agent(a)
            except (HubError, TypeError) as exc:
                failure = type(exc).__name__
        self.assertEqual((leftover, failure), ((0, 0), None))

    async def test_r15_upgrade_metadata(self):
        with tempfile.TemporaryDirectory() as home:
            with sqlite3.connect(Path(home) / "agent-room.db") as db:
                db.executescript(Path("agent_room/migrations/001_init.sql").read_text())
                db.execute("PRAGMA user_version=1")
                db.execute("""INSERT INTO permission_rules(scope,tool,subject,decision)
                           VALUES('global','Bearer METADATA_FIXTURE','sample','deny')""")
            db.close()
            upgraded = Hub(home, Held)
            try:
                self.assertFalse("METADATA_FIXTURE" in "\n".join(upgraded.db.iterdump()))
            finally:
                await upgraded.close()

    async def test_r16_restart_while_old_delivery_waits(self):
        a = await self.agent("a")
        old = self.fakes["a"]
        old.release["send"].clear()
        old.fail.add("send")
        try:
            await self.send(None, "a", "queued")
            await asyncio.wait_for(old.entered["send"].wait(), 2)
            await self.hub.stop_agent(a)
            self.assertTrue(old.stopped)
            await self.hub.start_agent(a)
            new = self.fakes["a"]
            self.assertIsNot(new, old)
            with suppress(TimeoutError):
                await asyncio.wait_for(new.entered["send"].wait(), 0.25)
            before = len(new.turns)
        finally:
            old.release["send"].set()
            await until(lambda: not self.hub._delivering)
        self.assertEqual((before, len(new.turns)), (1, 1))

    async def test_r17_missing_decision_update(self):
        a = await self.agent("a")
        db = self.hub.db
        self.hub.add_rule("agent", a, "Bash", "review", "allow")
        db.execute("""CREATE TEMP TRIGGER skip_decision BEFORE UPDATE ON permission_requests
                   BEGIN SELECT RAISE(IGNORE); END""")
        try:
            answer = await self.answer(a, "Bash", {"command": "review"})
        finally:
            db.execute("DROP TRIGGER skip_decision")
        status = self.q("SELECT status FROM permission_requests")[0][0]
        self.assertFalse(answer[0], f"positive decision with status {status}")

    async def test_c04_mixed_steering(self):
        waiting = asyncio.Event()
        async def hold(adapter, text):
            await waiting.wait()
        self.behaviors["a"] = hold
        a = await self.agent("a")
        s = await self.agent("s", start=False)
        fake = self.fakes["a"]
        await self.send(None, "a", "first")
        await self.send(s, "a", "peer")
        await self.send(None, "a", "followup")
        self.assertEqual((len(fake.turns), len(fake.steers)), (1, 1))
        self.assertNotIn("peer", fake.steers[0])
        waiting.set()
        await until(lambda: len(fake.turns) == 2)
        self.assertIn("peer", fake.turns[1])
        self.assertEqual(len(self.hub._queued(a)), 0)

    async def test_c05_sanitized_decision_control(self):
        a = await self.agent("a")
        waiter, rid = await self.ask(a, command="review " + HUB_TOKEN)
        self.assertIsNone(self.hub.decide(rid, True, remember="agent"))
        self.assertTrue((await waiter)[0])
        self.assertFalse(self.q("SELECT id FROM permission_rules"))
        self.assertFalse(HUB_TOKEN in self.dump())

    async def test_c06_cross_provider_lock(self):
        a = await self.agent("a")
        await self.agent("b", provider="codex")
        self.hub.add_profile("claude", "alt")
        with self.assertRaises(HubError):
            self.hub.lock_provider("claude", "alt")
        await self.hub.stop_agent(a)
        self.hub.lock_provider("claude", "alt")
        self.assertEqual(self.hub.caller(self.fakes["b"].token)["provider"], "codex")
        with self.assertRaises(HubError):
            await self.hub.start_agent(a)

    async def test_c01_repeated_lifecycle(self):
        a = await self.agent("a", start=False)
        for _ in range(25):
            await self.hub.start_agent(a)
            await self.hub.stop_agent(a)
        await asyncio.sleep(0)
        self.assertFalse(self.hub.tokens or self.hub.adapters or self.hub.launches or
                         self.hub._bg or self.hub.pending or self.hub._delivering)
        self.assertFalse(hasattr(self.hub, "live_secrets") or hasattr(self.hub, "human_events"))

    async def test_c02_bound_callbacks(self):
        a = await self.agent("a")
        old = self.fakes["a"]
        await self.hub.stop_agent(a)
        await self.hub.start_agent(a)
        new = self.fakes["a"]
        await old.emit({"type": "violation", "detail": "stale"})
        await old.emit({"type": "reasoning", "text": "STALE_FIXTURE"})
        self.assertIs(self.hub.adapters[a], new)
        self.assertNotIn("STALE_FIXTURE", self.dump())
        self.assertIsNone(self.hub.agent_for_token(old.token))

    async def test_c03_malformed_names(self):
        for field in ("type", "method", "sessionUpdate"):
            for item in ([], {}, None, 3):
                self.assertIsNone(persistable({"type": "raw", "event": {field: item}}))


class RoomCheck(ServerCase):
    async def test_r13_room_policy(self):
        a = await self.agent("a")
        desk, _ = self.hub.create_agent(self.room, "desk", "codex", "main", kind="attached")
        tool = "mcp__room__send_message"
        plain = {"to": ["desk"], "text": "plain"}
        await self.fakes["a"].call("send_message", **plain)
        self.assertEqual(len(self.hub.read_messages(desk)["messages"]), 1)
        self.hub.add_rule("agent", a, tool, json.dumps(plain, sort_keys=True), "deny")
        counts = []
        for args in (plain, {**plain, "text": "fixture " + self.dir}):
            self.assertFalse((await self.answer(a, tool, args))[0])
            try:
                await self.fakes["a"].call("send_message", **args)
            except RuntimeError as exc:
                self.assertRegex(str(exc), "protected|storage|denied|rule")
            counts.append(len(self.hub.read_messages(desk)["messages"]))
        self.assertEqual(counts, [0, 0])


if __name__ == "__main__":
    unittest.main(verbosity=2)
