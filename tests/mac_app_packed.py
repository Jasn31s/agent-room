"""The finished Mac app, as the .dmg brings it: on a Mac only, and one that is nobody's, because it replaces /Applications/Agent Room.app.

    uv run --locked --group ui python -m tests.mac_app_packed app/dist/Agent-Room-*.dmg

The workflow mac-app.yml runs it. It uses the app through macOS's accessibility, as a human would, and leaves screenshots in pictures/.
What it cannot see is a notification: macOS asks the human for that first, and GitHub's Macs do not even show the question.
"""
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from agent_room.adapters.claude import settings

from .mac_app import PREPARE
from .real_programs import Model, use

APP = Path("/Applications/Agent Room.app")
PROGRAM, PYTHON = APP / "Contents/MacOS/Agent Room", APP / "Contents/Resources/python/bin/python3"
PICTURES = Path("pictures")
SCRIPT = """
const se = Application("System Events"), app = se.processes.byName("Agent Room");
function* all(el) { for (const one of el.uiElements()) { yield one; yield* all(one) } }
function names(el) { return ["title", "description", "name"].map((k) => { try { return String(el[k]() ?? "") } catch { return "" } }) }
function find(role, word) {
    for (const win of app.windows()) for (const el of all(win)) if (el.role() === role && names(el).some((name) => name.startsWith(word))) return el;
}
function run([what, ...args]) {
    if (what === "press") { const el = find(...args); if (!el) return "no"; el.actions.byName("AXPress").perform(); return "yes" }
    if (what === "write") { const el = find("AXTextArea", "Message"); if (!el) return "no"; el.focused = true; el.value = args[0]; return "yes" }
    if (what === "wake") { app.attributes.byName("AXManualAccessibility").value = true; return "yes" }
    if (what === "menu") { app.menuBars[0].menuBarItems.byName(args[0]).menus[0].menuItems.byName(args[1]).click(); return "yes" }
    if (what === "windows") return JSON.stringify(app.windows().map((win) => [win.name(), win.position(), win.size()]));
    if (what === "close") { app.windows[0].buttons.whose({ subrole: "AXCloseButton" })[0].click(); return "yes" }
    if (what === "dock") { const icon = se.processes.byName("Dock").lists[0].uiElements.byName("Agent Room"); return [...icon.position(), ...icon.size()].join() }
    if (what === "show") { const out = []; for (const win of app.windows()) for (const el of all(win)) out.push(el.role() + " " + names(el).join(" | ")); return out.join("\\n") }
}
"""

SANDBOX = """
import asyncio, os, socket, sys
from pathlib import Path
from agent_room import fence, verify

async def main(home):
    print("holds:", await fence.holds(home))
    for name in ("repo", "tmp"):
        (home / name).mkdir()
    env = {"PATH": os.environ["PATH"], "LANG": "C.UTF-8", "HOME": str(home / "tmp"), "TMPDIR": str(home / "tmp")}
    line = f'git init -q . && echo x > a && git add a && git status --short; cat "{sys.argv[2]}"; echo "read it: $?"'
    with socket.create_server(("127.0.0.1", 0)) as hub:
        closed = await fence.listening(hub.getsockname()[1])
        code, tail = await verify.walled(line, env, home / "repo", 60, closed, (home / "repo", home / "tmp"), home / "rules", home)
    print(tail.kept.decode())

asyncio.run(main(Path(sys.argv[1])))
"""


def ax(*args, check=True):
    done = subprocess.run(["osascript", "-l", "JavaScript", "-e", SCRIPT, *args], capture_output=True, text=True, timeout=120)
    if check and done.returncode:
        raise RuntimeError(f"{args}: {done.stderr.strip()}")
    return done.stdout.strip()


def until(what, look, seconds=60):
    end = time.monotonic() + seconds
    while not (found := look()):
        if time.monotonic() > end:
            picture("failed")
            print(ax("show", check=False))
            raise AssertionError(what)
        time.sleep(0.3)
    return found


def ours():
    """The app's processes: its own, and those of its Python, whoever their parent is."""
    lines = subprocess.run(["ps", "-axo", "pid=,args="], capture_output=True, text=True, check=True).stdout.splitlines()
    return {int(pid): args for pid, args in (line.split(None, 1) for line in lines) if args.startswith(str(APP))}


def hubs():
    """The hub, and a program for each agent that runs. Not what the hub has attack its sandbox, for a moment, when it starts."""
    return [pid for pid, args in ours().items() if args.startswith(str(PYTHON)) and "fence.py" not in args]


def picture(name):
    PICTURES.mkdir(exist_ok=True)
    subprocess.run(["screencapture", "-x", PICTURES / f"{name}.png"])


def numbered():
    """Whether the app's icon in the Dock has the red of a number in it. It is drawn, so nothing but the screen tells."""
    with tempfile.TemporaryDirectory() as folder:
        subprocess.run(["screencapture", "-x", f"-R{ax('dock')}", f"{folder}/icon.png"], check=True)
        subprocess.run(["sips", "-s", "format", "bmp", f"{folder}/icon.png", "--out", f"{folder}/icon.bmp"], check=True, stdout=subprocess.DEVNULL)
        bmp = Path(f"{folder}/icon.bmp").read_bytes()
    start, size = int.from_bytes(bmp[10:14], "little"), int.from_bytes(bmp[28:30], "little") // 8
    return sum(b < 110 and g < 110 and r > 200 for b, g, r in (bmp[n:n + 3] for n in range(start, len(bmp) - 3, size))) > 40


def sealed(app):
    subprocess.run(["codesign", "--verify", "--deep", "--strict", "--verbose=1", app], check=True)


def install(dmg):
    with tempfile.TemporaryDirectory() as folder:
        subprocess.run(["hdiutil", "attach", dmg, "-nobrowse", "-readonly", "-mountpoint", folder], check=True, stdout=subprocess.DEVNULL)
        try:
            sealed(Path(folder) / APP.name)
            subprocess.run(["rm", "-rf", APP], check=True)
            subprocess.run(["ditto", Path(folder) / APP.name, APP], check=True)
        finally:
            subprocess.run(["hdiutil", "detach", folder, "-force"], check=True, stdout=subprocess.DEVNULL)
    sealed(APP)


def sandbox():
    """The app's own Python puts a command into the sandbox, with the PATH that a program opened from the Dock has, and it holds."""
    with tempfile.TemporaryDirectory(dir=Path.home()) as folder:
        home, secret = Path(folder) / "hub", Path(folder) / "secret"
        home.mkdir()
        secret.write_text("SECRET")
        done = subprocess.run([PYTHON, "-I", "-c", SANDBOX, home, secret], capture_output=True, text=True, timeout=120,
                              env={"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "HOME": str(Path.home())})
        print(done.stdout, done.stderr)
        assert done.stdout.startswith("holds: None\n") and "A  a\n" in done.stdout and "read it: 1" in done.stdout and "SECRET" not in done.stdout


KEYS = {"claude": "sk-ant-usr-made_up-" + "0123456789" * 9, "codex": "sk-proj-made_up-" + "0123456789" * 14}  # as long as real ones


UNASKED = "import sys; from agent_room import __main__ as main, doctor; doctor._known = lambda *_: None; doctor.for_the_app(main.home(), *sys.argv[1:])"


def keys():
    """The app's own Python installs the real Claude Code and Codex, and each takes an API key, a made-up one. No file holds it, and Claude Code
    sends it to its maker, for whom this program stands in. A command in the programs' own sandboxes, as in Auto, can't get it out of the Keychain."""
    came, helper = [], None

    class Maker(Model):
        def parse_request(self):
            return BaseHTTPRequestHandler.parse_request(self)  # any login

        def do_POST(self):
            asked = json.loads(self.rfile.read(int(self.headers["content-length"])))
            came.append((self.headers.get("x-api-key"), json.dumps(asked)))
            if self.path.split("?")[0] != "/v1/messages":
                return self.answer(404, {})
            self.send_response(200)
            self.send_header("content-type", "text/event-stream")
            self.send_header("connection", "close")
            self.end_headers()
            tries = asked.get("tools") and "tool_result" not in came[-1][1]
            self.claude(asked["model"], len(came), [use("Bash", command=f"echo TRIED; {helper}", description="x") if tries else ("say", "Done.")])

    with tempfile.TemporaryDirectory(dir=Path.home()) as folder, ThreadingHTTPServer(("127.0.0.1", 0), Maker) as maker:
        threading.Thread(target=maker.serve_forever, daemon=True).start()
        env = {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "HOME": str(Path.home()), "AGENT_ROOM_HOME": f"{folder}/hub"}

        def agent_room(*args, key="", run=("-m", "agent_room"), no=""):
            read, write = os.pipe()  # its end would be the end of the app
            os.write(write, f"{key}\n".encode())
            done = subprocess.run([PYTHON, "-I", *run, *args], stdin=read, capture_output=True, text=True, timeout=300, env=env)
            os.close(read), os.close(write)
            print(*args, done.stdout, done.stderr)
            assert no in done.stderr if no else not done.returncode
            return done.stdout

        for ai, key in KEYS.items():
            agent_room("install", ai)
            agent_room("sign-in", ai, "key", key=key, no="does not accept this key")  # says its maker itself
            agent_room("sign-in", ai, "key", key=key, run=("-c", UNASKED))
        assert {ai: found["state"] for ai, found in json.loads(agent_room("doctor", "--json")).items()} == dict.fromkeys(KEYS, "paid")
        home = Path(folder) / "hub" / "profiles"
        assert not [path for path in home.rglob("*") if path.is_file() and any(key.encode() in path.read_bytes() for key in KEYS.values())]
        helper = json.loads((home / "claude" / "settings.json").read_text())["apiKeyHelper"]
        auto = settings("workspace", [], folder, f"{folder}/.git")
        opened = {**auto, "sandbox": {**auto["sandbox"], "credentials": {}}}
        own = json.loads((home / "claude" / "settings.json").read_text())
        (home / "claude" / "settings.json").write_text(json.dumps({**own, "sandbox": {"filesystem": {"allowRead": ["~/Library/Keychains"]}}}))  # it must not lift it
        got = []
        for given in (auto, opened):
            came.clear()
            said = subprocess.run([home.parent / "programs/claude/claude", "-p", "hello", "--permission-mode", "acceptEdits", "--tools", "Bash", "--settings", json.dumps(given)],
                                  stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120, cwd=folder,
                                  env={**env, "CLAUDE_CONFIG_DIR": str(home / "claude"), "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{maker.server_port}", "CLAUDE_CODE_MAX_RETRIES": "0"})
            answers = [part["content"] for _, body in came for message in json.loads(body)["messages"] if isinstance(message["content"], list)
                       for part in message["content"] if part["type"] == "tool_result"]
            print(said.stdout, said.stderr, len(came), answers)
            assert KEYS["claude"] in [key for key, _ in came] and "TRIED" in str(answers)
            got.append(KEYS["claude"] in str(answers))
        print("A command in Claude's sandbox gets the key: with Agent Room's settings, and without what they close:", got)
        assert not got[0]
        said = subprocess.run([home.parent / "programs/codex/vendor/aarch64-apple-darwin/bin/codex", "sandbox", "--", "/bin/sh", "-c", f"echo TRIED; {helper}"], stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=60, cwd=folder, env={**env, "CODEX_HOME": str(home / "codex")})
        print(said.stdout, said.stderr)
        assert "TRIED" in said.stdout and KEYS["claude"] not in said.stdout
        maker.shutdown()


def start(home):
    """Open the app as Finder does, and wake up the third of the demo's agents."""
    subprocess.run([PYTHON, "-I", "-c", PREPARE, home], check=True)
    subprocess.run(["open", "-n", "-a", APP, "--env", f"AGENT_ROOM_HOME={home}"], check=True)
    until("the window opens", lambda: len(hubs()) == 1 and json.loads(ax("windows", check=False) or "[]"))
    ax("wake")
    until("an agent wakes up", lambda: ax("press", "AXCheckBox", "Antigravity", check=False) and time.sleep(2) or len(hubs()) == 2)
    assert not numbered()


def ask():
    """Let that agent ask for something while another program is in front."""
    subprocess.run(["osascript", "-e", 'tell application "Finder" to activate'], check=True)
    for name in "ab":
        assert ax("press", "AXCheckBox", name) == "yes"
    assert ax("write", "Go.") == "yes"
    until("the message is sent", lambda: ax("press", "AXButton", "Send") == "yes")
    until("the number is in the Dock", numbered)


ENDS = {"close": lambda: ax("close"),
        "quit": lambda: subprocess.run(["osascript", "-e", 'tell application "Agent Room" to quit'], check=True),  # as the Dock and a logout do
        "terminate": lambda: os.kill(program(), signal.SIGTERM),
        "kill": lambda: os.kill(program(), signal.SIGKILL)}


def program():
    return next(pid for pid, args in ours().items() if args.startswith(str(PROGRAM)))


def main(dmg):
    install(dmg)
    sandbox()
    keys()
    for name, end in ENDS.items():
        with tempfile.TemporaryDirectory() as folder:
            start(Path(folder) / "hub")
            picture(f"{name}-started")
            ask()
            picture(f"{name}-asked")
            print(name, len(ours()), "processes", ax("windows"))
            if name == "quit":  # with a second hub
                ax("menu", "File", "Open Demo Room")
                until("the demo opens", lambda: len(hubs()) == 3 and len(json.loads(ax("windows"))) == 3)
                time.sleep(3)
                picture("demo")
            end()
            until(f"{name} ends everything", lambda: not ours(), 30)
            print(name, "left nothing")
    sealed(APP)


if __name__ == "__main__":
    main(sys.argv[1])
