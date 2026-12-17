# M2 remediation: B1, B2 and B3 of the functional verification

Status: correction on branch `claude/loving-bell-ttkwly`, 2026-12-17. It answers the HOLD in
[M2_FUNCTIONAL_VERIFICATION.md](https://github.com/smalllimez-oss/agent-room/blob/d3e9cf4/M2_FUNCTIONAL_VERIFICATION.md)
(`audit/m2-independent` at `d3e9cf4`), which verified the code at `8fcdf4e`. The audit branch is unchanged. Nothing
is merged into `main`, M1 is not reopened, and M3 has not started. Independent acceptance remains with Codex.

Live provider execution stays disabled. Every test uses the simulated CLIs in `tests/fakes/` and synthetic
fixtures. Nothing here starts a vendor binary or connects anywhere but `127.0.0.1`.

| Commit | Content |
|---|---|
| `af94400` | Start: the M2 implementation as audited (`8fcdf4e`) plus its report |
| `3375b2a` | The corrections, `tests/m2_remediation.py`, ten mutation cases, test and ARCHITECTURE adjustments |
| this report's commit | `M2_REMEDIATION.md` only |

## Corrections

| Finding | Root cause | Correction | Where |
|---|---|---|---|
| **B1**, unrelated updates acknowledge a prompt | The acknowledgement was the first `session/update` of any session and any kind, and a second prompt could run beside the first, so an update could not be traced to its prompt. | An update counts as acknowledgement only if it is **of the adapter's own session** and is **turn output** (`agent_message_chunk`, `agent_thought_chunk`, `tool_call`, `tool_call_update`, `plan`). An update of another session is not used at all: no acknowledgement, no reply text, no tool event. **Only one prompt runs at a time:** `send` raises before writing anything while a prompt is open, so the hub keeps a steer queued and delivers it as a new prompt once the turn ends (§4, "if steering fails, wait for idle"). A prompt is registered before its line is written, so every update finds the prompt it belongs to. | `agent_room/adapters/acp.py` |
| **B2**, history replayed by `session/load` joins the next answer | Replayed chunks went into the same reply buffer as the next prompt's. | An update that arrives while no prompt is open is not part of any answer and produces no tool event. That covers history replayed before or after the load response, and late output. `session/load` also sets the session id before it is sent, so the agent's own mode updates during the load still count. | `agent_room/adapters/acp.py` |
| **B3**, a malformed JSON-RPC response consumes the eventual answer | `JsonRpc.feed` turned any response without `result` into `RpcError(None, "no result")`, and Codex and ACP took that as a definite refusal. | A call is resolved only by a `result` (with `error` absent or null) or by an `error` with an integer `code` and a text `message`. Anything else is left to the adapter as `raw`, and **the call keeps waiting for a valid answer** (or the acknowledgement timeout, which ends the launch). On top of the envelope, a successful answer must say what the method promises. A Codex `turn/start` result must name the turn (`turn.id`); without one the launch ends as uncertain and the message stays queued. An ACP prompt answer must carry a `stopReason`; without one, and with no turn update before it, the launch ends the same way. | `agent_room/adapters/jsonrpc.py`, `codex.py`, `acp.py` |

### Secondary findings

| Finding | Correction |
|---|---|
| A line that crosses 1 MiB in the chunk carrying its newline reached the adapter | `Child._read` also checks each completed line's length. A line longer than `MAX_LINE` is dropped whole and reported as one malformed line (`None`), however the reads split it. A line of exactly `MAX_LINE` bytes still passes. |
| An early Codex interrupt was silently lost | `CodexAdapter.interrupt()` raises `RuntimeError("no turn to interrupt: …")` when Codex has not named a running turn, so a caller learns that nothing was sent. The contract suite's interrupt test now waits for the adapter's turn id instead of the fake's progress. A future UI must show that error. Queueing the interrupt until the turn id arrives was not added. |
| Codex permissions requests left no audit row (AC-5 partial) | The adapter asks the broker before answering, so the request is recorded. The broker cannot classify `item/permissions/requestApproval` and denies it at once (`status='denied'`, `decided_by='builtin'`, reason "the request could not be classified"). The human is never asked, and the answer is still the empty grant §9 requires. All four Codex routes now reach the broker. |

ARCHITECTURE §3 (the provider table), §4 (steering) and §4 (delivery guarantees) now say that Antigravity cannot
steer and waits for idle, and that its acknowledgement is the first turn update of its own session.

## Regression tests

`tests/m2_remediation.py` turns the audit's independent reproductions into permanent tests. They use the shipped
fakes, the M2 fixtures sliced as the audit did, and a real hub with MCP over HTTP.

| Test | Audit source | What it asserts |
|---|---|---|
| `test_b1_an_update_of_another_session_is_no_acknowledgement` | B1, first row (as written) | A message chunk of session `elsewhere`, then an error answer to the prompt: the row stays `queued`, no reply is stored |
| `test_b1_an_update_that_is_no_turn_output_is_no_acknowledgement` | B1, added | The same with an `available_commands_update` of the agent's own session |
| `test_b1_a_steer_into_a_running_acp_turn_waits_for_idle` | B1, second row, **adapted** | While turn 1 runs, a human message stays `queued` and no second prompt reaches the CLI. The fake requires its `audit/ping` to be answered before any other line, and the message is sent as a new prompt once turn 1 ends: rows `delivered, delivered`, replies `AB`, `C`. |
| `test_b2_history_replayed_by_session_load_is_not_part_of_the_next_answer` | B2 (as written, plus a replayed tool call) | Hub closed and reopened, explicit resume, a user chunk, `OLD` and a completed edit replayed before the load response: replies `OLD`, `NEW`, no tool event |
| `test_b3_an_id_only_response_neither_fails_nor_completes_the_request` | B3 (as written) | Codex and ACP: `{"jsonrpc":"2.0","id":<pending id>}` before the real answer, then the turn: `delivered`, one reply |
| `test_b3_a_success_that_says_nothing_ends_the_launch` | B3, last paragraph, extended to ACP | Codex `turn/start` → `result: {}`, ACP prompt → `result: {}`: the agent is `stopped` with the reason, the row stays `queued` |
| `test_a_line_longer_than_the_limit_never_reaches_the_adapter` | line length | Claude result lines of `MAX_LINE`, `MAX_LINE+1` and `MAX_LINE+100` bytes, then `FINAL`: exactly two replies, the first padded one and `FINAL` |
| `test_an_interrupt_before_codex_names_its_turn_is_refused` | early interrupt | `turn/start` answered after 0.6 s: an interrupt before that raises and sends nothing; one after it reaches the CLI |
| `test_a_codex_permissions_request_is_recorded_as_denied` | AC-5 audit gap | One `permissions` row, `denied` by `builtin`; the fake asserts the empty grant |

**Why the steer reproduction was adapted.** The audit's scenario has the CLI receive a second prompt during the
first turn and reject it. With the correction no second prompt is ever sent while a turn runs, so that scenario would
wait forever for a line that cannot come. The adapted test asserts the outcome the audit asked for ("4 delivered, 5
queued until idle", then delivered as a fresh request). It fails on the original code: the fake receives the second
prompt where it requires its ping answer.

### Failing before, passing after

The same file, `tests/m2_remediation.py` from `3375b2a`, was run against the original code in a detached worktree of
`af94400`, and against `3375b2a`.

| Revision | CPython 3.12.13, SQLite 3.53.1 | CPython 3.12.3, SQLite 3.46.1 |
|---|---|---|
| `af94400` (original) | 9 run, **0 passed**: 10 failures (subtests counted) and 1 error, exit 1 | 9 run, **0 passed**: 10 failures and 1 error, exit 1 |
| `3375b2a` (corrected) | 9 run, 9 passed, exit 0 | 9 run, 9 passed, exit 0 |

On `af94400`, on both runtimes:

| Test | Original outcome |
|---|---|
| other session | `(['delivered'], ['OTHER']) != (['queued'], [])` |
| no turn output | `(['delivered'], []) != (['queued'], [])` |
| steer | error `KeyError: 1`: the fake received the second prompt instead of its ping answer, failed and exited, ending the launch |
| history | `(['delivered', 'delivered'], ['OLD', 'OLDNEW']) != (… ['OLD', 'NEW'])` |
| id-only, Codex | `(['queued'], 1) != (['delivered'], 1)` |
| id-only, ACP | `(['queued'], 0) != (['delivered'], 1)` |
| empty success, Codex and ACP | `condition not met in time`: the row stayed `delivered` and the agent `running` |
| line length | `4 != 2`: three padded replies and `FINAL` |
| early interrupt | `RuntimeError not raised` |
| permissions | `[] != [('item/permissions/requestApproval', 'denied', 'builtin')]` |

## Results

At `3375b2a`, a clean tree, Linux x86-64, uv with the locked dependencies, each suite in its own process. **Primary:**
CPython 3.12.13 (uv-managed), SQLite 3.53.1. **Comparison:** CPython 3.12.3 (system), `LD_LIBRARY_PATH` set to SQLite
3.46.1 built from `sqlite-autoconf-3460100.tar.gz` (SHA-256 `67d3fe6d268e6eaddcae3727fce58fcc8e9c53869bdd07a0c61e38ddf2965071`),
`-X dev -W error::ResourceWarning`.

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
| `unittest -v tests.m2_remediation` (the regressions) | 9 | 9 / 0 / 0 / 0 | 9 / 0 / 0 / 0 |
| `tests.superseded` | | exit 0 | exit 0 |
| `tests.audit_mutations` | | 10 of 10 detected, exit 0 | 10 of 10 detected, exit 0 |

There were no skips and no ResourceWarnings. The ten errors are exactly the superseded migration tests of
`tests/superseded.py`. `tests.audit_mutations` gave `13, 1, 2, 6, 1, 1, 2` for M1–M7 and `2, 1, 2` for P1–P3, each P
control failing once, on both runtimes, as in M1_FOLLOWUP.md. `tests.m2_process` has one test more than at
`8fcdf4e`: the malformed-answer case of `JsonRpc`.

### Mutations

`MUTATION_JOBS=3 uv run --locked python -m tests.remediation_mutations <labels>`, each case against all thirteen
suites (the twelve plus `tests.m2_remediation`, now in `SUITES`). The labels are the 48 M2 cases and the 10 new ones.

| Runtime | Control | Detected | Survived | Could not run | Exit |
|---|---|---|---|---|---|
| CPython 3.12.13, SQLite 3.53.1 | 0 failures in each of the 13 suites | 58 | 0 | 0 | 0 |
| CPython 3.12.3, SQLite 3.46.1 | 0 failures in each of the 13 suites | 58 | 0 | 0 | 0 |

The ten new cases were detected on both runtimes, as were the 48 earlier M2 cases at the corrected code. `SPa`
(no kill after terminate) was again detected by suites hanging until the runner's 60-second deadline, which the
runner counts as noticed; every other case by failures in completed suites.

| New case | Mutation (the correction undone) |
|---|---|
| `B1a` | an update of any session counts |
| `B1b` | a prompt is sent while another runs |
| `B1c` | an update of any kind acknowledges |
| `B2a` | updates outside a prompt join the answer |
| `B3a` | a malformed response fails the call, as before |
| `B3b` | a Codex `turn/start` success without a turn id is accepted |
| `B3c` | an ACP prompt answer without `stopReason` is accepted |
| `S2a` | a completed line over the limit reaches the adapter |
| `S2b` | an interrupt without a turn id is sent anyway |
| `S2c` | the permissions request is not recorded |

All 291 fragments of the catalogue match exactly once, and every mutated source compiles. The 233 M1 cases were not
rerun, as before; the code they mutate is unchanged.

## Remaining limitations

- **ACP acknowledgement is still an inference.** It is narrower now: the first turn update of the agent's own
  session while its single prompt runs, or the prompt's answer with a `stopReason`. No ACP message acknowledges a
  prompt, and `agy` has not been run. Tier 3 must confirm that `agy` sends a turn update promptly for every accepted
  prompt, which kinds it sends first, and that it replays history only around `session/load`.
- **Antigravity cannot be steered.** A human message to a running Antigravity agent is delivered when its turn ends,
  not into the turn. This trades steering for a delivery guarantee the protocol can support.
- **An early Codex interrupt is refused, not queued.** The caller is told; nothing is sent. The UI (M3) must surface it.
- **The Codex permissions record reads "could not be classified".** That is the broker's fail-closed reason for any
  request outside the §9 table. A reason specific to permissions would need a hub change, which was left out.
- **Cancellation coverage of `start`.** As the audit notes, the contract test cancels at 22 points of the scenario
  (including provenance and starts that had already finished), which does not prove a cancellation at every distinct
  await. The audit's own six blocked-handshake checks passed. No new test was added for this.
- Unchanged from M2_IMPLEMENTATION.md: hand-written fixtures only, no real CLI run, cleanup of the direct child process
  only, ACP pinned to protocol 1 with no `agy` version, ACP usage not stored, interrupt not yet reachable from the hub,
  Linux x86-64 only, and the M1 delivery (at least once) and durability limits.

## Verification commands

From a clean checkout of `3375b2a` (or this report's commit), with each runtime's interpreter in a locked
environment. On the SQLite 3.46.1 runtime add `-X dev -W error::ResourceWarning` after `python`.

```bash
uv run --locked python -c 'import sys, sqlite3; print(sys.version, sqlite3.sqlite_version)'
```

```bash
uv run --locked python -m unittest discover -s tests -t .
```

```bash
for s in audit_m1 remediation_m1 reverification_m1 remediation2_m1 audit_m1_round2 remediation3_m1 remediation4_m1 m2_gate m2_process m2_contract m2_e2e m2_remediation; do uv run --locked python -m unittest -v "tests.$s"; echo "$s exit $?"; done
```

```bash
uv run --locked python -m tests.superseded
```

```bash
uv run --locked python -m tests.audit_mutations
```

```bash
MUTATION_JOBS=3 uv run --locked python -m tests.remediation_mutations $(uv run --locked python -c 'from tests.remediation_mutations import CASES; print(*(c[0] for c in CASES[-58:]))')
```

The regressions against the original code (expected: 9 run, 0 passed):

```bash
git worktree add --detach ../m2-original af94400 && cp tests/m2_remediation.py ../m2-original/tests/ && cd ../m2-original && uv run --locked python -m unittest -v tests.m2_remediation
```
