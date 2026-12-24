"""One CLI child process speaking JSON lines over stdio (ARCHITECTURE §3)."""
import asyncio
import json
import logging
from contextlib import suppress

log = logging.getLogger("agent_room")

# For an Exact folder the process looks for itself where it is, once it is there and nobody can move it any more.
ENTER = 'cd -P -- "$0" && [ "$(pwd -P)" = "$0" ] && unset OLDPWD && exec "$@"'


class Exact(str):
    """A folder that a process may start in only if no link has led it there: agents can swap theirs for one at any moment."""


class NotRunning(ConnectionError):
    """Raised before anything is written: the CLI cannot have received the line."""


class Child:
    """Spawn from an explicit argv and environment; read and write JSON lines; stop for certain.

    `on_message(dict | None)` gets each line read, None for one that is malformed or too long.
    `on_exit(returncode)` is called once stdout ends, unless the read was cancelled.
    """

    TERM_TIMEOUT = 5.0     # seconds between terminate and kill
    MAX_LINE = 1 << 20     # bytes; a longer line is dropped whole and reported as one malformed line

    def __init__(self, argv, env, cwd, on_message, on_exit):
        self.argv, self.env, self.cwd = list(argv), env, cwd
        self.on_message, self.on_exit = on_message, on_exit
        self.proc = self._spawn = self._reader = self._stopping = None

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
        proc = self._spawn.result()
        if proc.returncode is None:
            with suppress(ProcessLookupError):
                proc.terminate()
            try:
                await asyncio.wait_for(proc.wait(), self.TERM_TIMEOUT)
            except TimeoutError:
                with suppress(ProcessLookupError):
                    proc.kill()
                await proc.wait()
        if self._reader and not self._reader.done():  # a grandchild may hold stdout open: stop reading after a moment
            await asyncio.wait([self._reader], timeout=1)
            self._reader.cancel()
            await asyncio.gather(self._reader, return_exceptions=True)
