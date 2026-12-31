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
    out.append(text.slice(at, index), h("mark", { title: "a character you can't see" }, hex.length > 4 ? `\\u{${hex}}` : `\\u${hex.padStart(4, "0")}`));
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
  return h("time", { dateTime: at, title: when.toLocaleString() }, clock(when));
}
const clock = (when) => when.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });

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

// An agent's character: its place in the room says which of the nine it is, and its mood how that one looks. The look draws it.
function face(seat, mood = "idle") {
  const el = h("span", { className: "face", ariaHidden: "true" });
  redraw(el, seat, mood);
  return el;
}

function redraw(el, seat, mood) {
  Object.assign(el.dataset, { seat: color(seat), mood });
}

const color = (seat) => seat === null ? "none" : String(seat % 9);

// ---- talking to the hub ----------------------------------------------------------------

let state = null, room = Number(location.hash.slice(1)) || 0, limit = 200;
let connected = false, reading = false, again = false, unsaved = false;  // the last: a file in the editor
const developer = () => import("./developer.js");  // the Developer look's files, editor and terminals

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

let left = null;  // where the human was writing. A field that is off loses the keyboard, and the browser does not give it back

function offline(why) {
  if (why && !$("live").disabled) left = document.activeElement.closest("textarea");
  $("live").disabled = Boolean(why);
  if (!why && document.activeElement === document.body) left?.focus();
  if (!why) left = null;
  $("offline").hidden = !why;
  put($("offline"), why);
  if (why) for (const el of document.querySelectorAll("#live dialog[open]")) el.close();  // it would cover this; what was typed stays
}

const LOST = "Disconnected. What you see may be old, and nothing here works right now. "
  + "If you restarted Agent Room, open the new address in its terminal.";
const STRANGER = "This tab is not signed in. Open the address in Agent Room's terminal; press Enter there for a new one.";

async function listen() {  // not an EventSource, which cannot send the secret
  for (;;) {
    try {
      const answer = await call("changes");
      if (answer.ok) {
        const stream = answer.body.pipeThrough(new TextDecoderStream()).getReader();
        connected = true;
        for (let part, rest = ""; !(part = await stream.read()).done;) {
          const events = (rest + part.value).split("\n\n"), printed = "event: terminal\ndata: ";
          rest = events.pop();
          for (const event of events) if (event.startsWith(printed)) developer().then((panes) => panes.print(JSON.parse(event.slice(printed.length))));
          if (events.some((event) => !event.startsWith(printed))) refresh();
        }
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
    const asked = room, cards = [...$("cards").children].map((el) => el.dataset.key);
    const lines = following || room !== state?.room ? limit : Math.max(limit, shown.lines.length);  // who reads back has more of them on the page
    let next = null;
    try {
      const answer = await call(`state?room=${room}&limit=${lines}&cards=${cards}`);
      if (answer.ok) next = await answer.json();
    } catch { /* the end of the stream says so */ }
    if (!connected) continue;  // that has been shown; it reads again once the stream is back
    if (asked !== room) continue;  // the human has opened another room meanwhile, and that one is read next
    if (next) render(next);
    else setTimeout(refresh, 2000);
    offline(next ? "" : LOST);
  }
  reading = false;
}

// One action of the human's. Returns the hub's answer, or null after showing why there is none.
async function act(action, args, error, signal) {
  put(error, "");
  try {
    const answer = await call(action, { method: "POST", body: JSON.stringify(args), signal });
    const said = await answer.json();
    if (answer.ok) return said;
    put(error, said.error);
  } catch {
    put(error, "Agent Room did not answer. Once the page is connected again, it shows what really happened.");
  }
  return null;
}

// A button that does one thing, once at a time.
function button(label, run, props = {}) {
  const el = h("button", { type: "button", ...props }, label);
  el.onclick = async (event) => {
    if (el.busy) return;
    el.busy = el.disabled = true;
    try { await run(el, event); } finally {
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
  "read-only": ["can't edit files", "Can't edit files, but a command you allow can still change them. Asks before any command that could change something. Reads this project without asking. Codex can also read your files outside it without asking."],
  "strict": ["asks before changes", "Asks before anything that could change something. Reads this project without asking. Codex can also read your files outside it without asking."],
  "workspace": ["edits files in this project", "Edits files and runs commands in this project without asking. Asks before it changes your files outside the project, and before a command goes online. Can read your files outside the project without asking."],
  "turbo": ["decides by itself", "Works without asking you, also online and outside this project, with your rights on this Mac. Still asks before it spends money, publishes, deletes, or uses a login, your connected services or an administrator's rights. Agent Room knows these by their words, so one can slip through. With the real AIs on, Turbo works in a sandbox instead."],
};
// Whether Turbo can't even be asked for. While the sandbox is tried, or if it did not hold, it can: the hub refuses, and tries it again.
const noTurbo = () => Boolean(state.no_turbo?.startsWith("with the real AIs on"));
const BOXED = "Works without asking you, in a sandbox: on its own copy of the project, without the internet, your other files or your logins. It can install packages from npm and PyPI, and asks for versions that are at least three days old. What it commits comes into your project only when you bring it back.";
const ONLY_TURBO = "This Mac account is an administrator's, so real AIs only work with Turbo here, in the sandbox. For the other three, use a standard Mac account.";
const MODELS = {  // what the dialog offers besides the program's own choice. shortcut: written down here; ask the programs when a list goes out of date
  claude: { fable: "Fable", opus: "Opus", sonnet: "Sonnet", haiku: "Haiku" },
  codex: { "gpt-6.3-astra": "GPT-6.3-Astra", "gpt-6.2-sol": "GPT-6.2-Sol", "gpt-6.2-astra": "GPT-6.2-Astra", "gpt-6.1-sol": "GPT-6.1-Sol", "gpt-6.1-terra": "GPT-6.1 Terra" },
};
const THINKING = { low: "low", medium: "medium", high: "high", xhigh: "very high", max: "the highest" };
const WANTS = {  // what a request is for: on the request, beside the agent, and in the conversation
  command: ["run this", "run a command", "run"],
  file_change: ["change this file", "change a file", "change"],
  delete: ["delete this file", "delete a file", "delete"],
  move: ["move this file", "move a file", "move"],
  file_read: ["read this", "read something", "read"],
  network: ["go online for this", "go online", "go online for"],
  verify: ["use this tool", "run the tests", "test"],
};

const wants = (r) => WANTS[r.kind === "file_change" && WANTS[r.tool] ? r.tool : r.kind];  // Antigravity asks for the last two by name
const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const list = (names) => names.length < 2 ? names.join("") : `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`;
const here = () => state.rooms.find((r) => r.id === state.room);

function render(next) {
  const moved = next.room !== state?.room;
  if (state && moved) drafts.set(state.room, [$("text").value, $("until").value]);
  state = next;
  if (moved) {
    [$("text").value, $("until").value] = drafts.get(state.room) ?? ["", ""];
    following = true;
    was = "";
  }
  room = state.room ?? 0;
  if (state.live) {
    put($("simulated"), "The real Claude Code and Codex are on. They use the login you gave them. With an API key every call costs money.");
    put($("binary-help"), "Leave this and the settings directory empty to use the program and login that doctor checks.");
    const modes = [...$("modes").querySelectorAll("input")], turbo = modes.at(-1), why = state.no_turbo;
    for (const el of modes) el.disabled = el === turbo ? noTurbo() && !state.only_turbo : state.only_turbo;  // the only one that is left can be asked for: the hub says why not
    if (modes.find((el) => el.checked).disabled) turbo.form.elements.mode.value = state.only_turbo ? "turbo" : "workspace";
    put(turbo.parentElement.querySelector("span"), why ? `Not now: ${why}.` : BOXED);
    put($("only-turbo"), state.only_turbo ? ONLY_TURBO : "");
    $("needs-git").hidden = !state.only_turbo;
  }
  const ready = state.profiles.some((p) => p.locked && !p.binary_path);  // the app has turned the real ones on before
  $("turn-on").hidden = $("real").hidden ||= state.live;
  put($("real"), ready ? "Turn on the real AIs" : "Connect a real AI");
  $("real").onclick = () => ready ? $("turn-on").click() : $("accounts").showModal();
  renderLook();
  renderCards(state.requests.filter((r) => r.waiting));
  renderRooms();
  renderAgents();
  renderForms();
  renderTests();
  renderMessages();
  renderComposer();
  renderRecord();
  if (state.look === "developer") developer().then((panes) => panes.render());
  offer();  // when everything around the requests has its size
  follow();  // and last, when the conversation has its own
}

// ---- looks

function renderLook() {
  for (const el of document.querySelectorAll("[data-look]")) el.ariaPressed = String(el.dataset.look === state.look);
  const file = `looks/${state.look}.css`;
  if ($("look").getAttribute("href") !== file) $("look").setAttribute("href", file);
}
$("look").onload = () => { view(viewed); };  // everything has moved: a press counts again once the screen shows it
for (const el of document.querySelectorAll("[data-look]")) el.onclick = () => act("set_look", { name: el.dataset.look }, $("look-error"));

// ---- rooms

function renderRooms() {
  const r = here();
  $("no-rooms").hidden = state.rooms.length > 0;
  $("crew").hidden = !r;
  put($("here"), r?.name ?? "Agent Room");
  put($("path"), r?.project_path ?? "");
  $("path").title = r?.project_path ?? "";
  sync($("rooms"), state.rooms, makeRoom, (el, one) => {
    const asks = state.requests.filter((w) => w.waiting && w.room === one.name).length;
    const word = el.querySelector(".state"), from = { human: "You", hub: "Agent Room" }[one.last_from] ?? one.last_from;
    word.dataset.mood = asks ? "wait" : one.working ? "work" : "idle";
    put(word, asks ? `Needs you${asks > 1 ? ` (${asks})` : ""}` : one.working ? "Working" : "");
    put(el.querySelector(".doing"), one.last_run ? `${from}: ${verdict({ state: one.last_run, reason: one.last_reason })[0]}` : one.last !== null ? `${from}: ${one.last}` : one.members ? "Ready when you are" : "Nobody here yet");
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

// Its mood, its state in a word, and a line about it. All of it is what the hub knows.
function stateOf(a) {
  const asks = state.requests.find((r) => r.waiting && r.agent === a.name && r.room === here().name);
  if (!a.exit_confirmed && !a.launched) return ["off", "Not confirmed",  // an earlier hub never saw this process end
    "Agent Room could not see this agent's process end. Make sure it's really gone, then confirm. Only then can it start again."];
  if (asks) return ["wait", "Needs you", `Wants to ${(wants(asks) ?? ["", "use a tool"])[1]}`];
  if (a.kind === "attached") return a.state === "attached" ? ["idle", "Attached", ATTACHED] : ["off", "Cut off", `${a.reason ?? ""} (${ATTACHED})`];
  return {
    starting: ["work", "Starting", "Starting up"],
    idle: a.until ? ["work", "Working", state.runs.some((r) => r.agent === a.name && UNFINISHED.includes(r.state)) ? "Its work is being tested" : "Between two turns"]
      : ["idle", "Idle", "Ready"],
    running: ["work", "Working", a.until ? `Until it's done, or ${clock(new Date(a.until * 1000))}` : "On it"],
    stopping: ["work", "Stopping", a.reason ?? "Shutting down"],
    refused: ["off", "Refused", a.reason ?? ""],
  }[a.state] ?? ["off", "Stopped", a.reason ?? "Not started yet"];
}

function workplace(a) {
  if (a.kind === "attached") return "Works in the folder that you opened it in.";
  if ("box" in a) return a.branch ? `Works in the sandbox, on its own copy of the project. "Bring its work back" puts what it has committed on the branch ${a.branch} of your project. Your files stay as they are until you merge that.`
    : "Gets its own copy of the project when it first starts.";
  if (a.branch) return `Works on a branch of its own, ${a.branch}.`;
  return here().repository ? "Gets a branch of its own when it first starts." : "Shares the project folder with you and with the others here.";
}

const brain = (a) => [a.model && `Model: ${MODELS[a.provider]?.[a.model] ?? a.model}.`, a.effort && `Thinking: ${THINKING[a.effort]}.`, a.lead && "Can add more agents like itself."].filter(Boolean).join(" ");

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
        bring: on("bring_back", "Bring its work back", ({ branch, commit }) => {
          put($("news"), `The work of ${a.name} up to commit ${commit.slice(0, 12)} is on the branch ${branch} now.`);
          if (document.activeElement === document.body) setTimeout(() => buttons.bring.focus({ preventScroll: true }));  // it was off, and that took the keyboard away
        }),
        confirm: on("confirm_stopped", "Confirm it exited") };
  const row = h("button", { type: "button", className: "row", onclick: () => { opened = opened === a.id ? null : a.id; renderAgents(); } },
    face(a.seat), h("span", {}, h("span", { className: "top" }, h("span", {}, a.name), h("span", { className: "state" })), h("span", { className: "second" }, h("span", { className: "on" }, PROVIDER[a.provider]), " ", h("span", { className: "doing" }))));
  const access = a.kind !== "attached" && h("select", { ariaLabel: `Access of ${a.name}` }, ...[...$("modes").querySelectorAll("label")].map((el) => h("option", { value: el.firstElementChild.value }, el.querySelector("b").textContent)));
  if (access) access.onchange = async () => {
    if (!await act("set_mode", { agent_id: a.id, mode: access.value }, error)) access.value = access.dataset.now;
  };
  const el = h("li", { className: `agent ${a.kind}`, ariaLabel: `Agent ${a.name}` }, row,
    h("div", { className: "more" }, h("p", {}, `${PROVIDER[a.provider]}, ${a.profile} account.`), access ? h("div", {}, h("label", { className: "access" }, "Access", access), h("p", { className: "can" })) : "", brain(a) && h("p", {}, brain(a)), h("p", { className: "workplace" }), h("div", { className: "buttons" }, ...Object.values(buttons))), error);
  el.buttons = buttons;
  return el;
}

function updateAgent(el, a) {
  const [mood, word, doing] = stateOf(a), lost = !a.exit_confirmed && !a.launched, open = opened === a.id;
  redraw(el.querySelector(".face"), a.seat, mood);
  put(el.querySelector(".state"), word);
  el.querySelector(".state").dataset.mood = mood;
  put(el.querySelector(".doing"), doing.replace("by the human", "by you"));
  put(el.querySelector(".workplace"), workplace(a));
  const access = el.querySelector(".access select");
  const settled = a.branch && ("box" in a || state.live);  // with the real AIs on, one with a copy of its own keeps Turbo, and one without never gets it
  if (access) {
    if (access.dataset.now !== a.mode) access.value = access.dataset.now = a.mode;
    put(el.querySelector(".can"), ("box" in a ? BOXED : MODE[a.mode][1])
      + (settled ? ` It has been started before, so it can't change ${"box" in a ? "from" : "to"} Turbo any more: add a new agent for that.` : ""));
  }
  for (const option of access?.options ?? []) {
    const turbo = option.value === "turbo";
    enable(option, !(turbo ? noTurbo() : state.only_turbo) && !(settled && turbo !== ("box" in a)));
  }
  el.classList.toggle("open", open);
  el.querySelector(".row").ariaExpanded = String(open);
  el.querySelector(".more").hidden = !open;
  const { start, interrupt, stop, bring, confirm, revoke } = el.buttons;
  if (revoke) return enable(revoke, a.has_token);
  bring.hidden = !("box" in a && a.branch);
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
    return h("li", { ariaLabel: name }, h("b", {}, PROVIDER[p.provider]), h("span", {}, p.name),
      h("span", { className: "approved" }, "Approved"), approve, h("code", {}, p.binary_path || (state.live ? "the program that doctor checks" : "no program set, so it can't start")), error);
  }, (el, p) => {
    el.querySelector(".approved").hidden = !p.locked;
    el.querySelector("button").hidden = Boolean(p.locked);
  });
}

function renderNewAgent() {  // what the form would make, as it is filled in
  const { account, kind, mode, name, count, model, auto } = agentForm.elements, programs = [...account].filter((el) => el.value);
  if (!account.value && programs.length) (programs.find((el) => el.value.startsWith("codex/")) ?? programs[0]).checked = true;
  agentForm.querySelector(".solid").disabled = !account.value;  // no account is approved yet
  const provider = account.value.split("/")[0] || "codex", called = name.value.trim() || "tester";
  $("attached").hidden = provider !== "codex";
  if (provider !== "codex") kind.checked = false;
  $("modes").hidden = kind.checked;
  $("attached-help").hidden = !kind.checked;
  for (const el of [count.parentElement, $("begin")]) el.hidden = kind.checked;
  $("brain").hidden = kind.checked || !MODELS[provider];
  if (model.dataset.provider !== provider) {
    model.dataset.provider = provider;
    model.replaceChildren(h("option", { value: "" }, "Default"), ...Object.entries(MODELS[provider] ?? {}).map(([value, text]) => h("option", { value }, text)));
  }
  $("effort").hidden = auto.checked;
  const many = !kind.checked && count.valueAsNumber > 1;
  agentForm.dataset.action = kind.checked ? "create_agent" : "create_agents";
  put(agentForm.querySelector(".solid"), many ? "Add agents" : "Add agent");
  put($("new-line"), kind.checked ? `${called} is a Codex Desktop session that you open.`
    : many ? `${called}-1, ${called}-2${count.value > 2 ? " and so on" : ""}: all the same, on ${PROVIDER[provider]}. Each ${MODE[mode.value][0]}.` : `${called} runs on ${PROVIDER[provider]} and ${MODE[mode.value][0]}.`);
  if (!$("new-face").firstChild) $("new-face").append(face(0));
  redraw($("new-face").firstChild, state.agents.length, "idle");  // the one it will be
}

for (const el of $("modes").querySelectorAll("label")) el.querySelector("span").append(MODE[el.querySelector("input").value][1]);
agentForm.oninput = renderNewAgent;

const onto = (account) => ({ room_id: state.room, provider: account.split("/")[0], profile_name: account.split("/")[1] });
const GIVEN = {  // what each form gives its action
  create_agent: ({ account, name, kind }) => ({ name, kind, ...onto(account) }),
  create_agents: ({ account, name, count, mode, model, effort, auto, lead }) => ({ name, mode, count: Number(count), ...onto(account),
    ...MODELS[account.split("/")[0]] && { model: model || null, effort: auto ? null : effort, lead: Boolean(lead) } }),
  create_room: ({ name, project_path, auto_turn_budget }) => ({ name, project_path, auto_turn_budget: Number(auto_turn_budget) }),
  add_profile: (given) => given,
  set_commands: (given) => ({ ...given, room_id: Number(commands.dataset.room) }),  // a room just made may not be on the page yet
  verify: ({ what, ref, outside }) => ({ room_id: state.room, ref: what || ref.trim(), ...outside && { outside: true }, shown: JSON.parse($("what-runs").dataset.shows) }),
};
const THEN = {
  create_agent: ([, token]) => {
    $("new-agent").close();
    renderNewAgent();
    if (token) showToken(token);
  },
  create_agents: (ids, { begin }) => {
    $("new-agent").close();
    renderNewAgent();
    if (begin) for (const agent_id of ids) act("start_agent", { agent_id }, h("p"));  // why one did not start is in its row
  },
  create_room: async (room_id, { setup_command, test_command }) => {
    $("new-room").close();
    show(room_id);
    if (!(setup_command + test_command).trim() || await act("set_commands", { room_id, setup_command, test_command }, commands.querySelector(".error"))) return;
    commands.dataset.room = room_id;  // refused: the room is there, and what was typed stays, where it can be put right
    for (const [name, typed] of Object.entries({ setup_command, test_command })) commands.elements[name].value = typed;
    $("tests").showModal();
  },
  set_commands: () => {
    $("commands").open = false;
    $("commands").firstElementChild.focus({ preventScroll: true });  // the button is folded away
  },
  verify: ({ run }) => {
    begun = run;
    test.elements.outside.checked = false;  // that is for one run
    renderTests();
  },
};
const freeze = (form, on) => { for (const el of form.querySelectorAll("label, #choose")) el.inert = on; };
for (const form of document.querySelectorAll("form[data-action]")) {
  form.onsubmit = async (event) => {
    event.preventDefault();
    if (form.busy) return;
    const mine = form.busy = new AbortController();
    const action = form.dataset.action, error = form.querySelector(".error"), given = Object.fromEntries(new FormData(form));
    if (given.project_path && (state.only_turbo || !given.project_path.startsWith("/"))) {  // an address: this can take minutes. Or a folder that may need git
      put(form.querySelector(".solid"), "Getting the project…");
      freeze(form, true);
      const got = await act("get_project", { address: given.project_path }, error, mine.signal);
      if (form.busy !== mine) return put(error, "");  // Cancel was pressed meanwhile. The project stays where it is
      freeze(form, false);
      put(form.querySelector(".solid"), "Create room");
      if (!got) { form.busy = false; return; }
      given.project_path = form.elements.project_path.value = got.result;
    }
    const answer = await act(action, GIVEN[action](given), error);
    form.busy = false;
    if (!answer) return refresh();  // refused: what was typed stays, and the page shows how things are by now
    if (action !== "verify") form.reset();  // that one often tests the same branch again
    THEN[action]?.(answer.result, given);
  };
}

$("new-room").addEventListener("close", () => {
  const form = $("new-room").querySelector("form");
  if (form.busy) form.busy.abort();  // the hub goes on. A browser has only six connections, and Stop needs one
  form.busy = false;
  freeze(form, false);
  put(form.querySelector(".solid"), "Create room");
});

// What only the Mac app can do. It hears of the wish by this address, opens no window for it, and asks the human in a box of its own.
// A folder that they have chosen it puts into the page's own address.
for (const id of ["choose", "connect", "real"]) $(id).hidden = !navigator.userAgent.includes("Electron");
for (const el of document.querySelectorAll("[data-asks]")) el.onclick = () => open(`agent-room:${el.dataset.asks}`);
onhashchange = () => {
  if (!location.hash.startsWith("#folder=")) return;
  $("new-room").querySelector("[name=project_path]").value = decodeURIComponent(location.hash.slice(8));
  history.replaceState(null, "", `#${room}`);
};

// ---- tests: what Agent Room runs itself, on a commit

const UNFINISHED = ["waiting", "queued", "running"], RECENT = 20;
const commands = $("commands").querySelector("form"), test = $("verify");
let picked = false;  // the human has said what to test. Else it is the first agent's branch, and that does not change while they look at it
let begun = null;  // the run that the human has just started: it comes into view when it is on the list

// How a run stands or has ended: in words, in what color, and why. It is told by the run alone: what the tested code printed may say anything.
function verdict({ state: is, reason, exit_code: code }) {
  const [step, out = ""] = reason?.split(/(?=, outside the sandbox$)/) ?? [];  // the hub says there if it was
  return {
    waiting: ["Tests wait for you", "wait"],
    queued: ["Tests queued", "work"],
    running: ["Tests running", "work"],
    passed: ["Tests passed", "ok", reason],
    failed: step === "setup" ? ["Setup failed", "bad", `exit status ${code}${out}, so the tests did not run`] : ["Tests failed", "bad", `exit status ${code}${out}`],
    "timed out": ["Tests timed out", "bad", { checkout: "during the checkout", setup: "during setup", tests: "during the tests" }[step] + out],
    error: ["Tests could not run", "bad", reason],
    denied: ["Tests not allowed", "off", reason === "denied by the human" ? "denied by you" : reason === "remembered rule" ? "denied by a remembered rule" : reason],
    cancelled: ["Tests cancelled by you", "off"],
    interrupted: ["Tests interrupted", "off", reason],
  }[is];
}

function makeRun(r, ...beside) {  // the output is folded away
  const el = h("details", { className: "run" }, h("summary", {}, icon("more"), h("span", {}, h("b"), " on ", h("code", { title: r.commit_sha }, r.commit_sha.slice(0, 12)),
    ` for ${r.agent ?? "you"}`, h("span", { className: "why" })), ...beside), h("div"));
  updateRun(el, r);
  return el;
}

function updateRun(el, r) {
  if (el.dataset.run === r.state) return;  // so that nothing that is read, or that the keyboard is on, is built anew
  const [word, mood, why] = verdict(r), took = r.duration_ms === null ? [] : [["took", `${(r.duration_ms / 1000).toFixed(1)} s`]];
  el.dataset.run = r.state;
  el.querySelector("b").dataset.mood = mood;
  put(el.querySelector("b"), word);
  put(el.querySelector(".why"), why ? `: ${why}` : "");
  el.lastChild.replaceChildren(fields([["commit", r.commit_sha], ...ran(r), ...took, ...r.output_tail === null ? [] : [["output", r.output_tail]]], "output"));
}

const HELD = "It can't read or change your other files. Setup can only reach npm and PyPI. "
  + "Tests can't go online, but they can reach other programs on this Mac that listen for connections, like a database.";
const ran = (r) => [["setup", r.setup_command], ["tests", r.test_command]].filter(([, command]) => command.trim());

function renderTests() {
  const r = here(), git = Boolean(r?.repository), ready = git && Boolean(r.test_command.trim());
  $("open-tests").hidden = !r;
  $("no-repository").hidden = git;
  $("commands").hidden = $("past").hidden = !git;
  if (!ready || $("verify").hidden) $("commands").open = !ready;  // it asks for a test command until there is one
  $("verify").hidden = !ready;
  if (!r) return;
  put($("testing"), state.runs.some((run) => ["queued", "running"].includes(run.state)) ? "Running" : "");

  if (commands.dataset.room !== String(r.id)) {  // what was typed and picked was for another room
    for (const form of [commands, test]) form.reset();
    $("commands").open = !ready;
    picked = false;
  }
  commands.dataset.room = r.id;
  $("outside").hidden = !state.sandbox;
  if (state.sandbox) put($("how-runs"), test.elements.outside.checked ? "Agent Room copies that commit into its own folder and runs this there, as you."
    : `Agent Room copies that commit into its own folder and runs this there, in a sandbox. ${HELD} While they run a web server, others in your network can reach it.`);
  for (const name of ["setup_command", "test_command"]) commands.elements[name].defaultValue = r[name];  // it shows, unless something has been typed
  put($("commands").querySelector("summary > span"), ready ? "Change the commands" : "Which command runs the tests?");
  const pair = JSON.stringify({ setup_command: r.setup_command, test_command: r.test_command });
  if ($("what-runs").dataset.shows !== pair) $("what-runs").replaceChildren(fields(ran(r)));
  $("what-runs").dataset.shows = pair;  // a click approves these, and sends them along

  // By its full name: git would take a tag of the same name first.
  sync($("branches"), state.agents.filter((a) => a.branch), (a) => h("label", {}, h("input", { type: "radio", name: "what", value: `refs/heads/${a.branch}` }),
    h("b", {}, a.name), h("span", {}, a.branch), icon("yes")));
  const options = [...test.querySelectorAll("[name=what]")];
  if (!options.some((el) => el.checked) || !picked && !$("tests").open) options[0].checked = true;
  const other = options.at(-1).checked;
  $("ref").hidden = !other;
  test.elements.ref.required = other;

  const recent = state.runs.filter((run, i) => i < RECENT || UNFINISHED.includes(run.state));
  $("no-runs").hidden = recent.length > 0;
  sync($("runs"), recent, (run) => {
    const el = makeRun(run, time(run.created_at));
    return h("li", { ariaLabel: `Run ${run.id}` }, el, button("Cancel", async () => {
      if (await act("cancel_run", { run_id: run.id }, $("runs-error"))) el.firstChild.focus({ preventScroll: true });  // this button is about to go
    }, { className: "line" }));
  }, (el, run) => {
    updateRun(el.firstChild, run);
    el.lastChild.hidden = !UNFINISHED.includes(run.state);
    if (run.id !== begun) return;
    el.scrollIntoView({ block: "nearest" });
    begun = null;
  });
}
test.oninput = () => { picked = true; renderTests(); };

// ---- the conversation

const drafts = new Map(), skipped = new Set();  // skipped: agents the human took off the recipients
const log = $("log");
let following = true;  // the newest is in view, and is kept there
let stood = 0, was = "";  // where the conversation stood, and what it was like, when the page last looked
let shown = { lines: [], older: false };  // what the conversation shows

for (const kind of ["scroll", "toggle"]) log.addEventListener(kind, ({ target }) => {
  if (target.open) target.scrollIntoView({ block: "nearest" });  // a reasoning that the human has opened: all of it, or from its start
  const end = log.scrollHeight - log.scrollTop - log.clientHeight < 40;
  if (end || kind === "toggle" || log.scrollTop < stood) following = end;  // it is not the human who leaves the end when there is less room for it
  stood = log.scrollTop;
}, true);

function follow() {
  const now = [log.scrollHeight, log.clientHeight, $("messages").lastElementChild?.dataset.key].join();  // one line may go for each that comes
  if (following && now !== was) log.scrollTop = log.scrollHeight;  // only then: nothing else pulls back a human who begins to scroll up
  was = now;
}
new ResizeObserver(follow).observe(log);

function renderMessages() {
  const lines = [], answers = [...state.answers];  // each says before which message it goes, in order
  const answered = (before) => { while (answers[0]?.before === before) lines.push({ id: `a${answers[0].id}`, answer: answers.shift() }); };
  for (const m of state.messages) {
    answered(m.id);
    lines.push({ id: `m${m.id}`, message: m });
  }
  answered(null);  // after the last message
  // What is new pushes the oldest out of what the hub sends, but not from under the eyes of a human who reads back.
  const kept = following ? 0 : Math.max(shown.lines.findIndex((line) => line.id === lines[0]?.id), 0);
  if (kept) again = true;  // the next read has these, too, as they are now
  shown = { lines: [...shown.lines.slice(0, kept), ...lines], older: kept ? shown.older : state.older };
  shown.lines.forEach((line, i, all) => { line.follows = line.message?.kind === "reasoning" && all[i - 1]?.message?.sender === line.message.sender; });
  const fresh = $("messages").children.length > 0 && !$("log").hidden;
  sync($("messages"), shown.lines, (line) => {
    const el = line.answer ? makeAnswer(line.answer) : makeMessage(line.message);
    if (fresh) el.classList.add("new");
    return el;
  }, (el, line) => {
    el.classList.toggle("follows", line.follows);
    if (line.message) updateMessage(el, line.message);
  });
  $("older").hidden = !shown.older;
  $("log").hidden = !lines.length;
  $("start").hidden = lines.length > 0;
  $("spacer").hidden = lines.length > 0 || cards().length > 0;  // a request is always at the bottom, so that its buttons stay put
  if (!lines.length) renderStart();
}

function makeMessage(m) {
  const mine = m.sender_kind === "human", by = state.agents.find((a) => a.name === m.sender);
  const line = h("span", { className: "status" }, h("span", { className: "delivery" }), time(m.created_at));
  const run = m.kind === "test" && state.runs.find((r) => r.message_id === m.id);
  if (run) return h("li", { className: "message result" }, makeRun(run, line));
  if (mine) return h("li", { className: "message from-human" }, h("b", { className: "unseen" }, "You"), h("p", { className: "body" }, m.body), line);
  if (!by) return h("li", { className: "message from-hub" }, h("b", {}, "Agent Room"), " ", h("p", { className: "body" }, m.body), " ", line);
  const el = h("li", { className: "message from-agent" }, face(by.seat),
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
  const { what, by, why } = said(r), asks = r.told && r.kind === "question", asked = h(asks ? "q" : "code", { title: r.what });
  const server = r.tool.match(/^mcp__(.+)__elicitation$/)?.[1];  // whose question it is, if not the agent's own
  asked.append(visible(r.what));
  if (r.told) asked.style.minWidth = `min(${r.what.length}ch, 9em)`;  // so much of it can always be read
  const el = h("li", { className: "entry" }, icon(r.status === "allowed" ? "run" : "no"), h("b", { className: "who", title: r.agent }, r.agent));
  for (const part of [
    ...asks ? [h("span", {}, "asked"), asked, server && h("span", { className: "from", title: server }, `from ${server}`)]
      : r.told ? [h("span", {}, `asked to ${wants(r)[2]}`), asked] : [h("span", {}, "asked to use"), tool(r), r.what && asked],
    h("span", { className: "by" }, `${what} ${by}${why && ":"}`), why && h("span", { className: "why", title: why }, why)]) if (part) el.append(" ", part);
  el.dataset.seat = color(r.seat);
  return el;
}

$("older").onclick = () => { limit = shown.lines.length + 200; refresh(); };

// ---- a room where nothing has happened yet

function renderStart() {
  const r = here(), approved = Object.fromEntries(state.profiles.filter((p) => p.locked).map((p) => [p.provider, p]));
  const names = state.agents.map((a) => a.name), awake = state.agents.filter((a) => a.launched || a.state === "attached");
  sync($("seats"), r ? Object.keys(PROVIDER).map((id) => ({ id })) : [], ({ id }) => {
    const el = button("", async () => {
      const agent = state.agents.find((a) => a.provider === id);
      if (!agent && !el.account) return $("accounts").showModal();
      if (el.real && !state.live && !$("connect").hidden) return $("turn-on").click();  // else it is added now and cannot start
      const made = agent ?? await act("create_agent", { room_id: state.room, name: id, provider: id, profile_name: el.account, mode: state.only_turbo ? "turbo" : "strict" }, $("start-error"));
      if (made) await act("start_agent", { agent_id: agent ? agent.id : made.result[0] }, $("start-error"));
    }, { className: "seat" });
    el.append(face(null, "off"), h("span", {}, PROVIDER[id]), h("span", { className: "small" }));
    return el;
  }, (el, { id }) => {
    const a = state.agents.find((one) => one.provider === id), [mood, word] = a ? stateOf(a) : ["off", ""];
    const asleep = !a || ["Stopped", "Refused"].includes(word);
    el.account = approved[id]?.name;
    el.real = approved[id]?.binary_path === "";
    redraw(el.querySelector(".face"), a ? a.seat : null, mood);
    put(el.querySelector(".small"), !a && !approved[id] ? "Needs an account" : asleep ? "Click to wake up" : ["Idle", "Working", "Attached"].includes(word) ? "In the room" : word);
    el.ariaPressed = String(!asleep);
    enable(el, asleep);
  });
  const step = $("next-step");
  step.hidden = Boolean(r);
  if (!r) {
    const first = !Object.keys(approved).length;
    put($("hello"), first ? "First, an account" : "Next, a room");
    put($("hello-more"), first ? $("connect").hidden ? "Start under Accounts: add one and approve it. Then make a room and add an agent." : "Connect Claude Code or Codex under Accounts, with your subscription or an API key. Then make a room and add an agent." : "Make a room for a project. Then add agents to it.");
    put(step, first ? "Accounts" : "New room");
    step.dataset.opens = first ? "accounts" : "new-room";
    return;
  }
  const careful = awake.every((a) => a.kind === "spawned" && ["read-only", "strict"].includes(a.mode)), many = awake.length > 1;
  put($("hello"), !names.length ? `Who's working on ${r.name}?` : names.length === 1 ? `What should ${names[0]} do first?` : "What should they do first?");
  put($("hello-more"), !names.length ? state.only_turbo ? state.no_turbo ? `Not now: ${state.no_turbo}.` : "Wake up one or more. They work in a sandbox, each on its own copy of the project." : "Wake up one or more. They ask before they change anything."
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
    face(a.seat), a.name), (el, a) => {
    el.dataset.seat = color(a.seat);
    redraw(el.querySelector(".face"), a.seat, stateOf(a)[0]);
  });
  renderSend();
}

function renderSend() {
  const to = recipients();
  $("text").placeholder = !state.agents.length ? "Add an agent first" : !to.length ? "Pick who this is for"
    : `Message ${to.length > 1 && to.length === state.agents.length ? "everyone" : list(to)}`;
  $("send").disabled = !to.length || !$("text").value.trim();
  const boxed = state.agents.some((a) => "box" in a && to.includes(a.name));
  put($("keys"), !$("text").value.startsWith("/") ? "Enter sends, ⌘ Enter queues"
    : `/persistent goes on until it's done, ${boxed ? "but with Turbo your own skills don't work" : "/name uses your skill of that name"}`);
}

$("resume").onclick = () => act("resume_room", { room_id: state.room }, $("composer").querySelector(".error"));
$("text").oninput = renderSend;
let later = false;  // the message that is being sent is for when the agents are done, and not for between two of their steps
$("text").onkeydown = (event) => {
  if (event.key !== "Enter" || event.shiftKey || event.altKey || event.isComposing) return;  // with Shift or Option it is a new line
  event.preventDefault();
  later = event.metaKey || event.ctrlKey;
  $("composer").requestSubmit();
  later = false;
};
$("composer").onsubmit = async (event) => {
  event.preventDefault();
  const form = event.target, box = $("text"), text = box.value, sentFrom = state.room, to = recipients(), error = form.querySelector(".error");
  if (form.busy || !text.trim() || !to.length) return;
  const [, command, rest = ""] = /^\/([a-z][\w-]*(?::[\w-]+)*):?(?:\s+([^]*))?$/i.exec(text.trimEnd()) ?? [], goes = command?.toLowerCase() === "persistent";
  const until = $("until").value, minutes = Number(until) || (goes ? 120 : 0);
  const words = goes ? rest : command ? `Use your skill ${command} ($${command}) for this.\n\n${rest}`.trim() : text;  // Claude Code finds it by the name, Codex by the $
  if (minutes && to.length > 1) return put(error, "Only one agent at a time can go on until it's done. Pick which one.");
  form.busy = true;
  const sent = await (minutes ? act("persist", { agent_id: state.agents.find((a) => a.name === to[0]).id, text: words, minutes }, error)
    : act("post", { room_id: sentFrom, to, text: words, later }, error));
  form.busy = false;
  if (!sent) return;
  if (state.room !== sentFrom) return void drafts.delete(sentFrom);
  if ($("until").value === until) $("until").value = "";
  if (box.value === text) {  // else more was typed meanwhile
    if (document.activeElement === $("send")) box.focus();  // it is about to be off
    box.value = "";
    renderSend();
  }
};

// ---- permission requests
//
// One request is in view, above the composer, the oldest first. The others wait out of sight, and what is in them is inert.
// "Show next" leads to them, and so does Tab, on from the one in view: the keyboard is then on the request, and its Allow
// still a few keys away.
// Scrolling does not: a request that is higher than there is room for scrolls in itself. An arrival moves nothing. A decided
// request keeps its place and its size, and leaves later, while nobody is at the requests.
//
// No answer goes to a request that the human does not see:
// - A press of Allow or Deny counts only if the button and its request were on the screen already when it was made, and have
//   not moved until it is carried out. A press can be made long before the page hears of it, so it goes by the time of the press.
// - If scrolling hides what the keyboard is on, the keyboard lets go of it.
// - No Allow or Deny comes to a mouse that rests: both go to the other end of their row. And a press of the mouse counts only
//   on a button that the human brought it to.

const announced = new Set(), strips = $("strips");
const GAP = 10, STAYS = 4000;  // px under a request, and around a button; ms a decided one is shown at least
const BEHIND = 60, FRAMES = 5;  // ms and frames after which the screen shows what the page has
let viewed = null;     // the request in view, or null if there is none
let inSight = [];      // those of its buttons that were in view when the page last looked
let still = 0;         // from when on a press counts, or Infinity while the screen may be behind
let since = 0, frames = 0;  // the first frame since then, and how many there have been
let armed = null;      // the button that the last press of a mouse or a finger went down on, if that press counts
let turned = -Infinity;  // when the human last turned the wheel, or scrolled with a finger
let held = null;       // the request that was in view when the human took hold of its scroll bar, or of the page's
let pressing = false;  // a button of the mouse is down, or a finger: nothing may move under it now
let written = null;    // the note that the keyboard was on when its request went out of view, until it goes elsewhere
let mouse = null;      // where the browser last said that it is, on the page and on the screen, when, and where the window was then:
                       // { x, y, at, since, left, foot, high, on }. `on` is the button that the human brought it to
let gone = false;      // it may have been over something else than the page since: a list, a menu, another program's window

const PLACE = "agent-room-mouse";  // a page that is loaded, or shown again, is not told: it goes by the last one, in this tab or another
const recall = () => {
  const last = JSON.parse(localStorage.getItem(PLACE));
  if (last && !(mouse?.since > last.since)) mouse = last;  // another window of the page may know less than this one
};
recall();

const pane = () => ({ left: screenX, foot: screenY + outerHeight, high: innerHeight });  // where the window is. A page that gets higher or lower in it does so at its top

const cards = () => [...$("cards").children];
const waits = (el) => !el.dataset.outcome;
const keys = (el) => el && waits(el) ? [...el.querySelectorAll(".allow, .deny")] : [];
const over = (el, by = 0) => {
  // The page may have moved under the mouse since, and the browser does not say so: full screen, a bar of the browser's, another place of the window.
  const { left, right, top, bottom } = el.getBoundingClientRect(), now = pane();
  const x = mouse.x + mouse.left - now.left, y = mouse.y + mouse.foot - now.foot + now.high - mouse.high;
  return x >= left - by && x < right + by && y >= top - by && y < bottom + by;
};
const under = (by) => mouse && viewed && over(viewed) ? keys(viewed).filter((key) => over(key, by)) : [];  // the mouse

function inView(el) {  // all of it, or so much that it fills most of the view: zoomed in with two fingers, there may be no room for more
  const at = el.getBoundingClientRect(), eye = visualViewport, edge = el === viewed ? 18 : 2;  // nothing is written on the edge of a request: 16px and its border
  const box = viewed.getBoundingClientRect();  // a long one scrolls in itself, and what is beyond its own edge cannot be seen either
  const fits = (from, to, first, last, start, room) => Math.min(to, last, start + room) - Math.max(from, first, start) >= Math.min(to - from - edge, room * .75);
  return fits(at.left, at.right, box.left, box.right, eye.offsetLeft, eye.width) && fits(at.top, at.bottom, box.top, box.bottom, eye.offsetTop, eye.height);
}

const sighted = () => viewed && inView(viewed) ? keys(viewed).filter(inView) : [];

function seen(key) {  // this button and its request are on the screen, as far as the page knows, and nothing covers it
  const at = key.getBoundingClientRect();
  return sighted().includes(key) && viewed.contains(document.elementFromPoint(at.left + at.width / 2, at.top + at.height / 2));
}

function view(el) {
  viewed = el ?? null;
  strips.hidden = !viewed;
  for (const one of cards()) {
    one.classList.toggle("viewed", one === viewed);
    for (const part of one.children) part.inert = one !== viewed;
  }
  if (!viewed) return;
  viewed.classList.remove("left");
  for (const key of keys(viewed)) key.inert = true;  // the keyboard does not get to them before the screen shows them
  if (mouse) mouse.on = undefined;  // whatever comes to it now, the page has brought
  turned = -Infinity;
  fit();
  steer(GAP);
  wait();
}

function wait() {  // what is pressed until the screen has caught up was meant for something else
  if (still < Infinity) requestAnimationFrame(tick);
  [armed, still, frames] = [null, Infinity, 0];
  strips.classList.add("coming");  // no pointer gets to the buttons
}

function tick() {
  if (++frames === 1) since = performance.now();
  if (frames < FRAMES || performance.now() - since < BEHIND) return requestAnimationFrame(tick);
  still = performance.now();
  strips.classList.remove("coming");
  for (const key of keys(viewed)) key.inert = false;
  retire();
}

function fit() {  // the area is as high as the request in view, if there is room for that
  if (!viewed) return;
  strips.style.height = `${viewed.scrollHeight + viewed.offsetHeight - viewed.clientHeight + GAP}px`;
}

function steer(near) {
  if (under(near).some((key) => key !== mouse.on)) viewed.classList.toggle("left");
}

function retire() {  // something may have scrolled or moved: the keyboard lets go of what is out of view now
  const on = document.activeElement, writes = on.matches("input");  // a note: the next letter brings it back
  if (viewed?.contains(on)) {
    if (!inView(viewed) && !(writes && inView(on))) {
      written = writes ? on : null;
      strips.focus({ preventScroll: true });
    } else if (!inView(on) && !writes) viewed.focus({ preventScroll: true });
  } else if (on === strips && viewed?.contains(written) && inView(viewed)) written.focus({ preventScroll: true });  // back to the request, and so to the note
  inSight = sighted();
}

function settle() {
  const waiting = cards().filter(waits), more = waiting.filter((el) => el !== viewed).length;
  const long = viewed !== null && viewed.scrollHeight > viewed.clientHeight + 1;
  $("queue").hidden = cards().length < 2 && !long;
  put($("queue-text"), [more && `${plural(more, "more request")} ${more > 1 ? "wait" : "waits"} for you.`, long && "Scroll to see all of this one."].filter(Boolean).join(" "));
  $("next").hidden = !more;
  $("clear").hidden = waiting.length === cards().length;
}

function offer() {  // the next one, if the one in view has gone
  if (!viewed?.isConnected) view(cards().find(waits) ?? cards()[0]);
  settle();
}

function askFirst(event) {
  event.preventDefault();
  gone = true;  // a box comes, and the second click on its button must not count for what lies under it
  if (mouse) mouse.on = undefined;
}

let going = [], ended = 0;  // the agents that go on until they are done, in every room, and how many of them have ended while the human was elsewhere
onfocus = () => { if (ended) { ended = 0; entitle(); } };
function entitle() {  // the Mac app goes by it: the number is in the Dock, a ✓ is a task that has ended, and it asks before a file that is not saved is lost
  const n = state.requests.filter((r) => r.waiting).length;
  if (!document.hasFocus()) ended += going.filter((id) => !state.tasks.includes(id)).length;
  going = state.tasks;
  document.title = `${n ? `(${n}) ` : ""}${unsaved ? "● " : ""}${ended ? `✓${ended > 1 ? ended : ""} ` : ""}Agent Room`;
  onbeforeunload = unsaved ? askFirst : null;  // only then: a page that hangs could not be closed with it
}

function renderCards(waiting) {
  entitle();
  const onScreen = new Set(cards().map((el) => el.dataset.key));
  sync($("cards"), state.requests.filter((r) => r.waiting || onScreen.has(String(r.id))), makeCard, updateCard);  // by id: a new one is always last
  const fresh = waiting.filter((r) => !announced.has(r.id));
  fresh.forEach((r) => announced.add(r.id));
  if (fresh.length) put($("news"), fresh.map((r) => `Request ${r.id}: ${r.agent} in ${r.room} asks to use ${r.tool}.`).join(" "));
}

function clear(done) {
  done.forEach((el) => el.remove());
  offer();
  refresh();
}

setInterval(() => {
  for (const el of cards()) if (waits(el)) put(el.querySelector(".waited"), waited(el.request));
  const done = cards().filter((el) => !waits(el) && performance.now() - el.decided > STAYS);
  const inUse = strips.matches(":hover") || strips.querySelector(":focus-visible");
  if (done.length && !inUse) clear(done);
}, 500);

$("clear").onclick = () => {
  clear(cards().filter((el) => !waits(el)));
  strips.focus({ preventScroll: true });  // this button is gone, and the keyboard goes to no request
};
$("next").onclick = () => {
  const all = cards(), next = [...all.slice(all.indexOf(viewed) + 1), ...all].find((el) => waits(el) && el !== viewed);
  if (!next) return;
  view(next);
  settle();
  next.focus({ preventScroll: true });
};

// Whatever changes the size of something here can move the request in view.
const layout = new ResizeObserver(() => { fit(); settle(); steer(); retire(); });
for (const el of document.querySelectorAll("aside, main, main > *, #dock > *")) layout.observe(el);

$("cards").onscroll = () => {  // no human scrolls the ones that wait. A tool can, and what it looks for is then the request in view
  const list = $("cards"), at = list.getBoundingClientRect().top, there = list.scrollTop && cards().find((el) => el !== viewed && el.getBoundingClientRect().bottom > at);
  if (!there) return;
  view(there);
  list.scrollTop = 0;
  settle();
};

addEventListener("scroll", ({ target }) => {  // the request in view, or the whole page in a narrow window
  if (target !== viewed && !target.contains(strips)) return;
  if (mouse && performance.now() - turned < 500) mouse.on = under()[0];  // the human brings it there. Else the page has scrolled by itself
  else steer();
  retire();
}, true);
for (const kind of ["scroll", "resize"]) visualViewport.addEventListener(kind, retire);
strips.addEventListener("focusin", ({ target }) => {
  if (!viewed?.contains(target)) return;
  if (!pressing) for (const one of [viewed, target]) one.scrollIntoView({ block: "nearest", inline: "nearest" });  // the browser does it only for that button
  const before = inSight;
  inSight = sighted();
  if (inSight.some((key) => !before.includes(key))) wait();  // the keyboard has brought it into view just now
});

function turn({ timeStamp }) {
  turned = performance.now();
  if (turned - timeStamp > 100) wait();  // the page was busy, and the screen has scrolled without it: there and back, for all it knows
}
for (const kind of ["wheel", "touchmove"]) addEventListener(kind, turn, { capture: true, passive: true });
for (const kind of ["keydown", "focusin"]) addEventListener(kind, () => { turned = -Infinity; }, true);
for (const kind of ["mouseup", "keydown"]) addEventListener(kind, () => { pressing = false; }, true);
addEventListener("focusin", ({ target }) => { if (target !== strips) written = null; }, true);
addEventListener("keydown", (event) => {  // a key that went down too early, or is only held down, presses neither
  if (["Enter", " "].includes(event.key) && (event.repeat || event.timeStamp < still) && event.target.matches(".allow, .deny")) event.preventDefault();
}, true);

for (const kind of ["pointerover", "pointermove", "pointerdown", "pointerup"]) addEventListener(kind, (event) => {
  if (!event.isTrusted) return;  // a script's says nothing about where the mouse is
  const { clientX: x, clientY: y, target } = event, last = mouse, at = `${event.screenX} ${event.screenY}`, stays = last?.at === at;
  const rests = event.pointerType === "mouse";  // a finger or a pen does not
  if (kind === "pointerover" && !stays) return;  // if it moves, that is told next
  if (kind === "pointerup" && stays) return;  // nothing new
  if (kind === "pointermove") held = null;  // no word of it comes while a scroll bar is held
  if (kind === "pointerdown") {
    const key = target.closest?.(".allow, .deny");
    armed = key && event.timeStamp >= still && (!rests || last?.on === key) ? key : null;
    inSight = sighted();
    held = [viewed, $("live")].includes(target) ? viewed : null;  // on a scroll bar
    if (held) turn(event);
  }
  if (!rests) mouse = null;
  else if (!stays || x !== last.x || y !== last.y) mouse = { ...pane(), x, y, at, since: Date.now(), on: last?.on };  // else the browser repeats what it knew, although the page may have moved since
  const on = viewed?.contains(target) ? under()[0] : undefined;
  if (rests && kind === "pointerup") {  // it lets go of a scroll bar, and nothing was told on the way. With the request's own, or the page's, the human has brought the buttons here
    mouse.on = held && held === viewed ? under()[0] : undefined;
    steer();
  } else if (stays || kind === "pointerdown") requestAnimationFrame(() => steer());  // something else has come under it. In a frame the page knows if it was scrolled there
  else if (gone && on !== last?.on) {  // nobody knows how it came to this one. It rests there, unless more is heard of it
    mouse.on = undefined;
    setTimeout(() => { if (mouse?.at === at) steer(); }, 100);
  } else if (rests) mouse.on = on;  // the human moves it
  gone = target.matches?.("select") && (gone || kind === "pointerdown");
}, true);
addEventListener("mousedown", (event) => {  // a press that does not count does not take the keyboard to the button either
  pressing = true;
  if (!armed && event.target.closest?.(".allow, .deny")) event.preventDefault();
}, true);
addEventListener("blur", () => { gone = true; });
for (const [where, kind] of [[document.documentElement, "pointerleave"], [window, "contextmenu"]]) where.addEventListener(kind, () => {
  gone = !mouse || mouse.x < innerWidth && mouse.y < innerHeight;  // else it is the window that has got smaller, and the mouse has not moved
  if (mouse) mouse.on = undefined;
});
for (const kind of ["pagehide", "visibilitychange"]) addEventListener(kind, () => {
  if (kind === "pagehide" || document.hidden) return localStorage.setItem(PLACE, JSON.stringify(mouse && { ...mouse, on: undefined }));
  recall();
  gone = true;
  steer(GAP);
  wait();  // the screen is behind again
});
addEventListener("storage", ({ key }) => {  // the tab before this one was slower to say where it is
  if (key !== PLACE || document.hidden) return;
  recall();
  steer(GAP);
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
  const el = h("code", { className: "tool", title: r.tool });
  el.append(visible(r.tool));
  return el;
}

// Only Claude Code says which command would stay in its sandbox. Codex may leave its own after any yes, and at the lower levels Claude Code has none.
const boxed = (r) => r.provider === "claude" && !["read-only", "strict"].includes(r.mode) && !r.input.some(([name, text]) => name === "dangerouslyDisableSandbox" && text !== "false");

function makeCard(r) {
  const tests = r.tool === "verify";
  const bound = tests || state.live && r.kind === "command";  // an allow for everywhere is refused: the same words run other code in every project
  const note = h("input", { maxLength: 500, autocomplete: "off" }), noting = h("label", { className: "note", hidden: true }, `Note to ${r.agent}`, note);
  const remember = h("select", {}, h("option", { value: "" }, "just this one"), h("option", { value: "agent" }, `every time ${r.agent} asks this`),
    h("option", { value: "room" }, `every time in ${r.room}`), h("option", { value: "global" }, bound ? "everywhere, only to deny" : "every time, everywhere"));
  const error = alertLine(), outcome = h("p", { className: "outcome", tabIndex: -1 });
  const decide = (allow) => async (key, { detail }) => {
    const place = () => { const { x, y } = key.parentElement.getBoundingClientRect(), eye = visualViewport; return `${x - eye.offsetLeft} ${y - eye.offsetTop} ${eye.scale}`; };
    const counts = () => still < Infinity && seen(key) && (!detail || armed === key), before = place();
    // While the page is busy, the screen scrolls on without it. The second frame from now tells: the first may have been on its way before.
    for (let frame = 0; frame < 2 && counts(); frame++) await new Promise(requestAnimationFrame);
    if (!counts() || place() !== before) return el.focus({ preventScroll: true });  // this decides nothing. The request comes into view, for another press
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
  const allow = button("Allow", decide(true), { className: "allow solid" });
  if (bound) remember.onchange = () => enable(allow, remember.value !== "global");
  const el = h("li", { className: "strip", tabIndex: 0 },
    h("div", { className: "strip-head" }, face(r.seat, "wait"),
      h("h3", {}, h("span", { className: "who" }, r.agent), h("span", { className: "elsewhere" }), ` wants to ${r.main && wants(r)?.[0] || "use this tool"}`), h("span", { className: "waited", ariaHidden: "true" }, waited(r)), h("span", { className: "on" }, `${PROVIDER[r.provider]}, ${MODE[r.mode][0]}`)),
    fields(r.input, r.main, r.kind), h("p", { className: "how" }, tool(r), ` in ${r.room}, `, time(r.created_at),
      r.kind === "command" && !boxed(r) ? h("strong", {}, " Allow runs this outside any sandbox, with all your rights.") : ""),
    r.redacted ? h("p", { className: "redacted" },
      "Part of this looked like a password or a key, so it's hidden. An allow counts for this one request only, because the hidden part could be different next time.") : "",
    tests ? h("p", { className: "risk" },
      `${state.sandbox ? `This runs the agent's code in Agent Room's sandbox. ${HELD}`
        : "This runs the agent's code as you, outside any sandbox."} If you allow more than "just this one", these commands run without asking on any commit an agent names.`) : "",
    noting, error,
    h("div", { className: "strip-foot" },
      h("div", { className: "choice" }, h("label", {}, r.redacted ? "Deny for" : "Answer for", h("span", { className: "select" }, remember, icon("down"))), add,
        button("Deny", decide(false), { className: "deny" }), allow), outcome));
  for (const part of el.children) part.inert = true;  // until it is in view
  el.onfocus = ({ relatedTarget }) => {  // the keyboard goes on from one request to another. From elsewhere it comes to the one in view
    if (el === viewed) return;
    const list = $("cards"), back = relatedTarget && list.compareDocumentPosition(relatedTarget) & Node.DOCUMENT_POSITION_FOLLOWING;
    if (list.contains(relatedTarget)) view(el);
    else if (back) keys(viewed).at(-1)?.focus({ preventScroll: true });  // backwards, to its end
    if (el !== viewed && document.activeElement === el) viewed.focus({ preventScroll: true });
    list.scrollTop = 0;  // the browser has scrolled to this one
    settle();
  };
  el.dataset.seat = color(r.seat);
  el.request = r;
  layout.observe(el);
  return el;
}

function waited({ created_at: since }) {  // beside a request, and it goes on while the request waits
  const seconds = Math.max(0, Math.floor((Date.now() - new Date(since)) / 1000)), hours = Math.floor(seconds / 3600);
  return `Waiting ${hours ? plural(hours, "hour") : `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`}`;
}

function said(r) {
  const what = { allowed: "Allowed", denied: "Denied", expired: "Withdrawn", pending: "No longer waiting" }[r.status];
  const by = r.decided_by === "human" ? "by you" : r.decided_by === "turbo" ? "by Turbo" : r.decided_by?.startsWith("rule:") ? `by rule ${r.decided_by.slice(5)}` : "by Agent Room";
  return { what, by, why: r.reason && !["allowed by the human", "denied by the human", "Turbo"].includes(r.reason) ? r.reason : "" };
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
  for (const part of el.querySelectorAll(".choice, .note input")) part.inert = true;  // they keep their place, so nothing moves
  outcome.append(h("span", {}, h("b", {}, what), ` ${by}${why ? `: ${why}` : ""}`));
  if (el.mine && [document.body, null].includes(document.activeElement)) outcome.focus({ preventScroll: true });  // where the pressed button was
}

// ---- decisions and rules

function renderRecord() {
  $("no-decisions").hidden = state.decisions.length > 0;
  sync($("decisions"), state.decisions, (r) => {
    const { what, by, why } = said(r), code = h("code");
    code.append(visible(r.what || r.tool));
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
