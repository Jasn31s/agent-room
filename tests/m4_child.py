"""A hub that is killed: tests/m4_verify.py runs it as `python -m tests.m4_child <what> <home> <project>` (AC-4, AC-18).

`start`: an agent's worktree is being made. `tests`: one run waits for approval, one is queued and one runs its tests.
`checkout`: the same, but the running one is still checking its commit out. It says "ready" and waits to be killed.
"""
import asyncio
import os
import sys

if os.environ.get("M4_MUTATION"):  # tests/m4_mutations.py: this hub is changed like the one in the process that started it
    from .m4_mutations import apply
    apply(os.environ["M4_MUTATION"])

from agent_room.fake import FakeAdapter
from agent_room.hub import Hub

from .m4_verify import apart, running, slow


async def main(what, home, project):
    hub = Hub(home, FakeAdapter)
    hub.add_profile("claude", "main")
    hub.lock_provider("claude", "main")
    room = hub.create_room("code", project)
    agent, _ = hub.create_agent(room, "a", "claude", "main")
    if what == "start":
        starting = asyncio.create_task(hub.start_agent(agent))
        while not running(slow()):
            await asyncio.sleep(0.02)
        assert not starting.done()
    else:
        hub.set_commands(room, apart(slow()))
        if what == "tests":  # before the filter is slow, or its own worktree would not get done
            await hub.start_agent(agent)
        await hub.verify(room, "main")
        await hub.verify(room, "main")
        if what == "tests":
            await hub.verify(room, None, agent)
        while not running(slow()) or (what == "tests" and not hub.pending):
            await asyncio.sleep(0.02)
    print("ready", flush=True)
    await asyncio.sleep(60)


asyncio.run(main(*sys.argv[1:])) if __name__ == "__main__" else None
