// Clicking a data file in the WORKSPACE explorer opens a tab beside the code.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const root = new URL("../lse_terminal/ui/static/", import.meta.url);
const read = (name) => readFileSync(new URL(name, root), "utf8");
const shell = read("app.js");
const markup = read("index.html");
const css = read("style.css");

const between = (from, to) => {
  const start = shell.indexOf(from);
  assert.ok(start >= 0, from);
  return shell.slice(start, shell.indexOf(to, start));
};

test("in WORKSPACE a data row's click opens its tab, for every kind of dataset", () => {
  const click = between("row.onclick = async (e) => {", "row.oncontextmenu");
  assert.match(click, /^row\.onclick = async \(e\) => \{\s*if \(e\.target\.closest\("button"\)\) return;\s*if \(ctx === "wsx"\) \{[\s\S]*?wsxOpenData\(d\);\s*\} else if \(archive\)/);
  assert.doesNotMatch(click, /snippet copied/);
});

test("right-click offers Copy code where Python is written", () => {
  const menu = between("row.oncontextmenu = (e) => treeMenu(e, [\n        // Where Python", "]);");
  assert.match(menu, /ctx === "wsx" \|\| ctx === "py"/);
  assert.match(menu, /label: "Copy code", fn: \(\) => copyDatasetCode\(d\)/);
});

test("every element the data tab drives is in the page, and hides", () => {
  const used = new Set([...shell.matchAll(/\$\("(wsx-preview[\w-]*)"\)/g)].map((m) => m[1]));
  for (const suffix of ["table", "title", "back", "more", "pages"]) used.add("wsx-preview-" + suffix); // via pyRenderPreview(ids)
  assert.ok(used.size >= 9, [...used].join(","));
  for (const id of used) assert.ok(markup.includes(`id="${id}"`), id);
  assert.match(markup, /<div id="wsx-preview" class="hidden">/);
  assert.match(css, /#wsx-preview\.hidden \{ display: none; \}/);
  assert.match(css, /#wsx-preview \{ display: flex;/);
});

test("Copy code gives a valid Python literal for any symbol", () => {
  const datasetCode = new Function(between("function datasetCode(d)", "function copyDatasetCode") + "; return datasetCode;")();
  assert.equal(datasetCode({ symbol: "AAPL_1M" }), 'import pandas as pd\ndf = pd.read_csv("AAPL_1M")\n');
  assert.equal(datasetCode({ symbol: 'A"B\\C' }), 'import pandas as pd\ndf = pd.read_csv("A\\"B\\\\C")\n');
});

test("a data tab never becomes the code file RUN and the autosave read", () => {
  const open = between("async function wsxOpen(path) {", "/* Same disk-wins reload");
  assert.match(open, /^async function wsxOpen\(path\) \{\s*if \(path\.startsWith\("data:"\)\) \{[\s\S]*?return;\s*\}/);
  assert.match(open, /wsxHideData\(\);\s*wsx\.open = path;/);
  assert.match(between("function wsxRun() {", "async function wsxRunFile"), /if \(wsx\.data\) return;/);
  assert.match(between("function wsxHideChatRevision() {", "function wsxShowChatRevision"), /\$\("wsx-run"\)\.disabled = !!wsx\.data;/);
  // a closed code tab is never left as the open file, also when a data tab ends up on screen
  assert.match(between("async function wsxCloseTab(path, deleted) {", "/* The newest tab left"),
    /if \(wsx\.open === path\) \{[^}]*?wsx\.open = \[\.\.\.wsx\.tabs\]\.reverse\(\)\.find\(\(t\) => !t\.startsWith\("data:"\)\) \|\| null;\s*if \(!wsx\.data\) \{ wsxShowLastTab\(\); return; \}/);
});

test("the file watcher leaves the first tool edit alone and loads a real external edit", async () => {
  const path = "tools/change.py";
  const buf = {disk: "template", content: "first edit", dirty: true};
  const state = {bufs: {[path]: buf}};
  let text = "template";
  const fetch = async () => ({ok: true, json: async () => ({content: text})});
  const reload = new Function("wsx", "fetch", "wsxRenderTabs",
    between("async function wsxReloadFromDisk(path)", "async function wsxSave(path)") +
    "; return wsxReloadFromDisk;")(state, fetch, () => {});
  await reload(path);
  assert.equal(buf.content, "first edit");
  assert.equal(buf.dirty, true);
  text = "external edit";
  await reload(path);
  assert.equal(buf.content, text);
  assert.equal(buf.disk, text);
  assert.equal(buf.dirty, false);
});
