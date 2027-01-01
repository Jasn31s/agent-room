"""The model and the effort of an agent at work, ponytail, and what its turns took (ARCHITECTURE.md §3, §7 and §8), and the message box of the page with them.

    uv run --locked --group ui python -m unittest -v tests.message_box
"""
import asyncio
import json
import re
from unittest import mock

from playwright.async_api import expect

from agent_room import ponytail
from agent_room.hub import INTERRUPTED, Hub, HubError

from .m2_util import M2Case, scenario, substitutions, write_scenario
from .m3_ui import UiCase
from .util import ServerCase, until


class Brain(ServerCase):
    async def test_an_agent_changes_its_model_while_it_works_and_the_choice_is_kept(self):
        a, = self.hub.create_agents(self.room, "a", "claude", "main", model="opus", effort="high", lead=True)
        await self.hub.set_brain(a, "claude-fable-5-2")  # not started: the next start takes it
        self.assertEqual(self.hub.choices[a], {"model": "claude-fable-5-2", "effort": "high", "lead": True})  # what is not named stays
        await self.hub.start_agent(a)
        await self.hub.set_brain(a, "claude-opus-5-6", "max")
        self.assertEqual((self.fakes["a"].brain, self.state(a)), (("claude-opus-5-6", "max"), "idle"))
        with mock.patch.object(self.fakes["a"], "think", mock.AsyncMock(return_value="it has no such model")), self.assertRaisesRegex(HubError, "a stays as it is: it has no such model"):
            await self.hub.set_brain(a, "claude-none")
        with mock.patch.object(self.fakes["a"], "think", mock.AsyncMock(side_effect=TimeoutError)), self.assertRaisesRegex(HubError, "did not answer"):
            await self.hub.set_brain(a, None)
        kept = {"model": "claude-opus-5-6", "effort": "max", "lead": True}
        self.assertEqual(self.hub.choices[a], kept)
        await self.hub.close()
        self.hub = Hub(self.dir, self.factory)
        self.assertEqual(self.hub.choices[a], kept)
        await self.hub.set_brain(a, None, None)
        self.assertEqual(self.hub.choices[a], {"lead": True})

    async def test_a_change_that_comes_while_another_one_is_taken_keeps_it(self):
        a = await self.agent("a")
        asked, go = [], asyncio.Event()

        async def think(*brain):
            asked.append(brain)
            await go.wait()
            return "the account does not have it" if self.hub.launches[a].halted else None

        self.fakes["a"].think = think
        model = asyncio.create_task(self.hub.set_brain(a, model="claude-sonnet-5-6"))
        await until(lambda: asked)
        effort = asyncio.create_task(self.hub.set_brain(a, effort="max"))
        await asyncio.sleep(0)
        go.set()
        await asyncio.gather(model, effort)
        self.assertEqual(asked, [("claude-sonnet-5-6", None), ("claude-sonnet-5-6", "max")])
        self.assertEqual(self.hub.choices[a], {"model": "claude-sonnet-5-6", "effort": "max"})
        go.clear()
        last = asyncio.create_task(self.hub.set_brain(a, model="opus"))
        await until(lambda: len(asked) == 3)
        await self.hub.stop_agent(a)  # it ends in the middle: that says nothing about the account
        go.set()
        await last
        self.assertEqual(self.hub.choices[a], {"model": "opus", "effort": "max"})

    async def test_what_cannot_be_chosen_changes_nothing(self):
        self.hub.add_profile("antigravity", "main")
        self.hub.lock_provider("antigravity", "main")
        a, g = await self.agent("a", start=False), await self.agent("g", "antigravity", start=False)
        desk, _ = self.hub.create_agent(self.room, "desk", "codex", "main", kind="attached")
        for agent_id, *brain in ((a, "--bare"), (a, 7), (a, None, "auto"), (a, None, "ultra"), (g, "x"), (desk, "gpt-6.2-sol"), (99, "x")):
            with self.subTest(brain), self.assertRaises(HubError):
                await self.hub.set_brain(agent_id, *brain)
        self.assertEqual(self.hub.choices, {})

    async def test_ponytail_is_there_from_the_start_and_a_new_level_comes_with_the_next_message(self):
        a = await self.agent("a")
        self.assertEqual(self.hub.level(self.room), "full")
        for level in ("lite", "off"):
            self.hub.set_ponytail(self.room, level)
            for text, told in (("one", True), ("two", False)):  # once
                await self.send(None, ["a"], text)
                await until(lambda: text in (self.fakes["a"].turns or [""])[-1] and self.state(a) == "idle")
                self.assertEqual(self.fakes["a"].turns[-1].startswith(ponytail.rules(level, "CHANGED") + "\n\n<room-message "), told)
        self.assertNotIn("PONYTAIL", "".join(body for body, in self.q("SELECT body FROM messages")))  # it is no message of the room
        for bad in ("max", "", None, ["full"]):
            with self.subTest(bad), self.assertRaises((HubError, TypeError)):
                self.hub.set_ponytail(self.room, bad)
        await self.hub.stop_agent(a)
        self.hub.set_ponytail(self.room, "ultra")
        await self.hub.start_agent(a)  # its program goes on with what the conversation began with
        await self.send(None, ["a"], "three")
        await until(lambda: self.fakes["a"].turns)
        self.assertTrue(self.fakes["a"].turns[0].startswith(ponytail.rules("ultra", "CHANGED")))
        self.hub.set_ponytail(self.room, "off")
        other = self.hub.create_room("other", self.dir)
        self.assertEqual((self.hub.level(self.room), self.hub.level(other)), ("off", "full"))
        await self.hub.close()
        self.hub = Hub(self.dir, self.factory)
        self.assertEqual(self.hub.level(self.room), "off")
        (self.hub.home / "ponytail").write_text('{"1": "--evil", "2": "lite"}')
        self.hub.levels = self.hub._kept("ponytail", ponytail.LEVELS.__contains__)
        self.assertEqual(self.hub.levels, {2: "lite"})

    async def test_a_review_is_spelled_out_for_the_agent_and_only_from_the_human(self):
        a, b = await self.agent("a"), await self.agent("b")
        for typed in ("/ponytail-review: now", "/Ponytail-Review now"):  # the message box takes them too
            self.assertEqual(ponytail.spelled_out(typed), ponytail.spelled_out("/ponytail-review now"))
        await self.send(None, ["a"], "/ponytail-review the last commit")
        await until(lambda: self.fakes["a"].turns)
        self.assertIn("the last commit", self.fakes["a"].turns[0])
        self.assertNotIn("/ponytail-review", self.fakes["a"].turns[0])
        self.assertEqual(self.q("SELECT body FROM messages WHERE sender_kind='human'")[0][0], "/ponytail-review the last commit")
        await until(lambda: self.state(a) == "idle")
        await self.send(a, ["b"], "/ponytail-audit")
        await until(lambda: self.fakes["b"].turns and self.state(b) == "idle")
        self.assertIn("/ponytail-audit", self.fakes["b"].turns[0])

    async def test_what_turns_took_is_counted_once(self):
        a = await self.agent("a")
        emit = self.fakes["a"].emit

        async def turn(session, **usage):
            await emit({"type": "session", "session_id": session})
            await emit({"type": "state", "state": "running"})
            if usage:
                await emit({"type": "usage", **usage})
            await emit({"type": "state", "state": "idle"})

        await turn("s1", total_tokens=10, total_cost_usd=0.5)
        await turn("s1", total_tokens=25, total_cost_usd=0.75)  # of the whole conversation
        await turn("s1")
        await turn("s2", total_tokens=5, total_cost_usd=0.25)   # a new one counts from nothing
        await turn("s2", total_tokens=3, total_cost_usd=0.125)  # its program was killed, and goes on from what it had kept
        await turn("s2", total_tokens=4, total_cost_usd=0.25)
        wanted = {"turns": 6, "total_tokens": 31, "total_cost_usd": 1.125}
        self.assertEqual({k: self.hub.spent[a][k] for k in wanted}, wanted)
        for damaged in ('{"type": "usage"', '{"type": "usage"}', '{"type": "usage", "usage": {"total_tokens": "x"}}', "[]"):
            self.hub.db.execute("INSERT INTO events(agent_id, type, payload_json) VALUES(?, 'usage', ?)", (a, damaged))
        await self.hub.close()
        self.hub = Hub(self.dir, self.factory)  # it opens all the same
        self.assertEqual({k: self.hub.spent[a][k] for k in wanted}, wanted)

    async def test_why_one_did_not_start_is_in_its_row_and_an_interrupt_ends_a_task_between_two_turns(self):
        a = await self.agent("a", start=False)
        self.hub.add_profile("claude", "second")
        self.hub.lock_provider("claude", "second")
        self.hub.start_agents([a])
        await until(lambda: self.hub.agent(a)["state_reason"])
        self.assertIn("no longer the authorized account", self.hub.agent(a)["state_reason"])
        self.assertEqual(self.state(a), "stopped")
        with self.assertRaises(HubError):
            self.hub.start_agents([99])
        self.hub.lock_provider("claude", "main")
        await self.hub.start_agent(a)
        launch = self.hub.launches[a]
        launch.job = {"until": 0, "clock": mock.Mock()}
        await self.hub.interrupt_agent(a)
        self.assertIsNone(launch.job)
        self.assertEqual(self.state(a), "idle")
        self.assertTrue(self.q("SELECT 1 FROM messages WHERE sender_kind='hub' AND body LIKE ?", f"%{INTERRUPTED}%"))


class Programs(M2Case):
    async def test_both_programs_take_the_change_between_two_turns(self):
        a, b = await self.launch("a", "claude"), await self.launch("b", "codex")
        await self.hub.set_brain(a, "claude-fable-5-2", "max")
        self.made["a"].model = "claude-fable-5-2"  # as its next turn would say
        await self.hub.set_brain(a, effort=None)
        self.assertEqual(self.made["a"].model, "claude-fable-5-2")
        await self.hub.set_brain(a, None)
        self.assertIsNone(self.made["a"].model)  # until it says which one its own is
        self.assertEqual(self.report(a)["brain"], ["claude-fable-5-2", {"effortLevel": "max"}, "claude-fable-5-2", {"effortLevel": None}, "default", {"effortLevel": None}])
        with self.assertRaisesRegex(HubError, "a stays as it is: Claude Code did not take that model"):
            await self.hub.set_brain(a, "claude-none")
        for brain, asked in ((("gpt-6.2-sol", "xhigh"), ("gpt-6.2-sol", "xhigh")), (("gpt-6.2-sol", None), ("gpt-6.2-sol", "low")), ((None, None), ("gpt-5-codex",)), ((None, "high"), ("gpt-5-codex", "high"))):  # the one it began with has to be named: Codex keeps what it had
            await self.hub.set_brain(b, *brain)
            self.assertEqual(self.made["b"].brain, dict(zip(("model", "effort"), asked)))
        for brain, why in ((("gpt-none",), "no model gpt-none"), (("gpt-5.5", "max"), "GPT-5.5 does not have that thinking level")):
            with self.subTest(brain), self.assertRaisesRegex(HubError, why):
                await self.hub.set_brain(b, *brain)
        self.assertEqual(self.hub.choices, {b: {"effort": "high"}})

    async def test_the_turn_asks_for_what_was_chosen(self):
        b = await self.launch("b", "codex", {"recv": {"jsonrpc": "2.0", "id": "*", "method": "turn/start", "params": {
            "threadId": "thr_demo", "input": "*", "summary": "auto", "model": "gpt-6.2-sol", "effort": "high"}}}, {"send": {"id": "$id", "result": {"turn": {"id": "turn_1", "status": "inProgress", "items": []}}}})
        await self.hub.set_brain(b, "gpt-6.2-sol", "high")
        await self.hub.post(self.room, None, ["b"], "Go.")
        await until(lambda: (self.report(b) or {}).get("done") == self.steps(b) or self.failures(b))
        self.assertEqual(self.failures(b), [])


class Box(UiCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.box = self.page.get_by_label("Message", exact=True)
        self.error = self.page.locator("#composer .error")
        self.pill = self.page.get_by_role("button", name="Model and effort")
        self.models = self.page.get_by_role("dialog", name="Model and effort")

    async def pick(self, *names):
        boxes = self.page.get_by_role("group", name="To").get_by_role("checkbox")
        for box in await boxes.all():
            await box.set_checked(await box.evaluate("e => e.parentElement.textContent") in names)

    async def test_the_model_and_the_effort_are_switched_from_the_message_box(self):
        a, b = await self.launch("a", "claude"), await self.launch("b", "codex")
        await expect(self.page.get_by_role("group", name="To").get_by_role("checkbox")).to_have_count(2)
        await self.pick("a")
        await self.pill.click()
        first = self.models.get_by_role("group", name="Model", exact=True)
        await expect(first.get_by_role("button")).to_have_count(4)
        await first.get_by_role("button", name="Fable 5.2").click()
        await expect(self.pill).to_contain_text("Fable 5.2")
        await until(lambda: self.hub.choices == {a: {"model": "claude-fable-5-2"}})
        await expect(self.models).to_be_hidden()
        await expect(self.box).to_be_focused()
        await self.pill.click()
        await expect(first.get_by_role("button", name="Fable 5.2")).to_be_focused()
        await expect(first.get_by_role("button", name="Fable 5.2")).to_have_attribute("aria-pressed", "true")
        await self.page.keyboard.press("3")
        await expect(self.pill).to_contain_text("Sonnet 5.6")
        await self.pill.click()
        await self.press(self.models, "Effort Auto")
        slider = self.models.get_by_role("slider")
        await slider.fill("3")
        await expect(self.pill).to_contain_text("Extra")
        await until(lambda: self.hub.choices[a] == {"model": "claude-sonnet-5-6", "effort": "xhigh"})
        self.assertEqual(self.report(a)["brain"][-1], {"effortLevel": "xhigh"})
        await self.models.get_by_role("button", name="Auto: the model decides").click()
        await expect(self.pill).to_contain_text("Auto")
        await self.page.keyboard.press("Escape")
        await expect(self.models).to_be_hidden()
        await expect(self.box).to_be_focused()

        await self.pick("a", "b")  # one menu for both, and each keeps its own program's models
        await self.box.fill("/model")
        await self.box.press("Enter")
        await expect(first.get_by_role("button")).to_have_count(8)
        await expect(self.box).to_have_value("")
        await first.get_by_role("button", name="GPT-6.2 Sol").click()
        await until(lambda: self.hub.choices.get(b) == {"model": "gpt-6.2-sol"})
        await expect(self.pill).to_contain_text("Sonnet 5.6, GPT-6.2 Sol")
        with mock.patch.object(self.made["a"], "think", mock.AsyncMock(return_value="it has no such model")):
            await self.pill.click()
            await first.get_by_role("button", name="Opus 5.6").click()
            await self.seen(self.error, "a stays as it is: it has no such model")
        await expect(self.pill).to_contain_text("Sonnet 5.6")

    async def test_the_menu_stays_where_it_is_and_the_knob_takes_a_click_where_it_stands(self):
        a = await self.launch("a", "claude")
        await expect(self.pill).to_be_visible()
        await self.pill.click()
        more, effort = self.models.get_by_role("button", name="More models"), self.models.get_by_role("button", name="Effort Auto")
        place = await effort.bounding_box()
        await more.hover()
        await expect(self.models.get_by_role("button", name="Default")).to_be_visible()
        self.assertEqual(await effort.bounding_box(), place)
        await self.page.mouse.move(place["x"] + 20, place["y"] + 10)
        await expect(self.models.get_by_role("slider")).to_be_visible()
        self.assertEqual(await effort.bounding_box(), place)
        await self.page.mouse.click(place["x"] + 20, place["y"] + 10)
        await self.models.get_by_role("slider").click()  # its middle: High, where the knob stands for Auto
        await until(lambda: self.hub.choices)
        self.assertEqual(self.hub.choices, {a: {"effort": "high"}})
        await expect(self.pill).to_contain_text("High")
        await self.page.keyboard.press("Escape")
        await self.pill.press("Enter")
        await expect(self.models.get_by_role("button", name="Opus 5.6")).to_be_focused()
        await self.models.get_by_role("button", name="Effort High").press("Enter")
        await self.page.keyboard.press("ArrowRight")
        await until(lambda: self.hub.choices[a] == {"effort": "xhigh"})
        await self.page.keyboard.press("Escape")
        await self.pick()
        await self.box.fill("/model")
        await self.box.press("Enter")
        await self.seen(self.error, "Pick who this is for.")

    async def test_everyone_a_message_goes_to_is_in_view(self):
        names = [f"helper-number-{n}" for n in range(12)]
        for name in names:
            self.hub.create_agent(self.room, name, "codex", "sim")
        for width, height in ((1440, 900), (1000, 700)):
            await self.page.set_viewport_size({"width": width, "height": height})
            for name in names:
                with self.subTest(name, width=width):
                    await expect(self.page.locator("#to label").filter(has_text=re.compile(f"^{name}$"))).to_be_in_viewport(ratio=1)

    async def test_the_square_ends_a_turn_and_is_send_again_once_something_is_typed(self):
        a = await self.launch("a", "codex")
        send, halt = self.page.locator("#send"), self.page.locator("#halt")
        await expect(send).to_be_visible()
        await self.made["a"].emit({"type": "state", "state": "running"})
        self.hub._system(self.room, "so that the page looks again")
        await expect(halt).to_be_visible()
        await expect(send).to_be_hidden()
        await self.box.fill("And")
        await expect(send).to_be_visible()
        await expect(halt).to_be_hidden()
        await self.box.fill("")
        with mock.patch.object(self.hub, "interrupt_agent", mock.AsyncMock(return_value=None)) as interrupt:
            await halt.click()
            await until(lambda: interrupt.called)
        interrupt.assert_called_once_with(agent_id=a)
        await expect(self.box).to_be_focused()
        await self.box.fill("One more thing.")
        with mock.patch.object(self.hub, "interrupt_agent", mock.AsyncMock(return_value=None)) as interrupt:
            await send.hover()
            await self.page.mouse.down()
            await self.page.mouse.up()
            await expect(halt).to_be_visible()  # in its place
            await self.page.mouse.down(click_count=2)
            await self.page.mouse.up(click_count=2)
            await asyncio.sleep(0.2)
        interrupt.assert_not_called()

    async def test_what_begins_with_a_slash_and_who_it_is_for(self):
        await self.launch("a", "codex")
        tail = self.page.get_by_role("region", name="Ponytail")
        await self.box.fill("/ponytail lite")
        await self.box.press("Enter")
        await self.seen(tail, "lite")
        await expect(self.box).to_have_value("")
        self.assertEqual(self.hub.level(self.room), "lite")
        for text in ("/clear", "/Login", "/compact now"):
            await self.box.fill(text)
            await self.box.press("Enter")
            await self.seen(self.error, "only works in Claude Code's own window")
            await expect(self.box).to_have_value(text)
        await self.box.fill("hello")
        await expect(self.error).to_be_empty()  # it was about what is not there any more
        await self.pick()
        await self.box.press("Enter")
        await self.seen(self.error, "Pick who this is for.")
        await self.pick("a")
        await expect(self.error).to_be_empty()
        self.assertEqual(self.q("SELECT COUNT(*) FROM messages WHERE sender_kind='human'")[0][0], 0)

    async def test_the_bar_of_ponytail(self):
        a = await self.launch("a", "codex", start=False)
        tail = self.page.get_by_role("region", name="Ponytail")
        await self.press(tail, "Details")
        await self.seen(tail, "0 turns")
        for level in ponytail.LEVELS:
            await self.press(tail, level)
            await expect(tail.get_by_role("button", name=level, exact=True)).to_have_attribute("aria-pressed", "true")
            self.assertEqual(self.hub.level(self.room), level)
        for event in ({"type": "session", "session_id": "s"}, {"type": "usage", "usage": {"duration_ms": 65_000}}, {"type": "usage", "usage": {"total_tokens": 12_345, "total_cost_usd": 0.5}}):
            self.hub._count(a, event)
        self.hub._system(self.room, "so that the page looks again")
        await self.seen(tail, "$0.50")
        await self.seen(tail, "12.3k")
        await self.page.reload()
        await self.seen(tail, "12.3k")  # it stays open
        await self.page.evaluate("document.addEventListener('copy', (e) => { window.copied = e.clipboardData.getData('text/plain') })")
        await self.press(tail, "Copy")
        await expect(tail.get_by_role("button", name="Copied")).to_be_visible()
        await self.press(tail, "Board")
        board = self.page.get_by_role("dialog", name="Board")
        await self.seen(board.get_by_role("row", name="demo"), "12.3k")
        await self.page.keyboard.press("Escape")
        with mock.patch.object(self.hub, "start_agents") as start:
            await tail.get_by_role("button", name="Review").dblclick()
            await until(lambda: start.called)  # one that is asleep wakes up for it
        start.assert_called_once_with(agent_ids=[a])
        await self.seen(self.page.locator("#messages"), "/ponytail-review")

    async def test_a_message_wakes_up_who_is_stopped(self):
        a = await self.launch("a", "codex", "turn", start=False)
        await self.write("Parse the grammar.", "a")
        await self.seen(self.page.get_by_role("listitem").filter(has_text="Parse the grammar."), "Delivered to a", 10_000)
        await self.done(a)

    async def test_one_that_joins_while_the_human_writes_is_not_ticked(self):
        await self.launch("a", "codex", start=False)
        to = self.page.get_by_role("group", name="To")
        await expect(to.get_by_role("checkbox", name="a")).to_be_checked()
        await self.launch("b", "codex", start=False)
        await expect(to.get_by_role("checkbox", name="b")).to_be_checked()  # nothing is written yet: it is for everyone
        await self.box.fill("A secret for a and b")
        await self.launch("c", "codex", start=False)
        await expect(to.get_by_role("checkbox", name="c")).not_to_be_checked()
        await self.page.reload()
        await expect(to.get_by_role("checkbox")).to_have_count(3)

    async def test_a_name_takes_the_only_form_it_can_have(self):
        form = await self.open("Add an agent")
        name = form.get_by_label("Name")
        await name.press_sequentially(" Bob's Helper_2")
        await expect(name).to_have_value("bob-s-helper-2")

    async def test_the_end_of_the_conversation_stays_in_view_and_code_is_code(self):
        a = await self.launch("a", "codex", start=False)
        for n in range(40):
            self.hub._system(self.room, f"line {n}")
        log, newest = self.page.locator("#log"), self.page.get_by_role("button", name="New messages")
        await self.seen(log, "line 39")
        await expect(newest).to_be_hidden()
        await log.evaluate("(el) => { el.scrollTop = 0 }")
        await expect(newest).to_be_hidden()  # nothing new came
        said = "# Done\nUse `pip <b>`, **now**:\n```python\nx = '<img src=x>'\n  **y** = `2`\n```\nThat's `it"
        await self.hub.post(self.room, a, ["human"], said)
        await expect(newest).to_be_visible()
        self.assertEqual(await log.evaluate("(el) => el.scrollTop"), 0)
        await newest.click()
        await expect(newest).to_be_hidden()
        body = self.page.locator(".message .body").last
        await expect(body).to_be_in_viewport()
        odd = ["**/*.env is not in git.\nAnd **more**", "## **Done**", "# Run `npm test`", "Delete `src`**/*.tmp and keep `it", "I ran ```npm test``` and"]
        for text, shown in zip(odd, ["**/*.env is not in git.\nAnd more", "**Done**", "Run `npm test`", "Delete src**/*.tmp and keep `it", None]):
            await self.hub.post(self.room, a, ["human"], text)
            with self.subTest(text):  # nothing but the marks is left out
                await expect(self.page.locator(".message .body").last).to_have_text(shown or re.compile("npm test.* and$"), use_inner_text=False)
        body = self.page.locator(".message .body").nth(-1 - len(odd))
        self.assertEqual(await body.evaluate("(el) => [el.textContent, ...[...el.querySelectorAll('*')].map((e) => e.localName + ':' + e.textContent)]"),
                         ["Done\nUse pip <b>, now:\nx = '<img src=x>'\n  **y** = `2`That's `it", "b:Done", "code:pip <b>", "b:now", "pre:x = '<img src=x>'\n  **y** = `2`", "code:x = '<img src=x>'\n  **y** = `2`"])
