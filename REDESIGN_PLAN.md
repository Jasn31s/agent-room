# Redesign plan: the page in the look of `design/mockup/`

Status: plan, 2026-12-22, on `claude/serene-ramanujan-f97d00` from `d3d0186`. Same features, new look. The PNGs show the
screens; `room.html` and `faces.html` give the exact colors, sizes, spacing and wording. Changed on 2026-12-23, after the
HOLD: "Several requests at once", and R-3, R-4 and R-8 say more.

**What changes:** `agent_room/static/`, extra read-only fields in `web.py`'s state, `tests/m3_ui.py` where a label or
position moved on purpose, and the demo's printed steps. **What does not:** the hub, the adapters, the schema, the 14
actions, the access checks and the content policy. Live providers stay disabled.

## Layout

- **Sidebar:** rooms, each with "Needs you" or "Working" and its last message; the agents of this room; Accounts;
  Decisions and rules. An agent's row opens to its account, what it may do, and its buttons.
- **Main column:** the conversation, then the permission request, then the composer. A room where nothing has happened yet
  shows the start screen instead of the conversation.
- **Dialogs:** New room, Add an agent, Accounts, Decisions and rules.

## Several requests at once

The mockup has one request above the composer. This is what happens with more:

- **One at a time.** The oldest is in view, exactly as in the mockup. The others wait out of sight. A line above says how
  many, with "Show next". The keyboard also goes on to them with Tab: it is then on the request, which comes into view, and
  not on its Allow.
- **Scrolling never leads to another request.** One that is higher than there is room for scrolls in itself, and its buttons
  are at its end.
- **An arrival moves nothing.**
- **A decision moves nothing.** The request keeps its place and size, and its outcome replaces its buttons.
- **It leaves later.** A decided request goes away after 4 seconds, but never while the pointer is on the requests or
  the keyboard focus is in them. Only then does the next one take its place. "Clear decided" does it at once.
- **A press counts for what the screen showed when it was made.** The request and the button were in view already, and nothing
  has moved until the answer is sent. If scrolling hides what the keyboard is on, the keyboard lets go of it.
- **No button comes to a resting mouse.** If Deny or Allow of the request that comes into view would be under it, both are at
  the left end of their row instead of the right one.

## Where the mockup and Agent Room differ

| Mockup | Here | Why |
|---|---|---|
| "Edited parser.py +86 −12", "Read parser.py" | Left out | The hub stores no file names or line counts |
| "Ran … 18 passed" | "reviewer asked to run … Allowed by you" | The hub knows the decision, not the result |
| "Its reason: …" for a Codex agent | Only for Claude Code, from its `description` | The Codex adapter drops the reason, and the hub never has it |
| The command alone | Also every other field, the tool and the room, in small text | The human must see all that would run |
| "Waiting for the review", "Since 9:20" under an agent | What the hub knows: ready, on its turn, what it wants, why it stopped | Not stored |
| Only the buttons that apply | Start, Interrupt and Stop keep their places; those that do not apply are off | Otherwise Stop slides under a click meant for Interrupt |
| Stopped agents are not addressed | Every agent is, until unticked | As today |
| A click on a start-screen face also removes the agent | It adds or starts one | Agents cannot be removed |
| Nothing for attached sessions, redaction, Resume, older messages, errors, loss of connection | Kept, in the same style | They must still work |

Decisions that the hub makes by itself for the room's own tools (sending a message, for example) are not entries in the
conversation: the message is. They stay under Decisions and rules.

## Faces

Shape is the provider and eyes are the state, as in `faces.html`. Color comes from the agent's position in its room.
Agents are never removed, so it never changes; the first five in a room all differ, and the sixth repeats the first.
"Starting" and "stopping" use the working eyes; "refused", "cut off" and "not confirmed" the closed ones. The word is
always there.

## Acceptance criteria

| # | Criterion |
|---|---|
| R-1 | **Nothing lost.** Every test of `tests.m3_ui` passes. No assertion is dropped or weakened, and each changed line is accounted for in the report. |
| R-2 | **The look.** Colors, sizes and radii of the sidebar, message, request, composer, chips, buttons and dialogs equal the mockup's in dark and light, measured in the browser. |
| R-3 | **Several requests.** With three waiting, at 1440×900 and 1024×768, no Allow button of another request is under the pointer after a click, a double click, an arrival, a withdrawal, "Clear decided", also by keyboard, or the later removal. A double click decides one request only. Allow and Deny work only on a request that is in view. If scrolling hides the focused request, it loses focus and no other request gets it. |
| R-4 | **Decisions in the conversation.** Each is one line, in its place in time, with who asked, what for and who decided. When an agent asked a question, the line says what was asked. "Show older messages" also brings back older decisions. Agent text in it stays text. No file or line-count entries. |
| R-5 | **Faces.** Shape follows the provider. One agent has one color in the sidebar, the recipients, its messages and its requests, also from another room and after a reload, a state change and a new agent. Eyes follow the state, and the state is always written as well. |
| R-6 | **Dark and light.** The page follows the system, also when that changes while it is open. The toggle overrides it and survives a reload; toggling back to the system's look follows it again. |
| R-7 | **Other rooms.** A room shows "Needs you" while a request of it waits, "Working" while an agent of it is on its turn, and its last message. |
| R-8 | **Fit.** At 1024×768, with names of 32 characters, nothing scrolls sideways, dialogs and every decision line included. Every control has a name. Text has a contrast of at least 4.5:1 in both looks. |
| R-9 | **Boundaries.** The content policy is unchanged and nothing is loaded from elsewhere. The hub, adapters, schema and the table of actions have no diff. |
| R-10 | **Checks.** Baseline: 313 run, exactly the 10 superseded errors. `tests.superseded` and `tests.audit_mutations` exit 0. `tests.m3_mutations`: 16 of 16 detected. |

New tests for R-2 to R-9 go into `tests/m3_ui.py`. Screenshots in dark and light at 1440×900 and 1024×768 go into
`design/screenshots/`, and the report is `REDESIGN_REPORT.md`.
