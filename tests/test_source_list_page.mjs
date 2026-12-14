// The connected-sources list as it is drawn (personal-market.js): the exchange selector in words and each row with
// our archive's name and photo. The engine's source_listing.py sends the fields; tests/test_source_listing.py covers it.
import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';
import assert from 'node:assert/strict';
import test from 'node:test';

const source = readFileSync(new URL('../lse_terminal/ui/static/personal-market.js', import.meta.url), 'utf8');
const between = (from, to) => {
  const start = source.indexOf(from), end = source.indexOf(to, start);
  assert.ok(start >= 0 && end > start, 'the page file still holds ' + from.trim());
  return source.slice(start, end);
};
const helpers = between('function sourceMarketLabel(', 'const personalMarkets = (');

const MARKETS = [
  { id: 'ARCX.PILLAR', name: 'NYSE Arca Integrated', venues: ['ARCX'], kind: 'US stocks and ETFs', exchange: 'NYSE Arca' },
  { id: 'XNAS.ITCH', name: 'Nasdaq TotalView-ITCH', venues: ['XNAS'], kind: 'US stocks and ETFs', exchange: 'Nasdaq' },
  { id: 'OPRA.PILLAR', name: 'OPRA', venues: ['AMXO', 'XCBO'], kind: 'US options', exchange: '2 US options exchanges' },
  { id: 'GLBX.MDP3', name: 'CME Globex MDP 3.0', venues: ['GLBX'], kind: 'Futures', exchange: 'CME Group (CME, CBOT, NYMEX, COMEX)' },
];
const PHOTO = { light: 'https://api.londonstrategicedge.com/catalogue-photos/company/1330/light.webp?v=1',
                dark: 'https://api.londonstrategicedge.com/catalogue-photos/company/1330/dark.webp?v=1' };

test('a dataset is said by its exchange, its kind, its size and last its code', () => {
  const page = {};
  runInNewContext(helpers + '\nObject.assign(out, {sourceMarketLabel, sourceMarketGroups, sourceMarketWords, sourceSearchHint, sourceRowLogo, sourceRowInitial});', { out: page });
  assert.equal(page.sourceMarketLabel(MARKETS[0]), 'NYSE Arca Integrated');
  assert.equal(page.sourceMarketLabel({ id: 'NEW.FEED', name: 'NEW.FEED' }), 'NEW.FEED');
  assert.equal(page.sourceMarketWords(MARKETS[0], 13360), 'NYSE Arca · US stocks and ETFs · 13,360 instruments · ARCX.PILLAR');
  assert.equal(page.sourceMarketWords(MARKETS[0], null), 'NYSE Arca · US stocks and ETFs · ARCX.PILLAR');
  assert.equal(page.sourceMarketWords({ id: 'stocks', name: 'Stocks' }), '');           // Massive says no venues: no line
  assert.equal(page.sourceMarketWords({ id: 'CME', name: 'CME', venues: ['CME', 'CBOT'] }), 'CME, CBOT');
  assert.equal(page.sourceMarketWords(undefined, 5), '');
  const groups = page.sourceMarketGroups(MARKETS);
  // (the sandbox's arrays are another realm's: compared as written out)
  assert.equal(JSON.stringify(groups.map(g => [g[0], g[1].map(m => m.id)])),
    JSON.stringify([['US stocks and ETFs', ['ARCX.PILLAR', 'XNAS.ITCH']], ['US options', ['OPRA.PILLAR']], ['Futures', ['GLBX.MDP3']]]));
  assert.equal(JSON.stringify(page.sourceMarketGroups([{ id: 'fx', name: 'FX' }, { id: 'stocks', name: 'Stocks' }]).map(g => g[0])), '[""]');
  assert.equal(page.sourceSearchHint(MARKETS[0]), 'Search ticker or company');
  assert.equal(page.sourceSearchHint(MARKETS[3]), 'Search product or contract, e.g. ES');
  assert.equal(page.sourceSearchHint({ id: 'fx' }), 'Search instruments');
  // our archive's photo in the page's theme; a CME contract its underlying's art; otherwise none
  assert.equal(page.sourceRowLogo({ symbol: 'A', photo: PHOTO }, MARKETS[0], true), PHOTO.dark);
  assert.equal(page.sourceRowLogo({ symbol: 'A', photo: { light: PHOTO.light } }, MARKETS[0], true), PHOTO.light);
  const cme = (ins) => '/art/' + ins.symbol;
  assert.equal(page.sourceRowLogo({ symbol: 'ESZ6' }, MARKETS[3], false, cme), '/art/CME:ESZ6');
  assert.equal(page.sourceRowLogo({ symbol: 'ESZ6-ESH7' }, MARKETS[3], false, cme), '/art/CME:ESZ6');
  assert.equal(page.sourceRowLogo({ symbol: 'ESZ9 C2400' }, MARKETS[3], false, cme), '/art/CME:ESZ9');
  assert.equal(page.sourceRowLogo({ symbol: 'ATEST' }, MARKETS[0], false, cme), '');
  assert.equal(page.sourceRowInitial({ symbol: 'aapl' }), 'A');
  assert.equal(page.sourceRowInitial({ symbol: 'C:EURUSD' }), 'E');
  assert.equal(page.sourceRowInitial({ symbol: '' }), '');
});

// A small page: enough of an element for the list to be built and read back.
class El {
  constructor(tag) { this.tagName = tag.toUpperCase(); this.children = []; this.dataset = {}; this.attrs = {}; this.hidden = false;
    this.className = ''; this.text = ''; this.isConnected = true; this.classList = { toggle() {}, contains: () => false }; }
  set textContent(value) { this.text = String(value ?? ''); this.children = []; }
  get textContent() { return this.text + this.children.map(c => c.textContent).join(''); }
  append(...nodes) { this.children.push(...nodes); }
  prepend(...nodes) { this.children.unshift(...nodes); }
  replaceChildren(...nodes) { this.children = nodes; this.text = ''; }
  setAttribute(name, value) { this.attrs[name] = String(value); }
  getAttribute(name) { return this.attrs[name] ?? null; }
  removeAttribute(name) { delete this.attrs[name]; }
  all() { return this.children.flatMap(c => [c, ...c.all()]); }
  querySelector(selector) {
    return this.all().find(c => selector.startsWith('.') ? c.className.split(' ').includes(selector.slice(1)) : c.tagName === selector.toUpperCase()) || null;
  }
  get options() { return this.all().filter(c => c.tagName === 'OPTION'); }
  get value() { return this.chosen ?? this.options[0]?.value ?? this.held ?? ''; }
  set value(v) { if (this.tagName === 'SELECT') { if (this.options.some(o => o.value === v)) this.chosen = v; } else this.held = v; }
  focus() {} scrollIntoView() {}
}

function listPage(answers) {
  const asked = [];
  const context = {
    document: { createElement: tag => new El(tag), documentElement: { classList: { contains: () => false } } },
    Option: function (text, value) { const o = new El('option'); o.text = text; o.value = value; return o; },
    api: async path => { asked.push(path); return answers(path); },
    state: { provider: 'lse', providers: [{ name: 'databento' }], symbol: 'EUR/USD' },
    activeGridSymbol: () => '', getPreference: () => null, setPreference() {}, titles: { databento: 'Databento' },
    instrumentLogo: ins => ins.symbol.startsWith('CME:ES') ? '/assets/markets/underlyings/sp-500.svg' : '/assets/markets/cme-globe.svg',
    registerChart: async () => 'X', selectMarketsInstrument: async () => {}, connScreen: {}, openConnScreen() {},
    setTimeout: () => 0, clearTimeout() {}, URLSearchParams, JSON, Number, String, Set, Map, Promise, out: {},
  };
  runInNewContext([
    helpers,
    'let sidebarQuote = null, sidebarSelection = 0;',
    between('  const node = (tag, text, cls) =>', '  async function api('),
    between('  const datasetOf =', '  const savedPersonalChartKey'),
    between('  function fillMarkets(', '\n  function sidebarPrice('),
    between('  function sidebarGroup(id, source) {', '\n  function shell('),
    between('  function msg(body) {', '  function field('),
    'out.group = sidebarGroup("databento", {title:"Databento"});',
  ].join('\n'), context);
  return { group: context.out.group, asked };
}
const settle = () => new Promise(resolve => setImmediate(resolve));

test('the list shows the exchange by name and every row with its company and its photo', async () => {
  const { group, asked } = listPage(path => path.startsWith('market-data/databento/markets') ? { items: MARKETS } : {
    total: 13360, next: '40', items: [
      { symbol: 'A', name: 'Agilent Technologies, Inc.', title: 'Agilent Technologies, Inc. Common Stock', photo: PHOTO },
      { symbol: 'AAC U', name: 'Ares Acquisition Corporation III Units' },
      { symbol: 'ATEST', name: 'ATEST' },
    ] });
  group.open();
  for (let i = 0; i < 6; i++) await settle();
  const root = group.root;
  const label = root.querySelector('.pm-sidebar-label'), select = root.querySelector('select');
  assert.equal(label.textContent, 'Exchange');
  assert.equal(label.htmlFor, select.id);
  assert.equal(select.className, 'pm-sidebar-exchange');
  // the selector is a row of its own, under the label's row, and is no longer squeezed beside the buttons
  const body = root.querySelector('.pm-sidebar-body');
  assert.equal(body.children[0].className, 'pm-sidebar-controls');
  assert.equal(body.children[1], select);
  assert.ok(!body.children[0].all().includes(select));
  assert.deepEqual(select.children.map(g => [g.tagName, g.label, g.children.map(o => o.text)]), [
    ['OPTGROUP', 'US stocks and ETFs', ['NYSE Arca Integrated', 'Nasdaq TotalView-ITCH']],
    ['OPTGROUP', 'US options', ['OPRA']], ['OPTGROUP', 'Futures', ['CME Globex MDP 3.0']]]);
  assert.equal(select.options[0].title, 'NYSE Arca · US stocks and ETFs · ARCX.PILLAR');
  assert.equal(root.querySelector('.pm-sidebar-detail').textContent, 'NYSE Arca · US stocks and ETFs · 13,360 instruments · ARCX.PILLAR');
  assert.equal(root.querySelector('input').placeholder, 'Search ticker or company');
  assert.ok(asked[1].startsWith('market-data/databento/symbols?market=ARCX.PILLAR&q=&'));

  const rows = root.querySelector('.pm-sidebar-results').children;
  assert.equal(rows.length, 3);
  const [tile, ticker, name] = rows[0].children;
  assert.equal(tile.className, 'wlogo');
  assert.equal(tile.children[0].tagName, 'IMG');
  assert.equal(tile.children[0].src, PHOTO.light);
  assert.equal(tile.children[0].loading, 'lazy');
  assert.equal(tile.children[1].className, 'winit');
  assert.equal(tile.children[1].textContent, 'A');
  assert.equal(ticker.textContent, 'A');
  assert.equal(name.textContent, 'Agilent Technologies, Inc.');
  assert.equal(name.title, 'Agilent Technologies, Inc. Common Stock');
  assert.equal(rows[0].dataset.chartSymbol, 'ARCX.PILLAR:A');
  // a row our archive has no photo for keeps its monogram; one it does not know keeps the ticker alone
  assert.deepEqual(rows[1].children[0].children.map(c => c.tagName), ['SPAN']);
  assert.equal(rows[1].children[2].textContent, 'Ares Acquisition Corporation III Units');
  assert.deepEqual(rows[2].children.map(c => c.tagName), ['SPAN', 'STRONG', 'SPAN', 'TIME']);
  // a photo that does not load takes itself away, and the monogram shows
  const image = tile.children[0];
  image.remove = () => { tile.children = tile.children.filter(c => c !== image); };
  image.onerror();
  assert.deepEqual(tile.children.map(c => c.className), ['winit']);
});

test('a CME contract shows its underlying and a source without kinds keeps a plain selector', async () => {
  const cme = listPage(path => path.startsWith('market-data/databento/markets') ? { items: [MARKETS[3]] } :
    { items: [{ symbol: 'ESZ6', name: 'E-mini S&P 500 · Dec 2026' }], next: '' });
  cme.group.open();
  for (let i = 0; i < 6; i++) await settle();
  const row = cme.group.root.querySelector('.pm-sidebar-results').children[0];
  assert.equal(row.children[0].children[0].src, '/assets/markets/underlyings/sp-500.svg');
  assert.equal(row.children[2].textContent, 'E-mini S&P 500 · Dec 2026');
  assert.equal(cme.group.root.querySelector('.pm-sidebar-detail').textContent, 'CME Group (CME, CBOT, NYMEX, COMEX) · Futures · GLBX.MDP3');
  assert.equal(cme.group.root.querySelector('input').placeholder, 'Search product or contract, e.g. ES');

  const plain = listPage(path => path.includes('/markets') ? { items: [{ id: 'fx', name: 'FX' }, { id: 'stocks', name: 'Stocks' }] } : { items: [], next: '' });
  plain.group.open();
  for (let i = 0; i < 6; i++) await settle();
  const select = plain.group.root.querySelector('select');
  assert.deepEqual(select.children.map(o => [o.tagName, o.text]), [['OPTION', 'FX'], ['OPTION', 'Stocks']]);
  assert.equal(plain.group.root.querySelector('.pm-sidebar-detail').textContent, '');
});
