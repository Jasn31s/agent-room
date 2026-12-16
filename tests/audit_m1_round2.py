"""Independent M1 round 2 checks. From the code revision's root, run
uv run --locked python - -v < /path/to/audit_m1_round2.py

Only temporary homes, synthetic data, fake adapters and loopback MCP are used.
Q tests assert the desired behavior, so an unresolved finding fails the test.
C tests check nearby cases where the implementation should already work.
"""
import asyncio
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from contextlib import contextmanager

from agent_room import hub as hub_module
from agent_room.fake import FakeAdapter
from agent_room.hub import Hub, HubError
from agent_room.sanitize import REDACTED, scrub
from tests.util import Held, HubCase, ServerCase, until

# Neither fixture is a credential. The first has the shape of a hub-issued token.
MARK = "aroom_" + "Q" * 43
JWT_SHAPE = "eyJabcdefgh.abcdefgh.abcdefgh"
TYPED_QUERY = json.dumps({"method": "item/reasoning/textDelta"})
OLD_INPUT = json.dumps({"DBPassword": "MARK-hidden", "tail": "-----BEGIN PRIVATE KEY-----"})


@contextmanager
def refuse(db, matches):
    """Inject an SQLite fault for a bounded part of one test."""
    def authorize(op, arg, *rest):
        return sqlite3.SQLITE_DENY if matches(op, arg) else sqlite3.SQLITE_OK

    db.set_authorizer(authorize)
    try:
        yield
    finally:
        db.set_authorizer(None)


class Authority(HubCase):
    adapter = Held

    async def test_q01_protection_added_while_pending(self):
        a = await self.agent("writer")
        path = "/example/r2-profile/fixture"
        waiting, rid = await self.ask(a, "Read", file_path=path)
        self.assertIsNotNone(rid)
        self.hub.add_profile("codex", "later", "/example/r2-profile")
        try:
            self.hub.decide(rid, True, remember="agent")
        except HubError:
            pass  # refusing a stale decision is fine if the waiter is denied
        allowed, _ = await asyncio.wait_for(waiting, 2)
        fresh, reason = await self.answer(a, "Read", {"file_path": path})
        self.assertIn("credential storage", reason)
        saved = len(self.q("SELECT id FROM permission_rules WHERE decision='allow'"))
        self.assertEqual((allowed, fresh, saved), (False, False, 0))

    async def test_q01_deny_installed_by_another_decision(self):
        a = await self.agent("writer")
        earlier, one = await self.ask(a, "WebSearch", query="fixture")
        later, two = await self.ask(a, "WebSearch", query="fixture")
        self.hub.decide(one, False, remember="agent")
        self.assertFalse((await earlier)[0])
        if two in self.hub.pending:
            try:
                self.hub.decide(two, True)
            except HubError:
                pass
        answer = await asyncio.wait_for(later, 2)
        fresh = await self.answer(a, "WebSearch", {"query": "fixture"})
        self.assertEqual((answer[0], fresh[0]), (False, False))

    async def test_q02_revoke_when_lookup_fails(self):
        desk, token = self.hub.create_agent(self.room, "desk", "codex", "main", kind="attached")
        self.assertEqual(self.hub.caller(token)["id"], desk)
        try:
            with refuse(self.hub.db, lambda op, arg: op == sqlite3.SQLITE_READ and arg == "agents"):
                self.hub.revoke_attach_token(desk)
        except sqlite3.DatabaseError:
            pass  # the caller can be told to retry the write
        self.assertFalse(bool(self.hub.agent_for_token(token)), "same hub accepted the old token after reads recovered")

    async def test_q03_failed_decision_read_finishes_waiter(self):
        a = await self.agent("author")
        task, rid = await self.ask(a, command="review")
        try:
            with refuse(self.hub.db, lambda op, arg: op == sqlite3.SQLITE_READ and arg == "permission_requests"):
                self.hub.decide(rid, False)
        except sqlite3.DatabaseError:
            pass
        await asyncio.wait([task], timeout=0.25)
        observed = (rid in self.hub.pending, task.done())
        if not task.done():
            self.hub.deny_pending("test cleanup")
        self.assertFalse((await asyncio.wait_for(task, 2))[0])
        self.assertEqual(observed, (False, True))

    async def test_q04_no_permission_handoff_in_quarantine(self):
        a = await self.agent("author")
        task, rid = await self.ask(a, command="review")
        self.hub.decide(rid, True)  # committed, but the waiter has yet to run
        self.assertFalse(task.done())
        with refuse(self.hub.db, lambda op, arg: op == sqlite3.SQLITE_TRANSACTION and arg in ("COMMIT", "ROLLBACK")):
            with self.assertRaises(sqlite3.DatabaseError):
                await self.hub.post(self.room, None, "author", "unrelated write")
        self.assertTrue(self.hub.closing)
        self.assertFalse((await task)[0], "grant first handed off after quarantine")

    async def test_q05_cancel_start_at_final_yield(self):
        a = await self.agent("author", start=False)
        starting = asyncio.create_task(self.hub.start_agent(a))
        # Cancel at the public call's last suspension, after verification but before it returns.
        for _ in range(20):
            await asyncio.sleep(0)
            if a in self.hub.adapters or starting.done():
                break
        if starting.done():  # a synchronous return after verification also closes this window
            await starting
            return
        self.assertIn(a, self.hub.adapters)
        self.assertTrue(starting.cancel())
        with self.assertRaises(asyncio.CancelledError):
            await starting
        fake = self.fakes["author"]
        self.assertEqual((bool(self.hub.agent_for_token(fake.token)), a in self.hub.adapters, fake.stopped),
                         (False, False, True))

    async def test_q06_silent_write_reconciled(self):
        a = await self.agent("author")
        self.hub.add_rule("agent", a, "Bash", "review", "allow")
        self.hub.db.execute("CREATE TEMP TRIGGER lost BEFORE UPDATE ON permission_requests "
                            "BEGIN SELECT RAISE(IGNORE); END")
        try:
            self.assertFalse((await self.answer(a, "Bash", {"command": "review"}))[0])
        finally:
            self.hub.db.execute("DROP TRIGGER lost")
        self.assertTrue((await self.answer(a, "Bash", {"command": "review"}))[0])
        self.assertEqual([r[0] for r in self.q("SELECT status FROM permission_requests ORDER BY id")],
                         ["denied", "allowed"])

    async def test_q14_named_secrets_in_permission_data(self):
        a = await self.agent("author")
        data = {"password": "MARK-control", "passphrase": "MARK-phrase",
                "authorizationheader": "MARK-header", "pwd": "MARK-pwd"}
        pending, rid = await self.ask(a, "mcp__fixture__inspect", **data)
        self.assertIsNotNone(rid)
        self.hub.decide(rid, False, remember="agent")
        self.assertFalse((await pending)[0])
        values = self.q("SELECT subject,input_json FROM permission_requests WHERE id=?", rid)[0]
        rule = self.q("SELECT subject FROM permission_rules")[0][0]
        leaked = {k: sum(v in text for text in (*values, rule)) for k, v in data.items()}
        self.assertEqual(leaked, dict.fromkeys(data, 0))

    async def test_q15_revoke_write_failure_then_clean_close(self):
        desk, token = self.hub.create_agent(self.room, "desk", "codex", "main", kind="attached")
        try:
            with refuse(self.hub.db, lambda op, arg: op == sqlite3.SQLITE_UPDATE and arg == "agents"):
                self.hub.revoke_attach_token(desk)
        except sqlite3.DatabaseError:
            pass
        self.assertIsNone(self.hub.agent_for_token(token))
        self.hub.create_room("storage-restored", self.dir)
        try:
            await self.hub.close()
        except HubError:
            self.hub.revoke_attach_token(desk)
            await self.hub.close()
        self.hub = Hub(self.dir, self.factory)
        self.assertFalse(bool(self.hub.agent_for_token(token)), "token revived after a clean shutdown with working storage")

    async def test_c01_cancelled_stop_stays_reserved(self):
        a = await self.agent("author")
        fake = self.fakes["author"]
        self.hub.add_profile("claude", "other")
        fake.release["stop"].clear()
        stopping = asyncio.create_task(self.hub.stop_agent(a))
        await asyncio.wait_for(fake.entered["stop"].wait(), 2)
        stopping.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await stopping
        self.assertFalse(bool(self.hub.agent_for_token(fake.token)))
        with self.assertRaises(HubError):
            self.hub.lock_provider("claude", "other")
        fake.release["stop"].set()
        await until(lambda: a not in self.hub.launches)
        self.hub.lock_provider("claude", "other")

    async def test_c02_stale_callbacks_cannot_touch_successor(self):
        a = await self.agent("author")
        old = self.fakes["author"]
        await self.hub.stop_agent(a)
        await self.hub.start_agent(a)
        new = self.fakes["author"]
        self.hub.add_rule("agent", a, "Bash", "review", "allow")
        await old.emit({"type": "violation", "detail": "stale"})
        self.assertFalse((await asyncio.wait_for(old.ask("Bash", {"command": "review"}), 2))[0])
        self.assertTrue((await asyncio.wait_for(new.ask("Bash", {"command": "review"}), 2))[0])
        self.assertEqual(self.hub.caller(new.token)["id"], a)

    async def test_c03_violation_during_storage_outage(self):
        a = await self.agent("author")
        fake = self.fakes["author"]
        pending, _ = await self.ask(a, command="review")
        with refuse(self.hub.db, lambda op, arg: op in (sqlite3.SQLITE_READ, sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_INSERT)):
            await fake.emit({"type": "violation", "detail": "fixture"})
            self.assertFalse((await pending)[0])
            await until(lambda: fake.stopped and self.hub.launches[a].ending is None)
        self.assertFalse(bool(self.hub.agent_for_token(fake.token)))
        self.assertEqual(self.hub.agent(a)["exit_confirmed"], 0)
        await self.hub.stop_agent(a)
        self.assertEqual(self.hub.agent(a)["exit_confirmed"], 1)


class Transport(ServerCase):
    async def test_q07_adjacent_markers(self):
        sender = await self.agent("author")
        desk, _ = self.hub.create_agent(self.room, "desk", "codex", "main", kind="attached")
        self.assertEqual((scrub(MARK), scrub(JWT_SHAPE)), (REDACTED, REDACTED))
        body = "x_" + MARK + "_" + JWT_SHAPE
        result = await self.fakes["author"].call("send_message", to=["desk"], text=body)
        stored = self.q("SELECT body FROM messages WHERE id=? AND sender_agent_id=?", result["id"], sender)[0][0]
        received = self.hub.read_messages(desk)["messages"][0]["text"]
        self.assertEqual((MARK in stored, MARK in received, JWT_SHAPE in stored), (False, False, False))

    async def test_c04_endpoint_rechecks_deny(self):
        a = await self.agent("author")
        args = {"to": ["human"], "text": "denied fixture"}
        self.hub.add_rule("agent", a, "mcp__room__send_message", args, "deny")
        with self.assertRaisesRegex(RuntimeError, "denied"):
            await self.fakes["author"].call("send_message", **args)
        self.assertFalse(self.q("SELECT id FROM messages WHERE body=?", args["text"]))
        self.assertEqual(self.q("SELECT status FROM permission_requests")[0][0], "denied")


class Upgrade(unittest.IsolatedAsyncioTestCase):
    """Construct disposable v1/v2 rows with the project's original migrations."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.path = self.home / "agent-room.db"

    def legacy(self, version=2):
        db = sqlite3.connect(self.path, isolation_level=None)
        self.addCleanup(db.close)
        db.execute("PRAGMA journal_mode=WAL")
        migrations = sorted(Path(hub_module.__file__).with_name("migrations").glob("*.sql"))
        for n, file in enumerate(migrations[:version], 1):
            db.executescript(file.read_text() + f"\nPRAGMA user_version={n};")
        db.executescript("""
            INSERT INTO profiles(provider,name) VALUES ('claude','main'), ('claude','other');
            INSERT INTO provider_locks(provider,profile_id) VALUES ('claude',1);
            INSERT INTO rooms(name,project_path) VALUES ('test','/p');
            INSERT INTO agents(room_id,profile_id,name,kind,permission_mode,state)
              VALUES (1,1,'author','spawned','strict','stopped');
        """)
        return db

    def open_hub(self):
        hub = Hub(self.home, FakeAdapter)
        self.addAsyncCleanup(hub.close)
        self.assertEqual(hub.db.execute("PRAGMA user_version").fetchone()[0], 3)
        return hub

    async def test_q08_literal_query_must_not_turn_into_another_allow(self):
        db = self.legacy()
        db.execute("INSERT INTO permission_rules(scope,tool,subject,decision) VALUES ('global','WebSearch',?,'allow')",
                   (TYPED_QUERY,))
        db.close()
        h = self.open_hub()
        await h.start_agent(1)
        task = asyncio.create_task(h.request_permission(1, "WebSearch", {"query": "null"}))
        await asyncio.sleep(0)
        h.deny_pending("manual control")
        answer = await asyncio.wait_for(task, 2)
        self.assertFalse(answer[0], f"a different query inherited permission via {answer[1]}")

    async def test_q09_already_recovered_by_schema_two(self):
        db = self.legacy()
        # f8ca474 hub.py:235-236 rewrites 'stopping' this way on its next open.
        db.execute("UPDATE agents SET state='stopped',state_reason='hub restarted'")
        db.close()
        h = self.open_hub()
        reserved = not h.agent(1)["exit_confirmed"]
        try:
            h.lock_provider("claude", "other")
        except HubError:
            pass
        locked = h.db.execute("SELECT profile_id FROM provider_locks").fetchone()[0]
        self.assertEqual((reserved, locked), (True, 1))
        h.confirm_stopped(1)
        h.lock_provider("claude", "other")

    async def test_q10_clean_structured_subject_before_free_text(self):
        db = self.legacy()
        db.execute("INSERT INTO permission_requests(agent_id,tool,input_json,subject,status,decided_by) "
                   "VALUES (1,'mcp__test__read',?,?,'denied','human')", (OLD_INPUT, OLD_INPUT))
        db.close()
        h = self.open_hub()
        subject, payload = h.db.execute("SELECT subject,input_json FROM permission_requests").fetchone()
        self.assertEqual(("MARK-hidden" in subject, "MARK-hidden" in payload), (False, False))

    async def test_q11_check_the_final_migrated_path(self):
        db = self.legacy(1)
        raw = "profiles/Bearer abcd/!/../efgh1234"
        self.assertEqual(scrub(raw), raw)
        db.execute("UPDATE profiles SET config_dir=? WHERE id=1", (raw,))
        db.close()
        h = self.open_hub()
        self.assertFalse(h.db.execute("SELECT profile_id FROM provider_locks").fetchall())
        final = h.db.execute("SELECT config_dir FROM profiles WHERE id=1").fetchone()[0]
        self.assertTrue(scrub(final) == final, "the normalized path contains a recognized credential shape")

    def marker_files(self):
        return sorted(p.name for p in self.home.glob("agent-room.db*") if b"MARK-upgrade-file" in p.read_bytes())

    def file_fixture(self):
        db = self.legacy()
        db.execute("UPDATE rooms SET project_path='/test/Bearer MARK-upgrade-file'")
        db.close()
        self.assertIn("agent-room.db", self.marker_files())

    def check_upgrade(self):
        h = self.open_hub()
        self.assertEqual(h.db.execute("SELECT project_path FROM rooms").fetchone()[0], "/test/" + REDACTED)
        self.assertEqual(self.marker_files(), [], "clean SQL view, stale bytes on disk")

    async def test_q12_interrupted_checkpoint(self):
        self.file_fixture()
        # Only this temporary child exits, after commit and before checkpoint execution.
        child = """
import os, sqlite3, sys
from agent_room.hub import Hub
from agent_room.fake import FakeAdapter
connect = sqlite3.connect
def trace(sql):
    if "wal_checkpoint" in sql.lower():
        os._exit(47)
def traced(*args, **kwargs):
    db = connect(*args, **kwargs)
    db.set_trace_callback(trace)
    return db
sqlite3.connect = traced
Hub(sys.argv[1], FakeAdapter)
"""
        proc = await asyncio.create_subprocess_exec(sys.executable, "-c", child, str(self.home))
        self.assertEqual(await asyncio.wait_for(proc.wait(), 20), 47)
        self.check_upgrade()

    async def test_q12_busy_checkpoint(self):
        self.file_fixture()
        reader = sqlite3.connect(self.path)
        try:
            reader.execute("BEGIN")
            reader.execute("SELECT project_path FROM rooms").fetchone()
            try:
                h = self.open_hub()
            except (HubError, sqlite3.OperationalError):
                h = None  # refusing to serve until cleanup is possible is safe
        finally:
            reader.close()
        if h is None:
            self.check_upgrade()
            return
        self.assertEqual(h.db.execute("SELECT project_path FROM rooms").fetchone()[0], "/test/" + REDACTED)
        self.assertEqual(self.marker_files(), [], "hub opened despite incomplete cleanup")

    async def test_c05_normal_upgrade(self):
        self.file_fixture()
        self.check_upgrade()

    async def test_c06_direct_upgrade_preserves_stop_reservation(self):
        db = self.legacy()
        db.execute("UPDATE agents SET state='stopping'")
        db.close()
        h = self.open_hub()
        with self.assertRaises(HubError):
            await h.start_agent(1)
        with self.assertRaises(HubError):
            h.lock_provider("claude", "other")
        h.confirm_stopped(1)
        h.lock_provider("claude", "other")


class Delivery(HubCase):
    adapter = Held

    async def test_q13_last_credit_and_failed_delivery_record(self):
        self.hub.db.execute("UPDATE rooms SET auto_turn_budget=1, auto_turns_left=1")
        sender = await self.agent("sender")
        target = await self.agent("target")
        self.hub.db.execute("CREATE TEMP TRIGGER no_mark BEFORE UPDATE ON deliveries "
                            "BEGIN SELECT RAISE(ABORT, 'fixture'); END")
        try:
            await self.send(sender, ["target"], "one peer turn")
            await until(lambda: target not in self.hub.launches)
        finally:
            self.hub.db.execute("DROP TRIGGER no_mark")
        self.assertEqual(len(self.fakes["target"].turns), 1)
        await self.hub.start_agent(target)
        await until(lambda: not self.hub._delivering)
        observed = (len(self.fakes["target"].turns), self.q("SELECT state FROM deliveries")[0][0],
                    tuple(self.q("SELECT paused, auto_turns_left FROM rooms")[0]))
        self.assertEqual(observed, (1, "delivered", (0, 0)))

    async def test_c08_no_immediate_retry_after_refund(self):
        # A second offer would end normally, bounding the test even under mutation R07c.
        class RefuseOnce(FakeAdapter):
            offers = 0

            async def send(self, text, steer=False):
                self.offers += 1
                if self.offers == 1:
                    raise RuntimeError("synthetic refusal")

        sender = await self.agent("sender")
        self.adapter = RefuseOnce
        await self.agent("target")
        await self.send(sender, ["target"], "fixture")
        self.assertEqual(self.fakes["target"].offers, 1)
        self.assertEqual(self.q("SELECT state FROM deliveries")[0][0], "queued")

    async def test_c09_consecutive_fast_deliveries(self):
        class Fast(FakeAdapter):
            async def send(self, text, steer=False):
                self.turns.append(text)
                await self.emit({"type": "state", "state": "idle"})

        self.adapter = Fast
        await self.agent("target")
        for text in ("first", "second"):
            await self.hub.post(self.room, None, ["target"], text)
        await asyncio.sleep(0)
        self.assertEqual(len(self.fakes["target"].turns), 2)
        self.assertEqual([r[0] for r in self.q("SELECT state FROM deliveries ORDER BY message_id")],
                         ["delivered", "delivered"])

    async def test_c07_mixed_pull_costs_one_credit(self):
        self.hub.db.execute("UPDATE rooms SET auto_turn_budget=1, auto_turns_left=1")
        a = await self.agent("author")
        b, _ = self.hub.create_agent(self.room, "desk", "codex", "main", kind="attached")
        self.hub.share_reasoning(a, "fixture", "verified", ["a"], ["b"], "next")
        await self.send(a, ["desk"], "first")
        result = self.hub.read_messages(b, include_reasoning=True)
        self.assertEqual(result["messages"][0]["text"], "first")
        self.assertEqual(result["reasoning"]["author"][0]["ask"], "next")
        await self.send(a, ["desk"], "second")
        for _ in range(5):
            result = self.hub.read_messages(b, include_reasoning=True)
            self.assertEqual((result["messages"], result["reasoning"]), ([], {}))
        self.assertEqual(tuple(self.q("SELECT paused,auto_turns_left FROM rooms")[0]), (1, 0))
        await self.hub.resume_room(self.room)
        self.assertEqual(self.hub.read_messages(b)["messages"][0]["text"], "second")


if __name__ == "__main__":
    unittest.main()
