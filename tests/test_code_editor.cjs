// The Files panel's editor (packaging/code-editor/code-editor.js, CodeMirror 6): the shipped bundle
// itself, loaded without a DOM, colours the right tokens for each listed language, leaves an
// unknown kind plain, and parses a 2 MB file only as far as asked within a time bound.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const { test } = require('node:test');

const source = fs.readFileSync('packaging/code-editor/code-editor.js', 'utf8');
const context = { console, setTimeout, clearTimeout, queueMicrotask };
vm.createContext(context);
vm.runInContext(source + '\n;globalThis.EarendelEditor = EarendelEditor;', context);
const editor = context.EarendelEditor;

/** The classes on the first occurrence of `word` in `text`. */
function classOf(text, name, word) {
  const at = text.indexOf(word);
  assert.ok(at >= 0, word);
  return editor.tokens(text, name).filter((t) => t.from <= at && t.to >= at + word.length).map((t) => t.cls).join(' ');
}

test('the bundle loads without a DOM and offers its API', () => {
  for (const name of ['open', 'replace', 'text', 'setReadOnly', 'setWrap', 'theme', 'markSaved', 'find', 'findNext', 'findPrevious',
                      'gotoLine', 'tokens', 'languageOf']) {
    assert.equal(typeof editor[name], 'function', name);
  }
});

test('no ⌥-letter key in the page: on macOS CodeMirror never runs one (⌥Z typed «Ω»); wrap is View › ⌥⌘Z', () => {
  const page = fs.readFileSync('packaging/code-editor/editor.src.js', 'utf8');
  assert.doesNotMatch(page, /key: 'Alt-[a-z]'/);
});

test('Swift, Python and JSON: keyword, string and comment each coloured', () => {
  const swift = 'import Cocoa\n// a note\nlet greeting = "hello"\nfunc run() -> Int { return 42 }\n';
  assert.match(classOf(swift, 'App.swift', 'let'), /tok-keyword/);
  assert.match(classOf(swift, 'App.swift', '"hello"'), /tok-string/);
  assert.match(classOf(swift, 'App.swift', '// a note'), /tok-comment/);
  assert.match(classOf(swift, 'App.swift', '42'), /tok-number/);
  const python = '# a note\ndef main():\n    return "hello"\n';
  assert.match(classOf(python, 'main.py', 'def'), /tok-keyword/);
  assert.match(classOf(python, 'main.py', '"hello"'), /tok-string/);
  assert.match(classOf(python, 'main.py', '# a note'), /tok-comment/);
  assert.match(classOf(python, 'main.py', 'main'), /tok-function/);
  const data = '{"name": "earendel", "count": 3, "on": true}';
  assert.match(classOf(data, 'package.json', '"name"'), /tok-property/);
  assert.match(classOf(data, 'package.json', '"earendel"'), /tok-string/);
  assert.match(classOf(data, 'package.json', '3'), /tok-number/);
  const kinds = new Set(editor.tokens(swift, 'App.swift').map((t) => t.cls));
  assert.ok(kinds.size >= 3, [...kinds].join(','));
});

test('every listed language has a parser that colours a keyword or a comment', () => {
  const samples = {
    'a.swift': ['struct A {}', 'struct'], 'a.rs': ['fn main() {}', 'fn'], 'a.py': ['import os', 'import'],
    'a.js': ['const a = 1', 'const'], 'a.ts': ['interface A {}', 'interface'], 'a.json': ['{"a": 1}', '"a"'],
    'a.yaml': ['# note\na: 1', '# note'], 'a.toml': ['# note\na = 1', '# note'], 'a.html': ['<!-- note --><p>x</p>', '<!-- note -->'],
    'a.css': ['/* note */ p { color: red }', '/* note */'], 'a.sh': ['# note\necho hi', '# note'], 'a.sql': ['SELECT 1', 'SELECT'],
    'README.md': ['# Title', 'Title'], 'a.c': ['int main() { return 0; }', 'return'], 'a.cpp': ['class A {};', 'class'],
    'a.go': ['package main', 'package'], 'A.java': ['public class A {}', 'public'], 'a.rb': ['def a; end', 'def'],
    'a.xml': ['<!-- note --><a/>', '<!-- note -->'],
  };
  for (const [name, [text, word]] of Object.entries(samples)) {
    assert.ok(editor.languageOf(name), name + ' has a language');
    assert.match(classOf(text, name, word), /tok-(keyword|comment|property|heading)/, name);
  }
  assert.equal(editor.languageOf('Gemfile'), 'ruby');
  assert.equal(editor.languageOf('.zshrc'), 'shell');
});

test('an unknown kind is plain', () => {
  assert.equal(editor.languageOf('notes.unknownkind'), null);
  assert.equal(editor.languageOf('LICENSE'), null);
  assert.equal(editor.tokens('let x = "y" // z', 'notes.unknownkind').length, 0);
});

test('a 2 MB file is parsed only as far as asked, within a bound', () => {
  const line = 'let value = "some text here" // and a comment\n';
  const big = line.repeat(Math.ceil(2_000_000 / line.length));
  assert.ok(big.length >= 2_000_000);
  const started = Date.now();
  const shown = editor.tokens(big, 'Big.swift', 5_000, 200);
  const took = Date.now() - started;
  assert.ok(took < 2_000, `took ${took} ms`);
  assert.ok(shown.length > 0);
  assert.ok(shown.every((t) => t.to <= 5_000), 'nothing coloured past what was asked');
});

test('the page\'s palette outranks CodeMirror\'s light base theme on the gutter, its active line and the panels', () => {
  // Acceptance 2026-11-30: in dark mode the line-number gutter was a white strip. CodeMirror's base theme
  // («.ͼ2 .cm-gutters», #f5f5f5) has two classes and wins over the page's one-class rule, so the palette
  // never reached the gutter. The page's rules for what the base theme paints carry the editor's id.
  const page = fs.readFileSync('packaging/code-editor/editor.html', 'utf8');
  for (const name of ['cm-gutters', 'cm-activeLineGutter', 'cm-panels']) {
    assert.match(source, new RegExp(`"&light \\.${name}":\\{backgroundColor`), name);
    assert.match(page, new RegExp(`^\\s*#editor \\.${name} \\{ background: var\\(--`, 'm'), name);
  }
});
