# Agent Room M1 re-verification, round 2

**HOLD at `81b08ce7e85580021c91e9a80d97f3a6c668d73c`** · 16 December 2026

All 17 earlier failure cases now pass. M1 still fails its own acceptance criteria in [ARCHITECTURE.md §12](https://github.com/smalllimez-oss/agent-room/blob/81b08ce7e85580021c91e9a80d97f3a6c668d73c/ARCHITECTURE.md#L1069). The broker approved a pending read after its path became protected. Migration 003 transferred permission to a different query and released an account without evidence of a confirmed stop. A known token shape reached the database and a recipient via the room tools. Each of these is an M1 blocker.

I used a detached checkout of the requested commit on `claude/nifty-tesla-62iqin`. Its successor [`b3301b9`](https://github.com/smalllimez-oss/agent-room/blob/b3301b9c018b8392fc3dd26a512692252476c6ff/M1_REMEDIATION_2.md) changes only the remediation report. I read that complete version including its appendix, inspected the implementation, migrations, and test changes, and compared the last three code commits with their parent. Paths and line numbers below refer to the [tested tree](https://github.com/smalllimez-oss/agent-room/tree/81b08ce7e85580021c91e9a80d97f3a6c668d73c) unless specified. The new [independent tests](../../tests/audit_m1_round2.py) live on the audit branch.

## Evidence at a glance

Cloud Linux, CPython 3.12.14, SQLite 3.53.1, uv 0.13.9, locked dependencies. I also ran the five suites and the new tests under CPython 3.13.5 with SQLite 3.46.1 in a separate locked environment. All 175 existing tests passed again and the same 17 new assertions failed with identical diagnostic values. All homes were disposable. I used fake adapters, synthetic values and the real loopback MCP transport. No vendor account, native CLI or Mac was used. No finding establishes exposure of an actual person's credentials or execution of a native action.

| Verification | Observed |
|---|---|
| §11 baseline, audit, remediation, re-verification, remediation 2 | 18 + 42 + 26 + 23 + 66 = **175 passed**. All five also passed under `-X dev -W error::ResourceWarning`. |
| Original audit mutations | All ten detected. Baseline failure counts in M1–M7 and P1–P3 order were 13, 1, 2, 1, 1, 1, 2, 2, 1, 2. Each of three controls failed exactly once. |
| Remediation mutations | **177/177 detected**, including all 24 SQL cases. Zero survived and zero failed to run. Together with the ten original cases, **187/187 detected**. |
| §11 integrity commands | Both Git diffs and the extracted Python block comparison returned 0 with no output. All three original audit files and the first re-verification report are unchanged. The Python block and `tests/reverification_m1.py` share SHA-256 `5ce32b1fd70fa7fae66a5771ef0ce6073c2592dd98178a0464680ed74bf8c905`. |
| New independent suite | **26 tests, 17 assertion failures, 9 passing controls, 0 errors** on three runs and with development warnings enabled. The 17 failures represent 15 numbered issues, including two documented limits and a delivery contract discrepancy. They are separate from the 17 previous failures. |

I ran all ten commands in §11 separately, setting `TMPDIR` to a private temporary directory on tmpfs and `MUTATION_JOBS=2` for the long run. That setting overlaps cases and can affect timing. I compared the individual locations, per-suite counts and timeouts against Appendix A. The full run took 45 minutes 36 seconds. Every row matched. R16b timed out in two suites and failed three tests in each other suite. R07c triggered four timeouts and no counted failures. These were the only timeout cases. I verified both independently with bounded assertions below. The remediation runner groups assertion failures and errors within a suite and counts timeouts as detection (`tests/remediation_mutations.py:294–346`). This is evidence for the selected changes only.

## Prior acceptance blockers

Every row below passed its original reproduction in `tests/reverification_m1.py`. Closing a reproduction says exactly which behavior was corrected. The last column tracks the wider requirement.

| Previous ID and test lines | Verified correction | Remaining scope |
|---|---|---|
| R01, R17 · 19, 230 | Failed commits roll back, and a missing decision update cannot grant access. | Q03, Q04, Q06 cover the waiter and audit record. |
| R02 · 44 | A violation fences the launch even if event persistence fails. C03 also refused reads and writes together. | Spawned violation handling passed. Q02 and Q15 concern attached tokens. |
| R03 · 61 | A failed stop keeps the running hub and reservation. A direct upgrade from `stopping` also retains the lock (C06). | Q09 covers an earlier restart before the upgrade. |
| R04, R15 · 81, 195 | Usage labels, stop reasons and the original historical rule metadata were cleaned. | Q07, Q10–Q12 and Q14 still leave sensitive data. |
| R08 · 121 | Plain commands and structured command options have distinct identities. | Q08 is a different identity change during migration. |
| R13 · 310 | Both previously refused messages are now denied at MCP delivery. C04 confirms a scoped deny on the actual endpoint. | Q01 covers a broker decision after policy changed. |
| R05, R06, R09, R10 · 90, 98, 133, 144 | Excluded reasoning branches, scalar usage, malformed MCP names and blank settings passed. | Native envelopes and settings remain unverified. |
| R07, R16 · 104, 209 | Refunded credits wake held recipients. A replacement no longer depends on the old delivery worker. | Q13 covers a failed delivery acknowledgement on the last credit. |
| R11, R12, R14 · 153, 168, 176 | Relative paths, the closed API and a failed initial state write passed. | Q05 and Q11 cover different cancellation and normalization boundaries. |

The original H08 violation failure is closed for the tested paths. H02/H04 policy and approval, H06 launch cancellation, H07 ownership, H09 privacy, and M04/M05 delivery still have related gaps. T1, T2 and X1–X4 passed their previous checkable settings, bound callbacks, command options, error, path and malformed-input cases. C01–C03 add cancellation, successor and outage controls. C07 verified that a mixed pull of one message and a structured summary costs one credit and that repeated pulls cannot read either channel while paused. I observed no automatic account rotation.

## Confirmed acceptance blockers

Test references in this section and below are lines in `tests/audit_m1_round2.py`. Production paths are relative to `agent_room/`. High severity means that an authority or privacy guarantee failed in the tested M1 system. A simulated fault demonstrates behavior given that fault, without estimating how frequently it occurs.

### Q01 · High · Pending decisions use stale policy

**Evidence** (`hub.py:1165–1179,1205–1218,1256–1290`, tests 46, 62). I queued a read, then registered its parent as a provider configuration directory before the human decided. The earlier request returned allow and created an allow rule. A fresh request was hard-denied. The result was `(True, False, 1)` for pending grant, fresh grant and saved allows. With two identical pending searches, remembering a deny on the first still let a human approve the second. A fresh search was denied. No actual file was accessed.

**Correction.** Invalidate affected pending approvals when a protected location or deny rule changes, or recheck the current deny policy before committing the decision. If redaction makes a new check uncertain, expire the request and require resubmission. Do not store a remembered grant for an invalidated request.

### Q02 · High · Attached revocation depends on a successful read

**Evidence** (`hub.py:541–560,677–690`, test 77). I denied SQLite reads of `agents` during revocation. The API raised, and once reads recovered the original token worked again in the same hub. The lookup occurs before the in-memory fence. This violates the running-hub promise in ARCHITECTURE lines 605–610. The existing write-only injection at `tests/remediation2_m1.py:159` misses it.

**Correction.** Fence the agent ID independently of the lookup, check that fence at authorization, and clear it only on a committed replacement or confirmed revocation. Report a failed durable write separately. See Q15 for restart behavior.

### Q07 · High · Overlapping redaction leaves a full hub token shape

**Evidence** (`sanitize.py:32–48,79–81`, `hub.py:865–871,902–904,1103–1104`, test 219). Each synthetic marker was redacted alone. When a token-shaped value preceded a JWT-shaped value in one underscore-separated string, a real loopback `send_message` stored the complete token marker and the recipient read it back. The JWT marker was removed. The JWT match consumes an earlier prefix and puts it back through `kept`, skipping other matches in that prefix.

**Correction.** Give hub-issued tokens an independent redaction pass and ensure preserved text from every pattern is still checked for other known shapes. Test adjacent markers in both orders, including the actual database and recipient. Keep the linear-time checks.

### Q08 · High · Migration creates an unrelated grant

**Evidence** (`hub.py:329–359`, `migrations/003_reverification.sql:57–73`, test 270). A schema-2 global allow for the literal WebSearch query `{"method": "item/reasoning/textDelta"}` became an allow for the distinct query `null`. I verified this with an actual `f8ca474` database. The second query originally waited for the human. After upgrade it returned `(True, 'remembered rule')`. The cleaner interprets the literal as a structured object, converts a rejected value to JSON `null`, and treats that string as an exact subject. The test uses metadata only.

**Correction.** Keep the original identity separate from the sanitized display value. Retire an allow whenever cleaning rejects, transforms or ambiguously interprets its subject. A rejection sentinel must never be converted into a matchable literal. Apply the same rule to future migrations.

### Q09 · High · An old restart can erase evidence of an unconfirmed stop

**Evidence** (`f8ca474` `hub.py:235–236`, current `migrations/003_reverification.sql:9–11`, `hub.py:603–630,698–704`, test 283). I made a fake stop fail on `f8ca474`, reopened once on that version and closed it. The fake had not confirmed exit. Its row was now `('stopped', 'hub restarted')`. The upgrade assigned `exit_confirmed=1` and accepted a switch from profile 1 to 2 without `confirm_stopped`. Direct upgrade with `stopping` passed C06. This proves a lost reservation. No simultaneous native processes were tested.

**Correction.** Preserve uncertainty for previously recovered rows, including the old restart reason, before migration deletes or scrubs evidence. For older schemas that cannot distinguish a confirmed stop from an attempted one, require explicit confirmation for ambiguous spawned rows. Test sequential upgrades through an intervening restart.

### Q10 and Q11 · High · Two migration paths leave known secrets

| ID | Reproduction and source | Correction |
|---|---|---|
| Q10 · test 299 | `hub.py:329–339`, `migrations/003_reverification.sql:27–29,57`. A schema-2 permission subject contained a value under `DBPassword` followed by an unfinished PEM start marker in another field. The text scrub truncated the serialized JSON, so parsing failed and the earlier value survived in `subject`. The adjacent `input_json` was clean. Confirmed with a real `f8ca474` request. | Parse unmodified structured input first, sanitize values separately and discard unreadable structured subjects. Keep literal handling separate as in Q08. |
| Q11 · test 308 | `hub.py:362–363,580–586`, `migrations/003_reverification.sql:36–48`. A schema-1 relative profile directory used the same normalization case as the fresh-path check at `tests/remediation2_m1.py:989`. The lock was removed correctly. Normalizing the path afterwards formed a recognized bearer value in the stored column. | Check the final absolute value just as on fresh insertion. Clear or quarantine unsafe paths and require a reviewed replacement before authorization. |

### Q12 · High · Cleanup can be skipped after schema commit

**Evidence** (`hub.py:377–387`, tests 333, 355, control 373). I interrupted a disposable child after the version-3 commit at entry to the truncating checkpoint. On restart, SQL reported version 3 and a clean project path, but the marker remained in both `agent-room.db` and `agent-room.db-wal`. Separately, holding a real SQLite read snapshot across the upgrade produced the same result even after releasing the reader. An ordinary upgrade passed. Closing the last connection normally cleared the bytes in both probes. The exposure is during operation, within the private home.

**Correction.** Check the checkpoint's result row for busy or incomplete work. Record a durable cleanup obligation atomically with migration, or perform a verified checkpoint on recovery before serving. If cleanup is blocked, refuse to open until it can finish. Retain the pre-upgrade rebuild and secure deletion.

### Q14 · High · Documented secret names still reach permission history

**Evidence** (`sanitize.py:17–23,100–127`, `hub.py:1202–1204,1280–1284`, test 145). Limit 19 is reproducible. A denied synthetic tool request remembered as a deny retained each of the strings under `passphrase`, `pwd` and `authorizationheader` in all three places checked, namely the request input, request subject and remembered subject. A `password` control survived in zero places. I consider explicit passphrase and authorization data a current privacy blocker. The meaning of `pwd` alone is ambiguous.

**Correction.** Extend the semantic key checks for passphrases and authorization headers, apply them consistently during upgrade, and make ambiguous keys an explicit policy choice. Keep numeric usage exceptions limited to known counters. Test both decisions and stored rule text.

## Additional confirmed behavior and its impact

| ID and severity | Test and production lines | Reproduction, interpretation and recommended action |
|---|---|---|
| Q03 · Medium | 87 · `hub.py:1265–1289` | Refusing permission-request reads during a human deny raised a database error before the decision's guard. The request stayed pending and its waiter stayed blocked until test cleanup. No grant occurred. Include lookup and reconciliation in the failure path and resolve the waiter as denied even if recording fails. |
| Q04 · Medium | 102 · `hub.py:467–481,1214–1218,1329–1333` | A human allowed a request. Before its waiter ran, a separate failed commit and rollback put the hub in quarantine. The waiter then received allow while `closing` was true. This was an already committed decision. I found no reuse of an uncommitted grant. Recheck the quarantine flag before handing out a delayed allow and expire an undelivered decision. |
| Q05 · Medium | 113 · `hub.py:720–748,972–978` | Cancelling the public start at its final yield returned `CancelledError` while the verified adapter and token were live and stop had never run. The account remained reserved. Make successful verification the last non-suspending step or cover the final await with cancellation cleanup. C01 separately confirmed that cancelling a stop caller keeps the reservation until actual exit. |
| Q06 · Medium | 132 · `hub.py:495–509,1206–1209,1228–1241` | A temporary SQLite trigger silently ignored decision updates. The answer failed closed. After the trigger was removed and another request succeeded, the statuses were still `['pending', 'allowed']`. A false return does not set the reconciliation flag. Check the affected status and schedule recovery for a genuine missed write, without overwriting a completed decision. |
| Q13 · Medium, delivery contract | 393 · `hub.py:937–954,1027–1057`, ARCHITECTURE lines 388–398 | A fake accepted a peer turn on the last credit. Only the delivery mark failed. The launch ended. After repair and restart, the replacement received zero turns, the message remained queued and the room paused at zero. The builder's redelivery case at `tests/remediation2_m1.py:1423` uses a human message. Charging an accepted turn is defensible for the loop guard. Document this case, surface the need for human resume, or reconcile acknowledgement and credit durably. An unconditional refund could defeat the guard. |
| Q15 · Medium, documented limit 5a | 158 · `hub.py:421,548–555,677–690,1329–1348` | During a failed revocation write, the original attached token stopped working and the human got an error. After storage recovered, another write succeeded, the hub closed normally and the token worked on reopen. Keep failed revocations pending for retry and report incomplete shutdown if outstanding revocations cannot be saved. Failed persistence followed by immediate process death has a separate durability limit. |

Q13 and Q15 by themselves would not justify rejecting an explicitly documented, conservative delivery policy or a clearly failed write. Q02 is independently blocking because authorization returned in the very same process. The user can retry the failed operation, but that does not meet the in-memory revocation guarantee.

## Review of the last three commits

I compared selected cases in disposable archives of each tree with `ce15861`, the parent of the three changes. The entries below record what survived redaction or what the broker did. A token marker and JWT marker are both synthetic. The separator is on both sides of the token marker, as in test 219.

| Tree | Q08 different query | Q07 token retained with hyphens | Q07 token retained with underscores | C05 ordinary file cleanup |
|---|---|---|---|---|
| `ce15861` | No grant | No | No | Marker present |
| `5326b56` | Allowed | Yes | No | Marker present |
| `dfe308a` | Allowed | Yes | Yes | Marker present |
| `81b08ce` | Allowed | Yes | Yes | Clean |

- **`5326b56`** introduced Q08 and the overlapping token case with hyphens. The new delivery and budget guards passed C07–C09. Q13 reproduced on the parent too.
- **`dfe308a`** broadened the boundary to include underscores. The JWT marker now disappears in the underscore case, but the earlier token is copied back. Before this change the underscore case left the JWT instead. I also inspected the migration changes, the corrected refusal fixture, and the SQL mutation runner. Q10 reproduced across all four trees.
- **`81b08ce`** fixed the ordinary residual-file case in C05. The interrupted and busy checkpoint cases in Q12 remain. The new test at `tests/remediation2_m1.py:1269–1294` covers a successful checkpoint.

I checked the edits to `tests/test_hub.py`, `tests/remediation_m1.py` and `tests/util.py`. The usage vocabulary, canonical subjects, schema version and teardown changes fit the new contracts. None edits the independent audit files. The version assertion based on the migration file count is weaker than checking a specific target independently, so my upgrade checks require version 3.

## Documented limits and open questions

The numbers below refer to [§10 of the remediation](https://github.com/smalllimez-oss/agent-room/blob/b3301b9c018b8392fc3dd26a512692252476c6ff/M1_REMEDIATION_2.md#10-remaining-limitations).

- **Current M1 requirements.** The exact policy, account, and known-secret failures above apply to the headless hub. Limits 10, 11 and 19 do not excuse known shapes, clear credential names, a new permission or loss of a stop reservation. A private backup made before an upgrade is outside the file cleanup guarantee. A busy or interrupted checkpoint on the actual database is inside it. Limit 5a is narrower than Q02.
- **Conservative or operational trade-offs.** Limits 3–5, 5b–5e, 7, 13 and 20 generally fit M1. Human confirmation for an unknown exit, a retry after a failed stop, no broker for attached clients, conservative credit loss at a crash, bounded refusal retries, paid reasoning pulls and at-least-once delivery are acceptable within the stated contract. A permanently stuck send or a lost pull response can cost progress. Neither establishes an infinite conversation. Q06 and Q13 identify where actual behavior diverges from a stated recovery guarantee.
- **Future milestones.** Limits 1, 2, 8, 9, 12 and 17 concern native mapping and sandbox verification, macOS locking, worktree layout or conversion of external IDs. Literal path screening is the M1 contract. The conflict between worktrees and the protected home needs a design decision before M4. No Mac or provider behavior is inferred. Unknown free-text formats and live counter coverage remain open.
- **Theoretical risks and evidence limits.** Limits 6, 14–16 and 18 describe fault injection, incomplete prior review, code size, timing sensitivity and unexpected migration errors. The SQLite authorizer and triggers make failures reproducible, without proving real disk fault rates. Recovery after full machine power loss, filesystem snapshots, real process survival, and performance on the intended Mac were not established. The crash check is a child-process exit. The busy reader uses a real SQLite transaction. No evidence of native credential theft, simultaneous native accounts or live quota evasion was found or sought.

## Reproduction

Run in a checkout of `81b08ce` with the original audit history available. The audit branch has the new tests and report. Its production tree predates the remediation. Use the code checkout as the import root.

```sh
git fetch origin refs/heads/audit/m1-independent
audit=$(git rev-parse FETCH_HEAD)
git rev-parse HEAD
git show "$audit:tests/audit_m1_round2.py" | uv run --locked python - -v
```

The new suite exits 1 on this revision because its assertions describe the required or proposed safe outcomes. To isolate a case, append its class and method, for example `Upgrade.test_q08_literal_query_must_not_turn_into_another_allow`. Tests 333 and 355 exercise process exit and a real busy reader only in a disposable home. Test 355 can take SQLite's five-second busy timeout.

The requested §11 commands were as follows.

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

### Resolving timeout-only evidence

The unmodified runner treats a timeout as detection. For a bounded independent check I loaded each exact replacement from the remediation suite in a new interpreter. C08's fake refuses once and accepts the second offer, so an accidental loop becomes a count of 2 instead of 1. C09 submits two consecutive messages to a fast adapter and checks delivery before a stale completion callback can mask a lost wake-up. Both controls passed unmodified. R07c failed C08 with `2 != 1`, and R16b failed C09 with `1 != 2`. Neither check required a timeout. The following replay changes only interpreter memory.

```sh
for case in R07c R16b
do
  git show "$audit:tests/audit_m1_round2.py" | uv run --locked python -c '
import sys, unittest
from pathlib import Path
from tests.remediation_mutations import CASES
from agent_room import hub
case = sys.argv[1]
_, module, old, new = next(row for row in CASES if row[0] == case)
source = Path(hub.__file__).read_text()
assert module == "hub" and source.count(old) == 1
exec(compile(source.replace(old, new), hub.__file__, "exec"), vars(hub))
scope = {"__name__": "audit"}
exec(compile(sys.stdin.read(), "audit_m1_round2.py", "exec"), scope)
cls = scope["Delivery"]
prefix = {"R07c": "test_c08", "R16b": "test_c09"}[case]
test = cls(next(k for k in vars(cls) if k.startswith(prefix)))
result = unittest.TextTestRunner().run(test)
assert result.testsRun == len(result.failures) == 1 and not result.errors
' "$case"
done
```

### Historical inputs

The tests use small SQL fixtures so they work with only the current source. I also checked the provenance of the critical rows using the previous version's public API. To repeat on a disposable `f8ca474` home, use the following sequence and open that same home on `81b08ce`.

1. Create a hub with `tests.util.Held`, two Claude profiles and the first locked. Create a room and start a spawned agent on that profile.
2. For Q08 ask for WebSearch with `{"query": TYPED_QUERY}` (test constant at line 26). Allow and remember globally. A new request whose query is the string `null` waits. Deny that one without remembering. For Q10 ask for `mcp__test__read` with `json.loads(OLD_INPUT)`, then deny and remember. These produce the subjects used in tests 270 and 299.
3. For Q09 on a separate disposable home set `hub.adapters[agent_id].fail.add("stop")`, close the old hub, reopen on the old revision once and close again. This produces the exact state and reason used in test 283. The new code permits the other profile to be locked.
4. For Q11 schema 1 accepted relative text directly (`c04296e` `hub.py:108–115`). That test uses the schema fixture only.

**Acceptance decision.** Keep M1 on hold. Correct the authority, revocation, reservation and privacy failures, resolve the recovery contracts, then rerun the bounded cases alongside the existing verification on a pinned revision. The audit change contains only this report and its tests.
