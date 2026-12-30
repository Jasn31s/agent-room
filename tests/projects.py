"""Getting a project from its address, and choosing a folder in the app (ARCHITECTURE.md §10.1, §11). No network: GitHub is a folder or a server made here.

    uv run --locked --group ui python -m unittest -v tests.projects
"""
import asyncio
import http.server
import os
import re
import threading
from pathlib import Path
from unittest import mock

from playwright.async_api import expect

from agent_room import verify
from agent_room.hub import HubError

from .m3_ui import UiCase
from .m4_verify import Repository
from .util import HubCase

ANY = ("-c", "credential.helper=", "-c", "protocol.allow=always")


class Get(Repository, HubCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.commit("echo two > a.txt")
        self.github = self.outside / "github"
        self.sh(f"mkdir -p {self.github}/ada && git clone -q --bare . {self.github}/ada/parser")
        self.instead(f"file://{self.github}/")
        self.into = self.user / "Agent-Room"

    def instead(self, address):
        """What git takes for https://github.com, by the human's own git settings."""
        self.sh(f"git config --file {self.user}/.gitconfig url.{address}.insteadOf https://github.com/")

    async def refused(self, address, why):
        with self.assertRaisesRegex(HubError, why):
            await self.hub.get_project(address)
        self.assertEqual([p for p in self.into.rglob("*") if p.name.startswith(".new-")] if self.into.exists() else [], [])

    async def test_a_project_comes_with_all_of_its_history_and_can_be_a_room(self):
        with mock.patch.object(verify, "ONLINE", ANY):
            folder = await self.hub.get_project(" https://github.com/ada/parser.git ")
            self.assertEqual(folder, str(self.into / "ada" / "parser"))
            self.assertEqual(self.sh("git rev-list --count HEAD; git status --short; cat a.txt", folder), "2\ntwo")
            self.assertEqual([p.name for p in self.into.iterdir()], ["ada"])
            self.room = self.hub.create_room("parser", folder)
            agent = await self.agent("p")
            self.assertTrue(self.hub.agent(agent)["branch"])
            await self.refused("https://github.com/ada/parser", re.escape(f"already. To use it as it is there, enter its folder: {folder}"))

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
            for address in ("https://github.com/ada", "http://github.com/ada/parser", "git@github.com:ada/parser", "https://ada:word@github.com/ada/parser",
                            "https://github.com/../parser", "https://github.com/ada/..", "https://github.com/-u/parser", "https://github.com/ada/--upload-pack=x",
                            "https://github.com/ada/a b", "file:///etc/passwd", "", 5):
                with self.subTest(address):
                    await self.refused(address, "that is no address of a project")
        self.assertEqual(asked, [])

    async def test_git_may_only_use_https_and_a_failure_leaves_nothing(self):
        await self.refused("https://github.com/ada/parser", "git clone failed: .*'file' not allowed")
        with mock.patch.object(verify, "ONLINE", ANY):
            await self.refused("https://github.com/ada/nothing", "git clone failed")
        self.assertEqual(list(self.into.glob("*/*")), [])

    async def test_no_login_is_used_not_even_one_that_git_has(self):
        class Private(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(401)
                self.send_header("WWW-Authenticate", "Basic realm=x")
                self.end_headers()

            def log_message(self, *args):
                pass
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Private)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        os.remove(self.user / ".gitconfig")
        self.instead(f"http://127.0.0.1:{server.server_port}/")
        self.sh(f"git config --file {self.user}/.gitconfig credential.helper '!touch {self.outside}/asked; echo username=x; echo password=y; :'")
        with mock.patch.object(verify, "ONLINE", ANY):
            await self.refused("https://github.com/ada/private", "there is no public project at that address")
        self.assertFalse((self.outside / "asked").exists())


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
        dialog, was = await self.open("New room"), await self.page.evaluate("location.hash")
        await self.page.evaluate("location.hash = 'folder=' + encodeURIComponent('/Users/me/ä b#1')")  # as the app does it
        await expect(dialog.get_by_label("Project directory")).to_have_value("/Users/me/ä b#1")
        self.assertEqual(await self.page.evaluate("location.hash"), was)
