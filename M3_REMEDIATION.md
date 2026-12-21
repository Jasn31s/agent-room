# M3 remediation: long names (AC-13) and the page's cookie (AC-2)

Status: correction on branch `claude/serene-ramanujan-f97d00`, 2026-12-21. It answers the HOLD in
[M3_VERIFICATION.md](https://github.com/smalllimez-oss/agent-room/blob/ad9f357/M3_VERIFICATION.md)
(`audit/m3-independent` at `ad9f357`) and follows [M3_IMPLEMENTATION.md](M3_IMPLEMENTATION.md). The audit branch is
unchanged, and acceptance remains with the verifier. Live provider execution stays disabled.

| Commit | Content |
|---|---|
| `1491f0a` | AC-13: long names wrap |
| `d12af95` | AC-2: the cookie alone opens nothing |
| this report's commit | `M3_REMEDIATION.md`, a pointer at the top of `M3_IMPLEMENTATION.md`, a README link |

## 1. AC-13: long names

**Cause.** Names had no way to break. The report's case was the agent's heading. Account names overflowed the same panel,
and names in the heading of a request and of a message overflowed theirs.

**Correction.** Long words wrap on the whole page (one inherited rule in `app.css`), and an agent's status is never split.

**Regression.** `test_ac13_nothing_scrolls_sideways` now has the report's agent, `documentationintegrationreviewer`, and
the widest name, 32 times `m`, for a room, an account and the agent that asks. Both agents' statuses must be whole and in
view at 1024×768. It fails without the correction. The report's own script, run with the test as it was at `c580552`, now
passes. With the current test that script cannot run: the test already adds an agent of that name.

## 2. AC-2: a stolen cookie

**What was possible.** A local server opened on the page's exact path is sent its cookie, and a program holding the cookie
could send any `Host` and `Origin`, and so approve a request.

**Correction.** Opening the one-time address now gives the tab a secret as well as the cookie.
- It comes in the body of that answer, never in an address. The page keeps it in `sessionStorage` and takes the used token
  out of the address.
- Every request under `api/` needs the cookie and, in the header `X-Agent-Room-Secret`, a secret given out with that same
  cookie. This includes reads and the change stream, which the page now reads with `fetch`.
- Only the one-time token leads to a secret. The page itself, asked for with the cookie, holds none.
- The hub keeps hashes only, in memory. A restart ends every session, as before.

**What changes for the human.** Each tab signs in for itself: a new tab on the bare address says that it is not signed in,
and Enter in the terminal prints an address for it. A reload keeps the tab signed in. Signing in a second tab does not
shut out the first, because the browser keeps its cookie and gets one more secret.

**Tests.**
- **AC-2** takes the cookie from the request that the other local server received. With the right `Host` and `Origin`, and
  with no secret, an empty one, the cookie itself or another session's, it gets 401 for deciding, starting an agent,
  issuing a token, the state and the stream. It gets no secret and no new session from the page or from a wrong or empty
  token. The request stays pending, and the human's own tab then allows it.
- **AC-1** adds a missing, empty, wrong and mismatched secret, and the secret without the cookie. A new test covers reload,
  a bare tab and two tabs in one browser. **AC-12** shows that cookie and secret together are worth nothing after a restart.

**What remains.** That server still receives the cookie; it is no longer worth anything alone. A program that can read
the browser's storage or memory has both halves (ARCHITECTURE §9, threat model).

**Departures from M3_PLAN.md.** Decision 1 accepted this risk for M3 and named a second secret as the alternative; it is now
built. AC-1's "signs the browser in" now means one tab of it.

## Checks

At `d12af95` with a clean tree: Linux x86-64, CPython 3.12.13, SQLite 3.53.1, Playwright 1.63.0, headless Chromium 159.

| Check | Result |
|---|---|
| `tests.m3_ui` | 31 run, 31 passed (one new test) |
| The thirteen M1 and M2 suites | 313 run, 303 passed, exactly the 10 superseded errors |
| `tests.superseded`, `tests.audit_mutations` | exit 0, exit 0 (10 of 10 detected) |
| `tests.m3_mutations` | 16 of 16 detected in 52 suite runs, none hung; unmutated control clean; all 343 fragments match exactly once |

Two cases are new, because this changes who may approve: `W9` (the cookie is enough) and `W10` (any session's secret will
do). AC-1 and AC-2 notice both. No M1 or M2 test was edited.

**Not checked:** any browser but this Chromium. The report's note that AC-2's framing check misreads Chromium 156's own
error page is not addressed.
