"use strict";
const exchangeBooks = (() => {
  const el = id => document.getElementById(id);
  const names = {cme: "CME", nasdaq: "Nasdaq"};
  const split = id => /^(CME|NASDAQ):(.+)$/i.exec(id || "");
  const listings = new Map(), instruments = new Map();
  const board = new Map(), choices = new Map();
  const kinds = {bid: "Bid", ask: "Ask", trade: "Last trade"};
  const quoteLabels = {unverified: "Check access", empty: "No quote", unlisted: "No live feed", locked: "Plan required", retry: "Feed unavailable", limit: "Feed limit"};
  let checked = false;
  let rights = {}, accessErrors = {}, generation = 0, pick = 0;
  let market = "", symbol = "", level = 2, open = true, ready = false;
  let dataSource = "lse", availableLevels = [], queuePrice = "", queueLimit=40;
  let visit = 0, feed, retryTimer, paint, freshnessTimer;
  const pageSize = 24;
  let activeBook, frozen, drawnActivity, drawnOffset = -1, drawnTotal = -1, pageOffset = 0;
  let sampleLevel = 0, previewLevel = 3, sampleTimer;
  const panel = el("exchange-book"), rail = el("ai-rail");
  async function api(path, options) {
    const res = await fetch("/api/depth/" + path, {cache: "no-store", ...options});
    const body = await res.json();
    if (!res.ok) throw new Error(typeof body.detail === "string" ? body.detail : "Market data is unavailable.");
    return body;
  }
  function drawQuote(row) {
    const id = row.dataset.symbol, m = split(id)[1].toLowerCase();
    const cell = row.querySelector(".wprice"), detail = row.querySelector(".wspread");
    if (!cell || !detail) return;
    const r = board.get(id);
    const locked = checked && !rights[m]?.levels.includes(1) && !accessErrors[m];
    const status = accessErrors[m] ? "unverified" : locked ? "locked" : r?.quote_state;
    cell.classList.remove("stale", "up", "down");
    cell.classList.toggle("venue-quote-note", status !== "quoted");
    cell.dataset.quoteState = status || "loading";
    if (status !== "quoted") {
      cell.textContent = quoteLabels[status] || "…";
      cell.title = ({unverified: "Select this symbol to check " + names[m] + " access again.", empty: "The exchange has no priced quote for this contract.", unlisted: "The contract is outside the current live feed.",
        retry: "The exchange feed is temporarily unavailable. Retrying.", limit: "The exchange subscription limit is in use.",
        locked: names[m] + " data is outside this connection’s plan."})[status] || "Waiting for an exchange quote.";
      detail.textContent = ""; return;
    }
    const time = new Date(r.ts * 1000);
    const old = Date.now() - time.getTime() > 60000;
    cell.textContent = r.price.toLocaleString("en-US", {minimumFractionDigits: 2, maximumFractionDigits: 9});
    cell.title = kinds[r.quote_kind] + " · " + time.toISOString().replace("T", " ").replace("Z", " UTC");
    if (r.move) cell.classList.add(r.move);
    const spread = r.bid != null && r.ask != null && r.ask >= r.bid ? (r.ask - r.bid).toLocaleString("en-US", {maximumFractionDigits: 9}) : "";
    detail.textContent = (old ? "Last " + kinds[r.quote_kind].toLowerCase() : kinds[r.quote_kind]) + (spread ? " · spread " + spread : "");
  }
  function receiveQuote(r) {
    if (state.provider !== "lse" || !split(r.symbol)) return;
    const prev = board.get(r.symbol);
    if (r.quote_state === "quoted" && prev?.quote_state === "quoted" && r.ts < prev.ts) return;
    const move = prev?.price == null || r.price == null || r.price === prev.price ? "" : r.price > prev.price ? "up" : "down";
    if (board.size >= 500 && !board.has(r.symbol)) board.delete(board.keys().next().value);
    board.set(r.symbol, {...r, move});
    for (const row of document.querySelectorAll(`.wrow[data-symbol="${CSS.escape(r.symbol)}"]`)) drawQuote(row);
  }
  function planLink(m) {
    const a = document.createElement("a");
    a.href = lsePlanUrl(m); a.target = "_blank"; a.rel = "noopener noreferrer";
    a.textContent = names[m] ? "View " + names[m] + " plans" : "View data plans"; return a;
  }
  function item(m, row) {
    const id = m.toUpperCase() + ":" + row.symbol;
    const data = {symbol: id, displaySymbol: row.symbol, name: row.product ? row.name : instruments.get(id)?.leaderName || row.name, category: names[m], photo: row.photo};
    data.leaderName = row.product ? row.name : instruments.get(id)?.leaderName;
    instruments.set(id, data);
    return data;
  }
  function note(text, action, handler) {
    const block = document.createElement("div");
    block.className = "venue-note";
    block.setAttribute("role", "status");
    block.textContent = text;
    if (action) {
      const button = document.createElement("button");
      button.type = "button"; button.textContent = action; button.onclick = handler;
      block.append(button);
    }
    return block;
  }
  // How many instruments each venue holds (the archive's overview, through the engine), shown on its folder to
  // everyone, a visitor and a key without the plan included. Read at most once in six hours, as the engine keeps it;
  // a failed read leaves the folder as it was and is tried again two minutes later.
  let venueCounts = {}, countsDue = 0, countsReading = false;
  const grouped = n => n.toLocaleString("en-US");
  function loadCounts() {
    if (countsReading || Date.now() < countsDue) return;
    countsReading = true;
    fetch("/api/depth/counts", {cache: "no-store"}).then(r => r.ok ? r.json() : null).then(body => {
      const next = body && typeof body === "object" && Object.keys(body).length ? body : null;
      countsDue = Date.now() + (next ? 21600000 : 120000);
      if (next && JSON.stringify(next) !== JSON.stringify(venueCounts)) { venueCounts = next; renderWatchlist(); }
    }).catch(() => { countsDue = Date.now() + 120000; }).finally(() => { countsReading = false; });
  }
  function countWords(m) {
    const c = venueCounts[m];
    if (!c || !(c.instruments > 0)) return "";
    return grouped(c.instruments) + " " + names[m] + " instruments" +
      (c.contracts > 0 ? " and " + grouped(c.contracts) + " contracts" : "") + " in our archive";
  }
  const newList = view => ({view, rows: new Map(), next: null, loaded: false, loading: false, message: "", refreshed: 0});
  function refreshDue(list) {
    return Date.now() - list.refreshed >= 300000;
  }
  async function page(m, append = false) {
    const list = listings.get(m);
    if (!list || list.loading || (append && list.next == null)) return;
    list.loading = true; list.error = ""; list.retryAppend = append; renderWatchlist();
    try {
      const query = new URLSearchParams({offset: String(append ? list.next : 0), view: list.view});
      let data = await api(m + "/symbols?" + query);
      if (listings.get(m) !== list) return;
      if (append && list.revision && data.revision !== list.revision) {
        data = await api(m + "/symbols?offset=0&view=" + list.view);
        if (listings.get(m) !== list) return;
        append = false;
      }
      if (!append && list.revision && data.revision === list.revision) return;
      // Preserve appended rows on an unchanged first page of an unversioned catalogue.
      if (!append && list.paged && !data.revision &&
          data.next === list.firstNext && JSON.stringify(data.items) === list.firstPage) return;
      list.paged = append;
      if (!append && !data.revision) {
        list.firstPage = JSON.stringify(data.items);
        list.firstNext = data.next;
      }
      if (!append) list.rows.clear();
      for (const row of data.items) {
        const ins = item(m, row);
        list.rows.set(ins.symbol, ins);
      }
      list.session = data.session; list.revision = data.revision;
      list.next = data.next; list.loaded = true;
    } catch (e) { if (listings.get(m) === list) list.error = e.message; }
    finally {
      if (listings.get(m) === list) {
        list.loading = false; list.refreshed = Date.now(); renderWatchlist();
      }
    }
  }
  function cmeView(list) {
    const bar = document.createElement("div"), select = document.createElement("select");
    bar.className = "cme-list-view"; select.id = "cme-list-view";
    select.setAttribute("aria-label", "CME contract list");
    select.add(new Option("Volume leaders", "leaders")); select.add(new Option("All contracts", "all"));
    select.value = list.view;
    select.onchange = () => { listings.set("cme", newList(select.value)); void page("cme"); };
    bar.append(select);
    if (list.view === "leaders" && list.session) {
      const date = document.createElement("time");
      date.dateTime = list.session;
      date.textContent = new Intl.DateTimeFormat("en-GB", {day:"numeric", month:"short", timeZone:"UTC"})
        .format(new Date(list.session + "T12:00:00Z"));
      date.title = "Ranked by contracts traded in the CME session of " + list.session;
      bar.append(date);
    }
    return bar;
  }
  function folders(parent, rowBuilder) {
    if (state.hosted) return;
    loadCounts();
    for (const [m, name] of Object.entries(names)) {
      let list = listings.get(m);
      if (!list) {
        list = newList(m === "cme" ? "leaders" : "all");
        listings.set(m, list);
      }
      const expanded = !!state.groupsOpen[name];
      const head = document.createElement("button"), caret = document.createElement("span");
      head.type = "button"; head.className = "wgroup venue-folder"; head.dataset.venue = m;
      head.setAttribute("aria-expanded", String(expanded)); head.setAttribute("aria-label", name);
      caret.className = "wcaret"; caret.textContent = expanded ? "▾" : "▸"; head.append(caret, name);
      const held = countWords(m);
      if (held) {
        const count = document.createElement("span");
        count.className = "wcount"; count.textContent = grouped(venueCounts[m].instruments);
        const planless = checked && !rights[m]?.levels.includes(1) && !accessErrors[m];
        head.title = held + "." + (planless ? " Charts and prices need a " + names[m] + " plan." : "");
        head.setAttribute("aria-label", name + ", " + grouped(venueCounts[m].instruments) + " instruments");
        head.append(count);
      }
      head.onclick = () => {
        state.groupsOpen[name] = !expanded;
        if (!state.lseConfigured && state.provider === "lse") {
          if (typeof guestMarkets !== "undefined") guestMarkets.folder(m, !expanded);
          if (!expanded) localStorage.setItem("lse.browseMarkets", m);
          else if (localStorage.getItem("lse.browseMarkets") === m) localStorage.setItem("lse.browseMarkets", "sidebar");
        }
        if (!expanded && (!list.loaded || refreshDue(list))) void page(m);
        else renderWatchlist();
      };
      parent.append(head);
      if (!expanded) continue;
      if (m === "cme") parent.append(cmeView(list));
      if (state.lseConfigured && checked && !rights[m]?.levels.includes(1) && !accessErrors[m]) {
        const held = countWords(m);
        const notice = note((held ? held + ". " : "") + "Live " + name + " data requires a paid " + name + " plan.");
        notice.append(note("", "Connect " + lseKeyName(m), () => showLseKeyDialog(m)), planLink(m)); parent.append(notice);
      }
      const issue = () => list.needKey
        ? note(list.message, "Add " + lseKeyName(m), () => showLseKeyDialog(m))
        : note(list.message, "Retry", () => choose(list.denied));
      for (const ins of list.rows.values()) {
        const row = rowBuilder(ins);
        row.tabIndex = 0; row.setAttribute("role", "button"); row.setAttribute("aria-label", ins.displaySymbol + " · " + name);
        row.onkeydown = e => { if (e.target === row && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); row.click(); } };
        parent.append(row);
        if (ins.symbol === list.denied && list.message) parent.append(issue());
      }
      if (list.message && !list.rows.has(list.denied)) parent.append(issue());
      if (list.loading) parent.append(note("Loading instruments…"));
      else if (list.error) parent.append(note(list.error, "Retry", () => page(m, list.retryAppend)));
      else if (list.next != null) parent.append(note("", "Load more", () => page(m, true)));
      else if (list.loaded && !list.rows.size) parent.append(note("No current instruments on this page."));
      else if (!list.loaded) queueMicrotask(() => { if (state.groupsOpen[name] && !list.loading) void page(m); });
    }
  }
  async function search(text) {
    const exact = split(text), ticket = generation;
    const venues = exact ? [exact[1].toLowerCase()] : Object.keys(names);
    const pages = await Promise.all(venues.map(async m => {
      try {
        const d = await api(m + "/symbols?view=search&q=" + encodeURIComponent(exact ? exact[2] : text));
        return ticket === generation ? d.items.slice(0, 15).map(r => item(m, r)) : [];
      } catch { return []; }
    }));
    return pages.flat();
  }
  function rememberChart(id, interval) {
    const venue = split(id)?.[1].toLowerCase();
    if (!venue) return;
    try { localStorage.setItem("lse.exchange-chart." + venue, JSON.stringify({symbol: id, interval})); }
    catch { /* Chart preferences are optional. */ }
  }
  function rememberedChart(venue) {
    try {
      const saved = JSON.parse(localStorage.getItem("lse.exchange-chart." + venue));
      if (split(saved?.symbol)?.[1].toLowerCase() === venue) return saved;
    } catch { /* A missing or malformed preference falls back to the catalogue. */ }
  }
  async function openingChart(venue, exclude = "") {
    const saved = !exclude && rememberedChart(venue);
    if (saved) return saved;
    const view = venue === "cme" ? "leaders" : "all";
    const data = await api(venue + "/symbols?view=" + view);
    const first = data.items.find(row => venue.toUpperCase() + ":" + row.symbol !== exclude);
    if (!first) throw new Error("No instruments returned for " + names[venue] + ".");
    return {symbol: item(venue, first).symbol};
  }
  async function choose(id) {
    const match = split(id), ticket = ++pick, m = match[1].toLowerCase();
    let needKey = false;
    try {
      const [a] = await Promise.all([api("access"), state.providerReady?.catch(() => {})]);
      if (ticket !== pick || state.provider !== "lse") return;
      rights = a.markets; accessErrors = a.errors || {}; checked = true;
      if (accessErrors[m]) throw new Error("Could not verify " + names[m] + " access. " + accessErrors[m].message);
      if (!rights[m]?.levels.includes(1)) {
        needKey = true;
        throw new Error("Connect your " + lseKeyName(m) + " to open this chart.");
      }
      const l = listings.get(m);
      if (l) { l.denied = ""; l.message = ""; }
      setSymbol(id, true);
    } catch (e) {
      if (ticket !== pick || state.provider !== "lse") return;
      state.groupsOpen[names[m]] = true;
      renderWatchlist();
      const l = listings.get(m);
      if (l) { l.denied = id; l.message = e.message; l.needKey = needKey; renderWatchlist(); }
      el("symbol").value = state.symbol || "";
      status(e.message);
    }
  }
  function stop() {
    ++visit; feed?.abort(); clearTimeout(retryTimer); clearTimeout(paint); clearInterval(sampleTimer); clearInterval(freshnessTimer);
    activeBook = null;
    resetInspection();
  }
  function feedback(text = "", retry) {
    if (el("depth-status").textContent !== text) el("depth-status").textContent = text;
    el("depth-retry").hidden = !retry; el("depth-retry").onclick = retry || null;
  }
  function resetInspection() {
    frozen = null; pageOffset = 0; drawnActivity = null;
    el("depth-pause").textContent = "Pause";
    el("depth-events").parentElement.parentElement.scrollTop = 0;
  }
  function freeze() {
    if (!frozen && activeBook) {
      const a = activeBook.activity;
      frozen = {rows: a.recent(), total: a.total};
      el("depth-pause").textContent = "Resume";
    }
  }
  function inspectPage(move) {
    if (!activeBook) return;
    freeze();
    const lastPage = Math.max(0, Math.floor((frozen.rows.length - 1) / pageSize)) * pageSize;
    pageOffset = Math.max(0, Math.min(lastPage, pageOffset + move * pageSize));
    el("depth-events").parentElement.parentElement.scrollTop = 0;
    showFlow(activeBook);
  }
  function showFlow(book) {
    const activity = book.activity, view = frozen || activity;
    const total = view.total, length = frozen ? frozen.rows.length : activity.length;
    if (view === drawnActivity && total === drawnTotal && pageOffset === drawnOffset) return;
    drawnActivity = view; drawnTotal = total; drawnOffset = pageOffset;
    const rows = frozen ? frozen.rows.slice(pageOffset, pageOffset + pageSize) : activity.recent(0, pageSize);
    const range = el("depth-range");
    range.textContent = rows.length ? (total - pageOffset - rows.length + 1).toLocaleString() + "–" +
      (total - pageOffset).toLocaleString() + " of " + total.toLocaleString() : "Waiting for updates";
    range.title = "History for this subscription · Latest " + activity.capacity.toLocaleString() + " changes";
    el("depth-pause").disabled = !length;
    el("depth-newer").disabled = !pageOffset;
    el("depth-older").disabled = pageOffset + rows.length >= length;
    const body = el("depth-events"), frag = document.createDocumentFragment();
    for (const e of rows) {
      const tr = document.createElement("tr"), first = tr.insertCell(), event = document.createElement("span");
      if (e.sequence != null) tr.dataset.sequence = String(e.sequence);
      const side = e.side === "B" ? "Bid" : e.side === "A" ? "Ask" : "";
      event.textContent = side ? e.action + " · " + side : e.action;
      if (side) event.className = e.side === "B" ? "depth-bid" : "depth-ask";
      first.append(event);
      if (e.id) {
        const id = document.createElement("small");
        id.textContent = e.id; id.className = "depth-order-id"; first.append(id);
      }
      tr.insertCell().textContent = e.price == null ? "—" : ExchangeBook.format(e.price);
      const size = tr.insertCell();
      size.textContent = book.level === 2 ? (e.beforeSize ?? "—") + " → " + (e.size ?? "—") : e.size ?? "—";
      if (book.level === 2 && (e.beforeCount != null || e.count != null)) {
        const count = document.createElement("small");
        count.textContent = (e.beforeCount ?? "—") + " → " + (e.count ?? "—") + " orders";
        size.append(count);
      }
      const time = tr.insertCell();
      if (e.time != null) {
        const stamp = new Date(Number(e.time / 1000000n)).toISOString();
        time.textContent = stamp.slice(11, 23);
        time.title = stamp.slice(0, 19) + "." + String(e.time % 1000000000n).padStart(9,"0") + " UTC";
      } else time.textContent = "—";
      frag.append(tr);
    }
    body.replaceChildren(frag);
  }
  function showRows(book) {
    showFlow(book);
    const bids = book.level === 3 ? book.priceLevels("B", 10) : book.rows("B");
    const asks = book.level === 3 ? book.priceLevels("A", 10) : book.rows("A");
    for (const [id, value] of [["depth-best-bid",bids[0]?.price],["depth-best-ask",asks[0]?.price],
        ["depth-spread",bids[0] && asks[0] ? asks[0].price-bids[0].price : null]]) {
      const text = value == null ? "—" : ExchangeBook.format(value);
      if (el(id).textContent !== text) el(id).textContent = text;
    }
    if (book.level === 3) {
      drawQueue(book, bids, asks);
      return bids.length + asks.length;
    }
    const sides = [[el("depth-bids"), bids], [el("depth-asks"), asks]];
    const detail = book.level !== 1 || sides.some(([, rows]) => rows.some(r => r.count != null));
    for (const th of panel.querySelectorAll(".depth-detail")) th.hidden = !detail;
    let count = 0;
    for (const [body, rows] of sides) {
      const frag = document.createDocumentFragment();
      const max = Math.max(1,...rows.map(row=>row.size));
      for (const row of rows) {
        const tr = document.createElement("tr");
        tr.style.setProperty("--depth-fill", Math.round(100*row.size/max)+"%");
        tr.insertCell().textContent = ExchangeBook.format(row.price);
        tr.insertCell().textContent = row.size.toLocaleString();
        if (detail) tr.insertCell().textContent = row.count ?? "—";
        frag.append(tr); count++;
      }
      body.replaceChildren(frag);
    }
    return count;
  }
  const priceKey = row => row.side + "/" + row.price;
  const sideName = side => side === "B" ? "Bid" : "Ask";
  const priceName = row => sideName(row.side) + " " + ExchangeBook.format(row.price);
  function inspectPrice(key) {
    queuePrice = key;
    queueLimit = 40;
    if (activeBook) drawQueue(activeBook);
  }
  function drawLevels(body, levels) {
    // Keep each price's button (and its keyboard focus) when only the quantities change.
    const existing = new Map(Array.from(body.rows, tr => [tr.dataset.price, tr]));
    levels.forEach((row, index) => {
      const key = priceKey(row);
      let tr = existing.get(key);
      if (!tr) {
        tr = document.createElement("tr");
        tr.dataset.price = key;
        const side = tr.insertCell(), price = tr.insertCell(), button = document.createElement("button");
        side.className = price.className = row.side === "B" ? "depth-bid" : "depth-ask";
        side.textContent = sideName(row.side);
        button.type = "button";
        button.textContent = ExchangeBook.format(row.price);
        button.setAttribute("aria-label", "Inspect " + priceName(row));
        price.append(button);
        tr.insertCell();
        tr.insertCell();
        tr.onclick = () => inspectPrice(key);
      }
      existing.delete(key);
      tr.cells[2].textContent = row.count.toLocaleString();
      tr.cells[3].textContent = row.size.toLocaleString();
      tr.toggleAttribute("data-selected", key === queuePrice);
      tr.querySelector("button").setAttribute("aria-pressed", String(key === queuePrice));
      if (body.rows[index] !== tr) body.insertBefore(tr, body.rows[index] || null);
    });
    for (const tr of existing.values()) tr.remove();
  }
  function drawQueue(book, bids = book.priceLevels("B", 10), asks = book.priceLevels("A", 10)) {
    const select = el("depth-price"), entries = [...bids, ...asks];
    if (!queuePrice && entries.length) queuePrice = priceKey(entries[0]);
    let entry = entries.find(row => priceKey(row) === queuePrice);
    if (!entry && queuePrice) {
      const [side, price] = queuePrice.split("/");
      entry = {side, price:BigInt(price)};
      entries.push(entry);
    }
    const keys = entries.map(priceKey).join("|");
    if (select.dataset.options !== keys) {
      select.dataset.options = keys;
      select.replaceChildren(...entries.map(row => new Option(priceName(row), priceKey(row))));
    }
    select.disabled = !entry;
    select.value = queuePrice;
    drawLevels(el("depth-ladder-asks"), asks.slice(0, 5).reverse());
    drawLevels(el("depth-ladder-bids"), bids.slice(0, 5));

    const orders = entry && book.phase === "ready" ? book.queue(entry.side, entry.price) : [];
    const total = orders.reduce((sum, order) => sum + order.size, 0);
    const unit = quantityUnit();
    const known = book.whole || !book.relay;
    el("depth-queue-note").textContent = book.phase !== "ready" ? "Waiting for the book snapshot…"
      : !entry ? (known ? "No resting orders" : "Waiting for individual orders")
      : orders.length.toLocaleString() + (known ? " resting " : " observed ") + (orders.length === 1 ? "order" : "orders")
        + " · " + total.toLocaleString() + " " + (total === 1 ? unit.slice(0, -1) : unit);
    const body = el("depth-queue-orders"), shown = Math.min(queueLimit, orders.length);
    for (let i = 0; i < shown; i++) {
      const order = orders[i], tr = body.rows[i] || body.insertRow();
      const id = tr.cells[0] || tr.insertCell(), size = tr.cells[1] || tr.insertCell();
      if (id.textContent !== order.id) id.textContent = order.id;
      const quantity = order.size.toLocaleString();
      if (size.textContent !== quantity) size.textContent = quantity;
    }
    while (body.rows.length > shown) body.deleteRow(-1);
    el("depth-queue-more").hidden = orders.length <= queueLimit;
  }
  function quantityUnit(){
    if(dataSource==="rithmic" || (dataSource==="lse" && market==="cme") || market==="GLBX.MDP3")return "contracts";
    if((dataSource==="lse" && market==="nasdaq") || market==="XNAS.ITCH")return "shares";
    return "units";
  }
  // CME Level 3 from London Strategic Edge holds every resting order once the exchange host has handed the book over:
  // at the join when it knows the contract's book, or later in the stream as a snapshot marked restated. Until then
  // the panel holds only the orders seen since it opened, and its words say so.
  function wording(book) {
    const whole = !!(book && book.relay && book.whole);
    const cme = level === 3 && !sampleLevel && market === "cme" && !whole;
    const observed = cme && dataSource === "lse";
    for (const [id,label] of [["depth-best-bid",observed?"Highest seen bid":"Best bid"],["depth-spread",observed?"Observed gap":"Spread"],["depth-best-ask",observed?"Lowest seen ask":"Best ask"]]) {
      const cell = el(id).previousElementSibling;
      if (cell.textContent !== label) cell.textContent = label;
    }
    let explain = level === 3
      ? (cme ? "Individual orders observed since opening this book" : "Individual resting orders")
      : level === 2 ? "Resting buy and sell quantity at each price" : "Best bid and ask";
    if (level === 1 && !availableLevels.includes(3)) explain += " · Individual orders require Level 3";
    if (el("depth-explain").textContent !== explain) el("depth-explain").textContent = explain;
    // For checks and styles: what the Level 3 rows are (every resting order, or those seen so far while the book is on its way).
    panel.dataset.book = level === 3 ? (cme ? (book && book.pending ? "pending" : "observed") : "whole") : "";
  }
  async function listen(attempt = 0) {
    stop();
    const ticket = visit, controller = new AbortController(), book = new ExchangeBook(level, {relay: dataSource === "lse" && market === "cme"});
    activeBook = book;
    if (sampleLevel) {
      const sample = new SampleDepth(level);
      for (const frame of sample.snapshot()) book.apply(frame);
      const step = () => {
        if (ticket !== visit) return;
        book.apply(sample.next()); showRows(book);
      };
      step();
      feedback("Simulated updates · Fictional prices and orders");
      sampleTimer = setInterval(step, 425);
      return;
    }
    feed = controller;
    showRows(book);
    feedback("Waiting for the exchange snapshot…");
    let queued = false, gotSnapshot = false, visibleCount = 0;
    const deadline = setTimeout(() => { if (!gotSnapshot) controller.abort(); }, dataSource==="lse"?20000:30000);
    function reportReadyBook() {
      if (visit !== ticket || book.phase !== "ready") return;
      const time = book.lastEvent ? new Date(book.lastEvent).toISOString().replace("T", " ").slice(0, 19) + " UTC" : "";
      if (visibleCount || book.activity.length) {
        const recent = book.lastEvent && Date.now() - book.lastEvent < 30000;
        const stateLabel = dataSource === "lse" ? "Live subscription"
          : recent ? "Receiving book updates" : time ? "No recent book updates" : "Book snapshot received";
        feedback(stateLabel + (time ? " · Last exchange event " + time : ""));
      } else {
        feedback(level === 3 && market === "cme" && !(book.relay && book.whole)
          ? "Subscribed · Waiting for individual order events" : "Subscribed · Empty exchange snapshot");
      }
    }
    function render() {
      queued = false;
      if (visit !== ticket || book.phase !== "ready") return;
      visibleCount = showRows(book);
      wording(book);
      reportReadyBook();
    }
    if (dataSource !== "lse") freshnessTimer = setInterval(reportReadyBook, 5000);
    try {
      const params = new URLSearchParams({symbol, level: String(level)});
      const path = dataSource==="lse" ? "/api/depth/"+market+"/stream" : "/api/market-data/"+dataSource+"/book";
      if(dataSource!=="lse")params.set("market",market);
      const response = await fetch(path + "?" + params, {signal: controller.signal, cache: "no-store"});
      if (!response.ok) {
        const body = await response.json().catch(() => null);
        const e = new Error(typeof body?.detail === "string" ? body.detail : `Unable to open the feed (HTTP ${response.status}).`);
        e.retry = response.status >= 500; throw e;
      }
      const reader = response.body.getReader(), decoder = new TextDecoder();
      let buffer = "";
      while (true) {
        const chunk = await reader.read();
        if (chunk.done) throw new Error("The exchange closed the stream.");
        buffer += decoder.decode(chunk.value, {stream: true});
        let ending;
        while ((ending = buffer.indexOf("\n")) >= 0) {
          const line = buffer.slice(0, ending); buffer = buffer.slice(ending + 1);
          if (!line.trim()) continue;
          if (ticket !== visit) return;
          const m = JSON.parse(line, (key, val, context) =>
            typeof val === "number" && !Number.isSafeInteger(val) && context?.source ? context.source : val);
          if (m.type === "terminal_error") { const e = new Error(m.message); e.retry = m.retry; throw e; }
          if (m.symbol && m.symbol !== symbol) continue;
          book.apply(m);
          // A book restated in the stream is gathered aside and swapped in at its end: the page keeps its rows.
          if (m.type === "snapshot_begin" && !book.staged) {
            resetInspection(); showRows(book); wording(book); feedback("Receiving the exchange snapshot…");
          }
          if (book.phase === "ready") {
            gotSnapshot = true;
            if (!queued) { queued = true; paint = setTimeout(render, 100); }
          }
        }
      }
    } catch (err) {
      if (ticket !== visit) return;
      controller.abort(); clearTimeout(paint); clearInterval(freshnessTimer);
      book.reset(); resetInspection(); showRows(book);
      const message = err.name === "AbortError" ? "The exchange snapshot timed out." : err.message;
      if (err.retry === false || dataSource !== "lse") feedback(message, () => listen());
      else {
        feedback(message + " Reconnecting…", () => listen());
        const retry = gotSnapshot ? 0 : attempt;
        retryTimer = setTimeout(() => listen(retry + 1), Math.min(10000, 1000 * 2 ** Math.min(retry, 4)));
      }
    } finally { clearTimeout(deadline); }
  }
  function sync(id, force = false) {
    if (!ready) return;
    const chartVisible = el("rail-markets").classList.contains("active") && !el("charts").classList.contains("hidden");
    const match = state.provider === "lse" && split(id);
    const target = personalMarkets.selection(state.provider,id);
    const m=target?.market || (match?match[1].toLowerCase():""), sy=target?.symbol || (match?match[2]:"");
    const source=target?.source||"lse";
    const levels=source==="lse"?(rights[m]?.levels||[]):(target?.levels||[]);
    const canOpen=!state.hosted && (chartVisible || (personalMarkets.isPinned() && marketsMainShowing()));
    const shown=canOpen&&open&&levels.length>0&&!document.hidden;
    const button=el("order-book-open");
    button.classList.toggle("hidden",!canOpen);button.setAttribute("aria-expanded",String(shown));
    const instrumentChanged = m !== market || sy !== symbol || source !== dataSource;
    const changed=instrumentChanged||shown!==!panel.hidden||levels.join()!==availableLevels.join();
    dataSource=source;availableLevels=levels;
    if (changed || levels.includes(3)) { sampleLevel = 0; previewLevel = 3; }
    market = m; symbol = sy;
    if(instrumentChanged){queuePrice="";queueLimit=40;}
    if (!changed && !force) return;
    stop(); panel.hidden = !shown;
    el("depth-plan").hidden = true;
    if (!shown) return;
    const plans = el("depth-plan").querySelector("a");
    plans.hidden = source !== "lse";
    if (source === "lse") { plans.href = lsePlanUrl(m); plans.textContent = "View " + names[m] + " plans"; }
    const previous = choices.get(m);
    level = sampleLevel || (levels.includes(previous) ? previous : Math.max(...levels));
    el("depth-demo-mode").hidden = source!=="lse" || levels.includes(3);
    el("depth-demo-label").hidden = !sampleLevel; el("depth-return").hidden = !sampleLevel;
    el("depth-preview").hidden = !!sampleLevel; el("depth-preview").textContent = "Try simulated Level " + previewLevel;
    el("depth-l1").hidden = !!sampleLevel;
    panel.dataset.level = String(level);
    el("depth-symbol").textContent = sampleLevel ? "Practice instrument" : symbol + " · " + (names[market]||market);
    el("depth-provider").textContent=sampleLevel?"Simulation":(target?.title || (m==="cme" && level>1?"CME via LSE":"London Strategic Edge"))+" · "+(personalMarkets.isPinned()?"Pinned instrument":"Following chart");
    el("depth-queue").hidden=level!==3;
    el("depth-map-ladder").hidden=level!==3;
    for(const th of panel.querySelectorAll(".depth-qty"))th.textContent=quantityUnit().replace(/^./,s=>s.toUpperCase());
    for (const n of [1, 2, 3]) {
      const btn = el("depth-l" + n);
      const locked = !sampleLevel && !levels.includes(n);
      btn.classList.toggle("depth-locked", locked);
      btn.setAttribute("aria-label", btn.textContent + (locked ? " · plan required" : ""));
      btn.title = locked ? (names[m]||m) + " Level " + n + " requires additional market access" : btn.textContent;
      btn.setAttribute("aria-pressed", String(n === level));
    }
    el("depth-flow").hidden = level < 2;
    el("depth-flow-title").textContent = level === 2 ? "Changes by price" : "Live order activity";
    el("depth-event-header").textContent = level === 2 ? "Change" : "Order";
    for (const th of panel.querySelectorAll(".depth-detail")) {
      th.textContent = level === 3 ? "Order ID" : "Count";
      th.title = level === 3 ? "Exchange order ID" : "Orders at this price";
    }
    wording(null);
    void listen();
  }
  function reveal(){open=true;sync(activeGridSymbol()||state.symbol,true);}
  function showLevel3(id, venue, contract, source) {
    const alreadyOpen = open && !panel.hidden && level === 3 && !sampleLevel && market === venue && symbol === contract && dataSource === source;
    choices.set(venue, 3);
    sampleLevel = 0;
    open = true;
    sync(id, !alreadyOpen);
    if (panel.hidden) throw new Error("Choose the instrument in Markets to open its Level 3 book.");
  }
  async function openChartRequest(request, stillHere, signal) {
    const {venue, symbol:requested} = request;
    const name = names[venue];
    if (!name) throw new Error("Choose a supported exchange for this chart.");
    if (!state.lseConfigured) throw new Error("Connect the " + name + " market-data account to open its chart.");
    const current = () => activeGridSymbol() || state.symbol;
    const start = current(), provider = state.provider, account = generation, revision = state.lseConnectionRevision;
    const page = () => document.querySelector(".rail-btn.active")?.id;
    const fromPage = page(), fromInterval = state.timeframe;
    const initialBook = personalMarkets.selection(provider, start);
    const active = () => stillHere() && !signal?.aborted && revision === state.lseConnectionRevision && account === generation;
    const atStart = () => active() && current() === start && state.provider === provider && state.timeframe === fromInterval &&
      page() === fromPage && personalMarkets.selection(provider, start) === initialBook;
    const access = await api("access", {signal});
    if (!atStart()) return;
    const levels = access.markets?.[venue]?.levels || [];
    const accessProblem = access.errors?.[venue]?.message;
    if (!levels.length && !accessProblem) throw new Error("This connection needs " + name + " chart data to open the requested instrument.");
    const offered = tfOffered(state.providers.find(p => p.name === "lse"));
    const interval = offered.includes(fromInterval) ? fromInterval : tfNearest(fromInterval, offered);
    const preferred = provider === "lse" && split(start)?.[1].toLowerCase() === venue ? start : rememberedChart(venue)?.symbol;
    const query = requested || split(preferred)?.[2];
    let id;
    if (query) {
      const result = await api(venue + "/symbols?view=search&q=" + encodeURIComponent(query), {signal});
      if (!atStart()) return;
      const rows = result.items.filter(r => !r.expires || r.expires > Date.now() / 1000);
      const row = rows.find(r => r.symbol === query) || (requested && rows.find(r => r.root === query));
      if (row) id = item(venue, row).symbol;
      else if (requested) throw new Error("Could not find " + name + ":" + requested + " in the current contract directory.");
    }
    if (!id) id = (await openingChart(venue, preferred)).symbol;
    // Stage real candles before switching. A stale saved contract can be replaced by a current leader.
    async function candles(symbol) {
      const key = ["lse", symbol, interval].join("|");
      if (state.candleKey === key && state.candleData.length) return null;
      const indicators = indicatorQuery();
      const response = await fetch("/api/candles?" + new URLSearchParams({provider:"lse",symbol,timeframe:interval,limit:"5000",indicators}), {signal});
      const body = await response.clone().json();
      if (!response.ok && [401,403,429].includes(response.status))
        throw new Error(typeof body.detail === "string" ? body.detail : "The connection could not load " + symbol + ".");
      if (!response.ok || !body.candles?.length) return false;
      return {key, indicators, response};
    }
    if (!atStart()) return;
    let prepared = await candles(id);
    if (!atStart()) return;
    if (prepared === false && !requested) {
      id = (await openingChart(venue, id)).symbol;
      if (!atStart()) return;
      prepared = await candles(id);
      if (!atStart()) return;
    }
    if (prepared === false) throw new Error("No " + interval + " candles were available for " + id + ".");
    if (!el("rail-markets").classList.contains("active") || el("charts").classList.contains("hidden")) el("rail-markets").click();
    const grid = window.LSEChart?.layoutStore;
    if (grid && grid.get().layout !== "1x1") grid.setLayout("1x1");
    if (provider !== "lse") {
      state.lastDataProvider = "lse";
      await switchProvider("lse", {symbol:id, interval, item:prepared});
    } else if (current() !== id || prepared) {
      await setSymbol(id, true, prepared);
    }
    if (!active() || current() !== id || state.provider !== "lse" || page() !== "rail-markets" || state.timeframe !== interval) return;
    if (state.candleKey !== ["lse", id, interval].join("|") || !state.candleData.length)
      throw new Error("The " + id + " chart did not finish loading.");
    let book = "", bookLevel = 0;
    if (request.level === 3) {
      if (personalMarkets.isPinned() && personalMarkets.selection("lse", id) !== initialBook) return;
      if (!state.hosted) {
        rights = access.markets || {}; accessErrors = access.errors || {}; checked = true;
        personalMarkets.followChart();
        sampleLevel = 0;
      }
      if (accessProblem) book = "Level 3 access could not be verified. " + accessProblem;
      else if (!levels.includes(3)) book = name + " Level 3 requires additional access on this connection.";
      else if (state.hosted) book = "The live Level 3 book is available in the desktop Terminal.";
      else {
        showLevel3(id, venue, split(id)[2], "lse");
        bookLevel = 3;
        book = "The Level 3 book is open for " + id + ".";
      }
      if (!bookLevel && !state.hosted) sync(id, true);
    }
    return {symbol:id, venue, level:bookLevel, book};
  }
  async function openOrderMap(requested, stillHere) {
    if (state.hosted) throw new Error("Live Level 3 order maps are available in the desktop Terminal.");
    const current = () => activeGridSymbol() || state.symbol || "";
    const start = current(), provider = state.provider, account = generation;
    const target = personalMarkets.selection(provider, start);
    const match = provider === "lse" ? split(start) : null;
    let venue = target?.market || match?.[1]?.toLowerCase() || "";
    let contract = target?.symbol || match?.[2] || "";
    const source = target?.source || "lse";
    if (requested && requested !== contract.toUpperCase() && requested !== (venue + ":" + contract).toUpperCase()) {
      if (source !== "lse" || provider !== "lse" || personalMarkets.isPinned())
        throw new Error("Choose " + requested + " as the order book source to open its Level 3 map.");
      const qualified = split(requested);
      if (qualified) venue = qualified[1].toLowerCase();
      if (!names[venue]) throw new Error("Select an exchange chart or choose an order book source first.");
      contract = qualified ? qualified[2] : requested;
    }
    if (!venue || !contract) throw new Error("Select an exchange chart or choose an order book source with Level 3 data.");
    const access = source === "lse" ? await api("access") : null;
    const levels = access ? access.markets?.[venue]?.levels : target?.levels;
    if (!stillHere() || account !== generation || current() !== start || provider !== state.provider || personalMarkets.selection(provider, start) !== target) return;
    if (access?.errors?.[venue]) throw new Error("The Terminal could not verify " + names[venue] + " depth access. " + access.errors[venue].message);
    if (!levels?.includes(3)) throw new Error("Individual orders for " + contract + " require Level 3 on this connection.");
    if (access) { rights = access.markets; accessErrors = access.errors || {}; checked = true; }
    let id = start;
    if (requested && source === "lse" && !personalMarkets.isPinned()) {
      id = venue.toUpperCase() + ":" + contract;
      if (id !== start) {
        const found = await search(id);
        if (!stillHere() || account !== generation || current() !== start || provider !== state.provider || personalMarkets.isPinned()) return;
        if (!found.some(row => row.symbol === id)) throw new Error("Could not find " + id + " on this connection.");
        await setSymbol(id, true);
        if (!stillHere() || account !== generation || current() !== id || provider !== state.provider) return;
      }
    }
    if (!el("rail-markets").classList.contains("active") || el("charts").classList.contains("hidden")) el("rail-markets").click();
    showLevel3(id, venue, contract, source);
    const overlay = source === "lse" && depthMap.openForBook(id, venue, contract, levels);
    return "Opened " + contract + "’s Level 3 order book" + (overlay ? " and chart depth map." : ".") + " Select a price to see its individual orders.";
  }
  // What the assistant is told of the Level 3 book open now, when the person's words are about it: the replay of the
  // session's biggest one-second move of the mid, measured here from the book's own events. The model's tools run on
  // the service and cannot see this window; without this it can only tell the person to look for themselves.
  const bookTalk = /\b(?:level[ -]?3|l3|order[ -]?(?:book|flow|map)|book|resting|orders?|mid(?:[ -]?price)?|quotes?|spread|bids?|asks?|offers?|queues?|depth|trades?|fills?|pulled|cancel\w*|liquidity|tape|replay)\b/i;
  // A message that is work on the live Level 3 book open now (ChatCharts.aboutBook): the chat sends it to the model
  // as an ordinary turn with the replay, never as a drawing for the chart.
  function sessionWork(text) {
    return !!activeBook && activeBook.level === 3 && !sampleLevel && ChatCharts.aboutBook(text);
  }
  function sessionBrief(text) {
    const book = activeBook;
    if (!book || book.level !== 3 || sampleLevel || !bookTalk.test(String(text))) return "";
    try {
      const name = dataSource === "lse" && names[market] ? market.toUpperCase() + ":" + symbol : symbol;
      return ExchangeBook.replayText(book.replay(), name, quantityUnit()).slice(0, 6000) + "\n";
    } catch { return ""; }
  }
  function showTrading() {
    if (!open || el("order-book-open").classList.contains("hidden")) return;
    open = false; sync(activeGridSymbol() || state.symbol);
  }
  function reset() {
    ++generation; ++pick; listings.clear(); instruments.clear(); board.clear(); choices.clear(); rights = {}; accessErrors = {}; checked = false;
    queuePrice = ""; queueLimit = 40;
    sync(null, true);
    if (state.lseConfigured) {
      const ticket = generation;
      api("access").then(a => { if (ticket === generation) { rights = a.markets; accessErrors = a.errors || {}; checked = true; if (state.provider === "lse") renderWatchlist(); sync(activeGridSymbol() || state.symbol, true); } }).catch(() => {});
    }
  }
  function action(text, click) {
    const button = document.createElement("button");
    button.type = "button"; button.textContent = text; button.onclick = click;
    return button;
  }
  function feedSettings() {
    const group = document.createElement("section"); group.className = "venue-settings";
    group.setAttribute("aria-label","Exchange feeds");
    const title = document.createElement("h3"); title.textContent = "Exchange feeds"; group.append(title);
    const rows = {};
    for (const [m,name] of Object.entries(names)) {
      const row = document.createElement("div"); row.className = "venue-setting"; row.dataset.feed = m;
      const label = document.createElement("div"), heading = document.createElement("strong"), info = document.createElement("small");
      heading.textContent = name; info.textContent = state.lseConfigured ? "Checking access…" : "No key connected";
      label.append(heading,info);
      const actions = document.createElement("div"); actions.className = "venue-controls";
      const connect = action("Add " + name + " key", () => showLseKeyDialog(m));
      const remove = action("Remove " + name + " key",async () => {
        remove.disabled = true;
        try {
          const r = await fetch("/api/market-account/key/" + m,{method:"DELETE"});
          if (!r.ok) throw new Error((await r.json()).detail || "Could not remove this key.");
          sessionStorage.setItem("lse-show-feeds","1"); location.reload();
        } catch(e) { info.textContent = e.message; remove.disabled = false; }
      });
      remove.hidden = true;
      info.setAttribute("role", "status");
      actions.append(connect,remove);
      row.append(label,actions);
      group.append(row);
      rows[m] = {connect,remove,info};
    }
    if (state.lseConfigured) fetch("/api/market-account/feeds",{cache:"no-store"}).then(async r=>{
      if (!r.ok) throw new Error();
      const settings = await r.json();
      for (const [m,row] of Object.entries(rows)) {
        const feed = settings[m];
        row.connect.textContent = (feed.source === "exchange" ? "Change " : "Add ") + names[m] + " key";
        row.remove.hidden = feed.source !== "exchange";
        row.info.textContent = feed.error || (feed.levels.length
          ? (feed.source === "exchange" ? "Exchange key" : "Account key") + (feed.plan ? " · " + feed.plan : "") + " · " + feed.levels.map(n=>"L" + n).join(", ")
          : "No " + names[m] + " access on this key");
      }
    }).catch(()=>{ for (const row of Object.values(rows)) { row.info.textContent = "Access check unavailable"; } });
    return group;
  }
  function setup() {
    if (ready) return; ready = true;
    const refreshFolders = () => {
      if (document.hidden || !document.hasFocus() || state.provider !== "lse" ||
          !el("watchlist").getClientRects().length || el("side").classList.contains("collapsed") ||
          el("market-search-input").value.trim()) return;
      for (const [m, list] of listings) {
        if (state.groupsOpen[names[m]] && list.loaded && !list.error && refreshDue(list)) void page(m);
      }
    };
    setInterval(refreshFolders, 60000);
    window.addEventListener("focus", refreshFolders);
    document.addEventListener("visibilitychange", refreshFolders);
    const resync = () => sync(activeGridSymbol() || state.symbol);
    const visibility = new MutationObserver(resync);
    for (const node of [rail, el("charts"), el("rail-markets")]) visibility.observe(node, {attributes: true, attributeFilter: ["class"]});
    document.addEventListener("visibilitychange", resync);
    el("order-book-open").onclick = () => {
      if(!panel.hidden){showTrading();return;}
      const id=activeGridSymbol()||state.symbol, target=personalMarkets.selection(state.provider,id);
      if(target?.levels?.length || (state.provider==="lse" && rights[split(id)?.[1]?.toLowerCase()]?.levels.length))reveal();
      else personalMarkets.sourceChooser();
    };
    el("depth-close").onclick = () => {showTrading();el("order-book-open").focus();};
    el("depth-source").onclick = personalMarkets.sourceChooser;
    el("depth-price").onchange = e => inspectPrice(e.target.value);
    el("depth-queue-more").onclick=()=>{queueLimit+=40;if(activeBook)drawQueue(activeBook);};
    const grip=el("depth-resize");
    const resize=value=>{
      const width=Math.max(270,Math.min(620,Math.round(value)));
      panel.style.setProperty("--book-width",width+"px");grip.setAttribute("aria-valuenow",String(width));
      try{localStorage.setItem("lse.book.width",String(width));}catch{}
    };
    try {resize(Number(localStorage.getItem("lse.book.width"))||370);}catch{resize(370);}
    grip.onpointerdown=e=>{
      const x=e.clientX,start=panel.offsetWidth;grip.setPointerCapture(e.pointerId);
      grip.onpointermove=ev=>resize(start+x-ev.clientX);grip.onlostpointercapture=()=>{grip.onpointermove=null;};
    };
    grip.onkeydown=e=>{if(e.key==="ArrowLeft"||e.key==="ArrowRight"){e.preventDefault();resize(panel.offsetWidth+(e.key==="ArrowLeft"?16:-16));}};
    el("depth-pause").onclick = () => {
      if (!activeBook) return;
      if (frozen) resetInspection(); else freeze();
      showFlow(activeBook);
    };
    el("depth-older").onclick = () => inspectPage(1);
    el("depth-newer").onclick = () => inspectPage(-1);
    el("depth-preview").onclick = () => {
      if (dataSource!=="lse" || !market || !rights[market]?.levels.length || rights[market].levels.includes(previewLevel)) return;
      queuePrice = ""; queueLimit = 40;
      sampleLevel = previewLevel; sync(activeGridSymbol() || state.symbol, true);
    };
    el("depth-return").onclick = () => { sampleLevel = 0; queuePrice = ""; queueLimit = 40; sync(activeGridSymbol() || state.symbol, true); };
    for (const n of [1, 2, 3]) el("depth-l" + n).onclick = () => {
      if (sampleLevel) {
        if (n >= 2 && n !== level) { sampleLevel = n; sync(activeGridSymbol() || state.symbol, true); }
        return;
      }
      const access = dataSource==="lse"?rights[market]:{levels:availableLevels,plan:market};
      if (!access?.levels.includes(n)) {
        previewLevel = n; el("depth-preview").textContent = "Try simulated Level " + n;
        const included = (access?.levels || []).map(l => "Level " + l).join(", ");
        const feature = n === 3 ? "individual orders" : "depth by price";
        el("depth-access-note").textContent = dataSource === "lse"
          ? (included ? "This " + names[market] + " key includes " + included + ". " : "") +
            "For " + feature + ", choose a " + names[market] + " plan with Level " + n + "."
          : "This feed does not provide Level " + n + " " + feature + ".";
        el("depth-plan").hidden = false;
        return;
      }
      el("depth-plan").hidden = true;
      previewLevel = 3; el("depth-preview").textContent = "Try simulated Level 3";
      if (level !== n) { choices.set(market, n); sync(activeGridSymbol() || state.symbol, true); }
    };
    el("depth-plan").append(planLink());
    reset();
  }
  return {setup, reset, sync, reveal, openChartRequest, openOrderMap, sessionBrief, sessionWork, showTrading, folders, search, choose, feedSettings, split, drawQuote, receiveQuote,
          rememberChart, openingChart,
          lookup: id => instruments.get(id), cancelPick: () => { ++pick; }};
})();
