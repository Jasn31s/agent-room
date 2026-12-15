# agent-room
Local multi-provider coding agent collaboration hub with native CLI adapters, MCP, shared messaging and supervised execution.

- Design: [ARCHITECTURE.md](ARCHITECTURE.md)
- Independent audit of milestone M1: [AUDIT_M1.md](AUDIT_M1.md)
- What was corrected and how it was checked: [M1_REMEDIATION.md](M1_REMEDIATION.md)
- Independent re-verification of that correction: [M1_REVERIFICATION.md](M1_REVERIFICATION.md)
- The second correction: [M1_REMEDIATION_2.md](M1_REMEDIATION_2.md)

**Status.** Milestone M1 (hub core, MCP endpoints, fake agents) is implemented and has been corrected
twice, after the audit and after its re-verification. It is not accepted until the auditor re-verifies
it. There are no real CLI adapters and no UI yet.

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
uv run --locked python -m tests.audit_mutations
```

```bash
uv run --locked python -m tests.remediation_mutations
```

The first is the baseline suite. The second is the independent audit's suite and the fourth the
re-verification's 23 checks, both kept exactly as they were written. The third and fifth cover what
the two corrections changed beyond those. The last two commands change one fragment of the source in
memory at a time and report which suite notices; the final one takes about three quarters of an hour.
