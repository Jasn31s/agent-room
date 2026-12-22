"use strict";
// The page shows what api/state returns and nothing it assumed itself. Everything an agent or a CLI wrote is set
// as text; the content policy also refuses any script or markup made from a string.

const $ = (id) => document.getElementById(id);

function h(tag, props = {}, ...children) {
  const el = Object.assign(document.createElement(tag), props);
  el.append(...children);
  return el;
}

function put(el, text) {  // only if it differs: what is unchanged keeps its selection, and is not announced again
  if (el.textContent !== text) el.textContent = text;
}

// Characters that cannot be seen, or that reorder the ones that can, are spelled out. Tabs and line breaks stay.
const HIDDEN = /[\p{Cc}\p{Cf}\p{Co}\p{Cn}\p{Zl}\p{Zp}\p{Default_Ignorable_Code_Point}\u2800]|(?! )\p{Zs}/gu;

function visible(text) {
  const out = document.createDocumentFragment();
  let at = 0;
  for (const { 0: char, index } of text.matchAll(HIDDEN)) {
    if (char === "\n" || char === "\t") continue;
    const hex = char.codePointAt(0).toString(16);
    out.append(text.slice(at, index), h("mark", { title: "a character that cannot be seen" }, hex.length > 4 ? `\\u{${hex}}` : `\\u${hex.padStart(4, "0")}`));
    at = index + char.length;
  }
  out.append(text.slice(at));
  return out;
}

// Bring a list in line with its data, by id. An element that stays is neither rebuilt nor moved, so it keeps its focus.
function sync(list, items, make, update) {
  const wanted = new Set(items.map((item) => String(item.id)));
  const had = new Map();
  for (const el of [...list.children]) {
    if (wanted.has(el.dataset.key)) had.set(el.dataset.key, el);
    else el.remove();
  }
  items.forEach((item, i) => {
    let el = had.get(String(item.id));
    if (!el) {
      el = make(item);
      el.dataset.key = item.id;
    }
    if (list.children[i] !== el) list.insertBefore(el, list.children[i] ?? null);
    update?.(el, item);
  });
}

function time(at) {
  const when = new Date(at);
  return h("time", { dateTime: at, title: when.toLocaleString() }, when.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }));
}

function icon(name) {
  const el = document.createElementNS("http://www.w3.org/2000/svg", "svg"), use = document.createElementNS(el.namespaceURI, "use");
  use.setAttribute("href", `#i-${name}`);
  el.setAttribute("class", "icon");
  el.setAttribute("aria-hidden", "true");
  el.append(use);
  return el;
}

function alertLine() {
  const el = h("p", { className: "error" });
  el.setAttribute("role", "alert");
  return el;
}

// An agent's face: its provider is the shape, its place in the room the color, and its mood the eyes.
function face(provider, seat, mood = "idle") {
  const el = h("span", { className: "face", ariaHidden: "true" }, h("i"), h("i"), h("i"));
  redraw(el, provider, seat, mood);
  return el;
}

function redraw(el, provider, seat, mood) {
  Object.assign(el.dataset, { provider, seat: color(seat), mood });
}

const color = (seat) => seat === null ? "none" : String(seat % 5);

// ---- light and dark --------------------------------------------------------------------

const LOOK = "agent-room-look", system = matchMedia("(prefers-color-scheme: dark)");

function dress() {  // without a choice of the human's, the style sheet follows the system
  const chosen = localStorage.getItem(LOOK);
  if (["light", "dark"].includes(chosen)) document.documentElement.dataset.look = chosen;
  else delete document.documentElement.dataset.look;
}

$("look").onclick = () => {
  const own = system.matches ? "dark" : "light", now = document.documentElement.dataset.look ?? own;
  const next = now === "dark" ? "light" : "dark";
  if (next === own) localStorage.removeItem(LOOK);  // back to what the system has: follow it again
  else localStorage.setItem(LOOK, next);
  dress();
};
addEventListener("storage", dress);  // chosen in another tab
dress();

// ---- talking to the hub ----------------------------------------------------------------

let state = null, room = Number(location.hash.slice(1)) || 0, limit = 200;
let connected = false, reading = false, again = false;

// The one-time address gives this tab a secret beside the browser's cookie, and the hub wants both: the browser sends the
// cookie to any local server that is opened under this path, and the secret to none.
const given = document.querySelector("meta[name=secret]");
if (given.content) {
  sessionStorage.setItem("secret", given.content);
  history.replaceState(null, "", location.pathname + location.hash);  // the token is used up: a reload is without it
}
given.remove();

function call(path, options) {
  return fetch(`api/${path}`, { ...options, headers: { "X-Agent-Room-Secret": sessionStorage.getItem("secret") ?? "" } });
}

function offline(why) {
  $("live").disabled = Boolean(why);
  $("offline").hidden = !why;
  put($("offline"), why);
  if (why) for (const el of document.querySelectorAll("#live dialog[open]")) el.close();  // it would cover this; what was typed stays
}

const LOST = "Disconnected. What you see may be out of date, and nothing on this page can be used. "
  + "If Agent Room was restarted, open the new address in its terminal.";
const STRANGER = "This tab is not signed in. Open the address in Agent Room's terminal; press Enter there for a new one.";

async function listen() {  // not an EventSource, which cannot send the secret
  for (;;) {
    try {
      const answer = await call("changes");
      if (answer.ok) {
        const stream = answer.body.getReader();
        connected = true;
        while (!(await stream.read()).done) refresh();
      }
    } catch { /* cut off, or no answer */ }
    connected = false;
    offline(state ? LOST : STRANGER);
    await new Promise((resume) => setTimeout(resume, 2000));
  }
}

async function refresh() {
  again = true;
  if (reading) return;
  reading = true;
  while (again) {
    again = false;
    const cards = [...$("cards").children].map((el) => el.dataset.key);
    let next = null;
    try {
      const answer = await call(`state?room=${room}&limit=${limit}&cards=${cards}`);
      if (answer.ok) next = await answer.json();
    } catch { /* the end of the stream says so */ }
    if (!connected) continue;  // that has been shown; it reads again once the stream is back
    if (next) render(next);
    else setTimeout(refresh, 2000);
    offline(next ? "" : LOST);
  }
  reading = false;
}

// One action of the human's. Returns the hub's answer, or null after showing why there is none.
async function act(action, args, error) {
  put(error, "");
  try {
    const answer = await call(action, { method: "POST", body: JSON.stringify(args) });
    const said = await answer.json();
    if (answer.ok) return said;
    put(error, said.error);
  } catch {
    put(error, "Agent Room did not answer. What this page shows once it is connected again is what happened.");
  }
  return null;
}

// A button that does one thing, once at a time.
function button(label, run, props = {}) {
  const el = h("button", { type: "button", ...props }, label);
  el.onclick = async () => {
    if (el.busy) return;
    el.busy = el.disabled = true;
    try { await run(el); } finally {
      el.busy = false;
      el.disabled = Boolean(el.off);
    }
  };
  return el;
}

function enable(el, on) {
  el.off = !on;
  el.disabled = !on || Boolean(el.busy);
}

// ---- the page ----------------------------------------------------------------------------

const PROVIDER = { claude: "Claude Code", codex: "Codex", antigravity: "Antigravity" };
const ATTACHED = "attached: permissions enforced by Codex Desktop, not verified by Agent Room";
const MODE = {  // in a few words, and in full
  "read-only": ["can't change files", "Can't change files. Still asks you before running commands."],
  "strict": ["asks before changes", "Reads freely. Asks before anything that could change something."],
  "workspace": ["edits files in this project", "Edits and runs sandboxed commands in this project. Asks for anything outside it."],
};
const WANTS = {  // what a request is for: on the request, beside the agent, and in the conversation
  command: ["run this", "run a command", "run"],
  file_change: ["change this file", "change a file", "change"],
  file_read: ["read this", "read something", "read"],
  network: ["go online for this", "go online", "go online for"],
};

const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const list = (names) => names.length < 2 ? names.join("") : `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`;
const here = () => state.rooms.find((r) => r.id === state.room);

function render(next) {
  const moved = next.room !== state?.room;
  if (state && moved) drafts.set(state.room, $("text").value);
  state = next;
  if (moved) {
    $("text").value = drafts.get(state.room) ?? "";
    following = true;
  }
  room = state.room ?? 0;
  renderCards(state.requests.filter((r) => r.waiting));
  renderRooms();
  renderAgents();
  renderForms();
  renderMessages();
  renderComposer();
  renderRecord();
}

// ---- rooms

function renderRooms() {
  const r = here();
  $("no-rooms").hidden = state.rooms.length > 0;
  $("crew").hidden = !r;
  put($("here"), r?.name ?? "Agent Room");
  put($("path"), r?.project_path ?? "");
  sync($("rooms"), state.rooms, makeRoom, (el, one) => {
    const asks = state.requests.filter((w) => w.waiting && w.room === one.name).length;
    const word = el.querySelector(".state"), from = { human: "You", hub: "Agent Room" }[one.last_from] ?? one.last_from;
    word.dataset.mood = asks ? "wait" : one.working ? "work" : "idle";
    put(word, asks ? `Needs you${asks > 1 ? ` (${asks})` : ""}` : one.working ? "Working" : "");
    put(el.querySelector(".doing"), one.last !== null ? `${from}: ${one.last}` : one.members ? "Ready when you are" : "Nobody here yet");
    if (one.id === state.room) el.setAttribute("aria-current", "true");
    else el.removeAttribute("aria-current");
  });
}

function makeRoom(r) {
  return h("button", { type: "button", className: "room", onclick: () => show(r.id) },
    h("span", { className: "top" }, h("span", {}, r.name), h("span", { className: "state" })), h("span", { className: "doing" }));
}

function show(id) {
  room = id;
  limit = 200;
  history.replaceState(null, "", `#${id}`);
  refresh();
}

// ---- agents

// Its eyes, its state in a word, and a line about it. All of it is what the hub knows.
function stateOf(a) {
  const asks = state.requests.find((r) => r.waiting && r.agent === a.name && r.room === here().name);
  if (!a.exit_confirmed && !a.launched) return ["off", "Not confirmed",  // an earlier hub never saw this process end
    "Agent Room could not see this agent's process end. Check that it is gone, then confirm it: only then can the agent start."];
  if (asks) return ["wait", "Needs you", `Wants to ${(WANTS[asks.kind] ?? ["", "use a tool"])[1]}`];
  if (a.kind === "attached") return a.state === "attached" ? ["idle", "Attached", ATTACHED] : ["off", "Cut off", `${a.reason ?? ""} (${ATTACHED})`];
  return {
    starting: ["work", "Starting", "Its program is starting"],
    idle: ["idle", "Idle", "Ready"],
    running: ["work", "Working", "On its turn"],
    stopping: ["work", "Stopping", a.reason ?? "Its program is ending"],
    refused: ["off", "Refused", a.reason ?? ""],
  }[a.state] ?? ["off", "Stopped", a.reason ?? "Not started yet"];
}

let opened = null;  // the one agent whose row is open

function renderAgents() {
  $("no-agents").hidden = state.agents.length > 0;
  sync($("agents"), state.agents, makeAgent, updateAgent);
}

function makeAgent(a) {
  const error = alertLine();
  const on = (action, label, after) => button(label, async () => {
    const answer = await act(action, { agent_id: a.id }, error);
    if (answer && after) after(answer.result);
  }, { className: "line" });
  const buttons = a.kind === "attached"
    ? { issue: on("issue_attach_token", "New token", showToken), revoke: on("revoke_attach_token", "Revoke token") }
    : { start: on("start_agent", "Start"), interrupt: on("interrupt_agent", "Interrupt"), stop: on("stop_agent", "Stop"),
        confirm: on("confirm_stopped", "Confirm it exited") };
  const row = h("button", { type: "button", className: "row", onclick: () => { opened = opened === a.id ? null : a.id; renderAgents(); } },
    face(a.provider, a.seat), h("span", {}, h("span", { className: "top" }, h("span", {}, a.name), h("span", { className: "state" })), h("span", { className: "doing" })));
  const about = `${PROVIDER[a.provider]}, ${a.profile} account.${a.kind === "attached" ? "" : ` ${MODE[a.mode][1]}`}`;
  const el = h("li", { className: `agent ${a.kind}`, ariaLabel: `Agent ${a.name}` }, row,
    h("div", { className: "more" }, h("p", {}, about), h("div", { className: "buttons" }, ...Object.values(buttons))), error);
  el.buttons = buttons;
  return el;
}

function updateAgent(el, a) {
  const [mood, word, doing] = stateOf(a), lost = !a.exit_confirmed && !a.launched, open = opened === a.id;
  redraw(el.querySelector(".face"), a.provider, a.seat, mood);
  put(el.querySelector(".state"), word);
  el.querySelector(".state").dataset.mood = mood;
  put(el.querySelector(".doing"), doing);
  el.classList.toggle("open", open);
  el.querySelector(".row").ariaExpanded = String(open);
  el.querySelector(".more").hidden = !open;
  const { start, interrupt, stop, confirm, revoke } = el.buttons;
  if (revoke) return enable(revoke, a.has_token);
  enable(start, !a.launched && !lost && ["stopped", "refused"].includes(a.state));
  enable(interrupt, a.state === "running");
  enable(stop, a.launched);
  enable(confirm, lost);
  confirm.hidden = !lost;
}

function showToken(token) {
  $("issued-config").textContent = `[mcp_servers.agent-room]\nurl = "${location.origin}/mcp/room"\nhttp_headers = { Authorization = "Bearer ${token}" }\n`;
  $("issued").showModal();
}

const forget = () => { $("issued-config").textContent = ""; };
$("issued").onclose = forget;  // Escape closes it too
$("issued-done").onclick = () => { forget(); $("issued").close(); };  // the close event comes only later

// ---- dialogs and their forms

for (const el of document.querySelectorAll("[data-opens]")) el.onclick = () => $(el.dataset.opens).showModal();
for (const el of document.querySelectorAll("[data-closes]")) el.onclick = () => el.closest("dialog").close();
for (const el of document.querySelectorAll("#live dialog")) el.onclose = () => { for (const line of el.querySelectorAll(".error")) put(line, ""); };

const agentForm = $("new-agent").querySelector("form");

function renderForms() {
  const locked = Object.fromEntries(state.profiles.filter((p) => p.locked).map((p) => [p.provider, p]));
  sync($("programs"), Object.keys(PROVIDER).map((id) => ({ id })),
    ({ id }) => h("label", {}, h("input", { type: "radio", name: "account", required: true }), PROVIDER[id]),
    (el, { id }) => {
      el.firstChild.disabled = !locked[id];
      el.firstChild.value = locked[id] ? `${id}/${locked[id].name}` : "";
    });
  $("no-programs").hidden = Object.keys(locked).length > 0;
  renderNewAgent();

  if (!state.profiles.length) $("add-account").open = true;
  const order = Object.keys(PROVIDER), profiles = state.profiles.toSorted((a, b) => order.indexOf(a.provider) - order.indexOf(b.provider));
  sync($("profiles"), profiles, (p) => {
    const error = alertLine(), name = `${PROVIDER[p.provider]} ${p.name}`;
    const approve = button("Approve", () => act("lock_provider", { provider: p.provider, profile_name: p.name }, error),
      { ariaLabel: `Approve ${name}`, className: "line" });
    return h("li", { ariaLabel: name }, face(p.provider, null, "none"), h("b", {}, PROVIDER[p.provider]), h("span", {}, p.name),
      h("span", { className: "approved" }, "Approved"), approve, h("code", {}, p.binary_path || "no CLI program set"), error);
  }, (el, p) => {
    el.querySelector(".approved").hidden = !p.locked;
    el.querySelector("button").hidden = Boolean(p.locked);
  });
}

function renderNewAgent() {  // what the form would make, as it is filled in
  const { account, kind, mode, name } = agentForm.elements, programs = [...account].filter((el) => el.value);
  if (!account.value && programs.length) (programs.find((el) => el.value.startsWith("codex/")) ?? programs[0]).checked = true;
  agentForm.querySelector(".solid").disabled = !account.value;  // no account is approved yet
  const provider = account.value.split("/")[0] || "codex", called = name.value.trim() || "tester";
  $("attached").hidden = provider !== "codex";
  if (provider !== "codex") kind.checked = false;
  $("modes").hidden = kind.checked;
  $("attached-help").hidden = !kind.checked;
  put($("new-line"), kind.checked ? `${called} is a Codex Desktop session that you open.` : `${called} runs on ${PROVIDER[provider]} and ${MODE[mode.value][0]}.`);
  if (!$("new-face").firstChild) $("new-face").append(face(provider, 0));
  redraw($("new-face").firstChild, provider, state.agents.length, "idle");  // the color it will have
}

for (const el of $("modes").querySelectorAll("label")) el.querySelector("span").append(MODE[el.querySelector("input").value][1]);
agentForm.oninput = renderNewAgent;

const GIVEN = {  // what each form gives its action
  create_agent: ({ account, ...rest }) => ({ kind: "spawned", ...rest, room_id: state.room, provider: account.split("/")[0], profile_name: account.split("/")[1] }),
  create_room: (given) => ({ ...given, auto_turn_budget: Number(given.auto_turn_budget) }),
  add_profile: (given) => given,
};
const THEN = {
  create_agent: ([, token]) => {
    $("new-agent").close();
    renderNewAgent();
    if (token) showToken(token);
  },
  create_room: (id) => {
    $("new-room").close();
    show(id);
  },
};
for (const form of document.querySelectorAll("form[data-action]")) {
  form.onsubmit = async (event) => {
    event.preventDefault();
    if (form.busy) return;
    form.busy = true;
    const action = form.dataset.action;
    const answer = await act(action, GIVEN[action](Object.fromEntries(new FormData(form))), form.querySelector(".error"));
    form.busy = false;
    if (!answer) return;  // refused: what was typed stays
    form.reset();
    THEN[action]?.(answer.result);
  };
}

// ---- the conversation

const drafts = new Map(), skipped = new Set();  // skipped: agents the human took off the recipients
const log = $("log");
let following = true;  // the newest is in view, and is kept there

log.onscroll = () => { following = log.scrollHeight - log.scrollTop - log.clientHeight < 40; };
const follow = new ResizeObserver(() => { if (following) log.scrollTop = log.scrollHeight; });
follow.observe(log);
follow.observe(log.firstElementChild);

function renderMessages() {
  const lines = [], answers = [...state.answers];  // both in order of time; a decision goes before the first message that is later
  const answered = (until) => { while (answers.length && !(answers[0].decided_at > until)) lines.push({ id: `a${answers[0].id}`, answer: answers.shift() }); };
  for (const m of state.messages) {
    answered(m.created_at);
    const last = lines.at(-1)?.message;
    lines.push({ id: `m${m.id}`, message: m, follows: m.kind === "reasoning" && last !== undefined && last.sender === m.sender });
  }
  answered(undefined);
  const fresh = $("messages").children.length > 0 && !$("log").hidden;
  sync($("messages"), lines, (line) => {
    const el = line.answer ? makeAnswer(line.answer) : makeMessage(line.message);
    if (fresh) el.classList.add("new");
    return el;
  }, (el, line) => {
    el.classList.toggle("follows", Boolean(line.follows));
    if (line.message) updateMessage(el, line.message);
  });
  $("older").hidden = !state.older;
  $("log").hidden = !lines.length;
  $("start").hidden = lines.length > 0;
  $("spacer").hidden = lines.length > 0 || viewed !== null;  // a request is always at the bottom, so that its buttons stay put
  if (!lines.length) renderStart();
}

function makeMessage(m) {
  const mine = m.sender_kind === "human", by = state.agents.find((a) => a.name === m.sender);
  const line = h("span", { className: "status" }, h("span", { className: "delivery" }), time(m.created_at));
  if (mine) return h("li", { className: "message from-human" }, h("b", { className: "unseen" }, "You"), h("p", { className: "body" }, m.body), line);
  if (!by) return h("li", { className: "message from-hub" }, h("b", {}, "Agent Room"), " ", h("p", { className: "body" }, m.body), " ", line);
  const el = h("li", { className: "message from-agent" }, face(by.provider, by.seat),
    h("div", { className: "head" }, h("b", { className: "who" }, m.sender), h("span", { className: "to-whom" }, `to ${list(m.to.map(([name]) => name)) || "you"}`), line),
    m.kind === "reasoning" ? reasoning(JSON.parse(m.body)) : h("p", { className: "body" }, m.body));
  el.dataset.seat = color(by.seat);
  return el;
}

function updateMessage(el, m) {
  const names = (wanted) => m.to.filter(([, is]) => is === wanted).map(([name]) => name).join(", ");
  const queued = names("queued"), delivered = names("delivered");
  const said = !queued && delivered && m.sender_kind === "agent" ? "Delivered"
    : [delivered && `Delivered to ${delivered}`, queued && `Queued for ${queued}`].filter(Boolean).join(". ");
  put(el.querySelector(".delivery"), said && `${said}, `);
}

function reasoning(said) {
  const part = (name, value) => value?.length ? [h("dt", {}, name), h("dd", {}, Array.isArray(value) ? h("ul", {}, ...value.map((v) => h("li", {}, v))) : value)] : [];
  return h("details", { className: "reasoning" }, h("summary", {}, icon("more"), h("span", {}, `Reasoning${said.ask ? " with an ask" : ""}`)),
    h("dl", {}, ...part("Summary", said.summary), ...part("Claim", said.claim), ...part("Why", said.why),
      ...part("Evidence", said.evidence), ...part("Assumes", said.assumptions), ...part("Ask", said.ask)));
}

function makeAnswer(r) {
  const { what, by, why } = said(r), code = h("code");
  const verb = r.what ? WANTS[r.kind]?.[2] ?? "use" : "use";
  code.append(visible(r.what || r.tool));
  const el = h("li", { className: "entry" }, icon(r.status === "allowed" ? "run" : "no"), h("b", { className: "who" }, r.agent), " ", h("span", {}, `asked to ${verb}`),
    " ", code, " ", h("span", { className: "by" }, `${what} ${by}${why ? `: ${why}` : ""}`));
  el.dataset.seat = color(r.seat);
  return el;
}

$("older").onclick = () => { limit += 200; refresh(); };

// ---- a room where nothing has happened yet

function renderStart() {
  const r = here(), approved = Object.fromEntries(state.profiles.filter((p) => p.locked).map((p) => [p.provider, p.name]));
  const names = state.agents.map((a) => a.name), awake = state.agents.filter((a) => a.launched || a.state === "attached");
  sync($("seats"), r ? Object.keys(PROVIDER).map((id) => ({ id })) : [], ({ id }) => {
    const el = button("", async () => {
      const agent = state.agents.find((a) => a.provider === id);
      if (!agent && !el.account) return $("accounts").showModal();
      const made = agent ?? await act("create_agent", { room_id: state.room, name: id, provider: id, profile_name: el.account, mode: "strict" }, $("start-error"));
      if (made) await act("start_agent", { agent_id: agent ? agent.id : made.result[0] }, $("start-error"));
    }, { className: "seat" });
    el.append(face(id, null, "off"), h("span", {}, PROVIDER[id]), h("span", { className: "small" }));
    return el;
  }, (el, { id }) => {
    const a = state.agents.find((one) => one.provider === id), [mood, word] = a ? stateOf(a) : ["off", ""];
    const asleep = !a || ["Stopped", "Refused"].includes(word);
    el.account = approved[id];
    redraw(el.querySelector(".face"), id, asleep ? null : a.seat, mood);
    put(el.querySelector(".small"), !a && !approved[id] ? "Needs an account" : asleep ? "Click to wake up" : ["Idle", "Working", "Attached"].includes(word) ? "In the room" : word);
    el.ariaPressed = String(!asleep);
    enable(el, asleep);
  });
  const step = $("next-step");
  step.hidden = Boolean(r);
  if (!r) {
    const first = !Object.keys(approved).length;
    put($("hello"), first ? "First, an account" : "Next, a room");
    put($("hello-more"), first ? "Start under Accounts: add one and approve it. Then make a room and add an agent." : "Make a room for a project. Then add agents to it.");
    put(step, first ? "Accounts" : "New room");
    step.dataset.opens = first ? "accounts" : "new-room";
    return;
  }
  const careful = awake.every((a) => a.kind === "spawned" && a.mode !== "workspace"), many = awake.length > 1;
  put($("hello"), !names.length ? `Who's working on ${r.name}?` : names.length === 1 ? `What should ${names[0]} do first?` : "What should they do first?");
  put($("hello-more"), !names.length ? "Wake up one or more. They ask before they change anything."
    : !awake.length ? `${list(names)} ${names.length > 1 ? "are" : "is"} not running yet. Start them here or in the sidebar.`
    : `${list(awake.map((a) => a.name))} ${many ? "are" : "is"} ready${careful ? ", and will ask before changing anything" : ""}.`);
}

// ---- the composer

const recipients = () => state.agents.filter((a) => !skipped.has(a.id)).map((a) => a.name);

function renderComposer() {
  const r = here();
  $("composer").hidden = !r;
  if (!r) return;
  $("composer").dataset.paused = r.paused;
  put($("credits-text"), r.paused ? `Paused: the agents took their ${plural(r.auto_turn_budget, "turn")} without you. Write to them or resume.`
    : `Agents can take ${plural(r.auto_turns_left, r.auto_turns_left < r.auto_turn_budget ? "more turn" : "turn")} before they wait for you.`);
  $("credits-text").title = `${r.auto_turns_left} of ${r.auto_turn_budget} left`;
  $("resume").hidden = !r.paused;
  put($("to-label"), state.agents.length ? "To" : "Nobody here yet");
  sync($("to"), state.agents, (a) => h("label", { className: "chip" },
    h("input", { type: "checkbox", checked: !skipped.has(a.id), onchange: (e) => { e.target.checked ? skipped.delete(a.id) : skipped.add(a.id); renderSend(); } }),
    face(a.provider, a.seat), a.name), (el, a) => redraw(el.querySelector(".face"), a.provider, a.seat, stateOf(a)[0]));
  renderSend();
}

function renderSend() {
  const to = recipients();
  $("text").placeholder = !state.agents.length ? "Add an agent first" : !to.length ? "Pick who this is for"
    : `Message ${to.length > 1 && to.length === state.agents.length ? "everyone" : list(to)}`;
  $("send").disabled = !to.length || !$("text").value.trim();
}

$("resume").onclick = () => act("resume_room", { room_id: state.room }, $("composer").querySelector(".error"));
$("text").oninput = renderSend;
$("text").onkeydown = (event) => {
  if (event.key === "Enter" && (event.metaKey || event.ctrlKey) && !event.isComposing) $("composer").requestSubmit();
};
$("composer").onsubmit = async (event) => {
  event.preventDefault();
  const form = event.target, box = $("text"), text = box.value, sentFrom = state.room, to = recipients();
  if (form.busy || !text.trim() || !to.length) return;
  form.busy = true;
  const sent = await act("post", { room_id: sentFrom, to, text }, form.querySelector(".error"));
  form.busy = false;
  if (!sent) return;
  if (state.room !== sentFrom) drafts.delete(sentFrom);
  else if (box.value === text) {  // else more was typed meanwhile
    if (document.activeElement === $("send")) box.focus();  // it is about to be off
    box.value = "";
    renderSend();
  }
};

// ---- permission requests
//
// All of them are in one scrolling area above the composer, oldest first. It is as high as the request in view, so
// that one looks as if it were alone. Nothing but the human moves it: an arrival goes below, and a decided request
// keeps its place and its size. It leaves later, while neither the pointer nor the keyboard is there. So whatever
// takes its place never has its Allow button under a pointer that has just answered.

const announced = new Set(), strips = $("strips"), STAYS = 4000;  // ms a decided request is shown at least
let viewed = null;  // the request in view

const cards = () => [...$("cards").children];
const measure = new ResizeObserver(fit);

function fit() {
  if (viewed) strips.style.height = `${viewed.offsetHeight + 10}px`;  // 10: the space under it
  settle();
}

function view(el) {
  measure.disconnect();
  viewed = el ?? null;
  strips.hidden = !viewed;
  if (!viewed) return;
  measure.observe(viewed);
  measure.observe(strips);  // the window may leave it less room, or more
  strips.style.height = `${viewed.offsetHeight + 10}px`;
  strips.scrollTop = viewed.offsetTop;
}

function settle() {
  const waiting = cards().filter((el) => !el.dataset.outcome), long = viewed !== null && viewed.offsetHeight > strips.clientHeight;
  const more = waiting.filter((el) => el !== viewed).length;
  $("queue").hidden = cards().length < 2 && !long;
  put($("queue-text"), [more && `${plural(more, "more request")} ${more > 1 ? "wait" : "waits"} for you.`, long && "Scroll to see all of this one."].filter(Boolean).join(" "));
  $("next").hidden = !more;
  $("clear").hidden = waiting.length === cards().length;
}

function renderCards(waiting) {
  document.title = waiting.length ? `(${waiting.length}) Agent Room` : "Agent Room";
  const shown = new Set(cards().map((el) => el.dataset.key));
  sync($("cards"), state.requests.filter((r) => r.waiting || shown.has(String(r.id))), makeCard, updateCard);  // by id: a new one is always last
  if (!viewed?.isConnected) view(cards()[0]);
  settle();
  const fresh = waiting.filter((r) => !announced.has(r.id));
  fresh.forEach((r) => announced.add(r.id));
  if (fresh.length) put($("news"), fresh.map((r) => `Request ${r.id}: ${r.agent} in ${r.room} asks to use ${r.tool}.`).join(" "));
}

function clear(done) {  // take these away; the one in view stays where it is on the screen
  const offset = viewed && strips.scrollTop - viewed.offsetTop;
  done.forEach((el) => el.remove());
  if (viewed?.isConnected) strips.scrollTop = viewed.offsetTop + offset;
  else view(cards().find((el) => !el.dataset.outcome) ?? cards()[0]);
  settle();
  refresh();
}

setInterval(() => {
  const done = cards().filter((el) => el.dataset.outcome && performance.now() - el.decided > STAYS);
  const inUse = strips.matches(":hover") || strips.querySelector(":focus-visible");
  if (done.length && !inUse) clear(done);
}, 500);

$("clear").onclick = () => clear(cards().filter((el) => el.dataset.outcome));
$("next").onclick = () => {
  const all = cards(), after = all.slice(all.indexOf(viewed) + 1);
  view([...after, ...all].find((el) => !el.dataset.outcome && el !== viewed) ?? viewed);
  settle();
  viewed.focus({ preventScroll: true });
};
strips.addEventListener("focusin", ({ target }) => {  // the keyboard went on to another request: show all of that one
  const card = target.closest(".strip");
  if (card && card !== viewed && target.matches(":focus-visible")) {
    view(card);
    settle();
    target.scrollIntoView({ block: "nearest" });
  }
});

function fields(input, main, kind) {
  const el = h("dl", { className: "input" });
  for (const [name, text] of input) {
    const key = h("dt"), value = h("dd");
    key.append(visible(name));
    value.append(text ? visible(text) : h("i", {}, "empty"));
    if (name === main) value.className = "main";  // what it is about needs no label for the eye
    else if (name === "description" && kind === "command") value.className = "reason";
    if (value.className) key.className = "unseen";
    el.append(key, value);
  }
  return el;
}

function tool(r) {
  const el = h("code", { className: "tool" });
  el.append(visible(r.tool));
  return el;
}

function makeCard(r) {
  const note = h("input", { maxLength: 500, autocomplete: "off" }), noting = h("label", { className: "note", hidden: true }, `Note to ${r.agent}`, note);
  const remember = h("select", {}, h("option", { value: "" }, "just this one"), h("option", { value: "agent" }, `every time ${r.agent} asks`),
    h("option", { value: "room" }, `every time in ${r.room}`), h("option", { value: "global" }, "every time, everywhere"));
  const error = alertLine(), outcome = h("p", { className: "outcome", tabIndex: -1 });
  const decide = (allow) => async () => {
    const scope = allow && r.redacted ? null : remember.value || null;
    el.mine = true;
    await act("decide", { rid: r.id, allow, remember: scope, note: note.value }, error);
  };
  const add = h("button", { type: "button", className: "plain", ariaExpanded: "false", onclick: () => {
    noting.hidden = !noting.hidden;
    note.value = "";
    add.ariaExpanded = String(!noting.hidden);
    put(add, noting.hidden ? "Add a note" : "Remove note");
    if (!noting.hidden) note.focus();
  } }, "Add a note");
  const wants = r.main ? WANTS[r.kind]?.[0] : null;
  const el = h("li", { className: "strip", tabIndex: -1 },
    h("div", { className: "strip-head" }, face(r.provider, r.seat, "wait"),
      h("h3", {}, h("span", { className: "who" }, r.agent), h("span", { className: "elsewhere" }), ` wants to ${wants ?? "use this tool"}`), h("span", {}, `${PROVIDER[r.provider]}, ${MODE[r.mode][0]}`)),
    fields(r.input, r.main, r.kind), h("p", { className: "how" }, tool(r), ` in ${r.room}, `, time(r.created_at)),
    r.redacted ? h("p", { className: "redacted" },
      "Part of this looked like a credential and is hidden. An allow counts for this one request only, because the hidden part could differ next time.") : "",
    noting, error,
    h("div", { className: "strip-foot" },
      h("div", { className: "choice" }, h("label", {}, r.redacted ? "Remember a denial" : "Answer for", h("span", { className: "select" }, remember, icon("down"))), add,
        button("Deny", decide(false), { className: "deny" }), button("Allow", decide(true), { className: "allow solid" })), outcome));
  el.dataset.seat = color(r.seat);
  return el;
}

function said(r) {
  const what = { allowed: "Allowed", denied: "Denied", expired: "Withdrawn", pending: "No longer waiting" }[r.status];
  const by = r.decided_by === "human" ? "by you" : r.decided_by?.startsWith("rule:") ? `by rule ${r.decided_by.slice(5)}` : "by Agent Room";
  return { what, by, why: r.reason && !["allowed by the human", "denied by the human"].includes(r.reason) ? r.reason : "" };
}

function updateCard(el, r) {
  // From a room that is not open: say which. It may have an agent of the same name and face as this one.
  const away = r.room !== here()?.name, elsewhere = el.querySelector(".elsewhere");
  el.ariaLabel = `Request ${r.id} from ${r.agent}${away ? ` in ${r.room}` : ""}`;
  if (away !== elsewhere.hasChildNodes()) elsewhere.replaceChildren(...(away ? [" in ", h("b", {}, r.room)] : []));
  if (r.waiting || el.dataset.outcome) return;
  const { what, by, why } = said(r), outcome = el.querySelector(".outcome");
  el.dataset.outcome = r.status;
  el.decided = performance.now();
  for (const part of el.querySelectorAll(".choice, .note")) part.inert = true;  // they keep their place, so nothing moves
  outcome.append(h("span", {}, h("b", {}, what), ` ${by}${why ? `: ${why}` : ""}`));
  if (el.mine && [document.body, null].includes(document.activeElement)) outcome.focus({ preventScroll: true });  // where the pressed button was
}

// ---- decisions and rules

function renderRecord() {
  $("no-decisions").hidden = state.decisions.length > 0;
  sync($("decisions"), state.decisions, (r) => {
    const { what, by, why } = said(r), code = h("code");
    code.append(visible(r.input.find(([name]) => name === r.main)?.[1] || r.tool));
    return h("li", {}, h("details", {}, h("summary", {}, icon("more"), h("span", {}, code, `${what} ${by}, ${r.agent}, `, tool(r)), time(r.decided_at)),
      fields(r.input, r.main, r.kind), why ? h("p", { className: "why" }, why) : ""));
  });
  $("no-rules").hidden = state.rules.length > 0;
  sync($("rules"), state.rules, (r) => {
    const scope = r.scope === "global" ? "Everywhere" : r.scope === "room" ? `In ${r.name}` : `For ${r.name} in ${r.home}`;
    return h("li", { ariaLabel: `Rule ${r.id}` }, h("b", { className: r.decision }, r.decision === "allow" ? "Allow" : "Deny"),
      h("div", { className: "subject" }, fields(r.input, r.main, r.kind), h("p", {}, `${scope}, `, tool(r))),
      button("Remove", () => act("revoke_rule", { rule_id: r.id }, $("rules-error")), { className: "line" }));
  });
}

listen();
