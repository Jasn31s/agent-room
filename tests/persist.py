"""A task that an agent is kept going on (ARCHITECTURE.md §10.1), against simulated CLIs and repositories made here.

    uv run --locked --group ui python -m unittest -v tests.persist

Each case plays an agent turn by turn: a step is a command to commit the result of, None for a turn without a commit, or a function.
"""
import asyncio
import time
from unittest import mock

from playwright.async_api import expect

from agent_room import hub as hub_module
from agent_room.hub import HubError

from .m3_ui import UiCase
from .m4_verify import Repository
from .util import ServerCase, until

PASSED, NOTHING_LEFT = "FINISHED, the tests pass on its commit ", "it has nothing more to commit, and "


class Tasks(Repository, ServerCase):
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
        self.assertFalse([t for t in self.hub._bg if "_time" in repr(t)], "a time limit still runs")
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
        slept, real, sleep = [0], time.time, asyncio.sleep
        with (mock.patch.object(hub_module.time, "time", lambda: real() + slept[0]),  # as after a night with the lid closed
              mock.patch.object(hub_module.asyncio, "sleep", lambda s: sleep(0.05 if s == 30 else s))):
            await self.hub.persist(self.a, "make it", 120)
            await until(lambda: self.state(self.a) == "running")
            slept[0] = 119 * 60
            await sleep(0.3)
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

        with mock.patch.object(self.hub, "persist", persist), mock.patch.object(self.hub, "post", post):
            await choice.select_option("Until it's done, 8 hours at most")
            await box.fill("make it")
            await box.press("Enter")
            await self.seen(self.page.locator("#composer .error"), "Only one agent at a time")
            await expect(box).to_have_value("make it")
            self.assertEqual(sent, [])
            await self.page.get_by_role("group", name="To").get_by_role("checkbox").nth(1).uncheck()
            for text, wanted in (("make it", (a, "make it", 480)),  # and with that the choice is back at one answer
                                 ("make it", (["a"], "make it")),
                                 ("/persistent make it\nand test it", (a, "make it\nand test it", 120)),
                                 ("/review", (["a"], "Use your skill review ($review) for this.")),
                                 ("/review the last commit", (["a"], "Use your skill review ($review) for this.\n\nthe last commit")),
                                 ("/usr/bin is a folder", (["a"], "/usr/bin is a folder"))):
                with self.subTest(text):
                    await box.fill(text)
                    await box.press("Enter")
                    await expect(box).to_have_value("")
                    self.assertEqual(sent.pop(), wanted)
        await box.fill("/")
        await self.seen(self.page.locator("#keys"), "/persistent")
        await box.fill("/persistent")
        await box.press("Enter")
        await self.seen(self.page.locator("#composer .error"), "say what the agent is to do")

    async def test_the_page_says_that_it_goes_on_and_that_it_has_ended(self):
        a = await self.launch("a", "codex")
        line, launch = self.agent_box("a"), self.hub.launches[a]
        launch.job = {"tries": 0, "until": time.time() + 3600}
        self.hub._system(self.room, "so that the page looks again")
        await self.seen(line, "Its work is being tested")
        self.hub._set_state(a, "running")
        await self.seen(line, "Until it's done, or ")
        await self.page.evaluate("document.hasFocus = () => false")  # the human is elsewhere
        self.hub._set_state(a, "idle")
        self.hub._job_over(launch, "FINISHED")
        await expect(self.page).to_have_title("✓ Agent Room")
        await self.seen(line, "Ready")
        await self.page.evaluate("dispatchEvent(new Event('focus'))")
        await expect(self.page).to_have_title("Agent Room")
