"""A task that an agent is kept going on (ARCHITECTURE.md §10.1), against simulated CLIs and repositories made here.

    uv run --locked --group ui python -m unittest -v tests.persist

Each case plays an agent turn by turn: a step is a command to commit the result of, None for a turn without a commit, or a function.
"""
import asyncio
import re
import sqlite3
import time
from pathlib import Path
from unittest import mock

from playwright.async_api import expect

from agent_room import fence, verify
from agent_room import hub as hub_module
from agent_room.hub import HubError

from .m3_ui import UiCase
from .m4_verify import Repository
from .util import ServerCase, until

PASSED, NOTHING_LEFT = "FINISHED, the tests pass on its commit ", "it has nothing more to commit, and "


class Tasks(Repository, ServerCase):
    async def asyncSetUp(self):
        patched = mock.patch.object(fence, "MAC", False)  # about the turns, and not where the tests run. The wall has tests/fence.py
        patched.start()
        self.addCleanup(patched.stop)
        await super().asyncSetUp()

    async def play(self, *steps, tests="test -e done", mode="workspace", provider="claude", budget=1, answer=True):
        """An agent `a` that takes these turns, in a room whose own turn budget is as good as nothing."""
        self.hub.set_commands(self.room, tests)
        self.hub.db.execute("UPDATE rooms SET auto_turn_budget=?, auto_turns_left=? WHERE id=?", (budget, budget, self.room))
        todo = iter(steps)

        async def behave(fake, text):
            step = next(todo, None)
            if callable(step):
                return await step(fake)
            if step:
                self.commit(step, self.worktree(self.a))
            return "ok"

        async def human():
            while True:
                for rid in list(self.hub.pending):
                    self.hub.decide(rid, answer)
                await asyncio.sleep(0.02)
        self.behaviors["a"] = behave
        self.a = await self.agent("a", mode=mode, provider=provider)
        answering = asyncio.create_task(human())
        self.addAsyncCleanup(asyncio.gather, answering, return_exceptions=True)
        self.addCleanup(answering.cancel)

    def said(self):
        return [r[0] for r in self.q("SELECT body FROM messages WHERE kind='system' ORDER BY id")]

    def ending(self):
        return next((s.removeprefix("a no longer goes on by itself: ") for s in self.said() if s.startswith("a no longer")), None)

    async def over(self, starts, timeout=20):
        """Its task ends for this reason, only once, and nothing goes on after it. Returns how many turns it took."""
        await until(self.ending, timeout)
        self.assertTrue(self.ending().startswith(starts), self.said())
        await asyncio.sleep(0.3)
        turns = len(self.fakes["a"].turns)
        await asyncio.sleep(0.5)
        self.assertEqual((len(self.fakes["a"].turns), sum(s.startswith("a no longer") for s in self.said())), (turns, 1))
        self.assertFalse([launch for launch in self.hub.launches.values() if launch.job])
        self.assertFalse([t for t in self.hub._bg if "_keep_on" in repr(t)], "a time limit still runs")
        return turns

    # ---- how it goes on, and how it ends

    async def test_it_goes_on_until_the_tests_pass(self):
        await self.play("echo 1 > x", "echo 2 > x", "echo 3 > x", "touch done", None)
        await self.hub.persist(self.a, "make it")
        self.assertEqual(await self.over(PASSED), 5)  # with a room's budget of one turn: the clock is its limit
        self.assertEqual([r["state"] for r in self.runs()], ["failed"] * 3 + ["passed"])
        self.assertIn(self.runs()[-1]["commit_sha"][:12], self.ending())
        self.assertEqual(self.q("SELECT paused FROM rooms WHERE id=?", self.room)[0][0], 0)

    async def test_one_that_stops_early_is_asked_once_more(self):
        await self.play("echo 1 > x", None, "touch done", None)
        await self.hub.persist(self.a, "make it")
        await self.over(PASSED)
        self.assertEqual(sum(s.startswith("To a: ") for s in self.said()), 1)

    async def test_one_that_commits_nothing_ends_it(self):
        await self.play()
        await self.hub.persist(self.a, "make it")
        self.assertEqual(await self.over(NOTHING_LEFT + "it committed nothing at all"), 2)

    async def test_one_that_gives_up_ends_it(self):
        await self.play("echo 1 > x")
        await self.hub.persist(self.a, "make it")
        self.assertEqual(await self.over(NOTHING_LEFT + "the tests do not pass"), 3)

    async def test_without_a_test_command_it_goes_by_the_agents_word_and_says_so(self):
        await self.play("echo 1 > x", "echo 2 > x", None, tests="")
        await self.hub.persist(self.a, "make it")
        await self.over(NOTHING_LEFT + "nothing was tested")
        self.assertEqual((len(self.fakes["a"].turns), self.runs()), (3, []))

    async def test_a_test_that_hangs_is_one_that_fails(self):
        await self.play("echo 1 > x", "touch done", None, tests="test -e done || sleep 30")
        with mock.patch.object(hub_module, "VERIFY_TIMEOUT", 1):
            await self.hub.persist(self.a, "make it")
            await self.over(PASSED)
        self.assertEqual([r["state"] for r in self.runs()], ["timed out", "passed"])

    async def test_a_no_to_the_tests_ends_it(self):
        await self.play("echo 1 > x", "echo 2 > x", "echo 3 > x", answer=False)
        await self.hub.persist(self.a, "make it")
        await self.over("verification 1: denied")
        self.assertEqual(len(self.runs()), 1)

    async def test_the_clock_ends_it_in_the_middle_of_a_turn(self):
        async def forever(fake):
            await asyncio.sleep(60)
        await self.play(forever)
        slept, real = [0], time.time
        with (mock.patch.object(hub_module.time, "time", lambda: real() + slept[0]),  # as after a night with the lid closed
              mock.patch.object(hub_module, "ROUND", 0.05)):
            await self.hub.persist(self.a, "make it", 120)
            await until(lambda: self.state(self.a) == "running")
            slept[0] = 119 * 60
            await asyncio.sleep(0.3)
            self.assertIsNone(self.ending())
            slept[0] = 121 * 60
            await until(lambda: self.state(self.a) == "stopped")
        await self.over("the time is up")

    async def ended_by(self, end, provider):
        async def commits_and_works_on(fake):
            self.commit("echo 1 > x", self.worktree(self.a))
            committed.set()
            await asyncio.sleep(60)
        committed = asyncio.Event()
        await self.play(commits_and_works_on, "echo 2 > x", "touch done", provider=provider)
        await self.hub.persist(self.a, "make it")
        await asyncio.wait_for(committed.wait(), 10)
        await getattr(self.hub, end)(self.a)
        await until(self.ending)
        await asyncio.sleep(1)
        self.assertEqual((self.runs(), sum(s.startswith("a no longer") for s in self.said())), ([], 1))

    async def test_stop_ends_it(self):
        await self.ended_by("stop_agent", "claude")

    async def test_an_interrupt_ends_it_although_the_program_goes_on(self):
        await self.ended_by("interrupt_agent", "codex")

    # ---- what comes between

    async def test_it_waits_for_tests_that_the_agent_asked_for_itself(self):
        async def asks(fake):
            self.commit("echo 1 > x", self.worktree(self.a))
            await fake.call("request_verification")
            return "committed, and asked for the tests"
        await self.play(asks, "touch done", None, tests="sleep 0.5; test -e done")
        await self.hub.persist(self.a, "make it")
        await self.over(PASSED)
        self.assertEqual([r["state"] for r in self.runs()], ["failed", "passed"])

    async def test_a_question_while_the_tests_run_does_not_end_it(self):
        await self.play("echo 1 > x", None, "touch done", None, tests="sleep 1; test -e done")
        await self.hub.persist(self.a, "make it")
        await until(lambda: self.runs() and self.runs()[0]["state"] == "running")
        await self.hub.post(self.room, None, ["a"], "how is it going?")
        await self.over(PASSED)

    async def test_it_goes_on_in_a_room_that_is_paused(self):
        """The others have used up the room's turns, and what one of them wrote to it waits for the human."""
        async def paused(fake):
            await self.hub.post(self.room, other, ["a"], "hello")
            return "ok"
        await self.play(paused, "echo 1 > x", "touch done", None)
        other = await self.agent("b", provider="codex")
        await self.hub.persist(self.a, "make it")
        self.hub.db.execute("UPDATE rooms SET auto_turns_left=0, paused=1 WHERE id=?", (self.room,))
        await self.over(PASSED)
        self.assertEqual([r[0] for r in self.q("SELECT d.state FROM deliveries d JOIN messages m ON m.id=d.message_id WHERE m.sender_agent_id=?", other)], ["queued"])

    async def test_it_waits_for_an_answer_that_another_agent_owes_it(self):
        """It can only wait by ending its turn. And one that is at work, but owes it nothing, holds nothing up."""
        async def asks(fake):
            await fake.call("send_message", to=["b"], text="which one?")
            return "waiting"

        async def thinks(fake, text):
            await go.wait()
            if "which one?" in text:
                await fake.call("send_message", to=["a"], text="the second")
        go = asyncio.Event()
        self.behaviors["b"] = thinks
        with mock.patch.object(hub_module, "ROUND", 0.1):
            await self.play(asks, "touch done", None, budget=10)
            await self.agent("b", provider="codex")
            await self.hub.persist(self.a, "make it")
            await until(lambda: self.fakes["b"].turns)
            await asyncio.sleep(1)
            self.assertEqual((self.ending(), len(self.fakes["a"].turns)), (None, 1))
            go.set()
            await self.over(PASSED)
            go.clear()
            await self.hub.post(self.room, None, ["b"], "something else")
            await self.hub.persist(self.a, "and now this")
            await until(lambda: sum(s.startswith("a no longer") for s in self.said()) == 2)

    async def with_a_helper(self, helper, does=None, budget=20, tests="true", first="echo skeleton > s"):
        """a gives b a part and can then only wait. What it commits meanwhile passes. It is done once it has b's part."""
        async def lead(fake, text):
            if "make it" in text:
                if first:
                    self.commit(first, self.worktree(self.a))
                await fake.call("send_message", to=["b"], text="your part")
            elif "here it is" in text:
                self.commit("touch part", self.worktree(self.a))
        self.behaviors["b"] = helper
        with mock.patch.object(hub_module, "ROUND", 0.1):
            await self.play(budget=budget, tests=tests)
            self.fakes["a"].behavior = does or lead
            self.b = await self.agent("b", provider="codex", mode="workspace")
            await self.hub.persist(self.a, "make it, with b")
            await self.over(PASSED)
        self.assertTrue((Path(self.worktree(self.a)) / "part").exists(), self.said())

    async def test_it_waits_for_one_that_first_says_on_it(self):
        async def helper(fake, text):
            await fake.call("send_message", to=["a"], text="on it")
            await asyncio.sleep(2)
            await fake.call("send_message", to=["a"], text="here it is")
        await self.with_a_helper(helper)

    async def test_it_waits_while_the_others_commit_is_tested(self):
        async def helper(fake, text):
            if "your part" in text:
                self.commit("echo b > b.txt", self.worktree(self.b))
                await fake.call("request_verification")
            elif "erification" in text:
                await fake.call("send_message", to=["a"], text="here it is")
        await self.with_a_helper(helper, tests="test ! -e b.txt || sleep 2", first=None)

    async def test_one_that_can_take_no_turn_holds_nothing_up(self):
        async def asks(fake, text):
            if "if anything is left" in text:
                self.commit("touch part", self.worktree(self.a))
            elif "erification" not in text:
                await fake.call("send_message", to=["b"], text="which one?")

        async def helper(fake, text):
            await fake.call("send_message", to=["a"], text="the second")
        await self.with_a_helper(helper, asks, budget=4)
        self.assertEqual(self.q("SELECT paused FROM rooms WHERE id=?", self.room)[0][0], 1)

    async def test_tests_from_before_a_stop_are_waited_for(self):
        await self.play("echo 1 > x", "touch done", None, tests="sleep 2; test -e done")
        with mock.patch.object(hub_module, "ROUND", 0.1):
            await self.hub.persist(self.a, "make it")
            await until(lambda: self.runs() and self.runs()[0]["state"] == "running")
            await self.hub.stop_agent(self.a)
            await self.hub.start_agent(self.a)
            self.hub.db.execute("DELETE FROM messages WHERE body LIKE 'a no longer%'")
            await self.hub.persist(self.a, "go on")
            await self.over(PASSED)

    async def test_a_result_that_could_not_be_stored_ends_it_once(self):
        finish, full = self.hub._finish, [True]

        def once(*args, **more):
            if full:
                full.pop()
                with self.hub._tx():
                    raise sqlite3.OperationalError("database or disk is full")
            return finish(*args, **more)
        with mock.patch.object(hub_module, "ROUND", 0.1), mock.patch.object(self.hub, "_finish", once):
            await self.play("touch done", None)
            await self.hub.persist(self.a, "make it")
            await self.over("verification 1: interrupted")

    async def test_only_what_the_rooms_own_commands_say_counts(self):
        await self.play("echo 1 > x", None, None, tests="fasle")
        await self.hub.persist(self.a, "make it")
        await until(lambda: self.runs() and self.runs()[0]["state"] == "failed")
        self.hub.set_commands(self.room, "true")
        await self.over(PASSED)  # the same commit

    async def test_a_turn_that_is_refused_does_not_hang_it(self):
        await self.play()
        with mock.patch.object(hub_module, "ROUND", 0.1), mock.patch.object(self.fakes["a"], "send", side_effect=RuntimeError("no")):
            await self.hub.persist(self.a, "make it")
            await until(self.ending)
        self.assertIn("it did not take what it was told", self.ending())
        self.assertEqual(self.state(self.a), "idle")

    async def test_git_may_fail_for_a_moment_but_not_for_good(self):
        head, fails = verify.head, []

        async def git(*args):
            if fails and fails.pop():
                raise TimeoutError
            return await head(*args)
        with mock.patch.object(hub_module, "ROUND", 0.1), mock.patch.object(verify, "head", git):
            await self.play("echo 1 > x", "touch done", None)
            await self.hub.persist(self.a, "make it")
            fails += [True, True]
            await self.over(PASSED)
            await self.hub.persist(self.a, "once more")
            fails += [True] * 5
            await until(lambda: "Agent Room could not go on (TimeoutError)" in self.said()[-1])

    async def test_its_end_needs_no_database(self):
        async def forever(fake):
            await asyncio.sleep(60)
        await self.play(forever)
        await self.hub.persist(self.a, "make it")
        await until(lambda: self.state(self.a) == "running")
        launch = self.hub.launches[self.a]
        with mock.patch.object(self.hub, "agent", side_effect=OSError("the disk")), self.assertLogs("agent_room", "ERROR"):
            self.hub._withdraw(launch, "agent stopped")
        self.assertIsNone(launch.job)

    # ---- how it begins

    async def test_what_cannot_begin_leaves_nothing_behind(self):
        await self.play(None, None)
        for text, minutes in (("x" * 20_000, 120), ("", 120), ("make it", 0), ("make it", 721), ("make it", True), ("make it", "120")):
            with self.subTest(text[:9], minutes=minutes), self.assertRaises(HubError):
                await self.hub.persist(self.a, text, minutes)
        got = await asyncio.gather(*[self.hub.persist(self.a, "make it") for _ in range(2)], return_exceptions=True)
        self.assertEqual(sorted(type(g).__name__ for g in got), ["HubError", "int"])  # pressed twice
        await self.over(NOTHING_LEFT)

    async def test_who_cannot_be_given_one(self):
        await self.play()
        code, reader, asleep = self.room, await self.agent("r", mode="read-only"), await self.agent("s", start=False)
        self.room = self.plain
        nowhere = await self.agent("n")
        self.room = code
        for agent, why in ((reader, "can only read"), (asleep, "start it first"), (nowhere, "needs a git project"), (99, "no agent")):
            with self.subTest(why), self.assertRaisesRegex(HubError, why):
                await self.hub.persist(agent, "make it")


class Page(UiCase):
    async def test_the_choice_beside_send_and_what_begins_with_a_slash(self):
        a, _ = await self.launch("a", "codex"), await self.launch("b", "codex")
        box, choice, sent = self.page.get_by_label("Message", exact=True), self.page.get_by_label("How long it goes on"), []

        async def persist(agent_id, text, minutes=None):
            sent.append((agent_id, text, minutes))

        async def post(room_id, sender_id, to, text, later=False):
            sent.append((to, text))

        async def goes_on(value):
            await self.press(self.page, "Model and effort")
            await self.page.get_by_role("button", name=re.compile("^Effort")).click()
            await choice.select_option(value)
            await self.page.keyboard.press("Escape")

        await expect(self.page.get_by_role("group", name="To").get_by_role("checkbox")).to_have_count(2)  # the page may still be on its way to b
        with mock.patch.object(self.hub, "persist", persist), mock.patch.object(self.hub, "post", post):
            await goes_on("Until it's done, 8 hours at most")
            await box.fill("make it")
            await box.press("Enter")
            await self.seen(self.page.locator("#composer .error"), "Only one agent at a time")
            await expect(box).to_have_value("make it")
            self.assertEqual(sent, [])
            await self.page.get_by_role("group", name="To").get_by_role("checkbox").nth(1).uncheck()
            for text, wanted in (("make it", (a, "make it", 480)),  # and with that the choice is back at one answer
                                 ("make it", (["a"], "make it")),
                                 ("/persistent make it\nand test it", (a, "make it\nand test it", 120)),
                                 ("/Persistent: make it", (a, "make it", 120)),
                                 ("/a:review it", (["a"], "Use your skill a:review ($a:review) for this.\n\nit")),
                                 (" /login shows nothing", (["a"], " /login shows nothing")),
                                 ("/review", (["a"], "Use your skill review ($review) for this.")),
                                 ("/review the last commit", (["a"], "Use your skill review ($review) for this.\n\nthe last commit")),
                                 ("/usr/bin is a folder", (["a"], "/usr/bin is a folder"))):
                with self.subTest(text):
                    await box.fill(text)
                    await box.press("Enter")
                    await expect(box).to_have_value("")
                    self.assertEqual(sent.pop(), wanted)
            await self.fill(await self.open("New room"), Name="other", Project_directory=self.dir)
            await self.press(self.page.locator("#new-room"), "Create room")
            await expect(self.page.locator("#new-room")).to_be_hidden()
            await expect(choice).to_have_value("")
            demo = self.page.get_by_role("navigation", name="Rooms").get_by_role("button", name="demo")
            await demo.click()
            await expect(demo).to_have_attribute("aria-current", "true")
            await box.fill("a draft")
            await goes_on("480")
            await self.page.get_by_role("navigation", name="Rooms").get_by_role("button", name="other").click()
            await expect(choice).to_have_value("")
            await demo.click()  # it belongs to the draft
            await expect(box).to_have_value("a draft")
            await expect(choice).to_have_value("480")
            await goes_on("")
        await box.fill("/")
        await self.seen(self.page.locator("#keys"), "/persistent")
        await box.fill("/persistent")
        await box.press("Enter")
        await self.seen(self.page.locator("#composer .error"), "say what the agent is to do")

    async def test_the_page_says_that_it_goes_on_and_that_it_has_ended(self):
        a = await self.launch("a", "codex")
        line, launch = self.agent_box("a"), self.hub.launches[a]
        b = await self.launch("b", "codex")
        self.hub.launches[b].job = {"until": time.time() + 3600, "clock": mock.Mock()}
        launch.job = {"until": time.time() + 3600}
        self.hub._system(self.room, "so that the page looks again")
        await self.seen(self.agent_box("b"), "Between two turns")
        await self.seen(line, "Ready")  # it has not begun
        launch.job["clock"] = mock.Mock()
        run = self.hub._write("INSERT INTO test_runs(room_id, requested_by_agent_id, commit_sha, setup_command, command, state) VALUES (?,?,'c','','true','running')", (self.room, a))
        await self.seen(line, "Its work is being tested")
        self.hub._write("UPDATE test_runs SET state='cancelled' WHERE id=?", (run.lastrowid,))
        self.hub._set_state(a, "running")
        await self.seen(line, "Until it's done, or ")
        await self.page.evaluate("document.hasFocus = () => false")  # the human is elsewhere
        self.hub._set_state(a, "idle")
        self.hub._job_over(launch, "FINISHED")
        await expect(self.page).to_have_title("✓ Agent Room")
        await self.seen(line, "Ready")
        self.hub._job_over(self.hub.launches[b], "FINISHED")
        await expect(self.page).to_have_title("✓2 Agent Room")
        await self.page.evaluate("dispatchEvent(new Event('focus'))")
        await expect(self.page).to_have_title("Agent Room")
