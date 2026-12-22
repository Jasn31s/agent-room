# Agent Room M3 independent re-verification

**ACCEPT** for simulated CLIs at [`9dc81a3548a865bca9c4a1cd4aa055671b02b882`](https://github.com/smalllimez-oss/agent-room/commit/9dc81a3548a865bca9c4a1cd4aa055671b02b882) on `claude/serene-ramanujan-f97d00`.

The AC-13 hold is cleared. The Agents panel fits at 1024×768, and the browser cookie alone no longer authorizes an approval. I found no regression in the M3 or baseline checks. Live providers remain disabled.

I tested the pinned commit directly. Its only changes from `d12af95` are documentation. The audit branch retains the original report and adds this re-verification. All code links below point to the tested revision.

## AC-13 · The original failure is fixed

I ran the original layout method from `c580552` against the revised UI at 1024×768. I used both ways of adding `documentationintegrationreviewer` from the [first verification](M3_VERIFICATION.md), once through the form and once through the hub. Using the old method matters because the new test already creates that agent.

| Agents panel | Available width | Content width | Horizontal overflow |
|---|---:|---:|---:|
| `c580552` in the original report | 231 px | 370 px | 139 px |
| `9dc81a3` in both reproductions | 231 px | 231 px | 0 px |

The original name wrapped onto two lines and its “stopped” status stayed fully visible on one line. I also ran the [expanded test](https://github.com/smalllimez-oss/agent-room/blob/9dc81a3548a865bca9c4a1cd4aa055671b02b882/tests/m3_ui.py#L954-L977) and independently launched simulated Codex with 32 consecutive `m` characters for the active account, room and agent. I checked the timeline, an open approval and the expanded panels. The agent name wrapped onto three lines and “idle” stayed on one. The document and all six measured panels fit. All four cases passed on both Chromium builds.

## AC-1, AC-2 and AC-12 · Cookie and tab secret

**The cookie alone cannot obtain, reset or substitute for the tab secret in the tested design.** A second local port can still receive the cookie on the exact matching path. The plan's literal “never receives” remains too broad. I followed [Decision 1](https://github.com/smalllimez-oss/agent-room/blob/9dc81a3548a865bca9c4a1cd4aa055671b02b882/M3_PLAN.md) and the stronger requirement in [the remediation](https://github.com/smalllimez-oss/agent-room/blob/9dc81a3548a865bca9c4a1cd4aa055671b02b882/M3_REMEDIATION.md) that every API request also require a matching secret.

| Question | Independent result |
|---|---|
| Can the cookie get a secret? | **No.** [Issuance](https://github.com/smalllimez-oss/agent-room/blob/9dc81a3548a865bca9c4a1cd4aa055671b02b882/agent_room/web.py#L95-L127) requires the current single-use invitation and consumes it before issuing a fresh secret. The ordinary page and its assets contain no secret. Invalid and reused invitations yielded no new session. |
| Can it reset a secret? | **No.** There is no cookie-based recovery or reset operation. With an unused invitation outstanding, a fresh tab in the signed-in browser stayed disabled through a stream retry and reload. I checked that the invitation, the server's complete session map and a pending decision were unchanged. The valid invitation then added one secret to the existing session and left the first one intact. |
| Can it bypass the check? | **No.** [The shared check](https://github.com/smalllimez-oss/agent-room/blob/9dc81a3548a865bca9c4a1cd4aa055671b02b882/agent_room/web.py#L103-L136) requires a secret registered for the presented cookie. I stubbed the authentication result to false in a separate unit check. Both reads and all 14 actions returned 401 without calling any handler. The [browser suite](https://github.com/smalllimez-oss/agent-room/blob/9dc81a3548a865bca9c4a1cd4aa055671b02b882/tests/m3_ui.py#L262-L314) separately exercised the actual check on state, changes, decisions, agent start and token issuance. Missing, empty, incorrect or mismatched proof failed. The request stayed pending until the signed-in tab decided it. |

The sign-in response had `Cache-Control: no-store` and `Referrer-Policy: no-referrer`. [The client](https://github.com/smalllimez-oss/agent-room/blob/9dc81a3548a865bca9c4a1cd4aa055671b02b882/agent_room/static/app.js#L61-L126) removes the invitation from the address and the temporary secret element from the page. It stores the secret in `sessionStorage` and supplies `X-Agent-Room-Secret` on reads, writes and the streamed fetch. Both authorized tabs still worked after reload. Restart invalidated the old pair.

A session can have several authorized tabs. This closes the reported cookie-only approval risk. It cannot protect against access to both values, an unused invitation or the browser’s storage or memory. The [same-user limit](https://github.com/smalllimez-oss/agent-room/blob/9dc81a3548a865bca9c4a1cd4aa055671b02b882/ARCHITECTURE.md#9-supervised-permissions) still applies.

## Regression checks

I ran the suites from a clean, detached checkout of the requested commit. Across the three remediation commits, the only test files changed were `tests/m3_ui.py` and `tests/m3_mutations.py`. All 30 original UI test methods remain. The new test covers separate tabs. The adapters, simulated CLIs, fixtures, MCP server, hub and schema are unchanged. The approved closed-hub edit in `6f96f81` is still the only change to a pre-M3 test since the plan base `fb38e6d`.

| Criteria | Result |
|---|---|
| AC-1 to AC-13 | **31/31 UI tests passed**, including the demo. AC-3 to AC-6 covered all nine provider and mode combinations, refusal of live providers, conversation and delivery. AC-7 to AC-11 covered approvals, rendering, rules, stop and interrupt for each provider, and attachment. The access, restart, keyboard and layout checks also passed. |
| AC-14 | **313 run, 303 passed.** M1 had 235 passes in 245 tests. M2 passed all 68. The two errors in `reverification_m1` and eight in `audit_m1_round2` matched `SUPERSEDED` exactly by full test ID. No other errors, failures or skips. Both `tests.superseded` and `tests.audit_mutations` exited 0. |
| AC-15 | **16/16 mutations detected** across 52 completed runs. All 14 unmutated controls passed with the expected exclusions. All 343 fragments matched once. No timeouts, missing results or survivors. |

Both [new mutation cases](https://github.com/smalllimez-oss/agent-room/blob/9dc81a3548a865bca9c4a1cd4aa055671b02b882/tests/m3_mutations.py#L34-L38) were detected by AC-1 and AC-2. W9 tests the requirement for a second value. W10 tests whether that value belongs to the right session.

I repeated the earlier independent checks. All 11 approval cards matched SQLite field by field. Both launcher contexts stayed on loopback. Two rooms retained their drafts and all 205 messages appeared in order after loading older history. Keyboard and accessible-name checks passed.

I also ended the new change stream with a draft open and the hub running. Controls disabled after 0.33 s. An update posted during the interruption appeared by 2.33 s from the start. The draft survived and sent once, with no new sign-in. In a separate shutdown run the hub and server closed in 0.18 s with a tab open.

### Runtime and limits

Linux x86-64, CPython 3.12.14, SQLite 3.53.1, locked dependencies and Playwright 1.63.0. I ran `tests.m3_ui` and the mutation suite on Chromium Headless Shell 153.0.8010.0, the same build used for the first audit. The remediation report lists Chromium 159. Only simulated CLIs ran. I inspected accessibility data without a screen reader.

I repeated the layout cases and the framing check on system Chromium 156.0.8078.79. The suite’s known [framing assertion](https://github.com/smalllimez-oss/agent-room/blob/9dc81a3548a865bca9c4a1cd4aa055671b02b882/tests/m3_ui.py#L293-L295) still counts the browser's own “127.0.0.1 is blocked” heading. I inspected the browser error frame and found no Agent Room heading, fieldset or buttons. This is a portability issue in the test. Checking for Agent Room content would avoid that false failure. The full AC-2 test completed on the primary headless shell.

### Main commands

With the locked UI environment active and the headless shell available to Playwright, I ran the 13 baseline entries of `tests.remediation_mutations.SUITES` separately, plus the following checks.

```sh
python -m unittest -v tests.m3_ui
python -m tests.superseded
python -m tests.audit_mutations
MUTATION_JOBS=2 python -m tests.m3_mutations
```
