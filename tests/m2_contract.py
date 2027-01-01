"""M2 tier 1: each adapter against its simulated CLI (ARCHITECTURE §10.2, M2_PLAN.md AC-3 to AC-7).

    uv run --locked python -m unittest -v tests.m2_contract

The fakes replay hand-written fixtures and assert every line they receive; a scenario that receives
anything else fails, and the tests read its report.
"""
import asyncio
import hashlib
import importlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import suppress
from pathlib import Path
from unittest import mock

from agent_room.adapters import FAKES, adapter_for
from agent_room.adapters.process import Child, NotRunning
from agent_room.hub import MODES, Hub, HubError
from agent_room.server import serve

from .m2_util import DIRS, FAKE, FIXTURES, M2Case, scenario, substitutions, write_scenario
from .util import HubCase, until

MODULES = {"claude": "claude", "codex": "codex", "antigravity": "acp"}
# The adapters built so far (M2 steps 5 to 7 add one each); every test below runs for each of them.
PROVIDERS = [p for p in ("codex", "claude", "antigravity") if importlib.util.find_spec(f"agent_room.adapters.{MODULES[p]}")]
ACCEPTED = 2  # in every turn.jsonl, the CLI has accepted the turn after its first two steps
CANARIES = ("CANARY", "canary")  # every secret and every private text in the fixtures carries one


def gone(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False

ACP_SCHEMA_SHA256 = "20733502ca057586f264ace225f4ce8145fbf2ad7eeef7634cdd09bc86223fd2"


class Fakes(unittest.TestCase):
    """Step 4: the fakes themselves. They assert what they receive, so a wrong line fails the scenario."""

    def drive(self, provider, lines, argv, mode="strict"):
        home = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, home, True)
        write_scenario(home, scenario(provider, ["start"], substitutions(provider, mode)))
        mcp = home / "run" / "1" / "mcp.json"
        mcp.parent.mkdir(parents=True)
        mcp.write_text(json.dumps({"mcpServers": {"gate": {"type": "http", "url": "http://127.0.0.1:1/mcp/gate",
                                                           "headers": {"Authorization": "Bearer ${AGENT_ROOM_TOKEN}"}}}}))
        argv = [a.replace("@mcp@", str(mcp)) for a in argv]
        env = {"PATH": os.defpath, "HOME": str(home), "AGENT_ROOM_TOKEN": "aroom_" + "t" * 43}
        proc = subprocess.run([sys.executable, str(FAKES / FAKE[provider]), *argv], env=env, cwd=home, timeout=20,
                              input="".join(json.dumps(line) + "\n" for line in lines), capture_output=True, text=True)
        return proc.returncode, json.loads((home / "report.json").read_text()), proc.stdout

    CLAUDE_ARGV = ["-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
                   "--replay-user-messages", "--session-id", "0b0c39a6-1c1b-4f1e-9c3b-6f3e8a3b2c1d",
                   "--mcp-config", "@mcp@", "--permission-prompt-tool", "mcp__gate__permission_prompt",
                   "--permission-mode", "manual", "--settings", json.dumps({
                       "showThinkingSummaries": True, "crossSessionInbound": "refuse", "disableClaudeAiConnectors": True, "sandbox": {"autoAllowBashIfSandboxed": False},
                       "permissions": {"deny": ["Edit(//h/**)", "Edit(//c/**)", "Edit(//w/**/.claude/agent-memory/**)",
                                                "Edit(//w/**/.claude/agent-memory-local/**)", "Edit(//w/**/.claude/launch.json)",
                                                "Agent(isolation:*)"], "ask": ["WebFetch"]},
                       "hooks": {"WorktreeCreate": [{"hooks": [{"type": "command", "command": "false"}]}]},
                       "env": {"CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1"}}),
                   "--setting-sources", "user", "--tools", "Bash,Read,Edit,Write,NotebookEdit,WebFetch,WebSearch,Task,TaskStop,Skill,ToolSearch",
                   "--append-system-prompt", "Agent Room connects you"]
    CLAUDE = [{"type": "control_request", "request_id": "1", "request": {"subtype": "initialize"}},
              {"type": "control_request", "request_id": "2", "request": {"subtype": "set_permission_mode", "mode": "default"}},
              {"type": "control_request", "request_id": "3", "request": {"subtype": "mcp_reconnect", "serverName": "gate"}}]
    APP_SERVER = ["app-server", "-c", 'projects={"/w"={trust_level="untrusted"},"/"={trust_level="untrusted"}}']
    CODEX = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
                 "clientInfo": {"name": "agent-room", "version": "0.1.0"}, "capabilities": {"experimentalApi": True}}},
             {"jsonrpc": "2.0", "method": "initialized"},
             {"jsonrpc": "2.0", "id": 2, "method": "thread/start", "params": {
                 "cwd": "/w", "approvalPolicy": "on-request", "approvalsReviewer": "user", "sandbox": "read-only",
                 "developerInstructions": "Agent Room connects you", "config": {
                     "features": {"apps": False, "goals": False, "multi_agent_v2": False}, "agents": {"enabled": False},
                     "shell_environment_policy": {"exclude": ["AGENT_ROOM_TOKEN"]}, "web_search": "cached",
                     "sandbox_workspace_write": {"network_access": False, "writable_roots": [], "exclude_tmpdir_env_var": False,
                                                 "exclude_slash_tmp": False},
                     "mcp_servers": {"room": {
                         "url": "http://127.0.0.1:9/mcp/room", "bearer_token_env_var": "AGENT_ROOM_TOKEN",
                         "default_tools_approval_mode": "approve"}}}}}]
    ACP = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": 1, "clientCapabilities": {}}},
           {"jsonrpc": "2.0", "id": 2, "method": "session/new", "params": {"cwd": "/w", "mcpServers": [{
               "type": "http", "name": "room", "url": "http://127.0.0.1:9/mcp/room",
               "headers": [{"name": "Authorization", "value": "Bearer aroom_" + "t" * 43}]}]}},
           {"jsonrpc": "2.0", "id": 3, "method": "session/set_mode", "params": {"sessionId": "sess_demo", "modeId": "default"}}]

    def test_each_fake_accepts_the_documented_handshake(self):
        for provider, lines, argv in (("claude", self.CLAUDE, self.CLAUDE_ARGV), ("codex", self.CODEX, self.APP_SERVER),
                                      ("antigravity", self.ACP, ["acp", "--sandbox"])):
            code, report, out = self.drive(provider, lines, argv)
            self.assertEqual((code, report["failures"]), (0, []), provider)
            self.assertEqual(report["done"], len(scenario(provider, ["start"], substitutions(provider, "strict"))), provider)
            first = json.loads(out.splitlines()[0])
            self.assertIn("jsonrpc" if provider == "antigravity" else "type" if provider == "claude" else "result", first)
            if provider == "codex":
                self.assertNotIn("jsonrpc", first)  # Codex omits it on the wire

    def test_a_wrong_line_fails_the_scenario(self):
        wrong = [
            ("claude", [], [a.replace("manual", "bypassPermissions") for a in self.CLAUDE_ARGV], "forbidden"),
            ("claude", [], self.CLAUDE_ARGV + ["--bare"], "forbidden"),
            ("claude", [], self.CLAUDE_ARGV[:-2], "argv"),
            ("claude", [self.CLAUDE[0], self.CLAUDE[0]], self.CLAUDE_ARGV, "a line received"),
            *(("claude", [{**self.CLAUDE[0], "request": {"subtype": secret}}], self.CLAUDE_ARGV, "forbidden")
              for secret in ("mcp_status", "get_settings")),  # each would bring the user's keys into the hub
            ("codex", [self.CODEX[0], self.CODEX[1], json.loads(json.dumps(self.CODEX[2]).replace('"on-request"', '"never"'))],
             self.APP_SERVER, "forbidden"),
            ("codex", [*self.CODEX[:2], json.loads(json.dumps(self.CODEX[2]).replace('"read-only"', '"danger-full-access"'))],
             self.APP_SERVER, "forbidden"),
            *(("codex", [*self.CODEX[:2], {"jsonrpc": "2.0", "id": 2, "method": method, "params": {}}], self.APP_SERVER, "forbidden")
              for method in ("thread/shellCommand", "config/read")),
            ("codex", [*self.CODEX[:2], json.loads(json.dumps(self.CODEX[2]).replace('"user"', '"auto_review"'))],
             self.APP_SERVER, "a line received"),
            ("codex", [*self.CODEX, {"jsonrpc": "2.0", "id": 3, "method": "turn/start", "params": {}}],
             self.APP_SERVER, "unexpected line"),
            ("codex", [], ["app-server"], "argv"),
            ("antigravity", [json.loads(json.dumps(self.ACP[0]).replace("{}", '{"terminal": true}')), *self.ACP[1:]],
             ["acp", "--sandbox"], "forbidden"),
            ("antigravity", [*self.ACP[:2], json.loads(json.dumps(self.ACP[2]).replace('"default"', '"auto"'))],
             ["acp", "--sandbox"], "forbidden"),
            ("antigravity", self.ACP, ["acp"], "argv"),
        ]
        for provider, lines, argv, why in wrong:
            code, report, _ = self.drive(provider, lines, argv)
            self.assertEqual(code, 3, (provider, why))
            self.assertEqual(len(report["failures"]), 1, (provider, why))
            self.assertIn(why, report["failures"][0], (provider, why))

    def test_every_fixture_names_its_provenance(self):
        for provider in DIRS.values():
            for path in sorted((FIXTURES / provider).glob("*.jsonl")):
                first = json.loads(path.read_text().splitlines()[0])
                self.assertEqual(list(first), ["provenance"], path)
                self.assertIs(first["provenance"]["recorded"], False, path)
                self.assertTrue(first["provenance"].get("cli") or first["provenance"].get("protocol"), path)

    def test_the_acp_fixtures_use_the_vendored_schema(self):
        schema = (FIXTURES / "acp" / "schema.json").read_bytes()
        self.assertEqual(hashlib.sha256(schema).hexdigest(), ACP_SCHEMA_SHA256)
        defs = json.loads(schema)["$defs"]
        text = schema.decode()
        for path in (FIXTURES / "acp").glob("*.jsonl"):
            for step in map(json.loads, path.read_text().splitlines()[1:]):
                line = step.get("recv") or step.get("send")
                if isinstance(line, dict) and "method" in line:
                    self.assertIn(f'"{line["method"]}"', text, (path.name, line["method"]))
                    update = (line.get("params") or {}).get("update", {}).get("sessionUpdate")
                    if update:
                        self.assertIn(f'"{update}"', text, (path.name, update))
        kinds = {o["const"] for o in defs["PermissionOptionKind"]["oneOf"]}
        self.assertEqual(kinds, {"allow_once", "allow_always", "reject_once", "reject_always"})
        self.assertTrue({"execute", "edit", "read", "fetch"} <= {o["const"] for o in defs["ToolKind"]["oneOf"]})



class Contract(M2Case):
    """AC-3 to AC-7, one parametrized suite for every adapter."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        for provider in PROVIDERS:  # short timeouts: a scenario that stops answering is the point of some tests
            cls = getattr(importlib.import_module(f"agent_room.adapters.{MODULES[provider]}"),
                          {"claude": "ClaudeAdapter", "codex": "CodexAdapter", "antigravity": "AcpAdapter"}[provider])
            for name, seconds in (("START_TIMEOUT", 3), ("ACK_TIMEOUT", 0.5)):
                patcher = mock.patch.object(cls, name, seconds)
                patcher.start()
                self.addCleanup(patcher.stop)
        patcher = mock.patch.object(Child, "TERM_TIMEOUT", 1)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.n = 0

    def name(self, provider):
        self.n += 1
        return f"{provider[:2]}{self.n}"

    async def finished(self, agent_id, state="idle"):
        """Wait until the fake has done its whole scenario and the agent is in `state`; it asserted every line."""
        await until(lambda: (self.report(agent_id) or {}).get("done") == self.steps(agent_id) and self.state(agent_id) == state
                    or bool(self.failures(agent_id)))
        self.assertEqual(self.failures(agent_id), [])

    async def turn(self, agent_id, text="Build the parser."):
        await self.hub.post(self.room, None, [self.hub.agent(agent_id)["name"]], text)

    def queued(self, agent_id):
        return [r[0] for r in self.q("SELECT state FROM deliveries WHERE agent_id=?", agent_id)]

    # ---- AC-3 ----------------------------------------------------------------------------

    async def test_argv_and_first_messages_in_every_mode(self):
        for provider in PROVIDERS:
            for mode in MODES:
                with self.subTest(provider=provider, mode=mode):
                    agent_id = await self.launch(self.name(provider), provider, "turn", mode=mode)
                    self.assertEqual(self.state(agent_id), "idle")
                    await self.turn(agent_id)
                    await self.finished(agent_id)
                    self.assertEqual(self.queued(agent_id), ["delivered"])
                    await self.hub.stop_agent(agent_id)

    # ---- AC-4 ----------------------------------------------------------------------------

    async def test_start_can_be_cancelled_at_each_await_and_stop_follows(self):
        for provider in PROVIDERS:
            total = len(scenario(provider, ["start"], substitutions(provider, "strict")))
            for done in range(total + 1):
                with self.subTest(provider=provider, cancelled_after=done):
                    name = self.name(provider)
                    agent_id = await self.launch(name, provider, start=False)
                    start = asyncio.create_task(self.hub.start_agent(agent_id))
                    await (until(lambda: (self.report(agent_id) or {}).get("done", 0) >= done or start.done())
                           if done else asyncio.sleep(0))
                    start.cancel()
                    with suppress(asyncio.CancelledError):
                        await start
                    if agent_id in self.hub.launches:  # the start had already finished: a stop ends it instead
                        await self.hub.stop_agent(agent_id)
                    self.assertNotIn(agent_id, self.hub.launches)
                    self.assertEqual(tuple(self.q("SELECT state, exit_confirmed FROM agents WHERE id=?", agent_id)[0]),
                                     ("stopped", 1))
                    child = self.made[name].child
                    self.assertTrue(child is None or child._spawn is None or child._spawn.result().returncode is not None)
                    await self.made[name].stop()  # again: still safe

    async def test_send_returns_raises_or_ends_the_launch(self):
        for provider in PROVIDERS:
            with self.subTest(provider=provider, outcome="no answer"):  # sent, unanswered: the launch is ended
                deaf = [{"each_turn": None}] if provider == "claude" else []  # it does not even say that it has the message
                agent_id = await self.launch(self.name(provider), provider, *deaf, ("turn", 0, 1))
                await self.turn(agent_id)
                await until(lambda: self.state(agent_id) == "stopped")
                self.assertEqual(self.queued(agent_id), ["queued"])  # offered again at the next start
                self.assertIn("CLI exited: no answer", self.hub.agent(agent_id)["state_reason"])
                self.assertEqual(self.failures(agent_id), [])
            if provider != "claude":  # stream-json has no way to refuse a turn
                with self.subTest(provider=provider, outcome="refused"):  # the CLI said no: nothing was accepted
                    agent_id = await self.launch(self.name(provider), provider, "refuse")
                    await self.turn(agent_id)
                    await self.finished(agent_id)
                    self.assertEqual(self.queued(agent_id), ["queued"])  # kept for the next opportunity
            with self.subTest(provider=provider, outcome="not running"):  # nothing can be sent: it raises
                agent_id = await self.launch(self.name(provider), provider)
                adapter = self.made[self.hub.agent(agent_id)["name"]]
                await self.hub.stop_agent(agent_id)
                with self.assertRaises(NotRunning):
                    await adapter.send("hello")
                self.assertEqual(self.failures(agent_id), [])

    async def test_stop_waits_for_the_process_and_can_be_repeated(self):
        for provider in PROVIDERS:
            with self.subTest(provider=provider):
                agent_id = await self.launch(self.name(provider), provider, {"ignore": "SIGTERM"})
                adapter = self.made[self.hub.agent(agent_id)["name"]]
                await until(lambda: (self.report(agent_id) or {}).get("done") == self.steps(agent_id))
                pid = self.report(agent_id)["pid"]
                await asyncio.gather(adapter.stop(), adapter.stop())  # it ignores terminate: killed after the timeout
                self.assertTrue(gone(pid))
                await adapter.stop()
                await self.hub.stop_agent(agent_id)
                self.assertEqual(self.state(agent_id), "stopped")
                await adapter_for(self.hub, self.hub.agent(agent_id)).stop()  # an adapter whose start never ran

    async def test_a_stale_launch_is_ignored_and_denied(self):
        for provider in PROVIDERS:
            with self.subTest(provider=provider):
                agent_id = await self.launch(self.name(provider), provider)
                old = self.made[self.hub.agent(agent_id)["name"]]
                await self.hub.stop_agent(agent_id)
                self.script(agent_id)
                await self.hub.start_agent(agent_id)  # a new launch of the same agent
                events = self.q("SELECT COUNT(*) FROM events")[0][0]
                await old.emit({"type": "text", "text": "late"})
                await old.emit({"type": "violation", "detail": "late"})
                self.assertEqual(self.q("SELECT COUNT(*) FROM events")[0][0], events)
                self.assertEqual(self.state(agent_id), "idle")
                allowed, reason = await old.ask("Bash", {"command": "ls"})
                self.assertEqual((allowed, reason), (False, "the agent has no verified launch"))
                await self.hub.stop_agent(agent_id)

    async def test_a_launch_that_reports_no_or_other_settings_is_refused(self):
        cases = {"claude": [({"reported_mode": "acceptEdits"}, "mismatch in permissionMode"),
                            ({"gate_answer": "error"}, "mismatch in gate"),
                            ({"first": ("start", 0, 2)}, "the CLI reported no settings")],
                 "codex": [({"reported_sandbox": "workspace-write"}, "mismatch in sandbox"),
                           ({"reported_reviewer": "auto_review"}, "mismatch in approvalsReviewer"),
                           ({"reported_policy": None, "reported_sandbox": None, "reported_reviewer": None},
                            "mismatch in approvalPolicy, approvalsReviewer, sandbox")],
                 "antigravity": [({"reported_mode": "accept-edits"}, "mismatch in modeId"),
                                 ({"reported_mode": None}, "mismatch in modeId")]}
        for provider in PROVIDERS:
            for overrides, reason in cases[provider]:
                with self.subTest(provider=provider, reason=reason):
                    name = self.name(provider)
                    agent_id, _ = self.hub.create_agent(self.room, name, provider, "sim")
                    first = overrides.pop("first", None)
                    if first:
                        write_scenario(self.home(agent_id), scenario(provider, [first], substitutions(provider, "strict")))
                    else:
                        self.script(agent_id, **overrides)
                    with self.assertRaisesRegex(HubError, reason):
                        await self.hub.start_agent(agent_id)
                    self.assertEqual(tuple(self.q("SELECT state, exit_confirmed FROM agents WHERE id=?", agent_id)[0]),
                                     ("refused", 1))
                    self.assertTrue(gone(self.report(agent_id)["pid"]))

    # ---- AC-5 ----------------------------------------------------------------------------

    async def test_approvals_reach_the_broker_and_the_answer_reaches_the_cli(self):
        expected = {"claude": [("Bash", True), ("Bash", False)],
                    "codex": [("commandExecution", True), ("commandExecution", False), ("fileChange", True),
                              ("fileChange", False), ("item/permissions/requestApproval", None),  # denied by the broker
                              ("mcp__docs__elicitation", True), ("mcp__docs__elicitation", False)],
                    "antigravity": [("execute", True), ("edit", False), ("execute", True)]}
        for provider in PROVIDERS:
            with self.subTest(provider=provider):
                agent_id = await self.launch(self.name(provider), provider, "approvals")
                await self.turn(agent_id)
                for _, allow in [e for e in expected[provider] if e[1] is not None]:  # the fake asserts each answer
                    await until(lambda: self.hub.pending or self.failures(agent_id))
                    self.assertEqual(self.failures(agent_id), [])
                    self.hub.decide(min(self.hub.pending), allow)
                await self.finished(agent_id)
                rows = self.q("SELECT tool, status FROM permission_requests WHERE agent_id=? ORDER BY id", agent_id)
                self.assertEqual([tuple(r) for r in rows],
                                 [(tool, "allowed" if allow else "denied") for tool, allow in expected[provider]])

    # ---- AC-6 ----------------------------------------------------------------------------

    async def test_interrupt(self):
        for provider in PROVIDERS:
            with self.subTest(provider=provider):
                if provider == "claude":  # SIGINT ends the CLI; the human's next start resumes the session (§3.1)
                    agent_id = await self.launch(self.name(provider), provider, ("turn", 0, ACCEPTED))
                    await self.turn(agent_id)
                    await until(lambda: self.report(agent_id)["done"] == self.steps(agent_id))
                    await self.made[self.hub.agent(agent_id)["name"]].interrupt()
                    await until(lambda: self.state(agent_id) == "stopped")
                    self.assertEqual(self.report(agent_id)["signals"], ["SIGINT"])
                    self.assertEqual(self.hub.agent(agent_id)["state_reason"], "CLI exited: exit status 130")
                    session = self.hub.agent(agent_id)["provider_session_id"]
                    self.script(agent_id, resume=session)
                    await self.hub.start_agent(agent_id)
                    self.assertEqual(self.failures(agent_id), [])
                    self.assertEqual(self.report(agent_id)["argv"][7:9], ["--resume", session])
                    continue
                agent_id = await self.launch(self.name(provider), provider, "interrupt")
                await self.turn(agent_id)
                await until(lambda: self.report(agent_id)["done"] >= self.steps(agent_id) - 3 or self.failures(agent_id))
                if provider == "codex":  # the fake's progress can precede the adapter's receipt of the turn id
                    await until(lambda: self.made[self.hub.agent(agent_id)["name"]].turn_id)
                if provider == "antigravity":  # a permission request is waiting: the cancel answers it "cancelled"
                    await until(lambda: self.hub.pending)
                await self.made[self.hub.agent(agent_id)["name"]].interrupt()
                await self.finished(agent_id)
                if provider == "antigravity":
                    self.assertEqual(self.q("SELECT status FROM permission_requests WHERE agent_id=?", agent_id)[0][0],
                                     "expired")

    async def test_resume_after_a_hub_restart_relaunches_nothing(self):
        ids = {}
        for provider in PROVIDERS:
            ids[provider] = await self.launch(self.name(provider), provider, "turn")
            await self.turn(ids[provider])
            await self.finished(ids[provider])
        pids = {p: self.report(i)["pid"] for p, i in ids.items()}
        sessions = {p: self.hub.agent(i)["provider_session_id"] for p, i in ids.items()}
        await self.hub.close()
        self.server.should_exit = True
        await asyncio.wait_for(self.server_task, 10)
        self.hub = Hub(self.dir, self.make)
        self.server, self.server_task = await serve(self.hub)
        await asyncio.sleep(0.3)
        for provider, agent_id in ids.items():
            with self.subTest(provider=provider):
                self.assertTrue(gone(pids[provider]))
                self.assertEqual(self.state(agent_id), "stopped")  # nothing was relaunched
                self.assertEqual(self.report(agent_id)["pid"], pids[provider])
                self.script(agent_id, "turn", resume=sessions[provider])
                await self.hub.start_agent(agent_id)
                await self.turn(agent_id, "Go on.")
                await self.finished(agent_id)

    async def test_a_crash_mid_turn_ends_the_launch(self):
        for provider in PROVIDERS:
            with self.subTest(provider=provider):
                agent_id = await self.launch(self.name(provider), provider, ("turn", 0, ACCEPTED), {"exit": 1})
                await self.turn(agent_id)
                await until(lambda: self.state(agent_id) == "stopped")
                self.assertEqual(self.hub.agent(agent_id)["state_reason"], "CLI exited: exit status 1")
                self.assertEqual(self.queued(agent_id), ["delivered"])  # it had accepted the turn
                self.script(agent_id, resume=self.hub.agent(agent_id)["provider_session_id"])
                await self.hub.start_agent(agent_id)  # the hub is unharmed and the agent can start again
                self.assertEqual(self.state(agent_id), "idle")

    async def test_malformed_and_oversized_lines_are_survived(self):
        for provider in PROVIDERS:
            with self.subTest(provider=provider):
                agent_id = await self.launch(self.name(provider), provider, ("turn", 0, ACCEPTED), {"line": "{not json"},
                                             {"line": "[1, 2]"}, {"big": Child.MAX_LINE + 100}, ("turn", ACCEPTED, None))
                await self.turn(agent_id)
                await self.finished(agent_id)
                self.assertTrue(self.q("SELECT 1 FROM messages WHERE sender_agent_id=? AND kind='chat'", agent_id))

    async def test_a_different_cli_version_is_refused_with_a_warning(self):
        other = {"claude": "2.1.348", "codex": "0.178.0", "antigravity": 2}
        for provider in PROVIDERS:
            with self.subTest(provider=provider):
                with self.assertLogs("agent_room", "WARNING") as logged:
                    with self.assertRaisesRegex(HubError, "mismatch in version"):
                        await self.launch(self.name(provider), provider, version=other[provider], protocol=other[provider])
                self.assertTrue(any(str(other[provider]) in line for line in logged.output), logged.output)

    # ---- AC-7 ----------------------------------------------------------------------------

    async def test_only_allowlisted_fields_are_stored(self):
        for provider in PROVIDERS:
            with self.subTest(provider=provider):
                agent_id = await self.launch(self.name(provider), provider, "turn")
                await self.turn(agent_id)
                await self.finished(agent_id)
                chat = [r[0] for r in self.q("SELECT body FROM messages WHERE sender_agent_id=? AND kind='chat'", agent_id)]
                self.assertEqual(chat[:-1], ["Reading the grammar."] if provider == "claude" else [])  # said between its steps
                self.assertTrue(chat[-1].startswith("Parsed it. "), chat)
                self.assertEqual(chat[-1].count("[REDACTED]"), 3)
                for row in self.q("SELECT type, payload_json FROM events WHERE agent_id=?", agent_id):
                    payload = json.loads(row[1])
                    self.assertLessEqual(set(payload), {"type", "session_id", "state", "text", "summaries", "usage",
                                                        "detail", "action", "tool"}, payload)
                    self.assertNotIn("summaries", payload)  # no raw event of these fixtures holds a summary
                usage = [json.loads(r[0])["usage"] for r in self.q(
                    "SELECT payload_json FROM events WHERE agent_id=? AND type='raw'", agent_id)]
                self.assertTrue(all(isinstance(v, (int, float)) for u in usage for v in _leaves(u)), usage)
                if provider != "antigravity":  # ACP's usage_update has no field the §7 allowlist keeps
                    self.assertTrue(usage)
        reasoning = [json.loads(r[0]) for r in self.q("SELECT body FROM messages WHERE kind='reasoning'")]
        self.assertEqual(reasoning, [{"summary": "Read the grammar first."}] if "codex" in PROVIDERS else [])
        dump = "\n".join(self.hub.db.iterdump())
        for canary in CANARIES:
            self.assertNotIn(canary, dump)

    async def test_tool_events_are_classified_and_a_read_only_change_is_a_violation(self):
        expected = {"claude": [("file_read", "Read"), ("file_change", "Edit")],
                    "codex": [("command", "commandExecution"), ("file_change", "fileChange")],
                    "antigravity": [("command", "execute"), ("file_change", "edit")]}
        for provider in PROVIDERS:
            for mode in ("strict", "read-only"):
                with self.subTest(provider=provider, mode=mode):
                    agent_id = await self.launch(self.name(provider), provider, "tools", mode=mode)
                    await self.turn(agent_id)
                    if mode == "strict":
                        await self.finished(agent_id)
                    else:  # the violation fences the launch at once; the rest of the scenario never runs
                        await until(lambda: self.state(agent_id) == "refused" or bool(self.failures(agent_id)))
                        self.assertEqual(self.failures(agent_id), [])
                    tools = [json.loads(r[0]) for r in self.q(
                        "SELECT payload_json FROM events WHERE agent_id=? AND type='tool' ORDER BY id", agent_id)]
                    refs = [t.pop("ref") for t in tools if "ref" in t]  # Codex names each item it reports by digest
                    self.assertEqual(tools, [{"type": "tool", "action": a, "tool": t} for a, t in expected[provider]])
                    self.assertEqual(len(set(refs)), 2 if provider == "codex" else 0)
                    if mode == "read-only":
                        self.assertEqual(self.hub.agent(agent_id)["state_reason"],
                                         "unsupervised action: a file was changed in read-only mode")
        dump = "\n".join(self.hub.db.iterdump())
        for canary in CANARIES:
            self.assertNotIn(canary, dump)


class ToolEvents(unittest.TestCase):
    """AC-7: a `tool` event keeps its action type, the tool's name and the digest naming its item, nothing else; a
    violation keeps that digest too (§7)."""

    def test_only_the_action_and_a_plain_name_are_kept(self):
        from agent_room.sanitize import persistable
        for event, kept in (
                ({"type": "tool", "action": "command", "tool": "Bash", "input": {"command": "cat ~/.ssh/id_rsa"}},
                 {"type": "tool", "action": "command", "tool": "Bash"}),
                ({"type": "tool", "action": "other", "tool": "Task"}, {"type": "tool", "action": "other", "tool": "Task"}),
                ({"type": "tool", "action": "network", "tool": "mcp__x__sk-ant-api03-CANARYcanaryCANARYcanary0123"},
                 {"type": "tool", "action": "network"}),
                ({"type": "tool", "action": "file_read", "tool": "two words"}, {"type": "tool", "action": "file_read"}),
                ({"type": "tool", "action": "rm -rf /", "tool": "mcp__room__send_message"}, None),  # unclassified
                ({"type": "tool", "action": ["command"], "tool": "Bash"}, None),
                ({"type": "tool", "tool": 7, "output": "CANARY"}, None),
                ({"type": "tool", "action": "file_change", "tool": "fileChange", "ref": "0f" * 32},  # a SHA-256 is kept
                 {"type": "tool", "action": "file_change", "tool": "fileChange", "ref": "0f" * 32}),
                *(({"type": "tool", "action": "file_change", "ref": ref}, {"type": "tool", "action": "file_change"})
                  for ref in ("fc_9", "0F" * 32, "0f" * 31, "0f" * 33, None, 7, ["0f" * 32])),  # anything else is not
                ({"type": "tool", "ref": "0f" * 32}, None),
                ({"type": "violation", "detail": "d", "ref": "0f" * 32},  # a violation names its item the same way
                 {"type": "violation", "detail": "d", "ref": "0f" * 32}),
                ({"type": "violation", "detail": "d", "ref": "fc_9"}, {"type": "violation", "detail": "d"}),
                ({"type": "exit", "detail": "d", "ref": "0f" * 32}, {"type": "exit", "detail": "d"})):  # an exit does not
            self.assertEqual(persistable(event), kept)


class AcpKinds(HubCase):
    """The ACP tool kinds added to the broker's action table (§9: adding a tool needs a test)."""

    async def test_each_kind_is_classified_and_needs_its_field(self):
        from agent_room.hub import _identify
        table = {"execute": ("command", {"command": "pytest -q"}, '{"command": "pytest -q"}'),
                 "edit": ("file_change", {"path": "/w/a.py"}, "/w/a.py"),
                 "delete": ("file_change", {"path": "/w/a.py"}, "/w/a.py"),
                 "move": ("file_change", {"path": "/w/b.py"}, "/w/b.py"),
                 "read": ("file_read", {"path": "/w/a.py"}, "/w/a.py"),
                 "search": ("file_read", {"query": "TODO"}, '{"query": "TODO"}'),
                 "fetch": ("network", {"url": "https://example.com"}, "https://example.com")}
        for kind, (action, tool_input, subject) in table.items():
            self.assertEqual(_identify(kind, tool_input)[:2], (action, subject), kind)
            if kind != "search":  # every other kind is denied without the field that identifies it
                self.assertIsNotNone(_identify(kind, {})[3], kind)
        for unknown in ("think", "other", "switch_mode"):
            self.assertEqual(_identify(unknown, {"x": 1})[3], "the request could not be classified")
        reviewer = await self.agent("rev", provider="claude", mode="read-only")
        for kind in ("edit", "delete", "move"):  # a file change by a read-only agent is a hard deny
            allowed, reason = await self.answer(reviewer, kind, {"path": self.dir + "/a.py"})
            self.assertFalse(allowed, kind)


def _leaves(value):
    if isinstance(value, dict):
        for v in value.values():
            yield from _leaves(v)
    else:
        yield value


if __name__ == "__main__":
    unittest.main()
