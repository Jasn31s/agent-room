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


def start(home, **env):
    """Open the app as Finder does, and wake up the third of the demo's agents."""
    subprocess.run([PYTHON, "-I", "-c", PREPARE, home], check=True)
    said = home.with_name("said")
    env = {"AGENT_ROOM_HOME": home, "ELECTRON_DEBUG_NOTIFICATIONS": "1"}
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
    until("the number is in the Dock", lambda: ax("badge") == "1")


ENDS = {"close": lambda: ax("close"),
        "quit": lambda: subprocess.run(["osascript", "-e", 'tell application "Agent Room" to quit'], check=True),  # as the Dock and a logout do
        "terminate": lambda: os.kill(program(), signal.SIGTERM),
        "kill": lambda: os.kill(program(), signal.SIGKILL)}


def program():
    return next(pid for pid, args in ours().items() if args.startswith(str(PROGRAM)))


def downloaded():
    """An experiment: the app with the mark that a browser puts on a download, and then with the owner's yes on the app alone."""
    import uuid
    mark = lambda flags: f"{flags};{int(time.time()):x};Safari;{uuid.uuid4()}"
    subprocess.run(["xattr", "-r", "-w", "com.apple.quarantine", mark("0181"), APP], check=True)
    for name in ("quarantined", "approved"):
        if name == "approved":
            subprocess.run(["xattr", "-w", "com.apple.quarantine", mark("01c1"), APP], check=True)
        with tempfile.TemporaryDirectory() as folder:
            done = subprocess.Popen(["open", "-n", "-a", APP, "--stderr", f"{folder}/said", "--env", f"AGENT_ROOM_HOME={folder}/hub"])
            time.sleep(12)
            picture(name)
            print(name, done.poll(), ours(), sep="\n")
            print(subprocess.run(["xattr", "-p", "com.apple.quarantine", APP, PYTHON], capture_output=True, text=True).stdout)
            done.kill()
            for pid in ours():
                try:
                    os.kill(pid, signal.SIGKILL)
                except OSError:
                    pass
            subprocess.run(["killall", "CoreServicesUIAgent"])
            time.sleep(2)


def main(dmg):
    install(dmg)
    for command in (["sw_vers"], ["spctl", "--status"], ["spctl", "-a", "-vv", APP]):
        print(command, subprocess.run(command, capture_output=True, text=True))
    downloaded()
    install(dmg)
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
