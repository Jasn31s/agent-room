"""Provider adapters (ARCHITECTURE §3) and the live-connection gate (M2_PLAN.md, M5_PLAN.md section 3).

A profile's binary must be a simulated CLI under tests/fakes; anything else is refused before a process exists. Only a hub that
the human has started with --live starts the real programs, and then nothing but the two files in PROGRAMS.
"""
import hashlib
import importlib
import os
import re
import sys
from pathlib import Path

from .process import Exact

FAKES = Path(__file__).resolve().parents[2] / "tests" / "fakes"  # the only place a CLI may be launched from
CLASSES = {"claude": ("claude", "ClaudeAdapter"), "codex": ("codex", "CodexAdapter"), "antigravity": ("acp", "AcpAdapter")}
CONFIG_VARS = {"claude": "CLAUDE_CONFIG_DIR", "codex": "CODEX_HOME", "antigravity": None}  # Antigravity has none (§6)
# What --live may start: where the program is in its package for Macs with Apple silicon, and the SHA-256 of that file in the VERSION of
# its adapter. tests.real_programs has tried that version, but as it is for Linux. A new version changes both, after that test.
# shortcut: this one file only. Codex starts others of its package; check those too if a room ever gets a mode that asks less.
PROGRAMS = {"claude": ("claude", "82c0947e258f28cc8531d6d37fb367f06f2731c9bc06368a54038250c34b8d89"),
            "codex": ("vendor/aarch64-apple-darwin/bin/codex", "80203a1d83c9e8ec14ae4089f33adc3cd0d9df1007498cb129f14b2fe811316c")}
GONE = "its earlier conversation is gone; the next start begins a new one"
LOOPBACK = re.compile(r"http://127\.0\.0\.1:[0-9]{1,5}")


def retrying(maker, program, status):
    """What the room is told when a program tries again and again: it does that for minutes, and by itself says nothing."""
    why = {401: f"{maker} does not accept its login or API key. Connect it again under Accounts", 429: f"{maker} says that this account has reached a limit"}
    return f"({why.get(status, f'{maker} does not answer')}. {program} tries again by itself.)"


class LiveProvidersDisabled(Exception):
    """A launch this build refuses. The hub reports it as a failed start, by this class's name."""


class NotTheAcceptedProgram(Exception):
    """What --live does not start. The hub reports it as a failed start, by this class's name; doctor says more."""


def simulated(binary_path) -> str:
    """The real path of the simulated CLI a profile names. Raises for anything that could be a vendor binary."""
    if not isinstance(binary_path, str) or "\0" in binary_path or not os.path.isabs(binary_path):
        raise LiveProvidersDisabled("live providers are disabled in this build")  # a bare name is looked up on PATH
    real = os.path.realpath(binary_path)  # follows every symlink and `..`, so where it points is what is judged
    if os.path.commonpath([real, str(FAKES)]) != str(FAKES) or not os.path.isfile(real):
        raise LiveProvidersDisabled("live providers are disabled in this build")
    return real


def place(home, provider):
    """Where a real program is, and the folder with its settings and login, unless the profile names others. Both are in Agent Room's
    home, which no agent may name (§9). doctor looks in the same places."""
    if provider not in PROGRAMS:
        raise NotTheAcceptedProgram(provider)
    return home / "programs" / provider / PROGRAMS[provider][0], home / "profiles" / provider


def real(provider, path) -> str:
    """The real path of a real program, if it is to the byte the file in PROGRAMS. Raises for any other, before it is started."""
    path = os.path.realpath(path)
    if os.path.isfile(path):
        with open(path, "rb") as program:
            if hashlib.file_digest(program, "sha256").hexdigest() == PROGRAMS[provider][1]:
                return path
    raise NotTheAcceptedProgram(provider)


def real_env(provider, config_dir) -> dict:
    """What a real program gets of the account that the hub runs in, and doctor asks it with the same: the home folder, because macOS
    keeps its login there, and no updates, because the hub accepts one version."""
    kept = {name: os.environ[name] for name in ("PATH", "HOME", "USER", "TMPDIR") if name in os.environ}
    return {**kept, CONFIG_VARS[provider]: config_dir, "DISABLE_UPDATES": "1"}


def command(binary, live) -> list:
    """The simulated CLIs are Python files; a real program is started itself."""
    return [binary] if live else [sys.executable, binary]


# A commit that the human allows leaves the sandbox, and an agent may have written the hook that git would then start.
NO_HOOKS = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.hooksPath", "GIT_CONFIG_VALUE_0": os.devnull}


def child_env(provider, run, config_dir, token, live=False) -> dict:
    """The whole environment of a CLI process: nothing is inherited but PATH (M2_PLAN.md, live-connection gate), or what is in real_env()."""
    if live:
        return {**real_env(provider, config_dir), **NO_HOOKS, "AGENT_ROOM_TOKEN": token}
    env = {"PATH": os.environ.get("PATH", os.defpath), "HOME": str(run / "home"), **NO_HOOKS, "AGENT_ROOM_TOKEN": token}
    if CONFIG_VARS[provider]:
        env[CONFIG_VARS[provider]] = config_dir or str(run / "config")
    return env


def loopback(base_url):
    """The only URL an adapter passes to a CLI is the hub's own, on 127.0.0.1."""
    if not isinstance(base_url, str) or not LOOPBACK.fullmatch(base_url):
        raise LiveProvidersDisabled("the hub's MCP endpoint is not on loopback")


def adapter_for(hub, agent):
    """The hub's adapter_factory: the adapter class for the agent's provider, behind the live-connection gate."""
    config_dir, live = agent["config_dir"], hub.live
    if live:
        program, folder = place(hub.home, agent["provider"])
        binary, config_dir = real(agent["provider"], agent["binary_path"] or program), config_dir or str(folder)
    else:
        binary = simulated(agent["binary_path"])
    run = hub.home / "run" / str(agent["id"])  # scratch HOME and default config dir of this agent's CLI
    for scratch in (run / "home", run / "config"):
        scratch.mkdir(mode=0o700, parents=True, exist_ok=True)
    cwd = hub._workdir(agent)  # by its path: at a first start the worktree is made only after this
    project, repository = hub._project(agent["room_id"])
    if boxed := hub._boxed(agent):  # not in its copy: these programs run git where they are, and there git does what the agent has written
        cwd, repository = Path(os.path.realpath(run)) / "empty", False
        cwd.mkdir(mode=0o700, exist_ok=True)
    if repository or boxed:
        cwd = Exact(cwd)
    module, name = CLASSES[agent["provider"]]
    adapter = getattr(importlib.import_module(f"{__name__}.{module}"), name)
    more = {"repository": project if repository else None} if name == "ClaudeAdapter" else {}
    if name != "AcpAdapter":
        more["choice"] = {**hub.choices.get(agent["id"], {}), "ponytail": hub.level(agent["room_id"])}
    if live:
        more["live"] = True
    return adapter(binary=binary, run=run, config_dir=config_dir, cwd=cwd, **more)
