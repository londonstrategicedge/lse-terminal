// An order the assistant proposes, as a card the person places (chat-order.js). The card runs in a
// small fake page with toolbox.js (its ToolCards and Toolbox joints) and the ticket's road stubbed as app.js names it;
// app.js's own hunks for it are read from the source. The made-up click and the replayed claim are tried here too.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";
import test from "node:test";

const read = (name) => readFileSync(new URL("../lse_terminal/ui/static/" + name, import.meta.url), "utf8");
const toolbox = read("toolbox.js"), source = read("chat-order.js"), app = read("app.js"), css = read("toolbox.css");
const guide = read("guide.md");

function page({ routes = {}, broker = "lse-sim", now = Date.now() } = {}) {
  class El {
    constructor(tag) {
      this.tagName = tag.toUpperCase(); this.childNodes = []; this.parentNode = null; this.attrs = {}; this.events = new Map();
      this.className = ""; this.value = ""; this.id = ""; this.disabled = false; this.options = [];
      const el = this;
      this.classList = {
        add: (...c) => { el.className = [...new Set(el.className.split(" ").filter(Boolean).concat(c))].join(" "); },
        remove: (...c) => { el.className = el.className.split(" ").filter((x) => x && !c.includes(x)).join(" "); },
        contains: (c) => el.className.split(" ").includes(c),
      };
    }
    get children() { return this.childNodes.filter((n) => n instanceof El); }
    get textContent() { return this.childNodes.map((n) => typeof n === "string" ? n : n.textContent).join(""); }
    set textContent(v) { this.childNodes = [String(v ?? "")]; }
    append(...kids) { for (const k of kids) { if (k instanceof El) { k.parentNode?.removeChild(k); k.parentNode = this; } this.childNodes.push(k); } }
    removeChild(k) { this.childNodes = this.childNodes.filter((n) => n !== k); k.parentNode = null; }
    remove() { this.parentNode?.removeChild(this); }
    replaceChildren(...kids) { this.childNodes = []; this.append(...kids); }
    after(k) { const p = this.parentNode; k.parentNode?.removeChild(k); k.parentNode = p; p.childNodes.splice(p.childNodes.indexOf(this) + 1, 0, k); }
    setAttribute(k, v) { this.attrs[k] = String(v); if (k === "id") this.id = String(v); }
    getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
    addEventListener(t, fn) { if (!this.events.has(t)) this.events.set(t, []); this.events.get(t).push(fn); }
    dispatchEvent(ev) { for (const fn of this.events.get(ev.type) || []) fn.call(this, ev); return true; }
    click() { if (!this.disabled) this.dispatchEvent({ type: "click", detail: 1, stopPropagation() {}, preventDefault() {} }); }
    focus() { doc.activeElement = this; }
    find(test) { for (const n of this.children) { if (test(n)) return n; const d = n.find(test); if (d) return d; } return null; }
    all(test) { return this.children.flatMap((n) => (test(n) ? [n] : []).concat(n.all(test))); }
  }
  const doc = { readyState: "complete", activeElement: null, body: new El("body"),
    createElement: (t) => new El(t), createElementNS: (ns, t) => new El(t),
    getElementById: (id) => doc.body.find((n) => n.id === id), addEventListener() {} };
  const listeners = [];
  const win = { addEventListener: (t, fn) => listeners.push([t, fn]), dispatchEvent: (ev) => listeners.filter(([t]) => t === ev.type).forEach(([, fn]) => fn(ev)) };
  const make = (tag, id, parent = doc.body) => { const n = new El(tag); n.id = id; parent.append(n); return n; };
  // the ticket, as app.js draws it
  const panel = make("div", "trade-panel");
  const list = make("select", "tpx-bsym", panel); list.options = [{ value: "EUR/USD" }, { value: "AAPL" }]; list.value = "AAPL";
  const qtyrow = make("div", "tpx-qtyrow", panel);
  for (const id of ["tpx-qty", "tpx-sl", "tpx-tp"]) make("input", id, qtyrow);
  doc.getElementById("tpx-qty").value = "1"; doc.getElementById("tpx-sl").value = "1.07000";
  make("div", "tpx-msg", panel);
  const chatBox = make("textarea", "air-input"); chatBox.setSelectionRange = () => {};
  const calls = [], fetched = [], bound = [];
  const answers = { tpxOrder: { sent: true, ok: true, status: "filled", text: "buy 2 EUR/USD filled @ 1.08887", fill: { price: 1.08887 } },
    tpxPlacePending: { sent: true, ok: true, status: "resting", text: "buy limit 1 EUR/USD @ 1.08500 placed" } };
  // the card's own timer (a proposal's ten minutes) must not keep the test's process alive
  const later = (fn, ms) => { const t = setTimeout(fn, ms); t.unref?.(); return t; };
  const every = (fn, ms) => { const t = setInterval(fn, ms); t.unref?.(); return t; };
  const ctx = { document: doc, window: win, console, setTimeout: later, clearTimeout, setInterval: every, clearInterval, Promise, JSON, Math, Map, Set, Object, Number, String, Error, Date,
    Event: class { constructor(type, o = {}) { this.type = type; this.bubbles = !!o.bubbles; } },
    CustomEvent: class { constructor(type, o = {}) { this.type = type; this.detail = o.detail; } },
    tpb: { broker }, tpx: { placing: false },
    tpbViaConnector: () => true,
    tpbSearchPick: (s) => { calls.push(["tpbSearchPick", s]); list.value = s; },
    tpxSetMsg: (t) => { doc.getElementById("tpx-msg").textContent = t; },
    tpxOrder: async (side) => { bound.push(ctx.tpx.proposal); calls.push(["tpxOrder", side, ...["tpx-qty", "tpx-sl", "tpx-tp"].map((i) => doc.getElementById(i).value), list.value]); return answers.tpxOrder; },
    tpxPlacePending: async (...a) => { bound.push(ctx.tpx.proposal); calls.push(["tpxPlacePending", ...a.map((x) => x === undefined ? "-" : x)]); return answers.tpxPlacePending; },
    fetch: async (path, opts = {}) => {
      const body = opts.body ? JSON.parse(opts.body) : undefined;
      fetched.push([opts.method || "GET", path, body]);
      const route = Object.entries(routes).find(([k]) => path.endsWith(k));
      const [status, json] = route ? route[1](body) : [200, {}];
      return { ok: status < 300, status, json: async () => json };
    } };
  ctx.globalThis = ctx;
  ctx.Date = class extends Date { static now() { return now; } };
  runInNewContext(toolbox, ctx);
  runInNewContext(source, ctx);
  return { ctx, doc, win, calls, fetched, answers, list, panel, chatBox, bound };
}
const flush = async () => { for (let i = 0; i < 8; i++) await new Promise((r) => setTimeout(r, 0)); };
const NOW = Date.UTC(2026, 11, 10, 14, 2, 0);
const proposal = (more = {}) => ({ id: "op-0123456789ab", state: "proposed", why: "", said: "", created: NOW / 1000 - 30,
  expires: NOW / 1000 + 570, broker: "lse-sim", account: { name: "LSE Demo Account", live: false, currency: "USD" },
  symbol: "EUR/USD", name: "Euro / US Dollar", asset_class: "forex", digits: 5, side: "buy", type: "market", qty: 2,
  unit: "lot", price: null, stop_loss: 1.085, take_profit: null, reason: "Holding above the week high", card: "call_1", door: "hosted", ...more });
// A chat card as the chat keeps it: the call, and its answer once the turn has said it.
const row = (result, id = "call_1") => ({ kind: "toolcard", name: "terminal", id, status: result ? "ok" : "running",
  args: { action: "propose_order", args: { symbol: "EUR/USD", side: "buy", quantity: 2, stop_loss: 1.085 } }, result });
function drawn(pg, r) {
  const body = new pg.ctx.document.body.constructor("div");
  let redraws = 0;
  const redraw = () => { redraws++; body.replaceChildren(); pg.ctx.ToolCards.draw(body, r, "lse", redraw); };
  pg.ctx.ToolCards.draw(body, r, "lse", redraw);
  return { body, redraws: () => redraws, buttons: () => body.all((n) => n.tagName === "BUTTON").map((b) => b.textContent),
    button: (label) => body.find((n) => n.tagName === "BUTTON" && n.textContent === label), text: () => body.textContent };
}
const person = (b) => b.dispatchEvent({ type: "click", isTrusted: true, detail: 1 });   // a press a page cannot make
const reads = (p) => ({ "/api/order-proposals/op-0123456789ab": () => [200, { proposal: p }] });

test("the card reads like the ticket: the side as the ticket tells it, the size in lots, prices at the account's places, the account by name", async () => {
  const pg = page({ routes: reads(proposal()), now: NOW });
  const r = row({ proposed: true, proposal: proposal() }), card = drawn(pg, r);
  await flush();
  const text = card.text();
  assert.match(text, /^BUY2 lotsEUR\/USDEuro \/ US DollarOrderMarketStop loss1\.08500Take profit–LSE Demo AccountDEMOWhy: Holding above the week high/);
  assert.deepEqual(card.buttons(), ["Place order", "Review in ticket", "Dismiss"]);
  assert.match(text, /Open until \d\d:\d\d$/);
  const section = card.body.find((n) => n.tagName === "SECTION");
  assert.equal(section.className, "tpo buy proposed");
  assert.equal(section.getAttribute("aria-label"), "Order proposal: buy 2 lots EUR/USD at market, stop loss 1.08500");
  assert.equal(r.detail, "Proposed: BUY 2 lots EUR/USD");
  assert.deepEqual(pg.fetched.map(([m, p]) => [m, p]), [["GET", "/api/order-proposals/op-0123456789ab"]]);
});

test("a live account is named LIVE in words, a sell is told apart, a limit shows its level", async () => {
  const p = proposal({ account: { name: "Atlas Markets 4471", live: true }, side: "sell", type: "limit", price: 1.0905, qty: 1, take_profit: 1.08 });
  const pg = page({ routes: reads(p), now: NOW }), card = drawn(pg, row({ proposal: p }));
  await flush();
  assert.match(card.text(), /^SELL1 lotEUR\/USD.*OrderLimit 1\.09050Stop loss1\.08500Take profit1\.08000Atlas Markets 4471LIVELIVE account: placed, this is a real order with real money\./);
  assert.equal(card.body.find((n) => n.tagName === "SECTION").className, "tpo sell proposed live");
});

test("a made-up click places nothing: no claim, no ticket, and the card says why", async () => {
  const pg = page({ routes: reads(proposal()), now: NOW }), card = drawn(pg, row({ proposal: proposal() }));
  await flush();
  const before = pg.fetched.length;
  card.button("Place order").click();                                  // element.click(): isTrusted is not true
  card.button("Place order").dispatchEvent({ type: "click", detail: 1, isTrusted: false });
  await flush();
  assert.equal(pg.fetched.length, before);
  assert.deepEqual(pg.calls, []);
  assert.match(card.text(), /Only your own press on Place order places an order\.$/);
});

test("a person's press claims it once, fills the ticket with the engine's record and places by the ticket's own road", async () => {
  const p = proposal(), settled = [];
  const pg = page({ now: NOW, routes: { ...reads(p),
    "/claim": (b) => [200, { proposal: { ...p, state: "placing", _broker: b.broker } }],
    "/settle": (b) => { settled.push(b); return [200, { proposal: { ...p, state: b.state, said: b.said } }]; } } });
  const card = drawn(pg, row({ proposal: p }));
  await flush();
  person(card.button("Place order"));
  person(card.button("Placing…"));                                     // a second press while it is out
  await flush();
  assert.deepEqual(pg.fetched.filter(([m]) => m === "POST").map(([, path, b]) => [path, b]), [
    ["/api/order-proposals/op-0123456789ab/claim", { broker: "lse-sim" }],
    ["/api/order-proposals/op-0123456789ab/settle", { state: "placed", said: "Filled at 1.08887." }]]);
  // the order went out bound to its proposal (the engine sends it only on the card's account); the ticket is
  // then as the person left it (its instrument, size, stop and target), not the card's
  assert.deepEqual(pg.calls, [["tpbSearchPick", "EUR/USD"], ["tpxOrder", "buy", "2", "1.08500", "", "EUR/USD"], ["tpbSearchPick", "AAPL"]]);
  assert.deepEqual(pg.bound, ["op-0123456789ab"]);
  assert.equal(pg.ctx.tpx.proposal, "");
  const $ = (id) => pg.doc.getElementById(id);
  assert.deepEqual([pg.list.value, $("tpx-qty").value, $("tpx-sl").value, $("tpx-tp").value], ["AAPL", "1", "1.07000", ""]);
  assert.deepEqual(settled.length, 1);
  assert.match(card.text(), /Placed\. Filled at 1\.08887\.$/);
  assert.deepEqual(card.buttons(), []);
});

test("a limit or stop goes by the ticket's resting road with its stop loss and take profit", async () => {
  const p = proposal({ type: "limit", price: 1.085, stop_loss: 1.082, take_profit: 1.095, qty: 1 });
  const pg = page({ now: NOW, routes: { ...reads(p), "/claim": () => [200, { proposal: { ...p, state: "placing" } }],
    "/settle": (b) => [200, { proposal: { ...p, state: b.state, said: b.said } }] } });
  const card = drawn(pg, row({ proposal: p }));
  await flush();
  person(card.button("Place order"));
  await flush();
  assert.deepEqual(JSON.parse(JSON.stringify(pg.calls.find((c) => c[0] === "tpxPlacePending"))), ["tpxPlacePending", "buy", "limit", 1.085, 1, "-", "-", { sl: 1.082, tp: 1.095 }]);
  assert.deepEqual(pg.bound, ["op-0123456789ab"]);
  assert.deepEqual(pg.calls.at(-1), ["tpbSearchPick", "AAPL"]);
  assert.match(card.text(), /Placed\. Working at 1\.08500: it is in the dock's Orders\.$/);
});

test("what the ticket's road answered is said on the card: not sent, refused, its answer lost", async () => {
  for (const [answer, state, words] of [
    [undefined, "proposed", /Not sent: the ticket is busy\.$/],
    [{ sent: true, ok: false, text: "insufficient margin: need 7259.13, free 100.00" }, "failed", /Not placed: insufficient margin: need 7259\.13, free 100\.00\.Propose again$/],
    [{ sent: true, held: true }, "unknown", /Sent, but the broker's answer was lost\. Check Positions and Orders in the dock before placing it again\.$/]]) {
    const p = proposal();
    const pg = page({ now: NOW, routes: { ...reads(p), "/claim": () => [200, { proposal: { ...p, state: "placing" } }],
      "/settle": (b) => [200, { proposal: { ...p, state: b.state, said: b.said } }] } });
    pg.answers.tpxOrder = answer;
    pg.ctx.tpxSetMsg("the ticket is busy");
    const card = drawn(pg, row({ proposal: p }));
    await flush();
    person(card.button("Place order"));
    await flush();
    assert.equal(pg.fetched.at(-1)[2].state, state);
    assert.match(card.text(), words);
  }
});

test("an old proposal, one whose ticket moved to another account, or one the engine refuses cannot be placed", async () => {
  const old = page({ routes: reads(proposal()), now: NOW + 600000 }), card = drawn(old, row({ proposal: proposal() }));
  await flush();
  assert.match(card.text(), /Lapsed: it is more than ten minutes old\.Propose again$/);
  card.button("Propose again").click();
  assert.equal(old.chatBox.value, "Propose again: buy 2 lots EUR/USD at market, stop loss 1.08500.");
  const moved = page({ routes: reads(proposal()), broker: "paper", now: NOW }), other = drawn(moved, row({ proposal: proposal() }));
  await flush();
  assert.match(other.text(), /Lapsed: the ticket is now on another account than LSE Demo Account\.Propose again$/);
  const lapsed = { ...proposal(), state: "lapsed", why: "The Terminal was restarted since it was proposed." };
  let readAgain = 0;
  const refused = page({ now: NOW, routes: { "/api/order-proposals/op-0123456789ab": () => [200, { proposal: readAgain++ ? lapsed : proposal() }],
    "/claim": () => [409, { detail: "It has lapsed. The Terminal was restarted since it was proposed." }] } });
  const third = drawn(refused, row({ proposal: proposal() }));
  await flush();
  person(third.button("Place order"));
  await flush();
  assert.deepEqual(refused.calls, []);
  // said once, by the card's own state, not again under it as the engine's refusal
  assert.match(third.text(), /Lapsed: the Terminal was restarted since it was proposed\.Propose again$/);
});

test("a card open when the ticket moves to another account says it has lapsed by itself", async () => {
  const pg = page({ routes: reads(proposal()), now: NOW }), card = drawn(pg, row({ proposal: proposal() }));
  await flush();
  assert.deepEqual(card.buttons(), ["Place order", "Review in ticket", "Dismiss"]);
  pg.ctx.tpb.broker = "lse-hosted";                                   // disconnected: the ticket falls back
  await new Promise((r) => setTimeout(r, 2200));
  assert.match(card.text(), /Lapsed: the ticket is now on another account than LSE Demo Account\.Propose again$/);
  // the engine is told once, so the card stays lapsed when the account comes back
  assert.deepEqual(pg.fetched.filter(([m]) => m === "POST").map(([, path, body]) => [path, body]),
    [["/api/order-proposals/op-0123456789ab/lapse", { why: "The ticket is now on another account than LSE Demo Account." }]]);
});

test("on a model on LSE credits the card is drawn from the engine's word while the turn runs, a refusal too", async () => {
  const pg = page({ now: NOW });
  const waiting = row(null), card = drawn(pg, waiting);
  assert.equal(card.text(), "Checking BUY 2 EUR/USD against the ticket's account…");
  pg.win.dispatchEvent(new pg.ctx.CustomEvent("lse-event", { detail: { type: "order_proposed", card: "call_1", proposal: proposal() } }));
  assert.ok(card.redraws() >= 1);
  assert.deepEqual(card.buttons(), ["Place order", "Review in ticket", "Dismiss"]);
  assert.equal(pg.fetched.length, 0, "the event's record is drawn without a read");
  const no = row(null, "call_2"), refused = drawn(pg, no);
  pg.win.dispatchEvent(new pg.ctx.CustomEvent("lse-event", { detail: { type: "order_refused", card: "call_2",
    detail: "0.001 lots is below the smallest size EUR/USD takes on LSE Demo Account: 0.01 lots." } }));
  assert.equal(refused.text(), "Not proposed. 0.001 lots is below the smallest size EUR/USD takes on LSE Demo Account: 0.01 lots.");
  assert.equal(no.detail, "Not proposed: BUY 2 EUR/USD");
});

test("Review in ticket fills the real ticket; a limit waits there on a line of its own with its price and its own Place", async () => {
  const p = proposal({ type: "limit", price: 1.085, stop_loss: 1.082, take_profit: 1.095, qty: 1 });
  const pg = page({ now: NOW, routes: { ...reads(p), "/review": (b) => [200, { proposal: { ...p, state: "reviewed", _b: b } }] } });
  const card = drawn(pg, row({ proposal: p }));
  await flush();
  card.button("Review in ticket").click();
  await flush();
  const $ = (id) => pg.doc.getElementById(id);
  assert.deepEqual([pg.list.value, $("tpx-qty").value, $("tpx-sl").value, $("tpx-tp").value], ["EUR/USD", "1", "1.08200", "1.09500"]);
  assert.equal($("tpx-msg").textContent, "From the assistant: buy 1 lot EUR/USD limit at 1.08500, stop loss 1.08200, take profit 1.09500. Place it with Place buy limit; BUY and SELL trade at market.");
  const staged = $("tpo-staged");
  assert.equal(pg.doc.getElementById("tpx-qtyrow").parentNode.childNodes.indexOf(staged), 2, "under the size");
  assert.equal($("tpo-price").value, "1.08500");
  assert.match(card.text(), /Moved to the ticket\. Place it from there\.$/);
  assert.deepEqual(pg.calls, [["tpbSearchPick", "EUR/USD"]]);
  // the person changes the size and the price in the ticket, then presses the line's own Place
  $("tpx-qty").value = "0.5"; $("tpo-price").value = "1.08400";
  const place = staged.find((n) => n.textContent === "Place buy limit");
  place.click();                                                       // a made-up press does nothing here either
  await flush();
  assert.equal(pg.calls.length, 1);
  person(place);
  await flush();
  assert.deepEqual(JSON.parse(JSON.stringify(pg.calls.at(-1))), ["tpxPlacePending", "buy", "limit", 1.084, 0.5, "-", "-", { sl: 1.082, tp: 1.095 }]);
  assert.equal($("tpo-staged"), null, "placed, the line goes");
});

test("app.js: the ticket's road says what became of an order, a resting one keeps its stops, the assistants are pointed at the proposal", () => {
  assert.match(app, /async function tpbOrder\(side, again, fresh\) \{/);
  assert.match(app, /return \{ sent: true, ok: res\.status !== "rejected", status: res\.status, text: said, fill: res\.fill \|\| null \};/);
  assert.match(app, /async function tpxPlacePending\(side, otype, price, qtyOverride, again, fresh, stops\) \{/);
  assert.match(app, /\{ broker: tpb\.broker, symbol: spec\.symbol, side, qty, type: otype, price, \.\.\.levels,\n\s+\.\.\.\(tpx\.proposal \? \{ proposal: tpx\.proposal \} : \{\}\) \}/);
  // the card's order, and one it handed to the ticket, carries its proposal to the engine's account check
  assert.match(app, /const proposal = tpx\.proposal \|\| globalThis\.ChatOrder\?\.reviewedFor\?\.\(body\) \|\| "";\n\s+if \(proposal\) body\.proposal = proposal;/);
  assert.match(app, /return \{ sent: true, ok: status !== "rejected", status, text: said \};/);
  assert.match(app, /more: \["terminal action propose_order \{symbol, side, quantity,/);
  assert.doesNotMatch(app, /"any other broker: POST \/api\/broker\/order "/);
  // the chart menu still sends no stops: its call is unchanged
  assert.match(app, /return tpxPlacePending\(side, otype, price, qty\);/);
});

// ── the account under a card, and the engine itself, are the engine's to say ──────────────────
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const CHANGED = "The account changed since this was proposed.";

test("an open card is read again every few seconds: a new account lapses it in words, and nothing can be pressed", async () => {
  let looks = 0;
  const p = proposal();
  const pg = page({ now: NOW, routes: { "/api/order-proposals/op-0123456789ab": () => [200, { proposal: looks++ < 1 ? p : { ...p, state: "lapsed", why: CHANGED } }] } });
  const card = drawn(pg, row({ proposal: p }));
  await flush();
  assert.deepEqual(card.buttons(), ["Place order", "Review in ticket", "Dismiss"]);
  await wait(4300);                                                    // the key changed meanwhile (setkey.py)
  assert.match(card.text(), /Lapsed: the account changed since this was proposed\.Propose again$/);
  assert.deepEqual(card.buttons(), ["Propose again"]);
  assert.deepEqual(pg.fetched.filter(([m]) => m === "POST"), [], "nothing claimed, nothing sent");
  assert.deepEqual(pg.calls, []);
});

test("while the engine does not answer Place order waits, and when it is back after a restart the card has lapsed", async () => {
  let down = false, restarted = false;
  const p = proposal();
  const pg = page({ now: NOW, routes: { "/api/order-proposals/op-0123456789ab": () => {
    if (down) throw new TypeError("Failed to fetch");
    return [200, { proposal: restarted ? { ...p, state: "lapsed", why: "The Terminal was restarted since it was proposed." } : p }]; } } });
  const card = drawn(pg, row({ proposal: p }));
  await flush();
  down = true;
  await wait(4300);
  assert.match(card.text(), /The Terminal's engine is not answering, so nothing can be placed from this card\./);
  assert.equal(card.button("Place order").disabled, true);
  person(card.button("Place order"));
  await flush();
  assert.deepEqual(pg.fetched.filter(([m]) => m === "POST"), []);
  down = false; restarted = true;
  await wait(4100);
  assert.match(card.text(), /Lapsed: the Terminal was restarted since it was proposed\.Propose again$/);
  assert.deepEqual(pg.calls, []);
});

test("an order handed to the ticket goes when its proposal lapses; until then BUY carries the proposal", async () => {
  let now = "proposed";
  const lim = proposal({ type: "limit", price: 1.085, stop_loss: 1.082, take_profit: 1.095, qty: 1 });
  const pg = page({ now: NOW, routes: { "/api/order-proposals/op-0123456789ab": () => [200, { proposal: { ...lim, state: now, why: now === "lapsed" ? CHANGED : "" } }],
    "/review": () => { now = "reviewed"; return [200, { proposal: { ...lim, state: "reviewed" } }]; } } });
  const card = drawn(pg, row({ proposal: lim }));
  await flush();
  card.button("Review in ticket").click();
  await flush();
  const $ = (id) => pg.doc.getElementById(id);
  assert.ok($("tpo-staged"));
  assert.equal(pg.ctx.ChatOrder.reviewedFor({ broker: "lse-sim", symbol: "EUR/USD", side: "buy" }), "op-0123456789ab");
  assert.equal(pg.ctx.ChatOrder.reviewedFor({ broker: "lse-sim", symbol: "AAPL", side: "buy" }), "", "another order is the ticket's own");
  now = "lapsed";
  await wait(4300);
  assert.equal($("tpo-staged"), null, "the staged order went with its proposal");
  assert.equal($("tpx-msg").textContent, "");
  assert.equal(pg.ctx.ChatOrder.reviewedFor({ broker: "lse-sim", symbol: "EUR/USD", side: "buy" }), "");
  assert.match(card.text(), /Lapsed: the account changed since this was proposed\./);
});

test("its look is the rail's: in toolbox.css under C, nothing under 12px, colours from the variables; the guide says it", () => {
  const mine = css.slice(css.indexOf("/* ── An order the assistant proposes"));
  assert.ok(mine.length > 1000);
  const sizes = [...mine.matchAll(/font-size:\s*(\d+(?:\.\d+)?)px/g)].map((m) => Number(m[1]));
  assert.ok(sizes.length > 10 && Math.min(...sizes) >= 12, String(sizes));
  assert.match(mine, /:is\(\.tpo\.buy \.tpo-side, \.tpo-staged-kind\.buy\) \{ color: color-mix\(in srgb, var\(--up\) 84%, var\(--text\)\); \}/);
  assert.match(guide, /### Order proposals\n/);
  assert.match(guide, /\*\*Does the terminal trade for me\?\*\* No\./);
});

test("the card's head follows its state in words: Proposed, Placed at its fill, Dismissed, Lapsed; never a bare ok", async () => {
  const head = async (p, more = {}) => {
    const pg = page({ routes: reads(p), now: NOW });
    const r = { ...row({ proposed: true, proposal: p }), ...more };
    drawn(pg, r); await flush();
    return JSON.parse(JSON.stringify(pg.ctx.ToolCards.head(r)));
  };
  const none = { word: "", tone: "" };
  assert.deepEqual(await head(proposal()), { title: "Order proposal", detail: "Proposed: BUY 2 lots EUR/USD", state: none });
  assert.deepEqual(await head(proposal({ state: "placed", said: "Filled at 1.08808." })),
    { title: "Order proposal", detail: "Placed: BUY 2 lots EUR/USD at 1.08808", state: none });
  assert.equal((await head(proposal({ state: "dismissed" }))).detail, "Dismissed: BUY 2 lots EUR/USD");
  assert.equal((await head(proposal({ state: "lapsed", why: "It is more than ten minutes old." }))).detail, "Lapsed: BUY 2 lots EUR/USD");
  assert.equal((await head(proposal({ expires: NOW / 1000 - 1 }))).detail, "Lapsed: BUY 2 lots EUR/USD");
});
