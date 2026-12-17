"""Regression tests for F1 in M1_FUNCTIONAL_VERIFICATION.md: a transaction statement that SQLite skips.

    uv run --locked python -m unittest -v tests.remediation4_m1

An authorizer that answers SQLITE_IGNORE makes SQLite skip BEGIN, COMMIT or ROLLBACK without an error.
The hub checks the connection's own transaction state after each one instead of trusting that it ran.
Only temporary homes, synthetic values and fake adapters.
"""
import asyncio
import sqlite3

from agent_room.hub import Hub, HubError

from .remediation3_m1 import refuse, unhook, updates
from .util import HubCase


def skipping(*statements):
    return lambda op, arg, *rest: (sqlite3.SQLITE_IGNORE if op == sqlite3.SQLITE_TRANSACTION and arg in statements
                                   else sqlite3.SQLITE_OK)


class SkippedTransactionStatements(HubCase):

    async def test_a_post_whose_begin_was_skipped_stores_nothing(self):
        """F1: without the check, each write committed on its own and a retry would post the message twice."""
        for name in ("a", "b"):
            await self.agent(name, start=False)
        self.hub.db.execute("UPDATE rooms SET paused=1, auto_turns_left=0")
        self.hub.db.set_authorizer(skipping("BEGIN"))
        try:
            with self.assertRaisesRegex(sqlite3.OperationalError, "did not begin"):
                await self.hub.post(self.room, None, ["a", "b"], "sample")
        finally:
            unhook(self.hub.db)
        counts = "SELECT (SELECT count(*) FROM messages), (SELECT count(*) FROM deliveries), paused, auto_turns_left FROM rooms"
        self.assertEqual((tuple(self.q(counts)[0]), self.hub.db.in_transaction), ((0, 0, 1, 0), False))
        await self.hub.post(self.room, None, ["a", "b"], "sample")  # the caller's retry is the only copy
        self.assertEqual(tuple(self.q(counts)[0])[:2], (1, 2))

    async def test_a_decision_whose_begin_was_skipped_is_neither_an_allow_nor_a_rule(self):
        """F1, the decision path: the waiter is denied, and the table agrees with what the waiter was told."""
        a = await self.agent("a")
        waiting, rid = await self.ask(a, command="make")
        self.hub.db.set_authorizer(skipping("BEGIN"))
        try:
            with self.assertRaisesRegex(sqlite3.OperationalError, "did not begin"):
                self.hub.decide(rid, True, remember="agent")
        finally:
            unhook(self.hub.db)
        self.assertEqual(await asyncio.wait_for(waiting, 2), (False, "denied: the decision could not be stored"))
        self.assertNotEqual(self.q("SELECT status FROM permission_requests WHERE id=?", rid)[0][0], "allowed")
        self.assertEqual(self.q("SELECT count(*) FROM permission_rules")[0][0], 0)

    async def test_close_does_not_report_a_revocation_stored_inside_a_transaction_it_could_not_roll_back(self):
        """F1, shutdown: a skipped ROLLBACK leaves the quarantine's transaction open; a write in it would be discarded."""
        desk, token = self.hub.create_agent(self.room, "desk", "codex", "main", kind="attached")
        with refuse(self.hub.db, updates("agents")), self.assertRaises(sqlite3.DatabaseError):
            self.hub.revoke_attach_token(desk)  # out of force in memory; close() owes the table this revocation
        self.hub.db.set_authorizer(skipping("COMMIT", "ROLLBACK"))
        try:
            with self.assertLogs("agent_room", "ERROR"):
                with self.assertRaises(sqlite3.OperationalError):
                    await self.hub.post(self.room, None, "desk", "a write that cannot be rolled back")
                with self.assertRaisesRegex(HubError, "could not be stored"):
                    await self.hub.close()  # not closed on a write that the open transaction would throw away
            self.assertEqual((self.hub._db is not None, self.hub.db.in_transaction), (True, True))
        finally:
            if self.hub._db is not None:  # a close that wrongly finished has already let it go
                unhook(self.hub.db)
        await self.hub.close()  # storage works again: the rollback ends it and the revocation is stored
        self.hub = Hub(self.dir, self.factory)
        self.assertIsNone(self.hub.agent_for_token(token))
        self.assertEqual(tuple(self.q("SELECT state, attach_token_hash FROM agents WHERE id=?", desk)[0]), ("stopped", None))
