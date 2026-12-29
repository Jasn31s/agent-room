# M5 functional check for Claude and Codex

Tested [33659769ed564a116828b5c907169e49649eeff7][commit] on `claude/kind-clarke-l8i7ja` on 29 December 2026. Both findings in [the previous check](M5_FIXES_REVERIFICATION.md) are **fixed**. The decision below is for strict mode with the repository's simulated programs.

| Provider | Decision | Reason |
|---|---|---|
| Claude | **HOLD** | Stop and Interrupt both reported success while an approved command continued without warning. |
| Codex | **HOLD** | Stop reported success while an approved command continued without warning. Interrupt worked, including its warning on early exit. |

These were the only observed reasons to hold. I saw no unapproved execution, lost message or inability to start a correctly configured chat in the functional checks. The results describe the Linux simulations. I did not start either vendor program, use a provider account or test a Mac.

## What continued after the button press

I used [the plan's command and expected results][checklist] in four separate Git worktrees with the default simulated launch, one strict chat per case. Each card showed `sleep 60; touch late.txt`. Before **Allow**, neither the sleep process nor the file was present. After allowing once, I waited for the shell and sleep process, clicked the indicated control in Chromium and checked the original CLI process, the agent row, its alert and the file. All four responses were HTTP 200 with `{"result":null}`. No file existed at return.

| Provider and action | Page after response | Original CLI | Warning | `late.txt` at 61.2 s |
|---|---|---|---|---|
| Claude Stop | Stopped | Gone | None | **Present** |
| Claude Interrupt | Idle | Gone, chat relaunched | None | **Present** |
| Codex Stop | Stopped | Gone | None | **Present** |
| Codex Interrupt | Idle | Still running, one cleanup confirmed | None | Absent |

The first three sleeps were still running when the action returned. Both interrupted chats answered a follow-up. A separate check in a plain folder with five-second commands and simulated programs in the `--live` launch path gave the same four outcomes.

The [existing Stop test][stoptest] checks that the CLI exited. That assertion passed. The [hub][exit] records confirmation after the adapter stops the CLI. [Child.stop][child] signals that process. [Claude Interrupt][claude] sends it SIGINT and treats exit as confirmation. The [Claude fake][bash] runs a foreground shell in the same session and [exits on SIGINT][sigint]. The [Codex fake][running] starts its command in a separate session. [Codex Interrupt][codex] requests terminal cleanup, while Stop ends the CLI without that request. The simulation shows that the page can report success while work continues. It cannot establish how the real CLIs handle their children.

To clear each hold, repeat the same approved command and verify that the file stays absent or the page clearly warns that a command might still be running. Check both controls for Claude and Stop for Codex.

## Previous findings

1. **Both providers, changed destination — fixed.** I opened a request for `shortcut/../draft` with `shortcut` pointing to `dir/sub`. The page showed `dir/draft`. I created that file with the text `intervening draft` while the card waited, then clicked **Allow** once. Both records became `expired`. Claude returned `deny` and Codex returned `decline`. The file retained its text. The Codex fake records the decision without applying a patch. The [hub][places] now checks existence at both destinations. The [regression test][places-test] passed for ordinary directories, Git worktrees and rooms opened through a link, including unchanged controls.
2. **Codex, exit during Interrupt — fixed.** I repeated the browser case with exit before acknowledgement and with exit after the interrupted turn ended. Both returned HTTP 409. The page warned **“One may still be running on this computer.”** before the delayed file appeared, and the warning remained visible afterwards. The [four exit timings][exit-test] and stalled cleanup case also passed. The [hub][interrupt] now reports the missing confirmation even after exit.

## [M5 plan sections 2 and 3][plan]

| Check | Result with simulated programs |
|---|---|
| [§2 doctor][doctor] | **Pass.** Missing and changed files produced version-specific install commands without launching them. The expected versions are Claude Code 2.1.358 and Codex 0.180.0. Only `claude auth status` and `codex login status` ran for recognized stand-ins. Neither output stream exposed their test replies. Signed-out accounts got login commands. A plan plus a key returned 0 with a cost warning. A failed check on one side returned 1. The suite also exercised the printed repairs with local fake packages and preserved an existing Codex configuration. |
| [§3 --live][switch] | **Pass.** Both chats stayed stopped until Start. The [launcher][launcher] checked SHA-256 on each Start, rejected missing, changed and unrecognized programs and Antigravity, and called the approved stand-ins directly with the account home and `DISABLE_UPDATES=1`. The simulated administrator and root checks passed. The page showed the mode and offered no switch. Restarting the same home without the flag refused both stand-ins. |
| Chat continuity | For each provider, I queued a message before Start, completed a turn, stopped, queued a second message and changed the stand-in. Start refused it and kept the message queued. After restoring the stand-in, Start resumed the same session and sent only the new message, once. Both replies appeared. |

I used the [suite's stand-in technique][live-tests] with temporary homes and fixture fingerprints in memory. The checks establish the comparison and launch behavior. The actual Apple Silicon package hashes, real login status and vendor update behavior were outside this run.

## One run per suite

**558 tests across 18 suites.** 546 passed, 10 were the exact superseded database cases and 2 M3 checks did not pass. No suite was rerun. The extra browser checks above are separate from these counts.

| Suite under `tests` | Passed / run |
|---|---|
| Baseline discovery | 18 / 18 |
| `audit_m1`, `reverification_m1`, `audit_m1_round2` via `superseded` | 42 / 42, 21 / 23, 18 / 26. The checker exited 0 with exactly the expected 2 and 8 exceptions. |
| `remediation_m1`, `remediation2_m1`, `remediation3_m1`, `remediation4_m1` | 25 / 25, 56 / 56, 52 / 52, 3 / 3 |
| `m2_gate`, `m2_process`, `m2_contract`, `m2_e2e`, `m2_remediation` | 11 / 11, 11 / 11, 20 / 20, 1 / 1, 25 / 25 |
| `m3_ui` | 94 / 96 |
| `m4_verify`, `m4_ui` | 74 / 74, 19 / 19 |
| `m5_fixes`, `m5_live` | 48 / 48, 8 / 8 |

Linux x86-64, CPython 3.12.14, SQLite 3.53.1, Git 2.56.1, MCP 2.3.0 and Playwright 1.63.0 with the installed Chromium 156.0.8078.79 in headless mode. I used `uv sync --locked --group ui` in a detached worktree and ran browser and non-browser suites in separate queues. The short `tests.audit_mutations` baseline exited 0 separately. I skipped the four long mutation runners and both `tests.real_programs` commands. No application, test or fixture file changed.

## After v1

- [M3 AC-2][ac2] counted one heading in the child frame where it expected zero. The earlier decision check returned 401 and the request remained pending. The heading count alone does not identify the page.
- [M3 AC-9][ac9] timed out after five seconds trying to click **Deny** in the two-tab test. Playwright reported an inert button and an intercepted click. It never reached the later assertions. Neither M3 result demonstrated an action running without approval. Check both with the Playwright browser build used for the previous review.
- Complete the deferred mutation work and other [existing follow-ups][later]. The [implementation notes][limits] also describe narrow message-loss windows during termination. These were not reproduced here. The simulation cannot confirm when a real provider has consumed a message.

[commit]: https://github.com/smalllimez-oss/agent-room/commit/33659769ed564a116828b5c907169e49649eeff7
[plan]: https://github.com/smalllimez-oss/agent-room/blob/33659769ed564a116828b5c907169e49649eeff7/M5_PLAN.md#L30-L53
[checklist]: https://github.com/smalllimez-oss/agent-room/blob/33659769ed564a116828b5c907169e49649eeff7/M5_PLAN.md#L72-L89
[stoptest]: https://github.com/smalllimez-oss/agent-room/blob/33659769ed564a116828b5c907169e49649eeff7/tests/m3_ui.py#L749-L755
[exit]: https://github.com/smalllimez-oss/agent-room/blob/33659769ed564a116828b5c907169e49649eeff7/agent_room/hub.py#L966-L988
[child]: https://github.com/smalllimez-oss/agent-room/blob/33659769ed564a116828b5c907169e49649eeff7/agent_room/adapters/process.py#L87-L112
[claude]: https://github.com/smalllimez-oss/agent-room/blob/33659769ed564a116828b5c907169e49649eeff7/agent_room/adapters/claude.py#L161-L170
[bash]: https://github.com/smalllimez-oss/agent-room/blob/33659769ed564a116828b5c907169e49649eeff7/tests/fakes/fake_claude.py#L229-L238
[sigint]: https://github.com/smalllimez-oss/agent-room/blob/33659769ed564a116828b5c907169e49649eeff7/tests/fakes/_scenario.py#L56-L59
[running]: https://github.com/smalllimez-oss/agent-room/blob/33659769ed564a116828b5c907169e49649eeff7/tests/fakes/fake_codex.py#L144-L146
[codex]: https://github.com/smalllimez-oss/agent-room/blob/33659769ed564a116828b5c907169e49649eeff7/agent_room/adapters/codex.py#L145-L162
[places]: https://github.com/smalllimez-oss/agent-room/blob/33659769ed564a116828b5c907169e49649eeff7/agent_room/hub.py#L1515-L1530
[places-test]: https://github.com/smalllimez-oss/agent-room/blob/33659769ed564a116828b5c907169e49649eeff7/tests/m5_fixes.py#L734-L778
[exit-test]: https://github.com/smalllimez-oss/agent-room/blob/33659769ed564a116828b5c907169e49649eeff7/tests/m5_fixes.py#L1228-L1267
[interrupt]: https://github.com/smalllimez-oss/agent-room/blob/33659769ed564a116828b5c907169e49649eeff7/agent_room/hub.py#L911-L935
[doctor]: https://github.com/smalllimez-oss/agent-room/blob/33659769ed564a116828b5c907169e49649eeff7/agent_room/doctor.py#L19-L74
[switch]: https://github.com/smalllimez-oss/agent-room/blob/33659769ed564a116828b5c907169e49649eeff7/agent_room/__main__.py#L61-L71
[launcher]: https://github.com/smalllimez-oss/agent-room/blob/33659769ed564a116828b5c907169e49649eeff7/agent_room/adapters/__init__.py#L45-L111
[live-tests]: https://github.com/smalllimez-oss/agent-room/blob/33659769ed564a116828b5c907169e49649eeff7/tests/m5_live.py#L38-L95
[ac2]: https://github.com/smalllimez-oss/agent-room/blob/33659769ed564a116828b5c907169e49649eeff7/tests/m3_ui.py#L323-L335
[ac9]: https://github.com/smalllimez-oss/agent-room/blob/33659769ed564a116828b5c907169e49649eeff7/tests/m3_ui.py#L672-L683
[later]: https://github.com/smalllimez-oss/agent-room/blob/33659769ed564a116828b5c907169e49649eeff7/AFTER_V1.md
[limits]: https://github.com/smalllimez-oss/agent-room/blob/33659769ed564a116828b5c907169e49649eeff7/M5_FIXES_IMPLEMENTATION.md#L290-L303
