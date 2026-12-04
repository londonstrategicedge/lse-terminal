/* Structured results from the assistant's read-only tools. */
(() => {
  const names = new Set(["web_search", "describe_instrument", "show_chart"]);
  const text = (value, limit) => typeof value === "string" ? value.trim().slice(0, limit) : "";
  const day = value => typeof value === "string" && /^\d{4}-\d\d-\d\d$/.test(value) ? value : "";
  const count = value => Number.isSafeInteger(value) && value >= 0 ? value : null;
  function object(value) {
    if (typeof value === "string" && value.length <= 40000) {
      try { value = JSON.parse(value); } catch { return null; }
    }
    return value && typeof value === "object" && !Array.isArray(value) ? value : null;
  }
  function url(value) {
    if (typeof value !== "string" || value.length > 2048 || /[\u0000-\u001f\u007f]/.test(value)) return "";
    try {
      const link = new URL(value);
      return ["http:", "https:"].includes(link.protocol) && !link.username && !link.password ? link.href : "";
    } catch { return ""; }
  }
  // What show_chart asked for: the instrument, a timeframe when one was named, indicators as words, a strategy file.
  function chart(args) {
    const data = object(args), symbol = text(data?.symbol, 60);
    if (!symbol) return null;
    const frame = text(data.timeframe, 8).toLowerCase();
    return {symbol, timeframe:/^\d{1,3}[smhdw]$/.test(frame) ? frame : "",
      indicators:Array.isArray(data.indicators) ? data.indicators.map(word => text(word, 40)).filter(Boolean).slice(0, 12) : [],
      tradesOf:text(data.trades_of, 200)};
  }
  // Indicator words ("sma 200", "rsi 14", "bollinger 20 2") added to a chart's own settings. What is on stays on.
  const LINES = ["#2962FF", "#FF6D00", "#00897B", "#8E24AA", "#F9A825", "#D81B60"];
  const STUDIES = {rsi:["rsi", "period"], macd:["macd", "fast", "slow", "signal"], bollinger:["bollinger", "period", "stdDev"],
    bb:["bollinger", "period", "stdDev"], bands:["bollinger", "period", "stdDev"], atr:["atr", "period"],
    stochastic:["stochastic", "kPeriod", "dPeriod", "smooth"], stoch:["stochastic", "kPeriod", "dPeriod", "smooth"],
    volume:["volume"], vol:["volume"], vwap:["vwap"], donchian:["donchian", "period"], channel:["donchian", "period"],
    supertrend:["supertrend", "period", "multiplier"], adx:["adx", "period"], cci:["cci", "period"],
    williams:["williamsR", "period"], williamsr:["williamsR", "period"], roc:["roc", "period"], momentum:["roc", "period"],
    keltner:["keltner", "emaPeriod", "atrPeriod", "multiplier"], ichimoku:["ichimoku"], psar:["parabolicSAR"],
    sar:["parabolicSAR"], parabolic:["parabolicSAR"]};
  function studies(words, defaults, current) {
    const next = JSON.parse(JSON.stringify(current || {})), named = [], left = [];
    for (const raw of words || []) {
      const parts = String(raw).toLowerCase().replace(/[(),]/g, " ").trim().split(/\s+/);
      const name = parts[0].replace(/[^a-z]/g, ""), n = parts.slice(1).map(Number).filter(Number.isFinite);
      let drawn = false;
      if (["sma", "ema", "smma", "ma", "average"].includes(name)) {
        const type = name === "ema" ? "EMA" : name === "smma" ? "SMMA" : "SMA";
        const lines = next.movingAverages?.enabled ? [...(next.movingAverages.lines || [])] : [];
        for (const period of n.length ? n : [20]) {
          if (!(period >= 2 && period <= 2000)) continue;
          const there = lines.some(line => line.type === type && line.period === period);
          if (!there && lines.length < 8) lines.push({type, period, color:LINES[lines.length % LINES.length]});
          drawn = drawn || there || lines.some(line => line.type === type && line.period === period);
        }
        if (drawn) next.movingAverages = {...(next.movingAverages || {}), enabled:true, lines};
      } else if (STUDIES[name] && defaults?.[STUDIES[name][0]]) {
        const [key, ...fields] = STUDIES[name], set = {};
        fields.forEach((field, i) => { if (n[i] > 0) set[field] = n[i]; });
        next[key] = {...defaults[key], ...(next[key] || {}), ...set, enabled:true};
        drawn = true;
      }
      (drawn ? named : left).push(text(String(raw), 40));
    }
    return {next, named, left};
  }
  function input(name, args) {
    if (name === "show_chart") {
      const spec = chart(args);
      return spec ? [spec.symbol, spec.timeframe].filter(Boolean).join(" · ") : "";
    }
    return names.has(name) ? text(object(args)?.[name === "web_search" ? "query" : "symbol"], 400) : "";
  }
  function result(name, value) {
    if (!names.has(name)) return null;
    const data = object(value);
    if (!data) return null;
    if (data.error) return {error:text(data.error, 600) || "The tool returned an error."};
    if (name === "show_chart") return data.opened ? {opened:true} : null;
    if (name === "web_search") {
      if (!Array.isArray(data.results)) return null;
      const sources = data.results.slice(0, 12).flatMap(item => {
        const href = url(item?.url), title = text(item?.title, 250), snippet = text(item?.snippet, 600) || text(item?.text, 600);
        return title || href || snippet ? [{href, title, snippet}] : [];
      });
      return {sources, empty:data.results.length === 0};
    }
    const symbol = text(data.symbol, 120), instrument = text(data.name, 250),
      market = text(data.market, 120), kind = text(data.kind, 120), first = day(data.first_day), last = day(data.last_day),
      bars = count(data.bars), daily = count(data.daily_bars);
    return symbol || instrument || market || kind || first || last || bars !== null || daily !== null
      ? {symbol, instrument, market, kind, first, last, bars, daily} : null;
  }
  const decoded = new WeakMap();
  function calls(messages) {
    if (decoded.has(messages)) return decoded.get(messages);
    const found = new Map();
    for (const record of messages) {
      if (record?.role === "assistant" && Array.isArray(record.tool_calls)) {
        for (const call of record.tool_calls) {
          const name = call?.function?.name, id = call?.id;
          if (typeof id === "string" && id && names.has(name) && !found.has(id))
            found.set(id, {id, name, detail:input(name, call.function.arguments),
              ...(name === "show_chart" ? {chart:chart(call.function.arguments)} : {})});
        }
      } else if (record?.role === "tool") {
        const call = found.get(record.tool_call_id);
        if (call && call.summary === undefined) call.summary = result(call.name, record.content);
      }
    }
    const ordered = [...found.values()];
    decoded.set(messages, ordered);
    return ordered;
  }
  function history(messages) {
    const views = new Map();
    let turn = null;
    const resolve = () => {
      if (!turn?.cards.length) return;
      const records = new Map(turn.records.map(record => [record.id, record]));
      const used = new Set();
      for (const card of turn.cards) {
        const match = card.id && records.get(card.id);
        if (match && match.name === card.name) {
          views.set(card, {...match, pending:turn.pending});
          used.add(match.id);
        }
      }
      const remaining = new Map();
      for (const record of records.values()) {
        if (used.has(record.id)) continue;
        if (!remaining.has(record.name)) remaining.set(record.name, []);
        remaining.get(record.name).push(record);
      }
      for (const card of turn.cards) {
        if (views.has(card)) continue;
        // The old managed transcript saved neither the call id nor its arguments.
        // Consume unmatched calls by name, in invocation order within this user turn.
        const match = !card.id && remaining.get(card.name)?.shift();
        views.set(card, {...(match || {}), pending:turn.pending});
      }
    };
    for (const row of messages) {
      if (row.kind === "user") {
        resolve();
        turn = {cards:[], records:[], pending:false};
      } else if (turn && row.kind === "toolcard" && names.has(row.name)) turn.cards.push(row);
      else if (turn && row.kind === "text") {
        if (Array.isArray(row.ideMessages)) turn.records.push(...calls(row.ideMessages));
        if (row.done === false) turn.pending = true;
      }
    }
    resolve();
    return views;
  }
  function render(body, row, view, actions) {
    const summary = view?.summary || row.toolSummary;
    if (!names.has(row.name) || (!summary && (row.output || row.command || row.old || row.add))) return false;

    function add(tag, value, container = body) {
      const el = document.createElement(tag);
      if (value) el.textContent = value;
      container.appendChild(el);
      return el;
    }

    if (row.name === "show_chart") {
      const spec = row.chart || view?.chart, box = add("div");
      box.className = "air-tc-chart";
      if (spec) {
        add("strong", [spec.symbol, spec.timeframe].filter(Boolean).join(" · "), box);
        if (spec.indicators.length) add("div", "Indicators: " + spec.indicators.join(", "), box);
        if (spec.tradesOf) add("div", "Trades of " + spec.tradesOf, box);
      }
      if (summary?.error) add("div", summary.error, box);
      else if (row.chartNote) add("div", row.chartNote, box).setAttribute("role", "status");
      else if (!spec) add("div", "This response did not say which chart to open.", box);
      if (spec && !summary?.error && actions?.openChart && !row.chartOpening) {
        const open = add("button", row.chartNote && !row.chartFailed && !row.chartWaiting ? "Open chart again" : "Open chart", box);
        open.type = "button";
        open.onclick = () => actions.openChart(spec);
      }
      return true;
    }

    if (summary?.error || row.status === "error") {
      add("div", summary?.error || (row.name === "web_search" ? "The search did not complete." : "The instrument lookup did not complete."));
    } else if (summary?.sources) {
      if (!summary.sources.length) {
        add("div", summary.empty ? "Search returned no results." : "No readable sources were returned.");
        return true;
      }
      const list = add("ol");
      list.className = "air-tc-sources";
      for (const {href, title, snippet} of summary.sources) {
        const item = add("li", "", list);
        const safe = url(href);
        if (safe) {
          const link = add("a", title || new URL(safe).hostname, item);
          link.href = safe;
          link.target = "_blank";
          link.rel = "noopener noreferrer";
        } else if (title) add("span", title, item);
        if (snippet) add("div", snippet, item).className = "air-tc-snippet";
      }
    } else if (summary) {
      add("strong", [summary.symbol, summary.instrument !== summary.symbol && summary.instrument].filter(Boolean).join(" · "));
      const type = [summary.market, summary.kind !== summary.market && summary.kind].filter(Boolean).join(" · ");
      if (type) add("div", type);
      const dates = summary.first && summary.last ? `${summary.first} to ${summary.last}`
        : summary.first ? "From " + summary.first : summary.last ? "Through " + summary.last : "";
      if (dates) add("div", "History " + dates);
      if (summary.daily !== null) add("div", summary.daily.toLocaleString() + " daily bars");
      if (summary.bars !== null && summary.bars !== summary.daily) add("div", summary.bars.toLocaleString() + " bars");
      if (!dates && summary.bars === null && summary.daily === null) add("div", "No history coverage was returned.");
    } else {
      const running = row.status === "running", search = row.name === "web_search";
      add("div", running && view?.pending ? (search ? "Searching the web…" : "Looking up the instrument…")
        : running ? "The tool was interrupted." : view?.pending ? "Waiting for result details…"
        : search ? "This response did not include search results." : "This response did not include instrument details.");
    }
    return true;
  }
  globalThis.ChatToolDetails = {input, result, history, render, chart, studies};
})();
