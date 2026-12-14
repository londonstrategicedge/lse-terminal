import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import test from "node:test";
import vm from "node:vm";

const file = new URL("../lse_terminal/ui/static/guest-chart.js", import.meta.url);
const source = readFileSync(file, "utf8");
const flush = () => new Promise(resolve => setImmediate(resolve));

function harness(read) {
  const nodes = new Map(), sockets = [], painted = [];
  const window = new EventTarget();
  const colours = { "--bg": "#1c1c1c", "--up": "#21b3a4" };
  const chartChanges = [], seriesChanges = [], timeScaleChanges = [];
  const node = id => {
    if (!nodes.has(id)) nodes.set(id, {textContent:"", setAttribute(){}, removeAttribute(){}});
    return nodes.get(id);
  };
  class Socket {
    static OPEN = 1;
    readyState = 1;
    sent = [];
    constructor() { sockets.push(this); }
    send(msg) { this.sent.push(JSON.parse(msg)); }
    reply(msg) { this.onmessage({data:JSON.stringify(msg)}); }
    close() { this.readyState = 3; this.onclose?.(); }
  }
  const series = () => ({applyOptions(opts){seriesChanges.push(opts);}, setData(bars){painted.push(bars.map(b=>({...b})));}, update(bar){painted.push([{...bar}]);}});
  const chart = {addCandlestickSeries:series, addLineSeries:series, removeSeries(){},
    applyOptions(opts){chartChanges.push(opts);},
    timeScale:()=>({applyOptions(opts){timeScaleChanges.push(opts);},fitContent(){}})};
  const guest = vm.runInNewContext(source + "\nguestChart", {window, WebSocket:Socket, $:node, URLSearchParams, AbortController,
    setTimeout, clearTimeout, setInterval:()=>1, clearInterval(){}, fetch:read,
    themeVar:(name, fallback)=>colours[name] || fallback, chartOpts:()=>({}),
    chartSurfaceOptions:()=>({layout:{background:{color:colours["--bg"]}}}),
    LightweightCharts:{createChart:()=>chart}});
  return {guest, sockets, node, painted, window, colours, chartChanges, seriesChanges, timeScaleChanges};
}
const response = body => ({ok:true,json:async()=>body});
const publicSpec = (symbol, sample=null) => ({symbol,interval:"1m",precision:5,sample});
const bar = (time,price) => ({time,open:price,high:price,low:price,close:price});

test("switches on one anonymous socket and ignores old acknowledgements, ticks and history", async () => {
  const reads = new Map();
  const {guest,sockets,painted} = harness(url=>new Promise(resolve=>reads.set(new URL(url,"http://localhost").searchParams.get("symbol"),resolve)));
  guest.open(publicSpec("EUR/USD"));
  const socket = sockets[0];socket.reply({type:"welcome"});
  guest.open(publicSpec("BTC/USD"));
  socket.reply({type:"subscribed",symbol:"EUR/USD"});
  socket.reply({type:"tick",symbol:"EUR/USD",price:1,ts:Date.now()/1000});
  socket.reply({type:"unsubscribed",symbol:"EUR/USD"});
  socket.reply({type:"subscribed",symbol:"BTC/USD"});
  assert.deepEqual(socket.sent.map(x=>x.action),["subscribe","unsubscribe","subscribe"]);
  assert.equal(sockets.length,1);assert.equal(painted.length,0);
  reads.get("EUR/USD")(response({symbol:"EUR/USD",interval:"1m",bars:[bar(120,1)]}));
  const now=Math.floor(Date.now()/1000), bucket=now-now%60;
  socket.reply({type:"tick",symbol:"BTC/USD",price:100,ts:now});
  reads.get("BTC/USD")(response({symbol:"BTC/USD",interval:"1m",bars:[bar(bucket-60,90),bar(bucket,95)]}));
  await flush();
  assert.deepEqual(Array.from(painted.at(-1),b=>b.close),[90,100]);
  assert.equal(painted.at(-1)[1].open,95);
  guest.stop();assert.equal(socket.readyState,3);
});

test("an offline example is dated and replaced completely by the first real tick", async () => {
  const sample={key:"EURUSD",title:"EUR/USD · 1h"};
  const {guest,sockets,painted,node} = harness(async url=>url.includes("/candles?")
    ? {ok:false} : response({bars:[bar(1000,1.1)],interval:"1h"}));
  guest.open(publicSpec("EUR/USD",sample));await flush();
  assert.match(node("guest-sample-label").textContent,/Historical sample/);
  assert.match(node("guest-chart-date").textContent,/1970/);
  const socket=sockets[0];socket.reply({type:"welcome"});socket.reply({type:"subscribed",symbol:"EUR/USD"});
  const ts=Math.floor(Date.now()/1000)-7200;
  socket.reply({type:"tick",symbol:"EUR/USD",price:1.23456,ts});
  assert.equal(node("guest-sample-label").textContent,"Last price");assert.equal(node("guest-price").textContent,"1.23456");
  assert.ok(painted.at(-1).every(b=>b.time!==1000));assert.equal(node("guest-interval").disabled,false);
  socket.reply({type:"tick",symbol:"EUR/USD",price:1.33333,ts:ts-1});
  assert.equal(node("guest-price").textContent,"1.23456");
  guest.stop();
});

test("previewing a theme restyles the guest chart without resetting its daily time scale", async () => {
  const {guest, window, colours, chartChanges, seriesChanges, timeScaleChanges, painted} =
    harness(async () => response({symbol:"EUR/USD", interval:"1d", bars:[bar(86400,1.2)]}));
  guest.open({...publicSpec("EUR/USD"), interval:"1d"});
  await flush();
  assert.equal(timeScaleChanges.at(-1).timeVisible, false);
  const before = timeScaleChanges.length;
  colours["--bg"] = "#101c2e";
  colours["--up"] = "#56d5bd";
  window.dispatchEvent(new Event("theme-change"));
  assert.equal(chartChanges.at(-1).layout.background.color, "#101c2e");
  assert.equal(seriesChanges.at(-1).upColor, "#56d5bd");
  assert.equal(timeScaleChanges.length, before);
  assert.equal(painted.length, 1);
  guest.stop();
});

test("guest CME and futures selections clear prices and ignore late history and ticks", async () => {
  const reads = [];
  const {guest, sockets, painted, node} = harness((url, opts) => new Promise(resolve => {
    reads.push({url, signal:opts.signal, resolve});
  }));
  guest.open(publicSpec("AAPL"));
  const socket = sockets[0];
  socket.reply({type:"welcome"});
  socket.reply({type:"subscribed", symbol:"AAPL"});
  socket.reply({type:"tick", symbol:"AAPL", price:120, ts:Date.now()/1000});
  assert.ok(node("guest-price").textContent);
  assert.ok(node("guest-chart-date").textContent);
  guest.open(publicSpec("CME:ZNH7", {key:"USYIELDS"}));
  assert.match(node("guest-chart-status").textContent, /CME API key.*ZNH7/);
  assert.equal(socket.readyState, 3);
  assert.equal(reads[0].signal.aborted, true);
  reads[0].resolve(response({symbol:"AAPL", interval:"1m", bars:[bar(60,121)]}));
  socket.reply({type:"tick", symbol:"AAPL", price:122, ts:Date.now()/1000});
  await flush();
  for (const spec of [publicSpec("CME:MNQZ6"), publicSpec("US10Y.F", {key:"USYIELDS"}),
                      {...publicSpec("FUT"), category:"Futures"}]) {
    guest.open(spec, true);
    assert.match(node("guest-chart-status").textContent, /API key/);
    assert.equal(node("guest-chart").hidden, true);
    assert.equal(node("guest-chart-retry").hidden, true);
    for (const id of ["guest-price", "guest-chart-date", "guest-sample-label"]) assert.equal(node(id).textContent, "");
  }
  assert.equal(reads.length, 1);
  assert.equal(sockets.length, 1);
  assert.equal(painted.length, 1);
  guest.open(publicSpec("AAPL"));
  reads[1].resolve(response({symbol:"AAPL", interval:"1m", bars:[bar(120,123)]}));
  await flush();
  assert.equal(node("guest-chart").hidden, false);
  assert.equal(node("guest-interval").disabled, false);
  assert.equal(node("guest-price").textContent, "123.00000");
  guest.stop();
});
