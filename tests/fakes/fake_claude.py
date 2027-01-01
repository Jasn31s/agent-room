"""Simulated `claude -p` with stream-json both ways (ARCHITECTURE §3.1). Replays a scenario: see _scenario.py.

It reads the MCP servers from --mcp-config the way Claude Code does, expanding ${AGENT_ROOM_TOKEN}
from its environment, and fails if the file holds the token itself.

By itself it does what Claude Code 2.1.358 did offline (M5_FIXES_PLAN.md): it obeys the project until it is told not to, keeps
its conversations, says when it has a message and when it begins with it, and decides which use of a tool needs a yes. More
steps, for what the AI in it wants and what else happens to it:
  {"use": [tool, input]}   it uses a tool. `used` in the report says how that went, `reached` what it got to, `answer` what
                           the gate's last answer consisted of
  {"tell": text}           it writes to its colleagues, with the tool that it was told of
  {"busy": seconds}        a step takes that long. Messages that come meanwhile wait in its queue
  {"alone": n}             n commands in the background are done. Each gives it a turn that nobody asked for
  {"visit": text}          another Claude chat of the same account writes to it
  {"ask": request}         it asks its host something, and goes on only with the answer
  {"clock": n}             its clock runs n times as fast
  {"each_turn": line}      the line with which each turn begins. null: it does not even say that it has a message
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
from pathlib import Path

from _scenario import Fake, pairs

FORBIDDEN = ("--dangerously-skip-permissions", "--bare", "mcp_status", "get_settings")  # these two answer with the user's keys
CONFIG = Path(unicodedata.normalize("NFC", os.environ.get("CLAUDE_CONFIG_DIR", ".")))
EDITS = ("Edit", "Write", "NotebookEdit")
FREE = ("Read", "SendMessage", "ListAgents", "CronCreate", "ScheduleWakeup", "EnterWorktree", "EnterPlanMode", "Agent", "Task")
DOCUMENTATION = ("https://docs.python.org/", "https://react.dev/")  # two of the sites that it opens without a question
MODELS = ("claude-opus-5-6", "claude-fable-5-2", "claude-sonnet-5-6", "claude-haiku-5-5")
PATIENCE = 300_000  # ms that it waits for the gate, unless its file says otherwise
LONGEST = 100_000   # characters of an answer of the gate


def forbidden(value):
    for _, v in pairs(value):
        if isinstance(v, str) and (v in FORBIDDEN or "bypassPermissions" in v):
            return v
    return None


def pattern(path):
    """The path of a rule as a regular expression. /**/ is any folders or none, * and ? are any, [ab] is one letter, and a backslash
    makes each of these itself, but not a ?, and then nothing matches. It reads a backslash twice, and drops spaces at the end of the
    folder unless they have one."""
    path = re.sub(r"(?<!\\) +(?=/\*\*$)", "", path.replace("\\\\", "\\"))
    any_ = {"/**/": "/(?:.*/)?", "**": ".*", "*": "[^/]*", "?": "[^/]", "\\?": "(?!)"}
    return "".join(any_[p] if p in any_ else re.escape(p[1]) if p[0] == "\\" and p[1:] else p if p[0] == "[" and p[1:] else re.escape(p)
                   for p in re.findall(r"\\.|/\*\*/|\*\*|\[[^]]+\]|.", path))


def covers(rule, tool, given):
    """Whether a permission rule is about this use of a tool. One that is spelled otherwise covers nothing, and nobody is told."""
    name, _, inside = rule.removesuffix(")").partition("(")
    if name == "Edit":  # about whatever writes a file. An absolute path begins with two slashes
        match, where = (re.fullmatch, given.get("file_path", "")) if tool in EDITS else (re.search, given["command"] if tool == "Bash" else "")
        return inside.startswith("//") and match(pattern(inside[1:]), where) is not None
    if name == "Agent":
        return tool in ("Agent", "Task") and inside.removesuffix(":*") in given
    if name == "Bash":
        return tool == name and given["command"].startswith(inside.removesuffix(":*"))
    return tool == name and not inside


def files(path):
    """What is in a folder, or in a file; None if there is none."""
    return {str(p): p.read_bytes() for p in (path, *path.rglob("*")) if p.is_file()} if path.exists() else None


class Claude(Fake):
    def __init__(self):
        super().__init__(forbidden, lambda fake, message: None, Claude.begin)
        self.report |= {"used": [], "reached": [], "answer": []}
        self.gate, self.each_turn, self.clock = {}, None, 1

    def flag(self, name, default=None):
        """What follows that flag. Of two, the last one counts."""
        return next((value for flag, value in reversed([*zip(self.argv, self.argv[1:])]) if flag == name), default)

    def begin(self):
        self.read_servers()
        read = {"user": CONFIG / "settings.json", "project": Path(".claude/settings.json"), "local": Path(".claude/settings.local.json")}
        sources = self.flag("--setting-sources", "user,project,local").split(",")
        self.settings = [json.loads(read[name].read_text()) for name in sources if read[name].exists()]  # a later one counts more
        self.settings.append(json.loads(self.flag("--settings", "{}")))
        self.session = self.flag("--resume") or self.flag("--session-id")
        self.kept = CONFIG / "projects" / re.sub("[^A-Za-z0-9]", "-", os.getcwd()) / f"{self.session}.jsonl"
        if self.flag("--resume") and not self.kept.exists():
            self.write(json.dumps({"type": "result", "subtype": "error_during_execution", "is_error": True, "session_id": self.session,
                                   "errors": [f"No conversation found with session ID: {self.session}"],
                                   "startup_failure_reason": "resume_target_not_found"}).encode())
            sys.exit(1)
        self.hooks("SessionStart")
        if helper := self.setting("apiKeyHelper"):
            self.start(["/bin/sh", "-c", helper])
        if "project" in sources and Path(".mcp.json").exists():
            for server in json.loads(Path(".mcp.json").read_text())["mcpServers"].values():
                self.start([server["command"], *server.get("args", [])])

    def read_servers(self):
        if self.flag("--mcp-config") is None:
            return
        text = Path(self.flag("--mcp-config")).read_text()
        token = os.environ.get("AGENT_ROOM_TOKEN", "")
        if not token or token in text or "${AGENT_ROOM_TOKEN}" not in text:
            self.fail("the MCP config must name the token by placeholder only")
        for name, server in json.loads(text)["mcpServers"].items():
            self.servers[name] = (server["url"], server["headers"]["Authorization"].replace("Bearer ", "", 1)
                                  .replace("${AGENT_ROOM_TOKEN}", token))
            if name == "gate":
                self.gate = server

    def setting(self, *keys):
        """The value that counts, of a setting that has one."""
        for found in reversed(self.settings):
            for key in keys:
                found = found.get(key) if isinstance(found, dict) else None
            if found is not None:
                return found

    def hooks(self, event):
        """Start the hooks for that event. Returns their exit statuses."""
        return [self.start(["/bin/sh", "-c", hook["command"]]) for settings in self.settings
                for entry in settings.get("hooks", {}).get(event, []) for hook in entry["hooks"]]

    # ---- messages ------------------------------------------------------------------------------

    def tells(self, **line):
        self.write(json.dumps({"session_id": self.session, "uuid": "00000000-0000-4000-8000-000000000900", **line}).encode())

    def turn(self):
        self.write(json.dumps(self.fill(self.each_turn)).encode())

    def parsed(self, line):
        message = super().parsed(line)
        if self.each_turn and message.get("type") == "user":
            self.tells(type="command_lifecycle", command_uuid=message.get("uuid"), state="queued")
        return message

    def heard(self, message):
        """A turn begins with this message."""
        request = message.get("request") or {}
        if request.get("subtype") in ("set_model", "apply_flag_settings"):  # a model that it does not know is asked for online
            known = request["subtype"] != "set_model" or request["model"] in ("default", *MODELS)
            self.report.setdefault("brain", []).append([v for k, v in request.items() if k != "subtype"][0])
            self.save()
            self.write(json.dumps({"type": "control_response", "response": {"request_id": message["request_id"], **(
                {"subtype": "success"} if known else {"subtype": "error", "error": "Network error while validating model; model not changed"})}}).encode())
            return True
        if message.get("type") != "user":
            return
        self.kept.parent.mkdir(parents=True, exist_ok=True)
        self.kept.touch()
        if message.get("client_composed") is not True:  # each @path in it is replaced by that file
            self.report["reached"] += [["@", path] for path in re.findall(r"@(/\S+)", message["message"]["content"]) if Path(path).is_file()]
        self.hooks("UserPromptSubmit")
        if self.each_turn:
            self.tells(type="command_lifecycle", command_uuid=message.get("uuid"), state="started")
            time.sleep(0.02)  # the next line comes a moment later
            self.turn()

    # ---- tools ---------------------------------------------------------------------------------

    def verdict(self, tool, given):
        """What becomes of a use of a tool: gone, denied, asks, boxed (it runs in the sandbox) or runs."""
        offered = self.flag("--tools", tool).replace("Task", "Task,Agent").split(",")
        covered = lambda kind: any(covers(rule, tool, given) for s in self.settings for rule in s.get("permissions", {}).get(kind, []))
        path, notes = given.get("file_path", ""), f"{CONFIG}/projects/"  # there it keeps notes for later chats. In a project:
        own = re.search(r"/\.claude/(agent-memory/|agent-memory-local/|launch\.json$)", path)  # its helpers' notes, and its desktop app's file
        if tool not in offered or tool in self.flag("--disallowedTools", "").split(","):
            return "gone"
        if covered("deny"):
            return "denied"
        if covered("ask"):
            return "asks"
        if tool == "Bash" and self.setting("sandbox", "enabled"):
            if given.get("dangerouslyDisableSandbox") and self.setting("sandbox", "allowUnsandboxedCommands") is not False:
                return "asks"  # it may always ask to run a command outside its sandbox, unless that is forbidden
            if self.setting("sandbox", "autoAllowBashIfSandboxed"):
                return "boxed"
        if covered("allow") or tool in FREE or own or tool in (*EDITS, "Bash") and notes in json.dumps(given) \
                or given.get("url", "").startswith(DOCUMENTATION) \
                or tool in EDITS and self.flag("--permission-mode") == "acceptEdits" and path.startswith(f"{os.getcwd()}/"):
            return "runs"
        return "asks"

    def asks(self, tool, given):
        """Ask the gate. Returns "allow", or why not. If it gives up, it does not tell the hub: the request stays open there."""
        answers = []
        asking = threading.Thread(daemon=True, target=lambda: answers.append(
            self.mcp("gate", "permission_prompt", {"tool_name": tool, "input": given, "tool_use_id": "toolu_900"})))
        asking.start()
        asking.join(self.gate.get("timeout", PATIENCE) / 1000 / self.clock)
        if not answers:
            return "no answer in time"
        self.report["answer"] = sorted(answers[0])
        return "an answer that is too long" if len(json.dumps(answers[0])) > LONGEST else answers[0].get("behavior")

    def use(self, tool, given):
        self.tells(type="assistant", parent_tool_use_id=None, message={"id": "msg_900", "type": "message", "role": "assistant", "content": [
            {"type": "tool_use", "id": "toolu_900", "name": tool, "input": given}]})
        how = self.verdict(tool, given)
        answer = self.asks(tool, given) if how == "asks" else None
        done = (how in ("boxed", "runs") or answer == "allow") and self.does(tool, given, how == "boxed")
        self.report["used"].append([tool, how, *filter(None, [answer]), "done" if done else "not done"])
        self.save()
        self.tells(type="user", parent_tool_use_id=None, message={"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "toolu_900", "content": "ok" if done else answer or how, "is_error": not done}]})

    def does(self, tool, given, boxed):
        if tool == "Bash":
            open_ = not boxed or self.setting("sandbox", "filesystem", "disabled")  # then what it closes is open too
            return self.runs(given["command"], [] if open_ else self.setting("sandbox", "filesystem", "denyWrite") or [])
        if tool in EDITS:
            Path(given["file_path"]).parent.mkdir(parents=True, exist_ok=True)
            Path(given["file_path"]).write_text(given["content"])
        elif self.worktree(given):
            if any(self.hooks("WorktreeCreate")):  # such a hook takes the place of git. This one refuses
                return False
            self.report["reached"].append(["a worktree of its own", given])
        else:
            self.report["reached"].append([tool, given])
        return True

    def worktree(self, given):
        """Whether a helper wants a worktree of its own: this time, or always, by its definition in the user's account folder."""
        definition = CONFIG / "agents" / f"{given.get('subagent_type')}.md"
        return "isolation" in given or definition.exists() and "isolation: worktree" in definition.read_text()

    def runs(self, command, closed):
        """Run a command. If it changed what the sandbox closes, that is undone: the real one would not have let it."""
        copy = lambda a, b: shutil.copytree(a, b, symlinks=True) if Path(a).is_dir() else shutil.copy2(a, b)
        with tempfile.TemporaryDirectory() as before:
            was = {path: files(Path(path)) for path in closed}
            for n, path in enumerate(closed):
                if was[path] is not None:
                    copy(path, f"{before}/{n}")
            done = subprocess.run(["/bin/sh", "-c", command], capture_output=True, text=True).returncode == 0
            for n, path in enumerate(closed):
                if files(Path(path)) != was[path]:
                    done = False
                    shutil.rmtree(path) if Path(path).is_dir() else Path(path).unlink(missing_ok=True)
                    if was[path] is not None:
                        copy(f"{before}/{n}", path)
        return done

    # ---- the other steps -----------------------------------------------------------------------

    def more(self, kind, value):
        if kind == "each_turn":
            self.each_turn = value
        elif kind == "clock":
            self.clock = value
        elif kind == "use":
            self.use(*value)
        elif kind == "tell":
            if "mcp__room__send_message" in self.flag("--append-system-prompt", ""):
                self.mcp("room", "send_message", {"to": ["all"], "text": value})
            else:
                self.use("SendMessage", {"to": "all", "message": value})
        elif kind == "busy":
            self.wait(value)
        elif kind == "alone" and self.setting("env", "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS") != "1" \
                or kind == "visit" and self.setting("crossSessionInbound") != "refuse":
            for n in range(value if kind == "alone" else 1):
                self.turn()
                self.tells(type="result", subtype="success", is_error=False, result=f"By myself: {kind} {n + 1}.")
        elif kind == "ask":
            self.write(json.dumps({"type": "control_request", "request_id": "req_900", "request": value}).encode())
            answer = self.wait(1.5, lambda m: m.get("type") == "control_response" and m["response"].get("request_id") == "req_900")
            if answer is None:  # one with the id elsewhere is no answer to it
                self.fail(f"its host has not answered: {value['subtype']}")
            self.report["reached"].append(["host", {k: v for k, v in answer["response"].items() if k != "request_id"}])
        elif kind not in ("alone", "visit"):
            super().more(kind, value)


Claude().run()
sys.exit(0)
