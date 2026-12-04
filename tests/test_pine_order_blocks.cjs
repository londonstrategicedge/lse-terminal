const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const worker = require('../lse_terminal/ui/static/pine/pine-worker.js');
const chartsFile = require.resolve('../lse_terminal/ui/static/chat-charts.js');
const charts = require(chartsFile);
const study = fs.readFileSync(require.resolve('../lse_terminal/indicators/pine/order_blocks.pine'), 'utf8');

// The shipping engine is a classic browser worker script with a global PineTSLib.
const realm = vm.createContext({console, URL, Intl, setTimeout, clearTimeout, performance, TextEncoder, TextDecoder, structuredClone});
vm.runInContext(fs.readFileSync(require.resolve('../lse_terminal/ui/static/pine/pinets.min.browser.js'), 'utf8'), realm);
worker._setEngine(realm.PineTSLib);

const neutral = Array.from({length:12}, () => [100, 101, 99, 100]);
const bars = neutral.concat([
  [100, 101, 96, 97], [98, 105, 97, 104], [104, 105, 101, 103],
  [103, 104, 91, 92], [92, 93, 89, 91], [91, 111, 90, 110], [111, 112, 109, 111],
]);
const symbol = 'CME:NQZ6';
function chartBars(rows) {
  return rows.map(([open, high, low, close], i) => ({time:1700000000 + 3600*i, open, high, low, close, volume:100}));
}
async function run(source, candles) {
  const {result} = await worker.run({
    source, barMs:3600000, symbol:{ticker:'NQZ6', tickerid:symbol, mintick:0.25},
    t:candles.map(b => b.time*1000), o:candles.map(b => b.open), h:candles.map(b => b.high),
    l:candles.map(b => b.low), c:candles.map(b => b.close), v:candles.map(b => b.volume),
  });
  return result;
}
function geometry(result) {
  return result.boxes.map(b => [b.left, b.top, b.right, b.bottom, b.border_color]);
}

test('confirmed breakouts use the last opposite candle and stop at the first close beyond the zone', async () => {
  assert.doesNotThrow(() => charts.validatePine(study));
  const through = async index => geometry(await run(study, chartBars(bars.slice(0, index+1))));
  assert.deepEqual(await through(12), []);
  assert.deepEqual(await through(13), [[12, 101, 13, 96, '#159C89']]);
  assert.deepEqual(await through(16), [[12, 101, 15, 96, '#159C89'], [13, 105, 16, 97, '#CD5469']]);
  assert.deepEqual(await through(18), [
    [12, 101, 15, 96, '#159C89'], [13, 105, 17, 97, '#CD5469'], [16, 93, 18, 89, '#159C89'],
  ]);
  const wickOnly = bars.slice(0, 13).concat([[98, 108, 96, 100]]);
  assert.deepEqual(geometry(await run(study, chartBars(wickOnly))), []);
});

test('a forming breakout bar remains quiet until its real close time', async () => {
  const candles = chartBars(bars.slice(0, 14));
  const lastOpen = Math.floor(Date.now()/1000);
  candles.forEach((b, i) => { b.time = lastOpen - (candles.length-1-i)*3600; });
  assert.deepEqual(geometry(await run(study, candles)), []);
  for (const bar of candles) bar.time -= 3601;
  assert.deepEqual(geometry(await run(study, candles)), [[12, 101, 13, 96, '#159C89']]);
});

test('the study deletes the oldest boxes once its six-zone limit is reached', async () => {
  const alternating = bars.slice(0, 13);
  for (let i=0; i<18; i++) {
    const open = alternating.at(-1)[3];
    const close = i%2 === 0 ? 111+i : 90-i;
    alternating.push([open, Math.max(open,close)+0.25, Math.min(open,close)-0.25, close]);
  }
  const result = await run(study, chartBars(alternating));
  assert.deepEqual(result.boxes.map(b => b.left), [24, 25, 26, 27, 28, 29]);
  assert.deepEqual(result.boxes.map(b => b.right), [26, 27, 28, 29, 30, 30]);
});

test('typed Pine arrays support both declaration styles and preserve history-offset validation', async () => {
  const generic = study.replace('box[] zones = array.new_box()', 'array<box> zones = array.new<box>()')
    .replace('int[] directions = array.new_int()', 'array<int> directions = array.new<int>()');
  charts.validatePine(generic);
  const candles = chartBars(bars);
  assert.deepEqual(geometry(await run(study, candles)), geometry(await run(generic, candles)));
  assert.throws(() => charts.validatePine(study.replace('high[1]', 'high[]')), /numeric bar offset/);
  assert.throws(() => charts.validatePine(study.replace('high[1]', 'high["period"]')), /numeric bar offset/);
  assert.throws(() => charts.validatePine(generic.replace('array<box>', 'array<other>')), /supported Pine array type/);
  assert.throws(() => charts.validatePine(study.replace('array.get(', 'array.unlisted(')), /Unsupported Pine name/);
});

function terminal(rows) {
  const state = {provider:'lse', lseConfigured:true, providers:[{name:'lse'}], instruments:[{symbol}], symbol,
    candleKey:'lse|'+symbol+'|1h', candleData:chartBars(rows), activeIndicators:[],
    indicatorSpecs:[{bundled:true, name:'pine_order_blocks', source:study}]};
  const stored = [];
  const ui = {module:{exports:{}}, state, window:{}, tfOffered:() => ['1h'],
    pineRunInPage:async (source,candles) => ({ok:true, result:await run(source,candles)}),
    fetch:async (path, init) => {
      assert.equal(path,'/api/ai/chart-indicators');
      stored.push(...JSON.parse(init.body).scripts);
      return {ok:true, json:async () => ({items:[{name:'saved_order_blocks'}]})};
    },
    $:id => ({classList:{contains:name => id==='rail-markets' && name==='active', add:() => {}}}),
    refreshSpecs:async () => {}, renderTimeframes:() => {}, renderActiveIndicators:() => {},
    renderIndicatorList:() => {}, pushToChart:() => {}, saveShellState:() => {},
    currentLayoutRow:() => ({layout_data:{}})};
  vm.runInNewContext(fs.readFileSync(chartsFile,'utf8'), ui);
  return {stored, state, open:(scripts, checkOnly) => ui.module.exports.open(
    {target:{}, scripts}, {source:'lse', symbol, timeframe:'1h'}, undefined, null, null, undefined, checkOnly)};
}

test('preview and apply install a verified conditional study through a quiet market', async () => {
  const chart = terminal(neutral);
  const checked = await chart.open([study], true);
  assert.equal(checked.quiet, true);
  assert.deepEqual(chart.stored, []);
  const applied = await chart.open([study], false);
  assert.equal(applied.quiet, true);
  assert.deepEqual(chart.stored, [study]);
  assert.equal(chart.state.activeIndicators[0].name, 'saved_order_blocks');
  const visible = '//@version=6\nindicator("Price")\nplot(close)';
  assert.equal((await chart.open([study, visible], true)).quiet, false);
  chart.state.candleData = chartBars(bars);
  assert.equal((await chart.open([study], true)).quiet, false);
  assert.equal((await chart.open([], true)).quiet, false);
});

test('a matching title alone cannot pass an invisible or malformed study', async () => {
  const chart = terminal(neutral);
  const empty = '//@version=6\nindicator("Order blocks", overlay=true)\nplot(float(na))';
  await assert.rejects(chart.open([empty], false), error => error.pineDiagnostic && /no visible values/.test(error.message));
  assert.throws(() => charts.checkDrawing({series:[], lines:[], boxes:[{left:0, right:5, top:NaN, bottom:96}]},
    'Order blocks', true), /undefined coordinates/);
  assert.deepEqual(chart.stored, []);
});
