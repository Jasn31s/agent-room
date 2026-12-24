"""What the three simulated CLIs share: replay a scenario of JSON lines and assert what they receive.

A launch's scenario is $HOME/scenario.jsonl (HOME is the launch's scratch directory, which the
adapter sets). After every step the fake rewrites $HOME/report.json with its pid, argv, initial
environment, the number of steps done, the signals it got and every failed assertion. A failed
assertion ends the process with status 3. Once the scenario is done the fake waits for stdin to
close, and any further line is a failure: an adapter can send nothing the scenario does not expect.

Steps, one JSON object per line:
  {"provenance": {...}}                  where the shapes come from; skipped
  {"argv": [pattern, ...]}               the arguments after the script
  {"recv": pattern}                      the next line read must match
  {"send": value}                        write one line. "$<key>" is that key of the last line received;
                                         "$session" is the argument after --session-id or --resume;
                                         "$id:<method>" the id of the last request of that method
  {"line": text} / {"big": n}            write text as it is, or a line of n bytes (malformed lines)
  {"mcp": [server, tool, args], "expect": pattern}   call a tool on an MCP server the CLI was given
  {"sh": command}                        what the agent does itself, in the folder the CLI was started in
  {"sleep": seconds} {"exit": code} {"ignore": "SIGTERM"} {"wait": "eof"}
Patterns: "*" is any value; {"$re": regex} a text it matches whole; {"$json": pattern} a text whose JSON
matches; a mapping must have exactly the pattern's keys; a list its length; anything else is equal in
value and type.
"""
import asyncio
import json
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HOME = Path(os.environ.get("HOME", "."))


class Fake:
    def __init__(self, forbidden, servers, prepare=None):
        """`forbidden(value)` names a forbidden value in argv or a received line, or None.
        `servers(fake, message)` updates `fake.servers` ({name: (url, token)}) from what the CLI was given.
        `prepare(fake)` runs once argv has been checked."""
        self.forbidden, self.find_servers, self.prepare = forbidden, servers, prepare
        self.argv = sys.argv[1:]
        self.servers, self.last, self.ids = {}, {}, {}
        environ = Path("/proc/self/environ")
        env = dict(os.environ) if not environ.exists() else dict(
            item.split("=", 1) for item in environ.read_bytes().decode().split("\0") if "=" in item)
        self.report = {"pid": os.getpid(), "argv": self.argv, "env": env, "done": 0, "failures": [], "signals": []}
        signal.signal(signal.SIGINT, self._interrupted)

    def _interrupted(self, sig, frame):  # what a CLI in -p mode does on SIGINT: stop the turn and exit
        self.report["signals"].append("SIGINT")
        self.save()
        os._exit(130)

    def save(self):
        tmp = HOME / "report.json.tmp"
        tmp.write_text(json.dumps(self.report))
        os.replace(tmp, HOME / "report.json")

    def fail(self, what):
        self.report["failures"].append(what)
        self.save()
        sys.exit(3)

    def check(self, value, where):
        bad = self.forbidden(value)
        if bad:
            self.fail(f"forbidden value in {where}: {bad}")

    def write(self, data: bytes):
        sys.stdout.buffer.write(data + b"\n")
        sys.stdout.buffer.flush()

    def fill(self, value):
        if isinstance(value, dict):
            return {k: self.fill(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self.fill(v) for v in value]
        if value == "$session":
            for flag in ("--session-id", "--resume"):
                if flag in self.argv[:-1]:
                    return self.argv[self.argv.index(flag) + 1]
        if isinstance(value, str) and value.startswith("$id:") and value[4:] in self.ids:
            return self.ids[value[4:]]
        if isinstance(value, str) and value.startswith("$") and value[1:] in self.last:
            return self.last[value[1:]]
        return value

    def receive(self):
        line = sys.stdin.buffer.readline()
        if not line:
            return None
        try:
            message = json.loads(line)
        except ValueError:
            self.fail(f"not JSON: {line[:200]!r}")
        self.check(message, "a line received")
        if isinstance(message, dict):
            self.find_servers(self, message)
        return message

    def mcp(self, server, tool, args):
        sys.path.insert(0, str(ROOT))  # the simulated CLI reaches the hub the way a real one would: MCP over HTTP
        from agent_room.fake import mcp_call
        if server not in self.servers:
            self.fail(f"no MCP server {server!r} was configured")
        url, token = self.servers[server]
        base, endpoint = url.rsplit("/mcp/", 1)
        try:
            return asyncio.run(mcp_call(base, token, tool, args, endpoint))
        except RuntimeError as e:
            return {"error": str(e)}

    def run(self):
        try:
            self._run()
        except Exception as e:  # a fake that breaks says so in its report
            self.fail(f"the fake crashed: {e!r}")

    def _run(self):
        self.check(self.argv, "argv")
        self.save()
        if self.prepare:
            self.prepare(self)
        steps = [json.loads(line) for line in (HOME / "scenario.jsonl").read_text().splitlines() if line.strip()]
        for step in steps:
            (kind, value), *rest = step.items()
            if kind == "argv":
                self.expect(value, self.argv, "argv")
            elif kind == "recv":
                message = self.receive()
                if message is None:
                    self.fail(f"stdin closed while expecting {json.dumps(value)[:300]}")
                self.expect(value, message, "a line received")
                self.last = message if isinstance(message, dict) else {}
                if isinstance(self.last.get("method"), str) and "id" in self.last:
                    self.ids[self.last["method"]] = self.last["id"]
            elif kind == "send":
                self.write(json.dumps(self.fill(value)).encode())
            elif kind == "line":
                self.write(value.encode())
            elif kind == "big":
                self.write(b'{"pad": "' + b"x" * value + b'"}')
            elif kind == "mcp":
                self.expect(rest[0][1] if rest else "*", self.mcp(*value), f"the answer of {value[1]}")
            elif kind == "sh":
                done = subprocess.run(["/bin/sh", "-c", value], capture_output=True, text=True)
                if done.returncode:
                    self.fail(f"sh {value!r}: status {done.returncode}, {done.stderr[-300:]}")
            elif kind == "sleep":
                time.sleep(value)
            elif kind == "exit":
                self.save()
                sys.exit(value)
            elif kind == "ignore":
                signal.signal(getattr(signal, value), signal.SIG_IGN)
            elif kind == "wait":
                while sys.stdin.buffer.readline():
                    pass
            self.report["done"] += 1
            self.save()
        message = self.receive()  # the scenario is done: nothing more may arrive
        if message is not None:
            self.fail(f"unexpected line after the scenario: {json.dumps(message)[:300]}")

    def expect(self, pattern, value, where):
        found = mismatches(pattern, value)
        if found:
            self.fail(f"{where}: " + "; ".join(found))


def mismatches(pattern, value, path="$"):
    if pattern == "*":
        return []
    if isinstance(pattern, dict) and set(pattern) == {"$re"}:
        return [] if isinstance(value, str) and re.fullmatch(pattern["$re"], value) else [f"{path}: {value!r:.200}"]
    if isinstance(pattern, dict) and set(pattern) == {"$json"}:
        try:
            return mismatches(pattern["$json"], json.loads(value), path + "<json>")
        except (TypeError, ValueError):
            return [f"{path}: not JSON: {value!r:.200}"]
    if isinstance(pattern, dict):
        if not isinstance(value, dict) or set(value) != set(pattern):
            return [f"{path}: keys {sorted(value) if isinstance(value, dict) else type(value).__name__}"
                    f" != {sorted(pattern)}"]
        return [m for k in pattern for m in mismatches(pattern[k], value[k], f"{path}.{k}")]
    if isinstance(pattern, list):
        if not isinstance(value, list) or len(value) != len(pattern):
            return [f"{path}: {json.dumps(value)[:300]} is not a list of {len(pattern)}"]
        return [m for i, (p, v) in enumerate(zip(pattern, value)) for m in mismatches(p, v, f"{path}[{i}]")]
    return [] if type(pattern) is type(value) and pattern == value else [f"{path}: {json.dumps(value)[:200]} != {json.dumps(pattern)[:200]}"]


def pairs(value):
    """Every (key, value) of every mapping in a JSON value, and (None, text) for every text."""
    if isinstance(value, dict):
        for k, v in value.items():
            yield k, v
            yield from pairs(v)
    elif isinstance(value, list):
        for v in value:
            yield from pairs(v)
    elif isinstance(value, str):
        yield None, value
