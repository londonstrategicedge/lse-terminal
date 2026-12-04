/* Presentation of historical directory rows. The import still uses row.symbol. */
const ImportInstrument = (() => {
  const regions = {us_stocks: "us", uk_stocks: "gb", ca_stocks: "ca", eu_stocks: "eu"};
  const seriesRegions = {
    "us": "us", "united states": "us", "uk": "gb", "gb": "gb", "united kingdom": "gb",
    "eu": "eu", "euro area": "eu", "eurozone": "eu", "australia": "au", "brazil": "br",
    "canada": "ca", "china": "cn", "czechia": "cz", "denmark": "dk", "hong kong": "hk",
    "hungary": "hu", "india": "in", "japan": "jp", "mexico": "mx", "new zealand": "nz",
    "norway": "no", "poland": "pl", "singapore": "sg", "south africa": "za",
    "south korea": "kr", "sweden": "se", "switzerland": "ch", "turkey": "tr", "türkiye": "tr",
  };
  const currencies = {
    AUD: "au", BRL: "br", CAD: "ca", CHF: "ch", CLP: "cl", CNH: "cn", CNY: "cn", COP: "co",
    CZK: "cz", DKK: "dk", EUR: "eu", GBP: "gb", HKD: "hk", HUF: "hu", IDR: "id", ILS: "il",
    INR: "in", ISK: "is", JPY: "jp", KRW: "kr", MXN: "mx", MYR: "my", NOK: "no", NZD: "nz",
    PHP: "ph", PLN: "pl", RON: "ro", SAR: "sa", SEK: "se", SGD: "sg", THB: "th", TRY: "tr",
    TWD: "tw", USD: "us", ZAR: "za",
  };
  const codes = new Set(Object.values(currencies));
  const designations = {bonds: "Bond series", economics: "Economic series", economic_calendar: "Economic calendar"};
  const macroDesignations = {observation:"Economic series",release:"Release series",yield:"Yield series"};
  const indexSymbols = new Set(["index", "indices", "volatility"]);
  const equityMarkets = new Set(["stocks", "etf", "etfs", ...Object.keys(regions)]);
  const listingSuffix = {uk_stocks: ".UK", ca_stocks: ".CA", eu_stocks: ".EU"};
  const category = {fx: "Forex", index: "Indices", stocks: "Stocks", etf: "ETFs", futures: "Futures",
    commodity: "Commodities", crypto: "Crypto", volatility: "Volatility"};
  const art = "/assets/markets/underlyings/";
  const futuresVenue = /^GLBX\.MDP3$/;
  const issuerName = name => String(name || "").match(/[\p{L}\p{N}]/u)?.[0]?.toUpperCase() || "";

  function regionFor(value) {
    const text = String(value || "").toLowerCase();
    return codes.has(text) ? text : seriesRegions[text] || "";
  }

  function describe(row, {source, dataset, kind, logos = {}, dark = false, logo = () => ""} = {}) {
    const symbol = String(row.symbol || "");
    const theme = dark ? "dark" : "light";
    const designation = source === "lse" ? (kind === "macro" ? macroDesignations[dataset] : designations[dataset]) || "" : "";
    const listing = row.listing_market || (Object.hasOwn(regions, dataset) ? dataset : "");
    let ticker = String(source === "lse" ? row.ticker || symbol : symbol);
    let image = row.photo?.[theme] || row.photo?.[dark ? "light" : "dark"] || "";
    let flags = [];
    let mark = "";
    let localLogo = "";

    if (source === "lse") {
      // Fallback for older engines that returned only the raw catalogue key.
      if (!row.ticker && indexSymbols.has(dataset) && /^[A-Z0-9]+\.IDX$/.test(symbol)) ticker = symbol.slice(0,-4);
      if (!row.ticker && equityMarkets.has(dataset) && /\.(UK|CA|EU)$/.test(symbol)) ticker = symbol.slice(0,-3);
      if (!row.ticker && dataset === "forex" && /^[A-Z]{3}_[A-Z]{3}$/.test(symbol)) ticker = symbol.replace("_", "/");
      if (dataset === "fx" || dataset === "forex") {
        const pair = /^([A-Z]{3})[\/_]([A-Z]{3})$/.exec(symbol);
        if (pair && currencies[pair[1]] && currencies[pair[2]]) {
          flags = [currencies[pair[1]], currencies[pair[2]]];
          mark = pair[1];
        }
      } else if (designation) {
        const region = regionFor(row.country_code || row.region || row.country);
        if (region) flags = [region];
        mark = dataset === "bonds" || dataset === "yield" ? "BND" : "ECO";
      } else if (listing && regions[listing]) {
        flags = [regions[listing]];
      }
      if (!designation) {
        // The plain map is safe for an exact, typed Global row. Assets from
        // the archived catalogue are preferred and remain available offline.
        let artSymbol = symbol;
        if (dataset === "indices" && /^[A-Z0-9]+$/.test(symbol)) artSymbol += ".IDX";
        if (dataset === "forex" && /^[A-Z]{3}_[A-Z]{3}$/.test(symbol)) artSymbol = ticker;
        if (listingSuffix[listing] && !symbol.endsWith(listingSuffix[listing])) artSymbol += listingSuffix[listing];
        const kind = equityMarkets.has(dataset) ? /^etfs?$/.test(dataset) ? "ETFs" : "Stocks" :
          category[dataset] || row.category || (dataset === "indices" ? "Indices" : dataset);
        const item = {...row, symbol: artSymbol, category: kind, listing_market: listing};
        const exactCatalogue = Object.hasOwn(regions, dataset);
        const artMap = exactCatalogue ? {} : logos;
        localLogo = logo(item,artMap,dark,true,false);
        if (!image && !localLogo && equityMarkets.has(dataset) && listing)
          localLogo = logo(item,artMap,dark,true,true);
      } else if ((dataset === "bonds" || dataset === "yield") && flags[0] === "us") {
        localLogo = art + "treasury.svg";
      }
    } else if (source === "cme" || source === "databento" && futuresVenue.test(dataset)) {
      const qualified = symbol.startsWith("CME:") ? symbol : "CME:" + symbol;
      const candidate = logo({symbol: qualified}, {}, dark, true, false);
      // Databento spreads/unknown products use a neutral tile. The CME import
      // has a verified venue, so its exchange mark is appropriate there.
      if (source === "cme" || !candidate.endsWith("/cme-globe.svg")) localLogo = candidate;
    } else if (source === "nasdaq" && /^[A-Z0-9.\-]{1,16}$/.test(symbol)) {
      // TotalView can contain a security listed on another venue. This
      // endpoint verifies the exact listing; a bare global logo cannot.
      localLogo = "/api/logos/listing?market=nasdaq&theme=" + theme + "&symbol=" + encodeURIComponent(symbol);
    }
    return {ticker, logo: image || localLogo, flags, designation,
      mark: mark || issuerName(row.name) || issuerName(ticker)};
  }

  function iconHtml({logo, flags, mark}, escape) {
    const fallback = flags.length
      ? '<span class="import-flags">' + flags.map(code =>
          '<img src="/assets/markets/flags/' + escape(code) + '.png" alt="" onerror="this.remove()">').join("") + '</span>'
      : "";
    const photo = logo ? '<img class="import-photo" src="' + escape(logo) +
      '" alt="" loading="lazy" onerror="this.remove()">' : "";
    return '<span class="wlogo import-instrument-icon" aria-hidden="true"><span class="winit">' +
      escape(mark) + "</span>" + fallback + photo + "</span>";
  }

  return {describe, iconHtml};
})();
if (typeof module !== "undefined") module.exports = ImportInstrument;
