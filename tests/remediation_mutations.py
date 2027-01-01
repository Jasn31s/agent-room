"""Undo one remediation at a time and show which suite notices.

    uv run --locked python -m tests.remediation_mutations            # every case
    uv run --locked python -m tests.remediation_mutations H01a M02   # some cases
    MUTATION_JOBS=4 uv run --locked python -m tests.remediation_mutations   # several cases at a time

Same method as tests/audit_mutations.py: a subprocess replaces one source fragment in memory (no
file is rewritten) and runs one suite. A fragment of the schema is replaced in what the hub reads. An adapter
module is named by its path under agent_room, e.g. `adapters.codex`.
Every case is run against each of the thirteen suites. A suite that hangs under a mutation counts as
having noticed it and is reported as "hung". The run fails if a fragment no longer matches exactly
once, or if no suite notices a case. A test that cannot pass any more (tests/superseded.py) never
counts as noticing, and the run begins with a control: with nothing changed, no suite may fail. Run it one case at a time for a result to rely on: under load a
timing-sensitive test can fail for no other reason.
"""
import importlib
import os
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .superseded import SUPERSEDED

SUITE_TIMEOUT = 180  # seconds; unmutated, the slowest suite (m2_remediation) takes about 62 alone
SCHEMA = "schema.sql"

# label (the finding it belongs to), module, fragment, replacement
CASES = [
    # --- permission enforcement and approval integrity
    ("H01a", "hub", "if allowed and REDACTED not in subject:", "if allowed:"),
    ("H01b", "hub", "if remember and not (allow and REDACTED in subject):", "if remember:"),
    ("H02a", "hub", "if not walled and self._touches_protected(tool_input):", "if False:"),
    ("H02b", "hub", 'return unicodedata.normalize("NFC", text).casefold()', "return text"),
    ("H02c", "hub", "if rule and not allowed:", 'if rule and not allowed and not tool.startswith("mcp__room__"):'),
    ("H02d", "hub", "Path(os.path.abspath(os.path.expanduser(home)))", "Path(os.path.expanduser(home))"),
    ("H02e", "hub", "config_dir = os.path.abspath(config_dir)", "pass"),
    ("H03a", "hub", 'if action == "file_change" and a["permission_mode"] == "read-only":', "if False:"),
    ("H03b", "hub", "return ACTIONS.get(tool) or (", 'return ACTIONS.get(tool, None if tool.startswith("mcp__") else ("tool", None)) or ('),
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
    ("M01a", "hub", 'exits = [self._end(launch, "stopped", "Agent Room was closed") for launch in list(self.launches.values())]',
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
    ("M05a", "hub", 'rows, _ = self._release(agent_id, a["room_id"], wanted)', "rows = wanted"),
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
            if self.db.in_transaction:  # a commit that returned and committed nothing is a failed commit
                raise sqlite3.OperationalError("the commit did not end its transaction")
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
    ("R01c", "hub", "token and _hash(token))).lastrowid", "None)).lastrowid"),
    ("R01d", "hub", "with self._tx():  # the event and what it changes", "if True:  # the event and what it changes"),
    ("R01e", "hub", "with self._tx():  # the credit and the turn it pays for", "if True:  # the credit and the turn it pays for"),
    ("R01f", "hub", "with self._tx():  # what is handed over", "if True:  # what is handed over"),
    ("R17a", "hub", "if not recorded and allowed:", "if False:"),
    ("R02a", "hub", 'log.error("storage: could not record %s (%s)", what, type(e).__name__)',
     'log.error("storage: could not record %s (%s)", what, type(e).__name__); raise'),
    ("R02b", "hub", "            self._settle()\n            a = self.agent(agent_id)", "            a = self.agent(agent_id)"),
    ("R02c", "hub", 'self._end(current, "stopped", f"storage failure ({type(e).__name__})")', "pass"),
    ("R02d", "hub", 'if launch.halted:\n            return f"agent {launch.final}"', 'if False:\n            return f"agent {launch.final}"'),
    ("R02e", "hub", "if fut and fut.done() and not fut.cancelled() and fut.result()[0] and not granted:", "if False:"),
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
    ("R03e", "hub", "return isinstance(e, Exception) or (isinstance(e, asyncio.CancelledError) and not asyncio.current_task().cancelling())",
     "return isinstance(e, Exception)"),
    ("R03g", "hub", "await asyncio.wait(owned, timeout=STOP_TIMEOUT)", "await asyncio.gather(*owned, return_exceptions=True)"),
    ("R03h", "hub", "await asyncio.wait(set(self._bg), timeout=2 * STOP_TIMEOUT)", "await asyncio.gather(*self._bg, return_exceptions=True)"),
    ("R16a", "hub", "(launch.starter, launch.delivery, *launch.commands)", "(launch.starter, *launch.commands)"),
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
    ("R13f", "hub", 'if scope != "global" and (not _ref(scope_id) or not self.db.execute(',
     'if False and (not _ref(scope_id) or not self.db.execute('),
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
    ("H09h", "hub", 'if kind == "reasoning":  # JSON whose values', 'if False:  # JSON whose values'),
    ("H09i", "hub", "or not (_plain(name) and _plain(config_dir) and _plain(binary_path))):  # judged",
     "or not (_plain(name) and _plain(binary_path))):  # judged"),
    ("R12", "hub", 'if self._db is None:\n            raise HubError("the hub is closed")',
     'if False:\n            raise HubError("the hub is closed")'),
    # --- one account for the budget
    ("R07a", "hub", '"UPDATE rooms SET auto_turns_left=MIN(auto_turns_left+1, auto_turn_budget), paused=0 "',
     '"UPDATE rooms SET auto_turns_left=MIN(auto_turns_left+1, auto_turn_budget) "'),
    ("R07b", "hub", "for agent_id in sorted(self._held.pop(room_id, ())):", "for agent_id in ():"),
    ("R07c", "hub", "for agent_id in sorted(self._held.pop(room_id, ())):", "for agent_id in self._members(room_id):"),
    # --- second verification: delivery and budget
    ("V01a", "hub", '# a human message resets the loop guard\n                self._write(',
     '# a human message resets the loop guard\n                self.db.execute('),
    ("V01b", "hub", 'self._room(room_id)\n        self._write(', 'self._room(room_id)\n        self.db.execute('),
    # V01c (the debit without its row count) is gone: the debit is read back now (W03), which makes it equivalent.
    ("V01d", "hub", 'self._write("UPDATE rooms SET auto_turns_left=MIN(auto_turns_left+1, auto_turn_budget), paused=0 "',
     'self.db.execute("UPDATE rooms SET auto_turns_left=MIN(auto_turns_left+1, auto_turn_budget), paused=0 "'),
    ("V01e", "hub", 'self._write("UPDATE rooms SET paused=1 WHERE id=?", (room_id,))',
     'self.db.execute("UPDATE rooms SET paused=1 WHERE id=?", (room_id,))'),
    ("V02a", "hub", 'launch.agent_id, scrub(repr(e)))\n            self._end(launch, "stopped", f"storage failure ({type(e).__name__})")',
     'launch.agent_id, scrub(repr(e)))'),
    ("V02b", "hub", "except BaseException as e:  # by contract send() raises only when the CLI did not accept the turn",
     "except Exception as e:  # by contract send() raises only when the CLI did not accept the turn"),
    ("V03a", "hub", 'and news and not current.offering:', 'and not current.offering:'),
    ("V03b", "hub", 'and news and not current.offering:', 'and news:'),
    ("V04a", "hub", 'out["reasoning"] = reasoning if shown or not any(reasoning.values()) else {}', 'out["reasoning"] = reasoning'),
    ("V04b", "hub", "wanted = self._queued(agent_id) + ([REASONING] if any(reasoning.values()) else [])",
     "wanted, shown = self._queued(agent_id), True"),
    # --- second verification: references, the scrubber, what a migration may call
    ("V05a", "hub", "row = _ref(agent_id) and self.db.execute(", "row = self.db.execute("),
    ("V05b", "hub", "if type(agent_id) is not int:  # as in agent()", "if False:  # as in agent()"),
    ("V05c", "hub", "if not _ref(room_id) or not self.db.execute(", "if not self.db.execute("),
    ("V05d", "hub", "fut = self.pending.get(rid) if type(rid) is int else None", "fut = self.pending.get(rid)"),
    ("V05e", "hub", 'prof = isinstance(provider, str) and isinstance(profile_name, str) and self.db.execute(\n            "SELECT id',
     'prof = self.db.execute(\n            "SELECT id'),
    ("V05f", "hub", 'prof = isinstance(provider, str) and isinstance(profile_name, str) and self.db.execute(\n            "SELECT p.id',
     'prof = self.db.execute(\n            "SELECT p.id'),
    ("V05g", "hub", 'if config_dir.startswith("~"):', "if False:"),
    ("V06a", "sanitize", '_B = (r"(?:(?<![A-Za-z0-9])|', '_B = (r"(?:(?<![A-Za-z0-9]))" if True else r"(?:|'),
    ("V06d", "sanitize", '_B = (r"(?:(?<![A-Za-z0-9])|', '_B = (r"(?:\\b|'),
    ("V06c", "sanitize", '(m.groupdict().get("kept") or "") + REDACTED', "REDACTED"),
    # ===== third remediation (M1_REMEDIATION_3.md) =====
    # --- one schema, and refusal of every other database
    ("D01", "hub", "if orphaned or found not in (ours, (0, [])):", "if orphaned:"),
    ("D01b", "hub", "if orphaned or found not in (ours, (0, [])):", "if found not in (ours, (0, [])):"),
    ("D01c", "hub", "orphaned = beside and not size", "orphaned = wal.name in beside and not size"),
    ("D02", "hub", "{'mode=ro' if beside else 'immutable=1'}", "mode=ro"),
    ("D03", "hub", "{'mode=ro' if beside else 'immutable=1'}", "immutable=1"),
    ("D04", "hub", '"SELECT type, name, tbl_name, sql FROM sqlite_master ORDER BY type, name"', '"SELECT 1 WHERE 0"'),
    ("D07", "hub", "FROM sqlite_master ORDER BY type, name", "FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' ORDER BY type, name"),
    ("D07b", "hub", "FROM sqlite_master ORDER BY type, name", "FROM sqlite_master WHERE name NOT GLOB 'sqlite_*' ORDER BY type, name"),
    ("D11", "hub", "if found != ours:  # an empty file's switch", "if False:  # an empty file's switch"),
    ("D08", "hub", "found = None if size else (0, [])", "found = (0, [])"),
    ("D08b", "hub", "if size >= 512:  # less is no database", "if size:  # less is no database"),
    ("D09", "hub", "if path.is_symlink():", "if False:"),
    ("D12", "hub", "        home.chmod(0o700)\n\n\ndef _own", "        home.chmod(0o700)\n    os.close(os.open(home / DB_NAME, os.O_RDWR | os.O_CREAT, 0o600))\n\n\ndef _own"),
    ("D10", "hub", 'f"{path.as_uri()}?', 'f"file:{path}?'),
    ("D05", "hub", 'db.executescript(f"BEGIN;\\n{schema}\\nCOMMIT;")', "db.executescript(schema)"),
    ("D06", "hub", "        except sqlite3.DatabaseError:\n            pass  # not a database", "        except ZeroDivisionError:\n            pass  # not a database"),
    ("S01", SCHEMA, "  CHECK (typeof(auto_turn_budget) = 'integer' AND auto_turn_budget BETWEEN 1 AND 1000),\n", ""),
    ("S02", SCHEMA, "  CHECK (typeof(auto_turns_left) = 'integer' AND auto_turns_left BETWEEN 0 AND auto_turn_budget),\n", ""),
    ("S03", SCHEMA, "CHECK (paused IN (0, 1) AND NOT (paused = 1 AND auto_turns_left > 0))", "CHECK (paused IN (0, 1))"),
    ("S04", SCHEMA, "PRAGMA user_version = 5;", "PRAGMA user_version = 3;"),
    ("S05", SCHEMA, "exit_confirmed INTEGER NOT NULL DEFAULT 1 CHECK", "exit_confirmed INTEGER NOT NULL DEFAULT 0 CHECK"),
    # --- stale approvals
    ("Q01a", "hub", "ruled = self._decide_by_rule(*call) if allow else None", "ruled = None"),
    ("Q01b", "hub", "allow, remember, (_, reason, by) = False, None, ruled", "allow, (_, reason, by) = False, ruled"),
    ("Q01c", "hub", "        ruled = self._decide_by_rule(*call)\n        return ruled[1] if ruled and not ruled[0] else None",
     "        return None"),
    ("Q03", "hub", "call = a, _, tool, subject, _ = self._asked[rid]  # as it was judged",
     'self.db.execute("SELECT 1 FROM permission_requests WHERE id=?", (rid,)); call = a, _, tool, subject, _ = self._asked[rid]  # as it was judged'),
    ("Q04", "hub", 'if self.closing:\n            return "the hub is shutting down"', 'if False:\n            return "the hub is shutting down"'),
    ("Q06", "hub", "f\"WHERE status='pending' AND id NOT IN ({waiting})\")", "f\"WHERE 0 AND id NOT IN ({waiting})\")"),
    ("Q04b", "hub", "self._withheld.add(rid)  # the human allowed it", "pass  # the human allowed it"),
    ("Q04c", "hub", "self._best_effort(f\"request {rid}\", self._settle)  # on record as not given", "pass  # on record as not given"),
    ("Q02c", "hub", "or not token.isascii():", "or False:"),
    ("Q06b", "hub", "AND id IN ({withheld})\")}", "AND 0 AND id IN ({withheld})\")}"),
    ("Q04e", "hub", "with self._tx():  # so that a record that fails half way", "if True:  # so that a record that fails half way"),
    ("Q04f", "hub", "except (ValueError, RecursionError):\n            raise HubError(\"a rule for this tool", "except ValueError:\n            raise HubError(\"a rule for this tool"),
    # --- what a stop, or the lack of one, reports
    ("X01", "hub", "            if not a[\"exit_confirmed\"]:\n                raise HubError(f\"agent {a['name']} was left unconfirmed",
     "            if False:\n                raise HubError(f\"agent {a['name']} was left unconfirmed"),
    ("X05", "hub", 'if a["kind"] != "spawned":\n                raise HubError(f"agent {a[\'name\']} is an attached session',
     'if False:\n                raise HubError(f"agent {a[\'name\']} is an attached session'),
    ("X02", "hub", "if launch is None:  # nothing to stop; that is only fine", "if False:  # nothing to stop; that is only fine"),
    ("X03", "hub", "self._closed.cancel()     # run later", "pass                      # run later"),
    ("X04", "hub", 'f"stop failed ({type(e).__name__}), the process may still be running; {launch.reason}")',
     'f"{launch.reason}; stop failed ({type(e).__name__}), the process may still be running")'),
    # --- revocation of an attached session's token: a registry in memory, reconciled with the table at close
    ('R17b', 'hub', '        if changed != rows:',
     '        if False:'),
    ('R17c', 'hub', 'changed = self.db.total_changes - before',
     'changed = cursor.rowcount'),
    ('Q15g', 'hub', 'unstored = f"{IN_FORCE} AND attach_token_hash NOT IN ({in_force})"',
     'unstored = "0"'),
    ('Q15i', 'hub', 'unstored = f"{IN_FORCE} AND attach_token_hash NOT IN ({in_force})"',
     'unstored = f"{IN_FORCE} AND id NOT IN ({\',\'.join(map(str, sorted(set(self._attached.values()))))})"'),
    ('Q02a', 'hub', '        for h in [h for h, held_by in self._attached.items() if held_by == agent_id]:\n            del self._attached[h]\n        if self.agent(agent_id)["kind"] != "attached":\n            raise HubError("only attached agents have attach tokens")',
     '        if self.agent(agent_id)["kind"] != "attached":\n            raise HubError("only attached agents have attach tokens")\n        for h in [h for h, held_by in self._attached.items() if held_by == agent_id]:\n            del self._attached[h]'),
    ('Q02b', 'hub', 'except (sqlite3.Error, HubError) as e:  # storage does not answer',
     'except ZeroDivisionError as e:  # storage does not answer'),
    ('Q02d', 'hub', 'agent_id = self.tokens.get(h, self._attached.get(h))',
     'agent_id = self.tokens.get(h)'),
    ('Q02e', 'hub', 'if not _ref(agent_id):\n            raise HubError(f"no agent {agent_id!r}")\n        for h in',
     'if False:\n            raise HubError(f"no agent {agent_id!r}")\n        for h in'),
    ('Q02f', 'hub', 'return type(value) is int and -2 ** 63 <= value < 2 ** 63',
     'return type(value) is int'),
    ('Q15a', 'hub', 'if self._withheld or self.db.execute(f"SELECT 1 FROM agents WHERE {unstored}").fetchone():\n                if self.db.in_transaction:',
     'if False:\n                if self.db.in_transaction:'),
    ('Q15b', 'hub', '        self._attached[_hash(token)] = agent_id  # in force only once it is stored\n        return token',
     '        return token'),
    ('Q15c', 'hub', '                    raise sqlite3.IntegrityError("a write changed nothing")',
     '                    pass'),
    ('Q15d', 'hub', '                if self.db.in_transaction:  # left open by a quarantine: nothing written inside it would be kept\n                    self.db.execute("ROLLBACK")\n'
     '                    if self.db.in_transaction:  # a rollback that ended nothing: what follows would not be stored\n'
     '                        raise sqlite3.OperationalError("the rollback did not end its transaction")\n',
     ''),
    ('Q15e', 'hub', '        if self.db.in_transaction:  # left open by a quarantine: what was written in it would be thrown away\n            return\n',
     ''),
    ('Q15f', 'hub', 'self._attached = {row[0]: row[1] for row in self.db.execute(f"SELECT attach_token_hash, id FROM agents WHERE {IN_FORCE}")}',
     'pass'),
    ('Q15h', 'hub', '        unstored = ',
     "        if self.launches:\n            raise HubError('agent(s) did not confirm they stopped')\n        unstored = "),
    ('Q04d', 'hub', '                self._settle()\n                self.db.execute("UPDATE agents SET attach_token_hash=NULL',
     '                self.db.execute("UPDATE agents SET attach_token_hash=NULL'),
    # --- cancellation, and the credit of a turn that could not be recorded
    ("Q05", "hub", "if not launch.halted:  # else a stop", "if not launch.halted and not launch.verified:  # else a stop"),
    ("Q05b", "hub", "if launch.halted:  # fenced during that await", "if False:  # fenced during that await"),
    ("Q13b", "hub", "with self._tx():  # the whole turn or none of it", "if True:  # the whole turn or none of it"),
    ("Q13", "hub", "                if not recorded:\n                    if reservation", "                if not accepted:\n                    if reservation"),
    # --- redaction: shapes side by side, and names that name a secret
    ('H10b', 'sanitize', 'safe_key = key if scrub(key) == key and (not under_secret_key or _counter(key)) else REDACTED',
     'safe_key = key'),
    ('H10c', 'sanitize', 'r"(?i:Bearer)(?:\\s|\\+|%[0-9A-Fa-f]{2})+[A-Za-z0-9_.~+/=%-]{8,}+"',
     'r"Bearer(?:\\s|\\+|%[0-9A-Fa-f]{2})+[A-Za-z0-9_.~+/=%-]{8,}+"'),
    ('H09g', 'sanitize', '(?:(?!-----(?:BEGIN|END) ).)*"\n    r"(?:-----END [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----)?"',
     '.*?"\n    r"-----END [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----"'),
    ('V06b', 'sanitize', 'rf"(?<!{_B64})(?>(?P<kept>{_B64}*?)eyJ){_B64}{{8,}}+\\.{_B64}*+\\.{_B64}{{8,}}+"',
     'rf"(?P<kept>)eyJ{_B64}{{8,}}\\.{_B64}*\\.{_B64}{{8,}}"'),
    ('Q07a', 'sanitize', '    TOKEN_PREFIX + r"(?:[A-Za-z0-9_-]{43,}+" + _REST + r"|[A-Za-z0-9_-]{37,42}(?=\\[REDACTED\\]))",\n',
     ''),
    ('Q07a2', 'sanitize', 'TOKEN_PREFIX + r"(?:[A-Za-z0-9_-]{43,}+" + _REST + r"|[A-Za-z0-9_-]{37,42}(?=\\[REDACTED\\]))",',
     'TOKEN_PREFIX + r"[A-Za-z0-9_-]{43}",'),
    ('Q07a3', 'sanitize', 'TOKEN_PREFIX + r"(?:[A-Za-z0-9_-]{43,}+" + _REST + r"|[A-Za-z0-9_-]{37,42}(?=\\[REDACTED\\]))",',
     'TOKEN_PREFIX + r"(?:[A-Za-z0-9_-]{43,}+|[A-Za-z0-9_-]{37,42}(?=\\[REDACTED\\]))",'),
    ('Q07a4', 'sanitize', 'TOKEN_PREFIX + r"(?:[A-Za-z0-9_-]{43,}+" + _REST + r"|[A-Za-z0-9_-]{37,42}(?=\\[REDACTED\\]))",',
     'TOKEN_PREFIX + r"[A-Za-z0-9_-]{43,}+" + _REST,'),
    ('Q07d', 'sanitize', '    r"(?:(?<=(?i:Bearer))(?:\\s|\\+|%[0-9A-Fa-f]{2})+[A-Za-z0-9_.~+/=%-]{8,}+)*+",',
     '    r"",'),
    ('Q07f', 'sanitize', 'r"A[KS]IA[0-9A-Z]{16}",',
     'r"A[KS]IA[0-9A-Z]{16}\\b",'),
    ('Q07j', 'sanitize', '_REST = r"(?:[_.~-]*[A-Za-z0-9]+)*+"',
     '_REST = r"(?:[_.~+/=-]*[A-Za-z0-9]+)*+"'),
    ('Q07k', 'sanitize', '[A-Za-z0-9_.~+/=%-]{8,}+"\n    r"(?:(?<=',
     '[A-Za-z0-9_.~+/=-]{8,}+"\n    r"(?:(?<='),
    ('Q07l', 'sanitize', 'r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----',
     'r"-----BEGIN [A-Z ]*PRIVATE KEY-----'),
    ('Q07n', 'sanitize', 'rf"{_B}xapp-[A-Za-z0-9-]{{10,}}+",', 'r"xapp-[A-Za-z0-9-]{10,}+",'),
    ('Q07o', 'sanitize', '        rf"{_B}xapp-[A-Za-z0-9-]{{10,}}+",', '        #'),
    ('Q14i', 'sanitize', 'return len(words) > 1 and _counter(key) and', 'return _counter(key) and'),
    # --- a write that carries authority is read back; a commit must end its transaction
    ('W01', 'hub', 'if not self._holds("agents", agent_id, attach_token_hash=values[0] if values else None):', 'if False:'),
    ('W02', 'hub', 'if not self._holds("agents", agent_id, state=state, **({} if exit_confirmed is None else {"exit_confirmed": exit_confirmed})):', 'if False:'),
    ('W03', 'hub', 'if not self._holds("rooms", room_id, auto_turns_left=credit - 1):', 'if False:'),
    ('W04', 'hub', ' and self._holds("permission_requests", rid, status=status)', ''),
    ('W05', 'hub', 'return row is not None and tuple(row) == tuple(columns.values())', 'return True'),
    ('W06', 'hub', 'if self.db.in_transaction:  # a commit that returned and committed nothing is a failed commit', 'if False:  # a commit that returned and committed nothing is a failed commit'),
    ('Q07m', 'sanitize', 'r"xox[abeprs]-[A-Za-z0-9-]{10,}+",',
     'r"xox[abprs]-[A-Za-z0-9-]{10,}+",'),
    ('Q14e', 'sanitize', 'counts and (not secret or _usage(key)))',
     'counts and (not secret or _counter(key)))'),
    ('Q14g', 'sanitize', 'safe_key = key if scrub(key) == key and (not under_secret_key or _counter(key)) else REDACTED',
     'safe_key = key if scrub(key) == key else REDACTED'),
    ("Q07b", "sanitize", '    ]) + ")" + _REST,', '    ]) + ")",'),
    ("Q07c", "sanitize", '{_B64}{{8,}}+" + _REST,', '{_B64}{{8,}}+",'),
    ("Q07e", "sanitize", '      r"|(?<=%[0-9a-fA-F]{2}))")', '      r")")'),
    ("Q07h", "sanitize", 'r"(?=[sgAx])(?:" + "|".join([', 'rf"(?=[sgAx]){_B}(?:" + "|".join(['),
    ("Q07i", "sanitize", "(?>(?P<kept>{_B64}*?)eyJ)", "(?>(?P<kept>{_B64}*?)(?=eyJ){_B}eyJ)"),
    ("Q07g", "sanitize", "    for shape in _SHAPES:\n", "    for shape in (*_SHAPES[1:], _SHAPES[0]):\n"),
    ("Q14a", "sanitize", '_SECRET_WORDS = frozenset(("pwd", "pass", "pw", "psk", "otp", "cred"))', '_SECRET_WORDS = frozenset(("pass", "pw", "psk", "otp", "cred"))'),
    ("Q14f", "sanitize", 'w in _SECRET_WORDS or w.endswith("auth") for w in words', 'w in _SECRET_WORDS or w == "auth" for w in words'),
    ("Q14h", "sanitize", '|authentication|bearer|jwt"\n                            r"|(?:api|private|priv|session|access|signing|ssh|encryption|master|client)keys?',
     "|(?:api|private|session|access)keys?"),
    ("Q14b", "sanitize", "|passphrase|passcode|", "|"),
    ("Q14c", "sanitize", "|authori[sz]ation", ""),
    ("Q14d", "sanitize", "    if type(o) in (int, float) and not counts:\n        return REDACTED\n", ""),
    # ===== F1 in M1_FUNCTIONAL_VERIFICATION.md: a BEGIN or ROLLBACK that SQLite skipped =====
    ("F1a", "hub", "if not self.db.in_transaction:  # a BEGIN that returned and began nothing", "if False:  # a BEGIN that returned and began nothing"),
    ("F1b", "hub", "if self.db.in_transaction:  # a rollback that ended nothing", "if False:  # a rollback that ended nothing"),
    # --- M2 (M2_IMPLEMENTATION.md): the live-connection gate
    ("G1a", "adapters", 'or not os.path.isabs(binary_path):', "or False:"),
    ("G1b", "adapters", "if os.path.commonpath([real, str(FAKES)]) != str(FAKES) or not os.path.isfile(real):",
     "if not os.path.isfile(real):"),
    ("G1c", "adapters", "real = os.path.realpath(binary_path)", "real = os.path.normpath(binary_path)"),
    ("G1d", "adapters", "real = os.path.realpath(binary_path)", "real = binary_path"),
    ("G1e", "adapters", "!= str(FAKES) or not os.path.isfile(real):", "!= str(FAKES):"),
    ("G2", "adapters", "if not isinstance(base_url, str) or not LOOPBACK.fullmatch(base_url):", "if False:"),
    # --- M2: the environment allowlist
    ("G3a", "adapters", 'env = {"PATH": os.environ.get("PATH", os.defpath),', 'env = {**os.environ, "PATH": os.environ.get("PATH", os.defpath),'),
    ("G3b", "adapters", 'env[CONFIG_VARS[provider]] = config_dir or str(run / "config")', "env[CONFIG_VARS[provider]] = config_dir"),
    ("G3c", "adapters", '"HOME": str(run / "home"),', '"HOME": os.environ.get("HOME", ""),'),
    # --- M2: each forbidden value
    ("FCa", "adapters.claude", '"--verbose", "--replay-user-messages",', '"--verbose", "--replay-user-messages", "--dangerously-skip-permissions",'),
    ("FCb", "adapters.claude", '"workspace": "acceptEdits"}', '"workspace": "bypassPermissions"}'),
    ("FCc", "adapters.claude", '"--append-system-prompt", instructions(self.choice)]', '"--append-system-prompt", instructions(self.choice), "--bare"]'),
    ("FXa", "adapters.codex", 'policy = {"cwd": self.cwd, "approvalPolicy": "on-request",', 'policy = {"cwd": self.cwd, "approvalPolicy": "never",'),
    ("FXb", "adapters.codex", '"workspace": "workspace-write"}', '"workspace": "danger-full-access"}'),
    ("FXc", "adapters.codex", 'self.rpc.call("turn/interrupt",', 'self.rpc.call("thread/shellCommand",'),
    ("FXd", "adapters.codex", 'return {"decision": "accept" if allowed else "decline"}\n        if method == "item/fileChange',
     'return {"decision": "acceptForSession" if allowed else "decline"}\n        if method == "item/fileChange'),
    ("FAa", "adapters.acp", '"workspace": "accept-edits"}', '"workspace": "auto"}'),
    ("FAb", "adapters.acp", '"clientCapabilities": {}}', '"clientCapabilities": {"terminal": True}}'),
    ("FAc", "adapters.acp", 'and o.get("kind") == ("allow_once" if allowed else "reject_once")), None)',
     'and o.get("kind") == ("allow_always" if allowed else "reject_once")), None)'),
    ("FAd", "adapters.acp", '"acp", "--sandbox"]', '"acp", "--sandbox", "--dangerously-skip-permissions"]'),
    # --- M2: the mapping from mode to settings, and the check of what the CLI reports
    ("MCa", "adapters.claude", '"strict": "manual", "workspace"', '"strict": "acceptEdits", "workspace"'),
    ("MCb", "adapters.claude", 'if mode != "read-only" or t not in EDIT_TOOLS', "if True"),
    ("MCc", "adapters.claude", 'if mode == "workspace":\n        s["sandbox"]', 'if False:\n        s["sandbox"]'),
    ("MCd", "adapters.claude", 'return {"version": version, "permissionMode": now, "gate": gate}',
     'return {"version": version, "permissionMode": now, "gate": "connected"}'),
    ("MXa", "adapters.codex", '"strict": "read-only", "workspace"', '"strict": "workspace-write", "workspace"'),
    ("MXb", "adapters.codex", '"sandbox": json.dumps(thread.get("sandbox"), sort_keys=True)}',
     '"sandbox": json.dumps(REPORTED[SANDBOX[mode]], sort_keys=True)}'),
    ("MAa", "adapters.acp", '"read-only": "plan"', '"read-only": "default"'),
    ("MAb", "adapters.acp", 'return {"version": f"acp/{version}" if type(version) is int else None, "modeId": self.mode_id}',
     'return {"version": f"acp/{version}" if type(version) is int else None, "modeId": MODE_IDS[mode]}'),
    # --- M2: each approval route
    ("ACa", "adapters.claude", 'for name in ("room", "gate")}}))', 'for name in ("room",)}}))'),
    ("AXa", "adapters.codex", 'return {"decision": "accept" if allowed else "decline"}\n        if method == "item/fileChange',
     'return {"decision": "accept"}\n        if method == "item/fileChange'),
    ("AXb", "adapters.codex", 'allowed = allowed and await self._ask("fileChange", {"path": path, "change": change, "diff": c.get("diff")}, held)',
     'allowed = True'),
    ("AXc", "adapters.codex", 'return {"permissions": {}}', 'return {"permissions": params.get("permissions")}'),
    ("AXd", "adapters.codex", 'return {"action": "accept" if allowed else "decline"}', 'return {"action": "accept"}'),
    ("AXe", "adapters.codex", "return allowed is True  # nothing but an explicit True is an allow", "return bool(allowed or True)"),
    ("AAa", "adapters.acp", "if allowed is not True:\n                return False", "if False:\n                return False"),
    ("AAb", "adapters.acp", "judging.cancel()", "pass"),
    # --- M2: what the adapters rely on: an unanswered turn ends the launch; stop is certain; nothing private is stored
    ("SXa", "adapters.codex", "except Exception as e:  # sent, and no answer came: cannot tell", "except NotImplementedError as e:"),
    ("SCa", "adapters.claude", "except Exception as e:  # written, and never replayed: cannot tell", "except NotImplementedError as e:"),
    ("SAa", "adapters.acp", 'await self.emit({"type": "exit", "detail": "no answer to session/prompt"})', "return"),
    ("SPa", "adapters.process", "proc.kill()", "pass"),
    ("SPb", "adapters.process", "self.proc = await asyncio.shield(self._spawn)", "self.proc = await self._spawn"),
    ("SPc", "adapters.process", "if self._stopping is not None:  # stopped first: never spawn afterwards", "if False:"),
    ("VCa", "adapters.claude", 'if name in EDIT_TOOLS and self.mode == "read-only" and block.get("is_error") is not True:', "if False:"),
    ("VXa", "adapters.codex", 'if kind == "fileChange" and self.mode == "read-only" and item.get("status") == "completed":', "if False:"),
    ("VAa", "adapters.acp", 'if classify(kind) == "file_change" and self.mode == "read-only":', "if False:"),
    ("PXa", "adapters.codex", 'await self.emit({"type": "reasoning", "text": text})', 'await self.emit({"type": "reasoning", "text": str(item)})'),
    ("PAa", "adapters.acp", "pass  # not persisted until live tests show they are summaries (§3.3)",
     'self.reply.append(str(update.get("content")))'),
    ("PSa", "sanitize", '**({"tool": name} if named else {})} if action in _TOOL_ACTIONS else None', '**event}'),
    # --- M2 remediation (M2_REMEDIATION.md): B1, B2, B3 and the secondary findings
    ("B1a", "adapters.acp", 'if method != "session/update" or kind is None or params.get("sessionId") != self.session:',
     'if method != "session/update" or kind is None:'),
    ("B1b", "adapters.acp", "if self.prompts:\n            raise RuntimeError", "if False:\n            raise RuntimeError"),
    ("B1c", "adapters.acp", "if kind in TURN_UPDATES and self.updated", "if self.updated"),
    ("B2a", "adapters.acp", 'if not self.rpc.waiting("session/prompt"):\n            return  # history', "if False:\n            return  # history"),
    ("B3a", "adapters.jsonrpc", """elif "result" not in message and isinstance(error, dict) and type(error.get("code")) is int \\
                    and isinstance(error.get("message"), str):
                self._pending[rid].set_exception(RpcError(error["code"], error["message"]))""",
     """elif True:
                self._pending[rid].set_exception(RpcError(None, "no result"))"""),
    ("B3b", "adapters.codex", "if not isinstance(result, dict) or (not steer and not named):", "if not isinstance(result, dict):"),
    ("B3c", "adapters.acp", """if prompt in done and prompt.exception() is None and isinstance(prompt.result(), dict) \\
                and prompt.result().get("stopReason") in STOP_REASONS:""", "if prompt in done and prompt.exception() is None:"),
    ("S2a", "adapters.process", "elif len(line) > self.MAX_LINE:  # too long", "elif False:  # too long"),
    ("S2b", "adapters.codex", "if not self.turn_id:  # turn/start", "if False:  # turn/start"),
    ("S2c", "adapters.codex", "await self._ask(method, {k: v for k, v in params.items() if k not in IDS})", "pass"),
    # --- M2 remediation 2 (M2_REMEDIATION_2.md): the reverification's five failures
    ("R1a", "adapters.jsonrpc", "and not fut.done() for rid, fut in self._pending.items())", "for rid, fut in self._pending.items())"),
    ("R1b", "adapters.acp", 'if not self.rpc.waiting("session/prompt"):', "if not self.prompts:"),
    ("R2a", "adapters.codex", "for frame in held:", "for frame in ():"),  # moved (R6, R9): what was held is reconciled
    ("R2b", "adapters.codex", "self.finished.add(turn)", "pass"),                     # moved (R6): into _end
    ("R3a", "adapters.acp", "if kind in TURN_UPDATES and not NOTIFICATION.is_valid(params):", "if False:"),  # moved (R7)
    ("R3b", "adapters.acp", 'prompt.result().get("stopReason") in STOP_REASONS:', 'isinstance(prompt.result().get("stopReason"), str):'),
    ("R3c", "adapters.codex", ' and turn["id"] != ""', ""),
    # --- M2_REVERIFICATION_2.md (audit/m2-independent at 7f22802): the two blockers
    # R4 and R5 follow the round-4 rewrite (M2_REMEDIATION_4.md): each still undoes its round-3 correction
    ("R4a", "adapters.codex", "await self._owned(*frame)",
     'await (self._end(self.turn_id) if frame[0] == "turn/completed" else self._owned(*frame))'),
    ("R4b", "adapters.codex", "if self.turn_id and done == self.turn_id:", "if self.turn_id and isinstance(done, str):"),
    ("R5a", "adapters.acp", "not NOTIFICATION.is_valid(params)",
     'not NOTIFICATION.is_valid(params) and not (isinstance(update.get("content"), dict) and '
     'isinstance(update["content"].get("type"), str))'),
    ("R5b", "adapters.acp", "not NOTIFICATION.is_valid(params)", 'not NOTIFICATION.is_valid(params) and kind != "plan"'),
    ("R5c", "adapters.acp", "not NOTIFICATION.is_valid(params)",
     'not NOTIFICATION.is_valid(params) and not (isinstance(update.get("content"), dict) and '
     'update["content"].get("type") == "resource")'),
    # --- M2_REVERIFICATION_3.md (audit/m2-independent at dfe17fd): the two blockers
    ("R6a", "adapters.codex", "self.held.append((method, params))",
     'await (self._end(turn.get("id")) if method == "turn/completed" else self._completed(item))'),
    ("R6b", "adapters.codex", 'if method == "turn/started":\n            pass', 'if method == "turn/started":\n            self.turn_id = turn.get("id")'),
    ("R7a", "adapters.acp", "not NOTIFICATION.is_valid(params)",
     'not NOTIFICATION.is_valid(params) and not isinstance(update.get("toolCallId"), str)'),
    # --- M2_REMEDIATION_4B.md: line order decides ACP acknowledgement, and a Codex item acts only for its own turn.
    # R7b and R7c are withdrawn with the rule they checked (a refusal read in the same chunk won).
    ("R8a", "adapters.acp", "if self.updated in done:  # set only by",
     'if self.updated in done and self.rpc.waiting("session/prompt"):  # set only by'),
    ("R9a", "adapters.codex", 'elif self.turn_id and params.get("turnId") == self.turn_id:', "elif True:"),
    ("R9b", "adapters.codex", "await self._actions(params, item)",  # moved (R10): _actions takes the params too
     'await self._actions(params, item if params.get("turnId") == self.turn_id else {})'),  # actions tied to the turn
    # --- M2_REVERIFICATION_4.md (audit/m2-independent at 6ee6444): a Codex action already reported is reported once.
    # Regression R10 of m2_remediation; RP (replay), as R10a and R10b are M1 labels. M2_REMEDIATION_5.md: each record
    # (tool, violation) carries the ref and is made once, and the ref names the item's turn; RPb is redefined for that.
    ("RPa", "adapters.codex", "if all(isinstance(i, str) and i for i in ids) else None", "if False else None"),  # no ref
    ("RPb", "adapters.codex", '"a file was changed in read-only mode", "ref": ref}',
     '"a file was changed in read-only mode"}'),  # the violation names no item: a replay is refused again
    ("RPc", "adapters.codex", 'ids = params.get("threadId"), item.get("id")', 'ids = params.get("threadId"), "item"'),
    ("RPd", "hub", 'if "ref" in clean and self._reported(agent_id, kind, clean["ref"]):', "if False:"),  # no record read
    ("RPe", "hub", 'kind, agent_id, type(e).__name__)\n            return False',
     'kind, agent_id, type(e).__name__)\n            return True'),  # a record that cannot be read counts as made
    ("RPf", "sanitize", 'ref = {"ref": ref} if kind in ("tool", "violation")', 'ref = {} if kind in ("tool", "violation")'),
    ("RPg", "sanitize", 'isinstance(ref, str) and _DIGEST.fullmatch(ref) else {}', "ref is not None else {}"),
    ("RPh", "adapters.codex", '[*ids, params.get("turnId"), kind, item.get("status")]',
     '[*ids, kind, item.get("status")]'),  # the turn is not part of the ref: fc1 under t2 passes for t1's fc1
    ("RPi", "hub", 'if "ref" in clean and self._reported', 'if kind == "tool" and "ref" in clean and self._reported'),
    ("RPj", "hub", 'self._reported(agent_id, kind, clean["ref"])',
     'self._reported(agent_id, "tool", clean["ref"])'),  # a violation is judged by the tool record: never made
    ("RPk", "sanitize", 'ref = {"ref": ref} if kind in ("tool", "violation") and',
     'ref = {"ref": ref} if kind == "tool" and'),  # a violation's ref is not kept: a replay is refused again
]
UNMUTATED = ("-", "hub", "import asyncio", "import asyncio")  # the control: nothing changed, so nothing may fail
SUITES = {"original": None, "audit": "tests.audit_m1", "remediation": "tests.remediation_m1",
          "reverification": "tests.reverification_m1", "remediation2": "tests.remediation2_m1",
          "audit2": "tests.audit_m1_round2", "remediation3": "tests.remediation3_m1",
          "remediation4": "tests.remediation4_m1", "m2_gate": "tests.m2_gate", "m2_process": "tests.m2_process",
          "m2_contract": "tests.m2_contract", "m2_e2e": "tests.m2_e2e",
          "m2_remediation": "tests.m2_remediation"}


def run_suite(label, suite):
    """In a subprocess: apply one mutation, run one suite, print where it was applied and what failed."""
    _, short, old, new = next(case for case in [*CASES, UNMUTATED] if case[0] == label)
    sql = short.endswith(".sql")
    path = Path(__file__).parent.parent / "agent_room" / short if sql else Path(importlib.import_module("agent_room." + short).__file__)
    source = path.read_text()
    if source.count(old) != 1:
        raise ValueError(f"{label}: fragment matches {source.count(old)} times, expected exactly once")
    if sql:
        read = Path.read_text
        Path.read_text = lambda self, *args, **kwargs: source.replace(old, new) if self == path else read(self, *args, **kwargs)
    else:
        exec(compile(source.replace(old, new), str(path), "exec"), sys.modules["agent_room." + short].__dict__)
    loader, name = unittest.defaultTestLoader, SUITES[suite]
    tests = loader.loadTestsFromName(name) if name else loader.discover("tests", "test_*.py", ".")
    result = unittest.TestResult()
    tests.run(result)
    if result.testsRun == 0 or any("FailedTest" in case.id() for case, _ in result.errors):
        raise RuntimeError(f"the {suite} suite did not load")
    line = source[:source.index(old)].count("\n") + 1
    noticed = {case.id() for case, _ in result.failures + result.errors} - set(SUPERSEDED)
    print(f"RESULT {path.name[:14]}:{line} {len(noticed)}/{result.testsRun}", flush=True)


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
    where, clean = run_case(UNMUTATED[0])  # first: a suite that fails by itself would "notice" every case
    print(f"{'-':5} {'unmutated':15} {'control':9} " + "  ".join(f"{s} {o}" for s, o in clean.items()), flush=True)
    if not all(outcome.startswith("0/") for outcome in clean.values()):
        sys.exit("the unmutated suites do not pass: no case can be judged")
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
