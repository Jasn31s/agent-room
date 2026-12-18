# M2 remediation 2: the remaining AC-4 and AC-6 failures of the reverification

Status: correction on branch `claude/loving-bell-ttkwly`, 2026-12-17. It answers the HOLD in
[M2_REVERIFICATION.md](https://github.com/smalllimez-oss/agent-room/blob/b1960e6/M2_REVERIFICATION.md)
(`audit/m2-independent` at `b1960e6`), which reverified `3375b2a`. The audit branch is unchanged. Nothing is merged
into `main`, and M3 has not started. Independent acceptance remains with the auditor.

The reverification accepted AC-1, AC-2, AC-3, AC-5, AC-7, AC-8, AC-9, AC-10 and AC-11. This change touches only
the ACP and Codex adapters and the JSON-RPC client, and those nine still pass (results below). Live provider
execution stays disabled: every test uses the simulated CLIs in `tests/fakes/` and synthetic fixtures.

| Commit | Content |
|---|---|
| `3375b2a` | Start: the first remediation, as reverified |
| `502fd61` | The corrections, the regressions, a test synchronization fix, seven mutation cases |
| this report's commit | `M2_REMEDIATION_2.md`, and a README link |

## Corrections

All three failures had the same shape. When several JSON lines reach the reader in one chunk, the reader handles
them all before any task they wake can run, so a check made later in an awaiting task sees a state the lines had
already moved past. Each correction now decides **as of the line being read**, so the outcome is the same whether
the CLI wrote the lines apart or together.

| Failure | Correction | Where |
|---|---|---|
| **1. ACP accepts text after the prompt was answered.** A refusal and a late chunk in one write: the row was marked delivered and `LATE` stored. | `JsonRpc.waiting(method)` says whether a call of that method is sent and still unanswered. The reader settles an answer while reading its line, so the answer counts from that line on. ACP takes turn output (acknowledgement, reply text, tool events) only while `session/prompt` is waiting; anything after the answer, refusal or success, is no part of the prompt. Output read before the answer is kept, in order. The same check replaces the earlier `self.prompts` test for history replayed by `session/load`. | `jsonrpc.py`, `acp.py` |
| **2. A completed Codex turn receives the next interrupt.** `turn/start` answer, `turn/started` and `turn/completed` in one write: the send resumed after the completion and made `t1` current again, and the next interrupt went to `t1`. | A turn Codex reports completed is retired (`self.finished`) and never becomes current again, from a late `turn/start` answer or a late `turn/started`. An interrupt is refused while no current turn is named and, once one is, goes to that turn only. | `codex.py` |
| **3. Invalid payloads count as acceptance.** An ACP update without `content`, `stopReason: ""` and a Codex turn id `""` all marked the row delivered. | Only usable evidence acknowledges. An ACP turn update must carry what the pinned schema requires of its kind: `content` with a `type` for message and thought chunks, `toolCallId` (and `title` for `tool_call`) for tool updates, `entries` for a plan. A malformed update is ignored: no acknowledgement, no content, no tool event, and the prompt waits for a valid answer. A prompt answer must carry a `stopReason` of the pinned schema's set (`end_turn`, `max_tokens`, `max_turn_requests`, `refusal`, `cancelled`). A Codex turn id must be a non-empty string. An unusable success with no earlier acceptance follows the existing uncertain path: the launch ends and the message stays queued. | `acp.py`, `codex.py` |

**Test synchronization (the reverification's minor race).** `test_a_line_longer_than_the_limit_never_reaches_the_adapter`
could read the chat rows after the first result made the agent idle and before `FINAL` was stored. It now waits for
`FINAL` in the stored rows before asserting. The test only checked too early; the code was not at fault.

## Regression tests

`tests/m2_remediation.py`, new class `Reverification`. It follows the audit's three probe methods, with their frames
and payloads. Each frame case runs twice, with the lines written apart (300 ms between writes) and together (one
write, read in one chunk), and must give the same outcome both ways.

| Test | Audit case | Asserts, for both groupings |
|---|---|---|
| `test_r1_acp_output_after_the_prompt_is_answered_is_no_part_of_it` | 1, plus valid output before the answer | Refusal, then `LATE`: one `queued` row, no reply, no tool event. `EARLY`, success, then `LATE`: one `delivered` row, reply `EARLY` only. |
| `test_r2_a_completed_codex_turn_is_never_interrupted` | 2, plus a later named turn | After `t1` completes the adapter has no current turn. With the second `turn/start` unanswered, an interrupt raises and nothing is sent. Once `t2` is named, an interrupt reaches the CLI with `turnId: "t2"`, which the fake asserts. |
| `test_r3_unusable_evidence_never_counts_as_acceptance` | 3, all three rows | ACP update without `content`, then a refusal: `queued`, agent `idle`. ACP `stopReason: ""` and Codex turn id `""`: `queued`, agent `stopped` with "CLI exited: …". |

All assertions are direct; none relies on a poll expiring.

### Failing before, passing after

The same `tests/m2_remediation.py`, from `502fd61`, run against `3375b2a` in a detached worktree and against `502fd61`:

| Revision | CPython 3.12.13, SQLite 3.53.1 | CPython 3.12.3, SQLite 3.46.1 |
|---|---|---|
| `3375b2a` | 12 run, 9 passed, **6 failures** in the 3 new methods, exit 1 | 12 run, 9 passed, **6 failures** in the 3 new methods, exit 1 |
| `502fd61` | 12 run, 12 passed, exit 0 | 12 run, 12 passed, exit 0 |

The six failures at `3375b2a` were identical on both runtimes. Every one is in the "together" grouping or a payload
case; the "apart" groupings passed, which confirms the failures came only from how the lines were grouped into reads:

| Subtest | Failure at `3375b2a` |
|---|---|
| r1, together, refusal then `LATE` | `(['delivered'], ['LATE']) != (['queued'], [])` |
| r1, together, `EARLY`, success, `LATE` | `(['delivered'], ['EARLYLATE']) != (['delivered'], ['EARLY'])` (added variant) |
| r2, together | `'t1' is not None` |
| r3, missing content | `(['delivered'], []) != (['queued'], [])` |
| r3, empty `stopReason` | `(['delivered'], []) != (['queued'], [])` |
| r3, empty Codex turn id | `(['delivered'], []) != (['queued'], [])` |

These are the audit's five failures, plus the variant with valid output before the answer.

## Results

At `502fd61` with a clean tree on Linux x86-64, using uv and the locked dependencies, each suite in its own
process.

- **Primary runtime:** CPython 3.12.13 (uv-managed) with SQLite 3.53.1.
- **Comparison runtime:** CPython 3.12.3 (system) with `LD_LIBRARY_PATH` set to SQLite 3.46.1, built from
  `sqlite-autoconf-3460100.tar.gz` (SHA-256 `67d3fe6d268e6eaddcae3727fce58fcc8e9c53869bdd07a0c61e38ddf2965071`), run
  with `-X dev -W error::ResourceWarning`.

| Command suffix after `uv run --locked python -m` | Run | Primary passed / errors / failures / exit | Comparison passed / errors / failures / exit |
|---|---:|---|---|
| `unittest discover -s tests -t .` | 18 | 18 / 0 / 0 / 0 | 18 / 0 / 0 / 0 |
| `unittest -v tests.audit_m1` | 42 | 42 / 0 / 0 / 0 | 42 / 0 / 0 / 0 |
| `unittest -v tests.remediation_m1` | 25 | 25 / 0 / 0 / 0 | 25 / 0 / 0 / 0 |
| `unittest -v tests.reverification_m1` | 23 | 21 / 2 / 0 / 1 | 21 / 2 / 0 / 1 |
| `unittest -v tests.remediation2_m1` | 56 | 56 / 0 / 0 / 0 | 56 / 0 / 0 / 0 |
| `unittest -v tests.audit_m1_round2` | 26 | 18 / 8 / 0 / 1 | 18 / 8 / 0 / 1 |
| `unittest -v tests.remediation3_m1` | 52 | 52 / 0 / 0 / 0 | 52 / 0 / 0 / 0 |
| `unittest -v tests.remediation4_m1` | 3 | 3 / 0 / 0 / 0 | 3 / 0 / 0 / 0 |
| **M1, 8 suites** | **245** | **235 / 10** | **235 / 10** |
| `unittest -v tests.m2_gate` | 11 | 11 / 0 / 0 / 0 | 11 / 0 / 0 / 0 |
| `unittest -v tests.m2_process` | 11 | 11 / 0 / 0 / 0 | 11 / 0 / 0 / 0 |
| `unittest -v tests.m2_contract` | 20 | 20 / 0 / 0 / 0 | 20 / 0 / 0 / 0 |
| `unittest -v tests.m2_e2e` | 1 | 1 / 0 / 0 / 0 | 1 / 0 / 0 / 0 |
| **The twelve functional suites** | **288** | **278 / 10** | **278 / 10** |
| `unittest -v tests.m2_remediation` | 12 | 12 / 0 / 0 / 0 | 12 / 0 / 0 / 0 |
| **Thirteen suites** | **300** | **290 / 10** | **290 / 10** |
| `tests.superseded` | | exit 0 | exit 0 |
| `tests.audit_mutations` | | 10 of 10 detected, exit 0 | 10 of 10 detected, exit 0 |

There were no skips and no ResourceWarnings. The ten errors are exactly the superseded migration tests listed in
`tests/superseded.py`.

`tests.audit_mutations` gave the same counts on both runtimes, matching M1_FOLLOWUP.md:
- M1 to M7: `13, 1, 2, 6, 1, 1, 2`;
- P1 to P3: `2, 1, 2`, with each P control failing once.

`tests.m2_process` has the same number of tests as before; its id-correlation test now also checks
`JsonRpc.waiting`.

**How the nine accepted criteria stay accepted:**
- **AC-1, AC-2, AC-11:** `tests.m2_gate`, and the AC-11 review. No spawn or network call was added.
- **AC-3:** the contract suite's argv and message checks per provider and mode. The fixtures are unchanged, so every
  update and answer they send passes the new evidence checks.
- **AC-5, AC-7, AC-8:** the approval, storage and end-to-end tests.
- **AC-9:** the M1 rows above.
- **AC-10:** the mutation results below.

### Mutations

I ran the affected cases: every M2 case in the three changed modules (`adapters.acp`, `adapters.codex`,
`adapters.jsonrpc`), 41 labels including the seven new ones. Each case ran against all thirteen suites with the
unmutated control first:

```bash
MUTATION_JOBS=3 uv run --locked python -m tests.remediation_mutations <labels>
```

| Runtime | Control | Detected | Survived | Could not run | Hung | Exit |
|---|---|---|---|---|---|---|
| CPython 3.12.13, SQLite 3.53.1 | 0 failures in each of the 13 suites | 41 | 0 | 0 | 0 | 0 |
| CPython 3.12.3, SQLite 3.46.1 | 0 failures in each of the 13 suites | 41 | 0 | 0 | 0 | 0 |

Every case was detected by failures in completed suites; none relied on the runner's 60-second deadline.

| New case | Mutation (the correction undone) |
|---|---|
| `R1a` | `JsonRpc.waiting` counts an answered call as still waiting |
| `R1b` | ACP takes turn output while its prompt task exists, as at `3375b2a` |
| `R2a` | a late `turn/start` answer makes a completed turn current again |
| `R2b` | completed turns are not retired |
| `R3a` | a malformed ACP turn update is used |
| `R3b` | any text `stopReason` is accepted |
| `R3c` | an empty Codex turn id is accepted |

`B2a` and `B3c` follow their fragments, which moved with the corrections: `B2a` now undoes the `waiting` check for
replayed history, and `B3c` the `stopReason` check. All 298 fragments of the catalogue match exactly once, and every
mutated source compiles.

The 24 M2 cases in modules this change leaves alone were not rerun: the gate and environment, `Child`, Claude and `sanitize`. They
were detected at `3375b2a` on both runtimes, and the suites only gained tests since then. The 233 M1 cases were not
rerun either; the code they mutate is unchanged.

## Remaining limitations

- **ACP acknowledgement is still an inference.** It is now narrower: the first well-formed turn update of the
  agent's own session, read while its single prompt is unanswered, or a prompt answer with a pinned `stopReason`. No
  ACP message acknowledges a prompt, and `agy` has not been run. Tier 3 must confirm which update kinds `agy` sends
  first and when, that it sends no turn output after answering a prompt, and where it replays history.
- **Late output is dropped, not kept.** Text, tools or thoughts an ACP agent sends after answering its prompt are not
  stored. A CLI that legitimately streams after its answer would lose that output. The protocol puts the answer at
  the end of the turn.
- **The evidence checks follow the pinned schema only for what acknowledgement needs.** A chunk's `content` is
  checked for a `type`; full schema validation was not added, to avoid a new dependency, even though `jsonschema` is
  in the locked environment.
- **Retired Codex turns are kept for the launch's lifetime.** It is one id per turn, and they go away when the
  launch ends.
- **Carried over unchanged** from M2_REMEDIATION.md and M2_IMPLEMENTATION.md:
  - Antigravity waits for idle instead of being steered.
  - An early Codex interrupt is refused, not queued.
  - The generic broker reason is recorded for Codex permissions requests.
  - The start-cancellation coverage is as before.
  - The fixtures are hand-written, and no real CLI has run.
  - Cleanup covers only the direct child process.
  - ACP is pinned to protocol 1, with no `agy` version.
  - ACP usage is not stored.
  - Interrupt is not yet reachable from the hub.
  - Only Linux x86-64 was tested.
  - The M1 delivery (at least once) and durability limits still apply.

## Verification commands

From a clean checkout of `502fd61`, or this report's commit, run each runtime's interpreter in a locked
environment. On the SQLite 3.46.1 runtime, add `-X dev -W error::ResourceWarning` after `python`.

Check the runtime:

```bash
uv run --locked python -c 'import sys, sqlite3; print(sys.version, sqlite3.sqlite_version)'
```

Run all thirteen suites:

```bash
uv run --locked python -m unittest discover -s tests -t .
```

```bash
for s in audit_m1 remediation_m1 reverification_m1 remediation2_m1 audit_m1_round2 remediation3_m1 remediation4_m1 m2_gate m2_process m2_contract m2_e2e m2_remediation; do uv run --locked python -m unittest -v "tests.$s"; echo "$s exit $?"; done
```

Check the superseded tests and the audit's mutations:

```bash
uv run --locked python -m tests.superseded
```

```bash
uv run --locked python -m tests.audit_mutations
```

Run the 41 affected mutation cases:

```bash
MUTATION_JOBS=3 uv run --locked python -m tests.remediation_mutations FXa FXb FXc FXd FAa FAb FAc FAd MXa MXb MAa MAb AXa AXb AXc AXd AXe AAa AAb SXa SAa VXa VAa PXa PAa B1a B1b B1c B2a B3a B3b B3c S2b S2c R1a R1b R2a R2b R3a R3b R3c
```

Run the regressions against the previous revision. Expect 12 run, 9 passed and 6 failures, all in `Reverification`:

```bash
git worktree add --detach ../m2-previous 3375b2a && cp tests/m2_remediation.py ../m2-previous/tests/ && cd ../m2-previous && uv run --locked python -m unittest -v tests.m2_remediation
```
