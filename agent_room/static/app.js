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
  return h("time", { dateTime: at, title: when.toLocaleString() }, when.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }));
}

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

function render(next) {
  const log = $("log"), moved = next.room !== state?.room;
  const following = moved || log.scrollHeight - log.scrollTop - log.clientHeight < 40;
  if (state && moved) drafts.set(state.room, $("text").value);
  state = next;
  if (moved) $("text").value = drafts.get(state.room) ?? "";
  room = state.room ?? 0;
  const waiting = state.requests.filter((r) => r.waiting);

  sync($("rooms"), state.rooms, makeRoom, (el, r) => {
    const count = waiting.filter((w) => w.room === r.name).length;
    put(el.firstChild, count ? `${r.name} (${count})` : r.name);
    if (r.id === state.room) el.firstChild.setAttribute("aria-current", "true");
    else el.firstChild.removeAttribute("aria-current");
  });
  renderAgents();
  renderForms();
  renderMessages();
  renderCards(waiting);
  renderRecords();
  if (following) log.scrollTop = log.scrollHeight;
}

function makeRoom(r) {
  return h("li", {}, h("button", { type: "button", onclick: () => show(r.id) }, r.name));
}

function show(id) {
  room = id;
  limit = 200;
  history.replaceState(null, "", `#${id}`);
  refresh();
}

// ---- agents, rooms and accounts

const PROVIDER = { claude: "Claude Code", codex: "Codex", antigravity: "Antigravity" };
const ATTACHED = "attached: permissions enforced by Codex Desktop, not verified by Agent Room";
const MODE = {
  "strict": "Reading is free. Every change, and every command that could change something, asks you.",
  "read-only": "The agent cannot change files. Commands still ask you.",
  "workspace": "Edits and sandboxed commands in the project run without asking. Anything that reaches outside it asks you.",
};

function renderAgents() {
  $("no-agents").hidden = state.agents.length > 0 || !state.room;
  sync($("agents"), state.agents, makeAgent, updateAgent);
}

function makeAgent(a) {
  const error = h("p", { className: "error" });
  error.setAttribute("role", "alert");
  const on = (action, label, after) => button(label, async () => {
    const answer = await act(action, { agent_id: a.id }, error);
    if (answer && after) after(answer.result);
  });
  const buttons = a.kind === "attached"
    ? { issue: on("issue_attach_token", "New token", showToken), revoke: on("revoke_attach_token", "Revoke token") }
    : { start: on("start_agent", "Start"), interrupt: on("interrupt_agent", "Interrupt"), stop: on("stop_agent", "Stop"),
        confirm: on("confirm_stopped", "Confirm it exited") };
  const el = h("li", { className: "agent", ariaLabel: `Agent ${a.name}` },
    h("h3", {}, a.name), h("span", { className: "state" }),
    h("p", { className: "about" }, `${PROVIDER[a.provider]}, account ${a.profile}`, h("br"), a.kind === "attached" ? ATTACHED : `permission mode: ${a.mode}`),
    h("p", { className: "reason" }), h("div", { className: "buttons" }, ...Object.values(buttons)), error);
  el.buttons = buttons;
  return el;
}

function updateAgent(el, a) {
  const lost = !a.exit_confirmed && !a.launched;  // an earlier hub never saw this process end
  el.dataset.state = lost ? "lost" : a.state;
  put(el.querySelector(".state"), lost ? "unconfirmed" : a.state === "attached" ? "attached" : a.kind === "attached" ? "cut off" : a.state);
  put(el.querySelector(".reason"), lost
    ? "Agent Room could not see this agent's process end. Check that it is gone, then confirm it: only then can the agent start."
    : a.reason ?? "");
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

function renderForms() {
  const locked = state.profiles.filter((p) => p.locked);
  sync($("add-agent").querySelector("[name=account]"), locked, (p) => h("option", { value: `${p.provider}/${p.name}` }, `${PROVIDER[p.provider]}: ${p.name}`));
  sync($("profiles"), state.profiles, (p) => {
    const error = h("p", { className: "error" });
    error.setAttribute("role", "alert");
    const authorize = button("Authorize", () => act("lock_provider", { provider: p.provider, profile_name: p.name }, error),
      { ariaLabel: `Authorize ${PROVIDER[p.provider]} ${p.name}` });
    return h("li", { ariaLabel: `${PROVIDER[p.provider]} ${p.name}` }, h("b", {}, `${PROVIDER[p.provider]}: ${p.name}`),
      h("span", { className: "authorized" }, "authorized"), authorize, h("small", {}, p.binary_path || "no CLI program set"), error);
  }, (el, p) => {
    el.querySelector(".authorized").hidden = !p.locked;
    el.querySelector("button").hidden = Boolean(p.locked);
  });
}

const modes = $("add-agent").querySelector("[name=mode]");
modes.onchange = () => put($("mode-help"), MODE[modes.value]);
modes.onchange();

const GIVEN = {  // what each form gives its action
  create_agent: ({ account, ...rest }) => ({ ...rest, room_id: state.room, provider: account.split("/")[0], profile_name: account.split("/")[1] }),
  create_room: (given) => ({ ...given, auto_turn_budget: Number(given.auto_turn_budget) }),
  add_profile: (given) => given,
};
const THEN = {
  create_agent: ([, token]) => token && showToken(token),
  create_room: show,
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
    modes.onchange();
    THEN[action]?.(answer.result);
  };
}

// ---- the conversation

const drafts = new Map(), skipped = new Set();  // skipped: agents the human took off the recipients

function renderMessages() {
  $("older").hidden = !state.older;
  $("no-messages").hidden = state.messages.length > 0;
  put($("no-messages"), !state.profiles.some((p) => p.locked) ? "Start under Accounts: add one for a provider and authorize it. Then make a room and add an agent."
    : !state.rooms.length ? "Next, make a room for a project."
    : !state.agents.length ? "Next, add an agent to this room." : "Start an agent, then write to it here.");
  sync($("messages"), state.messages, makeMessage, (el, m) => {
    const names = (wanted) => m.to.filter(([, is]) => is === wanted).map(([name]) => name).join(", ");
    const queued = names("queued"), delivered = names("delivered");
    put(el.querySelector(".delivery"), [delivered && `Delivered to ${delivered}`, queued && `Queued for ${queued}`].filter(Boolean).join(". "));
  });
  const r = state.rooms.find((one) => one.id === state.room);
  $("composer").hidden = !r;
  if (!r) return;
  $("composer").dataset.paused = r.paused;
  put($("credits-text"), r.paused ? `Paused: the agents used their ${r.auto_turn_budget} turns without you. Write to them or resume.`
    : `${r.auto_turns_left} of ${r.auto_turn_budget} agent turns left before the room waits for you.`);
  $("resume").hidden = !r.paused;
  sync($("to"), state.agents, (a) => h("label", {},
    h("input", { type: "checkbox", checked: !skipped.has(a.id), onchange: (e) => e.target.checked ? skipped.delete(a.id) : skipped.add(a.id) }), a.name));
}

function makeMessage(m) {
  const from = m.sender ?? (m.sender_kind === "human" ? "You" : "Agent Room");
  let body;
  if (m.kind === "reasoning") {
    const said = JSON.parse(m.body);
    const part = (name, value) => value?.length ? [h("dt", {}, name), h("dd", {}, Array.isArray(value) ? h("ul", {}, ...value.map((v) => h("li", {}, v))) : value)] : [];
    body = h("details", { className: "reasoning" }, h("summary", {}, "Reasoning", said.ask ? h("em", {}, " with an ask") : ""),
      h("dl", {}, ...part("Summary", said.summary), ...part("Claim", said.claim), ...part("Why", said.why),
        ...part("Evidence", said.evidence), ...part("Assumptions", said.assumptions), ...part("Ask", said.ask)));
  } else {
    body = h("p", { className: "body" }, m.body);
  }
  return h("li", { className: `message from-${m.sender_kind}` }, h("b", {}, from), time(m.created_at), body, h("p", { className: "delivery" }));
}

$("older").onclick = () => { limit += 200; refresh(); };
$("resume").onclick = () => act("resume_room", { room_id: state.room }, $("composer").querySelector(".error"));
$("text").onkeydown = (event) => {
  if (event.key === "Enter" && (event.metaKey || event.ctrlKey) && !event.isComposing) $("composer").requestSubmit();
};
$("composer").onsubmit = async (event) => {
  event.preventDefault();
  const form = event.target, box = $("text"), text = box.value, sentFrom = state.room;
  if (form.busy || !text.trim()) return;
  form.busy = true;
  const to = state.agents.filter((a) => !skipped.has(a.id)).map((a) => a.name);
  const sent = await act("post", { room_id: sentFrom, to, text }, form.querySelector(".error"));
  form.busy = false;
  if (!sent) return;
  if (state.room !== sentFrom) drafts.delete(sentFrom);
  else if (box.value === text) box.value = "";  // else more was typed meanwhile
};

// ---- permission requests

const announced = new Set();

function renderCards(waiting) {
  document.title = waiting.length ? `(${waiting.length}) Agent Room` : "Agent Room";
  put($("count"), String(waiting.length));
  $("no-cards").hidden = state.requests.length > 0;
  $("clear").hidden = waiting.length === state.requests.length;
  sync($("cards"), state.requests, makeCard, updateCard);  // by id: a new one is always last
  const fresh = waiting.filter((r) => !announced.has(r.id));
  fresh.forEach((r) => announced.add(r.id));
  if (fresh.length) put($("news"), fresh.map((r) => `Request ${r.id}: ${r.agent} in ${r.room} asks to use ${r.tool}.`).join(" "));
}

function inputList(r) {
  const list = h("dl", { className: "input" });
  for (const [name, text] of r.input) {
    const key = h("dt"), value = h("dd");
    key.append(visible(name));
    value.append(text ? visible(text) : h("i", {}, "empty"));
    list.append(key, value);
  }
  return list;
}

function tool(r) {
  const el = h("code", { className: "tool" });
  el.append(visible(r.tool));
  return el;
}

function makeCard(r) {
  const note = h("input", { maxLength: 500, autocomplete: "off" });
  const remember = h("select", {}, h("option", { value: "" }, "this once"), h("option", { value: "agent" }, `for ${r.agent}`),
    h("option", { value: "room" }, `in ${r.room}`), h("option", { value: "global" }, "everywhere"));
  const error = h("p", { className: "error" });
  error.setAttribute("role", "alert");
  const outcome = h("p", { className: "outcome", tabIndex: -1 });
  const decide = (allow) => async () => {
    const scope = allow && r.redacted ? null : remember.value || null;
    el.mine = true;
    await act("decide", { rid: r.id, allow, remember: scope, note: note.value }, error);
  };
  const buttons = [button("Deny", decide(false), { className: "deny" }), button("Allow", decide(true), { className: "allow" })];
  const el = h("li", { className: "strip", ariaLabel: `Request ${r.id} from ${r.agent}` },
    h("div", { className: "strip-head" }, h("b", {}, r.agent), h("span", {}, r.room), h("span", {}, r.mode), h("span", {}, PROVIDER[r.provider]), time(r.created_at)),
    h("p", { className: "asks" }, "asks to use ", tool(r)), inputList(r),
    h("div", { className: "strip-foot" },
      h("div", { className: "choice" }, h("label", {}, "Note to the agent", note),
        h("label", {}, r.redacted ? "Remember a denial" : "Remember", remember), ...buttons),
      outcome, error));
  if (r.redacted) el.querySelector(".strip-foot").before(h("p", { className: "redacted" },
    "Part of this looked like a credential and is hidden. An allow counts for this one request only, because the hidden part could differ next time."));
  return el;
}

function said(r) {
  const what = { allowed: "Allowed", denied: "Denied", expired: "Withdrawn", pending: "No longer waiting" }[r.status];
  const by = r.decided_by === "human" ? "by you" : r.decided_by?.startsWith("rule:") ? `by rule ${r.decided_by.slice(5)}` : "by Agent Room";
  return { what, by, why: r.reason && !["allowed by the human", "denied by the human"].includes(r.reason) ? r.reason : "" };
}

function updateCard(el, r) {
  if (r.waiting || el.dataset.outcome) return;
  const { what, by, why } = said(r), outcome = el.querySelector(".outcome");
  el.dataset.outcome = r.status;
  el.querySelector(".choice").inert = true;  // it keeps its place, so nothing below it moves
  outcome.append(h("strong", {}, what), ` ${by}${why ? `: ${why}` : ""}`);
  if (el.mine && [document.body, null].includes(document.activeElement)) outcome.focus({ preventScroll: true });  // where the pressed button was
}

$("clear").onclick = () => {
  for (const el of [...$("cards").children]) if (el.dataset.outcome) el.remove();
  refresh();
};

function renderRecords() {
  sync($("decisions"), state.decisions, (r) => {
    const { what, by, why } = said(r);
    return h("li", {}, h("details", {}, h("summary", {}, h("strong", { className: r.status }, what), ` ${by}: ${r.agent}, `, tool(r), " ", time(r.decided_at)),
      inputList(r), why ? h("p", { className: "why" }, why) : ""));
  });
  sync($("rules"), state.rules, (r) => {
    const scope = r.scope === "global" ? "everywhere" : r.scope === "room" ? `in ${r.name}` : `for ${r.name} in ${r.home}`;
    const subject = h("code", { className: "subject" });
    subject.append(visible(r.subject));
    return h("li", { ariaLabel: `Rule ${r.id}` }, h("p", {}, h("strong", { className: r.decision }, r.decision === "allow" ? "Allow" : "Deny"), ` ${scope}: `, tool(r)),
      subject, button("Revoke", () => act("revoke_rule", { rule_id: r.id }, $("rules-error"))));
  });
}

listen();
