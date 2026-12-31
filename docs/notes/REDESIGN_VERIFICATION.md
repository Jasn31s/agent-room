# Independent redesign verification

**HOLD** · [`1b0e920`](https://github.com/smalllimez-oss/agent-room/commit/1b0e920a4462b492ea2e2968edf6ee736e66857d) on `claude/serene-ramanujan-f97d00` · base and merge base [`d3d0186`](https://github.com/smalllimez-oss/agent-room/commit/d3d0186b49cd615ed44bf7803310989056ccff3e) on `main`

**A human can approve an offscreen request, including one from another room.** This alone blocks acceptance. I also found missing decision history, horizontal scrolling and weaker M3 assertions.

I used [the plan](REDESIGN_PLAN.md), the mockup sources, the two revisions, the unmodified suites and independent Playwright checks against temporary hubs. I did not consult the redesign report. All CLIs were simulated. This commit adds only this report.

## Results

| Plan | Result | Evidence |
| --- | --- | --- |
| R-1 · Existing tests | **Fail** | All 31 original test methods remain. The rule display check accepts a wrong command. Other checks lost specificity. The native Linux run also had failures. |
| R-2 · Appearance | **Font dependent** | Both themes matched the sampled mockup styles. Allow exceeded the suite's width tolerance with Noto Sans and passed with Inter. |
| R-3 · Approvals | **Fail** | End followed by Enter approved the first request while only the third was visible. Keyboard clearing also moved another Allow under a stationary pointer. |
| R-4 · Conversation | **Fail** | With two messages and 201 decisions, the oldest decision had no way back into the conversation. Two distinct tool questions produced identical lines. |
| R-5 · Faces | Pass | Shape, color, current state and written status tracked the agent. Matching names in different rooms were distinguished in the heading and accessible name. |
| R-6 · Themes | Pass | Live system changes, manual override, reload and returning to system behavior worked. |
| R-7 · Other rooms | Pass | A pending request took precedence over Working. The last chat survived later reasoning. See the separate navigation issue below. |
| R-8 · Fit | **Fail** | A valid 32-character name and a short decision produced 58 px of horizontal scrolling at 1024×768, or 24 px with Inter. |
| R-9 · Boundaries | Pass | Same content policy, sign-in checks and 14 actions. All observed app traffic stayed local. No hub, adapter, server or schema changes. |
| R-10 · Checks | Pass with Inter | 313 baseline cases, exactly ten superseded errors. Both helper programs exited 0. 16/16 mutations detected across 52 completed runs. |

## Approval safety

I compared the visible card, focus, hit target and SQLite rows at **1024×768 and 1440×900**. I used real keyboard, pointer and wheel input. The following reproductions did not need a programmatic click or a modified page.

1. Open `demo`. In both `demo` and `portfolio`, put a simulated Codex agent called `builder` in the first seat. Queue `portfolio / make docs`, `demo / make docs` and `portfolio / make list`, in that order.
2. With the first card in view, Tab to **Allow**. Press **End** and let scrolling finish. Only the third card is in view, including its heading, command, room and Allow button.
3. Press **Enter**. The first row becomes `allowed`, the other two remain `pending` and the third card stays in view. I reproduced this with Chromium 153 and 156. Page Down followed by Space also answered the hidden first card.
4. In a fresh queue, focus the first Allow and use the mouse wheel to scroll down one card. The fully visible second card says `builder` and `in demo`. The first card is entirely clipped. **Enter and Space each approved the hidden portfolio request** in separate trials. No visible decision appeared on the demo card.

[The focus handler](../../agent_room/static/app.js#L657-L664) scrolls a newly focused card into view. Scrolling alone can leave keyboard focus on the old button. [Its handler](../../agent_room/static/app.js#L691-L695) still submits that card's ID. AC-7 checks keys away from the button. The new R-3 tests never scroll a focused Allow out of view before activating it.

**Clear decided has a separate pointer problem.** Click Allow once, leave the mouse in place, Shift+Tab to Clear decided and press Enter. At both sizes, hit testing at the old click point changed from no button to the second request's Allow. Clearing itself made no second decision. [Manual clearing](../../agent_room/static/app.js#L635-L650) skips the hover protection used by timed removal.

**What passed.** Ordinary double clicks decided one request. I withdrew the current request between mouse-down and mouse-up, added a fourth request and double-clicked at the old coordinates. The three remaining rows stayed pending through five seconds of hover. A denial in another tab between press and release also stood. Arrivals, withdrawal of another card, timed removal after leaving, mouse clearing, repeated Enter and withdrawal while Space was held did not produce an extra approval in the tested sequences. All 11 provider fixture cards matched the stored fields and values before I answered.

The other-room heading explicitly said **builder in portfolio wants to run this** and the list item's accessible name included the room. The labels followed room switches, even with identical provider, name, seat and command. Those labels could not help when the keyboard acted on a card the human could no longer see.

For acceptance, require deliberate activation of the visible request. When scrolling hides the focused action, retire that focus without arming its successor. Cover End, Page Down, wheel, Space release and keyboard clearing with assertions on both visibility and the exact decided row.

## History and layout

**Lost history.** I placed 201 rule denials of `make report` between two chat messages. SQLite retained all 201. The state and DOM each contained IDs 2–201, `older` was false and Show older messages was hidden, including after reload. [The answer query](../../agent_room/web.py#L203-L205) independently caps decisions at 200 while [the continuation flag](../../agent_room/web.py#L216-L217) counts only messages. The normal 205-message case loaded all 205 in order. A continuation must be available while either stream has older entries.

**Decision content.** The ordinary human, rule and withdrawal lines were chronological, one line each, with no invented file changes or counts. Literal markup stayed text. For the simulated docs server's search and write questions, both denials read `editor asked to use mcp__docs__elicitation Denied by you`. The expanded records contained both questions. [The summary](../../agent_room/web.py#L251-L256) has no primary field for this tool, so it loses what the user was asked to permit.

**Width.** I used an agent named `m` repeated 32 times and denied a command, file change and simulated WebSearch for `documentation index`. No search ran. The table gives measured `#log` scroll widths in CSS pixels as lines were added. The viewport of that element was 752 px. I confirmed the available horizontal travel by scrolling to the right edge, then repeated the check after reload.

| Chromium at 1024×768 | Command | + File change | + WebSearch | Final sideways travel |
| --- | ---: | ---: | ---: | ---: |
| 153, system Noto Sans | 754 | 777 | 810 | 58 |
| 156, system fonts | 754 | 777 | 810 | 58 |
| 153, Inter available | 752 | 752 | 776 | 24 |

[The decision row](../../agent_room/static/app.css#L132-L137) keeps the name and verb on one line and reserves minimum widths for the subject and attribution. The right edge clipped the decider. The original AC-13 fixture alone also scrolled 2 px on the default setup. The base revision passed that test on the same machine. The status words beside the long names remained on one line and the four redesigned dialogs fit.

**Styles and accessibility.** I compared computed values against [room.html](../../design/mockup/room.html) in light and dark at both sizes. At 1440×900 the sidebar measured 264.61 × 884 at (8, 8), the composer 720 × 98 at (496.30, 760). Sidebar, human message, request, composer, chip and Allow radii were 16, 18, 20, 22, 16 and 10 px. Dialogs had a 24 px radius and 22 px padding. New room and Add an agent were 452 px wide, Accounts 440 and Decisions and rules 540. The Allow width was 82.578 px in Noto Sans against 81 ± 1.5 px, and 81.578 px in Inter. Its padding and weight matched the mockup.

I checked 47 control instances per theme through Chromium's accessibility tree across the page and four open dialogs. All had names. The lowest sampled active text contrast, including placeholders, was 5.78:1 light and 5.68:1 dark. Disabled controls are excluded by the suite. With their 40% opacity included, I measured approximately 2.48:1 and 3.48:1 on disabled row buttons, below a literal all-text threshold.

**Identity and room status.** The first five colors differed and the sixth repeated the first. I tracked a second-seat writer through another room, a new agent, reload and a decision. Sidebar, chip, historical message and request kept the same color. Live faces changed eyes and displayed the state in words. The mockup uses still faces for historical messages. A remote room went from Working to Needs you, back to Working and then idle, retaining the last non-reasoning message. Two rooms retained separate drafts.

## Every existing M3 test compared with the base

I inspected the diff and compared methods by class, name and parsed body in [the base](https://github.com/smalllimez-oss/agent-room/blob/d3d0186b49cd615ed44bf7803310989056ccff3e/tests/m3_ui.py) and [the candidate](../../tests/m3_ui.py). Of 31 existing methods, nine bodies are unchanged and 22 changed. The nine are all five Access tests, the composer, whole command, button position after withdrawal and two-tab finality. Fourteen redesign tests were added from line 1040 onward.

The table covers all changed methods, including the shared running helper. Numbers are file line ranges, base → candidate. New imports, labels and helpers at 29, 35–41 and 104–134 support the extra fixtures, role labels, icon checks, dialogs, row expansion, radio choices and notes.

| Case | Lines | What changed and what the test proves |
| --- | --- | --- |
| AC-3 setup | 318–378 → 356–416 | Dialogs, provider and mode radios, approval and mode prose, Start via expanded row. All nine launches, invalid forms, retained inputs, lock conflicts and mismatch refusal remain. |
| AC-4 live disabled | 380–401 → 418–442 | Sidebar notice, Accounts and agent dialogs, explicit Approved wait. Still checks refusal and the fake executable that records any accidental launch. |
| AC-5 conversation | 405–430 → 446–471 | Opens the note field and uses Assumes. Message order, reasoning fields and collapse checks remain. |
| AC-6 delivery | 432–443 → 473–484 | Row control and Working. Still checks delivery before the turn ends. |
| AC-6 pause | 470–490 → 511–531 | **Less specific.** Still checks remaining turns, queue, pause, resume and delivery. The old `0 of 1` checked the total as well. The new zero-turn sentence would accept a wrong total. The exact pair remains available in the title. |
| AC-7 all decisions | 494–538 → 535–579 | Updated mode, room and scope labels, note helper and scope mapping. Same fixture answers, keys, values, records, replies and persisted scopes. |
| AC-7 keyboard | 540–552 → 581–594 | Opens the note and uses new labels. Same key matrix and pending checks. A focused but hidden Allow remains outside its scope. |
| AC-8 redaction | 567–575 → 609–617 | New global label. Same one-time approval and zero saved rules. |
| AC-8 hostile text | 577–595 → 619–649 | Full payload and new preview checks, plus a positive control. The old blanket SVG ban now exempts the page's exact icon structure. The text checks include that literal shape. Script and request checks remain. |
| AC-9 newer deny | 624–638 → 678–692 | Renamed scope control. Older request still has to obey the denial. |
| AC-9 rule list | 640–659 → 694–714 | **Weaker.** The old complete JSON subject bounded the command. The new separate substrings in one row allow a prefix match. Replay, removal, renewed prompting and history checks remain. |
| AC-10 running helper | 663–668 → 718–723 | **Broader.** Working or Needs you replaces running. I observed Needs you matching with an idle simulated agent and a pending request. This alone no longer proves a turn is running. |
| AC-10 stop | 670–676 → 725–731 | Expands row for Stop. Process exit and reason remain. |
| AC-10 interrupt | 678–709 → 733–764 | Expanded controls and Idle. Withdrawal, delivery, PID, resume and alert checks remain. |
| AC-10 stopped or refused | 711–729 → 766–784 | Row controls. Still checks that the agent stays down. |
| AC-10 stop after exit | 731–749 → 786–804 | Row controls. Still checks the final stop, launch set and adapter count. |
| AC-10 interrupt ineffective | 751–775 → 806–830 | Row controls. Early, ignored and late-exit cases and final stop remain. |
| AC-10 dead hub | 777–791 → 832–847 | Expands row for recovery. Human confirmation and restart checks remain. |
| AC-11 attached | 793–839 → 849–893 | Desktop checkbox, expanded row and revoke control. No Start, one-time display, later absence and revocation remain. |
| AC-12 disconnect | 843–876 → 897–930 | Stopped capitalization. Timing, disabled controls, history, old access and process checks remain. |
| AC-13 keyboard | 885–903 → 939–957 | Idle capitalization. Same keyboard flow. |
| Demo | 905–952 → 959–1006 | Row controls and Idle. Same script, decisions, interrupt, completion and clean exit. |
| AC-13 fit | 954–977 → 1008–1037 | Stopped and Needs you reflect actual states. Replaces retired containers, opens the row and checks four dialogs. Keeps both long names, whole-line status, overflow and control-name assertions. |

I tested the AC-9 assertion on an isolated copy of a real rule row. Changing only the displayed `make 1` to `make 10` passed all four new text checks. The original full subject would fail. The live row itself was correct. Require an exact match on the rendered command field and verify the field name separately.

The other two changed files under `tests/` were [m3_demo.py](../../tests/m3_demo.py#L21-L28), four printed instructions only, and [m3_mutations.py](../../tests/m3_mutations.py#L22), which increases the suite timeout from 400 to 900 seconds. That relaxes the time bound for the longer suite. The cases and detection rules are unchanged.

## State, sign-in and M3 protections

Only the three static files and [web.py](../../agent_room/web.py) changed under `agent_room/`. The added data comes from room statistics, a 200-character non-reasoning preview, room-local agent positions, classified and formatted stored input, rule subjects and decision summaries. No new write route exists. The original dispatch, invitation, cookie, sign-in, action and stream methods have identical parsed bodies. The action table and policy headers have no diff.

- I built state with SQLite `query_only` enabled for pending and decided requests and a second room. Database dumps, change counts and pending IDs were unchanged. A synthetic credential marker stayed redacted in messages, previews, nested input, decisions, rules and the rendered page. The other room's answer list stayed separate. A number above JavaScript's safe integer range retained its exact digits.
- A failed sign-in stopped both reads and all 14 actions before dispatch. The M3 access cases passed. A fresh tab sharing the cookie stayed signed out across retries and reload, with no tab secret and no change to the sessions or outstanding invitation. A fresh invite authorized the second tab. Both invited tabs still worked after reload. Cookie possession alone did not supply, reset or replace a tab secret in these checks.
- Hostile text remained text in the M3 cases, including the new decision and room previews. Both launcher contexts stayed on loopback. The instrumented theme and dialog runs contacted only the hub origin. Disconnect disabled the controls, and a separate stream interruption preserved a draft and delivered it once after recovery.

## Runs and reproducibility

Linux x86-64, CPython 3.12.14, SQLite 3.53.1, locked UI group, Playwright 1.63.0 and Chromium headless shell 153.0.8010.0. I repeated keyboard clearing, keyboard scrolling and the width example in system Chromium 156.0.8078.79. For the Inter run I exposed the font named by the mockup to the browser via a temporary Fontconfig file. The page, tests and tolerances were unchanged.

- **Default fonts.** `python -m unittest -v tests.m3_ui` passed 41/45. AC-13, R-2 and the demo also failed in a focused rerun and the initial mutation control. The demo timed out when the face in chip `c` intercepted Playwright's checkbox action. A normal pointer click toggled the label successfully. The base passed its demo and fit tests on the same browser. The mutation runner correctly stopped before scoring any cases on this control.
- **Pre-existing navigation timing.** The fourth failure, AC-6 pause, passed alone. I delayed a routine state read for demo, clicked tight, then released the read. On both revisions the URL selected room 2 but demo remained current after two reads. A second click worked. This explains how a check expecting one turn can see demo's ten turns. I excluded this from redesign-specific findings.
- **Inter.** The unmodified `tests.m3_mutations` control passed all 45 UI tests and all 13 baseline suites after the designated exclusions. `MUTATION_JOBS=2 python -m tests.m3_mutations` exited 0. All 343 source fragments matched exactly once. All 52 mutation runs completed and 16/16 cases were detected. AC-1/2 caught W1–W10, including both tab-secret cases. AC-10 caught I1/I2 and AC-9 caught V1. The gate and shutdown tests caught H03e, M01b and M01c. AC-6 also failed under W9 and AC-5 under I1/I2. None of the detection claims depends on those extra failures.
- **Baseline.** I ran unittest discovery and the twelve named suites in the mutation catalogue. Of 313 cases, 303 passed. The only errors were the two superseded upgrades in `reverification_m1` and eight in `audit_m1_round2`, confirmed by `python -m tests.superseded`. That command and `python -m tests.audit_mutations` both exited 0.

Recheck the offscreen and stationary-pointer cases first. Then verify full history retrieval, decision text and long-name fit on both font configurations, restore the missing assertion precision and rerun the suites before accepting.
