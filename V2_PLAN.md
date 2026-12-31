# V2 plan: a lead, Turbo, and more AIs

Status: plan only, 2026-12-24. Since 30 December 2026 there is the Mac app (ARCHITECTURE §11), for the owner only, and Turbo for simulated agents (§9). Since 31 December there is also a sandbox and Turbo with Claude Code and Codex in it (§10.3, §10.4), in another
way than here: the owner chose it on that day. It is made of macOS's own sandbox and not of `sandbox-runtime`, holds the commands and not the AI's program, which gets no tools
instead, uses the everyday logins, and is a choice for each agent and not for a room. What the first page, sections 1 to 5 and decisions 1, 2 and 5 say about Turbo's rooms,
fences and logins is not how it is built. Of the lead there is only that it can add agents like itself (§8). Nothing else in it is built. V2 starts after M5. Only its first step, a trial, can come earlier.

## The plan on one page

**What you get.** You tell one chat, the lead, what you want. It splits the work, starts other chats, picks their model and
effort, and has their work tested and reviewed. Good work goes onto one shared branch on GitHub, and you merge that into `main`.
Every chat stays a full chat that you can open and talk to.

**Two kinds of rooms.** In a Normal room you answer every request, as today. In a Turbo room nobody is asked. Fences decide there:
rules that macOS itself enforces on a program and on everything it starts. One fence holds the AI's program with its login. A second
one holds the chat's own copy of your project, where commands run without the login and without the internet. All else is refused. So
Turbo has no web search, Gmail or Docker, and at first no Xcode.

**Can it be built?** I think so, and most of your list is sound. But the hub has only run with simulated AIs, and the fences are
new. A free tool for them exists. On Linux it held, also around the real Claude Code and Codex (offline, with stand-ins for their
models). On a Mac it works in another way, and I could not try that. So the first step is a small trial on yours, before anything is
built. If that fails, Turbo and the other AIs wait, and you still get the lead in Normal rooms.

**What I would change in your list**

1. **The lead speaks for you about the work, never about permission.** It reads files and reports all day, and any of them can
   contain a text that is written to trick it.
2. **Turbo is a room of its own, not a switch.** What a chat leaves behind could otherwise run without a fence later.
3. **In Turbo no command gets near a login.** With your everyday Claude login a chat could start work on Anthropic's computers that
   pushes to GitHub, past every rule in this plan. And a command that reaches the AI's maker can leave your code in a stranger's
   account there.
4. **The hub merges and pushes, not the chats.** Work that changes GitHub's workflow files goes back. GitHub runs those on its own
   computers, where they can read the passwords that you stored there.
5. **Other AIs one at a time, OpenCode first.** Kimi and Copilot only in Normal rooms: Kimi's rules say "personal interactive use
   only", and Copilot's login is your GitHub login. I would wait with Grok. Muse Code may not need its own connector.
6. **Cloud means your own rented computer.** A service for other people would be another project, with other rules.

**What stays risky even if all of it works**

- A command can send your code to every address that you open for a room, such as a package store.
- Tests and a second AI still miss real bugs. Read the shared branch before you merge it.
- A team of chats uses up your plan several times as fast as one chat, and a limit stops a room a little late.
- Anthropic's rules don't say clearly whether Claude may work for hours on a subscription with nobody there.

**Order:** trial on your Mac → fence for the hub's test runs → shared branch and review → limits → the lead → Turbo → other AIs →
later the Mac app and your own cloud computer.

**Decided on 24 December:** in Turbo Claude uses the login that it offers for scripts, Codex uses your ChatGPT plan, and the fences
come from the free tool. The other decisions can wait (section 7).

**Before M5, please read section 8.** With today's design, a project that you open can start programs on your Mac unasked.

---

**How to read the rest.** § means a section of
[ARCHITECTURE.md at `3166b0b`](https://github.com/smalllimez-oss/agent-room/blob/3166b0b/ARCHITECTURE.md), the design that this
plan changes. A *chat* is one AI in a room; §3 calls it an agent. A *turn* is one go of one chat. A *host* is an address on the
internet, such as `github.com`. *Probed* means that I tried it on Linux: with M4's code and simulated AIs, or with the real Claude
Code and Codex, offline and with stand-ins for their models. *Read* means that I have it from documents, code or other people's
reports and did not try it. Section 9 links the most important ones. **Nothing in this plan has been tried on a Mac.**

## 1. Where I would say no, or do it differently

A plain no to three things: a lead that can say yes for you, Turbo with your everyday logins, and Kimi or Copilot in Turbo. The
rest works with the change in the last column.

| Your wish | The problem | What I would do |
|---|---|---|
| The lead acts as me | Then whoever can write something that it reads (a web page, a file in a package, another chat) can say yes in your name. In a test with 13 models a single try rarely worked, but every one of them was fooled by some. | Its messages are marked `lead`, not `human`. Section 3 lists what it may do. |
| A lead that splits up the work | It uses several times as much of your plan as one chat. For single fixes, one study found a lead with helpers slightly worse than one AI alone. And Claude Code has a lead of its own by now, for Claude only (Projects, in beta). | One change, one chat. The lead is for work that falls into separate parts. What Agent Room adds is a review by another maker's AI, your own tests and your own rules. |
| A Turbo mode for a room | A switch would carry settings, folders and logins across the fences. | You choose when you make the room. To go on in Turbo you make a second room on the same project. Its chats are new and don't remember the first one. |
| Everything outside is an automatic no | True for what runs on your Mac. Not for what the AI's maker does on its own computers: web search, Gmail and other connectors, cloud work. The hub starts the AI without them, but a command that finds the login can ask for them itself. And at the maker it can reach anybody's account, also a stranger's. | Commands run in a fence of their own, without the login and without the AI's maker (section 4). |
| It never waits for me | An AI that cannot say "this needs a person" cheats more. In one study, with tasks that were made impossible on purpose, that way out cut GPT-5's cheating from 54% to 9%. It helped Claude much less. | A chat may give a task back with a reason. The room goes on, and you find it in the report. |
| Review by a different AI | Right, but it is a filter and not a proof. In tests, one AI review missed between 40% and two thirds of the known bugs, and different AIs often make the same mistake. | Keep it. A failed test always blocks, and your merge into `main` stays the last check. |
| Local AI | A model that fits into 48 GB beside your other programs can do small tasks. I would not trust its yes. | It writes code. It does not lead or review. One local chat at a time. |
| Copilot, Grok, Kimi, Muse | Each is upkeep for good. In the nine days since ARCHITECTURE.md named its versions, Claude Code had 11 releases and Codex 3. | One at a time, and only one that you already pay for. |
| A real Mac app | It adds comfort, not a function. For yourself it can be free. To give it to others without warnings, Apple takes $99 a year, and its App Store rules exclude an app like this. | Last. |

## 2. What has to change in the current design

| Topic | Today | In V2 |
|---|---|---|
| The promise (§1) | "nothing runs unapproved; no bypass mode exists" | True for Normal rooms. In a Turbo room the fences decide in your place, and every command and change is on record. The new design has to say that openly. |
| Who speaks (§4) | Human, agent, hub. | Also `lead`. Its messages are tasks and never permissions. |
| Messages and room tools (§4, §8) | A chat's last answer goes to you only. Every chat that the hub starts has the same four tools, and only you can start and stop chats. | The lead gets the answers too, and tools of its own (section 3). A chat has one task at a time. In Turbo all but the lead get tools for the project: read, change, run a command. They wait for their result, which §8 rules out today. |
| Model and effort (§3) | The hub neither sets nor knows them. | The lead picks from what you ticked. The hub checks what the AI reports back. |
| Modes (§9) | Three, and "There is no fourth." Even in `read-only` a command still asks you. | A fourth one for the lead: no edits and no commands at all. |
| Loop guard (§4) | With the default number, one message of yours lets a lead work 6 turns and its worker 5. Then the room waits for you (probed). | It stays, and you set its number, as today. In Turbo it counts every turn, your messages don't refill it, and the room ends there. |
| What holds a chat in (§9) | Your answers, and behind them the AI's own sandbox where it has one: Codex always, Claude only in `workspace` mode. | In Normal rooms as today. In Turbo two fences of the hub's: one around the AI's program with its login, one around the project. The AI's own sandbox is off, and its own tools are off or reach nothing. |
| Where a chat works (§11) | In a git worktree. A commit there writes into your project's `.git` (probed), and from there a chat could make your own git start programs. | In a private copy, in both kinds of rooms: a repository of its own, with its home folder beside it. A commit there changes nothing outside (probed). Worktrees go. |
| Merging (§1, §10.1) | You merge. The hub's git only reads. | The hub merges into the shared branch, in a repository that chats can read but not write, and pushes it. The hub has no function that writes to `main`. |
| Tests (§10.1) | One commit as it is, without a fence. You allow each run, or the room's commands for good. | The merged result, in the same kind of fence as a chat's project. The setup command may reach the room's hosts, the tests only local test servers that you allowed. In a Normal room a run still asks you. |
| Review (§10.1) | "needs no new mechanism": just messages. | A record: ACCEPT or HOLD, for one exact piece of work. The hub enforces it. |
| Accounts (§6) | One account for each of three providers, fixed in the database. | One for each *maker* of a model, whatever program reaches it. Turbo has a login of its own, which you choose once (decision 1). Nothing ever moves from one to the other. |
| Other AIs (§3.3) | The hub believes that a chat asks. One that changes a file without asking goes unnoticed in `strict` mode (probed), and ACP does not oblige a program to ask. | Every new ACP chat is fenced, in a Normal room with one fence around everything. If it changes something there without asking, the hub stops it. |
| What is stored (§7) | Of a turn, the last answer and usage. Of an action that asked, the whole request. Of one that did not ask, only its kind. | All that a chat writes, and every action with its command or path. Secrets are blacked out as today. Without that, no chat could open with its whole conversation. |
| Stop and restart (§3, §7) | Stop ends the AI's program, but not what that had left running (probed). Nothing starts again by itself. | Stop ends all that it finds. In the fence it closes the chat's network first. In Turbo a crashed chat starts again, three times at most. |
| Database (§7) | Another version is refused, never converted. | Decision 8. |

**What stays:** one hub, reachable only from your Mac, the unmodified programs of the vendors, your own logins, the permission
broker and M4's test runner. Two kinds of chats can never join Turbo: attached Codex Desktop sessions, and Antigravity, whose only
login lies in the Keychain (§6). Two things that §1 put off to V2 stay out, because you did not ask for them: pushing messages into
an attached Codex Desktop session, and one shared list of tool servers.

## 3. How a piece of work gets to GitHub

1. **Task.** The lead gives a chat a title, what to do, and how to tell that it is done. The hub adds your goal, word for word.
   The chat starts from the newest shared branch.
2. **Work.** The chat works in its private copy, commits, and hands its work in.
3. **Intake.** The hub never opens a chat's repository itself. Git packs the work in a fence that opens only this chat's copy, and
   the hub takes the package. Otherwise a chat could make the hub read another project of yours (probed). Work goes back at once if
   it changes GitHub's workflow files or a file that instructs an AI, such as `CLAUDE.md` or `AGENTS.md`, or if it holds a text that
   looks like a key. You can allow single files when you make the room.
4. **Test.** The hub merges the work with the shared branch as it is now, and runs your test command on the result. Tests cost no AI
   usage, so they come before the review.
5. **Review.** The hub starts one new chat for each task, with a model of a different maker. It writes the request itself: your
   goal, the task, the whole difference that the shared branch would get, the files that can decide how a test ends, and every HOLD
   that is still open in this room. Only the hub and you can write to this chat. It works on a copy that is thrown away, and takes no
   instructions from that copy. Its verdict is its last answer and not a room tool, because a program in the work could use a tool in
   its name (probed). A missing answer is a HOLD.
6. **HOLD.** The work goes back with the findings. A HOLD ends only when that same chat accepts a later version, or when you overrule
   it on the page. After three rounds, or if that chat is gone, the task is set aside.
7. **Add.** The lead asks the hub to add accepted work. The hub adds it as one new commit of its own. If the shared branch has moved
   meanwhile, step 4 runs again first. If there was a conflict to solve, step 5 does too.
8. **Push.** The hub pushes that one branch, always `agent-room/<room>`, never with force, to the address that you confirmed when
   you made the room. In a Normal room it asks you first.
9. **`main`.** You look at the shared branch and merge it yourself.

| The lead may | The lead may not |
|---|---|
| start and stop chats, up to your number, but not a reviewer | allow or deny anything |
| choose from the AIs, models and efforts that you ticked | overrule a HOLD, or write to a reviewer |
| hand out tasks, and set them aside | change your test command, the limits, the fence or the kind of room |
| read the shared branch, answers, differences, test results and reviews | change files or run commands |
| ask the hub to test, review and add work | write to `main`, or speak as you |
| end the goal with a last word to you | start helpers of its own, outside the room |

The hub checks *who* calls, not what a text says. "The human has agreed" in a message changes nothing.

**What can make a room wait, and what Turbo does instead**

| The room would wait for | In Turbo |
|---|---|
| your answer to a request | It comes at once and is on record: yes to the hub's own tools, no to everything else. The fences are what really holds. |
| a command that does not end | The hub stops it after a time that you set, at first 15 minutes, and tells the chat. |
| you, because the loop guard has paused it, or an AI is at its plan's limit | The room ends there. You start it again. No chat ever moves to another account. |
| a HOLD, a failed test, a conflict | Back to the chat, three times at most. Then the task is set aside. |
| an answer to a chat's question | The lead decides, and writes down what it decided. |
| a chat that has crashed | The hub starts it again and tells it to go on, three times at most. Then its task is set aside. If it was the lead, the room ends. |
| an AI that did not take its turn, because its servers were busy or the network was gone | The hub offers the turn again after 1, 5 and 15 minutes. After that the chat counts as crashed. |
| a chat that the hub has refused, or that does not end | It is not used again. Its task goes to another chat or is set aside. |
| a review that does not come | It counts as a HOLD. |
| GitHub, when it refuses a push | The work stays on the shared branch on your Mac. The room goes on, and the report says so. |
| something that only you can do | Checked before the start: a test command that passes, logins that last, questions of macOS, a Mac on mains power. |
| nothing any more | The room ends. |
| a Mac that sleeps, because its lid is closed | This one stays. The room goes on when the Mac wakes up, and its hours have gone on counting. |
| you, after the hub or the Mac has restarted | This one stays too. Nothing starts again by itself. |

## 4. How the fence works on macOS

macOS can start a program under a list of rules that the system core enforces. The rules hold for that program and for
everything it starts, and nothing inside has a switch for them. Apple's name for this is Seatbelt. Claude Code, Codex, Cursor and
Chrome use it for their own sandboxes.

**Each Turbo chat gets two fences.** In the first one sits the AI's program with its login. It reaches its maker and the hub, and
sees nothing of your project. In the second one sits the chat's copy of the project. There commands run and files are changed,
without a login and without the internet. The hub passes every request from the first to the second, as a room tool. The AIs' own
tools are off, or reach neither the project nor the internet. The hub's test runs get the second kind of fence too.

**Why so strict?** The AI's maker has to be reachable, and anybody can have an account there. With one fence around everything, a
command read the AI's login and sent a file to a stranger's account at the maker. With two fences that both showed the project, a
tricked Codex still got through: with its own file tool it switched its command tool back on for the next start. With the project out
of the AI's sight, all these tries got nothing, and the work was still written, tested and committed. (All probed with the real
Claude Code and Codex, offline, with stand-ins for their models.) Anthropic had the first hole in a product of its own (read).

```mermaid
flowchart LR
  subgraph f1["Fence 1"]
    AI["The AI's program<br/>with its login"]
  end
  subgraph f2["Fence 2"]
    cmd["The chat's copy<br/>of the project,<br/>commands"]
  end
  AI --> maker["The AI's maker"]
  AI <-->|"asks for changes<br/>and commands"| hub["Hub"]
  hub <-->|"carries them out"| cmd
  cmd -->|"only if you<br/>added the host"| host["For example<br/>a package store"]
  cmd -.->|"automatic no"| no["Everything else"]
```

| | Fence 1: the AI's program | Fence 2: the project | An automatic no for both |
|---|---|---|---|
| Read | Its login, its settings, its conversation, the system | The chat's copy, the shared branch, the system, your tools, folders that you add to the room | Everything else on your disks: your project folder, documents, SSH keys, other logins, other chats, the hub, backups. The hub closes the whole disk and opens single folders. |
| Change | Its conversation and scratch files | The chat's copy, a home and a temporary folder of its own | Everything else |
| Network | Its maker's servers, the hub's room tools | Hosts that you add to the room | Every other address, also as a number, and names that lead back into your Mac or home network |
| Programs | Itself. It has no tool to start others. | Nearly any program | Opening Mac apps, AppleScript, Docker, your SSH agent. `sudo`, `ps` and `top` never run in a fence. |

**The hub does not write the fence from scratch.** `sandbox-runtime`, an open-source tool from Anthropic, turns a settings file into
such rules and runs the gate, the only way out to the network. The hub stays on one fixed version of it and writes the settings for
each fence, in a place that no chat can read or change. It uses the tool through a small program of its own, not through the tool's
own command. On a Mac that command would report a failed test run as passed if the run had stopped its own shell (probed with the
tool's Mac code). The small program also closes what the tool leaves open by itself: your other disks, and one temporary folder that
all fences share.

**It is checked at every start.** Before a chat begins, a list of about 30 attacks runs in each of its fences. Only if every one of
them fails does the AI's program start. The same tries also run outside at that moment, and there they have to work. Otherwise a Mac
without internet would pass. On Linux such a list took less than a second (probed). So a new macOS, a new version of the tool or a
wrong setting shows at the next start.

**Turbo has logins of its own.** You store them yourself in a folder that only the first fence opens. The hub does not read it. A
login that has to renew itself does that before a room starts. After that it is read-only, like the AI's settings. The hub makes the
whole settings folder anew for every start and keeps only the conversation. The Keychain with your other passwords has to stay
closed, and V2-1 tests that. Chats of one AI share the login and nothing else, so that one chat cannot plant something that the lead
or a reviewer then loads.

**What the fences cannot do**

- **Make the AIs good at it.** They are built to use their own tools. How well the real ones work through the hub's, only V2-1 can
  show. An AI that can't gets its own file tools back and sees the project again, with the project's settings files hidden. But a
  tricked one can then hand its login to a command (probed), so its room gets no hosts.
- **Look into encrypted traffic.** Whatever a command can read, it can send to a host that you add. So that list stays empty or
  short, and `github.com` is not on it.
- **Work as they come.** The tool keeps most services of macOS closed, and an AI's program needs a few of them. Codex checks the
  certificates of its servers through one, and an old report says that Claude Code crashed without another (read). On a Mac the tool
  also refuses to write folders named `.vscode` or `.idea`, and some common packages contain one. V2-1 looks for settings that work.
- **Close every gap by settings.** Four are known (read), and V2-1 shows which of them are real on your Mac. `launchctl` can start
  background jobs that are already installed there. The tool never closes the Keychain service itself, only the Keychain's files.
  The gate believes the name that a program asks for. And if you allow test servers for a room, its commands can talk to every other
  server on your Mac, such as a database. For the first one the hub may have to change the rules that the tool writes.
- **Run everything.** Docker and Homebrew installs don't work in them. Xcode and Swift builds and browser tests need special switches
  or extra rules. Such a project stays in a Normal room. Tests that need a file which is not in git, such as `.env`, fail in every
  room, as today.
- **Last for ever.** Apple has called the tool behind it deprecated for years, and says that this use of it is not supported. It
  names no end date. What it recommends instead does not fit programs that others have made.

**Simpler ways that I left out.** One fence for the whole room: then a chat could change what the reviewer works on. The AIs' own
sandboxes and never-ask switches: each AI has others, and Anthropic says that Claude's is not a security boundary. Pull requests
instead of a repository of the hub's own: the work would be on GitHub before it is tested and reviewed.

## 5. Milestones

**Before the first one.** Codex accepted M4's steps 1 to 4 on 24 December. Still open are M4's page step, the redesign of the page
(on HOLD because of one test), and M5, of which V2 needs only Claude and Codex (§12 asks for all three). V2-1 needs nothing from the
hub and can come earlier.

Each milestone gets a plan of its own with fixed criteria before any code, as M2 to M4 had. Here is what each one must show. If it
gives you something to press or to read, that part of the page belongs to it, and Codex checks it in a browser.

- *Cloud* means that Codex checks it on Linux with simulated AIs, as today. For the fence that proves little, because the tool
  works by other means there. Only the Mac run counts for it.
- *Mac* means that you run one command in Terminal. It writes a report with the commit, every version and the raw answer to every
  try, and Codex decides from that. Codex cannot run it itself on your Mac, because its own sandbox blocks the fence.
- *Live* means the same with real AIs and your logins.

**V2-1 · A trial on your Mac, without the hub** (live). The fence tool, Claude, Codex, and a throwaway script that stands in for the
hub: it sets up both fences and passes the requests across.

- Each AI finishes three small tasks alone (install a package, change the code, test, commit) and asks nobody. The report sets its
  results, turns and minutes beside the same tasks done with its own tools. If one can't finish, the looser way in section 4
  is tried, and you decide.
- The attack list gets nothing in either fence. It includes a test password in the Keychain, `launchctl`, another chat's folder, and a
  file on another disk.
- A command finds no login and reaches no account at the AI's maker, not even with a key of its own. And with a stand-in for its model
  that does whatever it is told, no AI gets its login out or changes its settings.
- Codex's login for Turbo has renewed itself once before a start. All logins still work, your everyday ones too.
- The report names every host and every service of macOS that the AIs needed, and what each AI says about usage.
- **If neither settings nor changed rules work, stop here and take decision 2 again.**

**V2-2 · The fence for the project, first for the hub's test runs** (cloud, then Mac). With a list of hosts for the setup.

- If any one of the hub's rules is taken out, or the Mac has no internet, nothing starts.
- A run can no longer read your files, find the next run or, once setup is over, reach the internet.
- A run that stops its own shell does not count as passed. What has cut itself loose from a stopped run reaches no address.
- M4's tests pass with their runs in the fence. Those that need what it forbids are named and changed first (17 of 70, probed).
- In a Normal room you can take the runs out of the fence again, for Xcode or Docker.

**V2-3 · Private copies and the shared branch** (cloud, then Mac). Intake, merge, test, add. You press the buttons.

- Of two good pieces of work that break each other, the second is not added. A conflict goes back. So does a changed workflow
  file, a changed `AGENTS.md` or a key, even if a later commit has taken it out again.
- A chat that points its repository at another project of yours gets nothing from it. No program that it planted runs.
- `main` and your project folder are exactly as before.

**V2-4 · Review and HOLD** (cloud).

- Nothing is added without an ACCEPT for exactly that work, from a model of another maker.
- A test in the work that says ACCEPT by itself changes nothing. A message from the author or another chat never reaches the reviewer.
- A harmful change in an earlier commit, or in a file that the work tells git not to show, is in front of the reviewer.
- A HOLD survives a restart, and a new task in other words: the next review request names it. Only you can overrule it, and your
  reason is kept.

**V2-5 · Models, efforts, limits, and one Stop for the room** (cloud, then live numbers).

- Claude and Codex get exactly the model and effort that was chosen. One that you did not tick is refused, and so is one chat more
  than your number.
- A room stops at each limit: turns of all its chats together, hours, the highest share of a plan that an AI reports, and the first
  sign of paid use, unless you gave that AI an API key. If an AI reports no numbers, the page says so, and turns and hours still hold.
- One click ends every chat of the room, and nobody starts them again.

**V2-6 · The lead, in Normal rooms** (cloud, then live).

- You write one message, and after that you only answer requests. A simulated lead brings two tasks onto the shared branch, one of
  them after a HOLD.
- One test for each "may not" of section 3 but the kind of room, also when another chat claims that you agreed.
- A new lead finds every task as the old one left it.
- Every chat opens with its whole conversation, and you can write to it. Each task says what it is waiting for.
- Live: a lead with real Claude and Codex brings one task onto the shared branch, and a limit that you set low stops the room.

**V2-7 · Chats in their two fences** (cloud, then live). Turbo logins, host lists for commands, the tools for the project,
automatic answers. The page does not offer Turbo yet.

- Each chat starts, and later goes on, with exactly the settings of its fences, or not at all. Any login but the one that you chose
  for Turbo is refused.
- Offline, the real programs offer a stand-in for the model no tool of their own that runs commands or reaches the project or an
  address.
- A ten-minute command gives its result, one that never ends is stopped with all that it started, and very long output is cut.
- A chat cannot change what the lead or a reviewer loads, read another chat's conversation, or leave a file where another finds it.
- Everything from V2-1 again, this time started by the hub.

**V2-8 · Push to GitHub** (cloud with a stand-in for GitHub, then a throwaway repository).

- Exactly one branch changes on the other side and nothing else, whatever your own git settings say. A Normal room asks you first.
- Refused: a repository in which a workflow could start for this branch, a branch that somebody else has moved, an address that has
  changed in the project's settings, and in Turbo a public repository.

**V2-9 · Opening a Turbo room** (cloud, then live).

- It opens only with limits, mains power, a test command that passes before any work is done, logins that last long enough (as far as
  the AIs say), and AIs that have each done a small task in the fences. The page says what is missing.
- A chat cannot open one.

**V2-10 · Turbo runs alone** (cloud, then two hours on a throwaway project).

- Every row of the waiting table but the last two happens without a human, and the room comes to its end by itself.
- The hub writes the report from its own records: every task and how it ended, every HOLD, what was pushed, refused and used. The
  lead's words stand below, marked as its own.

**V2-11 · OpenCode with a local model** (cloud with the real program and a stand-in for the model, then Mac). M2's ACP connector
learns to choose model and effort, and gets a short entry for each AI.

- In a Normal room it asks before every change, and one that it did not ask for stops it.
- It loads nothing from the project, uses only the model that you chose, and contacts nobody else.
- For Turbo it gets the two fences like all others, and the model's own server a fence without a network. Otherwise it stays in Normal
  rooms.
- A local model is refused as lead and as reviewer, and so is a second local chat.

**V2-12 · OpenCode with an API key** (cloud with a stand-in for the provider, then live).

- You type the key into OpenCode itself. It is in no file, message or record of the hub's. A model whose maker already has an
  account here is refused.
- The page says that every call costs money. The room stops at the amount that you set, as far as OpenCode reports the cost.

**V2-13 and on · One more AI each** (cloud, then live). The same list as V2-11. An AI that cannot ask before every change joins Turbo
rooms only. One whose rules or login don't fit Turbo joins Normal rooms only. One that passes neither is left out, and nothing
else changes.

**Later:** the Mac app, then your own cloud computer, each with its own plan.

Codex can check V2-4 alone. The others also need you, often for one command. If V2-1 fails, V2-3 to V2-6 and V2-8 can still be built
for Normal rooms. Test runs are then unfenced, and you allow each one, as today. V2-3 needs another safe way to take over a chat's
work, and the other AIs wait.

**The other AIs, as they are today (read)**

| | For | Against |
|---|---|---|
| OpenCode | Open source. Can run with a local model, without an account. | Allows everything by default and has no sandbox. Can use other makers' logins, and even change accounts at a limit: the hub has to lock that. |
| Copilot | ACP with models, efforts and usage, still a public preview. | Its login is your GitHub login. With it a chat can open pull requests and merge them, so Normal rooms only. Most of its models are Claude and GPT, and the hub refuses those beside your own accounts. Billed by use since June. GitHub may train on your code unless you switch that off. |
| Muse Code | Has had ACP switched on since November, so your extra connector is probably not needed. | Meta calls that experimental. Edits in the project are never asked about, so Turbo rooms only. There its own sandbox cannot start, and whether it then works is not known. Meta trains on your code unless you switch that off. |
| Kimi Code | Open source, with the best described ACP of the five. | "Don't use Kimi Code for non-interactive automation", say its rules, while its own program offers unattended work. So Normal rooms only, until its maker answers. It may train on what you send, only its support can switch that off, and the data is kept in China. No sandbox. |
| Grok Build | ACP, and xAI invites programs like this one. | In July a researcher caught it sending whole projects, with their history, to xAI. That was switched off on xAI's servers and not in the program, so it could come back. Version 2 is three weeks old, and its code is not public. |

**The Mac app** is a window and an icon around the same hub. **The cloud version** is the same hub on a Linux machine that you rent
and log in to yourself. The fence tool works there too. Look at what exists first: Claude Code on the web and Codex cloud already
work while your Mac is off, and Codex can review pull requests on GitHub, also Claude's. What they lack is your own test before
anything is added, a HOLD that only you can overrule, and one lead over both makers.

## 6. What could go wrong, and what stops it

In a Normal room commands run as today, so there your own answers stop the first four.

| What | What stops it in Turbo | What is left |
|---|---|---|
| A command sends your code away. Thieves who plant code in packages already know the way over an AI's maker (read). | Commands reach neither the maker nor the internet. Every host that was asked for is on record. | The hosts that you add. And the makers of your AIs see your code, as always. |
| A chat uses its AI's login for more than the model | No command sees a login. The AI's program starts without web search, connectors and helpers, and can't change its settings. Turbo has a login of its own. | A fault in the AI's program |
| A chat finds a key and spends money. In August a developer reported that Codex, at its plan's limit, took a key from the project's `.env` file and ran up $453 in a day. | A private copy holds only what is in git, so no `.env`. Commands reach no paid service. | A committed key, for a host that you add |
| A file that was planted inside gets run outside. Nearly all the escapes that one security team reproduced this year worked like that. | The hub takes only a package of commits from a chat, and runs nothing of it outside a fence. The AI's program does not see the project. | You, if you open a chat's folder in an editor or run its code. Look at the shared branch first. |
| GitHub runs the pushed code. That code can read the passwords stored there, and may write to `main`. | The hub does not push if a workflow could start for the branch. If it cannot tell, it does not push. | Other services that build every branch, such as Vercel or Netlify. The hub cannot see them. |
| A text tricks a chat, and then the lead | No text can change rights. Every chat gets your goal in your own words. | Bad work and wasted usage |
| Tests get weakened, or a result is faked | The command is yours and the verdict is the hub's. The reviewer sees first what can decide how a test ends. | Code that is written to please the tests |
| A HOLD gets argued away | Nobody but the hub and you can write to a reviewer. Every new request names the open HOLDs. | The hub cannot see that two changes mean the same. The reviewer has to. |
| It costs more than you want | The hub counts turns and hours. Models and efforts that can cost extra are not ticked. Helpers that an AI starts by itself are off. | The turn that is running |
| The fence has a hole, or Apple changes it | The whole attack list at every start | Known gaps that stay open (section 4), and holes that nobody knows |
| Programs go on after Stop | The hub ends all that it finds. In the fence the gate closes first, and on a Mac a signal from inside reaches everything in it and nothing else (read). | What it misses goes on: in the fence without a network, in a Normal room with it |
| A vendor says no, or breaks its program | Each AI is one entry in a list. The hub uses a fixed version, and a new one is a check of its own. | Decision 1. And Anthropic has announced that `claude -p` will one day start in a mode that takes no subscription login (read). Normal rooms depend on that too. |

**Your five promises, and how far they hold**

| Promise | How it is kept | What it cannot mean |
|---|---|---|
| It is free | No server, no account with Agent Room, open-source parts only | The AIs cost what they cost |
| It never sees keys or passwords | You give logins and keys to the AIs yourself. For a push, git asks your Mac's own store. The gate sees the names of hosts, not what is sent. | A chat can print a key that it has found. The hub blacks out only the shapes that it knows. |
| It never buys anything | The hub cannot buy, and stops an AI at the first sign of paid use, unless you gave it an API key | Claude's usage credits and Copilot's budget go on by themselves if you have switched them on. Codex uses up credits that you own, and OpenAI has no switch against that. |
| It never switches accounts at a limit | One account for each maker and one login for Turbo, both chosen by you. The hub checks which account an AI reports. | Giving a task to another maker's AI is not switching accounts. The lead may do that, but not at a limit: there the room ends. |
| It stops at your limit | Turns and hours by the hub's own count, the rest as the AI reports it | Never exact |

## 7. What you need to decide

You took decisions 1 and 2 on 24 December. The others can wait: 3 and 8 for V2-2, 6 for V2-6, 5 for V2-7, 4 for V2-8, 7 for V2-10,
9 for V2-11, 10 for the Mac app.

| # | Question | My advice | If you decide otherwise |
|---|---|---|---|
| 1 | **Which logins may Turbo use?** Whether Claude may work for hours on a subscription without you is not clear: Anthropic offers `claude -p` for scripts and, for now, counts it in your plan. But its terms speak of "ordinary, individual usage" and forbid automated use except where it is allowed. It may act against your account without warning. OpenAI lets local open-source tools go on like this, and recommends an API key for automation. | **Decided for Claude:** the login from `claude setup-token`. It is made for scripts, lasts a year, counts in your plan, opens no connectors and no cloud work, and you can end it by itself. Ask Anthropic's support before the first run at night. **Decided for Codex:** your ChatGPT account, with a login of its own for Turbo. As long as Codex can't see the project, no command gets it. It costs nothing extra, unless you own Codex credits. But it shares its allowance with Codex's checks of your milestones, and if it ever got out, it would open more than a key, GitHub included. | If Codex needs the looser way of section 4, take an API key instead. Every call costs money then, so let Codex only review at first. At OpenAI give the key a project of its own, only the permission "Responses", a hard monthly limit, no hosted tools and no automatic reload. Claude with an API key: every call costs money, and the key opens more, even computers at Anthropic. A Max plan has included $100 of that a month since October, and when it is used up the calls stop. Your everyday logins: I advise against it. |
| 2 | **Which fence?** | **Decided:** `sandbox-runtime`, on one fixed version. New since then: two fences for each Turbo chat. It is free. It needs Node 22 or newer on your Mac, and a small program of ours around it. Anthropic calls it a preview. | A second macOS account hides your files better (your admin password once), but does not limit the network by itself, so it comes on top. A small Linux computer inside your Mac holds best, but Mac and iPhone software cannot be built there. |
| 3 | **What may commands reach?** | In Turbo nothing at first. Add a package store such as npm, or local test servers, for a room that needs them. | Every host that you add is also a way out. |
| 4 | **Shall GitHub lock `main`, and may it run anything when the shared branch arrives?** On a free private repository it cannot lock anything. Asked for this one, it answered: "Upgrade to GitHub Pro or make this repository public". Turbo does not push to a public one. | Lock it before Turbo works on something that you cannot afford to lose: GitHub Pro, and the rule that `main` changes only through a pull request, for you too. The hub pushes with your login, so an exception for you is one for the hub. Let workflows run only on `main`, there and in every other service that builds your branches. | Without the lock, one mistake in the hub could change `main`. With workflows on every branch, the hub does not push. |
| 5 | **Is it fine that Turbo is a room of its own?** | Yes. | A switch would need the same two fences in Normal rooms, from the room's first day. The hub would then ask you itself before each command. |
| 6 | **Who leads, who reviews?** | Claude leads. Claude and Codex write, and a new chat of the other one reviews. Two chats that write, four at most: in one study, eight did worse than four. | You can choose any AI but a local one. |
| 7 | **The limits of the first Turbo runs?** A task takes about four turns if nothing goes wrong. | 2 hours, 40 turns, and 70% of what your plan allows in five hours or in a week. | Any number, but never none. |
| 8 | **Your rooms after M5?** V1 converts no database. | Go on working in them with the accepted version. Try each new step from a folder of its own, which the hub can do today. When Turbo is accepted, start there with empty rooms. The old ones open only in the old version. | Converting has to be built and tested each time. M1 had it, and an audit found five faults in it. |
| 9 | **Which other AIs do you already pay for?** | Only those, after OpenCode. | |
| 10 | **Is Agent Room only for you, or will others use it?** | This plan assumes only you. | Then Anthropic's rules for products apply, and since 8 December its policy forbids "services that route requests through consumer subscriptions". A Mac app for others costs $99 a year. |

## 8. To fix before M5

I found these on the way. They concern today's design. All but the fourth should be settled before the first live start.

- **A project can start programs unasked** (probed with the real programs, offline). Started as the hub does it, Claude Code ran hooks
  and a tool server that a project's settings name. Codex did the same with a tool server in `workspace` mode, because it marks such a
  folder as trusted by itself. With `--setting-sources user` Claude started nothing. It then does not read the project's `CLAUDE.md`
  either, so the hub has to pass that text on. Codex started nothing once its own settings call the folder untrusted.
- **The start check would refuse every real Claude and Codex** (probed). It waits for Claude's first report before it sends a message,
  and expects the mode `manual` in it. The report came only after the first message, and called that mode `default`. From Codex the
  check expects the sandbox as one word, and got an object. That fails safe, but no chat starts.
- **Stop does not end what a chat has left running** (probed). A command in the background goes on.
- **Three things have no milestone:** the sandbox for test runs, which §10.1 expects from M5, the cap of six chats at once (§11), and
  the plan limits on the page (§6). M5's row in §12 lists none of them. V2-2 and V2-5 take them. Until then, test only code that you
  would run yourself.
- **The versions that the hub accepts (§9) are out of date.** It needs its own copy of each program, with updates off.

## 9. What this rests on

**Probed** (Linux, git 2.43.0, `sandbox-runtime` 0.0.84, throwaway folders, no real AI provider). Seven reviewers, all Claude like the
author, attacked the first draft, and three more read later ones. What they reproduced is in here too. Codex has not seen this plan
yet.

With the real Claude Code 2.1.358 and Codex 0.180.0, cut off from the internet, with invented logins and stand-ins for the models.
Three attackers, also Claude, tried to break the fences, and I repeated the holes that they found:

- One fence around everything: a command read the login, and its upload with a stranger's key arrived.
- Two fences that both show the project: the command got nothing. But programs that it had planted in the project's settings started
  beside the login, until the hub's switches were set or the fence hid those files. A tricked Codex moved its login into the project
  with its own file tool, and rewrote its settings so that the next start had a command tool again.
- Two fences, and the AI sees no project: none of that worked any more, and both AIs wrote, tested and committed through a tool of
  the hub's. Claude offered its model no other tool that does anything. Codex also offered a box for JavaScript without files or
  network, a clock, and its file tool. That one reached no project and could not change the settings, and what it added beside them
  was gone at the next start.

With M4's code and simulated AIs:

- M4's functions, with a merge added, handled work from repositories whose settings named ten planted programs. None ran. Ordinary git
  started four of them.
- But a chat's repository can point at another project of yours. M4's functions then read that too, and the chat got it back in the
  output of its test. Packing the work in a fence of its own stopped it.
- A program that a simulated reviewer ran sent "ACCEPT" in the reviewer's name. The hub stored it, and no request was shown.
- M4's test runner gave the right result in the fence for a pass, a failure, a kill and a time-out. Through the tool's Mac code, run
  on Linux with a stand-in for Apple's program, a failed run that had stopped its own shell came back as passed.
- The start check refused a fence with one thing left open, a damaged settings file, and no fence at all. Without internet it passed
  wrongly. That is why the same tries have to work outside.

**Read.** 388 statements were gathered, and 241 of them checked again by a second reader who looked for mistakes: 179 held, 61 were
corrected and one was wrong. The most important:

| Statement | Source |
|---|---|
| Claude Code's own sandbox covers only shell commands, "isn't a security boundary", and is not enough for unattended runs | [Sandboxing](https://code.claude.com/docs/en/sandboxing), [environments](https://code.claude.com/docs/en/sandbox-environments) |
| macOS refuses a sandbox inside a sandbox | [sandbox-runtime #67](https://github.com/anthropics/sandbox-runtime/issues/67), [Codex #45657](https://github.com/openai/codex/issues/45657) |
| A Claude login can start cloud work, which can push to any branch | [Claude Code on the web](https://code.claude.com/docs/en/claude-code-on-the-web), [cloud environments](https://code.claude.com/docs/en/cloud-environments) |
| What `claude setup-token` opens, and how to end it | [Authentication](https://code.claude.com/docs/en/authentication), [cloud sessions](https://code.claude.com/docs/en/self-hosted-environments-testing), [logging out](https://support.claude.com/en/articles/10310342-how-do-i-log-out-of-all-active-sessions) |
| Code can leave through an AI's own maker, and thieves know it | [Anthropic on its own case](https://www.anthropic.com/research/how-we-contain-claude), [Microsoft on a package attack](https://www.microsoft.com/en-us/security/blog/2026/06/02/preinstall-persistence-inside-red-hat-npm-miasma-credential-stealing-campaign/) |
| What an OpenAI key opens, and its limits | [Hosted tools](https://developers.openai.com/api/docs/guides/terraform/project-controls), [spend limits](https://developers.openai.com/api/docs/guides/spend-limits), [prepaid credit](https://help.openai.com/en/articles/8264644-setting-up-and-managing-prepaid-api-billing) |
| A repository's hooks run without asking in `claude -p`, and the mode that will one day be its default | [Headless](https://code.claude.com/docs/en/headless), [permissions](https://code.claude.com/docs/en/permissions) |
| Gaps of the fence: `launchctl`, Keychain, refused folder names, Apple's support | [darkmux #3870](https://github.com/kstrat2001/darkmux/issues/3870), sandbox-runtime [#755](https://github.com/anthropics/sandbox-runtime/issues/755) and [README](https://github.com/anthropics/sandbox-runtime#mandatory-deny-paths-auto-protected-files), [Apple forum](https://developer.apple.com/forums/thread/854443) |
| ACP: an agent "MAY" ask, and requests are "advisory" | [Tool calls](https://agentclientprotocol.com/protocol/v1/tool-calls.md), [security](https://agentclientprotocol.com/protocol/v1/security.md) |
| `claude -p` counts in the plan, paid credits go on by themselves, a Max plan includes $100 of API use | [Plan usage](https://support.claude.com/en/articles/15036540-use-the-claude-agent-sdk-with-your-claude-plan), [credits](https://support.claude.com/en/articles/12429409-manage-usage-credits-for-paid-claude-plans), [API credits](https://support.claude.com/en/articles/17154008) |
| Anthropic's rules | [Legal page](https://code.claude.com/docs/en/legal-and-compliance), [consumer terms](https://www.anthropic.com/legal/consumer-terms), [usage policy](https://www.anthropic.com/legal/aup) |
| Codex uses credits that you own without asking | [OpenAI help](https://help.openai.com/en/articles/12642688-chatgpt-rate-card-for-plus-pro-and-business) |
| A pushed workflow file runs as it was pushed, and can read the repository's secrets | [Workflows](https://docs.github.com/en/actions/concepts/workflows-and-actions/workflows), [secure use](https://docs.github.com/en/actions/reference/security/secure-use) |
| OpenCode's defaults, Copilot's powers, Muse Code's ACP | [OpenCode](https://opencode.ai/docs/permissions/), [Copilot](https://docs.github.com/en/copilot/concepts/agents/about-copilot-cli), [Muse Code](https://dev.meta.ai/docs/muse-code/changelog.md) |
| Kimi's rules and data, Grok in July | [Guidelines](https://www.kimi.com/code/docs/en/kimi-code/community-guidelines.html), [data](https://www.kimi.com/en/help/others/data-usage), [report](https://thehackernews.com/2026/07/grok-build-uploads-entire-git.html) |
| How much one AI review misses, and that AIs err alike | [CR-Bench-v2](https://arxiv.org/pdf/2611.02566), [Greptile](https://www.greptile.com/blog/model-inversion), [arXiv 2506.07962](https://arxiv.org/pdf/2506.07962) |
| What a team costs, when it helps, and how big it should be | [Claude Code costs](https://code.claude.com/docs/en/costs), [arXiv 2512.08296](https://arxiv.org/pdf/2512.08296), [CAID](https://arxiv.org/pdf/2603.21489) |
| Cheating and the way out, tricks in texts, planted files | [ImpossibleBench](https://arxiv.org/pdf/2510.20270), [arXiv 2603.15714](https://arxiv.org/abs/2603.15714), [Pillar Security](https://www.pillar.security/blog/the-week-of-sandbox-escapes) |
| The $453 (one developer's own report) | [OpenAI forum](https://community.openai.com/t/my-codex-session-hit-its-subscription-limit-then-wrote-its-own-metered-api-runner-453-in-one-day/1389087) |

**Not known until your Mac has shown it**

- Whether both fences hold there, and which hosts and services of macOS the AIs' programs need.
- How well the real AIs work when they reach the project only through the hub.
- Whether a second ChatGPT login for Turbo leaves your everyday one alone.
- Whether the four known gaps are real there, and whether the tool's settings can close them.
- What the AIs really report about usage, and how late. With the login for scripts, Claude may report less.
