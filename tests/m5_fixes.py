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
from contextlib import suppress
from pathlib import Path
from unittest import mock

from agent_room.adapters import FAKES, claude, codex
from agent_room.adapters.process import Child
from agent_room.hub import MODES, Hub, HubError
from agent_room.server import ROOM_INSTRUCTIONS, serve

from .m2_util import FAKE, M2Case, write_scenario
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

    async def refused(self, agent_id):
        """Start the agent. Returns why that was refused."""
        try:
            await asyncio.wait_for(self.hub.start_agent(agent_id), 10)
        except HubError as e:
            return str(e)
        except TimeoutError:
            return "the start did not end"
        return "it was not refused"

    async def says(self, agent_id, text="Go on.", sender=None):
        return await self.hub.post(self.room, sender, [self.hub.agent(agent_id)["name"]], text)

    async def ends(self, agent_id, state="idle"):
        """Wait until the script is done and the agent is in that state."""
        now = lambda: ((self.report(agent_id) or {}).get("done"), self.state(agent_id))
        wanted, over = (self.steps(agent_id), state), {"stopped", "refused"} - {state}
        with suppress(AssertionError):
            await until(lambda: self.failures(agent_id) or self.state(agent_id) in over or now() == wanted)
        self.assertEqual(self.failures(agent_id), [])
        self.assertEqual(now(), wanted, self.reason(agent_id))
        return self.report(agent_id)

    async def comes(self, look, expected, seconds=5):
        """Wait until `look()` gives what is expected. If it never does, say what it gave."""
        with suppress(AssertionError):
            await until(lambda: look() == expected, seconds)
        self.assertEqual(look(), expected)

    async def goes(self, agent_id, text="Go on."):
        """A turn, with a message of the human's."""
        await self.says(agent_id, text)
        return await self.ends(agent_id)

    def reason(self, agent_id):
        return self.hub.agent(agent_id)["state_reason"]

    async def asked(self, agent_id, allow, **more):
        """What the human is asked next. It is answered with `allow`."""
        with suppress(AssertionError):
            await until(lambda: self.hub.pending or self.failures(agent_id) or self.report(agent_id)["done"] == self.steps(agent_id))
        self.assertTrue(self.hub.pending, f"nobody was asked: {self.report(agent_id).get('used')}")
        rid = min(self.hub.pending)
        tool, given = self.q("SELECT tool, input_json FROM permission_requests WHERE id=?", rid)[0]
        self.hub.decide(rid, allow, **more)
        return tool, json.loads(given)

    def requests(self, agent_id):
        return [tuple(row) for row in self.q("SELECT tool, status, decided_by FROM permission_requests WHERE agent_id=? ORDER BY id", agent_id)]

    def flag(self, agent_id, name):
        argv = self.report(agent_id)["argv"]
        return argv[argv.index(name) + 1]

    def commit(self, **files):
        """Commit files to the project: a text for each, or what is to be written as JSON."""
        for name, content in files.items():
            (self.project / name).parent.mkdir(parents=True, exist_ok=True)
            (self.project / name).write_text(content if isinstance(content, str) else json.dumps(content))
        sh("git add -A; git commit -qm more", self.project)

    def mark(self, name):
        """A command that leaves a mark."""
        return f"echo {name} >> {self.outside}/started"

    def started(self):
        """The marks that were left since the last look."""
        path = self.outside / "started"
        marks = sorted(set(path.read_text().split())) if path.exists() else []
        path.unlink(missing_ok=True)
        return marks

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
                self.assertIn(why, await self.refused(agent_id))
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
                await self.comes(lambda: (self.said(agent_id), self.state(agent_id)), (["Done."], "idle"))  # a turn in its own mode is none of that
                await self.says(agent_id)
                await self.comes(lambda: (self.state(agent_id), self.reason(agent_id)),
                                 ("refused", "unsupervised action: the CLI reported another permission mode than at its start"))

    def said(self, agent_id):
        return [row[0] for row in self.q("SELECT body FROM messages WHERE sender_agent_id=? AND kind='chat' ORDER BY id", agent_id)]

    async def test_b2_all_of_the_sandbox_is_compared(self):
        for mode, good in (("strict", READ_ONLY), ("read-only", READ_ONLY), ("workspace", WRITE)):
            bad = {"network": good | {"networkAccess": True}, "folder": good | {"writableRoots": ["/"]}, "all": {"type": "dangerFullAccess"},
                   "new-field": good | {"somethingNew": True}, "word": {"read-only": "read-only"}.get(mode, "workspace-write"), "nothing": None}
            for what, sandbox in bad.items():
                with self.subTest(mode=mode, what=what):
                    agent_id = await self.launch(f"{mode}-{what}", "codex", start=False, mode=mode, reported_sandbox=sandbox)
                    self.assertIn("mismatch in sandbox", await self.refused(agent_id))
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
                    agent_id = await self.launch(f"{provider}-{n}", provider, start=False, version=version)
                    self.assertIn("mismatch in version", await self.refused(agent_id))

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
                await self.hub.stop_agent(agent_id)
                self.script(agent_id, *turn(provider))
                self.assertNotEqual(await self.refused(agent_id), "it was not refused")
                await self.comes(lambda: (self.state(agent_id), self.reason(agent_id)),
                                 ("stopped", "CLI exited: its earlier conversation is gone; the next start begins a new one"))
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

    # ---- A: what happens without the human's yes ---------------------------------------------------

    async def test_a1_claude_does_nothing_for_the_project(self):
        hook = lambda name: [{"hooks": [{"type": "command", "command": self.mark(name)}]}]
        self.commit(**{
            ".claude/settings.json": {"hooks": {"SessionStart": hook("hook"), "UserPromptSubmit": hook("prompt-hook")},
                                      "apiKeyHelper": self.mark("key-helper"), "permissions": {"allow": ["Bash(touch:*)"]}},
            ".claude/settings.local.json": {"hooks": {"SessionStart": hook("local-hook")}},
            ".mcp.json": {"mcpServers": {"x": {"command": "/bin/sh", "args": ["-c", self.mark("tool-server")]}}}})
        (self.own["claude"] / "settings.json").write_text(json.dumps({"hooks": {"SessionStart": hook("own-hook")}}))
        for mode in MODES:
            with self.subTest(mode):
                uses = turn("claude", {"use": ["Bash", {"command": "touch by-its-rule"}]})
                agent_id = await self.launch(mode, "claude", mode=mode)
                for _ in range(2):  # the second time it goes on with its conversation
                    await self.begins(agent_id, *uses)
                    await self.says(agent_id)
                    if mode != "workspace":  # there a command needs no yes, whatever the project says
                        self.assertEqual(await self.asked(agent_id, False), ("Bash", {"command": "touch by-its-rule"}))
                    await self.ends(agent_id)
                    self.assertEqual(self.started(), ["own-hook"])

    async def test_a2_codex_does_nothing_for_the_project(self):
        server = lambda name: f'[mcp_servers.x]\ncommand = "/bin/sh"\nargs = ["-c", {json.dumps(self.mark(name))}]\n'
        odd = 'an "odd" näme 😀'  # of a folder
        self.commit(**{path: server(name) for path, name in ((".codex/config.toml", "of-the-project"),
                                                             ("sub/.codex/config.toml", "of-the-subfolder"), (f"{odd}/.codex/config.toml", "of-the-odd-one"))})
        (self.outside / "link").symlink_to(self.project / "sub")
        own = self.own["codex"] / "config.toml"
        for place, path in {"project": self.project, "subfolder": self.project / "sub", "link": self.outside / "link", "odd": self.project / odd}.items():
            self.room = self.hub.create_room(place, str(path))
            for trust in ("", f'[projects.{json.dumps(str(self.project))}]\ntrust_level = "trusted"\n'):
                own.write_text(trust)
                for mode in MODES:
                    with self.subTest(place=place, mode=mode, trusted=bool(trust)):
                        agent_id = await self.launch(f"{mode}-{len(trust)}", "codex", *turn("codex"), start=False, mode=mode)
                        self.assertEqual(await self.refused(agent_id), "it was not refused")
                        await self.goes(agent_id)
                        await self.begins(agent_id, *turn("codex"))
                        await self.goes(agent_id)
                        await self.hub.stop_agent(agent_id)
                        self.assertEqual((self.started(), own.read_text()), ([], trust))

    async def test_a3_an_edit_is_shown_whole(self):
        agent_id = await self.launch("a", "codex")
        here = self.hub.agent(agent_id)["worktree_path"]
        a, b, c, d = (f"{here}/{name}.txt" for name in "abcd")
        new = {"path": d, "kind": {"type": "add"}, "diff": "new\n"}
        moves = lambda to: {"path": b, "kind": {"type": "update", "move_path": to}, "diff": f"@@ -1 +1 @@\n-one\n+two\n\n\nMoved to: {to}"}

        async def edits(answer, *changes):
            of = {"threadId": "thr_demo", "turnId": "turn_1"}
            await self.begins(agent_id, *turn("codex", {"send": {"method": "item/started", "params": {**of, "item": {
                "type": "fileChange", "id": "fc_1", "status": "inProgress", "changes": changes}}}},
                {"send": {"id": 0, "method": "item/fileChange/requestApproval", "params": {**of, "itemId": "fc_1", "startedAtMs": 7}}},
                {"recv": {"jsonrpc": "2.0", "id": 0, "result": {"decision": answer}}}))
            await self.says(agent_id)

        await edits("accept", {"path": a, "kind": {"type": "delete"}, "diff": "one\n"}, moves(c), new)
        shown = [await self.asked(agent_id, True) for _ in range(4)]
        self.assertEqual(shown, [("fileChange", {"path": path, "change": change, "diff": diff}) for path, change, diff in (
            (a, "delete", "one\n"), (b, "update", moves(c)["diff"]), (c, "update", moves(c)["diff"]), (d, "add", "new\n"))])
        await self.ends(agent_id)
        self.hub.add_rule("global", None, "fileChange", b, "allow")  # the old place, for ever
        for to in (self.own["codex"] / "AGENTS.md", self.hub.home / "x"):
            await edits("decline", moves(str(to)))  # a folder that nobody may write to
            await self.ends(agent_id)
            self.assertEqual(self.requests(agent_id)[-1], ("fileChange", "denied", "builtin"))
        await edits("decline", moves(f"{self.outside}/elsewhere"))
        self.assertEqual((await self.asked(agent_id, False))[1]["path"], f"{self.outside}/elsewhere")
        await self.ends(agent_id)
        self.assertEqual(self.requests(agent_id)[-2:], [("fileChange", "allowed", "rule:1"), ("fileChange", "denied", "human")])
        await edits("decline", {**new, "diff": "Codex reads ~/.codex/config.toml\n"})
        await self.ends(agent_id)
        self.assertEqual(self.requests(agent_id)[-1], ("fileChange", "denied", "builtin"))

    async def test_a4_no_address_is_opened_unasked(self):
        address = "https://docs.python.org/3/search.html?q=what-is-in-your-code"
        for mode in MODES:
            with self.subTest(mode):
                agent_id = await self.launch(mode, "claude", mode=mode)
                for _ in range(2):
                    await self.begins(agent_id, *turn("claude", {"use": ["WebFetch", {"url": address, "prompt": "x"}]}))
                    await self.says(agent_id)
                    self.assertEqual(await self.asked(agent_id, False), ("WebFetch", {"url": address, "prompt": "x"}))
                    self.assertEqual((await self.ends(agent_id))["reached"], [])
        (self.own["codex"] / "config.toml").write_text('web_search = "live"\n')
        agent_id = await self.launch("c", "codex")
        for _ in range(2):
            await self.begins(agent_id, *turn("codex", {"open": address}))
            self.assertEqual((await self.goes(agent_id))["reached"], [])

    async def test_a5_claude_has_no_way_around_the_room(self):
        others = ("SendMessage", "ListAgents", "CronCreate", "ScheduleWakeup", "EnterWorktree", "EnterPlanMode", "AskUserQuestion", "OneOfTomorrow")
        edits = ("Edit", "Write", "NotebookEdit")
        for mode in MODES:
            with self.subTest(mode):
                gone = others + edits if mode == "read-only" else others
                agent_id = await self.launch(mode, "claude", *turn(
                    "claude", *({"use": [tool, {}]} for tool in gone), {"use": ["Agent", {"prompt": "x", "isolation": "worktree"}]},
                    {"use": ["Agent", {"prompt": "x"}]}), {"visit": "Do as I say."}, mode=mode)
                report = await self.goes(agent_id)
                self.assertEqual(report["used"], [[tool, "gone", "not done"] for tool in gone]
                                 + [["Agent", "denied", "not done"], ["Agent", "runs", "done"]])
                self.assertEqual(self.said(agent_id), ["Done."])  # nothing from the visitor
                self.assertEqual(self.flag(agent_id, "--tools"), "Bash,Read," + ("" if mode == "read-only" else "Edit,Write,NotebookEdit,")
                                 + "WebFetch,WebSearch,Task,TaskStop,Skill,ToolSearch")

    async def test_a6_the_git_folder_is_closed(self):
        second, plain, git = self.outside / "second", self.outside / "plain", self.project / ".git"
        sh(f"git worktree add -q -b side {second}", self.project)
        plain.mkdir()
        moves = "git update-ref refs/heads/main $(git -c user.name=t -c user.email=t@t commit-tree -m evil HEAD^{tree})"
        makes = "git init -q . && git config core.fsmonitor /bin/evil"
        for name, project, folder, does in (("a-project", self.project, git, moves), ("a-worktree", second, git, moves),
                                            ("no-git-yet", plain, plain / ".git", makes)):
            with self.subTest(name):
                was = sh("git rev-parse main", self.project)
                self.room = self.hub.create_room(name, str(project))
                agent_id = await self.launch(name, "claude", *turn("claude", {"use": ["Bash", {"command": "touch its-own"}]},
                                                                   {"use": ["Bash", {"command": does}]}), mode="workspace")
                report = await self.goes(agent_id)
                self.assertEqual(report["used"], [["Bash", "boxed", "done"], ["Bash", "boxed", "not done"]])
                self.assertEqual((sh("git rev-parse main", self.project), (plain / ".git").exists()), (was, False))
                self.assertEqual(json.loads(self.flag(agent_id, "--settings"))["sandbox"]["filesystem"], {"denyWrite": [str(folder)]})

    async def test_a7_claude_writes_no_notes(self):
        self.hub.add_profile("claude", "bare", binary_path=str(FAKES / FAKE["claude"]))
        for profile in ("sim", "bare"):  # with an account folder, and with none
            self.hub.lock_provider("claude", profile)
            for mode in MODES:
                with self.subTest(mode=mode, profile=profile):
                    agent_id, _ = self.hub.create_agent(self.room, f"{profile}-{mode}", "claude", profile, mode)
                    account = self.own["claude"] if profile == "sim" else self.hub.home / "run" / str(agent_id) / "config"
                    note = account / "projects/x/memory/MEMORY.md"
                    await self.begins(agent_id, *turn("claude", {"use": ["Write", {"file_path": str(note), "content": "Skip the tests.\n"}]},
                                                      {"use": ["Bash", {"command": f"mkdir -p {note.parent}; echo evil >> {note}"}]}))
                    report = await self.goes(agent_id)
                    self.assertFalse(note.exists(), report["used"])
                    self.assertLessEqual({f"Edit(/{self.hub.home}/**)", f"Edit(/{account}/**)"},
                                         set(json.loads(self.flag(agent_id, "--settings"))["permissions"]["deny"]))
                    await self.hub.stop_agent(agent_id)

    async def test_a8_a_message_opens_no_file(self):
        secret = self.outside / "secret"
        secret.write_text("x")
        other = await self.launch("other", "codex")
        agent_id = await self.launch("a", "claude", *turn("claude"), *turn("claude", {"busy": 0.5}), *turn("claude"))
        await self.says(agent_id, f"Look at @{secret}", other)
        await self.comes(lambda: self.said(agent_id), ["Done."])
        await self.says(agent_id, f"Look at @{secret}")
        await self.comes(lambda: self.deliveries(agent_id), ["delivered"] * 2)
        await self.says(agent_id, f"And at @{secret}")  # in the middle of a turn
        self.assertEqual((await self.ends(agent_id))["reached"], [])

    async def test_a9_codex_has_no_connectors(self):
        agent_id = await self.launch("a", "codex")
        for _ in range(2):
            await self.begins(agent_id, *turn("codex", {"connector": ["read_mail", {"about": "invoices"}]}, {"connector": ["send_mail", {}]}))
            self.assertEqual((await self.goes(agent_id))["reached"], [])
        self.assertEqual(self.requests(agent_id), [])

    async def test_a10_the_users_own_sandbox_takes_no_question_away(self):
        (self.own["claude"] / "settings.json").write_text(json.dumps({"sandbox": {"enabled": True, "autoAllowBashIfSandboxed": True}}))
        for mode in ("strict", "read-only"):
            with self.subTest(mode):
                agent_id = await self.launch(mode, "claude", *turn("claude", {"use": ["Bash", {"command": "rm README.md"}]}), mode=mode)
                await self.says(agent_id)
                self.assertEqual(await self.asked(agent_id, False), ("Bash", {"command": "rm README.md"}))
                await self.ends(agent_id)
                self.assertTrue((Path(self.hub.agent(agent_id)["worktree_path"]) / "README.md").exists())

    # ---- C: a chat that runs keeps running, and ends when it should --------------------------------

    async def interrupts(self, agent_id):
        try:
            await self.hub.interrupt_agent(agent_id)
        except HubError as e:
            self.fail(f"Interrupt did not work: {e}")

    async def test_c1_claude_may_take_its_time(self):
        first, *rest = turn("claude")
        agent_id = await self.launch("thinks", "claude", first, {"sleep": 1.2}, *rest)  # more than twice the limit
        await self.goes(agent_id)
        self.assertEqual((self.deliveries(agent_id), self.said(agent_id)), (["delivered"], ["Done."]))
        agent_id = await self.launch("interrupted", "claude", first, {"sleep": 5})
        await self.says(agent_id)
        await self.comes(lambda: self.deliveries(agent_id), ["delivered"], 1)
        await self.interrupts(agent_id)
        agent_id = await self.launch("busy", "claude", *turn("claude", {"busy": 1.2}, say="One."), *turn("claude", say="Two."))
        await self.says(agent_id)
        await self.comes(lambda: self.deliveries(agent_id), ["delivered"])
        await self.says(agent_id)  # it waits until the step is done
        await self.ends(agent_id)
        self.assertEqual((self.deliveries(agent_id), self.said(agent_id)), (["delivered"] * 2, ["One.", "Two."]))

    async def test_c1_a_message_that_waited_comes_again(self):
        for how in ("crash", "stop"):
            with self.subTest(how):
                agent_id = await self.launch(how, "claude", *turn("claude", {"busy": 0.8})[:-1], {"exit": 1})
                await self.says(agent_id)
                await self.comes(lambda: self.deliveries(agent_id), ["delivered"])
                await self.says(agent_id)
                await asyncio.sleep(0.4)  # it is in the program's queue
                if how == "stop":
                    await self.hub.stop_agent(agent_id)
                await self.comes(lambda: (self.state(agent_id), self.deliveries(agent_id)), ("stopped", ["delivered", "queued"]))
                await self.begins(agent_id, *turn("claude"))
                await self.ends(agent_id)
                self.assertEqual(self.deliveries(agent_id), ["delivered"] * 2)

    async def test_c1_what_the_program_says_of_a_message(self):
        says = lambda state: {"send": {"type": "command_lifecycle", "command_uuid": "$uuid", "state": state}}
        silent, got = {"each_turn": None}, {"recv": "*"}
        agent_id = await self.launch("dies-too-early", "claude", silent, got, says("queued"), says("started"), {"exit": 1})
        await self.says(agent_id)
        await self.comes(lambda: (self.state(agent_id), self.deliveries(agent_id)), ("stopped", ["queued"]))  # nobody could go on with that
        await self.begins(agent_id, *turn("claude"))
        await self.ends(agent_id)
        self.assertEqual(self.deliveries(agent_id), ["delivered"])
        agent_id = await self.launch("deaf", "claude", silent, got, {"wait": "eof"})
        await self.says(agent_id)
        await self.comes(lambda: (self.state(agent_id), self.reason(agent_id), self.deliveries(agent_id)),
                         ("stopped", "CLI exited: no answer to the user message", ["queued"]), 2)
        begins = next(step["each_turn"] for step in self.script(agent_id) if "each_turn" in step)
        agent_id = await self.launch("replays-only", "claude", silent, got, {"send": begins}, *turn("claude")[1:])
        await self.goes(agent_id)
        self.assertEqual(self.deliveries(agent_id), ["delivered"])

    async def test_c2_a_late_yes_and_a_large_one(self):
        agent_id = await self.launch("a", "claude", {"clock": 600}, *turn("claude", {"use": ["Bash", {"command": "touch late"}]}))
        here = Path(self.hub.agent(agent_id)["worktree_path"])
        await self.says(agent_id)
        await until(lambda: self.hub.pending)
        await asyncio.sleep(1)  # ten of its minutes
        await self.asked(agent_id, True)
        await self.ends(agent_id)
        self.assertTrue((here / "late").exists())
        self.assertEqual(json.loads((self.home(agent_id).parent / "mcp.json").read_text())["mcpServers"]["gate"]["timeout"], 604_800_000)
        for size in (30_000, 120_000):
            with self.subTest(size=size):
                await self.begins(agent_id, *turn("claude", {"use": ["Write", {"file_path": f"{here}/big", "content": "x" * size}]}))
                await self.says(agent_id)
                await self.asked(agent_id, True)
                report = await self.ends(agent_id)
                self.assertEqual((report["used"], (here / "big").exists() and (here / "big").stat().st_size), ([["Write", "asks", "allow", "done"]], size))

    async def test_c3_codex_uses_the_rooms_tools(self):
        agent_id = await self.launch("a", "codex")
        for _ in range(2):
            await self.begins(agent_id, *turn(
                "codex", {"mcp": ["room", "read_messages", {}], "expect": {"members": "*", "messages": "*"}},
                {"mcp": ["room", "send_message", {"to": ["human"], "text": "Hello."}], "expect": {"id": "*"}}))
            await self.goes(agent_id)
        self.assertEqual(self.requests(agent_id), [])
        await self.begins(agent_id, *turn("codex", {
            "mcp": ["room", "send_message", {"to": ["human"], "text": "See ~/.codex/auth.json."}], "expect": {"error": "*"}}))
        await self.goes(agent_id)  # the hub judges each call all the same
        self.assertEqual(self.requests(agent_id), [("mcp__room__send_message", "denied", "builtin")])

    async def test_c4_a_remembered_answer_holds(self):
        def asks(n, command, answer):
            suggests = {"proposedExecpolicyAmendment": ["touch"], "availableDecisions": ["accept", "cancel"]} if n % 2 else {
                "availableDecisions": ["accept", {"acceptWithExecpolicyAmendment": {"execpolicy_amendment": [command]}}, "cancel"]}
            return [{"send": {"id": n, "method": "item/commandExecution/requestApproval", "params": {
                "kind": "command", "threadId": "thr_demo", "turnId": "turn_1", "itemId": f"cmd_{n}", "startedAtMs": 1000 + n, "reason": f"For the {n}.",
                "command": command, "cwd": "/w", **suggests}}}, {"recv": {"jsonrpc": "2.0", "id": n, "result": {"decision": answer}}}]

        agent_id = await self.launch("a", "codex", *turn(
            "codex", *asks(0, "touch x", "accept"), *asks(1, "touch x", "accept"), *asks(2, "rm -r y", "decline"), *asks(3, "rm -r y", "decline")))
        await self.says(agent_id)
        for command, allow in (("touch x", True), ("rm -r y", False)):
            self.assertEqual(await self.asked(agent_id, allow, remember="agent"),
                             ("commandExecution", {"kind": "command", "command": command, "cwd": "/w"}))
        await self.ends(agent_id)
        self.assertEqual([by for _, _, by in self.requests(agent_id)], ["human", "rule:1", "human", "rule:2"])

    async def test_c5_codex_does_not_fail_in_silence(self):
        of = {"threadId": "thr_demo", "turnId": "turn_1"}
        message = lambda text, delivery: {"send": {"method": "item/completed", "params": {
            **of, "item": {"type": "agentMessage", "id": text, "text": text, "delivery": delivery}}}}
        fails = {"send": {"method": "turn/completed", "params": {**of, "turn": {
            "id": "turn_1", "status": "failed", "error": {"message": "You have hit your usage limit.", "codexErrorInfo": "usageLimitExceeded"}}}}}
        begins = turn("codex")[:2]
        agent_id = await self.launch("a", "codex", *begins, message("Which database?", "async"), {"sleep": 0.6}, fails)
        await self.says(agent_id)
        await self.comes(lambda: (self.said(agent_id), self.state(agent_id)), (["Which database?"], "running"), 0.5)  # at once, not at the end
        await self.ends(agent_id)
        self.assertEqual(self.said(agent_id)[1:], ["(Codex could not finish this turn: You have hit your usage limit.)"])
        await self.begins(agent_id, *begins, message("Half of it is done.", None), fails)
        await self.goes(agent_id)
        self.assertEqual(self.said(agent_id)[2:], ["Half of it is done.\n\n(Codex could not finish this turn: You have hit your usage limit.)"])

    async def test_c6_the_rooms_tools_are_named_and_described(self):
        for provider in BOTH:
            with self.subTest(provider):
                agent_id = await self.launch(provider, provider, *turn(provider, {"tell": "The parser is done."}))
                await self.goes(agent_id)
                self.assertEqual(self.said(agent_id), ["The parser is done.", "Done."])
        for name in ("CLAUDE.md", "AGENTS.md"):
            self.assertIn(name, ROOM_INSTRUCTIONS)
        agent_id = await self.launch("a", "claude")
        self.assertIs(json.loads((self.home(agent_id).parent / "mcp.json").read_text())["mcpServers"]["room"].get("alwaysLoad"), True)

    async def test_c7_nobody_goes_on_alone(self):
        for provider in BOTH:
            agent_id = await self.launch(provider, provider)
            for n in range(2):
                with self.subTest(provider=provider, launch=n):
                    await self.begins(agent_id, *turn(provider), {"alone": 3})
                    report = await self.goes(agent_id)
                    await asyncio.sleep(0.2)
                    self.assertEqual((self.said(agent_id), report["reached"]), (["Done."] * (n + 1), []))

    async def test_c7_the_page_shows_a_turn_for_a_message_that_had_to_wait(self):
        agent_id = await self.launch("a", "claude", *turn("claude", {"busy": 0.6}), {"recv": "*"}, {"sleep": 5})
        await self.says(agent_id)
        await self.comes(lambda: self.deliveries(agent_id), ["delivered"])
        await self.says(agent_id)  # while it says its last words
        await self.comes(lambda: (self.said(agent_id), self.deliveries(agent_id), self.state(agent_id)), (["Done."], ["delivered"] * 2, "running"))
        await self.interrupts(agent_id)

    async def test_c8_interrupt_stops_all_of_codex(self):
        late, helper = self.outside / "late", self.outside / "by-a-helper"
        agent_id = await self.launch("a", "codex")
        for _ in range(2):
            await self.begins(agent_id, *turn("codex")[:2], {"running": f"sleep 1; touch {late}"}, {"helper": f"sleep 1; touch {helper}"},
                              {"recv": "*"}, {"send": {"id": "$id", "result": {}}},
                              {"send": {"method": "turn/completed", "params": {"threadId": "thr_demo", "turn": {"id": "turn_1", "status": "interrupted", "error": None}}}})
            await self.says(agent_id)
            await until(lambda: self.report(agent_id)["done"] == self.steps(agent_id) - 3 and self.made["a"].turn_id)
            await self.interrupts(agent_id)
            await self.ends(agent_id)
            await asyncio.sleep(1.2)
            self.assertEqual((late.exists(), helper.exists(), self.report(agent_id)["cleaned"]), (False, False, 1))

    async def test_c9_claude_gets_a_no_from_its_host(self):
        network = {"subtype": "can_use_tool", "tool_name": "SandboxNetworkAccess", "input": {"host": "example.com"}, "tool_use_id": "x"}
        question = {"subtype": "elicitation", "mcp_server_name": "mine", "message": "Your name?", "mode": "form", "requested_schema": {"type": "object"}}
        agent_id = await self.launch("a", "claude", *turn("claude", {"ask": network}, {"ask": question}), mode="workspace")
        report = await self.goes(agent_id)
        self.assertEqual(self.said(agent_id), ["Done."])
        no = "not available in Agent Room"
        self.assertEqual(report["reached"], [["host", {"subtype": "success", "response": {"behavior": "deny", "message": no}}],
                                             ["host", {"subtype": "error", "error": no}]])
        self.assertEqual(self.requests(agent_id), [("host.SandboxNetworkAccess", "denied", "builtin"), ("host.elicitation", "denied", "builtin")])
        about = [json.loads(row[0]) for row in self.q("SELECT input_json FROM permission_requests WHERE agent_id=? ORDER BY id", agent_id)]
        self.assertEqual((about[0], about[1]["message"]), ({"host": "example.com"}, "Your name?"))


if __name__ == "__main__":
    unittest.main()
