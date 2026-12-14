// Pins: the chat's Pin to dashboard (chat-pin.js, through toolbox.js's ToolCards joints), what a
// pin's frame draws on the board (dash-pins.js), and the small hunks that make a pin one of the dashboard's own
// widgets (dash/dash.js) and keep "pin ... to my dashboard" away from the chart's drawing path
// (chat-charts.js). The files run in a small fake page here; the hunks are read from the source.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { runInNewContext } from "node:vm";
import test from "node:test";

const read = (name) => readFileSync(new URL("../lse_terminal/ui/static/" + name, import.meta.url), "utf8");
const toolbox = read("toolbox.js"), chatPin = read("chat-pin.js"), dashPins = read("dash-pins.js");
const dashJs = read("dash/dash.js"), widgetJs = read("dash/widget.js"), guide = read("guide.md"), css = read("toolbox.css");

// ── a small page: enough of the DOM for toolbox.js and chat-pin.js to draw a card, its button and its box ──
function page(answers) {
  const on = (map, type, fn) => { if (!map.has(type)) map.set(type, []); map.get(type).push(fn); };
  const matches = (n, sel) => sel.startsWith("#") ? n.id === sel.slice(1)
    : sel.split(".").filter(Boolean).every((c) => n.className.split(" ").includes(c)) && sel.startsWith(".");
  class El {
    constructor(tag) {
      this.tagName = tag.toUpperCase(); this.childNodes = []; this.parentNode = null; this.attrs = {}; this.events = new Map();
      this.className = ""; this.id = ""; this.value = ""; this.disabled = false; this.style = {};
      const el = this;
      this.classList = {
        add: (...c) => { el.className = [...new Set(el.className.split(" ").filter(Boolean).concat(c))].join(" "); },
        remove: (...c) => { el.className = el.className.split(" ").filter((x) => x && !c.includes(x)).join(" "); },
        toggle: (c, v) => ((v ?? !el.classList.contains(c)) ? el.classList.add(c) : el.classList.remove(c)),
        contains: (c) => el.className.split(" ").includes(c),
      };
    }
    get children() { return this.childNodes.filter((n) => n instanceof El); }
    get isConnected() { let n = this; while (n.parentNode) n = n.parentNode; return n === doc.body; }
    get textContent() { return this.childNodes.map((n) => (typeof n === "string" ? n : n.textContent)).join(""); }
    set textContent(v) { this.childNodes = [String(v ?? "")]; }
    append(...kids) { for (const k of kids) { if (k instanceof El) { k.parentNode?.removeChild(k); k.parentNode = this; } this.childNodes.push(k); } }
    removeChild(k) { this.childNodes = this.childNodes.filter((n) => n !== k); k.parentNode = null; }
    remove() { this.parentNode?.removeChild(this); }
    replaceChildren(...kids) { this.childNodes = []; this.append(...kids); }
    after(k) { const p = this.parentNode; k.parentNode?.removeChild(k); k.parentNode = p; p.childNodes.splice(p.childNodes.indexOf(this) + 1, 0, k); }
    contains(n) { while (n) { if (n === this) return true; n = n.parentNode; } return false; }
    setAttribute(k, v) { this.attrs[k] = String(v); if (k === "id") this.id = String(v); }
    getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
    addEventListener(t, fn) { on(this.events, t, fn); }
    dispatchEvent(ev) { ev.target ??= this; for (const fn of this.events.get(ev.type) || []) fn.call(this, ev); if (ev.bubbles && this.parentNode && !ev.stopped) this.parentNode.dispatchEvent(ev); return true; }
    click() { if (!this.disabled) this.dispatchEvent({ type: "click", bubbles: true, stopPropagation() { this.stopped = true; }, preventDefault() {} }); }
    focus() { doc.activeElement = this; this.dispatchEvent({ type: "focusin", bubbles: true }); }
    setSelectionRange() {}
    all(test) { return this.children.flatMap((n) => (test(n) ? [n] : []).concat(n.all(test))); }
    querySelectorAll(sel) { return this.all((n) => matches(n, sel)); }
    querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
    get options() { return this.children.filter((n) => n.tagName === "OPTION"); }
  }
  for (const p of ["type", "name", "title", "maxLength", "selected", "novalidate"]) Object.defineProperty(El.prototype, p, { get() { return this["_" + p]; }, set(v) { this["_" + p] = v; }, configurable: true });
  const doc = { readyState: "complete", activeElement: null, body: new El("body"), createElement: (t) => new El(t),
    createElementNS: (ns, t) => new El(t), getElementById: (id) => doc.body.querySelector("#" + id), addEventListener() {},
    querySelectorAll: (s) => doc.body.querySelectorAll(s), querySelector: (s) => doc.body.querySelector(s) };
  const listeners = new Map(), fetched = [], opened = [];
  const ctx = { document: doc, console, setTimeout, clearTimeout, Promise, JSON, Math, Map, Set, WeakMap, Object, Number, String, Error, Date,
    window: { addEventListener: (t, fn) => on(listeners, t, fn), dispatchEvent: (ev) => { for (const fn of listeners.get(ev.type) || []) fn(ev); } },
    Event: class { constructor(type, o = {}) { this.type = type; this.bubbles = !!o.bubbles; } },
    CustomEvent: class { constructor(type, o = {}) { this.type = type; this.detail = o.detail; } },
    DashPins: { open: (board, id) => opened.push([board, id]) },
    fetch: async (path, opts = {}) => {
      const body = opts.body ? JSON.parse(opts.body) : undefined;
      fetched.push([path, opts.method || "GET", body]);
      const answer = answers(path, body);
      return { ok: !answer.refused, status: answer.refused ? 400 : 200, json: async () => answer.refused ? { detail: answer.refused } : answer };
    } };
  ctx.globalThis = ctx;
  runInNewContext(toolbox, ctx);
  runInNewContext(chatPin, ctx);
  return { ctx, doc, fetched, opened, El };
}
const flush = async () => { for (let i = 0; i < 8; i++) await new Promise((r) => setTimeout(r, 0)); };

const AAPL = { tool: "get_candles", args: { market: "us_stocks", symbol: "AAPL", start: "2026-11-25", end: "2026-12-10", timeframe: "1d" } };
const SHAPE = { columns: [{ key: "date", label: "Date", kind: "time" }, { key: "close", label: "Close", kind: "number", decimals: 2 }],
  rows: [{ date: "2026-12-09", close: 349.12 }, { date: "2026-12-08", close: 352.99 }], count: 2, chart: true, rolls: true,
  numbers: ["close"], line: "close", t: [1796774400, 1796688000], title: "AAPL daily candles", at: 1796860000 };

// A card of the chat, drawn as app.js draws an open one: its body, then the quiet buttons (ToolCards.actions).
function chat(p, row) {
  const host = p.doc.createElement("div");
  p.doc.body.append(host);
  row.el = host;
  const draw = () => {
    host.replaceChildren();
    const body = p.doc.createElement("div");
    host.append(body);
    p.ctx.ToolCards.actions(body, row, "deepseek", draw);
  };
  draw();
  return { host, draw, buttons: () => host.querySelectorAll(".tc-action").map((b) => b.textContent) };
}

test("a read tool's answer offers Pin to dashboard; help, a failure, a running card and other tools do not", async () => {
  const p = page((path) => (path === "/api/pins" ? { pins: [], boards: [] } : SHAPE));
  await flush();
  const offered = (row) => chat(p, row).buttons();
  assert.deepEqual(offered({ name: "lse_data", status: "ok", args: AAPL, result: "AAPL ... csv" }), ["Pin to dashboard"]);
  assert.deepEqual(offered({ name: "mcp__lse_terminal__lse_data", status: "ok", args: AAPL }), ["Pin to dashboard"]);   // a CLI's card
  assert.deepEqual(offered({ name: "get_positions", status: "ok", args: {} }), ["Pin to dashboard"]);
  assert.deepEqual(offered({ name: "lse_data", status: "ok", args: { tool: "help", args: { tool: "get_candles" } } }), []);
  assert.deepEqual(offered({ name: "lse_data", status: "error", args: AAPL }), []);
  assert.deepEqual(offered({ name: "lse_data", status: "ok", args: AAPL, result: { error: "The data server refused." } }), []);
  assert.deepEqual(offered({ name: "lse_data", status: "running", args: AAPL }), []);
  assert.deepEqual(offered({ name: "my_tools", status: "ok", args: { tool: "movers", args: {} } }), ["Pin to dashboard"]);
  assert.deepEqual(offered({ name: "my_tools", status: "ok", args: { tool: "old.lookup", args: {} } }), []);
  assert.deepEqual(offered({ name: "my_tools", status: "ok", args: { tool: "save", args: {} } }), []);
  assert.deepEqual(offered({ name: "run_python", status: "ok", args: { code: "1" } }), []);
  assert.deepEqual(offered({ name: "terminal", status: "ok", args: { action: "pin", args: {} } }), []);
});

test("the box reads the answer again, asks title, refresh and table or chart, pins, and the button then opens the board", async () => {
  let pinned = [];
  const p = page((path, body) => {
    if (path === "/api/pins" && !body) return { pins: pinned, boards: [{ id: "b1", name: "My dashboard", current: true }] };
    if (path === "/api/pins/run") return SHAPE;
    pinned = [{ id: "w9", board: "b1", board_name: "My dashboard", title: body.title, tool: body.tool, args: body.args }];
    return { id: "w9", board: "b1", board_name: "My dashboard", title: body.title, already: false };
  });
  await flush();
  const row = { name: "lse_data", id: "call_1", status: "ok", args: { args: AAPL.args, tool: "get_candles" } };
  const card = chat(p, row);
  card.host.querySelector(".tc-action").click();
  await flush();
  const run = p.fetched.find(([path]) => path === "/api/pins/run");
  assert.deepEqual(run[2], { tool: "lse_data", args: AAPL, max_age: 120 });          // the card's question, as the engine keeps it
  const box = card.host.querySelector(".pin-box");
  assert.ok(box, "the box stands under the card's buttons");
  assert.deepEqual(box.querySelectorAll(".tb-field").map((f) => f.children[0].textContent), ["Title", "Refresh", "Show as"]);
  const [title, every, view] = box.querySelectorAll(".tb-field").map((f) => f.children[1]);
  assert.equal(title.value, "AAPL daily candles");
  assert.deepEqual(every.options.map((o) => o.textContent), ["When the board opens", "Every minute", "Every 5 minutes", "Every hour"]);
  assert.deepEqual(view.options.map((o) => o.textContent), ["Table", "Line chart"]);
  assert.equal(box.querySelector(".pin-box-said").textContent, "2 rows · Date, Close. Its dates move forward each day.");
  assert.equal(p.doc.activeElement, title, "the title has the focus when the box opens");
  // what the person chose is what is pinned
  title.value = "Apple closes"; title.dispatchEvent({ type: "input", target: title });
  every.value = "3600"; every.dispatchEvent({ type: "change", target: every });
  view.value = "chart"; view.dispatchEvent({ type: "change", target: view });
  box.dispatchEvent({ type: "submit", preventDefault() {} });
  await flush();
  const post = p.fetched.find(([path, method]) => path === "/api/pins" && method === "POST");
  assert.deepEqual(post[2], { tool: "lse_data", args: AAPL, title: "Apple closes", board: "", every: 3600, view: "chart" });
  card.draw();
  assert.equal(card.host.querySelector(".pin-box"), null);
  assert.deepEqual(card.buttons(), ["Pinned · Open dashboard"]);
  card.host.querySelector(".tc-action").click();
  assert.deepEqual(p.opened, [["b1", "w9"]]);
  // the same question in another card (a chat reopened from history) knows it is pinned
  assert.deepEqual(chat(p, { name: "lse_data", status: "ok", args: { tool: "get_candles", args: { ...AAPL.args } } }).buttons(),
    ["Pinned · Open dashboard"]);
});

test("a question the engine will not pin says why in the box, and Pin stays off; Escape closes it", async () => {
  const p = page((path) => (path === "/api/pins/run" ? { refused: "send_alert changes something when it runs, so it is not pinned." } : { pins: [], boards: [] }));
  await flush();
  const row = { name: "my_tools", status: "ok", args: { tool: "send_alert", args: { text: "x" } } };
  const card = chat(p, row);
  card.host.querySelector(".tc-action").click();
  await flush();
  const box = card.host.querySelector(".pin-box");
  assert.equal(box.querySelector(".pin-box-said").textContent, "send_alert changes something when it runs, so it is not pinned.");
  assert.ok(box.querySelector(".pin-box-said").classList.contains("error"));
  assert.equal(box.querySelector(".tb-btn.primary").disabled, true);
  box.dispatchEvent({ type: "keydown", key: "Escape", preventDefault() {}, stopPropagation() {} });
  assert.equal(card.host.querySelector(".pin-box"), null);
  assert.deepEqual(Object.keys(row).sort(), ["args", "el", "name", "status"], "nothing of the box is kept in the saved chat");
});

test("the assistant's own pin draws where it went and the way there; while it waits, that it is pinning", () => {
  const p = page(() => ({ pins: [], boards: [] }));
  const body = () => p.doc.createElement("div");
  const card = (result, status = "ok") => p.ctx.ToolCards.card({ name: "terminal", id: "c1", status, args: { action: "pin", args: { title: "AAPL" } }, result });
  const drawn = body();
  assert.equal(p.ctx.ToolCards.draw(drawn, card({ pinned: "AAPL closes", board: "Macro", board_id: "b2", id: "w3", view: "chart", refresh: "every hour" }).row), true);
  assert.equal(drawn.querySelector(".pin-said").textContent, "Pinned “AAPL closes” to Macro, as a line chart, refreshing every hour.");
  drawn.querySelector(".tc-action").click();
  assert.deepEqual(p.opened, [["b2", "w3"]]);
  const waiting = body();
  p.ctx.ToolCards.draw(waiting, card(null, "running").row);
  assert.equal(waiting.textContent, "Pinning…");
  const already = body();
  p.ctx.ToolCards.draw(already, card(JSON.stringify({ result: JSON.stringify({ pinned: "AAPL", board: "Macro", already: true }) })).row);
  assert.equal(already.querySelector(".pin-said").textContent, "Already on the board Macro as “AAPL”. Nothing was added.");
  assert.equal(p.ctx.ToolCards.draw(body(), card({ error: "The person declined this." }, "error").row), true,
    "a refusal is drawn as the toolbox draws one");
});

// ── the board ──
function board(answer) {
  const calls = {}, heard = [];
  const ctx = { console, Promise, JSON, Math, Map, Set, Object, Number, String, Error, Date, setTimeout, clearTimeout,
    DASH_CALLS: calls, Toolbox: { on: (type, fn) => heard.push(type), api: answer },
    dash: { doc: { boards: [{ id: "b1", widgets: [{ id: "w1", title: "AAPL", every: 300,
      pin: { tool: "lse_data", args: AAPL, view: "chart", since: "2026-12-10" } }] }] } } };
  ctx.globalThis = ctx;
  runInNewContext(dashPins, ctx);
  return { ctx, calls, heard };
}

test("a pin's frame draws the dashboard's own table or line, with the last figure and its change since the first", () => {
  const { ctx, calls, heard } = board(async () => SHAPE);
  assert.equal(typeof calls.pin.run, "function", "a pin's frame is answered through the dashboard's own bridge");
  assert.deepEqual(heard, ["pins_open"]);
  const code = ctx.pinCode("w1");
  assert.match(code, /parent\.postMessage\(\{ lse: 1, call, method: "pin", args: \{ id: "w1" \} \}, "\*"\);/);
  assert.doesNotThrow(() => new Function("return async () => {" + code + "}"), "the frame's code compiles");
  assert.match(code, /ui\.table\(a\.rows, \{ columns: a\.columns/);
  assert.match(code, /ui\.line\(a\.chart\.points, \{ area: true/);
  const table = ctx.pinDrawn({ view: "table" }, SHAPE);
  assert.deepEqual(JSON.parse(JSON.stringify(table.columns)), [{ key: "date", label: "Date" }, { key: "close", label: "Close", decimals: 2, align: "right" }]);
  assert.equal(table.chart, null);
  const chart = ctx.pinDrawn({ view: "chart" }, SHAPE).chart;
  assert.deepEqual(JSON.parse(JSON.stringify(chart.points)), [{ t: 1796688000, v: 352.99 }, { t: 1796774400, v: 349.12 }]);
  assert.equal(chart.last, 349.12);
  assert.equal(chart.label, "Close");
  assert.equal(chart.tone, "down");
  assert.match(chart.sub, /^−3\.87 \(−1\.10%\) since 8 Dec/);
  // a chart asked of an answer with no series is drawn as its table
  assert.equal(ctx.pinDrawn({ view: "chart" }, { ...SHAPE, chart: false }).chart, null);
  assert.equal(ctx.pinDrawn({ view: "table" }, { columns: [], words: "no rows." }).words, "no rows.");
});

test("what a stored pin keeps: its question and how it is shown, nothing else", () => {
  const { ctx } = board(async () => SHAPE);
  assert.deepEqual(JSON.parse(JSON.stringify(ctx.dashPinClean({ tool: "lse_data", args: AAPL, view: "chart", column: "close",
    since: "2026-12-10", rows: [[1]], code: "evil()" }))), { tool: "lse_data", args: AAPL, view: "chart", column: "close", since: "2026-12-10" });
  assert.equal(ctx.dashPinClean({ tool: "lse_data", args: AAPL, view: "pie" }).view, "table");
  assert.equal(ctx.dashPinClean({ tool: "Not a tool!", args: {} }), null);
  assert.equal(ctx.dashPinClean({ tool: "lse_data", args: { big: "x".repeat(9000) } }), null);
  assert.equal(ctx.dashPinClean(null), null);
  assert.equal(ctx.dashPinClean({ tool: "lse_data", args: [], since: "today" }).since, undefined);
});

test("the refresh button asks afresh, a timed refresh takes a young answer, and a failure keeps the last rows", async () => {
  const asked = [];
  let fail = "";
  const { ctx } = board(async (path, { body }) => { asked.push(body.max_age); if (fail) throw new Error(fail); return SHAPE; });
  const first = await ctx.pinAnswer("w1");
  assert.equal(first.rows.length, 2);
  assert.deepEqual(asked, [295]);                                              // every 5 minutes: an answer under 295 s old will do
  ctx.DashPins.state.force.add("w1");
  fail = "London Strategic Edge's data server could not be reached just now.";
  const kept = await ctx.pinAnswer("w1");
  assert.deepEqual(asked, [295, 0]);
  assert.equal(kept.rows.length, 2, "the last good rows stay");
  assert.equal(ctx.DashPins.state.last.get("w1").failed, fail);
  assert.equal(ctx.DashPins.state.last.get("w1").at, SHAPE.at);
  const gone = await ctx.pinAnswer("nope");
  assert.equal(gone.words, "This pin is no longer on the board.");
  ctx.DashPins.state.kept.clear();
  const never = await ctx.pinAnswer("w1");
  assert.equal(never.words, "Could not read this answer: " + fail);
});

test("a pin is one of the dashboard's widgets: kept by its clean-up, drawn by its card, refreshed every hour if asked", () => {
  assert.match(dashJs, /const DASH_EVERY = \[[^;]*\[3600, "1 hour"\]\];/);
  assert.match(dashJs, /const pin = w\.pin && typeof dashPinClean === "function" \? dashPinClean\(w\.pin\) : null;\n\s+if \(pin\) widgets\[widgets\.length - 1\]\.pin = pin;/);
  assert.match(dashJs, /dashPinCard\(w, \{ card, head, title, state: state_, body: frameHost, rerun:/);
  assert.match(dashJs, /rec = pinned \? dashFrameStart\(frameHost, pinned\.widget, pinned\.onStatus\) : dashFrameStart\(frameHost, w, onStatus\);/);
  assert.match(dashJs, /window\.addEventListener\("theme-change", \(\) => \{ if \(dashVisible\(\) && !dash\.edit\) dashRender\(\); \}\);/);
  assert.ok(!/\bpin\b/.test(widgetJs), "the runtime coded widgets use is as it was");
});

test("\"pin Apple's closes to my dashboard\" is the assistant's work, not a drawing on the chart", () => {
  const ChatCharts = createRequire(import.meta.url)("../lse_terminal/ui/static/chat-charts.js");
  assert.equal(ChatCharts.intent("pin Apple's last 30 daily closes to my dashboard", "auto"), false);
  assert.equal(ChatCharts.intent("keep the US ten-year yield on my Macro dashboard", "auto"), false);
  assert.equal(ChatCharts.intent("add an RSI dashboard to the chart", "auto"), true);
  assert.equal(ChatCharts.intent("pin Apple's closes to my dashboard", "chart"), true);       // the chart task chosen by hand
});

test("the guide says what a pin is, and the look stays the rail's", () => {
  assert.match(guide, /### Pinned answers\n\n/);
  assert.match(guide, /refreshes itself and costs no credits/i);
  const mine = css.slice(css.indexOf("/* ── Pinned answers"));
  assert.ok(mine.length > 200 && !/#[0-9a-f]{3,6}\b|rgb\(|hsl\(|gradient/i.test(mine.replace(/\/\*[\s\S]*?\*\//g, "")));
  const sizes = [...mine.matchAll(/font-size:\s*(\d+(?:\.\d+)?)px/g)].map((m) => Number(m[1]));
  assert.ok(sizes.length && sizes.every((s) => s >= 12));
});

test("a column of mixed sizes is written figure by figure, each at its own places, and a chart still reads numbers", () => {
  const { ctx } = board(async () => SHAPE);
  const watch = { columns: [{ key: "symbol", label: "Symbol", kind: "text" }, { key: "last", label: "Last", kind: "number", decimals: 2, mixed: true },
      { key: "change_pct", label: "Change pct", kind: "number", decimals: 2 }],
    rows: [{ symbol: "EUR/USD", last: 1.08808, change_pct: -0.11 }, { symbol: "AAPL", last: 348.52, change_pct: -1.27 },
      { symbol: "NVDA", last: 131.8, change_pct: 1.41 }, { symbol: "SUM", last: 0.1 + 0.2, change_pct: 0 }, { symbol: "NONE", last: null, change_pct: 0 }] };
  const drawn = ctx.pinDrawn({ view: "table" }, watch);
  assert.deepEqual(JSON.parse(JSON.stringify(drawn.rows.map((r) => r.last))), ["1.08808", "348.52", "131.80", "0.30", "–"]);
  assert.deepEqual(JSON.parse(JSON.stringify(drawn.columns[1])), { key: "last", label: "Last", align: "right" });
  assert.deepEqual(JSON.parse(JSON.stringify(drawn.columns[2])), { key: "change_pct", label: "Change pct", decimals: 2, align: "right" });
  assert.equal(drawn.rows[1].change_pct, -1.27);                    // a column of one size stays numbers for the table to line up
  assert.doesNotThrow(() => structuredClone(drawn), "what a frame is sent holds no function");
  assert.equal(watch.rows[0].last, 1.08808, "the engine's rows are left as they were");
  assert.equal(ctx.pinMixed(1234.5, 5), "1,234.50");
  assert.equal(ctx.pinMixed(151.234, 5), "151.234");
  assert.equal(ctx.pinMixed(1.3, 5), "1.30000");
});

test("a share in a pinned watchlist is priced to the cent, a currency pair at its own places; a gone tool is said plainly", async () => {
  const { ctx } = board(async () => SHAPE);
  const watch = { columns: [{ key: "symbol", label: "Symbol", kind: "text" }, { key: "last", label: "Last", kind: "number", decimals: 4, mixed: true }],
    rows: [{ symbol: "EUR/USD", last: 1.08786 }, { symbol: "NVDA", last: 133.1262 }, { symbol: "USD_JPY", last: 156.123 }, { symbol: "AAPL", last: 348.9 }] };
  assert.deepEqual(JSON.parse(JSON.stringify(ctx.pinDrawn({ view: "table" }, watch).rows.map((r) => r.last))), ["1.08786", "133.13", "156.123", "348.90"]);
  assert.equal(ctx.pinMixed(133.1262, 4, true), "133.13");
  assert.equal(ctx.pinMixed(0.4567, 4, true), "0.4567");                 // under a dollar keeps its places
  const dash = readFileSync(new URL("../lse_terminal/ui/static/dash-pins.js", import.meta.url), "utf8");
  assert.match(dash, /if \(gone\) failed = `The tool \$\{gone\[1\]\} was deleted\. Remove this pin, or add the tool again\.`;/);
});

test("figures under 10 in a mixed column take the most places any of them has (EUR/USD 1.08710 beside GBP/USD 1.30437)", async () => {
  const { ctx } = board(async () => SHAPE);
  const watch = { columns: [{ key: "symbol", label: "Symbol", kind: "text" }, { key: "last", label: "Last", kind: "number", decimals: 2, mixed: true }],
    rows: [{ symbol: "EUR/USD", last: 1.0871 }, { symbol: "GBP/USD", last: 1.30437 }, { symbol: "AAPL", last: 348.9 }, { symbol: "USD/JPY", last: 156.12 }] };
  assert.deepEqual(JSON.parse(JSON.stringify(ctx.pinDrawn({ view: "table" }, watch).rows.map((r) => r.last))), ["1.08710", "1.30437", "348.90", "156.12"]);
  const dash = readFileSync(new URL("../lse_terminal/ui/static/dash-pins.js", import.meta.url), "utf8");
  assert.match(dash, /ui\.table\(a\.rows, \{ columns: a\.columns, empty: a\.empty, fit: true \}\)/);      // LOOK 37: a pin's table fits its widget
  const widget = readFileSync(new URL("../lse_terminal/ui/static/dash/widget.js", import.meta.url), "utf8");
  assert.match(widget, /note\.textContent = "Widen this widget to see " \+ gone\.join\(", "\) \+ "\.";/);
});
