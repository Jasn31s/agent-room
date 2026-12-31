# M2 remediation 3: the two blockers of the second reverification (AC-4, AC-6)

Status: correction on branch `claude/loving-bell-ttkwly`, 2026-12-18. It answers the HOLD in
[M2_REVERIFICATION_2.md](https://github.com/smalllimez-oss/agent-room/blob/7f22802/M2_REVERIFICATION_2.md)
(`audit/m2-independent` at `7f22802`), which reverified `502fd61`. The audit branch is unchanged. Nothing is merged
into `main`, and M3 has not started. Independent acceptance remains with the auditor.

The reverification accepted AC-1, AC-2, AC-3, AC-5, AC-7, AC-8, AC-9, AC-10 and AC-11, and held AC-4 and AC-6 on two
material blockers. This change fixes only those two. It touches the ACP and Codex adapters, the regression file and
the mutation catalogue. `jsonrpc.py`, the hub and every other module are unchanged. Live provider execution stays
disabled: every test uses the simulated CLIs in `tests/fakes/` and synthetic fixtures.

| Commit | Content |
|---|---|
| `502fd61` | Start: the second remediation, as reverified |
| `d3d135b` | The two corrections, the regressions, `R2b` following its moved fragment, five mutation cases |
| this report's commit | `M2_REMEDIATION_3.md`, and a README link |

## Corrections

### AC-6 · Codex: a stale completion no longer ends the current turn

At `502fd61`, every `turn/completed` retired both the current turn and the turn it named. It then cleared the
current id and the buffered reply, published the reply and emitted idle, whatever turn it named. A duplicate
completion of `t1` read while `t2` ran therefore retired `t2`, published its reply early, made the agent idle and
left nothing to interrupt.

`CodexAdapter._notification` (`codex.py`) now reads the turn id the completion names, and ends a turn only in two
cases:

- **The id is the current turn's.** This is the normal end of a turn.
- **No turn is named yet and the id is not retired.** This is a turn whose completion is read before its
  `turn/start` answer. That turn is retired, so its late answer or late `turn/started` never makes it current again
  (R2, unchanged).

Every other completion is stale and changes nothing:
- an id already retired, which is the audit's duplicate `t1`;
- an id other than the current one while a turn is named;
- a completion that names no turn.

The current id, its buffered reply, the running state and the interrupt target stay as they were. The real
completion of the current turn publishes its reply once and emits idle, as before.

### AC-4 · ACP: acknowledgement needs the fields of the kind it advertises

At `502fd61`, `usable` accepted any chunk whose `content.type` was a string. Chunks `{"type": "text"}` with no
`text`, and `{"type": ""}`, acknowledged the prompt. A refusal then left the row delivered, and the message was
lost across a restart.

An update now counts as evidence only if it has every field the pinned schema requires of its kind, each with its
type. The check goes down through the content block or the plan entries (`acp.py`, `usable`):

| Update kind | Required |
|---|---|
| `agent_message_chunk`, `agent_thought_chunk` | `content.type` is a ContentBlock kind of the pinned schema, with that kind's required fields as strings: `text` needs `text`; `image` and `audio` need `data` and `mimeType`; `resource_link` needs `name` and `uri`; `resource` needs a `resource` with `uri`, and `text` or `blob` |
| `tool_call` | `toolCallId` and `title` (unchanged) |
| `tool_call_update` | `toolCallId` (unchanged) |
| `plan` | `entries`, each with a string `content`, a `priority` of `high`, `medium` or `low`, and a `status` of `pending`, `in_progress` or `completed` |

What happens to a malformed update is unchanged from R3. It is ignored: no acknowledgement, no content, no tool
event. The prompt waits for a valid update or answer:
- **A refusal** raises `RpcError`. The hub keeps the message queued and refunds the credit, and the next start
  delivers it, after a hub restart too.
- **No answer** within the 30-second acknowledgement deadline ends the launch as uncertain, also unchanged
  (mutation `SAa`).

The plan rule goes beyond the audit's three chunk payloads. It is the same rule on the one remaining kind: at
`502fd61` a plan with `entries: [{}]` before a refusal lost the message the same way (the regression's plan case
failed there).

## Regression tests

`tests/m2_remediation.py`, new class `Reverification2`, with four methods. Each timing-dependent frame case runs
twice: written apart (300 ms between writes) and together (one write, read in one chunk).

| Test | Source | Asserts |
|---|---|---|
| `test_r4_an_older_codex_completion_leaves_the_current_turn` | The audit's AC-6 probe | `t1` runs to completion and `t2` is named. A steer with `expectedTurnId: "t2"` is accepted, which the fake asserts. The `t2` reply `SECOND` is buffered. Before the interrupt, the current turn is `t2`, `t2` is not retired, the agent is `running` and nothing is published. The interrupt reaches the CLI with `turnId: "t2"`, which the fake asserts. `SECOND` is published once, at `t2`'s completion. |
| `test_r4_a_completion_read_before_its_start_answer_stays_retired` | The audit's retest requirement | `turn/completed` for `t1`, then the `turn/start` answer naming `t1`, then `turn/started` for `t1`. The row is delivered and the agent idle, with no current turn and `t1` retired. An interrupt is refused, and nothing is sent. |
| `test_r5_an_acp_update_without_usable_content_never_acknowledges` | The audit's AC-4 probe, and the restart and retry check | One malformed update, then a `-32602` refusal of prompt 4: the row is `queued` and no chat is stored. After one hub restart, every agent's queue holds exactly `one`. Its next start delivers it: the fake asserts the prompt envelope carries `one`, and the row becomes `delivered` with the reply `RETRY`. |
| `test_r5_each_well_formed_kind_still_acknowledges` | A guard against over-strictness | `image`, `audio`, `resource_link`, an embedded text resource, an embedded blob resource and a valid plan each acknowledge. The prompt is still unanswered, because the fake waits for `session/cancel`, so only the update can have acknowledged it. The interrupt then ends the turn. |

The cases of the first R4 test:
- **control:** no stale completion;
- **after, apart and together:** a `t1` completion after `t2` is named, written apart from or together with the
  buffered `t2` item. This is the audit's probe;
- **before, apart and together:** a `t1` completion read before `t2`'s `turn/start` answer and `turn/started`;
- **unseen:** a completion naming `t0`, a turn this launch never named.

The payloads of the first R5 test:
- the audit's three, `{}`, `{"type": "text"}` and `{"type": ""}`, apart and together;
- together only: a numeric `text`, an unknown type `html`, an `image` without `mimeType`, a `resource` without
  `uri`, and a list as the type;
- together only: a thought chunk `{"type": "text"}`, and a plan with `entries: [{}]`.

### Failing before, passing after

The same `tests/m2_remediation.py` from `d3d135b` (SHA-256
`c34dcf71a441e17b87e15b26cb55c5ad2d139e4eaa814c273ca761c52f5220e6`) was run against `502fd61` in a detached worktree,
and against `d3d135b`:

| Revision | CPython 3.12.13, SQLite 3.53.1 | CPython 3.12.3, SQLite 3.46.1 |
|---|---|---|
| `502fd61` | 16 run, 14 passed, 2 failed methods, **25 failed subtests**, exit 1 | 16 run, 14 passed, 2 failed methods, **25 failed subtests**, exit 1 |
| `d3d135b` | 16 run, 16 passed, exit 0 | 16 run, 16 passed, exit 0 |

The 25 failures at `502fd61` were the same on both runtimes, and each is a direct assertion:

| Subtests | Failure at `502fd61` |
|---|---|
| R4, after apart, after together, unseen | `(None, True, 'idle', (['delivered', 'delivered'], ['SECOND'])) != ('t2', False, 'running', (['delivered', 'delivered'], []))`: `t2` retired, the agent idle and `SECOND` published early, as the audit observed |
| R4, before apart, before together | `('t2', False, 'idle', …) != ('t2', False, 'running', …)`: `t2` was named afterwards, but the stale completion had already made the agent idle |
| R5, 10 malformed updates | `(['delivered'], []) != (['queued'], [])` |
| R5, retry of the same 10 | `[] != ['one']`: the message was missing from the queue after the restart |

The ten malformed updates that failed were:
- `{"type": "text"}` and `{"type": ""}`, each in both groupings;
- a numeric `text`, `html`, an `image` without `mimeType` and a `resource` without `uri`;
- the thought chunk and the plan.

At `502fd61`, `{}` in both groupings and the list type were already refused, as the audit found for `{}`.

The other two methods pass at both revisions. They confirm behavior the corrections must keep.

**The audit's own probe.** I also ran the audit's independent blocker probe, copied verbatim from the
Reproduction section of M2_REVERIFICATION_2.md, against `d3d135b`:

| Runtime | Runs | Result | `Stale.test_older_completion` | `Evidence.test_invalid_chunk` |
|---|---|---|---|---|
| CPython 3.12.13, SQLite 3.53.1 | 3 | 2 run, OK, exit 0, each time | control and stale both `('t2', False, 'running', [])`, then `t2 interrupted` | `{}`, `{"type": "text"}` and `{"type": ""}`, apart and together: `(['queued'], [])`, retry `['one']` |
| CPython 3.12.3, SQLite 3.46.1 | 3 | 2 run, OK, exit 0, each time | the same | the same |

At `502fd61` the audit reported five failed subtests for this probe: the stale case, and four malformed-content
combinations.

## Results

At `d3d135b` with a clean tree on Linux x86-64, using uv and the locked dependencies, each suite in its own
process.

- **Primary runtime:** CPython 3.12.13 (uv-managed) with SQLite 3.53.1.
- **Comparison runtime:** CPython 3.12.3 (system), in its own locked environment, with `LD_LIBRARY_PATH` set to
  SQLite 3.46.1. SQLite was built from `sqlite-autoconf-3460100.tar.gz` (SHA-256
  `67d3fe6d268e6eaddcae3727fce58fcc8e9c53869bdd07a0c61e38ddf2965071`), and the functional suites ran with
  `-X dev -W error::ResourceWarning`.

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
| `unittest -v tests.m2_remediation` | 16 | 16 / 0 / 0 / 0 | 16 / 0 / 0 / 0 |
| **Thirteen suites** | **304** | **294 / 10** | **294 / 10** |
| `tests.superseded` | | exit 0 | exit 0 |
| `tests.audit_mutations` | | exit 0 | exit 0 |

There were no skips and no ResourceWarnings. The ten errors are exactly the superseded migration tests listed in
`tests/superseded.py`, compared by test id on both runtimes. The thirteen-suite total grows from 300 to 304 by the
four new methods.

`tests.audit_mutations` gave the same counts on both runtimes, matching M1_FOLLOWUP.md:
- M1 to M7: `13, 1, 2, 6, 1, 1, 2`;
- P1 to P3: `2, 1, 2`, with each P control failing once.

**How the nine accepted criteria stay accepted:**
- **AC-1, AC-2, AC-11:** `tests.m2_gate`, and the AC-11 review. No spawn, environment or network code changed.
- **AC-3:** the contract suite's argv and message checks per provider and mode. The fixtures are unchanged. Every
  chunk and plan they send passes the new checks, and every Codex completion they send names its current turn.
- **AC-5, AC-7, AC-8:** the approval, storage and end-to-end tests.
- **AC-9:** the M1 rows above.
- **AC-10:** the mutation results below.

### Mutations

I ran the affected cases: every M2 case in `adapters.acp`, `adapters.codex` and `adapters.jsonrpc`, 46 labels,
including the five new ones and `R2b`. Each case ran against all thirteen suites, with the unmutated control first:

```bash
MUTATION_JOBS=3 python -m tests.remediation_mutations <labels>
```

| Runtime | Control | Detected | Survived | Could not run | Hung | Exit | Time |
|---|---|---|---|---|---|---|---|
| CPython 3.12.13, SQLite 3.53.1 | 0 failures in each of the 13 suites | 46 | 0 | 0 | 0 | 0 | 1,386 s |
| CPython 3.12.3, SQLite 3.46.1 | 0 failures in each of the 13 suites | 46 | 0 | 0 | 0 | 0 | 1,440 s |

Every case was detected by failures in completed suites; none relied on the runner's 60-second deadline. Both
runtimes gave the same verdict for every case, and the same suites noticed it. The counts of failing test and subtest
ids differed only in `m2_contract`, for three cases: `FXa` 23 and 25, `FAb` 25 and 27, `MXa` 21 and 24. The
comparison run used the plain interpreter with `LD_LIBRARY_PATH`; the runner's suite subprocesses do not inherit
`-X dev`.

The new cases and `R2b` are detected by `tests.m2_remediation`, with the same counts on both runtimes. The ids
below come from a separate listing of the failing tests under each mutation:

| Case | Mutation (the correction undone) | Failing ids | Which |
|---|---|---:|---|
| `R2b` (moved) | a completed turn is not retired: `self.finished.add(done)` becomes `pass` | 5 | the R2 "together" case, both "stays retired" groupings and both R4 "before" cases. In the separate listing the R4 "unseen" case also failed once: without retirement, a first-turn completion read before the send resumes lets that turn become current again, which is R2's original race. |
| `R4a` (new) | a completion naming a retired turn ends the turn that is pending | 2 | the two R4 "before" cases |
| `R4b` (new) | a completion naming another, unretired turn ends the current one | 1 | the R4 "unseen" case |
| `R5a` (new) | any string content type acknowledges, as at `502fd61` | 16 | the eight malformed chunks other than `{}`, the list type and the resource, and their retries |
| `R5b` (new) | plan entries are not checked | 2 | the plan case and its retry |
| `R5c` (new) | an embedded resource is not checked | 2 | the resource case and its retry |

Together, `R4a` and `R4b` remove both stale-completion checks, and each is detected alone. A static check of
the catalogue found 303 distinct labels: every fragment matches its source exactly once, every Python variant
compiles, and every SQL variant applies to an in-memory database.

The other M2 cases, in modules this change leaves alone, were not rerun: the gate and environment, `Child`, Claude
and `sanitize`. They were detected at `502fd61` on both runtimes, and the suites only gained tests since then. The
233 M1 cases were not rerun either; the code they mutate is unchanged.

## Remaining limitations

- **A Codex completion that names no turn is now ignored.** At `502fd61` it ended the current turn. If a real Codex
  sent `turn/completed` without its turn id, the turn would stay running until it is interrupted or stopped.
  Appendix A gives `turn/completed` a `turn.id`; tier 3 must confirm it is always sent.
- **With no turn named yet, any unretired completion ends the pending turn.** It may be that turn's own completion,
  read before its `turn/start` answer. The adapter cannot tell it from a stale completion of a turn it never saw,
  for example one from before a resume.
- **The evidence checks cover required fields only.** Optional fields are not checked, for example annotations or
  a tool call's status and content, and full schema validation is still not added. A malformed optional field does
  not stop an otherwise valid update from acknowledging.
- **Minor items the audit named are not addressed,** since only the two blockers were in scope. The Codex denial
  reason is still generic. Retired turn ids still accumulate for a launch's lifetime, and the `turn/started`
  handler still builds a tuple of them for its membership test.
- **Carried over unchanged** from M2_REMEDIATION_2.md:
  - ACP acknowledgement is still an inference, and late ACP output is dropped.
  - Antigravity waits for idle instead of being steered.
  - An early Codex interrupt is refused, not queued.
  - The fixtures are hand-written, and no real CLI has run.
  - Cleanup covers only the direct child process.
  - ACP is pinned to protocol 1, with no `agy` version, and its usage is not stored.
  - Interrupt is not yet reachable from the hub.
  - Only Linux x86-64 was tested.
  - The M1 delivery (at least once) and durability limits still apply.

## Verification commands

From a clean checkout of `d3d135b`, or this report's commit, run each runtime's interpreter in its own locked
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

Run the 46 affected mutation cases:

```bash
MUTATION_JOBS=3 uv run --locked python -m tests.remediation_mutations FXa FXb FXc FXd FAa FAb FAc FAd MXa MXb MAa MAb AXa AXb AXc AXd AXe AAa AAb SXa SAa VXa VAa PXa PAa B1a B1b B1c B2a B3a B3b B3c S2b S2c R1a R1b R2a R2b R3a R3b R3c R4a R4b R5a R5b R5c
```

Run the regressions against the previous revision. Expect 16 run, 14 passed and 25 failed subtests, all in
`Reverification2`:

```bash
git worktree add --detach ../m2-previous 502fd61 && cp tests/m2_remediation.py ../m2-previous/tests/ && cd ../m2-previous && uv run --locked python -m unittest -v tests.m2_remediation
```
