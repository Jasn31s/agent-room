# M4 plan: worktrees and the verifier, against simulated CLIs

Status: approved 2026-12-22, for main at `d3d0186` (M3 accepted at `9dc81a3`). Each agent gets a git worktree of its own,
and the hub can test a commit itself. One such test is a *run*: the hub checks out one commit, runs the room's setup and
test commands on it, and records and posts the result.

**Still simulated.** The live gate (`adapter_for`) keeps refusing every vendor binary, and the suites use only repositories
that they build in temporary folders. The hub cannot tell a fixture from a real project: until M5, give no room a
repository you care about.

*Probed* means tried beforehand, on main's code or a throwaway copy of it.

## 1. The open question: where agent worktrees live

The hard deny refuses every request that names Agent Room's home (§9), and §2 puts agent worktrees inside it. So no agent
could name its own files by absolute path.

| Option | For | Against |
|---|---|---|
| **A. Beside the home:** `<home>-worktrees/<room>/<agent>` | The deny stays as it is. An accepted test already treats `<home>-other` as another path. | Two folders to look after. |
| B. Inside, with `worktrees/` exempt | One folder. | New code in the one check that must not be wrong. It compares text, and a shell can hide `..`: `<home>/worktrees/"."./agent-room.db` is refused today and would get through (probed). |
| C. Protect only the database, `profiles/` and `run/` | One folder. | Whatever is added to the home later starts out unprotected. |
| D. Inside the project | Easy to find. | Its code finds the main checkout's files: a Node test passed only thanks to that checkout's `node_modules` (probed). |

**Decision: A**, by default `~/.agent-room-worktrees/`. Runs are checked out inside the home, in `<home>/verify/`: no agent
has business there, so the deny guards them for free.

**What could go wrong with A**

- **`..` and symlinks.** From every worktree, `../../../.agent-room/agent-room.db` is the hub's database. The deny misses
  that, as it does today from any project (probed). M4 closes it for the path a file tool is given, by also judging where
  it leads. The gap stays for search patterns and shell commands: `strict` shows you what could change something, but what
  only reads may never be asked about, and in `workspace` only the vendor's sandbox stands in the way.
- **Agents are not protected from each other.** One can ask to change another's worktree. You see the path; nothing denies
  it for you.
- **The git config is shared.** Every linked worktree uses the project's `.git/config`, so one agent can name programs there
  that git runs for everybody. M4 keeps the hub's git from running them (section 3). Your own git in that project would.
- **Leftovers.** If the home is moved aside, or the hub is killed during an agent's first start, a worktree and its
  `room/…` branch stay behind. The hub never touches them: a start that needs those names is refused until you remove them.

## 2. Other decisions for your review

| # | Decision | Why |
|---|---|---|
| 1 | Every run gets a fresh checkout: a `git clone --shared` with its `origin` removed (while building, this became a full copy: section 3). §10.1 reuses one worktree, cleaned with `git clean -fd`. | Cleaning keeps ignored files: a commit that builds nothing passed on the last one's build output. And code in a linked worktree can change your branches and git config (both probed). The price: setup runs every time. |
| 2 | The hub never runs git in an agent's worktree. It asks the project's repository which commit the agent is on, and §10.1's "commit first" refusal goes. | An agent can rewrite its worktree's `.git`: a `git status` there ran the agent's own program, outside any sandbox and before you had allowed anything (probed). The price: an agent that forgot to commit learns it only from the commit that the answer and the result name. |
| 3 | A result handed to an agent costs a turn credit, like a peer's message. | Messages from the hub are free today: one human message led to turns without end, with all 10 credits left (probed). |
| 4 | A remembered allow for `verify` covers the room's commands on any commit, for the agent or for the room, never everywhere. A changed command asks again. | Tied to one commit, it would never apply again. Everywhere, it would open every project with the same commands. |
| 5 | One run at a time in the whole hub. Checkout, setup and tests share 900 s. What is left of a run is killed at once. | Runs must not disturb each other. `shortcut: fixed limit, no grace; a room setting, and SIGTERM first, when a real suite needs them.` |
| 6 | A room uses worktrees if its folder has a `.git` when the room is made. If not, its agents share the folder as in M3 and nothing can be verified. §11's opt-out goes. | Checked later, agents could make that `.git` themselves, and the hub would run git on it. |
| 7 | Schema 5. The hub refuses an M3 database, as §7 says. | New columns. |

## 3. What gets built

| Unit | Change |
|---|---|
| `agent_room/verify.py` (new) | All that runs git or a room's commands. It deletes two things only: a run's folder, and what an unfinished start made. The accepted test that bans deletes does not read this file, so a new one does (AC-3). |
| `agent_room/session.py` (new) | Kills every process of a command's session. The hub calls it, and the watcher of a killed hub runs it. |
| `schema.sql` | The columns §7 already lists for `rooms`, `agents` and `test_runs`. Also `rooms.repository` (decision 6), and in `test_runs`: `state` (`waiting`, `queued`, `running`, then an ending from section 5), `reason`, `setup_command`, `message_id`, `CHECK ((state = 'passed') = (exit_code IS 0))`, and a unique index that allows an agent one unfinished run. |
| `hub.py` | `set_commands(room_id, test_command, setup_command="")`, `verify(room_id, ref=None, agent_id=None)`, where no agent means the human, and `cancel_run(run_id)`. The worktree at start, the deny for resolved paths, the credit. `decide` and `add_rule` refuse an allow for `verify` everywhere. |
| `server.py` | The room tool `request_verification(ref?)`. It returns the run's id and commit, and its description says that only committed work is tested. |
| `adapters/__init__.py` | One line: a CLI works in its agent's worktree. The adapter is built before the worktree is, so it gets the path to come. |

**Git, when the hub runs it,** gets `-c core.hooksPath=/dev/null -c core.fsmonitor=false`, and of the hub's environment only
`PATH` and `HOME`. Without that, a hook in the project ran with everything in it (probed). It is not enough: from its
worktree an agent can write to the project's config. A filter set there ran at the next `git worktree add`, and a remote's
program ran when a mere request named an unknown SHA (both probed).

*Changed while building.* The approved text closed those two routes one by one, and reviews of the finished code then found
more, there and elsewhere (`M4_IMPLEMENTATION.md` lists them). So the hub's git does not read the project's config at all,
and only reads through what agents can write to:
- It works on a view, `<home>/git/<project>/`: a repository of the hub's own with its own config, whose `objects`, `refs`
  and `packed-refs` are links to the project's.
- `git worktree add` reads the project's config, so the hub makes what it would make. `git read-tree -u` on the view writes
  the files, in `<home>/new/`. The branch and the entry in `.git/worktrees/` are made, and the worktree is moved to its
  place, through open folders: an agent can swap any folder there for a link while the hub works.
- A run gets a copy of the commit and its history, where the approved text had a clone that borrowed the project's objects.
  An agent could swap a borrowed object during the run, and a failing commit then read `passed` (probed). Tags are left out.
- The hub looks up what a name means by itself. For git, a tag called `main` comes before the branch.
- The price is as before: a filter or line-ending setting that only the project's config has is not applied. One in yours is.

**A worktree** is made at the agent's first start, from the commit the project has checked out, and kept. It is made inside
the launch's starter task, so whatever ends the launch ends that too. An existing folder or branch refuses the start before
anything is made. Path and branch are stored once git is done. A start that ends earlier removes only what it made: the
folder, and the branch if it is still at its first commit. (Git leaves the branch behind, which would block every later
start. Probed.)

**A run**

1. **Request.** An agent's call is judged like any room tool's (§9), and again once git has answered. Without a ref, or with
   `HEAD`, it means the commit its worktree is on, which the project's `.git/worktrees/` tells. Any other ref of an
   agent's that starts with `HEAD` or `@` is refused: the project would read it as its own. The human must name a ref.
   Nobody's ref may start with `-`, even if a branch has that name.
2. **Approval.** An agent's run is a broker request: tool `verify`, input `commit`, `setup_command`, `test_command`. The
   human's own call needs none.
3. **Its turn.** The approval is judged again, as it may have waited long. `_stale()` misses a revoked allow and an interrupt
   that is over (AC-15). Once a run has begun, it no longer depends on its agent.
4. **Commands.** `/bin/sh -c`, setup and then the tests, in a new folder for each run, with a name that nobody can guess, in
   `<home>/verify/`. All of that is deleted before and after every run and at hub start. Each command has a session of its own
   and no stdin. It sees `PATH`, `LANG`, and as `HOME` and `TMPDIR` two empty folders of the run's. When it is over, every process
   of its session is killed, also one in a process group of its own, such as `timeout` makes. So nothing that setup leaves
   running is there when the tests begin.
5. **Result.** Kill, then delete, then one transaction that stores the ending and posts one `test` message. Its first and
   last line are the hub's verdict. Between them: the last 4,000 characters of output, each line marked `| `, redacted before
   the cut, and without the run's folder (an agent that quoted the home would be refused). It goes to the agent that asked,
   unless the run ended with the hub, or because that agent was stopped or interrupted: then it would only start a turn
   nobody asked for.

Two traps, both probed. On CPython 3.12, `proc.wait()` also waits for the output pipe, so a passing test that leaves a
process behind looks like a timeout: watch `returncode`. And a killed hub can kill nothing: a watcher in the session of
every git call and command reads a pipe from the hub, and kills the session when it closes.

## 4. Steps

Each step lands with its tests and starts once the gate before it is met. Every gate includes AC-20.

| Step | Deliverable | Gate |
|---|---|---|
| 1 | Schema 5, worktrees, the deny for resolved paths | AC-1 to AC-4 |
| 2 | Requests, approvals, checkouts, commands, results, the room tool | AC-5 to AC-15 |
| 3 | Cancel, shutdown, killed hub, a result that cannot be stored | AC-16 to AC-19 |
| 4 | The mutation cases; ARCHITECTURE (its "Open for M4" included) and README; `M4_IMPLEMENTATION.md` | AC-21 |
| 5 | The page (section 6) | AC-22 |

**Accepted tests that must change.** These edits only; with them the baseline held on a prototype (probed).
- `tests/remediation3_m1.py`: the schema number (4 becomes 5, and 5 becomes 6 where a later schema is meant), and
  `test_runs` in the list of tables.
- `tests/remediation2_m1.py`: the three methods in the closed-hub list, and the new tool in the two lists of room tools.
- `tests/remediation_mutations.py`: the schema number in case S04.
- `tests/fakes/_scenario.py`: one new step, `{"sh": command}`, with which a simulated agent edits and commits.

## 5. Acceptance criteria

Fixed now. AC-1 to AC-19 are tests in `tests/m4_verify.py`, named after their criterion. They need no browser, network or
vendor binary. Runtime: CPython 3.12 with SQLite 3.53.1, and the git version stated in the report.

| # | Criterion |
|---|---|
| AC-1 | **Own worktree.** Two simulated agents start in a room on a git project. Each CLI finds itself in `<home>-worktrees/<room>/<agent>`, on a new branch `room/<room>/<agent>`, at the project's commit. Each commits its own version of one file and does not see the other's. The project's checkout, branch and `git status` are as before. `<home>-worktrees` is 0700. Stop and Start reuse the worktree. |
| AC-2 | **The deny.** An agent's request about its own file, by absolute path, reaches the human, from a file tool and from a command. One that names the home is denied, in every spelling the M1 suites use. So is a path given to a file tool that leads from the worktree into the home or a provider's folder, through `..` or a symlink, whatever is remembered. |
| AC-3 | **Nothing is overwritten.** With the branch or the folder already there, or the recorded worktree gone, the start fails and says which, and what is there stays as it was. In a room made on a plain folder, a `.git` that appears later changes nothing. `verify.py` can delete nothing but `<home>/verify/` and what an unfinished start made: a test finds every deletion in its source, and checks what each one is given. |
| AC-4 | **Interrupted start.** A slow smudge filter in the user's `~/.gitconfig` holds the making of the worktree open. Stop ends the start within 10 s and leaves no folder, branch, worktree entry or git process, and the next start works. After a SIGKILL of the hub instead, once the human has confirmed the exit, the next start is refused as in AC-3. |
| AC-5 | **Nothing else runs or changes.** The project has a `post-checkout` hook and an `fsmonitor` program. From its worktree, an agent has set in the shared config `core.attributesFile` with a filter, and a remote with a program from which git would fetch missing objects. It has pointed its worktree's `.git` at a repository of its own, with another filter. The hub's environment holds a secret and a stray `GIT_DIR`. The next agent's first start, a request, a request for an unknown SHA and a run then use the right repository and run none of those programs. The user's own filter, from `~/.gitconfig`, does run, and does not see the secret. The tested commands see only section 3's variables and what `sh` adds (`PWD`), and their `git branch`, `git config` and `git push origin` change nothing in the project. |
| AC-6 | **End to end.** A simulated Claude commits in its worktree and calls `request_verification` over MCP, which answers with the run's id and commit before anyone decides. The request shows the full SHA and both commands, and neither command runs until the human allows it. Then that commit is tested, although the branch has moved on. Row and message agree, and the agent gets the message as its next turn. |
| AC-7 | **Refusals.** Each gives its reason, stores no run and starts nothing: no test command; no repository; a ref that names no commit or starts with `-`; an agent's `HEAD~1` or `@`; no ref from the human; an attached session; an agent with an unfinished run, also when it asks twice at once; a remembered deny of the tool. A CLI's own request for `verify` is denied as unclassified. `set_commands` refuses a command that reads like a credential. |
| AC-8 | **What is remembered.** An allow remembered for the room covers the next commit, asked for as `HEAD`. A changed setup or test command asks again. An allow everywhere is refused, by a decision and as a rule, and the request goes on waiting. |
| AC-9 | **Honest results.** What one run leaves does not affect the next: a file that the tests need, ignored in the checkout or beside it; a read-only folder; a symlink in place of `verify/`, which is removed and not followed; a process that outlives its run and goes on writing where its files were, because every run has a new folder with a name that nobody can guess. (A process that goes looking for the next run on purpose stays a known risk until M5 adds a sandbox.) Runs of two rooms never overlap. A failing test that prints blank lines and a passing verdict of its own reads `failed` in the message's first and last line. After 50 MB of output the hub has grown by less than 20 MB and stored at most 4,000 characters of it, with no part of a key that lay across the cut and no mention of the run's folder. |
| AC-10 | **No endless loop.** With a remembered allow, an agent that answers every result with a new request gets at most `auto_turn_budget` more turns from one human message. |

**How a run ends.** Whatever ends it: one ending that nothing changes later; one `test` message, handed to the agent that
asked exactly when section 3 says so; its checkout gone; no live process of its sessions (a zombie is not live); nothing
run again by itself. Only `passed` and `failed` have an exit status.

| # | What happens | What must follow |
|---|---|---|
| AC-11 | The tests exit 0, and a process they left behind still holds their output | `passed`, within 5 s |
| AC-12 | **It fails.** Setup or the tests exit with a status other than 0, or die of a signal | `failed`, saying which of the two, with its exit status; death by signal n counts as 128 + n. After a failed setup the tests do not run; after a good one, nothing it started still runs. |
| AC-13 | **It times out.** Checkout, setup and tests together pass the limit, which the test lowers; also when the checkout itself hangs | `timed out` |
| AC-14 | **It cannot be run.** The project folder is gone when its turn comes | `error`, with the error's type |
| AC-15 | **It is not allowed.** The human says no. Or, before it begins, its agent is stopped or interrupted, a deny rule for `verify` is added, or the rule that let it through is revoked | `denied`, with the reason, and no command starts. An interrupt gives the agent no new turn, with Codex as with Claude. Once a run has begun, stopping or interrupting its agent does not end it. |
| AC-16 | **It is cancelled** by the human while waiting, queued or running | `cancelled`, and no permission request stays pending |
| AC-17 | **The hub shuts down** with one run waiting, one queued and one running; also right after a cancel | Closed within 10 s. All three are on record as `interrupted` before the database closes, or as `cancelled` if that came first. |
| AC-18 | **The hub is killed** (SIGKILL) with the same three | The running one's processes are dead within 5 s, also if it was still checking out. The next hub records all three as `interrupted`, starts nothing, and gives no agent a turn for it. |
| AC-19 | **A pass cannot be stored** | No message calls it a pass. It becomes `interrupted` at the next request, cancel or hub start. |

| # | Two checks around them |
|---|---|
| AC-20 | **The baseline holds.** The thirteen M1 and M2 suites give 313 run, 303 passed and exactly the 10 superseded errors, with only section 4's edits. `tests.m3_ui` passes unedited. `tests.superseded` and `tests.audit_mutations` exit 0. |
| AC-21 | **Mutations.** At least one case for each of AC-1 to AC-19 undoes the code behind it; AC-5, AC-7, AC-9 and AC-15 get one per protection they name. A completed run of `tests.m4_verify` notices each; a timeout does not count. The thirteen suites still notice the nine existing cases on approvals and credits (H01a, H02a, H02c, H03a, XCMD, R08a, R08b, V01e, W03). The unmutated control passes, and every fragment matches exactly once. |

## 6. Last and separate: what M4 needs from the page

Not started until the redesign (branch `claude/serene-ramanujan-f97d00`) is on main, and the hub part is accepted without it.
(Both are accepted, and you had the redesign, `ce7349a`, merged into this branch. What was built: M4_IMPLEMENTATION.md, "Step 5".)
Steps 1 to 4 share no file with that branch but README. Its page and today's both show an agent's `verify` request with every
field, and the result as a message (probed). Neither can set a room's commands, so until this step only tests use runs.

**`web.py`:** an action for each of the three new methods; `verify` never takes `agent_id`. In the state: each room's two
commands and last 20 runs, and each agent's branch.

**The page:**
1. The two commands, when a room is made and changeable later.
2. Verify, for an agent's branch or a commit you type. It shows the commands first, because the click is the approval. The
   branch is sent as `refs/heads/…`, or a tag of the same name would win (probed). The commands that it shows are sent as well:
   if they have changed since, nothing runs, and the page shows the new ones (added after Codex's look at `27cf93d`).
3. Cancel, on a run that has not ended.
4. A result as a verdict in words, taken from the run and not from the text (`message_id` links them), with the output
   folded away.
5. On a `verify` request: that it runs the agent's code as you, outside any sandbox, and that remembering it covers any
   commit an agent names. "Everywhere" is offered for a denial only.
6. Each agent's branch, or that it shares the project folder.

| # | Criterion |
|---|---|
| AC-22 | Playwright, from the page alone: items 1 to 6, with every ending of section 5 in words. Output with markup or hidden characters shows as inert text. A `verify` action that names an agent is refused, and so is one for commands that the room no longer has. |

## 7. Not in M4, and risks

**Not in M4:** merging, moving or deleting worktrees and branches; submodules and Git LFS; parallel runs; a sandbox for runs;
`doctor`, the cap of six agents and everything live (M5).

- **A run is not sandboxed.** It executes an agent's code as you, network included. A remembered allow opens that to any
  commit an agent names.
- **A pass is only exit status 0 on that commit.** An agent can weaken the tests, or what the command calls; a reviewer has
  to catch that. What an earlier run left elsewhere on the disk can also turn a later verdict.
- **A `.git` that agents made** in a shared folder is trusted by the next room made on it. Read its config first.
- **A process that leaves its session** (a daemon) survives the kill. It no longer finds the next run's files where its own were,
  but it can go looking for them, until M5 adds a sandbox (AC-9).
- **Real projects may need more** than an empty `HOME`, and macOS is untested. Both are for M5.
