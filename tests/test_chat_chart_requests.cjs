const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const requests = require("../lse_terminal/ui/static/chat-chart-requests.js");
const bookSource = fs.readFileSync(require.resolve("../lse_terminal/ui/static/exchange-book.js"), "utf8");
const prompt = "go to a cme chart with level 3 dataand ode me orderblocks on my screen";

test("the reported request chooses the standard Pine study, CME chart, and Level 3 book", () => {
  assert.deepEqual(requests.parse(prompt, "auto"), {
    orderBlocks:true, standard:true, navigationOnly:false, venue:"cme", symbol:"", level:3
  });
  for (const text of ["add order blocks", "plot an order-block indicator on my chart", "orderblocks"]) {
    assert.equal(requests.parse(text).standard, true, text);
    assert.equal(requests.parse(text).venue, "", text);
  }
  assert.equal(requests.parse("show order blocks on CME:NQZ6.").symbol, "NQZ6");
  assert.equal(requests.parse("go to a CME ES chart with level 3").symbol, "ES");
  assert.equal(requests.parse("go to a CME chart with level 3").navigationOnly, true);
});

test("custom rules, languages, and extra studies retain a full model turn", () => {
  for (const text of [
    "Go to a CME chart with Level 3 and plot order blocks in Python",
    "Go to a CME chart and plot order blocks after a 40-bar breakout",
    "Go to a CME chart and plot order blocks without wicks",
    "Go to a CME chart and build order blocks using live Level 3",
    "Go to a CME chart and plot order blocks and an EMA",
    "Go to a CME chart and code an indicator"
  ]) {
    const action = requests.parse(text);
    assert.equal(action.venue, "cme", text);
    assert.equal(action.standard, false, text);
    assert.equal(action.navigationOnly, false, text);
  }
});

test("discussion, deletion, and non-chart tasks leave the chart alone", () => {
  for (const text of ["How do I plot order blocks on CME?", "Can you explain how to plot orderblocks on CME?",
    "Do not go to a CME chart", "Remove my order blocks", "What is an order block?", "Show me an order map"]) {
    assert.equal(requests.parse(text), null, text);
  }
  assert.equal(requests.parse(prompt, "backtest"), null);
});

// Run the native chart selector against the terminal's candle, entitlement and symbol interfaces.
function market({saved, levels = [1,2], beforeCandles, missing = [], provider = "lse"} = {}) {
  const state = {provider, symbol:"EUR/USD", candleData:[], timeframe:"1h", lseConfigured:true, providers:[{name:"lse"}]};
  const logs = {calls:[], opens:[]}, rail = {id:"rail-markets",classList:{contains:name => name === "active"}};
  const document = {querySelector:() => rail, getElementById:id => id === "rail-markets" ? rail : {classList:{contains:() => false}}};
  const contracts = [{symbol:"NQZ6", root:"NQ"}, {symbol:"ESZ6", root:"ES"}];
  const response = body => new Response(JSON.stringify(body), {headers:{"Content-Type":"application/json"}});
  async function fetch(path) {
    const url = new URL(path, "http://test.local");
    logs.calls.push(url.pathname + url.search);
    if (url.pathname === "/api/depth/access") return response({markets:{cme:{levels}}});
    if (url.pathname === "/api/depth/cme/symbols") return response({items:contracts});
    assert.equal(url.pathname, "/api/candles");
    if (beforeCandles) await beforeCandles(state);
    return response({candles:missing.includes(url.searchParams.get("symbol")) ? [] : [[1,10,12,9,11,2]]});
  }
  async function setSymbol(symbol, verified, prepared) {
    assert.equal(verified, true);
    state.symbol = symbol;
    state.candleKey = prepared.key;
    state.candleData = (await prepared.response.json()).candles;
    logs.opens.push(symbol);
  }
  const sandbox = {state, document, window:{}, URLSearchParams, fetch, tfOffered:() => ["1h"], activeGridSymbol:() => null,
    indicatorQuery:() => "", personalMarkets:{selection:() => null,isPinned:() => false,followChart(){}}, setSymbol,
    switchProvider:(next, handoff) => { state.provider = next; return setSymbol(handoff.symbol, true, handoff.item); },
    localStorage:{getItem:() => JSON.stringify({symbol:saved})}};
  const exchange = vm.runInNewContext(bookSource + "\nexchangeBooks", sandbox);
  return {state, logs, open:(text=prompt) => exchange.openChartRequest(requests.parse(text), () => true)};
}

test("EUR/USD selects a verified CME chart, preserving chart work when depth entitlement is lower", async () => {
  const screen = market();
  const result = await screen.open();
  assert.equal(result.symbol, "CME:NQZ6");
  assert.equal(result.level, 0);
  assert.match(result.book, /Level 3 requires additional access/);
  assert.deepEqual(screen.logs.opens, ["CME:NQZ6"]);
  assert.equal(screen.logs.calls.filter(url => url.startsWith("/api/candles")).length, 1);
});

test("last usable contract wins; stale candles fall back to a current volume leader", async () => {
  let screen = market({saved:"CME:ESZ6"});
  assert.equal((await screen.open()).symbol, "CME:ESZ6");
  assert.ok(!screen.logs.calls.some(url => url.includes("leaders")));
  screen = market({saved:"CME:ESU6", missing:["CME:ESU6"]});
  assert.equal((await screen.open()).symbol, "CME:NQZ6");
  assert.deepEqual(screen.logs.opens, ["CME:NQZ6"]);
  screen = market({saved:"CME:ESU6"});
  assert.equal((await screen.open()).symbol, "CME:NQZ6");
  assert.ok(!screen.logs.calls.some(url => url.includes("symbol=CME%3AESU6")));
  screen = market({saved:"CME:ESZ6", missing:["CME:ESZ6"]});
  assert.equal((await screen.open()).symbol, "CME:NQZ6");
  assert.deepEqual(screen.logs.opens, ["CME:NQZ6"]);
});

test("explicit contracts and roots select only their requested instrument across sources", async () => {
  const screen = market({provider:"userdata", saved:"CME:NQZ6"});
  assert.equal((await screen.open("go to a CME:ES chart and plot order blocks")).symbol, "CME:ESZ6");
  assert.equal(screen.state.provider, "lse");
  const missing = market();
  await assert.rejects(missing.open("go to a CME:ABCZ6 chart and plot order blocks"), /ABCZ6.*directory/);
  assert.deepEqual(missing.logs.opens, []);
});

test("permission denial and navigation during a candle read cannot replace the user's chart", async () => {
  const noAccess = market({levels:[]});
  await assert.rejects(noAccess.open(), /needs CME chart data/);
  assert.deepEqual(noAccess.logs.opens, []);
  const navigated = market({beforeCandles:state => { state.symbol = "GBP/USD"; }});
  assert.equal(await navigated.open(), undefined);
  assert.deepEqual(navigated.logs.opens, []);
  const accountChanged = market({beforeCandles:state => { state.lseConnectionRevision = 2; }});
  assert.equal(await accountChanged.open(), undefined);
  assert.deepEqual(accountChanged.logs.opens, []);
});
