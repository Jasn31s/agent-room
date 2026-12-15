# Agent Room · Independent M1 audit

**Disposition — hold M1 acceptance.** The hub reused an approval for a different request, delivered a turn after a stop and an account change, and stored a valid attach token that a test pasted into a message. The recipient received that token. Those observations contradict the permission, account and storage guarantees in `ARCHITECTURE.md:24–30,425–435,503–521,634–658,758`. Fix the authorization and lifecycle issues before involving native agents.

The report groups **10 high, 7 medium and 4 low** findings by correction. Two additional risks are labeled theoretical at the end.

**Revision** · [smalllimez-oss/agent-room at c04296e](https://github.com/smalllimez-oss/agent-room/tree/c04296ec857babc6fd54dda8045e5de5deb29d3b) · `claude/nifty-tesla-62iqin` · 15 December 2026

## What was verified

| Check | Observed outcome | Interpretation |
|---|---|---|
| Original suite, locked dependencies | **18/18 passed** on two clean baseline runs | The reported test count is reproducible. The assertions cover only part of §12. |
| Independent suite | **8 passed, 34 failed** out of 42, same failed methods on three consecutive runs | Each failure is an unmet invariant. Several failures share a cause. Some exercise the Python API directly. |
| Original suite against ten independent mutations | **7 detected, 3 missed** | Each variant ran all 18 tests. Independent controls detected each of the three surviving changes. |
| Opus's specific seven mutations | **Unverified** | No mutation list, script or log in this revision or its history. The branch and mutation searches found no matching GitHub discussion. The independent run cannot establish which changes Opus tested. |

I read `ARCHITECTURE.md:1–833`, the README and project metadata, every M1 module, the migration and every original test and helper. I used an isolated worktree at `c04296ec857babc6fd54dda8045e5de5deb29d3b` on Cloud Linux with CPython 3.12.14, SQLite 3.53.1, uv 0.13.9, mcp 2.3.0, httpx2 2.18.1, Starlette 1.10.0 and uvicorn 0.57.0. The lockfile and tracked source stayed unchanged.

All tests used disposable databases, inert command strings, locally generated test tokens and synthetic markers. HTTP tests ran on loopback. The fake adapters never executed proposed commands. No real credentials, private thoughts, provider accounts, native adapters, UI or Mac were used. No production edit, merge or M2 work was performed.

### Reproduction

From the audited revision with the two accompanying files under `tests/`, run each command separately. The middle command exits nonzero on this revision by design. The `audit_` names keep the checks separate from baseline discovery.

```sh
uv run --locked python -m unittest discover -s tests -t .
uv run --locked python -m unittest -v tests.audit_m1
uv run --locked python -m tests.audit_mutations
```

To run one check, use its method name, for example `uv run --locked python -m unittest -v tests.audit_m1.Audit.test_stop_during_start`. **A** followed by a number below is the exact starting line of a test in `tests/audit_m1.py`. The probe at `tests/audit_m1.py:23–108` controls when a fake acknowledges startup, delivery or termination. It uses events to order operations. `hub.py`, `server.py`, `fake.py`, `sanitize.py` and `migrations/001_init.sql` are relative to `agent_room/`. **Design** refers to `ARCHITECTURE.md`. Source locations point to the audited commit.

**High** indicates a demonstrated failure of an authorization, account isolation or confidentiality guarantee. **Medium** indicates a reliability, integrity or test gap, or a control with a narrower prerequisite. **Low** indicates a limited internal or resource-management issue. Findings describe observed M1 outcomes. Where real-world impact depends on an adapter, caller or environment, I state that dependency explicitly.

## High severity

### H01 · Redaction merges distinct remembered approvals

**Confirmed** · `hub.py:390–405,432–447` · `sanitize.py:13–25,36–40` · Design 519–521, 650–655 · **A179**

Two different synthetic command strings both became `inspect [REDACTED]`. After the human remembered the first one, the broker granted the second without a new decision. The actual command stayed different. The design explicitly compares sanitized subjects, which conflicts with its exact-match guarantee.

**Correction.** Keep the safe display value. If redaction changes the action's identity, disable remembered allows for that request, including manually added rules, and require a fresh approval. Invalidate ambiguous existing allows. Preserve deny precedence and keep originals out of storage.

### H02 · Built-in allows run before denies, and literal Unicode paths escape comparison

**Confirmed** · `hub.py:370–388,402` · `server.py:53–60` · Design 586, 655–658, 671–677 · **A188, A522**

The room tool returned allow both with an exact agent deny and with a literal reference to the hub home. Separately, a configured profile directory containing an accented character matched an allow even though the request named the protected directory exactly. JSON escaping changed the representation used for the check. These are broker decisions. The room tool did not open files.

**Correction.** Evaluate hard denies first, then applicable explicit denies, then allows. Walk actual string fields for protected path references before serialization. Normalize configured and literal paths consistently. Keep native sandbox enforcement for paths computed at runtime. If room messages are intentionally exempt from path rules, narrow and document the exception explicitly.

### H03 · The broker can grant unverified actions or decisions

**Confirmed at the broker boundary** · `hub.py:375–410,420–442` · `server.py:55–60` · Design 604, 611–617, 647–650 · **A197, A206, A530**

An empty tool name and a non-string command both entered the human queue. A synthetic Codex file-change request for a read-only reviewer inherited a global allow. The broker never consults `permission_mode`. The human method accepted the string `"false"` as a truthy grant. Only the Python boundary was tested for that value. No UI exists, and the native Codex request mapping remains unverified.

**Correction.** Validate a small set of normalized action types and their required fields before rule matching. Treat provider extensions explicitly and deny unclassified requests. Apply a non-overridable read-only file-change denial. Require an actual Boolean human decision, and allow at the gate only on explicit `True`. Preserve legitimate native capabilities by identifying action types at the integration boundary.

### H04 · Cancellation and write failures leave durable allows or stranded requests

**Confirmed** · `hub.py:38–40,400–442` · Design 576–577, 647–650 · **A213, A220, A235**

- A rule-evaluation exception returned deny but left an unreachable `pending` row. The existing test at `tests/test_hub.py:104–110` checks only the returned tuple.
- A temporary SQLite trigger rejected the decision update. One remembered allow was already committed, the waiter remained unfinished and the request had vanished from `pending`.
- Cancelling the waiter and deciding before its cleanup ran left status `allowed` and one global allow. Waiting for cancellation cleanup first rejects the decision correctly (**A166**).

**Correction.** Check that both the waiting future and the database row are still pending. In one transaction, conditionally transition exactly one row and write any remembered rule. Resolve the future only after commit. On failure roll back, deny the waiter, and reconcile any unfinished row when storage permits. Expire cancelled requests before accepting a decision.

### H05 · An unverified launch can already use room tools

**Confirmed over MCP HTTP** · `hub.py:94–104,168–186` · `server.py:22–27,33–60,79–91` · Design 534–549, 622–640 · **A246**

A fake held its startup report, successfully wrote one structured summary through the real server, then returned no report. The hub refused the launch, yet the summary remained. The token is registered to permit MCP connection during startup, and the server gives that identity tool access immediately. The test exercised room writing. Gate calls share the missing readiness check, but no native action was run.

**Correction.** Permit the connection and necessary handshake or discovery while starting. Require a verified current launch for tool execution, rechecking state and profile at dispatch. Keep the attached, messaging-only path separate. Revoke launch access synchronously on cancellation or refusal.

### H06 · Stop and cancellation lose ownership of a starting adapter

**Confirmed** · `hub.py:160–199,292–298` · Design 425–433, 634–640 · **A260, A268**

The test held the startup handshake, stopped the agent, moved its provider lock to the alternate profile and released the old handshake. The old adapter registered, reached `running` and received **one queued turn**. In a separate cancellation test, state stayed `starting`, the token still resolved, and the fake had never been stopped. The startup coroutine owns the only adapter reference until verification completes. `CancelledError` skips the ordinary exception handler.

**Correction.** Register the in-flight launch before the first await. Make stop invalidate that launch and join or cancel its startup. Clean up on cancellation and propagate cancellation after cleanup. Before registration and dispatch, recheck the launch identity, stop flag and current provider lock. A prior launch must never overwrite a later decision.

### H07 · The provider lock becomes movable before termination is confirmed

**Confirmed** · `hub.py:19,117–127,188–206` · Design 428–435 · **A285, A295**

Both a blocked stop and a stop that raised allowed the human to switch to a different account. The hub removed the adapter and set an inactive state before awaiting termination. The failure path logged the exception and lost the handle. Actual simultaneous native processes were outside M1 testing.

**Correction.** Reserve the provider through a stopping state. Release only on confirmed exit. Keep failed stops visible and retain their handles for cleanup. Reject profile changes and conflicting starts while termination remains uncertain. Never fall back to another profile.

### H08 · A violation does not immediately prevent further delivery

**Confirmed** · `hub.py:184–186,214–241,292–298` · Design 634–640 · **A305, A313**

A violation during startup was recorded and ignored because the adapter was absent from `adapters`. A matching report subsequently produced `idle`. With a live adapter, immediately after `emit(violation)` returned, the token still resolved and the fake accepted one more message before the scheduled stop ran.

**Correction.** On violation, immediately invalidate the launch, block routing, revoke its token and deny pending requests. Defer only the potentially blocking process cleanup. Apply the same lifecycle checks to exit events and ignore events belonging to superseded launches.

### H09 · Credentials reach persistence, error text and peer messages

**Confirmed with disposable tokens** · `hub.py:146–157,169–183,208–210,245–249,336–337,400–401,420–447` · `server.py:57–60` · Design 287–300, 503–512, 536–545 · **A355, A363, A370, A379**

| Path | What the test observed |
|---|---|
| Failed startup | The adapter's exception containing its token was copied into `agents.state_reason`. |
| Refused report | The launched token appeared in both SQLite and the raised `HubError`. Scrubbing the separate system message did not protect these copies. |
| Decision and rule metadata | A synthetic bearer value survived in the human note, the returned denial reason and, in a separate check, a rule's tool field. |
| Attached session | Creation stored only a hash. After the test deliberately included the bare attach token in message text, it appeared in both SQLite and the recipient's inbox. A routine attach alone did not leak it. |

**Correction.** Store stable error codes and sanitized, allowlisted details. Validate tool identifiers, sanitize human notes before storage and response, and keep exception text out of user-visible errors and logs unless sanitized. Use a recognizable format for newly issued room credentials and redact it on every output path. For existing attach tokens, compare hashes of candidate strings without retaining plaintext. Revoke and replace any credential known to have escaped. Provide a human revocation path for attached agents.

### H10 · Raw event retention defaults to keeping unfamiliar fields

**Confirmed with synthetic events** · `sanitize.py:13–29,56–77` · `hub.py:214–232` · Design 400–402, 503–517 · **A387**, positive control **A153**

Four markers reached SQLite in one raw event. They represented an unclassified thinking delta, a camel-case encrypted field, a live token used as a mapping key, and a lowercase bearer scheme. The sanitizer visits string values, keeps mapping keys and strips only selected reasoning shapes. The standard raw Codex content and recognized protected fields were removed in the control. Whether any native CLI emits the tested variants is unverified.

**Correction.** Persist only known-safe fields of classified event types. Discard unclassified thought content and unfamiliar raw payloads by default. Preserve explicitly identified summaries and numeric usage. Sanitize or reject unsafe keys as well as values, normalize field aliases, and match bearer schemes case-insensitively. Add synthetic fixture tests before accepting any new raw field.

## Medium severity

### M01 · Shutdown closes SQLite while tasks still own it

**Confirmed** · `hub.py:168–186,233–241,449–454` · `tests/util.py:40–43` · Design 523–529, 647–649 · **A321, A538**

Immediately closing after an exit event produced `Cannot operate on a closed database.` in the background task. Closing during a held launch also caused a SQLite programming error, left a token entry, registered an adapter after shutdown and never stopped it. The existing teardown closes the hub while the MCP server can still accept calls.

**Correction.** Set a closing flag and reject new work first. Resolve outstanding permissions as denies, invalidate starts, stop adapters, drain owned tasks and inspect their exceptions before closing SQLite. Coordinate server shutdown without waiting for a blocked approval before denying it. Make concurrent close calls idempotent.

### M02 · Opening a second hub resets a live owner's state

**Confirmed under a second open** · `hub.py:60–78,117–127` · `tests/test_hub.py:202–217` · Design 53, 473–475, 523–527 · **A330**

A second Hub on the same directory treated the first as crashed and allowed its active provider lock to move. The first still held its fake adapter. The design intends one owner. Two objects sharing a file reproduced this incident without requiring a second operating system process. The restart test actually creates this overlap.

**Correction.** Obtain an exclusive process-level lock on the home before recovery or migration. Refuse a second owner. Test crash recovery in a subprocess whose death releases the lock, then open a new server and verify it uses the new hub.

### M03 · A rejected send can leave a deliverable message

**Confirmed** · `hub.py:38–40,245–250,255–273` · `migrations/001_init.sql:49–55` · Design 321–323, 361–366 · **A431**

A repeated recipient in a three-entry target list raised a uniqueness error after one message and one delivery had committed. The later recipient was skipped. The message event was already queued. A retry can duplicate part of the send.

**Correction.** Validate or deduplicate recipients before writes. Commit the message, all deliveries and any human budget reset in one short transaction. Publish events and schedule deliveries after commit.

### M04 · Sender progress and turn accounting depend on a recipient's acknowledgement

**Confirmed with delayed or failed acknowledgements** · `server.py:33–37` · `hub.py:271–273,292–324` · Design 336–345, 361–373, 551–562 · **A447, A457, A467**

The sending coroutine was still waiting after the delivery was durably queued. Cancellation left the recipient `running` with no accepted turn or scheduled recovery. A definite pre-acceptance failure consumed the only credit. The next post paused the room with zero accepted turns. Failed human steering did recover on the next idle event (**A510**).

**Correction.** Return the committed message ID and let one tracked delivery task per recipient own acknowledgement and cancellation. Keep unacknowledged rows queued. Reserve credits atomically and restore them on definite non-acceptance, accounting for any intervening human reset. If acceptance is uncertain, reconcile state or stop safely before redelivery. Avoid holding SQLite transactions across awaits.

### M05 · The pause applies inconsistently to pulls and wake-up

**Confirmed** · `hub.py:269–272,286–290,305–314,328–337` · Design 344–345, 368–373 · **A486, A490**

When a one-turn room paused, a pull still returned the held peer message and marked it delivered. A separate run showed that a human message to B cleared the pause but left idle A's queued turn stranded. Explicit resume pumps every agent. The finite-budget HTTP test stopped correctly (**A405**). Pulls alone did not demonstrate an infinite sequence of new turns.

**Correction.** Use one pause policy for both push and pull. Retain held peer deliveries until continuation. When a human message resumes a paused room, schedule all eligible idle inboxes, while preserving human steering and the existing per-room budget.

### M06 · Existing home permissions are trusted

**Confirmed for directory mode** · `hub.py:60–64` · Design 106–115 · **A342**

A pre-existing test directory with mode `0755` remained `0755` after the hub opened its database. The configured `0700` mode applies only at creation. The test observed the directory mode only. Actual third-party file access depends on parent permissions, file modes and the process umask.

**Correction.** Verify ownership and permissions before opening the database. Refuse unsafe directories or repair them only when appropriate for a dedicated, user-owned directory. Keep database and sidecar files private.

### M07 · Several acceptance claims exceed what the tests assert

**Confirmed by source review and mutation** · Design 548–549, 705–715, 758

| Existing location | Evidence and limitation | Recommended test |
|---|---|---|
| `tests/test_e2e.py:110–118`, `server.py:51–55,79–90` | Any exception passes. The test calls a room-only tool on the gate, where a missing tool can fail independently of authorization. P1 survived. | Assert the HTTP status directly for each identity and endpoint, as in **A110**. Include a valid gate call as a positive control. |
| `tests/test_hub.py:193–217`, `tests/util.py:27–28` | The old server remains bound to the abandoned hub. Assigning its URL to the new hub does not retarget it. The restarted fake sends no network request. | Retain pending-expiry coverage, then start a fresh server, verify old launch rejection, resume and pull multiple queued messages over HTTP (**A128**). |
| `tests/test_hub.py:48–57,98–110`, `tests/test_e2e.py:94–96` | Selected successful paths miss refusal metadata, cancellation and decision persistence. Waiting for eventual refusal also misses the intervening turn. | Assert database status, token validity and permitted effects at the transition boundary, as in **A213, A313, A355, A363, A370, A379, A387**. |
| `tests/test_e2e.py:34–40,98–107`, `tests/test_hub.py:131–143` | The checks use one peer record or one pulled message at a time. P2 and P3 survived. | Pull six summaries and at least two queued messages together. Assert cap, order and no replay. **A128** and **A153** cover order and the history cap. |
| `tests/test_hub.py:147–153`, `tests/test_e2e.py:12–18`, `hub.py:51–56` | The envelope fixture uses a human sender. The scripted recipient searches the entire text for a role substring. The test proves escaping of selected tag text. Semantic resistance to instructions in message bodies remains untested. | Use an agent sender and inspect the outer sender and role separately from the body. Keep authorization entirely server-side. |

## Low severity

### L01 · Internal callers can provide a sender from another room

**Confirmed in Python only** · `hub.py:255–268,275–279` · `migrations/001_init.sql:39–55` · Design 321–326, 536–537 · **A440**

A post using room A and a sender from room B arrived in A under the other room's agent name. The current MCP wrapper derives both values from one authenticated row (`server.py:33–37`). I found no demonstrated path for an MCP caller to choose an arbitrary sender.

**Correction.** Derive the room from the authenticated sender in the hub, or check membership before inserting. Keep the human entry point explicit.

### L02 · The peer summary projection exceeds its documented limit

**Confirmed** · `hub.py:339–366` · Design 384–395, 404–406 · **A398**

A valid structured record returned 2,012 content characters to a peer, excluding JSON overhead. The implementation limits individual fields and returns five recent records correctly (**A153**). Each structured peer result lacks an overall 2,000-character limit.

**Correction.** Preserve the complete validated record for the human. Build a bounded peer projection with all five field names where supplied, intentional truncation and a visible truncation indicator. Measure content without cutting encoded JSON.

### L03 · Invalid budget values can defeat arithmetic

**Confirmed with an invalid Python argument** · `hub.py:131–135,305–314` · `migrations/001_init.sql:16–23` · Design 368–373 · **A496**

SQLite accepted an infinite floating-point budget. One peer turn left the stored value unchanged at infinity. This is a configuration boundary defect. An agent cannot set the budget over the current MCP surface. The test ran exactly one turn.

**Correction.** Accept a bounded integer only, define whether zero means manual-only and reject other types, negative values and nonfinite numbers. Reinforce the invariant with a SQLite type and range check.

### L04 · Idle resources and test setup grow unnecessarily

**Confirmed by source inspection and a two-launch check** · `hub.py:68–73,169–171,192–195,208–210,245–249,409` · `sanitize.py:36–40` · `tests/util.py:21–43` · `tests/test_hub.py:11–13`

Every start adds a plaintext token to `live_secrets`. Stop removes the hash mapping while the original value remains in the scrub set. Each text scrub scans the accumulated set. M1 also queues UI notifications without a production consumer. Every tier-0 case starts HTTP and leaves a temporary directory, even for pure sanitizer tests. In a fresh hub I started and stopped the same fake twice. After each stop, the active token count was zero. The scrub set grew from one to two entries and the unread event queue from three to six. Memory pressure was not measured.

**Correction.** Use identifiable credential formats and hash-based checking to allow safe retirement of plaintext values. Bound or coalesce notifications and use SQLite as the durable source. Give pure tests a lightweight fixture, start HTTP only where needed and register temporary directory cleanup.

## Independent mutation evidence

The runner at `tests/audit_mutations.py:15–65` imports one module per fresh subprocess, changes a single expression in memory, runs all original tests, and reports failures and errors. It rejects an incomplete baseline. It also applies the relevant independent passing control to each surviving variant. The labels below identify this audit's cases. The seven detected changes include broad failures such as refusing every launch. They do not constitute an exhaustive mutation score.

| Case | Location | In-memory change | Original tests affected | Independent control for survivors |
|---|---|---|---:|---|
| M1 | `hub.py:180` | Refuse every startup report | 13 | — |
| M2 | `hub.py:387` | Return deny on every remembered rule match | 1 | — |
| M3 | `hub.py:54` | Replace sender name with sender kind | 1 | — |
| M4 | `hub.py:314` | Debit two credits per turn | 1 | — |
| M5 | `hub.py:75` | Mark interrupted requests denied at restart | 1 | — |
| M6 | `sanitize.py:67` | Discard the safe summary along with raw content | 1 | — |
| M7 | `hub.py:125` | Prevent any subsequent provider lock change | 2 | — |
| P1 | `server.py:87` | Return 403 instead of 401 | **0** | **A110 failed** |
| P2 | `hub.py:25` | Return only one recent summary | **0** | **A153 failed** |
| P3 | `hub.py:278` | Return queued messages newest first | **0** | **A128 failed** |

## What worked and what remains uncertain

- **Observed controls.** Missing, unknown and stopped-launch credentials received 401. The gate rejected attached and spawned Codex identities with 401. Valid room messages carried the authenticated sender (**A110**). Reopening with a new server preserved ordered attached deliveries, resumed the stored session and issued a fresh launch token (**A128**). Recognized sensitive fields were stripped, five summaries were returned in order and the structured ask survived (**A153**).
- **Observed controls.** Normal cancellation expired the request and the active provider lock held (**A166**). A real HTTP ping-pong stopped after the human turn and one automatic turn (**A405**). Failed steering recovered on idle (**A510**). A room deny beat an agent allow for an ordinary command (**A548**). Restart invalidated the previous token, and moving the Codex lock invalidated the attached binding (**A558**). I found no automatic account rotation or fallback in `hub.py:108–186`.
- **Theoretical risk · Medium.** `hub.py:174–185` trusts equality with an adapter-supplied expectation. The fake always expects a nonempty mode dictionary (`fake.py:26–42`). A future adapter could supply matching empty or incomplete configurations. A failure with a conforming native adapter has not been demonstrated. Before accepting native reports, require a known version and nonempty provider-specific fields and test missing, mistyped and contradictory settings against Design 626–640.
- **Theoretical risk · Medium.** `hub.py:214–236` identifies events only by agent ID. A late session, text or exit event could be attributed to a subsequent launch if a future adapter outlives its stop. The shipped fake normally joins its task (`fake.py:69–73`). Bind callbacks to a launch generation and test late events after restart.
- **Unverified assumptions.** No conclusions about actual vendor sandbox strength, account identity inside Desktop, native event shapes, CLI version drift, provider-specific approval responses, Mac behavior or legal terms follow from these tests. The architecture reserves these checks for later milestones (Design 432–435, 753–764, 821–833). No live credential leak, external impersonation, real file change or infinite default-budget conversation was demonstrated.

## Suggested correction order

1. Close the broker and disclosure gaps in H01–H04 and H09–H10. Protect hard denies and remove the use of redacted strings as authority.
2. Give each launch one owner across startup, verification, violation, stop and shutdown. Preserve the account reservation until termination and prevent a second hub from taking over a live database. Cover H05–H08 and M01–M02 together.
3. Make delivery insertion atomic and acknowledgement independent from the sender. Reconcile budget and pause handling, secure existing homes and retain the regression controls.
4. Rerun the two suites separately. Confirm the three original blind spots now fail under mutation. Resolve any intentional contract changes explicitly in the architecture before treating an invariant as superseded.
