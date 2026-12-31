# Agent Room M2 independent reverification, round 4

**HOLD at [e1feaaa][code] for simulated adapters.** Both round-3 blockers are fixed. One material AC-6 failure remains. Replaying a completed Codex file change that the prior read-only launch already reported causes a second violation and stops an unrelated resumed turn. When that turn has already been acknowledged, its input stays delivered, its buffered reply never reaches chat, and only the waiting peer message goes out on the next start.

| Area | Decision | Evidence on both SQLite versions |
|---|---|---|
| AC-6 · Codex completion and output | Round-3 blocker cleared | Probe A passed unchanged. Foreign and unnamed output left the current reply intact. The peer waited for the matching completion. |
| AC-4 · ACP acknowledgement | Round-3 blocker cleared | Probe B passed unchanged. The same line order gave the same delivery and restart result in both write groupings. |
| AC-6 · Codex read-only resume | **Material blocker** | An exact replay of `t1/fc1` stopped `t2`. With no replay, the same resumed launch completed `t2` and delivered the peer message as `t3`. |
| ID-less output | Deferred native check | An unnamed completion, reply or reasoning item did not affect the named turn. A replayed tool action with its turn ID omitted had the same cross-turn effect as the named replay above. |

I read the [M2 plan][plan], [round-3 audit][previous], [round 4][four] and [round 4B][fourb] in full. I applied 4B's line-order rule. 4B withdrew the rule giving a refusal priority within a read, the suppression of the corresponding text and mutations `R7b` and `R7c`.

The tested development revision on `claude/loving-bell-ttkwly` was `e1feaaaa494422db82a4d81bc65eed4fd4e17f80`. The following commit `1ed1b62` changes only reports and README. The comparison code was [807b138][old], followed by documentation at `d3861ae`. This report starts from [dfe17fd][previous] on `audit/m2-independent`. I used detached code worktrees, synthetic JSON lines, the shipped simulated CLIs, the hub, local databases and loopback MCP. Live execution stayed disabled. No production edit, main merge or M3 work was performed.

## AC-6 · A historical file change can stop a new launch

The [4B trade-off][fourb] describes a duplicate tool record. I checked what happened to the process, delivery rows, peer and reply as well. All file changes below are synthetic notifications. The fake never edits a project file.

1. I launched a read-only Codex agent on `thr_demo`, posted `one` and waited for `t1` to be named and delivered. The simulated CLI then sent a completed `fileChange` with item ID `fc1`. The first refusal is expected under [§9][policy]. I checked the tool and violation records and waited for exit confirmation.
2. I reopened the same database. The hub launched nothing automatically. An explicit start resumed the same thread in read-only mode. I posted `two` and used a ping and a fake-only barrier to check that `t2` was running, with `SECOND` buffered, two delivered rows and no published reply. I posted `PEER` from another agent and verified that it waited.
3. I released the fake with instructions to send the **identical** old item followed by the true `t2` completion. The control sent the completion alone. In the separated schedule the refusal can kill the fake before it writes that completion. In the combined schedule both lines are already on the wire. Each replay ran with a 300 ms gap and as a single write. I also varied the item, replayed it before the answer, and checked the actual queue on another hub restart.

| Input on resume | New action records | State and durable outcome |
|---|---|---|
| No old item | None | Idle. Three delivered, exactly one `SECOND`. |
| Old item with status `failed` | Tool only | Same successful completion and peer delivery. |
| **Same `t1/fc1` again while `t2` runs** | **Tool, violation** | **Refused. Two delivered, peer queued, no reply. Next clean start received only `PEER`.** |
| Same item before the `t2` answer | Tool, violation | Refused. `two` stayed queued. Next clean start received `two`. |
| Exact replay with `turnId` absent on both occurrences | Tool, violation | Refused during `t2`. Two delivered, peer queued, no reply. |
| Fresh completed `t2/fc2` | Tool, violation | Correctly refused the read-only launch. |

The named case alone establishes the failure. On both runtimes I observed `unsupervised action: a file was changed in read-only mode`, removal of the active adapter and token, `exit_confirmed=1` and disappearance of the fake PID. The already acknowledged `two` was not retried, consistent with [§4][inbox]. The lost result is a consequence of stopping its launch. The peer was recoverable. In a separate control, a first report naming a previously completed `t1` also triggered refusal. That first report could represent a previously unreported action. The verdict relies on the **already observed replay**.

[Codex processes actions][actions] before checking ownership or holding the frame for the start answer. A completed file change in read-only mode emits a violation without consulting thread, turn or item identity. [The hub][events] treats that signal as belonging to the new launch and [ends it immediately][end]. The new process is the source of the replay, so the old-launch callback check cannot filter it. The [R9 guard][guard] tests a first report for an unfamiliar turn on a fresh launch. It does not exercise an action already handled on a previous launch.

**Why this blocks simulated M2.** Whether native Codex sends this replay is unconfirmed. The simulated resume attributes a previously handled action to a different launch, interrupts an acknowledged turn and prevents a valid reply. The ID-less tool variant had a cross-turn effect too. The fixture establishes that the action was historical. It cannot establish which identifiers a native server guarantees or how it marks replays.

**To clear HOLD**, demonstrate that a known historical replay leaves the resumed turn operational through its real completion and subsequent peer delivery. Preserve immediate reporting for a genuinely new or uncertain read-only change, including during startup, before the turn is named or when an answer never arrives. Simply dropping every foreign or unidentifiable tool item could conceal a real action. Keep the current tool-before-violation order and storage restrictions. Rerun the reproducer below alongside both original probes and the changed tests.

## AC-6 · Completion, reply, reasoning and routing

I extracted the two Python blocks from [dfe17fd][previous] unchanged. Both SHA-256 values match 4B. Each ran once at `807b138` and three times at `e1feaaa` **per runtime**.

| Probe | SHA-256 | `807b138` | `e1feaaa` |
|---|---|---|---|
| A | `a838069ddf85e313bbb19a462ead80f217ec19ed9fba9efad0d8cf9b86a5af03` | 10/10 | 10/10 every run |
| B | `efbfc0ecd7d27497431fdd53a5dd591ec3ed6ace839b8d4bc10df1e42bdd7743` | 5/6, only `minimaltogether` failed | 6/6 every run |

Probe A completed `t1`, restarted the hub, then explicitly resumed `thr_demo` with an empty retirement set. All ten checkpoints were `('t2', 'SECOND', False, 'running', (['delivered', 'delivered'], []))`. This covers control, an old completion after naming, a missing ID, a replay before the answer and a replay between the item and delayed start notification. The fake verified `turn/interrupt(t2)`. Two matching completions published one `SECOND`.

I also tested **18 independent resumed sequences per runtime**. I inserted a foreign message, reasoning summary and completion for `t1`, an unseen `tx` or no turn ID. They arrived before the answer with the correct output already on the wire, between answer and start notification, or after naming. I used both groupings and repeated the unrelated frames between matching completions. Before the interrupt there was no idle event or chat, only the current summary was stored, and the peer row remained queued. The fake required the interrupt before accepting the peer envelope as a fresh `turn/start`. The only chat was `SECOND`. All three inputs ended delivered. The database contained neither the unrelated output nor the current item's private content marker.

The shipped [R6 and R9 cases][routing] additionally covered replayed `turn/started` and valid fast completion before or just after the answer. A genuine fast completion left the turn retired, idle and unavailable to interrupt. A peer then started a new turn. [The start answer][naming] establishes the ID used when replaying held frames in arrival order.

## AC-4 · ACP line order and restart delivery

Probe B sent exactly one tool update and a JSON-RPC `-32602` error. A missing ID with invalid status and an ID with `"status":"bogus"` both left `FIRST` queued. The resumed fake received `FIRST` and `SECOND` in order. The minimal valid update with `{"toolCallId":"i"}` acknowledged in both groupings. Only `SECOND` was offered on resume. The prior revision incorrectly retried the combined minimal case.

I independently validated the parameters against `SessionNotification` using Draft 2020-12. The fixture symlink and the new package file match the prior schema byte for byte, SHA-256 `20733502ca057586f264ace225f4ce8145fbf2ad7eeef7634cdd09bc86223fd2`. All 313 schema references resolve within the document. [The reader][rpc] settles the RPC on its answer line. [ACP][update] accepts valid output only during an unanswered same-session prompt. [The sender][ack] honors that acknowledgement even when the answer is ready by the time it runs.

For each runtime I generated **42 valid updates**. I used text, image, audio, resource link, embedded text and embedded blob as both message and thought chunks. I tested an empty plan and one with all nine priority/status pairs. For each of `tool_call` and `tool_call_update` I tested the minimal form, every one of the ten schema tool kinds with `completed`, and `read` with each of the other three statuses. All 42 acknowledged while the fake withheld the answer until `session/cancel`. I observed a running agent, a pending prompt RPC, a delivered row and no early chat.

I then tested **188 order and restart cases per runtime** with the same 300 ms and single-write schedules. Each refusal was a JSON-RPC error, distinct from a successful prompt result containing a stop reason.

| Wire order | Cases | Before restart | Envelopes verified by the resumed fake |
|---|---:|---|---|
| Each valid update, then refusal | 84 | Delivered | `SECOND` |
| Refusal, then each valid update | 84 | Queued, no late chat or tool | `FIRST`, `SECOND` |
| One of six invalid updates, or all six, then refusal | 14 | Queued | `FIRST`, `SECOND` |
| Invalid, valid text, refusal | 2 | Delivered, one `VALID` | `SECOND` |
| Invalid, refusal, valid text | 2 | Queued | `FIRST`, `SECOND` |
| Other session's text, refusal | 2 | Queued | `FIRST`, `SECOND` |

The invalid updates covered a bogus status, invalid annotations, unknown tool kind, incomplete thought audio, invalid plan status and an embedded blob missing its URI. After a real hub restart without automatic relaunch I compared each queued ID and body, posted `SECOND` while stopped, then explicitly resumed. All 86 acknowledged cases omitted `FIRST`. All 102 queued cases included the original `FIRST` before `SECOND`. Each ended with two delivered rows, one new `RETRY` and an empty queue. Only valid message text read before refusal produced prior chat.

## Regression comparison and acceptance runs

I used the identical `e1feaaa:tests/m2_remediation.py` (SHA-256 `eae9b018707a3f865f875b242610665b8f97ef38848af05880e8d6e3d22a73c6`) in a disposable `807b138` checkout. It was the only changed file there. I ran the old-code probes from an untouched checkout. Both environments used locked uv dependencies on Linux x86-64 with `jsonschema` 4.26.0. I verified the engine with both `sqlite3.sqlite_version` and `SELECT sqlite_version()` from fresh interpreters with an empty environment. The comparison functional runs used `-X dev -W error::ResourceWarning`.

| Test or group | CPython 3.12.14 / SQLite 3.53.1 | CPython 3.12.3 / SQLite 3.46.1 |
|---|---|---|
| Same 22 regressions at `807b138` | 20 passed, 2 methods failed, 14 failed subtests, exit 1 | Same |
| M1 discovery, audit, remediation, reverification, remediation2, audit round 2, remediation3, remediation4 at `e1feaaa` | 18, 42, 25, 23, 56, 26, 52, 3 run | Same |
| AC-9 M1 subtotal | 245 run, 235 passed, 10 expected errors | Same |
| M2 gate, process, contract, end to end | 11, 11, 20, 1 passed | Same |
| M2 remediation at `e1feaaa` | 22/22 passed, exit 0 | 22/22 passed, exit 0 |
| **All 13 suites at `e1feaaa`** | **310 run, 300 passed, 10 expected errors** | **Same** |
| `tests.superseded` | Exit 0 | Exit 0 |
| `tests.audit_mutations` | 10/10 detected, exit 0 | 10/10 detected, exit 0 |

Both old-code runs reproduced the exact same **14 assertion failures** described in 4B.

- R7 had four. Combined `minimal` and `text` were queued and both restart queues incorrectly contained `FIRST`. The combined text also lost `PARTIAL`.
- R9 had ten. All six running checkpoints contained old reasoning. In `after` and `answered`, both groupings also buffered `STALE` and the four final chat checks saw it in place of `SECOND`.
- The violation guard and the changed R2, R4 and R6 methods passed on both revisions. The updated waits check state directly after processing. The R9 guard's expected first refusal is compatible with the separate replay failure.

Each suite ran in its own process. Only `reverification_m1` and `audit_m1_round2` exited 1, with two and eight errors respectively. I compared all ten IDs against [the retired migration tests][superseded]. No skips, unexpected failures or ResourceWarnings appeared in the thirteen suites. Independent probes and mutations are separate from these method counts. The audit mutation counts for M1–M7 were `13, 1, 2, 6, 1, 1, 2`, for P1–P3 `2, 1, 2`, with one failure per P control.

AC-1, AC-2 and AC-11 retained the gate, child environment and loopback restrictions. The changes since round 3 add no process or network call. The simulated contracts passed mode and handshake checks, approval routing and allowlisted storage (AC-3, AC-5 and AC-7). The [loopback MCP test][e2e] passed AC-8, including allow and deny, six ordered chat messages, child shutdown and restart without relaunch.

### AC-10 · Affected mutations

I selected all 52 labels in `adapters.codex`, `adapters.acp` and `adapters.jsonrpc` by module, matching 4B. I used [the shipped runner][runner] with three workers per runtime, the unmutated controls first and **120 seconds per suite**. I checked individual outcome columns because a deadline hit also counts as detection in the runner. The other 24 M2 and 233 M1 cases were outside this rerun. Separately, all 309 catalogue labels were unique and every fragment matched once on both runtimes. All 304 Python variants compiled and all five SQL variants applied to fresh in-memory databases.

**52/52 detected by completed suites on each runtime after rerunning `R2a`.** Both 52 × 13 runs exited 0, with all 13 controls clean, zero survivors and zero runner errors. I could not reproduce 4B's zero timeouts on the first pass. With both matrices running concurrently on two shared CPUs, only `R2a` reached the 120-second limit in `m2_remediation` on each runtime. The other twelve suites did not detect it. I repeated the full control and all thirteen suites for that label with one worker per runtime and the same deadline.

| SQLite | Initial detections by completed suites | Initial deadline hits | `R2a` rerun | Final detections |
|---|---:|---:|---|---:|
| 3.53.1 | 51 | 1 | 24 failing IDs in 22 methods, no timeout, exit 0 | 52 |
| 3.46.1 | 51 | 1 | 25 failing IDs in 22 methods, no timeout, exit 0 | 52 |

Each case had a positive count in `m2_contract` or `m2_remediation`. The runner counts test and subtest IDs in the numerator and methods in the denominator. Besides `R2a`, the two runs differed in `m2_remediation` for `R6a` (29 vs 28) and `R8a` (6 vs 9). `R9b` had an extra `m2_contract` failure on 3.53.1 only. Both runtimes detected it with four direct R9 assertions. I consider sensitivity to machine load a runner limitation.

In separate fresh processes I applied the same six changed mutations in memory and inspected `unittest.TestResult` for the targeted methods. Seven unmutated methods passed. These counts cover only the listed methods. The full runner can additionally detect a mutation in other methods or suites.

| Label | Methods observed | Direct failed assertions per runtime |
|---|---|---:|
| `R2a` | R2, R4 retirement, R6 fast completion | 6 |
| `R4a` | R6 stale completion and peer | 14 |
| `R6a` | R6 stale completion and R9 reply | 20 |
| `R8a` | R7 update then refusal with restart | 4 |
| `R9a` | R9 reply and reasoning | 10 |
| `R9b` | R9 first read-only violation | 4 |

`R2a` left the turn current and running in R2 together, both R4 retirement cases and R6 `earlyapart`, `earlytogether` and `quicktogether`. `R8a` broke both combined valid updates and their retry expectations. The table excludes an additional internal poll expiry in R6 `quickapart` under `R2a` on each runtime and three in R7 retry under `R8a` on 3.53.1. `R9b` shows why the first-report guard matters. It does not establish that repeated refusals are correct.

## Minor issues and deferred integration

- The generic Codex denial reason and launch-lifetime growth of `finished` remain minor. Duplicate tool entries alone would also be minor. The demonstrated second refusal is the blocker.
- A missing turn ID on a terminal frame could leave a turn running indefinitely without intervention. An unnamed reply could be dropped. Neither altered a named turn in the output checks.
- Native ordering, stable identifiers, actual replay behavior, ACP's inferred acknowledgement and strict optional-field handling, provider versions, recorded fixtures, macOS, tier 3 and the outstanding security verification remain open. No vendor CLI, login or live provider endpoint was used.

## Reproduction

From a clean checkout with both branches fetched, set `PYTHON312` to each interpreter in turn. I used the provided CPython 3.12.14 and a workspace-local Ubuntu CPython 3.12.3 linked to the system SQLite 3.46.1. The old-code regression comparison changes only a disposable copy of the test file. Run without `set -e` to retain the expected nonzero exits.

```bash
work=$(mktemp -d "$PWD/../verify4.XXXXXXXX")
git worktree add --detach "$work/new" e1feaaa
git worktree add --detach "$work/old" 807b138
git worktree add --detach "$work/overlay" 807b138
cd "$work/new"
mkdir "$work/home" "$work/tmp"
UV_PROJECT_ENVIRONMENT="$work/venv" uv sync --locked --python "$PYTHON312"
export HOME="$work/home" TMPDIR="$work/tmp"
py="$work/venv/bin/python"
env -i "$py" -c 'import sys,sqlite3; print(sys.version,sqlite3.sqlite_version,sqlite3.connect(":memory:").execute("select sqlite_version()").fetchone())'
flags=()
if [[ $("$py" -c 'import sqlite3; print(sqlite3.sqlite_version)') == 3.46.1 ]]; then
  flags=(-X dev -W error::ResourceWarning)
fi
git show dfe17fd:M2_REVERIFICATION_3.md |
  sed -n '/^import asyncio, unittest$/,/^unittest.main(verbosity=2)$/p' > "$work/A.py"
git show dfe17fd:M2_REVERIFICATION_3.md |
  sed -n '/^import unittest, json$/,/^unittest.main(verbosity=2)$/p' > "$work/B.py"
sha256sum "$work"/{A,B}.py tests/m2_remediation.py tests/fixtures/acp/schema.json
for probe in A B; do
  (cd "$work/old" && "$py" "${flags[@]}" - < "$work/$probe.py")
  for run in 1 2 3; do "$py" "${flags[@]}" - < "$work/$probe.py"; done
done
cp tests/m2_remediation.py "$work/overlay/tests/"
(cd "$work/overlay" && "$py" "${flags[@]}" -m unittest -v tests.m2_remediation)
"$py" "${flags[@]}" -m unittest discover -s tests -t . -v
for suite in audit_m1 remediation_m1 reverification_m1 remediation2_m1 audit_m1_round2 \
             remediation3_m1 remediation4_m1 m2_gate m2_process m2_contract m2_e2e m2_remediation
do
  "$py" "${flags[@]}" -m unittest -v "tests.$suite"
  echo "$suite exit $?"
done
"$py" "${flags[@]}" -m tests.superseded
"$py" "${flags[@]}" -m tests.audit_mutations
labels=$("$py" - <<'PY'
from tests.remediation_mutations import CASES, SUITES, SUITE_TIMEOUT
selected = [l for l,mod,*_ in CASES if mod in ("adapters.acp","adapters.codex","adapters.jsonrpc")]
assert len(selected)==len(set(selected))==52 and len(SUITES)==13 and SUITE_TIMEOUT==120
print(*selected)
PY
)
MUTATION_JOBS=3 "$py" -m tests.remediation_mutations $labels
MUTATION_JOBS=1 "$py" -m tests.remediation_mutations R2a
```

### Independent replay reproducer

Run from `e1feaaa` using the same shell variables. The synthetic `audit/release` notification lets the fake advance only after the database checkpoints. It does not supply a turn ID or simulate an acknowledgement. The first launch is intentionally refused. The test expects the resumed launch to complete without a second violation. An extra tool record alone would pass. Both controls passed. Expect four direct failures at this revision, `namedapart`, `namedtogether`, `idlessapart` and `idlesstogether`.

```bash
"$py" "${flags[@]}" - <<'PY'
import unittest
from tests import m2_remediation as m
from tests.m2_util import M2Case
from tests.util import until

class Replay(M2Case):
    rows, settled, finish, restart, read_through = (
        m.Remediation.rows, m.Remediation.settled, m.Remediation.finish,
        m.Remediation.restart, m.Remediation.read_through)

    async def test_change(self):
        peer, _ = self.hub.create_agent(self.room,"peer","claude","sim","strict")
        gate = {"recv":{"jsonrpc":"2.0","method":"audit/release"}}
        for case in ("control","named","idless"):
            old = {"method":"item/completed","params":{"threadId":"thr_demo","turnId":"t1",
                   "item":{"id":"fc1","type":"fileChange","status":"completed",
                           "changes":[{"kind":"update","path":"/workspace/a.py"}]}}}
            if case=="idless":
                del old["params"]["turnId"]
            for group,writes in m.grouped(*([] if case=="control" else [old]),m.completed("t2")):
                name = case+group
                with self.subTest(name=name):
                    i = await self.launch(name,"codex",m.prompt,m.lines(*m.named("t1",3)),
                                          m.ping,m.pong,gate,m.lines(old),mode="read-only")
                    def events():
                        return [r[0] for r in self.q("SELECT type FROM events WHERE agent_id=? "
                            "AND type IN ('tool','violation') ORDER BY id",i)]
                    await self.hub.post(self.room,None,name,"one")
                    await self.read_through(i,2)
                    self.assertEqual(self.made[name].turn_id,"t1")
                    await self.made[name].rpc.notify("audit/release")
                    await until(lambda:i not in self.hub.launches)
                    self.assertEqual((self.state(i),events()),("refused",["tool","violation"]))
                    await self.restart()
                    self.assertFalse(self.hub.launches)
                    tail = [gate,*writes,*m.peer_turn]
                    self.script(i,m.prompt,m.lines(*m.named("t2",3),m.agent_message("t2","SECOND")),
                                m.ping,m.pong,*tail)
                    await self.hub.start_agent(i)
                    a = self.made[name]
                    await self.hub.post(self.room,None,name,"two")
                    await self.read_through(i,len(tail))
                    self.assertEqual((a.thread_id,a.turn_id,a.reply,self.state(i)),
                                     ("thr_demo","t2","SECOND","running"))
                    await self.hub.post(self.room,peer,name,"PEER")
                    await until(lambda:self.hub.launches[i].delivery.done())
                    self.assertEqual(self.rows(i),(["delivered","delivered","queued"],[]))
                    await a.rpc.notify("audit/release")
                    await until(lambda:i not in self.hub.launches or self.settled(i))
                    self.assertEqual(self.failures(i),[])
                    result = self.state(i),self.rows(i),events()
                    print(name,result,flush=True)
                    await self.hub.stop_agent(i)
                    self.assertEqual(result[:2],("idle",(["delivered"]*3,["SECOND"])))
                    self.assertEqual(result[2].count("violation"),1)

unittest.main(verbosity=2)
PY
```

[code]: https://github.com/smalllimez-oss/agent-room/tree/e1feaaaa494422db82a4d81bc65eed4fd4e17f80
[old]: https://github.com/smalllimez-oss/agent-room/tree/807b1380f9e414378cacbb53561a3d7cc6dfc881
[plan]: https://github.com/smalllimez-oss/agent-room/blob/e1feaaaa494422db82a4d81bc65eed4fd4e17f80/M2_PLAN.md
[previous]: https://github.com/smalllimez-oss/agent-room/blob/dfe17fd1d9ca5e53bde57382d2c796d0fd18663a/M2_REVERIFICATION_3.md
[four]: https://github.com/smalllimez-oss/agent-room/blob/d3861aed68973f7855c056db83521733b5d79023/M2_REMEDIATION_4.md
[fourb]: https://github.com/smalllimez-oss/agent-room/blob/1ed1b62d14ade7ae030cd8dc4199b50df74bbbe5/M2_REMEDIATION_4B.md
[policy]: https://github.com/smalllimez-oss/agent-room/blob/e1feaaaa494422db82a4d81bc65eed4fd4e17f80/ARCHITECTURE.md#L924-L950
[inbox]: https://github.com/smalllimez-oss/agent-room/blob/e1feaaaa494422db82a4d81bc65eed4fd4e17f80/ARCHITECTURE.md#L386-L429
[actions]: https://github.com/smalllimez-oss/agent-room/blob/e1feaaaa494422db82a4d81bc65eed4fd4e17f80/agent_room/adapters/codex.py#L121-L161
[events]: https://github.com/smalllimez-oss/agent-room/blob/e1feaaaa494422db82a4d81bc65eed4fd4e17f80/agent_room/hub.py#L877-L917
[end]: https://github.com/smalllimez-oss/agent-room/blob/e1feaaaa494422db82a4d81bc65eed4fd4e17f80/agent_room/hub.py#L817-L865
[guard]: https://github.com/smalllimez-oss/agent-room/blob/e1feaaaa494422db82a4d81bc65eed4fd4e17f80/tests/m2_remediation.py#L474-L487
[routing]: https://github.com/smalllimez-oss/agent-room/blob/e1feaaaa494422db82a4d81bc65eed4fd4e17f80/tests/m2_remediation.py#L422-L509
[naming]: https://github.com/smalllimez-oss/agent-room/blob/e1feaaaa494422db82a4d81bc65eed4fd4e17f80/agent_room/adapters/codex.py#L79-L98
[rpc]: https://github.com/smalllimez-oss/agent-room/blob/e1feaaaa494422db82a4d81bc65eed4fd4e17f80/agent_room/adapters/jsonrpc.py#L40-L73
[update]: https://github.com/smalllimez-oss/agent-room/blob/e1feaaaa494422db82a4d81bc65eed4fd4e17f80/agent_room/adapters/acp.py#L147-L170
[ack]: https://github.com/smalllimez-oss/agent-room/blob/e1feaaaa494422db82a4d81bc65eed4fd4e17f80/agent_room/adapters/acp.py#L94-L124
[runner]: https://github.com/smalllimez-oss/agent-room/blob/e1feaaaa494422db82a4d81bc65eed4fd4e17f80/tests/remediation_mutations.py#L496-L572
[superseded]: https://github.com/smalllimez-oss/agent-room/blob/e1feaaaa494422db82a4d81bc65eed4fd4e17f80/tests/superseded.py#L20-L36
[e2e]: https://github.com/smalllimez-oss/agent-room/blob/e1feaaaa494422db82a4d81bc65eed4fd4e17f80/tests/m2_e2e.py#L25-L73
