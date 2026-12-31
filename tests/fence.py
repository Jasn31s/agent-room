"""The wall around what runs for agents (ARCHITECTURE §10.3). The class Wall needs a Mac; tests/attacks/ tries more there. The rest runs anywhere.

    uv run --locked python -m unittest -v tests.fence
"""
import asyncio
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agent_room import fence, hub as hub_module
from agent_room.hub import DB_NAME

from .m4_verify import Repository, running
from .util import ServerCase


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
        for name, value in (("MAC", True), ("holds", look), ("wall", lambda file, text: (self.texts.append(text), [*words])[1])):
            patch = mock.patch.object(fence, name, value)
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


@unittest.skipUnless(fence.MAC, "there is no such wall here")
class Wall(Runs):
    """The real one, around real runs."""

    async def test_it_holds_and_says_so_only_then(self):
        self.assertIsNone(await fence.holds(self.hub.home))
        for more, lets in (("(allow file-read*)", "read your files, look into your home folder"), ("(allow file-write*)", "change your files"),
                           ("(allow network-outbound)", "reach the internet, send something out, reach Agent Room itself"), ("(allow sysctl-read)", "look into other programs"),
                           ("(allow signal)", "stop other programs")):
            with mock.patch.object(fence, "servers", lambda port, was=fence.servers, more=more: was(port) + more):
                self.assertIn(lets, await fence.holds(self.hub.home), more)
        with mock.patch.object(fence, "wall", lambda file, text: (Path(file).write_text(text), [fence.SANDBOX, "-f", str(file)])[1]):
            self.assertIn("ask macOS to start something", await fence.holds(self.hub.home))
        with mock.patch.object(fence, "servers", lambda port: "(allow nonsense)"):
            self.assertIn("it does not start on this Mac", await fence.holds(self.hub.home))
        self.assertEqual(list(Path(self.hub.home).glob("fence-*")), [])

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
                             f"! {get} no https://registry.npmjs.org/left-pad && {{ python3 -m http.server 0 --bind 127.0.0.1 > said 2>&1 & }} && sleep 2 && "
                             "curl -s -m 5 http://127.0.0.1:$(sed -n 's/.*port \\([0-9]*\\).*/\\1/p' said)/a.txt | grep one; code=$?; cat said; kill $!; exit $code")
        self.assertEqual((run["state"], run["reason"]), ("passed", None), run["output_tail"])

    async def test_its_time_is_limited_and_nothing_is_left(self):
        with mock.patch.object(hub_module, "VERIFY_TIMEOUT", 6):
            run = await self.ran("", f"sleep {(long := f'60.{os.getpid()}')} & sleep 0.2; sleep {long}")
        self.assertEqual((run["state"], run["reason"]), ("timed out", "tests"))
        self.assertEqual(running(f"sleep {long}"), [])


if __name__ == "__main__":
    unittest.main()
