"use strict";

const guestMarkets = (() => {
  const preference = "lse.browseMarkets";
  const selectionKey = "lse-directory-pick";
  const venues = {cme: "CME", nasdaq: "Nasdaq"};
  // Chart names always identify the actual bundled dataset. A listed contract
  // may have a different market, delivery or currency from its example.
  const samples = {
    EURUSD: ["EUR/USD", "EUR/USD · 1h", 5], USDJPY: ["USD/JPY", "USD/JPY · 1D", 3],
    GOLD: ["XAU/USD", "Gold spot · 1h", 2], SILVER: ["XAG/USD", "Silver spot · 1D", 3],
    BRENT: ["BCO/USD", "Brent crude · 1D", 2], BTCUSD: ["BTC/USD", "Bitcoin / USD · 1h", 2],
    AAPL: ["AAPL", "Apple · 1D", 2], SPX500: ["SPX.IDX", "S&P 500 · 1h", 2],
    NAS100: ["NDX.IDX", "Nasdaq 100 · 1D", 2], USYIELDS: ["US10Y.F", "US 10-year yield (%) · 1D", 2],
  };
  const equivalents = new Map(Object.entries(samples).map(([key, [symbol]]) => [symbol, key]));
  const nearby = new Map([
    ["GOLD.F", "GOLD"], ["SILVER.F", "SILVER"], ["BRENT.F", "BRENT"], ["CRUDEOIL.F", "BRENT"],
    ["NASDAQ100.F", "NAS100"], ["MICRONASDAQ100.F", "NAS100"], ["SP500.F", "SPX500"],
    ["MICROSP500.F", "SPX500"], ["US2Y.F", "USYIELDS"], ["US5Y.F", "USYIELDS"], ["US30Y.F", "USYIELDS"],
    ["USD-RATES", "USYIELDS"], ["ETH/USD", "BTCUSD"], ["WTICO/USD", "BRENT"], ["EURUSD.F","EURUSD"], ["JPYUSD.F","USDJPY"],
  ]);
  const byCategory = {Stocks: "AAPL", Nasdaq: "AAPL", ETFs: "SPX500", Forex: "EURUSD",
    Crypto: "BTCUSD", Commodities: "GOLD", Indices: "SPX500", Volatility: "SPX500", Futures: "SPX500"};
  let selection = "", savedListing = null, keyVenue = "";

  function sampleFor(symbol, listing) {
    if (!symbol) return "EURUSD";
    const underlying = cmeUnderlying(symbol) || symbol.replace(/^NASDAQ:/, "");
    return equivalents.get(underlying) || nearby.get(underlying) || byCategory[listing?.category]
      || (symbol.startsWith("NASDAQ:") ? "AAPL" : "SPX500");
  }

  function setPicture(id, listing) {
    const node = $(id);
    const url = listing && instrumentLogo(listing, state.logos, document.documentElement.classList.contains("dark"), true, false);
    if (!url) { node.removeAttribute("src"); node.hidden = true; return; }
    if (node.getAttribute("src") === url) return;
    node.onerror = () => { node.hidden = true; };
    node.hidden = false;
    node.src = url;
  }

  function showKeyFor(market) {
    keyVenue = Object.hasOwn(venues, market) ? market : "";
    sessionStorage.setItem("lse-guest-key-venue", keyVenue);
    const button = $("guest-exchange-key");
    button.hidden = !keyVenue;
    button.textContent = keyVenue ? "Add " + lseKeyName(keyVenue) : "";
    button.onclick = keyVenue ? () => showLseKeyDialog(keyVenue) : null;
  }

  function sync(force = false) {
    const visible = (!state.provider || state.provider === "lse") && !state.hosted && !state.lseConfigured && marketsWantsPreview() && $("rail-markets").classList.contains("active");
    if (!visible || document.hidden || !marketsMainShowing() || $("lse-connect").classList.contains("hidden")) { guestChart.stop(); return; }
    const picked = selection || "EUR/USD";
    const match = exchangeBooks.split(picked);
    const market = match ? match[1].toLowerCase() : "";
    const listing = exchangeBooks.lookup(picked) || state.instruments.find(i => i.symbol === picked) || savedListing;
    const candidate = market === "cme" ? cmeUnderlying(picked) : market === "nasdaq" ? match[2] : picked;
    const global = state.instruments.find(i => i.symbol === candidate);
    // Exchange symbols never go to a guest reader. An ordinary Global Markets
    // listing may chart a related instrument, with its own identity on screen.
    const symbol = candidate && (global || equivalents.has(candidate)) && !candidate.includes(":") && !candidate.endsWith(".NQ") ? candidate : "";
    const example = symbol ? equivalents.get(symbol) : sampleFor(picked, listing);
    const sample = example ? {key:example, title:samples[example][1]} : null;
    const heading = match ? match[2] + " · " + venues[market] : selection || "LSE API key";
    state.symbol = picked;
    setPicture("guest-chart-logo", global || state.instruments.find(i => i.symbol === samples[example]?.[0]));
    const picker = $("guest-sample"), shown = symbol || samples[example][0];
    let option = Array.from(picker.options).find(o => o.value === shown);
    if (!option) {
      option = new Option(shown, shown);
      option.dataset.current = "1";
      picker.add(option);
    }
    for (const other of Array.from(picker.options)) if (other.dataset.current && other !== option) other.remove();
    picker.value = shown;
    for (const other of Array.from(picker.options)) if (other !== option) other.textContent = other.value;
    if (market && symbol) option.textContent = symbol + " · Global Markets";
    else option.textContent = symbol || samples[example][1];
    const interval = $("guest-interval").value;
    const precision = global?.category === "Forex" ? (symbol.endsWith("/JPY") ? 3 : 5)
      : symbol === "EUR/USD" ? 5 : symbol === "USD/JPY" ? 3 : undefined;
    guestChart.open({symbol, interval, sample, precision}, force === true);
    document.title = (selection ? heading : picked) + " · LSE Terminal";
  }

  function select(symbol, listing) {
    selection = symbol;
    savedListing = listing || null;
    showKeyFor(exchangeBooks.split(symbol)?.[1]?.toLowerCase() || "");
    state.symbol = symbol;
    sessionStorage.setItem(selectionKey, symbol);
    // Restore the display name before an exchange's first catalogue page arrives.
    sessionStorage.setItem("lse-directory-label", JSON.stringify({symbol, name:listing?.name || "", category:listing?.category || ""}));
    for (const row of $("watchlist").querySelectorAll(".wrow")) {
      row.classList.toggle("active", row.dataset.symbol === symbol);
    }
    sync();
    aiPanelRefreshEmpty();
  }

  function setup() {
    const saved = localStorage.getItem(preference);
    if (!state.lseConfigured) {
      if (Object.hasOwn(venues, saved)) state.groupsOpen[venues[saved]] = true;
      const forex = localStorage.getItem("lse.guestForex");
      if (forex === "open" || (!saved && !forex && !Object.keys(state.groupsOpen).length)) {
        state.groupsOpen.Forex = true;
        state.groupShown.Forex = forex === "open" ? WL_CHUNK : 6;
      }
      selection = sessionStorage.getItem(selectionKey) || "";
      if (selection) {
        state.symbol = selection;
        try {
          const label = JSON.parse(sessionStorage.getItem("lse-directory-label"));
          if (label?.symbol === selection) savedListing = label;
        } catch { /* Older selections store just the symbol. */ }
      }
    }
    const remembered = sessionStorage.getItem("lse-guest-key-venue");
    showKeyFor(remembered ?? exchangeBooks.split(selection)?.[1]?.toLowerCase() ?? "");
    const interval = sessionStorage.getItem("lse-guest-interval");
    if (Array.from($("guest-interval").options).some(o => o.value === interval)) $("guest-interval").value = interval;
    const picker = $("guest-sample");
    picker.replaceChildren(...Object.values(samples).map(([symbol]) => new Option(symbol, symbol)));
    picker.onchange = () => setSymbol(picker.value);
    $("guest-interval").onchange = () => {
      sessionStorage.setItem("lse-guest-interval", $("guest-interval").value);
      sync();
    };
    $("guest-chart-retry").onclick = () => sync(true);
    const visibility = new MutationObserver(() => sync());
    for (const id of ["lse-connect", "rail-markets", "optpage", "scrpage", "news"]) {
      visibility.observe($(id), {attributes:true, attributeFilter:["class"]});
    }
    document.addEventListener("visibilitychange", () => sync());
    window.addEventListener("pagehide", () => guestChart.stop());
    window.addEventListener("pageshow", () => sync());
  }

  function prepareConnection(market) {
    const pickedMarket = exchangeBooks.split(selection)?.[1]?.toLowerCase() || "";
    let target = selection || "EUR/USD";
    if (market !== pickedMarket) {
      target = market ? $("watchlist").querySelector('.wrow[data-symbol^="' + market.toUpperCase() + ':"]')?.dataset.symbol
        : $("guest-sample").value;
    }
    if (target) {
      sessionStorage.removeItem(selectionKey);
      sessionStorage.removeItem("lse-directory-interval");
      return {symbol: target, interval: $("guest-interval").value};
    } else {
      sessionStorage.removeItem(selectionKey);
      sessionStorage.setItem("lse-show-feeds", "1");
    }
  }

  function folder(market, expanded) {
    showKeyFor(expanded ? market : exchangeBooks.split(selection)?.[1]?.toLowerCase() || "");
  }
  return {setup, sync, select, folder, prepareConnection, selected: () => selection || "EUR/USD"};
})();
