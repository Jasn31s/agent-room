"""Antigravity through the Agent Client Protocol: one `agy acp --sandbox` per agent (ARCHITECTURE §3.3).

ACP is an open protocol, so nothing here is Antigravity-specific but the mode ids. None of it has
been run against `agy`: a prompt counts as accepted at the first turn update of its own session,
which no ACP message confirms (M2_IMPLEMENTATION.md and M2_REMEDIATION.md, assumptions). Only one
prompt runs at a time, so an update can belong to no other: a steer waits for idle (§4).
"""
import asyncio
import hashlib
import json
import logging
import sys
from pathlib import Path

from jsonschema import Draft202012Validator

from . import child_env, loopback
from .jsonrpc import JsonRpc, RpcError
from .process import Child, NotRunning

log = logging.getLogger("agent_room")
PROTOCOL = 1  # the ACP protocol version this adapter was written against (pinned); no agy release has been seen
MODE_IDS = {"read-only": "plan", "strict": "default", "workspace": "accept-edits"}  # §9
FILE_KINDS = ("edit", "delete", "move", "read")  # asked once per location path
TURN_UPDATES = ("agent_message_chunk", "agent_thought_chunk", "tool_call", "tool_call_update", "plan")  # a turn's own output
STOP_REASONS = ("end_turn", "max_tokens", "max_turn_requests", "refusal", "cancelled")  # StopReason of the pinned schema
KINDS = {"execute": "command", "edit": "file_change", "delete": "file_change", "move": "file_change",
         "read": "file_read", "search": "file_read", "fetch": "network"}
SCHEMA_SHA256 = "20733502ca057586f264ace225f4ce8145fbf2ad7eeef7634cdd09bc86223fd2"  # schema/v1 of @agentclientprotocol/sdk 2.15.0


def _notification_validator():
    """A validator of session/update params against the vendored, pinned ACP schema: only a valid update is evidence."""
    schema = (Path(__file__).parent / "acp_schema.json").read_bytes()
    if hashlib.sha256(schema).hexdigest() != SCHEMA_SHA256:
        raise RuntimeError("the vendored ACP schema is not the pinned one")
    return Draft202012Validator({"$defs": json.loads(schema)["$defs"], "$ref": "#/$defs/SessionNotification"})


NOTIFICATION = _notification_validator()


def classify(kind):
    """The §9 action type of an ACP tool kind, for a `tool` event."""
    return KINDS.get(kind, "other")


class Uncertain(Exception):
    """A prompt was sent and nothing came back: the launch has been ended (§3)."""


class AcpAdapter:
    START_TIMEOUT = 30.0  # seconds for each handshake answer
    ACK_TIMEOUT = 30.0    # seconds for the first session/update after a prompt, or its answer

    def __init__(self, binary, run, config_dir, cwd):
        self.binary, self.run, self.config_dir, self.cwd = binary, run, config_dir, cwd
        self.child = self.rpc = self.session = self.mode_id = self.updated = None
        self.acknowledging = False  # a send waits for its prompt's first update or answer
        self.prompts, self.asking, self.kinds, self.reply = set(), set(), {}, []

    def expected_config(self, mode):
        return {"version": f"acp/{PROTOCOL}", "modeId": MODE_IDS[mode]}

    async def start(self, *, mode, resume_id, token, base_url, emit, ask):
        loopback(base_url)
        self.mode, self.emit, self.ask = mode, emit, ask
        self.child = Child([sys.executable, self.binary, "acp", "--sandbox"],
                           child_env("antigravity", self.run, self.config_dir, token), self.cwd, self._message, self._exited)
        self.rpc = JsonRpc(self.child.send, self._request, self._notification)
        await self.child.start()
        hello = await self._call("initialize", {"protocolVersion": PROTOCOL, "clientCapabilities": {}})  # no fs, no terminal
        servers = [{"type": "http", "name": "room", "url": f"{base_url}/mcp/room",
                    "headers": [{"name": "Authorization", "value": f"Bearer {token}"}]}]
        if resume_id:
            self.session = resume_id  # its mode updates count; the history it replays is no prompt's output (B2)
            session = await self._call("session/load", {"sessionId": resume_id, "cwd": self.cwd, "mcpServers": servers})
        else:
            session = await self._call("session/new", {"cwd": self.cwd, "mcpServers": servers})
            self.session = session["sessionId"]
        modes = session.get("modes") or {}
        self.mode_id = modes.get("currentModeId")
        await emit({"type": "session", "session_id": self.session})
        await self._call("session/set_mode", {"sessionId": self.session, "modeId": MODE_IDS[mode]})
        version = hello.get("protocolVersion")
        if version != PROTOCOL:
            log.warning("ACP protocol version %s is not the pinned %s", version, PROTOCOL)
        # what the agent itself reported: the mode of session/new or session/load, as its updates changed it since
        return {"version": f"acp/{version}" if type(version) is int else None, "modeId": self.mode_id}

    async def _call(self, method, params):
        return await asyncio.wait_for(self.rpc.call(method, params), self.START_TIMEOUT)

    async def send(self, text, steer=False):
        """Returns at the prompt's first turn update or its answer; raises if it was refused or could not be
        written; ends the launch if neither comes. While a prompt runs nothing is sent: nothing in ACP would tell
        a second prompt's updates from the first's, so a steer stays queued for idle (B1)."""
        if not self.child.alive:
            raise NotRunning("the CLI is not running")
        if self.prompts:
            raise RuntimeError("a prompt is running; ACP cannot acknowledge a second one, so it waits for idle")
        self.updated, self.acknowledging = asyncio.get_running_loop().create_future(), True
        prompt = asyncio.create_task(self._prompt({"sessionId": self.session, "prompt": [{"type": "text", "text": text}]}))
        self.prompts.add(prompt)  # before any line can arrive: an update finds the prompt it belongs to
        prompt.add_done_callback(lambda task: task.cancelled() or task.exception())  # its outcome is read here or not at all
        done, _ = await asyncio.wait([prompt, self.updated], timeout=self.ACK_TIMEOUT, return_when=asyncio.FIRST_COMPLETED)
        self.acknowledging = False
        if self.updated in done and self.rpc.waiting("session/prompt"):
            return  # accepted, by inference: unconfirmed until tier 3
        if self.updated in done:  # the answer was read as well, before this send resumed: a refusal wins (R7)
            await asyncio.wait([prompt])
            if isinstance(prompt.exception(), RpcError):
                raise prompt.exception()
            return
        if prompt in done and isinstance(prompt.exception(), (NotRunning, RpcError)):
            raise prompt.exception()  # nothing was written, or the agent refused the prompt before any update
        if prompt in done and prompt.exception() is None and isinstance(prompt.result(), dict) \
                and prompt.result().get("stopReason") in STOP_REASONS:
            return  # answered: the turn ran and is over
        await self.emit({"type": "exit", "detail": "no answer to session/prompt"})  # none, or one that says nothing
        raise Uncertain("session/prompt")

    async def _prompt(self, params):
        refused = True  # until a result is read
        try:
            answer = await self.rpc.call("session/prompt", params)
            refused = False
            return answer
        finally:
            self.prompts.discard(asyncio.current_task())
            if not self.prompts and self.rpc.closed is None:  # the last prompt is answered: the turn is over
                reply, self.reply = "".join(self.reply), []
                # refused before its send resumed, the message goes back to the queue: its text is no reply (R7)
                if reply and not (refused and self.acknowledging):
                    await self.emit({"type": "text", "text": reply})
                await self.emit({"type": "state", "state": "idle"})

    async def interrupt(self):
        await self.rpc.notify("session/cancel", {"sessionId": self.session})
        for judging in list(self.asking):  # ACP: pending permission requests are answered "cancelled"
            judging.cancel()

    async def stop(self):
        if self.child:
            await self.child.stop()
        if self.rpc:
            self.rpc.close("stopped")
            await asyncio.gather(*self.rpc.tasks, *self.prompts, return_exceptions=True)

    async def _message(self, message):
        if message is None or not await self.rpc.feed(message):
            await self.emit({"type": "raw", "event": message})

    async def _exited(self, code):
        self.rpc.close(f"exit {code}")
        await self.emit({"type": "exit", "detail": f"exit status {code}"})

    async def _notification(self, method, params):
        update = params.get("update") if isinstance(params, dict) else None
        kind = update.get("sessionUpdate") if isinstance(update, dict) else None
        if method != "session/update" or kind is None or params.get("sessionId") != self.session:
            return await self.emit({"type": "raw", "event": {"method": method, "params": params}})  # not this session's (B1)
        if kind == "current_mode_update":
            self.mode_id = update.get("currentModeId")
            return
        if not self.rpc.waiting("session/prompt"):
            return  # history that session/load replays, or output after the prompt was answered: no prompt's (B2, R1)
        if kind in TURN_UPDATES and not NOTIFICATION.is_valid(params):
            return  # not valid by the pinned schema: neither evidence nor content; the prompt waits for its answer (R3, R7)
        if kind in TURN_UPDATES and self.updated and not self.updated.done():
            self.updated.set_result(None)
        if kind == "agent_message_chunk":
            content = update.get("content")
            if isinstance(content, dict) and content.get("type") == "text" and isinstance(content.get("text"), str):
                self.reply.append(content["text"])
        elif kind == "agent_thought_chunk":
            pass  # not persisted until live tests show they are summaries (§3.3)
        elif kind in ("tool_call", "tool_call_update"):
            await self._tool(update)
        else:
            await self.emit({"type": "raw", "event": {"method": method, "params": params}})

    async def _tool(self, update):
        call = update.get("toolCallId")
        if update.get("kind") is not None:
            self.kinds[call] = update["kind"]
        if update.get("status") == "completed" and isinstance(self.kinds.get(call), str):
            kind = self.kinds.pop(call)
            await self.emit({"type": "tool", "action": classify(kind), "tool": kind})
            if classify(kind) == "file_change" and self.mode == "read-only":
                await self.emit({"type": "violation", "detail": "a file was changed in read-only mode"})  # §9

    async def _request(self, method, params):
        if method != "session/request_permission" or not isinstance(params, dict):
            raise RpcError(-32601, "not supported by Agent Room")  # no fs/*, no terminal/*: none were advertised
        options = params.get("options") if isinstance(params.get("options"), list) else []
        judging = asyncio.ensure_future(self._judge(params.get("toolCall")))
        self.asking.add(judging)
        try:
            allowed = await judging
        except asyncio.CancelledError:
            if asyncio.current_task().cancelling():
                raise  # this adapter is stopping
            return {"outcome": {"outcome": "cancelled"}}  # the turn was cancelled (session/cancel)
        finally:
            self.asking.discard(judging)
        option = next((o["optionId"] for o in options if isinstance(o, dict) and isinstance(o.get("optionId"), str)
                       and o.get("kind") == ("allow_once" if allowed else "reject_once")), None)
        if allowed and option is None:  # only "always" is offered: never chosen (§9), so the answer is no
            option = next((o["optionId"] for o in options if isinstance(o, dict) and isinstance(o.get("optionId"), str)
                           and o.get("kind") == "reject_once"), None)
        return {"outcome": {"outcome": "selected", "optionId": option}} if option else {"outcome": {"outcome": "cancelled"}}

    async def _judge(self, tool_call):
        """Ask the broker about one tool call: a file tool once per path it names, every answer an explicit yes."""
        tool_call = tool_call if isinstance(tool_call, dict) else {}
        kind, raw = tool_call.get("kind"), tool_call.get("rawInput")
        locations = tool_call.get("locations") if isinstance(tool_call.get("locations"), list) else []
        if kind in FILE_KINDS:
            inputs = [{"path": loc.get("path")} for loc in locations if isinstance(loc, dict)] or [{}]
        else:
            inputs = [raw if isinstance(raw, dict) else {}]
        for tool_input in inputs:
            allowed, _ = await self.ask(kind if isinstance(kind, str) else "other", tool_input)
            if allowed is not True:
                return False
        return True
