"""M4 step 5: what the page shows of worktrees and test runs, and what it lets the human do (M4_PLAN.md section 6, AC-22).

    uv run --locked --group ui python -m unittest -v tests.m4_ui

The human gives commands, starts and cancels runs and answers requests on the page alone, in a headless Chromium. Agents are the
simulated CLIs, and ask for a run as their room tool does. Every run is a real one, on a git repository that is made here.
"""
import asyncio
import json
import os
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from playwright.async_api import expect

from agent_room import fence, hub as hub_module, verify, web
from agent_room.fake import FakeAdapter

from .m3_ui import COOKIE, FOREIGN, SECRET, SIZES, UiCase
from .m4_verify import GIT, OPEN, Repository, running
from .util import until

NAP = f"sleep 61.{os.getpid()}"  # a command that takes a minute, and can be told from those of another suite that runs at the same time
TOLD = ("turn", 0, 3), ("turn", 8, None)  # a turn in which the simulated Codex takes in a message, and says nothing. Without a script for it, it exits
ALLOW_MEANS = ("This runs the agent's code as you, outside any sandbox. If you allow more than \"just this one\", these commands run "
               "without asking on any commit an agent names.")
BARE_MEANS = " Allow runs this outside any sandbox, with all your rights."


class Code(UiCase):
    """Beside the room of the other UI tests, a room `code` on a repository with one commit on `main`. It is the one that is open."""
    sh, commit = Repository.sh, Repository.commit

    async def asyncSetUp(self):
        await super().asyncSetUp()  # the browser comes first: it is looked for in the real home folder
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.outside, self.project = Path(folder.name), f"{folder.name}/project"
        for path in (f"{folder.name}/user", self.project):
            os.mkdir(path)
        patched = mock.patch.dict(os.environ, {"HOME": f"{folder.name}/user"})
        patched.start()
        self.addCleanup(patched.stop)
        self.sh("git init -q -b main .")
        self.sha = self.commit("echo one > a.txt")
        self.room = self.hub.create_room("code", self.project)
        self.addCleanup(shutil.rmtree, Path(verify.place(self.dir, "code", "a")).parents[1], True)
        await self.visit("code")

    def in_the_list(self, room):
        return self.page.get_by_role("navigation", name="Rooms").get_by_role("button", name=room)

    async def visit(self, room):
        await self.in_the_list(room).click()
        await expect(self.in_the_list(room)).to_have_attribute("aria-current", "true")


class Tests(Code):
    async def open_tests(self):
        """The dialog. Its button also says whether a test is running."""
        dialog = self.page.get_by_role("dialog", name="Tests", exact=True)
        if not await dialog.is_visible():
            await self.page.get_by_role("complementary").get_by_role("button", name=re.compile("^Tests")).click()
        return dialog

    async def what_runs(self):
        """What the dialog says beside its button: each command by its name, to the letter."""
        return await self.page.locator("#what-runs").evaluate("e => [...e.querySelectorAll('dt')].map((dt) => [dt.textContent, dt.nextSibling.textContent])")

    async def given(self, test, setup=""):
        """The human gives the room these commands. The dialog stays open."""
        await expect(self.page.locator("#branches label")).to_have_count(sum(1 for a in self.q("SELECT * FROM agents WHERE room_id=?", self.room) if self.hub.branch(a)))
        dialog = await self.open_tests()  # what is chosen in it does not change while it is open
        commands = dialog.get_by_role("form", name="Commands", exact=True)
        if not await commands.is_visible():
            await dialog.get_by_text("Change the commands").click()
        await self.fill(commands, Setup_command=setup, Test_command=test)
        await self.press(commands, "Save")
        await expect(self.page.locator("#what-runs dd")).to_have_text([setup, test] if setup else [test])

    def row(self, run):
        return self.page.locator("#runs").get_by_role("listitem", name=f"Run {run}", exact=True)

    async def run_tests(self, what=None, ref=None):
        """Click on "Run the tests", for this or for what is chosen there. Returns the run's number."""
        form = (await self.open_tests()).get_by_role("form", name="Test a commit")
        if what:
            await form.get_by_role("radio", name=what).check()
        if ref is not None:
            await form.get_by_label("Commit", exact=True).fill(ref)
        last, refused = self.last(), ""
        await self.press(form, "Run the tests")
        for _ in range(400):  # git may take its time
            refused = await form.get_by_role("alert").text_content()
            if refused or self.last() > last:
                break
            await asyncio.sleep(0.02)
        self.assertEqual((refused, self.last()), ("", last + 1))
        return self.last()

    def last(self):
        return self.q("SELECT COALESCE(MAX(id), 0) FROM test_runs")[0][0]

    def record_of(self, run):
        return dict(self.q("SELECT * FROM test_runs WHERE id=?", run)[0])

    async def over(self, run):
        await until(lambda: self.record_of(run)["state"] not in OPEN, 20)
        return self.record_of(run)

    async def asks(self, agent_id):
        """An agent asks for a run of its own commit. Returns the request that the human gets, with nothing in front of it."""
        if await (dialog := self.page.get_by_role("dialog", name="Tests", exact=True)).is_visible():
            await self.press(dialog, "Done")
        before = max(self.hub.pending, default=0)
        await self.hub.verify(self.room, None, agent_id)
        await until(lambda: max(self.hub.pending, default=0) > before)
        return self.card(max(self.hub.pending))

    async def told(self, place="#messages"):
        """What is said of each run there, in order, and in which color."""
        return await self.page.locator(f"{place} .run > summary > :nth-child(2)").evaluate_all("all => all.map((e) => [e.textContent, e.querySelector('b').dataset.mood])")

    async def test_an_agent_with_turbo_works_in_a_copy_until_its_work_is_brought_back(self):
        tried, answers = asyncio.Event(), ["it does not start on this Mac (TimeoutError)", None]

        async def holds(home):  # the page needs it at once, to say what an agent has changed
            await tried.wait()
            return answers.pop(0)

        async def listening(port):
            return [port]
        for name, value in (("MAC", True), ("holds", holds), ("listening", listening), ("KNOCK", "exit 0"), ("wall", lambda file, text: ["/usr/bin/env"])):
            patched = mock.patch.object(fence, name, value)
            patched.start()
            self.addCleanup(patched.stop)
        self.hub.live, self.hub.adapter_factory = True, FakeAdapter
        plain = self.hub.create_agent(self.room, "plain", "codex", "sim", "workspace")[0]
        await self.hub.start_agent(plain)
        await self.page.reload()
        form = await self.open("Add an agent")
        turbo = form.get_by_role("radio", name="Turbo")
        await self.seen(form, "Not now: Agent Room is still trying out its sandbox.")
        await self.fill(form, Name="t")
        await turbo.check()
        tried.set()
        await until(lambda: self.hub._wall and self.hub._wall.done())
        await self.seen(form, "Not now: the sandbox does not hold on this Mac: it does not start on this Mac (TimeoutError).")
        await self.press(form, "Add agent")
        await self.seen(form, "(TimeoutError). It is being tried again: ask once more in a few seconds")
        self.assertTrue(await form.locator(".error").evaluate(  # the buttons don't cover it
            "(e) => { const { x, bottom } = e.getBoundingClientRect(); return e.contains(document.elementFromPoint(x + 9, bottom - 9)); }"))
        await self.seen(form, "on its own copy of the project, without the internet, your other files or your logins")
        await expect(turbo).to_be_checked()  # or the next try would add one that works outside
        await self.press(form, "Add agent")
        await self.seen(self.agent_box("t"), "Idle")
        await self.open_row("t")
        box = self.agent_box("t")
        await self.seen(box, "What it commits comes into your project only when you bring it back.")
        await self.seen(box, "on its own copy of the project. \"Bring its work back\" puts what it has committed on the branch room/code/t")
        await expect(box.locator("option:not([disabled])")).to_have_text(["Turbo"])
        await self.seen(box, "It has been started before, so it can't change from Turbo any more: add a new agent for that.")
        await self.page.locator("#text").fill("/audit")
        await self.seen(self.page.locator("#keys"), "but with Turbo your own skills don't work")
        await self.page.locator("#text").fill("")
        await self.press(box, "Bring its work back")
        await self.seen(box, "t has not committed anything yet")
        agent, = self.q("SELECT id FROM agents WHERE name='t'")[0]
        await self.hub.run_command(agent, f"echo two > b.txt; git add .; {GIT} commit -qm two")
        await self.seen(self.page.locator("#messages"), "echo two > b.txt")
        await expect(self.page.locator("#cards li")).to_have_count(0)
        await self.press(box, "Bring its work back")
        await self.seen(self.page.locator("#messages"), "is in your project now, on the branch room/code/t.")
        await expect(self.page.locator("#news")).to_have_text(f"The work of t up to commit {self.sh('git rev-parse room/code/t')[:12]} is on the branch room/code/t now.")  # for a screen reader
        await expect(box.get_by_role("button", name="Bring its work back")).to_be_focused()  # although it was off for a while
        self.assertEqual(self.sh("git log --format=%s room/code/t; ls"), "two\nwork\na.txt")
        await self.given("cat b.txt")
        self.assertEqual((await self.over(await self.run_tests("t room/code/t")))["output_tail"], "two\n")
        await self.press(await self.open_tests(), "Done")
        await self.open_row("plain")
        await expect(self.agent_box("plain").locator("option[disabled]")).to_have_text("Turbo")  # it has a branch of its own already
        await self.seen(self.agent_box("plain"), "it can't change to Turbo any more: add a new agent for that.")
        await expect(self.agent_box("plain").get_by_role("button", name="Bring its work back")).to_be_hidden()

    # ---- 1. the two commands

    async def test_on_a_mac_it_is_the_sandbox_unless_the_human_wants_one_run_outside(self):
        async def holds(home):
            return None
        for name, value in (("MAC", True), ("holds", holds), ("KNOCK", "exit 0"), ("wall", lambda file, text: ["/usr/bin/env", "WALLED=yes"])):
            patched = mock.patch.object(fence, name, value)
            patched.start()
            self.addCleanup(patched.stop)
        await self.page.reload()
        await self.given("echo [$WALLED]")
        form = (await self.open_tests()).get_by_role("form", name="Test a commit")
        outside, says = form.get_by_role("checkbox", name="outside the sandbox"), form.locator("#how-runs")
        await expect(says).to_contain_text("in a sandbox. It can't read or change your other files. Setup can only reach npm and PyPI.")
        await outside.check()
        await expect(says).to_have_text("Agent Room copies that commit into its own folder and runs this there, as you.")
        size = await outside.bounding_box()
        self.assertAlmostEqual(size["width"], size["height"], delta=0.5)
        await self.page.evaluate("$('commands').querySelector('form').dataset.room = 'another'; renderTests()")  # as after a change of the room
        await expect(outside).not_to_be_checked()
        await expect(says).to_contain_text("in a sandbox.")
        await outside.check()
        run = self.row(await self.run_tests(ref="main"))
        await expect(run).to_contain_text("Tests passed on")
        await expect(run.locator(".why")).to_have_text(": outside the sandbox")
        await expect(outside).not_to_be_checked()  # that was for one run
        run = await self.run_tests()
        self.assertEqual(((await self.over(run))["reason"], self.record_of(run)["output_tail"]), (None, "[yes]\n"))
        await expect(self.row(run).locator(".why")).to_have_text("")
        await self.page.keyboard.press("Escape")
        card = await self.asks(await self.launch("ann", "codex"))
        await expect(card.locator(".risk")).to_contain_text("This runs the agent's code in Agent Room's sandbox.")
        await expect(card.locator(".risk")).to_contain_text("they can reach other programs on this Mac that listen for connections, like a database.")

    async def test_ac22_the_commands_are_given_with_a_room_and_changed_later(self):
        saved = lambda room: self.q("SELECT setup_command, test_command FROM rooms WHERE name=?", room)[0][:]
        rooms = (await self.open("New room")).get_by_role("form", name="New room")
        await self.fill(rooms, Name="given", Project_directory=self.project, Setup_command="npm ci", Test_command="npm test")
        await self.press(rooms, "Create room")
        await expect(self.in_the_list("given")).to_have_attribute("aria-current", "true")
        dialog = await self.open_tests()
        commands = dialog.get_by_role("form", name="Commands", exact=True)
        await expect(self.page.locator("#what-runs dd").first).to_have_text("npm ci")
        self.assertEqual((await self.what_runs(), saved("given")), ([["setup", "npm ci"], ["tests", "npm test"]], ("npm ci", "npm test")))
        await expect(commands).to_be_hidden()

        await dialog.get_by_text("Change the commands").click()
        self.assertEqual([await commands.get_by_label(label).input_value() for label in ("Setup command", "Test command")], ["npm ci", "npm test"])
        await self.fill(commands, Setup_command="", Test_command="npm run 'a\u202eb'")
        self.assertEqual(await self.what_runs(), [["setup", "npm ci"], ["tests", "npm test"]])  # what is typed does not run
        await self.press(commands, "Save")
        await expect(commands).to_be_hidden()
        await expect(self.page.locator("#what-runs dd")).to_have_count(1)
        self.assertEqual((saved("given"), await self.what_runs()), (("", "npm run 'a\u202eb'"), [["tests", "npm run 'a\\u202eb'"]]))  # and what cannot be seen is spelled out

        await dialog.get_by_text("Change the commands").click()  # what is typed for one room is not saved for another
        await commands.get_by_label("Test command").fill("typed in the wrong room")
        await self.press(dialog, "Done")
        await self.visit("code")  # it has none yet: it asks for one, and offers nothing to click
        await self.open_tests()
        await expect(dialog.get_by_text("Which command runs the tests?")).to_be_visible()
        await expect(dialog.get_by_role("button", name="Run the tests")).to_be_hidden()
        self.assertEqual(await commands.get_by_label("Test command").input_value(), "")
        await self.fill(commands, Test_command="make test")
        await self.press(commands, "Save")
        await expect(dialog.get_by_role("button", name="Run the tests")).to_be_visible()
        self.assertEqual((saved("code"), saved("given")), (("", "make test"), ("", "npm run 'a\u202eb'")))

    async def test_ac22_a_refused_command_is_said_and_can_be_put_right(self):
        """The room is there by then, so the dialog for it opens. The page is slow here: it still shows the room from before."""
        secret, why = "TOKEN=ghp_abcdefghijklmnopqrstuvwxyz0123456789 make", "a command must be text, and must not contain a credential"
        read = asyncio.Event()

        async def later(route):
            await read.wait()
            await route.continue_()

        await self.page.route("**/state?*", later)
        rooms = (await self.open("New room")).get_by_role("form", name="New room")
        await self.fill(rooms, Name="refused", Project_directory=self.project, Setup_command="npm ci", Test_command=secret)
        await self.press(rooms, "Create room")
        commands = self.page.get_by_role("dialog", name="Tests", exact=True).get_by_role("form", name="Commands", exact=True)
        await self.seen(commands.get_by_role("alert"), why)
        saved = lambda room="refused": self.q("SELECT setup_command, test_command FROM rooms WHERE name=?", room)[0][:]
        typed = lambda: asyncio.gather(*(commands.get_by_label(label).input_value() for label in ("Setup command", "Test command")))
        self.assertEqual((saved(), await typed()), (("", ""), ["npm ci", secret]))
        await self.press(commands, "Save")  # the same again
        await self.seen(commands.get_by_role("alert"), why)
        self.assertEqual((saved(), await typed()), (("", ""), ["npm ci", secret]))
        await self.fill(commands, Test_command="make")
        await self.press(commands, "Save")
        await until(lambda: "make" in saved() + saved("code"))
        self.assertEqual((saved(), saved("code")), (("npm ci", "make"), ("", "")))
        read.set()
        await expect(self.page.locator("#what-runs dd")).to_have_text(["npm ci", "make"])
        await expect(self.in_the_list("refused")).to_have_attribute("aria-current", "true")

    # ---- 2. a click tests a commit

    async def test_ac22_a_click_tests_an_agents_branch_or_a_commit(self):
        ann, bob = await self.launch("ann", "codex"), await self.launch("bob", "claude")
        anns, bobs = [self.commit(f"echo {name} > a.txt", self.hub.agent(agent)["worktree_path"]) for name, agent in (("ann", ann), ("bob", bob))]
        self.sh(f"git tag room/code/bob {self.sha}; git tag v1 {self.sha}")  # git takes a tag before a branch of the same name
        await self.given("cat a.txt", "true")
        asked, dialog = [], await self.open_tests()
        self.page.on("request", lambda request: request.url.endswith("/api/verify") and asked.append(json.loads(request.post_data)))
        form = dialog.get_by_role("form", name="Test a commit")
        self.assertEqual([re.sub(r"\s+", " ", text) for text in await form.locator("#what label").evaluate_all("all => all.map((e) => e.innerText)")],
                         ["ann room/code/ann", "bob room/code/bob", "Another commit By its SHA, or the name of a branch or a tag"])
        await expect(form.get_by_role("radio", name="ann")).to_be_checked()
        await expect(form.locator("[name=ref]")).to_be_hidden()  # nothing to type for a branch
        self.assertEqual(await self.what_runs(), [["setup", "true"], ["tests", "cat a.txt"]])  # what the click approves
        for shown in (self.page.locator("#what-runs"), form.get_by_text("as you and outside any sandbox"), form.get_by_role("button", name="Run the tests")):
            await expect(shown).to_be_in_viewport(ratio=1)
        for what, ref, sent, sha, says in (("bob", None, "refs/heads/room/code/bob", bobs, "bob"), (None, None, "refs/heads/room/code/bob", bobs, "bob"),  # the choice stays
                                           ("ann", None, "refs/heads/room/code/ann", anns, "ann"), ("Another commit", " v1 ", "v1", self.sha, "one"),
                                           (None, anns[:10], anns[:10], anns, "ann"), (None, "main", "main", self.sha, "one")):
            with self.subTest(what, ref=ref):
                run = await self.run_tests(what, ref)
                if what == "bob":  # what comes in while the dialog is closed does not change the choice either
                    await self.press(dialog, "Done")
                    await expect(self.page.locator("#messages .run")).to_have_count(1)
                    await self.open_tests()
                row = await self.over(run)
                self.assertEqual((asked[-1], row["commit_sha"], row["requested_by_agent_id"], row["output_tail"]),
                                 ({"room_id": self.room, "ref": sent, "shown": {"setup_command": "true", "test_command": "cat a.txt"}}, sha, None, f"{says}\n"))
                await self.seen(self.row(run), f"Tests passed on {sha[:12]} for you")
        self.assertEqual(self.q("SELECT COUNT(*) FROM permission_requests")[0][0], 0)  # nobody was asked

        for ref, why in (("nope", "that is no commit of this project"), ("-x", "a ref that starts with - is refused"), (" ", "name a branch or a commit")):
            await form.get_by_label("Commit", exact=True).fill(ref)
            await self.press(form, "Run the tests")
            await self.seen(form.get_by_role("alert"), why)
            self.assertEqual((self.last(), await form.get_by_label("Commit", exact=True).input_value()), (6, ref))
        await form.get_by_label("Commit", exact=True).fill("")
        await self.press(form, "Run the tests")
        self.assertEqual((self.last(), len(asked)), (6, 9))  # there is nothing to ask for
        await form.get_by_label("Commit", exact=True).fill("main")
        await self.press(dialog, "Done")
        await self.visit("demo")  # nor does it stay chosen, or typed, for another room
        await self.visit("code")
        await self.open_tests()
        await expect(form.get_by_role("radio", name="ann")).to_be_checked()
        self.assertEqual(await form.locator("[name=ref]").input_value(), "")

    async def test_ac22_a_click_approves_the_commands_that_the_page_shows(self):
        """They can be changed in another tab, and this one is slow: it is not told, and looks again only when it has a reason to."""
        await self.given("echo one", "true")
        asked = []
        with mock.patch.object(web, "POLL", 3600):
            self.page = await self.sign_in()
            await self.visit("code")
        self.page.on("request", lambda request: request.url.endswith("/api/verify") and asked.append(json.loads(request.post_data)["shown"]))
        form, shown = (await self.open_tests()).get_by_role("form", name="Test a commit"), self.page.locator("#what-runs dd")
        await form.get_by_label("Commit", exact=True).fill("main")
        old = ["true", "echo one"]
        for new in (["true", "echo two\u202e"], ["false", "echo two\u202e"]):
            self.hub.set_commands(self.room, new[1], new[0])
            await expect(shown).to_have_text([text.replace("\u202e", "\\u202e") for text in old])
            await self.press(form, "Run the tests")
            await self.seen(form.get_by_role("alert"), "the commands have changed since they were shown to you, so nothing was run")
            await expect(shown).to_have_text([text.replace("\u202e", "\\u202e") for text in new])  # now it shows them, and what was typed is still there
            self.assertEqual((self.last(), asked[-1], await form.get_by_label("Commit", exact=True).input_value()), (0, dict(zip(("setup_command", "test_command"), old)), "main"))
            old = new
        run = await self.run_tests()  # and this click approves them
        row = await self.over(run)
        self.assertEqual((row["setup_command"], row["command"], row["reason"], asked[-1]), (*new, "setup", dict(zip(("setup_command", "test_command"), new))))

    async def test_ac22_a_click_tests_what_was_chosen_when_it_was_made(self):
        """An agent that gets its branch meanwhile comes into the list, and takes nobody's place. The run is seen, however long the list is."""
        first = await self.launch("ann", "codex", start=False)
        for name in ("bob", "cat", "dan", "eve"):
            await self.launch(name, "codex")
        await self.page.set_viewport_size({"width": 1024, "height": 600})
        await self.given("true")
        chosen = self.page.locator("#what label:has(:checked) b")
        await expect(chosen).to_have_text("bob")
        await self.hub.start_agent(first)  # from another tab
        await expect(self.page.locator("#what label")).to_have_count(6)
        await expect(chosen).to_have_text("bob")
        await self.press(self.page.get_by_role("form", name="Test a commit"), "Run the tests")
        await expect(self.row(1)).to_be_in_viewport(ratio=1)
        await self.press(await self.open_tests(), "Done")
        await self.visit("demo")
        await self.visit("code")
        await expect(chosen).to_have_text("ann")

    async def test_ac22_without_a_room_there_are_no_tests(self):
        with tempfile.TemporaryDirectory() as home:
            await self.restart(home)
            page = await self.sign_in()
            await expect(page.locator("#next-step")).to_be_visible()  # it has read how things are; before that, this button is hidden anyway
            await expect(page.locator("#open-tests")).to_be_hidden()
            await self.restart()  # the other home is about to go

    async def test_ac22_a_room_without_a_repository_says_so(self):
        await self.visit("demo")
        dialog = await self.open_tests()
        await expect(dialog).to_have_text(re.compile("This project wasn't a git repository when you made the room, so there's no commit to test."), use_inner_text=True)
        for offer in (dialog.get_by_role("form"), dialog.get_by_role("button", name="Run the tests"), dialog.get_by_text("Recent runs")):
            await expect(offer).to_be_hidden()
        await self.press(dialog, "Done")
        await self.visit("code")
        await self.seen(await self.open_tests(), "None in this room yet.")

    # ---- 3. cancel

    async def test_ac22_what_has_not_ended_can_be_cancelled(self):
        ann = await self.launch("ann", "codex")
        await self.given("true")
        done = await self.run_tests()
        await self.over(done)
        await self.given(NAP)
        at_work, queued = await self.run_tests(), await self.run_tests()
        waiting = (await self.hub.verify(self.room, None, ann))["run"]
        await until(lambda: running(NAP))
        button = self.page.locator("#open-tests")
        await expect(button).to_have_text("TestsRunning")
        await expect(self.row(done).get_by_role("button", name="Cancel")).to_be_hidden()
        for run, how, whose in ((waiting, "Tests wait for you", "ann"), (queued, "Tests queued", "you"), (at_work, "Tests running", "you")):
            with self.subTest(how):
                await self.seen(self.row(run), f"{how} on {self.sha[:12]} for {whose}")
                await expect(self.row(run).get_by_role("button", name="Cancel")).to_be_visible()
                await self.press(self.row(run), "Cancel")
                await self.seen(self.row(run), f"Tests cancelled by you on {self.sha[:12]} for {whose}")
                await expect(self.row(run).get_by_role("button", name="Cancel")).to_be_hidden()
                self.assertEqual((await self.over(run))["state"], "cancelled")
        self.assertEqual((running(NAP), self.hub.pending), ([], {}))
        await expect(button).to_have_text("Tests")

    async def test_ac22_a_run_whose_end_could_not_be_stored_can_be_cleared(self):
        """It is on record as running, and nothing runs. The hub finds that out when it is asked to cancel it (AC-19)."""
        self.hub.db.execute("INSERT INTO test_runs(room_id, commit_sha, setup_command, command, state) VALUES (?,?,'','true','running')", (self.room, self.sha))
        await self.given("true")
        await self.press(self.row(1), "Cancel")
        await self.seen(self.page.locator("#runs-error"), "no verification 1 that has not ended")
        await self.seen(self.row(1), f"Tests interrupted on {self.sha[:12]} for you: the hub ended before it did, or could not store its result")
        await expect(self.row(1).get_by_role("button", name="Cancel")).to_be_hidden()

    # ---- 4. the result

    async def test_ac22_every_ending_is_told_in_words(self):
        agents = {name: await self.launch(name, "codex", *TOLD * 2) for name in ("ann", "bob", "cat")}  # bob hears of two
        short, expected = self.sha[:12], []

        async def ends(words, mood, state, whose="you", why=""):
            await self.over(self.last())
            self.assertEqual(self.record_of(self.last())["state"], state)
            expected.append([f"{words} on {short} for {whose}{why and f': {why}'}", mood])
            await expect(self.page.locator("#messages .run")).to_have_count(len(expected))
            await expect(self.in_the_list("code").locator(".doing")).to_have_text(f"Agent Room: {words}")

        for test, setup, how in (("true", "", ("Tests passed", "ok", "passed")), ("exit 3", "", ("Tests failed", "bad", "failed", "you", "exit status 3")),
                                 ("true", "exit 4", ("Setup failed", "bad", "failed", "you", "exit status 4, so the tests did not run"))):
            await self.given(test, setup)
            await self.run_tests()
            await ends(*how)
        for limit, test, setup, during in ((0, "true", "", "the checkout"), (4, "true", NAP, "setup"), (4, NAP, "", "the tests")):
            await self.given(test, setup)
            with mock.patch.object(hub_module, "VERIFY_TIMEOUT", limit):
                await self.run_tests()
                await ends("Tests timed out", "bad", "timed out", "you", f"during {during}")
        go = self.outside / "go"
        await self.given(f"until test -e {go}; do sleep 0.1; done")
        await self.run_tests()
        await until(lambda: any(Path(self.dir).glob("verify/*/repo/a.txt")))
        await self.run_tests()
        os.rename(self.project, self.project + "-gone")  # before the second one has its turn
        go.touch()
        await self.over(self.last() - 1)
        expected.append([f"Tests passed on {short} for you", "ok"])
        await ends("Tests could not run", "bad", "error", "you", "GitError")
        os.rename(self.project + "-gone", self.project)

        anns, bobs = await self.asks(agents["ann"]), await self.asks(agents["bob"])
        await anns.get_by_label("Answer for").select_option(label="everywhere, only to deny")
        await self.press(anns, "Deny")
        await self.over(self.last() - 1)
        expected.append([f"Tests not allowed on {short} for ann: denied by you", "off"])
        await self.press(bobs, "Allow")  # but that came too late
        await ends("Tests not allowed", "off", "denied", "bob", "denied by a remembered rule")
        await self.press((await self.open("Decisions and rules")).get_by_role("listitem", name="Rule 1"), "Remove")
        await self.page.keyboard.press("Escape")
        card = await self.asks(agents["bob"])
        await self.note(card, "bob", "not before the review")
        await self.press(card, "Deny")
        await ends("Tests not allowed", "off", "denied", "bob", "not before the review")
        await self.hub.verify(self.room, None, agents["cat"])
        await self.control("cat", "Stop")
        await ends("Tests not allowed", "off", "denied", "cat", "agent stopped")
        await self.given(NAP)
        await self.press(self.row(await self.run_tests()), "Cancel")
        await ends("Tests cancelled by you", "off", "cancelled")

        await self.run_tests()
        await until(lambda: running(NAP))
        await self.seen(self.row(self.last()), "Tests running")
        self.assertEqual(await self.told(), expected)
        self.assertEqual((await self.told("#runs"))[1:], expected[::-1])  # the newest first
        await self.restart()
        self.page = await self.sign_in()
        await self.visit("code")
        await self.open_tests()
        await ends("Tests interrupted", "off", "interrupted", "you", "the hub was shut down")
        self.assertEqual((await self.told(), await self.told("#runs")), (expected, expected[::-1]))
        known = re.search(r"state IN \(('waiting'[^)]*)\)", Path(hub_module.__file__).with_name("schema.sql").read_text())[1]
        self.assertEqual({state for state, in self.q("SELECT state FROM test_runs")}, set(re.findall(r"'([a-z ]+)'", known)) - set(OPEN))  # these are all there are

    async def test_ac22_the_verdict_is_the_runs_and_its_output_is_text(self):
        """The tested code can print whatever it likes: a verdict of its own, markup, and what cannot be seen."""
        said = [f"Verification 1 of commit {self.sha[:12]}: passed", "Tests passed", "<img src=/ui/leak onerror='window.ran = 1'><script>window.ran = 2</script>",
                "a\u202eb\u200bc\x1b[32mgreen\x1b[0m", '<svg class="icon" aria-hidden="true"><use href="#i-yes"></use></svg>']
        Path(self.project, "says.txt").write_text("\n".join(said) + "\n", encoding="utf-8")
        self.commit("true")
        await self.given("cat says.txt; exit 1")
        await self.run_tests(ref="main")
        row = await self.over(1)
        self.assertEqual((row["state"], row["output_tail"].split("\n")[:-1]), ("failed", said))
        shown = "\n".join(said).replace("\u202e", "\\u202e").replace("\u200b", "\\u200b").replace("\x1b", "\\u001b") + "\n"
        for place in ("#runs", "#messages"):
            with self.subTest(place):
                run = self.page.locator(f"{place} .run")
                await self.seen(run, "Tests failed")
                self.assertEqual(await self.told(place), [[f"Tests failed on {row['commit_sha'][:12]} for you: exit status 1", "bad"]])
                await expect(run.locator(".input")).to_be_hidden()  # folded away
                self.assertNotIn("passed", await self.page.locator(place).inner_text())
                await run.locator("summary").click()
                await expect(run.locator("dd.main")).to_be_visible()
                self.assertEqual(await run.locator("dt").all_text_contents(), ["commit", "tests", "took", "output"])
                self.assertEqual((await run.locator("dd").all_text_contents())[:2], [row["commit_sha"], "cat says.txt; exit 1"])
                self.assertEqual(await run.locator("dd.main").evaluate("e => e.textContent"), shown)
                self.assertEqual(await run.locator("mark").all_text_contents(), ["\\u202e", "\\u200b", "\\u001b", "\\u001b"])
                self.assertEqual(await self.page.locator(place).evaluate(FOREIGN), [])
                self.assertEqual(await run.locator("svg").count(), 1)  # the exact copy of an icon is text as well
            if place == "#runs":
                await run.locator("dd.main").evaluate("e => { e.read = true }")
                self.hub._insert_message(self.room, None, "human", "chat", None, "something else")
                await self.seen(self.page.locator("#messages > li").last, "something else")
                self.assertTrue(await run.locator("dd.main").evaluate("e => e.read"))  # whoever reads it is not disturbed
                await self.press(await self.open_tests(), "Done")
        self.assertIsNone(await self.page.evaluate("window.ran"))
        self.assertEqual([url for url in self.asked if "leak" in url], [])

    async def test_ac22_the_last_twenty_runs_are_listed_and_each_message_has_its_own(self):
        for n in range(1, 31):
            message = self.hub._insert_message(self.room, None, "hub", "test", None, f"Verification {n} of commit {self.sha[:12]}: passed")
            state = "running" if n == 3 else "passed"  # one that is older than the last twenty and has not ended
            self.hub.db.execute("INSERT INTO test_runs(room_id, commit_sha, setup_command, command, state, exit_code, output_tail, message_id) VALUES (?,?,'','true',?,?,?,?)",
                                (self.room, f"{n:040x}", state, 0 if state == "passed" else None, "", message if state == "passed" else None))
        for n in range(200):  # as much as the page starts with
            self.hub._insert_message(self.room, None, "human", "chat", None, f"message {n}")
        await self.given("true")
        await expect(self.page.locator("#messages > li")).to_have_count(200)
        await expect(self.page.locator("#runs > li")).to_have_count(21)
        self.assertEqual(await self.page.locator("#runs > li").evaluate_all("all => all.map((e) => e.ariaLabel)"), [f"Run {n}" for n in (*range(30, 10, -1), 3)])
        await self.press(await self.open_tests(), "Done")
        await expect(self.page.locator("#messages .run")).to_have_count(0)
        await self.press(self.page, "Show older messages")
        await expect(self.page.locator("#messages > li")).to_have_count(230)
        await expect(self.page.locator("#messages .run")).to_have_count(29)
        self.assertEqual((await self.told())[0], [f"Tests passed on {1:040x}"[:28] + " for you", "ok"])

    # ---- 5. a request to run the tests

    async def test_ac22_a_request_says_what_an_allow_means(self):
        ann = await self.launch("ann", "codex", *TOLD, *TOLD)
        await self.given("cat a.txt", "true")
        await self.press(await self.open_tests(), "Done")
        rules = lambda: [tuple(row) for row in self.q("SELECT scope, scope_id, tool, decision FROM permission_rules")]
        _, rid, other = await self.request(ann, command="make")
        self.assertEqual(await other.locator(".how strong").all_text_contents(), [BARE_MEANS])
        self.assertEqual((await other.locator("option").all_text_contents())[-1], "every time, everywhere")
        await other.get_by_label("Answer for").select_option(label="every time, everywhere")
        await expect(other.get_by_role("button", name="Allow")).to_be_enabled()
        await other.get_by_label("Answer for").select_option(label="just this one")
        await self.press(other, "Deny")
        await self.seen(other, "Denied by you")

        card = await self.asks(ann)
        await self.press(self.page.locator("#queue"), "Clear decided")
        await expect(card.get_by_role("button", name="Allow")).to_be_in_viewport(ratio=1)
        self.assertEqual(await card.locator(".risk").all_text_contents(), [ALLOW_MEANS])
        self.assertEqual(await card.locator("dd").all_text_contents(), [self.sha, "true", "cat a.txt"])
        await self.seen(self.agent_box("ann"), "Wants to run the tests")
        answer, allow, deny = card.get_by_label("Answer for"), card.get_by_role("button", name="Allow"), card.get_by_role("button", name="Deny")
        self.assertEqual(await answer.locator("option").all_text_contents(), ["just this one", "every time ann asks this", "every time in code", "everywhere, only to deny"])
        for label, can in (("everywhere, only to deny", False), ("every time ann asks this", True), ("every time in code", True), ("just this one", True), ("everywhere, only to deny", False)):
            await answer.select_option(label=label)
            await (expect(allow).to_be_enabled() if can else expect(allow).to_be_disabled())
            await expect(deny).to_be_enabled()
        shown = await answer.evaluate("e => { const own = document.createElement('canvas').getContext('2d'), s = getComputedStyle(e); own.font = s.font; return [own.measureText(e.selectedOptions[0].text).width, e.clientWidth - parseFloat(s.paddingLeft) - parseFloat(s.paddingRight)] }")
        self.assertLessEqual(*shown)  # all of it can be read when the list is closed
        await self.press(card, "Deny")
        self.assertEqual(((await self.over(1))["state"], rules()), ("denied", [("global", None, "verify", "deny")]))

        await self.open("Decisions and rules")
        rule = self.page.get_by_role("listitem", name="Rule 1")
        await expect(rule.locator("dd")).to_have_count(2)
        self.assertEqual((await rule.locator("dt").all_text_contents(), await rule.locator("dd").all_text_contents()), (["setup_command", "test_command"], ["true", "cat a.txt"]))
        await self.press(rule, "Remove")
        await self.page.keyboard.press("Escape")
        line = self.page.locator("#messages .entry").last
        await expect(line).to_have_text(f"ann asked to test {self.sha[:12]} Denied by you")

        card = await self.asks(ann)
        await card.get_by_label("Answer for").select_option(label="every time ann asks this")
        await self.press(card, "Allow")
        await self.over(2)
        sha = self.commit("echo two > a.txt", self.hub.agent(ann)["worktree_path"])
        await self.hub.verify(self.room, None, ann)  # it is as the page has said: also on another commit
        row = await self.over(3)
        self.assertEqual((row["commit_sha"], row["state"], row["output_tail"], self.hub.pending), (sha, "passed", "two\n", {}))
        await expect(line).to_have_text(re.compile(f"^ann asked to test {sha[:12]} Allowed by rule"))

    async def test_ac22_the_page_cannot_allow_everywhere(self):
        """Not even past its own button: the request goes on waiting, and the hub says why."""
        ann = await self.launch("ann", "codex")
        await self.given("true")
        card = await self.asks(ann)
        await card.get_by_label("Answer for").select_option(label="everywhere, only to deny")
        await card.get_by_role("button", name="Allow").evaluate("e => { e.disabled = false }")
        await self.press(card, "Allow")
        await self.seen(card.get_by_role("alert"), "a verification can be allowed for an agent or a room, not everywhere")
        self.assertEqual((self.record_of(1)["state"], self.q("SELECT COUNT(*) FROM permission_rules")[0][0]), ("waiting", 0))

    # ---- 6. where an agent works

    async def test_ac22_each_agent_says_where_it_works(self):
        works = lambda name: self.agent_box(name).locator(".workplace")
        self.hub.create_agent(self.room, "desk", "codex", "sim", kind="attached")
        await self.launch("ann", "codex", start=False)
        await self.open_row("ann")
        await expect(works("ann")).to_have_text("Gets a branch of its own when it first starts.")
        await self.press(self.agent_box("ann"), "Start")
        await expect(works("ann")).to_have_text("Works on a branch of its own, room/code/ann.")
        await self.press(self.agent_box("ann"), "Stop")
        await self.seen(self.agent_box("ann"), "Stopped")
        await expect(works("ann")).to_have_text("Works on a branch of its own, room/code/ann.")  # it is still there
        await self.open_row("desk")
        await expect(works("desk")).to_have_text("Works in the folder that you opened it in.")
        self.hub.create_agent(1, "bob", "claude", "sim")
        await self.visit("demo")  # on a plain folder
        await self.open_row("bob")
        await expect(works("bob")).to_have_text("Shares the project folder with you and with the others here.")

    # ---- the API, the look, and the keyboard

    async def test_ac22_a_verify_action_that_names_an_agent_is_refused(self):
        ann = await self.launch("ann", "codex")
        await self.given("true")
        good = {"Cookie": f"{COOKIE}={await self.cookie()}", "Origin": self.hub.base_url, SECRET: await self.secret()}
        ask = lambda action, headers=good, **data: self.attacker.post(self.ui + f"api/{action}", headers=headers, data=data)
        before, shown = self.dump(), {"setup_command": "", "test_command": "true"}
        for agent in (ann, None, 0):
            answer = await ask("verify", room_id=self.room, ref="main", shown=shown, agent_id=agent)
            self.assertEqual((answer.status, await answer.json()), (400, {"error": "verify does not take every argument it was given"}))
        for nothing in ({}, *({"shown": empty} for empty in (None, {}, [], "", False))):  # nor does it take a click for the commands it did not see
            answer = await ask("verify", room_id=self.room, ref="main", **nothing)
            self.assertEqual((answer.status, await answer.json()), (400, {"error": "verify needs the commands that the page showed"}))
        for other in ({**shown, "test_command": "make"}, {**shown, "setup_command": None}, {"test_command": "true"}, {**shown, "more": 1}, ["", "true"], True):
            answer = await ask("verify", room_id=self.room, ref="main", shown=other)
            self.assertEqual((answer.status, (await answer.json())["error"][:25]), (409, "the commands have changed"))
        for action, data in (("verify", {"room_id": self.room, "ref": "main", "shown": shown}), ("set_commands", {"room_id": self.room, "test_command": "x"}), ("cancel_run", {"run_id": 1})):
            for what, headers in (("no secret", {**good, SECRET: ""}), ("another port's page", {**good, "Origin": "http://127.0.0.1:1"})):
                with self.subTest(action, what=what):
                    self.assertIn((await ask(action, headers, **data)).status, (401, 403))
        self.assertEqual(self.dump(), before)
        answer = await ask("verify", room_id=self.room, ref="main", shown=shown)  # the same, without the agent
        self.assertEqual((answer.status, await answer.json()), (200, {"result": {"run": 1, "commit": self.sha}}))
        self.assertIsNone((await self.over(1))["requested_by_agent_id"])

    async def test_ac22_it_fits_and_can_be_read_in_both_looks(self):
        name, long = "m" * 32, "x" * 300
        for who in (name, "documentationintegrationreviewer"):
            await self.launch(who, "codex")
        await self.given(f"echo {long}; exit 1", f"echo {long}")
        await self.over(await self.run_tests("Another commit", "main"))
        agents = [agent for agent, in self.q("SELECT id FROM agents WHERE room_id=? ORDER BY id", self.room)]
        await self.press(await self.asks(agents[0]), "Allow")
        await self.over(2)
        await self.asks(agents[1])
        await self.open_row(name)
        wide = """() => [document.documentElement, ...document.querySelectorAll('aside, main, #log, #dock, .strip, dialog[open]')].filter((e) => e.scrollWidth > e.clientWidth).map((e) => e.id || e.className || e.tagName)"""
        faint = """(root) => { const parse = (c) => { const n = c.match(/[\\d.]+/g).map(Number); return n.length < 4 ? [...n, 1] : n }, out = [], walk = document.createTreeWalker(document.querySelector(root), NodeFilter.SHOW_TEXT);
            const over = ([r, g, b, a], under) => [r, g, b].map((v, i) => v * a + under[i] * (1 - a)), light = (c) => { const [r, g, b] = c.map((v) => (v /= 255) <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4); return .2126 * r + .7152 * g + .0722 * b };
            while (walk.nextNode()) { const el = walk.currentNode.parentElement; if (!walk.currentNode.data.trim() || !el.checkVisibility({ visibilityProperty: true }) || el.closest('.unseen, svg, option, button:disabled')) continue;
                const chain = []; for (let e = el; e; e = e.parentElement) chain.unshift(parse(getComputedStyle(e).backgroundColor));
                const ground = chain.reduce((under, c) => over(c, under), [255, 255, 255]), [hi, lo] = [light(over(parse(getComputedStyle(el).color), ground)), light(ground)].sort((a, b) => b - a);
                out.push([Math.round((hi + .05) / (lo + .05) * 100) / 100, walk.currentNode.data.slice(0, 40)]) } return out }"""
        for look in ("dark", "light"):
            await self.page.emulate_media(color_scheme=look, reduced_motion="reduce")
            for width, height in (*SIZES, (700, 700)):
                with self.subTest(look, width=width):
                    await self.page.set_viewport_size({"width": width, "height": height})
                    await self.page.locator("#messages summary").evaluate_all("all => all.forEach((s) => s.parentElement.open = true)")
                    self.assertEqual(await self.page.evaluate(wide), [])
                    for dialog, places in ((None, ("#messages", ".risk", ".agent.open")), (await self.open_tests(), ("#tests",))):
                        if dialog:
                            await self.page.locator("#tests details").evaluate_all("all => all.forEach((e) => e.open = true)")
                            await dialog.get_by_role("radio", name="Another commit").check()
                            self.assertEqual(await self.page.evaluate(wide), [])
                        for place in places:
                            seen = await self.page.evaluate(faint, place)
                            self.assertEqual((await self.dim())[1], [], place)  # on what is really behind it
                            self.assertEqual([one for one in seen if one[0] < 4.5], [], place)
                            self.assertGreater(len(seen), 0, place)
                    await self.press(dialog, "Done")

    async def test_ac22_every_control_has_a_name(self):
        self.assertEqual(await self.page.locator("#tests, #new-room").locator("button, input, summary").evaluate_all(
            "all => all.filter((e) => !(e.labels?.length || e.textContent.trim() || e.ariaLabel)).map((e) => e.outerHTML)"), [])

    async def test_ac22_by_keyboard_alone(self):
        await self.launch("ann", "codex")

        async def to(locator, key):
            for _ in range(60):
                if await locator.evaluate("e => e === document.activeElement"):
                    return await self.page.keyboard.press(key)
                await self.page.keyboard.press("Tab")
            self.fail("not reached with Tab")

        await expect(self.page.locator("#branches label")).to_have_count(1)  # what is chosen does not change while the dialog is open
        await to(self.page.locator("#open-tests"), "Enter")
        await to(self.page.get_by_role("form", name="Commands", exact=True).get_by_label("Test command"), "End")
        await self.page.keyboard.type(NAP)
        await self.page.keyboard.press("Enter")
        await expect(self.page.get_by_role("button", name="Run the tests")).to_be_visible()
        await expect(self.page.locator("#commands summary")).to_be_focused()  # the form is folded away, and the keyboard is still there
        await to(self.page.get_by_role("radio", name="ann"), "ArrowDown")
        await to(self.page.locator("[name=ref]"), "End")
        await self.page.keyboard.type("main")
        await to(self.page.get_by_role("button", name="Run the tests"), "Enter")
        await expect(self.row(1).get_by_role("button", name="Cancel")).to_be_visible()
        await to(self.row(1).get_by_role("button", name="Cancel"), "Space")
        await self.seen(self.row(1), "Tests cancelled by you")
        await expect(self.row(1).locator("summary")).to_be_focused()  # the button is gone, and the keyboard is still at this run


if __name__ == "__main__":
    unittest.main()
