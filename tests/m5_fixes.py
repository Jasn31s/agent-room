"""The M5 fixes: a test for each row of M5_FIXES_PLAN.md, named after it.

    uv run --locked python -m unittest -v tests.m5_fixes
    uv run --locked python -m unittest -v -k test_a6 tests.m5_fixes        # one row

The simulated programs do by themselves what the real ones did offline (tests/fakes/fake_claude.py, fake_codex.py). The scripts
here do not say how the hub is to start them or what it is to send. So a missing correction shows as the fault that it
corrects, and not as a chat that does not start.
"""
import asyncio
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agent_room.adapters import claude, codex
from agent_room.adapters.process import Child
from agent_room.hub import MODES, Hub, HubError
from agent_room.server import serve

from .m2_util import M2Case, write_scenario
from .util import until

READ_ONLY = {"type": "readOnly", "networkAccess": False}
WRITE = {"type": "workspaceWrite", "networkAccess": False, "writableRoots": [], "excludeTmpdirEnvVar": False, "excludeSlashTmp": False}
BOTH = ("claude", "codex")


def sh(command, cwd):
    env = {"PATH": os.environ["PATH"], "HOME": str(cwd), "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    return subprocess.run(["/bin/sh", "-ec", command], cwd=cwd, env=env, check=True, capture_output=True, text=True).stdout.strip()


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


class Fixes(M2Case):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.waits = claude.ClaudeAdapter.START_TIMEOUT
        for adapter in (claude.ClaudeAdapter, codex.CodexAdapter):
            self.patch(adapter, "START_TIMEOUT", 10)
            self.patch(adapter, "ACK_TIMEOUT", 0.5)
        self.patch(Child, "TERM_TIMEOUT", 1)
        outside = tempfile.TemporaryDirectory()  # a project inside the hub's home is refused
        self.addCleanup(outside.cleanup)
        self.outside = Path(os.path.realpath(outside.name))
        self.project = self.outside / "project"
        self.project.mkdir()
        (self.project / "README.md").write_text("demo\n")
        sh("git init -qb main; git add -A; git commit -qm first", self.project)
        self.room = self.hub.create_room("rows", str(self.project))
        self.own = {provider: Path(self.dir) / f"config-{provider}" for provider in BOTH}  # the user's account folders

    def patch(self, *what):
        patcher = mock.patch.object(*what)
        patcher.start()
        self.addCleanup(patcher.stop)

    def script(self, agent_id, *parts, **more):
        steps = [loose(step) for step in super().script(agent_id, *parts, **more)]
        write_scenario(self.home(agent_id), steps)
        return steps

    async def begins(self, agent_id, *parts, **more):
        """Stop the agent if it runs, and start it with another script."""
        await self.hub.stop_agent(agent_id)
        self.script(agent_id, *parts, **more)
        await self.hub.start_agent(agent_id)

    async def says(self, agent_id, text="Go on.", sender=None):
        return await self.hub.post(self.room, sender, [self.hub.agent(agent_id)["name"]], text)

    async def ends(self, agent_id, state="idle"):
        """Wait until the script is done and the agent is in that state."""
        await until(lambda: self.failures(agent_id) or (self.report(agent_id) or {}).get("done") == self.steps(agent_id)
                    and self.state(agent_id) == state)
        self.assertEqual(self.failures(agent_id), [])
        return self.report(agent_id)

    async def goes(self, agent_id, text="Go on."):
        """A turn, with a message of the human's."""
        await self.says(agent_id, text)
        return await self.ends(agent_id)

    def reason(self, agent_id):
        return self.hub.agent(agent_id)["state_reason"]

    def deliveries(self, agent_id):
        return [row[0] for row in self.q("SELECT state FROM deliveries WHERE agent_id=? ORDER BY message_id", agent_id)]

    # ---- B: every chat starts, and starts again --------------------------------------------------

    async def test_b1_the_hub_asks_first(self):
        self.assertEqual(self.waits, 60)
        agent_id = await self.launch("a", "claude", *turn("claude"))  # no message, and yet it has been checked
        self.assertEqual(self.state(agent_id), "idle")
        await self.goes(agent_id)
        self.patch(claude.ClaudeAdapter, "START_TIMEOUT", 1)
        other = {"no answer": ("the CLI reported no settings", {}), "version": ("mismatch in version", {"version": "2.1.357"}),
                 "mode": ("mismatch in permissionMode", {"reported_mode": "plan"}), "gate": ("mismatch in gate", {"gate_answer": "error"})}
        for what, (why, more) in other.items():
            with self.subTest(what):
                agent_id = await self.launch(what.replace(" ", "-"), "claude", start=False, **more)
                if not more:
                    write_scenario(self.home(agent_id), [{"argv": "*"}, {"wait": "eof"}])
                await self.says(agent_id)
                with self.assertRaisesRegex(HubError, why):
                    await self.hub.start_agent(agent_id)
                self.assertEqual((self.state(agent_id), self.deliveries(agent_id)), ("refused", ["queued"]))
                await self.begins(agent_id, *turn("claude"))
                await self.ends(agent_id)
                self.assertEqual(self.deliveries(agent_id), ["delivered"])

    async def test_b1_a_later_turn_in_another_mode_ends_the_chat(self):
        for mode, other in (("strict", "acceptEdits"), ("workspace", "default")):
            with self.subTest(mode):
                agent_id = await self.launch(mode, "claude", start=False, mode=mode)
                first, *rest = self.script(agent_id, *turn("claude"), {"other": None}, *turn("claude"), mode=mode)
                begins = next(step for step in rest if "each_turn" in step)
                rest[rest.index({"other": None})] = {"each_turn": {**begins["each_turn"], "permissionMode": other}}
                write_scenario(self.home(agent_id), [first, *rest])
                await self.hub.start_agent(agent_id)
                await self.says(agent_id)
                await until(lambda: self.said(agent_id) == ["Done."])
                self.assertEqual(self.state(agent_id), "idle")  # a turn in its own mode is none of that
                await self.says(agent_id)
                await until(lambda: self.state(agent_id) not in ("idle", "running", "stopping"))
                self.assertEqual((self.state(agent_id), self.reason(agent_id)),
                                 ("refused", "unsupervised action: the CLI reported another permission mode than at its start"))

    def said(self, agent_id):
        return [row[0] for row in self.q("SELECT body FROM messages WHERE sender_agent_id=? AND kind='chat' ORDER BY id", agent_id)]

    async def test_b2_all_of_the_sandbox_is_compared(self):
        for mode, good in (("strict", READ_ONLY), ("read-only", READ_ONLY), ("workspace", WRITE)):
            bad = {"network": good | {"networkAccess": True}, "folder": good | {"writableRoots": ["/"]}, "all": {"type": "dangerFullAccess"},
                   "new-field": good | {"somethingNew": True}, "word": {"read-only": "read-only"}.get(mode, "workspace-write"), "nothing": None}
            for what, sandbox in bad.items():
                with self.subTest(mode=mode, what=what):
                    with self.assertRaisesRegex(HubError, "mismatch in sandbox"):
                        await self.launch(f"{mode}-{what}", "codex", mode=mode, reported_sandbox=sandbox)
        for n, own in enumerate(("network_access = true", 'writable_roots = ["/"]', "exclude_tmpdir_env_var = true", "exclude_slash_tmp = true")):
            with self.subTest(own=own):  # what the user's own settings say does not count in a room
                (self.own["codex"] / "config.toml").write_text(f"[sandbox_workspace_write]\n{own}\n")
                try:
                    agent_id = await self.launch(f"own-{n}", "codex", mode="workspace", reported_sandbox="$sandbox")
                except HubError as e:
                    self.fail(f"a setting of the user's own counted: {e}")
                await self.begins(agent_id, *turn("codex"), reported_sandbox="$sandbox")
                await self.goes(agent_id)
                await self.begins(agent_id, reported_sandbox="$sandbox")  # nor when it goes on with a conversation
                self.assertEqual(self.state(agent_id), "idle")

    async def test_b3_the_versions_that_were_tried(self):
        self.assertEqual((claude.VERSION, codex.VERSION), ("2.1.358", "0.180.0"))
        for provider, other in (("claude", ("2.1.347", "2.1.359", "2.1.3580")), ("codex", ("0.177.4", "0.180.1", "0.180.0-alpha.1"))):
            for n, version in enumerate(other):
                with self.subTest(version), self.assertLogs("agent_room", "WARNING"):
                    with self.assertRaisesRegex(HubError, "mismatch in version"):
                        await self.launch(f"{provider}-{n}", provider, version=version)

    async def test_b4_a_chat_without_a_message_starts_again(self):
        for provider in BOTH:
            with self.subTest(provider):
                agent_id = await self.launch(provider, provider)
                self.assertIsNone(self.hub.agent(agent_id)["provider_session_id"])  # the program would not know it
                await self.begins(agent_id)
                await self.begins(agent_id, *turn(provider))
                await self.goes(agent_id)
                kept = self.hub.agent(agent_id)["provider_session_id"]
                self.assertTrue(kept)
                await self.reopen()
                await self.begins(agent_id, *turn(provider))
                await self.goes(agent_id)
                self.assertEqual((self.hub.agent(agent_id)["provider_session_id"], self.deliveries(agent_id)), (kept, ["delivered"] * 2))
                await self.hub.stop_agent(agent_id)

    async def reopen(self):
        await self.hub.close()
        self.server.should_exit = True
        await asyncio.wait_for(self.server_task, 10)
        self.hub = Hub(self.dir, self.make)
        self.server, self.server_task = await serve(self.hub)

    async def test_b4_a_conversation_that_is_gone(self):
        for provider, kept in (("claude", "projects"), ("codex", "sessions")):
            with self.subTest(provider):
                agent_id = await self.launch(provider, provider, *turn(provider))
                await self.goes(agent_id)
                shutil.rmtree(self.own[provider] / kept)
                with self.assertRaises(HubError):
                    await self.begins(agent_id, *turn(provider))
                await until(lambda: self.state(agent_id) == "stopped")
                self.assertEqual(self.reason(agent_id), "CLI exited: its earlier conversation is gone; the next start begins a new one")
                self.assertIsNone(self.hub.agent(agent_id)["provider_session_id"])
                await self.begins(agent_id, *turn(provider))
                await self.goes(agent_id)
                self.assertTrue(self.hub.agent(agent_id)["provider_session_id"])

    async def test_b5_a_long_conversation_goes_on(self):
        agent_id = await self.launch("a", "codex", *turn("codex"))
        await self.goes(agent_id)
        await self.hub.stop_agent(agent_id)
        steps = self.script(agent_id, *turn("codex"))
        write_scenario(self.home(agent_id), [{"history": 2 * Child.MAX_LINE}, *steps])
        self.patch(codex.CodexAdapter, "START_TIMEOUT", 2)
        try:
            await self.hub.start_agent(agent_id)
        except HubError as e:
            self.fail(f"its old turns came along, in a line that is too long: {e}")
        await self.goes(agent_id)


if __name__ == "__main__":
    unittest.main()
