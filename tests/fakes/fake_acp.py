"""Simulated `agy acp`: the Agent Client Protocol, JSON-RPC 2.0 over stdio (ARCHITECTURE §3.3).

Replays a scenario: see _scenario.py. It takes the room MCP server from session/new or session/load.
"""
import sys

from _scenario import Fake, pairs


def forbidden(value):
    for k, v in pairs(value):
        if k == "modeId" and v == "auto":
            return "modeId=auto"
        if k == "clientCapabilities" and v != {}:
            return "client capabilities"
        if k is None and ("always-proceed" in v or v == "--dangerously-skip-permissions"):
            return v
    return None


def servers(fake, message):
    if message.get("method") in ("session/new", "session/load"):
        for server in message["params"].get("mcpServers", []):
            auth = next(h["value"] for h in server.get("headers", []) if h["name"] == "Authorization")
            fake.servers[server["name"]] = (server["url"], auth.replace("Bearer ", "", 1))


Fake(forbidden, servers).run()
sys.exit(0)
