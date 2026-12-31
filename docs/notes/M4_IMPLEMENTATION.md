# M4 implementation: worktrees and the verifier

Status: all five steps of [M4_PLAN.md](M4_PLAN.md) are built on branch `claude/inspiring-dijkstra-kq6xbp`, 2026-12-28.
- **Steps 1 to 4**, the hub part: Codex accepted them at `3166b0b` (`M4_REVERIFICATION_2.md` on `audit/m4-independent`). Two bugs
  that showed on your Mac after that are fixed at `f4e2986`: see "Two bugs on a Mac". Between Codex's look at `7621780` and `3166b0b`
  the production code changed in three places, each by your decision (see "word by word").
- **Step 5**, the page (AC-22), is built on the accepted redesign, `ce7349a`: see "Step 5: the page".
- Codex looked at all of it at `27cf93d` and put it on HOLD with three points (`M4_REVERIFICATION_3.md` on `audit/m4-independent`). All
  three are closed: see "Codex's three points at `27cf93d`".

**Live provider execution stays disabled:** M4 does not touch the M2 gate.

## What was built

| Unit | What it does |
|---|---|
| `agent_room/verify.py` (new) | All that runs git or a room's commands: an agent's worktree, a run, and their clean-up |
| `agent_room/session.py` (new) | Kills every process of a command's session. The hub calls it, and the watcher of a killed hub runs it |
| `agent_room/hub.py` | `set_commands`, `verify`, `cancel_run`; approvals for `verify`; the endings of a run; the deny for a path that leads into the home |
| `agent_room/schema.sql` | Schema 5: the table `test_runs`, and columns for a room's commands and an agent's worktree. An M3 database is refused, not converted |
| `agent_room/server.py` | The room tool `request_verification(ref?)` |
| `agent_room/adapters/__init__.py`, `process.py` | A CLI works in its agent's worktree, and its process checks that it is there before the CLI runs |
| `agent_room/web.py` | The page's actions `set_commands`, `verify` and `cancel_run`; in its state, each room's commands and runs and each agent's branch |
| `agent_room/static/` | The page: see "Step 5: the page" |
| `tests/m4_verify.py`, `tests/m4_child.py`, `tests/m4_mutations.py` | 74 tests named after their criterion, a hub to be killed, 478 mutation cases |
| `tests/m4_ui.py` (new) | 19 tests for the page. They need the `ui` group and Playwright's browser, as `tests.m3_ui` does |

## What differs from the approved plan

Four review rounds changed how it works. M4_PLAN.md section 3 describes what was built. The criteria are unchanged, but for
what you added to AC-7 (refs that start with `-`), AC-9 (a process that outlives its run) and AC-22 (a click is for the commands that
the page showed).

1. **The hub's git does not read the project's config at all**, and only reads through what agents can write to. The plan
   closed two ways to have it run a program, and there were more. The hub makes by itself what `git worktree add` would make.
2. **A run copies the commit instead of borrowing the project's objects** (this changes decision 1). The price is a copy of
   the project's history for every run.
3. **A worktree is filled in the home and then moved to its place.** Everything the hub makes outside the home is made
   through folders that no link can redirect. The home and the folder beside it must be on one disk.
4. **The hub looks up what a name means.** A name that means two things is refused, and so are names like `main~1`.
5. **A run sees the commit and its history, and no tags.** Tests that need a tag fail. A project without its whole history
   (`git clone --depth`) cannot be verified until `git fetch --unshallow`.

## What each review round found

Only what a reviewer, or I, reproduced on the code of that round. Each has a test that fails on the code before it.

**Round 1**, one reviewer, `f0a142b`: 1 blocker, 11 others.
- Blocker: a git alias that poses as a transport was run when an agent asked for an unknown SHA.
- A file or a very deep folder left by one run blocked every later one. A test that waits for all its children never ended
  where `/bin/sh` is bash. A failed start removed a branch that somebody else had just made. A named pipe in `.git` hung the
  hub. An interrupt that was over before git had answered did not end the request. Smaller: the verdict's line, a user's
  `clone.defaultRemoteName`, `HEAD` around a remembered deny, shallow projects, a ref with a NUL. Hooks in the config of
  newer git versions were pointed out without a reproduction, and are closed by the same change.

**Round 2**, the same reviewer, `5dcc686`: 2 blockers, 3 others. (The reviewer called the second one "should fix". It let a
failing commit read `passed`.)
- Blockers: an agent could write the config of the hub's own view of the project; and it could swap a git object during a run.
- `git log` failed in runs of shallow projects, the hub made files where links in `.git` led, a NUL in `.git/commondir`.

**Round 3**, three reviewers who knew of no earlier round, `b9b6df4`: blockers in every area.
- Agent Room's own folder: a link in place of a room's folder had a worktree made in the home (found by all three). A link in
  place of its own worktree had an agent started there. Links swapped in while the hub worked did the same for `.git`.
- Deletion: the clean-up of a failed start, or the checkout, followed such a link and deleted or overwrote somebody's folder
  (won 12 times out of 12). A symbolic branch had a branch of the user's deleted. Clean-up changed the modes of files that
  have another name elsewhere. A hub started on a private folder deleted a `verify` in it.
- A faked pass: a tag called `main`, or like the start of a SHA; a replacement for a commit; `.git/shallow`, which hides a
  commit's history; a rewritten ancestor behind `main~2`.
- Others: `.git/packed-refs` as a link into the home was read; a full disk left half a view, which blocked every later start;
  a hub that was closed during a start left what blocks the next; `.git/commondir` led to another repository.
- Not changed: a hub that is killed during a first start still leaves its branch, and the next start is refused and names
  it. AC-4 asks for that. It used to leave three things.

**Round 4**, three new reviewers, also told nothing, `977a353`: nothing.
- Two reviewers, on worktrees and the home and on code without approval, reproduced no defect.
- **The third, on faked results, was stopped by a safety filter of the AI service before it had tried anything.** So nobody but
  the author has reviewed that area since round 3's corrections. The author ended about 600 runs in every way, at random
  moments: each had one ending, one message that agreed with it, and `passed` only after its commands ran and exited 0. That
  script is not in the repository.

## AC-5, AC-7, AC-9 and AC-15, word by word

AC-21 wants a case for each protection that these four name. Codex held M4 because two were missing (now A7p and A9x). Reading
the four word by word showed more: protections without a case; old cases that took away one of two layers, so that the request
was still refused and only the reason was wrong; cases that a test noticed because something else broke first, or because a wait
ran out; and tests that did not look. Then fresh reviewers tried to break the list in two rounds. Five of them found 47 changes
that no test noticed, and four others 98 more. All of these are closed: 284 cases are new, and the tests are stricter. Each
protection now has its case, but no list has every change that somebody could make: the second of these rounds looked longer,
and found more than the first.

The production code has changed in three places since Codex first looked, because three promises were not quite kept. You decided on each:

- **A ref that starts with `-`** was refused only because nothing had such a name, and `git push . HEAD:refs/heads/-x`, which an
  agent can run, makes one. Now the hub refuses it whatever has that name.
- **What one run leaves** could reach the next through a process that had left its session: the next checkout stood where its own
  had been, and a failing commit read `passed`. Now each run has a new folder with a name that nobody can guess. A process that
  goes looking for the next run on purpose stays a known risk until M5 adds a sandbox (M4_PLAN.md, AC-9).
- **No live process of a run's sessions** was not true of one with a process group of its own, as GNU `timeout` and bash with
  `set -m` make it, because only the command's own group was killed. The last round found that. Now the whole session is, with
  `ps` and `getsid()`, on Linux as on macOS, and also when it is the hub that was killed.

"Seen" is what the assertion about that protection then found. A case takes its protection away in every layer.

### AC-5

**Nothing else runs.** The case for each program at each occasion. Seen each time: the mark that the program leaves.

| | the first start | a request | an unknown SHA | a run |
|---|---|---|---|---|
| a `post-checkout` hook | A5z, A5cg | A5ax | A5at (another hook) | A5n |
| an `fsmonitor` program | A5o; A5cc (the user's own) | A5ag | A5at | A5aa |
| `core.attributesFile` with a filter | A5p | A5ag | A5at | A5ab |
| a remote with a program, for missing objects | A5p, A5bb, A5bc | A5am, A5ba | A5q, A5az | A5ah |
| its worktree's `.git` at a repository of its own, with another filter | A5av | A5r | A5at | A5au |

A5z, A5n and A5ax check files out with the project's hooks, and A5cg runs the setup command in the new worktree. In A5o, A5p, A5q
and A5am the hub's git works in the project itself. A5bb and A5bc fetch before a first start, A5az fetches a SHA that is missing,
and A5ba looks at what a commit changes. In A5aa and A5ab the run's git reads the project's config, and in A5ah it fetches from
the project, with git's own guard off. The others ask `git status`: A5r, A5au and A5av in an agent's worktree, A5ag and A5at also
without the hub's options. Three more are about who asks: A5al, the human's request does it; A5aj, the room tool does; A5ak, the
git of the tested commands reads the project's config. And three about other occasions, with `git status` in an agent's worktree:
A5bd, a later start; A5be, a stop; A5bf, the start of a hub.

**They use the right repository.**

| | the first start | a request | an unknown SHA | a run |
|---|---|---|---|---|
| although an agent's `.git` leads to its own | A5aw: other files | another commit: A5d, A5bj; A5bg, after a second start; A5bi, if the human names its branch | A5ac: accepted | A5ad: another commit was tested |
| although a stray `GIT_DIR` names another | A5ao, A5u: other files; A5bh: the agent's own git used it | A5ap: another commit | A5ai: accepted | A5t: that one was written to |
| although the project is a linked worktree itself | A5cj: other files | A5ck: another commit | | |

| The words | Case: what it does instead | Seen |
|---|---|---|
| the user's own filter, from `~/.gitconfig`, does run | A5v: git gets no home; A5ar: no file of the user's that names filters; A5as: not the user's `PATH`; A5cf: no home in a run; A5bk, A5bl: the shared `core.attributesFile` takes the place of the user's; A5bn, A5bo: it has no longer than a look, 4 seconds | it did not run, at a first start or in a run; the file was not filtered; the start failed, or the run timed out |
| and does not see the secret | A5s: git gets the hub's environment; A5aq: all but what is called a secret; A5bm: `HTTPS_PROXY` and `SSH_AUTH_SOCK` | it saw the secret, at both |
| the tested commands see only section 3's variables and what `sh` adds (`PWD`) | A5f: they get the hub's; A5cd: all but git's; A5bq: `HTTPS_PROXY`; A5ce: `CI=true`; A5ae: only the setup command gets the hub's; A5bp: an agent's run gets one more | other names among them |
| (section 3) `PATH` is the hub's | A5br: the system's own | another `PATH` |
| (section 3) `HOME` and `TMPDIR` are two empty folders of the run's | A5w, A5x: they are the user's and the system's; A5af: something is in them; A5ca: an agent's run has the `HOME` of its CLI | another path; not empty |
| their `git branch` changes nothing in the project | A5h: the run is a worktree of the hub's view | the branch `made` in the project |
| their `git config` | A5y: the run shares the project's config | `user.name=evil` in the project |
| their `git push origin` | A5g: the run is a clone, with its `origin`; A5an: only while setup runs; A5bs: only an agent's run; A5bt: `origin` is where the project itself pushes to | the branch `pushed` there, and `other` gone |
| nothing else changes | A first start writes to the project's config (A5ay), to `.git/info/exclude` (A5bw) or to the user's `~/.gitconfig` (A5bx); the making of a room does (A5by); a request leaves a ref (A5bv), and so does a run (A5ch); a run writes to its agent's worktree (A5bz) or to the project's `node_modules` (A5bu); a hub that starts has git forget a worktree of the user's (A5cb) | that file, ref or folder |

### AC-7

| The words | Case: what it does instead | Seen |
|---|---|---|
| each gives its reason | A7x: every refusal says `refused`; A7ac: the room tool does; A7bk: only the first answers, and the next requests wait for ever | the reason was not there, at any of them, or at any over MCP; no answer |
| stores no run | A7y: every refusal leaves a row | a row more, at any of them |
| and starts nothing | A7z: every refusal starts a process; A7ah: the one for an unfinished run asks the human; A7ay: that one is carried out later; A7ao: every refusal gives the agent a turn; A7az, A7ba: only the one for an unfinished run does, or a deny | a task more; a request more; a run more; a turn |
| no test command | A7a: it is not asked for; A7aa: a setup command will do; A7br, A7bs: only an agent needs one, or only the human; A7au: one that the human takes away again stays; A7bi: the request waits for one | accepted; no answer |
| no repository | A7b: it is not asked for; A7ag: only the human is asked; A7bc: not an agent that names nothing; A7ad: one that is gone will do | accepted, with a `.git` made later; another reason; accepted |
| a ref that names no commit | A7p: a run is stored for it; A7bt, A7bu: only for the human, or for an agent; A7ae, A7at: the SHA of a folder or a file will do, or a tag on one; A7bw: the beginning of any SHA; A7bl: whatever a detached `HEAD` holds; A7ar, A7as: a folder of branches, a pattern, or the end of a branch's name; A7bh: a file of git's that is missing gives no reason | accepted; `internal error` |
| or starts with `-` | A7q: the hub does not look; A7ak: the room tool drops the dash | `-x`, which a branch was called, was accepted; `-main` was |
| an agent's `HEAD~1` | A7r: the project reads it as its own; A7bv: it is counted from the agent's branch | accepted |
| or `@` | A7s: the project reads it as its own; A7al: the room tool takes it for `HEAD` | accepted |
| no ref from the human | A7d: it means the project's `HEAD`; A7ax: the commit of the last run | accepted |
| an attached session | A7t: it counts as an agent that runs; A7bb: it is not asked for if it names nothing | accepted; `internal error` |
| an agent with an unfinished run | A7u: nobody looks, and the database allows several. One does not count if it is queued (A7w), running (A7aq), of another commit (A7ai), of an earlier launch (A7aj), of other commands (A7bg), older than 900 seconds (A7be), or cancelled and not yet over (A7bf), or if the agent names a branch now (A7bd). A7an, A7bj: the second request waits | accepted; `internal error`, where only the database refused; no answer |
| also when it asks twice at once | A7v: a pause between looking for one and storing the new one | four of four were accepted |
| a remembered deny of the tool | A7h: the call is not judged; A7l: not when it says `HEAD`; A7am: not when it names a branch; A7av: not if the rule says `HEAD`; A7bn, A7bo: not if the rule is for the room, or for everywhere; A7ab, A7aw: not when the deny comes while git looks | accepted |
| a CLI's own request for `verify` is denied as unclassified | A7j: it is one like any other; A7af: it is when an adapter hands it on; A7bm: it is while the hub asks for a run of that agent's; A7bx: the human is asked; A7ap: the CLI is told `denied` | a remembered allow answered it; a request; the reason was not there |
| `set_commands` refuses a command that reads like a credential | A7k: it takes any text; A7bp, A7bq: it looks at one of the two commands only | stored, as the test command and as the setup command |

"The tool" is `request_verification`. A remembered deny of `verify`, the approval, gives a run that is `denied` (AC-15).

### AC-9

| The words | Case: what it does instead | Seen |
|---|---|---|
| what one run leaves does not affect the next: a file that the tests need, ignored in the checkout | A9s: `build/` is kept; A9ai: only for the same commit | a commit that builds nothing `passed`; the file was there |
| or beside it | A9t: `../node_modules` is kept; A9ad: `HOME` and `TMPDIR` are; A9bj: `~/.cache` is | that commit `passed` |
| (what it did to its repository) | A9by: the repository is kept | the tag and the setting were there |
| (its result) | A9aq, A9bz: what has passed once is not run again, or what has failed; A9ca: setup is not | `passed` or `failed` twice, where every other run passes |
| (what the hub holds open) | A9bx: a descriptor for each command; A9cl: one for each folder that it deletes | more of them after three runs |
| a read-only folder | A9c: it is not made writable; A9al: not in the checkout; A9bu, A9bv: not the outermost, or one that is deep; A9bw: nor one that can only be written to | the run's folder was still there |
| (a very deep folder, or a file in its place) | A9cj: it is emptied from the bottom, however deep that is; A9cn: a file is left | the same |
| (what cannot be deleted) | A9co: it keeps the rest; A9ck: the log does not say at which step; A9cm: or it names what was only gone by then | the rest was still there; another text |
| a symlink in place of `verify/`, which is removed | A9b: it is left; A9aj, A9br: only one that leads to nothing is; A9bq: a hub that finds one does not start | the link was still there; that error |
| and not followed | A9u, A9ak: what it leads to is deleted, after a run or when a hub starts; A9aa, A9bs, A9bt: it gets another mode, or what is in it does; A9ap: the next run writes there | the folder behind it had changed |
| (nor is another link) | A9cp: one that a run has left; A9cq: one that takes a folder's place while that is deleted | the folder behind it was empty |
| a process that outlives its run and goes on writing where its files were | A9ax: every run has the same folder | a commit whose check fails `passed` |
| because every run has a new folder with a name that nobody can guess | A9ay: it is named after the time | two names that begin alike |
| runs of two rooms never overlap | A9d: each run has a lock of its own; A9ag: each project does; A9ar: agents' runs do; A9bm: a cancel makes a new one; A9ah: the checkout does not wait; A9av: a cancelled run goes on; A11c: what it started in a process group of its own does | one began before the other had ended |
| (nor does their clean-up) | A9az, A9ce: a cancel, or the next run, empties `verify/` at once; A9cd: nobody waits for that; A9bk, A9bl: a second cancel cuts it short; A9ch: a hub does it only after it has started | the other's files were gone; one began before the other had ended; the folder was still there |
| a failing test | A9ba, A9bb: it gets a second try, in the same folder or in a new one | `passed` |
| that prints blank lines | A9v: they get no mark; A9ab: `\r` and `\f` break no line; A9as: the message is cut at 10,000 characters | a line without the mark; the last line was not the verdict |
| and a passing verdict of its own | A9e: no line gets a mark; A9z: `: passed` in the output counts; A9cc: the last line becomes the reason | a line without the mark; `passed`; another first line |
| reads `failed` | A9bh: output that is no UTF-8 is an error | `error` |
| in the message's first line | A9w: the first line does not say how it ended | `failed` was not in it |
| and last line | A9f: the last line is not the verdict; A9cb: not for an agent; A9bn, A9bo: an agent gets the first 1,000 characters, as its turn or from `read_messages` | it was another line |
| after 50 MB of output the hub has grown by less than 20 MB | A9j: it keeps everything; A9an: everything of the setup command; A9bi: all of the error stream | it grew by over 100 MB |
| and stored at most 4,000 characters of it | A9x: no limit; A9am: one for each command; A9bf, A9bg: a higher one if it fails, or for an agent; A9ac: the first 4,000; A9at, A9be: the output is also kept in a file, in the home or in the system's folder | more than 4,000; the end was missing; the file |
| with no part of a key that lay across the cut | A9g: redacted after the cut; A9bc: not redacted if it fails; A9h: what is held may begin inside a key; A9i, A9af: the same if setup printed something, or was what printed it; A9au: the margin is shorter than a long key | the rest of a key |
| and no mention of the run's folder | A9k: its path stays; A9bp, A9cg, A9cf: by itself, within a line, or in what setup prints; A9y: its real path, where the home is a link; A9ci: the shorter of the two goes first, or not, by chance; A9ae: half of it, at the cut; A9ao: in long output; A9bd: if it takes too long (AC-13's test looks); A9aw: where the path has special characters | the path |

### AC-15

| The words | Case: what it does instead | Seen |
|---|---|---|
| the human says no | A15a: the answer is not looked at; A15z: the commands run while he is asked | `passed`; a run had begun |
| (he is asked about each run) | Not if the agent names a branch (A15ao), has had a yes before (A15aq) or runs in `workspace` mode (A15ar). A15ap, A15bz: one answer, or one no, is given to all that ask for the same. A15by: a run that waits for him is called `queued` | a run was not `waiting` |
| before it begins, its agent is stopped | A15i: the run goes on. It does if the CLI ended by itself (A15al), if the hub stops the agent for what it did unasked (A15ax), if it is not the next in the queue (A15av), or if it is of a branch that the agent named (A15aw) | still `waiting` or `queued`; the command had run |
| or interrupted | A15j: the run goes on. It does if an earlier turn asked for it (A15ad), if a rule let it through (A15ae), at the second interrupt (A15au), if it is queued (A15bp) or waits (A15bq), and until the interrupt has worked (A15ah) | still `waiting` or `queued`; a turn for it; the command had run (A15j, A15bp: with Claude, too) |
| (and a request that git still looks up) | A15ba: the second interrupt does not count; A7aw: none does if the agent named a branch; A15ay, A15az: the agent may ask while its turn is being ended, or Codex may | a run |
| (by an interrupt that there was) | A15bb: one that was refused counts, too | `denied` |
| a deny rule for `verify` is added | A15n: none counts; A15ab, A15ac, A15br: none for everywhere, for the agent, or for the room; A15bc: none that comes from a no that is remembered; A15e: none once the run is queued; A15u, A15bi: an older or a newer allow wins; A15ai: the human is asked all the same | the command had run; a request |
| or the rule that let it through is revoked | A15f: nobody looks again; A15bd: the human is asked instead | the command had run; a request |
| `denied` | A15p, A15bx: recorded as `cancelled`, or as `interrupted`; A15af: the room is not told | another word; no message |
| (for good) | A15bw: the hub asks once more when the agent is back | a request more |
| with the reason | A15k, A15v: none after the human's no, with a note and without; A15l: when its agent ends or is interrupted; A15m: when a rule is why; A15ag: an empty one; A15q: none in the message | no reason |
| (the agent hears of it) | A15be: the message starts no turn; it does not get one if it is busy (A15bf), if the no had no note (A15bl), if the rule was there before (A15bm) or was revoked (A15bg) | no turn; no message for it |
| and no command starts | A15r: setup runs before the human's no is recorded; A15aa: before a rule's; A15s: both commands do; A15bu, A15bv: they run after a rule's no, or the human's | `denied`, and a command had run; the run's folder was there |
| an interrupt gives the agent no new turn, with Codex as with Claude | A15x: Codex is told; A15y: Claude is; A15d: both are; A15bo: a run ends only when its agent's process has | a turn that nobody asked for |
| (and only for that run) | A15bh: it is told of none that comes later either | no message for it |
| once a run has begun, stopping its agent does not end it | A15g: it does; A15bs: in its first moments; A15bj: while setup runs; A15bk: if a rule let it through; A15bn: if the hub stops the agent; A15bt: the agent's next start does; A15an: its result is not handed over | `denied` or `interrupted` instead of `passed`; nothing |
| or interrupting | A15o: that does | `interrupted`, with Codex and with Claude |
| (nor does a rule) | A15as, A15at: a new deny rule does, or the end of the rule that let it through | `denied` instead of `passed` |
| (its agent) | A15t: any agent's end will do; A15aj: any agent's interrupt; A15ak: also for the human's own run | another's run was no longer `waiting` or `queued` |

Not about one word: A5b and A5e take several of these away at once, and A5ci is about a user whose git splits its index. A7i, A7by,
A7bz and A15h are about an agent that is stopped, started again or interrupted while git looks its commit up, A6c about whose
commit a request without a ref means, A15w and A15am about who is told of a denial. In A5a, A7c, A7e, A7f, A7g, A9a, A9l and A15b
one layer of two is gone, and the second still holds. A15c takes one of two, too, and the second only covers a run that still
waits for the human. The rest keep what the review rounds found (A5c, A5i to A5m, A7m to A7o, A9m to A9r). On the way three gaps
turned up elsewhere: A6d, a run takes the room's commands as they are at its turn, not those that the human saw; A12c, only a pass
starts a turn; A19b, an agent's own next request does not settle a pass that could not be stored.

### Where the words say more than the code does

Found on the way and tried. None of it has changed.

- "What one run leaves": what the hub may not delete ends every later run as `error`, and what lies elsewhere on the disk stays,
  one folder above `verify/` too. A run that writes into `<home>/git/` has the hub refuse that project until you delete the folder
  that it names.
- "See only section 3's variables" is what the commands are given. A run is not sandboxed (section 7): on Linux a command can read
  the hub's own environment in `/proc`.
- "Nothing else runs": a hook in your own git template (`init.templateDir`) is copied into a run's repository, as `git init` does,
  and runs when the tested commands use git.
- "Starts nothing": no checkout, command, request for approval or turn. Git may have looked the name up by then.
- "A remembered deny of the tool" covers the call that was denied, as every rule does (ARCHITECTURE §9): without a ref or with
  `HEAD`, but not the agent's own branch by its name. A deny rule for `verify` has to name both commands, and it does not touch
  your own runs.
- A deny rule, or the end of the rule that let a run through, counts when the human answers or the run's turn comes, not at once.
  A rule that is revoked changes nothing if another allows the same, or if the human had allowed the run and it only remembered that.
- An agent that is stopped or interrupted while git still looks gets an error. There is no run yet that could be `denied`.
- "With the reason": a note of nothing but blanks is kept as it is, and the message then says `denied ()`.
- "No new turn" is true of the run that the interrupt ended. A message that was already waiting is handed over after it, as in M3.
- "The run's folder" is its path as the hub writes it. With escaped slashes, or broken over two lines, it stays; so does the home.
  If the home is reached through a link, its real path stays when the run also puts a link in the place of `verify/`.
- "A credential" and "a key" are the shapes that `sanitize.py` knows. `PASSWORD=hunter2 make test` is stored.

## Two bugs on a Mac

After Codex had accepted M4, two AC-9 tests that pass on Linux failed on your Mac. Both bugs are fixed at `f4e2986`, and all 73 tests
of that time passed on your Mac at `6315aa6`, as `M4_REVERIFICATION_3.md` records.

1. **`/private.` in the output.** Where the home is reached through a link, the run's folder has two paths, and on a Mac one is the end of
   the other: `/var/...` and `/private/var/...`. They were replaced in the order of a set, which is random. Now the longer one goes
   first. A new test makes such a home on Linux. With the old code it fails there each time.
2. **A folder 3,000 levels deep was not gone after 15 seconds.** The cause is not known: it can be `find`, `rm`, or the depth itself,
   whoever goes there. So the hub now deletes without either, folder by folder, each opened in the one above it, and what lies deeper
   than 20 levels is moved to the top first. For 3,000 levels the longest path was 122 characters (a Mac allows 1,024), nothing was
   done deeper than 21 levels, and at most 24 files were open (a Mac allows 256).

If something cannot be deleted, the rest goes all the same, and the log says at which step it was, and why:
`clean-up: …/verify could not be deleted: removing a file failed: Permission denied`. The test of the deep folder gives each step 15
seconds of its own and names the one that failed. It makes that folder from the inside, without going deep, so that it measures the
hub and not the command.

Old and new were compared on Linux, and what went and what stayed was the same. As root and as a normal user: links, read-only folders,
pipes, odd names, 20,000 levels and 50,000 files. As a normal user also a full disk, and folders of root's, as Docker leaves them: an
empty one goes, and one with a file in it stays.

## Step 5: the page

The redesign (`ce7349a`) is merged at `06aadc2`. Only README.md conflicted: both lines are kept. The merge alone passed `tests.m3_ui`,
96 of 96. Step 5 changes `agent_room/web.py` and `agent_room/static`, and, since Codex's look, one check in the hub's `verify`. The
schema, the adapters and the content policy stay as they were.

| Section 6 | On the page | Proven by, in `tests/m4_ui.py` |
|---|---|---|
| 1. The two commands | Two optional fields under "New room". Later: Tests, "Change the commands". If the hub refuses one, what was typed stays, also when the room itself has been made by then | `the_commands_are_given_with_a_room_and_changed_later`, `a_refused_command_is_said_and_can_be_put_right` |
| 2. Verify | Tests: an agent's branch, sent as `refs/heads/…`, or "Another commit". The commands stand right above the button "Run the tests", with hidden characters spelled out, and that they run as you and outside any sandbox. The click is for these commands: if the room has others by then, nothing runs, and the page shows those | `a_click_tests_an_agents_branch_or_a_commit`, `a_click_approves_the_commands_that_the_page_shows`, `a_click_tests_what_was_chosen_when_it_was_made`, `a_room_without_a_repository_says_so`, `without_a_room_there_are_no_tests` |
| 3. Cancel | On each run in the list that waits, is queued or is running | `what_has_not_ended_can_be_cancelled`, `a_run_whose_end_could_not_be_stored_can_be_cleared` |
| 4. A result | One line, in the conversation and in the list of runs, told from the run that belongs to the message. It opens to the commit, the commands, the time it took and the output | `every_ending_is_told_in_words`, `the_verdict_is_the_runs_and_its_output_is_text`, `the_last_twenty_runs_are_listed_and_each_message_has_its_own` |
| 5. A `verify` request | Both warnings, above its buttons. The last choice reads "everywhere, only to deny", and with it "Allow" is off | `a_request_says_what_an_allow_means`, `the_page_cannot_allow_everywhere` |
| 6. Where an agent works | A line in its open row: its branch, or that it shares the project folder | `each_agent_says_where_it_works` |
| `web.py` | A `verify` that names an agent, or without the commands that were shown, gets a 400 and stores nothing | `a_verify_action_that_names_an_agent_is_refused` |

Three more tests cover the look and the keyboard: contrast and fit in dark and light at three sizes, a name for every control, and
the way from no command to a cancelled run without a mouse.

Each ending reads, for example, "**Tests failed** on `253a5cf045e7` for builder: exit status 1":

| Ending | In words, and why |
|---|---|
| `passed` | Tests passed |
| `failed` | Tests failed: exit status 3. Or: Setup failed: exit status 4, so the tests did not run |
| `timed out` | Tests timed out: during the checkout, during setup, or during the tests |
| `error` | Tests could not run: the kind of error, as `GitError`. The log has the rest |
| `denied` | Tests not allowed: denied by you, or your note; denied by a remembered rule; or the hub's reason, as "agent stopped" |
| `cancelled` | Tests cancelled by you |
| `interrupted` | Tests interrupted: the hub was shut down. Or: the hub ended before it did, or could not store its result |

What the plan left open, and how it is now:
- Commands, "Run the tests", Cancel and the list of runs are in one dialog, "Tests", at the foot of the sidebar beside Accounts. Its
  button says "Running" while a run is queued or at work.
- **The approval area works as you accepted it.** Only a `verify` request differs, by what item 5 asks for. In the conversation its line
  reads "builder asked to test `253a5cf045e7`", and beside the agent stands "Wants to run the tests".
- The page is sent the runs of the open room, as with its messages: the last 20, each that has not ended, and the one behind each
  message that is shown.
- A room on a plain folder cannot have anything tested, so its dialog says that and offers nothing.

Screenshots in dark and light at 1440×900 and 1024×768 are in [design/screenshots](../../design/screenshots) (`results`, `tests`,
`verify-request`, `new-room`). They show a real hub and real runs. Only the project's path was set by hand.

## Codex's three points at `27cf93d`

1. **A case that depended on the umask.** A9bs makes a folder 0700, and with `umask 0077` it was that already. The folder has a mode of its
   own now. No other case depends on the umask, but one depended on luck, and is corrected: see "The umask" below.
2. **The clean-up could change a mode outside.** If a folder was swapped for a link between the look at it and the change of its mode, what
   the link led to became 0700. Its contents were safe, and this takes a process that outlived a run and swaps folders on purpose. Now a
   folder is opened first, not through a link, and changed through its own descriptor. Only one that nobody can read is changed by its
   name, without following a link. If it is a link by then, the log says so, and the rest goes. The test swaps a folder at three moments,
   inside a run's folder and at its top, and looks at the outside folder's own mode as well.
3. **A click named no commands.** The page now sends the two that it shows. The hub compares them where it records the run, after git has
   looked the commit up, so that nothing can change in between. If they differ, nothing runs, and the page reads the new ones at once
   and shows them above the button. A request without them is refused.

The report also shows that my count was wrong: `tests.m4_ui` had 18 tests and not 19. A helper called `tests()` was counted as one. It has
another name now, and with the new test there are 19.

## Every edit to an accepted test

Of the tests from before M4 these four files, as M4_PLAN.md section 4 lists them, and no other:

| File | Edit | Why |
|---|---|---|
| `tests/remediation3_m1.py` | `SCHEMA` 4 → 5. In "a later schema": `user_version = 5` → 6 and "it has schema 5" → 6. In "this number, other tables" and "an experimental schema relabelled": `user_version=4` → 5. `test_runs` added to the list of tables | The schema has a new number and a new table |
| `tests/remediation2_m1.py` | `set_commands`, `verify` and `cancel_run` added to the calls a closed hub must refuse. `request_verification` added to the expected room tools, in the two assertions that list them | New public methods and a new tool |
| `tests/remediation_mutations.py` | Case S04: `user_version = 4` → 5 in the fragment it looks for | The same number |
| `tests/fakes/_scenario.py` | A new step, `{"sh": command}` | A simulated agent has to edit and commit |

`tests/m3_ui.py` is as it was accepted with the redesign, at `ce7349a`. Step 5 edits no test: its own are in a new file.

And of M4's own tests, after Codex had accepted them, these two in `tests/m4_verify.py`, for the second bug on the Mac:

| Test | Edit | Why |
|---|---|---|
| `test_ac3_the_verifier_can_delete_two_things_only` | In its list, `rm` has become `unlink`, `rename` and `rmdir`, in the same function; and one more folder is opened, not through a link | The hub deletes by itself |
| `test_ac9_a_file_in_its_place_or_a_very_deep_folder_is_dealt_with` | The run is watched step by step, each with 15 seconds and a name; the log must have no error; the folder is made from the inside, as deep as before | A failure has to say which step it was |

Three tests are new, and none has been taken out.

For Codex's three points, again in `tests/m4_verify.py`:

| Test | Edit | Why |
|---|---|---|
| `test_ac9_a_folder_that_becomes_a_link_while_it_is_deleted_is_not_followed` | Six swaps instead of one: at three moments, inside a run's folder and at its top. After each it also looks at the outside folder's own mode, which is 0755 whatever the umask is. It counts the open files | Point 2 |
| `test_ac9_what_cannot_be_deleted_says_at_which_step` | The step "making a folder writable" is made to fail at `fchmod`, which is what it calls now, and not at `chmod` | Point 2 |
| `test_ac3_the_verifier_can_delete_two_things_only` | Its list has one more folder that is opened, not through a link | Point 2 |
| `test_ac9_a_link_or_a_read_only_folder_in_its_place_is_dealt_with` | The folder inside the outside one gets the mode 0755 | Point 1 |
| `while_git_looks()`, a helper of three tests | It can ask for the human as well, with the commands that were shown | For the new test of point 3 |

One test is new, `test_ac7_the_human_approves_the_commands_that_were_shown_and_no_others`.

## Acceptance criteria

Runtime: Linux x86-64, CPython 3.12.13, SQLite 3.53.1, git 2.43.0, Chromium 159, as root. `tests.m3_ui`, `tests.m4_ui`
and `tests.m4_verify` ran on a clean clone of `8af139d` with `umask 0022` and again with `umask 0077`, and gave the same. The last two
also pass as UID 1000 with umask 0077 and git 2.56.1. After that only two tests of the page changed, a line each (`3e916f8`): with them
`tests.m4_ui` passed eight times in a row, four times with each mask.

| # | Proven by | Result |
|---|---|---|
| AC-1 to AC-19 | `tests.m4_verify` | 74 run, 74 passed |
| AC-20 | The thirteen M1 and M2 suites; `tests.m3_ui`; `tests.superseded`; `tests.audit_mutations` | 313 run, 303 passed, exactly the 10 superseded errors; 96 of 96, unedited since the redesign; both programs exit 0 |
| AC-21 | `tests.m4_mutations` | Every case was noticed by a completed suite, with a clean control. All 487 were noticed with umask 0077 as well. When each one ran is below |
| AC-22 | `tests.m4_ui` | 19 run, 19 passed |

**When the cases ran.** The method is the same each time: the whole suite for each case, and the unmutated suite first.
- `ab3febb`: all that M4 had then, 383, and the nine existing ones, in one run. A9ah was corrected after it, at `0220d11`, and noticed there.
- `f4e2986`: 62 of 62. The 9 new ones for the Mac, the 15 that those fixes changed, and 38 more that use the changed functions or a changed test.
- `9cec9f7`: 70 of 70 for AC-22 (A22a to A22br). Each undoes one thing that step 5 added, in `app.js`, `web.py`, `index.html` or
  `app.css`. For them the runner can hand the browser a changed file, and it counts a Playwright timeout as a wait.
- `8af139d`: 25 of 25 for Codex's three points, with umask 0022 and again with 0077. These are A9bs, 16 new ones and the 8 that the changes
  made necessary to adapt.
- `3e916f8`: A22bl, A22u and A22bd, whose tests were corrected (next paragraph), with both masks.
- As UID 1000 with git 2.56.1, each case for AC-5, AC-7, AC-9 and AC-15 was noticed as well (at `47c9fc9`, `ab3febb` and `f4e2986`). At
  `8af139d`, `(umask 0077 && python -m tests.m4_mutations A9bs)`, the command in Codex's report, detects the case there and exits 0.

**The umask.** At `8af139d` every case also ran with umask 0077: M4's own 478 against the tests that had noticed them with 0022, and the
nine existing ones against their suites. None depends on the umask. (A18a and A18d leave processes running, and most of the tests that
notice them do so only for that reason. So these two ran against the whole suite.) But this check found a case that depended on luck:
A22bl, a "Tests" button in a hub without a room. Its test looked before the page had read anything, and the case was noticed about half
the time, whatever the umask. The test waits now, and the case was noticed 12 times out of 12. All 74 cases of the page then ran three
more times, and each was noticed every time. In these runs the test for the keyboard failed once without any case: it could open the
dialog before the agent had its branch. It waits for that now, as the others did already.

M3's 16 cases were not run again: their fragments still match, and the tests that notice them are unedited.

In every case for AC-5, AC-7, AC-9 and AC-15 an assertion about it fails (for A7m and A9bq it is the hub's own error). In the big
run that was not yet true of A9ah: it kept the lock of the first test's hub, so it broke by itself, and AC-9's test noticed it by a
wait that ran out. Of the other cases, six are noticed by such a wait and by nothing else, because what they undo is that
something ends or arrives: A2d, A4f, A8b, A10, A11b and A13a. So is W03, one of the nine below, by an accepted test. The runner
names them all in its last line. Tests of another criterion notice A3e (AC-4, AC-9 and AC-18), A3i (AC-1), A4c (AC-3),
A9bd (AC-13) and A12c (AC-7, AC-9 and AC-15).

The nine existing cases:

| Case | Noticed by the suites |
|---|---|
| H01a | remediation |
| H02a | original, audit, remediation, reverification, remediation2, audit2, remediation3 |
| H02c | audit, reverification, remediation2, audit2 |
| H03a | audit |
| XCMD | remediation, remediation2 |
| R08a, V01e | remediation2 |
| R08b | reverification, remediation2, m2_contract |
| W03 | remediation3 |

## Limits and risks

- **A run executes an agent's code as you**, network included. A remembered allow opens that to every commit the agent, or
  the room, asks for. It cannot be remembered for everywhere.
- **`passed` means that the commands exited 0 on that commit.** An agent can weaken the tests themselves.
- An agent that runs programs as you, outside its sandbox, can do what you can. The hub's own folder is kept from its requests,
  from its own git and from links, not from such a program.
- A CLI is told the path of its worktree. If an agent swaps that for a link later, what the CLI makes of it is its own affair.
- Every run copies the project's history, within its 900 seconds: 6 seconds for 116 MB and 20,000 commits here.
- A filter or line-ending setting that only the project's config has is not applied. One in your `~/.gitconfig` is.
- A start is refused in a project that uses SHA-256, and in a partial clone that lacks the files (both tried). One that uses
  reftable should be refused too; this git cannot make one.
- A process that leaves its session survives the end of its run. It does not find the next run's files where its own were, but
  it can look for them, until M5 adds a sandbox. Commands are killed at once, without a warning signal.
- The hub needs `ps`. Where it cannot be run, only a command's own process group is killed, and the log says so.
- An agent's git does not know the filters in your `~/.gitconfig`, because its CLI has a home of its own. The hub uses them when it
  writes a new worktree, so the agent sees those files as changed, and what it commits is the filtered text: with git-crypt, the
  decrypted one. To be settled before anything goes live (M5).
- The page: tried in Chromium only. What the tested code printed is redacted by the hub's patterns for credentials, as everywhere: a
  secret that they do not know is shown.
- A click on "Run the tests" for a branch tests the commit that it is on when the hub looks, not when the list was drawn. The run names it.
- macOS: `tests.m4_verify` passed on your Mac at `6315aa6`. What is newer has not run there, as far as I know: the change of a folder's
  mode in the clean-up (point 2 above), and `tests.m4_ui`. File names that differ only in case are the same file there. Git has had holes there, and one
  reviewer named it as the likeliest place for another. Each command that M4's tests run exists there, except `setpriv`, which one test
  needs when it is run as root.
- On Linux, a folder that a run leaves and that nobody can read is deleted only with glibc 2.32 (2020) or newer: older ones cannot change
  the mode of a folder by its name without following a link. It stays then, and the log says so. Read-only folders are not affected.
- Not tested: real CLIs, git other than 2.43.0 and 2.56.1, Git LFS, submodules, and writing to a really full disk (that was
  simulated; deleting on one was tried).
