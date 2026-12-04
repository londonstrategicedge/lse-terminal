/* Commands operate on applied studies. A saved Pine document is a separate resource. */
const ChartControls = (() => {
  const norm = s => String(s || "").toLowerCase().replace(/[_\W]+/g, " ").trim();
  const study = "(?:indicators?|stud(?:y|ies)|overlays?)";
  const articles = /^(?:(?:all of|all|the|my|this|that|a|an)\s+)+/i;

  function parse(raw, inventory = []) {
    let t = raw.trim().replace(/[’]/g, "'").replace(/^(?:hey[, ]+)?(?:can|could|would|will) you\s+/i, "")
      .replace(/^please[\s,]+/i, "").replace(/[.!?]+$/g, "").trim();
    // Only a standalone action may take the local shortcut. The model can
    // prepare compound requests for review with the broader chart context.
    t = t.replace(/[.!]\s*i (?:don't like|do not like|don't want) (?:them|it|these|those)(?: anymore)?$/i, "");
    if (!t || /[\n\`;!?]|\.\s+|\b(?:unless|if|instead|then|don't|do not|and (?:add|draw|make|switch|change|open))\b/i.test(t)) return null;
    const style = /^(?:switch|change|set|use|show)\s+(?:(?:this |my |the )?chart\s+)?(?:type\s+)?(?:to\s+)?(?:a\s+)?(line|area|bars?|candles?|candlesticks?)(?:\s+chart)?$/i.exec(t);
    if (style) return {op:"style",value:({"bar":"bars","candle":"candles","candlestick":"candles","candlesticks":"candles"})[style[1].toLowerCase()] || style[1].toLowerCase()};
    const interval = /^(?:switch|change|set)\s+(?:(?:this|my|the) )?(?:chart(?: interval| timeframe)?|timeframe|interval)?\s*(?:to\s+)?(?:a\s+)?(\d+)[ -]?(s(?:ec(?:ond)?s?)?|m(?:in(?:ute)?s?)?|h(?:ou)?rs?|h|days?|d|weeks?|w)(?:\s+chart)?$/i.exec(t);
    if (interval) return {op:"interval",value:interval[1]+interval[2][0].toLowerCase()};
    const book = /^(open|show|close|hide) (?:the |my )?(?:order book|orderbook)(?: panel)?$/i.exec(t);
    if (book) return {op:"book",value:/^(open|show)$/i.test(book[1])};
    const star = /^(add|remove) (?:this (?:symbol|stock|pair)|the current (?:symbol|stock|pair)|it) (?:to|from) (?:my|the) watchlist$/i.exec(t);
    if (star) return {op:"star",value:star[1].toLowerCase()==="add"};
    if (/^(?:undo|undo (?:that|the last (?:change|removal)|the indicator removal)|restore (?:my |the )?(?:last |removed )?(?:indicators|studies))$/i.test(t)) return {op:"undo"};
    if (/^(?:list|show|what(?:'s| are)?|which)\b/i.test(t) && /\b(?:indicators?|studies|overlays?)\b/i.test(t) &&
        !/\b(?:how|make|create|add|edit|draw|would|should|could|good|best|recommend|code|source|for|mean|do|can)\b/i.test(t) &&
        (/^(?:list|show) (?:me )?(?:(?:all|the|my|current|active|applied|chart) )*(?:indicators?|studies|overlays?)(?: (?:on|in) (?:this|my|the|that) (?:chart|screen))?$/i.test(t) ||
         /^(?:what|which)\b.*\b(?:applied|active|using|on (?:this|my|the) (?:chart|screen))\b/i.test(t))) return {op:"list"};
    const edit = /^(?:open (?:the )?(?:pine(?: script)?|source|code)(?: editor)? (?:for|of)|show (?:me )?(?:the )?(?:pine(?: script)?|source|code) (?:for|of)|edit|select)\s+(.+)$/i.exec(t);
    const action = /^(?:remove|delete|clear|hide|turn off|take off|get rid of|strip)\s+(.+)$/i.exec(t);
    const keep = /^(?:keep|leave)\s+(?:only|just)\s+(.+)$/i.exec(t);
    if (!action && !edit && !keep) return null;
    let target = (action || edit || keep)[1].replace(/\s+(?:from|on|off|in) (?:my|this|the|our|current) (?:screen|chart|view)$/i,"").trim();
    if (/\b(?:script file|files?|saved|library|strategy|strategy code|workspace files?)\b/i.test(target)) return null;
    if (action && new RegExp("^(?:all(?: of)?|every|both)(?: the| my| chart)? "+study+"$","i").test(target))
      return {op:"remove", all:true};
    if (action && new RegExp("^(?:the |my |chart )?"+study+"$","i").test(target)) return {op:"pick"};
    if (action && /^all\b/i.test(target) && /\bexcept\b/i.test(target)) {
      const parts = target.split(/\s+except\s+/i);
      if (parts.length !== 2 || !new RegExp("^all(?: the| my| chart)? "+study+"$","i").test(parts[0])) return null;
      target = parts[1]; return {op:"keep", targets:[target]};
    }
    const selected = /^(?:(?:the|this|my) )?(?:selected|highlighted)(?: (?:indicator|study|overlay))?$|^(?:it|this indicator|that study)$/i.test(target);
    if (selected) return {op:action?"remove":keep?"keep":/^select/i.test(t)?"select":"edit", selected:true};
    target = target.replace(articles,"").replace(/\s+(?:indicator|study|overlay)$/i,"").replace(/^["'“]|["'”]$/g,"").trim();
    if (!target) return null;
    const multiple = target.split(/\s*(?:,|\s+and\s+)\s*/i).filter(Boolean);
    const targets = match(target, inventory).length || multiple.length < 2 ||
      !multiple.every(part=>match(part, inventory).length) ? [target] : multiple;
    if (!targets.some(part=>match(part, inventory).length) &&
        !new RegExp("\\b"+study+"\\b|\\bpine\\b","i").test(t) && !keep) return null;
    return {op:action?"remove":keep?"keep":/^select/i.test(t)?"select":"edit",targets};
  }

  function match(target, inventory) {
    if (inventory.some(i=>i.id===target)) return inventory.filter(i=>i.id===target);
    const kind = /^(built[- ]?in|native|pine)\s+/i.exec(target);
    if (kind) inventory = inventory.filter(i=>kind[1].toLowerCase() === "pine" ? i.kind === "Pine" : !i.kind);
    const q = norm(kind ? target.slice(kind[0].length) : target);
    if (!q) return [];
    const exact = inventory.filter(i => i.id === target || norm(i.title) === q || norm(i.name) === q);
    if (exact.length) return exact;
    return inventory.filter(i => {
      const words = norm(i.title+" "+(i.name || "")).split(" ");
      return q.split(" ").every(t => words.includes(t));
    });
  }

  function nativeRows(config) {
    const rows = [];
    for (const [key, value] of Object.entries(config || {})) {
      if (key === "customIndicators") {
        for (const c of value || []) if (c.enabled !== false) rows.push({id:"custom:"+c.id, title:c.name || c.id});
      } else if (value?.enabled && key === "movingAverages") {
        for (const [n,line] of (value.lines || []).entries()) rows.push({id:"ma:"+n,title:line.type+" "+line.period});
      } else if (value?.enabled) {
        rows.push({id:"native:"+key, name:key, title:key.replace(/([a-z])([A-Z])/g,"$1 $2").toUpperCase()});
      }
    }
    return rows;
  }

  function without(config, ids) {
    const next = structuredClone(config);
    for (const [key,value] of Object.entries(next)) {
      if (key === "movingAverages" && value.enabled) {
        value.lines = value.lines.filter((_, i) => !ids.has("ma:"+i));
        value.enabled = value.lines.length > 0;
      } else if (key === "customIndicators") {
        for (const c of value || []) if (ids.has("custom:"+c.id)) c.enabled = false;
      } else if (ids.has("native:"+key)) value.enabled = false;
    }
    return next;
  }

  function resolve(command, inventory, selected) {
    if (command.all && command.op === "remove") return inventory;
    if (command.selected) {
      const picked = inventory.find(i => i.id === selected);
      if (!picked) throw new Error("Select a study on the chart or tell me its name.");
      return [picked];
    }
    const targets = command.targets || [];
    if (!targets.length) throw new Error("Which study? " + inventory.map(i => i.title).join(", "));
    const matches = new Set();
    for (const target of targets) {
      const rows = match(target, inventory);
      if (rows.length !== 1) throw new Error(rows.length ? "Which one? " + rows.map(r => r.title+" ("+(r.kind || "built-in")+")").join(", ")
        : "I couldn't find “"+target+"” on this chart. Applied studies: "+(inventory.map(i=>i.title).join(", ") || "none")+".");
      matches.add(rows[0]);
    }
    return inventory.filter(i => command.op === "keep" ? !matches.has(i) : matches.has(i));
  }

  // Model proposals use exact IDs from this turn's inventory and a visible Apply button.
  const instruction = "You can manage studies on the chart. For a chart-control request, use one fenced lse-studies JSON block with op list, remove, keep, select or edit and targets as an array of exact inventory IDs; remove all uses {\"op\":\"remove\",\"all\":true}. The user can apply the proposed action. Describe it as pending until the terminal reports the result. For new or revised drawings use the lse-chart and Pine format.";
  function proposal(text) {
    const m = /^ {0,3}\x60{3}lse-studies\s*\r?\n([^\x60]{1,4000})\r?\n\x60{3}\s*$/m.exec(text);
    if (!m) return null;
    try {
      const v = JSON.parse(m[1]);
      if (!v || !["list","remove","keep","edit","select"].includes(v.op)) return null;
      if (v.op === "list") return {op:"list"};
      if (v.op === "remove" && v.all === true) return {op:"remove",all:true};
      if (!Array.isArray(v.targets) || !v.targets.length || v.targets.length > 50 ||
          !v.targets.every(t => typeof t === "string" && t.length && t.length < 240)) return null;
      return {op:v.op,targets:v.targets};
    } catch { return null; }
  }
  return {parse, match, nativeRows, without, resolve, instruction, proposal};
})();
if (typeof module !== "undefined") module.exports = ChartControls;
