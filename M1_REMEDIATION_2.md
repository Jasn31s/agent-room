# Agent Room · M1 remediation, round 2

**Disposition: corrected, awaiting independent re-verification. M1 is not accepted.** All 17 failing
checks of [M1_REVERIFICATION.md](M1_REVERIFICATION.md) were reproduced before any change and now pass,
with its six controls. They were not patched one by one: they come from five shared causes, and each
cause was replaced by one mechanism (§3). Looking for the other members of each class, with
independent analysts and verifiers and with mutation, found @@EXTRA@@ more failure paths, which are
corrected too (§5). The audit's own files are untouched. No M2 work was
started and nothing was merged into `main`.

| | |
|---|---|
| Re-verified revision | `f8ca474` on `claude/nifty-tesla-62iqin` |
| Re-verification | `a36a496` on `audit/m1-independent`: `M1_REVERIFICATION.md` |
| This remediation | the commit that adds this text, on `claude/nifty-tesla-62iqin`. The branch first merges `a36a496`, so the report is in the tree, as the first audit's commit was |
| Date | 15 and 16 December 2026 |

## 1. Results

Run on Cloud Linux, CPython 3.13.18, SQLite 3.53.1, uv 0.11.32, with the locked dependencies. The
five suites were also run on CPython 3.12.3. The re-verification used CPython 3.12.14.

| Check | At `f8ca474` | This revision |
|---|---|---|
| Baseline, `unittest discover -s tests -t .` | 18/18 | @@BASELINE@@ |
| First audit, `tests.audit_m1` | 42/42 | @@AUDIT@@ |
| First remediation, `tests.remediation_m1` | 26/26 | @@REM1@@ |
| Re-verification's checks, `tests.reverification_m1` (new file, the report's block verbatim) | 23 run, **17 failed**, 6 controls passed, same 17 on three runs | @@REVERIFICATION@@ |
| Second remediation, `tests.remediation2_m1` (new) | did not exist | @@REM2@@ |
| The five suites with `-X dev -W error::ResourceWarning` | first three: clean | @@XDEV@@ |
| The five suites on CPython 3.12.3 | not run | @@PY312@@ |
| Audit mutations, `tests.audit_mutations` | 10 of 10 detected by the baseline | @@AUDITMUT@@ |
| Remediation mutations, `tests.remediation_mutations` | 54 of 54 | @@REMMUT@@ |
| `git diff aefe4bd -- AUDIT_M1.md tests/audit_m1.py tests/audit_mutations.py` | empty | empty (0 bytes) |
| `git diff a36a496 -- M1_REVERIFICATION.md` | | empty (0 bytes) |
| SHA-256 of `tests/reverification_m1.py` | | `5ce32b1f…c905`, the value the report states for its block |

Exact output is in [Appendix A](#appendix-a--exact-output).

## 2. The re-verification was reproduced first

I extracted the Python block from `M1_REVERIFICATION.md` with the report's own command, checked its
SHA-256 against the value the report gives (it matches), and ran it three times in a clean checkout
of `f8ca474`. Each run: 23 tests, 17 failures, no errors, the same 17 tests. Every failure showed
the values the report quotes, for example `(True, 1, 'allowed', True)` for R01, `(True, True, 1)`
for R02 and `((1, 1), 'TypeError')` for R14. The six controls passed.

The block is now `tests/reverification_m1.py`, byte for byte. It runs as written; nothing in it was
adapted to the corrected code. Its file name keeps it out of baseline discovery, which must stay at
18 tests for the first audit's mutation runner.

## 3. Five shared causes, and one mechanism for each

The 17 findings are symptoms of five things the first remediation left undecided. In each case the
code had a correct pattern somewhere and no rule that made it hold everywhere.

**Cause 1 · Nothing ordered changes to memory against changes to SQLite.** (R01, R02, R14, R17)
Each method interleaved the two in its own order. A grant could be answered before its record was
committed (R01, R17), a fence could be held up by a log write (R02), and a launch could be registered
with nothing to clean it up when the next write failed (R14).

Now two rules, stated at the top of `hub.py` and in ARCHITECTURE §7:

- *Grant after commit.* Whatever extends authority takes effect only once the transaction that
  records it has committed and has changed exactly the row it meant to.
- *Revoke before write.* Whatever removes authority happens in memory first and cannot be stopped
  by a failed write. Recording it is best effort and is completed when storage works again.

They are carried by four small functions, not by care at each call site:

| Function | What it guarantees |
|---|---|
| `Hub._tx()` | The commit is inside the transaction's failure handling. Whatever fails, the transaction is rolled back. If the rollback fails too, `_quarantine()` makes the hub refuse all work and shut down, because the connection may then show what was never stored. |
| `Hub._write()` | An INSERT or UPDATE that a grant or a revocation depends on must change exactly the expected number of rows. One that silently changed nothing is a failed write. Every such statement goes through it. |
| `Hub._end()` | Fencing is memory only and cannot fail. The exit confirmation is scheduled before anything is written. The writes that follow go through `_best_effort()`, which logs a failure and never raises. |
| `Hub.start_agent()` | From registering the launch to recording it as verified is one `try`: whatever fails in it ends the launch through `_end()`. The `idle` state is stored before the launch counts as verified. |

**Cause 2 · A launch's ownership ended where the process stopped looking.** (R03, R14, R16) The
account reservation lived only in memory, so `close()` and a restart forgot it. The delivery task
belonged to the agent id, so an old launch's task could occupy its successor's slot.

Now a launch owns everything that runs on its behalf: its starter, its one delivery task, the
approvals it waits for. Ending the launch ends all three (`Hub._confirm_exit`). The reservation is
a column, `agents.exit_confirmed`: written 0 together with `starting`, before a process exists, and
written 1 only together with the final state after the adapter confirmed the stop. `lock_provider`
and `start_agent` read it from the database. `close()` raises and leaves the hub open and holding
its home while any stop is unconfirmed, so that it can be retried. If the process ends anyway, or
crashes, the next hub finds the agent unconfirmed and will neither start it nor move its provider's
lock until the human calls `confirm_stopped`.

**Cause 3 · The policy lived on one route.** (R08, R09, R10, R13) Classification, identity and the
rule check were written for permission requests. Room tool calls did not pass through them (R13),
rules the human typed were stored in whatever form they were typed (R08), and each validator had its
own idea of "blank" or "well formed" (R09, R10).

Now one function, `_identify()`, classifies a call and gives it its subject, for every route: a
permission request, a rule (`_rule_subject()`), and a room tool call itself (`Hub._permit()`, called
by `post`, `read_messages` and `share_reasoning`). One function, `_decide_by_rule()`, is the policy
for all of them. The room endpoint and the broker therefore cannot disagree: they are the same code
with the same input.

**Cause 4 · What may be stored was decided per call site.** (R04, R05, R06, R11, R12, R15) Each
caller scrubbed what it remembered to scrub, the event harvester walked whatever it was given, and
rows written by an earlier version were trusted.

Now the boundary is where a column is written: `_set_state()` and `_record()` scrub the reason they
store, whoever supplied it; `_plain()` refuses names, paths and tool names that read like a
credential. The harvester only follows keys known to nest a provider event, to a fixed depth, and
keeps a usage label only if it is built from a vocabulary of counter words. Migration 003 applies
today's boundary to every column an earlier version wrote, through SQL functions that are the hub's
own (`scrub`, `clean_json`, `rule_subject`, `absolute`), and retires what cannot be made exact.
`Hub.db` is a property that refuses once the hub is closed.

**Cause 5 · The budget had two sources of truth.** (R07) The pause flag and the credit count were
updated separately, so a refunded credit left the room paused.

Now a paused room has no credit left, in the hub (`Hub._refund()` ends the pause in the same
statement that returns the credit) and in the database (a trigger). And one rule covers every exit
of a delivery: a credit is spent only by a turn that is recorded as delivered.

## 4. Finding by finding

"Guarded by" names the auditor's check first (`tests/reverification_m1.py`), then tests in
`tests/remediation2_m1.py`, then mutation cases in `tests/remediation_mutations.py`. "Corrected"
means the auditor's check passes; whether a finding is closed is the auditor's call.

**R01 · A grant after a failed approval commit. Corrected.** The commit is now inside `_tx()`'s
guard. A failed commit is rolled back; the waiter is denied; the next transaction works; no rule and
no `allowed` row can be read. If the rollback fails as well, the hub quarantines itself.
Guarded by `test_r01_commit_failure`; `test_a_failed_commit_leaves_nothing_behind_on_any_route`,
`test_a_connection_that_cannot_roll_back_grants_nothing_more`. R01a to R01f.

**R17 · A rule-based grant whose status update changed no row. Corrected.** A grant by rule is
answered only if `_record()` changed exactly that row; otherwise the answer is a deny. The same
check now applies to every insert and update a decision depends on (§5, T8).
Guarded by `test_r17_missing_decision_update`; `test_a_grant_by_rule_needs_its_record`,
`test_a_write_that_stored_nothing_is_a_failed_write`. R17a, R17b.

**R02 · A failed event write prevented immediate revocation. Corrected.** `emit()` fences a
violation or an exit before it stores anything. `_end()` cannot fail before the launch is fenced, its
waiters are denied and its exit confirmation is scheduled. A storage failure is logged with the
error type and never raised into the adapter. The account stays reserved until the exit is confirmed
and recorded.
Guarded by `test_r02_violation_record_failure`; `test_fencing_does_not_depend_on_storage` (every
write refused, not only the event), `test_a_stop_that_cannot_be_recorded_is_not_confirmed`,
`test_an_allow_is_not_handed_to_a_launch_that_was_fenced_meanwhile`. R02a to R02d.

**R03 · Shutdown released ownership after a failed stop. Corrected.** `close()` raises while any
agent has not confirmed its stop, a stop that does not return within the timeout included, and the
hub then stays open, closing, with its home locked; calling `close()` again retries. Across a
process exit the reservation is in the database (cause 2). Recovery no longer treats `stopping` as
confirmed.
Guarded by `test_r03_shutdown_stop_failure`;
`test_close_reports_an_unconfirmed_stop_and_can_be_retried`,
`test_a_stop_that_does_not_return_is_not_a_confirmed_stop`,
`test_an_exit_after_a_failed_stop_keeps_the_account_reserved` and
`test_a_crash_keeps_the_account_of_what_was_running_reserved` (both with a real process),
`test_what_an_earlier_hub_left_running_is_not_assumed_stopped`. R03a to R03g.

**R04 · Two paths retained a recognizable token. Corrected.** A usage label is kept only if it is
made of known counter words, so it cannot carry a credential of any shape. A state reason is
scrubbed in `_set_state()`, for intermediate and final states alike. The same was done for every
other text a caller can supply (§5).
Guarded by `test_r04_persistence`; `test_usage_labels_come_from_a_vocabulary`,
`test_no_text_a_caller_supplies_is_stored_or_shown_unscrubbed`. R04a to R04d.

**R05 · Nested content under an excluded branch was harvested. Corrected.** The harvester follows
only `event`, `payload`, `params`, `message` and `item`, at most eight levels deep, and does not
search an event that is raw reasoning. A summary is taken from a reasoning item's own `summary` and
from nowhere else.
Guarded by `test_r05_raw_boundaries`; `test_a_summary_is_taken_only_from_a_place_known_to_hold_one`
(twelve hidden places, five recognized ones). R05a to R05d.

**R06 · A numeric `usage` raised. Corrected.** A scalar or a list where the usage mapping belongs
is ignored. Guarded by `test_r06_scalar_usage`;
`test_malformed_and_hostile_shapes_are_ignored_not_raised`. R06.

**R07 · A refunded credit left the room paused. Corrected.** Cause 5. The inboxes the pause turned
away are woken once, oldest agent first. A recipient that keeps refusing is not retried in a loop.
Guarded by `test_r07_refund_after_pause`;
`test_a_returned_credit_goes_to_what_the_pause_held_and_nothing_loops` (three refusing recipients
are each offered the turn exactly once and the fourth receives it),
`test_a_room_is_never_paused_while_it_has_credit`, `test_a_pull_is_all_or_nothing`. R07a to R07c.

**R08 · Two command representations shared one approval. Corrected.** A command's subject is always
JSON, for a command without options too, so a command line that spells another command's JSON is a
different subject. Only fields whose meaning is known are left out: the labels `description` and
`timeout`, and `run_in_background` and `dangerouslyDisableSandbox` when they are `false`. Rules the
human writes and rules a decision remembers use the same form. Stored rules are rewritten by
migration 003; an allow that could be read two ways is retired, a deny is kept in both readings.
Guarded by `test_r08_action_identity`; `test_a_command_has_one_identity_in_one_form`,
`test_the_reverse_collision_is_closed_too`,
`test_other_tools_are_told_apart_by_type_and_not_by_key_order`,
`test_a_rule_is_stored_in_the_form_requests_are_compared_in`,
`test_stored_rules_are_rewritten_exactly_or_retired`. XCMD, R08a, R08b.

**R09 · Incomplete MCP names were queued. Corrected.** `mcp__<server>__<tool>` must have both
parts; anything else is unclassifiable and denied before a rule or the human sees it.
Guarded by `test_r09_classification`; `test_an_mcp_tool_name_needs_a_server_and_a_tool`. R09.

**R10 · Blank settings matched. Corrected.** A version, a field name or a text setting that is
empty or whitespace makes the expectation uncheckable. Guarded by `test_r10_blank_settings`;
`test_settings_must_be_nonblank_to_be_checkable`. R10a, R10b.

**R11 · A relative profile path survived the upgrade. Corrected.** Migration 003 makes every
profile directory absolute. `~` is expanded. A relative path has no base the hub can know, so it is
resolved under the hub's home and its profile stops being the authorized account: agents bound to
it do not start until the human has looked at the path and locked the profile again. Nothing is
rebound silently. Guarded by `test_r11_upgrade_path`;
`test_a_profile_path_is_absolute_and_never_silently_rebound`. R11.

**R12 · A closed hub surfaced SQLite's exception. Corrected.** Every operation that changes
something refuses while the hub is closing, and `Hub.db` refuses once it is closed.
Guarded by `test_r12_closed_api`; `test_a_closed_hub_refuses_every_operation_with_a_hub_error`,
which fails when a public method is added without being placed in it. R12.

**R13 · Broker decisions and MCP delivery disagreed. Corrected.** Cause 3. A refused room call is
recorded as a denied request and the agent is told `denied: <reason>`. The check is synchronous;
no room tool blocks.
Guarded by `test_r13_room_policy`; `test_every_room_tool_call_is_judged_by_the_one_policy` (each
tool, a spawned and an attached caller, a hard deny in each text argument, a deny in each scope,
controls before and after), `test_the_broker_and_the_endpoint_give_the_same_answer`,
`test_a_request_carries_exactly_one_authorization_header`. R13a to R13e.

**R14 · A rejected first state write left a launch without a starter. Corrected.** Cause 1.
Guarded by `test_r14_start_write_failure`; `test_a_start_is_one_cleanup_scope` (a factory that
raises, a `start` that fails at call time, a `verified` that cannot be stored). R14a, R14b.

**R15 · A bearer marker in an old rule's tool column survived the upgrade. Corrected.** Migration
003 scrubs every column an earlier version wrote from caller or provider text, removes rules whose
tool is not a tool name, and deletes stored events again.
Guarded by `test_r15_upgrade_metadata`; `test_no_historical_column_keeps_a_credential` (schema 1
and schema 2, a marker in each such column). R15.

**R16 · A replacement launch waited for the old launch's send. Corrected.** Cause 2.
Guarded by `test_r16_restart_while_old_delivery_waits`;
`test_stopping_a_launch_ends_its_delivery_task`,
`test_a_delivery_task_cancelled_before_it_ran_frees_its_slot`,
`test_a_launch_that_dies_while_it_is_sent_a_turn_did_not_receive_it`,
`test_a_turn_whose_record_failed_is_not_sent_to_the_same_launch_again`. R16a to R16c.

**The partial findings T1 and X3, and the regression X4**, are R10, R11 and R06.

## 5. Beyond the report: @@EXTRA@@ more failure paths

Found by the independent analysis of `f8ca474` (§6, ids T and L), by running each mechanism against
its own class, by mutation, and by the independent verification of the corrected code (ids SL, PI
and later). Rows T4 to 30 were present at `f8ca474`. The verification rows say where a defect was in
my own correction. All are corrected and tested, except where a row says otherwise.

| # | Class | What failed | Now |
|---|---|---|---|
| T4 | R01 | After one failed commit, every later single-statement write joined the open transaction: a token revocation, a lock change or a deny rule was reported as done and was gone after a restart. | `_tx()` leaves no transaction open. |
| T8 | R17 | An INSERT that stored nothing handed back the previous row's id. The human's approval of one request could be answered to another agent's unstored request, and a message could be queued for the wrong agent. A revocation or a lock change that changed nothing was reported as done. | `_write()`. |
| T1, L5 | R14 | A launch was marked verified before `idle` was stored. If that write failed, `start_agent` raised and the launch kept full tool authority. | Stored first, inside the start's cleanup scope. |
| T3, L2 | R02 | One failed state write in `_end()` aborted `close()` before any adapter was stopped, and the failed close was remembered, so it could never be retried. | `_end()` cannot raise; a failed close is retried by the next call. |
| T2 | R02 | After a confirmed stop whose final write failed, the agent stayed `stopping` with no launch: it could not be started, and stopping did nothing. A deny that could not be recorded stayed `pending`. | The launch is kept until its exit is recorded, so stopping again completes it. `_settle_unrecorded()` records missed denies at the next request. |
| T5, L7 | R07 | A credit reserved for a turn was returned on one exit only. A stop or a shutdown in mid-send, or a failed state write, kept it. | One rule: `_pump()` settles in a `finally`. |
| T6 | R07 | A pull that failed half way lost the message it had already marked, and its credit. A push whose mark could not be stored was sent again at every idle, without bound. | A pull is one transaction. A turn whose outcome cannot be recorded ends its launch (SL-6). |
| T10 | R01 | A migration that failed left the connection open inside its transaction while the home lock was released. | `connect()` closes it. |
| L1 | R03 | After a crash, an agent the hub had already recorded as unconfirmed could be started and its lock moved. | `exit_confirmed`. |
| L3 | R14 | An adapter whose `start()` failed at call time left a launch and a token that could never be stopped. | Same cleanup scope. |
| L4 | R02 | An allow the human decided just before a fence was still handed to the fenced launch. | Rechecked when the answer is handed over; recorded as expired. |
| L6 | R03 | A `stop()` that ended in `CancelledError` could never be retried. | Anything but a normal return is a failed stop. |
| L8 | M01 | A gate request in flight when the server stopped began to wait after the one deny, and held the server open. | The server keeps denying while it waits. |
| 14 | R05 | A summary-shaped object under a secret-named key, inside an event classified as raw reasoning, or next to a thinking block was harvested. | Only known envelope keys are followed. |
| 15 | R06 | A deeply nested event raised `RecursionError` into the adapter. | Depth limit; `sanitize()` gives up instead of raising. |
| 16 | R04 | A usage label of any unrecognized secret shape (hex, mixed case) was stored. | Vocabulary. |
| 17 | R04 | `deny_pending(reason)` stored and returned the caller's text unscrubbed. | `_deny()`, `_record()`. |
| 18 | R04 | A room, agent or profile could be named like an API key (`sk-ant-…` is a valid name), and a project or profile path could contain one; both were stored and shown to peers. | `_plain()`. |
| 19 | R08 | `{"command": "x", "sandbox": false}` shared the plain command's remembered allow, because every `false` or `null` field was dropped, not only the known ones. | Only known defaults are left out. |
| 20 | R08 | A rule typed for an MCP tool with its keys in another order, or for a room tool with a default spelled out, silently matched nothing. For a deny that is a rule the human believes in and that does not work. | `_rule_subject()`. |
| 21 | R13 | With two `Authorization` headers the connection check read the last and the tool call the first. | Exactly one is accepted. |
| 22 | H02 | `~//.codex` and `~/./.codex` were not recognized as the protected path. | Repeated slashes and `/./` are folded before comparing. |
| 23 | M02 | Deleting `hub.lock` under a running hub admitted a second hub, which reset the first one's state. | The directory itself is locked too. |
| 24 | R03 | An adapter that ignored cancellation was never stopped, and a start whose caller was cancelled went live if the adapter swallowed the cancellation. | Bounded wait before `stop`; the cancellation is honoured. |
| 25 | R12 | Duplicate names and unknown ids surfaced as `sqlite3.IntegrityError`. | Checked first, refused as `HubError`. |
| 26 | R15 | Reasoning bodies, request inputs, session ids, state reasons and paths written by earlier versions were not re-examined on upgrade. | Migration 003. |
| 27 | R16 | A delivery task cancelled before it first ran never freed its slot; the agent then received nothing until the hub restarted. | Freed by the task's end, however it ends. |
| 28 | R01 | An attached agent could be stored without its token, an event without the message it produced, a credit without its turn. | Each pair is one transaction. |
| 29 | H01 | **In my own first-remediation suite:** the test that plants an ambiguous allow still planted it in the old subject form, so after R08 it passed whatever the code did. Found because mutation H01a survived. | The fixture uses the current form. |
| 30 | H09 | **Also by mutation:** once reasons were scrubbed, no test noticed an exception's text in a failure reason. | Asserted exactly. |
| SL-1 | R02 | **In my correction:** text SQLite cannot encode (a lone surrogate, which valid provider JSON can carry) made the "best effort" writes raise. `emit` raised into the adapter, and a launch with such a reason could never be confirmed stopped, nor the hub closed. | The scrubber redacts it; `_best_effort()` and `emit()` catch any exception. |
| SL-2 | R03 | **In my correction:** `close()` bounded its first wait but not its second, so a stop retried during shutdown, or a send that ignored cancellation, could hold it for ever. | One bounded wait. A stuck call of an agent that is confirmed stopped is abandoned. |
| SL-3 | R03 | **In my correction:** migration 003 took an agent that `f8ca474` had left `refused` with a failed stop for confirmed. | Every `refused` agent of the old schema is unconfirmed; the human confirms once. |
| SL-4 | R02 | **In my correction:** revoking an attached session's token was only a write, so a failed write left the session authorized, against my own rule. | Revoked in memory first (`Hub._revoke`); the human is told when it is not on record. |
| SL-5 | R16 | An adapter of a launch that had been stopped and replaced could still ask for a permission and was answered for its successor. Present at `f8ca474`. | Adapters get `ask`, bound to their launch as `emit` is. |
| SL-6 | R07 | **In my correction:** a refused turn whose refund or state could not be stored left the agent `running` for good, deaf to its peers. | A delivery whose outcome cannot be recorded ends the launch; the next start gets the messages. |
| SL-7 | H04 | An allow whose waiting call was cancelled just after the decision stayed on record as `allowed`. Present at `f8ca474`. | Recorded as expired, like an allow that was fenced before it was handed over. |
| PI-01 | H02 | `~user/.codex` and a directory named through a symlinked home were not recognized, so a remembered allow could grant a request that names credential storage. Present at `f8ca474`. | Both spellings are generated. |
| PI-02 | R08 | `add_rule` accepted a scope that names nothing: a deny for room `'demo'` (a name where an id belongs) bound nothing while the human believed in it, and an allow for an agent id that did not exist yet was inherited by the next agent created. Present at `f8ca474`. | The scope must be an existing room or agent. |
| PI-03 | H02 | The hard deny matched by prefix: `~/.codex-notes` and `<home>-other` were refused as credential storage. **Now also at the room endpoint, through my R13 change.** | A longer name is another path; `.claude.json.backup` stays covered. The second half of this finding is not fixed: see limit 2 in §10. |
| PI-04 | R08 | **In my correction:** migration 003 read schema-1 rules for `WebFetch`, `WebSearch` and `NotebookEdit` as plain text, although schema 1 stored those as the JSON of the input, so a remembered deny stopped denying. | Both readings for every tool whose subject is a field; an allow is retired, not widened. |
| PI-05 | R13 | **In my correction:** the claim that the broker and the endpoint "cannot disagree" was false in the letter: the MCP layer drops unknown arguments and reads JSON text for a list before the endpoint judges, the broker judged the raw request. No unsafe direction was found. | `_room_call()` reads a room request as the tool receives it, and ARCHITECTURE §9 now says which side binds. |
@@MORE_ROWS@@
## 6. Independent analysis and verification

One implementation owner: every change to the code and the tests was made in the main session.
Agents were used read-only, on frozen copies of the tree, and what they reported was checked before
it was acted on.

**Analysis, on a frozen worktree at `f8ca474`.** Planned: five analysts, one per lens (transactions,
lifecycle, policy, storage boundary, delivery), each followed by a second agent whose only task was
to refute the first one's findings. **Only two analysts completed** (transactions and lifecycle):
the other three and all five refuters were cut off by a usage limit. The two that completed named
the same causes as §3, independently, and reported 16 additional findings with runnable probes
(T1 to T10, L1 to L8).

Because the refuters did not run, I verified those findings myself: I ran all 14 probe files against
the corrected tree. Every probe of a reported finding now passes, except where the probe encodes the
old behaviour. Those cases, all of them:

| Probe test | Why it still fails | Decision |
|---|---|---|
| `t2`, `t2b`, `t2c` (a confirmed stop whose final write failed) | The probe expects the launch to be released at once and the state repaired later. I keep the launch until its exit is recorded. | Kept: the reservation and the record cannot diverge. Stopping again completes it (limit 3 in §10). |
| `t6b` (a delivery mark that cannot be stored) | The resend is bounded now (one turn, where it was one per idle). The probe then waits for the same launch to be marked; the launch has been ended instead. | The next start receives the message once more: the documented at-least-once case. |
| `s09` (a session id that cannot be stored during start) | It expected `start_agent` to raise. Now the hub ends that launch itself, and `start_agent` raises "halted while starting". The probe had the event raise into the adapter. | Same outcome by another path. |
| `t3`, `t3b`, `s08`, `s01`, `c1`, `t8`, `factory` | The probe reads the old subject form, expects schema version 2, touches the connection after a close that now succeeds, or expects the raw exception a `HubError` now replaces. | Not defects. |
| `n1`, `n2`, `n3` (adapters that break the contract; the analyst did not report these) | Corrected anyway (row 24), since `close()` had to decide how long to wait. | Fixed. |

**Verification, on a frozen worktree of the corrected code.** @@VERIFICATION@@

## 7. Changes to existing tests

The first audit's files and the re-verification's block are byte-identical (§1). In my own files:

| File | Change | Why |
|---|---|---|
| `tests/test_hub.py` (baseline, still 18 tests) | One fixture: the usage key `nested` became `cache_creation`, and two labels that must be dropped were added (an unknown one and a token-shaped one). | R04. `nested` is not a counter name, so the vocabulary drops it. The assertion that nested counts are kept is unchanged. |
| `tests/remediation_m1.py` | The upgrade test expects the current schema version instead of the literal 2, and stored rule subjects in the current form. | Migration 003 exists; R08 changed the stored form. |
| `tests/remediation_m1.py` | The planted ambiguous allow is written in the current subject form. | Row 29: it had become vacuous. |
| `tests/util.py` | Teardown stops the server even when `close()` raises. | `close()` can now raise (R03). |
| `tests/remediation_mutations.py` | Cases XCMD and H07b have new fragments, because the lines they mutated no longer exist; they undo the same corrections. Five suites instead of three. The suite timeout is 60 seconds instead of 30. `MUTATION_JOBS` runs cases in parallel. @@NEWCASES@@ new cases. | The new suite takes about nine seconds, and a shorter timeout would report real failures as "hung". |
| `agent_room/fake.py` | `start()` takes `ask` beside `emit`. | SL-5: the adapter contract binds approvals to the launch. Adapters in the tests pass their arguments through, so none changed. |

No assertion was weakened. The other 52 first-round mutation fragments match unchanged.

## 8. Intentional contract changes

Each is written into `ARCHITECTURE.md`.

| Was | Is now | Why |
|---|---|---|
| A command's subject was its text, or JSON when it had options | Always JSON; only known labels and known `false` defaults are left out | R08, row 19 |
| `add_rule` stored the subject as typed | It takes the action as text or as the tool's input and stores the form requests are compared in; an allow for an unclassifiable tool is refused | R08, row 20 |
| Room tools were allowed at the endpoint | The call itself is judged by the broker's policy and a refusal is recorded | R13 |
| `close()` always closed | It raises and stays open while a stop is unconfirmed | R03 |
| A restart made every agent startable | An agent whose exit was not confirmed must be confirmed by the human first (`confirm_stopped`) | R03, L1 |
| A stop that raised was a failed stop | So is a stop that is cancelled, that does not return in time at shutdown, or whose result cannot be recorded | R03, L6, T2 |
| `emit` raised storage errors into the adapter | It never does; the hub ends a launch it cannot keep a record of | R02 |
| Usage: numeric values under any plain key | Under known counter names only | R04 |
| A raw event was searched everywhere for summaries | Only under known envelope keys, eight levels deep | R05 |
| Names and paths were stored as given | Refused if they read like a credential | Row 18 |
| A credit was returned when a send raised | A credit is spent only by a turn recorded as delivered | R07, T5 |
| The pause was a flag | A paused room has no credit; a returned credit ends the pause | R07 |
| One lock, on `hub.lock` | Also on the home directory | Row 23 |
| A request could carry several `Authorization` headers | Exactly one | Row 21 |
| Duplicate names raised `sqlite3.IntegrityError` | `HubError` | R12 |
| Adapter `start(mode, resume_id, token, base_url, emit)` | plus `ask`, bound to the launch | SL-5 |
| A rule could be scoped to any id | Only to a room or an agent that exists | PI-02 |
| A protected directory matched as a prefix of any longer name | A longer name is another path; `~user` and a symlinked home are recognized | PI-01, PI-03 |
| A delivery whose outcome could not be stored left the launch as it was | It ends the launch | SL-6 |
| Revoking an attach token was a write | It takes effect in memory first | SL-4 |

New human action: `confirm_stopped(agent_id)`. New column: `agents.exit_confirmed`. The adapter
contract (ARCHITECTURE §3) now says that `stop` must be safe to call twice and on an adapter that
never started, and that `emit` does not raise storage failures.

## 9. Mutation evidence

**The first audit's ten mutations**, with its unmodified runner: @@AUDITMUT_LINE@@

**One mutation per correction**, @@CASES@@ cases: the 54 of the first remediation and @@NEWCASES@@ new
ones, each run against all five suites. @@REMMUT_LINE@@

Two cases survived my first pass, and both pointed at a real gap in the tests, not in the code:
H01a (row 29) and H09b (row 30). Both are fixed and detected. Two of the new cases, R03g and R16b,
first hung a suite instead of failing it, because a fixture of mine never released an adapter that
ignores cancellation; the fixture now ends with its test, and both cases are detected by a failing
assertion.

How to read it, and its limits:

- It is one deliberately chosen mutation per correction, not a mutation score.
- Several corrections have two layers (a reason is a type name and is scrubbed; a write is checked
  and is in a transaction). Removing one layer is noticed only by a test that isolates it, which is
  what rows 29 and 30 were about. I did not add a case for layers I know to be redundant, such as
  the scrub inside `_record()`, whose callers scrub first.
- A suite that exceeds 60 seconds under a mutation is reported as `hung` and counted as noticing.
  The final run reports @@HUNG@@.
- The numbers are from a run of one case at a time. Under parallel load a timing-sensitive test can
  fail for no other reason.

## 10. Remaining limitations

1. **No native CLI was involved.** As before: event shapes, approval mappings, vendor sandboxes, the
   account inside Codex Desktop and macOS behaviour are for M2 and M5.
2. **The hard deny covers the whole home, and the design puts agent worktrees inside it.** As
   written (ARCHITECTURE §2 and §9), no agent could be allowed to touch or name a file in its own
   worktree by its absolute path, and since R13 that also holds for room messages. M1 has no
   worktrees, so I exempted nothing: an exemption for `worktrees/` that cannot be used to reach the
   hub's own database (`worktrees/../agent-room.db`) needs the worktree code to exist. It is
   recorded as an open point for M4 in ARCHITECTURE §9. (Verifier finding PI-03, second half.)
3. **Confirming a stop after a crash is the human's word.** The hub cannot check that a process is
   gone. A real adapter could (a recorded process id), which is M2 work. Until then every agent that
   was running, or `refused`, when the hub crashed or was upgraded needs one confirmation before it
   can start or its lock can move.
4. **A stop whose result cannot be recorded keeps its launch.** The agent shows as `stopping` and
   the human stops it again once storage works. Nothing retries by itself.
5. **A storage failure while recording an adapter event or the outcome of a delivery ends that
   launch.** That is the fail-closed choice, and it costs availability: a lock on the database held
   by another program for longer than SQLite's five-second wait would stop the agents that report
   during it. That wait also blocks the event loop, as before. A message whose delivery could not
   be recorded is sent once more to the next launch, which is the documented at-least-once case.
5a. **A revocation of an attach token that could not be stored holds for the running hub only.**
   The human is told with an exception and must repeat it; after a restart the stored token would
   work again.
5b. **An attached session cannot ask the broker.** Its room calls are judged at the endpoint; a
   permission request in its name is denied, because it has no verified launch.
6. **The quarantine path is tested only with an authorizer that refuses `ROLLBACK`.** I know no way
   to make a real rollback fail on demand.
7. **Denies that could not be recorded are recorded at the next permission request or decision**,
   not on a timer.
8. **The counter vocabulary and the envelope keys are allowlists.** A provider counter or nesting
   that is not on them is dropped until a fixture test adds it. That is the intended direction of
   failure, and it will cost some usage detail in M2.
9. **The protected-path check is literal.** `..`, variables and quoting are still left to the
   provider's sandbox.
10. **Redaction by shape is a known-pattern list**, unchanged in kind. Names, paths and usage
    labels no longer depend on it.
11. **Migration 003 changes data.** It renames a room, agent or profile whose name reads like a
    key, removes provider locks of profiles whose path it had to alter, deletes stored events and
    retires ambiguous allows. Nothing has been deployed, so nothing is lost, but it is not
    reversible.
12. **The directory lock (`flock` on a directory) is untested on macOS.**
13. **The server keeps denying during shutdown by polling every 50 ms.** Simple, and confined to
    shutdown.
14. **The independent analysis and verification are incomplete in the way §6 states.**
15. **The hub grew again**: `hub.py` from 890 to 1,221 lines, `sanitize.py` from 160 to 186,
    migration 003 is 74 lines. Most of the growth is the checked writes, the durable reservation and
    the comments that state each rule.

## 11. How to re-verify

From the repository root, each separately:

```sh
uv run --locked python -m unittest discover -s tests -t .
uv run --locked python -m unittest -v tests.audit_m1
uv run --locked python -m unittest -v tests.remediation_m1
uv run --locked python -m unittest -v tests.reverification_m1
uv run --locked python -m unittest -v tests.remediation2_m1
uv run --locked python -m tests.audit_mutations
uv run --locked python -m tests.remediation_mutations
git diff aefe4bd -- AUDIT_M1.md tests/audit_m1.py tests/audit_mutations.py
git diff a36a496 -- M1_REVERIFICATION.md
sed -n '/^```python$/,/^```$/p' M1_REVERIFICATION.md | sed '1d;$d' | cmp - tests/reverification_m1.py
```

The last three print nothing. The report's own command, which pipes its block to `python -`, gives
the same result as the fourth. The remediation mutation run takes about @@REMMUT_TIME@@; single
cases can be named, for example `... -m tests.remediation_mutations R01a R13b`.

## Appendix A · Exact output

@@APPENDIX@@
