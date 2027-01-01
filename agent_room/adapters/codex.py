"""Codex: one `codex app-server` per agent, JSON-RPC 2.0 over stdio (ARCHITECTURE §3.2)."""
import asyncio
import errno
import hashlib
import json
import logging
import os
import re
from contextlib import suppress
from pathlib import Path

from ..hub import RUN_TIMEOUT
from ..server import instructions
from ..verify import GitError
from . import GONE, child_env, command, loopback, retrying
from .jsonrpc import JsonRpc, RpcError
from .process import Child, NotRunning

log = logging.getLogger("agent_room")
VERSION = "0.180.0"  # the CLI version this adapter was verified against (pinned)
SANDBOX = {"read-only": "read-only", "strict": "read-only", "workspace": "workspace-write"}  # §9
# What the CLI says of that sandbox. All of it is compared: a field that is looser, or new, is a mismatch.
REPORTED = {"read-only": {"type": "readOnly", "networkAccess": False},
            "workspace-write": {"type": "workspaceWrite", "networkAccess": False, "writableRoots": [],
                                "excludeTmpdirEnvVar": False, "excludeSlashTmp": False}}
# Labels of a request, not what it asks to do. The last three differ between two requests for the same command.
# For an agent in the hub's sandbox (§10.4): Codex has no place where a command or an edit could take place, and none of its own tools for that.
NO_PLACE = {"CODEX_EXEC_SERVER_URL": "none"}
NO_TOOLS = dict.fromkeys(("shell_tool", "unified_exec", "view_image", "image_generation", "tool_suggest", "plugins", "hooks"), False)
IDS = ("threadId", "turnId", "itemId", "approvalId", "reason", "startedAtMs", "proposedExecpolicyAmendment", "availableDecisions")
TOOLS = {"commandExecution": "command", "fileChange": "file_change", "mcpToolCall": "mcp_tool", "webSearch": "network"}


def untrusted(cwd):
    """The setting that keeps a project's own .codex/ out. For the real path of the folder and of each one above it, because Codex
    judges each by itself. On the command line, because it reads some of them before the first call."""
    real = Path(cwd).resolve()
    return "projects={" + ",".join(json.dumps(str(p), ensure_ascii=False) + '={trust_level="untrusted"}' for p in (real, *real.parents)) + "}"


def _whole(change):
    """Whether an edit says all that the human has to see of a file: which one, what happens to it, and the text."""
    kind = change.get("kind") if isinstance(change, dict) else None
    return isinstance(kind, dict) and kind.get("type") in ("add", "delete", "update") \
        and isinstance(change.get("path"), str) and isinstance(change.get("diff"), str)


def _plain(message):
    """What an error says. Some are the service's own answer, as JSON (ChatGPT's is not like the API's), and some end with the address that was asked."""
    with suppress(ValueError, LookupError, TypeError):
        answer = json.loads(message)
        said = answer["detail"] if "detail" in answer else answer["error"]["message"]
        message = said if isinstance(said, str) else message
    message = re.sub(r"Please (log out and )?sign in again", "Connect it again under Accounts", message)  # as in claude.py's _ours()
    return re.sub(r", url: \S+(, [\w -]+: \S+)*$", "", message)


def _status(error):
    """The HTTP status that a request to OpenAI got, if it got one."""
    info = error.get("codexErrorInfo") if isinstance(error, dict) else None
    return next((kind.get("httpStatusCode") for kind in info.values() if isinstance(kind, dict)), None) if isinstance(info, dict) else None


def classify(item_type):
    """The §9 action type of a Codex item, for a `tool` event."""
    return TOOLS.get(item_type, "other")


class Uncertain(Exception):
    """A turn was sent and the CLI's answer never came: the launch has been ended (§3)."""


class CodexAdapter:
    START_TIMEOUT = 30.0  # seconds for each handshake answer
    ACK_TIMEOUT = 30.0    # seconds for the answer to turn/start or turn/steer

    def __init__(self, binary, run, config_dir, cwd, live=False, choice={}):
        self.binary, self.run, self.config_dir, self.cwd, self.live, self.choice = binary, run, config_dir, cwd, live, choice  # as in ClaudeAdapter
        self.child = self.rpc = None
        self.boxed = "box" in choice  # in the hub's sandbox (§10.4)
        self.thread_id = self.turn_id = None
        self.items, self.finished = {}, set()  # finished: the turns this launch ended, a record only
        self.model = None  # the one that it says it works with
        self.own, self.brain = {}, {}  # the model and thinking level that it began with, where the human chose none, and what each turn is asked for since they changed that
        self.tokens = None  # what the whole conversation took so far
        self.held = None  # while a turn/start is unanswered: the turn frames read meanwhile, else None
        self.steers = {}  # the texts that wait to be taken into the running turn, each with a future: whether it was
        self.waits = False  # in this turn it has said that OpenAI does not answer

    def expected_config(self, mode):
        return {"version": VERSION, "approvalPolicy": "on-request", "approvalsReviewer": "user",
                "sandbox": json.dumps(REPORTED[SANDBOX[mode]], sort_keys=True)}

    async def start(self, *, mode, resume_id, token, base_url, emit, ask):
        loopback(base_url)
        self.mode, self.emit, self.ask = mode, emit, ask
        self.child = Child([*command(self.binary, self.live), "app-server", "-c", untrusted(self.cwd)],
                           {**child_env("codex", self.run, self.config_dir, token, self.live), **(NO_PLACE if self.boxed else {})}, self.cwd, self._message, self._exited)
        self.rpc = JsonRpc(self.child.send, self._request, self._notification)
        try:
            await self.child.start()
        except OSError as e:
            if e.errno != errno.E2BIG:
                raise
            raise GitError("its folder is too deep: Codex has to be told every folder above it, and this computer does not take a "
                           "command that long. Use a project with a shorter path.") from None  # leaving one out would let it obey the project
        hello = await self._call("initialize", {"clientInfo": {"name": "agent-room", "version": "0.1.0"},
                                               "capabilities": {"experimentalApi": True}})  # interrupt() needs it
        await self.rpc.notify("initialized")
        others, skills = {}, []
        if self.boxed:  # tool servers of the user's would be a way around the sandbox. Only their names are looked at
            theirs = (await self._call("config/read", {"includeLayers": False}))["config"].get("mcp_servers") or {}
            others = {name: {"enabled": False} for name in theirs if name != "room"}
            # So would their skills: `$name` in a message, also in what a test printed, has Codex itself read the file into the conversation.
            # shortcut: those that are there now; one that the user makes later is off from the next start on.
            listed = (await self._call("skills/list", {"cwds": [str(self.cwd)], "forceReload": True}))["data"]
            skills = [{"name": name, "enabled": False} for name in sorted({skill["name"] for place in listed for skill in place["skills"]})]
        policy = {"cwd": self.cwd, "approvalPolicy": "on-request", "approvalsReviewer": "user", "sandbox": SANDBOX[mode],
                  "developerInstructions": instructions(self.choice),
                  **({"model": self.choice["model"]} if "model" in self.choice else {}),
                  "config": {**({"model_reasoning_effort": self.choice["effort"]} if "effort" in self.choice else {}),
                             "features": {"apps": False,  # no connectors of the user's ChatGPT account
                                          "goals": False,  # no turns that nobody asked for
                                          "multi_agent_v2": False,  # no helpers: they go on after an interrupt
                                          **(NO_TOOLS if self.boxed else {})},
                             **({"skills": {"config": skills}} if skills else {}),
                             "agents": {"enabled": False},  # this too, for each of the two brings them
                             "shell_environment_policy": {"exclude": ["AGENT_ROOM_TOKEN"]},  # a command is not the agent
                             "web_search": "disabled" if self.boxed else "cached",  # OpenAI's own copy of the web; "live" opens any address, unasked
                             "sandbox_workspace_write": {"network_access": False, "writable_roots": [],
                                                         "exclude_tmpdir_env_var": False, "exclude_slash_tmp": False},
                             "mcp_servers": {**others, "room": {"url": f"{base_url}/mcp/room", "bearer_token_env_var": "AGENT_ROOM_TOKEN",
                                                      # A command in the sandbox takes its time, and may wait for the one before it.
                                                      **({"tool_timeout_sec": 2 * RUN_TIMEOUT} if self.boxed else {}),
                                                      "default_tools_approval_mode": "approve"}}}}  # the hub judges each call (§9)
        if resume_id and not {"model", "effort"} & self.choice.keys():
            # Codex goes on with the model and level of the last turn, which the human may have taken back since, unless it is told one
            # of these three. The provider is the one that changes nothing.
            with suppress(RpcError):  # of a conversation that is gone: the next call says so
                policy["modelProvider"] = (await self._call("thread/read", {"threadId": resume_id}))["thread"]["modelProvider"]
        try:
            thread = await (self._call("thread/resume", {"threadId": resume_id, "excludeTurns": True, **policy}) if resume_id
                            else self._call("thread/start", policy))
        except RpcError as e:
            if (e.code, e.message) == (-32600, f"no rollout found for thread id {resume_id}"):  # any other error may pass
                await emit({"type": "session", "session_id": None})
                await emit({"type": "exit", "detail": GONE})
            raise
        self.thread_id = thread["thread"]["id"]
        self.model = thread.get("model")
        self.own = {name: thread.get(key) for name, key in (("model", "model"), ("effort", "reasoningEffort")) if name not in self.choice}
        agent = hello.get("userAgent")
        version = re.match(r"[^/\s]+/(\S+)", agent) if isinstance(agent, str) else None  # unconfirmed format: tier 3
        if version and version[1] != VERSION:
            log.warning("codex %s is not the pinned %s", version[1], VERSION)
        return {"version": version and version[1], "approvalPolicy": thread.get("approvalPolicy"),
                "approvalsReviewer": thread.get("approvalsReviewer"), "sandbox": json.dumps(thread.get("sandbox"), sort_keys=True)}

    async def think(self, model=None, effort=None):
        """From its next turn on. None is its own choice, and that has to be named: Codex keeps what the turn before had. Returns why not, or None."""
        listed = {m["model"]: m for m in (await self._call("model/list", {"includeHidden": True}))["data"]}
        model = model or self.own.get("model") or next(name for name, m in listed.items() if m["isDefault"])
        known, own = listed.get(model), model == self.own.get("model")
        if not known and not own:  # the user's own settings can name one that is not in the list
            return f"this Codex has no model {model}"
        effort = effort or own and self.own.get("effort") or known and known["defaultReasoningEffort"]
        if known and effort not in [e["reasoningEffort"] for e in known["supportedReasoningEfforts"]]:
            return f"{known['displayName']} does not have that thinking level"
        self.model, self.brain = model, {"model": model, **({"effort": effort} if effort else {})}

    async def _call(self, method, params):
        return await asyncio.wait_for(self.rpc.call(method, params), self.START_TIMEOUT)

    async def send(self, text, steer=False):
        """Returns once Codex answered turn/start, or has taken a steer into the turn; raises if it refused, or if that turn
        ended first; ends the launch if it never answers."""
        params = {"threadId": self.thread_id, "input": [{"type": "text", "text": text}]}
        if steer:
            if not self.turn_id:
                raise RuntimeError("no running turn to join")
            method, params = "turn/steer", {"threadId": self.thread_id, "expectedTurnId": self.turn_id, "input": params["input"]}
            taken = self.steers[text] = asyncio.get_running_loop().create_future()  # here, for it may be taken before the answer is read
        else:
            # No place either if a file of the user's names one (environments.toml), which counts more than NO_PLACE.
            method, params = "turn/start", {**params, "summary": "auto", **self.brain, **({"environments": []} if self.boxed else {})}
            self.held = []
            self.waits = False
        try:
            result = await asyncio.wait_for(self.rpc.call(method, params), self.ACK_TIMEOUT)
        except (NotRunning, RpcError):
            raise  # nothing was sent, or Codex answered no
        except Exception as e:  # sent, and no answer came: cannot tell
            await self.emit({"type": "exit", "detail": f"no answer to {method}"})
            raise Uncertain(method) from e
        finally:
            held, self.held = self.held, None  # answered or not, this turn/start waits no more
        turn = result.get("turn") if isinstance(result, dict) else None
        named = isinstance(turn, dict) and isinstance(turn.get("id"), str) and turn["id"] != ""
        if not isinstance(result, dict) or (not steer and not named):
            await self.emit({"type": "exit", "detail": f"unusable answer to {method}"})  # a success that names no turn
            raise Uncertain(method)
        # Only this answer ties a turn to the send. What was read before it was held: each frame acts now if it names
        # this turn, in the order it came; a completion among them means the turn ran to completion already (R6, R9).
        if not steer:
            self.turn_id = turn["id"]
            await self.emit({"type": "session", "session_id": self.thread_id})  # kept from now on: it can be resumed
            for frame in held:
                await self._owned(*frame)
        elif not await taken:  # the answer only said that Codex has put it in its own queue, which an interrupt empties
            raise RuntimeError("the turn ended before Codex took the message")

    async def interrupt(self):
        if not self.turn_id:  # turn/start not answered yet, or no turn running: say so rather than drop it
            raise RuntimeError("no turn to interrupt: Codex has not named a running turn")
        try:
            await asyncio.wait_for(self.rpc.call("turn/interrupt", {"threadId": self.thread_id, "turnId": self.turn_id}),
                                   self.ACK_TIMEOUT)
        except RpcError:
            if self.turn_id:
                raise  # else it has just ended by itself, and what it had started is still to be ended
        await asyncio.wait_for(self.rpc.call("thread/backgroundTerminals/clean", {"threadId": self.thread_id}),
                               self.ACK_TIMEOUT)  # the turn is over, and what it had started would go on

    async def stop(self):
        if self.child:
            await self.child.stop()
        if self.rpc:
            self.rpc.close("stopped")
            await asyncio.gather(*self.rpc.tasks, return_exceptions=True)

    async def _message(self, message):
        if message is None or not await self.rpc.feed(message):
            await self.emit({"type": "raw", "event": message})  # only summaries and usage are kept (§7)

    async def _exited(self, code):
        self.rpc.close(f"exit {code}")
        await self.emit({"type": "exit", "detail": f"exit status {code}"})

    async def _notification(self, method, params):
        params = params if isinstance(params, dict) else {}
        item = params.get("item") if isinstance(params.get("item"), dict) else {}
        turn = params.get("turn") if isinstance(params.get("turn"), dict) else {}
        if method == "thread/tokenUsage/updated" and params.get("threadId") == self.thread_id:
            usage = params.get("tokenUsage")
            total = usage.get("total") if isinstance(usage, dict) else None
            self.tokens = total.get("totalTokens") if isinstance(total, dict) else self.tokens
        if method == "turn/started":
            pass  # names no turn: only the turn/start answer does, matched to its request (R6)
        elif method in ("turn/completed", "item/completed", "error"):
            await self._actions(params, item)
            if self.held is not None:
                self.held.append((method, params))  # no turn is named yet: kept until the turn/start answer names one
            else:
                await self._owned(method, params)
        elif method == "item/started" and isinstance(item.get("id"), str):
            self.items[item["id"]] = item  # a fileChange approval names its item; the item has the paths
            content = item.get("content") if item.get("type") == "userMessage" else None
            said = [part.get("text") for part in content if isinstance(part, dict)] if isinstance(content, list) else []
            for text, taken in self.steers.items():
                if text in said and not taken.done():
                    taken.set_result(True)
        else:
            await self.emit({"type": "raw", "event": {"method": method, "params": params}})

    async def _owned(self, method, params):
        """A turn's completion or item acts only if it names the turn this launch runs; any other is stale (R4, R9)."""
        if method == "turn/completed":
            done = params["turn"].get("id") if isinstance(params.get("turn"), dict) else None
            if self.turn_id and done == self.turn_id:
                error = params["turn"].get("error")
                if isinstance(error, dict) and isinstance(error.get("message"), str):  # an expired login, a used-up plan
                    await self.emit({"type": "text", "text": f"(Codex could not finish this turn: {_plain(error['message'])})"})
                await self._end(done)
        elif self.turn_id and params.get("turnId") == self.turn_id:
            if method == "item/completed":
                await self._completed(params["item"] if isinstance(params.get("item"), dict) else {})
            elif params.get("willRetry") is True and not self.waits:  # without a network it tries for ever, and would say nothing
                self.waits = True
                await self.emit({"type": "text", "text": retrying("OpenAI", "Codex", _status(params.get("error")))})

    async def _end(self, turn):
        """The turn this launch runs is over, and the agent is idle. What it has not taken by now it never will."""
        self.finished.add(turn)
        self.turn_id = None
        for taken in self.steers.values():
            if not taken.done():
                taken.set_result(False)
        self.steers.clear()
        if self.tokens:
            await self.emit({"type": "usage", "total_tokens": self.tokens})
        await self.emit({"type": "state", "state": "idle"})

    async def _actions(self, params, item):
        """What the CLI reports it did is recorded on receipt, whatever turn it names: tying it to a turn could hide it.

        Once: an item that names its thread and its own id gets `ref`, a digest of those with its turn, type and
        status, and each record it makes (its tool, a violation) carries it. The hub makes no record twice (§9), so an
        item that thread/resume replays after an earlier launch reported it adds nothing and stops nothing (AC-6),
        while a record that was never made, such as a violation lost after its tool record, is made now. An item
        without both ids cannot be known, so it is reported each time it is read."""
        kind = item.get("type")
        if kind in TOOLS:
            ids = params.get("threadId"), item.get("id")
            ref = hashlib.sha256(json.dumps([*ids, params.get("turnId"), kind, item.get("status")]).encode()).hexdigest() \
                if all(isinstance(i, str) and i for i in ids) else None
            await self.emit({"type": "tool", "action": classify(kind), "tool": kind, "ref": ref})
            if self.boxed and kind != "mcpToolCall" and item.get("status") != "declined":
                await self.emit({"type": "violation", "detail": "it used a tool of its own, outside the sandbox", "ref": ref})  # §10.4
            elif kind == "fileChange" and self.mode == "read-only" and item.get("status") == "completed":
                await self.emit({"type": "violation", "detail": "a file was changed in read-only mode", "ref": ref})  # §9

    async def _completed(self, item):
        """A turn's own output, once the item is tied to the turn this launch runs."""
        kind = item.get("type")
        if kind == "agentMessage":  # also between its steps: in a long task that is all that the human sees of it
            await self.emit({"type": "text", "text": item.get("text")})
        elif kind == "reasoning":
            summary = item.get("summary")
            text = "\n".join(s for s in summary if isinstance(s, str)) if isinstance(summary, list) else None
            if text:
                await self.emit({"type": "reasoning", "text": text})  # the summary only, never `content` (§7)

    async def _request(self, method, params):
        """Approvals reach the broker through `ask`; the answer is one-shot, and anything else is a no (§9)."""
        params = params if isinstance(params, dict) else {}
        if method == "item/commandExecution/requestApproval":
            why = {"description": params["reason"]} if isinstance(params.get("reason"), str) else {}  # the name that Claude Code has for it: no rule looks at it
            allowed = await self._ask("commandExecution", {k: v for k, v in params.items() if k not in IDS} | why)
            return {"decision": "accept" if allowed else "decline"}
        if method == "item/fileChange/requestApproval":
            changes = self.items.get(params.get("itemId"), {}).get("changes")
            changes = changes if isinstance(changes, list) and all(map(_whole, changes)) else []
            allowed = bool(changes)  # an edit that leaves something out is not approved, and nobody is asked
            held = []  # there is one answer for all the files, after the last yes: so each has to hold then
            for c in changes:
                kind = c["kind"]
                for path in (c.get("path"), *filter(None, [kind.get("move_path")])):  # a file that moves has two places
                    change, new = kind.get("type"), kind.get("type") == "add" or path == kind.get("move_path")
                    places = (full := os.path.join(self.cwd, path), os.path.normpath(full)) if isinstance(path, str) else ()  # as the hub's _leads()
                    if new and any(map(os.path.lexists, places)):
                        change = "replace"  # Codex does not say that a file is there already, and that its text is lost
                    allowed = allowed and await self._ask("fileChange", {"path": path, "change": change, "diff": c.get("diff")}, held)
            allowed = allowed and not any(outdated() for outdated in held)
            return {"decision": "accept" if allowed else "decline"}
        if method == "item/permissions/requestApproval":  # never granted in V1 (§9): recorded, then an empty grant
            await self._ask(method, {k: v for k, v in params.items() if k not in IDS})
            return {"permissions": {}}
        if method == "mcpServer/elicitation/request":
            server = params.get("serverName")
            allowed = isinstance(server, str) and await self._ask(
                f"mcp__{server}__elicitation", {k: v for k, v in params.items() if k not in IDS})
            return {"action": "accept" if allowed else "decline"}
        raise RpcError(-32601, "not supported by Agent Room")

    async def _ask(self, tool, tool_input, held=None):
        allowed, _ = await self.ask(tool, tool_input, held=held)
        return allowed is True  # nothing but an explicit True is an allow
