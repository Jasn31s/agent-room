"""Take away one thing at a time that a row of M5_FIXES_PLAN.md changes, and show that the tests of that row notice (D2).

    uv run --locked python -m tests.m5_mutations
    MUTATION_JOBS=4 uv run --locked python -m tests.m5_mutations          # several at a time
    uv run --locked python -m tests.m5_mutations A5c C1d                  # some cases

A case is named after its row and runs against the tests of that row in tests/m5_fixes.py. It counts as noticed only if one of
them fails with a statement about what it saw. An error, such as a chat that does not start, notices nothing, and neither does
a test whose time ran out. Four cases of tests/remediation_mutations.py have a new text, because their line is another now. They
run against the thirteen suites of M1 and M2.
"""
import os
import re
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import m4_mutations, remediation_mutations as catalogue

SUITE_TIMEOUT = 300  # seconds
SETTINGS = '"--setting-sources", "user",'
ASKED = 'settings(mode, closed, here, str(git), "box" in self.choice)'
WRITTEN = f"json.dumps({ASKED})"
CLOSED = 'closed = self.run.parents[1], self.config_dir or self.run / "config"'
GIT = '_git_dirs(self.repository)[1] if self.repository else here / ".git"'
UNASKED = '*(f"Edit(/{_literal(here)}/**/.claude/{name})" for name in UNASKED), '
WORKSPACE = 'if mode == "workspace":\n        s["sandbox"]'
BRIEFING = '"--append-system-prompt", instructions(self.choice)]'
OFFERED = '"--tools", tools(mode, "box" in self.choice),'
WEB = '"web_search": "disabled" if self.boxed else "cached",'
CHECK = 'if message.get("permissionMode") != REPORTED[PERMISSION_MODE[self.mode]]:'
STATE = 'message.get("state") in ("queued", "started")'
RUNNING = 'await self.emit({"type": "state", "state": "running"})'
BEGUN = f'the next turn in the middle of this one\n                {RUNNING}\n                begun.set()\n'
MARKS = "(real, *real.parents)"
UNTRUSTED = '"-c", untrusted(self.cwd)]'
MOVES = '(c.get("path"), *filter(None, [kind.get("move_path")]))'
SANDBOX = '"sandbox": json.dumps(thread.get("sandbox"), sort_keys=True)}'
FAILED = 'if isinstance(error, dict) and isinstance(error.get("message"), str):'
CLEAN = 'await asyncio.wait_for(self.rpc.call("thread/backgroundTerminals/clean", {"threadId": self.thread_id}),\n                               self.ACK_TIMEOUT)'
INTERRUPT = """try:
            await asyncio.wait_for(self.rpc.call("turn/interrupt", {"threadId": self.thread_id, "turnId": self.turn_id}),
                                   self.ACK_TIMEOUT)
        except RpcError:
            if self.turn_id:
                raise  # else it has just ended by itself, and what it had started is still to be ended"""


def once(change):
    """The settings for Claude, with this change as soon as a chat goes on. `change` is about s."""
    return f"json.dumps((lambda s: {change} if resume_id else s)({ASKED}))"


def unless(where, change):
    """The settings for Claude, with this change unless `where` holds."""
    return f"json.dumps((lambda s: s if {where} else {change})({ASKED}))"


NO_QUESTION = 's | {"permissions": {**s["permissions"], "ask": []}}'
VISITORS = '{k: v for k, v in s.items() if k != "crossSessionInbound"}'
NO_SANDBOX = 's | ({"sandbox": {}} if mode != "workspace" else {})'
KEPT = 'await self.emit(event if persistable(event) else {**event, "session_id": self.session})'
GONE = 'if (e.code, e.message) == (-32600, f"no rollout found for thread id {resume_id}"):'
QUEUED = ("            async with asyncio.timeout(self.ACK_TIMEOUT):  # it says that at once\n"
          "                await self.child.send(line)\n                await queued.wait()\n")
GAVE_UP = "        except TimeoutError:\n            pass\n"
CASES = [
    # A: what happens without the human's yes
    ("A1a", "adapters.claude", SETTINGS, ""),
    ("A1b", "adapters.claude", SETTINGS, '"--setting-sources", "user,project",'),
    ("A1c", "adapters.claude", SETTINGS, '"--setting-sources", "user,local",'),
    ("A1d", "adapters.claude", SETTINGS, '"--setting-sources", "local",'),  # nor the user's own
    ("A1e", "adapters.claude", SETTINGS, f"*(({SETTINGS}) if not resume_id else ()),"),
    ("A1f", "adapters.claude", SETTINGS, f"*(({SETTINGS}) if resume_id else ()),"),
    ("A1g", "adapters.claude", SETTINGS, f"*(({SETTINGS}) if self.config_dir else ()),"),
    ("A1h", "adapters.claude", SETTINGS, f"*(({SETTINGS}) if self.repository else ()),"),
    ("A1i", "adapters.claude", SETTINGS, f"*(({SETTINGS}) if mode == 'strict' else ()),"),
    ("A1j", "adapters.claude", SETTINGS, f'{SETTINGS} "--setting-sources", "user,project,local",'),
    ("A1k", "adapters.claude", '"--mcp-config", str(mcp),', '"--mcp-config", str(mcp), ".mcp.json",'),
    ("A1l", "adapters.claude", SETTINGS, f"*(({SETTINGS}) if self.config_dir or self.repository else ()),"),
    ("A2a", "adapters.codex", f'"app-server", {UNTRUSTED}', '"app-server"]'),
    ("A2b", "adapters.codex", MARKS, "(real,)"),
    ("A2c", "adapters.codex", MARKS, "real.parents"),
    ("A2d", "adapters.codex", "Path(cwd).resolve()", "Path(cwd)"),
    ("A2e", "adapters.codex", UNTRUSTED, """"-c", f'projects.{json.dumps(self.cwd)}.trust_level="untrusted"']"""),  # with dots
    ("A2f", "adapters.codex", ", ensure_ascii=False", ""),
    ("A2g", "adapters.codex", UNTRUSTED, '*(("-c", untrusted(self.cwd)) if not resume_id else ())]'),
    ("A2h", "adapters.codex", UNTRUSTED, '*(("-c", untrusted(self.cwd)) if resume_id else ())]'),
    ("A2i", "adapters.codex", UNTRUSTED, '*(("-c", untrusted(self.cwd)) if mode != "read-only" else ())]'),
    ("A2j", "adapters.codex", MARKS, "(real, real.parent)"),
    ("A2k", "adapters.codex", MARKS, "(real, *real.parents[:-1])"),
    ("A2l", "adapters.codex", MARKS, '(real, *(p for p in real.parents if (p / ".git").exists()))'),
    ("A2m", "adapters.codex", """'={trust_level="untrusted"}'""", """'={trust_level="unknown"}'"""),
    ("A2n", "adapters.codex", UNTRUSTED, '*(("-c", untrusted(self.cwd)) if self.config_dir else ())]'),
    ("A3a", "adapters.codex", MOVES, '(c.get("path"),)'),
    ("A3b", "adapters.codex", MOVES, '(kind.get("move_path") or c.get("path"),)'),
    ("A3c", "adapters.codex", '"change": change, ', ""),
    ("A3d", "adapters.codex", ', "diff": c.get("diff")}', "}"),
    ("A3e", "adapters.codex", "for c in changes:\n", "for c in changes[:1]:\n"),
    ("A3f", "adapters.codex", "for c in changes:\n", "for c in changes[:3]:\n"),
    ("A3g", "adapters.codex", "allowed = allowed and await self._ask(", "allowed = await self._ask("),  # a yes after a no
    ("A3h", "adapters.codex", "allowed = bool(changes)", "allowed = True"),
    ("A3i", "adapters.codex", '"diff": c.get("diff")}', '"diff": (c.get("diff") or "")[:50_000]}'),
    ("A3j", "adapters.codex", '"diff": c.get("diff")}', '"diff": c.get("diff") if self.mode == "strict" else None}'),
    ("A3k", "adapters.codex", '"change": change, ', '"change": change if self.mode == "strict" else None, '),
    ("A3l", "adapters.codex", MOVES, MOVES.replace('kind.get("move_path")', 'kind.get("move_path") if self.mode == "strict" else None')),
    ("A3m", "adapters.codex", 'change = "replace"', "pass"),  # nothing of the file that is lost
    ("A3n", "adapters.codex", 'kind.get("type") == "add" or path == kind.get("move_path")', 'kind.get("type") == "add"'),
    ("A3o", "adapters.codex", 'kind.get("type") == "add" or path == kind.get("move_path")', 'path == kind.get("move_path")'),
    ("A3p", "adapters.codex", "if new and any(", 'if self.mode == "strict" and new and any('),
    ("A3q", "hub", 'if action in ("file_change", "file_read") and self._leads', 'if a["worktree_path"] and action in ("file_change", "file_read") and self._leads'),
    ("A3r", "adapters.codex", '"change": change, ', '"change": change if not self.finished else "update", '),  # from the second turn on
    ("A3s", "adapters.codex", '"diff": c.get("diff")}', '"diff": c.get("diff") if not self.finished else None}'),
    ("A3t", "adapters.codex", MOVES, MOVES.replace('kind.get("move_path")', 'kind.get("move_path") if not self.finished else None')),
    ("A3u", "hub", "if len(set(saw[:2])) > 1:", "if False:"),  # the human sees only its name in the project
    ("A3v", "hub", 'if action in ("file_change", "file_read") else []', 'if tool == "fileChange" else []'),
    ("A3w", "hub", 'if action in ("file_change", "file_read") else []', 'if action == "file_change" and a["worktree_path"] else []'),
    ("A3x", "hub", "if Path(places[0]).is_relative_to(here):", "if False:"),  # in a room on a link, every file would lead elsewhere
    ("A3y", "hub", "if saw != self._sees(*call) else None", "if False else None"),  # another place by now
    ("A4a", "adapters.claude", '"ask": ["WebFetch"]', '"ask": []'),
    ("A4b", "adapters.codex", WEB, ""),
    ("A4c", "adapters.claude", '"ask": ["WebFetch"]', '"ask": ["WebFetch(domain:docs.python.org)"]'),
    ("A4d", "adapters.claude", WRITTEN, once(NO_QUESTION)),
    ("A4e", "adapters.codex", WEB, '**({"web_search": "cached"} if mode == "strict" else {}),'),
    ("A4f", "adapters.codex", WEB, '"web_search": "cache",'),
    ("A4g", "adapters.codex", WEB, '"web_search": "disabled",'),
    ("A4h", "adapters.claude", WRITTEN, unless("self.config_dir", NO_QUESTION)),
    ("A4i", "adapters.claude", WRITTEN, unless("self.repository", NO_QUESTION)),
    ("A4j", "adapters.codex", WEB, '**({"web_search": "cached"} if self.config_dir else {}),'),
    ("A5a", "adapters.claude", OFFERED, ""),
    ("A5b", "adapters.claude", '"Skill", "ToolSearch")', '"Skill", "ToolSearch", "SendMessage")'),
    ("A5c", "adapters.claude", ' if mode != "read-only" or t not in EDIT_TOOLS', ""),
    ("A5d", "adapters.claude", '"WebSearch", "Task"', '"Task"'),
    ("A5e", "adapters.claude", '"crossSessionInbound": "refuse",', ""),
    ("A5f", "adapters.claude", ', "Agent(isolation:*)"]', "]"),
    ("A5g", "adapters.claude", OFFERED, '*(("--tools", tools(mode)) if not resume_id else ()), '),
    ("A5h", "adapters.claude", WRITTEN, once(VISITORS)),
    ("A5i", "adapters.claude", WRITTEN, once('s | {"permissions": {**s["permissions"], "deny": s["permissions"]["deny"][:-1]}}')),
    ("A5j", "adapters.claude", '"Agent(isolation:*)"', '"Agent(isolation:worktree)"'),
    ("A5k", "adapters.claude", '"hooks": {"WorktreeCreate": [{"hooks": [{"type": "command", "command": "false"}]}]},', ""),
    ("A5l", "adapters.claude", WRITTEN, once('s | {"hooks": {}}')),
    ("A5m", "adapters.claude", OFFERED, '*(("--tools", tools(mode)) if self.config_dir else ()), '),
    ("A5n", "adapters.claude", OFFERED, '*(("--tools", tools(mode)) if self.repository else ()), '),
    ("A5o", "adapters.claude", WRITTEN, unless("self.config_dir", VISITORS)),
    ("A5p", "adapters.claude", WRITTEN, unless("self.repository", VISITORS)),
    ("A6a", "adapters.claude", ', "filesystem": {"disabled": False, "denyWrite": [git]}', ""),
    ("A6b", "adapters.claude", GIT, '_git_dirs(self.repository)[1] if self.repository else "/nowhere"'),
    ("A6c", "adapters.claude", GIT, GIT.replace("[1]", "[0]")),
    ("A6d", "adapters.claude", GIT, 'here / ".git"'),
    ("A6e", "adapters.claude", GIT, GIT.replace("here", "Path(self.cwd)")),
    ("A6f", "adapters.claude", WRITTEN, once('s | {"sandbox": {k: v for k, v in s["sandbox"].items() if k != "filesystem"}}')),
    ("A6g", "adapters.claude", '"denyWrite": [git]}', '"denyWrite": [git]}, "allowUnsandboxedCommands": False'),
    ("A6h", "adapters.claude", GIT, GIT.replace("_git_dirs(self.repository)[1] if", """(_git_dirs(self.repository)[1]
               if (Path(self.repository) / ".git").is_file() else Path(self.repository) / ".git") if""")),  # by the path of a link
    ("A6i", "adapters.claude", '"disabled": False, ', ""),  # a setting of the user's own opens it again
    ("A6j", "adapters.claude", WRITTEN, once('s | {"sandbox": {**s["sandbox"], "filesystem": {"denyWrite": [str(git)]}}} if mode == "workspace" else s')),
    ("A6k", "adapters.claude", GIT, GIT.replace("_git_dirs(self.repository)[1] if", """(_git_dirs(self.repository)[1]
               if (Path(self.repository) / ".git").is_dir() or "/worktrees/" in (Path(self.repository) / ".git").read_text() else here / ".git") if""")),
    ("A11a", "adapters.claude", '"failIfUnavailable": True,', ""),
    ("A11b", "adapters.claude", '"disableClaudeAiConnectors": True,', ""),
    ("A12a", "adapters.claude", '"credentials": {"envVars": [{"name": "AGENT_ROOM_TOKEN", "mode": "deny"}],', '"credentials": {'),
    ("A12e", "adapters.claude", '"files": [{"path": KEYCHAINS, "mode": "deny"}]', ""),
    ("A12b", "adapters.codex", '"shell_environment_policy": {"exclude": ["AGENT_ROOM_TOKEN"]},', ""),
    ("A12c", "adapters", '"core.hooksPath"', '"core.x"'),
    ("A12d", "adapters.claude", 'mode == "workspace" and re.search', 'mode == "none" and re.search'),
    ("A6l", "adapters.claude", WRITTEN, unless("self.config_dir", 's | {"sandbox": {k: v for k, v in s["sandbox"].items() if k != "filesystem"}}')),
    ("A7a", "adapters.claude", CLOSED, "closed = self.run.parents[1],"),
    ("A7b", "adapters.claude", CLOSED, 'closed = self.config_dir or self.run / "config",'),
    ("A7c", "adapters.claude", CLOSED, "closed = self.run.parents[1], self.config_dir"),
    ("A7d", "adapters.claude", 'f"Edit(/{_literal(folder)}/**)"', 'f"Edit({_literal(folder)}/**)"'),  # one slash
    ("A7e", "adapters.claude", 'f"Edit(/{_literal(folder)}/**)"', 'f"Edit(/{folder}/**)"'),
    ("A7f", "adapters.claude", WRITTEN, once('s | {"permissions": {**s["permissions"], "deny": s["permissions"]["deny"][2:]}}')),
    ("A7g", "adapters.claude", UNASKED, ""),
    ("A7h", "adapters.claude", UNASKED, UNASKED.replace("/**/", "/")),  # not in a subfolder
    ("A7i", "adapters.claude", ', "launch.json")', ")"),
    ("A7j", "adapters.claude", WRITTEN, once('s | {"permissions": {**s["permissions"], "deny": [s["permissions"]["deny"][n] for n in (0, 1, -1)]}}')),
    ("A7k", "adapters.claude", CLOSED, f'{CLOSED} if self.repository else self.run / "config"'),
    ("A7l", "adapters.claude", '"\\\\" * 4', '"\\\\" * 2'),
    ("A7m", "adapters.claude", "[][*! ]", "[][*!]"),
    ("A7n", "adapters.claude", CLOSED, f'closed = ({CLOSED.removeprefix("closed = ")}) if self.repository else ()'),
    ("A7o", "adapters.claude", "[][*! ]", "[][*?! ]"),
    ("A7p", "adapters.claude", '[unicodedata.normalize("NFC", str(folder)) for folder in closed]', "closed"),
    ("A8a", "adapters.claude", '"client_composed": True}', "}"),
    ("A8b", "adapters.claude", '"client_composed": True}', '"client_composed": steer}'),
    ("A8c", "adapters.claude", '"client_composed": True}', '"client_composed": not steer}'),
    ("A8d", "adapters.claude", '"client_composed": True}', '"client_composed": "--resume" not in self.child.argv}'),
    ("A8e", "adapters.claude", '"client_composed": True}', '"client_composed": self.mode == "strict"}'),
    ("A8f", "adapters.claude", '"client_composed": True}', '"client_composed": \'role="agent"\' in text}'),
    ("A8g", "adapters.claude", '"client_composed": True}', '"client_composed": bool(self.config_dir)}'),
    ("A8h", "adapters.claude", '"client_composed": True}', '"client_composed": bool(self.repository)}'),
    ("A8i", "adapters.claude", '"client_composed": True}', '"client_composed": "<room-message" in text}'),
    ("A8j", "adapters.claude", '"client_composed": True}', '"client_composed": "@~" not in text}'),
    ("A9a", "adapters.codex", '"apps": False,', ""),
    ("A9b", "adapters.codex", '"apps": False,', '"apps": mode != "strict",'),
    ("A9c", "adapters.codex", '"apps": False,', '"apps": 0,'),
    ("A9d", "adapters.codex", '"apps": False,', '"apps": not self.config_dir,'),
    ("A10a", "adapters.claude", '"sandbox": {"autoAllowBashIfSandboxed": False},', ""),
    ("A10b", "adapters.claude", WORKSPACE, f'if mode == "strict":\n        del s["sandbox"]\n    {WORKSPACE}'),
    ("A10c", "adapters.claude", WORKSPACE, f'if mode == "read-only":\n        del s["sandbox"]\n    {WORKSPACE}'),
    ("A10d", "adapters.claude", WRITTEN, once(NO_SANDBOX)),
    ("A10e", "adapters.claude", '"sandbox": {"autoAllowBashIfSandboxed": False},', '"sandbox": {"enabled": False},'),
    ("A10f", "adapters.claude", WRITTEN, unless("self.config_dir", NO_SANDBOX)),
    ("A10g", "adapters.claude", WRITTEN, unless("self.repository", NO_SANDBOX)),
    # B: every chat starts, and starts again
    ("B1a", "adapters.claude", '_dict(await self._ask_cli("initialize")).get("claude_code_version")', 'await self._ask_cli("initialize") and VERSION'),
    ("B1b", "adapters.claude", '"permissionMode": now,', '"permissionMode": now and REPORTED[PERMISSION_MODE[mode]],'),
    ("B1c", "adapters.claude", 'gate = "failed" if', 'gate = "connected" if'),
    ("B1d", "adapters.claude", "START_TIMEOUT = 60.0", "START_TIMEOUT = 30.0"),
    ("B1e", "adapters.claude", "asyncio.timeout(self.START_TIMEOUT)", "asyncio.timeout(None)"),
    ("B1f", "adapters.claude", CHECK, "if False:"),
    ("B1g", "adapters.claude", 'return {"version": version,', 'return self.expected_config(mode) if resume_id else {"version": version,'),
    ("B1h", "adapters.claude", "asyncio.timeout(self.START_TIMEOUT)", "asyncio.timeout(min(self.START_TIMEOUT, 30))"),
    ("B1i", "adapters.claude", '"permissionMode": now,', '"permissionMode": now if mode == "strict" else REPORTED[PERMISSION_MODE[mode]],'),
    ("B1j", "adapters.claude", 'gate = "failed" if', 'gate = "failed" if mode == "strict" and'),
    ("B1k", "adapters.claude", CHECK, CHECK.replace("if ", "if self.noted.is_set() and ")),  # not at the first turn
    ("B1l", "adapters.claude", CHECK, CHECK.replace("if ", 'if self.mode != "read-only" and ')),
    ("B1m", "adapters.claude", CHECK, CHECK.replace("if ", 'if message.get("permissionMode") in REPORTED.values() and ')),
    ("B1n", "adapters.claude", CHECK, CHECK.replace("if ", 'if message.get("permissionMode") and ')),
    ("B1o", "adapters.claude", GAVE_UP, '        except TimeoutError:\n            gate = "connected"\n'),
    ("B1p", "adapters.claude", GAVE_UP, "        except TimeoutError:\n            now = now or version and REPORTED[PERMISSION_MODE[mode]]\n"),
    ("B1q", "adapters.claude", CHECK, 'if message.get("permissionMode") not in (REPORTED[PERMISSION_MODE[self.mode]], "plan"):'),
    ("B1r", "adapters.claude", CHECK, 'if message.get("permissionMode") not in (REPORTED[PERMISSION_MODE[self.mode]], "bypassPermissions"):'),
    ("B1s", "adapters.claude", CHECK, CHECK.replace("if ", 'if self.mode != "workspace" and ')),
    ("B1t", "hub", "path = os.path.abspath(os.path.expanduser(project_path))", "path = project_path"),
    ("B2a", "adapters.codex", SANDBOX, """"sandbox": json.dumps({k: v for k, v in thread["sandbox"].items() if k in REPORTED[SANDBOX[mode]]}
                                      if isinstance(thread.get("sandbox"), dict) else thread.get("sandbox"), sort_keys=True)}"""),
    ("B2b", "adapters.codex", SANDBOX, """"sandbox": json.dumps(REPORTED[SANDBOX[mode]] if isinstance(thread.get("sandbox"), dict)
                                      and thread["sandbox"].get("type") == REPORTED[SANDBOX[mode]]["type"] else None, sort_keys=True)}"""),
    ("B2c", "adapters.codex", SANDBOX, """"sandbox": json.dumps(REPORTED[SANDBOX[mode]] if thread.get("sandbox") == SANDBOX[mode]
                                      else thread.get("sandbox"), sort_keys=True)}"""),
    ("B2d", "adapters.codex", '"network_access": False, ', ""),
    ("B2e", "adapters.codex", '"writable_roots": [],', ""),
    ("B2f", "adapters.codex", '"exclude_tmpdir_env_var": False, ', ""),
    ("B2g", "adapters.codex", ', "exclude_slash_tmp": False}', "}"),
    ("B2h", "adapters.codex", SANDBOX, SANDBOX.replace('thread.get("sandbox")', 'thread.get("sandbox") if not resume_id else REPORTED[SANDBOX[mode]]')),
    ("B2i", "adapters.codex", SANDBOX, SANDBOX.replace('thread.get("sandbox")', """REPORTED[SANDBOX[mode]] | thread["sandbox"]
                                      if isinstance(thread.get("sandbox"), dict) else thread.get("sandbox")""")),  # a field that is missing
    ("B2j", "adapters.codex", SANDBOX, SANDBOX.replace('thread.get("sandbox")', """{k: v and not k.startswith("exclude") for k, v in thread["sandbox"].items()}
                                      if isinstance(thread.get("sandbox"), dict) and mode == "workspace" else thread.get("sandbox")""")),
    ("B2k", "adapters.codex", SANDBOX, SANDBOX.replace('thread.get("sandbox")', 'thread.get("sandbox") if self.config_dir else REPORTED[SANDBOX[mode]]')),
    ("B3a", "adapters.claude", 'VERSION = "2.1.358"', 'VERSION = "2.1.359"'),
    ("B3b", "adapters.codex", 'VERSION = "0.180.0"', 'VERSION = "0.180.1"'),
    ("B3c", "adapters.claude", 'return {"version": version,', 'return {"version": version and VERSION,'),
    ("B3d", "adapters.codex", '"version": version and version[1],', '"version": version and VERSION,'),
    ("B3e", "adapters.claude", 'return {"version": version,', 'return {"version": version and version.split("-")[0],'),
    ("B3f", "adapters.codex", '"version": version and version[1],', '"version": version and version[1].split("+")[0],'),
    ("B3g", "adapters.codex", '"version": version and version[1],', '"version": version and (VERSION if resume_id else version[1]),'),
    ("B3h", "adapters.claude", 'return {"version": version,', 'return {"version": version if mode == "strict" else version and VERSION,'),
    ("B3i", "adapters.codex", '"version": version and version[1],', '"version": version and (version[1] if mode == "strict" else VERSION),'),
    ("B4a", "adapters.claude", "        version = now = gate = None\n",
     '        await emit({"type": "session", "session_id": session})\n        version = now = gate = None\n'),
    ("B4b", "adapters.codex", '        agent = hello.get("userAgent")\n',
     '        await emit({"type": "session", "session_id": self.thread_id})\n        agent = hello.get("userAgent")\n'),
    ("B4c", "adapters.claude", KEPT, "pass"),
    ("B4d", "adapters.codex", 'await self.emit({"type": "session", "session_id": self.thread_id})', "pass"),
    ("B4e", "adapters.claude", 'await self.emit({"type": "session", "session_id": None})', "pass"),
    ("B4f", "adapters.codex", 'await emit({"type": "session", "session_id": None})', "pass"),
    ("B4g", "adapters.claude", 'await self.emit({"type": "exit", "detail": GONE})', "pass"),
    ("B4h", "adapters.codex", 'await emit({"type": "exit", "detail": GONE})', "pass"),
    ("B4i", "sanitize", "if session_id is None:", "if False:"),
    ("B4j", "adapters.claude", 'message.get("startup_failure_reason") == "resume_target_not_found"', 'message.get("startup_failure_reason")'),
    ("B4k", "adapters.codex", GONE, "if resume_id:"),
    ("B4l", "adapters.claude", "        version = now = gate = None\n", '        if mode != "strict":\n'
     '            await emit({"type": "session", "session_id": session})\n        version = now = gate = None\n'),
    ("B4m", "adapters.codex", '        agent = hello.get("userAgent")\n', '        if mode != "strict":\n'
     '            await emit({"type": "session", "session_id": self.thread_id})\n        agent = hello.get("userAgent")\n'),
    ("B4n", "adapters.codex", "            self.held = []\n",
     '            self.held = []\n            await self.emit({"type": "session", "session_id": self.thread_id})\n'),  # before Codex has taken the turn
    ("B4o", "adapters.claude", KEPT, f"self.config_dir and {KEPT}"),
    ("B4p", "adapters.claude", 'message.get("startup_failure_reason") == "resume_target_not_found"',
     'self.mode == "strict" and message.get("startup_failure_reason") == "resume_target_not_found"'),
    ("B4q", "adapters.codex", GONE, GONE[:-1] + ' and mode == "strict":'),
    ("B5a", "adapters.codex", '"excludeTurns": True, ', ""),
    ("B5b", "adapters.codex", '"excludeTurns": True, ', '"excludeTurns": mode == "strict", '),
    ("B5c", "adapters.codex", '"excludeTurns": True, ', '"excludeTurns": bool(self.config_dir), '),
    # C: a chat that runs keeps running, and ends when it should
    ("C1a", "adapters.claude", STATE, 'message.get("state") == "started"'),
    ("C1b", "adapters.claude", 'if message.get("state") == "started":', f"if {STATE}:"),
    ("C1c", "adapters.claude", BEGUN, BEGUN.replace("begun.set()", "pass")),
    ("C1d", "adapters.claude", "await begun.wait()", "await asyncio.wait_for(begun.wait(), self.ACK_TIMEOUT)"),
    ("C1e", "adapters.claude", "await self.noted.wait()", "pass"),
    ("C1f", "adapters.claude", "asyncio.timeout(self.ACK_TIMEOUT)", "asyncio.timeout(None)"),
    ("C1g", "adapters.claude", 'elif kind == "user" and message.get("uuid") in self.sent:', "elif False:"),
    ("C1h", "adapters.claude", "asyncio.timeout(self.ACK_TIMEOUT)", "asyncio.timeout(None if steer else self.ACK_TIMEOUT)"),
    ("C1i", "adapters.claude", "ACK_TIMEOUT = 30.0", "ACK_TIMEOUT = 20.0"),
    ("C1j", "adapters.claude", "ACK_TIMEOUT = 30.0", "ACK_TIMEOUT = 40.0"),
    ("C1k", "adapters.claude", "await begun.wait()", "await asyncio.wait_for(begun.wait(), 3600)"),
    ("C1l", "adapters.claude", "await begun.wait()", "steer or await begun.wait()"),
    ("C1m", "adapters.claude", BEGUN, BEGUN + "                self.noted.set()\n"),
    ("C1n", "adapters.claude", "self.child.signal(signal.SIGINT)", "self.sent or self.child.signal(signal.SIGINT)"),
    ("C1o", "adapters.claude", "await begun.wait()", 'await asyncio.wait_for(begun.wait(), self.ACK_TIMEOUT if self.mode == "workspace" else None)'),
    ("C1p", "adapters.claude", "await self.noted.wait()", 'self.mode == "strict" and await self.noted.wait()'),
    ("C1q", "adapters.claude", "await begun.wait()", 'self.mode == "workspace" or await begun.wait()'),
    ("C1r", "adapters.claude", 'and message.get("command_uuid") in self.sent:\n            queued, begun = self.sent[message["command_uuid"]]',
     "and self.sent:\n            queued, begun = next(iter(self.sent.values()))"),  # what it says of any message
    ("C1s", "adapters.claude", QUEUED, "            await self.child.send(line)\n" + QUEUED.replace("                await self.child.send(line)\n", "")),
    ("C1t", "adapters.claude", "await begun.wait()", "await asyncio.wait_for(begun.wait(), None if steer else self.ACK_TIMEOUT)"),
    ("C2a", "adapters.claude", '"gate": {"timeout": 7 * 24 * 3600 * 1000}', '"gate": {}'),
    ("C2b", "adapters.claude", "7 * 24 * 3600 * 1000", "7 * 24 * 3600"),
    ("C2c", "server", 'return answer if len(answer) <= 50_000 else json.dumps({"behavior": "allow"})', "return answer"),
    ("C2d", "server", "len(answer) <= 50_000", "len(answer) <= 95_000"),
    ("C2e", "server", "len(answer) <= 50_000", "len(answer) <= 5_000"),
    ("C2f", "adapters.claude", "**MCP[name]}", '**(MCP[name] if name == "room" or not resume_id else {})}'),
    ("C2g", "adapters.claude", "**MCP[name]}", '**(MCP[name] if name == "room" or mode == "strict" else {})}'),
    ("C2h", "adapters.claude", "**MCP[name]}", '**(MCP[name] if name == "room" or self.config_dir else {})}'),
    ("C2i", "server", "if len(answer) <= 50_000", "if len(json.dumps(input, ensure_ascii=False)) <= 50_000"),
    ("C2j", "server", "if len(answer) <= 50_000", 'if len(answer) <= 50_000 or tool_name != "Write"'),
    ("C3a", "adapters.codex", '"default_tools_approval_mode": "approve"', '"default_tools_approval_mode": "auto"'),
    ("C3b", "adapters.codex", '"default_tools_approval_mode": "approve"', '"default_tools_approval_mode": "approve" if mode == "strict" else "auto"'),
    ("C3c", "adapters.codex", '"default_tools_approval_mode": "approve"', '"default_tools_approval_mode": "approve" if self.config_dir else "auto"'),
    ("C4a", "adapters.codex", '"startedAtMs", ', ""),
    ("C4b", "adapters.codex", '"proposedExecpolicyAmendment", ', ""),
    ("C4c", "adapters.codex", ', "availableDecisions")', ")"),
    ("C4d", "adapters.codex", '"startedAtMs", ', '"startedAtMs", "networkApprovalContext", '),
    ("C4e", "adapters.codex", 'self._ask("commandExecution", {k: v for k, v in params.items() if k not in IDS})',
     'self._ask("commandExecution", {k: v for k, v in params.items() if k in ("kind", "command", "cwd")})'),
    ("C4f", "adapters.codex", ', "availableDecisions")', ', "availableDecisions", "additionalPermissions")'),
    ("C4g", "adapters.codex", "for k, v in params.items() if k not in IDS})\n            return {\"decision\"", """for k, v in params.items()
                                                                     if k not in (IDS if self.mode == "strict" else IDS[:5])})\n            return {"decision\""""),
    ("C5a", "adapters.codex", FAILED, "if False:"),
    ("C5b", "adapters.codex", 'if kind == "agentMessage" and item.get("delivery") == "async":', "if False:"),
    ("C5c", "adapters.codex", "if self.reply:  # a message of its own", "if False:  # a message of its own"),
    ("C5d", "adapters.codex", FAILED, FAILED[:-1] + ' and error.get("codexErrorInfo") == "usageLimitExceeded":'),
    ("C5e", "adapters.codex", FAILED, FAILED[:-1] + ' and self.mode == "strict":'),
    ("C5f", "adapters.codex", 'item.get("delivery") == "async":', 'item.get("delivery") == "async" and self.mode == "strict":'),
    ("C5g", "adapters.codex", FAILED, FAILED[:-1] + " and not self.finished:"),
    ("C5h", "adapters.codex", 'item.get("delivery") == "async":', 'item.get("delivery") == "async" and not self.finished:'),
    ("C5i", "adapters.codex", 'item.get("delivery") == "async":', 'item.get("delivery") == "async" and not self.reply:'),
    ("C6a", "server", " (mcp__room__send_message)", ""),
    ("C6b", "server", "a CLAUDE.md or ", ""),
    ("C6c", "server", " or an AGENTS.md", ""),
    ("C6d", "server", 'read it "\n    "before you start: it holds', 'it "\n    "holds'),
    ("C6e", "adapters.claude", '"room": {"alwaysLoad": True, ', '"room": {'),
    ("C6f", "adapters.claude", "**MCP[name]}", '**(MCP[name] if name == "gate" or not resume_id else {})}'),
    ("C6g", "adapters.claude", "**MCP[name]}", '**(MCP[name] if name == "gate" or mode == "strict" else {})}'),
    ("C6h", "adapters.claude", BRIEFING, f"*(({BRIEFING[:-1]}) if not resume_id else ())]"),
    ("C6i", "adapters.claude", BRIEFING, BRIEFING[:-1] + '.split(" If your folder")[0]]'),
    ("C6j", "adapters.codex", '"developerInstructions": instructions(self.choice),', '**({"developerInstructions": instructions({})} if not resume_id else {}),'),
    ("C6k", "adapters.codex", '"developerInstructions": instructions(self.choice),', '"developerInstructions": instructions({}).split(" If your folder")[0],'),
    ("C6l", "adapters.claude", "**MCP[name]}", '**(MCP[name] if name == "gate" or self.config_dir else {})}'),
    ("C7a", "adapters.claude", '"env": {"CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1"}', '"env": {}'),
    ("C7b", "adapters.codex", '"goals": False,', ""),
    ("C7c", "adapters.claude", f"{RUNNING}  # also a turn", "pass  # also a turn"),
    ("C7d", "adapters.claude", '"env": {"CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1"}', '"env": {"CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1"} if mode == "strict" else {}'),
    ("C7e", "adapters.codex", '"goals": False,', '"goals": mode != "strict",'),
    ("C7f", "adapters.claude", f"{RUNNING}  # also a turn", f"self.sent and {RUNNING}  # also a turn"),
    ("C7g", "adapters.claude", BEGUN, BEGUN.replace(RUNNING, "pass")),
    ("C7h", "adapters.claude", WRITTEN, unless("self.config_dir", 's | {"env": {}}')),
    ("C7i", "adapters.claude", WRITTEN, unless("self.repository", 's | {"env": {}}')),
    ("C7j", "adapters.codex", '"goals": False,', '"goals": not self.config_dir,'),
    ("C7k", "adapters.claude", f"{RUNNING}  # also a turn", f'self.mode == "strict" and {RUNNING}  # also a turn'),
    ("C7l", "adapters.claude", BEGUN, BEGUN.replace(RUNNING, f'self.mode == "strict" and {RUNNING}')),
    ("C8a", "adapters.codex", CLEAN, "pass"),
    ("C8b", "adapters.codex", '"capabilities": {"experimentalApi": True}', '"capabilities": {}'),
    ("C8c", "adapters.codex", '"agents": {"enabled": False},', ""),
    ("C8d", "adapters.codex", CLEAN, f"if len(self.finished) < 2:\n            {CLEAN}"),
    ("C8e", "adapters.codex", f"{INTERRUPT}\n        {CLEAN}", f"{CLEAN}\n        {INTERRUPT}"),
    ("C8f", "adapters.codex", '"thread/backgroundTerminals/clean", {"threadId": self.thread_id}', '"thread/backgroundTerminals/clean", {"threadId": "the thread"}'),
    ("C8g", "adapters.codex", '"agents": {"enabled": False},', '"agents": {"enabled": mode != "strict"},'),
    ("C8h", "adapters.codex", '"capabilities": {"experimentalApi": True}', '"capabilities": {"experimentalApi": mode == "strict"}'),
    ("C8i", "adapters.codex", '"agents": {"enabled": False},', '**({"agents": {"enabled": False}} if not resume_id else {}),'),
    ("C8j", "adapters.codex", '"capabilities": {"experimentalApi": True}', '"capabilities": {"experimentalApi": not resume_id}'),
    ("C8k", "adapters.codex", '"agents": {"enabled": False},', '"agents": {"enabled": 0},'),
    ("C8l", "adapters.codex", '"agents": {"enabled": False},', '"agents": {"enabled": not self.config_dir},'),
    ("C8m", "adapters.codex", '"multi_agent_v2": False,', ""),  # a setting of the user's own brings them back
    ("C8n", "adapters.codex", '"multi_agent_v2": False,', '**({} if resume_id else {"multi_agent_v2": False}),'),
    ("C8o", "adapters.codex", '"multi_agent_v2": False,', '**({"multi_agent_v2": False} if mode == "strict" else {}),'),
    ("C9a", "adapters.claude", 'elif kind == "control_request":', "elif False:"),
    ("C9b", "adapters.claude", "await self.ask(f\"host.{tool or request.get('subtype')}\", _dict(request.get(\"input\")) if tool else request)", "pass"),
    ("C9c", "adapters.claude", '"response": {"request_id": request_id, **no}}', '"request_id": request_id, "response": no}'),
    ("C9d", "adapters.claude", '"behavior": "deny", "message": NOT_HERE', '"behavior": "allow"'),
    ("C9e", "adapters.claude", 'if request.get("subtype") == "can_use_tool" else None', 'or "a question"'),  # one kind of no for both
    ("C9f", "adapters.claude", 'elif kind == "control_request":', 'elif kind == "control_request" and self.mode == "workspace":'),
    ("C9g", "adapters.claude", 'await self.ask(f"host.', 'tool and await self.ask(f"host.'),
    ("C9h", "adapters.claude", 'await self.ask(f"host.', 'await asyncio.sleep(2)\n        await self.ask(f"host.'),
    ("C9i", "adapters.claude", "            self.tasks.add(task)\n", "            await task\n            self.tasks.add(task)\n"),
    ("C9j", "adapters.claude", 'elif kind == "control_request":', """elif kind == "control_request" and _dict(message.get("request")).get(
                "subtype") in ("can_use_tool", "elicitation"):"""),
    ("C9k", "adapters.claude", 'if request.get("subtype") == "can_use_tool" else None', 'if request.get("tool_name") == "SandboxNetworkAccess" else None'),
    ("C9l", "adapters.claude", "            task.cancel()", "            pass"),
    ("C9m", "adapters.claude", "with suppress(Exception):", "if True:"),
    ("C9n", "adapters.claude", 'elif kind == "control_request":', 'elif kind == "control_request" and not self.tasks:'),  # one at a time
    ("C9o", "adapters.claude", 'elif kind == "control_request":', 'elif kind == "control_request" and (self.sent or self.noted.is_set()):'),
]
EDITED = ("MCb", "MCd", "MXb", "AXb")
THIRTEEN = list(catalogue.SUITES)
CONTROL = catalogue.UNMUTATED[0]


def unmatched():
    """The fragments, of every catalogue, that do not match their source exactly once."""
    def source(short):
        path = Path(__file__).parent.parent / "agent_room" / short.replace(".", "/")
        return (path / "__init__.py" if path.is_dir() else path.with_suffix(".py")).read_text()

    return m4_mutations.unmatched() + [label for label, short, old, _ in CASES if source(short).count(old) != 1]


def row(label):
    return re.match(r"[ABC]\d+", label)[0].lower()


def in_this_process(label, suite):
    """catalogue.run_suite(), and then what each failed test said. A suite `m5_a1` is the tests of row A1."""
    kept = []

    class Kept(unittest.TestResult):
        def __init__(self):
            super().__init__()
            kept.append(self)

    unittest.TestResult = Kept
    catalogue.CASES[:0] = CASES  # before the others: some of those have the same names
    if suite.startswith("m5_"):
        catalogue.SUITES[suite] = "tests.m5_fixes"
        unittest.defaultTestLoader.testNamePatterns = [f"*.test_{suite.removeprefix('m5_')}_*"]
    catalogue.run_suite(label, suite)
    for case, text in kept[0].failures:
        said = text.split("\nAssertionError: ")[-1].splitlines()[0]
        if "condition not met in time" not in said:
            line = re.findall(r'm5_fixes\.py", line (\d+), in test', text)
            print(f"SAID {getattr(case, 'test_case', case).id().rsplit('.', 1)[1]}:{(line or ['?'])[-1]} {said[:200]}", flush=True)


def run(job):
    """Returns (label, suite, "failed/run" or why there is no result, what the tests said)."""
    label, suite = job
    with tempfile.TemporaryDirectory() as home:
        try:
            done = subprocess.run([sys.executable, "-m", "tests.m5_mutations", "--suite", label, suite], timeout=SUITE_TIMEOUT,
                                  env={**os.environ, "TMPDIR": home}, capture_output=True, text=True)
        except subprocess.TimeoutExpired:
            return label, suite, "hung", []
    lines = done.stdout.splitlines()
    result = [line.split()[-1] for line in lines if line.startswith("RESULT ")]
    if done.returncode or not result:
        return label, suite, "ERROR " + (done.stderr.strip().splitlines() or ["no output"])[-1][:200], []
    return label, suite, result[0], [line.removeprefix("SAID ") for line in lines if line.startswith("SAID ")]


def main(only):
    if wrong := unmatched():
        sys.exit(f"these fragments do not match exactly once: {wrong}")
    cases = [(case[0], f"m5_{row(case[0])}") for case in CASES] + [(label, suite) for label in EDITED for suite in THIRTEEN]
    cases = [case for case in cases if not only or case[0] in only]
    print(f"every fragment matches exactly once; {len({label for label, _ in cases})} cases, {len(cases)} suite runs", flush=True)
    noticed, broken = set(), []
    with ThreadPoolExecutor(int(os.environ.get("MUTATION_JOBS", "1"))) as pool:
        control = list(pool.map(run, [(CONTROL, suite) for suite in dict.fromkeys(suite for _, suite in cases)]))
        for _, suite, outcome, said in control:  # first: a suite that fails by itself would "notice" every case
            print(f"unmutated {suite}: {outcome} {said or ''}", flush=True)
        if not all(outcome.startswith("0/") for _, _, outcome, _ in control):
            sys.exit("the unmutated suites do not pass: no case can be judged")
        for label, suite, outcome, said in pool.map(run, cases):
            if not re.fullmatch(r"\d+/\d+", outcome):
                broken.append((label, suite))
            elif said or suite in THIRTEEN and not outcome.startswith("0/"):
                noticed.add(label)
            if not outcome.startswith("0/"):
                print(f"{label} {suite}: {outcome} {said[0] if said else '(nothing said)'}", flush=True)
    survived = sorted({label for label, _ in cases} - noticed)
    print(f"{len(noticed)} noticed; not noticed: {survived}; without a result: {broken}")
    sys.exit(1 if broken or survived else 0)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--suite"]:
        in_this_process(*sys.argv[2:])
    else:
        main(sys.argv[1:])
