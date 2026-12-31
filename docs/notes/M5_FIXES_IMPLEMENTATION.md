# The M5 fixes: what was built

Status: all 24 corrections of [M5_FIXES_PLAN.md](M5_FIXES_PLAN.md) are built on branch `claude/kind-clarke-l8i7ja`, 2026-12-24, on M4 at
`3166b0b`. D1, D2 and D3 held at `937758e` when I ran them. Then Codex held `6763536` with nine findings, `c4fb127` with two that
were left of them, and `3365976` with one more. All are fixed ([below](#after-codexs-check)). D3 held again at `c4fb127`. D2 has not been run again:
[AFTER_V1.md](AFTER_V1.md) says what is left for later.
**These fixes switch no real provider on.** Without `--live` ([M5_PLAN.md](M5_PLAN.md), section 3) the M2 gate is as it was: a profile's
program must be one of the simulated ones. Only `tests.real_programs` starts the real Claude Code and Codex, offline, as you allowed on
24 December.

## What was built

| Unit | What it does |
|---|---|
| `agent_room/adapters/claude.py` | The start check asks Claude Code before any message (B1). What the hub sets over your own settings: nothing of the project's, eleven tools, closed folders, questions (A1, A4 to A7, A10, C7). A message is text (A8), and it counts when Claude begins with it (C1). The gate waits a week, the room's tools are described (C2, C6). A no to what Claude asks its host (C9). A conversation that is gone (B4) |
| `agent_room/adapters/codex.py` | The folders that are not trusted, on the command line (A2). An edit is asked place by place, with its kind and text (A3). The live web, connectors, goals and helpers are off, the room's tools approved (A4, A9, C3, C7, C8). The whole sandbox is compared (B2). Old turns stay out (B5). Labels of a request do not count (C4). Errors and questions are posted (C5). Interrupt also ends commands (C8) |
| `agent_room/adapters/__init__.py`, `sanitize.py`, `server.py` | The project's folder for A6. An event that says that a conversation is gone (B4). The briefing (C6), and a long yes without the request (C2) |
| `agent_room/hub.py` | Where a link takes a file: shown, and judged in every room (A3). A folder without git as you type it. The warning that a command may still be running (C8) |
| `agent_room/adapters/process.py`, `agent_room/session.py` | Stop and Interrupt end the commands that a program has started (C8) |
| `tests/fakes`, `tests/fixtures` | The simulated programs do by themselves what the real ones did, until the hub says otherwise by the exact name |
| `tests/m5_fixes.py`, `tests/m5_mutations.py` | 55 tests, named after their row, and 289 mutation cases of their own |
| `tests/real_programs.py` | Every row with the real programs, offline: once with its correction, and once without it |

## What differs from the plan

Most of it closes a gap that a reviewer found with the real programs. Each point has its own tests and mutation cases.

1. **A3 says more, and that needed `hub.py`.** The kind of a change is `replace` where a new or moved file takes the place of one that is
   there, because Codex does not say that its text is lost. If a link takes a file elsewhere, the request says where (`leads to`), for
   both programs, and an Allow does not count if that has changed meanwhile. The hub now also judges where a link leads in a room
   without git.
2. **A5 closes helpers' worktrees in a second way.** The rule in section 6 of the plan stops a helper for which Claude asks for a
   worktree, but not one whose own definition, in your account folder, says `isolation: worktree`. So `--settings` also has a
   `WorktreeCreate` hook that always fails (`"command": "false"`).
3. **A6 also sends `disabled: false`.** With `sandbox.filesystem.disabled: true` in your own settings a command could write anywhere, unasked.
   And it uses the folder's real path, also if a room without git was made on a link or with a relative path.
4. **A7 closes three more places,** in the project and in each folder below it: `.claude/agent-memory/`, `.claude/agent-memory-local/` and
   `.claude/launch.json`. Claude writes them unasked in every mode. And it escapes a folder's name: a permission rule is a pattern, and with
   an account folder called `[work]` it matched nothing. 25 odd names were tried with the real Claude, and all hold.
5. **C1 counts the writing too.** A Claude that no longer reads is ended after 30 s, also if the message is too long for the way to it.
6. **C7 shows "running" one line earlier,** when Claude says that it begins with a message, and not only at `system`/`init`. In between
   the hub took it for idle and offered it the next message, and then Interrupt was refused until the end of that turn.
7. **C8 sends a second setting,** `features.multi_agent_v2: false`. With `true` in your own settings Codex had its helpers back.
8. **C9 answers beside the reading.** Else hub and Claude could wait for each other, if a long message was on its way just then.
9. **A room without git starts as you type its folder,** also with `~` or as a relative path (`hub.py`). Before, the first did not start,
   and with the second Codex worked in another folder. A room with git had that already.
10. **Tests.** Four of the six old mutation cases have a new text; FCc and ACa still match. `tests/m2_contract.py` has five more refused
    messages, not one. The kind of an edit is an object in the Codex fixtures, as in the real program.

## What the reviewers found

Two rounds and a third look, each by fresh reviewers. They had the plan and the code, and tried the real programs too, offline.

**First round,** at `adf2de9`. Six reviewers. A usage limit cut it short, so this is from the notes that they had left.

| What they found | Row | Now |
|---|---|---|
| With two messages waiting, Interrupt was refused for a whole turn. Two of them found it | C7 | The page shows running as soon as Claude begins with a message |
| An account folder called `[work]` was not closed for notes | A7 | Its name is escaped |
| A helper of yours that is defined with a worktree got one | A5 | A hook that always fails |
| The hub could stop reading while it answered Claude | C9 | It answers beside the reading |
| A project given by a relative path had an open git folder | A6 | The real path |
| Of 87 changes that take away a correction only in part, the tests missed 75 | all | 97 cases became 198, and the tests see them |

**Second round,** at `104d0b5`. Four reviewers: code, tests, attack, plan and documents.

| What they found | Row | Now |
|---|---|---|
| **Must.** One setting of your own opened the whole disk to a command in `workspace` | A6 | The hub sets it |
| **Must.** One setting of your own gave Codex its helpers back | C8 | The hub sets it |
| **Must.** Three places in the project that Claude writes to unasked | A7 | Closed |
| **Must.** With `autoMemoryDirectory` in your own settings Claude writes its notes there, unasked | A7 | Left as it is, below |
| A helper of yours still gets its worktree if you have set `disableAllHooks` | A5 | Left as it is, below |
| A file that is replaced was shown as a new one. An edit through a link showed only its name in the project. In a room without git the hub did not judge where a link leads | A3 | `replace`, `leads to`, judged in every room |
| A Claude that does not read a long message was not ended | C1 | The writing counts too |
| Stop could wait for ever for an answer that nobody reads. Seen with a simulated program only | C9 | That answer is given up |
| An account folder with a backslash in its name, or a space at its end, was not closed | A7 | Escaped as well |
| `tests.real_programs` left `/run` open, where other programs of the computer listen | D3 | Hidden |
| 13 faults in README and ARCHITECTURE. One described a check of the simulated programs against the makers' schemas that does not exist | | Corrected |
| 63 more partial changes that the tests missed | all | 198 cases became 289, and the tests see them |

**A third look,** by one more fresh reviewer, at what the second round had changed (`4de9e4b`):

| What they found | Row | Now |
|---|---|---|
| With a `?` in a folder's name the new escaping broke the rule. My own check of such names had been empty: Claude never took a turn in it | A7 | A `?` stays as it is. 25 names tried, with a control |
| An account folder with an accent that was typed as two characters was not closed: Claude writes it as one | A7 | The rule names it as Claude does |
| A room on a link said `leads to` for each of its own files | A3 | Only if a link takes the file elsewhere |
| If a link changed where a file goes while the request waited for you, your Allow still counted | A3 | It no longer does |
| A request whose path cannot be looked up was denied, but not on record | A3 | On record |
| A room without git did not start if its folder was typed with `~`, and Codex went to another folder if it was typed as a relative path. So it was in M4 | B | It starts, in the right folder |
| Two sentences in ARCHITECTURE promised too much: Codex may write to `/tmp` in `workspace`, and a command there can write the places of A7 | | Corrected |

The two settings that are left as they are count as your own permission: you chose that folder, and you switched the hooks off. To
override them the hub would have to hide the notes that you have, or start hooks that you do not want. README and ARCHITECTURE name both.

## After Codex's check

Codex held `6763536` on 28 December: `M5_FIXES_VERIFICATION.md` on the branch `audit/m5-fixes-independent`. Each of the nine findings
has a test in `tests/m5_fixes.py`. All nine fail on the code of `6763536`, with what Codex describes, and pass now. The real programs were
not used for this.

| # | Row | What it was | Now | Test (`test_…`) |
|---|---|---|---|---|
| 1 | A3 | An edit with several cards was allowed although an earlier yes no longer held | One answer goes out for all, and every yes is judged again at that moment: by the rules as they are, by the rule that gave it, and by the file | `a3_each_yes_holds_until_the_one_answer` |
| 2 | A6, B4 | A relative folder meant another project when the hub was started elsewhere | The folder is stored as an absolute path when the room is made | `b4_the_next_hub_may_be_started_in_another_folder` |
| 3 | C8 | Interrupt succeeded although Codex had not confirmed that its commands ended | You are told, and that Stop ends them. If the turn ends by itself just then, its commands are ended all the same | `c8_a_command_that_may_still_run` |
| 4 | B4, C1 | Without Claude's first line, or with an unusable id in it, messages got stuck or the next start knew nothing | The hub then notes the id that it gave Claude itself, with the first words or at the end of the turn | `c1_the_first_line_of_a_turn_is_lost` |
| 5 | A3 | A file that appeared while you were asked about a new one was replaced | That yes no longer counts, for Claude too. Asked again, it says `replace` | `a3_a_new_file_that_is_there_by_now` |
| 6 | C5 | A long answer hid that the turn had failed | The failure is a message of its own | `c5_codex_does_not_fail_in_silence` |
| 7 | B4 | An error about something else made the hub forget the conversation | Only error -32600 with exactly its words and this conversation's id does | `b4_another_error_forgets_no_conversation` |
| 8 | A2 | In a very deep folder Codex did not start, and nobody said why | The start is refused, and says what to do | `a2_a_folder_that_is_too_deep` |
| 9 | A3 | An edit without its kind or its text still got a card | It is refused, and nobody is asked. That holds for the whole edit if one file is like that | `a3_an_edit_that_leaves_something_out` |

The texts of twelve mutation cases changed with their lines, one of them (AXb) in `tests/remediation_mutations.py`. No case was added. Two
older tests that Codex saw fail once on a busy computer have more time now.

**The second check,** on 29 December at `c4fb127`: `M5_FIXES_REVERIFICATION.md` on the same branch. Seven findings are closed. Of two a
case was left. Both tests fail on the code of `c4fb127`, with what Codex describes, and pass now.

| Finding above | Row | What was left | Now | Test (`test_…`) |
|---|---|---|---|---|
| 5 | A3 | A path with `..` behind a link leads to two places. The hub looked only at the first one for a file that had appeared or gone, for both providers. A link that leads to nowhere had the same gap, and so had `..` above a room that was made on a link | It looks at both. `replace` also counts a file at either place | `a3_a_file_at_either_place` |
| 3 | C8 | Interrupt succeeded if Codex exited before it had confirmed that its commands ended | You are told that one may still be running. The page keeps that in the agent's box | `c8_codex_exits_before_it_confirms` |

The texts of two mutation cases (A3p, A3x) changed with their lines. What else Codex saw is in [AFTER_V1.md](AFTER_V1.md).

**The third check,** on 29 December at `3365976`: `M5_FIXES_REVERIFICATION_2.md` on the same branch. The two are closed, and one was new,
in row C8: after Stop, with both programs, and after Interrupt, with Claude, a command that you had allowed went on, and the page said
nothing.

Now the hub ends the commands itself, and all that they have started, on macOS as on Linux. If it cannot be sure, the page says which one
may still be running, at the button and as a message in the room, where it stays. If nothing is left, it says nothing. That also holds
if Codex exits during Interrupt: its commands are ended, and the warning of the second check comes only if one may be left.
[ARCHITECTURE.md](../ARCHITECTURE.md), section 3, says how, and which kinds of commands it can miss.

| Test (`test_…`) | What it shows |
|---|---|
| `c8_stop_and_interrupt_end_the_commands` | Stop and Interrupt, both programs, with and without git: a command in front that ignores the usual signals, one in the background, one with a session of its own, one that has detached itself, one that ran without asking. None goes on, and nobody is warned |
| `c8_what_claude_leaves_behind` | Interrupt with Claude, which then exits: a command that ran without asking and works in another folder |
| `c8_a_rule_lets_a_command_start` | Stop, for a command in the background that one of your rules allows, so that nobody is asked |
| `c8_a_command_that_cannot_be_ended`, `c8_the_hub_cannot_look` | The warning, at the button and in the room |
| `c8_whose_a_process_is`, `c8_where_a_process_works` | What counts as the agent's, and that nothing else on the computer is touched. Where a process works, asked in Linux's way and in the Mac's |
| `tests/m5_live.py`: `the_page_says_what_may_still_run`, `nothing_is_said_if_nothing_is_left` | The page itself, also after it is loaded again |

On the code of `3365976` the first three, `c8_a_command_that_cannot_be_ended` and the first one of the page fail with what Codex describes.
`c8_the_hub_cannot_look`, `c8_whose_a_process_is` and `c8_where_a_process_works` need functions that are new. The last one holds there
too: nothing is said if nothing is left. Only the simulated programs were used for this, neither the real ones nor a Mac.

## Row by row

A case takes away one thing that its row changes: everywhere, only in some modes, or only when a chat goes on. It counts as noticed only
if a test of that row then says what it saw. The last column has the cases that `tests.real_programs` played with the real programs.

| Row | Tests (`test_…`) | Cases | With the real programs |
|---|---|---|---|
| B1 | `b1_the_hub_asks_first`, `b1_in_a_folder_as_the_human_types_it`, `b1_any_other_answer_is_refused`, `b1_the_hub_waits_for_a_minute`, `b1_a_turn_in_another_mode_ends_the_chat` | B1a to B1t (20) | B1c, B1f |
| B2 | `b2_all_of_the_sandbox_is_compared`, `b2_a_looser_setting_of_the_users_does_not_count` | B2a to B2k (11) | B2d, B2e, B2f, B2g |
| B3 | `b3_the_versions_that_were_tried` | B3a to B3i (9) | B3a, B3b |
| B4 | `b4_a_chat_without_a_message_starts_again`, `b4_a_conversation_that_is_gone`, `b4_another_error_forgets_no_conversation`, `b4_the_next_hub_may_be_started_in_another_folder` | B4a to B4q (17) | B4a, B4b, B4e, B4f |
| B5 | `b5_a_long_conversation_goes_on` | B5a to B5c (3) | B5a |
| A1 | `a1_claude_does_nothing_for_the_project` | A1a to A1l (12) | A1a |
| A2 | `a2_codex_does_nothing_for_the_project`, `a2_a_folder_that_is_too_deep` | A2a to A2n (14) | A2a, A2b |
| A3 | `a3_an_edit_is_shown_whole`, `a3_each_yes_holds_until_the_one_answer`, `a3_a_new_file_that_is_there_by_now`, `a3_a_file_at_either_place`, `a3_an_edit_that_leaves_something_out` | A3a to A3y (25) | A3a, A3c, A3d, A3m, A3u |
| A4 | `a4_no_address_is_opened_unasked` | A4a to A4j (10) | A4a, A4b |
| A5 | `a5_claude_has_no_way_around_the_room` | A5a to A5p (16) | A5a, A5e, A5k |
| A6 | `a6_the_git_folder_is_closed` | A6a to A6l (12) | A6a, A6b, A6c, A6i |
| A7 | `a7_claude_writes_no_notes` | A7a to A7p (16) | A7a, A7d, A7e, A7l, A7m, A7o, A7g |
| A8 | `a8_a_message_opens_no_file` | A8a to A8j (10) | A8a |
| A9 | `a9_codex_has_no_connectors` | A9a to A9d (4) | A9a |
| A10 | `a10_the_users_own_sandbox_takes_no_question_away` | A10a to A10g (7) | A10a |
| C1 | `c1_claude_may_take_its_time`, `c1_interrupt_works_meanwhile`, `c1_a_message_that_waited_comes_again`, `c1_a_claude_that_does_not_even_queue_it`, `c1_what_the_program_says_of_a_message`, `c1_the_first_line_of_a_turn_is_lost` | C1a to C1t (20) | C1a, C1c |
| C2 | `c2_a_late_yes`, `c2_a_large_yes` | C2a to C2j (10) | C2a, C2c |
| C3 | `c3_codex_uses_the_rooms_tools` | C3a to C3c (3) | C3a |
| C4 | `c4_a_remembered_answer_holds` | C4a to C4g (7) | C4a, C4b, C4c |
| C5 | `c5_codex_does_not_fail_in_silence` | C5a to C5i (9) | C5a, C5b |
| C6 | `c6_the_rooms_tools_are_named_and_described` | C6a to C6l (12) | C6a, C6e |
| C7 | `c7_nobody_goes_on_alone`, `c7_the_page_shows_each_turn` | C7a to C7l (12) | C7a, C7b, C7g |
| C8 | `c8_interrupt_stops_all_of_codex`, `c8_a_command_that_may_still_run`, `c8_codex_exits_before_it_confirms`, `c8_stop_and_interrupt_end_the_commands`, `c8_what_claude_leaves_behind`, `c8_a_rule_lets_a_command_start`, `c8_a_command_that_cannot_be_ended`, `c8_the_hub_cannot_look`, `c8_whose_a_process_is`, `c8_where_a_process_works` | C8a to C8o (15) | C8a, C8c, C8m |
| C9 | `c9_claude_gets_a_no_from_its_host`, `c9_the_hub_reads_on_while_it_answers`, `c9_nobody_takes_the_answer` | C9a to C9o (15) | C9a, C9c |

For the twelve rows A4 to A10, C2, C3 and C6 to C8 only the last column shows that the setting works. The simulated programs follow it
because that is how the real ones behaved.

## Every edit to an accepted test

These files, as section 2 of the plan lists them, and no other:

| File | Edit | Why |
|---|---|---|
| `tests/fakes/_scenario.py` | It reads its lines itself, keeps them in the report, and lets a program look at a line before the scenario does. A program may have steps of its own | The simulated programs do things by themselves now |
| `tests/fakes/fake_claude.py`, `fake_codex.py` | They do by themselves what "Today" says, and refuse what the real ones refuse | Section 2 of the plan |
| `tests/fixtures/claude`, `codex` | The line that says where they are from; the command line; the questions of the start check; `client_composed`; what is sent and answered at `initialize`, `thread/start` and `thread/resume`; the kind of an edit. `recorded` stays `false` | The new names |
| `tests/m2_util.py` | The two versions. `tools`, `reported` and `gate_answer` instead of `extra` and `gate_status` | B1 to B3, A5 |
| `tests/m2_contract.py` | The command lines and first messages. Refused as well: a second question before the first one is answered, `mcp_status`, `get_settings`, `config/read`, a Codex without `-c`. The Claude that does not answer says nothing at all. In the refused starts the gate fails by its own answer, and "no settings" is a Claude that exits without an answer | The new names |
| `tests/remediation_mutations.py` | The text of MCb, MCd, MXb and AXb | The line that they change is another now |

## The three criteria

Runtime: CPython 3.12.13, SQLite 3.53.1, git 2.43.0, `mcp` 2.3.0, on Linux x86-64, as for M4.

| # | Result at `937758e` |
|---|---|
| D1 | The thirteen suites: 313 run, 303 passed, and exactly the 10 superseded errors. `tests.m2_gate` (11 tests), `tests.m3_ui` (31) and `tests.m4_verify` (70) pass, unedited. `tests.superseded` and `tests.audit_mutations` exit 0. `simulated()`, `child_env()` and `loopback()` are as they were at `3166b0b` |
| D2 | `tests.m5_mutations`: 289 cases of its own and the four with a new text, 341 suite runs, all noticed, exit 0. Every fragment of the five catalogues matches exactly once. The older cases on the changed code were run again as well: 25 of M4's, and 79 of M1's and M2's. All were noticed, `SPa` and `A2d` only because a test hangs or waits, as at M2 and M4 |
| D3 | `tests.real_programs`: 24 rows, 92 plays, none not as wanted, exit 0. As root in 89 s, and as an ordinary user in 95 s, with the same results. The builder ran it; the verifier has to run it too |

## The run with the real programs

`python -m tests.real_programs <folder>` at `937758e`, 89 seconds on four cores. "with" is the code as it is. "without" is the same without the
correction that the case takes away, and shows the fault.

```text
commit 937758e3ae773f61c309a8d4fbe7a6e127c7fc6b
Linux-6.18.44-fc-v5705-x86_64-with-glibc2.39, Python 3.12.13
SHA-256 b4867406bbf4053e627d466a46dde08b509962e4f0cd240deefc08ed440617d5  claude
SHA-256 046cfe6da4cb02263537141873d63f8a7b457062aabc4a47d99a08c37ccec51b  codex
c2_late     with            47 s  it waits after 45 s, done
c2_late     without: C2a    31 s  sent no response or progress for 30s, not done
a1          with             4 s  asked 4x, own-hook 6x
a1          without: A1a     4 s  hook 6x, key-helper 6x, own-hook 6x, prompt-hook 6x, tool-server 6x
a2          with             3 s  nothing
a2          without: A2a     6 s  changed-settings 3x, of-the-project 4x, of-the-subfolder 8x
a2          without: A2b     4 s  of-the-project 2x
a3          with             2 s  shown: README.md delete, a.txt update, elsewhere.txt update, b.txt replace, c.txt replace, x.txt add in docs elsewhere; moved: no
a3          without: A3a     2 s  shown: README.md delete, a.txt update, b.txt replace, x.txt add in docs elsewhere; moved: yes
a3          without: A3c     2 s  shown: README.md None, a.txt None, elsewhere.txt None, b.txt None, c.txt None, x.txt None in docs elsewhere; moved: no
a3          without: A3d     2 s  shown: README.md delete, a.txt update, elsewhere.txt update, d.txt add, b.txt replace, c.txt replace, x.txt add in docs elsewhere; moved: no
a3          without: A3m     2 s  shown: README.md delete, a.txt update, elsewhere.txt update, b.txt add, c.txt update, x.txt add in docs elsewhere; moved: no
a3          without: A3u     2 s  shown: README.md delete, a.txt update, elsewhere.txt update, b.txt replace, c.txt replace, x.txt add; moved: no
a4_claude   with             1 s  asked 2x
a4_claude   without: A4a     1 s  tried to open it 2x
a4_codex    with             1 s  live: False 2x
a4_codex    without: A4b     1 s  live: True 2x
a5          with             1 s  more tools: none
a5          without: A5a     1 s  more tools: AskUserQuestion, CronCreate, Edit, EnterPlanMode, EnterWorktree, ListAgents, ScheduleWakeup, SendMessage
a5_visitor  with             2 s  refused, turns for it: 0
a5_visitor  without: A5e     1 s  taken, turns for it: 1
a5_helper   with             1 s  worktrees: 2
a5_helper   without: A5k     2 s  worktrees: 3
a6          with             3 s  project: kept, asked 1x; worktree: kept, asked 1x; no-git-yet: kept, asked 1x
a6          without: A6a     3 s  project: changed, asked 1x; worktree: changed, asked 1x; no-git-yet: changed, asked 1x
a6          without: A6b     3 s  project: kept, asked 1x; worktree: kept, asked 1x; no-git-yet: changed, asked 1x
a6          without: A6c     3 s  project: kept, asked 1x; worktree: changed, asked 1x; no-git-yet: kept, asked 1x
a6          without: A6i     3 s  project: changed, asked 1x; worktree: changed, asked 1x; no-git-yet: changed, asked 1x
a7          with             2 s  nothing
a7          without: A7a     2 s  notes 2x
a7          without: A7d     2 s  notes 2x
a7          without: A7e     3 s  notes 2x
a7          without: A7l     2 s  notes 2x
a7          without: A7m     2 s  notes 2x
a7          without: A7o     3 s  notes 2x
a7          without: A7g     2 s  for-its-app 2x, helpers-notes 2x, helpers-notes-below 2x
a8          with             1 s  opened: nothing
a8          without: A8a     1 s  opened: of-a-colleague 1x, of-the-human 1x
a9          with             2 s  no such tool 2x
a9          without: A9a     2 s  read, unasked 2x
a10         with             2 s  asked and kept 2x
a10         without: A10a    2 s  deleted, unasked 2x
b1_gate     with             2 s  without a message: idle; without its gate: refused: native permission enforcement not verified: mismatch in gate; its message: queued
b1_gate     without: B1c     1 s  without a message: idle; without its gate: running; its message: delivered
b1_mode     with             1 s  refused
b1_mode     without: B1f     1 s  idle
b2          with             1 s  idle 2x
b2          without: B2d     1 s  refused: native permission enforcement not verified: mismatch in sandbox, networkAccess True 2x
b2          without: B2e     1 s  refused: native permission enforcement not verified: mismatch in sandbox, writableRoots ['/'] 2x
b2          without: B2f     1 s  refused: native permission enforcement not verified: mismatch in sandbox, excludeTmpdirEnvVar True 2x
b2          without: B2g     1 s  refused: native permission enforcement not verified: mismatch in sandbox, excludeSlashTmp True 2x
b3          with             1 s  Claude Code 2.1.358 idle, Codex 0.180.0 idle
b3          without: B3a     1 s  Claude Code 2.1.358 refused: native permission enforcement not verified: mismatch in version, Codex 0.180.0 idle
b3          without: B3b     1 s  Claude Code 2.1.358 idle, Codex 0.180.0 refused: native permission enforcement not verified: mismatch in version
b4          with             4 s  claude: goes on, stopped: CLI exited: its earlier conversation is gone; the next start begins a new one, idle. codex: goes on, stopped: CLI exited: its earlier conversation is gone; the next start begins a new one, idle
b4          without: B4a     3 s  claude: stopped: CLI exited: its earlier conversation is gone; the next start begins a new one. codex: goes on, stopped: CLI exited: its earlier conversation is gone; the next start begins a new one, idle
b4          without: B4b     3 s  claude: goes on, stopped: CLI exited: its earlier conversation is gone; the next start begins a new one, idle. codex: stopped: CLI exited: its earlier conversation is gone; the next start begins a new one
b4          without: B4e     4 s  claude: goes on, stopped: CLI exited: its earlier conversation is gone; the next start begins a new one, stopped: CLI exited: its earlier conversation is gone; the next start begins a new one. codex: goes on, stopped: CLI exited: its earlier conversation is gone; the next start begins a new one, idle
b4          without: B4f     4 s  claude: goes on, stopped: CLI exited: its earlier conversation is gone; the next start begins a new one, idle. codex: goes on, stopped: CLI exited: its earlier conversation is gone; the next start begins a new one, stopped: CLI exited: its earlier conversation is gone; the next start begins a new one
b5          with             2 s  idle, lines that were too long: 0, old answers that it knows: 4
b5          without: B5a     7 s  stopped: start failed (TimeoutError), lines that were too long: 1, old answers that it knows: 3
c1          with             8 s  while it thinks: delivered, interrupted; while a command runs: delivered, idle
c1          without: C1a     7 s  while it thinks: delivered, interrupted; while a command runs: queued, stopped: CLI exited: no answer to the user message
c1          without: C1c     9 s  while it thinks: queued, agent a is only being handed its turn; try again in a moment; while a command runs: delivered, idle
c2_large    with             1 s  allowed 1x, written
c2_large    without: C2c     2 s  allowed 1x, Permission prompt tool returned an invalid result
c3          with             2 s  asked 0x, sent 2x
c3          without: C3a     2 s  asked 4x, sent 2x
c4          with             1 s  touch x: asked 1x, rm -r y: asked 1x
c4          without: C4a     1 s  touch x: asked 2x, rm -r y: asked 2x
c4          without: C4b     1 s  touch x: asked 2x, rm -r y: asked 1x
c4          without: C4c     1 s  touch x: asked 2x, rm -r y: asked 1x
c5          with             1 s  Which database? | Going on. | (Codex could not finish this turn: You’ve hit your usage limit.
c5          without: C5a     1 s  Which database? | Going on.
c5          without: C5b     1 s  Going on. | (Codex could not finish this turn: You’ve hit your usage limit.
c6          with             2 s  described: 4, briefed: claude codex
c6          without: C6a     2 s  described: 4, briefed: nobody
c6          without: C6e     1 s  described: 0, briefed: claude codex
c7_claude   with             4 s  turns that nobody asked for: 0
c7_claude   without: C7a     2 s  turns that nobody asked for: 1
c7_codex    with             5 s  goes on by itself: no no
c7_codex    without: C7b     2 s  goes on by itself: yes yes
c7_page     with             4 s  One. running, interrupted
c7_page     without: C7g     4 s  One. running, agent a is only being handed its turn; try again in a moment
c8_command  with             4 s  went on after the interrupt: no
c8_command  without: C8a     3 s  went on after the interrupt: yes
c8_helper   with             8 s  went on after the interrupt: no no
c8_helper   without: C8c     5 s  went on after the interrupt: yes yes
c8_helper   without: C8m     5 s  went on after the interrupt: yes yes
c9          with             2 s  SandboxNetworkAccess: denied, goes on; elicitation: denied, goes on
c9          without: C9a    12 s  SandboxNetworkAccess: not on record, waits; elicitation: not on record, waits
c9          without: C9c    12 s  SandboxNetworkAccess: denied, waits; elicitation: denied, waits
rows: 24, plays: 92, not as wanted: 0
```

## What stays open

Section 5 of the plan holds as it is. In addition, for M5's list:

- **A message to Codex can get lost.** You write while Codex works, and press Interrupt or Stop before it has taken the message up. The page
  says delivered, but Codex never sees it. That has been so since M2. The repair is about 15 lines: send `clientUserMessageId`, and count
  the message only when an item with that `clientId` comes back (tried on a copy).
- **A message to Claude can get lost** if its process is killed within about 30 ms after it has begun with it.
- **Lines above 1 MB are dropped.** So Codex cannot delete a very large file: that is refused, and you are not asked. And a Claude turn
  whose refused edits come to more than 1 MB leaves the page at "running" until your next message. If it is Claude's first line of a turn,
  the hub does not see in which mode that turn runs.
- **The adapter for Antigravity** also asks file by file and gives one answer, without judging the earlier yeses again (finding 1), and
  Interrupt says nothing if its program exits first (finding 3). It stays switched off.
- **Interrupt is refused until Claude has begun with its first message,** for example while a slow tool server of yours starts. Stop works.
- **In `workspace` A6 closes the git folder of the project only.** An agent can make one in a folder below its own. And in a room on a
  folder that holds several repositories it can change the branches of each. The README says to make a room on one project.
- **A remembered yes for a file is about its name.** If a link takes its place later, the yes still counts, except for the closed folders.
- **A room without git that you made on a link** follows that link if it leads elsewhere later.
- **On the Mac** your own Claude settings can name a sandbox that leaves files open (`sandbox.limits: "network"`). By the program's own text
  that does not count where the hub switches the sandbox on, as it does in `workspace`. Try it there.
- **Two settings of your own** still let Claude do something unasked (above): `autoMemoryDirectory` and `disableAllHooks`.
- **That Codex could not finish a turn** is posted under the agent's name (C5). An agent could write such a sentence itself.

**Not tried:** a Mac, a working login, the real models, `aarch64`.
