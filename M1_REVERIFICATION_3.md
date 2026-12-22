# M1 round 3 independent re-verification

**ACCEPT for V1 M1 at [`1b4e33c`](https://github.com/smalllimez-oss/agent-room/tree/1b4e33cfad4ef019cd3fa3ec49122877a3ef3507) on the primary Linux runtime.** I found no material functional blocker under normal SQLite semantics. This covers the headless hub, fake adapters and real loopback MCP transport. Native adapters and the Mac remain unverified.

[Functional verification](M1_FUNCTIONAL_VERIFICATION.md) records both environments, the exact suite results, the ten superseded tests, live-reader database checks and a runnable transaction regression. The primary run passed 232 of 242 tests. Only the ten obsolete migration fixtures errored. I checked [the remediation report](https://github.com/smalllimez-oss/agent-room/blob/c0fb2679697dbd56c506004d6e40ef4165de3818/M1_REMEDIATION_3.md) against its parent commit. Source references below use that parent.

## Independent mutation results

I ran the §11 commands with locked dependencies. Neither the historical audit files nor the production tree changed. The original mutation runner detected **10 of 10**. The failure counts out of 18 baseline tests were `13, 1, 2, 6, 1, 1, 2` for M1–M7 and `2, 1, 2` for P1–P3. Each P control failed exactly once.

**Final remediation catalogue against `1b4e33c` — 231 detected, 0 survived, 0 runner errors.** Two execution interruptions required resuming with the remaining case IDs. I combined only complete output rows, then matched the ordered IDs against `CASES` in `tests/remediation_mutations.py`. There are 231 distinct IDs, each present once. All three unmodified controls had zero unexpected failures across all seven suites. The ten superseded IDs were excluded by the runner.

| Completed portion | Count | Runtime |
|---|---:|---|
| H01a through M01a | 37 | CPython 3.12.14, SQLite 3.53.1 |
| M01b through Q07j | 168 | Same |
| Q07k through Q14d | 26 | Same |

Every case produced a failure or error in at least one suite that finished. Seven of 1,617 individual suite runs timed out under mutations, across R16b (two), R07c (four) and S05 (one). Thus no detection depends solely on a timeout. R07c had only one completed test detecting it. Overall 63 cases were detected only by the round 3 remediation suite, and 96 had just one failing test across the completed suites. The catalogue demonstrates regression coverage, with limited redundancy for those cases.

All per-suite outcomes matched Appendix A after removing V01c and using the report’s final six rerun rows for their respective IDs. For comparison, the SHA-256 of the 231 detected lines in catalogue order, with whitespace collapsed to single spaces and a newline after each row, is `43efcef962656787d882af6838156f1067509a2a5664051fdc1b7abb546fc9c3`.

The development report’s 228 of 232 figure belongs to `1fbd5da`. I checked the diff to `1b4e33c`. Only tests changed. X03 now observes cancellation of the scheduled close, Q15i plants a divergent stored record, and Q02e gives the attached fixture ID 1. These changes make each test sensitive to the behavior it claims to cover. V01c removed only the row-count check on the debit. In the tested schema the following read-back independently checks the exact credit, so I accept its removal. W03 exercises that read-back.

To repeat the two catalogues, run these from a clean checkout of the development commit.

```sh
uv run --locked python -m tests.audit_mutations
MUTATION_JOBS=2 uv run --locked python -m tests.remediation_mutations
```

## Previous blockers and final changes

| Scope | Evidence and disposition |
|---|---|
| Q01, Q03, Q04, Q06 | The original policy-change, decision-read failure, shutdown and reconciliation checks passed. The hub reassesses waiting decisions at resolution and handoff and expires a withheld answer. See `agent_room/hub.py:521–540, 1274–1317, 1352–1372`. |
| Q02, Q15 | The ordinary read and write failure, retry, close and reopen tests passed on the primary runtime. The registry changes first and shutdown reconciles by stored digest. See `agent_room/hub.py:713–729, 1424–1438` and the fault-model limits below. |
| Q05, Q13 | The cancellation and delivery controls passed, including the final startup yield, held stop and a two-message batch whose final acknowledgement failed. Cancelling one of two close callers also preserved the queued turn for restart. See `agent_room/hub.py:750–785, 834–863, 1091–1118`. |
| Q07, Q14 | Original regressions and the current redaction cases passed. I reviewed the token-tail and `xapp-` boundary changes in `agent_room/sanitize.py:53–83`. These tests cover the documented vocabulary and shapes only. |
| Q08–Q12 | Retired with migration. The replacement tests exercise schema refusal and preservation. The additional live-reader checks kept all committed rows and both snapshot views. V1 does not need to transform these databases. |

I also reviewed the last production changes in `1d5315b` and `1fbd5da`. Short nonempty files are refused before SQLite opens them (`agent_room/hub.py:350–376`). The decision, launch state, credit and attachment writes now check the stored values (`agent_room/hub.py:505–512, 728, 862, 999, 1317`). The transaction helper checks that commit finished. The functional report documents why the same check would help after `BEGIN` and `ROLLBACK`.

## Limits and priority

- **Follow-up for the builder.** Address F1 in the shared transaction and shutdown paths. When a test hook silently suppressed the start of a transaction, a failed post persisted. In a separate test of the same fault, a decision returned an error and the waiter got a denial, but the database retained an allowed decision and a rule. An ignored rollback can also make shutdown reconciliation appear durable while a transaction is still open. These are real results under synthetic control-statement suppression. Stock M1 installs no such hook. Explicit failure controls passed.
- **Test portability.** F2 affects two round 3 tests with SQLite 3.46.1. Disabling statement caching only in a diagnostic test process restored 52 of 52. The two old resource warnings arise before a hub exists.
- **T3 and T4.** I reproduced the documented wrong-read cases using one dummy attached row, no provider connection and no usable credential. For T4, returning NULL for the digest during startup loaded zero entries and left zero populated rows after close, compared with one loaded and one retained on a normal run. For T3, with one pending removal modeled in memory, the same masked column during shutdown left one populated row, versus zero normally. These are effects of explicitly substituting false read results. They do not establish data loss on a healthy SQLite connection. A process crash after a failed write and before reconciliation remains a distinct durability limit.
- **Approval visibility.** The S3 example `https://example.test/search?q=bearer+token+expired+401&x=2` became `https://example.test/search?q=[REDACTED]&x=2`. A human loses relevant context. The redacted subject is ineligible for a remembered allow (`agent_room/hub.py:1360, 1393–1394`). Treat this as a usability defect.
- **Operational limits.** Delivery can repeat after acceptance without a durable acknowledgement. An unconfirmed exit retains its reservation until confirmed. A transport disconnect without cancellation can leave a pending request. The 62 private reviewer scripts were unavailable, so I do not certify the reported script tally. Native CLI semantics, worktree placement and macOS locking require later milestone checks.
