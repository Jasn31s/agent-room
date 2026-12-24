"""Claude Code: one `claude -p` per agent, stream-json both ways (ARCHITECTURE §3.1).

Approvals do not pass through this adapter: the CLI calls the hub's MCP gate tool itself.
"""
import asyncio
import json
import logging
import signal
import sys
import uuid

from ..hub import ACTIONS
from ..server import ROOM_INSTRUCTIONS
from . import GONE, child_env, loopback
from .process import Child, NotRunning

log = logging.getLogger("agent_room")
VERSION = "2.1.358"  # the CLI version this adapter was verified against (pinned)
PERMISSION_MODE = {"read-only": "manual", "strict": "manual", "workspace": "acceptEdits"}  # §9
REPORTED = {"manual": "default", "acceptEdits": "acceptEdits"}  # what the CLI calls that mode
EDIT_TOOLS = ("Edit", "Write", "NotebookEdit")  # not offered in read-only mode
# What an agent is offered. All else is gone, also what a later version brings: tools that write to the user's other chats
# (SendMessage), start turns by themselves (CronCreate), leave the worktree (EnterWorktree) or the mode (EnterPlanMode).
TOOLS = ("Bash", "Read", *EDIT_TOOLS, "WebFetch", "WebSearch", "Task", "TaskStop", "Skill", "ToolSearch")


def tools(mode):
    return ",".join(t for t in TOOLS if mode != "read-only" or t not in EDIT_TOOLS)


def settings(mode, closed, git):
    """What counts before the user's own settings. `closed`: the folders where Claude would write notes for later chats, unasked.
    `git`: the project's git folder, which its sandbox leaves open."""
    s = {"showThinkingSummaries": True, "crossSessionInbound": "refuse",  # nothing from the user's other chats
         "permissions": {"deny": [*(f"Edit(/{folder}/**)" for folder in closed), "Agent(isolation:*)"],  # no worktree for a helper
                         "ask": ["WebFetch"]},  # else a list of documentation sites is open
         "sandbox": {"autoAllowBashIfSandboxed": False}}  # else the user's own sandbox takes the questions away
    if mode == "workspace":
        s["sandbox"] = {"enabled": True, "autoAllowBashIfSandboxed": True, "filesystem": {"denyWrite": [git]}}
    return s


def classify(name):
    """The §9 action type of a Claude tool, for a `tool` event."""
    if isinstance(name, str) and name.startswith("mcp__"):
        return "mcp_tool"
    return ACTIONS[name][0] if name in ACTIONS else "other"


class Uncertain(Exception):
    """A turn was written and never replayed: the launch has been ended (§3)."""


def _dict(value):
    return value if isinstance(value, dict) else {}


class ClaudeAdapter:
    START_TIMEOUT = 60.0  # seconds for the answers to the start check: with some logins the first took 33 without a network
    ACK_TIMEOUT = 30.0    # seconds for the replay of a user message

    def __init__(self, binary, run, config_dir, cwd, git):
        self.binary, self.run, self.config_dir, self.cwd, self.git = binary, run, config_dir, cwd, git
        self.child = None
        self.asked, self.replays, self.tool_uses = {}, {}, {}

    def expected_config(self, mode):
        return {"version": VERSION, "permissionMode": REPORTED[PERMISSION_MODE[mode]], "gate": "connected"}

    async def start(self, *, mode, resume_id, token, base_url, emit, ask):
        loopback(base_url)
        self.mode, self.emit, self.ask = mode, emit, ask
        mcp = self.run / "mcp.json"  # names the token by placeholder only: no secret on disk
        mcp.write_text(json.dumps({"mcpServers": {name: {
            "type": "http", "url": f"{base_url}/mcp/{name}", "headers": {"Authorization": "Bearer ${AGENT_ROOM_TOKEN}"}}
            for name in ("room", "gate")}}))
        session = resume_id or str(uuid.uuid4())
        closed = self.run.parents[1], self.config_dir or self.run / "config"  # Agent Room's own folder and the account's
        argv = [sys.executable, self.binary, "-p", "--input-format", "stream-json", "--output-format", "stream-json",
                "--verbose", "--replay-user-messages", "--resume" if resume_id else "--session-id", session,
                "--mcp-config", str(mcp), "--permission-prompt-tool", "mcp__gate__permission_prompt",
                "--permission-mode", PERMISSION_MODE[mode], "--settings", json.dumps(settings(mode, closed, self.git)),
                "--setting-sources", "user",  # the project's own files start nothing and allow nothing
                "--tools", tools(mode), "--append-system-prompt", ROOM_INSTRUCTIONS]
        self.child = Child(argv, child_env("claude", self.run, self.config_dir, token), self.cwd, self._message, self._exited)
        await self.child.start()
        version = now = gate = None
        try:  # asked, because the CLI reports nothing by itself before its first message
            async with asyncio.timeout(self.START_TIMEOUT):
                version = _dict(await self._ask_cli("initialize")).get("claude_code_version")
                now = _dict(await self._ask_cli("set_permission_mode", mode=REPORTED[PERMISSION_MODE[mode]])).get("mode")
                # About the gate alone: the status of all servers (mcp_status) would bring the user's keys into the hub.
                gate = "failed" if await self._ask_cli("mcp_reconnect", serverName="gate") is None else "connected"
        except TimeoutError:
            pass
        if version is None and now is None:
            return None  # the CLI reported nothing: the hub refuses the launch (§9)
        if version != VERSION:
            log.warning("claude %s is not the pinned %s", version, VERSION)
        return {"version": version, "permissionMode": now, "gate": gate}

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
        """Returns once the CLI replays the message; raises if it could not be written; ends the launch if no replay comes."""
        message_id = str(uuid.uuid4())
        line = {"type": "user", "message": {"role": "user", "content": text}, "parent_tool_use_id": None, "uuid": message_id,
                "client_composed": True}  # taken as it is: else an @path in it opens that file, unasked
        if steer:
            line["priority"] = "next"
        replayed = self.replays[message_id] = asyncio.get_running_loop().create_future()
        try:
            await self.child.send(line)
            await asyncio.wait_for(replayed, self.ACK_TIMEOUT)
        except NotRunning:
            raise  # nothing was written
        except Exception as e:  # written, and never replayed: cannot tell
            await self.emit({"type": "exit", "detail": "no answer to the user message"})
            raise Uncertain("no replay") from e
        finally:
            self.replays.pop(message_id, None)

    async def interrupt(self):
        """SIGINT; the human's next start resumes the session (§3.1)."""
        self.child.signal(signal.SIGINT)

    async def stop(self):
        if self.child:
            await self.child.stop()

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
        elif kind == "user" and message.get("uuid") in self.replays:
            if not self.replays[message["uuid"]].done():
                self.replays[message["uuid"]].set_result(None)
        elif kind == "user":
            await self._results(message)
        elif kind == "system" and message.get("subtype") == "init":  # each turn begins with it
            if message.get("permissionMode") != REPORTED[PERMISSION_MODE[self.mode]]:
                await self.emit({"type": "violation", "detail": "the CLI reported another permission mode than at its start"})
            if isinstance(message.get("session_id"), str):
                await self.emit({"type": "session", "session_id": message["session_id"]})  # kept from now on: it can be resumed
        elif kind == "system" and message.get("subtype") == "session_state_changed":
            if message.get("state") == "idle":
                await self.emit({"type": "state", "state": "idle"})
        elif kind == "result" and message.get("startup_failure_reason") == "resume_target_not_found":  # and it exits
            await self.emit({"type": "session", "session_id": None})
            await self.emit({"type": "exit", "detail": GONE})
        elif kind == "result":
            await self.emit({"type": "raw", "event": message})  # its usage
            if isinstance(message.get("result"), str):
                await self.emit({"type": "text", "text": message["result"]})
            await self.emit({"type": "state", "state": "idle"})
        else:
            if kind == "assistant":
                content = (message.get("message") or {}).get("content") if isinstance(message.get("message"), dict) else None
                for block in content if isinstance(content, list) else []:
                    if isinstance(block, dict) and block.get("type") == "tool_use":
                        self.tool_uses[block.get("id")] = block.get("name")
            # thinking blocks are never stored; only summaries and usage are kept of a raw event (§7)
            await self.emit({"type": "raw", "event": message})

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
