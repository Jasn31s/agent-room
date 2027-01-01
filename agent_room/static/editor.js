// The editor of the Developer look: CodeMirror 6 with VS Code's dark colors, and its keys. developer.js loads it, and the 550 kB under it,
// only when a file is opened.
import {
  EditorState, EditorView, HighlightStyle, bracketMatching, closeBrackets, closeBracketsKeymap, cssLanguage, defaultKeymap, drawSelection,
  highlightActiveLine, highlightActiveLineGutter, highlightSelectionMatches, highlightSpecialChars, history, historyKeymap, htmlLanguage,
  indentOnInput, indentUnit, indentWithTab, jsonLanguage, jsxLanguage, keymap, lineNumbers, markdownLanguage, pythonLanguage, search,
  searchKeymap, syntaxHighlighting, tags as t, tsxLanguage, typescriptLanguage,
} from "./vendor/codemirror.js";

const LANGUAGES = { __proto__: null,
  js: jsxLanguage, mjs: jsxLanguage, cjs: jsxLanguage, jsx: jsxLanguage, ts: typescriptLanguage, mts: typescriptLanguage, cts: typescriptLanguage,
  tsx: tsxLanguage, py: pythonLanguage, pyi: pythonLanguage, html: htmlLanguage, htm: htmlLanguage, css: cssLanguage, json: jsonLanguage,
  md: markdownLanguage, markdown: markdownLanguage,
};

const COLORS = HighlightStyle.define([  // Dark+
  { tag: [t.comment, t.meta], color: "#719f5c" },
  { tag: [t.keyword, t.bool, t.null, t.self, t.tagName, t.definitionKeyword, t.modifier, t.operatorKeyword, t.atom], color: "#569cd6" },
  { tag: [t.controlKeyword, t.moduleKeyword], color: "#c586c0" },
  { tag: [t.string, t.special(t.string), t.attributeValue, t.monospace], color: "#ce9178" },
  { tag: [t.number, t.unit, t.color], color: "#b5cea8" },
  { tag: t.regexp, color: "#d97777" },
  { tag: [t.escape, t.character], color: "#d7ba7d" },
  { tag: [t.variableName, t.propertyName, t.attributeName, t.labelName], color: "#9cdcfe" },
  { tag: [t.function(t.variableName), t.function(t.propertyName), t.function(t.definition(t.variableName)), t.function(t.definition(t.propertyName))], color: "#dcdcaa" },
  { tag: [t.typeName, t.className, t.namespace], color: "#4ec9b0" },
  { tag: t.angleBracket, color: "#929292" },
  { tag: t.heading, color: "#569cd6", fontWeight: "bold" },
  { tag: t.strong, fontWeight: "bold" },
  { tag: t.emphasis, fontStyle: "italic" },
  { tag: t.strikethrough, textDecoration: "line-through" },
  { tag: [t.link, t.url], color: "#4daafc", textDecoration: "underline" },
  { tag: t.invalid, color: "#f76060" },
]);

const THEME = EditorView.theme({
  "&": { height: "100%", background: "#1e1e1e", color: "#d4d4d4", fontSize: "13px" },
  "&.cm-focused": { outline: "none" },  // the cursor and its line show it, as in VS Code
  ".cm-scroller": { fontFamily: "var(--mono)", lineHeight: "20px" },
  ".cm-content": { caretColor: "#aeafad" },
  ".cm-cursor": { borderLeft: "2px solid #aeafad" },
  ".cm-gutters": { background: "#1e1e1e", color: "#858585", border: "0" },
  ".cm-lineNumbers .cm-gutterElement": { minWidth: "44px", padding: "0 16px 0 8px" },
  ".cm-activeLine": { background: "#ffffff0a" },
  ".cm-activeLineGutter": { background: "none", color: "#c6c6c6" },
  "&:not(.cm-focused) .cm-activeLine": { background: "none" },
  ".cm-selectionBackground": { background: "#3a3d41 !important" },
  "&.cm-focused .cm-selectionBackground": { background: "#264f78 !important" },
  ".cm-selectionMatch": { background: "#add6ff26" },
  "&.cm-focused .cm-matchingBracket": { background: "#0064001a", outline: "1px solid #888" },
  "&.cm-focused .cm-nonmatchingBracket": { background: "none", color: "#f44747" },
  ".cm-searchMatch": { background: "#ea5c0055" },
  ".cm-searchMatch-selected": { background: "#9e6a03" },
  ".cm-specialChar": { color: "#1e1e1e", background: "#f0b72f", borderRadius: "2px" },  // a character that cannot be seen, or that reorders others
  ".cm-panels": { background: "#252526", color: "#cccccc", borderBottom: "1px solid #454545" },
  ".cm-panels *": { fontFamily: "var(--text)" },
  ".cm-textfield, .cm-button": { background: "#3c3c3c", color: "#cccccc", border: "1px solid #6b6b6b", borderRadius: "2px" },
  ".cm-button:active": { background: "#505050" },
  ".cm-panels :focus-visible": { outline: "1px solid #007fd4" },
  ".cm-panel.cm-search [name=close]": { color: "#cccccc" },
}, { dark: true });

// Returns where a place in the old text is in the new one: as far below the nearest line that is in each of them just once.
// shortcut: lines that are put in between the two move it; compare the texts properly if that shows
function follow(old, now) {
  const [was, is] = [old, now].map((text) => {
    const at = new Map();
    text.toJSON().forEach((line, n) => at.set(line, at.has(line) ? 0 : n + 1));
    return (line) => at.get(line);
  });
  return (pos) => {
    const { number, from } = old.lineAt(pos);
    let n = number;
    while (n && !(was(old.line(n).text) && is(old.line(n).text))) n--;
    const there = now.line(Math.min(now.lines, n ? is(old.line(n).text) + number - n : number));
    return Math.min(there.to, there.from + pos - from);
  };
}

// `host`: an empty element, whose height the editor fills. `save(text)` returns whether it is saved, and `changed(unsaved)` hears of each edit.
export function edit(host, name, text, { save, changed }) {
  // CodeMirror adds its styles by script. In a shadow root it does so with a constructed sheet, and anywhere else with a <style> element,
  // which the content policy refuses.
  const root = host.attachShadow({ mode: "open" });
  let doc = EditorState.create({ doc: text }).doc, saving = false, again = false;

  async function store(anyway = false) {  // also if it is what was opened or saved last: then that has gone from the disk
    again = true;
    if (saving) return;
    saving = true;
    try {
      while (again) {
        again = false;
        const now = view.state.doc;
        if ((now.eq(doc) && !anyway) || !await save(now.toString())) continue;
        doc = now;
        changed(!view.state.doc.eq(doc));
      }
    } finally { saving = false; }
  }

  const kind = LANGUAGES[/\.(\w+)$/.exec(name)?.[1].toLowerCase()];
  const heavy = (some) => kind === markdownLanguage && some.split(/\n\s*\n/).some((part) => part.length > 20_000);  // it reads a paragraph in one go, and a made-up one holds up the page
  const extensions = (some) => [
    keymap.of([{ key: "Mod-s", scope: "editor search-panel", preventDefault: true, run: () => { store(); return true; } },
      // For two seconds Tab then leaves the editor. CodeMirror does that itself, but not if Escape has something else to do, like closing the search.
      { key: "Escape", run: (editor) => { editor.setTabFocusMode(2000); return false; } },
      ...closeBracketsKeymap, ...defaultKeymap, ...searchKeymap, ...historyKeymap, indentWithTab]),
    EditorView.contentAttributes.of({ "aria-label": name, "aria-description": "Escape, then Tab, leaves the editor" }),
    EditorState.allowMultipleSelections.of(true),
    // shortcut: the first indented line speaks for the file; ask the language, or an .editorconfig, if that guesses wrong too often
    indentUnit.of(/^(\t| {2,8})\S/m.exec(text)?.[1] ?? (kind === pythonLanguage ? "    " : "  ")), EditorState.tabSize.of(4),
    lineNumbers(), highlightActiveLine(), highlightActiveLineGutter(), history(), drawSelection(), indentOnInput(), bracketMatching(), closeBrackets(),
    highlightSelectionMatches(), search({ top: true }), heavy(some) ? [] : kind ?? [], syntaxHighlighting(COLORS), THEME,
    // HIDDEN is the page's (app.js). A tab is no surprise here, nor is what joins an emoji.
    highlightSpecialChars({ addSpecialChars: new RegExp(`(?![\\t\\ufe0f\\u200d])(?:${HIDDEN.source})`, "gu") }),
    EditorView.updateListener.of((update) => { if (update.docChanged) changed(!update.state.doc.eq(doc)); }),
  ];
  const view = new EditorView({ root, parent: root, state: EditorState.create({ doc, extensions: extensions(text) }) });
  // The one on disk, in place of all this. The cursor stays on its line, and the lines in view stay there. Undo brings the old one back, but not if
  // the human did not ask for this: they would undo their own last change, and save over what is new.
  function load(next, unasked) {
    const old = view.state.doc;
    doc = EditorState.create({ doc: next }).doc;
    const mapPos = follow(old, doc), selection = { anchor: mapPos(view.state.selection.main.head) };
    const effects = view.scrollSnapshot().map({ mapPos });  // and not scrollTop: the height of the new lines is not known yet
    if (unasked || heavy(next)) {
      view.setState(EditorState.create({ doc, selection, extensions: extensions(next) }));
      view.dispatch({ effects });
    } else view.dispatch({ changes: { from: 0, to: old.length, insert: doc }, selection, effects });
    changed(false);
  }

  return { store, load, view };
}
