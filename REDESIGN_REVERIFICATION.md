# Redesign re-verification

**HOLD** on [`d2c585518384dc1a4ac887753344f0338596b4b6`](https://github.com/smalllimez-oss/agent-room/commit/d2c585518384dc1a4ac887753344f0338596b4b6) · `claude/serene-ramanujan-f97d00` · [previous review](REDESIGN_VERIFICATION.md) at `1b0e920` · [M3 base](https://github.com/smalllimez-oss/agent-room/commit/d3d0186b49cd615ed44bf7803310989056ccff3e)

Both isolated UI runs passed 96/96. I could no longer reproduce the offscreen approval, pointer shift onto Allow, missing history, indistinguishable questions or horizontal overflow. **R-1 remains open.** The rule-display assertion still accepts a different command. A line break is enough. The page displayed the correct text in my checks.

## R-1 · A reproducible loss of precision

I used a separate hub for each revision and added five agent-scoped `commandExecution` rules for `c` in `demo`. The five subjects are distinct in SQLite. I opened the rules UI in each build, checked the actual text against the value supplied, then applied each build's AC-9 display check for `make 1` to each row. The decision, agent, room, tool and field name were the same. I read raw text separately to confirm the exact value each page displayed. No command was executed. The table shows escaped strings so the whitespace is visible.

| Actual command | [Base check](https://github.com/smalllimez-oss/agent-room/blob/d3d0186b49cd615ed44bf7803310989056ccff3e/tests/m3_ui.py#L651-L654) | [New check](https://github.com/smalllimez-oss/agent-room/blob/d2c585518384dc1a4ac887753344f0338596b4b6/tests/m3_ui.py#L711-L717) |
| --- | --- | --- |
| `"make 1"` | Match | Match |
| `"make 10"` | Reject | Reject |
| `"make\n1"` | Reject | **Match** |
| `"make\t1"` | Reject | **Match** |
| `"make 1 "` | Reject | **Match** |

The old check included the JSON quotes and escaped newline. The new `to_have_text([f"make {n}"])` trims and normalizes whitespace. That loses a meaningful distinction between a single command and two lines. I also reproduced the original `make 10` substitution on a copy of a rendered row, and the candidate correctly rejected it. The added R-7 test compares raw text for its own examples, which do not include this case.

**To close R-1**, keep the field and row checks and compare the raw list after the row appears, for example `self.assertEqual(await rule.locator("dd").all_text_contents(), [f"make {n}"])`. Add a negative control with the embedded newline.

### Review of the existing tests

I compared parsed methods and read the changed hunks against both pins. All 31 original M3 tests remain. Nine bodies are unchanged from the base. Of the 22 adapted tests, only the pause and rule-list tests changed again after the HOLD, along with the shared running helper. The [previous comparison](REDESIGN_VERIFICATION.md#every-existing-m3-test-compared-with-the-base) details the other adaptations.

* [AC-6](https://github.com/smalllimez-oss/agent-room/blob/d2c585518384dc1a4ac887753344f0338596b4b6/tests/m3_ui.py#L512-L538) checks the visible sentence and the exact remaining and total credits at each step. A wrong total failed the title check. With a delayed state read pending, one click selected the one-credit room and it stayed selected after both responses.
* [AC-10](https://github.com/smalllimez-oss/agent-room/blob/d2c585518384dc1a4ac887753344f0338596b4b6/tests/m3_ui.py#L727-L735) requires an enabled Interrupt, a running agent in the hub and an anchored state label. I put a request on an idle agent. Its label was “Needs you” but there was no enabled Interrupt and its state was idle, so it could no longer satisfy the helper.
* The setup, mode, live-provider refusal, conversation, delivery, approval, scope, renewal, withdrawal, process, attachment, reconnect, keyboard, demo and fit checks retain their prior outcomes. The text-rendering test checks complete strings, including literal icon markup, and has a separate positive control. Fit still checks the two long names and now includes all four dialogs.
* All 14 earlier redesign tests remain and 51 were added. The hover check covers both decision buttons and their drawn rectangles. [R-2](https://github.com/smalllimez-oss/agent-room/blob/d2c585518384dc1a4ac887753344f0338596b4b6/tests/m3_ui.py#L1119-L1136) now measures Allow against an independently rendered mockup button in the same browser within 0.1 px and checks the right edge, vertical position and height within 1.5 px. This replaces the fixed 81 px width and left coordinate. It preserves the mockup comparison across fonts.
* Under `tests/`, the only other differences from the base are four demo instructions and the mutation runner's per-suite ceiling, 400 → 900 → 1,800 seconds. That is a looser harness deadline. No mutation case or scoring logic changed.

## R-3 · Which request got the decision

I repeated the old scenarios outside the repository suite at **1024×768 and 1440×900**. In `demo` I queued `portfolio / make docs`, `demo / make docs` and `portfolio / make list`. Both rooms had a simulated first-seat Codex agent named `builder`. The first heading said “builder in portfolio wants to run this” and its accessible name included the room. The local card identified demo in the tool line. I checked the active element, visible card ID, button bounds and hit target against all three database statuses. I used browser mouse, wheel and keyboard input.

| Exercise | Result |
| --- | --- |
| Tab to Allow, End then Enter, Page Down then Space, wheel down one old card height then Enter or Space | In eight fresh queues the first short card stayed visible and focused. Only the first request was allowed. Scrolling did not expose another card. |
| Focus a long request's Allow or Deny, wheel up until hidden, then Enter, Space or release an already held Space | All 12 trials left all three pending. Focus returned to the card. Neither action was visible or focused. |
| Click Allow, keep the pointer still, Shift+Tab to Clear decided, press Enter | Focus went to the request area. The stationary pointer hit Add a note at both sizes. A double click there left both other rows pending. |
| Hold Space while switching cards, withdraw between down and up, or switch and click the old coordinates immediately | No successor was approved. Withdrawal stood. Arrival of a fourth card during an intentional press still allowed only the original one. |
| Drag a real conversation scrollbar to the usual Allow or Deny coordinates, with a request arriving during the drag or after release | In eight trials, even moving one pixel and clicking there left all three pending. I verified actual scroll offsets with scrollbars enabled. |
| Drag a tall request's own scrollbar to its footer and click without another move | All four clicks counted on the first try. The card had scrolled 1,183 px or 1,051 px. Only the indicated decision was recorded. |
| Show next by keyboard, immediately click the previous coordinates, then deliberately approach and click the new button | The early click did nothing in four trials. One fresh click after the new card settled answered the second ID, for Allow and Deny at both sizes. |
| Normal visible actions | All 28 trials at the two sizes gave the expected single decision. I used single clicks at center and near the upper and lower edges, double clicks, Enter, Space and held Enter. The key trials used the second card after Show next. |

I also repeated the original keyboard, wheel and clearing sequence and the 12 hidden-button trials in system Chromium 156. The results agreed with Chromium 153. For a separate first-click check I moved the mouse toward the far corner, resized the viewport and approached Allow or Deny in one step. Where the viewport put the button below the fold I first scrolled it into view. All 24 first clicks counted across Noto Sans and Inter, including 700×560 and 390×740 as well as both target sizes.

The [transition guard](https://github.com/smalllimez-oss/agent-room/blob/d2c585518384dc1a4ac887753344f0338596b4b6/agent_room/static/app.js#L679-L709) intentionally ignores presses during the initial settling period of at least five frames and 60 ms from the first frame. [The handler](https://github.com/smalllimez-oss/agent-room/blob/d2c585518384dc1a4ac887753344f0338596b4b6/agent_room/static/app.js#L890-L899) rechecks visibility and position before dispatch. I counted a normal activation only when the button was in view and available for input. These results cover the listed scenarios and browsers.

## R-4 and R-8 · History and fit

* I inserted 201 rule denials of `make report` between two messages. The initial 200 lines contained 199 decisions and the last message. `older` was true. Show older messages restored the first message and all 201 IDs in sequence, exactly once, and then disappeared. I repeated this after reload. The visible list and database agreed.
* The two simulated docs-server questions now say “Allow the docs server to search?” and “Allow the docs server to write?” in their respective lines. Both name the editor, server and human decision. Expanded records retained both questions. A literal `make <notes>` was text.
* At 1024×768 I repeated the name of 32 `m` characters and the command, file-change and simulated WebSearch denials. No search ran. With both Noto Sans and Inter the log measured **752 px available, 752 px content, 0 px horizontal travel** after each decision and on reload. Previously the log scrolled 58 and 24 px respectively. The original long-content case and all four dialogs fit.
* I checked 47 control instances per theme in the accessibility tree. All were named. The lowest sampled active text contrast was 5.78:1 light and 5.68:1 dark. The existing test excludes disabled controls. Disabled row buttons still measured about 2.48:1 and 3.48:1 with opacity included, below 4.5:1 if that requirement includes inactive controls.

## Read boundary and execution

Only the three static files and [web.py](https://github.com/smalllimez-oss/agent-room/blob/d2c585518384dc1a4ac887753344f0338596b4b6/agent_room/web.py#L174-L285) changed under `agent_room/`. The Python diff adds queries, merges message and decision history and formats stored values. Existing methods outside `_state` and `_request` have identical parsed bodies. The three new helpers format fields, rule input and summaries. The imported `_action` classifies tool names. The action table, sign-in, cookie handling, stream, policy, hub, schema and adapters are unchanged.

I built state with SQLite `query_only` enabled for pending and decided requests and a second room. Database dumps, change counts and pending IDs stayed unchanged. A synthetic redaction marker was absent from state and page text, including previews, rule fields, decisions and nested inputs. A large integer retained its exact digits. The other room's answers and decisions stayed separate. With a failed sign-in, both read endpoints and all 14 actions returned 401 before dispatch. The theme and dialog check contacted only the hub origin.

## Suite results

On Linux x86-64 as UID 1000 I used CPython 3.12.14, SQLite 3.53.1, the locked UI dependencies, Playwright 1.63.0 and Chromium headless shell 153.0.8010.0. I ran `python -m unittest -v tests.m3_ui` unchanged. I used a temporary Fontconfig file to expose Inter only in the Inter runs. Chromium's platform-font inspection confirmed the actual font used by Allow.

| Font | Allow width | First run with other tests active | Isolated full rerun |
| --- | ---: | --- | --- |
| Default Linux, Noto Sans | 82.578 px | 95/96, conversation | **96/96** in 740.896 s |
| Inter | 81.578 px | 95/96, demo | **96/96** in 703.321 s |

The two initial failures were five-second waits for simulated agent b's `pytest -q` request. The snapshots showed b working. The default-font conversation test also failed when selected alone while other workloads were running. Both complete reruns passed without skips or timeout changes. All 30 R-3 tests passed in all four runs. I found no recurrence of the chip intercepting a click in the demo.

This recheck covers the prior failures, approval behavior, existing test strength, read boundary and both UI configurations. I did not rerun the separate R-10 baseline and mutation matrix. I used only simulated CLIs and disposable hubs. The report is the only file added to the audit branch.
