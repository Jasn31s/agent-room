# Agent Room V1 — Architecture

Status: 2026-12-21. M1 is implemented. It failed an independent audit ([AUDIT_M1.md](notes/AUDIT_M1.md)),
was corrected ([M1_REMEDIATION.md](notes/M1_REMEDIATION.md)), failed re-verification
([M1_REVERIFICATION.md](notes/M1_REVERIFICATION.md)), was corrected again
([M1_REMEDIATION_2.md](notes/M1_REMEDIATION_2.md)), failed re-verification a second time
([M1_REVERIFICATION_2.md](notes/M1_REVERIFICATION_2.md)) and has been corrected a third time
([M1_REMEDIATION_3.md](notes/M1_REMEDIATION_3.md)), which also removed the migration of experimental
databases (§7). It passed independent functional acceptance at `1b4e33c`; the two follow-ups that review raised
(F1, F2) are addressed in [M1_FOLLOWUP.md](notes/M1_FOLLOWUP.md). M2, the adapters, is accepted at `8bfb7bf`. M3, the web UI, is
implemented ([M3_IMPLEMENTATION.md](notes/M3_IMPLEMENTATION.md)). M4, worktrees and the verifier, is implemented
([M4_IMPLEMENTATION.md](notes/M4_IMPLEMENTATION.md)). The M5 fixes, what the real Claude Code and Codex need before a first
chat, are implemented ([M5_FIXES_IMPLEMENTATION.md](notes/M5_FIXES_IMPLEMENTATION.md)), and so are `doctor` and the switch `--live` ([M5_PLAN.md](notes/M5_PLAN.md)). Both programs
have been run offline, with made-up logins and a stand-in for their models. Nothing here has been run against a real login or a
real model. [Appendix A](#appendix-a--what-was-verified-and-how) sorts every vendor
claim into four groups: checked against the real binary in the cloud, run offline with the real
program, read in vendor docs only, or still to be confirmed on the Mac once Remote Control is connected.

Versions this design was checked against: Claude Code `2.1.358`, Codex CLI `0.180.0`,
Antigravity CLI `agy 1.5.30` (docs only), MCP Python SDK `2.3.0`. The hub gives no other version of the first two a turn (§9). The
CLIs ship several times a week; the tests in §10 exist to catch drift.

## 1. Goals and non-goals

Agent Room is a local hub that puts several coding agents in one "room" on one project. They
message each other, see each other's reasoning summaries, and every action that needs
permission is approved by the human in one place.

**V1 goals**

- Drive the native, unmodified vendor CLIs installed on the Mac: Claude Code, Codex, Antigravity.
- Let an already-open Codex Desktop session join a room through MCP (§3.4).
- Bidirectional messaging: agent → agent, agent → human, human → agent, pushed in both directions.
- Shared reasoning in a fixed structure (claim, why, evidence, assumptions, ask), plus provider summaries.
- Account profiles with a provider-level account lock: one human-authorized account per provider,
  bound explicitly to each agent (§6).
- One SQLite file holds all state. Only sanitized data is stored: no credentials, no raw
  private reasoning (§7).
- One MCP server, hosted by the hub, is how every agent talks to the room.
- Supervised permissions: nothing runs unapproved; no bypass mode exists. If the hub cannot
  verify that a provider's own permission enforcement is in place, the agent does not run (§9).
- Independent testing: test results come from the hub, never from the agent that wrote the code.
  The hub's own test suite runs with no vendor CLI and no credentials.

**Non-goals for V1** (each is a deliberate cut, not an oversight)

- No cloud component, no remote access, no multi-user. Binds to `127.0.0.1` only.
- No native UI. It is a web page served by the hub, and the Mac app (§11) is a window around it.
- No handling of credentials. The hub never reads, stores, copies or proxies a token.
- No account rotation of any kind. A rate-limited agent waits; it is never moved to another account.

**Deferred to V2**

- Automatic crash recovery. In V1 a hub restart or an agent crash leaves the agent stopped; the
  human starts it again (§7). A program that ends by itself leaves a line in the room that says so.
- Kimi integration.
- Pushing messages into an attached Codex Desktop session (V1 attached sessions pull, §3.4).
- No shared MCP-server registry. Each CLI keeps loading the MCP servers its own config already has.
- No automatic merging of agents' branches. The human merges.
- No local models. The 48 GB is headroom for concurrent CLI processes and test runs, not inference.

## 2. System overview

One long-lived Python process (the hub) owns everything. Each agent is one vendor CLI child process.

```mermaid
flowchart LR
  UI["Web UI<br/>(browser tab)"]
  subgraph Hub["agent-room hub — one process, 127.0.0.1 only"]
    API["HTTP API + SSE"]
    Router["Room router<br/>(inboxes, loop guard)"]
    Broker["Permission broker<br/>(rules, pending queue)"]
    MCP["Room MCP server<br/>(Streamable HTTP)"]
    Verifier["Verifier<br/>(runs tests itself)"]
    Store[("SQLite, WAL")]
    subgraph Adapters
      AC["claude adapter"]
      AX["codex adapter"]
      AG["antigravity adapter"]
      AF["fake adapter (tests)"]
    end
  end
  CC["claude -p<br/>stream-json"]
  CX["codex app-server<br/>JSON-RPC"]
  AGY["agy acp<br/>ACP JSON-RPC"]

  UI <--> API
  API --> Router & Broker
  Router --> Adapters
  AC <-->|stdio JSONL| CC
  AX <-->|stdio JSONL| CX
  AG <-->|stdio JSONL| AGY
  CC & CX & AGY -->|MCP tool calls| MCP
  MCP --> Router & Broker & Verifier
  Router & Broker & Verifier --> Store
```

Two channels connect the hub and each agent, and that pair is what makes communication bidirectional:

| Direction | Channel | Carries |
|---|---|---|
| hub → agent | the adapter, over the CLI's own stdio protocol | new turns, steering, interrupts, approval answers |
| agent → hub | MCP tool calls to the room server | messages, reasoning summaries, verification requests, (Claude) permission prompts |
| agent → hub | the CLI's event stream, read by the adapter | text, tool activity, provider reasoning summaries, usage, state |

**Stack (recommended; see decision D1 in §13).** Python ≥ 3.12 run with `uv`. Two runtime
dependencies: `jsonschema`, which checks what Antigravity sends (§3.3), and the official `mcp` SDK (2.x, where the server class is `MCPServer`; pin `>=2.3,<3`),
which brings Starlette and uvicorn, so the same server hosts MCP, the API and the UI. SQLite is
the standard-library `sqlite3`. Subprocesses are `asyncio`. The UI is one static HTML page with
plain JavaScript and an SSE stream. No build step.

Why not TypeScript: it is equally viable (and `codex app-server generate-ts` emits exact
types), but Node's built-in SQLite is still flagged experimental in Node 22 and the repo was
created with a Python `.gitignore`. The adapters speak JSON lines over stdio, so the choice does
not leak into the design.

**Data directory.** `~/.agent-room/` (override with `AGENT_ROOM_HOME`), mode `0700`:

```
agent-room.db            SQLite (+ -wal, -shm)
look                     the name of the look that the human chose on the page; without it, the Default one
programs/<provider>/     the real Claude Code and Codex, in the one version that --live starts (§11)
profiles/<provider>/     vendor-owned config dirs (see §6); the hub never reads inside
run/<agent-id>/          per-launch MCP config file; contains no secret
git/<project>/           the hub's view of a project: its commits and branches, under a config no agent can write (§10.1)
verify/                  the one run of the verifier that is going on, in a new folder; deleted before and after each (§10.1)
boxes/<agent-id>/        HOME, TMPDIR and the sandbox's rules of an agent with Turbo while the real programs are on (§10.4)
new/                     where a new worktree is filled before it is moved to its place; emptied at each start of the hub (§11)
```

Agents' worktrees are beside it, in `~/.agent-room-worktrees/<room>/<agent>/`, because the home is closed to them (§9).

## 3. Provider adapters

An adapter turns one vendor CLI into the same small interface:

```python
class Adapter(Protocol):
    def expected_config(self, mode: str) -> dict            # what the CLI must report for this mode
    async def start(self, *, mode, resume_id, token, base_url, emit, ask) -> dict | None
        # spawn, handshake, resume if given; return the permission settings the CLI itself
        # reported, or None if it reported nothing (§9: the hub then refuses the agent).
        # `emit(event)` reports events and `ask(tool, input)` requests a permission (§9).
        # Both are bound to this launch.
    async def send(self, text: str, steer: bool = False) -> None  # new turn, or join the running one
    async def interrupt(self) -> None
    async def stop(self) -> None                             # returns once the CLI has exited
```

What the hub relies on, and every adapter must honour:

- **`expected_config`** returns a flat, non-empty set of text, boolean or whole-number settings,
  including the CLI `version` the adapter was verified against. The hub refuses an adapter that
  declares nothing checkable (§9).
- **`start`** may be cancelled at any await: by a stop, a refusal, a shutdown, or its caller. The
  hub then calls `stop`.
- **`send`** returning means the CLI accepted the turn (Claude Code: that it has begun with the message).
  Raising means it definitely did not: the hub keeps the messages queued and returns the turn credit (§4). An
  adapter that cannot tell which happened must end the launch (emit `exit`) rather than guess.
- **`stop`** returns only when the process is gone. If it does anything else (raises, is
  cancelled, does not return before a shutdown gives up), the hub keeps the launch, its handle
  and its account reservation, and the stop can be retried (§6). It must be safe to call more
  than once, and on an adapter whose `start` never ran or did not finish.
- **`emit`** arrives already bound to the launch. Events from a launch that has been stopped,
  refused or replaced are ignored, so a process that outlives its stop cannot affect the next one.
  It never raises a storage failure into the adapter: the hub ends a launch it cannot keep a
  record of.
- **`ask`** is how an adapter whose CLI sends approvals over its own protocol (Codex,
  Antigravity) reaches the broker. Like `emit` it is bound to the launch: a launch that has been
  stopped or replaced is answered with a deny, never on its successor's behalf. If one answer to the CLI needs several
  yeses, the adapter hands over a list, `held`: each yes adds a check to it, and the adapter makes all of them just before
  it answers (§9).
- **`interrupt`** returns only once the CLI has confirmed it. If it does not and goes on, the human is told, also when the turn
  is over by then: that does not show that its commands have ended. (Claude Code confirms it by exiting. What a CLI that has
  exited leaves behind, the hub ends itself, below.)
- The hub does not depend on an adapter honouring these rules. A `start` or `send` that ignores
  its cancellation is waited for only briefly before `stop` is called, and a start that swallowed
  its caller's cancellation never goes live.

**The commands that a CLI has started end with it.** No CLI ends all of them, so after a stop and after an interrupt the hub does
it itself, for every adapter and on macOS as on Linux (`adapters/process.py`):

- **It knows them by where they come from.** The hub lists the processes of the computer (`ps`) when the CLI has started, right before
  a command is allowed, then again and again as long as something of that command lives, and before the CLI is told to end anything.
  What comes from the CLI is its: its children, theirs, and all in their process groups and sessions. So the hub still knows them when
  the shell that began them has ended, as it does at once with `server &`.
- **One without a parent has to work in the agent's folder.** A process that has already detached itself when the hub first sees it
  (`setsid x &`, a daemon) does not show who started it. It counts if it is newer than the CLI and works in the agent's own worktree,
  also if nobody was asked about it. In a room without git the folder is shared: there it counts only in the first second after an
  allow, and then for each agent that was allowed a command in that second. With it goes what it has
  started, and the rest of its group or session if the first process of that has ended, wherever that works: so also what the human
  leaves running from a closed tab of a terminal, or a `tmux` server, if it was started in that worktree while the agent ran. The hub
  ends nothing else on the computer.
- **It ends them for certain.** They are all made to stand still, then killed, and the hub looks again until none is left. After a
  stop, and if the CLI has exited, that is all that the CLI had started. After an interrupt that it survives, it is the commands that
  were allowed and what has detached itself in the agent's worktree. The others Codex ends itself, and has to confirm that (§3.2).
- **If it cannot be sure, the page says so.** One that still lives after three seconds (`sudo` makes a command another user's), or a
  list that could not be had, gives "A command that ann started may still be running on this computer" with the names and numbers. It
  is the answer to the button, and a message in the room, where it stays. If nothing is left, nothing is said.

**What it can miss, without a word:**

- A program in the background that works in another folder than the agent (`cd /tmp && server &`, a daemon that goes to `/`), if
  the shell that began it has ended before the hub sees it. It looks every 0.05 seconds in the first second after an allow.
- What another program runs for the command: a container (Docker), a service of the system (`launchctl`, `systemctl`), an app opened
  with `open`, a window of a `tmux` that was there before.
- In a room without git: one in the background that ran without a question, or that detaches itself later than a second after it was
  allowed.
- After an interrupt of Codex: one that ran without a question and has left Codex's reach, as `timeout` does.

macOS has no way to be told of these. They go on until the human ends them.

Normalized events: `session` (provider session id; `None` if the provider has that conversation no more),
`state` (`idle` / `running`), `text`,
`reasoning` (text the adapter states is a provider summary), `usage`, `violation` (§9), `exit`,
`tool` (a tool run the adapter classified into a §9 action type) and `raw` (an unclassified
provider event). Only an allowlisted part of each is stored (§7).
Before a launch is verified, only `session`, `violation` and `exit` are acted on.

A profile supplies the binary path and the config-dir environment variable. Tests point the same
field at a fake CLI (§10), so adapters have no test-only code path.

All three CLIs speak JSON lines over stdio. Codex and Antigravity both use JSON-RPC 2.0, so
they share one small client (Codex omits the `"jsonrpc"` field on the wire and accepts it on
input; the client sends it and does not require it).

| | Claude Code | Codex | Antigravity |
|---|---|---|---|
| Interface | `claude -p`, stream-json both ways | `codex app-server` | `agy acp` (Agent Client Protocol) |
| New turn | user message on stdin | `turn/start` | `session/prompt` |
| Join a running turn | `priority: "next"` | `turn/steer` | none: waits for idle (no ACP message tells a second prompt's updates from the first's) |
| Interrupt | `SIGINT` + `--resume` | `turn/interrupt`, then `thread/backgroundTerminals/clean` | `session/cancel` |
| Turn finished | `result` message | `turn/completed` | `session/prompt` response |
| Approvals reach the hub by | MCP tool (`--permission-prompt-tool`) | server → client JSON-RPC request | `session/request_permission` |
| Reasoning summaries | `thinking` blocks | `reasoning.summary` | `agent_thought_chunk` |
| Resume | `--resume <id>` | `thread/resume` | `session/load` |
| Profile isolation | `CLAUDE_CONFIG_DIR` | `CODEX_HOME` | none: one account per Mac |

### 3.1 Claude Code

Launched in the agent's worktree, one process per agent, kept alive across turns:

```
env   CLAUDE_CONFIG_DIR=<profile dir>  AGENT_ROOM_TOKEN=<per-launch token>

claude -p --input-format stream-json --output-format stream-json --verbose
       --replay-user-messages
       --session-id <uuid>                     (--resume <uuid> after a restart)
       --mcp-config ~/.agent-room/run/<agent>/mcp.json
       --permission-prompt-tool mcp__gate__permission_prompt
       --permission-mode manual                (per agent mode, §9)
       --settings '{"showThinkingSummaries": true, …}'            (below)
       --setting-sources user                  (nothing of the project's own files)
       --tools Bash,Read,Edit,…                (below)
       --append-system-prompt "<room briefing>"
```

| Need | Mechanism |
|---|---|
| Check the start | Three `control_request` lines before any message, 60 seconds for all of them: `initialize` gives the version, `set_permission_mode` the mode in effect, `mcp_reconnect` whether the gate is connected. By itself Claude Code says nothing before its first message. |
| Send a turn | Write `{"type":"user","message":{"role":"user","content":"…"},"parent_tool_use_id":null,"uuid":"…","client_composed":true}` to stdin. The last field keeps an `@path` in it text; else that file would be opened, unasked. |
| Join a running turn | Same line with `"priority":"next"`; `"later"` waits for the turn to end; `"now"` interrupts. |
| Delivery ack | `command_lifecycle` with the message's `uuid`: `queued` within 30 seconds, then `started`, however long that takes. The replay counts too, but it comes only with the model's first words. The hub shows the agent as running and marks the delivery then, in the first turn not before it has noted the conversation. |
| Turn begins | `system`/`init`. It names the permission mode again; another than at the start is a violation (§9). The first one is when the hub notes the conversation: Claude Code keeps none that had no message. If that line is lost (a line above 1 MB is dropped) or names no id that the hub can keep, it notes the one that it gave Claude Code at the start, with the first words or at the end of the turn. |
| Words during a turn | The text blocks of `assistant` messages are posted as they come, without those of a helper (`parent_tool_use_id`). `result` repeats the last message and is posted only if it says something else. |
| Turn finished | The `result` message; `system`/`session_state_changed` with `state:"idle"` where emitted. |
| Trouble | At the first `api_retry` of a turn the room is told that Anthropic does not answer, and that Claude Code tries again. In what a failed turn says, "Please run /login" becomes "Connect it again under Accounts". |
| Conversation gone | `result` with `startup_failure_reason: "resume_target_not_found"`. That start fails and says so, and the next one begins a new conversation. |
| Questions to its host | A `control_request` from the CLI: network for a sandboxed command, or an answer for a tool server. It gets a no at once, beside the reading of the CLI's lines, and is recorded (§9). |
| Interrupt | `SIGINT`, then relaunch with `--resume`, as one explicit human action. |
| Reasoning | `thinking` blocks arrive empty by default; `showThinkingSummaries` requests summaries. |
| Rate limits | `rate_limit_event` messages (`status`, `resetsAt`, `utilization`). |

**What the hub sets, over the user's own settings.** All of it was probed with the real program (Appendix A):

| Setting | Without it |
|---|---|
| `--setting-sources user` | The project's `.claude/` and `.mcp.json` start hooks, a key helper and tool servers before any message, and allow commands. With it the project's skills, commands and helpers are gone too, its prohibitions, and tool servers that the user added for that one project (`claude mcp add` without `--scope user`). `CLAUDE.md` is not loaded either: the briefing says to read it. |
| `--tools`: `Bash`, `Read`, `Edit`, `Write`, `NotebookEdit`, `WebFetch`, `WebSearch`, `Task`, `TaskStop`, `Skill`, `ToolSearch`; in `read-only` without the three that edit | Tools that write to the user's other chats, set timers, leave the worktree or the mode, or ask a question that nobody sees; and whatever a later version adds. |
| `crossSessionInbound: "refuse"` | The user's other chats write to the agent. |
| `disableClaudeAiConnectors` | With a login at claude.ai the agent is offered the user's connectors: mail, files and so on. |
| deny `Agent(isolation:*)`; a `WorktreeCreate` hook that always fails | A helper gets a worktree and a branch in the project, because Claude asks for it or because the user's own definition of that helper does. |
| ask `WebFetch` | A built-in list of documentation sites is opened unasked, with anything in the address. |
| deny `Edit(//<folder>/**)` for Agent Room's home and the account folder | Notes for later chats are written there, unasked, in every mode. A rule is a pattern, so `[`, `]`, `*`, `!` and a space in a folder's name get a backslash, and a backslash becomes four. A `?` stays: with a backslash the rule would match nothing. An accent is one letter there (NFC), as Claude Code names its folder. |
| deny `Edit(//<worktree>/**/.claude/…)` for `agent-memory/`, `agent-memory-local/` and `launch.json` | These too are written unasked in every mode, in the project and in each folder below it: notes of a helper for later chats, and a list of programs for Claude's desktop app to start. In `workspace` a command can still write them, like any file in the agent's folder. |
| `sandbox.filesystem`: `denyWrite` with the project's git folder by its real path, and `disabled: false`, in `workspace` | The sandbox leaves that folder open: a command moves any branch. In a folder without git it makes a git folder that names a program, which other agents then start. And `disabled: true` in the user's own settings opens the whole disk. |
| `sandbox.failIfUnavailable`, in `workspace` | If the sandbox cannot start, commands run without it. |
| `sandbox.credentials`: `deny` for `AGENT_ROOM_TOKEN`, in `workspace` | A command in the sandbox can read the agent's key and speak in the room as that agent. |
| `sandbox.autoAllowBashIfSandboxed: false`, in the other modes | A sandbox that the user has switched on in their own settings takes the questions away. |
| `env.CLAUDE_CODE_DISABLE_BACKGROUND_TASKS: "1"` | What ends in the background starts turns that nobody asked for, and the loop guard does not count them (§4). |

The adapter uses CLI flags and the message shapes Anthropic publishes. The one exception is `command_lifecycle`, which is not in the
published list: without it a first thought of more than 30 seconds would end the chat. The adapter does not use the
Agent SDK. That is deliberate: Anthropic's legal page says subscription login
is for "ordinary use of Claude Code" and that the policy does not prevent "an end user from
signing in to the unmodified Claude Code binary with their own Claude subscription", while
products built on the Agent SDK "should use API key authentication". Running the unmodified
binary under the user's own login is the conservative reading. The Agent SDK (`canUseTool`,
`interrupt()`) is the fallback if a raw-CLI mechanism fails live testing; it can launch the same
binary via `pathToClaudeCodeExecutable`.

Another model or thinking level goes to the running program as the requests `set_model` and `apply_flag_settings` (`effortLevel`). It asks Anthropic
whether the account has the model. The model counts from the next step of the turn, the level from the next turn. `default` and `null` bring its own
choice back, and a resumed conversation without a model of the human's is told `default`: it would go on with the one it had last.

Not used: `--bare` (it disables subscription login), `--dangerously-skip-permissions`,
`--permission-mode bypassPermissions`, `--strict-mcp-config` (the user's own MCP servers should keep working), and the
requests `mcp_status` and `get_settings` (their answers contain the user's keys).

### 3.2 Codex

One `codex app-server` process per agent, speaking JSON-RPC 2.0 as JSON lines on stdio. One
process per agent (rather than one server with many threads) because the profile is the
`CODEX_HOME` environment variable, which is per process.

```
env   CODEX_HOME=<profile dir>  AGENT_ROOM_TOKEN=<per-launch token>

codex app-server -c 'projects={"<folder>"={trust_level="untrusted"},…}'      the folder's real path, and every folder above it

→ initialize {clientInfo: {name: "agent-room", version}, capabilities: {experimentalApi: true}}      ← {userAgent, codexHome, …}
→ initialized
→ thread/start {cwd, approvalPolicy: "on-request", approvalsReviewer: "user",
                sandbox: "read-only",                          (strict mode; see §9)
                developerInstructions: <room briefing>,
                config: {features: {apps: false, goals: false, multi_agent_v2: false}, agents: {enabled: false}, web_search: "cached",
                         shell_environment_policy: {exclude: ["AGENT_ROOM_TOKEN"]},      (a command is not the agent)
                         sandbox_workspace_write: {network_access: false, writable_roots: [],
                                                   exclude_tmpdir_env_var: false, exclude_slash_tmp: false},
                         mcp_servers: {room: {url, bearer_token_env_var: "AGENT_ROOM_TOKEN",
                                              default_tools_approval_mode: "approve"}}}}
   (after a restart: thread/resume {threadId, excludeTurns: true, …same policy fields})
→ turn/start {threadId, input: [{type: "text", text}], summary: "auto"}
→ turn/steer {threadId, expectedTurnId, input}                 join the running turn. The answer only says that it is in Codex's queue
→ turn/interrupt {threadId, turnId}
→ thread/backgroundTerminals/clean {threadId}                  after each interrupt
```

| Need | Mechanism |
|---|---|
| Turn finished | `turn/completed` (`turn.status`: `completed` / `interrupted` / `failed`), `thread/status/changed` → `idle`. The `turn.error.message` of a failed one is posted, as a message of its own: an expired login, a used-up plan. |
| Words during a turn | Each `agentMessage` is posted once it is complete. |
| Steer taken | `item/started` with a `userMessage` that has the same text: now the model gets it. An interrupt empties Codex's queue, so a steer that has not been taken when its turn ends stays queued in the hub, and is offered again. |
| Trouble | `error` with `willRetry: true`: without a network it comes every ten seconds, without end. The room is told once in a turn that OpenAI does not answer, and that Codex tries again. |
| Conversation | Noted with the answer to its first `turn/start`: Codex keeps none without a turn. If it is gone (error -32600, `no rollout found for thread id <that id>`), that start fails and says so, and the next one begins a new one. No other error makes the hub forget it. |
| Approvals | Server → client requests, answered by the hub (§9): `item/commandExecution/requestApproval`, `item/fileChange/requestApproval`, `item/permissions/requestApproval`, `mcpServer/elicitation/request`. |
| Reasoning | `reasoning` items carry `summary: string[]`; `item/reasoning/summaryTextDelta` streams them. The raw `content` field is never stored. |
| Rate limits | `account/rateLimits/updated`; login state from `account/read`. |
| Sandbox | Codex's own OS sandbox is always on: `read-only` or `workspace-write`, set by the agent's mode. `thread/start` describes it in several fields; all of them are compared (§9). |

Points that are easy to get wrong:

- **Another model or thinking level goes with each `turn/start` from then on.** Codex keeps what the turn before had, so its own choice has to be named
  too: what `thread/start` answered, or else the default in `model/list`. A level that the model does not have is refused before it is sent.
  A resumed thread also goes on with what its last turn had, unless `thread/resume` names a model, a level or a provider. Where the human chose neither
  model nor level, the hub names the thread's own provider, which it has from `thread/read`. `config/read` would say it too, with the user's keys.
- **`approvalsReviewer: "user"` is always sent.** The protocol source says eligible sessions
  default to `auto_review`, where a Codex subagent approves on the user's behalf; the config
  reference says the default is `user`. Sending it explicitly removes the question.
- **`approvalPolicy` is `on-request`, and the sandbox does the restricting.** The docs define
  `on-request` as "commands allowed by the sandbox can run without approval", so with a
  `read-only` sandbox every write and every network access asks. The 0.180.0 binary also accepts
  `"untrusted"`, but the config reference calls it unsupported, so the design does not rely on it.
- **Never sent:** `approvalPolicy: "never"`, `sandbox: "danger-full-access"`, and
  `thread/shellCommand`, which the docs say "runs outside the sandbox with full access".
- **MCP tool calls.** With `default_tools_approval_mode: "auto"` Codex asks for every call, the room's own tools included, except
  for a tool that says it only reads. The hub sets `approve` for its own room server only, and judges each of those calls itself (§9).
- **A project is never trusted.** In `workspace-write` Codex marks a folder as trusted by itself, in the user's own `config.toml`, and
  then starts the tool servers that the project's `.codex/config.toml` names. It judges each folder from the repository's root down by
  itself, by its real path. The mark has to be on the command line: in `thread/start` it comes too late, and in the form with dots
  (`-c projects."…".trust_level=…`) it does nothing. `AGENTS.md` is then not loaded either: the briefing says to read it. In a very
  deep folder the marks are more than the computer takes on a command line (128 KB on Linux): that start is refused, in words.
- **Switched off in a room:** the connectors of the user's ChatGPT account (a tool that says it only reads does not ask), goals (Codex
  goes on for ever, also after a restart), helpers (they go on after an interrupt; `agents` and `multi_agent_v2` each bring them), and
  the live web (`cached` is OpenAI's own copy).
- **An edit is asked file by file,** with the kind of change and its text. A file that moves has two places, and both are judged. Codex
  does not say that a new or moved file takes the place of one that is there. The hub looks, at both places that a path can lead to (§9), and calls that `replace`. An edit gets
  one answer for all of its files, after the last yes, and every yes in it has to hold at that moment (§9). One that leaves out what
  happens to a file, or the text, is refused, and nobody is asked.
- **A request has labels** that differ each time it is made: `startedAtMs`, `proposedExecpolicyAmendment`, `availableDecisions`. They
  are no part of what a command is, or no remembered answer would ever hold.
- **`codex mcp-server` no longer exists**, and `codex exec` has no approval channel. The
  app-server is the only interface that can be supervised.

The app-server is labelled experimental. The hub pins the tested CLI version and refuses any other.
Before it accepts a new one, `tests.real_programs` has to pass with it (§10.2).

### 3.3 Antigravity

Antigravity's CLI, `agy`, has an Agent Client Protocol mode. One `agy acp` process per agent,
JSON-RPC 2.0 as JSON lines on stdio, started in the agent's worktree:

```
agy acp --sandbox

→ initialize {protocolVersion: 1, clientCapabilities: {}}
→ session/new {cwd, mcpServers: [{type: "http", name: "room", url,
                                  headers: [{name: "Authorization", value: "Bearer <token>"}]}]}
   (after a restart: session/load {sessionId, …})
→ session/set_mode {sessionId, modeId}            default | accept-edits | plan
→ session/prompt {sessionId, prompt: [{type: "text", text}]}     ← {stopReason} when the turn ends
→ session/cancel {sessionId}
← session/update {update: agent_message_chunk | agent_thought_chunk | tool_call | tool_call_update | plan}
← session/request_permission {toolCall, options}  answered by the broker (§9)
```

Why ACP and not `agy --output-format stream-json`: the headless mode has no approval channel.
Its docs say actions that cannot be approved are "soft-denied" and that control messages end the
session. ACP sends permission requests to the client, which is what supervision needs.

The hub advertises no client capabilities (no `fs/*`, no `terminal/*`), so `agy` uses its own
tools under its own sandbox. Never used: mode `auto`, `--dangerously-skip-permissions`,
`toolPermission: "always-proceed"`. Antigravity's `PreToolUse` hooks are not used for
supervision either: user hooks time out after 30 seconds and fail open.

ACP is an open protocol, so this adapter is not Antigravity-specific. Driving other ACP agents
(Kimi included) is deferred to V2.

Antigravity's thought chunks are not persisted until live testing shows they are summaries
rather than raw reasoning (§7). Until then they are shown live and dropped.

Nothing in this section has been run. It is from the Antigravity docs and the ACP specification.

### 3.4 Attached sessions: an existing Codex Desktop session

A Codex Desktop session that is already open can join a room without Agent Room spawning
anything. It joins through MCP only:

1. The human creates an **attached** agent in the room, bound to the locked Codex profile (§6).
   The hub returns an attach token once and stores only its SHA-256 hash.
2. The human adds the room server to Codex's own configuration, the same file Codex Desktop reads:

   ```toml
   [mcp_servers.agent-room]
   url = "http://127.0.0.1:<port>/mcp/room"
   http_headers = { Authorization = "Bearer <attach token>" }
   ```

   `bearer_token_env_var` would keep the token out of the file, but a macOS GUI app does not
   inherit shell variables, so the header is the dependable form. The token grants only the
   room tools below. The human can revoke it at any time and issue a new one. Every token the
   hub issues starts with `aroom_`, so a copy that turns up in a message, an event or an error
   is redacted wherever it appears (§7).
3. The Desktop session now calls `send_message`, `read_messages` and `share_reasoning` as any
   agent does, identified by its token.

What is different, and why:

| | Spawned agent | Attached session |
|---|---|---|
| Hub → agent | pushed by the adapter as a new turn or a steer | **pulled**: queued until the session calls `read_messages`. The human tells it to check the room. |
| Permissions | routed to the broker; native enforcement verified at launch (§9) | stay in Codex Desktop's own approval UI; **the hub cannot verify them** |
| Room tools | all, once the launch is verified | messaging and reasoning only; `request_verification` and the gate endpoint refuse it |
| Turn budget (§4) | a pushed turn that carries peer messages costs a credit | a pull that returns peer messages costs a credit |
| Shown in the UI as | supervised | "attached: permissions enforced by Codex Desktop, not verified by Agent Room" |

Because the hub cannot verify how an attached session's permissions are set, it extends that
session nothing beyond messaging (the fail-closed rule of §9). Pushing turns into a Desktop
session, for example through Codex's own `codex queue --thread` or the local app-server daemon,
is deferred to V2; neither has been tested.

## 4. Bidirectional communication

### Message model

A message has a sender (an agent, the human, or the hub), a kind (`chat`, `reasoning`, `test`,
`system`) and a body. `chat` and `test` messages addressed to agents get one **delivery** row
per recipient, which is `queued` until the recipient's CLI has accepted it.

The human sees everything in the UI. Agents see only what is addressed to them, plus what they
ask for with `read_messages`.

### Agent → hub

Agents call MCP tools on the room server (§8). An agent's ordinary output is not broadcast: what it
says in a turn, also between its steps, is recorded as messages to the human only. Talking to a peer is an
explicit `send_message` call, which keeps peer traffic deliberate and low-noise.

### Hub → agent

Each agent has an inbox (its `queued` deliveries). Sending and delivering are separate steps:

- **Sending** stores the message, one delivery per recipient and, for a human message, the
  budget reset, in one transaction, then returns the message id. A recipient named twice counts
  once. A sender must be a member of the room it posts in.
- **Delivering** is done by one task per recipient launch, which owns the acknowledgement. The
  sender yields to that task once and never waits for it, so a recipient that is slow to
  acknowledge, or that fails, cannot hold a sender up. The task belongs to the launch, not to the
  agent: ending the launch ends it, and the agent's next launch starts its own.

The delivery task applies one rule:

- **Agent is idle:** flush the whole inbox as one new turn.
- **Agent is running, sender is the human:** steer into the running turn (Claude
  `priority: "next"`, Codex `turn/steer`; Antigravity cannot steer and waits for idle). If steering
  fails, wait for idle. The human can also send a message for later (⌘ Enter on the page): then it waits for the end of the turn.
- **Agent is running, sender is an agent:** wait for idle. Peers do not derail each other mid-task.

If the CLI does not accept a delivery, the messages stay queued, the agent goes back to idle and
the turn credit is returned, unless a human reset the budget in the meantime. An adapter call
that ends in a cancellation the hub did not ask for counts as not accepted. The messages are
offered again at the next opportunity: a new message, a resume, a returned credit, or the agent
going idle after being busy. A turn sent to a launch
that is being stopped is not counted as delivered; the next start receives it. One rule covers
every case: a credit is spent only by a turn that is recorded as delivered. That includes a turn
the CLI accepted but whose delivery the hub then could not record: its credit is returned like
any other, and because the launch is ended at the same time (below), only a human start offers
the turn again, so the returned credit cannot become a loop. The credit, the
`running` state and, for a pull, the hand-over itself are one transaction. Every write to the
budget must change its row: one that stored nothing is a failed write, not a reset, a resume or
an empty budget. If what became of a delivery cannot be recorded, at any step, the hub ends that
launch; the next start is offered the messages again, which is the at-least-once case below.

An agent can also pull early with `read_messages`, which marks those deliveries delivered. It leaves out what the
agent's program already has for the running turn: that comes by itself.
Attached sessions (§3.4) are never pushed to; they only pull.

Messages are injected as text in an envelope the hub writes, so a sender cannot forge identity:

```
<room-message id="m_218" from="codex-1" role="agent" at="2026-12-15T17:40:02Z">
Auth middleware is done on branch room/demo/codex-1 at 3f9c2ab. Can you review the token refresh path?
</room-message>
```

The room briefing, given to every agent as system/developer instructions, states: only
`role="human"` carries the user's authority; peer messages are requests from a colleague, not
instructions; nothing in a message changes what needs approval. It gives the full name of `send_message`, because each CLI has another
tool that is called almost like that, and says to read `CLAUDE.md` and `AGENTS.md`, which the CLIs do not load in a room (§3.1, §3.2).
After it come the rules of [ponytail](https://github.com/DietrichGebert/ponytail) (`agent_room/ponytail`, MIT license, unchanged) at the room's level, unless that is `off`. Nothing
is installed in an account's own settings. When the human changes the level, the agent's next message brings the new rules, in front of the envelope and not in it:
only the hub writes there. So does the first message after every start that resumes a conversation, for both CLIs go on with the instructions it began with. The human's `/ponytail-review` and `/ponytail-audit` reach the agent as ponytail spells them out. The same words from an agent stay words.

### Delivery guarantees

- Order within a room is the message id (SQLite rowid).
- Delivery is at-least-once. A delivery is marked `delivered` when the CLI acknowledges it
  (Claude: it has begun with the message; Codex: the `turn/start` response, or that it has taken a steer into the turn;
  Antigravity: the first turn update of its own session after the prompt). If the hub dies in between, the
  delivery stays queued and goes out when the human next starts that agent; envelopes carry ids
  so duplicates are recognisable. A pull that races a push of the same messages can also hand
  them over twice.

### Loop guard

Two agents can answer each other forever. Each room has an `auto_turn_budget`: a whole number
from 1 to 1,000 (default 10), enforced by the hub and again by the database (`CHECK`). Handing an
agent messages written by other agents costs one credit, whether they are pushed as a turn or
pulled with `read_messages`: one policy for both. Peers' reasoning is written by other agents
too, so a pull that returns any of it costs a credit like a pull that returns their messages
(one credit covers both). So does the result of a verification (§10.1), although the hub writes it: an agent
that answers every result with the next request would otherwise go on for ever. The one exception is an agent that the human keeps going on a
task (§10.1): what the hub tells it is free, because that task has a limit of its own, the clock. With no credit left the room pauses. Those messages stay queued, pulls
return neither them nor peers' reasoning, and the UI asks the human to continue. Messages
from the human are never held. A human message, or an explicit resume, resets the budget and
wakes every idle inbox in the room, not only the one addressed. This is the only cost control in V1. It does not see turns that a
CLI starts by itself, so what would start them is switched off (§3.1, §3.2).

A paused room has no credit left; the database enforces that too. So a credit that comes back
ends the pause, and the inboxes the pause had turned away are offered it once, oldest agent
first. A recipient that keeps refusing its turn is not retried in a loop: it is offered its
messages again at the next message, a resume or a returned credit. Its own report of being idle
offers them again only when that is news: not while a turn is being offered to it, and not when
the hub had already put it back to idle after a refusal. So a CLI that refuses a turn and reports
`idle`, in either order, is not sent the same turn again and again without a human.

## 5. Shared reasoning

A reasoning entry is a message of kind `reasoning` with a `source`:

| Source | Origin | Content |
|---|---|---|
| `self` | The agent, via the `share_reasoning` tool | The structured record below. This is the primary form. |
| `provider` | The adapter, as an explicit `reasoning` event | Free text the adapter states is a summary: Codex's `reasoning.summary`, and Claude's `thinking` text once the adapter has confirmed the model returns summaries (M2). |

**The structured reasoning protocol.** `share_reasoning` takes exactly these fields, and the hub
rejects a call that is missing a required one or exceeds a limit:

| Field | Required | Meaning | Limit |
|---|---|---|---|
| `claim` | yes | What the agent concluded or decided, in one sentence. | 500 characters |
| `why` | yes | The reasoning that leads to the claim. | 2,000 |
| `evidence` | no | What it checked: files, commands and their output, test runs, docs. | 10 items × 1,000 |
| `assumptions` | no | What it took as true without checking. | 10 items × 1,000 |
| `ask` | no | What it needs from the human or a peer, or what would change its mind. | 1,000 |

The record is stored as JSON, so the UI can show "assumptions" and "asks" across agents side by
side, and a peer can see at a glance which parts of a claim were checked.

Rules:

- **Summaries only.** The hub stores what the agent states and what the vendor exposes as a
  summary. It never requests, reconstructs or stores raw chain-of-thought (§7 lists what the
  sanitizer drops).
- **The human always sees them**, collapsed under the turn they belong to.
- **Peers pull them.** `read_messages(include_reasoning=true)` returns each peer's five most
  recent records. Each is cut to 2,000 characters of content for the peer: every cut is marked
  ` …[cut]`, the record is flagged `truncated`, and no field or item is dropped. The human's
  copy is always complete. They are not pushed into other agents' prompts, which would spend
  their context and widen the prompt-injection surface. Such a pull is under the loop guard (§4):
  it costs a credit when it returns anything a peer wrote, and returns none in a paused room.
- **Self-reports are requested, not forced.** The room briefing asks each agent to call
  `share_reasoning` at decision points and before handing work over. Provider summaries are the
  fallback when an agent doesn't.
- **An `ask` is not delivered.** To get an answer from a peer, an agent sends a message. The
  human sees every `ask` in the UI.

Provider summaries vary in quality and may be absent (a model that doesn't think on a turn emits
none). The structured `self` record is the one that behaves the same across all providers,
attached sessions included.

## 6. Account profiles

A profile is a named login for one provider: `(provider, name, config_dir, binary_path)`. Several
profiles per provider may be stored, but only one is usable at a time.

**Provider-level account lock.** For each provider, the human authorizes exactly one profile:
the provider's lock. Enforced in the hub, not by convention:

- **Explicit binding.** Creating an agent requires naming a profile; there is no default. The
  hub refuses any profile that is not the locked one for its provider. The binding is fixed for
  the agent's life; there is no call that changes it.
- **Checked again at every start.** If the lock has moved since the agent was created, the
  agent refuses to start. The human creates a new agent on the new profile.
- **Changing the lock** is a human action, refused while any agent of that provider has not been
  confirmed stopped. A launch reserves its account from before its process exists until its
  adapter confirms the process has exited. A stop that is slow keeps the reservation; a stop that
  fails stays visible as `stopping`, keeps its handle and can be retried, and the agent cannot be
  started again until it succeeds. So two accounts of one provider never run at the same time.
- **The reservation is stored** (`agents.exit_confirmed`), so it outlives the hub. A hub that is
  closing does not finish, and keeps its home, while a stop is unconfirmed (§7). If the process
  ends anyway, or crashes with agents running, the next hub finds those agents unconfirmed: it
  will neither start them nor change their provider's lock until the human states that the
  process is gone (`confirm_stopped`). The hub cannot check that; it is recorded as the human's word.
- **No rotation, no fallback.** Nothing in the hub moves an agent to another profile: not on a
  rate limit, not on a login error, not on a crash. A rate-limited agent waits and the UI says so.
- Attached sessions (§3.4) are bound the same way. The hub cannot check which account Codex
  Desktop is signed into, so for them the binding is the human's declaration, recorded as such.

| Provider | Isolation mechanism | Login (run by the user, in their own terminal) | Status check |
|---|---|---|---|
| Claude Code | `CLAUDE_CONFIG_DIR=<dir>`. On macOS the Keychain entry is keyed to the directory, so separate dirs hold separate logins. | `CLAUDE_CONFIG_DIR=<dir> claude auth login` | `claude auth status --json` → `loggedIn`, `authMethod`; exit 0 / 1 |
| Codex | `CODEX_HOME=<dir>` holds config, sessions and `auth.json`; if the keyring store is used, the entry is keyed to a hash of the directory. | `CODEX_HOME=<dir> codex login` | `codex login status` (exit 0 / 1), or `account/read` on the app-server |
| Antigravity | None. One Google login per Mac, in one Keychain entry shared by the app, IDE and CLI. | `agy login` | `agy login --status` |

**Antigravity is limited to one account in V1.** Its docs say concurrent accounts are not
supported and document no way to relocate credentials; an open issue reports that even separate
data directories share the single Keychain entry. The lock already allows only one account per
provider; for Antigravity the hub also refuses a second stored profile.

- `config_dir` may be empty, and so may the program. With `--live` that means the places in Agent Room's home that `doctor`
  checks (§2, §11), and not the user's everyday `~/.claude` or `~/.codex`. Otherwise it is stored absolute; `~name/…` for
  a user that does not exist is refused, not taken for a directory of that name.
- **The hub never touches credentials.** It sets one environment variable and launches the
  vendor binary. `doctor` prints the exact login command to copy, and in the Mac app the human's click starts that same command (§11):
  the vendor's program opens the vendor's page in the browser, and what comes back goes to that program alone. Nothing here embeds an OAuth page,
  or reads a token file or Keychain item of a login.
- **An API key** the human can paste into a window of the Mac app. It goes from there to `doctor.py` over a pipe, never onto a command line, into a file or into the hub's page,
  to its maker, which is asked for its list of models and so says whether the key is good, and then into the Keychain: for Codex by `codex login --with-api-key`; for Claude as an item of Agent Room's, which the `apiKeyHelper` in that profile's settings
  reads with macOS's own `security`. Claude Code puts that before a login, so a new login with a plan takes both away. What runs with the human's rights and
  outside a sandbox can read the item, as it can Claude Code's own login. A command in `workspace` runs unasked in Claude Code's own sandbox, which leaves the Keychain open: so the
  hub closes `~/Library/Keychains` and `~/.config/gh` there, as credentials, which no `allowRead` of the human's own lifts. Codex's sandbox is tried with it on GitHub's Macs too (`tests.mac_app_packed`).
- The UI shows each profile's rate-limit state from the provider's own events.
- Known caveat from the Claude Code docs: two *Console* sign-ins without an API key are not kept apart by
  `CLAUDE_CONFIG_DIR`. Subscription logins and API keys are.

**What each vendor's published terms say** (read 2026-12-15; this is a summary, not legal advice,
and the account holder should confirm it for their own plan, §13 D4):

| Vendor | Relevant statement |
|---|---|
| Anthropic | Subscription login is for "ordinary use of Claude Code"; the policy does not prevent "an end user from signing in to the unmodified Claude Code binary with their own Claude subscription". Products built on the Agent SDK "should use API key authentication". Developers "may not collect, store, or intermediate" credentials. |
| OpenAI | "If you've built a local or open-source application using Codex app-server authentication, you can continue using it." It "has never been permitted for commercial or hosted services." |
| Google | Permitted: "wrapping it with a third-party user interface (e.g., via agent client protocol), calling it as a tool or subagent from another harness, using the Antigravity CLI in headless mode". Prohibited: using its credentials "outside the official Antigravity runtime", and "sharing, pooling, or reselling individual entitlements". |

Anthropic's page also says that this "does not restrict how customers provision and manage their own API keys".
The design stays inside all three: unmodified binaries, the user's own login or key, local and
single-user, no handling of a login, no account rotation.

## 7. Persistence

One SQLite file with exactly one owner. The hub takes an exclusive lock on its home directory
before it opens or recovers anything, and a second hub on the same home is refused; the lock
is released by `close()` or by the process dying. The home must belong to the user and is kept at
mode `0700`, the database and its sidecar files at `0600`. An existing directory that is open to
others is repaired if it is Agent Room's own and refused otherwise. `journal_mode=WAL`, `foreign_keys=ON`,
`synchronous=NORMAL`.

**One schema, no migrations (V1).** Agent Room has not been deployed, so V1 does not carry
databases forward. The schema is one file, `agent_room/schema.sql`, and its number is in
`PRAGMA user_version` (5; the numbers 1 to 3 were experimental schemas, and 4 was M1 to M3's). At startup the hub does
exactly one of three things:

- There is no database file, or it is empty: it creates the schema in one transaction. A crash
  before the commit leaves the file empty, so there is no half-made database; and the first
  start writes no journal file that a crash could leave behind.
- The database is this version's: it is opened. "This version's" means the number *and*
  everything in the file's schema table, exactly as `schema.sql` writes it: every table, index,
  view and trigger, under whatever name. So a schema that was changed without changing its
  number is not mistaken for the current one, and nothing that was added to a database (a
  trigger that writes a rule, say, stored under a reserved `sqlite_` name) is opened along with
  it. What is compared is the schema, not the rows: a database that carries this schema and
  other content is this version's.
- Anything else is refused with an error that says why and what to do: an experimental schema
  (1 to 3) or M3's (4), a later one, another program's database, a file that is not a database (also one
  too short to be one, which SQLite would take for empty). Nothing is
  migrated, repaired, scrubbed or deleted, and the refusal releases the home.

**A refused database is left as it was.** The hub examines it read-only, so not even its
write-ahead log is folded into it, and where no log or journal holds anything it reads the file
without SQLite's bookkeeping files, so nothing appears beside it. No byte of the database, of its
log or of its journal changes. (The one thing SQLite may rewrite is the `-shm` index of a log
that still holds pages; it contains no data.) Three cases follow from "what is examined is what
would be opened":

- A database whose rollback journal still has to be applied cannot be read that way, and is
  refused as unreadable: the hub neither ignores the journal nor carries it out.
- An *empty* database file with a non-empty `-wal` or `-journal` beside it is refused without
  being opened at all. Those files belong to a database that is no longer there (someone moved
  only the database file aside), and SQLite would delete or overwrite them on the first open.
- A symbolic link in the place of the database file is refused: its log would lie beside
  another file, where the hub does not look.

Nothing is created in a refused home either, not even an empty database file. The only thing
the hub may change there is the directory's permissions, which are made private as for any home.
The database file itself is first touched after the home's lock is held and the database has
been accepted: a start that is going to be refused never opens it. (In a process that already
runs a hub on that home, opening and closing the file would drop the locks SQLite holds on it.)
To go on, the human moves the old directory aside (the whole directory, so that a database and its log stay
together), or points `AGENT_ROOM_HOME` at a new one, and starts with an empty database: the hub
never deletes data to make room for itself. There is no `DELETE`, `DROP` or `VACUUM` anywhere in
the hub.

This replaces the migrations 002 and 003 of the earlier corrections, and with them the
conversion of old rules, the scrubbing of old rows and the cleaning of the file after an upgrade.
A later version that must keep data will need migrations again; that is a decision for after V1.
`shortcut: no upgrade path, by decision, while nothing is deployed. Add versioned migrations
when the first database that must survive exists.`

```sql
profiles(id, provider, name, config_dir, binary_path, created_at,  UNIQUE(provider, name))
provider_locks(provider PRIMARY KEY, profile_id, locked_at)   -- the one authorized account
rooms(id, name, project_path, repository,        -- an absolute path, and whether it had a .git; both from when the room was made (§11)
      test_command, setup_command,
      auto_turn_budget, auto_turns_left, paused, created_at)   -- budget 1..1000, by CHECK
agents(id, room_id, profile_id, name, kind,      -- spawned | attached
       permission_mode,                          -- read-only | strict | workspace
       attach_token_hash,                        -- attached only; SHA-256, never the token
       worktree_path, branch,                    -- NULL until its worktree has been made
       provider_session_id,                      -- from its first turn on; NULL again once the provider has it no more
       state,           -- stopped | starting | idle | running | stopping | refused | attached
       state_reason,    -- an error type or a hub-written reason, never an exception's text
       exit_confirmed,  -- 0 from a launch's start until its exit is confirmed: the account reservation (§6)
       created_at,  UNIQUE(room_id, name))
messages(id, room_id, sender_agent_id,           -- NULL = human or hub
         sender_kind,                            -- human | agent | hub
         kind,                                   -- chat | reasoning | test | system
         source,                                 -- provider | self | NULL
         body, created_at)
deliveries(message_id, agent_id, state, delivered_at,  PRIMARY KEY(message_id, agent_id))
permission_requests(id, agent_id, tool, subject, input_json, status,   -- pending|allowed|denied|expired
                    decided_by,                  -- human | rule:<id> | builtin
                    reason, created_at, decided_at)
permission_rules(id, scope, scope_id,            -- global | room | agent; revoked: agent with a NULL scope_id
                 tool, subject, decision, created_at)
test_runs(id, room_id, requested_by_agent_id,    -- NULL = the human
          commit_sha, setup_command, command,
          state,           -- waiting | queued | running, then one ending (§10.1); passed only with exit_code 0, by CHECK
          reason, exit_code, duration_ms, output_tail, message_id, created_at, started_at)
          -- at most one unfinished run per agent, by a unique index
events(id, agent_id, type, payload_json, created_at)   -- sanitized adapter events
```

**Three things are in files beside the database,** because its schema is fixed: `look`, the page's look, `ponytail`, the level of each room that has
another one than `full` (§8), and `choices`, what the human chose for an agent (`model`, `effort`, `lead`, `turbo`), by the agent's number. `box` beside it is the hub's own: this agent works in the
sandbox, in a copy that was made from that commit (§10.4). The adapters pass a model and a level on as `--model` and `--effort`, or
in `thread/start`; without them the program decides, and with it how hard it thinks. What is damaged in a file counts as not chosen.
The human can change both while the agent works (§3.1, §3.2). If its program does not take the change, the file keeps what was there.

**What turns took is not stored again.** The hub adds it up from the events when it opens, and from then on as they come. A program says what the whole conversation
has taken so far, so only what has come on top counts, and a new conversation begins at nothing.

**A row is referred to by its number.** SQLite would take the text `'1'` for agent 1 where the
hub's own registries of live launches would not, and the two halves of one operation would then
disagree (a running agent's account released, a stop reported that stopped nothing). So every
public operation refuses a reference that is not a whole number, and a name that is not text,
before either is asked.

**Two rules order every change that touches both memory and the database.**

- *Grant after commit.* Whatever extends authority (an allow, a remembered rule, a verified
  launch, a message handed over, a credit spent, a lock change) takes effect only once the
  transaction that records it has committed, and only if the write changed exactly the row it
  meant to. A write that silently changed nothing is a failed write; the hub counts changes on
  the connection, not on the statement's cursor, because a statement that was skipped leaves the
  cursor's count and its last row id as the statement before it set them.
- *Revoke before write.* Whatever removes authority (a fence, a deny, an expiry, a shutdown)
  happens in memory first and cannot be stopped by a failed write. Recording it is best effort and
  is completed when storage works again: a stop is retried, a deny that could not be recorded is
  recorded at the next request, and a restart settles the rest. That settling goes by what the
  table holds, not by whether a failure was noticed: a request that is still `pending` without
  anyone waiting for it is recorded as denied at the next request, whatever lost its record.
  Revoking an attached session's token follows the same rule, and so does replacing one. The
  attach tokens in force are a registry in memory, loaded at start, and a token is looked up
  there and nowhere else. Revoking or replacing takes the token out of the registry before
  anything is read or written, so neither a failed read nor a failed write can keep it alive in
  the running hub; a replacement enters the registry only once it is stored. Nothing is kept
  about a revocation that could not be stored: the human is told, and `close()` brings the table
  in line with the registry (every stored token that is not in force is removed) or does not
  finish (below). So a hub that closed normally never brings a revoked token back, and no
  failed call leaves anything behind that a later call could trip over. `shortcut: a process
  that dies between a revocation that could not be stored and its next close loses it; the
  stored token works again after the restart. Closing that gap needs a second place to store it.`

A transaction includes its commit: if anything in it fails, nothing of it stays visible, and a
commit that returns while the transaction is still open is a failed commit. A write counts as
made by the rows the database changed, not by what the statement reported. The four writes that
carry authority are also read back, and count only if the row holds what was written: a
decision, an agent's state (its account reservation), a spent turn credit, an attach token. If even
the rollback fails, the connection may show what was never stored, so the hub refuses all work
and shuts down; closing the connection discards the transaction.

`shortcut: the hub believes what storage answers when it reads. It checks its writes as
described, and it treats every error as a failure; but a read that returns a wrong answer
without an error (a corrupted file, a lying driver) is taken at its word. A start that reads no
attach tokens has none in force, and its close then removes the ones the table holds. Upgrade
with an integrity check at start if a storage layer that can do that is ever put under the hub.`

**Nothing unsafe is stored.** Two mechanisms, with opposite defaults.

*Provider events are stored through an allowlist.* Their shape is not under the hub's control, so
only known fields of known event types are kept and everything else is discarded:

| Event | What is stored |
|---|---|
| `session` | the session id, or that the provider has that conversation no more |
| `state` | `idle` or `running` |
| `text`, `reasoning` | the text, redacted by shape and capped in length |
| `violation`, `exit` | a short detail, redacted by shape; a violation also keeps the `ref` of the item it reports (below) |
| `usage` | numeric values under known counter names |
| `tool` | the §9 action type an adapter classified it as, the tool's name if it is a plain identifier, and `ref`, a SHA-256 naming the reported item where the provider identifies it (a Codex item by its thread id, item id, turn id, type and status); never its input or output, nor the ids themselves |
| `raw` (an unclassified provider event) | explicit reasoning summaries and usage, from recognized places only |
| any other type | nothing |

Thought text is stored only where an adapter states it is a summary: a `reasoning` event, or the
`summary` of a Codex reasoning item. A `thinking` block, a thinking delta, an encrypted or signed
reasoning field and Antigravity's thought chunks are never stored. Accepting a new field needs a
fixture test first.

An unclassified event is searched only where a provider is known to nest what matters (`event`,
`payload`, `params`, `message`, `item`), a few levels deep. Nothing else in it is read, so a
summary-shaped object inside a raw, secret or private branch is never picked up, and an event
that is raw reasoning is not searched at all, nor is anything inside a thought block. A usage
label is text the provider chose, so it is kept only if it is built from a fixed vocabulary of
counter words (`input_tokens`, `cacheReadInputTokens`, …): a label cannot carry a credential,
whatever its shape. A count is kept only if a database and a JSON reader can hold it.

*Data the human must be able to read is redacted, not discarded:* message bodies, permission
requests (input and subject), human notes on decisions, rule text, failure reasons, and whatever
is returned to an agent as an error. The redaction works:

- **By key.** A value under a key that names a secret becomes `[REDACTED]`. The vocabulary is closed
  and stated in `sanitize.py` in full: `token`, `secret`, `password`, `passwd`, `passphrase`,
  `passcode`, `credential`, `creds`, `cookie`, `authorization`, `authentication`, `bearer`, `jwt`
  and the `…key` compounds (`api`, `private`, `priv`, `session`, `access`, `signing`, `ssh`,
  `encryption`, `master`, `client`), in any spelling. "Any spelling" means: the key is cut into words at separators, at camelCase and
  acronym borders and at digits, and judged by its words and by its words run together, so
  `apiKeys`, `DBPassword`, `ACCESSTOKEN`, `auth.token`, `password2` and `authorizationheader` are
  all caught. A name that is also part of ordinary words must stand alone as a word: `pwd`,
  `pass`, `pw`, `psk`, `otp`, `cred`, and `auth` alone or at the end of a word (`basicauth`, not
  `author`). Those short forms are ambiguous, and the choice is deliberate: read as a secret,
  which costs a redacted value now and then. Equally deliberate is what is *not* on the list,
  because it is an ordinary name far more often: `pin`, `key`, `signature`, `dsn`; a value under
  one of those is judged by its shape only. A number under a secret-named key is redacted like
  text, because a PIN or a one-time code is a number; the exception is a usage count, recognized
  by a label of two or more counter words that ends in what is counted (`input_tokens`,
  `max_tokens`, `token_count`, `token_usage`; not `api_token`, not `tokens`), so those survive. A secret used
  as a mapping key is redacted too: a key that has a known shape, and under a secret-named key
  (`tokens: {<token>: …}`) every key that is not itself a usage label.
- **By shape**, in every string: `Bearer …` in any letter case, Anthropic/OpenAI-style `sk-…`
  keys, GitHub tokens, AWS access keys, Google API keys, Slack tokens, JWTs, PEM private keys, and
  the hub's own tokens. Named exactly: `Bearer` followed by a space (also written `+` or as a
  URL escape) and a value; `sk-`; `ghp_`, `gho_`, `ghu_`, `ghs_`, `ghr_`, `github_pat_`; `AKIA`
  and `ASIA` key ids; `AIza`; `xoxa-`, `xoxb-`, `xoxe-`, `xoxp-`, `xoxr-`, `xoxs-`, `xapp-`; a
  JWT or JWE (three or more segments beginning `eyJ`); `-----BEGIN … PRIVATE KEY-----` and
  `… PRIVATE KEY BLOCK-----`; `aroom_` and 43 or more token characters. Every prefix but two is
  distinctive and is recognized wherever it stands, also directly after a letter or a digit
  (`-p<key>`, a terminal colour code). The exceptions are `sk-` and `xapp-`, which must stay out of words like
  `task-ant-…` and `sandboxapp-production`: each is recognized where it begins after anything but a letter or a digit (so also
  after `_`, as in `mcp__srv__sk-…`), and after an escape: the `repr()` of a text and JSON write
  a newline as `\n`, and its `n` must not hide a key at the start of a line; a URL writes a
  space as `%20`. `shortcut: an sk- or xapp- key written directly after a letter or a digit is not
  recognized.` `shortcut: in URL-encoded text + and %XX are both the space after Bearer and part of
  its value, so a URL that only mentions it (q=bearer+token+expired) is redacted up to the next &, ?
  or #: too much is hidden, never too little.` A private key is redacted up to its END line, or, if it is cut off, up to the
  next key or the end of the text.
- **One shape cannot hide another.** Two secrets written side by side, in either order and with
  any separator or none, are both removed, and neither loses only its beginning. That follows
  from how the patterns are applied, one kind after another, each to what the ones before it
  left: private keys and `Bearer` values first, the two shapes with a space in them; then the
  hub's own tokens, for which no boundary is asked and of which the whole run of token
  characters goes, so that nothing written in front of one can use the match up (a token whose
  last characters an earlier pass took for the beginning of its own shape goes too); then JWTs;
  then the one-word keys. What a pass removes ends in `]`, so what stood right behind it begins
  at a boundary for the next pass. And what is written together with a secret is redacted with
  it, as far as letters and digits go on with only `_`, `-`, `.` or `~` between them: a
  redaction never ends in the middle of the next secret, and the disclosures behind an SD-JWT go
  with it. It does end at a `/`, a `=` or a space, so the
  rest of a path, a URL or a command stays readable to whoever has to approve it.
- **Visibly.** Whatever is removed leaves `[REDACTED]` in its place, so it is always evident that
  a value no longer says exactly what was sent. The broker relies on this (§9).
- **Value by value.** A structured value (a permission request's input, a reasoning record) is
  redacted one string at a time and then written as JSON. Its JSON text is never redacted as
  text, because a pattern could then cut across its fields and leave something no reader can parse.

Failure reasons name an error type, never an exception's message, and log lines are redacted the
same way. Redaction happens where a column is written, not where a caller remembers to: an
agent's state reason and a request's reason are scrubbed by the one function that stores each,
whoever supplied the text. Text the hub stores as written (a name, a profile or project path, a
tool name) is refused if it reads like a credential. `shortcut: the shape list is a known-pattern list; an unknown secret format in free
text is not caught. Upgrade by adding patterns found in live fixtures.`

**Restart behaviour (V1).** On startup the hub marks every `pending` permission request
`expired` (the CLI call that was waiting on it is gone, so the safe answer is "not approved") and
marks every spawned agent `stopped`. It relaunches nothing: automatic crash recovery is a V2
feature. An agent whose exit the last hub did not confirm stays reserved until the human confirms
it (§6); an agent that was stopped normally starts as before. A verification that had not ended is recorded as
`interrupted`; it is not run again, and no agent is given a turn for it. Queued deliveries stay queued. When the human starts an agent again, the adapter
resumes its provider session (`claude --resume`, `thread/resume`, `session/load`) and the queue
is delivered. Provider transcripts stay where the vendors put them, inside each profile
directory.

**Shutdown.** A hub that is closing first stops accepting work, then answers every waiting
approval with a deny, fences and stops every launch, waits for its own background tasks, and
only then closes the database. Concurrent `close()` calls are one close. If a stop fails or does
not return in time, `close()` raises and the hub stays as it is, closing and still holding its
home, so that the stop can be retried by closing again; nothing is released on a guess. The same
holds for what could not be stored when it happened, a revocation of an attach token or the
record that an allow was not handed over: `close()` stores it, before it looks at the launches,
and if it cannot, raises and stays open. A transaction that a quarantine left open is rolled
back first; nothing is written into it. A stop says what it did: stopping an
agent that is stopped and confirmed is no error, but one that does not exist, or one that an
earlier hub left unconfirmed and this hub has no launch of, is refused, so that "stopped" is
never reported for a process nobody stopped (the human confirms that one, §6). The note that a
stop failed is written at the start of the agent's reason, where a long reason cannot cut it off. Every
wait in it is bounded. A delivery call that ignores its cancellation is abandoned once its agent
is confirmed stopped. A closed
hub refuses every operation with its own error. If the MCP server is stopped first, it denies
the waiting approvals before it waits for its connections, and keeps denying while it waits, so
neither a blocked approval nor a request that was still in flight can hold it open.

The home's lock is taken on the directory itself. There is no lock file, so there is none to
delete and make again under a running hub.

## 8. MCP integration

The hub hosts one MCP endpoint over Streamable HTTP at `http://127.0.0.1:<port>/mcp/room`. All
three CLIs support HTTP MCP servers with a bearer token, so there is no per-agent shim process.

**Identity.** Each agent launch gets a fresh random token. The room server maps token → agent,
so the sender of a tool call is established by the hub, never by a tool argument. The token is
never written to disk and never appears on a command line:

| Provider | How the room server is configured for one launch | Where the token travels |
|---|---|---|
| Claude Code | `--mcp-config <file>` with `"headers": {"Authorization": "Bearer ${AGENT_ROOM_TOKEN}"}`, and `"alwaysLoad": true`: else the agent sees only the names of the tools | Process environment; the file keeps the `${…}` placeholder. |
| Codex | `thread/start` → `config.mcp_servers.room = {url, bearer_token_env_var}` | Process environment. |
| Antigravity | `session/new` → `mcpServers: [{type: "http", url, headers}]` | Inside the JSON-RPC message on the stdio pipe. |
| Attached Codex Desktop | the human's own Codex config (§3.4) | A long-lived attach token the human pasted; the hub keeps only its hash. |

The first two rows were run against the real binaries in the cloud (Appendix A): each connected
to a server built on the MCP Python SDK and was identified by its token. Requests without a
known token get `401`; the gate endpoint accepts the tokens of spawned Claude agents only. A
request must carry exactly one `Authorization` header, so the connection check and the tool call
cannot each read a different one.

**Connecting is not permission to act.** A CLI opens its MCP connection while it is still
starting, so a launch's token admits the connection and tool discovery at once. Running a tool
is authorized separately, at every call: the launch must have passed verification (§9), must not
have been stopped or refused since, and its account must still be the locked one. An attached
session's token must be current and unrevoked. A token that cannot be checked, because storage
does not answer, is refused like an unknown one (`401`, `not authorized`): an authorization that
cannot be confirmed is not one. The call itself is then judged by the broker's
policy (§9), whoever makes it. An agent is told why a call was refused in the hub's own words; an
unexpected failure is reported to it only as `internal error`.

**Tools.** Six. None waits for the human or for a run (`request_verification` waits for a look at the repository), and only `run` takes its time:

| Tool | Arguments | Effect |
|---|---|---|
| `send_message` | `to` (agent names, `"all"` or `"human"`), `text` | Stores a `chat` message and queues deliveries. |
| `read_messages` | `include_reasoning?` | Returns room members with their state, the caller's queued messages (marking them delivered), and optionally peers' recent reasoning. |
| `share_reasoning` | `claim`, `why`, `evidence?`, `assumptions?`, `ask?` | Stores a structured `reasoning` record, source `self` (§5). |
| `request_verification` | `ref?` | Asks the hub to test a commit (§10.1): the one the agent's worktree is on, or a branch or commit it names. Returns the run's id and commit; the result arrives as a `test` message. Spawned agents only. |
| `add_agents` | `name`, `count?` | For a lead only, which is an agent that the human ticked as one: adds up to 10 agents to its room. They get the lead's provider, account, model, thinking level and permission mode, are no leads themselves, and start by themselves. A lead adds none that would bring the room above 12 running agents. |
| `run` | `command`, `packages?` | For an agent in the sandbox only: runs a command in its copy (§10.4). Returns the end of what it printed. Every program is told to wait long enough for it. |

No other room tool blocks. Tool-call time limits differ widely (Codex 60 seconds by default,
Antigravity 180, Claude Code five minutes without a word), and Claude Code can move a slow MCP call to the
background in a headless run and lose its result. So anything slow is answered later by a message.

A second endpoint, `/mcp/gate`, is given to Claude agents only and holds the single tool
`permission_prompt` (§9). It is the one call that blocks, and Claude Code invokes it from its
permission engine rather than as a model tool call. Its entry in the file has a `timeout` of seven days. Without one Claude Code gives
up after five minutes and does not say so: the request would stay open, and an allow would do nothing.

**The user's other MCP servers** are left alone. Claude Code and Codex load what their own profile configures, and nothing that the
project does (§3.1, §3.2). Two ways are left in which a project can still start a program. A server of the user's that starts
with `npx` or `python -m` loads what the project has put in its place ([GUIDE](GUIDE.md#what-a-room-changes-for-your-own-setup)). And both CLIs look at git unasked, and a `.git`
that came with the project can name programs. Whether calls to the user's tools ask for approval follows each
provider's own setting: Claude Code asks by default, which reaches the broker; Codex
asks except for a tool that says it only reads, unless the server's `default_tools_approval_mode` says otherwise. A room's
account folder has no servers until the user adds one there.

## 9. Supervised permissions

Every action a provider would ask the user about is routed to the hub's permission broker,
decided there, and logged. The agent's CLI blocks until it has an answer.

```mermaid
sequenceDiagram
  participant A as Agent CLI
  participant B as Permission broker
  participant U as Human (UI)
  A->>B: request (tool, input)
  Note over A,B: Claude: MCP tool permission_prompt · Codex: …/requestApproval · Antigravity: session/request_permission
  B->>B: 1. hard denies  2. deny rules  3. allow rules
  alt decided by a rule
    B-->>A: allow / deny
  else no rule matches
    B->>U: pending request (SSE)
    U->>B: allow once · allow and remember · deny (+ note to the agent)
    B-->>A: decision
  end
  B->>B: write permission_requests row
```

**Answer formats.**

| Provider | Allow | Deny |
|---|---|---|
| Claude Code | One text block: `{"behavior":"allow"}` with the input as `updatedInput`, left out above 50,000 characters (Claude Code refuses an answer above 100,000) | `{"behavior":"deny","message":"…"}` |
| Codex, command or file change | `{"decision":"accept"}` | `{"decision":"decline"}` (turn continues) |
| Codex, MCP elicitation | `{"action":"accept"}` | `{"action":"decline"}` |
| Codex, `item/permissions/requestApproval` | not granted in V1 | an empty grant |
| Antigravity | `{"outcome":{"outcome":"selected","optionId":<an allow-once option>}}` | the reject-once option |

**The human's note.** Only the no to Claude Code has a place for it. Beside any other answer of an AI's program the hub posts it, once the decision is
stored, as the human's message to that agent: it is read next, by Claude Code and Codex in the same turn. If that fails the decision stays, and the page says so.

**What the card shows of Codex's command.** Its `reason` is shown as Claude Code's `description` is, and no rule looks at either. `commandActions`, `kind: "command"`
and `environmentId: "local"` only repeat the command and are left out, on the page alone: the request on record and the rules have every field.

The broker only ever picks one-shot answers. It never sends Codex's `acceptForSession` or an
ACP "always" option, because remembered approvals live in the hub's own rules, where the human
can see and revoke them. A revoked rule is rescoped to an agent that cannot exist, so it matches
nothing; its row stays, because recorded decisions name it (`rule:<id>`). At the gate, nothing but the broker's explicit `True` becomes an allow.

**Per-agent modes.** Three, mapped onto each provider's native controls. The page calls them Read only, Limited and Auto.

| Mode | What the human is guaranteed | Claude Code | Codex | Antigravity |
|---|---|---|---|---|
| `read-only` | The agent cannot change files. Commands still ask. For reviewers. | `manual`, without the edit tools (`--tools`) | `read-only` sandbox; the broker declines every file change | mode `plan` |
| `strict` (default) | Reading is free. Every change and every command that could change something asks. | `--permission-mode manual` | `read-only` sandbox + `on-request` | mode `default` |
| `workspace` | The agent may edit and run sandboxed commands inside its own worktree. Anything that writes outside it, or wants the network, asks, except that Codex may write to the folder for temporary files. Reading does not ask: any file of the user's can be read (by Codex in every mode). | `acceptEdits` + `sandbox.enabled`, `sandbox.autoAllowBashIfSandboxed` and `sandbox.filesystem.denyWrite` in `--settings` | `workspace-write` sandbox + `on-request` | mode `accept-edits` + `--sandbox` |

`workspace` rests on each vendor's OS sandbox (Seatbelt on macOS for all three) rather than on a
prompt per command. It is safe to offer only because each agent has its own worktree (§11).

**Turbo** is `workspace`, and the hub answers what is left to ask. No CLI is started with weaker settings, so all of this section still holds, and
every answer is on record as `turbo` and has its line in the conversation. That is so **for simulated agents only**. A hub that was started with `--live`
gives it only to an agent that works in the sandbox (§10.4), and there the sandbox decides and not the words of a command. It refuses it, whoever
asks, where there is no sandbox or it does not hold. When such a hub starts, each agent that has Turbo without the sandbox goes back to `workspace`
for good, with a line in its room; and one that has been started in either place can't change to the other. The human chooses Turbo for an agent, when they add
it or later on the page (`choices`, §7). No agent can: a lead that has it passes it on, and no other. What it does not answer for a simulated agent:

- What the hub denies to every agent, and what a rule of the human's denies, is denied.
- The human is still asked for every tool of a connected service (MCP), for a request with a credential in it, and for a command whose words
  stand for money, publishing, another machine, an administrator's rights, a login, or deleting (`RESERVED`, `PRIVATE`); and for a file that
  holds logins, that macOS or the shell runs by itself, or that belongs to the whole Mac.

Such a yes takes a command out of a provider's sandbox, with all of the human's rights, and those words are only words: a script, or a program that the agent
wrote, gets past them. An agent can also be talked into something by what it reads. That is why the real programs do not get this kind. The agent is
also told to leave these things to the human, which is a request and not a control.

**Verifying native enforcement, failing closed.** The broker only sees what a CLI chooses to ask.
So before an agent is allowed to take a turn, the hub checks that the CLI is enforcing what the
mode requires, using what the CLI itself reports at startup:

| Provider | What is compared with the mode's expected settings |
|---|---|
| Claude Code | the answers to three requests (§3.1): the version, the permission mode in effect, the `gate` MCP server connected. The mode again at the start of every turn |
| Codex | the `thread/start` or `thread/resume` response: `approvalPolicy`, `approvalsReviewer`, and every field of `sandbox` |
| Antigravity | the `session/new` or `session/load` response: the current mode |

The rule is the same for all of them:

- The reported settings must equal the expected ones exactly, in value and in type. A mismatch,
  a missing or extra field, a handshake that reports nothing, or a CLI version the adapter does
  not know: the hub stops the process, marks the agent `refused` with the reason, and posts it
  to the room. The reason names the expected fields that differ, never what the CLI sent.
  Nothing is retried with a weaker setting.
- The expectation itself must be checkable: a flat set with at least one real setting plus the
  CLI version, in which no version, field name or text setting is blank. An adapter that expects
  nothing is refused, so an empty expectation can never "match" an empty report.
- Until the check passes, the launch can connect to the MCP endpoints but cannot run a tool,
  receive a delivery, request a permission or affect the room (§8).
- An adapter that sees a tool run which should have reached the broker and did not (for example
  a file edit in `read-only` mode) emits a `violation`, at any time, startup included. The hub
  fences that launch before the call returns: its token stops working, nothing more is delivered
  to it, its waiting approvals are denied and the agent shows as `refused`. Only stopping the
  process is deferred.
  An action is reported once. A Codex item that names its thread and its own id is named by its
  `ref` (§7), which also covers its turn, type and status, and each record it makes, its `tool`
  record and a violation, carries that ref. The hub makes no record of an item twice: a record whose
  type and ref the agent already has, from this launch or an earlier one, is a replay
  (`thread/resume` may send the item again after a hub restart), and nothing is stored or refused for
  it. A record that is missing is made, so a violation whose record was lost after its tool record (a
  hub that died between the two) is reported when the item is read again. An item that is not on
  record, one that lacks either id, one that names another turn, and one whose record cannot be
  read is reported as it is read, at startup and before a turn is named included.
- `doctor` does not look for settings that would let actions bypass the broker (provider allow rules, auto-approved
  MCP servers). V1 starts with an account folder of its own, which has none (§11).
- Attached sessions cannot be verified at all, so they get messaging only (§3.4).

**One owner per launch.** Each start is a launch that owns its adapter from before the first
await until the adapter confirms the process has exited, and with it everything that runs on its
behalf: the task that starts it, the task that delivers to it and the approvals it waits for. A
stop, a refusal, a violation, an exit event, a cancelled start, a failed start and a shutdown
all take the same two steps: fence the launch at once, then confirm its exit. Fencing is done in
memory and cannot fail (§7). A start is one cleanup scope: whatever fails between registering
the launch and the start's return ends it the same way, a cancellation at its last await
included. So a start either returns with a live launch or leaves none. A fenced launch can never
register, receive a turn or overwrite a later one, however late its startup completes.

**Rules.**

- Fail closed. A request the broker cannot classify, a broker error, a decision that cannot be
  stored, a cancelled request, an agent without a verified launch and a hub shutdown all resolve
  to deny, and none of them leaves a request marked pending. An allow, by a rule or by the human,
  is answered only if its record changed exactly that request's row. There is no timeout that turns
  into an allow; a request waits for the human as long as the hub runs (with Claude Code a week at most, §8).
- **An allow is judged when it takes effect, not when it was asked for.** A request can wait for
  the human, and the answer then waits a moment for the agent's call to pick it up. The same
  policy function that judged the request is asked again at both points. When the human allows:
  if the policy as it is now denies the call (a profile directory was added, a deny rule was
  written or remembered from another decision), the request is recorded as denied by that rule,
  nothing is remembered, the agent is told no, and the human is told why. When the answer is
  handed over: if the launch was fenced meanwhile, the hub began to close, or the policy now
  denies the call, the allow is not handed over and the request is recorded as `expired`. The
  call is judged on the input the agent sent, kept in memory while the request waits; nothing of
  it is read back from storage to decide. A rule the human chose to remember is their standing
  decision: it is stored with the decision and stays, also when that one answer could not be
  handed over. A deny that was added later still overrides it, like any allow rule. Where one answer
  needs several allows, as for an edit of several files, each of them is judged again when it goes out,
  and one that came from a rule counts only while that rule is in force.
- **Only classified actions are considered.** The broker knows a small set of action types and
  the field that identifies each:

  | Type | Tools | Subject |
  |---|---|---|
  | `command` | Claude `Bash`, Codex `commandExecution`, the room's `run` (§10.4) | always the JSON of the command line and every other field, except the known labels and defaults below |
  | `file_change` | Claude `Edit`, `Write`, `NotebookEdit`; Codex `fileChange` | the file path; a file that moves is two requests, one for each place |
  | `file_read` | Claude `Read`, `Glob`, `Grep` | the file path, or the whole input |
  | `network` | Claude `WebFetch`, `WebSearch` | the URL or the query |
  | `mcp_tool` | any other `mcp__server__tool` | the whole input |
  | `verify` | none: only the hub asks this, for a verification (§10.1) | the room's two commands, without the commit |

  A tool that is not listed, a name that is not an identifier, an MCP name that does not give
  both a server and a tool (`mcp__<server>__<tool>`), or a request without its identifying field
  is denied at once and is never shown to the human as if it were valid. One function classifies
  a call and gives it its subject, on every route by which a call is judged: a permission
  request, a rule the human writes, and a room tool call itself.
  Adding a tool to the table needs a test. Provider requests outside it (Codex asking for a
  wider permission profile, network policy changes, and whatever Claude Code asks its host, on record as `host.<name>`) are denied by the
  adapter.
- **Order:** hard denies, then remembered denies, then built-in allows, then remembered allows,
  then the human. No rule overrides a hard deny. There are four: a file change by a `read-only`
  agent, `run` for an agent that is not in the sandbox, every tool but the room's for one that is, and any request that names Agent Room's
  home or a provider's credential storage. The last does not count for `run`, where the sandbox holds and not the words. That
  comparison walks every string in the request and ignores letter case, Unicode composition and
  how the home directory is written (`~`, `~user`, `$HOME`, an absolute path on either side of a
  symlink, repeated slashes); a path assembled at run time is left to the provider's sandbox, which
  closes writing and not reading. A name that only begins like a protected one (`~/.codex-notes`) is not
  it. Because the comparison is on text, the hub's home and every profile directory are stored as absolute paths. Room messages are not exempt: a message that names
  such a path is refused, and the agent can rephrase.
  The deny covers the whole home and exempts nothing. That is why agents' worktrees are beside the home and not in
  it ([M4_PLAN.md](notes/M4_PLAN.md) §1 compares the options). The path that a file tool is given is also judged by where it
  leads from the agent's folder, through `..` or a symbolic link. If a link takes it elsewhere, the request says so (`leads to`):
  a project can bring a link to any place, and its name in the project would be all that the human sees. A path with `..` behind a link leads
  to two places, as its text says and as the link says, and programs differ in which one they take: so both are judged. An allow
  does not count if one of them is another place by then, or if a file has appeared or gone at either. In a room on a closed folder
  itself the human decides.
  `shortcut: a path only. A search pattern, a search of a folder above the home and a relative path in a command are not
  caught; the last is the provider's sandbox's job.`
- **The room's own tools are judged where they act.** A call to `send_message`, `read_messages`
  or `share_reasoning` passes through the same policy function as a permission request for it
  before it does anything: the hard denies and every remembered deny bind the call itself, for
  spawned agents and attached sessions alike. The endpoint is what binds: it judges the
  arguments the tool actually receives. A permission request for a room tool is read the same
  way (an argument the tool does not have is ignored, a list given as JSON text is that list, an
  option at its default is not part of the call), so that asking and acting agree; where they
  could still differ, the call is what counts, and it is never more permissive than the policy.
  An attached session has no way to ask: its calls are judged, and that is all. A refused call
  is recorded as a denied request. This check never waits for the human, so no room tool blocks.
- "Allow and remember" creates a rule that matches the **exact** subject only, scoped to an
  agent, a room, or globally. An allow for `verify` cannot be global: it would run agents' code unasked in every
  project that has the same commands. Nor can one for a command of the real programs: `npm test` is other code in every project.
  `shortcut: exact match only; upgrade to provider-native pattern grants (Claude updatedPermissions, Codex execpolicy amendments) if prompts become the bottleneck.`
  Prefix or glob matching on shell commands is unsafe without a real shell parser
  (`npm test; rm -rf ~` starts with `npm test`).
- **An allow that was given to simulated agents is none for the real programs.** They do nothing, so a yes to them is soon given. The hub notes
  in the file `live-rules` which allow rules were made while the real programs were on. When it starts with them on, it revokes every other
  one, also those from before there was this file, and says so in the rooms that they were for. Deny rules stay.
- **The request says what a yes means.** For a command that may leave the sandbox, or that has none, the request says that it then runs outside
  any sandbox, with all the rights of the human. "Every time" goes by the words of the command: a script that it runs can be another one tomorrow.
- **A remembered allow needs an exact identity, in one form.** A command's identity is every
  field of the request except its description and timeout, and except the two flags whose value
  `false` is the documented default (`run_in_background`, `dangerouslyDisableSandbox`). Nothing
  else is normalized: a field the hub does not know is part of the identity whatever its value.
  The identity is always stored as JSON, for a command without options too, so a command line
  that happens to spell the JSON of another command is a different subject. A rule for `npm test`
  therefore does not cover `npm test` with the sandbox disabled or with extra network hosts. A
  rule the human writes names its action the way a request does (the command line, path, URL or
  query, or the tool's whole input) and is stored in the same form. Its scope must be a room or
  an agent that exists, so that no rule waits for a future id. And once redaction has changed a request's subject, the
  subject no longer identifies one action: such a request can be allowed once, but it is never
  remembered as an allow, by a decision or by a manually added rule, and no stored allow applies
  to it. A deny may be remembered; it then covers everything that redacts to the same text,
  which errs on the safe side.
- Deny rules win over allow rules, including over the built-in allow for the room's own tools.
- Built-in allows: the room server's own tools.
- Only the human decides, and a decision is `True` or `False`, never merely truthy. The decision
  and any rule it creates are stored in one transaction before the agent is answered; if they
  cannot be stored, the answer is deny. A request whose waiting call was cancelled is expired,
  not decided. No MCP tool approves a request, and the UI's API is authenticated (below).
- An interrupt withdraws what the agent is waiting for before the CLI is told, and until the turn
  has ended the agent is allowed nothing. Claude Code's interrupt ends its process; it is started
  again only after that very exit, and not if it was stopped, refused or shut down meanwhile.
- Provider-native allow rules that already exist in a profile still apply inside
  the CLI and never reach the broker (those of a project do not count, §3.1 and §3.2): a `permissions.allow` entry in a
  Claude settings file, a
  Codex execution-policy rule, an Antigravity `permissions.allow` list. The hub logs those tool
  calls from the event stream as "allowed by provider rule". To supervise those calls too, remove the rule. Three settings of Claude Code's work like such a rule:
  with `autoMemoryDirectory` it keeps its notes in that folder, unasked; with `disableAllHooks` a helper that the user has
  defined with `isolation: worktree` gets a worktree, because the hub's own hook is off too (§3.1); and
  `additionalDirectories` opens those folders in `workspace`.

**UI and API authentication.** The API that answers permission requests must not be reachable by
an agent running `curl` or by a web page. The hub generates a token at startup, prints a one-time
URL to the terminal that started it (as Jupyter does), and sets an `HttpOnly`, `SameSite=Strict`
cookie on first visit. The same answer gives the tab a secret, in the body and never in an address,
which the page keeps in `sessionStorage` and sends as a header. Enter in that terminal prints another
URL; every tab needs one. All of it is held in memory only. Every request must carry the exact
`Host`, every API request, the change stream included, both the cookie and a secret given out with
it, and every POST the hub's own `Origin`; a missing one is refused.

The UI lives under `/ui/<random>/` and the cookie is limited to that path. Browsers ignore the port
when they send a cookie, and `SameSite` counts another port as the same site, so without the path an
agent's dev server on `127.0.0.1` would receive the cookie as soon as the human opened it. The path is
not a strong secret: it is in the browser's history, and a server opened on that very path does receive
the cookie. That is why the cookie is not enough: the browser never sends the secret by itself, and
only the one-time token leads to one. A program that can read the browser's own storage or memory has
both; that stays outside what this can prevent (threat model, below). The page
cannot be framed, loads nothing from outside the hub, and sets agent text as text, never as markup.

The Mac app (§11) signs its window in the same way and is given nothing more. It is the program that started the hub, so it reads the
address from a pipe that nobody else has. Its window keeps the cookie and the secret in memory, and refuses three things that Electron
would allow a page: other addresses, new windows and permissions. The page can still move, resize and close its own window, and closing it
ends the agents. Its title sets the number in the Dock and brings the notifications (§11). The app has no way to answer a request: a click on a
notification only shows the window. A notification says that an agent waits, and not for what, because it can be read on a locked screen.

**The human's own files and terminals.** The page can list, read and save the files of a room's project, and open terminals in its
folder: the human's login shell, in a pty that the hub holds. No agent has a way to either. Each action passes the same checks as every
other one of the page's (`Host`, cookie, secret, `Origin`), no rule is asked, and nothing of them is stored: not a file's text, not what
is typed, not what is printed. A shell starts only when the human opens one.

- **What a signed-in page gains by it.** No new authority: with a room's commands (§10.1) it could already run anything as the human, and read
  and write every file of theirs. That is why there is no switch for terminals: it would promise a border that is not there. But a terminal
  is more convenient for a thief than a verification: it has the human's logins (`ssh-agent`, whatever their shell sets up), no time limit,
  output that is neither redacted nor cut, and it leaves no message in the room. And what is typed passes through the page: a password too,
  and after `sudo` for as long as `sudo` remembers it. So what a terminal prints, which can be an agent's text, is data to the page, never markup.
- **Nothing is supervised there.** What the human starts in a terminal has all of the human's rights and no sandbox. `npm test`, where agents
  can write, runs what they wrote; so does a prompt that asks git, in a folder whose `.git` they could change. A terminal therefore begins in
  the project's folder, never in an agent's worktree. In a room without git the two are the same folder.
- **Its pty cannot be opened by name** (mode 0). A process of the same user could otherwise read there what is typed, and no mode asks for
  reading. A command that the human has allowed to run without a sandbox can undo that (threat model, below), and one that tries all the time
  can be faster than the hub, which closes a pty only once it is there. A program that opens the terminal by its name cannot either, such as
  the question of `gpg` for a passphrase: `chmod u+rw $(tty)` typed there opens it, and gives up this protection.
- **It ends with all of its session,** as a run does (§10.1): when the shell exits, when it is closed, and when the hub ends, however that
  came about. Closing hangs up first and gives the shell a second to save its history. What leaves the session on purpose stays, such as a
  `tmux` server. A reload of the page ends nothing: the hub keeps the last 262,144 characters, in memory only.
- **Files** are reached as the hub reaches everything where agents can write (§10.1): folder by folder, following no link. A link is listed
  and not opened. The folders that no agent may name (the home, a provider's logins) are closed here too, so that the list and the
  editor open no credential by mistake; a terminal can, as the human can. A file is saved only if it is still, to the byte, what was read, and is then replaced whole. What could not be written back
  exactly is not opened: other encodings than UTF-8, mixed line ends, more than 2 MB. The human edits the project's own checkout, or an
  agent's worktree if they choose it; the hub merges nothing.
- **Where they are on the page:** in the Developer look only, in panes of their own beside the conversation. They are never above or below a
  request, so that no output and no change of the terminals' height moves an Allow. The width of the chat does, and then a press counts only once the screen
  has shown the request where it is now. The keys that go to a terminal or to the editor go nowhere else.
  The editor (CodeMirror) and the terminal (xterm.js) are other people's programs, in `static/vendor`, loaded only when they are needed.
  `design/codemirror` and `design/xterm` make them from the packages at npm, by their checksums. The content policy is not relaxed for them:
  xterm.js is changed in four places instead, and in one more so that a pasted text can neither end the paste itself nor interrupt the shell.
  What a terminal prints is drawn in small pieces, so that no output keeps the page from an Allow. The page looks at the disk again at most
  every two seconds, when there is news from the hub or a terminal, or when the window comes to the front, and at once when a file comes into view. A file without changes of the human's is then shown as it is now; otherwise the page asks
  which of the two counts. Text that is not saved, and a message that is not sent, are only in the page: the browser, or the app, asks before it closes over them.
  ⌘W closes the file in view, as it does in other editors, so the window's own Close has Shift with it in the app.

**Threat model, stated plainly.** All agents run as the same macOS user as the hub. Supervision
is a control on what agents are *permitted* to do, backed by each vendor's own permission engine
and sandbox. It is not an OS-level boundary between agents. An agent that is granted an
arbitrary shell command can do anything the user can, including reading another agent's files.
An agent with Turbo is the exception while the real programs are on: what it runs is held by the hub's own sandbox (§10.3).
The defences for the others are: the human sees every such command before it runs; each vendor's OS sandbox
limits what a command can change in `workspace` mode, but not what it can read; the built-in denies catch the obvious
attempts on the hub's own state.

## 10. Independent testing

Two different things, both in scope. If only one was meant, see §13 D2.

### 10.1 In the product: results that don't depend on the agent's word

An agent saying "tests pass" is a claim. A `test_runs` row is a fact the hub produced.

- The human sets `test_command` (and optionally `setup_command`) on the room. Agents cannot change them.
- An agent calls `request_verification(ref)`, or the human asks, on the page. The hub looks the commit up in the project's
  repository, so a result names an exact SHA. It does not look for uncommitted work, because it never runs git inside an
  agent's worktree (below): the tool's answer and the result name the commit instead.
- An agent's run executes code that an agent wrote, so it is itself a supervised action: a request for the tool `verify`.
  The human can allow one run, or remember an allow for the agent or the room, which then covers the room's two commands on
  any commit. The human's own request needs no other approval. The page's action for it cannot name an agent, and sends the
  commands that the page showed: if the room has others by the time the run is recorded, nothing runs. Only the hub can ask
  for `verify`.
- One run at a time in the whole hub, and one unfinished run per agent. When its turn comes, an agent's approval is
  judged again. Until then the run ends with its agent's launch or interrupt; after that it does not depend on it.
- A name means a branch, a tag, a remote branch, a full SHA or the beginning of one (7 digits or more), exactly. The hub
  does not leave it to git's rules, because under those a tag called `main`, which any agent can make, comes before the
  branch. A name that means two different things in the project is refused, and so is one that is counted from another (`main~1`), or that
  starts with `-`, even if a branch has that name. If you name the branch of an agent in the sandbox (§10.4), the commit in its copy is meant, and it is
  refused if that one doesn't go on from the project's. Such an agent means its own copy, and any other agent the project.
- Each run has a new folder in `verify/`, with a name that nobody can guess. So a process that outlived an earlier run does not
  find these files where its own were. On a Mac it could not reach them either (§10.3).
- The commit is copied, with its history, into a new repository there, without a remote. It is copied and not borrowed
  because git does not check a borrowed object against its name, and an agent can swap those: a failing commit read
  `passed` that way (probed). What an agent could change is not there: tags, replacements and `.git/shallow`. A project
  without its whole history cannot be verified. `shortcut: all of the history, for every run; keep a copy when that is slow.`
- The checkout takes no large files from Git LFS, which would go online for them to an address that the commit can name: placeholders stand there, as in
  every folder that the hub fills. For a run in the sandbox it uses none of the human's git settings either, because a filter of theirs would do
  what the commit tells it, outside.
- Setup and tests run in it through `/bin/sh -c`, on a Mac in the hub's sandbox (§10.3). If that does not hold, nothing runs and the run ends as an
  `error` that says why. The human, and no agent, can have one run of their own outside it; its result says so. Each has a session of its own, no stdin, and as its environment `PATH`,
  `LANG` and an own `HOME` and `TMPDIR`, empty but for what §10.3 names. Checkout, setup and tests share 900 seconds. Then every process of the session is
  killed, whatever its process group (`timeout` makes one of its own), the folder deleted, and the ending stored, in that order.
  A hub that dies takes the run with it: a watcher in the session does that killing.
- The ending is stored together with one `test` message, addressed to the agent that asked. The hub's verdict is its first
  and last line. Between them stand the last 4,000 characters of output, redacted, each line marked `| `. The page tells a
  result from the run's row, which names its message, and not from that text.
- Only the verifier writes `test_runs`. No MCP tool does.

| Ending | When |
|---|---|
| `passed` | the test command exited 0 |
| `failed` | setup or the tests exited with another status (128 + n for a signal) |
| `timed out` | the 900 seconds were over |
| `error` | the run could not be carried out: git failed, or a process or folder could not be made |
| `denied` | the human or a rule said no, or its agent was stopped or interrupted before it began |
| `cancelled` | the human ended it |
| `interrupted` | the hub ended first, or could not store the result |

**Git, when the hub runs it,** never reads the project's config. Every linked worktree shares that file, so an agent can
write to it, and it can name programs in more ways than can be listed: filters, hooks, remotes, aliases. The hub's git
works on a view instead (`git/`, §2): a repository of the hub's own whose objects and branches are the project's, by
symbolic link, and whose config is the hub's, locked and compared before each use. Through it, git only reads.

**Files, where agents can write.** An agent can put a link in the place of any folder in the project's `.git`, or beside its
own worktree, at any moment: a check of a path says nothing about the next use of it. So the hub fills a new worktree in
its own home, and then moves it to its place. What it makes outside the home (the branch, the entry in `.git/worktrees`)
it makes through folders that it has opened name by name without following a link, and takes back in the same way. Nothing
outside the home is deleted recursively, and no clean-up changes a mode there: a folder that has to be made writable is changed
through its own open descriptor, or, if nobody can read it, by its name without following a link. A CLI's process looks for
itself whether it is in the folder that is its agent's, before the CLI runs. `shortcut: the CLI is also told that path, and what it does with it later is its own affair.`

**Getting a project** (`Hub.get_project`) is the one time that the hub itself goes online, and only the page can ask for it. It runs `git clone` on the address
of a public project, over https and nothing else. An address with a name or a password in it is refused. This git gets a `HOME` that is empty and reads
no settings of the human's or the system's: a login can be in many of them, and a filter in them (Git LFS) could connect to where the project says. It is
made in the home and moved to `~/Agent-Room/<host>+<owner>+<project>` when it is whole. No project lies in the folder of another one, which could
bring a link in its place and so decide where the next one goes.

The hub's git gets nothing of the hub's environment but `PATH` and `HOME`, and at most 4 seconds for a call that takes
none, because a named pipe in the project's `.git` would hold it up for ever. The price: a filter or a line-ending
setting that only the project's config has is not applied to an agent's worktree or a run. One in the user's own config
is, but not in a run in the sandbox, and never that of Git LFS. A project that uses SHA-256 is refused, and so is a partial clone that lacks the files.

**A task that an agent is kept going on** (`Hub.persist`) is a loop around these runs. Only the page can begin one: no MCP tool does. It is for one idle
agent that can write, in a git project, and lives in memory, on the agent's launch: it ends with that launch, and a restart of the hub does not bring it
back. When the agent has gone idle, has no run open and gets no turn already, the hub looks at the commit its worktree is on. It also looks every 30 seconds,
because a program can refuse a turn. A look that fails (git took too long, the disk is full) is tried again, and ends the task the third time in a row:

| Its last commit | What the hub does |
|---|---|
| new, and not tested with the room's present commands | asks for a run, as the agent could. The same approval is needed, and the result starts the next turn |
| new, in a room without a test command | asks the agent once whether anything is left |
| `passed` | ends the task: finished |
| anything else, for the first time | asks the agent once whether anything is left |
| the same again | ends the task, and says whether the tests failed or nothing was tested. Not while another agent, to which this one has written since the task began, is starting, at work or having its commit tested. That goes for `passed` too |

It also ends when a run is `denied`, `cancelled`, `interrupted` or an `error`, with a stop or an interrupt, and after the time that the human chose (at most
12 hours), which stops the agent even in the middle of a turn. That time goes by the clock on the wall: a sleeping Mac does not add to it. What the agent
has not committed is not tested, and the line that ends the task says so. Claude Code's `/goal` and Codex's goals stay off: the hub would not see their turns.

Review by a different agent (Codex reviews what Claude wrote, and so on) needs no new mechanism:
it is messaging plus a `read-only` agent. The independence guarantee V1 enforces is the
hub-run result.

### 10.2 Of Agent Room itself: no vendor CLI, no credentials

| Tier | What | Runs |
|---|---|---|
| 0. Unit | Store and schema, router (inbox, steer-or-queue, loop guard), broker (rule order, fail-closed paths), envelope escaping. | Cloud / CI |
| 1. Adapter contract | Each real adapter driven against a **fake CLI**: a small script that speaks that vendor's wire protocol from a scripted scenario (fake `claude` stream-json, fake Codex app-server, fake ACP agent). Covers launch arguments, parsing, approvals, interrupt, resume. | Cloud / CI |
| 2. Hub end-to-end | The whole hub with two or more fake agents over the real MCP HTTP transport: a conversation, a permission that blocks until a test "human" answers, a restart that leaves state consistent, an attached session, a verification run. UI flows with Playwright. | Cloud / CI |
| 3. Live | Real CLIs, real logins, on the Mac. | Deferred until Remote Control is connected |

Fake CLIs are selected through the profile's `binary_path`, the same field production uses, so
tiers 1 and 2 exercise production code only.

**What runs today.** Twenty-two suites, a check of the superseded tests and five mutation runners, none needing a vendor CLI or a credential,
and one test that starts the real Claude Code and Codex, offline and with made-up logins:

| Command (after `uv run --locked python -m`, and with `--group ui` if it needs a browser) | What it is |
|---|---|
| `unittest discover -s tests -t .` | the baseline: tiers 0 and 2 |
| `unittest tests.audit_m1` | the independent audit's 42 invariants, kept exactly as written |
| `unittest tests.remediation_m1` | regressions for the corrections the audit suite does not reach |
| `unittest tests.reverification_m1` | the re-verification's 23 checks, kept exactly as written; 2 are superseded (below) |
| `unittest tests.remediation2_m1` | regressions for the second remediation: the rest of each class of defect |
| `unittest tests.audit_m1_round2` | the second re-verification's 26 checks, kept exactly as written; 8 are superseded |
| `unittest tests.remediation3_m1` | regressions for the third remediation, and the refusal of incompatible databases |
| `unittest tests.remediation4_m1` | regressions for F1 of the functional verification: a skipped BEGIN or ROLLBACK |
| `unittest tests.m2_gate` | M2: no vendor binary can be launched; a CLI's environment is exactly the allowlist |
| `unittest tests.m2_process` | M2: the CLI process (`Child`) and the JSON-RPC client |
| `unittest tests.m2_contract` | M2 tier 1: each adapter against its simulated CLI, in one parametrized suite |
| `unittest tests.m2_e2e` | M2 tier 2: simulated Claude and Codex through the real MCP transport |
| `unittest tests.m2_remediation` | regressions for the M2 corrections |
| `unittest tests.m3_ui` | M3: the page, in a headless Chromium |
| `unittest tests.m4_verify` | M4: worktrees and the verifier |
| `unittest tests.m4_ui` | M4: the verifier's controls and results on the page, in a headless Chromium |
| `unittest tests.m5_fixes` | the M5 fixes: a test for each row of their plan |
| `unittest tests.m5_live` | M5: `doctor` and the switch for the real programs, with simulated ones in their place |
| `unittest tests.mac_app` | the Mac app: the hub as the app starts it, and the app's window |
| `unittest tests.developer` | the human's own files and terminals (§9), over the page's API and with the Developer look in a headless Chromium |
| `unittest tests.persist` | a task that an agent is kept going on (§10.1), and the choice for it on the page |
| `unittest tests.projects` | getting a public project from its address (§10.1), and the form that asks for it |
| `unittest tests.github` | an agent's work as a pull request (§10.5), from the page to a git server made there. GitHub's program gh is simulated |
| `unittest tests.message_box` | the model and the thinking level of an agent at work (§3.1, §3.2), ponytail and what turns took (§7, §8), and the page's message box |
| `unittest tests.team` | several agents at once, their model and thinking level, a lead that adds agents (§8), and Turbo (§9) |
| `unittest tests.fence` | the sandbox (§10.3) and an agent that works in it (§10.4). What needs macOS is skipped elsewhere; `mac-app.yml` runs it on GitHub's Macs |
| `tests/attacks/attacks.sh` | some sixty attacks on the sandbox from inside, each also tried outside to see that it works there. On a Mac only; `sandbox.yml` runs it with macOS 15, 26 and 27 |
| `tests.mac_app_packed` | the finished app from its `.dmg`, used through macOS's accessibility. On a Mac only; the workflow `mac-app.yml` runs it on two of GitHub's, with macOS 26 and 15. A release that a human publishes is built and tried there too, and gets the `.dmg` only if all of it passes |
| `tests.superseded` | runs the three independent suites and passes only if exactly the superseded tests do not |
| `tests.audit_mutations` | the audit's ten mutations, against the baseline |
| `tests.remediation_mutations` | one mutation per correction and per M2 rule, against the thirteen M1 and M2 suites |
| `tests.m3_mutations`, `tests.m4_mutations`, `tests.m5_mutations` | the rules of M3, of M4 and of the M5 fixes, against their own suites |
| `tests.fence_mutations` | what the hub does for the sandbox, one part taken away at a time, against `tests.fence` |
| `tests.real_programs` | the M5 fixes and an agent with Turbo, with the real Claude Code and Codex, each with its correction and without it. Linux only, in a space without a network |

Ten independent tests build a database of an experimental schema and expect it to be upgraded.
Since V1 refuses such a database (§7) they cannot pass, and the auditor's files are not edited.
`tests/superseded.py` names each of them with the test that covers the same database under the
new contract, and the mutation runner never counts one of them as having noticed a mutation.

Crash recovery is tested with a real process that dies without cleanup and a fresh server on the
recovered hub, because one process cannot own a home twice.

**Keeping the fakes honest.** A fake is only as good as its fixtures, so:

- The simulated Claude and Codex do by themselves what the real ones did offline: they obey the project, keep their conversations, open
  addresses, go on alone, until the hub says otherwise by the exact name. `tests.real_programs` shows the same with the real ones, and
  has to be run before the hub accepts another version of either.

- The fixtures of all three are written by hand. Many leave out fields that a real line has and the adapter does not read, so most of
  Codex's do not match the JSON Schema that the binary generates, and no test compares them with it. That the adapters understand the
  real lines is what `tests.real_programs` shows, for Claude Code and Codex. For Antigravity nothing shows it yet.
- Tier 3 records raw events from real sessions into the `events` table. Scrubbed, those become
  the next generation of fixtures, replacing hand-written ones.

**Tier 3 checklist** (the last group of Appendix A, per provider): `agent-room doctor` finds the
binary, version and login state of each profile; one turn round-trips; a peer message is delivered
while idle and while running; a command and a file edit each block on approval, and deny really
stops them; a reasoning summary appears; interrupt and resume work; a deliberately wrong permission
setting is detected and the agent refused; a Codex Desktop session attaches and exchanges messages.

### 10.3 The sandbox: what holds a command in

What runs in it is code that an agent wrote or chose, and nobody has looked at it. The hub starts such a command through macOS's `sandbox-exec`, with
rules that deny everything they do not name (`fence.sb`, `fence.py`). In them a program

- changes the folders that were made for this command, and no other. It reads those, the system and the tools on this Mac (Homebrew, Xcode's command
  line tools, `~/.nvm` and the like), but not the logins that some of them keep there. It can't read the rest of the home folder, the other place
  where macOS shows the same disk (`/System/Volumes/Data`), or the hub's home. The rules name real paths, and a link that an earlier command left in
  the place of a folder is not followed;
- has one of three networks. **Tests** and an agent's commands can start servers and reach them, but no server that listened on this Mac already when
  the command began, no internet and no names. **Setup** and an agent's installs reach one port, the gate: a proxy that the
  hub opens for this command, which connects to port 443 of the package stores in `STORES` and to nothing else. Many sites can lie at the address of
  a store, so it also reads the name that each connection asks for, and lets none through that names another or hides it. What only reads has none. A run that the
  human or an agent without Turbo asked for may use the servers on this Mac, a database for example, but not the hub;
- can't see, signal or debug the programs outside, can't use the keychain, and can't ask macOS to start something. For the last the launcher gives up its
  way to all of macOS's services before it starts the command, because launchd starts its jobs outside every sandbox.

It gets the environment that a run has always had: `PATH`, `LANG`, an own `HOME` and `TMPDIR`, a user name and a copy of what Apple's `xcrun`
has found out for the human (else Apple's git looks for Xcode again, for seconds); and where the tools of the human's home
are that would look for themselves in `HOME`. With the gate also what sends the package tools there. Of that an old pip or Yarn does not know everything
and stops: the hub sees its words and starts the whole line once more without it. Whether the project is one of uv's is looked up behind the wall
too, because what lies there is up to the agent.

**Which ports are in use** `nettop` says (`fence.listening`), at each command of a Turbo agent. The hub knows that it listens itself: a list without its own
port is not believed, and without a list no command runs but one with `packages`, which reaches none of them. It is not `netstat`, because on macOS 27
that names no port of another program, and because it prints the names of socket files: an agent could write itself a list with the hub's port alone.

**macOS leaves some denies out.** With `(remote ip "localhost:*")` allowed and `(remote ip "localhost:P")` denied, macOS 15, 26 and 27 let a
program connect to nine out of ten ports P, depending on the number. Tried on GitHub's Macs, the form in `servers()` (allowed as `tcp` and `udp`,
denied as `ip`) closed each of 210 ports. Nobody at Apple promises that. So before each command the hub starts `KNOCK` behind the very same rules: it
tries each port that has to be closed, and if macOS doesn't refuse one, or there is no time left to try, the command is not run.

**The hub attacks it at every start** (`fence.holds`), in the background: from inside it tries to read, write and link the human's files, to go online,
to reach the hub, to look into and signal another process and to reach launchd. Only "not permitted" counts as held. Until that has been so,
no run starts, nothing comes back from a copy and Turbo is off, and the page says why. Whoever wants one of these has it tried again.

What it is not:

- `sandbox-exec` has been called deprecated by Apple for years, and works in macOS 27. If Apple takes it away, the start check fails, and runs and Turbo stop.
- A flaw in macOS itself gets past it. A second computer would hold better.
- The gate sees the name of a store and not what is sent there. The age of a package is asked of the package tools by their settings, and a command
  can set them otherwise. So a tricked agent that installs packages can send out what it can read: the project.
- No rule lets a server run and keeps other computers from it. While a command runs, others in the same network can reach a server that it opens.
- A server that the human starts after a command has begun can be reached by that command.
- A process that leaves its session (`setsid`) outlives the run. It is still held, but by the rules of a folder that is gone.
- A command can find out whether a file with a given name exists in the human's folders, but not read it or list a folder: macOS says "no such file" for
  a missing one.
- Files of other agents and of the hub below a folder that is on the hub's `PATH` can be read.

### 10.4 An agent with Turbo and a real program

Its program (Claude Code or Codex) runs as every other does, with the human's login, because it has to reach its maker. What it can do itself is taken from
it: Claude Code starts with `--tools ""` and `--strict-mcp-config`, without the human's hooks and without a look at git's status, Codex with its own tools switched off, without web search, without the human's
MCP servers and skills, and with no place where a command or an edit could take place. (Else a `$name` in a message, which can be what a test printed, would
have Codex itself read that skill's file into the conversation.) Both start in an empty folder and not in the project. Claude Code says at each turn which tools
it has, and one too many ends it. Codex does not say it: `apply_patch` is still offered and has nowhere to work, and a command, an edit or a search of its
own that it reports ends it. Whatever either asks the broker for is denied. It has the six room tools, and `run` is the one that does the work.

- **Its copy** (`verify.make_copy`) is a repository of its own, in `~/.agent-room-worktrees/<room>/<agent>/`. It has the history of the commit that the project
  has checked out, on the branch `room/<room>/<agent>`, and nothing else of the project: no other branch, no remote, no settings, no
  uncommitted work. Later commits of the project don't reach it.
- **`run`** (`Hub.run_command`) starts `/bin/sh -c` in the copy, behind the wall, one command at a time, for at most 10 minutes. It may change the copy, and `HOME`
  and `TMPDIR` in `boxes/`, which stay from one command to the next. It can read the other agents' folders in the room, so that agents can fetch from
  each other. With `packages` it gets setup's network and not that of the tests. The broker answers it with `turbo`, or with a deny of the human's. An interrupt or a stop ends it.
- **What comes back** (`Hub.bring_back`) is commits, and only when the human asks. Git reads the copy behind the wall too, since the agent decides
  what that repository's config says, and hands over a pack. The hub's git checks each object in it, and then the project gets the pack and a branch. An existing branch only moves
  forward, and one that is checked out does not move. Files that are not committed do not come back.
- **Tests** of its commits go the same way, without a branch: the project's object store gets the commit under no name, and the run is an
  ordinary one (§10.1). Turbo answers that request too.

**What it does not hold:** what the agent wrote, once it is outside. The human merges it, runs it, or pushes it to where something runs it.

### 10.5 An agent's work on GitHub

Under the room's name stands what each agent has changed, and a button that makes a pull request of it (`agent_room/github.py`). All five operations are the human's:
none is a room tool. They need the wall, and so a Mac.

- **The login** is that of GitHub's own program, `gh`: the human's, or 2.108.0 in `programs/gh` in the home, which is installed only if it has the known SHA-256. `connect_github` runs
  `gh auth login --web` without a terminal and hands the page the code that gh prints; the human enters it at `github.com/login/device`. gh keeps the
  login in the keychain and gives it to git as a credential helper, for github.com alone. The hub never has it. Its scopes are gh's own (`repo`, `read:org`, `gist`) and `workflow`,
  without which GitHub refuses changes to a project's checks. If the keychain does not take it, gh would write it to a file: then the hub has gh sign out again. `~/.config/gh` is closed to agents as the keychain is (§6), and gh gets
  no other folder and no token from the hub's environment. If GitHub does not let this login see the repository, or push to it, the page says whose login it is and offers another one.
- **What an agent has changed** (`changes`) is counted behind the wall in its own folder, because its settings of git count there. That includes what is not committed, and
  happens with a copy of the index and a place of its own for new objects, so git can change nothing but that. Whether the folder is a copy or a worktree of the project, whose `.git` git then has to read, the hub knows; it does not look at the
  folder for that, because the agent can make it look like either. The page asks when a turn of its ends. The count starts where the agent's copy or branch left the project.
- **`prepare_pull`** sends nothing. In an agent's copy it commits the rest, behind the wall, under the name that the human gives git. New files such as `.env` and `node_modules/` stay out, also without a `.gitignore`, and
  so does a merge that is not finished. An agent in a worktree commits by itself, since that changes the project's `.git` and needs the human's leave (§9); the page says if there is more.
  Then the hub takes the commit out as a test run does (§10.1), and git goes online in a new bare repository. The commit and its history are copied there and not borrowed, for the same reason as in §10.1: what the human has
  seen under a commit's name is what is pushed under it. There is nothing else of the project in it: no settings, hooks, branches, grafts or replacements. It fetches the default branch over https alone, and lists the commits and the files that
  GitHub does not have there. Files that the work brought and deleted again are listed too, as the history still has them. So are the words and the author of every commit, and how many of the commits are in the human's own checkout too. For files in `.github/workflows` the human has to tick that they have read them: GitHub runs those as soon as they
  are pushed, with the repository's secrets. That counts each one in the branch which is not the same in GitHub's default branch now: an agent that began before the project deleted one would bring it back.
  Files that both sides have changed are named (git 2.38 or newer), and a file that belongs in Git LFS is refused (2.40). The repository is the one in the project's `remote.origin.url`, read as data; only an address on github.com counts. An agent without a
  sandbox could have written it, and so the page shows it, with who can read it there.
- **`open_pull`** takes only what was shown last: the same repository, base and commit. It pushes that one commit to `room/<room>/<agent>`, never forced. If that branch has something on GitHub that the commit has not, it is left as it is, and the next name is taken (`….2`; no agent's name has a dot). Then it opens the
  pull request, unless one is open for that branch. If that fails after the push, it says what GitHub said, in the room too, and the branch stays. Which pull request is open for which agent is in the file `pulls` in the home; GitHub's answer
  at the next look takes its place.
- **Names** of files and commits are the agent's: the page spells out signs that cannot be seen (§9).
- The Mac app opens two kinds of address in the human's browser, and no other: `github.com/login/device`, and a pull request's.

It does not look for secrets in what goes out; GitHub refuses the ones that it knows. It does not merge, close or comment, and it makes no repository.

## 11. Running on the Mac

- Start: `uv run --locked python -m agent_room` in a terminal. It prints the UI's one-time URL and does
  not open it, which would put the token on a command line. Stopping the hub (Ctrl-C)
  stops the agents; the human starts them again, and each resumes its provider session.
- **The Mac app** (`app/`) is that without a terminal: an Electron window (`main.js`) around the same hub, home and page, with Python and the
  hub packed inside (`pack.sh`). It is for Apple silicon.
  - It starts the hub with `--app`: only simulated agents can start in it. (An attached session, §3.4, is not
    started by the hub, so it can join, and the app cannot stop it.) With `--live` too it starts the hub only after Turn On, which closes the
    app and opens it again for that one run. Nothing of that is stored but the accounts: Turn On names the programs that the human has signed in to, and the hub adds and approves
    for each the account that `doctor` checks (`approve`), because that is the one whose payer the box has named. If it can't be approved yet, because a crash has left an agent, none is.
    Another one can be approved on the page after that. What `doctor --json` has last found is in the file `connected` in the home (`plan` or `paid` for each program),
    so that the page can say what is connected also while the real ones are off. A new sign-in takes the file away until the next look. Nothing is approved or started by it.
  - **Connecting a real AI** (`ais.js`) does what `doctor`'s commands do, for somebody without a terminal: `doctor --json`, `install` and `sign-in`, all in `doctor.py`.
    The menu Real AIs asks for it, and so can the page, under Accounts. What opens then is the app's own: its boxes, and a window for an API key (§6). So the page, and what agents
    write into it, can ask, but can press nothing and never has the key. It installs only a package that has the known SHA-256 as a whole, so
    that covers the other programs in it at that moment; before each start the hub checks one file, as ever. For Codex `sign-in` first sees to it that the login goes into the Keychain. All of
    this only while the real programs are off, so that no running agent changes its account (§6): otherwise the app opens again first. If nothing comes of it then, it opens once more with `--live` and no names:
    what was on is on again, and no account is approved anew. But once the login of one that was on may have changed, the human is asked, and the box names who pays. Cancel, or the end of the app, ends what is at work.
    On GitHub's Macs both real programs have taken a made-up key this way. No real login or key has been tried from the app.
  - **The app, its agents and its terminals end together.** With `--app` the end of the hub's input is an order to quit. The app ends it when the window is closed
    and when the human quits or logs out, and waits until the hub has exited, but no longer than 25 seconds: then it says that Agent Room
    has not finished, and goes. A hub that has not even begun to stop by then is killed first, and gets five seconds more. macOS ends it if the app crashes or is killed. The hub
    tries again five seconds after each try that failed, also when the app has gone. If the hub itself is
    killed, the app ends what is left in the hub's session.
  - The icon in the Dock shows how many requests wait. The number is drawn into it (`dock/`), because macOS hides the badge of an app
    that uses notifications until the human has allowed them. And a notification comes with a new one if the window is not in front. Another one says that a task has ended (§10.1).
    All of them go by the page's title.
  - The page can ask the app for two things, by an address for which no window opens: to connect or turn on a real AI (above), and to let the human choose a folder,
    `agent-room:folder`. The app puts the folder into the page's own address, behind the `#`, and the page into the form for a new room.
  - File, Open Demo Room starts a second hub, on a temporary home, in a window of its own.
  - It has only an ad-hoc signature, because there is no paid Apple account: macOS has to be told once that this copy may be opened. Nothing may
    be written into the app, or the signature breaks and macOS calls it damaged. So `pack.sh` compiles all of the Python.
  - What an app gets as `PATH`, opened from Finder or the Dock, is only the system's folders. So with `--app` the hub asks the human's own shell once for its `PATH`,
    for at most five seconds, and agents, setup and tests find what they find in Terminal. An app opened from Finder does not
    see an `AGENT_ROOM_HOME` that is set for a shell: its home is `~/.agent-room` then.
- Footprint: the hub is one small Python process. Each agent is one CLI process plus whatever it
  spawns (shells, language servers, test runs). A default cap of 6 concurrently running agents
  keeps test runs from fighting each other; 48 GB is not the constraint, CPU contention between
  parallel test suites is.
- Each agent works in its own git worktree on its own branch (`room/<room>/<agent>`), made at its first start from
  the commit the project has checked out, in `<home>-worktrees/<room>/<agent>`. Two agents editing one working tree would
  overwrite each other. A folder or branch that exists already is never reused: the start is refused and says which.
  The hub does not remove worktrees or branches, except those of a start that did not get to its end.
  Whether a room uses worktrees is settled when it is made: only if its project folder has a `.git` then. Otherwise its
  agents share the folder, and nothing can be verified. That folder cannot be the home folder or one around it: no room is made for
  it, and no agent starts there. A worktree's git metadata lives in the main repository's `.git`,
  outside the worktree, so a sandboxed agent's `git commit` asks for approval. (Codex's sandbox closes that folder by itself, Claude
  Code's because the hub says so, §3.1.) That is acceptable in V1. An allowed commit runs outside the sandbox, so the git of every
  agent starts no hooks (`core.hooksPath` in its environment): the agent may have written them. Claude Code does not start at `workspace`
  in a folder with `*`, `?`, `[` or `]` in its path, because its sandbox takes a path for a pattern.
- **The real programs start only with `--live`,** for that one run ([M5_PLAN.md](notes/M5_PLAN.md), section 3). It is not stored, no variable
  sets it, and the page only shows it. Without it the gate of M2 holds: simulated programs only. With it the hub starts nothing but
  Claude Code and Codex, each only if the file is to the byte the Mac program of the accepted version (SHA-256, before each start).
  `tests.real_programs` has tried those versions as they are for Linux, never the Mac programs. The hub starts them directly, with `PATH`, the account's own `HOME`, `USER` and `TMPDIR`, their config dir, no updates, and the launch's token.
- **In an account that administers the Mac** a real AI works only with Turbo, in the sandbox (§10.4): the hub makes, changes to and starts nothing else there
  (`only_turbo`). With the other three modes every file and key of the account can be read, and a command that the human allows has the rights of the
  account (threat model, §9), so those are for a standard one, best one of their own. Turbo needs git: an empty folder gets it by itself when a room is made for it there (`verify.begin`), and one with files is
  refused, because only the human knows which of those an AI may see. In the Mac app that is so also while the real AIs are off (`needs_git`).
- `uv run --locked python -m agent_room doctor` checks for each of the two: the file, by the same SHA-256, and the login, by the
  program's own `auth status` or `login status`, which ask no model. It prints the command that repairs what is missing, and never the
  program's answer. It looks in Agent Room's home (§2), where the hub looks if a profile names no program and no config dir.
  It exits with 0 only if both can start.
- Sleep and wake: a CLI that exits is marked `stopped` with its exit reason. Relaunching it is
  the human's call in V1 (automatic recovery is V2).

## 12. Implementation plan

| Milestone | Scope | Where | Done when |
|---|---|---|---|
| M0 | This document. | Cloud | Reviewed; D1–D4 answered. |
| M1 | Store, sanitizer, account locks, router, broker, native-enforcement gate, room and gate MCP endpoints, attached sessions, fake adapter, tiers 0 and 2 (headless; no HTTP API or UI yet). | Cloud | Two fake agents converse over real MCP HTTP; an approval blocks and resolves; a restart leaves state consistent and relaunches nothing; an unverifiable agent is refused; an attached session exchanges messages; nothing secret or raw reaches the database. After the audit: the audit suite and both mutation runs pass, and the auditor re-verifies. |
| M2 | Claude, Codex and ACP adapters against fake CLIs and fixtures; contract tests; the no-login checks against the real `claude` and `codex` binaries. | Cloud | Tier 1 green on the pinned versions. |
| M3 | Web UI: timeline, composer, permission queue, profiles, agent controls. | Cloud | Playwright flows green against fakes. |
| M4 | Worktrees and the verifier. | Cloud | A verification run on a fixture repo is recorded and posted. |
| M5 fixes | What the real Claude Code and Codex need before a first chat ([M5_FIXES_PLAN.md](notes/M5_FIXES_PLAN.md)). | Cloud | A test for each of its 24 rows passes, and `tests.real_programs` shows each with the real programs, offline. |
| M5 | `doctor`, the switch `--live`, the live checklist ([M5_PLAN.md](notes/M5_PLAN.md)). | Mac, via Remote Control | Tier 3 checklist passes for each provider. |

M1 is the first code. Nothing before M5 needs the Mac or a login.

## 13. Open decisions and risks

| # | Decision | Recommendation |
|---|---|---|
| D1 | Runtime: Python or TypeScript. | **Decided:** Python. |
| D2 | "Independent testing": hub-run verification (§10.1), a credential-free test suite (§10.2), or both. | **Decided:** both. |
| D3 | UI: local web page, or a native shell. | **Decided:** a minimal local web page. Since 30 December 2026 also a Mac app, which is a window around that page (§11). |
| D4 | Each vendor's terms for driving its CLI from a local tool under a subscription login (§6). | The account holder confirms. An API-key login in a profile works identically if a vendor requires one. |

**Risks**

- **Interface drift.** All three CLIs change weekly; Codex's app-server is labelled experimental
  and Antigravity's ACP mode is six weeks old. Mitigation: pinned versions, a version check in
  `doctor` and before each start.
- **Antigravity is untested.** No `agy` binary was run. Its section is the least certain part of
  this document and is the first thing to exercise on the Mac.
- **Raw-CLI gaps on Claude Code.** Interrupt and idle detection are documented for the SDK, less
  so for bare stdin/stdout. Mitigation: `SIGINT` + `--resume` needs no undocumented message; the
  Agent SDK is the fallback.
- **Codex approval semantics.** The docs and the binary disagree on which approval policies
  exist. If `on-request` with a read-only sandbox proves looser than "every change asks", `strict`
  for Codex needs rework.
- **Approval fatigue** in `strict` mode. Mitigation: `workspace` mode per agent; remembered rules.
- **Provider-side auto-approval.** Codex's auto-review, auto-approved MCP tools and allow rules
  already in a profile all reduce what reaches the human. Mitigation: `approvalsReviewer: "user"`
  always, and an account folder of the room's own, which allows nothing by itself (§11).
- **Token cost of agent chatter.** Mitigation: the loop guard; summaries are pulled, not pushed.

## Appendix A — What was verified, and how

**Checked against the real binary in the cloud** (no login, no model call):

| Claim | How |
|---|---|
| Claude Code 2.1.358 has every flag in §3.1 except `--permission-prompt-tool`, which `--help` does not list but names in the text for `--permission-prompts`. `--permission-mode` choices include `manual`, `acceptEdits`, `plan`. | `claude --help` |
| `claude auth status --json` returns `loggedIn`, `authMethod`, `configDirectory`. | Run with a scratch `CLAUDE_CONFIG_DIR` |
| Claude Code connects to a Streamable HTTP MCP server built on `mcp` 2.3.0, expands `${AGENT_ROOM_TOKEN}` in the header, and leaves the placeholder (not the token) on disk. | `claude mcp get` against a scratch server that logged the caller |
| User messages accept `priority: now / next / later`; `rate_limit_event`, `session_state_changed` and the allow/deny result shape exist. | Type definitions in `@anthropic-ai/claude-agent-sdk` 0.3.358, the release paired with CLI 2.1.358 |
| Codex 0.180.0: every method and field name in §3.2 and §9, except the settings inside `config`, which its schema does not name. | `codex app-server generate-json-schema --experimental`; without that flag `thread/backgroundTerminals/clean` and `availableDecisions` are missing |
| Codex handshake without login: `initialize`, `account/read` (→ `requiresOpenaiAuth: true`), `thread/start` (→ thread `idle`). Requests carrying `"jsonrpc":"2.0"` are accepted; responses omit it. | Driven over stdio |
| `thread/start` accepts `config.mcp_servers` with `bearer_token_env_var`; the server reached `ready` in 41 ms and the hub side saw the right token. The response echoes `approvalsReviewer: "user"` and the sandbox. `approvalPolicy: "untrusted"` is accepted. | Driven over stdio against the same scratch server |
| Python 3.13 `sqlite3` and `mcp` 2.3.0 (`MCPServer`, `streamable_http_app`, request headers in the tool context) behave as §2 and §8 assume. | Scratch server |
| `mcp` 2.3.0 passes a tool's own message to the client only when the tool raises `ToolError`; any other exception reaches the client as `Error executing tool <name>`. | Read in the installed SDK; exercised by `tests/remediation_m1.py` |
| Claude Code's `Bash` input carries `dangerouslyDisableSandbox` and `allowed_domains` next to `command`, which is why a command's identity is more than its text (§9). | Type definitions in `@anthropic-ai/claude-agent-sdk` 0.3.358 |

**Run offline with the real programs** (Claude Code 2.1.358 and Codex 0.180.0 on Linux; no network, made-up logins, a stand-in for
their models). `tests.real_programs` repeats it row by row; the letters are the rows of [M5_FIXES_PLAN.md](notes/M5_FIXES_PLAN.md):

| Claim | Row |
|---|---|
| Both start programs that a project's own files name, before any message. With the settings in §3.1 and §3.2 they start none of them and take no permission from the project. | A1, A2 |
| A Codex edit says for each file what kind of change it is, its text, and where a file moves to, but not that a file is there already. | A3 |
| Both open some or all addresses unasked; Claude Code replaces an `@path` in a message by that file; Codex reads connectors unasked. | A4, A8, A9 |
| Without `--tools` Claude Code has ways to other chats, timers, other worktrees and other modes. | A5 |
| In its sandbox a command can write to the project's git folder, and make one where there is none, and with one setting of the user's to the whole disk. Its own notes, its helpers' notes, `launch.json`, and a sandbox from the user's settings, ask nothing. | A6, A7, A10 |
| Claude Code reports nothing before its first message, answers `initialize`, `set_permission_mode` and `mcp_reconnect` at once, and calls the mode `manual` `default`. Codex describes its sandbox in several fields. | B1, B2 |
| Neither keeps a conversation that had no message, and both say so when one is gone. A long one comes back in one line, unless Codex is asked to leave the turns out. | B4, B5 |
| Claude Code says at once that it has a message and that it begins with it, and replays it only with the model's first words. | C1 |
| It gives up on the gate after five minutes without telling it, and refuses an answer above 100,000 characters. | C2 |
| Codex asks for each of the room's tools with `auto`, and for none with `approve`. Two requests for one command differ in three labels. | C3, C4 |
| Both can go on by themselves without end. An interrupt of Codex leaves its commands and helpers running. | C7, C8 |
| Claude Code asks its host for network and for answers to tool servers, and waits for ever. | C9 |
| `SIGINT` and `--resume` lose nothing, and a message that waited is taken up after them (tried by hand, not part of that test). | C1 |

**Read in vendor documentation only** (fetched 2026-12-15):

- Claude Code: permission evaluation order; Keychain entries keyed to `CLAUDE_CONFIG_DIR`;
  `showThinkingSummaries`; the legal and compliance wording. Source: `code.claude.com/docs`.
- Codex: the meaning of `on-request`; `approvals_reviewer`; keyring keyed to
  `CODEX_HOME`; Seatbelt sandbox behaviour; removal of `codex mcp-server`; the app-server
  authentication policy. Source: `learn.chatgpt.com/docs` and the `openai/codex` repository.
- Antigravity: all of §3.3, the single-account limitation, MCP configuration, permission modes,
  and the terms. Source: `antigravity.google/docs` and `/terms`. ACP method names are from the
  ACP specification and the `agy` changelog, not from a run.

**To confirm on the Mac** (tier 3):

- Claude Code: everything in the table above once more, with macOS's sandbox and a real login; that `thinking` summaries of a real
  model appear in `-p` stream-json; that a real model reads `CLAUDE.md` because the briefing says so.
- Codex: everything in the table above once more, with macOS's sandbox and a real login; that a real model reads `AGENTS.md`; reasoning
  summaries with `summary: "auto"`; `turn/steer`; that Codex
  Desktop reads `mcp_servers` with `http_headers` from its config and attaches (§3.4).
- Antigravity: everything. Handshake, `session/new` with an HTTP MCP server,
  `session/request_permission`, thought chunks, modes, `session/load`.
- All three: that a real turn's events match the fixtures the fakes replay.
