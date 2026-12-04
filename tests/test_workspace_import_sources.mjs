import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";
import test from "node:test";

const app = readFileSync(new URL("../lse_terminal/ui/static/app.js", import.meta.url), "utf8");
const html = readFileSync(new URL("../lse_terminal/ui/static/index.html", import.meta.url), "utf8");
const picker = html.slice(html.indexOf('id="lsb-sources"'), html.indexOf('id="lsb-access"'));
const code = app.slice(app.indexOf("function lsbSourceNavigation("), app.indexOf("function lsbAccess(")) +
  app.slice(app.indexOf("function lsbAccessError("), app.indexOf("function lsbSnapshot("));
const module = (ctx) => runInNewContext(code + "\n({lsbSourceNavigation, lsbAccessError})", ctx);

test("Workspace lists connected providers and the public Polymarket archive", () => {
  assert.deepEqual([...picker.matchAll(/data-provider="([^"]+)"/g)].map((m) => m[1]), ["lse", "massive", "databento", "polymarket"]);
  assert.deepEqual([...picker.matchAll(/data-source="([^"]+)"/g)].map((m) => m[1]),
    ["massive", "databento", "polymarket", "lse", "cme", "nasdaq"]);
});

test("venue navigation belongs to LSE and is hidden for personal providers", () => {
  const top = ["lse", "massive", "databento", "polymarket"].map((provider) => ({
    dataset: { provider }, setAttribute(_, value) { this.selected = value; },
  }));
  const child = ["lse", "cme", "nasdaq"].map((source) => ({
    dataset: { source }, setAttribute(_, value) { this.selected = value; },
  }));
  let hidden;
  const elements = {
    "lsb-sources": { children: top },
    "lsb-lse-sources": { children: child, classList: { toggle(_, value) { hidden = value; } } },
  };
  const picker = module({ $: (id) => elements[id] });
  picker.lsbSourceNavigation("nasdaq");
  assert.equal(hidden, false);
  assert.deepEqual(top.map((button) => button.selected), [true, false, false, false]);
  assert.deepEqual(child.map((button) => button.selected), [false, false, true]);
  picker.lsbSourceNavigation("databento");
  assert.equal(hidden, true);
  assert.deepEqual(top.map((button) => button.selected), [false, false, true, false]);
  picker.lsbSourceNavigation("polymarket");
  assert.equal(hidden, true);
  assert.deepEqual(top.map((button) => button.selected), [false, false, false, true]);
});

test("source credential, entitlement and service failures keep distinct recovery options", () => {
  const actions = [];
  const names = { lse: "Global Markets", nasdaq: "Nasdaq", massive: "Massive" };
  const picker = module({ LSB_SOURCE_NAMES: names, lsbAccess: (...args) => actions.push(args) });
  const selection = { dataset: "fx", symbol: "EUR/USD" };
  picker.lsbAccessError("lse", { status: 409, message: "No key" }, selection);
  picker.lsbAccessError("nasdaq", { status: 403, message: "Not entitled" }, selection);
  picker.lsbAccessError("massive", { status: 502, message: "Provider unavailable" }, selection);
  assert.deepEqual(actions.map(([title, , next]) => [title, Boolean(next.connect), Boolean(next.retry), next.preserve]),
    [["Connect Global Markets", true, false, selection], ["Nasdaq access denied", true, true, selection],
      ["Massive unavailable", false, true, selection]]);
});

test("rejected keys, quota and generic conflicts retain their own recovery paths", () => {
  const actions = [];
  const picker = module({ LSB_SOURCE_NAMES: { massive: "Massive" }, lsbAccess: (...args) => actions.push(args) });
  picker.lsbAccessError("massive", { status: 401, message: "This key has expired." });
  picker.lsbAccessError("massive", { status: 429, message: "Daily quota reached." });
  picker.lsbAccessError("massive", { status: 409, message: "The subscription changed." });
  assert.deepEqual(actions.map(([title, detail, next]) => [title, detail, !!next.replace, !!next.connect]),
    [["Massive key rejected", "This key has expired.", true, true],
      ["Massive limit reached", "Daily quota reached.", false, false],
      ["Massive unavailable", "The subscription changed.", false, false]]);
});

test("a late quote cannot reopen an invalidated import even when body and callback still match", async () => {
  const start = app.indexOf("function lsbOfferQuote(");
  const end = app.indexOf("/* ---------- user indicator editor", start);
  const selected = { source: "databento", dataset: "XNAS.ITCH", symbol: "AAPL" };
  const lsb = { epoch: 1, notify: () => { throw Error("stale notification"); } };
  const changes = [];
  let pendingResponse;
  const ctx = runInNewContext(app.slice(start, end) + "\n({lsbSubmit})", {
    lsb,
    LSB_SOURCE_NAMES: { databento: "Databento" },
    lsbRequestBody: () => selected,
    lsbClearQuote: () => { lsb.quote = null; },
    setLsbDetail() {},
    lsbStatus: (value) => changes.push(value),
    lsbShowModal() { throw Error("stale quote reopened modal"); },
    lsbRead: async (response) => response,
    fetch: () => new Promise((_, reject) => { pendingResponse = reject; }),
  });
  const request = ctx.lsbSubmit(selected, null, true);
  lsb.epoch++;
  pendingResponse(Object.assign(new Error("Databento quoted a charge."), {
    status: 402, detail: { quote_id: "fixture-old", amount: "1.25", currency: "USD" },
  }));
  await request;
  assert.equal(lsb.quote, null);
  assert.deepEqual(changes, ["Databento: Checking download access…"]);
});

test("vendor key fields use the desktop masked clipboard path and direct vendor pages", () => {
  assert.match(html, /id="lsb-key-input"[^>]*data-key-clipboard="true"/);
  assert.match(app, /csSecretBox\(\$\("lsb-key-input"\)\)/);
  assert.match(app, /https:\/\/massive\.com\/dashboard\/keys/);
  assert.match(app, /https:\/\/databento\.com\/portal\/keys/);
});

test("the engine's key-missing header enables credential recovery regardless of message wording", async () => {
  const actions = [];
  const start = app.indexOf("async function lsbRead(");
  const end = app.indexOf("function lsbShowModal()", start);
  const ctx = runInNewContext(app.slice(start, end) + code + "\n({lsbRead, lsbAccessError})", {
    LSB_SOURCE_NAMES: { lse: "Global Markets" },
    lsbAccess: (...args) => actions.push(args),
  });
  let error;
  try {
    await ctx.lsbRead({
      ok: false, status: 409,
      headers: new Headers({ "X-LSE-Access": "key_missing" }),
      json: async () => ({ detail: "Enrollment required." }),
    });
  } catch (caught) { error = caught; }
  ctx.lsbAccessError("lse", error);
  assert.equal(actions[0][0], "Connect Global Markets");
  assert.equal(actions[0][2].connect, true);
});
