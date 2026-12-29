# V1 check

**ACCEPT** [`3365976`](https://github.com/Jasn31s/agent-room/commit/33659769ed564a116828b5c907169e49649eeff7) from `claude/kind-clarke-l8i7ja`,
for Claude and for Codex.

Both problems in `M5_FIXES_REVERIFICATION.md` are gone, the tests give what the documents say, and the merge lost nothing. I found nothing
that would break v1.

This was a simulation: no login, no AI run, no Mac. So it does not replace your checklist in [M5_PLAN.md](M5_PLAN.md), section 5. On the
Mac, look closely at steps 7 and 8 (point 1 under [Later](#later)).

## 1. The two problems

I wrote my own scripts, and they pressed the buttons on the real page in a browser, with the simulated Claude and Codex. The same scripts
ran at both commits.

| What I tried | At `c4fb127` | At `3365976` |
|---|---|---|
| **An Allow still counts after a file has appeared where the card says the path leads.** 32 cases: both AIs, a plain folder and a git worktree, four spellings of the path, and a file appears or not | 4 wrong, all with `shortcut/../draft`. Claude's write replaced the file that had appeared, and Codex was told `accept` | 0 wrong. The Allow expires and the file stays. If no file appears, the Allow counts |
| 28 more cases, not on the page: a file that goes away, links that move, two links in a row, a move, two files in one edit, a notebook | 10 wrong | 0 wrong |
| **Interrupt says nothing when Codex exits before it has confirmed that its commands ended.** Six ways to exit: before its answer, after it, after the end of the turn, with status 0, a moment later, and killed | 6 of 6 wrong: HTTP 200 and no warning. The command then ran to its end | 6 of 6 right: HTTP 409, "One may still be running on this computer". The page keeps it in the agent's box |
| Interrupt with a normal clean-up | No warning, and the command is gone | The same |

The builder's two new tests do test this: with only the two fixes taken out of `3365976` they fail, and with them they pass.

## 2. The tests

On Linux, as an ordinary user, with no network beyond the computer itself. I ran every suite twice: with Python 3.12.13, as in the documents,
and with 3.14.6, because the README's command installs that one on a computer that has no Python. No document mentions a run with it. Both gave
the same results.

| Suite | Tests | Result |
|---|---|---|
| The thirteen M1 and M2 suites | 313 | 303 pass. The other 10 are exactly the ten that `tests/superseded.py` names |
| `tests.m3_ui` | 96 | All pass, also the two that once failed for Codex |
| `tests.m4_verify` | 74 | All pass, also with umask 077 |
| `tests.m4_ui` | 19 | All pass |
| `tests.m5_fixes` | 48 | All pass |
| `tests.m5_live` | 8 | All pass |
| `tests.superseded`, and `tests.audit_mutations` (3.12.13 only) | | Exit 0 |

Of the long runs that break the code on purpose I did only rows A3 and C8, which this commit touches: the tests noticed all 40 cases. The rest
waits until after v1, as you decided.

## 3. The merge

- **Nothing is lost.** Git's own merge of the two parents gives the same files, except for one sentence in `M5_FIXES_IMPLEMENTATION.md` that had
  to change. The code changes of both sides are in it unchanged.
- **M4.** `verify.py`, the page's HTML and CSS, and all M3 and M4 tests are the same files as at `c868f4e`. Elsewhere only the M5 fixes and the
  switch differ. The same 93 M4 tests pass there and here. I also tried it myself: test commands that changed after you saw them do not run,
  clean-up leaves the rights of a folder outside alone, and a cancelled run ends what it had started.
- **`doctor` and `--live`.** The same 8 tests pass at `d1d49f3` and here. The README's commands work as written, root is refused, and only
  `--live` on the command line turns the switch on.
- **What your Mac downloads is there and right.** I ran the install commands that `doctor` prints. The Mac programs that they fetch from npm are
  the ones that `--live` accepts, by their SHA-256. I only compared the files and started neither. Every Python package in `uv.lock` has a ready
  build for Apple silicon and Python 3.14.
- **Steps 2 to 10 of your checklist, as one run for each AI.** Real `doctor` and `--live` processes, the page in a browser, and simulated
  programs in place of the real ones. All of it works, on both Pythons, except for what point 1 below says.

## Later

None of this breaks v1. [AFTER_V1.md](AFTER_V1.md) still holds, and this comes on top:

1. **Whether a command really ends shows only on the Mac, in steps 7 and 8.** For Interrupt with Claude and for Stop
   with both, the hub ends only the AI's program and relies on that to end its commands. The simulated programs do not: `late.txt` appeared, and
   the page said nothing.
   For Stop, the builder saw the real programs leave nothing running, except a command that had detached itself
   ([M5_FIXES_PLAN.md](M5_FIXES_PLAN.md), section 5). For Interrupt with Claude I found no such note. If a step goes wrong there, your own rule
   holds: that AI does not ship.
2. **"Stop it to end them" is not always true.** The page says that if Codex does not confirm its clean-up. In my run Stop then worked without a
   word, and the command still ran to its end.
3. **The card can name the wrong place, if two links come together.** `shortcut/../notes` leads to two places, and the hub looks at both. But if
   `notes` is a link itself, it does not follow that one. In my run `notes` led into Agent Room's own folder. Asked for as `notes`, that is
   refused at once. As `shortcut/../notes` you are asked, and the card says `dir/notes`. It matters only if a program shortens the path before
   it writes. M4 had the same gap. The place to repair is `_leads()` in `agent_room/hub.py`.
4. **The page explains an expired Allow badly.** It says "Withdrawn by you: allowed by the human, but not handed over", and not that a file has
   appeared.
5. **An edit of several files that is refused at the last moment still says "Allowed by you"** for each file. Nothing is written, but the page
   does not say so.
6. **The README leaves out `tests.m2_remediation`,** 25 of the 313 tests. They pass.
7. **Nothing fixes the Python version.** A `.python-version` file would, so that your Mac and the tests use the same one.

**Not checked:** a Mac, a real login, a real AI run, `tests.real_programs`, and the full mutation runs.
