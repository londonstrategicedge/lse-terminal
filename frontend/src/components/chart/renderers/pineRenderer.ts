// ─────────────────────────────────────────────────────────────────────
// Pine Script indicators: drawing.
//
// A script is worked out beforehand, off the page's thread (src/lib/pine, public/pine). What reaches this file
// is finished data: a value a bar for every series, and lists of marks, labels, lines, boxes and tables. Nothing
// here calculates; a frame only walks the bars in view (chart rule: precomputed data, index lookups in the draw).
//
// A script that draws over the price is drawn on the main chart. One that wants a pane of its own gets ONE pane,
// with every series of the script in it on one scale.
//
// The bars a script was run on are found again by their times (a binary search a frame), never by a kept
// index: history loaded on the left shifts every index.
// ─────────────────────────────────────────────────────────────────────

import type { SubplotRenderContext } from './subplotRenderer';
import type { PineVisuals, PineSeries, PineRef, PineMark, PineLabel, PineTable } from '@/lib/pine/pineClient';
import { inkOn, readable, scriptText } from './chartInk';

/** What the chart's indicator data carries for a Pine Script indicator. */
export interface PineDrawn {
  id: string;
  name: string;
  display: 'overlay' | 'subplot';
  color: string;
  /** The script's last run: what it drew, the open times (ms) of the bars it ran on, and its error if it had one. */
  pineRun?: () => { visuals: PineVisuals | null; times: Float64Array; error: string } | null;
}

/** CSS-pixel paths from one painted study. Strokes and objects win over broad
 * fills. Within each group the last painted study is the one under the pointer. */
export class PineHitLayer {
  readonly edges = new Path2D();
  readonly objects = new Path2D();
  readonly fills = new Path2D();

  constructor(readonly id: string, readonly bounds: Area) {}
}

export function findPineStudy(layers: PineHitLayer[], x: number, y: number, ctx: CanvasRenderingContext2D | null) {
  if (!layers.length || !ctx) return null;
  ctx.save();
  // Paths are in CSS coordinates, including on a high-DPI display.
  ctx.resetTransform();
  ctx.lineWidth = 10;
  ctx.lineJoin = 'round';
  ctx.lineCap = 'round';
  ctx.setLineDash([]);
  try {
    let filled: string | null = null;
    for (let i = layers.length - 1; i >= 0; i--) {
      const { id, bounds, edges, objects, fills } = layers[i];
      if (x < bounds.left || x > bounds.right || y < bounds.top || y > bounds.bottom) continue;
      if (ctx.isPointInStroke(edges, x, y) || ctx.isPointInPath(objects, x, y)) return id;
      if (!filled && ctx.isPointInPath(fills, x, y)) filled = id;
    }
    return filled;
  } finally {
    ctx.restore();
  }
}

interface Area {
  hit?: PineHitLayer;
  left: number;
  right: number;
  top: number;
  bottom: number;
  yOf: (v: number) => number;
  /** A pane of the script's own: "above the bar" has no bar to stand on there. */
  pane: boolean;
  /** The chart's background, which a script's writing has to be read on. Absent: the writing is as the script gave it. */
  ground?: string;
}

interface View {
  /** Global index of the first bar in view. */
  start: number;
  /** How many bars are in view. */
  count: number;
  /** Global index of the script's bar 0. */
  offset: number;
  /** First and last of the script's bars that are in view (inclusive), or kTo < kFrom when none. */
  kFrom: number;
  kTo: number;
  /** Pixels between neighbouring bars. */
  step: number;
  x0: number;
}

const FONT = '-apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif';

// The colour a script's writing is drawn in (chartInk.ts, scriptText): its own, unless it stands on the chart or on
// a fill the chart shows through and cannot be read there. A script names its colours without knowing the chart: the
// assistant's "textcolor=color.black" on a label four fifths see-through read on a white chart and not on a black one.
// Kept by its inputs, since a frame asks again for every label in view.
const wordsKept = new Map<string, string>();
function wordsColour(text: string, fill: string | null | undefined, area: Area, under?: string | null, under2?: string | null): string {
  if (!area.ground || !text) return text;
  const key = text + '|' + (fill || '') + '|' + (under || '') + '|' + (under2 || '') + '|' + area.ground;
  let colour = wordsKept.get(key);
  if (colour === undefined) {
    if (wordsKept.size > 400) wordsKept.clear();
    colour = scriptText(text, fill, area.ground, under, under2);
    wordsKept.set(key, colour);
  }
  return colour;
}

// What a script has itself put under a label at bar `k` and price `price`: the box of its own the point lies in (the
// last drawn, which is on top) and the background it gave that bar. A label's words are read on those before the chart:
// white words set in a navy box of the script's stay white on a white chart.
function underLabel(v: PineVisuals, k: number, price: number): { box: string; bar: string } {
  let box = '';
  for (let i = v.boxes.length - 1; i >= 0; i--) {
    const b = v.boxes[i];
    if (!b.bgcolor) continue;
    const left = Math.min(b.left, b.right), right = Math.max(b.left, b.right);
    if ((b.extend === 'left' || b.extend === 'both' || k >= left) && (b.extend === 'right' || b.extend === 'both' || k <= right)
      && price <= Math.max(b.top, b.bottom) && price >= Math.min(b.top, b.bottom)) { box = b.bgcolor; break; }
  }
  let bar = '';
  const at = Math.round(k);
  for (let i = v.backgrounds.length - 1; i >= 0 && !bar; i--) {
    const index = v.backgrounds[i].index[at];
    if (index) bar = v.backgrounds[i].palette[index - 1] || '';
  }
  return { box, bar };
}
const SIZE: Record<string, number> = { tiny: 3, small: 4.5, normal: 6, large: 8, huge: 11, auto: 4.5 };
const TEXT_SIZE: Record<string, number> = { tiny: 9, small: 10, normal: 12, large: 14, huge: 18, auto: 12 };

function lowerBound(t: Float64Array, value: number): number {
  let lo = 0;
  let hi = t.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (t[mid] < value) lo = mid + 1; else hi = mid;
  }
  return lo;
}

/** Where the script's bars lie among the chart's, found by time. Null when none of them is in view. */
function viewOf(cx: SubplotRenderContext, times: Float64Array | null | undefined, n: number): View | null {
  const candles = cx.visible.candles as { time: number }[];
  const count = candles.length;
  if (!times || !count || !n || times.length !== n) return null;
  const first = candles[0].time;
  const last = candles[count - 1].time;
  if (last < times[0] || first > times[n - 1]) return null;
  // one bar both sides hold: the first of the script's bars at or after the first bar in view
  const k = lowerBound(times, first > times[0] ? first : times[0]);
  if (k >= n) return null;
  const wanted = times[k];
  let lo = 0;
  let hi = count;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (candles[mid].time < wanted) lo = mid + 1; else hi = mid;
  }
  if (lo >= count || candles[lo].time !== wanted) return null;
  const start = cx.visible.startIndex;
  const offset = start + lo - k;
  const x0 = cx.indexToX(start, start);
  const step = cx.indexToX(start + 1, start) - x0;
  const kFrom = Math.max(0, start - offset);
  const kTo = Math.min(n - 1, start + count - 1 - offset);
  return { start, count, offset, kFrom, kTo, step, x0 };
}

function xOfK(view: View, k: number): number {
  return view.x0 + (k + view.offset - view.start) * view.step;
}

function dashOf(dash: string): number[] {
  if (dash === 'dashed') return [6, 4];
  if (dash === 'dotted') return [2, 3];
  return [];
}

function colourAt(s: { color: string; palette: string[] | null; colorIndex: Uint8Array | null }, k: number): string {
  if (!s.colorIndex) return s.color;
  const i = s.colorIndex[k];
  return i ? (s.palette as string[])[i - 1] : s.color;
}

// ── series ───────────────────────────────────────────────────────────
function drawSeries(ctx: CanvasRenderingContext2D, s: PineSeries, view: View, area: Area) {
  const values = s.values;
  const { kFrom, kTo } = view;
  if (kTo < kFrom) return;

  if (s.style === 'histogram' || s.style === 'columns') {
    const zero = Math.min(area.bottom, Math.max(area.top, area.yOf(0)));
    const w = s.style === 'columns' ? Math.max(1, view.step * 0.8) : Math.max(1, Math.min(4, view.step * 0.25));
    for (let k = kFrom; k <= kTo; k++) {
      const v = values[k];
      if (v !== v) continue;
      const y = area.yOf(v);
      ctx.fillStyle = colourAt(s, k);
      const x = xOfK(view, k) - w / 2, top = Math.min(y, zero), h = Math.max(1, Math.abs(y - zero));
      ctx.fillRect(x, top, w, h);
      area.hit?.objects.rect(x, top, w, h);
    }
    return;
  }

  if (s.style === 'circles' || s.style === 'cross') {
    const r = Math.max(1.5, Math.min(3.5, view.step * 0.3)) + (s.width - 1) * 0.5;
    ctx.lineWidth = 1.5;
    for (let k = kFrom; k <= kTo; k++) {
      const v = values[k];
      if (v !== v) continue;
      const x = xOfK(view, k);
      const y = area.yOf(v);
      const c = colourAt(s, k);
      area.hit?.objects.rect(x - r - 2, y - r - 2, 2 * r + 4, 2 * r + 4);
      if (s.style === 'circles') {
        ctx.fillStyle = c;
        ctx.beginPath();
        ctx.arc(x, y, r, 0, Math.PI * 2);
        ctx.fill();
      } else {
        ctx.strokeStyle = c;
        ctx.beginPath();
        ctx.moveTo(x - r, y); ctx.lineTo(x + r, y);
        ctx.moveTo(x, y - r); ctx.lineTo(x, y + r);
        ctx.stroke();
      }
    }
    return;
  }

  // line, stepline, area. One bar to each side of the view, so that a line runs to the edge.
  const from = Math.max(0, kFrom - 1);
  const to = Math.min(values.length - 1, kTo + 1);
  const step = s.style === 'stepline';

  if (s.style === 'area') {
    const floor = Math.min(area.bottom, Math.max(area.top, area.yOf(0)));
    ctx.fillStyle = s.color;
    let open = false;
    const fill = area.hit?.fills;
    let firstX = 0;
    let lastX = 0;
    for (let k = from; k <= to + 1; k++) {
      const v = k <= to ? values[k] : NaN;
      if (v === v) {
        const x = xOfK(view, k);
        if (!open) { ctx.beginPath(); ctx.moveTo(x, area.yOf(v)); open = true; firstX = x; } else ctx.lineTo(x, area.yOf(v));
        if (k === from || Number.isNaN(values[k - 1])) fill?.moveTo(x, area.yOf(v));
        else fill?.lineTo(x, area.yOf(v));
        lastX = x;
      } else if (open) {
        fill?.lineTo(lastX, floor);
        fill?.lineTo(firstX, floor);
        fill?.closePath();
        ctx.lineTo(lastX, floor);
        ctx.lineTo(firstX, floor);
        ctx.closePath();
        ctx.fill();
        open = false;
      }
    }
  }

  ctx.lineWidth = s.width;
  ctx.lineJoin = 'round';
  let started = false;
  let current = '';
  let prevY = 0;
  for (let k = from; k <= to; k++) {
    const v = values[k];
    if (v !== v) {
      if (started) { ctx.stroke(); started = false; }
      continue;
    }
    const x = xOfK(view, k);
    const y = area.yOf(v);
    const c = colourAt(s, k);
    const edge = area.hit?.edges;
    if (!started) edge?.moveTo(x, y);
    else {
      if (step) edge?.lineTo(x, prevY);
      edge?.lineTo(x, y);
    }
    if (!started) {
      ctx.beginPath();
      ctx.strokeStyle = c;
      current = c;
      ctx.moveTo(x, y);
      started = true;
    } else {
      if (step) ctx.lineTo(x, prevY);
      if (c !== current) {
        // the piece that ends at this bar takes this bar's colour
        ctx.stroke();
        ctx.beginPath();
        ctx.strokeStyle = c;
        current = c;
        if (step) { ctx.moveTo(x, prevY); } else { ctx.moveTo(xOfK(view, k - 1), prevY); }
      }
      ctx.lineTo(x, y);
    }
    prevY = y;
  }
  if (started) ctx.stroke();
}

function valueOfRef(v: PineVisuals, ref: PineRef, k: number): number {
  if (ref.kind === 'hline') return v.hlines[ref.index] ? v.hlines[ref.index].price : NaN;
  const s = v.series[ref.index];
  return s ? s.values[k] : NaN;
}

function drawFills(ctx: CanvasRenderingContext2D, v: PineVisuals, view: View, area: Area) {
  const { kFrom, kTo } = view;
  for (let f = 0; f < v.fills.length; f++) {
    const fill = v.fills[f];
    ctx.fillStyle = fill.color;
    let runStart = -1;
    for (let k = kFrom; k <= kTo + 1; k++) {
      const a = k <= kTo ? valueOfRef(v, fill.a, k) : NaN;
      const b = k <= kTo ? valueOfRef(v, fill.b, k) : NaN;
      const both = a === a && b === b;
      if (both && runStart < 0) runStart = k;
      if (!both && runStart >= 0) {
        const end = k - 1;
        const path = new Path2D();
        path.moveTo(xOfK(view, runStart), area.yOf(valueOfRef(v, fill.a, runStart)));
        for (let j = runStart + 1; j <= end; j++) path.lineTo(xOfK(view, j), area.yOf(valueOfRef(v, fill.a, j)));
        for (let j = end; j >= runStart; j--) path.lineTo(xOfK(view, j), area.yOf(valueOfRef(v, fill.b, j)));
        path.closePath();
        ctx.fill(path);
        area.hit?.fills.addPath(path);
        runStart = -1;
      }
    }
  }
}

function drawBackgrounds(ctx: CanvasRenderingContext2D, v: PineVisuals, view: View, area: Area) {
  const { kFrom, kTo } = view;
  for (let b = 0; b < v.backgrounds.length; b++) {
    const bg = v.backgrounds[b];
    for (let k = kFrom; k <= kTo; k++) {
      const i = bg.index[k];
      if (!i) continue;
      ctx.fillStyle = bg.palette[i - 1];
      const x = xOfK(view, k) - view.step / 2;
      ctx.fillRect(x, area.top, view.step + 0.5, area.bottom - area.top);
      area.hit?.fills.rect(x, area.top, view.step + 0.5, area.bottom - area.top);
    }
  }
}

function drawHlines(ctx: CanvasRenderingContext2D, v: PineVisuals, area: Area) {
  for (let h = 0; h < v.hlines.length; h++) {
    const line = v.hlines[h];
    const y = area.yOf(line.price);
    if (y < area.top - 1 || y > area.bottom + 1) continue;
    ctx.strokeStyle = line.color;
    ctx.lineWidth = line.width;
    ctx.setLineDash(dashOf(line.dash));
    ctx.beginPath();
    area.hit?.edges.moveTo(area.left, y);
    area.hit?.edges.lineTo(area.right, y);
    ctx.moveTo(area.left, y);
    ctx.lineTo(area.right, y);
    ctx.stroke();
  }
  ctx.setLineDash([]);
}

// ── shapes ───────────────────────────────────────────────────────────
function drawGlyph(ctx: CanvasRenderingContext2D, glyph: string, x: number, y: number, r: number, colour: string) {
  ctx.fillStyle = colour;
  ctx.strokeStyle = colour;
  ctx.lineWidth = 1.5;
  ctx.beginPath();
  switch (glyph) {
    case 'triangle_up': case 'triangleup':
      ctx.moveTo(x, y - r); ctx.lineTo(x - r, y + r); ctx.lineTo(x + r, y + r); ctx.closePath(); ctx.fill(); break;
    case 'triangle_down': case 'triangledown':
      ctx.moveTo(x, y + r); ctx.lineTo(x - r, y - r); ctx.lineTo(x + r, y - r); ctx.closePath(); ctx.fill(); break;
    case 'arrow_up': case 'arrowup':
      ctx.moveTo(x, y - r); ctx.lineTo(x - r, y); ctx.lineTo(x - r * 0.35, y); ctx.lineTo(x - r * 0.35, y + r);
      ctx.lineTo(x + r * 0.35, y + r); ctx.lineTo(x + r * 0.35, y); ctx.lineTo(x + r, y); ctx.closePath(); ctx.fill(); break;
    case 'arrow_down': case 'arrowdown':
      ctx.moveTo(x, y + r); ctx.lineTo(x - r, y); ctx.lineTo(x - r * 0.35, y); ctx.lineTo(x - r * 0.35, y - r);
      ctx.lineTo(x + r * 0.35, y - r); ctx.lineTo(x + r * 0.35, y); ctx.lineTo(x + r, y); ctx.closePath(); ctx.fill(); break;
    case 'cross':
      ctx.moveTo(x - r, y); ctx.lineTo(x + r, y); ctx.moveTo(x, y - r); ctx.lineTo(x, y + r); ctx.stroke(); break;
    case 'xcross':
      ctx.moveTo(x - r, y - r); ctx.lineTo(x + r, y + r); ctx.moveTo(x - r, y + r); ctx.lineTo(x + r, y - r); ctx.stroke(); break;
    case 'diamond':
      ctx.moveTo(x, y - r); ctx.lineTo(x + r, y); ctx.lineTo(x, y + r); ctx.lineTo(x - r, y); ctx.closePath(); ctx.fill(); break;
    case 'square':
      ctx.fillRect(x - r, y - r, r * 2, r * 2); break;
    case 'flag':
      ctx.moveTo(x - r * 0.6, y + r); ctx.lineTo(x - r * 0.6, y - r); ctx.stroke();
      ctx.beginPath(); ctx.moveTo(x - r * 0.6, y - r); ctx.lineTo(x + r, y - r * 0.4); ctx.lineTo(x - r * 0.6, y + r * 0.2); ctx.closePath(); ctx.fill(); break;
    default:
      ctx.arc(x, y, r, 0, Math.PI * 2); ctx.fill();
  }
}

/** A bubble with words in it, its point at (x, y). `side` is where the body lies from the point. */
function drawBubble(ctx: CanvasRenderingContext2D, text: string, x: number, y: number, side: 'above' | 'below' | 'left' | 'right' | 'centre', fill: string, ink: string, px: number, hit?: PineHitLayer) {
  ctx.font = `${px}px ${FONT}`;
  // one line is the usual case and is drawn as it is; more lines (four at most) are cut out of the string
  const many = text.indexOf('\n') >= 0;
  let lines = 1;
  let width = 0;
  let from = 0;
  if (!many) {
    width = ctx.measureText(text).width;
  } else {
    for (let i = 0; i <= text.length && lines <= 4; i++) {
      if (i === text.length || text.charCodeAt(i) === 10) {
        const w = ctx.measureText(text.slice(from, i)).width;
        if (w > width) width = w;
        from = i + 1;
        if (i < text.length) lines++;
      }
    }
    if (lines > 4) lines = 4;
  }
  const lineH = px + 2;
  const w = Math.max(10, width + 10);
  const h = lines * lineH + 6;
  const tip = 5;
  let bx = x - w / 2;
  let by = y - h / 2;
  if (side === 'above') by = y - tip - h;
  else if (side === 'below') by = y + tip;
  else if (side === 'left') bx = x - tip - w;
  else if (side === 'right') bx = x + tip;
  hit?.objects.rect(bx, by, w, h);
  if (fill) {
    ctx.fillStyle = fill;
    ctx.beginPath();
    ctx.rect(bx, by, w, h);
    if (side === 'above') { ctx.moveTo(x - tip, by + h); ctx.lineTo(x, y); ctx.lineTo(x + tip, by + h); }
    else if (side === 'below') { ctx.moveTo(x - tip, by); ctx.lineTo(x, y); ctx.lineTo(x + tip, by); }
    else if (side === 'left') { ctx.moveTo(bx + w, y - tip); ctx.lineTo(x, y); ctx.lineTo(bx + w, y + tip); }
    else if (side === 'right') { ctx.moveTo(bx, y - tip); ctx.lineTo(x, y); ctx.lineTo(bx, y + tip); }
    ctx.fill();
  }
  ctx.fillStyle = ink;
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  if (!many) {
    ctx.fillText(text, bx + w / 2, by + 3 + lineH / 2);
  } else {
    let line = 0;
    from = 0;
    for (let i = 0; i <= text.length && line < lines; i++) {
      if (i === text.length || text.charCodeAt(i) === 10) {
        ctx.fillText(text.slice(from, i), bx + w / 2, by + 3 + lineH * line + lineH / 2);
        from = i + 1;
        line++;
      }
    }
  }
  ctx.textAlign = 'left';
  ctx.textBaseline = 'alphabetic';
}

function barEdge(cx: SubplotRenderContext, view: View, k: number, high: boolean): number {
  const c = (cx.visible.candles as { high: number; low: number }[])[k + view.offset - view.start];
  if (!c) return NaN;
  return cx.mainPriceToY(high ? c.high : c.low);
}

function drawMarks(cx: SubplotRenderContext, marks: PineMark[], view: View, area: Area) {
  const ctx = cx.ctx;
  for (let m = 0; m < marks.length; m++) {
    const mark = marks[m];
    const at = mark.at;
    // the first mark at or after the view's first bar
    let lo = 0;
    let hi = at.length;
    while (lo < hi) { const mid = (lo + hi) >> 1; if (at[mid] < view.kFrom) lo = mid + 1; else hi = mid; }
    const r = SIZE[mark.size] || SIZE.small;
    for (let i = lo; i < at.length && at[i] <= view.kTo; i++) {
      const k = at[i];
      const x = xOfK(view, k);
      const where = (mark.locations && mark.locations[i]) || mark.location;
      const glyph = (mark.glyphs && mark.glyphs[i]) || mark.glyph;
      const colour = mark.colorIndex && mark.colorIndex[i] ? (mark.palette as string[])[mark.colorIndex[i] - 1] : mark.color;
      let y: number;
      let over = true;   // words go over the shape, or under it
      if (where === 'absolute') y = area.yOf(mark.prices ? mark.prices[i] : NaN);
      else if (where === 'top' || (area.pane && where === 'above')) y = area.top + r + 4;
      else if (where === 'bottom' || (area.pane && where === 'below')) { y = area.bottom - r - 4; over = false; }
      else if (where === 'below') { y = barEdge(cx, view, k, false) + r + 5; over = false; }
      else y = barEdge(cx, view, k, true) - r - 5;
      if (y !== y) continue;
      area.hit?.objects.rect(x - r - 2, y - r - 2, 2 * r + 4, 2 * r + 4);
      if (glyph === 'label_up' || glyph === 'labelup') {
        drawBubble(ctx, mark.text, x, y - r, 'below', colour, wordsColour(mark.textcolor || '#FFFFFF', colour, area), 10, area.hit);
      } else if (glyph === 'label_down' || glyph === 'labeldown') {
        drawBubble(ctx, mark.text, x, y + r, 'above', colour, wordsColour(mark.textcolor || '#FFFFFF', colour, area), 10, area.hit);
      } else {
        if (glyph === 'char') {
          ctx.fillStyle = colour;
          ctx.font = `${Math.round(r * 2.4)}px ${FONT}`;
          ctx.textAlign = 'center';
          ctx.textBaseline = 'middle';
          ctx.fillText(mark.char, x, y);
          ctx.textAlign = 'left';
          ctx.textBaseline = 'alphabetic';
        } else {
          drawGlyph(ctx, glyph, x, y, r, colour);
        }
        if (mark.text) {
          ctx.fillStyle = wordsColour(mark.textcolor || colour, '', area);
          ctx.font = `10px ${FONT}`;
          ctx.textAlign = 'center';
          const baseline = over ? y - r - 4 : y + r + 11;
          ctx.fillText(mark.text, x, baseline);
          if (area.hit) {
            const width = ctx.measureText(mark.text).width;
            area.hit.objects.rect(x - width / 2, baseline - 10, width, 12);
          }
          ctx.textAlign = 'left';
        }
      }
    }
  }
}

// ── drawings ─────────────────────────────────────────────────────────
function drawLines(ctx: CanvasRenderingContext2D, v: PineVisuals, view: View, area: Area) {
  for (let i = 0; i < v.lines.length; i++) {
    const line = v.lines[i];
    let x1 = xOfK(view, line.x1);
    let y1 = area.yOf(line.y1);
    let x2 = xOfK(view, line.x2);
    let y2 = area.yOf(line.y2);
    if (x1 !== x1 || x2 !== x2 || y1 !== y1 || y2 !== y2) continue;
    const dx = x2 - x1;
    const dy = y2 - y1;
    if (dx !== 0) {
      const slope = dy / dx;
      const leftward = line.extend === 'left' || line.extend === 'both';
      const rightward = line.extend === 'right' || line.extend === 'both';
      // "left" and "right" are from the first point to the second, as the script gave them
      const extendFirst = dx > 0 ? leftward : rightward;
      const extendSecond = dx > 0 ? rightward : leftward;
      if (extendFirst) { const nx = dx > 0 ? area.left : area.right; y1 = y1 + (nx - x1) * slope; x1 = nx; }
      if (extendSecond) { const nx = dx > 0 ? area.right : area.left; y2 = y2 + (nx - x2) * slope; x2 = nx; }
    } else if (line.extend !== 'none') {
      y1 = area.top; y2 = area.bottom;
    }
    if (Math.max(x1, x2) < area.left || Math.min(x1, x2) > area.right) continue;
    ctx.strokeStyle = line.color;
    ctx.lineWidth = line.width;
    ctx.setLineDash(dashOf(line.dash));
    ctx.beginPath();
    area.hit?.edges.moveTo(x1, y1);
    area.hit?.edges.lineTo(x2, y2);
    ctx.moveTo(x1, y1);
    ctx.lineTo(x2, y2);
    ctx.stroke();
  }
  ctx.setLineDash([]);
}

function drawBoxes(ctx: CanvasRenderingContext2D, v: PineVisuals, view: View, area: Area) {
  for (let i = 0; i < v.boxes.length; i++) {
    const box = v.boxes[i];
    let left = xOfK(view, Math.min(box.left, box.right));
    let right = xOfK(view, Math.max(box.left, box.right));
    const top = area.yOf(Math.max(box.top, box.bottom));
    const bottom = area.yOf(Math.min(box.top, box.bottom));
    if (left !== left || right !== right || top !== top || bottom !== bottom) continue;
    if (box.extend === 'left' || box.extend === 'both') left = area.left;
    if (box.extend === 'right' || box.extend === 'both') right = area.right;
    if (right < area.left || left > area.right) continue;
    if (box.bgcolor) area.hit?.fills.rect(left, top, right - left, bottom - top);
    if (box.bgcolor) { ctx.fillStyle = box.bgcolor; ctx.fillRect(left, top, right - left, bottom - top); }
    if (box.border_color && box.border_width > 0) {
      ctx.strokeStyle = box.border_color;
      ctx.lineWidth = box.border_width;
      ctx.setLineDash(dashOf(box.dash));
      area.hit?.edges.rect(left, top, right - left, bottom - top);
      ctx.strokeRect(left, top, right - left, bottom - top);
      ctx.setLineDash([]);
    }
    if (box.text) {
      ctx.fillStyle = wordsColour(box.text_color, box.bgcolor, area);
      ctx.font = `11px ${FONT}`;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText(box.text, (Math.max(left, area.left) + Math.min(right, area.right)) / 2, (top + bottom) / 2);
      ctx.textAlign = 'left';
      ctx.textBaseline = 'alphabetic';
    }
  }
}

function drawLabel(cx: SubplotRenderContext, label: PineLabel, view: View, area: Area, v: PineVisuals) {
  const ctx = cx.ctx;
  const x = xOfK(view, label.x);
  if (x !== x || x < area.left - 200 || x > area.right + 200) return;
  let y: number;
  const whole = Math.round(label.x);
  if (label.yloc === 'above') y = area.pane ? area.top + 6 : barEdge(cx, view, whole, true) - 4;
  else if (label.yloc === 'below') y = area.pane ? area.bottom - 6 : barEdge(cx, view, whole, false) + 4;
  else y = area.yOf(label.y);
  if (y !== y) return;
  const px = TEXT_SIZE[label.size] || 12;
  const style = label.style;
  // words with no body stand on the chart itself; every other style has the label's own colour under them
  const bare = style === 'none' || style === 'label_none';
  // (only a label set at a price has a point a box can hold; one set above or below its bar stands clear of them)
  const under = area.ground && label.yloc !== 'above' && label.yloc !== 'below' ? underLabel(v, label.x, label.y) : null;
  const ink = wordsColour(label.textcolor || '#FFFFFF', bare ? '' : label.color, area, under && under.box, under && under.bar);
  if (bare) { drawBubble(ctx, label.text, x, y, 'centre', '', ink, px, area.hit); return; }
  if (style === 'label_up') { drawBubble(ctx, label.text, x, y, 'below', label.color, ink, px, area.hit); return; }
  if (style === 'label_left') { drawBubble(ctx, label.text, x, y, 'right', label.color, ink, px, area.hit); return; }
  if (style === 'label_right') { drawBubble(ctx, label.text, x, y, 'left', label.color, ink, px, area.hit); return; }
  if (style === 'label_center') { drawBubble(ctx, label.text, x, y, 'centre', label.color, ink, px, area.hit); return; }
  if (style.indexOf('label_') === 0 || style === 'label_down') {
    // label_down and the corner styles: the body over the point
    drawBubble(ctx, label.text, x, y, label.yloc === 'below' ? 'below' : 'above', label.color, ink, px, area.hit);
    return;
  }
  // a shape with words beside it
  const r = SIZE[label.size] || SIZE.normal;
  area.hit?.objects.rect(x - r - 2, y - r - 2, 2 * r + 4, 2 * r + 4);
  drawGlyph(ctx, style, x, y, r, label.color || '#2962FF');
  if (label.text) {
    ctx.fillStyle = wordsColour(label.textcolor || label.color || '#2962FF', '', area, under && under.box, under && under.bar);
    ctx.font = `${px}px ${FONT}`;
    ctx.textAlign = 'center';
    ctx.fillText(label.text, x, y - r - 4);
    ctx.textAlign = 'left';
  }
}

function drawTable(ctx: CanvasRenderingContext2D, table: PineTable, area: Area) {
  const cols = Math.min(20, Math.max(1, table.columns));
  const rows = Math.min(40, Math.max(1, table.rows));
  const colW = new Float64Array(cols);
  const rowH = new Float64Array(rows);
  for (let i = 0; i < table.cells.length; i++) {
    const cell = table.cells[i];
    if (cell.column >= cols || cell.row >= rows) continue;
    const px = TEXT_SIZE[cell.size] || 12;
    ctx.font = `${px}px ${FONT}`;
    const w = ctx.measureText(cell.text).width + 12;
    if (w > colW[cell.column]) colW[cell.column] = w;
    if (px + 8 > rowH[cell.row]) rowH[cell.row] = px + 8;
  }
  let width = 0;
  let height = 0;
  for (let c = 0; c < cols; c++) width += colW[c];
  for (let r = 0; r < rows; r++) height += rowH[r];
  if (!(width > 0 && height > 0)) return;
  const pad = 8;
  const pos = table.position;
  let x = area.right - width - pad;
  if (pos.indexOf('left') >= 0) x = area.left + pad;
  else if (pos.indexOf('center') >= 0) x = (area.left + area.right - width) / 2;
  let y = area.top + pad;
  // the top left of the main chart is where the chart writes its own prices
  if (pos.indexOf('top') >= 0 && pos.indexOf('left') >= 0 && !area.pane) y = area.top + 56;
  if (pos.indexOf('bottom') >= 0) y = area.bottom - height - pad;
  else if (pos.indexOf('middle') >= 0) y = (area.top + area.bottom - height) / 2;
  area.hit?.objects.rect(x, y, width, height);
  if (table.bgcolor) { ctx.fillStyle = table.bgcolor; ctx.fillRect(x, y, width, height); }
  for (let i = 0; i < table.cells.length; i++) {
    const cell = table.cells[i];
    if (cell.column >= cols || cell.row >= rows) continue;
    let cx0 = x;
    let cy0 = y;
    for (let c = 0; c < cell.column; c++) cx0 += colW[c];
    for (let r = 0; r < cell.row; r++) cy0 += rowH[r];
    const w = colW[cell.column];
    const h = rowH[cell.row];
    if (cell.bgcolor) { ctx.fillStyle = cell.bgcolor; ctx.fillRect(cx0, cy0, w, h); }
    if (table.border_color && table.border_width > 0) {
      ctx.strokeStyle = table.border_color;
      ctx.lineWidth = table.border_width;
      ctx.strokeRect(cx0, cy0, w, h);
    }
    ctx.fillStyle = wordsColour(cell.text_color, cell.bgcolor, area, table.bgcolor);
    ctx.font = `${TEXT_SIZE[cell.size] || 12}px ${FONT}`;
    ctx.textBaseline = 'middle';
    if (cell.halign === 'left') { ctx.textAlign = 'left'; ctx.fillText(cell.text, cx0 + 6, cy0 + h / 2); }
    else if (cell.halign === 'right') { ctx.textAlign = 'right'; ctx.fillText(cell.text, cx0 + w - 6, cy0 + h / 2); }
    else { ctx.textAlign = 'center'; ctx.fillText(cell.text, cx0 + w / 2, cy0 + h / 2); }
  }
  ctx.textAlign = 'left';
  ctx.textBaseline = 'alphabetic';
  if (table.frame_color && table.frame_width > 0) {
    ctx.strokeStyle = table.frame_color;
    ctx.lineWidth = table.frame_width;
    ctx.strokeRect(x, y, width, height);
  }
}

function drawAll(cx: SubplotRenderContext, id: string, v: PineVisuals, view: View, area: Area) {
  const ctx = cx.ctx;
  ctx.save();
  ctx.beginPath();
  ctx.rect(area.left, area.top, area.right - area.left, area.bottom - area.top);
  ctx.clip();
  if (cx.pineLayers) {
    area.hit = new PineHitLayer(id, area);
    cx.pineLayers.push(area.hit);
  }
  drawBackgrounds(ctx, v, view, area);
  drawFills(ctx, v, view, area);
  drawBoxes(ctx, v, view, area);
  drawHlines(ctx, v, area);
  for (let s = 0; s < v.series.length; s++) drawSeries(ctx, v.series[s], view, area);
  drawLines(ctx, v, view, area);
  drawMarks(cx, v.marks, view, area);
  for (let l = 0; l < v.labels.length; l++) drawLabel(cx, v.labels[l], view, area, v);
  for (let t = 0; t < v.tables.length; t++) drawTable(ctx, v.tables[t], area);
  if (cx.selectedPineId === id && area.hit) {
    ctx.strokeStyle = 'rgba(128,178,255,0.35)';
    ctx.lineWidth = 4;
    ctx.lineJoin = 'round';
    ctx.setLineDash([]);
    ctx.stroke(area.hit.edges);
  }
  ctx.restore();
}

/** What the last frame drew of each script, for the browser walk that proves it: kept only when the page has `window.__lsePineWalk` set. */
function record(ci: PineDrawn, view: View | null, area: Area, v: PineVisuals | null, times: Float64Array | null, error: string) {
  if (typeof window === 'undefined' || !(window as unknown as { __lsePineWalk?: boolean }).__lsePineWalk) return;
  const w = window as unknown as { __lsePine?: Record<string, unknown> };
  if (!w.__lsePine) w.__lsePine = {};
  // `sample` is the newest bar the script drew; `closed` the one before it, which no tick moves any more.
  let sample: { x: number; y: number; color: string; value: number; time: number } | null = null;
  let closed: { x: number; y: number; color: string; value: number; time: number } | null = null;
  if (v && view && v.series.length) {
    const s = v.series[0];
    for (let k = view.kTo; k >= view.kFrom; k--) {
      const value = s.values[k];
      if (value === value) {
        const at = { x: xOfK(view, k), y: area.yOf(value), color: colourAt(s, k), value, time: times ? times[k] : 0 };
        if (!sample) sample = at; else { closed = at; break; }
      }
    }
  }
  w.__lsePine[ci.id] = {
    at: Date.now(), name: ci.name, display: ci.display, error, drawn: !!(v && view), top: area.top, bottom: area.bottom, pane: area.pane,
    offset: view ? view.offset : null, kFrom: view ? view.kFrom : null, kTo: view ? view.kTo : null,
    series: v ? v.series.length : 0, marks: v ? v.marks.length : 0, labels: v ? v.labels.length : 0, lines: v ? v.lines.length : 0,
    boxes: v ? v.boxes.length : 0, tables: v ? v.tables.length : 0, fills: v ? v.fills.length : 0, sample, closed,
  };
}

/**
 * Draws one Pine Script indicator and returns where the next pane starts.
 * Called from the chart's own loop over custom indicators (subplotRenderer.ts).
 */
export function renderPineIndicator(cx: SubplotRenderContext, ci: PineDrawn, currentSubplotY: number): number {
  const ctx = cx.ctx;
  const run = ci.pineRun ? ci.pineRun() : null;
  const v = run ? run.visuals : null;
  const times = run ? run.times : null;
  const error = run ? run.error : '';
  const view = v ? viewOf(cx, times, v.n) : null;

  if (ci.display !== 'subplot') {
    const area: Area = { left: 0, right: cx.chartWidth, top: 0, bottom: cx.mainChartHeight, yOf: cx.mainPriceToY, pane: false, ground: cx.colors.background };
    if (v && view) drawAll(cx, ci.id, v, view, area);
    if (error) {
      ctx.fillStyle = '#ef4444';
      ctx.font = `12px ${FONT}`;
      ctx.textAlign = 'left';
      ctx.fillText(`${ci.name}: ${error}`.slice(0, 160), 8, cx.mainChartHeight - 10);
    }
    record(ci, view, area, v, times, error);
    return currentSubplotY;
  }

  // a pane of the script's own, laid out as the chart lays out its other panes (drawSimpleSubplot)
  const spTop = currentSubplotY;
  const spBottom = spTop + cx.subplotHeight;
  ctx.strokeStyle = cx.colors.textDim;
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.moveTo(0, spTop);
  ctx.lineTo(cx.chartWidth, spTop);
  ctx.stroke();

  let min = Infinity;
  let max = -Infinity;
  if (v && view) {
    for (let s = 0; s < v.series.length; s++) {
      const series = v.series[s];
      const values = series.values;
      for (let k = view.kFrom; k <= view.kTo; k++) {
        const value = values[k];
        if (value === value) { if (value < min) min = value; if (value > max) max = value; }
      }
      if (series.style === 'histogram' || series.style === 'columns' || series.style === 'area') { if (0 < min) min = 0; if (0 > max) max = 0; }
    }
    for (let h = 0; h < v.hlines.length; h++) { const p = v.hlines[h].price; if (p < min) min = p; if (p > max) max = p; }
  }
  if (!(min <= max)) { min = 0; max = 1; }
  const spread = Math.abs(max - min);
  const rangeMin = min - (spread || Math.abs(min) || 1) * 0.05;
  const rangeMax = max + (spread || Math.abs(max) || 1) * 0.05;
  const range = rangeMax - rangeMin || 1;
  const spH = cx.subplotHeight;
  const yOf = (value: number) => spTop + (1 - (value - rangeMin) / range) * spH;
  const area: Area = { left: 0, right: cx.chartWidth, top: spTop, bottom: spBottom, yOf, pane: true, ground: cx.colors.background };
  if (v && view) drawAll(cx, ci.id, v, view, area);

  // the scale at the right, and the name with its values at the left
  ctx.fillStyle = '#6b7280';
  ctx.font = cx.subplotLabelFont;
  ctx.textAlign = 'left';
  if (v && view && v.series.length) {
    const mid = (rangeMin + rangeMax) / 2;
    ctx.fillText(rangeMin.toFixed(2), cx.chartWidth + 5, yOf(rangeMin));
    ctx.fillText(mid.toFixed(2), cx.chartWidth + 5, yOf(mid));
    ctx.fillText(rangeMax.toFixed(2), cx.chartWidth + 5, yOf(rangeMax));
  }
  // the name in the chart's own ink, on a plate of the chart's own ground so that a level of the script does not run
  // through the words. The ground is the chart's background (the user's, whatever the app's theme: chartInk.ts); a
  // chart that hands none over is taken by the page's theme, as before.
  const light = cx.colors.background
    ? inkOn(cx.colors.background) === '#000000'
    : typeof document !== 'undefined' && !document.documentElement.classList.contains('dark');
  ctx.font = `bold 12px ${FONT}`;
  const nameW = ctx.measureText(ci.name).width;
  ctx.fillStyle = light ? 'rgba(255,255,255,0.86)' : 'rgba(19,21,32,0.86)';
  ctx.fillRect(2, spTop + 3, nameW + 10 + (error ? 0 : (v && view ? Math.min(4, v.series.length) * 52 : 0)), 17);
  ctx.fillStyle = light ? '#000000' : '#ffffff';
  ctx.fillText(ci.name, 5, spTop + 15);
  let endX = 13 + nameW;
  if (error) {
    ctx.fillStyle = '#ef4444';
    ctx.font = `12px ${FONT}`;
    const words = error.slice(0, 140);
    ctx.fillText(words, endX, spTop + 15);
    endX += ctx.measureText(words).width + 8;
  } else if (v && view) {
    const hovered = cx.hoveredCandleIndex !== null ? cx.hoveredCandleIndex : view.start + view.count - 1;
    const k = hovered - view.offset;
    for (let s = 0; s < v.series.length && s < 4; s++) {
      const series = v.series[s];
      const value = k >= 0 && k < series.values.length ? series.values[k] : NaN;
      const words = value === value ? value.toFixed(2) : '--';
      const own = k >= 0 && k < series.values.length ? colourAt(series, k) : series.color;
      ctx.fillStyle = cx.colors.background ? readable(own, cx.colors.background, light ? '#000000' : '#ffffff') : own;
      ctx.fillText(words, endX, spTop + 15);
      endX += ctx.measureText(words).width + 8;
    }
  }
  const key = `custom_${ci.id}`;
  cx.subplotLabelEndX[key] = endX;
  cx.indicatorBounds[key] = { top: spTop, bottom: spBottom };
  record(ci, view, area, v, times, error);
  return spBottom;
}
