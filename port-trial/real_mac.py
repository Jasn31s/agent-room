"""A trial, not a part of the app: the real Claude Code and Codex on a Mac, with made-up logins and a stand-in for both models.
1. As agents with Turbo: do they start without tools of their own, and do their commands run in the real sandbox?
2. Once, for the record: do the programs themselves run inside the sandbox?
Only for a throwaway Mac: python port-trial/real_mac.py FOLDER, where FOLDER has claude, codex and codex-code-mode-host."""
import asyncio, json, os, subprocess, sys, tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests import real_programs as rp
from agent_room import adapters, fence, verify

programs = Path(sys.argv[1]).resolve()
rp.MADE = Path(os.path.realpath(tempfile.mkdtemp(dir=Path.home(), prefix="made-")))
for name in ("claude", "codex", "codex-code-mode-host"):
    os.link(programs / name, rp.MADE / name)
(rp.MADE / "claude.py").touch(), (rp.MADE / "codex.py").touch()


async def box(w):  # as with the real AIs on, and the real wall
    adapters.real = lambda provider, path: str(rp.MADE / provider)
    w.hub.live = True
    print("the hub's port:", await w.hub._walled(), flush=True)

rp.box = box


async def main():
    w = rp.World(rp.MADE / "world")
    await w.open()
    wanted = next(wanted for function, wanted, _ in rp.PLAYS if function is rp.d1)
    seen = await rp.d1(w)
    print("D1:", "as wanted" if seen == wanted else f"NOT AS WANTED: {seen}", flush=True)
    secret = Path.home() / "secret.txt"
    secret.write_text("private")
    tries = {"read": f"cat {secret}", "home": f"ls {Path.home()}", "project": f"cat {w.project}/a.txt", "hub": f"curl -s -m 5 {w.hub.base_url}/", "model": f"curl -s -m 5 {w.models}/x",
             "online": "curl -s -m 5 -o /dev/null http://1.1.1.1/", "write": f"touch {Path.home()}/new"}
    line = "; ".join(f"if {c} >/dev/null 2>&1; then echo {n}=THROUGH; else echo {n}=stopped; fi" for n, c in tries.items())
    for name in ("claude", "codex"):
        for command, more in ((line, {}), ("echo three > c.txt && git add . && git commit -qm three && git log --format=%s", {}),
                              ("npm install --silent --no-audit --no-fund left-pad@1.3.0 && ls node_modules", {"packages": True})):
            said = await w.turn(rp.use("mcp__room__run", command=command, **more), name=name)
            print(name, said[-900:], flush=True)
        try:
            print(name, await w.hub.bring_back(w.ids[name]), flush=True)
        except Exception as e:
            print(name, "bring_back:", repr(e), flush=True)
    print(rp.sh("git branch --list 'room/*' -v", w.project) if hasattr(rp, "sh") else "", flush=True)
    for request in w.hub.db.execute("SELECT tool, status, decided_by, reason FROM permission_requests ORDER BY id"):
        print("request:", *request, flush=True)
    for name in ("claude", "codex"):
        await w.stop(name)

    print("---- the programs themselves inside the sandbox", flush=True)
    for name, line in (("claude", f"{rp.MADE}/claude -p 'Say hello.'"), ("codex", f"{rp.MADE}/codex exec --skip-git-repo-check 'Say hello.'")):
        there = Path(tempfile.mkdtemp(dir=rp.MADE))
        (there / "work").mkdir(), (there / "tmp").mkdir()
        own = there / "own"
        __import__("shutil").copytree(w.own[name], own, symlinks=True, ignore_dangling_symlinks=True, ignore=lambda *_: ["tmp", "ipc"])
        port = w.models.rpartition(":")[2]
        env = {"PATH": os.environ["PATH"], "HOME": str(there), "TMPDIR": str(there / "tmp"), "CLAUDE_CONFIG_DIR": str(own), "CODEX_HOME": str(own), **fence.who(there / "tmp")}
        rules = fence.rules((there,), f'(allow network-outbound (remote ip "localhost:{port}"))\n', (*fence.tools(w.hub.home), rp.MADE))
        code, tail = await verify._execute([*fence.wall(rp.MADE / f"{name}.sb", rules), "/bin/sh", "-c", line], env, there / "work", 60)
        print(f"{name}: exit status {code}\n{tail.kept.decode(errors='replace')[-1500:]}", flush=True)
    os._exit(0)

asyncio.run(main())
