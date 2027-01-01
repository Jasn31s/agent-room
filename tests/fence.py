"""The wall around what runs for agents (ARCHITECTURE §10.3). The class Wall needs a Mac; tests/attacks/ tries more there. The rest runs anywhere.

    uv run --locked python -m unittest -v tests.fence
"""
import asyncio
import contextlib
import os
import re
import socket
import ssl
import subprocess
import sys
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from agent_room import adapters, fence, hub as hub_module, verify
from agent_room.adapters.codex import CodexAdapter
from agent_room.hub import DB_NAME, Hub, HubError

from .m4_verify import GIT, Repository, running
from .util import ServerCase, until


def hello(name):
    """What a program says first when it wants to talk to this server in secret."""
    there, here = ssl.MemoryBIO(), ssl.MemoryBIO()
    with contextlib.suppress(ssl.SSLWantReadError):
        ssl._create_unverified_context().wrap_bio(there, here, server_hostname=name).do_handshake()
    return here.read()


class Rules(unittest.IsolatedAsyncioTestCase):
    def test_a_folder_with_a_sign_that_ends_the_text_is_refused(self):
        for name in ('a"b', "a\\b", "a\nb"):
            with self.assertRaises(fence.NoFence):
                fence.rules((f"/tmp/{name}",), "")
        self.assertIn('(subpath "/tmp/a (b)")', fence.rules(("/tmp/a (b)",), "").replace("/private", ""))

    def test_which_tools_can_be_read(self):
        with tempfile.TemporaryDirectory() as home:
            home = Path(os.path.realpath(home))
            for folder in (".nvm/versions/node/v1/bin", ".local/bin", ".local/lib", ".local/share/x", ".pyenv", ".cargo/bin", "mine/bin", 'odd"one', ".agent-room/bin"):
                (home / folder).mkdir(parents=True)
            node, python = home / ".nvm/versions/node/v1/bin/node", home / ".local/bin/python3"
            for tool in (node, python):
                tool.write_text("#!/bin/sh\n")
                tool.chmod(0o755)
            path = ":".join(str(home / p) for p in (".nvm/versions/node/v1/bin", ".local/bin", ".cargo/bin", "mine/bin", 'odd"one', "", ".agent-room", "gone"))
            with mock.patch.dict(os.environ, HOME=str(home), PATH=f"{path}:/usr/bin:relative:/"):
                found = [str(p.relative_to(home)) for p in fence.tools(home / ".agent-room") if p.is_relative_to(home)]
                every = fence.tools(home / ".agent-room")
        self.assertEqual(found, [".cargo/bin", ".local/bin", ".local/lib", ".nvm", ".nvm/versions/node/v1", ".nvm/versions/node/v1/bin", ".pyenv", "mine/bin"])
        self.assertFalse({Path("/"), Path("/usr/bin"), home} & set(every))  # not the whole disk, not twice, and not the home folder

    def test_a_link_on_the_path_can_be_followed(self):
        """As fnm makes it. The rules open the real place, and a program asks for the one on the PATH."""
        with tempfile.TemporaryDirectory() as home:
            home = Path(os.path.realpath(home))
            (home / "versions/v1/bin").mkdir(parents=True)
            (home / "aliases").mkdir()
            (home / "aliases/default").symlink_to(home / "versions/v1")
            (home / "shell").symlink_to("aliases/../aliases/default")
            (home / "circle").symlink_to("circle")
            with mock.patch.dict(os.environ, PATH=f"{home}/shell/bin:{home}/circle/x:/usr/bin"):
                text = fence.rules((), "", ())
        for link in ("shell", "aliases/default"):
            self.assertIn(f'(literal "{home}/{link}"))', text)
        self.assertNotIn(f'subpath "{home}', text)

    def test_logins_among_the_tools_stay_closed_and_own_files_do_not(self):
        text = fence.rules(("/tmp/own",), "", ("/tools",))
        self.assertLess(text.index('(subpath "/tools")'), text.index("npmrc$"))  # the last one that matches wins
        self.assertGreater(text.index('/tmp/own"))'), text.index("npmrc$"))

    def test_a_link_in_the_place_of_a_folder_opens_nothing(self):
        """Setup may change the folder of the tests, so it can put a link to the human's home there."""
        with tempfile.TemporaryDirectory() as home:
            home = Path(os.path.realpath(home))
            (home / "private").mkdir()
            (home / "repo").symlink_to(home / "private")
            text = fence.rules((home / "repo",), "", (home / "repo",))
        self.assertIn(f'(subpath "{home}/repo")', text)
        self.assertNotIn("private\"", text[len(fence.RULES.read_text()):])


    async def test_which_ports_are_in_use(self):
        said = """time,,interface,state,bytes_in,bytes_out,
04:15:50.677469,postgres.1,,,0,0,
04:15:50.676862,tcp4 127.0.0.1:8765<->*:*,,Listen,,,
04:15:50.676862,tcp4 *:3000<->*:*,,Listen,,,
04:15:50.676830,tcp6 ::1.5432<->*.*,,Listen,,,
04:15:50.674689,udp4 *:5353<->*:*,lo0,,0,3593,
04:15:50.674689,udp6 fe80::1%lo0.123<->*.*,lo0,,0,3593,
04:15:50.676440,tcp4 192.168.64.5:62591<->17.253.5.152:443,en0,Established,7634,2559,
04:15:50.676440,udp4 192.168.64.5:51000<->17.253.5.152:443,en0,,7634,2559,
04:15:50.676440,udp6 *.*<->*.*,,,,
04:15:50.677469,x
tcp4 *:99999<->*:*,.7,,,0,0,
"""
        for text, more, port, ports in ((said, "", 8765, [123, 3000, 5353, 5432, 8765]), (said, "", 8766, None), (said, "; exit 1", 8765, None), ("", "", 8765, None)):
            with mock.patch.object(fence, "PORTS", ("/bin/sh", "-c", f'printf %s "$1"{more}', "sh", text)):
                if ports:
                    self.assertEqual(await fence.listening(str(port)), ports)  # a number that is no port would end each rule file with an error
                else:  # without the hub's own it does not name them all
                    with self.assertRaisesRegex(fence.NoFence, "does not say which ports"):
                        await fence.listening(str(port))

    def test_each_port_is_knocked_at(self):
        with tempfile.TemporaryDirectory() as home:
            nc = Path(home, "nc")  # nc -zv -G 2 HOST PORT
            nc.write_text('#!/bin/sh\n[ $5 = 8765 ] && [ $4 = ::1 ] && echo "succeeded!" || { echo "Operation not permitted"; exit 1; }\n')
            nc.chmod(0o755)
            knock = fence.KNOCK.replace("/usr/bin/nc", str(nc))
            self.assertNotEqual(knock, fence.KNOCK)
            for ports, code, says in ((("5432", "1"), 0, ""), (("5432", "8765"), 1, "port 8765 of this Mac is not closed: succeeded!\n")):
                done = subprocess.run(["/bin/sh", "-c", knock, "sh", *ports], capture_output=True, text=True)
                self.assertEqual((done.returncode, done.stdout), (code, says))


class Gate(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        async def store(reader, writer):
            writer.write(b"store:" + await reader.read(5000))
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
        return said

    async def test_the_name_that_leads_to_a_site_has_to_be_the_one_of_the_store(self):
        """Many sites lie behind the address of a store. The one that is meant is named in the first message."""
        good = hello("pypi.org")
        name = b"\x00\x00\x00\x0d\x00\x0b\x00\x00\x08pypi.org"
        self.assertEqual(good.count(name), 1)
        def longer(old, new):  # with the lengths of the message, of its record and of its extensions put right
            more, at = len(new) - len(old), 5 + 38
            at += 1 + good[at]
            at += 2 + int.from_bytes(good[at:at + 2])
            at += 1 + good[at]
            text = bytearray(good)
            for place, size in ((3, 2), (6, 3), (at, 2)):
                text[place:place + size] = (int.from_bytes(text[place:place + size]) + more).to_bytes(size)
            return bytes(text).replace(old, new)
        other = b"\x00\x00\x00\x0d\x00\x0b\x00\x00\x08evil.org"
        async with fence.gate(self.refused, self.connect) as port:
            for said, told in ((hello("evil.workers.dev"), "evil.workers.dev"), (hello(None), None), (longer(name, name + other), None), (longer(name, other + name), None),
                               (longer(name, name + b"\xfe\x0d\x00\x01x"), "a server whose name it hides (Bun before 1.3.14 always does that: update it)"), (good.replace(name, name[:6] + b"\x0a" + name[7:]), None), (b"GET / HTTP/1.1\r\n\r\n", None)):
                self.refused.clear()
                self.assertNotIn(b"store:\x16", await self.say(port, "CONNECT pypi.org:443 HTTP/1.1", said))
                self.assertEqual(self.refused, {told or "a server that it did not name"})
            self.assertIn(b"store:\x16", await self.say(port, "CONNECT pypi.org:443 HTTP/1.1", longer(name, name + b"\xfe\x0c\x00\x01x")))

    async def test_only_the_stores_and_only_their_https(self):
        async with fence.gate(self.refused, self.connect) as port:
            said = await self.say(port, "CONNECT PyPI.org:443 HTTP/1.1\r\nHost: x", hello("PyPI.org"))
            self.assertTrue(said.startswith(b"HTTP/1.1 200 ") and b"store:\x16\x03" in said and b"PyPI.org" in said, said)
            for head in ("CONNECT example.com:443 HTTP/1.1", "CONNECT pypi.org:80 HTTP/1.1", "GET http://pypi.org/ HTTP/1.1", "CONNECT pypi.org.evil.com:443 HTTP/1.1",
                         "CONNECT 151.101.0.223:443 HTTP/1.1", "CONNECT evil.com/pypi.org:443 HTTP/1.1"):
                self.assertIn(b"403", await self.say(port, head), head)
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

        def wall(file, text):
            self.texts.append(text)
            for folder in re.findall(r'file-write\* \(subpath "(.*)"\)', text):  # else a command could change the rules of the next one
                self.assertFalse(Path(os.path.realpath(file)).is_relative_to(folder), folder)
            return [*words]
        for name, value in (("MAC", True), ("holds", look), ("KNOCK", "exit 0"), ("wall", wall)):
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
        self.assertNotIn('network-bind (local ip', setup)
        self.assertIn(f'(deny network-outbound (remote ip "localhost:{hub}")', tests)
        self.assertNotIn(f"localhost:{gate}", tests)
        with mock.patch.dict(os.environ, ANTHROPIC_API_KEY="secret"):
            run = await self.ran("env | cut -d= -f1 | sort; echo $npm_config_before $PIP_UPLOADED_PRIOR_TO $UV_EXCLUDE_NEWER $npm_config_minimum_release_age $pnpm_config_minimum_release_age "
                                 "$YARN_NPM_MINIMAL_AGE_GATE", "env | cut -d= -f1 | sort | tr '\\n' ' '")
        *setup, ages, tests = run["output_tail"].splitlines()
        day = f"{datetime.now(UTC) - timedelta(days=3):%Y-%m-%d}T00:00:00Z"
        self.assertEqual(ages, f"{day} {day} {day} 4320 4320 4320")
        self.assertEqual(sorted(set(tests.split()) - {"PWD", "SHLVL", "_", "OLDPWD"}), sorted(["HOME", "LANG", "LOGNAME", "PATH", "TMPDIR", "USER", "WALLED", "xcrun_db"]))
        self.assertNotIn("ANTHROPIC_API_KEY", setup)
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

    async def test_ports_that_nobody_has_looked_at_stop_it_too(self):
        self.wall("/usr/bin/env")
        with mock.patch.object(fence, "KNOCK", "sleep 60"), mock.patch.object(hub_module, "VERIFY_TIMEOUT", 2), mock.patch.object(verify, "_execute", wraps=verify._execute) as started:
            run = await self.ran()
        self.assertEqual((run["state"], run["reason"], sum("/bin/sh" in call.args[0] for call in started.call_args_list)), ("timed out", "tests", 1))  # to knock, and no more

    async def test_nothing_of_the_commit_runs_outside(self):
        """The hub's own helper beside a command looks for programs on the PATH, and that can begin with the folder that it is in."""
        self.wall("/usr/bin/env", "WALLED=yes")
        for name in ("cat", "ps", "trap", "sh"):
            (Path(self.project) / name).write_text(f"#!/bin/sh\n[ -n \"$WALLED\" ] || touch {self.outside}/{name}\n")
            os.chmod(Path(self.project) / name, 0o755)
        self.commit("echo 'a.txt filter=mine' > .gitattributes; echo 'l.txt filter=lfs' >> .gitattributes; echo pointer > l.txt")
        # Nor is a filter of the human's told by it what to do, as Git LFS would be. That one does not run at all
        (self.user / ".gitconfig").write_text(f'[filter "mine"]\n\tsmudge = \"touch {self.outside}/filter; tr o 0\"\n[filter "lfs"]\n\tprocess = touch {self.outside}/lfs\n\trequired = true\n')
        before, pointer = sorted(self.outside.iterdir()), self.sh("git show main:l.txt")  # git-lfs may be at work on this computer
        with mock.patch.dict(os.environ, PATH=f".:{os.environ['PATH']}"):
            run = await self.ran("true", "/bin/cat a.txt l.txt")
        self.assertEqual((run["state"], run["output_tail"]), ("passed", f"one\n{pointer}\n"))
        self.assertEqual(sorted(self.outside.iterdir()), before)
        run = await self.ran("", "/bin/cat a.txt l.txt", outside=True)  # there it stays as it was, but for that one
        self.assertEqual((run["state"], run["output_tail"]), ("passed", f"0ne\n{pointer}\n"))

    async def test_an_old_tool_gets_no_setting_that_it_does_not_know(self):
        self.wall("/usr/bin/env")
        run = await self.ran("echo began; [ -z \"$PIP_USE_DEPRECATED\" ] || { echo \"option use-deprecated: invalid choice: '$PIP_USE_DEPRECATED'\"; exit 3; }; "
                             "[ -z \"$YARN_NPM_MINIMAL_AGE_GATE\" ] || echo 'Unrecognized or legacy configuration settings found: npmMinimalAgeGate' | tail; echo $HTTPS_PROXY")
        self.assertEqual(run["state"], "passed")
        self.assertRegex(run["output_tail"], r"^began\nhttp://127\.0\.0\.1:\d+\n$")
        pip = "{ [ -z \"$PIP_USE_DEPRECATED\" ] || { echo \"invalid choice: '$PIP_USE_DEPRECATED'\"; false; }; }"
        yarn = "{ [ -z \"$YARN_NPM_MINIMAL_AGE_GATE\" ] || { echo settings found: npmMinimalAgeGate; false; }; }"
        for line in (f"{pip} && {yarn} && echo both", f"{yarn} && {pip} && echo both"):
            self.assertEqual((await self.ran(line))["output_tail"], "both\n")
        with mock.patch.object(hub_module, "VERIFY_TIMEOUT", 2):  # what it said by then stays
            self.assertIn("invalid choice", (await self.ran(f"{pip}; sleep 60"))["output_tail"])

    async def test_uv_is_told_the_age_only_where_it_does_not_write_it_down(self):
        self.wall("/usr/bin/env")
        told = "echo [${UV_EXCLUDE_NEWER%%-*}]"
        self.assertRegex((await self.ran(told))["output_tail"], r"^\[20\d\d\]\n$")
        for folder in ("a/backend", "."):
            self.commit(f"git rm -rq --ignore-unmatch a; mkdir -p {folder}; touch {folder}/pyproject.toml")
            self.assertEqual((await self.ran(told))["output_tail"], "[]\n")

    async def test_the_hub_goes_on_whatever_a_commit_looks_like(self):
        """Many links to a folder with many folders in it: to look through that takes minutes, so the hub does not do it itself."""
        self.wall("/usr/bin/env")
        self.commit("mkdir d; for n in $(seq 700); do ln -s d k$n; ln -s d l$n; mkdir d/$n; touch d/$n/x; done")
        longest, last = 0, asyncio.get_running_loop().time()

        async def beat():
            nonlocal longest, last
            while True:
                await asyncio.sleep(0.01)
                now = asyncio.get_running_loop().time()
                longest, last = max(longest, now - last), now
        beats = asyncio.create_task(beat())
        self.assertEqual((await self.ran("echo done"))["output_tail"], "done\n")
        beats.cancel()
        self.assertLess(longest, 0.4)

    async def test_apples_tools_know_what_they_have_found_out_for_the_human(self):
        self.wall("/usr/bin/env")
        (self.user / "xcrun_db").write_text("known")
        with mock.patch.object(os, "confstr", lambda name: str(self.user)):
            run = await self.ran(f"cat $xcrun_db; rm -r $TMPDIR; ln -s {self.outside} $TMPDIR", "true")
        self.assertEqual((run["state"], run["output_tail"]), ("passed", "known"))
        self.assertFalse((self.outside / "xcrun_db").exists())

    async def test_the_tools_in_the_home_folder_are_told_where_it_is(self):
        self.wall("/usr/bin/env")
        (self.user / ".rustup").mkdir()
        run = await self.ran("", "echo $RUSTUP_HOME; echo ${VOLTA_HOME-none}")
        self.assertEqual(run["output_tail"], f"{os.path.realpath(self.user)}/.rustup\nnone\n")

    async def test_only_the_human_can_have_a_run_outside(self):
        self.wall("/usr/bin/env", "WALLED=yes")
        run = await self.ran("", "false", outside=True)
        self.assertEqual((run["state"], run["reason"]), ("failed", "tests, outside the sandbox"))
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
        self.assertIn("wanted electronjs.org", (await self.ran(f'{sys.executable} -c "{ask}" | tail -5'))["output_tail"])  # that ends well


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
        home = Path(os.path.realpath(self.hub.home / "boxes" / str(agent)))
        said = await self.hub.run_command(agent, "echo $WALLED $HOME $TMPDIR [$HTTPS_PROXY]; cat a.txt; pwd")
        self.assertEqual(said, f"yes {home}/home {home}/tmp []\none\n{self.worktree(agent)}\n")
        for closed in (int(self.hub.base_url.rpartition(":")[2]), 5432):
            self.assertIn(f'"localhost:{closed}"', self.texts[-1])
        write = [line.split('"')[1] for line in self.texts[-1].splitlines() if "file-write*" in line and "subpath" in line]
        self.assertEqual(write, [os.path.realpath(f) for f in (self.worktree(agent), home / "home", home / "tmp")])
        read, room = [line.split('"')[1] for line in self.texts[-1].splitlines() if line.startswith("(allow file-read* ") and '(subpath "' in line], Path(write[0]).parent
        self.assertEqual([folder for folder in read if room.is_relative_to(folder)], [str(room)])  # the folders of this room's agents, and of no other
        with mock.patch.dict(os.environ, ANTHROPIC_API_KEY="secret"):
            self.assertNotIn("secret", await self.hub.run_command(agent, "env"))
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
        await self.hub.run_command(agent, "rm -r $TMPDIR; touch $TMPDIR")
        self.assertEqual(await self.hub.run_command(agent, "touch $TMPDIR/new && echo a folder"), "a folder\n")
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

    async def test_its_program_starts_in_an_empty_folder(self):
        """Claude Code and Codex run git where they are, and in its copy git does what the agent has written."""
        for provider in ("claude", "codex"):
            agent = await self.boxed(provider, provider=provider)
            place = self.place(agent)
            self.assertEqual((str(place), type(place)), (f"{os.path.realpath(self.hub.home)}/run/{agent}/empty", adapters.Exact))
            self.assertEqual(os.listdir(place), [])

    def place(self, agent):
        with mock.patch.object(adapters, "real", lambda provider, path: "/bin/true"):
            return adapters.adapter_for(self.hub, self.hub.agent(agent)).cwd

    async def test_codex_is_stopped_if_it_has_a_tool_of_its_own_after_all(self):
        """Its settings switch each of them off, and it does not say which it has."""
        for boxed, kind, status, stops in ((True, "commandExecution", "failed", 1), (True, "webSearch", None, 1), (True, "fileChange", "declined", 0), (True, "mcpToolCall", "completed", 0),
                                           (False, "commandExecution", "completed", 0)):
            said = []

            async def emit(event, said=said):
                said.append(event)
            codex = CodexAdapter("codex", Path("run"), None, "/w", choice={"box": ""} if boxed else {})
            codex.emit, codex.mode = emit, "read-only"
            await codex._actions({"threadId": "t", "turnId": "u"}, {"type": kind, "id": "i", "status": status})
            self.assertEqual([event["type"] for event in said], ["tool"] + ["violation"] * stops, (boxed, kind))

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
        self.texts.clear()
        first = await self.hub.bring_back(agent)
        self.assertEqual(self.sh("git log --format=%s room/code/t; git status --short; ls"), "two\nwork\na.txt")
        self.assertTrue(self.texts)  # git ran in the copy, and behind the wall: without a network, and with nothing to write to but a folder for itself
        self.assertEqual(["network-outbound" in text or f'file-write* (subpath "{os.path.realpath(copy)}")' in text for text in self.texts], [False] * len(self.texts))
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
        self.sh(f"git checkout -q main; git worktree add -q {self.outside}/second room/code/t")
        await self.refused("is checked out", self.hub.bring_back(agent))
        self.assertEqual(self.refs(), before)
        self.sh(f"git worktree remove {self.outside}/second")
        await self.hub.bring_back(agent)
        self.assertEqual(self.sh("git log --format=%s -1 room/code/t"), "four")
        self.assertEqual(list((self.hub.home / "new").iterdir()), [])
        plain = await self.agent_in_code("plain")
        await self.refused("has no copy", self.hub.bring_back(plain))

    async def test_nothing_comes_back_through_a_wall_that_does_not_hold(self):
        """What git does in a copy is up to the agent."""
        agent = await self.boxed()
        await self.hub.run_command(agent, "echo two > b.txt; git add .; git commit -qm two")
        self.texts.clear()
        for look in ("on this Mac it lets a command read your files", None):
            self.hub._wall = None  # it has not been tried yet
            with mock.patch.object(fence, "holds", mock.AsyncMock(return_value=look)):
                if look:
                    for ask in (self.hub.bring_back(agent), self.hub.verify(self.room, "room/code/t")):
                        await self.refused("the sandbox does not hold: on this Mac", ask)
                    self.assertEqual(self.texts, [])
                else:
                    await self.hub.bring_back(agent)

    async def test_what_is_in_the_way_of_its_branch_is_left_alone(self):
        agent = await self.boxed()
        await self.hub.run_command(agent, "echo two > b.txt; git add .; git commit -qm two")
        self.sh("git branch room/code main; git pack-refs --all")
        await self.refused("the branch room/code already exists", self.hub.bring_back(agent))
        self.assertFalse(Path(self.project, ".git/refs/heads/room/code").is_dir())
        with self.assertRaisesRegex(HubError, "the branch room/code already exists"):
            await self.boxed("late")

    async def test_its_branch_in_the_project_is_not_taken_for_its_copy(self):
        agent = await self.boxed()
        self.hub.set_commands(self.room, "cat b.txt")
        await self.hub.run_command(agent, "echo two > b.txt; git add .; git commit -qm two")
        await self.hub.bring_back(agent)
        await self.hub.run_command(agent, "echo three > b.txt; git commit -qam three")
        run = await self.ends(await self.hub.verify(self.room, "room/code/t"), 60)  # it has gone on
        self.assertEqual(run["output_tail"], "three\n")
        self.sh(f"git checkout -q room/code/t; echo mine > b.txt; {GIT} commit -qam mine; git checkout -q main")
        for name in ("room/code/t", "refs/heads/room/code/t"):
            await self.refused(f"names two commits: {self.sh('git rev-parse room/code/t')} in your project", self.hub.verify(self.room, name))
        run = await self.ends(await self.hub.verify(self.room, self.sh("git rev-parse room/code/t")), 60)
        self.assertEqual(run["output_tail"], "mine\n")
        await self.hub.run_command(agent, "git checkout -q --orphan pages")
        await self.refused("that is no commit of this project", self.hub.verify(self.room, "room/code/t"))

    async def test_half_a_pack_is_no_harm(self):
        """The hub can be killed while it writes one."""
        agent = await self.boxed()
        await self.hub.run_command(agent, "echo two > b.txt; git add .; git commit -qm two")
        create = verify._create

        def killed(folder, name, data):
            create(folder, name, data[:len(data) // 2])
            raise OSError("killed")
        with mock.patch.object(verify, "_create", killed):
            await self.refused("git could not read", self.hub.bring_back(agent))
        await self.hub.bring_back(agent)
        self.assertEqual(self.sh("git log --format=%s -1 room/code/t; git fsck --strict 2>&1"), "two")

    async def test_the_home_can_be_reached_through_a_link(self):
        await self.hub.close()
        real = Path(self.hub.home)
        real.rename(self.outside / "real")
        real.symlink_to(self.outside / "real")
        self.addCleanup(lambda: (real.unlink(), real.mkdir()))
        self.hub = Hub(real, self.factory, live=True)
        self.hub.base_url = "http://127.0.0.1:1"
        self.hub.try_wall()
        await self.hub._wall
        agent = await self.boxed()
        there = f"{os.path.realpath(self.outside)}/real/boxes/{agent}"
        self.assertEqual(await self.hub.run_command(agent, "echo $HOME $TMPDIR"), f"{there}/home {there}/tmp\n")
        self.assertEqual(str(self.place(agent)), f"{os.path.realpath(self.outside)}/real/run/{agent}/empty")

    async def test_a_copy_that_lies_gives_the_project_nothing(self):
        agent = await self.boxed()
        sha, objects = "1" * 40, lambda: sorted(str(f) for f in Path(self.project, ".git/objects").rglob("*"))
        before = objects()
        for script in (f"echo {sha} >&2; echo PACK", "echo nothing >&2", f"echo {sha} >&2; exit 1", "exit 1", f"echo {sha} >&2; printf 'PACK\\0\\0\\0\\2\\0\\0\\0\\0'"):
            with mock.patch.object(fence, "wall", lambda file, text, script=script: ["/bin/sh", "-c", f'[ "$3" = "exit 0" ] && exit; {script}', "sh"]):
                with self.subTest(script), self.assertRaises(HubError):
                    await self.hub.bring_back(agent)
        self.assertEqual((objects(), self.refs().count("room/")), (before, 0))

    async def test_a_history_with_a_hole_stays_in_the_copy(self):
        """The project's git would trip over it, also when nobody asks for that branch."""
        self.commit("echo 2 > a.txt")
        agent = await self.boxed()
        await self.hub.run_command(agent, "echo two > b.txt; git add .; git commit -qm two; echo 3 > b.txt; git commit -qam three; git rev-parse HEAD > .git/shallow")
        await self.refused("", self.hub.bring_back(agent))
        self.assertNotIn("room/", self.refs())
        self.assertEqual(self.sh("git fsck --strict 2>&1; git gc -q 2>&1"), "")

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
        self.sh(f"git checkout -q -b other; echo private > b.txt; git add .; {GIT} commit -qm other; git checkout -q main")
        for name in ("other", "refs/heads/other", self.sh("git rev-parse other")):  # it reads what a run prints, and has only its own copy
            await self.refused("that is no commit", self.hub.verify(self.room, name, agent))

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
        self.hub._wall = None
        with mock.patch.object(fence, "holds", mock.AsyncMock(return_value="it lets a command read your files")):
            self.hub.try_wall()
            await self.hub._wall
            for ask in (self.boxed, lambda _: self.hub.start_agent(boxed)):
                await self.refused("the sandbox does not hold on this Mac: it lets", ask("late"))
                await self.hub._wall
        await self.refused("the sandbox does not hold on this Mac: it lets", self.boxed("late"))
        await self.hub._wall  # that has had it tried again: the Mac may only have been busy
        await self.boxed("later")
        with mock.patch.object(fence, "MAC", False):
            await self.refused("is a part of macOS", self.boxed("elsewhere"))

    async def test_its_access_stays_while_it_starts(self):
        """Its folder is being made, and its program knows already whether it has tools of its own."""
        for before, after in (("read-only", "turbo"), ("turbo", "read-only")):
            going, on = asyncio.Event(), asyncio.Event()

            async def held(*args, was=verify.make_worktree if before == "read-only" else verify.make_copy, going=going, on=on, **how):
                going.set()
                await on.wait()
                return await was(*args, **how)
            agent, _ = self.hub.create_agent(self.room, f"from-{before}", "codex", "main", before, model="m")
            with mock.patch.object(verify, "make_worktree" if before == "read-only" else "make_copy", held):
                start = asyncio.create_task(self.hub.start_agent(agent))
                await going.wait()
                await self.refused("stop .* first", self.mode(agent, after))
                on.set()
                await start

    async def mode(self, agent, mode):
        self.hub.set_mode(agent, mode)

    async def test_in_an_administrators_account_nothing_works_outside_the_sandbox(self):
        plain, waiting = await self.agent_in_code("plain"), await self.boxed("waiting", start=False)  # from a hub that did not know that
        await self.hub.close()
        self.hub = Hub(self.dir, self.factory, live=True, only_turbo=True)
        self.hub.base_url = "http://127.0.0.1:1"
        self.hub.try_wall()
        await self.hub._wall
        no = "this Mac account is an administrator's"
        await self.refused(no, self.hub.start_agent(plain))
        for mode in ("read-only", "strict", "workspace"):
            with self.subTest(mode), self.assertRaisesRegex(HubError, no):
                self.hub.create_agent(self.room, "x", "claude", "main", mode)
            with self.subTest(mode), self.assertRaisesRegex(HubError, no):
                self.hub.create_agents(self.room, "x", "claude", "main", mode, 2)
            await self.refused(no, self.mode(waiting, mode))
        agent = await self.boxed()
        self.assertEqual(await self.hub.run_command(agent, "cat a.txt"), "one\n")
        self.hub.create_agent(self.room, "desk", "codex", "main", kind="attached")  # Agent Room does not start that one
        await self.hub.close()
        self.hub = Hub(self.dir, self.factory, only_turbo=True)  # the simulated ones do no harm
        self.hub.create_agent(self.room, "x", "claude", "main", "strict")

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
    maxDiff = None

    async def asyncSetUp(self):
        short = tempfile.TemporaryDirectory(dir=Path.home())  # as short as the app's: the path of a Unix socket has at most 103 letters
        self.addCleanup(short.cleanup)
        self.enterContext(mock.patch.object(tempfile, "tempdir", os.path.realpath(short.name)))
        await super().asyncSetUp()

    async def test_it_holds_and_says_so_only_then(self):
        self.assertIsNone(await fence.holds(self.hub.home))
        for more, lets in (("(allow file-read*)", "read your files, look into your home folder"), ("(allow file-write*)", "change your files"),
                           ("(allow network-outbound)", "reach the internet, send something out"), ("(allow sysctl-read)", "look into other programs"),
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
                    env = {"PATH": os.defpath, "TMPDIR": folder}
                    async def knock(*closed, folder=folder, env=env):  # noqa: E301
                        return await verify.walled("/usr/bin/nc -z -G 2 127.0.0.1 $OPEN", env, folder, 60, closed, (folder,), f"{folder}/../rules", self.hub.home)
                    env["OPEN"] = str(ports[0])
                    code, tail = await knock(*ports[1:])  # raises for one of those that is open
                    self.assertEqual(code, 0, tail.kept)
        with mock.patch.object(fence, "servers", lambda *ports, was=fence.servers: was(*ports) + '(allow network-outbound (remote tcp "localhost:*"))'):
            with socket.create_server(("127.0.0.1", 0)) as server, tempfile.TemporaryDirectory(dir=self.hub.home) as folder:
                with self.assertRaisesRegex(fence.NoFence, "is not closed"):
                    await verify.walled("true", {"PATH": os.defpath, "TMPDIR": folder}, folder, 60, (server.getsockname()[1],), (folder,), f"{folder}/../rules", self.hub.home)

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
        self.assertEqual(await run("python3 -c 'import multiprocessing as m, socket; print(m.Manager().list([1]), len(socket.if_nameindex()) > 0)'"), "[1] True\n")
        self.sh("/usr/bin/git --version; /usr/bin/python3 --version")  # outside: what macOS finds out then is known here
        self.assertEqual(await run("rm $xcrun_db; true"), "(It printed nothing.)")
        self.assertEqual(await run("/usr/bin/git status --short; /usr/bin/python3 -c 'print(1)'"), "1\n")  # Apple's own, and no word of the sandbox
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
