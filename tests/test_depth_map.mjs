// The Nasdaq depth map on the chart: the reader, the grid, the drawing and the window keeper.
//
// What is pinned, on the chart's own source (frontend/src, bundled by esbuild as the build does):
//   1. the reader reads back exactly what the wire format holds (a map written by the encoder below, to the layout
//      of the exchange host's answer: file header 32 bytes, segment header 48, LEB128 and zigzag numbers), and
//      refuses an answer with a byte unaccounted for;
//   2. the grid (buildDepthGrid) is the reader's own window walk (`columns`) cut into price rows: on random maps
//      with silent stretches, gaps flagged at either end and a `knownUntil` anywhere, every column is known exactly
//      when the walk says so, and every row holds exactly the shares the walk's book rests in that band;
//   3. the detail by the time on screen, the price step read from the book, the colour scale (nothing resting is the
//      first colour, more shares never a lower shade, an unknown column grey, the highest price the top row);
//   4. the drawing: a candle's slot takes the columns of its own seconds and nothing past the last known one;
//   5. the window keeper (DepthMapSource): one request for a new window through the local engine's route, the
//      layer rebuilt without a request when the prices on screen move, a refusal that cannot be mended not asked
//      again, another instrument's map never shown, and while the chart shows the present the newest part asked
//      again from the last segment held and joined on.
//
// Run: node tests/test_depth_map.mjs   (needs frontend/node_modules: `npm ci` in frontend/)
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';
import { pathToFileURL, fileURLToPath } from 'node:url';

const frontend = fileURLToPath(new URL('../frontend/', import.meta.url));
let esbuild;
try {
  esbuild = createRequire(path.join(frontend, 'package.json'))('esbuild');
} catch {
  console.log('SKIPPED test_depth_map: frontend/node_modules has no esbuild (run `npm ci` in frontend/)');
  process.exit(0);
}
const built = esbuild.buildSync({
  stdin: {
    contents: "export * from './src/lib/depthMap'; export * from './src/components/chart/renderers/depthMapRenderer';"
      + "export * from './src/components/chart/depthMapSource';",
    resolveDir: frontend, loader: 'ts',
  },
  bundle: true, format: 'esm', platform: 'neutral', write: false, logLevel: 'silent',
});
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'lse-depth-map-test-'));
const file = path.join(tmp, 'depth-map.mjs');
fs.writeFileSync(file, built.outputFiles[0].text);
const M = await import(pathToFileURL(file).href);
fs.rmSync(tmp, { recursive: true, force: true });

let passed = 0;
async function test(name, body) {
  try { await body(); passed++; } catch (error) { console.error('FAILED: ' + name); throw error; }
}

// ── the wire format, written ──────────────────────────────────────────────
function uvarint(out, v) { while (v >= 128) { out.push((v % 128) | 0x80); v = Math.floor(v / 128); } out.push(v); }
function svarint(out, v) { uvarint(out, v >= 0 ? v * 2 : -v * 2 - 1); }
function encode(map) {
  const parts = [];
  const head = Buffer.alloc(32);
  head.write('LSDM', 0, 'latin1'); head[4] = 1;
  head.writeUInt32LE(map.header.res, 8); head.writeUInt32LE(map.header.segmentSeconds, 12);
  head.writeBigInt64LE(BigInt(map.header.priceScale), 16);
  head.writeUInt32LE(map.segments.length, 24); head.writeUInt32LE(map.header.knownUntil, 28);
  parts.push(head);
  for (const seg of map.segments) {
    const key = [], cells = [], trades = [];
    let price = 0, bucket = 0;
    for (const l of seg.key) { svarint(key, l.price - price); price = l.price; uvarint(key, l.shares * 2 + l.side); uvarint(key, l.orders); }
    price = 0;
    for (const c of seg.cells) {
      uvarint(cells, c.bucket - bucket); bucket = c.bucket; svarint(cells, c.price - price); price = c.price;
      uvarint(cells, c.shares * 2 + c.side); uvarint(cells, c.orders);
    }
    price = 0; bucket = 0;
    for (const t of seg.trades) {
      uvarint(trades, t.bucket - bucket); bucket = t.bucket; svarint(trades, t.price - price); price = t.price;
      uvarint(trades, t.shares * 4 + t.side); uvarint(trades, t.executions);
    }
    const h = Buffer.alloc(48);
    h.writeUInt32LE(44 + key.length + cells.length + trades.length, 0);
    h.writeBigUInt64LE(BigInt(seg.start), 4); h.writeUInt32LE(seg.keyBucket, 12); h.writeUInt32LE(seg.endBucket, 16);
    h[20] = seg.flags;
    [seg.key.length, seg.cells.length, seg.trades.length].forEach((n, i) => h.writeUInt32LE(n, 24 + 4 * i));
    [key.length, cells.length, trades.length].forEach((n, i) => h.writeUInt32LE(n, 36 + 4 * i));
    parts.push(h, Buffer.from(key), Buffer.from(cells), Buffer.from(trades));
  }
  return new Uint8Array(Buffer.concat(parts));
}

// ── a random day of a book, cut into segments as the map keeps it ──────────
function rng(seed) { let s = seed >>> 0; return () => (s = (Math.imul(s, 1664525) + 1013904223) >>> 0) / 2 ** 32; }
const SPAN = 20; // buckets a segment spans
const MID = 1_003_000; // price steps; a tick is 100 steps
function randomMap(rand, res, spans = 14) {
  const t0 = 1_800_000_000 - (1_800_000_000 % (SPAN * res));
  const book = new Map();
  const put = () => {
    const price = MID - 3000 + 100 * Math.floor(rand() * 60);
    const side = rand() < 0.1 ? (rand() < 0.5 ? 0 : 1) : price < MID ? 0 : 1;
    return [price * 2 + side, { price, side, shares: 100 * (1 + Math.floor(rand() * 50)), orders: 1 + Math.floor(rand() * 5) }];
  };
  const fresh = () => { book.clear(); for (let i = 3 + Math.floor(rand() * 14); i > 0; i--) book.set(...put()); };
  fresh();
  const segments = [];
  let afterGap = false;
  for (let s = 0; s < spans; s++) {
    if (segments.length && rand() < 0.25) continue; // nothing came in this span: no segment, the book stands
    let flags = 1;
    if (afterGap || (segments.length && rand() < 0.15)) { flags |= M.F_AFTER_GAP; fresh(); }
    const keyBucket = Math.floor(rand() * SPAN * 0.6);
    const endBucket = keyBucket + 1 + Math.floor(rand() * (SPAN - keyBucket));
    const key = [...book.values()].map((l) => ({ ...l })).sort((a, b) => a.price - b.price || a.side - b.side);
    const cells = [], trades = [];
    for (let bucket = keyBucket; bucket < endBucket; bucket++) {
      const changed = new Map();
      for (let n = rand() < 0.4 ? 0 : 1 + Math.floor(rand() * 4); n > 0; n--) {
        if (book.size && rand() < 0.35) {
          const k = [...book.keys()][Math.floor(rand() * book.size)];
          const was = book.get(k);
          book.delete(k);
          changed.set(k, { price: was.price, side: was.side, shares: 0, orders: 0 });
        } else {
          const [k, level] = put();
          book.set(k, level);
          changed.set(k, { ...level });
        }
      }
      for (const c of changed.values()) cells.push({ bucket, ...c });
      if (rand() < 0.3) trades.push({ bucket, price: MID + 100 * Math.floor(rand() * 5), side: Math.floor(rand() * 3), shares: 100 * (1 + Math.floor(rand() * 9)), executions: 1 + Math.floor(rand() * 3) });
    }
    afterGap = rand() < 0.15;
    if (afterGap) flags |= M.F_ENDS_AT_GAP;
    if (afterGap && rand() < 0.5) afterGap = false; // a gap only the earlier segment's flag tells of
    if (flags & M.F_ENDS_AT_GAP) fresh();
    segments.push({ start: t0 + s * SPAN * res, keyBucket, endBucket, flags, key, cells, trades });
  }
  const last = segments[segments.length - 1];
  const end = last.start + last.endBucket * res - 1;
  const knownUntil = rand() < 0.3 ? segments[Math.floor(rand() * segments.length)].start + 3 * res : end + Math.floor(rand() * 2 * SPAN * res);
  return { header: { res, segmentSeconds: SPAN * res, priceScale: 100000, knownUntil }, segments, t0, end: t0 + spans * SPAN * res };
}

await test('the reader reads back what the wire holds, and refuses a byte unaccounted for', () => {
  for (let seed = 1; seed <= 12; seed++) {
    const map = randomMap(rng(seed), seed % 2 ? 1 : 10);
    const body = encode(map);
    const got = M.decodeDepthMap(body);
    assert.deepEqual(got.header, map.header);
    assert.equal(got.segments.length, map.segments.length);
    got.segments.forEach((seg, i) => {
      const { bytes, ...rest } = seg;
      assert.ok(bytes > 48);
      assert.deepEqual(rest, map.segments[i]);
    });
    assert.equal(got.segments.reduce((n, s) => n + s.bytes, 32), body.length);
    assert.throws(() => M.decodeDepthMap(new Uint8Array([...body, 0])), M.DepthMapError);
    assert.throws(() => M.decodeDepthMap(body.slice(0, body.length - 1)), M.DepthMapError);
  }
  assert.throws(() => M.decodeDepthMap(new TextEncoder().encode('<html>not a map</html>'.padEnd(40))), M.DepthMapError);
});

await test('the grid is the reader\'s own window walk cut into price rows', () => {
  let columns = 0, knownColumns = 0, unknownColumns = 0, cellsHeld = 0;
  for (let seed = 1; seed <= 60; seed++) {
    const rand = rng(1000 + seed);
    const res = seed % 3 ? 1 : 10;
    const raw = randomMap(rand, res);
    const map = M.decodeDepthMap(encode(raw));
    for (let w = 0; w < 4; w++) {
      const from = raw.t0 - 5 * res + Math.floor(rand() * (raw.end - raw.t0));
      const to = from + Math.floor(rand() * (raw.end + 30 * res - from));
      const stepsPerRow = 100 * (1 + Math.floor(rand() * 4));
      const lo = Math.floor((MID - 3500 + 100 * Math.floor(rand() * 30)) / stepsPerRow) * stepsPerRow;
      const rows = 1 + Math.floor(rand() * 40);
      const grid = M.buildDepthGrid(map, { from, to, lo, stepsPerRow, rows, tickSteps: 100 });
      assert.equal(grid.from, Math.floor(from / res) * res);
      assert.equal(grid.columns, Math.floor((to - grid.from) / res) + 1);
      let c = 0, lastKnown = -1;
      const book = M.columns(map, from, to, (t, known, bk) => {
        assert.equal(t, grid.from + c * res, 'every bucket of the window, once, in order');
        assert.equal(grid.known[c], known ? 1 : 0, `seed ${seed} window ${w}: column ${c} (t ${t}) known`);
        const want = new Float64Array(rows);
        if (known) {
          lastKnown = c;
          for (const [k, v] of bk.levels) {
            const price = M.keyPrice(k);
            if (price >= lo && price < lo + rows * stepsPerRow) want[Math.floor((price - lo) / stepsPerRow)] += v.shares;
          }
          knownColumns++;
        } else unknownColumns++;
        for (let r = 0; r < rows; r++) {
          assert.equal(grid.shares[r * grid.columns + c], want[r], `seed ${seed} window ${w}: column ${c} row ${r}`);
          if (want[r]) cellsHeld++;
        }
        c++;
      });
      assert.equal(c, grid.columns);
      assert.equal(grid.lastKnown, lastKnown);
      assert.ok(book.keyMismatches >= 0);
      columns += c;
    }
  }
  // the random maps do exercise both answers and a filled book
  assert.ok(knownColumns > 2000 && unknownColumns > 2000 && cellsHeld > 10000, `${knownColumns} ${unknownColumns} ${cellsHeld}`);
  assert.ok(columns === knownColumns + unknownColumns);
});

await test('the detail by the time on screen, the price step, and a candle\'s seconds', () => {
  assert.deepEqual([60, 3600, 3601, 36000, 36001, 86400 * 400].map(M.depthResolution), [1, 1, 10, 10, 60, 60]);
  const key = (prices) => ({ header: { res: 1, segmentSeconds: 300, priceScale: 100000, knownUntil: 0 },
    segments: [{ start: 0, keyBucket: 0, endBucket: 1, flags: 1, key: prices.map((price) => ({ price, side: 0, shares: 1, orders: 1 })), cells: [], trades: [] }] });
  assert.equal(M.depthTickSteps(key([1_000_100, 1_000_300, 999_900])), 100);
  assert.equal(M.depthTickSteps(key([1_000_100, 1_000_150])), 50);
  assert.equal(M.depthTickSteps(key([9_999, 10_000])), 10_000, 'a stub order under a dollar does not set the step of a share quoted in dollars');
  assert.equal(M.depthTickSteps(key([1, 51, 1_000_100, 1_000_300])), 100);
  assert.equal(M.depthTickSteps(key([4_500, 4_501, 4_507])), 1, 'a share under a dollar moves in hundredths of a cent');
  assert.equal(M.depthTickSteps({ header: key([]).header, segments: [] }), 1);
  assert.deepEqual(M.candleColumns({ from: 1000, res: 1 }, 1060, 60), [60, 120]);
  assert.deepEqual(M.candleColumns({ from: 1000, res: 10 }, 1060, 60), [6, 12]);
  assert.deepEqual(M.candleColumns({ from: 1000, res: 60 }, 1060, 5), [1, 2], 'a candle shorter than a column still takes one');
  assert.deepEqual(M.candleColumns({ from: 1000, res: 1 }, 940, 60), [-60, 0]);
  assert.equal(M.timeframeSeconds('5m', []), 300);
  assert.equal(M.timeframeSeconds('7x', [{ time: 0 }, { time: 420_000 }, { time: 600_000 }]), 180);
  assert.deepEqual(['#0b0e14', '#fff', 'rgb(250, 250, 250)', 'rgba(10,12,20,0.9)', 'nonsense', undefined].map(M.isDarkColour), [true, false, false, true, true, true]);
});

await test('the colours: nothing resting is the first colour, more shares never a lower shade, unknown is grey', () => {
  assert.equal(M.depthShade(0, 1000), 0);
  let before = 0;
  for (const shares of [1, 10, 100, 500, 999, 1000, 5000]) {
    const shade = M.depthShade(shares, 1000);
    assert.ok(shade >= 1 && shade <= 255 && shade >= before, `${shares} -> ${shade}`);
    before = shade;
  }
  assert.equal(M.depthShade(1000, 1000), 255);
  // 2 columns (the second not known) by 3 rows; row 0 is the lowest price and must be the image's bottom row
  const grid = { columns: 2, rows: 3, known: Uint8Array.from([1, 0]), shares: Float32Array.from([900, 7, 0, 7, 100, 7]) };
  for (const dark of [true, false]) {
    const px = M.depthPixels(grid, 900, dark);
    const at = (x, y) => [...px.slice((y * 2 + x) * 4, (y * 2 + x) * 4 + 4)];
    assert.deepEqual(at(0, 2), [...M.depthColour(255, dark), 255], 'the lowest price is the bottom row');
    assert.deepEqual(at(0, 1).slice(0, 3), M.depthColour(0, dark), 'nothing resting');
    assert.ok(at(0, 1)[3] < 255);
    assert.deepEqual(at(0, 0), [...M.depthColour(M.depthShade(100, 900), dark), 255]);
    for (let y = 0; y < 3; y++) assert.deepEqual(at(1, y), M.UNKNOWN_RGBA, 'a column not known is grey whatever it holds');
    assert.notDeepEqual(M.depthColour(0, dark), M.UNKNOWN_RGBA.slice(0, 3));
  }
  assert.equal(M.depthReference({ shares: new Float32Array(50) }), 1);
  const skewed = Float32Array.from({ length: 1000 }, (_, i) => (i === 0 ? 1e9 : 100 + (i % 7)));
  assert.ok(M.depthReference({ shares: skewed }) < 1000, 'one giant order does not set the scale');
});

await test('a candle\'s slot takes the columns of its own seconds, and nothing past the last known one', () => {
  const calls = [];
  const ctx = { save() {}, restore() {}, imageSmoothingEnabled: true, drawImage: (...a) => calls.push(a) };
  const candles = [940, 1000, 1060, 1240, 1300].map((s) => ({ time: s * 1000 }));
  const hx = { ctx, chartWidth: 1000, mainChartHeight: 500, candles, visible: { candles, startIndex: 0, endIndex: 4 },
    indexToX: (i, s) => (i - s) * 10 + 5, mainPriceToY: (p) => 500 - ((p - 100) / 10) * 500, currentCandleWidth: 8 };
  const image = {};
  const grid = { from: 1000, to: 1299, res: 1, columns: 300, rows: 10, lo: 1_000_000, stepsPerRow: 100, tickSteps: 100, priceScale: 100000,
    knownUntil: 1249, known: new Uint8Array(300).fill(1), shares: new Float32Array(3000), lastKnown: 249 };
  const drawn = M.renderDepthMap(hx, { grid, image, reference: 1 }, 60);
  assert.deepEqual(drawn.slots, [{ time: 1000, a: 0, b: 60, left: 10, right: 20 }, { time: 1060, a: 60, b: 120, left: 20, right: 30 },
    { time: 1240, a: 240, b: 250, left: 30, right: 32 }]);
  assert.equal(ctx.imageSmoothingEnabled, false);
  const near = (a, b) => assert.ok(Math.abs(a - b) < 1e-6, `${a} is not ${b}`);
  const [img, sx, sy, sw, sh, dx, dy, dw, dh] = calls[0];
  assert.equal(img, image);
  assert.deepEqual([sx, sy, sw, sh, dx, dw], [0, 0, 60, 10, 10, 10], 'the candle of 1000 s: columns 0 to 59 in its own slot');
  near(dy, 495.25); near(dh, 5); // ten one-cent rows from $99.995 to $100.095: a level is centred on its price
  near(drawn.yTop, 495.25); near(drawn.yBottom, 500.25);
  assert.deepEqual([drawn.width, drawn.height], [1000, 500]);
  assert.deepEqual(calls[1].slice(1, 7), [60, 0, 60, 10, 20, dy]);
  assert.deepEqual([calls[2][1], calls[2][3], calls[2][5], calls[2][7]], [240, 10, 30, 2], 'the last known column ends the picture inside the slot');
  assert.equal(M.renderDepthMap(hx, { grid: { ...grid, lastKnown: -1 }, image, reference: 1 }, 60), null);
  M.noteDepthMapDrawn({ grid, image, reference: 7, dark: false, buildMs: 3 }, drawn);
  const view = M.depthMapView();
  assert.deepEqual([view.from, view.res, view.columns, view.rows, view.lo, view.reference, view.dark, view.lastKnown, view.slots.length], [1000, 1, 300, 10, 1_000_000, 7, false, 249, 3]);
  assert.equal(view.shares, undefined, 'the view carries measures, never the grid');
  M.noteDepthMapDrawn(null, null);
  assert.equal(M.depthMapView(), null);
});

await test('the rows for what is on screen', () => {
  const want = { symbol: 'NVDA', from: 0, to: 600, minPrice: 180, maxPrice: 182, chartHeight: 600 };
  const spec = M.gridSpecFor(want, 0, 600, 100000, 100);
  assert.equal(spec.stepsPerRow % 100, 0);
  assert.ok(spec.lo * 1e-4 <= 179 + 1e-9 && (spec.lo + spec.rows * spec.stepsPerRow) * 1e-4 >= 183 - 1e-9, 'half a screen more above and below');
  assert.ok(spec.rows <= 1200 && spec.rows >= 300);
  const tall = M.gridSpecFor({ ...want, minPrice: 1, maxPrice: 900 }, 0, 600, 100000, 1);
  assert.ok(tall.rows <= 1201, `a band of thousands of ticks is ${tall.rows} rows`);
  const close = M.gridSpecFor({ ...want, minPrice: 180, maxPrice: 180.05 }, 0, 600, 100000, 100);
  assert.equal(close.stepsPerRow, 100, 'a row is never finer than the instrument\'s price step');
});

// ── the window keeper, with a scripted engine ──────────────────────────────
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
function steady(res, from, to, knownUntil, shares = 500) {
  // one whole book at `from`, then a change every bucket at one level, in segments of SPAN buckets
  const span = SPAN * res, segments = [];
  for (let start = Math.floor(from / span) * span; start <= to; start += span) {
    const endBucket = Math.min(SPAN, Math.floor((Math.min(to, knownUntil) - start) / res) + 1);
    if (endBucket <= 0) break;
    const key = [{ price: MID - 100, side: 0, shares, orders: 1 }, { price: MID + 100, side: 1, shares: 300, orders: 2 }];
    const cells = [];
    for (let b = 0; b < endBucket; b++) cells.push({ bucket: b, price: MID - 100, side: 0, shares, orders: 1 + (b % 3) });
    segments.push({ start, keyBucket: 0, endBucket, flags: endBucket === SPAN ? 1 : 0, key, cells, trades: [] });
  }
  return { header: { res, segmentSeconds: span, priceScale: 100000, knownUntil }, segments };
}
function harness(answer) {
  const asked = [], reports = [];
  let redraws = 0;
  const clock = { t: 1_800_010_000 };
  globalThis.document = { hidden: false, createElement: () => ({ width: 0, height: 0,
    getContext: () => ({ createImageData: (w, h) => ({ data: new Uint8ClampedArray(w * h * 4) }), putImageData() {} }) }) };
  globalThis.fetch = async (url) => {
    const q = Object.fromEntries(new URL(url, 'http://127.0.0.1').searchParams);
    asked.push({ path: new URL(url, 'http://127.0.0.1').pathname, ...q });
    return answer(q, clock.t);
  };
  const source = new M.DepthMapSource(() => { redraws++; }, (s) => reports.push(s), () => clock.t);
  return { source, asked, reports, clock, redraws: () => redraws };
}
const ok = (map) => new Response(encode(map), { status: 200 });
const window600 = (clock, back = 0) => ({ symbol: 'NVDA', from: clock.t - back - 600, to: clock.t - back, minPrice: 100.2, maxPrice: 100.4, chartHeight: 400 });

await test('one request for a new window; the prices on screen moving rebuilds without one', async () => {
  const h = harness((q, now) => ok(steady(Number(q.res), Number(q.from), Number(q.to ?? now), Number(q.to ?? now) - 1)));
  const want = window600(h.clock, 7200); // two hours back: nothing of it is the present
  assert.equal(h.source.want(want), null);
  h.source.want(want); h.source.want(want);
  await sleep(350);
  assert.equal(h.asked.length, 1);
  assert.deepEqual(h.asked[0], { path: '/api/depth/nasdaq/map', symbol: 'NVDA', res: '1', from: String(want.from - 150), to: String(want.to + 150) });
  assert.deepEqual(h.reports.map((r) => r.state), ['loading', 'ready']);
  const layer = h.source.want(want);
  assert.ok(layer && layer.grid.res === 1 && layer.grid.from <= want.from && layer.grid.lastKnown >= 600);
  assert.ok(layer.grid.lo * 1e-4 <= 100.2 && (layer.grid.lo + layer.grid.rows * layer.grid.stepsPerRow) * 1e-4 >= 100.4);
  assert.ok(h.redraws() >= 1);
  // a small scroll in time is inside what was asked: nothing more
  h.source.want({ ...want, from: want.from + 100, to: want.to + 100 });
  await sleep(300);
  assert.equal(h.asked.length, 1);
  // the price axis moved a screen up: the same answer, another image
  const moved = { ...want, minPrice: 100.5, maxPrice: 100.7 };
  assert.equal(h.source.want(moved), layer, 'the layer in hand is drawn until the next is built');
  await sleep(200);
  const rebuilt = h.source.want(moved);
  assert.notEqual(rebuilt, layer);
  assert.ok((rebuilt.grid.lo + rebuilt.grid.rows * rebuilt.grid.stepsPerRow) * 1e-4 >= 100.7);
  assert.equal(h.asked.length, 1);
  // ten hours on screen: another detail, another request
  h.source.want({ ...want, from: want.to - 30000 });
  await sleep(350);
  assert.equal(h.asked.length, 2);
  assert.equal(h.asked[1].res, '10');
  h.source.dispose();
  assert.equal(h.source.want(want), null);
});

await test('a refusal that cannot be mended is said once and not asked again; another instrument starts afresh', async () => {
  const h = harness((q) => (q.symbol === 'NVDA'
    ? new Response(JSON.stringify({ detail: 'The depth map needs a Nasdaq order book level on your connected data access.' }), { status: 403 })
    : ok(steady(1, Number(q.from), Number(q.to), Number(q.to) - 1))));
  const want = window600(h.clock, 7200);
  h.source.want(want);
  await sleep(350);
  for (let i = 0; i < 5; i++) { h.source.want(want); await sleep(60); }
  assert.equal(h.asked.length, 1);
  assert.deepEqual(h.reports.at(-1), { state: 'error', symbol: 'NVDA', retry: false, message: 'The depth map needs a Nasdaq order book level on your connected data access.' });
  assert.equal(h.source.want({ ...want, symbol: 'AAPL' }), null);
  await sleep(350);
  assert.equal(h.asked.length, 2);
  assert.equal(h.asked[1].symbol, 'AAPL');
  assert.ok(h.source.want({ ...want, symbol: 'AAPL' }));
  assert.equal(h.source.want(want), null, 'another instrument\'s map is never shown');
  h.source.dispose();
});

await test('while the chart shows the present the newest part is asked again from the last segment held, and joined on', async () => {
  const h = harness((q, now) => ok(steady(Number(q.res), Number(q.from), Number(q.to ?? now), now - 2)));
  const want = () => window600(h.clock);
  h.source.want(want());
  await sleep(350);
  assert.equal(h.asked.length, 1);
  assert.equal(h.asked[0].to, undefined, 'a window that reaches the present is asked without an end');
  const first = h.source.want(want());
  const firstKnown = first.grid.knownUntil;
  assert.equal(firstKnown, h.clock.t - 2);
  h.clock.t += 45; // the market moves on; the chart keeps showing the present
  h.source.want(want());
  await sleep(M.TAIL_EVERY_MS[1] + 400);
  assert.ok(h.asked.length >= 2, 'the tail was asked');
  const tail = h.asked[1];
  assert.equal(tail.to, undefined);
  assert.equal(Number(tail.from) % SPAN, 0);
  assert.ok(Number(tail.from) > Number(h.asked[0].from) && Number(tail.from) <= firstKnown, 'from the last segment held, not from the window\'s start');
  const later = h.source.want(want());
  assert.equal(later.grid.knownUntil, h.clock.t - 2);
  assert.ok(later.grid.lastKnown > first.grid.lastKnown);
  assert.equal(later.grid.from, first.grid.from, 'the older part is kept');
  for (let c = 0; c <= later.grid.lastKnown; c++) assert.equal(later.grid.known[c], 1, `column ${c} of the joined map`);
  // scrolled back inside what is held: the present is no longer shown, nothing more is asked
  const n = h.asked.length;
  h.source.want({ ...want(), from: h.clock.t - 700, to: h.clock.t - 200 });
  await sleep(M.TAIL_EVERY_MS[1] + 400);
  assert.equal(h.asked.length, n);
  h.source.dispose();
});

// ── CME: the contract's name, its route, its price step, a band at and below 0 ──
await test('a CME chart is asked by its contract name of the CME route, a Nasdaq chart as before', () => {
  assert.equal(M.depthMapSymbolOf('lse', 'NASDAQ:nvda', true), 'NVDA');
  assert.equal(M.depthMapSymbolOf('lse', 'CME:ESZ6', true), 'CME:ESZ6');
  assert.equal(M.depthMapSymbolOf('lse', 'cme:clf7', true), 'CME:CLF7');
  assert.equal(M.depthMapSymbolOf('lse', 'CME:ESZ6-ESH7', true), 'CME:ESZ6-ESH7');
  assert.equal(M.depthMapSymbolOf('lse', 'CME:ESZ6 C7600', true), 'CME:ESZ6 C7600');
  for (const [provider, symbol, on] of [['lse', 'CME:ESZ6', false], ['oanda', 'CME:ESZ6', true], ['lse', 'EURUSD', true], ['lse', 'CME:', true],
    ['lse', 'CME: ESZ6', true], ['lse', 'CME:ES/Z6', true], ['lse', 'NYSE:IBM', true], ['lse', '', true]]) {
    assert.equal(M.depthMapSymbolOf(provider, symbol, on), null, `${provider} ${symbol} ${on}`);
  }
  assert.deepEqual(M.depthTarget('NVDA'), { market: 'nasdaq', name: 'NVDA' });
  assert.deepEqual(M.depthTarget('CME:ESZ6'), { market: 'cme', name: 'ESZ6' });
  assert.deepEqual(M.depthTarget('CME:ESZ6 C7600'), { market: 'cme', name: 'ESZ6 C7600' });
});

// A CME answer: a price step is 1e-9 (the header's priceScale 1), so a price is its billionths.
const B = 1e9;
function cmeMap(prices, later = [], res = 1) {
  const t0 = 1_800_000_000;
  const key = prices.map((p, i) => ({ price: Math.round(p * B), side: i % 2, shares: 3 + i, orders: 1 })).sort((a, b) => a.price - b.price || a.side - b.side);
  const cells = later.map((p, i) => ({ bucket: 1 + i, price: Math.round(p * B), side: 0, shares: 2, orders: 1 }));
  return { header: { res, segmentSeconds: SPAN * res, priceScale: 1, knownUntil: t0 + SPAN * res - 1 },
    segments: [{ start: t0, keyBucket: 0, endBucket: SPAN, flags: 1, key, cells, trades: [] }] };
}

await test('a CME contract\'s price step is the largest that divides every price of the answer', () => {
  const step = (prices, later) => M.depthTickSteps(M.decodeDepthMap(encode(cmeMap(prices, later))), 'cme');
  assert.equal(step([7432.25, 7432.5, 7433.75, 7431]), 0.25 * B, 'ES');
  assert.equal(step([59.87, 59.86, 59.9, 60.01]), 0.01 * B, 'CL');
  assert.equal(step([3891.4, 3891.5, 3892.1]), 0.1 * B, 'GC');
  assert.equal(step([0.0067845, 0.006785, 0.0067855]), 500, 'the yen: 0.0000005');
  assert.equal(step([110.015625, 110.03125, 110.5]), B / 64, 'the ten-year note: 1/64');
  assert.equal(step([110.0078125, 110.5]), B / 128, 'the five-year: 1/128');
  // a spread: prices at 0 and below it
  assert.equal(step([-0.5, 0, 0.25, -1.75]), 0.25 * B);
  assert.equal(step([0]), 1, 'a book at 0 alone names no step: the finest');
  // the first book held only every second price: a later change shows the step
  assert.equal(step([7432.5, 7433, 7433.5]), 0.5 * B);
  assert.equal(step([7432.5, 7433, 7433.5], [7432.75]), 0.25 * B);
  // Nasdaq's rule is as it was: the levels at a dollar or more decide
  const nasdaq = { header: { res: 1, segmentSeconds: 20, priceScale: 100000, knownUntil: 1_800_000_019 },
    segments: [{ start: 1_800_000_000, keyBucket: 0, endBucket: 20, flags: 1, trades: [], cells: [],
      key: [{ price: 1, side: 0, shares: 100, orders: 1 }, { price: 1_872_000, side: 0, shares: 100, orders: 1 }, { price: 1_872_100, side: 1, shares: 100, orders: 1 }] }] };
  assert.equal(M.depthTickSteps(M.decodeDepthMap(encode(nasdaq))), 100);
  assert.equal(M.depthTickSteps(M.decodeDepthMap(encode(nasdaq)), 'nasdaq'), 100);
});

await test('a CME band may lie at and below 0; a share\'s never does; the grid holds what rests there', () => {
  const want = { symbol: 'CME:ESZ6-ESH7', from: 1_800_000_000, to: 1_800_000_019, minPrice: -1.5, maxPrice: 1, chartHeight: 500 };
  const tick = 0.25 * B;
  const spec = M.gridSpecFor(want, want.from, want.to, 1, tick);
  assert.ok(spec.lo < 0 && spec.lo % tick === 0 && spec.stepsPerRow % tick === 0);
  assert.ok(spec.lo <= -2.75 * B + 1 && spec.lo + spec.rows * spec.stepsPerRow >= 2.25 * B - 1, 'half a screen more above and below');
  assert.equal(M.gridSpecFor({ ...want, symbol: 'NVDA' }, want.from, want.to, 100000, 100).lo, 0, 'a Nasdaq band stops at 0');
  // ES: rows of whole quarter points, the band two screens high
  const es = M.gridSpecFor({ symbol: 'CME:ESZ6', from: 0, to: 600, minPrice: 7420, maxPrice: 7440, chartHeight: 600 }, 0, 600, 1, tick);
  assert.equal(es.stepsPerRow, tick, 'twenty points on six hundred pixels: a row a tick');
  assert.ok(es.lo * 1e-9 <= 7410 + 1e-6 && (es.lo + es.rows * es.stepsPerRow) * 1e-9 >= 7450 - 1e-6 && es.rows <= 1200, `${es.lo} ${es.rows}`);
  // the grid of the spread: every level in its own row, the walk's book the same
  const map = M.decodeDepthMap(encode(cmeMap([-1.25, -0.5, 0, 0.25, 0.75], [-0.25, 0])));
  const grid = M.buildDepthGrid(map, spec);
  M.columns(map, want.from, want.to, (t, known, book) => {
    const c = (t - grid.from) / grid.res;
    assert.equal(grid.known[c], known ? 1 : 0);
    const rows = new Float64Array(grid.rows);
    for (const [k, v] of book.levels) {
      const price = M.keyPrice(k);
      if (price >= grid.lo && price < grid.lo + grid.rows * grid.stepsPerRow) rows[Math.floor((price - grid.lo) / grid.stepsPerRow)] += v.shares;
    }
    for (let r = 0; r < grid.rows; r++) assert.equal(grid.shares[r * grid.columns + c], rows[r], `second ${t}, row ${r}`);
  });
  const at = (price) => grid.shares[Math.floor((price * B - grid.lo) / grid.stepsPerRow) * grid.columns + 5];
  assert.ok(at(-1.25) > 0 && at(0) > 0 && at(-0.25) > 0 && at(0.5) === 0, 'orders rest below 0, at 0 and above it');
});

await test('a CME window is asked of the CME route by the contract\'s name and reported under the chart\'s', async () => {
  const cme = (q, now) => {
    const from = Number(q.from), to = Number(q.to ?? now), span = SPAN, segments = [];
    for (let start = Math.floor(from / span) * span; start <= to; start += span) {
      const endBucket = Math.min(SPAN, to - start + 1);
      if (endBucket <= 0) break;
      segments.push({ start, keyBucket: 0, endBucket, flags: endBucket === SPAN ? 1 : 0, trades: [], cells: [{ bucket: 0, price: 7432.75 * B, side: 1, shares: 7, orders: 2 }],
        key: [{ price: 7432.25 * B, side: 0, shares: 12, orders: 3 }, { price: 7432.5 * B, side: 1, shares: 5, orders: 1 }] });
    }
    return ok({ header: { res: 1, segmentSeconds: span, priceScale: 1, knownUntil: to - 1 }, segments });
  };
  const h = harness((q, now) => (q.symbol === 'ESZ6' ? cme(q, now) : new Response('{}', { status: 404 })));
  const want = { symbol: 'CME:ESZ6', from: h.clock.t - 7800, to: h.clock.t - 7200, minPrice: 7430, maxPrice: 7435, chartHeight: 400 };
  h.source.want(want);
  await sleep(350);
  assert.deepEqual(h.asked[0], { path: '/api/depth/cme/map', symbol: 'ESZ6', res: '1', from: String(want.from - 150), to: String(want.to + 150) });
  assert.deepEqual(h.reports.map((r) => [r.state, r.symbol]), [['loading', 'CME:ESZ6'], ['ready', 'CME:ESZ6']]);
  const layer = h.source.want(want);
  assert.ok(layer && layer.grid.priceScale === 1 && layer.grid.tickSteps === 0.25 * B, `the step read from the answer: ${layer && layer.grid.tickSteps}`);
  assert.equal(layer.grid.stepsPerRow % (0.25 * B), 0);
  const row = Math.floor((7432.25 * B - layer.grid.lo) / layer.grid.stepsPerRow);
  assert.equal(layer.grid.shares[row * layer.grid.columns + 200], 12, 'twelve contracts rest at 7432.25');
  // the same name on the other market is another instrument: nothing of the CME layer is shown for it
  assert.equal(h.source.want({ ...want, symbol: 'ESZ6' }), null);
  await sleep(350);
  assert.equal(h.asked.at(-1).path, '/api/depth/nasdaq/map');
  h.source.dispose();
});

await test('a CME chart of the present: the newest part can show a finer price step, and the picture is rebuilt on it', async () => {
  // every second price at first (a step of half a point); once the clock has moved on, an order rests a quarter between
  const t0 = 1_800_010_000;
  const answer = (q, now) => {
    const from = Number(q.from), span = SPAN, segments = [];
    for (let start = Math.floor(from / span) * span; start <= now; start += span) {
      const endBucket = Math.min(SPAN, now - 2 - start + 1);
      if (endBucket <= 0) break;
      const key = [{ price: 7432.5 * B, side: 0, shares: 12, orders: 3 }, { price: 7433 * B, side: 1, shares: 5, orders: 1 }];
      const quarter = now > t0 + 30 && start + SPAN > t0 + 30;
      if (quarter && start > t0 + 30) key.splice(1, 0, { price: 7432.75 * B, side: 1, shares: 4, orders: 1 });
      const cells = quarter && start <= t0 + 30 ? [{ bucket: Math.min(endBucket - 1, t0 + 31 - start), price: 7432.75 * B, side: 1, shares: 4, orders: 1 }].filter((c) => c.bucket >= 0) : [];
      segments.push({ start, keyBucket: 0, endBucket, flags: endBucket === SPAN ? 1 : 0, key, cells, trades: [] });
    }
    return ok({ header: { res: 1, segmentSeconds: span, priceScale: 1, knownUntil: now - 2 }, segments });
  };
  const h = harness(answer);
  const want = () => ({ symbol: 'CME:ESZ6', from: h.clock.t - 600, to: h.clock.t, minPrice: 7431, maxPrice: 7434, chartHeight: 400 });
  h.source.want(want());
  await sleep(350);
  assert.equal(h.asked[0].path, '/api/depth/cme/map');
  assert.equal(h.asked[0].to, undefined);
  const first = h.source.want(want());
  assert.equal(first.grid.tickSteps, 0.5 * B, 'half a point is all the first answer shows');
  h.clock.t += 45;
  h.source.want(want());
  await sleep(M.TAIL_EVERY_MS[1] + 400);
  assert.ok(h.asked.length >= 2 && h.asked[1].path === '/api/depth/cme/map' && h.asked[1].symbol === 'ESZ6', 'the newest part is asked of the CME route');
  const later = h.source.want(want());
  assert.equal(later.grid.tickSteps, 0.25 * B, 'the quarter point the newest part brought is the step now');
  assert.equal(later.grid.stepsPerRow % (0.25 * B), 0);
  const row = Math.floor((7432.75 * B - later.grid.lo) / later.grid.stepsPerRow);
  assert.equal(later.grid.shares[row * later.grid.columns + later.grid.lastKnown], 4, 'and the order at the quarter rests in a row of its own');
  h.source.dispose();
});

console.log(`test_depth_map: ${passed} passed`);
