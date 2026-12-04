import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import vm from "node:vm";

const source = readFileSync(new URL("../lse_terminal/ui/static/app.js", import.meta.url), "utf8");

function section(start, end) {
  const from = source.indexOf(start);
  const to = source.indexOf(end, from);
  assert.ok(from >= 0 && to > from);
  return source.slice(from, to);
}

const messages = section("function lseDataFailure(", "async function optLoadUnderlyings(");
const screener = section("async function scrRefresh(", "function scrStatus(");

test("Options separates loading, permission, outage, and empty catalogue states", () => {
  const optState = { cataloguePending: true, catalogueStatus: null };
  const c = vm.createContext({ optState });
  vm.runInContext(messages, c);
  assert.match(c.optCatalogueMessage(), /Loading/);
  optState.cataloguePending = false;
  for (const [status, expected] of [
    [409, /Enter your LSE API key at the top to load option symbols/],
    [401, /Replace your LSE API key in Connections/],
    [403, /denied Options access/],
    [429, /request limit/],
    [502, /Could not load option symbols/],
    [200, /No option symbols are available/],
  ]) {
    optState.catalogueStatus = status;
    assert.match(c.optCatalogueMessage(), expected);
  }
});

test("Screener points a guest to the top key field and keeps a prior snapshot on an outage", async () => {
  const statuses = [];
  let response = { ok: false, status: 409 };
  const scrState = { rows: [], hover: false };
  const c = vm.createContext({
    scrState, fetch: async () => response,
    scrStatus: (msg) => statuses.push(msg),
    scrApply: () => {},
  });
  vm.runInContext(messages + screener, c);
  await c.scrRefresh(true);
  assert.match(statuses.at(-1), /Enter your LSE API key at the top to load the screener/);
  response = { ok: true, json: async () => ({ data: [], columns: [] }) };
  await c.scrRefresh(false);
  assert.match(statuses.at(-1), /No instruments are available/);
  const snapshot = [{ symbol: "Fixture" }];
  scrState.rows = snapshot;
  response = { ok: false, status: 502 };
  const count = statuses.length;
  await c.scrRefresh(false);
  assert.equal(scrState.rows, snapshot);
  assert.equal(statuses.length, count);
});
