// What the page's editor uses of CodeMirror 6, and nothing else. build.mjs makes ../static/vendor/codemirror.js of it.
export { EditorState } from "@codemirror/state";
export { EditorView, keymap, lineNumbers, highlightActiveLine, highlightActiveLineGutter, highlightSpecialChars, drawSelection } from "@codemirror/view";
export { defaultKeymap, history, historyKeymap, indentWithTab } from "@codemirror/commands";
export { bracketMatching, HighlightStyle, indentOnInput, indentUnit, syntaxHighlighting } from "@codemirror/language";
export { closeBrackets, closeBracketsKeymap } from "@codemirror/autocomplete";
export { highlightSelectionMatches, search, searchKeymap } from "@codemirror/search";
export { tags } from "@lezer/highlight";
// The languages themselves. javascript(), html() and so on would bring completion with them.
export { jsxLanguage, tsxLanguage, typescriptLanguage } from "@codemirror/lang-javascript";
export { pythonLanguage } from "@codemirror/lang-python";
export { htmlLanguage } from "@codemirror/lang-html";
export { cssLanguage } from "@codemirror/lang-css";
export { jsonLanguage } from "@codemirror/lang-json";
export { markdownLanguage } from "@codemirror/lang-markdown";
