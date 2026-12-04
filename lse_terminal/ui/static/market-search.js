/* The search field is independent of the symbol currently on the chart. */
const MarketSearch = (() => {
  const markets = new Map([["us_stocks", "United States"], ["uk_stocks", "United Kingdom"],
    ["ca_stocks", "Canada"], ["eu_stocks", "Europe"]]);
  const region = item => markets.get(item.listing_market);
  const normalize = value => String(value || "").normalize("NFKD").replace(/\p{M}/gu, "").toLowerCase().trim();

  function results(rows, query) {
    const text = normalize(query);
    const tokens = text.split(/\s+/);
    const seen = new Set(), matches = [];
    for (const item of rows) {
      if (seen.has(item.symbol)) continue;
      const symbol = normalize(item.symbol), label = normalize(item.displaySymbol || item.symbol);
      const name = normalize(item.name), market = normalize(region(item) || item.category);
      const score = symbol === text || label === text ? 0
        : label.split(".")[0] === text ? 1
        : label.startsWith(text) || symbol.startsWith(text) ? 2
        : name.startsWith(text) ? 3
        : tokens.every(t => (symbol + " " + name + " " + market).includes(t)) ? 4 : -1;
      if (score === -1) continue;
      seen.add(item.symbol);
      matches.push({item, score});
    }
    return matches.sort((a, b) => a.score - b.score).map(hit => hit.item);
  }

  function controller(input, clear, list, refresh, source, search) {
    let provider, query = "", extra = [], sequence = 0, timer, abort, busy = false, failed = false;
    let scroll = 0, shown = 50;
    function change() {
      const text = input.value.trim();
      const id = ++sequence;
      clearTimeout(timer);
      abort?.abort();
      if (!query && text) scroll = list.scrollTop;
      query = text;
      provider = source();
      extra = []; shown = 50; failed = false;
      clear.hidden = !input.value;
      busy = !!text;
      refresh();
      list.scrollTop = text ? 0 : scroll;
      if (!text) return;
      const ctl = abort = new AbortController();
      timer = setTimeout(async () => {
        let rows;
        try { rows = await search(text, provider, ctl.signal); }
        catch { if (ctl.signal.aborted) return; rows = null; }
        if (id !== sequence || provider !== source()) return;
        busy = false; failed = !rows; extra = rows || [];
        refresh();
      }, 230);
    }
    function reset() {
      input.value = ""; change();
    }
    clear.onclick = () => { reset(); input.focus(); };
    input.oninput = change;
    input.onkeydown = e => {
      if (e.isComposing) return;
      if (e.key === "Escape") { e.preventDefault(); reset(); }
      const first = list.querySelector(".wrow");
      if (query && first && (e.key === "ArrowDown" || e.key === "Enter")) {
        e.preventDefault();
        if (e.key === "ArrowDown") first.focus();
        else first.click();
      }
    };
    list.addEventListener("keydown", e => {
      if (!query || !e.target.matches(".wrow")) return;
      if (e.key === "Enter" || e.key === " ") { e.preventDefault(); e.target.click(); }
      if (e.key === "Escape") { reset(); input.focus(); }
      if (e.key === "ArrowUp" || e.key === "ArrowDown") {
        e.preventDefault();
        const next = e.key === "ArrowDown" ? e.target.nextElementSibling : e.target.previousElementSibling;
        (next?.matches(".wrow, button") ? next : input).focus();
      }
    });
    return {
      resetSource() {
        if (provider !== source() && (query || input.value)) {
          ++sequence; clearTimeout(timer); abort?.abort();
          query = ""; input.value = ""; clear.hidden = true; extra = [];
        }
      },
      draw(items, makeRow) {
        if (!query || provider !== source()) return false;
        const ranked = results([...items, ...extra], query);
        const status = document.createElement("div");
        status.className = "wnote"; status.setAttribute("role", "status");
        if (!ranked.length) status.textContent = busy ? "Searching…" : failed
          ? "Search unavailable. Try again." : "No matching symbols.";
        else status.textContent = ranked.length + (ranked.length === 1 ? " match" : " matches");
        list.append(status);
        for (const item of ranked.slice(0, shown)) {
          const row = makeRow(item);
          row.tabIndex = 0; row.setAttribute("role", "button");
          const market = region(item) || item.category;
          const name = row.querySelector(".wname");
          if (market && name) name.textContent = market + " · " + item.name;
          row.setAttribute("aria-label", [item.symbol, item.name, market].filter(Boolean).join(", "));
          list.append(row);
        }
        if (ranked.length > shown) {
          const more = document.createElement("button");
          more.type = "button"; more.className = "wl-more"; more.textContent = "Show more results";
          more.onclick = () => { shown += 50; refresh(); }; list.append(more);
        }
        return true;
      },
    };
  }
  return {markets, region, results, controller};
})();
if (typeof module !== "undefined") module.exports = MarketSearch;
