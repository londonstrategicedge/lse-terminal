/**
 * Reader of the Nasdaq depth map: the order book through time, as the exchange host answers
 * `GET /v1/depthmap?symbol=&res=&from=&to=` (`application/vnd.lse.depthmap`).
 *
 * Does: decodes every byte of an answer, holds the book a chart holds while it goes through the segments, and gives
 * the window back in shapes a chart can draw:
 *   - `columns`: every bucket of a window with the book as it stood at the bucket's end, or "not known";
 *   - `toHeatmapSnapshots`: one snapshot a bucket inside a price band (`{timestamp, bids_prices, bids_sizes,
 *     asks_prices, asks_sizes}`);
 *   - `toGrid`: the resting shares as two grids of time by price (bids, asks), with the buckets known;
 *   - `tradesIn`: the executions of the window, a bucket, a price and a side each.
 * No dependency; runs in a browser, in Electron and in Node.
 *
 * Invariants: a price is a whole number of price steps (dollars = steps * priceScale / 1e9); side 0 is a bid, 1 an
 * ask. A bucket no segment covers carries the book before it unless the segment before ended at a gap; nothing is
 * known before the first segment's key or past `knownUntil`. Every number is checked to be a safe integer; an answer
 * with a byte unaccounted for throws.
 *
 * Usage:
 *   const map = decodeDepthMap(await response.arrayBuffer());
 *   columns(map, from, to, (t, known, book) => { ... });
 */

export const F_CLOSED = 1;
export const F_AFTER_GAP = 2;
export const F_ENDS_AT_GAP = 4;

export type Side = 0 | 1;

export interface DepthMapHeader {
  /** Seconds a bucket spans: 1, 10 or 60. */
  res: number;
  segmentSeconds: number;
  /** One price step in 1e-9 of a dollar. */
  priceScale: number;
  /** Unix seconds, the last whole second the map is complete to: a bucket whose last second is at or before it is in the answer. */
  knownUntil: number;
}

export interface Level {
  /** Price steps. */
  price: number;
  side: Side;
  shares: number;
  orders: number;
}

export interface Cell extends Level {
  bucket: number;
}

export interface TradeGroup {
  bucket: number;
  /** Price steps. */
  price: number;
  /** 0 no side (an execution against a hidden order), 1 a buyer took, 2 a seller took. */
  side: 0 | 1 | 2;
  shares: number;
  executions: number;
}

export interface Segment {
  /** Unix seconds; bucket b spans [start + b*res, start + (b+1)*res). */
  start: number;
  keyBucket: number;
  endBucket: number;
  flags: number;
  /** Bytes of the segment in the answer. */
  bytes: number;
  key: Level[];
  cells: Cell[];
  trades: TradeGroup[];
}

export interface DepthMap {
  header: DepthMapHeader;
  segments: Segment[];
}

export class DepthMapError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "DepthMapError";
  }
}

/** Dollars of a price in steps. */
export function dollars(header: DepthMapHeader, steps: number): number {
  return (steps * header.priceScale) / 1e9;
}

class Cursor {
  at = 0;
  constructor(readonly b: Uint8Array) {}

  uvarint(): number {
    let v = 0;
    let scale = 1;
    for (let i = 0; ; i++) {
      if (this.at >= this.b.length || i >= 10) throw new DepthMapError("a number runs past the end of its section");
      const byte = this.b[this.at++];
      v += (byte & 0x7f) * scale;
      if (!Number.isSafeInteger(v)) throw new DepthMapError("a number larger than a chart can hold exactly");
      if (!(byte & 0x80)) return v;
      scale *= 128;
    }
  }

  svarint(): number {
    const v = this.uvarint();
    return v % 2 === 0 ? v / 2 : -(v + 1) / 2;
  }
}

function safe(v: bigint, what: string): number {
  const n = Number(v);
  if (!Number.isSafeInteger(n)) throw new DepthMapError(`${what} is larger than a chart can hold exactly`);
  return n;
}

/** The whole answer. Throws DepthMapError unless every byte is accounted for. */
export function decodeDepthMap(body: ArrayBuffer | Uint8Array): DepthMap {
  const b = body instanceof Uint8Array ? body : new Uint8Array(body);
  const dv = new DataView(b.buffer, b.byteOffset, b.byteLength);
  if (b.length < 32 || b[0] !== 0x4c || b[1] !== 0x53 || b[2] !== 0x44 || b[3] !== 0x4d || b[4] !== 1) {
    throw new DepthMapError("not a depth map answer (no LSDM header of version 1)");
  }
  const header: DepthMapHeader = {
    res: dv.getUint32(8, true),
    segmentSeconds: dv.getUint32(12, true),
    priceScale: safe(dv.getBigInt64(16, true), "the price scale"),
    knownUntil: dv.getUint32(28, true),
  };
  if (header.res === 0 || header.priceScale <= 0) throw new DepthMapError("a header with no bucket span or no price step");
  const n = dv.getUint32(24, true);
  const segments: Segment[] = [];
  const c = new Cursor(b);
  let at = 32;
  for (let i = 0; i < n; i++) {
    if (at + 48 > b.length) throw new DepthMapError("a segment's head runs past the end");
    const length = dv.getUint32(at, true);
    const counts = [dv.getUint32(at + 24, true), dv.getUint32(at + 28, true), dv.getUint32(at + 32, true)];
    const sizes = [dv.getUint32(at + 36, true), dv.getUint32(at + 40, true), dv.getUint32(at + 44, true)];
    if (length !== 44 + sizes[0] + sizes[1] + sizes[2] || at + 4 + length > b.length) {
      throw new DepthMapError("a segment's length does not match its sections");
    }
    const seg: Segment = {
      start: safe(dv.getBigUint64(at + 4, true), "a segment's start"),
      keyBucket: dv.getUint32(at + 12, true),
      endBucket: dv.getUint32(at + 16, true),
      flags: b[at + 20],
      bytes: 4 + length,
      key: [],
      cells: [],
      trades: [],
    };
    c.at = at + 48;
    let end = c.at + sizes[0];
    let price = 0;
    for (let k = 0; k < counts[0]; k++) {
      price += c.svarint();
      const v = c.uvarint();
      const orders = c.uvarint();
      seg.key.push({ price, side: (v % 2) as Side, shares: Math.floor(v / 2), orders });
    }
    if (c.at !== end) throw new DepthMapError("the key does not fill its section");
    end = c.at + sizes[1];
    let bucket = 0;
    price = 0;
    for (let k = 0; k < counts[1]; k++) {
      bucket += c.uvarint();
      price += c.svarint();
      const v = c.uvarint();
      const orders = c.uvarint();
      seg.cells.push({ bucket, price, side: (v % 2) as Side, shares: Math.floor(v / 2), orders });
    }
    if (c.at !== end) throw new DepthMapError("the cells do not fill their section");
    end = c.at + sizes[2];
    bucket = 0;
    price = 0;
    for (let k = 0; k < counts[2]; k++) {
      bucket += c.uvarint();
      price += c.svarint();
      const v = c.uvarint();
      const executions = c.uvarint();
      seg.trades.push({ bucket, price, side: (v % 4) as 0 | 1 | 2, shares: Math.floor(v / 4), executions });
    }
    if (c.at !== end) throw new DepthMapError("the trades do not fill their section");
    segments.push(seg);
    at = c.at;
  }
  if (at !== b.length) throw new DepthMapError(`${b.length - at} bytes follow the last segment`);
  return { header, segments };
}

/** A level's key in a DepthBook: price steps * 2 + side. */
export function levelKey(price: number, side: Side): number {
  return price * 2 + side;
}

export function keySide(key: number): Side {
  return (((key % 2) + 2) % 2) as Side;
}

export function keyPrice(key: number): number {
  return (key - keySide(key)) / 2;
}

/** The book a reader of the map holds: `levels` by `levelKey`. */
export class DepthBook {
  readonly levels = new Map<number, { shares: number; orders: number }>();
  /** Segments whose key was not the book carried into them though no gap was flagged: must stay 0. */
  keyMismatches = 0;
  private started = false;

  constructor(readonly res: number) {}

  private take(key: Level[]): void {
    this.levels.clear();
    for (const l of key) this.levels.set(levelKey(l.price, l.side), { shares: l.shares, orders: l.orders });
  }

  private sameAs(key: Level[]): boolean {
    if (key.length !== this.levels.size) return false;
    for (const l of key) {
      const have = this.levels.get(levelKey(l.price, l.side));
      if (!have || have.shares !== l.shares || have.orders !== l.orders) return false;
    }
    return true;
  }

  /** Goes through one segment; calls `onBucket(unix seconds of the bucket's start)` after each bucket it knows. */
  apply(seg: Segment, onBucket?: (t: number) => void): void {
    if (seg.flags & F_AFTER_GAP || !this.started) {
      this.take(seg.key);
    } else if (!this.sameAs(seg.key)) {
      this.keyMismatches++;
      this.take(seg.key);
    }
    this.started = true;
    let i = 0;
    for (let bucket = seg.keyBucket; bucket < seg.endBucket; bucket++) {
      while (i < seg.cells.length && seg.cells[i].bucket === bucket) {
        const cell = seg.cells[i++];
        const k = levelKey(cell.price, cell.side);
        if (cell.shares === 0) this.levels.delete(k);
        else this.levels.set(k, { shares: cell.shares, orders: cell.orders });
      }
      if (onBucket) onBucket(seg.start + bucket * this.res);
    }
    if (i !== seg.cells.length) throw new DepthMapError("a cell lies outside the buckets its segment knows");
  }

  /** The n best levels of a side, best first. */
  best(side: Side, n = 10): Level[] {
    const out: Level[] = [];
    for (const [k, v] of this.levels) {
      if (keySide(k) === side) out.push({ price: keyPrice(k), side, shares: v.shares, orders: v.orders });
    }
    out.sort((a, b) => (side === 0 ? b.price - a.price : a.price - b.price));
    return out.slice(0, n);
  }
}

/**
 * Every bucket of [from, to] (unix seconds, `from` taken down to its bucket), oldest first, each once:
 * `visit(t, known, book)` with t the bucket's start. Inside a segment the book is the map's column at that bucket.
 * A bucket no segment covers carries the book before it, and is known when the segment before did not end at a gap,
 * the segment after does not begin after one, and the bucket's last second is at or before `knownUntil`. Nothing is
 * known before the first segment's key. The book passed is the one being moved along: read it inside `visit`.
 */
export function columns(map: DepthMap, from: number, to: number, visit: (t: number, known: boolean, book: DepthBook) => void): DepthBook {
  const { header, segments } = map;
  const res = header.res;
  const book = new DepthBook(res);
  let carry = false; // a book is held and the segment before did not end at a gap
  let t = Math.floor(from / res) * res; // the next bucket to give
  const uncovered = (until: number, known: boolean): void => {
    for (; t < until && t <= to; t += res) visit(t, known && t + res - 1 <= header.knownUntil, book);
  };
  for (const seg of segments) {
    uncovered(seg.start + seg.keyBucket * res, carry && !(seg.flags & F_AFTER_GAP));
    book.apply(seg, (bt) => {
      if (bt === t && bt <= to) {
        visit(bt, true, book);
        t = bt + res;
      }
    });
    carry = !(seg.flags & F_ENDS_AT_GAP);
  }
  uncovered(to + 1, carry);
  return book;
}

/** One bucket's book inside a price band, as the chart's order book heat map renderer takes it. */
export interface HeatmapSnapshot {
  timestamp: string;
  bids_prices: number[];
  bids_sizes: number[];
  asks_prices: number[];
  asks_sizes: number[];
}

export interface WindowOptions {
  from: number;
  to: number;
  /** The price band drawn, in dollars (the chart's visible range): levels outside it are left out. */
  minPrice: number;
  maxPrice: number;
}

/**
 * One snapshot a known bucket, prices in dollars, stamped with the bucket's START (the book in it is the bucket's
 * end: draw it across the bucket); `unknown` lists the starts of the buckets not known.
 */
export function toHeatmapSnapshots(map: DepthMap, o: WindowOptions): { snapshots: HeatmapSnapshot[]; unknown: number[] } {
  const h = map.header;
  const lo = Math.ceil((o.minPrice * 1e9) / h.priceScale - 1e-6);
  const hi = Math.floor((o.maxPrice * 1e9) / h.priceScale + 1e-6);
  const snapshots: HeatmapSnapshot[] = [];
  const unknown: number[] = [];
  columns(map, o.from, o.to, (t, known, book) => {
    if (!known) {
      unknown.push(t);
      return;
    }
    const s: HeatmapSnapshot = { timestamp: new Date(t * 1000).toISOString(), bids_prices: [], bids_sizes: [], asks_prices: [], asks_sizes: [] };
    for (const [k, v] of book.levels) {
      const price = keyPrice(k);
      if (price < lo || price > hi) continue;
      if (keySide(k) === 0) {
        s.bids_prices.push(dollars(h, price));
        s.bids_sizes.push(v.shares);
      } else {
        s.asks_prices.push(dollars(h, price));
        s.asks_sizes.push(v.shares);
      }
    }
    snapshots.push(s);
  });
  return { snapshots, unknown };
}

export interface DepthGrid {
  /** Unix seconds of column 0's start; column c spans [from + c*res, from + (c+1)*res). */
  from: number;
  res: number;
  columns: number;
  /** Dollars of row 0's lower edge and the dollars a row spans. */
  minPrice: number;
  rowDollars: number;
  rows: number;
  /** Resting shares, row-major: [row * columns + column]. */
  bids: Float32Array;
  asks: Float32Array;
  /** 1 where the column is known. */
  known: Uint8Array;
}

/** The window as two grids of time by price for an image layer; at most `maxRows` rows (several steps a row when the band is tall). */
export function toGrid(map: DepthMap, o: WindowOptions, maxRows = 600): DepthGrid {
  const res = map.header.res;
  const scale = map.header.priceScale / 1e9;
  const lo = Math.floor((o.minPrice * 1e9) / map.header.priceScale + 1e-6);
  const hi = Math.ceil((o.maxPrice * 1e9) / map.header.priceScale - 1e-6);
  const stepsPerRow = Math.max(1, Math.ceil((hi - lo + 1) / maxRows));
  const rows = Math.floor((hi - lo) / stepsPerRow) + 1;
  const from = Math.floor(o.from / res) * res;
  const cols = Math.floor((o.to - from) / res) + 1;
  const g: DepthGrid = {
    from, res, columns: cols, minPrice: lo * scale, rowDollars: stepsPerRow * scale, rows,
    bids: new Float32Array(rows * cols), asks: new Float32Array(rows * cols), known: new Uint8Array(cols),
  };
  columns(map, o.from, o.to, (t, known, book) => {
    const c = (t - from) / res;
    if (!known || c < 0 || c >= cols) return;
    g.known[c] = 1;
    for (const [k, v] of book.levels) {
      const price = keyPrice(k);
      if (price < lo || price > hi) continue;
      const at = Math.floor((price - lo) / stepsPerRow) * cols + c;
      if (keySide(k) === 0) g.bids[at] += v.shares;
      else g.asks[at] += v.shares;
    }
  });
  return g;
}

export interface Bubble {
  /** Unix seconds of the bucket's start. */
  t: number;
  /** Dollars. */
  price: number;
  side: 0 | 1 | 2;
  shares: number;
  executions: number;
}

/** The executions of [from, to], summed as the map holds them: a bucket, a price and a side each. */
export function tradesIn(map: DepthMap, from: number, to: number): Bubble[] {
  const out: Bubble[] = [];
  for (const seg of map.segments) {
    for (const tr of seg.trades) {
      const t = seg.start + tr.bucket * map.header.res;
      if (t >= from && t <= to) out.push({ t, price: dollars(map.header, tr.price), side: tr.side, shares: tr.shares, executions: tr.executions });
    }
  }
  return out;
}
