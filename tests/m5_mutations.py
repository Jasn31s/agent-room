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
CLOSED = 'closed = self.run.parents[1], self.config_dir or self.run / "config"'
MOVES = '(c.get("path"), *filter(None, [kind.get("move_path")]))'
MARKS = "(real, *real.parents)"
GIT = 'str(_git_dirs(project)[1] if repository else Path(cwd) / ".git")'
WORKSPACE = 'if mode == "workspace":\n        s["sandbox"]'
SANDBOX = '"sandbox": json.dumps(thread.get("sandbox"), sort_keys=True)}'
STATE = 'message.get("state") in ("queued", "started")'
NO_TURN = 'if message.get("state") == "started":\n                begun.set()'

CASES = [
    # A: what happens without the human's yes
    ("A1a", "adapters.claude", SETTINGS, ""),
    ("A1b", "adapters.claude", SETTINGS, '"--setting-sources", "user,project",'),
    ("A1c", "adapters.claude", SETTINGS, '"--setting-sources", "user,local",'),
    ("A1d", "adapters.claude", SETTINGS, '"--setting-sources", "local",'),  # nor the user's own
    ("A2a", "adapters.codex", '"app-server", "-c", untrusted(self.cwd)]', '"app-server"]'),
    ("A2b", "adapters.codex", MARKS, "(real,)"),
    ("A2c", "adapters.codex", MARKS, "real.parents"),
    ("A2d", "adapters.codex", "Path(cwd).resolve()", "Path(cwd)"),
    ("A2e", "adapters.codex", '"-c", untrusted(self.cwd)]', """"-c", f'projects.{json.dumps(self.cwd)}.trust_level="untrusted"']"""),  # with dots
    ("A2f", "adapters.codex", ", ensure_ascii=False", ""),
    ("A3a", "adapters.codex", MOVES, '(c.get("path"),)'),
    ("A3b", "adapters.codex", MOVES, '(kind.get("move_path") or c.get("path"),)'),
    ("A3c", "adapters.codex", '"change": kind.get("type"), ', ""),
    ("A3d", "adapters.codex", ', "diff": c.get("diff")}', "}"),
    ("A3e", "adapters.codex", "for c in changes:\n", "for c in changes[:1]:\n"),
    ("A4a", "adapters.claude", '"ask": ["WebFetch"]', '"ask": []'),
    ("A4b", "adapters.codex", '"web_search": "cached",', ""),
    ("A5a", "adapters.claude", '"--tools", tools(mode), ', ""),
    ("A5b", "adapters.claude", '"Skill", "ToolSearch")', '"Skill", "ToolSearch", "SendMessage")'),
    ("A5c", "adapters.claude", ' if mode != "read-only" or t not in EDIT_TOOLS', ""),
    ("A5d", "adapters.claude", '"WebSearch", "Task"', '"Task"'),
    ("A5e", "adapters.claude", '"crossSessionInbound": "refuse",', ""),
    ("A5f", "adapters.claude", ', "Agent(isolation:*)"]', "]"),
    ("A6a", "adapters.claude", ', "filesystem": {"denyWrite": [git]}', ""),
    ("A6b", "adapters", GIT, 'str(_git_dirs(project)[1] if repository else "/nowhere")'),
    ("A6c", "adapters", GIT, 'str(_git_dirs(project)[0] if repository else Path(cwd) / ".git")'),
    ("A6d", "adapters", GIT, 'str(Path(cwd) / ".git")'),
    ("A7a", "adapters.claude", CLOSED, "closed = self.run.parents[1],"),
    ("A7b", "adapters.claude", CLOSED, 'closed = self.config_dir or self.run / "config",'),
    ("A7c", "adapters.claude", CLOSED, "closed = self.run.parents[1], self.config_dir"),
    ("A7d", "adapters.claude", 'f"Edit(/{folder}/**)"', 'f"Edit({folder}/**)"'),  # one slash
    ("A8a", "adapters.claude", '"client_composed": True}', "}"),
    ("A8b", "adapters.claude", '"client_composed": True}', '"client_composed": steer}'),
    ("A8c", "adapters.claude", '"client_composed": True}', '"client_composed": not steer}'),
    ("A9", "adapters.codex", '"apps": False, ', ""),
    ("A10a", "adapters.claude", '"sandbox": {"autoAllowBashIfSandboxed": False},', ""),
    ("A10b", "adapters.claude", WORKSPACE, f'if mode == "strict":\n        del s["sandbox"]\n    {WORKSPACE}'),
    ("A10c", "adapters.claude", WORKSPACE, f'if mode == "read-only":\n        del s["sandbox"]\n    {WORKSPACE}'),
    # B: every chat starts, and starts again
    ("B1a", "adapters.claude", '_dict(await self._ask_cli("initialize")).get("claude_code_version")', 'await self._ask_cli("initialize") and VERSION'),
    ("B1b", "adapters.claude", '"permissionMode": now,', '"permissionMode": now and REPORTED[PERMISSION_MODE[mode]],'),
    ("B1c", "adapters.claude", 'gate = "failed" if', 'gate = "connected" if'),
    ("B1d", "adapters.claude", "START_TIMEOUT = 60.0", "START_TIMEOUT = 30.0"),
    ("B1e", "adapters.claude", "asyncio.timeout(self.START_TIMEOUT)", "asyncio.timeout(None)"),
    ("B1f", "adapters.claude", 'if message.get("permissionMode") != REPORTED[PERMISSION_MODE[self.mode]]:', "if False:"),
    ("B2a", "adapters.codex", SANDBOX, """"sandbox": json.dumps({k: v for k, v in thread["sandbox"].items() if k in REPORTED[SANDBOX[mode]]}
                                      if isinstance(thread.get("sandbox"), dict) else thread.get("sandbox"), sort_keys=True)}"""),
    ("B2b", "adapters.codex", SANDBOX, """"sandbox": json.dumps(REPORTED[SANDBOX[mode]] if isinstance(thread.get("sandbox"), dict)
                                      and thread["sandbox"]["type"] == REPORTED[SANDBOX[mode]]["type"] else None, sort_keys=True)}"""),
    ("B2c", "adapters.codex", SANDBOX, """"sandbox": json.dumps(REPORTED[SANDBOX[mode]] if thread.get("sandbox") == SANDBOX[mode]
                                      else thread.get("sandbox"), sort_keys=True)}"""),
    ("B2d", "adapters.codex", '"network_access": False, ', ""),
    ("B2e", "adapters.codex", '"writable_roots": [],', ""),
    ("B2f", "adapters.codex", '"exclude_tmpdir_env_var": False, ', ""),
    ("B2g", "adapters.codex", ', "exclude_slash_tmp": False}', "}"),
    ("B3a", "adapters.claude", 'VERSION = "2.1.358"', 'VERSION = "2.1.359"'),
    ("B3b", "adapters.codex", 'VERSION = "0.180.0"', 'VERSION = "0.180.1"'),
    ("B3c", "adapters.claude", 'return {"version": version,', 'return {"version": version and VERSION,'),
    ("B3d", "adapters.codex", '"version": version and version[1],', '"version": version and VERSION,'),
    ("B4a", "adapters.claude", "        version = now = gate = None\n",
     '        await emit({"type": "session", "session_id": session})\n        version = now = gate = None\n'),
    ("B4b", "adapters.codex", '        agent = hello.get("userAgent")\n',
     '        await emit({"type": "session", "session_id": self.thread_id})\n        agent = hello.get("userAgent")\n'),
    ("B4c", "adapters.claude", 'await self.emit({"type": "session", "session_id": message["session_id"]})', "pass"),
    ("B4d", "adapters.codex", 'await self.emit({"type": "session", "session_id": self.thread_id})', "pass"),
    ("B4e", "adapters.claude", 'await self.emit({"type": "session", "session_id": None})', "pass"),
    ("B4f", "adapters.codex", 'await emit({"type": "session", "session_id": None})', "pass"),
    ("B4g", "adapters.claude", 'await self.emit({"type": "exit", "detail": GONE})', "pass"),
    ("B4h", "adapters.codex", 'await emit({"type": "exit", "detail": GONE})', "pass"),
    ("B4i", "sanitize", "if session_id is None:", "if False:"),
    ("B5", "adapters.codex", '"excludeTurns": True, ', ""),
    # C: a chat that runs keeps running, and ends when it should
    ("C1a", "adapters.claude", STATE, 'message.get("state") == "started"'),
    ("C1b", "adapters.claude", NO_TURN, f"if {STATE}:\n                begun.set()"),
    ("C1c", "adapters.claude", NO_TURN, "if False:\n                begun.set()"),
    ("C1d", "adapters.claude", "await begun.wait()", "await asyncio.wait_for(begun.wait(), self.ACK_TIMEOUT)"),
    ("C1e", "adapters.claude", "await self.noted.wait()", "pass"),
    ("C1f", "adapters.claude", "await asyncio.wait_for(queued.wait(), self.ACK_TIMEOUT)", "await queued.wait()"),
    ("C1g", "adapters.claude", 'elif kind == "user" and message.get("uuid") in self.sent:', "elif False:"),
    ("C2a", "adapters.claude", '"gate": {"timeout": 7 * 24 * 3600 * 1000}', '"gate": {}'),
    ("C2b", "adapters.claude", "7 * 24 * 3600 * 1000", "7 * 24 * 3600"),
    ("C2c", "server", 'return answer if len(answer) <= 50_000 else json.dumps({"behavior": "allow"})', "return answer"),
    ("C3", "adapters.codex", '"default_tools_approval_mode": "approve"', '"default_tools_approval_mode": "auto"'),
    ("C4a", "adapters.codex", '"startedAtMs", ', ""),
    ("C4b", "adapters.codex", '"proposedExecpolicyAmendment", ', ""),
    ("C4c", "adapters.codex", ', "availableDecisions")', ")"),
    ("C5a", "adapters.codex", 'if isinstance(error, dict) and isinstance(error.get("message"), str):', "if False:"),
    ("C5b", "adapters.codex", 'if kind == "agentMessage" and item.get("delivery") == "async":', "if False:"),
    ("C5c", "adapters.codex", "filter(None, [self.reply, ", "filter(None, ["),
    ("C6a", "server", " (mcp__room__send_message)", ""),
    ("C6b", "server", "a CLAUDE.md or ", ""),
    ("C6c", "server", " or an AGENTS.md", ""),
    ("C6d", "adapters.claude", '"room": {"alwaysLoad": True}', '"room": {}'),
    ("C7a", "adapters.claude", '"env": {"CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1"}', '"env": {}'),
    ("C7b", "adapters.codex", ', "goals": False', ""),
    ("C7c", "adapters.claude", 'await self.emit({"type": "state", "state": "running"})', "pass"),
    ("C8a", "adapters.codex", 'await asyncio.wait_for(self.rpc.call("thread/backgroundTerminals/clean", {"threadId": self.thread_id}),\n'
     "                               self.ACK_TIMEOUT)", "pass"),
    ("C8b", "adapters.codex", '"capabilities": {"experimentalApi": True}', '"capabilities": {}'),
    ("C8c", "adapters.codex", '"agents": {"enabled": False},', ""),
    ("C9a", "adapters.claude", 'await self._refuse(message.get("request_id"), _dict(message.get("request")))', "pass"),
    ("C9b", "adapters.claude", "await self.ask(f\"host.{tool or request.get('subtype')}\", _dict(request.get(\"input\")) if tool else request)", "pass"),
    ("C9c", "adapters.claude", '"response": {"request_id": request_id, **no}}', '"request_id": request_id, "response": no}'),
    ("C9d", "adapters.claude", '"behavior": "deny", "message": NOT_HERE', '"behavior": "allow"'),
    ("C9e", "adapters.claude", 'if request.get("subtype") == "can_use_tool" else None', 'or "a question"'),  # one kind of no for both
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
