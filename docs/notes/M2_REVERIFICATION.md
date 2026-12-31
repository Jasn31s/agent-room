# Agent Room M2 independent functional reverification

**HOLD for the simulated scope at [`3375b2a`](https://github.com/smalllimez-oss/agent-room/tree/3375b2ab949a395231bb7053c3d5b33c8b05f4b8).** All nine new regressions changed from failing to passing. All 52 shipped M2 methods passed on both SQLite versions. **AC-4 and AC-6 still fail.** A rejected ACP message can disappear from the queue and generate a spurious chat reply. A fast Codex turn can leave the next interrupt targeting the completed turn. Both failures depend on how the same ordered JSON lines reach the reader.

I read the full [remediation report](https://github.com/smalllimez-oss/agent-room/blob/cb05b06094d61b125c6b83d42b5e8a3a52650bc5/M2_REMEDIATION.md) against the [previous independent review](M2_FUNCTIONAL_VERIFICATION.md), [M2 plan](https://github.com/smalllimez-oss/agent-room/blob/3375b2ab949a395231bb7053c3d5b33c8b05f4b8/M2_PLAN.md#L72-L97), [implementation report](https://github.com/smalllimez-oss/agent-room/blob/3375b2ab949a395231bb7053c3d5b33c8b05f4b8/M2_IMPLEMENTATION.md), [M1 baseline](https://github.com/smalllimez-oss/agent-room/blob/3375b2ab949a395231bb7053c3d5b33c8b05f4b8/M1_FOLLOWUP.md) and revised [adapter contract](https://github.com/smalllimez-oss/agent-room/blob/3375b2ab949a395231bb7053c3d5b33c8b05f4b8/ARCHITECTURE.md#L142-L186). The audit branch retains its original source tree. All implementation references below point to the tested development revision.

| Role | Commit and scope |
|---|---|
| Original | `af94400` adds only `M2_IMPLEMENTATION.md` to `8fcdf4e`. I copied just the new regression file into this detached checkout. |
| Corrected | `3375b2ab949a395231bb7053c3d5b33c8b05f4b8`. I ran the corrected suites and independent probes in a separate checkout with unchanged sources. |
| Report | `cb05b06094d61b125c6b83d42b5e8a3a52650bc5` on `claude/loving-bell-ttkwly`. Its diff also updates a README link. It changes no implementation or tests. |
| Publication | This report alone on `audit/m2-independent` over `d3e9cf454918ec7790db65607cb7a3ea409b2823`. |

## Remaining functional blockers

### 1. ACP accepts text after the prompt has already been refused

The fake received prompt 4 and sent a valid JSON-RPC error `-32602` **first**, then a same-session `agent_message_chunk` containing `LATE`. No output preceded the refusal. No second prompt existed. The fake required a reply to a final `audit/ping`. I waited for the delivery task, the idle state and the fake's assertions before reading SQLite.

| Same frames in the same order | Delivery row | Agent chat |
|---|---|---|
| Separate writes with a 300 ms gap | `queued` | None |
| Both complete lines in one write | **`delivered`** | **`LATE`** |

This is a synthetic late-output case covered by the report's claim that output after a turn is ignored. The rejection already establishes the answer. The hub loses the opportunity to retry the user's message even though the process stayed alive. This falls outside the documented crash window for at-least-once delivery.

[The reader](https://github.com/smalllimez-oss/agent-room/blob/3375b2ab949a395231bb7053c3d5b33c8b05f4b8/agent_room/adapters/process.py#L52-L78) can consume both lines before the prompt task runs again. [`JsonRpc.feed`](https://github.com/smalllimez-oss/agent-room/blob/3375b2ab949a395231bb7053c3d5b33c8b05f4b8/agent_room/adapters/jsonrpc.py#L47-L65) sets the future's exception. [ACP](https://github.com/smalllimez-oss/agent-room/blob/3375b2ab949a395231bb7053c3d5b33c8b05f4b8/agent_room/adapters/acp.py#L74-L107) leaves the prompt in `self.prompts` until the task's `finally` runs. The [notification handler](https://github.com/smalllimez-oss/agent-room/blob/3375b2ab949a395231bb7053c3d5b33c8b05f4b8/agent_room/adapters/acp.py#L129-L150) still accepts the chunk and appends the text. The send path checks `updated` first, the prompt flushes the text, and [the hub](https://github.com/smalllimez-oss/agent-room/blob/3375b2ab949a395231bb7053c3d5b33c8b05f4b8/agent_room/hub.py#L1099-L1124) marks the row delivered.

**Required outcome for AC-4 and AC-6** — close the prompt to later output when its terminal response is read. Preserve the order of genuine updates that came before a response. In both layouts a refusal before any output must leave one queued row, no text and no tool event. Changing the priority of two already-completed futures alone cannot establish arrival order.

### 2. A completed Codex turn can receive the next interrupt

The fake answered `turn/start` request 3 with `t1`, then sent `turn/started` and `turn/completed` for `t1`. I waited for idle and a completed delivery, posted another message, and withheld the response to the new `turn/start` request 4.

| First turn | ID at idle | Interrupt before the second turn was named |
|---|---|---|
| 300 ms before completion | `None` | Raised `no turn to interrupt` as intended |
| Three adjacent lines in one write | `t1` | **Fake received request 5, `turn/interrupt` with `turnId: "t1"`, and the call returned successfully** |

[Completion clears the ID](https://github.com/smalllimez-oss/agent-room/blob/3375b2ab949a395231bb7053c3d5b33c8b05f4b8/agent_room/adapters/codex.py#L113-L126), then the [resumed send](https://github.com/smalllimez-oss/agent-room/blob/3375b2ab949a395231bb7053c3d5b33c8b05f4b8/agent_room/adapters/codex.py#L77-L96) writes the old ID back. The fake checked the actual outgoing method, thread, ID and turn. This violates AC-6 at the adapter boundary even though the UI is deferred. A completed ID must stay retired. Refuse an interrupt until a current turn has been named, then target that turn only.

### 3. Invalid payloads can still count as acceptance

The original **JSON-RPC envelope** failure is fixed. A matching integer ID alone, a malformed error or a non-null error alongside a result leaves the call pending. A result may have a null error. The client tolerates a missing version field for Codex. A separate gap remains in deciding whether the payload establishes acceptance. These are synthetic negative cases. They make no claim about what a native CLI emits.

| Input with no earlier valid turn evidence | Observed before stopping | Why this matters |
|---|---|---|
| Own-session ACP `agent_message_chunk` missing `content`, then a definite refusal after 200 ms | `delivered`, idle, no text | The update name alone acknowledges the prompt before content is checked. The explicit refusal cannot restore the queue. |
| ACP result `{"stopReason":""}` | `delivered`, idle, no text | The empty string passes the type check and violates the [pinned stop reasons](https://github.com/smalllimez-oss/agent-room/blob/3375b2ab949a395231bb7053c3d5b33c8b05f4b8/tests/fixtures/acp/schema.json#L3738-L3773). |
| Codex result `{"turn":{"id":""}}` | `delivered`, running, no text | The empty string passes the success check. The interrupt and steer paths treat this same value as no ID. |

All three rows remained delivered after stopping. The first two inputs failed the applicable vendored ACP schema checks. The Codex test uses the adapter's own ID requirements. These are AC-4 delivery defects. Require usable evidence before acknowledging a prompt. Ignore a malformed update while waiting for a valid answer. An unusable success without earlier acceptance should follow the existing uncertain-exit path and preserve the queued message.

The runnable probes below produced **five direct assertion failures in three methods** on each of three consecutive runs per runtime. No polling expiration or process deadline was needed to establish these failures.

## What the remediation fixed

I ran the same [`tests/m2_remediation.py`](https://github.com/smalllimez-oss/agent-room/blob/3375b2ab949a395231bb7053c3d5b33c8b05f4b8/tests/m2_remediation.py) in both checkouts. Its SHA-256 was `b5f292d701ab1b24d2d3819cd1becb968b177295268fe48aefc90305d22b9711` in each.

| Regression | Original `af94400` | Corrected `3375b2a` on both runtimes |
|---|---|---|
| B1 · foreign session, then refusal | Delivered, chat `OTHER` | Queued, no chat |
| B1 · same-session command list, then refusal | Delivered, no chat | Queued, no chat |
| B1 · human message during active ACP prompt | Second prompt arrived where the fake expected its ping reply | Second row queued until idle. Both then delivered, replies `AB` and `C` |
| B2 · replay during load | Replies `OLD`, `OLDNEW` | Replies `OLD`, `NEW`, zero replay tool events |
| B3 · ID only, then genuine answer | Codex queued with one reply. ACP queued with none | Both delivered with one reply each |
| B3 · success containing `{}` | Both stopped-state polls expired. Direct inspection showed both delivered, Codex running and ACP idle | Each launch stopped with the asserted provider-specific reason. Row queued, no chat |
| Secondary · line limit | Three padded replies and `FINAL` | Exactly the 1 MiB result and `FINAL` |
| Secondary · interrupt during first Codex start | No exception | Explicit early refusal, later interrupt succeeds. The subsequent-turn defect above remains |
| Secondary · Codex permissions | Empty grant with no audit row | Empty grant plus `denied` by `builtin` |

**Original counts.** Nine methods ran, zero passed, exit 1 on each runtime. On SQLite 3.53.1 I got 11 failures comprising nine direct assertion mismatches and two expired polls. On 3.46.1 I got 10 failures comprising eight direct mismatches and two expired polls, plus one error. Each of the two B3 methods has two provider subtests. The steering race surfaced as the fake's failed line assertion on the primary runtime and `KeyError: 1` after launch removal on the comparison runtime. The remediation report lists the latter on both. It also describes both empty-result cases as running. With a following ping/pong I observed ACP already idle, consistent with its prompt cleanup. To repeat that observation, run the final probe block from the original checkout with the two success payloads in `test_evidence` replaced by `{}`. The lost queue entry reproduces in both.

**Corrected counts.** Nine methods ran and nine passed, exit 0 on each. The adapted steering regression is appropriate under [revised §4](https://github.com/smalllimez-oss/agent-room/blob/3375b2ab949a395231bb7053c3d5b33c8b05f4b8/ARCHITECTURE.md#L383-L390). It requires a ping reply before the second prompt and checks eventual delivery. The old script waited for the very overlap that the new contract prevents.

### Independent controls on the corrected revision

- **Serialized ACP prompts.** With turn 1 open I posted one peer message, then two human messages. The database held one delivered row and three queued. After idle the fake verified all three bodies in order in one new prompt. All four rows were delivered, replies were `AB` and `C`, and nine of ten peer-turn credits remained. Claude and Codex accepted a human steer while the peer waited.
- **Conversation history.** I repeated the earlier replay and foreign-session checks. I also inserted old text and a completed edit after the load response, before `session/set_mode`. Following restart and explicit resume, the next turn received a foreign chunk and a live chunk. Only `OLD` and `LIVE` were stored, with no replay tool event. A valid ACP response alone also completed a prompt.
- **RPC and lifecycle.** The process suite checked reordered replies, malformed envelopes, server requests, cancellation, concurrent and repeated stops, retry and forced kill. Separately, a cancelled call ignored a late response, a second call completed, and close failed a third while cancelling an outstanding server request. A malformed error with boolean `code` and no valid follow-up reached a shortened 0.5 s acknowledgement deadline on both adapters. The agent stopped, the row stayed queued, exit was confirmed and no RPC was pending.
- **Cancellation.** I held six real handshake responses in the fakes, one Claude, two Codex and three ACP. I verified the start was pending, cancelled it, retried stop and checked PID disappearance, confirmed exit, token removal and launch removal. For each provider, stopping after a peer prompt was received but before acknowledgement restored the credit and kept the queue. Explicit restart delivered once and spent one credit. The suite's 22 scenario positions include provenance and already-finished starts. Neither count proves every distinct await.
- **Secondary checks.** A valid Claude result of 1,048,576 bytes passed. At 1,048,577, 1,048,676 and 1,114,113 bytes only the subsequent `FINAL` appeared. Two synthetic Codex permission requests received empty grants and left two built-in denial records after a hub restart. The generic reason was `the request could not be classified`.

## Functional counts per SQLite runtime

Linux x86-64, uv 0.13.9, locked dependencies, isolated homes and temporary directories. Primary used **CPython 3.12.14 with SQLite 3.53.1**. The report used Python 3.12.13. Comparison used **CPython 3.12.3 with SQLite 3.46.1**, built against the Debian library, with `-X dev -W error::ResourceWarning` on the functional runs. I checked the SQLite version in each parent and a fresh child with an empty environment. Both meet the plan's CPython 3.12 requirement.

The following results were identical on both. Each suite ran in a fresh process. No unexpected failures, skips or ResourceWarnings appeared in the corrected functional suites.

| Suite | Methods | Passed | Errors | Exit |
|---|---:|---:|---:|---:|
| `unittest discover -s tests -t .` | 18 | 18 | 0 | 0 |
| `tests.audit_m1` | 42 | 42 | 0 | 0 |
| `tests.remediation_m1` | 25 | 25 | 0 | 0 |
| `tests.reverification_m1` | 23 | 21 | 2 | 1 |
| `tests.remediation2_m1` | 56 | 56 | 0 | 0 |
| `tests.audit_m1_round2` | 26 | 18 | 8 | 1 |
| `tests.remediation3_m1` | 52 | 52 | 0 | 0 |
| `tests.remediation4_m1` | 3 | 3 | 0 | 0 |
| **M1 baseline** | **245** | **235** | **10** | |
| `tests.m2_gate` | 11 | 11 | 0 | 0 |
| `tests.m2_process` | 11 | 11 | 0 | 0 |
| `tests.m2_contract` | 20 | 20 | 0 | 0 |
| `tests.m2_e2e` | 1 | 1 | 0 | 0 |
| **Twelve suites** | **288** | **278** | **10** | |
| `tests.m2_remediation` | 9 | 9 | 0 | 0 |
| **Thirteen suites** | **297** | **287** | **10** | |

The 52 M2 methods comprise the original 42, one additional process test for malformed answers and the nine regressions. The ten error IDs matched [`SUPERSEDED`](https://github.com/smalllimez-oss/agent-room/blob/3375b2ab949a395231bb7053c3d5b33c8b05f4b8/tests/superseded.py#L21-L36) exactly. Two older tests could not open the old migration file and eight raised `no such table: profiles`. `tests.superseded` reran 91 methods and exited 0. Independent probes, repeated controls and subtests are excluded from the totals.

`tests.audit_mutations` exited 0 and detected all ten cases on both runtimes. M1–M7 gave `13, 1, 2, 6, 1, 1, 2` failures or errors and P1–P3 gave `2, 1, 2`. Each P control failed once. M3 and M4 include polling expirations alongside other evidence.

### M2 mutation checks

I checked all 291 unique catalogue labels and verified that each target fragment occurs exactly once. I compiled the changed Python sources in memory and exercised the SQL variants against fresh in-memory databases. I reran the 58 M2 labels dynamically. The 233 earlier M1 remediation labels were outside this replay.

On each runtime I ran all 13 unmutated controls and **62 selected label/suite pairs** using the [repository runner](https://github.com/smalllimez-oss/agent-room/blob/3375b2ab949a395231bb7053c3d5b33c8b05f4b8/tests/remediation_mutations.py#L462-L534) with `--suite`. I recorded unittest failures and errors separately and used the same 60 s process limit. All controls had zero unexpected failures after the ten exclusions. **58 detected, 0 survivors and 0 runner errors in the selected runs.** The remediation report's full 754-pair matrix per runtime was not repeated. The evidence confirms detection for every label and leaves the unselected combinations unverified.

| Strongest relevant evidence per label | Count on each | Labels |
|---|---:|---|
| Direct assertion | 38 | `G1a–G1e G2 G3a–G3c FCa FCc FXa FXd FAb FAc FAd MCa MCd MXa MXb MAb ACa AXa–AXe AAa SPc PXa PAa PSa B1a B1c B2a B3a S2a S2c` |
| Test exception without a direct assertion | 10 | `FCb FXb FXc FAa MCb MCc MAa SPb B1b S2b` |
| An in-test poll expired and the suite finished | 9 | `AAb SXa SCa SAa VCa VXa VAa B3b B3c` |
| Whole suite exceeded 60 s | 1 | `SPa` |

I used `m2_gate` for G labels, `m2_process` for SP labels, `m2_contract` for the other original M2 labels and `m2_remediation` for the ten new labels. The four extra pairs were `SPa` and `S2c` with `m2_contract`, `B3a` with `m2_process` and `PSa` with `original`. The runner counts distinct failed subtest IDs over test methods. A result like `22/20` can arise when several subtests of one method fail.

For the ten new mutations, six produced direct assertion failures. `B1b` raised `KeyError` after the unexpected second prompt and `S2b` caused the fake to exit. `B3b` and `B3c` were detected by the stopped-state poll expiring. I repeated `B1b` separately on each runtime and excluded an incidental line-test failure on the comparison run.

**`SPa` removes the kill after terminate.** Both the process and contract suites hung on both runtimes. The runner counts that deadline as detection. Separately, the unmutated process test asserted PID disappearance and return code `-9`. A synthetic process whose first wait timed out recorded terminate → wait → kill → wait on the corrected code and terminate → wait → wait with `SPa`. This explains the hang while keeping it separate from assertion-based detections.

**Minor regression-test race.** In ten additional repetitions of the unmodified [boundary test](https://github.com/smalllimez-oss/agent-room/blob/3375b2ab949a395231bb7053c3d5b33c8b05f4b8/tests/m2_remediation.py#L129-L144), one primary and two comparison attempts saw only `PADDED`. The helper can see idle after the first result while the reader still has work. The fake counts writes before the database necessarily records them. Waiting for `FINAL` in the chat rows before making the same assertions gave 40 passes per runtime across two runs of 10 and 30. On both runtimes I saw the same rows change from only `PADDED` to `PADDED` and `FINAL` without sending another line. The independent byte-boundary checks also passed. Synchronize the test on the final persisted marker. These repeated runs are excluded from the functional table.

## Acceptance decision by criterion

| Criterion | Result | Basis |
|---|---|---|
| AC-1 | Pass | Bare names, PATH lookup, outside paths, symlink and traversal escapes were refused before spawn. [The gate](https://github.com/smalllimez-oss/agent-room/blob/3375b2ab949a395231bb7053c3d5b33c8b05f4b8/agent_room/adapters/__init__.py#L22-L52) resolves the script under `tests/fakes`. |
| AC-2 | Pass | The child received PATH, scratch HOME, the synthetic room token and only the applicable provider configuration variable. Nonempty test profile directories take precedence over the scratch fallback. ACP has no such variable. Parent credentials and proxy canaries stayed out. |
| AC-3 | Pass | All nine provider/mode handshakes matched their fixtures and forbidden settings were checked. Pins were Claude Code 2.1.347, Codex 0.177.4 and ACP protocol 1. |
| AC-4 | **Fail** | Delivery can be recorded after refusal or without usable evidence. Startup, stop, stale launch fencing, settings refusal and ordinary acceptance controls passed. |
| AC-5 | Pass | Claude MCP gate, all four Codex routes and ACP one-shot decisions reached the expected destinations. V1 mandates an empty permissions grant. Its [broker call](https://github.com/smalllimez-oss/agent-room/blob/3375b2ab949a395231bb7053c3d5b33c8b05f4b8/agent_room/adapters/codex.py#L158-L161) now records the denial. |
| AC-6 | **Fail** | Late ACP output, malformed payloads and the stale Codex interrupt remain reproducible. Normal resume, interruption, ACP permission cancellation, crash, line bounds and version mismatch handling passed. |
| AC-7 | Pass | Allowlisted storage, Codex summaries, exclusion of private reasoning and thoughts, raw-event limits, tool classification and canary checks passed. |
| AC-8 | Pass | The [MCP HTTP conversation](https://github.com/smalllimez-oss/agent-room/blob/3375b2ab949a395231bb7053c3d5b33c8b05f4b8/tests/m2_e2e.py) verified six ordered chat rows, a blocked then allowed command, a denied push, an empty queue, both child PIDs gone and no pending approval or automatic relaunch after restart. |
| AC-9 | Pass | Exact M1 baseline, superseded IDs and ten detections reproduced. |
| AC-10 | Pass for detection | All 58 M2 labels were caught in selected suites and all 13 unmutated controls were clean after the specified exclusions. Coverage and timeout accounting appear above. |
| AC-11 | Pass | I reviewed process and network calls in the M2 changes. Adapters use Python and gated scripts. Helpers use Python fakes or local probes. [MCP binds to loopback](https://github.com/smalllimez-oss/agent-room/blob/3375b2ab949a395231bb7053c3d5b33c8b05f4b8/agent_room/server.py#L138-L149) and [the client ignores proxy settings](https://github.com/smalllimez-oss/agent-room/blob/3375b2ab949a395231bb7053c3d5b33c8b05f4b8/agent_room/fake.py#L15-L22). No vendor executable, provider account or external test endpoint was used. |

**Compatibility evidence.** All 20 JSONL scenarios identify hand-written provenance. I checked the [ACP schema](https://github.com/smalllimez-oss/agent-room/blob/3375b2ab949a395231bb7053c3d5b33c8b05f4b8/tests/fixtures/acp/schema.json) SHA-256 `20733502ca057586f264ace225f4ce8145fbf2ad7eeef7634cdd09bc86223fd2`. With representative IDs, text, paths, loopback URL and synthetic bearer values, all 135 send/receive instances across seven ACP scenarios and three modes passed Draft 2020-12 envelope and applicable method parameter or success checks. The additional user and agent replay chunks validated separately. Schema validation cannot establish event ordering.

**Minor issues and limits.** The generic permissions denial reason is less useful than a reason naming the V1 rule. The README diff and original failure-count details above do not affect the verdict. Antigravity's wait for idle is an intentional documented trade-off. The protocol gives no independent receipt for a prompt. Native validation must still establish actual first-update kinds and timing, replay boundaries, version and mode details, sandbox behavior and platform-specific cancellation. The `agy` build remains unknown. Direct-child cleanup, Linux-only execution, absent ACP usage reporting and M1 durability limits remain as documented. This review provides no native or security sign-off. No production change, merge or M3 work is included.

**To clear HOLD**, rerun the adjacent and separated frame cases, the malformed payload cases and the existing suites on both runtimes after the delivery and interruption fixes. Require the same observable outcome for each frame grouping, including valid output before completion, and verify a subsequent named turn can still be interrupted.

## Reproduction

Use a fresh checkout at `3375b2a` with the two CPython 3.12 installations in turn. Use a separate locked environment for each. Check the actual SQLite version printed by each interpreter. The two historical M1 suites listed with errors and the original-code regressions are expected to exit 1. Set `PYTHON312` to the absolute path of the interpreter to use. Run the following in Bash without exiting on the first nonzero result.

```bash
git rev-parse HEAD
git diff --name-status 8fcdf4e af94400
git diff --name-status 3375b2a cb05b06
uv sync --locked --python "$PYTHON312"
py="$PWD/.venv/bin/python"
scratch=$(mktemp -d "$PWD/../m2-check.XXXXXXXX")
mkdir "$scratch/home" "$scratch/tmp"
export HOME="$scratch/home" TMPDIR="$scratch/tmp"
"$py" -c 'import sys, sqlite3; print(sys.version, sqlite3.sqlite_version)'
flags=()
if [[ $("$py" -c 'import sqlite3; print(sqlite3.sqlite_version)') == 3.46.1 ]]; then
  flags=(-X dev -W error::ResourceWarning)
fi
git worktree add --detach "$scratch/original" af94400
cp tests/m2_remediation.py "$scratch/original/tests/"
sha256sum tests/m2_remediation.py "$scratch/original/tests/m2_remediation.py"
(cd "$scratch/original" && "$py" "${flags[@]}" -m unittest -v tests.m2_remediation)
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

For a single mutation, run `"$py" -m tests.remediation_mutations --suite B3a m2_process` and substitute the pairs listed above. Use `-` for unmutated controls. To inspect the detection type, capture `unittest.TestResult.failures` and `.errors` in a `stopTest` observer when running the module via `runpy`. Group results by label and separate `condition not met in time` from direct assertions. The repository's full cross-product command is below. It applies the 60-second limit internally.

```bash
labels=$("$py" -c 'from tests.remediation_mutations import CASES; print(*(c[0] for c in CASES[-58:]))')
MUTATION_JOBS=3 "$py" -m tests.remediation_mutations $labels
```

### Independent delivery and interrupt probes

Run from the same corrected checkout after the first block. The fake's [`line` step](https://github.com/smalllimez-oss/agent-room/blob/3375b2ab949a395231bb7053c3d5b33c8b05f4b8/tests/fakes/_scenario.py#L136-L153) writes newline-separated JSON objects in a single write. This exercises the real stdio reader without a JSON-RPC batch array. The Codex fake explicitly expects the erroneous interrupt so a successful wire match proves the wrong target. If scheduling splits the write, rerun and compare the printed controls. At the tested revision expect `Ran 3 tests` and `FAILED (failures=5)`.

```bash
"$py" "${flags[@]}" - <<'PY'
import asyncio, json, unittest
from tests.m2_remediation import Remediation, chunk, prompt, ping, pong
from tests.m2_util import M2Case
from tests.util import until

def lines(*frames):
    return {"line": "\n".join(map(json.dumps, frames))}

class Order(M2Case):
    rows, settled, finish = Remediation.rows, Remediation.settled, Remediation.finish

    async def test_acp(self):
        no = {"jsonrpc":"2.0", "id":4, "error":{"code":-32602, "message":"invalid prompt"}}
        late = chunk("LATE")["send"]
        for name, steps in [("apart", [lines(no), {"sleep":0.3}, lines(late)]),
                            ("together", [lines(no, late)])]:
            i = await self.launch(name, "antigravity", prompt, *steps, ping, pong)
            await self.hub.post(self.room, None, name, "one")
            observed = await self.finish(i)
            print(name, observed, flush=True)
            self.assertEqual(observed, (["queued"], []))

    async def test_codex(self):
        ack = {"id":3, "result":{"turn":{"id":"t1", "status":"inProgress", "items":[]}}}
        start = {"method":"turn/started", "params":{"threadId":"thr_demo", "turn":{"id":"t1"}}}
        done = {"method":"turn/completed", "params":{"threadId":"thr_demo",
                                                    "turn":{"id":"t1", "status":"completed"}}}
        stale = {"recv":{"jsonrpc":"2.0", "method":"turn/interrupt", "id":5,
                         "params":{"threadId":"thr_demo", "turnId":"t1"}}}
        for name, steps in [("apart", [lines(ack, start), {"sleep":0.3}, lines(done)]),
                            ("together", [lines(ack, start, done)])]:
            i = await self.launch(name, "codex", prompt, *steps, ping, pong, prompt,
                                  stale, {"send":{"id":5, "result":{}}})
            a = self.made[name]
            await self.hub.post(self.room, None, name, "one")
            await until(lambda: self.report(i)["done"] == self.steps(i)-3
                        and self.state(i) == "idle" and self.hub.launches[i].delivery.done())
            print(name, "idle ID", a.turn_id, flush=True)
            await self.hub.post(self.room, None, name, "two")
            await until(lambda: self.report(i)["done"] == self.steps(i)-2)
            try:
                await asyncio.wait_for(a.interrupt(), 3)
            except RuntimeError as e:
                self.assertIn("no turn to interrupt", str(e))
                continue
            await until(lambda: self.report(i)["done"] == self.steps(i))
            self.assertEqual(self.failures(i), [])
            self.fail("CLI confirmed an interrupt for completed t1 while request 4 was unanswered")

    async def test_evidence(self):
        bad = chunk("ignored")
        del bad["send"]["params"]["update"]["content"]
        for name, provider, steps in [
            ("missing", "antigravity", [bad, {"sleep":0.2}, ("refuse", 1, None)]),
            ("reason", "antigravity", [{"send":{"jsonrpc":"2.0", "id":"$id",
                                                "result":{"stopReason":""}}}]),
            ("blank", "codex", [{"send":{"id":"$id", "result":{"turn":{"id":""}}}}])
        ]:
            with self.subTest(name=name):
                i = await self.launch(name, provider, prompt, *steps, ping, pong)
                await self.hub.post(self.room, None, name, "one")
                await until(lambda: self.state(i) == "stopped" or self.failures(i) or
                            (self.report(i)["done"] == self.steps(i)
                             and self.hub.launches[i].delivery.done()))
                self.assertEqual(self.failures(i), [])
                print(name, self.rows(i), self.state(i), flush=True)
                await self.hub.stop_agent(i)
                self.assertEqual(self.rows(i), (["queued"], []))

del Remediation
unittest.main(verbosity=2)
PY
```
