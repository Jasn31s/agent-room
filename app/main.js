"use strict";
// The Mac app: a window around the hub and its page (ARCHITECTURE §11). It has no way into the hub but the one a browser has, the
// one-time address, which it reads from the hub's output as the human does in a terminal. It starts the hub with --live only in the run
// that the human has asked for in the menu Real AIs.
const { app, BrowserWindow, Menu, Notification, dialog, shell } = require("electron");
const { execFileSync, spawn } = require("node:child_process");
const path = require("node:path");
const { AIS, connect } = require("./ais.js");

const PYTHON = path.join(app.isPackaged ? process.resourcesPath : __dirname, "python", "bin", "python3");  // made by pack.sh
const ADDRESS = /^ {2}(http:\/\/127\.0\.0\.1:\d+\/ui\/[\w-]+\/\?token=[\w-]+)\n/m;
const GITHUB = /^https:\/\/github\.com\/(login\/device|[\w-][\w.-]*\/[\w.-]+\/pull\/\d+)$/;  // all that the page can open in the human's browser
const SLOW = 25_000;  // milliseconds: more than one try of the hub's to stop every agent takes

// restart() puts these there. `--live=claude,codex`: the real AIs are on, and the human has signed in to these. `--connect=claude-key`: they want to do that now.
// `--was=claude`: with --connect, what was on before that. With --live, it is on again as it was, because nothing has come of that. `--room=#2`: the one that was open
const given = (name) => process.argv.find((arg) => arg.startsWith(`--${name}=`))?.slice(name.length + 3);
const LIVE = given("live"), WAS = given("was"), ASKED = /^(on|(claude|codex)-(plan|key))$/;
let main, connecting = false;  // the hub's window, and whether the human is connecting an AI at the moment
let next = null;            // how the app opens again when it has quit, if so
const hubs = new Set();     // the ones that have not exited. The app waits for them, but no longer than SLOW
const boxes = [];           // what they had to say. It is shown when no other one is ending: a box holds up everything, also the end of the demo's agents
const waiting = new Map();  // window -> how many requests wait for the human in it

// Chrome refuses the first two for a browser that is in use, because whoever sets them can use its logins. The last writes them to a file.
if (app.isPackaged) for (const name of ["remote-debugging-port", "remote-debugging-pipe", "log-net-log"]) app.commandLine.removeSwitch(name);

// One hub and its window, which end together.
function open(program) {
  // Detached: in a session of its own, so that it can finish when the app is killed, and so that what it leaves can be found.
  const hub = spawn(PYTHON, ["-I", "-m", program, "--app", ...(LIVE && program === "agent_room" ? ["--live", ...(WAS ? [] : LIVE.split(","))] : [])], { detached: true });
  const win = new BrowserWindow({ width: 1440, height: 900, backgroundColor: "#142a47", webPreferences: { partition: `hub-${hub.pid}` } });  // kept in memory only
  const name = program === "agent_room" ? "Agent Room" : "The demo room";
  const shown = {};           // its notifications: of requests, and of tasks that have ended
  let said = "", wrong = "", late;
  hubs.add(hub);
  waiting.set(win, 0);

  let soon;
  const again = () => { clearTimeout(soon); soon = setTimeout(() => hub.stdin.write("\n"), 1000); };  // for one other address. Not at once: it may fail each time
  hub.stdin.on("error", () => {});  // it has exited, and "close" says so
  hub.stderr.setEncoding("utf8").on("data", (text) => { wrong = (wrong + text).slice(-2000); });
  hub.stdout.setEncoding("utf8").on("data", (text) => {
    said += text;
    const found = ADDRESS.exec(said);
    if (!found || win.isDestroyed()) return;
    const start = said.indexOf("Agent Room. ");  // it says that only once, and so -1 with another address
    if (start > 0) note(win, said.slice(0, start).trim());  // the demo's steps: it prints them first
    said = "";
    const room = roomOf(win) ?? (program === "agent_room" && given("room") || "");  // if the page has been there before: the one that was open
    win.loadURL(found[1] + room).catch(() => win.isDestroyed() || unsaved(win) || again());  // if text is not saved, the human has just said no
  });
  const kill = () => { try { execFileSync(PYTHON, ["-I", "-m", "agent_room.session", String(hub.pid)]); } catch { /* there is no more to be done */ } };
  hub.on("error", (error) => { wrong += error.message; });  // it could not be started
  hub.on("close", (code) => {
    if (code !== 0) {
      kill();
      boxes.push([`${name} has stopped`, wrong.trim() || "It did not say why."]);
    }
    const end = () => { clearTimeout(late); done(); };  // after "closed", which sets it
    if (win.isDestroyed()) return end();
    if (unsaved(win) && !lose(win, `${name} has stopped. `)) return void win.once("closed", end);  // the page stays, and the text can be copied
    win.destroy();
    end();
  });
  function done() {
    hubs.delete(hub);
    if (hubs.size && (program === "agent_room" || !waiting.size)) return;  // the app is closing: a box now would hold up the others' end
    for (const box of boxes.splice(0)) dialog.showErrorBox(...box);
    if (hubs.size) return;
    if (next) app.relaunch({ args: [...process.argv.slice(1).filter((arg) => !/^--(live|connect|was|room)=/.test(arg)), ...next] });
    app.exit(0);
  }

  win.on("closed", () => {
    waiting.delete(win);
    count();
    for (const one of Object.values(shown)) one.close();
    hub.stdin.end();  // the hub stops every agent and exits. A crash of the app does the same
    const slow = () => {
      if (!said.includes("Stopping every agent")) {  // it hangs, and would never begin. What watches over each agent ends that one when the hub is gone, and "close" says so
        kill();
        said = "Stopping every agent";
        return void (late = setTimeout(slow, 5000));  // a hub that waits for a dead drive outlives even that
      }
      dialog.showErrorBox(`${name} has not finished yet`, "It is still waiting for an agent to stop, or for the disk, which may be full or slow. It goes on without a window.");
      done();
    };
    late = setTimeout(() => { late = setTimeout(slow, 1000); }, SLOW);  // in two steps: while a box is open nothing is heard, not even that the hub has finished
  });
  // The page says no when the human closes it with text that is not saved. Then it is the human who decides.
  win.webContents.on("will-prevent-unload", (event) => { if (lose(win)) event.preventDefault(); });  // that is: close it all the same
  win.webContents.on("render-process-gone", again);
  app.on("child-process-gone", (event, { serviceName }) => serviceName === "network.mojom.NetworkService" && again());  // the cookie was in it
  // shortcut: a request that comes in the moment another one goes leaves the number as it is, and brings no second notification.
  let ended = 0;
  const tell = (what, title, body) => {
    shown[what]?.close();
    shown[what] = new Notification({ title, body });  // no more: it can be read on a locked screen
    shown[what].on("click", () => win.show());
    shown[what].show();
  };
  win.on("page-title-updated", (event, title) => {
    const before = waiting.get(win), now = Number(/^\((\d+)\) /.exec(title)?.[1] ?? 0);
    waiting.set(win, now);
    count();
    if (!now || now > before) shown.asks?.close();  // answered, or a new one takes its place
    const over = /✓(\d*)/.exec(title), known = ended;  // tasks that agents were to go on with until they are done
    ended = over ? Number(over[1] || 1) : 0;
    if (!ended) shown.ends?.close();
    if (win.isFocused()) return;
    if (now > before) tell("asks", "An agent needs you", "Open Agent Room to answer.");
    if (ended > known) tell("ends", "A task has ended", "Open Agent Room to see how.");
  });
  confine(win);
  win.webContents.setWindowOpenHandler(({ url }) => {  // what the page cannot do itself, but ask the human for. No window opens for this either
    if (GITHUB.test(url)) shell.openExternal(url);
    real(url.replace("agent-room:", ""));
    if (url === "agent-room:folder") dialog.showOpenDialog(win, { properties: ["openDirectory", "createDirectory"] }).then(({ filePaths: [folder] }) => {
      if (folder && !win.isDestroyed()) win.loadURL(win.webContents.getURL().replace(/#.*|$/, `#folder=${encodeURIComponent(folder)}`)).catch(() => {});
    });
    return { action: "deny" };
  });
  return win;
}

const roomOf = (win) => /#\d+$/.exec(win.webContents.getURL())?.[0];
const unsaved = (win) => win.getTitle().includes("●");  // the page's sign for text in the editor that is not saved, or a message that is not sent

function lose(win, why = "") {
  return !dialog.showMessageBoxSync(win, { type: "warning", message: "Close without saving?", detail: `${why}What you have written here would be lost: a file that is not saved, or a message that is not sent.`,
    buttons: ["Close Without Saving", "Cancel"], defaultId: 1, cancelId: 1 });
}

// Drawn into the icon: macOS hides the real badge of an app that uses notifications until the human has allowed them.
function count() {
  const all = [...waiting.values()].reduce((sum, n) => sum + n, 0);
  app.dock?.setIcon(path.join(__dirname, "dock", `${Math.min(all, 10)}.png`));  // the last one says 9+
}

// Electron allows a page more than a browser does: every permission without a question, new windows, and to go anywhere.
function confine({ webContents }) {
  webContents.session.setPermissionRequestHandler((contents, permission, answer) => answer(false));
  webContents.session.setPermissionCheckHandler(() => false);
  webContents.setWindowOpenHandler(() => ({ action: "deny" }));
  webContents.on("will-navigate", (event) => event.preventDefault());
}

// Electron shows no menu for a right click by itself. Also in the window for a key, where one pastes.
app.on("web-contents-created", (event, contents) => contents.on("context-menu", (event, { isEditable, selectionText }) => {
  const roles = isEditable ? ["cut", "copy", "paste", "selectAll"] : selectionText ? ["copy"] : [];
  if (roles.length) Menu.buildFromTemplate(roles.map((role) => ({ role }))).popup({ window: BrowserWindow.fromWebContents(contents) });
}));

// What to do in the demo, beside the faces and above the message box.
function note(parent, text) {
  const { x, y, width } = parent.getBounds();
  const win = new BrowserWindow({ parent, x: x + width - 352, y: y + 92, width: 340, height: 400, title: "Demo", show: false, fullscreenable: false, webPreferences: { partition: "note" } });
  win.once("ready-to-show", () => win.showInactive());  // the first click is for the demo
  win.loadURL(`data:text/plain;charset=utf-8,${encodeURIComponent(text)}`);
  confine(win);
  parent.on("closed", () => win.isDestroyed() || win.destroy());  // a Mac leaves it open
}

app.on("before-quit", (event) => {  // also when the window has been closed, and when the human logs out
  if (!hubs.size) return;
  event.preventDefault();
  for (const win of waiting.keys()) if (unsaved(win) && !lose(win)) return void (next = null);  // destroy() asks nobody
  for (const win of waiting.keys()) win.destroy();
});

function restart({ live, connect, was }) {  // `live`: the AIs that the human has signed in to, or none to turn the real ones off
  if (main.isDestroyed()) return;
  next = Object.entries({ live, connect, was, room: roomOf(main) }).filter(([, value]) => value).map(([name, value]) => `--${name}=${value}`);
  app.quit();
}

async function real(what, was) {  // from the menu, the page, or restart()
  if (!ASKED.test(what) || connecting || main.isDestroyed()) return;
  connecting = true;  // one at a time
  main.show();
  await connect(PYTHON, main, what, LIVE, was, restart);
  connecting = false;
}

app.whenReady().then(() => {
  const ais = Object.entries(AIS).flatMap(([ai, one]) => ["plan", "key"].map((how) => ({ label: `Connect ${one[how]}…`, click: () => real(`${ai}-${how}`) })));
  Menu.setApplicationMenu(Menu.buildFromTemplate([
    { role: "appMenu" },
    { label: "File", submenu: [{ label: "Open Demo Room", click: () => main.isDestroyed() || open("tests.m3_demo") }, { type: "separator" }, { role: "close", accelerator: "CmdOrCtrl+Shift+W" }] },  // without Shift it is the editor's (developer.js)
    { label: "Real AIs", submenu: [...ais, { type: "separator" }, LIVE ? { label: "Turn Off", click: () => restart({}) } : { label: "Turn On…", click: () => real("on") }] },
    { role: "editMenu" }, { role: "viewMenu" }, { role: "windowMenu" },
  ]));
  Notification.removeAll();  // what a crash has left. And macOS asks now whether it may show any, and not at the first request
  main = open("agent_room");
  main.webContents.once("did-finish-load", () => real(given("connect"), WAS));
  main.on("closed", () => setTimeout(() => app.quit(), 100));  // also if the demo is open: nothing would bring this window back. First its hub hears of the end
});
