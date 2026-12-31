# agent-room
Local multi-provider coding agent collaboration hub with native CLI adapters, MCP, shared messaging and supervised execution.

- Design: [ARCHITECTURE.md](ARCHITECTURE.md)
- Independent audit of milestone M1: [AUDIT_M1.md](AUDIT_M1.md)
- What was corrected and how it was checked: [M1_REMEDIATION.md](M1_REMEDIATION.md)
- Independent re-verification of that correction: [M1_REVERIFICATION.md](M1_REVERIFICATION.md)
- The second correction: [M1_REMEDIATION_2.md](M1_REMEDIATION_2.md)
- Independent re-verification of the second correction: [M1_REVERIFICATION_2.md](M1_REVERIFICATION_2.md)
- The third correction: [M1_REMEDIATION_3.md](M1_REMEDIATION_3.md)
- M1 follow-up (F1, F2): [M1_FOLLOWUP.md](M1_FOLLOWUP.md)
- M2, the Claude Code, Codex and Antigravity adapters: [M2_PLAN.md](M2_PLAN.md), [M2_IMPLEMENTATION.md](M2_IMPLEMENTATION.md), [M2_REMEDIATION.md](M2_REMEDIATION.md), [M2_REMEDIATION_2.md](M2_REMEDIATION_2.md), [M2_REMEDIATION_3.md](M2_REMEDIATION_3.md), [M2_REMEDIATION_4.md](M2_REMEDIATION_4.md), [M2_REMEDIATION_4B.md](M2_REMEDIATION_4B.md), [M2_REMEDIATION_5.md](M2_REMEDIATION_5.md)
- M3, the web UI: [M3_PLAN.md](M3_PLAN.md), [M3_IMPLEMENTATION.md](M3_IMPLEMENTATION.md), [M3_REMEDIATION.md](M3_REMEDIATION.md)
- The redesign of the page: [REDESIGN_PLAN.md](REDESIGN_PLAN.md), [REDESIGN_REPORT.md](REDESIGN_REPORT.md), [screenshots](design/screenshots)
- M4, worktrees and the verifier: [M4_PLAN.md](M4_PLAN.md), [M4_IMPLEMENTATION.md](M4_IMPLEMENTATION.md)
- The M5 fixes, what the real programs need before a first chat: [M5_FIXES_PLAN.md](M5_FIXES_PLAN.md), [M5_FIXES_IMPLEMENTATION.md](M5_FIXES_IMPLEMENTATION.md)
- M5, `doctor`, the switch for the real programs and the checklist for the Mac: [M5_PLAN.md](M5_PLAN.md)
- Left for later, because V1 ships first: [AFTER_V1.md](AFTER_V1.md). What may come after V1: [V2_PLAN.md](V2_PLAN.md)

**Status.** Milestone M1 (hub core, MCP endpoints, fake agents) is accepted at `1b4e33c` with the F1/F2
follow-up (tag `m1-verified`). Milestone M2 adds the Claude Code, Codex and ACP (Antigravity) adapters,
tested against simulated CLIs only, and is accepted at `8bfb7bf`. Milestone M3 adds the web UI, tested the same
way. Milestone M4 gives each agent a git worktree of its own and lets the hub test a commit itself.
The M5 fixes make the hub work with the real Claude Code and Codex, which has been tried offline.
**The real programs are off unless you start Agent Room with `--live`.** Without it a
profile's `binary_path` must be one of the simulated CLIs in `tests/fakes/`, and any other is refused
before a process starts. `--live` has been tested with simulated programs only, and not on a Mac.

## Run it

```bash
uv run --locked python -m agent_room
```

It keeps its data in `~/.agent-room` (or `AGENT_ROOM_HOME`) and prints the address of the page, which signs one
tab in, once. Enter prints another address, for another tab or browser, and Ctrl-C stops every agent and quits. Like this, only
simulated CLIs can start, and they follow a script. To see the page at work, run the demo and do what it prints:

```bash
uv run --locked python -m tests.m3_demo
```

**As a Mac app,** without a terminal, on a Mac with Apple silicon. It is the same hub and page in a window of its own, on `~/.agent-room`, with
the number of waiting requests on its icon in the Dock, and a notification when an agent needs you and the window is not in front. The real programs
are off in it until you turn them on (below). Closing the window, or quitting, stops every agent, also those of the demo. A Codex Desktop session that you attached yourself
goes on: end that in Codex. So does a container or a daemon that a room's setup or tests have started. The address of the room is a new one at each
start: to let that session in again, press New token and put the new lines into Codex's config in place of the old ones.

For projects with git it needs Apple's git. If your Mac has none yet, enter `xcode-select --install` in Terminal once, and press Install.

1. Download the `.dmg`: on GitHub under Actions, Mac app, the newest run with a green tick, Artifacts. You have to be logged in to GitHub, which
   keeps it for 90 days. Changes on `main` are not built by themselves: for a new one press Run workflow there, or build it yourself (below).
2. Open it and drag Agent Room into Applications.
3. Open Agent Room. macOS refuses, because no paid Apple account stands behind it. Press Done, then open System Settings, Privacy & Security,
   scroll down and press Open Anyway. The warning comes back once more: this time open the app, and enter your Mac password. That is
   needed once for each new version.
4. Allow the notifications when it asks. If you missed that: System Settings, Notifications, Agent Room.
   Nobody has seen one on a Mac yet, because the Macs that test the app don't even ask: try it with the demo room.

At the foot of the sidebar you choose one of three looks: Default, Developer, or Vibe coder. Developer also has your project's files, an editor
and terminals: they are yours, no agent can use them, and nobody asks before a command that you type there runs. If a file changes on disk while
you edit it, the page asks which one to keep. In a window narrower than 1200 pixels, Chat and Code at the top right switch between the two, and below 832 pixels there is only the chat. Enter sends a message, and an agent that is working
reads it at its next step. ⌘ Enter sends it for later: the agent reads it when it has finished its turn. Shift Enter begins a new line.

The + beside "In this room" adds agents, up to ten at once. They are all the same: one program, one model, one thinking level and the same
permissions. With Auto thinking on, no level is set and the model decides how hard to think. An agent that you tick as Lead can add more agents
like itself whenever its work splits up, without asking you, until twelve are running in the room.

What an agent can do on its own is one of four, and you can change it in the agent's row. Between Auto and Turbo that counts at once; for the
others stop the agent first. With the real AIs on, an agent that has been started once keeps Turbo, or stays without it: add a new one instead.

- **Read only** and **Limited** ask before anything that could change something.
- **Auto** works in the project without asking, and asks before it goes online or changes something elsewhere.
- **Turbo** asks you nothing. With the real AIs on, it works in a sandbox, in its own copy of the project (below), and only on a Mac, with Claude Code
  or Codex, in a project with git. A simulated agent has no sandbox: it asks before it spends money, publishes, deletes outside the project, or uses
  a login, another machine, a connected service or an administrator's rights.

When you allow a command, it can usually do whatever you can do yourself; the request says so. "Every time" goes by the words of the command: a script
that it runs can be another one tomorrow. What you allow that way while the real AIs are off counts only for simulated agents.

**Turbo in the sandbox.** Such an agent has one tool, which runs a command. macOS keeps that command out of your files, your logins, your keychain,
the internet, Agent Room and every server that already runs on your Mac. Agent Room attacks its own sandbox each time it starts, and if one attack
gets through, Turbo stays off and the page says why. The agent's copy has the history of the commit that your project is on, and your name for its
commits. It doesn't get what you haven't committed, your other branches, or what you commit later. "Bring its work back" in the agent's row puts
what it has committed on a branch of your project, such as `room/myproject/a`. Your own files don't change until you merge that branch.

What the sandbox does not do:

- The AI's maker sees the code that the AI reads, as always.
- What the agent wrote can do harm once you run it yourself, or push it to where something runs it. Look at it first, or run it under Tests.
- To install packages a command may reach npm and PyPI, and nothing else. npm, pip, uv, pnpm and Yarn are asked there to take no version that is
  younger than three days. Old versions of them don't know how, and uv isn't asked where a `pyproject.toml` lies in the project or up to two folders
  down, because it would write that into the project. An agent that a text has tricked can tell them otherwise, and could send your code out that way:
  Agent Room sees which store a program talks to, and not what it says there.
- A command can start a server, and until it ends other devices in your network can reach that server.
- Docker, Xcode, the iPhone simulator, browsers, web search and your own skills don't work in it. On macOS 27 `swift build` doesn't either.

The room's tests run in the same sandbox, whoever asks for them. Those that you or an agent without Turbo ask for can also reach the servers on your Mac,
such as a database, but not Agent Room. If yours need more than that, you can choose for one run to have it outside.

Files that a project keeps with Git LFS are small placeholders in all folders that Agent Room makes: those of the agents, their copies and the test runs.

**A project from GitHub.** In New room you can choose a folder, or paste the address of a public project on GitHub, GitLab or the like. Agent Room then gets
it, with all of its history, and puts it into `Agent-Room` in your home folder, as `github.com+owner+project`. If you press Cancel meanwhile, it comes
all the same, and no room is made. Agent Room uses no login for that, and none of your git settings: large files that are kept with Git LFS stay
small placeholders until you run `git lfs pull` in that folder. A private project you can get with [GitHub Desktop](https://desktop.github.com),
and then choose its folder. Agent Room sends nothing to GitHub yet: you do, with GitHub Desktop or in the terminal
of the Developer look.

**Until it's done.** Beside Send you can choose that an agent goes on by itself, for 30 minutes, 2 hours or 8 hours at most. `/persistent` in front of a
message does the same, for 2 hours. After each of its turns Agent Room runs the room's tests (the command that you set under Tests) on what the agent has
committed, and tells it the result. It ends when the tests pass and the agent has nothing more to commit, when it gives up or needs you, when you press
Stop or Interrupt, or when the time is up; the app then sends a notification. It needs a git project. Without a test command it goes by the agent's word,
and says so. What the agent may do stays the same: with Limited or Auto it still waits for your answers, also before each test run; with Turbo it doesn't.
Each turn uses your plan, or costs money with an API key.

**Your skills.** `/name` in front of a message tells the agents to use your skill of that name. It has to be in your own Claude Code or Codex settings.
A real agent with Turbo can't use them.

The window that opens can't start an agent yet, whatever its page says about accounts, because the real programs are off. To see it at
work with simulated ones, choose Open Demo Room in the File menu.

**The real Claude Code and Codex in the app.** They need a standard Mac account of their own (M5_PLAN.md, section 4): in an account that administers
the Mac the app says so, and stops there. Then, in the menu Real AIs:

1. **Set Up** installs each program from npm, about 150 MB, and checks that it is exactly the version that Agent Room knows.
2. It signs you in, in your browser, on the maker's own page: with your Claude or ChatGPT plan, or for Claude **with an API key**. Claude Code then makes
   a key of its own in your Claude Console, and every call costs money. You can change between the two in Set Up. Agent Room sees no password and no key.
3. **Turn On** stops every agent and opens the app again with the real programs. They are off again the next time you open it.
4. On the page, add an account for each program under Accounts, leave its two paths empty, and approve it. Then add an agent and press Start.

No real program has been started this way yet, only stand-ins, and nobody has tried a real login from the app.

To build it yourself, on a Mac with `uv` 0.11.21 or newer and Node 22, in a folder that iCloud does not sync, or macOS may refuse to sign it:

```bash
app/pack.sh && cd app && npm ci && npm run dmg
```

**With the real Claude Code and Codex,** on a Mac with Apple silicon, in a standard account of its own (M5_PLAN.md, section 4).
First ask `doctor` what is missing. It prints the commands that install both programs and log them in, and it uses nothing of your plan:

```bash
uv run --locked python -m agent_room doctor
```

Then switch them on, for this one run:

```bash
uv run --locked python -m agent_room --live
```

On the page, add an account for each program under Accounts and approve it. Leave the CLI program and the settings directory empty: then
it is what `doctor` has checked. "Failed to start (NotTheAcceptedProgram)" means that `doctor` has something to say.

**Databases.** Agent Room has not been deployed, and V1 has one schema and no migrations. The hub
creates its database in an empty directory and opens only a database with exactly that schema. A
database written by an earlier revision of this repository, M3's included, is refused with an error
that says so, and is left as it was: nothing is migrated, scrubbed or deleted. To go on, move the
old directory aside or point `AGENT_ROOM_HOME` at a new one (ARCHITECTURE §7).

## What a room changes for your own setup

This counts with `--live`.

**If your own Claude or Codex settings already allow something, an agent does it without asking you,** in every room, also in
`read-only`. Three settings of Claude's do that in a way that is easy to miss. With `autoMemoryDirectory` it writes notes for later
chats into that folder. With `disableAllHooks` a helper that you defined with `isolation: worktree` makes a worktree in the project.
And `additionalDirectories` opens those folders for writing in `workspace`.

**What does not work in a room.** Nothing of it is deleted:

- The project's own settings do not count, neither what they allow nor what they forbid. So an agent can read a file even if the
  project forbids that.
- For Claude, the project's skills, commands and helpers do not work.
- `CLAUDE.md` and `AGENTS.md` are not loaded by themselves. The hub tells the agent to read them.
- For Claude, tool servers that you added with a plain `claude mcp add` do not work, because that adds them for one project only. Add
  them again for the account that you use in the room: `CLAUDE_CONFIG_DIR=<its settings directory> claude mcp add --scope user …`.
- Claude keeps no notes for later chats and does nothing in the background. Codex has no helpers and no ChatGPT connectors, and it
  searches only OpenAI's own copy of the web.
- `@file` in your message is only text.

Claude asks before every web address and, in `workspace`, before every commit.

**Stop and Interrupt also end the commands that the agent has started,** a test server too. So don't leave programs of your own running in an
agent's folder while it works: they can end with it, and a `tmux` that you have started there too. If one may still be running, the page says
which one, and that stays in the room. Some they can miss, and then the page says nothing. End those yourself:

- A program in the background that works outside the agent's folder, for example after `cd /tmp && server &`.
- What another program runs for the command: a Docker container, a service of the system, an app opened with `open`, or a window of a
  `tmux` that was already there.
- In a room without git, and after Interrupt with Codex, also some that ran without asking you (ARCHITECTURE, section 3).

**Both can read your other files without asking,** also keys and passwords in them: Codex always, Claude in `workspace`. What they read
goes to OpenAI or Anthropic.

**A project can still start a program** in two ways that we know of:

- Through its `.git` folder. Do not open a project that somebody sent you together with that folder.
- Through a tool server of yours that starts with `npx` or `python -m`. Even a cloned project can put its own program in its place. For
  one with `npx`, write `npx --prefix <a folder of yours> -y <name>`. For one with `python -m`, add `PYTHONSAFEPATH=1` to its `env`
  (Python 3.11 or newer).

Make a room on one project, not on a folder that holds several. In `workspace` an agent could change the branches of each of them.

## Tests

No vendor CLI, account or network access is needed, except for the last two commands, which work on Linux only. Run each from the
repository root.

```bash
uv run --locked python -m unittest discover -s tests -t .
```

```bash
uv run --locked python -m unittest -v tests.audit_m1
```

```bash
uv run --locked python -m unittest -v tests.remediation_m1
```

```bash
uv run --locked python -m unittest -v tests.reverification_m1
```

```bash
uv run --locked python -m unittest -v tests.remediation2_m1
```

```bash
uv run --locked python -m unittest -v tests.audit_m1_round2
```

```bash
uv run --locked python -m unittest -v tests.remediation3_m1
```

```bash
uv run --locked python -m unittest -v tests.remediation4_m1
```

```bash
uv run --locked python -m unittest -v tests.m2_gate
```

```bash
uv run --locked python -m unittest -v tests.m2_process
```

```bash
uv run --locked python -m unittest -v tests.m2_contract
```

```bash
uv run --locked python -m unittest -v tests.m2_e2e
```

```bash
uv run --locked --group ui python -m unittest -v tests.m3_ui
```

```bash
uv run --locked python -m unittest -v tests.m4_verify
```

```bash
uv run --locked --group ui python -m unittest -v tests.m4_ui
```

```bash
uv run --locked python -m unittest -v tests.m5_fixes
```

```bash
uv run --locked --group ui python -m unittest -v tests.m5_live
```

```bash
uv run --locked --group ui python -m unittest -v tests.mac_app
```

```bash
uv run --locked --group ui python -m unittest -v tests.developer
```

```bash
uv run --locked --group ui python -m unittest -v tests.persist
```

```bash
uv run --locked --group ui python -m unittest -v tests.projects
```

```bash
uv run --locked --group ui python -m unittest -v tests.team
```

```bash
uv run --locked python -m tests.superseded
```

```bash
uv run --locked python -m tests.audit_mutations
```

```bash
uv run --locked python -m tests.remediation_mutations
```

```bash
uv run --locked --group ui python -m tests.m3_mutations
```

```bash
uv run --locked --group ui python -m tests.m4_mutations
```

```bash
uv run --locked python -m tests.m5_mutations
```

```bash
uv run --locked python -m tests.real_programs fetch ~/real-programs
```

```bash
uv run --locked python -m tests.real_programs ~/real-programs
```

The first is the baseline suite. The second, fourth and sixth are the independent auditor's suites,
kept exactly as they were written. The third, fifth and seventh cover what the three corrections
changed beyond those. The eighth covers F1 of the functional verification (M1_FOLLOWUP.md). The
four M2 suites cover the live-connection gate, the CLI process and JSON-RPC client, each adapter
against its simulated CLI, and the hub end to end with simulated Claude and Codex (M2_IMPLEMENTATION.md).
`tests.m3_ui`, `tests.m4_ui`, `tests.m5_live`, `tests.mac_app`, `tests.developer`, `tests.persist`, `tests.projects` and `tests.team` drive the page in a headless Chromium. They and `tests.mac_app_packed` are the only suites that need the `ui` group, and
Playwright's browser once: `uv run --locked --group ui playwright install chromium`.
`tests.m4_verify` and `tests.m4_ui` need `git`, and use only repositories that they make in temporary folders.

Ten of the auditor's tests build a database of an experimental schema and expect it to be upgraded.
V1 now refuses such a database, so those ten cannot pass: `tests.reverification_m1` reports 2 errors
and `tests.audit_m1_round2` reports 8, by design. `tests.superseded` names each of the ten with the
test that replaces it, runs the three independent suites, and exits 0 only if exactly those ten do
not pass.

`tests.mac_app` tests the hub as the Mac app starts it. The app's window it tests only where the app's parts are: its first lines say how to get them.
`tests.mac_app_packed` tries the finished `.dmg`. It needs the `ui` group too, and a Mac that is nobody's, because it replaces the installed app: its
first lines have the command.

The page tests run with the Default look. `LOOK=vibe` or `LOOK=developer` before the command runs them with another one, except the test of the Default look's own sizes.

`tests.m5_fixes` has a test for each row of M5_FIXES_PLAN.md. `tests.m5_live` tests `doctor` and `--live`, with simulated programs in the
place of the real ones.

The five commands that end in `_mutations` change one fragment of the source in memory at a time and report which suite
notices. `tests.remediation_mutations` runs every case against the thirteen M1 and M2 suites, which takes
several hours; name cases to run some of them (`python -m tests.remediation_mutations G1a G1b`).
`tests.m3_mutations` runs M3's 16 cases, `tests.m4_mutations` M4's 487 and `tests.m5_mutations` 293 for the M5 fixes (`MUTATION_JOBS=4` runs
four suites at a time).

`tests.real_programs` is the only test that starts the real Claude Code and Codex. Its first command downloads both with `npm` (about
300 MB) and starts neither. The second needs `git`, `bwrap` (bubblewrap) and `socat`. It plays each row of the plan with them, with the
correction and without it, in a space that has no network and none of this computer's logins, with made-up ones and a stand-in for
their models. It refuses to run where it cannot make that space.
