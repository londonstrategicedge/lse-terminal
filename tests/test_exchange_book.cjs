const test = require("node:test");
const assert = require("node:assert/strict");
const Book = require("../lse_terminal/ui/static/exchange-book-state.js");

test("Level 3 prices count and sum individual orders on their own side through moves and cancels", () => {
  const book = new Book(3);
  const p = 9100000000000001n;
  const add = (id, side, price, size) => ({action:"A", order_id:id, side, price:String(price), size});
  book.apply({type:"snapshot_begin"});
  book.apply({type:"snapshot_orders",orders:[
    add("1","B",p,1), add("2","B",p,4), add("3","A",p,3),
    add("4","B",p-1n,2), add("5","A",p+1n,8)
  ]});
  assert.deepEqual(book.priceLevels("B", 2), []);
  book.apply({type:"snapshot_end",sequence:0});
  assert.deepEqual(book.priceLevels("B",2),[
    {side:"B",price:p,count:2,size:5}, {side:"B",price:p-1n,count:1,size:2}
  ]);
  assert.deepEqual(book.priceLevels("A",1), [{side:"A",price:p,count:1,size:3}]);
  book.apply({type:"mbo",sequence:1,record:{...add("2","B",p-1n,2),action:"M"}});
  book.apply({type:"mbo",sequence:2,record:{action:"C",order_id:"1",size:1}});
  assert.deepEqual(book.priceLevels("B",2), [{side:"B",price:p-1n,count:2,size:4}]);
  assert.deepEqual(book.priceLevels("A",1), [{side:"A",price:p,count:1,size:3}]);
});

test("market-by-order snapshots, late changes and sequence gaps", () => {
  const book = new Book(3);
  const first = "18446744073709550001", second = "18446744073709550002";
  const add = (order_id, price, size) => ({order_id, action: "A", price, side: "B", size});
  book.apply({type: "snapshot_begin", epoch: 12});
  book.apply({type: "snapshot_orders", orders: [add(first, "-125000000", 8), add(second, "500000000", 9)]});
  assert.deepEqual(book.rows("B"), []);
  book.apply({type: "snapshot_end", sequence: "9007199254751242"});
  assert.deepEqual(book.rows("B").map(r => r.id), [second, first]);
  assert.equal(Book.format(book.rows("B")[1].price), "−0.125");
  const emit = (sequence, record) => book.apply({type: "mbo", sequence: String(sequence), record, epoch: 12});
  emit(9007199254751243n, {action: "F", order_id: second, size: 4});
  emit(9007199254751244n, {action: "C", order_id: second, size: 4});
  assert.equal(book.orders.get(second).size, 5);
  emit(9007199254751245n, {action: "M", order_id: first, price: "550000000", size: 2});
  assert.equal(book.rows("B")[0].id, first);
  assert.throws(() => emit(9007199254751247n, {action: "R"}));
  book.apply({type: "snapshot_begin", epoch: 13});
  book.apply({type: "snapshot_end", epoch: 13, sequence: 0});
  assert.equal(book.rows("B").length, 0);
  assert.throws(() => book.apply({type:"mbo", epoch:12, record:add(first,"1",3)}));
});

test("market-by-price frames replace both sides and omit missing prices", () => {
  const book = new Book(2);
  const levels = [{bid_px: "1234500000", ask_px:"9223372036854775807", bid_sz: 11, bid_ct: 4, ask_sz: 1}];
  book.apply({type:"snapshot_begin"});
  book.apply({type:"snapshot_book",record:{levels}});
  book.apply({type:"snapshot_end"});
  assert.deepEqual(book.rows("B"),[{price: 1234500000n, size: 11, count: 4}]);
  assert.deepEqual(book.rows("A"),[]);
  book.apply({type:"mbp10",record:{levels:[]}});
  assert.deepEqual(book.rows("B"),[]);
});

test("recent order flow contains only live events, retaining exchange time and full order IDs", () => {
  const book = new Book(3), id = "18446744073709550001", ts_event = "1796045506081847187";
  const first = {action: "A", order_id: id, side: "B", price: "1250000000", size: 10, ts_event};
  book.apply({type:"snapshot_begin", epoch:19});
  book.apply({type:"snapshot_orders",orders:[first]});
  book.apply({type:"snapshot_end",sequence:1});
  assert.equal(book.activity.length, 0);
  book.apply({type:"mbo",sequence:2,record:{action:"C",order_id:id,size:2,ts_event}});
  assert.deepEqual(book.activity.recent(0,1)[0], {time:1796045506081847187n,sequence:2n,action:"Cancel",id,side:"B",price:1250000000n,size:2});
  book.apply({type:"mbo",sequence:3,record:{...first,flags:32}});
  assert.equal(book.activity.length, 1);
  for(let sequence=4;sequence<=40;sequence++) book.apply({type:"mbo",sequence,record:{...first,action:"M",size:sequence}});
  assert.equal(book.activity.length,38); assert.equal(book.activity.recent(0,1)[0].size,40);
  assert.throws(()=>book.apply({type:"mbo",sequence:42,record:first}));
  book.apply({type:"snapshot_begin",epoch:20});
  assert.deepEqual(book.activity.recent(),[]);
});

test("a priced quote keeps its size when the exchange supplies no order count", () => {
  const book = new Book(1);
  book.apply({type:"snapshot_begin"});
  book.apply({type:"snapshot_book",record:{levels:[
    {bid_px:"3675700000000", bid_sz:3, bid_ct:0, ask_px:"3676100000000", ask_sz:2, ask_ct:0}
  ]}});
  book.apply({type:"snapshot_end"});
  assert.deepEqual(book.rows("B"), [{price:3675700000000n, size:3, count:null}]);
  assert.deepEqual(book.rows("A"), [{price:3676100000000n, size:2, count:null}]);
  book.apply({type:"mbp1",record:{levels:[{bid_px:"3675800000000", bid_sz:3, bid_ct:2}]}});
  assert.equal(book.rows("B")[0].count, 2);
});

test("every reported order stays inspectable across a burst and bounded rollover", () => {
  const book = new Book(3);
  book.apply({type:"snapshot_begin"}); book.apply({type:"snapshot_end",sequence:0});
  const end = book.activity.capacity + 31;
  for (let i = 1; i <= end; i++) {
    book.apply({type:"mbo",sequence:i,record:{action:"T",order_id:String(i),size:1,price:"101000000000"}});
  }
  const page = book.activity.recent(24,24);
  assert.deepEqual(page.map(e=>e.sequence),Array.from({length:24},(_,i)=>BigInt(end-24-i)));
  assert.equal(page[0].time,null);
  assert.equal(book.activity.total,end); assert.equal(book.activity.length,book.activity.capacity);
  assert.equal(book.activity.recent(book.activity.length-1,2)[0].id,"32");
  book.apply({type:"mbo",sequence:end+1,record:{action:"R"}});
  assert.equal(book.activity.recent(0,1)[0].action,"Reset");
  assert.equal(book.activity.total,end+1);
});

test("Level 2 records entered, changed and departed prices; snapshots, repeats and gaps stay distinct", () => {
  const book = new Book(2);
  const row=(bid_px,bid_sz,bid_ct) => ({bid_px,bid_sz,bid_ct});
  const start=[row("101000000000",12,2),row("100000000000",6,1)];
  book.apply({type:"snapshot_begin"});
  book.apply({type:"snapshot_book",record:{levels:start}});
  book.apply({type:"snapshot_end",sequence:10});
  const emit=(sequence,levels)=>book.apply({type:"mbp10",sequence,record:{levels,ts_event:"1796045506081999999"}});
  emit(11,start);
  assert.equal(book.activity.length,0);
  emit(12,[row("102000000000",6,1),row("101000000000",12,3)]);
  const [left,count,entered]=book.activity.recent();
  assert.deepEqual([left.action,left.beforeSize,left.size],["Left",6,null]);
  assert.deepEqual([count.action,count.beforeCount,count.count],["Count",2,3]);
  assert.equal(entered.action,"Entered"); assert.equal(entered.time,1796045506081999999n);
  assert.equal(book.lastEvent,1796045506081);
  assert.throws(()=>emit(14,[])); assert.equal(book.rows("B").length,2);
  emit(13,[row("102000000000",2,1),row("101000000000",12,3)]);
  assert.deepEqual([book.activity.recent(0,1)[0].beforeSize,book.activity.recent(0,1)[0].size],[6,2]);
  book.apply({type:"snapshot_begin"}); assert.equal(book.activity.total,0);
});

test("both simulated views reflect the same fictional order changes", () => {
  const Sample = require("../lse_terminal/ui/static/exchange-book-sample.js");
  const book2=new Book(2), book3=new Book(3), sample2=new Sample(2), sample3=new Sample(3);
  for (const f of sample2.snapshot()) book2.apply(f);
  for (const f of sample3.snapshot()) book3.apply(f);
  for (let i=0; i<27; i++) {
    book2.apply(sample2.next()); book3.apply(sample3.next());
    for (const side of ["A","B"]) for (const quote of book2.rows(side)) {
      const orders=book3.rows(side).filter(o=>o.price===quote.price);
      assert.equal(orders.length,quote.count);
      assert.equal(orders.reduce((n,o)=>n+o.size,0),quote.size);
    }
    assert.match(book3.activity.recent(0,1)[0].id,/^S-\d+$/);
    assert.equal(book2.activity.total,i+1);
  }
});

// ── CME Level 3 from London Strategic Edge: the join that hands the book over, and the book restated in the stream ──
const relayOrder = (order_id, side, price, size, priority, extra = {}) => ({order_id: String(order_id), action: "A", side, price: String(price), size, priority: String(priority), flags: 32, ...extra});

test("a relay's join before the book is known is pending, and the restated book replaces every row without a sequence error", () => {
  const book = new Book(3, {relay: true});
  book.apply({type: "hello"});
  book.apply({type: "snapshot_begin", symbol: "ESZ6", epoch: 7, sequence: 41, count: 0, book: "pending"});
  book.apply({type: "snapshot_end", symbol: "ESZ6", epoch: 7, sequence: 41});
  assert.deepEqual([book.phase, book.whole, book.pending, book.rows("B").length], ["ready", false, true, 0]);
  const event = (sequence, record) => book.apply({type: "mbo", symbol: "ESZ6", epoch: 7, sequence, record});
  event(42, {action: "A", order_id: "900", side: "B", price: "7432000000000", size: 2, priority: "500", flags: 128});
  assert.deepEqual(book.rows("B").map(r => r.id), ["900"]);
  assert.equal(book.activity.length, 1);
  // the book restated at the sequence the stream stands at: gathered aside, the old rows shown until its end
  book.apply({type: "snapshot_begin", symbol: "ESZ6", epoch: 7, sequence: 42, count: 3, level: 3, restated: true});
  assert.ok(book.staged);
  book.apply({type: "snapshot_orders", symbol: "ESZ6", epoch: 7, sequence: 42, orders: [relayOrder(12, "B", 7432250000000n, 1, 10), relayOrder(13, "A", 7432500000000n, 5, 20)]});
  assert.deepEqual(book.rows("B").map(r => r.id), ["900"], "half a restated book is never shown");
  book.apply({type: "snapshot_orders", symbol: "ESZ6", epoch: 7, sequence: 42, orders: [relayOrder(11, "B", 7432250000000n, 2, 30, {flags: 160})]});
  book.apply({type: "snapshot_end", symbol: "ESZ6", epoch: 7, sequence: 42, restated: true});
  assert.deepEqual([book.phase, book.whole, book.pending, book.restated, book.staged], ["ready", true, false, 1, null]);
  assert.deepEqual(book.rows("B").map(r => r.id), ["12", "11"], "the order seen before is gone: the restated book is the whole of it");
  assert.deepEqual(book.rows("A").map(r => r.id), ["13"]);
  assert.equal(book.activity.length, 1, "the activity is kept, and a restated order is not an order arriving");
  // the stream goes on at the next sequence
  event(43, {action: "C", order_id: "12", side: "B", price: "7432250000000", size: 1, priority: "10", flags: 128});
  assert.deepEqual(book.rows("B").map(r => r.id), ["11"]);
  // a row flagged as a snapshot inside the stream: the exchange host reads the book anew, and what is shown is no
  // longer said to be the whole of it until the book is restated again
  event(44, relayOrder(77, "A", 7433000000000n, 4, 1, {flags: 32}));
  assert.deepEqual([book.whole, book.pending, book.rows("A").map(r => r.id)], [false, true, ["13", "77"]]);
  book.apply({type: "snapshot_begin", symbol: "ESZ6", epoch: 7, sequence: 44, count: 1, restated: true});
  book.apply({type: "snapshot_orders", symbol: "ESZ6", epoch: 7, sequence: 44, orders: [relayOrder(77, "A", 7433000000000n, 4, 1, {flags: 160})]});
  book.apply({type: "snapshot_end", symbol: "ESZ6", epoch: 7, sequence: 44, restated: true});
  assert.deepEqual([book.whole, book.pending, book.restated, book.orders.size], [true, false, 2, 1]);
  assert.throws(() => event(46, {action: "C", order_id: "77", side: "A", size: 4}), /fresh snapshot/);
});

test("a restated book at another sequence, or broken off, asks for a fresh snapshot", () => {
  const join = () => {
    const book = new Book(3, {relay: true});
    book.apply({type: "snapshot_begin", epoch: 7, sequence: 9, count: 1});
    book.apply({type: "snapshot_orders", epoch: 7, sequence: 9, orders: [relayOrder(1, "B", 100, 1, 1)]});
    book.apply({type: "snapshot_end", epoch: 7, sequence: 9});
    return book;
  };
  assert.throws(() => join().apply({type: "snapshot_begin", epoch: 7, sequence: 8, count: 0, restated: true}), /fresh snapshot/);
  assert.throws(() => join().apply({type: "snapshot_begin", epoch: 8, sequence: 9, count: 0, restated: true}), /fresh snapshot/);
  const cut = join();
  cut.apply({type: "snapshot_begin", epoch: 7, sequence: 9, count: 2, restated: true});
  assert.throws(() => cut.apply({type: "mbo", epoch: 7, sequence: 10, record: relayOrder(2, "B", 100, 1, 2, {flags: 0})}), /fresh snapshot/);
  const ends = join();
  ends.apply({type: "snapshot_begin", epoch: 7, sequence: 9, count: 0, restated: true});
  assert.throws(() => ends.apply({type: "snapshot_end", epoch: 7, sequence: 10, restated: true}), /fresh snapshot/);
  // a book that marks nothing is a new join, as it always was: everything starts again
  const again = join();
  again.apply({type: "snapshot_begin", epoch: 9, sequence: 0, count: 0});
  assert.deepEqual([again.phase, again.whole, again.orders.size], ["snapshot", false, 0]);
});

test("what a join tells of the book: whole, pending, or only what is seen", () => {
  const joined = (options, begin, hello = {type: "hello"}) => { const book = new Book(3, options); book.apply(hello); book.apply({type: "snapshot_begin", epoch: 1, sequence: 0, ...begin}); book.apply({type: "snapshot_end", epoch: 1, sequence: 0}); return [book.whole, book.pending]; };
  const keeps = {type: "hello", level: 3, book: true};
  assert.deepEqual(joined({relay: true}, {count: 3}), [true, false], "a relay's join with orders is the whole book");
  assert.deepEqual(joined({relay: true}, {count: 0, book: "pending"}), [false, true]);
  assert.deepEqual(joined({relay: true}, {count: 0}), [false, false], "a host that keeps no book (its hello says nothing): the orders seen since it opened");
  assert.deepEqual(joined({relay: true}, {count: 0, book: "whole"}), [true, false], "a known book with no order");
  // a host whose hello says it keeps the books: an empty join that is not pending is a book with no order
  assert.deepEqual(joined({relay: true}, {count: 0}, keeps), [true, false]);
  assert.deepEqual(joined({relay: true}, {count: 0, book: "pending"}, keeps), [false, true]);
  assert.deepEqual(joined({relay: true}, {count: 5}, keeps), [true, false]);
  // what the hello said outlives a contract's own reset, and a hello that says anything else is not a yes
  const again = new Book(3, {relay: true});
  again.apply(keeps);
  for (const epoch of [1, 2]) { again.apply({type: "snapshot_begin", epoch, sequence: 0, count: 0}); again.apply({type: "snapshot_end", epoch, sequence: 0}); assert.equal(again.whole, true); }
  assert.deepEqual(joined({relay: true}, {count: 0}, {type: "hello", book: "true"}), [false, false]);
  assert.deepEqual(joined({}, {count: 0}), [true, false], "an exchange that keeps the book: always whole");
  assert.deepEqual(joined(undefined, {count: 7}), [true, false]);
});

test("a relay's queue at a price is by the exchange's priority, whatever order the records came in", () => {
  const book = new Book(3, {relay: true});
  const price = 7432250000000n;
  book.apply({type: "snapshot_begin", epoch: 1, sequence: 0, count: 3});
  book.apply({type: "snapshot_orders", epoch: 1, sequence: 0, orders: [relayOrder(21, "B", price, 4, 100), relayOrder(22, "B", price, 2, 200), relayOrder(23, "B", price, 9, 300)]});
  book.apply({type: "snapshot_end", epoch: 1, sequence: 0});
  let sequence = 0;
  const event = record => book.apply({type: "mbo", epoch: 1, sequence: ++sequence, record});
  const queue = () => book.queue("B", price).map(o => o.id + "x" + o.size);
  assert.deepEqual(queue(), ["21x4", "22x2", "23x9"]);
  // a size cut keeps the order's place: the exchange names the same priority
  event({action: "M", order_id: "21", side: "B", price: String(price), size: 3, priority: "100"});
  assert.deepEqual(queue(), ["21x3", "22x2", "23x9"]);
  // and when the change names no priority, the order keeps the one it had
  event({action: "M", order_id: "22", side: "B", price: String(price), size: 1});
  assert.deepEqual(queue(), ["21x3", "22x1", "23x9"]);
  // a size raised goes to the back: the exchange gives a new priority
  event({action: "M", order_id: "21", side: "B", price: String(price), size: 8, priority: "400"});
  assert.deepEqual(queue(), ["22x1", "23x9", "21x8"]);
  // an order that arrives with an earlier priority than the last is placed by it, not by its arrival
  event({action: "A", order_id: "24", side: "B", price: String(price), size: 5, priority: "250"});
  assert.deepEqual(queue(), ["22x1", "24x5", "23x9", "21x8"]);
  assert.deepEqual(book.rows("B").map(r => r.id), ["22", "24", "23", "21"]);
  // a cancel takes the order out whatever size it names; a change to no size takes it out
  event({action: "C", order_id: "23", side: "B", price: String(price), size: 1, priority: "300"});
  event({action: "M", order_id: "24", side: "B", price: String(price), size: 0, priority: "250"});
  assert.deepEqual(queue(), ["22x1", "21x8"]);
  // a change to another price: out of this queue, into that one, by its new priority
  event({action: "M", order_id: "22", side: "B", price: "7432000000000", size: 1, priority: "500"});
  assert.deepEqual([queue(), book.queue("B", 7432000000000n).map(o => o.id)], [["21x8"], ["22"]]);
  assert.deepEqual(book.queue("A", price), []);
});

test("without priorities the queue is the order the records came in, and a partial cancel cuts the size, as before", () => {
  const book = new Book(3);
  const add = (order_id, size) => ({order_id, action: "A", side: "A", price: "1000", size});
  book.apply({type: "snapshot_begin", epoch: 1});
  book.apply({type: "snapshot_orders", orders: [add("5", 10), add("3", 10), add("4", 10)]});
  book.apply({type: "snapshot_end", sequence: 0});
  assert.deepEqual(book.queue("A", 1000n).map(o => o.id), ["5", "3", "4"]);
  book.apply({type: "mbo", sequence: 1, record: {action: "C", order_id: "5", size: 4}});
  assert.equal(book.orders.get("5").size, 6);
  book.apply({type: "mbo", sequence: 2, record: {action: "M", order_id: "5", price: "1000", size: 6}});
  assert.deepEqual(book.queue("A", 1000n).map(o => o.id), ["3", "4", "5"], "a modify goes to the back");
  // one order of a price with no priority: the whole queue stays in arrival order
  book.apply({type: "mbo", sequence: 3, record: {...add("9", 1), priority: "1"}});
  assert.deepEqual(book.queue("A", 1000n).map(o => o.id), ["3", "4", "5", "9"]);
});


test("returning exchange charts restore their own symbol and timeframe", async () => {
  const { readFileSync } = require("node:fs");
  const { runInNewContext } = require("node:vm");
  const code = readFileSync(require.resolve("../lse_terminal/ui/static/exchange-book.js"), "utf8");
  const prefs = new Map();
  const calls = [];
  const book = runInNewContext(code + "\nexchangeBooks", {
    document: { getElementById: () => null },
    localStorage: { getItem: key => prefs.get(key), setItem: (key, value) => prefs.set(key, value) },
    fetch: async (url) => {
      calls.push(url);
      const symbol = url.includes("/cme/") ? "MESZ6" : "AAPL";
      return { ok: true, json: async () => ({ items: [{ symbol }] }) };
    },
  });
  assert.equal((await book.openingChart("cme")).symbol, "CME:MESZ6");
  assert.equal((await book.openingChart("nasdaq")).symbol, "NASDAQ:AAPL");
  assert.deepEqual(calls, ["/api/depth/cme/symbols?view=leaders", "/api/depth/nasdaq/symbols?view=all"]);
  book.rememberChart("CME:ESZ6", "1m");
  book.rememberChart("NASDAQ:NVDA", "5m");
  book.rememberChart("EUR/USD", "15m");
  assert.equal((await book.openingChart("cme")).symbol, "CME:ESZ6");
  assert.equal((await book.openingChart("cme")).interval, "1m");
  assert.equal((await book.openingChart("nasdaq")).symbol, "NASDAQ:NVDA");
  assert.equal((await book.openingChart("nasdaq")).interval, "5m");
  assert.equal(calls.length, 2);
});

// The session's tape and its replay (the assistant's answer to "find the biggest one-second move of the mid, replay
// the seconds around it, and say what moved it"). Prices in the stream's units (1e-9); times in nanoseconds.
const P = x => BigInt(Math.round(x * 4)) * 250000000n, T0 = 1796000000000000000n;
const at = seconds => String(T0 + BigInt(Math.round(seconds * 1e6)) * 1000n);
function sessionBook(options = {relay: true}, capacity) {
  const book = new Book(3, options);
  const add = (id, side, price, size) => ({action: "A", order_id: String(id), side, price: String(P(price)), size});
  book.apply({type: "hello", book: true});
  book.apply({type: "snapshot_begin", count: 7});
  book.apply({type: "snapshot_orders", orders: [add(1, "B", 100, 1), add(2, "B", 100, 1), add(3, "B", 99.75, 3),
    add(4, "A", 100.25, 1), add(5, "A", 100.25, 1), add(6, "A", 100.5, 4), add(7, "A", 100.75, 1)]});
  book.apply({type: "snapshot_end", sequence: 0});
  if (capacity) book.tape.capacity = capacity;   // the join starts a new tape; nothing is on it yet
  let sequence = 0;
  const send = (seconds, record, extra = 0n) => book.apply({type: "mbo", sequence: ++sequence,
    record: {...record, order_id: String(record.order_id), ...(record.price == null ? {} : {price: String(P(record.price))}), ts_event: String(BigInt(at(seconds)) + extra)}});
  return {book, send};
}
function playSession(send) {
  send(0.1, {action: "A", order_id: 8, side: "B", price: 99.5, size: 5});
  // Two resting asks trade: each leaves first, stamped to the microsecond; the trade and the fills follow.
  send(2.0, {action: "C", order_id: 4, side: "A", price: 100.25, size: 1});
  send(2.0, {action: "C", order_id: 5, side: "A", price: 100.25, size: 1});
  send(2.0, {action: "T", order_id: 90, side: "B", price: 100.25, size: 2}, 203n);
  send(2.0, {action: "F", order_id: 4, side: "A", price: 100.25, size: 1}, 203n);
  send(2.0, {action: "F", order_id: 5, side: "A", price: 100.25, size: 1}, 203n);
  send(2.3, {action: "C", order_id: 6, side: "A", price: 100.5, size: 4});          // pulled: no fill names it
  send(2.6, {action: "A", order_id: 9, side: "B", price: 100.25, size: 1});         // a new bid inside the spread
  send(4.5, {action: "A", order_id: 10, side: "A", price: 100.5, size: 1});
  send(9.0, {action: "A", order_id: 11, side: "B", price: 99, size: 1});
}

test("the tape keeps each live event with its order before and after, and starts again when the rows are replaced", () => {
  const {book, send} = sessionBook();
  assert.equal(book.tape.length, 0, "the join's snapshot is not an event");
  playSession(send);
  assert.equal(book.tape.length, 10);
  const c = book.tape.cols;
  assert.deepEqual([c.action[1], c.beforeSize[1], c.afterSize[1], c.beforePrice[1]], [3, 1, 0, P(100.25)]);   // the cancel of order 4
  assert.deepEqual([c.action[4], c.beforeSize[4], c.afterSize[4]], [4, 0, 0]);                                   // its fill: no row changes
  assert.deepEqual([c.action[7], c.beforeSize[7], c.afterSize[7], c.afterPrice[7]], [1, 0, 1, P(100.25)]);
  book.apply({type: "snapshot_begin", restated: true, sequence: 10});
  book.apply({type: "snapshot_orders", orders: [{action: "A", order_id: "1", side: "B", price: String(P(100)), size: 1}]});
  book.apply({type: "snapshot_end", sequence: 10});
  assert.equal(book.tape.length, 0);
});

test("the replay finds the biggest one-second move of the mid, the book at both ends and what moved each best price", () => {
  const {book, send} = sessionBook();
  playSession(send);
  const r = book.replay();
  assert.equal(r.ok, true);
  assert.deepEqual([r.move.from, r.move.to, r.move.midBefore, r.move.midAfter, r.move.change],
    [BigInt(at(1.6)), BigInt(at(2.6)), P(100) + 125000000n, P(100.5), 375000000n]);
  assert.deepEqual(r.before.asks.map(l => [l.price, l.size, l.count]), [[P(100.25), 2, 2], [P(100.5), 4, 1], [P(100.75), 1, 1]]);
  assert.deepEqual(r.before.bids.map(l => [l.price, l.size, l.count]), [[P(100), 2, 2], [P(99.75), 3, 1], [P(99.5), 5, 1]]);
  assert.deepEqual(r.after.asks.map(l => [l.price, l.size]), [[P(100.75), 1]]);
  assert.deepEqual(r.after.bids.map(l => [l.price, l.size]).slice(0, 2), [[P(100.25), 1], [P(100), 2]]);
  assert.deepEqual(r.decisive.map(e => [e.cause, e.side, e.id, e.price, e.traded, e.fills, e.pulled, e.pulls]), [
    ["trade", "A", "5", P(100.25), 2, 2, 0, 0], ["pull", "A", "6", P(100.5), 0, 0, 4, 1], ["improve", "B", "9", P(100.25), 0, 0, 0, 0]]);
  assert.deepEqual(r.decisive[0].aggressor, {side: "B", size: 2, id: "90"});
  assert.deepEqual(r.causes, {B: {trade: 0n, pull: 0n, improve: 125000000n}, A: {trade: 125000000n, pull: 125000000n, improve: 0n}});
  assert.equal(r.causes.B.improve + r.causes.A.trade + r.causes.A.pull, r.move.change, "the causes are the whole move");
  const second = r.seconds.find(s => s.offset === 0);
  assert.deepEqual([second.adds, second.pulls, second.pullSize, second.fills, second.fillSize, second.trades, second.tradeSize, second.moves, second.mid],
    [1, 1, 4, 2, 2, 1, 2, 3, P(100.5)]);
  assert.equal(r.seconds.find(s => s.offset === 2).mid, P(100.5) - 125000000n, "the new ask of 4.5 s is inside second +2");
  assert.equal(r.seconds.length, 11);
  assert.equal(r.clipped.before, true);
  assert.equal(r.kept.dropped, false);
  const words = Book.replayText(r, "CME:TEST");
  for (const part of ["BIGGEST ONE-SECOND MID-PRICE MOVE: +0.375, mid 100.125 -> 100.50", "TRADED: 2 in 2 fills, aggressor buy 90 x 2, last resting order 5",
    "PULLED: 4 in 1 cancel, last order 6", "NEW ORDER 9 x 1 improved the price", "asks: 100.25 x 2 (2) | 100.50 x 4 (1) | 100.75 x 1 (1)",
    "Do not ask the person to open, select or click anything"]) assert.ok(words.includes(part), part + "\n" + words);
});

test("a tape that has dropped its oldest events still replays exactly what it holds", () => {
  // Five early orders deep in the book push the tape past its size: the ten events that matter are still held, and
  // the book walked back from the present is the same one.
  const whole = sessionBook(), short = sessionBook({relay: true}, 10);
  for (const {send} of [whole, short]) {
    for (let i = 0; i < 5; i++) send(0.01 + i / 100, {action: "A", order_id: 20 + i, side: "B", price: 98 - i / 4, size: 1});
    playSession(send);
  }
  const a = whole.book.replay(), b = short.book.replay();
  assert.equal(whole.book.tape.length, 15);
  assert.equal(short.book.tape.length, 10);
  assert.deepEqual([a.kept.dropped, b.kept.dropped, b.kept.events], [false, true, 10]);
  assert.equal(a.move.change, 375000000n);
  assert.deepEqual(b.move, a.move);
  assert.deepEqual(b.before, a.before);
  assert.deepEqual(b.after, a.after);
  assert.deepEqual(b.decisive, a.decisive);
  // Held too short to reach back a second before the move, it reports the biggest move it can stand behind.
  const shorter = sessionBook({relay: true}, 8);
  playSession(shorter.send);
  assert.deepEqual([shorter.book.replay().move.to, shorter.book.replay().move.change], [BigInt(at(4.5)), -125000000n]);
});

test("the replay refuses, in words, a book it cannot stand behind", () => {
  const pending = new Book(3, {relay: true});
  pending.apply({type: "hello", book: true});
  pending.apply({type: "snapshot_begin", book: "pending"});
  pending.apply({type: "snapshot_end", sequence: 0});
  pending.apply({type: "mbo", sequence: 1, record: {action: "A", order_id: "1", side: "B", price: String(P(100)), size: 1, ts_event: at(1)}});
  pending.apply({type: "mbo", sequence: 2, record: {action: "A", order_id: "2", side: "A", price: String(P(101)), size: 1, ts_event: at(3)}});
  assert.match(pending.replay().reason, /not yet handed over every resting order/);
  const quiet = sessionBook();
  assert.match(quiet.book.replay().reason, /No order events/);
  quiet.send(0.1, {action: "A", order_id: 8, side: "B", price: 99.5, size: 5});
  quiet.send(0.2, {action: "A", order_id: 9, side: "B", price: 99.25, size: 5});
  assert.match(quiet.book.replay().reason, /Less than a second/);
  assert.match(Book.replayText(quiet.book.replay(), "CME:TEST"), /The replay could not be made: Less than a second/);
  assert.match(new Book(2).replay().reason, /No live Level 3 book/);
});

test("where a cancel names the part that left (Nasdaq), a part filled is a trade and the rest stays", () => {
  const {book, send} = sessionBook({});
  send(0.5, {action: "A", order_id: 8, side: "B", price: 99.5, size: 5});
  send(2.0, {action: "C", order_id: 4, side: "A", price: 100.25, size: 1});
  send(2.0, {action: "F", order_id: 4, side: "A", price: 100.25, size: 1});
  send(2.1, {action: "C", order_id: 6, side: "A", price: 100.5, size: 3});   // three of four leave: one stays at 100.50
  send(2.2, {action: "C", order_id: 5, side: "A", price: 100.25, size: 1});
  send(5, {action: "A", order_id: 12, side: "B", price: 99, size: 1});
  const r = book.replay();
  assert.deepEqual([r.move.midBefore, r.move.midAfter], [P(100) + 125000000n, P(100.25)]);
  assert.deepEqual(r.decisive.map(e => [e.cause, e.traded, e.pulled, e.askAfter]), [["pull", 1, 1, P(100.5)]]);
  assert.deepEqual(r.after.asks.map(l => [l.price, l.size]), [[P(100.5), 1], [P(100.75), 1]]);
});
