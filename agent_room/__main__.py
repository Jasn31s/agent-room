"""Run Agent Room: `uv run --locked python -m agent_room` (ARCHITECTURE §11).

It keeps its data in AGENT_ROOM_HOME (default ~/.agent-room) and prints the address of the page.
"""
import asyncio
import os
import signal
import sys
from contextlib import suppress

from .adapters import adapter_for
from .hub import Hub, HubError
from .server import serve


async def main():
    hub = Hub(os.environ.get("AGENT_ROOM_HOME") or "~/.agent-room", adapter_for)
    server, serving = await serve(hub)
    quit_, loop = asyncio.Event(), asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):  # after serve(): instead of uvicorn's own handlers
        loop.add_signal_handler(sig, quit_.set)

    def address():
        print(f"\nOpen this address. It works once:\n\n  {server.ui.invite()}\n", flush=True)

    def enter():
        if os.read(0, 4096):
            address()
        else:
            loop.remove_reader(0)  # end of input

    print("Agent Room. Live providers are disabled in this build: only simulated CLIs can start.\n"
          "Enter prints another address. Ctrl-C stops every agent and quits.", flush=True)
    address()
    with suppress(OSError):  # no terminal to read from
        loop.add_reader(0, enter)
    while True:
        await quit_.wait()
        quit_.clear()
        print("Stopping every agent...", flush=True)
        try:
            await hub.close()
            break
        except HubError as e:
            print(f"{e}\nPress Ctrl-C to try again.", flush=True)
    server.should_exit = True
    await serving


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except HubError as e:
        sys.exit(str(e))
