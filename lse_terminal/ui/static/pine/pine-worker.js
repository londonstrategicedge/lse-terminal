// SPDX-License-Identifier: AGPL-3.0-only
//
// London Strategic Edge: the chart's Pine Script worker.
// Copyright (C) 2026 London Strategic Edge. Licensed under the GNU Affero General Public
// License, version 3 only; see ./LICENSE. This file is served as its own source.
//
// This file and the engine it loads (pinets, AGPL-3.0-only, (C) LuxAlgo; ./pinets.min.browser.js,
// unmodified from the public npm registry; version and checksum in ./README.md) are one program,
// run in a worker of its own. The page that starts it shares no code with it: a script and the
// chart's bars go in as a message, and plain data (numbers, colours, words) comes back as a message.
//
// A script runs on the visitor's own computer, on the bars their chart has already loaded.
// It is given the chart's own symbol and nothing else, and it is stopped from outside
// (the page ends this worker) when it takes too long.
'use strict';

var ENGINE_FILE = 'pinets.min.browser.js';
var lib = null;

function engine() {
  if (lib) return lib;
  if (typeof importScripts === 'function') {
    importScripts(ENGINE_FILE + ((self.location && self.location.search) || ''));
    lib = self.PineTSLib;
  }
  if (!lib) throw new Error('The Pine Script engine could not be loaded');
  return lib;
}

// ---- limits on what one script may hand back to the page --------------------------------------
var MAX_SERIES = 64;      // TradingView's own ceiling on plots
var MAX_DRAWN = 500;      // of each kind of drawing, the newest kept
var MAX_TABLES = 9;
var MAX_CELLS = 400;
var MAX_TEXT = 240;
var MAX_PALETTE = 250;

// ---- timeframes -------------------------------------------------------------------------------
// A Pine timeframe ("60", "240", "D", "2W", "30S") in milliseconds; null for months and what cannot be read.
function tfMs(tf) {
  if (tf === undefined || tf === null || tf === '') return null;
  var m = String(tf).trim().toUpperCase().match(/^(\d*)(S|D|W|M)?$/);
  if (!m) return null;
  var n = m[1] ? Number(m[1]) : 1;
  if (!(n > 0)) return null;
  if (m[2] === 'S') return n * 1000;
  if (m[2] === 'D') return n * 86400000;
  if (m[2] === 'W') return n * 7 * 86400000;
  if (m[2] === 'M') return null;
  return m[1] ? n * 60000 : null;
}

// The Pine name of a bar's width.
function pineTimeframe(barMs) {
  if (barMs < 60000) return String(Math.round(barMs / 1000)) + 'S';
  if (barMs % (7 * 86400000) === 0) { var w = barMs / (7 * 86400000); return (w === 1 ? '' : String(w)) + 'W'; }
  if (barMs % 86400000 === 0) { var d = barMs / 86400000; return (d === 1 ? '' : String(d)) + 'D'; }
  return String(Math.round(barMs / 60000));
}

// ---- small helpers ----------------------------------------------------------------------------
function text(v) {
  if (v === undefined || v === null) return '';
  var s = String(v);
  return s.length > MAX_TEXT ? s.slice(0, MAX_TEXT) : s;
}

// A colour as the engine gives it ("#RRGGBB", "#RRGGBBAA", "rgba(...)"), or '' for none.
function colour(v) {
  if (typeof v !== 'string') return '';
  var s = v.trim();
  if (/^#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?$/.test(s) || /^#[0-9a-fA-F]{3}$/.test(s)) return s;
  if (/^rgba?\(\s*[\d.]+\s*,\s*[\d.]+\s*,\s*[\d.]+\s*(,\s*[\d.]+\s*)?\)$/.test(s)) return s;
  return '';
}

function number(v) { return typeof v === 'number' && isFinite(v) ? v : NaN; }

function styleOf(options) {
  var s = options && typeof options.style === 'string' ? options.style : 'line';
  return s.indexOf('style_') === 0 ? s.slice(6) : s;
}

function dash(v) {
  var s = typeof v === 'string' ? v : '';
  if (s.indexOf('dash') >= 0) return 'dashed';
  if (s.indexOf('dot') >= 0) return 'dotted';
  return 'solid';
}

var LOCATIONS = { abovebar: 'above', belowbar: 'below', top: 'top', bottom: 'bottom', absolute: 'absolute' };
function locationOf(v, fallback) {
  var k = typeof v === 'string' ? v.toLowerCase() : '';
  return LOCATIONS[k] || fallback;
}

// A palette of at most MAX_PALETTE colours and, for each bar, which of them (0 is "the plot's own").
function Colours(n) {
  this.list = [];
  this.where = {};
  this.index = null;
  this.n = n;
}
Colours.prototype.put = function (i, c) {
  if (!c) return;
  var k = this.where[c];
  if (k === undefined) {
    if (this.list.length >= MAX_PALETTE) return;
    this.list.push(c);
    k = this.where[c] = this.list.length;
  }
  if (!this.index) this.index = new Uint8Array(this.n);
  this.index[i] = k;
};

// ---- the chart's bars as the engine wants them --------------------------------------------------
// Older and imported chart series may supply bars without instrument metadata.
// Use the precision present in their prices for labels and tables in this case.
function observedPriceUnit(candles) {
  var places = 2;
  for (var i = Math.max(0, candles.length - 160); i < candles.length; i++) {
    var bar = candles[i];
    for (var price of [bar.open, bar.high, bar.low, bar.close]) {
      if (!Number.isFinite(price) || !price) continue;
      // Discard binary arithmetic noise before counting decimal places.
      var parts = Number(price.toPrecision(13)).toString().toLowerCase().split('e');
      var decimals = (parts[0].split('.')[1] || '').length - Number(parts[1] || 0);
      places = Math.max(places, Math.min(12, decimals));
    }
  }
  return Math.pow(10, -places);
}

function makeProvider(req) {
  var n = req.t.length;
  var barMs = req.barMs;
  var candles = new Array(n);
  for (var i = 0; i < n; i++) {
    candles[i] = { openTime: req.t[i], open: req.o[i], high: req.h[i], low: req.l[i], close: req.c[i], volume: req.v[i], closeTime: req.t[i] + barMs - 1 };
  }
  var wider = {};
  function widened(ms) {
    if (wider[ms]) return wider[ms];
    var out = [];
    var cur = null;
    for (var j = 0; j < n; j++) {
      var c = candles[j];
      var t = Math.floor(c.openTime / ms) * ms;
      if (!cur || cur.openTime !== t) {
        cur = { openTime: t, open: c.open, high: c.high, low: c.low, close: c.close, volume: c.volume, closeTime: t + ms - 1 };
        out.push(cur);
      } else {
        if (c.high > cur.high) cur.high = c.high;
        if (c.low < cur.low) cur.low = c.low;
        cur.close = c.close;
        cur.volume += c.volume;
      }
    }
    wider[ms] = out;
    return out;
  }
  var own = String(req.symbol.ticker || '').toUpperCase();
  function isOwn(ticker) {
    if (ticker === undefined || ticker === null || ticker === '') return true;
    var s = String(ticker).toUpperCase();
    var bare = s.indexOf(':') >= 0 ? s.slice(s.indexOf(':') + 1) : s;
    return s === own || bare === own || s === String(req.symbol.tickerid || '').toUpperCase();
  }
  var provider = {
    getMarketData: async function (ticker, timeframe, _limit, sDate, eDate) {
      if (!isOwn(ticker)) {
        throw new Error('A script on this chart reads the chart\'s own symbol only; it asked for "' + text(ticker) + '"');
      }
      var ms = tfMs(timeframe);
      var s = candles;
      if (ms !== null && ms !== barMs) {
        if (ms % barMs !== 0) {
          throw new Error('This chart\'s bars cannot be made into the "' + text(timeframe) + '" timeframe the script asked for');
        }
        s = widened(ms);
      }
      if (sDate !== undefined && sDate !== null || eDate !== undefined && eDate !== null) {
        s = s.filter(function (c) { return (sDate == null || c.openTime >= sDate) && (eDate == null || c.openTime <= eDate); });
      }
      return s;
    },
    getSymbolInfo: async function () {
      var sy = req.symbol;
      var mintick = sy.mintick > 0 ? sy.mintick : observedPriceUnit(candles);
      return {
        tickerid: sy.tickerid || sy.ticker, ticker: sy.ticker, description: sy.description || sy.ticker, type: sy.type || 'stock',
        currency: sy.currency || 'USD', basecurrency: sy.basecurrency || '', pointvalue: sy.pointvalue > 0 ? sy.pointvalue : 1,
        mintick: mintick, pricescale: Math.round(1 / mintick), minmove: 1, timezone: sy.timezone || 'Etc/UTC', session: sy.session || '24x7',
        prefix: sy.prefix || '', root: sy.ticker, volumetype: 'base',
      };
    },
    configure: function () {},
  };
  return { provider: provider, candles: candles };
}

// ---- what the engine returned, as plain data the page can draw ---------------------------------
function latestDrawn(plots, key) {
  var p = plots[key];
  var data = (p && p.data) || [];
  var byId = new Map();
  for (var i = 0; i < data.length; i++) {
    var v = data[i] && data[i].value;
    if (!Array.isArray(v)) continue;
    for (var j = 0; j < v.length; j++) {
      var o = v[j];
      if (!o || typeof o !== 'object') continue;
      var id = String(o.id !== undefined && o.id !== null ? o.id : key + '_' + byId.size);
      if (o._deleted === true) byId.delete(id); else byId.set(id, o);
    }
  }
  var all = Array.from(byId.values());
  return { all: all.length > MAX_DRAWN ? all.slice(all.length - MAX_DRAWN) : all, made: all.length };
}

function normalize(ctx, req, ms) {
  var n = req.t.length;
  var t = req.t;
  var barMs = req.barMs;
  var plots = (ctx && ctx.plots) || {};
  var decl = (ctx && ctx.indicator) || (ctx && ctx.strategy && ctx.strategy.config) || {};
  var isStrategy = !!(ctx && ctx.strategy && Array.isArray(ctx.strategy.closedtrades) && ctx.strategy.config && ctx.strategy.config.title !== undefined && !(ctx.indicator && ctx.indicator.title));
  var out = {
    version: 1, title: text(decl.title || decl.shorttitle || 'Script'), kind: isStrategy ? 'strategy' : 'indicator',
    overlay: decl.overlay === true, n: n,
    series: [], hlines: [], fills: [], backgrounds: [], marks: [], labels: [], lines: [], boxes: [], tables: [],
    skipped: {}, ms: ms,
  };
  var transfer = [];
  function skip(kind, count) { if (count > 0) out.skipped[kind] = (out.skipped[kind] || 0) + count; }

  // a time (ms) as a bar index of this chart, which may lie beyond its last bar
  function indexOfTime(ms0) {
    if (!(n > 0) || !isFinite(ms0)) return NaN;
    if (ms0 >= t[n - 1]) return (n - 1) + (ms0 - t[n - 1]) / barMs;
    if (ms0 <= t[0]) return (ms0 - t[0]) / barMs;
    var lo = 0, hi = n - 1;
    while (lo < hi) { var mid = (lo + hi + 1) >> 1; if (t[mid] <= ms0) lo = mid; else hi = mid - 1; }
    return lo;
  }
  function xOf(v, xloc) { return xloc === 'bt' || xloc === 'bar_time' ? indexOfTime(number(v)) : number(v); }

  var names = Object.keys(plots);
  var where = {};   // a plot's key or title -> {kind: 'series'|'hline', index}
  for (var a = 0; a < names.length; a++) {
    var key = names[a];
    if (key.indexOf('__') === 0) continue;
    var p = plots[key] || {};
    var options = p.options || {};
    var style = styleOf(options);
    var data = p.data || [];
    var aligned = data.length === n;
    var title = text(p.title || key);

    if (style === 'fill') continue;   // after every plot is known
    if (style === 'barcolor') { skip('barcolor', 1); continue; }

    if (style === 'hline') {
      var price = NaN;
      for (var h = data.length - 1; h >= 0 && isNaN(price); h--) price = number(data[h] && data[h].value);
      if (!isNaN(price)) {
        where[key] = where[title] = { kind: 'hline', index: out.hlines.length };
        out.hlines.push({ title: title, price: price, color: colour(options.color) || '#787B86', dash: dash(options.linestyle), width: number(options.linewidth) || 1 });
      }
      continue;
    }

    if (style === 'background') {
      var bg = new Colours(n);
      for (var b = 0; b < data.length; b++) {
        var db = data[b];
        if (!db || !db.value) continue;
        var ib = aligned ? b : Math.round(indexOfTime(db.time));
        if (ib >= 0 && ib < n) bg.put(ib, colour(db.options && db.options.color) || colour(options.color));
      }
      if (bg.index) { out.backgrounds.push({ palette: bg.list, index: bg.index }); transfer.push(bg.index.buffer); }
      continue;
    }

    if (style === 'shape' || style === 'char') {
      var at = [], prices = [], markColours = new Colours(0), perPoint = [];
      var offset = number(options.offset) || 0;
      var fallbackLocation = style === 'char' ? 'above' : 'above';
      var loc = locationOf(options.location, fallbackLocation);
      var glyph = style === 'char' ? 'char' : text(options.shape || 'shape_circle').replace(/^shape_/, '');
      var byValue = false;   // plotarrow: the sign of the value picks the arrow
      for (var s = 0; s < data.length; s++) {
        var ds = data[s];
        if (!ds) continue;
        var val = ds.value;
        var on = val === true || (typeof val === 'number' && isFinite(val) && val !== 0);
        if (!on) continue;
        var is = (aligned ? s : Math.round(indexOfTime(ds.time))) + offset;
        if (!(is >= 0 && is < n)) continue;
        var po = ds.options || {};
        at.push(is);
        prices.push(typeof val === 'number' ? val : NaN);
        var g = po.shape ? text(po.shape).replace(/^shape_/, '') : '';
        if (g && g !== glyph) byValue = true;
        perPoint.push({ c: colour(po.color), g: g, l: po.location ? locationOf(po.location, loc) : '' });
      }
      if (!at.length) continue;
      var mark = {
        title: title, glyph: glyph, char: style === 'char' ? text(options.char || '•').slice(0, 4) : '', text: text(options.text),
        location: loc, color: colour(options.color) || '#2962FF', textcolor: colour(options.textcolor), size: text(options.size || 'small'),
        at: Int32Array.from(at), prices: loc === 'absolute' ? Float64Array.from(prices) : null, palette: null, colorIndex: null, glyphs: null,
      };
      var mc = new Colours(at.length);
      for (var q = 0; q < perPoint.length; q++) if (perPoint[q].c && perPoint[q].c !== mark.color) mc.put(q, perPoint[q].c);
      if (mc.index) { mark.palette = mc.list; mark.colorIndex = mc.index; transfer.push(mc.index.buffer); }
      if (byValue) mark.glyphs = perPoint.map(function (x) { return x.g || glyph; });
      if (byValue) mark.locations = perPoint.map(function (x) { return x.l || loc; });
      transfer.push(mark.at.buffer);
      if (mark.prices) transfer.push(mark.prices.buffer);
      out.marks.push(mark);
      void markColours;
      continue;
    }

    // a line of numbers: line, stepline, histogram, columns, circles, cross, area
    if (out.series.length >= MAX_SERIES) { skip('plots', 1); continue; }
    var values = new Float64Array(n).fill(NaN);
    var sc = new Colours(n);
    var base = colour(options.color) || '#2962FF';
    var any = false;
    for (var k = 0; k < data.length; k++) {
      var dk = data[k];
      if (!dk) continue;
      var ik = aligned ? k : Math.round(indexOfTime(dk.time));
      if (!(ik >= 0 && ik < n)) continue;
      var vk = number(dk.value);
      if (isNaN(vk)) continue;
      values[ik] = vk;
      any = true;
      var ck = colour(dk.options && dk.options.color);
      if (ck && ck !== base) sc.put(ik, ck);
    }
    if (!any) continue;
    var known = { line: 1, stepline: 1, histogram: 1, columns: 1, circles: 1, cross: 1, area: 1, linebr: 1, areabr: 1, steplinebr: 1, stepline_diamond: 1 };
    var st = known[style] ? style.replace(/br$/, '').replace('stepline_diamond', 'stepline') : 'line';
    where[key] = where[title] = { kind: 'series', index: out.series.length };
    out.series.push({ title: title, style: st, color: base, width: Math.min(8, Math.max(1, number(options.linewidth) || 1)), values: values, palette: sc.index ? sc.list : null, colorIndex: sc.index });
    transfer.push(values.buffer);
    if (sc.index) transfer.push(sc.index.buffer);
  }

  for (var f = 0; f < names.length; f++) {
    var pf = plots[names[f]] || {};
    var of = pf.options || {};
    if (names[f].indexOf('__') === 0 || styleOf(of) !== 'fill') continue;
    var one = where[of.plot1 !== undefined ? of.plot1 : pf.plot1];
    var two = where[of.plot2 !== undefined ? of.plot2 : pf.plot2];
    if (one && two) out.fills.push({ a: one, b: two, color: colour(of.color) || '#2962FF1A' });
    else skip('fills', 1);
  }

  var lab = latestDrawn(plots, '__labels__');
  for (var i1 = 0; i1 < lab.all.length; i1++) {
    var L = lab.all[i1];
    var yl = L.yloc === 'ab' || L.yloc === 'abovebar' ? 'above' : (L.yloc === 'bl' || L.yloc === 'belowbar' ? 'below' : 'price');
    out.labels.push({ x: xOf(L.x, L.xloc), y: number(L.y), yloc: yl, text: text(L.text), color: colour(L.color), textcolor: colour(L.textcolor) || '#FFFFFF',
                      style: text(L.style || 'style_label_down').replace(/^style_/, ''), size: text(L.size || 'normal') });
  }
  skip('labels', lab.made - lab.all.length);

  var lin = latestDrawn(plots, '__lines__');
  var EXT = { r: 'right', right: 'right', l: 'left', left: 'left', b: 'both', both: 'both' };
  for (var i2 = 0; i2 < lin.all.length; i2++) {
    var N = lin.all[i2];
    out.lines.push({ x1: xOf(N.x1, N.xloc), y1: number(N.y1), x2: xOf(N.x2, N.xloc), y2: number(N.y2), extend: EXT[N.extend] || 'none',
                     color: colour(N.color) || '#2962FF', width: Math.min(8, Math.max(1, number(N.width) || 1)), dash: dash(N.style),
                     arrow: typeof N.style === 'string' && N.style.indexOf('arrow') >= 0 ? N.style.replace(/^style_/, '') : '' });
  }
  skip('lines', lin.made - lin.all.length);

  var box = latestDrawn(plots, '__boxes__');
  for (var i3 = 0; i3 < box.all.length; i3++) {
    var B = box.all[i3];
    out.boxes.push({ left: xOf(B.left, B.xloc), top: number(B.top), right: xOf(B.right, B.xloc), bottom: number(B.bottom), extend: EXT[B.extend] || 'none',
                     border_color: colour(B.border_color), border_width: Math.min(8, Math.max(0, number(B.border_width) || 0)), dash: dash(B.border_style),
                     bgcolor: colour(B.bgcolor), text: text(B.text), text_color: colour(B.text_color) || '#000000' });
  }
  skip('boxes', box.made - box.all.length);

  var tab = latestDrawn(plots, '__tables__');
  for (var i4 = 0; i4 < tab.all.length && out.tables.length < MAX_TABLES; i4++) {
    var T = tab.all[i4];
    var cells = [];
    var rows = Array.isArray(T.cells) ? T.cells : [];
    for (var r = 0; r < rows.length; r++) {
      var row = Array.isArray(rows[r]) ? rows[r] : [];
      for (var c2 = 0; c2 < row.length && cells.length < MAX_CELLS; c2++) {
        var cell = row[c2];
        if (!cell || cell._merged === true) continue;
        if (cell.text === undefined && !cell.bgcolor) continue;
        cells.push({ row: r, column: c2, text: text(cell.text), text_color: colour(cell.text_color) || '#000000', bgcolor: colour(cell.bgcolor),
                     size: text(cell.text_size || 'normal'), halign: text(cell.text_halign || 'center') });
      }
    }
    out.tables.push({ position: text(T.position || 'top_right'), columns: number(T.columns) || 0, rows: number(T.rows) || 0, bgcolor: colour(T.bgcolor),
                      frame_color: colour(T.frame_color), frame_width: number(T.frame_width) || 0, border_color: colour(T.border_color),
                      border_width: number(T.border_width) || 0, cells: cells });
  }
  skip('tables', tab.all.length - out.tables.length);
  skip('polylines', latestDrawn(plots, '__polylines__').made);
  skip('linefills', latestDrawn(plots, '__linefills__').made);

  if (isStrategy) {
    // A strategy's plots are drawn. Its orders are not: this chart does not show simulated trades.
    out.orders_not_shown = true;
  }
  return { result: out, transfer: transfer };
}

// ---- one run ------------------------------------------------------------------------------------
// PineTS runs a source with no //@version= line as plain JavaScript, outside the closed-world check it gives
// Pine. Only Pine is run here, found by PineTS's own test for the line (its Is()), so whatever passes here
// PineTS reads as Pine of a version it checks.
var PINE_VERSION = /^\s*\/\/\s*@version\s*=\s*(\d+)\s*$/im;
function pineOnly(source) {
  var found = PINE_VERSION.exec(source);
  if (!found || parseInt(found[1], 10) < 5) {
    throw new Error('Only Pine Script runs here. Start the script with //@version=6 (or 5).');
  }
  return source;
}

async function run(req) {
  var started = Date.now();
  var source = pineOnly(String(req.source));
  var L = engine();
  var made = makeProvider(req);
  var tf = req.timeframe || pineTimeframe(req.barMs);
  var pine = new L.PineTS(made.provider, req.symbol.tickerid || req.symbol.ticker, tf, req.t.length);
  var ctx = await pine.run(source);
  return normalize(ctx, req, Date.now() - started);
}

function words(e) {
  var name = e && e.name ? String(e.name) : 'Error';
  var message = e && e.message ? String(e.message) : String(e);
  // the engine's own class names (ClosedWorldViolation, PineRuntimeError, ...) say nothing to a person
  if (name === 'Error' || message.indexOf(name) === 0 || /^(ClosedWorldViolation|Pine[A-Za-z]*Error|SyntaxError|TypeError|RangeError|ReferenceError)$/.test(name)) return message.slice(0, 600);
  return (name + ': ' + message).slice(0, 600);
}

if (typeof importScripts === 'function') {
  self.onmessage = function (ev) {
    var req = ev.data || {};
    if (req.op === 'ping') { try { engine(); self.postMessage({ id: req.id, ok: true, result: { ready: true } }); } catch (e) { self.postMessage({ id: req.id, ok: false, error: words(e) }); } return; }
    if (req.op !== 'run') { self.postMessage({ id: req.id, ok: false, error: 'Unknown request' }); return; }
    run(req).then(function (done) {
      self.postMessage({ id: req.id, ok: true, result: done.result }, done.transfer);
    }, function (e) {
      self.postMessage({ id: req.id, ok: false, error: words(e) });
    });
  };
}

// for the tests, which load this file in Node with the engine handed in
if (typeof module !== 'undefined' && module.exports) {
  module.exports = { run: run, pineOnly: pineOnly, tfMs: tfMs, pineTimeframe: pineTimeframe, _setEngine: function (l) { lib = l; } };
}
