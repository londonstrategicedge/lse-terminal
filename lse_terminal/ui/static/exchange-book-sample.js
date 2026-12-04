/* Local practice instrument. Prices, sizes and order IDs are fictional. */
"use strict";
class SampleDepth {
  constructor(level) {
    this.level = level;
    this.sequence = 0;
    this.orders = new Map();
    for (const side of ["B", "A"]) {
      for (let i = 0; i < 6; i++) {
        const id = "S-" + side + (i + 1);
        const cents = side === "B" ? 9999 - i : 10001 + i;
        this.orders.set(id, {order_id: id, action: "A", side, price: String(cents * 10000000), size: 4 + i * 2});
      }
    }
  }
  ladder(time) {
    const sides = {B: new Map(), A: new Map()};
    for (const r of this.orders.values()) {
      const levels = sides[r.side], price = Number(r.price);
      const level = levels.get(price) || {size: 0, count: 0};
      level.size += r.size; level.count++; levels.set(price, level);
    }
    const levels = [];
    for (const [side, prefix] of [["B", "bid"], ["A", "ask"]]) {
      const sorted = [...sides[side]].sort(([a], [b]) => side === "B" ? b - a : a - b);
      sorted.forEach(([price, {size, count}], index) => {
        const row = levels[index] ||= {};
        row[prefix + "_px"] = String(price); row[prefix + "_sz"] = size; row[prefix + "_ct"] = count;
      });
    }
    return {levels, ts_event: time};
  }
  snapshot() {
    const time = String(BigInt(Date.now()) * 1000000n);
    const data = this.level === 3 ? {type: "snapshot_orders", orders: [...this.orders.values()]}
      : {type: "snapshot_book", record: this.ladder(time)};
    return [{type: "snapshot_begin"}, data, {type: "snapshot_end", sequence: this.sequence}];
  }
  next() {
    const cycle = Math.floor(this.sequence / 4), step = this.sequence % 4;
    const side = cycle % 2 ? "A" : "B", id = "S-" + (1001 + cycle);
    const base = this.orders.get("S-" + side + (1 + cycle % 3));
    const time = String(BigInt(Date.now()) * 1000000n);
    const record = {action: ["A", "M", "C", "C"][step], side, order_id: id, price: base.price,
      size: [3 + cycle % 5, 8 + cycle % 3, 2, 6 + cycle % 3][step], ts_event: time};
    if (step === 3) this.orders.delete(id);
    else this.orders.set(id, {...record, size: step === 2 ? this.orders.get(id).size - record.size : record.size});
    return {sequence: ++this.sequence, type: this.level === 3 ? "mbo" : "mbp10",
      record: this.level === 3 ? record : this.ladder(time)};
  }
}
if (typeof module !== "undefined") module.exports = SampleDepth;
