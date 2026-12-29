# M5 fixes: what has to change before the first real chat

Status: accepted and built on 2026-12-24 ([M5_FIXES_IMPLEMENTATION.md](M5_FIXES_IMPLEMENTATION.md)), on M4's code at `3166b0b`. Until
that is checked too, no real Claude or Codex may be started in Agent Room, except offline in the test of D3.

## In short

You asked for two fixes: a project that you open must not start programs without asking, and the hub must let the real Claude and
Codex in. To see whether that is enough, I ran the hub with both real programs: without internet, with made-up logins, and with a
stand-in that gave the AIs' answers. It is not enough. The real programs differ from our simulated ones in 24 places that matter.
Your two fixes are five of them.

**What I found**

- **Things happen without your yes.** A project can start programs and allow its own commands. Codex can delete or move a file
  while you see only the file's name, and it can read your mail if you have connected that to ChatGPT. Claude can change your
  branches, and it can talk to your other Claude chats.
- **Chats do not start, or never start again.** The hub turns away every real Claude and Codex. A long Codex chat, or one that you
  stop before your first message, can never be started again.
- **Chats that run break quickly.** The hub ends a Claude that thinks for more than 30 seconds. If you answer its request after
  more than five minutes, your Allow does nothing. Codex asks you before every message that it sends in the room.
- **Both can go on without you.** They can take turn after turn by themselves while the page says idle. Each turn costs part of
  your plan.

**The change.** 24 small corrections, nearly all in the two files that connect the programs. I tried them with both real programs
on a throwaway copy, and they worked. The accepted tests pass too, after the edits to them that section 2 lists.

**What changes for you in a room**

- A project's own settings no longer count, neither what they allow nor what they forbid: a file that they close is open to the
  AI.
- For Claude the project's skills, commands and helpers are gone too, and so are tool servers that you added with a plain
  `claude mcp add`. Add those again with `--scope user`.
- `CLAUDE.md` and `AGENTS.md` are no longer loaded by themselves. The hub tells the AI to read them. Whether it always does, only
  real chats will show.
- Claude asks before every web address and, in `workspace`, before every commit. A file that Codex moves asks twice.
- Codex gets no helpers and no ChatGPT connectors, and it searches only OpenAI's own copy of the web. If you want the connectors,
  it can ask you each time instead.
- Claude keeps no notes for later chats and does no work in the background.
- `@file` in your message is only text. Interrupt also ends a test server that Codex has started.

**What stays open, even with all 24**

- **Reading.** Codex always reads your other files without asking, Claude in the mode `workspace`. That includes keys and logins
  that lie in files. What they read goes to their makers.
- **Programs.** A project can still start one in two ways that I know of. One is its `.git` folder: do not open a project that
  somebody sent you with it. The other is a tool server of yours that starts with `npx` or `python -m`: even a cloned project can
  put its own program in its place. Section 5 says how to close that.
- **Your own permissions.** What your own Claude or Codex settings allow runs unasked in every room, also in `read-only`.

**Not tried:** a Mac, a working login, the models behind the programs.

**What comes next.** M5 switches the real AIs on, and has a list of its own to settle first (section 5). On a Mac, for example,
Claude does not find your login yet. The hub takes one exact version of each program, so M5 needs copies of its own, renewed about
once a month. And M5 brings two AIs, not three: Antigravity starts a project's programs unasked, and I found no switch against
that.

**Decided on 24 December:** all 24 corrections, and the project keeps a test that starts the real programs, as I did (section 4).

Section 5 lists what you will still notice. The rest is for the AIs that build and check this.

---

*Probed* means tried like that, with Claude Code 2.1.358 and Codex 0.180.0 on Linux. In some early runs Claude may have used a
real login that it found by itself: that of the cloud computer that it ran on. There was no internet, so it went nowhere. Later
runs could not find it. *Read* means that I have it from the makers' documents or from other people's reports. § is a section of
[ARCHITECTURE.md](https://github.com/smalllimez-oss/agent-room/blob/3166b0b/ARCHITECTURE.md). The *gate* is the hub's own tool
that Claude asks for permission. The *simulated programs* are the scripts that stand in for Claude and Codex in our tests.

## 1. The corrections

Each row is a correction and a criterion. "Today" is probed, unless it says *read*. No chat starts today, so I corrected B1 to B3
first and then looked at the rest. The exact names of all settings are in section 6.

### A. What happens without your yes

| # | Today | Change | Proof |
|---|---|---|---|
| A1 | **Claude obeys the project.** Before any message it starts the hooks, the key helper and the tool servers that the project's `.claude/` and `.mcp.json` name. An allow rule there lets commands run unasked. | It reads your settings and none of the project's. | A project names a program in each of these places. None runs: at the first start, in a turn, at the next start, in all three modes. A hook in your own settings does run. |
| A2 | **So does Codex.** It starts the tool server that the project's `.codex/config.toml` names. In `workspace` always, because there Codex itself marks the folder as trusted, in your own settings. In the other modes if you ever trusted the project. | Its command line calls the folder's real path untrusted, and every folder above it too, because Codex judges each one by itself. | As A1. Also if your settings trust the project, if the room is on a subfolder of it, and if the path goes through a link. With only the working folder marked, the test on the subfolder fails. Your `config.toml` stays as it was. |
| A3 | **You approve half of an edit.** Of an edit by Codex you see only the file's name: not that the file is deleted or moved, and not the new text. The hub does not judge the new place either. | For each file you see the kind of change and the text, and the hub judges the text too, as it does for Claude. A move is two requests, each judged by itself: the old place, then the new one. | The request for a deleted file says so. A move into a protected folder is denied, also if you have allowed the old place for ever. Any other move asks twice. An edit whose text names a protected folder, such as `~/.codex`, is denied without a question (§9). |
| A4 | **Both open web addresses unasked,** and an address can carry your code. Codex does it if your settings say `live`. Claude does it for a built-in list of documentation sites. | Codex searches only OpenAI's own copy of the web. Claude asks before it opens any address. | Both settings are sent at every start and resume. |
| A5 | **Claude has ways around the room.** It can message your other Claude chats of the same account, and they it. It can set timers that wake it, move to another worktree or make one for a helper in your project, leave its mode through plan mode, and ask you a question that you never see. | It gets a list of eleven tools. All others are gone, also new ones in later versions. Two settings close the messages from outside and the helpers' worktrees. | The list and both settings in each mode. In `read-only` the list has no tool for editing files. |
| A6 | **In `workspace` Claude can change your branches.** Its sandbox leaves the project's git folder open: a command moved `main`, unasked. In a folder without git it can make a git folder that names a program, and the other AIs then start it, outside every sandbox. | The sandbox may neither write to the git folder nor make one. A commit then fails first and asks on the second try, as with Codex. | The setting names that folder: the project's `.git`, also if there is none yet, or, if the project is itself a worktree, the one of its main checkout. |
| A7 | **Claude writes notes for later chats** into its account folder, unasked, in `strict` too. | Writing there, and in Agent Room's own folder, is denied. | Both rules are there in each mode. |
| A8 | **A message opens files.** Claude replaces `@path` in a message by that file, unasked, also outside its folder. So another AI can make it read any file of yours. | The hub marks its messages as composed by a program. Claude then takes them as they are, yours too. | The mark is on every message. |
| A9 | **Codex reads your ChatGPT connectors,** such as mail and files, unasked. They are on with a ChatGPT login, and Codex does not ask for a tool that says it only reads. Claude asks in such a case. | Codex gets no connectors. | The setting is sent at every start and resume. |
| A10 | **Your own sandbox setting takes the questions away.** If your Claude settings let commands run unasked in its sandbox, they do so in `strict` and `read-only` too. In a `read-only` room one deleted a file. | The hub switches that off in both modes. | The setting is sent in both modes. |

### B. Every chat starts, and starts again

| # | Today | Change | Proof |
|---|---|---|---|
| B1 | **Claude and the hub wait for each other.** Claude says nothing before its first message, and the hub sends none before it has said something. After 30 s the start is refused. Its word for the mode `manual` is `default`, which the hub refuses too. | The hub asks first: for the version, for the mode in effect, and whether the gate is connected. No model is needed. It waits up to 60 s: with some logins the first answer took 33 s without a network, and a start hook of yours holds it up too. Claude names its mode again at every turn. Another mode ends the chat. | It starts without a message. No answer, or another version, mode or gate, is refused with the reason, and a waiting message stays waiting. A later turn in another mode ends the chat as `refused`. |
| B2 | **Codex describes its sandbox in several fields.** The hub expects one word. | All of it is compared. The hub sets network and extra folders itself, so a looser setting of yours does not count in a room. | Each of these is refused: network on, an extra folder, full access, a field that the hub does not know, one word, nothing. |
| B3 | **The accepted versions are old.** | Claude Code 2.1.358 and Codex 0.180.0, the ones I tried. Still no other. | Any other is refused, as today. |
| B4 | **A chat without a first message stays dead.** Both programs save a conversation only once it has a message. The hub notes Codex's at the start and asks for it the next time: "no rollout found". Claude also deletes old ones after 30 days (read). | The hub notes the conversation with its first turn, for both. If the program no longer has it, the start fails and says so, and the next one begins a new conversation. | The simulated programs know their conversations and refuse any other. Start, stop, start, write: works, also after a restart of the hub. With the conversation deleted: one failed start, the chat's state says why, and the next start begins a new one. |
| B5 | **A long Codex chat stays dead.** To go on, Codex sends the whole conversation in one line. Above 1 MB the hub drops it. | The hub asks for it without the old turns. | A simulated Codex that sends 2 MB unless it is asked to leave them out. |

### C. A chat that runs keeps running, and ends when it should

| # | Today | Change | Proof |
|---|---|---|---|
| C1 | **Thinking kills Claude.** It confirms a message only with its first words. After 30 s without them the hub ends the chat. | Claude says at once that the message is in its queue, and later that it begins with it. The 30 s count only until it is queued. It is delivered when Claude begins with it, however long that takes, and in the first turn not before the hub has noted the conversation (B4). | A first answer after twice the limit, and a message that waits for a running step: each arrives once, and Interrupt works meanwhile. If Claude crashes or is stopped while a message waits, the next start gets it. A Claude that does not even queue it is ended, as today. |
| C2 | **A late or a large yes does nothing.** After five minutes Claude gives up on a request: the card stays, and your Allow is recorded, but nothing runs. A new file above about 100,000 characters fails too, because the hub's yes repeats the whole file. | The gate gets a limit of seven days. A yes above 50,000 characters no longer repeats the request. | The limit is in the file that the hub gives Claude. A simulated Claude that refuses an answer above 100,000 characters writes an allowed file of 120,000. |
| C3 | **Codex asks you before each use of the room's tools,** even to read. | The room's server counts as approved. The hub still judges every call itself (§9). | It is sent at every start and resume. |
| C4 | **"Allow and remember" never holds for a Codex command,** because each request carries the time and some suggestions. | These do not count as part of the command. | The same command does not ask again, also if they differ. A remembered no holds as well. |
| C5 | **Codex fails in silence.** With an expired login or a used-up limit, the room shows nothing. A question that it asks while it works is lost. | Both are posted. | Each is a message in the room. |
| C6 | **The room's tools are hard to find.** Each program has another tool called almost like `send_message`, and Claude sees only the names of ours. | The briefing gives the full name and says to read `CLAUDE.md` and `AGENTS.md`. Claude gets our tools described. | The text, and the file that the hub gives Claude. |
| C7 | **Both can go on by themselves, without end.** When a command or a helper of Claude's in the background is done, Claude takes another turn. Codex can set itself a goal and then takes turn after turn, also after a stop and a new start. The page says idle, Interrupt is refused, and the brake against endless talk (§4) does not count these turns. | Claude gets no background work, Codex no goals. And the page shows "running" as soon as Claude begins a turn. | Both settings are sent at every start and resume. A message that comes while Claude writes its last words gets a turn of its own: the page shows running, and Interrupt works. |
| C8 | **Interrupt does not stop all of Codex.** The page says idle, but the command goes on to its end, and so does a helper that Codex has started. | The hub also asks Codex to end its commands, and gives it no helpers. That also ends a test server that Codex had left running. | The simulated Codex gets that request after every interrupt. Like the real one, it refuses it if the start did not switch on experimental requests. The setting is sent at every start and resume. |
| C9 | **Claude waits for an answer that never comes.** If a sandboxed command wants the network, or one of your tool servers has a question, that reaches the hub in a way that it ignores. | The hub says no at once, and keeps it on record as a denied request, as it does for Codex's (§9). Claude can still ask you to run the command outside its sandbox. | The turn goes on, and the denied request is on record. |

**Choices that are not obvious**

- **A1 takes more than settings.** Claude has one switch for everything that a project brings. It also drops tool servers that you
  added with a plain `claude mcp add`, because that stores them for one project (probed). And a file that the project's settings
  close is open to the AI (probed). The README will say all this, and how to add your servers for all projects (`--scope user`).
- **A2, on the command line.** In the call that opens the chat it comes too late: Codex reads some of a trusted project's settings
  before that (probed).
- **A5 lists what is allowed, not what is forbidden.** A new version comes nearly every day, and a new tool in it would be open
  until somebody noticed.
- **A7, rules and not the switch.** Claude has a switch that turns its notes off. With that alone a chat could still write into
  the folder unasked (probed).
- **A9, none instead of asking.** Codex could also ask you before each use of a connector (probed). For work on code I would leave
  them out.
- **B1 and B2 do not ask for everything.** Both programs can list all their settings. That answer contains keys of yours, such as
  the headers of your tool servers (probed). The hub must never see those, so the simulated programs refuse such a request
  (section 6, B1), as they refuse `--bare` today.
- **C6, the AI reads the file itself.** A real one may forget to, and its helpers do not get the file. Claude has a way to load
  only the texts, but it also follows a link from `CLAUDE.md` to a private file (probed). If the first real chats do not read it,
  take that way, with a check of the links.
- **C7, none instead of a brake.** Claude could keep its background work and still show "running": it has a signal for that. But
  then its own turns would use up your plan with nothing to stop them.
- **Three corrections rest on things that the makers do not promise:** A2 on an option that Codex calls deprecated, C1 on a
  message that Claude's published list does not name, C8 on a request that is still experimental. The fixed versions (B3) hold
  them, and D3 checks them before each new version.

## 2. Steps

The simulated programs hid all of this, because they do what we took for granted. So each row starts with them: they do what
"Today" says until the hub uses the exact name from section 6, and they refuse what the real ones refuse. The row's test fails for
that reason, and then comes the correction.

| Step | What | Done when |
|---|---|---|
| 1 | B, because nothing else can start without it | B1 to B5 |
| 2 | A | A1 to A10 |
| 3 | C | C1 to C9 |
| 4 | Mutation cases; ARCHITECTURE (the versions at its top, §3, §3.1, §3.2, §4, §7 to §9, §10.2, §11, §12, Appendix A); README; `M5_FIXES_IMPLEMENTATION.md`, which lists every edit to an accepted test | D2 |
| 5 | The check with the real programs | D3 |

Every step also needs D1. It is built on M4 at `3166b0b`, whose steps 1 to 4 Codex has accepted, or on `main` once M4 is there.
The redesign of the page shares only the README with it. The code is in `agent_room/adapters/claude.py`, `codex.py` and
`__init__.py`, about 170 new lines, with the briefing and the long yes in `server.py` and two lines in `sanitize.py`. The tests
are in `tests/m5_fixes.py`, named after their row.

**Accepted tests that must change.** These edits only. With the first three the baseline held on the throwaway copy.

- `tests/fakes/` and `tests/fixtures/claude`, `codex`: what the simulated programs do and expect, and the line that says where it
  is from.
- `tests/m2_util.py`: the two versions, and the names of what the scripts fill in.
- `tests/m2_contract.py`: the command lines and first messages of the simulated Claude and Codex, one more refused message, the
  Claude that does not answer, and two of the refused starts.
- `tests/remediation_mutations.py`: the text of six cases (FCc, MCb, MCd, ACa, AXb, MXb), because the line that they change is
  another now.

## 3. Three more criteria

| # | Criterion |
|---|---|
| D1 | **The baseline holds.** The thirteen M1 and M2 suites: 313 run, 303 passed, exactly the 10 superseded errors. `tests.m2_gate`, `tests.m3_ui` and `tests.m4_verify` pass unedited. `tests.superseded` and `tests.audit_mutations` exit 0. `simulated()`, `child_env()` and `loopback()` are as they were. Runtime as for M4. |
| D2 | **Mutations.** `tests.m5_mutations`, built like M4's runner, takes away one at a time each thing that a row's "Change" names. `tests.m5_fixes` notices every case by an assertion about that thing. A chat that no longer starts has noticed nothing, and neither has a suite that hangs. The unmutated control passes, and every fragment of every catalogue matches exactly once. The report lists for each row its test and its cases. |
| D3 | **The real programs,** which you allowed on 24 December (section 4). `tests.real_programs` plays every row with them, once with the correction and once without it, so that it is seen to notice the fault. It refuses to run where there is a network, and first hides the computer's own logins, because Claude also looks for one at a fixed place (probed). It opens the live gate inside its own process only, and is the one exception to M2's AC-11. The report has its output and the SHA-256 of both programs. For twelve rows (A4 to A10, C2, C3, C6 to C8) the other tests can only see that the hub sends the setting. Only this one sees that it works. The builder and the verifier both run it. If a computer cannot switch the network off, its report says so, and a Claude session in the cloud runs it, as I did. |

## 4. What you decided

**Yes to both, on 24 December 2026.** For question 2 that lifts M2's ban for the test in D3 and for nothing else.

| # | Question | My advice | If not |
|---|---|---|---|
| 1 | **All 24, or fewer?** Your two fixes are A1, A2 and B1 to B3. | All. Most are one to six lines. | **Only those five:** chats soon end, Codex can still read your mail, and you see only the name of a file that it deletes. **19, the least that I would build** (without C4 to C6, C8 and C9): "Allow and remember" does nothing for Codex's commands, Codex is silent when your plan is used up, an AI may miss the room's tools, Interrupt leaves a command of Codex running, and Claude can hang. |
| 2 | **May the project keep a test that starts the real programs, as I did?** M2 forbids that until you allow it. It runs in the cloud, not on your Mac: it downloads both (about 300 MB), switches the network off and uses made-up logins. It is a command of its own, not part of the other tests. | Yes. It is the only way to learn before your Mac does that a new version behaves differently. | Then twelve of the 24 rest on my word (D3), and each new version is a guess. |

## 5. Not in this

**For M5, when it switches the real programs on**

| What | Why |
|---|---|
| Your real home folder | The hub gives each program an empty one. On a Mac, Claude then finds no login (read). Git finds no name: commits failed, or carried an invented one (probed). And Claude's sandbox hides your SSH and cloud keys only in the home folder that it is given (probed). |
| Which account folder | An empty field should mean "the login I have" (§6). In the code it means no login. With a folder of its own, Claude needs a login for exactly that spelling (read). |
| Starting them | The hub starts them through Python, which cannot run the real files (probed). |
| Copies of their own | Your Claude updates itself (read). `npm install --prefix <folder> @openai/codex@0.180.0` gets exactly that version (probed). Move to a newer one about once a month, after D3. |
| Your files and keys | Both AIs can read them (below), and both have a way to stop that. Codex's is still beta and puts an error line into every command. Claude's also hides the tools that you installed in your home folder (probed). Decide before the first real chat. |
| Claude's login on the Mac | It lies in the Keychain, which Claude's sandbox does not close (read). Try whether a command in `workspace` gets it. |
| The Mac's file names | There `/users/me/x` and `/Users/me/x` are the same folder. Codex uses the spelling on the disk, Python the one that you typed (read), so A2 could mark the wrong one. Check A2 with both. |
| Your own tools | The hub hands on its own Python first, so `python -m pytest` finds no pytest in a room (probed). On a Mac it names no folder for temporary files, so scripts that call `mktemp` should fail in Codex's sandbox (read). |
| `doctor` (§11) | It should say when a login is missing, name every tool server of yours that a project can take over (below), and list what your own settings allow. |
| Antigravity stays closed | It starts a project's hooks and tool servers unasked, and I found no switch against that (read). |

**What stays as it is**

- **A project that you clone can run its own program through your tool servers** (probed), in both AIs and before your first
  message. One that starts with `npx` loads what the project's `.npmrc` or `node_modules` gives it. Write it as
  `npx --prefix <a folder of yours> -y <name>`. One that starts with `python -m <name>` loads the project's folder of that name.
  Give it `PYTHONSAFEPATH=1` in its `env` (Python 3.11 or newer). Then neither happens (probed). I did not try other ways to start
  one.
- **A project that somebody sends you with its `.git`** can name programs there, and both AIs look at git unasked (probed). A
  clone brings none.
- **Both read your files unasked** (probed): Codex in every mode, Claude in `workspace`. That includes the hub's database, Codex's
  login file, `.env` files and SSH keys. Closing it for one of them would not help. M5's list has the ways for both.
- **What your own settings allow** runs unasked in every room (probed): allow rules, helpers of Claude that you gave a mode of
  their own, and in Codex the tools of your servers that say they only read.
- **In `workspace` Codex also writes to `/tmp`** unasked (probed).
- **Test runs have no sandbox.** V2-2 brings one. Until then, test only code that you would run yourself.
- **A project's skills** still reach Codex. They are texts and start nothing by themselves (probed).
- **Small faults** (probed). Your note with a no reaches Claude, but not Codex: send it as a message. An answer is cut after
  20,000 characters, without a mark. Without internet Codex waits, and the room does not say why. If your Claude settings name a
  proxy without `NO_PROXY=127.0.0.1`, the chat is refused, and the proxy sees the hub's token for it. With about 900 skills or
  more Claude does not start. A skill of yours that brings its own permissions is refused, and you are not asked.
- **Stop is better than the V2 plan says.** With the real programs it left nothing running but a command that had detached itself
  (probed).

## 6. Exact names, for the builder and the verifier

They may not start the real programs, so they cannot look these up. Both programs mostly ignore a wrong name without an error
(probed). So another spelling counts as missing.

| Row | Name |
|---|---|
| A1 | `--setting-sources user` |
| A2 | `app-server -c 'projects={"/a/b"={trust_level="untrusted"},"/a"={trust_level="untrusted"},"/"={trust_level="untrusted"}}'`: one table, the folders as JSON strings, accents and emoji as they are. The form with dots does nothing |
| A3 | each entry in a `fileChange` item's `changes`: `path`, `kind.type`, `kind.move_path`, `diff` |
| A4, A9, C3, C7, C8 | in `config` of `thread/start` and `thread/resume`: `web_search: "cached"`; `features: {"apps": false, "goals": false}`; `agents: {"enabled": false}`; for the server `room` `default_tools_approval_mode: "approve"` |
| A5 | `--tools Bash,Read,Edit,Write,NotebookEdit,WebFetch,WebSearch,Task,TaskStop,Skill,ToolSearch`; in `read-only` without `Edit`, `Write` and `NotebookEdit` |
| A4 to A7, A10, C7 | in `--settings`: `permissions.ask: ["WebFetch"]`; `crossSessionInbound: "refuse"`; `permissions.deny` with `Agent(isolation:*)` and `Edit(//folder/**)`, with two slashes; in `workspace` `sandbox.filesystem.denyWrite: ["/a/b/.git"]`, with an ordinary path; in the other modes `sandbox.autoAllowBashIfSandboxed: false`; `env.CLAUDE_CODE_DISABLE_BACKGROUND_TASKS: "1"` (there, because M2's AC-2 fixes the environment) |
| A8 | `client_composed: true` in the line with the message |
| B1, C9 | a question: `{"type": "control_request", "request_id": …, "request": {"subtype": "initialize"}}`. Its answer: `{"type": "control_response", "response": {"subtype": "success", "request_id": …, "response": {…}}}`, or `"subtype": "error"` with `error`. If the `request_id` stands elsewhere in it, Claude ignores the answer (probed) |
| B1 | the hub asks `initialize` (answer: `claude_code_version`), `set_permission_mode` with `mode: "default"` or `"acceptEdits"` (answer: `mode`), `mcp_reconnect` with `serverName: "gate"` (answer: `success`). Later `permissionMode` in each `system`/`init`. Never `mcp_status`, `get_settings` or Codex's `config/read` |
| B2 | `sandbox` in the answer: `{"type":"readOnly","networkAccess":false}` or `{"type":"workspaceWrite","networkAccess":false,"writableRoots":[],"excludeTmpdirEnvVar":false,"excludeSlashTmp":false}`, compared as one text. The hub sends the last four as `config.sandbox_workspace_write`: `{"network_access": false, "writable_roots": [], "exclude_tmpdir_env_var": false, "exclude_slash_tmp": false}` |
| B4 | noted at Claude's `system`/`init` and at Codex's answer to `turn/start`. Gone: Claude's `result` with `startup_failure_reason: "resume_target_not_found"`, then exit 1; Codex's error -32600, `no rollout found for thread id …` |
| B5 | `excludeTurns: true` in `thread/resume` |
| C1 | `{"type": "command_lifecycle", "command_uuid": …, "state": "queued"}` with the `uuid` of the message, then `"started"`. The replay still counts too |
| C2, C6 | in `mcp.json`: `timeout: 604800000` (milliseconds) for `gate`, `alwaysLoad: true` for `room`; a long yes is `{"behavior": "allow"}` without `updatedInput`; in the briefing `mcp__room__send_message` |
| C4 | `startedAtMs`, `proposedExecpolicyAmendment`, `availableDecisions` |
| C5 | `turn.error.message` in `turn/completed`; an `agentMessage` item with `delivery: "async"` |
| C7 | a turn of Claude's begins with `system`/`init` and ends with `result` |
| C8 | `thread/backgroundTerminals/clean` with the `threadId`, after `turn/interrupt`; in `initialize` `capabilities.experimentalApi: true` |
| C9 | Claude asks in the same shape: `can_use_tool` gets `success` with `{"behavior": "deny", "message": …}`, any other question an `error` |
| D3 | `CLAUDE_CODE_MCP_TOOL_IDLE_TIMEOUT` at `3000` in the made-up settings shows C2 in 45 s instead of five minutes |
