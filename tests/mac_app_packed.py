"""The finished Mac app, as the .dmg brings it: on a Mac only, and one that is nobody's, because it replaces /Applications/Agent Room.app.

    uv run --locked --group ui python -m tests.mac_app_packed app/dist/Agent-Room-0.1.0.dmg

The workflow mac-app.yml runs it. It uses the app through macOS's accessibility, as a human would, and leaves screenshots in pictures/.
What it cannot see is whether a notification appears: macOS asks the human for that first.
"""
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from .mac_app import PREPARE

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
    if (what === "badge") return String(se.processes.byName("Dock").lists[0].uiElements.byName(args[0]).attributes.byName("AXStatusLabel").value() ?? "");
    if (what === "center") { const out = []; for (const p of se.processes.whose({ name: { _contains: "otification" } })()) for (const win of p.windows()) for (const el of all(win)) out.push(p.name() + " " + el.role() + " " + names(el).join(" | ") + " " + el.actions().map((a) => a.name()).join(",")); return out.join("\\n") }
    if (what === "show") { const out = []; for (const win of app.windows()) for (const el of all(win)) out.push(el.role() + " " + names(el).join(" | ")); return out.join("\\n") }
}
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
    return [pid for pid, args in ours().items() if args.startswith(str(PYTHON))]


def picture(name):
    PICTURES.mkdir(exist_ok=True)
    subprocess.run(["screencapture", "-x", PICTURES / f"{name}.png"])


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


def start(home, **env):
    """Open the app as Finder does, and wake up the third of the demo's agents."""
    subprocess.run([PYTHON, "-I", "-c", PREPARE, home], check=True)
    said = home.with_name("said")
    env = {"AGENT_ROOM_HOME": home, "ELECTRON_DEBUG_NOTIFICATIONS": "1", "ELECTRON_ENABLE_LOGGING": "1"}
    subprocess.run(["open", "-n", "-a", APP, "--stderr", said, *(word for name, value in env.items() for word in ("--env", f"{name}={value}"))], check=True)
    until("the window opens", lambda: len(hubs()) == 1 and json.loads(ax("windows", check=False) or "[]"))
    ax("wake")
    until("an agent wakes up", lambda: ax("press", "AXCheckBox", "Antigravity", check=False) and time.sleep(2) or len(hubs()) == 2)
    return said


def ask():
    """Let that agent ask for something while another program is in front."""
    subprocess.run(["osascript", "-e", 'tell application "Finder" to activate'], check=True)
    for name in "ab":
        assert ax("press", "AXCheckBox", name) == "yes"
    assert ax("write", "Go.") == "yes"
    until("the message is sent", lambda: ax("press", "AXButton", "Send") == "yes")
    until("the request is there", lambda: json.loads(ax("windows"))[0][0] == "(1) Agent Room")
    time.sleep(3)
    print("BADGE", repr(ax("badge", "Agent Room", check=False)), ax("center", check=False))


ENDS = {"close": lambda: ax("close"),
        "quit": lambda: subprocess.run(["osascript", "-e", 'tell application "Agent Room" to quit'], check=True),  # as the Dock and a logout do
        "terminate": lambda: os.kill(program(), signal.SIGTERM),
        "kill": lambda: os.kill(program(), signal.SIGKILL)}


def program():
    return next(pid for pid, args in ours().items() if args.startswith(str(PROGRAM)))


PROBE = """const { app, BrowserWindow, Notification } = require("electron"), wait = (s) => new Promise((r) => setTimeout(r, s * 1000)), say = (...a) => console.error("PROBE", ...a);
app.whenReady().then(async () => {
    new BrowserWindow({ width: 300, height: 200, x: 20, y: 60 });
    say("badge without a question", app.setBadgeCount(3)); await wait(8);
    say("supported", Notification.isSupported()); await wait(10);
    const n = new Notification({ title: "An agent needs you", body: "Open Agent Room to answer." });
    for (const e of ["show", "failed", "click", "close"]) n.on(e, (event, more) => say(e, more));
    n.show(); await wait(6); say("badge again", app.setBadgeCount(4)); await wait(5);
    app.setBadgeCount(0); app.dock.setIcon(__dirname + "/badge-3.png"); say("drawn"); await wait(8); app.exit(0);
});"""


def probe():
    """An experiment: when does the number in the Dock show, and does macOS ask about notifications?"""
    import shutil
    copy = Path("/Applications/Probe/Agent Room.app")
    copy.parent.mkdir()
    subprocess.run(["ditto", APP, copy], check=True)
    shutil.rmtree(copy / "Contents/Resources/python")
    (copy / "Contents/Resources/app.asar").unlink()
    (copy / "Contents/Resources/app").mkdir()
    (copy / "Contents/Resources/app/package.json").write_text(json.dumps({"name": "probe", "main": "main.js"}))
    (copy / "Contents/Resources/app/main.js").write_text(PROBE)
    shutil.copy("tests/fixtures/badge-3.png", copy / "Contents/Resources/app")
    subprocess.run(["plutil", "-replace", "CFBundleIdentifier", "-string", "io.github.jasn31s.probe", copy / "Contents/Info.plist"], check=True)
    print(subprocess.run(["codesign", "--force", "--deep", "--sign", "-", copy], capture_output=True, text=True).stderr)
    print(subprocess.run(["codesign", "-dvv", copy], capture_output=True, text=True).stderr)
    said = Path(tempfile.gettempdir()) / "said-probe"
    subprocess.run(["open", "-a", copy, "--stderr", said, "--env", "ELECTRON_ENABLE_LOGGING=1", "--env", "ELECTRON_DEBUG_NOTIFICATIONS=1"], check=True)
    begun = time.monotonic()
    for n in range(12):
        time.sleep(1.5)
        picture(f"probe-{n:02}-{time.monotonic() - begun:.0f}s")
        print(n, "badge", repr(ax("badge", "Agent Room", check=False)), "center", ax("center", check=False)[:1500], sep="\n  ")
    time.sleep(5)
    print(said.read_text()[-3000:])
    log = subprocess.run(["log", "show", "--last", "3m", "--style", "compact", "--info", "--predicate", 'eventMessage CONTAINS[c] "jasn31s"'], capture_output=True, text=True).stdout
    print("\n".join(line[:400] for line in log.splitlines() if any(word in line.lower() for word in ("notif", "badge", "authoriz", "usernoted")))[:9000])


def main(dmg):
    install(dmg)
    for command in (["sw_vers"], ["spctl", "--status"], ["spctl", "-a", "-vv", APP]):
        print(command, subprocess.run(command, capture_output=True, text=True))
    probe()
    for name, end in ENDS.items():
        with tempfile.TemporaryDirectory() as folder:
            said = start(Path(folder) / "hub")
            picture(f"{name}-started")
            ask()
            picture(f"{name}-asked")
            print(name, len(ours()), "processes", ax("windows"), said.read_text())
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
