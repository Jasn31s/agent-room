# Agent Room M2 functional verification

**HOLD for simulated adapters at [`8fcdf4e`](https://github.com/smalllimez-oss/agent-room/tree/8fcdf4e153b6eec0531821068cce1567e71f5a2a).** All 42 shipped M2 test methods passed on both required SQLite versions. Independent simulations still showed a rejected message marked delivered, conversation history inserted into a new answer, and a malformed JSON-RPC response leaving completed work queued. These failures break the delivery and resume guarantees in AC-4 and AC-6. They are reproducible without a vendor binary.

I tested the clean code commit `8fcdf4e153b6eec0531821068cce1567e71f5a2a` in a detached worktree. The named development branch `claude/loving-bell-ttkwly` pointed to [`af944004eb9dbaeab8aff3fd63abd309440f05d7`](https://github.com/smalllimez-oss/agent-room/commit/af944004eb9dbaeab8aff3fd63abd309440f05d7), its direct child. That commit adds only [M2_IMPLEMENTATION.md](M2_IMPLEMENTATION.md). I used [M2_PLAN.md](M2_PLAN.md), [M1_FOLLOWUP.md](M1_FOLLOWUP.md) and [ARCHITECTURE.md](../ARCHITECTURE.md) §§3, 4, 7, 9 and 10.2. This audit adds only this report.

## Material findings

### B1 · ACP treats unrelated updates as delivery acknowledgements

**AC-4 fails.** The adapter uses one `updated` future for the most recent send. Any named `session/update` resolves it. The handler does not check `sessionId` or establish which outstanding prompt owns the update. Once `send` returns, the hub marks the message delivered. A later rejection of that request cannot reverse the mark. See [acp.py L73–101](../../agent_room/adapters/acp.py#L73-L101), [L123–135](../../agent_room/adapters/acp.py#L123-L135) and [hub.py L1100–1124](../../agent_room/hub.py#L1100-L1124).

| Synthetic sequence | Expected | Observed on both runtimes |
|---|---|---|
| Session `sess_demo` sends a prompt. A message chunk for `elsewhere` arrives, then the fake rejects the actual prompt with `-32602`. | One queued row and no agent reply | One delivered row and a chat reply containing `OTHER` |
| Prompt 4 receives `A`. A human steers with prompt 5. The first turn continues with `B`. The fake rejects 5 while 4 is still open. | 4 delivered, 5 queued until idle | Both delivered, even after rejection. Completing 4 did not cause a retry. |

Removing the unrelated chunk kept the rejected message queued in each control. Completing 4 in the steer control produced a fresh request 6 carrying the second human message. The implementation report flags the ambiguity of overlapping prompts. The simulated rejection shows that the second message can be lost. A wrong-session notification also reproduces the problem **without** overlap. The [vendored schema](../../tests/fixtures/acp/schema.json#L3927-L3955) identifies which session owns an update.

Require a matching session before accepting an update or using its content. During overlap, require evidence specific to the second request or leave the steer queued for idle. If acceptance remains uncertain, end the launch as §3 requires.

### B2 · ACP resume inserts old text into the next answer

**AC-6 fails.** The [ACP schema at L5687](../../tests/fixtures/acp/schema.json#L5687) says `session/load` should stream the conversation history. The [resume scenario](../../tests/fixtures/acp/resume.jsonl) sends none. I saved a first reply `OLD`, closed and reopened the hub, explicitly resumed, and replayed user and agent chunks before the load response. The first fresh turn returned `NEW`. The database contained **`["OLD", "OLDNEW"]`**. Without replay it contained `["OLD", "NEW"]`. Both deliveries were marked delivered in each run.

[The load path](../../agent_room/adapters/acp.py#L54-L63) and [chunk handler](../../agent_room/adapters/acp.py#L123-L135) share the same reply buffer. The adapter collects historical chunks during startup and [flushes them with the next prompt](../../agent_room/adapters/acp.py#L91-L101). Separate replay from active-turn output. Retest with history, multiple turns and a real hub close/reopen against the fake.

### B3 · Malformed JSON-RPC consumes the eventual answer

**AC-4 and AC-6 fail.** I inserted `{"jsonrpc":"2.0","id":<pending id>}` before an otherwise unchanged successful turn. There was no `result` or `error`. [JsonRpc.feed](../../agent_room/adapters/jsonrpc.py#L47-L65) converted this object into `RpcError(None, "no result")`. [Codex](../../agent_room/adapters/codex.py#L77-L86) and [ACP](../../agent_room/adapters/acp.py#L78-L101) interpreted it as definite refusal. The fake then sent the genuine response and completed the turn. A final unsupported request received `-32601`, confirming that the reader had processed the stream.

| Provider | Control with valid response | With id-only object first |
|---|---|---|
| Codex | Delivered, one reply | Queued, one reply already stored |
| ACP | Delivered, one reply | Queued, no reply stored |

The launch remained usable after the malformed response. The next opportunity can repeat already processed work. This case needs no hub crash or failed database write. Conversely, a Codex `turn/start` response containing only `result: {}` left the row delivered and the agent running with no turn ID.

Validate the envelope and the method's minimum successful response. A malformed object should leave the request pending for a valid answer, or cause an uncertain exit. A well-formed error before acceptance should still keep the delivery queued.

## Secondary findings

* **Line length affects behavior (AC-6).** [Child._read](../../agent_room/adapters/process.py#L52-L65) splits on newlines before checking the length of the residual buffer. A line that crosses 1 MiB in the chunk containing its newline can still reach the adapter. A padded Claude `result` of 1,048,577 or 1,048,676 bytes produced a spurious `PADDED` chat row before `FINAL` on both runtimes. Exactly 1,048,576 bytes also passed as intended. At 1,114,113 bytes only `FINAL` survived. The hub remained responsive. This is a bounded parsing defect. Check completed line lengths as well as partial ones. [The existing oversized test](../../tests/m2_contract.py#L384-L391) only checks for a later chat row.
* **Early Codex interrupt can be lost.** I delayed the first `turn/start` reply by 0.6 s. The hub had already recorded `running`. Calling [interrupt](../../agent_room/adapters/codex.py#L88-L91) returned without sending anything, and the fake still waited for `turn/interrupt` after the ID arrived. A second interrupt succeeded. [The stock test](../../tests/m2_contract.py#L320-L343) waits for fake progress, which can precede adapter receipt. I observed incidental Codex interrupt polling failures under concurrent mutation load. I excluded these from mutation attribution. Synchronize the test on the turn ID and handle or explicitly report a too-early interrupt before exposing the UI.
* **Codex permissions have an audit gap (AC-5).** The three discretionary routes reached the broker in both directions. [The fourth](../../agent_room/adapters/codex.py#L153-L154) always returns an empty grant with no broker call or `permission_requests` row. The wire result agrees with §9, which prohibits granting that request in V1. AC-5 asks for all four routes to reach the broker, so I mark this partial. Record the automatic denial or explicitly narrow AC-5. No broader permission was granted.

## Deferred scope

No vendor binaries, provider accounts, remote provider calls, live schema generation, Mac sandboxes or tier 3 checks were used. Hand-written fixtures cannot establish vendor compatibility. ACP pins protocol 1. The `agy` build remains unknown. Process cleanup covers the direct child. The M1 at-least-once and storage durability limits remain. Nothing here authorizes live execution or provides security sign-off.

## Acceptance evidence by criterion

| Criteria | Independent evidence |
|---|---|
| AC-1, AC-2, AC-11 | The factory resolved paths under `tests/fakes/` and refused `claude`, `codex`, `agy`, PATH names, relative paths, escapes and symlinks before spawn. The environment tests read back `PATH`, scratch `HOME`, launch token and the applicable config variable. As disclosed in D8, a nonempty profile config path wins over the scratch fallback. All test profiles used disposable paths. |
| AC-3 | All nine provider/mode pairs passed argv, handshake and forbidden-value checks. Claude used `manual` or `acceptEdits`, Codex used on-request with user review and read-only or workspace-write, and ACP advertised empty capabilities and selected `plan`, `default` or `accept-edits`. The fakes rejected intentionally wrong messages. |
| AC-4, AC-6, partial | Concurrent and repeated stops, a child ignoring TERM, retry after cancelled stop, crash, stale callbacks, missing or mismatched settings, warning plus refusal on version drift, and the scripted interrupts passed. I blocked six handshake replies and cancelled each waiting start. The process disappeared, the database confirmed exit, and no launch or token remained in each case. The reported 22 iterations are 4 Claude, 8 Codex and 10 ACP scenario positions. They include provenance and already-finished starts, so they do not establish cancellation at every distinct await. |
| AC-4, independent controls | Stopping each provider after receipt but before acknowledgement restored the peer turn credit and preserved the queue. Explicit restart delivered once and spent one credit. Claude and Codex accepted a human steer while a peer waited for idle. A wrong Claude UUID timed out with the message queued. ACP accepted a response without prior chunks. RPC cancellation discarded a late answer, preserved an unrelated call and closed outstanding work on exit. |
| AC-5, partial | Claude MCP gate allow and deny passed. Codex command, file change and elicitation decisions, empty permissions grant and unsupported-method error matched the scripts. ACP selected one-shot options, rejected an always-only allow and cancelled a waiting approval on interrupt. |
| AC-7 | Database checks passed for numeric usage, redacted text, Codex summary only, classified tool fields and dropped thought, reasoning content, signature and fixture canaries. Read-only completed edits led to refusal for all three providers. |
| AC-8 | Simulated Claude and Codex exchanged six ordered chat messages over the loopback MCP HTTP transport. A command waited for a human allow, a push received a deny, no delivery stayed queued, and both child PIDs were gone after close. Reopening started nothing and left no pending approval. |
| AC-9, AC-10 | Counts and mutation evidence follow. |

I reviewed spawns and network calls in the diff from `e43033f`. The adapters call [Child.start](../../agent_room/adapters/process.py#L33-L40) with the Python interpreter and a gated script. Other new starts use Python for a fake, echo process or inline probe. [The scenario helper](../../tests/fakes/_scenario.py#L102-L112) calls the supplied MCP endpoint using [`trust_env=False`](../../agent_room/fake.py#L15-L22). [The server](../../agent_room/server.py#L138-L149) binds to `127.0.0.1`. External-looking strings in the gate and classification cases are test data.

The 20 JSONL scenarios declare hand-written provenance. I verified the ACP schema SHA-256 `20733502ca057586f264ace225f4ce8145fbf2ad7eeef7634cdd09bc86223fd2`. The locked environment already includes `jsonschema`. I expanded all seven ACP scenarios for each mode with representative IDs, cwd, text, URL and synthetic bearer values. All 135 send/receive instances passed Draft 2020-12 envelope validation and the applicable method-specific checks for parameters and successful results. Both added history chunk types validated separately. This checks message shapes. It cannot check ordering or ownership.

## Regression counts at the code revision

Linux x86-64, uv 0.13.9, `uv sync --locked`, fresh processes with disposable homes and temporary directories. The primary runtime used CPython **3.12.14** and SQLite **3.53.1**. The report used Python 3.12.13. For comparison I built CPython **3.12.3** from the upstream tag, linked to Debian SQLite **3.46.1**, and ran the suites with `-X dev -W error::ResourceWarning`. I verified both SQLite versions in fresh child interpreters. The plan specifies CPython 3.12 and the two SQLite versions.

Both runs gave the same counts. There were **no assertion failures or skips** in these suites and no ResourceWarnings in the comparison logs. Subtests do not add to the method count.

| Suite | Run | Passed | Errors | Exit |
|---|---:|---:|---:|---:|
| `unittest discover -s tests -t .` | 18 | 18 | 0 | 0 |
| `tests.audit_m1` | 42 | 42 | 0 | 0 |
| `tests.remediation_m1` | 25 | 25 | 0 | 0 |
| `tests.reverification_m1` | 23 | 21 | 2 | 1 |
| `tests.remediation2_m1` | 56 | 56 | 0 | 0 |
| `tests.audit_m1_round2` | 26 | 18 | 8 | 1 |
| `tests.remediation3_m1` | 52 | 52 | 0 | 0 |
| `tests.remediation4_m1` | 3 | 3 | 0 | 0 |
| **M1** | **245** | **235** | **10** | |
| `tests.m2_gate` | 11 | 11 | 0 | 0 |
| `tests.m2_process` | 10 | 10 | 0 | 0 |
| `tests.m2_contract` | 20 | 20 | 0 | 0 |
| `tests.m2_e2e` | 1 | 1 | 0 | 0 |
| **M2** | **42** | **42** | **0** | |
| **Combined per runtime** | **287** | **277** | **10** | |

I compared the ten error IDs with [`SUPERSEDED`](../../tests/superseded.py). R11 and R15 could not open `001_init.sql`. The eight `Upgrade` cases raised `sqlite3.OperationalError` for missing table `profiles`. All and only those ten matched. `tests.superseded` exited 0 after rerunning 91 methods. The replacement refusal suite and all three M1 follow-up regressions passed. These counts exclude duplicate controls and the independent probes below.

### Mutation evidence

`tests.audit_mutations` exited 0 on both runtimes. I counted nonzero results for all ten labels, since the process exit alone does not establish detection. M1–M7 gave `13, 1, 2, 6, 1, 1, 2` failures or errors and P1–P3 gave `2, 1, 2`. Each P control failed once. The logs include polling failures for M3 and M4 alongside other evidence. No baseline mutation needed a whole-suite timeout.

I checked all 281 unique fragments for exactly one source match, compiled each mutated Python source and applied the SQL variants to fresh in-memory databases. I exercised all **48 M2 labels** using [the repository runner](../../tests/remediation_mutations.py#L452-L515) in separate processes. I ran all twelve suites for the unmutated control on each runtime and chose affected suites for the mutations. This independently verifies detection, with less coverage than replaying every one of the 576 label/suite pairs per runtime. I did not rerun the earlier 233 remediation labels dynamically. I discarded overlapping comparison logs for `SCa` and `SAa` and repeated those runs separately.

| Strongest relevant evidence per M2 label | Count per runtime | Labels |
|---|---:|---|
| Direct unittest assertion failure, possibly alongside errors | 32 | `G1a–G1e G2 G3a–G3c FCa FCc FXa FXd FAb FAc FAd MCa MCd MXa MXb MAb ACa AXa–AXe AAa SPc PXa PAa PSa` |
| Test exception without a direct assertion | 8 | `FCb FXb FXc FAa MCb MCc MAa SPb` |
| Poll expired inside a completed suite | 7 | `AAb SXa SCa SAa VCa VXa VAa` |
| Only the runner's 60-second deadline | 1 | `SPa` |

**48 detected, 0 survivors, 0 runner errors in the final selected runs.** All twelve control suites reported zero unexpected failures, after the ten exclusions. Of the eight labels caught through test exceptions, six stopped during startup, one caused a fake to exit during interrupt and one cancelled a spawn. The seven polling outcomes are `AssertionError: condition not met in time` from [`until`](../../tests/util.py#L15-L20). They check missing cancellation, missing uncertain exits and missing read-only refusals indirectly. The runner counts failed subtest IDs against a denominator of methods. For example, `FCa` produced `22/20` in the contract suite.

**SPa removes `proc.kill()`.** Both `m2_process` and `m2_contract` hung for 60 seconds each. The runner treats `hung` as detection. I also ran the unmodified `python -m tests.remediation_mutations SPa` on the primary runtime. It reported exactly those two hangs, zero unexpected failures in the other ten suites, one detection and exit 0. The unmutated process test asserts that a child ignoring TERM disappears with return code `-9`. In a separate deterministic check, I made the first process wait raise `TimeoutError` and recorded the calls. The original called terminate → wait → kill → wait. SPa called terminate → wait → wait. This confirms why the mutant stalled without converting its stock result into an assertion pass.

## Reproduction

Use a clean checkout of `8fcdf4e` with each CPython 3.12 build, an empty scratch home and a separate locked environment. Run from the repository root. For the comparison regression commands add `-X dev -W error::ResourceWarning` before `-m`. Check both nonzero suite exits against the table.

```bash
git rev-parse HEAD
git diff --name-status 8fcdf4e af94400
uv sync --locked --python python3.12
py=.venv/bin/python
scratch=$(mktemp -d "$PWD/../m2-audit.XXXXXXXX")
mkdir "$scratch/home" "$scratch/tmp"
export HOME="$scratch/home" TMPDIR="$scratch/tmp"
"$py" -c 'import sys, sqlite3; print(sys.version, sqlite3.sqlite_version)'
"$py" -m unittest discover -s tests -t .
for s in audit_m1 remediation_m1 reverification_m1 remediation2_m1 audit_m1_round2 \
         remediation3_m1 remediation4_m1 m2_gate m2_process m2_contract m2_e2e
do
  "$py" -m unittest -v "tests.$s"
  echo "$s exit $?"
done
"$py" -m tests.superseded
"$py" -m tests.audit_mutations
labels=$("$py" -c 'from tests.remediation_mutations import CASES; print(*(r[0] for r in CASES[-48:]))')
# Full matrix command from the implementation report
MUTATION_JOBS=3 "$py" -m tests.remediation_mutations $labels
```

To reproduce the targeted analysis, use `python -m tests.remediation_mutations --suite LABEL SUITE` with the locked interpreter. Run label `-` for each key of `SUITES`. For the 48 labels use `m2_gate` for G, `m2_process` for SP, and `m2_contract` for the rest. Also run `SPa` against `m2_contract` and `PSa` against `original`. Apply a 60-second subprocess deadline, with a separate process group per run to clean up stalled fakes. I recorded `unittest.TestResult.failures` and `.errors` at `stopTest` so each failure could be attributed by ID and traceback. The following command prints the evidence for one completed suite.

```bash
"$py" - SCa m2_contract <<'PY'
import sys, unittest
from tests.remediation_mutations import run_suite
class Trace(unittest.TestResult):
    def stopTest(self, test):
        for label, entries in (("failure", self.failures), ("error", self.errors)):
            for case, trace in entries:
                if case is test or getattr(case, "test_case", None) is test:
                    print(label, case.id(), trace.strip().splitlines()[-1][:150])
        super().stopTest(test)
unittest.TestResult = Trace
run_suite(*sys.argv[1:])
PY
```

### Independent delivery regressions

Run this block from the code checkout. It uses the shipped fake scripts and a local database. Both runtimes produced four failing methods with five assertion failures, including the two provider subtests in `test_rpc`. The `audit/ping` exchange is a synchronization point. The fake requires an unsupported-method response after the preceding messages.

For the passing controls, remove the replay insertion, `chunk("OTHER", "elsewhere")`, `chunk("B")` and the `early` argument from the four corresponding scenarios. All four control methods passed on both runtimes.

```bash
"$py" - <<'PY'
import asyncio, unittest
from tests.m2_util import M2Case, write_scenario
from tests.util import until
from agent_room.hub import Hub
from agent_room.server import serve

def chunk(text, sid="sess_demo", kind="agent_message_chunk"):
    update = {"sessionUpdate": kind, "content": {"type": "text", "text": text}}
    return {"send": {"jsonrpc": "2.0", "method": "session/update",
                     "params": {"sessionId": sid, "update": update}}}

prompt = ("turn", 0, 1)
end = {"send": {"jsonrpc": "2.0", "id": 4, "result": {"stopReason": "end_turn"}}}
reject = ("refuse", 1, None)

ping = {"send": {"jsonrpc": "2.0", "id": 99, "method": "audit/ping", "params": {}}}
pong = {"recv": {"jsonrpc": "2.0", "id": 99, "error": {"code": -32601, "message": "*"}}}

class Check(M2Case):
    def rows(self, i):
        states = self.q("SELECT state FROM deliveries WHERE agent_id=? ORDER BY message_id", i)
        texts = self.q("SELECT body FROM messages WHERE sender_agent_id=? AND kind='chat' ORDER BY id", i)
        return [r[0] for r in states], [r[0] for r in texts]

    async def finish(self, i):
        await until(lambda: self.failures(i) or (self.report(i)["done"] == self.steps(i)
                    and self.state(i) == "idle" and self.hub.launches[i].delivery.done()))
        self.assertEqual(self.failures(i), [])
        return self.rows(i)

    async def test_load(self):
        i = await self.launch("a", "antigravity", prompt, chunk("OLD"), end)
        await self.hub.post(self.room, None, "a", "one")
        self.assertEqual(await self.finish(i), (["delivered"], ["OLD"]))
        await self.hub.close()
        self.server.should_exit = True
        await asyncio.wait_for(self.server_task, 10)
        self.hub = Hub(self.dir, self.make)
        self.server, self.server_task = await serve(self.hub)
        self.assertFalse(self.hub.launches)
        steps = self.script(i, prompt, chunk("NEW"), end)
        n = next(j for j, s in enumerate(steps) if s.get("recv", {}).get("method") == "session/load")
        steps[n+1:n+1] = [chunk("one", kind="user_message_chunk"), chunk("OLD")]
        write_scenario(self.home(i), steps)
        await self.hub.start_agent(i)
        self.assertEqual(self.rows(i)[1], ["OLD"])
        await self.hub.post(self.room, None, "a", "two")
        self.assertEqual(await self.finish(i), (["delivered"] * 2, ["OLD", "NEW"]))

    async def test_session(self):
        i = await self.launch("a", "antigravity", prompt, chunk("OTHER", "elsewhere"), reject)
        await self.hub.post(self.room, None, "a", "one")
        self.assertEqual(await self.finish(i), (["queued"], []))

    async def test_steer(self):
        i = await self.launch("a", "antigravity", prompt, chunk("A"), prompt, chunk("B"),
                              {"sleep": 0.2}, reject, ping, pong)
        await self.hub.post(self.room, None, "a", "one")
        await until(lambda: self.rows(i)[0] == ["delivered"])
        self.assertEqual(self.state(i), "running")
        await self.hub.post(self.room, None, "a", "two")
        await until(lambda: self.report(i)["done"] == self.steps(i) and self.hub.launches[i].delivery.done())
        self.assertEqual(self.failures(i), [])
        self.assertEqual(self.state(i), "running")
        self.assertEqual(self.rows(i)[0], ["delivered", "queued"])

    async def test_rpc(self):
        for p in ("codex", "antigravity"):
            with self.subTest(provider=p):
                name = p[:2]
                early = {"send": {"id": "$id", "jsonrpc": "2.0"}}
                i = await self.launch(name, p, prompt, early, {"sleep": 0.2}, ("turn", 1, None), ping, pong)
                await self.hub.post(self.room, None, name, "one")
                states, texts = await self.finish(i)
                await self.hub.stop_agent(i)
                self.assertEqual((states, len(texts)), (["delivered"], 1))

unittest.main(verbosity=2)
PY
```

### Retest for acceptance

Require correct session ownership, a refused steer that remains available for retry, clean replies after history replay and correct handling of malformed or uncertain acknowledgements. Add an observable oversized-line check, stabilize interrupt timing and resolve the AC-5 logging discrepancy. Repeat the regressions and mutation checks on both SQLite versions. The simulated scope can be decided without live access.
