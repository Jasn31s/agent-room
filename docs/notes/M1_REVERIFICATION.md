# Agent Room M1 re-verification

**HOLD** at [`f8ca474`](https://github.com/smalllimez-oss/agent-room/commit/f8ca4748c0d10625aae724d8f003a1efb3605f51) · 15 December 2026 · Independent review

The original 34 failing checks now pass. **M1 still fails its acceptance criteria.** I reproduced a grant after a failed approval commit, a launch that retained access after a violation could not be logged, and an account switch after an unconfirmed stop. A token-shaped test value also reached SQLite. Each violates a requirement of [the corrected architecture](https://github.com/smalllimez-oss/agent-room/blob/f8ca4748c0d10625aae724d8f003a1efb3605f51/ARCHITECTURE.md#L905).

The most useful starting points for the builder are **R01** (transaction cleanup), **R02** (immediate revocation), **R03** (shutdown ownership), **R04** (credential storage), **R08** (approval identity) and **R13** (room policy). The independent tests are in the appendix. Permission requests used inert command strings. The tests used disposable credentials, synthetic messages and event markers. No provider command was executed.

## Revision and method

I fetched `claude/nifty-tesla-62iqin` and tested its clean, detached worktree at `f8ca4748c0d10625aae724d8f003a1efb3605f51`. Its direct parent was the original audit commit `aefe4bd1d8641cfe28c1287b55635d65720c1a1c`. I read all 677 lines of [M1_REMEDIATION.md](https://github.com/smalllimez-oss/agent-room/blob/f8ca4748c0d10625aae724d8f003a1efb3605f51/M1_REMEDIATION.md) including the appendix, reviewed the architecture changes, inspected the hub, sanitizer, server, fake adapter, migration and test code, then exercised the behaviors below. This report alone is added on the audit branch. Its examples run against the corrected revision.

The environment was Cloud Linux, CPython 3.12.14, SQLite 3.53.1 and uv 0.13.9. The locked environment used mcp 2.3.0, httpx2 2.18.1, Starlette 1.10.0 and uvicorn 0.57.0. Tests used temporary homes, fake adapters and loopback MCP HTTP. All references below use line numbers in `f8ca474` unless otherwise specified.

### Section 11 results

| Verification | Result |
|---|---|
| Baseline | 18/18 passed on both runs |
| Original independent checks | 42/42 passed on both runs, including all 34 that failed on the audited implementation |
| Remediation tests | 26/26 passed on both runs |
| Original mutation runner | All 10 detected by the baseline. M1–M7 affected 13, 1, 2, 1, 1, 3 and 2 tests. P1–P3 affected 2, 1 and 2. Each targeted independent control also detected its mutation. |
| Remediation mutation runner | 54/54 detected across 162 suite runs. No survivors, timeouts or runner errors. |
| Audit file diff | Zero bytes. All three Git blob IDs matched. |
| Additional independent checks in this report | 23 checks on three consecutive runs. The same 17 assertions failed each time. Six controls passed. There were no test errors. |

I ran the six commands from §11 separately in the corrected checkout.

```sh
uv run --locked python -m unittest discover -s tests -t .
uv run --locked python -m unittest -v tests.audit_m1
uv run --locked python -m unittest -v tests.remediation_m1
uv run --locked python -m tests.audit_mutations
uv run --locked python -m tests.remediation_mutations
git diff aefe4bd -- AUDIT_M1.md tests/audit_m1.py tests/audit_mutations.py
```

As a separate lifecycle check, I ran all 86 tests together with `-X dev -W error::ResourceWarning`. All passed, with no resource warnings, unclosed-object messages or uncollected task exceptions in the log.

The mutation runners substitute code in memory only. I checked the individual case results because `tests/remediation_mutations.py:124–148` can count a timeout as detection. A preliminary parallel run timed out in the baseline suite of H02a. I stopped those workers and used the complete, unpartitioned §11 invocation for the verdict. The full run completed in 15 minutes 56 seconds. Each label, source location and per-suite failure count matched Appendix A. The baseline detected 14 mutations, the original audit 27 and the remediation suite 34. Of those, 22 were detected only by the remediation suite. H02a completed with 2, 2 and 1 failing tests respectively.

| Unchanged path | Git blob on both revisions |
|---|---|
| `AUDIT_M1.md` | `b7adc6e53d5a3c591cd1cc6992571b6c655a23c1` |
| `tests/audit_m1.py` | `d00911b29069ad714d2ffde4e7f32b17c4431a71` |
| `tests/audit_mutations.py` | `b25dd7a4e0d4ccb93e4a046b68e97ae0ba1306c8` |

## Disposition of the 21 findings

**10 closed, 7 partial, 4 open.** Closed means the original defect is resolved within the M1 scope I tested. **Partial** means the original reproduction passes and a related edge case still fails. **Open** means I observed the prohibited result through another path. The 17 additional failed assertions overlap these findings and some share a root cause.

In the tables, **A** is a test's starting line in `tests/audit_m1.py`, **B** in `tests/test_hub.py`, **E** in `tests/test_e2e.py`, and **F** in `tests/remediation_m1.py`. **R** and **C** refer to the additional tests at the end. Module paths are relative to `agent_room/`.

| ID | Result | Evidence and remaining scope |
|---|---|---|
| H01 · Redaction and rules | Closed for redaction | A179, F68, F391, C05. Redacted allows are neither saved nor reused. Existing marked allows are removed. R08 concerns a separate encoding collision. |
| H02 · Deny precedence and protected paths | Partial | A188, A522, A548, B165, F94. Broker precedence, Unicode and path spelling passed. The room endpoint delivered the same requests the broker denied in R13. |
| H03 · Broker validation | Partial | A197, A206, A530, F49, F467. Read-only changes, malformed commands and non-Boolean decisions were denied. Incomplete MCP names still queued in R09. |
| H04 · Atomic approval and cancellation | Open | A166, A213, A220, A235, B154, E53, F110. Cancellation and statement failures passed. R01 and R17 show gaps at commit and when a decision update affects no row. |
| H05 · Authorization during startup | Closed | A110, A246, B124, F133, F242. Discovery remained available. Unverified callers could neither write a summary nor obtain a grant, and no queued turn was dispatched before verification. |
| H06 · Stop and cancellation during startup | Partial | A260, A268, F225. Suspended starts were cancelled and stale completions were ignored. R14 shows ownership left behind before the starter task exists. |
| H07 · Account reservation | Open | A285, A295, A558, B100, B115, F204, C06. Slow and failed ordinary stops preserved the reservation until retry. R03 released ownership during shutdown without exit confirmation. |
| H08 · Violation handling | Open | A305, A313, B142, F123. Normal startup and runtime violations fenced the agent immediately. R02 left the launch active on a storage failure. |
| H09 · Credential exposure | Open | A355, A363, A370, A379, B81, F498. Original startup, note, token-in-message and revocation cases passed. R04 and R15 found remaining persistence paths. |
| H10 · Raw event retention | Partial | A153, A387, B23, B57. Unknown fields and the original raw variants were dropped. R05 found nested content still traversed. |
| M01 · Shutdown and database lifetime | Partial | A321, A538, B175, F282, F513. Normal background draining, concurrent close and blocked approvals passed. R03, R12 and R14 cover exceptional shutdown and closed APIs. |
| M02 · One database owner | Closed for concurrent opens | A128, A330, F438, B209. A second open was refused and a real child-process crash released the lock. R03 occurs after the owner voluntarily releases it. |
| M03 · Atomic send | Closed for tested failures | A431, F344. Deduplication and rollback on a delivery insert error passed. The shared transaction helper also needs the R01 fix. |
| M04 · Delivery and credits | Partial | A447, A457, A467, A510, B263, F266, F322. Sender independence, ordinary refunds and redelivery passed. R07 and R16 expose scheduling gaps. |
| M05 · Pause and wake-up | Partial | A405, A486, A490, B282, F305. Finite HTTP ping-pong stopped and human reset woke all eligible recipients. A refunded credit stayed unusable in R07. |
| M06 · Private home | Closed for tested modes | A342, F438. Ownership refusal, mode repair, new sidecar modes and exclusion of a second owner passed on Linux. |
| M07 · Misleading test coverage | Closed for the cited gaps | E19, E94, B142, B189, B209, B250. Tests now check actual 401s, fresh-server crash recovery, immediate revocation, order, history limits and peer envelopes. P1–P3 were all caught. |
| L01 · Cross-room sender | Closed | A440. A sender from a different room was rejected before insertion. |
| L02 · Structured peer summary size | Closed | A398, F369. The peer projection was bounded and visibly marked. The original structured record stayed complete. |
| L03 · Invalid budget | Closed | A496, F356. The Python checks and SQLite triggers enforced finite integers from 1 through 1,000. |
| L04 · Idle resources and test overhead | Closed | C01, `hub.py:240–250`, `tests/util.py:54–87`. After 25 start/stop cycles the launch, adapter, token, waiter and task registries were empty. The old secret set and notification queue are gone. HTTP setup is selective and temporary homes are cleaned up. |

### Both earlier risks and all four additional defects

| ID | Result | Independent assessment |
|---|---|---|
| T1 · Checkable settings | Partial | F147 rejects empty, incomplete and type-mismatched settings. R10 still admits a whitespace version and blank setting. Native version lists and provider-specific fields remain outside M1. |
| T2 · Stale launch events | Closed for the adapter contract | F184, C02. A replaced adapter's bound callback could neither overwrite the new session nor stop it. The current callback still worked. Adapters must use the supplied callback. The internal `emit(..., launch=None)` path at `hub.py:491–499` has no origin check. |
| X1 · Command options | Partial | F32. The specified sandbox override, domain list and background flag tests passed. R08 shows a new collision between different representations. |
| X2 · MCP refusal messages | Closed for the client response | A246, F480. The client received a scrubbed explanation for a known refusal and a generic error for an unexpected exception. Free-text server logs remain limited by the known-pattern scrubber. |
| X3 · Relative storage paths | Partial | F425. Fresh homes and profile directories are made absolute. A v1 profile retained its relative path and still caused a false denial in R11. |
| X4 · Malformed names and events | Original names fixed, adjacent regression | B57, C03. Lists and mappings where names belong were handled. R06 shows a numeric usage value now raises during event handling. |

## Why acceptance is on hold

The cases below use the public hub methods, the existing controlled fake and temporary SQLite state. R13 additionally goes through the actual MCP server. R01, R02, R14 and R17 intentionally inject database failures. Those cases verify error handling and do not establish how often such failures occur on a Mac. All source references below are in `agent_room/`.

### High · R01 and R17 · Permission grants without a recorded decision

**R01.** I configured SQLite to reject only the final `COMMIT` of a human approval. The waiter received a denial. Immediately afterward the same connection still had a transaction open, one visible rule and an `allowed` request. A repeat of the same inert request received **allow without a new decision**. The observed tuple was `(True, 1, 'allowed', True)`. The test rolled back the disposable database afterward. This demonstrates visibility inside the live connection. It does not establish that the rule survived a restart.

**R17.** A temporary trigger made a rule-based status update affect zero rows. The broker reported success with the request still marked `pending`. This is a simulated storage edge case.

**Cause and correction.** In [`hub.py:252–261`](https://github.com/smalllimez-oss/agent-room/blob/f8ca4748c0d10625aae724d8f003a1efb3605f51/agent_room/hub.py#L252-L261), the commit sits outside the rollback handler. The human decision path at `hub.py:835–852` then tries to settle a row already marked allowed in that open transaction. Move the commit inside the guarded operation, roll back any active transaction on failure, and quarantine the connection if rollback fails. In `hub.py:774–778,795–800`, check the conditional update result before returning a rule-based grant. Verify that the next ordinary transaction works and no residual allow can be read.

### High · R02 · A failed event write prevents immediate revocation

I rejected the event insert while a verified fake had an outstanding approval. After the violation callback raised, the old token still resolved, the adapter was still registered and **one approval remained pending**. The ordinary violation path passes the existing tests.

[`hub.py:491–511`](https://github.com/smalllimez-oss/agent-room/blob/f8ca4748c0d10625aae724d8f003a1efb3605f51/agent_room/hub.py#L491-L511) writes the event before handling a violation. In `hub.py:447–466`, more database writes precede scheduling exit confirmation. Invalidate the launch in memory and deny its waiters first. Guarantee cleanup scheduling even if logging or state persistence fails. Report the storage failure separately and keep the provider reserved until exit is confirmed.

### High · R03 · Shutdown releases ownership after a failed stop

I made the fake's stop raise, closed the hub and reopened the same home. The new hub accepted a change to a different profile while the original fake still reported `stopped == False`. The test demonstrated loss of the reservation. No real provider process was involved.

`hub.py:468–484` returns `False` on stop failure. [`hub.py:868–890`](https://github.com/smalllimez-oss/agent-room/blob/f8ca4748c0d10625aae724d8f003a1efb3605f51/agent_room/hub.py#L868-L890) ignores that result, releases the owner lock and closes SQLite. Recovery treats `stopping` as stopped at `hub.py:230–236`. Have shutdown surface unconfirmed termination and retain a retryable reservation. If the process really must exit, keep a durable unresolved state that requires explicit safe reconciliation before changing accounts. Apply the same rule to stop timeouts.

### High · R04 · Two paths retain a recognizable token

The constant already defined at `tests/test_hub.py:19` has the hub's own credential shape. I used it as a numeric usage key and inside a stop reason. **Both stored fields contained the full marker.** The original cases for ordinary text, malformed reports and refusal notes still pass. No real secret was used.

`sanitize.py:104–110,123–124,155–159` accepts numeric keys matching a general identifier pattern without credential screening. `hub.py:440–465,481–487` persists a caller-supplied stop reason verbatim. Restrict usage keys to known counters or scrub and reject unsafe labels recursively. Centralize state-reason redaction at the write boundary and protect both intermediate and final states.

### High · R08 · Two command representations share one stored approval

I used two inert requests. One contained a literal string, the other contained a command and an additional metadata field. The same pair on `aefe4bd` queued the second request for approval. On `f8ca474` the second inherited the first approval. **This is a confirmed regression.** The original X1 sandbox and network examples pass.

[`hub.py:115–124`](https://github.com/smalllimez-oss/agent-room/blob/f8ca4748c0d10625aae724d8f003a1efb3605f51/agent_room/hub.py#L115-L124) mixes raw command strings and serialized command objects in one text field. `hub.py:739–749` compares them as equivalent. Use one canonical, typed representation for every command, including commands without options. Normalize only fields whose semantics are known. Apply the same format to manual and remembered rules, and retire ambiguous earlier grants. Continue to reject remembered allows for redacted identities.

### High · R13 · Broker decisions and actual MCP delivery disagree

A plain control message reached the attached recipient. I then checked two requests from the same verified fake, one subject to an exact agent deny and the other mentioning the temporary hub home. The broker denied both. Invoking `send_message` through loopback MCP delivered **one message in each case**. No file was read. The defect is the inconsistency between the stated room policy and actual message routing.

`server.py:48–53` authenticates the sender and calls `hub.py:537–568` directly. The checks in `hub.py:712–750` run only on the permission route. Apply a shared synchronous policy check to the authenticated room operation before inserting a message. Keep normal room tools nonblocking. Test the actual endpoint for explicit denies and protected paths, with a valid control. See `ARCHITECTURE.md:767–774,787–788`.

## Other confirmed gaps and narrower cases

| Check | Severity and observed result | Source and correction |
|---|---|---|
| R05 | **High, synthetic privacy boundary.** An explicit outer summary was kept as expected. A marker beneath its excluded raw `content` branch was also harvested because a nested object resembled a summary. This fixture establishes traversal of the excluded subtree. Whether a native provider emits that shape is unverified. | `sanitize.py:114–129,155–159`. Stop traversal at fields or event types classified as raw, secret or private. Accept summaries from positively recognized locations. |
| R06 | **Medium, confirmed regression.** A raw event with numeric `usage` returned normally on `aefe4bd`. On `f8ca474` it raised `TypeError` because an integer was passed to a mapping update. | `sanitize.py:104–110,122–124`. Check the numeric projection is a mapping before merging it. Ignore malformed input or put a documented scalar in a fixed counter field. |
| R07 | **Medium.** With one credit reserved for a slow send, another pull paused the room. The send then failed definitively. The room had one credit but remained paused, and the next pull returned zero messages. | `hub.py:588–602,655–662,668–671`. Reconcile the pause when refunding a credit from the same budget generation. Wake eligible inboxes once and avoid an unbounded retry on a persistently failing recipient. |
| R09 | **Medium, pre-existing.** Two incomplete MCP identifiers reached the human queue. No automatic grant was observed. | `hub.py:26,108–112,759–769`. Require both nonempty server and tool components using the provider's supported identifier grammar. Deny malformed names before rule evaluation. |
| R10 | **Medium, artificial adapter contract case.** An adapter supplying a whitespace version, empty field name and whitespace value matched and reached idle. This required a defective expectation as well as a matching report. | `hub.py:131–149,428–438`. Require nonblank version, field names and textual settings. Keep provider-specific schema checks in their assigned milestone. |
| R11 | **Medium, upgrade only.** A v1 relative configuration directory stayed relative and an unrelated string containing the same word still triggered the storage rule. | `hub.py:322–331,712–728`, `migrations/002_remediation.sql:1–32`. Resolve existing profile paths against a known original base or require human re-confirmation if that base is unknown. Avoid silently rebinding profiles. |
| R12 | **Low, pre-existing Python API inconsistency.** Creating a room after close surfaced SQLite's closed-database exception. No data was written. | `hub.py:263–265,349–355,868–890`. Apply the same open-state guard to all public operations that use SQLite. |
| R14 | **Medium.** Rejecting the initial state write left one launch and one token mapping without a starter. Calling stop then raised `TypeError`. No verification or actual launch occurred. | `hub.py:402–412,468–473`. Treat registration, state persistence and starter creation as one cleanup scope. Handle the case where no task was created. |
| R15 | **Medium, upgrade only.** A synthetic bearer marker in an old rule's tool column remained in SQLite after upgrading to schema 2. Revocation and the specific migration fixtures passed. | `migrations/002_remediation.sql:4–16`, `hub.py:855–864`. Extend the upgrade to previously unsanitized metadata. Invalidate unsafe legacy rules and review historical fields using safe migration fixtures. |
| R16 | **Medium.** A stopped adapter had a pending send. Its replacement had no turn until the old send finished. Once the old send was released the replacement received exactly one turn. The test establishes a dependency on the old task. | `hub.py:447–484,612–633,635–664`. Track delivery ownership by launch generation. Cancel or retire obsolete workers on stop, and prevent an old worker's cleanup from clearing its successor's slot. |

### Controls and limits

C01–C06 passed on every run. They cover lifecycle cleanup, stale bound callbacks, malformed event names, mixed peer and human steering, redacted one-shot decisions, and provider-specific lock isolation. I also replayed the same small inputs against both revisions for R02, R04 (stop reason), R06, R08, R09 and R12. Only R06 and R08 changed from safe handling to the observed failure in that comparison. For the other cases I make no claim about when the behavior first appeared.

I did not observe account rotation, an uncontrolled conversation in the tested finite-budget scenarios, or a real-world compromise. Native CLI behavior, real accounts, macOS filesystem behavior and provider sandbox enforcement remain unverified. The HOLD follows from reproducible M1 behavior alone.

**Exit criteria.** Close the demonstrated authorization, privacy and launch-ownership defects. Address the delivery, migration and validation cases or document a justified contract decision for each. Repeat §11 and the independent cases against the next immutable revision, including the successful controls. No native provider work is required to reproduce these results.

## Reproduce the additional checks

The appendix is embedded so the audit branch adds only this report. Review the Python below, then run it in the root of a checkout of `f8ca4748c0d10625aae724d8f003a1efb3605f51`. The example reads the report directly from the audit branch while leaving the working tree alone.

```sh
git fetch origin refs/heads/audit/m1-independent
git rev-parse HEAD
git show FETCH_HEAD:M1_REVERIFICATION.md | sed -n '/^```python$/,/^```$/p' | sed '1d;$d' | uv run --locked python -
```

Check the printed HEAD before running the last command. At the corrected revision the test program should report 23 tests and 17 assertion failures. The nonzero exit is expected. C01–C06 are positive controls. To isolate a case, append the unittest name after the final dash, for example `Recheck.test_r01_commit_failure` or `RoomCheck.test_r13_room_policy`. The tests use only the M1 fake fixtures, a local server and disposable SQLite databases. The Python block's SHA-256 including its final newline is `5ce32b1fd70fa7fae66a5771ef0ce6073c2592dd98178a0464680ed74bf8c905`.

<details>
<summary>Independent regression tests and positive controls</summary>

```python
"""Independent checks for f8ca474. Run at that revision, using test-only temp homes."""
import asyncio
from contextlib import suppress
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from agent_room.hub import Hub, HubError
from agent_room.sanitize import persistable
from tests.test_hub import HUB_TOKEN  # constant, never issued
from tests.util import Held, HubCase, ServerCase, until


class Recheck(HubCase):
    adapter = Held

    async def test_r01_commit_failure(self):
        a = await self.agent("a")
        db = self.hub.db
        task, rid = await self.ask(a, command="review")
        def block_commit(op, arg, *rest):
            deny = op == sqlite3.SQLITE_TRANSACTION and arg == "COMMIT"
            return sqlite3.SQLITE_DENY if deny else sqlite3.SQLITE_OK
        db.set_authorizer(block_commit)
        try:
            with self.assertRaises(sqlite3.DatabaseError):
                self.hub.decide(rid, True, remember="agent")
        finally:
            db.set_authorizer(None)
        self.assertFalse((await task)[0])
        try:
            again, next_id = await self.ask(a, command="review")
            if next_id is not None:
                self.hub.decide(next_id, False)
            observed = (db.in_transaction, len(self.q("SELECT id FROM permission_rules")),
                        self.q("SELECT status FROM permission_requests WHERE id=?", rid)[0][0],
                        (await again)[0])
        finally:
            db.rollback()  # confined to the disposable database
        self.assertEqual(observed, (False, 0, "denied", False))

    async def test_r02_violation_record_failure(self):
        a = await self.agent("a")
        fake = self.fakes["a"]
        task, _ = await self.ask(a, command="review")
        self.hub.db.execute("""CREATE TEMP TRIGGER busy BEFORE INSERT ON events
                            BEGIN SELECT RAISE(ABORT,'fixture'); END""")
        try:
            with suppress(sqlite3.Error, HubError):
                await fake.emit({"type": "violation", "detail": "fixture"})
        finally:
            self.hub.db.execute("DROP TRIGGER busy")
        observed = (self.hub.agent_for_token(fake.token) is not None,
                    a in self.hub.adapters, len(self.hub.pending))
        self.hub.deny_pending("cleanup")
        await task
        self.assertEqual(observed, (False, False, 0))

    async def test_r03_shutdown_stop_failure(self):
        await self.agent("a")
        old = self.fakes["a"]
        old.fail.add("stop")
        self.hub.add_profile("claude", "other")
        moved = False
        try:
            with suppress(HubError):
                await self.hub.close()
            with suppress(HubError):
                other = Hub(self.dir, Held)
                try:
                    other.lock_provider("claude", "other")
                    moved = True
                finally:
                    await other.close()
            self.assertFalse(moved and not old.stopped, "lock moved before exit confirmation")
        finally:
            old.fail.clear()

    async def test_r04_persistence(self):
        a = await self.agent("a")
        fake = self.fakes["a"]
        await fake.emit({"type": "usage", "counts": {HUB_TOKEN: 1}})
        usage = self.q("SELECT payload_json FROM events WHERE type='usage'")
        await self.hub.stop_agent(a, reason="fixture " + HUB_TOKEN)
        self.assertEqual((any(HUB_TOKEN in row[0] for row in usage),
                          HUB_TOKEN in (self.hub.agent(a)["state_reason"] or "")), (False, False))

    async def test_r05_raw_boundaries(self):
        a = await self.agent("a")
        nested = {"type": "reasoning", "summary": ["PRIVATE_FIXTURE"]}
        await self.fakes["a"].emit({"type": "raw", "item": {
            "type": "reasoning", "summary": ["PUBLIC_FIXTURE"], "content": [nested]}})
        self.assertIn("PUBLIC_FIXTURE", self.dump())
        self.assertFalse("PRIVATE_FIXTURE" in self.dump(), "nested content reached SQLite")

    def test_r06_scalar_usage(self):
        try:
            persistable({"type": "raw", "usage": 1})
        except TypeError as exc:
            self.fail(f"scalar usage raised {exc!r}")

    async def test_r07_refund_after_pause(self):
        self.hub.db.execute("UPDATE rooms SET auto_turn_budget=1,auto_turns_left=1")
        await self.agent("a")
        sender = await self.agent("s", start=False)
        desk, _ = self.hub.create_agent(self.room, "desk", "codex", "main", kind="attached")
        a = self.fakes["a"]
        a.release["send"].clear()
        a.fail.add("send")
        await self.send(sender, ["a", "desk"], "fixture")
        await asyncio.wait_for(a.entered["send"].wait(), 2)
        self.assertFalse(self.hub.read_messages(desk)["messages"])
        a.release["send"].set()
        await until(lambda: not self.hub._delivering)
        before = tuple(self.q("SELECT auto_turns_left,paused FROM rooms")[0])
        count = len(self.hub.read_messages(desk)["messages"])
        self.assertEqual((before, count), ((1, 0), 1))

    async def test_r08_action_identity(self):
        a = await self.agent("a")
        structured = {"command": "fixture", "tag": "sample"}
        literal = json.dumps(structured, sort_keys=True)
        first, rid = await self.ask(a, command=literal)
        self.hub.decide(rid, True, remember="agent")
        self.assertTrue((await first)[0])
        second, next_id = await self.ask(a, **structured)
        if next_id is not None:
            self.hub.decide(next_id, False)
        self.assertFalse((await second)[0], "two forms shared a rule")

    async def test_r09_classification(self):
        a = await self.agent("a")
        results = []
        for tool in ("mcp__", "mcp__unqualified"):
            task, rid = await self.ask(a, tool)
            if rid is not None:
                self.hub.decide(rid, False)
            value, _ = await task
            results.append("queued" if rid else value)
        self.assertEqual(results, [False, False])

    async def test_r10_blank_settings(self):
        def factory(hub, agent):
            fake = Held(hub, agent)
            fake.expected_config = fake.report = lambda mode: {"version": " ", "": " "}
            return fake
        self.hub.adapter_factory = factory
        with self.assertRaises(HubError):
            await self.agent("blank")

    async def test_r11_upgrade_path(self):
        with tempfile.TemporaryDirectory() as home:
            with sqlite3.connect(Path(home) / "agent-room.db") as db:
                db.executescript(Path("agent_room/migrations/001_init.sql").read_text())
                db.execute("PRAGMA user_version=1")
                db.execute("INSERT INTO profiles(provider,name,config_dir) VALUES('codex','p','relative-fixture')")
            db.close()
            upgraded = Hub(home, Held)
            try:
                stored = upgraded.db.execute("SELECT config_dir FROM profiles").fetchone()[0]
                rejected = upgraded._touches_protected({"command": "note relative-fixture"})
                self.assertEqual((Path(stored).is_absolute(), rejected), (True, False))
            finally:
                await upgraded.close()

    async def test_r12_closed_api(self):
        await self.hub.close()
        with self.assertRaises(HubError):
            try:
                self.hub.create_room("late", self.dir)
            except sqlite3.ProgrammingError as exc:
                self.fail(str(exc))

    async def test_r14_start_write_failure(self):
        a = await self.agent("a", start=False)
        db = self.hub.db
        db.execute("""CREATE TEMP TRIGGER no_start BEFORE UPDATE OF state ON agents
                   WHEN new.state='starting' BEGIN SELECT RAISE(ABORT,'fixture'); END""")
        try:
            with suppress(sqlite3.Error, HubError):
                await self.hub.start_agent(a)
        finally:
            db.execute("DROP TRIGGER no_start")
        leftover = (len(self.hub.launches), len(self.hub.tokens))
        failure = None
        if a in self.hub.launches:
            try:
                await self.hub.stop_agent(a)
            except (HubError, TypeError) as exc:
                failure = type(exc).__name__
        self.assertEqual((leftover, failure), ((0, 0), None))

    async def test_r15_upgrade_metadata(self):
        with tempfile.TemporaryDirectory() as home:
            with sqlite3.connect(Path(home) / "agent-room.db") as db:
                db.executescript(Path("agent_room/migrations/001_init.sql").read_text())
                db.execute("PRAGMA user_version=1")
                db.execute("""INSERT INTO permission_rules(scope,tool,subject,decision)
                           VALUES('global','Bearer METADATA_FIXTURE','sample','deny')""")
            db.close()
            upgraded = Hub(home, Held)
            try:
                self.assertFalse("METADATA_FIXTURE" in "\n".join(upgraded.db.iterdump()))
            finally:
                await upgraded.close()

    async def test_r16_restart_while_old_delivery_waits(self):
        a = await self.agent("a")
        old = self.fakes["a"]
        old.release["send"].clear()
        old.fail.add("send")
        try:
            await self.send(None, "a", "queued")
            await asyncio.wait_for(old.entered["send"].wait(), 2)
            await self.hub.stop_agent(a)
            self.assertTrue(old.stopped)
            await self.hub.start_agent(a)
            new = self.fakes["a"]
            self.assertIsNot(new, old)
            with suppress(TimeoutError):
                await asyncio.wait_for(new.entered["send"].wait(), 0.25)
            before = len(new.turns)
        finally:
            old.release["send"].set()
            await until(lambda: not self.hub._delivering)
        self.assertEqual((before, len(new.turns)), (1, 1))

    async def test_r17_missing_decision_update(self):
        a = await self.agent("a")
        db = self.hub.db
        self.hub.add_rule("agent", a, "Bash", "review", "allow")
        db.execute("""CREATE TEMP TRIGGER skip_decision BEFORE UPDATE ON permission_requests
                   BEGIN SELECT RAISE(IGNORE); END""")
        try:
            answer = await self.answer(a, "Bash", {"command": "review"})
        finally:
            db.execute("DROP TRIGGER skip_decision")
        status = self.q("SELECT status FROM permission_requests")[0][0]
        self.assertFalse(answer[0], f"positive decision with status {status}")

    async def test_c04_mixed_steering(self):
        waiting = asyncio.Event()
        async def hold(adapter, text):
            await waiting.wait()
        self.behaviors["a"] = hold
        a = await self.agent("a")
        s = await self.agent("s", start=False)
        fake = self.fakes["a"]
        await self.send(None, "a", "first")
        await self.send(s, "a", "peer")
        await self.send(None, "a", "followup")
        self.assertEqual((len(fake.turns), len(fake.steers)), (1, 1))
        self.assertNotIn("peer", fake.steers[0])
        waiting.set()
        await until(lambda: len(fake.turns) == 2)
        self.assertIn("peer", fake.turns[1])
        self.assertEqual(len(self.hub._queued(a)), 0)

    async def test_c05_sanitized_decision_control(self):
        a = await self.agent("a")
        waiter, rid = await self.ask(a, command="review " + HUB_TOKEN)
        self.assertIsNone(self.hub.decide(rid, True, remember="agent"))
        self.assertTrue((await waiter)[0])
        self.assertFalse(self.q("SELECT id FROM permission_rules"))
        self.assertFalse(HUB_TOKEN in self.dump())

    async def test_c06_cross_provider_lock(self):
        a = await self.agent("a")
        await self.agent("b", provider="codex")
        self.hub.add_profile("claude", "alt")
        with self.assertRaises(HubError):
            self.hub.lock_provider("claude", "alt")
        await self.hub.stop_agent(a)
        self.hub.lock_provider("claude", "alt")
        self.assertEqual(self.hub.caller(self.fakes["b"].token)["provider"], "codex")
        with self.assertRaises(HubError):
            await self.hub.start_agent(a)

    async def test_c01_repeated_lifecycle(self):
        a = await self.agent("a", start=False)
        for _ in range(25):
            await self.hub.start_agent(a)
            await self.hub.stop_agent(a)
        await asyncio.sleep(0)
        self.assertFalse(self.hub.tokens or self.hub.adapters or self.hub.launches or
                         self.hub._bg or self.hub.pending or self.hub._delivering)
        self.assertFalse(hasattr(self.hub, "live_secrets") or hasattr(self.hub, "human_events"))

    async def test_c02_bound_callbacks(self):
        a = await self.agent("a")
        old = self.fakes["a"]
        await self.hub.stop_agent(a)
        await self.hub.start_agent(a)
        new = self.fakes["a"]
        await old.emit({"type": "violation", "detail": "stale"})
        await old.emit({"type": "reasoning", "text": "STALE_FIXTURE"})
        self.assertIs(self.hub.adapters[a], new)
        self.assertNotIn("STALE_FIXTURE", self.dump())
        self.assertIsNone(self.hub.agent_for_token(old.token))

    async def test_c03_malformed_names(self):
        for field in ("type", "method", "sessionUpdate"):
            for item in ([], {}, None, 3):
                self.assertIsNone(persistable({"type": "raw", "event": {field: item}}))


class RoomCheck(ServerCase):
    async def test_r13_room_policy(self):
        a = await self.agent("a")
        desk, _ = self.hub.create_agent(self.room, "desk", "codex", "main", kind="attached")
        tool = "mcp__room__send_message"
        plain = {"to": ["desk"], "text": "plain"}
        await self.fakes["a"].call("send_message", **plain)
        self.assertEqual(len(self.hub.read_messages(desk)["messages"]), 1)
        self.hub.add_rule("agent", a, tool, json.dumps(plain, sort_keys=True), "deny")
        counts = []
        for args in (plain, {**plain, "text": "fixture " + self.dir}):
            self.assertFalse((await self.answer(a, tool, args))[0])
            try:
                await self.fakes["a"].call("send_message", **args)
            except RuntimeError as exc:
                self.assertRegex(str(exc), "protected|storage|denied|rule")
            counts.append(len(self.hub.read_messages(desk)["messages"]))
        self.assertEqual(counts, [0, 0])


if __name__ == "__main__":
    unittest.main(verbosity=2)
```

</details>
