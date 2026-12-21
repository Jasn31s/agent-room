"""M3: the human's page, driven by Playwright against the simulated CLIs (M3_PLAN.md AC-1 to AC-13).

    uv run --locked --group ui python -m unittest -v tests.m3_ui

Each test runs the hub, the simulated CLIs and a headless Chromium. It acts through the page, or through
Playwright's request client where it plays an attacker, and then checks the page, the hub's database and
the CLI's own report.
"""
import asyncio
import json
import os
import re
import signal
import socket
import sys
import tempfile
import unittest
from pathlib import Path

from playwright.async_api import async_playwright, expect

from agent_room.fake import mcp_call
from agent_room.hub import Hub
from agent_room.server import serve

from .m2_util import M2Case
from .util import until

COOKIE = "agent_room_ui"


class UiCase(M2Case):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        playwright = await async_playwright().start()
        self.addAsyncCleanup(playwright.stop)
        self.browser = await playwright.chromium.launch()
        self.addAsyncCleanup(self.browser.close)
        self.attacker = await playwright.request.new_context()  # no cookies; it can forge every header
        self.addAsyncCleanup(self.attacker.dispose)
        self.asked, self.broken = [], []
        self.page = await self.sign_in()

    async def asyncTearDown(self):
        self.assertEqual([url for url in self.asked if not url.startswith("http://127.0.0.1:")], [])  # AC-4
        self.assertEqual(self.broken, [])  # no script error and nothing the content policy had to stop

    @property
    def ui(self):
        return self.hub.base_url + self.server.ui.path

    async def sign_in(self):
        """A new browser, signed in with a new one-time address."""
        context = await self.browser.new_context(viewport={"width": 1280, "height": 800})
        context.set_default_timeout(5000)
        context.on("request", lambda request: self.asked.append(request.url))
        page = await context.new_page()
        page.on("pageerror", lambda error: self.broken.append(str(error)))
        page.on("console", lambda m: "Content Security Policy" in m.text and self.broken.append(m.text))
        await page.goto(self.server.ui.invite())
        return page

    async def cookie(self):
        return next(c for c in await self.page.context.cookies([self.ui]) if c["name"] == COOKIE)["value"]


class Access(UiCase):
    async def test_ac1_every_wrong_way_in_is_refused(self):
        agent_id = await self.launch("a", "codex")
        token = self.report(agent_id)["env"]["AGENT_ROOM_TOKEN"]
        _, attach = self.hub.create_agent(self.room, "desk", "codex", "sim", kind="attached")
        cookie, before = await self.cookie(), self.dump()
        good = {"Cookie": f"{COOKIE}={cookie}", "Origin": self.hub.base_url}
        body = {"room_id": self.room, "to": ["a"], "text": "hello"}
        port = self.hub.base_url.rsplit(":", 1)[1]
        for what, headers, status in (
                ("no cookie", {"Origin": good["Origin"]}, 401),
                ("a wrong cookie", {**good, "Cookie": f"{COOKIE}=x"}, 401),
                ("an agent's token as the cookie", {**good, "Cookie": f"{COOKIE}={token}"}, 401),
                ("an agent's token", {"Origin": good["Origin"], "Authorization": f"Bearer {token}"}, 401),
                ("an attach token", {"Origin": good["Origin"], "Authorization": f"Bearer {attach}"}, 401),
                ("a foreign Host", {**good, "Host": f"evil.example:{port}"}, 403),
                ("another name of this host", {**good, "Host": f"localhost:{port}"}, 403),
                ("a foreign Origin", {**good, "Origin": "http://evil.example"}, 403),
                ("another port's Origin", {**good, "Origin": "http://127.0.0.1:1"}, 403),
                ("a null Origin", {**good, "Origin": "null"}, 403),
                ("no Origin", {"Cookie": good["Cookie"]}, 403)):
            with self.subTest(what):
                answer = await self.attacker.post(self.ui + "api/post", headers=headers, data=body)
                self.assertEqual(answer.status, status)
        for what, headers in (("no cookie", {}), ("an agent's token", {"Authorization": f"Bearer {token}"}),
                              ("a foreign Host", {**good, "Host": "evil.example"})):
            for name in ("api/state", "api/changes"):
                with self.subTest(what, read=name):
                    self.assertIn((await self.attacker.get(self.ui + name, headers=headers)).status, (401, 403))
        for what, path in (("a wrong path", "/ui/wrong/api/post"), ("no random path", "/ui/api/post"), ("the MCP server", "/mcp/room")):
            with self.subTest(what):
                answer = await self.attacker.post(self.hub.base_url + path, headers=good, data=body)
                self.assertEqual(answer.status, 401)
        for extra in ({"sender_id": agent_id}, {"sender_id": None}, {"other": 1}):
            with self.subTest("an argument the action does not list", **extra):
                answer = await self.attacker.post(self.ui + "api/post", headers=good, data=body | extra)
                self.assertEqual(answer.status, 400)
        for what, data in (("a missing argument", {"room_id": 1}), ("not an object", [1]), ("not JSON", "{")):
            with self.subTest(what):
                answer = await self.attacker.post(self.ui + "api/post", headers=good | {"Content-Type": "application/json"}, data=data)
                self.assertEqual(answer.status, 400)
        for action in ("close", "add_rule", "deny_pending", "_deny"):  # Hub methods that are not the page's to call
            self.assertEqual((await self.attacker.post(self.ui + "api/" + action, headers=good, data={})).status, 404)
        self.assertEqual(self.dump(), before)
        answer = await self.attacker.post(self.ui + "api/post", headers=good, data=body)  # the same request, with all of it right
        self.assertEqual(answer.status, 200, await answer.text())
        self.assertEqual(self.q("SELECT sender_kind, body FROM messages")[0][:], ("human", "hello"))

    async def test_ac1_an_address_signs_one_browser_in_once(self):
        unused, url = self.server.ui.invite(), self.server.ui.invite()
        self.assertEqual((await self.attacker.get(unused)).status, 401)  # replaced by the later one
        self.assertEqual((await self.attacker.get(url, headers={"Host": "evil.example"})).status, 403)
        first = await self.attacker.get(url, max_redirects=0)
        self.assertEqual((first.status, first.headers["location"]), (303, self.server.ui.path))
        self.assertIn(f"Path={self.server.ui.path}", first.headers["set-cookie"])
        self.assertIn("HttpOnly", first.headers["set-cookie"])
        self.assertIn("samesite=strict", first.headers["set-cookie"].lower())
        again = await self.attacker.get(url, max_redirects=0)
        self.assertEqual((again.status, "set-cookie" in again.headers), (401, False))
        for token in ("", "x", "\u00e9"):
            self.assertEqual((await self.attacker.get(self.ui, params={"token": token})).status, 401)
        self.assertEqual(await self.page.evaluate("document.cookie"), "")
        self.assertEqual(await self.page.evaluate("fetch('api/state').then(r => r.status)"), 200)  # the first browser is still in

    async def test_ac1_the_program_prints_the_address_and_ends_on_ctrl_c(self):
        with tempfile.TemporaryDirectory() as home:
            env = {**os.environ, "AGENT_ROOM_HOME": home, "PYTHONUNBUFFERED": "1"}
            program = await asyncio.create_subprocess_exec(
                sys.executable, "-m", "agent_room", env=env, stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)

            async def address():
                while line := (await asyncio.wait_for(program.stdout.readline(), 10)).decode():
                    if found := re.search(r"http://127\.0\.0\.1:\d+/ui/\S+", line):
                        return found[0]
                self.fail("the program ended")

            try:
                pages = []
                for _ in range(2):
                    url = await address()
                    page = await (await self.browser.new_context()).new_page()
                    await page.goto(url)
                    pages.append(page)
                    program.stdin.write(b"\n")
                for page in pages:
                    self.assertEqual(await page.evaluate("fetch('api/state').then(r => r.status)"), 200)
                program.send_signal(signal.SIGINT)  # with two tabs open
                out, _ = await asyncio.wait_for(program.communicate(), 10)
                self.assertEqual(program.returncode, 0, out.decode())
                self.assertNotIn("Traceback", out.decode())
            finally:
                if program.returncode is None:
                    program.kill()

    async def test_ac2_another_local_page_gets_nothing(self):
        agent_id = await self.launch("a", "codex")
        waiting, rid = await self.ask(agent_id, "commandExecution", command="make deploy")
        self.addCleanup(waiting.cancel)
        heard = []

        async def serve_page(reader, writer):  # what an agent's dev server is: another port of 127.0.0.1
            heard.append((await reader.readuntil(b"\r\n\r\n")).decode())
            page = b"<!doctype html><title>dev</title><p>dev server"
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: %d\r\nConnection: close\r\n\r\n" % len(page) + page)
            await writer.drain()
            writer.close()

        other = await asyncio.start_server(serve_page, "127.0.0.1", 0)
        self.addCleanup(other.close)
        page = await self.page.context.new_page()  # the browser that is signed in
        await page.goto(f"http://127.0.0.1:{other.sockets[0].getsockname()[1]}{self.server.ui.path}")  # even on the same path...
        await page.goto(f"http://127.0.0.1:{other.sockets[0].getsockname()[1]}/")
        self.assertGreaterEqual(len(heard), 2)
        self.assertIn(COOKIE, heard[0])  # ...which it would have to know first (M3_PLAN.md, Risks)
        for request in heard[1:]:
            self.assertNotIn(COOKIE, request)

        sent = asyncio.get_running_loop().create_future()  # its page tries to approve: the browser does send the cookie along
        page.on("response", lambda r: r.url.endswith("api/decide") and not sent.done() and sent.set_result(r.status))
        await page.evaluate("""([url, rid]) => fetch(url + 'api/decide', {method: 'POST', mode: 'no-cors', credentials: 'include',
                               body: JSON.stringify({rid, allow: true})}).catch(() => 0)""", [self.ui, rid])
        self.assertEqual(await asyncio.wait_for(sent, 5), 403)
        self.assertIn(rid, self.hub.pending)
        self.assertEqual(self.q("SELECT status FROM permission_requests")[0][0], "pending")

        await page.evaluate("""url => new Promise(done => { const f = document.createElement('iframe'); f.onload = done;
                               f.src = url; document.body.append(f) })""", self.ui)
        self.assertEqual([await f.locator("h1").count() for f in page.frames[1:]], [0])  # the frame shows no Agent Room
        self.assertTrue(waiting and not waiting.done())


if __name__ == "__main__":
    unittest.main()
