// ============================================================================
// depthMapSource.ts
// Keeps the depth map of the chart's visible window in hand.
//
// The chart calls `want()` on every frame with what is on screen; `want()`
// never waits and returns the layer it has. When the window, the detail or
// the price band on screen is no longer what the layer was built for, this
// asks the local engine for the window (`/api/depth/nasdaq/map`, or
// `/api/depth/cme/map` for a CME contract: the engine adds the saved exchange
// key, the page never sees it), reads the answer and builds the image, then
// asks the chart to draw again. While the chart shows the present, the newest
// part of the map is asked again every few seconds.
//
// Detail by the time on screen: one-second columns up to an hour, ten-second
// columns up to ten hours, one-minute columns beyond (the map is kept for a
// day).
//
// Invariants: one request at a time; a refusal that asking again cannot mend
// (no access, no such instrument) is not asked again for five minutes; a
// layer never begins before the first whole book of its answer, so a chart
// of years builds a grid of the hours that are kept, not of the years.
// ============================================================================

import { decodeDepthMap, type DepthMap } from '../../lib/depthMap';
import {
  buildDepthGrid, depthPixels, depthReference, depthResolution, depthTickSteps,
  type DepthGridSpec, type DepthLayer, type DepthMapDrawn,
} from './renderers/depthMapRenderer';

export type DepthMarket = 'nasdaq' | 'cme';

/**
 * The market and the exchange's own name of what a chart asks the map of: a bare name is a Nasdaq symbol (NVDA), as
 * it always was; a CME contract comes with its market in front (CME:ESZ6) and is asked of the CME route as ESZ6.
 */
export function depthTarget(symbol: string): { market: DepthMarket; name: string } {
  const cme = /^CME:(.+)$/i.exec(symbol || '');
  return cme ? { market: 'cme', name: cme[1] } : { market: 'nasdaq', name: symbol };
}

/**
 * The instrument the depth map is kept for, as a chart asks for it, or null when there is none for the chart:
 * NASDAQ:NVDA on the LSE connection is NVDA; CME:ESZ6 is CME:ESZ6, the contract by the name the CME order book is
 * subscribed with, its market in front so the keeper asks the CME route. `on` is the shell's Depth map button.
 */
export function depthMapSymbolOf(provider: string, symbol: string, on?: boolean): string | null {
  if (!on || provider !== 'lse') return null;
  const nasdaq = /^NASDAQ:([A-Za-z0-9.\-]+)$/i.exec(symbol || '');
  if (nasdaq) return nasdaq[1].toUpperCase();
  const cme = /^CME:([A-Za-z0-9.\-:+_ ]{1,32})$/i.exec(symbol || '');
  return cme && cme[1].trim() === cme[1] ? 'CME:' + cme[1].toUpperCase() : null;
}

export interface DepthWant {
  /** The exchange's own symbol (NVDA), never the venue-qualified one; a CME contract with its market in front (CME:ESZ6). */
  symbol: string;
  /** The seconds on screen, unix seconds. */
  from: number;
  to: number;
  /** The prices on screen, dollars, and the height they take in pixels. */
  minPrice: number;
  maxPrice: number;
  chartHeight: number;
  /** A dark chart (the default) or a light one: the colour scale differs. */
  dark?: boolean;
}

export interface DepthMapStatus {
  state: 'loading' | 'ready' | 'error';
  symbol: string;
  /** Seconds a column spans. */
  res?: number;
  /** Unix seconds the map is complete to. */
  knownUntil?: number;
  /** For `error`: words for the user. `retry` is false when asking again cannot help (no access, no such instrument). */
  message?: string;
  retry?: boolean;
}

/** What the chart last drew of the depth map: the layer's measures and where the frame put it. Null when nothing is drawn. */
export interface DepthMapView extends DepthMapDrawn {
  from: number;
  res: number;
  columns: number;
  lo: number;
  stepsPerRow: number;
  rows: number;
  tickSteps: number;
  priceScale: number;
  knownUntil: number;
  lastKnown: number;
  reference: number;
  dark: boolean;
  buildMs: number;
}

let lastView: DepthMapView | null = null;

/** The chart tells what a frame drew (null: nothing). Read back by `depthMapView`, for the shell and for checks. */
export function noteDepthMapDrawn(layer: DepthLayer | null, drawn: DepthMapDrawn | null): void {
  if (!layer || !drawn) {
    lastView = null;
    return;
  }
  const g = layer.grid;
  lastView = {
    from: g.from, res: g.res, columns: g.columns, lo: g.lo, stepsPerRow: g.stepsPerRow, rows: g.rows, tickSteps: g.tickSteps,
    priceScale: g.priceScale, knownUntil: g.knownUntil, lastKnown: g.lastKnown, reference: layer.reference,
    dark: layer.dark ?? true, buildMs: layer.buildMs ?? 0, ...drawn,
  };
}

export function depthMapView(): DepthMapView | null {
  return lastView;
}

/** How often the newest part is asked again while the chart shows the present, by the seconds a column spans. */
export const TAIL_EVERY_MS: Record<number, number> = { 1: 2000, 10: 5000, 60: 15000 };
/** A map last answered longer ago than this is asked for whole again, not by its tail (seconds). */
const STALE_S: Record<number, number> = { 1: 600, 10: 3600, 60: 6 * 3600 };
const ROW_PIXELS = 2; // a row of the image is at least this tall on screen
const MAX_ROWS = 1200;
const TF_SECONDS: Record<string, number> = {
  '1s': 1, '5s': 5, '10s': 10, '15s': 15, '30s': 30, '1m': 60, '2m': 120, '3m': 180, '5m': 300, '10m': 600,
  '15m': 900, '30m': 1800, '1h': 3600, '2h': 7200, '4h': 14400, '1d': 86400, '1w': 604800, '1M': 2592000,
};

/** Seconds a candle spans: by the timeframe's name, else by the closest two candles given. */
export function timeframeSeconds(timeframe: string, candles: Array<{ time: number }>): number {
  if (TF_SECONDS[timeframe]) return TF_SECONDS[timeframe];
  let best = Infinity;
  for (let i = 1; i < candles.length; i++) {
    const d = (candles[i].time - candles[i - 1].time) / 1000;
    if (d > 0 && d < best) best = d;
  }
  return Number.isFinite(best) ? Math.max(1, Math.round(best)) : 60;
}

/**
 * The rows a layer is built with for what is on screen: a row at least ROW_PIXELS tall, the band two screens high.
 * A share's band never goes under a price of 0; a CME spread trades at 0 and below it, so a CME band may.
 */
export function gridSpecFor(want: DepthWant, from: number, to: number, priceScale: number, tickSteps: number): DepthGridSpec {
  const dollarsPerStep = priceScale / 1e9;
  const span = Math.max(dollarsPerStep, want.maxPrice - want.minPrice);
  const stepsPerPixel = span / Math.max(1, want.chartHeight) / dollarsPerStep;
  const under = Math.floor((want.minPrice - span / 2) / dollarsPerStep);
  const bottom = depthTarget(want.symbol).market === 'cme' ? under : Math.max(0, under);
  const top = Math.ceil((want.maxPrice + span / 2) / dollarsPerStep);
  const ticksPerRow = Math.max(1, Math.ceil((stepsPerPixel * ROW_PIXELS) / tickSteps), Math.ceil((top - bottom + 1) / MAX_ROWS / tickSteps));
  const stepsPerRow = tickSteps * ticksPerRow;
  const lo = Math.floor(bottom / stepsPerRow) * stepsPerRow;
  return { from, to, lo, stepsPerRow, rows: Math.floor((top - lo) / stepsPerRow) + 1, tickSteps };
}

interface Held {
  symbol: string;
  res: number;
  /** What was asked for, unix seconds. */
  from: number;
  to: number;
  /** Asked up to the present: its newest part is kept by the tail. */
  live: boolean;
  /** Unix seconds of the last answer, whole or tail. */
  at: number;
  map: DepthMap;
  tickSteps: number;
}

export class DepthMapSource {
  private held: Held | null = null;
  private layer: (DepthLayer & { of: DepthMap }) | null = null;
  private last: DepthWant | null = null;
  private asking: AbortController | null = null;
  private askTimer: ReturnType<typeof setTimeout> | null = null;
  private buildTimer: ReturnType<typeof setTimeout> | null = null;
  private tailTimer: ReturnType<typeof setInterval> | null = null;
  private tailRes = 0;
  private refused: { symbol: string; until: number } | null = null;
  private gone = false;

  constructor(
    private readonly redraw: () => void,
    private readonly report: (status: DepthMapStatus) => void = () => {},
    private readonly now: () => number = () => Date.now() / 1000,
  ) {}

  /** What the chart shows this frame. Returns the layer in hand for that symbol, or null. Never waits. */
  want(want: DepthWant): DepthLayer | null {
    if (this.gone) return null;
    if (this.last && this.last.symbol !== want.symbol) this.forget();
    this.last = want;
    if (!this.covers(want)) this.askSoon();
    else if (!this.fits(want)) this.buildSoon();
    this.keepTail();
    return this.layer;
  }

  dispose(): void {
    this.gone = true;
    this.forget();
  }

  private forget(): void {
    this.asking?.abort();
    this.asking = null;
    for (const t of [this.askTimer, this.buildTimer]) if (t) clearTimeout(t);
    if (this.tailTimer) clearInterval(this.tailTimer);
    this.askTimer = this.buildTimer = this.tailTimer = null;
    this.held = null;
    this.layer = null;
    this.last = null;
    this.refused = null;
  }

  /** The answer in hand is the one for this window: the same detail, and the window inside what was asked. */
  private covers(want: DepthWant): boolean {
    const h = this.held;
    if (!h || h.res !== depthResolution(want.to - want.from) || h.from > want.from) return false;
    if (h.live) return this.now() - h.at <= (STALE_S[h.res] ?? 3600);
    return h.to >= want.to - h.res;
  }

  /** The layer is the one for this picture: built from the answer in hand, the band on screen inside it, rows not far off. */
  private fits(want: DepthWant): boolean {
    const l = this.layer;
    const h = this.held;
    if (!h) return true; // nothing to build from
    if (!l) return !h.map.segments.length; // an answer with no book builds nothing
    if (l.of !== h.map || (l.dark ?? true) !== (want.dark ?? true)) return false;
    const g = l.grid;
    const dollars = g.priceScale / 1e9;
    const ideal = gridSpecFor(want, g.from, g.to, g.priceScale, g.tickSteps);
    if (g.stepsPerRow > ideal.stepsPerRow * 2 || g.stepsPerRow * 2 < ideal.stepsPerRow) return false;
    return g.lo * dollars <= want.minPrice && (g.lo + g.rows * g.stepsPerRow) * dollars >= want.maxPrice;
  }

  private askSoon(): void {
    if (this.askTimer || this.asking) return;
    const first = this.last;
    if (!first) return;
    if (this.refused && this.refused.symbol === first.symbol && this.now() < this.refused.until) return;
    this.askTimer = setTimeout(() => {
      this.askTimer = null;
      const w = this.last;
      if (!w || this.gone) return;
      const span = Math.max(60, w.to - w.from);
      const present = Math.floor(this.now());
      // A quarter of a screen more on each side, so a small scroll asks for nothing.
      const to = Math.ceil(w.to + span / 4);
      void this.ask(w.symbol, depthResolution(w.to - w.from), Math.floor(w.from - span / 4), Math.min(present, to), to >= present, false);
    }, 150);
  }

  private async ask(symbol: string, res: number, from: number, to: number, live: boolean, tail: boolean): Promise<void> {
    const control = new AbortController();
    this.asking = control;
    if (!tail && !this.layer) this.report({ state: 'loading', symbol, res });
    try {
      const { market, name } = depthTarget(symbol);
      const query = new URLSearchParams({ symbol: name, res: String(res), from: String(from) });
      if (!live) query.set('to', String(to));
      const response = await fetch(`/api/depth/${market}/map?${query}`, { cache: 'no-store', signal: control.signal });
      if (!response.ok) {
        let message = 'The depth map is unavailable. Try again.';
        try {
          const detail = (await response.json())?.detail;
          if (typeof detail === 'string' && detail) message = detail;
        } catch { /* the words above */ }
        const retry = ![400, 401, 403, 404, 409, 413].includes(response.status);
        if (!tail) {
          this.refused = { symbol, until: this.now() + (retry ? 10 : 300) };
          this.report({ state: 'error', symbol, message, retry });
        }
        return;
      }
      const fresh = decodeDepthMap(await response.arrayBuffer());
      if (this.gone || this.last?.symbol !== symbol) return;
      const old = this.held;
      const at = this.now();
      if (!tail) {
        this.held = { symbol, res, from, to, live, at, map: fresh, tickSteps: depthTickSteps(fresh, market) };
      } else if (old && old.symbol === symbol && old.res === res && old.live && fresh.header.priceScale === old.map.header.priceScale) {
        // The answer begins with the last segment held, as it is now: it and what follows replace it.
        const first = fresh.segments.length ? fresh.segments[0].start : Infinity;
        const map = { header: fresh.header, segments: old.map.segments.filter((s) => s.start < first).concat(fresh.segments) };
        // A contract's step is read from every price the answers hold: the newest part may show a finer one.
        const tickSteps = market === 'cme' ? depthTickSteps(map, market) : old.tickSteps;
        this.held = { ...old, to: Math.floor(at), at, map, tickSteps };
      } else {
        return;
      }
      this.refused = null;
      this.build();
      this.report({ state: 'ready', symbol, res, knownUntil: fresh.header.knownUntil });
    } catch (error) {
      if ((error as { name?: string })?.name === 'AbortError') return;
      if (!tail) {
        this.refused = { symbol, until: this.now() + 10 };
        this.report({ state: 'error', symbol, message: 'The depth map is unavailable. Try again.', retry: true });
      }
    } finally {
      if (this.asking === control) {
        this.asking = null;
        // The chart asks again from its next frame: give it one, whatever this answer was.
        if (!this.gone) this.redraw();
      }
    }
  }

  private buildSoon(): void {
    if (this.buildTimer) return;
    this.buildTimer = setTimeout(() => {
      this.buildTimer = null;
      if (!this.gone) this.build();
    }, 80);
  }

  private build(): void {
    const h = this.held;
    const want = this.last;
    if (!h || !want || h.symbol !== want.symbol || typeof document === 'undefined') return;
    const segments = h.map.segments;
    if (!segments.length) {
      this.layer = null;
      return;
    }
    // Nothing is known before the first whole book, nor past what the map is complete to.
    const from = Math.max(h.from, segments[0].start + segments[0].keyBucket * h.res);
    const lastSeg = segments[segments.length - 1];
    const to = Math.min(h.to, Math.max(h.map.header.knownUntil, lastSeg.start + lastSeg.endBucket * h.res - 1));
    if (to < from) {
      this.layer = null;
      return;
    }
    const dark = want.dark ?? true;
    const began = typeof performance !== 'undefined' ? performance.now() : 0;
    const grid = buildDepthGrid(h.map, gridSpecFor(want, from, to, h.map.header.priceScale, h.tickSteps));
    if (!grid.columns || !grid.rows) return;
    const canvas = document.createElement('canvas');
    canvas.width = grid.columns;
    canvas.height = grid.rows;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    const reference = depthReference(grid);
    const image = ctx.createImageData(grid.columns, grid.rows);
    image.data.set(depthPixels(grid, reference, dark));
    ctx.putImageData(image, 0, 0);
    const buildMs = typeof performance !== 'undefined' ? Math.round((performance.now() - began) * 10) / 10 : 0;
    this.layer = { grid, reference, image: canvas, of: h.map, dark, buildMs };
    this.redraw();
  }

  /** While the chart shows the present, the newest part of the map is asked again; when it does not, nothing is. */
  private keepTail(): void {
    const h = this.held;
    const want = this.last;
    const present = this.now();
    const showsPresent = !!h && !!want && h.live && want.to >= present - 2 * Math.max(h.res, 60);
    if (!showsPresent) {
      if (this.tailTimer) clearInterval(this.tailTimer);
      this.tailTimer = null;
      return;
    }
    if (this.tailTimer && this.tailRes === h!.res) return;
    if (this.tailTimer) clearInterval(this.tailTimer);
    this.tailRes = h!.res;
    this.tailTimer = setInterval(() => {
      const held = this.held;
      if (this.gone || !held || !held.live || this.asking || this.askTimer) return;
      if (typeof document !== 'undefined' && document.hidden) return;
      const segments = held.map.segments;
      const from = segments.length ? segments[segments.length - 1].start : held.from;
      void this.ask(held.symbol, held.res, from, 0, true, true);
    }, TAIL_EVERY_MS[h!.res] ?? 5000);
  }
}
