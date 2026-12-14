// Packs and the shelf at the Toolbox's foot (toolbox-packs.js), and the shared controls in
// toolbox.js: a page over the tabs with Back, one switch, "What can I add?", and the chat card's head in the
// person's words. toolbox.js and toolbox-packs.js run in a small fake page against a fake engine.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";
import test from "node:test";

const toolbox = readFileSync(new URL("../lse_terminal/ui/static/toolbox.js", import.meta.url), "utf8");
const source = readFileSync(new URL("../lse_terminal/ui/static/toolbox-packs.js", import.meta.url), "utf8");
const css = readFileSync(new URL("../lse_terminal/ui/static/toolbox.css", import.meta.url), "utf8");
const app = readFileSync(new URL("../lse_terminal/ui/static/app.js", import.meta.url), "utf8");
const guide = readFileSync(new URL("../lse_terminal/ui/static/guide.md", import.meta.url), "utf8");

function page(engine) {
  const listeners = new Map();
  const on = (map, type, fn) => { if (!map.has(type)) map.set(type, []); map.get(type).push(fn); };
  const fire = (map, ev, self) => { for (const fn of map.get(ev.type) || []) fn.call(self, ev); };
  class El {
    constructor(tag) {
      this.tagName = tag.toUpperCase(); this.childNodes = []; this.parentNode = null; this.attrs = {}; this.events = new Map();
      this.className = ""; this.hidden = false; this.disabled = false; this.value = ""; this.id = ""; this.dataset = {};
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
    insertBefore(k, ref) { if (k instanceof El) { k.parentNode?.removeChild(k); k.parentNode = this; } const at = ref ? this.childNodes.indexOf(ref) : -1; at < 0 ? this.childNodes.push(k) : this.childNodes.splice(at, 0, k); }
    after(k) { const p = this.parentNode; k.parentNode?.removeChild(k); k.parentNode = p; p.childNodes.splice(p.childNodes.indexOf(this) + 1, 0, k); }
    contains(n) { while (n) { if (n === this) return true; n = n.parentNode; } return false; }
    setAttribute(k, v) { this.attrs[k] = String(v); if (k === "id") this.id = String(v); if (k.startsWith("data-")) this.dataset[k.slice(5).replace(/-(\w)/g, (_, c) => c.toUpperCase())] = String(v); }
    getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
    removeAttribute(k) { delete this.attrs[k]; }
    addEventListener(t, fn) { on(this.events, t, fn); }
    dispatchEvent(ev) { ev.target ??= this; fire(this.events, ev, this); if (ev.bubbles && this.parentNode && !ev.stopped) this.parentNode.dispatchEvent(ev); return true; }
    click() { if (!this.disabled) this.dispatchEvent({ type: "click", bubbles: true, stopPropagation() { this.stopped = true; }, preventDefault() {} }); }
    focus() { doc.activeElement = this; }
    find(test) { for (const n of this.children) { if (test(n)) return n; const deep = n.find(test); if (deep) return deep; } return null; }
    all(test) { return this.children.flatMap((n) => (test(n) ? [n] : []).concat(n.all(test))); }
  }
  for (const p of ["type", "title", "placeholder", "required", "name", "rows", "spellcheck", "autocomplete", "tabIndex", "novalidate", "href", "download", "accept", "files"])
    Object.defineProperty(El.prototype, p, { get() { return this["_" + p]; }, set(v) { this["_" + p] = v; }, configurable: true });
  const doc = { readyState: "complete", activeElement: null, body: new El("body"), events: new Map(),
    createElement: (t) => new El(t), createElementNS: (ns, t) => new El(t), createTextNode: (t) => String(t),
    getElementById: (id) => doc.body.find((n) => n.id === id), addEventListener: (t, fn) => on(doc.events, t, fn) };
  const win = { addEventListener: (t, fn) => on(listeners, t, fn), dispatchEvent: (ev) => fire(listeners, ev) };
  const make = (tag, id, parent) => { const n = new El(tag); n.id = id; parent.append(n); return n; };
  const rail = make("aside", "ai-rail", doc.body), head = make("div", "air-head", rail);
  make("button", "air-new", head);
  const chat = make("div", "air-chat", rail); const input = make("textarea", "air-input", chat);
  input.setSelectionRange = () => {};
  const sent = [], saved = [];
  const ctx = { document: doc, window: win, console, setTimeout, clearTimeout, Promise, JSON, Math, Map, Set, Object, Number, String, Error,
    Event: class { constructor(type, o = {}) { this.type = type; this.bubbles = !!o.bubbles; } },
    CustomEvent: class { constructor(type, o = {}) { this.type = type; this.detail = o.detail; } },
    Blob: class { constructor(parts, o) { this.text = parts.join(""); this.type = o?.type; } },
    URL: { createObjectURL: (b) => { saved.push(b.text); return "blob:x"; }, revokeObjectURL: () => {} },
    fetch: async (path, opts = {}) => {
      const body = opts.body ? JSON.parse(opts.body) : undefined;
      sent.push([opts.method || "GET", path, body]);
      const [status, answer] = await engine(opts.method || "GET", path, body);
      return { ok: status < 400, status, json: async () => answer };
    } };
  ctx.globalThis = ctx;
  runInNewContext(toolbox, ctx);
  runInNewContext(source, ctx);
  ctx.Toolbox.bindSkills({ load: async () => [{ name: "week-check", description: "The week." }], run: () => true });
  const panel = () => doc.getElementById("toolbox");
  const status = () => panel().find((n) => n.classList.contains("tb-status")).textContent;
  return { ctx, doc, win, sent, saved, panel, status };
}
const flush = async () => { for (let i = 0; i < 12; i++) await new Promise((r) => setTimeout(r, 0)); };
const byText = (root, words) => root.find((n) => n.tagName === "BUTTON" && n.textContent === words);
const texts = (root, cls) => root.all((n) => n.classList.contains(cls)).map((n) => n.textContent);

const THINGS = { skills: [{ kind: "skill", name: "week-check", line: "The week." }], tools: [{ kind: "tool", name: "gap_scan", line: "Gaps." }],
  boards: [{ kind: "board", name: "Markets", id: "b1", line: "1 widget", pins: [{ kind: "pin", name: "US 10-year", id: "w1", line: "LSE Data get_bond_yields" }] }] };
const PREVIEW = { title: "Morning kit", line: "My mornings", made: "2026-12-10", holds: "Holds 1 tool, 1 app and 1 schedule.", items: [
  { index: 0, kind: "tool", name: "gap_scan", line: "Gaps.", code: "def run():\n    return 1\n", exists: true,
    warning: "This is a program. It runs on your computer, on LSE data and your workspace's files only: it cannot use the internet or read your keys. Read it, or only add packs from people you trust.",
    choices: ["replace", "both", "skip"], choice: "both" },
  { index: 1, kind: "app", name: "notes", problem: "This Terminal no longer supports apps. This item will be skipped.",
    exists: false, choices: ["skip"], choice: "skip" },
  { index: 2, kind: "schedule", name: "Morning", problem: "This Terminal no longer supports schedules. This item will be skipped.",
    exists: false, choices: ["skip"], choice: "skip" }] };

test("the foot offers Import a file, Export… and the shelf, and Export… saves a file of the things ticked", async () => {
  const p = page(async (method, path, body) => {
    if (path === "/api/packs/things") return [200, THINGS];
    if (path === "/api/packs/export") return [200, { name: "morning-kit.lsepack", text: '{"lsepack": 1}', holds: "Holds 1 tool and 1 board.", title: body.title }];
    return [200, { skills: [] }];
  });
  p.ctx.Toolbox.open("skills"); await flush();
  const foot = p.panel().find((n) => n.classList.contains("tb-foot"));
  assert.deepEqual(foot.children.filter((n) => n.tagName === "BUTTON").map((b) => b.textContent), ["Import a file", "Export…", "Ready-made from LSE"]);
  byText(foot, "Export…").click(); await flush();
  const body = p.panel().find((n) => n.classList.contains("tb-body"));
  assert.equal(body.find((n) => n.classList.contains("tb-view-title")).textContent, "Export a pack");
  // no tab is chosen while a page stands over them
  assert.ok(p.panel().all((n) => n.classList.contains("tb-tab")).every((t) => t.getAttribute("aria-selected") === "false"));
  // a tick for each kind ticks all of it; the count stands beside Export, in the page's bar
  const ticks = body.all((n) => n.getAttribute("role") === "checkbox" && !n.classList.contains("pk-all"));
  assert.deepEqual(ticks.map((t) => t.getAttribute("aria-label")), ["Put skill week-check in the pack", "Put tool gap_scan in the pack",
    "Put board Markets in the pack", "Put pinned answer US 10-year in the pack"]);
  const bar = body.find((n) => n.classList.contains("tb-view-head")), count = bar.find((n) => n.classList.contains("pk-count"));
  assert.ok(byText(bar, "Export").classList.contains("primary"));
  assert.equal(count.textContent, "Nothing ticked");
  const kinds = body.all((n) => n.classList.contains("pk-all"));
  assert.deepEqual(kinds.map((t) => t.getAttribute("aria-label")), ["Tick every one of skills", "Tick every one of tools",
    "Tick every one of boards and pinned answers"]);
  kinds[2].click();
  assert.deepEqual([ticks[2].getAttribute("aria-checked"), ticks[3].getAttribute("aria-checked"), count.textContent], ["true", "true", "2 ticked"]);
  ticks[3].click();
  assert.deepEqual([kinds[2].getAttribute("aria-checked"), count.textContent], ["mixed", "1 ticked"]);
  ticks[1].click();
  body.find((n) => n.name === "title").value = "Morning kit";
  body.find((n) => n.tagName === "FORM").dispatchEvent({ type: "submit", preventDefault() {} }); await flush();
  assert.deepEqual(p.sent.find((s) => s[1] === "/api/packs/export")[2], { items: [{ kind: "tool", name: "gap_scan" }, { kind: "board", name: "b1" }],
    title: "Morning kit", line: "" });
  assert.deepEqual(p.saved, ['{"lsepack": 1}']);
  assert.match(p.status(), /^Saved morning-kit\.lsepack\. Holds 1 tool and 1 board\. Send it to anyone with an LSE Terminal/);
  // Back returns to the tab it came from
  byText(body, "‹ Back").click(); await flush();
  assert.equal(p.doc.getElementById("tb-tab-skills").getAttribute("aria-selected"), "true");
});

test("an old pack previews tool code, preserves the user's choice and skips apps and schedules", async () => {
  let added = null;
  const p = page(async (method, path, body) => {
    if (path === "/api/packs/read") return [200, PREVIEW];
    if (path === "/api/packs/add") { added = body; return [200, { added: [{ kind: "tool", name: "gap_scan_2", said: "the tool gap_scan_2" }], not: [],
      boards: [], said: "Added the tool gap_scan_2." }]; }
    return [200, { skills: [] }];
  });
  p.ctx.Toolbox.open("skills"); await flush();
  await p.ctx.ToolboxPacks.openPack('{"lsepack": 1}', "morning-kit.lsepack"); await flush();
  const body = p.panel().find((n) => n.classList.contains("tb-body"));
  assert.equal(body.find((n) => n.classList.contains("tb-view-title")).textContent, "Morning kit");
  assert.deepEqual(texts(body, "pk-meta"), ["From morning-kit.lsepack · made 2026-12-10 · Holds 1 tool, 1 app and 1 schedule."]);
  // every character on screen, each line numbered as WORKSPACE numbers it
  const code = body.find((n) => n.classList.contains("tb-code"));
  assert.deepEqual(code.children.map((l) => l.textContent), ["def run():", "    return 1"]);
  assert.ok(code.children.every((l) => l.classList.contains("tb-code-line")));
  assert.deepEqual(texts(body, "pk-warn"), [PREVIEW.items[0].warning, PREVIEW.items[1].problem, PREVIEW.items[2].problem]);
  assert.deepEqual(texts(body, "pk-have"), ["You have a tool called gap_scan already."]);
  const choices = body.all((n) => n.classList.contains("pk-choice"));
  assert.deepEqual(choices[0].children.map((b) => [b.textContent, b.getAttribute("aria-checked")]), [["Replace", "false"], ["Keep both", "true"], ["Skip", "false"]]);
  for (const row of choices.slice(1)) assert.deepEqual(row.children.map((b) => b.textContent), ["Skip"]);
  byText(choices[0], "Replace").click();
  // Add stands in the page's bar, whatever the length of the pack
  byText(body.find((n) => n.classList.contains("tb-view-head")), "Add").click(); await flush();
  assert.deepEqual(added, { text: '{"lsepack": 1}', choices: { 0: "replace", 1: "skip", 2: "skip" } });
  // said once, on the page (role status), not again on the line at the foot
  assert.equal(body.find((n) => n.classList.contains("pk-done")).find((n) => n.classList.contains("tb-empty-what")).textContent,
    "Added the tool gap_scan_2.");
  assert.equal(p.status(), "");
  assert.doesNotMatch(body.textContent, /Add the app|Open Schedules/);
  assert.ok(byText(body, "Open Tools"));
});

test("a file that is not a pack, or a damaged one, is said plainly on the status line and nothing opens", async () => {
  const p = page(async (method, path) => (path === "/api/packs/read"
    ? [400, { detail: "This file is not a pack. A pack is a .lsepack file made with Export in an LSE Terminal's Toolbox." }] : [200, { skills: [] }]));
  p.ctx.Toolbox.open("skills"); await flush();
  await p.ctx.ToolboxPacks.openPack("date,close\n", "prices.csv"); await flush();
  assert.equal(p.status(), "prices.csv: This file is not a pack. A pack is a .lsepack file made with Export in an LSE Terminal's Toolbox.");
  assert.ok(p.panel().find((n) => n.classList.contains("tb-status")).classList.contains("error"));
  assert.equal(p.panel().find((n) => n.classList.contains("tb-view-title")), null);
});

test("the shelf: each pack with Add and See inside; Add is one press, and an added one offers Open", async () => {
  let shelf = [{ id: "gap_scan", title: "Gap scan", line: "Today's largest gaps.", holds: "Holds 1 tool.", main: { kind: "tool", name: "gap_scan" }, added: false },
    { id: "markets_board", title: "Markets at a glance", line: "A board of three pinned answers.", holds: "Holds 1 tool and 1 board.", main: { kind: "board", name: "Markets at a glance" }, added: true }];
  const p = page(async (method, path) => {
    if (path === "/api/packs/shelf" && method === "GET") return [200, { shelf }];
    if (path === "/api/packs/shelf/gap_scan" && method === "POST") { shelf = shelf.map((s) => ({ ...s, added: true })); return [200, { added: [{ kind: "tool", name: "gap_scan" }], not: [], boards: [], said: "Added the tool gap_scan." }]; }
    return [200, { skills: [] }];
  });
  p.ctx.Toolbox.open("skills"); await flush();
  byText(p.panel(), "Ready-made from LSE").click(); await flush();
  const rows = () => p.panel().all((n) => n.classList.contains("pk-shelf-row"));
  assert.deepEqual(rows().map((r) => r.find((n) => n.classList.contains("tb-acts")).children.map((b) => b.textContent)), [["Add", "See inside"], ["Open", "See inside"]]);
  byText(rows()[0], "Add").click(); await flush();
  assert.deepEqual(p.sent.find((s) => s[1] === "/api/packs/shelf/gap_scan"), ["POST", "/api/packs/shelf/gap_scan", {}]);
  assert.equal(p.status(), "Added the tool gap_scan.");
  assert.deepEqual(rows()[0].find((n) => n.classList.contains("tb-acts")).children.map((b) => b.textContent), ["Open", "See inside"]);
});

test("a row's own Export saves a pack of that one thing", async () => {
  const p = page(async (method, path, body) => (path === "/api/packs/export"
    ? [200, { name: "gap-scan.lsepack", text: "{}", holds: "Holds 1 tool.", title: "gap_scan" }] : [200, { skills: [] }]));
  p.ctx.Toolbox.open("skills"); await flush();
  await p.ctx.ToolboxPacks.exportOne("tool", "gap_scan"); await flush();
  assert.deepEqual(p.sent.find((s) => s[1] === "/api/packs/export")[2], { items: [{ kind: "tool", name: "gap_scan" }], title: "", line: "" });
  assert.match(p.status(), /^Saved gap-scan\.lsepack\. Holds 1 tool\./);
});

test("the Toolbox explains skills and tools and gives each chat card a readable heading", async () => {
  const p = page(async () => [200, { skills: [] }]);
  const { Toolbox: T, ToolCards: C } = p.ctx;
  const empty = T.ui.empty({ what: "A thing.", examples: ["One", "Two"], button: T.ui.button("New thing", () => {}, { primary: true }) });
  const q = empty.find((n) => n.classList.contains("tb-help-q"));
  const help = empty.find((n) => n.classList.contains("tb-help"));
  assert.equal(q.textContent, "What are skills and tools?");
  assert.equal(help.hidden, true);
  q.click();
  assert.equal(help.hidden, false);
  assert.deepEqual(help.children.map((li) => li.textContent.split(":")[0]), ["Skills", "Tools", "Ready-made"]);
  assert.ok(help.children[2].find((n) => n.tagName === "BUTTON" && n.textContent === "Show them"));
  // heads: a saved tool's own name and its values; the steps' own words for the Terminal's actions; help said as help
  const head = (name, args, more = {}) => JSON.parse(JSON.stringify(C.head({ kind: "toolcard", name, args, status: "done", detail: C.line(name, args), ...more })));
  // what the head says of how it went: nothing for done (never a bare "ok"), "Declined" in the ink
  const none = { word: "", tone: "" };
  assert.deepEqual(head("my_tools", { tool: "position_size", args: { entry: 1.09, stop: 1.085 } }), { title: "position_size", detail: "entry 1.09 · stop 1.085", state: none });
  assert.deepEqual(head("mcp__lse_terminal__my_tools", { tool: "list" }), { title: "Your tools", detail: "What there is", state: none });
  assert.deepEqual(head("terminal", { action: "help", args: { action: "export" } }), { title: "How to export", detail: "", state: none });
  C.title("terminal", "propose_order", "Order proposal");
  assert.deepEqual(head("terminal", { action: "propose_order", args: { symbol: "EUR/USD" } }, { detail: "Proposed: BUY 1 lot EUR/USD" }),
    { title: "Order proposal", detail: "Proposed: BUY 1 lot EUR/USD", state: none });
  assert.equal(head("terminal", { action: "export", args: { title: "Gap kit" } }).title, "Export a pack");
  const declined = head("my_tools", { tool: "delete", args: { name: "close_move" } }, { status: "error",
    result: { error: "The person declined this in the chat, so it was not done. Do not ask again unless they say so." } });
  assert.deepEqual([declined.title, declined.state], ["Delete a tool", { word: "Declined", tone: "" }]);
  assert.deepEqual(head("terminal", { action: "pin", args: {} }, { status: "error", result: { error: "No such board." } }).state, { word: "Not done", tone: "error" });
  assert.deepEqual(head("terminal", { action: "pin", args: {} }, { status: "running" }).state, { word: "⋯", tone: "running" });
  // a step may say the whole head itself, its state included (an order: "Placed: BUY 1 lot EUR/USD at 1.08808")
  C.title("terminal", "propose_order", () => ({ title: "Order proposal", detail: "Placed: BUY 1 lot EUR/USD at 1.08808", state: { word: "", tone: "" } }));
  assert.deepEqual(head("terminal", { action: "propose_order", args: {} }), { title: "Order proposal", detail: "Placed: BUY 1 lot EUR/USD at 1.08808", state: none });
  // LSE Data's cards say what was asked in words, and keep the chat's own state word
  assert.deepEqual(JSON.parse(JSON.stringify(C.head({ kind: "toolcard", name: "lse_data", args: { tool: "get_bond_yields", args: { symbol: "US10Y" } } }))),
    { title: "LSE Data", detail: "Bond yields · US10Y", state: null });
  assert.equal(C.head({ kind: "toolcard", name: "lse_data", args: { tool: "get_latest", args: { symbol: "EUR_USD" } } }).detail, "Latest available price (futures use the last completed day) · EUR/USD");
  assert.equal(C.head({ kind: "toolcard", name: "Bash", args: { command: "ls" } }), null);   // not ours: as it was
  // a model on LSE credits keeps lse_data's answer on the card: drawn, a table as a table
  const body = p.doc.createElement("div");
  const drawn = C.draw(body, { kind: "toolcard", name: "lse_data", args: { tool: "get_candles" }, status: "done", output: "",
    result: { result: "AAPL 1d candles: 2 rows.\ndate,close\n2026-12-08,347.1\n2026-12-09,345.7" } });
  assert.equal(drawn, true);
  assert.deepEqual(body.all((n) => n.tagName === "TH").map((n) => n.textContent), ["date", "close"]);
  assert.deepEqual(body.all((n) => n.tagName === "TD").map((n) => n.textContent), ["2026-12-08", "347.1", "2026-12-09", "345.7"]);
});

test("app.js: a shut card shows its quiet actions, a card's head is the step's words, a / run starts a kept chat", () => {
  assert.match(app, /if \(!m\.open\) globalThis\.ToolCards\?\.actions\(div, m, ai\.agent, chatRender\);/);
  assert.match(app, /const named = globalThis\.ToolCards\?\.head\(m\);/);
  assert.match(app, /msgs\.find\(\(m\) => m\.kind === "toolcard" && m\.chatTitle\)/);
  assert.match(app, /if \(path === "Kept answers" && typeof Toolbox !== "undefined"\)/);
  assert.match(app, /const given = ai\.personalTools \|\| \[/);
});

test("the look is the rail's own and the guide has one section for the Toolbox, packs and the shelf included", () => {
  const from = css.indexOf("/* ── One look for every tab");
  const mine = css.slice(from);
  assert.ok(from > 0 && mine.length > 500);
  assert.ok(!/#[0-9a-f]{3,6}\b|rgb\(|hsl\(|gradient/i.test(mine.replace(/\/\*[\s\S]*?\*\//g, "")));
  const sizes = [...mine.matchAll(/(?:font-size:|font:[^;]*?)\s(\d+(?:\.\d+)?)px/g)].map((m) => Number(m[1]));
  assert.ok(sizes.length && sizes.every((n) => n >= 12), String(sizes));
  assert.match(guide, /^## The Toolbox$/m);
  assert.match(guide, /### Packs and the shelf\n/);
  assert.match(guide, /This is a program\. It runs on your computer, on LSE data and your workspace's files only: it cannot use the internet or read your keys\. Read it, or only add packs from people you trust\./);
  assert.match(guide, /\*\*Replace\*\*, \*\*Keep both\*\*/);
  for (const name of ["gap_scan", "correlation", "position_size", "morning_brief", "Markets at a glance"]) assert.ok(guide.includes(name), name);
  assert.match(guide, /Kept answers\*\*\. To clear them/);
  const said = [...source.matchAll(/"([^"\n]*[A-Za-z][^"\n]*)"|`([^`\n]*)`/g)].map((m) => m[1] ?? m[2]);
  assert.ok(!said.some((s) => /\bMCP\b|JSON-RPC|\bhandle\b|artifact|pipeline/i.test(s)));
});

test("a pack in which nothing can be added offers Close, not an Add that adds nothing", () => {
  const draw = source.slice(source.indexOf("function drawPack("), source.indexOf("const go = ui.button(\"Add\""));
  assert.match(draw, /pack\.items\.every\(\(item\) => item\.problem\)/);
  assert.match(draw, /Nothing in this pack can be added\./);
  assert.match(draw, /ui\.button\("Close", \(\) => T\.back\(\)/);
});

test("a board takes its pins, what a pin needs is said with Tick it or Leave it out, nothing ticked has no Export, a broken tool cannot go in", async () => {
  const things = { skills: [],
    tools: [{ kind: "tool", name: "gap_scan", line: "Gaps." }, { kind: "tool", name: "by_hand", line: "", problem: "The parameter symbol needs a default." }],
    boards: [{ kind: "board", name: "Markets", id: "b1", line: "2 widgets", pins: [
      { kind: "pin", name: "Gaps today", id: "w1", line: "Gap scan, from your tool gap_scan", tool: "gap_scan" },
      { kind: "pin", name: "Old one", id: "w2", line: "Gone, from your tool gone", tool: "gone" }] }] };
  const p = page(async (method, path) => (path === "/api/packs/things" ? [200, things] : [200, { skills: [] }]));
  p.ctx.Toolbox.open("skills"); await flush();
  byText(p.panel().find((n) => n.classList.contains("tb-foot")), "Export…").click(); await flush();
  const body = p.panel().find((n) => n.classList.contains("tb-body"));
  const bar = body.find((n) => n.classList.contains("tb-view-head"));
  assert.equal(byText(bar, "Export").disabled, true);                         // nothing ticked, nothing to press
  const tickOf = (label) => body.find((n) => n.getAttribute("role") === "checkbox" && n.getAttribute("aria-label") === label);
  const broken = tickOf("Put tool by_hand in the pack");
  assert.ok(broken.disabled);
  assert.ok(body.find((n) => n.classList.contains("pk-tick") && n.classList.contains("broken")).textContent.includes("Does not load: The parameter symbol needs a default."));
  tickOf("Put board Markets in the pack").click();
  // the board's pins are ticked with it, and its kind's tick says all of it, not "−"
  assert.equal(tickOf("Put pinned answer Gaps today in the pack").getAttribute("aria-checked"), "true");
  assert.equal(tickOf("Put pinned answer Old one in the pack").getAttribute("aria-checked"), "true");
  assert.equal(body.all((n) => n.classList.contains("pk-all")).at(-1).getAttribute("aria-checked"), "true");
  assert.equal(byText(bar, "Export").disabled, false);
  // USE 4: what the pins need
  const needs = body.find((n) => n.classList.contains("pk-needs"));
  assert.deepEqual(needs.children.map((n) => n.textContent), [
    "“Gaps today” needs the tool gap_scan; it goes in the pack with it. Tick it",
    "“Old one” uses the tool gone, which is not here any more: it would not work where the pack is opened. Leave it out"]);
  byText(needs, "Tick it").click();
  assert.equal(tickOf("Put tool gap_scan in the pack").getAttribute("aria-checked"), "true");
  byText(needs, "Leave it out").click();
  assert.equal(tickOf("Put pinned answer Old one in the pack").getAttribute("aria-checked"), "false");
  assert.equal(needs.children.length, 0);
  // the pack's words say what it carries
  assert.match(body.find((n) => n.classList.contains("pk-never")).textContent, /^A pinned answer includes its tool\./);
});
