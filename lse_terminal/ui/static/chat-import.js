/* Explicit chat commands become locally reviewed import drafts. */
(() => {
  const vendors = new Map([
    ["polymarket", /\bpolymarket\b/i],
    ["databento", /\bdatabento\b/i],
    ["massive", /\b(?:massive|polygon(?:\.io)?)\b/i],
  ]);
  const exchanges = new Map([
    ["cme", /\b(?:cme|globex)\b/i],
    ["nasdaq", /\bnasdaq\b/i],
  ]);
  const matched = (entries, text) => [...entries].filter(([, re]) => re.test(text)).map(([id]) => id);
  const numbers = new Map([["one", 1], ["two", 2], ["three", 3], ["four", 4],
    ["five", 5], ["six", 6], ["seven", 7], ["eight", 8], ["nine", 9], ["ten", 10]]);
  const lse = /\b(?:lse|london (?:stock exchange|strategic edge))\b/i;
  const monthNames = ["january", "february", "march", "april", "may", "june", "july",
    "august", "september", "october", "november", "december"];
  const months = new Map(monthNames.flatMap((name, i) =>
    [[name, i + 1], [name.slice(0, 3), i + 1]]));
  months.set("sept", 9);
  const monthWord = [...months.keys()].sort((a, b) => b.length - a.length).join("|");
  const dayWord = "(\\d{1,2})(?:st|nd|rd|th)?";
  const rangeWord = "(?:to|through|until|and|[-–—])";
  const reserved = new Set(["cme", "nasdaq", "lse", "polymarket", "tick", "ticks", "databento", "massive", "polygon", "globex",
    "ohlcv", "mbo", "mbp", "l1", "l2", "l3", "level", "history", "historical", "data", "candles",
    "trades", "quotes", "bars", "orders", "order", "economic", "last", "past", "yesterday", "today",
    "calendar", "from", "the", "this", "stock", "market", "region", "a", "an", "all"]);
  const safeFolder = (value) => value && !/[\\:*?"<>|\u0000-\u001f]/.test(value) &&
    value.split("/").every((part) => part.trim() && part !== "." && part !== ".." && part === part.trim());

  function sourceIn(text, calendar) {
    text = text.replace(/\b(?:LSE|London Strategic Edge)(?:['’]s)?\s+(CME|Globex|Nasdaq)\b/gi, "$1");
    const providers = new Map([...vendors, ...exchanges, ["lse", lse]]);
    const mentioned = matched(providers, text);
    if (mentioned.length < 2) return mentioned[0] || (calendar ? "lse" : "");
    const sourceName = "(?:polymarket|databento|massive|polygon(?:\\.io)?|cme|globex|nasdaq|lse|london (?:stock exchange|strategic edge))";
    const competing = new RegExp(`\\b${sourceName}\\s*(?:or|and|versus|vs\\.?|/|,)\\s*(?:(?:from|via)\\s+)?${sourceName}\\b`, "i");
    if (competing.test(text)) return "";
    const alternatives = new Set();
    for (const match of text.matchAll(new RegExp(`\\b(?:from|via|using|on)\\s+(${sourceName})\\b`, "gi"))) {
      for (const id of matched(providers, match[1])) alternatives.add(id);
    }
    if (alternatives.size) return alternatives.size === 1 ? [...alternatives][0] : "";
    const named = matched(vendors, text);
    return named.length === 1 ? named[0] : "";
  }

  function libraryFolder(text) {
    const quoted = text.match(/\b(?:folder\s+(?:named\s+)?|(?:into|to|under)\s+(?:my data\s*\/\s*)?)["']([^"']+)["']/i);
    const inline = text.match(/\b(?:into|to|under|folder)\s+(?:my data\s*\/\s*)?([^,;!?\s]+\/[^,;!?\s]+)(?=\s|[;,!?]|$)/i);
    const myData = text.match(/\b(?:into|to|under)\s+my data\s*\/\s*([^,;!?\s]+)(?=\s|[;,!?]|$)/i);
    const found = quoted || inline || myData;
    const destination = (found?.[1] || "").trim().replace(/\.$/, "");
    const folder = destination.replace(/^my data\s*\/\s*/i, "");
    return { folder: safeFolder(folder) ? folder : "", invalid: !!destination && !safeFolder(folder), explicit: !!destination, text: found?.[0] || "" };
  }

  function isoDate(year, month, day) {
    const value = `${year}-${String(month).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
    const date = new Date(value + "T00:00:00Z");
    return Number.isFinite(+date) && date.toISOString().slice(0, 10) === value ? value : "invalid-date";
  }

  function normalizeEnglishDates(text) {
    const dayFirstRange = new RegExp(`\\b${dayWord}\\s*${rangeWord}\\s*${dayWord}\\s+(${monthWord})\\.?[ ,]+(\\d{4})\\b`, "gi");
    const monthFirstRange = new RegExp(`\\b(${monthWord})\\.?\\s+${dayWord}\\s*${rangeWord}\\s*${dayWord}[ ,]+(\\d{4})\\b`, "gi");
    const dayFirst = new RegExp(`\\b${dayWord}\\s+(${monthWord})\\.?[ ,]+(\\d{4})\\b`, "gi");
    const monthFirst = new RegExp(`\\b(${monthWord})\\.?\\s+${dayWord}[ ,]+(\\d{4})\\b`, "gi");
    const date = (month, day, year) => isoDate(year, months.get(month.toLowerCase()), Number(day));
    const range = (month, from, to, year) => date(month, from, year) + " to " + date(month, to, year);
    return text.replace(dayFirstRange, (_, from, to, month, year) => range(month, from, to, year))
      .replace(monthFirstRange, (_, month, from, to, year) => range(month, from, to, year))
      .replace(dayFirst, (_, day, month, year) => date(month, day, year))
      .replace(monthFirst, (_, month, day, year) => date(month, day, year));
  }

  function symbolIn(text) {
    const option = text.match(/\b([A-Z0-9.]{1,6}) *(\d{6}[CP]\d{8})\b/i);
    if (option && /\b(?:databento|OPRA\.PILLAR)\b/i.test(text)) return option[1].toUpperCase().padEnd(6) + option[2].toUpperCase();
    const explicit = text.match(/\b(?:symbol|ticker|contract)\s*[=:]?\s*["']?([A-Za-z0-9][A-Za-z0-9./:_-]*)/i)?.[1];
    const following = text.match(/\bfor\s+([A-Za-z][A-Za-z0-9./:_-]{0,29})\b/i)?.[1];
    const positional = text.match(/\b(?:import|download|pull|fetch|get|save)\s+([A-Za-z][A-Za-z0-9./:_-]{0,29})(?=\s+(?:\d+[ -]?(?:minute|hour|second|day|week)s?\b|\d+(?:s|m|h|d|w)\b|daily\b|hourly\b|weekly\b|(?:historical\s+)?(?:ticks?|trades|candles|quotes|ohlcv|bars|statistics|settlements?|open interest|cleared volume)\b))/i)?.[1];
    return [explicit, following, positional].filter(Boolean).map((token) => token.replace(/\.$/, ""))
      .find((token) => !reserved.has(token.toLowerCase())) || "";
  }

  function timeframeIn(text) {
    const compact = text.match(/\b(?:1s|30s|1m|5m|15m|30m|1h|4h|1d|1w)\b/i);
    if (compact) return compact[0].toLowerCase();
    const interval = text.match(/\b(\d+)[ -]+(second|minute|hour|day|week)s?(?=\s+(?:bars|candles|ohlcv|interval|data)\b)/i);
    if (interval) return interval[1] + interval[2][0].toLowerCase();
    return text.match(/\b(?:hourly|daily|weekly)(?=\s+(?:bars|candles|ohlcv)\b)/i)?.[0]
      .toLowerCase().replace(/^hourly$/, "1h").replace(/^daily$/, "1d").replace(/^weekly$/, "1w") || "";
  }

  function utcTimes(text) {
    const full = text.match(/\b(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}(?::\d{2})?)(?:Z|\+00:00|\s+UTC)?\s*(?:to|through|until|and|–|—|,)\s*(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}(?::\d{2})?)(?:Z|\+00:00|\s+UTC)?(?=\s|[,.!?]|$)/i);
    const same = text.match(/\b(\d{4}-\d{2}-\d{2})(?:[T ]|\s+from\s+)(\d{2}:\d{2}(?::\d{2})?)(?:Z|\+00:00|\s+UTC)?\s*(?:to|through|until|and|–|—)\s*(\d{2}:\d{2}(?::\d{2})?)(?:Z|\+00:00|\s+UTC)?(?=\s|[,.!?]|$)/i);
    const on = text.match(/\b(\d{2}:\d{2}(?::\d{2})?)(?:Z|\+00:00|\s+UTC)?\s*(?:to|through|until|and|–|—)\s*(\d{2}:\d{2}(?::\d{2})?)(?:Z|\+00:00|\s+UTC)?\s+on\s+(\d{4}-\d{2}-\d{2})\b/i);
    const range = full ? [full[1], full[2], full[3], full[4]] :
      same ? [same[1], same[2], same[1], same[3]] :
      on ? [on[3], on[1], on[3], on[2]] : null;
    if (!range) return null;
    const stamp = (day, time) => day + "T" + (time.length === 5 ? time + ":00" : time) + "Z";
    return [stamp(range[0], range[1]), stamp(range[2], range[3])];
  }

  function draft(text) {
    const value = String(text || "").trim();
    const cmeFigure = /\b(?:settlements?|open interest|cleared volume)\b/i.test(value);
    const native = value.match(/\b(cmbp-1|cbbo-1[sm]|bbo-1[sm]|tcbbo|tbbo|mbp-1|mbp-10|mbo)\b/i)?.[1]?.toLowerCase();
    const series = [
      [/\bdividends?\b/i, "dividends"], [/\b(?:stock )?splits?\b/i, "splits"],
      [/\bshort interest\b/i, "short_interest"], [/\bshort volume\b/i, "short_volume"],
      [/\bIPOs?\b/i, "ipos"], [/\bbalance sheets?\b/i, "balance_sheets"],
      [/\bincome statements?\b/i, "income_statements"], [/\bcash flow statements?\b/i, "cash_flow_statements"],
      [/\b(?:SEC|EDGAR) filings?\b/i, "sec_filings"],
      [/\binstrument definitions?\b/i, "definition"], [/\bstatistics\b/i, "statistics"],
      [/\btrading status\b/i, "status"], [/\bauction imbalance\b/i, "imbalance"],
    ].find(([pattern]) => pattern.test(value))?.[1];
    if (!/^(?:(?:hi[, ]+|please\s+|(?:can|could|would|will) you\s+)(?:please\s+)?)*(?:import|download|pull|fetch|get|save)\b/i.test(value) ||
        !(native || series || cmeFigure && /\b(?:CME|Globex)\b/i.test(value) || /\b(?:histor(?:y|ical)|data|candles|ohlcv|ticks?|prices|trades|quotes|bars|economic calendar|order (?:book|events)|level\s*[123]|L[123])\b/i.test(value))) return null;
    const calendar = /\beconomic calendar\b/i.test(value);
    const destination = libraryFolder(value);
    const source = sourceIn(value.replace(destination.text, ""), calendar);
    const product = calendar ? "events" : /\b(?:level\s*3|L3|order events|MBO)\b/i.test(value) ? "orders"
      : /\b(?:level\s*2|L2|order book|MBP-10)\b/i.test(value) ? "book"
      : source === "polymarket" && /\b(?:price|prices|probability|probabilities)\b/i.test(value) ? "prices"
      : /\btrades\b/i.test(value) ? "trades"
      : native || /\b(?:level\s*1|L1|quotes)\b/i.test(value) ? "quotes"
      : /\bticks?\b/i.test(value) && ["lse", "cme", "nasdaq"].includes(source) ? (source === "lse" ? "tick" : "trades")
      : source === "cme" && cmeFigure ? "statistics"
      : /\b(?:candles|ohlcv|bars)\b/i.test(value) ? "candles" : series || "";
    const dates = normalizeEnglishDates(value);
    const date = dates.match(/\b(\d{4}-\d{2}-\d{2})\s*(?:to|through|until|and|[-–—,])\s*(\d{4}-\d{2}-\d{2})\b/i);
    const intraday = utcTimes(dates);
    const hasClock = /\b\d{1,2}:\d{2}\b/.test(dates);
    const oneDate = dates.match(/\b(?:on|for)\s+(\d{4}-\d{2}-\d{2})\b/i);
    const unresolvedDate = dates.includes("invalid-date") ||
      (!date && !oneDate && !intraday && new RegExp(
        `\\b(?:on|from|between|for)\\s+(?:${dayWord}\\s+(?:${monthWord})|(?:${monthWord})\\.?\\s+${dayWord}|\\d{1,2}/\\d{1,2}/\\d{2,4})\\b`, "i").test(dates));
    const dataset = calendar ? "economic_calendar" : value.match(/\b(?:dataset|market|class)\s+(?!data\b)(?:[":] *)?([\w.:-]+)/i)?.[1] ||
      (source === "cme" && product === "statistics" ? "cme_statistics" : "") ||
      ((source === "cme" || source === "nasdaq") && product ? source : "") ||
      (source === "polymarket" ? "prediction_markets" : "") ||
      (source === "massive" && series ? "stocks" : "") ||
      (source === "databento" ? value.match(/\b[A-Z]{4}\.[A-Z0-9]{3,16}\b/i)?.[0]?.toUpperCase() : "") || "";
    const symbol = symbolIn(value);
    const downloads = /\bdownloads\b/i.test(value);
    const wantsOwn = /\b(?:own|new|separate) folder\b/i.test(value);
    const relative = value.match(/\b(?:last|past|previous) (\d{1,4}|one|two|three|four|five|six|seven|eight|nine|ten) (days?|weeks?|hours?)\b/i);
    const count = relative && (numbers.get(relative[1].toLowerCase()) ?? Number(relative[1]));
    const hours = count && /^hour/i.test(relative[2]) ? count : 0;
    const days = count && !hours ? count * (/^week/i.test(relative[2]) ? 7 : 1) : 0;
    const previousWeek = /\b(?:last|previous) (?:calendar )?week\b/i.test(value);
    const yesterday = /\byesterday\b/i.test(value);
    return {
      source, product, dataset, symbol: calendar ? "" : symbol,
      ...(source === "databento" && native ? { schema: native } : {}),
      region: calendar ? value.match(/\b(?:region|country)\s*[:=]?\s*([A-Z]{2,3})\b/)?.[1] || "" : "",
      event: calendar ? value.match(/\bevent\s*[:=]?\s*["']([^"']+)["']/i)?.[1] || "" : "",
      timeframe: product === "tick" || product === "trades" && /\bticks?\b/i.test(value) ? "tick" : timeframeIn(value),
      days, hours, previousWeek, yesterday, unresolvedDate,
      start: !unresolvedDate && (intraday?.[0] || (!hasClock && (date?.[1] || oneDate?.[1]))) || "",
      end: !unresolvedDate && (intraday?.[1] || (!hasClock && (date?.[2] || oneDate?.[1]))) || "",
      intraday: !!intraday || hasClock || hours > 0,
      folder: destination.folder || (!destination.invalid && (downloads || wantsOwn) ?
        "Downloads" + (wantsOwn && symbol ? "/" + symbol.replace(/[/:]/g, "-") : "") : ""),
      unresolvedFolder: destination.invalid,
      ownFolder: wantsOwn && !destination.explicit,
    };
  }

  function relativeDates(draft, now = new Date()) {
    if (!(draft.hours || draft.previousWeek || draft.yesterday || draft.days)) return null;
    const instant = new Date(now);
    if (!Number.isFinite(+instant)) return null;
    if (draft.hours > 0) {
      const last = Math.floor(+instant / 1000) * 1000;
      const utc = (millis) => new Date(millis).toISOString().replace(/\.000Z$/, "Z");
      return [utc(last - draft.hours * 3600000), utc(last)];
    }
    const dayMs = 86400000;
    const day = (millis) => new Date(millis).toISOString().slice(0, 10);
    const today = day(instant);
    const anchor = Date.parse(today + "T00:00:00Z");
    if (draft.previousWeek) {
      const weekday = (new Date(anchor).getUTCDay() + 6) % 7;
      const end = anchor - (weekday + 1) * dayMs;
      return [day(end - 6 * dayMs), day(end)];
    }
    if (draft.yesterday) return [day(anchor - dayMs), day(anchor - dayMs)];
    if (draft.days > 0) return [day(anchor - (draft.days - 1) * dayMs), today];
    return null;
  }

  function canAutoImport(draft) {
    const hasRange = draft.start && draft.end || draft.days || draft.hours || draft.yesterday || draft.previousWeek;
    return Boolean(draft.source && (draft.symbol || draft.product === "events") && hasRange &&
      draft.product && (draft.product !== "candles" || draft.timeframe) &&
      !draft.unresolvedDate && !draft.unresolvedFolder);
  }

  function savedPath(entry, root) {
    if (!entry?.file) return "";
    if (/^(?:[A-Za-z]:[\\/]|[\\/])/.test(entry.file)) return entry.file;
    const sep = root && root.includes("\\") ? "\\" : "/";
    if (!root) return entry.file;
    const relative = entry.file.replace(/[\\/]/g, sep);
    return root.replace(/[\\/]+$/, "") + sep + relative;
  }

  window.ChatImports = { draft, relativeDates, savedPath, safeFolder, canAutoImport };
})();
