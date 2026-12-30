"use strict";
// The menu Real AIs: it installs Claude Code and Codex, starts their makers' own logins, and turns both on for one run (ARCHITECTURE §6, §11).
// It belongs to the app and not to the page, so nothing in the page can press it. What it does is in agent_room/doctor.py; no key and
// no login comes through here.
const { dialog, shell } = require("electron");
const { spawn } = require("node:child_process");

const USERS = "x-apple.systempreferences:com.apple.Users-Groups-Settings.extension";
const LIMITS = "With a plan they use up its limits. With an API key every call costs money.";

// What doctor prints. While it works there is a box with Cancel, and the end of its input ends it, also if the app goes.
function ask(python, win, message, detail, ...args) {
  const child = spawn(python, ["-I", "-m", "agent_room", ...args]), box = new AbortController();
  let said = "", wrong = "", cancelled = false;
  child.stdin.on("error", () => {});  // it has just ended
  child.stdout.setEncoding("utf8").on("data", (text) => { said += text; });
  child.stderr.setEncoding("utf8").on("data", (text) => { wrong = (wrong + text).slice(-2000); });
  dialog.showMessageBox(win, { message, detail, buttons: ["Cancel"], signal: box.signal }).then(() => {
    cancelled = child.exitCode === null;
    child.stdin.end();
  });
  return new Promise((done, failed) => {
    child.on("error", failed);
    child.on("close", (code) => {
      box.abort();
      if (cancelled) done(null);
      else if (code === 0) done(said);
      else failed(new Error(wrong.trim() || "It did not say why."));
    });
  });
}

async function choose(win, message, detail, ...buttons) {  // the last button is Cancel, or as good as that. Returns the text of the one that was pressed
  const { response } = await dialog.showMessageBox(win, { message, detail, buttons, defaultId: 0, cancelId: buttons.length - 1 });
  return buttons[response];
}

// What the two are, by name. Null if the human has cancelled, or if this Mac account may not have them.
async function look(python, win) {
  const found = JSON.parse(await ask(python, win, "Looking at Claude Code and Codex…", "This can take a minute.", "doctor", "--json"));
  if (!found?.refused) return found;
  const next = await choose(win, "The real AIs need a Mac account of their own",
    "This account administers this Mac, so a command of an AI could change anything on it, and read your files and keys.\n\n"
    + "1. Add a Standard account in System Settings, under Users & Groups.\n2. Log in to it and open Agent Room there.\n3. Choose Set Up again.\n\n"
    + "Only simulated agents can start in this account.", "Open System Settings", "Cancel");
  if (next !== "Cancel") shell.openExternal(USERS);
  return null;
}

async function one(python, win, key, { name, state }) {
  if (state === "missing") {
    const next = await choose(win, `Install ${name}?`, `About 150 MB come from npm, where its maker publishes it. Agent Room checks that it is exactly the version it knows.`, "Install", "Cancel");
    return next === "Install" && await ask(python, win, `Installing ${name}…`, "This can take a few minutes.", "install", key);
  }
  const now = { plan: "You are signed in with your plan now.\n\n", paid: "You are signed in with an API account now: every call costs money.\n\n" }[state] ?? "";
  const PLAN = key === "claude" ? "With My Claude Plan" : "With My ChatGPT Plan", KEY = "With an API Key";
  const how = await choose(win, `Sign in to ${name}`, `${now}Your browser opens its maker's own page. Agent Room sees neither your password nor a key.`
    + (key === "claude" ? "\n\nWith an API key, Claude makes a key of its own in your Claude Console. Every call costs money there." : ""), PLAN, ...(key === "claude" ? [KEY] : []), "Cancel");
  if (how === "Cancel") return;
  await ask(python, win, "Waiting for your browser…", "Sign in on the page that has opened, then come back. If no page opens, press Cancel and try again.",
    "sign-in", key, how === KEY ? "key" : "plan");
}

async function setUp(python, win, turnOn) {
  try {
    for (let found; (found = await look(python, win));) {
      const all = Object.entries(found), ready = all.some(([, { state }]) => state === "plan" || state === "paid"), name = ([, one]) => `${one.name.replace(/ [\d.]+$/, "")}…`;
      const next = await choose(win, ready ? "Claude Code and Codex" : "Set up Claude Code or Codex", all.map(([, one]) => `${one.name}: ${one.said}`).join("\n\n"),
        ...(ready ? ["Turn On…"] : []), ...all.map(name), "Close");
      if (next === "Close") return;
      if (next === "Turn On…") return await on(win, turnOn);
      await one(python, win, ...all.find((entry) => name(entry) === next)).catch((error) => win.isDestroyed() || choose(win, "That did not work", error.message, "OK"));
    }
  } catch (error) {
    if (!win.isDestroyed()) await choose(win, "That did not work", error.message, "OK");
  }
}

async function on(win, turnOn) {
  const next = await choose(win, "Turn on the real AIs until you quit?", "Agent Room stops every agent and opens again. Then add Claude Code or Codex under Accounts, approve it, and press Start on an agent.\n\n"
    + `${LIMITS} The next time you open Agent Room they are off again.`, "Turn On", "Cancel");
  if (next === "Turn On") turnOn();
}

module.exports = { setUp };
