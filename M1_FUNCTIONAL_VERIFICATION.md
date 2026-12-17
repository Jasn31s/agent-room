# Agent Room M1 functional verification

**ACCEPT for the tested V1 functional scope on Linux with SQLite 3.53.1.** All 232 current tests passed. The ten other tests still error because they expect experimental migrations that V1 deliberately removed. I confirmed the reasons individually. Two tests also errored on SQLite 3.46.1 under fault injection. A separate injected transaction failure left a failed post on disk. The conditions and limits of this verdict are below.

I tested [`1b4e33cfad4ef019cd3fa3ec49122877a3ef3507`](https://github.com/smalllimez-oss/agent-room/tree/1b4e33cfad4ef019cd3fa3ec49122877a3ef3507) in a detached clean worktree. I read [M1_REMEDIATION_3.md](https://github.com/smalllimez-oss/agent-room/blob/c0fb2679697dbd56c506004d6e40ef4165de3818/M1_REMEDIATION_3.md) in full. Its commit `c0fb267` is the direct child of the tested commit and adds only that document. All source references below refer to the development revision. The audit branch has different source files.

## Exact results

I ran each suite in its own process with locked dependencies, disposable homes, fake adapters and loopback HTTP. The primary environment was Linux x86-64, uv 0.13.9, CPython 3.12.14 and SQLite 3.53.1. The comparison used CPython 3.13.5 and SQLite 3.46.1 with `-X dev -W error::ResourceWarning`.

| Command suffix after `uv run --locked python -m` | Run | Primary passed | Errors | Exit | Comparison passed | Errors | Exit |
|---|---:|---:|---:|---:|---:|---:|---:|
| `unittest discover -s tests -t .` | 18 | 18 | 0 | 0 | 18 | 0 | 0 |
| `unittest -v tests.audit_m1` | 42 | 42 | 0 | 0 | 42 | 0 | 0 |
| `unittest -v tests.remediation_m1` | 25 | 25 | 0 | 0 | 25 | 0 | 0 |
| `unittest -v tests.reverification_m1` | 23 | 21 | 2 | 1 | 21 | 2 | 1 |
| `unittest -v tests.remediation2_m1` | 56 | 56 | 0 | 0 | 56 | 0 | 0 |
| `unittest -v tests.audit_m1_round2` | 26 | 18 | 8 | 1 | 18 | 8 | 1 |
| `unittest -v tests.remediation3_m1` | 52 | 52 | 0 | 0 | 50 | 2 | 1 |
| **Total** | **242** | **232** | **10** | | **230** | **12** | |

Neither full run had assertion failures or skips. The errors are real nonzero exits. The separate `uv run --locked python -m tests.superseded` exited 0 in both environments. It reran 91 independent tests, with 81 passes and the same ten exceptions. It does not run `remediation3_m1`, so it cannot attest to the entire suite. All four §11 comparisons of prior audit files and embedded test source matched.

## Database compatibility and the ten exceptions

The V1 contract in `ARCHITECTURE.md:568–591` and `agent_room/hub.py:323–392` accepts an empty database or the exact schema 4 layout. Earlier schemas must stay intact and be refused. All 14 tests in `tests/remediation3_m1.py:110–445` passed in both environments, including creation, reopen, interrupted creation, malformed files, wrong layouts, uncheckpointed writes, orphaned sidecars and hot rollback journals.

I compared the actual error IDs with `tests/superseded.py:18–39`, checked each original test and verified all three replacement methods ran. The original fixtures fail before calling the hub. R11 and R15 raise `FileNotFoundError` for `001_init.sql`. The other eight raise `sqlite3.OperationalError` for missing table `profiles`.

| Original tests | Legacy state | Replacement in `tests/remediation3_m1.py` |
|---|---|---|
| R11, R15, Q11 | Schema 1 paths and rule metadata | Lines 164–202 check refusal, byte preservation and the original values |
| Q08, Q09, Q10, C06 | Schema 2 rule, recovered state, structured request and interrupted stop | Lines 164–202 also verify that the provider lock stays put |
| C05 | Normal schema 2 upgrade | Lines 147–163 cover all three experimental versions in both journal modes |
| Q12 busy and Q12 interrupted | Upgrade checkpoint under contention or process exit | Lines 203–225 preserve the database and log with committed pages still in the log |

The three SQL fixtures in `tests/legacy_schemas` match the Git blobs in `81b08ce:agent_room/migrations`. I restored only those fixtures in a separate scratch worktree and reran §11’s ten-test command. **Nine errors and one assertion failure** resulted. All ten reached schema refusal. Three saw schema 1 and seven saw schema 2, including the interrupted-checkpoint child. It exited 1 on refusal, so its parent saw `1 != 47` before the old checkpoint hook could fire.

The Q12 replacement uses a copied log without an active reader. I also held a live read transaction on each of schemas 1, 2 and 3, committed a later row update into the WAL only, then attempted two hub opens. All six refused. Database and WAL digests were unchanged. The reader retained its old snapshot, saw the update after releasing it, and a fresh SQLite connection read the update and returned `ok` from `PRAGMA integrity_check`. The rebuildable `-shm` index and directory modes are outside the byte comparison. **All ten classifications and replacements are appropriate for V1.**

## Functional behavior

| Area | Observed result |
|---|---|
| Transactions | Denying `BEGIN` or `COMMIT`, or silently suppressing `COMMIT`, left a failed two-recipient post with no message, no deliveries and its original paused budget. A failed commit during attached-agent creation left no agent and no open transaction. Retrying on the primary runtime and reopening produced exactly one agent. See `agent_room/hub.py:451–471, 689–697, 952–961`. |
| Cancellation and ownership | Startup cancellation before and after verification, cancellation during stop, failed stops, close retries and stale callbacks passed. An unconfirmed stop kept its reservation. See `tests/remediation3_m1.py:1014–1144` and `tests/audit_m1_round2.py:113–131, 175–218`. |
| Delivery and lifecycle | I held a peer send, started two closes and cancelled one caller while the adapter was stopping. The home remained locked until the other close completed. Reopening launched nothing, preserved one queued delivery for the duplicate recipient and restored the budget to 10. Explicitly starting the recipient delivered one turn and left 9 credits. Both runtimes passed. |
| Routing and recovery | The loopback conversation, approval wait, attached session, steer versus queue, loop pause and actual child-process crash tests passed. Failed delivery recording returned the credit and required a new start. A failed batch acknowledgement left both rows queued. See `tests/test_e2e.py:18–133`, `tests/test_hub.py:210–301` and `tests/remediation3_m1.py:1145–1224`. |

## Reproducible exceptions and recommendations

### F1 · Transaction checks assume that BEGIN took effect

**Confirmed with deliberate fault injection on both runtimes. Low operational likelihood in stock M1.** The connection uses autocommit outside transactions. `_tx` checks whether `COMMIT` ended the transaction, but enters the body without checking whether `BEGIN IMMEDIATE` started one (`agent_room/hub.py:379, 458–470`). When the SQLite test hook silently suppresses only `BEGIN`, the post raises `cannot commit - no transaction is active`. After close and reopen there is one message, two queued deliveries and a reset budget. A caller retry could duplicate the message.

The hub does not install this hook. Ordinary rejected operations rolled back correctly in the controls above. I would add a check for `db.in_transaction` immediately before yielding, in the shared transaction helper. A related injected case left a transaction open when both commit and rollback were silently suppressed. After a previously failed write, shutdown appeared to reconcile the pending change to an attached session. Reopening showed the old record because connection close discarded the open transaction. Verify that the rollback at `agent_room/hub.py:1427–1434` actually ended the transaction before treating later writes as durable.

Run this from the tested revision. The final assertion deliberately checks the rollback guarantee. It fails with `(1, 2, 0, 10)` instead of `(0, 0, 1, 0)` for message count, delivery count, pause flag and remaining credits.

```sh
uv run --locked python - <<'PY'
import asyncio, sqlite3, tempfile
from contextlib import closing
from pathlib import Path
from agent_room.fake import FakeAdapter
from agent_room.hub import DB_NAME, Hub

async def run():
    with tempfile.TemporaryDirectory() as home:
        h = Hub(home, FakeAdapter)
        try:
            h.add_profile("claude", "main")
            h.lock_provider("claude", "main")
            room = h.create_room("demo", home)
            for name in ("a", "b"):
                h.create_agent(room, name, "claude", "main")
            h.db.execute("UPDATE rooms SET paused=1, auto_turns_left=0")
            h.db.set_authorizer(lambda op, arg, *_: sqlite3.SQLITE_IGNORE
                if (op, arg) == (sqlite3.SQLITE_TRANSACTION, "BEGIN") else sqlite3.SQLITE_OK)
            try:
                await h.post(room, None, ["a", "b"], "sample")
            except sqlite3.OperationalError as error:
                print(error)
            else:
                raise AssertionError("expected the injected transaction to fail")
        finally:
            h.db.set_authorizer(None)
            await h.close()
        with closing(sqlite3.connect(Path(home) / DB_NAME)) as db:
            row = db.execute("SELECT (SELECT count(*) FROM messages), "
                             "(SELECT count(*) FROM deliveries), paused, auto_turns_left FROM rooms").fetchone()
            print(row)
            assert row == (0, 0, 1, 0), row

asyncio.run(run())
PY
```

### F2 · Two test errors depend on SQLite statement caching

**Confirmed test portability issue.** The SQLite 3.46.1 run produced `HubError` at these two assertions after a fault hook was removed.

- `tests/remediation3_m1.py:708–730` · `test_a_revocation_holds_whichever_step_of_it_storage_refuses`, subtest `answer`, raised `no agent 3` on retry at line 729.
- `tests/remediation3_m1.py:831–852` · `test_a_token_that_cannot_be_checked_is_refused_not_an_error` raised `not authorized` at line 848.

The same two errors occurred without development flags. In an isolated SQLite table holding 42, a test hook masked a read. After removing the hook, reusing the same statement still returned NULL on 3.46.1, while fresh SQL returned 42. On 3.53.1 both returned 42. With caching disabled in the diagnostic process alone, all 52 round 3 tests passed on 3.46.1. The attached-creation retry control also needed a fresh statement on that runtime. These tests change SQLite hooks that the production hub never installs. Isolate hook changes in the test harness or run them on a connection with statement caching disabled.

```sh
# Use the comparison interpreter linked to SQLite 3.46.1.
uv run --locked --python /usr/bin/python3.13 python -m unittest -v tests.remediation3_m1
uv run --locked --python /usr/bin/python3.13 python - -v tests.remediation3_m1 <<'PY'
import functools, sqlite3, unittest
sqlite3.connect = functools.partial(sqlite3.connect, cached_statements=0)
unittest.main(module=None)
PY
```

**Fixture cleanup.** CPython 3.13 also reported two unclosed database warnings when R11 and R15 ran alone. The missing file interrupts each fixture before its explicit close (`tests/reverification_m1.py:153–160, 195–203`). No hub has opened at that point. Keep the original audit files intact. Use `contextlib.closing` for future SQLite fixtures.

## Limits

This verdict covers functional behavior with the tested fake adapters. Delivery is at least once if a turn is accepted before its acknowledgement fails. A real power loss, an arbitrary corrupt database with an exact schema, and storage silently returning incorrect data were outside this functional run. Schema compatibility does not certify row contents. Native vendor CLIs, provider sandboxes, real accounts, Apple Silicon and macOS directory locking remain unverified. The functional totals exclude mutation experiments and the unpublished reviewer scripts described in §11.
