// What a chart writes with follows the chart's own background, not the app's theme.
// The chart uses the saved appearance (the default candle borders
// and wicks, black; pale green bodies; the background switched between white and black in the dark app) and the
// "Intraday Levels" script the assistant wrote for it (labels four fifths see-through with textcolor=color.black).
import fs from 'node:fs';
import assert from 'node:assert/strict';
import test from 'node:test';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const root = new URL('../', import.meta.url);
const frontend = new URL('frontend/', root);
const { buildSync } = createRequire(new URL('package.json', frontend))('esbuild');
const load = async (entry) => {
  const { outputFiles: [compiled] } = buildSync({
    absWorkingDir: fileURLToPath(frontend), entryPoints: [entry],
    bundle: true, platform: 'node', format: 'esm', write: false,
  });
  return import('data:text/javascript;base64,' + Buffer.from(compiled.text).toString('base64'));
};
const { inkOn, dimInkOn, readable, scriptText, candleInks, chartInks, controlsOn, parseColour, contrast, over, MIN_CONTRAST, SEEN_CONTRAST } =
  await load('src/components/chart/renderers/chartInk.ts');
const { legendColour, customOverlayLabels } = await load('src/components/chart/renderers/legendLabel.ts');

const rgb = (c) => ({ ...parseColour(c), a: 1 });
const on = (colour, ground) => contrast(over(parseColour(colour), rgb(ground)), rgb(ground));

// Pine's own colours as the engine writes them (pinets: je), and color.new(c, 80) as it hands one over
const PINE = { black: '#363A45', white: '#FFFFFF', teal: '#089981', orange: '#FF9800', blue: '#2962FF', gray: '#787B86', yellow: '#FDD835', red: '#F23645' };
const faint = (c) => c + '33';

// the appearance as saved: getDefaultSettings' borders and wicks, his bodies, his axis labels
const saved = (background) => ({
  background, grid: '#9ca3af', text: '#ffffff', textDim: '#666666',   // text and textDim as the dark app's theme gave them
  bullish: '#a5d6a7', bearish: '#c8e6c9', bullishBorder: '#000000', bearishBorder: '#000000',
  bullishWick: '#000000', bearishWick: '#000000', crosshair: '#6b7280', priceLine: '#3b82f6', axisLabel: '#787b86', axisLine: '#666666',
});

test('the text colour is black on a light background and white on a dark one', () => {
  for (const bg of ['#ffffff', '#fff', '#fbfbfa', '#e0e3eb', 'rgb(255, 255, 255)', 'rgba(250,250,250,1)', '#FFEB3B', '#a5d6a7'])
    assert.equal(inkOn(bg), '#000000', bg);
  for (const bg of ['#000000', '#000', '#212121', '#131722', '#1e293b', 'rgb(0,0,0)', '#17212B', '#311B92'])
    assert.equal(inkOn(bg), '#ffffff', bg);
  // whichever of the two reads better, on any background
  for (const bg of ['#808080', '#777777', '#2962FF', '#FF9800', '#089981', '#5a5a5a', '#9a9a9a']) {
    const ink = inkOn(bg), other = ink === '#000000' ? '#ffffff' : '#000000';
    assert.ok(on(ink, bg) >= on(other, bg), `${bg}: ${ink} ${on(ink, bg).toFixed(2)} against ${other} ${on(other, bg).toFixed(2)}`);
  }
  // a background this cannot read counts as dark, as the chart's other rules take it
  for (const bg of ['var(--bg)', '', undefined, null, 'white']) assert.equal(inkOn(bg), '#ffffff', String(bg));
  assert.equal(dimInkOn('#ffffff'), '#999999');
  assert.equal(dimInkOn('#000000'), '#666666');
});

test('the quiet ink can be told from the background, on every grey of the Appearance palette', () => {
  // the two greys the chart has always used, where they can be seen: nothing changes on the usual charts
  for (const [bg, grey] of [['#ffffff', '#999999'], ['#fbfbfa', '#999999'], ['#000000', '#666666'], ['#212121', '#666666'], ['#131722', '#666666'], ['#191d24', '#666666']])
    assert.equal(dimInkOn(bg), grey, bg);
  // the palette's own greys: the usual grey is the background's twin there (1.0 to 1.5 to 1)
  for (const bg of ['#434651', '#5d606b', '#787b86', '#9598a1', '#b2b5be', '#d1d4dc', '#808080', '#666666', '#999999', '#f23645', '#089981', '#2962ff']) {
    const got = dimInkOn(bg);
    assert.match(got, /^#[0-9a-f]{6}$/, bg);
    assert.ok(on(got, bg) >= MIN_CONTRAST, `${bg}: ${got} at ${on(got, bg).toFixed(2)}`);
  }
  assert.equal(dimInkOn('#d1d4dc'), '#666666');    // a light grey: the darker of the two
  assert.equal(dimInkOn('#434651'), '#999999');    // a dark grey: the lighter
  assert.equal(dimInkOn('var(--bg)'), '#666666');
});

test('a white chart in the dark app writes in black: the text colour is the background\'s, not the theme\'s', () => {
  const white = chartInks(saved('#ffffff'));
  assert.equal(white.text, '#000000');
  assert.equal(white.textDim, '#999999');
  // nothing else of a chart that could be read is touched: his white chart is drawn as it was
  const { text, textDim, ...rest } = white;
  const { text: _t, textDim: _d, ...before } = saved('#ffffff');
  assert.deepEqual(rest, before);
});

test('a black chart writes in white, and its candles have their wicks again', () => {
  const black = chartInks(saved('#000000'));
  assert.equal(black.text, '#ffffff');
  assert.equal(black.textDim, '#666666');
  // a wick that cannot be told from the background takes its candle's body colour
  assert.equal(black.bullishWick, '#a5d6a7');
  assert.equal(black.bearishWick, '#c8e6c9');
  // the body can be seen, so the border is left as it was saved
  assert.equal(black.bullishBorder, '#000000');
  assert.equal(black.bearishBorder, '#000000');
  // a body colour, the grid, the axis labels and the crosshair are his
  for (const k of ['bullish', 'bearish', 'grid', 'axisLabel', 'crosshair', 'background']) assert.equal(black[k], saved('#000000')[k], k);
  // the Terminal's own dark background with the default black wicks: 1.3 to 1, not seen
  assert.ok(on('#000000', '#212121') < SEEN_CONTRAST);
  assert.equal(chartInks(saved('#212121')).bullishWick, '#a5d6a7');
});

test('a candle whose body cannot be seen keeps an outline: wick and border in the chart\'s ink', () => {
  // a hollow candle on white (white body, black outline), the background then switched to black: nothing to mend
  const hollow = { ...saved('#000000'), bullish: '#ffffff', bearish: '#ffffff' };
  assert.equal(chartInks(hollow).bullishWick, '#ffffff');
  assert.equal(chartInks(hollow).bullishBorder, '#000000');
  // body, border and wick all the background's colour: the outline is the ink, the body is left
  const gone = { ...saved('#000000'), bullish: '#000000', bearish: '#050505' };
  const mended = chartInks(gone);
  assert.deepEqual([mended.bullishWick, mended.bullishBorder, mended.bearishWick, mended.bearishBorder], ['#ffffff', '#ffffff', '#ffffff', '#ffffff']);
  assert.deepEqual([mended.bullish, mended.bearish], ['#000000', '#050505']);
  const goneOnWhite = chartInks({ ...saved('#ffffff'), bullish: '#ffffff', bullishBorder: '#fdfdfd', bullishWick: '#ffffff' });
  assert.deepEqual([goneOnWhite.bullishWick, goneOnWhite.bullishBorder], ['#000000', '#000000']);
  // colours that can be seen are never touched, and the same object comes back when nothing is
  const fine = { bullish: '#22c55e', bearish: '#ef4444', bullishBorder: '#16a34a', bearishBorder: '#dc2626', bullishWick: '#22c55e', bearishWick: '#ef4444' };
  for (const bg of ['#212121', '#000000', '#ffffff']) assert.equal(candleInks(fine, bg), fine, bg);
  assert.equal(candleInks(fine, 'var(--bg)'), fine);
  // a colour the rule cannot read is left as it is
  assert.equal(candleInks({ ...fine, bullishWick: 'black' }, '#000000').bullishWick, 'black');
});

test('axis labels keep the colour chosen while it can be read', () => {
  for (const bg of ['#ffffff', '#000000', '#212121']) assert.equal(chartInks(saved(bg)).axisLabel, '#787b86', bg);
  const black = chartInks({ ...saved('#000000'), axisLabel: '#000000' }).axisLabel;
  assert.notEqual(black, '#000000');
  assert.ok(on(black, '#000000') >= MIN_CONTRAST, black);
  const white = chartInks({ ...saved('#ffffff'), axisLabel: '#f5f5f5' }).axisLabel;
  assert.ok(on(white, '#ffffff') >= MIN_CONTRAST, white);
});

test('the legend\'s names are read on a white chart in the dark app', () => {
  const background = '#ffffff';
  const { text } = chartInks(saved(background));
  // as it was: the rule moved a name towards the dark app's white, on white
  for (const c of ['#FF9800', '#4fc3f7', '#f59e0b', '#a5d6a7'])
    assert.equal(legendColour(c, background, '#ffffff'), '#ffffff', c + ' was written white on white');
  // as it is: towards black, as far as it takes and no further, the hue kept
  for (const c of ['#FF9800', '#4fc3f7', '#f59e0b', '#a5d6a7', '#FFEB3B', '#dfe6e9', '#ffeaa7', '#ffffff']) {
    const got = legendColour(c, background, text);
    assert.notEqual(got.toLowerCase(), '#ffffff', c);
    assert.ok(on(got, background) >= MIN_CONTRAST, `${c} became ${got}: ${on(got, background).toFixed(2)}`);
  }
  const orange = parseColour(legendColour('#FF9800', background, text));
  assert.ok(orange.r > orange.g && orange.g > orange.b, 'still an orange: ' + JSON.stringify(orange));
  const green = parseColour(legendColour('#a5d6a7', background, text));   // the Close figure in his body colour
  assert.ok(green.g > green.r && green.g > green.b, 'still a green: ' + JSON.stringify(green));
  // a study that plots nothing is named in the chart's text colour, which is now black there
  const named = customOverlayLabels([{ id: 'p', name: 'Table only', display: 'overlay', kind: 'pine', data: [] }], 0, String, background, text);
  assert.equal(named[0].color, '#000000');
  // and on his black chart nothing that could be read is changed
  for (const c of ['#FF9800', '#4fc3f7', '#f59e0b', '#a5d6a7', '#2962FF'])
    assert.equal(legendColour(c, '#000000', chartInks(saved('#000000')).text), c, c);
});

test('a script\'s writing on a see-through label is read on the chart it stands on', () => {
  // label.new(..., color=color.new(color.teal, 80), textcolor=color.black)
  for (const fill of [faint(PINE.teal), faint(PINE.orange), 'rgba(8, 153, 129, 0.2)']) {
    assert.ok(on(PINE.black, '#000000') < MIN_CONTRAST);
    assert.equal(scriptText(PINE.black, fill, '#000000'), '#ffffff', fill + ' on a black chart');
    assert.equal(scriptText(PINE.black, fill, '#212121'), '#ffffff', fill + ' on the dark chart');
    assert.equal(scriptText(PINE.black, fill, '#ffffff'), PINE.black, fill + ' on a white chart');
    // and the other way round: white words on the same label, the chart then made white
    assert.equal(scriptText(PINE.white, fill, '#ffffff'), '#000000', fill);
    assert.equal(scriptText(PINE.white, fill, '#000000'), PINE.white, fill);
  }
});

test('writing on the chart itself: a label with no body, words beside a shape, a box, a table', () => {
  // the engine's defaults: a label's words white, a box's and a table cell's black
  assert.equal(scriptText('#FFFFFF', '', '#ffffff'), '#000000');
  assert.equal(scriptText('#FFFFFF', '', '#000000'), '#FFFFFF');
  assert.equal(scriptText('#000000', null, '#000000'), '#ffffff');
  assert.equal(scriptText('#000000', undefined, '#ffffff'), '#000000');
  assert.equal(scriptText('#000000', '#2962FF26', '#212121'), '#ffffff');           // a box 85% see-through, its default words
  assert.equal(scriptText(PINE.yellow, '', '#ffffff'), '#000000');                 // yellow words on white
  for (const c of [PINE.red, PINE.teal, PINE.blue, PINE.gray, PINE.orange]) assert.equal(scriptText(c, '', '#000000'), c, c);
  for (const c of [PINE.red, PINE.teal, PINE.blue, PINE.gray]) assert.equal(scriptText(c, '', '#ffffff'), c, c);
  // a table cell with no colour of its own on a see-through table, and on the chart
  assert.equal(scriptText('#000000', '', '#000000', '#00000000'), '#ffffff');
  assert.equal(scriptText('#000000', '', '#000000', ''), '#ffffff');
});

test('how faint a script made its words is the script\'s: hidden words stay hidden, a watermark stays a watermark', () => {
  // color.new(color.white, 100): words a script hides by making them wholly see-through
  for (const bg of ['#ffffff', '#000000', '#212121']) {
    const hidden = scriptText('#FFFFFF00', '', bg);
    assert.equal(parseColour(hidden).a, 0, bg + ': ' + hidden);
    assert.equal(parseColour(scriptText('#08998100', '', bg)).a, 0);
  }
  // a grey watermark at a fifth of its strength reads as a grey on either chart: left as it is
  for (const bg of ['#ffffff', '#000000']) assert.equal(scriptText('#787B8633', '', bg), '#787B8633', bg);
  // black words at half strength: left on a white chart; on a black one white, and still at half strength
  assert.equal(scriptText('#363A4580', '', '#ffffff'), '#363A4580');
  const lifted = parseColour(scriptText('#363A4580', '', '#000000'));
  assert.deepEqual([lifted.r, lifted.g, lifted.b], [255, 255, 255]);
  assert.ok(Math.abs(lifted.a - 0x80 / 255) < 0.002, String(lifted.a));
  assert.equal(scriptText('rgba(255, 255, 255, 0.3)', '#08998133', '#ffffff'), 'rgba(0, 0, 0, 0.3)');
  // solid words are black or white outright, as before
  assert.equal(scriptText('#363A45', '#08998133', '#000000'), '#ffffff');
});

test('a label\'s words are read on what the script itself put under them', () => {
  // white words set in a navy box of the script's own, on a white chart: the box is the ground, the words stay
  assert.equal(scriptText('#FFFFFF', '', '#ffffff', '#17212B', ''), '#FFFFFF');
  assert.equal(scriptText('#FFFFFF', '', '#ffffff', '', ''), '#000000');
  // black words in a pale box of the script's own, on a black chart
  assert.equal(scriptText('#000000', '', '#000000', '#FFF3E0', ''), '#000000');
  // under a see-through box and a see-through bar colour the chart still shows: the words are read on all three
  assert.equal(scriptText('#363A45', '', '#000000', '#2962FF26', '#08998120'), '#ffffff');
  assert.equal(scriptText('#363A45', '', '#ffffff', '#2962FF26', '#08998120'), '#363A45');
  // the label's own see-through body over the script's solid box: the box is the script's ground
  assert.equal(scriptText('#FFFFFF', '#08998133', '#ffffff', '#17212B'), '#FFFFFF');
});

test('a pairing of the script\'s own is left: writing on a fill that is half opaque or more', () => {
  // white on the engine's default blue label; white on orange, on yellow: TradingView's own looks, however faint
  for (const fill of [PINE.blue, PINE.orange, PINE.yellow, PINE.teal, PINE.orange + '80', 'rgba(255,152,0,0.5)'])
    for (const bg of ['#ffffff', '#000000', '#212121']) assert.equal(scriptText(PINE.white, fill, bg), PINE.white, fill + ' on ' + bg);
  // the navy table a script names: its cells' words are the script's, on any chart (the fill is never changed here)
  for (const bg of ['#ffffff', '#000000']) {
    assert.equal(scriptText('#FFFFFF', '', bg, '#17212B'), '#FFFFFF', bg);
    assert.equal(scriptText('#000000', '', bg, '#17212B'), '#000000', bg);         // a poor pairing, and the script's
    assert.equal(scriptText('#000000', '#17212B', bg, ''), '#000000', bg);
  }
  // two see-through layers that together cover more than half are the script's ground too
  assert.equal(scriptText(PINE.black, '#08998166', '#000000', '#08998166'), PINE.black);
  assert.equal(scriptText(PINE.black, '#08998133', '#000000', '#08998133'), '#ffffff');
});

test('writing that can be read is never changed, and what the rule cannot read is left', () => {
  const solid = Object.values(PINE).concat(['#d1d4dc', '#1e293b', '#22c55e', '#ef4444', '#3b82f6', '#f59e0b']);
  const colours = solid.concat(solid.map((c) => c + '80'), solid.map((c) => c + '26'));
  for (const bg of ['#ffffff', '#000000', '#212121', '#131722', '#fbfbfa', '#787b86', '#b2b5be'])
    for (const fill of ['', faint(PINE.teal), faint(PINE.orange), '#2962FF1A'])
      for (const c of colours) {
        const ground = fill ? over(parseColour(fill), rgb(bg)) : rgb(bg);
        const got = scriptText(c, fill, bg), was = parseColour(c), is = parseColour(got);
        // a hue that can be read is never touched; one that cannot is black or white; the strength is always the script's
        if (contrast({ ...was, a: 1 }, ground) >= MIN_CONTRAST) assert.equal(got, c, `${c} on ${fill || 'the chart'} over ${bg}`);
        else assert.ok([0, 255].includes(is.r) && is.r === is.g && is.g === is.b, `${c} on ${fill || 'the chart'} over ${bg} became ${got}`);
        assert.ok(Math.abs(is.a - was.a) < 0.002, `${c} became ${got}: its strength changed`);
        assert.ok(contrast({ ...is, a: 1 }, ground) >= MIN_CONTRAST, `${got} on ${fill || 'the chart'} over ${bg}`);
      }
  assert.equal(scriptText('red', '', '#000000'), 'red');
  assert.equal(scriptText('#363A45', 'teal', '#000000'), '#363A45');
  assert.equal(scriptText('#363A45', faint(PINE.teal), 'var(--bg)'), '#363A45');
  assert.equal(scriptText('#363A45', faint(PINE.teal), undefined), '#363A45');
  assert.equal(readable('', '#000000', '#ffffff'), '#ffffff');
  assert.equal(readable('#2962FF', '#212121', '#ffffff'), '#2962FF');
});

test('the mount, the legend, the script renderer and the zoom pill use the rule, and the bundle holds it', () => {
  const read = (p) => fs.readFileSync(new URL(p, root), 'utf8');
  const mount = read('frontend/src/mount.tsx');
  assert.match(mount, /import \{ chartInks \} from '@\/components\/chart\/renderers\/chartInk';/);
  assert.match(mount, /if \(!hasSavedAppearance \|\| !c \|\| !ch\) return base;\n    return chartInks\(\{\n      \.\.\.base,\n      background: ch\.backgroundColor,/);
  assert.match(mount, /return chartInks\(\{\n      \.\.\.base,\n      background: chartColor\('--terminal-chart-bg', base\.background\),/);
  const legend = read('frontend/src/components/chart/renderers/crosshairRenderer.ts');
  assert.match(legend, /const ink = \(colour: string\) => legendColour\(colour, colors\.background, colors\.text\);/);
  assert.match(legend, /const changeColor = ink\(isBullish \? colors\.bullish : colors\.bearish\);/);
  assert.match(legend, /ctx\.fillStyle = ink\(seg\.color\);/);
  // no colour of the legend is set without the rule but the chart's own text colour
  const body = legend.slice(legend.indexOf('function renderInfoLegend('), legend.indexOf('// Sync overlay label end positions to state'));
  const bare = [...body.matchAll(/ctx\.fillStyle = ([^;]+);/g)].map((m) => m[1]).filter((v) => !/^ink\(|^colors\.text$|^item\.color$|^maLabelColor$/.test(v));
  assert.deepEqual(bare, []);
  const pine = read('frontend/src/components/chart/renderers/pineRenderer.ts');
  assert.equal((pine.match(/wordsColour\(/g) || []).length, 8);                    // its definition and seven writings
  assert.match(pine, /ctx\.fillStyle = wordsColour\(cell\.text_color, cell\.bgcolor, area, table\.bgcolor\);/);
  assert.match(pine, /pane: false, ground: cx\.colors\.background \};/);
  assert.match(pine, /const under = area\.ground && label\.yloc !== 'above' && label\.yloc !== 'below' \? underLabel\(v, label\.x, label\.y\) : null;/);
  assert.match(pine, /drawLabel\(cx, v\.labels\[l\], view, area, v\);/);
  assert.match(pine, /ctx\.fillStyle = cx\.colors\.background \? readable\(own, cx\.colors\.background, light \? '#000000' : '#ffffff'\) : own;/);
  assert.doesNotMatch(pine, /ctx\.fillStyle = (box\.text_color|cell\.text_color|mark\.textcolor \|\| colour);/);
  const chart = read('frontend/src/components/chart/ProChart.tsx');
  assert.match(chart, /colors: \{ textDim: colors\.textDim, grid: colors\.grid, background: colors\.background, text: colors\.text \},/);
  assert.match(chart, /const isDark = inkOn\(colors\.background\) === '#ffffff';/);
  // what the chart writes straight onto its background in a colour of its own: the panes' names and values, the levels
  assert.match(chart, /const onChart = \(colour: string\) => readable\(colour, colors\.background, colors\.text\);/);
  assert.equal((chart.match(/ctx\.fillStyle = onChart\(/g) || []).length, 31);      // 25, and the six panes' scale figures
  assert.doesNotMatch(chart, /ctx\.fillStyle = '(#d1d5db|#6b7280)';/);
  const panes = read('frontend/src/components/chart/renderers/subplotRenderer.ts');
  assert.equal((panes.match(/paneInk\(cx, /g) || []).length, 7);
  assert.doesNotMatch(panes, /ctx\.fillStyle = ('#d1d5db'|opts\.color|line\.color);/);
  // the words on the position's see-through buttons, and the price scale's Auto
  const positions = read('frontend/src/components/chart/renderers/positionRenderer.ts');
  assert.equal((positions.match(/ctx\.fillStyle = words\('rgba\(255,255,255,0\.\d+\)', 'rgba\(/g) || []).length, 3);
  assert.match(chart, /background: colors\.background,\n        \},\n        selectedPositionId:/);
  const auto = chart.slice(chart.indexOf('Y-axis free mode indicator'), chart.indexOf('TradingView-style resize handle for indicator panels'));
  assert.match(auto, /style=\{\{ color: colors\.text \}\}/);
  assert.doesNotMatch(auto, /text-primary|text-foreground/);
  const pill = chart.slice(chart.indexOf('TradingView-style navigation buttons'), chart.indexOf('Y-axis free mode indicator'));
  assert.match(pill, /color: colors\.text,/);
  assert.doesNotMatch(pill, /text-muted-foreground|text-foreground/);
  // the bundle the Terminal serves was built from this source: the pill's ink, and the script renderer's kept colours
  const bundle = read('lse_terminal/ui/static/chart/chart.js');
  assert.match(bundle, /transform:"translateX\(-50%\)",color:[\w$]+\.text\b/, 'chart.js was not rebuilt (the zoom pill)');
  assert.match(bundle, /\.size>400&&[\w$]+\.clear\(\)/, 'chart.js was not rebuilt (the script renderer)');
  assert.match(bundle, /title:"Reset price scale to auto"/);
  assert.match(bundle, /style:\{color:[\w$]+\.text\},title:"Reset price scale to auto"/, 'chart.js was not rebuilt (the Auto button)');
});

test('every chart the page draws holds the rule: the bar replay, the panes of a multi-chart layout, one source of colours', () => {
  const read = (p) => fs.readFileSync(new URL(p, root), 'utf8');
  // The bar replay (BACKTEST, MANUAL) draws with a copy of the chart. What ProChart.tsx holds, it holds: the same
  // twenty-five writings, the same contexts, the same pill and Auto.
  const chart = read('frontend/src/components/chart/ProChart.tsx');
  const replay = read('frontend/src/components/chart/BTChart.tsx');
  assert.match(replay, /import \{ inkOn, readable \} from "\.\/renderers\/chartInk";/);
  assert.match(replay, /const isDark = inkOn\(colors\.background\) === '#ffffff';/);
  assert.match(replay, /const onChart = \(colour: string\) => readable\(colour, colors\.background, colors\.text\);/);
  const written = (source) => [...source.matchAll(/ctx\.fillStyle = onChart\(([^;]+)\);/g)].map((m) => m[1]).sort();
  assert.equal(written(replay).length, 31);
  assert.deepEqual(written(replay), written(chart));              // name for name what the main chart holds to the rule
  assert.doesNotMatch(replay, /ctx\.fillStyle = '(#d1d5db|#6b7280)';/);
  // the legend's small toolbar (hide, settings, remove, more) stands on a card, as the main chart's does: its icons
  // are the theme's, and on the bare chart they were the theme's grey on a white chart and gone under a pointer
  const card = /<div className="flex items-center gap-\[3px\] ml-1\.5 rounded-\[4px\] border border-border bg-card px-\[2px\] shadow-md" style=\{\{ height: 20 \}\}>/g;
  assert.equal((replay.match(card) || []).length, 2);
  assert.doesNotMatch(replay, /<div className="flex items-center gap-\[3px\] ml-1\.5" style=/);
  assert.match(replay, /colors: \{ textDim: colors\.textDim, grid: colors\.grid, background: colors\.background, text: colors\.text \},/);
  assert.match(replay, /background: colors\.background,\n        \},\n        selectedPositionId:/);
  const auto = replay.slice(replay.indexOf('Y-axis free mode indicator'), replay.indexOf('TradingView-style resize handle for indicator panels'));
  assert.match(auto, /style=\{\{ color: colors\.text \}\}/);
  assert.doesNotMatch(auto, /text-primary|text-foreground/);
  const pill = replay.slice(replay.indexOf('TradingView-style navigation buttons'), replay.indexOf('Y-axis free mode indicator'));
  assert.match(pill, /color: colors\.text,/);
  assert.doesNotMatch(pill, /text-muted-foreground|text-foreground/);
  // the replay's colours, on both of its paths (colours handed in, and the saved appearance), go through chartInks
  const replayColours = read('frontend/src/components/chart/BTCandlestickChart.tsx');
  assert.match(replayColours, /import \{ chartInks, inkOn \} from '\.\/renderers\/chartInk';/);
  assert.equal((replayColours.match(/return chartInks\(\{\n        background: (bg|savedBg),/g) || []).length, 2);
  assert.match(replayColours, /<ProChart\n\s+candles=\{chartCandles\}\n\s+livePrice=\{displayPrice\}\n\s+symbol=\{formatPairForSymbol\(pair\)\}\n\s+colors=\{proChartColors\}/);
  assert.match(replayColours, /const bgIsLight = inkOn\(bg\) === '#000000';/);
  assert.match(replayColours, /const savedBgIsLight = inkOn\(savedBg\) === '#000000';/);
  assert.doesNotMatch(replayColours, /isLightBackground/);
  // the pane while it loads or has nothing, and the loading bar: the chart's ground and ink
  assert.match(replayColours, /const paneStyle = paneGround \? \{ background: paneGround, color: inkOn\(paneGround\) \} : undefined;/);
  assert.equal((replayColours.match(/h-full bg-background( gap-3)?" style=\{paneStyle\}/g) || []).length, 2);
  assert.match(replayColours, /transparent, \$\{proChartColors\?\.text \|\| 'var\(--primary\)'\}, transparent\)/);
  // each pane's timeframe badge in the replay's multi-chart layout
  const replayGrid = read('frontend/src/components/backtesting/BacktestMultiChart.tsx');
  assert.match(replayGrid, /style=\{isSelected \? controlsOn\(customColors\?\.backgroundColor\)\.solid : controlsOn\(customColors\?\.backgroundColor\)\.bare\}/);
  assert.doesNotMatch(replayGrid, /text-primary-foreground|bg-muted\/80/);
  const paths = replayColours.slice(replayColours.indexOf('const proChartColors = (() => {'), replayColours.indexOf('const displayPrice'));
  assert.doesNotMatch(paths, /return \{\n/);
  // what the replay's page lays over the chart while a stop and a target are set: the chart's ink, not the app theme's
  const page = read('frontend/src/pages/Backtesting.tsx');
  assert.match(page, /const \{ bare: onChartBare, solid: onChartSolid \} = controlsOn\(customColors\.backgroundColor\);/);
  assert.equal((page.match(/className="glass border hover:opacity-70"\n\s+style=\{onChartBare\}/g) || []).length, 2);   // Cancel answers a pointer
  assert.equal((page.match(/style=\{onChartSolid\}/g) || []).length, 2);          // Apply SL/TP, one chart and several
  assert.equal((page.match(/style=\{onChartBare\}/g) || []).length, 3);           // Cancel twice, and the hint
  assert.doesNotMatch(page, /bg-primary hover:bg-primary\/80 text-white/);        // white on the theme's light primary
  const laid = page.slice(page.indexOf('{/* Apply/Cancel buttons */}'), page.indexOf('<BacktestMultiChart'));
  assert.doesNotMatch(laid, /text-text-secondary|border-border/);
  // a pane of a multi-chart layout stands on the chart's background before it has bars to draw
  const grid = read('frontend/src/components/chart/TerminalMultiGrid.tsx');
  assert.match(grid, /overflow: 'hidden',\n(\s*\/\/[^\n]*\n)+\s*background: colors\?\.background,/);
  assert.match(grid, /colors=\{base\}/);
  // one hook makes the colours of every chart mount.tsx draws; the grid is handed the main chart's
  const mount = read('frontend/src/mount.tsx');
  assert.match(mount, /function useTerminalChartColors\(\) \{\n  const chartSettings = useChartSettings\(\);\n  const hasSavedAppearance = useHasSavedAppearance\(\);\n  const base = useTerminalChartDefaults\(\);\n  return useMemo\(\(\) => \{/);
  assert.equal((mount.match(/const colors = useTerminalChartColors\(\);/g) || []).length, 2);
  assert.doesNotMatch(mount, /const colors = useTerminalChartDefaults\(\);/);
  assert.match(mount, /<TerminalMultiGrid\n\s+layout=\{layout\}\n\s+syncSettings=\{syncSettings\}\n\s+pair=\{symbol\}\n\s+timeframe=\{timeframe\}\n\s+colors=\{colors\}/);
  // the bundle was built from all of it: the grid's request with its source, the helper's rule, the page's use of it
  const built = read('lse_terminal/ui/static/chart/chart.js');
  assert.match(built, /"multi_panel",\{symbol:[\w$]+,timeframe:[\w$]+,limit:500,provider:[\w$]+\|\|void 0\}/, 'chart.js was not rebuilt (a pane\'s request)');
  assert.match(built, /"rgba\(0, 0, 0, 0\.35\)":"rgba\(255, 255, 255, 0\.35\)"/, 'chart.js was not rebuilt (the controls\' rule)');
  assert.match(built, /\{bare:[\w$]+,solid:[\w$]+\}=[\w$]+\([\w$]+\.backgroundColor\)/, 'chart.js was not rebuilt (the replay\'s controls)');
  // the bundle holds both charts' pill and Auto
  const bundle = read('lse_terminal/ui/static/chart/chart.js');
  assert.equal((bundle.match(/transform:"translateX\(-50%\)",color:[\w$]+\.text\b/g) || []).length, 2, 'chart.js was not rebuilt (the replay\'s zoom pill)');
  assert.equal((bundle.match(/style:\{color:[\w$]+\.text\},title:"Reset price scale to auto"/g) || []).length, 2, 'chart.js was not rebuilt (the replay\'s Auto button)');
});

test('a pane of a multi-chart layout asks the source it is handed, before the mount layer has named one', async () => {
  // A child's effect runs before its parent's: a pane's first request went out while the fetch layer's context still
  // named the engine's "demo" source, was refused, and the pane stood empty (on the app's ground) for ten seconds.
  const asked = [];
  const had = { window: globalThis.window, fetch: globalThis.fetch };
  globalThis.window = { location: { origin: 'http://127.0.0.1:7799' } };
  globalThis.fetch = async (url) => { asked.push(new URL(url)); return { ok: true, json: async () => ({ candles: [[1796400000, 1, 2, 0.5, 1.5, 10]] }) }; };
  try {
    const { fetchLocalCandles, setEngineContext } = await load('src/lib/localEngine.ts');
    const rows = await fetchLocalCandles('multi_panel', { symbol: 'EUR/USD', timeframe: '1h', limit: 500, provider: 'lse' });
    assert.equal(asked[0].pathname, '/api/candles');
    assert.equal(asked[0].searchParams.get('provider'), 'lse');        // not the context's "demo"
    assert.equal(asked[0].searchParams.get('symbol'), 'EUR/USD');
    assert.equal(asked[0].searchParams.get('timeframe'), '1h');
    assert.equal(asked[0].searchParams.get('limit'), '500');
    assert.equal(rows.length, 1);
    // a caller that names no source has the context's, as before
    await fetchLocalCandles('multi_panel', { symbol: 'EUR/USD', timeframe: '1h' });
    assert.equal(asked[1].searchParams.get('provider'), 'demo');
    setEngineContext({ provider: 'oanda', symbol: 'EUR/USD' });
    await fetchLocalCandles('multi_panel', { timeframe: '4h' });
    assert.equal(asked[2].searchParams.get('provider'), 'oanda');
    assert.equal(asked[2].searchParams.get('symbol'), 'EUR/USD');
    await fetchLocalCandles('multi_panel', { timeframe: '4h', provider: 'lse' });
    assert.equal(asked[3].searchParams.get('provider'), 'lse');
  } finally { globalThis.window = had.window; globalThis.fetch = had.fetch; }
  const grid = fs.readFileSync(new URL('frontend/src/components/chart/TerminalMultiGrid.tsx', root), 'utf8');
  assert.match(grid, /symbol, timeframe, limit: 500, provider: priceSource \|\| undefined,/);
  assert.match(grid, /\}, \[symbol, timeframe, priceSource\]\);/);   // a change of source asks again at once
});

test('what a page lays over a chart can be read on every background of the Appearance palette', () => {
  const picker = fs.readFileSync(new URL('frontend/src/components/chart/AdvancedColorPicker.tsx', root), 'utf8');
  const palette = [...picker.slice(picker.indexOf('const COLOR_PALETTE = ['), picker.indexOf('];', picker.indexOf('const COLOR_PALETTE = ['))).matchAll(/#[0-9a-fA-F]{6}\b/g)].map((m) => m[0]);
  assert.ok(palette.length >= 70, 'the palette was not read: ' + palette.length);
  for (const bg of [...palette, '#ffffff', '#000000', '#212121', '#fbfbfa']) {
    const { bare, solid } = controlsOn(bg);
    assert.equal(bare.background, bg);                             // a ground of the chart's own colour
    assert.equal(bare.color, inkOn(bg));                           // in the chart's ink
    assert.ok(on(bare.color, bare.background) >= 4.5, `${bg}: the hint and Cancel at ${on(bare.color, bare.background).toFixed(2)}`);
    assert.equal(solid.background, inkOn(bg));                     // the one solid action: the ink itself
    assert.equal(solid.color, bg);                                 // with the background's colour on it
    assert.ok(on(solid.color, solid.background) >= 4.5, `${bg}: Apply at ${on(solid.color, solid.background).toFixed(2)}`);
    assert.notEqual(bare.color, bare.background); assert.notEqual(solid.color, solid.background);
    assert.match(bare.borderColor, bare.color === '#000000' ? /^rgba\(0, 0, 0, 0\.35\)$/ : /^rgba\(255, 255, 255, 0\.35\)$/);
  }
  // white and black chart backgrounds
  assert.deepEqual(controlsOn('#ffffff'), { bare: { background: '#ffffff', color: '#000000', borderColor: 'rgba(0, 0, 0, 0.35)' }, solid: { background: '#000000', color: '#ffffff', borderColor: '#000000' } });
  assert.deepEqual(controlsOn('#000000'), { bare: { background: '#000000', color: '#ffffff', borderColor: 'rgba(255, 255, 255, 0.35)' }, solid: { background: '#ffffff', color: '#000000', borderColor: '#ffffff' } });
  // a background this cannot read is taken as dark, and the pair can still be read
  for (const bg of [undefined, null, '', 'var(--bg)']) {
    const { bare, solid } = controlsOn(bg);
    assert.deepEqual([bare.background, bare.color, solid.background, solid.color], ['#000000', '#ffffff', '#ffffff', '#000000'], String(bg));
  }
  // the panes' scale figures (the fixed #6b7280 of both charts) through the legend's rule: left on white and on black,
  // moved until they can be read on the palette's mid-tones
  assert.equal(readable('#6b7280', '#ffffff', '#000000'), '#6b7280');
  assert.equal(readable('#6b7280', '#000000', '#ffffff'), '#6b7280');
  for (const bg of palette) {
    const got = readable('#6b7280', bg, inkOn(bg));
    assert.ok(on(got, bg) >= MIN_CONTRAST, `${bg}: a pane's scale figure ${got} at ${on(got, bg).toFixed(2)}`);
  }
});

test('a pane of an imported file asks no finer bars than the file has, by the source it is handed', async () => {
  // The fetch layer raises a request finer than an imported file's own resolution to that resolution (the engine
  // refuses to invent finer bars). It must do so by the source of THIS request: a pane of the multi-chart grid is
  // handed its source while the context may still name another.
  const asked = [];
  const had = { window: globalThis.window, fetch: globalThis.fetch };
  globalThis.window = { location: { origin: 'http://127.0.0.1:7799' } };
  globalThis.fetch = async (url) => {
    if (String(url) === '/api/data') return { ok: true, json: async () => [{ symbol: 'GOLD', timeframe: '30m' }] };
    asked.push(new URL(url)); return { ok: true, json: async () => ({ candles: [] }) };
  };
  try {
    const { fetchLocalCandles, setEngineContext } = await load('src/lib/localEngine.ts');
    setEngineContext({ provider: 'lse', symbol: 'EUR/USD' });       // the context names another source
    await fetchLocalCandles('multi_panel', { symbol: 'GOLD', timeframe: '5m', limit: 500, provider: 'userdata' });
    assert.equal(asked[0].searchParams.get('provider'), 'userdata');
    assert.equal(asked[0].searchParams.get('timeframe'), '30m');     // raised to the file's own
    await fetchLocalCandles('multi_panel', { symbol: 'GOLD', timeframe: '4h', provider: 'userdata' });
    assert.equal(asked[1].searchParams.get('timeframe'), '4h');      // a coarser one is left
    // and the other way round: the context says an imported file, the request names a live source: nothing is raised
    setEngineContext({ provider: 'userdata', symbol: 'GOLD' });
    await fetchLocalCandles('multi_panel', { symbol: 'GOLD', timeframe: '5m', provider: 'lse' });
    assert.equal(asked[2].searchParams.get('provider'), 'lse');
    assert.equal(asked[2].searchParams.get('timeframe'), '5m');
    // a caller that names no source has the context's, as before
    await fetchLocalCandles('multi_panel', { symbol: 'GOLD', timeframe: '5m' });
    assert.equal(asked[3].searchParams.get('provider'), 'userdata');
    assert.equal(asked[3].searchParams.get('timeframe'), '30m');
  } finally { globalThis.window = had.window; globalThis.fetch = had.fetch; }
});
