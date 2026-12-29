# After V1

Left for later on 29 December 2026, because V1 ships on 5 January. The criteria D2 and D3 are in section 3 of
[M5_FIXES_PLAN.md](M5_FIXES_PLAN.md). What Codex found is in `M5_FIXES_VERIFICATION.md` on the branch `audit/m5-fixes-independent`.

**Do D3 before the real Claude and Codex are switched on.** It is the only check that sees what they really do.

| What | Where it stands | What is left |
|---|---|---|
| **D2, the mutation run** | Codex's run stopped early. 86 of its 341 suite runs have no usable result: C7i to C7l, C8, C9, and the four older cases MCb, MCd, MXb and AXb. Five others prove too little: B2j counts a chat that did not start, B5a to B5c a start that ran out of time, and A3q a wait that came to its end | Make the tests for these five say what they saw, and let the runner count nothing else. Then one full run of `python -m tests.m5_mutations` on a computer with room for it, about 20 minutes with four jobs |
| **D3, the run with the real programs** | The builder ran it at `937758e`, before the nine fixes. Codex could not: its computer cannot close off a space without a network, and has no `socat` | A run of `python -m tests.real_programs` by somebody else, at the commit that is to be accepted |
| **More mutation cases** | There is none for the nine fixes of 29 December. Each fix has a test that was seen to fail without it | Cases for these fixes in `tests/m5_mutations.py` |
| **Extra review rounds** | None since these fixes | A check that the nine findings are closed, and a fresh look at the changes |
