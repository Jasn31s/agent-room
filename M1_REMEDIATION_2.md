# Agent Room · M1 remediation, round 2

**Status: WORK IN PROGRESS — checkpoint, not for review.** This file is the durable checkpoint of the
second remediation. The final version replaces this section.

## Checkpoint

- Base: `f8ca474` (first remediation) merged with `a36a496` (`audit/m1-independent`, adds
  `M1_REVERIFICATION.md` only).
- Reproduced at `f8ca474`: the auditor's block (SHA-256 `5ce32b1f…c905`) ran 23 tests, 17 failed, the same
  17 on three runs, each with the tuple the report quotes. It is now `tests/reverification_m1.py`,
  byte-identical to the block.
- Current state of the working tree: baseline 18/18, `tests.audit_m1` 42/42, `tests.remediation_m1`
  26/26, `tests.reverification_m1` 23/23.

### Shared causes and the mechanism for each

| Cause | Findings | Mechanism |
|---|---|---|
| No rule ordered memory and SQLite | R01, R02, R14, R17 | Grant after commit, revoke before write. `_tx()` owns the commit and the rollback and quarantines a connection it cannot roll back; a grant needs exactly one changed row; `_end()` fences in memory first and records best effort; a start is one cleanup scope. |
| A launch's ownership ended early | R03, R14, R16 | A launch owns its starter, its delivery task and its approvals. The account reservation is durable (`agents.exit_confirmed`), cleared only by the adapter's confirmation or the human's (`confirm_stopped`). `close()` raises and stays open while a stop is unconfirmed. |
| Policy lived on one route | R08, R09, R10, R13 | `_identify()` classifies every call and gives it one typed identity; `_decide_by_rule()` is the one policy; room tool calls are judged by it too (`_permit`); manual rules use the same form (`_rule_subject`). |
| The storage boundary was per call site | R04, R05, R06, R11, R12, R15 | Reasons are scrubbed where they are written (`_set_state`, `_record`); names and paths that look like credentials are refused; usage labels come from a vocabulary; summaries are harvested from known places only; migration 003 re-applies all of it to old rows; a closed hub refuses with `HubError`. |
| The pause flag and the credit count could disagree | R07 | A paused room has no credit (also a trigger). A refund ends the pause and wakes the inboxes the pause turned away, once. |

### Still to do

- Fold in the independent analysis workflow's verified findings.
- `tests/remediation2_m1.py`: regressions beyond the auditor's 23.
- New mutation cases; update the three cases whose fragment changed (XCMD, H07b, and any other).
- Independent verification workflow on the finished code.
- Full runs: five suites, both mutation runners, `-X dev -W error::ResourceWarning`, CPython 3.12.
- ARCHITECTURE.md, README.md, final version of this file.
