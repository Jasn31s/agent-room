# Redesign report: the page in the look of `design/mockup/`

Status: built on `claude/serene-ramanujan-f97d00` from `d3d0186`, following [REDESIGN_PLAN.md](REDESIGN_PLAN.md).
Codex put `1b0e920` on HOLD (`REDESIGN_VERIFICATION.md` on `audit/redesign-independent`), and then `d2c5855`, for one check of
R-1 that was still too loose (`REDESIGN_REVERIFICATION.md`, same branch). Both are fixed. The results under "Acceptance
criteria" are from `2c111fa`. Since then only the AC-9 rule test and this report have changed, and the nine `Decisions` tests
passed again on their own, with Inter and with Noto Sans. Live providers stay disabled.

## What changed after the HOLD

**1. An answer goes only to a request that is in view (R-3).** Several requests shared one scrolling area, so scrolling could
put one in another's place. I first kept that area and guarded it. Fresh reviewers still got answers through to the wrong
request, so I took the cause away: there is now one request on the page at a time.

- **Scrolling never leads to another request.** The others wait out of sight, and nothing in them can be pressed, focused or
  found. "Show next" leads to them, and so does Tab, which comes to the request and not to its Allow. After End, Page Down or
  the wheel, the same request is still in view, and Enter or Space answers that one.
- **If scrolling hides what the keyboard is on, the keyboard lets go of it.** In a long request, which scrolls in itself, it
  goes back to the request, where Enter and Space answer nothing. That also holds for "Answer for": before, End could change
  that list out of sight, and the next Allow stored a rule that nobody had chosen. If you were writing a note, the keyboard
  returns to it with its request.
- **A press counts for what the screen showed when it was made.** The request has to be in view, all of it, or as much as
  there is room for when zoomed in. The button has to have been on the screen already, and nothing may have moved until the
  answer is sent. The page can hear of a press late, when it is busy or its tab is hidden, so it goes by the time of the press.
  A button that has only just come into view takes no press for about 80 ms; the screen was up to 41 ms behind the page.
- **No Allow or Deny comes to a resting mouse,** after "Clear decided" by mouse or by keyboard, an arrival, a message that
  makes the message box lower, a dialog that closes, a reload, or a change to another tab of the page. If one would, both go to
  the left end of their row. The browser does not always say where the mouse is, so the page works it out after a scroll bar was
  dragged, and when the page itself moves: full screen, a bar of the browser's, a window that is moved. Should a button be under
  the mouse all the same, a press there decides nothing before the mouse has moved. That includes a mouse that comes back from
  an open list, the browser's menu or another window.

**2. Older decisions can be reached, and a line says what was asked (R-4).**

- "Show older messages" counts lines, and a decision is a line like a message. While you read back, new lines do not push out
  the ones you are reading, those stay up to date, and each click still brings 200 older ones.
- A question reads `editor asked “Allow the docs server to search?” from docs  Denied by you`. One that Claude Code asks with
  its own tool reads the same, without a server; the hub refuses those by itself.
- A tool whose fields the hub does not know is told by its name and all its fields. A line break in a command shows as ⏎,
  because two commands on one line read like a different one. What is cut can be read by pointing at it, and in full under
  "Decisions and rules".

**3. Decision lines fit (R-8).** One line, whatever is in it. If there is no room, the reason is cut first, then what was
asked, then the tool, the server and the name. Who decided is never cut. Where the conversation is narrower than 640 px, the
line wraps instead.

**4. The three checks are exact again (R-1).** They are in the first table under "Every change to an existing UI test".

**5. The suite passes with default Linux fonts and with Inter.** Two causes were in the page: the decision lines, and the face
in a recipient's chip, which took the click that was meant for its checkbox. The third was the test for the width of Allow. It
now compares it with the mockup's own button in the same font, on a page without this style sheet, to 0.1 px instead of 1.5.

**6. A click on a room counts (older bug).** The page threw away the click when the answer to an earlier read of the old room
came after it. It now throws away that answer.

**Also fixed**, found by the reviewers in the redesign itself:

- One request with fields nested about 980 deep made every later read fail, so the page stayed on "Disconnected" for good.
- In a long conversation the page grew higher than its window, and the wheel could scroll everything away.
- Beyond 200 lines the conversation stopped following the newest one, and a line that came together with a request could stay
  hidden above it. Opening the newest reasoning made it jump. Now all of the reasoning comes into view, or its start if it is
  higher than the view.
- Antigravity's request to delete or to move a file read "wants to change this file", and so did its line afterwards. Both now
  say delete or move.
- A request that arrived could move the buttons of the one in view by up to 38 px.
- A late second click put a red error beside "Allowed by you". A rule for a long script filled the whole dialog.
- In a narrow window, or zoomed in with two fingers, a press could scroll the page away from under itself, and was lost.

Screenshots in dark and light at 1440×900 and 1024×768: [design/screenshots](../../design/screenshots) (`room`, `several-requests`,
`add-agent`, `empty-room`). They show real hub data, except that agent states, deliveries, the project path and the turn count were set
by hand to match the mockup's scene.

## What changed

| File | Change |
|---|---|
| `agent_room/static/` | The new page. Plain HTML, CSS and JavaScript; nothing was copied from the mockup's script. Signing in, the tab's secret, the change stream and the action calls are as they were |
| `agent_room/web.py` | Reading only: each room's last message, number of agents and whether one is on its turn; an agent's place in its room (its color); what a request or rule is about; the conversation as the newest lines of messages and decisions together, and whether there are older ones |
| `tests/m3_ui.py` | 65 new tests, 51 of them after the HOLD, and the changes to existing ones listed below |
| `tests/m3_demo.py`, `tests/m3_mutations.py` | The demo's printed steps name the new controls. The time limit per suite went from 400 to 1800 seconds, because the UI suite now takes about eight minutes; a hang still counts as no detection |
| `README.md` | One line that links to the plan, this report and the screenshots |

The hub, the adapters, the schema, the 14 actions, the access checks and the content policy have no diff.

## Acceptance criteria

| # | Proven by | Result |
|---|---|---|
| R-1 Nothing lost | The 31 tests that were there before the redesign, and the 14 that came with it. None removed. The checks that Codex lists as weaker or broader are exact again. Apart from those, the tests of `1b0e920` pass on the new page as they were | pass |
| R-2 The look | `test_r2_…`: 21 colors and the 5 agent colors are read out of `room.html` and compared in both looks; sizes and radii of 18 elements; positions measured in `room-dark.png`; the width of Allow against the mockup's own button | pass |
| R-3 Several requests | 30 `test_r3_…`, see below | pass |
| R-4 Decisions as lines | Twelve `test_r4_…`: older decisions with and without older messages, 260 of each in turn without a gap, rooms with one kind of line only, reading back while new lines come, who asked where and when, eleven kinds of request and an agent's own questions to the letter, what a rule or the hub decided, who wrote to whom, and fields nested as deep as the hub can store | pass |
| R-5 Faces | Two `test_r5_…`: six agents, three places, after a reload and from another room; the eyes and the word in six states; two agents that look the same, told apart by the room in the heading | pass |
| R-6 Dark and light | `test_r6_…` | pass |
| R-7 Other rooms | Thirteen `test_r7_…`, with the start screen, separate drafts, a click on a room while an older read is on its way, the newest line in view whatever stands below it, a reasoning that is opened, each rule in full and removed by its own button, a short cut of the connection, and which buttons are off | pass |
| R-8 Fit and contrast | `test_ac13_nothing_scrolls_sideways`, with the four dialogs. Five `test_r8_…`: 42 decision lines with three names, two of 32 characters, and a server's of 32, at eight widths and with wider letters; the page as high as its window; a ring around whatever the keyboard is on; every visible text has at least 4.5:1 | pass |
| R-9 Boundaries | `test_r9_…`; `git diff d3d0186 -- agent_room` touches only `static/` and `web.py` | pass |
| R-10 Checks | The UI suite passes 96 of 96, with Inter and with each of the three default Linux fonts (DejaVu, Noto, Liberation), and once more in one process, as in the README, in 8 minutes. The 45 tests of `1b0e920`, as they were then, pass too. Baseline: 313 tests, no failure, and only the 10 errors that `tests/superseded.py` explains. Mutations: 16 of 16 noticed, in 52 runs | pass |

**The R-3 tests** use real keys, wheel and pointer, and read from SQLite exactly which request was decided:

- End, Page Down and the wheel, each with Enter and Space on Allow and on Deny, with three waiting requests that look alike,
  at both sizes. Then the same on a long request, whose button the scrolling hides.
- "Clear decided" by keyboard with the pointer at rest, at three window sizes and with requests of 1 to 60 lines, then "Show
  next" by keyboard. Every frame is checked for a button under the pointer, and then it is clicked without moving it.
- An arrival, a withdrawal, a reload, another tab or window, a dialog, list or menu that closes, a scroll bar that is let go,
  a page that moves in its window, a draft that gets shorter, a message that is sent and a room that goes on, all with the
  pointer where Allow would come.
- Presses that must not count: made before the request or its button was on the screen, on a busy page, in a tab that is then
  hidden, with a key that is held down, by a finger that was down before, by a tool on what is hidden or covered, zoomed in,
  and in a window where the whole page scrolls.
- What is on the screen, to the last character, against the stored row that the press then decides, with four waiting requests
  from two rooms, and for each kind of request.
- Every line of a long request and then its buttons, by Page Down, Space, Arrow Down and the wheel, with another one waiting.

**Tried against broken pages.** I made 150 versions of the page and of `web.py`, each with one protection taken out or
one mistake put in, among them the 30 with which a reviewer showed that the tests missed something. Each is noticed by the
test that is meant for it. Apart from the tests, random keys, clicks, wheel turns, arrivals and window changes ran against the
page for 18 minutes, with a judge that knows only what each frame showed.

**Fresh reviewers** tried to approve a request that is not in view, before the final push. There were three rounds, each with
new ones, and a second agent tried to refute whatever they reported.

- The first two rounds got wrong or unseen requests approved. That is why the page works as described above.
- In the last round nobody got an answer to another request than the one in view, or to one that was off the screen. They
  still found 14 gaps. The two that matter most: after a scroll bar was dragged, a new request could bring its Allow under the
  resting mouse, and a click that was meant for the conversation allowed it. And an Enter counted although the button had only
  just scrolled in.
- All 14 are fixed and have tests, and the reviewers' own scripts no longer show them. Nobody has reviewed those last fixes.

**The final checks** then found two more ways to lose a first click: when only the empty lower edge of the request was below the
window, and when the browser was slow to give the page the focus. Both are fixed, and nobody has reviewed that either. The
checks also showed that a new test read a dialog while it was still fading in. It failed when the tests ran one after another,
and not when several ran at a time, which is how I had run them until then.

Runtime: Linux x86-64, CPython 3.12.13, SQLite 3.53.1, Playwright 1.63.0, headless Chromium 159, and the same Chromium in a
real window for the approval rules.

## Every change to an existing UI test

**Exact again after the HOLD**

| Test | At `1b0e920` | Now |
|---|---|---|
| AC-6 (pause) | The sentence about the turns left is contained | It is the whole sentence, also the one when paused, and the title says `1 of 1 left` and `0 of 1 left`, so a wrong total is noticed |
| AC-9 (rules) | Four texts, each somewhere in the row, so `make 10` passed for `make 1` | The answer, the scope with the tool, the field's name and the command, each the whole text of its place. The command is compared as raw text, because Playwright's own comparison ignores whitespace: a line break, a tab or a space at the end makes it another command. As a control, the test shows that a rule for `make\n1` is not taken for `make 1` |
| AC-10 (the helper that starts a turn) | `Working` or `Needs you` somewhere in the row, which an idle agent with a request has too | Interrupt is on, the hub has the agent as `running`, and the word is one of the two and nothing else |
| R-2 (the width of Allow) | 81 px ± 1.5, which only Inter gives | The width of the mockup's own button in the same font ± 0.1, with its right edge where it is in the picture |
| R-3 (the watch on the pointer) | No Allow would be hit by a click | No Allow or Deny would be hit, and none is drawn there either |

**One that waits, after the HOLD**

| Test | Why |
|---|---|
| R-3 (answering one request never puts another Allow under the pointer) | Before it points at Allow of the next request, it waits until that takes a press. This is what the 80 ms above are for; under load the test was sometimes quicker |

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

## Known, and not changed

- **Six or more tabs of the page in one browser.** Each tab holds a connection open for changes, and a browser allows six to
  one address. With six open, no tab shows a new request, and a press on Allow goes out only when another tab is closed. This
  is as old as M3 and no part of the redesign.
- **The line of a command shows the command only.** The same command in another directory, or outside the sandbox, has the
  same line. The request itself and "Decisions and rules" show every field.
- **Codex deletes a file: "wants to change this file".** Its adapter passes on only the path, so the page cannot tell.
- **A note with an Allow is kept, but not passed on.** No CLI has a way to hear it. With a Deny it is.
- **The page starts with the newest 200 lines.** Decisions count, so 200 commands that a rule allowed can put a chat message
  one click on "Show older messages" away.
- **A clock that is set back** puts the decisions of that time in the wrong place in the conversation. Messages go by their
  number, decisions only by their time.
- **Zoomed in so far that the request does not fill most of the view,** the first press only brings it into view, and the second
  one counts.
- **What a page cannot know:** that its window is partly off the screen or behind another program, and, on the first visit in a
  browser, where the mouse is. So Allow can come under a mouse that has not moved since before that visit. A click there
  decides nothing.

## Not checked

Any browser but this Chromium, a screen reader, and a real CLI. Disabled buttons have a contrast below 4.5:1 (Codex measured
2.48:1 and 3.48:1); the plan's 4.5:1 is for text that can be used.
