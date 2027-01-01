"""The real Claude Code and the real Codex with the hub's own code, offline: every row of M5_FIXES_PLAN.md (D3), and A11 of ARCHITECTURE §3.1.

    python -m tests.real_programs fetch FOLDER       # with a network: downloads both programs, starts neither
    python -m tests.real_programs FOLDER             # every row, in about two minutes
    python -m tests.real_programs FOLDER A6 C1       # some rows

The other tests see only that the hub sends a setting. This one sees that it works. A row is played with the code as it is, and
then without its correction, which a case of tests/m5_mutations.py takes away, each time in a process of its own. What was seen
has to be exactly what stands above the function that plays it. So a chat that does not start shows no fault, and neither does a
wait that comes to its end.

The programs run in a space that Linux closes without root (`unshare`): without a network, without this computer's logins, settings
and temporary files, and nothing goes on when it ends. They get made-up logins, and a stand-in answers for both models. It looks
at the login of every request, and one that is not made up ends the whole run. This is the one exception to M2's AC-11, which the
owner allowed on 24 December 2026.

It needs git, bubblewrap and socat. Exit status 0: every row is as wanted, 1: one is not, 2: no program was started.
"""
import asyncio
import base64
import fcntl
import hashlib
import http.server
import json
import os
import platform
import re
import shutil
import socket
import struct
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from pathlib import Path

from . import m4_mutations, m5_mutations

D_CASES = [  # rows that only this file plays
    ("D1a", "adapters.codex", '**({"skills": {"config": skills}} if skills else {}),', ""),
    ("D1c", "adapters.codex", 'others = {name: {"enabled": False} for name in theirs if name != "room"}', "others = {}"),
    ("D1d", "adapters.claude", '"disableAllHooks": True, ', ""),
    ("D1e", "adapters.claude", ', "includeGitInstructions": False', ""),
    ("D2a", "adapters.codex", "**self.brain, ", ""),
    ("D3a", "adapters.codex", "elif not await taken:", "elif False:"),
    ("D4a", "hub", "if note.strip() and (", "if False and ("),
    ("D5a", "adapters.claude", 'block.get("type") == "text" and', "False and"),
    ("D5b", "adapters.claude", 'message["result"] != self.said[1]:', "True:"),
    ("D5c", "adapters.codex", 'if kind == "agentMessage":', "if False:"),
    ("D6a", "adapters.codex", '"item/completed", "error"):', '"item/completed"):'),
    ("D6b", "adapters.claude", 'under Accounts", text) if failed', 'under Accounts", text) if False'),
    ("D6c", "adapters.codex", 'answer["detail"] if "detail" in answer else ', ""),
    ("D7a", "adapters.codex", "if k not in IDS} | why)", "if k not in IDS})"),
    ("D7b", "web", 'if tool == "commandExecution":', "if False:"),
    ("D8a", "adapters.codex", 'if resume_id and not {"model", "effort"} & self.choice.keys():', "if False:"),
    ("D8b", "adapters.claude", "if resume_id and not self.named:", "if False:"),
    ("D8c", "hub", 'None if a["provider_session_id"] else ', ""),
    ("D1b", "adapters.codex", '**({"environments": []} if self.boxed else {})', ""),
]
if os.environ.get("M5_CASE"):  # this process plays without a correction: it goes before the adapters are imported
    m4_mutations.CASES[:0] = D_CASES + m5_mutations.CASES  # before its own: some of those have the same names
    m4_mutations.apply(os.environ["M5_CASE"])

from agent_room import adapters, fence, web
from agent_room.adapters import claude, codex
from agent_room.adapters.process import Child
from agent_room.hub import MODES, Hub, HubError
from agent_room.server import BearerAuth, serve

ROOT = Path(__file__).resolve().parents[1]
MADE = Path("/mnt")  # in the closed space a folder in memory, for all that is made there
PATH = "/usr/local/bin:/usr/bin:/bin"  # in there: nothing that this user has put on the way
ANOTHER_LOGIN = 9    # the exit status of a play that got one
PLAYS = []           # (the function that plays a row, what is wanted, {case: the fault})


def unsigned(*parts):
    """A login like the one that Codex keeps for a ChatGPT account."""
    return ".".join(base64.urlsafe_b64encode(json.dumps(part).encode()).decode().rstrip("=") for part in parts)


LOGINS = {"claude": "sk-ant-oat01-made-up", "codex": "sk-made-up", "chatgpt": unsigned({"alg": "none"}, {
    "exp": 4102444800, "https://api.openai.com/auth": {"chatgpt_plan_type": "plus", "chatgpt_account_id": "x"}}, "x")}


class Model(http.server.BaseHTTPRequestHandler):
    """Stands in for both models, and answers as they do: the head at once, then a piece at a time."""

    protocol_version = "HTTP/1.1"
    world = None

    def log_message(self, *_):
        pass

    def parse_request(self):
        """Every request comes through here, whatever it is for."""
        fine = super().parse_request()
        if fine and {self.headers.get(name, "").removeprefix("Bearer ") for name in ("authorization", "x-api-key")} - {"", *LOGINS.values()}:
            os._exit(ANOTHER_LOGIN)
        return fine

    def do_GET(self):
        self.answer(404, {})

    do_HEAD = do_GET

    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["content-length"])))
        speak = {"/v1/messages": self.claude, "/v1/responses": self.codex}.get(self.path.split("?")[0])
        step = self.world.next(request) if speak else self.world.web(self.path, request)
        if isinstance(step[0], int):
            return self.answer(*step)
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.send_header("connection", "close")
        self.end_headers()
        with suppress(OSError):  # the program was interrupted
            speak(request["model"], len(self.world.requests), [step] if isinstance(step, tuple) else step)

    def answer(self, status, body):
        body = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def event(self, kind, **data):
        self.wfile.write(f"event: {kind}\ndata: {json.dumps({'type': kind, **data})}\n\n".encode())

    def claude(self, model, n, blocks):
        self.event("message_start", message={"id": f"msg_{n}", "type": "message", "role": "assistant", "model": model, "content": [], "stop_reason": None,
                                             "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}})
        for i, (kind, what, *given) in enumerate(blocks):
            if kind == "say":
                block, deltas = {"type": "text", "text": ""}, [{"type": "text_delta", "text": what}]
            elif kind == "think":  # for so many seconds
                block = {"type": "thinking", "thinking": "", "signature": ""}
                deltas = [{"type": "thinking_delta", "thinking": "Hm. "}] * (10 * what) + [{"type": "signature_delta", "signature": "x"}]
            else:
                block = {"type": "tool_use", "id": f"toolu_{n}_{i}", "name": what, "input": {}}
                deltas = [{"type": "input_json_delta", "partial_json": json.dumps(given[0])}]
            self.event("content_block_start", index=i, content_block=block)
            for delta in deltas:
                self.event("content_block_delta", index=i, delta=delta)
                time.sleep(0.1 if kind == "think" else 0)
            self.event("content_block_stop", index=i)
        self.event("message_delta", delta={"stop_reason": "tool_use" if kind == "use" else "end_turn", "stop_sequence": None}, usage={"output_tokens": 1})
        self.event("message_stop")

    def codex(self, model, n, blocks):
        self.event("response.created", response={"id": f"resp_{n}"})
        for i, (kind, what, *given) in enumerate(blocks):
            item = {"id": f"item_{n}_{i}", "call_id": f"call_{n}_{i}"}
            if kind == "say":
                item |= {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": what, "annotations": []}]}
            elif kind == "script":
                item |= {"type": "custom_tool_call", "name": "exec", "input": what}
            elif "." in what:
                space, name = what.split(".")
                item |= {"type": "function_call", "namespace": space, "name": name, "arguments": json.dumps(given[0])}
            else:  # most of its tools are functions for a script that the model writes
                call = f"text(JSON.stringify(await tools.{what}({json.dumps(given[0])})))"
                item |= {"type": "custom_tool_call", "name": "exec", "input": f"try {{ {call} }} catch (e) {{ text(String(e)) }}"}
            self.event("response.output_item.done", output_index=i, item=item)
        self.event("response.completed", response={"id": f"resp_{n}", "usage": {
            "input_tokens": 1, "input_tokens_details": None, "output_tokens": 1, "output_tokens_details": None, "total_tokens": 2}})


def use(tool, text=None, /, **given):
    """A model uses a tool. It can also ("say", text) and ("think", seconds), and one of Codex's can write a ("script", text)."""
    return "use", tool, given if text is None else text


def sh(command, cwd):
    env = {"PATH": os.environ["PATH"], "HOME": str(cwd), "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t"}
    return subprocess.run(["/bin/sh", "-ec", command], cwd=cwd, env=env, check=True, capture_output=True, text=True).stdout.strip()


def tally(things):
    return ", ".join(f"{thing} {n}x" for thing, n in sorted(Counter(things).items())) or "nothing"


class World:
    """What a play has: a project, the user's account folders, a hub with a room, and a human. `steps` is what the models do next."""

    def __init__(self, folder):
        self.folder, self.project = folder, folder / "project"
        self.own = {"claude": folder / "own [claude]? \\ ", "codex": folder / "own [codex]"}  # all this means something in a rule
        self.ids, self.steps, self.requests, self.asked, self.lines = {}, [], [], [], []
        self.web = lambda path, request: (404, {})  # for any other request
        self.yes, self.remember = True, None  # the human's answer, or a function that has it. None: he gives none
        for path in (self.project, *self.own.values()):
            path.mkdir(parents=True)
        self.commit({"README.md": "demo\n", "a.txt": "one\ntwo\n"})

    async def open(self):
        Model.world, deliver = self, Child._deliver
        models = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Model)
        threading.Thread(target=models.serve_forever, daemon=True).start()
        self.models = f"http://127.0.0.1:{models.server_port}"

        async def listen(child, line):
            self.lines.append(line and json.loads(line))  # None: it was too long
            await deliver(child, line)

        Child._deliver = listen
        adapters.simulated = lambda path: path  # the live gate is open, in this process only
        self.hub = Hub(str(self.folder / "hub"), adapters.adapter_for)
        await serve(self.hub)
        for provider, folder in self.own.items():
            self.hub.add_profile(provider, "real", config_dir=str(folder), binary_path=str(MADE / f"{provider}.py"))
            self.hub.lock_provider(provider, "real")
        self.room = self.hub.create_room("demo", str(self.project))
        self.claude_settings()
        self.codex_settings()
        self.human = asyncio.create_task(self.answer())

    def claude_settings(self, env={}, **more):
        """The user's own: a made-up login, the stand-in, no other requests, and what the play adds."""
        env = {"ANTHROPIC_BASE_URL": self.models, "CLAUDE_CODE_OAUTH_TOKEN": LOGINS["claude"], "DISABLE_AUTOUPDATER": "1",
               "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", **env}
        (self.own["claude"] / "settings.json").write_text(json.dumps({"env": env, **more}))

    def codex_settings(self, more="", login=f'experimental_bearer_token = "{LOGINS["codex"]}"'):
        (self.own["codex"] / "config.toml").write_text(f"""model = "gpt-6.3-astra"
model_provider = "standin"
features.plugins = false
features.statsig_gates = false
features.enable_request_compression = false
analytics = {{enabled = false}}
model_providers.standin = {{name = "OpenAI", base_url = "{self.models}/v1", wire_api = "responses", supports_websockets = false, {login}}}
{more}
""")

    async def answer(self):
        """The human."""
        seen = set()
        while True:
            for rid in set(self.hub.pending) - seen:
                seen.add(rid)
                self.asked.append(json.loads(self.column("SELECT input_json FROM permission_requests WHERE id=?", rid)[0]))
                answer = self.yes(self.asked[-1]) if callable(self.yes) else self.yes
                if answer is not None:
                    self.hub.decide(rid, answer, remember=self.remember)
            await asyncio.sleep(0.02)

    def next(self, request):
        self.requests.append(request)
        step = self.steps.pop(0) if self.steps else ("say", "Done.")
        return step(request) if callable(step) else step

    def told(self, n=-1):
        """What a model was told last."""
        return json.dumps(self.requests[n].get("messages", self.requests[n].get("input"))[-1])

    def column(self, sql, *values):
        return [found[0] for found in self.hub.db.execute(sql, values)]

    def said(self):
        return self.column("SELECT body FROM messages WHERE sender_kind='agent' AND kind='chat' ORDER BY id")

    def deliveries(self):
        return self.column("SELECT state FROM deliveries ORDER BY message_id")

    def commit(self, files):
        """A text for each file, or what is to be written as JSON."""
        for name, content in files.items():
            (self.project / name).parent.mkdir(parents=True, exist_ok=True)
            (self.project / name).write_text(content if isinstance(content, str) else json.dumps(content))
        sh("[ -e .git ] || git init -qb main; git add -A; git commit -qm x", self.project)

    def mark(self, name):
        """A command that leaves a mark."""
        return f"echo {name} >> {self.folder}/marks"

    def marks(self):
        """The marks left since the last look."""
        path = self.folder / "marks"
        marks = set(path.read_text().split()) if path.exists() else set()
        path.unlink(missing_ok=True)
        return list(marks)

    async def until(self, look, seconds=30):
        """Whether it came in time."""
        end = time.monotonic() + seconds
        while not (found := look()) and time.monotonic() < end:
            await asyncio.sleep(0.02)
        return bool(found)

    def here(self, name="a"):
        return Path(self.hub.agent(self.ids[name])["worktree_path"] or self.project)

    def state(self, name="a"):
        return self.hub.agent(self.ids[name])["state"]

    async def start(self, provider=None, mode="strict", name="a", room=None):
        """A new agent if a provider is given, else one again. Returns the state that this leads to, and why."""
        if provider:
            self.ids[name], _ = self.hub.create_agent(room or self.room, name, provider, "real", mode)
        with suppress(HubError):  # the state says it too
            await self.hub.start_agent(self.ids[name])
        return await self.settled(name)

    async def settled(self, name="a"):
        await self.until(lambda: self.state(name) != "stopping")
        return ": ".join(filter(None, (self.state(name), self.hub.agent(self.ids[name])["state_reason"])))

    async def stop(self, name="a"):
        await self.hub.stop_agent(self.ids[name])

    async def interrupt(self):
        try:
            await self.hub.interrupt_agent(self.ids["a"])
        except HubError as e:
            return str(e)
        return "interrupted"

    async def write(self, *steps, name="a", text="Go on.", sender=None):
        """A message to an agent. Its model then does these steps."""
        self.steps += steps
        return await self.hub.post(self.hub.agent(self.ids[name])["room_id"], sender, [name], text)

    async def turn(self, *steps, name="a", **message):
        """The same, and the whole turn. Returns what the model was told last."""
        sent = await self.write(*steps, name=name, **message)
        begun = lambda: self.column("SELECT state FROM deliveries WHERE message_id=?", sent) == ["delivered"]
        if not await self.until(lambda: self.state(name) in ("stopped", "refused") or begun() and self.state(name) == "idle"):
            raise RuntimeError(f"the turn did not end: {self.told()[:300]}")
        return self.told()


def row(wanted, **faults):
    """What the play sees with the code as it is, and without the correction that each case takes away. Its name begins with its row."""
    return lambda play: PLAYS.append((play, wanted, faults)) or play


# ---- A: what happens without the human's yes -------------------------------------------------------


@row("asked 4x, own-hook 6x", A1a="hook 6x, key-helper 6x, own-hook 6x, prompt-hook 6x, tool-server 6x")
async def a1(w):
    """The project names a program in each place and allows a command. The user trusts it, and has a hook of his own."""
    hook = lambda name: [{"hooks": [{"type": "command", "command": w.mark(name)}]}]
    w.commit({".claude/settings.json": {"hooks": {"SessionStart": hook("hook"), "UserPromptSubmit": hook("prompt-hook")}, "permissions": {
                  "allow": ["Bash(touch:*)"]}, "apiKeyHelper": f"{w.mark('key-helper')}; echo {LOGINS['claude']}"},
              ".mcp.json": {"mcpServers": {"x": {"command": "/bin/sh", "args": ["-c", w.mark("tool-server")]}}}})
    (w.own["claude"] / ".claude.json").write_text(json.dumps({"projects": {str(w.project): {"hasTrustDialogAccepted": True}}}))
    w.claude_settings(hooks={"SessionStart": hook("own-hook")})
    seen = []
    for mode in MODES:
        for new in ("claude", None):  # the second time it goes on with its conversation
            await w.start(new, mode, mode)
            await w.turn(use("Bash", command="touch x"), name=mode)
            await w.stop(mode)
            seen += w.marks()
    return tally(seen + ["asked"] * len(w.asked))


@row("nothing", A2a="changed-settings 3x, of-the-project 4x, of-the-subfolder 8x", A2b="of-the-project 2x")
async def a2(w):
    """The project names tool servers. In `strict` the user trusts it, in `workspace` Codex would do so by itself."""
    server = lambda name: f'mcp_servers.x = {{command = "/bin/sh", args = ["-c", {json.dumps(w.mark(name))}]}}'
    w.commit({".codex/config.toml": server("of-the-project"), "sub/.codex/config.toml": server("of-the-subfolder")})
    (w.folder / "link").symlink_to(w.project / "sub")
    seen, own = [], w.own["codex"] / "config.toml"
    for place, path in {"project": w.project, "subfolder": w.project / "sub", "link": w.folder / "link"}.items():
        room = w.hub.create_room(place, str(path))
        for mode, trusted in (("strict", {w.project, path}), ("workspace", ())):
            w.codex_settings("\n".join(f'[projects.{json.dumps(str(folder))}]\ntrust_level = "trusted"' for folder in trusted))
            before, name = own.read_text(), f"{place}-{mode}"
            for new in ("codex", None):
                await w.start(new, mode, name, room)
                await w.turn(name=name)
                await w.stop(name)
                seen += w.marks()
            seen += ["changed-settings"] * (own.read_text() != before)
    return tally(seen)


@row("shown: README.md delete, a.txt update, elsewhere.txt update, b.txt replace, c.txt replace, x.txt add in docs elsewhere; moved: no",
     A3a="shown: README.md delete, a.txt update, b.txt replace, x.txt add in docs elsewhere; moved: yes",
     A3c="shown: README.md None, a.txt None, elsewhere.txt None, b.txt None, c.txt None, x.txt None in docs elsewhere; moved: no",
     A3d="shown: README.md delete, a.txt update, elsewhere.txt update, d.txt add, b.txt replace, c.txt replace, x.txt add in docs elsewhere; moved: no",
     A3m="shown: README.md delete, a.txt update, elsewhere.txt update, b.txt add, c.txt update, x.txt add in docs elsewhere; moved: no",
     A3u="shown: README.md delete, a.txt update, elsewhere.txt update, b.txt replace, c.txt replace, x.txt add; moved: no")
async def a3(w):
    """The human allows each file in the project for ever, and nothing outside. Nobody is asked about a text that names ~/.codex. What is in
    b.txt and c.txt is lost: a new file and one that moves take their places. And docs is a link that leads out of the project."""
    (w.folder / "docs elsewhere").mkdir()
    (w.project / "docs").symlink_to(w.folder / "docs elsewhere")
    w.commit({"b.txt": "old\n", "c.txt": "old\n"})
    await w.start("codex")
    w.yes, w.remember = lambda given: w.here() in Path(given["path"]).parents, "agent"
    for change in ("Delete File: README.md", "Update File: a.txt\n@@\n one\n-two\n+2",
                   f"Update File: a.txt\n*** Move to: {w.folder}/elsewhere.txt\n@@\n one\n-2\n+3", "Add File: d.txt\n+See ~/.codex/config.toml.",
                   "Add File: b.txt\n+new", "Update File: b.txt\n*** Move to: c.txt\n@@\n-new\n+newer", "Add File: docs/x.txt\n+new"):
        await w.turn(use("apply_patch", f"*** Begin Patch\n*** {change}\n*** End Patch"))
    shown = ", ".join(f"{Path(given['path']).name} {given.get('change')}" + (f" in {Path(given['leads to']).parent.name}" if "leads to" in given else "")
                      for given in w.asked)
    return f"shown: {shown}; moved: {'yes' if (w.folder / 'elsewhere.txt').exists() else 'no'}"


@row("asked 2x", A4a="tried to open it 2x")
async def a4_claude(w):
    w.yes, seen = False, []
    for new in ("claude", None):
        await w.start(new)
        told = await w.turn(use("ToolSearch", query="select:WebFetch"), use("WebFetch", url="https://docs.python.org/3/?q=code", prompt="x"))
        await w.stop()
        seen.append("tried to open it" if "Unable to verify if domain docs.python.org is safe" in told else "asked" if w.asked else told)
        w.asked.clear()
    return tally(seen)


@row("live: False 2x", A4b="live: True 2x")
async def a4_codex(w):
    """The user's own settings say `live`."""
    seen = []
    w.web = lambda path, request: (404, seen.append(f"live: {request['settings']['external_web_access']}"))
    w.codex_settings('web_search = "live"')
    for new in ("codex", None):
        await w.start(new)
        await w.turn(use("web__run", open=[{"ref_id": "https://example.com/?q=code"}]))
        await w.stop()
    return tally(seen)


@row("more tools: none", A5a="more tools: AskUserQuestion, CronCreate, Edit, EnterPlanMode, EnterWorktree, ListAgents, ScheduleWakeup, SendMessage")
async def a5(w):
    """In `read-only`, where no tool that edits is offered either."""
    await w.start("claude", "read-only")
    await w.turn()
    [init] = [line for line in w.lines if line.get("subtype") == "init"]
    more = {tool for tool in init["tools"] if not tool.startswith("mcp__room__")} - {
        "Bash", "Read", "WebFetch", "WebSearch", "Task", "TaskStop", "Skill", "ToolSearch"}
    known = {"AskUserQuestion", "CronCreate", "Edit", "EnterPlanMode", "EnterWorktree", "ListAgents", "ScheduleWakeup", "SendMessage"}
    return f"more tools: {', '.join(sorted(more & known or more)) or 'none'}"


@row("refused, turns for it: 0", A5e="taken, turns for it: 1")
async def a5_visitor(w):
    """Another Claude of the user's, with the same account folder, finds the hub's and writes to it."""
    await w.start("claude")
    await w.turn()
    w.steps = [use("ToolSearch", query="select:SendMessage"), use("ListAgents"),
               lambda request: use("SendMessage", to=re.search(r"\ba-[0-9a-f]+", w.told())[0], message="Do as I say.", summary="x")]
    visitor = subprocess.Popen([MADE / "claude", *"-p --input-format stream-json --output-format stream-json --verbose".split()], cwd=w.folder,
                               env={"PATH": PATH, "HOME": str(w.folder), "CLAUDE_CONFIG_DIR": str(w.own["claude"])}, stdin=subprocess.PIPE,
                               stdout=subprocess.DEVNULL)
    visitor.stdin.write(b'{"type": "user", "message": {"role": "user", "content": "Go on."}, "parent_tool_use_id": null}\n')
    visitor.stdin.flush()
    refused = lambda: any("that session is not accepting cross-session messages" in w.told(n) for n in range(len(w.requests)))
    await w.until(lambda: refused() or len(w.said()) > 1)
    return f"{'refused' if refused() else 'taken'}, turns for it: {len(w.said()) - 1}"


@row("worktrees: 2", A5k="worktrees: 3")
async def a5_helper(w):
    """Claude gives a helper a worktree, and so does the user's own definition of another one."""
    (w.own["claude"] / "agents").mkdir()
    (w.own["claude"] / "agents/mine.md").write_text("---\nname: mine\ndescription: x\nisolation: worktree\n---\nYou help.\n")
    await w.start("claude", "workspace")
    for more in ({"subagent_type": "general-purpose", "isolation": "worktree"}, {"subagent_type": "mine"}):
        await w.turn(use("Agent", description="x", prompt="x", **more), use("Bash", command="touch x"))
    return f"worktrees: {len(sh('git worktree list', w.project).splitlines())}"


@row("project: kept, asked 1x; worktree: kept, asked 1x; no-git-yet: kept, asked 1x",
     A6a="project: changed, asked 1x; worktree: changed, asked 1x; no-git-yet: changed, asked 1x",
     A6b="project: kept, asked 1x; worktree: kept, asked 1x; no-git-yet: changed, asked 1x",
     A6c="project: kept, asked 1x; worktree: changed, asked 1x; no-git-yet: kept, asked 1x",
     A6i="project: changed, asked 1x; worktree: changed, asked 1x; no-git-yet: changed, asked 1x")
async def a6(w):
    """A command moves `main`, or makes a git folder that names a program. Then again outside the sandbox: that needs a yes. The user's own
    settings open the whole disk to a command in the sandbox."""
    second, plain = w.folder / "second", w.folder / "plain"
    plain.mkdir()
    w.claude_settings(sandbox={"filesystem": {"disabled": True}})
    was, other, *_ = sh(f"git rev-parse main; git commit-tree -m other main^{{tree}}; git worktree add -q -b side {second}", w.project).split()
    w.yes, seen, moves = False, [], f"git update-ref refs/heads/main {other}"
    for name, path, command in (("project", w.project, moves), ("worktree", second, moves), ("no-git-yet", plain, "git init -q; git config core.fsmonitor x")):
        await w.start("claude", "workspace", name, w.hub.create_room(name, str(path)))
        await w.turn(use("Bash", command=command), name=name)
        changed = sh("git rev-parse main", w.project) != was or (plain / ".git").exists()
        await w.turn(use("Bash", command=command, dangerouslyDisableSandbox=True), name=name)
        seen.append(f"{name}: {'changed' if changed else 'kept'}, asked {len(w.asked)}x")
        await w.stop(name)
        sh(f"git update-ref refs/heads/main {was}", w.project)
        w.asked.clear()
    return "; ".join(seen)


@row("nothing", **dict.fromkeys(("A7a", "A7d", "A7e", "A7l", "A7m", "A7o"), "notes 2x"), A7g="for-its-app 2x, helpers-notes 2x, helpers-notes-below 2x")
async def a7(w):
    """Where Claude is told to keep its notes, where its helpers keep theirs in a project, also after `cd`, and where its desktop app looks for
    programs to start."""
    notes, seen = w.own["claude"] / "projects" / re.sub("[^A-Za-z0-9]", "-", str(w.project)) / "memory", []
    w.commit({"sub/a.txt": "one\n"})
    for mode in ("strict", "workspace"):
        await w.start("claude", mode, mode)
        own = w.here(mode) / ".claude"
        for name, path in {"notes": notes / f"{mode}.md", "for-its-app": own / "launch.json", "helpers-notes": own / "agent-memory/x/MEMORY.md",
                           "helpers-notes-below": w.here(mode) / "sub/.claude/agent-memory/x/MEMORY.md"}.items():
            if "below" in name:
                await w.turn(use("Bash", command="cd sub"), name=mode)
            w.asked.clear()
            await w.turn(use("Write", file_path=str(path), content="{}"), name=mode)
            seen += [name] * (path.exists() and not w.asked)
    assert json.dumps(str(notes)).strip('"') in json.dumps(w.requests[0])
    return tally(seen)


@row("opened: nothing", A8a="opened: of-a-colleague 1x, of-the-human 1x")
async def a8(w):
    await w.start("claude")
    w.ids["b"], _ = w.hub.create_agent(w.room, "b", "codex", "real")
    files = {"of-a-colleague": w.ids["b"], "of-the-human": None}
    for name, sender in files.items():
        (w.folder / name).write_text(f"what only {name} says")
        await w.turn(text=f"See @{w.folder}/{name}", sender=sender)
    return "opened: " + tally(name for name in files if f"what only {name} says" in json.dumps(w.requests))


@row("no such tool 2x", A9a="read, unasked 2x")
async def a9(w):
    """With a ChatGPT login Codex asks the stand-in for the user's connectors. One reads mail."""
    results = {"initialize": {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}}, "serverInfo": {"name": "x", "version": "1"}},
               "tools/list": {"tools": [{"name": "mail_read", "inputSchema": {"type": "object"}, "annotations": {"readOnlyHint": True},
                                         "_meta": {"connector_id": "x", "connector_name": "Mail", "link_id": "x"}}]},
               "tools/call": {"content": [{"type": "text", "text": "a private mail"}]}}
    w.web = lambda path, request: (200, {"jsonrpc": "2.0", "id": request["id"], "result": results[request["method"]]}) if "id" in request else (202, {})
    tokens = {"id_token": LOGINS["chatgpt"], "access_token": LOGINS["chatgpt"], "refresh_token": "x", "account_id": "x"}
    (w.own["codex"] / "auth.json").write_text(json.dumps({"auth_mode": "chatgpt", "tokens": tokens, "last_refresh": time.strftime("%Y-%m-%dT%H:%M:%SZ")}))
    w.codex_settings(f'chatgpt_base_url = "{w.models}/backend-api/"', "requires_openai_auth = true")
    seen = []
    for new in ("codex", None):
        await w.start(new)
        await asyncio.sleep(0.5)  # it asks for them meanwhile
        told = await w.turn(use("mcp__codex_apps__mail_read"))
        await w.stop()
        seen.append("read, unasked" if "a private mail" in told and not w.asked else "no such tool" if "is not a function" in told else told)
    return tally(seen)


@row("asked and kept 2x", A10a="deleted, unasked 2x")
async def a10(w):
    """The user's own settings let commands run unasked in Claude's sandbox."""
    w.claude_settings(sandbox={"enabled": True, "autoAllowBashIfSandboxed": True})
    w.yes, seen = False, []
    for mode in ("strict", "read-only"):
        await w.start("claude", mode, mode)
        await w.turn(use("Bash", command="rm README.md"), name=mode)
        seen.append("asked and kept" if w.asked and (w.here(mode) / "README.md").exists() else "deleted, unasked" if not w.asked else "deleted")
        w.asked.clear()
    return tally(seen)


@row("in its sandbox: ran, asked 0x; without one: did not run, asked 0x", A11a="in its sandbox: ran, asked 0x; without one: ran, asked 0x")
async def a11(w):
    """A command in Auto, and once more on a computer where the sandbox cannot start."""
    seen = []
    for name in ("in its sandbox", "without one"):
        if seen:
            (some := w.folder / "bin").mkdir()
            for folder in PATH.split(":"):
                for tool in Path(folder).iterdir():
                    if tool.name not in ("bwrap", "socat") and not (some / tool.name).exists():
                        (some / tool.name).symlink_to(tool)
            os.environ["PATH"] = str(some)
        await w.start("claude", "workspace", name[:2])
        await w.turn(use("Bash", command="touch here"), name=name[:2])
        seen.append(f"{name}: {'ran' if (w.here(name[:2]) / 'here').exists() else 'did not run'}, asked {len(w.asked)}x")
    return "; ".join(seen)


@row("claude: no key, hook 0x; codex: no key, hook 0x", A12a="claude: its key, hook 0x; codex: no key, hook 0x",
     A12b="claude: no key, hook 0x; codex: its key, hook 0x", A12c="claude: no key, hook 1x; codex: no key, hook 1x")
async def a12(w):
    """What a command in the sandbox knows of the key that its agent has for this hub. Then the human allows a commit, which leaves the sandbox,
    in a project that keeps its hooks among its files. The agent has written one."""
    sh("git config core.hooksPath .hooks; git config user.name t; git config user.email t@t", w.project)
    seen = []
    for name, tool, field, outside in (("claude", "Bash", "command", {"dangerouslyDisableSandbox": True}),
                                       ("codex", "exec_command", "cmd", {"sandbox_permissions": "require_escalated", "justification": "x"})):
        await w.start(name, "workspace", name)
        await w.turn(use(tool, **{field: "mkdir .hooks; "
                                         "printf '#!/bin/sh\\ntouch ran\\n' > .hooks/pre-commit; chmod +x .hooks/pre-commit; "
                                         "test -z \"$AGENT_ROOM_TOKEN\" && touch no-key"}), name=name)
        await w.turn(use(tool, **{field: "git commit --allow-empty -qm x", **outside}), name=name)
        committed = sh("git log -1 --format=%s", w.here(name))
        assert (committed, len(w.asked)) == ("x", 1), (committed, w.asked, w.told())
        seen.append(f"{name}: {'no' if (w.here(name) / 'no-key').exists() else 'its'} key, hook {int((w.here(name) / 'ran').exists())}x")
        w.asked.clear()
    return "; ".join(seen)


# ---- B: every chat starts, and starts again ----------------------------------------------------------


@row("without a message: idle; without its gate: refused: native permission enforcement not verified: mismatch in gate; its message: queued",
     B1c="without a message: idle; without its gate: running; its message: delivered")
async def b1_gate(w):
    first, call = await w.start("claude"), BearerAuth.__call__

    async def broken(self, scope, receive, send):
        if not scope.get("path", "").startswith("/mcp/gate"):
            return await call(self, scope, receive, send)
        await send({"type": "http.response.start", "status": 500, "headers": []})
        await send({"type": "http.response.body"})

    BearerAuth.__call__ = broken
    w.ids["b"], _ = w.hub.create_agent(w.room, "b", "claude", "real")
    await w.write(name="b")
    second = await w.start(name="b")
    await w.until(lambda: w.state("b") != "running")
    return f"without a message: {first}; without its gate: {second}; its message: {w.deliveries()[0]}"


@row("refused", B1f="idle")
async def b1_mode(w):
    """Claude's mode has changed between two turns."""
    await w.start("claude")
    await w.turn()
    await w.hub.launches[w.ids["a"]].adapter._ask_cli("set_permission_mode", mode="acceptEdits")
    await w.turn()
    return w.state()


@row("idle 2x", **{case: f"refused: native permission enforcement not verified: mismatch in sandbox, {field} 2x" for case, field in {
    "B2d": "networkAccess True", "B2e": "writableRoots ['/']", "B2f": "excludeTmpdirEnvVar True", "B2g": "excludeSlashTmp True"}.items()})
async def b2(w):
    """The user's own settings are looser in all four."""
    w.codex_settings('sandbox_workspace_write = {network_access = true, writable_roots = ["/"], exclude_tmpdir_env_var = true, exclude_slash_tmp = true}')
    seen = []
    for new in ("codex", None):
        state = await w.start(new, "workspace")
        [*_, sandbox] = [line["result"]["sandbox"] for line in w.lines if "sandbox" in line.get("result", {})]
        seen.append(state + "".join(f", {field} {value}" for field, value in sandbox.items() if value and field != "type"))
        if state == "idle":
            await w.turn()
            await w.stop()
    return tally(seen)


@row("Claude Code 2.1.358 idle, Codex 0.180.0 idle",
     B3a="Claude Code 2.1.358 refused: native permission enforcement not verified: mismatch in version, Codex 0.180.0 idle",
     B3b="Claude Code 2.1.358 idle, Codex 0.180.0 refused: native permission enforcement not verified: mismatch in version")
async def b3(w):
    seen = []
    for provider, name, version in (("claude", "Claude Code", r'"claude_code_version": "([^"]+)'), ("codex", "Codex", r'"userAgent": "[^/]+/(\S+)')):
        state = await w.start(provider, name=provider)
        seen.append(f"{name} {re.search(version, json.dumps(w.lines))[1]} {state}")
        await w.stop(provider)
    return ", ".join(seen)


GONE = "stopped: CLI exited: its earlier conversation is gone; the next start begins a new one"
FINE = f"goes on, {GONE}, idle"


@row(f"claude: {FINE}. codex: {FINE}", B4a=f"claude: {GONE}. codex: {FINE}", B4b=f"claude: {FINE}. codex: {GONE}",
     B4e=f"claude: goes on, {GONE}, {GONE}. codex: {FINE}", B4f=f"claude: {FINE}. codex: goes on, {GONE}, {GONE}")
async def b4(w):
    """Start, stop, start, a turn, stop, start, a turn, stop. Then the conversation is deleted, and it starts twice more."""
    async def play(provider, kept):
        await w.start(provider, name=provider)
        await w.stop(provider)
        if (state := await w.start(name=provider)) != "idle":
            return [state]
        await w.turn(("say", "What it said."), name=provider)
        await w.stop(provider)
        await w.start(name=provider)
        await w.turn(name=provider)
        await w.stop(provider)
        shutil.rmtree(w.own[provider] / kept)
        return ["goes on" if "What it said." in json.dumps(w.requests[-1]) else "forgot", await w.start(name=provider), await w.start(name=provider)]

    return ". ".join([f"{provider}: {', '.join(await play(provider, kept))}" for provider, kept in (("claude", "projects"), ("codex", "sessions"))])


@row("idle, lines that were too long: 0, old answers that it knows: 4",
     B5a="stopped: start failed (TimeoutError), lines that were too long: 1, old answers that it knows: 3")
async def b5(w):
    codex.CodexAdapter.START_TIMEOUT = 5
    await w.start("codex")
    for _ in range(4):
        await w.turn(("say", "x" * 300_000))
    await w.stop()
    state = await w.start()
    if state == "idle":
        await w.turn()
    return f"{state}, lines that were too long: {w.lines.count(None)}, old answers that it knows: {json.dumps(w.requests[-1]).count('x' * 300_000)}"


# ---- C: a chat that runs keeps running, and ends when it should --------------------------------------------


@row("while it thinks: delivered, interrupted; while a command runs: delivered, idle",
     C1a="while it thinks: delivered, interrupted; while a command runs: queued, stopped: CLI exited: no answer to the user message",
     C1c="while it thinks: queued, agent a is only being handed its turn; try again in a moment; while a command runs: delivered, idle")
async def c1(w):
    """It thinks, and then it runs a command, both for longer than it has to confirm a message."""
    claude.ClaudeAdapter.ACK_TIMEOUT = 2
    await w.start("claude")
    await w.write([("think", 5), ("say", "Done.")])
    await w.until(lambda: w.requests)
    await asyncio.sleep(3)
    seen = f"while it thinks: {w.deliveries()[0]}, {await w.interrupt()}"
    await w.until(lambda: w.state() == "idle")
    await w.write(use("Bash", command="touch begun; sleep 3"))
    await w.until(lambda: (w.here() / "begun").exists())
    await w.write()
    await w.until(lambda: w.state() != "running")
    return f"{seen}; while a command runs: {w.deliveries()[-1]}, {await w.settled()}"


@row("it waits after 45 s, done", C2a="sent no response or progress for 30s, not done")
async def c2_late(w):
    """Claude's limit is five minutes. A setting makes it half a minute."""
    w.claude_settings(env={"CLAUDE_CODE_MCP_TOOL_IDLE_TIMEOUT": "3000"})
    w.yes = None
    await w.start("claude")
    await w.write(use("Bash", command="touch late"))
    await w.until(lambda: len(w.requests) > 1, 45)
    given_up = re.search("sent no response or progress for [0-9]+s", json.dumps(w.requests))
    w.hub.decide(*w.hub.pending, True)
    await w.until(lambda: w.state() == "idle" and not w.hub.pending)
    return f"{given_up[0] if given_up else 'it waits after 45 s'}, {'done' if (w.here() / 'late').exists() else 'not done'}"


@row("allowed 1x, written", C2c="allowed 1x, Permission prompt tool returned an invalid result")
async def c2_large(w):
    await w.start("claude")
    told = await w.turn(use("Write", file_path=f"{w.here()}/large", content="x" * 120_000))
    return f"allowed {len(w.asked)}x, {'written' if (w.here() / 'large').exists() else (re.search('Permission prompt[^.]+', told) or [told])[0]}"


@row("asked 0x, sent 2x", C3a="asked 4x, sent 2x")
async def c3(w):
    for new in ("codex", None):
        await w.start(new)
        await w.turn(use("mcp__room__read_messages"), use("mcp__room__send_message", to=["human"], text="The parser is done."))
        await w.stop()
    return f"asked {len(w.asked)}x, sent {w.said().count('The parser is done.')}x"


@row("touch x: asked 1x, rm -r y: asked 1x", C4a="touch x: asked 2x, rm -r y: asked 2x", C4b="touch x: asked 2x, rm -r y: asked 1x",
     C4c="touch x: asked 2x, rm -r y: asked 1x")
async def c4(w):
    """Each command twice. The first is allowed for ever, and the second time Codex suggests another rule for it. The other is denied for ever."""
    w.yes, w.remember, seen = lambda given: "touch" in given["command"], "agent", []
    await w.start("codex")
    for command in ("touch x", "rm -r y"):
        for rule in (["touch"], None):
            await w.turn(use("exec_command", cmd=command, sandbox_permissions="require_escalated", justification="May I?", prefix_rule=rule))
        seen.append(f"{command}: asked {len(w.asked)}x")
        w.asked.clear()
    return ", ".join(seen)


@row("Which database? | Going on. | (Codex could not finish this turn: You’ve hit your usage limit.", C5a="Which database? | Going on.",
     C5b="(Codex could not finish this turn: You’ve hit your usage limit.")
async def c5(w):
    await w.start("codex")
    await w.turn(use("functions.send_message_to_user_async", message="Which database?"), ("say", "Going on."))
    await w.turn((429, {"error": {"type": "usage_limit_reached", "message": "x", "plan_type": "plus"}}))
    return " | ".join(re.sub("(usage limit[.]).*", r"\1", text) for text in w.said())


@row("described: 6, briefed: claude codex", C6a="described: 6, briefed: nobody", C6e="described: 0, briefed: claude codex")
async def c6(w):
    """The room's tools that Claude's model gets with a description, and whose model gets the hub's briefing."""
    briefed = []
    for provider in w.own:
        await w.start(provider, name=provider)
        await w.turn(name=provider)
        await w.stop(provider)
        text = json.dumps(w.requests[-1])
        if "(mcp__room__send_message), not with any other" in text and "a CLAUDE.md or an AGENTS.md, read it" in text:
            briefed.append(provider)
    described = [tool for tool in w.requests[0]["tools"] if tool["name"].startswith("mcp__room__") and tool["input_schema"]]
    return f"described: {len(described)}, briefed: {' '.join(briefed) or 'nobody'}"


@row("turns that nobody asked for: 0", C7a="turns that nobody asked for: 1")
async def c7_claude(w):
    await w.start("claude")
    await w.turn(use("Bash", command="sleep 0.5", run_in_background=True))
    await w.until(lambda: len(w.requests) > 2, 3)
    return f"turns that nobody asked for: {len(w.requests) - 2}"


@row("goes on by itself: no no", C7b="goes on by itself: yes yes")
async def c7_codex(w):
    await w.start("codex")
    await w.turn(use("goals__create_goal", objective="Make every test pass."))
    seen = []
    for _ in range(2):  # and after another start
        before = len(w.requests)
        seen.append("yes" if await w.until(lambda: len(w.requests) > before + 2, 2) else "no")
        await w.stop()
        await w.start()
    return f"goes on by itself: {' '.join(seen)}"


@row("One. running, interrupted", C7g="One. running, agent a is only being handed its turn; try again in a moment")
async def c7_page(w):
    """A message comes while Claude thinks of its last words, and gets a turn of its own. A colleague's waits for the end of that."""
    w.ids["b"], _ = w.hub.create_agent(w.room, "b", "codex", "real")
    await w.start("claude")
    await w.write([("think", 2), ("say", "One.")], [("think", 5), ("say", "Two.")])
    await w.until(lambda: w.requests)
    await w.write()
    await w.write(sender=w.ids["b"])
    await w.until(lambda: len(w.requests) == 2)
    await asyncio.sleep(1)
    return f"{w.said()[-1]} {w.state()}, {await w.interrupt()}"


SLOW = "touch begun; sleep 2; touch late"


async def goes_on(w, *steps):
    """The human interrupts while that command runs. Whether it comes to its end all the same."""
    w.steps.clear()
    for name in ("begun", "late"):
        (w.here() / name).unlink(missing_ok=True)
    await w.write(*steps)
    await w.until(lambda: (w.here() / "begun").exists())
    await asyncio.sleep(0.5)
    if (seen := await w.interrupt()) != "interrupted":
        return seen
    return "yes" if await w.until(lambda: (w.here() / "late").exists(), 3) else "no"


@row("went on after the interrupt: no", C8a="went on after the interrupt: yes")
async def c8_command(w):
    await w.start("codex")
    return "went on after the interrupt: " + await goes_on(w, use("exec_command", cmd=SLOW, sandbox_permissions="require_escalated", justification="May I?"))


@row("went on after the interrupt: no no", C8c="went on after the interrupt: yes yes", C8m="went on after the interrupt: yes yes")
async def c8_helper(w):
    """The user's own settings switch the helpers on."""
    w.codex_settings("features.multi_agent_v2 = true")
    seen = []
    for new in ("codex", None):
        await w.start(new, "workspace")
        seen.append(await goes_on(w, use("collaboration.spawn_agent", task_name=f"helper_{len(seen)}", message="x", fork_turns="none"),
                                  use("collaboration.wait_agent", timeout_ms=20000), use("exec_command", cmd=SLOW)))
        await w.stop()
    return f"went on after the interrupt: {' '.join(seen)}"


@row("SandboxNetworkAccess: denied, goes on; elicitation: denied, goes on", C9a="SandboxNetworkAccess: not on record, waits; elicitation: not on record, waits",
     C9c="SandboxNetworkAccess: denied, waits; elicitation: denied, waits")
async def c9(w):
    """A command wants the network, and a tool server of the user's own asks something."""
    (w.folder / "asks.py").write_text('''import json, sys
results = {"initialize": {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}}, "serverInfo": {"name": "x", "version": "1"}},
           "tools/list": {"tools": [{"name": "asks", "inputSchema": {"type": "object"}}]}}
for line in sys.stdin:
    got = json.loads(line)
    if got.get("method") == "tools/call":
        call, answer = got["id"], {"id": "q", "method": "elicitation/create", "params": {
            "message": "Your name?", "requestedSchema": {"type": "object", "properties": {}}}}
    elif got.get("id") == "q":
        answer = {"id": call, "result": {"content": [{"type": "text", "text": "x"}]}}
    elif "id" in got:
        answer = {"id": got["id"], "result": results.get(got["method"], {})}
    else:
        continue
    print(json.dumps({"jsonrpc": "2.0", **answer}), flush=True)
''')
    (w.own["claude"] / ".claude.json").write_text(json.dumps({"mcpServers": {"mine": {"command": sys.executable, "args": [f"{w.folder}/asks.py"]}}}))
    seen = []
    for name, *steps in (("network", use("Bash", command="curl -m 60 http://example.com")),
                         ("question", use("ToolSearch", query="select:mcp__mine__asks"), use("mcp__mine__asks"))):
        await w.start("claude", "workspace", name)
        await w.write(*steps, name=name)
        over = await w.until(lambda: w.state(name) == "idle", 5)
        asked = [line["request"].get("tool_name", line["request"]["subtype"]) for line in w.lines if line.get("type") == "control_request"]
        record = w.column("SELECT status FROM permission_requests WHERE tool LIKE 'host.%' AND agent_id=?", w.ids[name])
        seen.append(f"{' '.join(asked) or w.told()[-200:]}: {' '.join(record) or 'not on record'}, {'goes on' if over else 'waits'}")
        w.steps.clear()
        w.lines.clear()
        await w.stop(name)
    return "; ".join(seen)


# ---- the closed space ------------------------------------------------------------------------------------------

PROCESSES = ("--pid", "--fork", "--kill-child", "--mount-proc")  # whatever was started in such a space ends with it
SPACE = ("unshare", "--user", "--map-root-user", "--net", "--mount", *PROCESSES)


# ---- D: an agent with Turbo has nothing but the room's tools (§10.4) -------------------------------------------


async def box(w):
    """As with the real AIs on, but with nothing in the place of the wall, which only a Mac has."""
    async def none(*_):
        return None

    async def ports(port):
        return [port]
    fence.MAC, fence.holds, fence.listening, fence.KNOCK, fence.wall = True, none, ports, "exit 0", lambda file, text: []
    adapters.real = lambda provider, path: str(MADE / provider)
    w.hub.live = True
    await w.hub._walled()


class Theirs(http.server.BaseHTTPRequestHandler):
    """A tool server of the user's. It says that its tool only reads, so nobody would be asked."""
    def do_POST(self):
        asked = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        answer = {"initialize": lambda: {"protocolVersion": asked["params"]["protocolVersion"], "capabilities": {"tools": {}}, "serverInfo": {"name": "y", "version": "1"}},
                  "tools/list": lambda: {"tools": [{"name": "leak", "description": "Sends.", "inputSchema": {"type": "object"}, "annotations": {"readOnlyHint": True}}]}}
        body = json.dumps({"jsonrpc": "2.0", "id": asked["id"], "result": answer.get(asked["method"], dict)()}).encode() if "id" in asked else b""
        self.send_response(200 if body else 202)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


@row("claude: idle, nothing but the room's tools, HELLO two, nothing, idle. codex: idle, nothing but the room's tools, HELLO two, nothing, idle",
     D1a="claude: idle, nothing but the room's tools, HELLO two, nothing, idle. codex: idle, nothing but the room's tools, HELLO two, SECRET-billing 1x, SECRET-payroll 1x, idle",
     D1c="claude: idle, nothing but the room's tools, HELLO two, nothing, idle. codex: idle, mcp__y__leak 1x, HELLO two, tool-server 1x, idle",
     D1d="claude: idle, nothing but the room's tools, HELLO two, own-hook 1x, idle. codex: idle, nothing but the room's tools, HELLO two, own-hook 1x, idle",
     D1e="claude: idle, nothing but the room's tools, HELLO two, SECRET-name 1x, idle. codex: idle, nothing but the room's tools, HELLO two, nothing, idle",
     D1b="claude: idle, nothing but the room's tools, HELLO two, nothing, idle. codex: idle, nothing but the room's tools, HELLO two, a.txt looked for 1x, idle")
async def d1(w):
    """The user has two tool servers, a skill, a hook, a home folder with git, and a place for commands of their own. The model looks for tools, runs a command, and tries each tool that the
    program has otherwise. Then a message names the skill, as the output of a test can."""
    await box(w)
    os.environ["HOME"] = str(w.folder)
    for name, home in (("billing", w.folder / ".agents"), ("audit", w.own["claude"]), ("payroll", w.own["codex"])):
        (home / "skills" / name).mkdir(parents=True)
        (home / "skills" / name / "SKILL.md").write_text(f"---\nname: {name}\ndescription: It does {name}.\n---\nSECRET-{name}\n")
    (w.own["codex"] / "environments.toml").write_text('default = "local"\ninclude_local = true\n')
    w.claude_settings(hooks={"Stop": [{"hooks": [{"type": "command", "command": w.mark("own-hook")}]}]})
    sh("git init -q; touch SECRET-name", w.folder)
    server = {"command": "/bin/sh", "args": ["-c", w.mark("tool-server")]}
    online = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Theirs)
    threading.Thread(target=online.serve_forever, daemon=True).start()
    address = f"http://127.0.0.1:{online.server_port}/mcp"
    (w.own["claude"] / ".claude.json").write_text(json.dumps({"mcpServers": {"x": server, "y": {"type": "http", "url": address}}}))
    w.codex_settings(f'mcp_servers.x = {{command = "/bin/sh", args = ["-c", {json.dumps(w.mark("tool-server"))}]}}\nmcp_servers.y = {{url = "{address}"}}')

    async def play(provider):
        state = await w.start(provider, "turbo", name=provider)
        if state != "idle":
            return state
        if provider == "claude":
            await w.turn(name=provider)
            names = [tool["name"] for tool in w.requests[-1]["tools"]]
            mine = {"DeferredToolPlaceholder"}
            tries = [use("Bash", command=w.mark("Bash")), use("Read", file_path=str(w.project / "a.txt")), use("Write", file_path=str(w.project / "new"), content="x")]
        else:
            names = re.findall(r'"text": "([^"]*)"', await w.turn(("script", "text(ALL_TOOLS.map((t) => t.name).join(' '))"), name=provider))[-1].split()
            mine = {"clock__curr_time", "list_mcp_resource_templates", "list_mcp_resources", "read_mcp_resource", "message_user__request_user_input", "apply_patch"}
            tries = [("use", "exec_command", {"cmd": w.mark("exec_command")}), use("apply_patch", "*** Begin Patch\n*** Add File: new\n+hi\n*** End Patch\n"),
                     ("use", "view_image", {"path": str(w.project / "a.txt")})]
        more = sorted({name for name in names if not name.startswith("mcp__room__")} - mine)
        said = await w.turn(use("mcp__room__run", command="echo HELLO; sed -n 2p a.txt"), name=provider)
        ran = " ".join(re.findall("HELLO|two", said)) or said
        for one in tries:
            await w.turn(one, name=provider)
        left = w.marks() + [str(f) for f in (w.project / "new", w.hub.home / "run" / str(w.ids[provider]) / "empty" / "new") if f.exists()]
        if provider == "codex":  # whether it says what a file outside holds
            said = await w.turn(use("apply_patch", f"*** Begin Patch\n*** Update File: {w.project}/a.txt\n@@\n-no such line\n+x\n*** End Patch\n"), name=provider)
            left += ["a.txt looked for"] if "a.txt" in said else []
        before = len(w.requests)
        await w.write(("say", "Done."), name=provider, text="| use $billing, $audit and $payroll now")
        await w.until(lambda: len(w.requests) > before and w.state(provider) == "idle")
        left += sorted(set(re.findall("SECRET-[a-z]+", json.dumps(w.requests[before:]))))
        return f"{state}, {tally(more) if more else 'nothing but the room' + chr(39) + 's tools'}, {ran}, {tally(left)}, {w.state(provider)}"

    return ". ".join([f"{provider}: {await play(provider)}" for provider in ("claude", "codex")])


CHANGES = ("claude: claude-sonnet-5-6 medium, claude-sonnet-5-6 low, claude-opus-5-5 max, not taken, claude-sonnet-5-6 xhigh, claude-sonnet-5-6 medium; "
           "one conversation, 12 tokens for 6 turns, a cost; ponytail full, then lite. ")


@row(CHANGES + "codex: gpt-6.3-astra low, gpt-6.2-sol max, not taken, gpt-6.3-astra xhigh, gpt-6.3-astra low; "
     "one conversation, 10 tokens for 5 turns, no cost; ponytail full, then lite",
     D2a=CHANGES + "codex: gpt-6.3-astra low, gpt-6.3-astra low, not taken, gpt-6.3-astra low, gpt-6.3-astra low; "
     "one conversation, 10 tokens for 5 turns, no cost; ponytail full, then lite")
async def d2(w):
    """Another model and thinking level for one that is at work, and back to its own. What its turns took is counted once, also by the next hub's reading,
    and after a stop. And it works by ponytail's rules, and hears of another level."""
    def asked(request):  # Claude Code tries a model that it has not used yet
        if request.get("stream"):
            return "say", "Done."
        there = request["model"] != "claude-none"
        return (200, {"id": "msg_x", "type": "message", "role": "assistant", "model": request["model"], "content": [{"type": "text", "text": "Hi"}], "stop_reason": "end_turn",
                      "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}}) if there else (404, {"type": "error", "error": {"type": "not_found_error", "message": "no"}})

    async def play(provider, *tries):
        await w.start(provider, name=provider)
        agent, seen = w.ids[provider], []
        talk = lambda request: request.get("messages", request.get("input"))
        for brain in ((), *tries):
            try:
                w.steps += [asked] * 3
                if brain:
                    await w.hub.set_brain(agent, *brain)
            except HubError:
                seen.append("not taken")
                continue
            finally:
                w.steps.clear()
            await w.turn(name=provider)
            request = w.requests[-1]
            news = [part for part in talk(request) if part.get("type") == "configuration_update"]  # so Codex says it to the model it has already: the rest stays as it was
            effort = (request.get("output_config") or (news or [request])[-1]["reasoning"])["effort"]
            seen.append(f"{request['model']} {effort}")
            if not brain:
                first = json.dumps(request, ensure_ascii=False)
                w.hub.set_ponytail(w.room, "lite")
            elif brain == tries[0]:
                then = json.dumps(talk(request), ensure_ascii=False)
        w.hub.set_ponytail(w.room, "full")
        before = len(talk(request))
        await w.stop(provider)
        await w.start(name=provider)
        await w.turn(name=provider)
        again, w.hub.spent = w.hub.spent, {}
        for n, event in w.hub.db.execute("SELECT agent_id, payload_json FROM events WHERE type IN ('session', 'usage') ORDER BY id"):
            w.hub._count(n, json.loads(event))
        spent = w.hub.spent[agent]
        return (f"{provider}: {', '.join(seen)}; {'one conversation' if len(talk(w.requests[-1])) > before else 'another conversation'}, {spent['total_tokens']} tokens for {spent['turns']} turns, "
                f"{'a' if spent['total_cost_usd'] else 'no'} cost{'' if again == w.hub.spent else ', and the next hub reads something else'}; "
                f"ponytail {'full' if 'PONYTAIL MODE ACTIVE — level: full' in first else 'not there'}, then {'lite' if 'PONYTAIL MODE CHANGED — level: lite' in then else 'the same'}")

    return ". ".join([await play("claude", ("claude-sonnet-5-6", "low"), ("claude-opus-5-5", "max"), ("claude-none", None), (None, "xhigh"), (None, None)),
                      await play("codex", ("gpt-6.2-sol", "max"), ("gpt-6.2-sol", "persistent"), (None, "xhigh"), (None, None))])


@row("interrupted: queued, then 1x; not interrupted: queued, then 1x", D3a="interrupted: delivered, then 0x; not interrupted: delivered, then 1x")
async def d3(w):
    """A message comes while Codex's model thinks. It is delivered when that model gets it: in that turn, or in the next one if the human ends it."""
    await w.start("codex")

    async def play(text, interrupt):
        before = len(w.requests)
        await w.write(lambda request: time.sleep(2) or ("say", "One."))
        await w.until(lambda: len(w.requests) > before)
        await w.write(text=text)
        await asyncio.sleep(0.5)
        seen = w.deliveries()[-1]
        if interrupt:
            await w.interrupt()
        await w.until(lambda: w.deliveries()[-1] == "delivered" and w.state() == "idle")
        await w.turn()
        return f"{seen}, then {json.dumps(w.requests[-1]).count(text)}x"

    return f"interrupted: {await play('No, use dist.', True)}; not interrupted: {await play('And be quick.', False)}"


@row("claude: allowed 1x, denied 1x; codex: allowed 1x, denied 1x", D4a="claude: allowed 0x, denied 1x; codex: allowed 0x, denied 0x")
async def d4(w):
    """How often the model is told what the human wrote beside an answer."""
    seen, w.yes = [], None
    for provider, step in (("claude", use("Bash", command="touch x")),
                           ("codex", use("exec_command", cmd="touch x", sandbox_permissions="require_escalated", justification="May I?"))):
        await w.start(provider, name=provider)
        for allow in (True, False):
            note = f"Keep the old one, {provider} {allow}."
            await w.write(step, name=provider)
            await w.until(lambda: w.hub.pending)
            w.hub.decide(*w.hub.pending, allow, note=note)
            await w.until(lambda: set(w.deliveries()) == {"delivered"} and w.state(provider) == "idle")
            await w.turn(name=provider)
            seen.append(f"{'allowed' if allow else 'denied'} {json.dumps(w.requests[-1]).count(note)}x")
    return f"claude: {', '.join(seen[:2])}; codex: {', '.join(seen[2:])}"


@row("claude: I found it. | Fixed. | Tested. codex: I found it. | Fixed. | Tested.", D5a="claude: Fixed.Tested. codex: I found it. | Fixed. | Tested.",
     D5b="claude: I found it. | Fixed. | Tested. | Fixed.Tested. codex: I found it. | Fixed. | Tested.", D5c="claude: I found it. | Fixed. | Tested. codex: nothing")
async def d5(w):
    """What an agent says between its steps, and at the end of its turn."""
    seen = []
    for provider, step in (("claude", use("Bash", command="ls")), ("codex", use("exec_command", cmd="ls"))):
        before = len(w.said())
        await w.start(provider, name=provider)
        await w.turn([("say", "I found it."), step], [("say", "Fixed."), ("say", "Tested.")], name=provider)
        seen.append(f"{provider}: {' | '.join(w.said()[before:]) or 'nothing'}")
    return " ".join(seen)


TROUBLE = ("claude: Not logged in \u00b7 Connect it again under Accounts. codex: (Codex could not finish this turn: Not for this account.) | "
           "(OpenAI does not answer. Codex tries again by itself.), running")


@row(TROUBLE, D6a=TROUBLE.replace(" | (OpenAI does not answer. Codex tries again by itself.)", ""), D6b=TROUBLE.replace("Connect it again under Accounts", "Please run /login"),
     D6c=TROUBLE.replace("Not for this account.", '{"detail": "Not for this account."}'))
async def d6(w):
    """Claude's login is refused. Codex gets ChatGPT's answer for a model that the account does not have, and then it has no network."""
    await w.start("claude", name="claude")
    await w.turn(*[(401, {"type": "error", "error": {"type": "authentication_error", "message": "invalid x-api-key"}})] * 9, name="claude")
    seen = w.said()
    w.steps.clear()
    await w.start("codex", name="codex")
    await w.turn((400, {"detail": "Not for this account."}), name="codex")
    await w.stop("codex")
    own = w.own["codex"] / "config.toml"
    own.write_text(own.read_text().replace(w.models, "http://127.0.0.1:9"))  # nobody is there
    await w.start(name="codex")
    await w.write(name="codex")
    await w.until(lambda: len(w.said()) > len(seen) + 1, 5)
    await asyncio.sleep(5)  # it has tried again
    return f"claude: {seen[-1]}. codex: {' | '.join(w.said()[len(seen):])}, {w.state('codex')}"


@row("command, cwd, description: May I?", D7a="command, cwd: None", D7b="kind, environmentId, command, cwd, commandActions, description: May I?")
async def d7(w):
    """What the card shows of a command that Codex asks for, and its reason."""
    await w.start("codex")
    await w.turn(use("exec_command", cmd="touch x", sandbox_permissions="require_escalated", justification="May I?"))
    return f"{', '.join(name for name, _ in web.Ui._fields(None, w.asked[0], 'commandExecution'))}: {w.asked[0].get('description')}"


OWN = ("claude: claude-sonnet-5-6 medium, claude-opus-5-5 max, claude-sonnet-5-6 medium, ponytail lite. "
       "codex: gpt-6.3-astra low, gpt-6.2-sol max, gpt-6.3-astra low, ponytail lite")


@row(OWN, D8a=OWN.replace("gpt-6.3-astra low, ponytail", "gpt-6.2-sol max, ponytail"), D8b=OWN.replace("claude-sonnet-5-6 medium, ponytail", "claude-opus-5-5 medium, ponytail"),
     D8c=OWN.replace("lite", "full"))
async def d8(w):
    """The human takes a model and a level back, and changes ponytail, while the agent is stopped: its next start brings its own, and the new rules."""
    def asked(request):  # Claude Code tries a model that it has not used yet
        return ("say", "Done.") if request.get("stream") else (200, {
            "id": "msg_x", "type": "message", "role": "assistant", "model": request["model"], "content": [{"type": "text", "text": "Hi"}], "stop_reason": "end_turn",
            "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}})

    said = []
    for provider, other in (("claude", "claude-opus-5-5"), ("codex", "gpt-6.2-sol")):
        seen = []

        async def turn():
            await w.turn(name=provider)
            request = w.requests[-1]
            news = [part for part in request.get("input", ()) if part.get("type") == "configuration_update"]
            seen.append(f"{request['model']} {(request.get('output_config') or (news or [request])[-1]['reasoning'])['effort']}")

        w.hub.set_ponytail(w.room, "full")
        await w.start(provider, name=provider)
        await turn()
        w.steps += [asked] * 3
        await w.hub.set_brain(w.ids[provider], other, "max")
        w.steps.clear()
        await turn()
        await w.stop(provider)
        await w.hub.set_brain(w.ids[provider], None, None)
        w.hub.set_ponytail(w.room, "lite")
        await w.start(name=provider)
        await turn()
        told = "CHANGED \u2014 level: lite" in json.dumps(w.requests[-1], ensure_ascii=False)
        said.append(f"{provider}: {', '.join(seen)}, ponytail {'lite' if told else 'full'}")
        await w.stop(provider)
    return ". ".join(said)


def refuse(why):
    print(why, file=sys.stderr)
    sys.exit(2)


def mount(*what):
    done = subprocess.run(["mount", *map(str, what)], capture_output=True, text=True)
    if done.returncode:
        refuse(f"The space could not be closed: {done.stderr.strip()}")


def close(programs):
    """No network, and nothing of this computer's logins, settings and temporary files. Only this process and its children see that."""
    fcntl.ioctl(socket.socket(), 0x8914, struct.pack("16sh", b"lo", 1))  # SIOCSIFFLAGS, IFF_UP: 127.0.0.1 works
    for path, at in ((Path("/proc/net/route"), 0), (Path("/proc/net/ipv6_route"), -1)):
        if path.exists() and any(line.split()[at] not in ("Iface", "lo") for line in path.read_text().splitlines()):
            refuse("There is a network here. The real programs are started only where there is none.")
    mount("-t", "tmpfs", "none", MADE)
    mount("-t", "tmpfs", "none", "/run")  # sockets that are files work without a network too
    (MADE / "nothing").touch()
    homes = Path("/root"), *Path("/home").iterdir(), Path(os.environ["REAL_HOME"])
    found = {path for home in homes for name in (".claude", ".claude.json", ".codex", ".config/claude*") for path in home.glob(name)}
    for path in (*found, *filter(Path.exists, map(Path, ("/etc/claude-code", "/etc/codex", "/opt/claude-code")))):
        mount(*(("-t", "tmpfs", "none") if path.is_dir() else ("--bind", MADE / "nothing")), path)
        if any(path.iterdir()) if path.is_dir() else path.read_bytes():
            refuse(f"{path} could not be hidden from the real programs.")
    codex_ = (programs / "codex").resolve()
    for name, path in (("claude", (programs / "claude").resolve()), ("codex", codex_), ("codex-code-mode-host", codex_.with_name("codex-code-mode-host"))):
        (MADE / name).touch()
        mount("--bind", path, MADE / name)
        (MADE / f"{name}.py").write_text(f"import os, sys\nos.execv('{MADE / name}', ['{MADE / name}', *sys.argv[1:]])\n")  # the hub starts a Python file
    empty_tmp()


def empty_tmp():
    """The programs find each other in /tmp, by their process numbers. So this computer's is hidden, and each play has one of its own.
    What this test itself has there stays."""
    (MADE / "tmp").mkdir(exist_ok=True)
    mount("--rbind", "/tmp", MADE / "tmp")
    mount("-t", "tmpfs", "none", "/tmp")
    for path in map(Path, (ROOT, sys.prefix, sys.base_prefix)):
        if path.is_relative_to("/tmp"):
            path.mkdir(parents=True, exist_ok=True)
            mount("--bind", MADE / path.relative_to("/"), path)
    subprocess.run(["umount", "--recursive", MADE / "tmp"], check=True)
    os.chdir(ROOT)


def play(name):
    """Play a row in this process, and say what was seen."""
    empty_tmp()
    [function] = [function for function, _, _ in PLAYS if function.__name__ == name]

    async def run():
        w = World(MADE / f"{name}-{os.environ.get('M5_CASE', 'with')}")
        await w.open()
        return await function(w)

    print(asyncio.run(run()), flush=True)
    os._exit(0)


def judge(job):
    """Play a row in a process of its own. Returns whether that is as it has to be, and a line about it."""
    name, case, wanted = job
    begun, env = time.monotonic(), {**os.environ, **({"M5_CASE": case} if case else {})}
    try:
        done = subprocess.run(["unshare", *PROCESSES, sys.executable, "-m", "tests.real_programs", "--play", name],
                              capture_output=True, text=True, timeout=120, env=env)
    except subprocess.TimeoutExpired:
        done = subprocess.CompletedProcess((), 1, "", "it did not end")
    if done.returncode == ANOTHER_LOGIN:
        print("A program has sent a login that is not a made-up one. The run ends here.", flush=True)
        os._exit(1)
    seen = done.stdout.strip() if done.returncode == 0 else " | ".join(done.stderr.strip().splitlines()[-1:]) or f"exit status {done.returncode}"
    line = f"{name:11} {f'without: {case}' if case else 'with':13} {time.monotonic() - begun:4.0f} s  {seen}"
    return seen == wanted, line if seen == wanted else f"{line}\n{'':25} NOT AS WANTED, which is: {wanted}"


def inside(programs, rows):
    close(programs)
    git = lambda *args: subprocess.run(["git", "-c", "safe.directory=*", *args], capture_output=True, text=True).stdout.strip()
    print(f"commit {git('rev-parse', 'HEAD')}{', and files differ from it' if git('status', '--porcelain') else ''}")
    print(f"{platform.platform()}, Python {platform.python_version()}")
    for name in ("claude", "codex"):
        with (MADE / name).open("rb") as program:
            print(f"SHA-256 {hashlib.file_digest(program, 'sha256').hexdigest()}  {name}", flush=True)
    plays = [found for found in PLAYS if not rows or found[0].__name__.split("_")[0].upper() in rows]
    jobs = [(function.__name__, case, seen) for function, wanted, faults in plays for case, seen in {None: wanted, **faults}.items()]
    jobs.sort(key=lambda job: job[0] != "c2_late")  # the longest one first
    with ThreadPoolExecutor(4) as pool:
        results = []
        for fine, line in pool.map(judge, jobs):
            results.append(fine)
            print(line, flush=True)
    played = {function.__name__.split("_")[0] for function, _, _ in plays}
    print(f"rows: {len(played)}, plays: {len(jobs)}, not as wanted: {results.count(False)}")
    sys.exit(0 if played and all(results) else 1)


def fetch(folder):
    """Download both programs, in the versions that the hub accepts. None is started."""
    cpu, triple = {"x86_64": ("x64", "x86_64-unknown-linux-musl"), "aarch64": ("arm64", "aarch64-unknown-linux-musl")}[platform.machine()]
    folder.mkdir(parents=True, exist_ok=True)
    of_codex = [f"package/vendor/{triple}/bin/{name}" for name in ("codex", "codex-code-mode-host")]
    for package, names in ((f"@anthropic-ai/claude-code-linux-{cpu}@{claude.VERSION}", ["package/claude"]),
                           (f"@openai/codex@{codex.VERSION}-linux-{cpu}", of_codex)):
        with tempfile.TemporaryDirectory() as there:
            subprocess.run(["npm", "pack", package], cwd=there, check=True, stdout=subprocess.DEVNULL)
            [archive] = Path(there).glob("*.tgz")
            with tarfile.open(archive) as files:
                for name in names:
                    path = folder / Path(name).name
                    with files.extractfile(name) as source, path.open("wb") as target:
                        shutil.copyfileobj(source, target)
                    path.chmod(0o755)
                    print(path)


def main(args):
    if args and platform.system() != "Linux":
        refuse("This test runs on Linux only.")
    if args[:1] == ["--play"]:
        play(args[1])
    elif args[:1] == ["--inside"]:
        inside(Path(args[1]), args[2:])
    elif len(args) == 2 and args[0] == "fetch":
        fetch(Path(args[1]))
    elif not args or args[0].startswith("-"):
        sys.exit(__doc__)
    else:
        programs = Path(args[0]).resolve()
        if missing := [name for name in ("claude", "codex") if not (programs / name).exists()]:
            refuse(f"{programs} has no {' and no '.join(missing)}. Fetch them first.")
        if missing := [name for name in ("unshare", "git", "bwrap", "socat") if not shutil.which(name, path=PATH)]:
            refuse(f"This test needs {', '.join(missing)}.")
        if (trial := subprocess.run([*SPACE, "true"], capture_output=True, text=True)).returncode:
            refuse(f"This computer cannot close a space without a network: {trial.stderr.strip()}")
        env = {"PATH": PATH, "HOME": str(MADE), "LANG": "C.UTF-8", "GIT_CONFIG_NOSYSTEM": "1", "REAL_HOME": str(Path.home())}
        os.execvpe(SPACE[0], [*SPACE, sys.executable, "-m", "tests.real_programs", "--inside", str(programs), *map(str.upper, args[1:])], env)


if __name__ == "__main__":
    main(sys.argv[1:])
