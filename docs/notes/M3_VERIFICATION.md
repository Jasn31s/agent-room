# Agent Room M3 independent verification

**HOLD** at `c58055221a9e5ccd697999604a55f377ed9cdd73` on `claude/serene-ramanujan-f97d00`.

**AC-13 fails with a valid agent name.** At 1024×768 the Agents panel hides the end of the name and its status until the user scrolls sideways. The repository's own layout assertion fails with that agent present. To clear the hold, wrap long names so the status stays visible, add the regression case below and rerun the M3 checks.

**Fix the cookie risk before live use.** Decision 1 and the Risks section in the [approved plan](M3_PLAN.md) explicitly accept the known-path case for simulated M3. I treat it as a live-use blocker only. The literal “never” in AC-2 overstates the protection.

## Reproducing the hold

1. In the simulated UI at 1024×768, use **Add an agent** in the test harness room named `demo`. Select the authorized Codex `sim` account and strict mode. Enter `documentationintegrationreviewer` and add the agent. The form and hub both accept this 32-character name.
2. Look at the left panel with its horizontal scroll position at zero. The name is cut off and “stopped” is out of view. The agent need not be running.
3. Measure the elements in [the AC-13 test](../../tests/m3_ui.py#L902-L917). I ran that test method unchanged after adding the agent through the UI in a scratch subclass. At line 914, the list of overflowing elements was `['crew']`. The assertion expects `[]`.

| Element | Client width | Content width | Horizontal travel |
|---|---:|---:|---:|
| Document | 1024 px | 1024 px | 0 px |
| Agents (`#crew`) | 231 px | 370 px | 139 px |

The original case uses the one-letter name `c` and long message and command bodies. It passes. The measurement deliberately includes the panel as well as the document. At this viewport [the grid](../../agent_room/static/app.css#L147) gives the panel 232 px. [The heading](../../agent_room/static/app.css#L47-L54) has no way to break an uninterrupted name. I reproduced the overflow on both Chromium builds below.

A minimal reproduction from the repository root also failed at line 914. It seeds the same agent directly and runs the original test.

```sh
.venv/bin/python - <<'PY'
import unittest
from tests import m3_ui

class WithName(m3_ui.Lasting):
    async def test_ac13_nothing_scrolls_sideways(self):
        self.hub.create_agent(self.room, "documentationintegrationreviewer", "codex", "sim")
        await super().test_ac13_nothing_scrolls_sideways()

unittest.main(defaultTest="WithName.test_ac13_nothing_scrolls_sideways")
PY
```

## Results against the plan

I checked [M3_PLAN.md at 9eb8885](https://github.com/smalllimez-oss/agent-room/blob/9eb8885/M3_PLAN.md) against the tree at `c580552`. The plan is unchanged. The sole difference from `8929f73`, the revision cited in [the implementation report](M3_IMPLEMENTATION.md), is the report itself.

| Criterion | Verdict | Evidence |
|---|---|---|
| AC-1 · Access | PASS | Both printed URLs worked in separate contexts. The first stayed signed in and Ctrl-C exited 0. Replay, wrong credentials or paths, Host and Origin errors, and extra sender arguments were rejected. The database comparison held. UI credentials got 401 at MCP. |
| AC-2 · Other local pages | PASS under Decision 1 | Ordinary navigation to the other port sent no UI cookie. The other page’s decision request got 403. The approval stayed pending and framing was blocked. The known-path case contradicts “never” as detailed below. |
| AC-3 · Setup | PASS | From an empty home all nine provider and mode combinations reached idle and satisfied their simulated CLI. Duplicate names, a second Antigravity account, a lock change while agents ran and a settings mismatch showed the reasons. Refused form entries remained. |
| AC-4 · Live gate | PASS | The bare and absolute paths to the test stand-in each produced `LiveProvidersDisabled`, with no execution marker. Browser requests stayed on loopback. I separately observed the two launcher contexts, seven loopback requests apiece. |
| AC-5 · Conversation | PASS | The six messages matched the M2 order with one page load. Both the provider summary and the structured reasoning expanded from collapsed disclosures. |
| AC-6 · Delivery | PASS | Delivery waited for CLI acceptance. A double click stored one message. Refusal retained text with a reason. Updates preserved focus and drafts. Resume restored credit. I verified separate drafts across rooms and all 205 messages after loading five older ones. |
| AC-7 · Decisions | PASS | I compared every displayed key and value to SQLite on all 11 human requests (2 Claude, 6 Codex, 3 Antigravity). CLI scripts completed with the selected replies. Denial notes, all three rule scopes and keys away from Allow were checked. |
| AC-8 · Display | PASS | All 200 lines, escaped controls and the sandbox flag were visible. A redacted allow created no rule. Markup remained text with no script or asset activity. Withdrawal kept the next Allow button in place. |
| AC-9 · Late decisions | PASS | The other tab updated within 2 s. A second decision got 409 and left the record intact. A newer deny prevailed at the CLI. Revoking displayed allow and deny rules returned the same requests to the human. |
| AC-10 · Controls | PASS | Stop ended each process. Interrupt expired the request without an allow and queued work proceeded. Codex and Antigravity kept their PIDs. Claude resumed the same session in a new process. Stop and refusal prevented relaunch. A crashed hub required exit confirmation. |
| AC-11 · Attachment | PASS | The one-time configuration cleared and stayed absent on reload. Later state responses omitted the token. The Desktop warning appeared and MCP messages flowed both ways. After Revoke, MCP returned 401. |
| AC-12 · Restart | PASS | In an additional timed run with a tab open, hub and server closed in 0.14 s and the disconnect alert appeared in 0.31 s from shutdown start. No visible form control remained enabled. A fresh hub relaunched nothing, rejected the old session and showed the same history at the new URL. |
| AC-13 · Keyboard and layout | FAIL | Keyboard send, allow, deny, focus, request status text and title count passed. I checked named controls and native disclosures in Chromium's accessibility tree. The suite uses visible text for some disclosures. The panel fails the width check above. |
| AC-14 · Baseline | PASS with approved edit | 313 run, 303 passed, exactly the ten superseded errors, zero other errors or failures. Both auxiliary programs exited 0. |
| AC-15 · Mutations | PASS | All 14 detected across 50 completed mutation runs. All controls passed with the expected exclusions. No timeout or missing result. All 341 fragments matched once. |

## What the other port means for live use

[The AC-2 fixture](../../tests/m3_ui.py#L240-L261) explicitly expects the cookie on the matching UI path and its absence on ordinary paths. The path is visible in browser history. Cookies have no port boundary. `HttpOnly` restricts script access, and `SameSite=Strict` does not separate these two ports. The [Origin check](../../agent_room/web.py#L93-L122) rejected the other page’s POST. Host and Origin supply no independent proof of human authority once a local program has the session cookie. I verified the fixture’s expectations without attempting to use a disclosed session.

**Require independent proof before enabling live agents.** An unpredictable per-session secret in `sessionStorage`, validated by the hub in a custom header, would close the described cookie-only approval path under the stated history-and-navigation assumptions. It would leave the cookie disclosure itself in place. The storage origin includes the port, and the browser does not automatically attach that value to navigation.

- Bind the secret to that session during one-time sign-in. Keep it out of addresses and logs. Possession of the cookie alone must never suffice to obtain, replace or recover it.
- Require both values on every state-changing API request, including decisions, rules and token issuance. Keep the exact Origin and Host checks and restrict cross-origin access. Protect sensitive reads as well. Native `EventSource` cannot add a custom header, so account for that if protecting the change stream.
- Preserve refresh and second-tab behavior deliberately. Storage is tab-scoped and a new sign-in must not strand an existing tab. Check missing, wrong and mismatched secrets, independent tabs, reload and invalidation after restart. Each new tab should use a trusted sign-in flow if it has no secret.

This mitigates the stated case. It cannot isolate a browser from arbitrary code with the user's access to its profile, storage or running process. That remains a limit of [the §9 threat model](../ARCHITECTURE.md#9-supervised-permissions).

## Baseline and scope of edits

I compared every pre-existing path under `tests/` in every commit from the plan base `fb38e6d` to `c580552`. All 53 entries were identical at `fb38e6d` and `9eb8885`. Exactly one changed during M3, in `6f96f81`. [The closed-hub test](../../tests/remediation2_m1.py#L940-L966) added `interrupt_agent(a)` and `revoke_rule(1)` to the refused operations. Removing just those entries in an in-memory syntax tree comparison produced the original tree. Public-method equality and the `HubError` checks remain intact. The test passed.

The three additions are `tests/m3_ui.py`, `tests/m3_demo.py` and `tests/m3_mutations.py`. Looking back one commit further to accepted M2 (`8bfb7bf`) also shows a comment-only edit to `tests/remediation_mutations.py` in `fb38e6d`. It predates M3. The adapter gate, fakes and fixtures are unchanged in M3.

I ran all 13 entries of `tests.remediation_mutations.SUITES` separately, including `tests.m2_remediation`. The eight M1 suites had 235 passes in 245 tests. The five M2 suites passed all 68. The two errors in `reverification_m1` and eight in `audit_m1_round2` matched `tests.superseded.SUPERSEDED` by full test ID. The independent audit mutations gave M1–M7 failure counts of 13, 1, 2, 6, 1, 1, 2 and P1–P3 counts of 2, 1, 2 with one failure per positive control.

## AC-15 mutation evidence

I ran the 11 new mutations against the full 30-test UI suite and the three existing server mutations against each of the 13 baseline suites. The 14 unmutated control suites ran first. The runner excluded the superseded IDs and would reject a timeout. All 341 catalogue fragments matched exactly once. Only the 14 cases selected by the plan were executed for AC-15.

| Mutation | Detection in a completed suite |
|---|---|
| W1 | AC-1 access and AC-12 restart |
| W2, W4, W5, W8 | AC-1 access or single-use sign-in |
| W3, W6 | AC-1 and AC-2 |
| W7 | AC-2 framing |
| I1, I2 | AC-10 interrupt withdrawal and prevention of relaunch after stop or refusal, respectively |
| V1 | AC-9 rule revocation |
| H03e | `remediation_m1` required an explicit true result |
| M01b | `remediation_m1` and `remediation2_m1` checked shutdown with blocked and in-flight requests |
| M01c | `remediation2_m1` checked shutdown with an in-flight request |

## Test environment and reproduction

I used a clean worktree of the pinned commit with the locked UI group, CPython 3.12.14, SQLite 3.53.1 (confirmed by Python and SQL) and Playwright 1.63.0 on Linux x86-64. Only simulated CLIs ran. I checked the accessibility tree and announcement text without a screen reader.

The browser CDN returned 403. I pointed Playwright's scratch browser directory at Chromium Headless Shell 153.0.8010.0 from `@sparticuz/chromium@153.0.0`, in the same 153.0.8010 series requested by the installed Playwright. The implementation report lists Chromium 159. With the dedicated shell, the unmodified UI suite passed **30/30**, including the demo.

In an earlier run on system Chromium 156.0.8078.79, 29/30 passed. AC-2 counted the browser's own “127.0.0.1 is blocked” heading as UI. I inspected the frame and found a browser error document with no Agent Room heading, UI fieldset or buttons. Testing for application content would make this check portable. An initial control run on that browser also flagged AC-5 once. It passed in the standalone run and the headless shell controls. I discarded that failed control run and counted no mutations from it.

### Main commands with headless Chromium installed

```sh
uv sync --locked --group ui --python 3.12
.venv/bin/python -m unittest -v tests.m3_ui
.venv/bin/python -m tests.superseded
.venv/bin/python -m tests.audit_mutations
MUTATION_JOBS=2 .venv/bin/python -m tests.m3_mutations
```
