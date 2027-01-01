"""Getting a project from its address, and choosing a folder in the app (ARCHITECTURE.md §10.1, §11). No network: GitHub is a folder or a server made here.

    uv run --locked --group ui python -m unittest -v tests.projects
"""
import asyncio
import http.server
import re
import shutil
import threading
from pathlib import Path
from unittest import mock

from playwright.async_api import expect

from agent_room import verify
from agent_room.hub import HubError

from .m3_ui import UiCase
from .m4_verify import Repository
from .util import HubCase, until


class Get(Repository, HubCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.commit("echo two > a.txt")
        self.github = self.outside / "github"
        self.sh(f"mkdir -p {self.github}/ada && git clone -q --bare . {self.github}/ada/parser")
        self.into = self.user / "Agent-Room"

    def instead(self, address=None):
        """Git takes this for https://github.com, over any protocol."""
        return mock.patch.object(verify, "ONLINE", ("-c", "credential.helper=", "-c", "protocol.allow=always",
                                                    "-c", f"url.{address or f'file://{self.github}/'}.insteadOf=https://github.com/"))

    async def refused(self, address, why):
        with self.assertRaisesRegex(HubError, why):
            await self.hub.get_project(address)
        self.assertEqual(list(Path(self.dir).glob("new/*")), [])

    async def test_a_project_comes_with_all_of_its_history_and_can_be_a_room(self):
        with self.instead():
            folder = await self.hub.get_project(" https://github.com/ada/parser.git ")
            self.assertEqual(folder, str(self.into / "github.com+ada+parser"))
            self.assertEqual(self.sh("git rev-list --count HEAD; git status --short; cat a.txt", folder), "2\ntwo")
            self.assertEqual([p.name for p in self.into.iterdir()], ["github.com+ada+parser"])
            self.room = self.hub.create_room("parser", folder)
            agent = await self.agent("p")
            self.assertTrue(self.hub.agent(agent)["branch"])
            await self.refused("https://github.com/ada/parser", already := re.escape(f"already. To use it as it is there, enter its folder: {folder}"))
            shutil.rmtree(folder)
            got = await asyncio.gather(*(self.hub.get_project("github.com/ada/parser") for _ in range(2)), return_exceptions=True)
            self.assertEqual(sorted(type(g).__name__ for g in got), ["HubError", "str"])  # Cancel, and then once more
            self.assertRegex(str(next(g for g in got if isinstance(g, HubError))), already)

    async def test_a_mac_without_git_says_what_to_install(self):
        there = self.outside / "bin"
        there.mkdir()
        (there / "git").write_text("#!/bin/sh\necho 'xcode-select: note: No developer tools were found, requesting install.' >&2; exit 1\n")
        (there / "git").chmod(0o755)
        self.hub.set_commands(self.room, "true")
        with mock.patch.dict("os.environ", PATH=f"{there}:/usr/bin:/bin"):
            await self.refused("https://github.com/ada/parser", "^this Mac has no git yet")
            with self.assertRaisesRegex(HubError, "^this Mac has no git yet"):
                await self.hub.verify(self.room, "main")

    async def test_a_home_folder_is_no_project(self):
        """Without git, agents would work on everything in it. A room that has it from before does not start."""
        (link := self.outside / "link").symlink_to(self.user)
        for folder in (self.user, self.user.parent, "/", link, "~"):
            with self.assertRaisesRegex(HubError, "is your home folder, or a folder around it"):
                self.hub.create_room("all", str(folder))
        (inside := self.user / "notes").mkdir()
        self.room = self.hub.create_room("notes", str(inside))
        agent = await self.agent("n")
        await self.hub.stop_agent(agent)
        with mock.patch.dict("os.environ", HOME=str(inside)), self.assertRaisesRegex(HubError, "failed to start: .* is your home folder"):
            await self.hub.start_agent(agent)
        self.sh("git init -q", self.user)  # its agents get a copy each
        self.hub.create_room("settings", str(self.user))

    async def test_no_project_can_say_where_the_next_one_goes(self):
        (self.user / ".config").mkdir(exist_ok=True)
        self.commit(f"ln -s {self.user}/.config sub")
        self.sh(f"mkdir -p {self.github}/ada/project/sub && git clone -q --bare . {self.github}/ada/project.git && git clone -q --bare . {self.github}/ada/project/sub/git")
        with mock.patch.object(verify, "ONLINE", ("-c", "protocol.allow=always", "-c", f"url.file://{self.github}/.insteadOf=https://git.example.org/")):
            await self.hub.get_project("git.example.org/ada/project")
            await self.hub.get_project("git.example.org/ada/project/sub/git")
        self.assertEqual(list((self.user / ".config").iterdir()), [])

    async def test_what_is_an_address(self):
        asked = []

        async def git(*args, **more):
            asked.append(args[-2])
            raise verify.GitError("no")
        with mock.patch.object(verify, "_git", git):
            for address in ("github.com/ada/parser", "https://www.github.com/ada/parser/", "HTTPS://GitHub.com/ada/parser/tree/main/src?tab=readme#top"):
                await self.refused(address, "^no$")
                self.assertEqual(asked.pop(), "https://github.com/ada/parser")
            await self.refused("https://gitlab.com/group/sub/parser/-/tree/main", "^no$")
            self.assertEqual(asked.pop(), "https://gitlab.com/group/sub/parser")
            await self.refused("https://github.com/ada/.github", "^no$")
            self.assertEqual(asked.pop(), "https://github.com/ada/.github")
            for address in ("https://github.com/ada/.git", "https://github.com/ada/.git.git", "https://github.com/ada", "http://github.com/ada/parser", "git@github.com:ada/parser", "https://ada:word@github.com/ada/parser",
                            "https://github.com/../parser", "https://github.com/ada/..", "https://github.com/-u/parser", "https://github.com/ada/--upload-pack=x",
                            "https://github.com/ada/a b", "file:///etc/passwd", "", 5):
                with self.subTest(address):
                    await self.refused(address, "that is no address of a project")
        self.assertEqual(asked, [])

    async def test_git_may_only_use_https_and_a_failure_leaves_nothing(self):
        with mock.patch.object(verify, "ONLINE", (*verify.ONLINE, "-c", f"url.file://{self.github}/.insteadOf=https://github.com/")):
            await self.refused("https://github.com/ada/parser", "git clone failed: .*'file' not allowed")
        with self.instead():
            await self.refused("https://github.com/ada/nothing", "git clone failed: fatal: ")
        self.assertEqual(list(self.into.glob("*/*")), [])

    async def test_no_login_is_used_not_even_one_that_git_has(self):
        class Private(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                came.append(self.headers["Authorization"])
                self.send_response(401)
                self.send_header("WWW-Authenticate", "Basic realm=x")
                self.end_headers()

            def log_message(self, *args):
                pass
        came, asked = [], f"touch {self.outside}/asked; echo x"
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Private)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        (self.user / "ask").write_text(f"#!/bin/sh\n{asked}\n")
        (self.user / "ask").chmod(0o755)
        (self.user / ".netrc").write_text("machine 127.0.0.1 login x password y\n")
        self.sh(f"""git config --file {self.user}/.gitconfig credential.helper '!{asked}; echo username=x; echo password=y; :'
                    git config --file {self.user}/.gitconfig core.askPass {self.user}/ask
                    git config --file {self.user}/.gitconfig http.extraHeader 'Authorization: Basic eDp5'""")
        with self.instead(f"http://127.0.0.1:{server.server_port}/"):
            await self.refused("https://github.com/ada/private", "there is no public project at that address")
        self.assertEqual(set(came), {None})
        self.assertFalse((self.outside / "asked").exists())


    async def test_an_empty_folder_becomes_a_project(self):
        empty, full, begun = (self.outside / name for name in ("empty", "full", "begun"))
        for folder in (empty, full, begun):
            folder.mkdir()
        self.sh(f"git init -q {begun}; git config --file {self.user}/.gitconfig commit.gpgsign true; git config --file {self.user}/.gitconfig gpg.program false")
        await self.hub.get_project(str(begun))  # as after a commit that failed
        self.assertEqual(self.sh(f"git -C {begun} log --format=%s"), "Start")
        (empty / ".DS_Store").touch()  # Finder's
        (full / ".env").touch()
        for _ in range(2):
            self.assertEqual(await self.hub.get_project(str(empty)), str(empty))
            self.assertEqual(self.sh(f"git -C {empty} log --format=%s; git -C {empty} show --name-only --format="), "Start")
        await verify.make_copy(self.hub.home, str(empty), self.hub.home / "worktrees" / "x", "x", lambda base: None)  # an agent can begin there
        await self.refused(str(full), "has files but no git")
        self.assertFalse((full / ".git").exists())
        self.sh(f"git init -q {full}")
        await self.refused(str(full), "has files but no commit")
        await self.refused(str(full / "gone"), f"there is no folder {full}/gone$")
        with mock.patch.object(Path, "home", lambda: empty.parent):
            await self.refused(str(empty.parent), "your home folder")


class Page(UiCase):
    async def test_a_room_from_an_address_and_a_chosen_folder(self):
        folder, asked = Path(self.dir, "got"), []
        folder.mkdir()

        async def get_project(address):
            asked.append(address)
            if len(asked) == 1:
                raise HubError("there is no public project at that address")
            await asyncio.sleep(0.3)
            return str(folder)

        dialog = await self.open("New room")
        await expect(dialog.get_by_role("button", name="Choose a folder")).to_be_hidden()  # a browser cannot
        await self.fill(dialog, Name="parser", Project_directory="github.com/ada/parser")
        with mock.patch.object(self.hub, "get_project", get_project):
            await self.press(dialog, "Create room")
            await self.seen(dialog.get_by_role("alert"), "no public project")
            await expect(dialog.get_by_label("Project directory")).to_have_value("github.com/ada/parser")
            await self.press(dialog, "Create room")
            await self.seen(dialog, "Getting the project…")
            await expect(dialog).to_be_hidden()
        self.assertEqual((asked, self.q("SELECT project_path FROM rooms WHERE name='parser'")[0][0]), (["github.com/ada/parser"] * 2, str(folder)))
        go, cancelled = asyncio.Event(), Path(self.dir, "cancelled")
        cancelled.mkdir()

        async def slow(address):
            asked.append(address)
            await go.wait()
            return str(cancelled)
        with mock.patch.object(self.hub, "get_project", slow):
            dialog = await self.open("New room")
            await self.fill(dialog, Name="unwanted", Project_directory="github.com/ada/cancelled")
            await self.press(dialog, "Create room")
            await self.seen(dialog, "Getting the project…")
            await self.press(dialog, "Cancel")
            for _ in range(6):  # a browser has six connections, and none stays with a project that nobody waits for
                dialog = await self.open("New room")
                await self.fill(dialog, Name="unwanted", Project_directory="github.com/ada/cancelled")
                await self.press(dialog, "Create room")
                await self.seen(dialog, "Getting the project…")
                await self.press(dialog, "Cancel")
            await until(lambda: asked.count("github.com/ada/cancelled") == 7)
            dialog = await self.open("New room")
            await expect(dialog.get_by_role("button", name="Create room")).to_be_visible()
            await self.fill(dialog, Name="wanted", Project_directory=str(folder))
            go.set()
            await asyncio.sleep(0.5)
            await expect(dialog.get_by_label("Project directory")).to_have_value(str(folder))
            await self.press(dialog, "Create room")
            await expect(dialog).to_be_hidden()
        self.assertEqual([r[0] for r in self.q("SELECT name FROM rooms ORDER BY id")], ["demo", "parser", "wanted"])
        dialog, was = await self.open("New room"), await self.page.evaluate("location.hash")
        await self.page.evaluate("location.hash = 'folder=' + encodeURIComponent('/Users/me/ä b#1')")  # as the app does it
        await expect(dialog.get_by_label("Project directory")).to_have_value("/Users/me/ä b#1")
        self.assertEqual(await self.page.evaluate("location.hash"), was)
