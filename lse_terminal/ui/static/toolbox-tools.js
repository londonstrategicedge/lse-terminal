"use strict";
/* The Toolbox's Tools tab, saved tools in the chat's "/" menu, and their answers drawn as tables.

   A tool is "a small program the assistant can run by name. It does the same thing every time, in a second": a file
   tools/<name>.py in the workspace (engine/user_tools.py). Here a person sees each one as a row (its name and one
   line); Run opens a small form made from its parameters and shows the answer under the row, a table as a table,
   with Copy and "Ask the assistant about this"; Edit opens its file in WORKSPACE; Delete asks once and can be
   undone. "New tool" offers two ways in: ask the assistant, or start from a template file.

   In the chat, "/" lists the tools under their own heading; choosing one runs it with its defaults, and typing
   "/name key=value" passes values (a bare value fills the next parameter). Either way it runs without a model and
   its answer is a card in the chat. app.js hands this file the chat through ToolboxTools.bindChat (one hunk)
   and asks it for the menu's rows (slashRows), whether a typed command is a tool (has) and to run it (run).
   Each saved tool's card is drawn here by its own name. */
(() => {
  const T = globalThis.Toolbox, C = globalThis.ToolCards;
  if (!T || !C) return;
  const OWN = new Set(["list", "help", "save", "delete", ""]);
  const at = { list: [], chat: null, drawn: new Map() };

  const el = (tag, props, ...kids) => {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(props || {})) {
      if (value === undefined || value === null || value === false) continue;
      if (key === "text") node.textContent = value;
      else if (key === "class") node.className = value;
      else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
      else node.setAttribute(key, value === true ? "" : String(value));
    }
    for (const kid of kids.flat()) if (kid !== null && kid !== undefined && kid !== false) node.append(kid);
    return node;
  };

  /* ----- the engine ----- */
  async function load() {
    const found = await T.api("/api/tools").then((d) => (at.list = Array.isArray(d.tools) ? d.tools : []));
    drawers();
    return found;
  }
  // Each saved tool's card in the chat is drawn here, by its own name.
  function drawers() {
    const names = new Set(at.list.map((t) => t.name));
    for (const [name, off] of at.drawn) if (!names.has(name)) { off(); at.drawn.delete(name); }
    for (const name of names) if (!at.drawn.has(name)) at.drawn.set(name, C.renderer("my_tools", name, drawCard));
  }

  /* ----- what a run gave, as a person reads it ----- */
  const NUMBER = /^[-+]?(\d{1,3}(,\d{3})+|\d+)?(\.\d+)?([eE][-+]?\d+)?%?$/;
  const isNumber = (v) => v !== "" && NUMBER.test(String(v).trim()) && /\d/.test(String(v));
  const said = (v) => (v === null || v === undefined ? "" : typeof v === "object" ? JSON.stringify(v) : String(v));
  // The values of a call, said in a line: "symbol MSFT · days 10".
  const valuesLine = (args) => Object.entries(args || {}).map(([k, v]) => `${k} ${said(v)}`).join(" · ");
  function csvRows(text) {
    const rows = [];
    let row = [], cell = "", quoted = false;
    for (let i = 0; i < text.length; i++) {
      const c = text[i];
      if (quoted) {
        if (c === '"' && text[i + 1] === '"') { cell += '"'; i++; }
        else if (c === '"') quoted = false;
        else cell += c;
      } else if (c === '"') quoted = true;
      else if (c === ",") { row.push(cell); cell = ""; }
      else if (c === "\n" || c === "\r") {
        if (c === "\r" && text[i + 1] === "\n") i++;
        row.push(cell); rows.push(row); row = []; cell = "";
      } else cell += c;
    }
    if (cell !== "" || row.length) { row.push(cell); rows.push(row); }
    return rows;
  }
  // A model's card carries the words the engine said (user_tools.said): "<name> gave a table of N rows ...:" + CSV.
  function answerOf(card) {
    let r = card.result;
    // a model on LSE credits: the service hands the answer back as {"result": <what the tool said>}
    if (r && typeof r === "object" && !Array.isArray(r) && Object.keys(r).length === 1 && "result" in r) {
      r = typeof r.result === "string" ? (() => { try { return JSON.parse(r.result); } catch { return r.result; } })() : r.result;
    }
    if (r && typeof r === "object" && !Array.isArray(r) && ["table", "text", "value"].includes(r.kind)) return r;
    if (r && typeof r === "object") return { kind: "value", value: r };
    const text = typeof r === "string" ? r : card.text || "";
    const head = /^(\S+) gave a table of ([\d,]+) rows? and (\d+) columns[^\n]*:\n/.exec(text);
    if (!head) return text ? { kind: "text", text } : null;
    const body = text.slice(head[0].length).split("\n").filter((l) => !l.startsWith("[Cut here")).join("\n");
    const rows = csvRows(body), columns = rows.shift() || [];
    return { kind: "table", columns, rows, total: Number(head[2].replace(/,/g, "")) };
  }
  // A column's code name in words ("gap_pct" as "Gap %", "last_close" as "Last close"), the name itself in its
  // title; a share's price to the cent beside the others (AMD 418.90, not 418.9023), a currency pair's at its own
  const heading = (c) => {
    const w = String(c).replace(/_?(pct|percent)$/i, " %").replace(/_/g, " ").replace(/\s+%/, " %").trim();
    return w.charAt(0).toUpperCase() + w.slice(1);
  };
  const PRICED = /^(last|close|last_close|price|open|high|low|bid|ask|mid|prev_close|previous_close)$/i;
  const cent = (v, row) => {
    const n = Number(String(v).replace(/,/g, ""));
    if (!Number.isFinite(n) || Math.abs(n) < 1 || row.some((x) => /^[A-Z]{3}[/_][A-Z]{3}$/.test(String(x)))) return said(v);
    return n.toLocaleString("en-GB", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  };
  // A figure short of its column's usual places is filled to them (349.0 beside 457.91 reads 349.00, -0.3 reads -0.30);
  // nothing is ever cut, and a column with no usual places is left as it came.
  const placesOf = (v) => { const m = /^-?\d+(?:\.(\d+))?$/.exec(String(v).trim()); return m ? (m[1] || "").length : -1; };
  function usualPlaces(rows, i) {
    const seen = new Map();
    for (const r of rows) { const n = placesOf(r[i]); if (n > 0) seen.set(n, (seen.get(n) || 0) + 1); }
    let best = 0, most = 0;
    for (const [n, count] of seen) if (count > most || (count === most && n > best)) { best = n; most = count; }
    return best;
  }
  const filled = (v, places) => { const n = placesOf(v); return n >= 0 && n < places ? Number(v).toFixed(places) : said(v); };
  function tableOf(columns, rows) {
    const numeric = columns.map((_, i) => rows.some((r) => isNumber(r[i])) && rows.every((r) => r[i] === "" || r[i] === undefined || isNumber(r[i])));
    const usual = columns.map((_, i) => (numeric[i] ? usualPlaces(rows, i) : 0));
    return el("div", { class: "tbt-scroll", tabindex: "0", role: "region", "aria-label": "The answer, as a table" },
      el("table", { class: "tbt-table" },
        el("thead", {}, el("tr", {}, columns.map((c, i) => el("th", { scope: "col", class: numeric[i] ? "n" : null, text: heading(c),
          title: heading(c) === String(c) ? null : String(c) })))),
        el("tbody", {}, rows.map((r) => el("tr", {}, columns.map((c, i) => el("td", { class: numeric[i] ? "n" : null,
          text: numeric[i] && PRICED.test(String(c)) && r[i] !== "" && r[i] !== undefined ? cent(r[i], r)
            : numeric[i] && usual[i] ? filled(r[i], usual[i]) : said(r[i]) })))))));
  }
  // A dict of plain values reads as two columns; anything deeper as it is.
  function valueOf(value) {
    const flat = value && typeof value === "object" && !Array.isArray(value)
      && Object.values(value).every((v) => v === null || typeof v !== "object");
    if (!flat) return el("pre", { class: "tbt-text", text: JSON.stringify(value, null, 2) });
    return el("div", { class: "tbt-scroll", tabindex: "0", role: "region", "aria-label": "The answer" },
      el("table", { class: "tbt-table tbt-pairs" }, el("tbody", {}, Object.entries(value).map(([k, v]) =>
        el("tr", {}, el("th", { scope: "row", text: k }), el("td", { class: isNumber(v) ? "n" : null, text: said(v) }))))));
  }
  const asTsv = (a) => a.kind === "table"
    ? [a.columns, ...a.rows].map((r) => r.map((c) => said(c).replace(/[\t\n]/g, " ")).join("\t")).join("\n")
    : a.kind === "value" ? (a.value && typeof a.value === "object" && !Array.isArray(a.value)
      ? Object.entries(a.value).map(([k, v]) => `${k}\t${said(v)}`).join("\n") : JSON.stringify(a.value, null, 2))
      : String(a.text || "");
  function meta(a) {
    const time = Number.isFinite(a.seconds) ? ` · ${a.seconds < 10 ? a.seconds.toFixed(1) : Math.round(a.seconds)} s` : "";
    if (a.kind !== "table") return time ? "Answered in" + time.slice(2) : "";
    const total = Number.isFinite(a.total) ? a.total : a.rows.length, shown = a.rows.length;
    const rows = shown < total ? `The first ${shown.toLocaleString("en-GB")} of ${total.toLocaleString("en-GB")} rows`
      : `${total.toLocaleString("en-GB")} row${total === 1 ? "" : "s"}`;
    return `${rows} · ${a.columns.length} column${a.columns.length === 1 ? "" : "s"}${time}`;
  }
  async function copy(a, tell) {
    try {
      await navigator.clipboard.writeText(asTsv(a));
      tell(a.kind === "table" ? `Copied ${a.rows.length.toLocaleString("en-GB")} row${a.rows.length === 1 ? "" : "s"}, ready to paste into a spreadsheet.` : "Copied.");
    } catch {
      tell("This window was not allowed to copy. Select the table and copy it by hand.", true);
    }
  }
  const askAbout = (name, args) => `Run my tool ${name}` + (Object.keys(args || {}).length ? ` with ${valuesLine(args)}` : "") +
    " and tell me what stands out in its answer.";
  // The answer: a line of its size and time, the table (or the words), and Copy and Ask. `chat`: a card's quiet buttons.
  function answerView(a, { name, args, chat = false, tell }) {
    const box = el("div", { class: "tbt-answer" + (chat ? " in-chat" : "") });
    const line = meta(a);
    if (line) box.append(el("p", { class: "tbt-meta", text: line }));
    if (a.kind === "table") box.append(a.rows.length ? tableOf(a.columns, a.rows)
      : el("p", { class: "tbt-meta", text: `No rows. Its columns: ${a.columns.join(", ") || "none"}.` }));
    else if (a.kind === "value") box.append(valueOf(a.value));
    else box.append(el("pre", { class: "tbt-text", text: String(a.text || "").trim() || `${name} ran and gave nothing back.` }));
    const button = (label, run, title) => chat
      ? el("button", { type: "button", class: "tc-action", text: label, title, onclick: (e) => { e.stopPropagation(); run(); } })
      : T.ui.button(label, run, { title });
    // In the chat the Toolbox's status line is not on screen: Copy answers on its own button there.
    const copied = button("Copy", () => copy(a, (text, error) => {
      if (!chat) { tell(text, error); return; }
      copied.textContent = error ? "Not allowed to copy" : "Copied";
      setTimeout(() => { copied.textContent = "Copy"; }, 1800);
    }), "Copy what is shown, to paste into a spreadsheet");
    const acts = el("div", { class: chat ? "tc-actions" : "tbt-acts" }, copied,
      button("Ask the assistant about this", () => T.ask(askAbout(name, args)), "Put a question about this answer in the chat box"));
    // A table answered here can be pinned, as one in the chat can (the chat's own card has its button)
    if (!chat && a.kind !== "text") acts.append(T.ui.button("Pin to dashboard", () => pinBox(box, acts, name, args),
      { title: "Keep this answer on your dashboard. It refreshes itself and costs no credits." }));
    box.append(acts);
    return box;
  }
  // The pin's box under a Toolbox answer: its title and how often it refreshes; the engine keeps the question.
  function pinBox(box, acts, name, args) {
    const open = box.querySelector(".tbt-pin");
    if (open) { open.remove(); return; }
    const pretty = name.replace(/_/g, " ");
    const subject = Object.values(args || {}).find((v) => typeof v === "string" && v.trim()) || "";
    const form = T.ui.form({
      fields: [{ name: "title", label: "Title", value: (pretty.charAt(0).toUpperCase() + pretty.slice(1) + (subject ? " · " + subject : "")).slice(0, 80),
        required: true, maxLength: 80 },
        { name: "every", label: "Refresh", type: "select", value: "0", options: [{ value: "0", label: "When the board opens" },
          { value: "60", label: "Every minute" }, { value: "300", label: "Every 5 minutes" }, { value: "3600", label: "Every hour" }] }],
      submit: "Pin", cancel: { label: "Cancel", run: () => { form.remove(); acts.querySelector("button:last-child")?.focus(); } },
      onSubmit: async ({ title, every }) => {
        const pinned = await T.api("/api/pins", { method: "POST", body: { tool: "my_tools", args: { tool: name, args: args || {} },
          title: title.trim(), board: "", every: Number(every) || 0, view: "table" } });
        form.replaceWith(el("p", { class: "tbt-meta tbt-pin" }, `Pinned “${pinned.title}” to ${pinned.board_name || "your dashboard"}. `,
          el("button", { type: "button", class: "tb-example", text: "Open dashboard", onclick: () => {
            T.close(); globalThis.DashPins?.open(pinned.board || "", pinned.id || ""); } })));
      },
    });
    form.classList.add("tbt-pin");
    box.append(form);
    form.tbInputs.title.focus();
    form.tbInputs.title.select?.();
  }

  /* ----- the Tools tab ----- */
  // A tool's file opened in WORKSPACE; the Toolbox stays open beside it, with its line.
  function openFile(path, said) {
    if (typeof T.openInWorkspace === "function") { T.openInWorkspace(path, said); return; }
    if (typeof globalThis.wsxOpen !== "function") { T.status("The workspace is not open in this window.", { error: true }); return; }
    Promise.resolve(globalThis.wsxOpen(path)).catch(() => T.status(`${path} could not be opened.`, { error: true }));
  }
  // A click or slash command can beat Workspace's autosave. Read the signature after
  // that write, even if the Tools tab has not received its change event yet.
  function current(tool) {
    const pending = at.chat?.saveTool?.(tool.path);
    const find = () => {
      const latest = at.list.find((t) => t.name === tool.name);
      if (!latest) throw new Error("This tool is no longer in Workspace.");
      return latest;
    };
    return pending ? pending.then(load).then(find) : find();
  }
  // The answer (or why there is none) under the row, scrolled into view; its time said once, beside it.
  async function runTool(tool, args, under) {
    // A tool save can refresh this tab. Keep Stop and the answer attached while it runs.
    under.tbDirty = true;
    try {
      const latest = await current(tool);
      if (JSON.stringify(latest.params) !== JSON.stringify(tool.params)) {
        T.status("The tool inputs changed. Close this form and select Run again.", { error: true });
        return;
      }
      await showRun(tool, args, under);
    } catch (err) { T.status(String(err.message || err), { error: true }); }
    finally { under.tbDirty = false; }
  }
  async function showRun(tool, args, under) {
    T.status(`Running ${tool.name}…`);
    // an earlier answer goes as this run starts: a failure must not read as if it had given it
    for (const old of [...under.children]) if (old.classList.contains("tbt-answer") || old.classList.contains("tbt-failed")) old.remove();
    // While it runs, how long so far and a Stop that ends this run (the engine knows it by this id)
    const run = Math.random().toString(36).slice(2, 12), started = Date.now();
    const going = el("p", { class: "tbt-meta tbt-going" }, el("span", { text: `Running ${tool.name}…` }), " ",
      el("button", { type: "button", class: "tb-btn", text: "Stop", "aria-label": `Stop ${tool.name}`,
        onclick: () => T.api("/api/tools/stop", { method: "POST", body: { run } }).catch(() => {}) }));
    under.append(going);
    // A wait for the plan's calls a minute is said on this line while it lasts, and after the answer
    // The wait counts down to the call it waits for, and the answer says it waited
    let until = 0;
    const off = T.on("tool_waiting", (ev) => { if (ev.run === run) until = Date.now() + Number(ev.seconds || 0) * 1000; });
    const tick = setInterval(() => {
      const left = Math.ceil((until - Date.now()) / 1000);
      going.firstChild.textContent = `Running ${tool.name}… ${Math.round((Date.now() - started) / 1000)} s` +
        (left > 0 ? ` · waiting ${left} s for your plan's reads a minute` : "");
    }, 1000);
    let a;
    try { a = await T.api("/api/tools/run", { method: "POST", body: { name: tool.name, args, run } }); }
    catch (err) {
      // Why there is no answer, under the row it was asked from
      T.status("");
      // The person's own Stop is said as theirs
      const why = String(err.message || err).replace(new RegExp("^" + tool.name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + " was stopped by the person\\.?$"), `You stopped ${tool.name}.`);
      const failed = el("p", { class: "tbt-failed" + (/^You stopped /.test(why) ? " quiet" : ""), role: "alert", text: why });
      under.append(failed);
      failed.scrollIntoView?.({ block: "nearest", behavior: "smooth" });
      return;
    }
    finally { clearInterval(tick); off(); going.remove(); }
    const answer = answerView(a, { name: tool.name, args, tell: (text, error) => T.status(text, { error }) });
    if (a.note) answer.insertBefore(el("p", { class: "tbt-meta tbt-note", text: String(a.note) }), answer.firstChild?.nextSibling || null);
    under.append(answer);
    T.status("");
    answer.scrollIntoView?.({ block: "nearest", behavior: "smooth" });
  }
  // A parameter as the person reads it: the tool's own words for it (its docstring), a list in brackets given as
  // examples to choose from, the code's name small beside the words.
  function paramField(p) {
    const about = String(p.about || "").trim();
    const listed = /\(([^()]*,[^()]*)\)\s*\.?$/.exec(about);
    const words = (listed ? about.slice(0, listed.index) : about).trim().replace(/[\s,;:.]+$/, "");
    const label = words ? words.charAt(0).toUpperCase() + words.slice(1) : p.name.charAt(0).toUpperCase() + p.name.slice(1).replace(/_/g, " ");
    const choices = listed ? listed[1].split(",").map((s) => s.trim()).filter((s) => s && s.length <= 40) : [];
    const field = { name: p.name, label, code: words ? p.name : "", value: String(p.default) };
    if (p.kind === "bool") return { ...field, type: "select", options: [{ value: "true", label: "Yes" }, { value: "false", label: "No" }] };
    if (choices.length) { field.hint = "For example " + choices.slice(0, -1).join(", ") + (choices.length > 1 ? " or " : "") + choices[choices.length - 1] + "."; field.choices = choices; }
    return field;
  }
  // Run: a small form of its parameters under the row (none: it runs at once); pressed again, it folds away.
  async function runRow(item, tool) {
    if (item.tbDirty || item.tbtUnder?.querySelector?.(".tbt-going")) return;
    item.tbDirty = true;
    try {
      const version = current(tool);
      if (version.then) {
        tool = await version;
        const line = item.querySelector(".tb-line");
        if (line) line.textContent = tool.problem || tool.line;
        openRun(item, tool);
        if (item.tbtUnder) item.tbtUnder.tbDirty = true;
      } else openRun(item, version);
    } catch (err) { T.status(String(err.message || err), { error: true }); }
    finally { item.tbDirty = false; }
  }
  function openRun(item, tool) {
    const open = item.tbtUnder;
    if (open) { open.remove(); item.tbtUnder = null; item.classList.remove("running"); if (tool.params.length) return; }
    const under = el("div", { class: "tbt-under" });
    item.tbtUnder = under;
    item.classList.add("running");
    item.append(under);
    const close = () => { under.remove(); item.tbtUnder = null; item.classList.remove("running"); item.tbActs?.firstChild?.focus?.(); };
    if (!tool.params.length) {
      runTool(tool, {}, under);
      return;
    }
    const fields = tool.params.map(paramField);
    const form = T.ui.form({ fields, submit: "Run", cancel: { label: "Close", run: close },
      onSubmit: (values) => runTool(tool, values, under) });
    // the examples a parameter lists are offered as the box is typed in (any other value is still taken)
    for (const f of fields) if (f.choices && form.tbInputs[f.name]) {
      const list = el("datalist", { id: form.tbInputs[f.name].id + "-list" }, f.choices.map((c) => el("option", { value: c })));
      form.tbInputs[f.name].setAttribute("list", list.id);
      form.tbInputs[f.name].after(list);
    }
    under.append(form);
    const first = Object.values(form.tbInputs || {})[0];
    first?.focus?.();
    // A long value is read from its start, not scrolled to its end
    try { first?.setSelectionRange?.(0, 0); if (first) first.scrollLeft = 0; } catch { /* a select has no caret */ }
  }
  // Warn before deleting a tool used by a dashboard.
  async function usersOf(name) {
    const pins = await T.api("/api/pins");
    const used = (pins?.pins || []).filter((p) => p.tool === "my_tools" && p.args?.tool === name);
    if (!used.length) return "";
    const boards = [...new Set(used.map((p) => p.board_name || "your dashboard"))];
    const where = boards.length > 1 ? boards.slice(0, -1).join(", ") + " and " + boards.at(-1) : boards[0];
    return ` It is pinned on ${where}. ${used.length > 1 ? "Those pins stop refreshing." : "That pin stops refreshing."}`;
  }
  async function askDelete(item, tool) {
    const users = await usersOf(tool.name).catch(() => "");
    T.ui.confirm(item, { question: `Delete the tool ${tool.name}?${users}`, yes: "Delete", onYes: () => remove(tool) });
  }
  async function remove(tool) {
    const gone = await T.api("/api/tools/" + encodeURIComponent(tool.name), { method: "DELETE" });
    T.status(`Deleted the tool ${tool.name}.`, { undo: async () => {
      await T.api("/api/ws-files/write", { method: "POST", body: { path: gone.path, content: gone.content } });
      T.status(`The tool ${tool.name} is back.`);
      await load().catch(() => {});
      T.refresh("tools");
      at.chat?.menu?.();
    } });
    await load().catch(() => {});
    T.refresh("tools");
    at.chat?.menu?.();
  }
  // Both entry points use the regular message box. Sending and saving are separate choices.
  function start() {
    const problem = at.chat?.prepareTool?.();
    if (problem) return problem;
    if (!T.ask("Create a tool that ")) return "Finish or clear your draft in chat first.";
  }

  function createButton() {
    const button = T.ui.button("Create a tool", () => {
      const problem = start();
      if (problem) T.status(problem, { error: true });
    }, { primary: true });
    button.classList.add("tbt-create");
    return button;
  }

  // Keep the manual editor out of the chat flow. A name is only needed for a local file.
  function fromCode() {
    const area = el("div", { class: "tbt-code" });
    const back = () => { area.replaceChildren(button); button.focus(); };
    const button = T.ui.button("Start from a template", () => {
      const form = T.ui.form({
        fields: [{ name: "name", label: "Tool name", placeholder: "Weekly return", required: true, maxLength: 40,
          needed: "Give your tool a name.", hint: "Edit the example in Workspace. Running it on market data needs an LSE key." }],
        submit: "Open in Workspace", cancel: { label: "Cancel", run: back },
        onSubmit: async ({ name }) => {
          const made = await T.api("/api/tools/new", { method: "POST", body: { name: name.trim() } })
            .catch((err) => { throw T.ui.fieldError("name", String(err.message || err)); });
          await load().catch(() => {});
          area.replaceChildren(button);
          openFile(made.path, made.name + " is open in Workspace.");
          T.refresh("tools");
        },
      });
      area.replaceChildren(form);
      form.tbInputs.name.focus();
    }, { title: "Edit a sample calculation in Workspace" });
    button.classList.add("tbt-template");
    area.append(button);
    return area;
  }
  // Answers the assistant kept by name pile up in MY DATA; the Tools tab says so and clears them on one press.
  async function keptLine(box) {
    const kept = await T.api("/api/tools/kept").catch(() => null);
    if (!kept || !kept.count) return;
    const line = el("p", { class: "tbt-kept" },
      `The assistant has kept ${kept.count === 1 ? "one answer" : kept.count + " answers"} as ${kept.count === 1 ? "a table" : "tables"} ` +
      `in MY DATA, ${kept.folder}. `);
    const clear = el("button", { type: "button", class: "tb-example", text: "Clear them", onclick: () => {
      const ask = el("span", { class: "tbt-kept-ask" }, `Delete ${kept.count === 1 ? "it" : "all " + kept.count}? `,
        T.ui.button("Delete", async () => {
          const done = await T.api("/api/tools/kept", { method: "DELETE" }).catch((err) => { T.status(String(err.message || err), { error: true }); return null; });
          if (done) { T.status(`Deleted ${done.removed === 1 ? "the kept answer" : done.removed + " kept answers"}. The assistant keeps one again when you ask it to.`); line.remove(); }
        }, { primary: true }), T.ui.button("Cancel", () => { ask.replaceWith(clear); clear.focus(); }));
      clear.replaceWith(ask);
      ask.querySelector("button")?.focus();
    } });
    line.append(clear);
    box.append(line);
  }
  T.addTab({
    id: "tools", title: "Tools", order: 20,
    count: () => load().then((found) => found.length),
    render(box) {
      if (!at.list.length) {
        box.classList.add("tbt-first");
        box.append(el("div", { class: "tbt-start" },
          el("h3", { text: "No saved tools" }),
          el("p", { text: "Ask your agent to build a calculation you can reuse, like the weekly return on any stock." }),
          createButton(), fromCode()));
        return keptLine(box);
      }
      box.append(T.ui.bar({ about: "Saved tools", button: createButton() }));
      box.append(T.ui.list(at.list.map((tool) => {
        const item = T.ui.row({ name: tool.name, line: tool.problem ? "Does not load: " + tool.problem : tool.line, actions: [
          { label: "Run", title: tool.params.length ? `Run ${tool.name}: choose its values` : `Run ${tool.name} now`,
            run: () => runRow(item, tool) },
          { label: "Edit", title: `Change ${tool.name}'s code in WORKSPACE`,
            run: () => openFile(tool.path, `${tool.name} is open in WORKSPACE: change it there, then run it here.`) },
          { label: "Export", title: `Save ${tool.name} as a pack file to share`, run: () => globalThis.ToolboxPacks?.exportOne("tool", tool.name) },
          { label: "Delete", title: `Delete ${tool.name}`, run: () => askDelete(item, tool) },
        ] });
        if (tool.problem) item.classList.add("broken");
        return item;
      })));
      box.append(fromCode());
      return keptLine(box);
    },
  });

  /* ----- in the chat ----- */
  // "/name 5 market=forex": key=value pairs, and bare values for the parameters in their order.
  function parseTyped(typed, tool) {
    const args = {}, order = (tool?.params || []).map((p) => p.name);
    let next = 0;
    for (const m of String(typed || "").matchAll(/(?:([A-Za-z_]\w*)=)?(?:"([^"]*)"|'([^']*)'|(\S+))/g)) {
      const value = m[2] ?? m[3] ?? m[4] ?? "";
      if (m[1]) { args[m[1]] = value; continue; }
      while (next < order.length && order[next] in args) next++;
      if (next >= order.length) throw new Error(`${tool.name} takes ${order.length ? order.join(", ") + " and no more" : "no values"}; "${value}" is one too many.`);
      args[order[next++]] = value;
    }
    return args;
  }
  // What a card keeps of a run, bounded as ToolCards keeps a call (a saved chat stays small).
  function bounded(a) {
    const kept = { ...a };
    if (kept.kind === "table") {
      kept.rows = kept.rows.slice(0, 200);
      while (kept.rows.length > 1 && JSON.stringify(kept).length > 7600) kept.rows = kept.rows.slice(0, Math.floor(kept.rows.length * 0.7));
    } else if (kept.kind === "text" && kept.text.length > 7000) kept.text = kept.text.slice(0, 7000) + "\n…";
    else if (kept.kind === "value" && JSON.stringify(kept.value).length > 7000) kept.value = JSON.stringify(kept.value).slice(0, 7000) + "…";
    return kept;
  }
  async function run(name, typed) {
    const chat = at.chat;
    let tool = at.list.find((t) => t.name === name);
    if (!chat || !tool) return false;
    let args;
    try {
      tool = await current(tool);
      args = parseTyped(typed, tool);
    }
    catch (err) { chat.note(String(err.message || err)); return true; }
    // chatTitle: a new chat whose first thing is this run is kept in history under "/name values" (app.js persistChat)
    const row = { kind: "toolcard", id: "tool-" + Date.now().toString(36) + Math.random().toString(36).slice(2, 6),
      name: "my_tools", args: { tool: name, args }, detail: C.line("my_tools", { tool: name, args }),
      status: "running", output: "", open: true, ran: "here", chatTitle: ("/" + name + " " + String(typed || "")).trim() };
    const agent = chat.post(row);
    if (agent === false) { chat.note(`The assistant is still answering. Run /${name} when it has finished.`); return true; }
    try {
      row.result = bounded(await T.api("/api/tools/run", { method: "POST", body: { name, args } }));
      row.status = "done";
    } catch (err) {
      row.result = { error: String(err.message || err) };
      row.status = "error";
    }
    chat.redraw(agent);
    return true;
  }
  // A saved tool's card: its values, then its answer as the Tools tab shows it. Lists, help and saving: as they come.
  function drawCard(body, card) {
    if (OWN.has(card.action) || card.status !== "ok" || card.result === null) return false;
    if (card.result && typeof card.result === "object" && typeof card.result.error === "string") return false;
    const a = answerOf(card);
    if (!a || (a.kind === "text" && !card.row?.ran)) return false;      // a model's words: drawn as they come
    const args = card.args || {};
    // (its values are said once, in the card's head)
    body.append(answerView(a, { name: card.action, args, chat: true }));
    return true;
  }
  globalThis.ToolboxTools = {
    bindChat(bound) { at.chat = bound; },
    start,
    isRequest: (text) => /^(?:make me|create) a tool that\b/i.test(text),
    has: (name) => at.list.some((t) => t.name === name),
    run,
    slashRows: () => (at.list.length ? [{ header: "Tools" }].concat(at.list.map((t) => ({
      id: "tool:" + t.name, label: "/" + t.name, desc: t.problem ? "does not load: open it to mend it" : t.line }))) : []),
    parseTyped, answerOf, valuesLine,
    broken: (name) => !!at.list.find((t) => t.name === name && t.problem),
    // a saved tool's parameters as its Run form labels them
    params: (name) => {
      const tool = at.list.find((t) => t.name === name);
      return tool ? tool.params.map((p) => { const f = paramField(p); return { name: p.name, label: f.label, hint: f.hint, value: f.value, free: true }; }) : null;
    },
  };

  /* ----- what the engine says ----- */
  T.on("tools_changed", (ev) => {
    load().then(() => {
      T.refresh("tools");
      at.chat?.menu?.();
      // an assistant of this chat saved it (an outside program on /mcp is not this chat's): the chat says how to run it
      if (ev.saved && !ev.made && ev.name && ev.door !== "mcp") at.chat?.note(`Tool ${ev.name} ${ev.replaced ? "updated" : "saved"}. Type /${ev.name} ` +
        `to run it, or find it in the Toolbox's Tools tab.`);
    }).catch(() => {});
  });
  for (const type of ["workspace_changed", "workspace_removed"])
    T.on(type, (ev) => { if (String(ev.path || "").startsWith("tools/")) load().then(() => { T.refresh("tools"); at.chat?.menu?.(); }).catch(() => {}); });
  // A table kept by name (into) is in the library: the explorer and MY DATA list it at once.
  T.on("tables_changed", () => { if (typeof globalThis.refreshLibraryAll === "function") globalThis.refreshLibraryAll(); keptOnMyData(); });
  // MY DATA says "Kept answers" under a heading of its own: each table the assistant kept by name,
  // whole, with its rows, and the way to clear them (asked once).
  async function keptOnMyData() {
    const page = document.getElementById("md-form");
    if (!page) return;
    const kept = await T.api("/api/tools/kept").catch(() => null);
    let sec = document.getElementById("md-kept");
    if (!kept || !kept.count) { sec?.remove(); return; }
    if (!sec) { sec = el("section", { id: "md-kept", "aria-labelledby": "md-kept-title" }); page.append(sec); }
    const clear = el("button", { type: "button", class: "md-kept-clear", text: kept.count === 1 ? "Clear it" : "Clear them", onclick: () => {
      const ask = el("span", { class: "md-kept-ask" }, `Delete ${kept.count === 1 ? "it" : "all " + kept.count}? `,
        el("button", { type: "button", class: "md-kept-yes", text: "Delete", onclick: async () => {
          const done = await T.api("/api/tools/kept", { method: "DELETE" }).catch((err) => { said.textContent = String(err.message || err); return null; });
          if (done) { if (typeof globalThis.refreshLibraryAll === "function") globalThis.refreshLibraryAll(); keptOnMyData(); }
        } }),
        el("button", { type: "button", class: "md-kept-no", text: "Cancel", onclick: () => { ask.replaceWith(clear); clear.focus(); } }));
      clear.replaceWith(ask);
      ask.querySelector("button")?.focus();
    } });
    const said = el("p", { class: "md-help md-kept-said", role: "status" });
    sec.replaceChildren(
      el("h3", { id: "md-kept-title", class: "md-kept-title", text: "Kept answers" }),
      el("p", { class: "md-kept-help", text: "Tables the assistant kept by name, to work on in later steps. They are in the library under DATA, Kept answers." }),
      el("ul", { class: "md-kept-list", role: "list" }, kept.kept.map((k) => el("li", {},
        el("span", { class: "md-kept-name", text: k.name }),
        el("span", { class: "md-kept-rows", text: `${Number(k.rows || 0).toLocaleString("en-GB")} row${k.rows === 1 ? "" : "s"}` })))),
      el("div", { class: "md-kept-acts" }, clear), said);
  }
  document.getElementById("rail-data")?.addEventListener("click", () => setTimeout(keptOnMyData, 0));
  globalThis.ToolboxTools.keptOnMyData = keptOnMyData;
  load().catch(() => {});
})();
