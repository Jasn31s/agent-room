# M4 independent re-verification 2

**ACCEPT** steps 1–4 at [`3166b0bf346b1d05ddd3d1ea861bd62acb4a241d`](https://github.com/smalllimez-oss/agent-room/commit/3166b0bf346b1d05ddd3d1ea861bd62acb4a241d), branch `claude/inspiring-dijkstra-kq6xbp`. This closes [the HOLD at 7621780](M4_REVERIFICATION.md). AC-22 is outside this decision. Only simulated CLIs and temporary repositories were used.

* **Unknown ref.** A7p substitutes an all-zero ID when resolution returns no commit. The ordinary missing name `nope` reached the [expected refusal](https://github.com/smalllimez-oss/agent-room/blob/3166b0bf346b1d05ddd3d1ea861bd62acb4a241d/tests/m4_verify.py#L909-L915) without raising. A7bt and A7bu isolate the human and agent paths. A7q accepted an existing `-x` branch, and A7ak failed the MCP rejection of `-main`.
* **Retained output.** A9x removes only the final slice. [The length assertion](https://github.com/smalllimez-oss/agent-room/blob/3166b0bf346b1d05ddd3d1ea861bd62acb4a241d/tests/m4_verify.py#L1418-L1426) measured 49,074 and 54,085 against 4,000. Both large-output subcases failed at line 1420. Peak memory and redaction have separate checks.
* **Monitor and opening verdict.** A5o and A5aa each produced only `ran-fsmonitor` in the hook/monitor fixture at first start and execution, respectively. A9w failed line 151 because `: failed` was missing from the first line. A9f separately failed line 153 on the closing line.

## AC-21 · Protection by protection

I checked the [plan](https://github.com/smalllimez-oss/agent-room/blob/3166b0bf346b1d05ddd3d1ea861bd62acb4a241d/M4_PLAN.md#L138-L169) against the [implementation list](https://github.com/smalllimez-oss/agent-room/blob/3166b0bf346b1d05ddd3d1ea861bd62acb4a241d/M4_IMPLEMENTATION.md#L96-L216), [substitutions](https://github.com/smalllimez-oss/agent-room/blob/3166b0bf346b1d05ddd3d1ea861bd62acb4a241d/tests/m4_mutations.py) and [actual assertions](https://github.com/smalllimez-oss/agent-room/blob/3166b0bf346b1d05ddd3d1ea861bd62acb4a241d/tests/m4_verify.py). All listed labels and ranges resolve. There are 383 distinct M4 substitutions across AC-1 through AC-19, plus nine inherited cases. Every fragment matched exactly once, including the parent catalogs. The four priority groups contain 89, 78, 86 and 78 cases respectively. The following examples cover each named protection. Line numbers refer to the pinned test file.

| Protection | Cases replayed | Relevant observation |
| --- | --- | --- |
| AC-5 · Hook, monitor, shared attributes filter, remote helper, filter via an agent's replacement Git directory | A5z/ax/n, A5o/ag/at/aa, A5p/ag/at/ab, A5bb/am/q/ah, A5av/r/at/au | Marker set at 660, checked across start, request, missing SHA and run. On the missing SHA A5at triggered post-index-change and the monitor, as distinct from post-checkout in the checkout cases. |
| Correct repository despite another Git directory, stray GIT_DIR or linked worktree | A5d/ac/ad, A5ao/ap/ai/t, A5cj/ck | Wrong initial files, wrong pinned commit or tested output, acceptance of a foreign-only commit, or a write in the wrong repository at 683, 690, 694, 819, 849, 852, 865–866. A5aw stopped at a branch collision in the other repository here. I did not count that as a file assertion. |
| User filter runs without seeing hub data. Setup and tests get the intended environment and empty private directories | A5v/s, A5f/ae/br/af/w/x | Missing user filter or visible synthetic marker at 857–858. Wrong names, PATH checksum, locations or contents at 694. |
| Project branches, configuration and push destination stay unchanged | A5h/y/g | The before/after snapshot at 663 caught changed refs or config. |
| AC-7 · Reason and no run or other work. Missing command, repository, commit, leading dash, agent HEAD~1 or @, absent human ref | A7x/y/z, A7a/b/p/q/ak/r/s/d | Wrong reason, leftover row or task, or missing refusal at 912–915 and 980. |
| Attached session, unfinished run in each state, simultaneous calls | A7t/u/w/aq/v | The attached request, exact number accepted, and second refusal at 1028 and 1048–1059. |
| Tool denial, CLI's own unclassified verify, command validation | A7h/am/j/af/k | Policy rejection, actual CLI response and both command slots at 1090–1094 and 1166–1174. |
| AC-9 · Ignored build, adjacent files, HOME and TMPDIR, repository residue or a cached result | A9s/t/ad/by/aq/ba | A later failure turned into a pass, repository state survived, or the alternating outcomes changed at 1213–1219. |
| Read-only trees, removing links and leaving their targets alone | A9c/aj/br/u/ap/a/l | Directory listing at 1284, leftover root at 156, target snapshot at 1249 or failed clean start at 1257. |
| Writer left at the previous path and per-run random names | A9ax/ay | A failing check passed at 1234 with a reused path. The time-derived names failed the length/prefix check at 1237. I checked the random source separately. |
| No overlap across rooms, including checkout and cleanup | A9d/ah/bk/bl/cd, A11c | The command sequence failed at 1351, the separate group wrote across the boundary at 1359, or cleanup overlapped at 1370. A focused A9ah run stalled at 1348. Only the complete run's order assertion at 1351 is credited. |
| Blank lines, forged pass, opening and closing verdict | A9e/v/ab/z/w/f | Missing line marks, extra line breaks, wrong failed status or mismatched verdicts at 1382–1383, 1379, 151 and 153. |
| Peak allocation, retained length, key split at the cut, hidden folder and disk copies | A9j/x/g/k/at/be | Independently failed the 20 MB comparison, 4,000 limit, synthetic marker, path substitution or file check at 1418–1429. |
| AC-15 · Human refusal, per-run approval, denial state, reason, message and no command | A15a/ao/k/p/q/r/z | Wrong state, reason, message, command marker or call count at 152, 1535–1536 and 1558. |
| Stop or interrupt before start. No new turn on either CLI | A15i/l/j/ba/x/y | Waiting or queued instead of denied, an unexpected delivery or an unexpected CLI line at 1585, 298–304, 1142 and 197. |
| Added denial and revoked allow, with a reason and no command | A15e/m/s/f/n/bd | Unexpected approval prompt, actual command marker or denial mismatch at 184–186. |
| A started run survives stop and interrupt | A15g/o | The final state was no longer passed at 1661, including interrupt on each simulated provider. |

The notation A5z/ax/n means A5z, A5ax and A5n. The table groups related cases without claiming a complete Cartesian product.

## What I ran

* The full, unedited 70-test suite for **19 labels** with passing controls, through `python -m tests.m4_mutations`. The labels were `A5o A5aa A7p A7q A7ak A9a A9l A9w A9x A9ah A9ax A9ay A11b A11c A11d A15j A15o A18a A18d`. I retained 17 completed results from the first batch and ran the final two separately with a fresh control after the workspace resumed.
* **121 focused executions covering 117 distinct labels**, using the catalog's substitutions in separate processes and selecting the unchanged test method directly. I checked the failure site and subcase. These overlap the full runs, for **118 distinct M4 labels** overall, including all 18 whose replaced fragments intersect changed production lines. This is a sample of the catalog.
* Each of the nine inherited cases in a detecting suite, with the corresponding clean controls. H01a in remediation, H02a in original, H02c and H03a in audit, XCMD, R08a and V01e in remediation2, R08b in reverification, and W03 in remediation3. W03 reached the accepted test's missing-turn assertion by waiting. I reran one observing suite per case.

**Process-case attribution.** I required a completed suite and checked the behavior behind wait failures separately. I did not score a suite timeout. A11c and A11d left live processes at the shared assertion on line 157, including the child started after the first scan. For A11b the child-reaping command passed in 0.93 s in the control. At 5.205 s the mutant was still running without a verdict, with the watcher shell as its child. For A18a and A18d I also counted live processes after SIGKILL at 5.1 s. The control had zero, A18a had four and A18d had three, including GNU timeout, the test process and the sleeper. This verifies the precise condition behind the five-second check at line 633.

## Independent production checks

I compared the production tree to [the previous pin](https://github.com/smalllimez-oss/agent-room/commit/76217809a9e5f03e5fb74d4e390dca3eb41b09c2). Only [hub.py](https://github.com/smalllimez-oss/agent-room/blob/3166b0bf346b1d05ddd3d1ea861bd62acb4a241d/agent_room/hub.py#L1357-L1364), [verify.py](https://github.com/smalllimez-oss/agent-room/blob/3166b0bf346b1d05ddd3d1ea861bd62acb4a241d/agent_room/verify.py#L480-L516) and the new [session.py](https://github.com/smalllimez-oss/agent-room/blob/3166b0bf346b1d05ddd3d1ea861bd62acb4a241d/agent_room/session.py) changed. I used an external harness with disposable Git projects, a real loopback room server, the fake adapter and the hub's public methods. I checked the run table, messages, filesystem and operating system processes independently of the M4 assertions.

* **Refs.** I made an actual branch named `-release`. I tried `-release`, `-`, `--all`, `--absent`, a missing name and a missing 40-digit SHA as the human, directly as a simulated agent and through its MCP tool. All 18 requests gave the appropriate refusal. There were zero run or permission rows, pending approvals, active runs or agent turns. The full ref `refs/heads/-release` and the full SHA both selected the correct commit and passed.
* **Folders.** Eight runs of the same commit used eight distinct mode-0700 directories under `verify/`. I checked the name against the code's `secrets.token_hex(8)`, then recorded paths from inside each command. Files left in the checkout, its parent, HOME and TMPDIR never reached the next run. Setup and its tests shared the same folder and saw the expected setup residue. Their sessions differed and setup's processes were gone before the tests. Each finished run had one matching verdict and no remaining `verify/`.
* **Sessions.** I ran GNU `timeout 60 <python> <temporary test program> …`. GNU timeout made a second process group. The program put a further sleeper in a third group in the same session and could finish while that sleeper still held the output pipe. I confirmed the timeout process, program and sleeper were live before each check. I sampled by session ID and counted every non-zombie process. Bare `timeout 60` has no command operand. I checked that separately and the hub recorded `failed` with GNU's exit status 125.

| Ending | Live before → after | Observed result |
| --- | --- | --- |
| Normal exit with a child left behind | 6 → 0 | Five passes, status 0 in 0.938–1.146 s. The setup-plus-test pass took 1.464 s. |
| Human cancellation | 6 → 0 | `cancelled`, no exit status |
| Hub time limit lowered to 3 s in the fixture | 6 → 0 | `timed out` during tests in 3.29 s, no exit status |
| SIGKILL to a separate hub | 6 → 0 | Session empty in 0.285 s, checked before restart. The new hub recorded the running, queued and waiting runs as `interrupted` with no retry or delivery. |

[The hub](https://github.com/smalllimez-oss/agent-room/blob/3166b0bf346b1d05ddd3d1ea861bd62acb4a241d/agent_room/verify.py#L102-L122) kills the original group and then sweeps the session. [The watcher](https://github.com/smalllimez-oss/agent-room/blob/3166b0bf346b1d05ddd3d1ea861bd62acb4a241d/agent_room/verify.py#L49-L53) can do the sweep when the hub dies. The helper uses `ps`, checks actual session membership with `getsid` and repeats for children started during cleanup. It stops after at most 100 scans. A missing `ps` leaves only group cleanup. The guarantee concerns live members of the original session. A process that deliberately starts a different session is outside that guarantee. Random folders address reuse of a previous path. They do not sandbox code that searches for another run. These are Linux results.

## Accepted suites and test strength

| Check | Result |
| --- | --- |
| 13 M1/M2 suites | 313 run, 303 pass. The two errors in `reverification_m1` and eight in `audit_m1_round2` exactly matched the ten IDs from `tests.superseded`. No other errors, failures or skips. |
| `tests.superseded` and `tests.audit_mutations` | Both exited 0. P1, P2 and P3 each failed their intended control with the mutation enabled. All three controls passed separately without mutations. |
| `tests.m3_ui` | 31/31 passed on the isolated rerun. The first run under load failed AC-5, one AC-7 provider subcase and the demo. I reran the entire file unchanged. |
| `tests.m4_verify` | 70/70 passed, without skips, in 581.221 s. |

All 56 accepted test files have identical Git blobs and modes at `7621780` and the reviewed commit. I also compared them directly with [the M3 base](https://github.com/smalllimez-oss/agent-room/commit/d3d0186b49cd615ed44bf7803310989056ccff3e). Of the 56, 52 are identical, including the whole page suite. I reviewed every hunk of the four differences against [section 4](https://github.com/smalllimez-oss/agent-room/blob/3166b0bf346b1d05ddd3d1ea861bd62acb4a241d/M4_PLAN.md#L125-L131).

* `remediation2_m1.py` keeps both exact tool lists, adds `request_verification`, retains the existing policy checks and adds three methods to the closed-hub checks. AC-7 exercises the new tool's policy.
* `remediation3_m1.py` still compares the exact table set, now including `test_runs`. The current and later schema fixtures move from 4 and 5 to 5 and 6. Both test modules retain their method sets and assertion counts.
* `remediation_mutations.py` retargets S04 to schema 5 and still substitutes the wrong version 3.
* `fakes/_scenario.py` adds a shell step that fails on nonzero status. Existing steps are unchanged.

**No accepted test got weaker.** The only test files changed since the HOLD are the three M4 files. M4 grew from 62 to 70 tests. Its mutation subprocess limit rose from 400 to 600 s, and the long-output test now allows 60 s for completion instead of 15. The specified process deadlines and the memory and output assertions remain in place.

## Reproduction notes

Linux x86-64, UID 1000, CPython 3.12.14, SQLite 3.53.1, Git 2.56.1, GNU timeout 9.7, Playwright 1.63.0 and Chromium headless shell 153.0.8010.0. I used the locked UI group. I used private PID namespaces and a reaper for the repeated process tests to collect exited children. The reaper did not intervene in live sessions. I made no changes to tracked source or tests.

<details>
<summary>Focused replays by test method location</summary>

Each row links to the original method in the reviewed revision. I applied each stock catalog case separately in memory, including in child hubs through the runner's environment variable, and collected the failing assertion or error.

| Method at line | Case IDs |
| --- | --- |
| [271](https://github.com/smalllimez-oss/agent-room/blob/3166b0bf346b1d05ddd3d1ea861bd62acb4a241d/tests/m4_verify.py#L271) | A15j, A15x, A15y |
| [706](https://github.com/smalllimez-oss/agent-room/blob/3166b0bf346b1d05ddd3d1ea861bd62acb4a241d/tests/m4_verify.py#L706) | A5aa, A5ag, A5at, A5ax, A5n, A5o, A5z |
| [773](https://github.com/smalllimez-oss/agent-room/blob/3166b0bf346b1d05ddd3d1ea861bd62acb4a241d/tests/m4_verify.py#L773) | A5ab, A5ag, A5at, A5p |
| [785](https://github.com/smalllimez-oss/agent-room/blob/3166b0bf346b1d05ddd3d1ea861bd62acb4a241d/tests/m4_verify.py#L785) | A5ah, A5am, A5bb, A5q |
| [809](https://github.com/smalllimez-oss/agent-room/blob/3166b0bf346b1d05ddd3d1ea861bd62acb4a241d/tests/m4_verify.py#L809) | A5ac, A5ad, A5at, A5au, A5av, A5aw, A5d, A5r |
| [832](https://github.com/smalllimez-oss/agent-room/blob/3166b0bf346b1d05ddd3d1ea861bd62acb4a241d/tests/m4_verify.py#L832) | A5ae, A5af, A5ai, A5ao, A5ap, A5br, A5f, A5s, A5t, A5v, A5w, A5x |
| [860](https://github.com/smalllimez-oss/agent-room/blob/3166b0bf346b1d05ddd3d1ea861bd62acb4a241d/tests/m4_verify.py#L860) | A5cj, A5ck |
| [879](https://github.com/smalllimez-oss/agent-room/blob/3166b0bf346b1d05ddd3d1ea861bd62acb4a241d/tests/m4_verify.py#L879) | A5g, A5h, A5y |
| [937](https://github.com/smalllimez-oss/agent-room/blob/3166b0bf346b1d05ddd3d1ea861bd62acb4a241d/tests/m4_verify.py#L937) | A7a, A7ak, A7b, A7bt, A7bu, A7d, A7p, A7q, A7r, A7s, A7x, A7y, A7z |
| [1024](https://github.com/smalllimez-oss/agent-room/blob/3166b0bf346b1d05ddd3d1ea861bd62acb4a241d/tests/m4_verify.py#L1024) | A7t |
| [1032](https://github.com/smalllimez-oss/agent-room/blob/3166b0bf346b1d05ddd3d1ea861bd62acb4a241d/tests/m4_verify.py#L1032) | A7aq, A7u, A7v, A7w |
| [1084](https://github.com/smalllimez-oss/agent-room/blob/3166b0bf346b1d05ddd3d1ea861bd62acb4a241d/tests/m4_verify.py#L1084) | A7am, A7h |
| [1124](https://github.com/smalllimez-oss/agent-room/blob/3166b0bf346b1d05ddd3d1ea861bd62acb4a241d/tests/m4_verify.py#L1124) | A15ba |
| [1157](https://github.com/smalllimez-oss/agent-room/blob/3166b0bf346b1d05ddd3d1ea861bd62acb4a241d/tests/m4_verify.py#L1157) | A7af, A7j |
| [1170](https://github.com/smalllimez-oss/agent-room/blob/3166b0bf346b1d05ddd3d1ea861bd62acb4a241d/tests/m4_verify.py#L1170) | A7k |
| [1208](https://github.com/smalllimez-oss/agent-room/blob/3166b0bf346b1d05ddd3d1ea861bd62acb4a241d/tests/m4_verify.py#L1208) | A9ad, A9aq, A9ba, A9by, A9s, A9t |
| [1228](https://github.com/smalllimez-oss/agent-room/blob/3166b0bf346b1d05ddd3d1ea861bd62acb4a241d/tests/m4_verify.py#L1228) | A9ax, A9ay |
| [1239](https://github.com/smalllimez-oss/agent-room/blob/3166b0bf346b1d05ddd3d1ea861bd62acb4a241d/tests/m4_verify.py#L1239) | A9a, A9aj, A9ap, A9br, A9c, A9l, A9u |
| [1339](https://github.com/smalllimez-oss/agent-room/blob/3166b0bf346b1d05ddd3d1ea861bd62acb4a241d/tests/m4_verify.py#L1339) | A11c, A9ah, A9bk, A9bl, A9cd, A9d |
| [1372](https://github.com/smalllimez-oss/agent-room/blob/3166b0bf346b1d05ddd3d1ea861bd62acb4a241d/tests/m4_verify.py#L1372) | A9ab, A9e, A9f, A9v, A9w, A9z |
| [1391](https://github.com/smalllimez-oss/agent-room/blob/3166b0bf346b1d05ddd3d1ea861bd62acb4a241d/tests/m4_verify.py#L1391) | A9at, A9be, A9g, A9j, A9k, A9x |
| [1450](https://github.com/smalllimez-oss/agent-room/blob/3166b0bf346b1d05ddd3d1ea861bd62acb4a241d/tests/m4_verify.py#L1450) | A11c |
| [1465](https://github.com/smalllimez-oss/agent-room/blob/3166b0bf346b1d05ddd3d1ea861bd62acb4a241d/tests/m4_verify.py#L1465) | A11d |
| [1528](https://github.com/smalllimez-oss/agent-room/blob/3166b0bf346b1d05ddd3d1ea861bd62acb4a241d/tests/m4_verify.py#L1528) | A15a, A15k, A15p, A15q, A15r, A15z |
| [1545](https://github.com/smalllimez-oss/agent-room/blob/3166b0bf346b1d05ddd3d1ea861bd62acb4a241d/tests/m4_verify.py#L1545) | A15ao |
| [1569](https://github.com/smalllimez-oss/agent-room/blob/3166b0bf346b1d05ddd3d1ea861bd62acb4a241d/tests/m4_verify.py#L1569) | A15i, A15l |
| [1627](https://github.com/smalllimez-oss/agent-room/blob/3166b0bf346b1d05ddd3d1ea861bd62acb4a241d/tests/m4_verify.py#L1627) | A15g, A15o |
| [1664](https://github.com/smalllimez-oss/agent-room/blob/3166b0bf346b1d05ddd3d1ea861bd62acb4a241d/tests/m4_verify.py#L1664) | A15e, A15m, A15s |
| [1678](https://github.com/smalllimez-oss/agent-room/blob/3166b0bf346b1d05ddd3d1ea861bd62acb4a241d/tests/m4_verify.py#L1678) | A15bd, A15f, A15n |
| [1760](https://github.com/smalllimez-oss/agent-room/blob/3166b0bf346b1d05ddd3d1ea861bd62acb4a241d/tests/m4_verify.py#L1760) | A18a, A18d |

</details>
