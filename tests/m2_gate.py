"""M2 step 1: the live-connection gate (M2_PLAN.md, AC-1 and AC-2).

    uv run --locked python -m unittest -v tests.m2_gate

No vendor binary may be launched, and a CLI's environment is exactly the allowlist.
"""
import asyncio
import contextlib
import os
import stat
import sys
import tempfile
from pathlib import Path
from unittest import mock

from agent_room.adapters import FAKES, LiveProvidersDisabled, adapter_for, child_env, loopback, simulated
from agent_room.hub import Hub, HubError

from .m2_util import M2Case
from .util import HubCase

SECRETS = {"OPENAI_API_KEY": "sk-proj-canary", "ANTHROPIC_API_KEY": "sk-ant-canary", "GEMINI_API_KEY": "canary",
           "GITHUB_TOKEN": "ghp_canary", "AGENT_ROOM_TOKEN_EXTRA": "canary", "HTTPS_PROXY": "http://proxy.invalid:1",
           "HTTP_PROXY": "http://proxy.invalid:1", "ALL_PROXY": "http://proxy.invalid:1", "NO_PROXY": "*",
           "PYTHONPATH": "/canary", "LD_PRELOAD": "/canary.so", "CLAUDE_CONFIG_DIR": "/real/claude",
           "CODEX_HOME": "/real/codex"}


class Gate(HubCase):
    """Every profile that could reach a vendor binary is refused before any process exists."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.bin = Path(tempfile.mkdtemp(dir=self.dir))
        self.ran = Path(self.dir) / "vendor-binary-ran"
        for name in ("claude", "codex", "agy"):  # stand-ins for the vendor binaries; running one leaves a mark
            canary = self.bin / name
            canary.write_text(f"#!/bin/sh\ntouch {self.ran}\n")
            canary.chmod(stat.S_IRWXU)
        self.hub.adapter_factory = adapter_for
        self.hub.base_url = "http://127.0.0.1:9"  # a loopback URL: only the gate may stop these launches
        self.spawned = []
        real_exec = asyncio.create_subprocess_exec

        async def recording(*args, **kwargs):
            self.spawned.append(args)
            return await real_exec(*args, **kwargs)

        patcher = mock.patch("asyncio.create_subprocess_exec", recording)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.hub.add_profile("antigravity", "main")
        self.hub.lock_provider("antigravity", "main")

    async def refused(self, provider, binary_path):
        self.n = getattr(self, "n", 0) + 1
        name = profile = f"g{self.n}"
        if provider == "antigravity":  # one stored profile only (§6): point the locked one at the path
            self.hub.db.execute("UPDATE profiles SET binary_path=? WHERE provider='antigravity'", (binary_path,))
            self.hub.db.commit()
            profile = "main"
        else:
            self.hub.add_profile(provider, profile, binary_path=binary_path)
            self.hub.lock_provider(provider, profile)
        agent_id, _ = self.hub.create_agent(self.room, name, provider, profile)
        with self.assertRaisesRegex(HubError, r"failed to start \(LiveProvidersDisabled\)"):
            await self.hub.start_agent(agent_id)
        self.assertEqual(self.spawned, [], binary_path)
        self.assertFalse(self.ran.exists(), binary_path)
        self.assertEqual(self.state(agent_id), "stopped")
        self.assertEqual(self.hub.launches, {})

    async def test_vendor_binary_names_are_refused(self):
        for provider, name in (("claude", "claude"), ("codex", "codex"), ("antigravity", "agy")):
            with mock.patch.dict(os.environ, {"PATH": f"{self.bin}:{os.environ['PATH']}"}):
                await self.refused(provider, name)

    async def test_any_name_looked_up_on_path_is_refused(self):
        for name in ("python3", "sh", "fake_claude.py", "tests/fakes/fake_claude.py", "./fake_codex.py", ""):
            await self.refused("claude", name)
        with contextlib.chdir(FAKES):  # a relative name is refused even where it would find a simulated CLI
            for name in ("fake_claude.py", "./fake_codex.py", "../fakes/fake_acp.py"):
                await self.refused("codex", name)

    async def test_absolute_paths_outside_the_fakes_are_refused(self):
        for path in (str(self.bin / "claude"), str(self.bin / "codex"), str(self.bin / "agy"), sys.executable,
                     "/bin/sh", str(FAKES), str(FAKES) + "-elsewhere/fake_claude.py", str(FAKES / "missing.py")):
            await self.refused("codex", path)

    async def test_a_symlink_out_of_the_fakes_is_refused(self):
        link = Path(tempfile.mktemp(dir=FAKES, suffix=".py"))
        link.symlink_to(self.bin / "claude")
        self.addCleanup(link.unlink)
        await self.refused("claude", str(link))
        dirlink = Path(tempfile.mktemp(dir=FAKES))
        dirlink.symlink_to(self.bin, target_is_directory=True)
        self.addCleanup(dirlink.unlink)
        await self.refused("codex", str(dirlink / "codex"))

    async def test_a_dotdot_path_that_escapes_the_fakes_is_refused(self):
        rel = os.path.relpath(self.bin / "agy", FAKES)
        await self.refused("antigravity", str(FAKES / rel))
        await self.refused("claude", str(FAKES / ".." / "fakes" / ".." / ".." / "agent_room" / "hub.py"))

    async def test_a_profile_without_a_binary_is_refused(self):
        agent_id = await self.agent("plain", start=False)  # HubCase's profiles name no binary
        with self.assertRaisesRegex(HubError, r"LiveProvidersDisabled"):
            await self.hub.start_agent(agent_id)
        self.assertEqual(self.spawned, [])

    def test_the_simulated_clis_resolve_inside_the_fakes(self):
        for name in ("fake_claude.py", "fake_codex.py", "fake_acp.py"):
            path = FAKES / name
            if path.exists():  # the fakes land in step 4
                self.assertEqual(simulated(str(FAKES / "." / name)), str(path))
                self.assertEqual(simulated(str(FAKES / ".." / "fakes" / name)), str(path))
        for bad in (None, 3, b"/x", str(FAKES / "fake_claude.py") + "\0"):
            with self.assertRaises(LiveProvidersDisabled):
                simulated(bad)

    def test_only_loopback_urls_are_passed(self):
        loopback("http://127.0.0.1:8765")
        for url in ("http://localhost:8765", "https://127.0.0.1:8765", "http://127.0.0.1:8765/x", "http://10.0.0.1:1",
                    "http://127.0.0.1.evil.example:1", "", None, "http://[::1]:1"):
            with self.assertRaises(LiveProvidersDisabled, msg=url):
                loopback(url)


NO_HOOKS = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.hooksPath", "GIT_CONFIG_VALUE_0": "/dev/null"}  # for the agent's git


class Environment(HubCase):
    """AC-2: the environment a CLI gets is exactly the allowlist, whatever the hub's own holds."""

    def expected(self, provider, run, config_dir):
        env = {"PATH": os.environ["PATH"], "HOME": str(run / "home"), "AGENT_ROOM_TOKEN": "aroom_t", **NO_HOOKS}
        var = {"claude": "CLAUDE_CONFIG_DIR", "codex": "CODEX_HOME"}.get(provider)
        return env | ({var: config_dir or str(run / "config")} if var else {})

    async def test_child_env_is_exactly_the_allowlist(self):
        run = Path(self.dir) / "run" / "1"
        with mock.patch.dict(os.environ, SECRETS):
            for provider in ("claude", "codex", "antigravity"):
                for config_dir in ("", "/scratch/profile"):
                    env = child_env(provider, run, config_dir, "aroom_t")
                    self.assertEqual(env, self.expected(provider, run, config_dir), (provider, config_dir))
                    probe = await asyncio.create_subprocess_exec(
                        sys.executable, "-c", "import sys; sys.stdout.write(open('/proc/self/environ').read())",
                        env=env, stdout=asyncio.subprocess.PIPE)
                    seen = dict(item.split("=", 1) for item in (await probe.communicate())[0].decode().split("\0") if item)
                    self.assertEqual(seen, env)  # what the process starts with, before Python adds anything

    def test_adapter_for_makes_a_private_scratch_home(self):
        hub = self.hub
        hub.add_profile("codex", "sim", binary_path=str(FAKES / "fake_codex.py"))
        if not (FAKES / "fake_codex.py").exists():
            self.skipTest("the Codex fake lands in step 4")
        hub.lock_provider("codex", "sim")
        agent_id, _ = hub.create_agent(self.room, "c", "codex", "sim")
        adapter = adapter_for(hub, hub.agent(agent_id))
        for sub in ("home", "config"):
            mode = (hub.home / "run" / str(agent_id) / sub).stat().st_mode
            self.assertEqual(stat.S_IMODE(mode), 0o700)
        self.assertEqual(adapter.binary, str(FAKES / "fake_codex.py"))


class AdapterEnvironment(M2Case):
    """AC-2 through the real adapters: what each simulated CLI found in its environment when it started."""

    async def test_each_cli_starts_with_exactly_the_allowlist(self):
        with mock.patch.dict(os.environ, SECRETS):
            for n, provider in enumerate(("claude", "codex", "antigravity")):
                agent_id = await self.launch(f"e{n}", provider)
                run = self.hub.home / "run" / str(agent_id)
                env = {"PATH": os.environ["PATH"], "HOME": str(run / "home"), "AGENT_ROOM_TOKEN": "*", **NO_HOOKS}
                var = {"claude": "CLAUDE_CONFIG_DIR", "codex": "CODEX_HOME"}.get(provider)
                if var:
                    env[var] = str(Path(self.dir) / f"config-{provider}")  # the profile's directory
                seen = self.report(agent_id)["env"]
                self.assertTrue(seen.pop("AGENT_ROOM_TOKEN").startswith("aroom_"))
                env.pop("AGENT_ROOM_TOKEN")
                self.assertEqual(seen, env, provider)
                self.assertEqual(self.report(agent_id)["failures"], [])
                await self.hub.stop_agent(agent_id)


if __name__ == "__main__":
    import unittest
    unittest.main()
