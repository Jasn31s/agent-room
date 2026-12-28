# M4 independent re-verification 3

**HOLD** at [`27cf93d14dd37c070d78ea1fcc42f384fd7cca00`](https://github.com/smalllimez-oss/agent-room/commit/27cf93d14dd37c070d78ea1fcc42f384fd7cca00) on `claude/inspiring-dijkstra-kq6xbp`.

This review extends the [acceptance of steps 1–4 at `3166b0b`](M4_REVERIFICATION_2.md). I reviewed the [plan](https://github.com/smalllimez-oss/agent-room/blob/27cf93d14dd37c070d78ea1fcc42f384fd7cca00/M4_PLAN.md#L138-L196), [architecture](https://github.com/smalllimez-oss/agent-room/blob/27cf93d14dd37c070d78ea1fcc42f384fd7cca00/ARCHITECTURE.md#L1111-L1144) and [implementation notes](https://github.com/smalllimez-oss/agent-room/blob/27cf93d14dd37c070d78ea1fcc42f384fd7cca00/M4_IMPLEMENTATION.md#L251-L336) against the pinned source and my own runs.

## What blocks acceptance

1. **AC-21 depends on the file-creation mask.** All 73 control tests passed, yet **[A9bs](https://github.com/smalllimez-oss/agent-room/blob/27cf93d14dd37c070d78ea1fcc42f384fd7cca00/tests/m4_mutations.py#L556-L558) survived**. The [fixture](https://github.com/smalllimez-oss/agent-room/blob/27cf93d14dd37c070d78ea1fcc42f384fd7cca00/tests/m4_verify.py#L1240-L1256) inherits its child directory's mode from the process. The mutation sets the child to `0700`. With `umask 0077`, that is already the fixture's mode. With `umask 0022`, the same child starts at `0755` and the assertion at line 1250 catches the change. Both focused clean controls passed. Give that child an explicit initial mode distinct from the mutated value and check both masks.
2. **Cleanup must preserve outside permissions as well as contents.** The [cleanup code](https://github.com/smalllimez-oss/agent-room/blob/27cf93d14dd37c070d78ea1fcc42f384fd7cca00/agent_room/verify.py#L315-L365) uses directory descriptors and no-follow opens for traversal. The permission change lacks that same guarantee about which directory it affects. The [supplied replacement test](https://github.com/smalllimez-oss/agent-room/blob/27cf93d14dd37c070d78ea1fcc42f384fd7cca00/tests/m4_verify.py#L1326-L1346) checks the entries under the target twice. Its [snapshot](https://github.com/smalllimez-oss/agent-room/blob/27cf93d14dd37c070d78ea1fcc42f384fd7cca00/tests/m4_verify.py#L417-L418) omits the target directory's own mode. A9cq failed on the contents check. Bind permission changes to the intended directory and include its own mode in the regression.
3. **The human click must authorize the displayed commands.** The [page](https://github.com/smalllimez-oss/agent-room/blob/27cf93d14dd37c070d78ea1fcc42f384fd7cca00/agent_room/static/app.js#L511-L519) displays the saved pair. Its [request](https://github.com/smalllimez-oss/agent-room/blob/27cf93d14dd37c070d78ea1fcc42f384fd7cca00/agent_room/static/app.js#L410-L416) and the [web contract](https://github.com/smalllimez-oss/agent-room/blob/27cf93d14dd37c070d78ea1fcc42f384fd7cca00/agent_room/web.py#L43-L48) identify only the room and ref. The [hub](https://github.com/smalllimez-oss/agent-room/blob/27cf93d14dd37c070d78ea1fcc42f384fd7cca00/agent_room/hub.py#L1365-L1387) uses the commands current when it records the run. The server cannot compare them with the pair on screen at confirmation. Require a fresh confirmation if those commands have changed. The [agent approval path](https://github.com/smalllimez-oss/agent-room/blob/27cf93d14dd37c070d78ea1fcc42f384fd7cca00/agent_room/hub.py#L1390-L1409) uses the recorded SHA and command pair.

I observed no outside deletion, unauthorized execution or command mismatch in the clean runs. I used the supplied regressions and ordinary page workflows. The supplied swap test uses a deterministic mock. I did not run a new live process racing cleanup or develop an approval bypass.

## Runs on the pin

| Check | Independent result |
| --- | --- |
| `tests.m3_ui` | 96/96 passed in 739.371 s in isolation. The first run alongside other tests passed 95/96. The [demo](https://github.com/smalllimez-oss/agent-room/blob/27cf93d14dd37c070d78ea1fcc42f384fd7cca00/tests/m3_ui.py#L1004-L1012) waited five seconds for the simulated `pytest -q` request at line 1010. I reran the whole suite unchanged. |
| `tests.m4_ui` | 19/19 passed in 123.546 s. Discovery includes 18 named AC-22 tests and the [`tests()` dialog helper](https://github.com/smalllimez-oss/agent-room/blob/27cf93d14dd37c070d78ea1fcc42f384fd7cca00/tests/m4_ui.py#L59-L64). |
| `tests.m4_verify` | 73/73 passed in 221.993 s. |
| AC-22 mutations | 70/70 detected in focused executions with 16 passing method controls. |
| Mac fixes and related mutations | 57/58 detected with the default mask. All nine new cases, 14 of 15 revised cases, and all 34 additional cases were detected. A9bs was detected in the focused run under `0022`. |
| Namespace root | 8/8 passed in 7.086 s, covering both edited tests, cleanup paths and modes, replacement, cleanup failures and output path aliases. |

The [redesign's M3 page suite](https://github.com/smalllimez-oss/agent-room/blob/27cf93d14dd37c070d78ea1fcc42f384fd7cca00/tests/m3_ui.py) has mode `100644` and blob `f5d7ad70c6f432b265f14a2a880bc9ee4444af68` at `ce7349a`, the merge `06aadc2`, the review pin and the observed main `c9ce3cd`. The earlier `3166b0b` predates that redesign. No step 5 commit edited the suite. Since the merge the only production changes are in `web.py` and the three static page files. The hub, verifier, schema and adapters are unchanged since the Mac fixes.

## Approval and execution

Using the suite's browser and simulated CLI fixtures, I separately compared the commands shown by the page, both commands' own `git rev-parse HEAD` output, a temporary witness file, the run row and its linked test message. Saving commands alone created zero runs and no witness file.

| Action | Expected commit prefix | Observed |
| --- | --- | --- |
| Human entered the full SHA | `d7de77062a00` | Both commands reported the full SHA. One linked message, `passed`, exit 0. |
| Human selected the agent's branch | `526f1ef1dd22` | Both reported the branch commit. One linked message, `passed`, exit 0. |
| Agent asked, then human denied | `526f1ef1dd22` | Card matched the SHA and both commands. State went from `waiting` to `denied`. No witness at either point. |
| Agent asked again, human allowed once | `526f1ef1dd22` | Waiting with no witness. After approval both commands reported the expected full SHA. One linked message, `passed`, exit 0. Zero saved rules. |

The page offers a branch name or an explicit ref. For a branch, the hub resolves the selected name, and the result identifies the commit. The supplied [selection checks](https://github.com/smalllimez-oss/agent-room/blob/27cf93d14dd37c070d78ea1fcc42f384fd7cca00/tests/m4_ui.py#L191-L254) cover a same-name tag and changes to the list of agents. The [scope checks](https://github.com/smalllimez-oss/agent-room/blob/27cf93d14dd37c070d78ea1fcc42f384fd7cca00/tests/m4_ui.py#L432-L493) cover a global denial, an agent allow across commits, and refusal of a global allow with the request still waiting and zero rules saved. The [web checks](https://github.com/smalllimez-oss/agent-room/blob/27cf93d14dd37c070d78ea1fcc42f384fd7cca00/tests/m4_ui.py#L515-L531) require a human action naming an agent to return 400 without changing stored state. The [ending and output checks](https://github.com/smalllimez-oss/agent-room/blob/27cf93d14dd37c070d78ea1fcc42f384fd7cca00/tests/m4_ui.py#L309-L429) cover all seven endings, row-derived verdicts, inert output, recent runs and links to older messages.

## Mac fixes and accepted tests

The verifier and its test suite are identical across `f4e2986`, `6315aa6` and the pin. The project owner reported 73/73 on macOS at `6315aa6`. My results are from Linux. The [output fix](https://github.com/smalllimez-oss/agent-room/blob/27cf93d14dd37c070d78ea1fcc42f384fd7cca00/agent_room/verify.py#L512-L523) handles the longer path first. The [linked-home test](https://github.com/smalllimez-oss/agent-room/blob/27cf93d14dd37c070d78ea1fcc42f384fd7cca00/tests/m4_verify.py#L1489-L1500) passed on Linux, including 64 path pairs. A9ci failed at line 1500 when the ordering guarantee was removed.

I compared method syntax trees and read both edited tests against `3166b0b`. All 70 previous methods remain. Three new tests cover cleanup diagnostics, directory replacement and path ordering.

* [AC-3 source inventory](https://github.com/smalllimez-oss/agent-room/blob/27cf93d14dd37c070d78ea1fcc42f384fd7cca00/tests/m4_verify.py#L358-L393) retains exact equality, the caller checks and prior open/write entries. It replaces the old recursive removal with the three operations now used and adds the exact directory open. The inventory has the same strength for deletion and opens. It does not establish the permission invariant above.
* [AC-9 regular file and deep folder](https://github.com/smalllimez-oss/agent-room/blob/27cf93d14dd37c070d78ea1fcc42f384fd7cca00/tests/m4_verify.py#L1287-L1304) retains both run verdicts, absence of the folder, the common ending checks and the successful next run. The fixture builds at least 3,000 levels from inside out, checks that construction finished and checks the error log. **Timing is looser overall.** Construction, removal and ending now have separate 15-second waits. The previous test gave the run one 15-second wait. AC-9 has no 15-second end-to-end requirement. I also ran the [original test](https://github.com/smalllimez-oss/agent-room/blob/3166b0bf346b1d05ddd3d1ea861bd62acb4a241d/tests/m4_verify.py#L1286-L1293) unchanged against the pinned production module. It passed in 4.052 s on Linux.

## Mutation evidence

I compared each label, target file, original fragment and replacement with the accepted catalog. The M4 catalog grew from 383 to 462 labels. All fragments, including the inherited catalogs, matched once. I ran all 70 AC-22 mutations (60 JavaScript, seven web server, two CSS and one HTML), the nine new and 15 changed Mac cases, and 34 older cases related to cleanup or output. Other previously accepted cases were outside this rerun.

For the page, I used the repository's `tests.m4_mutations.in_this_process` with the unittest loader selecting the relevant unmodified method. For the verifier, I used the catalog's `apply` in a fresh process and selected the method on the pin. I also ran the selected methods clean. These are focused mutation runs. Both complete clean M4 suites ran separately. I also used the full runner for A9bs. I counted completed runs only and inspected the failures.

| Page check | A22 case suffix and failing line in [m4_ui.py](https://github.com/smalllimez-oss/agent-room/blob/27cf93d14dd37c070d78ea1fcc42f384fd7cca00/tests/m4_ui.py) |
| --- | --- |
| Commands and room changes | a 134, b 174, c 177, d 154, f 145, g 136, h 134, i 139, bg 184, bh 143, br 144 |
| Ref, branch and availability | e 234, j 266, k 98/216/224, l 216, m 201, n 247, o 98/224, p 249, bl 260, bm 268, bn 72, bo 202, bp 227, bq 216 |
| Run state and cancel | r 290/295, s 286, t 292/295, v 285, bi 289/296, bj 289/295 |
| Verdicts and reasons | aa 318, ab 365, ac 365, ad 318, ae 365, af 318, ag 318, ah 365, ao 318, be 365, bf 365 |
| Output, history and messages | w 421, x 421, y 390, z 390, ai 392, aj 398, ak browser error, al 421, am 427, an 421, bk 406 |
| Request, warnings, rules and API | q 523, ap 470, aq 449, ar 438, as 449, at 456, au 453, av 451, aw 465 |
| Workplace, layout and keyboard | u 597, ax 502, ay 511, az 507, ba 557/562, bb 565, bc 570, bd 589 |

A22g failed twice on command form visibility at line 136, before the run-button check at 153. A22l also hit waits, but line 216 independently caught a mismatch in the ref, SHA and output comparison. For A22ak the browser rejected an HTML operation requiring TrustedHTML. The [browser error check](https://github.com/smalllimez-oss/agent-room/blob/27cf93d14dd37c070d78ea1fcc42f384fd7cca00/tests/m3_ui.py#L65-L68) caught it. I did not credit the missing update at line 405 as proof of safe rendering.

| Verifier cases | Evidence in [m4_verify.py](https://github.com/smalllimez-oss/agent-room/blob/27cf93d14dd37c070d78ea1fcc42f384fd7cca00/tests/m4_verify.py) |
| --- | --- |
| A9ci–A9cq | Path ordering 1500, depth and non-directory cleanup 1298–1299, diagnostics 1320, descriptor count 1221, continuing cleanup 1322, outside files 1391 and replacement 1343. Both depth and non-directory cases produced an error-log assertion in addition to an expired wait. |
| Revised A9b, c, r, u, y, aa, ae, aj, al, ax, ay, bs, bu, bv, bw | Leftover path 156, outside snapshot 1250, child-process result 1285, file modes 1391, real path 1496, path at output cut 1478 and run isolation 1235/1238. A9bs survived under `0077`. |
| Additional replays | 34/34 detected. A4e passed the stop test, then failed the leftover-directory assertion at 537 with a clean control. A9bq raised the expected hub error at 1262. A9bk, A9bl and A9cd failed ordering at 1424. A9bd failed timeout output at 1561. |

To repeat the full A9bs check, use the locked environment at this pin.

```sh
(umask 0077 && python -m tests.m4_mutations A9bs)
```

The completed control reported `0/73` failures. The completed mutant run left A9bs undetected and the runner exited 1.

## Environment

Linux x86-64, UID 1000, CPython 3.12.14, SQLite 3.53.1, Git 2.56.1, Playwright 1.63.0 and Chromium headless shell 153.0.8010.0. I ran `python -m unittest -v` separately for each named suite. The tests used disposable repositories, simulated CLIs and local servers, with private PID namespaces and a child reaper. The root check used a user namespace. Only this report changed on the audit branch.
