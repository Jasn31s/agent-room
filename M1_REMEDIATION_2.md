# Agent Room · M1 remediation, round 2

**Disposition: corrected, awaiting independent re-verification. M1 is not accepted.** All 17 failing
checks of [M1_REVERIFICATION.md](M1_REVERIFICATION.md) were reproduced before any change and now pass,
with its six controls. They were not patched one by one: they come from five shared causes, and each
cause was replaced by one mechanism (§3). Looking for the other members of each class, with
independent analysts and verifiers and with mutation, found 75 more (72 failure paths in the code or
the migration, 3 tests that had gone blind). All but two are corrected too (§5); those two are
limits 2 and 5c in §10. The audit's own files are untouched. No M2 work was
started and nothing was merged into `main`.

| | |
|---|---|
| Re-verified revision | `f8ca474` on `claude/nifty-tesla-62iqin` |
| Re-verification | `a36a496` on `audit/m1-independent`: `M1_REVERIFICATION.md` |
| This remediation | code and tests: `81b08ce` on `claude/nifty-tesla-62iqin`, the revision every result below is from. The commit that adds this text changes this report only. The branch first merges `a36a496`, so the re-verification is in the tree, as the first audit's commit was |
| Date | 15 and 16 December 2026 |

## 1. Results

Run on Cloud Linux, CPython 3.13.18, SQLite 3.53.1, uv 0.11.32, with the locked dependencies. The
five suites were also run on CPython 3.12.3. The re-verification used CPython 3.12.14.

| Check | At `f8ca474` | This revision |
|---|---|---|
| Baseline, `unittest discover -s tests -t .` | 18/18 | 18/18, three runs |
| First audit, `tests.audit_m1` | 42/42 | 42/42, three runs |
| First remediation, `tests.remediation_m1` | 26/26 | 26/26, three runs |
| Re-verification's checks, `tests.reverification_m1` (new file, the report's block verbatim) | 23 run, **17 failed**, 6 controls passed, same 17 on three runs | 23/23, three runs (**23 run, 0 failed**) |
| Second remediation, `tests.remediation2_m1` (new) | did not exist | 66/66, three runs |
| The five suites with `-X dev -W error::ResourceWarning` | first three: clean | all five: clean (no warning, no error) |
| The five suites on CPython 3.12.3 | not run | all five pass (18, 42, 26, 23, 66 tests; SQLite 3.45.1) |
| Audit mutations, `tests.audit_mutations` | 10 of 10 detected by the baseline | 10 of 10 detected by the baseline |
| Remediation mutations, `tests.remediation_mutations` | 54 of 54 | 177 of 177 detected, 0 survived, 0 could not run |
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
| `Hub._write()` | An INSERT or UPDATE that a grant or a revocation depends on must change exactly the expected number of rows. One that silently changed nothing is a failed write. Every such statement goes through it, the budget's own writes included (D-1). |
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
lock until the human calls `confirm_stopped`. The delivery task is also the one place that decides
what a failed delivery means (`Hub._deliver`): a turn the CLI refused, by an exception or by a
cancellation of its own, goes back to the queue with its credit; a delivery whose outcome cannot be
recorded, at any step, ends the launch.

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
`Hub.db` is a property that refuses once the hub is closed. Two things the verification added to
this boundary: a row is referred to by its number and nothing else, because SQLite and the hub's
registries would otherwise read one reference as two different rows (ST-1); and the boundary is the
file, not what SQL shows of it, so freed content is overwritten and an upgraded database is rebuilt
(CF-1).

**Cause 5 · The budget had two sources of truth.** (R07) The pause flag and the credit count were
updated separately, so a refunded credit left the room paused.

Now a paused room has no credit left, in the hub (`Hub._refund()` ends the pause in the same
statement that returns the credit) and in the database (a trigger). And one rule covers every exit
of a delivery: a credit is spent only by a turn that is recorded as delivered. The guard has one
policy function, `Hub._release()`, for everything one agent can receive from another: pushed
messages, pulled messages and, since D-5, peers' reasoning. What starts a delivery without a human
is equally narrow: a new message, a returned credit, or an agent going idle when that is news (D-4).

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
`test_an_allow_is_not_handed_to_a_launch_that_was_fenced_meanwhile`,
`test_revoking_an_attach_token_does_not_depend_on_storage`,
`test_text_that_cannot_be_stored_is_redacted_not_raised`. R02a to R02g.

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
`test_what_an_earlier_hub_left_running_is_not_assumed_stopped`,
`test_a_stop_that_ends_in_cancellation_is_a_failed_stop`,
`test_close_is_bounded_when_a_send_ignores_its_cancellation`,
`test_only_an_agent_without_a_launch_can_be_confirmed_by_hand`. R03a to R03h.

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
(twelve hidden places, five recognized ones). R05a to R05f.

**R06 · A numeric `usage` raised. Corrected.** A scalar or a list where the usage mapping belongs
is ignored. Guarded by `test_r06_scalar_usage`;
`test_malformed_and_hostile_shapes_are_ignored_not_raised`. R06, R06b.

**R07 · A refunded credit left the room paused. Corrected.** Cause 5. The inboxes the pause turned
away are woken once, oldest agent first. A recipient that keeps refusing is not retried in a loop.
Guarded by `test_r07_refund_after_pause`;
`test_a_returned_credit_goes_to_what_the_pause_held_and_nothing_loops` (three refusing recipients
are each offered the turn exactly once and the fourth receives it),
`test_a_room_is_never_paused_while_it_has_credit`, `test_a_pull_is_all_or_nothing`, and for the
rest of the class (§5, D-1 to D-5) `test_a_budget_write_that_stored_nothing_is_a_failed_write`,
`test_going_idle_offers_a_refused_turn_again_only_when_it_is_news`,
`test_peer_reasoning_is_handed_over_under_the_pause_policy`. R07a to R07c, V01a to V04b.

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
`test_stored_rules_are_rewritten_exactly_or_retired`. XCMD, R08a to R08d.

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
rebound silently. `~name` for a user that does not exist is treated like a relative path (ST-8).
Guarded by `test_r11_upgrade_path`; `test_a_profile_path_is_absolute_and_never_silently_rebound`,
`test_a_directory_of_a_user_that_does_not_exist_has_no_one_meaning_either`. R11, U12 to U14.

**R12 · A closed hub surfaced SQLite's exception. Corrected.** Every operation that changes
something refuses while the hub is closing, and `Hub.db` refuses once it is closed.
Guarded by `test_r12_closed_api`; `test_a_closed_hub_refuses_every_operation_with_a_hub_error`,
which fails when a public method is added without being placed in it;
`test_bad_references_are_refusals_not_database_errors`,
`test_a_reference_is_a_whole_number_to_the_database_and_to_the_hub_alike` (ST-1). R12, V05a to V05g.

**R13 · Broker decisions and MCP delivery disagreed. Corrected.** Cause 3. A refused room call is
recorded as a denied request and the agent is told `denied: <reason>`. The check is synchronous;
no room tool blocks.
Guarded by `test_r13_room_policy`; `test_every_room_tool_call_is_judged_by_the_one_policy` (each
tool, a spawned and an attached caller, a hard deny in each text argument, a deny in each scope,
controls before and after), `test_the_broker_and_the_endpoint_give_the_same_answer`,
`test_a_request_carries_exactly_one_authorization_header`. R13a to R13f.

**R14 · A rejected first state write left a launch without a starter. Corrected.** Cause 1.
Guarded by `test_r14_start_write_failure`; `test_a_start_is_one_cleanup_scope` (a factory that
raises, a `start` that fails at call time, a `verified` that cannot be stored). R14a, R14b.

**R15 · A bearer marker in an old rule's tool column survived the upgrade. Corrected.** Migration
003 scrubs every column an earlier version wrote from caller or provider text, removes rules whose
tool is not a tool name, and deletes stored events again.
Guarded by `test_r15_upgrade_metadata`; `test_no_historical_column_keeps_a_credential` (schema 1
and schema 2, a marker in each such column),
`test_what_an_earlier_hub_stored_in_a_narrower_form_is_cleaned_or_retired` (ST-4 to ST-7, ST-9),
`test_what_an_upgrade_scrubs_or_deletes_is_gone_from_the_file_too` (CF-1),
`test_a_replacement_name_cannot_be_taken`, `test_a_migration_that_fails_changes_nothing`. R15, U01 to
U24 (migration 003, one statement each), V07a to V08c.

**R16 · A replacement launch waited for the old launch's send. Corrected.** Cause 2.
Guarded by `test_r16_restart_while_old_delivery_waits`;
`test_stopping_a_launch_ends_its_delivery_task`,
`test_a_delivery_task_cancelled_before_it_ran_frees_its_slot`,
`test_a_launch_that_dies_while_it_is_sent_a_turn_did_not_receive_it`,
`test_a_turn_whose_outcome_cannot_be_recorded_ends_its_launch`,
`test_a_send_that_ends_in_cancellation_is_a_refused_turn`,
`test_a_replaced_launch_is_not_answered_for_its_successor`. R16a to R16d.

**The partial findings T1 and X3, and the regression X4**, are R10, R11 and R06.

## 5. Beyond the report: 75 more findings

Found by the independent analysis of `f8ca474` (§6, ids T and L), by running each mechanism against
its own class (numbered rows), by mutation, and by two rounds of independent verification of the
corrected code (ids SL, PI and SB, then D, ST and CF). Rows T4 to 30 were present at `f8ca474`. The
verification rows say where a defect was in my own correction: 24 of the 40 were, and one more in
part. All are corrected
and tested, except where a row says otherwise (PI-03 in part, D-6).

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
| SB-1 | R04 | A key was judged secret by a narrow rule: `apiKeys`, `DBPassword`, `ACCESSTOKEN`, `auth.token` and `password2` were not, so their values were stored. Present at `f8ca474`. | A key is cut into words and judged by them, in any spelling. |
| SB-2 | R06 | The sanitizer did not descend into tuples, so a secret inside one was stored as it came. Present at `f8ca474`. | Tuples are cleaned like lists. |
| SB-3 | R05 | **In my correction:** a summary-shaped object inside a thought block was still harvested from an unclassified event. | Nothing inside a thought block or a raw-reasoning event is searched. |
| SB-4 | R15 | **In my correction:** a reasoning record was sanitized value by value and then scrubbed once more as text. A private-key BEGIN marker in one field and an END marker in another made the pattern cut across the fields, and the stored record was no longer JSON. | A structured value is never redacted as text. |
| SB-5 | H09 | Many unfinished `-----BEGIN PRIVATE KEY-----` lines cost time in proportion to the square of the text: one call could hold the event loop for minutes. Present at `f8ca474`. | The pattern is linear, and redacts a key that is cut off. |
| SB-6 | R06 | **In my correction:** the depth limit counted mappings, not lists, so a deeply nested list still raised `RecursionError`. | Lists count. |
| SB-7 | R04 | A usage count too large for SQLite or a JSON reader was stored, or raised. | Kept only below 2^63. |
| SB-8 | R04 | **In my correction:** a profile path was judged before it was normalized, so `/opt/Bearer abcd/!/../efgh1234` passed and was stored as a path that reads like a credential. | Judged in the form that is stored. |
| SB-9 | R15 | **In my correction:** the name migration 003 gave a renamed room, agent or profile could already be taken. | Replacement names contain an underscore, which no name given through the hub can. |
| SB-10 | R07 | **In my correction:** migration 003 un-paused a room that an earlier hub had left paused with credit. | It stays paused; the credit is dropped. |
| SB-11 | R15 | **In my correction:** a stored reasoning record that was not JSON any more made the upgrade's cleaning step fail. | Such a record is retired. |
| SB-12 | R08 | **In my correction:** migration 003 kept a schema-1 allow for a tool whose subject is its whole input, although schema 1 may have stored only one field of that input. | Those allows are retired; the human decides again. |
| D-1 | R02, R17 | **In my correction:** the budget's own writes did not go through `_write()`. A reset, a resume, a debit, a pause or a refund that changed no row was taken as done; a debit that stored nothing read as "no credit", and the inbox was turned away with nothing left to wake it. `resume_room` for a room that does not exist returned normally. | All five are checked writes. `_release()` reads the budget, then writes. |
| D-2 | R16 | **In my correction:** a storage failure in the first step of a delivery (the credit and `running`) was only logged: the message stayed queued for a live, idle launch, and nothing would offer it again. | `_deliver()` is the one place that ends a launch whose delivery cannot be recorded, at any step. |
| D-3 | R16 | An adapter `send()` that ended in a cancellation of its own killed the delivery task and its "look again" flag: a message that had arrived meanwhile waited for some later event. | `_failed()`: it is a refused turn, by the same test that makes a cancelled `stop()` a failed stop. |
| D-4 | R07 | A CLI that refuses a turn and reports `idle`, inside the request or just after it, was sent the same turn again without bound (the verifier's probe stopped it after 300 sends). With the last credit every round also wrote a "Paused" and a "Continuing" note into the room. Present at `f8ca474`. | Going idle offers the inbox again only when it is news: not while a turn is being offered, and not when the hub itself had put the agent back to idle. |
| D-5 | R07 | `share_reasoning` and `read_messages(include_reasoning=true)` were a channel between agents that the loop guard did not see: two agents exchanged 60 records in a paused room. Present at `f8ca474`. | Peers' reasoning is handed over under the pause policy: it costs a credit, and a paused room returns none. |
| D-6 | R07 | A credit reserved for a turn that is being sent when the process dies is not returned after the restart. | **Not corrected:** limit 5c in §10. |
| ST-1 | R03, R12 | A reference given as text was one row to SQLite and another to the hub's registries. `confirm_stopped("1")` released the account of a running agent (**in my correction**), `stop_agent("1")` reported a stop and stopped nothing, and a list surfaced `sqlite3.ProgrammingError`. | Every public operation refuses a reference that is not a whole number, and a name that is not text. |
| ST-2 | R15 | Where the hub scrubbed the `repr()` of a text (every log line of a failure, every refusal that quotes an argument) or JSON text (the upgrade), a key at the start of a line was not recognized: the `n` of `\n` hid the word boundary. | A shape may begin after an escape. |
| ST-3 | H09 | **In my correction:** I had made the private-key pattern linear and timed nothing else. The JWT alternative was quadratic too: 120,000 characters of `eyJ-` in a recipient name, a permission input or a text event held the event loop for seconds. | Linear, without redacting less or more; a test times every alternative on hostile text. |
| ST-4 | R15 | **In my correction:** migration 003 cleaned a request's `input_json` by key and the `subject` beside it only by shape, so a value under `DBPassword` stayed readable in the next column, and in the text reading of a remembered deny. | `clean_subject()`. |
| ST-5 | R15 | **In my correction:** a reasoning record that the old scrubber had cut down to one field was still valid JSON and survived the upgrade; `read_messages(include_reasoning=true)` then answered every peer of its author `internal error`. | A record without its fields is retired. |
| ST-6 | R15 | **In my correction:** migration 003 is the first code that deletes rules, and SQLite hands the highest id out again: a decision on record as `rule:2` came to point at another tool's rule, the next one remembered. | Decisions of removed rules are marked `rule:<id> (retired)`. |
| ST-7 | R08 | **In my correction:** migration 003 did not look at a rule's scope. A credential-shaped scope id stayed in the file, and an allow stored for an agent id that did not exist yet was inherited by the first agent created after the upgrade (also reported by the conformance verifier). | A rule scoped to nothing is removed. |
| ST-8 | R11 | **In my correction:** `~nobody/.codex`, for a user that does not exist, was resolved under the hub's home like a relative path, but its profile stayed the authorized account. `add_profile` took the same text for a directory under wherever the hub ran. | The lock is dropped; `add_profile` refuses it. |
| ST-9 | R15 | **In my correction:** `clean_json()` did not catch `RecursionError`, so one stored request nested about 10,000 levels deep made the migration fail on every start: the home could not be opened again. | Caught; the value becomes `null`, the subject `[REDACTED]`. |
| CF-1 | R15 | After the upgrade no SQL query showed a scrubbed or deleted value, but the database file still held it, in free pages and free space inside pages (48 copies of one marker in the verifier's fixture). The same was true of what migration 002 had deleted. | `secure_delete` on the hub's connection, `VACUUM` before an existing database is migrated, the write-ahead log folded in and emptied afterwards. |
| 31 | R15 | A key glued to an underscore (`mcp__srv__sk-ant-…`, `MY_AKIA…`) has no word boundary before it and was not recognized, at the write boundary and in the upgrade. Found by a fixture I wrote for a mutation case. | A shape may begin after anything but a letter or a digit. |
| 32 | R07 | **In my own new suite:** the fixture for D-4 named an attribute `report`, which the fake adapter already has, so its "idle inside the request" branch never ran. Found because mutation V03b survived. | Renamed; the test asserts that both reports arrived. |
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

Because the refuters did not run, I verified those findings myself: I ran all 13 probe files against
the corrected tree. Every probe of a reported finding now passes, except where the probe encodes the
old behaviour. Those cases, all of them:

| Probe test | Why it still fails | Decision |
|---|---|---|
| `t2`, `t2b`, `t2c` (a confirmed stop whose final write failed) | The probe expects the launch to be released at once and the state repaired later. I keep the launch until its exit is recorded. | Kept: the reservation and the record cannot diverge. Stopping again completes it (limit 3 in §10). |
| `t6b` (a delivery mark that cannot be stored) | The resend is bounded now (one turn, where it was one per idle). The probe then waits for the same launch to be marked; the launch has been ended instead. | The next start receives the message once more: the documented at-least-once case. |
| `s09` (a session id that cannot be stored during start) | It expected `start_agent` to raise. Now the hub ends that launch itself, and `start_agent` raises "halted while starting". The probe had the event raise into the adapter. | Same outcome by another path. |
| `t3`, `t3b`, `s08`, `s01`, `c1`, `t8`, `factory` | The probe reads the old subject form, expects schema version 2, touches the connection after a close that now succeeds, or expects the raw exception a `HubError` now replaces. | Not defects. |
| `n1`, `n2`, `n3` (adapters that break the contract; the analyst did not report these) | Corrected anyway (row 24), since `close()` had to decide how long to wait. | Fixed. |

**Verification, on frozen worktrees of the corrected code, in two rounds.** Each verifier was told
to break the corrections, not to confirm them, and to deliver runnable probes.

*Round 1, on `2554df3`.* Planned: five lenses. **Two completed** (storage and lifecycle: SL-1 to
SL-7; policy and identity: PI-01 to PI-05). The other three were cut off by a usage limit and then
by a restart of the container. The storage-boundary verifier had already written six probe files
and the delivery verifier one; I ran them myself and treated what failed as findings (SB-1 to SB-12,
together with what my own follow-up of each found).

*Round 2, on `234cf2d`*, for the three lenses that had been cut off: storage boundary, delivery and
budget, and conformance (does the code do what ARCHITECTURE.md and this report say). Two of the three completed and delivered written reports: delivery and budget (five findings; DB2-1 to DB2-5 in its own numbering) and storage boundary (eight; SB2-01 to SB2-08). The conformance verifier was cut off by the usage limit, for the third time in this work, after it had written four probe files and its comparison of the old suites under mutation (§9); it left no written conclusion. I ran
every probe file they wrote, 20 in all, against the tree as they appeared, and corrected what they
showed (D-1 to D-6, ST-1 to ST-9, CF-1). Their findings were therefore acted on from their probes;
where a verifier's own written conclusion is missing, that is stated here and not papered over.

After the corrections, 14 of the 20 round-2 probe files pass as written. The other six, all of them:

| Probe | Why it still fails | Decision |
|---|---|---|
| `probe_crash_mid_send` (2 of 5 tests) | D-6: the credit of a turn in flight at a crash is not returned. | Not corrected, limit 5c in §10. |
| `probe_paused_room_reasoning_channel` (1 of 2) | The probe drives the exchange D-5 closed and waits 60 seconds for it to finish. It no longer happens. | Fixed; the probe's own control fails. |
| `probe_reference_given_as_text` (1 of 4) | Its precondition asserts that `hub.agent("1")` is agent 1. That is now refused. | Fixed. |
| `probe_upgrade_deep_input_locks_home` (2 of 2) | It opens the home twice, expecting the first open to fail. The first now succeeds, so the second finds the home owned. | Fixed. |
| `probe_upgrade_rule_id_reuse` (1 of 3) | Its control expects the old text `rule:2` for a retired rule's decision. | Fixed; ST-6 changed that text on purpose. |
| `probe_old_tests_blind` (3 of 5) | Not a defect in the code: see §9, "old tests that no longer notice". | Documented. |

The conformance verifier also ran the two newest suites five times each for flakiness (all passed)
and all five under `-X dev` (clean), on `234cf2d`.

How the verifiers' own ids map to the rows of §5: DB2-1 is D-1, DB2-4 is D-2 and D-3, DB2-2 is D-4,
DB2-3 is D-5, DB2-5 is D-6; SB2-05 is ST-1, SB2-03 is ST-2, SB2-01 is ST-3, SB2-02 is ST-4 and ST-7,
SB2-04 is ST-5, SB2-07 is ST-6, SB2-06 is ST-8, SB2-08 is ST-9. CF-1 and the second report of ST-7
come from the conformance verifier's probes.

**What the two reports say held.** Delivery and budget: 530 random interleavings of delivery,
budget and pause of 70 to 120 steps with no violation; a refused `send_message` leaves nothing
behind; a restart while an old launch's send is still in flight delivers exactly once; several
recipients competing for the last credit; a steer that fails while its turn ends; a refund before
and after a human reset. Storage boundary: every other alternative of the shape pattern on its own
worst case at 300,000 characters; a database upgraded from schema 1 and from schema 2 has the same
schema as a fresh one; about 2,000 hostile but accepted rules, odd profile directories and names
upgrade without locking the home; 4,000 random provider events keep nothing outside the allowlist;
the public API of a closed and of a closing hub; every TEXT column of a fresh hub with a key placed
after a newline, a tab and a no-break space.

**Where I did not take a verifier's suggested correction**, and why:

| Suggestion | What I did instead |
|---|---|
| DB2-5: return every reserved credit at a hub start by resetting the budget there | Nothing (limit 5c). A reset at start would continue a paused room without the human's message or resume. |
| DB2-2: remember which message ids a launch last refused | The rule that an idle report must be news (D-4). It needs no memory of messages and covers a refusal in either order. |
| SB2-01: also cap what is handed to the scrubber on three routes | Every alternative is linear and timed by a test; the scrubber is now faster on ordinary text than at `f8ca474`. No cap was added. |
| SB2-03: scrub first, then quote, at ten call sites | One change in the pattern: a shape may begin after an escape. It also covers JSON text. |
| SB2-04: make the reader of reasoning records tolerant as well | Only the upgrade retires records without their fields; the reader stays strict, like the write boundary. |
| SB2-08: wrap every upgrade function so that any exception retires the value | The exceptions these functions can meet are caught by name. An unforeseen one still aborts the upgrade, which then changes nothing (limit 18). |

**What the verifiers saw and did not report as findings, and what they did not check.** Recorded
as limits 18 to 20 in §10. Neither re-ran my suites or the mutation runners; neither ran a native
CLI.

**No independent pass has seen the last corrections.** Round 2 examined `234cf2d`. What I changed
in answer to it (the three commits up to `81b08ce`: D-1 to D-5, ST-1 to ST-9, CF-1, row 31) was
checked by my own tests, by mutation and by the verifiers' probes, and by nobody else. Both earlier
rounds found defects in exactly that kind of change.

## 7. Changes to existing tests

The first audit's files and the re-verification's block are byte-identical (§1). In my own files:

| File | Change | Why |
|---|---|---|
| `tests/test_hub.py` (baseline, still 18 tests) | One fixture: the usage key `nested` became `cache_creation`, and two labels that must be dropped were added (an unknown one and a token-shaped one). | R04. `nested` is not a counter name, so the vocabulary drops it. The assertion that nested counts are kept is unchanged. |
| `tests/remediation_m1.py` | The upgrade test expects the current schema version instead of the literal 2, and stored rule subjects in the current form. | Migration 003 exists; R08 changed the stored form. |
| `tests/remediation_m1.py` | The planted ambiguous allow is written in the current subject form. | Row 29: it had become vacuous. |
| `tests/util.py` | Teardown stops the server even when `close()` raises. | `close()` can now raise (R03). |
| `tests/remediation_mutations.py` | Cases XCMD, H07b, H02e and H10c have new fragments, because the lines they mutated no longer exist in that form; they undo the same corrections. Five suites instead of three. The suite timeout is 60 seconds instead of 30. `MUTATION_JOBS` runs cases in parallel. A case can name a migration: the fragment is then replaced in what the hub reads from that file. 123 new cases. | The new suite takes about ten seconds, and a shorter timeout would report real failures as "hung". Migration 003 is a large part of this remediation and had no mutation evidence. |
| `agent_room/fake.py` | `start()` takes `ask` beside `emit`. | SL-5: the adapter contract binds approvals to the launch. Adapters in the tests pass their arguments through, so none changed. |

No assertion was weakened. The other 50 first-round mutation fragments match unchanged.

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
| Any report of `idle` offered the inbox again | Only one that is news: not during an offer, not after the hub itself set the agent idle | D-4 |
| `read_messages(include_reasoning=true)` was free and worked in a paused room | It costs a credit when it returns anything a peer wrote; a paused room returns `{}` | D-5 |
| A `send()` that raised was a refused turn | So is one that ends in a cancellation the hub did not ask for | D-3 |
| An id could be given as text | A reference is a whole number, a name is text; anything else is a `HubError` | ST-1 |
| `add_profile` took `~nobody/…` as a relative directory | Refused | ST-8 |
| `decided_by` was `human`, `rule:<id>` or `builtin` | An upgrade may also write `rule:<id> (retired)` | ST-6 |
| A secret shape began at a word boundary | After anything but a letter or a digit, or after an escape | ST-2, row 31 |
| Deleted rows stayed in the file's free space | `secure_delete`; an existing database is rebuilt before it is migrated | CF-1 |

New human action: `confirm_stopped(agent_id)`. New column: `agents.exit_confirmed`. The adapter
contract (ARCHITECTURE §3) now says that `stop` must be safe to call twice and on an adapter that
never started, and that `emit` does not raise storage failures.

## 9. Mutation evidence

**The first audit's ten mutations**, with its unmodified runner: all ten are detected by the 18 baseline tests (M1 13, M2 1, M3 2, M4 1, M5 1, M6 1, M7 2, P1 2, P2 1, P3 2 failing tests), and its three controls each fail exactly one test as they must.

**One mutation per correction**, 177 cases: the 54 of the first remediation and 123 new ones, each
run against all five suites. 24 of the new cases (U01 to U24) mutate migration 003 itself, one
statement at a time. 177 of 177 are detected, 0 survived, 0 could not be run.

**Cases that survived while I worked, and what each one showed.** None survives now.

| Case | What it showed | What I did |
|---|---|---|
| H01a | A test of mine had gone blind (row 29). | Fixture corrected. |
| H09b | No test noticed an exception's text in a failure reason once reasons were scrubbed (row 30). | Asserted exactly. |
| H09h | The test for SB-4 passed with the second scrub put back, because the scrubber no longer cut that record. | The test isolates the guard. |
| V03b | A fixture attribute shadowed the fake adapter's own, so one branch of the test for D-4 never ran (row 32). | Renamed; the test asserts both reports arrived. |
| U15 (first version) | A statement of migration 003 was redundant: deleting rules whose tool reads like a credential (such a tool names no action, so the rule is removed with the unreadable ones). Writing the cases showed a second one before it was run: deleting reasoning records that are not JSON, which the rule for records without their fields covers. | Both statements removed; U15 now mutates the statement that does the work. |

Two of the new cases, R03g and R16b, first hung a suite instead of failing it, because a fixture of
mine never released an adapter that ignores cancellation; the fixture now ends with its test. R03g
is now noticed by failing assertions only. R16b still hangs two suites (below).

**Old tests that no longer notice the mutation they were written for.** The conformance verifier
re-ran the 54 first-round cases against the three old suites and compared with the first
remediation's Appendix A. Every case is still detected, but in six places a suite that noticed at
`f8ca474` no longer does, because a second mechanism now gives the same guarantee and the old test
cannot tell the two apart:

| Case | Suite that no longer notices | Why | Still noticed by |
|---|---|---|---|
| H09b (exception text in a failure reason) | audit | `_set_state()` scrubs every reason it stores. | remediation2 |
| H09d (rule text not scrubbed) | baseline, remediation | That line now handles only a deny for an unclassifiable tool; other rules pass through `_rule_subject()`. | audit, remediation2 |
| H07a (a failed stop releases the launch) | audit | The reservation is a column now; dropping the launch from memory no longer releases the account. | remediation, remediation2 |
| M02 (no home lock) | audit | A second hub no longer resets an unconfirmed agent, so the audit's `lock_provider` check holds without the lock. | remediation, remediation2 |
| M04d (a turn sent to a fenced launch counts as delivered) | remediation | Fencing cancels the delivery task, so the old test's send never returns normally. | remediation2, with a send that ignores cancellation |

None of these tests was edited. They still test behaviour that holds; they are no longer the only
evidence for one line each.

How to read it, and its limits:

- It is one deliberately chosen mutation per correction, not a mutation score.
- Several corrections have two layers (a reason is a type name and is scrubbed; a write is checked
  and is in a transaction). Removing one layer is noticed only by a test that isolates it, which is
  what rows 29 and 30 were about. I did not add a case for layers I know to be redundant, such as
  the scrub inside `_record()`, whose callers scrub first.
- A suite that exceeds 60 seconds under a mutation is reported as `hung` and counted as noticing.
  In the final run that happened for two cases. R16b (a delivery slot that is never freed) hung
  the first-remediation suite and the new one, and failed three tests by assertion in each of the
  other three suites. **R07c is noticed only by hanging**: waking every inbox on a refund, not only
  the ones the pause turned away, makes a refusing recipient loop, and four suites then run past
  the limit; no assertion fails. A suite that never ends does not pass, but this is the weakest
  evidence in the table.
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
5c. **A credit reserved for a turn that is being sent when the process dies is not returned.**
   After the restart the room has one credit less; with the last credit it is paused and the human
   continues it (D-6). The reservation is not durable. That errs on the side of the loop guard.
5d. **A turn the CLI refused is not retried by a timer.** It is offered again at the next message
   for that agent, a resume, a returned credit, or when the agent reports that it went from busy to
   idle. A CLI that refuses once and then stays silent keeps its messages queued until one of those
   happens; the alternative was the unbounded loop of D-4.
5e. **Reading peers' reasoning costs turn credits now** (D-5). An agent that polls it uses up the
   budget and pauses the room, which is what the guard is for, but it also makes the default budget
   of 10 tighter than it was.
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
    key, removes provider locks of profiles whose path it had to alter, deletes stored events,
    retires ambiguous allows, rules scoped to nothing and reasoning records without their fields,
    and rewrites the decisions of removed rules. Nothing has been deployed, so nothing is lost, but
    it is not reversible. Opening an existing database for an upgrade rebuilds the file first
    (`VACUUM`), which needs free disk space of about the database's size and time in proportion to
    it. A backup or a snapshot taken before the upgrade still holds what the upgrade removed.
12. **The directory lock (`flock` on a directory) is untested on macOS.**
13. **The server keeps denying during shutdown by polling every 50 ms.** Simple, and confined to
    shutdown.
14. **The independent analysis and verification are incomplete in the way §6 states**: three of
    five analysts, all five refuters, three of five verifiers in round 1 and one of three in round 2
    were cut off, and the corrections after round 2 have had no independent pass at all. Every
    round of verification so far has found defects in my own corrections (24 of 40 rows in §5). I
    have no reason to believe the last round found the last one. The classes most likely to hold
    more are the upgrade of old data and the redaction by shape.
15. **The hub grew again**: `hub.py` from 890 to 1,348 lines, `sanitize.py` from 160 to 212,
    migration 003 is 98 lines. Most of the growth is the checked writes, the durable reservation and
    the comments that state each rule.
16. **The timing test for the scrubber compares two sizes of the same hostile text** (eight times
    the text must not cost more than sixteen times the time, plus a quarter of a second). It would
    notice a quadratic pattern; it would not notice a slow linear one.
17. **A whole number is the only reference the hub accepts** (ST-1). A caller that holds ids as
    text, such as a command line or a URL router in M3, converts them itself.
18. **An upgrade function that raises something unforeseen aborts the upgrade.** The migration then
    changes nothing and the home stays at its old schema, on every start, until the code is fixed.
    That is what ST-9 was; the exceptions I know of are caught.
19. **Seen by the storage-boundary verifier and left as they are.** A mapping key beneath a
    secret-named key is kept unless it has a known shape (redacting it would remove the labels of
    usage counts). `pwd`, `passphrase` and run-together forms such as `authorizationheader` are not
    on the key list. Refusal texts that the audited hub wrote into system messages are scrubbed by
    shape only on upgrade. A schema-1 deny for a command no longer covers the same command with an
    option: the human is asked again.
20. **Seen by the delivery verifier and not probed.** A pull whose response is lost on the way
    counts as delivered, because the hand-over is committed before the MCP response is written. A
    send that ignores cancellation and never returns keeps its credit reserved.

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
the same result as the fourth. The remediation mutation run takes about 76 minutes here; single
cases can be named, for example `... -m tests.remediation_mutations R01a R13b`.

## Appendix A · Exact output

Commit `81b08ce` is the code and the tests that were run; the commits after it change this report only.

```text
### environment
Wed Dec 16 05:07:12 UTC 2026
uv 0.11.32 (x86_64-unknown-linux-gnu)
python 3.13.18 sqlite 3.53.1
81b08ce7e85580021c91e9a80d97f3a6c668d73c
uncommitted files: 0
### unittest discover -s tests -t . (run 1)
Ran 18 tests in 3.719s
OK
### unittest discover -s tests -t . (run 2)
Ran 18 tests in 3.639s
OK
### unittest discover -s tests -t . (run 3)
Ran 18 tests in 3.974s
OK
### unittest tests.audit_m1 (run 1)
Ran 42 tests in 2.255s
OK
### unittest tests.audit_m1 (run 2)
Ran 42 tests in 2.230s
OK
### unittest tests.audit_m1 (run 3)
Ran 42 tests in 2.195s
OK
### unittest tests.remediation_m1 (run 1)
Ran 26 tests in 2.121s
OK
### unittest tests.remediation_m1 (run 2)
Ran 26 tests in 2.147s
OK
### unittest tests.remediation_m1 (run 3)
Ran 26 tests in 2.162s
OK
### unittest tests.reverification_m1 (run 1)
Ran 23 tests in 0.856s
OK
### unittest tests.reverification_m1 (run 2)
Ran 23 tests in 0.864s
OK
### unittest tests.reverification_m1 (run 3)
Ran 23 tests in 0.868s
OK
### unittest tests.remediation2_m1 (run 1)
Ran 66 tests in 10.091s
OK
### unittest tests.remediation2_m1 (run 2)
Ran 66 tests in 10.308s
OK
### unittest tests.remediation2_m1 (run 3)
Ran 66 tests in 10.298s
OK
### -X dev -W error::ResourceWarning unittest discover -s tests -t .
      1 OK
      1 Ran 18 tests in 3.849s
### -X dev -W error::ResourceWarning unittest tests.audit_m1
      1 OK
      1 Ran 42 tests in 2.333s
### -X dev -W error::ResourceWarning unittest tests.remediation_m1
      1 OK
      1 Ran 26 tests in 2.187s
### -X dev -W error::ResourceWarning unittest tests.reverification_m1
      1 OK
      1 Ran 23 tests in 0.883s
### -X dev -W error::ResourceWarning unittest tests.remediation2_m1
      1 OK
      1 Ran 66 tests in 10.717s
### python 3.12
python 3.12.3 sqlite 3.45.1
### 3.12 unittest discover -s tests -t .
Ran 18 tests in 4.042s
OK
### 3.12 unittest tests.audit_m1
Ran 42 tests in 2.348s
OK
### 3.12 unittest tests.remediation_m1
Ran 26 tests in 2.323s
OK
### 3.12 unittest tests.reverification_m1
Ran 23 tests in 0.844s
OK
### 3.12 unittest tests.remediation2_m1
Ran 66 tests in 10.834s
OK
### audit files unchanged
0
0
5ce32b1fd70fa7fae66a5771ef0ce6073c2592dd98178a0464680ed74bf8c905  -
5ce32b1fd70fa7fae66a5771ef0ce6073c2592dd98178a0464680ed74bf8c905  tests/reverification_m1.py
### tests.audit_mutations
M1 hub.py:259 18 ran 13 failed
M2 hub.py:1173 18 ran 1 failed
M3 hub.py:397 18 ran 2 failed
M4 hub.py:948 18 ran 1 failed
M5 hub.py:429 18 ran 1 failed
M6 sanitize.py:116 18 ran 1 failed
M7 hub.py:604 18 ran 2 failed
P1 server.py:112 18 ran 2 failed
control P1 http_identity 1 failed
P2 hub.py:53 18 ran 1 failed
control P2 reasoning_and_redaction 1 failed
P3 hub.py:916 18 ran 2 failed
control P3 reopen_real_http 1 failed
### tests.remediation_mutations
Wed Dec 16 05:10:11 UTC 2026
H01a  hub.py:1178     detected  original 0/18  audit 0/42  remediation 1/26  reverification 0/23  remediation2 0/66
H01b  hub.py:1280     detected  original 0/18  audit 0/42  remediation 1/26  reverification 1/23  remediation2 1/66
H02a  hub.py:1167     detected  original 2/18  audit 2/42  remediation 1/26  reverification 1/23  remediation2 4/66
H02b  hub.py:129      detected  original 0/18  audit 0/42  remediation 1/26  reverification 0/23  remediation2 0/66
H02c  hub.py:1174     detected  original 0/18  audit 1/42  remediation 0/26  reverification 1/23  remediation2 3/66
H02d  hub.py:405      detected  original 0/18  audit 0/42  remediation 1/26  reverification 0/23  remediation2 0/66
H02e  hub.py:584      detected  original 0/18  audit 0/42  remediation 1/26  reverification 0/23  remediation2 1/66
H03a  hub.py:1165     detected  original 0/18  audit 1/42  remediation 0/26  reverification 0/23  remediation2 0/66
H03b  hub.py:160      detected  original 0/18  audit 0/42  remediation 1/26  reverification 0/23  remediation2 1/66
H03c  hub.py:213      detected  original 0/18  audit 1/42  remediation 1/26  reverification 0/23  remediation2 4/66
H03d  hub.py:1263     detected  original 0/18  audit 1/42  remediation 0/26  reverification 0/23  remediation2 0/66
H03e  server.py:77    detected  original 0/18  audit 0/42  remediation 1/26  reverification 0/23  remediation2 0/66
H04a  hub.py:1269     detected  original 0/18  audit 1/42  remediation 0/26  reverification 0/23  remediation2 0/66
H04b  hub.py:1277     detected  original 0/18  audit 0/42  remediation 1/26  reverification 1/23  remediation2 1/66
H04c  hub.py:1228     detected  original 1/18  audit 1/42  remediation 0/26  reverification 0/23  remediation2 0/66
H05a  hub.py:572      detected  original 0/18  audit 1/42  remediation 0/26  reverification 0/23  remediation2 0/66
H05b  server.py:30    detected  original 0/18  audit 1/42  remediation 0/26  reverification 0/23  remediation2 0/66
H05c  hub.py:844      detected  original 0/18  audit 0/42  remediation 1/26  reverification 0/23  remediation2 0/66
H05d  hub.py:1200     detected  original 0/18  audit 0/42  remediation 1/26  reverification 0/23  remediation2 2/66
XCMD  hub.py:173      detected  original 0/18  audit 0/42  remediation 1/26  reverification 0/23  remediation2 5/66
H09a  hub.py:1272     detected  original 1/18  audit 1/42  remediation 0/26  reverification 0/23  remediation2 1/66
H09b  hub.py:742      detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
H09c  hub.py:124      detected  original 2/18  audit 1/42  remediation 0/26  reverification 0/23  remediation2 0/66
H09d  hub.py:1308     detected  original 0/18  audit 1/42  remediation 0/26  reverification 0/23  remediation2 2/66
H09e  hub.py:86       detected  original 0/18  audit 0/42  remediation 1/26  reverification 0/23  remediation2 2/66
H09f  hub.py:866      detected  original 1/18  audit 1/42  remediation 0/26  reverification 0/23  remediation2 2/66
H10a  hub.py:828      detected  original 0/18  audit 1/42  remediation 0/26  reverification 0/23  remediation2 0/66
H10b  sanitize.py:121 detected  original 1/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 3/66
H10c  sanitize.py:37  detected  original 1/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 5/66
H10d  sanitize.py:120 detected  original 1/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 0/66
H10e  sanitize.py:112 detected  original 1/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 0/66
H10f  sanitize.py:60  detected  original 1/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 0/66
H06a  hub.py:733      detected  original 0/18  audit 1/42  remediation 0/26  reverification 0/23  remediation2 1/66
H06b  hub.py:724      detected  original 0/18  audit 0/42  remediation 1/26  reverification 0/23  remediation2 1/66
H07a  hub.py:797      detected  original 0/18  audit 0/42  remediation 1/26  reverification 0/23  remediation2 4/66
H07b  hub.py:603      detected  original 1/18  audit 3/42  remediation 2/26  reverification 1/23  remediation2 5/66
H08a  hub.py:769      detected  original 2/18  audit 5/42  remediation 2/26  reverification 4/23  remediation2 3/66
H08b  hub.py:770      detected  original 0/18  audit 1/42  remediation 1/26  reverification 2/23  remediation2 1/66
M01a  hub.py:1333     detected  original 11/18  audit 30/42  remediation 15/26  reverification 13/23  remediation2 38/66
M01b  server.py:128   detected  original 0/18  audit 0/42  remediation 2/26  reverification 0/23  remediation2 1/66
M02   hub.py:313      detected  original 0/18  audit 0/42  remediation 1/26  reverification 0/23  remediation2 4/66
T1    hub.py:253      detected  original 0/18  audit 0/42  remediation 1/26  reverification 1/23  remediation2 1/66
T2    hub.py:826      detected  original 0/18  audit 0/42  remediation 1/26  reverification 1/23  remediation2 0/66
M03   hub.py:902      detected  original 0/18  audit 0/42  remediation 1/26  reverification 0/23  remediation2 2/66
M04a  hub.py:910      detected  original 8/18  audit 13/42  remediation 6/26  reverification 4/23  remediation2 16/66
M04b  hub.py:1054     detected  original 0/18  audit 1/42  remediation 1/26  reverification 1/23  remediation2 6/66
M04c  hub.py:1054     detected  original 0/18  audit 0/42  remediation 1/26  reverification 0/23  remediation2 0/66
M04d  hub.py:1043     detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
M05a  hub.py:1096     detected  original 0/18  audit 1/42  remediation 1/26  reverification 1/23  remediation2 4/66
M05b  hub.py:909      detected  original 0/18  audit 1/42  remediation 0/26  reverification 0/23  remediation2 0/66
M06   hub.py:295      detected  original 0/18  audit 1/42  remediation 1/26  reverification 0/23  remediation2 0/66
L01   hub.py:892      detected  original 0/18  audit 1/42  remediation 0/26  reverification 0/23  remediation2 0/66
L02   hub.py:274      detected  original 0/18  audit 1/42  remediation 1/26  reverification 0/23  remediation2 0/66
L03   hub.py:638      detected  original 0/18  audit 0/42  remediation 1/26  reverification 0/23  remediation2 0/66
R01a  hub.py:456      detected  original 0/18  audit 0/42  remediation 0/26  reverification 1/23  remediation2 2/66
R01b  hub.py:463      detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
R01c  hub.py:661      detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 2/66
R01d  hub.py:837      detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
R01e  hub.py:1027     detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
R01f  hub.py:1083     detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 2/66
R17a  hub.py:1208     detected  original 0/18  audit 0/42  remediation 0/26  reverification 1/23  remediation2 1/66
R17b  hub.py:491      detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 2/66
R02a  hub.py:501      detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 3/66
R02b  hub.py:1194     detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
R02c  hub.py:856      detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
R02d  hub.py:1215     detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
R02e  hub.py:1230     detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 2/66
R02f  hub.py:550      detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 2/66
R02g  sanitize.py:52  detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
R14a  hub.py:714      detected  original 0/18  audit 0/42  remediation 0/26  reverification 1/23  remediation2 0/66
R14b  hub.py:721      detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
R03a  hub.py:1338     detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 2/66
R03b  hub.py:617      detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 3/66
R03c  hub.py:698      detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 3/66
R03d  hub.py:715      detected  original 1/18  audit 3/42  remediation 2/26  reverification 1/23  remediation2 6/66
R03e  hub.py:116      detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 3/66
R03f  hub.py:310      detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
R03g  hub.py:792      detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 2/66
R03h  hub.py:1337     detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 2/66
R16a  hub.py:788      detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
R16b  hub.py:1011     detected  original 3/18  audit 3/42  remediation hung  reverification 3/23  remediation2 hung
R16c  hub.py:1009     detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 3/66
R16d  hub.py:1197     detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
M01c  server.py:125   detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
R08a  hub.py:174      detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
R08b  hub.py:173      detected  original 0/18  audit 0/42  remediation 1/26  reverification 1/23  remediation2 8/66
R09   hub.py:158      detected  original 0/18  audit 0/42  remediation 0/26  reverification 1/23  remediation2 3/66
R10a  hub.py:251      detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
R10b  hub.py:252      detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
R13a  hub.py:894      detected  original 0/18  audit 0/42  remediation 0/26  reverification 1/23  remediation2 2/66
R13b  hub.py:1071     detected  original 0/18  audit 0/42  remediation 0/26  reverification 1/23  remediation2 2/66
R13c  hub.py:1082     detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 2/66
R13d  hub.py:209      detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 4/66
R13f  hub.py:1304     detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
R13e  server.py:106   detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
H02f  hub.py:78       detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
H02g  hub.py:1147     detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
H02h  hub.py:1144     detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
H02i  hub.py:1156     detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
R04a  sanitize.py:144 detected  original 1/18  audit 0/42  remediation 0/26  reverification 1/23  remediation2 3/66
R04b  hub.py:813      detected  original 0/18  audit 0/42  remediation 0/26  reverification 1/23  remediation2 3/66
R04c  hub.py:1245     detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
R04d  hub.py:139      detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 5/66
R05a  sanitize.py:180 detected  original 0/18  audit 0/42  remediation 0/26  reverification 1/23  remediation2 1/66
R05b  sanitize.py:165 detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
R05c  sanitize.py:157 detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
R05d  sanitize.py:92  detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
R06   sanitize.py:178 detected  original 0/18  audit 0/42  remediation 0/26  reverification 1/23  remediation2 1/66
R05e  sanitize.py:167 detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
R05f  sanitize.py:161 detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
R06b  sanitize.py:146 detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
H10g  sanitize.py:21  detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
H10h  sanitize.py:102 detected  original 1/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
H10i  sanitize.py:124 detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
H09g  sanitize.py:51  detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 2/66
H09h  hub.py:867      detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
H09i  hub.py:586      detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 2/66
R08d  hub.py:357      detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 3/66
R11   hub.py:363      detected  original 0/18  audit 0/42  remediation 0/26  reverification 1/23  remediation2 2/66
R12   hub.py:443      detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
R15   hub.py:365      detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 4/66
R08c  hub.py:358      detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 3/66
R07a  hub.py:965      detected  original 0/18  audit 0/42  remediation 0/26  reverification 1/23  remediation2 2/66
R07b  hub.py:969      detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
R07c  hub.py:969      detected  original 0/18  audit hung  remediation hung  reverification hung  remediation2 hung
V01a  hub.py:905      detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
V01b  hub.py:927      detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
V01c  hub.py:948      detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
V01d  hub.py:965      detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
V01e  hub.py:951      detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
V02a  hub.py:1008     detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 3/66
V02b  hub.py:1045     detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
V03a  hub.py:860      detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
V03b  hub.py:860      detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
V04a  hub.py:1107     detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
V04b  hub.py:1095     detected  original 2/18  audit 2/42  remediation 1/26  reverification 0/23  remediation2 4/66
V05a  hub.py:526      detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
V05b  hub.py:752      detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
V05c  hub.py:534      detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
V05d  hub.py:1266     detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
V05e  hub.py:599      detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
V05f  hub.py:651      detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
V05g  hub.py:582      detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
V06a  sanitize.py:27  detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
V06d  sanitize.py:27  detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 3/66
V06b  sanitize.py:48  detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
V06c  sanitize.py:81  detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
V07a  hub.py:366      detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 2/66
V07b  hub.py:326      detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 2/66
V07c  hub.py:336      detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 2/66
V08a  hub.py:377      detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
V08b  hub.py:383      detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
V08c  hub.py:387      detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
U01   003_reverifica:10 detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
U02   003_reverifica:14 detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 2/66
U03   003_reverifica:17 detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 2/66
U04   003_reverifica:18 detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 2/66
U05   003_reverifica:19 detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 3/66
U06   003_reverifica:20 detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 2/66
U07   003_reverifica:23 detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 4/66
U08   003_reverifica:29 detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 2/66
U09   003_reverifica:29 detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 4/66
U10   003_reverifica:30 detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 2/66
U11   003_reverifica:35 detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 3/66
U12   003_reverifica:37 detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 2/66
U13   003_reverifica:47 detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
U14   003_reverifica:48 detected  original 0/18  audit 0/42  remediation 0/26  reverification 1/23  remediation2 2/66
U15   003_reverifica:67 detected  original 0/18  audit 0/42  remediation 0/26  reverification 1/23  remediation2 2/66
U16   003_reverifica:53 detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 2/66
U17   003_reverifica:55 detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 2/66
U18   003_reverifica:57 detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 2/66
U19   003_reverifica:69 detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 3/66
U20   003_reverifica:82 detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 3/66
U21   003_reverifica:73 detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 2/66
U22   003_reverifica:77 detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 2/66
U23   003_reverifica:86 detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 1/66
U24   003_reverifica:94 detected  original 0/18  audit 0/42  remediation 0/26  reverification 0/23  remediation2 2/66
177 cases: 177 detected, 0 survived, 0 could not run
Wed Dec 16 06:25:51 UTC 2026
### done
```
