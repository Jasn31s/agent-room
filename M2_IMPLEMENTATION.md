# M2 implementation: Claude Code, Codex and Antigravity adapters against simulated CLIs

Status: implemented on branch `claude/loving-bell-ttkwly`, 2026-12-17, following [M2_PLAN.md](M2_PLAN.md) as approved
at `f805dc9`. Nothing is merged into `main`, and M3 has not started. **Live provider execution stays disabled:**
no test, fixture or helper starts a vendor binary, and every adapter launch is refused unless its binary is a
simulated CLI under `tests/fakes/`.

## Base

| Check | Result |
|---|---|
| Branch at the start | `claude/loving-bell-ttkwly` was at `dafd6e0` (the initial commit) and contained neither revision. It was fast-forwarded to the approved plan revision `f805dc9`. |
| Accepted M1 revision `1b4e33c` | ancestor of `f805dc9`: yes (`git merge-base --is-ancestor`) |
| F1/F2 patch `e43033f` | ancestor of `f805dc9`: yes. `f805dc9` changes only `M1_FOLLOWUP.md` and `M2_PLAN.md` after it. |
| Tag | `m1-verified`, annotated, on `e43033f`: the accepted `1b4e33c` plus the F1/F2 patch, the code M1_FOLLOWUP.md verified |
| M1 baseline before any change | 245 run, 235 passed, exactly the 10 superseded errors, on both runtimes below |

## What was built

The hub's existing `adapter_factory(hub, agent_row)` seam is the only entry point; the Hub, its interfaces and the
§3 adapter protocol are unchanged.

| Unit | File | What it does |
|---|---|---|
| `adapter_for(hub, agent)` | `agent_room/adapters/__init__.py` | The hub's adapter factory. Resolves the profile's `binary_path` with `realpath` and refuses it, before a process exists, unless it is an absolute path to a file under `tests/fakes/` (`LiveProvidersDisabled`: the hub reports "failed to start (LiveProvidersDisabled)"). Makes the agent's private scratch `run/<id>/home` and `run/<id>/config` (0700). |
| `child_env()`, `loopback()` | same | A CLI's whole environment: `PATH`, the scratch `HOME`, `AGENT_ROOM_TOKEN` and the provider's config-dir variable (the profile's `config_dir`, else the scratch one; none for Antigravity). The only URL passed to a CLI must be `http://127.0.0.1:<port>`. |
| `Child` | `agent_room/adapters/process.py` | Spawns from an explicit argv; JSON lines in and out, 1 MiB per line; a malformed or oversized line is handed on as `None` and becomes a `raw` event. `stop()` is terminate, kill after 5 s, wait; idempotent, safe concurrently, before and during `start`, and retryable. |
| `JsonRpc` | `agent_room/adapters/jsonrpc.py` | Id correlation; sends `"jsonrpc"` and does not require it; server→client requests answered in their own tasks; pending calls fail when the CLI exits. |
| `ClaudeAdapter` | `agent_room/adapters/claude.py` | §3.1. Accepted = the replay of the message's `uuid`. Approvals: the CLI calls the hub's MCP gate itself. |
| `CodexAdapter` | `agent_room/adapters/codex.py` | §3.2. Accepted = the answer to `turn/start` / `turn/steer`. Approvals: the four request types through `ask`. |
| `AcpAdapter` | `agent_room/adapters/acp.py` | §3.3, provider `antigravity`. Accepted = the first `session/update` after the prompt, or its answer (inferred; see Assumptions). Approvals: `session/request_permission` through `ask`. |
| `Hub.agent()` | `agent_room/hub.py` | Its `profiles` join also returns `binary_path` and `config_dir` (the planned one-line change). |
| `ACTIONS` | `agent_room/hub.py` | Seven ACP tool kinds added to the broker's table: `execute` (command), `edit`, `delete`, `move` (file change), `read`, `search` (file read), `fetch` (network). |
| `persistable()` | `agent_room/sanitize.py` | Keeps a `tool` event as its action type and, if it is a plain identifier, the tool's name. An unclassified `tool` event is still dropped. |
| Simulated CLIs | `tests/fakes/fake_{claude,codex,acp}.py`, `_scenario.py`, `echo.py` | Replay `$HOME/scenario.jsonl`, assert argv, every line received and each provider's forbidden values, call the hub over MCP HTTP with the server and token the adapter gave them, and write `$HOME/report.json`. A line after the end of a scenario is a failure. |
| Fixtures | `tests/fixtures/{claude,codex,acp}/` | Hand-written JSON-lines scenarios, each starting with its provenance; `modes.json` holds each mode's expected settings as data; `acp/schema.json` is the vendored ACP v1 schema. |

### Fixture provenance

| Provider | Pinned | Source |
|---|---|---|
| Claude Code | `2.1.347` | ARCHITECTURE §3.1, §9 and Appendix A (the flags of `claude --help`), and the message types of `@anthropic-ai/claude-agent-sdk` 0.3.347 as summarized there |
| Codex | `0.177.4` | ARCHITECTURE §3.2, §9 and Appendix A (method and field names from `codex app-server generate-json-schema`) |
| ACP | protocol version 1 | `tests/fixtures/acp/schema.json` = `schema/v1/schema.json` of npm `@agentclientprotocol/sdk` 2.15.0 (Apache-2.0), SHA-256 `20733502ca057586f264ace225f4ce8145fbf2ad7eeef7634cdd09bc86223fd2`, checked by `tests.m2_contract`; Antigravity specifics from ARCHITECTURE §3.3 |

All are marked `"recorded": false`. They prove the adapters match the documentation, not the real CLIs.

## Implementation sequence

Each step was committed separately. At each gate the new suites ran and the M1 baseline was checked.

| Step | Commit | Deliverable | Gate | Met |
|---|---|---|---|---|
| 1 | `47367b8` | Live gate: `adapter_for`, the environment allowlist, `tests/m2_gate.py` | AC-1, AC-2 | yes |
| 2 | `e7f0efe` | `Child`, `tests/m2_process.py`, the echo fake | A stop during start, two concurrent stops, a child that ignores terminate all end with the process gone | yes |
| 3 | `f42d46d` | `JsonRpc` and its tests | Id correlation, a server→client request, a pending call failing on exit | yes |
| 4 | `11acfd3` | Three fakes, fixtures with provenance, the vendored ACP schema | Each fake asserts what it receives; a wrong line fails the scenario | yes |
| 5 | `9d7c785` | `CodexAdapter`, the parametrized contract suite | AC-3 to AC-6 for Codex | yes |
| 6 | `0328e3f` | `ClaudeAdapter` | AC-3 to AC-6 for Claude | yes |
| 7 | `3e487a7` | `AcpAdapter`, the ACP tool kinds in the broker | AC-3 to AC-6 for ACP | yes |
| 8 | `d822b30` | `tool` events classified and stored | AC-7 | yes, after a fix (below) |
| 9 | `e599b67` | `tests/m2_e2e.py` | AC-8 | yes |
| 10 | `8fcdf4e` | 48 mutation cases; the M2 suites in `SUITES` | AC-10 | yes |

Steps 5 to 7 were committed with the contract suite's tool-event test still failing: that test belongs to AC-7, and step 8 makes it pass. All of AC-3 to AC-6 were green for each adapter when its step was committed.

**Found and fixed at a gate.** The first version of step 8 stored an unclassified `tool` event as action
`other`. The M1 baseline test `tests.test_hub.Sanitizer.test_only_known_fields_of_known_events_are_persistable`
failed, because M1 guarantees that an unclassified tool event is not stored. The fix: `persistable()` stores a
`tool` event only when the adapter gave a known action type. Step 8 was committed only after that.

## Acceptance criteria

All results are at `8fcdf4e`, on both runtimes.

| # | Proven by | Result |
|---|---|---|
| AC-1 | `tests.m2_gate.Gate` (8 tests): `claude`, `codex` and `agy` names (with canaries of those names first on `PATH`), names looked up on `PATH`, relative names even from inside `tests/fakes/`, absolute paths outside, a symlinked file and a symlinked directory out of `tests/fakes/`, `..` escapes, and an empty path. Each is refused with `LiveProvidersDisabled`. `asyncio.create_subprocess_exec` is recorded and never called, no canary runs, and no launch is left behind. A loopback `base_url` is set, so only the gate stops these launches. | pass |
| AC-2 | `tests.m2_gate.Environment` (the allowlist read back from `/proc/self/environ` of a real process) and `AdapterEnvironment` (what each simulated CLI found when launched through its real adapter). Both run with `*_API_KEY`, `*_TOKEN`, proxy, `PYTHONPATH`, `LD_PRELOAD`, `CLAUDE_CONFIG_DIR` and `CODEX_HOME` set in the parent. | pass |
| AC-3 | `tests.m2_contract.Contract.test_argv_and_first_messages_in_every_mode`: 3 providers × 3 modes. The fakes assert argv, every message and the forbidden values, with each mode's expected settings read from `tests/fixtures/*/modes.json`. The failure path is shown by `Fakes.test_a_wrong_line_fails_the_scenario`. | pass |
| AC-4 | `Contract`: start cancelled before and after each handshake step (22 points across the three providers) and stop follows; send returns, raises (Codex and ACP error answers; every adapter once its CLI is gone) or emits `exit` on no answer; stop waits for a CLI that ignores SIGTERM, concurrently and repeatedly, and works on an adapter that never started; a stale launch's `emit` is ignored and its `ask` denied; no settings, or other settings, are refused. | pass |
| AC-5 | `Contract.test_approvals_reach_the_broker_and_the_answer_reaches_the_cli`. Claude: allow and deny through the MCP gate. Codex: command, file change and elicitation allowed and denied; permissions answered with an empty grant; an unknown request refused. ACP: execute allowed, edit denied, an allow with only `allow_always` offered answered `reject_once`, `fs/read_text_file` refused. Each fake fails if the answer is not the expected one. | pass |
| AC-6 | `Contract`: interrupt (Codex `turn/interrupt`, ACP `session/cancel` answering a waiting permission `cancelled`, Claude SIGINT then `--resume`), resume after a hub restart, a crash mid-turn, malformed and oversized lines, and another CLI version refused with a logged warning (deviation D6). | pass |
| AC-7 | `Contract.test_only_allowlisted_fields_are_stored`, `test_tool_events_are_classified_and_a_read_only_change_is_a_violation`, `ToolEvents`, `AcpKinds`. No `CANARY` marker from any fixture is in the database: not Claude `thinking` or signatures, Codex reasoning `content`, deltas or encrypted content, ACP thought chunks, tool input or output, or the fixtures' `sk-ant-`, `ghp_` and `AKIA` secrets. Text is redacted by shape, Codex keeps the summary, raw events keep usage only. | pass |
| AC-8 | `tests.m2_e2e`: simulated Claude and Codex converse over the MCP HTTP transport. Codex's command approval blocks until the human allows it, Claude's push is denied at the gate, and a restart relaunches nothing. | pass |
| AC-9 | The M1 suites: 245 run, 235 passed, exactly the 10 superseded errors. `tests.superseded` exits 0. `tests.audit_mutations` detects 10 of 10, with counts 13, 1, 2, 6, 1, 1, 2 and 2, 1, 2, each P control failing once, the same as M1_FOLLOWUP.md. | pass |
| AC-10 | `tests.remediation_mutations` with the 48 M2 cases | pass: 48 detected, 0 survived, 0 could not run, the control clean, on both runtimes |
| AC-11 | Review of every process spawn and network call in the diff from `m1-verified` (below). | pass |

## Test results

Linux x86-64, uv with the locked dependencies, each suite in its own process, at `8fcdf4e` with a clean tree.
**Primary:** CPython 3.12.13 (uv-managed), SQLite 3.53.1. **Comparison:** CPython 3.12.3 (system),
`LD_LIBRARY_PATH` set to SQLite 3.46.1 built from `sqlite-autoconf-3460100.tar.gz` (SHA-256
`67d3fe6d268e6eaddcae3727fce58fcc8e9c53869bdd07a0c61e38ddf2965071`), `-X dev -W error::ResourceWarning`.

| Command suffix after `uv run --locked python -m` | Run | Primary passed / errors / failures / exit | Comparison passed / errors / failures / exit |
|---|---:|---|---|
| `unittest discover -s tests -t .` | 18 | 18 / 0 / 0 / 0 | 18 / 0 / 0 / 0 |
| `unittest -v tests.audit_m1` | 42 | 42 / 0 / 0 / 0 | 42 / 0 / 0 / 0 |
| `unittest -v tests.remediation_m1` | 25 | 25 / 0 / 0 / 0 | 25 / 0 / 0 / 0 |
| `unittest -v tests.reverification_m1` | 23 | 21 / 2 / 0 / 1 | 21 / 2 / 0 / 1 |
| `unittest -v tests.remediation2_m1` | 56 | 56 / 0 / 0 / 0 | 56 / 0 / 0 / 0 |
| `unittest -v tests.audit_m1_round2` | 26 | 18 / 8 / 0 / 1 | 18 / 8 / 0 / 1 |
| `unittest -v tests.remediation3_m1` | 52 | 52 / 0 / 0 / 0 | 52 / 0 / 0 / 0 |
| `unittest -v tests.remediation4_m1` | 3 | 3 / 0 / 0 / 0 | 3 / 0 / 0 / 0 |
| **M1 total** | **245** | **235 / 10** | **235 / 10** |
| `unittest -v tests.m2_gate` | 11 | 11 / 0 / 0 / 0 | 11 / 0 / 0 / 0 |
| `unittest -v tests.m2_process` | 10 | 10 / 0 / 0 / 0 | 10 / 0 / 0 / 0 |
| `unittest -v tests.m2_contract` | 20 | 20 / 0 / 0 / 0 | 20 / 0 / 0 / 0 |
| `unittest -v tests.m2_e2e` | 1 | 1 / 0 / 0 / 0 | 1 / 0 / 0 / 0 |
| **M2 total** | **42** | **42 / 0** | **42 / 0** |
| `tests.superseded` | | exit 0 | exit 0 |
| `tests.audit_mutations` | | 10 of 10 detected, exit 0 | 10 of 10 detected, exit 0 |

There were no skips, and no ResourceWarnings on the comparison runtime. The 10 errors are the superseded migration
tests named in `tests/superseded.py`. `tests.m2_contract` counts its parametrized cases as subtests: 20 test methods
cover each provider, and each mode where it matters.

### Mutation results

`MUTATION_JOBS=3 uv run --locked python -m tests.remediation_mutations <the 48 M2 labels>`, against all twelve suites.

| Runtime | Control | Detected | Survived | Could not run | Exit |
|---|---|---|---|---|---|
| CPython 3.12.13, SQLite 3.53.1 | 0 failures in every suite | 48 | 0 | 0 | 0 |
| CPython 3.12.3, SQLite 3.46.1 | 0 failures in every suite | 48 | 0 | 0 | 0 |

| Group | Cases |
|---|---|
| Gate rules | `G1a` absolute path, `G1b` containment, `G1c` symlinks resolved, `G1d` `..` resolved, `G1e` a file, `G2` loopback only |
| Environment allowlist | `G3a` nothing inherited, `G3b` config dir never empty, `G3c` scratch `HOME` |
| Forbidden values | `FCa` `--dangerously-skip-permissions`, `FCb` `bypassPermissions`, `FCc` `--bare`; `FXa` `approvalPolicy: never`, `FXb` `danger-full-access`, `FXc` `thread/shellCommand`, `FXd` `acceptForSession`; `FAa` mode `auto`, `FAb` client capabilities, `FAc` an "always" option, `FAd` `--dangerously-skip-permissions` for `agy` |
| Mode → settings, and the reported check | `MCa`–`MCd` Claude (mode, disallowed tools, sandbox settings, gate status), `MXa`–`MXb` Codex (sandbox, reported sandbox), `MAa`–`MAb` ACP (mode id, reported mode) |
| Approval routes | `ACa` Claude gate server; `AXa`–`AXe` Codex command, file change, permissions, elicitation, explicit `True`; `AAa`–`AAb` ACP deny and cancel |
| What the hub relies on | `SXa`, `SCa`, `SAa` an unanswered turn ends the launch; `SPa`–`SPc` kill after terminate, shielded spawn, no spawn after stop; `VCa`, `VXa`, `VAa` read-only violations; `PXa`, `PAa`, `PSa` no raw reasoning or thoughts, tool events keep nothing else |

`SPa` (no kill) was detected by `tests.m2_process` and `tests.m2_contract` hanging, which the runner counts as noticed.
The 233 M1 cases were not rerun against the four new suites. Adding suites can only add detections, and the full
catalogue takes hours. All 281 fragments were checked statically: each matches exactly once and every mutated source
compiles.

### AC-11 review

All process spawns in the diff from `m1-verified`:

- `Child.start()`: the adapters' only spawn, of `[sys.executable, <resolved simulated CLI>]`, reached only through `adapter_for`'s gate.
- In tests: `sys.executable` running a fake, `tests/fakes/echo.py` or an inline `-c` probe.

All network calls: the simulated CLIs call the hub with `agent_room.fake.mcp_call` (`trust_env=False`) at the URL
the adapter gave them, which `loopback()` requires to be `http://127.0.0.1:<port>`. Other URLs in the new tests are
strings checked to be refused (`loopback`) or classified (`AcpKinds`), never connected to. The canaries named
`claude`, `codex` and `agy` that `tests.m2_gate` puts on `PATH` are asserted never to run.

## Deviations from M2_PLAN.md

| # | Plan | What was done, and why |
|---|---|---|
| D1 | `Hub.agent()` gets a one-line change; nothing else in the hub's lookups. | Done. `adapter_for` also reads the room's `project_path` (one query) for the CLI's working directory and the `cwd` it sends, until M4 brings worktrees. |
| D2 | "Nothing else is added"; tool classification is a function in each adapter module. | Each adapter has its `classify()`. Storing the result needed two small additions outside the adapters: `persistable()` accepts a classified `tool` event (§7 allowlist), and the broker's `ACTIONS` gains the seven ACP tool kinds so `session/request_permission` can be classified (§9: each with a test, `tests.m2_contract.AcpKinds`). |
| D3 | Tests in `tests/m2_gate.py`, `tests/m2_contract.py`, `tests/m2_e2e.py`. | Steps 2 and 3 have their own suite, `tests/m2_process.py`. Shared helpers are in `tests/m2_util.py`; the fakes share `tests/fakes/_scenario.py`, and step 2's trivial fake is `tests/fakes/echo.py`. |
| D4 | Claude's user message is the §3.1 shape. | It also carries the Agent SDK's optional `uuid`, so the replay can be matched to the message it acknowledges. `priority: "next"` is added for a steer. |
| D5 | Codex `thread/start` as in the §3.2 snippet. | The room server's entry also has `default_tools_approval_mode: "auto"`, which §3.2's text says the hub sets for its own server only. |
| D6 | AC-6: "a version mismatch produces a warning". | A different CLI version is **refused**, as §9 requires ("a CLI version the adapter does not know: the hub stops the process"), and the adapter also logs a warning naming both versions. The refusal reason "mismatch in version" is posted to the room. |
| D7 | Each adapter pins a CLI version. | No `agy` release has been observed, so the ACP adapter pins the ACP protocol version: it expects `version: "acp/1"` from `initialize`. Tier 3 must pin an `agy` version. |
| D8 | The config-dir variable points at a scratch directory. | It is the profile's `config_dir` (the tests' profiles use scratch directories) or, when that is empty, the agent's scratch `run/<id>/config`, never the provider's default location. `HOME` is always the scratch `run/<id>/home`. |
| D9 | ACP fixtures validated against the vendored schema. | The schema is vendored with its digest, and the suite checks that every method and session update the ACP fixtures use is named in it, and the option and tool kinds the adapter relies on. It is not a full JSON Schema validation: that needs a validator dependency, which was not added. Codex fixtures are not validated against `generate-json-schema`, which needs the real binary (deferred). |
| D10 | AC-10: the mutation runner. | The 48 M2 cases are added to `tests/remediation_mutations.py`, the four M2 suites to `SUITES`, and the runner's module names may be adapter modules (`adapters.codex`). Only the M2 cases and the control were run; see Mutation results. |

Plan items carried out as written: the ten steps in order, each gate checked with the M1 baseline; the live gate with no
flag or variable; the environment allowlist; loopback only; the §3 adapter rules; the "accepted" table.

## Assumptions that need validation before live use

1. **Antigravity acknowledgement semantics (unresolved).** No ACP message acknowledges a prompt before its turn ends.
   `AcpAdapter.send()` treats the first `session/update` that arrives after it sends `session/prompt` as acceptance,
   or the prompt's answer if that comes first, and ends the launch when neither comes within its timeout. This is
   an inference from the ACP specification, not observed behavior of `agy`. Specifically unconfirmed:
   - that `agy` sends a `session/update` promptly for every accepted prompt. If it can be late, accepted launches
     are ended; that costs a relaunch, never a duplicate grant;
   - that an error answer before any update means the prompt was not accepted (the adapter then raises, and the
     messages stay queued);
   - for a steer (a second `session/prompt` while one runs), updates of the running turn arrive in any case, so the
     first update after the second prompt does not show that the second prompt was accepted;
   - how `agy` answers a second `session/prompt` while one is running, and whether the first then ends as cancelled.

   It must be confirmed at tier 3 on the Mac against `agy acp`, as M2_PLAN.md's Risks and ARCHITECTURE Appendix A
   ("Antigravity: everything") already require.
2. **Everything else Antigravity-specific:** `agy acp --sandbox`, the mode ids `default`, `accept-edits` and `plan`,
   the agent reporting the mode it is in through `current_mode_update` after `session/set_mode`, HTTP MCP servers with
   an `Authorization` header, `session/load`, and the shape of its permission requests (`kind`, `locations`, `rawInput`).
3. **Claude Code:** that `system/init` is emitted at startup, before the first user message, with `permissionMode`,
   `mcp_servers` and `claude_code_version` (the adapter reports nothing, and the hub refuses, if it does not come);
   that a replayed message carries the `uuid` it was sent with; that `result.result` is the turn's answer; that
   SIGINT ends a `-p` session so that `--resume` continues it.
4. **Codex:** the CLI version is read from `initialize`'s `userAgent` as `<name>/<version>`; `thread/start` reports
   `approvalPolicy`, `approvalsReviewer` and `sandbox` at the top level of its result, with `sandbox` as the same text
   that was sent (if it is an object the hub refuses the launch); a `fileChange` approval names an item whose `changes`
   carry the paths; `turn/start` answers with `turn.id`; the shape of an empty `permissions` grant; that
   `mcpServer/elicitation/request` carries `serverName` (the broker sees it as `mcp__<server>__elicitation`).

Where these differ live, the adapters fail closed: a launch is refused or ended, or an approval is declined.

## Remaining limitations

- **No real CLI has run.** All three adapters are proven against hand-written fixtures only. The no-login checks
  against `claude` and `codex`, tier 3 and recorded fixtures remain deferred until authorized access and the
  outstanding security verification are in place.
- **Stopping covers the CLI process only.** `Child.stop()` terminates and kills the process it spawned, not a process
  group, so a tool process a real CLI started could outlive it. The fakes start none.
- **Violation detection is narrow.** An adapter reports a `violation` only for a file change that completed in
  read-only mode (which the broker always denies). It cannot see whether a strict-mode change went through the broker.
- **Codex `permissions` requests are not recorded.** They always get an empty grant without asking the broker, so they
  leave no `permission_requests` row. Codex requests outside the four types are refused with a JSON-RPC error.
- **ACP usage is not stored.** `usage_update` has no field under the §7 usage allowlist; adding one needs a fixture
  test first. Thought chunks are dropped, as §3.3 says.
- **Interrupt has no hub API yet.** `interrupt()` is implemented and tested on each adapter; nothing in the hub calls
  it before the M3 UI.
- **Runtimes:** CPython 3.12.13 with SQLite 3.53.1 and CPython 3.12.3 with SQLite 3.46.1, on Linux x86-64 only. The
  3.46.1 library was built here from `sqlite-autoconf-3460100.tar.gz` (SHA-256 `67d3fe6d…2965071`, the digest
  M1_FOLLOWUP.md recorded). macOS and Apple Silicon remain untested.
- **M1 limitations are unchanged** (M1_FOLLOWUP.md): delivery is at least once, the durability limits of the accepted
  reports still apply, and the ten superseded tests still error by design.
