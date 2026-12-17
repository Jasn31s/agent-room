"""Simulated `codex app-server`: JSON-RPC 2.0 over stdio, without "jsonrpc" on the wire (ARCHITECTURE §3.2).

Replays a scenario: see _scenario.py. It takes the room MCP server from thread/start or
thread/resume, and its token from the environment variable that names it.
"""
import os
import sys

from _scenario import Fake, pairs

FORBIDDEN = ("danger-full-access", "thread/shellCommand", "acceptForSession")


def forbidden(value):
    for k, v in pairs(value):
        if (k == "approvalPolicy" and v == "never") or (k is None and v in FORBIDDEN):
            return f"{k}={v}" if k else v
    return None


def servers(fake, message):
    if message.get("method") in ("thread/start", "thread/resume"):
        for name, server in (message["params"].get("config") or {}).get("mcp_servers", {}).items():
            fake.servers[name] = (server["url"], os.environ.get(server.get("bearer_token_env_var", ""), ""))


Fake(forbidden, servers).run()
sys.exit(0)
