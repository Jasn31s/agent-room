"""One CLI child process speaking JSON lines over stdio (ARCHITECTURE §3), and the commands that it starts."""
import asyncio
import json
import logging
import os
import signal
import time
from contextlib import suppress

from .. import session

log = logging.getLogger("agent_room")

# For an Exact folder the process looks for itself where it is, once it is there and nobody can move it any more.
ENTER = 'cd -P -- "$0" && [ "$(pwd -P)" = "$0" ] && unset OLDPWD && exec "$@"'


class Exact(str):
    """A folder that a process may start in only if no link has led it there: agents can swap theirs for one at any moment."""


class NotRunning(ConnectionError):
    """Raised before anything is written: the CLI cannot have received the line."""


class Child:
    """Spawn from an explicit argv and environment; read and write JSON lines; stop for certain, with all that it has started.

    `on_message(dict | None)` gets each line read, None for one that is malformed or too long.
    `on_exit(returncode)` is called once stdout ends, unless the read was cancelled.

    A command of the CLI's is a child of it. Once its shell has ended, as it does at once with `server &`, nothing shows any more whose
    the rest was. So the hub looks right before a command starts, and then again and again as long as something of it lives: follow().
    What it has seen then it can end: end_commands() and stop(). It ends nothing else.
    shortcut: a program can be missed that detaches itself and works in another folder than the agent, as services do. So can what another
    program starts for a command, such as Docker. A Mac has no way to be told of these. ARCHITECTURE has the whole list (§3).
    """

    TERM_TIMEOUT = 5.0     # seconds between terminate and kill
    MAX_LINE = 1 << 20     # bytes; a longer line is dropped whole and reported as one malformed line
    STARTS = 1.0           # seconds within which a command that has been allowed is there
    ENDS = 3.0             # seconds for what is killed to go
    BLIND = "Agent Room could not check, because it could not list the processes"

    def __init__(self, argv, env, cwd, on_message, on_exit):
        self.argv, self.env, self.cwd = list(argv), env, cwd
        self.on_message, self.on_exit = on_message, on_exit
        self.proc = self._spawn = self._reader = self._stopping = self._following = None
        self.left = ""         # once it has been stopped: the names of what it had started and that still lives
        self._commands = set()  # the commands of the CLI's that it knows: processes, and the groups and sessions that they live in
        self._last = set()     # all that it had started when it was told to end something, asked for or not: it may exit then
        self._before, self._until = set(), 0.0  # processes that are not the CLI's, or not new; and how long to expect the last command allowed
        self._looking, self._blind = asyncio.Lock(), False  # _blind: a look has failed, so a command may have gone unseen

    @property
    def alive(self):
        return self.proc is not None and self.proc.returncode is None

    async def start(self):
        if self._stopping is not None:  # stopped first: never spawn afterwards
            raise NotRunning("the CLI was stopped before it started")
        argv, cwd = (["/bin/sh", "-c", ENTER, self.cwd, *self.argv], None) if isinstance(self.cwd, Exact) else (self.argv, self.cwd)
        self._spawn = asyncio.ensure_future(asyncio.create_subprocess_exec(
            *argv, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL, env=self.env, cwd=cwd))
        self.proc = await asyncio.shield(self._spawn)  # a cancelled start leaves the process to stop(), never orphaned
        await self.look()  # what is there now is not the CLI's
        self._reader = asyncio.create_task(self._read())

    async def send(self, message):
        if not self.alive:
            raise NotRunning("the CLI is not running")
        self.proc.stdin.write(json.dumps(message).encode() + b"\n")
        await self.proc.stdin.drain()

    def signal(self, sig):
        if self.alive:
            self.proc.send_signal(sig)

    async def _read(self):
        buf, skipping = b"", False
        while chunk := await self.proc.stdout.read(1 << 16):
            *lines, buf = (buf + chunk).split(b"\n")
            for line in lines:
                if skipping:  # the end of a line that was too long
                    skipping = False
                elif len(line) > self.MAX_LINE:  # too long, though it ended in the chunk that crossed the limit
                    await self._deliver(None)
                elif line.strip():
                    await self._deliver(line)
            if len(buf) > self.MAX_LINE:
                if not skipping:
                    await self._deliver(None)
                buf, skipping = b"", True
        await self.on_exit(await self.proc.wait())

    async def _deliver(self, line):
        try:
            message = json.loads(line) if line is not None else None
        except (ValueError, RecursionError):
            message = None
        try:
            await self.on_message(message if isinstance(message, dict) else None)
        except Exception as e:  # one bad line must not end the reading
            log.error("adapter could not handle a line: %r", type(e).__name__)

    async def look(self):
        """What lives on this computer now, or None if that cannot be seen. What of it is a command of the CLI's is kept in mind."""
        async with self._looking:
            try:
                now, new, others = await asyncio.to_thread(self._see, time.monotonic() < self._until)
            except Exception as e:  # whatever it is, a stop must go on
                log.error("what a CLI has started cannot be seen: %r", e)
                self._blind, self._commands = True, set()  # a number that nobody has looked at for long can be another process's
                return None
            self._before = self._before & now.keys() | others
            self._commands = session.family(self._commands | new, now) & {n for number, process in now.items() for n in (number, *process[1:3])}
            return now

    def _see(self, starting):
        """In a thread: all processes, what among them is new and has come from a command, and what surely has not."""
        now = session.processes()
        if not self._before:  # the first look
            return now, set(), set(now)
        if not (starting or isinstance(self.cwd, Exact)):
            return now, set(), set()
        new, ours = now.keys() - self._before, session.family({self.proc.pid}, now)
        # One without a parent does not say whose it is. But who else leaves one in the agent's own worktree?
        # shortcut: in a room without git all share the folder. There it counts only in the first second, but then for each that starts one.
        alone = session.orphans(new - ours, now)
        behind = session.within(self.cwd, alone)
        lost = {n for one in behind for n in now[one][1:3]} - now.keys()  # with it comes all of a group or session that has lost its shell
        lost -= {0, os.getpgrp(), os.getsid(0)}  # never the hub's own, which may have lost its shell too. And 0 stands for no answer
        return now, (new & ours if starting else set()) | behind | lost, alone - behind

    async def last_look(self):
        """Before the CLI is told to end something: as long as it lives, it shows what it has started."""
        if self.alive:
            await asyncio.sleep(self._until - self.STARTS + 0.3 - time.monotonic())  # what was allowed just now has to be there first
            now = await self.look()
            if now and self.proc.pid in now:
                self._last = session.family({self.proc.pid}, now)
                asyncio.get_running_loop().call_later(60, self._last.clear)  # by then a number can be another process's

    async def follow(self):
        """To be awaited before the CLI is told that it may run a command."""
        if now := await self.look():
            self._before, self._until = set(now), time.monotonic() + self.STARTS
            if self._following is None or self._following.done():
                self._following = asyncio.create_task(self._follow())

    async def _follow(self):
        while (starting := time.monotonic() < self._until) or self._commands:
            await asyncio.sleep(0.05 if starting else 1)
            await self.look()

    async def end_commands(self, everything=False):
        """End the commands that the CLI was allowed, or everything that it has started. Returns the names of what still lives then."""
        until, last, self._last = time.monotonic() + self.ENDS, self._last if everything else set(), set()
        while True:
            known = last | self._commands
            now = await self.look()
            if now is None:
                for n in known:
                    with suppress(OSError):
                        os.killpg(n, signal.SIGKILL)
                return self.BLIND
            alive = sorted(session.family(last | self._commands, now) & now.keys() - {self.proc.pid} - session.above(now))
            if not alive:
                return self.BLIND if self._blind else ""
            if time.monotonic() > until:  # it cannot be killed: what `sudo` starts, for one, is another user's
                if not self._stopping:  # a stop that has begun has to name them as well
                    self._commands = set()  # the human is told now, and nobody looks at these any more
                return ", ".join(f"{now[n].name} (process {n})" for n in alive)
            for sig in (signal.SIGSTOP, signal.SIGKILL):  # first they all stand still: a shell would go on with its next command
                for n in alive:
                    with suppress(OSError):
                        os.kill(n, sig)  # shortcut: no grace, as in verify.py. The CLI had the time to end them itself
            await asyncio.sleep(0.05)

    async def stop(self):
        """Return only once the process is gone. Safe to call again, concurrently, and before or during start."""
        if self._stopping is None or self._stopping.cancelled() or (self._stopping.done() and self._stopping.exception()):
            self._stopping = asyncio.ensure_future(self._stop())
        await asyncio.shield(self._stopping)

    async def _stop(self):
        if self._spawn is None:
            return  # nothing was ever spawned
        await asyncio.wait([self._spawn])
        if self._spawn.cancelled() or self._spawn.exception():
            return  # the spawn failed: there is no process
        proc = self.proc = self._spawn.result()
        await self.last_look()
        if proc.returncode is None:
            with suppress(ProcessLookupError):
                proc.terminate()
            try:
                await asyncio.wait_for(proc.wait(), self.TERM_TIMEOUT)
            except TimeoutError:
                with suppress(ProcessLookupError):
                    proc.kill()
                while proc.returncode is None:  # not wait(): in Python 3.13.14, which the app has, that waits for the end of stdout too, and a child of the CLI's may hold it
                    await asyncio.sleep(0.05)
        if self._reader and not self._reader.done():  # a grandchild may hold stdout open: stop reading after a moment
            await asyncio.wait([self._reader], timeout=1)
            self._reader.cancel()
            await asyncio.gather(self._reader, return_exceptions=True)
        if self._following:
            self._following.cancel()
        self.left = await self.end_commands(everything=True)
