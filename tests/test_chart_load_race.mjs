import fs from 'node:fs';
import vm from 'node:vm';
import assert from 'node:assert/strict';

const source = fs.readFileSync(new URL('../lse_terminal/ui/static/app.js', import.meta.url), 'utf8');
const begin = source.indexOf('function isPersonalChart(');
const end = source.indexOf('\n}', source.indexOf('async function loadChart(')) + 2;
let releaseError;
const delayed = new Promise(resolve => { releaseError = resolve; });
let fetched = 0;
const storage = new Map();
const context = {
  state: {
    lseConfigured: true, provider: 'lse', symbol: '0001.HK', timeframe: '1h',
    instruments: [{symbol: 'EUR/USD'}], watchlists: {lse: ['0001.HK']}, candleData: []
  },
  exchangeBooks: {split: () => null},
  GLOBAL_CHART_KEY: 'global-chart-main',
  localStorage: {setItem: (key, value) => storage.set(key, value)},
  AbortController, setTimeout, clearTimeout, Date,
  TF_SECONDS: {'1h': 3600},
  chartNoteState: {kind: ''},
  $: () => null, chartNote(kind, detail) {
    context.chartNoteState.kind = kind;
    context.chartNoteState.detail = detail;
  },
  chartFailReason: String,
  updateWindowTitle() {}, status() {}, indicatorQuery: () => '', pushToChart() {},
  recoverUnavailableSymbol() { context.recovered = true; return false; },
  async fetch() {
    fetched++;
    return fetched === 1
      ? {ok: false, status: 502, json: () => delayed}
      : {ok: true, json: async () => ({candles: [[100, 1, 2, 1, 2, 0]]})};
  }
};
vm.createContext(context);
vm.runInContext(source.slice(begin, end), context);
const old = context.loadChart();
await new Promise(resolve => setTimeout(resolve, 0));
context.state.symbol = 'BTC/USD';
await context.loadChart();
releaseError({detail: 'candles failed: [404] has no candle data'});
await old;
assert.equal(context.state.symbol, 'BTC/USD');
assert.equal(context.state.lastBar.close, 2);
assert.equal(context.recovered, undefined);
assert.deepEqual(JSON.parse(storage.get('global-chart-main')), {symbol: 'BTC/USD', interval: '1h'});

const before = fetched;
await context.loadChart({key: 'lse|BTC/USD|1h', indicators: '',
  response: {ok: true, json: async () => ({candles: [[100, 2, 3, 2, 3, 0]]})}});
assert.equal(fetched, before);
assert.equal(context.state.lastBar.close, 3);
await context.loadChart({key: 'lse|STALE|1h', indicators: '',
  response: {ok: true, json: async () => ({candles: []})}});
assert.equal(fetched, before + 1);
assert.equal(context.state.lastBar.close, 2);

context.state.provider = 'databento';
context.state.symbol = 'XNAS.ITCH:AAOZ';
let releaseHistory;
context.fetch = () => new Promise(resolve => { releaseHistory = resolve; });
const history = context.loadChart();
assert.equal(context.chartNoteState.kind, 'loading');
context.applyPersonalTrade({price: 5, volume: 2}, 3720000);
context.applyPersonalTrade({price: 4, volume: 3}, 3721000);
assert.equal(context.chartNoteState.kind, '');
assert.equal(context.state.candleData.length, 1);
assert.equal(context.state.lastBar.volume, 5);
releaseHistory({ok: true, json: async () => ({candles: [[0, 1, 3, 1, 3, 4], [3600, 3, 3, 3, 3, 6]]})});
await history;
assert.equal(context.state.candleData.length, 2);
assert.equal(context.state.lastBar.open, 3);
assert.equal(context.state.lastBar.high, 5);
assert.equal(context.state.lastBar.close, 4);
assert.equal(context.state.lastBar.volume, 6);

context.state.symbol = 'XNAS.ITCH:EMPTY';
context.fetch = async () => ({ok: true, json: async () => ({candles: []})});
await context.loadChart();
assert.equal(context.chartNoteState.kind, 'empty');
context.applyPersonalTrade({price: 12.25}, 3725000);
assert.equal(context.state.lastBar.close, 12.25);
assert.equal(context.chartNoteState.kind, '');

context.fetch = async () => ({ok: false, status: 403, json: async () => ({detail: 'No history entitlement'})});
await context.loadChart();
assert.equal(context.state.lastBar.close, 12.25);
assert.match(context.state.personalChart.detail, /No history entitlement/);

context.state.symbol = 'XNAS.ITCH:BAD';
context.fetch = async () => ({ok: true, json: async () => { throw Error('Bad JSON'); }});
await context.loadChart();
assert.equal(context.state.candleData.length, 0);
assert.equal(context.chartNoteState.kind, 'fail');
assert.match(context.chartNoteState.detail, /unreadable history response/);

let retired;
context.fetch = (_url, {signal}) => new Promise((_resolve, reject) => {
  retired = signal;
  signal.addEventListener('abort', () => reject(new DOMException('Stopped', 'AbortError')));
});
const obsolete = context.loadChart();
context.state.symbol = 'XNAS.ITCH:NEXT';
context.fetch = async () => ({ok: true, json: async () => ({candles: [[0, 7, 7, 7, 7, 0]]})});
await context.loadChart();
await obsolete;
assert.equal(retired.aborted, true);
assert.equal(context.state.lastBar.close, 7);
assert.equal(context.chartNoteState.kind, '');
console.log('Personal live-first, empty, denied, malformed and cancelled history paths verified.');
