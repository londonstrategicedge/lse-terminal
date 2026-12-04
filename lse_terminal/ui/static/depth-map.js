// The Depth map button beside Order book: the exchange's order book through time, drawn behind the candles.
//
// Shown for a Nasdaq or a CME chart of the LSE connection (NASDAQ:NVDA, CME:ESZ6). The chart itself asks the local
// engine for the window on screen (/api/depth/nasdaq/map, /api/depth/cme/map) and draws it; this file only owns the
// button, remembers the choice, and says in the button's title what the chart reports (the detail drawn, how far the
// map is known, or why it is refused). The map needs a book level of the chart's market (Level 2 or Level 3) on the
// connection: without one the button explains that.
const depthMap = (() => {
  const KEY = "lse.depthMap.on";
  const NAMES = {nasdaq: "Nasdaq", cme: "CME"};
  const el = () => document.getElementById("depth-map-open");
  let on = false, access_ = null, asked = 0, pushed = null, shownFor = null, note = "";
  try { on = localStorage.getItem(KEY) === "1"; } catch { /* a profile without storage keeps the choice for the session */ }

  // The chart's instrument as the map knows it: its market, the exchange's own name, and the name the chart reports
  // the layer under (a Nasdaq symbol bare, a CME contract with its market in front: frontend `depthMapSymbolOf`).
  const target = id => {
    const match = typeof exchangeBooks !== "undefined" && state.provider === "lse" && !state.hosted && exchangeBooks.split(id);
    const market = match && match[1].toLowerCase();
    if (!market || !NAMES[market]) return null;
    const symbol = match[2].toUpperCase();
    if (market === "cme" && !/^[A-Z0-9.\-:+_ ]{1,32}$/.test(symbol)) return null;
    return {market, symbol, reported: market === "cme" ? "CME:" + symbol : symbol};
  };
  const allowed = market => { const levels = access_ && access_[market]; return Array.isArray(levels) && (levels.includes(2) || levels.includes(3)); };

  async function access() {
    if (Date.now() - asked < 60000) return;
    asked = Date.now();
    try {
      const res = await fetch("/api/depth/access", {cache: "no-store"});
      const markets = res.ok ? ((await res.json()).markets || {}) : {};
      access_ = {nasdaq: markets.nasdaq?.levels || [], cme: markets.cme?.levels || []};
    } catch { access_ = null; asked = 0; }
    sync(shownFor);
  }

  function describe(t) {
    if (!allowed(t.market)) return "The depth map needs " + NAMES[t.market] + " Level 2 or Level 3 on your LSE connection.";
    if (!on) return "Draw " + t.symbol + "'s order book through time behind the candles";
    return note || "The order book through time is drawn behind the candles. Click to hide it.";
  }

  function sync(id) {
    shownFor = id || null;
    const button = el();
    if (!button) return;
    const t = target(shownFor);
    button.classList.toggle("hidden", !t || access_ === null);
    if (t && access_ === null) access();
    const draw = !!t && on && allowed(t.market);
    button.setAttribute("aria-pressed", String(draw));
    button.classList.toggle("active", draw);
    button.classList.toggle("locked", !!t && access_ !== null && !allowed(t.market));
    if (t) button.title = describe(t);
    if (pushed !== draw && typeof LSEChart !== "undefined" && LSEChart.update) {
      pushed = draw;
      LSEChart.update({depthMap: draw});
    }
  }

  // What the chart says of the layer it draws (frontend chart, DepthMapStatus); app.js hands it on from the
  // shell's bridge (window.__lseShell.depthMapStatus).
  function status(s) {
    const t = target(shownFor);
    if (!s || !t || s.symbol !== t.reported) return;
    if (s.state === "error") note = s.message || "The depth map is unavailable.";
    else if (s.state === "loading") note = "Loading the depth map…";
    else {
      const detail = s.res === 1 ? "one-second" : s.res === 10 ? "ten-second" : "one-minute";
      const until = s.knownUntil ? new Date(s.knownUntil * 1000).toISOString().slice(11, 19) + " UTC" : "";
      note = "Depth map: " + detail + " columns" + (until ? ", known to " + until : "") + ". Click to hide it.";
    }
    const button = el();
    if (button && on) { button.title = note; button.classList.toggle("failed", s.state === "error"); }
  }

  function setEnabled(value) {
    on = value; note = "";
    try { localStorage.setItem(KEY, on ? "1" : "0"); } catch { /* session only */ }
    el()?.classList.remove("failed");
    sync(shownFor);
  }
  function openForBook(id, market, symbol, levels) {
    const t = target(id);
    if (!t || t.market !== market || t.symbol !== symbol.toUpperCase() || !levels.includes(3)) return false;
    access_ = {...access_, [market]:levels};
    shownFor = id;
    setEnabled(true);
    return true;
  }
  function setup() {
    const button = el();
    if (!button) return;
    button.onclick = () => {
      const t = target(shownFor);
      if (!t) return;
      if (!allowed(t.market)) { asked = 0; access(); button.title = describe(t); return; }
      setEnabled(!on);
    };
  }

  // A changed account or connection: what it may open is asked again.
  function reset() { access_ = null; asked = 0; note = ""; sync(shownFor); }

  return {setup, sync, reset, status, openForBook, isOn: () => on};
})();
