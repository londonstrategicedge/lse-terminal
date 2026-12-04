// A study with no plots still has a visible legend and hit target.
import fs from 'node:fs';
import assert from 'node:assert/strict';
import test from 'node:test';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const root = new URL('../', import.meta.url);
const frontend = new URL('frontend/', root);
const { buildSync } = createRequire(new URL('package.json', frontend))('esbuild');
const { outputFiles: [compiled] } = buildSync({
  absWorkingDir: fileURLToPath(frontend),
  entryPoints: ['src/components/chart/renderers/legendLabel.ts'],
  bundle: true, platform: 'node', format: 'esm', write: false,
});
const { customOverlayLabels, legendColour, parseColour, contrast, LEGEND_MIN_CONTRAST } =
  await import('data:text/javascript;base64,' + Buffer.from(compiled.text).toString('base64'));

const DARK = { background: '#212121', text: '#ffffff' };
const LIGHT = { background: '#ffffff', text: '#000000' };
const fmt = (v) => Number.isFinite(v) ? v.toFixed(2) : '--';
const labels = (entries, index, theme = DARK) => customOverlayLabels(entries, index, fmt, theme.background, theme.text);
const nan = (n) => new Array(n).fill(NaN);
const seenOn = (colour, theme) => contrast(parseColour(colour), parseColour(theme.background));

const ownersStudy = { id: 'pine_chart_shel_uk_bbo_holdout_status_8d172f11e75e', name: 'SHEL.UK BBO holdout status',
  display: 'overlay', kind: 'pine', color: '#2962FF', enabled: true, data: nan(300) };

test('a Pine Script study that plots no line is named, in the chart\'s text colour', () => {
  assert.deepEqual(labels([ownersStudy], 299), [{ key: 'custom_overlay_' + ownersStudy.id, text: 'SHEL.UK BBO holdout status', color: '#ffffff' }]);
  assert.deepEqual(labels([ownersStudy], 299, LIGHT)[0].color, '#000000');
  // before its first run comes back, or after an error, it has no data at all: named all the same
  assert.equal(labels([{ ...ownersStudy, data: undefined }], 10)[0].text, 'SHEL.UK BBO holdout status');
  assert.equal(labels([{ ...ownersStudy, name: '' }], 10)[0].text, 'Pine Script');
});

test('a study with a plot is its name and the value under the crosshair', () => {
  const data = nan(5).concat([10, 11, 12.5]);
  const ema = { id: 'pine_ema', name: 'EMA Ribbon', display: 'overlay', kind: 'pine', color: '#2962FF', data };
  assert.deepEqual(labels([ema], 6), [{ key: 'custom_overlay_pine_ema', text: 'EMA Ribbon: 11.00', color: '#2962FF' }]);
  assert.equal(labels([ema], 2)[0].text, 'EMA Ribbon: --');          // a bar before its first value
  assert.equal(labels([ema], 4000)[0].text, 'EMA Ribbon: 12.50');    // data that lags the candles: its newest value
});

test('an engine indicator or a formula without a value has no line; a pane study has none here', () => {
  const engine = { id: 'sma', name: 'sma', display: 'overlay', expression: 'local:sma', data: nan(50) };
  const formula = { id: 'f1', name: 'mine', display: 'overlay', expression: 'close*2', color: '', data: [] };
  const pane = { ...ownersStudy, id: 'pine_pane', display: 'subplot' };
  assert.deepEqual(labels([engine, formula, pane], 10), []);
  assert.deepEqual(labels([{ ...engine, data: [1, 2, 3] }], 1), [{ key: 'custom_overlay_sma', text: 'sma: 2.00', color: '#f59e0b' }]);
  assert.deepEqual(labels(null, 0), []);
  assert.deepEqual(labels(undefined, 0), []);
});

test('the lines keep the chart\'s order and the rows\' keys', () => {
  const got = labels([ownersStudy, { id: 'sma', name: 'sma', display: 'overlay', expression: 'local:sma', color: '#22c55e', data: [1, 2] },
    { id: 'pine_b', name: 'Bands', display: 'overlay', kind: 'pine', color: '#ef4444', data: [5, 6] }], 1);
  assert.deepEqual(got.map((l) => l.key), ['custom_overlay_' + ownersStudy.id, 'custom_overlay_sma', 'custom_overlay_pine_b']);
  assert.deepEqual(got.map((l) => l.text), ['SHEL.UK BBO holdout status', 'sma: 2.00', 'Bands: 6.00']);
});

test('a colour that can be read is left as it is', () => {
  for (const c of ['#2962FF', '#22c55e', '#ef4444', '#f59e0b', '#FFBF00', 'rgba(41, 98, 255, 1)', '#fff'])
    assert.equal(legendColour(c, DARK.background, DARK.text), c, c + ' on the dark chart');
  for (const c of ['#2962FF', '#17212B', '#ef4444', '#405164', 'rgb(0,0,0)'])
    assert.equal(legendColour(c, LIGHT.background, LIGHT.text), c, c + ' on the light chart');
});

test('a colour that cannot be read is moved towards the chart\'s text colour until it can', () => {
  for (const [c, theme] of [['#17212B', DARK], ['#26394C', DARK], ['#405164', DARK], ['#000000', DARK], ['#212121', DARK],
    ['#2962FF10', DARK], ['rgba(41,98,255,0.05)', DARK], ['#FFEB3B', LIGHT], ['#ffffff', LIGHT], ['#f59e0b', LIGHT]]) {
    assert.ok(seenOn(c.length === 9 ? c.slice(0, 7) : c, theme) < LEGEND_MIN_CONTRAST || /10$|0\.05\)$/.test(c), c + ' is a colour this case means to be unreadable');
    const got = legendColour(c, theme.background, theme.text);
    assert.match(got, /^#[0-9a-f]{6}$/, c + ' gives a plain colour: ' + got);
    assert.notEqual(got.toLowerCase(), c.toLowerCase());
    assert.ok(seenOn(got, theme) >= LEGEND_MIN_CONTRAST, `${c} became ${got}, contrast ${seenOn(got, theme).toFixed(2)}`);
  }
  // a navy line keeps a blue cast on the dark chart: it is not simply made white
  const navy = parseColour(legendColour('#17212B', DARK.background, DARK.text));
  assert.ok(navy.b > navy.r, JSON.stringify(navy));
});

test('no colour, or one the rule cannot read, is never made worse', () => {
  assert.equal(legendColour('', DARK.background, DARK.text), '#ffffff');
  assert.equal(legendColour(undefined, DARK.background, DARK.text), '#ffffff');
  assert.equal(legendColour('red', DARK.background, DARK.text), 'red');
  assert.equal(legendColour('#17212B', 'var(--bg)', DARK.text), '#17212B');
  assert.equal(parseColour('#12'), null);
  assert.deepEqual(parseColour('#FFBF00'), { r: 255, g: 191, b: 0, a: 1 });
});

test('the renderer writes what the rule returns, row and name share a key, and the bundle holds it', () => {
  const read = (p) => fs.readFileSync(new URL(p, root), 'utf8');
  const renderer = read('frontend/src/components/chart/renderers/crosshairRenderer.ts');
  assert.match(renderer, /customOverlayLabels\(indicatorData\?\.customIndicators, iIdx, _fmtP, colors\.background, colors\.text\)/);
  assert.doesNotMatch(renderer, /hasAnyVisibleValue/);
  const chart = read('frontend/src/components/chart/ProChart.tsx');
  // the clickable row: one for every applied overlay study, its width read by the key the name was written under
  assert.match(chart, /\.filter\(\(ci: any\) => ci\.enabled && ci\.display === 'overlay'\);/);
  assert.match(chart, /const labelKey = `custom_overlay_\$\{ci\.id\}`;/);
  assert.match(read('frontend/src/components/chart/renderers/legendLabel.ts'), /const key = `custom_overlay_\$\{ci\.id\}`;/);
  // the bundle the Terminal serves was built from this source (parseColour's own expression)
  assert.ok(read('lse_terminal/ui/static/chart/chart.js').includes('/^#([0-9a-f]{6})([0-9a-f]{2})?$/i'), 'chart.js was not rebuilt');
});
