// A completed chart shows its source and remembers a collapsed source panel.
import fs from 'node:fs';
import vm from 'node:vm';
import assert from 'node:assert/strict';
import test from 'node:test';

const src = fs.readFileSync(new URL('../lse_terminal/ui/static/app.js', import.meta.url), 'utf8');
const start = src.indexOf("const details=card.querySelector('details');");
const end = src.indexOf('body.append(card);', start);
assert.ok(start > 0 && end > start, 'app.js has the chart card\'s source lines before the card is put in the chat');
const code = src.slice(start, end);

// One paint of the message `m`: a new card, as ChatCharts.card builds it (folded).
function paint(m, withSource = true) {
  const listeners = {};
  const details = { open: false, addEventListener: (name, f) => { listeners[name] = f; } };
  const card = { querySelector: (q) => (q === 'details' && withSource ? details : null) };
  vm.runInNewContext(code, { card, m });
  return { details, press() { details.open = !details.open; listeners.toggle(); } };
}

test('the source is open at the first paint', () => {
  const m = {};
  assert.equal(paint(m).details.open, true);
});

test('folded by the reader, it stays folded; opened again, it stays open', () => {
  const m = {};
  const first = paint(m);
  first.press();
  assert.equal(m.sourceFolded, true);
  assert.equal(paint(m).details.open, false);
  const third = paint(m);
  third.press();
  assert.equal(m.sourceFolded, false);
  assert.equal(paint(m).details.open, true);
});

test('a card without a script is left alone', () => {
  const m = {};
  paint(m, false);
  assert.deepEqual(m, {});
});

const chartSource = fs.readFileSync(new URL('../lse_terminal/ui/static/chat-charts.js', import.meta.url), 'utf8');

for (const [source, symbol] of [['demo', 'DEMO:AAPL'], ['userdata', 'AAPL']]) {
  test('a signed-out ' + source + ' chart link opens the requested chart on My Data', async () => {
    const nodes = new Map();
    function element(id, classes = []) {
      if (nodes.has(id)) return nodes.get(id);
      const flags = new Set(classes);
      const el = {classList: {contains: key => flags.has(key), add: key => flags.add(key), remove: key => flags.delete(key)}};
      nodes.set(id, el);
      return el;
    }
    element('rail-markets', ['active']);
    element('charts', ['hidden']);
    element('chart-type').options = [{value:'candles'}];
    let title = 'EUR/USD';
    const state = {provider:'lse', providers:[{name:source}], instruments:[], timeframe:'1h'};
    const studies = [{name:'sma', params:{length:23}}];
    const switchProvider = async name => { state.provider = name; };
    element('rail-data').click = () => {
      element('rail-markets').classList.remove('active');
      element('rail-data').classList.add('active');
      state.providerReady = switchProvider('userdata');
    };
    const ui = {
      module:{exports:{}}, state, $:element, window:{}, document:{dispatchEvent(){}}, Event, URLSearchParams,
      isLiveSource: name => name === 'lse', activeGridSymbol: () => null,
      tfOffered: () => ['15m'], switchProvider, indicatorQuery: () => '', refreshSpecs() {},
      renderTimeframes() {}, renderActiveIndicators() {}, renderIndicatorList() {}, saveShellState() {},
      currentLayoutRow: () => ({layout_data:{}}),
      async fetch(path) {
        if (path.includes('/restore')) return Response.json({provider:source, symbol, timeframe:'15m', chartType:'candles', studies});
        if (path.startsWith('/api/instruments?')) return Response.json([{symbol}]);
        if (path.startsWith('/api/candles?')) return Response.json({candles:[[1,1,2,1,2,10]]});
        throw new Error('Unexpected request ' + path);
      },
      setSymbol(name, verified, prepared) {
        state.symbol = name;
        state.candleKey = prepared.key;
        state.candleData = [1];
        if (element('rail-data').classList.contains('active') && !element('charts').classList.contains('hidden')) title = name;
      }
    };
    vm.runInNewContext(chartSource, ui);
    const opened = await ui.module.exports.restore('a'.repeat(64));
    assert.equal(title, symbol);
    assert.equal(opened.timeframe, '15m');
    assert.equal(ui.module.exports.context().source, source);
    assert.deepEqual(JSON.parse(JSON.stringify(state.activeIndicators)), studies);
    assert.ok(element('mydata').classList.contains('hidden'));
  });
}
