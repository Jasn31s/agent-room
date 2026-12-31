# Notes

The plans, audits and reports of each step, as they were written. How Agent Room works today is in [ARCHITECTURE.md](../ARCHITECTURE.md).

- Independent audit of milestone M1: [AUDIT_M1.md](AUDIT_M1.md)
- What was corrected and how it was checked: [M1_REMEDIATION.md](M1_REMEDIATION.md)
- Independent re-verification of that correction: [M1_REVERIFICATION.md](M1_REVERIFICATION.md)
- The second correction: [M1_REMEDIATION_2.md](M1_REMEDIATION_2.md)
- Independent re-verification of the second correction: [M1_REVERIFICATION_2.md](M1_REVERIFICATION_2.md)
- The third correction: [M1_REMEDIATION_3.md](M1_REMEDIATION_3.md)
- M1 follow-up (F1, F2): [M1_FOLLOWUP.md](M1_FOLLOWUP.md)
- M2, the Claude Code, Codex and Antigravity adapters: [M2_PLAN.md](M2_PLAN.md), [M2_IMPLEMENTATION.md](M2_IMPLEMENTATION.md), [M2_REMEDIATION.md](M2_REMEDIATION.md), [M2_REMEDIATION_2.md](M2_REMEDIATION_2.md), [M2_REMEDIATION_3.md](M2_REMEDIATION_3.md), [M2_REMEDIATION_4.md](M2_REMEDIATION_4.md), [M2_REMEDIATION_4B.md](M2_REMEDIATION_4B.md), [M2_REMEDIATION_5.md](M2_REMEDIATION_5.md)
- M3, the web UI: [M3_PLAN.md](M3_PLAN.md), [M3_IMPLEMENTATION.md](M3_IMPLEMENTATION.md), [M3_REMEDIATION.md](M3_REMEDIATION.md)
- The redesign of the page: [REDESIGN_PLAN.md](REDESIGN_PLAN.md), [REDESIGN_REPORT.md](REDESIGN_REPORT.md), [screenshots](../../design/screenshots)
- M4, worktrees and the verifier: [M4_PLAN.md](M4_PLAN.md), [M4_IMPLEMENTATION.md](M4_IMPLEMENTATION.md)
- The M5 fixes, what the real programs need before a first chat: [M5_FIXES_PLAN.md](M5_FIXES_PLAN.md), [M5_FIXES_IMPLEMENTATION.md](M5_FIXES_IMPLEMENTATION.md)
- M5, `doctor`, the switch for the real programs and the checklist for the Mac: [M5_PLAN.md](M5_PLAN.md)
- Left for later, because V1 ships first: [AFTER_V1.md](AFTER_V1.md). What may come after V1: [V2_PLAN.md](V2_PLAN.md)
- Independent checks of the later steps: M2 ([functional verification](M2_FUNCTIONAL_VERIFICATION.md), [reverification](M2_REVERIFICATION.md), [reverification 2](M2_REVERIFICATION_2.md), [reverification 3](M2_REVERIFICATION_3.md), [reverification 4](M2_REVERIFICATION_4.md), [reverification 5](M2_REVERIFICATION_5.md)), M3 ([reverification](M3_REVERIFICATION.md), [verification](M3_VERIFICATION.md)), the redesign ([reverification](REDESIGN_REVERIFICATION.md), [reverification 2](REDESIGN_REVERIFICATION_2.md), [verification](REDESIGN_VERIFICATION.md)), V1 ([check](V1_CHECK.md))

**The status when V1 was done.** Milestone M1 (hub core, MCP endpoints, fake agents) is accepted at `1b4e33c` with the F1/F2
follow-up (tag `m1-verified`). Milestone M2 adds the Claude Code, Codex and ACP (Antigravity) adapters,
tested against simulated CLIs only, and is accepted at `8bfb7bf`. Milestone M3 adds the web UI, tested the same
way. Milestone M4 gives each agent a git worktree of its own and lets the hub test a commit itself.
The M5 fixes make the hub work with the real Claude Code and Codex, which has been tried offline.
**The real programs are off unless you start Agent Room with `--live`.** Without it a
profile's `binary_path` must be one of the simulated CLIs in `tests/fakes/`, and any other is refused
before a process starts. `--live` has been tested with simulated programs only, and not on a Mac.
