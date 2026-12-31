"""Try the page by hand, with simulated agents that follow a script (M3_PLAN.md, step 6).

    uv run --locked python -m tests.m3_demo

The Mac app has it in its File menu. It prepares a temporary home and runs the program itself on it, `python -m agent_room`. That home is gone when it ends.
In a git project of your own the branches of its agents stay.
"""
import asyncio
import os
import sys
import tempfile
from pathlib import Path

from agent_room.__main__ import main
from agent_room.adapters import FAKES, adapter_for
from agent_room.hub import Hub

from .m2_util import FAKE, scenario, substitutions, write_scenario

AGENTS = {"a": ("claude", "e2e"), "b": ("codex", "e2e"), "c": ("antigravity", "interrupt", "turn")}
STEPS = """Three simulated agents wait in the room "demo". They follow a script and understand nothing you write.
Whatever you make here is gone when the demo ends.

  1. Wake up a, b and c: click a face in the middle, or an agent and then Start.
  2. Send "Build the parser." (exactly that) to a only: untick b and c. a asks b for a review.
  3. b asks to run pytest: Allow. a then asks to push: Deny.
  4. Open the reasoning that a and b shared.
  5. Send anything to c only. It asks to run a command: leave that, and press Interrupt (click c if you do not see it).
  6. Send anything to c again. It answers.
  7. Choose Developer at the foot of the sidebar. Open hello.sh in the list of files, change it, and save it. Then press Open a terminal
     and type: sh hello.sh

Any other answer or message is not in the script, and that simulated CLI exits: the page says so.
To begin again, quit and start the demo once more.
In a git project of your own the branches of its agents stay."""


async def prepare(home):
    hub = Hub(home, adapter_for)
    for provider, fake in FAKE.items():
        hub.add_profile(provider, "simulated", binary_path=str(FAKES / fake))
        hub.lock_provider(provider, "simulated")
    project = Path(home).parent / "project"  # not the home itself, which no editor opens
    project.mkdir()
    (project / "hello.sh").write_text('# Change the next line and save. Then type in the terminal:  sh hello.sh\necho "Hello from Agent Room"\n')
    room = hub.create_room("demo", str(project), 10)
    for name, (provider, *parts) in AGENTS.items():
        agent_id, _ = hub.create_agent(room, name, provider, "simulated", "strict")
        write_scenario(hub.home / "run" / str(agent_id) / "home",
                       scenario(provider, ["start", *parts], substitutions(provider, "strict")))
    await hub.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as home:
        os.environ["AGENT_ROOM_HOME"] = str(Path(home) / "hub")
        asyncio.run(prepare(os.environ["AGENT_ROOM_HOME"]))
        print(STEPS + "\n", flush=True)
        asyncio.run(main(app=sys.argv[1:] == ["--app"]))
