# M2 plan: Claude Code, Codex and Antigravity adapters against simulated CLIs

Status: plan only, 2026-12-17. Nothing in it is built. Its base is M1 as accepted at `1b4e33c`, plus F1 and F2
([M1_FOLLOWUP.md](M1_FOLLOWUP.md)). The adapter rules are those of ARCHITECTURE §3; this plan only decides how to build
and accept them.

**Live provider connections stay disabled.** No step starts a vendor binary or reaches a host other than loopback. That
holds until authorized access and the outstanding security verification are both in place. ARCHITECTURE §12 lists "the
no-login checks against the real `claude` and `codex` binaries" under M2. This plan moves them to
[Deferred](#deferred-until-authorized).

## Architecture

```
Hub(home, adapter_for)                          existing seam: adapter_factory(hub, agent_row)
  └─ adapter_for(hub, agent)                    new: selects the class by provider and enforces the live gate
       ├─ ClaudeAdapter ─┐                      §3.1  stream-json over stdio
       ├─ CodexAdapter ──┼─ Child (process.py)  §3.2  JSON-RPC over stdio, through JsonRpc (jsonrpc.py)
       └─ AcpAdapter ────┘                      §3.3  JSON-RPC over stdio, through JsonRpc; serves provider "antigravity"
             │ argv, environment
             ▼
       tests/fakes/fake_{claude,codex,acp}.py   simulated CLIs that replay tests/fixtures/<provider>/*.jsonl
```

| Unit | Responsibility | Why it exists |
|---|---|---|
| `adapter_for(hub, agent)` in `agent_room/adapters/__init__.py` | Maps `agent["provider"]` to its adapter class. Refuses a profile whose resolved `binary_path` is outside the simulated-CLI directory, with the error "live providers are disabled in this build". | The hub already takes a factory, so no new interface is needed. The gate sits at the one place every launch passes through. |
| `Child` in `agent_room/adapters/process.py` | Spawns from an explicit argv and an allowlisted environment. Reads and writes JSON lines with a bounded line length. A malformed line becomes `raw`. `stop()` sends terminate, then kill after a timeout, then waits; it is idempotent and safe after a partial `start`. | All three adapters need the same process handling, and §3's `stop` rules are the part most easily got wrong. |
| `JsonRpc` in `agent_room/adapters/jsonrpc.py` | Correlates request ids and sends `"jsonrpc"` without requiring it back. Hands server→client requests to the adapter. Pending calls fail when the child exits. | §3 already specifies one client shared by Codex and ACP. |
| The three adapters | Implement `expected_config`, `start`, `send`, `interrupt` and `stop` exactly as §3 and §3.1–3.3 specify. | Required by M2. |
| A one-line change to `Hub.agent()` | Adds `p.binary_path, p.config_dir` to its existing `profiles` join, so the factory gets them from the agent row. | Avoids a second lookup. |

Nothing else is added. Per-provider `tool` classification (§3) is a function in each adapter module. The fake CLIs are
plain scripts, and fixtures are JSON-lines files.

### What "accepted" means for each adapter's `send` (§3)

| Adapter | `send` returns when | Uncertain, so it emits `exit` |
|---|---|---|
| Claude | stdout replays the stdin message (`--replay-user-messages`) | no replay within the timeout |
| Codex | the response to `turn/start` or `turn/steer` arrives | no response within the timeout, or the child exits first |
| ACP | the first `session/update` for the prompt arrives, or the prompt's response. The response itself only comes at the end of the turn, so `send` cannot wait for it. | neither arrives within the timeout. This inference is unconfirmed: tier 3 must confirm it (see Risks). |

## Live-connection gate

- **No live path in the code.** There is no flag and no environment variable that enables it; turning live mode on later is a reviewed code change.
- **Allowlisted child environment.** `PATH`, a scratch `HOME`, `AGENT_ROOM_TOKEN`, and the provider's config-dir
  variable pointing at a scratch directory. Nothing else is inherited, including no `*_API_KEY`, `*_TOKEN` or proxy variables.
- **Loopback only.** The only URL an adapter passes is the hub's `127.0.0.1` `base_url`.

## Implementation sequence

Each step lands with its own tests. A step may start only after the previous step's gate is met, and every gate also
requires the M1 baseline to hold, as stated in AC-9.

| Step | Deliverable | Gate to the next step |
|---|---|---|
| 1 | Live gate: `adapter_for`, the environment allowlist, and `tests/m2_gate.py` | AC-1 and AC-2 pass |
| 2 | `Child` and its tests, using a trivial echo fake | A stop during start, two concurrent stops, and a child that ignores terminate all end with the process gone |
| 3 | `JsonRpc` and its tests | Id correlation, a server→client request, and a pending call failing on exit all pass |
| 4 | One fake CLI and one minimal scenario per provider, with recorded provenance | Each fake asserts what it receives, and a deliberately wrong adapter line fails the scenario |
| 5 | `CodexAdapter`, the most fully documented protocol | AC-3 to AC-6 pass for Codex |
| 6 | `ClaudeAdapter` | AC-3 to AC-6 pass for Claude |
| 7 | `AcpAdapter` for `antigravity` | AC-3 to AC-6 pass for ACP |
| 8 | `tool` classification for each provider, from fixtures | AC-7 passes |
| 9 | Tier-2 run with real adapters: a simulated Claude and a simulated Codex over the real MCP HTTP transport | AC-8 passes |
| 10 | Mutation cases, with the M2 suites added to `SUITES` | AC-10 passes |

Steps 5–7 are independent after step 4 and may run in parallel. They run in this order when one person does the work.

## Acceptance criteria

These are fixed now. M2 is accepted when every criterion passes on the runtimes listed below them, at one commit,
with the results recorded the way M1_FOLLOWUP.md records them.

| # | Criterion | Proven by |
|---|---|---|
| AC-1 | No vendor binary can be launched. Profiles whose `binary_path` is `claude`, `codex` or `agy`, any name looked up on `PATH`, an absolute path outside `tests/fakes/`, a symlink from inside that directory to outside it, or a `..` path that escapes it are each refused before any process starts. | `tests/m2_gate.py` |
| AC-2 | A child's environment is exactly the allowlist, even when the parent environment holds `*_API_KEY`, `*_TOKEN` and proxy variables. | `tests/m2_gate.py` |
| AC-3 | Each adapter sends exactly the argv and initial messages of §3.1, §3.2 or §3.3 for each permission mode, and never sends the forbidden values: `--dangerously-skip-permissions`, `bypassPermissions` or `--bare` for Claude; `approvalPolicy:"never"`, `danger-full-access` or `thread/shellCommand` for Codex; mode `auto`, any client capabilities, or `always-proceed` for ACP. | `tests/m2_contract.py`, through the fakes' assertions |
| AC-4 | Every §3 adapter rule holds for all three adapters in one parametrized suite. `start` can be cancelled at each await and `stop` follows. `send` either returns as accepted (per the table above), raises with nothing accepted, or emits `exit`. `stop` returns only once the process is gone and can be called more than once. Events and `ask` calls from a stale launch are ignored or denied. A launch that reports no config, or a mismatched one, is refused (§9). | `tests/m2_contract.py` |
| AC-5 | Approvals reach the broker and the answer reaches the CLI, for allow and deny each. Claude uses the MCP gate tool; Codex covers each of its four request types; ACP uses `session/request_permission`. A deny is what the fake CLI receives, and the scenario fails if the CLI would have proceeded. | `tests/m2_contract.py` |
| AC-6 | Interrupt, resume after a hub restart, a crash mid-turn, malformed and oversized lines, and a CLI version different from the pinned one all behave as §3 and §7 specify. Nothing crashes the hub, and a version mismatch produces a warning. | `tests/m2_contract.py` |
| AC-7 | Only allowlisted fields are stored. Codex reasoning keeps `summary` only, never `content`. Claude `thinking` and ACP thought chunks are not persisted. An unclassified event is stored as `raw` under the existing §7 allowlist. No fixture secret appears in the database (the M1 redaction checks applied to the M2 fixtures). | `tests/m2_contract.py` |
| AC-8 | A simulated Claude and a simulated Codex converse over the real MCP HTTP transport. An approval blocks and resolves, and a hub restart relaunches nothing. This mirrors `tests/test_e2e.py`. | `tests/m2_e2e.py` |
| AC-9 | The M1 baseline holds: 245 run, 235 passed, and exactly the 10 superseded errors. `tests.superseded` exits 0, and `tests.audit_mutations` detects 10 of 10. | the commands in M1_FOLLOWUP.md |
| AC-10 | Every M2 mutation case is detected, with 0 survived and 0 runner errors, and the unmutated control passes every suite. There is one case for each gate rule, each forbidden value, the mapping from mode to settings, the environment allowlist, and each approval route. | `tests.remediation_mutations` |
| AC-11 | No test, fixture or helper starts a vendor binary or connects to a non-loopback host. | AC-1, plus a review of every `subprocess` and network call in the diff |

**Runtimes for acceptance:** CPython 3.12 with SQLite 3.53.1, and CPython 3.12 with SQLite 3.46.1, the same two used in
M1_FOLLOWUP.md.

**Fixture provenance (required before step 4 lands).** Each fixture file names its source and the pinned version:
Claude Code `2.1.347` and its paired Agent SDK type definitions, Codex `0.177.4` and the method and field list in
ARCHITECTURE Appendix A, and the ACP specification, whose schema is vendored with its digest. Hand-written fixtures
prove the adapters match the documentation, not the real CLIs.

## Deferred until authorized

These need explicit authorization and the outstanding security verification, and come only after the step-1 gate
is reviewed:

- The no-login checks against the real binaries: the `codex app-server` handshake, `codex app-server generate-json-schema`, `claude mcp get`, `claude --help` and `claude auth status`.
- Tier 3, `agent-room doctor`, real logins and the Mac checklist (M5).
- Replacing hand-written fixtures with recorded ones.

## Risks

- **The fakes encode the documentation's assumptions.** Several points in Appendix A's "to confirm on the Mac" list
  shape adapter behavior: Claude `thinking` in `-p`, raw-stdin `priority`, the Codex MCP approval request, and every
  part of Antigravity. Where unconfirmed, an adapter fails closed or emits `raw`, and the gap stays open until tier 3.
- **ACP acceptance is inferred.** No ACP message acknowledges a prompt before the turn ends. If the first update
  can arrive late, `send` will end launches that were in fact accepted. That costs a relaunch, never a duplicate grant.
- **Version drift.** The pinned versions predate this plan, and the gap appears only once live checks are authorized.
