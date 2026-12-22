# M4 implementation: worktrees and the verifier

Status: steps 1 to 4 of [M4_PLAN.md](M4_PLAN.md) are built on branch `claude/inspiring-dijkstra-kq6xbp`, 2026-12-22. Step 5,
the page, is not: `agent_room/static` and `agent_room/web.py` are untouched. AC-1 to AC-21 pass at `3ea5241`.
The product code is that of `78f3410`; what came after changes M4's own tests and the documents. **Live provider execution stays disabled:** M4 does not touch the M2 gate.

## What was built

| Unit | What it does |
|---|---|
| `agent_room/verify.py` (new) | All that runs git or a room's commands: an agent's worktree, a run, and their clean-up |
| `agent_room/hub.py` | `set_commands`, `verify`, `cancel_run`; approvals for `verify`; the endings of a run; the deny for a path that leads into the home |
| `agent_room/schema.sql` | Schema 5: the table `test_runs`, and columns for a room's commands and an agent's worktree. An M3 database is refused, not converted |
| `agent_room/server.py`, `agent_room/adapters/__init__.py` | The room tool `request_verification(ref?)`; a CLI works in its agent's worktree |
| `tests/m4_verify.py`, `tests/m4_child.py`, `tests/m4_mutations.py` | 55 tests named after their criterion, a hub to be killed, 82 mutation cases |

## What differs from the approved plan

The plan closed the shared-config hole by keeping git from writing files under that config and from fetching. Two reviews of
the finished code broke that, and more. M4_PLAN.md section 3 now describes what was built; the criteria are unchanged.

1. **The hub's git does not read the project's config at all.** An agent could still have a program run before any approval,
   with a git alias that poses as a transport (`none::x`). The hub now works on a view of the project with a config of its
   own, and writes by itself what `git worktree add` would write. A second review then reached that view from an agent's
   worktree, so its config is locked, and compared before each use.
2. **A run copies the commit instead of borrowing the project's objects** (this changes decision 1). Git does not check a
   borrowed object against its name. An agent that swapped one during the run got `passed` for a commit that fails. The price
   is a copy of the project's history for every run.
3. **Other corrections from the reviews:** a run could block every later one with a file or a very deep folder in place of
   its own; a test that waits for all its children never ended where `/bin/sh` is bash; a failed start could remove a branch
   that somebody else had just made; a named pipe in `.git` could hang the hub; an interrupt that was over before git had
   answered did not end the request; output ending in `Bearer` could swallow part of the last line's verdict.

Each has a test that fails on the code before its correction.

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
| AC-1 to AC-19 | `tests.m4_verify` | 55 run, 55 passed |
| AC-20 | The thirteen M1 and M2 suites; `tests.m3_ui`; `tests.superseded`; `tests.audit_mutations` | 313 run, 303 passed, exactly the 10 superseded errors; 31 of 31; both programs exit 0 |
| AC-21 | `MUTATION_JOBS=4 … -m tests.m4_mutations` | 91 of 91 noticed, each by a completed run; the 14 unmutated suites pass; every fragment matches exactly once |

AC-20 ran at `78f3410`. AC-21 took three runs:

1. All 91 cases at `78f3410`: 87 noticed. A9c and A9l survived, because two tests were too weak: one checked in a process that
   the mutation did not reach, the other did not check that a run passes. A5d and A11a did not finish. A5d had been noticed,
   but another test then waited without end. A11a slowed every command, not only the runs it is about.
2. All 91 again at `4626d6e`, with those tests corrected: 90 noticed, and only A11a did not finish.
3. A11a at `3ea5241`, where only that case was rewritten: noticed by the test of AC-11.

Of M4's own 82 cases, 81 are noticed by a test of their own criterion, and A9l by one of AC-3. The nine existing cases:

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
- An agent that runs programs as you, outside its sandbox, can do what you can. The view and the hub's database are kept from
  its requests and from its own git, not from such a program.
- Every run copies the project's history, within its 900 seconds: 6 seconds for 116 MB and 20,000 commits here.
- A filter or line-ending setting that only the project's config has is not applied. One in your `~/.gitconfig` is.
- A start is refused in a project that uses SHA-256, and in a partial clone that lacks the files (both tried). One that uses
  reftable should be refused too; this git cannot make one.
- A process that leaves its session survives the end of its run. Commands are killed at once, without a warning signal.
- The corrections from the second review have tests, but nobody else has reviewed them.
- Not tested: macOS, real CLIs, git other than 2.43.0, Git LFS, submodules, a full disk, a hub that does not run as root
  (one check drops root's privileges for itself).
