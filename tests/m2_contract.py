"""M2 tier 1: each adapter against its simulated CLI (ARCHITECTURE §10.2, M2_PLAN.md AC-3 to AC-7).

    uv run --locked python -m unittest -v tests.m2_contract

The fakes replay hand-written fixtures and assert every line they receive; a scenario that receives
anything else fails, and the tests read its report.
"""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from agent_room.adapters import FAKES

from .m2_util import DIRS, FAKE, FIXTURES, scenario, substitutions, write_scenario

ACP_SCHEMA_SHA256 = "20733502ca057586f264ace225f4ce8145fbf2ad7eeef7634cdd09bc86223fd2"


class Fakes(unittest.TestCase):
    """Step 4: the fakes themselves. They assert what they receive, so a wrong line fails the scenario."""

    def drive(self, provider, lines, argv, mode="strict"):
        home = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: subprocess.run(["rm", "-rf", str(home)]))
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
                   "--permission-mode", "manual", "--settings", '{"showThinkingSummaries": true}',
                   "--append-system-prompt", "Agent Room connects you"]
    CODEX = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"clientInfo": {"name": "agent-room", "version": "0.1.0"}}},
             {"jsonrpc": "2.0", "method": "initialized"},
             {"jsonrpc": "2.0", "id": 2, "method": "thread/start", "params": {
                 "cwd": "/w", "approvalPolicy": "on-request", "approvalsReviewer": "user", "sandbox": "read-only",
                 "developerInstructions": "Agent Room connects you", "config": {"mcp_servers": {"room": {
                     "url": "http://127.0.0.1:9/mcp/room", "bearer_token_env_var": "AGENT_ROOM_TOKEN",
                     "default_tools_approval_mode": "auto"}}}}}]
    ACP = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": 1, "clientCapabilities": {}}},
           {"jsonrpc": "2.0", "id": 2, "method": "session/new", "params": {"cwd": "/w", "mcpServers": [{
               "type": "http", "name": "room", "url": "http://127.0.0.1:9/mcp/room",
               "headers": [{"name": "Authorization", "value": "Bearer aroom_" + "t" * 43}]}]}},
           {"jsonrpc": "2.0", "id": 3, "method": "session/set_mode", "params": {"sessionId": "sess_demo", "modeId": "default"}}]

    def test_each_fake_accepts_the_documented_handshake(self):
        for provider, lines, argv in (("claude", [], self.CLAUDE_ARGV), ("codex", self.CODEX, ["app-server"]),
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
            ("codex", [self.CODEX[0], self.CODEX[1], json.loads(json.dumps(self.CODEX[2]).replace('"on-request"', '"never"'))],
             ["app-server"], "forbidden"),
            ("codex", [*self.CODEX[:2], json.loads(json.dumps(self.CODEX[2]).replace('"read-only"', '"danger-full-access"'))],
             ["app-server"], "forbidden"),
            ("codex", [*self.CODEX[:2], {"jsonrpc": "2.0", "id": 2, "method": "thread/shellCommand", "params": {}}],
             ["app-server"], "forbidden"),
            ("codex", [*self.CODEX[:2], json.loads(json.dumps(self.CODEX[2]).replace('"user"', '"auto_review"'))],
             ["app-server"], "a line received"),
            ("codex", [*self.CODEX, {"jsonrpc": "2.0", "id": 3, "method": "turn/start", "params": {}}],
             ["app-server"], "unexpected line"),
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


if __name__ == "__main__":
    unittest.main()
