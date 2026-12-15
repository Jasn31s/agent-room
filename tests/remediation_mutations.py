"""Undo one remediation at a time and show which suite notices.

    uv run --locked python -m tests.remediation_mutations            # every case
    uv run --locked python -m tests.remediation_mutations H01a M02   # some cases

Same method as tests/audit_mutations.py: a subprocess replaces one source fragment in memory (no
file is rewritten) and runs one suite. Every case is run against each of the three suites. A suite
that hangs under a mutation counts as having noticed it and is reported as "hung". The run fails if
a fragment no longer matches exactly once, or if no suite notices a case.
"""
import importlib
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SUITE_TIMEOUT = 30  # seconds; unmutated, the slowest suite takes about five

# label (the finding it belongs to), module, fragment, replacement
CASES = [
    # --- permission enforcement and approval integrity
    ("H01a", "hub", "if allowed and REDACTED not in subject:", "if allowed:"),
    ("H01b", "hub", 'if remember and not (allow and REDACTED in req["subject"]):', "if remember:"),
    ("H02a", "hub", "if self._touches_protected(tool_input):", "if False:"),
    ("H02b", "hub", 'return unicodedata.normalize("NFC", text).casefold()', "return text"),
    ("H02c", "hub", "if rule and not allowed:", 'if rule and not allowed and not tool.startswith("mcp__room__"):'),
    ("H02d", "hub", "Path(os.path.abspath(os.path.expanduser(home)))", "Path(os.path.expanduser(home))"),
    ("H02e", "hub", "config_dir = os.path.abspath(os.path.expanduser(config_dir))", "pass"),
    ("H03a", "hub", 'if action == "file_change" and a["permission_mode"] == "read-only":', "if False:"),
    ("H03b", "hub", "else ACTIONS.get(tool)", 'else ACTIONS.get(tool, ("tool", None))'),
    ("H03c", "hub", "elif kind[1] and not (isinstance(tool_input.get(kind[1]), str) and tool_input[kind[1]].strip()):",
     "elif False:"),
    ("H03d", "hub", "if not isinstance(allow, bool) or remember", "if remember"),
    ("H03e", "server", "if allowed is True:", "if allowed:"),
    ("H04a", "hub", "if fut.done():", "if False:"),
    ("H04b", "hub", "with self._tx():  # the decision and its rule", "if True:  # the decision and its rule"),
    ("H04c", "hub", "elif not self.closing:  # no row may stay pending", "elif False:  # no row may stay pending"),
    ("H05a", "hub", 'if a["kind"] == "spawned" and not (launch and launch.verified and not launch.halted):',
     "if False:"),
    ("H05b", "server", 'return hub.caller(auth[7:].strip() if auth.startswith("Bearer ") else None)',
     "return hub.agent_for_token(auth[7:].strip())"),
    ("H05c", "hub", "elif not current.verified:", "elif False:"),
    ("H05d", "hub", "if not (launch and launch.verified and not launch.halted):\n                problem",
     "if False:\n                problem"),
    ("XCMD", "hub", "        if extras:\n", "        if False:\n"),
    # --- credential protection and safe event persistence
    ("H09a", "hub", "scrub(note)[:NOTE_LIMIT]", "note[:NOTE_LIMIT]"),
    ("H09b", "hub", 'f"start failed ({type(e).__name__})"', 'f"start failed ({e})"'),
    ("H09c", "hub", "return TOKEN_PREFIX + secrets.token_urlsafe(32)", "return secrets.token_urlsafe(32)"),
    ("H09d", "hub", "safe_tool, safe_subject = scrub(tool)[:128], scrub(subject)", "safe_tool, safe_subject = tool, subject"),
    ("H09e", "hub", "super().__init__(scrub(str(message)))", "super().__init__(str(message))"),
    ("H09f", "hub", "(room_id, sender_id, sender_kind, kind, source, scrub(body))",
     "(room_id, sender_id, sender_kind, kind, source, body)"),
    ("H10a", "hub", "clean = persistable(event)", "clean = sanitize(event)"),
    ("H10b", "sanitize", "safe_key = key if scrub(key) == key else REDACTED", "safe_key = key"),
    ("H10c", "sanitize", r'r"(?i:\bBearer)\s+', r'r"\bBearer\s+'),
    ("H10d", "sanitize", "name = _snake(key)", "name = key"),
    ("H10e", "sanitize", 'drop.update(("signature", "thinking"))', 'drop.add("signature")'),
    ("H10f", "sanitize", '_THOUGHT_BLOCKS = ("thinking", "thinking_delta", "signature_delta")',
     '_THOUGHT_BLOCKS = {"thinking", "thinking_delta", "signature_delta"}'),
    # --- agent lifecycle, cancellation and account-lock concurrency
    ("H06a", "hub", "if not launch.halted:  # else a stop", "if False:  # else a stop"),
    ("H06b", "hub", "if launch.halted or self.launches.get(agent_id) is not launch:", "if False:"),
    ("H07a", "hub", "launch.ending = None  # the handle is kept", "self.launches.pop(launch.agent_id, None)  # the handle is kept"),
    ("H07b", "hub", 'running = sorted(a["name"] for a in map(self.agent, self.launches) if a["provider"] == provider)',
     "running = []"),
    ("H08a", "hub", "self.tokens.pop(launch.token_hash, None)", "pass"),
    ("H08b", "hub", "if self.adapters.get(launch.agent_id) is launch.adapter:", "if False:"),
    ("M01a", "hub", 'exits = [self._end(launch, "stopped", "hub shutting down") for launch in list(self.launches.values())]',
     "exits = []"),
    ("M01b", "server", 'self.hub.deny_pending("server shutting down")', "pass"),
    ("M02", "hub", "fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)", "pass"),
    ("T1", "hub", "if not checkable:", "if False:"),
    ("T2", "hub", "launch not in (None, current)", "False"),
    # --- database integrity, message delivery and budget enforcement
    ("M03", "hub", "with self._tx():  # the message, every delivery", "if True:  # the message, every delivery"),
    ("M04a", "hub", "await self._kick(*targets)", "await asyncio.gather(*(self._pump(t) for t in targets))"),
    ("M04b", "hub", 'if reservation == self._resets[a["room_id"]]:', "if False:"),
    ("M04c", "hub", 'if reservation == self._resets[a["room_id"]]:', "if reservation is not None:"),
    ("M04d", "hub", "if not launch.halted:  # a launch fenced mid-send", "if True:  # a launch fenced mid-send"),
    ("M05a", "hub", 'rows, _ = self._release(a["room_id"], self._queued(agent_id))', "rows = self._queued(agent_id)"),
    ("M05b", "hub", "targets = self._members(room_id)  # the reset also releases", "pass  # the reset also releases"),
    ("M06", "hub", "home.chmod(0o700)", "pass"),
    # --- remaining medium and low findings
    ("L01", "hub", 'if sender_id is not None and self.agent(sender_id)["room_id"] != room_id:', "if False:"),
    ("L02", "hub", "if size(PEER_REASONING_CHARS) <= PEER_REASONING_CHARS:", "if True:"),
    ("L03", "hub", "if type(auto_turn_budget) is not int or not 1 <= auto_turn_budget <= MAX_BUDGET:", "if False:"),
]
SUITES = {"original": None, "audit": "tests.audit_m1", "remediation": "tests.remediation_m1"}


def run_suite(label, suite):
    """In a subprocess: apply one mutation, run one suite, print where it was applied and what failed."""
    _, short, old, new = next(case for case in CASES if case[0] == label)
    module = importlib.import_module("agent_room." + short)
    path = Path(module.__file__)
    source = path.read_text()
    if source.count(old) != 1:
        raise ValueError(f"{label}: fragment matches {source.count(old)} times, expected exactly once")
    exec(compile(source.replace(old, new), str(path), "exec"), module.__dict__)
    loader, name = unittest.defaultTestLoader, SUITES[suite]
    tests = loader.loadTestsFromName(name) if name else loader.discover("tests", "test_*.py", ".")
    result = unittest.TestResult()
    tests.run(result)
    if result.testsRun == 0 or any("FailedTest" in case.id() for case, _ in result.errors):
        raise RuntimeError(f"the {suite} suite did not load")
    line = source[:source.index(old)].count("\n") + 1
    print(f"RESULT {short}.py:{line} {len(result.failures) + len(result.errors)}/{result.testsRun}", flush=True)


def run_case(label):
    """Returns (where, {suite: "failed/run" | "hung" | "ERROR ..."})."""
    where, seen = "?", {}
    for suite in SUITES:
        with tempfile.TemporaryDirectory() as home:
            try:
                done = subprocess.run([sys.executable, "-m", "tests.remediation_mutations", "--suite", label, suite],
                                      timeout=SUITE_TIMEOUT, env={**os.environ, "TMPDIR": home},
                                      capture_output=True, text=True)
            except subprocess.TimeoutExpired:
                seen[suite] = "hung"
                continue
        result = [line.split() for line in done.stdout.splitlines() if line.startswith("RESULT ")]
        if done.returncode or not result:
            seen[suite] = "ERROR " + (done.stderr.strip().splitlines() or ["no output"])[-1][:120]
        else:
            where, seen[suite] = result[-1][1], result[-1][2]
    return where, seen


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "--suite":
        run_suite(sys.argv[2], sys.argv[3])
        sys.exit(0)
    labels = sys.argv[1:] or [case[0] for case in CASES]
    survived = broken = 0
    for label in labels:
        where, seen = run_case(label)
        noticed = any(not outcome.startswith(("0/", "ERROR")) for outcome in seen.values())
        failed_to_run = any(outcome.startswith("ERROR") for outcome in seen.values())
        survived += not noticed and not failed_to_run
        broken += failed_to_run
        verdict = "ERROR" if failed_to_run else "detected" if noticed else "SURVIVED"
        print(f"{label:5} {where:15} {verdict:9} " + "  ".join(f"{s} {o}" for s, o in seen.items()), flush=True)
    print(f"{len(labels)} cases: {len(labels) - survived - broken} detected, {survived} survived, {broken} could not run")
    sys.exit(1 if survived or broken else 0)
