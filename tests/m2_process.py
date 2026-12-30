"""M2 steps 2 and 3: the CLI process (`Child`) and the JSON-RPC client (`JsonRpc`).

    uv run --locked python -m unittest -v tests.m2_process
"""
import asyncio
import logging
import os
import sys
import tempfile
from pathlib import Path
from unittest import IsolatedAsyncioTestCase, mock

from agent_room.adapters import FAKES
from agent_room.adapters.jsonrpc import Exited, JsonRpc, RpcError
from agent_room.adapters.process import Child, NotRunning

logging.disable(logging.INFO)
ECHO = str(FAKES / "echo.py")


def gone(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


class Processes(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.dir = tempfile.mkdtemp()
        self.lines, self.exits = [], []
        self.children = []
        self.addAsyncCleanup(self._cleanup)

    async def _cleanup(self):
        for child in self.children:
            await child.stop()

    def child(self, *args):
        self.pidfile = Path(self.dir) / f"pid{len(self.children)}"

        async def on_message(message):
            self.lines.append(message)

        async def on_exit(code):
            self.exits.append(code)

        child = Child([sys.executable, ECHO, "--pid", str(self.pidfile), *args], {"PATH": os.defpath}, self.dir,
                      on_message, on_exit)
        self.children.append(child)
        return child

    async def pid(self):
        for _ in range(500):
            if self.pidfile.exists() and self.pidfile.read_text():
                return int(self.pidfile.read_text())
            await asyncio.sleep(0.01)
        raise AssertionError("the child never started")

    async def until(self, pred):
        for _ in range(500):
            if pred():
                return
            await asyncio.sleep(0.01)
        raise AssertionError("condition not met")

    async def test_lines_round_trip_and_bad_lines_become_none(self):
        child = self.child()
        await child.start()
        await child.send({"a": 1})
        child.proc.stdin.write(b"not json\n[1, 2]\n" + b"x" * (Child.MAX_LINE + 10) + b"\n")
        await child.send({"b": [2]})
        await self.until(lambda: len(self.lines) == 5)
        self.assertEqual(self.lines, [{"a": 1}, None, None, None, {"b": [2]}])  # one None for the long line
        await child.stop()
        self.assertTrue(gone(await self.pid()))
        self.assertFalse(child.alive)
        with self.assertRaises(NotRunning):
            await child.send({"c": 3})

    async def test_an_exit_is_reported_with_its_code(self):
        child = Child([sys.executable, "-c", "import sys; print('{}'); sys.exit(7)"], {"PATH": os.defpath}, self.dir,
                      self.lines_append(), self.exits_append())
        self.children.append(child)
        await child.start()
        await self.until(lambda: self.exits)
        self.assertEqual((self.lines, self.exits), ([{}], [7]))
        await child.stop()  # after the fact: returns at once

    def lines_append(self):
        async def on_message(message):
            self.lines.append(message)
        return on_message

    def exits_append(self):
        async def on_exit(code):
            self.exits.append(code)
        return on_exit

    async def test_a_stop_during_start_ends_the_process(self):
        child = self.child("--slow", "5")
        start = asyncio.create_task(child.start())
        await asyncio.sleep(0)  # the spawn is under way
        start.cancel()
        await child.stop()
        pid = int(self.pidfile.read_text()) if self.pidfile.exists() and self.pidfile.read_text() else None
        self.assertTrue(child._spawn.done())
        self.assertIsNotNone(child._spawn.result().returncode)
        self.assertTrue(pid is None or gone(pid))
        with self.assertRaises(asyncio.CancelledError):
            await start

    async def test_a_stop_before_start_prevents_the_start(self):
        child = self.child()
        await child.stop()
        await child.stop()
        with self.assertRaises(NotRunning):
            await child.start()
        self.assertIsNone(child.proc)

    async def test_two_concurrent_stops_both_wait_for_the_end(self):
        child = self.child()
        await child.start()
        pid = await self.pid()
        await asyncio.gather(child.stop(), child.stop())
        self.assertTrue(gone(pid))
        await child.stop()

    async def test_a_child_that_ignores_terminate_is_killed(self):
        child = self.child("--ignore-term")
        await child.start()
        pid = await self.pid()
        with mock.patch.object(Child, "TERM_TIMEOUT", 0.3):
            await asyncio.wait_for(child.stop(), 5)
        self.assertTrue(gone(pid))
        self.assertEqual(child.proc.returncode, -9)

    async def test_a_child_that_is_killed_while_its_stdout_stays_open(self):
        """Something that it has started holds it open. In some versions of Python wait() goes on until that is gone, too."""
        child = Child([sys.executable, "-c", "import signal, subprocess, time; signal.signal(signal.SIGTERM, signal.SIG_IGN);"
                       "subprocess.Popen(['sleep', '15'], start_new_session=True); print('{}', flush=True); time.sleep(20)"], {"PATH": os.defpath}, self.dir,
                      mock.AsyncMock(), mock.AsyncMock())
        self.children.append(child)
        await child.start()
        while not child.on_message.await_count:
            await asyncio.sleep(0.01)
        with mock.patch.object(Child, "TERM_TIMEOUT", 0.3):
            await asyncio.wait_for(child.stop(), 8)
        self.assertEqual(child.proc.returncode, -9)

    async def test_a_cancelled_stop_can_be_retried(self):
        child = self.child("--ignore-term")
        await child.start()
        pid = await self.pid()
        with mock.patch.object(Child, "TERM_TIMEOUT", 0.5):
            stop = asyncio.create_task(child.stop())
            await asyncio.sleep(0.1)
            stop.cancel()  # the caller gives up; the stop itself goes on
            await asyncio.gather(stop, return_exceptions=True)
            await child.stop()
        self.assertTrue(gone(pid))


class Rpc(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.sent, self.notes = [], []

        async def write(message):
            self.sent.append(message)

        async def on_request(method, params):
            if method == "boom":
                raise ValueError("adapter bug")
            if method == "refuse":
                raise RpcError(-32601, "no")
            await asyncio.sleep(0.01)
            return {"echo": params}

        async def on_notification(method, params):
            self.notes.append((method, params))

        self.rpc = JsonRpc(write, on_request, on_notification)

    async def test_ids_are_correlated_whatever_the_order_of_answers(self):
        first = asyncio.create_task(self.rpc.call("a", {"n": 1}))
        second = asyncio.create_task(self.rpc.call("b", {"n": 2}))
        await asyncio.sleep(0)
        self.assertEqual(self.sent, [{"jsonrpc": "2.0", "id": 1, "method": "a", "params": {"n": 1}},
                                     {"jsonrpc": "2.0", "id": 2, "method": "b", "params": {"n": 2}}])
        self.assertTrue(self.rpc.waiting("b"))
        self.assertTrue(await self.rpc.feed({"id": 2, "result": "two"}))  # no "jsonrpc": accepted
        self.assertFalse(self.rpc.waiting("b"))  # answered as of the line that brought it, before `second` runs
        self.assertTrue(self.rpc.waiting("a"))
        self.assertTrue(await self.rpc.feed({"jsonrpc": "2.0", "id": 1, "error": {"code": 5, "message": "bad"}}))
        self.assertEqual(await second, "two")
        with self.assertRaisesRegex(RpcError, "5: bad"):
            await first
        for stray in ({"id": 1, "result": "late"}, {"id": "2", "result": "x"}, {"id": [1], "result": 1}, {"x": 1}):
            self.assertFalse(await self.rpc.feed(stray))  # answers nobody awaits are left to the adapter as raw

    async def test_a_malformed_answer_leaves_the_call_waiting_for_a_valid_one(self):
        call = asyncio.create_task(self.rpc.call("a", {}))
        await asyncio.sleep(0)
        for malformed in ({"jsonrpc": "2.0", "id": 1}, {"id": 1, "error": "bad"}, {"id": 1, "error": {"code": "5", "message": "x"}},
                          {"id": 1, "error": {"code": 5}}, {"id": 1, "result": 1, "error": {"code": 5, "message": "x"}}):
            self.assertFalse(await self.rpc.feed(malformed), malformed)  # neither a refusal nor an answer (B3)
        self.assertFalse(call.done())
        self.assertTrue(await self.rpc.feed({"id": 1, "result": {"ok": True}, "error": None}))
        self.assertEqual(await call, {"ok": True})

    async def test_a_server_request_is_answered_and_a_notification_passed_on(self):
        await self.rpc.feed({"id": "srv-1", "method": "ask", "params": {"q": 1}})
        await self.rpc.feed({"id": 7, "method": "refuse"})
        await self.rpc.feed({"id": 8, "method": "boom"})
        await self.rpc.feed({"method": "note", "params": [1]})
        await asyncio.gather(*self.rpc.tasks)
        self.assertEqual(self.notes, [("note", [1])])
        self.assertCountEqual(self.sent, [
            {"jsonrpc": "2.0", "id": "srv-1", "result": {"echo": {"q": 1}}},
            {"jsonrpc": "2.0", "id": 7, "error": {"code": -32601, "message": "no"}},
            {"jsonrpc": "2.0", "id": 8, "error": {"code": -32603, "message": "internal error"}}])

    async def test_a_pending_call_fails_when_the_child_exits(self):
        script = "import sys; sys.stdin.readline()"  # reads the request and exits without an answer
        rpc = None

        async def on_message(message):
            await rpc.feed(message)

        async def on_exit(code):
            rpc.close(f"exit {code}")

        child = Child([sys.executable, "-c", script], {"PATH": os.defpath}, tempfile.gettempdir(), on_message, on_exit)
        rpc = JsonRpc(child.send, None, None)
        await child.start()
        self.addAsyncCleanup(child.stop)
        with self.assertRaisesRegex(Exited, "exit 0"):
            await asyncio.wait_for(rpc.call("initialize", {}), 10)
        with self.assertRaises(NotRunning):
            await rpc.call("again", {})


if __name__ == "__main__":
    import unittest
    unittest.main()
