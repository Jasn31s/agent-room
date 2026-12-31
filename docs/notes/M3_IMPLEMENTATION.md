# M3 implementation: the web UI against simulated CLIs

**Followed by [M3_REMEDIATION.md](M3_REMEDIATION.md)**, which corrects AC-13 and the cookie risk listed at the end. This
report describes `8929f73` and is otherwise unchanged.

Status: implemented on branch `claude/serene-ramanujan-f97d00`, 2026-12-21, following [M3_PLAN.md](M3_PLAN.md) as
approved at `9eb8885`. All 15 acceptance criteria pass at `8929f73`, with one approved exception to AC-14 (below).
**Live provider execution stays disabled:** M3 does not touch the M2 gate, and the page has no way around it.

To try it: `uv run --locked python -m tests.m3_demo`, then do what it prints.

## What was built

| Unit | What it does |
|---|---|
| `agent_room/web.py` | The access checks, the two reads (`api/state`, `api/changes`) and the table of 14 actions, each one Hub method with the arguments it may be given |
| `agent_room/static/` | The page: agents and set-up on the left, the conversation in the middle, the permission queue on the right. Plain JavaScript, system fonts, nothing loaded from outside the hub |
| `agent_room/__main__.py` | `python -m agent_room`: prints the one-time address, prints another on Enter, stops every agent on Ctrl-C |
| `agent_room/server.py` | Paths under `/ui/<random>/` go to `web.py`; open change streams end when the server exits |
| `Hub.interrupt_agent`, `Hub.revoke_rule` | Decisions 2 and 3 of the plan |
| `tests/m3_ui.py` | 30 Playwright tests, AC-1 to AC-13 and the demo |
| `tests/m3_demo.py`, `tests/m3_mutations.py` | The demo, and the 14 mutation cases |

There is no new runtime dependency and no schema change.

## Acceptance criteria

Runtime: Linux x86-64, CPython 3.12.13, SQLite 3.53.1, Playwright 1.63.0 with its headless Chromium 159.

| # | Proven by | Result |
|---|---|---|
| AC-1 to AC-13 | `tests.m3_ui`: each test is named after its criterion | 30 run, 30 passed |
| AC-14 | The thirteen M1 and M2 suites; `tests.superseded`; `tests.audit_mutations` | 313 run, 303 passed, exactly the 10 superseded errors; both programs exit 0. One existing test was edited (below) |
| AC-15 | `MUTATION_JOBS=4 … -m tests.m3_mutations` | 14 of 14 detected in 50 suite runs, none hung; unmutated control clean; all 341 fragments match exactly once |

The mutations ran at `7a6d4bf` plus `tests/m3_mutations.py`. `8929f73` adds only that file, ARCHITECTURE and README.

| Case | Noticed by |
|---|---|
| W1 cookie check | `test_ac1_every_wrong_way_in_is_refused`, `test_ac12_disconnect_and_restart` |
| W2 `Host` check | `test_ac1_every_wrong_way_in_is_refused`, `test_ac1_an_address_signs_one_browser_in_once` |
| W3 foreign `Origin` | `test_ac1_every_wrong_way_in_is_refused`, `test_ac2_another_local_page_gets_nothing` |
| W4 missing `Origin` | `test_ac1_every_wrong_way_in_is_refused` |
| W5 single use | `test_ac1_an_address_signs_one_browser_in_once` |
| W6 the cookie's path | `test_ac1_an_address_signs_one_browser_in_once`, `test_ac2_another_local_page_gets_nothing` |
| W7 framing | `test_ac2_another_local_page_gets_nothing` |
| W8 unlisted arguments | `test_ac1_every_wrong_way_in_is_refused` |
| I1 withdrawal of approvals | `test_ac10_interrupt` |
| I2 relaunch only after the interrupt's own exit | `test_ac10_an_agent_stopped_or_refused_meanwhile_is_not_started_again` |
| V1 revocation | `test_ac9_rules_are_listed_and_can_be_revoked` |
| H03e, M01b, M01c | `remediation_m1`; `remediation_m1` and `remediation2_m1`; `remediation2_m1` |

## Departures from the plan

- **One existing test was edited, with approval.** `test_a_closed_hub_refuses_every_operation_with_a_hub_error`
  (`tests/remediation2_m1.py`) lists the public methods of `Hub` exactly, so AC-14's "No existing test is edited" and
  the two new methods could not both hold. `interrupt_agent` and `revoke_rule` were added to its list, so it now
  checks that they refuse on a closed hub too.
- **Order.** The permission queue came with steps 2 and 3 (`5d1b3f1`), and `244ca77` holds steps 4 and 5 before that test
  was settled: the baseline has one failure there. It is clean again from `6f96f81` on.
- **AC-13.** The suite finds buttons and fields by role, label or accessible name, but opens the collapsible sections by
  their visible text.

## Found and fixed on the way

- **An attach token stayed in the page for a moment after Done.** The page cleared it on the dialog's `close` event, which
  the browser sends only after hiding the dialog. It is now cleared in the click itself.
- **Tests that did not wait for the page** failed now and then under load (AC-5, AC-6, AC-9 and AC-12). They now wait for
  what they act on.

## Not checked

- Any browser but Chromium, and any screen reader. AC-13 checks names, roles and the announcement text, not how it sounds.
- A real CLI. Interrupt and approvals rest on hand-written fixtures, as M2's do.
- The rest of the M1 and M2 mutation catalogue: its fragments were matched against the source, not run.
- The risks the plan accepts still stand. In particular, a page on another port still receives the cookie if it is opened
  on the exact random path; the AC-2 test records that.
