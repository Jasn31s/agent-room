# M4 implementation: worktrees and the verifier

Status: steps 1 to 4 of [M4_PLAN.md](M4_PLAN.md) are built on branch `claude/inspiring-dijkstra-kq6xbp`, 2026-12-22. Step 5,
the page, is not: `agent_room/static` and `agent_room/web.py` are untouched. AC-1 to AC-21 pass at `844b734`,
and what came after changes this report only. **Live provider execution stays disabled:** M4 does not touch the M2 gate.

## What was built

| Unit | What it does |
|---|---|
| `agent_room/verify.py` (new) | All that runs git or a room's commands: an agent's worktree, a run, and their clean-up |
| `agent_room/hub.py` | `set_commands`, `verify`, `cancel_run`; approvals for `verify`; the endings of a run; the deny for a path that leads into the home |
| `agent_room/schema.sql` | Schema 5: the table `test_runs`, and columns for a room's commands and an agent's worktree. An M3 database is refused, not converted |
| `agent_room/server.py` | The room tool `request_verification(ref?)` |
| `agent_room/adapters/__init__.py`, `process.py` | A CLI works in its agent's worktree, and its process checks that it is there before the CLI runs |
| `tests/m4_verify.py`, `tests/m4_child.py`, `tests/m4_mutations.py` | 62 tests named after their criterion, a hub to be killed, 99 mutation cases |

## What differs from the approved plan

Four review rounds changed how it works. M4_PLAN.md section 3 describes what was built; the criteria are unchanged.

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

## Every edit to an accepted test

These four files, as M4_PLAN.md section 4 lists them, and no other:

| File | Edit | Why |
|---|---|---|
| `tests/remediation3_m1.py` | `SCHEMA` 4 → 5. In "a later schema": `user_version = 5` → 6 and "it has schema 5" → 6. In "this number, other tables" and "an experimental schema relabelled": `user_version=4` → 5. `test_runs` added to the list of tables | The schema has a new number and a new table |
| `tests/remediation2_m1.py` | `set_commands`, `verify` and `cancel_run` added to the calls a closed hub must refuse. `request_verification` added to the expected room tools, in the two assertions that list them | New public methods and a new tool |
| `tests/remediation_mutations.py` | Case S04: `user_version = 4` → 5 in the fragment it looks for | The same number |
| `tests/fakes/_scenario.py` | A new step, `{"sh": command}` | A simulated agent has to edit and commit |

`tests/m3_ui.py` is unedited.

## Acceptance criteria

Runtime: Linux x86-64, CPython 3.12.13, SQLite 3.53.1, git 2.43.0, as root.

| # | Proven by | Result |
|---|---|---|
| AC-1 to AC-19 | `tests.m4_verify` | 62 run, 62 passed |
| AC-20 | The thirteen M1 and M2 suites; `tests.m3_ui`; `tests.superseded`; `tests.audit_mutations` | 313 run, 303 passed, exactly the 10 superseded errors; 31 of 31; both programs exit 0 |
| AC-21 | `MUTATION_JOBS=4 … -m tests.m4_mutations` | 108 of 108 noticed in one run, each by a completed suite: 99 cases of M4's own and the nine existing ones. The 14 unmutated suites pass; every fragment matches exactly once |

Of M4's own 99 cases, 95 are noticed by a test of their own criterion. The other four are noticed by a test of another one:
A3e (AC-4, AC-9, AC-18), A3i (AC-1), A4c and A9l (AC-3). On earlier versions of the code the run was not clean at first, and
that led to stricter tests; the commit messages say which. The nine existing cases:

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
- A process that leaves its session survives the end of its run. Commands are killed at once, without a warning signal.
- Not tested: macOS, where file names that differ only in case are the same file. Git has had holes there, and one reviewer
  named it as the likeliest place for another. Also not tested: real CLIs, git other than 2.43.0, Git LFS, submodules, a
  really full disk (failed writes were simulated), a hub that does not run as root (one check drops root's privileges).
