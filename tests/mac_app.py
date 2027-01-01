"""The Mac app: the hub as the app starts it, and the app's window (ARCHITECTURE §11).

    uv run --locked --group ui python -m unittest -v tests.mac_app

The window's tests need what the app is made of: in app/ once `npm ci` and `npx install-electron`, and `app/pack.sh` again after each change
of the hub or the demo, because the window runs the copy that it makes. On Linux they also need a screen (`xvfb-run`).
tests.mac_app_packed looks at the finished app, on a Mac.
"""
import asyncio
import json
import os
import re
import signal
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import suppress
from pathlib import Path
from unittest import mock

import httpx2
from playwright.async_api import async_playwright, expect

from agent_room import doctor
from agent_room.__main__ import path
from agent_room.hub import DB_NAME
from agent_room.session import family, processes

from .m3_ui import MINE, UiCase
from .util import until

ROOT = Path(__file__).resolve().parents[1]
ELECTRON = ROOT / "app" / "node_modules" / "electron" / "dist" / ("Electron.app/Contents/MacOS/Electron" if sys.platform == "darwin" else "electron")
PYTHON = ROOT / "app" / "python" / "bin" / "python3"
PREPARE = "import asyncio, sys; from tests.m3_demo import prepare; asyncio.run(prepare(sys.argv[1]))"
ADDRESS = re.compile(rb"http://127\.0\.0\.1:\d+/ui/\S+")
KEYS = "sk-ant-api03-claudes-0000000000", "sk-proj-openais-0000000000"
FAILS_ONCE = """import runpy, sys
from agent_room import hub
close = hub.Hub.close
async def again(self):
    await close(self)
    print("closed", file=sys.stderr)
async def fails(self):
    hub.Hub.close = again
    raise hub.HubError("agent(s) ann did not confirm they stopped")
hub.Hub.close = fails
sys.argv = ["agent_room", "--app"]
runpy.run_module("agent_room", run_name="__main__")"""


async def busy(page):
    """Wake the demo's agents up. Then a waits for b, and b for the human."""
    for name in "abc":
        box = page.get_by_role("listitem", name=f"Agent {name}", exact=True)
        await box.locator("[aria-expanded]").click()
        await box.get_by_role("button", name="Start", exact=True).click()
        await expect(box).to_contain_text("Idle")
    for name in "bc":
        await page.get_by_role("checkbox", name=name, exact=True).uncheck()
    await page.get_by_label("Message", exact=True).fill("Build the parser.")
    await page.get_by_role("button", name="Send", exact=True).click()
    await expect(page.get_by_role("button", name="Allow", exact=True)).to_be_visible()


class Hub(UiCase):
    """What the hub does for the app: it ends when its input does, however that came about."""

    def begin(self, *args, home=None):
        """The program with pipes of its own. Closing both is what the end of the app does to it."""
        (read, stdin), (stdout, write) = os.pipe(), os.pipe()
        program = subprocess.Popen([sys.executable, *args], env={**os.environ, "AGENT_ROOM_HOME": str(home or Path(self.dir) / "its-own")},
                                   stdin=read, stdout=write, stderr=subprocess.PIPE, start_new_session=True)
        os.close(read), os.close(write)
        self.addCleanup(program.stderr.close)
        self.addCleanup(lambda: program.poll() is None and program.kill())
        return program, stdin, stdout

    async def address(self, stdout):
        said = b""
        while not (found := ADDRESS.search(said)):
            more = await asyncio.wait_for(asyncio.to_thread(os.read, stdout, 4096), 20)
            self.assertTrue(more, said)
            said += more
        return found[0].decode()

    async def test_the_end_of_the_app_ends_every_agent(self):
        for what in ("it quits", "it is killed"):
            with self.subTest(what):
                program, stdin, stdout = self.begin("-m", "tests.m3_demo", "--app")
                page = await (await self.browser.new_context()).new_page()
                await page.goto(await self.address(stdout))
                await busy(page)
                ours = family({program.pid}, processes())
                self.assertGreaterEqual(len(ours), 4)  # the hub and three agents
                os.close(stdin)
                if what == "it is killed":  # then nobody reads what the hub says
                    os.close(stdout)
                await asyncio.to_thread(program.wait, 20)
                self.assertEqual(ours & processes().keys(), set())
                self.assertNotIn(b"Traceback", program.stderr.read())

    async def test_it_tries_again_until_every_agent_has_stopped(self):
        program, stdin, stdout = self.begin("-c", FAILS_ONCE)
        await self.address(stdout)
        os.close(stdin), os.close(stdout)
        await asyncio.to_thread(program.wait, 20)
        self.assertIn(b"closed\n", program.stderr.read())  # a newer Python adds that nobody reads its output any more

    async def test_it_does_not_start_if_it_cannot_notice_the_end(self):
        done = await asyncio.to_thread(subprocess.run, [sys.executable, "-m", "agent_room", "--app"], stdin=subprocess.DEVNULL, capture_output=True,
                                       timeout=20, env={**os.environ, "AGENT_ROOM_HOME": str(Path(self.dir) / "its-own")})
        self.assertNotEqual(done.returncode, 0)

    async def test_programs_are_found_where_the_humans_own_shell_finds_them(self):
        for shell, wanted in (("echo hello; exec /bin/sh -c 'PATH=/mine:$PATH; eval \"$1\"' sh \"$2\"", "/mine:/usr/bin:/bin"),
                              ("sleep 8 & exec /bin/sh -c 'PATH=/mine:$PATH; eval \"$1\"' sh \"$2\"", "/mine:/usr/bin:/bin"),
                              ("exit 1", "/usr/bin:/bin"), ("sleep 60", "/usr/bin:/bin")):
            file = Path(self.dir) / "shell"
            file.write_text(f"#!/bin/sh\n{shell}\n")
            file.chmod(0o755)
            with self.subTest(shell), mock.patch.dict(os.environ, {"SHELL": str(file), "PATH": "/usr/bin:/bin"}):
                self.assertEqual(await asyncio.to_thread(path), wanted)

    async def test_an_attached_session_does_not_keep_the_hub_from_exiting(self):
        # As main() does. With uvicorn's own handler sse_starlette finds the server, and ends the connection itself.
        asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, lambda: None)
        _, token = self.hub.create_agent(self.room, "desk", "codex", "sim", kind="attached")
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/json, text/event-stream"}
        async with httpx2.AsyncClient(base_url=self.hub.base_url, headers=headers, timeout=None, trust_env=False) as http:
            hello = {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "desk", "version": "1"}}
            answer = await http.post("/mcp/room", json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": hello})
            session = {"Mcp-Session-Id": answer.headers["mcp-session-id"]}
            await http.post("/mcp/room", json={"jsonrpc": "2.0", "method": "notifications/initialized"}, headers=session)
            async with http.stream("GET", "/mcp/room", headers=session) as stream:  # it listens, for as long as it likes
                self.assertEqual(stream.status_code, 200)
                await self.hub.close()
                self.server.should_exit = True
                await asyncio.wait_for(asyncio.shield(self.server_task), 9)


@unittest.skipUnless(ELECTRON.exists() and PYTHON.exists(), "the app is not here: see the start of this file")
class Window(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home, self.user = Path(folder.name) / "hub", Path(folder.name) / "user"
        subprocess.run([PYTHON, "-I", "-c", PREPARE, self.home], check=True)  # with the demo's room
        self.playwright = await async_playwright().start()
        self.addAsyncCleanup(self.playwright.stop)

    async def begin(self, *more):
        """Open the app. Returns its process and its page."""
        options = [*more, f"--user-data-dir={self.user}", "--remote-debugging-port=0", *(["--no-sandbox"] if os.geteuid() == 0 else [])]
        app = subprocess.Popen([ELECTRON, *options, ROOT / "app"], env={**os.environ, "AGENT_ROOM_HOME": str(self.home)}, stderr=subprocess.PIPE)
        self.addCleanup(app.stderr.close)
        self.addCleanup(self.end, app)
        while not (found := re.search(rb"DevTools listening on (ws://\S+)", await asyncio.wait_for(asyncio.to_thread(app.stderr.readline), 20))):
            self.assertIsNone(app.poll())
        self.window = found[1].decode()
        return app, await self.shown()

    def end(self, app):
        """Nothing of the app stays, also if its hub hangs. Then the app would wait for it, and show a box."""
        now = processes()
        for n in family({app.pid}, now) if app.pid in now else ():
            with suppress(ProcessLookupError):
                os.kill(n, signal.SIGKILL)
        app.wait(10)

    async def shown(self):
        browser = await self.playwright.chromium.connect_over_cdp(self.window)
        await until(lambda: any("/ui/" in page.url for page in browser.contexts[0].pages))
        page, = browser.contexts[0].pages  # one window
        await expect(page.get_by_label("Message", exact=True)).to_be_enabled()
        return page

    async def test_the_window_can_do_no_more_than_a_browsers_tab(self):
        app, page = await self.begin()
        here = page.url
        self.assertNotIn("token", here)
        self.assertEqual(await page.evaluate("[typeof require, typeof process, typeof module]"), ["undefined"] * 3)
        self.assertEqual(await page.evaluate("navigator.permissions.query({name: 'geolocation'}).then(p => p.state)"), "denied")
        self.assertEqual(await page.evaluate("Notification.requestPermission()"), "denied")
        self.assertIsNone(await page.evaluate("window.open('http://127.0.0.1:1/')"))
        await page.evaluate("location.href = 'http://127.0.0.1:1/'")
        await page.reload()  # it is still signed in
        await expect(page.get_by_label("Message", exact=True)).to_be_enabled()
        self.assertEqual((page.url, len(page.context.pages)), (here, 1))
        self.assertIs(await page.evaluate("fetch('api/state', {%s}).then(r => r.json()).then(s => s.live)" % MINE), False)
        secret = (await page.evaluate("sessionStorage.getItem('secret')")).encode("utf-16-le")  # as Chromium would write it
        app.send_signal(signal.SIGTERM)
        await asyncio.to_thread(app.wait, 20)
        kept = b"".join(file.read_bytes() for file in self.user.rglob("*") if file.is_file())
        self.assertNotIn(secret, kept)
        self.assertNotIn(b"agent_room_ui", kept)  # the cookie

    async def test_a_page_that_has_crashed_comes_back_signed_in(self):
        app, page = await self.begin()
        await page.evaluate("history.replaceState(null, '', '#7')")  # the room that is open
        crashed = asyncio.create_task((await page.context.new_cdp_session(page)).send("Page.crash"))
        await page.wait_for_event("crash")
        await asyncio.sleep(2)  # so that another window would be there by now
        self.assertRegex((await self.shown()).url, "/#7$")
        crashed.cancel()

    async def ends(self, how, status=0, *more):
        app, page = await self.begin(*more)
        await busy(page)
        await expect(page).to_have_title("(1) Agent Room")  # the number in the Dock
        now = processes()
        hub = {n for n in family({app.pid}, now) if now[n].name.startswith("python")}
        self.assertGreaterEqual(len(hub), 4)  # the hub and three agents
        await how(app, page)
        self.assertEqual(await asyncio.to_thread(app.wait, 20), status)
        return hub

    async def test_closing_the_window_ends_every_agent_and_then_the_app(self):
        async def close(app, page):
            await (await page.context.new_cdp_session(page)).send("Page.close")

        self.assertEqual(await self.ends(close) & processes().keys(), set())

    async def test_quitting_ends_every_agent_and_then_the_app(self):
        async def quit_(app, page):
            app.send_signal(signal.SIGTERM)

        self.assertEqual(await self.ends(quit_) & processes().keys(), set())

    async def test_a_hub_that_hangs_ends_too_and_every_agent_with_it(self):
        said, box = Path(self.user.parent, "said"), Path(self.user.parent, "box.js")
        box.write_text(f"""const later = setTimeout; global.setTimeout = (run, ms) => later(run, Math.min(ms, 3000));
            require("electron").dialog.showErrorBox = (title) => require("node:fs").appendFileSync({json.dumps(str(said))}, title + "\\n");""")

        async def hang(app, page):
            now = processes()
            for n in family({app.pid}, now):
                if now[n].parent == app.pid and now[n].name.startswith("python"):
                    os.kill(n, signal.SIGSTOP)
            app.send_signal(signal.SIGTERM)

        rest = await self.ends(hang, 0, "-r", str(box))
        await until(lambda: not rest & processes().keys())
        self.assertEqual(said.read_text(), "Agent Room has stopped\n")

    async def test_a_hub_that_outlives_even_its_kill_does_not_keep_the_app(self):
        """As one that waits for a drive that does not answer. Here nothing kills it."""
        said, box, hub = Path(self.user.parent, "said"), Path(self.user.parent, "box.js"), []
        box.write_text(f"""const later = setTimeout; global.setTimeout = (run, ms) => later(run, Math.min(ms, 2000));
            require("node:child_process").execFileSync = () => {{}};
            require("electron").dialog.showErrorBox = (title) => require("node:fs").appendFileSync({json.dumps(str(said))}, title + "\\n");""")

        async def hang(app, page):
            hub[:] = [n for n, p in processes().items() if p.parent == app.pid and p.name.startswith("python")]
            os.kill(hub[0], signal.SIGSTOP)
            app.send_signal(signal.SIGTERM)

        try:
            rest = await self.ends(hang, 0, "-r", str(box))
            self.assertIn(hub[0], processes())
        finally:
            os.kill(hub[0], signal.SIGKILL)
        self.assertEqual(said.read_text(), "Agent Room has not finished yet\n")
        await until(lambda: not rest & processes().keys())

    async def test_it_asks_before_text_that_is_not_saved_is_lost(self):
        """In the place of the box is a program that notes the question and presses Cancel twice, and then the other button."""
        asked, box = Path(self.user.parent, "asked"), Path(self.user.parent, "box.js")
        box.write_text(f"""const answers = ["Cancel", "Cancel", "Close Without Saving"]; require("electron").dialog.showMessageBoxSync = (win, {{ message, buttons, defaultId, cancelId }}) => {{
            require("node:fs").appendFileSync({json.dumps(str(asked))}, `${{message}} ${{buttons[defaultId]}} ${{buttons[cancelId]}}\\n`); return buttons.indexOf(answers.shift()); }};""")
        app, page = await self.begin("-r", str(box))
        await page.get_by_role("button", name="Developer").click()
        await expect(page.get_by_role("button", name="hello.sh")).to_be_visible()
        await page.evaluate("unsaved = true; entitle()")  # as the editor says it
        await expect(page).to_have_title("● Agent Room")
        page.on("dialog", lambda dialog: None)  # else Playwright answers for a browser's own box, which there is none of
        close = await page.context.new_cdp_session(page)
        await close.send("Page.close")
        await until(lambda: asked.exists())
        app.send_signal(signal.SIGTERM)
        await until(lambda: asked.read_text().count("without saving?") == 2)
        await asyncio.sleep(1)
        self.assertIsNone(app.poll())
        await expect(page.get_by_role("button", name="hello.sh")).to_be_visible()
        await close.send("Page.close")
        self.assertEqual(await asyncio.to_thread(app.wait, 20), 0)
        self.assertEqual(asked.read_text().count("without saving?"), 3)

    async def test_text_that_is_not_saved_outlives_the_hub(self):
        said, box = Path(self.user.parent, "said"), Path(self.user.parent, "box.js")
        box.write_text(f"""const {{ dialog }} = require("electron"), note = (text) => require("node:fs").appendFileSync({json.dumps(str(said))}, text + "\\n"), answers = [1, 0];
            dialog.showMessageBoxSync = (win, {{ detail }}) => {{ note(detail); return answers.shift(); }}; dialog.showErrorBox = (title) => note(title);""")
        app, page = await self.begin("-r", str(box))
        await page.get_by_role("button", name="Developer").click()
        await page.locator("#tree button", has_text="hello.sh").click()
        await expect(page.locator(".cm-content")).to_be_focused()
        await page.keyboard.type("x")
        await expect(page).to_have_title("● Agent Room")
        page.on("dialog", lambda dialog: None)
        hub, = [n for n, p in processes().items() if p.parent == app.pid and p.name.startswith("python")]
        os.kill(hub, signal.SIGKILL)
        await until(said.exists)
        self.assertEqual(said.read_text(), "Agent Room has stopped. What you have written here would be lost: a file that is not saved, or a message that is not sent.\n")
        await asyncio.sleep(1)
        self.assertIsNone(app.poll())
        await expect(page.locator(".cm-content")).to_contain_text("x")  # the page is there, and the text can be copied
        await (await page.context.new_cdp_session(page)).send("Page.close")
        self.assertEqual(await asyncio.to_thread(app.wait, 20), 0)
        self.assertEqual(said.read_text().splitlines()[1:], ["What you have written here would be lost: a file that is not saved, or a message that is not sent.", "Agent Room has stopped"])

    async def test_a_right_click_has_its_menu_and_the_windows_close_leaves_command_w_to_the_editor(self):
        said, box = Path(self.user.parent, "said"), Path(self.user.parent, "box.js")
        box.write_text(f"""const {{ Menu }} = require("electron"), note = (text) => require("node:fs").appendFileSync({json.dumps(str(said))}, text + "\\n");
            Menu.prototype.popup = function () {{ note(this.items.map((item) => item.role).join(" ")); }};
            process.on("SIGUSR2", () => note(Menu.getApplicationMenu().items[1].submenu.items.at(-1).accelerator));""")
        app, page = await self.begin("-r", str(box))
        app.send_signal(signal.SIGUSR2)
        await until(said.exists)
        self.assertEqual(said.read_text(), "CmdOrCtrl+Shift+W\n")
        await page.get_by_role("button", name="Developer").click()
        await page.locator("#tree button", has_text="hello.sh").click()
        await expect(page.locator(".cm-content")).to_be_focused()
        await page.get_by_role("button", name="Open a terminal").click()
        await expect(page.locator(".xterm-helper-textarea")).to_be_focused()
        all_four, menus = ["cut copy paste selectall"], lambda: [line.lower() for line in said.read_text().splitlines()[1:]]
        for where, wanted in (".cm-content", [all_four]), (".xterm-screen", [all_four]), ("#text", [all_four]), ("#here", [["copy"]]), ("#tree button >> nth=0", [[], ["copy"]]):
            if where == "#text" and await page.locator("#views").is_visible():  # a small screen has room for the chat or the code
                await page.locator("#views").get_by_text("Chat").click()
            if where == "#here":
                await page.evaluate("getSelection().selectAllChildren(document.querySelector('#here'))")
            had = len(menus())
            await page.locator(where).click(button="right", position={"x": 12, "y": 8})
            with suppress(AssertionError):  # the next line says more
                await until(lambda: len(menus()) > had, 10 if [] not in wanted else 0.5)
            self.assertIn(menus()[had:], wanted, where)  # the last one is a button: a Mac takes the word under the mouse for the selection

    async def test_the_demo_ends_alone_and_holds_up_no_other_end(self):
        """In the place of a question is a box that nobody answers for six seconds. SIGUSR2 is the click in the menu."""
        said, box = Path(self.user.parent, "said"), Path(self.user.parent, "box.js")
        box.write_text(f"""const {{ dialog, Menu }} = require("electron"), note = (text) => require("node:fs").appendFileSync({json.dumps(str(said))}, text + "\\n");
            dialog.showErrorBox = (title) => note(title);
            dialog.showMessageBoxSync = () => {{ note("asked"); Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 6000); return 1; }};
            process.on("SIGUSR2", () => Menu.getApplicationMenu().items[1].submenu.items[0].click());""")
        app, page = await self.begin("-r", str(box))
        hubs = lambda: {n for n, p in processes().items() if p.parent == app.pid and p.name.startswith("python")}  # noqa: E731
        ours, = hubs()

        async def demo():
            app.send_signal(signal.SIGUSR2)
            pages = lambda: [p for p in page.context.pages if "/ui/" in p.url and p != page]  # noqa: E731
            await until(lambda: pages(), 20)
            await expect(pages()[0].get_by_label("Message", exact=True)).to_be_enabled()
            return pages()[0], *(hubs() - {ours})

        _, its = await demo()
        os.kill(its, signal.SIGKILL)
        await until(said.exists)
        self.assertEqual(said.read_text(), "The demo room has stopped\n")  # at once, and not when the app is closed
        await expect(page.get_by_label("Message", exact=True)).to_be_enabled()
        other, its = await demo()
        await other.evaluate("unsaved = true; entitle()")
        await expect(other).to_have_title(re.compile("●"))
        await (await page.context.new_cdp_session(page)).send("Page.close")
        await until(lambda: said.read_text().endswith("asked\n"))
        await until(lambda: hubs() == {its}, 5)  # although the box is open

    async def test_the_death_of_the_hub_ends_the_demo_before_a_box_waits(self):
        said, box = Path(self.user.parent, "said"), Path(self.user.parent, "box.js")
        box.write_text(f"""const {{ dialog, Menu }} = require("electron"), {{ appendFileSync }} = require("node:fs");
            dialog.showErrorBox = (title) => {{ appendFileSync({json.dumps(str(said))}, title + "\\n"); Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 6000); }};
            process.on("SIGUSR2", () => Menu.getApplicationMenu().items[1].submenu.items[0].click());""")
        app, page = await self.begin("-r", str(box))
        hubs = lambda: {n for n, p in processes().items() if p.parent == app.pid and p.name.startswith("python")}  # noqa: E731
        ours, = hubs()
        app.send_signal(signal.SIGUSR2)
        await until(lambda: len(page.context.pages) > 1 and len(hubs()) == 2, 20)
        await asyncio.sleep(2)
        os.kill(ours, signal.SIGKILL)
        await until(said.exists)
        self.assertEqual((said.read_text(), hubs()), ("Agent Room has stopped\n", set()))
        self.assertEqual(await asyncio.to_thread(app.wait, 20), 0)

    def presses(self, *presses):
        """The human presses these, one after the other, in the app's boxes, in its window for a key, and on the page once it is open again. In doctor's place
        is a program that says what it would say, and which notes its own arguments and the key. Returns what is noted, and what is not pressed yet."""
        said, box, fake, left = (Path(self.user.parent, name) for name in ("said", "box.js", "fake.py", "presses"))
        fake.write_text(f"""import json, pathlib, sys
here, args = pathlib.Path({str(self.user.parent)!r}), sys.argv[1:]
key = sys.stdin.readline() if args[-1] == "key" else ""
with open(here / "said", "a") as said: print("RUNS", *args, key.strip(), file=said)
if args[0] == "doctor":
    how = lambda ai: (here / ai).read_text() if (here / ai).exists() else "missing"
    print(json.dumps({{ai: {{"name": name, "state": how(ai), "said": "It is " + how(ai) + "."}} for ai, name in (("claude", "Claude Code 2.1.358"), ("codex", "Codex 0.180.0"))}}))
elif args[1:] == ["codex", "plan"]: sys.stdin.read()  # nobody answers in the browser
elif "refused" in key: sys.exit("Its maker does not accept this key.")
elif args == ["install", "codex"] and not (here / "tried").exists(): (here / "tried").touch(); sys.exit("Nothing was installed.")
else: (here / args[1]).write_text({{"install": "out", "plan": "plan", "key": "paid"}}[args[-1] if args[0] == "sign-in" else args[0]])
""")
        left.write_text(json.dumps(presses))
        box.write_text(f"""const {{ app, dialog, shell, Menu }} = require("electron"), child = require("node:child_process"), {{ spawn }} = child, fs = require("node:fs");
            const presses = JSON.parse(fs.readFileSync({json.dumps(str(left))})), note = (text) => fs.appendFileSync({json.dumps(str(said))}, text + "\\n");
            const next = () => {{ const one = presses.shift(); fs.writeFileSync("{left}.new", JSON.stringify(presses)); fs.renameSync("{left}.new", "{left}"); return one; }};
            child.spawn = (program, args, more) => args[3] === "--app" ? (note("HUB " + args.slice(2).join(" ")), spawn(program, args, more)) : spawn(program, ["-I", {json.dumps(str(fake))}, ...args.slice(3)], more);
            shell.openExternal = (address) => note("OPENS " + address);
            dialog.showErrorBox = (title, text) => note(title + ": " + text);
            dialog.showMessageBox = (win, {{ message, detail, buttons, signal }}) => new Promise((done) => {{
              note(message + " | " + buttons.join(" | ") + (message === "Turn on the real AIs?" ? " | " + detail.split("\\n\\n")[0].replace("\\n", " ") : ""));
              if (signal && !(message.startsWith("Waiting") && presses[0] === "Cancel")) return signal.addEventListener("abort", () => done({{ response: 0 }}));
              setTimeout(() => done({{ response: buttons.indexOf(next()) }}), 200); }});
            app.on("browser-window-created", (event, win) => win.webContents.on("did-finish-load", async () => {{
              if (win.webContents.getURL().includes("/ui/")) note("ROOM " + new URL(win.webContents.getURL()).hash);
              if (win.webContents.getURL().includes("/ui/") && /^(claude|codex)-/.test(presses[0])) return win.webContents.executeJavaScript(`open("agent-room:${{next()}}")`, true);
              if (!win.webContents.getURL().endsWith("/key.html") || win.again) return;
              for (let get = true; get;) {{
                await new Promise((done) => setTimeout(done, 300));
                const [button, ...typed] = next().split(/ (?=[\\w-]+$)/);
                if (button === "Reload") {{ win.again = true; note("KEY again"); return win.webContents.reload(); }}
                get = button === "Get a Key…" || typed[0] === "wrong";
                note("KEY " + await win.webContents.executeJavaScript(`{{ document.forms[0].key.value = ${{JSON.stringify(typed.join())}};
                  const pressed = [...document.querySelectorAll("button")].find((el) => el.textContent === ${{JSON.stringify(button)}}); setTimeout(() => pressed.click(), 50);
                  document.querySelector("label").textContent + " | " + pressed.textContent + " | " + document.querySelector("[role=alert]").textContent.slice(0, 32) }}`));
              }}
            }}));
            const menu = ["Connect Claude API key…", "Connect ChatGPT subscription…"];
            process.on("SIGUSR2", () => {{ const label = menu.shift(); Menu.getApplicationMenu().items[2].submenu.items.find((item) => item.label === label).click(); }});""")
        async def ended():  # the one that it opens again. It waits for its hub
            asked = "-f", "--", f"--user-data-dir={self.user}"
            subprocess.run(["pkill", *asked])
            await until(lambda: subprocess.run(["pgrep", *asked], stdout=subprocess.DEVNULL).returncode, 30)
        self.addAsyncCleanup(ended)
        return box, said, left

    async def test_the_real_ais_are_connected_and_turned_on(self):
        box, said, left = self.presses("OK",  # nothing is connected yet
            "Cancel", "Reload", "Get a Key…", "Save wrong", "Save sk-ant-api03-refused-0000000000", "Install", "OK", f"Save {KEYS[0]}", "Not Now",
            "Install", "OK", "Install", "Open Browser", "Cancel", f"Save {KEYS[1]}", "Turn On", "claude-plan", "Continue", "Open Browser", "Turn On")
        app, page = await self.begin("-r", str(box))
        after = lambda n: until(lambda: len(json.loads(left.read_text())) == n, 20)  # noqa: E731
        await expect(page.locator("#real")).to_have_text("Connect a real AI")
        await page.locator("#real").click()
        accounts = page.get_by_role("dialog", name="Accounts")
        await accounts.get_by_role("button", name="Turn on the real AIs").click()
        await after(20)
        await asyncio.sleep(1)
        for n in (19, 18, 13):  # cancelled, loaded again from the menu, which has to end it too, and then a wrong key and one that is refused
            await accounts.get_by_role("button", name="Claude API key").click()
            await after(n)
            await asyncio.sleep(1)
        app.send_signal(signal.SIGUSR2)  # the same from the menu
        await after(11)
        await asyncio.sleep(1)
        app.send_signal(signal.SIGUSR2)
        await after(9)
        await asyncio.sleep(1)
        await accounts.get_by_role("button", name="ChatGPT subscription").click()
        await after(6)
        await asyncio.sleep(1)
        now = processes()
        hub = {n for n, p in now.items() if p.parent == app.pid and p.name.startswith("python")}
        await accounts.get_by_role("button", name="OpenAI API key").click()
        self.assertEqual(await asyncio.to_thread(app.wait, 40), 0)
        self.assertEqual(hub & processes().keys(), set())
        live = "HUB agent_room --app --live claude codex"
        await until(lambda: said.read_text().count(live) == 2, 60)
        lines = said.read_text().splitlines()
        self.assertEqual([line for line in lines if line.startswith(("RUNS", "HUB", "OPENS", "KEY")) and "doctor" not in line], [
            "HUB agent_room --app", "KEY Paste your Claude API key | Cancel | ", "KEY again", "KEY Paste your Claude API key | Get a Key… | ", "OPENS https://platform.claude.com/keys/api-keys",
            "KEY Paste your Claude API key | Save | ", "KEY Paste your Claude API key | Save | This is not an API key for Claud",  # and nothing is installed before that
            "RUNS install claude ", "RUNS sign-in claude key sk-ant-api03-refused-0000000000", "KEY Paste your Claude API key | Save | ", f"RUNS sign-in claude key {KEYS[0]}",
            "RUNS install codex ", "RUNS install codex ", "RUNS sign-in codex plan ", "KEY Paste your OpenAI API key | Save | ", f"RUNS sign-in codex key {KEYS[1]}", live,
            "HUB agent_room --app", "RUNS sign-in claude plan ", live])
        turn = "Turn on the real AIs? | Turn On | Not Now | Claude Code 2.1.358: "
        self.assertEqual([line for line in lines if line.startswith(turn)], [f"{turn}{what}" for what in (
            "an API account. Every call costs money.", "an API account. Every call costs money. Codex 0.180.0: an API account. Every call costs money.",
            "your subscription. It has its limits. Codex 0.180.0: an API account. Every call costs money.")])
        self.assertIn("Connect your Claude subscription? | Continue | Cancel", lines)
        approved = lambda: sorted(sqlite3.connect(self.home / DB_NAME).execute(  # noqa: E731
            "SELECT p.provider, p.name FROM provider_locks l JOIN profiles p ON p.id=l.profile_id WHERE p.provider!='antigravity'"))
        await until(lambda: approved() == [("claude", "personal"), ("codex", "personal")], 20)
        self.assertEqual(json.loads(left.read_text()), [])

    async def test_what_was_on_comes_back_when_nothing_comes_of_a_connection(self):
        box, said, left = self.presses("Turn On", "codex-key", "Continue", "Cancel", "claude-key", "Continue", "Save sk-ant-api03-refused-0000000000", "OK", "Turn On")
        Path(self.user.parent, "claude").write_text("plan")
        app, page = await self.begin("-r", str(box), "--room=#1")
        await page.evaluate("open('agent-room:on')")
        await until(lambda: not json.loads(left.read_text()), 50)
        await until(lambda: [line for line in said.read_text().splitlines() if line.startswith(("HUB", "RUNS sign", "ROOM", "Turn on"))] == [
            "HUB agent_room --app", "ROOM #1", "Turn on the real AIs? | Turn On | Not Now | Claude Code 2.1.358: your subscription. It has its limits.",
            "HUB agent_room --app --live claude", "ROOM #1",
            "HUB agent_room --app", "ROOM #1", "HUB agent_room --app --live", "ROOM #1",  # cancelled: as it was, and no account is approved anew
            "HUB agent_room --app", "ROOM #1", "RUNS sign-in claude key sk-ant-api03-refused-0000000000",  # who pays may have changed: the human is asked
            "Turn on the real AIs? | Turn On | Not Now | Claude Code 2.1.358: your subscription. It has its limits.", "HUB agent_room --app --live claude", "ROOM #1"], 20)

    async def test_the_page_can_open_two_kinds_of_address_at_github_and_no_other(self):
        box, said, left = self.presses()
        app, page = await self.begin("-r", str(box))
        good = ["https://github.com/login/device", "https://github.com/ada/parser.js/pull/7"]
        for address in ("https://github.com/login/device?x=1", "https://github.com/login/oauth/authorize", "http://github.com/login/device", "https://github.com.evil.example/a/b/pull/1",
                        "https://github.com@evil.example/login/device", "https://github.com/a/b/pull/1/../../settings", "https://github.com/a/b/pull/1#x", "https://github.com/a/b/pull/1\n", "file:///etc/passwd", *good):
            self.assertIsNone(await page.evaluate("(address) => open(address, '_blank', 'noopener')", address))
        opened = lambda: [line.removeprefix("OPENS ") for line in said.read_text().splitlines() if line.startswith("OPENS ")]  # noqa: E731
        await until(lambda: opened()[-1:] == good[1:], 20)
        self.assertEqual(opened(), ["https://github.com/a/b/pull/1", *good])  # a line break is no part of an address

    def test_the_app_knows_the_form_of_a_key_as_doctor_does(self):
        ais = (ROOT / "app" / "ais.js").read_text()
        for provider, form in doctor.KEYS.items():
            self.assertIn(f"form: /^{form.pattern}$/", ais)
            with mock.patch("os.read", return_value=b"wrong\n"), self.assertRaises(SystemExit) as no:
                doctor._typed(provider)
            self.assertIn(f'wrong: "{no.exception}"', ais)

    async def test_a_folder_is_chosen_for_a_new_room(self):
        box = Path(self.user.parent, "box.js")
        box.write_text(f"""const answers = [[], [{json.dumps(str(self.home) + "/ä #1")}]];
            require("electron").dialog.showOpenDialog = async (win, {{ properties }}) => ({{ filePaths: properties.includes("openDirectory") ? answers.shift() : ["wrong"] }});""")
        app, page = await self.begin("-r", str(box))
        await page.evaluate("window.same = true")
        await page.get_by_role("button", name="New room").click()
        where = page.get_by_label("Project directory")
        await where.fill("/typed")
        await page.get_by_role("button", name="Choose a folder").click()  # and cancelled
        await asyncio.sleep(0.5)
        await expect(where).to_have_value("/typed")
        await page.get_by_role("button", name="Choose a folder").click()
        await expect(where).to_have_value(f"{self.home}/ä #1")
        self.assertTrue(await page.evaluate("window.same"))  # the page was not loaded anew, so its login holds
        browser = await self.playwright.chromium.connect_over_cdp(self.window)
        self.assertEqual(len(browser.contexts[0].pages), 1)

    async def test_if_the_app_is_killed_every_agent_ends_all_the_same(self):
        async def kill(app, page):
            app.kill()

        hub = await self.ends(kill, -signal.SIGKILL)
        await until(lambda: not hub & processes().keys(), 20)


if __name__ == "__main__":
    unittest.main()
