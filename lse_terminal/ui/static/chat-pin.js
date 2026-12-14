"use strict";
/* Pin an answer to the dashboard, from the chat.

   Under the answer of a tool that only reads (lse_data, a saved tool through my_tools, get_candles, get_economics,
   get_positions, get_fills) the chat offers "Pin to dashboard", through the Toolbox's joint (ToolCards.addAction,
   toolbox.js). A small box under the card asks the title, the board when there are several, how often it refreshes
   and, for a series, table or chart; the engine keeps the question on the board (engine/pins.py, POST /api/pins) and
   the button then reads "Pinned · Open dashboard", which opens the board with the pin in view. The assistant's own
   pin (the terminal action `pin`) gets a card of its own (ToolCards.renderer). Nothing here edits the chat's core. */
(() => {
  const PINNABLE = new Set(["lse_data", "my_tools", "get_candles", "get_economics", "get_positions", "get_fills"]);
  const NOT_DATA = new Set(["", "help", "list", "save", "delete"]);
  const EVERY = [[0, "When the board opens"], [60, "Every minute"], [300, "Every 5 minutes"], [3600, "Every hour"]];
  const known = { pins: [], boards: [], reading: null, redraw: null };
  // A card's open box and the pin it made, kept beside the card's row and not in it (a saved chat keeps neither).
  const boxes = new WeakMap(), made = new WeakMap();

  const el = (tag, props, ...kids) => {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(props || {})) {
      if (value === undefined || value === null || value === false) continue;
      if (key === "text") node.textContent = value;
      else if (key === "class") node.className = value;
      else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
      else if (["value", "disabled", "type", "id", "name", "maxLength", "selected"].includes(key)) node[key] = value;
      else node.setAttribute(key, value === true ? "" : String(value));
    }
    for (const kid of kids.flat()) if (kid !== null && kid !== undefined && kid !== false) node.append(kid);
    return node;
  };
  // One spelling of a question, whatever order its keys came in (the page compares what it has with what is pinned).
  const canon = (value) => JSON.stringify(value, (key, v) => (v && typeof v === "object" && !Array.isArray(v)
    ? Object.fromEntries(Object.keys(v).sort().map((k) => [k, v[k]])) : v));

  // The question a card asked, as the engine keeps it (engine/pins.py question()).
  function questionOf(card) {
    if (card.tool === "lse_data" || card.tool === "my_tools") return { tool: card.tool, args: { tool: card.action, args: card.args || {} } };
    return { tool: card.tool, args: card.input || {} };
  }
  function pinnable(card) {
    if (!card || !PINNABLE.has(card.tool) || card.status !== "ok") return false;
    if ((card.tool === "lse_data" || card.tool === "my_tools") && NOT_DATA.has(String(card.action || ""))) return false;
    const r = card.result;
    if (r && typeof r === "object" && !Array.isArray(r) && typeof r.error === "string") return false;
    // Older chats can include dotted actions that are not local tools and cannot refresh.
    if (card.tool === "my_tools" && String(card.action).includes(".")) return false;
    return true;
  }
  function pinOf(question) {
    const want = canon([question.tool, question.args]);
    return known.pins.find((p) => canon([p.tool, p.args]) === want) || null;
  }
  // What is pinned now (GET /api/pins), read at the start and whenever the boards change.
  function read() {
    if (!globalThis.Toolbox) return Promise.resolve();
    known.reading = Toolbox.api("/api/pins").then((d) => {
      known.pins = Array.isArray(d.pins) ? d.pins : [];
      known.boards = Array.isArray(d.boards) ? d.boards : [];
      known.redraw?.();
    }).catch(() => {}).finally(() => { known.reading = null; });
    return known.reading;
  }
  function open(board, id) {
    if (globalThis.DashPins) globalThis.DashPins.open(board || "", id || "");
  }

  /* ── the small box under a card ─────────────────────────────────────────────────────────────────────── */
  function describe(a) {
    if (!a.columns || !a.columns.length) return "This answer is words, not a table, so there is nothing to pin.";
    const names = a.columns.map((c) => c.label);
    const shown = names.length > 6 ? names.slice(0, 6).join(", ") + " and " + (names.length - 6) + " more" : names.join(", ");
    return a.count + (a.count === 1 ? " row" : " rows") + " · " + shown + (a.rolls ? ". Its dates move forward each day." : ".");
  }
  function start(card) {
    const row = card.row;
    const box = { title: "", every: 0, view: "table", board: "", chart: false, ready: false, said: "Reading the answer again…",
      error: false, busy: false, focus: "title" };
    boxes.set(row, box);
    card.redraw();
    Promise.all([Toolbox.api("/api/pins/run", { method: "POST", body: { ...questionOf(card), max_age: 120 } }), read()])
      .then(([a]) => {
        if (boxes.get(row) !== box) return;
        if (!box.title) box.title = a.title || "";
        box.chart = !!a.chart;
        box.ready = !!(a.columns && a.columns.length);
        box.said = a.failed ? a.failed : describe(a);
        box.error = !box.ready || !!a.failed;
        card.redraw();
      })
      .catch((err) => {
        if (boxes.get(row) !== box) return;
        box.said = String((err && err.message) || err); box.error = true; box.ready = false;
        card.redraw();
      });
  }
  // The Pin button of a card, once the chat has drawn it again.
  const button = (row) => [...(row.el?.querySelectorAll?.(".tc-action") || [])].find((b) => /^Pin(ned)? /.test(b.textContent));
  function close(card, focusButton) {
    boxes.delete(card.row);
    card.redraw();
    if (focusButton) setTimeout(() => button(card.row)?.focus(), 0);
  }
  async function submit(card) {
    const row = card.row, box = boxes.get(row);
    if (!box || box.busy || !box.ready) return;
    if (!box.title.trim()) { box.said = "A title is needed."; box.error = true; box.focus = "title"; card.redraw(); return; }
    box.busy = true; box.said = "Pinning…"; box.error = false; card.redraw();
    try {
      const pinned = await Toolbox.api("/api/pins", { method: "POST", body: { ...questionOf(card), title: box.title.trim(),
        board: box.board || "", every: Number(box.every) || 0, view: box.view } });
      boxes.delete(row);
      made.set(row, pinned.id);
      row.pinned = pinned.id;        // Kept with the chat, so the card says Pinned after a reload too
      await read();
      card.redraw();
      setTimeout(() => button(row)?.focus(), 0);
    } catch (err) {
      box.busy = false; box.said = String((err && err.message) || err); box.error = true; card.redraw();
    }
  }
  function draw(card) {
    const row = card.row, box = boxes.get(row), host = row.el;
    if (!box || !host || !host.querySelector) return;
    const acts = host.querySelector(".tc-actions");
    if (!acts) return;
    host.querySelector(".pin-box")?.remove();
    const id = "pin-" + (row.id || Math.random().toString(36).slice(2, 8)).replace(/[^\w-]/g, "");
    const field = (name, label, input) => {
      input.id = id + "-" + name;
      input.addEventListener("focus", () => { box.focus = name; });
      return el("div", { class: "tb-field" }, el("label", { for: input.id, text: label }), input);
    };
    const title = el("input", { type: "text", maxLength: 80, value: box.title, autocomplete: "off",
      oninput: (e) => { box.title = e.target.value; } });
    const choose = (name, options, value, set) => {
      const s = el("select", { onchange: (e) => set(e.target.value) },
        options.map(([v, words]) => el("option", { value: String(v), text: words, selected: String(v) === String(value) })));
      s.value = String(value);
      return s;
    };
    const boards = known.boards.length > 1 ? field("board", "Board", choose("board", known.boards.map((b) => [b.id, b.name]),
      box.board || (known.boards.find((b) => b.current) || known.boards[0]).id, (v) => { box.board = v; })) : null;
    const every = field("every", "Refresh", choose("every", EVERY, box.every, (v) => { box.every = Number(v); }));
    const view = box.chart ? field("view", "Show as", choose("view", [["table", "Table"], ["chart", "Line chart"]], box.view,
      (v) => { box.view = v; })) : null;
    const said = el("p", { class: "pin-box-said" + (box.error ? " error" : ""), role: "status", "aria-live": "polite", text: box.said });
    const go = el("button", { type: "submit", class: "tb-btn primary", text: "Pin", disabled: !box.ready || box.busy });
    const form = el("form", { class: "pin-box tb-form", "aria-label": "Pin to dashboard", novalidate: true,
      onsubmit: (e) => { e.preventDefault(); submit(card); },
      onkeydown: (e) => { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(card, true); } },
      onclick: (e) => e.stopPropagation() },
      field("title", "Title", title),
      el("div", { class: "pin-box-row" }, boards, every, view),
      said,
      el("div", { class: "tb-form-acts" }, go, el("button", { type: "button", class: "tb-btn", text: "Cancel", onclick: () => close(card, true) })));
    acts.after(form);
    // A redrawn chat draws the box again: the field the person was in has the focus again.
    form.addEventListener("focusin", () => { box.inside = true; });
    form.addEventListener("focusout", () => setTimeout(() => {
      if (form.isConnected && !form.contains(document.activeElement)) box.inside = false;
    }, 0));
    if (!box.shown || box.inside) {
      const again = form.querySelector("#" + id + "-" + box.focus) || title;
      again.focus();
      if (again === title) try { title.setSelectionRange(title.value.length, title.value.length); } catch { /* not a text box */ }
    }
    box.shown = true;
  }

  /* ── the joints ─────────────────────────────────────────────────────────────────────────────────────── */
  if (!globalThis.ToolCards) return;
  ToolCards.addAction((card) => {
    if (!pinnable(card)) return null;
    known.redraw = card.redraw;
    const row = card.row, mine = made.get(row) || row.pinned;
    const there = pinOf(questionOf(card)) || known.pins.find((p) => p.id === mine) || null;
    if (there) {
      return { label: "Pinned · Open dashboard", title: "“" + there.title + "” is on the board " + (there.board_name || ""),
        run: () => open(there.board, there.id) };
    }
    if (boxes.has(row)) setTimeout(() => draw(card), 0);
    return { label: "Pin to dashboard", title: "Keep this answer on your dashboard. It refreshes itself and costs no credits.",
      run: (c) => (boxes.has(c.row) ? close(c, false) : start(c)) };
  });
  // The cards' heads in the person's words.
  ToolCards.title?.("terminal", "pin", (card) => {
    let done = card.result && typeof card.result === "object" ? card.result : null;
    if (done && typeof done.result === "string") { try { done = JSON.parse(done.result); } catch { done = null; } }
    return done && typeof done.pinned === "string" ? (done.already ? "Already on the dashboard" : "Pinned to dashboard")
      : card.status === "error" ? "Not pinned" : "Pin to dashboard";
  });
  ToolCards.title?.("terminal", "dashboard", "Dashboard");
  // The assistant pinned something (terminal action pin): the card says where, with the way there.
  ToolCards.renderer("terminal", "pin", (body, card) => {
    let made = card.result && typeof card.result === "object" ? card.result : null;
    if (made && typeof made.result === "string") { try { made = JSON.parse(made.result); } catch { made = null; } }
    if (card.status === "running" && !made) { body.append(el("div", { class: "tc-said pin-said", text: "Pinning…" })); return true; }
    if (!made || typeof made.pinned !== "string" || card.status === "error") return false;
    body.append(el("div", { class: "tc-said pin-said", text: made.already
      ? "Already on the board " + made.board + " as “" + made.pinned + "”. Nothing was added."
      : "Pinned “" + made.pinned + "” to " + made.board + ", as a " + (made.view === "chart" ? "line chart" : "table") +
        ", refreshing " + made.refresh + "." }),
    el("div", { class: "tc-actions" }, el("button", { type: "button", class: "tc-action", text: "Open dashboard",
      onclick: (e) => { e.stopPropagation(); open(made.board_id, made.id); } })));
    return true;
  });
  if (globalThis.Toolbox) {
    for (const type of ["pin_added", "workspace_section"]) {
      Toolbox.on(type, (ev) => { if (type === "pin_added" || ev.section === "dashboards") read(); });
    }
    read();
  }
  globalThis.ChatPin = { questionOf, pinnable, canon, describe };
})();
