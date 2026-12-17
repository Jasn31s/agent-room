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


if __name__ == "__main__":
    import unittest
    unittest.main()
