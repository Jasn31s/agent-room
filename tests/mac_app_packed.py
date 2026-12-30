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

from agent_room.session import family, processes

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
    if (what === "badge") return String(se.processes.byName("Dock").lists[0].uiElements.byName("Agent Room").attributes.byName("AXStatusLabel").value() ?? "");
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


def start(home):
    """Open the app as Finder does, wait for its page, and make the demo's third agent ask for something."""
    subprocess.run([PYTHON, "-I", "-c", PREPARE, home], check=True)
    subprocess.run(["open", "-n", "-a", APP, "--env", f"AGENT_ROOM_HOME={home}"], check=True)
    until("the hub starts", hubs)
    until("the window opens", lambda: json.loads(ax("windows", check=False) or "[]"))
    ax("wake")
    until("an agent can be woken up", lambda: ax("press", "AXButton", "Antigravity") == "yes")
    until("it is there", lambda: len(hubs()) >= 2)


def main(dmg):
    install(dmg)
    with tempfile.TemporaryDirectory() as folder:
        home = Path(folder) / "hub"
        start(home)
        picture("start")
        print(ax("windows"))
        print(ax("show"))
        print("badge", repr(ax("badge", check=False)))
        for pid, args in ours().items():
            print(pid, args[:160])


if __name__ == "__main__":
    main(sys.argv[1])
