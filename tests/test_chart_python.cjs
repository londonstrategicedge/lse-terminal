const {test} = require('node:test');
const assert = require('node:assert/strict');

global.ChatCharts = require('../lse_terminal/ui/static/chat-charts.js');
const python = require('../lse_terminal/ui/static/chat-python.js');
const study = 'from lse_terminal import indicator\n@indicator("range", title="Rolling range", overlay=False)\ndef price_range(df):\n    return (df.high - df.low).rolling(3).mean()';

test('explicit Python chart requests select Python and preserve the fenced source as it streams', () => {
  for (const prompt of ['Plot the typical-price average in Python', 'Write an indicator in a .py file']) {
    assert.ok(python.requested(prompt));
  }
  for (const prompt of ['Add an RSI to this chart', 'Use Pine without Python', 'Backtest a strategy in Python', 'Import prices using Python', 'Explain Python', 'Write me a Python CSV tool', 'How does a Python EMA work?']) {
    assert.equal(python.requested(prompt), false);
  }
  assert.equal(python.requested('Do that in Python', 'chart'), true);
  assert.equal(python.requested('Use Python for my backtest', 'strategy'), false);
  const prefix = '<think>private</think>\n```lse-chart\n{"symbol":"DEMO:BTC"}\n```\n~~~python\n';
  assert.deepEqual(python.livePreview(prefix + study).map(s => s.trimEnd()), [study]);
  const plan = python.parse(prefix + study + '\n~~~');
  assert.equal(plan.language, 'python');
  assert.equal(plan.target.symbol, 'DEMO:BTC');
  assert.deepEqual(plan.scripts, [study]);
  assert.equal(python.title(study), 'Rolling range');
  assert.equal(python.parse('```pine\n//@version=6\nplot(close)\n```'), null);
});

test('Python verification sends only candle columns to the local chart interpreter and marks fixable errors', async () => {
  const original = global.fetch;
  const docs = [{name:'chart_py_1', source:study}];
  try {
    global.fetch = async (url, options) => {
      assert.equal(url, '/api/ai/chart-python');
      assert.deepEqual(JSON.parse(options.body), {scripts:[study], bars:[[123,3,4,1,2,5]], save:true});
      return {ok:true, json:async () => ({items:docs})};
    };
    const bar = {time:123, open:3, high:4, low:1, close:2, volume:5, extra:'unused'};
    assert.deepEqual(await python.verify([study], [bar], {save:true}), docs);
    global.fetch = async (url, options) => {
      assert.equal(url, '/api/ai/chart-python');
      assert.equal(JSON.parse(options.body).preview, true);
      return {ok:true, json:async () => ({items:docs, candles:[[123,3,4,1,2,5]], indicators:{chart_py_1:{overlay:true, series:{}}}})};
    };
    assert.deepEqual(await python.preview(study, [bar]), {candles:[[123,3,4,1,2,5]], indicators:{chart_py_1:{overlay:true, series:{}}}});
    global.fetch = async () => ({ok:false, status:400, json:async () => ({detail:'Check the rolling window.'})});
    await assert.rejects(python.verify([study], [bar]), err => err.pineDiagnostic && /window/.test(err.message));
    global.fetch = async () => ({ok:false, status:403, json:async () => ({detail:'Requires a desktop terminal.'})});
    await assert.rejects(python.verify([study], [bar]), err => !err.pineDiagnostic && /desktop/.test(err.message));
  } finally { global.fetch = original; }
});

test('live studies coalesce candles, skip identical data and discard stale chart and account replies', async t => {
  t.mock.timers.enable({apis:['setTimeout']});
  const originalFetch = global.fetch;
  const originalAccount = global.TerminalModels;
  const originalBrokers = global.brokerPicker;
  const id = 'chart_py_123';
  const state = {provider:'broker:test', symbol:'AAA', timeframe:'1m', candleKey:'broker:test|AAA|1m', loadSeq:1,
    activeIndicators:[{name:id}], indicatorSpecs:[{name:id, kind:'chart-python'}], engineIndicators:{},
    candleData:[{time:1, open:3, high:5, low:2, close:4, volume:1}]};
  const replies = [];
  let paints = 0;
  const redraw = () => { paints++; python.sync(state, redraw); };
  const turn = () => new Promise(resolve => setImmediate(resolve));
  function reply(request) {
    const price = request.payload.bars.at(-1)[4];
    request.resolve({ok:true, json:async () => ({indicators:{[id]:{overlay:true, series:{line:{points:[[1,price]]}}}}})});
  }
  function tick(price) {
    state.candleData = [{...state.candleData[0], close:price}];
    python.sync(state, redraw);
  }
  try {
    global.TerminalModels = {state:{account_revision:'one'}};
    global.brokerPicker = {rows:[{broker:'test', account_id:'A'}]};
    global.fetch = async (_, options) => new Promise(resolve => replies.push({payload:JSON.parse(options.body), resolve}));
    python.sync(state, redraw);
    for (let i = 0; i < 30; i++) tick(i);
    t.mock.timers.tick(1999);
    assert.equal(replies.length, 0);
    t.mock.timers.tick(1);
    assert.deepEqual(replies[0].payload, {names:[id], bars:[[1,3,5,2,29,1]]});
    tick(30);
    t.mock.timers.tick(3000);
    assert.equal(replies.length, 1);
    reply(replies[0]); await turn();
    assert.equal(paints, 1);
    t.mock.timers.tick(2000);
    assert.equal(replies[1].payload.bars[0][4], 30);
    reply(replies[1]); await turn();
    assert.deepEqual(state.engineIndicators[id].series.line.points, [[1,30]]);
    tick(30); t.mock.timers.tick(2000);
    assert.equal(replies.length, 2);
    state.candleData[0].close = 31;
    python.sync(state, redraw); t.mock.timers.tick(2000);
    assert.equal(replies[2].payload.bars[0][4], 31);
    global.TerminalModels.state.account_revision = 'two';
    reply(replies[2]); await turn();
    assert.equal(paints, 2);
    tick(32); t.mock.timers.tick(2000);
    global.brokerPicker.rows[0].account_id = 'B';
    reply(replies[3]); await turn();
    assert.equal(paints, 2);
    tick(34); t.mock.timers.tick(2000);
    state.symbol = 'BBB'; state.candleKey = 'broker:test|BBB|1m';
    reply(replies[4]); await turn();
    assert.equal(paints, 2);
    state.activeIndicators = [];
    python.sync(state, redraw);
    t.mock.timers.tick(5000);
    assert.equal(replies.length, 5);
  } finally {
    global.fetch = originalFetch;
    global.TerminalModels = originalAccount;
    global.brokerPicker = originalBrokers;
    t.mock.timers.reset();
  }
});
