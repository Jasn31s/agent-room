# Agent Room M2 independent reverification, round 2

**HOLD at [`502fd61`](https://github.com/smalllimez-oss/agent-room/tree/502fd610876235806c1d9c3d8ae4bad6e5eea8bd) for simulated adapters.** The five previous failures are fixed in their original reproductions. All 55 M2 methods, including the 12 regressions, passed on both required SQLite versions. Two additional cases still violate the acceptance contract.

- **AC-6** — an old Codex completion retires the live turn, publishes its buffered reply early and prevents interruption.
- **AC-4** — an unusable ACP chunk can acknowledge a prompt that the fake then explicitly refuses. The delivery remains missing from the retry queue after a hub restart.

I read [M2_REMEDIATION_2.md](https://github.com/smalllimez-oss/agent-room/blob/d4cb0b231319de0809c584be58b430fb22cb693b/M2_REMEDIATION_2.md) in full and used the [M2 criteria](https://github.com/smalllimez-oss/agent-room/blob/502fd610876235806c1d9c3d8ae4bad6e5eea8bd/M2_PLAN.md#L72-L97), [adapter contract](https://github.com/smalllimez-oss/agent-room/blob/502fd610876235806c1d9c3d8ae4bad6e5eea8bd/ARCHITECTURE.md#L142-L186) and [previous audit](M2_REVERIFICATION.md). The tested code is `502fd610876235806c1d9c3d8ae4bad6e5eea8bd`. The tip of `claude/loving-bell-ttkwly`, `d4cb0b231319de0809c584be58b430fb22cb693b`, is its direct child and changes only the report and a README link. This document is the only addition to `audit/m2-independent` over `b1960e676a7e82541b650eafc8a135e8ec98f6a4`. Source links point to the tested revision.

## Material blockers

### AC-6 · A stale completion ends the wrong Codex turn

I completed `t1` normally, waited for idle, then started `t2` in the same thread. I required a delivered second message and a running agent. The fake checked a `turn/steer` containing `expectedTurnId: "t2"` before emitting a buffered `agentMessage` for `t2`. The only difference between the two scripts was an extra `turn/completed` naming the already completed `t1`. A subsequent ping and reply confirmed the reader had handled the frames. No `t2` completion had been sent.

| Observation before interrupt | Control | With old `t1` completion |
|---|---|---|
| Current turn | `t2` | `None` |
| `t2` in the retired set | No | **Yes** |
| Hub state | `running` | **`idle`** |
| Agent chat already published | None | **`SECOND`**, the buffered `t2` reply |
| Interrupt outcome | Fake received `turn/interrupt` for `t2` and acknowledged it | **`RuntimeError`** reporting no running turn |

The stale case failed by direct assertion in three runs per runtime. The control published `SECOND` once, after the matching completion. This is a functional failure within one launch. Launch fencing and a future UI cannot correct it.

[`CodexAdapter._notification`](https://github.com/smalllimez-oss/agent-room/blob/502fd610876235806c1d9c3d8ae4bad6e5eea8bd/agent_room/adapters/codex.py#L113-L135) adds both `self.turn_id` and the reported ID to `finished`. It then unconditionally clears the active ID and reply, publishes the reply and emits idle. The new [retired-ID guard](https://github.com/smalllimez-oss/agent-room/blob/502fd610876235806c1d9c3d8ae4bad6e5eea8bd/agent_room/adapters/codex.py#L84-L96) prevents resurrection but cannot distinguish a wrongly retired ID. The [shipped test](https://github.com/smalllimez-oss/agent-room/blob/502fd610876235806c1d9c3d8ae4bad6e5eea8bd/tests/m2_remediation.py#L200-L227) covers completion **before** the next turn starts. This probe places a duplicate completion **after** the next turn starts.

**Retest requirement.** A completion for an older ID must leave the newer turn, buffered reply and running state intact. Confirm that a real completion of the current turn still publishes once, that a completion read before a delayed start response stays retired, and that interrupt targets the current ID.

### AC-4 · Malformed ACP content can remove a refused message from the queue

I sent a same-session `agent_message_chunk` as the only possible evidence before a JSON-RPC `-32602` refusal of prompt 4. I checked the update parameters against the pinned `SessionNotification` definition. All three malformed variants below fail that definition. An ordinary text chunk passes it.

| Chunk `content` | Expected after refusal | Observed, separate writes 300 ms apart | Observed, one write |
|---|---|---|---|
| `{}` | Queued | Queued | Queued |
| `{"type":"text"}` with no `text` | Queued | **Delivered** | **Delivered** |
| `{"type":""}` | Queued | **Delivered** | **Delivered** |

No reply was stored. Each grouping and payload gave the same result in three runs per runtime. SQLite retained these states after stop. In a separate hub restart and retry check on both runtimes the control had `FIRST` queued and the resumed fake received it. For each failing case the queue was empty. After another post, the resumed fake matched an envelope containing only `SECOND`. The rejected `FIRST` was skipped. This is durable delivery loss, independent of timing.

The [pinned text variant](https://github.com/smalllimez-oss/agent-room/blob/502fd610876235806c1d9c3d8ae4bad6e5eea8bd/tests/fixtures/acp/schema.json#L615-L634) requires [a string `text` field](https://github.com/smalllimez-oss/agent-room/blob/502fd610876235806c1d9c3d8ae4bad6e5eea8bd/tests/fixtures/acp/schema.json#L750-L778). [`usable`](https://github.com/smalllimez-oss/agent-room/blob/502fd610876235806c1d9c3d8ae4bad6e5eea8bd/agent_room/adapters/acp.py#L26-L32) accepts any string as a chunk type. [The handler](https://github.com/smalllimez-oss/agent-room/blob/502fd610876235806c1d9c3d8ae4bad6e5eea8bd/agent_room/adapters/acp.py#L147-L156) resolves the acknowledgement before checking the text. [`send`](https://github.com/smalllimez-oss/agent-room/blob/502fd610876235806c1d9c3d8ae4bad6e5eea8bd/agent_room/adapters/acp.py#L97-L106) returns success and [the hub](https://github.com/smalllimez-oss/agent-room/blob/502fd610876235806c1d9c3d8ae4bad6e5eea8bd/agent_room/hub.py#L1099-L1124) records delivery.

The remediation report explicitly limits schema checking. The blocker is the observed loss of a refused message. Full runtime schema validation is not a prerequisite. Require usable evidence for the advertised content kind before acknowledging. With only malformed output, wait for a valid answer, preserve the queue on refusal and end an uncertain launch on timeout.

## Previous findings and regression results

I extracted the three original probe methods verbatim from `b1960e6:M2_REVERIFICATION.md` and ran them on the untouched old and corrected sources. Both runtimes reproduced the five old direct failures. The corrected code passed three consecutive runs per runtime.

| Original case | `3375b2a` | `502fd61` |
|---|---|---|
| Refusal followed by adjacent late text | Delivered and posted `LATE` | Queued, no chat |
| Fast Codex completion followed by an unnamed turn | Interrupt reached completed `t1` | No current ID, early interrupt refused. The regression also verified a later interrupt reached named `t2` |
| ACP chunk with no `content`, then refusal | Delivered | Queued, idle |
| Empty ACP `stopReason` | Delivered | Queued, stopped |
| Empty Codex turn ID | Delivered | Queued, stopped |

I separately copied only [the corrected regression file](https://github.com/smalllimez-oss/agent-room/blob/502fd610876235806c1d9c3d8ae4bad6e5eea8bd/tests/m2_remediation.py) into a detached `3375b2a` checkout. SHA-256 matched in both checkouts, `c4023be0157e147eeb7f961f174ab99b1eb2ab1bfaaee7966aec396cb87ab59d`.

| Same 12 methods on each runtime | Passed methods | Failed methods | Failed subtests | Exit |
|---|---:|---:|---:|---:|
| `3375b2a` | 9 | 3 | 6 | 1 |
| `502fd61` | 12 | 0 | 0 | 0 |

The sixth old failure is the added `EARLY`, success, `LATE` case. Old code stored `EARLYLATE` in the combined write. Corrected code kept only `EARLY` in both groupings. All six old failures were direct assertions. The new line-length test waits for `FINAL` in SQLite. It passed ten additional repetitions per runtime.

## Functional acceptance on both runtimes

I ran the suites in separate processes on Linux x86-64 with uv's locked dependencies, scratch homes and temporary directories. The interpreters reported the same SQLite versions in fresh children using an empty environment. The primary CPython was 3.12.14, one patch newer than the report's 3.12.13. The comparison build was CPython 3.12.3 linked to Debian SQLite 3.46.1. I used `-X dev -W error::ResourceWarning` for comparison functional runs.

| Suite group | CPython 3.12.14 / SQLite 3.53.1 | CPython 3.12.3 / SQLite 3.46.1 |
|---|---|---|
| M1, eight suites | 245 run, 235 passed, 10 superseded errors | 245 run, 235 passed, 10 superseded errors |
| M2 gate, process, contract, end to end | 11 + 11 + 20 + 1 passed | 11 + 11 + 20 + 1 passed |
| Twelve suites | 288 run, 278 passed, 10 errors | 288 run, 278 passed, 10 errors |
| M2 remediation | 12/12 passed | 12/12 passed |
| **All thirteen suites** | **300 run, 290 passed, 10 errors** | **300 run, 290 passed, 10 errors** |

The eight M1 method counts in command order were `18, 42, 25, 23, 56, 26, 52, 3`. Only `reverification_m1` and `audit_m1_round2` exited 1, with two errors opening the old migration file and eight missing `profiles` table errors respectively. Their ten IDs matched [`SUPERSEDED`](https://github.com/smalllimez-oss/agent-room/blob/502fd610876235806c1d9c3d8ae4bad6e5eea8bd/tests/superseded.py#L21-L36) exactly. No skips, unexpected failures or ResourceWarnings appeared in these corrected suites. Subtests, reruns, mutations and independent probes are excluded from the 300.

| AC | Decision | Evidence |
|---|---|---|
| 1 | Pass | The [simulated path gate](https://github.com/smalllimez-oss/agent-room/blob/502fd610876235806c1d9c3d8ae4bad6e5eea8bd/agent_room/adapters/__init__.py#L22-L52) and tests rejected bare names, PATH lookup, outside paths, escaping symlinks and traversal before launch. |
| 2 | Pass | The fake child received only PATH, scratch HOME, the synthetic room token and the applicable configuration path. Parent key and proxy canaries were excluded. |
| 3 | Pass | All nine provider/mode handshakes and forbidden-value checks passed. Fixture pins remain Claude Code 2.1.347, Codex 0.177.4 and ACP protocol 1. |
| 4 | **Fail** | Ordinary delivery and lifecycle controls passed. The ACP refusal above still leaves the row delivered without usable evidence. |
| 5 | Pass | Claude's MCP gate, all four Codex routes and ACP one-shot choices passed. Two further Codex permissions requests returned empty grants and both built-in denials survived restart. |
| 6 | **Fail** | The older Codex completion clears the active ID and prevents interruption of the newer turn. Ordinary interrupt, restart, crash, line-size and version-mismatch cases passed. |
| 7 | Pass | Storage allowlist, Codex summaries, private thought exclusion, tool classification and canary assertions passed. |
| 8 | Pass | [The simulated MCP HTTP exchange](https://github.com/smalllimez-oss/agent-room/blob/502fd610876235806c1d9c3d8ae4bad6e5eea8bd/tests/m2_e2e.py) checked six ordered chat messages, a blocked then allowed command, a refused push, an empty queue, both processes gone and no automatic relaunch. |
| 9 | Pass | The M1 baseline matched. `tests.superseded` and `tests.audit_mutations` exited 0. M1–M7 gave `13, 1, 2, 6, 1, 1, 2` failures or errors. P1–P3 gave `2, 1, 2`. Each P control failed once. |
| 10 | Pass for detection | All M2 labels were detected in the targeted runs described below. |
| 11 | Pass | No spawn or network path changed. Adapters use Python and gated scripts. [The hub](https://github.com/smalllimez-oss/agent-room/blob/502fd610876235806c1d9c3d8ae4bad6e5eea8bd/agent_room/server.py#L138-L149) binds to loopback and [MCP](https://github.com/smalllimez-oss/agent-room/blob/502fd610876235806c1d9c3d8ae4bad6e5eea8bd/agent_room/fake.py#L15-L22) ignores proxy settings. I used synthetic fixtures only and kept live execution disabled. |

### Additional AC-4 and AC-6 checks

- **Lifecycle.** I held six handshake replies across the three fakes, verified startup was still pending, cancelled it, retried stop and observed the PID gone, confirmed exit, no token and no launch. Stopping before acknowledgement preserved a peer message and refunded its turn credit on all three providers. Explicit restart delivered it once and charged one credit. The stock 22 scenario positions and these six holds do not exhaust every possible await.
- **RPC ordering.** With two calls of the same method and two unrelated calls, an ID-only response left the method waiting. A valid result for one call left the other pending. The final error ended the wait before either caller resumed. Late responses, cancellation and close left both maps empty. A malformed error with a boolean code and no valid follow-up led both adapters to stop with the message queued at a shortened 0.5 s acknowledgement deadline.
- **Turn ownership.** A Codex completion before a delayed start reply, followed by a late start notification for that same completed ID, stayed retired in both write groupings. An ACP tool completion counted once before the terminal answer and zero times after success or refusal. The shipped late-text regression checks a zero tool count without sending an actual tool frame. The extra check supplied one.
- **History and delivery.** I verified old text and a completed edit replayed after the ACP load response stayed out of the next reply and tool log. A peer message followed by two human messages waited during a running prompt and arrived in order as one fresh prompt after idle, costing one peer credit. Claude and Codex accepted an in-turn human steer while a peer waited.
- **Fixtures and framing.** All 135 expanded ACP message instances across three modes passed the pinned envelope and applicable parameter or result checks. A 1,048,576-byte Claude result passed. At 1,048,577, 1,048,676 and 1,114,113 bytes the reader dropped the oversized line and retained the next valid result.

### AC-10 mutation evidence

I verified 298 distinct catalogue labels, one match per source fragment, successful compilation of the Python variants and application of the SQL variants to in-memory databases. I ran all 13 unmutated control suites and exercised all 65 M2 mutations on both runtimes. All controls reported zero unexpected failures after the specified exclusions. The earlier 233 M1 remediation labels were checked statically only.

| Strongest relevant signal per mutation, identical on both runtimes | Changed modules only | All M2 |
|---|---:|---:|
| Direct assertion | 28 | 45 |
| Test exception | 6 | 10 |
| Poll expired within a completed test suite | 7 | 9 |
| Runner's 60 s deadline | 0 | 1 |
| **Detected** | **41/41** | **65/65** |

All seven new labels (`R1a–R1b`, `R2a–R2b`, `R3a–R3c`) produced direct assertions. The exception-only labels were `B1b FAa FCb FXb FXc MAa MCb MCc S2b SPb`. The poll-only labels were `AAb B3b B3c SAa SCa SXa VAa VCa VXa`. Only `SPa` in the unchanged process module hung. Removing the kill after terminate left the process suite waiting. The normal process test asserted exit code `-9` and PID disappearance. A separate synthetic wait failure confirmed terminate → wait → kill → wait on the original code and terminate → wait → wait on that mutation.

**Scope.** I used the [runner's single-suite mode](https://github.com/smalllimez-oss/agent-room/blob/502fd610876235806c1d9c3d8ae4bad6e5eea8bd/tests/remediation_mutations.py#L478-L530) with 69 selected label/suite pairs per runtime, capturing failures and errors in a `unittest.TestResult` observer. No selected label survived and there were no runner errors. I did not repeat the implementation report's entire 41 × 13 cross-product. I used the full gate suite for G labels, process suite for SP labels, all 12 regression methods for R labels, the nine first-round methods for B and S2 labels, and the relevant contract method for each other label. Additional runs covered `R1a` and `B3a` in process, `PSa` in discovery and `S2c` in approvals. The runner counts subtest IDs, so one method can expose multiple failing subtests.

## Minor issues and deferred work

- **Minor.** The line-test race from the last review is fixed in these runs. The generic Codex denial reason remains unhelpful. Retired IDs accumulate for a launch's lifetime, and the start handler builds a tuple of those IDs for membership testing. Neither observation drives this verdict.
- **Deferred.** Hand-written scenarios cannot confirm native timing, the identity of the installed `agy` build, actual CLI flags, account behavior, Mac sandboxing or cancellation on other platforms. ACP acceptance remains inferred, steering waits for idle, and usage is not stored. Process cleanup covers the direct child. Existing M1 durability limits still apply. No native execution, security sign-off, production change, main merge or M3 work is included.

**Exit condition for HOLD.** On both runtimes, preserve a live Codex turn across an older completion and preserve an explicitly refused ACP message across restart when its only prior evidence was unusable. Keep the twelve regressions and the remaining acceptance checks passing.

## Reproduction

Use a fresh detached checkout of `502fd61` with the audit and report commits available. Set `PYTHON312` to the absolute path of each interpreter in turn and use a separate locked environment for each. Run in Bash without stopping at expected nonzero exits. The two historical M1 suites with superseded errors, the new regressions on old code, the old audit on old code and the new blocker probes should return 1.

```bash
git rev-parse HEAD
git diff --name-status 502fd61 d4cb0b2
uv sync --locked --python "$PYTHON312"
py="$PWD/.venv/bin/python"
scratch=$(mktemp -d "$PWD/../m2-r2.XXXXXXXX")
mkdir "$scratch/home" "$scratch/tmp"
export HOME="$scratch/home" TMPDIR="$scratch/tmp"
"$py" -c 'import sys,sqlite3; print(sys.version,sqlite3.sqlite_version)'
flags=()
if [[ $("$py" -c 'import sqlite3; print(sqlite3.sqlite_version)') == 3.46.1 ]]; then
  flags=(-X dev -W error::ResourceWarning)
fi
git worktree add --detach "$scratch/old" 3375b2a
git show b1960e6:M2_REVERIFICATION.md |
  sed -n '/^import asyncio, json, unittest$/,/^unittest.main(verbosity=2)$/p' > "$scratch/old.py"
(cd "$scratch/old" && "$py" "${flags[@]}" - < "$scratch/old.py")
"$py" "${flags[@]}" - < "$scratch/old.py"
cp tests/m2_remediation.py "$scratch/old/tests/"
(cd "$scratch/old" && "$py" "${flags[@]}" -m unittest -v tests.m2_remediation)
"$py" "${flags[@]}" -m unittest discover -s tests -t .
for s in audit_m1 remediation_m1 reverification_m1 remediation2_m1 audit_m1_round2 \
         remediation3_m1 remediation4_m1 m2_gate m2_process m2_contract m2_e2e m2_remediation
do
  "$py" "${flags[@]}" -m unittest -v "tests.$s"
  echo "$s exit $?"
done
"$py" "${flags[@]}" -m tests.superseded
"$py" "${flags[@]}" -m tests.audit_mutations
```

The repository’s full mutation command runs every selected label against all thirteen suites. This command includes all 65 M2 labels. Restrict the comprehension to the three affected modules for the report's 41-label run.

```bash
labels=$("$py" -c 'from tests.remediation_mutations import CASES; print(*(c[0] for c in CASES[-65:]))')
MUTATION_JOBS=3 "$py" -m tests.remediation_mutations $labels
```

### Independent blocker probes

Run this final block from the corrected checkout with the variables above. It uses the shipped fakes, real adapter processes, the hub and SQLite. The ping reply is a reader checkpoint. The Codex fake withholds `t2` completion until it receives a correctly addressed interrupt. Expect two methods with five failed subtests at this revision, one stale completion and four malformed-content combinations. These are separate from the previous audit's five failures.

```bash
"$py" "${flags[@]}" - <<'PY'
import asyncio, json, unittest
from pathlib import Path
from jsonschema import Draft202012Validator
from tests.m2_util import M2Case
from tests import m2_remediation as m
from tests.util import until

def start(t):
    return [{"send":{"id":"$id","result":{"turn":{"id":t,"status":"inProgress","items":[]}}}},
            {"send":{"method":"turn/started","params":{"threadId":"thr_demo","turn":{"id":t}}}}]

def done(t, status="completed"):
    return {"send":{"method":"turn/completed","params":{"threadId":"thr_demo",
                    "turn":{"id":t,"status":status}}}}

class Stale(M2Case):
    rows, settled, finish = m.Remediation.rows, m.Remediation.settled, m.Remediation.finish

    async def test_older_completion(self):
        for name, extra in [("control", []), ("stale", [done("t1")])]:
            with self.subTest(name=name):
                steer = {"recv":{"jsonrpc":"2.0","method":"turn/steer","id":"*",
                         "params":{"threadId":"thr_demo","expectedTurnId":"t2",
                                   "input":[{"type":"text","text":"check"}]}}}
                ok = {"send":{"id":"$id","result":{}}}
                item = {"send":{"method":"item/completed","params":{"threadId":"thr_demo",
                        "turnId":"t2","item":{"type":"agentMessage","id":"msg2","text":"SECOND"}}}}
                interrupt = {"recv":{"jsonrpc":"2.0","id":"*","method":"turn/interrupt",
                             "params":{"threadId":"thr_demo","turnId":"t2"}}}
                second = [*start("t2"), steer, ok, item, *extra, m.ping, m.pong,
                          interrupt, ok, done("t2","interrupted")]
                i = await self.launch(name, "codex", m.prompt, *start("t1"), done("t1"),
                                      m.ping, m.pong, m.prompt, *second)
                a = self.made[name]
                await self.hub.post(self.room, None, name, "one")
                await until(lambda: self.state(i) == "idle" and self.rows(i)[0] == ["delivered"]
                            and self.report(i)["done"] == self.steps(i)-len(second)-1)
                self.assertIsNone(a.turn_id)
                await self.hub.post(self.room, None, name, "two")
                await until(lambda: a.turn_id == "t2" and self.rows(i)[0] == ["delivered"]*2
                            and self.hub.launches[i].delivery.done())
                self.assertEqual(self.state(i), "running")
                await a.send("check", steer=True)
                await until(lambda: self.report(i)["done"] == self.steps(i)-3 or self.failures(i))
                self.assertEqual(self.failures(i), [])
                snapshot = (a.turn_id, "t2" in a.finished, self.state(i), self.rows(i)[1])
                try:
                    await asyncio.wait_for(a.interrupt(), 3)
                except RuntimeError as exc:
                    outcome = str(exc)
                else:
                    self.assertEqual(await self.finish(i), (["delivered"]*2, ["SECOND"]))
                    outcome = "t2 interrupted"
                print(name, snapshot, outcome, flush=True)
                self.assertEqual((snapshot, outcome), (("t2", False, "running", []), "t2 interrupted"))


class Evidence(M2Case):
    restart = m.Remediation.restart
    rows, settled, finish = m.Remediation.rows, m.Remediation.settled, m.Remediation.finish

    async def test_invalid_chunk(self):
        doc = json.loads(Path("tests/fixtures/acp/schema.json").read_text())
        valid = Draft202012Validator({"$defs":doc["$defs"], "$ref":"#/$defs/SessionNotification"}).is_valid
        self.assertTrue(valid(m.chunk("ok")["send"]["params"]))
        no = {"jsonrpc":"2.0","id":4,"error":{"code":-32602,"message":"invalid prompt"}}
        for n, payload in enumerate([{}, {"type":"text"}, {"type":""}]):
            update = m.chunk("unused")["send"]
            update["params"]["update"]["content"] = payload
            self.assertFalse(valid(update["params"]))
            for grouping, steps in m.grouped(update, no):
                with self.subTest(content=payload, grouping=grouping):
                    name = grouping + str(n)
                    i = await self.launch(name, "antigravity", m.prompt, *steps, m.ping, m.pong)
                    await self.hub.post(self.room, None, name, "one")
                    observed = await self.finish(i)
                    await self.hub.stop_agent(i)
                    await self.restart()
                    retry = [row["body"] for row in self.hub._queued(i)]
                    print(payload, grouping, observed, "retry", retry, flush=True)
                    self.assertEqual(self.rows(i), observed)
                    self.assertEqual((observed, retry), ((["queued"], []), ["one"]))

unittest.main(verbosity=2)
PY
```
