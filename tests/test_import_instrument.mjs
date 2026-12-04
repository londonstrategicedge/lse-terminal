import assert from "node:assert/strict";
import fs from "node:fs";
import {createRequire} from "node:module";
import {test} from "node:test";
const require = createRequire(import.meta.url);
const kit = require("../lse_terminal/ui/static/import-instrument.js");
const flag = code => new URL(`../lse_terminal/ui/static/assets/markets/flags/${code}.png`, import.meta.url);
const describe = (symbol, source, dataset, extra = {}, opts = {}) =>
  kit.describe({symbol, ...extra}, {source, dataset, ...opts});

test("index and regional display never change raw directory symbols", () => {
  const raw = {symbol:"NDX.IDX",name:"US Tech 100"};
  const result = kit.describe(raw, {source:"lse",dataset:"index"});
  assert.equal(result.ticker,"NDX");
  assert.equal(raw.symbol,"NDX.IDX");
  assert.equal(describe("RY.CA","lse","stocks").ticker,"RY");
  assert.equal(describe("RY.CA","massive","stocks",{ticker:"RY"}).ticker,"RY.CA");
  assert.equal(describe("BRK.B","lse","stocks").ticker,"BRK.B");
});

test("verified art is preferred with offline flags for both known currencies", () => {
  const photo = {dark:"/real-dark.webp",light:"/real-light.webp"};
  const result = describe("SGD/JPY","lse","fx",{photo},{dark:true});
  assert.equal(result.logo,photo.dark);
  assert.deepEqual(result.flags,["sg","jp"]);
  for (const code of result.flags) assert.ok(fs.existsSync(flag(code)));
  const html = kit.iconHtml(result, String);
  assert.match(html,/sg\.png/);
  assert.match(html,/real-dark\.webp/);
  assert.deepEqual(describe("LTC/JPY","lse","crypto").flags,[]);
  assert.deepEqual(describe("XAU/USD","lse","fx").flags,[]);
  assert.deepEqual(describe("USD/XOF","lse","fx").flags,[]);
});

test("venue art resolves in its own namespace and stock photos stay exact", () => {
  const seen = [];
  const logo = (inst, map, dark, useLse, allowLookup) => {
    seen.push(inst.symbol);
    return inst.symbol === "CME:MESZ6" ? "/assets/markets/underlyings/sp-500.svg" : "";
  };
  assert.match(describe("MESZ6","cme","cme",{},{logo}).logo,/sp-500/);
  assert.deepEqual(seen,["CME:MESZ6"]);
  assert.equal(describe("MESZ6","massive","futures",{},{logo}).logo,"");
  assert.equal(describe("AAPL","nasdaq","nasdaq").logo,"/api/logos/listing?market=nasdaq&theme=light&symbol=AAPL");
  assert.equal(describe("AAPL","databento","XNAS.ITCH").logo,"");
});

test("regional series use proven flags and otherwise retain a neutral designation", () => {
  assert.deepEqual(describe("CPI","lse","economics",{region:"South Africa"}).flags,["za"]);
  assert.equal(describe("US10Y","lse","bonds").designation,"Bond series");
  assert.equal(describe("USD","lse","economics",{region:"World"}).mark,"ECO");
  assert.deepEqual(describe("DGS10","lse","bonds").flags,[]);
});

test("v3 FX and index show their display tickers and regional art lookup never crosses to a US symbol", () => {
  const seen = [];
  const logo=(row, map)=>{seen.push([row.symbol, map]);return "";};
  const forex = describe("AUD_HKD","lse","forex",{},{logo});
  assert.equal(forex.ticker,"AUD/HKD");
  assert.deepEqual(forex.flags,["au","hk"]);
  assert.equal(describe("NDX","lse","indices",{},{logo}).ticker,"NDX");
  const outdated = {"ABX.CA":{light:"/old-company"},ABX:{light:"/other-company"}};
  assert.equal(describe("ABX","lse","ca_stocks",{},{logo,logos:outdated}).ticker,"ABX");
  assert.deepEqual(seen, [["AUD/HKD",{}],["NDX.IDX",{}],["ABX.CA",{}],["ABX.CA",{}]]);
});
