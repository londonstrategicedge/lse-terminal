// ============================================================================
// renderers/depthMapRenderer.ts
// The exchange order book through time (Nasdaq, CME), drawn behind the candles as an image of
// time by price: one column a bucket of the depth map, one row a price band,
// the colour the shares resting there (dark blue, blue, white, yellow).
//
// Pure: no React, no fetch, no timers. `buildDepthGrid` turns a decoded answer
// into the grid of a window, `depthPixels` colours it, `renderDepthMap` lays
// the image under the candles. The data's own rules hold here as they do in
// the reader (lib/depthMap.ts, `columns`): inside a segment a column is the
// book after that bucket's changes; a bucket no segment covers carries the
// book before it unless a gap is flagged; nothing is known past `knownUntil`.
// A bucket that is not known is drawn grey, never as an empty book.
// ============================================================================

import { F_AFTER_GAP, F_ENDS_AT_GAP, levelKey, type DepthMap, type Level } from '../../../lib/depthMap';
import type { HeatmapRenderContext } from './heatmapRenderer';

export interface DepthGridSpec {
  /** The window, unix seconds, both ends included (`from` is taken down to its bucket). */
  from: number;
  to: number;
  /** Price steps of row 0's first level, the steps a row spans, and the rows. */
  lo: number;
  stepsPerRow: number;
  rows: number;
  /** Price steps between two neighbouring prices of this instrument (100 for a stock quoted in cents). */
  tickSteps: number;
}

export interface DepthGrid extends DepthGridSpec {
  res: number;
  columns: number;
  priceScale: number;
  knownUntil: number;
  /** Shares resting, bids and asks together, row-major: [row * columns + column]; row 0 is the lowest price. */
  shares: Float32Array;
  /** 1 where the column is known. */
  known: Uint8Array;
  /** The last known column, or -1. */
  lastKnown: number;
}

/** Whether a chart background (#rgb, #rrggbb or rgb()/rgba()) is a dark one; an unreadable colour counts as dark. */
export function isDarkColour(css: string | undefined | null): boolean {
  const text = (css || '').trim();
  let rgb: number[] | null = null;
  const hex = /^#([0-9a-f]{3}|[0-9a-f]{6})([0-9a-f]{2})?$/i.exec(text);
  if (hex) {
    const h = hex[1].length === 3 ? hex[1].replace(/./g, (c) => c + c) : hex[1];
    rgb = [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16));
  } else {
    const m = /^rgba?\(\s*([\d.]+)[\s,]+([\d.]+)[\s,]+([\d.]+)/i.exec(text);
    if (m) rgb = [Number(m[1]), Number(m[2]), Number(m[3])];
  }
  if (!rgb) return true;
  return (0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]) / 255 < 0.5;
}

/** Seconds a column should span for a window of this many seconds on screen. */
export function depthResolution(spanSeconds: number): 1 | 10 | 60 {
  if (spanSeconds <= 3600) return 1;
  if (spanSeconds <= 10 * 3600) return 10;
  return 60;
}

function gcd(a: number, b: number): number {
  while (b) [a, b] = [b, a % b];
  return a;
}

/**
 * The price steps between two neighbouring prices.
 *
 * Nasdaq (the default): read from the first whole book of the answer. A share quoted at a dollar or more moves in
 * cents (or half cents) and under a dollar in hundredths of a cent, and a deep book holds stub orders under a dollar:
 * so the levels at a dollar or more decide, and the others only when there are none.
 *
 * CME: a contract has one step at every price (ES 0.25, CL 0.01, GC 0.1, the yen 0.0000005, the ten-year note 1/64),
 * every price is a whole number of them, and a spread trades at 0 and below it. So the step is the largest that
 * divides every price the answer holds, the first book's and every change's; a price of 0 divides by any.
 */
export function depthTickSteps(map: DepthMap, market: 'nasdaq' | 'cme' = 'nasdaq'): number {
  if (market === 'cme') {
    let g = 0;
    for (const seg of map.segments) {
      for (const l of seg.key) g = gcd(g, Math.abs(l.price));
      for (const c of seg.cells) g = gcd(g, Math.abs(c.price));
      if (g === 1) break;
    }
    return Math.max(1, g);
  }
  const dollar = 1e9 / map.header.priceScale;
  for (const seg of map.segments) {
    if (!seg.key.length) continue;
    let g = 0, all = 0;
    for (const l of seg.key) {
      all = gcd(all, l.price);
      if (l.price >= dollar) g = gcd(g, l.price);
    }
    return Math.max(1, g || all);
  }
  return 1;
}

/**
 * The grid of a window. The band's levels alone are held and each bucket moves the rows by its changes, so the cost is
 * the answer's cells plus rows times columns, not the whole book at every column.
 */
export function buildDepthGrid(map: DepthMap, spec: DepthGridSpec): DepthGrid {
  const { header, segments } = map;
  const res = header.res;
  const { lo, stepsPerRow, rows } = spec;
  const hi = lo + rows * stepsPerRow - 1;
  const from = Math.floor(spec.from / res) * res;
  const to = spec.to;
  const columns = Math.max(0, Math.floor((to - from) / res) + 1);
  const shares = new Float32Array(rows * columns);
  const known = new Uint8Array(columns);
  const acc = new Float64Array(rows);
  const band = new Map<number, number>();
  let lastKnown = -1;
  let carry = false; // a book is held and the segment before did not end at a gap
  let t = from; // the next bucket to give

  const give = (isKnown: boolean): void => {
    const c = (t - from) / res;
    if (isKnown) {
      known[c] = 1;
      lastKnown = c;
      for (let r = 0; r < rows; r++) shares[r * columns + c] = acc[r];
    }
    t += res;
  };
  const uncovered = (until: number, isKnown: boolean): void => {
    while (t < until && t <= to) give(isKnown && t + res - 1 <= header.knownUntil);
  };
  // A segment begins with the whole book. Where no gap is flagged it is the book carried into it, so taking it is
  // the same book; where one is flagged it is the only book there is.
  const takeKey = (key: Level[]): void => {
    band.clear();
    acc.fill(0);
    for (const l of key) {
      if (l.price < lo || l.price > hi) continue;
      band.set(levelKey(l.price, l.side), l.shares);
      acc[Math.floor((l.price - lo) / stepsPerRow)] += l.shares;
    }
  };

  for (const seg of segments) {
    uncovered(seg.start + seg.keyBucket * res, carry && !(seg.flags & F_AFTER_GAP));
    takeKey(seg.key);
    let i = 0;
    const cells = seg.cells;
    for (let bucket = seg.keyBucket; bucket < seg.endBucket; bucket++) {
      while (i < cells.length && cells[i].bucket === bucket) {
        const cell = cells[i++];
        if (cell.price < lo || cell.price > hi) continue;
        const k = levelKey(cell.price, cell.side);
        const was = band.get(k) ?? 0;
        if (cell.shares === 0) band.delete(k);
        else band.set(k, cell.shares);
        acc[Math.floor((cell.price - lo) / stepsPerRow)] += cell.shares - was;
      }
      const bt = seg.start + bucket * res;
      if (bt === t && bt <= to) give(true);
    }
    carry = !(seg.flags & F_ENDS_AT_GAP);
  }
  uncovered(to + 1, carry);
  return { ...spec, from, res, columns, priceScale: header.priceScale, knownUntil: header.knownUntil, shares, known, lastKnown };
}

// Resting shares to colour. On a dark chart the empty book is the darkest blue and the thickest levels run through
// white to yellow and orange; on a light chart the empty book is the palest blue and the thickest run through navy
// to orange, so candles keep their contrast on both.
type Stop = [number, number, number, number];
const DARK_STOPS: Stop[] = [
  [0.0, 8, 20, 44],
  [0.12, 13, 40, 84],
  [0.3, 22, 78, 140],
  [0.5, 52, 128, 196],
  [0.68, 130, 186, 232],
  [0.82, 236, 244, 252],
  [0.92, 255, 226, 96],
  [1.0, 255, 158, 44],
];
const LIGHT_STOPS: Stop[] = [
  [0.0, 234, 241, 250],
  [0.15, 200, 220, 243],
  [0.35, 142, 182, 229],
  [0.55, 72, 127, 201],
  [0.75, 26, 72, 152],
  [0.88, 12, 32, 88],
  [0.95, 255, 172, 44],
  [1.0, 238, 112, 22],
];
const EMPTY_ALPHA = 245;
/** A bucket the map does not know: flat grey, unlike any colour of either scale. */
export const UNKNOWN_RGBA: [number, number, number, number] = [112, 118, 130, 96];

const luts: Array<Uint8ClampedArray | null> = [null, null];
function colours(dark: boolean): Uint8ClampedArray {
  const have = luts[dark ? 1 : 0];
  if (have) return have;
  const stops = dark ? DARK_STOPS : LIGHT_STOPS;
  const lut = new Uint8ClampedArray(256 * 3);
  for (let i = 0; i < 256; i++) {
    const t = i / 255;
    let s = 0;
    while (s < stops.length - 2 && t > stops[s + 1][0]) s++;
    const [t0, r0, g0, b0] = stops[s];
    const [t1, r1, g1, b1] = stops[s + 1];
    const f = Math.min(1, Math.max(0, (t - t0) / (t1 - t0)));
    lut[i * 3] = r0 + (r1 - r0) * f;
    lut[i * 3 + 1] = g0 + (g1 - g0) * f;
    lut[i * 3 + 2] = b0 + (b1 - b0) * f;
  }
  luts[dark ? 1 : 0] = lut;
  return lut;
}

/** The colour of a shade (see `depthShade`) on a dark or a light chart, as [r, g, b]. */
export function depthColour(shade: number, dark = true): [number, number, number] {
  const c3 = colours(dark);
  const i = Math.min(255, Math.max(0, Math.round(shade))) * 3;
  return [c3[i], c3[i + 1], c3[i + 2]];
}

/**
 * The shares that take the top of the scale: the 99.5th percentile of the cells that hold any, so one giant order
 * does not turn the rest of the book dark. 1 when nothing rests in the window.
 */
export function depthReference(grid: DepthGrid): number {
  const { shares } = grid;
  const stride = Math.max(1, Math.floor(shares.length / 200_000));
  const sample: number[] = [];
  for (let i = 0; i < shares.length; i += stride) if (shares[i] > 0) sample.push(shares[i]);
  if (!sample.length) return 1;
  const sorted = Float32Array.from(sample).sort();
  return Math.max(1, sorted[Math.min(sorted.length - 1, Math.floor(sorted.length * 0.995))]);
}

/** The index of the colour scale (0 to 255) for shares against the reference. */
export function depthShade(shares: number, reference: number): number {
  if (!(shares > 0)) return 0;
  return 1 + Math.round(Math.sqrt(Math.min(1, shares / reference)) * 254);
}

/** The grid as RGBA pixels, `columns` wide and `rows` tall, the highest price at the top. */
export function depthPixels(grid: DepthGrid, reference = depthReference(grid), dark = true): Uint8ClampedArray {
  const { columns, rows, shares, known } = grid;
  const out = new Uint8ClampedArray(columns * rows * 4);
  const c3 = colours(dark);
  for (let r = 0; r < rows; r++) {
    const y = rows - 1 - r;
    for (let c = 0; c < columns; c++) {
      const o = (y * columns + c) * 4;
      if (!known[c]) {
        out[o] = UNKNOWN_RGBA[0];
        out[o + 1] = UNKNOWN_RGBA[1];
        out[o + 2] = UNKNOWN_RGBA[2];
        out[o + 3] = UNKNOWN_RGBA[3];
        continue;
      }
      const v = shares[r * columns + c];
      const i = depthShade(v, reference) * 3;
      out[o] = c3[i];
      out[o + 1] = c3[i + 1];
      out[o + 2] = c3[i + 2];
      out[o + 3] = v > 0 ? 255 : EMPTY_ALPHA;
    }
  }
  return out;
}

export interface DepthLayer {
  grid: DepthGrid;
  /** The shares that take the top of the colour scale in this image. */
  reference: number;
  /** The colour scale the image was made with, and the milliseconds the grid and the image took. */
  dark?: boolean;
  buildMs?: number;
  /** `grid.columns` by `grid.rows` pixels (see `depthPixels`). */
  image: CanvasImageSource;
}

/** The columns of the grid a candle beginning at `time` (unix seconds) spans, before they are held to the grid. */
export function candleColumns(grid: Pick<DepthGrid, 'from' | 'res'>, time: number, tfSeconds: number): [number, number] {
  const c0 = Math.floor((time - grid.from) / grid.res);
  return [c0, Math.max(c0 + 1, Math.ceil((time + tfSeconds - grid.from) / grid.res))];
}

/** Where a frame put the layer: the image's top and bottom on the canvas, and each candle's slot. */
export interface DepthMapDrawn {
  yTop: number;
  yBottom: number;
  /** The chart area the picture is cut to: pixels from the canvas's left and top. */
  width: number;
  height: number;
  /** A candle (unix seconds of its start): the columns [a, b) of the grid, drawn from `left` to `right` (pixels). */
  slots: Array<{ time: number; a: number; b: number; left: number; right: number }>;
}

/**
 * Lays the layer under the candles: each visible candle's slot takes the columns of its own seconds. The seconds of
 * a forming candle that the map does not hold yet stay empty. Returns where it was put, or null when nothing was.
 */
export function renderDepthMap(hx: HeatmapRenderContext, layer: DepthLayer, tfSeconds: number): DepthMapDrawn | null {
  const { ctx, chartWidth, mainChartHeight, visible, indexToX, mainPriceToY } = hx;
  const g = layer.grid;
  if (!g.columns || !g.rows || g.lastKnown < 0 || !visible.candles.length) return null;
  const dollars = g.priceScale / 1e9;
  // A level is drawn centred on its price: the image begins half a tick under row 0's first level.
  const base = g.lo - g.tickSteps / 2;
  const yBottom = mainPriceToY(base * dollars);
  const yTop = mainPriceToY((base + g.rows * g.stepsPerRow) * dollars);
  const spacing = indexToX(1, 0) - indexToX(0, 0);
  const slots: DepthMapDrawn['slots'] = [];
  ctx.save();
  ctx.imageSmoothingEnabled = false;
  for (let j = 0; j < visible.candles.length; j++) {
    const time = Math.floor(visible.candles[j].time / 1000);
    const [c0, c1] = candleColumns(g, time, tfSeconds);
    const a = Math.max(0, c0);
    const b = Math.min(g.columns, c1, g.lastKnown + 1);
    if (b <= a) continue;
    const x0 = indexToX(visible.startIndex + j, visible.startIndex) - spacing / 2;
    const left = Math.round(x0 + ((a - c0) / (c1 - c0)) * spacing);
    const right = Math.max(left + 1, Math.round(x0 + ((b - c0) / (c1 - c0)) * spacing));
    if (right < 0 || left > chartWidth) continue;
    ctx.drawImage(layer.image, a, 0, b - a, g.rows, left, yTop, right - left, yBottom - yTop);
    slots.push({ time, a, b, left, right });
  }
  ctx.restore();
  return slots.length ? { yTop, yBottom, width: chartWidth, height: mainChartHeight, slots } : null;
}
