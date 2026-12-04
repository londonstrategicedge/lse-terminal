// Five rules of the Terminal's price chart, each a fault a first user met (the full test's screen walk, 2026-12-04):
//
//   1. A line the chart draws over the price (its own "EMA 20", the bands) is mapped on the SAME pane the candles
//      are drawn in. Guarded against: with a pane of an engine or Pine indicator open (RSI), the line was mapped on
//      a pane that many pixels taller and sank below the candles; the crosshair's price label read high.
//   2. Another instrument starts on its own prices. Guarded against: a price scale dragged on one instrument was
//      kept for the next, which was drawn on the old axis (EUR/USD on a Nasdaq future's: an empty chart until Auto).
//      Another timeframe of the same instrument keeps the scale.
//   3. The candle width the chart chooses for a short series (the first ticks of a tick chart: 50 px) leaves with
//      that series. Guarded against: every chart after "tick" showed about eleven candles until Reset view. A zoom
//      the user made is theirs and stays.
//   4. "Bars" draws OHLC bars (a stem, the open to the left, the close to the right, no body). Guarded against:
//      the shell's "bars" mapped to the candle drawing.
//   5. The legend's first row and the two buttons after it end inside the chart. Guarded against: on a plot
//      narrower than the row (the chart beside the trade ticket in a 1280-wide window) the row ran over the price
//      axis and its buttons were placed outside the chart, on the ticket.
//
// The chart's own code is run: the callbacks and effects are cut out of ProChart.tsx as written (types stripped by
// esbuild) and run in node:vm on a few stand-ins for React's hooks, and the renderers are compiled and drawn onto a
// recording canvas context.
import fs from 'node:fs';
import vm from 'node:vm';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const read = (p) => fs.readFileSync(new URL(p, import.meta.url), 'utf8');
const prochart = read('../frontend/src/components/chart/ProChart.tsx');
const crosshair = read('../frontend/src/components/chart/renderers/crosshairRenderer.ts');
const types = read('../frontend/src/components/chart/core/types.ts');
const mount = read('../frontend/src/mount.tsx');
const page = read('../lse_terminal/ui/static/index.html');
const controls = read('../lse_terminal/ui/static/chart-controls.js');

const frontend = new URL('../frontend/', import.meta.url);
const { buildSync, transformSync } = createRequire(new URL('package.json', frontend))('esbuild');
const load = (entry) => {
  const { outputFiles: [f] } = buildSync({ absWorkingDir: fileURLToPath(frontend), entryPoints: [entry],
    bundle: true, platform: 'node', format: 'esm', write: false, logLevel: 'silent' });
  return import('data:text/javascript;base64,' + Buffer.from(f.text).toString('base64'));
};
// a stretch of ProChart.tsx as written, from one line to another, as JavaScript
const cut = (from, to) => {
  const a = prochart.indexOf(from); assert.ok(a >= 0, 'ProChart.tsx no longer has: ' + from.trim());
  const b = prochart.indexOf(to, a); assert.ok(b > a, 'ProChart.tsx no longer has: ' + to.trim());
  return transformSync(prochart.slice(a, b + to.length), { loader: 'ts' }).code;
};

const results = [];
async function test(name, f) {
  try { await f(); results.push(true); console.log('ok    ' + name); }
  catch (e) { results.push(false); console.log('FAIL  ' + name + '\n        ' + String(e.message || e).split('\n').slice(0, 12).join('\n        ')); }
}

// ── 1. one pane for the candles and for the lines over them ─────────────────────────────────────────────────────
const MAP_END = '  }, [dimensions.height, indicators, candles, indicatorHeightRatio]);';
const mapping = cut('  const priceToY = useCallback(', MAP_END) + '\n' + cut('  const yToPrice = useCallback(', MAP_END);
// the frame's own measure of the price pane, as drawChart writes it
const framePane = cut('    const availableHeight = height - TIME_AXIS_HEIGHT;', '    const mainChartHeight = availableHeight - totalIndicatorHeight;');
function paneOfFrame(height, numSubplots, ratio = 0.15) {
  const c = vm.createContext({ Math, height, numSubplots, TIME_AXIS_HEIGHT: 28, indicatorHeightRatio: ratio });
  return vm.runInContext('(function () {' + framePane + '; return mainChartHeight; })()', c);
}
function mapper({ height = 600, indicators = {}, drawnPane = 0, ratio = 0.15 }) {
  const c = vm.createContext({ Math, useCallback: (f) => f, dimensions: { width: 957, height }, TIME_AXIS_HEIGHT: 28,
    indicatorHeightRatio: ratio, indicators, candles: [], mainChartHeightRef: { current: drawnPane } });
  return vm.runInContext('(function () {' + mapping + '; return { priceToY, yToPrice }; })()', c);
}
const range = { min: 1.08, max: 1.09, range: 0.01 };
const near = (a, b, words) => assert.ok(Math.abs(a - b) < 1e-9, `${words}: ${a} against ${b}`);
// a whole file is too much to print when it does not match: say what was looked for
const has = (text, re, words) => assert.ok(re.test(text), (words || 'not found') + ': ' + re);

await test('1. the frame counts the panes of engine and Pine indicators, and says its pane before it maps a price', () => {
  has(prochart, /\+ \(indicatorData\?\.customIndicators\?\.filter\(\(ci: any\) => ci\.display === 'subplot'\)\.length \|\| 0\);\s*\n\s*\/\/ Allocate space for subplots/,
    'drawChart counts custom panes');
  const draw = prochart.indexOf('const drawChart = useCallback(');
  const says = prochart.indexOf('mainChartHeightRef.current = mainChartHeight;', draw);
  const firstMapped = prochart.indexOf('priceToY(emaValue, priceRange)', draw);
  assert.ok(draw > 0 && says > draw && firstMapped > says, 'the frame sets mainChartHeightRef before any priceToY(…) of that frame');
  assert.equal(paneOfFrame(600, 0), 572);
  near(paneOfFrame(600, 1), 572 - 572 * 0.15, 'one pane takes the indicator share');
  assert.equal(paneOfFrame(600, 2), 572 - 120);
});
await test('1. with an RSI pane of the engine open, the EMA is mapped on the candles\' pane', () => {
  // the Terminal's pane indicators are custom indicators: none of the chart's own subplot keys is switched on
  const indicators = { movingAverages: { enabled: true, lines: [{ type: 'EMA', period: 20, color: '#2962FF' }] },
    customIndicators: [{ id: 'rsi', display: 'subplot', enabled: true, expression: 'local:rsi' }] };
  const pane = paneOfFrame(600, 1);
  const m = mapper({ indicators, drawnPane: pane });
  near(m.priceToY(range.max, range), 0, 'the top of the range is the top of the pane');
  near(m.priceToY(range.min, range), pane, 'the bottom of the range is the bottom of the candles\' pane, not of the canvas');
  near(m.priceToY(1.085, range), pane / 2, 'the middle');
  near(m.yToPrice(pane, range), range.min, 'the crosshair at the pane\'s bottom reads the bottom price');
  near(m.yToPrice(m.priceToY(1.0837, range), range), 1.0837, 'there and back');
  // two panes, one of each kind
  const both = mapper({ indicators: { ...indicators, rsi: { enabled: true } }, drawnPane: paneOfFrame(600, 2) });
  near(both.priceToY(range.min, range), 452, 'a pane of the chart\'s own and one of the engine\'s');
});
await test('1. before a first frame the chart\'s own count stands, as it did', () => {
  near(mapper({ indicators: {} }).priceToY(range.min, range), 572, 'no pane');
  near(mapper({ indicators: { rsi: { enabled: true } } }).priceToY(range.min, range), paneOfFrame(600, 1), 'the chart\'s own RSI pane');
  near(mapper({ indicators: { rsi: { enabled: true } } }).yToPrice(paneOfFrame(600, 1), range), range.min, 'and back');
});

// ── 2 and 3. what a series takes with it when it leaves ─────────────────────────────────────────────────────────
// The two effects that run when the chart is given another series, as written: the series' identity, and the
// anchoring of the view on the latest bars (which holds the short-series fit).
const seriesEffects = cut('  const seriesKeyRef = useRef(',
  '  }, [candles.length, dimensions.width, viewState.autoFollowLatest, viewState.candleWidth, viewState.futureSpace, viewState.startIndex, disableAutoFollow]);');
// A chart, as far as those effects know one: refs that last, layout effects that run when what they depend on
// changes, and a view state whose setters cause another pass until nothing changes (React's own order).
function chart(props) {
  const cells = [], lastDeps = [];
  let at = 0, effects = [], queue = [];
  const c = vm.createContext({ Math,
    useRef: (v) => { cells[at] ??= { current: v }; return cells[at++]; },
    useLayoutEffect: (f, deps) => { effects.push([f, deps]); },
    setViewState: (u) => { queue.push(u); },
    handleResetYAxis: () => { self.priceScaleResets += 1; },
    viewState: { startIndex: 0, candleWidth: 12, futureSpace: 0, autoFollowLatest: true },
    dimensions: { width: 957, height: 573 }, PRICE_AXIS_WIDTH: 77, CANDLE_GAP_RATIO: 0.2, MAX_CANDLE_WIDTH: 50,
    scrollStateRef: { current: { startIndex: 0, candleWidth: 12 } },
    prevCandlesLengthRef: { current: 0 }, prevDimensionWidthRef: { current: 0 }, replayUserScrolledRef: { current: false },
    symbol: 'EUR/USD', timeframe: '1h', priceSource: 'lse', disableAutoFollow: false, candles: { length: 0 }, ...props });
  const render = vm.runInContext('(function () {' + seriesEffects + '})', c);
  const self = {
    priceScaleResets: 0,
    get view() { return c.viewState; },
    get candlesOnScreen() { return Math.floor((c.dimensions.width - c.PRICE_AXIS_WIDTH) / (c.viewState.candleWidth * 1.2)); },
    // the shell's push: new props, then passes until the view is still
    push(next) {
      Object.assign(c, next);
      for (let pass = 0; pass < 30; pass++) {
        at = 0; effects = []; queue = [];
        render();
        effects.forEach(([f, deps], i) => {
          const was = lastDeps[i];
          if (!was || was.length !== deps.length || deps.some((d, k) => !Object.is(d, was[k]))) { lastDeps[i] = deps; f(); }
        });
        let view = c.viewState; for (const u of queue) view = typeof u === 'function' ? u(view) : u;
        if (view === c.viewState) return self;
        c.viewState = view;
      }
      throw new Error('the view did not come to rest');
    },
    // the user's own zoom (the toolbar's buttons and the wheel write the view like this)
    zoom(width) { c.viewState = { ...c.viewState, candleWidth: width, autoFollowLatest: false }; c.scrollStateRef.current = { ...c.scrollStateRef.current, candleWidth: width }; return self.push({}); },
  };
  return self.push({});
}
const bars = (n) => ({ length: n });
// as loadChart pushes a change: the new name with no bars, then the bars
const open = (ch, what, n) => ch.push({ ...what, candles: bars(0) }).push({ candles: bars(n) });

await test('3. after the tick chart, the hourly chart has the zoom it had before', () => {
  const ch = chart({ candles: bars(5000) });
  assert.equal(ch.view.candleWidth, 12); assert.equal(ch.candlesOnScreen, 61);
  assert.equal(ch.view.startIndex, 5000 - 61, 'anchored on the latest bars');
  ch.push({ timeframe: 'tick', candles: bars(0) }).push({ candles: bars(2) });
  assert.equal(ch.view.candleWidth, 50, 'two ticks are fitted to the panel: the widest candle');
  ch.push({ candles: bars(5) }).push({ candles: bars(40) });
  assert.equal(ch.view.candleWidth, 50);
  open(ch, { timeframe: '1h' }, 5000);
  assert.equal(ch.view.candleWidth, 12, 'the fit\'s width left with the tick chart');
  assert.equal(ch.candlesOnScreen, 61, 'not the 14 that a 50 px candle leaves');
  assert.equal(ch.view.startIndex, 5000 - 61); assert.equal(ch.view.autoFollowLatest, true);
  open(ch, { symbol: 'NASDAQ100.F' }, 5000);
  assert.equal(ch.view.candleWidth, 12, 'and stays right on the next instrument');
});
await test('3. the same for any short series, and when the bars arrive with the name', () => {
  const ch = chart({ candles: bars(5000) });
  open(ch, { timeframe: '1w' }, 31);
  near(ch.view.candleWidth, (880 * 0.92) / (31 * 1.2), 'thirty-one weekly bars fitted');
  open(ch, { symbol: 'AAPL' }, 31);
  near(ch.view.candleWidth, (880 * 0.92) / (31 * 1.2), 'another short series is fitted again');
  open(ch, { timeframe: '1h' }, 5000);
  assert.equal(ch.view.candleWidth, 12, 'the width from before the first fit');
  // a pane of the grid is given the name and the bars together
  const pane = chart({ candles: bars(5000) });
  pane.push({ timeframe: 'tick', candles: bars(3) });
  assert.equal(pane.view.candleWidth, 50);
  pane.push({ timeframe: '1h', candles: bars(5000) });
  assert.equal(pane.view.candleWidth, 12); assert.equal(pane.view.startIndex, 5000 - 61);
});
await test('3. a zoom the user made is theirs: it is not taken back', () => {
  const ch = chart({ candles: bars(5000) });
  ch.push({ timeframe: 'tick', candles: bars(0) }).push({ candles: bars(4) });
  ch.zoom(32);
  open(ch, { timeframe: '1h' }, 5000);
  assert.equal(ch.view.candleWidth, 32, 'the user\'s own width on the tick chart');
  assert.equal(ch.view.autoFollowLatest, true, 'and the new series is still anchored on its latest bars');
  // and a zoom on an ordinary chart is carried from series to series, as before
  const plain = chart({ candles: bars(5000) }).zoom(20);
  open(plain, { timeframe: '4h' }, 5000);
  assert.equal(plain.view.candleWidth, 20);
});
await test('2. another instrument starts on its own prices; another timeframe keeps the scale', () => {
  const ch = chart({ candles: bars(5000) });
  assert.equal(ch.priceScaleResets, 0, 'nothing is reset when the chart opens');
  open(ch, { timeframe: '4h' }, 5000);
  assert.equal(ch.priceScaleResets, 0, 'the same instrument on another timeframe keeps a scale the user set');
  open(ch, { symbol: 'NASDAQ100.F' }, 5000);
  assert.equal(ch.priceScaleResets, 1, 'another instrument: the price scale goes back to auto');
  ch.push({ candles: bars(5001) });
  assert.equal(ch.priceScaleResets, 1, 'a new bar of the same instrument resets nothing');
  open(ch, { priceSource: 'broker:x' }, 800);
  assert.equal(ch.priceScaleResets, 2, 'the same name from another source is another instrument');
  // a replay drives its own scroll position, but its prices are an instrument's too
  const replay = chart({ candles: bars(500), disableAutoFollow: true });
  const width = replay.view.candleWidth;
  open(replay, { symbol: 'GBP/USD' }, 500);
  assert.equal(replay.priceScaleResets, 1); assert.equal(replay.view.candleWidth, width);
});
await test('2. that reset is the Auto button\'s own', () => {
  has(prochart, /<button\s+onClick=\{handleResetYAxis\}[\s\S]{0,400}?title="Reset price scale to auto"/, 'Auto calls handleResetYAxis');
  const nav = read('../frontend/src/components/chart/interaction/useChartNavigation.ts');
  has(nav, /const handleResetYAxis = useCallback\(\(\) => \{\s*setPriceScale\(1\.0\);\s*setPriceOffset\(0\);\s*setFixedPriceCenter\(null\);\s*setFixedPriceRange\(null\);\s*\}/,
    'which leaves the dragged range');
  has(prochart, /\}, \[symbol, timeframe, priceSource, disableAutoFollow\]\);/, 'the series effect runs when the source changes too');
});

// ── 4. Bars ─────────────────────────────────────────────────────────────────────────────────────────────────────
// a canvas context that writes down what is done to it
function recorder() {
  const log = [], state = {};
  const ctx = new Proxy({}, {
    get: (_, k) => (k in state ? state[k] : (...args) => { log.push([k, ...args]); }),
    set: (_, k, v) => { state[k] = v; log.push(['=', k, v]); return true; },
  });
  return { ctx, log, state };
}
await test('4. the shell\'s "bars" is the engine\'s bars, and the frame draws them', () => {
  has(page, /<option value="bars">Bars<\/option>/, 'the page still offers Bars');
  has(controls, /"bar":"bars"/, 'and the chat\'s "switch to bars" still picks that option');
  has(mount, /\n {2}bars: 'bars',\n/); assert.ok(!/bars: 'candlestick'/.test(mount), 'no longer the candle drawing');
  has(types, /export type ChartType = [^;]*'bars'[^;]*;/);
  has(prochart, /\} else if \(chartType === 'bars'\) \{\s*(?:\/\/[^\n]*\n\s*)*renderOhlcBars\(\{\s*ctx, candles: visible\.candles, startIndex: visible\.startIndex, indexToX,\s*priceToY: mainPriceToY, candleWidth: currentCandleWidth, colors,\s*\}\);/,
    'drawn on the candles\' own pane, from the candles on screen');
});
await test('4. a bar is a stem, the open to the left and the close to the right, with no body', async () => {
  const { renderOhlcBars, ohlcBarMeasures } = await load('src/components/chart/renderers/ohlcBarRenderer.ts');
  const candles = [
    { time: 1, open: 10, high: 14, low: 9, close: 13 },      // up
    { time: 2, open: 13, high: 13.5, low: 11, close: 11.5 }, // down
    { time: 3, open: 12, high: 12, low: 12, close: 12 },     // flat: a dash
  ];
  const y = (p) => 200 - p * 10, x = (i, s) => (i - s) * 12 + 6;
  const { ctx, log } = recorder();
  renderOhlcBars({ ctx, candles, startIndex: 100, indexToX: x, priceToY: y, candleWidth: 10, colors: { bullish: 'UP', bearish: 'DOWN' } });
  const { tick, line } = ohlcBarMeasures(10);
  assert.deepEqual([tick, line], [3.5, 2]);
  assert.ok(!log.some(([k]) => /fillRect|strokeRect|^fill$|rect|arc/.test(k)), 'no body is drawn: ' + log.map(([k]) => k).join(' '));
  // split what was drawn into bars: beginPath … stroke
  const drawn = []; let cur = null, colour = null, width = null;
  for (const [k, a, b] of log) {
    if (k === '=' && a === 'strokeStyle') colour = b;
    else if (k === '=' && a === 'lineWidth') width = b;
    else if (k === 'beginPath') cur = { colour, segs: [] };
    else if (k === 'moveTo') cur.from = [a, b];
    else if (k === 'lineTo') cur.segs.push([cur.from, [a, b]]);
    else if (k === 'stroke') drawn.push(cur);
  }
  assert.equal(width, 2); assert.equal(drawn.length, 3, 'one stroke for each bar');
  assert.deepEqual(drawn.map((d) => d.colour), ['UP', 'DOWN', 'UP'], 'the colour of its direction (a flat bar counts as up, as a flat candle does)');
  drawn.forEach((d, i) => {
    const c = candles[i], cx = x(100 + i, 100);
    assert.equal(d.segs.length, 3, 'three lines');
    const [stem, opn, cls] = d.segs;
    assert.deepEqual(stem, [[cx, y(c.high) - line / 2], [cx, y(c.low) + line / 2]], 'the stem from the high to the low');
    assert.deepEqual(opn, [[cx - tick, y(c.open)], [cx, y(c.open)]], 'the open, left of the stem');
    assert.deepEqual(cls, [[cx, y(c.close)], [cx + tick, y(c.close)]], 'the close, right of the stem');
  });
  // at every zoom the ticks of neighbouring bars stay apart, and the line is 1 to 3 px
  for (const w of [1, 2, 3, 5, 12, 30, 50]) {
    const m = ohlcBarMeasures(w);
    assert.ok(m.line >= 1 && m.line <= 3, 'line at ' + w);
    assert.ok(w < 2.5 || 2 * m.tick < w * 1.2, `ticks of neighbours meet at width ${w}`);
  }
  // an odd line sits on the middle of a pixel
  const thin = recorder();
  renderOhlcBars({ ctx: thin.ctx, candles: candles.slice(0, 1), startIndex: 0, indexToX: () => 20.2, priceToY: y, candleWidth: 4, colors: { bullish: 'UP', bearish: 'DOWN' } });
  assert.equal(ohlcBarMeasures(4).line, 1);
  assert.equal(thin.log.find(([k]) => k === 'moveTo')[1], 20.5);
});

// ── 5. the legend's row and its buttons ─────────────────────────────────────────────────────────────────────────
// the row as the renderer builds it, in a fixed-pitch face (0.6 of the font size a character)
const rowWidth = (items) => (compact, px) => items.reduce((w, [label, value]) =>
  w + ((compact ? label[0] + ':' : label + ' ').length + value.length) * 0.6 * px + (compact ? 8 : 16), 12);
const nasdaq = rowWidth([['Open:', '27,008.25'], ['High:', '27,047.50'], ['Low:', '26,953.25'], ['Close:', '▲ 27,019.25'], ['Vol:', '4.9K']]);
await test('5. the row is fitted to the plot, and is as it was wherever it fits', async () => {
  const { fitLegendRow, legendControlsLeft, LEGEND_CONTROLS_WIDTH, LEGEND_CONTROLS_GAP } = await load('src/components/chart/renderers/legendFit.ts');
  const room = (plot) => plot - LEGEND_CONTROLS_GAP - LEGEND_CONTROLS_WIDTH;
  assert.deepEqual(fitLegendRow(nasdaq, room(880), 13, 8), { compact: false, fontPx: 13 }, 'a 1700-wide window: the words, full size');
  assert.ok(nasdaq(false, 13) > 466, 'the row is wider than the plot of a 1280-wide window (' + Math.round(nasdaq(false, 13)) + ' against 466)');
  const fit = fitLegendRow(nasdaq, room(466), 13, 8);
  assert.equal(fit.compact, true, 'there it is drawn compact');
  assert.ok(nasdaq(true, fit.fontPx) <= room(466), 'and ends inside the plot with room for its buttons');
  assert.ok(fit.fontPx === 13 || nasdaq(true, fit.fontPx + 1) > room(466), 'at the largest size that fits');
  assert.ok(fit.fontPx >= 8);
  assert.deepEqual(fitLegendRow(nasdaq, 100, 13, 8), { compact: true, fontPx: 8 }, 'never smaller than the smallest size');
  // the buttons: after the row, never outside the chart
  assert.equal(legendControlsLeft(642, 957), 648, 'a wide chart: where they were');
  assert.equal(legendControlsLeft(642, 537), 537 - LEGEND_CONTROLS_WIDTH, 'a row wider than the chart: the buttons stay in it');
  assert.equal(legendControlsLeft(295, 281), 241);
  assert.equal(legendControlsLeft(100, 30), LEGEND_CONTROLS_GAP, 'and never left of the chart');
});
await test('5. the renderer draws the row that way', async () => {
  globalThis.window ??= {};
  const { renderCrosshair } = await load('src/components/chart/renderers/crosshairRenderer.ts');
  const candle = { time: 1796338800000, open: 27008.25, high: 27047.5, low: 26953.25, close: 27019.25, volume: 4900 };
  const price = (p) => p.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  function row(width, axis) {
    const texts = []; let font = '', widthSaid = null;
    const state = {};
    const ctx = new Proxy({}, {
      get: (_, k) => k === 'measureText' ? (s) => ({ width: String(s).length * 0.6 * parseFloat(font) })
        : k === 'fillText' ? (s, x, y) => { texts.push({ s: String(s), x, y, px: parseFloat(font) }); }
        : k in state ? state[k] : () => {},
      set: (_, k, v) => { if (k === 'font') font = v; state[k] = v; return true; },
    });
    renderCrosshair({ ctx, dimensions: { width, height: 573 }, dpr: 1, candles: [candle], colors: { text: '#fff', bullish: 'UP', bearish: 'DOWN' },
      viewState: { startIndex: 0, candleWidth: 12, autoFollowLatest: true }, indicatorData: null, indicators: {}, indicatorHeightRatio: 0.15,
      showOHLC: true, isDesktop: true, PRICE_AXIS_WIDTH: axis, TIME_AXIS_HEIGHT: 28, PRICE_LABEL_FONT: '12px x', TIME_LABEL_FONT: '12px x',
      crosshair: null, isScrolling: false, scrollState: { startIndex: 0, candleWidth: 12 }, isDraggingHandle: false, isHoveredSLTP: false,
      sessionControlHovered: false, isSyncedUpdate: false, hoveredEvent: null,
      currentOhlcTextWidth: 0, currentBbTextEndX: 0, currentMaTextEndX: 0, currentVwapTextEndX: 0, currentVpTextEndX: 0, currentVolTextEndX: 0,
      overlayLabelEndXPrev: {}, subplotLabelEndXPrev: {},
      getVisibleCandles: () => ({ candles: [candle], startIndex: 0, endIndex: 1, visibleCount: 60, totalWithFuture: 60, candleWidth: 12 }),
      getPriceRange: () => ({ min: 26900, max: 27100, range: 200 }), yToPrice: () => 0, xToIndex: () => 0, indexToX: () => 0,
      formatPrice: price, formatTime: String, formatDate: String,
      callbacks: { setOhlcTextWidth: (w) => { widthSaid ??= w; }, setBbTextEndX() {}, setMaTextEndX() {}, setVwapTextEndX() {}, setVpTextEndX() {},
        setVolTextEndX() {}, setOverlayLabelEndX() {}, setSubplotLabelEndX() {} } });
    const first = texts.filter((t) => t.y === 12);
    const last = first.at(-1);
    return { words: first.map((t) => t.s), px: first[0].px, textEnd: last.x + last.s.length * 0.6 * last.px, rowEnd: widthSaid };
  }
  const wide = row(957, 77);
  assert.deepEqual(wide.words, ['Open: ', '27,008.25', 'High: ', '27,047.50', 'Low: ', '26,953.25', 'Close: ', '▲ 27,019.25', 'Vol: ', '4.9K'], 'a wide chart: the row as it was');
  assert.equal(wide.px, 13);
  const narrow = row(537, 71);     // the chart beside the ticket in a 1280-wide window
  assert.deepEqual(narrow.words, ['O:', '27,008.25', 'H:', '27,047.50', 'L:', '26,953.25', 'C:', '▲ 27,019.25', 'V:', '4.9K'], 'a narrow plot: compact, nothing left out');
  const plot = 537 - 71;
  assert.ok(narrow.textEnd <= plot, `the row ends inside the plot (${Math.round(narrow.textEnd)} of ${plot})`);
  assert.ok(narrow.rowEnd + 6 + 40 <= plot, `and its buttons after it (${Math.round(narrow.rowEnd + 46)} of ${plot})`);
  assert.ok(narrow.px <= 13 && narrow.px >= 8);
  // below 500 px the phone's row is untouched
  const phone = row(281, 71);
  assert.deepEqual(phone.words.filter((_, i) => i % 2 === 0), ['O:', 'H:', 'L:', 'C:']);
  has(crosshair, /const fit = fitLegendRow\(widthAt, chartW - LEGEND_CONTROLS_GAP - LEGEND_CONTROLS_WIDTH, 13, 8\);/);
  has(prochart, /left: showOHLC \? legendControlsLeft\(ohlcTextWidth \|\| 295, dimensions\.width\) : 6,/, 'the buttons are placed by the same rule');
});

const bad = results.filter((r) => !r).length;
if (bad) { console.log(`test_chart_view_rules.mjs: ${bad} of ${results.length} blocks FAILED`); process.exitCode = 1; }
else console.log(`test_chart_view_rules.mjs: ok (${results.length} blocks)`);
