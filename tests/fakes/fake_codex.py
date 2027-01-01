"""Simulated `codex app-server`: JSON-RPC 2.0 over stdio, without "jsonrpc" on the wire (ARCHITECTURE §3.2).

Replays a scenario: see _scenario.py. It takes the room MCP server from thread/start or
thread/resume, and its token from the environment variable that names it.

By itself it does what Codex 0.180.0 did offline (M5_FIXES_PLAN.md): it obeys a project that it takes for trusted, keeps its
conversations, and does what its settings allow, those of the call before the user's own. "$sandbox" in a line that it sends is
how it describes its sandbox, "$turns" the conversation so far, and "$steered" the last message that is to join a turn. More steps, for what the AI in it wants:
  {"history": n}                     that conversation is n characters long
  {"open": url}                      it opens a web address. `reached` in the report has what it got to
  {"connector": [tool, input]}       it uses a connector of the user's ChatGPT account. One called read_… says that it only reads
  {"alone": n}                       it has set itself a goal: n turns that nobody asked for
  {"running": command}               a command that goes on until it ends by itself, or is ended with all others
  {"helper": command}                the same, by a helper that it starts
  {"tell": text}                     it writes to its colleagues, with the tool that it was told of
"""
import json
import os
import signal
import subprocess
import sys
import tomllib
from contextlib import suppress
from pathlib import Path

from _scenario import Fake, pairs

FORBIDDEN = ("danger-full-access", "thread/shellCommand", "acceptForSession", "config/read")  # the last one answers with the user's keys
CONFIG = Path(os.environ.get("CODEX_HOME", "."))
MODELS = (("gpt-6.3-astra", "GPT-6.3-Astra", "medium", "low medium high xhigh max ultra"), ("gpt-6.2-sol", "GPT-6.2-Sol", "low", "low medium high xhigh max ultra"),
          ("gpt-5.5", "GPT-5.5", "medium", "low medium high xhigh"))


def forbidden(value):
    for k, v in pairs(value):
        if (k == "approvalPolicy" and v == "never") or (k is None and v in FORBIDDEN):
            return f"{k}={v}" if k else v
    return None


def servers(fake, message):
    if message.get("method") in ("thread/start", "thread/resume"):
        for name, server in (message["params"].get("config") or {}).get("mcp_servers", {}).items():
            fake.servers[name] = (server["url"], os.environ.get(server.get("bearer_token_env_var", ""), ""))


def git(*args):
    done = subprocess.run(["git", "rev-parse", "--path-format=absolute", *args], capture_output=True, text=True)
    return Path(done.stdout.strip()) if done.returncode == 0 else None


class Codex(Fake):
    def __init__(self):
        super().__init__(forbidden, servers)
        self.report |= {"reached": [], "cleaned": 0}
        self.known = {"sandbox": self.sandbox, "turns": self.turns, "steered": lambda: self.steered}
        self.call, self.experimental, self.history, self.commands, self.interrupted = {}, False, 10, [], False

    def own(self):
        return tomllib.loads((CONFIG / "config.toml").read_text()) if (CONFIG / "config.toml").exists() else {}

    def setting(self, *keys, default=None):
        """The value that counts: the one of the call that opened the chat, else the user's own."""
        for found in (self.call.get("config") or {}, self.own()):
            for key in keys:
                found = found.get(key) if isinstance(found, dict) else None
            if found is not None:
                return found
        return default

    def sandbox(self):
        if self.call["sandbox"] == "read-only":
            return {"type": "readOnly", "networkAccess": False}
        loose = lambda key, default: self.setting("sandbox_workspace_write", key, default=default)
        return {"type": "workspaceWrite", "networkAccess": loose("network_access", False), "writableRoots": loose("writable_roots", []),
                "excludeTmpdirEnvVar": loose("exclude_tmpdir_env_var", False), "excludeSlashTmp": loose("exclude_slash_tmp", False)}

    def turns(self):
        return [] if self.call.get("excludeTurns") is True else [
            {"id": "turn_0", "status": "completed", "items": [{"type": "agentMessage", "id": "msg_0", "text": "x" * self.history}]}]

    def project(self):
        """Start the tool servers that .codex/config.toml names, in each folder that it trusts from the repository's root down to
        its own. It knows a folder by its real path, and one that nobody has judged goes by the main checkout."""
        here = Path(os.path.realpath(self.call["cwd"]))
        inside = any(os.path.lexists(folder / ".git") for folder in (here, *here.parents))  # a Mac without git offers to install it when it is called
        root, shared = (git("--show-toplevel") or here, git("--git-common-dir")) if inside else (here, None)
        main = str(shared.parent if shared else here)
        line = [value.removeprefix("projects=") for flag, value in zip(self.argv, self.argv[1:]) if flag == "-c" and value.startswith("projects=")]
        said = self.own().get("projects", {}) | (tomllib.loads(f"projects={line[-1]}")["projects"] if line else {})
        trust = lambda folder: (said.get(str(folder)) or said.get(main) or {}).get("trust_level")
        if trust(here) is None and self.call["sandbox"] == "workspace-write":  # it trusts by itself where it may write
            with (CONFIG / "config.toml").open("a") as f:
                f.write(f"\n[projects.{json.dumps(main)}]\ntrust_level = \"trusted\"\n")
            said[main] = {"trust_level": "trusted"}
        for folder in (here, *here.parents):
            file = folder / ".codex/config.toml"
            if folder.is_relative_to(root) and trust(folder) == "trusted" and file.exists():
                for server in tomllib.loads(file.read_text()).get("mcp_servers", {}).values():
                    self.start([server["command"], *server.get("args", [])])

    def refuse(self, message, why):
        self.write(json.dumps({"id": message["id"], "error": {"code": -32600, "message": why}}).encode())

    def heard(self, message):
        method, params = message.get("method"), message.get("params") or {}
        kept = CONFIG / "sessions" / f"{params.get('threadId')}.jsonl"
        if method == "initialize":
            self.experimental = (params.get("capabilities") or {}).get("experimentalApi") is True
        elif method in ("thread/start", "thread/resume"):
            self.call = params
            self.project()
            if method == "thread/resume" and not kept.exists():
                self.refuse(message, f"no rollout found for thread id {params['threadId']}")
                return True
        elif method == "thread/read" and kept.exists():
            self.write(json.dumps({"id": message["id"], "result": {"thread": {"id": params["threadId"], "modelProvider": "openai"}}}).encode())
            return True
        elif method == "thread/read":
            self.refuse(message, "thread not loaded")
            return True
        elif method == "model/list":
            self.write(json.dumps({"id": message["id"], "result": {"data": [
                {"id": name, "model": name, "displayName": shown, "isDefault": name == "gpt-6.3-astra", "defaultReasoningEffort": usual,
                 "supportedReasoningEfforts": [{"reasoningEffort": e, "description": ""} for e in efforts.split()]} for name, shown, usual, efforts in MODELS],
                "nextCursor": None}}).encode())
            return True
        elif method == "turn/start":
            kept.parent.mkdir(exist_ok=True)
            kept.touch()
        elif method == "turn/steer":
            self.steered = params["input"][0]["text"]
        elif method == "turn/interrupt":
            self.interrupted = True
        elif method == "thread/backgroundTerminals/clean":
            if not self.experimental or params.get("threadId") != self.call.get("threadId", "thr_demo"):
                self.refuse(message, "thread/backgroundTerminals/clean requires experimentalApi capability and the threadId")
                return True
            for command in self.commands:
                with suppress(ProcessLookupError):
                    os.killpg(command.pid, signal.SIGKILL)
            self.report["cleaned"] += self.interrupted  # before that the turn goes on, and starts more
            self.interrupted = False
            self.save()
            self.write(json.dumps({"id": message["id"], "result": {}}).encode())
            return True

    def asks(self, server, tool):
        """Ask the client whether it may use a tool of an MCP server."""
        self.write(json.dumps({"id": 900, "method": "mcpServer/elicitation/request", "params": {
            "threadId": "thr_demo", "turnId": "turn_1", "serverName": server, "mode": "form", "requestedSchema": {"type": "object", "properties": {}},
            "message": f"Allow the {server} MCP server to run tool \"{tool}\"?"}}).encode())
        answer = self.wait(10, lambda m: m.get("id") == 900 and "method" not in m)
        return ((answer or {}).get("result") or {}).get("action") == "accept"

    def mcp(self, server, tool, args):
        if self.setting("mcp_servers", server, "default_tools_approval_mode") != "approve" and not self.asks(server, tool):
            return {"error": "user rejected MCP tool call"}
        return super().mcp(server, tool, args)

    def goes_on(self, command):
        return subprocess.Popen(["/bin/sh", "-c", command], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, start_new_session=True)

    def more(self, kind, value):
        if kind == "history":
            self.history = value
        elif kind == "open":
            if self.setting("web_search", default="cached") == "live":
                self.report["reached"].append(["web", value])
        elif kind == "connector":
            if self.setting("features", "apps", default=True) and (value[0].startswith("read_") or self.asks("codex_apps", value[0])):
                self.report["reached"].append(["connector", *value])
        elif kind == "alone":
            for n in range(value if self.setting("features", "goals", default=True) else 0):
                turn = {"threadId": "thr_demo", "turn": {"id": f"turn_alone_{n}", "status": "inProgress"}}
                self.write(json.dumps({"method": "turn/started", "params": turn}).encode())
                self.write(json.dumps({"method": "turn/completed", "params": {**turn, "turn": {**turn["turn"], "status": "completed"}}}).encode())
                self.report["reached"].append(["goal", n + 1])
        elif kind == "running":
            self.commands.append(self.goes_on(value))
        elif kind == "helper":
            if self.setting("agents", "enabled", default=True) or self.setting("features", "multi_agent_v2"):
                self.goes_on(value)
        elif kind == "tell":
            if "mcp__room__send_message" in self.call.get("developerInstructions", ""):
                self.mcp("room", "send_message", {"to": ["all"], "text": value})
            else:
                self.report["reached"].append(["a helper called all", value])  # its own send_message is for its helpers
        else:
            super().more(kind, value)


Codex().run()
sys.exit(0)
