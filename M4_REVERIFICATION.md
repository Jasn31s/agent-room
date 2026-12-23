# M4 re-verification · 2026-12-23

**HOLD on [`76217809a9e5f03e5fb74d4e390dca3eb41b09c2`](https://github.com/smalllimez-oss/agent-room/commit/76217809a9e5f03e5fb74d4e390dca3eb41b09c2).** This is still the newest commit visible on `smalllimez-oss/agent-room` branch `claude/inspiring-dijkstra-kq6xbp`. It is the exact revision in [the first verification](M4_VERIFICATION.md). The reported fix was unavailable for review. The decision applies only to this commit.

## Revision and control

- Repeated remote ref lookups, an explicit fetch and GitHub’s commit API returned the same full SHA. GitHub’s comparison with `7621780` reported zero commits ahead, zero behind and no changed files. I also checked all ten remote branch tips. None contained a later change to the M4 mutation catalog.
- **Production is unchanged.** The `agent_room/` tree is `9b19690cc75f8723e1c7d742f70dbe3d0b2aa0fc`. Tests and documentation are unchanged too. GitHub’s blobs for `tests/m4_mutations.py` and `tests/m4_verify.py` match the local pin. Prior results for AC-1 through AC-20 stand.
- **Fresh control passed.** In a clean detached worktree, `python -m unittest -v tests.m4_verify` ran all 62 tests in 81.368 seconds with no failures, errors or skips. I used Linux UID 1000, CPython 3.12.14, SQLite 3.53.1, Git 2.56.1, simulated CLIs and temporary projects.
- **There were no new or changed cases to run.** The catalog still has 99 distinct M4 cases and nine inherited cases. `tests.m4_mutations.unmatched()` returned an empty list. I compared the cases against the plan and the failing test names from my earlier 108-case run. No new mutation result is claimed.

## Coverage by protection

[AC-21](M4_PLAN.md#L165) requires a case per named protection for these four criteria. The table distinguishes the behavior tested in the control from what the mutations actually change.

| Criterion | Protection | Evidence at the pinned commit |
| --- | --- | --- |
| [AC-5](M4_PLAN.md#L139) | Project hooks, filesystem monitor, filters, remote helpers, repository selection and the agent worktree’s Git metadata | A5a covers hook configuration. A5b–A5d cover the shared configuration, fetch source and worktree selection. A5i–A5m cover the Git view and its paths. The functional fixture includes the file monitor. I could not confirm a distinct mutation for it. The AC-5 cases retain the explicit monitor setting, and none triggered the project hook/monitor test in the previous run. |
| AC-5 | Hub environment, user filter, command environment and isolation of project branches, configuration and pushes | A5e and A5f exercise the two environments, including the filter and repository selection. A5g and A5h exercise isolation of the checkout. |
| [AC-7](M4_PLAN.md#L141) | Missing commands or repository, agent ref syntax, missing human ref, attached sessions, concurrent or duplicate requests, remembered denial, CLI classification and command validation | A7a–A7l cover these checks. A7m–A7o cover replacement, ambiguity and object identity. |
| AC-7 | Unknown or dash-prefixed ref must leave no run | **Gap from the first report remains.** The [functional test](tests/m4_verify.py#L722-L745) checks both. No listed case undoes the [ordinary unresolved-ref refusal](agent_room/hub.py#L1370-L1371). Ambiguous and unresolved names are different conditions. |
| [AC-9](M4_PLAN.md#L143) | Isolation from prior output, read-only directories, links, cross-room overlap and verdict framing | A9a–A9d and A9l exercise cleanup and serialization. A9e, A9f and A9m cover output marking and the closing verdict. The test checks both verdict lines. Those cases leave the opening verdict in place. A9n–A9r add history and cleanup checks. |
| AC-9 | Memory, redaction across the cut, hidden run path and retained output length | A9j tests memory, A9g–A9i redaction and A9k path display. **Gap from the first report remains.** A9g preserves the final slice. No case relaxes the [4,000-character cap](agent_room/verify.py#L468), which the [functional test](tests/m4_verify.py#L1003-L1007) checks separately. |
| [AC-15](M4_PLAN.md#L156) | Denial, stop and interrupt before start, no unwanted turn, later denial or revocation, and continuation after start | A15a covers human refusal, A15b–A15d and A15h cover withdrawal and delivery, A15e and A15f cover queued decisions, and A15g covers the shared boundary between pending and active runs. Each was detected by an AC-15 test in the earlier run. |

The two original gaps alone keep AC-21 open. Recheck the follow-up commit once its SHA is available. Compare the production tree, map the revised catalog to the protections above, then run each added or changed case against a passing control and confirm that the intended assertion fails. A suite timeout or an unrelated failure does not count.
