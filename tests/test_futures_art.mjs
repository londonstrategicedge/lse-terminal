import assert from "node:assert/strict";
import {existsSync, readFileSync} from "node:fs";
import vm from "node:vm";
import test from "node:test";

const ui = new URL("../lse_terminal/ui/static/", import.meta.url);
const source = readFileSync(new URL("app.js", ui), "utf8");
const resolver = vm.runInNewContext(
  source.slice(source.indexOf("const LSE_SAVED_SYMBOLS"), source.indexOf("function catalogInstrument")) +
  source.slice(source.indexOf("const LSE_UNDERLYING_ART"), source.indexOf("/* One sidebar row")) +
  "({instrumentLogo, art: LSE_UNDERLYING_ART});"
);
const logo = (symbol, category = "Futures", lse = true) =>
  resolver.instrumentLogo({symbol, category}, {}, false, lse);

test("futures share their underlying art across venues, sizes and saved spellings where appropriate", () => {
  for (const [ordinary, micro, index] of [
    ["NASDAQ100.F", "MICRONASDAQ100.F", "NDX.IDX"],
    ["SP500.F", "MICROSP500.F", "SPX.IDX"],
  ]) {
    assert.ok(logo(ordinary));
    assert.equal(logo(ordinary), logo(micro));
    assert.equal(logo(ordinary), logo(index, "Indices"));
  }
  assert.equal(logo("GC.F"), logo("GOLD.F"));
  assert.equal(logo("GOLD"), logo("GOLD.F"));
  assert.notEqual(logo("GOLD", "Stocks"), logo("GOLD.F"));
  assert.notEqual(logo("DOW", "Stocks"), logo("DOW.F"));
  assert.equal(logo("GOLD.F", "Futures", false), "");
  assert.equal(logo("CME:GCZ6"), logo("GOLD.F"));
  assert.equal(logo("CME:MGCQ27"), logo("GOLD.F"));
  assert.equal(logo("CME:1OZG7"), logo("GOLD.F"));
  assert.equal(logo("CME:MNQH2027"), logo("NASDAQ100.F"));
  assert.notEqual(logo("CME:ESZ6"), logo("CME:ZNZ6"));
  for (const composite of ["CME:ZZZZH7", "CME:GCZ6-GCG7", "CME:GCZ6 C5000"]) {
    assert.equal(logo(composite), "/assets/markets/cme-globe.svg");
  }
  const noLookup = (symbol, photo) => resolver.instrumentLogo({symbol, category:"Stocks", photo}, {}, true, true, false);
  assert.equal(noLookup("UNKNOWN"), "");
  assert.equal(noLookup("NASDAQ:UNKNOWN"), "");
  assert.equal(noLookup("TSM", {dark:"/assets/known.webp"}), "/assets/known.webp");
  for (const file of new Set(resolver.art.values())) {
    assert.ok(existsSync(new URL("assets/markets/underlyings/" + file, ui)), file);
  }
});
