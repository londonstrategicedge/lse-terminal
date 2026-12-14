// The Toolbox's Tools tab and saved tools in the chat (toolbox-tools.js): rows with Run, Edit and
// Delete; a run's form made from the parameters and its answer as a table with Copy and Ask; Delete asked once with
// Undo; New tool's two ways in; the empty tab; the "/" menu's rows, typed values and a card put in the chat without a
// model; a model's card of a saved tool drawn as a table. toolbox.js and toolbox-tools.js run in a small fake page;
// app.js's hunks are read from the source, as the other chat tests do.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";
import test from "node:test";

const read = (file) => readFileSync(new URL("../lse_terminal/ui/static/" + file, import.meta.url), "utf8");
const toolbox = read("toolbox.js"), tools = read("toolbox-tools.js"), app = read("app.js"), css = read("toolbox.css");
const guide = read("guide.md");

const PROPS = new Set(["id", "type", "title", "value", "placeholder", "required", "disabled", "name", "rows", "spellcheck", "autocomplete", "hidden", "tabIndex"]);
const TOOLS = [
  { name: "movers", line: "The week's movers, biggest first.", path: "tools/movers.py", problem: "",
    params: [{ name: "symbols", kind: "str", default: "AAPL,MSFT", about: "the tickers" }, { name: "days", kind: "int", default: 5, about: "" },
      { name: "up", kind: "bool", default: false, about: "" }] },
  { name: "now", line: "The time.", path: "tools/now.py", problem: "", params: [] },
  { name: "by_hand", line: "", path: "tools/by_hand.py", problem: "The parameter symbol needs a default.", params: [] },
];
const RAN = { ok: true, name: "movers", kind: "table", columns: ["symbol", "close", "move_pct"],
  rows: [["TSLA", "351.46", "-16.91"], ["AAPL", "349.12", "-0.56"]], total: 2, seconds: 1.234, args: { symbols: "TSLA,AAPL", days: 5, up: false } };

function page({ list = TOOLS } = {}) {
  const listeners = new Map();
  const on = (map, type, fn) => { if (!map.has(type)) map.set(type, []); map.get(type).push(fn); };
  const fire = (map, ev, self) => { for (const fn of map.get(ev.type) || []) fn.call(self, ev); };
  class El {
    constructor(tag) {
      this.tagName = tag.toUpperCase(); this.childNodes = []; this.parentNode = null; this.attrs = {}; this.events = new Map();
      this.className = ""; this.hidden = false; this.disabled = false; this.value = ""; this.id = "";
      const el = this;
      this.classList = {
        add: (...c) => { el.className = [...new Set(el.className.split(" ").filter(Boolean).concat(c))].join(" "); },
        remove: (...c) => { el.className = el.className.split(" ").filter((x) => x && !c.includes(x)).join(" "); },
        toggle: (c, on) => { (on ?? !el.classList.contains(c)) ? el.classList.add(c) : el.classList.remove(c); },
        contains: (c) => el.className.split(" ").includes(c),
      };
    }
    get children() { return this.childNodes.filter((n) => n instanceof El); }
    get firstChild() { return this.childNodes[0] || null; }
    get lastChild() { return this.childNodes.at(-1) || null; }
    get isConnected() { let n = this; while (n.parentNode) n = n.parentNode; return n === doc.body; }
    get textContent() { return this.childNodes.map((n) => typeof n === "string" ? n : n.textContent).join(""); }
    set textContent(v) { this.childNodes = [String(v ?? "")]; }
    append(...kids) { for (const k of kids) { if (k instanceof El) { k.parentNode?.removeChild(k); k.parentNode = this; } this.childNodes.push(k); } }
    removeChild(k) { this.childNodes = this.childNodes.filter((n) => n !== k); k.parentNode = null; }
    remove() { this.parentNode?.removeChild(this); }
    replaceChildren(...kids) { for (const n of this.childNodes) if (n instanceof El) n.parentNode = null; this.childNodes = []; this.append(...kids); }
    insertBefore(k, ref) { k.parentNode?.removeChild(k); k.parentNode = this; const at = ref ? this.childNodes.indexOf(ref) : -1; at < 0 ? this.childNodes.push(k) : this.childNodes.splice(at, 0, k); }
    after(k) { const p = this.parentNode; k.parentNode?.removeChild(k); k.parentNode = p; p.childNodes.splice(p.childNodes.indexOf(this) + 1, 0, k); }
    contains(n) { while (n) { if (n === this) return true; n = n.parentNode; } return false; }
    setAttribute(k, v) { this.attrs[k] = String(v); if (k === "id") this.id = String(v); }
    getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
    addEventListener(t, fn) { on(this.events, t, fn); }
    dispatchEvent(ev) { ev.target ??= this; fire(this.events, ev, this); if (ev.bubbles && this.parentNode && !ev.stopped) this.parentNode.dispatchEvent(ev); return true; }
    click() { if (!this.disabled) this.dispatchEvent({ type: "click", bubbles: true, stopPropagation() { this.stopped = true; }, preventDefault() {} }); }
    focus() { doc.activeElement = this; }
    find(test) { for (const n of this.children) { if (test(n)) return n; const deep = n.find(test); if (deep) return deep; } return null; }
    all(test) { return this.children.flatMap((n) => (test(n) ? [n] : []).concat(n.all(test))); }
    querySelector() { return null; }
  }
  for (const p of PROPS) if (!(p in El.prototype)) Object.defineProperty(El.prototype, p, { get() { return this["_" + p]; }, set(v) { this["_" + p] = v; }, configurable: true });
  const doc = { readyState: "complete", activeElement: null, body: new El("body"), events: new Map(),
    createElement: (t) => new El(t), createElementNS: (ns, t) => new El(t),
    getElementById: (id) => doc.body.find((n) => n.id === id), addEventListener: (t, fn) => on(doc.events, t, fn) };
  const win = { addEventListener: (t, fn) => on(listeners, t, fn), dispatchEvent: (ev) => fire(listeners, ev) };
  const make = (tag, id, parent) => { const n = new El(tag); n.id = id; parent.append(n); return n; };
  const rail = make("aside", "ai-rail", doc.body), head = make("div", "air-head", rail);
  make("button", "air-new", head);
  const chat = make("div", "air-chat", rail); const input = make("textarea", "air-input", chat);
  input.setSelectionRange = () => {};
  const fetched = [], copied = [], state = { list, ran: RAN, refuse: null };
  const reply = (status, body) => ({ ok: status < 400, status, json: async () => body });
  const ctx = { document: doc, window: win, console, setTimeout, clearTimeout, setInterval, clearInterval, Promise, JSON, Math, Map, Set, Object, Number, String, Error,
    navigator: { clipboard: { writeText: async (t) => { copied.push(t); } } },
    Event: class { constructor(type, o = {}) { this.type = type; this.bubbles = !!o.bubbles; } },
    CustomEvent: class { constructor(type, o = {}) { this.type = type; this.detail = o.detail; } },
    fetch: async (path, opts = {}) => {
      const body = opts.body ? JSON.parse(opts.body) : undefined;
      fetched.push([path, opts.method || "GET", body]);
      if (path === "/api/pins") return reply(200, { pins: state.pins || [] });
      if (path === "/api/tools") return reply(200, { tools: state.list });
      if (path === "/api/tools/run") return state.refuse ? reply(400, { detail: state.refuse }) : reply(200, { ...state.ran, args: body.args });
      if (path === "/api/tools/new") return reply(200, { ok: true, name: body.name, path: `tools/${body.name}.py` });
      if (path.startsWith("/api/tools/") && opts.method === "DELETE") return reply(200, { ok: true, name: "movers", path: "tools/movers.py", content: "CODE" });
      return reply(200, { ok: true, skills: [] });
    } };
  ctx.globalThis = ctx;
  runInNewContext(toolbox, ctx);
  runInNewContext(tools, ctx);
  return { ctx, doc, win, input, fetched, copied, state, El };
}
const flush = async () => { for (let i = 0; i < 8; i++) await new Promise((r) => setTimeout(r, 0)); };
const panelOf = (doc) => doc.getElementById("toolbox");
const byClass = (root, c) => root.all((n) => n.classList.contains(c));
const button = (root, label) => root.find((n) => n.tagName === "BUTTON" && n.textContent === label);
async function toolsTab(p) {
  p.ctx.Toolbox.bindSkills({ load: async () => [], run: () => true });
  p.ctx.Toolbox.open("tools"); await flush();
  return panelOf(p.doc);
}

test("the desktop loads only Skills, Tools and pack controls and has no background runner", async () => {
  const scripts = Array.from(read("index.html").matchAll(/<script src="\.\/(toolbox[^"]*\.js)"/g), (m) => m[1]);
  assert.deepEqual(scripts, ["toolbox.js", "toolbox-tools.js", "toolbox-packs.js"]);
  assert.doesNotMatch(app, /ToolboxApps|globalThis\.Schedules|scheduledInBackground|terminal action schedule|app\.tool/);
  const p = page();
  const panel = await toolsTab(p);
  const tabs = byClass(panel, "tb-tabs")[0].children;
  assert.deepEqual(tabs.map((t) => t.id), ["tb-tab-skills", "tb-tab-tools"]);
  assert.equal(p.doc.getElementById("air-toolbox").title, "Toolbox: your skills and tools");
});

test("the Tools tab lists each tool with Run, Edit, Export and Delete, and says what is wrong with one that does not load", async () => {
  const p = page();
  const panel = await toolsTab(p);
  assert.equal(p.doc.getElementById("tb-tab-tools").textContent, "Tools3");
  assert.equal(byClass(panel, "tb-about")[0].textContent, "Saved tools");
  const rows = byClass(panel, "tb-row");
  assert.deepEqual(rows.map((r) => [byClass(r, "tb-name")[0].textContent, byClass(r, "tb-line")[0].textContent]), [
    ["movers", "The week's movers, biggest first."], ["now", "The time."],
    ["by_hand", "Does not load: The parameter symbol needs a default."]]);
  assert.deepEqual(byClass(rows[0], "tb-acts")[0].children.map((b) => b.textContent), ["Run", "Edit", "Export", "Delete", "⋯"]);
  assert.ok(rows[2].classList.contains("broken"));
  // F: New tool is the tab's one strong action, beside its line at the top, as every tab has it
  assert.ok(button(byClass(panel, "tb-bar")[0], "Create a tool").classList.contains("primary"));
});

test("Run opens a form of the tool's parameters and draws its answer under the row, a table with Copy and Ask", async () => {
  const p = page();
  const panel = await toolsTab(p);
  const row = byClass(panel, "tb-row")[0];
  button(row, "Run").click();
  const fields = byClass(row, "tb-field");
  // each box by the tool's own words for it (its docstring), the code's name small beside them, no "(text)"
  assert.deepEqual(fields.map((f) => [f.children[0].textContent, f.children[1].tagName, f.children[1].value, byClass(f, "tb-hint").length]), [
    ["The tickerssymbols", "INPUT", "AAPL,MSFT", 0], ["Days", "INPUT", "5", 0], ["Up", "SELECT", "false", 0]]);
  assert.equal(byClass(fields[0], "tb-code-name")[0].textContent, "symbols");
  assert.equal(byClass(fields[1], "tb-code-name").length, 0);            // a label made from the name says it once
  assert.equal(p.doc.activeElement, fields[0].children[1]);
  fields[0].children[1].value = "TSLA,AAPL";
  const form = row.find((n) => n.tagName === "FORM");
  form.dispatchEvent({ type: "submit", preventDefault() {} }); await flush();
  // the run carries its own id, so its Stop ends this run
  const [path, method, { run, ...sent }] = p.fetched.at(-1);
  assert.deepEqual([path, method, sent], ["/api/tools/run", "POST", { name: "movers", args: { symbols: "TSLA,AAPL", days: "5", up: "false" } }]);
  assert.match(run, /^[a-z0-9]{4,}$/);
  const answer = byClass(row, "tbt-answer")[0];
  assert.equal(byClass(answer, "tbt-meta")[0].textContent, "2 rows · 3 columns · 1.2 s");
  const table = answer.find((n) => n.tagName === "TABLE");
  assert.deepEqual(table.all((n) => n.tagName === "TH").map((t) => [t.textContent, t.className]), [["Symbol", ""], ["Close", "n"], ["Move %", "n"]]);   // in words
  assert.deepEqual(table.all((n) => n.tagName === "TR").slice(1).map((r) => r.textContent), ["TSLA351.46-16.91", "AAPL349.12-0.56"]);
  assert.equal(byClass(panel, "tb-status")[0].textContent, "");     // its time is said once, over the table
  button(answer, "Copy").click(); await flush();
  assert.deepEqual(p.copied, ["symbol\tclose\tmove_pct\nTSLA\t351.46\t-16.91\nAAPL\t349.12\t-0.56"]);
  assert.equal(byClass(panel, "tb-status")[0].textContent, "Copied 2 rows, ready to paste into a spreadsheet.");
  button(answer, "Ask the assistant about this").click();
  assert.equal(p.input.value, "Run my tool movers with symbols TSLA,AAPL · days 5 · up false and tell me what stands out in its answer.");
  assert.ok(panel.hidden);
});

test("a run that fails says why in the status line; Run again folds the form away; a tool with no parameters runs at once", async () => {
  const p = page();
  const panel = await toolsTab(p);
  const rows = byClass(panel, "tb-row");
  p.state.refuse = "movers stopped with an error on line 6 of tools/movers.py: KeyError: 'close'. Mend the code, or ask the assistant to.";
  button(rows[0], "Run").click();
  rows[0].find((n) => n.tagName === "FORM").dispatchEvent({ type: "submit", preventDefault() {} }); await flush();
  // why it failed is said under the row, where its answer would have been
  assert.equal(byClass(rows[0], "tbt-failed")[0].textContent, p.state.refuse);
  assert.equal(byClass(panel, "tb-status")[0].textContent, "");
  button(rows[0], "Run").click();
  assert.equal(byClass(rows[0], "tbt-under").length, 0);
  p.state.refuse = null;
  p.state.ran = { ok: true, name: "now", kind: "value", value: { time: "12:00", up: true }, seconds: 0.4 };
  const before = p.fetched.length;
  button(rows[1], "Run").click(); await flush();
  assert.deepEqual(p.fetched.slice(before).map((f) => f[0]), ["/api/tools/run"]);
  const pairs = rows[1].find((n) => n.tagName === "TABLE");
  assert.ok(pairs.classList.contains("tbt-pairs"));
  assert.deepEqual(pairs.all((n) => n.tagName === "TR").map((r) => r.textContent), ["time12:00", "uptrue"]);
});

test("Delete checks only pins and names the boards that would stop refreshing", async () => {
  const p = page();
  const panel = await toolsTab(p);
  p.state.pins = ["Markets", "Markets", "Ideas"].map((board_name) =>
    ({ tool: "my_tools", args: { tool: "movers" }, board_name }));
  const row = byClass(panel, "tb-row")[0];
  const before = p.fetched.length;
  button(row, "Delete").click(); await flush();
  assert.deepEqual(p.fetched.slice(before).map(([path]) => path), ["/api/pins"]);
  assert.equal(byClass(row, "tb-ask")[0].textContent, "Delete the tool movers? It is pinned on Markets and Ideas. Those pins stop refreshing.");
});

test("Delete asks once in the row and Undo writes the file back", async () => {
  const p = page();
  const panel = await toolsTab(p);
  const row = byClass(panel, "tb-row")[0];
  button(row, "Delete").click(); await flush();
  assert.equal(byClass(row, "tb-ask")[0].textContent, "Delete the tool movers?");
  p.state.list = TOOLS.slice(1);
  button(row, "Delete").click(); await flush();
  assert.ok(p.fetched.some(([path, method]) => path === "/api/tools/movers" && method === "DELETE"));
  const status = byClass(panel, "tb-status")[0];
  assert.equal(status.textContent, "Deleted the tool movers. Undo");
  p.state.list = TOOLS;
  button(status, "Undo").click(); await flush();
  assert.deepEqual(p.fetched.find(([path]) => path === "/api/ws-files/write"), ["/api/ws-files/write", "POST", { path: "tools/movers.py", content: "CODE" }]);
  assert.equal(status.textContent, "The tool movers is back.");
});

test("Create a tool starts one unsent draft and only the optional template asks for a name", async () => {
  const p = page();
  let panel = await toolsTab(p);
  button(panel, "Create a tool").click();
  assert.equal(p.input.value, "Create a tool that ");
  assert.ok(panel.hidden);
  p.ctx.Toolbox.open("tools"); await flush();
  panel = panelOf(p.doc);
  button(panel, "Start from a template").click();
  const mine = byClass(panel, "tbt-code")[0].find((n) => n.tagName === "FORM");
  const name = mine.find((n) => n.tagName === "INPUT");
  name.value = "a_very_long_tool_name_that_keeps_going_for_the_row";
  mine.dispatchEvent({ type: "submit", preventDefault() {} }); await flush();
  assert.equal(byClass(mine, "tb-field-error")[0].textContent, "Tool name is 50 characters long; it may be 40 at most.");
  assert.ok(!p.fetched.some(([path]) => path === "/api/tools/new"));        // refused, never cut short in silence
  name.value = "week_move";
  mine.dispatchEvent({ type: "submit", preventDefault() {} }); await flush();
  assert.deepEqual(p.fetched.find(([path]) => path === "/api/tools/new"), ["/api/tools/new", "POST", { name: "week_move" }]);
  assert.ok(!panelOf(p.doc).hidden);                    // the Toolbox stays, with its line
  assert.equal(byClass(panel, "tb-status")[0].textContent, "The workspace is not open in this window.");      // no WORKSPACE in this page
  const empty = page({ list: [] });
  panel = await toolsTab(empty);
  assert.match(panel.textContent, /No saved tools/);
  assert.doesNotMatch(panel.textContent, /Python|week_move|API key/);
  assert.equal(panel.all(n => n.tagName === "INPUT").length, 0);
  button(panel, "Create a tool").click();
  assert.equal(empty.input.value, "Create a tool that ");
  assert.equal(empty.doc.activeElement, empty.input);
  assert.ok(panel.hidden);
});

test("in the chat: tools under their own heading in the / menu, typed values, and a card put in the chat without a model", async () => {
  const p = page();
  await flush();
  const T = p.ctx.ToolboxTools;
  assert.deepEqual(JSON.parse(JSON.stringify(T.slashRows())), [{ header: "Tools" },
    { id: "tool:movers", label: "/movers", desc: "The week's movers, biggest first." }, { id: "tool:now", label: "/now", desc: "The time." },
    { id: "tool:by_hand", label: "/by_hand", desc: "does not load: open it to mend it" }]);
  assert.ok(T.has("movers") && !T.has("market-brief"));
  const movers = TOOLS[0];
  assert.deepEqual({ ...T.parseTyped("days=10 TSLA up=yes", movers) }, { days: "10", symbols: "TSLA", up: "yes" });
  assert.deepEqual({ ...T.parseTyped('symbols="A, B"', movers) }, { symbols: "A, B" });
  assert.throws(() => T.parseTyped("a b c d", movers), /movers takes symbols, days, up and no more; "d" is one too many\./);
  const posted = [], notes = [];
  let busy = false, redrawn = 0;
  T.bindChat({ post: (row) => (busy ? false : (posted.push(row), "lse")), redraw: (agent) => { redrawn += agent === "lse"; },
    note: (text) => notes.push(text), menu: () => {} });
  await T.run("movers", "symbols=TSLA,AAPL");
  const card = posted[0];
  assert.equal(JSON.stringify([card.kind, card.name, card.args, card.detail, card.status, card.open, redrawn]),
    JSON.stringify(["toolcard", "my_tools", { tool: "movers", args: { symbols: "TSLA,AAPL" } }, "movers · TSLA,AAPL", "done", true, 1]));
  assert.equal(card.result.kind, "table");
  const body = new p.El("div");
  assert.equal(p.ctx.ToolCards.draw(body, card, "lse", () => {}), true);
  assert.equal(byClass(body, "tbt-values").length, 0);                  // its values are said once, in its head
  assert.equal(body.all((n) => n.tagName === "TR").length, 3);
  assert.deepEqual(byClass(body, "tc-action").map((b) => b.textContent), ["Copy", "Ask the assistant about this"]);
  p.state.refuse = "movers: days takes a whole number, such as days=5; it was given 'lots'.";
  await T.run("movers", "days=lots");
  assert.equal(JSON.stringify([posted[1].status, posted[1].result]), JSON.stringify(["error", { error: p.state.refuse }]));
  const refused = new p.El("div");
  assert.equal(p.ctx.ToolCards.draw(refused, posted[1], "lse", () => {}), true);       // the foundation's sentence
  assert.equal(refused.textContent, p.state.refuse);
  busy = true;
  await T.run("now", "");
  assert.deepEqual(notes, ["The assistant is still answering. Run /now when it has finished."]);
});

test("a model's card of a saved tool is drawn as a table; lists, help and saving are drawn as they come", async () => {
  const p = page();
  await flush();
  const { ToolCards } = p.ctx, { El } = p;
  const text = "movers gave a table of 3 rows and 2 columns:\nsymbol,note\nTSLA,\"down, a lot\"\nAAPL,flat\n[Cut here: 2 of 3 rows are shown. Call it again with into='a_name' ...]";
  const row = { kind: "toolcard", id: "c1", name: "my_tools", status: "done", args: { tool: "movers", args: { days: 5 } }, result: text };
  const body = new El("div");
  assert.equal(ToolCards.draw(body, row, "lse", () => {}), true);
  assert.equal(byClass(body, "tbt-meta")[0].textContent, "The first 2 of 3 rows · 2 columns");
  assert.deepEqual(body.all((n) => n.tagName === "TD").map((t) => t.textContent), ["TSLA", "down, a lot", "AAPL", "flat"]);
  // a model on LSE credits: the service hands the answer back wrapped as {"result": ...}
  const wrapped = new El("div");
  assert.equal(ToolCards.draw(wrapped, { ...row, id: "c4", result: JSON.stringify({ result: text }) }, "lse", () => {}), true);
  assert.equal(wrapped.all((n) => n.tagName === "TR").length, 3);
  const value = new El("div");
  ToolCards.draw(value, { ...row, id: "c5", result: JSON.stringify({ result: '{"close": 1.5}' }) }, "lse", () => {});
  assert.deepEqual(value.all((n) => n.tagName === "TR").map((r) => r.textContent), ["close1.5"]);
  const words = { ...row, id: "c2", result: "Saved the tool movers." , args: { tool: "save", args: { name: "movers" } } };
  const drawn = new El("div");
  ToolCards.draw(drawn, words, "lse", () => {});
  assert.equal(drawn.children[0].tagName, "PRE");                                     // the foundation's own card
  const plain = new El("div");
  ToolCards.draw(plain, { ...row, id: "c3", result: "movers ran and gave nothing back." }, "lse", () => {});
  assert.equal(plain.children[0].tagName, "PRE");
});

test("app.js lists the tools in its / menu, runs them by name and hands this file the chat", () => {
  assert.match(app, /const toolRows = \(\) => \(state\.hosted \? \[\] : globalThis\.ToolboxTools\?\.slashRows\(\) \|\| \[\]\);/);
  // the person's skills and tools first, the chat's own commands after
  assert.match(app, /return skillRows\(\)\.concat\(toolRows\(\), \[\n\s+\{ header: "Panel" \}/);
  assert.match(app, /const rows = \[\.\.\.skillRows\(\), \.\.\.toolRows\(\),\n\s+\{ header: "Context" \}/);
  assert.match(app, /\} else if \(id\.startsWith\("tool:"\)\) \{\n.*\n      menuInsertText\(""\);\n      void globalThis\.ToolboxTools\?\.run\(id\.slice\(5\), ""\);/);
  assert.match(app, /if \(!modeCmd && globalThis\.ToolboxTools\?\.has\(cmd\.slice\(1\)\)\) \{ void ToolboxTools\.run\(cmd\.slice\(1\), arg\); return; \}/);
  assert.match(app, /globalThis\.ToolboxTools\?\.bindChat\(\{\n    post: \(row\) => \{ const s = session\(ai\.agent\); if \(s\.busy\) return false;/);
});

test("the look is the rail's own and the guide says what a tool is", () => {
  const mine = css.slice(css.indexOf("/* ── The Tools tab"));
  assert.ok(mine.length > 500);
  const sizes = [...mine.matchAll(/(?:font-size:|font:[^;]*?)\s(\d+(?:\.\d+)?)px/g)].map((m) => Number(m[1]));
  assert.ok(sizes.length >= 4 && Math.min(...sizes) >= 12, String(sizes));
  assert.ok(!/#[0-9a-f]{3,6}\b|rgb\(|hsl\(|gradient/i.test(mine.replace(/\/\*[\s\S]*?\*\//g, "")));
  assert.match(guide, /### Tools\n\nA tool is a reusable calculation you or your agent can run by name/);
  assert.match(guide, /into/);
});

test("a tool an assistant saved is said in the chat with how to run it; one an outside program saved is not", async () => {
  const p = page();
  const notes = [];
  p.ctx.ToolboxTools.bindChat({ post: () => "lse", redraw: () => {}, note: (text) => notes.push(text), menu: () => {} });
  const tell = (detail) => p.win.dispatchEvent(new p.ctx.CustomEvent("lse-event", { detail }));
  tell({ type: "tools_changed", name: "movers", saved: true, door: "mcp" }); await flush();
  tell({ type: "tools_changed", name: "now", saved: true, made: true }); await flush();
  tell({ type: "tools_changed", name: "movers", saved: false, door: "hosted" }); await flush();
  assert.deepEqual(notes, []);
  tell({ type: "tools_changed", name: "movers", saved: true, replaced: true, door: "hosted" }); await flush();
  assert.deepEqual(notes, ["Tool movers updated. Type /movers to run it, or find it in the Toolbox's Tools tab."]);    // never a path
});

test("a parameter's own words label its box, and the values it lists in brackets are offered as it is typed", async () => {
  const listed = [{ name: "week_move", line: "A move.", path: "tools/week_move.py", problem: "",
    params: [{ name: "market", kind: "str", default: "us_stocks", about: "its market (us_stocks, forex, futures, crypto)" }] }];
  const p = page({ list: listed });
  const panel = await toolsTab(p);
  const row = byClass(panel, "tb-row")[0];
  button(row, "Run").click();
  const field = byClass(row, "tb-field")[0];
  assert.equal(field.children[0].textContent, "Its marketmarket");
  assert.equal(byClass(field, "tb-hint")[0].textContent, "For example us_stocks, forex, futures or crypto.");
  const list = field.find((n) => n.tagName === "DATALIST");
  assert.deepEqual(list.children.map((o) => o.attrs.value), ["us_stocks", "forex", "futures", "crypto"]);
  assert.equal(field.children[1].getAttribute("list"), list.id);
  assert.deepEqual(JSON.parse(JSON.stringify(p.ctx.ToolboxTools.params("week_move"))),
    [{ name: "market", label: "Its market", hint: "For example us_stocks, forex, futures or crypto.", value: "us_stocks", free: true }]);
});

test("a figure short of its column's usual places is filled to them, never cut", () => {
  const src = read("toolbox-tools.js");
  const pick = (name) => src.match(new RegExp("^  (?:const " + name + " = .*|function " + name + "\\(rows, i\\) \\{[\\s\\S]*?\\n  \\})$", "m"))[0];
  const ctx = {};
  runInNewContext([pick("said"), pick("placesOf"), pick("usualPlaces"), pick("filled"),
    "this.out = { usualPlaces, filled };"].join("\n"), ctx);
  const rows = [["MSFT", "457.91", "-1.64"], ["TSLA", "349.0", "-2.84"], ["NVDA", "132.92", "2.28"], ["AAPL", "352.49", "-0.3"]];
  assert.equal(ctx.out.usualPlaces(rows, 1), 2);
  assert.equal(ctx.out.filled("349.0", 2), "349.00");
  assert.equal(ctx.out.filled("-0.3", 2), "-0.30");
  assert.equal(ctx.out.filled("1.08712", 2), "1.08712");          // more places than the column's: as it came
  assert.equal(ctx.out.filled("12", 2), "12.00");
  assert.equal(ctx.out.filled("n/a", 2), "n/a");
  assert.equal(ctx.out.usualPlaces([["a", "3"], ["b", "4"]], 1), 0);  // whole numbers: left as they came
  assert.match(src, /: numeric\[i\] && usual\[i\] \? filled\(r\[i\], usual\[i\]\) : said\(r\[i\]\)/);
});

test("Create a tool leaves unsent messages and attachments alone", async () => {
  const p = page({list: []});
  const panel = await toolsTab(p);
  p.input.value = "My unsent message";
  button(panel, "Create a tool").click();
  assert.equal(p.input.value, "My unsent message");
  assert.match(panel.textContent, /draft/);
  assert.ok(!panel.hidden);
  p.input.value = "";
  p.ctx.ToolboxTools.bindChat({prepareTool: () => "Remove your attachment first."});
  button(panel, "Create a tool").click();
  assert.equal(p.input.value, "");
  assert.match(panel.textContent, /attachment/);
  assert.ok(p.ctx.ToolboxTools.isRequest("Create a tool that charts returns"));
  assert.ok(p.ctx.ToolboxTools.isRequest("Make me a tool that charts returns"));
  assert.ok(!p.ctx.ToolboxTools.isRequest("Create a chart"));
  assert.ok(!p.fetched.some(([,method]) => method === "POST"));
});

test("Run waits for a pending tool save and a refresh keeps Stop and the answer attached", async () => {
  const p = page();
  const panel = await toolsTab(p);
  const row = byClass(panel, "tb-row")[0];
  let save, finish;
  const pending = new Promise((resolve) => { save = resolve; });
  p.ctx.ToolboxTools.bindChat({ saveTool: () => pending });
  button(row, "Run").click();
  assert.equal(byClass(row, "tb-field").length, 0);
  p.state.list = [{...TOOLS[0], params: [{name: "number", default: 27, kind: "int"}]}];
  save();
  await flush();
  const form = row.find((n) => n.tagName === "FORM");
  assert.deepEqual(Object.keys(form.tbInputs), ["number"]);
  const previous = p.ctx.fetch;
  p.ctx.ToolboxTools.bindChat({});
  p.ctx.fetch = (path, opts) => path === "/api/tools/run"
    ? new Promise((resolve) => { finish = () => resolve(previous(path, opts)); }) : previous(path, opts);
  form.dispatchEvent({type: "submit", preventDefault() {}});
  await flush();
  p.ctx.Toolbox.refresh("tools");
  await flush();
  assert.ok(button(panel, "Stop"));
  finish();
  await flush();
  assert.ok(byClass(panel, "tbt-answer").length);
});

test("a slash run reads the saved parameters and a failed save never runs the previous file", async () => {
  const p = page();
  await flush();
  const T = p.ctx.ToolboxTools;
  const notes = [];
  const chat = {post: () => "lse", redraw() {}, note: text => notes.push(text)};
  T.bindChat({...chat, saveTool: async () => { throw new Error("Could not save"); }});
  await T.run("movers", "4");
  assert.deepEqual(notes, ["Could not save"]);
  assert.ok(!p.fetched.some(([path]) => path === "/api/tools/run"));
  T.bindChat({...chat, saveTool: async () => {
    p.state.list = [{...TOOLS[0], params: [{name: "quantity", default: 8, kind: "int"}]}];
  }});
  await T.run("movers", "4");
  assert.deepEqual(p.fetched.at(-1)[2].args, {quantity: "4"});
});
