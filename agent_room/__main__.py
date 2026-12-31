"""Run Agent Room: `uv run --locked python -m agent_room` (ARCHITECTURE §11).

    python -m agent_room            only simulated agents can start
    python -m agent_room --live     the real Claude Code and Codex, for this one run (M5_PLAN.md, section 3)
    python -m agent_room doctor     whether they are ready for that
    python -m agent_room --app      for the Mac app (app/main.js): as without it, and the end of its input is the end of the app, so it quits
    python -m agent_room --app --live claude codex   the same with the real programs, when the human has turned them on in the app. It names those that
                                they have signed in to: their accounts are approved

It keeps its data in AGENT_ROOM_HOME (default ~/.agent-room) and prints the address of the page.
"""
import asyncio
import os
import signal
import subprocess
import sys
import tempfile
from contextlib import suppress
from pathlib import Path

from sse_starlette.sse import AppStatus

from . import fence
from .adapters import PROGRAMS, adapter_for
from .doctor import ADMINISTRATOR, FOR_THE_APP, administrator, approve, doctor, for_the_app
from .hub import Hub, HubError
from .server import serve


def home():
    return Path(os.path.abspath(os.path.expanduser(os.environ.get("AGENT_ROOM_HOME") or "~/.agent-room")))


def path():
    """Where the human's own shell looks for programs. An app that is opened from Finder gets only the system's folders."""
    with suppress(OSError, subprocess.TimeoutExpired), tempfile.TemporaryFile() as out:  # not a pipe: what its files leave running would hold it open
        subprocess.run([os.environ.get("SHELL") or "/bin/sh", "-ilc", r'printf "\0%s\0" "$PATH"'], stdin=subprocess.DEVNULL,
                       stdout=out, stderr=subprocess.DEVNULL, start_new_session=True, timeout=5)
        out.seek(0)
        if len(said := out.read().split(b"\0")) == 3 and said[1]:
            return os.fsdecode(said[1])
    return os.environ.get("PATH", os.defpath)


def say(text):
    with suppress(OSError):  # the app has gone, so nobody reads it: that must not keep the agents from being stopped
        print(text, flush=True)


async def main(live=False, app=False, accounts=()):
    alone = (live or app) and administrator()
    hub = Hub(home(), adapter_for, live, only_turbo=alone)
    for provider in accounts:
        with suppress(HubError):  # an agent that a crash has left holds the old one: then the human approves this one on the page
            approve(hub, provider)
    server, serving = await serve(hub)
    if fence.MAC:
        hub.try_wall()  # so that it is known what the human can choose
    quit_, loop = asyncio.Event(), asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):  # after serve(): instead of uvicorn's own handlers
        loop.add_signal_handler(sig, quit_.set)

    def address():
        say(f"\nOpen this address. It works once:\n\n  {server.ui.invite()}\n")

    def enter():
        if os.read(0, 4096):
            address()
        else:
            loop.remove_reader(0)  # end of input
            if app:
                quit_.set()

    say("Agent Room. " + ("The real Claude Code and Codex are ON until you quit. They use the login that you have given them: with an API key every "
                          "call costs money. They start when you press Start."
                          if live else "Only simulated agents can start. Live ones are off.") + "\n" + (f"{ADMINISTRATOR}\n" if hub.only_turbo else "") +
        "Enter prints another address. Ctrl-C stops every agent and quits.")
    address()
    try:
        loop.add_reader(0, enter)
    except OSError:  # no terminal to read from
        if app:  # it would not notice that the app has gone
            raise
    while True:
        await quit_.wait()
        quit_.clear()
        say("Stopping every agent...")
        try:
            await hub.close()
            break
        except HubError as e:
            say(f"{e}\nPress Ctrl-C to try again.")
            if app:  # nobody can
                loop.call_later(5, quit_.set)
    AppStatus.should_exit = True  # ends the streams of attached sessions. By itself it looks for uvicorn's signal handler, which is not there
    server.should_exit = True
    await serving


if __name__ == "__main__":
    args = sys.argv[1:]
    accounts = args[2:] if args[:2] == ["--app", "--live"] and PROGRAMS.keys() >= {*args[2:]} else []
    if args[:len(args) - len(accounts)] not in ([], ["--live"], ["--app"], ["--app", "--live"], ["doctor"], *FOR_THE_APP):
        sys.exit("Usage: python -m agent_room [--live | doctor]")
    live, app = "--live" in args, "--app" in args
    try:
        if args == ["doctor"]:
            sys.exit(doctor(home()))
        if args in FOR_THE_APP:
            sys.exit(print(for_the_app(home(), *args)))
        # Without what begins in the folder that a program is in ("", ".", "node_modules/.bin"): that folder can be an agent's.
        there = path() if app else os.environ.get("PATH", os.defpath)
        os.environ["PATH"] = ":".join(filter(os.path.isabs, there.split(":"))) or os.defpath
        asyncio.run(main(live, app, accounts))
    except HubError as e:
        sys.exit(str(e))
