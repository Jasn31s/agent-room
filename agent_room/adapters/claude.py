"""Claude Code: one `claude -p` per agent, stream-json both ways (ARCHITECTURE §3.1).

Approvals do not pass through this adapter: the CLI calls the hub's MCP gate tool itself.
"""
import asyncio
import json
import logging
import re
import signal
import unicodedata
import uuid
from contextlib import suppress
from pathlib import Path

from ..hub import ACTIONS, RUN_TIMEOUT
from ..sanitize import persistable
from ..server import instructions
from ..verify import GitError, _git_dirs
from . import GONE, child_env, command, loopback, retrying
from .process import Child, NotRunning

log = logging.getLogger("agent_room")
VERSION = "2.1.358"  # the CLI version this adapter was verified against (pinned)
PERMISSION_MODE = {"read-only": "manual", "strict": "manual", "workspace": "acceptEdits"}  # §9
REPORTED = {"manual": "default", "acceptEdits": "acceptEdits"}  # what the CLI calls that mode
EDIT_TOOLS = ("Edit", "Write", "NotebookEdit")  # not offered in read-only mode
# What an agent is offered. All else is gone, also what a later version brings: tools that write to the user's other chats
# (SendMessage), start turns by themselves (CronCreate), leave the worktree (EnterWorktree) or the mode (EnterPlanMode).
TOOLS = ("Bash", "Read", *EDIT_TOOLS, "WebFetch", "WebSearch", "Task", "TaskStop", "Skill", "ToolSearch")
# What the hub's two MCP servers need. The AI gets the room's tools described, not only named. A command in the sandbox takes its time, and may
# wait for the one before it. And a request at the gate waits a week
# for the human (in ms): without a limit of its own Claude gives up after five minutes, and an Allow after that does nothing.
MCP = {"room": {"alwaysLoad": True, "timeout": 2 * RUN_TIMEOUT * 1000}, "gate": {"timeout": 7 * 24 * 3600 * 1000}}
# What Claude writes in a project unasked, in every mode: notes of its helpers for later chats, and programs for its desktop app.
UNASKED = ("agent-memory/**", "agent-memory-local/**", "launch.json")
LOGINS = "~/Library/Keychains", "~/.config/gh"  # its sandbox leaves them open, and a command there does not ask: it could read the logins and the API key (§6), and that of GitHub (§10.5)
NOT_HERE = "not available in Agent Room"
TOKENS = ("inputTokens", "outputTokens", "cacheReadInputTokens", "cacheCreationInputTokens")


def tools(mode, boxed=False):
    """`boxed`: it works in the hub's sandbox (§10.4), so it gets none of these."""
    return "" if boxed else ",".join(t for t in TOOLS if mode != "read-only" or t not in EDIT_TOOLS)


def _literal(folder):
    """A folder in a permission rule. That is a pattern, and a folder may be called [work]. A backslash is read twice there, and one
    before a ? is not understood: that stays, and stands for any letter."""
    return re.sub(r"([][*! ])", r"\\\1", str(folder).replace("\\", "\\" * 4))


def settings(mode, closed, here, git, boxed=False):
    """What counts before the user's own settings. `closed`: the folders where Claude would write notes for later chats, unasked.
    `here`: the folder that it works in. `git`: the project's git folder, which its sandbox leaves open. `boxed`: as in tools()."""
    closed = [unicodedata.normalize("NFC", str(folder)) for folder in closed]  # an accent is one letter in what Claude calls its own folder
    s = {"showThinkingSummaries": True, "crossSessionInbound": "refuse",  # nothing from the user's other chats
         "disableClaudeAiConnectors": True,  # nor their mail and files, which come with a login at claude.ai
         "permissions": {"deny": [*(f"Edit(/{_literal(folder)}/**)" for folder in closed),
                                  *(f"Edit(/{_literal(here)}/**/.claude/{name})" for name in UNASKED), "Agent(isolation:*)"],  # no worktree for a helper,
                         "ask": ["WebFetch"]},  # else a list of documentation sites is open
         "hooks": {"WorktreeCreate": [{"hooks": [{"type": "command", "command": "false"}]}]},  # also if its own definition wants one
         "sandbox": {"autoAllowBashIfSandboxed": False},  # else the user's own sandbox takes the questions away
         "env": {"CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1"}}  # what ends in the background starts turns that nobody asked for
    if mode == "workspace":
        s["sandbox"] = {"enabled": True, "failIfUnavailable": True,  # else commands run without it when it cannot start
                        "autoAllowBashIfSandboxed": True, "filesystem": {"disabled": False, "denyWrite": [git]},
                        "credentials": {"envVars": [{"name": "AGENT_ROOM_TOKEN", "mode": "deny"}],  # a command is not the agent
                                        "files": [{"path": path, "mode": "deny"} for path in LOGINS]}}  # not denyRead: an allowRead of the user's own would lift that
    if boxed:  # the program itself is outside: it starts no hook of the user's with what the AI wrote, and tells no names of files from a home folder with git
        s |= {"disableAllHooks": True, "includeGitInstructions": False}
    return s


def classify(name):
    """The §9 action type of a Claude tool, for a `tool` event."""
    if isinstance(name, str) and name.startswith("mcp__"):
        return "mcp_tool"
    return ACTIONS[name][0] if name in ACTIONS else "other"


class Uncertain(Exception):
    """A message was written, and the CLI never said that it has it: the launch has been ended (§3)."""


def _ours(text, failed):
    """Its words when it has failed name a command of its own window. The room has none of those."""
    return re.sub("(Please r|R)un /login( to sign in again)?", "Connect it again under Accounts", text) if failed else text


def _dict(value):
    return value if isinstance(value, dict) else {}


class ClaudeAdapter:
    START_TIMEOUT = 60.0  # seconds for the answers to the start check: with some logins the first took 33 without a network
    ACK_TIMEOUT = 30.0    # seconds until the CLI has a message in its queue

    def __init__(self, binary, run, config_dir, cwd, repository, live=False, choice={}):
        """`repository`: the project's folder if its agents work in git worktrees, else None. `choice`: as in Hub.choices, and the level of `ponytail`."""
        self.choice, self.named = choice, choice.get("model")  # named: the model that the human chose, None for its own
        self.binary, self.run, self.config_dir, self.cwd, self.repository, self.live = binary, run, config_dir, cwd, repository, live
        self.child = None
        self.asked, self.sent, self.tool_uses, self.tasks = {}, {}, {}, set()
        self.noted = asyncio.Event()  # the hub has the id of the conversation
        self.waits = False  # the human knows that this turn waits for an answer of the model
        self.said = None, ""  # the last message of the model in this turn that has words, and all of them
        self.model = None   # the one that it says it works with, by its full name

    def expected_config(self, mode):
        return {"version": VERSION, "permissionMode": REPORTED[PERMISSION_MODE[mode]], "gate": "connected"}

    async def start(self, *, mode, resume_id, token, base_url, emit, ask):
        loopback(base_url)
        self.mode, self.emit, self.ask = mode, emit, ask
        mcp = self.run / "mcp.json"  # names the token by placeholder only: no secret on disk
        mcp.write_text(json.dumps({"mcpServers": {name: {
            "type": "http", "url": f"{base_url}/mcp/{name}", "headers": {"Authorization": "Bearer ${AGENT_ROOM_TOKEN}"}, **MCP[name]}
            for name in ("room", "gate")}}))
        self.session = session = resume_id or str(uuid.uuid4())
        closed = self.run.parents[1], self.config_dir or self.run / "config"  # Agent Room's own folder and the account's
        here = Path(self.cwd).resolve()
        git = _git_dirs(self.repository)[1] if self.repository else here / ".git"  # what all worktrees share. A folder without one gets none
        if mode == "workspace" and re.search(r"[][*?]", f"{here}{git}"):  # its sandbox takes a path for a pattern
            raise GitError("its folder has one of the signs * ? [ ] in its path, and Claude Code's sandbox may not hold there. Rename the folder, "
                           "or give the agent another access level.")
        argv = [*command(self.binary, self.live), "-p", "--input-format", "stream-json", "--output-format", "stream-json",
                "--verbose", "--replay-user-messages", "--resume" if resume_id else "--session-id", session,
                "--mcp-config", str(mcp), "--permission-prompt-tool", "mcp__gate__permission_prompt",
                "--permission-mode", PERMISSION_MODE[mode], "--settings", json.dumps(settings(mode, closed, here, str(git), "box" in self.choice)),
                "--setting-sources", "user",  # the project's own files start nothing and allow nothing
                *(part for what in ("model", "effort") if what in self.choice for part in (f"--{what}", self.choice[what])),
                "--tools", tools(mode, "box" in self.choice),
                # And no tool servers of the user's: they would be a way around the sandbox. The hub judges each call of its own tools itself.
                *(("--strict-mcp-config", "--allowedTools", "mcp__room") if "box" in self.choice else ()), "--append-system-prompt", instructions(self.choice)]
        self.child = Child(argv, child_env("claude", self.run, self.config_dir, token, self.live), self.cwd, self._message, self._exited)
        await self.child.start()
        version = now = gate = None
        try:  # asked, because the CLI reports nothing by itself before its first message
            async with asyncio.timeout(self.START_TIMEOUT):
                version = _dict(await self._ask_cli("initialize")).get("claude_code_version")
                now = _dict(await self._ask_cli("set_permission_mode", mode=REPORTED[PERMISSION_MODE[mode]])).get("mode")
                # About the gate alone: the status of all servers (mcp_status) would bring the user's keys into the hub.
                gate = "failed" if await self._ask_cli("mcp_reconnect", serverName="gate") is None else "connected"
                if resume_id and not self.named:  # else it goes on with the model that the conversation had last
                    await self._ask_cli("set_model", model="default")
        except TimeoutError:
            pass
        if version is None and now is None:
            return None  # the CLI reported nothing: the hub refuses the launch (§9)
        if version != VERSION:
            log.warning("claude %s is not the pinned %s", version, VERSION)
        return {"version": version, "permissionMode": now, "gate": gate}

    async def think(self, model=None, effort=None):
        """The model from its next step on, and the thinking level from its next turn on. None is its own choice. Returns why not, or None."""
        async with asyncio.timeout(self.ACK_TIMEOUT):  # it asks Anthropic whether the account has that model
            if await self._ask_cli("set_model", model=model or "default") is None:
                return "Claude Code did not take that model. Either your account doesn't have it, or Claude Code can't reach Anthropic right now"
            if self.named and not model:
                self.model = None  # which one its own is, it says with its next turn
            self.named = model
            if await self._ask_cli("apply_flag_settings", settings={"effortLevel": effort}) is None:
                return "Claude Code did not take that thinking level"

    async def _ask_cli(self, subtype, **more):
        """The CLI's answer to a control request; None if it refused it, or is gone."""
        request_id = str(uuid.uuid4())
        answer = self.asked[request_id] = asyncio.get_running_loop().create_future()
        try:
            await self.child.send({"type": "control_request", "request_id": request_id, "request": {"subtype": subtype, **more}})
            return await answer
        except NotRunning:
            return None
        finally:
            del self.asked[request_id]

    async def send(self, text, steer=False):
        """Returns once the CLI has begun with the message; raises if it could not be written; ends the launch if it is not even queued."""
        message_id = str(uuid.uuid4())
        line = {"type": "user", "message": {"role": "user", "content": text}, "parent_tool_use_id": None, "uuid": message_id,
                "client_composed": True}  # taken as it is: else an @path in it opens that file, unasked
        if steer:
            line["priority"] = "next"
        queued, begun = self.sent[message_id] = asyncio.Event(), asyncio.Event()
        try:
            async with asyncio.timeout(self.ACK_TIMEOUT):  # it says that at once
                await self.child.send(line)
                await queued.wait()
            await begun.wait()  # however long that takes: a step that still runs comes first, or a slow tool server of the user's
            await self.noted.wait()  # after a crash before that, nobody could go on with the conversation: the message comes again
        except NotRunning:
            raise  # nothing was written
        except Exception as e:  # written, and never replayed: cannot tell
            await self.emit({"type": "exit", "detail": "no answer to the user message"})
            raise Uncertain("not queued") from e
        finally:
            del self.sent[message_id]

    async def interrupt(self):
        """SIGINT; the human's next start resumes the session (§3.1)."""
        self.child.signal(signal.SIGINT)

    async def stop(self):
        if self.child:
            await self.child.stop()
        for task in self.tasks:
            task.cancel()  # nobody reads that answer any more
        await asyncio.gather(*self.tasks, return_exceptions=True)

    async def _exited(self, code):
        for answer in self.asked.values():
            if not answer.done():
                answer.set_result(None)  # it exited before it answered
        await self.emit({"type": "exit", "detail": f"exit status {code}"})

    async def _message(self, message):
        kind = message.get("type") if message else None
        if kind == "control_response":
            answer = _dict(message.get("response"))
            asked = self.asked.get(answer.get("request_id"))
            if asked and not asked.done():
                asked.set_result(_dict(answer.get("response")) if answer.get("subtype") == "success" else None)
        elif kind == "control_request":  # answered beside the reading, which must never wait until the CLI reads
            task = asyncio.create_task(self._refuse(message.get("request_id"), _dict(message.get("request"))))
            self.tasks.add(task)
            task.add_done_callback(self.tasks.discard)
        elif kind == "command_lifecycle" and message.get("command_uuid") in self.sent:
            queued, begun = self.sent[message["command_uuid"]]
            if message.get("state") in ("queued", "started"):
                queued.set()
            if message.get("state") == "started":  # before send() returns: else the hub would offer the next turn in the middle of this one
                await self.emit({"type": "state", "state": "running"})
                begun.set()
        elif kind == "user" and message.get("uuid") in self.sent:  # its replay, which comes only with the model's first words
            for event in self.sent[message["uuid"]]:
                event.set()
            if not self.noted.is_set():  # the first line of the turn was lost
                await self._note(message)
        elif kind == "user":
            await self._results(message)
        elif kind == "system" and message.get("subtype") == "init":  # each turn begins with it
            if message.get("permissionMode") != REPORTED[PERMISSION_MODE[self.mode]]:
                await self.emit({"type": "violation", "detail": "the CLI reported another permission mode than at its start"})
            has = message.get("tools")
            if "box" in self.choice and not (isinstance(has, list) and all(isinstance(name, str) and name.startswith("mcp__room__") for name in has)):
                await self.emit({"type": "violation", "detail": "the CLI has tools that would work outside the sandbox"})
            self.waits = False
            self.model = message.get("model") if isinstance(message.get("model"), str) else None
            await self.emit({"type": "state", "state": "running"})  # also a turn for a message that had to wait
            await self._note(message)
        elif kind == "system" and message.get("subtype") == "api_retry" and not self.waits:  # it tries ten times, for minutes, and would say nothing
            self.waits = True
            await self.emit({"type": "text", "text": retrying("Anthropic", "Claude Code", message.get("error_status"))})
        elif kind == "system" and message.get("subtype") == "session_state_changed":
            if message.get("state") == "idle":
                await self.emit({"type": "state", "state": "idle"})
        elif kind == "result" and message.get("startup_failure_reason") == "resume_target_not_found":  # and it exits
            await self.emit({"type": "session", "session_id": None})
            await self.emit({"type": "exit", "detail": GONE})
        elif kind == "result":
            if not self.noted.is_set() and any(begun.is_set() for _, begun in self.sent.values()):  # and the replay was lost too
                await self._note(message)
            await self.emit({"type": "raw", "event": message})  # its usage
            models = [m for m in _dict(message.get("modelUsage")).values() if isinstance(m, dict)]
            if models:  # those of the whole conversation so far, its helpers among them
                await self.emit({"type": "usage", "total_cost_usd": message.get("total_cost_usd"),
                                 "total_tokens": sum(n for m in models for what in TOKENS if type(n := m.get(what)) is int)})
            if isinstance(message.get("result"), str) and message["result"] != self.said[1]:  # mostly that last message once more
                await self.emit({"type": "text", "text": _ours(message["result"], message.get("is_error"))})
            self.said = None, ""
            await self.emit({"type": "state", "state": "idle"})
        else:
            if kind == "assistant":  # its words reach the room as it says them, but not those of a helper of its own
                content = (message.get("message") or {}).get("content") if isinstance(message.get("message"), dict) else None
                for block in content if isinstance(content, list) else []:
                    if isinstance(block, dict) and block.get("type") == "tool_use":
                        self.tool_uses[block.get("id")] = block.get("name")
                    elif isinstance(block, dict) and isinstance(block.get("text"), str) and block.get("type") == "text" and message.get("parent_tool_use_id") is None:
                        part_of = message["message"].get("id")  # each line has one part of a message
                        self.said = part_of, (self.said[1] if part_of == self.said[0] else "") + block["text"]
                        await self.emit({"type": "text", "text": _ours(block["text"], message.get("error"))})
            # thinking blocks are never stored; only summaries and usage are kept of a raw event (§7)
            await self.emit({"type": "raw", "event": message})

    async def _note(self, message):
        """The hub keeps the id of the conversation from now on: it can be resumed. If Claude names none that the hub can keep, that is
        the one it was started with. Else the next start would know nothing of this conversation."""
        event = {"type": "session", "session_id": message.get("session_id") or self.session}
        await self.emit(event if persistable(event) else {**event, "session_id": self.session})
        self.noted.set()

    async def _refuse(self, request_id, request):
        """What the CLI asks its host: network for a command in its sandbox, an answer for a tool server. Nobody answers that here, and it
        would wait for ever. So it gets a no, and the request is on record, like what Codex asks outside its approvals (§9)."""
        tool = request.get("tool_name") if request.get("subtype") == "can_use_tool" else None
        await self.ask(f"host.{tool or request.get('subtype')}", _dict(request.get("input")) if tool else request)
        no = {"subtype": "success", "response": {"behavior": "deny", "message": NOT_HERE}} if tool else {"subtype": "error", "error": NOT_HERE}
        with suppress(Exception):  # the CLI is gone; nobody is waiting for the answer
            await self.child.send({"type": "control_response", "response": {"request_id": request_id, **no}})

    async def _results(self, message):
        content = message.get("message", {}).get("content") if isinstance(message.get("message"), dict) else None
        for block in content if isinstance(content, list) else []:
            if not (isinstance(block, dict) and block.get("type") == "tool_result"):
                continue
            name = self.tool_uses.pop(block.get("tool_use_id"), None)
            if not isinstance(name, str):
                continue
            await self.emit({"type": "tool", "action": classify(name), "tool": name})
            if name in EDIT_TOOLS and self.mode == "read-only" and block.get("is_error") is not True:
                await self.emit({"type": "violation", "detail": "a file was changed in read-only mode"})  # §9
