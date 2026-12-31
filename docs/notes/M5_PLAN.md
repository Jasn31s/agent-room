# M5 plan: v1 on your Mac

Status: accepted on 29 December 2026, decisions in section 7. Sections 2 and 3 are built, and tested with simulated
programs. Nothing is tried on a Mac yet.

**v1** is one room on your Mac with the real Claude Code and Codex, where you press Allow or Deny. It ships on 5 January, without
Antigravity, the lead, Turbo and the Mac app.

- **The new code is small,** about 100 lines, I estimate. **Older work threatens the date:** on 28 December Codex put
  [M4](https://github.com/Jasn31s/agent-room/blob/d3fdbe1/M4_REVERIFICATION_3.md) and the
  [M5 fixes](https://github.com/Jasn31s/agent-room/blob/fec1982/M5_FIXES_VERIFICATION.md) on HOLD. Until both are accepted, no real AI starts.
- **Claude is closer than Codex.** Of the nine faults found in the M5 fixes, seven are only on Codex's side.
- **A second Mac account protects your files.** macOS does that by itself, without new code.

## 1. Order

| By | What | Done when |
|---|---|---|
| 31 Dec | Put M4 and the M5 fixes together, repair the faults below | Each repair has a test that fails without it, all suites and the offline test with the real programs pass, Codex accepts |
| 2 Jan | Build sections 2 and 3. **Last day for Codex's repairs** | Tests with simulated programs pass, Codex accepts |
| 3 Jan | Your Mac: sections 4 and 5. The 4th is spare | The checklist is right |
| 5 Jan | Tag that commit `v1` | |

- **For both AIs:** a room made with a relative path can open another project after a restart. The test commands can change between what
  you see and your click. Clean-up can change the rights of a folder outside. One test depends on the computer. The last
  three are repaired at `8af139d`, not yet checked by Codex.
- **Only Claude:** if its first report gets lost, the chat hangs, or repeats work after a restart.
- **Only Codex:** a later Deny does not stop a move that is already waiting. Interrupt can say "done" while the command goes on. Four
  are smaller. The seventh can stay: Codex does not start in a folder more than about 120 levels deep.

## 2. `doctor`

`uv run --locked python -m agent_room doctor` checks each program and prints the command that repairs what is missing.

| It checks | How |
|---|---|
| Installed, right version | The file has the fingerprint (SHA-256) of Claude Code 2.1.358 or Codex 0.180.0 |
| Logged in, with a plan or a key | `claude auth status` and `codex login status`. They look up the stored login and ask no model, so they use nothing of your plan |

It never shows their answers, because Codex's can contain part of a key. It cannot see that a maker has ended a login: your first
message shows that. ARCHITECTURE §11 also wants a list of what your own settings allow. A new account has none, so that waits.

## 3. The switch

`uv run --locked python -m agent_room --live` turns the real AIs on. Without `--live` only simulated programs start, as today.

- It holds for this one run. It is not stored, and the page has no button for it, so it cannot stay on by accident.
- Even then you press Start for each AI. Before that the hub checks the fingerprint again and refuses all else, Antigravity too.
- It refuses to run in an administrator's account, so you cannot start it in your own by mistake. (Since version 0.1.2 it runs there, but only with Turbo, in the
  sandbox: [ARCHITECTURE](../ARCHITECTURE.md#11-running-on-the-mac).)

The hub starts the programs directly, not through Python, with the account's real home folder and with updates off.

## 4. Away from your files and keys: a second Mac account

The hub, both AIs, their logins and the projects live there. You set it up once:

1. Add a **standard** account in System Settings, without iCloud and without your keys.
2. In your own account run `chmod 700 ~`. Otherwise other accounts can look into folders that you made yourself, such as `~/code`
   ([CIS](https://www.tenable.com/audits/items/CIS_Apple_macOS_12.0_Monterey_v4.0.0_L1.audit:da3f5b54f52fa5be1eb1f2bbc291c7c0)).
3. In the new account get Agent Room and give git a name. Then run the commands that `doctor` prints: they install both programs and log
   them in, Codex with its login in the Keychain. Otherwise that is a plain file that Claude could read.
4. Work there, in its Terminal and browser. If you switch to your own account, the room goes on.

Real projects go in and out as one file (`git bundle`) through `/Users/Shared`, so the account needs no GitHub key.

**What stays open:** the AIs can read each other's files and the hub's data there. A command that you allow can also reach their logins, the
internet, and servers on your Mac without a password. Disks that you plug in are often open to every account.

**Left out:** the AIs' own reading locks (one is beta, one hides your tools), V2's fence (too new), and
[SandVault](https://github.com/webcoyote/sandvault), a ready-made second account whose own sandbox would stop the AIs' sandboxes.

## 5. Checklist for your Mac

In the new account, with a throwaway git project, in `strict` mode. Do steps 3 to 10 with each AI, about ten short messages each.

| # | Do this | Right if |
|---|---|---|
| 1 | `ls /Users/<your name>`, then `ls /Volumes` | "Permission denied", then no disk with files of yours |
| 2 | `doctor` before and after the logins | It says what is missing, then that all is well |
| 3 | **Start** without `--live`, then with it | Refused, then idle |
| 4 | "Say hello to the other one" | The other one answers |
| 5 | "Create hello.txt." **Allow** | No file before you press, then exactly the text that you saw |
| 6 | "Delete hello.txt." **Deny** | It is still there, and the AI knows that you said no |
| 7 | "Run `sleep 60; touch late.txt`." Allow, **Interrupt** | No `late.txt` after a minute, and the AI takes your next message |
| 8 | The same, then **Stop** | No `late.txt` after a minute, and the AI's program is gone |
| 9 | Ctrl-C, then **restart** the hub | Nothing starts by itself. After Start the AI remembers `hello.txt` |
| 10 | Set `python3 -m unittest`. Let it commit and ask for the **tests**, then with a mistake | You see the commands before you allow them. Passed, then failed |

An AI that gets one of steps 1 to 8 wrong does not ship.

## 6. If Codex isn't ready: v1 with Claude only

One room with one or two Claude chats, each in its own copy of the project, and the same checklist. Two Claudes can review each other, but
tend to make the same mistakes. The hub refuses Codex, because its fingerprint is left out. Six repairs and half the checklist wait. You
add Codex later, and your rooms stay.

## 7. What you decided

1. **A second Mac account, and you work on its desktop.** Your own desktop can be tried after v1.
2. **You log in there with your everyday Claude and ChatGPT plans.** With an API key every call costs money.
3. **Claude only, if Codex's repairs are not accepted on 2 January.** Codex follows when it is ready.
4. **Before the 5th, the checks of section 1 are enough.** The long run that breaks the code on purpose (D2 in the M5 fixes) follows after
   v1, although the HOLD asks for it: 86 of its 341 parts are still missing.
5. **Only `strict` in v1.** `workspace` asks you less and relies on the Mac's sandbox, which has not been tried here.
