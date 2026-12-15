"""Leave behind what only a crash leaves: a running agent, a pending approval, queued messages.

Run by tests/test_hub.py as `python -m tests.crash_child <home>`. It prints one JSON line and dies
with no cleanup, so the kernel releases the home lock, not close().
"""
import asyncio
import json
import os
import sys

from agent_room.fake import FakeAdapter
from agent_room.hub import Hub
from agent_room.server import serve


async def main(home):
    hub = Hub(home, FakeAdapter)
    await serve(hub)
    for provider in ("claude", "codex"):
        hub.add_profile(provider, "main")
        hub.lock_provider(provider, "main")
    room = hub.create_room("demo", home)
    a, _ = hub.create_agent(room, "a", "claude", "main")
    b, _ = hub.create_agent(room, "b", "codex", "main")
    _, desk_token = hub.create_agent(room, "desk", "codex", "main", kind="attached")
    await hub.start_agent(a)
    await hub.start_agent(b)
    session_b = hub.agent(b)["provider_session_id"]
    await hub.stop_agent(b)
    for text in ("first", "second"):
        await hub.post(room, None, ["b", "desk"], text)
    waiter = asyncio.create_task(hub.request_permission(a, "Bash", {"command": "make"}))
    await asyncio.sleep(0.05)
    print(json.dumps({"b": b, "session_b": session_b, "desk_token": desk_token,
                      "old_token": hub.adapters[a].token, "pending": len(hub.pending),
                      "waiter_done": waiter.done()}), flush=True)
    os._exit(1)


asyncio.run(main(sys.argv[1]))
