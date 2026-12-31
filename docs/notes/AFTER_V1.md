# After V1

Left for later on 29 December 2026, because V1 ships on 5 January. The criteria D2 and D3 are in section 3 of
[M5_FIXES_PLAN.md](M5_FIXES_PLAN.md). What Codex found is on the branch `audit/m5-fixes-independent`: `M5_FIXES_VERIFICATION.md` at
`6763536`, and `M5_FIXES_REVERIFICATION.md` at `c4fb127`.

D3 is the only check that sees what the real Claude and Codex do. So far only the builder has run it.

| What | Where it stands | What is left |
|---|---|---|
| **D2, the mutation run** | Codex's run stopped early. 86 of its 341 suite runs have no usable result: C7i to C7l, C8, C9, and the four older cases MCb, MCd, MXb and AXb. Five others prove too little, and still did at `c4fb127`: B2j counts a chat that did not start, B5a to B5c a start that ran out of time, and A3q a wait that came to its end | Make the tests for these five say what they saw, and let the runner count nothing else. Then one full run of `python -m tests.m5_mutations` on a computer with room for it, about 20 minutes with four jobs |
| **D3, the run with the real programs** | The builder ran it at `c4fb127`, with all fixes of the first check: 92 of 92. Codex cannot: its computer cannot close off a space without a network, and has no `socat` | A run of `python -m tests.real_programs` by somebody else |
| **More mutation cases** | There is none for the eleven fixes of 29 December. Each fix has a test that was seen to fail without it | Cases for these fixes in `tests/m5_mutations.py` |
| **Extra review rounds** | Codex has looked at the first nine fixes and at what had changed up to `c4fb127` | A fresh look at everything |

## What else Codex saw at `c4fb127`

None of this holds V1 back.

| Who | What happens | What could be done |
|---|---|---|
| Both | **A long press.** You press the button that runs the tests, or Space on it, and before you let go the room's commands change. Then the new ones run, which the page shows by then, and not the ones that you pressed on | Drop a press that is under way when the commands change |
| Both | **Rooms from before `d213286`** with a relative folder, such as `notes`, still open another folder if the hub is started elsewhere | Nothing for V1, which begins with a new database. Make such a room again |
| Codex | **Two rules for one file.** You revoke the rule that allowed the first place of a move, while another one allows it too. The move goes on, as that one says, but the record names the revoked rule. A deny always wins. ARCHITECTURE §9 speaks of the rule that gave the yes | Put the rule that counts into the record, or say in §9 that any rule will do |
| Both | **Two page tests failed once on a busy computer:** `test_ac5_two_agents_and_the_human_converse` and `test_the_demo_can_be_followed` in `tests/m3_ui.py`. They wait five seconds for a request. Alone they passed | Give them more time |
| Both | **How the real programs spell a path** is not known: with `..` behind a link, as in the first finding, or already shortened | Look at it when the real ones run |
| Codex | **Whether a real command goes on when Codex crashes** is not known. The simulated one does, and the hub warns | Try it with the real one |

## What Codex saw at `a0403ef`

The report is `M5_FIXES_REVERIFICATION_3.md` on `audit/m5-fixes-independent`. Stop and Interrupt end the command in all four cases, and the
warnings work. Codex still said **HOLD**, for both AIs, because of the first two rows. They went into V1 as known limits on 30 December 2026,
by the owner's decision and not by an ACCEPT. Until they are repaired: use projects with git, and start nothing of your own in an agent's folder.

| Who | What happens | What could be done |
|---|---|---|
| Both | **A program of yours can be ended.** You start one in the background in an agent's own worktree, and its shell ends. Stop and Interrupt take it for the agent's. In the project's own folder it goes on | Do not end what is only guessed to be the agent's: warn that it may still be running |
| Both | **A command of another agent can be ended.** In a room without git, a command in the background that was allowed within about a second of the first agent's | The same |
| Both | **Two kinds are missing from the list in ARCHITECTURE §3:** a detached command whose folder cannot be read, and, after an interrupt of Codex, a command that appears later than a second after it was allowed | Add them, and warn about the first |
