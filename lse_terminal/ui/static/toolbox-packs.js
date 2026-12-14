"use strict";
/* Packs and the shelf, at the foot of the Toolbox. "Share a skill, a tool or a dashboard as one file."

   The foot: Import a file, Export…, and From London Strategic Edge (the shelf). A file dropped on the Toolbox is
   imported too. Each opens a page of the panel over the tabs (Toolbox.view), with Back to the tab it came from.
   - Export…: tick the things to put in, name the pack, Save the file (a download: the browser saves it, the desktop
     window asks where). A pinned answer brings its tool with it.
   - Import: preview each item before adding it. Existing names offer Replace / Keep both / Skip. Nothing runs at
     import. Entries from older versions that are no longer supported can only be skipped.
   - The shelf: our own packs, each added with one click (Add), or opened as an import is (See inside).
   The chat's card for the assistant's export (terminal action export) says where the file is. */
(() => {
  const T = globalThis.Toolbox, C = globalThis.ToolCards;
  if (!T) return;
  const ui = T.ui;
  const KIND = { skill: "Skill", tool: "Tool", app: "App", schedule: "Schedule", pin: "Pinned answer", board: "Board" };
  const CHOICE = { add: "Add", replace: "Replace", both: "Keep both", skip: "Skip" };
  const at = { input: null, things: null };

  const el = (tag, props, ...kids) => {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(props || {})) {
      if (value === undefined || value === null || value === false) continue;
      if (key === "text") node.textContent = value;
      else if (key === "class") node.className = value;
      else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
      else if (["value", "type", "id", "hidden", "checked"].includes(key)) node[key] = value;
      else node.setAttribute(key, value === true ? "" : String(value));
    }
    for (const kid of kids.flat()) if (kid !== null && kid !== undefined && kid !== false) node.append(kid);
    return node;
  };
  const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;
  // A skill's file as the person reads it: its steps, without the lines on top that name it for the Terminal
  const steps = (text) => String(text || "").replace(/^\uFEFF?---\r?\n[\s\S]*?\r?\n---[ \t]*\r?\n?/, "").replace(/^\s*\n/, "");
  const said = (err) => String((err && err.message) || err);

  /* ----- saving a file ----- */
  function save(name, text) {
    const blob = new Blob([text], { type: "application/json" });
    const href = URL.createObjectURL(blob);
    const link = el("a", { href, download: name, hidden: true });
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(href), 10000);
  }
  async function exportPicks(items, title = "", line = "") {
    const made = await T.api("/api/packs/export", { method: "POST", body: { items, title, line } });
    save(made.name, made.text);
    T.status(`Saved ${made.name}. ${made.holds} Send it to anyone with an LSE Terminal: they open it with Import a file.`);
    return made;
  }
  // A row's own Export: a pack of that one thing (and what it needs).
  function exportOne(kind, name) {
    return exportPicks([{ kind, name }]).catch((err) => T.status(said(err), { error: true }));
  }

  /* ----- export selection ----- */
  function tick(label, on = true) {
    const box = el("button", { type: "button", role: "checkbox", class: "ap-tick", "aria-checked": on ? "true" : "false",
      "aria-label": label, title: label });
    box.addEventListener("click", () => box.setAttribute("aria-checked", box.getAttribute("aria-checked") === "true" ? "false" : "true"));
    return box;
  }
  const ticked = (box) => box.getAttribute("aria-checked") === "true";

  /* ----- Export… ----- */
  // Export stands in the page's bar with the count ticked beside it, whatever the length of the lists; each
  // kind has a tick of its own that ticks all of it (a dash when some are ticked).
  async function exportView() {
    T.view({ title: "Export a pack", mark: "export", render: async (box) => {
      const found = await T.api("/api/packs/things");
      const picks = [];
      const boards = found.boards.filter((b) => b.line !== "0 widgets");
      const any = found.skills.length + found.tools.length + boards.length;
      if (!any) {
        box.append(el("p", { class: "tb-about", text: "Add a tool, skill or board before exporting a pack." }));
        return;
      }
      const count = el("span", { class: "pk-count", role: "status", "aria-live": "polite" });
      const go = ui.button("Export", () => form.requestSubmit(), { primary: true, title: "Save the ticked things as one pack file" });
      // What a ticked pin needs is said beside the lists: its tool, with Tick it; a tool that is gone,
      // with Leave it out (the pin would not work where the pack is opened)
      const needs = el("div", { class: "pk-needs", role: "status", "aria-live": "polite" });
      const recount = () => {
        const n = picks.filter((p) => ticked(p.box)).length;
        count.textContent = n ? `${n} ticked` : "Nothing ticked";
        go.disabled = !n;                                   // Nothing to export, nothing to press
        for (const g of groups) {
          const on = g.members.filter((p) => ticked(p.box)).length;
          g.box.setAttribute("aria-checked", on === 0 ? "false" : on === g.members.length ? "true" : "mixed");
        }
        const lines = [];
        for (const p of picks) {
          if (p.kind !== "pin" || !p.tool || !ticked(p.box)) continue;
          const tool = picks.find((q) => q.kind === "tool" && q.name === p.tool);
          if (tool && !tool.broken && !ticked(tool.box)) lines.push(el("p", { class: "pk-need" },
            `“${p.title}” needs the tool ${p.tool}; it goes in the pack with it. `,
            ui.button("Tick it", () => { tool.box.setAttribute("aria-checked", "true"); recount(); }, { title: `Tick the tool ${p.tool}` })));
          else if (!tool || tool.broken) lines.push(el("p", { class: "pk-need error" },
            `“${p.title}” uses the tool ${p.tool}, which ${tool ? "does not load" : "is not here any more"}: it would not work where the pack is opened. `,
            ui.button("Leave it out", () => { p.box.setAttribute("aria-checked", "false"); recount(); }, { title: `Untick “${p.title}”` })));
        }
        needs.replaceChildren(...lines);
      };
      const groups = [];
      let board = null;
      const row = (t, indent) => {
        const box = tick(`Put ${KIND[t.kind].toLowerCase()} ${t.name} in the pack`, false);
        const pick = { box, kind: t.kind, name: t.kind === "board" || t.kind === "pin" ? t.id : t.name, title: t.name,
          tool: t.tool || "", broken: !!t.problem, pins: [] };
        if (t.kind === "board") board = pick;
        else if (t.kind === "pin" && board) board.pins.push(pick);
        // A tool that does not load is shown, but cannot be put in a pack until it is mended
        if (pick.broken) { box.disabled = true; box.title = `${t.name} does not load, so it cannot go in a pack`; }
        else picks.push(pick);
        return [pick, el("li", { class: "pk-tick" + (indent ? " in" : "") + (pick.broken ? " broken" : "") }, box,
          el("div", {}, el("div", { class: "pk-name", text: t.kind === "skill" ? "/" + t.name : t.name }),
            t.line || pick.broken ? el("div", { class: "pk-line", text: pick.broken ? "Does not load: " + t.problem : t.line }) : null))];
      };
      const group = (title, things) => {
        if (!things.length) return null;
        const members = [], items = [];
        for (const [t, indent] of things) { const [pick, li] = row(t, indent); if (!pick.broken) members.push(pick); items.push(li); }
        const all = tick(`Tick every one of ${title.toLowerCase()}`, false);
        all.classList.add("pk-all");
        all.addEventListener("click", () => {
          const on = all.getAttribute("aria-checked") === "true";       // (the tick has turned itself already)
          for (const p of members) p.box.setAttribute("aria-checked", on ? "true" : "false");
          recount();
        });
        groups.push({ box: all, members });
        return el("div", { class: "pk-group" },
          el("div", { class: "pk-group-head" }, all, el("p", { class: "pk-group-title", text: `${title} · ${members.length}` })),
          el("ul", { class: "pk-ticks", role: "list" }, items));
      };
      const form = ui.form({
        fields: [{ name: "title", label: "Name of the pack", placeholder: "Morning kit", required: true, maxLength: 80,
          needed: "Give the pack a name, such as Morning kit." },
          { name: "line", label: "What it is for (optional)", placeholder: "My morning routine: a brief and a gap scan" }],
        submit: "Export", cancel: { label: "Cancel", run: () => T.back() },
        onSubmit: async (values) => {
          const items = picks.filter((p) => ticked(p.box)).map(({ kind, name }) => ({ kind, name }));
          if (!items.length) { count.textContent = "Tick at least one thing to put in the pack."; count.classList.add("error"); go.focus(); return; }
          await exportPicks(items, values.title, values.line);
        },
      });
      form.tbInputs.title.setAttribute("autofocus", "");
      form.lastChild.hidden = true;            // its one button is in the page's bar
      const lists = el("div", { class: "pk-lists" },
        group("Skills", found.skills.map((t) => [t, false])), group("Tools", found.tools.map((t) => [t, false])),
        group("Boards and pinned answers", boards.flatMap((b) => [[b, false], ...b.pins.map((p) => [p, true])])));
      lists.addEventListener("click", (e) => {
        const t = e.target;
        if (t?.classList?.contains("ap-tick") && !t.classList.contains("pk-all")) {
          // A board ticked or unticked takes its pinned answers with it
          const owner = picks.find((p) => p.box === t && p.kind === "board");
          for (const pin of owner?.pins || []) pin.box.setAttribute("aria-checked", t.getAttribute("aria-checked"));
          count.classList.remove("error"); recount();
        }
      });
      form.insertBefore(lists, form.lastChild);
      form.insertBefore(needs, form.lastChild);
      form.insertBefore(el("p", { class: "tb-hint pk-never", text: "A pinned answer includes its tool. Check the code and notes for private information before sharing." }), form.lastChild);
      [...box.children].find((n) => n.classList.contains("tb-view-head"))?.append(el("span", { class: "tb-foot-gap" }), count, go);
      recount();
      box.append(form);
    } });
  }

  /* ----- Import ----- */
  function pick() {
    if (!at.input) {
      at.input = el("input", { type: "file", accept: ".lsepack,.json,application/json", hidden: true,
        "aria-label": "A pack file to import", onchange: () => {
          const file = at.input.files && at.input.files[0];
          at.input.value = "";
          if (file) readFile(file);
        } });
      document.body.append(at.input);
    }
    at.input.click();
  }
  async function readFile(file) {
    if (file.size > 3_000_000) { T.open(); T.status(`${file.name} is larger than a pack may be (3 MB).`, { error: true }); return; }
    let text;
    try { text = await file.text(); }
    catch { T.open(); T.status(`${file.name} could not be read.`, { error: true }); return; }
    openPack(text, file.name);
  }
  async function openPack(text, from, shelfId = "") {
    let pack;
    try { pack = await T.api("/api/packs/read", { method: "POST", body: { text } }); }
    catch (err) {
      // The page of an earlier pack goes, so the refusal is not read as that pack's
      if (T.isOpen()) T.home?.(); else T.open();
      T.status(from ? `${from}: ${said(err)}` : said(err), { error: true });
      return;
    }
    T.view({ title: pack.title, render: (box) => drawPack(box, pack, text, from, shelfId) });
  }
  // One item as the person sees it before it is added: what it is, all of a program's code, and the choice.
  function itemView(item, choices) {
    const name = item.kind === "skill" ? "/" + item.name : item.name;
    const li = el("li", { class: "tb-row pk-item" },
      el("div", { class: "tb-main" }, el("div", { class: "tb-name" }, el("span", { class: "pk-kind", text: KIND[item.kind] }), " ", name),
        el("div", { class: "tb-line", text: item.line || "" })));
    const under = el("div", { class: "pk-under" });
    if (item.problem) {
      const reason = item.kind === "tool" ? item.refused || "It does not load, so it cannot be added: " + item.problem : item.problem;
      under.append(el("p", { class: "pk-warn error", text: reason }));
    }
    // A program's code whole, every character on screen (wrapped, numbered); a skill as its steps only
    if (item.kind === "tool") {
      under.append(el("p", { class: "pk-warn", text: item.warning }), T.ui.code(item.code, { label: `The code of ${item.name}`, fold: 12 }));
    }
    if (item.kind === "skill") under.append(el("pre", { class: "pk-code pk-words", tabindex: "0", "aria-label": `The steps of /${item.name}`,
      text: steps(item.text) }));
    const widgets = item.kind === "board" ? item.board.widgets : item.kind === "pin" ? [item.widget] : [];
    if (item.kind === "board" || item.kind === "pin") {
      if (item.kind === "board") under.append(el("ul", { class: "pk-widgets", role: "list" }, widgets.map((w) => el("li", {},
        el("span", { class: "pk-name", text: w.title }), " ", el("span", { class: "pk-line", text: w.pin ? "a pinned answer, refreshed by itself" : "a widget with code" })))));
      if (item.warning) under.append(el("p", { class: "pk-warn", text: item.warning }));
      for (const w of widgets) if (w.code) under.append(T.ui.code(w.code, { label: `The code of the widget ${w.title}`, fold: 12 }));
    }
    // A pinned answer whose tool is neither here nor in the pack is left out, said with why
    for (const gap of item.left_out || []) under.append(el("p", { class: "pk-note", text: `Left out here: ${gap.title}. ${gap.why}` }));
    // The same as what is here already says so, and Skip is chosen for it
    if (item.exists) under.append(el("p", { class: "pk-have", text: item.same ? "The same as yours."
      : `You have ${item.kind === "pin" ? "this pinned answer on your board" : `a ${KIND[item.kind].toLowerCase()} called ${name}`} already.` }));
    // Add / Skip or Replace / Keep both / Skip
    const group = el("div", { class: "ap-where-choice pk-choice", role: "radiogroup", "aria-label": `What to do with ${name}` });
    const choose = (c) => {
      choices[item.index] = c;
      for (const b of group.children) { const on = b.dataset.choice === c; b.setAttribute("aria-checked", on ? "true" : "false"); b.tabIndex = on ? 0 : -1; }
    };
    for (const c of item.choices) {
      group.append(el("button", { type: "button", role: "radio", class: "ap-choice", "data-choice": c, text: CHOICE[c],
        onclick: () => choose(c),
        onkeydown: (e) => {
          const keys = ["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"];
          if (!keys.includes(e.key)) return;
          e.preventDefault();
          const list = item.choices, i = list.indexOf(choices[item.index]);
          const next = list[(i + (e.key === "ArrowRight" || e.key === "ArrowDown" ? 1 : -1) + list.length) % list.length];
          choose(next);
          [...group.children].find((b) => b.dataset.choice === next)?.focus();
        } }));
    }
    choose(item.choice);
    under.append(group);
    li.append(under);
    return li;
  }
  function drawPack(box, pack, text, from, shelfId) {
    const choices = {};
    box.append(el("p", { class: "tb-about", text: pack.line || pack.holds }),
      el("p", { class: "pk-meta", text: [from ? `From ${from}` : "", pack.made ? `made ${pack.made}` : "", pack.holds].filter(Boolean).join(" · ") }),
      ui.list(pack.items.map((item) => itemView(item, choices))));
    const result = el("div", { class: "pk-result", role: "status", "aria-live": "polite" });
    // nothing in it can be added (each item refused or not loading): no Add that could only say "Nothing was added"
    if (pack.items.length && pack.items.every((item) => item.problem)) {
      box.append(el("p", { class: "pk-warn", text: pack.items.length === 1 ? "Nothing in this pack can be added." :
        `None of the ${pack.items.length} things in this pack can be added.` }),
        el("div", { class: "tb-form-acts pk-acts" }, ui.button("Close", () => T.back(), { primary: true })));
      return;
    }
    const go = ui.button("Add", async () => {
      go.disabled = true;
      try {
        const done = await T.api(shelfId ? "/api/packs/shelf/" + encodeURIComponent(shelfId) : "/api/packs/add",
          { method: "POST", body: shelfId ? { choices } : { text, choices } });
        drawDone(box, done);
      } catch (err) { T.status(said(err), { error: true }); go.disabled = false; }
    }, { primary: true, title: "Add what is chosen below" });
    // Add stands in the page's bar, as Export's button does, whatever the length of the pack
    const head = [...box.children].find((n) => n.classList.contains("tb-view-head"));
    go.classList.add("pk-bar-act");
    if (head) head.append(el("span", { class: "tb-foot-gap pk-bar-act" }), go);
    else box.append(el("div", { class: "tb-form-acts pk-acts" }, go));
    box.append(result);
  }
  // Link to the places where the added items can be found.
  function drawDone(box, done) {
    const kinds = new Set(done.added.map((a) => a.kind));
    const ways = [];
    if (kinds.has("tool")) ways.push(ui.button("Open Tools", () => T.open("tools")));
    if (kinds.has("skill")) ways.push(ui.button("Open Skills", () => T.open("skills")));
    if (kinds.has("board") || kinds.has("pin")) ways.push(ui.button("Open dashboard", () => {
      T.close(); globalThis.DashPins?.open(done.boards[done.boards.length - 1] || "", ""); }));
    const page = el("div", { class: "pk-done", role: "status" },
      el("p", { class: "tb-empty-what", text: done.said }),
      done.not.length ? el("ul", { class: "pk-not", role: "list" }, done.not.map((n) => el("li", { text: `${KIND[n.kind]} ${n.name}: ${n.why}` }))) : null,
      ways.length ? el("div", { class: "tb-form-acts" }, ways) : null);
    const head = box.firstChild;
    for (const n of [...(head?.children || [])]) if (n.classList.contains("pk-bar-act")) n.remove();
    box.replaceChildren(head, page);
    // the page says what was added; the status line only when nothing was
    T.status(done.added.length ? "" : done.said, { error: !done.added.length });
    ways[0]?.focus?.();
  }

  /* ----- the shelf ----- */
  async function shelfView() {
    T.view({ title: "Ready-made, from London Strategic Edge", mark: "shelf", render: async (box) => {
      const { shelf } = await T.api("/api/packs/shelf");
      box.append(el("p", { class: "tb-about", text: "Ready things that work on any LSE key, our data included. Each is added with one click and costs no credits to run." }));
      box.append(ui.list(shelf.map((p) => {
        const open = () => {
          if (p.main.kind === "tool") T.open("tools");
          else { T.close(); globalThis.DashPins?.open("", ""); }
        };
        // The name it will have in Tools and the / menu is said before it is added
        const as = p.main.kind === "tool" && p.main.name ? ` It is added as the tool ${p.main.name}: /${p.main.name} in the chat.` : "";
        const item = ui.row({ name: p.title, line: `${p.line} ${p.holds}${as}`, actions: p.added
          ? [{ label: "Open", title: `Show ${p.main.name}`, run: open },
            { label: "See inside", title: "See what it holds, and add it again", run: () => seeInside(p) }]
          : [{ label: "Add", title: `Add ${p.title} to your Terminal`, run: () => addShelf(p, item) },
            { label: "See inside", title: "See what it holds before adding it", run: () => seeInside(p) }] });
        item.classList.add("pk-shelf-row");
        if (p.added) item.querySelector?.(".tb-line")?.append(" ", el("strong", { class: "pk-added", text: "Added." }));
        return item;
      })));
    } });
  }
  async function addShelf(p, item) {
    T.status(`Adding ${p.title}…`);
    try {
      const done = await T.api("/api/packs/shelf/" + encodeURIComponent(p.id), { method: "POST", body: {} });
      if (T.isOpen()) await shelfView();                  // the row says Added (a page drawn anew clears the line)
      T.status(done.said, { error: !done.added.length });
    } catch (err) { T.status(said(err), { error: true }); }
  }
  async function seeInside(p) {
    try {
      const pack = await T.api("/api/packs/shelf/" + encodeURIComponent(p.id));
      T.view({ title: pack.title, mark: "shelf", render: (box) => drawPack(box, pack, pack.text, "London Strategic Edge", p.id) }, { over: true });
    } catch (err) { T.status(said(err), { error: true }); }
  }

  /* ----- the foot, and a file dropped on the Toolbox ----- */
  T.setFoot((foot) => {
    // the Terminal on the website keeps nothing of a person's own: no packs and no shelf there
    if (typeof state !== "undefined" && state && state.hosted) { foot.hidden = true; return; }
    foot.append(
      ui.button("Import a file", pick, { title: "Open a pack (.lsepack) someone sent you: you see what it holds first" }),
      Object.assign(ui.button("Export…", exportView, { title: "Share skills, tools, pinned answers and boards in one file" }), { tbMark: "export" }),
      el("span", { class: "tb-foot-gap" }),
      // The foot says what is behind it: ready-made things, from us
      Object.assign(ui.button("Ready-made from LSE", shelfView, { title: "Add tools and a board from London Strategic Edge" }), { tbMark: "shelf" }));
  });
  function dropTarget() {
    const panel = document.getElementById("toolbox");
    if (!panel || panel.pkDrop) return;
    panel.pkDrop = true;
    const files = (e) => [...(e.dataTransfer?.types || [])].includes("Files");
    panel.addEventListener("dragover", (e) => { if (!files(e)) return; e.preventDefault(); panel.classList.add("pk-dropping"); });
    panel.addEventListener("dragleave", (e) => { if (e.target === panel || !panel.contains(e.relatedTarget)) panel.classList.remove("pk-dropping"); });
    panel.addEventListener("drop", (e) => {
      if (!files(e)) return;
      e.preventDefault();
      panel.classList.remove("pk-dropping");
      const file = e.dataTransfer.files && e.dataTransfer.files[0];
      if (file) readFile(file);
    });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", dropTarget);
  else dropTarget();

  /* ----- the assistant's export, as its card in the chat says it ----- */
  if (C) {
    C.title?.("terminal", "export", (card) => (card.result && typeof card.result === "object" && card.result.saved ? "Pack saved" : "Export a pack"));
    C.renderer("terminal", "export", (body, card) => {
      const r = card.result && typeof card.result === "object" ? card.result : null;
      if (card.result == null && card.status !== "error") {          // a model on LSE credits says its answer at the end
        body.append(el("div", { class: "tc-said", text: "The pack is saved once you allow it in the chat." }));
        return true;
      }
      if (!r || !r.saved) return false;
      body.append(el("div", { class: "sc-made" },
        el("div", { class: "sc-made-name", text: r.title }),
        el("div", { text: `In WORKSPACE as ${r.saved}.` }),
        el("div", { text: "Holds " + (r.holds || []).join(", ") + "." }),
        el("button", { type: "button", class: "tc-action", text: "Open in WORKSPACE", onclick: (e) => {
          e.stopPropagation();
          if (typeof globalThis.wsxOpen !== "function") return;
          const wsx = document.getElementById("wsx");
          if (wsx && wsx.classList.contains("hidden")) document.getElementById("rail-workspace")?.click();
          Promise.resolve(globalThis.wsxOpen(r.saved)).catch(() => {});
        } })));
      return true;
    });
  }
  T.on("packs_added", () => { T.refresh(); });

  globalThis.ToolboxPacks = { exportOne, exportView, shelfView, openPack, pick };
})();
