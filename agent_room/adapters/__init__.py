"""Provider adapters (ARCHITECTURE §3) and the live-connection gate (M2_PLAN.md).

Live provider connections are disabled in this build. A profile's binary must be a simulated CLI
under tests/fakes; anything else is refused before a process exists. No flag and no environment
variable lifts this: turning live mode on is a reviewed code change.
"""
import importlib
import os
import re
from pathlib import Path

from ..verify import _git_dirs
from .process import Exact

FAKES = Path(__file__).resolve().parents[2] / "tests" / "fakes"  # the only place a CLI may be launched from
CLASSES = {"claude": ("claude", "ClaudeAdapter"), "codex": ("codex", "CodexAdapter"), "antigravity": ("acp", "AcpAdapter")}
CONFIG_VARS = {"claude": "CLAUDE_CONFIG_DIR", "codex": "CODEX_HOME", "antigravity": None}  # Antigravity has none (§6)
GONE = "its earlier conversation is gone; the next start begins a new one"
LOOPBACK = re.compile(r"http://127\.0\.0\.1:[0-9]{1,5}")


class LiveProvidersDisabled(Exception):
    """A launch this build refuses. The hub reports it as a failed start, by this class's name."""


def simulated(binary_path) -> str:
    """The real path of the simulated CLI a profile names. Raises for anything that could be a vendor binary."""
    if not isinstance(binary_path, str) or "\0" in binary_path or not os.path.isabs(binary_path):
        raise LiveProvidersDisabled("live providers are disabled in this build")  # a bare name is looked up on PATH
    real = os.path.realpath(binary_path)  # follows every symlink and `..`, so where it points is what is judged
    if os.path.commonpath([real, str(FAKES)]) != str(FAKES) or not os.path.isfile(real):
        raise LiveProvidersDisabled("live providers are disabled in this build")
    return real


def child_env(provider, run, config_dir, token) -> dict:
    """The whole environment of a CLI process: nothing is inherited but PATH (M2_PLAN.md, live-connection gate)."""
    env = {"PATH": os.environ.get("PATH", os.defpath), "HOME": str(run / "home"), "AGENT_ROOM_TOKEN": token}
    if CONFIG_VARS[provider]:
        env[CONFIG_VARS[provider]] = config_dir or str(run / "config")
    return env


def loopback(base_url):
    """The only URL an adapter passes to a CLI is the hub's own, on 127.0.0.1."""
    if not isinstance(base_url, str) or not LOOPBACK.fullmatch(base_url):
        raise LiveProvidersDisabled("the hub's MCP endpoint is not on loopback")


def adapter_for(hub, agent):
    """The hub's adapter_factory: the adapter class for the agent's provider, behind the live-connection gate."""
    binary = simulated(agent["binary_path"])
    run = hub.home / "run" / str(agent["id"])  # scratch HOME and default config dir of this agent's CLI
    for scratch in (run / "home", run / "config"):
        scratch.mkdir(mode=0o700, parents=True, exist_ok=True)
    cwd = hub._workdir(agent)  # by its path: at a first start the worktree is made only after this
    project, repository = hub._project(agent["room_id"])
    if repository:
        cwd = Exact(cwd)
    module, name = CLASSES[agent["provider"]]
    adapter = getattr(importlib.import_module(f"{__name__}.{module}"), name)
    # What Claude's sandbox leaves open: the git folder that all worktrees share. A folder without one is not to get one.
    git = {"git": str(_git_dirs(project)[1] if repository else Path(cwd) / ".git")} if name == "ClaudeAdapter" else {}
    return adapter(binary=binary, run=run, config_dir=agent["config_dir"], cwd=cwd, **git)
