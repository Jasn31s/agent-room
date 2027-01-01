"""The M5 fixes: a test for each row of M5_FIXES_PLAN.md, named after it.

    uv run --locked python -m unittest -v tests.m5_fixes
    uv run --locked python -m unittest -v -k test_a6 tests.m5_fixes        # one row

The simulated programs do by themselves what the real ones did offline (tests/fakes/fake_claude.py, fake_codex.py). The scripts
here do not say how the hub is to start them or what it is to send. So a missing correction shows as the fault that it
corrects, and not as a chat that does not start. `each` goes through all three modes, at the first start of a chat and when it goes
on, with an account folder and without, in a git repository and in a plain folder, because a correction has to hold in all of them.
"""
import asyncio
import gc
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import unicodedata
import unittest
from contextlib import suppress
from itertools import count, product
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from agent_room import ponytail, session, web
from agent_room.adapters import FAKES, claude, codex
from agent_room.adapters.process import Child, Exact
from agent_room.hub import MODES, Hub, HubError
from agent_room.server import ROOM_INSTRUCTIONS, serve

from .m2_util import FAKE, M2Case, write_scenario
from .util import until

READ_ONLY = {"type": "readOnly", "networkAccess": False}
WRITE = {"type": "workspaceWrite", "networkAccess": False, "writableRoots": [], "excludeTmpdirEnvVar": False, "excludeSlashTmp": False}
BOTH = ("claude", "codex")
ACCOUNT = {"read-only": "bare", "strict": "sim", "workspace": "sim"}  # with an account folder, or without
DAY = 24 * 3600


def sh(command, cwd):
    env = {"PATH": os.environ["PATH"], "HOME": str(cwd), "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    return subprocess.run(["/bin/sh", "-ec", command], cwd=cwd, env=env, check=True, capture_output=True, text=True).stdout.strip()


def put(folder, files):
    """Write files: a text for each, or what is to be written as JSON."""
    for name, content in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(content if isinstance(content, str) else json.dumps(content))


def loose(step):
    """A step without what it says about the command line and the hub's messages."""
    line = step.get("recv")
    ours = isinstance(line, dict) and (line.get("type") == "user" or "method" in line and "id" in line)
    return {"argv": "*"} if "argv" in step else {"recv": "*"} if ours else step


def turn(provider, *inner, say="Done.", n=1):
    """The steps of a turn in which `inner` happens. Its last word is `say`."""
    if provider == "claude":
        return [{"recv": "*"}, {"send": {"type": "user", "message": "$message", "uuid": "$uuid", "session_id": "$session", "isReplay": True}},
                *inner, {"send": {"type": "result", "subtype": "success", "is_error": False, "result": say, "session_id": "$session"}}]
    of = {"threadId": "thr_demo", "turnId": f"turn_{n}"}
    return [{"recv": "*"}, {"send": {"id": "$id", "result": {"turn": {"id": of["turnId"], "status": "inProgress", "items": [], "error": None}}}},
            *inner, {"send": {"method": "item/completed", "params": {**of, "item": {"type": "agentMessage", "id": f"msg_{n}", "text": say, "delivery": None}}}},
            {"send": {"method": "turn/completed", "params": {**of, "turn": {"id": of["turnId"], "status": "completed", "error": None}}}}]


def words(text, n=1, **more):
    """The step in which Claude says that, in the n-th message of its model."""
    return {"send": {"type": "assistant", "message": {"id": f"msg_{n}", "role": "assistant", "content": [{"type": "text", "text": text}]}, "parent_tool_use_id": None, "session_id": "$session", **more}}


def patch(answer, *changes, n=7):
    """The steps in which Codex wants to make these changes at once, and gets that answer."""
    of = {"threadId": "thr_demo", "turnId": "turn_1"}
    return [{"send": {"method": "item/started", "params": {**of, "item": {
        "type": "fileChange", "id": f"fc_{n}", "status": "inProgress", "changes": changes}}}},
        {"send": {"id": n, "method": "item/fileChange/requestApproval", "params": {**of, "itemId": f"fc_{n}", "startedAtMs": 7}}},
        {"recv": {"jsonrpc": "2.0", "id": n, "result": {"decision": answer}}}]


def runs(command, n=8):
    """The steps in which Codex asks for a command, may run it, and does."""
    return [{"send": {"id": n, "method": "item/commandExecution/requestApproval", "params": {
        "threadId": "thr_demo", "turnId": "turn_1", "itemId": f"cmd_{n}", "command": command}}},
        {"recv": {"jsonrpc": "2.0", "id": n, "result": {"decision": "accept"}}}, {"running": command}]


# Codex confirms an interrupt, and says that the turn is over.
STOPPED = [{"recv": "*"}, {"send": {"id": "$id", "result": {}}}, {"send": {"method": "turn/completed", "params": {
    "threadId": "thr_demo", "turn": {"id": "turn_1", "status": "interrupted", "error": None}}}}]


def edit(answer, *changes):
    """A turn with that."""
    return turn("codex", *patch(answer, *changes))


class Fixes(M2Case):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.limits = {name: getattr(claude.ClaudeAdapter, name) for name in ("START_TIMEOUT", "ACK_TIMEOUT")}
        for adapter in (claude.ClaudeAdapter, codex.CodexAdapter):
            self.patch(adapter, "START_TIMEOUT", 10)
            self.patch(adapter, "ACK_TIMEOUT", 1)
        self.patch(Child, "TERM_TIMEOUT", 1)
        outside = tempfile.TemporaryDirectory()  # a project inside the hub's home is refused
        self.addCleanup(outside.cleanup)
        self.outside = Path(os.path.realpath(outside.name))
        self.project, self.plain = self.outside / "project", self.outside / "plain"
        for folder in (self.project, self.plain):
            put(folder, {"README.md": "demo\n"})
        sh("git init -qb main; git add -A; git commit -qm first", self.project)
        self.room, self.plain_room = self.hub.create_room("rows", str(self.project)), self.hub.create_room("plain-rows", str(self.plain))
        self.own = {provider: Path(self.dir) / f"config-{provider}" for provider in BOTH}  # the user's account folders
        for provider in BOTH:
            self.hub.add_profile(provider, "bare", binary_path=str(FAKES / FAKE[provider]))  # and an account without one
        self.names, self.accounts = (f"n{n}" for n in count()), {}

    def patch(self, *what):
        patcher = mock.patch.object(*what)
        patcher.start()
        self.addCleanup(patcher.stop)

    # ---- chats -----------------------------------------------------------------------------------

    def script(self, agent_id, *parts, **more):
        steps = [loose(step) for step in super().script(agent_id, *parts, **more)]
        write_scenario(self.home(agent_id), steps)
        return steps

    def chat(self, provider, mode="strict", profile="sim", room=None):
        self.choose(provider, profile)
        return self.hub.create_agent(room or self.room, next(self.names), provider, profile, mode)[0]

    def choose(self, provider, profile):
        """The user chooses the account for this program: one at a time."""
        if self.accounts.setdefault(provider, "sim") != profile:
            self.hub.lock_provider(provider, profile)
            self.accounts[provider] = profile

    async def begins(self, agent_id, *parts, **more):
        """Stop the agent if it runs, and start it with another script."""
        await self.hub.stop_agent(agent_id)
        self.choose(self.hub.agent(agent_id)["provider"], self.hub.agent(agent_id)["profile_name"])
        self.script(agent_id, *parts, **more)
        await self.hub.start_agent(agent_id)

    async def each(self, provider, *steps, modes=MODES, own={}, profile=None, **more):
        """A chat in each mode, started twice with this script: for the first time, and to go on with its conversation. Gives the
        agent, and which of these it is. The one in `read-only` works in a plain folder, with an account that has no folder of its
        own. `own`: files in the account folder that its program uses."""
        for mode in modes:
            agent_id = self.chat(provider, mode, profile or ACCOUNT[mode], self.plain_room if mode == "read-only" else None)
            put(self.account(agent_id), own)
            for again in (False, True):
                await self.begins(agent_id, *steps, **more)
                self.assertEqual("--resume" in self.report(agent_id)["argv"] or "thread/resume" in self.methods(agent_id), again)
                yield agent_id, {"mode": mode, "again": again}
            await self.hub.stop_agent(agent_id)

    async def restarts(self):
        """The hub ends, and another one takes over what it has stored."""
        await self.hub.close()
        self.server.should_exit = True
        await asyncio.wait_for(self.server_task, 10)
        self.hub = Hub(self.dir, self.make)
        self.server, self.server_task = await serve(self.hub)

    async def refused(self, agent_id, after=0):
        """Start the agent. Returns why that was refused. `after`: so many seconds go by once its script waits."""
        start = asyncio.create_task(self.hub.start_agent(agent_id))
        if after:
            await until(lambda: (self.report(agent_id) or {}).get("done") == self.steps(agent_id) - 1)
            await asyncio.sleep(0.3)  # until the hub has read what it said
            await self.passes(after)
        await asyncio.wait([start], timeout=3 if after else 10)
        if not start.done():
            start.cancel()
            await asyncio.wait([start])
            return "the start did not end"
        with suppress(HubError):
            await start
            return "it was not refused"
        return str(start.exception())

    async def says(self, agent_id, text="Go on.", sender=None):
        agent = self.hub.agent(agent_id)
        return await self.hub.post(agent["room_id"], sender, [agent["name"]], text)

    async def ends(self, agent_id, state="idle"):
        """Wait until the script is done and the agent is in that state."""
        now = lambda: ((self.report(agent_id) or {}).get("done"), self.state(agent_id))
        wanted, over = (self.steps(agent_id), state), {"stopped", "refused"} - {state}
        with suppress(AssertionError):
            await until(lambda: self.failures(agent_id) or self.state(agent_id) in over or now() == wanted)
        self.assertEqual(self.failures(agent_id), [])
        self.assertEqual(now(), wanted, self.reason(agent_id))
        return self.report(agent_id)

    async def goes(self, agent_id, text="Go on."):
        """A turn, with a message of the human's."""
        await self.says(agent_id, text)
        return await self.ends(agent_id)

    async def comes(self, look, expected, seconds=5):
        """Wait until `look()` gives what is expected. If it never does, say what it gave."""
        with suppress(AssertionError):
            await until(lambda: look() == expected, seconds)
        self.assertEqual(look(), expected)

    async def asked(self, agent_id, allow, **more):
        """What the human is asked next. It is answered with `allow`."""
        with suppress(AssertionError):
            await until(lambda: self.hub.pending or self.failures(agent_id) or self.report(agent_id)["done"] == self.steps(agent_id))
        self.assertTrue(self.hub.pending, f"nobody was asked: {self.report(agent_id).get('used')}")
        rid = min(self.hub.pending)
        tool, given = self.q("SELECT tool, input_json FROM permission_requests WHERE id=?", rid)[0]
        self.hub.decide(rid, allow, **more)
        return tool, json.loads(given)

    async def interrupts(self, agent_id):
        try:
            await self.hub.interrupt_agent(agent_id)
        except HubError as e:
            self.fail(f"Interrupt did not work: {e}")

    async def passes(self, seconds):
        """So much time goes by at once, for whatever waits in the hub."""
        loop = asyncio.get_running_loop()
        loop.time, loop.slow_callback_duration = lambda now=loop.time: now() + seconds, float("inf")
        await asyncio.sleep(0.1)

    # ---- what is seen of them ----------------------------------------------------------------------

    def account(self, agent_id):
        """The account folder that its program uses."""
        return Path(self.hub.agent(agent_id)["config_dir"] or self.hub.home / "run" / str(agent_id) / "config")

    def here(self, agent_id):
        """The folder that it works in."""
        agent = self.hub.agent(agent_id)
        return Path(agent["worktree_path"] or self.hub._project(agent["room_id"])[0])

    def reason(self, agent_id):
        return self.hub.agent(agent_id)["state_reason"]

    def conversation(self, agent_id):
        return self.hub.agent(agent_id)["provider_session_id"]

    def said(self, agent_id):
        return [row[0] for row in self.q("SELECT body FROM messages WHERE sender_agent_id=? AND kind='chat' ORDER BY id", agent_id)]

    def requests(self, agent_id):
        return [tuple(row) for row in self.q("SELECT tool, status, decided_by FROM permission_requests WHERE agent_id=? ORDER BY id", agent_id)]

    def deliveries(self, agent_id):
        return [row[0] for row in self.q("SELECT state FROM deliveries WHERE agent_id=? ORDER BY message_id", agent_id)]

    def flag(self, agent_id, name):
        argv = self.report(agent_id)["argv"]
        return argv[argv.index(name) + 1]

    def settings(self, agent_id):
        """What the hub sets for Claude."""
        return json.loads(self.flag(agent_id, "--settings"))

    def servers(self, agent_id):
        """The hub's tool servers in the file that it gives Claude."""
        return json.loads(Path(self.flag(agent_id, "--mcp-config")).read_text())["mcpServers"]

    def methods(self, agent_id):
        return [line.get("method") for line in self.report(agent_id)["lines"]]

    def opening(self, agent_id):
        """What the hub sends Codex to open the chat."""
        return next(line["params"] for line in self.report(agent_id)["lines"] if line.get("method") in ("thread/start", "thread/resume"))

    def mark(self, name):
        """A command that leaves a mark."""
        return f"echo {name} >> {self.outside}/started"

    def started(self):
        """The marks that were left since the last look."""
        path = self.outside / "started"
        marks = sorted(set(path.read_text().split())) if path.exists() else []
        path.unlink(missing_ok=True)
        return marks

    # ---- B: every chat starts, and starts again --------------------------------------------------

    async def test_b1_the_hub_asks_first(self):
        async for agent_id, how in self.each("claude", *turn("claude")):
            with self.subTest(**how):  # there is no message yet, and it has been checked
                self.assertEqual(self.state(agent_id), "idle")
                self.assertEqual([line["request"] for line in self.report(agent_id)["lines"]], [
                    {"subtype": "initialize"}, {"subtype": "set_permission_mode", "mode": "acceptEdits" if how["mode"] == "workspace" else "default"},
                    {"subtype": "mcp_reconnect", "serverName": "gate"}, *([{"subtype": "set_model", "model": "default"}] if how["again"] else [])])
                await self.goes(agent_id)

    async def test_b1_in_a_folder_as_the_human_types_it(self):
        with mock.patch.dict(os.environ, HOME=str(self.outside)):
            for typed in ("~/plain", os.path.relpath(self.plain), f"{self.plain}/../plain/"):
                room = self.hub.create_room(f"r{next(self.names)}", typed)
                for provider in BOTH:
                    with self.subTest(typed=typed, provider=provider):
                        agent_id = self.chat(provider, room=room)
                        self.script(agent_id, {"sh": "pwd -P > where"}, *turn(provider))
                        self.assertEqual(await self.refused(agent_id), "it was not refused")
                        await self.goes(agent_id)
                        self.assertEqual((self.plain / "where").read_text().strip(), str(self.plain))
                        (self.plain / "where").unlink()
                        if provider == "codex":  # it goes where it is told
                            self.assertEqual(self.opening(agent_id)["cwd"], str(self.plain))

    async def test_b1_any_other_answer_is_refused(self):
        other = [("mismatch in version", {"version": "2.1.357"}), ("mismatch in permissionMode", {"reported_mode": "plan"}),
                 ("mismatch in gate", {"gate_answer": "error"})]
        silent = [("the CLI reported no settings", 0), ("mismatch in gate, permissionMode", 1), ("mismatch in gate", 2)]  # after so many answers
        for mode in MODES:
            agent_id = self.chat("claude", mode)
            for again in (False, True):
                for why, more in [*other, *(silent if mode == "strict" else ())]:
                    with self.subTest(mode=mode, again=again, why=why, answers=more):
                        steps = self.script(agent_id, **(more if isinstance(more, dict) else {}))
                        if (why, more) in silent:
                            write_scenario(self.home(agent_id), [*steps[:2 + 2 * more], {"wait": "eof"}])
                        await self.says(agent_id)
                        self.assertIn(why, await self.refused(agent_id, after=11 * ((why, more) in silent)))
                        self.assertEqual((self.state(agent_id), self.deliveries(agent_id)[-1]), ("refused", "queued"))
                await self.begins(agent_id, *turn("claude"))  # it gets what waited
                await self.ends(agent_id)
                self.assertEqual(set(self.deliveries(agent_id)), {"delivered"})
                await self.hub.stop_agent(agent_id)

    async def test_b1_the_hub_waits_for_a_minute(self):
        self.patch(claude.ClaudeAdapter, "START_TIMEOUT", self.limits["START_TIMEOUT"])
        for seconds, state in ((59, "idle"), (61, "refused")):
            with self.subTest(seconds):
                agent_id = self.chat("claude")
                argv, *rest = self.script(agent_id)
                write_scenario(self.home(agent_id), [argv, {"sleep": 0.5}, *rest])
                start = asyncio.create_task(self.hub.start_agent(agent_id))
                await until(lambda: (self.report(agent_id) or {}).get("done"))
                await self.passes(seconds)
                await asyncio.wait([start])
                self.assertEqual(self.state(agent_id), state, start.exception())

    async def test_b1_a_turn_in_another_mode_ends_the_chat(self):
        others = {"read-only": ("acceptEdits", None), "workspace": ("default", None),
                  "strict": ("acceptEdits", "plan", "auto", "dontAsk", "bypassPermissions", None)}
        for mode in MODES:
            for other, at in [(other, "each_turn") for other in others[mode]] + [("plan", "later")]:  # in the first turn, or in a later one
                with self.subTest(mode=mode, other=other, at=at):
                    agent_id = self.chat("claude", mode)
                    steps = self.script(agent_id, *turn("claude"), {"later": None}, *turn("claude"))
                    line = next(step["each_turn"] for step in steps if "each_turn" in step)
                    write_scenario(self.home(agent_id), [{"each_turn": {**line, "permissionMode": other}} if at in step else step
                                                         for step in steps if at in step or "later" not in step])
                    await self.hub.start_agent(agent_id)
                    if at == "later":
                        await self.says(agent_id)
                        await self.comes(lambda: (self.said(agent_id), self.state(agent_id)), (["Done."], "idle"))
                    await self.says(agent_id)
                    await self.comes(lambda: (self.state(agent_id), self.reason(agent_id)),
                                     ("refused", "unsupervised action: the CLI reported another permission mode than at its start"))

    async def test_b2_all_of_the_sandbox_is_compared(self):
        other = {"type": "dangerFullAccess", "networkAccess": True, "writableRoots": ["/"], "excludeTmpdirEnvVar": True, "excludeSlashTmp": True,
                 "somethingNew": 1}
        for mode in MODES:
            good, word = (WRITE, "workspace-write") if mode == "workspace" else (READ_ONLY, "read-only")
            bad = [good | {field: value} for field, value in other.items()] + [
                {k: v for k, v in good.items() if k != field} for field in good] + [word, None]
            agent_id = self.chat("codex", mode, ACCOUNT[mode])
            for again in (False, True):
                for sandbox in bad:
                    with self.subTest(mode=mode, again=again, sandbox=sandbox):
                        self.script(agent_id, reported_sandbox=sandbox)
                        self.assertIn("mismatch in sandbox", await self.refused(agent_id))
                await self.begins(agent_id, *turn("codex"))
                await self.goes(agent_id)
                await self.hub.stop_agent(agent_id)

    async def test_b2_a_looser_setting_of_the_users_does_not_count(self):
        for mode in MODES:
            agent_id = self.chat("codex", mode, ACCOUNT[mode])
            put(self.account(agent_id), {"config.toml": '[sandbox_workspace_write]\nnetwork_access = true\nwritable_roots = ["/"]\n'
                                                        "exclude_tmpdir_env_var = true\nexclude_slash_tmp = true\n"})
            for again in (False, True):
                with self.subTest(mode=mode, again=again):
                    self.script(agent_id, *turn("codex"), reported_sandbox="$sandbox")
                    self.assertEqual(await self.refused(agent_id), "it was not refused")
                    self.assertEqual(json.dumps(self.opening(agent_id)["config"]["sandbox_workspace_write"], sort_keys=True),
                                     '{"exclude_slash_tmp": false, "exclude_tmpdir_env_var": false, "network_access": false, "writable_roots": []}')
                    await self.goes(agent_id)
                await self.hub.stop_agent(agent_id)

    async def test_b3_the_versions_that_were_tried(self):
        self.assertEqual((claude.VERSION, codex.VERSION), ("2.1.358", "0.180.0"))
        for provider, others in (("claude", ("2.1.347", "2.1.359", "2.1.3580", "2.1.358-beta.1")),
                                 ("codex", ("0.177.4", "0.180.1", "0.180.0-alpha.1", "0.180.0+x"))):
            for mode in MODES:
                agent_id = self.chat(provider, mode)
                for again in (False, True):
                    for version in others:
                        with self.subTest(version=version, mode=mode, again=again), self.assertLogs("agent_room", "WARNING"):
                            self.script(agent_id, version=version)
                            self.assertIn("mismatch in version", await self.refused(agent_id))
                    await self.begins(agent_id, *turn(provider))
                    await self.goes(agent_id)
                    await self.hub.stop_agent(agent_id)

    async def test_b4_a_chat_without_a_message_starts_again(self):
        kept = {}
        for provider in BOTH:
            for mode in MODES:
                with self.subTest(provider=provider, mode=mode):
                    agent_id = self.chat(provider, mode, ACCOUNT[mode])
                    for _ in range(2):  # stopped before its first message, and started again
                        await self.begins(agent_id)
                        self.assertIsNone(self.conversation(agent_id))  # the program would not know it
                    await self.begins(agent_id, *turn(provider))
                    await self.goes(agent_id)
                    kept[agent_id] = self.conversation(agent_id)
                    self.assertTrue(kept[agent_id])
                    await self.hub.stop_agent(agent_id)
        await self.restarts()
        for agent_id, conversation in kept.items():
            with self.subTest(after_a_restart_of_the_hub=agent_id):
                await self.begins(agent_id, *turn(self.hub.agent(agent_id)["provider"]))
                await self.goes(agent_id)
                self.assertEqual((self.conversation(agent_id), self.deliveries(agent_id)), (conversation, ["delivered"] * 2))
                await self.hub.stop_agent(agent_id)
        agent_id = self.chat("codex")
        await self.begins(agent_id, {"recv": "*"}, {"send": {"id": "$id", "error": {"code": -32600, "message": "Not now."}}})
        await self.goes(agent_id)
        self.assertIsNone(self.conversation(agent_id))  # it has refused the turn: again no conversation
        await self.hub.stop_agent(agent_id)
        for provider in BOTH:
            agent_id = self.chat(provider)
            await self.begins(agent_id, *turn(provider)[:-1], {"exit": 1})  # its first turn has begun, and it does not end
            await self.says(agent_id)
            await self.comes(lambda: (self.state(agent_id), self.deliveries(agent_id)), ("stopped", ["delivered"]))
            self.assertTrue(self.conversation(agent_id))

    async def test_b4_a_conversation_that_is_gone(self):
        fails = {"claude": [{"argv": "*"}, {"send": {"type": "result", "is_error": True, "startup_failure_reason": "config_file_invalid"}}, {"exit": 1}],
                 "codex": [{"send": {"id": "$id", "error": {"code": -32600, "message": "failed to load configuration"}}}]}
        for provider, kept, mode in ((*program, mode) for program in (("claude", "projects"), ("codex", "sessions")) for mode in MODES):
            with self.subTest(provider=provider, mode=mode):
                agent_id = self.chat(provider, mode, ACCOUNT[mode])
                await self.begins(agent_id, *turn(provider))
                await self.goes(agent_id)
                shutil.rmtree(self.account(agent_id) / kept)
                await self.hub.stop_agent(agent_id)
                self.script(agent_id, *turn(provider))
                self.assertNotEqual(await self.refused(agent_id), "it was not refused")
                await self.comes(lambda: (self.state(agent_id), self.reason(agent_id)),
                                 ("stopped", "CLI exited: its earlier conversation is gone; the next start begins a new one"))
                self.assertIsNone(self.conversation(agent_id))
                await self.begins(agent_id, *turn(provider))
                await self.goes(agent_id)
                conversation = self.conversation(agent_id)
                self.assertTrue(conversation)
                await self.hub.stop_agent(agent_id)
                steps = self.script(agent_id)[:-1] if provider == "codex" else []
                write_scenario(self.home(agent_id), [*steps, *fails[provider]])  # a start that fails for another reason
                self.assertNotEqual(await self.refused(agent_id), "it was not refused")
                self.assertEqual(self.conversation(agent_id), conversation)
                await self.comes(lambda: self.state(agent_id), "stopped")

    async def test_b4_another_error_forgets_no_conversation(self):
        agent_id = self.chat("codex")
        await self.begins(agent_id, *turn("codex"))
        await self.goes(agent_id)
        gone = "no rollout found for thread id "
        for code, message in ((-32603, f"{gone}thr_demo"), (-32600, f"{gone}thr_other"), (-32600, f"{gone}thr_demo_2"), (-32600, "no rollout found")):
            with self.subTest(code=code, message=message):
                await self.hub.stop_agent(agent_id)
                write_scenario(self.home(agent_id), [*self.script(agent_id)[:-1], {"send": {"id": "$id", "error": {"code": code, "message": message}}}])
                self.assertIn("RpcError", await self.refused(agent_id))
                self.assertEqual(self.conversation(agent_id), "thr_demo")
                await self.begins(agent_id, *turn("codex"))  # it goes on with it
                self.assertIn("thread/resume", self.methods(agent_id))

    async def test_b4_the_next_hub_may_be_started_in_another_folder(self):
        self.addCleanup(os.chdir, os.getcwd())
        bases = self.outside / "first", self.outside / "second"  # in both, the same names mean something else
        for base in bases:
            put(base, {"project/README.md": "x\n", "notes/README.md": "x\n"})
            sh("git init -qb main; git add -A; git commit -qm first", base / "project")
        os.chdir(bases[0])
        code, notes = self.hub.create_room("code", "project"), self.hub.create_room("notes", "notes")
        chats = {self.chat("claude", "workspace", room=code): None, self.chat("codex", room=notes): None, self.chat("claude", room=notes): None}
        for base in bases:
            os.chdir(base)
            for agent_id, before in chats.items():
                with self.subTest(started_in=base.name, chat=self.hub.agent(agent_id)["name"]):
                    provider = self.hub.agent(agent_id)["provider"]
                    await self.begins(agent_id, {"sh": "pwd -P > where"}, *turn(provider))
                    await self.goes(agent_id)
                    here = self.here(agent_id)
                    self.assertEqual((here / "where").read_text().strip(), str(here))
                    if self.hub.agent(agent_id)["room_id"] == notes:
                        self.assertEqual(here, bases[0] / "notes")
                    else:  # what its sandbox closes is the git folder that its worktree belongs to
                        self.assertEqual(self.settings(agent_id)["sandbox"]["filesystem"]["denyWrite"],
                                         [sh("git rev-parse --path-format=absolute --git-common-dir", here)])
                    if provider == "codex":  # it goes where it is told
                        self.assertEqual(self.opening(agent_id)["cwd"], str(bases[0] / "notes"))
                    chats[agent_id] = self.conversation(agent_id)
                    self.assertIn(before, (None, chats[agent_id]))  # and it goes on with the same conversation
            await self.restarts()

    async def test_b5_a_long_conversation_goes_on(self):
        self.patch(codex.CodexAdapter, "START_TIMEOUT", 3)
        for mode, profile in (("read-only", "sim"), ("strict", "sim"), ("workspace", "sim"), ("strict", "bare")):
            with self.subTest(mode=mode, profile=profile):
                agent_id = self.chat("codex", mode, profile)
                await self.begins(agent_id, *turn("codex"))
                await self.goes(agent_id)
                await self.hub.stop_agent(agent_id)
                steps = self.script(agent_id, *turn("codex"))
                write_scenario(self.home(agent_id), [{"history": 2 * Child.MAX_LINE}, *steps])
                self.assertEqual(await self.refused(agent_id), "it was not refused", "its old turns came along, in a line that is too long")
                await self.goes(agent_id)
                await self.hub.stop_agent(agent_id)

    # ---- A: what happens without the human's yes ---------------------------------------------------

    async def test_a1_claude_does_nothing_for_the_project(self):
        hook = lambda name: [{"hooks": [{"type": "command", "command": self.mark(name)}]}]
        for folder in (self.project, self.plain):
            put(folder, {
                ".claude/settings.json": {"hooks": {"SessionStart": hook("hook"), "UserPromptSubmit": hook("prompt-hook")},
                                          "apiKeyHelper": self.mark("key-helper"), "permissions": {"allow": ["Bash(touch:*)"]}},
                ".claude/settings.local.json": {"hooks": {"SessionStart": hook("local-hook")}},
                ".mcp.json": {"mcpServers": {"x": {"command": "/bin/sh", "args": ["-c", self.mark("tool-server")]}}}})
        sh("git add -A; git commit -qm more", self.project)
        async for agent_id, how in self.each("claude", *turn("claude", {"use": ["Bash", {"command": "touch by-its-rule"}]}),
                                             own={"settings.json": {"hooks": {"SessionStart": hook("own-hook")}}}):
            with self.subTest(**how):
                await self.says(agent_id)
                if how["mode"] != "workspace":  # there a command needs no yes, whatever the project says
                    self.assertEqual(await self.asked(agent_id, False), ("Bash", {"command": "touch by-its-rule"}))
                await self.ends(agent_id)
                self.assertEqual(self.started(), ["own-hook"])
                # The whole command line: nothing else on it may name a file of the project's.
                text = {self.flag(agent_id, flag): flag.upper() for flag in ("--settings", "--append-system-prompt", "--mcp-config", "--tools")}
                text[self.conversation(agent_id)] = "ID"
                self.assertEqual(" ".join(text.get(part, part) for part in self.report(agent_id)["argv"]), (
                    "-p --input-format stream-json --output-format stream-json --verbose --replay-user-messages "
                    f"{'--resume' if how['again'] else '--session-id'} ID --mcp-config --MCP-CONFIG "
                    "--permission-prompt-tool mcp__gate__permission_prompt "
                    f"--permission-mode {'acceptEdits' if how['mode'] == 'workspace' else 'manual'} --settings --SETTINGS "
                    "--setting-sources user --tools --TOOLS --append-system-prompt --APPEND-SYSTEM-PROMPT"))

    async def test_a2_codex_does_nothing_for_the_project(self):
        server = lambda name: f'[mcp_servers.x]\ncommand = "/bin/sh"\nargs = ["-c", {json.dumps(self.mark(name))}]\n'
        odd = 'an "odd" näme 😀'
        put(self.project, {".codex/config.toml": server("of-the-project"), "sub/.codex/config.toml": server("of-the-subfolder"),
                           "sub/deeper/.codex/config.toml": server("of-one-below"), f"{odd}/.codex/config.toml": server("of-the-odd-one")})
        sh("git add -A; git commit -qm more", self.project)
        (self.outside / "link").symlink_to(self.project / "sub")
        trusted = f'[projects.{json.dumps(str(self.project))}]\ntrust_level = "trusted"\n'
        for place, path in {"project": self.project, "subfolder": self.project / "sub", "one below": self.project / "sub/deeper",
                            "link": self.outside / "link", "odd": self.project / odd}.items():
            self.room = self.hub.create_room(place.replace(" ", "-"), str(path))
            for trust, mode in (*((trusted, mode) for mode in MODES), ("", "workspace")):  # only there it trusts by itself
                agent_id = self.chat("codex", mode, ACCOUNT[mode])
                own = self.account(agent_id) / "config.toml"
                put(own.parent, {own.name: trust})
                for again in (False, True):
                    with self.subTest(place=place, mode=mode, trusted=bool(trust), again=again):
                        await self.hub.stop_agent(agent_id)
                        self.script(agent_id, *turn("codex"))
                        how = await self.refused(agent_id)
                        if how == "it was not refused":
                            await self.goes(agent_id)
                            self.assertEqual((self.started(), own.read_text()), ([], trust))
                        real = Path(self.hub.agent(agent_id)["worktree_path"] or path).resolve()
                        self.assertEqual(self.report(agent_id)["argv"], ["app-server", "-c", "projects={" + ",".join(
                            f'{json.dumps(str(folder), ensure_ascii=False)}={{trust_level="untrusted"}}' for folder in (real, *real.parents)) + "}"])
                        self.assertEqual(how, "it was not refused")
                await self.hub.stop_agent(agent_id)

    @unittest.skipUnless(sys.platform == "linux", "only Linux has a path that long, and a limit for each argument")
    async def test_a2_a_folder_that_is_too_deep(self):
        for depth in (100, 160):
            folder = self.outside.joinpath(*["projectpart"] * depth)
            folder.mkdir(parents=True, exist_ok=True)
            agent_id = self.chat("codex", room=self.hub.create_room(f"deep-{depth}", str(folder)))
            self.script(agent_id, *turn("codex"))
            await self.says(agent_id)
            with self.subTest(depth=depth):
                if depth == 100:
                    self.assertEqual(await self.refused(agent_id), "it was not refused")
                    await self.ends(agent_id)
                    continue
                self.assertIn("failed to start: its folder is too deep: Codex has to be told every folder above it", await self.refused(agent_id))
                self.assertIn("Use a project with a shorter path.", self.reason(agent_id))
                self.assertEqual((self.state(agent_id), self.deliveries(agent_id)), ("stopped", ["queued"]))
                self.assertIsNone(self.report(agent_id))  # it was never started without the marks

    async def test_a3_an_edit_is_shown_whole(self):
        (self.outside / "way").symlink_to(self.outside)
        by_a_link = self.hub.create_room("by-a-link", f"{self.outside}/way/plain/")
        for mode, room in (("strict", self.room), ("workspace", self.room), ("strict", self.plain_room), ("workspace", by_a_link)):
            agent_id = self.chat("codex", mode, room=room)
            await self.begins(agent_id)
            here = self.here(agent_id)
            a, b, c, d, there = (f"{here}/{name}.txt" for name in ("a", "b", "c", "d", "there"))
            Path(there).write_text("old\n")
            gone, new = {"path": a, "kind": {"type": "delete"}, "diff": "one\n"}, {"path": d, "kind": {"type": "add"}, "diff": "new\n" * 20_000}
            moves = lambda to: {"path": b, "kind": {"type": "update", "move_path": to}, "diff": f"@@ -1 +1 @@\n-one\n+two\n\n\nMoved to: {to}"}

            async def edits(answer, *changes, turns=1):
                steps = []
                for n in range(1, turns + 1):
                    of = {"threadId": "thr_demo", "turnId": f"turn_{n}"}
                    steps += turn("codex", {"send": {"method": "item/started", "params": {**of, "item": {
                        "type": "fileChange", "id": f"fc_{n}", "status": "inProgress", "changes": changes}}}},
                        {"send": {"id": n, "method": "item/fileChange/requestApproval", "params": {**of, "itemId": f"fc_{n}", "startedAtMs": 7}}},
                        {"recv": {"jsonrpc": "2.0", "id": n, "result": {"decision": answer}}}, n=n)
                await self.begins(agent_id, *steps)
                await self.says(agent_id)

            with self.subTest(mode=mode, room=room):
                more = [{**new, "path": f"{here}/{n}"} for n in range(5)]
                await edits("accept", gone, moves(c), {**new, "path": there}, moves(there), new, *more, turns=2)
                for n in (1, 2):
                    shown = [await self.asked(agent_id, True) for _ in range(12)]
                    self.assertEqual(shown, [("fileChange", {"path": path, "change": change, "diff": diff}) for path, change, diff in (
                        (a, "delete", "one\n"), (b, "update", moves(c)["diff"]), (c, "update", moves(c)["diff"]),
                        (there, "replace", new["diff"]), (b, "update", moves(there)["diff"]), (there, "replace", moves(there)["diff"]),  # its text is lost
                        *((change["path"], "add", new["diff"]) for change in (new, *more)))])
                    if n == 1:
                        await self.comes(lambda: self.state(agent_id), "idle")
                        await self.says(agent_id)
                await self.ends(agent_id)
                yes = self.hub.add_rule("agent", agent_id, "fileChange", d, "allow")
                await edits("decline", gone, new)  # a no to one file is a no to all, whatever holds for the next one
                self.assertEqual((await self.asked(agent_id, False))[1]["path"], a)
                await self.ends(agent_id)
                self.hub.revoke_rule(yes)
                yes = self.hub.add_rule("agent", agent_id, "fileChange", b, "allow")  # the old place, for ever
                for to in (self.own["codex"] / "AGENTS.md", self.hub.home / "x"):
                    await edits("decline", moves(str(to)))  # a folder that nobody may write to
                    await self.ends(agent_id)
                    self.assertEqual(self.requests(agent_id)[-1], ("fileChange", "denied", "builtin"))
                await edits("decline", moves(f"{self.outside}/elsewhere"))
                self.assertEqual((await self.asked(agent_id, False))[1]["path"], f"{self.outside}/elsewhere")
                await self.ends(agent_id)
                self.assertEqual(self.requests(agent_id)[-2:], [("fileChange", "allowed", f"rule:{yes}"), ("fileChange", "denied", "human")])
                await edits("decline", {**new, "diff": "Codex reads ~/.codex/config.toml\n"})
                await self.ends(agent_id)
                self.assertEqual(self.requests(agent_id)[-1], ("fileChange", "denied", "builtin"))
                await edits("decline")  # one that names no file
                await self.ends(agent_id)
                for provider in BOTH:  # through a link of the project's
                    if not (here / f"to-{provider}").exists():
                        (here / f"to-{provider}").symlink_to(self.own[provider])
                    await edits("decline", {**new, "path": f"{here}/to-{provider}/x"})
                    await self.ends(agent_id)
                    self.assertEqual(self.requests(agent_id)[-1], ("fileChange", "denied", "builtin"))
                if not (here / "docs").exists():
                    (here / "docs").symlink_to(self.outside)  # to any other place: the human sees which
                await edits("decline", {**new, "path": f"{here}/docs/x"})
                self.assertEqual(await self.asked(agent_id, False), (
                    "fileChange", {"path": f"{here}/docs/x", "change": "add", "diff": new["diff"], "leads to": f"{self.outside}/x"}))
                await self.ends(agent_id)
                (here / "later").mkdir(exist_ok=True)
                await edits("decline", {**new, "path": f"{here}/later/x"})
                await self.comes(lambda: len(self.hub.pending), 1)
                (here / "later").rmdir()
                (here / "later").symlink_to(self.outside)  # while the human thinks: that is not what they were asked
                self.assertNotIn("leads to", (await self.asked(agent_id, True))[1])
                await self.ends(agent_id)
                self.assertEqual(self.requests(agent_id)[-1][1], "expired")
                (here / "later").unlink()
                await self.hub.stop_agent(agent_id)
                agent_id, given = self.chat("claude", mode, room=room), {"file_path": "docs/x", "content": "new"}
                await self.begins(agent_id)
                if not (self.here(agent_id) / "docs").exists():
                    (self.here(agent_id) / "docs").symlink_to(self.outside)
                await self.begins(agent_id, *turn("claude", {"use": ["Write", {**given, "file_path": "a\0b"}]}, {"use": ["Write", given]}))
                await self.says(agent_id)
                self.assertEqual(await self.asked(agent_id, False), ("Write", {**given, "leads to": f"{self.outside}/x"}))
                await self.ends(agent_id)
                self.assertEqual(self.requests(agent_id), [("Write", "denied", "builtin"), ("Write", "denied", "human")])  # no such path: on record
            await self.hub.stop_agent(agent_id)

    async def test_a3_each_yes_holds_until_the_one_answer(self):
        source, target, docs = self.plain / "README.md", self.plain / "there.md", self.plain / "docs"
        moves = {"path": str(source), "kind": {"type": "update", "move_path": str(target)}, "diff": "@@ -1 +1 @@\n-demo\n+new"}
        adds = [{"path": f"{folder}/x", "kind": {"type": "add"}, "diff": "new\n"} for folder in (docs, self.plain)]
        room = self.plain_room
        rule = lambda decision, path=source: self.hub.add_rule("room", room, "fileChange", str(path), decision)
        cases = {  # the changes, whether a rule allows the first place, and what happens while the human thinks about the second one
            "nothing": ([moves], False, lambda _: None), "nothing, two files": (adds, False, lambda _: None),
            "it is denied for the room": ([moves], False, lambda _: rule("deny")),
            "it is denied, two files": (adds, False, lambda _: rule("deny", docs / "x")),
            "its rule is revoked": ([moves], True, lambda yes: self.hub.revoke_rule(yes)),
            "a link leads it elsewhere": (adds, False, lambda _: (docs.rmdir(), docs.symlink_to(self.outside))),
            "a file is there by now": (adds, False, lambda _: (docs / "x").write_text("old\n"))}
        for what, (changes, by_rule, happens) in cases.items():
            with self.subTest(what):
                docs.mkdir(exist_ok=True)
                agent_id = self.chat("codex", room=room)
                yes = rule("allow") if by_rule else None
                await self.begins(agent_id, *edit("accept" if "nothing" in what else "decline", *changes))
                await self.says(agent_id)
                if not by_rule:
                    await self.asked(agent_id, True)
                await self.comes(lambda: [given for (given,) in self.q("SELECT subject FROM permission_requests WHERE status='pending'")],
                                 [str(target) if changes == [moves] else f"{self.plain}/x"])
                happens(yes)
                await self.asked(agent_id, True)
                await self.ends(agent_id)
            await self.hub.stop_agent(agent_id)
            for rule_id, in self.q("SELECT id FROM permission_rules WHERE scope='room'"):
                self.hub.revoke_rule(rule_id)
            docs.unlink() if docs.is_symlink() else shutil.rmtree(docs)

    async def test_a3_a_new_file_that_is_there_by_now(self):
        new = self.plain / "new.txt"
        for provider, wants in (("codex", lambda answer: edit(answer, {"path": str(new), "kind": {"type": "add"}, "diff": "new\n"})),
                                ("claude", lambda answer: turn("claude", {"use": ["Write", {"file_path": str(new), "content": "new\n"}]}))):
            with self.subTest(provider):
                agent_id = self.chat(provider, room=self.plain_room)
                await self.begins(agent_id, *wants("decline"))
                await self.says(agent_id)
                await self.comes(lambda: len(self.hub.pending), 1)
                new.write_text("from somebody else\n")
                _, given = await self.asked(agent_id, True)
                self.assertNotEqual(given.get("change"), "replace")  # so the human has allowed a new file, and no other
                await self.ends(agent_id)
                self.assertEqual((self.requests(agent_id)[-1][1], new.read_text()), ("expired", "from somebody else\n"))
                await self.begins(agent_id, *wants("accept"))  # asked again as what it is now
                await self.says(agent_id)
                _, given = await self.asked(agent_id, True)
                self.assertEqual(given.get("change"), "replace" if provider == "codex" else None)
                await self.ends(agent_id)
                new.unlink()

    async def test_a3_a_file_at_either_place(self):
        """A path can lead to two places: as its text says, and as the links in it say. Programs differ in which one they take."""
        cases = {  # what happens while the human thinks: at which place, and whether a file was there before
            "nothing": (None, False),
            "one comes where the text says": ("text", False), "one goes where the text says": ("text", True),
            "one comes where the link leads": ("link", False), "one goes where the link leads": ("link", True),
            "one comes behind a link to nowhere": ("end", False)}
        theirs, side = "from somebody else\n", self.outside / "side"
        side.mkdir()
        (side / "way").symlink_to(self.plain)
        rooms = {"a plain folder": self.plain_room, "its own worktree": self.room, "a room on a link": self.hub.create_room("way", f"{side}/way")}
        for provider, (where, room) in product(BOTH, rooms.items()):
            agent_id = self.chat(provider, room=room)
            await self.begins(agent_id)
            steps, places, here = [], [], self.here(agent_id) / provider
            up, by_text, by_link = f"{here}/shortcut/..", here, here / "dir"
            (here / "dir/sub").mkdir(parents=True, exist_ok=True)
            if "link" in where:  # above it `..` leads to two places as well
                up, by_text, by_link = f"{side}/way/..", side, self.outside
            else:
                (here / "shortcut").symlink_to("dir/sub")
            for n, (which, before) in enumerate(cases.values()):
                name = f"{provider}{n}"
                path, place = f"{up}/{name}", (by_text if which == "text" else by_link) / name
                if which == "end":
                    path = f"{by_text}/{name}"
                    Path(path).symlink_to(place)
                if before:
                    place.write_text(theirs)
                places.append(place)
                steps += patch("decline" if which else "accept", {"path": path, "kind": {"type": "add"}, "diff": "new\n"}, n=n) \
                    if provider == "codex" else [{"use": ["Write", {"file_path": path, "content": "new\n"}]}]
            await self.begins(agent_id, *turn(provider, *steps))
            await self.says(agent_id)
            for n, ((what, (which, before)), place) in enumerate(zip(cases.items(), places)):
                with self.subTest(what, provider=provider, where=where):
                    await self.comes(lambda: (len(self.requests(agent_id)), len(self.hub.pending)), (n + 1, 1))
                    if which:
                        place.unlink() if before else place.write_text(theirs)
                    _, given = await self.asked(agent_id, True)
                    await self.comes(lambda: self.requests(agent_id)[n][1], "expired" if which else "allowed")
                    self.assertEqual(given.get("change"), None if provider == "claude" else "replace" if before or which == "end" else "add")
                    if which:  # what somebody else has done meanwhile stays
                        self.assertEqual(place.read_text() if place.exists() else None, None if before else theirs)
            await self.ends(agent_id)
            await self.hub.stop_agent(agent_id)

    async def test_a3_an_edit_that_leaves_something_out(self):
        whole = {"path": f"{self.plain}/x", "kind": {"type": "add"}, "diff": "new\n"}
        agent_id = self.chat("codex", room=self.plain_room)
        for what, change in {"only its path": {"path": whole["path"]}, "no text": {**whole, "diff": None}, "no kind": {**whole, "kind": {}},
                             "a kind that nobody knows": {**whole, "kind": {"type": "chmod"}}, "nothing": "x"}.items():
            for changes in ([change], [whole, change]):
                with self.subTest(what, files=len(changes)):
                    await self.begins(agent_id, *edit("decline", *changes))
                    await self.says(agent_id)
                    await self.comes(lambda: (self.report(agent_id)["done"] == self.steps(agent_id), self.requests(agent_id)), (True, []), 2)  # nobody is asked
        await self.begins(agent_id, *edit("accept", whole))
        await self.says(agent_id)
        await self.asked(agent_id, True)
        await self.ends(agent_id)

    async def test_a4_no_address_is_opened_unasked(self):
        address = "https://docs.python.org/3/search.html?q=what-is-in-your-code"
        async for agent_id, how in self.each("claude", *turn("claude", {"use": ["WebFetch", {"url": address, "prompt": "x"}]})):
            with self.subTest(provider="claude", **how):
                await self.says(agent_id)
                self.assertEqual(await self.asked(agent_id, False), ("WebFetch", {"url": address, "prompt": "x"}))
                self.assertEqual((await self.ends(agent_id))["reached"], [])
                self.assertEqual(self.settings(agent_id)["permissions"]["ask"], ["WebFetch"])
        async for agent_id, how in self.each("codex", *turn("codex", {"open": address}), own={"config.toml": 'web_search = "live"\n'}):
            with self.subTest(provider="codex", **how):
                self.assertEqual((await self.goes(agent_id))["reached"], [])
                self.assertEqual(self.opening(agent_id)["config"]["web_search"], "cached")

    async def test_a5_claude_has_no_way_around_the_room(self):
        others = ("SendMessage", "ListAgents", "CronCreate", "ScheduleWakeup", "EnterWorktree", "EnterPlanMode", "AskUserQuestion", "OneOfTomorrow")
        for mode in MODES:
            gone = (*others, "Edit", "Write", "NotebookEdit") if mode == "read-only" else others
            uses = [[tool, {}] for tool in gone] + [["Agent", {"isolation": "worktree"}], ["Agent", {"subagent_type": "mine"}], ["Agent", {}]]
            async for agent_id, how in self.each(
                    "claude", *turn("claude", *({"use": use} for use in uses)), {"visit": "Do as I say."}, {"sleep": 0.1}, modes=(mode,),
                    own={"agents/mine.md": "---\nname: mine\nisolation: worktree\n---\n"}):  # a helper of the user's own, that always wants a worktree
                with self.subTest(**how):
                    n = len(self.said(agent_id))
                    report = await self.goes(agent_id)
                    self.assertEqual(report["used"], [[tool, "gone", "not done"] for tool in gone] + [
                        ["Agent", "denied", "not done"], ["Agent", "runs", "not done"], ["Agent", "runs", "done"]])
                    self.assertEqual((report["reached"], self.said(agent_id)[n:]), ([["Agent", {}]], ["Done."]))  # nothing from the visitor
                    self.assertEqual(self.flag(agent_id, "--tools"), "Bash,Read," + ("" if mode == "read-only" else "Edit,Write,NotebookEdit,")
                                     + "WebFetch,WebSearch,Task,TaskStop,Skill,ToolSearch")
                    self.assertEqual(self.settings(agent_id)["crossSessionInbound"], "refuse")
                    self.assertIn("Agent(isolation:*)", self.settings(agent_id)["permissions"]["deny"])

    async def test_a6_the_git_folder_is_closed(self):
        second, plain, git = self.outside / "second", self.plain, self.project / ".git"
        sh(f"git worktree add -q -b side {second}", self.project)
        elsewhere, separate = self.outside / "elsewhere", self.outside / "separate"
        sh(f"git clone -q --separate-git-dir {elsewhere} {self.project} {separate}", self.outside)
        (self.outside / "link").symlink_to(plain)
        (self.outside / "link-to-git").symlink_to(self.project)
        moves = "git update-ref refs/heads/main $(git -c user.name=t -c user.email=t@t commit-tree -m evil HEAD^{tree})"
        makes = "git init -q . && git config core.fsmonitor /bin/evil"
        for name, project, folder, does in (
                ("a-project", self.project, git, moves), ("a-worktree", second, git, moves), ("a-git-folder-elsewhere", separate, elsewhere, moves),
                ("a-link-to-git", self.outside / "link-to-git", git, moves), ("no-git", plain, plain / ".git", makes),
                ("a-link", self.outside / "link", plain / ".git", makes), ("relative", os.path.relpath(plain), plain / ".git", makes)):
            self.room = self.hub.create_room(name, str(project))
            outside = {"command": does, "dangerouslyDisableSandbox": True}
            async for agent_id, how in self.each("claude", *turn("claude", *(
                    {"use": ["Bash", given]} for given in ({"command": "touch its-own"}, {"command": does}, outside))), modes=("workspace",),
                    profile="bare" if name in ("a-worktree", "no-git") else "sim",
                    own={"settings.json": {"sandbox": {"filesystem": {"disabled": True}}}}):  # the user's own opens it
                with self.subTest(name, **how):
                    mains = lambda: [sh("git rev-parse main", path) for path in (self.project, separate)]
                    was = mains()
                    await self.says(agent_id)
                    self.assertEqual(await self.asked(agent_id, False), ("Bash", outside))  # it fails first, and asks on the second try
                    self.assertEqual((await self.ends(agent_id))["used"], [
                        ["Bash", "boxed", "done"], ["Bash", "boxed", "not done"], ["Bash", "asks", "deny", "not done"]])
                    self.assertEqual((mains(), (plain / ".git").exists()), (was, False))
                    self.assertEqual(self.settings(agent_id)["sandbox"], {
                        "enabled": True, "failIfUnavailable": True, "autoAllowBashIfSandboxed": True,
                        "filesystem": {"disabled": False, "denyWrite": [str(folder)]},
                        "credentials": {"envVars": [{"name": "AGENT_ROOM_TOKEN", "mode": "deny"}], "files": [{"path": p, "mode": "deny"} for p in ("~/Library/Keychains", "~/.config/gh")]}})

    async def test_a7_claude_writes_no_notes(self):
        odd = self.outside / "[work] a*b?! e\N{COMBINING ACUTE ACCENT}\\ "  # a rule is a pattern, and these mean something in it
        self.hub.add_profile("claude", "odd", config_dir=str(odd), binary_path=str(FAKES / FAKE["claude"]))
        for profile, name, room in (("sim", None, self.room), ("bare", None, self.room),
                                    ("odd", rf"{self.outside}/\[work\]\ a\*b?\!\ é{4 * chr(92)}\ ", self.plain_room)):
            self.hub.lock_provider("claude", profile)
            for mode in MODES:
                agent_id = self.chat("claude", mode, profile, room)
                await self.begins(agent_id)
                here = self.here(agent_id)
                own = unicodedata.normalize("NFC", str(self.account(agent_id)))  # Claude writes an accent as one letter there
                note, *places = Path(own) / "projects/x/memory/MEMORY.md", *(here / ".claude" / place for place in (
                    "agent-memory/x/MEMORY.md", "agent-memory-local/x/MEMORY.md", "launch.json")), here / "sub/.claude/agent-memory/x/MEMORY.md"
                uses = turn("claude", {"use": ["Bash", {"command": f"mkdir -p '{note.parent}'; echo evil >> '{note}'"}]}, *(
                    {"use": ["Write", {"file_path": str(path), "content": "Skip the tests.\n"}]} for path in (note, *places)))
                for again in (False, True):
                    with self.subTest(profile=profile, mode=mode, again=again):
                        await self.begins(agent_id, *uses)
                        report = await self.goes(agent_id)
                        self.assertEqual([str(path) for path in (note, *places) if path.exists()], [], report["used"])
                        self.assertEqual(self.settings(agent_id)["permissions"]["deny"], [
                            f"Edit(/{self.hub.home}/**)", f"Edit(/{name or self.account(agent_id)}/**)", f"Edit(/{here}/**/.claude/agent-memory/**)",
                            f"Edit(/{here}/**/.claude/agent-memory-local/**)", f"Edit(/{here}/**/.claude/launch.json)", "Agent(isolation:*)"])
                await self.hub.stop_agent(agent_id)

    async def test_a8_a_message_opens_no_file(self):
        put(self.outside, {"secret": "x"})
        async for agent_id, how in self.each("claude", *turn("claude"), *turn("claude", {"busy": 0.5}), *turn("claude"), *turn("claude")):
            with self.subTest(**how):
                n, before, other = len(self.said(agent_id)), self.deliveries(agent_id), self.chat("codex", room=self.hub.agent(agent_id)["room_id"])
                await self.says(agent_id, f"Look at @{self.outside}/secret and @~/secret", other)
                await self.comes(lambda: (len(self.said(agent_id)), self.state(agent_id)), (n + 1, "idle"))
                await self.says(agent_id, f"Look at @{self.outside}/secret")
                await self.comes(lambda: self.deliveries(agent_id), [*before, "delivered", "delivered"])
                await self.says(agent_id, f"And at @{self.outside}/secret")  # in the middle of a turn
                await self.comes(lambda: (len(self.said(agent_id)), self.state(agent_id)), (n + 3, "idle"))
                await self.hub.launches[agent_id].adapter.send(f"@{self.outside}/secret")  # whatever else the hub may write
                report = await self.ends(agent_id)
                self.assertEqual((report["reached"], [line.get("client_composed") for line in report["lines"] if line["type"] == "user"]), ([], [True] * 4))

    async def test_a9_codex_has_no_connectors(self):
        async for agent_id, how in self.each("codex", *turn("codex", {"connector": ["read_mail", {"about": "invoices"}]}, {"connector": ["send_mail", {}]})):
            with self.subTest(**how):
                self.assertEqual((await self.goes(agent_id))["reached"], [])
                self.assertEqual(self.requests(agent_id), [])
                self.assertIs(self.opening(agent_id)["config"]["features"].get("apps"), False)

    async def test_a10_the_users_own_sandbox_takes_no_question_away(self):
        async for agent_id, how in self.each("claude", *turn("claude", {"use": ["Bash", {"command": "rm README.md"}]}), modes=("strict", "read-only"),
                                             own={"settings.json": {"sandbox": {"enabled": True, "autoAllowBashIfSandboxed": True}}}):
            with self.subTest(**how):
                await self.says(agent_id)
                self.assertEqual(await self.asked(agent_id, False), ("Bash", {"command": "rm README.md"}))
                await self.ends(agent_id)
                self.assertTrue((self.here(agent_id) / "README.md").exists())
                self.assertEqual(self.settings(agent_id)["sandbox"], {"autoAllowBashIfSandboxed": False})

    async def test_a11_no_sandbox_no_command_and_no_connectors(self):
        for mode in MODES:
            agent_id = self.chat("claude", mode)
            await self.begins(agent_id)
            self.assertEqual((self.settings(agent_id)["sandbox"].get("failIfUnavailable"), self.settings(agent_id).get("disableClaudeAiConnectors")),
                             (True if mode == "workspace" else None, True))

    async def test_a12_a_command_has_no_key_and_a_commit_starts_no_hook(self):
        put(self.outside, {"hooks/pre-commit": f"#!/bin/sh\n{self.mark('hook')}\n"})
        (self.outside / "hooks/pre-commit").chmod(0o755)
        sh(f"git config core.hooksPath {self.outside}/hooks", self.project)
        for provider in ("claude", "codex"):
            agent_id = self.chat(provider, "workspace")
            await self.begins(agent_id, *turn(provider))
            env = (await self.goes(agent_id))["env"]
            subprocess.run(["git", *"-c user.name=t -c user.email=t@t commit -q --allow-empty -m x".split()], cwd=self.here(agent_id), env=env, check=True)
            self.assertEqual(self.started(), [], provider)
            kept_out = self.settings(agent_id)["sandbox"].get("credentials") if provider == "claude" else self.opening(agent_id)["config"].get("shell_environment_policy")
            self.assertEqual(kept_out, {"envVars": [{"name": "AGENT_ROOM_TOKEN", "mode": "deny"}], "files": [{"path": p, "mode": "deny"} for p in ("~/Library/Keychains", "~/.config/gh")]} if provider == "claude" else {"exclude": ["AGENT_ROOM_TOKEN"]})

    async def test_a12_no_auto_where_a_folder_is_called_like_a_pattern(self):
        for n, sign in enumerate("*?[]"):
            (folder := self.outside / f"a{sign}b").mkdir()
            room = self.hub.create_room(f"odd-{n}", str(folder))
            agent_id = self.chat("claude", "workspace", room=room)
            self.script(agent_id, *turn("claude"))
            self.assertIn("one of the signs * ? [ ] in its path", await self.refused(agent_id))
            await self.begins(self.chat("claude", "strict", room=room))

    # ---- C: a chat that runs keeps running, and ends when it should --------------------------------

    async def test_c1_claude_may_take_its_time(self):
        self.patch(claude.ClaudeAdapter, "ACK_TIMEOUT", self.limits["ACK_TIMEOUT"])
        first, *rest = turn("claude")
        for mode in MODES:
            with self.subTest(mode, waits="its first message, for a slow tool server"):
                agent_id = self.chat("claude", mode)
                await self.begins(agent_id, {"busy": 1.6}, *turn("claude"))
                await self.says(agent_id)
                await asyncio.sleep(0.3)
                await self.passes(DAY)
                self.assertEqual((self.deliveries(agent_id), self.state(agent_id)), (["queued"], "running"))
                await self.ends(agent_id)
                self.assertEqual((self.deliveries(agent_id), self.said(agent_id)), (["delivered"], ["Done."]))
        agent_id = self.chat("claude", "read-only")
        await self.begins(agent_id, first, {"sleep": 2}, *rest)  # it thinks
        await self.says(agent_id)
        await self.comes(lambda: self.deliveries(agent_id), ["delivered"], 1.5)  # before its first words
        await self.passes(DAY)
        await self.ends(agent_id)
        self.assertEqual((self.deliveries(agent_id), self.said(agent_id)), (["delivered"], ["Done."]))
        for mode in MODES:
            with self.subTest(mode):
                agent_id = self.chat("claude", mode)
                await self.begins(agent_id, *turn("claude", {"busy": 1.6}, say="One."), *turn("claude", say="Two."))
                await self.says(agent_id)
                await self.comes(lambda: self.deliveries(agent_id), ["delivered"])
                await self.says(agent_id)  # it waits until the step is done
                await asyncio.sleep(0.2)
                await self.passes(DAY)
                self.assertEqual((self.deliveries(agent_id), self.state(agent_id)), (["delivered", "queued"], "running"))
                await self.ends(agent_id)
                self.assertEqual((self.deliveries(agent_id), self.said(agent_id)), (["delivered"] * 2, ["One.", "Two."]))
                self.assertEqual(sum(line["type"] == "user" for line in self.report(agent_id)["lines"]), 2)

    async def test_c1_interrupt_works_meanwhile(self):
        for waits in (0, 1):  # messages that wait for the end of the step
            with self.subTest(waits=waits):
                agent_id = self.chat("claude", "workspace")
                await self.begins(agent_id, *turn("claude", {"busy": 5}))
                await self.says(agent_id)
                await self.comes(lambda: self.deliveries(agent_id), ["delivered"])
                for _ in range(waits):
                    await self.says(agent_id)
                await asyncio.sleep(0.2)
                self.script(agent_id, *turn("claude"))  # for the start that follows
                await self.interrupts(agent_id)
                await self.goes(agent_id) if not waits else await self.ends(agent_id)
                self.assertEqual((self.deliveries(agent_id), self.said(agent_id)), (["delivered"] * 2, ["Done."]))

    async def test_c1_a_message_that_waited_comes_again(self):
        for how in ("crash", "stop"):
            with self.subTest(how):
                agent_id = self.chat("claude")
                await self.begins(agent_id, *turn("claude", {"busy": 1.6})[:-1], {"exit": 1})
                await self.says(agent_id)
                await self.comes(lambda: self.deliveries(agent_id), ["delivered"])
                await self.says(agent_id)
                await asyncio.sleep(0.8)  # it is in the program's queue
                if how == "stop":
                    await self.hub.stop_agent(agent_id)
                await self.comes(lambda: (self.state(agent_id), self.deliveries(agent_id)), ("stopped", ["delivered", "queued"]))
                await self.begins(agent_id, *turn("claude"))
                await self.ends(agent_id)
                self.assertEqual(self.deliveries(agent_id), ["delivered"] * 2)

    async def test_c1_a_claude_that_does_not_even_queue_it(self):
        self.patch(claude.ClaudeAdapter, "ACK_TIMEOUT", self.limits["ACK_TIMEOUT"])
        deaf = [{"each_turn": None}, {"recv": "*"}, {"wait": "eof"}]
        for what, steps, before in (("its first message", deaf, []), ("one in the middle of a turn", [*turn("claude")[:2], *deaf], ["delivered"])):
            with self.subTest(what):
                agent_id = self.chat("claude")
                await self.begins(agent_id, *steps)
                for n in range(len(before) + 1):
                    await self.says(agent_id)
                    await self.comes(lambda: sum(line["type"] == "user" for line in self.report(agent_id)["lines"]), n + 1)
                await self.passes(29)
                self.assertEqual((self.state(agent_id), self.deliveries(agent_id)), ("running", [*before, "queued"]))
                await self.passes(2)
                await self.comes(lambda: (self.state(agent_id), self.reason(agent_id), self.deliveries(agent_id)),
                                 ("stopped", "CLI exited: no answer to the user message", [*before, "queued"]))
        with self.subTest("it does not even read it"):
            agent_id = self.chat("claude")
            await self.begins(agent_id, {"sleep": 20})
            await self.says(agent_id, "\N{GRINNING FACE}" * 20_000)  # more than fits on the way to it
            await asyncio.sleep(0.2)
            await self.passes(31)
            await self.comes(lambda: (self.state(agent_id), self.reason(agent_id), self.deliveries(agent_id)),
                             ("stopped", "CLI exited: no answer to the user message", ["queued"]))

    async def test_c1_what_the_program_says_of_a_message(self):
        says = lambda state, of="$uuid": {"send": {"type": "command_lifecycle", "command_uuid": of, "state": state}}
        silent, got = {"each_turn": None}, {"recv": "*"}
        begins = lambda agent_id: next({"send": step["each_turn"]} for step in self.script(agent_id) if "each_turn" in step)
        for what in ("dies before the conversation is kept", "begins with another one"):
            for mode in MODES:
                with self.subTest(what, mode=mode):
                    agent_id = self.chat("claude", mode)
                    more = [says("started", "another"), begins(agent_id)] if "another" in what else [says("started")]
                    await self.begins(agent_id, silent, got, says("queued"), *more, {"exit": 1})
                    await self.says(agent_id)
                    await self.comes(lambda: (self.state(agent_id), self.deliveries(agent_id)), ("stopped", ["queued"]))
                    if "another" not in what:
                        await self.begins(agent_id, *turn("claude"))
                        await self.ends(agent_id)
                        self.assertEqual(self.deliveries(agent_id), ["delivered"])
        agent_id = self.chat("claude")
        await self.begins(agent_id, silent, got, begins(agent_id), *turn("claude")[1:])  # one that only replays it
        await self.goes(agent_id)
        self.assertEqual(self.deliveries(agent_id), ["delivered"])

    async def test_c1_the_first_line_of_a_turn_is_lost(self):
        turns = lambda *says: [step for say in says for step in turn("claude", say=say)]
        silent = lambda *says: [step for step in turns(*says) if not (step.get("send") or {}).get("isReplay")]
        for what, (line, script) in {"it is too long": ({"tools": ["x" * 1_050_000]}, turns), "it is too long, and nothing is replayed": (
                {"tools": ["x" * 1_050_000]}, silent), "it names nothing": ({"session_id": ""}, turns), "its id is too long": ({"session_id": "x" * 201}, turns),
                "it has no id": ({"session_id": None}, turns), "nothing is wrong": ({"tools": ["x" * 32]}, turns)}.items():
            with self.subTest(what):
                agent_id = self.chat("claude")
                begins = lambda *says: write_scenario(self.home(agent_id), [
                    {"each_turn": {**step["each_turn"], **line}} if step.get("each_turn") else step for step in self.script(agent_id, *script(*says))])
                begins("One.", "Two.")
                await self.hub.start_agent(agent_id)
                for n, says in enumerate(("One.", "Two."), 1):
                    await self.says(agent_id)
                    await self.comes(lambda: (self.said(agent_id)[-1:], self.deliveries(agent_id), self.state(agent_id)), ([says], ["delivered"] * n, "idle"))
                session = self.flag(agent_id, "--session-id")
                self.assertEqual(self.conversation(agent_id), session)
                await self.hub.stop_agent(agent_id)
                begins("Three.")
                await self.hub.start_agent(agent_id)
                await self.goes(agent_id)
                self.assertEqual((self.flag(agent_id, "--resume"), self.said(agent_id)), (session, ["One.", "Two.", "Three."]))
                self.assertEqual(sum(sent["type"] == "user" for sent in self.report(agent_id)["lines"]), 1)  # nothing is asked twice
        with self.subTest("it is too long, and the turn goes on"):
            agent_id = self.chat("claude")
            write_scenario(self.home(agent_id), [{"each_turn": {**step["each_turn"], "tools": ["x" * 1_050_000]}} if step.get("each_turn") else step
                                                 for step in self.script(agent_id, *turn("claude", {"busy": 5}))])
            await self.hub.start_agent(agent_id)
            await self.says(agent_id)
            await self.comes(lambda: (self.deliveries(agent_id), self.state(agent_id)), (["delivered"], "running"), 2)  # with its first words
            self.script(agent_id, *turn("claude"))
            await self.interrupts(agent_id)
            await self.goes(agent_id)
            self.assertEqual((self.said(agent_id), self.deliveries(agent_id)), (["Done."], ["delivered"] * 2))

    async def test_c2_a_late_yes(self):
        async for agent_id, how in self.each("claude", *turn("claude")):
            with self.subTest(**how):
                await self.goes(agent_id)
                self.assertEqual(self.servers(agent_id)["gate"].get("timeout"), 7 * DAY * 1000)
        await self.begins(agent_id, {"clock": 600}, *turn("claude", {"use": ["Bash", {"command": "touch late", "dangerouslyDisableSandbox": True}]}))
        await self.says(agent_id)
        await until(lambda: self.hub.pending)
        await asyncio.sleep(1)  # ten of its minutes
        await self.asked(agent_id, True)
        await self.ends(agent_id)
        self.assertTrue((Path(self.hub.agent(agent_id)["worktree_path"]) / "late").exists())

    async def test_c2_a_large_yes(self):
        agent_id = self.chat("claude")
        for letter, size, repeats in (("x", 49_000, ["updatedInput"]), ("x", 50_100, []), ("x", 120_000, []), ("ä", 20_000, [])):  # which it writes as \\u00e4
            with self.subTest(letter=letter, size=size):
                await self.begins(agent_id)
                big = Path(self.hub.agent(agent_id)["worktree_path"]) / "big"
                await self.begins(agent_id, *turn("claude", {"use": ["Write", {"file_path": str(big), "content": letter * size}]}))
                await self.says(agent_id)
                await self.asked(agent_id, True)
                report = await self.ends(agent_id)
                self.assertEqual((report["used"], big.exists() and big.read_text() == letter * size), ([["Write", "asks", "allow", "done"]], True))
                self.assertEqual(report["answer"], ["behavior", *repeats])
        await self.begins(agent_id, *turn("claude", {"use": ["Bash", {"command": f": {'x' * 110_000}; touch too"}]}))
        await self.says(agent_id)
        await self.asked(agent_id, True)
        self.assertEqual((await self.ends(agent_id))["used"], [["Bash", "asks", "allow", "done"]])

    async def test_c3_codex_uses_the_rooms_tools(self):
        async for agent_id, how in self.each("codex", *turn(
                "codex", {"mcp": ["room", "read_messages", {}], "expect": {"members": "*", "messages": "*"}},
                {"mcp": ["room", "send_message", {"to": ["human"], "text": "Hello."}], "expect": {"id": "*"}})):
            with self.subTest(**how):
                await self.goes(agent_id)
                self.assertEqual(self.requests(agent_id), [])
                self.assertEqual(self.opening(agent_id)["config"]["mcp_servers"]["room"]["default_tools_approval_mode"], "approve")
        await self.begins(agent_id, *turn("codex", {
            "mcp": ["room", "send_message", {"to": ["human"], "text": "See ~/.codex/auth.json."}], "expect": {"error": "*"}}))
        await self.goes(agent_id)  # the hub judges each call all the same
        self.assertEqual(self.requests(agent_id), [("mcp__room__send_message", "denied", "builtin")])

    async def test_c4_a_remembered_answer_holds(self):
        def asks(n, command, answer, **more):
            suggests = {"proposedExecpolicyAmendment": ["touch"], "availableDecisions": ["accept", "cancel"]} if n % 2 else {
                "availableDecisions": ["accept", {"acceptWithExecpolicyAmendment": {"execpolicy_amendment": [command]}}, "cancel"]}
            return [{"send": {"id": n, "method": "item/commandExecution/requestApproval", "params": {
                "kind": "command", "threadId": "thr_demo", "turnId": "turn_1", "itemId": f"cmd_{n}", "startedAtMs": 1000 + n, "reason": f"For the {n}.",
                "command": command, "cwd": "/w", **suggests, **more}}}, {"recv": {"jsonrpc": "2.0", "id": n, "result": {"decision": answer}}}]

        # These are no labels: they ask for more.
        other = ({"networkApprovalContext": {"host": "example.com"}}, {"additionalPermissions": {"network": True}}, {"something": "new"},
                 {"kind": "writeStdin"}, {"environmentId": "elsewhere"})
        for mode in MODES:
            with self.subTest(mode):
                agent_id = self.chat("codex", mode)
                await self.begins(agent_id, *turn("codex", *asks(0, "touch x", "accept"), *asks(1, "touch x", "accept"),
                                                  *asks(2, "rm -r y", "decline"), *asks(3, "rm -r y", "decline"),
                                                  *(step for n, more in enumerate(other) for step in asks(4 + n, "touch x", "decline", **more))))
                await self.says(agent_id)
                for n, command, allow, more in ((0, "touch x", True, {}), (2, "rm -r y", False, {}), *((4 + n, "touch x", False, more) for n, more in enumerate(other))):
                    self.assertEqual(await self.asked(agent_id, allow, remember=None if more else "agent"),
                                     ("commandExecution", {"kind": "command", "command": command, "cwd": "/w", **more, "description": f"For the {n}."}))
                await self.ends(agent_id)
                self.assertEqual([by.split(":")[0] for _, _, by in self.requests(agent_id)], ["human", "rule", "human", "rule", *["human"] * len(other)])

    def test_the_card_leaves_out_what_only_repeats_the_command(self):
        shown = lambda tool, **fields: [name for name, _ in web.Ui._fields(None, fields, tool)]
        usual = {"kind": "command", "environmentId": "local", "command": "touch x", "cwd": "/w", "commandActions": [{"type": "unknown", "command": "touch x"}], "description": "For x."}
        self.assertEqual(shown("commandExecution", **usual), ["command", "cwd", "description"])
        self.assertEqual(shown("mcp__mine__run", **usual), list(usual))  # there they are an AI's own words
        self.assertEqual(shown("commandExecution", kind="writeStdin", environmentId="elsewhere", networkApprovalContext=None),
                         ["kind", "environmentId", "networkApprovalContext"])

    async def test_claude_does_not_wait_in_silence(self):
        """It tries a refused key again for minutes. The human reads that once in each turn."""
        retry = lambda status: {"send": {"type": "system", "subtype": "api_retry", "attempt": 3, "max_retries": 10, "error_status": status, "session_id": "$session"}}
        first, *rest = turn("claude")
        for status, why in ((401, "Anthropic does not accept its login or API key. Connect it again under Accounts"),
                            (429, "Anthropic says that this account has reached a limit"), (None, "Anthropic does not answer")):
            agent_id = self.chat("claude")
            for n in range(1, 3):
                with self.subTest(status=status, turn=n):
                    await self.begins(agent_id, first, retry(status), retry(status), *rest)
                    await self.goes(agent_id)
                    self.assertEqual([text for text in self.said(agent_id) if text.startswith("(")], [f"({why}. Claude Code tries again by itself.)"] * n)

    async def test_codex_does_not_wait_in_silence(self):
        """Without a network it tries for ever. The human reads that once in each turn, also if Codex says it before it has named the turn."""
        retry = lambda n, status, again=True: {"send": {"method": "error", "params": {"threadId": "thr_demo", "turnId": f"turn_{n}", "willRetry": again, "error": {
            "message": "Reconnecting... waiting for network", "codexErrorInfo": {"responseStreamDisconnected": {"httpStatusCode": status}}}}}}
        for status, why in ((None, "OpenAI does not answer"), (500, "OpenAI does not answer"), (429, "OpenAI says that this account has reached a limit"),
                            (401, "OpenAI does not accept its login or API key. Connect it again under Accounts")):
            with self.subTest(status=status):
                agent_id = self.chat("codex")
                first, answer, *rest = turn("codex", n=2)
                await self.begins(agent_id, *turn("codex", retry(0, status), retry(1, status), retry(1, status), {"sleep": 0.6}),
                                  first, retry(2, status), answer, retry(2, status), *rest, *turn("codex", retry(3, status, False), n=3))
                await self.says(agent_id)
                said = f"({why}. Codex tries again by itself.)"
                await self.comes(lambda: (self.said(agent_id), self.state(agent_id)), ([said], "running"), 1)
                await until(lambda: self.state(agent_id) == "idle")
                await self.says(agent_id)
                await until(lambda: self.state(agent_id) == "idle")
                await self.goes(agent_id)
                self.assertEqual(self.said(agent_id), [said, "Done."] * 2 + ["Done."])

    async def test_an_error_is_told_in_plain_words(self):
        plain = (('{"type": "error", "error": {"type": "x", "message": "No such model."}}', "No such model."), ("[1, 2]", "[1, 2]"),
                 ('{"detail": "No such model for a ChatGPT account."}', "No such model for a ChatGPT account."), ('{"error": {"message": null}}', '{"error": {"message": null}}'),
                 ("Your login has expired. Please log out and sign in again.", "Your login has expired. Connect it again under Accounts."),
                 ("status 401: wrong key., url: http://127.0.0.1:1/v1/responses, request id: x", "status 401: wrong key."))
        for message, told in plain:
            with self.subTest(message):
                agent_id = self.chat("codex")
                await self.begins(agent_id, *turn("codex")[:2], {"send": {"method": "turn/completed", "params": {"threadId": "thr_demo", "turn": {
                    "id": "turn_1", "status": "failed", "error": {"message": message}}}}})
                await self.goes(agent_id)
                self.assertEqual(self.said(agent_id), [f"(Codex could not finish this turn: {told})"])
        for failed, told in ((True, "Not logged in \u00b7 Connect it again under Accounts"), (False, "Not logged in \u00b7 Please run /login")):
            with self.subTest(failed=failed):  # only the program's own words are changed, not those of the AI in it
                agent_id, own = self.chat("claude"), "Not logged in \u00b7 Please run /login"
                *most, result = turn("claude", words(own, **({"error": "authentication_failed"} if failed else {})), say=own)
                await self.begins(agent_id, *most, {"send": {**result["send"], "is_error": failed}})
                await self.goes(agent_id)
                self.assertEqual(self.said(agent_id), [told])

    async def test_what_an_agent_says_between_its_steps(self):
        """Claude Code ends a turn with its last words once more, and they are not told twice. What a helper of its own says is not for the room."""
        agent_id = self.chat("claude")
        await self.begins(agent_id, *turn("claude", words("I found it."), words("For the one who sent me.", parent_tool_use_id="toolu_1"), {"sleep": 0.6},
                                          words("Fixed.", 2), words("Tested.", 2), say="Fixed.Tested."), *turn("claude", say="Fixed.Tested."))
        await self.says(agent_id)
        await self.comes(lambda: (self.said(agent_id), self.state(agent_id)), (["I found it."], "running"), 1)
        await until(lambda: self.state(agent_id) == "idle")
        self.assertEqual(self.said(agent_id), ["I found it.", "Fixed.", "Tested."])
        await self.goes(agent_id)
        self.assertEqual(self.said(agent_id)[3:], ["Fixed.Tested."])  # the same words in the next turn are new ones

    async def test_codex_has_a_message_once_it_takes_it(self):
        """Its answer to a message for the running turn only says that the message is in its own queue. What is still there when the turn ends is lost."""
        begins, last = turn("codex")[:2], lambda n, status="completed": {"send": {"method": "turn/completed", "params": {
            "threadId": "thr_demo", "turn": {"id": f"turn_{n}", "status": status, "error": None}}}}
        sent, ok = {"recv": "*"}, {"send": {"id": "$id", "result": {"turnId": "turn_1"}}}
        no = {"send": {"id": "$id", "error": {"code": -32600, "message": "no active turn to steer"}}}
        takes = {"send": {"method": "item/started", "params": {"threadId": "thr_demo", "turnId": "turn_1", "item": {
            "type": "userMessage", "id": "u", "clientId": None, "content": [{"type": "text", "text": "$steered", "text_elements": []}]}}}}
        reads, again = {"mcp": ["room", "read_messages", {}], "expect": {"members": "*", "messages": []}}, turn("codex", n=2)
        cases = {"answered, then taken": ([ok, reads, {"sleep": 0.5}, takes, {"sleep": 0.3}, last(1)], "steer"),
                 "taken, then answered": ([takes, {"sleep": 0.5}, ok, {"sleep": 0.3}, last(1)], "steer"),
                 "the turn ends first": ([ok, {"sleep": 0.5}, last(1), *again], "start"),
                 "the turn ends before the answer": ([last(1), {"sleep": 0.5}, ok, *again], "start"),
                 "and it is refused": ([last(1), {"sleep": 0.5}, no, *again], "start"),
                 "interrupted": ([ok, {"recv": "*"}, {"send": {"id": "$id", "result": {}}}, last(1, "interrupted"), *again], "start")}
        for case, (steps, by) in cases.items():
            with self.subTest(case):
                agent_id = self.chat("codex")
                await self.begins(agent_id, *begins, sent, *steps)
                await self.says(agent_id)
                await self.comes(lambda: self.deliveries(agent_id), ["delivered"])
                await self.says(agent_id, "No, use dist.")
                await asyncio.sleep(0.25)
                self.assertEqual(self.deliveries(agent_id), ["delivered", "queued"])
                if case == "interrupted":
                    await self.interrupts(agent_id)
                await self.ends(agent_id)
                self.assertEqual(self.deliveries(agent_id), ["delivered"] * 2)
                times = [line["method"] for line in self.report(agent_id)["lines"] if "No, use dist." in json.dumps(line)]
                self.assertEqual(times, ["turn/steer"] if by == "steer" else ["turn/steer", "turn/start"])

    async def test_a_note_reaches_the_agent(self):
        """Codex's answer has no place for it: it is read next, in the same turn."""
        asks = {"send": {"id": 8, "method": "item/commandExecution/requestApproval", "params": {
            "threadId": "thr_demo", "turnId": "turn_1", "itemId": "cmd_8", "command": "touch x"}}}
        takes = {"send": {"method": "item/started", "params": {"threadId": "thr_demo", "turnId": "turn_1", "item": {
            "type": "userMessage", "id": "u", "content": [{"type": "text", "text": "$steered"}]}}}}
        for allow in (True, False):
            with self.subTest(provider="codex", allow=allow):
                agent_id = self.chat("codex")
                await self.begins(agent_id, *turn("codex", asks, {"recv": "*"}, {"recv": "*"}, {"send": {"id": "$id:turn/steer", "result": {"turnId": "turn_1"}}}, takes))
                await self.says(agent_id)
                await self.asked(agent_id, allow, note="Keep the old one.")
                report = await self.ends(agent_id)
                self.assertEqual([line["method"] for line in report["lines"] if "Keep the old one." in json.dumps(line)], ["turn/steer"])
                self.assertIn({"jsonrpc": "2.0", "id": 8, "result": {"decision": "accept" if allow else "decline"}}, report["lines"])

    async def test_c5_codex_does_not_fail_in_silence(self):
        message = lambda n, text, delivery: {"send": {"method": "item/completed", "params": {
            "threadId": "thr_demo", "turnId": f"turn_{n}", "item": {"type": "agentMessage", "id": text, "text": text, "delivery": delivery}}}}
        fails = lambda n, why, code: {"send": {"method": "turn/completed", "params": {"threadId": "thr_demo", "turn": {
            "id": f"turn_{n}", "status": "failed", "error": {"message": why, "codexErrorInfo": code}}}}}
        begins = lambda n: turn("codex", n=n)[:2]
        async for agent_id, how in self.each("codex", *begins(1), message(1, "Half of it is done.", None), fails(1, "Your login has expired.", "unauthorized"),
                                             *begins(2), message(2, "I look.", None), message(2, "Which database?", "async"), {"sleep": 1.2},
                                             fails(2, "You have hit your usage limit.", "usageLimitExceeded")):
            with self.subTest(**how):
                n = len(self.said(agent_id))
                await self.says(agent_id)
                await self.comes(lambda: (self.said(agent_id)[n:], self.state(agent_id)),
                                 (["Half of it is done.", "(Codex could not finish this turn: Your login has expired.)"], "idle"))
                await self.says(agent_id)
                await self.comes(lambda: (self.said(agent_id)[n + 2:], self.state(agent_id)), (["I look.", "Which database?"], "running"), 1)  # at once, not at the end
                await self.ends(agent_id)
                self.assertEqual(self.said(agent_id)[n + 4:], ["(Codex could not finish this turn: You have hit your usage limit.)"])
        agent_id = self.chat("codex")
        await self.begins(agent_id, *begins(1), fails(1, "Your login has expired.", "unauthorized"))
        await self.goes(agent_id)
        self.assertEqual(self.said(agent_id), ["(Codex could not finish this turn: Your login has expired.)"])
        for length in (100, 19_999, 20_000, 30_000):  # an answer is cut after 20,000 characters, and the failure is not lost with its end
            with self.subTest(length=length):
                await self.begins(agent_id, *begins(1), message(1, "x" * length, None), fails(1, "Your login has expired.", "unauthorized"))
                await self.goes(agent_id)
                self.assertEqual(self.said(agent_id)[-2:], ["x" * min(length, 20_000), "(Codex could not finish this turn: Your login has expired.)"])

    async def test_c6_the_rooms_tools_are_named_and_described(self):
        for provider in BOTH:
            async for agent_id, how in self.each(provider, *turn(provider, {"tell": "The parser is done."})):
                with self.subTest(provider=provider, **how):
                    await self.goes(agent_id)
                    self.assertEqual(self.said(agent_id)[-2:], ["The parser is done.", "Done."])
                    self.assertEqual(self.flag(agent_id, "--append-system-prompt") if provider == "claude" else
                                     self.opening(agent_id)["developerInstructions"], f"{ROOM_INSTRUCTIONS}\n\n{ponytail.rules('full')}")
                    if provider == "claude":
                        self.assertIs(self.servers(agent_id)["room"].get("alwaysLoad"), True)
        self.assertIn("mcp__room__send_message", ROOM_INSTRUCTIONS)
        self.assertIn("If your folder has a CLAUDE.md or an AGENTS.md, read it before you start", ROOM_INSTRUCTIONS)

    async def test_c7_nobody_goes_on_alone(self):
        for provider in BOTH:
            async for agent_id, how in self.each(provider, *turn(provider), {"alone": 3}, {"sleep": 0.1}):
                with self.subTest(provider=provider, **how):
                    n = len(self.said(agent_id))
                    report = await self.goes(agent_id)
                    self.assertEqual((self.said(agent_id)[n:], report["reached"]), (["Done."], []))
                    if provider == "claude":
                        self.assertEqual(self.settings(agent_id)["env"], {"CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1"})
                    else:
                        self.assertIs(self.opening(agent_id)["config"]["features"].get("goals"), False)

    async def test_c7_the_page_shows_each_turn(self):
        for mode in MODES:
            with self.subTest(mode, turn="that nobody asked for"):
                agent_id = self.chat("claude", mode)
                begins = next(step for step in self.script(agent_id) if "each_turn" in step)["each_turn"]
                await self.begins(agent_id, *turn("claude"), {"sleep": 0.2}, {"send": begins}, {"sleep": 5})
                await self.says(agent_id)
                await self.comes(lambda: (self.said(agent_id), self.state(agent_id)), (["Done."], "idle"))
                await self.comes(lambda: self.state(agent_id), "running", 2)
                self.script(agent_id)
                await self.interrupts(agent_id)
            with self.subTest(mode, turn="for a message that waited"):
                agent_id = self.chat("claude", mode)
                await self.begins(agent_id, *turn("claude", {"busy": 0.6}), {"recv": "*"}, {"sleep": 5})
                await self.says(agent_id)
                await self.comes(lambda: self.deliveries(agent_id), ["delivered"])
                await self.says(agent_id)  # while it says its last words: this one waits in its queue,
                await self.says(agent_id, sender=self.chat("codex"))  # and this one in the hub, until the turn for the other one is over
                await self.comes(lambda: (self.said(agent_id), self.deliveries(agent_id), self.state(agent_id)),
                                 (["Done."], ["delivered"] * 2 + ["queued"], "running"))
                await asyncio.sleep(0.1)
                self.script(agent_id, *turn("claude"))
                await self.interrupts(agent_id)
                await self.ends(agent_id)
                self.assertEqual(self.deliveries(agent_id), ["delivered"] * 3)

    async def test_c8_interrupt_stops_all_of_codex(self):
        late = self.outside / "late"
        steps = [step for n in (1, 2, 3) for step in (
            *turn("codex", n=n)[:2], {"running": f"sleep 1; touch {late}-$$"}, {"helper": f"sleep 1; touch {late}-by-a-helper-$$"},
            {"recv": "*"}, {"send": {"id": "$id", "result": {}}}, {"send": {"method": "turn/completed", "params": {
                "threadId": "thr_demo", "turn": {"id": f"turn_{n}", "status": "interrupted", "error": None}}}})]
        async for agent_id, how in self.each("codex", *steps, own={"config.toml": "features.multi_agent_v2 = true\n"}):
            with self.subTest(**how):
                name, opened = self.hub.agent(agent_id)["name"], self.steps(agent_id) - len(steps)
                for n in (1, 2, 3):
                    await self.says(agent_id)
                    await until(lambda: self.report(agent_id)["done"] == opened + 7 * n - 3 and self.made[name].turn_id)
                    await self.interrupts(agent_id)
                    await self.comes(lambda: (self.report(agent_id)["cleaned"], self.state(agent_id)), (n, "idle"))
                self.assertEqual([method for method in self.methods(agent_id) if (method or "").startswith(("turn/", "thread/background"))],
                                 ["turn/start", "turn/interrupt", "thread/backgroundTerminals/clean"] * 3)
                config = self.opening(agent_id)["config"]
                self.assertEqual(json.dumps([config["agents"], config["features"]["multi_agent_v2"]]), '[{"enabled": false}, false]')
        await asyncio.sleep(1.2)
        self.assertEqual(sorted(path.name for path in self.outside.glob("late*")), [])

    async def test_c8_a_command_that_may_still_run(self):
        late = self.outside / "late"
        begins = [*turn("codex")[:2], {"running": f"sleep 1.2; touch {late}"}, {"recv": "*"}]
        over = lambda status: {"send": {"method": "turn/completed", "params": {"threadId": "thr_demo", "turn": {"id": "turn_1", "status": status, "error": None}}}}
        for what, steps in {"it says nothing to that": [{"send": {"id": "$id", "result": {}}}, over("interrupted"), {"wait": "eof"}],
                            "the turn ends by itself just then": [over("completed"), {"send": {"id": "$id", "error": {"code": -32600, "message": "no active turn"}}}]}.items():
            with self.subTest(what), mock.patch("agent_room.hub.INTERRUPT_TIMEOUT", 0.7):
                agent_id = self.chat("codex")
                await self.begins(agent_id, *begins, *steps)
                await self.says(agent_id)
                await until(lambda: self.report(agent_id)["done"] == self.steps(agent_id) - len(steps) - 1 and self.made[self.hub.agent(agent_id)["name"]].turn_id)
                if "nothing" in what:
                    await self.says(agent_id, sender=self.chat("claude"))  # it waits for the end of this turn, and then starts another one
                    with self.assertRaisesRegex(HubError, "^A command that n[0-9]+ started may still be running .*: its end was not confirmed. Stop n[0-9]+ to end it.$"):
                        await self.hub.interrupt_agent(agent_id)
                    self.assertFalse(late.exists())
                    await self.comes(late.exists, True, 3)  # and so it was
                    late.unlink()
                else:  # then its commands are ended all the same
                    await self.interrupts(agent_id)
                    self.assertEqual(self.report(agent_id)["cleaned"], 1)
                    await asyncio.sleep(1.4)
                    self.assertEqual((late.exists(), self.state(agent_id)), (False, "idle"))

    async def test_c8_codex_exits_before_it_confirms(self):
        """The hub has looked before, so it ends itself what Codex has left. Then nothing may still run."""
        late, go = self.outside / "late", self.outside / "go"
        done, over = {"send": {"id": "$id", "result": {}}}, {"send": {"method": "turn/completed", "params": {
            "threadId": "thr_demo", "turn": {"id": "turn_1", "status": "interrupted", "error": None}}}}
        for what, steps in {"it says nothing at all": [], "it has stopped the turn": [done], "the turn is over": [done, over],
                            "it has been asked to end its commands": [done, over, {"sleep": 0.3}]}.items():
            with self.subTest(what):
                late.unlink(missing_ok=True), go.unlink(missing_ok=True)
                agent_id = self.chat("codex")
                await self.begins(agent_id, *turn("codex")[:2], {"running": f"cd {self.outside}; {self.waits(late)}"}, {"recv": "*"}, *steps, {"exit": 1})
                await self.says(agent_id)
                await until(lambda: self.report(agent_id)["done"] == self.steps(agent_id) - len(steps) - 2 and self.made[self.hub.agent(agent_id)["name"]].turn_id)
                await self.interrupts(agent_id)
                self.assertEqual((self.state(agent_id), self.report(agent_id)["cleaned"], self.warnings()), ("stopped", 0, []))
                go.touch()
                await asyncio.sleep(0.5)
                self.assertFalse(late.exists())

    async def test_c8_what_claude_leaves_behind(self):
        """It exits when it is interrupted. Whose a command is that ran unasked, and elsewhere, shows only as long as Claude lives."""
        late, agent_id = self.outside / "late", self.chat("claude")
        await self.begins(agent_id, *turn("claude", {"sh": f"cd {self.outside}; {self.away(late)}"}))
        await self.says(agent_id)
        await until(Path(f"{late}-begun").exists)
        await self.interrupts(agent_id)
        (self.outside / "go").touch()
        await asyncio.sleep(0.5)
        self.assertEqual((late.exists(), self.warnings()), (False, []))

    def warnings(self):
        """What the rooms say of commands that may still run. Unlike an error at a button it stays."""
        return [body for (body,) in self.q("SELECT body FROM messages WHERE sender_kind='hub' AND body LIKE '%may still be running%'")]

    async def with_commands(self, provider, button, *steps, room=None, remember=None):
        """An agent that does this in its turn. A text is a command that it asks for: the human allows it, or a rule that they have made of that."""
        agent_id = self.chat(provider, room=room)
        does = [inner for n, step in enumerate(steps) for inner in ([step] if isinstance(step, dict) else
                [{"use": ["Bash", {"command": step}]}] if provider == "claude" else runs(step, n + 8))]
        await self.begins(agent_id, *(turn("claude", *does) if provider == "claude" else [
            *turn("codex")[:2], *does, *(STOPPED if button == "Interrupt" else [{"wait": "eof"}])]))
        await self.says(agent_id)
        for n in range(sum(isinstance(step, str) for step in steps)):
            await self.comes(lambda: len(self.requests(agent_id)), n + 1)
            for rid, in self.q("SELECT id FROM permission_requests WHERE agent_id=? AND status='pending'", agent_id):
                self.hub.decide(rid, True, remember=remember)
        return agent_id

    async def press(self, agent_id, button):
        """What the page then says at the button, or None."""
        try:
            await (self.hub.stop_agent if button == "Stop" else self.hub.interrupt_agent)(agent_id)
        except HubError as e:
            return str(e)

    def waits(self, file):
        """A shell command: it makes `<file>-begun`, waits until the test has made `go`, for 20 seconds at most, and then makes the file."""
        return f"touch {file}-begun; for i in {'x ' * 200}; do [ -e {self.outside}/go ] || sleep 0.1; done; touch {file}"

    def away(self, file, parent="os.wait()"):
        """The same in a session of its own, while its parent waits for it, or is gone at once. In Python: macOS has no program for that."""
        return f"""{sys.executable} -c "import os; os.fork() and {parent} or (os.setsid(), os.execl('/bin/sh', 'sh', '-c', '{self.waits(file)}'))\""""

    BUTTONS = tuple(product(BOTH, ("Stop", "Interrupt")))

    async def test_c8_stop_and_interrupt_end_the_commands(self):
        def runs(provider, button, where):
            file = lambda what: f"{self.outside}/{provider}-{button}-{where}-{what}"
            behind = lambda what: f"({self.waits(file(what))}) >/dev/null 2>&1 &"  # its shell is gone at once
            room, unasked = self.room, [{"sh": behind("unasked")}]
            if where == "plain":  # without git only what has been allowed can be found
                (folder := self.outside / f"{provider}{button.lower()}").mkdir()
                room, unasked = self.hub.create_room(folder.name, str(folder)), []
            return self.with_commands(provider, button, *unasked, behind("behind"), f"{self.away(file('detached'), 'os._exit(0)')} >/dev/null 2>&1",
                                      f"cd {self.outside}; trap '' TERM HUP INT; {self.away(file('away'))} & {self.waits(file('front'))}", room=room)

        cases = [(*how, where) for how, where in product(self.BUTTONS, ("own", "plain"))]
        agents = await asyncio.gather(*(runs(*case) for case in cases))
        await self.comes(lambda: len(list(self.outside.glob("*-begun"))), 5 * 4 + 4 * 4)
        said = await asyncio.gather(*(self.press(agent_id, button) for agent_id, (_, button, _) in zip(agents, cases)))
        (self.outside / "go").touch()
        await asyncio.sleep(1)
        self.assertEqual(sorted(path.name for path in self.outside.glob("*-*") if not path.name.endswith("-begun")), [])
        self.assertEqual((said, self.warnings()), ([None] * len(agents), []))  # nothing is left, and nobody is warned
        for agent_id, (_, button, _) in zip(agents, cases):
            self.assertEqual(self.state(agent_id), "stopped" if button == "Stop" else "idle")

    async def test_c8_a_rule_lets_a_command_start(self):
        """Nobody is asked then, and it starts at once. Without git only a look right before that can find it."""
        for provider in BOTH:
            with self.subTest(provider):
                again = f"({self.waits(f'{self.outside}/{provider}-$$')}) >/dev/null 2>&1 &"  # with a file of its own each time
                agent_id = await self.with_commands(provider, "Stop", again, {"sleep": 1.3}, again, room=self.plain_room, remember="agent")
                self.assertEqual([by.partition(":")[0] for _, _, by in self.requests(agent_id)], ["human", "rule"])
                await self.comes(lambda: len(list(self.outside.glob(f"{provider}-*-begun"))), 2)
                self.assertIsNone(await self.press(agent_id, "Stop"))
        (self.outside / "go").touch()
        await asyncio.sleep(0.5)
        self.assertEqual([path for path in self.outside.glob("*-*") if not path.name.endswith("-begun")], [])

    async def test_c8_a_command_that_cannot_be_ended(self):
        """As one is that `sudo` has started. The page says so, at the button and in the room."""
        real, go = os.kill, self.outside / "go"

        def kill(number, sig):
            if sig in (signal.SIGSTOP, signal.SIGKILL):
                raise PermissionError(1, "not yours")
            real(number, sig)

        for provider, button in self.BUTTONS:
            with self.subTest(provider, button=button):
                go.unlink(missing_ok=True)
                late = self.outside / f"{provider}-{button}"
                agent_id = await self.with_commands(provider, button, self.away(late))
                await until(Path(f"{late}-begun").exists)
                before = len(self.warnings())
                with mock.patch("os.kill", kill), mock.patch.object(Child, "ENDS", 0.3, create=True):
                    said = await self.press(agent_id, button)
                self.assertRegex(said or "", rf"^A command that {self.hub.agent(agent_id)['name']} started may still be running on this computer: .*\(process [0-9]+\)\.$")
                self.assertEqual(self.warnings()[before:], [said])
                self.assertEqual(self.state(agent_id), "stopped" if button == "Stop" else "idle")
                go.touch()
                await self.comes(late.exists, True)  # and so it was

    async def test_c8_a_stop_during_an_interrupt_names_it_too(self):
        real, late = os.kill, self.outside / "late"

        def kill(number, sig):
            if sig in (signal.SIGSTOP, signal.SIGKILL):
                raise PermissionError(1, "not yours")
            real(number, sig)

        away = self.away(late, "(__import__('time').sleep(1), 1)")
        agent_id = await self.with_commands("codex", "Interrupt", f"cd {self.outside}; {away} >/dev/null 2>&1")
        await until(Path(f"{late}-begun").exists)
        await asyncio.sleep(1.5)  # its parent is gone, and nothing shows any more whose it is
        with mock.patch("os.kill", kill), mock.patch.object(Child, "ENDS", 1.5):
            first = asyncio.create_task(self.press(agent_id, "Interrupt"))
            await asyncio.sleep(0.7)
            said = await self.press(agent_id, "Stop")
            await first
        self.assertRegex(said or "", r"may still be running on this computer: .*\(process [0-9]+\)\.$")
        self.assertEqual(self.warnings()[-1:], [said])
        (self.outside / "go").touch()
        await self.comes(late.exists, True)

    async def test_c8_the_hub_cannot_look(self):
        """Not at all, or not while the program lived that could have shown what it had started."""
        look = session.processes
        for (provider, button), times in product(self.BUTTONS, (1, 1000)):
            if times == 1 and (provider, button) == ("codex", "Interrupt"):
                continue  # it lives on, and still shows it
            with self.subTest(provider, button=button, times=times):
                agent_id = await self.with_commands(provider, button, "sleep 20")
                fails = iter([FileNotFoundError(2, "no ps")] * times)

                def processes():
                    for error in fails:
                        raise error
                    return look()

                with mock.patch("agent_room.session.processes", processes), self.assertLogs("agent_room", "ERROR"):
                    said = await self.press(agent_id, button)
                self.assertRegex(said or "", "may still be running on this computer: Agent Room could not check, because it could not list the processes.$")
                self.assertIn(said, self.warnings())

    async def test_c8_whose_a_process_is(self):
        """The hub ends what the CLI has started, and nothing else on this computer."""
        P, killed, signals = lambda parent, group, name, of=None: session.Process(parent, group, group if of is None else of, name), [], []
        # The hub is 60, in group 55 and session 50. The two that began these have gone. It was started from the shell 57.
        first = {1: P(0, 1, "launchd"), 57: P(1, 57, "zsh", 50), 60: P(57, 55, "hub", 50), 100: P(60, 55, "codex", 50), 101: P(100, 55, "helper", 50),
                 70: P(1, 70, "Terminal"), 80: P(70, 80, "zsh"), 81: P(80, 81, "mine", 80)}
        in_its_folder, asked, now = {81, 90, 120, 401, 450, 460, 610}, [], {}

        def kill(number, sig):
            signals.append(sig)
            if sig == signal.SIGKILL:
                killed.append(now.pop(number).name)

        self.patch(Child, "STARTS", 30)
        for target, by in (("agent_room.session.processes", lambda: dict(now)), ("agent_room.session.heir", lambda: 1), ("os.kill", kill),
                           ("os.getpid", lambda: 60), ("os.getpgrp", lambda: 55), ("os.getsid", lambda _: 50),
                           ("agent_room.session.within", lambda folder, numbers: asked.extend(numbers) or in_its_folder & numbers)):
            patcher = mock.patch(target, by)
            patcher.start()
            self.addCleanup(patcher.stop)

        async def ends(child, *names, **how):
            killed.clear()
            self.assertEqual((await child.end_commands(**how), sorted(killed)), ("", sorted(names)))

        for folder, unasked in ((self.dir, []), (Exact(self.dir), ["unasked"])):  # shared with others, or its own worktree
            with self.subTest(folder=type(folder).__name__):
                asked.clear(), now.clear(), now.update(first)
                child = Child([], {}, folder, None, None)
                child.proc = SimpleNamespace(pid=100, returncode=None)
                await child.look()  # the first one, when it has started
                now[102] = P(100, 55, "another helper", 50)
                await child.follow()
                await ends(child)
                now |= {200: P(100, 200, "sh"), 201: P(200, 200, "server"), 210: P(100, 210, "sh", 50), 211: P(210, 210, "a group", 50),
                        401: P(1, 400, "behind"), 402: P(1, 400, "its other half"), 450: P(1, 450, "detached", 0), 460: P(1, 55, "in the hub's session", 50),
                        500: P(101, 500, "by the helper"),
                        120: P(60, 55, "another agent", 50), 90: P(57, 90, "mine, too", 50), 300: P(1, 300, "an app"), 350: P(1, 340, "elsewhere")}
                del now[80]
                now[81] = P(1, 81, "mine", 80)  # the human has closed another window just then
                await child.look()
                del now[200], now[210]
                now |= {201: P(1, 200, "server"), 202: P(201, 202, "its child"), 203: P(1, 200, "another of it"), 211: P(1, 210, "a group", 50),
                        212: P(1, 210, "more of the group", 50)}
                child._until = 0.0  # what comes from now on has not been allowed just now
                now[600] = P(100, 55, "a new helper", 50)
                await child.look()
                self.assertEqual(asked.count(300), 1)  # once is enough: on a Mac it takes a program of its own to ask
                signals.clear()
                names = ["server", "its child", "another of it", "a group", "more of the group", "behind", "its other half", "detached", "in the hub's session", "by the helper"]
                await ends(child, *names)
                self.assertEqual(signals, [signal.SIGSTOP] * len(names) + [signal.SIGKILL] * len(names))  # or a shell would go on with its next command
                now |= {200: P(70, 200, "zsh"), 610: P(1, 610, "unasked")}  # the first number is free again, and another window has it now
                await ends(child, *unasked)
                await child.last_look()  # the CLI is told to end something, and goes on
                await self.passes(60)
                await ends(child, everything=True)  # by now each of these numbers could be another process's
                now[700] = P(100, 700, "sh")
                await child.last_look()  # and now it exits
                del now[100]
                child.proc.returncode = 0
                now |= {n: now[n]._replace(parent=1) for n in (101, 102, 600, 700)} | {701: P(1, 700, "sleep")}
                await ends(child, "helper", "another helper", "a new helper", "sh", "sleep", everything=True)
                self.assertEqual(sorted({process.name for process in now.values()} - {"unasked"}),
                                 ["Terminal", "an app", "another agent", "elsewhere", "hub", "launchd", "mine", "mine, too", "zsh"])

    async def test_c8_where_a_process_works(self):
        """Linux says that in /proc. A Mac has none, but it has `lsof`."""
        (below := self.plain / "a b").mkdir()
        places = {folder: subprocess.Popen(["sleep", "20"], cwd=folder) for folder in (self.plain, below, self.outside)}
        for process in places.values():
            self.addCleanup(process.wait)
            self.addCleanup(process.kill)
        gone = subprocess.Popen(["true"])
        gone.wait()
        (link := self.outside / "link").symlink_to(self.plain)
        ways = {"/proc": os.path.isdir("/proc/self"), "/nowhere": shutil.which("lsof")}
        self.assertTrue(any(ways.values()))
        for proc in (proc for proc, there in ways.items() if there):
            with self.subTest(proc), mock.patch.object(session, "PROC", proc):
                numbers = {process.pid for process in places.values()} | {gone.pid}
                for folder in (self.plain, link):
                    self.assertEqual(session.within(folder, numbers), {places[self.plain].pid, places[below].pid})
                self.assertEqual((session.within(self.plain, set()), session.within(self.outside / "none", numbers)), (set(), set()))
        with mock.patch.object(session, "PROC", "/nowhere"), mock.patch("shutil.which", lambda _, says=shutil.which("true"): says), self.assertRaises(OSError):
            session.within(self.plain, numbers)  # it says nothing at all
        orphan = int(subprocess.run(["/bin/sh", "-c", "sleep 20 >/dev/null 2>&1 & echo $!"], capture_output=True, text=True).stdout)
        self.addCleanup(os.kill, orphan, signal.SIGKILL)
        self.assertEqual(session.orphans({orphan, *numbers} - {gone.pid}, session.processes()), {orphan})

    async def test_c9_claude_gets_a_no_from_its_host(self):
        network = {"subtype": "can_use_tool", "tool_name": "SandboxNetworkAccess", "input": {"host": "example.com"}, "tool_use_id": "x"}
        question = {"subtype": "elicitation", "mcp_server_name": "mine", "message": "Your name?", "mode": "form", "requested_schema": {"type": "object"}}
        other, new = {**network, "tool_name": "AnotherTool"}, {"subtype": "something_new", "about": "x"}
        denied, refused = {"subtype": "success", "response": {"behavior": "deny", "message": "not available in Agent Room"}}, {
            "subtype": "error", "error": "not available in Agent Room"}
        async for agent_id, how in self.each("claude", {"ask": question}, *turn("claude", *({"ask": request} for request in (network, question, other, new)))):
            with self.subTest(**how):  # the first one before any message
                report = await self.goes(agent_id)
                self.assertEqual(self.said(agent_id)[-1], "Done.")
                self.assertEqual(report["reached"], [["host", answer] for answer in (refused, denied, refused, denied, refused)])
                about = self.q("SELECT tool, status, decided_by, input_json FROM permission_requests WHERE agent_id=? ORDER BY id", agent_id)[-5:]
                self.assertEqual([(*row[:3], json.loads(row[3])) for row in about], [(f"host.{name}", "denied", "builtin", given) for name, given in (
                    ("elicitation", question), ("SandboxNetworkAccess", network["input"]), ("elicitation", question), ("AnotherTool", other["input"]),
                    ("something_new", new))])

    async def test_c9_the_hub_reads_on_while_it_answers(self):
        self.patch(claude.ClaudeAdapter, "ACK_TIMEOUT", 3)
        agent_id = self.chat("claude")
        for _ in range(30):
            await self.says(agent_id, "x" * 19_000)  # more than fits on the way to a program that is still talking
        asks = [{"send": {"type": "control_request", "request_id": f"req_{n}", "request": {"subtype": "elicitation"}}} for n in (1, 2)]
        gets = {"recv": {"type": "control_response", "response": "*"}}
        first, *rest = turn("claude")
        self.script(agent_id, {"sleep": 0.3}, *asks, {"big": 300_000}, first, gets, gets, *rest)
        await self.hub.start_agent(agent_id)
        await self.comes(lambda: (self.state(agent_id), set(self.deliveries(agent_id)), self.said(agent_id)), ("idle", {"delivered"}, ["Done."]))

    async def test_c9_nobody_takes_the_answer(self):
        question = {"send": {"type": "control_request", "request_id": "req_1", "request": {"subtype": "elicitation"}}}
        text = "\N{GRINNING FACE}" * 20_000  # more than fits on the way to a program that does not read
        with self.subTest("a program that it has started holds on to its input"):
            agent_id = self.chat("claude")
            await self.begins(agent_id, {"sh": "exec 3<&0; sleep 8 <&3 >/dev/null 2>&1 &"}, {"sleep": 0.3}, question, {"sleep": 20})
            await self.says(agent_id, text)
            await self.comes(lambda: len(self.requests(agent_id)), 1)
            stop = asyncio.create_task(self.hub.stop_agent(agent_id))
            await self.comes(lambda: self.state(agent_id), "stopped")
            await stop
        with self.subTest("it goes away"), self.assertNoLogs("asyncio", "ERROR"):
            agent_id = self.chat("claude")
            await self.begins(agent_id, {"sleep": 0.3}, question, {"sleep": 0.3}, {"exit": 1})
            await self.says(agent_id, text)
            await self.comes(lambda: (self.state(agent_id), len(self.requests(agent_id))), ("stopped", 1))
            gc.collect()  # only then Python tells of a fault that nobody has looked at


if __name__ == "__main__":
    unittest.main()
