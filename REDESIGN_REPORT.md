# Redesign report: the page in the look of `design/mockup/`

Status: built on `claude/serene-ramanujan-f97d00`, 2026-12-22, from `d3d0186`, following [REDESIGN_PLAN.md](REDESIGN_PLAN.md).
All ten criteria pass at `92cf2d7`. Live providers stay disabled.

**Changed since the first version (`e41d959`), after your review:**

- **A request from a room that is not open says which room.** Its heading reads "builder in portfolio-site wants to run
  this", with the room's name in a box. Screen readers get the room too. The heading follows when you open another room, and
  keeps the room after the decision. `test_r5_a_request_from_another_room_says_which` has two agents called `builder`, with the same
  provider, face and color, in two rooms.
- **The hostile-text test covers `<svg class="icon" onload=…>`.** See "Neither, but needed by the design" below.

Screenshots in dark and light at 1440×900 and 1024×768: [design/screenshots](design/screenshots) (`room`, `several-requests`,
`add-agent`, `empty-room`). They show real hub data, except that agent states, deliveries, the project path and the turn count were set
by hand to match the mockup's scene.

## What changed

| File | Change |
|---|---|
| `agent_room/static/` | The new page. Plain HTML, CSS and JavaScript; nothing was copied from the mockup's script. Signing in, the tab's secret, the change stream and the action calls are as they were |
| `agent_room/web.py` | Read-only fields in the state: each room's last message, number of agents and whether one is on its turn; an agent's place in its room (its color); what a request or rule is about; the room's decisions as lines |
| `tests/m3_ui.py` | 14 new tests, and the changes to existing ones listed below |
| `tests/m3_demo.py`, `tests/m3_mutations.py` | The demo's printed steps name the new controls. The time limit per suite went from 400 to 900 seconds, because the UI suite grew; a hang still counts as no detection |

The hub, the adapters, the schema, the 14 actions, the access checks and the content policy have no diff.

## Acceptance criteria

| # | Proven by | Result |
|---|---|---|
| R-1 Nothing lost | The 31 tests that were there. None removed, none with fewer checks | pass |
| R-2 The look | `test_r2_…`: 21 colors and the 5 agent colors are read out of `room.html` and compared in both looks; sizes and radii of 18 elements; positions measured in `room-dark.png` | pass |
| R-3 Several requests | Three `test_r3_…`: what is under the resting pointer is checked every 0.1 s through a click, a double click, an arrival, a withdrawal, "Clear decided", "Show next" and the later removal, with requests of different heights | pass |
| R-4 Decisions as lines | Two `test_r4_…` | pass |
| R-5 Faces | Two `test_r5_…`: six agents, three places, after a reload and from another room; the eyes and the word in six states; two agents that look the same, told apart by the room in the heading | pass |
| R-6 Dark and light | `test_r6_…` | pass |
| R-7 Other rooms | Three `test_r7_…`, with the start screen and separate drafts | pass |
| R-8 Fit and contrast | `test_ac13_nothing_scrolls_sideways`, now with the four dialogs; `test_r8_…`: every visible text has at least 4.5:1 | pass |
| R-9 Boundaries | `test_r9_…`; `git diff d3d0186 -- agent_room` touches only `static/` and `web.py` | pass |
| R-10 Checks | `tests.m3_ui`: 45 run, 45 passed. Baseline: 313 run, 303 passed, exactly the 10 superseded errors; `tests.superseded` and `tests.audit_mutations` exit 0 (run at `e41d959`; since then only the page and `tests/m3_ui.py` changed). `tests.m3_mutations`: 16 of 16 detected in 52 suite runs, none hung; unmutated control clean; all 343 fragments match exactly once | pass |

The R-3 tests were tried against four broken versions of the page (requests that leave at once, that leave although the
pointer is there, an area that grows with every request, arrivals placed first). Each was noticed.

Runtime: Linux x86-64, CPython 3.12.13, SQLite 3.53.1, Playwright 1.63.0, headless Chromium 159.

## Every change to an existing UI test

**A label that changed on purpose**

| Was | Is | In |
|---|---|---|
| `idle`, `running`, `stopped`, `refused` | `Idle`, `Working`, `Stopped`, `Refused` | AC-3, AC-6 (delivery), AC-10 (interrupt), AC-12, AC-13 (both), the demo |
| `running`, `idle` while a request waits | `Needs you` | AC-10 (accepts `Working` or `Needs you`), AC-13 (layout) |
| `permission mode: strict` and the other two | The mockup's sentence for each mode | AC-3 |
| `strict` on a request | `asks before changes` | AC-7 |
| `Live providers are disabled` in the header | `Only simulated agents can start. Live ones are off.` in the sidebar | AC-4 |
| `Authorize`, `authorized` | `Approve`, `Approved` | AC-3, AC-4 |
| `1 of 1 agent turns left` | `Agents can take 1 turn before they wait for you.` | AC-6 (pause) |
| `Remember`: this once, for c, in demo, everywhere | `Answer for`: just this one, every time c asks, every time in demo, every time, everywhere | AC-7, AC-8 (redaction), AC-9 (both rule tests) |
| `Note to the agent` | `Note to c`, after "Add a note" | AC-5, AC-7 (both) |
| `Assumptions` | `Assumes` | AC-5 |
| `Allow for c in demo`, `{"command": "make 1"}`, `Revoke` in a rule | `Allow`, `For c in demo`, `make 1`, `Remove` | AC-9 (revoke) |

**A control that moved on purpose**

| Was | Is | In |
|---|---|---|
| An agent's buttons, always on its box | In its row of the sidebar, which opens with a click | AC-3, AC-4, AC-6 (delivery), AC-10 (all), AC-11, the demo |
| Forms for rooms, agents and accounts in the side panel | Dialogs, opened and closed around each use. Account, kind and mode are choices to click instead of lists | AC-3, AC-4, AC-11 |
| Recent decisions and remembered rules below the queue | The dialog "Decisions and rules" | AC-8 (markup), AC-9 (revoke) |
| The panels measured for sideways scrolling | The new ones, and every dialog | AC-13 (layout) |

**Neither, but needed by the design**

- AC-8 (markup) expected no `<svg>` in the page. The mockup's icons are SVGs, so the page now has some. An SVG is left out
  only if it is, to the letter, what the page writes for its own icons; `class="icon"` alone is not enough.
  - The hostile text has two more pieces: `<svg class="icon" onload=…>` and an exact copy of one of the page's icons.
  - The test also checks that every character of that text is there to read, in seven places instead of five. If a piece
    became markup, its text would be missing. That is what gives away the exact copy.
  - It then opens the same text as real markup on a second page and checks that each piece is noticed there.
  - I tried it against a page that turns only the `<svg class="icon" onload=…>`, or only the exact copy, into an element.
    The first version of this test passed both. This one fails on both.
- AC-10 (dead hub) looks for "Start" by its exact name, because the agent's row is now a button too and its text has the word.

## Differences from the mockup

The plan lists them with reasons. Two are worth knowing before you use it:

- **"Its reason" shows only for Claude Code.** Codex sends a reason with its request, but the adapter drops it before the
  hub sees it. Showing it needs a change to the adapter.
- **The toggle's choice lasts until the hub restarts.** The browser keeps it per address, and the hub's port changes with
  each start.

## Not checked

Any browser but this Chromium, a screen reader, and a real CLI. Below a width of about 830 px the sidebar goes above the
conversation, as in the mockup; I looked at that once and did not test it.
