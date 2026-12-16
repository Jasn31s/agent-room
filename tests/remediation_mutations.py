"""Undo one remediation at a time and show which suite notices.

    uv run --locked python -m tests.remediation_mutations            # every case
    uv run --locked python -m tests.remediation_mutations H01a M02   # some cases
    MUTATION_JOBS=4 uv run --locked python -m tests.remediation_mutations   # several cases at a time

Same method as tests/audit_mutations.py: a subprocess replaces one source fragment in memory (no
file is rewritten) and runs one suite. Every case is run against each of the five suites. A suite
that hangs under a mutation counts as having noticed it and is reported as "hung". The run fails if
a fragment no longer matches exactly once, or if no suite notices a case. Run it one case at a time
for a result to rely on: under load a timing-sensitive test can fail for no other reason.
"""
import importlib
import os
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SUITE_TIMEOUT = 60  # seconds; unmutated, the slowest suite takes about nine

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
    ("XCMD", "hub", """return json.dumps({k: v for k, v in clean.items()
                           if k not in COMMAND_LABELS and not (k in COMMAND_FLAGS and v is False)}, sort_keys=True)""",
     "return json.dumps({field: clean[field]}, sort_keys=True)"),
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
    ("H07b", "hub", "running = self._unconfirmed(provider)", "running = []"),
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
    # ===== second remediation (M1_REMEDIATION_2.md) =====
    # --- transaction integrity: grant after commit, revoke before write
    ("R01a", "hub", """            yield
            self.db.execute("COMMIT")
        except BaseException:
            try:
                if self.db.in_transaction:  # SQLite has already rolled back after some errors
                    self.db.execute("ROLLBACK")
            finally:
                if self.db.in_transaction:
                    self._quarantine()
            raise""", """            yield
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        self.db.execute("COMMIT")"""),
    ("R01b", "hub", "                if self.db.in_transaction:\n                    self._quarantine()",
     "                if False:\n                    self._quarantine()"),
    ("R01c", "hub", "with self._tx():  # an attached agent and its first token", "if True:  # an attached agent and its first token"),
    ("R01d", "hub", "with self._tx():  # the event and what it changes", "if True:  # the event and what it changes"),
    ("R01e", "hub", "with self._tx():  # the credit and the turn it pays for", "if True:  # the credit and the turn it pays for"),
    ("R01f", "hub", "with self._tx():  # what is handed over", "if True:  # what is handed over"),
    ("R17a", "hub", "if not self._record(rid, allowed, reason, by) and allowed:",
     "if self._record(rid, allowed, reason, by) and False:"),
    ("R17b", "hub", "if cursor.rowcount != rows:", "if False:"),
    ("R02a", "hub", 'log.error("storage: could not record %s (%s)", what, type(e).__name__)',
     'log.error("storage: could not record %s (%s)", what, type(e).__name__); raise'),
    ("R02b", "hub", "            self._settle_unrecorded()\n            a = self.agent(agent_id)", "            a = self.agent(agent_id)"),
    ("R02c", "hub", 'self._end(current, "stopped", f"storage failure ({type(e).__name__})")', "pass"),
    ("R02d", "hub", "if allowed and launch.halted:", "if False:"),
    ("R02e", "hub", "if fut and fut.done() and not fut.cancelled() and fut.result()[0] and not granted:", "if False:"),
    ("R02f", "hub", "        if h in self._revoked:\n            return None", "        if False:\n            return None"),
    ("R02g", "sanitize", '"[\\ud800-\\udfff]+",', '"(?!)",'),
    ("R14a", "hub", """        try:  # one cleanup scope from registration on: whatever fails in it ends the launch through _end()
            self._set_state(agent_id, "starting", exit_confirmed=0)  # the account is reserved before a process exists
""", """        self._set_state(agent_id, "starting", exit_confirmed=0)
        try:
"""),
    ("R14b", "hub", "if asyncio.current_task().cancelling():  # our caller was cancelled and the adapter swallowed it",
     "if False:  # our caller was cancelled and the adapter swallowed it"),
    # --- lifecycle ownership and the durable reservation
    ("R03a", "hub", "if self.launches:  # a stop failed", "if False:  # a stop failed"),
    ("R03b", "hub", '"WHERE p.provider=? AND NOT a.exit_confirmed ORDER BY a.name"',
     """"WHERE p.provider=? AND a.state IN ('starting','idle','running','stopping') ORDER BY a.name\""""),
    ("R03c", "hub", 'unconfirmed = agent_id in self.launches or not a["exit_confirmed"]', "unconfirmed = agent_id in self.launches"),
    ("R03d", "hub", 'self._set_state(agent_id, "starting", exit_confirmed=0)', 'self._set_state(agent_id, "starting")'),
    ("R03e", "hub", "if not isinstance(e, (Exception, asyncio.CancelledError)) or asyncio.current_task().cancelling():",
     "if not isinstance(e, Exception):"),
    ("R03f", "hub", 'for path, flags in ((home, os.O_RDONLY), (home / "hub.lock", os.O_RDWR)):',
     'for path, flags in ((home / "hub.lock", os.O_RDWR),):'),
    ("R03g", "hub", "await asyncio.wait(owned, timeout=STOP_TIMEOUT)", "await asyncio.gather(*owned, return_exceptions=True)"),
    ("R03h", "hub", "await asyncio.wait(set(self._bg), timeout=2 * STOP_TIMEOUT)", "await asyncio.gather(*self._bg, return_exceptions=True)"),
    ("R16a", "hub", "owned = [t for t in (launch.starter, launch.delivery) if t]", "owned = [t for t in (launch.starter,) if t]"),
    ("R16b", "hub", "del self._delivering[launch]  # at once", "pass  # at once"),
    ("R16c", "hub", 'self._end(launch, "stopped", f"storage failure ({type(e).__name__})")', "pass"),
    ("R16d", "hub", "if asking not in (None, launch):", "if False:"),
    ("M01c", "server", "        async def deny():  # again and again: a request that was in flight may only now begin to wait\n            while True:",
     "        async def deny():  # again and again: a request that was in flight may only now begin to wait\n            for _ in range(1):"),
    # --- one policy, one classification, one identity
    ("R08a", "hub", "if k not in COMMAND_LABELS and not (k in COMMAND_FLAGS and v is False)}, sort_keys=True)",
     "if k not in COMMAND_LABELS and v is not False and v is not None}, sort_keys=True)"),
    ("R08b", "hub", """return json.dumps({k: v for k, v in clean.items()
                           if k not in COMMAND_LABELS and not (k in COMMAND_FLAGS and v is False)}, sort_keys=True)""",
     """extras = {k: v for k, v in clean.items() if k != field and k not in COMMAND_LABELS and v is not False and v is not None}
        return json.dumps({field: clean[field], **extras}, sort_keys=True) if extras else clean[field]"""),
    ("R09", "hub", 'if tool.startswith("mcp__") and not MCP_TOOL.fullmatch(tool):', "if False:"),
    ("R10a", "hub", "isinstance(k, str) and k.strip() and type(v)", "isinstance(k, str) and type(v)"),
    ("R10b", "hub", "and (type(v) is not str or v.strip()) for k, v", 'and v != "" for k, v'),
    ("R13a", "hub", "if sender_id is not None:  # an agent's message is a room tool call",
     "if False:  # an agent's message is a room tool call"),
    ("R13b", "hub", "if ruled and ruled[0] is True:", "if True:"),
    ("R13c", "hub", 'a = self._permit(self.agent(agent_id), "read_messages", {"include_reasoning": include_reasoning})',
     "a = self.agent(agent_id)"),
    ("R13d", "hub", "tool_input = _room_call(tool, tool_input)", "pass"),
    ("R13f", "hub", 'if scope != "global" and (type(scope_id) is not int or not self.db.execute(',
     'if False and (type(scope_id) is not int or not self.db.execute('),
    ("R13e", "server", 'auth = sent[0].decode("latin-1") if len(sent) == 1 else ""', 'auth = sent[-1].decode("latin-1") if sent else ""'),
    ("H02f", "hub", '_SLASHES = re.compile(r"/(?:\\.?/)+")', '_SLASHES = re.compile(r"(?!)")'),
    ("H02g", "hub", 'spellings.append("~" + pwd.getpwuid(os.getuid()).pw_name)', "pass"),
    ("H02h", "hub", "homes = {home, os.path.realpath(home)}", "homes = {home}"),
    ("H02i", "hub", 'r")(?![\\w-])")', 'r")")'),
    # --- the storage boundary
    ("R04a", "sanitize", "if _counter(k)}", "if isinstance(k, str)}"),
    ("R04b", "hub", "(state, _reason(reason), exit_confirmed, agent_id)", "(state, reason, exit_confirmed, agent_id)"),
    ("R04c", "hub", "        reason = _reason(reason)\n        fut = self.pending.pop(rid, None)", "        fut = self.pending.pop(rid, None)"),
    ("R04d", "hub", "return isinstance(text, str) and scrub(text) == text", "return isinstance(text, str)"),
    ("R05a", "sanitize", "elif label in _ENVELOPES:", "else:"),
    ("R05b", "sanitize", "in _RAW_REASONING_UPDATES:\n        return\n", "in _RAW_REASONING_UPDATES and False:\n        return\n"),
    ("R05c", "sanitize", "    if depth >= MAX_DEPTH:\n        return\n    if isinstance(o, list):",
     "    if False:\n        return\n    if isinstance(o, list):"),
    ("R05d", "sanitize", "except (_RawReasoning, RecursionError):", "except _RawReasoning:"),
    ("R06", "sanitize", "if isinstance(counts, dict):", "if True:"),
    ("R05e", "sanitize", 'if o.get("type") in (*_THOUGHT_BLOCKS, "redacted_thinking"):', "if False:"),
    ("R05f", "sanitize", "_harvest(part, summaries, usage, depth + 1)", "_harvest(part, summaries, usage, depth)"),
    ("R06b", "sanitize", "(type(o) is int and abs(o) < 2 ** 63)", "type(o) is int"),
    ("H10g", "sanitize", '_KEY_WORDS = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|[0-9]+")', '_KEY_WORDS = re.compile(r"[A-Za-z0-9]+")'),
    ("H10h", "sanitize", '_SECRET_IN_KEY.search("".join(words))', "any(_SECRET_IN_KEY.fullmatch(w) for w in words)"),
    ("H10i", "sanitize", "if isinstance(o, (list, tuple)):", "if isinstance(o, list):"),
    ("H09g", "sanitize", "(?:(?!-----(?:BEGIN|END) ).)*(?:-----END [A-Z ]*PRIVATE KEY-----)?", ".*?-----END [A-Z ]*PRIVATE KEY-----"),
    ("H09h", "hub", 'if kind == "reasoning":  # JSON whose values', 'if False:  # JSON whose values'),
    ("H09i", "hub", "or not (_plain(name) and _plain(config_dir) and _plain(binary_path))):  # judged",
     "or not (_plain(name) and _plain(binary_path))):  # judged"),
    ("R08d", "hub", 'given = json.loads(subject) if kind and subject.lstrip().startswith("{") else None',
     'given = json.loads(subject) if kind and kind[1] and subject.lstrip().startswith("{") else None'),
    ("R11", "hub", "return os.path.abspath(os.path.join(home, os.path.expanduser(path)))", "return path"),
    ("R12", "hub", 'if self._db is None:\n            raise HubError("the hub is closed")',
     'if False:\n            raise HubError("the hub is closed")'),
    ("R15", "hub", '"scrub": (1, lambda text: text if text is None else scrub(str(text)))', '"scrub": (1, lambda text: text)'),
    ("R08c", "hub", "return _rule_subject(tool, given) if isinstance(given, dict) else None", "return None"),
    # --- one account for the budget
    ("R07a", "hub", '"UPDATE rooms SET auto_turns_left=MIN(auto_turns_left+1, auto_turn_budget), paused=0 "',
     '"UPDATE rooms SET auto_turns_left=MIN(auto_turns_left+1, auto_turn_budget) "'),
    ("R07b", "hub", "for agent_id in sorted(self._held.pop(room_id, ())):", "for agent_id in ():"),
    ("R07c", "hub", "for agent_id in sorted(self._held.pop(room_id, ())):", "for agent_id in self._members(room_id):"),
]
SUITES = {"original": None, "audit": "tests.audit_m1", "remediation": "tests.remediation_m1",
          "reverification": "tests.reverification_m1", "remediation2": "tests.remediation2_m1"}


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
    with ThreadPoolExecutor(int(os.environ.get("MUTATION_JOBS", "1"))) as pool:
        for label, (where, seen) in zip(labels, pool.map(run_case, labels)):
            noticed = any(not outcome.startswith(("0/", "ERROR")) for outcome in seen.values())
            failed_to_run = any(outcome.startswith("ERROR") for outcome in seen.values())
            survived += not noticed and not failed_to_run
            broken += failed_to_run
            verdict = "ERROR" if failed_to_run else "detected" if noticed else "SURVIVED"
            print(f"{label:5} {where:15} {verdict:9} " + "  ".join(f"{s} {o}" for s, o in seen.items()), flush=True)
    print(f"{len(labels)} cases: {len(labels) - survived - broken} detected, {survived} survived, {broken} could not run")
    sys.exit(1 if survived or broken else 0)
