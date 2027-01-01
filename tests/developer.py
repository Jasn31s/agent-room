"""The human's own files and terminals (ARCHITECTURE §9), over the page's API.

    uv run --locked python -m unittest -v tests.developer

Each test is signed in as a tab is, and acts through HTTP. Those of the page are at the end. No vendor binary.
"""
import asyncio
import json
import os
import random
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from unittest import mock

import httpx2
from playwright.async_api import expect

from agent_room import files, terminal
from agent_room.session import processes

from .m3_ui import UiCase
from .m4_verify import Repository, apart
from .util import ServerCase, until

NEW = {"list_folder": {"room_id": 1}, "read_file": {"room_id": 1, "path": "a.txt"}, "save_file": {"room_id": 1, "path": "a.txt", "text": ""},
       "open_terminal": {"room_id": 1, "rows": 24, "cols": 80}, "type_terminal": {"terminal_id": 1, "text": ""},
       "resize_terminal": {"terminal_id": 1, "rows": 24, "cols": 80}, "close_terminal": {"terminal_id": 1}}


class Tab:
    """What a tab of the page is to the hub: a cookie, a secret, an origin and one stream."""

    @classmethod
    async def sign_in(cls, address):
        self = cls()
        self.http = httpx2.AsyncClient(trust_env=False, timeout=30)
        page = await self.http.get(address)
        self.at, self.origin = address.partition("?")[0], re.match("http://[^/]+", address)[0]
        self.http.headers["X-Agent-Room-Secret"] = re.search('name="secret" content="([^"]+)"', page.text)[1]
        self.printed, self.told, self.listening = {}, 0, asyncio.create_task(self._listen())  # terminal -> its text; how often "changed" came
        return self

    async def _listen(self):
        async with self.http.stream("GET", self.at + "api/changes", timeout=None) as stream:
            rest = ""
            async for part in stream.aiter_text():
                *events, rest = (rest + part).split("\n\n")
                for event in events:
                    if event.startswith("event: terminal\ndata: "):
                        new = json.loads(event[22:])
                        self.printed[new["id"]] = self.printed.get(new["id"], "") + new["text"]
                    else:
                        self.told += event == "data: changed"

    async def post(self, action, **args):
        return await self.http.post(f"{self.at}api/{action}", headers={"Origin": self.origin}, content=json.dumps(args))

    async def do(self, action, **args):
        answer = await self.post(action, **args)
        if answer.status_code != 200:
            raise AssertionError(f"{action}: {answer.status_code} {answer.text}")
        return answer.json()["result"]

    async def state(self):
        return (await self.http.get(self.at + "api/state")).json()

    async def close(self):
        self.listening.cancel()
        await asyncio.wait([self.listening])
        await self.http.aclose()


class Case(Repository, ServerCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        shell = mock.patch.dict(os.environ, {"SHELL": "/bin/bash"})
        shell.start()
        self.addCleanup(shell.stop)
        (self.user / ".bash_profile").write_text("export BASH_SILENCE_DEPRECATION_WARNING=1; PS1='> '; bind 'set enable-bracketed-paste off'; HISTFILE=~/history; trap 'sleep 0.3; echo > ~/left' EXIT\n")
        self.tab = await self.tab_()

    async def tab_(self):
        tab = await Tab.sign_in(self.server.ui.invite())
        self.addAsyncCleanup(tab.close)
        return tab

    async def refused(self, words, action, tab=None, **args):
        answer = await (tab or self.tab).post(action, **args)
        self.assertEqual(answer.status_code, 409, answer.text)
        self.assertRegex(answer.json()["error"], words)


class Files(Case):
    async def look(self, path="", **more):
        found = await self.tab.do("list_folder", room_id=self.room, path=path, **more)
        return [(e["name"], e["kind"]) for e in found["entries"]]

    async def read(self, path, **more):
        return await self.tab.do("read_file", room_id=self.room, path=path, **more)

    async def save(self, path, text, version=None, **more):
        return (await self.tab.do("save_file", room_id=self.room, path=path, text=text, version=version, **more))["version"]

    async def test_a_folder_is_listed(self):
        self.sh("mkdir -p src/deep node_modules/x Zoo; echo > B.txt; ln -s /etc etc; ln -s a.txt same; mkfifo pipe")
        self.assertEqual(await self.look(), [("node_modules", "folder"), ("src", "folder"), ("Zoo", "folder"), (".gitignore", "file"), ("a.txt", "file"),
                                             ("B.txt", "file"), ("etc", "link"), ("pipe", "other"), ("same", "link")])
        self.assertEqual(await self.look("src"), [("deep", "folder")])
        if sys.platform != "darwin":  # a Mac refuses a name that is no text
            os.mkdir(os.path.join(os.fsencode(self.project), b"src/deep/\xff"))
            (name, _), = await self.look("src/deep")
            self.assertEqual(await self.look(f"src/deep/{name}"), [])
        with mock.patch.object(files, "ENTRIES", 2):
            found = await self.tab.do("list_folder", room_id=self.room)
            self.assertEqual((len(found["entries"]), found["more"]), (2, 7))

    async def test_a_file_is_saved_as_it_was_but_for_its_text(self):
        for name, before, shown, typed, after in (
                ("unix", b"one\ntwo", "one\ntwo", "one\n2", b"one\n2"),
                ("windows", b"one\r\ntwo\r\n", "one\ntwo\n", "one\n\u00fc\n\n", "one\r\n\u00fc\r\n\r\n".encode()),
                ("marked", b"\xef\xbb\xbfx\n", "\ufeffx\n", "\ufeffy\n", b"\xef\xbb\xbfy\n"),
                ("empty", b"", "", "\n", b"\n")):
            with self.subTest(name):
                file = Path(self.project, name)
                file.write_bytes(before)
                file.chmod(0o754)
                there = await self.read(name)
                self.assertEqual(there["text"], shown)
                version = await self.save(name, typed, there["version"])
                self.assertEqual((file.read_bytes(), file.stat().st_mode & 0o7777), (after, 0o754))
                self.assertEqual(version, (await self.read(name))["version"])  # it can be saved again at once
                await self.save(name, shown, version)
                self.assertEqual(file.read_bytes(), before)
                await self.save(name, typed.replace("\n", "\r\n"), (await self.read(name))["version"])
                self.assertEqual(file.read_bytes(), after)
        await self.save("new/below/x.sh", "a\n")
        self.assertEqual(Path(self.project, "new/below/x.sh").read_text(), "a\n")
        self.assertFalse(list(Path(self.project).rglob("*.agent-room")))
        self.assertNotIn("below", self.dump())  # nothing of it is stored

    async def test_what_cannot_be_saved_again_to_the_byte_is_not_opened(self):
        for name, data, why in (("binary", b"a\0b", "not text"), ("latin", "\u00fc".encode("latin-1"), "not text"), ("wide", "x".encode("utf-16"), "not text"),
                                ("mixed", b"a\r\nb\n", "different ways"), ("old", b"a\rb", "different ways"),
                                ("large", b"a" * (files.SIZE + 1), "larger than 2 MB")):
            with self.subTest(name):
                Path(self.project, name).write_bytes(data)
                await self.refused(why, "read_file", room_id=self.room, path=name)
        Path(self.project, "most").write_bytes(b"a" * files.SIZE)
        there = await self.read("most")
        self.assertEqual(len(there["text"]), files.SIZE)
        await self.refused("larger than", "save_file", room_id=self.room, path="most", text="a" * (files.SIZE + 1), version=there["version"])
        await self.refused("no text", "save_file", room_id=self.room, path="most", text="\ud800", version=there["version"])
        await self.refused("not text", "save_file", room_id=self.room, path="most", text="a\0", version=there["version"])
        await self.refused("different ways", "save_file", room_id=self.room, path="most", text="a\rb", version=there["version"])
        await self.refused("no text", "save_file", room_id=self.room, path="most", text=None, version=there["version"])
        self.assertEqual(Path(self.project, "most").stat().st_size, files.SIZE)

    async def test_nothing_leads_out_of_the_project(self):
        Path(self.outside, "secret").write_text("private\n")
        self.sh("ln -s ../secret link; ln -s .. up; mkdir in; mkfifo pipe; ln -s nowhere dangling")
        for path in ("../secret", "in/../../secret", str(self.outside / "secret"), "/", "in//x", "./a.txt", "in/.", "..", "a\0b", 7, None, ["a.txt"]):
            for action, more in (("list_folder", {}), ("read_file", {}), ("save_file", {"text": "x"})):
                await self.refused("no path in this project", action, room_id=self.room, path=path, **more)
        for path in ("up/secret", "up/new"):
            for action, more in (("read_file", {}), ("save_file", {"text": "x"})):
                await self.refused("not a folder, or a link", action, room_id=self.room, path=path, **more)
        await self.refused("not a folder, or a link", "list_folder", room_id=self.room, path="up")
        await self.refused("is a link", "read_file", room_id=self.room, path="link")
        await self.refused("is a link", "save_file", room_id=self.room, path="link", text="x", version=files._version(b"private\n"))
        await self.refused("already exists", "save_file", room_id=self.room, path="dangling", text="x")
        await self.refused("not a file", "read_file", room_id=self.room, path="in")
        await asyncio.wait_for(self.refused("not a file", "read_file", room_id=self.room, path="pipe"), 5)
        self.assertEqual(sorted(p.name for p in self.outside.iterdir()), ["project", "secret", "user"])
        self.assertEqual(Path(self.outside, "secret").read_text(), "private\n")

    async def test_a_folder_that_becomes_a_link_at_any_moment(self):
        """An agent swaps `src` for a link to a folder of the human's, over and over, while the human reads and saves there."""
        private = self.outside / "private"
        private.mkdir()
        (private / "x").write_text("private\n")
        self.sh("mkdir src; echo mine > src/x")
        src, away, link = (os.path.join(self.project, name) for name in ("src", "away", "link"))
        os.symlink(private, link)
        stop = threading.Event()

        def swap():
            while not stop.is_set():
                os.rename(src, away), os.rename(link, src)
                time.sleep(random.random() / 1000)
                os.rename(src, link), os.rename(away, src)
                time.sleep(random.random() / 1000)

        agent = threading.Thread(target=swap)
        agent.start()
        done, until_ = {"saved": 0, "refused": 0}, time.monotonic() + 30
        try:
            while min(done.values()) < 300 and time.monotonic() < until_:
                try:
                    there = files.read((self.project,), "src/x")
                    self.assertIn("mine", there["text"])
                    files.save((self.project,), "src/x", f"mine {done}\n", there["version"])
                    done["saved"] += 1
                except (files.GitError, OSError):
                    done["refused"] += 1
        finally:
            stop.set()
            agent.join()
        self.assertEqual({p.name: p.read_text() for p in private.iterdir()}, {"x": "private\n"})
        self.assertGreaterEqual(min(done.values()), 300, done)

    async def test_nobodys_change_is_overwritten(self):
        file = Path(self.project, "a.txt")
        there = await self.read("a.txt")
        file.write_text("the agent's\n")
        await self.refused("has changed since you opened it", "save_file", room_id=self.room, path="a.txt", text="mine\n", version=there["version"])
        await self.refused("already exists", "save_file", room_id=self.room, path="a.txt", text="mine\n")
        self.assertEqual(file.read_text(), "the agent's\n")
        there, sync = await self.read("a.txt"), os.fsync

        def meanwhile(fd):
            sync(fd)
            file.write_text("a later one\n")

        with mock.patch.object(os, "fsync", meanwhile):  # when it is as good as saved
            await self.refused("has changed since you opened it", "save_file", room_id=self.room, path="a.txt", text="mine\n", version=there["version"])
        self.assertEqual(file.read_text(), "a later one\n")
        there = await self.read("a.txt")
        file.unlink()
        await self.refused("No such file", "save_file", room_id=self.room, path="a.txt", text="mine\n", version=there["version"])
        await self.save("a.txt", "mine\n")
        there, rename = await self.read("a.txt"), os.rename

        def slowly(*args, **kwargs):
            time.sleep(0.1)
            rename(*args, **kwargs)

        with mock.patch.object(os, "rename", slowly):
            answers = await asyncio.gather(*(self.tab.post("save_file", room_id=self.room, path="a.txt", text=f"{n}\n", version=there["version"])
                                             for n in range(4)))
        self.assertEqual(sorted(a.status_code for a in answers), [200] + [409] * 3)  # of several tabs at once one wins, and the others are told
        self.assertEqual(await self.look(), [(".gitignore", "file"), ("a.txt", "file")])  # nothing is left behind
        if os.geteuid():  # root may write everything
            file.chmod(0o444)  # the human has closed it
            text, there = file.read_text(), await self.read("a.txt")
            await self.refused("Permission denied", "save_file", room_id=self.room, path="a.txt", text="mine\n", version=there["version"])
            self.assertEqual(file.read_text(), text)

    async def test_the_folders_that_are_closed_to_agents_are_closed_to_the_page(self):
        hub_home = Path(self.dir)
        (self.user / ".claude").mkdir()
        (self.user / ".claude" / ".credentials.json").write_text("{}")
        (self.user / "notes").write_text("x")
        with mock.patch.dict(os.environ, HOME="/"):  # both are from before a home folder was no project
            room, above = self.hub.create_room("user", str(self.user)), self.hub.create_room("above", str(hub_home.parent))
        self.assertEqual((await self.tab.do("read_file", room_id=room, path="notes"))["text"], "x")
        for path in (".claude", ".CLAUDE"):
            await self.refused("not opened here", "list_folder", room_id=room, path=path)
        await self.refused("not opened here", "read_file", room_id=room, path=".claude/.credentials.json")
        await self.refused("not opened here", "read_file", room_id=above, path=f"{hub_home.name}/agent-room.db")
        await self.refused("not opened here", "list_folder", room_id=self.plain)  # a room on the home itself
        self.assertIn(("a.txt", "file"), await self.look())

    async def test_an_agents_own_worktree(self):
        agent = await self.agent("a", start=False)
        await self.refused("no folder of its own", "list_folder", room_id=self.room, agent_id=agent)
        await self.hub.start_agent(agent)
        tree = Path(self.worktree(agent))
        (tree / "a.txt").write_text("the agent's\n")
        there = await self.read("a.txt", agent_id=agent)
        self.assertEqual((there["text"], (await self.read("a.txt"))["text"]), ("the agent's\n", "one\n"))
        await self.save("a.txt", "mine\n", there["version"], agent_id=agent)
        self.assertEqual(((tree / "a.txt").read_text(), Path(self.project, "a.txt").read_text()), ("mine\n", "one\n"))
        self.assertNotIn(".git", [name for name, _ in await self.look(agent_id=agent)])
        await self.refused("no folder of its own in this room", "list_folder", room_id=self.plain, agent_id=agent)
        os.rename(tree, moved := tree.parent / "moved")
        await self.refused("not a folder", "save_file", room_id=self.room, agent_id=agent, path="new", text="x")
        self.assertFalse(tree.exists())
        os.symlink(self.user, tree)
        for action, more in (("list_folder", {}), ("save_file", {"path": "new", "text": "x"})):
            await self.refused("not a folder, or a link", action, room_id=self.room, agent_id=agent, **more)
        os.unlink(tree), os.rename(moved, tree)

    async def test_only_the_signed_in_page_reaches_any_of_it(self):
        await self.agent("a")
        other = httpx2.AsyncClient(trust_env=False)
        self.addAsyncCleanup(other.aclose)
        cookie, secret = "; ".join(f"{c.name}={c.value}" for c in self.tab.http.cookies.jar), self.tab.http.headers["X-Agent-Room-Secret"]
        whole = {"Cookie": cookie, "X-Agent-Room-Secret": secret, "Origin": self.tab.origin}
        for action, args in NEW.items():
            url = f"{self.tab.at}api/{action}"
            for without in whole:
                headers = {k: v for k, v in whole.items() if k != without}
                self.assertIn((await other.post(url, headers=headers, content=json.dumps(args))).status_code, (401, 403), (action, without))
            self.assertEqual((await other.post(url, headers=whole | {"Origin": "http://127.0.0.1:1"}, content=json.dumps(args))).status_code, 403)
            self.assertEqual((await other.post(url, headers={"Authorization": f"Bearer {self.fakes['a'].token}", "Origin": self.tab.origin}, content=json.dumps(args))).status_code, 401)
            self.assertEqual((await other.get(url, headers=whole)).status_code, 404)
        self.assertEqual((self.hub.terminals, Path(self.project, "a.txt").read_text()), ({}, "one\n"))


class Terminals(Case):
    async def open(self, tab=None, rows=24, cols=80):
        number = await (tab or self.tab).do("open_terminal", room_id=self.room, rows=rows, cols=cols)
        await until(lambda: "> " in (tab or self.tab).printed.get(number, ""))
        return number

    async def run_(self, number, line, *words, timeout=10):
        """Type a line. Returns what is printed after it, up to the last of these words."""
        before = len(self.tab.printed[number])
        await self.tab.do("type_terminal", terminal_id=number, text=line + "\r")
        for word in words:
            await until(lambda: re.search(word, self.tab.printed[number][before + len(line):]), timeout)
        return self.tab.printed[number][before:]

    def session(self, number):
        """The shell's own process, and everything in its session."""
        shell = next(c for c in processes().items() if c[1].parent == os.getpid() and c[0] == c[1].session and c[1].name.lstrip("-") in ("bash", "sh"))[0]
        return shell, {n for n, p in processes().items() if p.session == shell}

    async def test_it_is_the_humans_login_shell_in_the_project(self):
        with mock.patch.dict(os.environ, {"VIRTUAL_ENV": "/hub", "AGENT_ROOM_HOME": self.dir, "PATH": "/hub/bin:" + os.environ["PATH"]}):
            t = await self.open()
        said = await self.run_(t, "pwd; tty; shopt login_shell; env | cut -d= -f1 | sort | tr '\\n' ' '; echo $PATH; echo do''ne", "done\r\n")
        self.assertIn(f"\r\n{os.path.realpath(self.project)}\r\n", said)
        self.assertRegex(said, r"/dev/(pts/|ttys)\d+\r\nlogin_shell +\ton")
        self.assertNotRegex(said, "VIRTUAL_ENV|AGENT_ROOM|/hub/bin")
        self.assertNotIn("job control", self.tab.printed[t])
        self.assertNotIn("roken pipe", await self.run_(t, "yes | head -1; echo st${PIPESTATUS[0]}", r"st\d+"))
        self.assertIn("st141", self.tab.printed[t])
        await self.run_(t, "sleep 60", "\r\n")
        await self.tab.do("type_terminal", terminal_id=t, text="\x03")  # Ctrl-C ends the program, not the shell
        await self.run_(t, "echo $?-\u00fc\U0001f600", "130-\u00fc\U0001f600")
        self.assertEqual((await self.tab.state())["terminals"], [{"id": t, "room": self.room, "code": None}])
        self.assertNotIn("PIPESTATUS", self.dump())  # nothing of it is stored

    async def test_its_size(self):
        t = await self.open(rows=30, cols=100)
        await self.run_(t, "trap 'echo now $(stty size)' WINCH; stty size", "30 100")
        await self.tab.do("resize_terminal", terminal_id=t, rows=41, cols=99)
        await until(lambda: "now 41 99" in self.tab.printed[t])
        for size in ({"rows": 0, "cols": 80}, {"rows": 24, "cols": 1001}, {"rows": "24", "cols": 80}, {"rows": True, "cols": 80}):
            await self.refused("1 to 1000", "resize_terminal", terminal_id=t, **size)
            await self.refused("1 to 1000", "open_terminal", room_id=self.room, **size)

    async def test_every_tab_shows_the_same_also_after_a_reload(self):
        t = await self.open()
        await self.run_(t, "echo be''fore", "before")
        other = await self.tab_()
        await until(lambda: t in other.printed)
        await other.do("type_terminal", terminal_id=t, text="echo af''ter\r")
        await until(lambda: "after\r\n> " in self.tab.printed[t] and self.tab.printed[t] == other.printed[t])

    async def test_a_flood_stops_nobody(self):
        t = await self.open()
        await self.tab.do("type_terminal", terminal_id=t, text="yes $(printf 'x%.0s' {1..70})\r")
        await until(lambda: len(self.tab.printed[t]) > terminal.KEEP)
        slowest, began, shell = 0, time.monotonic(), self.hub.terminals[t]
        while time.monotonic() - began < 2:
            one = time.monotonic()
            await self.tab.state()
            slowest = max(slowest, time.monotonic() - one)
            self.assertLessEqual(len(shell.kept), terminal.KEEP)
        self.assertLess(slowest, 0.5)
        with mock.patch.object(os, "read", lambda fd, most: b"y" * 4096), mock.patch.object(shell, "_print") as printed:
            shell._take(terminal.CHUNK)  # it ends, also with a program that is always quicker
        self.assertEqual(len(printed.call_args[0][0]), terminal.CHUNK)
        one = time.monotonic()
        await self.tab.do("type_terminal", terminal_id=t, text="\x03")
        await until(lambda: self.tab.printed[t].endswith("> "))
        self.assertLess(time.monotonic() - one, 3)
        self.assertRegex(shell.kept, "^x{70}\r\n")  # it is cut where a line begins
        late = await self.tab_()
        await until(lambda: late.printed.get(t, "").endswith("> "))
        self.assertLessEqual(len(late.printed[t]), terminal.KEEP + 100)  # and what the shell printed since

    async def test_a_program_that_reads_nothing(self):
        t = await self.open()
        await self.run_(t, "stty raw -echo; echo re''ady; sleep 60", "ready")
        most = "x" * (terminal.TYPED // 2)
        self.assertEqual((await self.tab.post("type_terminal", terminal_id=t, text=most)).status_code, 200)
        await self.refused("does not read", "type_terminal", terminal_id=t, text=most * 2)
        used = time.process_time()
        await asyncio.sleep(1)
        self.assertLess(time.process_time() - used, 0.5)  # it waits, and does not turn round and round

    async def test_a_long_paste_arrives_whole(self):
        t = await self.open()
        text = "".join(f"{n:07}\n" for n in range(60_000))  # 480 KB
        await self.run_(t, "stty -echo; echo re''ady; cat > pasted", "ready")
        await self.tab.do("type_terminal", terminal_id=t, text=text)
        await self.tab.do("type_terminal", terminal_id=t, text="\x04")
        await until(lambda: self.tab.printed[t].endswith("> "), 30)
        self.assertEqual(Path(self.project, "pasted").read_text(), text)

    LEFT = f"(trap '' HUP; exec sleep 61.5) & {apart('sleep 61.5')} & sh -c 'nohup sleep 61.5 >/dev/null 2>&1 &'; sleep 1; echo re''ady"

    async def busy(self):
        t = await self.open()
        await self.run_(t, self.LEFT, "ready")
        shell, ours = self.session(t)
        self.assertGreaterEqual(len(ours), 6)  # the shell, its watcher (two), and three that no hang-up ends
        return t, shell, ours

    async def test_with_the_shell_ends_what_it_has_started(self):
        t, _, ours = await self.busy()
        last = 900 if sys.platform == "darwin" else 9000  # a Mac's pty holds less
        with mock.patch.object(terminal, "PAUSE", 1):  # so that much is still to be read when it ends
            await self.tab.do("type_terminal", terminal_id=t, text=f"trap EXIT; seq 1 {last}; exit 3\r")
            await until(lambda: self.hub.terminals[t].code is not None)
        self.assertEqual(ours & processes().keys(), set())
        await until(lambda: f"\n{last}\r\n" in self.tab.printed[t])  # to the last line
        told = self.tab.told
        self.assertEqual((await self.tab.state())["terminals"], [{"id": t, "room": self.room, "code": 3}])
        self.assertGreater(told, 0)
        for action, more in (("type_terminal", {"text": "x"}), ("resize_terminal", {"rows": 9, "cols": 9})):
            await self.refused("has ended", action, terminal_id=t, **more)
        await self.tab.do("close_terminal", terminal_id=t)
        self.assertEqual((await self.tab.state())["terminals"], [])
        await self.refused("has ended", "close_terminal", terminal_id=t)

    async def test_a_folder_that_does_not_answer_holds_up_no_agent(self):
        """Such as one on a network that is gone. What stops agents and terminals has threads of its own."""
        answer = threading.Event()
        with mock.patch.object(files, "look", lambda *_: answer.wait(20)):
            asked = [asyncio.create_task(self.tab.post("list_folder", room_id=self.room)) for _ in range(40)]
            await asyncio.sleep(0.5)
            try:
                await asyncio.wait_for(asyncio.to_thread(int), 3)
                t = await asyncio.wait_for(self.open(), 5)
                await asyncio.wait_for(self.tab.do("close_terminal", terminal_id=t), 5)
            finally:
                answer.set()
            await asyncio.gather(*asked)

    async def test_what_is_cut_is_cut_softly(self):
        t = await self.open()
        await self.run_(t, "printf '\\e[?2004;1000h\\e[?25l'; seq 1 60000; echo do''ne", "done\r\n")
        at, text = self.hub.terminals[t].since(0)
        self.assertTrue("\x1b[?2004" in text[:60] and "\x1b[?1000h" in text[:60] and "\x1b[?25l" in text[:60], text[:80])  # how it wants a paste still counts
        self.assertEqual(at + len(text), self.hub.terminals[t].start + len(self.hub.terminals[t].kept))
        before = self.hub.terminals[t].start
        await self.run_(t, "printf '%0300000d'; echo; echo do''ne", "done\r\n")
        self.assertGreater(len(self.hub.terminals[t].kept), terminal.KEEP - 5000)  # one long line does not take all the others with it
        self.assertGreater(self.hub.terminals[t].start, before)

    async def test_as_on_a_mac_where_a_pty_reads_as_empty_once_its_shell_has_exited(self):
        t, other = await self.open(), await self.open()
        master, read, write, empty = self.hub.terminals[t].master, os.read, os.write, []

        def like_a_mac(fd, most):
            try:
                data = read(fd, most)
            except BlockingIOError:
                if fd != master or "\nbye\r\n" not in self.hub.terminals[t].kept:
                    raise
                data = b""
            if fd == master and not data:
                self.assertLess(len(empty), 1000, "it reads for ever")
                empty.append(fd)
            return data

        def refuse(fd, data):
            if fd == master and empty:
                raise OSError(5, "Input/output error")
            return write(fd, data)

        with mock.patch.object(os, "read", like_a_mac), mock.patch.object(os, "write", refuse):
            await self.tab.do("type_terminal", terminal_id=t, text="echo by''e; exit 4\r")
            await until(lambda: self.hub.terminals[t].code == 4)
            self.assertTrue(empty)
        self.assertIn("\nbye\r\n", self.tab.printed[t])
        await self.run_(other, "echo st''ill", "still")

    async def test_closing_it_ends_what_it_has_started(self):
        t, _, ours = await self.busy()
        before = len(os.listdir("/dev/fd"))
        await asyncio.gather(self.tab.do("close_terminal", terminal_id=t), self.tab.post("close_terminal", terminal_id=t))
        self.assertEqual(ours & processes().keys(), set())
        self.assertTrue((self.user / "left").exists())  # the shell had the time to say goodbye, and to save its history
        self.assertIn("nohup", (self.user / "history").read_text())
        self.assertLess(len(os.listdir("/dev/fd")), before)
        t = await self.open()
        shell, _ = self.session(t)
        await self.tab.do("type_terminal", terminal_id=t, text="trap EXIT; trap '' HUP; exec sleep 61.5\r")  # deaf to the hang-up
        await until(lambda: processes()[shell].name == "sleep")
        await self.tab.do("close_terminal", terminal_id=t)
        self.assertNotIn(shell, processes())
        await self.tab.do("close_terminal", terminal_id=await self.tab.do("open_terminal", room_id=self.room, rows=24, cols=80))  # at once
        self.assertEqual([n for n, p in processes().items() if p.parent == os.getpid() and p.name in ("bash", "sh")], [])

    async def test_the_end_of_the_hub_ends_it(self):
        _, _, ours = await self.busy()
        await self.hub.close()
        self.assertEqual(ours & processes().keys(), set())

    async def test_the_end_of_the_app_or_a_crash_of_the_hub_ends_it(self):
        for how in ("the app is gone", "the hub is killed"):
            with self.subTest(how):
                home = Path(self.dir, how.replace(" ", "-"))
                program = subprocess.Popen([sys.executable, "-m", "agent_room", "--app"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                           env=os.environ | {"AGENT_ROOM_HOME": str(home)}, start_new_session=True)
                self.addCleanup(program.stdout.close)
                self.addCleanup(lambda: program.poll() is None and program.kill())
                said = b""
                while not (found := re.search(rb"http://127\S+token=\S+", said)):
                    said += await asyncio.to_thread(os.read, program.stdout.fileno(), 4096)
                tab = await Tab.sign_in(found[0].decode())
                self.addAsyncCleanup(tab.close)
                room = await tab.do("create_room", name="code", project_path=self.project)
                t = await tab.do("open_terminal", room_id=room, rows=24, cols=80)
                await until(lambda: "> " in tab.printed.get(t, ""))
                await tab.do("type_terminal", terminal_id=t, text="trap EXIT; " + self.LEFT + "\r")
                await until(lambda: "ready\r\n> " in tab.printed[t])  # at the prompt a hang-up reaches the watcher too
                now = processes()
                shell = next(n for n, p in now.items() if p.parent == program.pid and n == p.session)
                ours = {n for n, p in now.items() if p.session == shell}
                self.assertGreaterEqual(len(ours), 6)
                program.kill() if how == "the hub is killed" else None
                program.stdin.close()
                await asyncio.to_thread(program.wait, 20)
                await until(lambda: not ours & processes().keys(), 5)

    async def test_what_cannot_be_started_says_so(self):
        with mock.patch.dict(os.environ, {"SHELL": "/no/shell"}):
            t = await self.tab.do("open_terminal", room_id=self.room, rows=24, cols=80)
            await until(lambda: self.hub.terminals[t].code)
        await until(lambda: "/no/shell" in self.tab.printed.get(t, "") or "No such file" in self.tab.printed.get(t, ""))
        (gone := self.outside / "gone").mkdir()
        room = self.hub.create_room("gone", str(gone))
        gone.rmdir()
        t = await self.tab.do("open_terminal", room_id=room, rows=24, cols=80)
        await until(lambda: "could not start the shell" in self.tab.printed.get(t, ""))

    async def test_there_are_not_more_than_eight(self):
        for _ in range(8):
            await self.tab.do("open_terminal", room_id=self.room, rows=24, cols=80)
        await self.refused("8 terminals are open", "open_terminal", room_id=self.room, rows=24, cols=80)
        self.assertEqual(len(self.hub.terminals), 8)

    async def test_nobody_else_can_open_it(self):
        """A program of the same user that may read every file, as an agent's sandbox lets it, reads nothing that is typed here."""
        t = await self.open()
        name = os.ttyname(self.hub.terminals[t].slave)
        self.assertEqual(os.stat(name).st_mode & 0o777, 0)
        self.assertIn("ok", await self.run_(t, "echo ok > /dev/tty; echo do''ne", "done"))  # the shell's own programs still have it


class Page(Repository, UiCase):
    """The panes of the Developer look. A script error, or anything that the content policy stops, fails each of these (UiCase)."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        shell = mock.patch.dict(os.environ, {"SHELL": "/bin/bash"})
        shell.start()
        self.addCleanup(shell.stop)
        (self.user / ".bash_profile").write_text("export BASH_SILENCE_DEPRECATION_WARNING=1; PS1='> '\n")
        os.mkdir(f"{self.project}/src")
        self.disk = Path(self.project, "src", "snake.js")
        self.disk.write_text("const size = 20;\n")
        self.hub.set_look("developer")
        self.page.on("dialog", self.answer)
        self.asked_to, self.agree = [], True
        await self.page.locator(".room", has_text="code").click()
        await expect(self.page.locator("#tree")).to_contain_text("a.txt")

    async def answer(self, dialog):
        self.asked_to.append(dialog.type)
        await (dialog.accept() if self.agree else dialog.dismiss())

    async def file(self, name="snake.js", folder="src"):
        """Open a file with the list. The keyboard is in it then."""
        if folder and not await self.page.locator("#tree details[open]").count():
            await self.page.locator("#tree summary", has_text=folder).click()
        await self.page.locator("#tree button", has_text=name).click()
        await expect(self.page.locator(".editor:not([hidden]) .cm-content")).to_be_focused()

    async def scroll(self, wanted):
        """Far down in the file, to a line that has this text. The editor may miss a scroll that comes before it has been drawn once."""
        line = self.page.locator(".editor:not([hidden]) .cm-line", has_text=wanted)
        for n in range(50):
            await self.page.locator(".editor:not([hidden]) .cm-scroller").evaluate("(el, top) => { el.scrollTop = top; }", 8000 + n % 2)
            await asyncio.sleep(0.1)
            if await line.count():
                return line
        self.fail(f"{wanted!r} is not drawn")

    async def text(self, wanted):
        await expect(self.page.locator(".editor:not([hidden]) .cm-content")).to_have_text(wanted)

    async def terminal(self):
        await self.press(self.page, "Open a terminal")
        await self.printed("^> *$")
        await expect(self.page.locator(".xterm-helper-textarea")).to_be_focused()  # it prints a moment before it has the keyboard

    async def printed(self, wanted, timeout=8000):
        """The last lines of the terminal in view, without the empty ones."""
        shown = """[...document.querySelectorAll(".screen:not([hidden]) .xterm-rows > div")].map((e) => e.textContent.trimEnd()).join("\\n").trimEnd()"""
        for _ in range(timeout // 50):
            text = await self.page.evaluate(shown)
            if re.search(wanted, text):
                return
            await asyncio.sleep(0.05)
        self.fail(f"{text!r} is not {wanted!r}")

    async def test_a_file_is_edited_and_saved_and_what_an_agent_changes_is_never_overwritten_by_accident(self):
        page = self.page
        await self.file()
        await page.keyboard.type("// mine ")
        await expect(page).to_have_title("● Agent Room")
        await page.keyboard.press("ControlOrMeta+s")
        await expect(page).to_have_title("Agent Room")
        self.assertEqual(self.disk.read_text(), "// mine const size = 20;\n")
        held = asyncio.Event()

        async def later(route):
            await held.wait()
            await route.continue_()

        await page.route("**/api/save_file", later)
        await page.keyboard.type("a")
        await page.keyboard.press("ControlOrMeta+s")
        await page.keyboard.type("b")  # not in what is being saved
        held.set()
        await until(lambda: self.disk.read_text() == "// mine aconst size = 20;\n")
        await asyncio.sleep(0.3)
        await expect(page).to_have_title("● Agent Room")
        await page.keyboard.press("ControlOrMeta+s")
        await expect(page).to_have_title("Agent Room")
        await page.unroute("**/api/save_file")
        self.disk.write_text("const size = 1;\n")  # nothing here is unsaved: when the hub next has news, the page shows what is there now
        self.hub.create_agent(self.room, "bob", "codex", "sim", "strict")
        await self.text("const size = 1;")
        await page.keyboard.press("ControlOrMeta+z")  # what the human typed before is not what this takes back
        await self.text("const size = 1;")
        await page.keyboard.type("x")
        self.disk.write_text("const size = 2;\n")
        await page.keyboard.press("ControlOrMeta+s")
        await expect(page.locator("#theirs")).to_contain_text("has changed on disk")
        self.assertEqual(self.disk.read_text(), "const size = 2;\n")
        await asyncio.sleep(0.6)  # what comes within half a second is one step for undo
        await self.press(page, "Take the one on disk")
        await self.text("const size = 2;")
        await page.keyboard.press("ControlOrMeta+z")
        await self.text(re.compile("x.*= 1;"))  # the human asked for that, and can take it back
        await page.keyboard.press("ControlOrMeta+Shift+Z")
        await self.text("const size = 2;")
        await page.keyboard.type("y")
        self.disk.write_text("const size = 3;\n")
        await page.keyboard.press("ControlOrMeta+s")
        await self.press(page, "Save mine")
        await expect(page.locator("#theirs")).to_be_hidden()
        self.assertRegex(self.disk.read_text(), "(?s)y.* = 2;|= 2;.*y")
        self.disk.unlink()
        await page.keyboard.press("End")
        self.hub.create_agent(self.room, "eve", "codex", "sim", "strict")
        await expect(page.locator("#theirs")).to_contain_text("no longer there")
        self.agree = False
        await page.locator(".editor:not([hidden]) .cm-content").press("z")
        await self.press(page, "Close it")
        self.assertEqual(self.asked_to, ["confirm"])
        self.disk.write_bytes(b"\xff")
        self.hub.create_agent(self.room, "ann", "codex", "sim", "strict")
        await expect(page.locator("#theirs")).to_contain_text("can't be opened now: snake.js is not text in UTF-8.")
        self.disk.unlink()
        await self.press(page, "Save mine")
        await until(self.disk.exists)

    async def test_what_an_agent_changes_moves_neither_the_lines_in_view_nor_the_cursor(self):
        page, lines = self.page, [f"const line{n} = {n};" if n % 5 else "" for n in range(1, 801)]
        in_view = """() => { const editor = [...document.querySelectorAll(".editor")].find((el) => !el.hidden).shadowRoot, top = editor.querySelector(".cm-scroller").getBoundingClientRect().top;
            return [...editor.querySelectorAll(".cm-line")].filter((el) => el.getBoundingClientRect().bottom > top + 1 && el.textContent)[0].textContent; }"""
        self.disk.write_text("\n".join(lines))
        await self.file()
        await (await self.scroll("const line411 ")).click()
        first = await page.evaluate(in_view)
        self.assertRegex(first, "line40")
        for n, change in enumerate((lambda now: [*now, "the end"], lambda now: ["a header"] * 40 + now, lambda now: ["new" if "line3 " in line or "line612 " in line else line for line in now])):
            lines = change(lines)
            self.disk.write_text("\n".join(lines))
            self.hub.create_agent(self.room, f"bob{n}", "codex", "sim", "strict")
            async with page.expect_response(lambda answer: "read_file" in answer.url):
                pass
            await asyncio.sleep(0.5)
            self.assertEqual(await page.evaluate(in_view), first)
        await page.keyboard.press("End")
        await page.keyboard.type(" // HERE")
        self.disk.write_text("\n".join(["another"] * 7 + lines))
        await page.keyboard.press("ControlOrMeta+s")
        await self.press(page, "Take the one on disk")
        await asyncio.sleep(0.5)
        self.assertEqual(await page.evaluate(in_view), first)
        await page.keyboard.type(" // HERE")
        await page.keyboard.press("ControlOrMeta+s")
        await until(lambda: "const line411 = 411; // HERE\n" in self.disk.read_text())

    async def test_a_file_that_changes_while_it_is_out_of_view_keeps_its_place(self):
        page, lines = self.page, [f"const line{n} = {n};" for n in range(1, 801)]
        self.disk.write_text("\n".join(lines))
        await page.set_viewport_size({"width": 1000, "height": 800})
        await page.locator("#views").get_by_text("Code").click()
        await self.file()
        await expect(await self.scroll("const line410 ")).to_be_in_viewport()
        await page.locator("#views").get_by_text("Chat").click()
        self.disk.write_text("\n".join(["a header"] * 40 + lines))
        async with page.expect_response(lambda answer: "read_file" in answer.url):
            self.hub.create_agent(self.room, "bob", "codex", "sim", "strict")
        await asyncio.sleep(0.5)
        await page.locator("#views").get_by_text("Code").click()
        await expect(page.locator(".cm-lineNumbers")).to_contain_text("450")  # what is new is there
        await expect(page.locator(".cm-line", has_text="const line410 ")).to_be_in_viewport()

    async def test_the_file_in_view_is_saved_and_closed_wherever_the_keyboard_is(self):
        page = self.page
        text = page.locator(".editor:not([hidden]) .cm-content")
        Path(self.project, "b.txt").write_text("two")
        await self.file("b.txt", None)
        await self.file("a.txt", None)
        await self.file()
        await self.press(page.locator("#tabs"), "b.txt")
        await self.press(page, "Close snake.js")  # in the background
        await self.text("two")
        await expect(text).to_be_focused()
        await page.keyboard.type("x")
        await self.press(page, "Save")
        await expect(page.locator("#save")).to_be_disabled()
        await page.keyboard.type("y")  # the keyboard is still there
        await page.get_by_label("Message", exact=True).click()
        await page.keyboard.press("ControlOrMeta+s")
        await until(lambda: Path(self.project, "b.txt").read_text() == "xytwo")
        await text.press("z")
        Path(self.project, "b.txt").write_text("other")
        await page.keyboard.press("ControlOrMeta+s")
        await self.press(page, "Save mine")
        await page.keyboard.type("!")
        await self.text("xyz!two")
        self.agree = False
        await page.keyboard.press("ControlOrMeta+w")
        await until(lambda: self.asked_to == ["confirm"])
        await self.text("xyz!two")
        self.agree = True
        await self.terminal()
        await page.keyboard.type("echo a b")
        await page.keyboard.press("Control+w")  # the shell's own: it takes a word back
        await page.keyboard.type("c\n")
        await self.printed("echo a c\na c\n")
        await self.text("xyz!two")
        await self.press(page, "Default")
        await expect(page.locator("#code")).to_be_hidden()
        await page.keyboard.press("ControlOrMeta+w")
        await self.press(page, "Developer")
        await expect(page.locator("#code")).to_be_visible()
        await self.text("xyz!two")
        await page.get_by_label("Message", exact=True).focus()
        await page.keyboard.press("ControlOrMeta+w")
        await self.text("one")
        await page.keyboard.press("ControlOrMeta+w")
        await expect(page.locator("#no-file")).to_be_visible()
        await page.keyboard.press("ControlOrMeta+w")
        self.assertEqual(self.asked_to, ["confirm"] * 2)

    async def test_a_click_on_a_terminals_name_brings_it_back(self):
        page = self.page
        await self.terminal()
        await page.get_by_role("button", name="Show the terminals").click()
        await expect(page.locator("#screens")).to_be_hidden()
        await page.get_by_role("button", name="Terminal 1", exact=True).click()
        await expect(page.locator(".xterm-helper-textarea")).to_be_focused()
        await page.keyboard.type("echo he''re\n")
        await self.printed("^here$|\nhere\n")

    async def test_the_list_of_files_stays_as_the_human_left_it(self):
        page = self.page
        agent_id = await self.launch("bob", "codex")
        Path(self.project, "src", "deep").mkdir()
        Path(self.worktree(agent_id), "lib").mkdir()
        Path(self.worktree(agent_id), "lib", "x.js").write_text("")
        await page.locator("#tree summary", has_text="src").click()
        await page.locator("#tree summary", has_text="deep").click()
        await page.get_by_label("Whose files").select_option("bob's copy")
        await page.locator("#tree summary", has_text="lib").click()
        await page.locator(".room", has_text="demo").click()
        await expect(page.locator("#tree details")).to_have_count(0)
        await page.locator(".room", has_text="code").click()
        await expect(page.locator("#tree button", has_text="x.js")).to_be_visible()
        await expect(page.get_by_label("Whose files").locator("option:checked")).to_have_text("bob's copy")
        await page.get_by_label("Whose files").select_option("Your folder")
        await expect(page.locator("#tree button", has_text="snake.js")).to_have_attribute("title", "snake.js")
        await expect(page.locator("#tree details[open]")).to_have_count(2)
        await page.locator("#tree summary", has_text="src").click()
        await expect(page.locator("#tree button", has_text="snake.js")).to_be_hidden()
        for path in ("src/player.js", "new/folder/plan.md"):  # one there and closed, and one that is made with it
            await self.press(page, "New file")
            dialog = page.get_by_role("dialog", name="New file")
            await dialog.get_by_role("textbox").fill(path)
            await self.press(dialog, "Create file")
            await expect(page.locator("#tree button", has_text=path.split("/")[-1])).to_be_visible()

    async def test_the_names_of_the_looks_fit_beside_a_scroll_bar(self):
        browser = await self.browser.browser_type.launch(ignore_default_args=["--hide-scrollbars"])  # one that takes room, as on a Mac with a mouse
        self.addAsyncCleanup(browser.close)
        page = await browser.new_page(viewport={"width": 1280, "height": 560})
        await page.goto(self.server.ui.invite())
        await page.locator(".room", has_text="code").click()
        await expect(page.locator("#tree")).to_contain_text("a.txt")
        side, names = await page.evaluate("[document.querySelector('#side'), ...document.querySelectorAll('#looks button')].map((el) => [el.offsetWidth - el.clientWidth, el.scrollHeight - el.clientHeight, el.scrollWidth - el.clientWidth]).reduce((all, one, n) => { all[Number(n > 0)].push(one); return all; }, [[], []])")
        self.assertGreater(side[0][0], 5)  # the bar is there
        self.assertEqual(names, [[0, 0, 0]] * 3)

    async def test_what_is_not_saved_is_not_lost_without_a_question(self):
        page = self.page
        await self.file()
        await page.keyboard.type("x")
        self.agree = False
        await self.press(page, "Close snake.js")
        await self.text("xconst size = 20;")
        await page.evaluate("setTimeout(() => location.reload())")
        await until(lambda: self.asked_to == ["confirm", "beforeunload"])
        await self.text("xconst size = 20;")
        await self.file("a.txt", None)
        await expect(page).to_have_title("● Agent Room")  # the text in the tab behind
        await page.locator(".room", has_text="demo").click()
        await expect(page.locator(".editor:not([hidden])")).to_have_count(0)  # another project's file is not in view
        await expect(page).to_have_title("● Agent Room")
        await page.locator(".room", has_text="code").click()
        await self.press(page.locator("#tabs"), "snake.js")
        await self.text("xconst size = 20;")
        self.agree = True
        await self.press(page, "Close snake.js")
        await self.text("one")
        self.assertEqual(self.disk.read_text(), "const size = 20;\n")
        await page.reload()
        self.assertEqual(self.asked_to, ["confirm", "beforeunload", "confirm"])

    async def test_a_new_file_and_an_agents_own_copy(self):
        page = self.page
        agent_id = await self.launch("bob", "codex")
        await self.press(page, "New file")
        dialog = page.get_by_role("dialog", name="New file")
        await dialog.get_by_role("textbox").fill("a.txt")
        await self.press(dialog, "Create file")
        await self.seen(dialog.get_by_role("alert"), "already exists")
        await dialog.get_by_role("textbox").fill("docs/plan.md")
        await self.press(dialog, "Create file")
        await expect(page.locator("#crumb")).to_have_text("docs / plan.md")
        await page.keyboard.type("# Plan")
        await page.keyboard.press("ControlOrMeta+s")
        await until(lambda: Path(self.project, "docs/plan.md").read_text() == "# Plan")
        Path(self.worktree(agent_id), "a.txt").write_text("bob's\n")
        await page.get_by_label("Whose files").select_option("bob's copy")
        await expect(page.locator("#tree summary")).to_have_count(0)  # neither folder is in a commit
        await self.file("a.txt", None)
        await self.text("bob's")
        await expect(page.locator("#owner")).to_have_text("bob's copy")
        await expect(page.locator("#tabs [aria-current=true]")).to_have_text("a.txt (bob)")  # the human's own can be open beside it
        await page.get_by_label("Whose files").select_option("Your folder")
        await page.locator(".editor:not([hidden]) .cm-content").focus()
        await page.keyboard.type("mine and ")
        await page.keyboard.press("ControlOrMeta+s")  # it goes to where the text came from, and not to the folder in the list
        await expect(page).to_have_title("Agent Room")
        self.assertEqual([Path(p, "a.txt").read_text() for p in (self.worktree(agent_id), self.project)], ["mine and bob's\n", "one\n"])

    async def test_a_terminal_runs_what_the_human_types_and_is_there_after_a_reload(self):
        page = self.page
        self.assertEqual(len(self.hub.terminals), 0)  # none starts by itself
        await self.terminal()
        await page.keyboard.type("pwd; seq 1 30000; echo do''ne ü\n")
        await self.printed("\n29999\n30000\ndone ü\n>$", 20000)
        await page.keyboard.type("printf '\\033[c'; cat > got\n")  # a program asks what terminal this is. xterm.js answers, once
        await until(lambda: Path(self.project, "got").exists())
        await asyncio.sleep(0.3)
        await page.keyboard.press("Enter")
        await page.keyboard.press("Control+d")
        await until(lambda: Path(self.project, "got").read_text().count("[?1;2c") == 1)
        await until(lambda: self.hub.terminals[1].kept.endswith("> "))  # or the reload takes back the Control D, which is still on its way
        await page.reload()
        await self.printed("done ü\n.*cat > got")
        await page.get_by_label("Terminal 1", exact=False).last.focus()
        await page.keyboard.type("cat > again\n")
        await until(lambda: Path(self.project, "again").exists())
        await asyncio.sleep(0.3)
        await page.keyboard.type("only this\n")
        await page.keyboard.press("Control+d")
        await until(lambda: Path(self.project, "again").read_text() == "only this\n")
        before = await page.evaluate("document.querySelectorAll('.xterm-rows > div').length")
        await page.set_viewport_size({"width": 1280, "height": 600})
        await page.get_by_role("separator", name="Height of the terminals").focus()
        for _ in range(3):
            await page.keyboard.press("ArrowUp")
        await until(lambda: self.hub.terminals[1].code is None)
        await page.wait_for_function("(n) => document.querySelectorAll('.xterm-rows > div').length > n", arg=before)
        for _ in range(100):  # the page may still be at the second of the three
            rows = await page.evaluate("document.querySelectorAll('.xterm-rows > div').length")
            if (told := os.get_terminal_size(self.hub.terminals[1].slave).lines) == rows:
                break
            await asyncio.sleep(0.05)
        self.assertEqual(told, rows)
        await self.press(page, "Another terminal")
        await self.printed("^> *$")
        await self.press(page, "End terminal 1")
        await self.press(page, "End terminal 2")
        await expect(page.get_by_role("button", name="Open a terminal")).to_be_visible()
        await until(lambda: not self.hub.terminals)

    async def test_a_terminal_keeps_its_text_the_order_of_the_keys_and_to_itself(self):
        page = self.page
        await self.terminal()
        first = True

        async def slowly(route):
            nonlocal first
            if first:
                first = False
                await asyncio.sleep(0.5)
            await route.continue_()

        await page.route("**/api/type_terminal", slowly)
        await page.keyboard.type("echo ab''cdef\n")
        await self.printed("^> echo ab''cdef\nabcdef\n>$")
        self.server.ui.ending = True  # the stream of changes ends, as when a laptop sleeps
        await self.seen(page.locator("#offline"), "Disconnected.")
        self.server.ui.ending = False
        await expect(page.locator("#offline")).to_be_hidden(timeout=10000)
        await self.printed("^> echo ab''cdef\nabcdef\n>$")  # once, and not twice
        box = page.get_by_label("Message", exact=True)
        await box.focus()
        self.hub.create_agent(self.room, "eve", "codex", "sim", "strict")
        await expect(page.locator("#live")).to_contain_text("eve")
        await asyncio.sleep(0.3)
        await expect(box).to_be_focused()  # news takes the keyboard from nobody
        await page.locator(".xterm-helper-textarea").focus()
        await page.keyboard.type("clear; printf '\\033]8;;https://example.com/\\033\\\\press this\\033]8;;\\033\\\\\\n'\n")
        await self.printed(r"^press\sthis\n>$")
        await page.locator(".xterm-rows > div").first.click(force=True, position={"x": 20, "y": 5})
        await asyncio.sleep(0.5)
        self.assertEqual((self.asked_to, len(page.context.pages)), ([], 1))  # a link that a program prints opens nothing
        await page.locator(".room", has_text="demo").click()
        await expect(page.get_by_role("button", name="Open a terminal")).to_be_visible()  # that one belongs to the other project

    async def test_no_key_for_the_terminal_or_the_editor_answers_a_request(self):
        page = self.page
        agent_id = await self.launch("bob", "codex")
        await self.terminal()
        _, rid, card = await self.request(agent_id, command="make")
        for _ in range(3):
            await page.keyboard.type("y\n ")
        await self.file("a.txt", None)
        await page.keyboard.type("y\n ")
        self.assertEqual(self.record(rid)[0], "pending")
        await expect(page.locator("#needs")).to_have_text("1 needs you")
        await page.keyboard.press("Control+Backquote")
        await expect(page.locator(".xterm-helper-textarea")).to_be_focused()
        await page.keyboard.press("Control+Backquote")
        await expect(page.locator(".editor .cm-content")).to_be_focused()
        await page.locator("#needs").click()
        await page.keyboard.press("Enter")
        await page.keyboard.press("Space")
        self.assertEqual(self.record(rid)[0], "pending")  # the keyboard is on the request itself, and on none of its buttons
        await self.press(card, "Allow")
        await self.seen(card, "Allowed by you")
        await expect(page.locator("#needs")).to_be_disabled()

    async def test_a_narrow_window_shows_the_chat_or_the_code(self):
        page = self.page
        await page.set_viewport_size({"width": 1024, "height": 700})
        agent_id = await self.launch("bob", "codex")
        await expect(page.locator("#code")).to_be_hidden()
        await page.keyboard.press("Control+`")
        await self.terminal()
        await page.keyboard.press("Control+`")  # no file is open: the only way out leads to the chat
        await expect(page.get_by_label("Message", exact=True)).to_be_focused()
        await self.file("a.txt", None)
        await expect(page.locator("main")).to_be_hidden()
        _, rid = await self.ask(agent_id, "commandExecution", command="make")
        card = self.card(rid)
        await asyncio.sleep(1)
        await page.evaluate("$('needs').click(); requestAnimationFrame(() => requestAnimationFrame(() => viewed.querySelector('.allow').click()))")
        await expect(card).to_be_visible()
        await expect(page.locator("#code")).to_be_hidden()
        await asyncio.sleep(0.7)
        self.assertEqual(self.record(rid)[0], "pending")  # that press came before the screen had shown the request
        await self.press(card, "Deny")
        await self.seen(card, "Denied by you")
        await page.locator("#views").get_by_text("Code").click()
        _, rid = await self.ask(agent_id, "commandExecution", command="make again")
        await page.set_viewport_size({"width": 1300, "height": 700})  # the window itself brings the chat back, and the request with it
        await self.card(rid).get_by_role("button", name="Allow", exact=True).evaluate("(el) => el.click()")
        await asyncio.sleep(0.3)
        self.assertEqual(self.record(rid)[0], "pending")
        for width, height in ((1440, 900), (1200, 700), (1199, 700), (832, 600), (700, 560)):
            await page.set_viewport_size({"width": width, "height": height})
            self.assertEqual(await page.evaluate("[document.documentElement.scrollWidth, document.querySelector('#live').scrollWidth]"), [width, width])
        await expect(page.locator("#files")).to_be_hidden()  # the page is one column there

    async def test_a_terminal_that_has_ended_keeps_quiet(self):
        asked = []
        await self.terminal()
        await self.page.keyboard.type("exit\n")
        await self.seen(self.page.locator("#term-ended"), "This shell has ended.")
        self.page.on("request", lambda request: asked.append(request.url))
        await self.page.keyboard.type("x")  # the line about it makes the pane smaller
        await self.seen(self.page.locator("#term-error"), "that terminal has ended")
        await asyncio.sleep(1)
        self.assertLess(len([url for url in asked if url.endswith("_terminal")]), 5)
        await self.seen(self.page.locator("#term-error"), "that terminal has ended")

    async def test_what_an_agent_wrote_holds_up_or_disguises_nothing(self):
        page = self.page
        (self.disk.parent / "x.\u202egpj.sh").write_text("\x1b[2000000000S\x1b[2000000000Lstill here\x1b]10;#000000\x07\n")
        (self.disk.parent / "y.constructor").write_text("built")
        await self.file("y.constructor")
        await self.text("built")
        await page.locator("#tree button", has_text=".sh").click()
        await expect(page.locator("#crumb")).to_have_text("src / x.\\u202egpj.sh")
        await expect(page.locator("#tree")).to_contain_text("x.\\u202egpj.sh")
        await self.terminal()
        await page.keyboard.type("cat src/x*\n")
        await self.printed("still here")
        # The end of a paste, or an interrupt, in what is pasted: the shell would take the rest as typed, with its Enter.
        await page.keyboard.type("printf '\\033[?2004h'; echo re''ady; cat > pasted\n")  # as zsh does, and not the old bash of a Mac
        await self.printed("ready")
        await page.evaluate("""() => { const data = new DataTransfer(); data.setData("text/plain", "echo one\\x1b[201~\\x03\\x1c\\x1a\\ntouch pasted\\n");
            document.activeElement.dispatchEvent(new ClipboardEvent("paste", { clipboardData: data, bubbles: true, cancelable: true })); }""")
        await page.keyboard.press("Enter")
        await page.keyboard.press("Control+d")
        await until(lambda: Path(self.project, "pasted").read_text().endswith("\x1b[201~\n"))
        self.assertEqual(Path(self.project, "pasted").read_text(), "\x1b[200~echo one[201~\ntouch pasted\n\x1b[201~\n")  # one end, and that is its own

    async def test_a_key_right_after_a_reload_is_not_lost(self):
        """What the hub has kept is still being drawn then, and xterm.js must not answer what is asked in it."""
        await self.terminal()
        await self.page.keyboard.type("seq 1 60000; cat > got\n")
        await until(Path(self.project, "got").exists)
        await self.page.reload()
        await self.page.locator(".xterm-helper-textarea").focus()
        await self.page.keyboard.type("all of it\n")
        await until(lambda: Path(self.project, "got").read_text() == "all of it\n")

    async def test_a_request_is_answered_while_a_terminal_is_flooded(self):
        page = self.page
        agent_id = await self.launch("bob", "codex")
        await self.terminal()
        rows = os.get_terminal_size(self.hub.terminals[1].slave).lines
        Path(self.project, "flood.py").write_text(f"import sys\nwhile 1: sys.stdout.write('\\x1b[H\\x1b[{rows}L' * 50)\n")  # the slowest thing to draw
        await page.keyboard.type("python3 flood.py\n")
        await asyncio.sleep(2)
        _, rid, card = await self.request(agent_id, command="make")
        await self.press(card, "Allow")
        await self.seen(card, "Allowed by you")
        await page.locator(".xterm-helper-textarea").focus()
        await page.keyboard.press("Control+c")
        await page.keyboard.type("echo do''ne\n")
        await self.printed("\ndone", 30000)

    async def test_what_comes_late_takes_no_keyboard(self):
        page, message = self.page, self.page.get_by_label("Message", exact=True)

        async def late(route):
            await asyncio.sleep(1)
            await route.continue_()

        await page.route("**/vendor/codemirror.js", late)
        await page.route("**/api/open_terminal", late)
        for what in (page.locator("#tree button", has_text="a.txt"), page.get_by_role("button", name="Open a terminal")):
            await message.fill("")
            await what.click()
            await message.click()
            await page.keyboard.type("look at the parser again", delay=70)
            await expect(message).to_have_value("look at the parser again")
        await self.text("one")
        await self.printed("^> *$")

    async def test_the_keyboard_is_back_once_the_hub_is(self):
        await self.terminal()
        for where in (self.page.locator(".xterm-helper-textarea"), self.page.get_by_label("Message", exact=True)):
            await where.focus()
            await self.page.evaluate("offline(LOST)")
            await expect(where).not_to_be_focused()
            await self.page.evaluate("refresh()")
            await expect(where).to_be_focused()

    async def test_a_text_that_an_agent_makes_hard_to_color(self):
        Path(self.project, "plan.md").write_text("# Plan\n")
        self.hub.create_agent(self.room, "bob", "codex", "sim", "strict")
        await self.file("plan.md", None)
        Path(self.project, "plan.md").write_text("*a_" * 100_000)
        self.hub.create_agent(self.room, "eve", "codex", "sim", "strict")
        await expect(self.page.locator(".editor:not([hidden]) .cm-content")).to_contain_text("*a_*a_", timeout=10000)
        began = time.monotonic()
        await self.page.evaluate("1")
        self.assertLess(time.monotonic() - began, 1)

    async def test_many_files_are_one_stop_for_tab_and_the_one_opened_has_its_tab_in_view(self):
        for n in range(20):
            (self.disk.parent / f"module_number_{n}.js").write_text(f"{n}\n")
        await self.page.locator("#tree summary", has_text="src").click()
        for n in range(20):
            await self.page.locator("#tree button", has_text=f"module_number_{n}.js").click()
            await self.text(f"{n}")
        await expect(self.page.locator("#tabs [aria-current=true]")).to_be_in_viewport(ratio=1)
        await self.page.get_by_label("Whose files").focus()
        await self.press_keys("Tab", "Tab", "Tab")
        self.assertFalse(await self.page.evaluate("document.activeElement.closest('#tree') !== null"))

    async def press_keys(self, *keys):
        for key in keys:
            await self.page.keyboard.press(key)

    async def test_the_other_looks_have_no_panes_and_do_not_load_them(self):
        asked = []
        self.page.on("request", lambda request: asked.append(request.url.rpartition("/")[2]))
        self.hub.set_look("vibe")
        await expect(self.page.locator("#code")).to_be_hidden()
        await self.page.reload()
        await expect(self.page.get_by_label("Message", exact=True)).to_be_enabled()
        await expect(self.page.locator("#files, #code, #term, #bar, #grip, #views").locator("visible=true")).to_have_count(0)
        self.assertFalse({"developer.js", "editor.js", "xterm.mjs", "codemirror.js"} & set(asked))


if __name__ == "__main__":
    import unittest
    unittest.main()
