# M2 remediation 5: a Codex action already reported is reported once (AC-6)

Status: correction on branch `claude/loving-bell-ttkwly`, 2026-12-21. It answers the HOLD in
[M2_REVERIFICATION_4.md](https://github.com/smalllimez-oss/agent-room/blob/6ee6444/M2_REVERIFICATION_4.md)
(`audit/m2-independent` at `6ee6444`), and follows [M2_REMEDIATION_4B.md](M2_REMEDIATION_4B.md). The audit branch is
unchanged. Nothing is merged into `main`, and M3 has not started. Independent acceptance remains with the auditor.

The audit's one blocker: on a read-only Codex resume, a completed `fileChange` that the previous launch had already
reported was replayed and reported again. That second violation refused the new launch while `t2` ran:
- the buffered reply `SECOND` was lost;
- the peer message stayed queued.

Live provider execution stays disabled: every test uses the simulated CLIs in `tests/fakes/` and synthetic fixtures.
Nothing already pushed was amended.

| Commit | Content |
|---|---|
| `716335d` | First answer, pushed earlier today by another session without a report: a `tool` record names its item by `ref`, and a replay of an item whose tool record exists is reported no further |
| `8bfb7bf` | This round's correction of `716335d`: each record (tool, violation) carries the `ref` and is made once, and the `ref` covers the turn |
| this report's commit | `M2_REMEDIATION_5.md`, a pointer at the top of `M2_REMEDIATION_4B.md`, a README link, and the wording of one comment in the mutation catalogue (`RPj`) |

**About `716335d`.** This round was briefed with `1ed1b62` as the branch tip. The branch already held `716335d`. It had
code and tests, but no report recorded its verification. Only new commits are allowed, so it stays. I
reviewed it against the audit's constraints and kept its approach, which is the one suggested for this round. It had
two flaws, both closed in `8bfb7bf`:

1. **A lost violation stayed lost.** It treated an item as fully reported once its `tool` record existed. That record
   is written before the violation, as the order requires. A hub that died between the two writes left an item whose
   violation was never recorded. Every later replay of that item was then suppressed, so the violation was never
   reported.
2. **A reused item id passed for the item on record.** Its key left out the turn. An item id that Codex reused under
   another turn was taken for the recorded item, and a real change could be hidden.

## The rule now

### The record of a reported item

A Codex `item/completed` whose item names its thread (`threadId`) and its own id gets a `ref` (`codex.py`). The `ref`
is the SHA-256 of the JSON list:

```
[threadId, item id, turnId, item type, item status]
```

`turnId` is `null` when the frame has none.

Every record the item makes carries this `ref`:
- its `tool` event;
- in read-only mode, for a completed `fileChange`, its `violation`.

The records live in the `events` table, so they survive a hub restart.

### How the hub uses it

**A replay changes nothing.** If the agent already has a record of the same type with the same `ref`, from this launch
or an earlier one, the event is a replay (`hub.py`, `emit`):
- nothing is stored;
- a violation fences nothing.

So the audit's replay of `t1/fc1` adds no record, and `t2` runs to its real completion. `SECOND` is published once, and
the peer message goes out as `t3`.

**A missing record is made.** The check is per type, so a record that was never made is made now. If the tool record
of `t1/fc1` exists but its violation does not (a hub that died between the two), the replay reports the violation and
refuses the launch. It does not write a second tool record.

### What is still reported at once

These are reported exactly as before this round, on receipt, whatever turn they name, with nothing held:

- an item that is not on record;
- an item without a thread id or an item id: it cannot be known, so it is reported each time;
- an item whose turn, type or status differs from the record, `fc1` under `t2` for example;
- an item whose record cannot be read: the read failure counts as "not on record".

That holds at every point a change can be read:
- during startup, while `thread/resume` is unanswered;
- before Codex names the turn;
- when a `turn/start` answer never comes.

No foreign or unidentifiable tool item is dropped.

### What is unchanged

- **Order.** Each item's tool record is still stored before its violation.
- **§7 storage limits.** The allowlist keeps `ref` on a `tool` or `violation` event only, and only as exactly 64
  lowercase hex characters. The thread, turn and item ids are never stored, and neither is any part of the item. An
  `exit`, or any other type, keeps no `ref`. ARCHITECTURE §7 and §9 say so.
- **The schema.** It is unchanged: the `ref` is a field of an event's `payload_json`, which already holds JSON. "One
  schema, no migrations" is untouched: `schema.sql` and `PRAGMA user_version` (4) are as they were. Nothing that checks
  the schema needed a change.

### What `8bfb7bf` changed in `716335d`

| Where | `716335d` | `8bfb7bf` |
|---|---|---|
| `codex.py` `_actions` | `ref` over thread, item, type, status; on a tool record already held (`emit` answers `False`), no violation | `ref` also covers `turnId`; the violation carries the `ref` too; `emit`'s answer is not read |
| `hub.py` `emit`, `_reported` | only a `tool` event is checked, against tool records; the answer is `False` | any event with a `ref` is checked, against records of its own type; nothing is answered |
| `sanitize.py` `persistable` | `ref` kept on `tool` | `ref` kept on `tool` and `violation` |

## Regression tests

The regressions are R10 in `tests/m2_remediation.py`, class `Reverification4`, built from the audit's
[independent replay reproducer](https://github.com/smalllimez-oss/agent-room/blob/6ee6444/M2_REVERIFICATION_4.md#independent-replay-reproducer).
`716335d` added them, and this round adds the `reused` and `lost` cases and the violation's digest.

**The setup, as in the audit.** A read-only Codex agent:
1. names `t1` on `thr_demo`;
2. is released past a fake-only barrier, `audit/release`, and reads `t1`'s completed `fileChange` `fc1`;
3. is refused, with one tool record and one violation.

The hub then restarts and relaunches nothing. An explicit start resumes `thr_demo` in read-only mode, and the human
posts `two`.

**The main test, 32 subtests.** `test_r10_an_action_already_reported_never_stops_the_resumed_turn` reads each case:
- **Placement:** `after` the `turn/start` answer, while `t2` runs with `SECOND` buffered; or `before` it, while the
  answer is unanswered.
- **Grouping:** apart (300 ms between writes) or together (one write).

**`after` placement.** At the checkpoint:
- `t2` is running with `SECOND` buffered;
- two rows are delivered;
- the action records are unchanged.

A peer message then waits, and the fake is released to send the replay and `t2`'s real completion.

| Case | First launch reported | Resumed launch reads | Expected |
|---|---|---|---|
| `control` | `t1/fc1` | nothing | `idle`; three rows delivered; `SECOND` published once; `PEER` goes out as `t3`; records `tool, violation` |
| `named` | `t1/fc1` | `t1/fc1` again: the audit's exact replay | the same as `control`: no new record |
| `idless` | `fc1`, no `turnId` | the same again | the same as `control` |
| `fresh` | `t1/fc1` | `t2/fc2` | refused: `tool, violation` twice |
| `older` | `t1/fc1` | `t1/fc0`, a first report of an older turn's item | refused: `tool, violation` twice |
| `noitem` | an item with no id | the same again: an ID-less replay | refused: `tool, violation` twice |
| `reused` (new) | `t1/fc1` | `fc1` naming `t2` | refused: `tool, violation` twice |
| `lost` (new) | `t1/fc1`, then its violation row removed, as a hub that died between the two writes leaves it | `t1/fc1` again | refused: `tool, violation`, with the tool record not repeated |

**`before` placement.** The replay is read before `turn/start` is answered.
- A new change refuses the launch at once, and `two` stays queued.
- A replay adds nothing, and the checkpoint above follows.

**The other R10 methods.**

| Test | Asserts |
|---|---|
| `test_r10_a_new_change_is_reported_during_startup_and_with_no_start_answer` (4 subtests) | `startupnew`: a new change read while `thread/resume` is unanswered refuses the start. `startupreplay`: a replay there adds nothing, and the turn completes. `unreadable`: an authorizer makes the record unreadable (it denies `json_extract`), so the replay is reported again. `unanswered`: a fake that never answers `turn/start` is refused by a new change at once, well before the 30 s limit. |
| `test_r10_a_tool_record_names_its_item_by_digest_only` | The tool record keeps `action`, `ref`, `tool`, `type`. The violation keeps `detail`, `ref`, `type` (new this round). Both carry the same 64-hex `ref`. Neither `fc-ITEM` nor `/workspace/a.py` appears anywhere in the database dump. |
| `m2_contract` `ToolEvents.test_only_the_action_and_a_plain_name_are_kept` | The allowlist keeps a digest `ref` on `tool` and `violation` (new this round), and drops anything else: non-hex, uppercase, 62 or 66 characters, `None`, a number, a list, or a `ref` on an `exit`. |
| `m2_contract` read-only and strict tool tests | Each Codex tool item has its own `ref`. Tool records still come before the violation. |

### Failing before, passing after

The same test files were copied into detached worktrees of `e1feaaa` (the audited code) and `716335d`, and run there:
- `tests/m2_remediation.py`, SHA-256 `dc9e9233f30029dc06f30cd1abc108db81c56fe96422fc2c9d4282fbed54815f`;
- `tests/m2_contract.py`, SHA-256 `908f533d76a289546dd59a9bf6bd93131c1831a92d714f4dc810e699d0b56e43`.

| Revision | `m2_remediation`, both runtimes | `m2_contract`, both runtimes |
|---|---|---|
| `e1feaaa` | 25 run; 13 failures, 1 error; exit 1 | 20 run; 3 failures; exit 1 |
| `716335d` | 25 run; 9 failures; exit 1 | 20 run; 1 failure; exit 1 |
| `8bfb7bf` | 25 run; all passed; exit 0 | 20 run; all passed; exit 0 |

The failing ids were the same on both runtimes. Each is a direct assertion, apart from one `HubError`.

| Revision | Failing ids | Why |
|---|---|---|
| `e1feaaa` | R10 `named` and `idless`, every placement and grouping (8) | The replay is reported again and refuses the resumed launch: the audit's blocker. Read after the answer, `SECOND` is lost and the peer stays queued. Read before it, `two` stays queued. |
| `e1feaaa` | R10 `lost` (4) | The violation is reported, but the tool record is written twice: `tool, tool, violation` |
| `e1feaaa` | R10 `startupreplay` (error) | The start fails: `HubError: … halted while starting`. A replay during startup refuses the launch. |
| `e1feaaa` | the digest test, `ToolEvents`, and the contract's Codex tool test in both modes | There is no `ref` at all |
| `716335d` | R10 `lost` (4) | The violation is never reported: the launch stays `idle` (`after`) or runs (`before`), with records `tool` only |
| `716335d` | R10 `reused` (4) | `fc1` under `t2` passes for `t1`'s `fc1`. The launch runs on (`t2` completes, or keeps running), and the change is not reported. |
| `716335d` | the digest test and `ToolEvents` | The violation keeps no `ref` |

The controls (`control`, `fresh`, `older`, `noitem`, and `startupnew`, `unreadable` and `unanswered`) pass at all three
revisions. They check behavior that must not change.

### The audit's replay reproducer, verbatim

The Python block of "Independent replay reproducer" was extracted unchanged from `M2_REVERIFICATION_4.md` at `6ee6444`
(SHA-256 `10606419d5ce9f93ed39a8ee4a1868838db8f9f53b101137874a2918b699a1c2`, 57 lines).

| Revision | Both runtimes |
|---|---|
| `e1feaaa` | 4 failures, as the audit expects: `namedapart`, `namedtogether`, `idlessapart`, `idlesstogether`, each `refused` with `tool, violation` twice, rows `delivered, delivered, queued`, no reply |
| `716335d` | OK |
| `8bfb7bf` | OK in each of 3 runs. All six cases (`control`, `named` and `idless`, each apart and together) end `idle`, with three rows delivered, `SECOND` published once, and the records `tool, violation` |

## Results

At `8bfb7bf`, on Linux x86-64 (4 CPUs), using uv and the locked dependencies (`jsonschema` 4.26.0). Each suite ran in
its own process.

- **Primary runtime:** CPython 3.12.13 (uv-managed) with SQLite 3.53.1.
- **Comparison runtime:** CPython 3.12.3 (system), in its own locked environment, with `LD_LIBRARY_PATH` set to
  SQLite 3.46.1. SQLite was built from `sqlite-autoconf-3460100.tar.gz` (SHA-256
  `67d3fe6d268e6eaddcae3727fce58fcc8e9c53869bdd07a0c61e38ddf2965071`, the same as in 4B). Everything on this runtime
  ran with `-X dev -W error::ResourceWarning`, except the mutation runner.

Both runtimes reported their SQLite version through `sqlite3.sqlite_version` and through `SELECT sqlite_version()`, from
an interpreter started with an empty environment.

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
| `unittest -v tests.m2_remediation` | 25 | 25 / 0 / 0 / 0 | 25 / 0 / 0 / 0 |
| **Thirteen suites** | **313** | **303 / 10** | **303 / 10** |
| `tests.superseded` | | exit 0 | exit 0 |
| `tests.audit_mutations` | | exit 0 | exit 0 |

There were no skips and no ResourceWarnings. The ten errors are exactly the superseded migration tests listed in
`tests/superseded.py`, compared by test id on both runtimes. The total grows from 310 to 313 by the three R10 methods.
`m2_remediation` took 56 s on the primary runtime and 59 s on the comparison runtime.

`tests.audit_mutations` gave the same counts on both runtimes, matching M1_FOLLOWUP.md:
- M1 to M7: `13, 1, 2, 6, 1, 1, 2`;
- P1 to P3: `2, 1, 2`, with each P control failing once.

The other accepted criteria hold as in 4B:
- **AC-1, AC-2, AC-11:** no spawn, environment or network code changed.
- **AC-3:** the fixtures are unchanged.
- **AC-5, AC-7, AC-8:** the approval, storage and end-to-end tests pass. AC-7's allowlist test now covers `ref`.
- **Order of records:** the contract test's read-only case still stores its tool events before the violation.

### The audit's probes A and B

Extracted verbatim from the Reproduction section of M2_REVERIFICATION_3.md at `dfe17fd`, as the round-4 audit did
(SHA-256 `a838069ddf85e313bbb19a462ead80f217ec19ed9fba9efad0d8cf9b86a5af03` and
`efbfc0ecd7d27497431fdd53a5dd591ec3ed6ace839b8d4bc10df1e42bdd7743`, both unchanged). Each ran three times per runtime
at `8bfb7bf`.

| Probe | Primary, 3 runs | Comparison, 3 runs |
|---|---|---|
| A, Codex on the resumed thread | OK every run. All ten snapshots are `('t2', 'SECOND', False, 'running', (['delivered', 'delivered'], []))` | The same |
| B, ACP refusal and retry | OK every run, all six subtests. `absent` and `bad` stay queued and are retried in both groupings; `minimal` is delivered in both | The same |

### Mutations

**The catalogue.** The RP cases (for replay; `R10a` and `R10b` are M1 labels) undo one part of this round each:

| Case | Module | Mutation (the correction undone) |
|---|---|---|
| `RPa` | `codex` | no item gets a `ref` |
| `RPb` (redefined) | `codex` | the violation carries no `ref`, so a replay is refused again |
| `RPc` | `codex` | the item id is left out of the `ref`: any item of the same thread, turn, type and status passes for another |
| `RPd` | `hub` | no record is read: every replay is recorded and refused again |
| `RPe` | `hub` | a record that cannot be read counts as made |
| `RPf` | `sanitize` | no `ref` is stored, so nothing is ever on record |
| `RPg` | `sanitize` | any `ref` is stored, not only a 64-hex digest |
| `RPh` (new) | `codex` | the turn is left out of the `ref`: `fc1` under `t2` passes for `t1`'s `fc1` |
| `RPi` (new) | `hub` | only tool records are checked: a replay's violation is refused again |
| `RPj` (new) | `hub` | every record is judged against the tool records: a violation is dropped once its item's tool record exists, the first one included |
| `RPk` (new) | `sanitize` | a violation's `ref` is not stored, so a replay is refused again |

- `RPb` meant "the hub's answer is ignored" at `716335d`. That answer no longer exists.
- `RPd`, `RPe` and `RPf` follow the new code.
- `R9b` is unchanged.

A static check on both runtimes found:
- 320 distinct labels;
- every fragment matching its source exactly once;
- all 315 Python variants compiling;
- all 5 SQL variants applying to an in-memory database.

**The affected cases.** I ran 45 cases, 38 of them M2 and 7 M1:
- every case in `adapters.codex` (30);
- every other case whose fragment lies in the hub functions `emit` and `_reported`, or in `sanitize.persistable` (8);
- the other RP cases (7).

Each case ran against all thirteen suites, with the unmutated control first, three workers per runtime, and 180 s per
suite:

```bash
MUTATION_JOBS=3 python -m tests.remediation_mutations <labels>
```

| Runtime | Control | Detected | Survived | Could not run | Suites at the deadline | Time |
|---|---|---|---|---|---|---|
| CPython 3.12.13, SQLite 3.53.1 | 0 failures in each of the 13 suites | 45 | 0 | 0 | 2: `m2_remediation` under `VXa` and `RPj` | about 2,000 s |
| CPython 3.12.3, SQLite 3.46.1 | 0 failures in each of the 13 suites | 45 | 0 | 0 | the same 2 | 2,066 s |

Both runs ended with the line `45 cases: 45 detected, 0 survived, 0 could not run`.
- The comparison run's exit status was 0.
- The primary run's exit status was not captured: I stopped the shell that had chained the two runs, so that they ran
  side by side. The runner exits non-zero only on a survivor or a case that could not run, and there was neither.

The two runs overlapped for most of their time. The load average I sampled was 1.4 with one run and 2.3 with both, on
4 CPUs.

**The verdicts agreed.** Both runtimes gave the same verdict for every case, and the same suites noticed it. The
counts of failing test and subtest ids differed in three cases only:
- `MXa`: `m2_contract`, 22 and 23;
- `R2a`: `m2_remediation`, 44 and 45;
- `R6a`: `m2_remediation`, 28 and 29.

**No case relied on the runner's deadline.** `VXa` (the read-only check removed) and `RPj` (the violation judged by
the tool record, so the first one is suppressed too) both stop the first launch's refusal. Each R10 setup then waits
its full 10-second poll for that refusal, and `m2_remediation` passes 180 s. For both, `m2_contract`'s read-only tool
test fails directly in a completed suite. The listing below shows that `m2_remediation` also fails them directly when
it is given the time.

**The failing ids.** They come from a separate listing of `m2_remediation` and `m2_contract` under each case, run
alone in memory with no time limit. `R10` below is
`test_r10_an_action_already_reported_never_stops_the_resumed_turn`. Each of its cases counts 4 subtests (two
placements, two groupings).

| Case | `m2_remediation` | `m2_contract` | Which, and how |
|---|---:|---:|---|
| `RPa` | 14 | 2 | R10 `named`, `idless`, `lost`; `startupreplay`; the digest test. Codex's two tool tests: no `ref` |
| `RPb` | 10 | 0 | R10 `named`, `idless`; `startupreplay`; the digest test. The replay is refused again |
| `RPc` | 10 | 0 | R10 `older` and `noitem`; `startupnew`; `unanswered`. A new item passes for one on record |
| `RPd` | 13 | 0 | R10 `named`, `idless`, `lost`; `startupreplay` |
| `RPe` | 1 | 0 | `unreadable`: a record that cannot be read hides the change |
| `RPf` | 14 | 3 | As `RPa`, plus the allowlist test |
| `RPg` | 0 | 1 | The allowlist test: a `ref` that is not a digest is stored |
| `RPh` | 4 | 0 | R10 `reused` |
| `RPi` | 9 | 0 | R10 `named`, `idless`; `startupreplay` |
| `RPj` | 37 | 1 | Every R10 case except `noitem` (28), the four startup cases, the digest test, and the four R9 violation guards: no first violation. `m2_contract`'s read-only tool test |
| `RPk` | 10 | 1 | R10 `named`, `idless`; `startupreplay`; the digest test; the allowlist test |
| `VXa` | 41 | 1 | Every R10 case (32), the four startup cases, the digest test, and the four R9 guards. `m2_contract`'s read-only tool test |

The listings were identical on both runtimes, id for id, for all twelve cases.

The other 34 cases (27 M2 and 7 M1) were already in 4B's catalogue, and were detected here as before. The other 275
cases were not rerun, because this change leaves their code alone:
- 49 M2 cases, in the other adapters, the process and JSON-RPC layers, and the gate;
- 226 M1 cases, in hub and sanitizer functions this round does not touch, the schema and the server.

## Remaining limitations

- **The record is only as good as Codex's ids.** A replay is recognised by its thread, turn, item id, type and status.
  - **A false replay.** If Codex reused all five for a different action, that action would be taken for a replay and
    not reported.
  - **A reported replay.** If a replay changed any of them (a `turnId` present the first time and absent the next,
    say), it would be reported again and refuse the launch, as in round 4. That is the conservative side: an item that
    does not match its record exactly is uncertain, and uncertain changes are reported.

  Tier 3 must confirm that item ids are unique within a thread, and what a native `thread/resume` actually sends.
  Whether native Codex replays completed items at all is still unconfirmed.
- **The permission mode is fixed for an agent's life.** V1 has no way to change it. If a later version adds one,
  replaying in read-only mode an item recorded under `strict` or `workspace` would raise a violation, because that item
  has a tool record but no violation record. That errs on the side of reporting. Such a version must decide whether a
  replay is judged by the mode it happened in.
- **The lookup scans the agent's events.** `json_extract` runs for each identified record, without an index
  (`shortcut:` in `hub.py`). Add an index if event volume makes that slow.
- **The `ref` is a plain SHA-256, not keyed.** It keeps provider text out of the database. It does not hide ids that
  can be guessed. Item ids are not secrets.
- **A refused launch's reply is still lost, as §4 specifies.** This applies only to a launch refused for a change that
  is new or not on record (`fresh`, `older`, `noitem`, `reused` and `lost`).
  - Read while `t2` runs: `two` stays delivered, its reply is not published, and the peer message waits for the next
    start.
  - Read before Codex names `t2`: `two` stays queued.
- **R10's setup waits up to 10 s for the first launch's refusal.** A mutation that removes the refusal (`VXa`, `RPj`)
  therefore runs `m2_remediation` past the runner's 180-second deadline. Both are detected directly by `m2_contract`
  and, given the time, by `m2_remediation`. The setup could end its wait once the fake has run its last step. That would
  have changed the test file while the mutation runs measured it, so it is left for a later round.
- **What was measured.** Every result above is for `8bfb7bf`. This report's commit changes only documentation and the
  wording of one comment.
- **Carried over unchanged** from M2_REMEDIATION_4B.md:
  - Codex frames without a turn id are never tied to a turn.
  - ACP acknowledgement is inferred from the first valid update, and ACP validation is strict about optional fields.
  - The Codex denial reason is still generic, and `finished` grows for a launch's lifetime.
  - Antigravity waits for idle instead of being steered.
  - An early Codex interrupt is refused, not queued.
  - The fixtures are hand-written, and no real CLI has run.
  - Cleanup covers only the direct child process.
  - ACP is pinned to protocol 1, with no `agy` version, and its usage is not stored.
  - Interrupt is not yet reachable from the hub.
  - Only Linux x86-64 was tested.
  - The M1 delivery (at least once) and durability limits still apply.

## Verification commands

From a clean checkout of `8bfb7bf`, or this report's commit, with `audit/m2-independent` fetched. Run each runtime's
interpreter in its own locked environment. On the SQLite 3.46.1 runtime, add `-X dev -W error::ResourceWarning` after
`python` for everything but the mutation runner.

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

Run the 45 affected mutation cases:

```bash
MUTATION_JOBS=3 uv run --locked python -m tests.remediation_mutations H05c H10a T2 R01d R02c V03a V03b FXa FXb FXc FXd MXa MXb AXa AXb AXc AXd AXe SXa VXa PXa PSa B3b S2b S2c R2a R2b R3c R4a R4b R6a R6b R9a R9b RPa RPb RPc RPd RPe RPf RPg RPh RPi RPj RPk
```

Run the new tests against the audited code and against `716335d` (each run should fail as tabled above):

```bash
for rev in e1feaaa 716335d; do git worktree add --detach "../m2-$rev" "$rev" && cp tests/m2_remediation.py tests/m2_contract.py "../m2-$rev/tests/" && (cd "../m2-$rev" && uv run --locked python -m unittest -v tests.m2_remediation tests.m2_contract); done
```

Extract the audit's probes A and B and its replay reproducer unchanged, then run each from this checkout:

```bash
git show dfe17fd:M2_REVERIFICATION_3.md | sed -n '/^import asyncio, unittest$/,/^unittest.main(verbosity=2)$/p' > ../A.py
```

```bash
git show dfe17fd:M2_REVERIFICATION_3.md | sed -n '/^import unittest, json$/,/^unittest.main(verbosity=2)$/p' > ../B.py
```

```bash
git show 6ee6444:M2_REVERIFICATION_4.md | sed -n '/^### Independent replay reproducer/,$p' | sed -n "/<<'PY'$/,/^PY$/p" | sed '1d;$d' > ../replay.py
```

```bash
for p in A B replay; do uv run --locked python - < "../$p.py"; echo "$p exit $?"; done
```

The three files should have the SHA-256 values given above. A and B should pass, B with all six subtests, and the
reproducer should pass with every case `idle`.
