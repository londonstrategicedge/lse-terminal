/* One subscribed instrument. Snapshot rows stay private until the exchange marks the end. */
"use strict";
class BookActivity {
  constructor(capacity = 16384) {
    this.capacity = capacity;
    this.entries = [];
    this.total = 0;
  }
  get length() { return this.entries.length; }
  add(event) {
    this.entries[this.total % this.capacity] = event;
    this.total++;
  }
  recent(offset = 0, limit = this.length) {
    const rows = [];
    for (let i = offset; i < Math.min(this.length, offset + limit); i++) {
      rows.push(this.entries[(this.total - 1 - i) % this.capacity]);
    }
    return rows;
  }
}
// The session's order events, kept for replay. One row an event the stream delivered live, with its order's state
// before and after it, so the book can be walked back from the present to the oldest row and forward again. Columns
// of numbers, not objects: a busy contract sends several hundred events a second.
class BookTape {
  constructor(capacity = 1048576) {
    this.capacity = capacity;
    this.total = 0;
    this.cols = null;
  }
  get length() { return Math.min(this.total, this.capacity); }
  clear() { this.total = 0; }
  // before, after: the order's [side, price, size] or null where it does not rest.
  add(time, action, id, side, price, size, before, after) {
    const n = this.capacity;
    const c = this.cols || (this.cols = {
      time: new BigInt64Array(n), id: new BigUint64Array(n), action: new Uint8Array(n), side: new Uint8Array(n),
      price: new BigInt64Array(n), size: new Float64Array(n),
      beforeSide: new Uint8Array(n), beforePrice: new BigInt64Array(n), beforeSize: new Float64Array(n),
      afterSide: new Uint8Array(n), afterPrice: new BigInt64Array(n), afterSize: new Float64Array(n)});
    const i = this.total % n, code = s => s === "B" ? 1 : s === "A" ? 2 : 0;
    c.time[i] = time ?? 0n;
    try { c.id[i] = id == null ? 0n : BigInt(id); } catch { c.id[i] = 0n; }
    c.action[i] = "AMCFT".indexOf(action) + 1;
    c.side[i] = code(side); c.price[i] = price ?? 0n; c.size[i] = Number(size) || 0;
    c.beforeSide[i] = before ? code(before[0]) : 0; c.beforePrice[i] = before ? before[1] : 0n; c.beforeSize[i] = before ? before[2] : 0;
    c.afterSide[i] = after ? code(after[0]) : 0; c.afterPrice[i] = after ? after[1] : 0n; c.afterSize[i] = after ? after[2] : 0;
    this.total++;
  }
  // The row of the k-th event kept, the oldest first.
  at(k) { return (this.total - this.length + k) % this.capacity; }
}
class ExchangeBook {
  // relay: the CME address, whose Level 3 is the exchange's order events passed on as they come. Each event names its
  // order whole (a cancel takes the order out whatever size it names, a change to no size takes it out) and, in JSON,
  // the exchange's queue priority. A host that keeps the books says so in its hello ("book": true, to a connection
  // that asked for the book): its join hands over the resting orders once it knows the contract's book; until then
  // the join is empty ("book":"pending") and the book follows in the stream as a snapshot marked restated, which
  // replaces every row and leaves the sequence where it stands. A host whose hello does not say so keeps no book: its
  // join is empty and the rows are only the orders seen since.
  constructor(level, options = {}) {
    this.level = level;
    this.relay = !!options.relay;
    this.kept = false; // the hello said the host keeps the books; it outlives a contract's reset
    this.reset();
  }
  reset() {
    this.phase = "waiting";
    this.epoch = null;
    this.sequence = null;
    this.lastEvent = 0;
    this.activity = new BookActivity();
    this.tape = new BookTape();
    // whole: the rows are every resting order (a snapshot of a known book was applied). pending: the join said the
    // book follows. A relay's empty join that says neither is a book of the orders seen since it opened.
    this.whole = false;
    this.pending = false;
    this.restated = 0;
    this.staged = null;
    this.arrivals = 0;
    this.clearRows();
  }
  clearRows() {
    const rows = this.staged || this;
    rows.orders = new Map();
    rows.prices = {B: new Map(), A: new Map()};
    if (!this.staged) this.levels = {B: [], A: []};
  }
  static integer(value) {
    if (value == null || value === "") return null;
    try { return BigInt(value); } catch { return null; }
  }
  static price(value) {
    const n = ExchangeBook.integer(value);
    return n == null || n >= 9223372036854775807n || n <= -9223372036854775807n ? null : n;
  }
  static format(n) {
    const sign = n < 0n ? "−" : "";
    const magnitude = n < 0n ? -n : n;
    const fraction = (magnitude % 1000000000n).toString().padStart(9, "0").replace(/0+$/, "").padEnd(2, "0");
    return sign + (magnitude / 1000000000n).toLocaleString() + "." + fraction;
  }
  remove(order) {
    const rows = this.staged || this;
    rows.orders.delete(order.id);
    const prices = rows.prices[order.side];
    const members = prices.get(order.price);
    members.delete(order.id);
    if (!members.size) prices.delete(order.price);
  }
  // The orders resting at one price, first in the queue first. Where every one of them carries the exchange's queue
  // priority (the relay's JSON records), by it: the lower number is ahead, whatever order the records came in. Where
  // any has none, in the order they arrived, as before.
  queue(side, price) {
    const members = this.prices[side].get(price);
    if (!members) return [];
    const orders = Array.from(members.values());
    if (orders.length > 1 && orders.every(o => o.priority != null)) {
      orders.sort((a, b) => a.priority < b.priority ? -1 : a.priority > b.priority ? 1 : a.arrival - b.arrival);
    }
    return orders;
  }
  priceLevels(side, limit) {
    if (this.phase !== "ready") return [];
    const prices = Array.from(this.prices[side].keys())
      .sort((a, b) => a === b ? 0 : (a < b) === (side === "A") ? -1 : 1);
    return prices.slice(0, limit).map(price => {
      const members = this.prices[side].get(price);
      let size = 0;
      for (const order of members.values()) size += order.size;
      return {side, price, count: members.size, size};
    });
  }
  static eventTime(r) {
    const ns = ExchangeBook.integer(r.ts_event);
    return ns > 0n && ns < 9223372036854775807n ? ns : null;
  }
  logOrder(r) {
    const action = {A: "Add", M: "Modify", C: "Cancel", F: "Fill", T: "Trade", R: "Reset"}[r.action];
    if (!action || (Number(r.flags) & 32)) return;
    const id = r.order_id == null || String(r.order_id) === "0" ? null : String(r.order_id);
    const old = id && this.orders.get(id);
    this.activity.add({time: ExchangeBook.eventTime(r), sequence: this.sequence, action, id,
      side: ["B", "A"].includes(r.side) ? r.side : old?.side,
      price: ExchangeBook.price(r.price) ?? old?.price, size: r.size});
  }
  noteTime(r) {
    const ns = ExchangeBook.eventTime(r);
    if (ns !== null) this.lastEvent = Math.max(this.lastEvent, Number(ns / 1000000n));
  }
  advance(value) {
    const seq = ExchangeBook.integer(value);
    if (seq != null && this.sequence != null && seq !== this.sequence + 1n) throw new Error("Requesting a fresh snapshot…");
    this.sequence = seq;
  }
  mbo(r) {
    this.noteTime(r);
    if (r.action === "R") { this.clearRows(); return; }
    if (r.order_id == null || !["A", "C", "M"].includes(r.action)) return;
    const rows = this.staged || this;
    const id = String(r.order_id), old = rows.orders.get(id);
    const qty = Number(r.size) || 0;
    if (r.action === "C") {
      if (!this.relay && old && qty > 0 && qty < old.size) old.size -= qty;
      else if (old) this.remove(old);
      return;
    }
    if (this.relay && r.action === "M" && !(qty > 0)) {
      if (old) this.remove(old);
      return;
    }
    const side = r.action === "M" && old ? old.side : r.side;
    const price = ExchangeBook.price(r.price) ?? (r.action === "M" ? old?.price : null);
    const size = qty || (r.action === "M" ? old?.size : 0);
    if ((side !== "A" && side !== "B") || price == null || !(size > 0)) return;
    if (old) this.remove(old);
    // The exchange's queue priority, where the record names one; a change that names none keeps the order's own.
    const priority = ExchangeBook.integer(r.priority) ?? (r.action === "M" ? old?.priority ?? null : null);
    const order = {id, side, price, size, priority, arrival: this.arrivals++};
    rows.orders.set(id, order);
    const prices = rows.prices[side];
    if (!prices.has(price)) prices.set(price, new Map());
    prices.get(price).set(id, order);
  }
  // One live order event applied to the rows and written on the session's tape with what it did to its order.
  keep(r) {
    if (this.phase !== "ready") { this.mbo(r); return; }
    const id = r.order_id == null || String(r.order_id) === "0" ? null : String(r.order_id);
    const was = id ? this.orders.get(id) : null;
    const before = was ? [was.side, was.price, was.size] : null;
    this.mbo(r);
    if (r.action === "R") { this.tape.clear(); return; }
    if (!"AMCFT".includes(r.action) || r.action === "") return;
    const now = id ? this.orders.get(id) : null;
    const side = ["B", "A"].includes(r.side) ? r.side : was?.side ?? now?.side;
    this.tape.add(ExchangeBook.eventTime(r), r.action, id, side,
      ExchangeBook.price(r.price) ?? was?.price ?? now?.price, r.size, before, now ? [now.side, now.price, now.size] : null);
  }
  mbp(r, live) {
    this.noteTime(r);
    const before = this.levels;
    this.levels = {B: [], A: []};
    for (const item of r.levels || []) {
      for (const [side, prefix] of [["B", "bid"], ["A", "ask"]]) {
        const price = ExchangeBook.price(item[prefix + "_px"]), size = Number(item[prefix + "_sz"]);
        if (price == null || !(size > 0)) continue;
        // A priced, nonempty level with no supplied count can be encoded as zero.
        const count = Number(item[prefix + "_ct"]);
        this.levels[side].push({price, size, count: Number.isSafeInteger(count) && count > 0 ? count : null});
      }
    }
    if (!live || (Number(r.flags) & 32)) return;
    const time = ExchangeBook.eventTime(r);
    for (const side of ["B", "A"]) {
      const previous = new Map(before[side].map(row => [row.price, row]));
      for (const row of this.levels[side]) {
        const old = previous.get(row.price);
        previous.delete(row.price);
        if (old && old.size === row.size && old.count === row.count) continue;
        const action = !old ? "Entered" : old.size === row.size ? "Count" : "Size";
        this.activity.add({time, sequence: this.sequence, side, price: row.price, action,
          beforeSize: old?.size, size: row.size, beforeCount: old?.count, count: row.count});
      }
      for (const old of previous.values()) {
        this.activity.add({time, sequence: this.sequence, side, price: old.price, action: "Left",
          beforeSize: old.size, beforeCount: old.count, size: null, count: null});
      }
    }
  }
  apply(m) {
    if (m.type === "snapshot_begin") {
      if (m.restated === true && this.phase === "ready" && this.level === 3) {
        // The whole book again, at the sequence the stream stands at. Its rows are gathered aside and shown at its
        // end, so the page never draws half of it; the activity and the sequence go on.
        const at = ExchangeBook.integer(m.sequence);
        if ((m.epoch != null && this.epoch != null && m.epoch !== this.epoch) || (at != null && this.sequence != null && at !== this.sequence)) {
          throw new Error("Requesting a fresh snapshot…");
        }
        this.staged = {orders: new Map(), prices: {B: new Map(), A: new Map()}};
        return;
      }
      this.reset();
      this.phase = "snapshot"; this.epoch = m.epoch;
      this.pending = m.book === "pending";
      this.whole = !this.pending && (!this.relay || this.kept || m.book === "whole" || Number(m.count) > 0);
      return;
    }
    if (m.type === "hello") { this.kept = m.book === true; return; }
    if (this.phase === "waiting" || (m.epoch != null && this.epoch != null && m.epoch !== this.epoch)) {
      throw new Error("Requesting a fresh snapshot…");
    }
    if (this.staged) {
      if (m.type === "snapshot_orders") { for (const row of m.orders || []) this.mbo(row); return; }
      if (m.type !== "snapshot_end") throw new Error("Requesting a fresh snapshot…");
      const at = ExchangeBook.integer(m.sequence);
      if (at != null && this.sequence != null && at !== this.sequence) throw new Error("Requesting a fresh snapshot…");
      this.orders = this.staged.orders; this.prices = this.staged.prices; this.staged = null;
      this.whole = true; this.pending = false; this.restated++;
      this.tape.clear(); // the rows were replaced whole: no event leads back past this
      return;
    }
    if (m.type === "snapshot_end") {
      if (this.phase !== "snapshot") throw new Error("Requesting a fresh snapshot…");
      this.phase = "ready"; this.sequence = ExchangeBook.integer(m.sequence);
    } else if (this.level === 3) {
      if (m.type === "snapshot_orders" && this.phase === "snapshot") for (const row of m.orders || []) this.mbo(row);
      if (m.type === "snapshot_book" && this.phase === "snapshot" && m.record) this.mbo(m.record);
      if (m.type === "mbo" && m.record) {
        this.advance(m.sequence);
        if (this.phase === "ready") this.logOrder(m.record);
        // A relay's record flagged as a snapshot inside the stream: the exchange host is reading this contract's book
        // anew. What is shown is no longer every resting order; the whole book follows, restated.
        if (this.relay && (Number(m.record.flags) & 32) && m.record.action === "A") { this.whole = false; this.pending = true; }
        this.keep(m.record);
      }
    } else if (["snapshot_book", this.level === 1 ? "mbp1" : "mbp10"].includes(m.type) && m.record) {
      const live = m.type === "mbp10" && this.phase === "ready";
      if (live) this.advance(m.sequence);
      this.mbp(m.record, live);
    }
  }
  // The biggest change of the mid price over one second of the kept session, and the seconds around it: the book before
  // and after, and every event that moved the best bid or the best ask, named for what it was. Nothing is estimated:
  // the book is walked back from the present through every kept event, then forward again.
  //   On the CME stream an order that trades leaves the book first (a C, or an M to a smaller size, stamped to the
  // microsecond) and its fill (F) and the aggressor's trade (T) follow some records later with the same microsecond.
  // A removal with a fill of its order in its microsecond was traded; one without was pulled.
  replay(options = {}) {
    const SECOND = 1000000000n, around = options.around ?? 5, depth = options.depth ?? 5;
    const tape = this.tape, n = tape.length, c = tape.cols;
    if (this.level !== 3 || this.phase !== "ready") return {ok: false, reason: "No live Level 3 book is open."};
    if (this.relay && !this.whole) return {ok: false, reason: "The exchange has not yet handed over every resting order of this book, so its best prices are not certain."};
    if (n < 2) return {ok: false, reason: "No order events have arrived since this book was opened."};
    const levels = {1: new Map(), 2: new Map()};
    for (const [side, code] of [["B", 1], ["A", 2]]) {
      for (const [price, members] of this.prices[side]) {
        let size = 0;
        for (const order of members.values()) size += order.size;
        levels[code].set(price, [size, members.size]);
      }
    }
    let sound = true;
    const put = (side, price, size, sign) => {
      const map = levels[side];
      if (!map) { sound = false; return; }
      let row = map.get(price);
      if (!row) map.set(price, row = [0, 0]);
      row[0] += sign * size; row[1] += sign;
      if (row[1] === 0 && row[0] === 0) map.delete(price);
      else if (row[1] <= 0 || row[0] <= 0) sound = false;
    };
    for (let k = n - 1; k >= 0; k--) {
      const i = tape.at(k);
      if (c.afterSize[i] > 0) put(c.afterSide[i], c.afterPrice[i], c.afterSize[i], -1);
      if (c.beforeSize[i] > 0) put(c.beforeSide[i], c.beforePrice[i], c.beforeSize[i], 1);
    }
    if (!sound) return {ok: false, reason: "The kept events do not lead back to a consistent book."};
    const start = {1: new Map(), 2: new Map()};
    for (const side of [1, 2]) for (const [price, row] of levels[side]) start[side].set(price, row.slice());
    const top = side => { let best = null; for (const p of levels[side].keys()) if (best === null || (side === 1 ? p > best : p < best)) best = p; return best; };
    let bid = top(1), ask = top(2);
    const step = i => {
      if (c.beforeSize[i] > 0) {
        const side = c.beforeSide[i], price = c.beforePrice[i];
        put(side, price, c.beforeSize[i], -1);
        if (!levels[side].has(price)) { if (side === 1 && price === bid) bid = top(1); else if (side === 2 && price === ask) ask = top(2); }
      }
      if (c.afterSize[i] > 0) {
        const side = c.afterSide[i], price = c.afterPrice[i];
        put(side, price, c.afterSize[i], 1);
        if (side === 1) { if (bid === null || price > bid) bid = price; } else if (ask === null || price < ask) ask = price;
      }
    };
    // First walk: when each event took effect and the mid that stood after it. A fill or a trade changes no row and
    // is stamped later than the removal it reports, so it takes the time of the row before it.
    const time = new BigInt64Array(n), mid2 = new Float64Array(n), fills = new Map(), prints = new Map();
    let clock = 0n;
    for (let k = 0; k < n; k++) {
      const i = tape.at(k), action = c.action[i], at = c.time[i];
      if (action >= 4) {
        const micro = at / 1000n;
        if (action === 4) { const list = fills.get(c.id[i]); if (list) list.push(micro); else fills.set(c.id[i], [micro]); }
        else { const row = prints.get(micro); if (row) { row.size += c.size[i]; row.count++; } else prints.set(micro, {side: c.side[i], size: c.size[i], count: 1, id: c.id[i]}); }
      } else if (at > clock) clock = at;
      time[k] = clock;
      step(i);
      mid2[k] = bid === null || ask === null ? NaN : Number(bid + ask);
    }
    if (!sound) return {ok: false, reason: "The kept events do not lead back to a consistent book."};
    let from = -1, to = -1, most = 0, back = -1;
    for (let k = 0; k < n; k++) {
      if (k + 1 < n && time[k + 1] === time[k]) continue; // the state at the end of a moment, not inside it
      const edge = time[k] - SECOND;
      while (back + 1 < n && time[back + 1] <= edge) back++;
      if (back < 0 || !time[back]) continue;
      const change = Math.abs(mid2[k] - mid2[back]);
      if (change > most) { most = change; from = back; to = k; }
    }
    if (to < 0) {
      return {ok: false, reason: Number(time[n - 1] - time[0]) < 1e9
        ? "Less than a second of order events has been kept since this book was opened."
        : "The mid price did not change over any one second of the kept events."};
    }
    const t1 = time[to], t0 = t1 - SECOND, first = t0 - BigInt(around) * SECOND, last = t1 + BigInt(around) * SECOND;
    const wasTraded = (id, at) => { const micro = at / 1000n, list = fills.get(id); return !!list && list.some(m => m === micro || m === micro + 1n || m === micro - 1n); };
    const picture = () => {
      const side = (code, name) => Array.from(levels[code].entries())
        .sort((a, b) => a[0] === b[0] ? 0 : (a[0] < b[0]) === (code === 2) ? -1 : 1).slice(0, depth)
        .map(([price, row]) => ({side: name, price, size: row[0], count: row[1]}));
      return {bids: side(1, "B"), asks: side(2, "A")};
    };
    const seconds = [];
    for (let o = -around; o <= around; o++) {
      const a = t0 + BigInt(o) * SECOND;
      seconds.push({offset: o, from: a, to: a + SECOND, held: a + SECOND > time[0] && a < time[n - 1],
        whole: a >= time[0] && a + SECOND <= time[n - 1], mid: null,
        adds: 0, addSize: 0, pulls: 0, pullSize: 0, fills: 0, fillSize: 0, trades: 0, tradeSize: 0, moves: 0});
    }
    // Second walk, from the same first book: the pictures at the two ends of the second, what happened in each of
    // the seconds around it, and each event that moved a best price.
    for (const side of [1, 2]) { levels[side] = new Map(); for (const [price, row] of start[side]) levels[side].set(price, row.slice()); }
    bid = top(1); ask = top(2);
    // decisive: the changes of a best price that took the mid past where it had been in that second, in the direction
    // of the move. In a fast second the best prices flicker a hundred times; these are the steps the move was made of.
    const decisive = [], gone = new Map(), blank = () => ({trade: 0n, pull: 0n, improve: 0n});
    const cause = {B: blank(), A: blank()}, rising = mid2[to] > mid2[from];
    let before = null, after = null, cursor = 0, changes = 0, far = BigInt(mid2[from]);
    for (let k = 0; k < n; k++) {
      const i = tape.at(k), action = c.action[i], at = time[k];
      const row = at > first && at <= last ? seconds[Number((at - first - 1n) / SECOND)] : null;
      const bid0 = bid, ask0 = ask;
      step(i);
      const inside = k > from && k <= to;
      if (action >= 4) {
        if (row && action === 5) { row.trades++; row.tradeSize += c.size[i]; }
      } else {
        const less = c.beforeSize[i] > 0 && (c.afterSize[i] === 0 || c.afterPrice[i] !== c.beforePrice[i] || c.afterSize[i] < c.beforeSize[i]);
        const left = less ? (c.afterSize[i] > 0 && c.afterPrice[i] === c.beforePrice[i] ? c.beforeSize[i] - c.afterSize[i] : c.beforeSize[i]) : 0;
        const traded = less && wasTraded(c.id[i], c.time[i]);
        if (row) {
          if (action === 1) { row.adds++; row.addSize += c.afterSize[i]; }
          if (less && traded) { row.fills++; row.fillSize += left; }
          else if (less) { row.pulls++; row.pullSize += left; }
          if (bid !== bid0 || ask !== ask0) row.moves++;
        }
        if (inside && less) {
          const key = c.beforeSide[i] + ":" + c.beforePrice[i], tally = gone.get(key) || {traded: 0, fills: 0, pulled: 0, pulls: 0};
          if (traded) { tally.traded += left; tally.fills++; } else { tally.pulled += left; tally.pulls++; }
          gone.set(key, tally);
        }
        if (inside && (bid !== bid0 || ask !== ask0) && bid !== null && ask !== null && bid0 !== null && ask0 !== null) {
          const side = c.afterSize[i] > 0 ? c.afterSide[i] : c.beforeSide[i];
          const better = side === 1 ? bid > bid0 : ask < ask0;
          const key = c.beforeSide[i] + ":" + c.beforePrice[i], tally = better ? null : gone.get(key);
          // What emptied the level: what took most of it in this second; where the two are equal, the last to leave.
          const kind = better ? "improve" : tally && tally.traded !== tally.pulled ? (tally.traded > tally.pulled ? "trade" : "pull") : traded ? "trade" : "pull";
          const micro = c.time[i] / 1000n, print = kind === "trade" ? prints.get(micro) || prints.get(micro + 1n) || prints.get(micro - 1n) : null;
          cause[side === 1 ? "B" : "A"][kind] += (bid + ask) - (bid0 + ask0);
          changes++;
          const beyond = rising ? bid + ask > far : bid + ask < far;
          if (beyond) far = bid + ask;
          if (beyond) decisive.push({time: c.time[i], action: "AMC"[action - 1], side: side === 1 ? "B" : "A", id: String(c.id[i]),
            price: better ? c.afterPrice[i] : c.beforePrice[i], size: better ? c.afterSize[i] : left, cause: kind,
            bidBefore: bid0, bidAfter: bid, askBefore: ask0, askAfter: ask,
            traded: tally ? tally.traded : 0, fills: tally ? tally.fills : 0, pulled: tally ? tally.pulled : 0, pulls: tally ? tally.pulls : 0,
            aggressor: print ? {side: print.side === 1 ? "B" : print.side === 2 ? "A" : null, size: print.size, id: String(print.id)} : null});
          if (!better) gone.delete(key);
        }
      }
      if (k === from) before = picture();
      if (k === to) after = picture();
      // The mid that stood at the end of each of the seconds around: the book after the last event at or before it.
      while (cursor < seconds.length) {
        const edge = seconds[cursor].to;
        if (at > edge) { cursor++; continue; }          // an end before the first event kept: not known
        if (k + 1 < n ? time[k + 1] <= edge : !seconds[cursor].held) break;
        seconds[cursor++].mid = bid === null || ask === null ? null : (bid + ask) / 2n;
      }
    }
    const mid = k => BigInt(mid2[k]) / 2n;
    return {ok: true,
      kept: {events: n, from: time[0], to: time[n - 1], dropped: tape.total > tape.capacity},
      move: {from: t0, to: t1, midBefore: mid(from), midAfter: mid(to), change: (BigInt(mid2[to]) - BigInt(mid2[from])) / 2n,
        provisional: to > n - 200},
      before, after, decisive, changes, seconds,
      causes: {B: {trade: cause.B.trade / 2n, pull: cause.B.pull / 2n, improve: cause.B.improve / 2n},
               A: {trade: cause.A.trade / 2n, pull: cause.A.pull / 2n, improve: cause.A.improve / 2n}},
      clipped: {before: first < time[0], after: last > time[n - 1]}};
  }
  static clock(ns) {
    return new Date(Number(ns / 1000000n)).toISOString().slice(11, 19) + "." + (ns / 1000n % 1000000n).toString().padStart(6, "0");
  }
  static signed(n) { return (n < 0n ? "−" : "+") + ExchangeBook.format(n < 0n ? -n : n); }
  // The replay as words and figures for the assistant: what the Terminal measured, to be reported, not recomputed.
  static replayText(r, symbol, unit = "contracts", limit = 20) {
    const f = ExchangeBook.format, clock = ExchangeBook.clock, signed = ExchangeBook.signed;
    const head = "LEVEL 3 SESSION OPEN IN THE TERMINAL: " + symbol + " (the live order book, order by order). The Terminal measured what follows from every order event it holds; the figures are exact. Answer from them. Do not ask the person to open, select or click anything, and do not say you lack the data.\n";
    if (!r.ok) return head + "The replay could not be made: " + r.reason + "\n";
    const m = r.move, day = new Date(Number(m.to / 1000000n)).toISOString().slice(0, 10), up = m.change > 0n;
    const book = (name, at, p) => name + " at " + clock(at) + ", best first, price x " + unit + " (orders):\n" +
      "  asks: " + (p.asks.map(l => f(l.price) + " x " + l.size + " (" + l.count + ")").join(" | ") || "none") + "\n" +
      "  bids: " + (p.bids.map(l => f(l.price) + " x " + l.size + " (" + l.count + ")").join(" | ") || "none") + "\n";
    const says = e => {
      const name = e.side === "B" ? "BID" : "ASK";
      const what = e.cause === "improve"
        ? (e.action === "A" ? "NEW ORDER" : "REPRICED ORDER") + " " + e.id + " x " + e.size + " improved the price"
        : e.cause === "trade"
          ? "TRADED: " + e.traded + " in " + e.fills + " fill" + (e.fills === 1 ? "" : "s") + (e.pulled ? " (+" + e.pulled + " pulled)" : "") +
            (e.aggressor ? ", aggressor " + (e.aggressor.side === "B" ? "buy " : e.aggressor.side === "A" ? "sell " : "") + e.aggressor.id + " x " + e.aggressor.size : "") + ", last resting order " + e.id
          : "PULLED: " + e.pulled + " in " + e.pulls + " cancel" + (e.pulls === 1 ? "" : "s") + (e.traded ? " (+" + e.traded + " traded)" : "") + ", last order " + e.id;
      return "  " + clock(e.time) + "  " + name + " " + f(e.price) + "  " + what + "  ->  best " + (e.side === "B" ? "bid " + f(e.bidAfter) : "ask " + f(e.askAfter)) + "\n";
    };
    let shown = r.decisive;
    if (shown.length > limit) {
      const weight = e => e.cause === "improve" ? e.size : e.traded + e.pulled;
      const keep = new Set(r.decisive.map((e, i) => [weight(e), i]).sort((x, y) => y[0] - x[0] || x[1] - y[1]).slice(0, limit).map(x => x[1]));
      shown = r.decisive.filter((e, i) => keep.has(i));
    }
    const side = (name, code, was, is) => "  best " + name + " " + (was ? f(was.price) : "none") + " -> " + (is ? f(is.price) : "none") + ": trades clearing it " +
      signed(r.causes[code].trade) + ", resting orders pulled " + signed(r.causes[code].pull) + ", new or repriced orders improving it " + signed(r.causes[code].improve) + "\n";
    return head +
      "Held: " + r.kept.events.toLocaleString("en-GB") + " order events, " + clock(r.kept.from) + " to " + clock(r.kept.to) + " UTC on " + day +
      (r.kept.dropped ? " (the newest only: older events of this session were dropped)" : " (all since the book was opened)") + ". Times are UTC, the exchange's own.\n" +
      "BIGGEST ONE-SECOND MID-PRICE MOVE: " + signed(m.change) + ", mid " + f(m.midBefore) + " -> " + f(m.midAfter) + ", from " + clock(m.from) + " to " + clock(m.to) + ".\n" +
      "WHAT MOVED IT: change of the mid, summed over all " + r.changes + " changes of a best price in that second:\n" +
      side("bid", "B", r.before.bids[0], r.after.bids[0]) + side("ask", "A", r.before.asks[0], r.after.asks[0]) +
      (m.provisional ? "The second ends at the newest events held: trade reports for the last removals may not have arrived, so a removal called pulled may yet prove a trade.\n" : "") +
      book("BOOK BEFORE", m.from, r.before) + book("BOOK AFTER", m.to, r.after) +
      "DECISIVE EVENTS: the " + r.decisive.length + " steps that took the mid to a new " + (up ? "high" : "low") + " in that second" +
      (shown.length < r.decisive.length ? "; the " + shown.length + " of the largest size" : "") + " (sizes in " + unit + "):\n" +
      (shown.map(says).join("") || "  none\n") +
      "THE SECONDS AROUND IT: second (0 is the move), its start, the mid at its end, then count/size of new resting orders, pulls, fills of resting orders and aggressor trades, and changes of a best price:\n" +
      r.seconds.map(s => "  " + (s.offset > 0 ? "+" : "") + s.offset + "  " + clock(s.from).slice(0, 12) + "  " + (s.held
        ? "mid " + (s.mid === null ? "n/a" : f(s.mid)) + "  new " + s.adds + "/" + s.addSize + "  pulls " + s.pulls + "/" + s.pullSize + "  fills " + s.fills + "/" + s.fillSize +
          "  trades " + s.trades + "/" + s.tradeSize + "  changes " + s.moves + (s.whole ? "" : "  (held in part)")
        : "not held") + "\n").join("") +
      (r.clipped.before || r.clipped.after ? "The session held does not reach five full seconds " + (r.clipped.before && r.clipped.after ? "on either side of" : r.clipped.before ? "before" : "after") + " the move.\n" : "");
  }
  rows(side, limit = 40) {
    if (this.phase !== "ready") return [];
    if (this.level !== 3) return this.levels[side];
    const prices = Array.from(this.prices[side].keys()).sort((a, b) => a === b ? 0 : (a < b) === (side === "A") ? -1 : 1);
    const rows = [];
    for (const price of prices) {
      for (const order of this.queue(side, price)) {
        rows.push(order);
        if (rows.length === limit) return rows;
      }
    }
    return rows;
  }
}
if (typeof module !== "undefined") module.exports = ExchangeBook;
