# Agent Room M2 independent reverification, round 3

**HOLD at [`d3d135b`](https://github.com/smalllimez-oss/agent-room/tree/d3d135b14d620670a35744011016b4c0c300b64b) for simulated adapters.** The two round-2 reproductions now pass. Two additional cases still affect delivery on both required SQLite versions.

| Criterion | Decision | Observable consequence |
|---|---|---|
| AC-6 | **Material blocker** | A previously unseen completion during `turn/start` can make a running Codex agent appear idle. The hub offers a peer message too early. One frame ordering also publishes the active reply early. |
| AC-4 | **Material blocker under the stated refusal rule** | The hub records a refused prompt as delivered when the only output was an invalid tool status update. The resumed fake never receives that message. The original missing-content cases are fixed. |
| AC-6, no ID | Deferred native check | Ignoring a completion without an ID preserved the named turn, buffer and interrupt. A later matching completion worked. |

I read the [M2 plan](https://github.com/smalllimez-oss/agent-room/blob/d3d135b14d620670a35744011016b4c0c300b64b/M2_PLAN.md), [previous audit](https://github.com/smalllimez-oss/agent-room/blob/7f228021cf8bf905e26b560b9c6531e55ccca04d/M2_REVERIFICATION_2.md) and [third remediation report](https://github.com/smalllimez-oss/agent-room/blob/fba20d1608751c0ca4af086ebcee3adc4462fde4/M2_REMEDIATION_3.md) in full. I used the [adapter contract](https://github.com/smalllimez-oss/agent-room/blob/d3d135b14d620670a35744011016b4c0c300b64b/ARCHITECTURE.md#L142-L186) and [inbox rules](https://github.com/smalllimez-oss/agent-room/blob/d3d135b14d620670a35744011016b4c0c300b64b/ARCHITECTURE.md#L384-L429) to judge the consequences. The audit branch `audit/m2-independent` started at `7f228021cf8bf905e26b560b9c6531e55ccca04d`. Development tip `fba20d1608751c0ca4af086ebcee3adc4462fde4` on `claude/loving-bell-ttkwly` directly follows the tested code and changes only the report and README. Relative to `d4cb0b2`, the code revision changes two adapters, the regression file and the mutation catalogue.

All functional evidence below comes from synthetic JSON lines, the shipped Python fakes, the hub, local SQLite and loopback MCP. Live execution remained disabled. No production edit, merge to main or M3 work is part of this audit.

## AC-6 · A completion seen for the first time after resume

I completed `t1`, confirmed its retirement, closed the hub, reopened the same database and explicitly resumed `thr_demo`. The new adapter had no retired IDs. The fake received a new `turn/start` for `two`. I varied only the subsequent frames. I inspected the adapter and database after the fake verified a ping response. The fake withheld the true completion until it received `turn/interrupt` for `t2`.

In this table **answer** names `t2` in the RPC response, **started** names it in `turn/started`, **item** carries `turnId: "t2"` and text `SECOND`, and **old** is the same `turn/completed(t1)` already processed before restart. Separate writes were spaced 300 ms apart. The combined case used one write for all listed lines.

| Order after the new request | Separate writes | Combined write |
|---|---|---|
| answer, started, item | Running, buffered | Running, buffered |
| answer, started, item, old | Running, buffered | Running, buffered |
| answer, started, item, completion without ID | Running, buffered | Running, buffered |
| **old, answer, started, item** | **Idle**, buffered | **Idle**, buffered |
| **answer, item, old, started** | Running, buffered | **Idle, already published** |

Three runs per runtime produced these same three failing subtests each time. At every checkpoint `t2` was current, unretired, and both input rows were delivered. The fake confirmed interrupts still targeted `t2`. Two matching completion frames left exactly one `SECOND` in chat. Counting final replies alone would miss the early publication. When I sent the item before both the unrelated completion and the delayed answer, both groupings published early.

**Routing consequence.** I posted a peer message after the fourth row's checkpoint. In the control it waited for the real `t2` completion, then the fake accepted its envelope as a new turn. With the replay, the fake matched a new `turn/start` containing the peer envelope **before** the interrupt and returned the stock `-32600` error “a turn is already running”. The real completion then published `SECOND`, but the peer delivery remained queued. Both groupings on both runtimes ended with delivery states `delivered, delivered, queued` instead of three delivered rows. The peer message remained recoverable at a later delivery opportunity.

[The adapter](https://github.com/smalllimez-oss/agent-room/blob/d3d135b14d620670a35744011016b4c0c300b64b/agent_room/adapters/codex.py#L113-L129) treats any nonempty unretired completion as the current one while `turn_id` is unset. [RPC receipt](https://github.com/smalllimez-oss/agent-room/blob/d3d135b14d620670a35744011016b4c0c300b64b/agent_room/adapters/jsonrpc.py#L53-L71) can settle the future before [the sender](https://github.com/smalllimez-oss/agent-room/blob/d3d135b14d620670a35744011016b4c0c300b64b/agent_room/adapters/codex.py#L77-L90) resumes and records the ID. Setting the ID afterwards leaves the hub idle. [The hub routes by state](https://github.com/smalllimez-oss/agent-room/blob/d3d135b14d620670a35744011016b4c0c300b64b/agent_room/hub.py#L1082-L1103), and [another idle event](https://github.com/smalllimez-oss/agent-room/blob/d3d135b14d620670a35744011016b4c0c300b64b/agent_room/hub.py#L905-L920) does not wake the inbox. The pending case also occurred at `502fd61`. The new guard leaves this gap open.

**Why this blocks M2.** Whether a native server actually replays old completions is unverified. A resumed thread and a delayed answer are already in simulated scope. As soon as the answer names a different turn, the adapter has evidence to distinguish the two. The simulation demonstrates a wrong outbound request even with ordinary item ordering. A retest should reconcile an early completion with the eventual turn ID before publishing or changing state. Keep the legitimate fast-completion case working.

**No ID.** At `502fd61` an ID-less completion retired the active turn and published its reply. At `d3d135b` it was ignored both before naming and while a reply was buffered. If it were the only terminal frame, the turn could remain running until intervention. The pinned fake completions name their turns. [Appendix A](https://github.com/smalllimez-oss/agent-room/blob/d3d135b14d620670a35744011016b4c0c300b64b/ARCHITECTURE.md#L1213-L1254) reports method and field checks, without proving every native completion includes an ID. Deferring that native guarantee is reasonable. An unidentifiable frame did not corrupt another turn in these tests.

## AC-4 · Required content is checked, but a malformed status can still cost a delivery

I checked the exact same-session parameters against the vendored `SessionNotification` with `Draft202012Validator`. The schema SHA-256 matched the fixture pin, `20733502ca057586f264ace225f4ce8145fbf2ad7eeef7634cdd09bc86223fd2`. I sent one `tool_call_update` for a previously unseen call, then a JSON-RPC `-32602` refusal of prompt 4. There was no other prompt output, chat reply or tool event. I stopped the agent, restarted the hub, checked its queue, posted `SECOND` while stopped and explicitly resumed it. The fake checked the envelope IDs and bodies.

| Fields beside `sessionUpdate` | Pinned schema | `FIRST` after refusal | Queue after restart | Prompt seen on resume |
|---|---|---|---|---|
| `{"status":"bogus"}` | Invalid | Queued | `FIRST` | `FIRST`, `SECOND` |
| `{"toolCallId":"i"}` | Valid minimal update | Delivered | Empty | `SECOND` |
| `{"toolCallId":"i","status":"bogus"}` | **Invalid** | **Delivered** | **Empty** | **`SECOND` only** |

Both groupings gave these results in two runs per runtime. The same omission occurred on the preceding code revision. [The status field](https://github.com/smalllimez-oss/agent-room/blob/d3d135b14d620670a35744011016b4c0c300b64b/tests/fixtures/acp/schema.json#L378-L411) is optional and marked `x-deserialize-default-on-error`. The [allowed statuses](https://github.com/smalllimez-oss/agent-room/blob/d3d135b14d620670a35744011016b4c0c300b64b/tests/fixtures/acp/schema.json#L518-L543) exclude `bogus`. [The adapter](https://github.com/smalllimez-oss/agent-room/blob/d3d135b14d620670a35744011016b4c0c300b64b/agent_room/adapters/acp.py#L33-L46) accepts a string ID alone, [acknowledges immediately](https://github.com/smalllimez-oss/agent-room/blob/d3d135b14d620670a35744011016b4c0c300b64b/agent_room/adapters/acp.py#L161-L174) and [prefers the acknowledgement](https://github.com/smalllimez-oss/agent-room/blob/d3d135b14d620670a35744011016b4c0c300b64b/agent_room/adapters/acp.py#L111-L119) even when the refusal is already available.

**Decision boundary.** The remediation's narrower required-field check works. A tolerant reader can discard a bad optional status and obtain a valid ID-only shape. I applied the requested refusal rule to the frame the fake actually sent. The only reported change was invalid, no valid update preceded the refusal, and the message demonstrably skipped retry. This is the reason for the AC-4 hold. Preserve the valid minimal case and all valid content kinds. This finding does not prescribe a full schema validator. In a separate test, valid text `OK` with invalid optional `annotations: 7` was accepted and published. That case had usable text and is distinct from the status-only case.

### Delivery controls that passed on each runtime

- **52 refusal and retry checks.** I tested 26 schema-invalid updates in both groupings, including 16 message blocks, three thought blocks, five broken plans and two incomplete tool updates. They covered the original three payloads, missing or mistyped content fields, unknown kinds, malformed embedded resources and invalid plan entries. Each stayed queued without text or tool events. After a hub restart with no automatic launch, each explicit start sent the original `FIRST` envelope with its original ID, recorded delivery, stored exactly one `RETRY` and emptied the queue. Both peer cases refunded the reserved credit on refusal and spent one on retry.
- **16 positive checks.** Text, image, audio, resource link, embedded text and embedded blob each acknowledged as both message and thought chunks. A plan covering all nine priority/status combinations, an empty plan, a tool call and a minimal tool update also acknowledged. The fake waited for `session/cancel`. At the checkpoint the prompt RPC was still unanswered, the agent was running and the row was delivered. Only the message text produced chat.
- **Four unanswered prompts.** With malformed text as the only update and a shortened 0.5 s acknowledgement deadline the launch ended, the PID disappeared, exit was confirmed and the message stayed queued.

## Original probes and shipped tests

I extracted the Python block from `7f22802:M2_REVERIFICATION_2.md` verbatim, SHA-256 `629bd8a4665a500033cef9361cf27d140ce25130fc2c61be930aef690c442ac2`. I ran it before overlaying any tests on the old checkout. Both runtimes reproduced five direct failures on `502fd61` and passed three consecutive runs on `d3d135b`.

- The original ACP probe already uses both write groupings. All three inputs (`{}`, `{"type":"text"}`, `{"type":""}`) now produced `queued`, no reply and retry body `one`. The latter two previously produced `delivered` and an empty retry queue in both groupings.
- The original Codex probe uses successive sends. I also reran its unchanged method with only the fake write schedule controlled. With either 300 ms separation or one write, the stale case failed on old code and passed on new code. On new code both control and stale snapshots were `('t2', False, 'running', [])`. The fake verified the steer and interrupt IDs. Additional checks directly observed the `SECOND` buffer, sent matching completions twice and saw exactly one reply. Completion before a delayed answer and late start notification stayed retired in both groupings. Interrupt was refused for that retired ID.

I compared the identical [regression module](https://github.com/smalllimez-oss/agent-room/blob/d3d135b14d620670a35744011016b4c0c300b64b/tests/m2_remediation.py) on both production trees. Only this test file was overlaid in disposable old checkouts. Its SHA-256 was `c34dcf71a441e17b87e15b26cb55c5ad2d139e4eaa814c273ca761c52f5220e6`. **Sixteen is the module total. Four methods are new.**

| Revision | SQLite 3.53.1 | SQLite 3.46.1 |
|---|---|---|
| [`502fd61`](https://github.com/smalllimez-oss/agent-room/tree/502fd610876235806c1d9c3d8ae4bad6e5eea8bd) | 14/16 passed, 25 failed subtests, exit 1 | Same |
| [`d3d135b`](https://github.com/smalllimez-oss/agent-room/tree/d3d135b14d620670a35744011016b4c0c300b64b) | 16/16 passed, exit 0 | 16/16 on full rerun, exit 0. Timing issue below |

At the old revision five assertions failed in R4 (two before, two after, one unseen while named) and twenty in R5 (ten false deliveries and their ten missing retries). The other two new methods protect behavior already present. All four new methods passed on the corrected tree in both first functional runs.

### Thirteen suites and AC-9

I used separate locked uv environments on Linux x86-64. Fresh interpreters with an empty environment reported the required versions via both `sqlite3.sqlite_version` and `SELECT sqlite_version()`. The comparison functional runs used `-X dev -W error::ResourceWarning`. Each suite ran in its own process. Counts are methods, excluding subtests, reruns, independent probes and mutations.

| Suite or group | CPython 3.12.14 / SQLite 3.53.1 | CPython 3.12.3 / SQLite 3.46.1 |
|---|---|---|
| M1 discovery, audit, remediation, reverification, remediation2, audit round 2, remediation3, remediation4 | 18, 42, 25, 23, 56, 26, 52, 3 run | Same |
| M1 subtotal | 235 passed, 10 superseded errors | Same |
| M2 gate, process, contract, end to end | 11, 11, 20, 1 passed | Same |
| M2 remediation | 16 passed | 16 passed on full rerun |
| **Total** | **304 run, 294 passed, 10 expected errors** | **304 run, 294 passed, 10 expected errors on full rerun** |
| `tests.superseded` | Exit 0 | Exit 0 |
| `tests.audit_mutations` | 10/10 detected, exit 0 | Same |

The two errors in `reverification_m1` and eight in `audit_m1_round2` matched the [ten retired IDs](https://github.com/smalllimez-oss/agent-room/blob/d3d135b14d620670a35744011016b4c0c300b64b/tests/superseded.py#L21-L36) exactly. Those suites exit 1 as expected. No skips or ResourceWarnings in the functional suites. Audit mutation failure/error counts were `13, 1, 2, 6, 1, 1, 2` for M1–M7 and `2, 1, 2` for P1–P3, with one failure in each P control.

**Minor timing issue.** [R3](https://github.com/smalllimez-oss/agent-room/blob/d3d135b14d620670a35744011016b4c0c300b64b/tests/m2_remediation.py#L235-L250) can finish polling when the fake and delivery are done, before [exit confirmation](https://github.com/smalllimez-oss/agent-room/blob/d3d135b14d620670a35744011016b4c0c300b64b/agent_room/hub.py#L825-L864). On the comparison runtime it saw `stopping` instead of `stopped` for the empty ACP stop reason, then for the empty Codex ID on the first repeat. The first comparison run therefore had 293 passes, ten expected errors and one failure. The second repeat of the module passed, as did a fresh run of all thirteen suites. I sampled that checkpoint in ten launches of each case per runtime. One of the 40 was still stopping. All 40 reached stopped with the PID gone, exit confirmed, token and launch removed and the message queued. Waiting for the final state in the uncertain cases would remove the race.

**Other acceptance checks.** AC-1/2/11 retained the path gate, environment allowlist and loopback restriction. The diff adds no process or network path. AC-3/5/7 passed the simulated handshake, mode, approval and storage checks. AC-8 passed the [real MCP transport test](https://github.com/smalllimez-oss/agent-room/blob/d3d135b14d620670a35744011016b4c0c300b64b/tests/m2_e2e.py) with six ordered chat messages, approval and denial, no queued delivery, both children gone and no automatic relaunch. AC-9 matched the specified baseline.

### AC-10 · Affected mutations

I selected all 46 labels in `adapters.acp`, `adapters.codex` and `adapters.jsonrpc` by module. The [catalogue runner](https://github.com/smalllimez-oss/agent-room/blob/d3d135b14d620670a35744011016b4c0c300b64b/tests/remediation_mutations.py#L477-L530) applied each change in memory. I ran all thirteen unmutated controls per runtime, then one full relevant suite per label in a fresh process. The 21 B, S2 and R labels ran against all 16 remediation methods. The other 25 ran against all 20 contract methods. This independently checks detection for every affected case. I did not repeat the developer's entire 46 × 13 matrix or rerun the 24 unaffected M2 labels. Static checks covered 303 distinct labels. Each fragment matched once, 298 Python variants compiled and five SQL variants applied to in-memory databases on both runtimes.

**All 46 affected cases were detected on each runtime.** All 13 controls had zero unexpected failures. No mutant survived, no runner failed and no case reached the 60-second suite deadline. The strongest relevant signal per case agreed across runtimes.

| How the suite detected the change | Count per runtime | Labels |
|---|---:|---|
| Direct assertion | 35 | All remaining affected labels |
| Exception in a test | 6 | `B1b FAa FXb FXc MAa S2b` |
| Poll expired inside a completed test suite | 5 | `AAb SAa SXa VAa VXa` |

I recorded test IDs with a `unittest.TestResult` observer and excluded the unrelated `stopping` race from detection evidence. The five new cases and the moved fragment all produced direct assertions on both runtimes.

| Label | Relevant failing subtests, SQLite 3.53.1 / 3.46.1 | Detection |
|---|---:|---|
| `R2b` | 7 / 6 | Removing retirement let completed IDs return, including both delayed-answer groupings. Extra failures depend on scheduling. |
| `R4a` | 2 / 2 | Both cases with the retired ID before the start answer became idle. |
| `R4b` | 1 / 1 | A foreign ID ended an already named turn. |
| `R5a` | 16 / 16 | Eight malformed chunks acknowledged and all eight retries were missing. |
| `R5b` | 2 / 2 | An unusable plan acknowledged and its retry was missing. |
| `R5c` | 2 / 2 | An incomplete embedded resource acknowledged and its retry was missing. |

## Deferred integration and exit criteria

Native event order and ID guarantees, actual ACP acceptance timing, provider versions and account behavior, recorded fixtures, macOS behavior, tier 3 and security verification remain open. No vendor binary, login or live provider call was used. The generic Codex denial text and launch-lifetime retired-ID growth remain minor issues.

**To clear HOLD**, preserve the correct state and reply when an early completion turns out to belong to another ID. Verify that peer delivery waits for the real completion and then proceeds. Keep a prompt refused after only a malformed status eligible for restart delivery while retaining all valid acknowledgement controls. Rerun both probes below on both SQLite versions alongside the existing checks.

## Reproduction

Use Bash from a clean detached checkout of `d3d135b` with the audit commits fetched. Set `PYTHON312` to the absolute path of each CPython interpreter in turn. Run without `set -e` so the expected nonzero results are visible. Use separate scratch directories and locked environments. The old-code overlays below change only a disposable test file.

```bash
git rev-parse HEAD
git diff --name-status d3d135b fba20d1
scratch=$(mktemp -d "$PWD/../m2-r3.XXXXXXXX")
mkdir "$scratch/home" "$scratch/tmp"
UV_PROJECT_ENVIRONMENT="$scratch/venv" uv sync --locked --python "$PYTHON312"
export HOME="$scratch/home" TMPDIR="$scratch/tmp"
py="$scratch/venv/bin/python"
env -i "$py" -c 'import sys,sqlite3; print(sys.version,sqlite3.sqlite_version)'
flags=()
if [[ $("$py" -c 'import sqlite3; print(sqlite3.sqlite_version)') == 3.46.1 ]]; then
  flags=(-X dev -W error::ResourceWarning)
fi
git worktree add --detach "$scratch/old" 502fd61
git show 7f22802:M2_REVERIFICATION_2.md |
  sed -n '/^import asyncio, json, unittest$/,/^unittest.main(verbosity=2)$/p' > "$scratch/r2.py"
sha256sum "$scratch/r2.py" tests/m2_remediation.py
(cd "$scratch/old" && "$py" "${flags[@]}" - < "$scratch/r2.py")
for n in 1 2 3; do "$py" "${flags[@]}" - < "$scratch/r2.py"; done
cp tests/m2_remediation.py "$scratch/old/tests/"
(cd "$scratch/old" && "$py" "${flags[@]}" -m unittest -v tests.m2_remediation)
"$py" "${flags[@]}" -m unittest discover -s tests -t . -v
for s in audit_m1 remediation_m1 reverification_m1 remediation2_m1 audit_m1_round2 \
         remediation3_m1 remediation4_m1 m2_gate m2_process m2_contract m2_e2e m2_remediation
do
  "$py" "${flags[@]}" -m unittest -v "tests.$s"
  echo "$s exit $?"
done
"$py" "${flags[@]}" -m tests.superseded
"$py" "${flags[@]}" -m tests.audit_mutations
```

For the separate write-schedule check, this wrapper keeps the round-2 method and fake step count unchanged. The same harness also works from the old checkout before the test overlay.

```bash
for group in apart together; do
  GROUP="$group" R2="$scratch/r2.py" "$py" "${flags[@]}" - Stale <<'PY'
import os
from pathlib import Path
from tests import m2_remediation as m
from tests.m2_util import M2Case,write_scenario
original=M2Case.script
def group_script(self,i,*parts,**kw):
    steps=original(self,i,*parts,**kw)
    if self.hub.agent(i)["name"]=="stale":
        j=next(n for n,x in enumerate(steps) if x.get("send",{}).get("method")=="item/completed")
        item,old,ping=[x["send"] for x in steps[j:j+3]]
        assert old["params"]["turn"]["id"]=="t1" and ping["method"]=="audit/ping"
        if os.environ["GROUP"]=="apart":
            steps[j:j+3]=[m.lines(item),{"sleep":0.3},m.lines(old,ping)]
        else:
            steps[j:j+3]=[m.lines(item,old),{"sleep":0},m.lines(ping)]
        write_scenario(self.home(i),steps)
    return steps
M2Case.script=group_script
path=Path(os.environ["R2"])
exec(compile(path.read_bytes(),str(path),"exec"))
PY
done
```

These are the equivalent single-suite mutation commands without the result observer. Expect zero unexpected failures in the controls and a positive numerator in every selected mutant result. The complete 46 × 13 command is also in the [remediation report](https://github.com/smalllimez-oss/agent-room/blob/fba20d1608751c0ca4af086ebcee3adc4462fde4/M2_REMEDIATION_3.md#verification-commands).

```bash
"$py" - <<'PY'
from tests.remediation_mutations import CASES, SUITES, run_case
import subprocess, sys, tempfile, os
_, clean = run_case("-")
print(clean)
assert len(clean) == 13 and all(v.startswith("0/") for v in clean.values())
labels = [l for l,mod,*_ in CASES if mod in ("adapters.acp","adapters.codex","adapters.jsonrpc")]
assert len(set(labels)) == len(labels) == 46
for label in labels:
    suite = "m2_remediation" if label.startswith(("B","S2","R")) else "m2_contract"
    print(label, suite, flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        result = subprocess.run([sys.executable,"-m","tests.remediation_mutations","--suite",label,suite],
                                env={**os.environ,"TMPDIR":tmp},capture_output=True,text=True,
                                timeout=60,check=True)
    line = [s for s in result.stdout.splitlines() if s.startswith("RESULT ")][-1]
    print(line, flush=True)
    assert int(line.split()[-1].split("/")[0]) > 0
PY
```

### Independent probe A · Codex on the resumed thread

Run from the tested checkout. Expect three failed subtests on this revision, `pendingapart`, `pendingtogether` and `answeredtogether`. The fake validates the interrupt before releasing two matching completion frames.

```bash
"$py" "${flags[@]}" - <<'PY'
import asyncio, unittest
from tests import m2_remediation as m
from tests.m2_util import M2Case
from tests.util import until

class Replay(M2Case):
    rows, settled, finish, restart = (m.Remediation.rows, m.Remediation.settled,
                                     m.Remediation.finish, m.Remediation.restart)

    async def test_resume(self):
        answer, started = m.named("t2", 3)
        old = m.completed("t1")
        missing = m.completed("t1")
        del missing["params"]["turn"]["id"]
        item = {"method":"item/completed","params":{"threadId":"thr_demo","turnId":"t2",
                "item":{"type":"agentMessage","id":"msg2","text":"SECOND"}}}
        interrupt = {"recv":{"jsonrpc":"2.0","id":"*","method":"turn/interrupt",
                     "params":{"threadId":"thr_demo","turnId":"t2"}}}
        cases = {"control":[answer,started,item], "named":[answer,started,item,old],
                 "missing":[answer,started,item,missing], "pending":[old,answer,started,item],
                 "answered":[answer,item,old,started]}
        for case, frames in cases.items():
            for group, writes in m.grouped(*frames):
                name = case + group
                with self.subTest(name=name):
                    i = await self.launch(name, "codex", m.prompt,
                                          m.lines(*m.named("t1",3),old), m.ping, m.pong)
                    await self.hub.post(self.room,None,name,"one")
                    self.assertEqual(await self.finish(i), (["delivered"],[]))
                    self.assertIn("t1",self.made[name].finished)
                    await self.restart()
                    self.assertFalse(self.hub.launches)
                    tail = [interrupt, {"send":{"id":"$id","result":{}}},
                            m.lines(m.completed("t2"),m.completed("t2")), m.ping, m.pong]
                    self.script(i,m.prompt,*writes,m.ping,m.pong,*tail)
                    await self.hub.start_agent(i)
                    a = self.made[name]
                    self.assertEqual((a.thread_id,a.finished),("thr_demo",set()))
                    await self.hub.post(self.room,None,name,"two")
                    await until(lambda: self.failures(i) or
                                self.report(i)["done"] == self.steps(i)-len(tail)
                                and self.hub.launches[i].delivery.done())
                    self.assertEqual(self.failures(i),[])
                    snap = (a.turn_id,a.reply,"t2" in a.finished,self.state(i),self.rows(i))
                    print(name,snap,flush=True)
                    await asyncio.wait_for(a.interrupt(),3)
                    self.assertEqual(await self.finish(i),(["delivered"]*2,["SECOND"]))
                    self.assertEqual((a.turn_id,a.reply),(None,None))
                    await self.hub.stop_agent(i)
                    self.assertEqual(snap,("t2","SECOND",False,"running",(["delivered"]*2,[])))

unittest.main(verbosity=2)
PY
```

### Independent probe B · ACP refusal and actual retry

Run from the same checkout. Expect two failed subtests, `badapart` and `badtogether`. The fake first confirms what was actually sent after restart. The final assertion compares the original delivery and retry queue with the required outcome.

```bash
"$py" "${flags[@]}" - <<'PY'
import unittest, json
from pathlib import Path
from jsonschema import Draft202012Validator
from tests import m2_remediation as m
from tests.m2_util import M2Case

class Status(M2Case):
    rows, settled, finish, restart = (m.Remediation.rows, m.Remediation.settled,
                                     m.Remediation.finish, m.Remediation.restart)
    async def test_refusal(self):
        defs = json.loads(Path("tests/fixtures/acp/schema.json").read_text())["$defs"]
        valid = Draft202012Validator({"$defs":defs,"$ref":"#/$defs/SessionNotification"}).is_valid
        no = {"jsonrpc":"2.0","id":4,"error":{"code":-32602,"message":"invalid prompt"}}
        for case, fields in (("absent",{"status":"bogus"}),("minimal",{"toolCallId":"i"}),
                            ("bad",{"toolCallId":"i","status":"bogus"})):
            frame = m.update(sessionUpdate="tool_call_update",**fields)
            self.assertEqual(valid(frame["params"]),case=="minimal")
            for g,steps in m.grouped(frame,no):
                name = case + g
                with self.subTest(name=name):
                    i = await self.launch(name,"antigravity",m.prompt,*steps,m.ping,m.pong)
                    first = await self.hub.post(self.room,None,name,"FIRST")
                    seen = await self.finish(i)
                    self.assertEqual(self.q("SELECT type FROM events WHERE agent_id=? AND type IN ('tool','text')",i),[])
                    await self.hub.stop_agent(i)
                    await self.restart()
                    queue = [r["body"] for r in self.hub._queued(i)]
                    second = await self.hub.post(self.room,None,name,"SECOND")
                    def env(mid, body):
                        return f'<room-message id="m_{mid}" [^>]*>\n{body}\n</room-message>'
                    offered = (env(first,"FIRST")+"\n\n" if queue else "") + env(second,"SECOND")
                    self.script(i,m.prompt,m.chunk("RETRY"),m.end,m.ping,m.pong,text={"$re":offered})
                    await self.hub.start_agent(i)
                    self.assertEqual(await self.finish(i),(["delivered"]*2,["RETRY"]))
                    await self.hub.stop_agent(i)
                    print(name,seen,queue,"wire",queue+["SECOND"],flush=True)
                    if case!="minimal":
                        self.assertEqual((seen,queue),((["queued"],[]),["FIRST"]))
                    else:
                        self.assertEqual((seen,queue),((["delivered"],[]),[]))

unittest.main(verbosity=2)
PY
```
