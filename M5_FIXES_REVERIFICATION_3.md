# M5 follow-up on Stop and Interrupt

I checked [a0403ef][commit] on `claude/kind-clarke-l8i7ja` against its parent [39ccac8][base] on `main`. The review covers only this change and the [previous hold](M5_FIXES_REVERIFICATION_2.md). I used strict chats with simulated Claude and Codex on Linux. No vendor CLI, login or model was used.

| Provider | Decision | Only reason for the hold |
|---|---|---|
| Claude | **HOLD** | Stop and Interrupt both ended unrelated background work. |
| Codex | **HOLD** | Stop and Interrupt both ended unrelated background work. |

**The original command now stops in all four cases.** The warning also works. The remaining problem is check 3. The hub can treat a program as the agent's based on its working directory and timing alone.

## 1 and 2. The approved command and the warning

I used the page in headless Chromium with a fresh Git worktree per chat. I verified that the card showed `sleep 60; touch late.txt`, that the sleep had not started, and that the file was absent. I clicked **Allow** once, observed the shell and its sleep process, then pressed the control. All four requests returned HTTP 200. The sleep ended in each case.

| Action | Page | `late.txt` after 61.4 seconds | Warning at the button or in the room |
|---|---|---|---|
| Claude Stop | Stopped | Absent | None |
| Claude Interrupt | Idle, resumed | Absent | None |
| Codex Stop | Stopped | Absent | None |
| Codex Interrupt | Idle, same CLI | Absent | None |

Both interrupted chats answered the next message. Reloading showed no warning. My first run stopped early because the Codex shell's process ID still existed. I repeated the full check with process-state logging. The shell was already dead (`Zs`, awaiting collection). An agent in its own worktree and four independently launched jobs whose launching process stayed open in the target worktrees all completed normally.

**When cleanup failed**, I repeated all four actions with the [test fixture's simulated permission error][uitest], leaving the normal three-second deadline in place. Each returned HTTP 409 and showed the same warning at the button and in the room, with the agent name and process IDs. The warning appeared before the command wrote its file. All four messages were still visible in the room after the files appeared and I reloaded the page. See [the warning path][warning].

## 3. Unrelated commands ended

I used disposable stand-ins for personal programs throughout. Neither of the following checks simulated a failure or changed how the hub signals processes.

**Personal program in a Git worktree.** While the approved command ran, I started a separate six-second background job from an independent shell in the worktree. The shell exited, leaving the job to finish on its own. I started an identical control in the original checkout. Both began more than a second after the agent's command. I verified that the worktree job was outside the CLI's process family before pressing the button. I repeated all four cases recording the exit status of each job. All four worktree jobs died from SIGKILL. All four original-checkout controls exited 0 and wrote their completion files.

**Another agent in a shared folder.** In a room without Git, I approved a foreground command for one agent, then a four-second background job for the other provider 0.32 seconds later. I stopped or interrupted only the first agent through the hub. The background job’s original shell had exited. The peer's CLI stayed up, but its job disappeared and never wrote its completion file. With the same approvals 1.60–1.61 seconds apart, the peer's job always finished.

| Target | Worktree job | Original checkout job | Peer's job, 0.32 s apart | Peer's job, at least 1.6 s apart |
|---|---|---|---|---|
| Claude Stop | Ended early | Finished | Ended early | Finished |
| Claude Interrupt | Ended early | Finished | Ended early | Finished |
| Codex Stop | Ended early | Finished | Ended early | Finished |
| Codex Interrupt | Ended early | Finished | Ended early | Finished |

[The new ownership check][ownership] includes a new process whose parent has exited if it works inside the agent's worktree. In a shared folder it can assign the same process to every agent whose one-second approval window overlaps. [Cleanup][cleanup] then stops and kills those processes. [Section 3][architecture] describes the overlap, but the statement that nothing else ends is too broad.

To clear the hold, repeat these cases and confirm that the target command ends or triggers a lasting warning, while the personal program and peer job both finish. A shared directory and close start times alone do not establish ownership.

## 4. Notes for later on the list of possible misses

Two cases are missing from [the list][misses]. I checked these with synthetic process records against the changed tracking functions. They do not add reasons to hold.

- **A detached job whose working folder cannot be read.** Even in the right worktree, an individual [directory lookup][within] can fail while the process list itself succeeds. With a simulated permission error on that lookup, the hub left the job alone without warning. With the directory readable it selected the job for cleanup.
- **An approved command that starts late during a Codex turn.** The list mentions commands that ran without asking. A new child first seen after the [one-second tracking window][tracking] can also be absent from the hub's cleanup when the CLI survives Interrupt. The same synthetic child was included when seen promptly and omitted when it appeared after 1.2 seconds. This matters only if Codex's own cleanup also misses it. I did not observe that double failure with the ordinary command.

## Scope and checks

The [diff][diff] is one commit. All 10 `test_c8_` cases in `tests.m5_fixes` and both `tests.m5_live.GoesOn` tests passed. The additional checks above ran from standard input in a detached worktree with Playwright 1.63.0 and Chromium 156.0.8078.79. Only this report was added to the audit branch. The results do not establish macOS or real CLI behavior.

[base]: https://github.com/Jasn31s/agent-room/commit/39ccac8647cffb86e470b5f01d67034d010787cd
[commit]: https://github.com/Jasn31s/agent-room/commit/a0403ef484650776f890ec81cb306c59ae5a5e43
[diff]: https://github.com/Jasn31s/agent-room/compare/39ccac8647cffb86e470b5f01d67034d010787cd...a0403ef484650776f890ec81cb306c59ae5a5e43
[uitest]: https://github.com/Jasn31s/agent-room/blob/a0403ef484650776f890ec81cb306c59ae5a5e43/tests/m5_live.py#L300-L336
[warning]: https://github.com/Jasn31s/agent-room/blob/a0403ef484650776f890ec81cb306c59ae5a5e43/agent_room/hub.py#L930-L960
[ownership]: https://github.com/Jasn31s/agent-room/blob/a0403ef484650776f890ec81cb306c59ae5a5e43/agent_room/adapters/process.py#L120-L134
[cleanup]: https://github.com/Jasn31s/agent-room/blob/a0403ef484650776f890ec81cb306c59ae5a5e43/agent_room/adapters/process.py#L157-L178
[architecture]: https://github.com/Jasn31s/agent-room/blob/a0403ef484650776f890ec81cb306c59ae5a5e43/ARCHITECTURE.md#L179-L195
[misses]: https://github.com/Jasn31s/agent-room/blob/a0403ef484650776f890ec81cb306c59ae5a5e43/ARCHITECTURE.md#L197-L207
[within]: https://github.com/Jasn31s/agent-room/blob/a0403ef484650776f890ec81cb306c59ae5a5e43/agent_room/session.py#L78-L101
[tracking]: https://github.com/Jasn31s/agent-room/blob/a0403ef484650776f890ec81cb306c59ae5a5e43/agent_room/adapters/process.py#L136-L168
