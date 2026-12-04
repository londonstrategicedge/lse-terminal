import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { runInNewContext } from "node:vm";

const source = readFileSync(new URL("../lse_terminal/ui/static/app.js", import.meta.url), "utf8");
const extract = (start, end) => source.slice(source.indexOf(start), source.indexOf(end));
const code = extract("const LSB_PRODUCT_NAMES", "async function lsbRead(") +
  extract("function lsbSchemaOptions(", "async function lsbPickSet(") +
  extract("function lsbDraftRowMatches(", "async function lsbSearchNow(") +
  extract("function renderLsbTf(", "function lsbSupportsIntraday(") +
  extract("function lsbSupportsIntraday(", "function lsbStatus(") +
  extract("function lsbRequestBody(", "function lsbClearQuote(");

function form(source = "lse") {
  const chips = ["90d", "max"].map((r) => ({
    dataset: { r }, classList: { toggle() {} }, setAttribute() {},
  }));
  const node = () => ({
    classList: { toggle() {} }, children: [], attributes: {}, style: {}, dataset: {},
    setAttribute(key, value) { this.attributes[key] = String(value); },
    getAttribute(key) { return this.attributes[key]; },
    replaceChildren(...items) { this.children = items; }, appendChild(item) { this.children.push(item); },
    prepend(item) { this.children.unshift(item); }, focus() {},
  });
  const inputs = {
    "lsb-product":node(), "lsb-product-wrap":node(), "lsb-tf":node(), "lsb-tf-wrap":node(),
    "lsb-schema":node(), "lsb-schema-wrap":node(),
    "lsb-dates": { classList: { toggle() {} } },
    "lsb-start": { validity: { valid: true } },
    "lsb-end": { validity: { valid: true } },
    "lsb-intraday": { checked: false }, "lsb-intraday-wrap": { classList: { toggle() {} } }, "lsb-date-label": {},
    "lsb-range": { children: chips, querySelector: (selector) => chips[selector.includes("max") ? 1 : 0] },
    "lsb-go": {}, "lsb-folder": { value: "" },
    "lsb-info": {}, "lsb-plan": { classList: { toggle(_, hidden) { inputs["lsb-plan"].hidden = hidden; } } },
    "lsb-plan-copy": {}, "lsb-region": {value:""}, "lsb-event": {value:""},
  };
  const lsb = { source, range: "90d", meta: {candle_classes:["fx"], timeframes:["1h"]}, dataset: "fx", tf:"1h" };
  const ctx = runInNewContext(code + "\n({lsbDay, lsbApplyBounds, lsbApplyRange, lsbSupportsIntraday, lsbRequestBody, lsbDraftRowMatches, lsbEquivalentDataset, lsbFrames, lsbRaw, lsbAvailableProducts, lsbLegacyTickMarket, lsbRenderProduct})", {
    $: (id) => inputs[id], lsb, ChatImports: {safeFolder: () => true},
    document: {createElement: node}, Option: function(text,value) { this.textContent=text; this.value=value; },
  });
  return { ...ctx, lsb, inputs, dates: () => ["lsb-start", "lsb-end"].map((id) => inputs[id].value) };
}

test("90 days are both inclusive with UTC coverage across leap day", () => {
  const f = form();
  f.lsb.row = { first_tick: "2024-01-01T23:00:00-03:00", last_tick: "2024-03-31T20:30:00-07:00" };
  f.lsbApplyBounds(new Date("2024-04-05T12:00:00Z"));
  f.lsbApplyRange();
  assert.deepEqual(f.dates(), ["2024-01-03", "2024-04-01"]);
  f.lsb.range = "max";
  f.lsbApplyRange();
  assert.deepEqual(f.dates(), ["2024-01-02", "2024-04-01"]);
  assert.equal(f.lsbDay("2024-03-31T23:55:00"), "2024-03-31");
});

test("CME session timezone and product plan bound clamp the range", () => {
  const f = form("cme");
  f.lsb.product = "trades";
  f.lsb.row = { symbol: "ESZ6", last_tick: "2020-01-01" };
  f.lsb.meta.history = { trades: { earliest: "2026-11-15" } };
  f.lsbApplyBounds(new Date("2026-12-03T01:00:00Z"));
  f.lsbApplyRange();
  assert.deepEqual(f.dates(), ["2026-11-15", "2026-12-02"]);
  assert.equal(f.inputs["lsb-go"].disabled, false);
  f.inputs["lsb-start"].value = "2026-12-03";
  f.lsb.range = null;
  f.lsbApplyRange();
  assert.equal(f.inputs["lsb-go"].disabled, true);
});

test("CME contract statistics select daily records within both the contract and plan dates", () => {
  const f = form("cme");
  const dataset = "cme_statistics";
  Object.assign(f.lsb, {dataset, product:"statistics", products:["statistics"], range:"max",
    row:{symbol:"ZNM4", first:"2024-01-01", last:"2024-06-20"}});
  f.lsb.meta.dataset_info = {
    [dataset]: {kind:"reference", name:"CME daily statistics",
      products:[{id:"statistics", earliest:"2024-03-01", timeframes:[]}]},
  };
  f.lsbRenderProduct();
  f.lsbApplyBounds(new Date("2026-12-03T12:00:00Z"));
  f.lsbApplyRange();
  assert.equal(f.lsbSupportsIntraday(), false);
  assert.deepEqual(f.dates(), ["2024-03-01", "2024-06-20"]);
  assert.equal(f.inputs["lsb-plan"].hidden, true);
  assert.equal(f.inputs["lsb-go"].disabled, false);
  assert.match(f.inputs["lsb-info"].textContent, /open interest/);
  const body = f.lsbRequestBody();
  assert.deepEqual([body.source, body.dataset, body.product, body.symbol], ["cme", dataset, "statistics", "ZNM4"]);
});

test("single-directory exchange keys can select Tick and switch back to candles", () => {
  const f = form("nasdaq");
  Object.assign(f.lsb, {dataset:"nasdaq", product:"candles", products:["candles","trades","quotes"], row:{symbol:"AAPL"}});
  f.lsbApplyBounds(new Date("2026-12-03T12:00:00Z"));
  f.lsbRenderProduct();
  const chips = f.inputs["lsb-tf"];
  assert.deepEqual(chips.children.map(b => b.textContent), ["1h","Tick"]);
  chips.children.find(b => b.textContent === "Tick").onclick();
  assert.equal(f.lsbRequestBody().product, "trades");
  assert.equal(f.lsbRequestBody().timeframe, "tick");
  chips.children.find(b => b.textContent === "1h").onclick();
  assert.equal(f.lsbRequestBody().product, "candles");
  assert.equal(f.lsbRequestBody().timeframe, "1h");
});

test("unknown lower bound keeps 90 days available and disables Max", () => {
  const f = form();
  f.lsb.row = { symbol: "EUR/USD" };
  f.lsb.range = "max";
  f.lsbApplyBounds(new Date("2026-12-03T01:00:00Z"));
  f.lsbApplyRange();
  assert.deepEqual(f.dates(), ["2026-09-05", "2026-12-03"]);
  assert.equal(f.inputs["lsb-range"].children[1].disabled, true);
});

test("exchange UTC windows are end exclusive and respect the range limit", () => {
  const f = form("nasdaq");
  f.lsb.product = "orders";
  f.lsb.row = { symbol: "AAPL" };
  f.lsb.range = null;
  f.inputs["lsb-intraday"].checked = true;
  f.lsbApplyBounds(new Date("2026-12-03T01:00:00Z"));
  assert.equal(f.inputs["lsb-start"].type, "datetime-local");
  assert.equal(f.inputs["lsb-date-label"].textContent, "Time range (UTC)");
  f.inputs["lsb-start"].value = "2026-12-02T14:30";
  f.inputs["lsb-end"].value = "2026-12-02T14:30";
  f.lsbApplyRange();
  assert.equal(f.inputs["lsb-go"].disabled, true);
  f.inputs["lsb-end"].value = "2026-12-02T14:30:01";
  f.lsbApplyRange();
  assert.equal(f.inputs["lsb-go"].disabled, false);
  f.inputs["lsb-start"].value = "2015-12-02T14:30";
  f.lsbApplyRange();
  assert.equal(f.inputs["lsb-go"].disabled, true);
  assert.match(f.inputs["lsb-info"].textContent, /ten years/);
});

test("Global UTC windows use the candle coverage days without treating tick expiry as a time boundary", () => {
  const f = form();
  f.lsb.tf = "1h";
  f.lsb.row = { symbol: "EUR/USD", first_tick: "2026-12-01T14:00:00Z", last_tick: "2026-12-02T16:15:00Z" };
  f.lsb.range = null;
  f.inputs["lsb-intraday"].checked = true;
  assert.equal(f.lsbSupportsIntraday(), true);
  f.lsbApplyBounds(new Date("2026-12-03T01:00:00Z"));
  assert.equal(f.inputs["lsb-start"].min, "2026-12-01T00:00:00");
  assert.equal(f.inputs["lsb-end"].max, "2026-12-03T00:00:00");
  f.inputs["lsb-start"].value = "2026-12-02T14:00";
  f.inputs["lsb-end"].value = "2026-12-02T14:00:01";
  f.lsbApplyRange();
  assert.equal(f.inputs["lsb-go"].disabled, false);
  f.lsb.dataset = "bonds";
  f.inputs["lsb-intraday"].checked = false;
  f.lsb.draft = { intraday: true };
  assert.equal(f.lsbSupportsIntraday(), false);
  f.lsbApplyRange();
  assert.equal(f.inputs["lsb-go"].disabled, true);
  assert.match(f.inputs["lsb-info"].textContent, /uses whole dates/);
});

test("an OPRA schema with no complete UTC day defaults to its exact available seconds", () => {
  const f = form("databento");
  Object.assign(f.lsb, { dataset: "OPRA.PILLAR", product: "quotes", schema: "cbbo-1s",
    row: { symbol: "SPY   261218C00600000" } });
  f.lsb.meta.historical_schemas = { quotes: [
    { id: "cbbo-1s", start: "2026-11-27T14:30:00.000000001Z", end: "2026-11-27T18:00:00Z" },
  ] };
  f.lsbApplyBounds(new Date("2026-12-03T00:00:00Z"));
  f.lsbApplyRange();
  assert.equal(f.inputs["lsb-intraday"].checked, true);
  assert.deepEqual(f.dates(), ["2026-11-27T14:30:01", "2026-11-27T18:00:00"]);
  assert.equal(f.inputs["lsb-go"].disabled, false);
});


test("Global cutoff applies to modern markets, reference and legacy macro but never personal vendors", () => {
  const f = form();
  const now = new Date("2026-12-03T10:00:00Z");
  const market = "market:forex", macro = "macro:yield";
  Object.assign(f.lsb.meta, {
    plan_earliest:"2016-12-03", plan_history_years:10,
    dataset_info:{
      [market]:{kind:"market",products:[{id:"candles",timeframes:["1h"]},{id:"tick",timeframes:["tick"],earliest:"2021-02-03"}]},
      [macro]:{kind:"macro",products:[{id:"series",timeframes:[]}]},
    },
  });
  Object.assign(f.lsb,{dataset:market, product:"tick", products:["candles","tick"], tf:"tick",range:"max",
    row:{symbol:"USD_PLN",ticker:"USD/PLN",pair_id:"42",first_tick:"2015-01-01",last_tick:"2026-12-01"}});
  assert.ok(f.lsbDraftRowMatches(f.lsb.row,"usdpln"));
  assert.ok(f.lsbEquivalentDataset(market,"fx"));
  assert.deepEqual(Array.from(f.lsbRaw()),["tick"]);
  f.lsbApplyBounds(now);
  f.lsbApplyRange();
  assert.deepEqual(f.dates(),["2021-02-03","2026-12-01"]);
  assert.equal(f.lsbRequestBody().symbol,"USD_PLN");
  assert.equal(f.lsbRequestBody().pair_id,"42");
  assert.equal(f.lsbRequestBody().timeframe,"tick");
  assert.equal(f.inputs["lsb-plan"].hidden,false);
  assert.match(f.inputs["lsb-plan-copy"].textContent,/10 years, from 2016-12-03 UTC/);
  for (const dataset of [macro,"economic_calendar","economics"]) {
    Object.assign(f.lsb,{dataset,product:"series",range:"max"});
    f.lsbApplyBounds(now);
    assert.equal(f.inputs["lsb-start"].min,"2016-12-03");
    assert.equal(f.lsbSupportsIntraday(),false);
  }
  Object.assign(f.lsb,{source:"massive",dataset:"stocks",product:"candles"});
  f.lsbApplyBounds(now);
  f.lsbApplyRange();
  assert.equal(f.inputs["lsb-start"].min,"");
  assert.equal(f.inputs["lsb-plan"].hidden,true);
});

test("Polymarket fine resolution adjusts the preset and submits the exact outcome", () => {
  const f = form("polymarket");
  Object.assign(f.lsb,{dataset:"prediction_markets",product:"prices",tf:"1m",
    row:{symbol:"42:12345678901234567890",outcome:"Yes",question:"Will the fixture close?",status:"open",start:"2022-12-01"}});
  f.lsb.meta.timeframes = ["auto","1m","5m"];
  f.lsb.meta.history = {prices:{earliest:"2022-11-18"}};
  f.lsbApplyBounds(new Date("2026-12-03T10:00:00Z"));
  f.lsbApplyRange();
  assert.deepEqual(f.dates(),["2026-11-27","2026-12-03"]);
  assert.equal(f.inputs["lsb-range"].children[0].textContent,"7 days");
  assert.equal(f.inputs["lsb-plan"].hidden,true);
  assert.match(f.inputs["lsb-info"].textContent,/Yes · Will the fixture close/);
  assert.doesNotMatch(f.inputs["lsb-info"].textContent,/12345678901234567890/);
  assert.equal(f.lsbRequestBody().symbol,f.lsb.row.symbol);
  assert.equal(f.lsbRequestBody().timeframe,"1m");
});

test("Tick appears alongside bars only when raw ticks or quotes are offered and switches data type", () => {
  const f = form();
  const dataset = "market:forex";
  f.lsb.meta.dataset_info = {
    [dataset]: {kind:"market", products:[
      {id:"candles",name:"Candles",timeframes:["1m","1h"]},
      {id:"quotes",name:"Quotes",timeframes:["tick"]},
    ]},
  };
  Object.assign(f.lsb,{dataset,product:"candles",products:["candles","quotes"],
    row:{symbol:"USD_PLN",ticker:"USD/PLN",pair_id:"42"}});
  f.lsbRenderProduct();
  const buttons = () => f.inputs["lsb-tf"].children;
  assert.deepEqual(buttons().map(n=>n.textContent), ["1m","1h","Tick"]);
  buttons().find(n=>n.textContent==="Tick").onclick();
  assert.equal(f.lsbRequestBody().product,"quotes");
  assert.equal(f.lsbRequestBody().timeframe,"tick");
  buttons().find(n=>n.textContent==="1m").onclick();
  assert.equal(f.lsbRequestBody().product,"candles");
  assert.equal(f.lsbRequestBody().timeframe,"1m");
  f.lsb.products = f.lsbAvailableProducts({availability:{quotes:{available:false},candles:{available:null}}});
  assert.deepEqual(Array.from(f.lsb.products), ["candles"]);
  f.lsbRenderProduct();
  assert.deepEqual(buttons().map(n=>n.textContent), ["1m","1h"]);
});

test("Legacy candles offer a neutral raw tick directory hint only for a matching market", () => {
  const f = form();
  Object.assign(f.lsb,{dataset:"crypto",row:{symbol:"DOGE/USD"}});
  f.lsb.meta.candle_classes = ["crypto"];
  f.lsb.meta.dataset_info = {"market:crypto":{name:"Crypto",kind:"market",products:[{id:"tick"}]}};
  assert.equal(f.lsbLegacyTickMarket(),"Crypto");
  f.lsbApplyBounds(new Date("2026-12-03T10:00:00Z"));
  f.lsbApplyRange();
  assert.match(f.inputs["lsb-info"].textContent,/eligible raw tick pairs.*check the exact pair/);
  assert.doesNotMatch(f.inputs["lsb-info"].textContent,/DOGEUSDT/);
  f.lsb.meta.dataset_info["market:crypto"].products = [{id:"candles"}];
  assert.equal(f.lsbLegacyTickMarket(),"");
});
