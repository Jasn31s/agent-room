# Tests

No vendor CLI, account or network access is needed, except for the last two commands, which work on Linux only. Run each from the
repository root.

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
uv run --locked python -m unittest -v tests.m5_fixes
```

```bash
uv run --locked --group ui python -m unittest -v tests.m5_live
```

```bash
uv run --locked --group ui python -m unittest -v tests.mac_app
```

```bash
uv run --locked --group ui python -m unittest -v tests.developer
```

```bash
uv run --locked --group ui python -m unittest -v tests.persist
```

```bash
uv run --locked --group ui python -m unittest -v tests.projects
```

```bash
uv run --locked --group ui python -m unittest -v tests.team
```

```bash
uv run --locked --group ui python -m unittest -v tests.message_box
```

```bash
uv run --locked --group ui python -m unittest -v tests.github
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

```bash
uv run --locked python -m tests.m5_mutations
```

```bash
uv run --locked python -m tests.real_programs fetch ~/real-programs
```

```bash
uv run --locked python -m tests.real_programs ~/real-programs
```

The first is the baseline suite. The second, fourth and sixth are the independent auditor's suites,
kept exactly as they were written. The third, fifth and seventh cover what the three corrections
changed beyond those. The eighth covers F1 of the functional verification ([M1_FOLLOWUP.md](notes/M1_FOLLOWUP.md)). The
four M2 suites cover the live-connection gate, the CLI process and JSON-RPC client, each adapter
against its simulated CLI, and the hub end to end with simulated Claude and Codex ([M2_IMPLEMENTATION.md](notes/M2_IMPLEMENTATION.md)).
`tests.m3_ui`, `tests.m4_ui`, `tests.m5_live`, `tests.mac_app`, `tests.developer`, `tests.persist`, `tests.projects`, `tests.github`, `tests.team` and `tests.message_box` drive the page in a headless Chromium. They and `tests.mac_app_packed` are the only suites that need the `ui` group, and
Playwright's browser once: `uv run --locked --group ui playwright install chromium`.
`tests.m4_verify` and `tests.m4_ui` need `git`, and use only repositories that they make in temporary folders.

Ten of the auditor's tests build a database of an experimental schema and expect it to be upgraded.
V1 now refuses such a database, so those ten cannot pass: `tests.reverification_m1` reports 2 errors
and `tests.audit_m1_round2` reports 8, by design. `tests.superseded` names each of the ten with the
test that replaces it, runs the three independent suites, and exits 0 only if exactly those ten do
not pass.

`tests.mac_app` tests the hub as the Mac app starts it. The app's window it tests only where the app's parts are: its first lines say how to get them.
`tests.mac_app_packed` tries the finished `.dmg`. It needs the `ui` group too, and a Mac that is nobody's, because it replaces the installed app: its
first lines have the command.

The page tests run with the Default look. `LOOK=vibe`, `LOOK=developer` or `LOOK=clean` before the command runs them with another one, except the test of the Default look's own sizes.

`tests.m5_fixes` has a test for each row of [M5_FIXES_PLAN.md](notes/M5_FIXES_PLAN.md). `tests.m5_live` tests `doctor` and `--live`, with simulated programs in the
place of the real ones.

The five commands that end in `_mutations` change one fragment of the source in memory at a time and report which suite
notices. `tests.remediation_mutations` runs every case against the thirteen M1 and M2 suites, which takes
several hours; name cases to run some of them (`python -m tests.remediation_mutations G1a G1b`).
`tests.m3_mutations` runs M3's 16 cases, `tests.m4_mutations` M4's 487 and `tests.m5_mutations` 293 for the M5 fixes (`MUTATION_JOBS=4` runs
four suites at a time).

`tests.real_programs` is the only test that starts the real Claude Code and Codex. Its first command downloads both with `npm` (about
300 MB) and starts neither. The second needs `git`, `bwrap` (bubblewrap) and `socat`. It plays each row of the plan with them, with the
correction and without it, in a space that has no network and none of this computer's logins, with made-up ones and a stand-in for
their models. It refuses to run where it cannot make that space.
