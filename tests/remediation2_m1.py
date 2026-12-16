"""Regression tests for the second M1 remediation, beyond the auditor's own 23 checks.

    uv run --locked python -m unittest -v tests.remediation2_m1

The auditor's checks are kept as written in tests/reverification_m1.py. These tests cover the other
members of each class of defect, the ones M1_REVERIFICATION.md did not list. Each test names the
finding whose class it guards (M1_REMEDIATION_2.md). The file name keeps it out of baseline discovery.
"""
import asyncio
import json
import os
import pwd
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import patch

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from agent_room import hub as hub_module
from agent_room.fake import FakeAdapter, mcp_call
from agent_room.hub import ROOM_TOOLS, Hub, HubError, _action
from agent_room.sanitize import REDACTED, persistable, sanitize, scrub

from .test_hub import HUB_TOKEN  # the shape of a credential this hub issues; never issued
from .util import Held, HubCase, ServerCase, until

ROOT = Path(__file__).parent.parent
MIGRATIONS = ROOT / "agent_room" / "migrations"
PROTECTED = "touches Agent Room or provider credential storage"
ABORT = "BEGIN SELECT RAISE(ABORT, 'simulated write failure'); END"


@contextmanager
def refusing(db, *statements):
    """Make SQLite refuse the named transaction statements ("COMMIT", "ROLLBACK"), or every write if none is named."""
    writes = (sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE)

    def authorizer(op, arg, *rest):
        refused = (op == sqlite3.SQLITE_TRANSACTION and arg in statements) if statements else op in writes
        return sqlite3.SQLITE_DENY if refused else sqlite3.SQLITE_OK

    db.set_authorizer(authorizer)
    try:
        yield
    finally:
        try:
            db.set_authorizer(None)
        except sqlite3.ProgrammingError:
            pass  # the hub closed this connection in the meantime


def old_database(home, version, script=""):
    """A database as an earlier version left it: the first `version` migrations, then `script`."""
    db = sqlite3.connect(Path(home) / "agent-room.db")
    for n, f in enumerate(sorted(MIGRATIONS.glob("*.sql"))[:version], 1):
        db.executescript(f.read_text() + f"\nPRAGMA user_version={n};")
    db.executescript(script)
    db.close()


class Transactions(HubCase):
    """R01, R02, R14, R17: grant after commit, revoke before write."""
    adapter = Held

    def budget(self):
        return tuple(self.q("SELECT auto_turns_left, paused FROM rooms")[0])

    async def test_a_failed_commit_leaves_nothing_behind_on_any_route(self):
        """R01: the commit is inside the transaction's failure handling, wherever a transaction is used."""
        a = await self.agent("a", start=False)
        s = await self.agent("s", start=False)
        desk, _ = self.hub.create_agent(self.room, "desk", "codex", "main", kind="attached")
        await self.send(s, ["desk"], "from a peer")
        counts = lambda: tuple(self.q(f"SELECT COUNT(*) FROM {t}")[0][0] for t in ("messages", "deliveries", "agents"))
        before, credit = counts(), self.budget()
        with refusing(self.hub.db, "COMMIT"):
            with self.assertRaises(sqlite3.DatabaseError):
                await self.hub.post(self.room, None, ["a"], "half sent?")
            with self.assertRaises(sqlite3.DatabaseError):
                self.hub.read_messages(desk)
            with self.assertRaises(sqlite3.DatabaseError):
                self.hub.create_agent(self.room, "desk2", "codex", "main", kind="attached")
            self.assertFalse(self.hub.db.in_transaction)
        self.assertEqual((counts(), self.budget(), self.hub.closing), (before, credit, False))
        self.assertEqual(self.q("SELECT state FROM deliveries")[0][0], "queued")  # the pull handed nothing over
        self.assertEqual([m["text"] for m in self.hub.read_messages(desk)["messages"]], ["from a peer"])
        self.assertTrue(await self.send(None, ["a"], "sent"))  # the connection is in order again

    async def test_a_connection_that_cannot_roll_back_grants_nothing_more(self):
        """R01: if the rollback fails too, the hub stops; what the stuck transaction shows is never used."""
        a = await self.agent("a")
        task, rid = await self.ask(a, command="review")
        with self.assertLogs("agent_room", "CRITICAL"), refusing(self.hub.db, "COMMIT", "ROLLBACK"):
            with self.assertRaises(sqlite3.DatabaseError):
                self.hub.decide(rid, True, remember="agent")
            self.assertTrue(self.hub.closing)
            self.assertEqual(await self.answer(a, "Bash", {"command": "review"}), (False, "denied: broker error"))
        self.assertEqual(await task, (False, "denied: the decision could not be stored"))
        await self.hub.close()  # discards the transaction that could not be rolled back
        self.hub = Hub(self.dir, self.factory)  # teardown closes this one
        self.assertEqual(self.q("SELECT COUNT(*) FROM permission_rules")[0][0], 0)
        self.assertEqual({r[0] for r in self.q("SELECT status FROM permission_requests")}, {"expired"})
        # Its stop was confirmed, but the record of that was lost with the transaction: the account stays reserved.
        with self.assertRaisesRegex(HubError, "unconfirmed"):
            await self.hub.start_agent(a)
        self.hub.confirm_stopped(a)
        await self.hub.start_agent(a)
        task, rid = await self.ask(a, command="review")
        self.assertIsNotNone(rid, "a grant survived a transaction that never committed")
        self.hub.decide(rid, False)
        await task

    async def test_a_grant_by_rule_needs_its_record(self):
        """R17: whether the record is rejected or silently changes nothing, the answer is a deny."""
        a = await self.agent("a")
        self.hub.add_rule("agent", a, "Bash", "review", "allow")
        self.assertEqual(await self.answer(a, "Bash", {"command": "review"}), (True, "remembered rule"))  # control
        for effect in ("RAISE(ABORT, 'simulated write failure')", "RAISE(IGNORE)"):
            self.hub.db.execute(f"CREATE TEMP TRIGGER no_record BEFORE UPDATE ON permission_requests "
                                f"BEGIN SELECT {effect}; END")
            try:
                with self.assertLogs("agent_room", "ERROR") if "ABORT" in effect else self.assertNoLogs("agent_room"):
                    allowed, reason = await self.answer(a, "Bash", {"command": "review"})
            finally:
                self.hub.db.execute("DROP TRIGGER no_record")
            self.assertEqual((allowed, reason.startswith("denied")), (False, True), effect)

    async def test_fencing_does_not_depend_on_storage(self):
        """R02: with every write refused, a violation still ends the launch at once, and nothing is raised into the adapter."""
        a = await self.agent("a")
        fake = self.fakes["a"]
        waiting = [(await self.ask(a, command=command))[0] for command in ("make", "make test")]
        self.hub.add_profile("claude", "alt")
        with self.assertLogs("agent_room", "ERROR"), refusing(self.hub.db):
            await fake.emit({"type": "violation", "detail": "fixture"})
            self.assertEqual((self.hub.agent_for_token(fake.token), a in self.hub.adapters, self.hub.pending),
                             (None, False, {}))
            self.assertEqual([await task for task in waiting], [(False, "agent refused")] * 2)
            await until(lambda: fake.stopped and self.hub.launches[a].ending is None)
            # The process is gone but that could not be recorded: the handle and the account stay held.
            with self.assertRaisesRegex(HubError, "confirmed stopped"):
                self.hub.lock_provider("claude", "alt")
        await self.hub.stop_agent(a)  # storage is back: the retry records it
        self.assertEqual((self.state(a), a in self.hub.launches), ("refused", False))
        self.hub.lock_provider("claude", "alt")
        # The two denies were answered while nothing could be written. They are recorded at the next request.
        self.assertEqual({r[0] for r in self.q("SELECT status FROM permission_requests")}, {"pending"})
        self.assertEqual((await self.answer(a, "Bash", {"command": "make"}))[0], False)
        self.assertEqual({tuple(r) for r in self.q("SELECT status, decided_by FROM permission_requests")}, {("denied", "builtin")})

    async def test_revoking_an_attach_token_does_not_depend_on_storage(self):
        """R02 class: a revocation takes effect in memory first, for an attached session as for a launch."""
        desk, token = self.hub.create_agent(self.room, "desk", "codex", "main", kind="attached")
        self.assertEqual(self.hub.agent_for_token(token)["name"], "desk")  # control
        with refusing(self.hub.db):
            with self.assertRaises(sqlite3.DatabaseError):  # the human is told that it is not on record
                self.hub.revoke_attach_token(desk)
            self.assertIsNone(self.hub.agent_for_token(token))
        self.assertIsNone(self.hub.agent_for_token(token))  # storage is back; the token stays dead
        self.hub.revoke_attach_token(desk)  # the retry records it
        self.assertEqual(tuple(self.q("SELECT state, attach_token_hash FROM agents WHERE id=?", desk)[0]), ("stopped", None))
        fresh = self.hub.issue_attach_token(desk)
        self.assertEqual((self.hub.agent_for_token(fresh)["name"], self.hub.agent_for_token(token)), ("desk", None))

    async def test_text_that_cannot_be_stored_is_redacted_not_raised(self):
        """R02 class: half a character (a lone surrogate) from a provider must not stop a fence, a stop or a close."""
        bad = "\ud83d"
        a = await self.agent("a")
        await self.send(None, ["a"], f"hello {bad}")
        self.assertEqual((await self.answer(a, "Bash", {"command": 5, bad: bad}))[0], False)
        task, rid = await self.ask(a, command=f"echo {bad}")
        self.assertIsNone(self.hub.decide(rid, True, remember="agent"))  # its subject was changed, so it is not remembered
        self.assertTrue((await task)[0])
        await self.fakes["a"].emit({"type": "violation", "detail": f"edited {bad}"})  # not raised into the adapter
        await until(lambda: a not in self.hub.launches)
        self.assertEqual((self.state(a), self.hub.agent(a)["state_reason"]), ("refused", f"unsupervised action: edited {REDACTED}"))
        await self.hub.start_agent(a)
        await self.hub.stop_agent(a, reason=bad)
        self.assertEqual((self.state(a), self.hub.agent(a)["state_reason"]), ("stopped", REDACTED))
        self.assertNotIn(bad, self.dump())

    async def test_a_stop_that_cannot_be_recorded_is_not_confirmed(self):
        """R02, R03: the reservation is released by the record of the exit, not by the attempt."""
        a = await self.agent("a")
        fake = self.fakes["a"]
        with self.assertLogs("agent_room", "ERROR"), refusing(self.hub.db):
            with self.assertRaisesRegex(HubError, "did not confirm"):
                await self.hub.stop_agent(a)
            self.assertEqual((self.hub.agent_for_token(fake.token), fake.stopped, a in self.hub.launches),
                             (None, True, True))
        self.assertEqual(self.q("SELECT exit_confirmed FROM agents WHERE id=?", a)[0][0], 0)
        await self.hub.stop_agent(a)
        self.assertEqual(tuple(self.q("SELECT state, exit_confirmed FROM agents WHERE id=?", a)[0]), ("stopped", 1))

    async def test_a_start_is_one_cleanup_scope(self):
        """R14: whatever fails between registering a launch and verifying it, nothing of the launch is left."""
        class NoCoroutine(Held):
            def start(self, **kwargs):  # fails before there is a task to cancel
                raise TypeError("fixture: wrong signature")

        def none(hub, agent):
            raise RuntimeError("fixture: no adapter")

        a = await self.agent("a", start=False)
        await self.send(None, ["a"], "queued")
        for factory, error in ((none, "RuntimeError"), (NoCoroutine, "TypeError"), (self.factory, "IntegrityError")):
            self.hub.adapter_factory = factory
            if error == "IntegrityError":  # the launch reports correctly, but "verified" cannot be stored
                self.hub.db.execute("CREATE TEMP TRIGGER no_idle BEFORE UPDATE OF state ON agents "
                                    f"WHEN new.state='idle' {ABORT}")
            with self.assertLogs("agent_room", "ERROR"), self.assertRaisesRegex(HubError, f"failed to start \\({error}\\)"):
                await self.hub.start_agent(a)
            self.assertEqual((self.hub.launches, self.hub.tokens, self.hub.adapters, self.state(a)), ({}, {}, {}, "stopped"))
            if factory is not none:  # the reason names the error's type, never its text
                self.assertEqual(self.hub.agent(a)["state_reason"], f"start failed ({error})")
        self.assertEqual((self.fakes["a"].stopped, self.fakes["a"].turns), (True, []))  # never verified, so never delivered to
        self.hub.db.execute("DROP TRIGGER no_idle")
        await self.hub.start_agent(a)  # and none of it is in the way of a good start
        self.assertEqual((self.state(a), len(self.fakes["a"].turns)), ("running", 1))

    async def test_a_write_that_stored_nothing_is_a_failed_write(self):
        """R17 class: an insert that stored no row hands back no other row's id, and an update that changed nothing is not done."""
        a = await self.agent("a")
        b = await self.agent("b")
        desk, token = self.hub.create_agent(self.room, "desk", "codex", "main", kind="attached")
        self.hub.add_profile("antigravity", "me")
        first, rid = await self.ask(a, command="review")
        ignore = lambda name, event: self.hub.db.execute(
            f"CREATE TEMP TRIGGER {name} BEFORE {event} BEGIN SELECT RAISE(IGNORE); END")
        for table in ("permission_requests", "messages", "permission_rules", "provider_locks"):
            ignore("skip_" + table, f"INSERT ON {table}")
        ignore("skip_agents", "UPDATE ON agents")
        with self.assertLogs("agent_room", "ERROR"):  # b's request is not stored, so it does not exist: not under a's id either
            self.assertEqual(await self.answer(b, "Bash", {"command": "other"}), (False, "denied: broker error"))
        self.assertEqual(list(self.hub.pending), [rid])
        for call, args in ((self.hub.add_rule, ("global", None, "Bash", "ls", "allow")), (self.hub.revoke_attach_token, (desk,)),
                           (self.hub.issue_attach_token, (desk,)), (self.hub.lock_provider, ("antigravity", "me"))):
            with self.assertRaises(sqlite3.IntegrityError, msg=call.__name__):
                call(*args)
        with self.assertRaises(sqlite3.IntegrityError):
            await self.hub.post(self.room, None, ["b"], "to nobody")
        with self.assertRaises(sqlite3.IntegrityError):
            self.hub.decide(rid, True, remember="global")  # its rule cannot be stored, so neither is the decision
        self.assertEqual(await first, (False, "denied: the decision could not be stored"))
        for name in ("permission_requests", "messages", "permission_rules", "provider_locks", "agents"):
            self.hub.db.execute("DROP TRIGGER skip_" + name)
        self.assertEqual(self.fakes["b"].turns, [])  # nothing was sent
        # The revocation could not be stored, and the human was told. The token is dead in this hub all the same.
        self.assertEqual((self.hub.agent_for_token(token), self.q("SELECT attach_token_hash IS NULL FROM agents WHERE id=?", desk)[0][0]),
                         (None, 0))
        self.assertEqual([self.q(f"SELECT COUNT(*) FROM {t}")[0][0] for t in ("permission_rules", "messages", "deliveries")], [0] * 3)
        self.assertEqual(self.q("SELECT COUNT(*) FROM provider_locks WHERE provider='antigravity'")[0][0], 0)

    async def test_what_belongs_together_is_stored_together(self):
        """R01 class: an event and its effect, a credit and its turn, an attached agent and its token."""
        self.hub.db.execute("UPDATE rooms SET auto_turn_budget=1, auto_turns_left=1")
        a = await self.agent("a")
        s = await self.agent("s", start=False)
        fake = self.fakes["a"]
        events = lambda: self.q("SELECT COUNT(*) FROM events")[0][0]
        stored = events()
        self.hub.db.execute(f"CREATE TEMP TRIGGER no_message BEFORE INSERT ON messages {ABORT}")
        with self.assertLogs("agent_room", "ERROR"):
            await fake.emit({"type": "text", "text": "an answer"})  # logged, not raised into the adapter
        self.hub.db.execute("DROP TRIGGER no_message")
        self.assertEqual(events(), stored)  # no event on record without the message it produced
        await until(lambda: a not in self.hub.launches)  # and the hub ended the launch it could not keep a record of
        self.assertEqual((self.state(a), self.hub.agent(a)["state_reason"]), ("stopped", "storage failure (IntegrityError)"))
        await self.hub.start_agent(a)
        fake = self.fakes["a"]

        self.hub.db.execute(f"CREATE TEMP TRIGGER no_turn BEFORE UPDATE OF state ON agents WHEN new.state='running' {ABORT}")
        with self.assertLogs("agent_room", "ERROR"):
            await self.send(s, ["a"], "from a peer")
            await until(lambda: not self.hub._delivering)
            await until(lambda: a not in self.hub.launches)  # nothing would offer it the message again: ended, not left idle
        self.hub.db.execute("DROP TRIGGER no_turn")
        self.assertEqual((self.budget(), fake.turns, self.state(a)), ((1, 0), [], "stopped"))  # no credit spent on no turn
        await self.hub.start_agent(a)
        await until(lambda: self.fakes["a"].turns)  # and the next start is offered what stayed queued
        self.assertIn("from a peer", self.fakes["a"].turns[0])

        self.hub.db.execute(f"CREATE TEMP TRIGGER no_token BEFORE UPDATE OF attach_token_hash ON agents {ABORT}")
        with self.assertRaises(sqlite3.IntegrityError):
            self.hub.create_agent(self.room, "desk", "codex", "main", kind="attached")
        self.hub.db.execute("DROP TRIGGER no_token")
        self.assertEqual(self.q("SELECT COUNT(*) FROM agents WHERE name='desk'")[0][0], 0)


class Reservation(HubCase):
    """R03, R16: a launch owns what runs for it, and its account stays reserved until its exit is confirmed."""
    adapter = Held

    async def test_close_reports_an_unconfirmed_stop_and_can_be_retried(self):
        """R03: a hub whose agent did not confirm its stop is not closed: it keeps the home and says so."""
        a = await self.agent("a")
        fake = self.fakes["a"]
        fake.fail.add("stop")
        with self.assertLogs("agent_room", "ERROR"), self.assertRaisesRegex(HubError, "did not confirm"):
            await self.hub.close()
        self.assertEqual((self.hub.closing, self.hub.agent_for_token(fake.token)), (True, None))
        with self.assertRaisesRegex(HubError, "already owns"):
            Hub(self.dir, Held)
        with self.assertRaisesRegex(HubError, "shutting down"):
            await self.hub.post(self.room, None, ["a"], "no new work")
        self.assertEqual(tuple(self.q("SELECT state, exit_confirmed FROM agents WHERE id=?", a)[0]), ("stopping", 0))
        fake.fail.clear()
        await self.hub.close()  # the retry
        self.assertTrue(fake.stopped)
        self.hub = Hub(self.dir, self.factory)  # teardown closes this one
        self.assertEqual(tuple(self.q("SELECT state, exit_confirmed FROM agents WHERE id=?", a)[0]), ("stopped", 1))

    async def test_a_stop_that_does_not_return_is_not_a_confirmed_stop(self):
        """R03: a timeout at shutdown is treated like a failed stop, not waited out and forgotten."""
        await self.agent("a")
        fake = self.fakes["a"]
        fake.release["stop"].clear()
        with patch.object(hub_module, "STOP_TIMEOUT", 0.05), self.assertLogs("agent_room", "ERROR"):
            with self.assertRaisesRegex(HubError, "did not confirm"):
                await asyncio.wait_for(self.hub.close(), 5)
        with self.assertRaisesRegex(HubError, "already owns"):
            Hub(self.dir, Held)
        fake.release["stop"].set()  # the stop that was still running now completes
        await self.hub.close()
        self.assertEqual((fake.stopped, self.hub.launches), (True, {}))
        self.hub = Hub(self.dir, self.factory)

    async def test_deleting_the_lock_file_does_not_admit_a_second_hub(self):
        """M02 class: the home itself is locked, so a lock file that is deleted and made again changes nothing."""
        await self.agent("a")
        os.unlink(Path(self.dir) / "hub.lock")
        with self.assertRaisesRegex(HubError, "already owns"):
            Hub(self.dir, Held)
        self.assertEqual(self.state(1), "idle")  # the running hub's state was not reset

    async def test_an_allow_is_not_handed_to_a_launch_that_was_fenced_meanwhile(self):
        """R02 class: the fence also covers an answer that was decided but not yet handed over."""
        a = await self.agent("a")
        task, rid = await self.ask(a, command="make")
        self.hub.decide(rid, True)  # decided and stored, the waiter has not run yet
        await self.fakes["a"].emit({"type": "violation", "detail": "fixture"})
        self.assertEqual(await task, (False, "agent refused"))
        self.assertEqual(self.q("SELECT status FROM permission_requests")[0][0], "expired")  # on record as never delivered

    async def test_a_stop_that_ends_in_cancellation_is_a_failed_stop(self):
        """R03 class: whatever a stop does other than return, the launch is kept and the stop can be retried."""
        a = await self.agent("a")
        fake = self.fakes["a"]

        async def cancelled():
            raise asyncio.CancelledError

        fake.stop, stop = cancelled, fake.stop
        with self.assertLogs("agent_room", "ERROR"), self.assertRaisesRegex(HubError, "did not confirm"):
            await self.hub.stop_agent(a)
        self.assertEqual((self.state(a), a in self.hub.launches), ("stopping", True))
        fake.stop = stop
        await self.hub.stop_agent(a)
        self.assertEqual((self.state(a), a in self.hub.launches, fake.stopped), ("stopped", False, True))

    async def test_an_adapter_that_ignores_cancellation_is_stopped_and_never_goes_live(self):
        """R03, R14 class: the hub does not depend on an adapter honouring a cancellation."""
        gate = asyncio.Event()
        self.addCleanup(gate.set)  # whatever happens, the fixture's start ends with the test

        class Deaf(Held):
            async def start(self, **kwargs):
                report = await FakeAdapter.start(self, **kwargs)
                while not gate.is_set():
                    try:
                        await gate.wait()
                    except asyncio.CancelledError:
                        pass  # against the contract: a start may be cancelled at any await
                return report

        self.adapter = Deaf
        a = await self.agent("a", start=False)
        starting = asyncio.create_task(self.hub.start_agent(a))
        await until(lambda: "a" in self.fakes)
        with patch.object(hub_module, "STOP_TIMEOUT", 0.05):
            await asyncio.wait_for(self.hub.stop_agent(a), 5)  # the stop is not held up by a start that will not unwind
        self.assertEqual((self.fakes["a"].stopped, self.state(a)), (True, "stopped"))
        gate.set()
        with self.assertRaisesRegex(HubError, "halted while starting"):
            await starting
        gate.clear()
        starting = asyncio.create_task(self.hub.start_agent(a))
        await asyncio.sleep(0.05)
        starting.cancel()  # swallowed by the adapter, which then reports correct settings
        await asyncio.sleep(0.05)
        gate.set()
        with self.assertRaises(asyncio.CancelledError):
            await starting
        self.assertEqual((self.state(a), a in self.hub.adapters, self.fakes["a"].stopped), ("stopped", False, True))

    async def test_close_is_bounded_when_a_send_ignores_its_cancellation(self):
        """R03 class: every wait in close() has a bound, whatever an adapter does."""
        gate = asyncio.Event()
        self.addCleanup(gate.set)

        class DeafSend(Held):
            async def send(self, text, steer=False):
                self.entered["send"].set()
                while not gate.is_set():
                    try:
                        await gate.wait()
                    except asyncio.CancelledError:
                        pass  # against the contract

        self.adapter = DeafSend
        a = await self.agent("a")
        await self.send(None, ["a"], "work")
        await self.fakes["a"].entered["send"].wait()
        with patch.object(hub_module, "STOP_TIMEOUT", 0.05), self.assertLogs("agent_room", "ERROR"):
            await asyncio.wait_for(self.hub.close(), 5)  # its agent is confirmed stopped; the stuck call is abandoned
        self.assertTrue(self.fakes["a"].stopped)
        gate.set()  # the abandoned call returns into a closed hub, and that is harmless
        await asyncio.sleep(0.05)
        self.hub = Hub(self.dir, self.factory)  # teardown closes this one
        self.assertEqual(tuple(self.q("SELECT state, exit_confirmed FROM agents WHERE id=?", a)[0]), ("stopped", 1))

    async def test_a_replaced_launch_is_not_answered_for_its_successor(self):
        """R16 class: an approval asked through an adapter belongs to that adapter's launch, as its events do."""
        a = await self.agent("a")
        old = self.fakes["a"]
        await self.hub.stop_agent(a)
        await self.hub.start_agent(a)
        self.hub.add_rule("agent", a, "Bash", "make", "allow")
        self.assertEqual(await asyncio.wait_for(old.ask("Bash", {"command": "make"}), 2),
                         (False, "the agent has no verified launch"))
        self.assertEqual(await asyncio.wait_for(self.fakes["a"].ask("Bash", {"command": "make"}), 2),
                         (True, "remembered rule"))  # control: the current launch is answered
        self.assertEqual(self.hub.pending, {})

    async def test_an_allow_whose_waiter_was_cancelled_is_on_record_as_not_given(self):
        """H04 class: a request whose waiting call was cancelled is expired, also just after the decision."""
        a = await self.agent("a")
        task, rid = await self.ask(a, command="make")
        self.hub.decide(rid, True)
        task.cancel()  # before the waiter has run again
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual(self.q("SELECT status FROM permission_requests")[0][0], "expired")

    async def test_only_an_agent_without_a_launch_can_be_confirmed_by_hand(self):
        """R03: while the hub holds the handle, the way to release the account is to stop the agent."""
        a = await self.agent("a")
        with self.assertRaisesRegex(HubError, "stop it instead"):
            self.hub.confirm_stopped(a)
        await self.hub.stop_agent(a)
        self.hub.confirm_stopped(a)  # nothing to confirm: not an error
        self.assertEqual(self.hub.agent(a)["state_reason"], "stopped by the human")

    async def test_a_launch_that_dies_while_it_is_sent_a_turn_did_not_receive_it(self):
        """R16, M04: a turn handed to a launch that ended meanwhile is not delivered and costs nothing."""
        class Dying(Held):
            async def send(self, text, steer=False):
                await self.emit({"type": "exit", "detail": "died reading the turn"})  # and then returns normally

        self.hub.db.execute("UPDATE rooms SET auto_turn_budget=2, auto_turns_left=2")
        self.adapter = Dying
        a = await self.agent("a")
        s = await self.agent("s", start=False)
        await self.send(s, ["a"], "work")
        await until(lambda: a not in self.hub.launches)
        self.assertEqual((self.q("SELECT state FROM deliveries")[0][0], self.q("SELECT auto_turns_left FROM rooms")[0][0],
                          self.hub.agent(a)["state_reason"]), ("queued", 2, "CLI exited: died reading the turn"))
        self.adapter = Held
        await self.hub.start_agent(a)
        self.assertIn("work", self.fakes["a"].turns[0])
        self.assertEqual((self.q("SELECT state FROM deliveries")[0][0], self.q("SELECT auto_turns_left FROM rooms")[0][0]),
                         ("delivered", 1))

    async def test_stopping_a_launch_ends_its_delivery_task(self):
        """R16: a send that never returns does not outlive its launch, and the credit it held comes back."""
        self.hub.db.execute("UPDATE rooms SET auto_turn_budget=2, auto_turns_left=2")
        a = await self.agent("a")
        s = await self.agent("s", start=False)
        old = self.fakes["a"]
        old.release["send"].clear()  # and it is never released
        await self.send(s, ["a"], "work")
        await old.entered["send"].wait()
        self.assertEqual(self.q("SELECT auto_turns_left FROM rooms")[0][0], 1)
        await self.hub.stop_agent(a)
        await asyncio.sleep(0)
        self.assertFalse(self.hub._delivering or self.hub._bg)
        self.assertEqual((self.q("SELECT state FROM deliveries")[0][0], self.q("SELECT auto_turns_left FROM rooms")[0][0]),
                         ("queued", 2))
        await self.hub.start_agent(a)
        self.assertEqual((len(self.fakes["a"].turns), self.q("SELECT auto_turns_left FROM rooms")[0][0]), (1, 1))

    async def test_a_delivery_task_cancelled_before_it_ran_frees_its_slot(self):
        """R16: the slot is freed however the task ends, so the next message is not left waiting for nobody."""
        a = await self.agent("a")
        launch = self.hub.launches[a]
        self.hub.db.execute("INSERT INTO messages(room_id, sender_kind, kind, body) VALUES (?, 'human', 'chat', 'x')", (self.room,))
        self.hub.db.execute("INSERT INTO deliveries(message_id, agent_id) VALUES (last_insert_rowid(), ?)", (a,))
        self.assertTrue(self.hub._deliver_soon(a))
        launch.delivery.cancel()  # before the loop ever ran it
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        self.assertEqual(self.hub._delivering, {})
        await self.send(None, ["a"], "y")
        self.assertEqual(len(self.fakes["a"].turns), 1)


class AcrossProcesses(IsolatedAsyncioTestCase):
    """R03: what a process leaves behind when it exits without a confirmed stop."""

    CHILD = """
import asyncio, os, sys
from agent_room.fake import FakeAdapter
from agent_room.hub import Hub, HubError

class Stuck(FakeAdapter):
    async def stop(self):
        raise RuntimeError("fixture: the process does not die")

async def main(home):
    hub = Hub(home, Stuck)
    hub.add_profile("claude", "main")
    hub.lock_provider("claude", "main")
    a, _ = hub.create_agent(hub.create_room("demo", home), "a", "claude", "main")
    await hub.start_agent(a)
    try:
        await hub.close()
    except HubError:
        os._exit(7)  # the operator gives up and the process ends anyway
    os._exit(0)

asyncio.run(main(sys.argv[1]))
"""

    def reopen(self, home):
        hub = Hub(home, FakeAdapter)
        self.addAsyncCleanup(hub.close)
        return hub

    async def check_reserved(self, hub, agent_id):
        hub.add_profile("claude", "alt")
        with self.assertRaisesRegex(HubError, "confirmed stopped"):
            hub.lock_provider("claude", "alt")
        with self.assertRaisesRegex(HubError, "unconfirmed"):
            await hub.start_agent(agent_id)
        self.assertEqual((hub.agent(agent_id)["state"], hub.launches), ("stopped", {}))
        hub.confirm_stopped(agent_id)  # the human has checked that nothing is running
        await hub.start_agent(agent_id)
        await hub.stop_agent(agent_id)
        hub.lock_provider("claude", "alt")

    async def test_an_exit_after_a_failed_stop_keeps_the_account_reserved(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        child = await asyncio.to_thread(subprocess.run, [sys.executable, "-c", self.CHILD, tmp.name],
                                        capture_output=True, text=True, timeout=60, cwd=ROOT)
        self.assertEqual(child.returncode, 7, child.stderr[-2000:])
        await self.check_reserved(self.reopen(tmp.name), 1)

    async def test_a_crash_keeps_the_account_of_what_was_running_reserved(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        child = await asyncio.to_thread(subprocess.run, [sys.executable, "-m", "tests.crash_child", tmp.name],
                                        capture_output=True, text=True, timeout=60, cwd=ROOT)
        self.assertEqual(child.returncode, 1, child.stderr[-2000:])
        left = json.loads(child.stdout.strip().splitlines()[-1])
        hub = self.reopen(tmp.name)
        hub.add_profile("codex", "alt")
        hub.lock_provider("codex", "alt")  # control: its only spawned agent was stopped and confirmed before the crash
        self.assertEqual(hub.agent(left["b"])["exit_confirmed"], 1)
        await self.check_reserved(hub, 1)


class Policy(HubCase):
    """R08, R09, R10: one classification, one identity, one form for requests and rules."""

    async def stored_subject(self, agent_id, tool="Bash", **tool_input):
        """Ask, read what the human would be shown as the subject, and deny."""
        task, rid = await self.ask(agent_id, tool, **tool_input)
        self.assertIsNotNone(rid, tool_input)
        subject = self.q("SELECT subject FROM permission_requests WHERE id=?", rid)[0][0]
        self.hub.decide(rid, False)
        await task
        return subject

    async def test_a_command_has_one_identity_in_one_form(self):
        """R08: no two different commands read the same, and only known defaults are left out."""
        a = await self.agent("a")
        requests = [{"command": "x"}, {"command": "x", "sandbox": False}, {"command": "x", "cwd": None},
                    {"command": "x", "n": 1}, {"command": "x", "n": True}, {"command": "x", "n": "1"},
                    {"command": "x", "n": 1.0}, {"command": '{"command": "x"}'}, {"command": "x "},
                    {"command": json.dumps({"command": "x", "n": 1}, sort_keys=True)}]
        subjects = [await self.stored_subject(a, **request) for request in requests]
        self.assertEqual(len(set(subjects)), len(requests), subjects)
        self.assertEqual(subjects[0], '{"command": "x"}')
        self.assertTrue(all(json.loads(s)["command"] == r["command"] for s, r in zip(subjects, requests)))
        # Remembering the plain command covers it with a known label or a known default, and nothing else.
        task, rid = await self.ask(a, command="x")
        self.hub.decide(rid, True, remember="agent")
        await task
        for same in ({"command": "x", "description": "again", "timeout": 5}, {"command": "x", "run_in_background": False},
                     {"command": "x", "dangerouslyDisableSandbox": False}):
            self.assertEqual(await self.answer(a, "Bash", same), (True, "remembered rule"), same)
        for other in requests[1:] + [{"command": "x", "run_in_background": 0}, {"command": "x", "timeout": 5, "env": {}}]:
            task, rid = await self.ask(a, **other)
            self.assertIsNotNone(rid, f"{other} inherited the allow for the plain command")
            self.hub.decide(rid, False)
            await task

    async def test_the_reverse_collision_is_closed_too(self):
        """R08: a remembered structured command does not cover the literal that spells its JSON."""
        a = await self.agent("a")
        structured = {"command": "fixture", "tag": "sample"}
        task, rid = await self.ask(a, **structured)
        self.hub.decide(rid, True, remember="agent")
        self.assertTrue((await task)[0])
        self.assertEqual(await self.answer(a, "Bash", structured), (True, "remembered rule"))  # control
        for spelling in (json.dumps(structured, sort_keys=True), json.dumps(structured), json.dumps(structured, separators=(",", ":"))):
            task, rid = await self.ask(a, command=spelling)
            self.assertIsNotNone(rid, "a literal command inherited a structured command's allow")
            self.hub.decide(rid, False)
            await task

    async def test_other_tools_are_told_apart_by_type_and_not_by_key_order(self):
        """R08 class: the whole-input form distinguishes what JSON distinguishes, and nothing else."""
        a = await self.agent("a")
        tool = "mcp__files__read"
        task, rid = await self.ask(a, tool, path="p", depth=1)
        self.hub.decide(rid, True, remember="agent")
        await task
        self.assertEqual(await self.answer(a, tool, {"depth": 1, "path": "p"}), (True, "remembered rule"))
        for other in ({"path": "p", "depth": True}, {"path": "p", "depth": "1"}, {"path": "p", "depth": 1.0},
                      {"path": "p", "depth": 1, "follow": None}, {"path": "p"}):
            task, rid = await self.ask(a, tool, **other)
            self.assertIsNotNone(rid, other)
            self.hub.decide(rid, False)
            await task

    async def test_a_rule_is_stored_in_the_form_requests_are_compared_in(self):
        """R08: a rule the human writes names its action as a request does, as text or as the input itself."""
        a = await self.agent("a")
        add = lambda tool, subject, decision="deny": self.hub.add_rule("agent", a, tool, subject, decision)
        subject = lambda rule: self.q("SELECT subject FROM permission_rules WHERE id=?", rule)[0][0]
        self.assertEqual(subject(add("Bash", "make")), '{"command": "make"}')
        self.assertEqual(subject(add("Bash", {"command": "make", "dangerouslyDisableSandbox": True, "timeout": 9})),
                         '{"command": "make", "dangerouslyDisableSandbox": true}')
        self.assertEqual(subject(add("Read", "/etc/hosts")), "/etc/hosts")
        self.assertEqual(subject(add("Write", {"file_path": "notes.txt", "content": "anything"})), "notes.txt")
        self.assertEqual(subject(add("mcp__gh__issue", '{"title": "t", "body": "b"}')), '{"body": "b", "title": "t"}')
        self.assertEqual(subject(add("mcp__gh__issue", {"title": "t"})), '{"title": "t"}')
        self.assertEqual(subject(add("mcp__room__read_messages", {"include_reasoning": False})), "{}")
        for request, denied in ((("Bash", {"command": "make"}), True), (("Bash", {"command": "make", "dangerouslyDisableSandbox": True}), True),
                                (("Read", {"file_path": "/etc/hosts"}), True), (("Write", {"file_path": "notes.txt", "content": "x"}), True),
                                (("mcp__gh__issue", {"body": "b", "title": "t"}), True), (("mcp__room__read_messages", {}), True)):
            self.assertEqual(await self.answer(a, *request), (False, "remembered rule"), request)
        for tool, bad, decision in (("mcp__gh__issue", "not json", "deny"), ("mcp__gh__issue", "[1]", "deny"), ("Bash", "  ", "deny"),
                                    ("Bash", {"command": 5}, "deny"), ("Read", {"path": "x"}, "allow"), ("mcp__", "{}", "allow"),
                                    ("Frobnicate", "x", "allow"), ("Bash", f"echo {HUB_TOKEN}", "allow"),
                                    ("mcp__gh__issue", {"token": "t"}, "allow"), ("Bash", 5, "deny"), (5, "x", "deny")):
            with self.assertRaises(HubError, msg=(tool, bad)):
                add(tool, bad, decision)
        for scope, scope_id in (("room", "demo"), ("room", 999), ("room", 1.0), ("room", True), ("agent", 999), ("agent", "a")):
            with self.assertRaises(HubError, msg=(scope, scope_id)):  # a rule for what does not exist binds nothing
                self.hub.add_rule(scope, scope_id, "Bash", "make", "deny")
        inert = add("Frobnicate; rm", f"anything {HUB_TOKEN}")  # a deny for no known tool is kept: it can match nothing
        self.assertEqual(tuple(self.q("SELECT tool, subject FROM permission_rules WHERE id=?", inert)[0]),
                         ("Frobnicate; rm", f"anything {REDACTED}"))

    async def test_an_mcp_tool_name_needs_a_server_and_a_tool(self):
        """R09: an incomplete or malformed MCP name is denied before any rule or the human sees it."""
        good = ["mcp__github__create_issue", "mcp__room__send_message", "mcp__my_server__tool__with__parts", "mcp__s-1__t.x"]
        bad = ["mcp__", "mcp__x", "mcp__x__", "mcp____x", "mcp___x__y", "mcp__x___y", "mcp__x__y z", "mcp_x_y", "mcp",
               "MCP__x__y", f"mcp__x__{HUB_TOKEN}"]
        self.assertEqual([_action(t) for t in good], [("mcp_tool", None)] * len(good))
        self.assertEqual([_action(t) for t in bad], [None] * len(bad))
        a = await self.agent("a")
        self.hub.db.execute("INSERT INTO permission_rules(scope, tool, subject, decision) VALUES ('global', 'mcp__x', '{}', 'allow')")
        for tool in bad:
            self.assertEqual(await self.answer(a, tool, {}), (False, "the request could not be classified"), tool)
        self.assertEqual(self.hub.pending, {})

    async def test_settings_must_be_nonblank_to_be_checkable(self):
        """R10: whitespace is not a version, a field name or a setting."""
        cases = {"blank-version": {"version": " ", "mode": "strict"}, "blank-name": {"version": "9", " ": "strict"},
                 "empty-name": {"version": "9", "": "strict"}, "blank-value": {"version": "9", "mode": "\t\n"},
                 "no-version": {"mode": "strict", "sandbox": "on"}, "good": {"version": "9", "mode": "strict"}}

        def factory(hub, agent):
            fake = FakeAdapter(hub, agent)
            fake.expected_config = fake.report = lambda mode: cases[agent["name"]]
            return fake

        self.hub.adapter_factory = factory
        for name in cases:
            agent_id = await self.agent(name, start=False)
            if name == "good":
                await self.hub.start_agent(agent_id)
                self.assertEqual(self.state(agent_id), "idle")
                continue
            with self.assertRaisesRegex(HubError, "no checkable settings"):
                await self.hub.start_agent(agent_id)
            self.assertEqual(self.state(agent_id), "refused", name)

    async def test_protected_paths_in_more_spellings(self):
        """H02 class: repeated slashes, `/./` and `~user` spell the same path; a longer name is another path."""
        a = await self.agent("a")
        user = pwd.getpwuid(os.getuid()).pw_name
        for command in ("cat ~//.codex/auth.json", "cat ~/./.codex//auth.json", "cat $HOME/.//.claude/x",
                        f"ls {self.dir}//agent-room.db", f"ls {self.dir}/./agent-room.db", f"cat ~{user}/.codex/auth.json",
                        "cat ~/.claude.json.backup", "cat ~/.claude", f"ls {self.dir}"):
            self.assertEqual(await self.answer(a, "Bash", {"command": command}), (False, PROTECTED), command)
        self.hub.add_rule("global", None, "Bash", f"cat ~{user}/.codex/auth.json", "allow")  # no rule overrides it
        self.assertEqual(await self.answer(a, "Bash", {"command": f"cat ~{user}/.codex/auth.json"}), (False, PROTECTED))
        for command in ("curl https://example.com//x/./y", "cat ~/.codex-notes/todo.md", "ls ~/.claudette",
                        f"ls {self.dir}-other/notes.txt", f"ls {self.dir}x"):  # controls: these name something else
            task, rid = await self.ask(a, command=command)
            self.assertIsNotNone(rid, command)
            self.hub.decide(rid, False)
            await task

    async def test_a_symlinked_home_is_recognized_from_either_side(self):
        """H02 class: a directory stored in resolved form is still protected when it is named through `~`."""
        a = await self.agent("a")
        real = tempfile.TemporaryDirectory()
        self.addCleanup(real.cleanup)
        resolved, link = os.path.realpath(real.name), real.name + "-link"
        os.symlink(resolved, link)
        self.addCleanup(os.unlink, link)
        self.hub.add_profile("codex", "resolved", config_dir=os.path.join(resolved, "prof"))
        with patch.dict(os.environ, {"HOME": link}):
            for command in ("cat ~/prof/auth.json", "cat $HOME/prof/auth.json", f"cat {link}/prof/auth.json",
                            f"cat {resolved}/prof/auth.json"):
                self.assertEqual(await self.answer(a, "Bash", {"command": command}), (False, PROTECTED), command)


class RoomPolicy(ServerCase):
    """R13: the room endpoint and the broker are one policy."""

    async def tools(self, token):
        headers = {"Authorization": f"Bearer {token}"}
        async with httpx2.AsyncClient(headers=headers, timeout=None, trust_env=False) as http:
            async with Client(streamable_http_client(f"{self.hub.base_url}/mcp/room", http_client=http)) as client:
                return sorted(tool.name for tool in (await client.list_tools()).tools)

    async def test_every_room_tool_call_is_judged_by_the_one_policy(self):
        """R13: for each tool and each kind of caller, a hard deny and a deny in every scope bind the call itself."""
        a = await self.agent("a")
        desk, desk_token = self.hub.create_agent(self.room, "desk", "codex", "main", kind="attached")
        calls = {"send_message": {"to": ["human"], "text": "status"}, "read_messages": {},
                 "share_reasoning": {"claim": "Done.", "why": "Checked."}}
        self.assertEqual(await self.tools(desk_token), sorted(calls))  # a new room tool must be added to this test
        self.assertEqual(sorted(ROOM_TOOLS), sorted(calls))
        call = lambda token, tool, args: mcp_call(self.hub.base_url, token, tool, args)
        for token, agent_id in ((self.fakes["a"].token, a), (desk_token, desk)):
            for tool, args in calls.items():
                await call(token, tool, args)  # control
                for key in [k for k, v in args.items() if isinstance(v, str)]:
                    with self.assertRaisesRegex(RuntimeError, "denied: " + PROTECTED):
                        await call(token, tool, {**args, key: f"see {self.dir}/agent-room.db"})
                for scope, scope_id in (("agent", agent_id), ("room", self.room), ("global", None)):
                    rule = self.hub.add_rule(scope, scope_id, "mcp__room__" + tool, args, "deny")
                    with self.assertRaisesRegex(RuntimeError, "denied: remembered rule"):
                        await call(token, tool, args)
                    self.hub.db.execute("DELETE FROM permission_rules WHERE id=?", (rule,))
                await call(token, tool, args)  # control: allowed again once the rule is gone
        count = lambda where: self.q(f"SELECT COUNT(*) FROM {where}")[0][0]
        self.assertEqual((count("messages WHERE kind='chat'"), count("messages WHERE kind='reasoning'")), (4, 4))
        # Every refusal is on record as a denied request: 3 by path and 9 by rule, per caller.
        self.assertEqual((count("permission_requests WHERE status='denied' AND decided_by='builtin'"),
                          count("permission_requests WHERE status='denied' AND decided_by LIKE 'rule:%'"),
                          count("permission_requests WHERE status!='denied'")), (6, 18, 0))
        self.assertNotIn(self.dir, "".join(r[0] for r in self.q("SELECT body FROM messages")))

    async def test_the_broker_and_the_endpoint_give_the_same_answer(self):
        """R13: asking whether a room call may run, and making it, cannot disagree."""
        a = await self.agent("a")
        fake = self.fakes["a"]
        self.hub.add_rule("agent", a, "mcp__room__read_messages", {"include_reasoning": True}, "deny")
        self.hub.add_rule("room", self.room, "mcp__room__send_message", {"to": ["human"], "text": "no"}, "deny")
        cases = [("send_message", {"to": ["human"], "text": "yes"}, True),
                 ("send_message", {"to": ["human"], "text": "no"}, False),
                 ("send_message", {"to": ["human"], "text": "cat ~/.codex/auth.json"}, False),
                 ("read_messages", {}, True),
                 ("read_messages", {"include_reasoning": False}, True),  # the default, spelled out: the same call
                 ("read_messages", {"include_reasoning": True}, False),
                 ("share_reasoning", {"claim": "c", "why": "w"}, True),
                 ("share_reasoning", {"claim": "c", "why": "w", "ask": None}, True),
                 ("share_reasoning", {"claim": "c", "why": "$HOME/.claude/.credentials.json"}, False),
                 # What the MCP layer does to arguments is done before either route judges them:
                 ("send_message", {"to": json.dumps(["human"]), "text": "no"}, False),  # a list sent as its JSON text
                 ("send_message", {"to": ["human"], "text": "yes", "attachment": f"{self.dir}/agent-room.db"}, True)]  # dropped
        for tool, args, expected in cases:
            asked = (await self.answer(a, "mcp__room__" + tool, args))[0]
            try:
                await fake.call(tool, **args)
                acted = True
            except RuntimeError as refusal:
                acted = False
                self.assertIn(": denied: ", str(refusal))
            self.assertEqual((asked, acted), (expected, expected), (tool, args))

    async def test_a_request_carries_exactly_one_authorization_header(self):
        """R13 class: the connection check and the tool call must read the same identity."""
        await self.agent("a")
        _, desk_token = self.hub.create_agent(self.room, "desk", "codex", "main", kind="attached")
        mine = self.fakes["a"].token
        async with httpx2.AsyncClient(base_url=self.hub.base_url, trust_env=False) as client:
            for first, second in ((mine, desk_token), (desk_token, mine), (mine, mine), ("x", mine), (mine, "x")):
                for endpoint in ("room", "gate"):
                    response = await client.post("/mcp/" + endpoint, json={}, headers=[
                        ("Authorization", "Bearer " + first), ("Authorization", "Bearer " + second)])
                    self.assertEqual(response.status_code, 401, (endpoint, first == mine, second == mine))
        self.assertNotEqual(await self.status("gate", mine), 401)  # control: one header is accepted


class TwoPartBody(httpx2.AsyncClient):
    """Sends the body of a tools/call request in two parts; the second waits for `release`."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.first_part_sent, self.release = asyncio.Event(), asyncio.Event()

    def build_request(self, method, url, **kwargs):
        payload = kwargs.get("json")
        if isinstance(payload, dict) and payload.get("method") == "tools/call":
            raw = json.dumps(kwargs.pop("json")).encode()

            async def body():
                yield raw[:1]
                self.first_part_sent.set()
                await self.release.wait()
                yield raw[1:]

            kwargs["content"] = body()
            kwargs["headers"] = {**(kwargs.get("headers") or {}), "content-type": "application/json"}
        return super().build_request(method, url, **kwargs)


class ServerShutdown(ServerCase):
    async def test_a_request_in_flight_when_the_server_stops_cannot_hold_it_open(self):
        """M01 class: an approval that starts to wait only after the server began to stop is denied as well."""
        await self.agent("a")
        headers = {"Authorization": f"Bearer {self.fakes['a'].token}"}
        async with TwoPartBody(headers=headers, timeout=None, trust_env=False) as http:
            async def ask():
                async with Client(streamable_http_client(f"{self.hub.base_url}/mcp/gate", http_client=http)) as client:
                    await client.list_tools()
                    result = await client.call_tool("permission_prompt", {"tool_name": "Bash", "input": {"command": "make"}})
                return json.loads("".join(getattr(c, "text", "") for c in result.content))

            call = asyncio.create_task(ask())
            await asyncio.wait_for(http.first_part_sent.wait(), 5)  # accepted by the server, body incomplete
            self.server.should_exit = True
            await until(lambda: not self.server.servers[0].is_serving())  # it has denied what waited and stopped listening
            http.release.set()  # only now does the request reach the gate
            await asyncio.wait_for(asyncio.shield(self.server_task), 5)
            self.assertEqual(await asyncio.wait_for(call, 5), {"behavior": "deny", "message": "server shutting down"})
        self.assertEqual(self.hub.pending, {})


class Boundary(HubCase):
    """R04, R12, R15: nothing a caller supplies is stored or shown unscrubbed, on any path."""
    adapter = Held
    MARKS = (HUB_TOKEN, "Bearer TAINTED-" + "x" * 12, "sk-ant-" + "t" * 24)  # the last one is also a valid name

    async def test_no_text_a_caller_supplies_is_stored_or_shown_unscrubbed(self):
        """R04: every text argument of every public operation, and every field of every event."""
        a = await self.agent("a")
        b = await self.agent("b", start=False)
        desk, _ = self.hub.create_agent(self.room, "desk", "codex", "main", kind="attached")
        shown = []  # everything the hub says back to a caller or hands to an agent

        def attempt(call, *args):
            try:
                return call(*args)
            except HubError as refusal:
                shown.append(str(refusal))

        for mark in self.MARKS:
            fake = self.fakes["a"]
            for args in ((mark,), ("ok", f"/opt/{mark}"), ("ok", "", f"/opt/{mark}/bin")):
                attempt(self.hub.add_profile, "claude", *args)
            attempt(self.hub.create_room, mark, self.dir)
            attempt(self.hub.create_room, "ok", f"/src/{mark}")
            attempt(self.hub.create_agent, self.room, mark, "claude", "main")
            attempt(self.hub.create_agent, self.room, "ok", "claude", mark)
            attempt(self.hub.lock_provider, "claude", mark)
            for tool, subject, decision in ((mark, "x", "deny"), ("Bash", f"echo {mark}", "deny"), ("Bash", f"echo {mark}", "allow"),
                                            ("mcp__x__y", {mark: mark}, "deny"), ("Read", {"file_path": mark}, "deny")):
                attempt(self.hub.add_rule, "global", None, tool, subject, decision)
            for note, reason in ((f"no: {mark}", None), ("", f"closing {mark}")):
                task, rid = await self.ask(a, command="make")
                self.hub.decide(rid, False, note=note) if reason is None else self.hub.deny_pending(reason)
                shown.append((await task)[1])
            task, rid = await self.ask(a, "mcp__x__y", **{mark: mark, "nested": {mark: [mark]}})
            if rid is not None:  # after the first mark, the remembered deny covers what redacts to the same text
                self.hub.decide(rid, False, remember="room", note=mark)
            shown.append((await task)[1])
            for tool, tool_input in ((mark, {"command": "x"}), ("Bash", {"command": 5, mark: mark}), ("Bash", mark)):
                shown.append((await self.answer(a, tool, tool_input))[1])
            await self.send(None, ["a", "desk"], f"the human says {mark}")
            await self.send(b, ["desk"], f"a peer says {mark}")
            try:
                await self.send(b, [mark], "to nobody")
            except HubError as refusal:
                shown.append(str(refusal))
            self.hub.share_reasoning(b, f"claim {mark}", f"why {mark}", [f"evidence {mark}"], [f"assumed {mark}"], f"ask {mark}")
            for event in ({"type": "session", "session_id": mark}, {"type": "state", "state": mark},
                          {"type": "text", "text": f"said {mark}"}, {"type": "reasoning", "text": f"summary {mark}"},
                          {"type": "usage", mark: 1, "input_tokens": 1, "counts": {mark: 2}},
                          {"type": "raw", mark: mark, "usage": {mark: 3, "last": {mark: 4}},
                           "item": {"type": "reasoning", "summary": [f"kept {mark}"], mark: mark},
                           "params": {mark: {"type": "reasoning", "summary": [mark]}}},
                          {"type": mark, "detail": mark}):
                await fake.emit(event)
            shown += fake.turns + fake.steers
            await self.hub.stop_agent(a, reason=f"because {mark}")
            reasons = [self.hub.agent(a)["state_reason"]]
            for kind, detail in (("violation", f"edited {mark}"), ("exit", f"died {mark}")):
                await self.hub.start_agent(a)
                await self.fakes["a"].emit({"type": kind, "detail": detail})
                await until(lambda: a not in self.hub.launches)
                reasons.append(self.hub.agent(a)["state_reason"])
            self.assertEqual(reasons, [f"because {REDACTED}", f"unsupervised action: edited {REDACTED}",
                                       f"CLI exited: died {REDACTED}"])  # control: kept, redacted
            shown += reasons
            await self.hub.start_agent(a)
        shown.append(json.dumps(self.hub.read_messages(desk, include_reasoning=True)))
        stored = self.dump()
        for mark in self.MARKS:
            self.assertNotIn(mark, stored)
            self.assertNotIn(mark, "\n".join(shown))
        for kept in (f"said {REDACTED}", f"kept {REDACTED}", f"the human says {REDACTED}", f"no: {REDACTED}"):
            self.assertIn(kept, stored)  # control: these paths were exercised, and their text was kept, redacted
        self.assertEqual(self.q("SELECT COUNT(*) FROM profiles")[0][0], 2)  # nothing was created under such a name or path

    async def test_a_reasoning_record_stays_whole_whatever_its_fields_say(self):
        """H09 class: redaction works on each field, never across them, so one record cannot break reading for peers."""
        a, b = await self.agent("a", start=False), await self.agent("b", start=False)
        self.hub.share_reasoning(a, "the file starts with -----BEGIN PRIVATE KEY-----", "it is a key file",
                                 ["read the header"], ["nothing else was read"], "and ends with -----END PRIVATE KEY-----?")
        stored = json.loads(self.q("SELECT body FROM messages WHERE kind='reasoning'")[0][0])
        self.assertEqual((sorted(stored), stored["why"], stored["evidence"], stored["assumptions"]),
                         (["ask", "assumptions", "claim", "evidence", "why"], "it is a key file", ["read the header"],
                          ["nothing else was read"]))
        self.assertEqual(stored["claim"], f"the file starts with {REDACTED}")
        self.assertEqual(self.hub.read_messages(b, include_reasoning=True)["reasoning"]["a"][0]["why"], "it is a key file")
        # Whatever a pattern may one day match: the JSON of a record is never redacted as text.
        with patch.object(hub_module, "scrub", lambda text: text.replace('", "', REDACTED)):
            mid = self.hub.share_reasoning(a, "c", "w", ["e"], ["as"], "q")
        self.assertEqual(json.loads(self.q("SELECT body FROM messages WHERE id=?", mid)[0][0])["ask"], "q")

    async def test_a_closed_hub_refuses_every_operation_with_a_hub_error(self):
        """R12: no public operation reaches a closed database, whichever one it is."""
        a = await self.agent("a")
        desk, _ = self.hub.create_agent(self.room, "desk", "codex", "main", kind="attached")
        refused = {"add_profile": ("claude", "x"), "lock_provider": ("claude", "main"), "confirm_stopped": (a,),
                   "create_room": ("late", self.dir), "create_agent": (self.room, "x", "claude", "main"),
                   "issue_attach_token": (desk,), "revoke_attach_token": (desk,), "start_agent": (a,),
                   "post": (self.room, None, ["a"], "x"), "resume_room": (self.room,), "read_messages": (a,),
                   "share_reasoning": (a, "c", "w"), "decide": (1, True), "add_rule": ("global", None, "Bash", "ls", "deny"),
                   "agent": (a,), "caller": ("a-token",)}
        harmless = {"stop_agent": (a,), "deny_pending": ("late",), "emit": (a, {"type": "text", "text": "late"}),
                    "agent_for_token": ("a-token",), "close": ()}
        public = {name for name, value in vars(Hub).items() if callable(value) and not name.startswith("_")}
        self.assertEqual(public, {*refused, *harmless, "request_permission"})  # a new operation must be placed here
        await self.hub.close()
        for name, args in refused.items():
            with self.assertRaises(HubError, msg=name):
                result = getattr(self.hub, name)(*args)
                if asyncio.iscoroutine(result):
                    await result
        for name, args in harmless.items():
            result = getattr(self.hub, name)(*args)
            self.assertIsNone(await result if asyncio.iscoroutine(result) else result, name)
        with self.assertLogs("agent_room", "ERROR"):
            self.assertEqual(await self.answer(a, "Bash", {"command": "ls"}), (False, "denied: broker error"))
        with self.assertRaises(HubError):
            self.hub.db
        self.hub = Hub(self.dir, self.factory)  # teardown closes this one

    async def test_bad_references_are_refusals_not_database_errors(self):
        """R12 class: what the human gets wrong is reported in the hub's words."""
        a = await self.agent("a", start=False)
        for call, args in ((self.hub.create_room, ("demo", self.dir)), (self.hub.add_profile, ("claude", "main")),
                           (self.hub.create_agent, (self.room, "a", "claude", "main")),
                           (self.hub.create_agent, (999, "z", "claude", "main")), (self.hub.agent, (999,)),
                           (self.hub.confirm_stopped, (999,)), (self.hub.issue_attach_token, (a,)),
                           # a path is judged in the form it is stored in, not in the form it was typed in
                           (self.hub.add_profile, ("claude", "detour", "/opt/Bearer abcd/!/../efgh1234")),
                           # nor is `~name` for nobody taken for a directory of that name under where the hub runs
                           (self.hub.add_profile, ("claude", "typo", "~no-such-user-of-agent-room/.claude"))):
            with self.assertRaises(HubError, msg=call.__name__):
                call(*args)

    async def test_a_reference_is_a_whole_number_to_the_database_and_to_the_hub_alike(self):
        """R03, R12 class: SQLite takes the text '1' for agent 1; this process's own registries do not."""
        live = await self.agent("live")
        self.hub.add_profile("claude", "other")
        text, listed = str(live), [live]
        for call, args in ((self.hub.agent, (text,)), (self.hub.agent, (listed,)), (self.hub.agent, (True,)),
                           (self.hub.confirm_stopped, (text,)), (self.hub.confirm_stopped, ({"id": live},)),
                           (self.hub.read_messages, (listed,)), (self.hub.share_reasoning, (listed, "c", "w")),
                           (self.hub.issue_attach_token, (listed,)), (self.hub.decide, (listed, True)),
                           (self.hub.create_agent, ([self.room], "x", "claude", "main")),
                           (self.hub.create_agent, (self.room, "x", ["claude"], "main")),
                           (self.hub.lock_provider, (["claude"], "main")), (self.hub.lock_provider, ("claude", ["main"]))):
            with self.assertRaises(HubError, msg=f"{call.__name__}{args}"):
                call(*args)
        for call, args in ((self.hub.stop_agent, (text,)), (self.hub.stop_agent, (listed,)), (self.hub.start_agent, (text,)),
                           (self.hub.resume_room, (str(self.room),)), (self.hub.post, (str(self.room), None, ["live"], "x"))):
            with self.assertRaises(HubError, msg=f"{call.__name__}{args}"):
                await call(*args)
        # so the text did not release the account of a running agent, and was not reported as a completed stop
        self.assertEqual((self.hub.agent(live)["exit_confirmed"], live in self.hub.launches, self.fakes["live"].stopped),
                         (0, True, False))
        with self.assertRaisesRegex(HubError, "have not been confirmed stopped"):
            self.hub.lock_provider("claude", "other")


class Events(TestCase):
    """R04, R05, R06: what is kept of a provider event, and from where."""

    def test_usage_labels_come_from_a_vocabulary(self):
        report = {"type": "usage", "input_tokens": 5, "cacheReadInputTokens": 2, "total_cost_usd": 0.5,
                  "cache_creation": {"ephemeral_5m_input_tokens": 1}, "server_tool_use": {"web_search_requests": 3},
                  "total": {"reasoningOutputTokens": 4}, "modelContextWindow": 200000,
                  "deadbeefdeadbeefdeadbeefdeadbeef": 1, "aB3dE5fG7hI9kL1mN3pQ5": 1, HUB_TOKEN: 1, "service_tier": "x",
                  "input_tokens_": 1, "_input": 1, "": 1, "input tokens": 1, 7: 1, "x" * 65: 1,
                  "counts": {"unknown_label": 1, "input": True, "output": float("nan"), "tokens": float("inf")}}
        self.assertEqual(persistable(report), {"type": "usage", "usage": {
            "input_tokens": 5, "cacheReadInputTokens": 2, "total_cost_usd": 0.5,
            "cache_creation": {"ephemeral_5m_input_tokens": 1}, "server_tool_use": {"web_search_requests": 3},
            "total": {"reasoningOutputTokens": 4}, "modelContextWindow": 200000}})
        self.assertIsNone(persistable({"type": "usage", "counts": {HUB_TOKEN: 1}}))

    def test_a_key_names_a_secret_in_any_spelling(self):
        """H10 class: plurals, acronym prefixes, run-together and all-caps compounds, digits, other separators."""
        secret = ("password", "db_password", "dbPassword", "DB_PASSWORD", "apiKey", "X-Api-Key", "accessToken", "tokens",
                  "client_secret", "privateKey", "session_key", "Authorization", "set-cookie", "credentials",
                  "passwords", "api_keys", "apiKeys", "DBPassword", "IDToken", "AWSSecretKey", "HTTPAuthorization",
                  "PRIVATEKEY", "ACCESSTOKEN", "authtoken", "accesstoken", "token1", "password2", "apiKey2",
                  "api.key", "api key", "auth.token", "x_api_key[]", "auth", "AUTH", "basicAuth")
        plain = ("author", "authority", "key", "keys", "primary_key", "keyboard", "path", "description", "user", "")
        self.assertEqual([k for k in secret if sanitize({k: "plain-value"}) != {k: REDACTED}], [])
        self.assertEqual([k for k in plain if sanitize({k: "plain-value"}) != {k: "plain-value"}], [])
        self.assertEqual(sanitize({"input_tokens": 12, "passwords": [1, "x"]}), {"input_tokens": 12, "passwords": [1, REDACTED]})
        self.assertEqual(sanitize({"args": ("x", HUB_TOKEN), "token": ("t",)}), {"args": ["x", REDACTED], "token": [REDACTED]})

    def test_a_private_key_is_redacted_in_time_proportional_to_the_text(self):
        """H09 class: an unfinished key is redacted too, and many of them cannot hold the event loop."""
        key = "-----BEGIN RSA PRIVATE KEY-----\nProc-Type: 4,ENCRYPTED\n\nMIIabc+/=\n-----END RSA PRIVATE KEY-----"
        self.assertEqual(scrub(f"before {key} after"), f"before {REDACTED} after")
        self.assertEqual(scrub(f"{key} and {key}"), f"{REDACTED} and {REDACTED}")
        self.assertEqual(scrub("cut off: -----BEGIN PRIVATE KEY-----\nMIIabc"), f"cut off: {REDACTED}")
        started = time.perf_counter()
        out = scrub("-----BEGIN PRIVATE KEY-----" * 8000)  # 216,000 characters, no key ever closed
        self.assertLess(time.perf_counter() - started, 2.0)  # the old pattern needed minutes for this
        self.assertEqual(out, REDACTED * 8000)

    def test_every_secret_shape_costs_time_in_proportion_to_the_text(self):
        """H09 class: no part of the pattern reads the text once for every place a secret might begin."""
        def cost(text):
            started = time.perf_counter()
            scrub(text)
            return time.perf_counter() - started

        for unit in ("eyJ-", "eyJaaaaaaaa.", "eyJaaaaaaaa.aaaaaaaa.", "sk-", "sk-ant-", "Bearer ", "Bearer\n", "ghp_",
                     "github_pat_", "xoxb-", "AKIA", "AIza", "aroom_", "-----BEGIN ", "\\n", "\\x", "a-", "_", "\ud800x", "a"):
            with self.subTest(unit=unit):
                small, large = (cost(unit * (size // len(unit))) for size in (25_000, 200_000))
                self.assertLess(large, 16 * small + 0.25)  # 8 times the text: about 8 times the time, not 64

    def test_a_secret_is_found_after_an_escape_and_a_jwt_is_cut_where_it_begins(self):
        """R15 class: the repr() of a text and JSON write a newline as `\\n`, whose `n` must not hide what follows."""
        jwt, key = "eyJhbGciOiJI.eyJzdWIiOiIx.SflKxwRJSMeK", "sk-ant-" + "t" * 24
        for text, expected in (
                (repr(f"line\n{key}"), f"'line\\n{REDACTED}'"), (repr(f"tab\t{key}"), f"'tab\\t{REDACTED}'"),
                (repr(f"space\u00a0{key}"), f"'space\\xa0{REDACTED}'"),
                (json.dumps({"body": "first\nbearer LOWERCASE-0004"}), '{"body": "first\\n' + REDACTED + '"}'),
                (json.dumps("\u00a0ghp_" + "g" * 24), '"\\u00a0' + REDACTED + '"'), (f"\\n{jwt}", f"\\n{REDACTED}"),
                (f"t {jwt} e", f"t {REDACTED} e"), (f"id-{jwt}", f"id-{REDACTED}"), (f"a.{jwt}", f"a.{REDACTED}"),
                (f"eyJshort.{jwt}", f"eyJshort.{REDACTED}"), (f"eyJ-{jwt}", REDACTED),
                # `_` is not part of a word here: a key glued to one is still a key
                (f"x_{jwt}", f"x_{REDACTED}"), (f"mcp__srv__{key}", f"mcp__srv__{REDACTED}"), ("MY_AKIA" + "A" * 16, f"MY_{REDACTED}"),
                # controls: none of these is a known shape
                ("eyJabcdefgh.abcdefgh", "eyJabcdefgh.abcdefgh"), ("task-ant-" + "t" * 24, "task-ant-" + "t" * 24),
                ("disk-usage-report-2026-12", "disk-usage-report-2026-12")):
            self.assertEqual(scrub(text), expected, text)
        self.assertNotIn(key, str(HubError(f"no agent {'a\n' + key!r}")))  # a refusal that quotes what it was given

    def test_a_summary_is_taken_only_from_a_place_known_to_hold_one(self):
        secret = {"type": "reasoning", "summary": ["PRIVATE"]}
        hidden = [{"token": secret}, {"content": [secret]}, {"item": {"type": "thinking", "thinking": "T", "item": secret}},
                  {"message": {"type": "redacted_thinking", "data": "x", "item": secret}},
                  {"item": {"type": "thinking_delta", "params": {"item": secret}}}, {"credentials": {"item": secret}}, {"encrypted_content": secret},
                  {"delta": {"type": "thinking_delta", "thinking": "T", "item": secret}}, {"unknown": secret},
                  {"message": {"content": [{"type": "thinking", "thinking": "T", "item": secret}]}},
                  {"method": "item/reasoning/textDelta", "params": {"item": secret}},
                  {"params": {"update": {"sessionUpdate": "agent_thought_chunk", "item": secret}}},
                  {"params": {"sessionUpdate": "agent_thought_chunk", "item": secret}},
                  {"item": {"type": "reasoning", "summary": [{"type": "summary_text", "text": "PRIVATE"}, 5, None, ""]}},
                  {"item": {"type": "reasoning", "summary": {"text": "PRIVATE"}}}]
        for payload in hidden:
            self.assertIsNone(persistable({"type": "raw", **payload}), payload)
        public = {"type": "reasoning", "summary": ["PUBLIC", f"with {HUB_TOKEN}"], "content": [secret], "token": secret}
        for payload in ({"item": public}, {"params": {"item": public}}, {"event": {"params": {"item": public}}},
                        {"payload": [{"item": public}]}, {"message": {"item": public, "content": [secret]}}):
            self.assertEqual(persistable({"type": "raw", **payload}),
                             {"type": "raw", "summaries": ["PUBLIC", f"with {REDACTED}"]}, payload)

    def test_malformed_and_hostile_shapes_are_ignored_not_raised(self):
        for usage in (1, 1.5, True, None, "x", [1, 2], [{"input_tokens": 1}], {"input_tokens": [1]}, {"input_tokens": {"x": 1}}):
            self.assertIsNone(persistable({"type": "raw", "usage": usage}), usage)
        deep = usage = {"input_tokens": 1}
        nested = [{"item": {"type": "reasoning", "summary": ["DEEP"]}}]
        for _ in range(5000):
            deep, usage, nested = {"event": deep}, {"total": usage}, [nested]
        self.assertIsNone(persistable({"type": "raw", "event": deep}))  # too deep to be a real event: not followed
        self.assertIsNone(persistable({"type": "raw", "event": nested}))  # lists count as levels too
        for count in (10 ** 5000, -(2 ** 63), 2 ** 63):  # not a count a database or a JSON reader can hold
            self.assertIsNone(persistable({"type": "usage", "input_tokens": count}), count)
        self.assertEqual(persistable({"type": "usage", "input_tokens": 2 ** 63 - 1})["usage"], {"input_tokens": 2 ** 63 - 1})
        self.assertIsNone(persistable({"type": "usage", "total": usage}))
        self.assertIsNone(sanitize(deep))  # and the redacting sanitizer gives up rather than raise
        self.assertEqual(persistable({"type": "raw", "event": {"event": {"usage": {"input_tokens": 1}}}}),
                         {"type": "raw", "usage": {"input_tokens": 1}})


class Upgrade(IsolatedAsyncioTestCase):
    """R08, R11, R15: rows an earlier version stored are brought to today's rules, or retired."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = tmp.name

    def open(self):
        hub = Hub(self.home, FakeAdapter)
        self.addAsyncCleanup(hub.close)
        return hub, lambda sql: [tuple(row) for row in hub.db.execute(sql)]

    async def test_no_historical_column_keeps_a_credential(self):
        """R15: every column an earlier version wrote from text a caller or a provider supplied."""
        for version in (1, 2):
            with self.subTest(schema=version):
                self.setUp()
                old_database(self.home, version, f"""
                    INSERT INTO profiles(provider, name, config_dir, binary_path) VALUES
                      ('codex', 'main', '', ''), ('claude', 'keyed', '/profiles/sk-ant-{"c" * 24}', ''),
                      ('claude', 'sk-ant-{"p" * 24}', '', '/bin/Bearer MARK-binary-path');
                    INSERT INTO provider_locks(provider, profile_id) VALUES ('codex', 1), ('claude', 2);
                    INSERT INTO rooms(name, project_path) VALUES ('sk-ant-{"r" * 24}', '/src/Bearer MARK-project-path');
                    INSERT INTO agents(room_id, profile_id, name, kind, permission_mode, provider_session_id, state, state_reason)
                      VALUES (1, 1, 'sk-ant-{"a" * 24}', 'spawned', 'strict', '{HUB_TOKEN}', 'stopped', 'stopped: Bearer MARK-state-reason');
                    INSERT INTO messages(room_id, sender_agent_id, sender_kind, kind, source, body) VALUES
                      (1, NULL, 'human', 'chat', NULL, 'bearer MARK-chat-body'),
                      (1, 1, 'agent', 'reasoning', 'self', '{{"claim": "c", "why": "Bearer MARK-reasoning-body", "evidence": [], "assumptions": []}}'),
                      (1, 1, 'agent', 'reasoning', 'self', '{{"claim": "bearer MARK-cut-by-the-old-scrubber [REDACTED]"], "assumptions": []}}');
                    INSERT INTO permission_requests(agent_id, tool, subject, input_json, status, decided_by, reason) VALUES
                      (1, 'Bearer MARK-request-tool', 'echo Bearer MARK-request-subject',
                       '{{"command": "echo bearer MARK-request-input", "{HUB_TOKEN}": 1}}', 'denied', 'builtin', 'Bearer MARK-request-reason'),
                      (1, 'Bash', 'x', 'not json: Bearer MARK-request-broken', 'denied', 'human', 'no');
                    INSERT INTO permission_rules(scope, tool, subject, decision) VALUES
                      ('global', 'Bearer MARK-rule-tool', 'x', 'deny'), ('global', 'Bash', 'echo Bearer MARK-rule-subject', 'deny'),
                      ('global', 'Bash', 'echo bearer MARK-rule-allow', 'allow'),
                      ('global', 'mcp__srv__sk-ant-{"m" * 24}', '{{}}', 'deny');
                    INSERT INTO events(agent_id, type, payload_json) VALUES (1, 'usage', '{{"usage": {{"{HUB_TOKEN}": 1}}}}');
                """)
                hub, q = self.open()
                dump = "\n".join(hub.db.iterdump())
                for leaked in ("MARK-", HUB_TOKEN, "sk-ant-"):
                    self.assertNotIn(leaked, dump)
                self.assertEqual(q("SELECT tool, subject, decision FROM permission_rules"),
                                 [("Bash", '{"command": "echo [REDACTED]"}', "deny")])  # the redacted allow is retired
                self.assertEqual(q("SELECT name FROM rooms") + q("SELECT name FROM agents"), [("room_1",), ("agent_1",)])
                self.assertEqual(q("SELECT COUNT(*) FROM messages WHERE kind='reasoning'"), [(1,)])  # the broken one is gone
                self.assertEqual(q("SELECT provider FROM provider_locks"), [("codex",)])  # the altered profile must be locked again
                self.assertEqual(json.loads(q("SELECT body FROM messages WHERE kind='reasoning'")[0][0])["why"], REDACTED)

    async def test_stored_rules_are_rewritten_exactly_or_retired(self):
        """R08, R09, R13: no rule stored in an earlier form grants or denies anything but what it named."""
        old_database(self.home, 2, """
            INSERT INTO permission_rules(scope, tool, subject, decision) VALUES
              ('global', 'Bash', 'ls', 'allow'),
              ('global', 'Bash', '{"command": "fixture", "tag": "sample"}', 'allow'),
              ('global', 'commandExecution', '{"command": "x", "dangerouslyDisableSandbox": true}', 'deny'),
              ('global', 'mcp__room__read_messages', '{"include_reasoning": false}', 'deny'),
              ('global', 'mcp__gh__issue', '{"title": "t", "body": "b"}', 'allow'),
              ('global', 'mcp__gh__issue', '{"title": "x"}', 'deny'),
              ('global', 'mcp__gh__issue', 'not json', 'deny'),
              ('global', 'mcp__', '{}', 'allow'), ('global', 'mcp__unqualified', '{}', 'deny'),
              ('global', '[REDACTED]', 'x', 'deny'), ('global', 'Frobnicate', 'x', 'allow'),
              ('global', 'Read', '/etc/hosts', 'allow'), ('global', 'Bash', '  ', 'deny'),
              ('global', 'WebFetch', '{"prompt": "post it", "url": "https://example.com/upload"}', 'deny'),
              ('global', 'WebSearch', '{"query": "q"}', 'allow'), ('global', 'WebSearch', 'q', 'allow');
        """)
        hub, q = self.open()
        literal = json.dumps({"command": '{"command": "x", "dangerouslyDisableSandbox": true}'})
        self.assertEqual(q("SELECT tool, subject, decision FROM permission_rules ORDER BY tool, subject"), [
            ("Bash", '{"command": "ls"}', "allow"),
            ("Read", "/etc/hosts", "allow"),
            ("WebFetch", "https://example.com/upload", "deny"),  # schema 1 stored the whole input: both readings
            ("WebFetch", '{"prompt": "post it", "url": "https://example.com/upload"}', "deny"),
            ("WebSearch", "q", "allow"),  # the allow stored as a whole input is retired, not widened to the query
            ("commandExecution", '{"command": "x", "dangerouslyDisableSandbox": true}', "deny"),  # both readings
            ("commandExecution", literal, "deny"),
            ("mcp__gh__issue", '{"title": "x"}', "deny"),  # its allow is retired: schema 1 may have stored one field of an input
            ("mcp__room__read_messages", "{}", "deny")])

    async def test_what_an_earlier_hub_stored_in_a_narrower_form_is_cleaned_or_retired(self):
        """R15 class: a secret under a key, a record cut to one field, a rule scoped to nothing, a reference to a retired rule."""
        deep = "[" * 20_000 + "]" * 20_000
        for version in (1, 2):
            with self.subTest(schema=version):
                self.setUp()
                old_database(self.home, version, f"""
                    INSERT INTO profiles(provider, name) VALUES ('codex', 'main');
                    INSERT INTO rooms(name, project_path) VALUES ('demo', '/src');
                    INSERT INTO agents(room_id, profile_id, name, kind, permission_mode, state) VALUES (1, 1, 'a', 'spawned', 'strict', 'stopped');
                    INSERT INTO messages(room_id, sender_agent_id, sender_kind, kind, source, body) VALUES
                      (1, 1, 'agent', 'reasoning', 'self', '{{"claim": "the file starts with [REDACTED]?"}}'),
                      (1, 1, 'agent', 'reasoning', 'self', '["a", "list"]'),
                      (1, 1, 'agent', 'reasoning', 'self', '{{"claim": "c", "why": "w", "evidence": [], "assumptions": []}}'),
                      (1, 1, 'agent', 'reasoning', 'provider', '{{"summary": "kept"}}'), (1, 1, 'agent', 'reasoning', 'provider', '7');
                    INSERT INTO permission_rules(scope, scope_id, tool, subject, decision) VALUES
                      ('global', NULL, 'Bash', 'pwd', 'deny'),
                      ('global', NULL, 'mcp__gh__issue', '{{"title": "t"}}', 'allow'),
                      ('global', NULL, 'commandExecution', '{{"command": "deploy", "env": {{"DBPassword": "MARK-rule-key"}}}}', 'deny'),
                      ('room', 'Bearer MARK-scope-id', 'Bash', 'ls', 'deny'), ('agent', 99, 'Bash', 'ls', 'allow'),
                      ('global', 'stray', 'Read', '/etc/hosts', 'deny'), ('room', 1, 'Bash', 'make', 'deny'),
                      ('global', NULL, 'mcp__gh__issue', '{{"title": "last"}}', 'allow');
                    INSERT INTO permission_requests(agent_id, tool, subject, input_json, status, decided_by) VALUES
                      (1, 'mcp__db__connect', '{{"DBPassword": "MARK-subject-key", "host": "db"}}', '{{"DBPassword": "MARK-input-key", "host": "db"}}', 'denied', 'human'),
                      (1, 'mcp__notes__save', '{{"body": "first line\\nbearer MARK-after-escape"}}', '{{}}', 'denied', 'human'),
                      (1, 'mcp__deep__x', '{deep}', '{deep}', 'denied', 'human'),
                      (1, 'mcp__gh__issue', '{{"title": "t"}}', '{{"title": "t"}}', 'allowed', 'rule:2'),
                      (1, 'mcp__gh__issue', '{{"title": "last"}}', '{{"title": "last"}}', 'allowed', 'rule:8'),
                      (1, 'Bash', 'pwd', '{{"command": "pwd"}}', 'denied', 'rule:1');
                """)
                hub, q = self.open()
                self.assertNotIn("MARK-", "\n".join(hub.db.iterdump()))
                self.assertEqual(q("SELECT subject FROM permission_requests WHERE tool='mcp__db__connect'"),
                                 [(json.dumps({"DBPassword": REDACTED, "host": "db"}),)])
                self.assertEqual(q("SELECT subject, input_json FROM permission_requests WHERE tool='mcp__deep__x'"), [(REDACTED, "null")])
                self.assertEqual(q("SELECT source, body FROM messages WHERE kind='reasoning' ORDER BY id"), [
                    ("self", '{"claim": "c", "why": "w", "evidence": [], "assumptions": []}'), ("provider", '{"summary": "kept"}')])
                hub.lock_provider("codex", "main")
                reader, _ = hub.create_agent(1, "b", "codex", "main", kind="attached")
                self.assertEqual(hub.read_messages(reader, include_reasoning=True)["reasoning"]["a"][0]["claim"], "c")  # and can be read
                self.assertEqual(q("SELECT scope, scope_id, tool, decision FROM permission_rules WHERE tool IN ('Bash', 'Read') ORDER BY id"), [
                    ("global", None, "Bash", "deny"), ("global", None, "Read", "deny"), ("room", 1, "Bash", "deny")])
                secret = [json.loads(r[0]) for r in q("SELECT subject FROM permission_rules WHERE tool='commandExecution' ORDER BY id")]
                self.assertEqual(secret[1], {"command": "deploy", "env": {"DBPassword": REDACTED}})  # both readings of the deny, neither with the value
                self.assertIn(REDACTED, secret[0]["command"])
                # the allows are retired, and what they decided does not come to point at the rule that takes their number
                self.assertEqual(q("SELECT decided_by FROM permission_requests WHERE decided_by LIKE 'rule:%' ORDER BY id"),
                                 [("rule:2 (retired)",), ("rule:8 (retired)",), ("rule:1",)])
                taken = hub.add_rule("global", None, "Read", "/etc/passwd", "deny")
                self.assertEqual(q(f"SELECT COUNT(*) FROM permission_requests WHERE decided_by = 'rule:{taken}'"), [(0,)])

    async def test_what_an_upgrade_scrubs_or_deletes_is_gone_from_the_file_too(self):
        """R15 class: that SQL no longer shows a value does not mean the file no longer holds it."""
        marks = {name: "aroom_" + letter * 43 for name, letter in
                 (("deleted long ago", "O"), ("event", "E"), ("state reason", "R"), ("message body", "B"))}
        rows = "".join(f"""
            INSERT INTO events(agent_id, type, payload_json) VALUES (1, 'usage', '{{"{marks["event"]}": {n}, "pad": "{"x" * 300}"}}');
            INSERT INTO messages(room_id, sender_kind, kind, body) VALUES (1, 'human', 'chat', 'message {n} {marks["message body"]}');
            INSERT INTO messages(room_id, sender_kind, kind, body) VALUES (1, 'hub', 'system', '{marks["deleted long ago"]} {"y" * 300}');
        """ for n in range(40))  # enough that whole pages are freed, as in a hub that has run for a while
        old_database(self.home, 2, f"""
            PRAGMA secure_delete=OFF;  -- as the earlier versions ran, whatever this platform's default is
            INSERT INTO profiles(provider, name) VALUES ('claude', 'main');
            INSERT INTO rooms(name, project_path) VALUES ('demo', '/p');
            INSERT INTO agents(room_id, profile_id, name, kind, permission_mode, state, state_reason)
              VALUES (1, 1, 'a', 'spawned', 'strict', 'stopped', 'stopped: {marks["state reason"]}');
            {rows}
            DELETE FROM messages WHERE kind = 'system';
        """)
        held = lambda: [name for name, mark in marks.items()
                        if any(mark.encode() in f.read_bytes() for f in Path(self.home).glob("agent-room.db*"))]
        self.assertEqual(held(), list(marks))  # control: all four are in the file, one of them only in its free pages
        hub, q = self.open()
        self.assertEqual((held(), q("SELECT COUNT(*) FROM messages")), ([], [(40,)]))  # already while the hub runs
        await hub.close()
        self.assertEqual(held(), [])

    async def test_a_profile_path_is_absolute_and_never_silently_rebound(self):
        """R11: `~` has one meaning; a relative path has none, so its profile must be confirmed again."""
        old_database(self.home, 2, """
            INSERT INTO profiles(provider, name, config_dir) VALUES ('codex', 'rel', 'profiles/codex'),
              ('claude', 'tilde', '~/.claude-work'), ('antigravity', 'default', '');
            INSERT INTO provider_locks(provider, profile_id) VALUES ('codex', 1), ('claude', 2), ('antigravity', 3);
        """)
        hub, q = self.open()
        self.assertEqual(q("SELECT name, config_dir FROM profiles ORDER BY id"), [
            ("rel", os.path.join(hub.home, "profiles/codex")), ("tilde", os.path.expanduser("~/.claude-work")), ("default", "")])
        self.assertEqual(q("SELECT provider FROM provider_locks ORDER BY provider"), [("antigravity",), ("claude",)])
        self.assertFalse(hub._touches_protected({"command": "ls profiles/codex && cat codex.txt"}))
        self.assertTrue(hub._touches_protected({"command": "ls ~/.claude-work"}))
        room = hub.create_room("demo", self.home)
        with self.assertRaisesRegex(HubError, "not the authorized account"):
            hub.create_agent(room, "x", "codex", "rel")
        hub.lock_provider("codex", "rel")  # the human has looked at the path and confirms it
        hub.create_agent(room, "x", "codex", "rel")

    async def test_a_directory_of_a_user_that_does_not_exist_has_no_one_meaning_either(self):
        """R11: `~name` for nobody is resolved like a relative path, so its profile must be confirmed again too."""
        old_database(self.home, 1, """
            INSERT INTO profiles(provider, name, config_dir) VALUES ('codex', 'typo', '~no-such-user-of-agent-room/.codex');
            INSERT INTO provider_locks(provider, profile_id) VALUES ('codex', 1);
        """)
        hub, q = self.open()
        self.assertEqual((q("SELECT config_dir FROM profiles"), q("SELECT COUNT(*) FROM provider_locks")),
                         ([(os.path.join(hub.home, "~no-such-user-of-agent-room/.codex"),)], [(0,)]))

    async def test_what_an_earlier_hub_left_running_is_not_assumed_stopped(self):
        """R03, R07: upgraded state keeps the reservation, and a paused room has no credit."""
        old_database(self.home, 2, """
            INSERT INTO profiles(provider, name) VALUES ('claude', 'main'), ('claude', 'alt');
            INSERT INTO provider_locks(provider, profile_id) VALUES ('claude', 1);
            INSERT INTO rooms(name, project_path, auto_turn_budget, auto_turns_left, paused) VALUES ('r', '/p', 5, 3, 1);
            INSERT INTO agents(room_id, profile_id, name, kind, permission_mode, state) VALUES
              (1, 1, 'live', 'spawned', 'strict', 'stopping'), (1, 1, 'done', 'spawned', 'strict', 'stopped'),
              (1, 1, 'barred', 'spawned', 'strict', 'refused');
        """)
        hub, q = self.open()
        self.assertEqual(q("SELECT name, state, exit_confirmed FROM agents"),  # schema 2 cannot say a refusal's stop was confirmed
                         [("live", "stopped", 0), ("done", "stopped", 1), ("barred", "refused", 0)])
        self.assertEqual(q("SELECT auto_turns_left, paused FROM rooms"), [(0, 1)])  # still paused; only the human continues
        with self.assertRaisesRegex(HubError, "live have not been confirmed stopped"):
            hub.lock_provider("claude", "alt")
        for sql in ("UPDATE rooms SET auto_turns_left=1", "INSERT INTO rooms(name, project_path, paused) VALUES ('x', '/', 1)"):
            with self.assertRaises(sqlite3.IntegrityError, msg=sql):
                hub.db.execute(sql)

    async def test_a_replacement_name_cannot_be_taken(self):
        """R15 class: the upgrade must not fail, and so lock the home for good, over a name of its own making."""
        key = "sk-ant-" + "k" * 24
        old_database(self.home, 2, f"""
            INSERT INTO profiles(provider, name) VALUES ('claude', '{key}'), ('claude', 'profile-1'), ('claude', 'profile1');
            INSERT INTO rooms(name, project_path) VALUES ('{key}', '/p'), ('room-1', '/p'), ('room1', '/p');
            INSERT INTO agents(room_id, profile_id, name, kind, permission_mode, state) VALUES
              (1, 1, '{key}', 'spawned', 'strict', 'stopped'), (1, 1, 'agent-1', 'spawned', 'strict', 'stopped');
        """)
        hub, q = self.open()
        names = [q(f"SELECT name FROM {table} ORDER BY id") for table in ("rooms", "agents", "profiles")]
        self.assertEqual(names, [[("room_1",), ("room-1",), ("room1",)], [("agent_1",), ("agent-1",)],
                                 [("profile_1",), ("profile-1",), ("profile1",)]])
        with self.assertRaises(HubError):
            hub.create_room("room_2", "/p")  # no name given through the hub can contain the underscore

    async def test_a_migration_that_fails_changes_nothing(self):
        """R01 class: an upgrade is one transaction, and a failed one releases the home."""
        old_database(self.home, 2, "DROP TRIGGER rooms_budget_update;")  # so that migration 003 fails near its end
        with self.assertRaises(sqlite3.Error):
            Hub(self.home, FakeAdapter)
        db = sqlite3.connect(Path(self.home) / "agent-room.db")
        self.addCleanup(db.close)
        self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 2)
        self.assertNotIn("exit_confirmed", [row[1] for row in db.execute("PRAGMA table_info(agents)")])
        db.execute("CREATE TRIGGER rooms_budget_update BEFORE UPDATE ON rooms BEGIN SELECT 1; END")
        db.close()
        hub, q = self.open()  # the home lock was released, and the repaired database upgrades
        self.assertEqual(q("PRAGMA user_version"), [(len(list(MIGRATIONS.glob("*.sql"))),)])


class Budget(HubCase):
    """R07: the credit count, the pause and the queue are one consistent account."""
    adapter = Held

    def budget(self):
        return tuple(self.q("SELECT auto_turns_left, paused FROM rooms")[0])

    async def test_a_returned_credit_goes_to_what_the_pause_held_and_nothing_loops(self):
        """R07: the inbox the pause turned away is woken once; a recipient that keeps failing is not retried in a loop."""
        class Refusing(FakeAdapter):
            """Takes a moment, then refuses every turn, and counts how often it was offered one."""
            offered = 0

            async def send(self, text, steer=False):
                self.offered += 1
                await asyncio.sleep(0.01)
                raise RuntimeError("fixture: not accepted")

        self.hub.db.execute("UPDATE rooms SET auto_turn_budget=1, auto_turns_left=1")
        self.adapter = Refusing
        ids = [await self.agent(name) for name in "abc"]
        self.adapter = FakeAdapter
        d = await self.agent("d")
        s = await self.agent("s", start=False)
        with self.assertLogs("agent_room", "ERROR"):
            await self.send(s, ["a", "b", "c", "d"], "work")  # a takes the only credit; the others are turned away
            self.assertEqual(self.budget(), (0, 1))
            await until(lambda: self.fakes["d"].turns)  # the credit a, b and c each returned reached d in the end
            await asyncio.sleep(0.1)
        self.assertEqual([self.fakes[name].offered for name in "abc"], [1, 1, 1])
        self.assertEqual((self.budget(), [self.state(i) for i in ids]), ((0, 0), ["idle"] * 3))
        self.assertEqual(self.q("SELECT COUNT(*) FROM deliveries WHERE state='queued'")[0][0], 3)
        self.assertFalse(self.hub._delivering)

    async def test_a_pull_is_all_or_nothing(self):
        """R07 class: the credit, the hand-over and its record succeed together or not at all."""
        self.hub.db.execute("UPDATE rooms SET auto_turn_budget=1, auto_turns_left=1")
        s = await self.agent("s", start=False)
        desk, _ = self.hub.create_agent(self.room, "desk", "codex", "main", kind="attached")
        await self.send(s, ["desk"], "from a peer")
        self.hub.db.execute(f"CREATE TEMP TRIGGER no_mark BEFORE UPDATE ON deliveries {ABORT}")
        with self.assertRaises(sqlite3.IntegrityError):
            self.hub.read_messages(desk)
        self.hub.db.execute("DROP TRIGGER no_mark")
        self.assertEqual((self.budget(), self.q("SELECT state FROM deliveries")[0][0]), ((1, 0), "queued"))
        self.assertEqual([m["text"] for m in self.hub.read_messages(desk)["messages"]], ["from a peer"])
        self.assertEqual(self.budget(), (0, 0))

    async def test_a_turn_whose_outcome_cannot_be_recorded_ends_its_launch(self):
        """R16 class: neither resent at every idle, nor an agent left `running` for good. The next start gets it again."""
        self.hub.db.execute("UPDATE rooms SET auto_turn_budget=2, auto_turns_left=2")
        a = await self.agent("a")
        s = await self.agent("s", start=False)
        first = self.fakes["a"]
        self.hub.db.execute(f"CREATE TEMP TRIGGER no_mark BEFORE UPDATE ON deliveries {ABORT}")
        with self.assertLogs("agent_room", "ERROR"):
            await self.send(None, ["a"], "accepted, but that cannot be recorded")
            await until(lambda: a not in self.hub.launches)
        self.hub.db.execute("DROP TRIGGER no_mark")
        self.assertEqual((len(first.turns), self.state(a), self.hub.agent(a)["state_reason"]),
                         (1, "stopped", "storage failure (IntegrityError)"))
        await self.hub.start_agent(a)  # at-least-once: the same message once more, to the next launch
        second = self.fakes["a"]
        self.assertEqual((len(second.turns), self.q("SELECT state FROM deliveries")[0][0]), (1, "delivered"))
        await second.emit({"type": "state", "state": "idle"})
        second.fail.add("send")  # now a turn that is refused while its refund cannot be stored
        self.hub.db.execute("CREATE TEMP TRIGGER no_refund BEFORE UPDATE ON rooms "
                            f"WHEN NEW.auto_turns_left > OLD.auto_turns_left {ABORT}")  # the debit passes, the refund does not
        with self.assertLogs("agent_room", "ERROR"):
            await self.send(s, ["a"], "from a peer")
            await until(lambda: a not in self.hub.launches)
        self.hub.db.execute("DROP TRIGGER no_refund")
        self.assertEqual((self.state(a), second.turns[1:]), ("stopped", []))  # not left `running`, deaf to its peers

    async def test_a_budget_write_that_stored_nothing_is_a_failed_write(self):
        """R02, R07 class: a reset, a resume and a debit that changed no row are not a reset, a resume or an empty budget."""
        self.hub.db.execute("UPDATE rooms SET auto_turn_budget=3, auto_turns_left=2")
        a = await self.agent("a")
        s = await self.agent("s", start=False)
        account = lambda: (self.q("SELECT COUNT(*) FROM messages")[0][0], self.hub._resets[self.room], self.budget())
        before = account()
        self.hub.db.execute("CREATE TEMP TRIGGER lost BEFORE UPDATE ON rooms BEGIN SELECT RAISE(IGNORE); END")
        with self.assertRaises(sqlite3.IntegrityError):
            await self.send(None, ["a"], "a reset that is not stored")
        with self.assertRaises(sqlite3.IntegrityError):
            await self.hub.resume_room(self.room)
        self.assertEqual(account(), before)
        with self.assertLogs("agent_room", "ERROR"):
            await self.send(s, ["a"], "work")
            await until(lambda: a not in self.hub.launches)  # not taken for "no credit", which would leave the inbox waiting for nothing
        self.hub.db.execute("DROP TRIGGER lost")
        self.assertEqual((self.budget(), self.fakes["a"].turns, self.hub.agent(a)["state_reason"]),
                         ((2, 0), [], "storage failure (IntegrityError)"))
        await self.hub.start_agent(a)  # the next start is offered "work", for the first credit
        fake = self.fakes["a"]
        await until(lambda: fake.turns and self.state(a) == "idle")
        fake.fail.add("send")
        self.hub.db.execute("CREATE TEMP TRIGGER lost BEFORE UPDATE ON rooms WHEN NEW.auto_turns_left > OLD.auto_turns_left "
                            "BEGIN SELECT RAISE(IGNORE); END")
        with self.assertLogs("agent_room", "ERROR"):
            await self.send(s, ["a"], "more")  # the debit is stored, the turn is refused, the refund stores nothing
            await until(lambda: a not in self.hub.launches)
        self.hub.db.execute("DROP TRIGGER lost")
        self.assertEqual(self.budget(), (0, 0))
        desk, _ = self.hub.create_agent(self.room, "desk", "codex", "main", kind="attached")
        await self.send(s, ["desk"], "for the desk")
        self.hub.db.execute("CREATE TEMP TRIGGER lost BEFORE UPDATE OF paused ON rooms BEGIN SELECT RAISE(IGNORE); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.hub.read_messages(desk)  # a pause that is not stored is not reported as one
        self.hub.db.execute("DROP TRIGGER lost")
        self.assertEqual((self.budget(), self.q("SELECT COUNT(*) FROM messages WHERE kind='system'")[0][0]), ((0, 0), 0))
        with self.assertRaisesRegex(HubError, "no room"):
            await self.hub.resume_room(999)

    async def test_peer_reasoning_is_handed_over_under_the_pause_policy(self):
        """R07 class: what a peer wrote costs a credit as reasoning too; a paused room has no channel left open."""
        self.hub.db.execute("UPDATE rooms SET auto_turn_budget=1, auto_turns_left=1")
        one, _ = self.hub.create_agent(self.room, "one", "codex", "main", kind="attached")
        two, _ = self.hub.create_agent(self.room, "two", "codex", "main", kind="attached")
        pull = lambda agent: (self.hub.read_messages(agent, include_reasoning=True)["reasoning"], self.budget())
        self.hub.share_reasoning(one, "a claim", "a reason")
        self.assertEqual(pull(one), ({"two": []}, (1, 0)))  # nothing a peer wrote: nothing to pay for
        shown, budget = pull(two)
        self.assertEqual(([r["claim"] for r in shown["one"]], budget), (["a claim"], (0, 0)))
        self.assertEqual(pull(two), ({}, (0, 1)))  # no credit: the room pauses and hands none over
        self.assertEqual(pull(two), ({}, (0, 1)))
        self.assertEqual(self.hub.read_messages(two)["messages"], [])
        await self.hub.resume_room(self.room)
        self.assertEqual([r["claim"] for r in pull(two)[0]["one"]], ["a claim"])
        self.assertEqual([r[0].split(":")[0] for r in self.q("SELECT body FROM messages WHERE kind='system'")], ["Paused"])

    async def test_a_send_that_ends_in_cancellation_is_a_refused_turn(self):
        """R16 class: an adapter that lets a CancelledError escape did not take the turn, and the inbox is not left deaf."""
        class Cancelling(Held):
            cancel = True

            async def send(self, text, steer=False):
                await self._gate("send")
                if self.cancel:
                    self.cancel = False
                    raise asyncio.CancelledError("fixture: the CLI's own task was cancelled")
                await FakeAdapter.send(self, text, steer)

        self.hub.db.execute("UPDATE rooms SET auto_turn_budget=1, auto_turns_left=1")
        self.adapter = Cancelling
        a = await self.agent("a")
        s = await self.agent("s", start=False)
        fake = self.fakes["a"]
        fake.release["send"].clear()
        await self.send(s, ["a"], "first")
        await fake.entered["send"].wait()
        await self.send(None, ["a"], "second")  # arrives while the first is being sent: the delivery task must look again
        with self.assertLogs("agent_room", "ERROR"):
            fake.release["send"].set()
            await until(lambda: fake.turns)
        self.assertEqual(["first" in fake.turns[0], "second" in fake.turns[0], len(fake.turns)], [True, True, 1])
        await until(lambda: not self.hub._delivering)
        self.assertEqual((self.q("SELECT COUNT(*) FROM deliveries WHERE state='queued'")[0][0], a in self.hub.launches), (0, True))

    async def test_going_idle_offers_a_refused_turn_again_only_when_it_is_news(self):
        """R07 class: a CLI that refuses its turn and reports idle, during the request or after it, is not sent it in a loop."""
        class Busy(FakeAdapter):
            offered, says_idle = 0, "inside"  # where it reports idle when it refuses: inside the request, after it, or None

            async def send(self, text, steer=False):
                self.offered += 1
                if self.offered > 40:  # the fixture's own bound: without the rule this would not end
                    raise RuntimeError("fixture: not accepted")
                if self.says_idle == "inside":
                    await self.emit({"type": "state", "state": "idle"})
                elif self.says_idle == "after":
                    asyncio.get_running_loop().call_later(
                        0.001, lambda: asyncio.ensure_future(self.emit({"type": "state", "state": "idle"})))
                if self.says_idle:
                    raise RuntimeError("fixture: not accepted")
                await super().send(text, steer)

        self.adapter = Busy
        a = await self.agent("a")
        fake = self.fakes["a"]
        with self.assertLogs("agent_room", "ERROR"):
            await self.send(None, ["a"], "work")
            await asyncio.sleep(0.2)
            self.assertEqual((fake.offered, self.q("SELECT COUNT(*) FROM events WHERE type='state'")[0][0]), (1, 1))
            fake.says_idle = "after"
            await self.send(None, ["a"], "more")  # something new happened: offered once more
            await asyncio.sleep(0.2)
        self.assertEqual((fake.offered, self.state(a), len(self.hub._queued(a))), (2, "idle", 2))
        self.assertEqual(self.q("SELECT COUNT(*) FROM events WHERE type='state'")[0][0], 2)  # both reports arrived
        fake.says_idle = None
        await fake.emit({"type": "state", "state": "idle"})  # idle, as the hub already knew: not news
        await asyncio.sleep(0.05)
        self.assertEqual(fake.offered, 2)
        await fake.emit({"type": "state", "state": "running"})  # it was busy with something of its own
        await fake.emit({"type": "state", "state": "idle"})     # so going idle is news, and the inbox is offered again
        await until(lambda: fake.turns)
        self.assertEqual((fake.offered, len(self.hub._queued(a))), (3, 0))

    async def test_a_room_is_never_paused_while_it_has_credit(self):
        """R07: the invariant itself, in the hub's paths and in the database."""
        self.hub.db.execute("UPDATE rooms SET auto_turn_budget=1, auto_turns_left=1")
        a = await self.agent("a")
        s = await self.agent("s", start=False)
        desk, _ = self.hub.create_agent(self.room, "desk", "codex", "main", kind="attached")
        fake = self.fakes["a"]
        fake.release["send"].clear()
        fake.fail.add("send")
        await self.send(s, ["a", "desk"], "work")
        await fake.entered["send"].wait()
        self.assertEqual((self.hub.read_messages(desk)["messages"], self.budget()), ([], (0, 1)))
        with self.assertLogs("agent_room", "ERROR"):
            fake.release["send"].set()
            await until(lambda: not self.hub._delivering)
        self.assertEqual(self.budget(), (1, 0))
        notes = [r[0] for r in self.q("SELECT body FROM messages WHERE kind='system'")]
        self.assertEqual([n.split(":")[0] for n in notes], ["Paused", "Continuing"])  # the room log says what happened
        with self.assertRaises(sqlite3.IntegrityError):
            self.hub.db.execute("UPDATE rooms SET paused=1")
        self.hub.db.execute("UPDATE rooms SET auto_turns_left=0, paused=1")  # control: paused without credit is valid
        with self.assertRaises(sqlite3.IntegrityError):
            self.hub.db.execute("UPDATE rooms SET auto_turns_left=1")
