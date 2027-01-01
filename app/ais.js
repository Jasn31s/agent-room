"use strict";
// Connects Claude Code and Codex, with a plan or an API key, and turns both on for one run (ARCHITECTURE §6, §11). The menu Real AIs and the page can
// ask for it, but only the human can press what opens then: it belongs to the app. What it does is in agent_room/doctor.py.
const { BrowserWindow, dialog, shell } = require("electron");
const { spawn } = require("node:child_process");
const path = require("node:path");

const AIS = {
  claude: { name: "Claude Code", plan: "Claude subscription", key: "Claude API key", keys: "https://platform.claude.com/keys/api-keys" },
  codex: { name: "Codex", plan: "ChatGPT subscription", key: "OpenAI API key", keys: "https://platform.openai.com/api-keys" },
};

// What doctor prints. While it works there is a box with Cancel, and the end of its input ends it, also if the app goes. `typed` is the first line of that.
function ask(python, win, message, detail, args, typed = "") {
  const child = spawn(python, ["-I", "-m", "agent_room", ...args]), box = new AbortController();
  let said = "", wrong = "", cancelled = false;
  child.stdin.on("error", () => {});  // it has just ended
  if (typed) child.stdin.write(`${typed}\n`);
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

async function choose(win, message, detail, ...buttons) {  // the last button is Cancel, or as good as that. Returns whether it was another one
  const { response } = await dialog.showMessageBox(win, { message, detail, buttons, defaultId: 0, cancelId: buttons.length - 1 });
  return response < buttons.length - 1;
}

const look = async (python, win) => JSON.parse(await ask(python, win, "Looking at Claude Code and Codex…", "This can take a minute.", ["doctor", "--json"]));
const ready = (found) => Object.keys(found).filter((ai) => ["plan", "paid"].includes(found[ai].state));

// The key, or nothing if the human has cancelled. It is typed into a window of its own: the hub's page, which shows what agents write, never has it.
async function typed(parent, { key, keys }) {
  const win = new BrowserWindow({ parent, modal: true, width: 460, height: 236, useContentSize: true, resizable: false, minimizable: false, fullscreenable: false, webPreferences: { partition: "key" } });
  win.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
  win.webContents.on("will-navigate", (event) => event.preventDefault());
  const closed = new Promise((done) => win.once("closed", () => done()));
  const pressed = async () => {
    await win.loadFile(path.join(__dirname, "key.html"));
    for (;;) {
      const [button, text] = await win.webContents.executeJavaScript(`new Promise((done) => {
        const form = document.forms[0], answer = (button) => done([button, form.key.value.trim()]);
        form.querySelector("label").textContent = ${JSON.stringify(`Paste your ${key}`)};
        form.onsubmit = (event) => { event.preventDefault(); if (form.key.value.trim()) answer("save"); };
        for (const el of form.querySelectorAll("[type=button]")) el.onclick = () => answer(el.value);
        onkeydown = (event) => { if (event.key === "Escape") answer(""); };
      })`);
      if (button !== "get") return button && text;
      shell.openExternal(keys);
    }
  };
  const answer = await Promise.race([pressed().catch(() => {}), closed]);  // it fails if the window is loaded again
  if (!win.isDestroyed()) win.close();  // and not destroy(): on a Mac it hangs on its parent
  await closed;
  return answer;
}

// `what`: "on", or an AI and how to sign in to it, as in "claude-key". `restart` opens the app again: with the real AIs, or without them to go on here.
async function connect(python, win, what, live, restart) {
  const [ai, how] = what.split("-"), one = AIS[ai];
  if (one && live) {  // no running agent may change its account
    if (await choose(win, `Connect your ${one[how]}?`, "Agent Room stops every agent first, and opens again.", "Continue", "Cancel")) restart([], what);
    return;
  }
  const key = how === "key" && await typed(win, one);
  let found = how === "key" && !key ? null : await look(python, win);
  if (!found) return;
  if (one) {
    if (found[ai].state === "missing") {
      if (!await choose(win, `Install ${found[ai].name}?`, "About 150 MB come from npm, where its maker publishes it. Agent Room checks that it is exactly the version it knows.", "Install", "Cancel")) return;
      if (await ask(python, win, `Installing ${one.name}…`, "This can take a few minutes.", ["install", ai]) === null) return;
    }
    if (!key && !await choose(win, `Sign in to ${one.name}`, "Your browser opens its maker's own page. Agent Room does not see your password.", "Open Browser", "Cancel")) return;
    if (await ask(python, win, key ? "Saving the key…" : "Waiting for your browser…", key ? "" : "Sign in on the page that has opened, then come back. If no page opens, press Cancel and try again.",
      ["sign-in", ai, how], key || "") === null || !(found = await look(python, win))) return;
  }
  const on = ready(found);
  if (one && !on.includes(ai)) throw new Error(`${one.name}: ${found[ai].said}`);
  if (!on.length) return void await choose(win, "Connect an AI first", "Under Accounts, choose your subscription or an API key.", "OK");
  if (await choose(win, "Turn on the real AIs?", `${on.map((name) => `${found[name].name}: ${found[name].state === "plan" ? "your subscription. It has its limits" : "an API account. Every call costs money"}.`).join("\n")}\n\n`
    + "Agent Room stops every agent, approves these accounts and opens again. The real AIs stay on until you quit.", "Turn On", "Not Now")) restart(on);
}

module.exports = { AIS, connect: (python, win, ...more) => connect(python, win, ...more).catch((error) => win.isDestroyed() || choose(win, "That did not work", error.message, "OK")) };
