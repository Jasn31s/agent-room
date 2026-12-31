# M2 remediation 4: the two blockers of the third reverification (AC-4, AC-6)

> **Partly superseded by [M2_REMEDIATION_4B.md](M2_REMEDIATION_4B.md).**
> - **Withdrawn:** the rule that a refusal read in the same chunk wins over an acknowledgement, the suppression of such
>   a prompt's text, and mutation cases `R7b` and `R7c`. ACP acknowledgement is now decided by line order, and probe B
>   passes all six subtests.
> - **Extended:** Codex items are now tied to their turn as well.
> - **Unchanged:** the rest of this report is the record of round 4 at `807b138` and `d3861ae`.

Status: correction on branch `claude/loving-bell-ttkwly`, 2026-12-19. It answers the HOLD in
[M2_REVERIFICATION_3.md](https://github.com/smalllimez-oss/agent-room/blob/dfe17fd/M2_REVERIFICATION_3.md)
(`audit/m2-independent` at `dfe17fd`), which reverified `d3d135b`. The audit branch is unchanged. Nothing is merged
into `main`, and M3 has not started. Independent acceptance remains with the auditor.

The third reverification held AC-4 and AC-6 again, on new cases in the same two areas. This round therefore replaces
the case-by-case checks with one rule in each area:
- **Codex:** a completion changes nothing until the adapter can tie it to a turn.
- **ACP:** only an update that is valid against the pinned schema is evidence.

The change touches the Codex and ACP adapters, the location of the vendored ACP schema, `pyproject.toml` and
`uv.lock`, the regression file and the mutation catalogue. `jsonrpc.py`, the hub and every other module are
unchanged. Live provider execution stays disabled: every test uses the simulated CLIs in `tests/fakes/` and
synthetic fixtures.

| Commit | Content |
|---|---|
| `d3d135b` | Start: the third remediation's code, as reverified. `fba20d1` adds only its report |
| `807b138` | The two corrections, `jsonschema` as a direct dependency, the regressions, five new mutation cases, and eight cases moved to follow the rewritten code |
| this report's commit | `M2_REMEDIATION_4.md`, and a README link |

## Corrections

### AC-6 · Codex: only the `turn/start` answer names a turn

**Cause.** At `d3d135b`, while no turn was named, the adapter took any completion of an unretired turn to be the
pending turn's own. The audit's probe A breaks that guess in two ways:
- **Resumed thread.** After a resume, the adapter is new and has retired nothing, so a replayed completion of `t1`
  looks unretired.
- **Delayed id.** The `turn/start` answer is not recorded in wire order. The reader can settle the answer and read
  further lines before `send` resumes and records the id.

**The rule now** (`codex.py`):
- **Naming.** Only the answer to `turn/start`, matched to its request id, names a turn. `turn/started` now names
  nothing, so a replayed one cannot claim the turn.
- **Holding.** A `turn/completed` that does not name the current turn changes nothing while `turn/start` waits for
  its answer, up to the moment `send` handles that answer. The id it names is kept. There is no state change, no
  published reply and no idle.
- **Reconciling.** When `send` handles the answer, one of two things happens:
  - **A held completion names the answered turn.** That turn ran to completion before its answer was read. It is
    retired, its reply is published once and the agent becomes idle. This is the legitimate fast-completion case, and
    it still works.
  - **No held completion names it.** The answered turn becomes current, and every held completion is dropped.
- **Otherwise.** A completion ends a turn only if it names the current turn. With no turn named and no `turn/start`
  waiting for its answer, every completion is dropped. A completion without an id never names a turn.

The hub is unchanged. It routes by the agent's state, and the state now stays `running` until the real completion:
- **While the turn runs,** a peer message waits, because a running turn takes only human messages.
- **At the real completion,** the agent becomes idle, and the peer message goes out as a new turn.

R6 checks this end to end with a peer message on a resumed thread. `finished` is kept as a record of the turns this
launch ended. No decision depends on it any more; the audit's probe A reads it.

### AC-4 · ACP: only a schema-valid update is evidence, and a refusal already read wins

- **Validation.** `acp.py` builds one Draft 2020-12 validator at import, rooted at `SessionNotification` in the
  vendored schema's `$defs`. Each turn update is validated by its whole `session/update` params. The turn updates are
  the five kinds in `TURN_UPDATES`.
  - The round-3 field checks (`usable`, `CONTENT`, `PLAN`) are deleted.
  - An update that is not valid is neither evidence nor content, as before.
- **The schema.**
  - **Moved:** from `tests/fixtures/acp/schema.json` to `agent_room/adapters/acp_schema.json`, byte for byte. Its
    SHA-256 is `20733502ca057586f264ace225f4ce8145fbf2ad7eeef7634cdd09bc86223fd2`, the fixture pin.
  - **Checked:** the adapter refuses to load if the digest differs.
  - **Linked:** the old path is now a symlink to it. The contract test and the audit's probe B read the same bytes,
    and the path the fixture provenance names still resolves.
- **Dependency.** `jsonschema` is now a **direct dependency** in `pyproject.toml` (`jsonschema>=4.26,<5`). It was
  already locked at 4.26.0, as a dependency of `mcp`. `uv lock` changed only the root package's requirement list in
  `uv.lock`, and no version moved.
- **A refusal already read wins.** Sometimes `send` resumes on an acknowledging update and the prompt's answer has
  also been read already. The answer then decides: a refusal raises `RpcError`, the hub keeps the message queued and
  refunds the credit, and the next start delivers it again. An update that `send` acted on before the refusal arrived
  still counts, as before.
- **The text of a refusal that wins is not published.** In the case above, the room gets no reply for a message that
  went back to the queue. When the refusal arrives after `send` returned, the streamed text is published as before.

Every valid kind still acknowledges. These include the minimal tool update `{toolCallId}` and every content and plan
kind; the audit's 16 positive controls are now a regression.

### Behavior that changes

- **Stricter ACP evidence.** An update with an invalid optional field no longer counts, and its content is dropped.
  An example is a text chunk with `annotations: 7`. At `d3d135b` it acknowledged and was published, and the audit
  noted it as a distinct case. A tolerant reader that honours the schema's `x-deserialize-default-on-error` would
  keep it. The rule asked for here does not.
- **A deliberate divergence from probe B.** In probe B's `minimal` row, a valid minimal tool update is followed by a
  refusal. The probe expects `delivered` in both groupings. With the refusal-wins rule, the `together` grouping
  stays `queued`: both lines are read before `send` resumes. The message then goes out again with `SECOND` after the
  restart. The fake confirms both envelopes arrive and the delivery is recorded, so nothing is lost. The `apart`
  grouping still gives `delivered`, as in the probe. The regression encodes the rule, not the probe's row.
- **Codex.** Two behaviors change:
  - `turn/started` no longer names a turn.
  - A completion read while the agent is idle, with no `turn/start` sent, is dropped. At `d3d135b`, such a completion
    of an unretired turn was taken as the pending turn's own.

## Regression tests

`tests/m2_remediation.py`, new class `Reverification3`, with four methods. Every frame case of the two R6 tests and
the R7 refusal test runs in both write groupings: apart (300 ms between writes) and together (one write, read in one
chunk).

| Test | Source | Asserts |
|---|---|---|
| `test_r6_a_completion_read_before_codex_names_the_turn_never_ends_another` | Probe A, a replayed `turn/started`, and the routing check | `t1` completes, the hub restarts, and the start resumes `thr_demo` with a fresh adapter (`finished` empty). After `two`, subtest `running`: `t2` current, `SECOND` buffered, `t2` not retired, the agent `running`, both rows delivered. Subtest `peer`: a peer's message stays queued and the fake sees no `turn/start` before the interrupt. Then `t2`'s two completion frames publish `SECOND` once, and the peer message goes out as turn `t3`, which the fake asserts by its envelope. All three rows end delivered. |
| `test_r6_a_resumed_turn_answered_after_its_own_completion_still_ends` | The legitimate fast-completion case, on a resumed thread | `t2`'s completion before its answer (`early`), or right after it (`quick`): the row delivered, `SECOND` published once, `t2` retired, no current turn, an interrupt refused. A peer message then goes out as a new turn. |
| `test_r7_only_a_schema_valid_update_acknowledges_and_a_refusal_read_wins` | Probe B, the restart and retry check, and four more updates | Each update, then a `-32602` refusal. Invalid updates (`absent`, `bad`, `annotated`, `plan`, `resource`): `queued` in both groupings. Valid updates (`minimal`, `text`): `delivered` apart, `queued` together. No tool event, and `PARTIAL` is published only where the row stays delivered. After one hub restart, each queue holds `FIRST` exactly where the row was not delivered. `SECOND` is posted while stopped, and the fake asserts the offered envelopes: `FIRST` and `SECOND`, or `SECOND` alone. The retry stores `RETRY`. |
| `test_r7_every_schema_valid_kind_still_acknowledges` | The audit's 16 positive controls | `text`, `image`, `audio`, `resource_link`, embedded text and embedded blob, each as a message chunk and as a thought chunk. Also a plan with all nine priority and status pairs, an empty plan, a `tool_call`, and the minimal `tool_call_update`. Each acknowledges while the prompt is unanswered, because the fake waits for `session/cancel`. Only the message text is published. |

Cases of the first R6 test, each in both groupings. In these frames, **answer** names `t2`, **started** is
`turn/started` naming `t2`, **item** is `t2`'s `SECOND`, and **old** is the completion of `t1` seen before the
restart:

| Case | Frames |
|---|---|
| `control` | answer, started, item |
| `named` | answer, started, item, old |
| `missing` | answer, started, item, a completion without an id |
| `pending` | old, answer, started, item |
| `answered` | answer, item, old, started |
| `replayed` | `turn/started` naming `t1`, old, answer, started, item |

The first five are probe A's cases; `replayed` is new.

The R7 invalid updates are:
- the audit's two: a status of `bogus` alone, and with `toolCallId`;
- a text chunk with `annotations: 7`;
- R5's plan with `entries: [{}]` and its resource without `uri`, now in both groupings.

R5 still sends those two only together with its refusal, and a refusal read with an update now wins whatever the
update is. Without an apart case, the plan and resource checks would go untested, and mutations `R5b` and `R5c`
would survive.

**Test changes beyond the new class.**
- `resumed()`, the R6 setup, separates `t1`'s answer from its completion with a ping. The setup then never depends on
  the fast-completion path. A mutation of that path fails only the cases that test it, instead of making all 16 R6
  cases wait out their polls.
- R3 waits for the final state in the uncertain cases. This answers the audit's timing note, where R3 could read
  `stopping` before exit confirmation.

### Failing before, passing after

The same `tests/m2_remediation.py` from `807b138` (SHA-256
`75b731fa122610614244ff768b1b58a24222a995b8919d6748a4e5adff14b264`) was run against `d3d135b` in a detached
worktree, and against `807b138`:

| Revision | CPython 3.12.13, SQLite 3.53.1 | CPython 3.12.3, SQLite 3.46.1 |
|---|---|---|
| `d3d135b` | 20 run, 18 passed, 2 failed methods, **22 failed subtests**, exit 1 | 20 run, 18 passed, 2 failed methods, **22 failed subtests**, exit 1 |
| `807b138` | 20 run, 20 passed, exit 0 | 20 run, 20 passed, exit 0 |

The 22 failures at `d3d135b` were the same on both runtimes, and each is a direct assertion:

| Subtests | Failure at `d3d135b` |
|---|---|
| R6 `running`: `pending` and `replayed` in both groupings, `answered` together | The agent was `idle` while `t2` ran. In `answered` together, `SECOND` was also already published |
| R6 `peer`: the same five | The fake received the peer's `turn/start` where it expected the interrupt: the routing consequence the audit observed |
| R7 first phase: `bad` and `annotated` in both groupings | `delivered` instead of `queued` |
| R7 first phase: `minimal` together, `text` together | `delivered` instead of `queued`, so the refusal did not win. `text` together also published `PARTIAL` |
| R7 retry: the same six | `[] != ['FIRST']`: the message was missing from the queue after the restart |

The other R6 and R7 cases, and both guard methods, pass at both revisions. They confirm behavior the corrections must
keep.

### The audit's two probes

Probes A and B were extracted verbatim from the Reproduction section of M2_REVERIFICATION_3.md (SHA-256
`a838069ddf85e313bbb19a462ead80f217ec19ed9fba9efad0d8cf9b86a5af03` and
`efbfc0ecd7d27497431fdd53a5dd591ec3ed6ace839b8d4bc10df1e42bdd7743`). Each ran three times per runtime at `807b138`,
and once per runtime at `d3d135b`:

| Probe | `d3d135b`, both runtimes | `807b138`, both runtimes, 3 runs each |
|---|---|---|
| A, Codex on the resumed thread | 3 failed: `pendingapart`, `pendingtogether`, `answeredtogether`, as the audit reported | OK every run. All ten snapshots are `('t2', 'SECOND', False, 'running', (['delivered', 'delivered'], []))` |
| B, ACP refusal and retry | 2 failed: `badapart`, `badtogether`, as the audit reported | 5 of 6 subtests pass every run. `minimaltogether` fails by design, as explained above: it was queued, with retry offering `['FIRST', 'SECOND']` |

## Results

At `807b138`, with a clean tree, on Linux x86-64, using uv and the locked dependencies. Each suite ran in its own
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
| `unittest -v tests.m2_remediation` | 20 | 20 / 0 / 0 / 0 | 20 / 0 / 0 / 0 |
| **Thirteen suites** | **308** | **298 / 10** | **298 / 10** |
| `tests.superseded` | | exit 0 | exit 0 |
| `tests.audit_mutations` | | exit 0 | exit 0 |

There were no skips and no ResourceWarnings. The ten errors are exactly the superseded migration tests listed in
`tests/superseded.py`, compared by test id on both runtimes. The thirteen-suite total grows from 304 to 308 by the
four new methods.

`tests.audit_mutations` gave the same counts on both runtimes, matching M1_FOLLOWUP.md:
- M1 to M7: `13, 1, 2, 6, 1, 1, 2`;
- P1 to P3: `2, 1, 2`, with each P control failing once.

**How the nine accepted criteria stay accepted:**
- **AC-1, AC-2, AC-11:** `tests.m2_gate`, and the AC-11 review. No spawn, environment or network code changed. The
  validator resolves only local `#/$defs` references and fetches nothing.
- **AC-3:** the contract suite's argv and message checks per provider and mode. The fixtures are unchanged:
  - all 10 ACP turn updates they send are valid against the schema;
  - every Codex `turn/start` they answer is answered before its completion.
- **AC-5, AC-7, AC-8:** the approval, storage and end-to-end tests.
- **AC-9:** the M1 rows above.
- **AC-10:** the mutation results below.

### Mutations

I ran the affected cases: every M2 case in `adapters.acp`, `adapters.codex` and `adapters.jsonrpc`, 51 labels.
They include the five new cases and the eight that now follow rewritten fragments. Each case ran against all
thirteen suites, with the unmutated control first:

```bash
MUTATION_JOBS=3 python -m tests.remediation_mutations <labels>
```

| Runtime | Control | Detected | Survived | Could not run | Hung | Exit | Time |
|---|---|---|---|---|---|---|---|
| CPython 3.12.13, SQLite 3.53.1 | 0 failures in each of the 13 suites | 51 | 0 | 0 | 1 suite (`R2a`) | 0 | 1,714 s |
| CPython 3.12.3, SQLite 3.46.1 | 0 failures in each of the 13 suites | 51 | 0 | 0 | 1 suite (`R2a`) | 0 | 1,772 s |

Both runtimes gave the same verdict for every case, and the same suites noticed it. The counts of failing test and
subtest ids differed only in `m2_contract`, for two cases: `FXa` 27 and 25, `FAb` 25 and 26.

**`R2a` relies on the runner's deadline in the matrix.** Under three parallel jobs, `m2_remediation` reached the
60-second limit for it, and no other suite noticed it. Run alone without a limit, the suite completes in about
97 seconds on both runtimes, with six failures. Each is a poll that expires inside the test: the fast-completed turn
never becomes idle. Those six are R2 together, both R4 "stays retired" cases, and R6 `earlyapart`, `earlytogether`
and `quicktogether`. Every other case was detected by failures in completed suites.

The new and moved cases are detected by `tests.m2_remediation`. The ids below come from a separate listing of the
failing tests under each mutation, run alone. The listings were identical on both runtimes:

| Case | Mutation (the correction undone) | Failing ids | Which, and how |
|---|---|---:|---|
| `R2a` (moved) | a held completion of the answered turn is not reconciled: the turn becomes current anyway | 6 | Polls that expired: the six fast-completion cases above |
| `R2b` (moved) | `self.finished.add(turn)` in `_end` becomes `pass` | 18 | Assertions: all 16 R6 cases (the setup checks that `t1` is retired, the fast cases that `t2` is) and both R4 "stays retired" cases |
| `R3a` (moved) | no evidence check at all: the schema check becomes `if False:` | 17 | Assertions: the apart malformed updates (R3 `missing`, three R5 chunks, five R7 updates) and the retries of R5 and R7 |
| `R4a` (moved) | any held completion ends the answered turn, whatever it names | 16 | 14 assertions: R6 `named`, `missing` and `answered` together, `pending` and `replayed` in both groupings (`running` and `peer`). 2 polls that expired: both R4 "before" cases |
| `R4b` (moved) | a completion naming another turn ends the current one | 7 | Assertions: R4 `after` and `unseen`, and R6 `named` and `answered` apart (`running` and `peer`) |
| `R5a` (moved) | the schema is skipped for any chunk with a string content type, as at `502fd61` | 8 | Assertions: the apart R5 chunks, R7 `annotated` and `resource` apart, and their retries |
| `R5b` (moved) | the schema is skipped for plans | 2 | Assertions: R7 `plan` apart and its retry |
| `R5c` (moved) | the schema is skipped for embedded resources | 2 | Assertions: R7 `resource` apart and its retry |
| `R6a` (new) | no hold: a completion read before the answer ends the pending turn at once | 22 | Assertions: R2 together, both R4 "stays retired" and both R4 "before" cases, the seven R6 cases with a held completion (`running` and `peer`), and three R6 fast completions, which it also breaks |
| `R6b` (new) | `turn/started` names the turn again | 8 | Assertions: R6 `replayed` in both groupings (`running` and `peer`), R2 together, R4 "stays retired" apart, R6 `earlyapart` and `quicktogether` |
| `R7a` (new) | an update with a string `toolCallId` counts, as the round-3 tool rule did | 2 | Assertions: R7 `bad` apart (the audit's case) and its retry |
| `R7b` (new) | an acknowledgement wins over a refusal already read | 4 | Assertions: R7 `minimal` and `text` together, and their retries |
| `R7c` (new) | the text of a prompt whose refusal won is published | 2 | Assertions: R7 `text` together and its retry |

Why the eight cases moved:
- **`R2a`, `R2b`, `R4a`, `R4b`:** the conditions they removed at `d3d135b` were replaced by holding and reconciling.
  Each now undoes the same correction on the new code.
- **`R3a`, `R5a`, `R5b`, `R5c`:** the hand-written checks they weakened are gone. Each now reopens the same gap in the
  schema check: none at all, or none for its kind.

A static check of the catalogue found 308 distinct labels. Every fragment matches its source exactly once, every
Python variant compiles, and every SQL variant applies to an in-memory database.

The other 24 M2 cases were not rerun, because this change leaves their modules alone: the gate and environment,
`Child`, Claude and `sanitize`. They were detected at `502fd61` on both runtimes, and the suites have only gained tests
since then. The 233 M1 cases were not rerun either: the code they mutate is unchanged.

## Remaining limitations

- **Codex items are not tied to a turn.** Only completions are reconciled. Suppose a resumed thread replayed an
  `agentMessage` item of an earlier turn while `t2` runs. It would replace `t2`'s buffered reply, though it could not
  end the turn. The audit probed completions only.
- **A Codex completion that names no turn is ignored**, unchanged. If a real Codex sent `turn/completed` without its
  turn id, the turn would stay running until it is interrupted or stopped. Tier 3 must confirm that the id is always
  sent.
- **A Codex turn is interruptible only once its answer is handled.** `turn/started` no longer names it. The
  fixtures answer before `turn/started`, so nothing changes there; an early interrupt was already refused, not queued.
- **An ACP refusal that arrives after `send` returned cannot win.** The row stays delivered, and the message is not
  offered again. This is the same limit as before: ACP acknowledgement is inferred from the first update.
- **ACP validation is strict about optional fields.** One invalid optional field drops an otherwise usable update,
  as with `annotations: 7` above. Tier 3 should check what `agy` actually sends. Validation costs about 0.5 ms per
  update on the test machine, and is not optimized.
- **Minor items the audit named are not addressed**:
  - the Codex denial reason is still generic;
  - `finished` still grows for a launch's lifetime, though it is now only a record.
- **Carried over unchanged** from M2_REMEDIATION_3.md:
  - Antigravity waits for idle instead of being steered.
  - The fixtures are hand-written, and no real CLI has run.
  - Cleanup covers only the direct child process.
  - ACP is pinned to protocol 1, with no `agy` version, and its usage is not stored.
  - Interrupt is not yet reachable from the hub.
  - Only Linux x86-64 was tested.
  - The M1 delivery (at least once) and durability limits still apply.

## Verification commands

From a clean checkout of `807b138`, or this report's commit, run each runtime's interpreter in its own locked
environment. On the SQLite 3.46.1 runtime, add `-X dev -W error::ResourceWarning` after `python` for the
functional suites.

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

Run the 51 affected mutation cases:

```bash
MUTATION_JOBS=3 uv run --locked python -m tests.remediation_mutations FXa FXb FXc FXd FAa FAb FAc FAd MXa MXb MAa MAb AXa AXb AXc AXd AXe AAa AAb SXa SAa VXa VAa PXa PAa B1a B1b B1c B2a B3a B3b B3c S2b S2c R1a R1b R2a R2b R3a R3b R3c R4a R4b R5a R5b R5c R6a R6b R7a R7b R7c
```

Run the regressions against the previous revision. Expect 20 run, 18 passed and 22 failed subtests, all in
`Reverification3`:

```bash
git worktree add --detach ../m2-previous d3d135b && cp tests/m2_remediation.py ../m2-previous/tests/ && cd ../m2-previous && uv run --locked python -m unittest -v tests.m2_remediation
```

Run the audit's probes A and B as its Reproduction section gives them, from this checkout. Expect probe A to pass,
and probe B to fail only `minimaltogether`, by design.
