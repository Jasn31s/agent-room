# Agent Room · M1 remediation, round 3

**For independent re-verification. Not accepted, not merged, M2 not started.** · 17 December 2026

Branch `claude/nifty-tesla-62iqin`, code revision `1b4e33c`. It corrects the findings of
[M1_REVERIFICATION_2.md](M1_REVERIFICATION_2.md) (audit commit `a710b22`, which tested `81b08ce`)
and removes, by the owner's decision, the migration of experimental databases.

M1 has failed acceptance three times with every suite green and every mutation detected, so those
numbers are in §1 for the record and the report is about something else: what was taken out, what
the corrections are, and what independent attack found wrong with my corrections before the
auditor has to.

## 1. Results

Cloud Linux, CPython 3.13.18 · SQLite 3.53.1, uv 0.11.32 (x86_64-unknown-linux-gnu), locked dependencies, 4 cores. Also CPython 3.12.13 · SQLite 3.53.1 in a
separate locked environment. Disposable homes, fake adapters, synthetic values, loopback only. No
vendor account, native CLI or Mac.

| Command (after `uv run --locked python -m`) | Suite | Result |
|---|---|---|
| `unittest discover -s tests -t .` | baseline | **18 passed** |
| `unittest tests.audit_m1` | independent, unchanged | **42 passed** |
| `unittest tests.remediation_m1` | round 1 | **25 passed** |
| `unittest tests.reverification_m1` | independent, unchanged | 23 run: **21 passed**, 2 superseded (§4.1) |
| `unittest tests.remediation2_m1` | round 2 | **56 passed** |
| `unittest tests.audit_m1_round2` | independent, unchanged | 26 run: **18 passed**, 8 superseded (§4.1) |
| `unittest tests.remediation3_m1` | new this round | **52 passed** |
| `tests.superseded` | the three independent suites, run unchanged | exit 0: **81 of 91 pass**, and the 10 that do not are exactly the ten named in §4.1 |
| `tests.audit_mutations` | the audit's ten mutations | all ten detected; each of the three controls fails exactly once |
| `tests.remediation_mutations` | 232 cases against all seven suites, at `1fbd5da` | **228/232 detected, 4 survived**; the unmutated control passes every suite. Three of the four were gaps in my tests, which are closed and re-run detected at this revision; the fourth is an equivalent case and is removed (§9) |
| the four integrity commands of §11 | | no output: no independent file differs from the auditor's commit |

**232 tests pass; 10 are superseded; none fails for another reason.** Each suite was run three
times, once more with `-X dev -W error::ResourceWarning`, and once under CPython 3.12.13: the
same counts every time (Appendix A).

The auditor's round-2 suite failed 17 of 26 at `81b08ce`. At this revision its 18 tests that do not
need a legacy database all pass, among them every test for Q01–Q07 and Q13–Q15.

## 2. What this round removed, and what it added

The instruction was to reduce complexity and to prefer removing a mechanism over patching it.
Each row is a mechanism that no longer exists.

| Removed | In its place |
|---|---|
| Migrations 001–003 (214 lines of SQL) and the hub's seven SQL functions for them (`scrub`, `clean_json`, `clean_subject`, `expanduser`, `absolute`, `rule_subject`, `rule_reading`) | One file, `agent_room/schema.sql` (97 lines). An empty database gets it in one transaction; any other database is refused, untouched (§3). |
| Rewriting of stored rules into a new form: "two readings", retired allows, `rule:<id> (retired)` | Nothing. There is no stored rule from an earlier form. |
| Cleaning the file after an upgrade: `secure_delete`, `VACUUM`, `wal_checkpoint(TRUNCATE)` | Nothing. The hub has no statement that deletes or scrubs stored data, so there is nothing to clean. A test holds it to that. |
| The second home lock, `hub.lock`, kept "because that is the lock an earlier version holds" | The lock on the directory, alone. |
| Two budget triggers, dropped and re-created by a migration | Three `CHECK` constraints in the table's definition. |
| The `_unrecorded` flag, which had to be set by whoever noticed a failed write (Q06: nobody noticed a write that failed silently) | `_settle()` goes by what the table holds. |
| `decide()` reading the request back from storage before its failure handling began (Q03) | The call as it was judged is kept in memory with its waiter. `decide()` reads nothing back. |
| The attach-token lookup in storage at every call, plus a set of revoked token hashes that needed a read to be filled (Q02) | One registry in memory of the attach tokens in force. Revoking is taking a token out of it. `close()` brings the table in line with it. |
| Two statements for an attached agent: insert it, then issue its token | One `INSERT` holds the agent and its first token (in a transaction of its own: §6 row 38). |
| One combined regular expression for all secret shapes, in which what one alternative consumed decided what the others could see (Q07) | One pass per kind of shape, in a stated order, each over what the ones before it left. |

**What it added**, so that the table is not read as a net figure: the judged call kept with a
pending request (`_asked`) and the second judgement (`_stale`); the record still owed for an allow
that was not handed over (`_withheld`); the schema comparison (`_layout`); the read-back of the
four writes that carry authority (`_holds`); and a suite of 52 tests.

**Lines of production code.** `hub.py` 1,348 → 1,451, `sanitize.py` 212 → 258,
SQL 214 → 97: 1,774 → 1,806. **So the line count did not go down; it is slightly up.** What the
removal of migration freed was spent on the corrections of §5 and §6 and on the comments that
state each rule. The reduction is in what a reader has to hold in mind: no second representation
of any stored row, no code that changes old data, one lock, one schema, one place where a token
is in force. Whether that meets "this round must reduce complexity" is for the auditor and the
owner to judge; I would rather report the count than present the table above as a saving.

## 3. Contract change: no legacy migration

**Decision (owner, this round).** Agent Room has not been deployed. Backward compatibility with
the experimental schemas is not required for V1.

**What the hub does now** (ARCHITECTURE §7, `hub.connect`):

1. There is no database file, or it is empty: the schema is created in one transaction
   (`user_version` 4). A crash before the commit leaves the file empty.
2. The database is this version's: it is opened. That means the number *and* everything in the
   file's schema table, exactly as `schema.sql` writes it: every table, index, view and trigger,
   under whatever name.
3. Anything else is refused with a `HubError` that says why and what to do: schema 1, 2 or 3 (the
   experimental ones), a later number, another program's database, this number with other
   tables, a file that is not a database (also one too short to be one, which SQLite itself
   would take for an empty database).

**A refusal never changes data.** The database is examined read-only. No byte of the database
file, of its write-ahead log or of its rollback journal changes; nothing is migrated, repaired,
scrubbed, checkpointed or deleted; nothing is created in the home, not even an empty database
file; the home's lock is released. Three cases follow from "what is examined is what would be
opened":

- a rollback journal that still has to be applied makes the database unreadable read-only, and it
  is refused: the journal is neither ignored nor carried out;
- an empty or missing database file with a non-empty `-wal` or `-journal` beside it is refused
  *without being opened*. Those files belong to a database that is no longer there (someone moved
  only the `.db` file aside), and SQLite deletes or overwrites them the moment it opens the file.
  This was the one way "never silently delete existing data" could still be broken, and the
  first version of this round's code did break it (§6, row 14);
- a symbolic link in the place of the database file is refused.

What a refusal may change: the directory's permissions are made private, as for any home; and
SQLite may rebuild the `-shm` index of a log that still holds pages (it contains no data).

**How to go on.** Move the old directory aside, the whole directory, or point `AGENT_ROOM_HOME`
at a new one. The hub does not do that for the human, and deletes nothing.

**What this costs.** A database written by any earlier revision of this branch can no longer be
opened by the hub, including one written by `81b08ce`. Nothing has been deployed, so no such
database is known to exist outside test fixtures. A later version that must keep data will need
migrations again; ARCHITECTURE §7 records that as a `shortcut:` with its upgrade path.

**Findings this closes by removal.** Q08, Q09, Q10, Q11 and Q12 were defects of migration 003 and
of the cleanup after it. None of them is corrected: the code they were in is gone. Limits 11 and
18 of round 2, and the migration half of limit 19, go with it.

## 4. Superseded tests, and what replaces them

### 4.1 Independent tests (files unchanged)

Ten tests in the auditor's files build a database of an experimental schema and expect the hub
to upgrade it. Under the contract of §3 they cannot pass. The files are not edited:
`tests/superseded.py` names the ten, and

```sh
uv run --locked python -m tests.superseded
```

runs the three independent suites and exits 0 only if exactly those ten do not pass.

| Superseded test | What it had upgraded | Replaced by (`tests.remediation3_m1.Incompatible`) |
|---|---|---|
| `reverification_m1` · `test_r11_upgrade_path` | schema 1, relative profile path | `test_the_databases_of_the_superseded_tests_are_refused_untouched` |
| `reverification_m1` · `test_r15_upgrade_metadata` | schema 1, credential-shaped rule tool | same |
| `audit_m1_round2` · `test_q08_literal_query_must_not_turn_into_another_allow` | schema 2, typed-query allow | same |
| `audit_m1_round2` · `test_q09_already_recovered_by_schema_two` | schema 2, recovered stop | same |
| `audit_m1_round2` · `test_q10_clean_structured_subject_before_free_text` | schema 2, structured subject | same |
| `audit_m1_round2` · `test_q11_check_the_final_migrated_path` | schema 1, path that normalizes to a bearer shape | same |
| `audit_m1_round2` · `test_c06_direct_upgrade_preserves_stop_reservation` | schema 2, agent left `stopping` | same |
| `audit_m1_round2` · `test_c05_normal_upgrade` | schema 2, marker in the file | `test_every_experimental_schema_is_refused_and_left_as_it_was` |
| `audit_m1_round2` · `test_q12_interrupted_checkpoint` | schema 2, upgrade interrupted before its checkpoint | `test_a_refusal_changes_no_file_even_when_the_log_holds_pages` |
| `audit_m1_round2` · `test_q12_busy_checkpoint` | schema 2, upgrade with a reader holding the log | same |

**How each of them fails now, exactly.** The two in `reverification_m1` read
`agent_room/migrations/001_init.sql`, which no longer exists (`FileNotFoundError`). The eight in
`audit_m1_round2` take the first files of `agent_room/migrations/`, find none, and fail when they
insert into tables that were never made (`sqlite3.OperationalError: no such table: profiles`). So
as committed, all ten stop in their own fixture, before the hub is asked anything.

To see them reach the hub, I gave them their fixtures back in a scratch copy of the tree (the
three legacy files copied to `agent_room/migrations/`, nothing else changed) and ran the ten.
Nine stop at `HubError: … is not a database this version of Agent Room can open: it has schema N,
and this version opens schema 4 only`, and `test_q12_interrupted_checkpoint` fails with `1 != 47`
because its child process exits with that same refusal instead of reaching a checkpoint. None
opens the legacy database. The commands are in §11.

**What the replacements check that the originals could not.** For every one of those databases,
built from the real legacy migrations kept as fixtures in `tests/legacy_schemas/`: the hub
refuses it; every file in the home has the same SHA-256 before and after; the row the original
test planted is still there, unscrubbed; no provider lock moved; a second attempt gives the same
refusal, so the home's lock was released. No rule of such a database is applied, no account in it
is released and nothing in it is rewritten, because it is never opened.

### 4.2 My own tests, removed

Eleven tests of the two earlier remediation suites tested migration or the second lock. They are
deleted, not left failing.

| Removed | Was testing |
|---|---|
| `remediation_m1` · `Storage.test_upgrade_from_the_audited_schema` | migration 002 |
| `remediation2_m1` · class `Upgrade`, all nine tests: `test_no_historical_column_keeps_a_credential`, `test_stored_rules_are_rewritten_exactly_or_retired`, `test_what_an_earlier_hub_stored_in_a_narrower_form_is_cleaned_or_retired`, `test_what_an_upgrade_scrubs_or_deletes_is_gone_from_the_file_too`, `test_a_profile_path_is_absolute_and_never_silently_rebound`, `test_a_directory_of_a_user_that_does_not_exist_has_no_one_meaning_either`, `test_what_an_earlier_hub_left_running_is_not_assumed_stopped`, `test_a_replacement_name_cannot_be_taken`, `test_a_migration_that_fails_changes_nothing` | migration 003 and the file cleanup |
| `remediation2_m1` · `Reservation.test_deleting_the_lock_file_does_not_admit_a_second_hub` | the lock file, which no longer exists |

Their replacement is the class `Incompatible` in `tests/remediation3_m1.py`, 14
tests: an empty home gets the schema and reopens; schemas 1, 2 and 3 in both journal modes are
refused and unchanged; the seven superseded databases; a log that still holds pages; a later
schema, another program's database, this number with other tables, this schema with a table,
column, trigger, view or index more (also ones named `sqlite…` and ones stored under the reserved
`sqlite_` prefix), this schema after `ANALYZE`, a relabelled experimental schema, a file that is
not a database, also one of 1 or 511 bytes; an orphaned log or journal beside an empty or missing
file; a journal that still has to be rolled back; a symbolic link; a home path that is a file; home paths with `//`, `?`, `#`, `%`, a space and bytes
that are no text; a refused second hub that never opens the first one's database; the human
moving the old home aside; a hub that dies while or after creating the schema; a first start that
never writes a journal file; a creation that fails at its last statement; and that no statement
in `agent_room/` can delete stored data.

The budget invariants that two triggers used to enforce are still tested where they were
(`remediation_m1` · `test_budget_is_bounded_in_python_and_in_sql`, `remediation2_m1` ·
`test_a_room_is_never_paused_while_it_has_credit`), now against the `CHECK` constraints. A
reviewer also compared the two for 16,335 inserts and 108 updates and found no difference.

### 4.3 My own tests, changed

| Test | Change | Why |
|---|---|---|
| `remediation_m1` · `test_home_must_be_private_and_have_one_owner` | no `hub.lock` in the list of private files | the file is gone |
| `remediation2_m1` · `test_a_failed_commit_leaves_nothing_behind_on_any_route` | the route through `create_agent` is dropped | when I changed the test, creating an attached agent was one statement outside any transaction. Since §6 row 38 it is one statement in a transaction again, and I did not put the route back: a failed commit on it is covered only by the general commit tests of `_tx` |
| `remediation2_m1` · `test_what_belongs_together_is_stored_together` | the fault is on the `INSERT`, not on a later `UPDATE` | same |
| `remediation2_m1` · `test_a_key_names_a_secret_in_any_spelling` | a number under `passwords` is expected redacted | §8 |
| `remediation2_m1` · `test_a_closed_hub_refuses_every_operation_with_a_hub_error` | `stop_agent` moved from "harmless" to "refused" | §6 row 18: a stop that stops nothing says so |

No independent file was changed; §11 has the commands that show it.

## 5. Finding by finding

`Qnn` are the findings of M1_REVERIFICATION_2.md. "Auditor's test" is the test in
`tests/audit_m1_round2.py`, unchanged; "mine" is in `tests/remediation3_m1.py`; "mutation" is the
case in `tests/remediation_mutations.py` that undoes the correction.

| Finding | Cause, in one sentence | Correction | Auditor's test | Mine | Mutation |
|---|---|---|---|---|---|
| **Q01** High · pending decisions use stale policy | A request was judged once, when it was asked; `decide()` never asked the policy again. | `decide()` asks the same policy function again inside its transaction. If the policy as it is now denies the call, the request is recorded as denied by that rule, nothing is remembered, the waiter is told no and `decide()` raises. Nothing invalidates requests from `add_profile` or `add_rule`: whatever changed the policy, the one check sees it. | both `test_q01_…` pass | `test_a_policy_that_changed_while_a_request_waited_decides_it` (profile directory; deny rule at each scope; each `remember`), `test_a_deny_remembered_for_one_request_decides_its_twins` | Q01a, Q01b |
| **Q02** High · revocation depends on a read | `_revoke` looked the agent up before it fenced anything, and fenced a token hash it had to read. | The attach tokens in force are a registry in memory, loaded at start. A token is looked up there and nowhere else. Revoking or replacing takes it out before anything is read; a replacement goes in only once it is stored, and "stored" means read back from the row. | `test_q02_…` passes | `test_a_revocation_holds_whichever_step_of_it_storage_refuses` (read refused, write refused, a read that answers "no such agent"), `test_a_replacement_that_cannot_be_stored_leaves_no_token_working`, `test_nothing_is_kept_about_a_revocation_that_was_refused` | Q02a, Q02d, Q02e, Q15b |
| **Q03** Medium · a failed read in `decide()` left the waiter blocked | The read of the request stood before the guarded part. | There is no read: the call is kept in memory. Everything that can fail is inside the guard, which answers the waiter with a deny. | `test_q03_…` passes | `test_a_decision_that_cannot_read_or_write_answers_its_waiter_with_a_deny` (its request, the rules, the profiles, the record; allow and deny) | Q03 |
| **Q04** Medium · an allow handed over in quarantine | The waiter checked only whether its launch was fenced. | The hand-over is the grant, so it is judged there too (`_stale`): launch fenced, hub closing, or the policy now denies the call. An allow that is not handed over is recorded `expired`, and that record is owed until the table shows it. | `test_q04_…` passes | `test_an_allow_is_not_handed_over_once_the_hub_is_closing`, `test_a_quarantined_hub_hands_no_allow_over_and_records_that_once_storage_works`, `test_the_policy_is_asked_again_when_the_answer_is_handed_over`, `test_an_allow_that_was_not_handed_over_does_not_stay_on_record_as_one` | Q04, Q04b–Q04f, Q01c, R02d |
| **Q05** Medium · a start cancelled at its last yield kept a live launch | The final `await` stood after the start's cleanup scope. | It stands inside it. A start cancelled at any await ends its launch and stops the adapter; a start whose launch was fenced during that await raises; a start that returns has a live launch. | `test_q05_…` passes | `test_a_start_cancelled_at_any_of_its_awaits_ends_its_launch` (every yield from none to return), `test_a_cancelled_start_whose_stop_fails_keeps_its_account`, `test_a_start_whose_launch_was_fenced_before_it_returned_says_so` | Q05, Q05b |
| **Q06** Medium · a silently lost write was never reconciled | Reconciliation ran only if somebody had set a flag. | No flag. `_settle()` runs at every request and at close, and goes by the table. | `test_q06_…` passes | `test_a_request_without_a_waiter_never_stays_pending` (`RAISE(IGNORE)` and `RAISE(ABORT)`), `test_an_owed_record_stays_owed_when_its_write_is_lost_without_an_error`, `test_an_owed_record_is_stored_by_close_and_the_debt_ends_when_the_table_shows_it` | Q06, Q06b, R02b |
| **Q07** High · overlapping redaction left a hub token | In one combined pattern, the JWT alternative consumed a prefix and put it back unexamined. | Ordered passes, §8. | `test_q07_…` passes | the class `Redaction`, §8 | Q07a–Q07o, V06b, V06c |
| **Q08–Q12** High · migration 003 and its cleanup | — | Removed with migration, §3. | superseded, §4.1 | class `Incompatible` | D01–D12, S01–S05 |
| **Q13** Medium · last credit lost when the delivery mark failed | The credit was spent before the send and returned only if the send was refused. | A turn that is not on record as delivered returns its credit, whyever it is not, and the mark of a turn is one transaction. The launch is ended as before, so only a human start offers the turn again and the returned credit cannot become a loop. If the refund cannot be stored either, the credit is lost and the room waits for the human: never minted. | `test_q13_…` passes | `test_a_turn_that_could_not_be_recorded_returns_its_credit_and_ends_its_launch`, `test_a_turn_is_on_record_as_delivered_whole_or_not_at_all`, `test_when_the_credit_cannot_be_returned_either_the_room_waits_for_the_human` | Q13, Q13b |
| **Q14** High · `passphrase`, `pwd`, `authorizationheader` not recognized | The key vocabulary was narrower than the names that carry secrets. | A closed, stated vocabulary, §8. | `test_q14_…` passes | `test_a_key_that_names_a_secret_hides_text_and_numbers`, `test_named_secrets_do_not_reach_permission_history_on_either_decision`, `test_a_secret_used_as_a_mapping_key_is_hidden_under_a_key_that_names_one` | Q14a–Q14i |
| **Q15** Medium · a failed revocation came back after a clean close | Nothing kept it once the write had failed. | Nothing needs to keep it: `close()` removes from the table every stored token that is not in force in memory, reads back that it did, and raises and stays open if it could not. | `test_q15_…` passes | `test_close_stores_a_revocation_or_does_not_finish`, `test_a_revocation_is_stored_by_close_whatever_else_close_cannot_do`, `test_a_hub_that_quarantined_itself_still_stores_a_revocation_when_storage_works_again` | Q15a, Q15c–Q15i |

Of the auditor's nine controls, the seven that need no legacy database pass unchanged.

## 6. Beyond the report: what independent attack found

Each round so far was rejected for defects *next to* the ones it fixed. So the same areas were
attacked independently before the corrections and four times after them (§7), and I attacked the
redaction myself. From row 13 on, unless a row says "old", these are defects in code I wrote
**this round**. All 48 are corrected; what was found and left is under the table.

| # | Found by | Defect | Correction |
|---|---|---|---|
| 1 | me, confirmed by finder (sanitize B1) | A JWT after another shape and `_` or `-` survived whole (`AIza…_eyJ…`): the mirror of Q07. | ordered passes, §8 |
| 2 | me, finder B2 | One shape's open-ended tail swallowed the beginning of the next secret and left its body: a JWT's payload and signature after `sk-…_`, a private key's body after `Bearer\n`, a hub token's 43 characters after a Slack token and `-`. | ordered passes and `_REST`, §8 |
| 3 | me, finder B4 | An AWS key id followed by `_` or a non-ASCII letter was not redacted (`\b`). | the trailing `\b` is gone |
| 4 | finder B3 | A key directly after a letter or digit was not redacted: `-p<token>`, `%20<token>`, a colour code ending in `m`. | every prefix but `sk-` is taken wherever it stands; `%XX` is a boundary for `sk-`; the rest is a stated limit |
| 5 | finder B5 | More key names than Q14's three: `bearer`, `jwt`, `passcode`, `privkey`, `signing_key`, `sshKey`, `creds`, `basicauth`, `oauth`, … | the vocabulary of §8 |
| 6 | finder B6 (limit 19 of round 2) | Under a secret-named key, a secret used as a mapping key survived (`tokens: {<token>: …}`). | such keys are redacted, unless they are usage labels |
| 7 | me | A number under a secret-named key was kept (`password: 12345678`, `pin_token: 4711`). | redacted, unless the key is a usage label |
| 8 | tokens finder B1, B2 | Q02 and Q15 again through `issue_attach_token`. | replacing is revoking first |
| 9 | tokens finder B3 | A token that is text but cannot be encoded raised `UnicodeEncodeError`. | a token that is not ASCII is not one |
| 10 | me | `agent_for_token` raised on a storage error; over HTTP that is a 500. | an authorization that cannot be checked is refused: `None`, 401 |
| 11 | broker finder B1, B2 | Q01 through `add_rule`, and the policy turning to deny between `decide()` and the hand-over. | the one check at both points, §5 |
| 12 | broker finder B3 | An allow that was never handed over stayed `allowed` after one failed write. | `_withheld` |
| 13 | review 1, database | The schema comparison overlooked every object whose name begins with `sqlite` (`LIKE 'sqlite_%'`: `_` is a wildcard). A trigger named `sqlitex` that writes an allow rule at every room creation was opened with the database; a database holding only a table `sqlitedata` was taken for empty and filled. | first `GLOB`, then (row 21) no exclusion at all |
| 14 | review 1, database | An empty database file beside another database's log or journal was opened, and SQLite overwrote the log: data that existed only there was lost. | refused without being opened |
| 15 | review 1, database | A rollback journal that still had to be applied was ignored by the examination; the hub then opened what the rollback made of the file, converted it to WAL and failed with a raw error. | such a database is refused, unchanged |
| 16 | review 1, database | A database file that is a symbolic link; a home path beginning with `//` or holding bytes that are no text (a hand-built `file:` URI). | the link is refused; the URI is built by `Path.as_uri()` |
| 17 | lifecycle finder (probe) | `Hub()` failing in quarantine left a scheduled close behind, which later closed the lock descriptor's *number*, by then the next hub's: a second hub was admitted to a live home. Present since round 2. | the scheduled close is cancelled where the failed start releases its descriptor |
| 18 | lifecycle finder (probe); review 2 L5 | `stop_agent` returned normally for an agent that does not exist, for one an earlier hub had left unconfirmed, and for an attached session. | refused, each with what to do instead |
| 19 | lifecycle finder (probe) | The note that a stop had failed was appended to the reason and cut off when the reason was long. | the note comes first |
| 20 | me | Creating an attached agent whose token write failed left its id behind, and `close()` then failed for good. | the agent and its first token are one `INSERT` |
| 21 | review 2, DB-1 | Objects stored under the reserved prefix itself (`sqlite_allow`, via `writable_schema`) were still left out of the comparison. | nothing is left out: all of the schema table is compared |
| 22 | review 2, DB-2 (regression) | A hub killed in its very first statement left `agent-room.db` empty and a `-journal` beside it, which the rule of row 14 then took for another database's: the new home was refused for good. | a first start writes no journal file |
| 23 | review 2, DB-3 and a probe | A refusal created an empty database file; and a refused *second* `Hub()` in a process that already runs a hub opened and closed the first one's database file, which drops the locks SQLite holds on it. | the file is made only under the home's lock and only when accepted |
| 24 | review 2, B1, B2 | The record owed for an allow that was not handed over was not settled by `close()`, and the debt was never cleared once it had been paid in two parts. | `close()` settles; the debt is what the table still shows |
| 25 | review 2, B3 | That record said "the agent was gone before it was told" also when the agent was running and had been told why. | it says "allowed by the human, but not handed over" |
| 26 | review 2, B4 | A rule's allow whose record raised after changing the row was answered as a deny and left on record as an allow. | that record is a transaction |
| 27 | review 2, B5 (old) | `add_rule` raised `RecursionError` for a deeply nested subject. | refused as a bad rule |
| 28 | review 2, T1–T5, L1–L3 | The set of "owed" revocations I had first written: `close()` forgot one whose commit failed (**High**: the token worked after reopen); ids that were no attached agent leaked into it and made `close()` fail for good, or rewrite a spawned agent's row; a quarantined hub could never close; `close()` raised for an unconfirmed stop before storing; a repeated revocation cancelled the one still owed. | the set is gone. The registry of §5 Q02 has nothing to forget, leak or cancel |
| 29 | review 2, T6 | A launch token that could not be checked because the read answered "no such agent" gave a 500. | refused: 401 |
| 30 | review 2, sanitize A | The hub-token pattern matched exactly 43 characters, so `aroom_` and a few characters written in front of a real token used the match up and left the token's own characters (**High**). | the whole run of token characters goes |
| 31 | review 2, sanitize B, E, F | A `Bearer` value stopped at `%`; PGP key blocks and key labels with a digit; `ASIA`, `xapp-`, `xoxe-`, a JWE with an empty segment. | all recognized; §8 names the prefixes exactly |
| 32 | review 2, sanitize C, D (D a regression) | The usage-label exception let a number under `api_token` through; and a redaction swallowed the rest of a path or URL, so the approver saw `cp ./notes.txt /tmp/[REDACTED]` for a command that went on to `/../.ssh/authorized_keys`. | a usage label ends in what is counted; a redaction ends at `/`, `=` and a space |
| 33 | review 2, L4 | `start_agent` returned normally although its launch had been fenced during its last await. | it raises |
| 34 | review 2, D1 | A turn's delivery mark that failed part-way left the first messages `delivered`: never offered again, though the launch that took them was stopped at once. | the mark is one transaction |
| 35 | review 3, T1 | A *replaced* attach token worked again after a normal close and reopen: `close()` reconciled by agent, and that agent still had a token in force, the new one. (**High**) | `close()` reconciles by token: every stored token that is not in force is removed |
| 36 | review 3, T2 (regression) | A write was judged by `cursor.rowcount`, which keeps its earlier value when storage skips the statement. An attached agent that was never stored got a token, and the id it was given was another agent's: the token authorized as that agent. (**High**) | a write is judged by the rows the connection changed |
| 37 | review 3, T5 | `revoke_attach_token` returned normally although nothing had been stored; a crash then brought the token back. | the row is read back, and the call raises unless it holds what was written |
| 38 | review 3, T6 | A `create_agent` that raised after its `INSERT` left a stored attached agent with a token nobody had been given. | the `INSERT` is a transaction |
| 39 | review 3, T7 | `close()` raised `sqlite3.DatabaseError` instead of `HubError` when it could not read the names of the agents it refuses to close for. | it names them by id then |
| 40 | review 3, sanitizer (probes; the reviewer was cut off) | The disclosures behind an SD-JWT (`~…~…`) stayed in the text; a number under `tokens: {api: N}` stayed, because `api` alone is a counter word. | `~` joins what is written together with a secret; a usage label needs two counter words |
| 41 | review 4, store S01 (old) | An `UPDATE` that storage skips column-wise still counts one changed row: an account reservation (an agent's state) and a spent turn credit were taken as stored when they were not. (**High**) | the four writes that carry authority are read back (`_holds`): a decision, an agent's state, a turn credit, an attach token |
| 42 | review 4, store S02 (old) | The record of a decision was judged by `cursor.rowcount`: an allow was handed over while its row stayed `pending`, and was later settled as denied. | the same read-back |
| 43 | review 4, store S03 (old) | A `COMMIT` that storage skipped was believed: grants were handed over, then `close()` discarded them and finished. (**High**) | a commit that returns with the transaction still open is a failed commit |
| 44 | review 4, store S04 | A file of 1 to 511 bytes in the database's place was taken for an empty database and filled, and SQLite deleted another database's journal or log lying beside it. | a file too short to be a database is refused, unopened |
| 45 | review 4, store S05 (regression) | A home path that is a plain file raised `FileExistsError`. | refused with the `HubError` it had before |
| 46 | review 4, sanitizer S1 (regression) | The private-key pass runs before the hub-token pass and took the last `-` of a token that ends in one and is followed by `----BEGIN … PRIVATE KEY-----`; 42 of the token's 43 characters stayed. Contrived (one token in 64 ends in `-`), but it is the hub's own credential. | a token run whose last characters an earlier pass took is removed too |
| 47 | review 4, sanitizer S2 (regression) | `xapp-` was taken wherever it stood, so `sandboxapp-production` and `fluxapp-backend-team` were read as Slack app tokens: rooms, agents and MCP tools so named were refused, and a path in an approval request was cut. | `xapp-` needs a boundary, like `sk-` |
| 48 | review 4, sanitizer S4 | ARCHITECTURE §7 stated the key vocabulary and the reach of a redaction differently from the code (`authentication`, `client`, `priv`, `~`). | the document |

"Old" in rows 41–43: the reviewer reproduced them at `23b5239` as well, and the statements they
are in date from round 2. They are the same theme as row 36: "SQLite returned without an error"
was taken for "it was written".

Decided, not changed:

- **A remembered rule outlives an answer that was not handed over** (broker finder B4). The human
  chose "allow and remember"; the launch was fenced before it was told. The request is recorded
  `expired`, the rule stays, and the agent's next launch is allowed that action by the rule.
  ARCHITECTURE §9 now says so: a remembered rule is the human's standing decision. A deny added
  later still overrides it.
- **`pin` is not a secret name** (sanitize finder B5, one of ten). Nor are `key`, `signature`,
  `dsn`. They are ordinary names far more often; a value under them is judged by its shape.
- **A fenced launch whose record could not be written shows its old state** until the human
  stops it again (lifecycle probe; limit 4 of round 2, sharpened in §10). It has no token,
  receives nothing and keeps its account reserved; only the stored state is stale.
- **A database whose schema is exactly this version's is opened whatever its rows are** (review
  2, database, "seen"): tables with swapped root pages, rows that violate the checks, another
  text encoding. The contract compares the schema, not the content. Likewise a file with no
  tables and schema number 0 is empty to the hub, whatever else its header says, and is filled
  (review 4, store, "observed"); there is nothing in it to lose.
- **Reads that lie** (review 3, T3 and T4, both rated high by the reviewer). If storage answers a
  *read* wrongly without an error (the reproductions use an authorizer that returns NULL for a
  column), a start loads no attach tokens and its close then removes the ones the table holds
  (T4), and a close is told there is nothing left to store (T3). Writes that carry authority are
  now read back (rows 36, 37, 41–43), but a hub that cannot believe its reads cannot check
  anything; the remedy would be an integrity check at start, which I did not add. ARCHITECTURE §7
  states it as a `shortcut:`. **Both reproductions still print `REPRODUCED`.**
- **`Bearer` in URL-encoded text** (review 4, sanitizer S3, a regression against `23b5239`). `+`
  and `%XX` are both the space after `Bearer` and part of its value, so a URL that merely
  mentions it (`?q=bearer+token+expired+401`) is redacted up to the next `&`, `?` or `#`: the
  approver sees `https://www.google.com/search?q=[REDACTED]`. Too much is hidden, never too
  little; the redaction is visible and such a subject cannot be remembered as a rule. The fix is
  a value class per separator, one more mechanism in the pattern this round was meant to
  simplify. Stated as a `shortcut:` in `sanitize.py` and ARCHITECTURE §7. **Its reproduction
  still prints `REPRODUCED`.**
- **A home path that is a dangling symbolic link** raises `FileExistsError`, not the hub's own
  error (review 4, store, "observed"; the same before this round). Nothing is opened or made.

## 7. Independent analysis: what ran, and what did not

Stated as it happened, because round 2's limit 14 was exactly this.

- **Before the corrections**, five finders were set on the audited code (`ac2ace2`, which is
  `81b08ce` plus the audit files), one per area. Each had to produce a script that reproduces
  what it claims. **Three completed**: broker (4 findings), tokens (3), sanitizer (6). The
  lifecycle finder was cut off by a usage limit after about fifty minutes and returned nothing,
  but had saved four probes, which I ran (rows 17–19). The delivery finder never started. The
  planned second stage, in which a sceptic re-runs each claim, did not run; I re-ran every
  reproduction myself against the old and the new code.
- **Review 1**, of the first version of the corrections (`380a4fd`): six reviewers. The same
  usage limit cut **all six** off, two (database, broker) after about fifteen minutes, four
  before they started. The two had saved probes; I ran those (rows 12–16).
- **Review 2**, of `23b5239`: six reviewers, **all six completed** (database, broker, tokens,
  sanitizer, lifecycle, delivery), with instructions to save each finding the moment it is
  confirmed. 26 findings, three of them duplicates across lenses: rows 21–34. What they report
  as having held up is in §11.
- **Review 3**, of `ae7789f`, only the fixes made after review 2: three reviewers (tokens,
  sanitizer, store). **One completed**: tokens, 7 findings (rows 35–39 and the two under
  "decided, not changed"), and a matrix of 15,972 scenarios that held. The usage limit cut the
  other two off. The sanitizer reviewer had saved probes, which I ran (row 40); the store
  reviewer had saved nothing.
- **Review 4**, of `e8a631a`: the two lenses review 3 lost, sanitizer and store. **Both
  completed**: 9 findings (rows 41–48, and S3 under "decided, not changed"). What they report as
  having held up is in §11.
- **Not reviewed by anyone but me:** the corrections for review 4's findings, which are the last
  two commits of code (`1d5315b`, `1fbd5da`): the read-back of four writes, the commit
  check, the short-file rule, the token-tail rule and the `xapp-` boundary. Nor did reviews 3
  and 4 have a lifecycle or a broker lens, so the corrections of rows 18, 24–27 and 33 were
  re-attacked only where the tokens and store lenses reach them.

So: every area had one complete independent pass over the new code (review 2); the token,
sanitizer and storage fixes that followed had a second; the fixes that followed *that* had none.
Each pass over my fixes found defects in the fixes, the last one included, and I have no evidence
that the sequence has ended.

The finders and reviewers left 62 reproduction scripts, one or more per finding. Run unchanged
against the final revision, 43 print `NOT REPRODUCED`, 6 still print `REPRODUCED` (all six
belong to items under "decided, not changed" in §6), and 13 end in an exception instead of a verdict; §11
says which and why.

## 8. The redaction, as it now works

**Shapes.** `scrub()` applies one pattern per kind of shape, in this order, each to what the ones
before it left:

1. private key blocks (PEM, also PGP), to their END line, or to the next key or the end of the text;
2. `Bearer <value>` in any letter case, the space also written `+` or as a URL escape, no
   boundary; a value that itself ends in `Bearer` takes the next value too;
3. the hub's own tokens: `aroom_` and 43 or more token characters, the whole run, no boundary;
   also a run whose last characters pass 1 or 2 took for the beginning of their own shape;
4. JWTs and JWEs, from the first `eyJ` of a run of base64url characters;
5. the one-word keys: `sk-…` and `xapp-…` (at a boundary), `gh?_…`, `github_pat_…`,
   `AKIA…`/`ASIA…`, `AIza…`, `xox?-…`;
6. half characters (lone surrogates).

Three rules make the order sufficient. What a pass removes ends in `]`, so what stood behind it
begins at a boundary for the next pass. What is written together with a secret is redacted with
it (`_REST`: letters and digits with only `_`, `-`, `.` or `~` between them), so a redaction never
ends in the middle of the next secret; it does end at `/`, `=` and a space, so the rest of a
path, a URL or a command stays readable to whoever has to approve it. And the two shapes with a
space in them (1, 2) come before any pass that could take their first word and leave the rest.

`test_two_secrets_side_by_side_are_both_removed_in_either_order` checks every ordered pair of
20 shapes, with 35 separators (none, punctuation, white space, JSON and URL escapes, a
colour code) and 9 prefixes: 123,369 texts, and in none does any part of either secret survive.
(The same sweep with the 13 shapes I began with left parts in 24,179 of 52,095 texts on the
audited code.) `test_a_hub_token_is_removed_wherever_it_stands` puts 0 to 59 characters and
`aroom_` in front of a token; `test_what_is_ordinary_text_stays` holds the other direction.

**Key names.** A closed vocabulary, stated in `sanitize.py` and ARCHITECTURE §7. Anywhere in the
key's words run together: `token`, `secret`, `password`, `passwd`, `passphrase`, `passcode`,
`credential`, `creds`, `cookie`, `authorization`, `authentication`, `bearer`, `jwt`, and `…key`
after `api`, `private`, `priv`, `session`, `access`, `signing`, `ssh`, `encryption`, `master`,
`client`. As a word of
its own: `pwd`, `pass`, `pw`, `psk`, `otp`, `cred`; and `auth`, alone or at the end of a word.
**Policy choices, made explicit as the audit asked:** the short forms are ambiguous and are read
as secrets; `pin`, `key`, `signature` and `dsn` are not on the list.

**Numbers.** Under a secret-named key a number is redacted like text. The exception is a usage
count: a label of two or more counter words that ends in what is counted (`input_tokens`,
`max_tokens`, `token_count`, `token_usage`; not `api_token`, not `tokens`).

**Mapping keys.** A key with a known shape is redacted anywhere; under a secret-named key every
key is, unless it is itself a usage label.

Time: every pass is linear in the text. The existing timing test covers them, and §11 has what
was timed and at which revision.

## 9. Mutation evidence

`tests/remediation_mutations.py` changes one fragment of the source in memory and runs each of
the seven suites; a case is detected when a suite notices. Three things changed in the runner
itself, because the old rules would have made its result worthless here:

- A test in `tests/superseded.py` never counts as noticing. Those ten fail whatever the code does.
- The run begins with a **control**: nothing changed, every suite run once. If any suite fails by
  itself, the run stops. (I found this out the hard way: one broken test of mine made fifteen cases
  "detected" that were not. The control is the fix; the fifteen were re-run.)
- A fragment of `agent_room/schema.sql` is replaced in what the hub reads, as migration fragments
  were before.

The catalogue: round 2 had 177 cases. **37 are removed**: 36 with the code they mutated (the 24
SQL cases of migration 003; 11 cases in the upgrade functions, the file cleanup and the second
lock; R02f, replaced by the registry cases), and V01c (below). **140 are kept**, 17 of them with
their fragment updated to the code as it now reads. **91 are added** for this round:
D01–D12 and S01–S05 (the schema and the refusal), Q01–Q15 with suffixes (one or more per
correction), X01–X05 (what a stop reports), W01–W06 (the writes that are read back, and the commit
check), R17c. 231 in all.

**The full run**, at `1fbd5da`, `MUTATION_JOBS=3` on 4 cores, nothing else running, 232 cases
(V01c still among them):

```
-     unmutated       control   original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 0/52
232 cases: 228 detected, 4 survived, 0 could not run
```

**Four cases survived.** They are the most useful lines of the run:

- **X03** (a start that fails in quarantine does not cancel the close it scheduled). My test for it
  had stopped noticing: since `close()` stores what is owed before anything else, the leftover
  close fails on the closed connection before it reaches the lock, so the harm the test looked
  for no longer happens that way. The cancellation is still right (a close must not run on a hub
  that never came to be). The test now checks that the scheduled close was cancelled.
- **Q15i** (`close()` reconciles tokens by agent instead of by token). Since a replacement is read
  back, no path of the hub's own leaves an agent with one token in force and another stored, so
  my test for review 3's T1 no longer produced that state. The test now plants it directly.
- **Q02e** (`_unseat` without its reference check). My test offered `True` and `1.0`, which equal
  the id 1, but the agent with id 1 in that test was not the attached one. Now it is.
- **V01c** (the debit of a turn credit without its row count). Equivalent since the debit is read
  back (W03): no behaviour differs. Removed from the catalogue, with a comment where it was.

After those three test changes (commit `1b4e33c`, tests only; `git diff 1fbd5da 1b4e33c -- agent_room`
is empty), the three and three neighbours were run again:

```
-     unmutated       control   original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 0/52
X03   hub.py:438      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 1/52
Q15i  hub.py:1425     detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 1/52
Q02e  hub.py:721      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 1/52
W01   hub.py:728      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 1/52
W03   hub.py:999      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 1/52
Q02a  hub.py:723      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 1/26  remediation3 3/52
6 cases: 6 detected, 0 survived, 0 could not run
```

I did not repeat the full run after the test changes: the three tests only assert more than
before, so a case that was detected stays detected. That is an argument, not a measurement.

Every case is listed in Appendix A. In 3 cases (R16b, R07c, S05) one or more suites hung
under the mutation, which the runner counts as noticing after 60 seconds; each of them was also
noticed by a failing test in another suite, so none rests on a hang alone. 60 of the 232 are noticed only by this round's own suite
(`remediation3`), which is expected for corrections nothing earlier tested, and is also exactly
the kind of evidence that has not been enough three times: it shows that the test I wrote for a
correction fails without it, not that the correction is right.

The audit's own ten mutations (`tests/audit_mutations.py`, unchanged) are all detected, and its
three controls each fail exactly once (Appendix A). Its fragments still match the source exactly
once each, which constrained how some lines could be rewritten.

## 10. Remaining limitations

Numbered anew. Where one continues a limit of M1_REMEDIATION_2.md §10, that number is in brackets.

1. **No native CLI was involved.** [1] Event shapes, approval mappings, vendor sandboxes, the
   account inside Codex Desktop and macOS behaviour are for M2 and M5.
2. **No upgrade path.** A database of any earlier revision is refused. This is the decision of
   §3; it becomes a defect the day a database must survive a version.
3. **Independent review found more than thirty defects in this round's own code, and I have no
   reason to believe it found the last one.** [14] §7 says exactly what was and was not covered;
   the last corrections were reviewed by nobody but me. The pattern of the earlier rounds held
   again: each pass over my fixes found defects in the fixes. What is different this time is
   that four passes happened before the auditor's.
4. **The hub believes what storage answers when it reads** (§6, "reads that lie"). A storage
   layer that returns wrong answers without an error can make a start drop every attach token.
   Two reviewer reproductions of this still succeed.
5. **Production code did not get shorter** (§2).
6. **A revocation that could not be stored is lost if the process dies before its next close.**
   [5a] The running hub keeps the token dead and `close()` stores it or refuses to finish; a
   crash in between brings the stored token back. Closing that needs a second place to record it.
7. **A quarantined hub that never gets its storage back can store nothing.** [6] It grants
   nothing more. If something is still owed (a revocation, the record of an allow that was not
   handed over), `close()` raises until storage works again; if it never does, the process has to
   be ended and limit 6 applies.
8. **A fenced launch whose record could not be written shows its old state.** [4] It is fenced
   and stopped in memory and its account stays reserved, but the database may still say `idle`
   until the human stops it again. Nothing retries by itself.
9. **A storage failure while recording an event or a delivery ends that launch.** [5] New this
   round: a turn that was accepted but could not be recorded returns its credit and is offered
   again at the next human start, so the CLI may see it twice (at-least-once).
10. **A credit reserved for a turn that is being sent when the process dies is not returned**,
   [5c] nor one whose refund could not be stored. Both err on the side of the loop guard.
11. **An approval whose connection is dropped without a cancellation stays pending.** The MCP
   layer does not treat a disconnect as a cancellation, so the hub does not learn of it. If the
   human then allows it, the decision is recorded and, with "remember", its rule is stored; the
   answer reaches nobody. Seen by the broker finder; not changed.
12. **A remembered rule is a standing decision**, also when the answer it came with was not
    handed over (§6).
13. **Redaction by shape is a known-pattern list.** [10] An unknown format in free text is not
    caught. Named gaps: an `sk-` or `xapp-` key written directly after a letter or a digit; a URL with a
    password in it (`scheme://user:password@host`); an AWS secret access key (no prefix);
    anything encoded or split on purpose.
14. **What is written together with a secret goes with it**, up to the next `/`, `=` or space.
    A request whose subject was redacted can be allowed once and never remembered, so
    over-redaction costs prompts, not safety; and the human always sees that something was removed.
    The known bad case: a URL that mentions `bearer` in URL-encoded text loses the rest of its
    query (§6, S3), which is exactly what the approver needed to read.
15. **The key vocabulary is closed.** A secret under a name that is not on it (`pin`, `dsn`, a
    vendor's own word) is kept unless it has a known shape. Adding a name is one word and one
    line in a test.
16. **The schema is compared, not the content.** A database with exactly this schema is opened
    whatever its rows hold, and a file without tables and with schema number 0 is filled.
17. **The protected-path check is literal.** [9] Unchanged.
18. **The hard deny covers the whole home**, and the design puts agent worktrees inside it. [2]
    Open for M4, unchanged.
19. **Confirming a stop after a crash is the human's word.** [3] Unchanged.
20. **A turn the CLI refused is not retried by a timer.** [5d] Unchanged.
21. **Reading peers' reasoning costs turn credits.** [5e] Unchanged.
22. **The directory lock (`flock` on a directory) is untested on macOS.** [12] It is now the only
    lock.
23. **A refused home is not left entirely alone**: the directory's permissions are made private,
    and SQLite may rebuild the `-shm` index of a log that holds pages. A database after `ANALYZE`
    is refused, because its schema table is no longer exactly this version's. A home path that
    is a dangling symbolic link raises `FileExistsError` instead of the hub's own error.
24. **The mutation run counts a hang as detection**, and under load a timing-sensitive test can
    fail for no other reason. [16] The run in §9 used three jobs on four cores with nothing else
    running; a case noticed by a single test was not re-run alone.
    New: the run begins with an unmutated control and stops if any suite fails by itself.
25. **`tests/superseded.py` is a list I maintain.** It makes ten failures expected. The runner
    exits non-zero if anything else fails or if one of the ten passes, but the list itself is my
    claim; §4.1 and §11 give the auditor what is needed to check it.

Round 2's limits 7, 11, 18, 19 and 20 are removed with migration, closed, or carried above.
Its limits 13 (the server keeps denying during shutdown by polling) and 17 (a whole number is the
only reference; now also one SQLite can hold) are unchanged.

## 11. How to re-verify

From the repository root, each separately:

```sh
uv run --locked python -m unittest discover -s tests -t .
uv run --locked python -m unittest -v tests.audit_m1
uv run --locked python -m unittest -v tests.remediation_m1
uv run --locked python -m unittest -v tests.reverification_m1     # 2 errors: superseded
uv run --locked python -m unittest -v tests.remediation2_m1
uv run --locked python -m unittest -v tests.audit_m1_round2       # 8 errors: superseded
uv run --locked python -m unittest -v tests.remediation3_m1
uv run --locked python -m tests.superseded                        # exit 0 iff exactly those ten do not pass
uv run --locked python -m tests.audit_mutations
MUTATION_JOBS=2 uv run --locked python -m tests.remediation_mutations
git diff aefe4bd -- AUDIT_M1.md tests/audit_m1.py tests/audit_mutations.py
git diff a36a496 -- M1_REVERIFICATION.md
git diff a710b22 -- M1_REVERIFICATION_2.md tests/audit_m1_round2.py
sed -n '/^```python$/,/^```$/p' M1_REVERIFICATION.md | sed '1d;$d' | cmp - tests/reverification_m1.py
```

The last four print nothing. Single mutation cases can be named, for example
`... -m tests.remediation_mutations Q01a D07 Q15i`.

**The ten superseded tests, reaching the hub.** In a scratch copy, with their fixtures put back
where they look for them and nothing else changed:

```sh
git worktree add --detach /tmp/ar-superseded HEAD && cd /tmp/ar-superseded
mkdir agent_room/migrations && cp tests/legacy_schemas/*.sql agent_room/migrations/
uv run --locked python -m unittest tests.reverification_m1.Recheck.test_r11_upgrade_path \
    tests.reverification_m1.Recheck.test_r15_upgrade_metadata tests.audit_m1_round2.Upgrade
```

Ten tests, ten that do not pass: nine with `HubError: … is not a database this version of Agent
Room can open: it has schema 1` (or `2`) `, and this version opens schema 4 only`, and
`test_q12_interrupted_checkpoint` with `AssertionError: 1 != 47`.

**The reviewers' reproductions.** 62 scripts, written by the finders and reviewers into this
session's scratch directory, each made to end in `REPRODUCED` or `NOT REPRODUCED`. They are not in
the repository: they are other parties' work against intermediate commits, some reach into
private attributes that no longer exist, and I did not want to commit a second, unowned test
suite. Run unchanged against `1b4e33c`:

| Ends in | Scripts | Which |
|---|---|---|
| `NOT REPRODUCED` | 43 | |
| `REPRODUCED` | 6 | all under "decided, not changed" in §6: the remembered rule that outlives its answer; the fenced launch whose record was never written; `pin`; T3 and T4 (reads that lie); S3 (`bearer+…` in a URL) |
| an exception | 13 | below |

The 13. **Seven** (review 2: tokens T1–T5, and the lifecycle lens's duplicates of T1 and T2) read
`hub._revoked`, the set that §6 row 28 removed. **Two** (review 2, delivery) call `start_agent`
under their fault, and that call now raises (row 33). For the five token scripts and the two
delivery scripts I made adapted copies, in which the removed set is not read and the raising
start is caught: all seven print `NOT REPRODUCED`. The two lifecycle duplicates I did not adapt.
**Four** (review 3 T1; review 4 S01, S02, S03) stop at the error their own correction raises:
`IntegrityError: the attach token on record is not the one that was written`, `agent a failed to
start (IntegrityError)`, `request 1 is no longer pending`, `OperationalError: the commit did not
end its transaction`. The write that the script makes storage skip is now noticed, so the state
it was written to show is not reached. I did not rewrite those to go on past the error.

Every finding has a counterpart in `tests/remediation3_m1.py`. The auditor's own probes are the
independent evidence; mine and the reviewers' are not.

**What the completed reviews report as having held up.** Their statements, not re-run by me:

- review 2, tokens: 4,548 runs of every revoke/issue sequence up to length 3, under six storage
  faults, closed under seven, then closed cleanly and reopened: one broken invariant, T1.
  Bearer-header variants and wrong-endpoint tokens over HTTP: all 401.
- review 2, delivery: more than 4,000 seeds of 150 to 200 steps with whole-table faults: no
  hand-over without a spent credit, no live launch with an accepted but unrecorded turn, nothing
  stranded after restart and resume. Row-specific faults: only D1.
- review 2, sanitizer: 396,000 triples of shapes and separators: nothing left besides finding A
  and the stated `sk-` limit. 57 hostile inputs at three sizes: linear.
- review 2, database: the `CHECK` constraints against the two triggers they replace, for 16,335
  inserts and 108 updates: no difference.
- review 3, tokens: 15,972 scenarios (create/issue/revoke sequences × 33 faults × fault position
  × close variants × reopen): only the three "storage skips and reports success" faults
  produced violations (T2, T5, and the lying reads of T3/T4); every refusal, every
  `RAISE(ABORT/IGNORE/FAIL)` trigger and every transaction fault held.
- review 4, store: the whole API walked once per path at `e8a631a` and `23b5239`, transcripts
  identical but for the intended change; a child killed at each of the 133 statements of a first
  start and a full session, and at sampled VM steps: every home reopened; foreign logs, hot
  journals, garbage, directories and symbolic links as the database: refused, no byte changed
  but the stated `-shm` index.
- review 4, sanitizer: 600,000 random texts of one to four secrets with about 90 separators,
  compared with `23b5239`: the only leftovers were the stated `sk-` limit and S1. About 60
  hostile input families up to 800,000 characters: linear.

**Timing of the redaction**, at `1b4e33c`, on an idle machine. `scrub()` on 20 families of
hostile text at 50,000, 100,000 and 200,000 characters, best of three: `Bearer` followed by `+`
signs or by `%41` escapes, a chain of `Bearer` values, `bearer+word+…` in a URL, `aroom_` repeated,
one long token run, token runs of 42 characters, tokens ending in `-` followed by dashes, `eyJ`
repeated and with empty segments, repeated PEM and PGP BEGIN lines, a key followed by long runs
of `.`, of `._-a` and of `~a`, `xapp-` repeated with and without a boundary, `sandboxapp-` names,
`ASIA` repeated, `sk-` after escapes. Every family took between 0.2 and 14 ms at 200,000
characters, and four times the text cost between 3.3 and 4.4 times the time.

## Appendix A · Exact output

Code revision `1b4e33c`.

### environment

```
Linux 6.18.44-fc-v2771
uv 0.11.32 (x86_64-unknown-linux-gnu)
CPython 3.13.18 · SQLite 3.53.1
4
1b4e33cfad4ef019cd3fa3ec49122877a3ef3507
CPython 3.12.13 · SQLite 3.53.1
```

### unittest discover -s tests -t . (run 1)

```
Ran 18 tests
OK
```

### unittest discover -s tests -t . (run 2)

```
Ran 18 tests
OK
```

### unittest discover -s tests -t . (run 3)

```
Ran 18 tests
OK
```

### unittest discover -s tests -t . (-X dev -W error::ResourceWarning)

```
Ran 18 tests
OK
```

### unittest discover -s tests -t . (CPython 3.12)

```
Ran 18 tests
OK
```

### unittest tests.audit_m1 (run 1)

```
Ran 42 tests
OK
```

### unittest tests.audit_m1 (run 2)

```
Ran 42 tests
OK
```

### unittest tests.audit_m1 (run 3)

```
Ran 42 tests
OK
```

### unittest tests.audit_m1 (-X dev -W error::ResourceWarning)

```
Ran 42 tests
OK
```

### unittest tests.audit_m1 (CPython 3.12)

```
Ran 42 tests
OK
```

### unittest tests.remediation_m1 (run 1)

```
Ran 25 tests
OK
```

### unittest tests.remediation_m1 (run 2)

```
Ran 25 tests
OK
```

### unittest tests.remediation_m1 (run 3)

```
Ran 25 tests
OK
```

### unittest tests.remediation_m1 (-X dev -W error::ResourceWarning)

```
Ran 25 tests
OK
```

### unittest tests.remediation_m1 (CPython 3.12)

```
Ran 25 tests
OK
```

### unittest tests.reverification_m1 (run 1)

```
ERROR: test_r11_upgrade_path (tests.reverification_m1.Recheck.test_r11_upgrade_path)
ERROR: test_r15_upgrade_metadata (tests.reverification_m1.Recheck.test_r15_upgrade_metadata)
Ran 23 tests
FAILED (errors=2)
```

### unittest tests.reverification_m1 (run 2)

```
ERROR: test_r11_upgrade_path (tests.reverification_m1.Recheck.test_r11_upgrade_path)
ERROR: test_r15_upgrade_metadata (tests.reverification_m1.Recheck.test_r15_upgrade_metadata)
Ran 23 tests
FAILED (errors=2)
```

### unittest tests.reverification_m1 (run 3)

```
ERROR: test_r11_upgrade_path (tests.reverification_m1.Recheck.test_r11_upgrade_path)
ERROR: test_r15_upgrade_metadata (tests.reverification_m1.Recheck.test_r15_upgrade_metadata)
Ran 23 tests
FAILED (errors=2)
```

### unittest tests.reverification_m1 (-X dev -W error::ResourceWarning)

```
ERROR: test_r11_upgrade_path (tests.reverification_m1.Recheck.test_r11_upgrade_path)
ERROR: test_r15_upgrade_metadata (tests.reverification_m1.Recheck.test_r15_upgrade_metadata)
Ran 23 tests
FAILED (errors=2)
```

### unittest tests.reverification_m1 (CPython 3.12)

```
ERROR: test_r11_upgrade_path (tests.reverification_m1.Recheck.test_r11_upgrade_path)
ERROR: test_r15_upgrade_metadata (tests.reverification_m1.Recheck.test_r15_upgrade_metadata)
Ran 23 tests
FAILED (errors=2)
```

### unittest tests.remediation2_m1 (run 1)

```
Ran 56 tests
OK
```

### unittest tests.remediation2_m1 (run 2)

```
Ran 56 tests
OK
```

### unittest tests.remediation2_m1 (run 3)

```
Ran 56 tests
OK
```

### unittest tests.remediation2_m1 (-X dev -W error::ResourceWarning)

```
Ran 56 tests
OK
```

### unittest tests.remediation2_m1 (CPython 3.12)

```
Ran 56 tests
OK
```

### unittest tests.audit_m1_round2 (run 1)

```
ERROR: test_c05_normal_upgrade (tests.audit_m1_round2.Upgrade.test_c05_normal_upgrade)
ERROR: test_c06_direct_upgrade_preserves_stop_reservation (tests.audit_m1_round2.Upgrade.test_c06_direct_upgrade_preserves_stop_reservation)
ERROR: test_q08_literal_query_must_not_turn_into_another_allow (tests.audit_m1_round2.Upgrade.test_q08_literal_query_must_not_turn_into_another_allow)
ERROR: test_q09_already_recovered_by_schema_two (tests.audit_m1_round2.Upgrade.test_q09_already_recovered_by_schema_two)
ERROR: test_q10_clean_structured_subject_before_free_text (tests.audit_m1_round2.Upgrade.test_q10_clean_structured_subject_before_free_text)
ERROR: test_q11_check_the_final_migrated_path (tests.audit_m1_round2.Upgrade.test_q11_check_the_final_migrated_path)
ERROR: test_q12_busy_checkpoint (tests.audit_m1_round2.Upgrade.test_q12_busy_checkpoint)
ERROR: test_q12_interrupted_checkpoint (tests.audit_m1_round2.Upgrade.test_q12_interrupted_checkpoint)
Ran 26 tests
FAILED (errors=8)
```

### unittest tests.audit_m1_round2 (run 2)

```
ERROR: test_c05_normal_upgrade (tests.audit_m1_round2.Upgrade.test_c05_normal_upgrade)
ERROR: test_c06_direct_upgrade_preserves_stop_reservation (tests.audit_m1_round2.Upgrade.test_c06_direct_upgrade_preserves_stop_reservation)
ERROR: test_q08_literal_query_must_not_turn_into_another_allow (tests.audit_m1_round2.Upgrade.test_q08_literal_query_must_not_turn_into_another_allow)
ERROR: test_q09_already_recovered_by_schema_two (tests.audit_m1_round2.Upgrade.test_q09_already_recovered_by_schema_two)
ERROR: test_q10_clean_structured_subject_before_free_text (tests.audit_m1_round2.Upgrade.test_q10_clean_structured_subject_before_free_text)
ERROR: test_q11_check_the_final_migrated_path (tests.audit_m1_round2.Upgrade.test_q11_check_the_final_migrated_path)
ERROR: test_q12_busy_checkpoint (tests.audit_m1_round2.Upgrade.test_q12_busy_checkpoint)
ERROR: test_q12_interrupted_checkpoint (tests.audit_m1_round2.Upgrade.test_q12_interrupted_checkpoint)
Ran 26 tests
FAILED (errors=8)
```

### unittest tests.audit_m1_round2 (run 3)

```
ERROR: test_c05_normal_upgrade (tests.audit_m1_round2.Upgrade.test_c05_normal_upgrade)
ERROR: test_c06_direct_upgrade_preserves_stop_reservation (tests.audit_m1_round2.Upgrade.test_c06_direct_upgrade_preserves_stop_reservation)
ERROR: test_q08_literal_query_must_not_turn_into_another_allow (tests.audit_m1_round2.Upgrade.test_q08_literal_query_must_not_turn_into_another_allow)
ERROR: test_q09_already_recovered_by_schema_two (tests.audit_m1_round2.Upgrade.test_q09_already_recovered_by_schema_two)
ERROR: test_q10_clean_structured_subject_before_free_text (tests.audit_m1_round2.Upgrade.test_q10_clean_structured_subject_before_free_text)
ERROR: test_q11_check_the_final_migrated_path (tests.audit_m1_round2.Upgrade.test_q11_check_the_final_migrated_path)
ERROR: test_q12_busy_checkpoint (tests.audit_m1_round2.Upgrade.test_q12_busy_checkpoint)
ERROR: test_q12_interrupted_checkpoint (tests.audit_m1_round2.Upgrade.test_q12_interrupted_checkpoint)
Ran 26 tests
FAILED (errors=8)
```

### unittest tests.audit_m1_round2 (-X dev -W error::ResourceWarning)

```
ERROR: test_c05_normal_upgrade (tests.audit_m1_round2.Upgrade.test_c05_normal_upgrade)
ERROR: test_c06_direct_upgrade_preserves_stop_reservation (tests.audit_m1_round2.Upgrade.test_c06_direct_upgrade_preserves_stop_reservation)
ERROR: test_q08_literal_query_must_not_turn_into_another_allow (tests.audit_m1_round2.Upgrade.test_q08_literal_query_must_not_turn_into_another_allow)
ERROR: test_q09_already_recovered_by_schema_two (tests.audit_m1_round2.Upgrade.test_q09_already_recovered_by_schema_two)
ERROR: test_q10_clean_structured_subject_before_free_text (tests.audit_m1_round2.Upgrade.test_q10_clean_structured_subject_before_free_text)
ERROR: test_q11_check_the_final_migrated_path (tests.audit_m1_round2.Upgrade.test_q11_check_the_final_migrated_path)
ERROR: test_q12_busy_checkpoint (tests.audit_m1_round2.Upgrade.test_q12_busy_checkpoint)
ERROR: test_q12_interrupted_checkpoint (tests.audit_m1_round2.Upgrade.test_q12_interrupted_checkpoint)
Ran 26 tests
FAILED (errors=8)
```

### unittest tests.audit_m1_round2 (CPython 3.12)

```
ERROR: test_c05_normal_upgrade (tests.audit_m1_round2.Upgrade.test_c05_normal_upgrade)
ERROR: test_c06_direct_upgrade_preserves_stop_reservation (tests.audit_m1_round2.Upgrade.test_c06_direct_upgrade_preserves_stop_reservation)
ERROR: test_q08_literal_query_must_not_turn_into_another_allow (tests.audit_m1_round2.Upgrade.test_q08_literal_query_must_not_turn_into_another_allow)
ERROR: test_q09_already_recovered_by_schema_two (tests.audit_m1_round2.Upgrade.test_q09_already_recovered_by_schema_two)
ERROR: test_q10_clean_structured_subject_before_free_text (tests.audit_m1_round2.Upgrade.test_q10_clean_structured_subject_before_free_text)
ERROR: test_q11_check_the_final_migrated_path (tests.audit_m1_round2.Upgrade.test_q11_check_the_final_migrated_path)
ERROR: test_q12_busy_checkpoint (tests.audit_m1_round2.Upgrade.test_q12_busy_checkpoint)
ERROR: test_q12_interrupted_checkpoint (tests.audit_m1_round2.Upgrade.test_q12_interrupted_checkpoint)
Ran 26 tests
FAILED (errors=8)
```

### unittest tests.remediation3_m1 (run 1)

```
Ran 52 tests
OK
```

### unittest tests.remediation3_m1 (run 2)

```
Ran 52 tests
OK
```

### unittest tests.remediation3_m1 (run 3)

```
Ran 52 tests
OK
```

### unittest tests.remediation3_m1 (-X dev -W error::ResourceWarning)

```
Ran 52 tests
OK
```

### unittest tests.remediation3_m1 (CPython 3.12)

```
Ran 52 tests
OK
```

### tests.superseded

```
tests.audit_m1: 42 run, 42 passed, 0 superseded
tests.reverification_m1: 23 run, 21 passed, 2 superseded
  superseded tests.reverification_m1.Recheck.test_r11_upgrade_path
  superseded tests.reverification_m1.Recheck.test_r15_upgrade_metadata
tests.audit_m1_round2: 26 run, 18 passed, 8 superseded
  superseded tests.audit_m1_round2.Upgrade.test_c05_normal_upgrade
  superseded tests.audit_m1_round2.Upgrade.test_c06_direct_upgrade_preserves_stop_reservation
  superseded tests.audit_m1_round2.Upgrade.test_q08_literal_query_must_not_turn_into_another_allow
  superseded tests.audit_m1_round2.Upgrade.test_q09_already_recovered_by_schema_two
  superseded tests.audit_m1_round2.Upgrade.test_q10_clean_structured_subject_before_free_text
  superseded tests.audit_m1_round2.Upgrade.test_q11_check_the_final_migrated_path
  superseded tests.audit_m1_round2.Upgrade.test_q12_busy_checkpoint
  superseded tests.audit_m1_round2.Upgrade.test_q12_interrupted_checkpoint
exit 0
```

### tests.superseded (CPython 3.12)

```
tests.audit_m1: 42 run, 42 passed, 0 superseded
tests.reverification_m1: 23 run, 21 passed, 2 superseded
tests.audit_m1_round2: 26 run, 18 passed, 8 superseded
```

### independent files unchanged

Bytes of `git diff` against the auditor's commits (`aefe4bd`, `a36a496`, `a710b22`), then the `cmp` of the report's Python block:

```
0
0
0
cmp exit 0
5ce32b1fd70fa7fae66a5771ef0ce6073c2592dd98178a0464680ed74bf8c905  tests/reverification_m1.py
```

### tests.audit_mutations

```
Executing <Task pending name='Task-116' coro=<Restart.test_crash_leaves_consistent_state_and_nothing_restarts() running at /home/user/agent-room/tests/test_hub.py:222> wait_for=<Future pending cb=[Task.task_wakeup()] created at /usr/local/lib/python3.13/asyncio/base_events.py:460> cb=[_run_until_complete_cb() at /usr/local/lib/python3.13/asyncio/base_events.py:181] created at /usr/local/lib/python3.13/asyncio/runners.py:101> took 0.540 seconds
M1 hub.py:265 18 ran 13 failed
  tests.test_e2e.EndToEnd.test_approval_blocks_until_the_human_decides agent_room.hub.HubError: native permission enforcement not verified: unexpected settings
  tests.test_e2e.EndToEnd.test_attached_codex_desktop_session agent_room.hub.HubError: native permission enforcement not verified: unexpected settings
  tests.test_e2e.EndToEnd.test_two_agents_converse agent_room.hub.HubError: native permission enforcement not verified: unexpected settings
  tests.test_hub.AccountLocks.test_explicit_binding_to_the_locked_profile_only agent_room.hub.HubError: native permission enforcement not verified: unexpected settings
  tests.test_hub.FailClosed.test_broker_errors_and_bad_input_deny agent_room.hub.HubError: native permission enforcement not verified: unexpected settings
  tests.test_hub.FailClosed.test_protected_paths_are_denied_without_asking agent_room.hub.HubError: native permission enforcement not verified: unexpected settings
  tests.test_hub.FailClosed.test_shutdown_denies_pending_requests agent_room.hub.HubError: native permission enforcement not verified: unexpected settings
  tests.test_hub.FailClosed.test_violation_at_runtime_stops_the_agent agent_room.hub.HubError: native permission enforcement not verified: unexpected settings
  tests.test_hub.Persistence.test_nothing_secret_or_raw_reaches_the_database agent_room.hub.HubError: native permission enforcement not verified: unexpected settings
  tests.test_hub.Restart.test_crash_leaves_consistent_state_and_nothing_restarts agent_room.hub.HubError: native permission enforcement not verified: unexpected settings
  tests.test_hub.Routing.test_envelope_cannot_be_forged agent_room.hub.HubError: native permission enforcement not verified: unexpected settings
  tests.test_hub.Routing.test_human_steers_a_running_turn_and_peers_wait agent_room.hub.HubError: native permission enforcement not verified: unexpected settings
  tests.test_hub.Routing.test_loop_guard_pauses_agent_ping_pong agent_room.hub.HubError: native permission enforcement not verified: unexpected settings
Executing <Task pending name='Task-230' coro=<Restart.test_crash_leaves_consistent_state_and_nothing_restarts() running at /home/user/agent-room/tests/test_hub.py:222> wait_for=<Future pending cb=[Task.task_wakeup()] created at /usr/local/lib/python3.13/asyncio/base_events.py:460> cb=[_run_until_complete_cb() at /usr/local/lib/python3.13/asyncio/base_events.py:181] created at /usr/local/lib/python3.13/asyncio/runners.py:101> took 0.516 seconds
M2 hub.py:1230 18 ran 1 failed
  tests.test_e2e.EndToEnd.test_approval_blocks_until_the_human_decides + {'behavior': 'allow', 'updatedInput': {'command': 'rm -rf build'}}
Executing <Task pending name='Task-231' coro=<Restart.test_crash_leaves_consistent_state_and_nothing_restarts() running at /home/user/agent-room/tests/test_hub.py:222> wait_for=<Future pending cb=[Task.task_wakeup()] created at /usr/local/lib/python3.13/asyncio/base_events.py:460> cb=[_run_until_complete_cb() at /usr/local/lib/python3.13/asyncio/base_events.py:181] created at /usr/local/lib/python3.13/asyncio/runners.py:101> took 0.503 seconds
M3 hub.py:398 18 ran 2 failed
  tests.test_e2e.EndToEnd.test_two_agents_converse AssertionError: condition not met in time
  tests.test_hub.Routing.test_envelope_cannot_be_forged AssertionError: Regex didn't match: '^<room-message id="m_\\d+" from="b" role="agent" at="[^"]+">$' not found in '<room-message id
storage: could not record a delivery to agent 1 (IntegrityError('a turn credit is not on record as spent'))
storage: could not record a delivery to agent 2 (IntegrityError('a turn credit is not on record as spent'))
Executing <Task pending name='Task-199' coro=<Restart.test_crash_leaves_consistent_state_and_nothing_restarts() running at /home/user/agent-room/tests/test_hub.py:222> wait_for=<Future pending cb=[Task.task_wakeup()] created at /usr/local/lib/python3.13/asyncio/base_events.py:460> cb=[_run_until_complete_cb() at /usr/local/lib/python3.13/asyncio/base_events.py:181] created at /usr/local/lib/python3.13/asyncio/runners.py:101> took 0.571 seconds
storage: could not record a delivery to agent 1 (IntegrityError('a turn credit is not on record as spent'))
storage: could not record a delivery to agent 1 (IntegrityError('a turn credit is not on record as spent'))
storage: could not record a delivery to agent 2 (IntegrityError('a turn credit is not on record as spent'))
M4 hub.py:998 18 ran 6 failed
  tests.test_e2e.EndToEnd.test_attached_codex_desktop_session AssertionError: condition not met in time
  tests.test_e2e.EndToEnd.test_two_agents_converse AssertionError: condition not met in time
  tests.test_hub.Routing.test_human_steers_a_running_turn_and_peers_wait AssertionError: condition not met in time
  tests.test_hub.Routing.test_loop_guard_pauses_agent_ping_pong AssertionError: condition not met in time
  tests.test_hub.Reasoning.test_structured_record_is_validated_and_stored sqlite3.IntegrityError: a turn credit is not on record as spent
  tests.test_hub.Routing.test_envelope_cannot_be_forged IndexError: list index out of range
Executing <Task pending name='Task-254' coro=<Restart.test_crash_leaves_consistent_state_and_nothing_restarts() running at /home/user/agent-room/tests/test_hub.py:222> wait_for=<Future pending cb=[Task.task_wakeup()] created at /usr/local/lib/python3.13/asyncio/base_events.py:460> cb=[_run_until_complete_cb() at /usr/local/lib/python3.13/asyncio/base_events.py:181] created at /usr/local/lib/python3.13/asyncio/runners.py:101> took 0.511 seconds
M5 hub.py:431 18 ran 1 failed
  tests.test_hub.Restart.test_crash_leaves_consistent_state_and_nothing_restarts ?    ^^ +
Executing <Task pending name='Task-252' coro=<Restart.test_crash_leaves_consistent_state_and_nothing_restarts() running at /home/user/agent-room/tests/test_hub.py:222> wait_for=<Future pending cb=[Task.task_wakeup()] created at /usr/local/lib/python3.13/asyncio/base_events.py:460> cb=[_run_until_complete_cb() at /usr/local/lib/python3.13/asyncio/base_events.py:181] created at /usr/local/lib/python3.13/asyncio/runners.py:101> took 0.507 seconds
M6 sanitize.py:156 18 ran 1 failed
  tests.test_hub.Sanitizer.test_redacts_credentials_and_drops_raw_reasoning AssertionError: '[REDACTED]' != ['Checked tests.']
Executing <Task pending name='Task-252' coro=<Restart.test_crash_leaves_consistent_state_and_nothing_restarts() running at /home/user/agent-room/tests/test_hub.py:222> wait_for=<Future pending cb=[Task.task_wakeup()] created at /usr/local/lib/python3.13/asyncio/base_events.py:460> cb=[_run_until_complete_cb() at /usr/local/lib/python3.13/asyncio/base_events.py:181] created at /usr/local/lib/python3.13/asyncio/runners.py:101> took 0.542 seconds
M7 hub.py:632 18 ran 2 failed
  tests.test_e2e.EndToEnd.test_attached_codex_desktop_session agent_room.hub.HubError: codex agent(s)  have not been confirmed stopped; the account lock cannot change until they are
  tests.test_hub.AccountLocks.test_explicit_binding_to_the_locked_profile_only agent_room.hub.HubError: claude agent(s)  have not been confirmed stopped; the account lock cannot change until they are
Executing <Task pending name='Task-240' coro=<Restart.test_crash_leaves_consistent_state_and_nothing_restarts() running at /home/user/agent-room/tests/test_hub.py:222> wait_for=<Future pending cb=[Task.task_wakeup()] created at /usr/local/lib/python3.13/asyncio/base_events.py:460> cb=[_run_until_complete_cb() at /usr/local/lib/python3.13/asyncio/base_events.py:181] created at /usr/local/lib/python3.13/asyncio/runners.py:101> took 0.510 seconds
P1 server.py:112 18 ran 2 failed
  tests.test_e2e.EndToEnd.test_attached_codex_desktop_session AssertionError: 403 != 401 : ('room', None)
  tests.test_hub.Restart.test_crash_leaves_consistent_state_and_nothing_restarts AssertionError: 403 != 401
control P1 http_identity 1 failed
Executing <Task pending name='Task-254' coro=<Restart.test_crash_leaves_consistent_state_and_nothing_restarts() running at /home/user/agent-room/tests/test_hub.py:222> wait_for=<Future pending cb=[Task.task_wakeup()] created at /usr/local/lib/python3.13/asyncio/base_events.py:460> cb=[_run_until_complete_cb() at /usr/local/lib/python3.13/asyncio/base_events.py:181] created at /usr/local/lib/python3.13/asyncio/runners.py:101> took 0.498 seconds
P2 hub.py:53 18 ran 1 failed
  tests.test_hub.Reasoning.test_structured_record_is_validated_and_stored + ['claim 2', 'claim 3', 'claim 4', 'claim 5', 'claim 6']
control P2 reasoning_and_redaction 1 failed
Executing <Task pending name='Task-213' coro=<Restart.test_crash_leaves_consistent_state_and_nothing_restarts() running at /home/user/agent-room/tests/test_hub.py:222> wait_for=<Future pending cb=[Task.task_wakeup()] created at /usr/local/lib/python3.13/asyncio/base_events.py:460> cb=[_run_until_complete_cb() at /usr/local/lib/python3.13/asyncio/base_events.py:181] created at /usr/local/lib/python3.13/asyncio/runners.py:101> took 0.526 seconds
P3 hub.py:966 18 ran 2 failed
  tests.test_e2e.EndToEnd.test_attached_codex_desktop_session + ['Hello desktop.', 'One more.']
  tests.test_hub.Restart.test_crash_leaves_consistent_state_and_nothing_restarts + ['first', 'second']
control P3 reopen_real_http 1 failed
exit 0
```

### tests.remediation_mutations (full run at 1fbd5da)

```
-     unmutated       control   original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 0/52
H01a  hub.py:1235     detected  original 0/18  audit 0/42  remediation 1/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 0/52
H01b  hub.py:1360     detected  original 0/18  audit 0/42  remediation 1/25  reverification 1/23  remediation2 1/56  audit2 0/26  remediation3 1/52
H02a  hub.py:1224     detected  original 2/18  audit 2/42  remediation 1/25  reverification 1/23  remediation2 4/56  audit2 1/26  remediation3 10/52
H02b  hub.py:135      detected  original 0/18  audit 0/42  remediation 1/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 0/52
H02c  hub.py:1231     detected  original 0/18  audit 1/42  remediation 0/25  reverification 1/23  remediation2 3/56  audit2 1/26  remediation3 0/52
H02d  hub.py:406      detected  original 0/18  audit 0/42  remediation 1/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 0/52
H02e  hub.py:612      detected  original 0/18  audit 0/42  remediation 1/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 0/52
H03a  hub.py:1222     detected  original 0/18  audit 1/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 0/52
H03b  hub.py:166      detected  original 0/18  audit 0/42  remediation 1/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 0/52
H03c  hub.py:219      detected  original 0/18  audit 1/42  remediation 1/25  reverification 0/23  remediation2 3/56  audit2 0/26  remediation3 0/52
H03d  hub.py:1341     detected  original 0/18  audit 1/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 0/52
H03e  server.py:77    detected  original 0/18  audit 0/42  remediation 1/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 0/52
H04a  hub.py:1346     detected  original 0/18  audit 1/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 0/52
H04b  hub.py:1353     detected  original 0/18  audit 0/42  remediation 1/25  reverification 1/23  remediation2 1/56  audit2 0/26  remediation3 1/52
H04c  hub.py:1291     detected  original 1/18  audit 1/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 0/52
H05a  hub.py:600      detected  original 0/18  audit 1/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 0/52
H05b  server.py:30    detected  original 0/18  audit 1/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 0/52
H05c  hub.py:894      detected  original 0/18  audit 0/42  remediation 1/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 0/52
H05d  hub.py:1257     detected  original 0/18  audit 0/42  remediation 1/25  reverification 0/23  remediation2 2/56  audit2 1/26  remediation3 1/52
XCMD  hub.py:179      detected  original 0/18  audit 0/42  remediation 1/25  reverification 0/23  remediation2 2/56  audit2 0/26  remediation3 0/52
H09a  hub.py:1350     detected  original 1/18  audit 1/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 0/52
H09b  hub.py:784      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 0/52
H09c  hub.py:130      detected  original 2/18  audit 1/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 0/52
H09d  hub.py:1390     detected  original 0/18  audit 1/42  remediation 0/25  reverification 0/23  remediation2 2/56  audit2 0/26  remediation3 0/52
H09e  hub.py:87       detected  original 0/18  audit 0/42  remediation 1/25  reverification 0/23  remediation2 2/56  audit2 0/26  remediation3 0/52
H09f  hub.py:916      detected  original 1/18  audit 1/42  remediation 0/25  reverification 0/23  remediation2 2/56  audit2 1/26  remediation3 1/52
H10a  hub.py:878      detected  original 0/18  audit 1/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 0/52
H10d  sanitize.py:160 detected  original 1/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 0/52
H10e  sanitize.py:152 detected  original 1/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 0/52
H10f  sanitize.py:89  detected  original 1/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 0/52
H06a  hub.py:775      detected  original 0/18  audit 1/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 1/26  remediation3 2/52
H06b  hub.py:763      detected  original 0/18  audit 0/42  remediation 1/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 0/52
H07a  hub.py:845      detected  original 0/18  audit 0/42  remediation 1/25  reverification 0/23  remediation2 4/56  audit2 1/26  remediation3 3/52
H07b  hub.py:631      detected  original 1/18  audit 3/42  remediation 1/25  reverification 1/23  remediation2 4/56  audit2 1/26  remediation3 1/52
H08a  hub.py:817      detected  original 2/18  audit 5/42  remediation 1/25  reverification 4/23  remediation2 3/56  audit2 3/26  remediation3 2/52
H08b  hub.py:818      detected  original 0/18  audit 1/42  remediation 1/25  reverification 2/23  remediation2 1/56  audit2 1/26  remediation3 1/52
M01a  hub.py:1415     detected  original 10/18  audit 28/42  remediation 14/25  reverification 13/23  remediation2 32/56  audit2 13/26  remediation3 18/52
M01b  server.py:128   detected  original 0/18  audit 0/42  remediation 1/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 0/52
M02   hub.py:316      detected  original 0/18  audit 0/42  remediation 1/25  reverification 0/23  remediation2 2/56  audit2 0/26  remediation3 3/52
T1    hub.py:259      detected  original 0/18  audit 0/42  remediation 1/25  reverification 1/23  remediation2 1/56  audit2 0/26  remediation3 0/52
T2    hub.py:876      detected  original 0/18  audit 0/42  remediation 1/25  reverification 1/23  remediation2 0/56  audit2 1/26  remediation3 0/52
M03   hub.py:952      detected  original 0/18  audit 0/42  remediation 1/25  reverification 0/23  remediation2 2/56  audit2 1/26  remediation3 2/52
M04a  hub.py:960      detected  original 8/18  audit 13/42  remediation 6/25  reverification 4/23  remediation2 16/56  audit2 5/26  remediation3 6/52
M04b  hub.py:1111     detected  original 0/18  audit 1/42  remediation 1/25  reverification 1/23  remediation2 6/56  audit2 1/26  remediation3 1/52
M04c  hub.py:1111     detected  original 0/18  audit 0/42  remediation 1/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 0/52
M04d  hub.py:1095     detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 0/52
M05a  hub.py:1153     detected  original 0/18  audit 1/42  remediation 1/25  reverification 1/23  remediation2 4/56  audit2 1/26  remediation3 0/52
M05b  hub.py:959      detected  original 0/18  audit 1/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 0/52
M06   hub.py:305      detected  original 0/18  audit 1/42  remediation 1/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 0/52
L01   hub.py:942      detected  original 0/18  audit 1/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 0/52
L02   hub.py:280      detected  original 0/18  audit 1/42  remediation 1/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 0/52
L03   hub.py:666      detected  original 0/18  audit 0/42  remediation 1/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 0/52
R01a  hub.py:460      detected  original 0/18  audit 0/42  remediation 0/25  reverification 1/23  remediation2 2/56  audit2 1/26  remediation3 4/52
R01b  hub.py:469      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 1/26  remediation3 3/52
R01c  hub.py:694      detected  original 0/18  audit 1/42  remediation 0/25  reverification 0/23  remediation2 2/56  audit2 0/26  remediation3 8/52
R01d  hub.py:887      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 0/52
R01e  hub.py:1079     detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 0/52
R01f  hub.py:1140     detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 2/56  audit2 0/26  remediation3 0/52
R17a  hub.py:1268     detected  original 0/18  audit 0/42  remediation 0/25  reverification 1/23  remediation2 1/56  audit2 1/26  remediation3 2/52
R02a  hub.py:519      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 3/56  audit2 1/26  remediation3 4/52
R02b  hub.py:1251     detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 1/26  remediation3 3/52
R02c  hub.py:906      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 0/52
R02d  hub.py:1304     detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 3/52
R02e  hub.py:1293     detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 2/56  audit2 0/26  remediation3 7/52
R02g  sanitize.py:83  detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 0/52
R14a  hub.py:753      detected  original 0/18  audit 0/42  remediation 0/25  reverification 1/23  remediation2 0/56  audit2 0/26  remediation3 1/52
R14b  hub.py:760      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 0/52
R03a  hub.py:1439     detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 2/56  audit2 0/26  remediation3 1/52
R03b  hub.py:645      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 2/56  audit2 0/26  remediation3 0/52
R03c  hub.py:737      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 3/56  audit2 0/26  remediation3 0/52
R03d  hub.py:754      detected  original 1/18  audit 3/42  remediation 1/25  reverification 1/23  remediation2 5/56  audit2 2/26  remediation3 1/52
R03e  hub.py:117      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 2/56  audit2 0/26  remediation3 0/52
R03g  hub.py:840      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 2/56  audit2 0/26  remediation3 0/52
R03h  hub.py:1419     detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 2/56  audit2 0/26  remediation3 0/52
R16a  hub.py:836      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 0/52
R16b  hub.py:1063     detected  original 3/18  audit 3/42  remediation hung  reverification 3/23  remediation2 hung  audit2 3/26  remediation3 3/52
R16c  hub.py:1061     detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 3/56  audit2 1/26  remediation3 4/52
R16d  hub.py:1254     detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 1/26  remediation3 0/52
M01c  server.py:125   detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 0/52
R08a  hub.py:180      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 0/52
R08b  hub.py:179      detected  original 0/18  audit 0/42  remediation 0/25  reverification 1/23  remediation2 3/56  audit2 0/26  remediation3 0/52
R09   hub.py:164      detected  original 0/18  audit 0/42  remediation 0/25  reverification 1/23  remediation2 2/56  audit2 0/26  remediation3 0/52
R10a  hub.py:257      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 0/52
R10b  hub.py:258      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 0/52
R13a  hub.py:944      detected  original 0/18  audit 0/42  remediation 0/25  reverification 1/23  remediation2 2/56  audit2 1/26  remediation3 0/52
R13b  hub.py:1128     detected  original 0/18  audit 0/42  remediation 0/25  reverification 1/23  remediation2 2/56  audit2 1/26  remediation3 0/52
R13c  hub.py:1139     detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 2/56  audit2 0/26  remediation3 0/52
R13d  hub.py:215      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 3/56  audit2 0/26  remediation3 0/52
R13f  hub.py:1386     detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 0/52
R13e  server.py:106   detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 0/52
H02f  hub.py:78       detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 0/52
H02g  hub.py:1204     detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 0/52
H02h  hub.py:1201     detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 0/52
H02i  hub.py:1213     detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 0/52
R04a  sanitize.py:190 detected  original 1/18  audit 0/42  remediation 0/25  reverification 1/23  remediation2 3/56  audit2 0/26  remediation3 0/52
R04b  hub.py:861      detected  original 0/18  audit 0/42  remediation 0/25  reverification 1/23  remediation2 2/56  audit2 0/26  remediation3 1/52
R04c  hub.py:1321     detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 0/52
R04d  hub.py:145      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 3/56  audit2 0/26  remediation3 0/52
R05a  sanitize.py:226 detected  original 0/18  audit 0/42  remediation 0/25  reverification 1/23  remediation2 1/56  audit2 0/26  remediation3 0/52
R05b  sanitize.py:211 detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 0/52
R05c  sanitize.py:203 detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 0/52
R05d  sanitize.py:123 detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 0/52
R06   sanitize.py:224 detected  original 0/18  audit 0/42  remediation 0/25  reverification 1/23  remediation2 1/56  audit2 0/26  remediation3 0/52
R05e  sanitize.py:213 detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 0/52
R05f  sanitize.py:207 detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 0/52
R06b  sanitize.py:192 detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 0/52
H10g  sanitize.py:25  detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 1/52
H10h  sanitize.py:133 detected  original 1/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 1/26  remediation3 3/52
H10i  sanitize.py:168 detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 0/52
H09h  hub.py:917      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 0/52
H09i  hub.py:614      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 2/56  audit2 0/26  remediation3 0/52
R12   hub.py:447      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 0/52
R07a  hub.py:1017     detected  original 0/18  audit 0/42  remediation 0/25  reverification 1/23  remediation2 2/56  audit2 0/26  remediation3 0/52
R07b  hub.py:1021     detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 0/52
R07c  hub.py:1021     detected  original 0/18  audit hung  remediation hung  reverification hung  remediation2 hung  audit2 1/26  remediation3 0/52
V01a  hub.py:955      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 0/52
V01b  hub.py:977      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 0/52
V01c  hub.py:998      SURVIVED  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 0/52
V01d  hub.py:1017     detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 0/52
V01e  hub.py:1003     detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 0/52
V02a  hub.py:1060     detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 3/56  audit2 1/26  remediation3 4/52
V02b  hub.py:1097     detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 0/52
V03a  hub.py:910      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 0/52
V03b  hub.py:910      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 0/52
V04a  hub.py:1164     detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 1/26  remediation3 0/52
V04b  hub.py:1152     detected  original 2/18  audit 2/42  remediation 1/25  reverification 0/23  remediation2 2/56  audit2 1/26  remediation3 0/52
V05a  hub.py:555      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 0/52
V05b  hub.py:793      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 0/52
V05c  hub.py:563      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 0/52
V05d  hub.py:1343     detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 0/52
V05e  hub.py:627      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 0/52
V05f  hub.py:679      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 0/52
V05g  hub.py:610      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 0/52
V06a  sanitize.py:37  detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 1/52
V06d  sanitize.py:37  detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 1/52
V06c  sanitize.py:111 detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 0/52
D01   hub.py:368      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 33/52
D01b  hub.py:368      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 1/52
D01c  hub.py:367      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 1/52
D02   hub.py:358      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 10/52
D03   hub.py:358      detected  original 1/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 2/56  audit2 0/26  remediation3 3/52
D04   hub.py:330      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 12/52
D07   hub.py:330      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 7/52
D07b  hub.py:330      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 3/52
D11   hub.py:382      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 1/52
D08   hub.py:355      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 5/52
D08b  hub.py:356      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 3/52
D09   hub.py:350      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 2/52
D12   hub.py:305      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 2/52
D10   hub.py:358      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 3/52
D05   hub.py:388      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 1/52
D06   hub.py:363      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 3/52
S01   schema.sql:29   detected  original 1/18  audit 0/42  remediation 1/25  reverification 0/23  remediation2 2/56  audit2 0/26  remediation3 1/52
S02   schema.sql:30   detected  original 1/18  audit 0/42  remediation 1/25  reverification 0/23  remediation2 2/56  audit2 0/26  remediation3 1/52
S03   schema.sql:31   detected  original 1/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 3/56  audit2 0/26  remediation3 1/52
S04   schema.sql:97   detected  original 1/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 2/56  audit2 0/26  remediation3 12/52
S05   schema.sql:45   detected  original 14/18  audit 36/42  remediation 18/25  reverification 16/23  remediation2 43/56  audit2 16/26  remediation3 hung
Q01a  hub.py:1354     detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 1/26  remediation3 11/52
Q01b  hub.py:1356     detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 5/52
Q01c  hub.py:1308     detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 2/52
Q03   hub.py:1349     detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 1/26  remediation3 2/52
Q04   hub.py:1306     detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 1/26  remediation3 2/52
Q06   hub.py:534      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 1/26  remediation3 1/52
Q04b  hub.py:1294     detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 2/56  audit2 0/26  remediation3 7/52
Q04c  hub.py:1295     detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 2/56  audit2 0/26  remediation3 3/52
Q02c  hub.py:577      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 1/52
Q06b  hub.py:538      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 2/52
Q04e  hub.py:1266     detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 1/52
Q04f  hub.py:238      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 1/52
X01   hub.py:800      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 1/52
X05   hub.py:798      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 1/52
X02   hub.py:796      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 1/52
X03   hub.py:438      SURVIVED  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 0/52
X04   hub.py:852      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 1/52
R17b  hub.py:501      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 2/56  audit2 0/26  remediation3 1/52
R17c  hub.py:500      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 1/52
Q15g  hub.py:1425     detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 1/26  remediation3 5/52
Q15i  hub.py:1425     SURVIVED  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 0/52
Q02a  hub.py:723      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 1/26  remediation3 3/52
Q02b  hub.py:586      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 3/52
Q02d  hub.py:580      detected  original 2/18  audit 2/42  remediation 1/25  reverification 0/23  remediation2 2/56  audit2 1/26  remediation3 11/52
Q02e  hub.py:721      SURVIVED  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 0/52
Q02f  hub.py:122      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 4/52
Q15a  hub.py:1427     detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 1/26  remediation3 7/52
Q15b  hub.py:704      detected  original 0/18  audit 0/42  remediation 1/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 1/52
Q15c  hub.py:1434     detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 1/52
Q15d  hub.py:1428     detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 1/26  remediation3 2/52
Q15e  hub.py:528      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 1/52
Q15f  hub.py:435      detected  original 1/18  audit 1/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 1/52
Q15h  hub.py:1425     detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 1/52
Q04d  hub.py:1430     detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 1/26  remediation3 2/52
Q05   hub.py:775      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 1/26  remediation3 2/52
Q05b  hub.py:772      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 3/52
Q13b  hub.py:1106     detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 1/52
Q13   hub.py:1110     detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 1/26  remediation3 1/52
H10b  sanitize.py:163 detected  original 1/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 2/52
H10c  sanitize.py:61  detected  original 1/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 1/52
H09g  sanitize.py:56  detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 2/56  audit2 0/26  remediation3 1/52
V06b  sanitize.py:72  detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 0/52
Q07a  sanitize.py:67  detected  original 3/18  audit 1/42  remediation 0/25  reverification 2/23  remediation2 5/56  audit2 1/26  remediation3 5/52
Q07a2 sanitize.py:67  detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 1/52
Q07a3 sanitize.py:67  detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 4/52
Q07a4 sanitize.py:67  detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 1/52
Q07d  sanitize.py:62  detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 2/52
Q07f  sanitize.py:78  detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 2/52
Q07j  sanitize.py:52  detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 1/52
Q07k  sanitize.py:61  detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 2/52
Q07l  sanitize.py:56  detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 2/52
Q07n  sanitize.py:81  detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 2/52
Q07o  sanitize.py:81  detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 2/52
Q14i  sanitize.py:140 detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 1/52
W01   hub.py:728      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 1/52
W02   hub.py:862      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 1/52
W03   hub.py:999      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 1/52
W04   hub.py:1317     detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 1/52
W05   hub.py:512      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 3/52
W06   hub.py:462      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 1/52
Q07m  sanitize.py:80  detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 1/52
Q14e  sanitize.py:166 detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 1/52
Q14g  sanitize.py:163 detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 2/52
Q07b  sanitize.py:82  detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 2/52
Q07c  sanitize.py:72  detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 2/52
Q07e  sanitize.py:38  detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 1/52
Q07h  sanitize.py:74  detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 2/52
Q07i  sanitize.py:72  detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 2/52
Q07g  sanitize.py:110 detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 3/52
Q14a  sanitize.py:29  detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 1/26  remediation3 2/52
Q14f  sanitize.py:133 detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 1/52
Q14h  sanitize.py:27  detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 1/52
Q14b  sanitize.py:26  detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 1/26  remediation3 2/52
Q14c  sanitize.py:26  detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 1/26  remediation3 2/52
Q14d  sanitize.py:172 detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 1/56  audit2 0/26  remediation3 2/52
232 cases: 228 detected, 4 survived, 0 could not run
```

### tests.remediation_mutations X03 Q15i Q02e W01 W03 Q02a (at 1b4e33c)

```
-     unmutated       control   original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 0/52
X03   hub.py:438      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 1/52
Q15i  hub.py:1425     detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 1/52
Q02e  hub.py:721      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 1/52
W01   hub.py:728      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 1/52
W03   hub.py:999      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 0/26  remediation3 1/52
Q02a  hub.py:723      detected  original 0/18  audit 0/42  remediation 0/25  reverification 0/23  remediation2 0/56  audit2 1/26  remediation3 3/52
6 cases: 6 detected, 0 survived, 0 could not run
```
