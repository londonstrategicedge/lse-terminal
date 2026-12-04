const {test} = require("node:test");
const assert = require("node:assert/strict");
const controls = require("../lse_terminal/ui/static/chart-controls.js");
const search = require("../lse_terminal/ui/static/market-search.js");
test("clear request handles a multi-part request without turning questions or exceptions into clears", () => {
  const all = {op:"remove",all:true};
  assert.deepEqual(controls.parse("Remove all the indicators from my screen. I don't like them"),all);
  assert.deepEqual(controls.parse("Could you clear every indicator on my chart?"),all);
  for (const q of ["How can I remove all indicators?", "Don't remove all indicators",
    "Explain 'remove all indicators'", "If I remove all the indicators what happens?",
    "Remove all indicators and then buy gold", "Delete my saved indicator file"]) assert.equal(controls.parse(q),null);
  assert.deepEqual(controls.parse("Remove all indicators except RSI"),{op:"keep",targets:["RSI"]});
});
test("native MA lines, active formulas and Pine titles resolve independently", () => {
  const cfg = {movingAverages:{enabled:true,lines:[{type:"EMA",period:20},{type:"SMA",period:50}]},
    rsi:{enabled:true},customIndicators:[{enabled:true,id:"vol",name:"Volume spread"}]};
  const rows = [...controls.nativeRows(cfg),{id:"study:liq",name:"pine_liq",title:"Liquidity zones"},{id:"study:r",title:"RSI",kind:"Pine"}];
  assert.equal(controls.resolve(controls.parse("Remove liquidity",rows),rows)[0].id,"study:liq");
  assert.deepEqual(controls.parse("Remove liquidity and built-in RSI",rows).targets,["liquidity","built-in RSI"]);
  assert.equal(controls.resolve({op:"remove",targets:["built-in RSI"]},rows)[0].id,"native:rsi");
  assert.throws(()=>controls.resolve({op:"remove",targets:["RSI"]},rows),/Which one/);
  const keep = controls.without(cfg,new Set(["ma:0","custom:vol"]));
  assert.deepEqual(controls.nativeRows(keep).map(r=>r.title),["SMA 50","RSI"]);
  assert.equal(cfg.movingAverages.lines.length,2);
  assert.equal(controls.proposal('~~~js\nremove all\n~~~'),null);
});
test("ticker, company and listing aliases rank distinctly without losing dual listings", () => {
  const rows = [{symbol:"VOD.UK",name:"Vodafone Group",listing_market:"uk_stocks"},
    {symbol:"VOD",name:"Vodafone ADR",listing_market:"us_stocks"},
    {symbol:"ASML.EU",name:"ASML Holding",listing_market:"eu_stocks"}];
  assert.deepEqual(search.results([...rows,rows[0]]," VOD ").map(i=>i.symbol),["VOD","VOD.UK"]);
  assert.deepEqual(search.results(rows,"Vodafóne united kingdom").map(i=>i.symbol),["VOD.UK"]);
  assert.deepEqual(search.results(rows,"asml.eu").map(i=>i.symbol),["ASML.EU"]);
  assert.deepEqual(search.results(rows,"no matches"),[]);
});
