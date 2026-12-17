"""Simulated `claude -p` with stream-json both ways (ARCHITECTURE §3.1). Replays a scenario: see _scenario.py.

It reads the MCP servers from --mcp-config the way Claude Code does, expanding ${AGENT_ROOM_TOKEN}
from its environment, and fails if the file holds the token itself.
"""
import json
import os
import sys

from _scenario import Fake, pairs

FORBIDDEN_ARGS = ("--dangerously-skip-permissions", "--bare")


def forbidden(value):
    for _, v in pairs(value):
        if isinstance(v, str) and (v in FORBIDDEN_ARGS or "bypassPermissions" in v):
            return v
    return None


def servers_from_argv(fake):
    if "--mcp-config" not in fake.argv[:-1]:
        return
    text = open(fake.argv[fake.argv.index("--mcp-config") + 1]).read()
    token = os.environ.get("AGENT_ROOM_TOKEN", "")
    if not token or token in text or "${AGENT_ROOM_TOKEN}" not in text:
        fake.fail("the MCP config must name the token by placeholder only")
    for name, server in json.loads(text)["mcpServers"].items():
        fake.servers[name] = (server["url"], server["headers"]["Authorization"].replace("Bearer ", "", 1)
                              .replace("${AGENT_ROOM_TOKEN}", token))


Fake(forbidden, lambda fake, message: None, servers_from_argv).run()
sys.exit(0)
