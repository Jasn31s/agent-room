"""The processes of this computer, and what belongs together among them. And a way to kill every live process of a session:
kill_all(), and `python -I session.py <session>`.

A signal to a command's process group does not reach all that it has started: GNU `timeout` makes a group of its own, and so
does bash with `set -m`. This is a program, too, because the hub can be gone when it is needed (verify.py, WATCHED). It does
the same on Linux and macOS: `ps` only lists the processes, and getsid() tells whose they are.
"""
import os
import shutil
import signal
import subprocess
import sys
import time
from contextlib import suppress
from functools import cache
from pathlib import Path
from typing import NamedTuple

PROC = "/proc"  # a Mac has none


class Process(NamedTuple):
    parent: int   # 1, or another that takes in orphans, once the one that started it has gone
    group: int    # the number of the process that began the group, also when that one has gone. No new process gets the number meanwhile
    session: int  # the same for the session
    name: str


def processes():
    """Every live process by its number. Raises if `ps` does not run, or says what nobody can read."""
    # An -o for each column: what follows a `=` is a header up to the end of the argument, says POSIX.
    columns = ("pid=", "ppid=", "pgid=", "stat=", "comm=")
    lines = subprocess.run(["ps", "-ax", *(word for column in columns for word in ("-o", column))], stdout=subprocess.PIPE,
                           text=True, errors="replace", check=True, timeout=10).stdout.splitlines()
    found = {}
    for pid, parent, group, state, *name in (line.split(None, 4) for line in lines):
        if "Z" in state or "E" in state:  # dead, or on macOS on its way out
            continue
        try:
            session = os.getsid(int(pid))
        except ProcessLookupError:  # it has gone
            continue
        except OSError:  # POSIX lets a system keep that to itself
            session = 0
        found[int(pid)] = Process(int(parent), int(group), session, os.path.basename(name[0].strip()) if name else "?")
    return found


def family(numbers, now):
    """These processes, groups and sessions, and all that they have started, as far as `now`, a list from processes(), shows it."""
    ours = set(numbers)
    while more := {n for n, process in now.items() if n not in ours and not ours.isdisjoint(process[:3])}:
        ours |= more
    return ours


def above(now):
    """This process, and those that it comes from."""
    found, n = set(), os.getpid()
    while n in now and n not in found:
        found.add(n)
        n = now[n].parent
    return found


@cache
def heir():
    """The process that takes in those whose parent has gone. On a Mac that is number 1, on Linux it can be another: so this tries it out."""
    trial = "import os, time; old = os.getpid(); os.fork() and os._exit(0)\nwhile os.getppid() == old: time.sleep(0.01)\nprint(os.getppid())"
    return int(subprocess.run([sys.executable, "-I", "-c", trial], stdout=subprocess.PIPE, check=True, timeout=10).stdout)


def orphans(numbers, now):
    """Those of these processes whose parent has gone."""
    return {n for n in numbers if now[n].parent == heir()}


def within(folder, numbers):
    """Those of these processes that work in this folder or below it. Raises if that cannot be asked."""
    if not numbers:
        return set()
    places = {}
    if os.path.isdir(PROC):
        for n in numbers:
            with suppress(OSError):  # it has gone, or is another user's
                places[n] = os.readlink(f"{PROC}/{n}/cwd")
    else:
        asked = [shutil.which("lsof") or "/usr/sbin/lsof", "-w", "-a", "-d", "cwd", "-Fn", "-p", ",".join(map(str, (os.getpid(), *numbers)))]
        for line in subprocess.run(asked, stdout=subprocess.PIPE, text=True, errors="replace", timeout=10).stdout.splitlines():
            if line[:1] == "p":  # a line for the process, and then one for its folder
                n = int(line[1:])
            elif line[:1] == "n":
                places[n] = line[1:]
        if os.getpid() not in places:  # its exit status does not tell: that is the same if one of them has only gone
            raise OSError("`lsof` does not say where a process works")

    def same(path):  # compared as a file, because a Mac takes `Code` and `code` for the same
        with suppress(OSError):
            return os.path.samefile(path, folder)

    return {n for n in numbers if n in places and any(map(same, (places[n], *Path(places[n]).parents)))}


def kill_all(session):
    """What is killed may just have started another process, so this looks again until there is none."""
    for _ in range(100):  # one that cannot be killed must not keep the hub waiting for ever
        found = False
        for pid, process in processes().items():
            if process.session == session and pid != os.getpid():
                with suppress(OSError):  # it has gone, or is another user's
                    os.kill(pid, signal.SIGKILL)
                    found = True
        if not found:
            return
        time.sleep(0.01)


if __name__ == "__main__":
    kill_all(int(sys.argv[1]))
