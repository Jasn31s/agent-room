# Agent Room · M1 remediation

**Disposition: corrected, awaiting independent re-verification. M1 is not accepted.** Every finding
in [AUDIT_M1.md](AUDIT_M1.md) was reproduced before any change and then corrected, and both
theoretical risks turned out to be real and are fixed too. The audit's own files are untouched
and its 42 invariants pass. No M2 work was started and nothing was merged into `main`.

| | |
|---|---|
| Audited revision | `c04296e` on `claude/nifty-tesla-62iqin` |
| Audit | `aefe4bd` on `audit/m1-independent`: `AUDIT_M1.md`, `tests/audit_m1.py`, `tests/audit_mutations.py` |
| This remediation | the commit that adds this file, on `claude/nifty-tesla-62iqin`, built directly on `aefe4bd` |
| Date | 15 December 2026 |

## 1. Results

Run on Cloud Linux, CPython 3.13.18, SQLite 3.53.1, uv 0.11.32, with the locked dependencies
(mcp 2.3.0, httpx2 2.18.1, Starlette 1.10.0, uvicorn 0.57.0). The three suites were also run on
CPython 3.12.3 with SQLite 3.45.1. The audit used CPython 3.12.14.

| Check | Before (audited code) | After (this revision) |
|---|---|---|
| Baseline suite, `unittest discover -s tests -t .` | 18/18 | 18/18 on three runs |
| Independent suite, `tests.audit_m1` | 8 passed, 34 failed, same 34 on three runs | **42 passed, 0 failed**, on three runs |
| Remediation suite, `tests.remediation_m1` (new) | did not exist | 26/26 on three runs |
| Audit mutations, `tests.audit_mutations` | 7 of 10 detected by the baseline; P1, P2, P3 missed | **10 of 10** detected by the baseline; P1, P2 and P3 now fail 2, 1 and 2 baseline tests |
| Remediation mutations, `tests.remediation_mutations` (new) | did not exist | **54 of 54** cases detected; none survived |
| The three suites on CPython 3.12.3 | not run | 18/18, 42/42, 26/26 |
| The three suites with `-X dev -W error::ResourceWarning` | not run | 18/18, 42/42, 26/26, no warnings |

Exact output is in [Appendix A](#appendix-a--exact-output).

## 2. The audit was reproduced first

Before changing anything I ran the audit's three commands on the audited code, with the audit's
files in place.

- **Baseline:** 18 of 18, as reported.
- **Independent suite:** 8 passed and 34 failed on each of three runs, with the identical set of
  34 each time. All 34 were assertion failures, none an error in the test itself. I read the
  failing assertion of each one against the audit's description: every one fails for the stated
  reason. For example, `test_stop_during_start` ended with `('running', True, 1)`, which is the
  audit's "old adapter registered, reached running and received one queued turn".
- **Mutations:** M1 to M7 detected by the baseline (13, 1, 1, 1, 1, 1 and 2 tests), P1 to P3
  missed, and each of P1 to P3 caught by its independent control. This matches the audit's table
  exactly.
- **The two theoretical risks** were not demonstrated by the audit, so I tested them with a short
  script against the audited code. Both occur (§5).

I could not reproduce one thing, and the audit is right about it: the seven mutations I reported
after M1 left no script and no log. That claim was unverifiable. It is replaced by a committed
runner (§9).

## 3. Finding by finding

Each entry gives what changed and what now guards it. In the "Guarded by" line the first tests
named are the audit's own, from `tests/audit_m1.py`; "B:" marks tests in the baseline suite and
"R:" tests in `tests/remediation_m1.py`; the labels at the end are cases in
`tests/remediation_mutations.py`. Code references are functions in `agent_room/`, since line
numbers have moved. "Corrected" means the audit's tests for the finding pass; whether the finding
is closed is the auditor's call.

### High severity

**H01 · Redaction merges distinct remembered approvals. Corrected.**
- The sanitizer now leaves `[REDACTED]` wherever it removes or alters anything, so a subject that
  redaction has changed is recognizable from the stored text alone.
- No stored allow applies to such a subject (`Hub._decide_by_rule`).
- A decision on such a request can allow it once but does not create an allow rule; `decide()`
  returns the rule id, or `None` when nothing was remembered.
- `add_rule()` refuses an allow whose tool or subject changes under redaction or already contains
  the marker.
- Migration 002 deletes existing allows whose subject contains the marker.
- Denies are still remembered. A remembered deny covers everything that redacts to the same text.
- Nothing original is stored: the check needs only the redacted subject.
- Guarded by `test_distinct_subjects_stay_distinct`; R: `test_redacted_subjects_are_never_remembered_as_allows`. H01a, H01b.

**H02 · Built-in allows ran before denies; Unicode paths escaped comparison. Corrected.**
- Order is now: hard denies, remembered denies, built-in allows, remembered allows, the human.
- The protected-storage check walks every string in the request, keys included, instead of its
  JSON text, so escaping no longer changes what is compared.
- Both sides are normalized (Unicode NFC, case-folded) and each protected directory is matched in
  its absolute, `~`, `$HOME`, `${HOME}` and symlink-resolved forms.
- Room messages are **not** exempt: a room tool call that names protected storage is refused.
  This is the stricter of the two options the audit offered and is what its test asserts.
- Guarded by `test_builtin_deny_precedence`, `test_literal_profile_path`; R: `test_protected_paths_in_any_spelling`, `test_home_and_profile_paths_are_absolute`. H02a to H02e.

**H03 · The broker could grant unverified actions or decisions. Corrected.**
- Requests are classified before anything else (`_action`, the `ACTIONS` table): `command`,
  `file_change`, `file_read`, `network`, `mcp_tool`. A tool that is not listed, a name that is not
  an identifier, a non-object input, or a missing or non-text identifying field is denied at once
  and recorded. It is never queued for the human.
- A file change by a `read-only` agent is denied before any rule is consulted.
- `decide()` accepts only `True` or `False`. The gate turns only an explicit `True` into an allow.
- A request from an agent without a verified launch is denied.
- The table lists Claude Code's tools as named in its published types for the pinned version, and
  Codex's two approval kinds. Tools outside it are denied until added with a test.
- Guarded by `test_malformed_subject_denied`, `test_read_only_change_request`, `test_decision_type_validation`; R: `test_unclassified_tools_are_denied_not_queued`, `test_gate_allows_only_an_explicit_true`, `test_a_request_needs_a_verified_launch`. H03a to H03e, H05d.

**H04 · Cancellation and write failures left durable allows or stranded requests. Corrected.**
- `decide()` checks that the waiting call is still waiting. If it was cancelled, the request is
  expired and the decision refused.
- The status change (conditional on the row still being pending) and any remembered rule are one
  transaction. The waiter is answered only after the commit.
- If the write fails, the transaction rolls back, the waiter is denied, and the row is moved out
  of `pending` as soon as storage allows.
- A broker error records the request as denied. No path leaves a row pending.
- Guarded by `test_broker_error_record`, `test_failed_record_leaves_no_rule_or_orphan`, `test_cancel_racing_decision`; R: `test_decision_and_rule_are_stored_together`. H04a, H04b, H04c.

**H05 · An unverified launch could already use room tools. Corrected.**
- Connecting and acting are now separate. A launch's token admits the MCP connection and tool
  discovery while it starts (`BearerAuth`, `Hub.agent_for_token`).
- Running any tool is authorized per call by `Hub.caller()`: the launch must be verified, not
  fenced, and still bound to the locked account. The gate uses the same check.
- Events from an unverified launch have no effect on the room; only its session id, a violation
  or an exit is acted on.
- The attached, messaging-only path is separate: no launch, a current unrevoked token.
- Guarded by `test_refused_launch_had_no_room_effect`; R: `test_an_unverified_launch_has_no_effect_on_the_room`, `test_a_request_needs_a_verified_launch`. H05a to H05d.

**H06 · Stop and cancellation lost ownership of a starting adapter. Corrected.**
- Each start is a `Launch`, registered before the first await. `adapter.start()` runs in a task
  the hub owns.
- Stopping fences the launch, cancels and joins that task, then calls `adapter.stop()`.
- If the caller of `start_agent` is cancelled, the hub cleans up first and then lets the
  cancellation propagate.
- When startup returns, the hub rechecks that the launch is still current, not fenced, and still
  on the locked account before it registers anything.
- Guarded by `test_cancel_during_start`, `test_stop_during_start`; R: `test_a_launch_that_violates_while_starting_never_goes_live`. H06a, H06b.

**H07 · The provider lock became movable before termination was confirmed. Corrected.**
- A launch reserves its account until `adapter.stop()` has returned. `lock_provider()` refuses
  while any launch of that provider exists.
- The agent shows as `stopping` in between.
- A stop that raises keeps the launch, its handle and the reservation, stays visible as `stopping`
  with the reason, and makes `stop_agent()` raise. Stopping again retries. Starting is refused
  until a stop succeeds.
- Guarded by `test_stop_retains_provider_reservation`, `test_failed_stop_retains_provider_reservation`; R: `test_a_failed_stop_keeps_the_account_reserved_until_a_retry_succeeds`. H07a, H07b.

**H08 · A violation did not immediately prevent further delivery. Corrected.**
- A violation is honoured at any time, startup included.
- Fencing is synchronous (`Hub._end`): before `emit()` returns, the token is gone, the adapter is
  unregistered, pending approvals are denied and the agent shows as `refused`. Only stopping the
  process is deferred.
- Exit events take the same path. Events from a fenced or replaced launch are ignored.
- Guarded by `test_violation_during_start`, `test_violation_fences_delivery_immediately`; B: `test_violation_at_runtime_stops_the_agent`; R: `test_stopping_an_agent_denies_what_it_was_waiting_for`. H08a, H08b.

**H09 · Credentials reached persistence, error text and peer messages. Corrected.**
- Every token the hub issues now starts with `aroom_` and is redacted by shape on every path. The
  hub keeps no plaintext at all: the `live_secrets` set is gone.
- A failed start stores the error type, never the exception's message. A refused report names the
  expected fields that differ, never what the CLI sent.
- `HubError` scrubs its own text, so no refusal can carry a credential to a caller or a log.
- Human notes are scrubbed before they are stored and before they are returned to the agent.
  Rule text is stored scrubbed.
- Log lines about adapter failures are scrubbed one-liners, not raw tracebacks.
- Attached agents: `issue_attach_token()` replaces a token and `revoke_attach_token()` cuts a
  session off.
- Migration 002 revokes attach tokens issued in the old format and clears stored failure reasons
  and human notes.
- One deviation from the audit's suggestion: for existing attach tokens it proposed comparing
  hashes of candidate strings. I revoke them on upgrade instead. It is simpler, it leaves no
  old-format credential valid, and nothing has been deployed that would be disrupted.
- Guarded by `test_state_reason_and_exception_redacted`, `test_refusal_does_not_retain_secret`, `test_permission_metadata_scrubbed`, `test_attached_secret_in_text`; B: `test_nothing_secret_or_raw_reaches_the_database`; R: `test_refusals_reach_the_agent_scrubbed_and_crashes_do_not`, `test_attach_token_can_be_revoked_and_reissued`, `test_upgrade_from_the_audited_schema`. H09a to H09f.

**H10 · Raw event retention defaulted to keeping unfamiliar fields. Corrected.**
- Events are now stored through an allowlist (`sanitize.persistable`): known fields of known event
  types. An unknown type or field is discarded.
- From an unclassified provider event only explicit reasoning summaries and numeric usage are kept.
- The redacting sanitizer, still used for data the human must read, now redacts secret mapping
  keys, judges field aliases by one spelling, matches `Bearer` in any letter case and drops thought
  text.
- Guarded by `test_raw_event_variants` and the control `test_control_reasoning_and_redaction`; B: the two `Sanitizer` tests. H10a to H10f.

### Medium severity

**M01 · Shutdown closed SQLite while tasks still owned it. Corrected.**
- `close()` is one task however often it is called. It sets a closing flag, denies waiting
  approvals, fences every launch, cancels deliveries, waits for adapters to confirm they stopped
  (at most 10 seconds), collects its background tasks and logs any exception, then closes the
  database and releases the home lock.
- A closed hub refuses new work with a `HubError` and gives every token `401`.
- If the server is stopped first, it denies waiting approvals before it waits for connections.
- The test harness now closes the hub before the server.
- Guarded by `test_close_drains_background_work`, `test_close_during_start`; B: `test_shutdown_denies_pending_requests`; R: `test_close_is_idempotent_and_final`, `test_server_shutdown_denies_a_blocked_approval`. M01a, M01b.

**M02 · Opening a second hub reset a live owner's state. Corrected.**
- The hub takes an exclusive, non-blocking `flock` on `<home>/hub.lock` before it migrates or
  recovers. A second hub is refused. The lock goes when the hub closes or its process dies.
- The crash test now uses a real process that dies without cleanup, then a fresh server on the
  recovered hub.
- Guarded by `test_second_owner_cannot_reset_live_state`, `test_control_reopen_real_http`; B: `test_crash_leaves_consistent_state_and_nothing_restarts`; R: `test_home_must_be_private_and_have_one_owner`. M02.

**M03 · A rejected send could leave a deliverable message. Corrected.**
- Recipients are deduplicated. The message, all deliveries and the budget reset are one
  transaction. Deliveries are scheduled after the commit.
- Guarded by `test_duplicate_recipients_atomic`; R: `test_post_is_atomic`. M03.

**M04 · Sender progress and turn accounting depended on a recipient's acknowledgement. Corrected.**
- `post()` returns the message id once it is stored. One tracked task per recipient owns delivery,
  acknowledgement and cancellation. The sender yields to it once and does not wait.
- Unacknowledged deliveries stay queued.
- A credit is reserved atomically and returned when the CLI definitely did not accept the turn,
  unless a human reset the budget in between.
- A turn sent to a launch that is being stopped is not counted as delivered. The next start gets it.
- The adapter contract now says `send()` may raise only when the turn was definitely not
  accepted. An adapter that cannot tell must end the launch instead.
- Guarded by `test_cancelled_send_recovers`, `test_failed_send_preserves_turn_credit`, `test_room_call_independent_of_ack`, `test_control_steer_failure_and_recovery`; R: `test_a_refund_is_void_after_a_human_reset`, `test_a_turn_sent_to_a_launch_that_is_stopping_is_redelivered`. M04a to M04d.

**M05 · The pause applied inconsistently to pulls and wake-up. Corrected.**
- One function (`Hub._release`) decides what may be handed over, for a pushed turn and for a pull.
- While a room is paused, a pull does not return peer messages and they stay queued.
- A human message or a resume wakes every inbox in the room, not only the one addressed.
- Guarded by `test_paused_room_holds_pulls`, `test_human_reset_wakes_other_inboxes`, `test_control_bounded_ping_over_http`; R: `test_pulls_follow_the_pause_policy_and_cost_a_credit`. M05a, M05b.

**M06 · Existing home permissions were trusted. Corrected.**
- The home must be owned by the user. A directory open to others is set to `0700` only if it is
  empty or already Agent Room's; otherwise the hub refuses it and leaves it as found.
- The database and lock file are created `0600`; SQLite gives the WAL files the same mode.
- Guarded by `test_existing_home_is_private`; R: `test_home_must_be_private_and_have_one_owner`. M06.

**M07 · Acceptance claims exceeded what the tests asserted. Corrected in the baseline suite.**

| Audit row | What the baseline now does |
|---|---|
| Any exception passed; room tool called on the gate | Asserts the exact HTTP status for each identity and endpoint, with the same request under a valid identity as the positive control (`test_attached_codex_desktop_session`). Catches P1. |
| Restart test reused the old server | A real process crashes; a new hub and a fresh server recover; the dead launch's token gets `401`; two queued messages are pulled over HTTP in order; the restarted agent resumes its session (`test_crash_leaves_consistent_state_and_nothing_restarts`). Catches P3. |
| Successful paths only | Refusal reasons, token validity, database status and the absence of an intervening turn are asserted at the moment of transition (`FailClosed` tests). |
| One record or one message at a time | Six records shared, five returned in order; two messages pulled together and not replayed. Catches P2 and P3. |
| Envelope fixture used a human sender | An agent sender forges tags; the sender and role are read from the hub's own first line, separately from the body, in the unit test and in the scripted recipient. |

### Low severity

**L01 · Internal callers could post as a sender from another room. Corrected.** `post()` checks that
the sender belongs to the room. Guarded by `test_cross_room_sender`. L01.

**L02 · The peer summary projection exceeded its limit. Corrected.** A peer's view of a record is cut
to 2,000 characters of content: the longest texts are shortened evenly, each cut ends in ` …[cut]`,
the record carries `truncated`, and no field or item is dropped. The stored record is complete.
Guarded by `test_peer_reasoning_total_limit`; R: `test_peer_view_of_reasoning_is_cut_visibly`. L02.

**L03 · Invalid budget values could defeat arithmetic. Corrected.** A budget is a whole number from
1 to 1,000. Zero is not allowed, so there is no "manual only" mode to define. The hub rejects
anything else, and a database trigger enforces the range and that the credit left stays within it.
Guarded by `test_budget_must_be_finite`; R: `test_budget_is_bounded_in_python_and_in_sql`. L03.

**L04 · Idle resources and test setup grew unnecessarily. Corrected.**
- No plaintext token is kept, so nothing accumulates and nothing is scanned.
- The notification queue is removed. It had no consumer, and SQLite is the durable source. A
  coalesced change signal will arrive with its consumer, the UI, in M3.
- Pure tests no longer start a hub or HTTP, only tests that need the MCP endpoints start them, and
  every temp directory is cleaned up.

## 4. Changes to the baseline tests

The baseline still has exactly 18 tests, because the audit's mutation runner insists on that
number. They were strengthened in place (M07). Two of my own assertions changed meaning and one
test changed method:

- `Sanitizer`: a Claude `thinking` block's text was asserted to be kept. It is now asserted to be
  removed. This is the contract change in §7, not a relaxation.
- `test_approval_blocks_until_the_human_decides` read the notification queue to find the pending
  request. The queue is gone (L04), so it reads `hub.pending`, as the audit's helper does.
- The restart test abandoned a hub in-process and opened a second one. That is now impossible by
  design (M02), so it uses a crashed child process.

## 5. The two theoretical risks

Both were tested against the audited code with a throwaway script before fixing.

**Risk 1 · Equality with an adapter-supplied expectation. Real; fixed at the hub.** An adapter
whose expected and reported settings were both `{}` was verified and reached `idle`. Now the
expectation must be checkable before it can match anything: a flat, non-empty set of text, boolean
or whole-number settings that includes the CLI `version`, with at least one setting besides. The
comparison is exact in value and in type (`1` is not `true`). What the audit asked for beyond this,
provider-specific required fields and a list of known versions, belongs to each native adapter and
is an M2 acceptance item. Guarded by R: `test_settings_must_be_checkable_before_they_can_match`
(twelve cases: empty, version only, no version, blank, null, nested, mistyped, contradictory,
extra, missing, not a mapping, and the matching control). T1.

**Risk 2 · Events identified only by agent id. Real; fixed.** After a stop and a restart, a late
`session` event from the first launch overwrote the second launch's session id, and a late `exit`
stopped the second launch. Adapters now receive `emit` bound to their launch, and the hub ignores
events from a launch that is fenced or no longer current. Guarded by R:
`test_late_events_from_an_earlier_launch_are_ignored`. T2.

## 6. Found while correcting

Four defects the audit did not list. All four were already present in the audited revision.

**X1 · A remembered command also covered the same command with the sandbox disabled. Fixed.**
This is the same class as H01: one remembered approval reused for a different action. Claude
Code's `Bash` input carries `dangerouslyDisableSandbox` and `allowed_domains` beside `command`, and
rules were keyed on the command text alone. A command's identity is now everything except its
description and timeout; a request that differs in any other field has a different subject, which
the human sees in full. Guarded by R: `test_command_identity_covers_sandbox_override`. XCMD.

**X2 · An agent was never told why the hub refused it. Fixed.** In the pinned MCP SDK a tool's own
message reaches the client only if the tool raises the SDK's `ToolError`; anything else arrives as
`Error executing tool <name>`. The hub raised its own exception type, so every refusal was
anonymous, and the SDK logged the unexpected exception's traceback. Refusals are now raised as
`ToolError` with hub-written, scrubbed text, and an unexpected failure is reported only as
`internal error`. Guarded by R: `test_refusals_reach_the_agent_scrubbed_and_crashes_do_not`, and
by the audit's `test_refused_launch_had_no_room_effect`, which needs the reason text. H09e.

**X3 · A relative home or profile directory would have denied unrelated requests. Fixed.** Protected
paths are matched as text. A hub started with a relative home such as `data`, or a profile with a
relative directory, would have treated that bare word as protected and refused any request that
contained it. Both are now stored as absolute paths. Guarded by R:
`test_home_and_profile_paths_are_absolute`. H02d, H02e.

**X4 · A malformed event or request could raise inside the sanitizer. Fixed.** A payload carrying a
list or a mapping where a name such as `type` or `method` belongs raised `TypeError`. For a
permission request that still ended in a deny, but an adapter event would have raised into the
adapter. Such values are now handled like any other. Guarded by B:
`test_only_known_fields_of_known_events_are_persistable`. H10f.

## 7. Intentional contract changes

Each is now written into `ARCHITECTURE.md`.

| Was | Is now | Why |
|---|---|---|
| The broker compared sanitized subjects (§7, §9) | A redacted subject is never remembered as an allow and never matches one | H01 |
| Built-in allows first | Hard denies, remembered denies, built-in allows, remembered allows | H02 |
| Any tool name reached the human | Only classified actions do; the rest are denied | H03 |
| A command's identity was its text | Its text plus every field except description and timeout | X1 |
| Provider events were stored after redaction | Only an allowlisted part of each event is stored | H10 |
| A Claude `thinking` block's text counted as a summary and was kept | Thought text is stored only when an adapter emits it as an explicit `reasoning` event | H10 |
| A launch token worked from the moment of launch | It admits the connection at once; tools need a verified launch | H05 |
| `stopped` was set when a stop began | `stopping` until the adapter confirms; the account stays reserved | H07 |
| `post()` returned after delivery | It returns after storing; delivery is a separate task | M04 |
| Pulls were free and ignored the pause | A pull of peer messages costs a credit and respects the pause | M05 |
| A human message woke its recipients | It wakes every inbox in the room | M05 |
| Budget: any number | A whole number from 1 to 1,000 | L03 |
| Peers saw records up to their full size | Peers see at most 2,000 characters per record, cuts marked | L02 |
| A second hub could open the same home | One owner per home; an unsafe existing directory is refused | M02, M06 |
| Tokens were unprefixed | `aroom_` prefix; attach tokens can be revoked and reissued | H09 |
| Adapter `start(mode, resume_id, token, base_url)` | plus `emit`, bound to the launch; `expected_config` must be checkable | Risks 1 and 2 |
| A UI notification queue existed | Removed until its consumer exists (M3) | L04 |

## 8. The audit's tests, and the assumptions they rest on

`AUDIT_M1.md`, `tests/audit_m1.py` and `tests/audit_mutations.py` are byte-identical to `aefe4bd`
(same git blob ids). No assertion was weakened and none needed an exception: all 42 pass as
written. I found no audit assumption that is wrong. Four are worth stating, because the
implementation was shaped to meet them:

1. **Timing of delivery.** Several tests assert the result of a delivery immediately after
   `await post(...)` or `await emit(...)` returns, while `test_room_call_independent_of_ack`
   requires that the sender is finished while a slow recipient is still acknowledging. Both hold
   because the sender starts the delivery task and yields to it exactly once. A fast adapter has
   accepted by then; a slow one is not waited for. This is a deliberate, documented property
   (ARCHITECTURE §4), not an accident of scheduling, and it is the least obvious part of the fix.
2. **`add_rule` with a tool name that is not an identifier.** `test_permission_metadata_scrubbed`
   calls it with `"Bearer AUDIT_TOOL_VALUE"` and expects no exception, only that the value is not
   stored. The audit's correction text says to validate tool identifiers. I validate them on
   requests, where an invalid one is denied, and I redact rather than reject on rules, so the test
   passes as written. A deny rule stored that way can match nothing and is harmless.
3. **The baseline has exactly 18 tests.** `tests/audit_mutations.py` raises otherwise. I kept the
   count and put new tests in `tests/remediation_m1.py`, named so that discovery skips it.
4. **Ten source fragments match exactly once.** The mutation runner requires it. All ten still do,
   so it runs unmodified.

Two differences in environment: I ran on CPython 3.13.18 and 3.12.3, the audit on 3.12.14; and uv
0.11.32 rather than 0.13.9. The lockfile is unchanged.

## 9. Mutation evidence

**The audit's ten mutations**, run with its own unmodified runner. The three blind spots are now
caught by the baseline, which is what the audit asked to see.

| Case | In-memory change | Baseline tests failing, before | after | Independent control |
|---|---|---:|---:|---|
| M1 | Refuse every startup report | 13 | 13 | |
| M2 | Deny on every remembered rule match | 1 | 1 | |
| M3 | Replace sender name with sender kind | 1 | 2 | |
| M4 | Debit two credits per turn | 1 | 1 | |
| M5 | Mark interrupted requests denied at restart | 1 | 1 | |
| M6 | Discard the safe summary along with raw content | 1 | 3 | |
| M7 | Prevent any subsequent provider lock change | 2 | 2 | |
| P1 | Return 403 instead of 401 | **0** | **2** | `test_control_http_identity` still fails under it |
| P2 | Return only one recent summary | **0** | **1** | `test_control_reasoning_and_redaction` still fails under it |
| P3 | Return queued messages newest first | **0** | **2** | `test_control_reopen_real_http` still fails under it |

All ten fragments still match the source exactly once, so the runner needed no change.

**One mutation per correction**, with `tests/remediation_mutations.py`. It uses the audit's method:
one fragment changed in memory per subprocess, no file rewritten. Each case is run against all
three suites, so the table shows which suite notices. A suite that hung under a mutation would
be counted as noticing it and shown as `hung`; in this run none did.

| Case | What the mutation undoes | Where | Baseline, of 18 | Audit, of 42 | Remediation, of 26 |
|---|---|---|---:|---:|---:|
| H01a | stored allows apply to redacted subjects again | `hub.py:748` | 0 | 0 | 1 |
| H01b | a decision remembers an allow for a redacted subject | `hub.py:843` | 0 | 0 | 1 |
| H02a | no protected-storage check | `hub.py:737` | 2 | 2 | 1 |
| H02b | path comparison without case and Unicode normalization | `hub.py:93` | 0 | 0 | 1 |
| H02c | the built-in room allow beats an explicit deny | `hub.py:744` | 0 | 1 | 0 |
| H02d | hub home kept as given, possibly relative | `hub.py:225` | 0 | 0 | 1 |
| H02e | profile directory kept as given, possibly relative | `hub.py:329` | 0 | 0 | 1 |
| H03a | no read-only file-change denial | `hub.py:735` | 0 | 1 | 0 |
| H03b | unknown tools treated as classified | `hub.py:112` | 0 | 0 | 1 |
| H03c | identifying field not required | `hub.py:766` | 0 | 0 | 1 |
| H03d | non-boolean decisions accepted | `hub.py:827` | 0 | 1 | 0 |
| H03e | the gate allows on any truthy answer | `server.py:77` | 0 | 0 | 1 |
| H04a | a cancelled request can still be decided | `hub.py:832` | 0 | 1 | 0 |
| H04b | decision and rule not in one transaction | `hub.py:840` | 0 | 0 | 1 |
| H04c | a failed request may stay pending | `hub.py:792` | 1 | 1 | 0 |
| H05a | tools usable before verification (hub check removed) | `hub.py:316` | 0 | 1 | 0 |
| H05b | tools usable before verification (server trusts the connection) | `server.py:30` | 0 | 1 | 0 |
| H05c | events of an unverified launch affect the room | `hub.py:512` | 0 | 0 | 1 |
| H05d | permission requests accepted without a verified launch | `hub.py:762` | 0 | 0 | 1 |
| XCMD | extra command fields not part of its identity | `hub.py:122` | 0 | 0 | 1 |
| H09a | human note not scrubbed | `hub.py:835` | 1 | 1 | 0 |
| H09b | exception text in the failure reason | `hub.py:424` | 0 | 1 | 0 |
| H09c | tokens issued without the recognizable prefix | `hub.py:88` | 2 | 1 | 0 |
| H09d | rule text not scrubbed | `hub.py:860` | 1 | 1 | 1 |
| H09e | refusal text not scrubbed | `hub.py:63` | 0 | 0 | 1 |
| H09f | message bodies not scrubbed | `hub.py:529` | 1 | 1 | 0 |
| H10a | events stored by redaction instead of the allowlist | `hub.py:500` | 0 | 1 | 0 |
| H10b | secret mapping keys kept | `sanitize.py:90` | 1 | 0 | 0 |
| H10c | `Bearer` matched case-sensitively | `sanitize.py:27` | 1 | 0 | 0 |
| H10d | field aliases not normalized | `sanitize.py:89` | 1 | 0 | 0 |
| H10e | thought text kept | `sanitize.py:81` | 1 | 0 | 0 |
| H10f | an unhashable name raises | `sanitize.py:43` | 1 | 0 | 0 |
| H06a | no cleanup when a start is cancelled | `hub.py:415` | 0 | 1 | 0 |
| H06b | no recheck after startup returns | `hub.py:426` | 0 | 0 | 1 |
| H07a | a failed stop releases the launch | `hub.py:477` | 0 | 1 | 1 |
| H07b | the lock ignores live launches | `hub.py:341` | 1 | 3 | 1 |
| H08a | a fenced launch keeps its token | `hub.py:455` | 2 | 5 | 1 |
| H08b | a fenced launch stays registered for delivery | `hub.py:456` | 0 | 0 | 1 |
| M01a | close does not stop launches | `hub.py:878` | 1 | 1 | 1 |
| M01b | server shutdown does not deny waiting approvals | `server.py:124` | 0 | 0 | 2 |
| M02 | no home lock | `hub.py:194` | 0 | 1 | 1 |
| T1 | uncheckable expectations accepted | `hub.py:139` | 0 | 0 | 1 |
| T2 | events not bound to a launch | `hub.py:498` | 0 | 0 | 1 |
| M03 | post not transactional | `hub.py:559` | 0 | 0 | 1 |
| M04a | the sender waits for recipients | `hub.py:567` | 0 | 2 | 2 |
| M04b | no credit refund after a failed send | `hub.py:657` | 0 | 1 | 1 |
| M04c | the refund ignores a human reset | `hub.py:657` | 0 | 0 | 1 |
| M04d | a turn sent to a fenced launch counts as delivered | `hub.py:663` | 0 | 0 | 1 |
| M05a | pulls ignore the pause policy | `hub.py:670` | 0 | 1 | 1 |
| M05b | a human message wakes only its recipients | `hub.py:566` | 0 | 1 | 0 |
| M06 | an unsafe home is not repaired | `hub.py:181` | 0 | 1 | 1 |
| L01 | a sender from another room is accepted | `hub.py:551` | 0 | 1 | 0 |
| L02 | the peer view is not bounded | `hub.py:160` | 0 | 1 | 1 |
| L03 | the budget is not validated by the hub | `hub.py:352` | 0 | 0 | 1 |

**54 cases, 54 detected, none survived, none hung.** The audit suite notices 27 of them, the
baseline 14, and 22 are noticed only by the remediation suite. The numbers are failing tests.

How to read it, and its limits:

- Several corrections have two layers, and the audit suite sees only the outer behaviour. For
  example a redacted subject is neither remembered (H01b) nor matched (H01a); removing either
  layer alone leaves the audit's test passing, and only the remediation suite notices. That is why
  those cases show `audit 0/42`.
- This is one deliberately chosen mutation per fix, not an exhaustive mutation score.
- Where a mutation turns an immediate answer into a wait for the human, my tests fail fast with a
  timeout instead of hanging. The audit's tests await such calls without one, so the runner gives
  each suite 30 seconds; no case needed it.

## 10. What is still not verified

- **No native CLI was involved.** Everything here runs against fakes. Native event shapes, approval
  mappings, version drift, vendor sandbox strength, the account inside Codex Desktop and behaviour
  on the Mac remain for M2 and M5, exactly as the audit says.
- **macOS specifics are untested.** The home lock (`flock`), the case-insensitive path comparison
  and the symlink-resolved path forms were written for macOS but only run on Linux.
- **Redaction by shape is a known-pattern list.** An unfamiliar secret format in free text is not
  caught. This is a documented shortcut, unchanged in kind.
- **The protected-storage check is literal.** A path assembled at run time is not caught; that is
  the provider sandbox's job.
- **A pull that races a push of the same messages can deliver them twice.** Delivery is
  at-least-once by design and envelopes carry ids.
- **The action table is from published types, not from a live session.** Whether Claude Code sends
  exactly those tool names and fields to a permission prompt tool is a live-test item.
- **Shutdown coordination overrides `uvicorn.Server.shutdown`.** It is a public method and the
  version is locked, but an upgrade could change it; a regression test covers it.
- **The hub roughly doubled in size** (454 to 890 lines; the four source modules together went
  from 710 to 1,268). Most of that is the launch lifecycle and the broker's checks.

## 11. How to re-verify

From the repository root, each separately:

```sh
uv run --locked python -m unittest discover -s tests -t .
uv run --locked python -m unittest -v tests.audit_m1
uv run --locked python -m unittest -v tests.remediation_m1
uv run --locked python -m tests.audit_mutations
uv run --locked python -m tests.remediation_mutations
git diff aefe4bd -- AUDIT_M1.md tests/audit_m1.py tests/audit_mutations.py
```

The last command prints nothing if the audit's files are unchanged. The remediation mutation run
takes several minutes.

## Appendix A · Exact output

### Before any change (audited code `c04296e`, audit files in place)

```
$ uv run --locked python -m unittest discover -s tests -t .
Ran 18 tests in 6.067s OK

$ uv run --locked python -m unittest -v tests.audit_m1        (three runs)
Ran 42 tests in 2.155s FAILED (failures=34)
Ran 42 tests in 2.126s FAILED (failures=34)
Ran 42 tests in 2.151s FAILED (failures=34)

$ uv run --locked python -m tests.audit_mutations
M1 hub.py:180 18 ran 13 failed
M2 hub.py:387 18 ran 1 failed
M3 hub.py:54 18 ran 1 failed
M4 hub.py:314 18 ran 1 failed
M5 hub.py:75 18 ran 1 failed
M6 sanitize.py:67 18 ran 1 failed
M7 hub.py:125 18 ran 2 failed
P1 server.py:87 18 ran 0 failed
control P1 http_identity 1 failed
P2 hub.py:25 18 ran 0 failed
control P2 reasoning_and_redaction 1 failed
P3 hub.py:278 18 ran 0 failed
control P3 reopen_real_http 1 failed
```

The 34 tests that failed on each of the three runs:

```
test_attached_secret_in_text
test_broker_error_record
test_budget_must_be_finite
test_builtin_deny_precedence
test_cancel_during_start
test_cancel_racing_decision
test_cancelled_send_recovers
test_close_drains_background_work
test_close_during_start
test_cross_room_sender
test_decision_type_validation
test_distinct_subjects_stay_distinct
test_duplicate_recipients_atomic
test_existing_home_is_private
test_failed_record_leaves_no_rule_or_orphan
test_failed_send_preserves_turn_credit
test_failed_stop_retains_provider_reservation
test_human_reset_wakes_other_inboxes
test_literal_profile_path
test_malformed_subject_denied
test_paused_room_holds_pulls
test_peer_reasoning_total_limit
test_permission_metadata_scrubbed
test_raw_event_variants
test_read_only_change_request
test_refusal_does_not_retain_secret
test_refused_launch_had_no_room_effect
test_room_call_independent_of_ack
test_second_owner_cannot_reset_live_state
test_state_reason_and_exception_redacted
test_stop_during_start
test_stop_retains_provider_reservation
test_violation_during_start
test_violation_fences_delivery_immediately
```

The two theoretical risks, on the audited code:

```
risk 1: adapter with empty expected+reported config -> idle
risk 2a: late session event overwrote the new launch's session id -> True
risk 2b: late exit event from the first launch stopped the second -> stopped | second adapter stopped: True
```

### After correction (this revision)

```
$ uv run --locked python -m unittest discover -s tests -t .        (three runs)
Ran 18 tests in 3.919s OK
Ran 18 tests in 3.862s OK
Ran 18 tests in 3.872s OK

$ uv run --locked python -m unittest -v tests.audit_m1        (three runs)
Ran 42 tests in 2.215s OK
Ran 42 tests in 2.201s OK
Ran 42 tests in 2.181s OK

$ uv run --locked python -m unittest -v tests.remediation_m1        (three runs)
Ran 26 tests in 2.157s OK
Ran 26 tests in 2.085s OK
Ran 26 tests in 2.138s OK

$ uv run --locked python -X dev -W error::ResourceWarning -m unittest <each suite>
baseline     Ran 18 tests in 4.097s OK
audit        Ran 42 tests in 2.389s OK
remediation  Ran 26 tests in 2.254s OK

$ uv run --locked --python /usr/bin/python3.12 python -m unittest <each suite>        (python 3.12.3 sqlite 3.45.1)
baseline     Ran 18 tests in 4.410s OK
audit        Ran 42 tests in 2.317s OK
remediation  Ran 26 tests in 2.495s OK

$ uv run --locked python -m tests.audit_mutations
M1 hub.py:145 18 ran 13 failed
M2 hub.py:743 18 ran 1 failed
M3 hub.py:217 18 ran 2 failed
M4 hub.py:596 18 ran 1 failed
M5 hub.py:233 18 ran 1 failed
M6 sanitize.py:85 18 ran 3 failed
M7 hub.py:342 18 ran 2 failed
P1 server.py:110 18 ran 2 failed
control P1 http_identity 1 failed
P2 hub.py:35 18 ran 1 failed
control P2 reasoning_and_redaction 1 failed
P3 hub.py:573 18 ran 2 failed
control P3 reopen_real_http 1 failed

$ uv run --locked python -m tests.remediation_mutations
H01a  hub.py:748      detected  original 0/18  audit 0/42  remediation 1/26
H01b  hub.py:843      detected  original 0/18  audit 0/42  remediation 1/26
H02a  hub.py:737      detected  original 2/18  audit 2/42  remediation 1/26
H02b  hub.py:93       detected  original 0/18  audit 0/42  remediation 1/26
H02c  hub.py:744      detected  original 0/18  audit 1/42  remediation 0/26
H02d  hub.py:225      detected  original 0/18  audit 0/42  remediation 1/26
H02e  hub.py:329      detected  original 0/18  audit 0/42  remediation 1/26
H03a  hub.py:735      detected  original 0/18  audit 1/42  remediation 0/26
H03b  hub.py:112      detected  original 0/18  audit 0/42  remediation 1/26
H03c  hub.py:766      detected  original 0/18  audit 0/42  remediation 1/26
H03d  hub.py:827      detected  original 0/18  audit 1/42  remediation 0/26
H03e  server.py:77    detected  original 0/18  audit 0/42  remediation 1/26
H04a  hub.py:832      detected  original 0/18  audit 1/42  remediation 0/26
H04b  hub.py:840      detected  original 0/18  audit 0/42  remediation 1/26
H04c  hub.py:792      detected  original 1/18  audit 1/42  remediation 0/26
H05a  hub.py:316      detected  original 0/18  audit 1/42  remediation 0/26
H05b  server.py:30    detected  original 0/18  audit 1/42  remediation 0/26
H05c  hub.py:512      detected  original 0/18  audit 0/42  remediation 1/26
H05d  hub.py:762      detected  original 0/18  audit 0/42  remediation 1/26
XCMD  hub.py:122      detected  original 0/18  audit 0/42  remediation 1/26
H09a  hub.py:835      detected  original 1/18  audit 1/42  remediation 0/26
H09b  hub.py:424      detected  original 0/18  audit 1/42  remediation 0/26
H09c  hub.py:88       detected  original 2/18  audit 1/42  remediation 0/26
H09d  hub.py:860      detected  original 1/18  audit 1/42  remediation 1/26
H09e  hub.py:63       detected  original 0/18  audit 0/42  remediation 1/26
H09f  hub.py:529      detected  original 1/18  audit 1/42  remediation 0/26
H10a  hub.py:500      detected  original 0/18  audit 1/42  remediation 0/26
H10b  sanitize.py:90  detected  original 1/18  audit 0/42  remediation 0/26
H10c  sanitize.py:27  detected  original 1/18  audit 0/42  remediation 0/26
H10d  sanitize.py:89  detected  original 1/18  audit 0/42  remediation 0/26
H10e  sanitize.py:81  detected  original 1/18  audit 0/42  remediation 0/26
H10f  sanitize.py:43  detected  original 1/18  audit 0/42  remediation 0/26
H06a  hub.py:415      detected  original 0/18  audit 1/42  remediation 0/26
H06b  hub.py:426      detected  original 0/18  audit 0/42  remediation 1/26
H07a  hub.py:477      detected  original 0/18  audit 1/42  remediation 1/26
H07b  hub.py:341      detected  original 1/18  audit 3/42  remediation 1/26
H08a  hub.py:455      detected  original 2/18  audit 5/42  remediation 1/26
H08b  hub.py:456      detected  original 0/18  audit 0/42  remediation 1/26
M01a  hub.py:878      detected  original 1/18  audit 1/42  remediation 1/26
M01b  server.py:124   detected  original 0/18  audit 0/42  remediation 2/26
M02   hub.py:194      detected  original 0/18  audit 1/42  remediation 1/26
T1    hub.py:139      detected  original 0/18  audit 0/42  remediation 1/26
T2    hub.py:498      detected  original 0/18  audit 0/42  remediation 1/26
M03   hub.py:559      detected  original 0/18  audit 0/42  remediation 1/26
M04a  hub.py:567      detected  original 0/18  audit 2/42  remediation 2/26
M04b  hub.py:657      detected  original 0/18  audit 1/42  remediation 1/26
M04c  hub.py:657      detected  original 0/18  audit 0/42  remediation 1/26
M04d  hub.py:663      detected  original 0/18  audit 0/42  remediation 1/26
M05a  hub.py:670      detected  original 0/18  audit 1/42  remediation 1/26
M05b  hub.py:566      detected  original 0/18  audit 1/42  remediation 0/26
M06   hub.py:181      detected  original 0/18  audit 1/42  remediation 1/26
L01   hub.py:551      detected  original 0/18  audit 1/42  remediation 0/26
L02   hub.py:160      detected  original 0/18  audit 1/42  remediation 1/26
L03   hub.py:352      detected  original 0/18  audit 0/42  remediation 1/26
54 cases: 54 detected, 0 survived, 0 could not run

$ git diff aefe4bd -- AUDIT_M1.md tests/audit_m1.py tests/audit_mutations.py | wc -c
0
```
