"""Run Agent Room: `uv run --locked python -m agent_room` (ARCHITECTURE §11).

    python -m agent_room            only simulated agents can start
    python -m agent_room --live     the real Claude Code and Codex, for this one run (M5_PLAN.md, section 3)
    python -m agent_room doctor     whether they are ready for that
    python -m agent_room --app      for the Mac app (app/main.js): as without it, and the end of its input is the end of the app, so it quits

It keeps its data in AGENT_ROOM_HOME (default ~/.agent-room) and prints the address of the page.
"""
import asyncio
import os
import signal
import sys
from contextlib import suppress
from pathlib import Path

from sse_starlette.sse import AppStatus

from .adapters import adapter_for
from .doctor import ADMINISTRATOR, administrator, doctor
from .hub import Hub, HubError
from .server import serve


def home():
    return Path(os.path.abspath(os.path.expanduser(os.environ.get("AGENT_ROOM_HOME") or "~/.agent-room")))


def say(text):
    with suppress(OSError):  # the app has gone, so nobody reads it: that must not keep the agents from being stopped
        print(text, flush=True)


async def main(live=False, app=False):
    hub = Hub(home(), adapter_for, live)
    server, serving = await serve(hub)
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

    say("Agent Room. " + ("The real Claude Code and Codex are ON until you quit. They use your plan, and start when you press Start."
                          if live else "Only simulated agents can start. Live ones are off.") + "\n"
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
    if sys.argv[1:] not in ([], ["--live"], ["--app"], ["doctor"]):
        sys.exit("Usage: python -m agent_room [--live | doctor]")
    if sys.argv[1:] == ["--live"] and administrator():
        sys.exit(ADMINISTRATOR)
    try:
        if sys.argv[1:] == ["doctor"]:
            sys.exit(doctor(home()))
        asyncio.run(main(live=sys.argv[1:] == ["--live"], app=sys.argv[1:] == ["--app"]))
    except HubError as e:
        sys.exit(str(e))
