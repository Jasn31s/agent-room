"""Helpers of the M2 suites: compose a fake CLI's scenario from fixtures, and a hub with simulated profiles."""
import json
import re
from pathlib import Path

from agent_room.adapters import FAKES, adapter_for

from .util import ServerCase

FIXTURES = Path(__file__).parent / "fixtures"
DIRS = {"claude": "claude", "codex": "codex", "antigravity": "acp"}
FAKE = {"claude": "fake_claude.py", "codex": "fake_codex.py", "antigravity": "fake_acp.py"}
VERSIONS = {"claude": "2.1.358", "codex": "0.180.0", "antigravity": 1}
UUID = {"$re": "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"}
ENVELOPE = {"$re": '(?s)<room-message id="m_[0-9]+" from="[^"]+" role="[^"]+" at="[^"]+">\n.*\n</room-message>'}
TOLD = r"PONYTAIL MODE CHANGED[^\0]*?\n\n"  # before the first message after a restart: an old conversation goes on with the rules that it began with
PLACEHOLDER = re.compile(r"@([a-z_]+)@")


def substitutions(provider, mode, resume=None, **overrides):
    """What a fixture's @placeholders@ stand for, for one provider and mode. The mode's expected
    settings come from the fixture's modes.json, not from the adapter."""
    m = json.loads((FIXTURES / DIRS[provider] / "modes.json").read_text())[mode]
    if provider == "claude":
        subs = {"session_flag": "--resume" if resume else "--session-id", "session_arg": resume or UUID,
                "permission_mode": m["permission_mode"], "settings": {"$json": m["settings"]}, "tools": m["tools"],
                "reported": m["reported"], "reported_mode": m["reported"], "gate_answer": "success"}
    elif provider == "codex":
        subs = {"sandbox": m["sandbox"], "reported_policy": "on-request", "reported_reviewer": "user",
                "reported_sandbox": m["reported"], "thread_id": resume or "thr_demo"}
    else:
        subs = {"mode_id": m["mode_id"], "reported_mode": m["mode_id"], "session_id": resume or "sess_demo"}
    return subs | {"version": VERSIONS[provider], "protocol": VERSIONS[provider], "text": {"$re": f"(?s)({TOLD})?{ENVELOPE['$re'][4:]}"} if resume else ENVELOPE} | overrides


def substitute(value, subs):
    if isinstance(value, dict):
        return {k: substitute(v, subs) for k, v in value.items()}
    if isinstance(value, list):
        out = []
        for item in value:
            whole = isinstance(item, str) and PLACEHOLDER.fullmatch(item)
            if whole and isinstance(subs.get(whole[1]), list):
                out.extend(subs[whole[1]])  # a list placeholder in a list is spliced in
            else:
                out.append(substitute(item, subs))
        return out
    if isinstance(value, str):
        whole = PLACEHOLDER.fullmatch(value)
        if whole and whole[1] in subs:
            return subs[whole[1]]
        return PLACEHOLDER.sub(lambda m: str(subs[m[1]]) if m[1] in subs else m[0], value)
    return value


def scenario(provider, parts, subs):
    """Fixture names, (name, start, stop) slices of a fixture's steps, and inline steps, with the placeholders filled in."""
    steps = []
    for part in parts:
        if isinstance(part, (str, tuple)):
            name, *cut = (part,) if isinstance(part, str) else part
            lines = [json.loads(line) for line in (FIXTURES / DIRS[provider] / f"{name}.jsonl").read_text().splitlines()]
            steps += lines[:1] + lines[1:][slice(*cut)] if cut else lines  # the provenance line always comes along
        else:
            steps.append(part)
    return [substitute(step, subs) for step in steps]


def write_scenario(home: Path, steps):
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    (home / "scenario.jsonl").write_text("\n".join(json.dumps(s) for s in steps) + "\n")
    (home / "report.json").unlink(missing_ok=True)


class M2Case(ServerCase):
    """A hub with the real adapters and one simulated profile per provider, locked; room `demo`; MCP over HTTP."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.hub.adapter_factory = self.make
        self.made = {}
        for provider, fake in FAKE.items():
            config = Path(self.dir) / f"config-{provider}"
            config.mkdir()
            self.hub.add_profile(provider, "sim", config_dir=str(config), binary_path=str(FAKES / fake))
            self.hub.lock_provider(provider, "sim")

    def make(self, hub, agent):
        adapter = adapter_for(hub, agent)
        self.made[agent["name"]] = adapter
        return adapter

    def home(self, agent_id):
        return self.hub.home / "run" / str(agent_id) / "home"

    def script(self, agent_id, *parts, mode=None, resume=None, **overrides):
        """The scenario of the agent's next launch. It resumes the agent's session, if it has one, as the hub will."""
        a = self.hub.agent(agent_id)
        resume = resume or a["provider_session_id"]
        steps = scenario(a["provider"], ["resume" if resume and a["provider"] != "claude" else "start", *parts],
                         substitutions(a["provider"], mode or a["permission_mode"], resume, **overrides))
        write_scenario(self.home(agent_id), steps)
        return steps

    async def launch(self, name, provider, *parts, mode="strict", start=True, **overrides):
        agent_id, _ = self.hub.create_agent(self.room, name, provider, "sim", mode)
        self.script(agent_id, *parts, **overrides)
        if start:
            await self.hub.start_agent(agent_id)
        return agent_id

    def report(self, agent_id):
        path = self.home(agent_id) / "report.json"
        return json.loads(path.read_text()) if path.exists() else None

    def steps(self, agent_id):
        return len((self.home(agent_id) / "scenario.jsonl").read_text().splitlines())

    def failures(self, agent_id):
        return (self.report(agent_id) or {}).get("failures")
