"use strict";

// The website's anonymous socket decides which prices guests receive. Keep one
// subscription, even when someone clicks through the directory quickly.
class GuestPriceStream {
  constructor(onTick, onStatus) {
    this.onTick = onTick;
    this.onStatus = onStatus;
    this.wanted = "";
    this.backoff = 1000;
  }
  watch(symbol) {
    if (symbol === this.wanted) return;
    this.wanted = symbol;
    this.refused = "";
    if (!symbol) {
      clearTimeout(this.retry);
      this.retry = null;
      this.backoff = 1000;
      const old = this.socket;
      this.socket = null;
      old?.close();
    } else if (this.socket) {
      this.reconcile();
    } else if (!this.retry) {
      this.connect();
    }
  }
  connect() {
    if (!this.wanted) return;
    this.onStatus("Connecting");
    const socket = new WebSocket("wss://ws.londonstrategicedge.com/");
    this.socket = socket;
    this.ready = false;
    this.joined = this.pending = null;
    socket.onmessage = event => {
      if (this.socket !== socket) return;
      let msg;
      try { msg = JSON.parse(event.data); } catch { return; }
      switch (msg.type) {
        case "welcome":
          this.ready = true;
          break;
        case "subscribed":
          if (this.pending?.action !== "subscribe" || typeof msg.symbol !== "string") return;
          this.joined = {requested:this.pending.symbol, wire:msg.symbol};
          this.pending = null;
          this.backoff = 1000;
          if (this.joined.requested === this.wanted) this.onStatus("Waiting for a price");
          break;
        case "unsubscribed":
          this.pending = this.joined = null;
          break;
        case "error":
          if (!this.pending) return;
          if (this.pending.action === "unsubscribe") { socket.close(); return; }
          this.refused = this.pending.symbol;
          this.pending = null;
          if (this.wanted === this.refused) this.onStatus("Price stream unavailable");
          break;
        case "tick":
          if (this.joined?.requested === this.wanted && this.joined.wire === msg.symbol) this.onTick(msg);
          return;
        default: return;
      }
      this.reconcile();
    };
    socket.onclose = () => {
      if (this.socket !== socket) return;
      this.socket = null;
      this.ready = false;
      if (!this.wanted) return;
      this.onStatus("Reconnecting");
      this.retry = setTimeout(() => { this.retry = null; this.connect(); }, this.backoff);
      this.backoff = Math.min(30000, this.backoff * 2);
    };
  }
  reconcile() {
    if (!this.ready || this.socket?.readyState !== WebSocket.OPEN || this.pending) return;
    if (this.joined && this.joined.requested !== this.wanted) {
      this.pending = {action:"unsubscribe", symbol:this.joined.wire};
    } else if (!this.joined && this.wanted && this.refused !== this.wanted) {
      this.pending = {action:"subscribe", symbol:this.wanted};
    }
    if (this.pending) this.socket.send(JSON.stringify(this.pending));
  }
}

const guestChart = (() => {
  const widths = {"1m":60, "5m":300, "15m":900, "1h":3600, "1d":86400};
  const cache = new Map();
  let view, chart, series, lineSeries;
  const stream = new GuestPriceStream(onTick, message => {
    if (!view) return;
    view.connection = message;
    if (message === "Waiting for a price" && view.hadDisconnect && !view.loading) void history(view);
    if (message === "Reconnecting") view.hadDisconnect = true;
    describe();
  });
  function dropSeries() {
    if (series) chart.removeSeries(series);
    series = null;
  }
  function seriesColors(line) {
    if (line) return {color: themeVar("--text", "#bbb")};
    const up = themeVar("--up", "#21b3a4"), down = themeVar("--down", "#f0426c");
    return {upColor: up, downColor: down, wickUpColor: up, wickDownColor: down};
  }
  window.addEventListener("theme-change", () => {
    if (chart) chart.applyOptions(chartSurfaceOptions());
    if (series) series.applyOptions(seriesColors(lineSeries));
  });
  function makeSeries(price, line = false) {
    if (!chart) chart = LightweightCharts.createChart($("guest-chart"), chartOpts());
    if (!series || line !== lineSeries) {
      dropSeries();
      lineSeries = line;
      const colors = seriesColors(line);
      series = line ? chart.addLineSeries({...colors, lineWidth:2})
        : chart.addCandlestickSeries({...colors, borderVisible:false});
    }
    const magnitude = Math.abs(price);
    const precision = view.precision ?? (magnitude > 0 && magnitude < 1 ? Math.min(12, Math.max(4, 3 - Math.floor(Math.log10(magnitude)))) : 2);
    view.digits = precision;
    series.applyOptions({priceFormat:{type:"price", precision, minMove:10 ** -precision}});
    chart.timeScale().applyOptions({timeVisible:widths[view.interval] < 86400, secondsVisible:false});
  }
  function describe() {
    if (!view) return;
    const {symbol, interval, tickAt, sample, source, lastBar, connection} = view;
    const historic = source === "sample";
    const recent = tickAt && Math.abs(Date.now() / 1000 - tickAt) <= 60;
    const label = historic ? "Historical sample · " + sample.title : connection === "Reconnecting" || connection === "Price stream unavailable" ? connection
      : recent ? "Live preview" : tickAt ? "Last price" : connection;
    const timestamp = historic || !tickAt ? lastBar : tickAt;
    const title = historic ? sample.title : symbol + " · " + interval;
    const caption = $("guest-sample-label"), date = $("guest-chart-date"), plot = $("guest-chart");
    const close = historic ? view.sampleClose : view.bars.get(lastBar)?.close;
    $("guest-price").textContent = Number.isFinite(close) ? close.toFixed(view.digits) : "";
    caption.textContent = label;
    $("guest-interval").disabled = historic || !symbol;
    const iso = timestamp ? new Date(timestamp * 1000).toISOString() : "";
    if (iso) date.dateTime = iso; else date.removeAttribute("datetime");
    date.textContent = !iso ? "" : historic ? "Through " + iso.slice(0, 10)
      : (tickAt ? "Last price " : "Last candle ") + iso.slice(0, 10) + " " + iso.slice(11, 19) + " UTC";
    plot.setAttribute("aria-label", [title, historic ? "Historical sample" : label, date.textContent].filter(Boolean).join(", "));
    $("guest-chart-status").textContent = lastBar ? "" : (view.loading ? "Loading chart…" : connection);
    const retry = $("guest-chart-retry");
    retry.textContent = view.failed && tickAt && !historic ? "Retry history" : "Retry";
    retry.hidden = !(view.failed || connection === "Price stream unavailable" || (!symbol && !lastBar));
  }
  function draw(v) {
    if (view !== v || !v.bars.size) return;
    const bars = [...v.bars.values()].sort((a,b) => a.time-b.time);
    makeSeries(bars.at(-1).close);
    series.setData(bars);
    v.lastBar = bars.at(-1).time;
    if (!v.fitted) { chart.timeScale().fitContent(); v.fitted = true; }
    describe();
  }
  function onTick(frame) {
    const v = view;
    if (!v || !v.symbol || !Number.isFinite(frame.ts) || !Number.isFinite(frame.price)) return;
    const ts = frame.ts >= 1e12 ? frame.ts / 1000 : frame.ts;
    if (ts <= 0 || ts > Date.now() / 1000 + 60 || ts < v.tickAt) return;
    const price = frame.price, time = Math.floor(ts / widths[v.interval]) * widths[v.interval];
    if (v.source !== "sample" && v.lastBar > time) return;
    if (v.source === "sample") { dropSeries(); v.lastBar = 0; v.fitted = false; }
    v.source = "public";
    const previous = v.bars.get(time);
    const bar = {time, open:previous?.open ?? price, high:Math.max(previous?.high ?? price, price),
      low:Math.min(previous?.low ?? price, price), close:price};
    v.bars.set(time, bar);
    if (v.bars.size > 180) v.bars.delete(Math.min(...v.bars.keys()));
    v.tickAt = ts;
    if (!series) makeSeries(price);
    series.update(bar);
    v.lastBar = time;
    describe();
  }
  async function historicalSample(v) {
    if (!v.sample || v.bars.size || view !== v) return;
    try {
      const r = await fetch("/api/market-preview/" + v.sample.key, {signal:v.controller.signal});
      if (!r.ok) return;
      const data = await r.json();
      if (view !== v || v.bars.size || !data.bars?.length) return;
      const last = data.bars.at(-1), line = last.value !== undefined;
      v.source = "sample";
      v.sampleClose = line ? last.value : last.close;
      makeSeries(line ? last.value : last.close, line);
      series.setData(data.bars);
      chart.timeScale().applyOptions({timeVisible:data.interval === "1h"});
      chart.timeScale().fitContent();
      v.lastBar = last.time;
      describe();
    } catch { /* A live price can still arrive if the local example is missing. */ }
  }
  async function history(v) {
    if (view !== v || !v.symbol || v.loading) return;
    v.loading = true;
    // Re-read the forming and recently closed bars. After a long disconnection
    // fetch the full window so the chart can fill the missing buckets.
    const full = !v.historyAt || Date.now() - v.historyAt > widths[v.interval] * 2000;
    const query = new URLSearchParams({symbol:v.symbol, interval:v.interval, count:full ? "180" : "3"});
    try {
      const r = await fetch("/api/market-preview/candles?" + query, {signal:v.controller.signal});
      if (!r.ok) throw Error("History unavailable");
      const data = await r.json();
      if (view !== v) return;
      if (data.symbol !== v.symbol || data.interval !== v.interval || !data.bars?.length) throw Error("No stored candles");
      if (v.source === "sample") { dropSeries(); v.lastBar = 0; v.fitted = false; }
      v.source = "public";
      const newest = data.bars.at(-1).time;
      if (v.tickAt && Math.floor(v.tickAt / widths[v.interval]) * widths[v.interval] < newest) v.tickAt = 0;
      for (const bar of data.bars) {
        const forming = v.bars.get(bar.time);
        const isTickBucket = bar.time === Math.floor(v.tickAt / widths[v.interval]) * widths[v.interval];
        // A closed stored candle is authoritative. Preserve the just-arrived
        // price in the forming candle when history and the socket cross.
        if (forming && bar.time === newest && isTickBucket && Date.now()/1000 < bar.time + widths[v.interval]) {
          v.bars.set(bar.time, {...bar, high:Math.max(bar.high, forming.high), low:Math.min(bar.low, forming.low), close:forming.close});
        } else v.bars.set(bar.time, bar);
      }
      const ordered = [...v.bars.keys()].sort((a,b) => a-b);
      for (const key of ordered.slice(0, Math.max(0, ordered.length - 180))) v.bars.delete(key);
      v.historyAt = Date.now();
      v.failed = false;
      v.hadDisconnect = false;
      cache.delete(v.id);
      cache.set(v.id, {at:v.historyAt, bars:[...v.bars]});
      if (cache.size > 12) cache.delete(cache.keys().next().value);
      draw(v);
    } catch {
      if (view !== v) return;
      v.failed = true;
      await historicalSample(v);
    } finally {
      if (view === v) { v.loading = false; describe(); }
    }
  }
  function clear() {
    if (!view) return;
    view.controller.abort();
    clearInterval(view.refresh);
    clearInterval(view.clock);
    view = null;
    dropSeries();
  }
  function requiresKey(symbol, category) {
    return /^CME:|\.F$/i.test(symbol) || category === "Futures";
  }
  function open(spec, force = false) {
    // Never replace a locked instrument with another price, even from cache.
    if (requiresKey(spec.symbol, spec.category)) {
      stop();
      $("guest-chart").hidden = true;
      $("guest-chart").removeAttribute("aria-label");
      $("guest-price").textContent = "";
      $("guest-sample-label").textContent = "";
      $("guest-chart-date").textContent = "";
      $("guest-chart-date").removeAttribute("datetime");
      $("guest-chart-retry").hidden = true;
      $("guest-interval").disabled = true;
      const key = /^CME:/i.test(spec.symbol) ? "LSE CME" : "LSE";
      $("guest-chart-status").textContent = "Add your " + key + " API key to see prices for " + spec.symbol.replace(/^CME:/i, "") + ".";
      return;
    }
    $("guest-chart").hidden = false;
    const id = JSON.stringify([spec.symbol, spec.interval, spec.sample?.key]);
    if (!force && view?.id === id) {
      if (spec.precision !== view.precision) {
        view.precision = spec.precision;
        const last = view.bars.get(view.lastBar);
        if (last && view.source === "public") { makeSeries(last.close); describe(); }
      }
      return;
    }
    clear();
    const saved = cache.get(id);
    const v = view = {...spec, id, controller:new AbortController(), bars:new Map(saved?.bars),
      tickAt:0, lastBar:0, historyAt:saved?.at || 0, connection:spec.symbol ? "Waiting for a price" : "Preview unavailable"};
    if (force) stream.watch("");
    stream.watch(v.symbol);
    if (v.bars.size) draw(v);
    describe();
    if (!v.symbol) { void historicalSample(v); return; }
    if (!saved || force || Date.now() - saved.at > 15000) void history(v);
    v.refresh = setInterval(() => void history(v), 60000);
    v.clock = setInterval(describe, 10000);
  }
  function stop() { clear(); stream.watch(""); }
  return {open, stop, requiresKey};
})();
