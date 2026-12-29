# M4 and M5 fixes | Independent recheck

**HOLD** on [c4fb127](https://github.com/smalllimez-oss/agent-room/commit/c4fb1279ca3f1ebfd4fb6a23a19ecec46c5aaeda) from `claude/kind-clarke-l8i7ja`. **Claude alone is also on hold.** In strict mode the shared approval code let a new file be overwritten after it appeared during the human's decision. I reproduced it in a plain room and in Git worktrees. Codex also returned success from Interrupt when its CLI exited before confirming cleanup.

I used [M5_PLAN.md §1](https://github.com/smalllimez-oss/agent-room/blob/1eab34fc81e4b130817f6b34a0567df622e74c30/M5_PLAN.md#L14-L28) and [§7](https://github.com/smalllimez-oss/agent-room/blob/1eab34fc81e4b130817f6b34a0567df622e74c30/M5_PLAN.md#L96-L103) on `claude/loving-cori-8si2qt` for the release decision. Both sections were unchanged when I compared the later tip `d1d49f3` with `1eab34f`. I checked the joined repairs at `c4fb127`, before the live switch. V1 is strict only. The very deep Codex path, deferred long mutation runs and lack of a second offline run here do not count against it.

I repeated the failures from [M4 at 27cf93d](https://github.com/smalllimez-oss/agent-room/blob/d3fdbe1c69c97379e366d3e341e913a74d76018a/M4_REVERIFICATION_3.md) and [M5 at 6763536](M5_FIXES_VERIFICATION.md). I limited new checks to the changed paths and the merge. All source lines below refer to `c4fb1279ca3f1ebfd4fb6a23a19ecec46c5aaeda` unless another revision is named. I used the production hub, adapters and page with simulated CLIs. Extra checks ran from standard input or the command line against disposable projects. No product or test file changed.

## Open release findings

### 1. Both providers — An approval can survive a file appearing at the displayed destination

[Hub path comparison](https://github.com/smalllimez-oss/agent-room/blob/c4fb1279ca3f1ebfd4fb6a23a19ecec46c5aaeda/agent_room/hub.py#L1513-L1527), `agent_room/hub.py:1593–1619,1653–1660`, `agent_room/adapters/codex.py:248–261`. The contract at `ARCHITECTURE.md:1091–1096` says an allow expires if a file appears at the destination. This is a remaining case of M5 finding 5.

I adapted the scenario from `tests/m5_fixes.py:708–727` with four spellings of a path. In a temporary project, `shortcut` was a directory link to `dir/sub`. The requested path ended in `shortcut/../draft`. The card correctly showed `dir/draft` under **leads to**. No file existed there. I created an ordinary file containing `intervening draft` at that displayed destination, then allowed the pending request once. I never moved the link or granted a standing rule.

| Strict chat | Response and record | What happened to the file |
|---|---|---|
| Claude `Write` | Gate returned `allow`, request recorded as `allowed` | The simulated CLI replaced the contents with `new draft` (`tests/fakes/fake_claude.py:198–217`) |
| Codex `fileChange` | Card said `add`, JSON-RPC returned `accept`, request recorded as `allowed` | The fake records the decision. It does not apply the patch |

With a direct path, a simple link, or the resolved spelling, both adapters refused the change, the record became `expired` and the intervening file stayed intact. I repeated the failing spelling and the resolved control in each agent's own Git worktree with the same outcomes.

`_leads` calculates two paths. The first removes `..` as text. The second follows the link before going up one level. The new `_sees` checks existence only at the first path, here `draft` at the project root. Both path strings stay constant, so the new file at the second path is invisible to the check. The hub needs to check for a file appearing or disappearing at either destination before granting permission. Regression coverage should include these spellings for both providers. The real CLIs' choice of path spelling remains unverified.

### 2. Codex only — Interrupt can still return success when the CLI exits during cleanup

[Interrupt handling](https://github.com/smalllimez-oss/agent-room/blob/c4fb1279ca3f1ebfd4fb6a23a19ecec46c5aaeda/agent_room/hub.py#L911-L933), `agent_room/adapters/codex.py:146–156,169–171`, `agent_room/web.py:91–99,159–165`. The interrupt contract at `ARCHITECTURE.md:171–172` requires a warning even after the turn ends. This is a remaining case of M5 finding 3.

* I repeated the original stalled-cleanup case with the normal ten-second hub deadline and a marker due after twelve seconds. The call now raises the warning about unconfirmed commands. The marker appeared after the warning. With normal cleanup I saw one cleanup and no marker.
* I then had the simulated process acknowledge the interrupt, report `turn/completed` as interrupted and exit with status 1 before confirming cleanup. I also tried exit before acknowledgement. In each case the hub logged the exception and returned normally. Cleanup count was zero and the command created its marker afterwards.
* I repeated the first exit case through the browser. The Interrupt request returned HTTP 200 and `{"result":null}` while the marker was absent. The page subsequently showed **Stopped** and **CLI exited: exit status 1**. The marker appeared by the check at 4.4 seconds. There was no warning that commands might still be running.

The early return for a halted launch at `hub.py:922–927` discards the interruption error before the new warning. The supplied fixture starts the command in a separate session (`tests/fakes/fake_codex.py:118–129,144–146,163–164`). This establishes the missing warning when confirmation is lost. It does not establish how often a real command survives a CLI crash. The plan already acknowledges detached commands at `M5_FIXES_PLAN.md:222–223`. The actionable issue is reporting success despite missing confirmation.

## What the repairs changed

### M4 — All three original failures reproduced and repaired

| Earlier point | Affects | What I ran and observed at the merge |
|---|---|---|
| File-creation mask | Both | `tests/m4_verify.py:1256–1267` now sets the outside child to 0755. With masks 0077 and 0022 the clean method passed. The focused A9bs case at `tests/m4_mutations.py:566–568` failed the comparison under **both** masks (0700 versus 0755). I repeated these four runs at `27cf93d` as well. Both clean controls passed there, but only 0022 caught A9bs (`tests/m4_verify.py:1240–1256` at that revision). |
| Cleanup changes an outside mode | Both | I ran the new `tests/m4_verify.py:1343–1386` with the old verifier from `27cf93d` and saw the external directory change from 0755 to 0700. The merge passed all six deterministic swaps, checking the outside root, children, contents and descriptor count, including the unreadable fallback. `agent_room/verify.py:316–329,350–377` uses a no-follow directory descriptor and `fchmod` or a no-follow permission change. |
| Commands change after display | Both | In a browser holding the old pair, I saved a different test command and submitted the same full commit SHA. At `27cf93d` this returned HTTP 200, ran the replacement and created my receipt. At the merge the request carried the old pair, returned 409 and left **zero runs and no receipt**. The page refreshed. After a new click the receipt appeared once and `git rev-parse HEAD` matched the selected SHA. |

The command checks are at `agent_room/static/app.js:415,438–445,509–513`, `agent_room/web.py:46,157–165` and `agent_room/hub.py:1372–1395`. The browser regression is `tests/m4_ui.py:237–258`. I also ran `tests/m4_verify.py:988–1002` with the catalogue's normal in-process loader. It passed clean and detected both removing the comparison and moving it before Git lookup (A7cd and A7cg at `tests/m4_mutations.py:418–428`). No long catalogue run was needed.

### M5 — The nine original examples

I ran the nine relevant test methods from this merge in a separate interpreter with the production package loaded from `6763536`. All nine failed there. For example, the old adapter sent `accept` in five stale edit cases, the wrong common Git directory was sent at resume, and invalid session IDs lost continuity. The table records what happened with the repaired code. Test lines are in [tests/m5_fixes.py](https://github.com/smalllimez-oss/agent-room/blob/c4fb1279ca3f1ebfd4fb6a23a19ecec46c5aaeda/tests/m5_fixes.py). Production paths in the table are under `agent_room/`, with provider files under `adapters/`.

| # | Affects | Result on the original example | Test lines | Production lines |
|---|---|---|---|---|
| 1 | Codex | A second agent's remembered room denial during a move produced `decline`. Revoking the sole source allow also produced `decline`. Two unchanged approvals produced `accept`. | 676–707 | `codex.py:248–261`, `hub.py:1593–1619,1653–1660` |
| 2 | Both | Newly created relative rooms stayed in the first folder across a hub restart in another directory. Claude's worktree restriction matched Git's common directory. See the earlier database limitation below. | 469–497 | `hub.py:701–715,848–857` |
| 3 | Codex | A stalled cleanup warned the human. When the turn ended during the interrupt, the cleanup still ran. Exit before confirmation remains open above. | 1176–1198 | `codex.py:146–156`, `hub.py:911–933` |
| 4 | Claude | I tested loss of a large init (1,050,000 characters in one entry) with and without replay, plus empty, missing and overlength IDs. The second message completed. Only the new message went out on resume with the same ID. | 975–1008 | `claude.py:101,190–218,231–236` |
| 5 | Both | On a direct path the intervening file stayed intact and the old approval expired. Codex labelled the next request `replace`. The resolved destination case remains open above. | 708–727 | `hub.py:1513–1527,1613–1619`, `codex.py:255–260` |
| 6 | Codex | Partial replies of 100, 19,999, 20,000 and 30,000 characters retained the expired-login notice as a separate message. | 1076–1102 | `codex.py:190–200` |
| 7 | Codex | Wrong code, different thread, longer thread ID and incomplete message all preserved the saved conversation. A subsequent start resumed it. | 455–468 | `codex.py:95–102` |
| 8 | Codex | On Linux, 100 nested components started. At 160 the refusal explained how to shorten the path, kept the message queued and did not start the CLI. Accepted in §1. | 570–586 | `codex.py:71–80` |
| 9 | Codex | Incomplete kind or text, unknown kind and a non-object were refused, including mixed batches. No approval card appeared. | 729–742 | `codex.py:37–41,248–251` |

## Other limits and observations

* **Both, a long press during an update.** In two signed-in browser tabs, I pressed the Run button in one, saved a new command in the other, waited for the first tab to show it, then released. I repeated with Space. Both submitted and ran the new text. The display and payload matched on release. The text at the start of the gesture differed. The page takes its copy at form submission (`agent_room/static/app.js:415,438–445,511–513`). I count AC-22's stale-submission check as passed (`M4_PLAN.md:183–185,195`). Cancelling an in-progress press on a change would also protect that interval.
* **Both, rooms created before this fix.** I created a relative `notes` room with `6763536` and another with this merge in the same disposable database. Only the new row held an absolute path. On restarting in a directory with another `notes`, both children in the new room still reported the original directory via `pwd -P`. In the old room Codex used the other directory. Claude reported the old session missing and used the other directory on retry. See `agent_room/hub.py:711–715,848–857`. This matters if reusing development data. V1 assumes a fresh database (`ARCHITECTURE.md:627–636`).
* **Codex, overlapping rules.** After I revoked the agent allow that covered a move's source and explicitly added a matching room allow, the move succeeded. The source row still cited the revoked rule. `agent_room/hub.py:1599–1608,1653–1660` checks whether any allow still applies. `ARCHITECTURE.md:1059–1061` describes checking the original rule. There was a current human grant in this case. A current denial always won in my checks.

## Suite and merge evidence

I verified the branch tip before testing in a detached worktree. The adapters, `tests/m5_fixes.py`, `tests/m5_mutations.py` and `tests/real_programs.py` match `d213286`. The page, web server, verifier and both M4 test suites match `c868f4e`. The only hub change from the M5 repair is M4's comparison of the displayed commands with the saved ones. I read both sets of production changes and checked the calls across the merge. The three live-gate functions in `agent_room/adapters/__init__.py:25–46` still match `3166b0b` exactly.

Linux x86-64, UID 1000, CPython 3.12.13, SQLite 3.53.1, Git 2.56.1, MCP 2.3.0, Playwright 1.63.0 and Chromium Headless Shell 153.0.8010.0. I reused the locked environment after comparing `pyproject.toml` and `uv.lock`. I stopped a preliminary system-browser invocation to use the same headless shell as the previous M4 review. The complete runs used a parent process to reap descendants. Browser and non-browser suites ran in separate queues.

| Check | Independent result |
|---|---|
| 13 M1/M2 suites in `tests/remediation_mutations.py:516–521`, loaded with unittest | 313 run, 303 passed, no skips, no failures. Exactly the ten expected errors, two in reverification and eight in audit round two. The set of test IDs matched `tests.superseded.SUPERSEDED` exactly. Includes `tests.m2_gate` 11/11. |
| `python -m tests.superseded`, `python -m tests.audit_mutations` | Both exited 0. The latter is the short M1 baseline check. |
| `python -m unittest -v tests.m3_ui` | 94/96 passed in 1,040.599 s in the concurrent run. File unchanged since the accepted redesign at `ce7349a`, blob `f5d7ad70c6f432b265f14a2a880bc9ee4444af68`. |
| `python -m unittest -v tests.m4_ui` | 19/19 AC-22 tests passed in 158.785 s. The helper at `tests/m4_ui.py:59–64` is now called `open_tests`. |
| `python -m unittest -v tests.m4_verify` | 74/74 passed in 355.062 s. |
| `python -m unittest -v tests.m5_fixes` | 46/46 passed in 360.264 s. |

**M3 rerun, both providers in the scenario.** The two failures were `Conversation.test_ac5_two_agents_and_the_human_converse` and `Lasting.test_the_demo_can_be_followed`. Each waited five seconds for the simulated Codex agent's `pytest -q` card after Claude asked for a review (`tests/m3_ui.py:94,447–451,1004–1010`). I reran those two methods together after the other suites ended, using the same browser and timeouts. **Both passed in 32.883 s.** Every M3 test thus passed at least once. I did not repeat the other 94 or establish the cause of the timing failures.

### Deferred evidence

* **Both, mutation coverage.** I skipped the long mutation runs per §7. The recursive fragment check at `tests/m5_mutations.py:383–389` returned an empty list. The five catalogues contain 10, 320, 13, 478 and 289 cases. A matching fragment alone says nothing about detection. I did not claim the remaining 86 suite runs from the prior audit.
* **Codex, the five earlier diagnostics.** I repeated only the named M5 cases with `python -m tests.m5_mutations --suite LABEL ROW`. B2j still counted a startup sandbox mismatch at `tests/m5_fixes.py:375`. B5a, B5b and B5c counted four, two and one resume timeouts at line 508. A3q twice compared `(11, 'running')` with `(14, 'idle')` at line 647 before reaching the denial assertion at 648. The definitions are at `tests/m5_mutations.py:111,231–232,266–268`. These are weaknesses in proof deferred under §7.
* **Both, offline programs.** `python -m tests.real_programs <folder>` exited 2 with `This test needs socat.` The harness looks in a fixed system path (`tests/real_programs.py:56,972–980`). In a separate preflight its `unshare` command ran `true`, but the required private tmpfs mount at `/mnt` returned permission denied, exit 32 (`tests/real_programs.py:837–859`). I left the isolation requirements intact. No real AI program or provider ran. I verified the binary hashes below and counted 32 registered scenarios across 24 rows, 92 plays. The builder's 92/92 at this commit was reported by the project owner. I did not independently execute any play. This does not affect the verdict.

| Offline executable | SHA-256 |
|---|---|
| Claude Code 2.1.358 | `b4867406bbf4053e627d466a46dde08b509962e4f0cd240deefc08ed440617d5` |
| Codex 0.180.0 | `046cfe6da4cb02263537141873d63f8a7b457062aabc4a47d99a08c37ccec51b` |

For a Claude-only recheck, the shared pending-file case must expire on the resolved destination too. For Codex, also require Interrupt to report missing command confirmation when the CLI exits. I did not test macOS, working logins or live models.
