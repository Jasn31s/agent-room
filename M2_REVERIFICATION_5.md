# Agent Room M2 independent reverification, round 5

**ACCEPT at [8bfb7bf][code] for simulated M2.** The round-4 AC-6 blocker is cleared. On replay of the historical change, the resumed agent finished `t2`, published `SECOND` once and accepted `PEER` as `t3`. Every new or uncertain read-only change tested stopped the launch, including a replay after the first violation insert failed.

Both SQLite runtimes passed all 46 independent restart cases and met the 313-test baseline with 303 passes and exactly ten superseded errors. All 45 affected mutations were detected by completed tests on both. The only new field is the `ref` digest. The active thread ID remains in the two existing session fields allowed by §7.

## Scope and baselines

I read the [acceptance plan][plan], [round-4 verification][four] and [round-5 remediation][five] in full. The code under test on `claude/loving-bell-ttkwly` was [8bfb7bfbeadbfb5859b0fd7301a60e118b15d691][code]. I verified the parent chain and diffs.

| Revision | Role in the comparison |
|---|---|
| [e1feaaa][old] → `1ed1b62` | Round-4 code followed by documentation |
| [716335d][first] | First code commit of round 5. A tool row alone suppresses a replay. The key omits the turn. |
| [8bfb7bf][code] | Second code commit. The turn participates in the digest and the hub checks tool and violation records separately. |
| [fb38e6d][five] | Documentation and wording of the RPj comment. No executable change. |

This audit starts at [6ee6444][four] on `audit/m2-independent`. I used detached code worktrees, synthetic JSON lines, the repository's simulated CLIs, temporary databases and loopback MCP on Linux x86-64. Live execution remained disabled. Production code and main were untouched. M3 was not started.

Both environments used `uv sync --locked`, CPython 3.12 and jsonschema 4.26.0. I checked each binary with an empty environment using both `sqlite3.sqlite_version` and `SELECT sqlite_version()`. CPython 3.12.14 reported 3.53.1 and workspace-local CPython 3.12.3 reported 3.46.1. The 3.46.1 functional and probe runs used `-X dev -W error::ResourceWarning`. The mutation matrices used the shipped runner defaults for the interpreter.

## AC-6 · Historical changes and immediate refusal

### Unchanged replay

I extracted the 57-line Python block from [Independent replay reproducer][replay] without edits. It always releases the replay **after** the start answer, once `t2` is running with `SECOND` buffered and the peer waiting. The additional probe below covers **before** as well. The original name `idless` means a missing **turn** ID. It retains the item ID `fc1`.

| Code | Result per runtime |
|---|---|
| `e1feaaa` | Both controls passed. `namedapart`, `namedtogether`, `idlessapart` and `idlesstogether` failed. Each had two tool/violation pairs, a refused launch, two delivered rows, a queued peer and no chat. |
| `716335d` | 6/6 passed. The reproducer alone cannot expose the two defects in that revision. |
| `8bfb7bf` | 6/6 passed in each of three runs. Every case ended idle with one tool and one violation in the entire history, all three rows delivered and exactly one `SECOND`. |

### Independent checks across restart

I used the simulated Codex CLI and the hub's real delivery and event paths. The [supplemental probe](#supplemental-probe) crossed ten inputs with two placements and two groupings, **40 cases per runtime**. I tested one write and writes 300 ms apart. In the first placement the change preceded the answer in the same frame sequence. In the second it followed a ping, confirmed delivery of `two`, buffering of `SECOND` and queueing of `PEER`. Each run reopened the database before explicit resume and once more after the outcome. Neither restart launched an agent automatically.

| Input on resume | Cases per runtime | Result |
|---|---:|---|
| Identical `t1/fc1`, or identical `fc1` with no turn ID on either occurrence | 8 | No new action row or refusal. The same launch completed `t2` and handled `PEER` as `t3`. |
| Fresh `t2/fc2` or first report of `t1/fc0` | 8 | Immediate refusal. A new tool record preceded a new violation. |
| Item ID absent on both occurrences, or thread ID absent on both | 8 | Immediate refusal on each occurrence. No digest retained. |
| Old item ID `fc1` under `t2` | 4 | Immediate refusal. A new pair of records. |
| Changed thread, or previously present turn ID omitted on replay | 8 | Immediate refusal. A new pair of records. |
| Committed tool, failed violation insert | 4 | Immediate refusal on replay. Only the missing violation was added. |

For the eight known replays I checked that the peer waited, the fake required a new `turn/start` carrying the peer envelope, the original resumed process was still alive with its token, and the turn retirement set contained both `t2` and `t3`. The durable result was one `SECOND`, three delivered rows, an empty queue and the unchanged first tool/violation pair.

For all 32 refusals the [hub][fence] had already marked the launch halted and removed its token and adapter **before the violation insert**. Before the answer, the RPC was still pending and `two` remained queued. After the answer, the callback saw `t2` and `SECOND`. Only `PEER` remained queued. Neither refusal published a reply. The fake exited, the launch disappeared and `exit_confirmed` became 1. My first probe sampled exit confirmation during asynchronous cleanup in one primary and three comparison cases. I separated the synchronous fence assertion from the wait for process exit and reran the entire probe.

I added **six cases per runtime** in which `t1` had completed normally with no tool record. Its first reported change stopped the next launch during an unanswered `thread/resume`, with `turn/start` unanswered indefinitely, and on either side of the start answer in both groupings. All six wrote exactly one tool followed by one violation.

### Failure between writes

The shipped R10 `lost` test deletes a previously stored row. For the independent check I installed a **temporary SQLite trigger** on the original connection before releasing `t1/fc1`. When the hub attempted its first violation insert, a callback opened a second connection and observed the already committed tool row. The callback also captured the launch state. The trigger then raised `ABORT`. The hub logged an `IntegrityError`, the first process exited, and only the tool row survived reopening the database. The temporary trigger did not survive the restart. No row was deleted.

| Replay of that same item | Before the answer | After the answer | Final action history |
|---|---|---|---|
| `e1feaaa` | Refused | Refused | Tool, **second tool**, violation |
| `716335d` | Continued running | Finished and published `SECOND` | Tool only, **violation missing** |
| `8bfb7bf` | Refused with `two` queued | Refused with only `PEER` queued | Tool, **one recovered violation** with the same digest |

I ran the injected failure in both groupings and both placements on **all three revisions and both runtimes**. Each earlier revision failed all four checks. The target passed all four per runtime. The [hub lookup][lookup] matches agent, record type and digest. The surviving tool record therefore cannot stand in for the missing violation.

## AC-7 · What was persisted

**Minor issue in the remediation report's wording.** The claim that the database never contains a raw thread ID is too broad. [Section 7][storage] explicitly permits the session ID. Codex uses the [thread ID as its session ID][session]. [The hub stores it][save] in `agents.provider_session_id` and in the `session` event's `payload_json.session_id` for [resume][resume]. I found exactly these two occurrences per initial launch in a full SQL dump at all three revisions. This pre-existing use is necessary for the documented resume protocol.

**The new replay records meet §7.** I sent one change bearing the active session ID and another bearing a distinct thread marker present only on the action. After reopening each database, the full dump and database files contained none of the markers for the separate thread, turn, item, path or diff. Neither action payload contained any raw identifier, including the active thread ID.

| Action record | Exact keys at `8bfb7bf` | Added since `e1feaaa` |
|---|---|---|
| `tool` | `type`, `action`, `tool`, `ref` | `ref` |
| `violation` | `type`, `detail`, `ref` | `ref` |

The [adapter][digest] emitted the tool record first. I independently computed SHA-256 over the UTF-8 encoding of the default Python JSON serialization of `[threadId, item.id, turnId, item.type, item.status]`. For `["AUDIT-SESSION-32", "AUDIT-ITEM-51", "AUDIT-TURN-47", "fileChange", "completed"]` both rows held `2e8bbcb92187bfa24642c7bd13783187a7a6ed4e9e79afbc35b2228d50713b4d`. Changing only the thread changed both digests. At `716335d` only the tool carried a digest and it excluded the turn.

I checked the [allowlist][sanitize] with ten event kinds and ten candidate values. Only a 64-character lowercase hexadecimal string on a tool or violation survived. The schema file was byte-identical across revisions and `PRAGMA user_version` remained 4.

## AC-4 and AC-6 · Original probes A and B

I extracted both Python blocks from [dfe17fd][three] unchanged. Each ran three times per runtime at `8bfb7bf`.

- **A passed 10/10 each run.** Every snapshot retained `t2`, `SECOND`, a running agent, no retirement of `t2`, two delivered inputs and no published reply. This covered the control, old and unnamed completions, replay before the answer and replay before a delayed start notification. The fake accepted the interrupt for `t2`. Two matching completions published one reply.
- **B passed 6/6 each run.** Before a JSON-RPC refusal the invalid `absent` and `bad` updates left `FIRST` queued. The resumed fake received `FIRST`, then `SECOND`. The minimal valid update acknowledged `FIRST` in both groupings. Only `SECOND` was offered on restart.

## Regression comparison

I copied only the two test files below from `8bfb7bf` into separate disposable worktrees of each earlier code revision. The original replay ran in untouched worktrees. The same tests on the target ran as part of the thirteen suites. Counts in the two middle columns include failed subtests.

| Code | `tests.m2_remediation` (25 methods) | `tests.m2_contract` (20 methods) | Exits |
|---|---|---|---|
| `e1feaaa` | 13 failures, 1 error | 3 failures after the retry below | 1, 1 |
| `716335d` | 9 failures | 1 failure | 1, 1 |
| `8bfb7bf` | 25 passed | 20 passed | 0, 0 |

- At `e1feaaa` R10 failed eight replay cases (`named` and `idless`), four `lost` cases and the digest assertion. `startupreplay` raised a `HubError` during start. Both Codex tool-mode assertions and the allowlist assertion failed.
- At `716335d` R10 failed all four `reused` and all four `lost` cases, plus the violation digest assertion. Only the violation allowlist assertion failed in the contract suite.
- At `8bfb7bf` R10 passed all 32 placement/grouping cases, the digest test and four startup or pending-answer checks. These included an unavailable record lookup, a replay during startup, a new change during startup and a change without any start answer.

**Minor timing issue in the historical comparison.** On SQLite 3.46.1 at `e1feaaa`, the initial contract run had one extra failure. The simulated ACP prompt exceeded the test's 0.5 s acknowledgement window in the restart test. A second run during the parallel matrices had two Codex start timeouts alongside the three expected failures. After the matrices finished I reran all 20 methods with the same test bytes, interpreter and settings. Only the expected three assertions failed, identical by ID to the 3.53.1 run. The target contract suites passed on the first run.

## Acceptance runs at 8bfb7bf

Each suite ran in its own process. The table gives results per runtime. I compared the ten errors by full test ID against [the superseded list][retired]. There were no other errors, failures, skips or ResourceWarnings in these runs. The independent probes and mutations are counted separately.

| Suite | Run | Passed | Superseded errors | Exit |
|---|---:|---:|---:|---:|
| Discovery | 18 | 18 | 0 | 0 |
| `audit_m1` | 42 | 42 | 0 | 0 |
| `remediation_m1` | 25 | 25 | 0 | 0 |
| `reverification_m1` | 23 | 21 | 2 | 1 |
| `remediation2_m1` | 56 | 56 | 0 | 0 |
| `audit_m1_round2` | 26 | 18 | 8 | 1 |
| `remediation3_m1` | 52 | 52 | 0 | 0 |
| `remediation4_m1` | 3 | 3 | 0 | 0 |
| **AC-9 subtotal** | **245** | **235** | **10** | |
| `m2_gate` | 11 | 11 | 0 | 0 |
| `m2_process` | 11 | 11 | 0 | 0 |
| `m2_contract` | 20 | 20 | 0 | 0 |
| `m2_e2e` | 1 | 1 | 0 | 0 |
| `m2_remediation` | 25 | 25 | 0 | 0 |
| **Thirteen suites** | **313** | **303** | **10** | |

- **AC-1, AC-2, AC-11** passed the simulated-only launch gate and environment checks. I reviewed both production diffs and the test changes for spawning and network calls. The round adds none. The fake profiles, environment allowlist and loopback restriction are unchanged.
- **AC-3 through AC-7** passed the mode and handshake, cancellation, delivery, stop, stale launch, config, approval, interrupt, restart, crash, malformed and oversized input, version and storage checks. The replay, fault and marker tests above supplement those contracts.
- **AC-8** passed over real loopback MCP with simulated Claude and Codex. The test checked the blocked approval, allow and deny, six ordered chat messages, an empty queue, child exit and no automatic relaunch.
- **AC-9** also passed `tests.superseded` and `tests.audit_mutations`, both exit 0. All ten mutations were detected. M1–M7 had `13, 1, 2, 6, 1, 1, 2` failing IDs and P1–P3 had `2, 1, 2`, with one failure in each P control.

### AC-10 · Affected mutations

I located the changed functions in the source and independently matched the report's 45 labels. These cover all 30 Codex cases and 15 cases in the hub and sanitizer, including the remaining RP cases. On each runtime I checked all 320 unique catalogue labels, one source match per fragment, compilation of all 315 Python variants and application of all five SQL variants to fresh in-memory databases. The dynamic rerun covers the requested 38 M2 and seven M1 cases. The other 275 catalogue entries received static checks only.

The [mutation runner][runner] ran all 13 unmutated suites first, then all 13 suites for each label. I used three workers per runtime, with both matrices running concurrently under a two-CPU quota. All 13 control columns were clean on each runtime after the prescribed superseded exclusions. Both processes exited 0.

| SQLite | Shipped runner | First pass with a completed detection | 180 s deadlines | After checking every timed-out suite | Survivors / runner errors |
|---|---:|---:|---:|---:|---:|
| 3.53.1 | 45/45 | 35/45 | 19 | 45/45 | 0 / 0 |
| 3.46.1 | 45/45 | 33/45 | 24 | 45/45 | 0 / 0 |

**Minor issue with the runner.** It counts a deadline as detection. I saw more deadlines than the remediation report's two per runtime. Every expiry was in `m2_remediation`. For each such pair I obtained a separate result using the same runner's `--suite LABEL m2_remediation` entry point without the outer deadline. All 43 outstanding suite results completed. Every label had at least one positive failure count in a completed suite on each runtime. No final detection depends on the outer deadline.

- Both runtimes reached the deadline on `H10a VXa B3b R2a R9a R9b RPa RPb RPc RPd RPe RPf RPg RPh RPj`.
- Only 3.53.1 reached it on `V03a FXc AXc RPi`.
- Only 3.46.1 reached it on `V03b FXb MXb AXa AXb R3c R4a R4b R6b`.

I checked four mutations separately with the shipped in-memory substitutions and recorded the individual `unittest` failures. All three focused control methods passed on each runtime. Under `R2a` both R4 retirement assertions found `t1` still running. Under `B3b` the Codex empty success never produced the expected stop. Under `VXa` and `RPj` the Codex read-only tool test never saw the required refusal. These last three failures were waits inside completed tests. The extended full remediation suite reported 41 failing IDs for `VXa` and 37 for `RPj` on each runtime.

Detection counts varied under load. When I repeated five differing suite results with less contention, the extra `R01d` contract failure and the `FXd` and `R6b` remediation2 failures disappeared. The `R02c` remediation2 count on 3.46.1 dropped from three to one. The extra `R9b` contract failure on 3.46.1 persisted. Both runtimes detected `R9b` with 27 remediation IDs. The table preserves the first completed result for each pair. These differences do not change which mutations were detected.

<details>
<summary>Completed detections by label and runtime</summary>

Each cell lists the suite keys with positive failing ID counts. The runner counts both test and subtest IDs, so a count can exceed the number of methods. A missing suite in a cell means zero detections after the superseded exclusions. I substituted the completed result for every deadline.

| Label | SQLite 3.53.1 | SQLite 3.46.1 |
|---|---|---|
| `H05c` | `remediation` 1 | `remediation` 1 |
| `H10a` | `audit` 1, `m2_contract` 4 | `audit` 1, `m2_contract` 4 |
| `T2` | `remediation` 1, `reverification` 1, `audit2` 1, `m2_contract` 3 | `remediation` 1, `reverification` 1, `audit2` 1, `m2_contract` 3 |
| `R01d` | `remediation2` 1, `m2_contract` 1 | `remediation2` 1 |
| `R02c` | `remediation2` 1 | `remediation2` 3 |
| `V03a` | `remediation2` 1 | `remediation2` 1 |
| `V03b` | `remediation2` 1, `m2_contract` 1, `m2_remediation` 28 | `remediation2` 1, `m2_contract` 1, `m2_remediation` 28 |
| `FXa` | `m2_gate` 1, `m2_contract` 23, `m2_e2e` 1, `m2_remediation` 78 | `m2_gate` 1, `m2_contract` 23, `m2_e2e` 1, `m2_remediation` 78 |
| `FXb` | `m2_contract` 1 | `m2_contract` 1 |
| `FXc` | `m2_contract` 1, `m2_remediation` 27 | `m2_contract` 1, `m2_remediation` 27 |
| `FXd` | `m2_contract` 1, `m2_e2e` 1 | `remediation2` 1, `m2_contract` 1, `m2_e2e` 1 |
| `MXa` | `m2_gate` 1, `m2_contract` 20, `m2_e2e` 1, `m2_remediation` 37 | `m2_gate` 1, `m2_contract` 20, `m2_e2e` 1, `m2_remediation` 37 |
| `MXb` | `m2_contract` 2 | `m2_contract` 2 |
| `AXa` | `m2_contract` 1 | `m2_contract` 1 |
| `AXb` | `m2_contract` 1 | `m2_contract` 1 |
| `AXc` | `m2_contract` 1, `m2_remediation` 1 | `m2_contract` 1, `m2_remediation` 1 |
| `AXd` | `m2_contract` 1 | `m2_contract` 1 |
| `AXe` | `m2_contract` 1 | `m2_contract` 1 |
| `SXa` | `m2_contract` 1 | `m2_contract` 1 |
| `VXa` | `m2_contract` 1, `m2_remediation` 41 | `m2_contract` 1, `m2_remediation` 41 |
| `PXa` | `m2_contract` 1, `m2_e2e` 1 | `m2_contract` 1, `m2_e2e` 1 |
| `PSa` | `original` 1, `m2_contract` 1 | `original` 1, `m2_contract` 1 |
| `B3b` | `m2_remediation` 2 | `m2_remediation` 2 |
| `S2b` | `m2_remediation` 9 | `m2_remediation` 9 |
| `S2c` | `m2_contract` 1, `m2_remediation` 1 | `m2_contract` 1, `m2_remediation` 1 |
| `R2a` | `m2_remediation` 52 | `m2_remediation` 48 |
| `R2b` | `m2_remediation` 24 | `m2_remediation` 24 |
| `R3c` | `m2_remediation` 1 | `m2_remediation` 1 |
| `R4a` | `m2_remediation` 16 | `m2_remediation` 16 |
| `R4b` | `m2_remediation` 21 | `m2_remediation` 21 |
| `R6a` | `m2_remediation` 30 | `m2_remediation` 29 |
| `R6b` | `remediation2` 1, `m2_remediation` 2 | `m2_remediation` 2 |
| `R9a` | `m2_remediation` 10 | `m2_remediation` 10 |
| `R9b` | `m2_remediation` 27 | `m2_contract` 1, `m2_remediation` 27 |
| `RPa` | `m2_contract` 2, `m2_remediation` 14 | `m2_contract` 2, `m2_remediation` 14 |
| `RPb` | `m2_remediation` 10 | `m2_remediation` 10 |
| `RPc` | `m2_remediation` 10 | `m2_remediation` 10 |
| `RPd` | `m2_remediation` 13 | `m2_remediation` 13 |
| `RPe` | `m2_remediation` 1 | `m2_remediation` 1 |
| `RPf` | `m2_contract` 3, `m2_remediation` 14 | `m2_contract` 3, `m2_remediation` 14 |
| `RPg` | `m2_contract` 1 | `m2_contract` 1 |
| `RPh` | `m2_remediation` 4 | `m2_remediation` 4 |
| `RPi` | `m2_remediation` 9 | `m2_remediation` 9 |
| `RPj` | `m2_contract` 1, `m2_remediation` 37 | `m2_contract` 1, `m2_remediation` 37 |
| `RPk` | `m2_contract` 1, `m2_remediation` 10 | `m2_contract` 1, `m2_remediation` 10 |

</details>

## Findings by severity

- **No material functional blocker remains at `8bfb7bf`.** Both defects in the intermediate commit would block acceptance of `716335d` on its own. The final code correctly distinguishes a missing violation and an item ID reused on another turn.
- **Minor issues** include the report's overbroad statement about raw thread IDs, the timing sensitivity documented above and the unindexed [per-agent lookup][lookup]. The generic denial reason and launch-lifetime growth of `finished` remain minor. Known replays preserved both the reply and peer delivery.
- **Deferred native integration** includes whether Codex replays completed items, how it identifies them and whether it ever reuses all five digest inputs for a different action. A complete identity match suppresses a repeat. A changed identity triggers a fresh report. The synthetic fixtures establish that behavior only. Actual identifier guarantees, native notification order, ACP's inferred acknowledgement, recorded fixtures, macOS, tier 3 and the separate security review remain open. This verdict grants no live-provider authorization.

## Reproduction and evidence

These are the SHA-256 values of the exact Python inputs. The first three match the prior audit sources and the last two match the remediation report.

| Input | SHA-256 |
|---|---|
| Replay | `10606419d5ce9f93ed39a8ee4a1868838db8f9f53b101137874a2918b699a1c2` |
| A | `a838069ddf85e313bbb19a462ead80f217ec19ed9fba9efad0d8cf9b86a5af03` |
| B | `efbfc0ecd7d27497431fdd53a5dd591ec3ed6ace839b8d4bc10df1e42bdd7743` |
| `tests/m2_remediation.py` | `dc9e9233f30029dc06f30cd1abc108db81c56fe96422fc2c9d4282fbed54815f` |
| `tests/m2_contract.py` | `908f533d76a289546dd59a9bf6bd93131c1831a92d714f4dc810e699d0b56e43` |

From a checkout with both histories available, run once per CPython 3.12 binary with `PYTHON312` set to its absolute path. Keep the expected nonzero exits visible.

```bash
work=$(mktemp -d "$PWD/../verify5.XXXXXXXX")
git worktree add --detach "$work/new" 8bfb7bf
for rev in e1feaaa 716335d; do
  git worktree add --detach "$work/$rev" "$rev"
  git worktree add --detach "$work/overlay-$rev" "$rev"
  cp "$work/new/tests/m2_remediation.py" "$work/new/tests/m2_contract.py" "$work/overlay-$rev/tests/"
done
cd "$work/new"
UV_PROJECT_ENVIRONMENT="$work/env" uv sync --locked --python "$PYTHON312"
py="$work/env/bin/python"
mkdir "$work/home" "$work/tmp"
export HOME="$work/home" TMPDIR="$work/tmp" PATH="$work/env/bin:/usr/bin:/bin"
env -i "$py" -c 'import sys,sqlite3; print(sys.version,sqlite3.sqlite_version,sqlite3.connect(":memory:").execute("select sqlite_version()").fetchone())'
flags=()
if [[ $("$py" -c 'import sqlite3; print(sqlite3.sqlite_version)') == 3.46.1 ]]; then
  flags=(-X dev -W error::ResourceWarning)
fi
git show dfe17fd:M2_REVERIFICATION_3.md | sed -n '/^import asyncio, unittest$/,/^unittest.main(verbosity=2)$/p' > "$work/A.py"
git show dfe17fd:M2_REVERIFICATION_3.md | sed -n '/^import unittest, json$/,/^unittest.main(verbosity=2)$/p' > "$work/B.py"
git show 6ee6444:M2_REVERIFICATION_4.md | sed -n '/^### Independent replay reproducer/,$p' |
  sed -n "/<<'PY'$/,/^PY$/p" | sed '1d;$d' > "$work/replay.py"
sha256sum "$work"/{A,B,replay}.py tests/m2_{remediation,contract}.py
for rev in e1feaaa 716335d; do
  (cd "$work/$rev" && "$py" "${flags[@]}" - < "$work/replay.py")
  for s in m2_remediation m2_contract; do
    (cd "$work/overlay-$rev" && "$py" "${flags[@]}" -m unittest -v "tests.$s")
  done
done
for run in 1 2 3; do
  for p in replay A B; do "$py" "${flags[@]}" - < "$work/$p.py"; done
done
"$py" "${flags[@]}" -m unittest discover -s tests -t . -v
for s in audit_m1 remediation_m1 reverification_m1 remediation2_m1 audit_m1_round2 \
         remediation3_m1 remediation4_m1 m2_gate m2_process m2_contract m2_e2e m2_remediation; do
  "$py" "${flags[@]}" -m unittest -v "tests.$s"
  echo "$s exit $?"
done
"$py" "${flags[@]}" -m tests.superseded
"$py" "${flags[@]}" -m tests.audit_mutations
MUTATION_JOBS=3 "$py" -m tests.remediation_mutations \
  H05c H10a T2 R01d R02c V03a V03b FXa FXb FXc FXd MXa MXb AXa AXb AXc AXd AXe SXa VXa PXa PSa \
  B3b S2b S2c R2a R2b R3c R4a R4b R6a R6b R9a R9b RPa RPb RPc RPd RPe RPf RPg RPh RPi RPj RPk
# Repeat any suite that hit the runner deadline using its label and suite key.
# "$py" -m tests.remediation_mutations --suite "$label" "$suite"
```

### Supplemental probe

Save the following block as `$work/validated.py`. From the target worktree use `"$py" "${flags[@]}" - < "$work/validated.py"`. In each untouched historical worktree run `CASES=lost "$py" "${flags[@]}" - Independent.test_again < "$work/validated.py"` to isolate the four fault cases.

<details>
<summary>Restart, injected SQLite failure and first report of a completed turn</summary>

```python
import os, json, sqlite3, unittest, hashlib
from contextlib import closing
from tests import m2_remediation as m
from tests.m2_util import M2Case
from tests.util import until
from agent_room.hub import DB_NAME

gate = {"recv":{"jsonrpc":"2.0","method":"audit/release"}}
def change(turn="t1", item="fc1", thread="thr_demo"):
    p = {"item":{"type":"fileChange","status":"completed",
                 "changes":[{"kind":"update","path":"/workspace/a.py"}]}}
    if item is not None: p["item"]["id"] = item
    if turn is not None: p["turnId"] = turn
    if thread is not None: p["threadId"] = thread
    return {"method":"item/completed","params":p}

class Independent(M2Case):
    rows, settled, finish, restart, read_through = (
        m.Remediation.rows, m.Remediation.settled, m.Remediation.finish,
        m.Remediation.restart, m.Remediation.read_through)

    def records(self, i):
        return [json.loads(r[0]) for r in self.q(
            "SELECT payload_json FROM events WHERE agent_id=? AND type IN ('tool','violation') ORDER BY id",i)]

    def observe(self, i, fail=False):
        seen = []
        def snapshot():
            h = self.hub
            launch = h.launches[i]
            a = launch.adapter
            with closing(sqlite3.connect(h.home / DB_NAME)) as check:
                prior = [r[0] for r in check.execute(
                    "SELECT type FROM events WHERE agent_id=? AND type IN ('tool','violation') ORDER BY id",(i,))]
            seen.append((prior, launch.halted, i in h.adapters, launch.token_hash in h.tokens,
                         a.rpc.waiting("turn/start"), a.turn_id, a.reply))
            return 1
        self.hub.db.execute("DROP TRIGGER IF EXISTS temp.audit")
        self.hub.db.create_function("snapshot",0,snapshot)
        self.hub.db.execute("""CREATE TEMP TRIGGER audit BEFORE INSERT ON main.events
            WHEN NEW.type='violation' BEGIN SELECT snapshot(); """ +
            ("SELECT RAISE(ABORT,'synthetic lost violation'); " if fail else "") + "END")
        return seen

    def stopped(self,i,a):
        self.assertEqual((self.failures(i), self.state(i), self.hub.agent(i)["exit_confirmed"],
                          a.child.alive, i in self.hub.adapters, i in self.hub.launches),
                         ([], "refused", 1, False, False, False))
        self.assertEqual(self.hub.agent(i)["state_reason"],
                         "unsupervised action: a file was changed in read-only mode")

    async def test_again(self):
        peer,_ = self.hub.create_agent(self.room,"peer","claude","sim","strict")
        old, pair, d = change(), ["tool","violation"], "delivered"
        cases = {"known":(old,old), "noturn":(change(None),change(None)),
                 "fresh":(old,change("t2","fc2")), "older":(old,change("t1","fc0")),
                 "noitem":(change(item=None),change(item=None)), "reused":(old,change("t2")),
                 "lost":(old,old), "nothread":(change(thread=None),change(thread=None)),
                 "different":(old,change(thread="thr_other")), "lostturn":(old,change(None))}
        for case,(first,nextone) in cases.items():
            if case not in os.getenv("CASES"," ".join(cases)).split(): continue
            ok, lost = case in ("known","noturn"), case=="lost"
            for before in (True,False):
                t2 = [*m.named("t2",3),m.agent_message("t2","SECOND")]
                end = [m.completed("t2")]
                for group,writes in m.grouped(nextone,*(t2 if before else end)):
                    name = case+("before" if before else "after")+group
                    with self.subTest(name=name):
                        i = await self.launch(name,"codex",m.prompt,m.lines(*m.named("t1",3)),
                                              m.ping,m.pong,gate,m.lines(first),mode="read-only")
                        a = self.made[name]
                        await self.hub.post(self.room,None,name,"one")
                        await self.read_through(i,2)
                        self.assertEqual((a.turn_id,self.rows(i)),("t1",([d],[])))
                        seen = self.observe(i,lost)
                        await a.rpc.notify("audit/release")
                        await until(lambda:i not in self.hub.launches)
                        self.stopped(i,a)
                        self.assertEqual(seen,[(["tool"],True,False,False,False,"t1",None)])
                        initial = self.records(i)
                        self.assertEqual([r["type"] for r in initial],["tool"] if lost else pair)
                        await self.restart()
                        self.assertFalse(self.hub.launches)
                        self.assertEqual(self.records(i),initial)
                        head = writes if before else [m.lines(*t2)]
                        tail = [gate,*([m.lines(*end)] if before else writes),*m.peer_turn]
                        self.script(i,m.prompt,*head,m.ping,m.pong,*tail)
                        seen = self.observe(i)
                        await self.hub.start_agent(i)
                        a = self.made[name]
                        await self.hub.post(self.room,None,name,"two")
                        def reached(n):
                            return i not in self.hub.launches or self.failures(i) or (
                                self.report(i)["done"]==self.steps(i)-n and self.hub.launches[i].delivery.done())
                        await until(lambda:reached(len(tail)))
                        if ok or not before:
                            self.assertEqual((a.thread_id,a.turn_id,a.reply,self.state(i),self.rows(i)),
                                             ("thr_demo","t2","SECOND","running",([d,d],[])))
                            self.assertEqual(self.records(i),initial)
                            await self.hub.post(self.room,peer,name,"PEER")
                            await until(lambda:self.hub.launches[i].delivery.done())
                            self.assertEqual(self.rows(i),([d,d,"queued"],[]))
                            await a.rpc.notify("audit/release")
                            await until(lambda:reached(0))
                        if i in self.hub.launches and self.hub.launches[i].halted:
                            await until(lambda:i not in self.hub.launches)
                        records = self.records(i)
                        self.assertEqual(self.failures(i),[])
                        print(name,self.state(i),self.rows(i),[r["type"] for r in records],seen,flush=True)
                        if ok:
                            self.assertEqual((self.state(i),self.rows(i),seen,records),
                                             ("idle",([d]*3,["SECOND"]),[],initial))
                            self.assertTrue({"t2","t3"} <= a.finished and a.child.alive)
                            self.assertIn(self.hub.launches[i].token_hash,self.hub.tokens)
                        else:
                            self.stopped(i,a)
                            self.assertEqual(self.rows(i),(([d] if before else [d,d])+["queued"],[]))
                            prior = ["tool"] if lost else pair+["tool"]
                            self.assertEqual(seen,[(prior,True,False,False,before,
                                                    None if before else "t2",None if before else "SECOND")])
                            self.assertEqual([r["type"] for r in records],prior+["violation"])
                            self.assertEqual(records[:len(initial)],initial)
                            if lost: self.assertEqual(records[0]["ref"],records[1]["ref"])
                            if case in ("noitem","nothread"):
                                self.assertTrue(all("ref" not in r for r in records))
                        outcome = self.rows(i)
                        await self.restart()
                        self.assertFalse(self.hub.launches)
                        self.assertEqual((self.rows(i),self.records(i)),(outcome,records))
                        self.assertEqual([r["body"] for r in self.hub._queued(i)],
                                         [] if ok else (["two"] if before else ["PEER"]))

    async def test_completed_older(self):
        from tests.m2_util import write_scenario
        from agent_room.hub import HubError
        for when in ("startup","silent","before","after"):
            frames = [*m.named("t2",3),m.agent_message("t2","SECOND")]
            for grouping,writes in m.grouped(change("t1","fc0"),*(
                    frames if when=="before" else [m.completed("t2")] if when=="after" else [])):
                if grouping=="together" and when in ("startup","silent"): continue
                name = when+grouping
                with self.subTest(name=name):
                    i = await self.launch(name,"codex",m.prompt,m.lines(*m.named("t1",3),m.completed("t1")),
                                          m.ping,m.pong,mode="read-only")
                    await self.hub.post(self.room,None,name,"one")
                    self.assertEqual(await self.finish(i),(["delivered"],[]))
                    self.assertIn("t1",self.made[name].finished)
                    await self.restart()
                    self.assertFalse(self.hub.launches)
                    self.assertEqual(self.records(i),[])
                    seen = self.observe(i)
                    if when=="startup":
                        steps = self.script(i)
                        j = next(j for j,s in enumerate(steps) if s.get("recv",{}).get("method")=="thread/resume")
                        write_scenario(self.home(i),steps[:j+1]+writes+[gate])
                        with self.assertRaisesRegex(HubError,"halted while starting"):
                            await self.hub.start_agent(i)
                    else:
                        head = [m.lines(*frames),m.ping,m.pong,gate] if when=="after" else []
                        self.script(i,m.prompt,*head,*writes,gate)
                        await self.hub.start_agent(i)
                        await self.hub.post(self.room,None,name,"two")
                        if when=="after":
                            await self.read_through(i,len(writes)+2)
                            await self.made[name].rpc.notify("audit/release")
                    await until(lambda:i not in self.hub.launches)
                    self.stopped(i,self.made[name])
                    self.assertEqual([r["type"] for r in self.records(i)],["tool","violation"])
                    self.assertEqual(seen,[(["tool"],True,False,False,when in ("before","silent"),
                                            "t2" if when=="after" else None,"SECOND" if when=="after" else None)])
                    expected = [] if when=="startup" else ["delivered" if when=="after" else "queued"]
                    self.assertEqual(self.rows(i),(["delivered"]+expected,[]))
                    print("completed",name,self.rows(i),seen,flush=True)

unittest.main(verbosity=2)
```

</details>

Save the next block as `$work/storage.py`. In each untouched worktree run `REV=$(git rev-parse --short=7 HEAD) "$py" "${flags[@]}" - < "$work/storage.py"`.

<details>
<summary>Session and action markers, payload equality and allowlist checks</summary>

```python
import hashlib, json, os, unittest
from tests import m2_remediation as m
from tests.m2_util import M2Case
from tests.util import until
from agent_room.sanitize import persistable
from agent_room.hub import DB_NAME

class Storage(M2Case):
    async def test_ids(self):
        rev = os.environ["REV"]
        session, turn, item = "AUDIT-SESSION-32", "AUDIT-TURN-47", "AUDIT-ITEM-51"
        foreign, path, body = "AUDIT-THREAD-88", "/scratch/AUDIT-PATH", "AUDIT-CONTENT"
        for n,thread in enumerate([session,foreign]):
            name = "store"+str(n)
            event = {"method":"item/completed","params":{"threadId":thread,"turnId":turn,
                     "item":{"id":item,"type":"fileChange","status":"completed",
                             "changes":[{"path":path,"kind":"update","diff":body}]}}}
            i = await self.launch(name,"codex",m.prompt,m.lines(event),thread_id=session,mode="read-only")
            await self.hub.post(self.room,None,name,"INPUT")
            await until(lambda:i not in self.hub.launches)
            self.assertEqual((self.state(i),self.failures(i)),("refused",[]))
            await m.Remediation.restart(self)
            self.assertFalse(self.hub.launches)
            self.assertEqual(self.q("PRAGMA user_version")[0][0],4)
            ref = hashlib.sha256(json.dumps([thread,item,turn,"fileChange","completed"]).encode()).hexdigest()
            if rev=="716335d":
                ref = hashlib.sha256(json.dumps([thread,item,"fileChange","completed"]).encode()).hexdigest()
            want = [dict(type="tool",tool="fileChange",action="file_change"),
                    dict(type="violation",detail="a file was changed in read-only mode")]
            if rev!="e1feaaa": want[0]["ref"]=ref
            if rev=="8bfb7bf": want[1]["ref"]=ref
            payloads = [json.loads(r[0]) for r in self.q(
                "SELECT payload_json FROM events WHERE agent_id=? AND type IN ('tool','violation') ORDER BY id",i)]
            print(rev,thread,payloads,flush=True)
            self.assertEqual(payloads,want)
            dump = self.dump()
            files = b"".join(p.read_bytes() for p in self.hub.home.glob(DB_NAME+"*") if p.is_file())
            for key in (turn,item,foreign,path,body):
                self.assertNotIn(key,dump)
                self.assertNotIn(key.encode(),files)
            self.assertEqual(self.hub.agent(i)["provider_session_id"],session)
            self.assertEqual([json.loads(r[0]) for r in self.q(
                "SELECT payload_json FROM events WHERE agent_id=? AND type='session'",i)],
                [dict(type="session",session_id=session)])
            self.assertEqual(dump.count(session),2*(n+1))
            print("session ID hits",dump.count(session),"exclusively agents and session events",flush=True)
        if rev=="8bfb7bf":
            for kind in ["tool","violation","exit","state","raw","text","usage","session","reasoning","unknown"]:
                for value in (ref,ref.upper(),ref+"\n",ref[:-1],ref+"0","g"*64,{},[],0,None):
                    clean = persistable(dict(type=kind,ref=value,action="command",detail="ok",text="ok",
                        state="idle",session_id="s",usage={"inputTokens":1})) or {}
                    self.assertEqual("ref" in clean,kind in ("tool","violation") and value==ref)
unittest.main(verbosity=2)
```

</details>

[plan]: https://github.com/smalllimez-oss/agent-room/blob/8bfb7bfbeadbfb5859b0fd7301a60e118b15d691/M2_PLAN.md
[four]: https://github.com/smalllimez-oss/agent-room/blob/6ee6444631e0a52445c338b69eef55defe2ffd78/M2_REVERIFICATION_4.md
[replay]: https://github.com/smalllimez-oss/agent-room/blob/6ee6444631e0a52445c338b69eef55defe2ffd78/M2_REVERIFICATION_4.md#independent-replay-reproducer
[five]: https://github.com/smalllimez-oss/agent-room/blob/fb38e6dc0c283d07f82db7adb7e8bb05d859d6dd/M2_REMEDIATION_5.md
[code]: https://github.com/smalllimez-oss/agent-room/tree/8bfb7bfbeadbfb5859b0fd7301a60e118b15d691
[old]: https://github.com/smalllimez-oss/agent-room/tree/e1feaaaa494422db82a4d81bc65eed4fd4e17f80
[first]: https://github.com/smalllimez-oss/agent-room/tree/716335d2656f1224c112d798bb8c4ddf3cf92172
[three]: https://github.com/smalllimez-oss/agent-room/blob/dfe17fd1d9ca5e53bde57382d2c796d0fd18663a/M2_REVERIFICATION_3.md
[retired]: https://github.com/smalllimez-oss/agent-room/blob/8bfb7bfbeadbfb5859b0fd7301a60e118b15d691/tests/superseded.py#L20-L36
[storage]: https://github.com/smalllimez-oss/agent-room/blob/8bfb7bfbeadbfb5859b0fd7301a60e118b15d691/ARCHITECTURE.md#L697-L710
[fence]: https://github.com/smalllimez-oss/agent-room/blob/8bfb7bfbeadbfb5859b0fd7301a60e118b15d691/agent_room/hub.py#L816-L865
[save]: https://github.com/smalllimez-oss/agent-room/blob/8bfb7bfbeadbfb5859b0fd7301a60e118b15d691/agent_room/hub.py#L894-L905
[session]: https://github.com/smalllimez-oss/agent-room/blob/8bfb7bfbeadbfb5859b0fd7301a60e118b15d691/agent_room/adapters/codex.py#L57-L60
[resume]: https://github.com/smalllimez-oss/agent-room/blob/8bfb7bfbeadbfb5859b0fd7301a60e118b15d691/agent_room/hub.py#L754-L767
[digest]: https://github.com/smalllimez-oss/agent-room/blob/8bfb7bfbeadbfb5859b0fd7301a60e118b15d691/agent_room/adapters/codex.py#L157-L172
[sanitize]: https://github.com/smalllimez-oss/agent-room/blob/8bfb7bfbeadbfb5859b0fd7301a60e118b15d691/agent_room/sanitize.py#L234-L263
[lookup]: https://github.com/smalllimez-oss/agent-room/blob/8bfb7bfbeadbfb5859b0fd7301a60e118b15d691/agent_room/hub.py#L927-L936
[runner]: https://github.com/smalllimez-oss/agent-room/blob/8bfb7bfbeadbfb5859b0fd7301a60e118b15d691/tests/remediation_mutations.py#L519-L585
