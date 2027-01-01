# Guide

- [Install the app](#install-the-app)
- [The four looks](#the-four-looks)
- [Add agents](#add-agents)
- [What an agent can do on its own](#what-an-agent-can-do-on-its-own)
- [Turbo in the sandbox](#turbo-in-the-sandbox)
- [A project from GitHub](#a-project-from-github)
- [An agent's work as a pull request](#an-agents-work-as-a-pull-request)
- [Until it's done](#until-its-done)
- [Your skills](#your-skills)
- [The real Claude Code and Codex](#the-real-claude-code-and-codex)
- [What a room changes for your own setup](#what-a-room-changes-for-your-own-setup)
- [Build the app yourself](#build-the-app-yourself)
- [Without the app](#without-the-app)
- [Databases](#databases)

## Install the app

The app needs a Mac with Apple silicon. It keeps its data in `~/.agent-room`. Its icon in the Dock shows how many requests wait for you, and a notification
comes when an agent needs you and the window is not in front. The real programs are [off until you turn them on](#the-real-claude-code-and-codex).

Closing the window, or quitting, stops every agent, also those of the demo. A Codex Desktop session that you attached yourself goes on: end that in Codex.
So does a container or a daemon that a room's setup or tests have started. The address of the room is a new one at each start: to let that session in
again, press New token and put the new lines into Codex's config in place of the old ones.

For projects with git it needs Apple's git. If your Mac has none yet, enter `xcode-select --install` in Terminal once, and press Install.

1. Press Download for Mac on the [front page](../README.md).
2. Open it and drag Agent Room into Applications.
3. Open Agent Room. macOS refuses, because no paid Apple account stands behind it. Press Done, then open System Settings, Privacy & Security,
   scroll down and press Open Anyway. The warning comes back once more: this time open the app, and enter your Mac password. That is
   needed once for each new version.
4. Allow the notifications when it asks. If you missed that: System Settings, Notifications, Agent Room.
   Nobody has seen one on a Mac yet, because the Macs that test the app don't even ask: try it with the demo room.

The window that opens can't start an agent yet, whatever its page says about accounts, because the real programs are off. To see it at
work with simulated ones, choose Open Demo Room in the File menu.

## The four looks

At the foot of the sidebar you choose one of four looks: Default, Developer, Vibe coder, or Clean. Developer also has your project's files, an editor
and terminals: they are yours, no agent can use them, and nobody asks before a command that you type there runs. If a file changes on disk while
you edit it, the page asks which one to keep. ⌘ S saves the file in view, ⌘ W closes it, and Shift ⌘ W closes the window. In a window narrower than 1200 pixels, Chat and Code at the top right switch between the two, and below
832 pixels there is only the chat.

## The message box

Under the box you pick who a message is for. An agent that is stopped starts by itself when you write to it. Enter sends, and an agent that is working
reads it at its next step. ⌘ Enter sends it for later: the agent reads it when it has finished its turn. Shift Enter begins a new line.
While an agent works and the box is empty, the arrow is a square: it ends that turn.

At the right is the model of the agents you picked, and how hard they think. Press it, or write `/model`, to change either. It also works in the
middle of a task, and the agent keeps the conversation: Claude Code takes another model at its next step and another effort at its next turn, and Codex takes both at its next turn. Auto leaves the level to the model.
If your account doesn't have a model, the agent stays as it was and the page says so.

## Ponytail

[Ponytail](https://github.com/DietrichGebert/ponytail) by Dietrich Gebert is built in. It is a set of rules that make an agent look for the smallest change
that does the whole job. Every agent gets them, on every account, and nothing in your own Claude Code or Codex settings changes.

The bar above the message box is about the room. Details opens it:

- **off, lite, full, ultra**: how strict it is. Agents at work hear of a new level with their next message. `/ponytail lite` does the same.
- **Cost, tokens and time** of all turns of the agents that are in the room, and how the last test run ended. The cost is what Claude Code says: with a subscription
  you don't pay it, and Codex doesn't say one.
- **Review** and **Audit** ask the agents you picked to look for what can be made simpler, in the latest changes or in the whole project. They report, and change
  nothing. `/ponytail-review` and `/ponytail-audit` do the same.
- **Board** shows all your rooms beside each other, and **Copy** copies the numbers.

## Add agents

The + beside "In this room" or in the message box adds agents, up to ten at once. They are all the same: one program, one model, one thinking level and the same
permissions. With Auto thinking on, no level is set and the model decides how hard to think. An agent that you tick as Lead can add more agents
like itself whenever its work splits up, without asking you, until twelve are running in the room.

## What an agent can do on its own

What an agent can do on its own is one of four, and you can change it in the agent's row. Between Auto and Turbo that counts at once; for the
others stop the agent first. With the real AIs on, an agent that has been started once keeps Turbo, or stays without it: add a new one instead.

- **Read only** and **Limited** ask before anything that could change something.
- **Auto** works in the project without asking, and asks before it goes online or changes something elsewhere.
- **Turbo** asks you nothing. With the real AIs on, it works in a sandbox, in its own copy of the project (below), and only on a Mac, with Claude Code
  or Codex, in a project with git. A simulated agent has no sandbox: it asks before it spends money, publishes, deletes outside the project, or uses
  a login, another machine, a connected service or an administrator's rights.

When you allow a command, it can usually do whatever you can do yourself; the request says so. "Every time" goes by the words of the command: a script
that it runs can be another one tomorrow. What you allow that way while the real AIs are off counts only for simulated agents.

## Turbo in the sandbox

An agent with Turbo and the real AIs on has one tool, which runs a command. macOS keeps that command out of your files, your logins, your keychain,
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

## A project from GitHub

In New room you can choose a folder, or paste the address of a public project on GitHub, GitLab or the like. Agent Room then gets
it, with all of its history, and puts it into `Agent-Room` in your home folder, as `github.com+owner+project`. If you press Cancel meanwhile, it comes
all the same, and no room is made. Agent Room uses no login for that, and none of your git settings: large files that are kept with Git LFS stay
small placeholders until you run `git lfs pull` in that folder. A private project you can get with [GitHub Desktop](https://desktop.github.com),
and then choose its folder.

## An agent's work as a pull request

On a Mac, in a project that is on GitHub, a line under the room's name says what each agent has changed, such as `+71 −2`. "Commit, push & PR" beside it
commits what an agent in the sandbox has not committed yet and shows you where it would go, whether everybody can read it there, and the files and commits. An agent outside the sandbox commits by itself: ask it to.
New files such as `.env` and `node_modules` stay on your Mac.
Nothing leaves your Mac until you press "Push and open pull request". Later work of the same agent goes into the same pull request while that is open.
If GitHub says that you can't push there, press "Use another account", or follow what it says about a fork.

The first time, you connect GitHub: you enter a code on github.com. GitHub's own program, [gh](https://cli.github.com), signs you in and keeps the login in
your keychain. Agent Room gets it if you don't have it. With that login gh can read and change all of your repositories. Agent Room uses it only when you press one of these buttons, and no agent
in the sandbox can reach it. An agent outside the sandbox works with your rights, so it asks you before it uses gh.

Look at the files first if what they do matters: on GitHub, a pull request can start the project's own checks. If the agent changed those checks themselves, in `.github/workflows`, you have to tick that you have read them.
It also says which files have changed on GitHub meanwhile as well: then press Resolve conflicts on the pull request's page.
Agent Room merges nothing, and it doesn't make a new repository: put a new project on GitHub with GitHub Desktop first.

## Until it's done

In the menu of the model, under Effort, you can choose that an agent goes on by itself (∞), for 30 minutes, 2 hours or 8 hours at most. `/persistent` in front of a
message does the same, for 2 hours. After each of its turns Agent Room runs the room's tests (the command that you set under Tests) on what the agent has
committed, and tells it the result. It ends when the tests pass and the agent has nothing more to commit, when it gives up or needs you, when you press
Stop or Interrupt, or when the time is up; the app then sends a notification. It needs a git project. Without a test command it goes by the agent's word,
and says so. What the agent may do stays the same: with Limited or Auto it still waits for your answers, also before each test run; with Turbo it doesn't.
Each turn uses your plan, or costs money with an API key.

## Your skills

`/name` in front of a message tells the agents to use your skill of that name. It has to be in your own Claude Code or Codex settings.
A real agent with Turbo can't use them.

## The real Claude Code and Codex

In the Mac app, press **Connect a real AI** at the bottom left. Under Accounts, choose for each program:

- **Subscription:** your browser opens Anthropic's or OpenAI's own page, and you sign in there. Agent Room does not see your password. Agents then use up the
  limits of your plan.
- **API key:** you paste it into a small window of the app. It is kept in your Mac's Keychain, and the page with the agents never gets it. Every call costs money.
  A Claude key has to be for one workspace, not for the whole organization. Agent Room asks Anthropic or OpenAI at once whether the key is good.

The first time, Agent Room installs the program from npm, about 150 MB, and checks that it is exactly the version it knows. One choice takes the other's place,
so you can change between them.

Then press **Turn On**. Agent Room stops every agent, opens again with the real programs, and approves the accounts that you have connected. In a room, add an
agent and press Start. The next time you open the app they are off again: press **Turn on the real AIs** at the bottom left. If you
connect another account while they are on and cancel, they come back on as they were. Off, on and all of the
above are in the menu Real AIs too.

**Which Mac account?** Any. But what they can do there differs:

| Your Mac account | What a real AI can do |
|---|---|
| An administrator's, as most people's is | Only **Turbo**: it works in the sandbox, on its own copy of a project with git, and cannot reach your other files |
| A standard one | Read only, Limited, Auto and Turbo. The first three can read all files of that account, so it is best one of their own ([how to set it up](notes/M5_PLAN.md#4-away-from-your-files-and-keys-a-second-mac-account)) |

With an administrator's account, choose for a new room an empty folder, a project with git, or a project's address on GitHub. An empty folder gets git by itself.

Both programs have taken a made-up API key this way on GitHub's Macs. Nobody has tried a real login or a real key from the app yet.

## What a room changes for your own setup

This counts when the real programs are on.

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
- In a room without git, and after Interrupt with Codex, also some that ran without asking you ([ARCHITECTURE](ARCHITECTURE.md#3-provider-adapters), section 3).

**Both can read your other files without asking,** also keys and passwords in them: Codex always, Claude in `workspace`. What they read
goes to OpenAI or Anthropic.

**A project can still start a program** in two ways that we know of:

- Through its `.git` folder. Do not open a project that somebody sent you together with that folder.
- Through a tool server of yours that starts with `npx` or `python -m`. Even a cloned project can put its own program in its place. For
  one with `npx`, write `npx --prefix <a folder of yours> -y <name>`. For one with `python -m`, add `PYTHONSAFEPATH=1` to its `env`
  (Python 3.11 or newer).

Make a room on one project, not on a folder that holds several. In `workspace` an agent could change the branches of each of them.

## Build the app yourself

To build it yourself, on a Mac with `uv` 0.11.21 or newer and Node 22, in a folder that iCloud does not sync, or macOS may refuse to sign it:

```bash
app/pack.sh && cd app && npm ci && npm run dmg
```

Each push to `claude/mac-app` is built and tested on GitHub's Macs. The `.dmg` lies under Actions, Mac app, Artifacts for 90 days, and you have to be logged in.

For a new version behind the Download button, publish a release on GitHub: Releases, Draft a new release, a new tag such as `v0.1.0`, Publish release.
GitHub's Macs build and test that version, and put it into the release only if all tests pass. That takes about 15 minutes, and until then the button leads
nowhere. A release that is marked as a pre-release doesn't count for the button.

## Without the app

```bash
uv run --locked python -m agent_room
```

It keeps its data in `~/.agent-room` (or `AGENT_ROOM_HOME`) and prints the address of the page, which signs one
tab in, once. Enter prints another address, for another tab or browser, and Ctrl-C stops every agent and quits. Like this, only
simulated CLIs can start, and they follow a script. To see the page at work, run the demo and do what it prints:

```bash
uv run --locked python -m tests.m3_demo
```

The real Claude Code and Codex work there too, on a Mac with Apple silicon. In an administrator's account only with Turbo, as in the app.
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

## Databases

Agent Room has not been deployed, and V1 has one schema and no migrations. The hub
creates its database in an empty directory and opens only a database with exactly that schema. A
database written by an earlier revision of this repository, M3's included, is refused with an error
that says so, and is left as it was: nothing is migrated, scrubbed or deleted. To go on, move the
old directory aside or point `AGENT_ROOM_HOME` at a new one ([ARCHITECTURE](ARCHITECTURE.md#7-persistence) §7).
