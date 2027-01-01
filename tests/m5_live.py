"""M5: doctor and the switch for the real programs (M5_PLAN.md, sections 2 and 3), and what the page says of a command that may go on.

    uv run --locked --group ui python -m unittest -v tests.m5_live

No real program is started. A simulated one stands in its place, with its own fingerprint in PROGRAMS. That nothing but the
simulated ones starts without --live is what tests.m2_gate shows.
"""
import asyncio
import contextlib
import hashlib
import io
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from playwright.async_api import expect

from agent_room import doctor
from agent_room.adapters import FAKES, PROGRAMS, place
from agent_room.adapters.process import Child
from agent_room.hub import Hub, HubError

from .m2_util import FAKE, M2Case, scenario, substitutions, write_scenario
from .m3_ui import UiCase
from .m5_fixes import runs, turn
from .util import until

VARS = {"claude": "CLAUDE_CONFIG_DIR", "codex": "CODEX_HOME"}
OF_THE_SHELL = {"PWD", "OLDPWD", "SHLVL", "_"}  # what /bin/sh adds to the environment that it was given


def install(case, provider, home, text):
    """Put this shell script where the real program is looked for. It is the accepted one until the test ends."""
    program, _ = place(home, provider)
    program.parent.mkdir(parents=True, exist_ok=True)
    program.write_text(text)
    program.chmod(0o755)
    accepted = {provider: (PROGRAMS[provider][0], hashlib.sha256(program.read_bytes()).hexdigest())}
    patched = mock.patch.dict(PROGRAMS, accepted)
    patched.start()
    case.addCleanup(patched.stop)
    return program


class Switch(M2Case):
    """A hub that was started with --live, in an account whose home folder is `account`."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.hub.live = True
        folder = tempfile.TemporaryDirectory()  # not in the project: a home folder is none
        self.addCleanup(folder.cleanup)
        self.account = Path(folder.name)
        here = mock.patch.dict(os.environ, {"HOME": str(self.account), "USER": "agents", "TMPDIR": self.dir, "ANTHROPIC_API_KEY": "canary"})
        here.start()
        self.addCleanup(here.stop)

    def stand_in(self, provider):
        """A shell script, so it does not run if Python is told to run it."""
        return install(self, provider, self.hub.home, f'#!/bin/sh\nexec {shlex.quote(sys.executable)} {shlex.quote(str(FAKES / FAKE[provider]))} "$@"\n')

    def chat(self, provider, name, **profile):
        self.hub.add_profile(provider, name, **profile)
        self.hub.lock_provider(provider, name)
        agent_id, _ = self.hub.create_agent(self.room, name, provider, name)
        Path(profile.get("config_dir") or place(self.hub.home, provider)[1]).mkdir(parents=True, exist_ok=True)  # doctor makes the fixed one
        self.wanted = scenario(provider, ["start", "turn"], substitutions(provider, "strict"))
        write_scenario(self.account, self.wanted)
        return agent_id

    def told(self):
        """What the program has told of itself so far. Its home is the account's, and not one that the hub has made for it."""
        path = self.account / "report.json"
        return json.loads(path.read_text()) if path.exists() else {"done": 0, "failures": []}

    async def test_a_real_program_is_started_itself_and_in_its_account(self):
        for provider in VARS:
            program = self.stand_in(provider)
            (link := Path(self.dir) / f"link-{provider}").symlink_to(program)
            for name, profile in (("fixed", {}), ("named", {"binary_path": str(link), "config_dir": f"{self.dir}/own-{provider}"})):
                with self.subTest(provider, account=name):
                    agent_id = self.chat(provider, f"{provider}-{name}", **profile)
                    await self.hub.start_agent(agent_id)
                    await self.hub.post(self.room, None, [f"{provider}-{name}"], "Hello.")
                    self.assertEqual(self.hub.adapters[agent_id].binary, str(program.resolve()))
                    await until(lambda: self.told()["done"] == len(self.wanted) or self.told()["failures"])
                    report = self.told()
                    self.assertEqual(report["failures"], [])  # it was asked what the hub always asks, and has taken a turn
                    env = {k: v for k, v in report["env"].items() if k not in OF_THE_SHELL}
                    self.assertRegex(env.pop("AGENT_ROOM_TOKEN"), "^aroom_")
                    self.assertEqual(env, {
                        "PATH": os.environ["PATH"], "HOME": str(self.account), "USER": "agents", "TMPDIR": self.dir, "DISABLE_UPDATES": "1",
                        "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.hooksPath", "GIT_CONFIG_VALUE_0": os.devnull,
                        VARS[provider]: profile.get("config_dir") or str(self.hub.home / "profiles" / provider)})
                    await self.hub.stop_agent(agent_id)

    async def refused(self, provider, name, why, **profile):
        agent_id = self.chat(provider, name, **profile)
        with mock.patch("asyncio.create_subprocess_exec", side_effect=AssertionError("a program was started")):
            with self.assertRaisesRegex(HubError, why):
                await self.hub.start_agent(agent_id)
        self.assertEqual(self.state(agent_id), "stopped")

    async def test_nothing_else_is_started(self):
        no = r"failed to start \(NotTheAcceptedProgram\)"
        for provider in VARS:
            await self.refused(provider, f"{provider}-none", no)  # nothing is installed
            program = self.stand_in(provider)
            await self.refused(provider, f"{provider}-simulated", no, binary_path=str(FAKES / FAKE[provider]))
            with contextlib.chdir(program.parent):
                await self.refused(provider, f"{provider}-on-the-path", no, binary_path="sh")
            await self.refused(provider, f"{provider}-folder", no, binary_path=str(program.parent))
            program.write_text(program.read_text() + "\n")  # as if it had updated itself
            await self.refused(provider, f"{provider}-changed", no)
        self.hub.db.execute("UPDATE profiles SET binary_path='' WHERE provider='antigravity'")
        agent_id, _ = self.hub.create_agent(self.room, "agy", "antigravity", "sim")
        with self.assertRaisesRegex(HubError, no):
            await self.hub.start_agent(agent_id)

    async def test_without_the_switch_the_accepted_program_is_refused_too(self):
        self.hub.live = False
        for provider in VARS:
            await self.refused(provider, f"{provider}-real", "the real AIs are off", binary_path=str(self.stand_in(provider)))
            await self.refused(provider, f"{provider}-fixed", "the real AIs are off")


LOGIN = """#!/bin/sh
# Stands in for both programs. The login is a file that says what kind it is. The answers are in the words of each, with things that nobody must see.
echo "$0 $*, key: $ANTHROPIC_API_KEY, no updates: $DISABLE_UPDATES" >> "$HOME/started"
login="${CLAUDE_CONFIG_DIR:-$CODEX_HOME}/login"
case "$*" in
  "auth status" | "login status") [ -e "$HOME/slow" ] && sleep 60
    [ "$(cat "$login" 2>&1)" = broken ] && exit 7
    grep -qs apiKeyHelper "$CLAUDE_CONFIG_DIR/settings.json" && { echo '{"loggedIn": true, "authMethod": "api_key_helper"}'; exit; }
    [ -e "$login" ] || { echo "Not logged in"; exit 1; }
    case "$1 $(cat "$login")" in
      auth*) echo '{"loggedIn": true, "authMethod": "'"$(cat "$login")"'", "email": "canary"}' ;;
      "login claude.ai") echo "Logged in using ChatGPT" >&2 ;;
      *) echo "API key configured - sk-proj***canary" >&2 ;;
    esac ;;
  "auth login" | login) [ -e "$HOME/slow" ] && sleep 60; [ -e "$HOME/no" ] && exit 1; echo claude.ai > "$login" ;;
  "login --with-api-key") cat > "$HOME/given"; echo api_key > "$login" ;;
esac
"""
SECURITY = """#!/bin/sh
# Stands in for macOS's program for the Keychain: a file for each item, with the key in it as it was given.
echo "$*" >> "$HOME/security"
case "$1" in
  -i) read -r add update a account s service x key; [ "$add $update $a $account $s $x" = "add-generic-password -U -a agent-room -s -X" ] || exit 1
    [ -e "$HOME/locked" ] || echo "$key" > "$HOME/$service" ;;
  find-generic-password) [ "$2 $3 $4 $6" = "-a agent-room -s -w" ] && [ -e "$HOME/$5" ] && python3 -c 'import sys; print(bytes.fromhex(open(sys.argv[1]).read()).decode())' "$HOME/$5" ;;
  delete-generic-password) rm "$HOME/$5" ;;
esac
"""
KEY = {"claude": "sk-ant-usr-canary-made_up-0123456789", "codex": "sk-proj-canary-made_up-0123456789"}


class Doctor(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.account = Path(folder.name)
        self.home = self.account / "Agent's room"  # the printed commands have to work with such a name too
        for patched in (mock.patch.dict(os.environ, {"HOME": str(self.account), "ANTHROPIC_API_KEY": "canary"}), mock.patch.object(doctor, "administrator", lambda: False),
                        mock.patch.object(doctor, "SECURITY", str(self.account / "bin" / "security"))):
            patched.start()
            self.addCleanup(patched.stop)

    def ask(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            status = doctor.doctor(self.home)
        self.assertNotIn("canary", out.getvalue())
        return status, out.getvalue()

    def commands(self, said):
        return [line for line in said.splitlines() if re.match(r"mkdir|echo|[A-Z_]+=", line)]

    def started(self):
        path = self.account / "started"
        return path.read_text().splitlines() if path.exists() else []

    def test_from_nothing_to_ready_with_its_own_commands(self):
        status, said = self.ask()
        self.assertEqual((status, said.count("It is not installed.")), (1, 2))
        self.assertEqual(self.home.stat().st_mode & 0o777, 0o700)  # else the hub would refuse it
        # Its first commands, with a curl that hands out a package like the real one. They are run as they are printed.
        bin_ = self.account / "bin"
        bin_.mkdir()
        (bin_ / "curl").write_text(f'#!/bin/sh\necho "$2" >> {self.account}/fetched\ncase "$2" in *claude*) cat {self.account}/claude.tgz ;; *) cat {self.account}/codex.tgz ;; esac\n')
        (bin_ / "curl").chmod(0o755)
        for provider, (file, _) in list(PROGRAMS.items()):
            packed = self.account / provider / "package" / file
            packed.parent.mkdir(parents=True)
            packed.write_text(LOGIN)
            packed.chmod(0o755)
            subprocess.run(["tar", "-czf", self.account / f"{provider}.tgz", "-C", self.account / provider, "package"], check=True)
            patched = mock.patch.dict(PROGRAMS, {provider: (file, hashlib.sha256(LOGIN.encode()).hexdigest())})
            patched.start()
            self.addCleanup(patched.stop)
        env = {**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}"}
        for command in self.commands(said):
            subprocess.run(["/bin/sh", "-c", command], env=env, check=True)
        self.assertEqual((self.account / "fetched").read_text().splitlines(), [
            "https://registry.npmjs.org/@anthropic-ai/claude-code-darwin-arm64/-/claude-code-darwin-arm64-2.1.358.tgz",
            "https://registry.npmjs.org/@openai/codex/-/codex-0.180.0-darwin-arm64.tgz"])

        status, said = self.ask()
        self.assertEqual((status, said.count("not logged in.")), (1, 2))
        for command in self.commands(said):
            subprocess.run(["/bin/sh", "-c", command], check=True)
        self.assertEqual((self.home / "profiles/codex/config.toml").read_text(), 'cli_auth_credentials_store = "keyring"\n')
        status, said = self.ask()
        self.assertEqual((status, said.count("logged in with your plan.")), (0, 2), said)
        self.assertEqual({line.split("codex ")[-1].split("claude ")[-1] for line in self.started()}, {  # and never a turn
            "auth login, key: canary, no updates: ", "login, key: canary, no updates: ",  # these two the human has started
            "auth status, key: , no updates: 1", "login status, key: , no updates: 1"})  # asked as the hub would start them
        asyncio.run(Hub(self.home, None).close())  # the hub takes the home as doctor has left it

    def test_what_else_a_program_can_be(self):
        for provider in PROGRAMS:
            program = install(self, provider, self.home, LOGIN)
            folder = place(self.home, provider)[1]
            folder.mkdir(parents=True)
            (folder / "config.toml").write_text("mine")
        self.home.chmod(0o700)
        login = {provider: place(self.home, provider)[1] / "login" for provider in PROGRAMS}
        self.assertNotIn("config.toml", self.ask()[1])  # settings that are there are not written over
        for answer, words, status in (("api_key", "each call may cost money", 0), ("oauth_token", "each call may cost money", 0), ("broken", "Its own words:", 1)):
            for path in login.values():
                path.write_text(answer)
            with self.subTest(answer):
                said = self.ask()
                self.assertEqual(said[0], status)
                self.assertEqual(said[1].count(words), 2, said[1])  # the second is also what Claude says of a login that is billed by the call
        for provider, other in (("claude", "codex"), ("codex", "claude")):  # one that is ready does not make up for the other
            login[provider].unlink(missing_ok=True)
            login[other].write_text("claude.ai")
            status, said = self.ask()
            self.assertEqual((status, said.count("not logged in."), "All is well" in said), (1, 1, False))
        before = self.started()
        program.write_text(LOGIN + "\n")
        status, said = self.ask()
        self.assertEqual(status, 1)
        self.assertIn("another version, or the file has been changed", said)
        self.assertFalse([line for line in self.started()[len(before):] if str(program) in line])  # it is not started to see what it is
        with mock.patch.object(doctor.subprocess, "run", side_effect=subprocess.TimeoutExpired("x", 60)):
            self.assertIn("Its own words:", self.ask()[1])

    def test_who_is_an_administrator(self):
        for uid, groups, wanted in ((501, [20, 12, 61], False), (501, [20, 80], True), (0, [0], True)):
            me = SimpleNamespace(pw_uid=uid, pw_name="x", pw_gid=20)
            with mock.patch("pwd.getpwuid", return_value=me), mock.patch("os.getgrouplist", return_value=groups):
                self.assertIs(real_administrator(), wanted, (uid, groups))


    # ---- for the Mac app, which has no terminal to copy a command into

    def packages(self, change=None):
        """A curl that hands out packages like the real ones, and is noted with its options. They are the accepted ones until `change`."""
        self.home.mkdir(mode=0o700, exist_ok=True)
        bin_, served = self.account / "bin", self.account / "served"
        for provider, (file, _) in list(PROGRAMS.items()):
            packed = self.account / provider / "package" / file
            packed.parent.mkdir(parents=True, exist_ok=True)
            packed.write_text(LOGIN)
            packed.chmod(0o755)
            (packed.parent / "another").write_text("which the first one starts")
            served.mkdir(exist_ok=True)
            subprocess.run(["tar", "-czf", served / f"{provider}.tgz", "-C", self.account / provider, "package"], check=True)
            for known, value in ((PROGRAMS, (file, hashlib.sha256(LOGIN.encode()).hexdigest())),
                                 (doctor.PACKED, hashlib.sha256((served / f"{provider}.tgz").read_bytes()).hexdigest())):
                patched = mock.patch.dict(known, {provider: value})
                patched.start()
                self.addCleanup(patched.stop)
        bin_.mkdir()
        (bin_ / "curl").write_text(f"""#!/bin/sh
[ -e {self.account}/slow ] && {{ echo $$ > {self.account}/pid; sleep 60; }}
while [ $# -gt 1 ]; do [ "$1" = -o ] && into=$2; [ "$1 $2" = "--proto =https" ] && safe=yes; [ "$1 $2" = "-K -" ] && cat > {self.account}/told; shift; done
[ "$safe" ] && [ -z "$OFFLINE" ] || exit 6
case "$1" in *api.*/v1/models) echo "$1" >> {self.account}/asked; cat {self.account}/answer 2> /dev/null || printf '{{"data": []}}200'; exit ;; esac
case "$1" in https://*claude*) cat {served}/claude.tgz ;; https://*) cat {served}/codex.tgz ;; esac > "$into"\n""")
        (bin_ / "curl").chmod(0o755)
        (bin_ / "security").write_text(SECURITY)
        (bin_ / "security").chmod(0o755)
        patched = mock.patch.dict(os.environ, {"PATH": f"{bin_}:{os.environ['PATH']}"})
        patched.start()
        self.addCleanup(patched.stop)
        read, self.app = os.pipe()  # the app's end of the program's input
        keep = os.dup(0)
        os.dup2(read, 0), os.close(read)
        self.addCleanup(lambda: (os.dup2(keep, 0), os.close(keep), self.app is None or os.close(self.app)))

    def cancel(self, began):
        """What the human's Cancel does, or the end of the app, as soon as something is there."""
        def soon():
            while not began():
                time.sleep(0.02)
            os.close(self.app)
            self.app = None
        cancelling = threading.Thread(target=soon)
        cancelling.start()
        self.addCleanup(cancelling.join)

    def sign_in(self, provider, how):
        if how == "key":
            os.write(self.app, f" {KEY[provider]}\n".encode())  # with what was copied along
        doctor.for_the_app(self.home, "sign-in", provider, how)

    def states(self):
        said = doctor.for_the_app(self.home, "doctor", "--json")
        self.assertNotIn("canary", said)
        states = {provider: one["state"] for provider, one in json.loads(said).items()}
        self.assertEqual(json.loads((self.home / "connected").read_text()), {p: state for p, state in states.items() if state in ("plan", "paid")})  # the page goes by it
        return states

    def test_the_app_installs_and_signs_in(self):
        self.packages()
        self.assertEqual(self.states(), {"claude": "missing", "codex": "missing"})
        for provider in PROGRAMS:
            self.assertEqual(doctor.for_the_app(self.home, "install", provider), "")
            self.assertTrue((place(self.home, provider)[0].parent / "another").exists())
        self.assertEqual({path.name for path in (self.home / "programs").iterdir()}, set(PROGRAMS))  # nothing else is left
        self.assertEqual(self.states(), {"claude": "out", "codex": "out"})
        self.sign_in("claude", "key")
        self.sign_in("codex", "plan")
        self.assertEqual(self.states(), {"claude": "paid", "codex": "plan"})
        self.sign_in("claude", "plan")  # one takes the other's place
        self.sign_in("codex", "key")
        self.assertFalse((self.home / "connected").exists())  # the human can cancel the next look: nothing may still name who paid before
        self.assertEqual(self.states(), {"claude": "plan", "codex": "paid"})
        self.sign_in("codex", "plan")
        logins = [line for line in self.started() if "status" not in line]
        self.assertEqual([re.sub("^.*room/programs/", "", line) for line in logins], [f"{program}, key: , no updates: 1" for program in (
            "codex/vendor/aarch64-apple-darwin/bin/codex login", "claude/claude auth login", "codex/vendor/aarch64-apple-darwin/bin/codex login --with-api-key",
            "codex/vendor/aarch64-apple-darwin/bin/codex login")])  # no key of the human's own environment
        self.assertEqual((self.home / "profiles/codex/config.toml").read_text(), 'cli_auth_credentials_store = "keyring"\n')
        self.assertEqual(self.ask()[0], 0)
        program = place(self.home, "claude")[0]
        program.write_text("changed")
        with self.assertRaisesRegex(SystemExit, "not the version"):
            doctor.for_the_app(self.home, "sign-in", "claude", "plan")
        doctor.for_the_app(self.home, "install", "claude")
        self.assertEqual(self.states()["claude"], "plan")  # the login is not in the program's folder

    def test_where_a_key_goes(self):
        self.packages()
        for provider in PROGRAMS:
            doctor.for_the_app(self.home, "install", provider)
        settings = place(self.home, "claude")[1] / "settings.json"
        settings.parent.mkdir(parents=True)
        settings.write_text('{"model": "opus"}')
        for provider in PROGRAMS:
            self.sign_in(provider, "key")
        self.assertEqual((self.account / "given").read_text(), KEY["codex"])
        kept = json.loads(settings.read_text())
        self.assertEqual((kept.pop("model"), list(kept)), ("opus", ["apiKeyHelper"]))
        self.assertEqual(subprocess.run(kept["apiKeyHelper"], shell=True, capture_output=True, text=True).stdout, KEY["claude"] + "\n")
        for path in self.home.rglob("*"):
            self.assertFalse(path.is_file() and KEY["claude"].encode() in path.read_bytes(), path)
        self.assertNotIn("canary-made_up", (self.account / "security").read_text() + "".join(self.started()))  # nor on a command line
        (self.account / "no").touch()
        with self.assertRaisesRegex(SystemExit, "did not come to its end"):
            self.sign_in("claude", "plan")
        self.assertEqual(self.states()["claude"], "paid")  # the key still counts
        (self.account / "no").unlink()
        self.sign_in("claude", "plan")
        self.assertEqual((settings.read_text(), self.states()["claude"]), ('{\n  "model": "opus"\n}', "plan"))
        self.assertEqual(list(self.account.glob("agent-room-claude-*")), [])
        self.sign_in("claude", "key")
        settings.write_text("{}")  # as if the human had pressed Cancel in the middle of it
        self.sign_in("claude", "plan")
        self.assertEqual(list(self.account.glob("agent-room-claude-*")), [])

    def test_what_is_no_key_goes_nowhere(self):
        self.packages()
        for provider in PROGRAMS:
            doctor.for_the_app(self.home, "install", provider)
        for provider, wrong in (("claude", KEY["codex"]), ("claude", "sk-ant-oat01-0123456789012345678901"), ("claude", "sk-ant-admin01-0123456789012345678901"), ("claude", KEY["claude"] + " x"), ("claude", KEY["claude"] + '"'),
                                ("claude", "sk-ant-api03-0123"), ("claude", ""), ("codex", KEY["claude"]), ("codex", "hello"), ("codex", "sk-é" + "x" * 30), ("codex", "sk-admin-" + "x" * 30)):
            os.write(self.app, wrong.encode() + b"\n")
            with self.subTest(wrong), self.assertRaisesRegex(SystemExit, "This is not an API key"):
                doctor.for_the_app(self.home, "sign-in", provider, "key")
        self.assertFalse((self.account / "asked").exists())
        for answer, no in (('{"error": {"message": "sk-proj-***6789"}}401', "does not accept this key"), ('{"error": "must include the anthropic-workspace-id header"}400', "a single workspace")):
            (self.account / "answer").write_text(answer)
            for provider in PROGRAMS:
                with self.subTest(answer), self.assertRaisesRegex(SystemExit, no) as said:
                    self.sign_in(provider, "key")
                self.assertNotIn("6789", str(said.exception))
                self.assertIn(KEY[provider], (self.account / "told").read_text())
        self.assertEqual((self.account / "asked").read_text().split(), ["https://api.anthropic.com/v1/models", "https://api.openai.com/v1/models"] * 2)
        self.assertEqual((self.states(), (self.account / "security").exists()), ({"claude": "out", "codex": "out"}, False))
        for answer in ('{"error": "missing scopes"}403', "000"):  # no clear no
            (self.account / "answer").write_text(answer)
            self.sign_in("codex", "key")
        self.assertEqual(self.states()["codex"], "paid")
        (self.account / "locked").touch()
        with self.assertRaisesRegex(SystemExit, "could not be put into your Keychain"):
            self.sign_in("claude", "key")
        self.assertEqual(self.states()["claude"], "out")
        settings = place(self.home, "claude")[1] / "settings.json"
        for text in ("no json", "[]"):
            settings.write_text(text)
            with self.subTest(text), self.assertRaisesRegex(SystemExit, "can't read Claude Code's settings"):
                self.sign_in("claude", "key")
            self.assertEqual(settings.read_text(), text)

    def test_the_account_is_approved_for_the_human(self):
        """After Turn On in the app, whose box has named the account that it looked at. So that one it is, whatever was approved before."""
        self.packages()
        doctor.for_the_app(self.home, "install", "claude")
        hub = Hub(self.home, None, live=True)
        self.addCleanup(lambda: asyncio.run(hub.close()))
        approved = lambda provider: [tuple(row) for row in hub.db.execute(  # noqa: E731
            "SELECT p.name, p.binary_path, p.config_dir FROM profiles p JOIN provider_locks l ON l.profile_id=p.id WHERE p.provider=?", (provider,))]
        for _ in range(2):  # each time that they are turned on
            doctor.approve(hub, "claude")
            self.assertEqual((approved("claude"), approved("codex")), ([("personal", "", "")], []))
        program = str(place(self.home, "claude")[0])
        hub.add_profile("claude", "own", "/somewhere", program)
        hub.lock_provider("claude", "own")
        doctor.approve(hub, "claude")
        self.assertEqual(approved("claude"), [("personal", "", "")])
        hub.add_profile("claude", "another", "")  # the same login. An agent belongs to one of them
        hub.lock_provider("claude", "another")
        doctor.approve(hub, "claude")
        self.assertEqual(approved("claude"), [("another", "", "")])
        hub.lock_provider("claude", "own")
        with mock.patch.object(hub, "_unconfirmed", lambda provider: ["a"]), self.assertRaisesRegex(HubError, "not been confirmed stopped"):
            doctor.approve(hub, "claude")
        self.assertEqual(approved("claude"), [])  # and not the one that the box did not name
        hub.add_profile("codex", "personal", "", "/usr/local/bin/codex")
        doctor.approve(hub, "codex")
        self.assertEqual(approved("codex"), [("personal-real", "", "")])

    def test_nothing_but_the_accepted_package_is_installed(self):
        self.packages()
        doctor.for_the_app(self.home, "install", "claude")
        there = {path: path.read_bytes() for path in (self.home / "programs").rglob("*") if path.is_file()}
        for words, broken in (("not the package that Agent Room knows", mock.patch.dict(doctor.PACKED, {"claude": "0" * 64})),
                              ("download did not work", mock.patch.dict(os.environ, {"OFFLINE": "yes"})),
                              ("could not be unpacked", mock.patch.dict(doctor.PACKED, {"claude": hashlib.sha256(b"no archive").hexdigest()})),
                              ("not the version", mock.patch.dict(PROGRAMS, {"claude": ("claude", "0" * 64)}))):
            served = self.account / "served" / "claude.tgz"
            good = served.read_bytes()
            if "unpacked" in words:
                served.write_bytes(b"no archive")
            with self.subTest(words), broken, self.assertRaisesRegex(SystemExit, words):
                doctor.for_the_app(self.home, "install", "claude")
            served.write_bytes(good)
            self.assertEqual({path: path.read_bytes() for path in (self.home / "programs").rglob("*") if path.is_file()}, there)

    def test_cancel_or_the_end_of_the_app_ends_what_is_at_work(self):
        self.packages()
        slow, pid = self.account / "slow", self.account / "pid"
        slow.touch()
        self.cancel(lambda: pid.exists() and pid.read_text().strip())
        with self.assertRaisesRegex(SystemExit, "Cancelled"):
            doctor.for_the_app(self.home, "install", "claude")
        self.assertRaises(ProcessLookupError, os.kill, int(pid.read_text()), 0)
        self.assertEqual(list((self.home / "programs").iterdir()), [])

    def test_an_unanswered_question_ends_too(self):
        self.packages()
        for provider in PROGRAMS:
            doctor.for_the_app(self.home, "install", provider)
        (self.account / "slow").touch()
        self.cancel(lambda: len(self.started()) == 2)
        before = time.monotonic()
        with self.assertRaisesRegex(SystemExit, "Cancelled"):
            doctor.for_the_app(self.home, "doctor", "--json")
        self.assertLess(time.monotonic() - before, 20)

    def test_an_unanswered_login_ends_too(self):
        self.packages()
        doctor.for_the_app(self.home, "install", "claude")
        (self.account / "slow").touch()
        self.cancel(self.started)
        with self.assertRaisesRegex(SystemExit, "Cancelled"):
            doctor.for_the_app(self.home, "sign-in", "claude", "plan")
        (self.account / "slow").unlink()
        self.assertEqual(doctor._look(self.home, "claude")[0], "out")

    def test_codex_keeps_no_login_in_a_plain_file(self):
        self.packages()
        doctor.for_the_app(self.home, "install", "codex")
        settings = place(self.home, "codex")[1] / "config.toml"
        settings.parent.mkdir(parents=True)
        for text in ("mine = 1\n", 'cli_auth_credentials_store = "file"\n', '[x]\ncli_auth_credentials_store = "keyring"\n', "no toml"):
            settings.write_text(text)
            with self.subTest(text), self.assertRaisesRegex(SystemExit, "Write this into"):
                doctor.for_the_app(self.home, "sign-in", "codex", "plan")
            self.assertEqual(settings.read_text(), text)
        self.assertEqual(self.started(), [])
        settings.write_text('mine = 1\ncli_auth_credentials_store = "keyring"  # as told\n')
        doctor.for_the_app(self.home, "sign-in", "codex", "plan")
        self.assertEqual(self.states()["codex"], "plan")

    def test_an_administrator_is_told_what_works_there(self):
        self.packages()
        with mock.patch.object(doctor, "administrator", lambda: True):
            self.assertIn("work only with\nTurbo", self.ask()[1])
            doctor.for_the_app(self.home, "install", "claude")
            self.assertEqual(self.states(), {"claude": "out", "codex": "missing"})


real_administrator = doctor.administrator

PROGRAM = """import runpy, sys
from agent_room import doctor
doctor.administrator = lambda: {administrator}
sys.argv = ["agent_room", *sys.argv[1:]]
runpy.run_module("agent_room", run_name="__main__")"""


class Started(UiCase):
    """The program itself, as the human starts it."""

    async def begin(self, *args, administrator=False):
        home = Path(self.dir) / "home-of-its-own"
        return home, await asyncio.create_subprocess_exec(
            sys.executable, "-c", PROGRAM.format(administrator=administrator), *args, env={**os.environ, "AGENT_ROOM_HOME": str(home)},
            stdin=asyncio.subprocess.PIPE if "--app" in args else asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)

    async def test_the_switch_counts_for_one_run_and_the_page_says_so(self):
        for args, terminal, page_says, help_says in (
                (["--app", "--live"], "with an API key every call costs money", "With an API key every call costs money.", "Leave this and the settings directory empty"),
                (["--live"], "are ON until you quit", "The real Claude Code and Codex are on.", "Leave this and the settings directory empty"),
                ([], "Only simulated agents can start", "Only simulated agents can start. Live ones are off.", "The full path of a simulated CLI")):
            with self.subTest(args):  # the same home both times: nothing of the switch is kept
                _, program = await self.begin(*args)
                try:
                    said = ""
                    while not (found := re.search(r"http://127\.0\.0\.1:\d+/ui/\S+", said)):
                        line = await asyncio.wait_for(program.stdout.readline(), 20)
                        self.assertTrue(line, said)
                        said += line.decode()
                    self.assertIn(terminal, said)
                    page = await (await self.browser.new_context()).new_page()
                    await page.goto(found[0])
                    await expect(page.locator("#simulated")).to_contain_text(page_says)
                    await expect(page.locator("#binary-help")).to_contain_text(help_says)
                finally:
                    program.send_signal(signal.SIGINT)
                    await asyncio.wait_for(program.communicate(), 20)
                self.assertEqual(program.returncode, 0)

    async def test_a_wrong_word_gets_no_hub(self):
        for args in (["install", "antigravity"], ["sign-in", "codex", "paste"], ["--Live"], ["--live", "doctor"], ["--live", "claude"], ["--app", "claude"], ["--app", "--live", "antigravity"]):
            with self.subTest(args):
                home, program = await self.begin(*args)
                out, _ = await asyncio.wait_for(program.communicate(), 20)
                self.assertIn("Usage", out.decode())
                self.assertNotEqual(program.returncode, 0)
                self.assertFalse(home.exists())

    async def test_the_app_names_the_accounts_and_an_administrator_has_only_turbo(self):
        for administrator in (True, False):
            with self.subTest(administrator):
                home, program = await self.begin("--app", "--live", "claude", "codex", administrator=administrator)
                try:
                    said = ""
                    while not (found := re.search(r"http://127\.0\.0\.1:\d+/ui/\S+", said)):
                        line = await asyncio.wait_for(program.stdout.readline(), 20)
                        self.assertTrue(line, said)
                        said += line.decode()
                    self.assertEqual("This account administers this Mac" in said, administrator)
                    page = await (await self.browser.new_context()).new_page()
                    await page.goto(found[0])
                    await page.get_by_role("button", name="Accounts", exact=True).first.click()
                    await expect(page.locator("#profiles .approved:visible")).to_have_count(2)
                    self.assertEqual(await page.evaluate("state.only_turbo"), administrator)
                    await expect(page.locator("#connect")).to_be_hidden()  # that is for the app
                finally:
                    program.send_signal(signal.SIGINT)
                    await asyncio.wait_for(program.communicate(), 20)


class GoesOn(UiCase):
    """A command that cannot be ended: the page says so, and it stays there."""

    async def test_the_page_says_what_may_still_run(self):
        real, command = os.kill, "touch begun; sleep 10; true"
        begun = Path(self.hub._project(self.room)[0]) / "begun"

        def kill(number, sig):
            if sig in (signal.SIGSTOP, signal.SIGKILL):
                raise PermissionError(1, "not yours")
            real(number, sig)

        steps = {"claude": turn("claude", {"use": ["Bash", {"command": command}]}), "codex": [*turn("codex")[:2], *runs(command), {"wait": "eof"}]}
        for name, provider, button, word in (("ann", "claude", "Interrupt", "Idle"), ("cody", "codex", "Stop", "Stopped")):
            with self.subTest(provider, button=button):
                agent_id = await self.launch(name, provider, *steps[provider])
                await self.write("Go.", name)
                await self.press(self.page.get_by_role("listitem", name=re.compile(f"^Request [0-9]+ from {name}")), "Allow")
                await until(begun.exists)
                begun.unlink()
                self.script(agent_id)  # of Claude's next launch
                box, warning = self.agent_box(name), re.compile(rf"A command that {name} started may still be running on this computer: .*sleep \(process [0-9]+\)\.")
                with mock.patch("os.kill", kill), mock.patch.object(Child, "ENDS", 0.3, create=True):
                    await self.control(name, button)
                    await expect(box.locator(".error")).to_have_text(warning)
                await expect(box.locator(".state")).to_have_text(word)
                await expect(box.locator(".error")).to_have_text(warning)  # also when the agent has become what it is now
                await self.page.reload()
                await expect(self.page.locator("#messages").get_by_text(warning)).to_be_visible()

    async def test_nothing_is_said_if_nothing_is_left(self):
        for name, provider in (("ann", "claude"), ("cody", "codex")):
            await self.launch(name, provider)
            await self.control(name, "Stop")
            await expect(self.agent_box(name).locator(".state")).to_have_text("Stopped")
            await expect(self.agent_box(name).locator(".error")).to_have_text("")
        self.assertEqual(self.q("SELECT body FROM messages"), [])


if __name__ == "__main__":
    unittest.main()
