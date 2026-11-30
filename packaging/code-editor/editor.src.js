// The Files panel's editor (founder, 2026-11-30): CodeMirror 6, the editor Open WebUI's code blocks
// use, built by build.sh into code-editor.js (one IIFE, global `EarendelEditor`) and loaded from the
// app's Resources by CodeEditor.swift. No network: everything is in this file.
//
// Swift → page: EarendelEditor.open / replace / text / setReadOnly / setWrap / theme / markSaved /
// find / findNext / findPrevious / gotoLine, called with callAsyncJavaScript arguments (never text
// pasted into a script). The app's Edit and View menus call these too (CodeEditor.swift); wrap has
// no key here: on macOS CodeMirror never runs an ⌥-letter binding (⌥ types a character), so View ›
// «A capo automatico» (⌥⌘Z) toggles it from Swift.
// Page → Swift: window.webkit.messageHandlers.earendelEditor.postMessage({type, ...}) with only
// {type: "ready"}, {type: "edit", text: String, documentID: String} and {type: "save", text: String}.
//
// `tokens` and `languageOf` need no DOM, so tests/test_code_editor.cjs runs them in Node.

import { EditorState, Compartment, Annotation } from '@codemirror/state';
import {
  EditorView, keymap, lineNumbers, highlightActiveLine, highlightActiveLineGutter,
  drawSelection, highlightSpecialChars, rectangularSelection,
} from '@codemirror/view';
import { defaultKeymap, history, historyKeymap, indentWithTab } from '@codemirror/commands';
import {
  searchKeymap, highlightSelectionMatches, openSearchPanel, gotoLine as openGotoLine,
  findNext as searchNext, findPrevious as searchPrevious,
} from '@codemirror/search';
import {
  syntaxHighlighting, foldGutter, foldKeymap, bracketMatching, indentOnInput,
  StreamLanguage, ensureSyntaxTree, indentUnit,
} from '@codemirror/language';
import { tags as t, tagHighlighter, highlightTree } from '@lezer/highlight';
import { javascript } from '@codemirror/lang-javascript';
import { python } from '@codemirror/lang-python';
import { json } from '@codemirror/lang-json';
import { html } from '@codemirror/lang-html';
import { css } from '@codemirror/lang-css';
import { sql } from '@codemirror/lang-sql';
import { markdown } from '@codemirror/lang-markdown';
import { cpp } from '@codemirror/lang-cpp';
import { go } from '@codemirror/lang-go';
import { java } from '@codemirror/lang-java';
import { xml } from '@codemirror/lang-xml';
import { rust } from '@codemirror/lang-rust';
import { yaml } from '@codemirror/lang-yaml';
import { swift } from '@codemirror/legacy-modes/mode/swift';
import { shell } from '@codemirror/legacy-modes/mode/shell';
import { toml } from '@codemirror/legacy-modes/mode/toml';
import { ruby } from '@codemirror/legacy-modes/mode/ruby';

// MARK: Languages

const LANGUAGES = {
  javascript: () => javascript({ jsx: true }),
  typescript: () => javascript({ jsx: true, typescript: true }),
  python: () => python(),
  json: () => json(),
  html: () => html(),
  css: () => css(),
  sql: () => sql(),
  markdown: () => markdown(),
  cpp: () => cpp(),
  go: () => go(),
  java: () => java(),
  xml: () => xml(),
  rust: () => rust(),
  yaml: () => yaml(),
  swift: () => StreamLanguage.define(swift),
  shell: () => StreamLanguage.define(shell),
  toml: () => StreamLanguage.define(toml),
  ruby: () => StreamLanguage.define(ruby),
};

const EXTENSIONS = {
  js: 'javascript', mjs: 'javascript', cjs: 'javascript', jsx: 'javascript',
  ts: 'typescript', mts: 'typescript', cts: 'typescript', tsx: 'typescript',
  py: 'python', pyi: 'python', pyw: 'python',
  json: 'json', jsonl: 'json', webmanifest: 'json', 'json5': 'json',
  html: 'html', htm: 'html', xhtml: 'html', vue: 'html', svelte: 'html',
  css: 'css', scss: 'css', less: 'css',
  sql: 'sql',
  md: 'markdown', markdown: 'markdown', mdx: 'markdown',
  c: 'cpp', h: 'cpp', cc: 'cpp', cpp: 'cpp', cxx: 'cpp', hpp: 'cpp', hh: 'cpp', hxx: 'cpp', m: 'cpp', mm: 'cpp', ino: 'cpp',
  go: 'go',
  java: 'java',
  xml: 'xml', plist: 'xml', svg: 'xml', xsd: 'xml', xsl: 'xml', storyboard: 'xml', xib: 'xml', csproj: 'xml',
  rs: 'rust',
  yml: 'yaml', yaml: 'yaml',
  swift: 'swift',
  sh: 'shell', bash: 'shell', zsh: 'shell', command: 'shell', ksh: 'shell',
  toml: 'toml',
  rb: 'ruby', rake: 'ruby', gemspec: 'ruby',
};

const NAMES = {
  '.bashrc': 'shell', '.zshrc': 'shell', '.profile': 'shell', '.bash_profile': 'shell', '.zprofile': 'shell', '.envrc': 'shell',
  gemfile: 'ruby', rakefile: 'ruby', podfile: 'ruby', 'cargo.lock': 'toml', 'pipfile': 'toml',
};

/** The language id for a file name ("main.py" → "python"), or null: shown plain, with its gutter. */
export function languageOf(name) {
  const base = String(name || '').split('/').pop().toLowerCase();
  if (NAMES[base]) return NAMES[base];
  const dot = base.lastIndexOf('.');
  if (dot <= 0 && !base.startsWith('.')) return null;
  return EXTENSIONS[base.slice(dot + 1)] || null;
}

export const languageIDs = Object.keys(LANGUAGES);

function languageExtension(id) {
  const make = id && LANGUAGES[id];
  return make ? make() : [];
}

// MARK: Colours
// One class per token kind; the colours are CSS variables set by `theme` from Swift's CodePalette
// (one table for light and dark, checked for AA there). Same kinds as the chat's code blocks.

export const highlighter = tagHighlighter([
  { tag: [t.keyword, t.controlKeyword, t.definitionKeyword, t.moduleKeyword, t.operatorKeyword, t.modifier], class: 'tok-keyword' },
  { tag: [t.string, t.special(t.string), t.regexp, t.escape, t.character, t.attributeValue], class: 'tok-string' },
  { tag: [t.comment, t.lineComment, t.blockComment, t.docComment], class: 'tok-comment' },
  { tag: [t.number, t.integer, t.float], class: 'tok-number' },
  { tag: [t.typeName, t.className, t.namespace, t.standard(t.typeName)], class: 'tok-type' },
  { tag: [t.function(t.variableName), t.function(t.propertyName), t.function(t.definition(t.variableName)), t.macroName], class: 'tok-function' },
  { tag: [t.bool, t.null, t.atom, t.self, t.unit, t.constant(t.variableName), t.standard(t.variableName)], class: 'tok-constant' },
  { tag: [t.propertyName, t.attributeName, t.labelName, t.definition(t.propertyName)], class: 'tok-property' },
  { tag: [t.tagName, t.angleBracket], class: 'tok-tag' },
  { tag: [t.meta, t.processingInstruction, t.documentMeta, t.annotation], class: 'tok-meta' },
  { tag: t.heading, class: 'tok-heading' },
  { tag: [t.link, t.url], class: 'tok-link' },
  { tag: t.emphasis, class: 'tok-emphasis' },
  { tag: t.strong, class: 'tok-strong' },
  { tag: t.invalid, class: 'tok-invalid' },
]);

/**
 * The coloured spans of `text` as `name`'s language would show them: [{from, to, cls}]. Parses only
 * up to `upTo` (default all) within `timeout` ms, as the editor does for what is on screen, so a
 * large file never blocks. No DOM.
 */
export function tokens(text, name, upTo, timeout = 200) {
  const id = languageOf(name);
  const state = EditorState.create({ doc: String(text), extensions: [languageExtension(id)] });
  const end = Math.min(upTo == null ? state.doc.length : upTo, state.doc.length);
  const tree = ensureSyntaxTree(state, end, timeout);
  const out = [];
  if (!tree) return out;
  highlightTree(tree, highlighter, (from, to, cls) => out.push({ from, to, cls }), 0, end);
  return out;
}

// MARK: The view

const PHRASES_IT = {
  'Go to line': 'Vai alla riga', 'go': 'vai', 'Find': 'Trova', 'Replace': 'Sostituisci', 'next': 'successivo',
  'previous': 'precedente', 'all': 'tutti', 'match case': 'maiuscole/minuscole', 'by word': 'parola intera',
  'regexp': 'espressione regolare', 'replace': 'sostituisci', 'replace all': 'sostituisci tutti', 'close': 'chiudi',
  'current match': 'corrispondenza attuale', 'on line': 'alla riga', 'replaced $ matches': 'sostituite $ corrispondenze',
  'replaced match on line $': 'sostituita la corrispondenza alla riga $', 'Folded lines': 'Righe compresse',
  'Unfolded lines': 'Righe espanse', 'Fold line': 'Comprimi', 'Unfold line': 'Espandi', 'to': 'a',
  'folded code': 'codice compresso', 'unfold': 'espandi',
};

const external = Annotation.define();
const language = new Compartment();
const readOnly = new Compartment();
const wrapping = new Compartment();
const phrases = new Compartment();
let view = null;
let dirty = false;
let documentID = "";

function post(message) {
  try { window.webkit.messageHandlers.earendelEditor.postMessage(message); } catch (e) { /* outside the app */ }
}

function baseExtensions() {
  return [
    lineNumbers(), highlightActiveLineGutter(), foldGutter(), highlightSpecialChars(), history(), drawSelection(),
    indentOnInput(), bracketMatching(), rectangularSelection(), highlightActiveLine(), highlightSelectionMatches(),
    syntaxHighlighting(highlighter), indentUnit.of('    '),
    keymap.of([
      { key: 'Mod-s', run: () => { post({ type: 'save', documentID, text: view.state.sliceDoc() }); return true; } },
      { key: 'Mod-l', run: openGotoLine },
      ...searchKeymap, ...foldKeymap, ...historyKeymap, ...defaultKeymap, indentWithTab,
    ]),
    language.of([]), readOnly.of([]), wrapping.of([]), phrases.of([]),
    EditorView.updateListener.of((update) => {
      if (update.docChanged && !update.transactions.some((tr) => tr.annotation(external))) {
        dirty = true;
        post({ type: 'edit', documentID, text: update.state.sliceDoc() });
      }
    }),
  ];
}

let wrapped = false;
let locked = false;

function lockExtensions(value) { return value ? [EditorState.readOnly.of(true)] : []; }

/** Shows `text` as `name`; a new file starts clean at the top. */
export function open(text, name, options = {}) {
  const parent = document.getElementById('editor');
  const state = EditorState.create({ doc: String(text), extensions: baseExtensions() });
  if (!view) view = new EditorView({ state, parent });
  else view.setState(state);
  view.dispatch({
    effects: [
      language.reconfigure(languageExtension(languageOf(name))),
      readOnly.reconfigure(lockExtensions(!!options.readOnly)),
      wrapping.reconfigure(options.wrap ? EditorView.lineWrapping : []),
      phrases.reconfigure(options.lang === 'it' ? EditorState.phrases.of(PHRASES_IT) : []),
    ],
  });
  locked = !!options.readOnly;
  wrapped = !!options.wrap;
  dirty = !!options.dirty;
  documentID = options.documentID;
  view.scrollDOM.scrollTop = 0;
  return languageOf(name);
}

/** The file changed on disk and nothing was edited: its new text, keeping scroll and cursor. */
export function replace(text) {
  if (!view) return false;
  const next = String(text);
  if (next === view.state.sliceDoc()) return false;
  const top = view.scrollDOM.scrollTop;
  const head = Math.min(view.state.selection.main.head, next.length);
  view.dispatch({ changes: { from: 0, to: view.state.doc.length, insert: next }, selection: { anchor: head }, annotations: external.of(true) });
  view.scrollDOM.scrollTop = top;
  dirty = false;
  return true;
}

export function text() { return view ? view.state.sliceDoc() : ''; }
export function isDirty() { return dirty; }
export function markSaved() { dirty = false; }

export function setReadOnly(value) {
  locked = !!value;
  if (view) view.dispatch({ effects: readOnly.reconfigure(lockExtensions(locked)) });
}

export function setWrap(value) {
  wrapped = !!value;
  if (view) view.dispatch({ effects: wrapping.reconfigure(wrapped ? EditorView.lineWrapping : []) });
}

export function find() { if (view) { view.focus(); openSearchPanel(view); } }
/** Edit › Trova successivo / precedente: the next match of the find bar's text (the bar opens if closed). */
export function findNext() { if (view) { view.focus(); searchNext(view); } }
export function findPrevious() { if (view) { view.focus(); searchPrevious(view); } }
export function gotoLine() { if (view) { view.focus(); openGotoLine(view); } }
export function focus() { if (view) view.focus(); }

/** The colours: {background, text, gutter, gutterText, selection, activeLine, keyword, string, …}. */
export function theme(palette) {
  const root = document.documentElement.style;
  for (const [key, value] of Object.entries(palette || {})) {
    if (/^[a-zA-Z]+$/.test(key) && /^#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?$/.test(String(value))) root.setProperty('--' + key, value);
  }
}

if (typeof document !== 'undefined' && document.getElementById && document.getElementById('editor')) {
  open('', '', {});
  post({ type: 'ready' });
}
