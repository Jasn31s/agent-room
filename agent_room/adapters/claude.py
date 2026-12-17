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
from . import child_env, loopback
from .process import Child, NotRunning

log = logging.getLogger("agent_room")
VERSION = "2.1.347"  # the CLI version this adapter was verified against (pinned)
PERMISSION_MODE = {"read-only": "manual", "strict": "manual", "workspace": "acceptEdits"}  # §9
EDIT_TOOLS = ("Edit", "Write", "NotebookEdit")  # removed in read-only mode


def settings(mode):
    s = {"showThinkingSummaries": True}
    if mode == "workspace":
        s["sandbox"] = {"enabled": True, "autoAllowBashIfSandboxed": True}
    return s


def classify(name):
    """The §9 action type of a Claude tool, for a `tool` event."""
    if isinstance(name, str) and name.startswith("mcp__"):
        return "mcp_tool"
    return ACTIONS[name][0] if name in ACTIONS else "other"


class Uncertain(Exception):
    """A turn was written and never replayed: the launch has been ended (§3)."""


class ClaudeAdapter:
    START_TIMEOUT = 30.0  # seconds for the system/init message
    ACK_TIMEOUT = 30.0    # seconds for the replay of a user message

    def __init__(self, binary, run, config_dir, cwd):
        self.binary, self.run, self.config_dir, self.cwd = binary, run, config_dir, cwd
        self.child = self.init = None
        self.replays, self.tool_uses = {}, {}

    def expected_config(self, mode):
        return {"version": VERSION, "permissionMode": PERMISSION_MODE[mode], "gate": "connected"}

    async def start(self, *, mode, resume_id, token, base_url, emit, ask):
        loopback(base_url)
        self.mode, self.emit, self.ask = mode, emit, ask
        mcp = self.run / "mcp.json"  # names the token by placeholder only: no secret on disk
        mcp.write_text(json.dumps({"mcpServers": {name: {
            "type": "http", "url": f"{base_url}/mcp/{name}", "headers": {"Authorization": "Bearer ${AGENT_ROOM_TOKEN}"}}
            for name in ("room", "gate")}}))
        session = resume_id or str(uuid.uuid4())
        argv = [sys.executable, self.binary, "-p", "--input-format", "stream-json", "--output-format", "stream-json",
                "--verbose", "--replay-user-messages", "--resume" if resume_id else "--session-id", session,
                "--mcp-config", str(mcp), "--permission-prompt-tool", "mcp__gate__permission_prompt",
                "--permission-mode", PERMISSION_MODE[mode], "--settings", json.dumps(settings(mode)),
                "--append-system-prompt", ROOM_INSTRUCTIONS]
        if mode == "read-only":
            argv += ["--disallowedTools", ",".join(EDIT_TOOLS)]
        self.init = asyncio.get_running_loop().create_future()
        self.child = Child(argv, child_env("claude", self.run, self.config_dir, token), self.cwd, self._message, self._exited)
        await self.child.start()
        try:
            init = await asyncio.wait_for(asyncio.shield(self.init), self.START_TIMEOUT)
        except TimeoutError:
            init = None
        if not isinstance(init, dict):
            return None  # the CLI reported nothing: the hub refuses the launch (§9)
        sid = init.get("session_id")
        await emit({"type": "session", "session_id": sid if isinstance(sid, str) else session})
        servers = init.get("mcp_servers")
        gate = next((s.get("status") for s in servers if isinstance(s, dict) and s.get("name") == "gate"), None) \
            if isinstance(servers, list) else None
        version = init.get("claude_code_version")
        if version != VERSION:
            log.warning("claude %s is not the pinned %s", version, VERSION)
        return {"version": version, "permissionMode": init.get("permissionMode"), "gate": gate}

    async def send(self, text, steer=False):
        """Returns once the CLI replays the message; raises if it could not be written; ends the launch if no replay comes."""
        message_id = str(uuid.uuid4())
        line = {"type": "user", "message": {"role": "user", "content": text}, "parent_tool_use_id": None, "uuid": message_id}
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
        if self.init and not self.init.done():
            self.init.set_result(None)  # it exited before reporting anything
        await self.emit({"type": "exit", "detail": f"exit status {code}"})

    async def _message(self, message):
        kind = message.get("type") if message else None
        if kind == "user" and message.get("uuid") in self.replays:
            if not self.replays[message["uuid"]].done():
                self.replays[message["uuid"]].set_result(None)
        elif kind == "user":
            await self._results(message)
        elif kind == "system" and message.get("subtype") == "init":
            if not self.init.done():
                self.init.set_result(message)
        elif kind == "system" and message.get("subtype") == "session_state_changed":
            if message.get("state") == "idle":
                await self.emit({"type": "state", "state": "idle"})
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
