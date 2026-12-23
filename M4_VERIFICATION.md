# M4 independent verification

**HOLD** for steps 1–4. [AC-21](M4_PLAN.md#L165) requires a mutation for each named protection in AC-5, AC-7, AC-9 and AC-15. All 108 listed mutations were detected, but the catalog omits two required checks. AC-1 through AC-20 passed. I found no incorrect pass in 140 independently traced requests.

| Revision | Commit |
| --- | --- |
| `claude/inspiring-dijkstra-kq6xbp` tip verified 2026-12-23 | [`76217809a9e5f03e5fb74d4e390dca3eb41b09c2`](https://github.com/smalllimez-oss/agent-room/commit/76217809a9e5f03e5fb74d4e390dca3eb41b09c2) |
| `main` and merge base | [`d3d0186b49cd615ed44bf7803310989056ccff3e`](https://github.com/smalllimez-oss/agent-room/commit/d3d0186b49cd615ed44bf7803310989056ccff3e) |

I used [the plan](M4_PLAN.md#5-acceptance-criteria) as the acceptance contract, read [the architecture](ARCHITECTURE.md) and [implementation notes](M4_IMPLEMENTATION.md), and ran the checks from a clean worktree at the reviewed tip. All project fixtures were disposable. All agent CLIs were simulated. AC-22 and the new page were excluded. The existing M3 page remains part of AC-20.

## Why AC-21 is on hold

1. **AC-9 output length.** [The verifier](agent_room/verify.py#L459-L468) caps the stored output at 4,000 characters. [A9g–A9j](tests/m4_mutations.py#L107-L110) change when output is scrubbed, which bytes are kept or how much memory it occupies. All still apply the final character limit. No other listed case relaxes it. [The functional test](tests/m4_verify.py#L989-L1008) does assert the cap.
2. **AC-7 unresolved references.** [The hub](agent_room/hub.py#L1370-L1371) must refuse a name that resolves to no commit, leaving no run. [A7a–A7o](tests/m4_mutations.py#L81-L96) cover other refusals, including restricted agent syntax, missing human input, ambiguity and object identity. None independently undoes the ordinary unknown-name refusal. [The functional test](tests/m4_verify.py#L722-L745) exercises it.

Add cases for these requirements and run them through the complete suite with passing controls. Require a failure of the relevant assertion for each. An unrelated timeout supplies no evidence. These are gaps in the required mutation coverage. Both behaviors worked in the functional checks.

## Did the approved commands actually run?

I used a separate temporary harness with a fake agent over the loopback MCP server. Each request got a distinct commit and tracked marker. I compared the MCP answer and the full permission input with the fixture's SHA and exact command strings. I left uncommitted work, advanced the agent branch and changed both room commands before the decision. The run stayed waiting with no checkout or stage record.

The fixture recorded its process ID, time, full `HEAD`, tree ID, tracked data, working directory and Git status at the start of each stage. Each shell used `exec` so Linux `strace -f -e trace=exit_group` could independently match that PID to its exit or signal. I compared these records with the row and message, then reread the database after close. I tested seven ways to name the commit, including an omitted ref, `HEAD`, qualified branch, full SHA, ten-digit prefix, annotated tag and remote-tracking branch.

| Per identity | Requests | Observed outcome |
| --- | ---: | --- |
| Successful, with and without setup | 14 | 21 command processes exited 0 |
| Setup or test failure | 28 | 7 setup exits of 19, 7 test exits of 37, 14 signal exits reported as 143 |
| Cancellation | 21 | 7 waiting, 7 in setup, 7 in tests. The 14 active stages were killed |
| Human denial | 7 | No command started |

Across UID 1000 and UID 0, **28 of 140 requests passed**. All 168 observed command processes started after approval at the expected commit and tree with the expected file and a clean checkout. Every pass had all required zero exits. A failed setup never started tests. Each run had one distinct linked test message. Denials and cancellations had no exit code.

I also held an approved request in the queue, changed the project branch and commands, then released the queue. It ran the approved snapshot. A new request saw the new SHA and failed in the new setup. An interrupt during an active command let it finish. I shut down with a final request awaiting permission. Two successive reopens kept the five outcomes and started nothing.

[`Hub.verify` and `_carry_out`](agent_room/hub.py#L1345-L1407) capture the SHA and commands, recheck permission and serialize runs. [The runner](agent_room/verify.py#L471-L506) checks out the SHA once, then executes setup and tests in the same working directory. [The final transaction](agent_room/hub.py#L1435-L1461) links the verdict to the run. The [schema check](agent_room/schema.sql#L100-L119) ties `passed` to zero. The implementation trusts approved setup to prepare the checkout. It does not independently attest to unchanged files between stages or the quality of the tests.

## Worktrees and cleanup

I repeated creation, separate commits, stop, hub restart and reuse on a main checkout and on a linked checkout, with spaces in the paths and packed refs. Each identity used two agents per project and four approvals per project. I compared paths, modes and file digests in both checkouts and both agent worktrees before and after verification. Their contents and the original dirty status remained intact. A neighboring file in the hub home survived. The run directory disappeared after each result.

The existing AC-2 through AC-5 regressions exercise the deny rules, project configuration, path handling and cleanup of partial starts. I checked the code against the stated division of responsibility in [§9](ARCHITECTURE.md#9-supervised-permissions) and [§10.1](ARCHITECTURE.md#101-in-the-product-results-that-dont-depend-on-the-agents-word). The hub uses a separate Git view and fills worktrees in its own staging directory. A failed start also has to clean up its own partial work. The tests concern hub operations. They do not establish general filesystem isolation for arbitrary same-user programs. Approved commands run without a sandbox, and the documented limits on shell paths, provider controls and processes that leave a session apply. This review used functional checks and the existing regressions, with no separate penetration test.

## Acceptance criteria

The counts are test methods in `tests.m4_verify` and M4 mutation definitions by criterion. Detection evidence follows the table.

| AC | Tests | Cases | Result and evidence |
| --- | ---: | ---: | --- |
| AC-1 | 1 | 2 | Pass. Simulated Claude and Codex committed separately. Branches, starting SHA, private directory mode, reuse and original status checked. |
| AC-2 | 1 | 4 | Pass. Own absolute paths reached approval. Protected file paths were denied across spellings, resolutions and remembered permission. |
| AC-3 | 8 | 10 | Pass. Existing branch, directory and missing recorded path refused. Plain rooms stayed plain. Checked deletion inventory and fixture preservation. |
| AC-4 | 6 | 10 | Pass. Stop cleaned up the held start within 10 seconds. A killed start required confirmation and refused the leftover branch. |
| AC-5 | 9 | 13 | Pass for the specified fixtures. Project programs stayed idle. User filter ran. Git and command environments, correct repository and project preservation checked. |
| AC-6 | 1 | 2 | Pass. MCP responded before approval, the approved commit ran after branch movement, and the result reached the next turn. |
| AC-7 | 8 | 15 | Pass. Refusal reasons, absence of a run, concurrent requests, attached sessions, broker policy and command validation checked. |
| AC-8 | 2 | 3 | Pass. A room allow followed commits. Either command change needed approval. Global allows were refused by both paths. |
| AC-9 | 9 | 18 | Pass. Clean checkouts, serialized rooms, output limits, redaction and hub verdict lines checked. See timing note below. |
| AC-10 | 1 | 1 | Pass. One human turn plus ten automatic turns. The next delivery remained queued. |
| AC-11 | 1 | 2 | Pass. A child holding output open did not delay a zero exit past five seconds. |
| AC-12 | 1 | 2 | Pass. Setup and test exits, signal conversion, short-circuiting and setup process cleanup checked. |
| AC-13 | 1 | 2 | Pass. The shortened shared deadline covered checkout, setup and tests. |
| AC-14 | 1 | 1 | Pass. A missing queued project produced `error` with `GitError`. |
| AC-15 | 7 | 8 | Pass. Denial, stop, interrupt, new deny and revocation prevented pending work. Active work continued. |
| AC-16 | 1 | 1 | Pass. Cancellation in all three open states left no pending permission. |
| AC-17 | 1 | 1 | Pass. Shutdown within ten seconds preserved prior cancellation and recorded other interruptions before reopen. |
| AC-18 | 2 | 3 | Pass. Killed hub during tests and checkout. Processes ended, the new hub settled open rows, and no new agent turn began. |
| AC-19 | 1 | 1 | Pass. A storage failure left no pass message. Request, cancellation and restart each recovered the row as interrupted. |
| AC-20 | — | — | Pass. The baseline counts, ten error IDs, unedited M3 suite and both auxiliary programs matched the plan. |
| AC-21 | — | 99 + 9 | **Hold.** The catalog lacks the two required cases described above. |

## Every change to an accepted test

I compared every tracked path under `tests/` at both commits. Of 56 base files, 52 have the same blob and mode. None were deleted. The three additions are `m4_verify.py`, `m4_child.py` and `m4_mutations.py`. I read every hunk of the four edited files and compared test method names and assertion and skip calls by syntax tree. **No accepted test was weakened.**

| File | Review |
| --- | --- |
| [remediation2_m1.py](tests/remediation2_m1.py) | The two exact tool-list comparisons add `request_verification`. The original three tools still get their entire policy loop for both caller kinds with the original totals. AC-7 covers the new tool and attached-session refusal separately. The closed-hub matrix adds all three public methods. All 56 test names and 255 assertion calls remain. |
| [remediation3_m1.py](tests/remediation3_m1.py) | Current schema 4 becomes 5, future schema 5 becomes 6 in both fixture and error, and both same-number fixtures use 5. Exact table equality adds `test_runs`. All 52 test names and 257 assertion calls remain. I also built schema 4 from the pinned base and verified two refusals with unchanged files on both identities. |
| [remediation_mutations.py](tests/remediation_mutations.py) | S04 now matches schema 5. The wrong replacement stays 3. |
| [fakes/_scenario.py](tests/fakes/_scenario.py) | Added the documented shell step, its import and failure handling. A nonzero shell status fails the scenario. No existing step or expectation changed. |

## Execution details and results

Linux x86-64, Debian 13, CPython 3.12.14, SQLite 3.53.1, Git 2.56.1, `/bin/sh` provided by dash. UID 1000 was the ordinary account. UID 0 was root inside a fresh Linux user namespace mapped to that account. I had no host-root session or macOS machine. I used private temporary homes and project directories. For the separate runs a parent process collected orphaned children on this Linux guest. Test code and production files stayed unchanged on disk.

| Check | UID 1000 | UID 0 in namespace |
| --- | --- | --- |
| M4, separate runs | 62/62 in 84.99 s | 62/62 in 83.22 s |
| Thirteen M1 and M2 suites | 313 run, 303 passed, 10 expected errors | Same |
| M3 unedited, Chromium 153 headless | 31/31 in 106.18 s | 31/31 in 106.82 s |
| `tests.superseded`, `tests.audit_mutations` | Both exit 0 | Both exit 0 |

I compared the actual ten error IDs with the unchanged `tests.superseded.SUPERSEDED` set. Two came from `reverification_m1` and eight from `audit_m1_round2`. There were no other failures, skips or unexpected successes. The suite list includes `tests.m2_remediation` as in architecture §10.2.

**Timing and browser notes.** While other suites were active, two subcases of the normal user's long-output test reached its 15-second polling limit. Both passed in each separate run without timeout changes. A separate producer wrote 50 MiB plus a final line. Both runs retained exactly 4,000 characters including that line. After warmup I sampled hub RSS every 10 ms. Peak increases were 40,960 and 53,248 bytes respectively, with peak traced Python allocations below 0.43 MB. A sample can miss a brief peak.

Playwright 1.63.0's browser CDN returned 403. The initial full Chromium 156.0.8078.79 runs under load failed M3's frame and conversation checks for both identities and its demo check for UID 0. The first two reproduced on the base in the same environment. I used the Chromium 153.0.8010.0 headless binary packaged in `@sparticuz/chromium@153.0.0` for the separate runs. This matches the intended major version. The suite, page and its timeouts were unchanged. Browser and load both changed, so these results do not isolate a single cause.

**Mutation evidence.** The namespace-root run used three workers. All 14 controls were clean after excluding the named superseded cases. Every fragment matched exactly once. The runner completed 216 mutated suite executions, comprising 99 full M4 suites and 9 × 13 older suites. It exited 0 and reported **108 detected, 0 survived, 0 without a result**. I checked the failing test names as well as the totals. Subtest failures can outnumber methods.

I set aside failures in the long-output test when interpreting the parallel run. The other tests still detected 95 M4 cases. I then ran A9g through A9k separately, each against all 62 tests with tracebacks. A9g, A9h and A9i failed the redaction check at line 1005 in three, two and one subcases respectively. A9j used 215,897,914 traced bytes against the 20,000,000 limit at line 1003. A9k failed the path display check at line 1007 and the environment check at line 703. No suite timeout counted as detection.

Of the 99 listed M4 cases, 95 were detected by a test of their own criterion. A3e was detected under AC-4, AC-9 and AC-18, A3i under AC-1, and A4c and A9l under AC-3.

| Inherited case | Suites that detected it |
| --- | --- |
| H01a | remediation |
| H02a | original, audit, remediation, reverification, remediation2, audit2, remediation3 |
| H02c | audit, reverification, remediation2, audit2 |
| H03a | audit |
| XCMD | remediation, remediation2 |
| R08a, V01e | remediation2 |
| R08b | reverification, remediation2, m2_contract |
| W03 | remediation3 |

### Reproduction

From the reviewed revision, use a private temporary home, an available headless Chromium and the locked dependencies. Run the suites separately to limit timing noise. The baseline uses the thirteen entries of `tests.remediation_mutations.SUITES` without mutation. The first entry uses unittest discovery. Compare the error IDs separately because the mutation controls omit superseded tests from their failure counts.

```sh
uv sync --locked --group ui
.venv/bin/python -m unittest -v tests.m4_verify
.venv/bin/python -m unittest discover -s tests -t .
.venv/bin/python -m unittest tests.audit_m1 tests.remediation_m1 tests.reverification_m1 \
  tests.remediation2_m1 tests.audit_m1_round2 tests.remediation3_m1 tests.remediation4_m1 \
  tests.m2_gate tests.m2_process tests.m2_contract tests.m2_e2e tests.m2_remediation
.venv/bin/python -m unittest -v tests.m3_ui
.venv/bin/python -m tests.superseded
.venv/bin/python -m tests.audit_mutations
MUTATION_JOBS=3 .venv/bin/python -m tests.m4_mutations
```
