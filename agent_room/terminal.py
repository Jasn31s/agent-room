"""A terminal of the human's: their login shell, in a pty that the hub holds (ARCHITECTURE §9). It knows nothing of the hub.

Its shell runs like a command of the verifier's, in a session of its own with a watcher beside it. So everything in that session ends
with it, whichever comes first: the shell exits, the human closes the terminal, or the hub ends, however that came about.
"""
import asyncio
import codecs
import os
import re
import sys
import termios
from contextlib import suppress

from . import verify as git

MODE = re.compile(r"\x1b\[\?(\d{1,4}(?:;\d{1,4}){0,9})([hl])")  # a program switches something on or off in the terminal
KEEP = 1 << 18                # characters of what it printed that are kept, for a page that is loaded again
CHUNK, PAUSE = 1 << 16, 0.02  # bytes taken at a time, and seconds until the next. A program that prints more waits, and not the hub
TYPED = 1 << 20               # bytes, typed or pasted, that wait for the program to read them
GRACE = 1                     # second for the shell to save its history once the terminal is closed
PASSED_ON = ("HOME", "USER", "LOGNAME", "TMPDIR", "SSH_AUTH_SOCK", "LANG", "LC_ALL")  # not LC_CTYPE: Python sets that itself
# In the new session: the pty becomes its terminal, and the login shell takes this process's place. Python ignores two signals, and
# the shell would go on ignoring them.
BEGIN = """import fcntl, os, signal, sys, termios
tty, shell = int(sys.argv[1]), sys.argv[2]
fcntl.ioctl(tty, termios.TIOCSCTTY, 0)
for n in range(3): os.dup2(tty, n)
os.close(tty)
for sig in signal.SIGPIPE, signal.SIGXFSZ: signal.signal(sig, signal.SIG_DFL)
os.execv(shell, ["-" + os.path.basename(shell)])"""


def login():
    """The human's shell and what it gets as its environment: what a new window of the system's own terminal gives it, however
    the hub was started. The rest is in the shell's own files."""
    shell = os.environ.get("SHELL") or "/bin/sh"
    return shell, {"LANG": "en_US.UTF-8", **{name: os.environ[name] for name in PASSED_ON if name in os.environ}, "SHELL": shell,
                   "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "TERM": "xterm-256color", "COLORTERM": "truecolor"}


class Terminal:
    """`changed()` is called when it has printed something or ended. What it printed is counted in characters from its beginning."""

    def __init__(self, rows, cols, changed):
        self.room_id = self.task = None  # for the hub: where it was opened, and its run()
        self.changed, self.loop = changed, asyncio.get_running_loop()
        self.kept, self.start, self.code = "", 0, None  # the end of what it printed, where that begins, and how the shell ended
        self.modes = {}  # number -> h or l: what was switched in the part that is not kept
        self.unsent, self.decoder = b"", codecs.getincrementaldecoder("utf-8")("replace")
        self.master, self.slave = os.openpty()  # both are held, so that nothing is lost while no program has it open
        os.fchmod(self.slave, 0)  # nobody can open it by its name: there an agent could read what the human types, and reading is not asked for.
        # shortcut: a program that tries all the time can be faster than this line; the kernel would have to make the pty closed
        os.set_blocking(self.master, False)
        self.resize(rows, cols)

    async def run(self, folder):
        """The life of its shell. To cancel this is to close the terminal, and then too it returns once everything in it has ended."""
        self._listen()
        shell, env = login()
        running = asyncio.ensure_future(git._execute([sys.executable, "-I", "-c", BEGIN, str(self.slave), shell], env, folder, fds=(self.slave,)))
        try:
            await asyncio.wait([running])
        finally:
            await git._whole(self._end(running))

    async def _end(self, running):
        if running.done():
            self._take(KEEP)  # more than a pty holds
        self.loop.remove_reader(self.master)
        self.loop.remove_writer(self.master)
        os.close(self.master)  # hangs up, as closing a window does
        self.master = None
        await asyncio.wait([running], timeout=GRACE)
        running.cancel()
        await asyncio.wait([running])
        os.close(self.slave)
        failure = None if running.cancelled() else running.exception()
        self.code, tail = (-1, None) if running.cancelled() or failure else running.result()
        said = f"Agent Room could not start the shell: {failure}" if failure else tail and tail.kept.decode(errors="replace")
        self._print(said or "")

    # ---- what it prints ----------------------------------------------------------------------

    def _listen(self):
        if self.master is not None:
            self.loop.add_reader(self.master, self._read)

    def _read(self):
        self.loop.remove_reader(self.master)
        self.loop.call_later(PAUSE, self._listen)
        self._take(CHUNK)

    def _take(self, most):
        data = b""
        with suppress(OSError):  # there is no more for now
            while len(data) < most and (more := os.read(self.master, CHUNK)):  # nothing: on a Mac, once the shell has exited
                data += more
        self._print(self.decoder.decode(data))

    def _print(self, text):
        self.kept += text
        if (over := len(self.kept) - KEEP) > 0:  # from a new line on, if one is near: a cut could be in the middle of a control sequence
            over = self.kept.find("\n", over, over + 4096) + 1 or over
            for numbers, on in MODE.findall(self.kept, 0, over):
                self.modes.update(dict.fromkeys(numbers.split(";"), on))
            self.kept, self.start = self.kept[over:], self.start + over
        self.changed()

    def since(self, at):
        """What it has printed from `at` on, as far as it is kept, and where that begins."""
        if at >= self.start:
            return at, self.kept[at - self.start:]
        modes = "".join(f"\x1b[?{number}{on}" for number, on in self.modes.items())  # what a program has set still counts, such as how it wants a paste
        return self.start - len(modes), modes + self.kept

    # ---- what the human does -----------------------------------------------------------------

    def type(self, text):
        if len(self.unsent) + len(text) > TYPED:
            raise git.GitError("the program in this terminal does not read what you type")
        self.unsent += text.encode(errors="replace")
        self._write()

    def _write(self):
        try:
            self.unsent = self.unsent[os.write(self.master, self.unsent):]
        except BlockingIOError:
            pass
        except OSError:  # on a Mac, once the shell has exited: nobody reads this any more
            self.unsent = b""
        if self.unsent:
            self.loop.add_writer(self.master, self._write)
        else:
            self.loop.remove_writer(self.master)

    def resize(self, rows, cols):
        with suppress(termios.error):  # as above
            termios.tcsetwinsize(self.master, (rows, cols))
