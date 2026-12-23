"""Kills every live process of a session: kill_all(), and `python -I session.py <session>`.

A signal to a command's process group does not reach all that it has started: GNU `timeout` makes a group of its own, and so
does bash with `set -m`. This is a program, too, because the hub can be gone when it is needed (verify.py, WATCHED). It does
the same on Linux and macOS: `ps` only lists the processes, and getsid() tells whose they are.
"""
import os
import signal
import subprocess
import sys
import time


def kill_all(session):
    """What is killed may just have started another process, so this looks again until there is none."""
    for _ in range(100):  # one that cannot be killed must not keep the hub waiting for ever
        found = False
        # An -o for each column: what follows a `=` is a header up to the end of the argument, says POSIX.
        for line in subprocess.run(["ps", "-ax", "-o", "pid=", "-o", "stat="], stdout=subprocess.PIPE, text=True, check=True).stdout.splitlines():
            pid, state = line.split()
            try:
                if os.getsid(int(pid)) == session and int(pid) != os.getpid() and not state.startswith("Z"):
                    os.kill(int(pid), signal.SIGKILL)
                    found = True
            except OSError:  # it has gone, or is another user's
                pass
        if not found:
            return
        time.sleep(0.01)


if __name__ == "__main__":
    kill_all(int(sys.argv[1]))
