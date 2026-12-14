"use strict";
/* A connected source's lists in words (the engine's source_listing.py adds the fields read here: a market's `kind`
   and `exchange`, a row's `photo` and `title`). None of these touches the page, so the tests run them as written. */
function sourceMarketLabel(m) { return m.name && m.name !== m.id ? m.name : m.id; }
/* The selector's groups, in the order the engine sent the markets: [[kind, [market, ...]], ...]; one group with
   an empty kind where the source says no kinds (Massive, Rithmic). */
function sourceMarketGroups(markets) {
  const groups = [];
  for (const m of markets) {
    const kind = m.kind || "";
    let group = groups.find(g => g[0] === kind);
    if (!group) groups.push(group = [kind, []]);
    group[1].push(m);
  }
  return groups;
}
/* The line under the selector: where the instruments trade, what they are, how many, and the vendor's own code
   for the people who know it ("NYSE Arca · US stocks and ETFs · 13,360 instruments · ARCX.PILLAR"). */
function sourceMarketWords(m, total) {
  if (!m) return "";
  if (!m.exchange && !m.kind) return (m.venues || []).join(", ");
  const count = Number.isFinite(total) && total > 0 ? Number(total).toLocaleString("en-US") + " instruments" : "";
  return [m.exchange, m.kind, count, m.name && m.name !== m.id ? m.id : ""].filter(Boolean).join(" · ");
}
function sourceSearchHint(m) {
  if (m?.kind === "US stocks and ETFs") return "Search ticker or company";
  if (m?.kind === "Futures") return "Search product or contract, e.g. ES";
  if (m?.kind === "US options") return "Search an underlying, e.g. AAPL.OPT";
  return "Search instruments";
}
/* A row's picture: our archive's photo of the company; for a CME contract its underlying's artwork, the same the
   LSE list shows (cmeArt is app.js's instrumentLogo, handed in so this stays testable); else none, and the
   monogram under the tile shows. */
function sourceRowLogo(row, m, dark, cmeArt) {
  const photo = row.photo?.[dark ? "dark" : "light"] || row.photo?.light || row.photo?.dark;
  if (photo) return String(photo);
  // (a spread or an option on a contract shows its first contract's underlying: "ESZ6-ESH7", "ESZ9 C2400")
  if (cmeArt && (m?.venues || []).includes("GLBX")) return cmeArt({symbol:"CME:" + String(row.symbol).split(/[-\s]/)[0]}, null, dark) || "";
  return "";
}
function sourceRowInitial(row) {
  const letter = /[A-Za-z0-9]/.exec(String(row.symbol || "").replace(/^[A-Z]:/, ""));
  return letter ? letter[0].toUpperCase() : "";
}
const personalMarkets = (() => {
  const byId = id => document.getElementById(id);
  const titles = {databento:"Databento", massive:"Massive", rithmic:"Rithmic"};
  const notes = {databento:"Exchange datasets, charts and market depth", massive:"Stocks, indices, currencies, crypto and derivatives",
    rithmic:"Futures depth and individual exchange orders"};
  let connected = new Set(), save = false, paidHistory=false, loaded = false, read, gateways = [], pin = null;
  let dialog, timer, directoryTimer, focusReturn;
  const follows = new Map();
  const node = (tag, text, cls) => {
    const n = document.createElement(tag);
    if (text != null) n.textContent = text;
    if (cls) n.className = cls;
    return n;
  };
  const button = (title, action, cls) => {
    const b = node("button",title,cls); b.type="button"; b.onclick=action; return b;
  };
  async function api(path, args) {
    const res = await fetch("/api/"+path, {cache:"no-store", ...args});
    const body = await res.json();
    if (!res.ok) {
      const error = new Error(typeof body.detail === "string" ? body.detail : "The provider could not complete this request.");
      error.status = res.status;
      throw error;
    }
    return body;
  }
  const post = data => ({method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(data)});
  async function load(force=false) {
    if (loaded && !force) return;
    if (!read) read = api("market-data").then(s => {
      connected=new Set(s.connected); save=s.remember; paidHistory=s.paid_history===true; gateways=s.gateways; loaded=true;
    }).finally(() => {read=null;});
    return read;
  }
  function logo(id) {
    const image = node("img", null, "pm-mark");
    image.src = "/assets/providers/" + id + ".png";
    image.alt = "";
    image.width = image.height = 30;
    return image;
  }
  function rows(body) {
    if (state.hosted) return;
    const block=node("div",null,"pm-cards"); body.append(csSection("DATA PROVIDERS"),block);
    for (const [id,title] of Object.entries(titles)) {
      const card=button("",() => open(id),"pm-card");
      card.dataset.vendor=id;
      const label=node("span"); label.append(node("strong",title),node("small",notes[id]));
      const side=node("span",connected.has(id)?"Manage":id==="rithmic"?"Choose feed":"Connect","pm-card-act");
      card.append(logo(id),label,side); block.append(card);
    }
    if (!loaded) load().then(() => { if (block.isConnected) renderConnScreen(true); }).catch(()=>{});
  }
  const datasetOf = symbol => String(symbol || "").split(":", 1)[0];
  const datasetAccessDenied = error => error?.status === 401 || error?.status === 403 ||
    /declin|licen[cs]e|permission|entitle|access denied|key’s dataset access/i.test(error?.message || error || "");
  const datasetMessage = "This key couldn’t access this dataset. Choose another dataset or check its permissions.";
  const savedPersonalChartKey = () => "lse.personal-chart." + lseWin.id;
  const getPreference = key => {
    try { return localStorage.getItem(key); } catch { return null; }
  };
  const setPreference = (key, value) => {
    try { if (value == null) localStorage.removeItem(key); else localStorage.setItem(key, value); }
    catch { /* The controls work without storage. */ }
  };
  let rememberedChart;
  function rememberChart(provider, symbol, interval) {
    if (!symbol || !symbol.includes(":")) return;
    const registered = follows.get(provider + "/" + symbol);
    const name = registered?.name || state.instruments.find(row => row.symbol === symbol)?.name;
    const value = JSON.stringify({provider, symbol, interval, name});
    if (value === rememberedChart) return;
    rememberedChart = value;
    setPreference(savedPersonalChartKey(), value);
  }
  function clearSavedChart() { rememberedChart = null; setPreference(savedPersonalChartKey(), null); }
  function restoreChart() {
    let chart;
    try { chart = JSON.parse(getPreference(savedPersonalChartKey())); } catch { return false; }
    if (!chart || !isPersonalChart(chart.provider) || typeof chart.symbol !== "string" ||
        !state.providers.some(row => row.name === chart.provider && row.configured !== false)) return false;
    const market = datasetOf(chart.symbol), raw = chart.symbol.slice(market.length + 1);
    if (!market || !raw || !chart.symbol.includes(":")) return false;
    const token = ++sidebarSelection;
    const restore = chart.provider === "rithmic" ? Promise.resolve(chart.symbol)
      : registerChart(chart.provider, market, {symbol:raw, name:chart.name || raw});
    restore.then(symbol => {
      if (sidebarSelection !== token || state.provider || !marketsMainShowing()) return;
      switchProvider(chart.provider, {symbol, interval:chart.interval});
    }).catch(error => {
      if (sidebarSelection !== token || state.provider || !marketsMainShowing()) return;
      clearSavedChart();
      switchProvider("lse");
      status(error.message);
    });
    return true;
  }
  function showDatasetDeclined(provider, symbol, error) {
    if (provider !== "databento" || !datasetAccessDenied(error)) return "";
    sidebarGroups.get(provider)?.declined(datasetOf(symbol));
    return datasetMessage;
  }
  const sidebarGroups = new Map();
  let sidebarReading = false, sidebarQuote = null;
  function fillMarkets(select, markets) {
    const option = m => { const o = new Option(sourceMarketLabel(m), m.id); o.title = sourceMarketWords(m) || m.id; return o; };
    const groups = sourceMarketGroups(markets);
    if (groups.length < 2 && !groups[0]?.[0]) { select.replaceChildren(...markets.map(option)); return; }
    select.replaceChildren(...groups.map(([kind, rows]) => {
      const group = document.createElement("optgroup");
      group.label = kind || "Other";
      group.append(...rows.map(option));
      return group;
    }));
  }
  function logoTile(row, m) {
    const tile = node("span", null, "wlogo");
    const dark = document.documentElement.classList.contains("dark");
    const src = sourceRowLogo(row, m, dark, typeof instrumentLogo === "function" ? instrumentLogo : null);
    if (src) {
      const image = node("img");
      image.alt = ""; image.loading = "lazy"; image.onerror = () => image.remove(); image.src = src;
      tile.append(image);
    }
    tile.append(node("span", sourceRowInitial(row), "winit"));
    return tile;
  }
  function rowName(row) {
    if (!row.name || row.name === row.symbol) return null;
    const name = node("small", row.name);
    name.title = row.title || row.name;
    return name;
  }

  function sidebarPrice(provider, symbol, last) {
    const previous = sidebarQuote;
    sidebarQuote = last && {provider, symbol, ...last};
    if (previous) sidebarGroups.get(previous.provider)?.price(previous.symbol);
    if (sidebarQuote && (previous?.provider !== provider || previous?.symbol !== symbol)) {
      sidebarGroups.get(provider)?.price(symbol);
    }
  }

  function sidebar(parent) {
    if (!loaded && !sidebarReading) {
      sidebarReading = true;
      load().then(() => renderWatchlist()).catch(() => {}).finally(() => { sidebarReading = false; });
    }
    const wanted = new Map();
    for (const id of connected) if (titles[id]) wanted.set(id, {title:titles[id]});
    if (typeof brokerPicker !== "undefined") {
      for (const account of brokerPicker.rows || []) {
        if (!account.connected || BUILT_IN_BROKERS.has(account.broker)) continue;
        const id = "broker:" + account.broker;
        const chartable = state.providers.some(p => p.name === id);
        const bound = (account.accounts || []).find(row => row.selected || row.id === account.account_id);
        wanted.set(id, {title:brokerDisplayName(account), broker:account.broker, chartable,
          account:bound?.label || account.account_id || "", accountId:account.account_id || ""});
      }
    }
    for (const [id, group] of sidebarGroups) {
      if (!wanted.has(id)) { group.close(); sidebarGroups.delete(id); }
    }
    if (!wanted.size) return;
    const heading = node("h3", "Connected sources", "pm-sidebar-title");
    parent.append(heading);
    for (const [id, source] of wanted) {
      let group = sidebarGroups.get(id);
      if (!group) { group = sidebarGroup(id, source); sidebarGroups.set(id, group); }
      group.update(source);
      parent.append(group.root);
    }
  }

  function openSidebar(id) {
    if (id.startsWith("broker:") && BUILT_IN_BROKERS.has(id.slice(7))) return;
    if (dialog?.open) dialog.close();
    closeConnScreen();
    if (!marketsMainShowing()) byId("rail-markets").click();
    renderWatchlist();
    const group = sidebarGroups.get(id);
    if (group) {
      group.open();
      requestAnimationFrame(() => {
        if (!group.root.isConnected) return;
        group.root.scrollIntoView({block:"nearest"});
        group.focus();
      });
    }
  }

  function sidebarGroup(id, source) {
    const root = node("section", null, "pm-sidebar-group");
    root.dataset.source = id;
    const label = node("span"), disclosure = node("span", "▸", "wcaret");
    const head = button("", () => expanded ? close() : open(), "wgroup pm-sidebar-head");
    head.append(disclosure, label);
    const content = node("div", null, "pm-sidebar-body");
    const market = node("select"), query = node("input");
    query.type = "search"; query.maxLength = 128;
    query.placeholder = "Search instruments";
    const refresh = button("Refresh", () => directory(true));
    const info = node("small", null, "pm-sidebar-detail");
    const status = msg(content), list = node("div", null, "pm-sidebar-results");
    const more = button("Load more", () => page(true), "wl-more");
    const controls = node("div", null, "pm-sidebar-controls");
    const accounts = button("Accounts", () => {
      connScreen.broker = source.broker;
      connScreen.brokerPinned = true;
      openConnScreen();
    });
    // The exchange has its own labelled row at the list's full width: beside the buttons its name was cut to
    // "NYSE Arca Integrated · AR…", and nothing said the box was where the exchange is chosen.
    const exchangeLabel = node("label", "Exchange", "pm-sidebar-label");
    market.id = "pm-sidebar-exchange-" + id.replace(/[^a-z0-9]/gi, "-");
    exchangeLabel.htmlFor = market.id;
    market.className = "pm-sidebar-exchange";
    controls.append(exchangeLabel, accounts, refresh);
    content.prepend(controls, market, info, query);
    content.append(list, more); root.append(head, content);
    let expanded = false, timer, request = 0, selected = new Set(), cursor = null;
    let markets = [], brokerRows = [], initialized = false, busy = false, total = null;
    const results = new Map();
    const chosen = () => markets.find(m => m.id === market.value);
    function words() {
      if (source.broker) { info.textContent = source.account || ""; return; }
      info.textContent = sourceMarketWords(chosen(), total);
      query.placeholder = sourceSearchHint(chosen());
    }
    const pageSize = 40;

    function price(symbol) {
      const result = results.get(symbol);
      if (!result) return;
      const quote = sidebarQuote?.provider === id && sidebarQuote.symbol === symbol ? sidebarQuote : null;
      const priceLabel = result.querySelector(".pm-sidebar-price");
      const time = result.querySelector("time");
      const priceText = quote?.price || "";
      const iso = quote?.time ? new Date(quote.time).toISOString() : "";
      if (priceLabel.textContent !== priceText) priceLabel.textContent = priceText;
      const timeText = iso ? iso.slice(11, 19) + " UTC" : "";
      if (time.textContent !== timeText) time.textContent = timeText;
      time.dateTime = iso;
      time.title = iso;
      const description = priceText ? [id === "massive" ? "Provider snapshot" : "Last trade", priceText, timeText].filter(Boolean).join(" ") : "";
      if (description && result.getAttribute("aria-description") !== description) result.setAttribute("aria-description", description);
      if (!description) result.removeAttribute("aria-description");
    }

    function update(value) {
      const changedAccount = source.accountId !== value.accountId;
      source = value;
      if (changedAccount) {
        initialized = false;
        if (expanded) directory();
      }
      label.textContent = source.title;
      head.setAttribute("aria-label", source.title);
      const current = state.provider === id;
      head.classList.toggle("pm-source-active", current);
      query.setAttribute("aria-label", "Search " + source.title + " instruments");
      market.setAttribute("aria-label", source.title + " exchange or dataset");
      market.hidden = exchangeLabel.hidden = !!source.broker;
      accounts.hidden = !source.broker;
      if (source.broker) info.textContent = source.account || "";
      for (const result of list.children) mark(result);
    }
    function mark(result) {
      const chart = result.dataset.chartSymbol;
      if (chart && state.provider === id && (activeGridSymbol() || state.symbol) === chart)
        result.setAttribute("aria-current", "true");
      else result.removeAttribute("aria-current");
    }
    function close() {
      expanded = false;
      head.setAttribute("aria-expanded", "false");
      disclosure.textContent = "▸"; content.hidden = true;
      if (busy || timer) initialized = false;
      clearTimeout(timer); timer = null; request++; busy = false;
    }
    function open() {
      expanded = true;
      head.setAttribute("aria-expanded", "true");
      disclosure.textContent = "▾"; content.hidden = false;
      if (!initialized) directory();
    }
    async function directory(reload = false) {
      const token = ++request;
      clearTimeout(timer); timer = null;
      initialized = false;
      busy = false;
      list.replaceChildren(); more.hidden = true;
      status.textContent = "Loading " + (source.broker ? "instruments…" : "markets…");
      refresh.disabled = true;
      try {
        if (source.broker) {
          const rows = await api("broker/catalog?" + new URLSearchParams({broker:source.broker}));
          if (request !== token || !expanded) return;
          brokerRows = rows;
          markets = [];
          info.textContent = source.account || "";
        } else {
          const data = await api("market-data/" + id + "/markets?refresh=" + reload);
          if (request !== token || !expanded) return;
          markets = data.items;
          const previous = market.value;
          fillMarkets(market, markets);
          const active = state.provider === id ? datasetOf(activeGridSymbol() || state.symbol) : "";
          const preferred = [previous, active, getPreference("lse.sidebar-dataset." + id)]
            .find(candidate => candidate && markets.some(m => m.id === candidate));
          if (preferred) market.value = preferred;
        }
        if (request !== token || !expanded) return;
        initialized = true;
        await page(false, reload);
      } catch (error) {
        if (request === token && expanded) status.textContent = error.message;
      } finally {
        refresh.disabled = false;
      }
    }
    async function page(append = false, reload = false) {
      if (!initialized || (append && (busy || cursor === null))) return;
      const token = ++request, chosenMarket = market.value, q = query.value.trim();
      clearTimeout(timer); timer = null;
      const nextCursor = append ? cursor : null;
      if (!append) { list.replaceChildren(); selected.clear(); results.clear(); }
      cursor = null;
      more.hidden = true;
      if (!source.broker && !chosenMarket) { status.textContent = "No markets available."; return; }
      if (!append) total = null;
      words();
      status.textContent = "Loading instruments…";
      busy = true;
      try {
        let data;
        if (source.broker) {
          const needle = q.toLocaleLowerCase();
          const rows = brokerRows.filter(r => [r.symbol, r.name].some(x => String(x || "").toLocaleLowerCase().includes(needle)));
          const offset = nextCursor || 0;
          data = {items:rows.slice(offset, offset + pageSize), next:offset + pageSize < rows.length ? offset + pageSize : null};
        } else {
          const params = new URLSearchParams({market:chosenMarket, q, cursor:nextCursor ?? "", limit:pageSize, refresh:String(reload)});
          data = await api("market-data/" + id + "/symbols?" + params);
        }
        if (request !== token || !expanded) return;
        if (Number.isFinite(data.total)) { total = data.total; words(); }
        const shown = chosen();
        for (const row of data.items) {
          const identity = JSON.stringify([chosenMarket, row.symbol]);
          if (selected.has(identity)) continue;
          selected.add(identity);
          const actionName = id === "rithmic" && !state.providers.some(p => p.name === id) ? "Open order book" : "Open chart";
          const result = button("", () => choose(row, chosenMarket), "pm-sidebar-result");
          result.dataset.symbol = row.symbol;
          result.dataset.market = chosenMarket;
          result.dataset.chartSymbol = source.broker ? row.symbol : chosenMarket + ":" + row.symbol;
          result.setAttribute("aria-label", actionName + " · " + row.symbol + " · " + (chosenMarket || source.title));
          if (!source.broker) result.append(logoTile(row, shown));
          result.append(node("strong",row.symbol));
          const named = rowName(row);
          if (named) result.append(named);
          if (!source.broker) {
            result.append(node("span",null,"pm-sidebar-price"), node("time"));
            results.set(result.dataset.chartSymbol, result);
            price(result.dataset.chartSymbol);
          }
          mark(result); list.append(result);
        }
        cursor = data.next == null || data.next === "" ? null : data.next;
        more.hidden = cursor === null;
        status.textContent = data.loading ? "Indexing this dataset’s symbols…" :
          (id === "databento" && data.message && datasetAccessDenied(data.message) ? datasetMessage : data.message) ||
          (list.children.length ? "" : "No matching instruments.");
        if (!append && (data.loading || data.refreshing)) timer = setTimeout(() => page(), 1000);
      } catch (error) {
        if (request === token && expanded) {
          cursor = nextCursor;
          more.hidden = cursor === null;
          status.textContent = id === "databento" && datasetAccessDenied(error) ? datasetMessage : error.message;
        }
      } finally {
        if (request === token) busy = false;
      }
    }
    async function choose(row, dataset) {
      const token = ++sidebarSelection, priorProvider = state.provider, priorSymbol = state.symbol;
      const current = () => token === sidebarSelection && root.isConnected && expanded && market.value === dataset;
      const unchangedChart = () => current() && priorProvider === state.provider && priorSymbol === state.symbol;
      if (source.broker && !source.chartable) {
        status.textContent = "This broker does not supply chart data.";
        return;
      }
      const opening = "Opening " + row.symbol + "…";
      status.textContent = opening;
      if (dataset) setPreference("lse.sidebar-dataset." + id, dataset);
      try {
        if (!source.broker && id === "rithmic" && !state.providers.some(p => p.name === id)) {
          const {levels} = await api("market-data/rithmic/levels?" + new URLSearchParams({market:dataset}));
          if (!unchangedChart()) return;
          if (!levels.length) throw new Error("This exchange has no depth access.");
          pin = {source:id, market:dataset, symbol:row.symbol, title:titles[id], levels};
          exchangeBooks.reveal();
        } else {
          const symbol = source.broker ? row.symbol : await registerChart(id, dataset, row);
          if (!unchangedChart()) return;
          await selectMarketsInstrument(id, symbol, row, token);
        }
        if (current() && status.textContent === opening) status.textContent = "";
      } catch (error) {
        if (current()) status.textContent = id === "databento" && datasetAccessDenied(error) ? datasetMessage : error.message;
      }
    }
    market.onchange = () => {
      setPreference("lse.sidebar-dataset." + id, market.value);
      query.value = "";
      page();
    };
    query.oninput = () => {
      request++; clearTimeout(timer); more.hidden = true;
      timer = setTimeout(() => page(), 200);
    };
    close(); update(source);
    return {root, open, close, update, price, declined: dataset => {
      if (expanded && market.value === dataset) status.textContent = datasetMessage;
    }, focus: () => query.focus({preventScroll:true})};
  }

  function shell(title,back,brand) {
    clearTimeout(timer); clearInterval(directoryTimer);
    if (!dialog) {
      dialog=node("dialog",null,"pm-dialog"); dialog.id="personal-market"; document.body.append(dialog);
      dialog.addEventListener("close",()=>{if(dialog.open)return; clearTimeout(timer);clearInterval(directoryTimer); dialog.replaceChildren(); focusReturn?.focus?.();});
      dialog.addEventListener("click",e=>{if(e.target===dialog) {
        const r=dialog.getBoundingClientRect(); if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom) dialog.close();
      }});
    }
    const head=node("header"); const h=node("h2",title); h.id="pm-title"; dialog.setAttribute("aria-labelledby",h.id);
    if(back) {const left=button("‹",back,"pm-back");left.setAttribute("aria-label","Back");head.append(left);}
    if (brand) head.append(logo(brand));
    const close=button("×",()=>dialog.close(),"pm-close");close.setAttribute("aria-label","Close data providers");head.append(h,close);
    const body=node("div",null,"pm-body"); dialog.replaceChildren(head,body);
    if(!dialog.open){focusReturn=document.activeElement;dialog.showModal();}
    return body;
  }
  function msg(body) {
    const n=node("p",null,"pm-status"); n.setAttribute("role","status"); body.append(n);return n;
  }
  function field(body,label,input) {const l=node("label",label,"pm-field");l.append(input); body.append(l);return input;}
  function textField(body,label,kind="text") {const f=node("input");f.type=kind;f.required=true;f.autocomplete="off";f.spellcheck=false;return field(body,label,f);}
  function selectField(body,label,options) {const s=node("select");for(const item of options) s.add(new Option(item,item));return field(body,label,s);}
  function action(body,title,detail,fn,id) {
    const b=button("",fn,"pm-choice"); if(id)b.dataset.action=id;
    const label=node("span");label.append(node("strong",title),node("small",detail));b.append(label,node("span","›","pm-arrow"));body.append(b);
  }
  function sourceChooser() {
    const body=shell("Order book source");
    action(body,"Follow chart","Show depth for the instrument on the chart.",()=>{followChart();dialog.close();exchangeBooks.reveal();},"follow");
    action(body,"CME via LSE","Use the LSE CME market-data key connected to this terminal.",()=>browse("lse-cme","book"),"lse-cme");
    action(body,"Nasdaq via LSE","Use the Nasdaq access on your LSE account.",()=>browse("lse-nasdaq","book"),"lse-nasdaq");
    action(body,"Databento","Choose a dataset and an instrument for market depth.",()=>open("databento","book"),"databento");
    action(body,"Personal Rithmic","Choose a contract on your own data login.",()=>open("rithmic","book"),"rithmic");
  }
  async function open(id,intent="") {
    const body=shell(titles[id],intent?sourceChooser:undefined); const status=msg(body);
    try {await load();} catch(e){status.textContent=e.message;return;}
    if(!body.isConnected)return;
    if(id==="rithmic") action(body,"Use LSE CME","Open CME depth with your LSE CME market-data key.",()=>browse("lse-cme","book"),"lse-cme");
    if (!connected.has(id)) {
      if(id==="rithmic") action(body,"Connect my Rithmic login","Use a separate ticker-plant login for market depth.",()=>credentials(id,intent),"connect");
      else credentials(id,intent);
      return;
    }
    if (intent==="book" && id!=="rithmic") return browse(id,"book");
    action(body,"Browse in Markets","Search this connection’s markets and instruments.",()=>openSidebar(id),"chart");
    if(id!=="massive") action(body,"Open order book","Pin an instrument beside any chart.",()=>browse(id,"book"),"book");
    else body.append(node("p","Massive supplies prices and charts. Choose an exchange depth feed for the order book.","pm-hint"));
    if(id==="databento"){
      const label=node("label",null,"pm-check"), check=node("input");check.type="checkbox";check.checked=paidHistory;
      label.append(check,document.createTextNode("Allow Databento to bill this key for historical charts"));body.append(label);
      check.onchange=async()=>{check.disabled=true;
        try{const options=post({enabled:check.checked});options.method="PUT";const r=await api("market-data/databento/history",options);paidHistory=r.enabled;}
        catch(e){check.checked=paidHistory;status.textContent=e.message;}finally{check.disabled=false;}
      };
    }
    body.append(button("Disconnect "+titles[id],async e=>{
      e.currentTarget.disabled=true;
      try {await api("market-data/"+id,{method:"DELETE"});connected.delete(id);
        if(pin?.source===id)pin=null;
        for(const key of follows.keys()) if(key.startsWith(id+"/"))follows.delete(key);
        if(state.provider===id)enterLiveSource("lse");
        await refreshProviders(); renderWatchlist(); exchangeBooks.sync(activeGridSymbol()||state.symbol,true); renderConnScreen(true); open(id,intent);
      }catch(err){status.textContent=err.message;e.target.disabled=false;}
    },"pm-disconnect"));
  }
  function credentials(id,intent) {
    const body=shell("Connect "+titles[id],()=>id==="rithmic"?open(id,intent):dialog.close(),id);
    const form=node("form",null,"pm-form");body.append(form);
    let key,remember,user,password,gateway,system,app,version;
    if(id==="rithmic") {
      gateway=selectField(form,"Gateway",gateways);
      system=selectField(form,"Rithmic system",[]);
      user=textField(form,"Username");password=textField(form,"Password","password");
      app=textField(form,"Rithmic-registered application name");version=textField(form,"Registered version");version.value="1.0";
    }else{
      key=textField(form,"API key","password");key.placeholder=id==="databento"?"db-…":"Paste your Massive API key";
      if(save){const l=node("label",null,"pm-check");remember=node("input");remember.type="checkbox";remember.checked=true;l.append(remember,document.createTextNode("Remember on this Windows account"));form.append(l);}
    }
    const submit=node("button","Connect","pm-primary");submit.type="submit";form.append(submit);
    const status=msg(form);
    if(id==="rithmic"){
      let req=0;
      const systems=async()=>{const n=++req; system.replaceChildren();submit.disabled=true;status.textContent="Loading Rithmic systems…";
        try{const d=await api("market-data/rithmic/systems?"+new URLSearchParams({gateway:gateway.value}));if(req!==n||!body.isConnected)return;
          for(const name of d.systems)system.add(new Option(name,name)); if(d.systems.includes("Rithmic 01"))system.value="Rithmic 01";
          status.textContent="";submit.disabled=!d.systems.length;
        }catch(e){if(req===n){status.textContent=e.message;status.append(button("Retry",systems));}}};
      gateway.onchange=systems;systems();
    }
    form.onsubmit=async e=>{
      e.preventDefault();submit.disabled=true;status.textContent="Checking your data permissions…";
      const data=id==="rithmic"?{user:user.value,password:password.value,system:system.value,gateway:gateway.value,app:app.value,version:version.value}:{key:key.value,remember:!!remember?.checked};
      try{await api("market-data/"+id,post(data));connected.add(id);await refreshProviders();renderConnScreen(true);
        if(body.isConnected) {
          if(intent==="book") browse(id,"book");
          else openSidebar(id);
        }
      }catch(err){status.textContent=err.message;submit.disabled=false;}
    };
    (key||user).focus();
  }
  async function registerChart(id, market, row) {
    const chosen = await api("market-data/"+id+"/select", post({market, symbol:row.symbol, name:row.name}));
    follows.set(id+"/"+chosen.symbol, {source:id, market, symbol:row.symbol, name:row.name, title:titles[id], levels:chosen.levels});
    return chosen.symbol;
  }
  async function browse(id,mode) {
    const lse=id.startsWith("lse-"), venue=lse?id.slice(4):"", title=lse?(venue==="cme"?"CME via LSE":"Nasdaq via LSE"):titles[id];
    const body=shell(mode==="book"?"Choose order book":"Choose chart instrument",()=>mode==="book"?sourceChooser():open(id));
    const controls=node("div",null,"pm-tools"), market=node("select");market.setAttribute("aria-label","Exchange or dataset");
    const refresh=button("Refresh",()=>markets(true));refresh.title="Refresh markets and instruments from "+title;
    controls.append(market,refresh);body.append(node("p",title,"pm-source"),controls);
    const query=node("input");query.type="search";query.placeholder="Search symbols or contracts";query.setAttribute("aria-label","Search instruments");body.append(query);
    const venues=node("small",null,"pm-source");body.append(venues);
    const status=msg(body), list=node("div",null,"pm-results"), more=button("Load more",()=>page(true),"pm-more");
    body.append(list,more);more.hidden=true;
    let req=0, next="",levels=[],dirReq=0, catalogue=[];
    async function markets(update=false) {
      const t=++dirReq;++req;clearTimeout(timer);refresh.disabled=true;more.hidden=true;
      status.textContent="Loading markets…";
      try{
        const d=lse?{items:[{id:venue,name:venue==="cme"?"CME":"Nasdaq"}]}:await api("market-data/"+id+"/markets?refresh="+update);
        if(t!==dirReq||!body.isConnected)return;
        catalogue=d.items;const current=market.value;market.replaceChildren();
        fillMarkets(market,d.items);
        if(d.items.some(m=>m.id===current))market.value=current;
        await page(false,update);
      }catch(e){if(t===dirReq&&body.isConnected)status.textContent=e.message;}
      finally{if(t===dirReq)refresh.disabled=false;}
    }
    async function page(append=false,update=false) {
      const token=++req, selected=market.value, q=query.value.trim();
      const picked=catalogue.find(m=>m.id===selected), where=sourceMarketWords(picked);
      venues.hidden=!where;venues.textContent=where?(picked.exchange?"Exchange · ":"Exchange venues · ")+where:"";clearTimeout(timer);
      if(!append){list.replaceChildren();next="";}more.hidden=true;status.textContent="Loading instruments…";
      const params=new URLSearchParams({market:selected,q,cursor:append?next:"",refresh:String(update)});
      try{
        if(!append){
          let d=lse?await api("depth/access"):await api("market-data/"+id+"/levels?"+new URLSearchParams({market:selected}));
          if(token!==req||!body.isConnected)return;
          levels=lse?(d.markets[selected]?.levels||[]):d.levels;
          if(mode==="book"&&!levels.length){
            if(lse && d.errors?.[selected]){status.textContent="Could not verify exchange access. "+d.errors[selected].message;status.append(button("Retry",()=>page(false)));return;}
            status.textContent=lse?"Connect your "+lseKeyName(venue)+" from an active paid plan.":"This dataset has no order-book schema. Choose another dataset.";
            if(lse)status.append(button("Add "+lseKeyName(venue),()=>{dialog.close();showLseKeyDialog(venue);}));return;
          }
        }
        const data=lse?await api("depth/"+venue+"/symbols?"+new URLSearchParams({q,offset:append?next:0,view:q?"search":venue==="cme"?"leaders":"all"})):
           await api("market-data/"+id+"/symbols?"+params);
        if(token!==req||!body.isConnected)return;
        if(data.loading){status.textContent="Indexing this dataset’s symbols…";timer=setTimeout(()=>page(false),900);return;}
        for(const r of data.items){const b=button("",()=>pick(r,selected),"pm-result");b.dataset.symbol=r.symbol;
          const label=node("span");label.append(node("strong",r.symbol));const named=rowName(r);if(named)label.append(named);
          if(!lse)b.append(logoTile(r,picked));
          b.append(label,node("span",mode==="book"?"Open book":"Open chart","pm-use"));list.append(b);}
        next=data.next==null?"":String(data.next);more.hidden=!next;
        status.textContent=data.message||(!list.children.length?"No matching instruments.":"");
        if(data.refreshing){status.textContent="Refreshing this directory…";timer=setTimeout(()=>page(false),1000);}
      }catch(e){if(token===req&&body.isConnected)status.textContent=e.message;}
    }
    async function pick(row,selected) {
      const t=++req;clearTimeout(timer);
      const desc={source:lse?"lse":id,market:selected,symbol:row.symbol,title,levels:levels.slice()};
      if(mode==="book"){pin=desc;dialog.close();closeConnScreen();exchangeBooks.reveal();return;}
      try{
        const symbol=await registerChart(id,selected,row);
        if(!body.isConnected||req!==t)return;
        dialog.close();closeConnScreen();await refreshProviders();
        if(state.provider!==id){enterLiveSource(id);await state.providerReady;}
        await loadInstruments("");setSymbol(symbol,true);
        exchangeBooks.sync(activeGridSymbol()||state.symbol);
      }catch(e){status.textContent=e.message;}
    }
    market.onchange=()=>{query.value="";page(false);};
    query.oninput=()=>{++req;clearTimeout(timer);more.hidden=true;timer=setTimeout(()=>page(false),220);};
    await markets();if(body.isConnected){query.focus();directoryTimer=setInterval(()=>{if(body.isConnected && !document.hidden)markets(true);},300000);}
  }
  function followChart() { pin = null; }
  return {rows,sidebar,sidebarPrice,openSidebar,open,rememberChart,clearSavedChart,restoreChart,showDatasetDeclined,browse,sourceChooser,registerChart,followChart,selection:(provider,symbol)=>pin||follows.get(provider+"/"+symbol),isPinned:()=>!!pin};
})();
