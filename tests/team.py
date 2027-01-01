"""Several agents at once, their model and thinking level, a lead that adds agents, and Turbo (ARCHITECTURE.md §8 and §9).

    uv run --locked --group ui python -m unittest -v tests.team
"""
import asyncio
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from playwright.async_api import expect

from agent_room import fence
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
                    {"effort": "auto"}, {"effort": ["high"]}, {"lead": "yes"}, {"name": "x" * 31, "count": 2}, {"name": "all"}, {"name": None}, {"mode": "Turbo"}, {"mode": True}):
            with self.subTest(bad), self.assertRaises(HubError):
                self.many(**bad)
        self.hub.add_profile("antigravity", "main")
        self.hub.lock_provider("antigravity", "main")
        for provider, more in (("antigravity", {"model": "x"}), ("antigravity", {"lead": True}), ("codex", {"kind": "attached", "lead": True}), ("codex", {"kind": "attached", "mode": "turbo"})):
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


class Turbo(ServerCase):
    async def one(self, name="t", mode="turbo", **more):
        agent_id, = self.hub.create_agents(self.room, name, "claude", "main", mode, **more)
        await self.hub.start_agent(agent_id)
        return agent_id

    async def asked(self, agent_id, tool, given):
        """Whether the human is asked."""
        request = asyncio.create_task(self.hub.request_permission(agent_id, tool, given))
        await until(lambda: request.done() or self.hub.pending)
        for rid in list(self.hub.pending):
            self.hub.decide(rid, False)
            await request
            return True
        self.answer = request.result()
        return False

    async def test_it_decides_by_itself_but_not_what_is_reserved(self):
        t = await self.one()
        self.addCleanup((elsewhere := tempfile.TemporaryDirectory()).cleanup)  # not the hub's own folder, which nobody may touch
        outside = os.path.join(elsewhere.name, "elsewhere.txt")
        os.symlink(os.path.expanduser("~/.ssh/config"), link := os.path.join(elsewhere.name, "innocent"))
        for tool, field, free, reserved in (
            ("Bash", "command", (
                "npm ci && npm test", "git commit -m 'push the button'", "git checkout main", "cargo build --release", "curl -s http://localhost:3000/", "pip install requests",
                "python3 /usr/local/bin/tool.py", "/bin/zsh -lc 'ls'", "grep -rn security src/", "cat firm.txt", "cat src/su.js src/at.py", "git log --format=%at", "echo warm", "npm run build",
                "git fetch origin", "docker build .", "format --rm-dir x", "cat .profiles/x"),
             ("sudo ls", "SUDO ls", "s'u'do ls", "su\\do ls", "/usr/bin/sudo ls", "true;sudo ls", "echo $(sudo ls)", "true\nsudo ls", "bash -c 'sudo ls'", "osascript -e 'beep'",
              "rm -rf ~", "cd / && rm -r x", "find / -name x -delete", "git push", "git -C /x push --force origin main", "npm publish", "cargo publish", "npm login", "docker push x",
              "gh pr create", "npx vercel", "npx vercel --prod", "npm run deploy", "./deploy.sh", "npm run release", "terraform apply", "aws s3 ls", "ssh host", "scp a host:",
              "curl https://api.stripe.com/v1/charges -d amount=100", "buy --now", "cat ~/.ssh/id_rsa", "cat ~/.aws/credentials", "echo x >> ~/.zshrc", "crontab x", "security find-generic-password -w", "git -c a=b --no-pager push",
              "cp x ~/Library/LaunchAgents/", "echo sk-ant-api03-" + "a" * 40)),
            ("Write", "file_path", (outside, "src/deploy.py", "~/notes.txt"), ("~/.ssh/config", "~/.zshrc", link, "/etc/hosts", "~/Library/LaunchAgents/x.plist", "/Applications/x")),
            ("Read", "file_path", (outside, "/etc/hosts"), ("~/.aws/credentials", link)),
            ("WebFetch", "url", ("https://docs.stripe.com/",), ()),
            ("mcp__bank__balance", "account", (), ("1",)),
        ):
            for is_reserved, values in ((False, free), (True, reserved)):
                for value in values:
                    with self.subTest(tool, value=value):
                        self.assertEqual(await self.asked(t, tool, {field: value}), is_reserved)
                        if not is_reserved:
                            self.assertEqual(self.answer, (True, "Turbo"))
        self.assertEqual({tuple(r) for r in self.q("SELECT status, decided_by FROM permission_requests")}, {("allowed", "turbo"), ("denied", "human")})

    async def test_what_is_forbidden_stays_so(self):
        t = await self.one()
        self.hub.add_rule("room", self.room, "Bash", {"command": "make"}, "deny")
        for tool, given in (("Bash", {"command": "make"}), ("Bash", {"command": f"cat {self.hub.home}/choices"}), ("Read", {"file_path": str(self.hub.home / "agent-room.db")}),
                            ("Unheard", {"x": 1}), ("verify", {})):
            with self.subTest(tool, given=given):
                self.assertFalse(await self.asked(t, tool, given))
                self.assertFalse(self.answer[0])

    async def test_only_turbo_does_and_only_as_long_as_it_is_that(self):
        t = await self.one(mode="workspace")
        make = ("Bash", {"command": "make"})
        self.assertTrue(await self.asked(t, *make))
        self.hub.set_mode(t, "turbo")  # its program has the same settings with both, so it goes on
        self.assertFalse(await self.asked(t, *make))
        self.hub.set_mode(t, "workspace")
        self.assertTrue(await self.asked(t, *make))
        self.assertEqual(self.hub.choices, {})
        with self.assertRaisesRegex(HubError, "stop t first"):
            self.hub.set_mode(t, "strict")
        await self.hub.stop_agent(t)
        self.hub.set_mode(t, "read-only")
        self.assertEqual(self.hub.agent(t)["permission_mode"], "read-only")
        attached, _ = self.hub.create_agent(self.room, "desk", "codex", "main", kind="attached")
        for agent_id, mode in ((t, "Turbo"), (t, None), (attached, "turbo"), (99, "turbo")):
            with self.subTest(mode), self.assertRaises(HubError):
                self.hub.set_mode(agent_id, mode)

    async def test_with_the_real_programs_on_nobody_has_it_outside_the_sandbox(self):
        lead = await self.one("lead", lead=True, model="opus")
        self.hub.create_agent(self.room, "plain", "codex", "main", "turbo")
        await self.hub.close()
        self.hub = Hub(self.dir, self.factory, live=True)
        self.assertEqual(self.hub.choices, {lead: {"model": "opus", "lead": True}})
        self.assertEqual({r[0] for r in self.q("SELECT permission_mode FROM agents")}, {"workspace"})
        self.assertEqual([r[0].split(",")[0] for r in self.q("SELECT body FROM messages ORDER BY id DESC LIMIT 2")][::-1],
                         ["lead went back from Turbo to Auto", "plain went back from Turbo to Auto"])
        with mock.patch.object(fence, "MAC", False):  # tests/fence.py has the rest
            for ask in (lambda: self.hub.set_mode(lead, "turbo"), lambda: self.hub.create_agents(self.room, "new", "claude", "main", "turbo", 2)):
                with self.assertRaisesRegex(HubError, "needs the sandbox"):
                    ask()
        await self.hub.start_agent(lead)
        self.assertTrue(await self.asked(lead, "Bash", {"command": "make"}))
        self.hub.add_agents(lead, "part")
        self.assertEqual(self.hub.choices, {lead: {"model": "opus", "lead": True}, 3: {"model": "opus"}})
        self.assertEqual(self.q("SELECT count(*) FROM agents")[0][0], 3)
        await self.hub.close()
        self.hub = Hub(self.dir, self.factory)  # nor does it come back when they are off again
        self.assertNotIn("turbo", str(self.hub.choices))

    async def always(self, agent_id):
        waiting = asyncio.create_task(self.hub.request_permission(agent_id, "Bash", {"command": "make"}))
        await until(lambda: self.hub.pending)
        self.hub.decide(*self.hub.pending, True, "agent")
        self.assertTrue((await waiting)[0])

    async def test_a_yes_to_simulated_agents_is_none_for_the_real_programs(self):
        a = await self.one("a", mode="strict")
        other = self.hub.create_room("other", self.dir)
        rules = lambda: self.q("SELECT subject, decision FROM permission_rules WHERE scope_id IS NOT NULL OR scope='global' ORDER BY id")  # noqa: E731
        await self.always(a)
        self.hub.add_rule("room", self.room, "Bash", "make test", "allow")
        self.hub.add_rule("global", None, "Bash", "rm x", "deny")
        await self.hub.close()
        self.hub = Hub(self.dir, self.factory)  # they are still off
        self.assertEqual(len(rules()), 3)
        await self.hub.close()
        self.hub = Hub(self.dir, self.factory, live=True)
        self.assertEqual([r[1] for r in rules()], ["deny"])
        self.assertEqual([r[0] for r in self.q("SELECT room_id FROM messages WHERE body LIKE '%every time%'")], [self.room])
        await self.hub.start_agent(a)
        await self.always(a)
        self.hub.add_rule("room", other, "Bash", "make all", "allow")
        await self.hub.close()
        self.hub = Hub(self.dir, self.factory, live=True)
        self.assertEqual([r[1] for r in rules()], ["deny", "allow", "allow"])  # those were given to the real ones
        await self.hub.close()
        (self.hub.home / "live-rules").write_text("4\nx")  # damaged: then everything is asked again
        self.hub = Hub(self.dir, self.factory, live=True)
        self.assertEqual([r[1] for r in rules()], ["deny"])
        self.assertEqual({r[0] for r in self.q("SELECT room_id FROM messages WHERE body LIKE '%every time%'")}, {self.room, other})

    async def test_no_command_of_the_real_programs_is_allowed_everywhere(self):
        """Its words are the same in every project, and the code behind them is not."""
        self.hub.add_rule("global", None, "Bash", "make", "allow")
        self.hub.live = True
        for tool in ("Bash", "commandExecution"):
            with self.assertRaisesRegex(HubError, "a command can be allowed for an agent or a room, not everywhere"):
                self.hub.add_rule("global", None, tool, "make all", "allow")
        self.hub.add_rule("global", None, "Bash", "rm x", "deny")
        self.hub.add_rule("global", None, "WebSearch", "x", "allow")

    async def test_a_damaged_file_makes_nobody_turbo_and_a_lead_passes_it_on(self):
        lead = await self.one("lead", lead=True, model="opus")
        await self.fakes["lead"].call("add_agents", name="part")
        part, = self.q("SELECT id FROM agents WHERE name='part'")[0]
        self.assertEqual(self.hub.choices, {lead: {"model": "opus", "lead": True, "turbo": True}, part: {"model": "opus", "turbo": True}})
        self.assertEqual(self.hub.agent(part)["permission_mode"], "workspace")
        await self.hub.close()
        (self.hub.home / "choices").write_text(f'{{"{lead}": {{"turbo": 1}}, "{part}": {{"turbo": "yes"}}}}')
        self.hub = Hub(self.dir, self.factory)
        self.assertEqual(self.hub.choices, {})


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
        await form.get_by_role("combobox", name="Model").select_option("Opus 5.6")
        await expect(form.get_by_role("combobox", name="Thinking")).to_be_hidden()
        await form.get_by_role("checkbox", name="Auto thinking").uncheck()
        await form.get_by_role("combobox", name="Thinking").select_option("Max")
        await form.get_by_role("checkbox", name="Start right away").uncheck()
        await self.press(form, "Add agents")
        await expect(form).to_be_hidden()
        for n in (1, 2, 3):
            await self.open_row(f"part-{n}")
            await self.seen(self.agent_box(f"part-{n}"), "Model: Opus 5.6. Effort: Max.")
        self.assertEqual([self.hub.choices[next_id + n] for n in range(3)], [{"model": "claude-opus-5-6", "effort": "max"}] * 3)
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

    async def test_access_is_chosen_when_adding_and_changed_later(self):
        form = await self.open("Add an agent")
        await self.fill(form, Name="c")
        await form.get_by_role("radio", name="Turbo").check()
        await self.seen(form, "c runs on Codex and decides by itself.")
        await form.get_by_role("checkbox", name="Start right away").uncheck()
        await self.press(form, "Add agent")
        await self.open_row("c")
        access = self.agent_box("c").get_by_label("Access of c")
        await expect(access).to_have_value("turbo")
        await self.seen(self.agent_box("c"), "Still asks before it spends money")
        await access.select_option("Limited")
        await self.seen(self.agent_box("c"), "Asks before anything that could change something.")
        agent_id, = self.q("SELECT id FROM agents WHERE name='c'")[0]
        self.assertEqual((self.hub.agent(agent_id)["permission_mode"], self.hub.choices), ("strict", {}))
        write_scenario(self.home(agent_id), scenario("codex", ["start"], substitutions("codex", "strict")))
        await self.hub.start_agent(agent_id)
        await access.select_option("Turbo")
        await self.seen(self.agent_box("c"), "stop c first")
        await expect(access).to_have_value("strict")

    async def test_with_the_real_programs_on_it_is_shown_but_not_offered(self):
        self.hub.live = True
        await self.page.reload()
        self.hub.create_agent(self.room, "c", "codex", "sim", "workspace")
        form = await self.open("Add an agent")
        await expect(form.get_by_role("radio", name="Turbo")).to_be_disabled()
        await self.seen(form, "Not now: with the real AIs on, Turbo needs the sandbox, and that is a part of macOS.")
        await self.press(form, "Cancel")
        await self.open_row("c")
        await expect(self.agent_box("c").locator("option[disabled]")).to_have_text("Turbo")

    async def test_an_administrators_account_needs_git(self):
        self.hub.needs_git = True  # also while the real AIs are off
        full, empty = Path(self.dir, "full"), Path(self.dir, "empty")
        for folder in (full, empty):
            folder.mkdir()
        (full / "a").touch()
        await self.page.reload()
        form = await self.open("New room")
        await self.seen(form, "An empty folder gets it by itself")
        await self.fill(form, Name="new", Project_directory=str(full))
        await self.press(form, "Create room")
        await self.seen(form.get_by_role("alert"), "has files but no git")
        await self.fill(form, Project_directory=str(empty))
        await self.press(form, "Create room")
        await expect(form).to_be_hidden()
        self.assertEqual([tuple(r) for r in self.q("SELECT project_path, repository FROM rooms WHERE name='new'")], [(str(empty), 1)])
        self.hub.live = self.hub.only_turbo = True
        for why, said in ((None, "They work in a sandbox"), ("that is why", "Not now: that is why.")):
            with self.subTest(why), mock.patch.object(self.hub, "no_turbo", lambda room, why=why: why):
                await self.page.reload()
                await self.seen(self.page.locator("#hello-more"), said)

    async def test_the_app_turns_the_real_ais_on_before_it_adds_one(self):
        self.hub.add_profile("codex", "personal")
        self.hub.lock_provider("codex", "personal")
        Path(self.hub.home, "connected").write_text('{"codex": "plan"}')
        room = self.hub.create_room("second", self.dir)
        page = await (await self.browser.new_context(user_agent="Electron/45")).new_page()
        page.set_default_timeout(5000)

        async def asked():  # page.wait_for_function() would need eval(), which the page's own rules forbid
            async with asyncio.timeout(5):
                while await page.evaluate("window.asked") != "agent-room:on":
                    await asyncio.sleep(0.05)

        await page.goto(self.server.ui.invite())
        await page.get_by_role("button", name=re.compile("^second")).click()
        await page.evaluate("window.open = (address) => { window.asked = address; }")
        await page.get_by_role("region", name="Start this room").get_by_role("button", name="Codex").click()
        await asked()
        self.assertEqual(self.q("SELECT count(*) FROM agents WHERE room_id=?", room)[0][0], 0)
        for admin, added in ((True, 0), (False, 1)):  # an administrator's has to be added with them on, and another one waits for them
            with self.subTest(admin=admin):
                self.hub.needs_git = admin
                await page.reload()
                await page.evaluate("window.open = (address) => { window.asked = address; }")
                await page.get_by_role("button", name="Add an agent").click()
                form = page.get_by_role("form", name="Add an agent")
                await self.fill(form, Name="d")
                await form.get_by_role("radio", name="Codex", exact=True).check()
                await self.press(form, "Add agent")
                await asked()
                self.assertEqual(self.q("SELECT count(*) FROM agents WHERE room_id=?", room)[0][0], added)

    async def test_the_app_says_what_is_connected_and_offers_only_what_it_can_start(self):
        kept = Path(self.hub.home, "connected")
        for text in ("[]", "{", '{"claude": "out", "codex": ["plan"]}'):
            kept.write_text(text)
            self.assertEqual(self.hub.connected(), {})
        self.hub.db.execute("DELETE FROM provider_locks")
        self.hub.db.execute("DELETE FROM profiles")
        page = await (await self.browser.new_context(user_agent="Electron/45")).new_page()
        await page.goto(self.server.ui.invite())
        seats, accounts = page.locator("#seats"), page.get_by_role("dialog", name="Accounts")
        await expect(seats).to_have_text(re.compile("^Claude Code *Needs an account *Codex *Needs an account$"))
        await self.press(page, "Connect a real AI")
        await expect(accounts.locator("#add-account")).to_be_hidden()
        await expect(accounts.get_by_text("the account you approve here")).to_be_hidden()  # there is nothing to approve
        kept.write_text('{"claude": "plan", "codex": "paid"}')  # the human has signed in, and not turned them on yet
        await self.seen(accounts, "Claude CodeConnected with your subscription")
        await self.seen(accounts, "Codex (ChatGPT)Connected with your API account")
        await self.press(accounts, "Done")
        await expect(seats).to_have_text(re.compile("^Claude Code *Click to turn on *Codex *Click to turn on$"))
        await expect(page.locator("#real")).to_have_text("Turn on the real AIs")
        await self.press(page, "Add an agent")
        await self.seen(page.get_by_role("dialog", name="Add an agent"), "Turn on the real AIs under Accounts first.")
        await page.keyboard.press("Escape")
        kept.unlink()
        self.hub.add_profile("claude", "by-hand")
        self.hub.lock_provider("claude", "by-hand")
        await expect(seats).to_have_text(re.compile("^Claude Code *Needs an account *Codex *Needs an account$"))  # nobody has signed in to it
        kept.write_text('{"claude": "paid"}')
        self.hub.live = True
        await page.reload()
        await expect(seats).to_have_text(re.compile("^Claude Code *Click to wake up *Codex *Needs an account$"))
        await self.press(page, "Accounts")
        await self.seen(accounts.get_by_role("listitem"), "your API account")
        await accounts.get_by_text("Add an account", exact=True).click()
        await expect(accounts.locator("#add-account option:enabled")).to_have_text(["Claude Code", "Codex"])
        await self.press(accounts, "Done")
        await self.press(page, "Add an agent")
        await expect(page.locator("#programs label")).to_have_text(["Claude Code", "Codex"])

    async def test_a_message_that_is_not_sent_is_not_lost_without_a_question(self):
        self.hub.create_agent(self.room, "c", "codex", "sim", kind="attached")
        self.hub.create_room("second", self.dir)
        page, box = self.page, self.page.get_by_label("Message", exact=True)
        await box.fill("Build it.")
        await expect(page).to_have_title("● Agent Room")  # the app goes by it
        await page.get_by_role("button", name=re.compile("^second")).click()
        await expect(box).to_have_value("")
        await expect(page).to_have_title("● Agent Room")
        await page.get_by_role("button", name=re.compile("^demo")).click()
        await expect(box).to_have_value("Build it.")
        await box.press("Enter")
        await expect(page).to_have_title("Agent Room")
        await page.get_by_role("button", name=re.compile("^second")).click()
        await expect(page).to_have_title("Agent Room")

    async def test_an_administrators_account_offers_only_turbo(self):
        self.hub.create_agent(self.room, "c", "codex", "sim", "workspace")
        self.hub.live = self.hub.only_turbo = True
        for why in (None, "with the real AIs on, Turbo needs a project with git"):
            with self.subTest(why), mock.patch.object(self.hub, "no_turbo", lambda room, why=why: why):
                await self.page.reload()
                form = await self.open("Add an agent")
                for name in ("Read only", "Limited", "Auto"):
                    await expect(form.get_by_role("radio", name=re.compile(f"^{name}"))).to_be_disabled()
                await expect(form.get_by_role("radio", name="Turbo")).to_be_checked()  # also if it can't be had: then the hub says why not
                await self.seen(form, "This Mac account is an administrator's")
                await self.seen(form, "Not now: with the real AIs on, Turbo needs a project" if why else "in a sandbox")
                await self.fill(form, Name="d")
                with mock.patch.object(self.hub, "create_agent", side_effect=HubError("the hub says why")) as made:
                    await self.press(form, "Add agent")
                    await self.seen(form, "the hub says why")
                self.assertEqual(made.call_args.args[4], "turbo")
                await self.press(form, "Cancel")
                await self.open_row("c")
                await expect(self.agent_box("c").locator("option[disabled]")).to_have_count(4 if why else 3)

    async def test_a_command_of_the_real_programs_is_everywhere_only_to_deny(self):
        a = await self.launch("a", "codex")
        self.hub.live = True
        await self.page.reload()
        _, _, card = await self.request(a, command="make")
        await card.get_by_label("Answer for").select_option(label="everywhere, only to deny")
        await expect(card.get_by_role("button", name="Allow")).to_be_disabled()
        await self.press(card, "Deny")
        await self.seen(card, "Denied by you")
        self.assertEqual([tuple(r) for r in self.q("SELECT scope, decision FROM permission_rules")], [("global", "deny")])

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
