"""Several agents at once, their model and thinking level, and a lead that adds agents (ARCHITECTURE.md §8 and §9).

    uv run --locked --group ui python -m unittest -v tests.team
"""
import unittest

from playwright.async_api import expect

from agent_room.hub import AT_ONCE, TEAM, Hub, HubError

from .m2_util import scenario, substitutions, write_scenario
from .m3_ui import UiCase
from .util import ServerCase, until


class Team(ServerCase):
    def names(self):
        return [name for name, in self.q("SELECT name FROM agents WHERE room_id=? ORDER BY id", self.room)]

    def many(self, name="t", provider="claude", **more):
        return self.hub.create_agents(self.room, name, provider, "main", **more)

    async def test_agents_added_together_differ_only_in_name(self):
        self.many("t-2")
        ids = self.many(count=3, mode="read-only", model="opus", effort="high")
        self.assertEqual(self.names(), ["t-2", "t-1", "t-3", "t-4"])  # a name that is taken is passed over
        self.assertEqual([self.hub.choices[i] for i in ids], [{"model": "opus", "effort": "high"}] * 3)
        self.assertEqual({self.hub.agent(i)["permission_mode"] for i in ids}, {"read-only"})
        self.assertNotIn(ids[0] - 1, self.hub.choices)  # nothing was chosen for that one

    async def test_what_cannot_be_chosen_is_refused_and_leaves_nothing(self):
        for bad in ({"count": 0}, {"count": AT_ONCE + 1}, {"count": True}, {"count": "3"}, {"model": "--permission-mode"}, {"model": "a b"}, {"model": 7},
                    {"effort": "auto"}, {"effort": ["high"]}, {"lead": "yes"}, {"name": "x" * 31, "count": 2}, {"name": "all"}, {"name": None}, {"mode": "turbo"}):
            with self.subTest(bad), self.assertRaises(HubError):
                self.many(**bad)
        self.hub.add_profile("antigravity", "main")
        self.hub.lock_provider("antigravity", "main")
        for provider, more in (("antigravity", {"model": "x"}), ("antigravity", {"lead": True}), ("codex", {"kind": "attached", "lead": True})):
            with self.subTest(provider, more=more), self.assertRaises(HubError):
                self.hub.create_agent(self.room, "x", provider, "main", **more)
        self.assertEqual((self.names(), self.hub.choices), ([], {}))

    async def test_a_choice_outlives_the_hub_and_a_damaged_one_counts_for_nothing(self):
        lead, plain = *self.many("lead", lead=True, model="opus"), *self.many("plain")
        await self.hub.close()
        kept = self.hub.home / "choices"
        for text, choices in ((None, {lead: {"model": "opus", "lead": True}}), ('{"1": {"lead": 1}, "2": {"effort": "high"}}', {2: {"effort": "high"}}),
                              ('{"1": {"model": "--bare", "lead": true}}', {}), ("[]", {}), ("{", {}), (f'{{"{plain + 1}": {{"lead": true}}}}', {plain + 1: {"lead": True}})):
            with self.subTest(text):
                if text:
                    kept.write_text(text)
                self.hub = Hub(self.dir, self.factory)
                self.assertEqual(self.hub.choices, choices)
                if text and choices.get(plain + 1):  # a file from another database: the agent that gets this number does not get what it says
                    self.assertEqual((self.many("new"), self.hub.choices), ([plain + 1], {}))
                await self.hub.close()

    async def test_a_lead_adds_agents_like_itself_that_do_not_lead(self):
        lead, = self.many("lead", mode="read-only", lead=True, model="opus", effort="max")
        await self.hub.start_agent(lead)
        self.assertEqual(await self.fakes["lead"].call("add_agents", name="part", count=2), {"added": ["part-1", "part-2"]})
        parts = [i for i, in self.q("SELECT id FROM agents WHERE name LIKE 'part-%'")]
        await until(lambda: [self.state(i) for i in parts] == ["idle"] * 2)  # by themselves
        for i in parts:
            a = self.hub.agent(i)
            self.assertEqual((a["provider"], a["profile_name"], a["permission_mode"], self.hub.choices[i]), ("claude", "main", "read-only", {"model": "opus", "effort": "max"}))
        with self.assertRaisesRegex(RuntimeError, "only an agent that the human made a lead"):
            await self.fakes["part-1"].call("add_agents", name="more")
        self.assertIn("lead added part-1, part-2.", self.dump())
        await self.fakes["lead"].call("send_message", to=["part-1"], text="Your part.")
        await until(lambda: self.fakes["part-1"].turns)

    async def test_a_lead_has_limits(self):
        lead, = self.many("lead", lead=True)
        await self.hub.start_agent(lead)
        call = self.fakes["lead"].call
        for args, why in (({"name": "x", "count": AT_ONCE + 1}, "at once"), ({"name": "X y"}, "bad agent"), ({"name": "lead"}, "already exists")):
            with self.subTest(args), self.assertRaisesRegex(RuntimeError, why):
                await call("add_agents", **args)
        rule = self.hub.add_rule("room", self.room, "mcp__room__add_agents", {"name": "x", "count": 1}, "deny")  # said or not, one is one
        with self.assertRaisesRegex(RuntimeError, "denied: remembered rule"):
            await call("add_agents", name="x")
        self.hub.revoke_rule(rule)
        await call("add_agents", name="x", count=AT_ONCE)
        await until(lambda: self.q("SELECT COUNT(*) FROM agents WHERE state='idle'")[0][0] == AT_ONCE + 1)
        with self.assertRaisesRegex(RuntimeError, f"a lead can bring it to {TEAM}"):
            await call("add_agents", name="y", count=2)
        self.assertEqual(len(self.names()), AT_ONCE + 1)


class Page(UiCase):
    async def test_a_program_gets_what_was_chosen_and_a_lead_is_told_what_it_can_do(self):
        def level(argv):
            return {flag: argv[argv.index(flag) + 1] for flag in ("--model", "--effort") if flag in argv}

        for provider in ("claude", "codex"):
            for n, chosen in enumerate(({}, {"model": "opus", "effort": "xhigh", "lead": True})):
                with self.subTest(provider, chosen=chosen):
                    agent_id, = self.hub.create_agents(self.room, f"{provider}{n}", provider, "sim", **chosen)
                    steps = self.script(agent_id)
                    write_scenario(self.home(agent_id), [{"argv": "*"} if "argv" in s and provider == "claude" else {"recv": "*"} if "recv" in s and provider == "codex" else s for s in steps])
                    await self.hub.start_agent(agent_id)
                    said = self.report(agent_id)
                    if provider == "claude":
                        got, briefing = level(said["argv"]), said["argv"][said["argv"].index("--append-system-prompt") + 1]
                        self.assertEqual(got, {"--model": "opus", "--effort": "xhigh"} if chosen else {})
                    else:
                        opening = next(line["params"] for line in said["lines"] if line.get("method") == "thread/start")
                        briefing = opening["developerInstructions"]
                        self.assertEqual((opening.get("model"), opening["config"].get("model_reasoning_effort")), ("opus", "xhigh") if chosen else (None, None))
                    self.assertEqual("mcp__room__add_agents" in briefing, bool(chosen))

    async def test_the_dialog_adds_several_that_are_all_the_same(self):
        next_id = self.q("SELECT COALESCE(MAX(id), 0) + 1 FROM agents")[0][0]
        form = await self.open("Add an agent")
        await self.fill(form, Name="part", How_many="3")
        await self.seen(form, "part-1, part-2 and so on: all the same, on Codex.")
        await form.get_by_role("radio", name="Claude Code", exact=True).check()
        await form.get_by_role("combobox", name="Model").select_option("Opus")
        await expect(form.get_by_role("combobox", name="Thinking")).to_be_hidden()
        await form.get_by_role("checkbox", name="Auto thinking").uncheck()
        await form.get_by_role("combobox", name="Thinking").select_option("Max")
        await form.get_by_role("checkbox", name="Start right away").uncheck()
        await self.press(form, "Add agents")
        await expect(form).to_be_hidden()
        for n in (1, 2, 3):
            await self.open_row(f"part-{n}")
            await self.seen(self.agent_box(f"part-{n}"), "Model: Opus. Thinking: the highest.")
        self.assertEqual([self.hub.choices[next_id + n] for n in range(3)], [{"model": "opus", "effort": "max"}] * 3)
        form = await self.open("Add an agent")  # as it was at first
        await expect(form.get_by_label("How many")).to_have_value("1")
        await expect(form.get_by_role("checkbox", name="Auto thinking")).to_be_checked()

    async def test_what_is_added_starts_and_auto_leaves_the_level_to_the_model(self):
        next_id = self.q("SELECT COALESCE(MAX(id), 0) + 1 FROM agents")[0][0]
        for n in range(2):
            write_scenario(self.home(next_id + n), scenario("codex", ["start"], substitutions("codex", "strict")))
        form = await self.open("Add an agent")
        await self.fill(form, Name="c", How_many="2")
        await self.press(form, "Add agents")
        for n in (1, 2):
            await self.seen(self.agent_box(f"c-{n}"), "Idle")
        self.assertEqual(self.hub.choices, {})

    async def test_only_what_a_program_takes_is_offered(self):
        form = await self.open("Add an agent")
        shown = form.locator("#brain")
        for program, there in (("Claude Code", True), ("Antigravity", False), ("Codex", True)):
            await form.get_by_role("radio", name=program, exact=True).check()
            await expect(shown).to_be_visible(visible=there)
        await form.get_by_role("checkbox", name="Codex Desktop session").check()
        for gone in (shown, form.get_by_label("How many"), form.get_by_role("checkbox", name="Start right away")):
            await expect(gone).to_be_hidden()

    async def test_the_page_can_not_make_what_the_hub_refuses(self):
        for more in ({"model": "--bare"}, {"effort": "none"}, {"count": 99}, {"kind": "attached"}, {"begin": True}):
            with self.subTest(more):
                status = await self.page.evaluate("""async (args) => (await fetch('api/create_agents', { method: 'POST',
                    headers: { 'X-Agent-Room-Secret': sessionStorage.getItem('secret') }, body: JSON.stringify(args) })).status""",
                    {"room_id": self.room, "name": "x", "provider": "codex", "profile_name": "sim", **more})
                self.assertGreaterEqual(status, 400)
        self.assertEqual(self.q("SELECT COUNT(*) FROM agents")[0][0], 0)


if __name__ == "__main__":
    unittest.main()
