"use strict";
/* Pinned answers on WORKSPACE > DASHBOARD.

   A pin is one of the dashboard's own widgets (dash/dash.js) that keeps a question in place of code:
     {id, title, code: "", w, h, every: 0 | 60 | 300 | 3600, pin: {tool, args, view: "table" | "chart", column, since}}
   (engine/pins.py says the whole of it). It is saved, moved, resized and refreshed as every widget is, and drawn in
   the same sealed frame with the same ui.table and ui.line; what it draws comes from the engine (POST /api/pins/run),
   which asks the same tool the same question again: no model, no credits. Its head: the title, when it last
   refreshed, a refresh button and a menu (rename, how often, as a table or a chart, remove). A refresh that fails
   keeps the last rows and says why in one line.

   dash.js calls dashPinClean (what of a stored pin is kept) and dashPinCard (a pin's head and frame); everything
   else is here. Loaded after dash.js, whose names it uses: dash, dashBoard, dashSave, dashRender, dashButton, dashEl,
   dashLoad, dashOpen, dashVisible, dashRemoteChanged, DASH_CALLS, openDash. */

const PIN_EVERY = [[0, "When the board opens"], [60, "Every minute"], [300, "Every 5 minutes"], [3600, "Every hour"]];
const pinBoard = { kept: new Map(), last: new Map(), force: new Set(), heads: new Map(), menu: null, undo: null };

// What a stored pin keeps: its question and how it is shown, nothing else (the rows are never stored).
function dashPinClean(p) {
  if (!p || typeof p !== "object" || typeof p.tool !== "string" || !/^[a-z_.]{2,40}$/.test(p.tool)) return null;
  const args = p.args && typeof p.args === "object" && !Array.isArray(p.args) ? p.args : {};
  try { if (JSON.stringify(args).length > 8000) return null; } catch (e) { return null; }
  const out = { tool: p.tool, args, view: p.view === "chart" ? "chart" : "table" };
  if (typeof p.column === "string" && p.column) out.column = p.column.slice(0, 60);
  if (typeof p.since === "string" && /^\d{4}-\d{2}-\d{2}$/.test(p.since)) out.since = p.since;
  return out;
}

// The frame's code: the same for every pin; what to draw comes with the answer (dash/widget.js runs it). It asks the
// page for its answer as the runtime's own calls do (a numbered message, answered under the same number), under
// "pin", which the bridge answers here: the runtime's list of calls for coded widgets stays as it is.
function pinCode(id) {
  return "// A pinned answer: the Terminal asks the same tool again, with no model and no credits.\n" +
    "const a = await new Promise((done, fail) => {\n" +
    "  const call = 1e9 + Math.floor(Math.random() * 1e9);\n" +
    "  const heard = (e) => {\n" +
    "    const d = e.data;\n" +
    "    if (e.source !== parent || !d || d.lse !== 1 || d.reply !== call) return;\n" +
    "    removeEventListener(\"message\", heard);\n" +
    "    if (d.ok) done(d.value); else fail(new Error(String(d.error || \"The pin could not be read.\")));\n" +
    "  };\n" +
    "  addEventListener(\"message\", heard);\n" +
    "  parent.postMessage({ lse: 1, call, method: \"pin\", args: { id: " + JSON.stringify(id) + " } }, \"*\");\n" +
    "});\n" +
    "if (a.chart) {\n" +
    "  ui.number(a.chart.last, { label: a.chart.label, sub: a.chart.sub, tone: a.chart.tone, decimals: a.chart.decimals });\n" +
    "  ui.line(a.chart.points, { area: true, decimals: a.chart.decimals });\n" +
    "} else if (a.columns.length) {\n" +
    "  ui.table(a.rows, { columns: a.columns, empty: a.empty, fit: true });\n" +
    "} else {\n" +
    "  ui.text(a.words || a.empty, { dim: true });\n" +
    "}\n";
}

function pinFind(id) {
  for (const b of dash.doc.boards) {
    const w = b.widgets.find((x) => x.id === id);
    if (w) return { board: b, widget: w };
  }
  return null;
}

const pinQuestion = (pin) => JSON.stringify([pin.tool, pin.args, pin.since || ""]);
const pinFigure = (v, decimals) => (typeof v === "number" && isFinite(v)
  ? v.toLocaleString("en-GB", decimals == null ? { maximumSignificantDigits: 6 } : { minimumFractionDigits: decimals, maximumFractionDigits: decimals })
  : "–");
/* A figure in a column that mixes sizes (a watchlist: EUR/USD 1.08808 beside AAPL 348.52) keeps its own places: more
   than the column's when it has them, and a large figure with fewer is filled to two at most, not to an FX pair's five. */
function pinMixed(v, decimals, stock = false, small = 0) {
  if (typeof v !== "number" || !isFinite(v)) return v == null || v === "" ? "–" : String(v);
  const column = decimals || 0, whole = String(Math.trunc(Math.abs(v))).length;
  let own = (String(v).split("e")[0].split(".")[1] || "").length;
  if (own > 8) own = column;                                    // a sum's stray digits (0.30000000000000004), not places
  // A figure under 10 takes the most places any figure under 10 of its column has, so EUR/USD's
  // 1.08710 (sent as 1.0871) stands at five places beside GBP/USD's 1.30437
  if (!stock && Math.abs(v) < 10 && small > own) own = Math.min(small, 6);
  // A share, an index or a coin of a dollar or more is priced to the cent (NVDA 133.13, not 133.1262); a
  // currency pair keeps its own places (EUR/USD 1.08786)
  if (stock && Math.abs(v) >= 1) return v.toLocaleString("en-GB", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const places = own >= column ? Math.min(own, 6) : whole >= 2 ? Math.max(own, Math.min(column, 2)) : column;
  return v.toLocaleString("en-GB", { minimumFractionDigits: places, maximumFractionDigits: places });
}
const PIN_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
function pinDay(seconds) {
  const d = new Date(seconds * 1000);
  return d.getUTCDate() + " " + PIN_MONTHS[d.getUTCMonth()] + (d.getUTCFullYear() !== new Date().getUTCFullYear() ? " " + d.getUTCFullYear() : "");
}
function pinClock(seconds) {
  const d = new Date(seconds * 1000), p = (n) => (n < 10 ? "0" + n : "" + n);
  return p(d.getHours()) + ":" + p(d.getMinutes()) + ":" + p(d.getSeconds());
}

/* What the frame draws, from the engine's answer and how the pin is shown: a table's rows and columns, or a chart's
   points with the last figure over it and its change since the first ("+2.41 (+0.69%) since 26 Oct"). */
function pinDrawn(pin, a) {
  const columns = (a.columns || []).map((c) => {
    const col = { key: c.key, label: c.label };
    if (c.kind === "number") { col.align = "right"; if (!c.mixed) col.decimals = c.decimals; }
    if (c.align) col.align = c.align;
    return col;
  });
  // a column of mixed sizes is written out here, figure by figure: what the frame is sent crosses as plain values
  const mixed = (a.columns || []).filter((c) => c.kind === "number" && c.mixed);
  // a row is a currency pair's when one of its words is one ("EUR/USD", "EUR_USD"); else its prices are to the cent
  const pair = (r) => Object.values(r || {}).some((v) => typeof v === "string" && /^[A-Z]{3}[/_][A-Z]{3}$/.test(v));
  const priced = (c) => /^(last|close|price|open|high|low|bid|ask|mid|value)$/i.test(String(c.label || c.key || ""));
  const placesOf = (v) => { const p = (String(v).split("e")[0].split(".")[1] || "").length; return p > 8 ? 0 : p; };
  const small = Object.fromEntries(mixed.map((c) => [c.key, Math.max(0, ...(a.rows || [])
    .filter((r) => typeof r[c.key] === "number" && Math.abs(r[c.key]) < 10 && !(priced(c) && !pair(r) && Math.abs(r[c.key]) >= 1))
    .map((r) => placesOf(r[c.key])))]));
  const rows = !mixed.length ? a.rows || [] : (a.rows || []).map((r) => {
    const row = { ...r };
    for (const c of mixed) row[c.key] = pinMixed(r[c.key], c.decimals, priced(c) && !pair(r), small[c.key]);
    return row;
  });
  const out = { columns, rows, empty: a.empty || "No rows in this answer now.", words: a.words || "", chart: null };
  if (pin.view !== "chart" || !a.chart || !Array.isArray(a.t)) return out;
  const key = pin.column && (a.numbers || []).includes(pin.column) ? pin.column : a.line;
  const column = (a.columns || []).find((c) => c.key === key);
  if (!column) return out;
  const points = [];
  (a.rows || []).forEach((r, i) => { const t = a.t[i], v = r[key]; if (typeof t === "number" && typeof v === "number") points.push({ t, v }); });
  points.sort((x, y) => x.t - y.t);
  if (points.length < 2) return out;
  const first = points[0], last = points[points.length - 1], change = last.v - first.v;
  const pct = first.v ? (change / Math.abs(first.v)) * 100 : null;
  const sign = (v) => (v > 0 ? "+" : v < 0 ? "−" : "");
  const sub = sign(change) + pinFigure(Math.abs(change), column.decimals) +
    (pct === null ? "" : " (" + sign(pct) + Math.abs(pct).toFixed(2) + "%)") + " since " + pinDay(first.t);
  out.chart = { points, last: last.v, label: column.label, sub, decimals: column.decimals,
    tone: change > 0 ? "up" : change < 0 ? "down" : undefined };
  return out;
}

/* The bridge's answer to a pin's frame ("pin"): the engine's answer for the pin's question (from its short cache unless the
   refresh button asked), kept here too, so a refresh that fails shows the last rows. It never throws: a pin that has
   never had rows says why in its body. */
async function pinAnswer(id) {
  const found = pinFind(String(id || ""));
  if (!found || !found.widget.pin) return pinDrawn({ view: "table" }, { words: "This pin is no longer on the board." });
  const w = found.widget, pin = w.pin, question = pinQuestion(pin);
  const forced = pinBoard.force.delete(w.id);
  const maxAge = forced ? 0 : w.every ? Math.max(5, w.every - 5) : 30;
  let answer = null, failed = "";
  try {
    answer = await Toolbox.api("/api/pins/run", { method: "POST",
      body: { tool: pin.tool, args: pin.args, since: pin.since || null, max_age: maxAge } });
  } catch (err) { failed = String((err && err.message) || err); }
  // A tool that is gone is said so, with what to do, in the person's words (not the engine's to a model)
  const gone = /^There is no saved tool '([^']+)' to pin\.?$/.exec(failed);
  if (gone) failed = `The tool ${gone[1]} was deleted. Remove this pin, or add the tool again.`;
  const kept = pinBoard.kept.get(w.id);
  if (!answer && kept && kept.question === question) answer = { ...kept.answer, failed, failed_at: Date.now() / 1000 };
  if (!answer) {
    pinBoard.last.set(w.id, { failed, never: true });
    return pinDrawn(pin, { words: gone ? failed : "Could not read this answer: " + failed });
  }
  if (!answer.failed && (answer.columns || []).length) pinBoard.kept.set(w.id, { question, answer });
  pinBoard.last.set(w.id, answer);
  return pinDrawn(pin, answer);
}

/* A pin's head and frame, for dash.js's dashCard: the head keeps the title and its state line, and gains the refresh
   button and the menu; one line under it says when a refresh failed. Returns what dashCard starts its frame with. */
function dashPinCard(w, { card, head, title, state, body, rerun }) {
  card.classList.add("pin-card");
  title.title = w.title;
  const fail = dashEl("div", "pin-fail hidden");
  fail.setAttribute("role", "status");
  card.insertBefore(fail, body);
  const refresh = dashButton("↻", "dash-icon", () => { pinBoard.force.add(w.id); rerun(); }, "Refresh now");
  refresh.setAttribute("aria-label", "Refresh now");
  const more = dashButton("⋯", "dash-icon pin-more", () => pinMenu(w, more, title), "Rename, how often, table or chart, remove");
  more.setAttribute("aria-label", "More for " + w.title);
  more.setAttribute("aria-haspopup", "menu");
  more.setAttribute("aria-expanded", "false");
  head.appendChild(refresh);
  head.appendChild(more);
  pinBoard.heads.set(w.id, { card, head, title, state, fail, more });
  const onStatus = (status) => {
    const last = pinBoard.last.get(w.id) || {};
    const failed = status === "error" || last.failed;
    state.classList.toggle("err", !!failed);
    if (status === "running") { state.textContent = "Refreshing…"; return; }
    if (status !== "ok" && status !== "error") return;
    state.textContent = failed ? "Not refreshed" : last.at ? "Updated " + pinClock(last.at) : "";
    state.title = failed ? String(last.failed || "") : "";
    // the one line: only when the last rows stand in for a refresh that failed (else the body says it)
    const showing = failed && last.at && !last.never;
    fail.textContent = !showing ? "" : /^The tool \S+ was deleted\./.test(String(last.failed))
      ? String(last.failed) + " These are its rows of " + pinClock(last.at) + "."
      : "Showing the rows of " + pinClock(last.at) + ". The refresh at " + pinClock(last.failed_at || Date.now() / 1000) +
        " failed: " + String(last.failed);
    fail.title = fail.textContent;
    fail.classList.toggle("hidden", !showing);
  };
  return { widget: { id: w.id, title: w.title, code: pinCode(w.id), every: w.every }, onStatus };
}

/* ── the menu ─────────────────────────────────────────────────────────────────────────────────────────── */
function pinMenuClose(focus) {
  const m = pinBoard.menu;
  if (!m) return;
  pinBoard.menu = null;
  document.removeEventListener("pointerdown", m.outside, true);
  m.scroller?.removeEventListener("scroll", m.away);
  m.box.remove();
  m.opener.setAttribute("aria-expanded", "false");
  if (focus && m.opener.isConnected) m.opener.focus();
}

function pinMenu(w, opener, title) {
  if (pinBoard.menu) { const same = pinBoard.menu.opener === opener; pinMenuClose(same); if (same) return; }
  const last = pinBoard.last.get(w.id) || {};
  const box = dashEl("div", "pin-menu");
  box.setAttribute("role", "menu");
  box.setAttribute("aria-label", "Pin: " + w.title);
  const item = (words, run, { checked = null, disabled = false, hint = "" } = {}) => {
    const b = dashButton("", "pin-menu-item", () => { if (b.disabled) return; pinMenuClose(false); run(); }, hint);
    b.setAttribute("role", checked === null ? "menuitem" : "menuitemradio");
    if (checked !== null) b.setAttribute("aria-checked", checked ? "true" : "false");
    b.appendChild(dashEl("span", "pin-menu-mark", checked ? "✓" : ""));
    b.appendChild(dashEl("span", null, words));
    b.disabled = disabled;
    box.appendChild(b);
    return b;
  };
  const group = (words) => box.appendChild(dashEl("div", "pin-menu-group", words));
  const rule = () => box.appendChild(dashEl("div", "pin-menu-rule"));
  const change = (fn) => { fn(); dashSave(); dashRender(); };
  item("Rename", () => pinRename(w, title));
  rule();
  group("Refresh");
  for (const [secs, words] of PIN_EVERY) item(words, () => change(() => { w.every = secs; }), { checked: (w.every || 0) === secs });
  rule();
  group("Show as");
  item("Table", () => change(() => { w.pin.view = "table"; }), { checked: w.pin.view !== "chart" });
  const chartable = last.chart !== false;
  item("Line chart", () => change(() => { w.pin.view = "chart"; }), { checked: w.pin.view === "chart",
    disabled: !chartable, hint: chartable ? "" : "This answer has no time column with numbers to draw." });
  const numbers = (last.numbers || []).slice(0, 8);
  if (w.pin.view === "chart" && numbers.length > 1) {
    rule();
    group("Line of");
    const drawn = w.pin.column && numbers.includes(w.pin.column) ? w.pin.column : last.line;
    for (const key of numbers) {
      const label = ((last.columns || []).find((c) => c.key === key) || {}).label || key;
      item(label, () => change(() => { w.pin.column = key; }), { checked: key === drawn });
    }
  }
  rule();
  item("Remove", () => pinRemoveAsk(w));
  const host = document.getElementById("dash");
  host.appendChild(box);
  const at = opener.getBoundingClientRect(), from = host.getBoundingClientRect();
  box.style.top = Math.round(at.bottom - from.top + 4) + "px";
  box.style.right = Math.max(8, Math.round(from.right - at.right)) + "px";
  // Near the foot of the window the menu opens upward, so all of it is seen (it never runs off the bottom).
  // Where it has room neither way it opens on the side with more room, as tall as that room, and scrolls.
  const tall = box.getBoundingClientRect ? box.getBoundingClientRect().height : 0;
  const floor = Math.min(from.bottom, window.innerHeight || from.bottom) - 8, roof = Math.max(from.top, 0) + 8;
  const below = floor - (at.bottom + 4), above = (at.top - 4) - roof;
  if (tall && tall > below) {
    if (tall <= above) box.style.top = Math.round(at.top - from.top - 4 - tall) + "px";
    else if (above > below) {
      box.style.maxHeight = Math.max(120, Math.floor(above)) + "px";
      box.style.top = Math.round(at.top - from.top - 4 - Math.min(tall, Math.max(120, above))) + "px";
    } else box.style.maxHeight = Math.max(120, Math.floor(below)) + "px";
    box.style.overflowY = "auto";
  }
  const outside = (e) => { if (!box.contains(e.target) && e.target !== opener) pinMenuClose(false); };
  const scroller = host.querySelector(".dash-body"), away = () => pinMenuClose(false);   // the board moves: it closes
  pinBoard.menu = { box, opener, outside, scroller, away };
  document.addEventListener("pointerdown", outside, true);
  scroller?.addEventListener("scroll", away, { passive: true });
  opener.setAttribute("aria-expanded", "true");
  box.addEventListener("keydown", (e) => {
    const items = [...box.querySelectorAll(".pin-menu-item:not([disabled])")];
    const here = items.indexOf(document.activeElement);
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); pinMenuClose(true); }
    else if (e.key === "Tab") pinMenuClose(false);
    else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      const next = (here + (e.key === "ArrowDown" ? 1 : -1) + items.length) % items.length;
      items[next].focus();
    } else if (e.key === "Home" || e.key === "End") { e.preventDefault(); items[e.key === "Home" ? 0 : items.length - 1].focus(); }
  });
  const firstItem = box.querySelector(".pin-menu-item");
  if (firstItem) firstItem.focus();
}

// Rename in place: the title becomes a box; Enter or leaving it keeps the name, Escape leaves it as it was.
function pinRename(w, title) {
  const input = dashEl("input", "pin-title-input");
  input.value = w.title; input.maxLength = 80;
  input.setAttribute("aria-label", "Pin title");
  const head = title.parentNode;
  head.draggable = false;                 // the head is the widget's drag handle: not while its title is typed
  title.replaceWith(input);
  input.focus(); input.select();
  let done = false;
  const finish = (keep) => {
    if (done) return;
    done = true;
    const name = input.value.trim();
    if (keep && name && name !== w.title) { w.title = name; dashSave(); }
    title.textContent = w.title; title.title = w.title;
    input.replaceWith(title);
    head.draggable = true;
    const parts = pinBoard.heads.get(w.id);
    if (parts) { parts.more.setAttribute("aria-label", "More for " + w.title); parts.more.focus(); }
  };
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); finish(true); }
    else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); finish(false); }
  });
  input.addEventListener("blur", () => finish(true));
}

// Remove asks once, in the head itself; Undo puts it back where it was for a while after.
function pinRemoveAsk(w) {
  const head = pinBoard.heads.get(w.id);
  if (!head) return;
  const kept = [...head.head.childNodes].slice(2);
  for (const n of kept) n.remove();
  const ask = dashEl("span", "pin-ask", "Remove this pin?");
  const no = dashButton("Cancel", "dash-btn quiet pin-ask-btn", () => back(true));
  const yes = dashButton("Remove", "dash-btn act pin-ask-btn", () => pinRemove(w));
  const back = (focus) => { ask.remove(); yes.remove(); no.remove(); for (const n of kept) head.head.appendChild(n); if (focus) head.more.focus(); };
  head.head.appendChild(ask); head.head.appendChild(yes); head.head.appendChild(no);
  head.head.addEventListener("keydown", (e) => { if (e.key === "Escape" && ask.isConnected) { e.stopPropagation(); back(true); } });
  no.focus();
}

function pinRemove(w) {
  const found = pinFind(w.id);
  if (!found) return;
  const at = found.board.widgets.indexOf(found.widget);
  found.board.widgets.splice(at, 1);
  dashSave(); dashRender();
  pinUndo("Removed “" + w.title + "”.", () => {
    const board = dash.doc.boards.find((b) => b.id === found.board.id);
    if (!board) return;
    board.widgets.splice(Math.min(at, board.widgets.length), 0, found.widget);
    dashSave(); dashRender();
  });
}

// A neutral line at the top of the board with Undo, for fifteen seconds.
function pinUndo(words, undo) {
  clearTimeout(pinBoard.undo);
  const host = document.getElementById("dash");
  const bodyEl = host && host.querySelector(".dash-body");
  if (!bodyEl) return;
  const line = dashEl("div", "pin-undo");
  line.setAttribute("role", "status");
  line.appendChild(dashEl("span", null, words));
  line.appendChild(dashButton("Undo", "dash-btn quiet pin-undo-btn", () => { clearTimeout(pinBoard.undo); line.remove(); undo(); }));
  host.insertBefore(line, bodyEl);
  pinBoard.undo = setTimeout(() => line.remove(), 15000);
}

/* ── opening the board on a pin ───────────────────────────────────────────────────────────────────────── */
async function pinOpen(board, id) {
  if (dash.loaded) await dashRemoteChanged();          // the engine has just written it: read it again
  else await dashLoad();
  if (board && dash.doc.current !== board && dash.doc.boards.some((b) => b.id === board)) { dash.doc.current = board; dashSave(); }
  openDash();
  await new Promise((r) => setTimeout(r, 60));
  if (!dashVisible()) return;
  if (dash.doc.boards.some((b) => b.id === dash.doc.current) && document.querySelector(".dash-board.on") === null) dashRender();
  const card = id && document.querySelector('.dash-card[data-id="' + String(id).replace(/[^\w-]/g, "") + '"]');
  if (!card) return;
  card.scrollIntoView({ block: "nearest", behavior: "smooth" });
  card.classList.add("pin-new");
  setTimeout(() => card.classList.remove("pin-new"), 2400);
}

/* ── wiring ───────────────────────────────────────────────────────────────────────────────────────────── */
// A pin's frame asks "pin" (pinCode); it is answered here, through the dashboard's own bridge and its limits.
if (typeof DASH_CALLS === "object") DASH_CALLS.pin = { ttl: 0, run: (a) => pinAnswer(a && a.id) };
// The assistant's `dashboard` action with open=true: the window last used shows the board.
if (typeof Toolbox === "object") {
  Toolbox.on("pins_open", async (ev) => {
    if (typeof winTakesNavigation === "function" && !(await winTakesNavigation())) return;
    pinOpen(ev.board || "", ev.id || "");
  });
}
globalThis.DashPins = { open: pinOpen, clean: dashPinClean, card: dashPinCard, drawn: pinDrawn, answer: pinAnswer, state: pinBoard };
