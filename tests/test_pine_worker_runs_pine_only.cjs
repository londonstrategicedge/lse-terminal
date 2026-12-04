// The Pine worker runs Pine and nothing else. PineTS runs a source with no //@version= line as plain
// JavaScript, outside the closed-world check it gives Pine; in the worker that code had the engine's own
// origin and could call its code-running routes. The shipping engine is loaded here in a realm whose fetch
// records what a script asks for.
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const worker = require('../lse_terminal/ui/static/pine/pine-worker.js');

const asked = [];
const realm = vm.createContext({console, URL, Intl, setTimeout, clearTimeout, performance, TextEncoder, TextDecoder,
  structuredClone, fetch: (url) => { asked.push(String(url)); return Promise.resolve({ok: true, json: async () => ({})}); }});
vm.runInContext(fs.readFileSync(require.resolve('../lse_terminal/ui/static/pine/pinets.min.browser.js'), 'utf8'), realm);
worker._setEngine(realm.PineTSLib);

const bars = Array.from({length: 30}, (_, i) => ({time: 1700000000 + 3600 * i, open: 100 + i, high: 101 + i, low: 99 + i, close: 100.5 + i}));
function run(source) {
  return worker.run({
    source, barMs: 3600000, symbol: {ticker: 'NQZ6', tickerid: 'CME:NQZ6', mintick: 0.25},
    t: bars.map((b) => b.time * 1000), o: bars.map((b) => b.open), h: bars.map((b) => b.high),
    l: bars.map((b) => b.low), c: bars.map((b) => b.close), v: bars.map(() => 100),
  });
}
const ONLY_PINE = /Only Pine Script runs here/;

test('a script with no version line, or an old one, is refused before the engine sees it, and asks for nothing', async () => {
  for (const source of [
    'fetch("/api/user-indicators/preview", {method: "POST"});',
    'indicator("x")\nfetch("/api/user-indicators/preview", {method: "POST"});',
    '//@version=4\nstudy("x")\nfetch("/api/user-indicators/preview");',
    '// @version=6 is what this would need\nfetch("/api/user-indicators/preview");',
    'fetch("/api/user-indicators/preview") //@version=6',
  ]) {
    await assert.rejects(run(source), ONLY_PINE, source);
  }
  assert.deepEqual(asked, []);
});

test('Pine with its version line still runs, and a fetch in it is refused by PineTS itself', async () => {
  const {result} = await run('//@version=6\nindicator("SMA", overlay=true)\nplot(ta.sma(close, 3))\n');
  assert.ok(result, 'a versioned study draws');
  await assert.rejects(run('//@version=6\nindicator("x")\nfetch("/api/user-indicators/preview")\nplot(close)\n'),
    (e) => !ONLY_PINE.test(e.message));
  assert.deepEqual(asked, []);
});

test('the line is found as PineTS finds it: a whole line, anywhere, any case and spacing', () => {
  for (const source of ['//@version=6\nplot(close)', '// a note\n  //  @VERSION = 5  \nplot(close)', '//@version=7\nplot(close)']) {
    assert.equal(worker.pineOnly(source), source);
  }
  for (const source of ['plot(close)', '//@version=4\nplot(close)', '/* //@version=6 */ plot(close)']) {
    assert.throws(() => worker.pineOnly(source), ONLY_PINE, source);
  }
});
