# M2 remediation 4B: ACP acknowledgement by line order, Codex items tied to their turn

> **One limitation is superseded by [M2_REMEDIATION_5.md](M2_REMEDIATION_5.md).** A Codex item that an earlier launch
> already reported is no longer recorded again when it is replayed: each of its records is made once, and a replay
> raises no second violation.

Status: correction on branch `claude/loving-bell-ttkwly`, 2026-12-19. It follows
[M2_REMEDIATION_4.md](M2_REMEDIATION_4.md) and replaces one of its rules. That report answered the HOLD in
[M2_REVERIFICATION_3.md](https://github.com/smalllimez-oss/agent-room/blob/dfe17fd/M2_REVERIFICATION_3.md)
(`audit/m2-independent` at `dfe17fd`). The audit branch is unchanged. Nothing is merged into `main`, and M3 has not
started. Independent acceptance remains with the auditor.

Round 4 made a refusal win over an acknowledgement when both were read before `send` resumed. That made the outcome
depend on how the CLI's lines were grouped into reads:
- `minimaltogether` stayed queued;
- `minimalapart` was delivered.

Every audit has rejected outcomes that depend on grouping, so this round withdraws the rule and decides by line order
instead. It also closes two further gaps:
- **Codex items:** they are now tied to their turn.
- **`R2a`:** it is now detected by a direct assertion, not by the runner's deadline.

Live provider execution stays disabled: every test uses the simulated CLIs in `tests/fakes/` and synthetic fixtures.
Nothing already pushed was amended.

| Commit | Content |
|---|---|
| `807b138` | Round 4: Codex turn ownership, ACP schema validation, refusal-wins |
| `d3861ae` | `M2_REMEDIATION_4.md` |
| `e1feaaa` | This round's code: ACP line order, Codex items, direct assertions, mutation cases R8a, R9a and R9b |
| this report's commit | `M2_REMEDIATION_4B.md`, a pointer to it at the top of `M2_REMEDIATION_4.md`, and a README link |

## The rule now

### ACP · line order decides acknowledgement (AC-4)

**Acknowledgement.** A schema-valid turn update read before the prompt's answer acknowledges the prompt. This holds
even if the answer is a refusal, and in every grouping: the row is delivered, as probe B expects.

**A refusal.** The message stays queued, and is offered again at the next start, when the refusal is read:
- before any valid update; or
- after only output that is not valid.

**How the code decides.** An update counts only while the prompt is still waiting for its answer
(`rpc.waiting("session/prompt")`). The reader settles the answer at the line that brings it, so an update counts only
if its line precedes the answer's. `send` then returns as soon as an update has acknowledged, even if the answer
was read in the same chunk.

**What is withdrawn.** Round 4's branch in `send` that let a refusal read in the same chunk win, and the suppression of
the refused prompt's text in `_prompt`, are both removed. The line-order rule needs neither:
- `send` and `_prompt` are again as at `d3d135b`, apart from one comment.
- A prompt's streamed text is published when the prompt ends, as before. A valid text chunk is always followed by a
  delivered row, so no requeued message can leave a reply behind.

**What stays from round 4.** Only an update valid against the vendored, pinned ACP schema is evidence. `jsonschema`
remains a **direct dependency** (`jsonschema>=4.26,<5`, locked at 4.26.0).

**Probe B passes all six subtests unchanged.**

### Codex · a turn's output acts only for the turn it names (AC-6)

Round 4 tied `turn/completed` to its turn. This round applies the same rule to items (`codex.py`):
- **Turn output.** These take effect only if the item's `turnId` names the turn this launch runs:
  - the `agentMessage` that becomes the buffered reply;
  - a `reasoning` summary.
- **Pending turn.** Items read while `turn/start` waits for its answer are held with the completions, in the order
  read. Once the answer names the turn, each held frame takes effect if it names that turn, in order. Any other is
  dropped. One check (`_owned`) serves both held and live frames.
- **Any other turn.** An item that names another turn, or no turn, never changes the reply and stores no reasoning.

**What the CLI reports it did is recorded on receipt, whatever turn the item names.** This deliberately covers the
`tool` event and the read-only violation (§9). It is an exception to tying items, for two reasons:
- **Security.** A violation must never wait for, or depend on, a turn id. If the turn were never named, a held
  violation could otherwise be lost.
- **The contract tests.** They require the tool events of a read-only change, then its violation. Those items often
  arrive in the same read as the `turn/start` answer.

A replayed older-turn tool item is therefore recorded once more. That is a duplicate record, never a missing one.
`item/started`, which only records an item for a later approval lookup, is unchanged.

### `R2a` · a direct assertion

The fast-completion checks no longer poll for `idle`. A new helper, `read_through(agent_id, rest)`, waits only until:
- the fake has run all but its last `rest` steps, and
- the delivery is over.

The test then asserts the state as it is. R2 together, both R4 "stays retired" cases and the R6 fast completions use
it. If the fast completion is not reconciled, these fail at once instead of after a 10-second poll. The R6 cases on
the resumed thread wait the same way.

### The mutation runner's per-suite limit

`SUITE_TIMEOUT` in `tests/remediation_mutations.py` is now 120 seconds, up from 60. `m2_remediation` alone takes about
45 seconds, and under three parallel jobs a 60-second limit could end an unmutated suite. That would count a mutation
as detected by the deadline alone. With the higher limit, every detection below comes from a completed suite.

## Regression tests

`tests/m2_remediation.py`. Every frame case runs in both write groupings: apart (300 ms between writes) and together
(one write, read in one chunk).

| Test | Change | Asserts |
|---|---|---|
| `test_r7_a_schema_valid_update_read_before_the_answer_acknowledges` | Renamed from `…_and_a_refusal_read_wins`; it expects line order | Each update, then a `-32602` refusal, in both groupings. Valid updates (`minimal`, `text`) give `delivered` in both, and `text` publishes `PARTIAL`. The five invalid updates give `queued` in both. After one restart, the queue holds `FIRST` exactly where the row stayed queued. The fake asserts the envelopes offered on retry. |
| `test_r9_an_item_of_an_older_turn_never_changes_the_reply` | New | On the resumed thread, `t1`'s `agentMessage` `STALE` and its reasoning `OLD` are replayed around `t2`'s frames: after them (`after`), before the answer (`before`), or between the answer and `turn/started` (`answered`). At the checkpoint `t2` is running with `SECOND` buffered and no reasoning stored. A peer message waits, `SECOND` is published once at `t2`'s real completion, and the peer message goes out as `t3`. |
| `test_r9_a_read_only_violation_is_reported_whatever_turn_it_names` | New guard | In read-only mode, a completed `fileChange` naming `t0` arrives before or after `t1`'s answer. The launch is refused with `unsupervised action: a file was changed in read-only mode`. The test waits for that, or for `t1`'s later `agentMessage` to be buffered, then asserts directly. |
| `test_r6_a_completion_read_before_codex_names_the_turn_never_ends_another` | Same six cases, now through a shared helper `turn_two` that R9 also uses | As in round 4, plus: no reasoning stored at the checkpoint |
| `test_r6_a_resumed_turn_answered_after_its_own_completion_still_ends` | Waits with `read_through`, then asserts `idle` directly | As in round 4 |
| `test_r2_a_completed_codex_turn_is_never_interrupted`, `test_r4_a_completion_read_before_its_start_answer_stays_retired` | Wait with `read_through`, then assert `idle` and no current turn directly | As before |

### Failing before, passing after

The same `tests/m2_remediation.py` from `e1feaaa` (SHA-256
`eae9b018707a3f865f875b242610665b8f97ef38848af05880e8d6e3d22a73c6`) was run against `807b138` in a detached
worktree, and against `e1feaaa`:

| Revision | CPython 3.12.13, SQLite 3.53.1 | CPython 3.12.3, SQLite 3.46.1 |
|---|---|---|
| `807b138` | 22 run, 20 passed, 2 failed methods, **14 failed subtests**, exit 1 | 22 run, 20 passed, 2 failed methods, **14 failed subtests**, exit 1 |
| `e1feaaa` | 22 run, 22 passed, exit 0 | 22 run, 22 passed, exit 0 |

The 14 failures at `807b138` were the same on both runtimes, and each is a direct assertion:

| Subtests | Failure at `807b138` |
|---|---|
| R7 `minimal` together, `text` together | `(['queued'], []) != (['delivered'], …)`: round 4's refusal-wins rule |
| R7 retry of the same two | `['FIRST'] != []`: the message was offered again although it had been acknowledged |
| R9 `running`: `after` and `answered`, both groupings | `t1`'s `STALE` had replaced `SECOND` as the buffered reply, and `t1`'s reasoning was stored |
| R9 `running`: `before`, both groupings | `SECOND` was buffered, but `t1`'s reasoning `OLD` was stored |
| R9 `peer`: `after` and `answered`, both groupings | `STALE` was published at `t2`'s completion instead of `SECOND` |

The violation guard and the R2, R4 and R6 methods pass at both revisions. They check behavior that must not change;
their new waits only make a broken fast completion fail at once.

### The audit's two probes

Probes A and B, extracted verbatim from the Reproduction section of M2_REVERIFICATION_3.md (SHA-256
`a838069ddf85e313bbb19a462ead80f217ec19ed9fba9efad0d8cf9b86a5af03` and
`efbfc0ecd7d27497431fdd53a5dd591ec3ed6ace839b8d4bc10df1e42bdd7743`), ran three times per runtime at `e1feaaa`, and
once per runtime at `807b138`:

| Probe | `807b138`, both runtimes | `e1feaaa`, both runtimes, 3 runs each |
|---|---|---|
| A, Codex on the resumed thread | OK | OK every run. All ten snapshots are `('t2', 'SECOND', False, 'running', (['delivered', 'delivered'], []))` |
| B, ACP refusal and retry | 1 failed: `minimaltogether`, round 4's refusal-wins | **OK every run, all six subtests.** `absent` and `bad` stay queued and are retried in both groupings; `minimal` is delivered in both |

## Results

At `e1feaaa`, with a clean tree, on Linux x86-64, using uv and the locked dependencies. Each suite ran in its own
process.

- **Primary runtime:** CPython 3.12.13 (uv-managed) with SQLite 3.53.1.
- **Comparison runtime:** CPython 3.12.3 (system), in its own locked environment, with `LD_LIBRARY_PATH` set to
  SQLite 3.46.1. SQLite was built from `sqlite-autoconf-3460100.tar.gz` (SHA-256
  `67d3fe6d268e6eaddcae3727fce58fcc8e9c53869bdd07a0c61e38ddf2965071`), and the functional suites ran with
  `-X dev -W error::ResourceWarning`.

Both runtimes reported their SQLite version through `sqlite3.sqlite_version` and through `SELECT sqlite_version()`.

| Command suffix after `python -m` | Run | Primary passed / errors / failures / exit | Comparison passed / errors / failures / exit |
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
| `unittest -v tests.m2_remediation` | 22 | 22 / 0 / 0 / 0 | 22 / 0 / 0 / 0 |
| **Thirteen suites** | **310** | **300 / 10** | **300 / 10** |
| `tests.superseded` | | exit 0 | exit 0 |
| `tests.audit_mutations` | | exit 0 | exit 0 |

There were no skips and no ResourceWarnings. The ten errors are exactly the superseded migration tests listed in
`tests/superseded.py`, compared by test id on both runtimes. The total grows from 308 to 310 by the two new R9
methods.

`tests.audit_mutations` gave the same counts on both runtimes, matching M1_FOLLOWUP.md:
- M1 to M7: `13, 1, 2, 6, 1, 1, 2`;
- P1 to P3: `2, 1, 2`, with each P control failing once.

The other accepted criteria hold as in round 4:
- **AC-1, AC-2, AC-11:** no spawn, environment or network code changed.
- **AC-3:** the fixtures are unchanged.
- **AC-5, AC-7, AC-8:** the approval, storage and end-to-end tests pass.
- **Order of records:** the contract test's read-only case still stores its tool events before the violation.

### Mutations

I ran the affected cases: every M2 case in `adapters.acp`, `adapters.codex` and `adapters.jsonrpc`, 52 labels. Each
case ran against all thirteen suites, with the unmutated control first:

```bash
MUTATION_JOBS=3 python -m tests.remediation_mutations <labels>
```

| Runtime | Control | Detected | Survived | Could not run | Hung | Exit | Time |
|---|---|---|---|---|---|---|---|
| CPython 3.12.13, SQLite 3.53.1 | 0 failures in each of the 13 suites | 52 | 0 | 0 | **0** | 0 | 2,108 s |
| CPython 3.12.3, SQLite 3.46.1 | 0 failures in each of the 13 suites | 52 | 0 | 0 | **0** | 0 | 2,209 s |

**No case relied on the runner's deadline**, `R2a` included. Both runtimes gave the same verdict for every case, and
the same suites noticed it. The counts of failing test and subtest ids differed only in `MXa` in `m2_contract`
(22 and 21) and `R8a` in `m2_remediation` (7 and 5).

**Catalogue changes:**
- **Withdrawn:** `R7b` and `R7c`, with the round-4 rule they checked.
- **New:** `R8a`, `R9a` and `R9b`.
- **Moved again:** `R2a`, `R4a` and `R6a`, to follow the reconciliation, which now replays held frames.

A static check found 309 distinct labels. Every fragment matches its source exactly once, every Python variant
compiles, and every SQL variant applies to an in-memory database.

The ids below come from a separate listing of the failing tests under each mutation, run alone with no limit. The
listings were identical on both runtimes, except for extra polls that expired under `R2a` and `R8a`, noted in the
table:

| Case | Mutation (the correction undone) | Failing ids | Which, and how |
|---|---|---:|---|
| `R2a` (moved) | the held frames are not replayed: a turn completed before its answer stays current | 24 | **Direct assertions:** R2 together, both R4 "stays retired" cases, the R6 fast completions, and every together case of R6 and R9 whose `t2` frames were held. The comparison runtime adds one poll that expired, in R4 `beforeapart` |
| `R2b` | `self.finished.add(turn)` becomes `pass` | 24 | Assertions: every R6 and R9 setup and fast case, and both R4 "stays retired" cases |
| `R3a` | no evidence check at all | 47 | Assertions: the malformed R3, R5 and R7 updates and their retries |
| `R4a` (moved) | any held completion ends the answered turn, whatever it names | 16 | 14 assertions in R6. 2 polls that expired: both R4 "before" cases |
| `R4b` | a completion naming another turn ends the current one | 21 | 19 assertions: R4 `after` and `unseen`, and 16 in R6. 2 polls that expired |
| `R5a` | the schema is skipped for any chunk with a string content type | 26 | Assertions: R5 chunks (now detected in both of its groupings again), R7 `annotated` and `resource`, and their retries |
| `R5b` | the schema is skipped for plans | 6 | Assertions: R5 and R7 plan cases and their retries |
| `R5c` | the schema is skipped for embedded resources | 6 | Assertions: R5 and R7 resource cases and their retries |
| `R6a` (moved) | no hold: a completion or item read before the answer acts at once | 28 | Assertions in R2, R4, R6 and R9 |
| `R6b` | `turn/started` names the turn again | 2 | Assertions: R4 "stays retired" apart and R6 `earlyapart`, where `turn/started` arrives after the turn ended |
| `R7a` | an update with a string `toolCallId` counts, as the round-3 rule did | 4 | Assertions: R7 `bad` in both groupings and their retries |
| `R8a` (new) | grouping decides again: an update counts only if the answer is still unread when `send` resumes | 4 | **Assertions:** R7 `minimal` and `text` together, and their retries. Under this mutant the launch is ended as uncertain, and some later tests also poll out |
| `R9a` (new) | an item of any turn acts | 10 | **Assertions:** R9 `after`, `before` and `answered` in both groupings: `STALE` replaces the reply, or `OLD` is stored as reasoning |
| `R9b` (new) | tool and violation records are tied to the turn | 4 | **Assertions:** all four R9 violation cases |

`R6b` is now detected by two cases only. On the resumed thread, a stray `turn/started` can no longer claim the turn,
because everything read before the answer is held. Only a `turn/started` that arrives after a fast completion shows
the mutation.

The other 24 M2 cases were not rerun, because this change leaves their modules alone. The 233 M1 cases were not rerun
either.

## Remaining limitations

- **A refusal after a valid update does not requeue the message.** This is now the rule, in every grouping. Once a
  valid update has been read, the row is delivered and the message is not offered again. That holds even if the
  prompt's answer is a refusal. ACP acknowledgement is still inferred from the first valid update.
- **Codex frames without a turn id are never tied.** A completion, `agentMessage` or reasoning item without one is
  dropped:
  - a turn whose completion lacks it stays running until it is interrupted or stopped;
  - a reply whose item lacks it is not published.
  
  Tier 3 must confirm that Codex always sends these ids.
- **Codex tool records are not tied to a turn.** A replayed older-turn tool item is recorded again: a duplicate tool
  event, never a missing violation.
- **ACP validation is strict about optional fields.** An update with one invalid optional field is neither evidence
  nor content: for example a text chunk with `annotations: 7`.
- **Minor items the audit named are not addressed**:
  - the Codex denial reason is still generic;
  - `finished` still grows for a launch's lifetime, though it is only a record.
- **Carried over unchanged** from M2_REMEDIATION_4.md:
  - Antigravity waits for idle instead of being steered.
  - An early Codex interrupt is refused, not queued.
  - The fixtures are hand-written, and no real CLI has run.
  - Cleanup covers only the direct child process.
  - ACP is pinned to protocol 1, with no `agy` version, and its usage is not stored.
  - Interrupt is not yet reachable from the hub.
  - Only Linux x86-64 was tested.
  - The M1 delivery (at least once) and durability limits still apply.

## Verification commands

From a clean checkout of `e1feaaa`, or this report's commit, run each runtime's interpreter in its own locked
environment. On the SQLite 3.46.1 runtime, add `-X dev -W error::ResourceWarning` after `python` for the
functional suites.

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

Run the 52 affected mutation cases:

```bash
MUTATION_JOBS=3 uv run --locked python -m tests.remediation_mutations FXa FXb FXc FXd FAa FAb FAc FAd MXa MXb MAa MAb AXa AXb AXc AXd AXe AAa AAb SXa SAa VXa VAa PXa PAa B1a B1b B1c B2a B3a B3b B3c S2b S2c R1a R1b R2a R2b R3a R3b R3c R4a R4b R5a R5b R5c R6a R6b R7a R8a R9a R9b
```

Run the regressions against round 4's code:

```bash
git worktree add --detach ../m2-round4 807b138 && cp tests/m2_remediation.py ../m2-round4/tests/ && cd ../m2-round4 && uv run --locked python -m unittest -v tests.m2_remediation
```

Run the audit's probes A and B as its Reproduction section gives them, from this checkout. Both should pass,
probe B with all six subtests.
