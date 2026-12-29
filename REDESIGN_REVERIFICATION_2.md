# Redesign re-verification 2 · R-1 only

**ACCEPT** at [`ce7349a5358e23811120eca2559a9efb846ad9a8`](https://github.com/smalllimez-oss/agent-room/commit/ce7349a5358e23811120eca2559a9efb846ad9a8) on `claude/serene-ramanujan-f97d00`. This closes the [R-1 HOLD at d2c5855](REDESIGN_REVERIFICATION.md). Only the exact command matched. The single standalone UI run passed **96/96**.

## Five-command replay

I used a disposable hub and a simulated Codex agent named `c` in `demo`. I added the same five agent-scoped Allow rules for `commandExecution` and verified their distinct subjects in SQLite. I opened Decisions and rules and called the candidate's [actual nested `says` helper](https://github.com/smalllimez-oss/agent-room/blob/ce7349a5358e23811120eca2559a9efb846ad9a8/tests/m3_ui.py#L704-L708) on each rendered row. These strings were rule data. No command was executed.

Each row passed when compared with its own command. I then held the expected command at `"make 1"`. The table uses JSON escapes to show the exact whitespace.

| Rendered command | Compared with `"make 1"` |
| --- | --- |
| `"make 1"` | Match |
| `"make 10"` | Reject |
| `"make\n1"` | Reject |
| `"make\t1"` | Reject |
| `"make 1 "` | Reject |

All four mismatches failed at line 708 on the raw `dd` text list. The helper still checks the decision, scope, tool and field name. The [new control](https://github.com/smalllimez-oss/agent-room/blob/ce7349a5358e23811120eca2559a9efb846ad9a8/tests/m3_ui.py#L729-L735) requires the newline form to match itself and fail against the space form. The existing replay, removal, renewed prompt and history assertions remain intact.

## Change scope and standalone run

[`d2c5855` is the direct parent](https://github.com/smalllimez-oss/agent-room/compare/d2c585518384dc1a4ac887753344f0338596b4b6...ce7349a5358e23811120eca2559a9efb846ad9a8). The only changed files are `tests/m3_ui.py` and `REDESIGN_REPORT.md`. The production tree is identical. Comparing parsed class methods found one changed body, `Decisions.test_ac9_rules_are_listed_and_can_be_revoked`. The 96 test names are unchanged.

I ran `python -m unittest -v tests.m3_ui` once, on its own, after the separate five-row check. All 96 tests passed in 665.123 seconds with no skips, failures or errors. I used the default Linux fonts, CPython 3.12.14, SQLite 3.53.1, Playwright 1.63.0 and Chromium headless shell 153.0.8010.0. All CLIs were simulated. I made no code changes.
