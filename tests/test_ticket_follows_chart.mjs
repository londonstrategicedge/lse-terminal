// The ticket resolves the chart symbol against its own venue and preserves an explicit pin.
import fs from 'node:fs';
import vm from 'node:vm';
import assert from 'node:assert/strict';
import test from 'node:test';

const src = fs.readFileSync(new URL('../lse_terminal/ui/static/app.js', import.meta.url), 'utf8');

function fn(name) {
  const start = src.indexOf('function ' + name + '(');
  assert.ok(start >= 0, 'app.js has no function ' + name);
  const end = src.indexOf('\n}\n', start);
  assert.ok(end > start, 'no end found for ' + name);
  return src.slice(start, end + 2);
}
function block(startsWith, endsWith) {
  const start = src.indexOf('\n' + startsWith);
  assert.ok(start >= 0, 'app.js has no ' + startsWith);
  const end = src.indexOf(endsWith, start);
  assert.ok(end > start, 'no end found for ' + startsWith);
  return src.slice(start + 1, end + endsWith.length);
}

const CODE = [
  block('const LSE_SAVED_SYMBOLS', '});'),
  block('const TPB_SUFFIX_TWINS', ';'),
  block('const TPB_FOLLOW_KEY', ';'),
  block('const TPB_PINNED_KEY', ';'),
  block('const TPB_CLASSES', ']]);'),
  ...['tpbBare', 'tpbVenueOption', 'tpbFollows', 'tpbSetFollow', 'tpbSyncFollowButton', 'tpbRememberPinned',
    'tpbPinnedFor', 'tpbFollowChart', 'tpxSyncInstrumentContext', 'tpxNoBrokerInstrument', 'tpxChartApart',
    'tpbClassName', 'tpbClassRank', 'tpbSearch'].map(fn),
].join('\n');

// A ticket on `venue` whose list is `symbols`, showing `order`, under a chart of `chart`.
function ticket({ symbols, order, chart, store = {}, venue = 'lse-sim' }) {
  const el = (extra = {}) => ({ hidden: false, textContent: '', title: '', attrs: {},
    classes: new Set(), setAttribute(k, v) { this.attrs[k] = v; },
    classList: { toggle() {}, contains: () => false }, ...extra });
  const bsym = el({ value: order, options: symbols.map((value) => ({ value })) });
  const els = { 'tpx-bsym': bsym, 'tpx-follow': el({ checked: null }), 'tpx-follow-wrap': el(), 'tpx-instrument-context': el(),
    'trade-panel': el(), 'ai-rail': el() };
  const changed = [];
  const box = { $: (id) => els[id] || null, changed,
    tpb: { broker: venue, catalogBroker: venue, follow: null },
    state: { symbol: chart, provider: 'lse' },
    localStorage: { getItem: (k) => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v); },
      removeItem: (k) => { delete store[k]; } },
    tpbViaConnector: () => venue !== 'lse-hosted',
    tpxVisible: () => true, activeGridSymbol: () => null,
    tpbSpec: () => ({ symbol: bsym.value }) };
  box.tpbInstrumentChanged = () => { changed.push(bsym.value); box.tpbRememberPinned(); box.tpxSyncInstrumentContext(); };
  vm.createContext(box);
  vm.runInContext(CODE, box);
  const pick = (symbol) => { box.state.symbol = symbol; box.tpbFollowChart(symbol); };
  return { box, bsym, store, changed, pick, note: () => (els['tpx-instrument-context'].hidden ? '' : els['tpx-instrument-context'].textContent),
    button: els['tpx-follow'] };
}

const DEMO = ['0001.HK', 'AAPL', 'EUR/USD', 'NQ.F', 'RY.TO', 'SHEL', 'SHEL.L'];

test('a London share on the chart moves the ticket to the venue\'s own spelling', () => {
  const t = ticket({ symbols: DEMO, order: 'EUR/USD', chart: 'EUR/USD' });
  t.pick('SHEL.UK');
  assert.equal(t.bsym.value, 'SHEL.L');          // not SHEL, the US line
  assert.deepEqual(t.changed, ['SHEL.L']);
  assert.equal(t.note(), '');                    // the same instrument: nothing to say
});

test('Toronto, the saved futures spelling and a plain pair are found too', () => {
  const t = ticket({ symbols: DEMO, order: 'EUR/USD', chart: 'EUR/USD' });
  t.pick('RY.CA'); assert.equal(t.bsym.value, 'RY.TO');
  t.pick('NASDAQ100.F'); assert.equal(t.bsym.value, 'NQ.F');
  t.pick('EURUSD'); assert.equal(t.bsym.value, 'EUR/USD');
  t.pick('AAPL'); assert.equal(t.bsym.value, 'AAPL');
  t.pick('SHEL'); assert.equal(t.bsym.value, 'SHEL');   // the US line stays the US line
});

test('a suffix is exchanged only for its twin and compared whole', () => {
  const t = ticket({ symbols: ['EUR/USD', 'SHELL', 'SHEL.TO'], order: 'EUR/USD', chart: 'EUR/USD' });
  t.pick('SHEL.UK');
  assert.equal(t.bsym.value, 'EUR/USD');
  assert.deepEqual(t.changed, []);
});

test('an instrument the account does not list leaves the ticket and says so', () => {
  const t = ticket({ symbols: DEMO, order: 'EUR/USD', chart: 'EUR/USD' });
  t.pick('VOD.UK');
  assert.equal(t.bsym.value, 'EUR/USD');
  assert.equal(t.note(), "VOD.UK is not on this account's list. Order stays on EUR/USD.");
});

test('Pinned keeps the ticket, says so, and is kept between starts with its instrument', () => {
  const store = {};
  const t = ticket({ symbols: DEMO, order: 'EUR/USD', chart: 'EUR/USD', store });
  t.box.tpbSetFollow(false);
  assert.equal(t.button.checked, false);          // the box is clear; its words are the page's and do not change
  t.pick('SHEL.UK');
  assert.equal(t.bsym.value, 'EUR/USD');
  assert.deepEqual(t.changed, []);
  assert.equal(t.note(), 'Chart: SHEL.UK · Order: EUR/USD (pinned)');
  assert.equal(store['lse.ticket.follow'], 'pinned');
  assert.deepEqual(JSON.parse(store['lse.ticket.pinned']), { broker: 'lse-sim', symbol: 'EUR/USD' });
  // a new start: the same store, nothing in memory
  const again = ticket({ symbols: DEMO, order: '0001.HK', chart: 'SHEL.UK', store });
  assert.equal(again.box.tpbFollows(), false);
  assert.equal(again.box.tpbPinnedFor('lse-sim'), 'EUR/USD');
  assert.equal(again.box.tpbPinnedFor('oanda'), '');     // another broker's ticket is not pinned to it
});

test('turned back on, the ticket goes to the chart\'s instrument at once', () => {
  const store = {};
  const t = ticket({ symbols: DEMO, order: 'EUR/USD', chart: 'EUR/USD', store });
  t.box.tpbSetFollow(false);
  t.pick('SHEL.UK');
  t.box.tpbSetFollow(true);
  assert.equal(t.button.checked, true);
  assert.equal(t.bsym.value, 'SHEL.L');
  assert.equal(store['lse.ticket.follow'], 'follow');
  assert.equal('lse.ticket.pinned' in store, false);
  assert.equal(t.note(), '');
});

test('a hand pick in the list while following is named plainly, without a reason added', () => {
  const t = ticket({ symbols: DEMO, order: 'EUR/USD', chart: 'SHEL.UK' });
  t.box.tpxSyncInstrumentContext();
  assert.equal(t.note(), 'Chart: SHEL.UK · Order: EUR/USD');
});

test('the ticket opens on the charted instrument by the same rule, and a pinned one on its own', () => {
  // the connect path reads tpbPinnedFor first, then tpbVenueOption(state.symbol, ...)
  assert.match(src, /const pinned = tpbPinnedFor\(broker\);\s+const opens = \(pinned && \[\.\.\.bs\.options\]\.find\(\(o\) => o\.value === pinned\)\)\s+\|\| tpbVenueOption\(state\.symbol, \[\.\.\.bs\.options\]\);/);
  const t = ticket({ symbols: DEMO, order: '0001.HK', chart: 'NASDAQ100.F' });
  assert.equal(t.box.tpbVenueOption('NASDAQ100.F', t.bsym.options).value, 'NQ.F');
});

test('an exchange chart finds the account\'s own instrument for it', () => {
  const t = ticket({ symbols: DEMO.concat(['ES.F', 'GC.F']), order: 'EUR/USD', chart: 'EUR/USD' });
  t.pick('CME:ESZ6'); assert.equal(t.bsym.value, 'ES.F'); assert.equal(t.note(), '');
  t.pick('CME:NQH7'); assert.equal(t.bsym.value, 'NQ.F');
  t.pick('CME:GCG7'); assert.equal(t.bsym.value, 'GC.F');
  t.pick('NASDAQ:AAPL'); assert.equal(t.bsym.value, 'AAPL'); assert.equal(t.note(), '');
  // a product the account does not deal: the ticket stays, and says so
  t.pick('CME:MNQZ6');
  assert.equal(t.bsym.value, 'AAPL');
  assert.equal(t.note(), "CME:MNQZ6 is not on this account's list. Order stays on AAPL.");
  // an account that lists the micro, and a futures account that lists the contract itself
  const micro = ticket({ symbols: ['EUR/USD', 'MNQ.F', 'NQ.F'], order: 'EUR/USD', chart: 'EUR/USD' });
  micro.pick('CME:MNQZ6'); assert.equal(micro.bsym.value, 'MNQ.F');
  const futures = ticket({ symbols: ['ES.F', 'ESZ6', 'ESH7'], order: 'ESH7', chart: 'EUR/USD' });
  futures.pick('CME:ESZ6'); assert.equal(futures.bsym.value, 'ESZ6');
});

test('under an exchange chart the ticket trades its own instrument; only a ticket with none is refused', () => {
  const t = ticket({ symbols: DEMO, order: 'AAPL', chart: 'CME:MNQZ6' });
  assert.equal(t.box.tpxNoBrokerInstrument(), false);
  const none = ticket({ symbols: [], order: '', chart: 'CME:MNQZ6' });
  assert.equal(none.box.tpxNoBrokerInstrument(), true);
  const hosted = ticket({ symbols: DEMO, order: 'AAPL', chart: 'CME:MNQZ6', venue: 'lse-hosted' });
  assert.equal(hosted.box.tpxNoBrokerInstrument(), true);
  const plain = ticket({ symbols: DEMO, order: 'AAPL', chart: 'EUR/USD' });
  assert.equal(plain.box.tpxNoBrokerInstrument(), false);
});

test('an order pressed on the chart is placed only on the chart\'s own instrument', () => {
  const apart = ticket({ symbols: DEMO, order: 'SHEL.L', chart: 'BP.UK' });
  assert.equal(apart.box.tpxChartApart(), 'The chart is BP.UK and the ticket is on SHEL.L: order from the ticket, or chart SHEL.L to order on the chart.');
  assert.equal(ticket({ symbols: DEMO, order: 'SHEL.L', chart: 'SHEL.UK' }).box.tpxChartApart(), '');
  assert.equal(ticket({ symbols: DEMO, order: 'NQ.F', chart: 'CME:NQZ6' }).box.tpxChartApart(), '');
  assert.match(ticket({ symbols: DEMO, order: 'SLS', chart: 'CME:MNQZ6' }).box.tpxChartApart(), /^The chart is CME:MNQZ6 and the ticket is on SLS/);
  assert.equal(ticket({ symbols: DEMO, order: 'AAPL', chart: 'BP.UK', venue: 'lse-hosted' }).box.tpxChartApart(), '');
});

test('the list is searched by symbol and by name, found in groups by class', () => {
  const t = ticket({ symbols: DEMO, order: 'EUR/USD', chart: 'EUR/USD' });
  const catalog = [
    { symbol: 'SCSC', name: 'ScanSource, Inc.', asset_class: 'stock' }, { symbol: 'SHEL', name: 'Shell plc', asset_class: 'stock' },
    { symbol: 'SHEL.L', name: 'Shell plc', asset_class: 'stock' }, { symbol: 'EUR/USD', name: 'Euro / US Dollar', asset_class: 'forex' },
    { symbol: 'NQ.F', name: 'Nasdaq 100 Futures', asset_class: 'futures' }, { symbol: 'NAS100/USD', name: 'NASDAQ 100', asset_class: 'index' },
    { symbol: 'QQQ', name: 'Invesco QQQ Trust (Nasdaq 100)', asset_class: 'etf' }, { symbol: 'XAU/USD', name: 'Gold', asset_class: 'commodity' }];
  const found = (words) => [...t.box.tpbSearch(words, catalog)].map((f) => f.symbol);   // into this realm's array
  assert.deepEqual(found('shel'), ['SHEL', 'SHEL.L']);
  assert.deepEqual(found('eurusd'), ['EUR/USD']);
  assert.deepEqual(found('scansource'), ['SCSC']);
  assert.deepEqual(found('nasdaq'), ['NAS100/USD', 'NQ.F', 'QQQ']);       // by name, in the classes' order: an index, a future, a fund
  assert.deepEqual(found('gold'), ['XAU/USD']);
  assert.deepEqual(found(''), []);
  assert.deepEqual(t.box.tpbSearch('s', catalog, 2).length, 2);
  assert.deepEqual(['forex', 'FX', 'stock', 'Shares', 'etf', 'interest_rates', 'volatility', ''].map((c) => t.box.tpbClassName(c)),
    ['Forex', 'Forex', 'Stocks', 'Stocks', 'ETFs', 'Rates and bonds', 'Volatility', 'Other']);
  assert.ok(t.box.tpbClassRank('Forex') < t.box.tpbClassRank('Stocks') && t.box.tpbClassRank('Stocks') < t.box.tpbClassRank('Volatility'));
});

