# agent-room
Local multi-provider coding agent collaboration hub with native CLI adapters, MCP, shared messaging and supervised execution.

- Design: [ARCHITECTURE.md](ARCHITECTURE.md)
- Independent audit of milestone M1: [AUDIT_M1.md](AUDIT_M1.md)
- What was corrected and how it was checked: [M1_REMEDIATION.md](M1_REMEDIATION.md)
- Independent re-verification of that correction: [M1_REVERIFICATION.md](M1_REVERIFICATION.md)
- The second correction: [M1_REMEDIATION_2.md](M1_REMEDIATION_2.md)
- Independent re-verification of the second correction: [M1_REVERIFICATION_2.md](M1_REVERIFICATION_2.md)
- The third correction: [M1_REMEDIATION_3.md](M1_REMEDIATION_3.md)
- M1 follow-up (F1, F2): [M1_FOLLOWUP.md](M1_FOLLOWUP.md)
- M2, the Claude Code, Codex and Antigravity adapters: [M2_PLAN.md](M2_PLAN.md), [M2_IMPLEMENTATION.md](M2_IMPLEMENTATION.md), [M2_REMEDIATION.md](M2_REMEDIATION.md), [M2_REMEDIATION_2.md](M2_REMEDIATION_2.md), [M2_REMEDIATION_3.md](M2_REMEDIATION_3.md), [M2_REMEDIATION_4.md](M2_REMEDIATION_4.md), [M2_REMEDIATION_4B.md](M2_REMEDIATION_4B.md), [M2_REMEDIATION_5.md](M2_REMEDIATION_5.md)
- M3, the web UI: [M3_PLAN.md](M3_PLAN.md), [M3_IMPLEMENTATION.md](M3_IMPLEMENTATION.md), [M3_REMEDIATION.md](M3_REMEDIATION.md)
- The redesign of the page: [REDESIGN_PLAN.md](REDESIGN_PLAN.md), [REDESIGN_REPORT.md](REDESIGN_REPORT.md), [screenshots](design/screenshots)
- M4, worktrees and the verifier: [M4_PLAN.md](M4_PLAN.md), [M4_IMPLEMENTATION.md](M4_IMPLEMENTATION.md)

**Status.** Milestone M1 (hub core, MCP endpoints, fake agents) is accepted at `1b4e33c` with the F1/F2
follow-up (tag `m1-verified`). Milestone M2 adds the Claude Code, Codex and ACP (Antigravity) adapters,
tested against simulated CLIs only, and is accepted at `8bfb7bf`. Milestone M3 adds the web UI, tested the same
way. Milestone M4 gives each agent a git worktree of its own and lets the hub test a commit itself.
**Live provider connections are disabled in this build:** a
profile's `binary_path` must be one of the simulated CLIs in `tests/fakes/`, and any other is refused
before a process starts.

## Run it

```bash
uv run --locked python -m agent_room
```

It keeps its data in `~/.agent-room` (or `AGENT_ROOM_HOME`) and prints the address of the page, which signs one
tab in, once. Enter prints another address, for another tab or browser, and Ctrl-C stops every agent and quits. Only simulated CLIs can
start, and they follow a script. To see the page at work, run the demo and do what it prints:

```bash
uv run --locked python -m tests.m3_demo
```

**Databases.** Agent Room has not been deployed, and V1 has one schema and no migrations. The hub
creates its database in an empty directory and opens only a database with exactly that schema. A
database written by an earlier revision of this repository, M3's included, is refused with an error
that says so, and is left as it was: nothing is migrated, scrubbed or deleted. To go on, move the
old directory aside or point `AGENT_ROOM_HOME` at a new one (ARCHITECTURE §7).

## Tests

No vendor CLI, account or network access is needed. Run each from the repository root.

```bash
uv run --locked python -m unittest discover -s tests -t .
```

```bash
uv run --locked python -m unittest -v tests.audit_m1
```

```bash
uv run --locked python -m unittest -v tests.remediation_m1
```

```bash
uv run --locked python -m unittest -v tests.reverification_m1
```

```bash
uv run --locked python -m unittest -v tests.remediation2_m1
```

```bash
uv run --locked python -m unittest -v tests.audit_m1_round2
```

```bash
uv run --locked python -m unittest -v tests.remediation3_m1
```

```bash
uv run --locked python -m unittest -v tests.remediation4_m1
```

```bash
uv run --locked python -m unittest -v tests.m2_gate
```

```bash
uv run --locked python -m unittest -v tests.m2_process
```

```bash
uv run --locked python -m unittest -v tests.m2_contract
```

```bash
uv run --locked python -m unittest -v tests.m2_e2e
```

```bash
uv run --locked --group ui python -m unittest -v tests.m3_ui
```

```bash
uv run --locked python -m unittest -v tests.m4_verify
```

```bash
uv run --locked --group ui python -m unittest -v tests.m4_ui
```

```bash
uv run --locked python -m tests.superseded
```

```bash
uv run --locked python -m tests.audit_mutations
```

```bash
uv run --locked python -m tests.remediation_mutations
```

```bash
uv run --locked --group ui python -m tests.m3_mutations
```

```bash
uv run --locked --group ui python -m tests.m4_mutations
```

The first is the baseline suite. The second, fourth and sixth are the independent auditor's suites,
kept exactly as they were written. The third, fifth and seventh cover what the three corrections
changed beyond those. The eighth covers F1 of the functional verification (M1_FOLLOWUP.md). The
four M2 suites cover the live-connection gate, the CLI process and JSON-RPC client, each adapter
against its simulated CLI, and the hub end to end with simulated Claude and Codex (M2_IMPLEMENTATION.md).
`tests.m3_ui` and `tests.m4_ui` drive the page in a headless Chromium. They are the only suites that need the `ui` group, and
Playwright's browser once: `uv run --locked --group ui playwright install chromium`.
`tests.m4_verify` and `tests.m4_ui` need `git`, and use only repositories that they make in temporary folders.

Ten of the auditor's tests build a database of an experimental schema and expect it to be upgraded.
V1 now refuses such a database, so those ten cannot pass: `tests.reverification_m1` reports 2 errors
and `tests.audit_m1_round2` reports 8, by design. `tests.superseded` names each of the ten with the
test that replaces it, runs the three independent suites, and exits 0 only if exactly those ten do
not pass.

The last four commands change one fragment of the source in memory at a time and report which suite
notices. `tests.remediation_mutations` runs every case against the thirteen M1 and M2 suites, which takes
several hours; name cases to run some of them (`python -m tests.remediation_mutations G1a G1b`).
`tests.m3_mutations` runs M3's 16 cases and `tests.m4_mutations` M4's 487 (`MUTATION_JOBS=4` runs four suites at a time).
