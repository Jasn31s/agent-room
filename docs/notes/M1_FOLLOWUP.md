# M1 follow-up: F1 and F2 of the functional verification

M1 was accepted at [`1b4e33c`](https://github.com/smalllimez-oss/agent-room/tree/1b4e33cfad4ef019cd3fa3ec49122877a3ef3507)
([M1_FUNCTIONAL_VERIFICATION.md](https://github.com/smalllimez-oss/agent-room/blob/3013a03f09eff48fe1129e30a303b908c0004414/M1_FUNCTIONAL_VERIFICATION.md),
[M1_REVERIFICATION_3.md](https://github.com/smalllimez-oss/agent-room/blob/3013a03f09eff48fe1129e30a303b908c0004414/M1_REVERIFICATION_3.md),
both at `audit/m1-independent` `3013a03`). This change starts from `c0fb267`, which adds only the remediation report
to `1b4e33c`. It addresses F1 and F2 and nothing else. No other finding is reopened.

## Changes

| Finding | Change | Where |
|---|---|---|
| F1, BEGIN | `_tx` checks `db.in_transaction` right after `BEGIN IMMEDIATE`. A BEGIN that returned without starting a transaction raises `OperationalError("the transaction did not begin")` before the body runs, so no write can commit on its own. | `agent_room/hub.py` `_tx` |
| F1, shutdown ROLLBACK | In `_close`, the rollback of a transaction left open by a quarantine is checked. If the transaction is still open, the reconciliation fails with the existing "could not be stored" `HubError`. Close does not finish on a write that the open transaction would discard. | `agent_room/hub.py` `_close` |
| F2 | New `unhook(db)` helper. It installs an allow-everything authorizer and then removes it. Installing an authorizer expires prepared statements on every SQLite version. On 3.45.1 and 3.46.1, removing one does not, so statements cached under `SQLITE_IGNORE` kept reading NULL. All nine authorizer removals in the round-3 suite use it. Only the test harness changed. | `tests/remediation3_m1.py` |
| Regressions | Three tests: the auditor's post with a skipped BEGIN, including a retry that stores exactly one copy; a decision with a skipped BEGIN, where the waiter is denied and no allow or rule is stored; and close after a skipped COMMIT and ROLLBACK, which refuses to finish, then stores the revocation once storage works. All three fail against `1b4e33c`. | `tests/remediation4_m1.py` |
| Mutation catalogue | `Q15d` now also removes the two new lines. Without them it left a syntax error and could not run. New cases `F1a` and `F1b` remove each new check, and the new suite is the eighth that every case runs against. | `tests/remediation_mutations.py` |
| Docs | The new suite is listed in the run instructions. | `README.md`, `ARCHITECTURE.md` §10.2 |

The historical audit files (`tests/audit_m1.py`, `tests/reverification_m1.py`, `tests/audit_m1_round2.py`) are unchanged.

## Results

Linux x86-64 and uv with the locked dependencies. Each suite ran in its own process. **Primary:** CPython 3.13.18, SQLite 3.53.1.
**Comparison:** CPython 3.13.18, SQLite 3.45.1, `-X dev -W error::ResourceWarning`. This is older than the auditor's 3.46.1 and shows the same F2 behavior.

| Command suffix after `uv run --locked python -m` | Run | Primary passed / errors / exit | Comparison passed / errors / exit |
|---|---:|---|---|
| `unittest discover -s tests -t .` | 18 | 18 / 0 / 0 | 18 / 0 / 0 |
| `unittest -v tests.audit_m1` | 42 | 42 / 0 / 0 | 42 / 0 / 0 |
| `unittest -v tests.remediation_m1` | 25 | 25 / 0 / 0 | 25 / 0 / 0 |
| `unittest -v tests.reverification_m1` | 23 | 21 / 2 / 1 | 21 / 2 / 1 |
| `unittest -v tests.remediation2_m1` | 56 | 56 / 0 / 0 | 56 / 0 / 0 |
| `unittest -v tests.audit_m1_round2` | 26 | 18 / 8 / 1 | 18 / 8 / 1 |
| `unittest -v tests.remediation3_m1` | 52 | 52 / 0 / 0 | **52 / 0 / 0** (was 50 / 2 / 1) |
| `unittest -v tests.remediation4_m1` | 3 | 3 / 0 / 0 | 3 / 0 / 0 |
| **Total** | **245** | **235 / 10** | **235 / 10** |

There were no failures or skips. The ten errors are exactly the superseded migration tests in `tests/superseded.py`: two `FileNotFoundError` for `001_init.sql` and eight missing `profiles` table errors. `python -m tests.superseded` exited 0 on both runtimes.

- **F1 reproduction.** The auditor's script printed `(1, 2, 0, 10)` against `1b4e33c` on both runtimes. With the change it prints `the transaction did not begin` and `(0, 0, 1, 0)` on both.
- **F2 reproduction.** Against `1b4e33c` on SQLite 3.45.1, `tests.remediation3_m1` raised the same two errors the auditor reported. A ten-line probe confirmed the cause: after the authorizer was removed, the cached statement kept returning NULL on 3.45.1 and returned 42 on 3.53.1. `unhook` returned 42 on both.
- **`tests.audit_mutations`.** Detected 10 of 10 on the primary runtime. Failure counts were `13, 1, 2, 6, 1, 1, 2` for M1–M7 and `2, 1, 2` for P1–P3, and each P control failed once. These match M1_REVERIFICATION_3.md.
- **`tests.remediation_mutations`, affected cases.** `Q15a`, `Q15d`, `Q15e`, `R01a`, `R01b`, `W06`, `F1a` and `F1b` were all detected on the primary runtime. `F1a`, `F1b` and `Q15d` were also detected on the comparison runtime. The unmutated control passed all eight suites on both runtimes. Before F2 it could not pass on the older SQLite, because the round-3 suite had two errors there.
- **Whole catalogue, statically.** All 233 fragments (the 231 accepted cases plus `F1a` and `F1b`) match exactly once, and every mutated source compiles.

## CPython 3.12 and SQLite 3.46.1

Run at `e43033f` with the same per-process commands as above.

| Runtime | How it was obtained | All suites | `remediation3_m1` | `superseded` |
|---|---|---|---|---|
| CPython 3.12.13, SQLite 3.53.1 | uv-managed build (`uv python install 3.12.13`) | 245 run, 235 passed, 10 errors | 52 / 52 | exit 0 |
| CPython 3.12.3, SQLite 3.46.1, `-X dev -W error::ResourceWarning` | system 3.12.3, which links `libsqlite3.so.0` dynamically, run with `LD_LIBRARY_PATH` pointing at SQLite 3.46.1 built from `sqlite-autoconf-3460100.tar.gz` (sha256 `67d3fe6d…2965071`) in a scratch directory. Child processes were checked to load 3.46.1 as well. | 245 run, 235 passed, 10 errors | 52 / 52 | exit 0 |

The per-suite counts match the table above on both runtimes. The ten errors are the same superseded tests with the
same two causes. There were no failures, no skips, and no ResourceWarnings: the two R11 and R15 warnings appear on
CPython 3.13 only, as the functional verification also noted.

- **Baseline control on SQLite 3.46.1.** The accepted `1b4e33c`, in a detached worktree on the same runtime, reproduced
  both findings exactly. `tests.remediation3_m1` raised `HubError: no agent 3` and `HubError: not authorized` (2 errors
  in 52), and the F1 script printed `(1, 2, 0, 10)`. The fixed tree passes both.
- **Mutations, on both 3.12 runtimes.** The affected cases (`Q15a`, `Q15d`, `Q15e`, `R01a`, `R01b`, `W06`, `F1a` and
  `F1b`) were 8 detected, 0 survived, 0 could not run, with per-suite counts identical across runtimes. The unmutated
  control passed all eight suites. `tests.audit_mutations` gave `13, 1, 2, 6, 1, 1, 2` and `2, 1, 2`, with each P
  control failing once, and exited 0.

## Remaining limitations

- **Synthetic faults.** F1 and F2 arise only under authorizer hooks that tests install. The production hub installs none, so normal operation is unchanged.
- **Coverage of the new checks.** The BEGIN check covers every transaction, because all of them go through `_tx`. Other writes are single autocommit statements, and SQLite commits or discards each one whole. The ROLLBACK check is limited to the shutdown reconciliation the auditor named.
- **A skipped ROLLBACK at shutdown.** Close now refuses to finish rather than falsely reporting a stored revocation. If the process exits while storage still skips rollbacks, the open transaction is discarded and the unstored revocation is lost, so the token works again after a restart. That is the durability limit the `HubError` already states. It is now reported instead of hidden.
- **Delivery and durability limits from the accepted reports still apply.** Delivery is at least once if an acknowledgement fails after acceptance. A crash between a failed write and its reconciliation loses that write.
- **Mutation coverage.** The full 233-case catalogue was not rerun here, because the auditor's run took hours. Only the eight cases next to the edits and the control were rerun. `F1b` is detected by one test only.
- **Runtimes.** CPython 3.12.14, the auditor's primary, was not available. 3.12.13 (the newest uv offers) and 3.12.3 were used.
  The SQLite 3.46.1 library was built here with these options: COLUMN_METADATA, FTS5, JSON1, RTREE and DBSTAT_VTAB. It is not the
  auditor's distribution build, and its tarball's SHA-256 was recorded but not compared with a published digest (sqlite.org
  publishes SHA3-256). Only Linux x86-64 was tested.
- **Known warnings, unchanged.** On the comparison runtime, `tests.reverification_m1` still reports two unclosed-database ResourceWarnings from the R11 and R15 fixtures (F2's "fixture cleanup" note). They are in an audit file that is kept as written.
- **Outside this scope.** Native CLIs, real accounts, provider sandboxes, macOS locking and Apple Silicon remain unverified, as the accepted reports state.
