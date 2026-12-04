// Exercise the Markets rail and provider switch together: the guest preview
// depends on credentials and active source. The key form lives in the shell.
import fs from 'node:fs';
import vm from 'node:vm';
import assert from 'node:assert/strict';
import { test, done, settle, element } from './ticket_page.mjs';

const src = fs.readFileSync(new URL('../lse_terminal/ui/static/app.js', import.meta.url), 'utf8');
const railStart = src.indexOf('$("rail-markets").onclick = () => {');
assert.ok(railStart >= 0);
const railHandler = src.slice(railStart, src.indexOf('\n  };', railStart) + '\n  };'.length);
function cut(name) {
  let start = src.indexOf('\nasync function ' + name + '(');
  if (start < 0) start = src.indexOf('\nfunction ' + name + '(');
  assert.ok(start >= 0, 'no function ' + name);
  return src.slice(start + 1, src.indexOf('\n}\n', start) + 2);
}

function page({ key = false, providers = [], record = [], ticket = 'paper', rail = 'rail-markets' } = {}) {
  const els = {};
  const $ = (id) => (els[id] = els[id] || element('div', id));
  for (const id of ['lse-connect', 'optpage', 'scrpage', 'news']) $(id).classList.add('hidden');
  for (const id of ['rail-markets', 'rail-backtest', 'rail-data']) $(id);
  $(rail).classList.add('active');
  const c = {
    $, els, String, Array, Object, JSON, Promise, Math, Number, Set,
    state: { provider: null, providers: [{ name: 'lse', timeframes: ['1h'] }, ...providers], lseConfigured: key,
             hosted: false, timeframe: '1h', instruments: [], groupsOpen: {} },
    tpb: { broker: ticket }, tpx: { record, synced: 0, sync() { c.tpx.synced += 1; } },
    brokerPicker: { rows: [{ broker: ticket, connected: true }] },
    switched: [],
    setActive: id => {
      for (const rail of ['rail-markets', 'rail-backtest', 'rail-data']) {
        $(rail).classList.toggle('active', rail === id);
      }
    },
    setTitle() {}, setSidebar() {}, renderSubrail() {}, closeManualBacktest() {},
    syncPricePollBudget() {}, loadPriceCache() {}, renderTimeframes() {}, loadInstruments: async () => {},
    loadLogos() {}, renderWatchlist() {}, loadChart: async () => {}, connectStream() {}, tpbFollowChart() {},
    clearInterval() {}, paintPersonalChartFeed() {},
    renderConnBar() {}, tfOffered: () => [], tfNearest: (t) => t,
    isBrokerSource: (n) => String(n || '').startsWith('broker:'),
  };
  vm.createContext(c);
  for (const name of ['isPersonalChart', 'switchProvider', 'runSwitchProvider', 'isLiveSource', 'tpbViaConnector',
                      'tpbSourceName', 'enterLiveSource', 'marketsWantsPreview', 'marketsMainShowing', 'marketsShowChart',
                      'marketsBootSource']) {
    vm.runInContext(cut(name), c);
  }
  vm.runInContext(railHandler, c);
  const switchProvider = c.switchProvider;
  c.switchProvider = (name, handoff) => {
    c.switched.push(name);
    return switchProvider(name, handoff);
  };
  c.view = () => {
    const preview = !c.$('lse-connect').classList.contains('hidden');
    const chart = !c.$('charts').classList.contains('hidden');
    return preview && chart ? 'both' : preview ? 'preview' : chart ? 'charts' : 'neither';
  };
  return c;
}
const railClick = c => c.$('rail-markets').onclick();

await test('1. no key: the same view whichever comes first, the rail\'s click or the source', async () => {
  const a = page();
  railClick(a);                                  // the click while the source is still null
  await a.runSwitchProvider('lse');              // then the boot's source
  await settle();
  const b = page();
  await b.runSwitchProvider('lse');              // the source first
  railClick(b);                                  // then the click
  await settle();
  assert.equal(a.view(), b.view(), `the click first: ${a.view()}; the source first: ${b.view()}`);
  assert.equal(a.view(), 'preview', 'no key and no source of the user\'s own: the guest preview');
});

await test('1. a key: the charts; a source of the user\'s own: the charts with no key', async () => {
  const a = page({ key: true });
  await a.runSwitchProvider('lse'); railClick(a); await settle();
  assert.equal(a.view(), 'charts');
  for (const provider of [
    { name: 'broker:my-oanda', broker: true, timeframes: ['1h'] },
    { name: 'databento', custom: true, timeframes: ['1h'] },
  ]) {
    const b = page({ providers: [provider] });
    railClick(b);
    await b.state.providerReady;
    await b.runSwitchProvider(provider.name);
    await settle();
    assert.equal(b.view(), 'charts');
    assert.equal(b.state.provider, provider.name);
  }
});

await test('2. no key, a request held: MARKETS opens on the ticket broker\'s source, the ticket on screen', async () => {
  const c = page({ providers: [{ name: 'broker:paper', broker: true, timeframes: ['1h'] }],
                   record: [{ broker: 'my-oanda', client_id: 'lset-close-e84c991719b8', state: 'unknown' }] });
  railClick(c);
  assert.equal(c.view(), 'preview');
  await c.state.providerReady;                    // the rail's fallback source
  c.marketsBootSource();                          // the ticket chose its broker; the record is read
  await settle();
  assert.deepEqual(c.switched, ['lse', 'broker:paper'], 'the ticket broker\'s own source');
  assert.equal(c.view(), 'charts');
  assert.ok(c.tpx.synced > 0, 'the ticket is shown with it');
  // and the rail's click afterwards keeps it
  railClick(c);
  assert.equal(c.view(), 'charts');
});

await test('2. no key, nothing held: the guest preview, as on a first run', async () => {
  const c = page({ providers: [{ name: 'broker:paper', broker: true, timeframes: ['1h'] }],
                   record: [{ broker: 'my-oanda', client_id: 'lset-close-e84c991719b8', state: 'answered' }] });
  railClick(c);
  await c.state.providerReady;
  c.marketsBootSource();
  await settle();
  assert.deepEqual(c.switched, ['lse']);
  assert.equal(c.view(), 'preview');
});

await test('3. a user on another tab is left there', async () => {
  const c = page({ rail: 'rail-backtest', providers: [{ name: 'broker:paper', broker: true, timeframes: ['1h'] }],
                   record: [{ broker: 'my-oanda', client_id: 'lset-close-e84c991719b8', state: 'unknown' }] });
  c.$('rail-markets').classList.remove('active');
  c.$('charts').classList.add('hidden');
  await c.runSwitchProvider('userdata');
  c.marketsBootSource();
  await settle();
  assert.deepEqual(c.switched, [], 'no source switched under BACKTEST');
  assert.ok(c.$('charts').classList.contains('hidden') && c.$('lse-connect').classList.contains('hidden'),
            'neither MARKETS page shown on another tab');
});

await test('1. the rail\'s handler and the boot use the one decision', () => {
  assert.ok(/marketsWantsPreview\(\)/.test(railHandler), 'the handler checks whether the guest preview is needed');
  assert.ok(/marketsBootSource\(\)/.test(cut('tpbSetup')), 'tpbSetup asks once the ticket has chosen');
  assert.ok(/marketsShowChart\(\)/.test(cut('runSwitchProvider')), 'a source switch decides again');
});

await test('refreshing source choices during boot leaves the initial chart to boot', async () => {
  const c = page({ key: true });
  c.fetch = async () => ({ json: async () => [{ name: 'lse' }] });
  vm.runInContext(cut('refreshProviders'), c);
  await c.refreshProviders();
  assert.deepEqual(c.switched, []);
  assert.equal(c.state.provider, null);

  c.state.provider = 'removed-source';
  await c.refreshProviders();
  assert.deepEqual(c.switched, ['lse']);
});

await test('a Global Markets preference restores its chart and interval after the catalogue', async () => {
  const c = page({ key: true });
  c.GLOBAL_CHART_KEY = 'lse.global-chart.main';
  c.localStorage = { getItem: key => key === c.GLOBAL_CHART_KEY
    ? JSON.stringify({ symbol: 'USD/CHF', interval: '5m' }) : null };
  c.exchangeBooks = { split: () => null };
  c.catalogInstrument = symbol => c.state.instruments.find(row => row.symbol === symbol);
  c.state.instruments = [{ symbol: 'EUR/USD' }, { symbol: 'USD/CHF' }];
  c.tfOffered = () => ['1h', '5m'];
  await c.runSwitchProvider('lse');
  assert.equal(c.state.symbol, 'USD/CHF');
  assert.equal(c.state.timeframe, '5m');

  const storage = new Map([['lse-directory-pick', 'EUR/USD'], ['lse-directory-interval', '1h']]);
  c.sessionStorage = { getItem: key => storage.get(key), removeItem: key => storage.delete(key) };
  let explicit;
  c.setSymbol = symbol => { explicit = symbol; };
  await c.runSwitchProvider('lse');
  assert.equal(explicit, 'EUR/USD');
  assert.equal(c.state.timeframe, '1h');
  assert.equal(storage.size, 0);
});

done('test_markets_view.mjs');
