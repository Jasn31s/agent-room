# M3 plan: the web UI, against simulated CLIs

Status: plan only, 2026-12-21. Nothing in it is built. Its base is `fb38e6d`: M2 as accepted at `8bfb7bf`
([M2_REVERIFICATION_5.md](https://github.com/smalllimez-oss/agent-room/blob/19b3692/M2_REVERIFICATION_5.md)) plus its
report. The scope is the M3 row of ARCHITECTURE §12: timeline, composer, permission queue, profiles, agent controls.

**Live provider connections stay disabled.** The M2 gate (`adapter_for`) is the only way the UI starts an agent, and M3
does not change it. No flag, form field or environment variable lifts it.

## Decisions for your review

Each of these departs from ARCHITECTURE or adds to the hub. The rest of the plan assumes all of them.

| # | Decision | Why | Alternative |
|---|---|---|---|
| 1 | The UI lives under `/ui/<random>/`, and its cookie is limited to that path. §9 asks only for an `HttpOnly`, `SameSite=Strict` cookie. | Cookies ignore ports. In Chromium 153, a cookie set as §9 says was also sent to a second server on another port of `127.0.0.1`. An agent's dev server would receive it, and could then approve its own requests. The same cookie limited to a path was not sent. | Also require a second secret in a request header. It needs more client code, and the secret has to sit in browser storage. |
| 2 | `Hub.interrupt_agent` is new, and it withdraws the approvals the agent is waiting for. | The adapters can interrupt, but the hub never calls them. After a Codex interrupt today, the waiting approval stays pending, so a later click could still allow it. | Leave Interrupt out of M3; Stop is then the only control. |
| 3 | `Hub.revoke_rule` is new. It rescopes the rule to an agent that cannot exist (`scope='agent'`, `scope_id` NULL). | §9 promises that the human can revoke remembered rules, and nothing does it yet. A rule scoped this way matched no request in a probe of all three scopes, for allow and deny. The row and its id stay, so `rule:<id>` in the history still means something. | Schema 5 with a `revoked_at` column. It also keeps the old scope, but it changes an accepted M1 suite that hard-codes schemas 4 and 5. |
| 4 | Rate limits (§6) wait for M5. | The hub stores nothing of them: §7's allowlist drops Claude's and Codex's rate-limit events. Showing them needs new stored fields, and no real event has been seen. | Add the fields now, from hand-written fixtures. |
| 5 | Login commands (§6) wait until live use is authorized. | They have no use in a build that refuses every vendor binary. | Show them now as text. |
| 6 | The hub starts with `python -m agent_room` and prints its URL without opening it. §11 says `uv run agent-room`, and that it opens the page. | The repository is not an installable package, and opening the page would put the one-time token on a command line. | Package it, and open the browser. |

## Architecture

```
browser ── /ui/<random>/… ──► web.py ─┬─ checks: Host, cookie, Origin
                                      ├─ GET  api/state     what the page shows, read from SQLite
                                      ├─ GET  api/changes   SSE: "something changed", nothing else
                                      └─ POST api/<action>  one Hub method per action
agents ─── /mcp/… ──────────► BearerAuth ► MCP endpoints    unchanged
```

| Unit | Responsibility | Why it exists |
|---|---|---|
| `agent_room/web.py` | The access checks, the two reads and the table of actions. No policy: the hub already validates and refuses, and its message goes to the page as written. | The hub has no HTTP API yet. |
| `agent_room/static/` (`index.html`, `app.js`, `app.css`) | The page. Plain JavaScript, no framework, no build step (§2). | Separate files, so the content policy can forbid inline script. |
| `agent_room/__main__.py` | Opens the hub on `AGENT_ROOM_HOME` with `adapter_for`, serves, prints the one-time URL, and closes on Ctrl-C. If a stop is unconfirmed it says so, and Ctrl-C retries. | Nothing starts the hub outside the tests today. |
| `server.py`: two changes | `/ui/<random>/` goes to `web.py` and every other path to `BearerAuth` as now. The SSE streams end when the server exits. | An open stream blocks shutdown: in a probe the server had not exited after 4 s, and did once the stream ended itself. |
| `Hub.interrupt_agent`, `Hub.revoke_rule` | Decisions 2 and 3. | Nothing else in `hub.py` changes. |

There is no new runtime dependency and no schema change: Starlette is already installed with the MCP SDK.

**Updates.** The stream compares SQLite's `total_changes` and the pending request ids every 200 ms. When either moves, it
tells the page to read the state again. The hub has one connection, so every stored change moves the counter, and no
delivery or permission code needs a hook. `shortcut: polls; add notifications if more than a few tabs are ever open.`

**State.** One read returns:
- the rooms, profiles and locks;
- the chosen room's agents, credits, queued deliveries and last 200 messages, with older ones on request;
- the pending requests of **every** room, so that one in another room is not missed;
- the room's last 50 decisions, and the rules in force.

It never returns a token, a token hash, a provider session id or an event payload.

**Actions.** `add_profile`, `lock_provider`, `create_room`, `create_agent`, `start_agent`, `interrupt_agent`,
`stop_agent`, `confirm_stopped`, `issue_attach_token`, `revoke_attach_token`, `post`, `resume_room`, `decide` and
`revoke_rule`. The table lists the arguments each one takes, and any other argument is refused. In particular, the sender
of `post` is always the human and cannot be supplied.

### Who may use the UI

- **One-time URL.** The terminal prints `http://127.0.0.1:<port>/ui/<random>/?token=…`. The first visit uses the token up
  and sets the cookie. Pressing Enter in the terminal prints a new URL, for a second browser. All of it is held in
  memory only and ends with the hub.
- **Every request** must carry the exact `Host`, and every API request the cookie.
- **Every POST** must also carry the hub's own `Origin`; a missing one is refused. `SameSite` does not cover this: in the
  probe, a page on another port sent the cookie along with its POST.
- **No framing and no foreign content.** `default-src 'none'`, with scripts, styles and connections from the hub only, and
  `frame-ancestors 'none'`. Without the last one, a page on another port could lay its own content over an Allow button.
- **Agent and attach tokens** open nothing under `/ui/`, and the UI cookie opens nothing under `/mcp/`.

### What the page must get right

- **Text from agents is never markup.** It is set as text, never as HTML, and no Markdown is rendered.
- **The human sees the whole request.** An approval card shows the agent, room, mode, tool and full input. Nothing is cut
  silently, and invisible or direction-changing characters are shown as escapes (`\u202e`).
- **Cards do not move under the pointer.** New ones go to the end. One that is decided or withdrawn keeps its place and
  shows its outcome instead of its buttons.
- **Stale means disabled.** While the stream is down, the page says so and every control is off.

### Interrupt

It is offered while an agent runs a turn. The hub sends the adapter's interrupt, withdraws every approval that launch is
waiting for, then waits, with a limit, for the turn to end.
- **Codex and Antigravity** go idle in the same process.
- **Claude Code** exits, and the hub starts it again with `--resume`, as §3.1 specifies: one human action.
- **Only the exit that the interrupt caused leads to a relaunch.** An agent that was stopped, refused or shut down in the
  meantime stays that way.
- If the adapter refuses (Codex has not named the turn yet) or the limit passes, the page says so. The agent keeps
  running, and Stop still works.
- Messages already queued go out as the next turn, under the existing delivery rules.

## Implementation sequence

A step starts only once the previous gate is met. Every gate also requires the baseline suites (AC-14) to pass.

| Step | Deliverable | Gate to the next step |
|---|---|---|
| 1 | `python -m agent_room`, the access checks on an empty page, and the harness `tests/m3_ui.py`: Playwright on top of M2's `M2Case`, with the hub, the simulated CLIs and the browser driven from one test | AC-1 and AC-2 pass |
| 2 | Reading: state, change stream, timeline, agents list, loss of connection | AC-12 passes, and AC-8 for messages |
| 3 | Acting: profiles, rooms, agents, composer, start, stop, attached sessions | AC-3, AC-4, AC-6 and AC-11 pass |
| 4 | Deciding: permission queue, recent decisions, rules, `Hub.revoke_rule` | AC-5, AC-7, AC-8 and AC-9 pass |
| 5 | `Hub.interrupt_agent` and its control | AC-10 passes |
| 6 | Keyboard use, and `python -m tests.m3_demo`, which serves the UI with simulated agents in a scripted room, to try by hand | AC-13 passes |
| 7 | The mutation cases, ARCHITECTURE and README brought up to date, `M3_IMPLEMENTATION.md` | AC-14 and AC-15 pass |

## Acceptance criteria

These are fixed now. M3 is accepted when every one passes at one commit, on the runtime below.

AC-1 to AC-13 are Playwright tests in `tests/m3_ui.py`. Each acts through the page, or through Playwright's request client
where it plays an attacker. It then checks the page, the hub's database and the simulated CLI's own report, which records
every line the CLI did not expect.

| # | Criterion |
|---|---|
| AC-1 | **Access.** The URL that `python -m agent_room` prints signs the browser in. Enter prints a second one, which works while the first browser stays signed in, and Ctrl-C ends the process with status 0. Each of these is refused and changes nothing: no cookie, a wrong cookie, a wrong path, an agent's launch token, an attach token, a foreign `Host`, a POST with a foreign or missing `Origin`, a second use of the one-time URL, and a `post` that names a sender. The UI cookie gets 401 from `/mcp/room`. |
| AC-2 | **Other local pages.** The signed-in browser opens a page served from another port of `127.0.0.1`. That server never receives the UI cookie. Its page cannot decide a waiting request, which stays pending, and cannot show the UI in a frame. |
| AC-3 | **Setup in the browser alone, from an empty home.** Add and authorize a profile for each provider, create a room, add an agent in each permission mode, and start them all. Each reaches `idle`, and its CLI reports the chosen mode and no failure. A refusal (a duplicate name, a second Antigravity profile, a lock change while an agent runs, a CLI that reports the wrong settings) shows the hub's reason and keeps what was typed. |
| AC-4 | **Live stays disabled.** With an executable named `claude` first on `PATH`, start an agent whose profile names `claude`, and one whose profile names that file's absolute path. Both fail with `LiveProvidersDisabled`, and the executable never runs. The page says that live providers are disabled. In the whole suite, the browser requests nothing outside `127.0.0.1`. |
| AC-5 | **Conversation.** The M2 end-to-end scenario, run from the composer and the permission queue: simulated Claude and Codex exchange the same six chat messages, in order and without a reload. Reasoning is collapsed, and opens to its claim, why, evidence, assumptions and ask, or to the provider's summary. |
| AC-6 | **Delivery is shown as it is.** A message to a stopped agent shows as queued for it, and as delivered only once its CLI has accepted it. A double click on Send stores one message. A refused message stays in the composer with the reason. A draft and its focus survive incoming updates. A paused room says so, shows its credits, and continues on Resume. |
| AC-7 | **Decisions, for all three providers.** For every request in the M2 approval fixtures that reaches the human, the card shows the agent, room, mode, tool and full input, and the CLI receives exactly the answer that was clicked. Covered: allow, deny with a note, and remember for the agent, the room and everywhere. No key press outside the Allow button allows anything, Enter in the note field included. |
| AC-8 | **What is shown is what would run, and agent text never runs.** A 200-line command, a direction override, a zero-width character and a disabled-sandbox flag are all visible on the card. A request with a redacted value can be allowed once, but offers no remembered allow and says why. Script, image and link markup in a message, a reasoning record and a command appears as plain text: no script runs and nothing is requested. When one card is withdrawn, the next card's Allow button does not move. |
| AC-9 | **Late decisions and rules.** A decision in one tab shows in another within 2 s. The other tab cannot decide again, and the record does not change. An allow that a newer deny rule forbids is refused with the reason, and the CLI receives a deny. A remembered allow and a remembered deny are listed with scope, tool and subject. After Revoke, the same command reaches the human again. |
| AC-10 | **Agent controls, for all three providers.** Stop ends the process. Interrupt ends the turn: Codex and Antigravity go idle in the same process, and Claude resumes the same session in a new one. An approval waiting at that moment is withdrawn, is never recorded as allowed, and the CLI never receives an allow for it. A queued message goes out next. An agent that is stopped or refused during an interrupt is not relaunched. An agent whose last hub died cannot be started until the human confirms that it exited. |
| AC-11 | **Attached session.** The token and its configuration are shown once. They are gone after a reload and are in no later response. The agent is labelled "attached: permissions enforced by Codex Desktop, not verified by Agent Room". An MCP client with the token exchanges messages with the page, and gets 401 after Revoke. |
| AC-12 | **Disconnect and restart.** With a tab open, the hub and its server close within 10 s. Within 2 s of the stream ending, the page says it is disconnected and disables its controls. A new hub on the same home relaunches nothing. The old tab cannot act and asks for the new URL, which shows the same history. |
| AC-13 | **Keyboard and layout.** Sending a message, allowing and denying work by keyboard alone. The suite finds every control by role and accessible name. A new request is announced to screen readers and counted in the tab title. At 1024×768 the page does not scroll sideways. |

Two checks run outside the browser:

| # | Criterion |
|---|---|
| AC-14 | **The baseline holds.** The thirteen M1 and M2 suites give M2's accepted result: 313 run, 303 passed, and exactly the 10 superseded errors. `tests.superseded` and `tests.audit_mutations` exit 0. No existing test is edited. |
| AC-15 | **Mutations.** All 14 cases below are detected by a suite that ran to its end; a timeout is no detection. The unmutated control passes. Every fragment of the existing catalogue still matches its source exactly once. |

### Verification, and why it is lighter than M2's

**Runtime:** CPython 3.12 with SQLite 3.53.1 only, M2's primary runtime. The browser is Playwright's Chromium, headless,
through the Python package `playwright==1.63.0` in a dependency group of its own (`ui`). The existing suites do not need it.

**Mutations only where M3 decides who may approve, or what becomes of an approval or a launch.** The page, the state read,
the forms and the demo get none.

| Cases | Each one undoes |
|---|---|
| W1 to W8, access | the cookie check; the `Host` check; the refusal of a foreign `Origin`; the refusal of a missing `Origin`; the token's single use; the cookie's path; the framing ban; the refusal of arguments an action does not list |
| I1, I2, interrupt | the withdrawal of waiting approvals; the rule that only the interrupt's own exit leads to a relaunch |
| V1, rules | the revocation itself: the rule stays in force |
| H03e, M01b, M01c, existing | the catalogue's cases in the two `server.py` functions M3 edits |

The eleven new cases run against `tests.m3_ui` only, and the three existing ones against the thirteen suites. That is 50
suite runs, where M2's last round made 1,170 (45 cases, 13 suites, two runtimes).

## Not in M3

- **Later milestones:** worktrees, Verify and `test` messages (M4); `doctor`, rate limits and the limit of six running
  agents (M5); login commands and everything else live (once authorized).
- **Cut:** tool activity in the timeline (it is stored, but only as an action type and a name); writing rules by hand;
  editing a profile, room or agent; search; Markdown; desktop notifications; phone layouts.
- **Antigravity's thought chunks.** §3.3 says they are shown live and dropped. The accepted adapter drops them, and M3
  leaves it so.

## Risks

- **The UI is not a boundary against a program running as the same user.** An agent that is allowed an arbitrary command can read the
  browser's files or the terminal. §9's threat model already says so.
- **The random path is not a strong secret.** It is in the browser's history. An agent that read it there, and also got the
  human to open a page on its own server, could still obtain the cookie. Decision 1 stops the one-step leak, in which
  opening an agent's dev server is enough.
- **Only Chromium is tested.** The page uses no Chromium-only feature, but Safari and Firefox stay unchecked.
- **Many tabs.** Each tab holds one connection, and browsers allow about six per host. More tabs than that would stall.
- **Interrupt rests on hand-written fixtures.** What Codex does with an approval that is still open when its turn is
  interrupted is unconfirmed until tier 3. The hub withdraws it first, so the uncertain case ends as a deny.
