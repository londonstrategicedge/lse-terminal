import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';
import assert from 'node:assert/strict';
import test from 'node:test';

const source = readFileSync(new URL('../lse_terminal/ui/static/app.js', import.meta.url), 'utf8');
const start = source.indexOf('async function selectMarketsInstrument(');
const body = source.slice(start, source.indexOf('\n}\n', start) + 2);

function harness(provider, options = {}) {
  const calls = [], pending = new Map();
  const context = {
    state: { provider, timeframe: '1m', ...options }, sidebarSelection: 0,
    exchangeBooks: { split: symbol => /^(CME|NASDAQ):/.test(symbol) },
    isBrokerSource: name => name.startsWith('broker:'),
    sessionStorage: { setItem: (key, value) => pending.set(key, value) },
    switchProvider: (...args) => calls.push(['source', ...args]),
    setSymbol: (...args) => calls.push(['symbol', ...args]),
  };
  runInNewContext(body, context);
  return { context, calls, pending };
}

test('explicit vendor selection preserves source, exact dataset and symbol', async () => {
  const h = harness('lse');
  const row = { symbol: 'AAOZ', name: 'Fixture' };
  await h.context.selectMarketsInstrument('databento', 'XNAS.ITCH:AAOZ', row);
  assert.equal(h.calls[0][0], 'source');
  assert.equal(h.calls[0][1], 'databento');
  assert.equal(h.calls[0][2].symbol, 'XNAS.ITCH:AAOZ');
  assert.equal(h.calls[0][2].item, row);
  assert.equal(h.calls.length, 1);
});

test('a qualified LSE selection still goes through the entitlement picker', async () => {
  const h = harness('databento', { lseConfigured: true });
  await h.context.selectMarketsInstrument('lse', 'NASDAQ:AAPL', { symbol: 'NASDAQ:AAPL' });
  assert.equal(h.pending.get('lse-directory-pick'), 'NASDAQ:AAPL');
  assert.deepEqual(h.calls, [['source', 'lse']]);
});

test('a late symbol pick cannot override a newer source selection', async () => {
  let settle;
  const h = harness('lse', { providerReady: new Promise(resolve => { settle = resolve; }) });
  const old = h.context.selectMarketsInstrument('lse', 'EUR/USD');
  await h.context.selectMarketsInstrument('massive', 'options:O:AAPL261218C00150000');
  settle();
  await old;
  assert.equal(h.calls[0][2].symbol, 'options:O:AAPL261218C00150000');
  assert.equal(h.calls.length, 1);
});

const personalSource = readFileSync(new URL('../lse_terminal/ui/static/personal-market.js', import.meta.url), 'utf8');
const builtInBrokers = source.match(/^const BUILT_IN_BROKERS = .*;$/m)[0];

function sidebarHarness() {
  const mounted = [];
  const closed = [];
  const context = {
    brokerPicker: { rows: [] }, state: {providers: []}, loaded: true, connected: new Set(),
    sidebarGroups: new Map(), titles: { databento: 'Databento', massive: 'Massive' },
    brokerDisplayName: row => row.label,
    node: (_tag, content) => content,
    sidebarGroup: (id) => ({ root: id, update() {}, close() {closed.push(id);} }),
    parent: { append(value) {mounted.push(value);} },
  };
  const sidebar = personalSource.slice(personalSource.indexOf('  function sidebar(parent)'),
                                        personalSource.indexOf('  function sidebarGroup('));
  runInNewContext(builtInBrokers + '\n' + sidebar, context);
  return { context, closed, render() {
    mounted.length = 0;
    context.sidebar(context.parent);
    return mounted.slice();
  } };
}

test('built-in accounts have no second market directory or browse shortcut', () => {
  const {context, render} = sidebarHarness();
  for (const broker of ['lse-sim', 'lse-hosted', 'paper', 'paper-fast']) {
    context.brokerPicker.rows.push({broker, connected:true});
    context.state.providers.push({name:'broker:' + broker});
    assert.deepEqual(render(), []);
    // Opening an old shortcut must not close a dialog, navigate or fetch instruments.
    context.openSidebar('broker:' + broker);
  }
});

test('the connected section contains only external sources and disappears on disconnect', () => {
  const {context, closed, render} = sidebarHarness();
  context.connected.add('databento');
  context.brokerPicker.rows = [
    {broker:'lse-sim', connected:true},
    {broker:'my-broker', label:'My broker', connected:true},
    {broker:'other', connected:false}
  ];
  assert.deepEqual(render(), ['Connected sources', 'databento', 'broker:my-broker']);
  context.connected.clear();
  context.brokerPicker.rows[1].connected = false;
  assert.deepEqual(render(), []);
  assert.deepEqual(closed, ['databento','broker:my-broker']);
});
