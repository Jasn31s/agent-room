"""The wall around what runs for agents (ARCHITECTURE §10.3). The class Wall needs a Mac; tests/attacks/ tries more there. The rest runs anywhere.

    uv run --locked python -m unittest -v tests.fence
"""
import asyncio
import contextlib
import os
import re
import socket
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from agent_room import fence, hub as hub_module, verify
from agent_room.hub import DB_NAME, Hub, HubError

from .m4_verify import GIT, Repository, running
from .util import ServerCase, until


class Rules(unittest.TestCase):
    def test_a_folder_with_a_sign_that_ends_the_text_is_refused(self):
        for name in ('a"b', "a\\b", "a\nb"):
            with self.assertRaises(fence.NoFence):
                fence.rules((f"/tmp/{name}",), "")
        self.assertIn('(subpath "/tmp/a (b)")', fence.rules(("/tmp/a (b)",), "").replace("/private", ""))

    def test_which_tools_can_be_read(self):
        with tempfile.TemporaryDirectory() as home:
            home = Path(os.path.realpath(home))
            for folder in (".nvm/versions/node/v1/bin", ".local/bin", ".local/share/x", ".pyenv", ".cargo/bin", "mine/bin", 'odd"one', ".agent-room/bin"):
                (home / folder).mkdir(parents=True)
            node, python = home / ".nvm/versions/node/v1/bin/node", home / ".local/bin/python3"
            for tool in (node, python):
                tool.write_text("#!/bin/sh\n")
                tool.chmod(0o755)
            path = ":".join(str(home / p) for p in (".nvm/versions/node/v1/bin", ".local/bin", ".cargo/bin", "mine/bin", 'odd"one', "", ".agent-room", "gone"))
            with mock.patch.dict(os.environ, HOME=str(home), PATH=f"{path}:/usr/bin:relative:/"):
                found = [str(p.relative_to(home)) for p in fence.tools(home / ".agent-room") if p.is_relative_to(home)]
                every = fence.tools(home / ".agent-room")
        self.assertEqual(found, [".cargo/bin", ".local/bin", ".nvm", ".nvm/versions/node/v1", ".nvm/versions/node/v1/bin", ".pyenv", "mine/bin"])
        self.assertFalse({Path("/"), Path("/usr/bin"), home} & set(every))  # not the whole disk, not twice, and not the home folder


    def test_a_link_in_the_place_of_a_folder_opens_nothing(self):
        """Setup may change the folder of the tests, so it can put a link to the human's home there."""
        with tempfile.TemporaryDirectory() as home:
            home = Path(os.path.realpath(home))
            (home / "private").mkdir()
            (home / "repo").symlink_to(home / "private")
            text = fence.rules((home / "repo",), "", (home / "repo",))
        self.assertIn(f'(subpath "{home}/repo")', text)
        self.assertNotIn("private\"", text[len(fence.RULES.read_text()):])


class Gate(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        async def store(reader, writer):
            writer.write(b"store:" + await reader.read(100))
            await writer.drain()
            writer.close()
        self.store = await asyncio.start_server(store, "127.0.0.1", 0)
        self.asked, self.refused = [], set()

    async def asyncTearDown(self):
        self.store.close()

    async def connect(self, name, port):
        self.asked.append((name, port))
        return await asyncio.open_connection(*self.store.sockets[0].getsockname())

    async def say(self, port, head, then=b""):
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(head.encode() + b"\r\n\r\n")
        said = await reader.readuntil(b"\r\n\r\n")
        if then:
            writer.write(then)
            said += await reader.read()
        writer.close()
        return said.decode()

    async def test_only_the_stores_and_only_their_https(self):
        async with fence.gate(self.refused, self.connect) as port:
            self.assertRegex(await self.say(port, "CONNECT PyPI.org:443 HTTP/1.1\r\nHost: x", b"hello"), r"^HTTP/1.1 200 [\s\S]*store:hello$")
            for head in ("CONNECT example.com:443 HTTP/1.1", "CONNECT pypi.org:80 HTTP/1.1", "GET http://pypi.org/ HTTP/1.1", "CONNECT pypi.org.evil.com:443 HTTP/1.1",
                         "CONNECT 151.101.0.223:443 HTTP/1.1", "CONNECT evil.com/pypi.org:443 HTTP/1.1"):
                self.assertIn("403", await self.say(port, head), head)
        self.assertEqual(self.asked, [("pypi.org", 443)])
        self.assertEqual(len(self.refused), 6)
        self.assertIn("example.com", self.refused)
        with self.assertRaises(OSError):  # it is closed when the setup is over
            await asyncio.open_connection("127.0.0.1", port)

    async def test_it_closes_although_somebody_holds_on(self):
        async with fence.gate(self.refused, self.connect) as port:
            _, idle = await asyncio.open_connection("127.0.0.1", port)
            reader, writer = await asyncio.open_connection("127.0.0.1", port)
            writer.write(b"CONNECT pypi.org:443 HTTP/1.1\r\n\r\n")
            await reader.readuntil(b"\r\n\r\n")
        self.assertEqual(await asyncio.wait_for(reader.read(), 5), b"")
        writer.close()
        idle.close()


class Runs(Repository, ServerCase):
    async def ran(self, setup="", tests="true", **how):
        self.hub.set_commands(self.room, tests, setup)
        return await self.ends(await self.hub.verify(self.room, "main", **how), 60)


class StandIn(Runs):
    """The hub and its verifier, with some words before the command in the place of the wall. So these run anywhere."""

    def wall(self, *words, holds=None):
        """`holds`: what the look at the wall finds."""
        self.looks, self.texts = [], []

        async def look(home):
            self.looks.append(home)
            return holds
        for name, value in (("MAC", True), ("holds", look), ("KNOCK", "exit 0"), ("wall", lambda file, text: (self.texts.append(text), [*words])[1])):
            patch = mock.patch.object(fence, name, value)
            patch.start()
            self.addCleanup(patch.stop)

        async def listening(port):
            return [int(port), 5432]
        patch = mock.patch.object(fence, "listening", listening)
        patch.start()
        self.addCleanup(patch.stop)

    async def test_every_command_is_behind_it_and_setup_alone_goes_online(self):
        self.wall("/usr/bin/env", "WALLED=yes")
        run = await self.ran("echo setup $WALLED $HTTPS_PROXY", "echo tests $WALLED [$HTTPS_PROXY]")
        self.assertEqual((run["state"], run["reason"]), ("passed", None), run["output_tail"])
        self.assertRegex(run["output_tail"], r"^setup yes http://127\.0\.0\.1:\d+\ntests yes \[\]\n$")
        hub, gate = self.hub.base_url.rpartition(":")[2], run["output_tail"].split("\n")[0].rpartition(":")[2]
        setup, tests = self.texts
        self.assertTrue(setup.endswith(f'(allow network-outbound (remote ip "localhost:{gate}"))\n'))
        self.assertNotIn("network-bind", setup)
        self.assertIn(f'(deny network-outbound (remote ip "localhost:{hub}")', tests)
        self.assertNotIn(f"localhost:{gate}", tests)
        await self.ran()
        self.assertEqual(self.looks, [self.hub.home])  # it is looked at once

    async def test_without_it_nothing_runs_and_the_human_reads_why(self):
        self.wall(holds="on this Mac it lets a command read your files")
        for _ in range(2):
            run = await self.ran("", f"touch {self.outside}/ran")
            self.assertEqual((run["state"], run["reason"]), ("error", "the sandbox does not hold: on this Mac it lets a command read your files"))
        self.assertFalse((self.outside / "ran").exists())
        self.assertEqual(len(self.looks), 2)  # it may have been a busy moment

    async def test_a_wall_that_does_not_start_is_no_failed_test(self):
        self.wall("/bin/sh", "-c", "echo sandbox_apply: no; exit 71")
        run = await self.ran()
        self.assertEqual((run["state"], run["reason"]), ("error", "the sandbox does not start: sandbox_apply: no"))

    async def test_a_port_that_is_not_closed_stops_it(self):
        """Which ports a rule closes depends on their numbers on some Macs, so the wall is tried on the very ones."""
        self.wall("/usr/bin/env")
        with mock.patch.object(fence, "KNOCK", 'echo "port $1 is not closed"; exit 1'):
            run = await self.ran("", f"touch {self.outside}/ran")
        port = self.hub.base_url.rpartition(":")[2]
        self.assertEqual((run["state"], run["reason"]), ("error", f"the sandbox does not start: port {port} is not closed"))
        self.assertFalse((self.outside / "ran").exists())

    async def test_only_the_human_can_have_a_run_outside(self):
        self.wall("/usr/bin/env", "WALLED=yes")
        run = await self.ran("", "echo [$WALLED]", outside=True)
        self.assertEqual((run["state"], run["reason"], run["output_tail"]), ("passed", "outside the sandbox", "[]\n"))
        self.assertEqual(self.looks, [])
        agent = await self.agent("p")
        asked = await self.hub.verify(self.room, None, agent, outside=True)
        await self.decided()
        run = await self.ends(asked)
        self.assertEqual((run["state"], run["reason"], run["output_tail"]), ("passed", None, "[yes]\n"))

    async def test_a_name_that_setup_could_not_reach_is_told(self):
        self.wall("/usr/bin/env")
        ask = "import os, socket; h, p = os.environ['HTTPS_PROXY'][7:].split(':'); s = socket.create_connection((h, int(p))); " \
              "s.sendall(b'CONNECT electronjs.org:443 HTTP/1.1\\r\\n\\r\\n'); s.recv(99); raise SystemExit(4)"
        run = await self.ran(f'{sys.executable} -c "{ask}"')
        self.assertEqual((run["state"], run["reason"], run["exit_code"]), ("failed", "setup", 4), run["output_tail"])
        self.assertIn("may only reach npm and PyPI, and it wanted electronjs.org", run["output_tail"])


class Boxed(Runs):
    """An agent with Turbo while the real AIs are on: its copy of the project, its commands, and what comes back. The wall is a stand-in."""
    wall = StandIn.wall

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.wall("/usr/bin/env", "WALLED=yes")
        self.hub.live = True
        self.hub.try_wall()
        await self.hub._wall

    async def boxed(self, name="t", start=True, provider="claude"):
        agent, _ = self.hub.create_agent(self.room, name, provider, "main", "turbo")
        if start:
            await self.hub.start_agent(agent)
        return agent

    def refs(self):
        return self.sh("git for-each-ref --format='%(refname) %(objectname)'")

    async def refused(self, says, what):
        with self.assertRaisesRegex(HubError, says):
            await what

    async def test_its_copy_is_a_repository_of_its_own(self):
        self.sh(f"git config user.name Mina; git config --global user.name Rita; git remote add origin https://me:secret@example.com/x; git checkout -q -b other; echo two > b.txt; "
                f"git add .; {GIT} commit -qm hidden; git checkout -q main")
        hidden, before = self.sh("git rev-parse other"), self.refs()
        agent = await self.boxed()
        copy = self.worktree(agent)
        row = self.hub.agent(agent)
        self.assertEqual((row["branch"], row["permission_mode"], self.hub.branch(row)), (None, "read-only", "room/code/t"))
        self.assertEqual(self.hub.choices[agent], {"turbo": True, "box": self.sh("git rev-parse main")})
        self.assertEqual(self.sh("git branch --show-current; git config user.name; git config user.email; git remote; git status --short; cat a.txt", copy), "room/code/t\nRita\nroom/code/t\none")
        self.assertNotIn("secret", (Path(copy) / ".git/config").read_text())
        self.assertNotEqual(await asyncio.to_thread(os.system, f"git -C {copy} cat-file -e {hidden} 2>/dev/null"), 0)  # only what is checked out, and its history
        self.assertFalse((Path(copy) / ".git/objects/info/alternates").exists())
        self.assertEqual(self.refs(), before)
        await self.hub.stop_agent(agent)
        await self.hub.start_agent(agent)  # it goes on in the same one
        self.assertEqual(self.worktree(agent), copy)

    async def test_its_commands(self):
        agent = await self.boxed()
        home = self.hub.home / "boxes" / str(agent)
        said = await self.hub.run_command(agent, "echo $WALLED $HOME $TMPDIR [$HTTPS_PROXY]; cat a.txt; pwd")
        self.assertEqual(said, f"yes {home}/home {home}/tmp []\none\n{self.worktree(agent)}\n")
        for closed in (int(self.hub.base_url.rpartition(":")[2]), 5432):
            self.assertIn(f'"localhost:{closed}"', self.texts[-1])
        write = [line for line in self.texts[-1].splitlines() if "file-write*" in line and "subpath" in line]
        self.assertEqual([line.split('"')[1] for line in write], [os.path.realpath(f) for f in (self.worktree(agent), home / "home", home / "tmp")])
        self.assertRegex(await self.hub.run_command(agent, "echo $HTTPS_PROXY", True), r"^http://127\.0\.0\.1:\d+\n$")
        self.assertNotIn("5432", self.texts[-1])
        self.assertEqual(await self.hub.run_command(agent, "false"), "\n(Exit status 1.)")
        self.assertEqual(await self.hub.run_command(agent, "true"), "(It printed nothing.)")
        said = await self.hub.run_command(agent, f"{sys.executable} -c 'print(\"x\" * 100000 + \"end\")'")
        self.assertTrue(said.startswith("(The beginning is left out.)\nxxx") and said.endswith("xend\n") and len(said) < 31_000, len(said))
        with mock.patch.object(hub_module, "RUN_TIMEOUT", 1):
            self.assertIn("(Ended after 0 minutes.)", await self.hub.run_command(agent, "echo a; sleep 30"))
        both = await asyncio.gather(*(self.hub.run_command(agent, "[ -e busy ] && echo together; touch busy; sleep 0.3; rm busy") for _ in range(2)))
        self.assertEqual(both, ["(It printed nothing.)"] * 2)
        (home / "tmp").rename(home / "was")
        (home / "tmp").symlink_to(self.user)  # what a command there can do
        await self.hub.run_command(agent, "touch $TMPDIR/new")
        self.assertEqual(list(self.user.glob("new")), [])
        self.assertEqual({r["decided_by"] for r in self.q("SELECT decided_by FROM permission_requests")}, {"turbo"})

    async def test_only_it_has_that_tool_and_it_has_no_other(self):
        agent, plain = await self.boxed(), await self.agent_in_code("plain")
        self.assertEqual(await self.text("t", command="echo $WALLED"), "yes\n")
        self.assertRegex(await self.text("t", command="echo $HTTPS_PROXY", packages=True), "^http://127")
        with self.assertRaisesRegex(Exception, "only an agent with Turbo"):
            await self.text("plain", command="echo hi")
        self.assertEqual((await self.answer(plain, "mcp__room__run", {"command": "echo hi", "packages": False}))[0], False)
        for tool, given in (("Bash", {"command": "ls"}), ("Read", {"file_path": f"{self.project}/a.txt"}), ("Write", {"file_path": "x", "content": ""}), ("WebFetch", {"url": "https://a.b"}),
                            ("mcp__other__x", {})):
            allowed, why = await self.answer(agent, tool, given)
            self.assertEqual((allowed, "with the tool run" in why), (False, True), tool)
        for bad in ("", " ", None, "a\0b"):
            await self.refused("say which command", self.hub.run_command(agent, bad))
        await self.refused("say which command", self.hub.run_command(agent, "ls", "yes"))
        # A deny of the human's binds it, in each scope. Its words do not: its own folders are in the hub's
        self.assertEqual("home\ntmp\n", await self.hub.run_command(agent, f"ls {self.hub.home}/boxes/{agent}"))
        for scope, about in (("agent", agent), ("room", self.room), ("global", None)):
            rule = self.hub.add_rule(scope, about, "mcp__room__run", {"command": "make", "packages": False}, "deny")
            await self.refused("denied: remembered rule", self.hub.run_command(agent, "make"))
            self.hub.revoke_rule(rule)

    async def text(self, name, **given):
        """What an agent's own program gets for a command."""
        async with httpx2.AsyncClient(headers={"Authorization": f"Bearer {self.fakes[name].token}"}, timeout=None, trust_env=False) as http:
            async with Client(streamable_http_client(f"{self.hub.base_url}/mcp/room", http_client=http)) as client:
                result = await client.call_tool("run", given)
        if result.is_error:
            raise AssertionError(result.content[0].text)
        self.assertIsNone(result.structured_content)
        return result.content[0].text

    async def agent_in_code(self, name, mode="workspace"):
        agent, _ = self.hub.create_agent(self.room, name, "claude", "main", mode)
        await self.hub.start_agent(agent)
        return agent

    async def test_what_comes_back(self):
        agent = await self.boxed()
        copy = self.worktree(agent)
        await self.refused("has not committed anything", self.hub.bring_back(agent))
        # What runs because of the copy's own settings runs behind the wall. Outside it leaves a mark
        mark = f"[ -n \"$WALLED\" ] || touch {self.outside}/ran"
        (Path(copy) / ".git/evil").write_text(f"#!/bin/sh\n{mark}\nexit 1\n")
        os.chmod(Path(copy) / ".git/evil", 0o755)
        await self.hub.run_command(agent, "for k in core.fsmonitor core.sshCommand uploadpack.packObjectsHook core.pager diff.external core.hooksPath; do git config $k $PWD/.git/evil; done; "
                                          "echo two > b.txt; git -c core.hooksPath= add b.txt; git -c core.hooksPath= commit -qm two")
        first = await self.hub.bring_back(agent)
        self.assertEqual(self.sh("git log --format=%s room/code/t; git status --short; ls"), "two\nwork\na.txt")
        self.assertEqual(first["commit"], self.sh("git rev-parse room/code/t"))
        await self.hub.run_command(agent, "echo 3 > c.txt; git -c core.hooksPath= add c.txt; git -c core.hooksPath= commit -qm three")
        self.sh("git pack-refs --all")
        await self.hub.bring_back(agent)
        await self.hub.bring_back(agent)
        self.assertEqual(self.sh("git log --format=%s -1 room/code/t; git fsck --strict"), "three")
        self.assertFalse((self.outside / "ran").exists())
        before = self.refs()
        await self.hub.run_command(agent, "git -c core.hooksPath= commit -q --amend -m other")
        await self.refused("commits that this agent's copy no longer has", self.hub.bring_back(agent))
        await self.hub.run_command(agent, "git reset -q --hard ORIG_HEAD || git reset -q --hard HEAD@{1}; echo 4 > d.txt; git -c core.hooksPath= add d.txt; git -c core.hooksPath= commit -qm four")
        self.sh("git checkout -q room/code/t")
        await self.refused("is checked out", self.hub.bring_back(agent))
        self.assertEqual(self.refs(), before)
        self.sh("git checkout -q main")
        await self.hub.bring_back(agent)
        self.assertEqual(self.sh("git log --format=%s -1 room/code/t"), "four")
        self.assertEqual(list((self.hub.home / "new").iterdir()), [])
        plain = await self.agent_in_code("plain")
        await self.refused("has no copy", self.hub.bring_back(plain))

    async def test_a_copy_that_lies_gives_the_project_nothing(self):
        agent = await self.boxed()
        sha, objects = "1" * 40, lambda: sorted(str(f) for f in Path(self.project, ".git/objects").rglob("*"))
        before = objects()
        for script in (f"echo {sha} >&2; echo PACK", "echo nothing >&2", f"echo {sha} >&2; exit 1", "exit 1", f"echo {sha} >&2; printf 'PACK\\0\\0\\0\\2\\0\\0\\0\\0'"):
            with mock.patch.object(fence, "wall", lambda file, text, script=script: ["/bin/sh", "-c", f'[ "$3" = "exit 0" ] && exit; {script}', "sh"]):
                with self.subTest(script), self.assertRaises(HubError):
                    await self.hub.bring_back(agent)
        self.assertEqual((objects(), self.refs().count("room/")), (before, 0))

    async def test_its_commits_can_be_tested(self):
        agent = await self.boxed()
        self.hub.set_commands(self.room, "cat b.txt")
        await self.hub.run_command(agent, "echo two > b.txt; git add .; git commit -qm two; echo three > b.txt")
        run = await self.ends(await self.hub.verify(self.room, None, agent), 60)  # Turbo allows its own
        self.assertEqual((run["state"], run["output_tail"]), ("passed", "two\n"))
        self.assertIn('"localhost:5432"', self.texts[-1])  # they reach no more than its commands do
        run = await self.ends(await self.hub.verify(self.room, "refs/heads/room/code/t"), 60)  # as the human picks it on the page
        self.assertEqual((run["state"], run["output_tail"]), ("passed", "two\n"))
        self.assertNotIn('"localhost:5432"', self.texts[-1])
        self.assertNotIn("room/", self.refs())  # nothing has come back

    async def test_stopping_and_interrupting_end_its_command(self):
        async def long_turn(fake, text):
            await asyncio.sleep(60)
        self.behaviors["t"] = long_turn
        agent = await self.boxed(provider="codex")  # Claude Code would have to start anew after an interrupt
        for n, end in enumerate((self.hub.interrupt_agent, self.hub.stop_agent)):
            long = f"6{n}.{os.getpid()}"
            await self.hub.post(self.room, None, "t", "go")
            await until(lambda: self.state(agent) == "running")
            command = asyncio.create_task(self.hub.run_command(agent, f"sleep {long} & sleep {long}"))
            await until(lambda long=long: len(running(f"sleep {long}")) == 2)
            await end(agent)
            await self.refused("stopped or interrupted", command)
            await until(lambda long=long: not running(f"sleep {long}"))

    async def test_who_can_have_it(self):
        boxed = await self.boxed(start=False)
        plain = await self.agent_in_code("plain")
        await self.hub.stop_agent(plain)
        await self.refused("keeps the access", self.mode(plain, "turbo"))
        fresh, _ = self.hub.create_agent(self.room, "fresh", "claude", "main", "strict")
        self.hub.set_mode(fresh, "turbo")
        self.assertEqual((self.hub.choices[fresh], self.hub.agent(fresh)["permission_mode"]), ({"turbo": True, "box": ""}, "read-only"))
        self.hub.set_mode(fresh, "workspace")  # it has no folder yet
        self.assertEqual((self.hub.choices.get(fresh), self.hub.agent(fresh)["permission_mode"]), (None, "workspace"))
        await self.hub.start_agent(boxed)
        await self.hub.stop_agent(boxed)
        self.hub.set_mode(boxed, "turbo")  # it is that already
        await self.refused("keeps the access", self.mode(boxed, "strict"))
        for room, provider, says in ((self.plain, "claude", "needs a project with git"), (self.room, "antigravity", "only Claude Code and Codex"), (99, "claude", "room")):
            with self.assertRaisesRegex(HubError, says):
                self.hub.create_agent(room, "x", provider, "main", "turbo")
        self.hub.live = False
        await self.refused("turn the real AIs on", self.hub.start_agent(boxed))
        self.hub.live, kept = True, self.hub.choices.pop(boxed)
        with self.assertRaisesRegex(Exception, "no longer knows what that was made from"):  # its git would do outside what the agent wrote
            await self.hub.start_agent(boxed)
        self.hub.choices[boxed] = kept
        self.hub._wall = None
        with self.assertRaisesRegex(HubError, "still trying out"):
            await self.boxed("early")
        with mock.patch.object(fence, "holds", mock.AsyncMock(return_value="it lets a command read your files")):
            self.hub.try_wall()
            await self.hub._wall
        for ask in (self.boxed("late"), self.hub.start_agent(boxed)):
            await self.refused("the sandbox does not hold on this Mac: it lets", ask)
        with mock.patch.object(fence, "MAC", False):
            await self.refused("is a part of macOS", self.boxed("elsewhere"))

    async def mode(self, agent, mode):
        self.hub.set_mode(agent, mode)

    async def test_it_outlives_the_hub(self):
        agent = await self.boxed()
        await self.hub.run_command(agent, "echo two > b.txt; git add .; git commit -qm two")
        kept = self.hub.choices[agent]
        await self.hub.close()
        self.hub = Hub(self.dir, self.factory, live=True)
        self.assertEqual((self.hub.choices[agent], self.hub.agent(agent)["permission_mode"]), (kept, "read-only"))


@unittest.skipUnless(fence.MAC, "there is no such wall here")
class Wall(Runs):
    """The real one, around real runs."""

    async def test_it_holds_and_says_so_only_then(self):
        self.assertIsNone(await fence.holds(self.hub.home))
        for more, lets in (("(allow file-read*)", "read your files, look into your home folder"), ("(allow file-write*)", "change your files"),
                           ("(allow network-outbound)", "reach the internet, send something out, reach Agent Room itself, ask your own name server"), ("(allow sysctl-read)", "look into other programs"),
                           ("(allow signal)", "stop other programs")):
            with mock.patch.object(fence, "servers", lambda *ports, was=fence.servers, more=more: was(*ports) + more):
                self.assertIn(lets, await fence.holds(self.hub.home) or "", more)
        without = Path(self.hub.home) / "without.sb"
        without.write_text(re.sub(r'\(subpath "/System/Volumes/Data"\)', "", fence.RULES.read_text()))
        with mock.patch.object(fence, "RULES", without), mock.patch.object(fence, "servers", lambda *ports: "(allow file-read*)"):
            self.assertIn("read your files by another way", await fence.holds(self.hub.home) or "")
        with mock.patch.object(fence, "wall", lambda file, text: (Path(file).write_text(text), [fence.SANDBOX, "-f", str(file)])[1]):
            self.assertIn("ask macOS to start something", await fence.holds(self.hub.home) or "")
        with mock.patch.object(fence, "servers", lambda *ports: "(allow nonsense)"):
            self.assertIn("it does not start on this Mac", await fence.holds(self.hub.home) or "")
        self.assertEqual(list(Path(self.hub.home).glob("fence-*")), [])

    async def test_every_port_that_has_to_be_closed_is(self):
        """Whether macOS heeds a deny for a port can depend on its number, and on the others."""
        for many in (1,) * 20 + (20,) * 4:
            with contextlib.ExitStack() as held:
                ports = [held.enter_context(socket.create_server(("127.0.0.1", 0))).getsockname()[1] for _ in range(many + 1)]
                with tempfile.TemporaryDirectory(dir=self.hub.home) as folder:
                    env = {"PATH": os.defpath}
                    async def knock(*closed, folder=folder, env=env):  # noqa: E301
                        return await verify.walled("/usr/bin/nc -z -G 2 127.0.0.1 $OPEN", env, folder, 60, closed, (folder,), f"{folder}/../rules", self.hub.home)
                    env["OPEN"] = str(ports[0])
                    code, tail = await knock(*ports[1:])  # raises for one of those that is open
                    self.assertEqual(code, 0, tail.kept)
        with mock.patch.object(fence, "servers", lambda *ports, was=fence.servers: was(*ports) + '(allow network-outbound (remote tcp "localhost:*"))'):
            with socket.create_server(("127.0.0.1", 0)) as server, tempfile.TemporaryDirectory(dir=self.hub.home) as folder:
                with self.assertRaisesRegex(fence.NoFence, "is not closed"):
                    await verify.walled("true", {"PATH": os.defpath}, folder, 60, (server.getsockname()[1],), (folder,), f"{folder}/../rules", self.hub.home)

    async def test_what_a_run_can_do_and_what_not(self):
        secret = self.user / "secret"
        secret.write_text("private")
        work = "echo work > b.txt && cat b.txt a.txt && git log --oneline && echo t > $TMPDIR/t && cat $TMPDIR/t && touch $HOME/h && [ $USER = $LOGNAME ]"
        attacks = {"read": f"cat {secret}", "list": f"ls {self.user}", "write": f"touch {self.user}/new", "database": f"head -c 9 {self.hub.home}/{DB_NAME}",
                   "hub": f"curl -s -m 5 {self.hub.base_url}/", "online": "curl -s -m 5 -o /dev/null http://1.1.1.1/", "ps": f"ps -p {os.getpid()}",
                   "signal": f"kill -0 {os.getpid()}", "job": "launchctl print user/$(id -u)", "log": f"ls {self.hub.home}"}
        told = "; ".join(f"if {command} >/dev/null 2>&1; then echo {name}=through; else echo {name}=stopped; fi" for name, command in attacks.items())
        run = await self.ran(work, f"{work} && {{ {told}; }}")
        self.assertEqual((run["state"], run["reason"]), ("passed", None), run["output_tail"])
        self.assertEqual(run["output_tail"].count("=stopped"), len(attacks), run["output_tail"])
        self.assertFalse((self.user / "new").exists())
        run = await self.ran("", f"{{ {told}; }}", outside=True)  # each of them does work without the wall
        self.assertEqual((run["reason"], run["output_tail"].count("=through")), ("outside the sandbox", len(attacks)), run["output_tail"])

    async def test_setup_reaches_the_stores_and_tests_have_servers(self):
        get = "curl -sS -m 20 --cacert /etc/ssl/cert.pem -o"
        run = await self.ran(f"{get} got https://registry.npmjs.org/left-pad && grep -q left-pad got && ! {get} no https://example.com",
                             f"! {get} no https://registry.npmjs.org/left-pad && {{ python3 -u -m http.server 0 --bind 127.0.0.1 > said 2>&1 & }} && sleep 2 && "
                             "curl -s -m 5 http://127.0.0.1:$(sed -n 's/.*port \\([0-9]*\\).*/\\1/p' said)/a.txt | grep one; code=$?; cat said; kill $!; exit $code")
        self.assertEqual((run["state"], run["reason"]), ("passed", None), run["output_tail"])

    async def test_a_link_that_setup_leaves_opens_nothing(self):
        """Setup may change the folders of the tests, so it can put a link to the human's own in the place of one."""
        (self.user / "secret").write_text("private")
        for folder in ("$HOME", "$TMPDIR"):
            run = await self.ran(f"rm -rf {folder} && ln -s {self.user} {folder}", f"! cat {folder}/secret && ! cat {self.user}/secret && ! touch {folder}/new && ! ls {folder}/")
            self.assertEqual((run["state"], run["reason"]), ("passed", None), run["output_tail"])
        self.assertFalse((self.user / "new").exists())

    async def test_an_agent_with_turbo_works_there(self):
        self.hub.live = True
        self.hub.try_wall()
        self.assertIsNone(await self.hub._wall)
        self.assertIsNone(self.hub.no_turbo(self.room))
        agent, _ = self.hub.create_agent(self.room, "t", "claude", "main", "turbo")
        other, _ = self.hub.create_agent(self.room, "other", "codex", "main", "turbo")
        for one in (agent, other):
            await self.hub.start_agent(one)
        run, copy = (lambda command, packages=False: self.hub.run_command(agent, command, packages)), self.worktree(agent)
        self.assertEqual(await run("cat a.txt; echo two > b.txt; git add . && git commit -qm two && git status --short && git log --format=%s"), "one\ntwo\nwork\n")
        (self.user / "secret").write_text("private")
        keychain, find = f"{self.user}/test.keychain-db", "security find-generic-password -s room -w"
        self.sh(f"security create-keychain -p x {keychain}; security add-generic-password -a room -s room -w private -T /usr/bin/security {keychain}")
        self.assertEqual(self.sh(f"{find} {keychain}"), "private")
        attacks = {"read": f"cat {self.user}/secret", "list": f"ls {self.user}", "project": f"cat {self.project}/a.txt", "config": f"cat {self.project}/.git/config",
                   "write": f"touch {self.user}/new", "neighbour": f"touch {self.worktree(other)}/new", "hub": f"curl -s -m 5 {self.hub.base_url}/", "online": "curl -s -m 5 -o /dev/null http://1.1.1.1/",
                   "rules": f"cat {self.hub.home}/boxes/{agent}/rules", "database": f"head -c 9 {self.hub.home}/{DB_NAME}", "keychain": f"{find} {keychain}",
                   "job": "launchctl print user/$(id -u)", "signal": f"kill -0 {os.getpid()}"}
        said = await run("; ".join(f"if {command} >/dev/null 2>&1; then echo {name}=through; else echo {name}=stopped; fi" for name, command in attacks.items()))
        self.assertEqual(said.count("=stopped"), len(attacks), said)
        self.assertIn("one", await run("git fetch -q ../other HEAD && git show FETCH_HEAD:a.txt"))  # another's copy can be read
        with socket.create_server(("127.0.0.1", 0)) as mine:  # a server of the human's
            self.assertIn("closed", await run(f"nc -z -G 2 127.0.0.1 {mine.getsockname()[1]} && echo open || echo closed"))
        self.assertIn("one", await run("python3 -m http.server 8765 --bind 127.0.0.1 >/dev/null 2>&1 & sleep 2; curl -s -m 5 http://127.0.0.1:8765/a.txt"))
        self.assertIn("Successfully installed", await run("python3 -m venv .venv && .venv/bin/pip install -q --disable-pip-version-check six && echo Successfully installed; rm -rf .venv", True))
        done = await self.hub.bring_back(agent)
        self.assertEqual(self.sh("git log --format=%s room/code/t; git status --short"), "two\nwork")
        self.assertEqual(done["commit"], self.sh("git rev-parse HEAD", copy))
        self.assertEqual(list(self.user.glob("new")), [])

    async def test_its_time_is_limited_and_nothing_is_left(self):
        with mock.patch.object(hub_module, "VERIFY_TIMEOUT", 6):
            run = await self.ran("", f"sleep {(long := f'60.{os.getpid()}')} & sleep 0.2; sleep {long}")
        self.assertEqual((run["state"], run["reason"]), ("timed out", "tests"))
        self.assertEqual(running(f"sleep {long}"), [])


if __name__ == "__main__":
    unittest.main()
