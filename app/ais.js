"use strict";
// Connects Claude Code and Codex, with a plan or an API key, and turns both on for one run (ARCHITECTURE §6, §11). The menu Real AIs and the page can
// ask for it, but only the human can press what opens then: it belongs to the app. What it does is in agent_room/doctor.py.
const { BrowserWindow, dialog, shell } = require("electron");
const { spawn } = require("node:child_process");
const path = require("node:path");

const AIS = {  // `form` and `wrong` are as in doctor.py, which looks again
  claude: { name: "Claude Code", plan: "Claude subscription", key: "Claude API key", keys: "https://platform.claude.com/keys/api-keys",
    form: /^sk-ant-(?!admin|oat|ort|sid)[\w-]{20,500}$/, wrong: "This is not an API key for Claude. It begins with sk-ant-, but not with sk-ant-admin or sk-ant-oat." },
  codex: { name: "Codex", plan: "ChatGPT subscription", key: "OpenAI API key", keys: "https://platform.openai.com/api-keys",
    form: /^sk-(?!ant-|admin-|or-)[\w-]{20,500}$/, wrong: "This is not an API key of OpenAI's. It begins with sk-, but not with sk-admin-." },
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
async function typed(parent, { key, keys, form, wrong }) {
  const win = new BrowserWindow({ parent, modal: true, width: 460, height: 236, useContentSize: true, resizable: false, minimizable: false, fullscreenable: false, webPreferences: { partition: "key" } });
  win.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
  win.webContents.on("will-navigate", (event) => event.preventDefault());
  const closed = new Promise((done) => win.once("closed", () => done()));
  const pressed = async () => {
    await win.loadFile(path.join(__dirname, "key.html"));
    for (let why = "";;) {
      const [button, text] = await win.webContents.executeJavaScript(`new Promise((done) => {
        const form = document.forms[0], answer = (button) => done([button, form.key.value.trim()]);
        form.querySelector("label").textContent = ${JSON.stringify(`Paste your ${key}`)};
        document.querySelector("[role=alert]").textContent = ${JSON.stringify(why)};
        form.key.focus();
        form.onsubmit = (event) => { event.preventDefault(); if (form.key.value.trim()) answer("save"); };
        for (const el of form.querySelectorAll("[type=button]")) el.onclick = () => answer(el.value);
        onkeydown = (event) => { if (event.key === "Escape") answer(""); };
      })`);
      why = button === "save" && !form.test(text) ? wrong : "";  // before anything is installed
      if (button === "get") shell.openExternal(keys);
      else if (!why) return button && text;
    }
  };
  const answer = await Promise.race([pressed().catch(() => {}), closed]);  // it fails if the window is loaded again
  if (!win.isDestroyed()) win.close();  // and not destroy(): on a Mac it hangs on its parent
  await closed;
  return answer;
}

// `what`: "on", or an AI and how to sign in to it, as in "claude-key". `restart` opens the app again: with the real AIs, or without them to go on here.
// Returns whether it came to its end, which is the human's answer. `begins` hears that the login is about to change.
async function connect(python, win, what, live, restart, begins) {
  const [ai, how] = what.split("-"), one = AIS[ai];
  if (one && live) {  // no running agent may change its account
    if (await choose(win, `Connect your ${one[how]}?`, "Agent Room stops every agent and opens again for this, with the real AIs off. If you cancel it, they come back on.", "Continue", "Cancel")) restart({ connect: what, was: live });
    return true;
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
    begins();
    if (await ask(python, win, key ? "Saving the key…" : "Waiting for your browser…", key ? "" : "Sign in on the page that has opened, then come back. If no page opens, press Cancel and try again.",
      ["sign-in", ai, how], key || "") === null || !(found = await look(python, win))) return;
  }
  const on = ready(found);
  if (one && !on.includes(ai)) throw new Error(`${one.name}: ${found[ai].said}`);
  if (!on.length) await choose(win, "Connect an AI first", "Under Accounts, choose your subscription or an API key.", "OK");
  else if (await choose(win, "Turn on the real AIs?", `${on.map((name) => `${found[name].name}: ${found[name].state === "plan" ? "your subscription. It has its limits" : "an API account. Every call costs money"}.`).join("\n")}\n\n`
    + "Agent Room stops every agent, approves these accounts and opens again. The real AIs stay on until you quit.", "Turn On", "Not Now")) restart({ live: on });
  return true;
}

// `was`: the AIs that were on until the app opened again for this. If nothing comes of it, they go on again as they were. But once the login of one
// of them may have changed, the human is asked first: the box says who pays.
async function connectOrGoBack(python, win, what, live, was, restart) {
  let begun = false;
  const go = (what) => connect(python, win, what, live, restart, () => { begun = true; })
    .catch(async (error) => { if (!win.isDestroyed()) await choose(win, "That did not work", error.message, "OK"); });
  if (await go(what) || !was || win.isDestroyed()) return;
  if (begun && was.split(",").includes(what.split("-")[0])) await go("on");
  else restart({ live: was, was });
}

module.exports = { AIS, connect: connectOrGoBack };
