// The panes of the Developer look: the project's files, an editor, and the human's own terminals beside the conversation (ARCHITECTURE §9).
// The page loads this only for that look, or when one of these terminals prints, and the editor under it only when a file is opened. No agent has a way to any of it.
// state, act(), h(), put(), sync(), button(), icon(), visible() and alertLine() are app.js's.
import { Terminal } from "./vendor/xterm.mjs";

const live = $("live"), code = $("code"), low = $("term"), narrow = matchMedia("(max-width: 1199.98px)");  // then there is room for the chat or for the code
const wrong = Object.fromEntries(["files", "code", "term"].map((id) => [id, $(`${id}-error`)]));
const quiet = alertLine();  // for a look that the human has not asked for

export function render() {
  renderBar();
  renderFiles();
  renderTabs();
  renderTerminals();
  lookAgain();
}

// ---- the panes

function turn(to) {  // in a narrow window, to the chat or to the code
  live.classList.toggle("codes", to === "code");
  $("views").querySelector(`[value=${to}]`).checked = true;
  view(viewed);  // everything has moved: a press counts again once the screen shows it
  settle();
  renderTerminals();  // one that has not been in view yet is drawn now
  if (to === "code" && ahead()) check(ahead());
}
$("views").onchange = ({ target }) => turn(target.value);
for (const width of [narrow, matchMedia("(max-width: 831.98px)")]) width.onchange = () => { view(viewed); lookAgain(); };  // the window itself can bring the chat back, or the code

function renderBar() {
  const n = state.requests.filter((r) => r.waiting).length;
  put($("needs"), n ? `${n} ${n > 1 ? "need" : "needs"} you` : "Nobody needs you");
  $("needs").disabled = !n;
}
$("needs").onclick = () => {
  turn("chat");
  viewed?.focus({ preventScroll: true });
};

function fold(away) {  // the terminals. What runs in them goes on
  live.classList.toggle("folded", away);
  $("fold").ariaExpanded = String(!away);
}
$("fold").onclick = () => fold(!live.classList.contains("folded"));

addEventListener("keydown", (event) => {  // Control ` as in VS Code: Tab belongs to the shell
  if (!event.ctrlKey || event.metaKey || event.altKey || event.code !== "Backquote" || !$("bar").checkVisibility() || document.querySelector("dialog[open]")) return;
  event.preventDefault();
  event.stopPropagation();
  if (low.contains(document.activeElement)) {
    if (!ahead()) turn("chat");  // in a narrow window the message box is there
    return void (ahead() ?? $("text")).focus();
  }
  turn("code");
  fold(false);
  (inFront()?.screen ?? $("open-term")).focus();
}, true);  // before the terminal, which takes every key

addEventListener("keydown", (event) => {  // save and close the file in view, wherever the keyboard is. In a terminal the ones with Control are the shell's
  const key = event.key.toLowerCase(), ours = event.metaKey || event.ctrlKey && !low.contains(document.activeElement);
  if (!ours || event.altKey || event.shiftKey || !["s", "w"].includes(key) || !$("bar").checkVisibility() || document.querySelector("dialog[open]")) return;
  if (!event.defaultPrevented && key === "s") ahead()?.editor.store();  // the editor has its own
  if (key === "w" && ahead() && code.checkVisibility()) close(ahead());
  event.preventDefault();
});

for (const grip of document.querySelectorAll(".grip")) {
  const tall = grip.ariaOrientation === "horizontal", pane = tall ? low : document.querySelector("main"), size = () => pane.getBoundingClientRect()[tall ? "height" : "width"];
  const set = (px) => {  // developer.css holds it within what there is room for
    live.style.setProperty(tall ? "--low" : "--chat", `${Math.round(px)}px`);
    grip.ariaValueNow = String(Math.round(100 * size() / (tall ? innerHeight : innerWidth)));
  };
  grip.onpointerdown = ({ pointerId }) => grip.setPointerCapture(pointerId);
  grip.onpointermove = ({ pointerId, clientX, clientY }) => {
    if (!grip.hasPointerCapture(pointerId)) return;
    const box = pane.getBoundingClientRect();
    if (tall) fold(false);
    set(tall ? box.bottom - clientY : clientX - box.left);
  };
  grip.onkeydown = ({ key }) => {
    const by = { ArrowUp: 24, ArrowDown: -24, ArrowRight: 24, ArrowLeft: -24 }[key];
    if (by && ["ArrowUp", "ArrowDown"].includes(key) === tall) set(size() + by);
  };
}

// ---- the list of files: the project's, or the copy of an agent that has one

let listed = "";  // whose files are on the list
const owners = new Map(), unfolded = new Map();  // room -> whose files that is there; and the same as `listed` -> the folders that are open

const place = () => ({ room_id: state.room, agent_id: Number($("whose").value) || null });

function renderFiles() {
  $("files").hidden = !state.room;
  sync($("whose"), [{ id: "", name: "Your folder" }, ...state.agents.filter((a) => a.branch).map((a) => ({ id: a.id, name: `${a.name}'s copy` }))],
    ({ id }) => h("option", { value: id }), (el, { name }) => put(el, name));
  $("whose").value = owners.get(state.room) ?? "";
  const { room_id, agent_id } = place(), now = `${room_id}/${agent_id}`;
  if (now === listed) return;
  listed = now;
  if (!unfolded.has(now)) unfolded.set(now, new Set());
  $("tree").replaceChildren();
  if (state.room) list($("tree"), "");
}
$("whose").onchange = () => {
  owners.set(state.room, $("whose").value);
  renderFiles();
};

async function list(el, folder, line = wrong.files) {  // what is in a folder, and in the folders in it that are open
  const asked = listed, answer = await act("list_folder", { ...place(), path: folder }, line);
  if (!answer || asked !== listed || !el.isConnected) return;
  const { entries, more } = answer.result;
  sync(el, [...entries, ...more ? [{ name: `${more} more are not shown`, kind: "more" }] : []].map((e) => ({ ...e, id: `${e.kind} ${e.name}` })),
    (e) => entry(e, folder ? `${folder}/${e.name}` : e.name));
  if (el === $("tree")) put(wrong.files, "");
  stop();
  for (const one of [...el.children]) if (one.open) await list(one.lastChild, one.path, line);
}

function stop(row) {  // the list is one stop for Tab: the row that had the keyboard last. The arrow keys lead on from there
  const rows = [...$("tree").querySelectorAll("summary, button")];
  row ??= rows.find((el) => el.tabIndex === 0 && el.checkVisibility()) ?? rows[0];
  for (const el of rows) if ((el.tabIndex === 0) !== (el === row)) el.tabIndex = el === row ? 0 : -1;
}
$("tree").addEventListener("focusin", ({ target }) => stop(target));

function entry({ name, kind }, path) {
  const shown = visible(name), title = shown.textContent;  // a long name is cut off on the list
  if (kind === "folder") {
    const inside = h("div"), ours = unfolded.get(listed), el = h("details", { path, open: ours.has(path) }, h("summary", { title }, icon("more"), shown), inside);
    el.ontoggle = () => {
      stop();
      if (!el.open) ours.delete(path);
      else if (!ours.has(path)) list(inside, path);  // else list() has made it, and looks into it by itself
      if (el.open) ours.add(path);
    };
    return el;
  }
  if (kind === "file") return h("button", { type: "button", className: "file", title, path, onclick: () => open(place(), path) }, shown);
  return h("span", { className: "file off", title: kind === "link" ? "A link. Open the file that it leads to" : "" }, shown);
}

$("tree").onkeydown = (event) => {  // up and down as in a list. Right and Left open and close a folder
  const rows = [...$("tree").querySelectorAll("summary, button")].filter((el) => el.checkVisibility()), on = document.activeElement;
  const by = { ArrowDown: 1, ArrowUp: -1 }[event.key], folder = on.matches("summary") && on.parentElement;
  if (by) rows[rows.indexOf(on) + by]?.focus();
  else if (folder && ["ArrowRight", "ArrowLeft"].includes(event.key)) folder.open = event.key === "ArrowRight";
  else return;
  event.preventDefault();
};

$("new-file").querySelector("form").onsubmit = async (event) => {
  event.preventDefault();
  const form = event.target, path = new FormData(form).get("path").trim(), where = place();
  if (!await act("save_file", { ...where, path, text: "", version: null }, form.querySelector(".error"))) return;
  form.reset();
  $("new-file").close();
  const folders = path.split("/").slice(0, -1).map((_, n, all) => all.slice(0, n + 1).join("/"));
  for (const one of folders) unfolded.get(listed).add(one);
  for (const el of $("tree").querySelectorAll("details")) el.open ||= folders.includes(el.path);
  list($("tree"), "");
  open(where, path);
};

// ---- the files that are open

const files = new Map();  // by whose it is and its path
const ahead = () => files.get(front.get(state.room));  // the one in view
const front = new Map();  // room -> which file that is

async function open(where, path) {
  turn("code");
  const id = `${where.room_id}/${where.agent_id ?? ""}/${path}`;
  if (!files.has(id)) {
    const answer = await act("read_file", { ...where, path }, wrong.code);
    if (!answer) return;
    const { edit } = await import("./editor.js"), { text, version } = answer.result;
    if (!files.has(id)) {  // a second click, while this one was read
      const host = h("div", { className: "editor" }), file = { id, where, path, version, host, unsaved: false, theirs: null, focus: () => file.editor.view.focus() };
      $("editors").append(host);
      file.editor = edit(host, path, text, { save: (now) => save(file, now), changed: (yes) => { file.unsaved = yes; renderTabs(); } });
      files.set(id, file);
    }
  }
  bring(id);
}

const called = ({ path, where }) => {  // an agent's copy has the same name as the human's own file
  const owner = where.agent_id && state.agents.find((a) => a.id === where.agent_id);
  return `${path.split("/").at(-1)}${owner ? ` (${owner.name})` : ""}`;
};

const writing = () => document.activeElement.matches("textarea, input, .editor");  // what loads late must not take the keyboard from there: half a message would land in a file, or in a shell

function bring(id) {
  put(wrong.code, "");
  front.set(files.get(id)?.where.room_id ?? state.room, id);  // it may have been read slowly, and another room be in view by now
  renderTabs();
  $("tabs").querySelector("[aria-current=true]")?.parentElement.scrollIntoView({ block: "nearest", inline: "nearest" });
  if (!writing()) ahead()?.focus();
  if (ahead()) check(ahead());
}

function renderTabs() {
  const all = [...files.values()].filter((f) => f.where.room_id === state.room), one = ahead();
  sync($("tabs"), all, ({ id, path, where }) => {
    const name = called({ path, where }), el = h("div", { className: "tab" }, h("button", { type: "button", title: path, onclick: () => bring(id) }, visible(name)),
      h("button", { type: "button", className: "close", title: "Close", ariaLabel: `Close ${name}`, onclick: () => close(files.get(id)) }, icon("no")));
    return el;
  }, (el, file) => {
    el.classList.toggle("unsaved", file.unsaved);
    el.firstChild.ariaCurrent = file === one ? "true" : null;
    el.firstChild.ariaDescription = file.unsaved ? "not saved" : null;
  });
  for (const file of files.values()) file.host.hidden = file !== one;
  $("no-file").hidden = Boolean(one) || !state.room;
  $("crumbs").hidden = !one;
  if (one) {
    $("crumb").replaceChildren(visible(one.path.replaceAll("/", " / ")));
    const owner = state.agents.find((a) => a.id === one.where.agent_id);
    put($("owner"), one.where.agent_id ? `${owner?.name}'s copy` : "Your folder");
    $("save").disabled = !one.unsaved;
  }
  $("theirs").hidden = !one?.theirs;
  if (one?.theirs) {
    put($("theirs-text"), one.theirs.version ? "This file has changed on disk since you opened it. Nothing was overwritten." : one.theirs.why.endsWith("No such file or directory") ? "This file is no longer there." : `This file can't be opened now: ${one.theirs.why}.`);
    put($("take"), one.theirs.version ? "Take the one on disk" : "Close it");
  }
  unsaved = [...files.values()].some((f) => f.unsaved);
  entitle();
}
$("save").onclick = () => {
  ahead().focus();  // the button is about to be off, and that would take the keyboard away
  ahead().editor.store();
};

async function save(file, text) {
  file.saving = true;
  const answer = await act("save_file", { ...file.where, path: file.path, text, version: file.version }, wrong.code);
  file.saving = false;
  if (answer) file.version = answer.result.version;
  else await check(file);  // it says what there is to choose
  return Boolean(answer);
}

async function check(file) {  // an agent, or a program in a terminal, may have changed it
  if (file.saving || !connected) return;
  const asked = file.version, answer = await act("read_file", { ...file.where, path: file.path }, quiet);
  if (file.saving || file.version !== asked || !connected || !files.has(file.id)) return;
  const now = answer?.result ?? { version: null, text: "", why: quiet.textContent };
  if (now.version === asked) file.theirs = null;
  else if (file.unsaved || !now.version) file.theirs = now;
  else if (file.host.checkVisibility()) take(file, now, true);  // else it would lose its place. It is looked at again when it comes into view
  if (file.theirs) put(wrong.code, "");  // the line above the text says it, with the choice
  renderTabs();
}

function take(file, { text, version }, unasked) {
  file.version = version;
  file.theirs = null;
  file.editor.load(text, unasked);
}
$("take").onclick = () => {
  const file = ahead();
  if (!file.theirs.version) return close(file);
  take(file, file.theirs);
  renderTabs();
  file.focus();
};
$("keep").onclick = async () => {
  const file = ahead();
  file.version = file.theirs.version;  // null: there is none, and it is made again
  file.theirs = null;
  file.focus();
  await file.editor.store(true);
  renderTabs();
};

function close(file) {
  if (!file.unsaved || confirm(`Close ${called(file)} without saving it?`)) drop(file);
}

function drop(file) {
  file.editor.view.destroy();
  file.host.remove();
  files.delete(file.id);
  const one = front.get(state.room);
  bring(files.has(one) ? one : [...files.values()].findLast((f) => f.where.room_id === state.room)?.id);
}

let soon = false;
function lookAgain() {  // at the disk: agents and terminals change it, and the hub does not hear of that. shortcut: seen after the next message, state or output, within two seconds
  if (soon) return;
  soon = true;
  setTimeout(async () => {
    if (!document.hidden && connected && state?.room && $("bar").checkVisibility()) {
      await list($("tree"), "", quiet);
      if (ahead()) await check(ahead());
    }
    soon = false;  // only now: a folder that does not answer must not take every connection that the browser has, and an Allow with them
  }, 2000);
}
addEventListener("focus", lookAgain);

// ---- terminals: the human's own shells. The hub holds them, and what they print comes with the page's one stream

const KEEP = 1 << 19;  // characters that wait to be drawn: all that the hub keeps, and more. Above that, and the oldest are left out
const terms = new Map(), facing = new Map();  // number -> a terminal; room -> the number of the one in view
const inFront = () => terms.get(facing.get(state?.room));  // the stream can be faster than the first state
let opening = 0;

// The content policy refuses a <style>. This takes its place in xterm.js (design/xterm/vendor.py): the same rules in a constructed style sheet.
customElements.define("own-style", class extends HTMLElement {
  #sheet = new CSSStyleSheet();
  set textContent(css) { this.#sheet.replaceSync(css); }
  connectedCallback() { document.adoptedStyleSheets.push(this.#sheet); }
  disconnectedCallback() { document.adoptedStyleSheets = document.adoptedStyleSheets.filter((sheet) => sheet !== this.#sheet); }
});
document.head.append(h("link", { rel: "stylesheet", href: "vendor/xterm.css" }));

function terminal(id) {
  // xterm.js answers what a program asks a terminal. If it only reads again what was asked before this page, it must not. `old`: how many characters that are, once it is known
  if (!terms.has(id)) terms.set(id, { id, next: 0, due: "", cut: false, typed: "", size: null, old: opening ? 0 : null });
  return terms.get(id);
}

export function print({ id, at, text }) {  // `at` counts characters, as Python does
  const one = terminal(id), all = [...text];
  if (at < one.next) text = all.slice(one.next - at).join("");  // the stream has begun again, and brings what is here already
  if (at > one.next && one.next) one.cut = true;
  one.next = Math.max(one.next, at + all.length);
  one.due += text;
  if (one.due.length > KEEP) Object.assign(one, { due: one.due.slice(-KEEP), cut: true });
  draw(one);
  lookAgain();
}

async function draw(one) {
  if (!one.screen || one.drawing) return;
  one.drawing = true;
  while (one.due && terms.has(one.id)) {
    one.old ??= one.due.length;
    if (one.cut) Object.assign(one, { cut: false, old: 0 }).screen.reset();
    const text = one.due.slice(0, 4096);  // not all of it: between two pieces the page gets to its buttons
    one.due = one.due.slice(text.length);
    await new Promise((shown) => one.screen.write(text, shown));
    one.old = Math.max(0, one.old - text.length);
  }
  one.drawing = false;
}

function build(one) {  // only once it is in view: before that it has no size
  one.host = h("div", { className: "screen" });
  $("screens").append(one.host);
  const css = getComputedStyle(low);
  const screen = one.screen = new Terminal({  // shortcut: a screen reader gets none of what it prints. screenReaderMode loses letters like ü; try it with a new xterm.js
    fontFamily: css.getPropertyValue("--mono"), fontSize: 12.5, lineHeight: 1.2, scrollback: 5000, cursorBlink: !matchMedia("(prefers-reduced-motion: reduce)").matches,
    minimumContrastRatio: 4.5,
    linkHandler: { activate() {} },  // else a link that a program prints opens a window
    theme: { background: css.backgroundColor, foreground: css.color, cursor: css.color, selectionBackground: "#264f78" },
  });
  // xterm.js goes through these one by one, up to 2147483647 of them, and a file that is shown with `cat` can say so. No screen has that many.
  for (const final of "bILMSTZ") screen.parser.registerCsiHandler({ final }, ([n]) => n > ("bIZ".includes(final) ? screen.cols : screen.rows));
  for (const color of [4, 10, 11, 12]) screen.parser.registerOscHandler(color, (what) => !what.includes("?"));  // a program may ask for one, and set none: text must stay readable
  screen.open(one.host);
  screen.textarea.ariaLabel = `Terminal ${one.id}. Control ${"`"} leaves it`;
  screen.attachCustomKeyEventHandler((event) => {
    if (event.key !== "Enter" || !event.shiftKey) return true;
    if (event.type === "keydown") type(one, "\x1b\r");  // a new line in Claude Code, as its /terminal-setup has it for other terminals
    event.preventDefault();
    return false;
  });
  screen.onData((text) => { if (one.old === 0 || window.event) type(one, text); });  // a key comes with an event of the page's, and an answer does not
  screen.onResize((size) => { one.size = size; send(one); });
  screen.textarea.addEventListener("focus", () => { one.size = { rows: screen.rows, cols: screen.cols }; send(one); });  // another tab may have another size
}

function type(one, text) {
  one.typed += text;
  send(one);
}

async function send(one) {  // one request at a time: of two, the later one could arrive first
  if (one.sending) return;
  one.sending = true;
  while (one.typed || one.size) {
    const { typed, size } = one;
    Object.assign(one, { typed: "", size: null });
    if (size) await act("resize_terminal", { terminal_id: one.id, rows: size.rows, cols: size.cols }, quiet);  // a line about it would change the size again
    if (typed) await act("type_terminal", { terminal_id: one.id, text: typed }, wrong.term);
  }
  one.sending = false;
}

const CELL = { width: 7.6, height: 18, bar: 14 };  // until a terminal has been drawn: what one letter takes, and the scroll bar

function space() {  // rows and columns that there is room for
  const drawn = inFront()?.host?.querySelector(".xterm-screen"), at = drawn?.getBoundingClientRect(), { clientWidth, clientHeight } = $("screens");
  if (at?.width) Object.assign(CELL, { width: at.width / inFront().screen.cols, height: at.height / inFront().screen.rows });
  const most = (n) => Math.min(1000, Math.max(2, Math.floor(n)));
  return { rows: most(clientHeight / CELL.height), cols: most((clientWidth - CELL.bar) / CELL.width) };
}

function fit() {
  const one = inFront();
  if (!one?.screen || !$("screens").clientHeight || !one.host.checkVisibility()) return;
  const { rows, cols } = space();
  one.screen.resize(cols, rows);
}
new ResizeObserver(fit).observe($("screens"));

async function start() {
  fold(false);
  turn("code");
  opening++;
  const where = state.room, answer = await act("open_terminal", { room_id: where, ...space() }, wrong.term);
  if (answer) {
    terminal(answer.result);
    facing.set(where, answer.result);
  }
  opening--;
  if (answer) refresh();
  wanted = answer?.result;  // the keys go there, once it is on the page
}
let wanted = null;
for (const id of ["open-term", "add-term"]) $(id).onclick = start;

function renderTerminals() {
  const all = state.terminals.filter((t) => t.room === state.room), there = new Set(state.terminals.map((t) => t.id));
  for (const [id, one] of terms) if (!there.has(id) && !opening && id !== wanted) {
    one.screen?.dispose();
    one.host?.remove();
    terms.delete(id);
  }
  if (!all.some((t) => t.id === facing.get(state.room))) facing.set(state.room, all.at(-1)?.id);
  const one = all.length ? terminal(facing.get(state.room)) : null, ended = all.find((t) => t.id === one?.id && t.code !== null);
  sync($("terms"), all, ({ id }) => h("div", { className: "tab" },
    h("button", { type: "button", onclick: () => { fold(false); facing.set(state.room, id); wanted = id; renderTerminals(); } }, `Terminal ${id}`),
    h("button", { type: "button", className: "close", title: "End this terminal", ariaLabel: `End terminal ${id}`, onclick: () => act("close_terminal", { terminal_id: id }, wrong.term) }, icon("no"))),
  (el, { id }) => { el.firstChild.ariaCurrent = id === one?.id ? "true" : null; });
  if (one && one.id === wanted) $("terms").querySelector("[aria-current=true]").parentElement.scrollIntoView({ block: "nearest", inline: "nearest" });
  $("no-term").hidden = Boolean(one) || !state.room;
  $("add-term").hidden = !one;
  put($("term-ended"), ended ? "This shell has ended." : "");
  if (one && !one.screen && $("screens").checkVisibility()) build(one);
  for (const other of terms.values()) if (other.host) other.host.hidden = other !== one;
  fit();
  if (one) draw(one);
  if (one && one.id === wanted) {
    wanted = null;
    if (!writing()) one.screen?.focus();
  }
}
