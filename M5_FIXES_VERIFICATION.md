# M5 fixes independent verification

**HOLD** on `6763536090aa3bace2b948ffec586c495dfed2bd` from `claude/kind-clarke-l8i7ja`. I verified that M4 `3166b0bf346b1d05ddd3d1ea861bd62acb4a241d` is an ancestor and reviewed the changes against the [accepted plan](M5_FIXES_PLAN.md). Only this report changes on the audit branch.

The Codex adapter sent **accept** for a pending move after the human had denied edits to its source across the room. On resume, the hub told Claude to protect the wrong Git directory. Interrupt returned successfully while a command continued. Any one of these warrants a hold.

I used the real hub and adapters with simulated CLIs in temporary rooms. No vendor program started. D3 could not establish its required isolation here. Both binary hashes matched. I could not independently reproduce the builder’s offline results.

The supplied M5 suite passed all 38 tests on rerun. Additional checks exposed problems in **A2, A3, A6, B4, C1, C5 and C8**. The other 17 rows passed the code and simulated checks. D2 also falls short because the runner counts some failed chat starts as proof of a fix.

## Reproduced findings

Line numbers refer to `6763536`. I ran extra scenarios through `tests/m5_fixes.py:60–130,150–185` and `tests/m2_util.py:68–102` from standard input, without editing tests. The file-change observations below are decisions on the simulated JSON-RPC connection. I did not observe a vendor program applying a patch.

### 1. A3 — A later denial does not stop a pending move

`agent_room/adapters/codex.py:227–238`, `agent_room/hub.py:1582–1601,1618–1632`, `agent_room/adapters/jsonrpc.py:75–84`. Compare the rule at `ARCHITECTURE.md:1041–1052`.

I used the two-path move from `tests/m5_fixes.py:522–531` in a strict, shared folder. I allowed the source once. While the destination card was open, I denied a second agent’s request for the source using `hub.decide(rid, False, remember="room")` (`agent_room/hub.py:1655–1666`). A fresh check for the first agent returned `(False, 'remembered rule')`. I then allowed the destination. The pending move got `{"decision":"accept"}`. Repeating that move got `decline`. I saw the same stale decision with two separate files in one patch.

I also started with a remembered allow for the source and revoked it while the destination card was open (`agent_room/hub.py:1703–1738`). The pending request still got `accept` after I approved the destination. The recorded source decision cited the revoked rule. With a denial in force before the move began, the adapter correctly sent `decline`.

The adapter keeps only a Boolean for each completed check. The hub rechecks one card on handoff to the adapter, but the adapter gives Codex one answer after all cards. The earlier checks have gone out of date by then. The complete operation needs to satisfy the current policy when the final answer leaves.

### 2. A6 and restart — Restarting from another directory can point a room at the wrong project

`agent_room/hub.py:701–713,846–868`, `agent_room/adapters/__init__.py:55–62`, `agent_room/adapters/claude.py:59–60,101–107`, `agent_room/verify.py:206–215`.

I created a room with the relative path `project`, completed a Claude workspace turn, stopped it, closed the hub and reopened the same database from a different directory. I compared the generated settings with `git rev-parse --path-format=absolute --git-common-dir` in the agent's worktree.

| Start | Git reported | Claude received in `denyWrite` |
|---|---|---|
| First | `<base>/project/.git` | `<base>/project/.git` |
| Resume | `<base>/project/.git` | `<base>/second/project/.git` |

The resume succeeded and went idle despite the mismatch. I inspected the path, without attempting a branch change. The hub saves the spelling and resolves it against the current process directory on every launch. Git worktrees keep their original absolute location.

I also created a plain room with the relative path `notes` under one directory and restarted with a second directory containing another `notes`. The fake Codex resumed in the second folder. Claude reported its earlier conversation gone, cleared the ID, then started fresh in the second folder. I checked each child's `pwd -P`. The original folder and history were still present. The relative-path test at `tests/m5_fixes.py:264–277` stays in one directory. M4 already stored the relative spelling. M5 now uses the recalculated location for A6 as well.

### 3. C8 — Interrupt can succeed while the command continues

`agent_room/adapters/codex.py:131–137,183–189`, `agent_room/hub.py:52,909–928`, `agent_room/static/app.js:231–234`.

I used the simulated running command from `tests/m5_fixes.py:971–989` with a 12-second delay before creating a marker. The fake acknowledged `turn/interrupt`, sent `turn/completed` with status `interrupted`, then stopped processing input using the fixture's wait step (`tests/fakes/_scenario.py:204–206`). With the normal hub deadline, Interrupt returned without error at 10 seconds, state `idle`, cleanup count 0. The marker was absent at return and present at 13 seconds. With the cleanup handler active, the count was 1 and the marker never appeared.

The adapter sends the cleanup request. When it goes unanswered, the hub reports the problem only if the agent is still running. Turn completion has already changed the state to idle. A finished turn does not establish that its commands stopped.

### 4. B4 and C1 — Loss of the first Claude init can strand the inbox or lose continuity

`agent_room/adapters/process.py:29,60–74`, `agent_room/adapters/claude.py:147–152,189–207,214–218`, `agent_room/hub.py:1006–1008,1183–1205,1239–1254`, `agent_room/sanitize.py:101,243–248`.

* I sent the normal queued and started notices, a first `system/init` with a valid session ID and a 1,050,000-character tools entry, then the replay and a successful result. The first answer appeared. When I checked 1.6 seconds after another human message, the hub state was idle, both deliveries were queued, the child had received one user line and the launch was still offering that first turn. The reader drops the oversized init. The sole delivery task has no remaining timeout on the event that records the session. Stop and Start sent **both** messages together, including the one already answered. A 32-character entry delivered and answered both exactly once.
* With an empty or 201-character ID on a small init, I saw `delivered` with no ID in the database. Restart used `--session-id`. A valid ID used `--resume`. The adapter signals that the ID was recorded even when the hub discarded it.

These are simulated boundary conditions. The implementation report mentions oversized results at `M5_FIXES_IMPLEMENTATION.md:264–265`. Losing an init has a different effect, including possible repeat work after restart.

### 5. A3 — An addition can become a replacement after the card appears

`agent_room/adapters/codex.py:231–238`, `agent_room/hub.py:1505–1514,1578–1599`.

I requested an add for an absent file in a plain room, created an ordinary file of that name while the card was pending and allowed the displayed `add`. The adapter sent `accept`. With the same file present from the outset, the card said `replace`. The adapter samples existence once. The later check compares path strings, which remained the same. There was no approval for a replacement. Whether a vendor would overwrite the intervening file was not tested.

### 6. C5 — A long partial answer can hide the entire failure

`agent_room/adapters/codex.py:173–189,208–214`, `agent_room/sanitize.py:251–253`, `agent_room/hub.py:1032–1033`.

I repeated the expired-login case from `tests/m5_fixes.py:897–918` with a normal answer of 100, 19,999 and 20,000 characters before the failure. Each run ended idle with one chat message. The short one included the error. Both long ones stored 20,000 characters with no error text. The existing answer cap is documented at `M5_FIXES_PLAN.md:218–219`. Appending the new failure notice before applying that cap loses the notice itself.

### 7. B4 — Codex can forget the wrong conversation

`agent_room/adapters/codex.py:80–87`, `agent_room/hub.py:1023–1024`, `M5_FIXES_PLAN.md:242`.

I kept the fake's saved `thr_demo` file and varied the resume error. An unrelated error preserved the ID. Code `-32603` with the missing-rollout text for `thr_demo` and code `-32600` naming a different thread both cleared it. The next launch sent `thread/start`. The adapter checks only for the substring `no rollout found`. The plan specifies the missing-thread error for the conversation being resumed. I injected these responses. Their occurrence with the pinned binary is unknown.

### 8. A2 and startup — Deep folders can prevent Codex from launching

`agent_room/adapters/codex.py:28–32,62–65`, `agent_room/adapters/process.py:43–46`, `agent_room/hub.py:835–840`.

I opened a plain Linux directory with 160 nested components named `projectpart`. The valid 1,942-byte path produced a single 162,889-byte `projects=` argument because it repeats every ancestor. Process creation raised `OSError(7, 'Argument list too long')` before the fake started. The room showed `start failed (OSError)`. At 120 components the argument was 93,409 bytes and Codex started. Claude started at both depths. This is a host argument limit. Dropping ancestors would break A2.

### 9. A3 — Incomplete change details still get an approval card

`agent_room/adapters/codex.py:227–238`, `agent_room/hub.py:236–252`, `agent_room/web.py:220–223`.

With a simulated change containing only a path, the card's stored input had `change: null` and `diff: null`. Allow returned `accept`. A normal item showed its kind and text. The hub requires only the path to classify a file change. This is a malformed-input case, distinct from the valid multi-file and replacement cases above.

## All 24 rows

**Pass** means the code and simulated checks satisfied that row in this review. Real-program behavior remains unverified throughout. **Hold** identifies additional cases above, even where the supplied test passed. The last column gives the test definition lines in [tests/m5_fixes.py](tests/m5_fixes.py) and the registered case ranges in [tests/m5_mutations.py](tests/m5_mutations.py). The ranges describe the catalogue. The D2 section identifies which runs finished. In the source column, `claude.py` and `codex.py` are in `agent_room/adapters/`. Other production files are in `agent_room/`.

| Row | Result | What I checked | Source | Test lines / registered cases |
|---|---|---|---|---|
| A1 | Pass | User-only settings, user hook ran, no project hook, helper, server or command grant on start or resume | `claude.py:104–109` | 456 / A1a–A1l (12) |
| A2 | Hold · 8 | One untrusted table for the resolved folder and ancestors, including linked and trusted subfolders. Own config unchanged. Argument length can block startup | `codex.py:28–32,62–63` | 483 / A2a–A2n (14) |
| A3 | Hold · 1, 5, 9 | Delete, add, replacement, both move paths, full diff, protected text and changed links. Later changes can invalidate what the person saw | `codex.py:227–238`, `hub.py:1505–1535,1575–1601` | 512 / A3a–A3y (25) |
| A4 | Pass | Claude asks for WebFetch. Codex requests cached search even over a live setting | `claude.py:52–55`, `codex.py:75` | 600 / A4a–A4j (10) |
| A5 | Pass | Exact 11 tools, eight in read-only, inbound refusal, isolation denial and helper creation hook | `claude.py:27–38,52–56,109` | 613 / A5a–A5p (16) |
| A6 | Hold · 2 | Normal, linked, separate and absent Git directories. Filesystem restrictions enabled. Wrong common directory on relative restart | `claude.py:59–60,102–103`, `verify.py:206–215` | 632 / A6a–A6l (12) |
| A7 | Pass | Both closed roots and project memory and launch files, including unusual account names and nested folders | `claude.py:34–55,101–107` | 662 / A7a–A7p (16) |
| A8 | Pass | `client_composed: true` on peer, human and steering messages | `claude.py:139–146` | 687 / A8a–A8j (10) |
| A9 | Pass | Apps disabled at start and resume, no simulated connector calls | `codex.py:71,80–82` | 702 / A9a–A9d (4) |
| A10 | Pass | Automatic sandbox command allowance off in strict and read-only, denial preserved the file | `claude.py:57–60` | 709 / A10a–A10g (7) |
| B1 | Pass | Ordered version, effective mode and gate checks, 60-second window, refusal and queue retention, later mode mismatch | `claude.py:80,113–136,201–204`, `hub.py:812–844` | 255, 264, 279, 299, 312 / B1a–B1t (20) |
| B2 | Pass | Whole sorted sandbox object and all four overrides. Missing, unknown, looser and scalar reports refused | `codex.py:18–22,55–57,76–77,93–94` | 331, 348 / B2a–B2k (11) |
| B3 | Pass | Exact Claude Code 2.1.358 and Codex 0.180.0, including rejection of nearby and suffixed versions | `claude.py:23,115,123–125`, `codex.py:17,89–94` | 362 / B3a–B3i (9) |
| B4 | Hold · 2, 4, 7 | Empty starts, first-turn persistence, true missing histories and fresh retry work. Wrong directory or ambiguous session evidence can lose continuity | `claude.py:201–213`, `codex.py:80–87,125–127`, `sanitize.py:243–248` | 377, 414 / B4a–B4q (17) |
| B5 | Pass | `excludeTurns: true` on resume with simulated 2 MiB history | `codex.py:80–82` | 440 / B5a–B5c (3) |
| C1 | Hold · 4 | Slow thinking, queued steering, stop, crash, replay and missing queue acknowledgement. First-session wait can strand delivery | `claude.py:139–159,189–207` | 721, 755, 770, 786, 810 / C1a–C1t (20) |
| C2 | Pass | Gate timeout 604,800,000 ms. Accelerated late approval and 120,000-character file worked. Large serialized answers omitted the input | `claude.py:32,97–99`, `server.py:88–91` | 831, 844 / C2a–C2j (10) |
| C3 | Pass | Room approval mode set on both launches. Hub still rejected a prohibited message | `codex.py:78–82`, `hub.py:1265–1279` | 861 / C3a–C3c (3) |
| C4 | Pass | Time and suggestions ignored for matching allows and denials. Changed permissions prompted again | `codex.py:23–24,224–226`, `hub.py:196–211` | 874 / C4a–C4g (7) |
| C5 | Hold · 6 | Async question appeared during the turn. Short login and limit errors appeared. Long partial output hid the error | `codex.py:171–189,208–214` | 897 / C5a–C5i (9) |
| C6 | Pass | Full room tool name, both instruction filenames and Claude room server `alwaysLoad` | `server.py:20–27`, `claude.py:32,97–99,109`, `codex.py:70` | 920 / C6a–C6l (12) |
| C7 | Pass | Claude background work and Codex goals disabled. Waiting turn went running and accepted Interrupt | `claude.py:58,189–195,201–218`, `codex.py:71–73` | 933, 945 / C7a–C7l (12) |
| C8 | Hold · 3 | Both helper settings off, experimental API on, ordered interrupt and cleanup calls. Unconfirmed cleanup can look successful | `codex.py:66–74,131–137`, `hub.py:909–928` | 971 / C8a–C8o (15) |
| C9 | Pass | Host tool denial and other error responses correlated and recorded. Reading continued during blocked writes and Stop completed | `claude.py:165–170,185–188,228–235` | 992, 1008, 1020 / C9a–C9o (15) |

As a separate positive control I ran 12 chats, both providers × three modes × plain folder or Git worktree, with absolute project paths and separate default account directories. I stopped them before any message and restarted the hub, then queued and delivered a first turn. After another hub restart, each resumed with the same ID and produced exactly two replies for two deliveries. This separates the specific restart failures from the ordinary lifecycle.

## D1, D2 and D3

I used a clean worktree at the requested commit, Linux x86-64 as an ordinary user, CPython 3.12.13, SQLite 3.53.1, Git 2.56.1 and `mcp` 2.3.0. I installed the locked dependencies with `uv sync --locked --group ui --python 3.12.13`. Git differs from the builder's 2.43.0. The runtime criterion in `M4_PLAN.md:135` calls for reporting the Git version.

### D1 — PASS on rerun

| Check | Independent result |
|---|---|
| Thirteen suites from `tests/remediation_mutations.py:516–521,538`, loaded with unittest | 313 run, 303 passed. No skips or failures. Two errors in `tests.reverification_m1` and eight in `tests.audit_m1_round2`. The error IDs matched `tests.superseded.SUPERSEDED` exactly |
| `python -m tests.superseded` and `python -m tests.audit_mutations` | Both exited 0 |
| `tests.m2_gate`, `tests.m3_ui`, `tests.m4_verify` | 11/11, 31/31, 70/70. All three files identical to M4 |
| Live gate | Compared the full function source of `simulated`, `child_env` and `loopback` with M4. All three unchanged at `agent_room/adapters/__init__.py:25–46` |
| `python -m unittest -v tests.m5_fixes` | 38/38 on the full rerun. Two failures on the first run |

In the first concurrent M4 run, 69 of 70 passed. With one second each for setup and tests under a 1.5-second combined limit, the timeout landed during setup. The test expected it during tests (`tests/m4_verify.py:1487–1494`). I discarded attempts during process exhaustion because Git could no longer start child processes. With resources available again, `python -m unittest -v tests.m4_verify.Verifier.test_ac13_a_run_that_takes_too_long` passed in 9.7 seconds. I then ran the entire unedited suite on its own with `python -m unittest -v tests.m4_verify`. All 70 passed in 114.2 seconds.

The first UI run used the system Chromium 156.0.8078.79. It returned `[1]` where `tests/m3_ui.py:295` expected `[0]` in the frame check. Playwright's download returned HTTP 403. I reran that case and then the complete unmodified suite using Playwright 1.63.0 with Chromium Headless Shell 153.0.8010.0 from `@sparticuz/chromium`. Both passed. The exact Playwright build 153.0.8010.12 was unavailable.

On the first concurrent M5 run, `tests/m5_fixes.py:292` saw “the CLI reported no settings” where one response was expected before the simulated timeout. At `tests/m5_fixes.py:731`, the delivery had already reached delivered/idle instead of queued/running. Both depend on timing between the hub and a subprocess (`tests/m5_fixes.py:134–148,191–195,725–732`). Both row controls passed unmodified under the mutation runner. The full rerun passed after the UI and first M4 runs had ended, with the mutation job still running. I could not reproduce a product failure from those two assertions.

I checked the accepted test edits against `M5_FIXES_PLAN.md:158–166` and `M5_FIXES_IMPLEMENTATION.md:128–139`. They stay within the listed files. The extra refusals in `tests/m2_contract.py:110–130` add coverage. Four mutation fragments changed at `tests/remediation_mutations.py:410–426`. FCc and ACa still matched as written. The difference from `937758e` to the target is documentation only.

### D2 — HOLD on the evidence

I ran `MUTATION_JOBS=3 python -m tests.m5_mutations` at `6763536`. The runner scheduled 293 distinct cases across 341 suite runs, plus controls. All 37 unmutated controls passed in that run. I matched its output against the case labels and found **255 of 289 M5 cases with assertion output**, covering A1–A10, B1–B5, C1–C6 and C7a–C7h. The run stopped before it could issue a final result.

I checked the diagnostics against the requirement for an assertion about the specific change (`M5_FIXES_PLAN.md:173`). The runner counts any remaining assertion in an M5 suite (`tests/m5_mutations.py:406–411,443–449`). Some of the 255 do not meet the plan’s requirement.

**B2j counted a failed start.** The mutation at `tests/m5_mutations.py:227–228` evaluates `v and not k.startswith("exclude")` on every workspace field. This converts the valid `type` string into Boolean `true`. My separate `--suite B2j m5_b2` run returned `RESULT codex.py:94 3/2` and two identical assertions at `tests/m5_fixes.py:356`, each saying the valid chat failed to start with a sandbox mismatch. Neither reached the check of the actual overrides at line 357. This is precisely the failed-start signal D2 excludes.

**B5a, B5b and B5c counted resume timeouts.** These cases change the outgoing flag at `tests/m5_mutations.py:262–264`. Each first diagnostic was `failed to start (TimeoutError)` at `tests/m5_fixes.py:450`. The fake returns history unless asked to omit it (`tests/fakes/fake_codex.py:76–78`). The test at `tests/m5_fixes.py:440–452` infers that history came along from a failed start. It does not separately assert the outgoing flag or receipt of an oversized line. A different resume timeout would receive the same credit. I count the unmodified B5 result as a pass and this as weak mutation evidence under the explicit startup exclusion.

**A3q did not produce an assertion about the denial.** I repeated `python -m tests.m5_mutations --suite A3q m5_a3`. It printed `RESULT hub.py:1534 2/1` and twice reported only `test_a3_an_edit_is_shown_whole:571 Tuples differ: (11, 'running') != (14, 'idle')`. This case removes the resolution check outside worktrees (`tests/m5_mutations.py:106`). The wait at `tests/m5_fixes.py:154–161` suppresses the timeout from `tests/util.py:15–20` and compares script progress. The specific assertion on the denial at `tests/m5_fixes.py:572` is never reached. The runner filters the original timeout text and accepts any remaining assertion (`tests/m5_mutations.py:406–411,443–449`). The suite exited. The diagnostic would also fit an unrelated stall.

I did **not** discount B1t solely for its first reported startup failure. Running `--suite B1t m5_b1` exposed two direct working-directory mismatches at `tests/m5_fixes.py:277` as well. The normal report shows only the first assertion per suite (`tests/m5_mutations.py:449`).

I also compared the row table in `M5_FIXES_IMPLEMENTATION.md:98–123` with the test methods, case labels and registered offline variants. The table matches. I counted 1,015 source fragments across the five catalogues (10, 320, 13, 383 and 289). The recursive checks at `tests/m5_mutations.py:379–385`, `tests/m4_mutations.py:793–798` and `tests/m3_mutations.py:52–56` returned no mismatches. I checked the older fragments for uniqueness. I did not repeat the builder's optional historical mutation sweep beyond the plan's commands.

### D3 — BLOCKED before either program started

I ran `python -m tests.real_programs fetch <folder>` and verified both downloaded executables with `sha256sum`.

| Program | SHA-256 |
|---|---|
| Claude Code 2.1.358 | `b4867406bbf4053e627d466a46dde08b509962e4f0cd240deefc08ed440617d5` |
| Codex 0.180.0 | `046cfe6da4cb02263537141873d63f8a7b457062aabc4a47d99a08c37ccec51b` |

`python -m tests.real_programs <folder>` exited 2 with `This test needs socat.` The test searches a fixed system path (`tests/real_programs.py:56,972–980`). I built a local copy of socat 1.8.0.3, but the host would not mount the local tools directory in a private namespace. More importantly, the test's `unshare` trial with `true` succeeded while its required private tmpfs mount at `/mnt` failed with `permission denied` (`tests/real_programs.py:837–859`). The managed offline container refused `unshare` with `Operation not permitted`. I kept the isolation requirements intact.

I checked the harness separately by reading the code and counting its registered cases. It declares 32 scenarios covering 24 rows and 92 plays, with a matching mutation for every negative variant. The normal launch path creates the isolated space, hides local settings, supplies made-up logins and a loopback model, checks the request headers and opens the live gate in the play process (`tests/real_programs.py:66–84,180–209,852–886,889–938,972–980`). **Zero plays ran here.** The hashes match `M5_FIXES_IMPLEMENTATION.md:159–160`. They establish binary identity only.

## What remains unverified

* **D2, 34 M5 cases.** C7i and C7j reported `can't start new thread`. C7k produced no assertion text. Spawning the next subprocess failed with `BlockingIOError: [Errno 11] Resource temporarily unavailable` at `tests/m5_mutations.py:419`. I have no usable result for C7i–C7l, C8a–C8o or C9a–C9o (`tests/m5_mutations.py:338–372`).
* **D2, four earlier cases across 13 suites each.** MCb, MCd, MXb and AXb account for another 52 suite runs (`tests/m5_mutations.py:374–375,432–443`). Single-worker and individual control attempts while resources were exhausted failed on unchanged code. I excluded those attempts. In total, **86 of the 341 scheduled suite runs lack usable evidence**. I did not restart the long run.
* **D3, all 92 plays.** In particular, the simulated checks for A4–A10, C2, C3 and C6–C8 cannot establish the actual programs’ behavior (`M5_FIXES_PLAN.md:174`).

## Scope of the decision

The ordinary startup and settings checks do not establish unrestricted safety. The accepted limits in `M5_FIXES_PLAN.md:185–223` still apply, including user-granted permissions, local tool servers, existing Git configuration, access to readable files and unsandboxed verification commands. The additional disclosures at `M5_FIXES_IMPLEMENTATION.md:256–276` include interrupted steering, agent memory overrides, disabled hooks and path-based remembered approvals. I did not test real logins, models, macOS or ARM.

Keep live execution disabled. Before acceptance, repeat the failed scenarios after correction, complete D2 with assertions specific to each change and obtain an independent, isolated D3 run at the revision being accepted.
