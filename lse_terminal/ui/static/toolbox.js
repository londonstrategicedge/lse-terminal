"use strict";
/* The Toolbox: the one panel for what a person adds to their Terminal, opened from the button in the
   assistant's header. It holds tabs (Skills here and Tools in toolbox-tools.js), every row
   drawn alike: a name, one line of what it does, the same quiet actions on the right. Every empty tab says in one
   sentence what the thing is and offers one example sentence that is put into the chat box.

   Each tab loads before app.js and registers its controls at the top level.

   Toolbox.addTab({id, title, order, count, render(container), emptyState, about})
     count() -> number | Promise<number>: shown beside the title; 0 draws emptyState in place of render
     render(container): draws the tab with Toolbox.ui; may return a Promise
     emptyState: {what: "One sentence: what the thing is.", example: "A sentence for the assistant."}
     about: one line over the rows, when there are some (optional)
       Toolbox.addTab({id: "tools", title: "Tools", order: 20,
         count: () => Toolbox.api("/api/tools").then(d => (tools = d.tools).length),
         render: box => box.append(Toolbox.ui.list(tools.map(t => Toolbox.ui.row({name: t.name, line: t.line,
           actions: [{label: "Run", run: () => Toolbox.ask("Run my tool " + t.name)}]})))),
         emptyState: {what: "A small program the assistant can run by name. It does the same thing every time, in a second.",
                      example: "Make a tool that lists the week's biggest gaps"}});
   Toolbox.removeTab(id) · Toolbox.open(id) · Toolbox.close() · Toolbox.refresh(id) (draws a tab again)
   Toolbox.setFoot(renderFn): renderFn(foot) draws the panel's foot (Import / Export); null takes it away.
   Toolbox.on(type, fn): fn(event) for each engine event of that type (a module's ctx.push); returns off().
   Toolbox.api(path, {method, body}): the engine's JSON answer; a refusal rejects with Error(the engine's words).
   Toolbox.ask(sentence): closes the panel and puts the sentence in the chat box, ready to send.
   Toolbox.status(text, {error, undo}): the panel's one status line; undo: fn offered as an Undo button.
   Toolbox.ui.row({name, line, mono, actions: [{label, run, title, primary}]}) · Toolbox.ui.list(rows)
   Toolbox.ui.form({fields: [{name, label, type, value, placeholder, hint, options, required}], submit, cancel,
     onSubmit(values) -> Promise}) · Toolbox.ui.empty({what, example}) · Toolbox.ui.button(label, run, {primary, title})
   Toolbox.ui.confirm(row, {question, yes, onYes}): asks once in the row itself; Escape or Cancel leaves it.
   Common controls
   Toolbox.ui.bar({about, button}): a tab's line of what it holds, with its one strong action ("New tool") beside it.
   Toolbox.ui.empty({what, example, examples, button}): what the thing is, the sentences to ask for, the tab's own
     action, and "What are skills and tools?".

   Toolbox.view({title, render(box)}): a page of the panel that is not a tab (Export, Import and the shelf), with
     Back to the tab it came from; Escape goes back. Toolbox.back() leaves it.

   ToolCards.addAction(fn): fn(card) -> null | {label, title, run(card)}: a quiet button under a tool's result in the
     chat. Returns remove().
       ToolCards.addAction(card => card.tool === "lse_data" && card.status === "ok" ? {label: "Pin", run: c => pin(c)} : null);
   ToolCards.renderer(tool, action, fn): fn(body, card) draws the card's body itself and returns true (false: drawn as
     usual). action "*" is any. A card that has one stands open. Returns remove().
   ToolCards.title(tool, action, words | fn(card) -> words): the card's head names the thing in the person's words
     ("Order proposal", "Pinned to dashboard", a saved tool's own name), never the tool's door. Returns remove().
       ToolCards.title("terminal", "propose_order", "Order proposal");
       ToolCards.renderer("terminal", "propose_order", (body, card) => { body.append(ticket(card.result)); return true; });
   card: {tool ("lse_data", "my_tools", "terminal"... without a CLI's prefix), action (the call's action, else its tool),
     args (the parameters of that action or tool), input (the call as it was given), result (JSON parsed, else text),
     text, status ("running" | "ok" | "error"), id, agent, row (keep your own state on it), redraw()}.
     A model on LSE credits says a tool's answer only at the end of its turn: until then result is null.
   Cards of every kind of assistant carry these: a model on LSE credits, a personal connection and Claude's and
   ChatGPT's CLIs (the Terminal's own tools; another program's tools have no args). */
(() => {
  const tabs = new Map();
  const listeners = new Map();
  const at = { tab: "", opener: null, foot: null, undo: null, drawn: 0, view: null, views: [], folded: false };
  let panel = null, button = null, bar = null, body = null, statusLine = null, foot = null, waitLine = null;

  const el = (tag, props, ...kids) => {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(props || {})) {
      if (value === undefined || value === null) continue;
      if (key === "text") node.textContent = value;
      else if (key === "class") node.className = value;
      else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
      else if (key in node && typeof node[key] !== "function" && !key.includes("-")) node[key] = value;
      else if (value !== false) node.setAttribute(key, value === true ? "" : String(value));
    }
    for (const kid of kids.flat()) if (kid !== null && kid !== undefined && kid !== false) node.append(kid);
    return node;
  };
  const svg = (paths) => {
    const ns = "http://www.w3.org/2000/svg", icon = document.createElementNS(ns, "svg");
    for (const [key, value] of Object.entries({ viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", "stroke-width": "1.7",
      "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true" })) icon.setAttribute(key, value);
    for (const d of paths) { const path = document.createElementNS(ns, "path"); path.setAttribute("d", d); icon.append(path); }
    return icon;
  };

  /* ----- the engine ----- */
  async function api(path, { method = "GET", body: sent } = {}) {
    let answer;
    try {
      answer = await fetch(path, { method, headers: sent === undefined ? {} : { "Content-Type": "application/json" },
        body: sent === undefined ? undefined : JSON.stringify(sent) });
    } catch {
      throw new Error("The Terminal's engine did not answer. Is it still running?");
    }
    const data = await answer.json().catch(() => null);
    if (!answer.ok) throw new Error((data && typeof data.detail === "string" && data.detail) || `The engine refused this (HTTP ${answer.status}).`);
    return data;
  }
  function on(type, fn) {
    if (!listeners.has(type)) listeners.set(type, new Set());
    listeners.get(type).add(fn);
    return () => listeners.get(type)?.delete(fn);
  }
  // app.js tells every engine event to the page's own modules (uiEventHandle); the Toolbox hands each to its listeners.
  window.addEventListener("lse-event", (e) => {
    const ev = e.detail || {};
    for (const fn of listeners.get(ev.type) || []) { try { fn(ev); } catch (err) { console.error(err); } }
  });

  /* ----- shared pieces, for every tab ----- */
  function buttonOf(label, run, { primary = false, title = "" } = {}) {
    return el("button", { type: "button", class: "tb-btn" + (primary ? " primary" : ""),
      text: label, title: title || undefined, onclick: (e) => run(e) });
  }
  // A row's name keeps its one line (cut with …, the whole name in its title). Its first action stays a word
  // beside it; where the row is too narrow for all of them (the rail at its usual width), the rest are behind one
  // quiet "⋯" (a small menu, walked with the arrows), so no name is ever broken by four words.
  function row({ name, line = "", mono = false, actions = [] }) {
    const words = actions.map((a) => { const b = buttonOf(a.label, a.run, a); b.classList.add("tb-act"); return b; });
    const more = actions.length > 2 ? el("button", { type: "button", class: "tb-btn tb-more", text: "⋯",
      "aria-label": "More for " + name, title: actions.slice(1).map((a) => a.label).join(", "),
      "aria-haspopup": "menu", "aria-expanded": "false" }) : null;
    const acts = el("div", { class: "tb-acts" + (more ? " has-more" : "") }, words, more);
    const item = el("li", { class: "tb-row" },
      el("div", { class: "tb-main" }, el("div", { class: "tb-name" + (mono ? " mono" : ""), text: name, title: name }),
        line ? el("div", { class: "tb-line", text: line }) : null),
      acts);
    if (more) more.addEventListener("click", () => menuOf(more, actions.slice(1), item));
    item.tbActs = acts;
    return item;
  }
  // The "⋯" menu of a row: its other actions, as the pinned answers' menu is drawn; Escape or a press elsewhere
  // closes it and gives focus back to "⋯".
  let menuAt = null;
  function menuShut(focus) {
    const m = menuAt;
    if (!m) return;
    menuAt = null;
    document.removeEventListener("pointerdown", m.outside, true);
    m.box.remove();
    m.opener.setAttribute("aria-expanded", "false");
    if (focus && m.opener.isConnected) m.opener.focus();
  }
  function menuOf(opener, actions, item) {
    if (menuAt) { const same = menuAt.opener === opener; menuShut(same); if (same) return; }
    const box = el("div", { class: "tb-menu", role: "menu", "aria-label": opener.getAttribute("aria-label") || "More" },
      actions.map((a) => el("button", { type: "button", role: "menuitem", class: "tb-menu-item", text: a.label,
        title: a.title || undefined, onclick: (e) => { menuShut(false); opener.focus(); a.run(e); } })));
    item.append(box);
    // Under its own button, wherever the row ends (a row with its answer open is tall)
    if (box.style && typeof opener.offsetTop === "number") box.style.top = (opener.offsetTop + opener.offsetHeight + 4) + "px";
    const outside = (e) => { if (!box.contains(e.target) && e.target !== opener) menuShut(false); };
    menuAt = { box, opener, outside };
    document.addEventListener("pointerdown", outside, true);
    opener.setAttribute("aria-expanded", "true");
    box.addEventListener("keydown", (e) => {
      const items = [...box.querySelectorAll(".tb-menu-item")], here = items.indexOf(document.activeElement);
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); menuShut(true); }
      else if (e.key === "Tab") menuShut(false);
      else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        items[(here + (e.key === "ArrowDown" ? 1 : -1) + items.length) % items.length]?.focus();
      } else if (e.key === "Home" || e.key === "End") { e.preventDefault(); items[e.key === "Home" ? 0 : items.length - 1]?.focus(); }
    });
    box.scrollIntoView?.({ block: "nearest" });
    box.querySelector(".tb-menu-item")?.focus();
  }
  // A program's code as the person reads it before it is kept: every character on screen (a long line
  // wraps, whitespace and all, where it would otherwise run off the edge), each line numbered as WORKSPACE numbers it,
  // so a wrapped line is seen to be one line; over `most` lines it scrolls in its own box and says how long it is.
  // fold: a page that shows many programs (a pack's preview) shows each one's first lines, and all of it on asking
  // ("Show all 42 lines"), so its own Add is never forty screens down.
  function codeOf(text, { label = "The code", most = 14, fold = 0 } = {}) {
    const lines = String(text ?? "").replace(/\r\n?/g, "\n").replace(/\n$/, "").split("\n");
    const line = (l) => el("span", { class: "tb-code-line", text: l || " " });
    const folded = fold && lines.length > fold + 2;
    const pre = el("pre", { class: "tb-code", tabindex: "0", role: "region", "aria-label": label },
      (folded ? lines.slice(0, fold) : lines).map(line));
    pre.style?.setProperty?.("--tb-code-most", String(most));
    if (String(lines.length).length > 2) pre.classList.add("wide");
    if (folded) {
      const all = buttonOf(`Show all ${lines.length} lines`, () => { pre.append(...lines.slice(fold).map(line)); all.remove(); pre.focus?.(); },
        { title: "Show the rest of the code" });
      all.classList.add("tb-code-more");
      return el("div", { class: "tb-code-box folded" }, pre, all);
    }
    if (lines.length <= most) return pre;
    return el("div", { class: "tb-code-box" }, pre,
      el("p", { class: "tb-code-said", text: `${lines.length} lines · scroll to read it all` }));
  }
  const list = (rows) => el("ul", { class: "tb-list", role: "list" }, rows);
  // A tab's one line over its rows, and its one strong action beside it, in the same place on every tab.
  function barOf({ about = "", button: action = null } = {}) {
    return el("div", { class: "tb-bar" }, about ? el("p", { class: "tb-about", text: about }) : el("span"), action);
  }
  const KINDS = [["Skills", "instructions the assistant follows when you type /name."],
    ["Tools", "programs you or your assistant can run by name."]];
  function whatCanIAdd() {
    const lines = el("ul", { class: "tb-help", hidden: true, id: "tb-help-" + Math.random().toString(36).slice(2, 8) },
      KINDS.map(([name, words]) => el("li", {}, el("strong", { text: name + ":" }), " " + words)));
    // The question says what it opens (what each kind is); the ready-made things to add are one press away
    if (globalThis.ToolboxPacks?.shelfView) lines.append(el("li", { class: "tb-help-ready" }, el("strong", { text: "Ready-made:" }),
      " tools and a dashboard from London Strategic Edge. ",
      el("button", { type: "button", class: "tb-example", text: "Show them", onclick: () => globalThis.ToolboxPacks.shelfView() })));
    const box = el("div", { class: "tb-help-box" });
    const q = el("button", { type: "button", class: "tb-example tb-help-q", text: "What are skills and tools?",
      "aria-expanded": "false", "aria-controls": lines.id, onclick: () => {
        lines.hidden = !lines.hidden;
        q.setAttribute("aria-expanded", lines.hidden ? "false" : "true");
        if (!lines.hidden) box.scrollIntoView?.({ block: "nearest", behavior: "smooth" });   // opened in view
      } });
    box.append(q, lines);
    return box;
  }
  // "New skill", "New tool": asking the assistant in words comes first. A sentence box; its button puts
  // the whole request in the chat box, ready to send (the panel gives way to the chat, as an example sentence does).
  function asker({ label, placeholder = "", lead, hint = "" }) {
    const box = form({ fields: [{ name: "said", label, placeholder, hint, required: true }], submit: "Ask the assistant",
      onSubmit: ({ said }) => ask(lead(String(said).trim().replace(/[.\s]+$/, ""))) });
    box.classList.add("tb-asker");
    return box;
  }
  function empty({ what = "", example = "", examples = null, button = null } = {}) {
    const said = (examples || (example ? [example] : [])).filter(Boolean);
    const sentence = (s) => el("button", { type: "button", class: "tb-example", text: "“" + s + "”",
      title: "Put this in the chat box", onclick: () => ask(s) });
    return el("div", { class: "tb-empty" },
      el("p", { class: "tb-empty-what", text: what }),
      said.length === 1 ? el("p", { class: "tb-empty-try" }, "Ask the assistant: ", sentence(said[0])) : null,
      said.length > 1 ? el("div", { class: "tb-empty-try" }, el("p", { text: "Ask the assistant:" }),
        el("div", { class: "tb-examples" }, said.map(sentence))) : null,
      button ? el("div", { class: "tb-empty-acts" }, button) : null,
      whatCanIAdd());
  }
  // Asked once, in the row itself: the row's actions give way to the question until it is answered.
  function confirm(item, { question, yes = "Delete", onYes }) {
    const acts = item.tbActs || item.lastChild, kept = [...acts.childNodes];
    // Left alone, the question gives focus back to the button that asked it; answered, to the tab (the row may go).
    const asker = acts.contains(document.activeElement) ? document.activeElement : kept[0];
    const back = (focus) => { item.tbBack = null; acts.replaceChildren(...kept); item.classList.remove("asking"); if (focus) asker?.focus(); };
    const no = buttonOf("Cancel", () => back(true));
    const go = buttonOf(yes, async () => {
      go.disabled = no.disabled = true;
      try { await onYes(); } catch (err) { status(String(err.message || err), { error: true }); }
      finally { back(false); body?.focus(); }
    }, { primary: true });
    item.classList.add("asking");
    item.tbBack = back;
    acts.replaceChildren(el("span", { class: "tb-ask", text: question }), go, no);
    if (!acts.tbEscape) {
      acts.tbEscape = true;
      acts.addEventListener("keydown", (e) => { if (e.key === "Escape" && item.tbBack) { e.stopPropagation(); item.tbBack(true); } });
    }
    no.focus();
  }
  // A form: a label over each box. What is wrong with a box is said in red under that box, the box is marked
  // and has the focus (never only in the status line at the foot); Escape inside it leaves the form, as Cancel does,
  // and a second Escape closes the panel. onSubmit may throw fieldError(name, words) to say it at a box.
  function form({ fields = [], submit = "Save", cancel = null, onSubmit, quiet = false }) {
    const inputs = {}, errors = {};
    const box = el("form", { class: "tb-form", novalidate: true });
    for (const f of fields) {
      const id = "tb-f-" + Math.random().toString(36).slice(2, 9);
      const input = f.type === "textarea" ? el("textarea", { id, name: f.name, rows: f.rows || 5, spellcheck: false })
        : f.type === "select" ? el("select", { id, name: f.name }, (f.options || []).map((o) =>
          el("option", { value: typeof o === "string" ? o : o.value, text: typeof o === "string" ? o : o.label })))
        : el("input", { id, name: f.name, type: f.type || "text", autocomplete: "off", spellcheck: false });
      if (f.placeholder) input.placeholder = f.placeholder;
      if (f.value !== undefined) input.value = f.value;
      if (f.required) input.required = true;
      if (f.maxLength) input.setAttribute("data-most", String(f.maxLength));
      const hint = f.hint ? el("small", { class: "tb-hint", id: id + "-hint", text: f.hint }) : null;
      const wrong = el("small", { class: "tb-field-error", id: id + "-error", role: "alert", hidden: true });
      input.setAttribute("aria-describedby", [hint ? hint.id : "", wrong.id].filter(Boolean).join(" "));
      inputs[f.name] = input;
      errors[f.name] = wrong;
      // the label: the person's words, and (a tool's Run form) the code's own name small beside them
      const label = el("label", { for: id }, f.label, f.code ? el("span", { class: "tb-code-name", text: f.code }) : null);
      input.addEventListener("input", () => said(f.name, ""));
      input.addEventListener("change", () => said(f.name, ""));
      box.append(el("div", { class: "tb-field" }, label, input, wrong, hint));
    }
    function said(name, words) {
      const wrong = errors[name], input = inputs[name];
      if (!wrong || !input) return false;
      wrong.textContent = words || "";
      wrong.hidden = !words;
      input.setAttribute("aria-invalid", words ? "true" : "false");
      return true;
    }
    const go = el("button", { type: "submit", class: "tb-btn" + (quiet ? " outline" : " primary"), text: submit });
    // A form typed into is "in use": the list under it is not drawn again until it is left, so what was
    // typed is never thrown away by a change elsewhere (a tool saved by the assistant, another window)
    // Leaving a form (Cancel, Escape) is one step: to its tab, with the keyboard on the tab when nothing else took it,
    // so a second Escape closes the panel; a list that changed meanwhile is drawn now.
    const leave = cancel ? (e) => {
      box.tbDirty = false;
      cancel.run(e);
      // the tab is drawn again after this (a list fetched afresh): the keyboard goes to the tab once it is
      at.refocus = Date.now();
      setTimeout(() => {
        if (at.stale && at.stale === at.tab && !at.view) { at.stale = ""; draw(at.tab); }
        refocus();
      }, 0);
    } : null;
    box.addEventListener("input", () => { box.tbDirty = true; });
    box.addEventListener("change", () => { box.tbDirty = true; });
    box.append(el("div", { class: "tb-form-acts" }, go, cancel ? buttonOf(cancel.label || "Cancel", leave) : null));
    box.addEventListener("submit", async (e) => {
      e.preventDefault();
      box.tbDirty = false;
      for (const name of Object.keys(errors)) said(name, "");
      const shown = (n) => { for (let at = n; at && at !== box; at = at.parentNode) if (at.hidden) return false; return true; };
      const missing = fields.find((f) => f.required && shown(inputs[f.name]) && !String(inputs[f.name].value).trim());
      if (missing) { said(missing.name, missing.needed || `${missing.label} is needed.`); inputs[missing.name].focus(); return; }
      const long = fields.find((f) => f.maxLength && String(inputs[f.name].value).trim().length > f.maxLength);
      if (long) {
        said(long.name, `${long.label} is ${String(inputs[long.name].value).trim().length} characters long; it may be ${long.maxLength} at most.`);
        inputs[long.name].focus(); return;
      }
      go.disabled = true;
      try { await onSubmit(Object.fromEntries(Object.entries(inputs).map(([k, v]) => [k, v.value]))); }
      catch (err) {
        if (err && err.field && said(err.field, String(err.message || err))) inputs[err.field].focus();
        else status(String(err.message || err), { error: true });
      }
      finally { go.disabled = false; }
    });
    if (cancel) box.addEventListener("keydown", (e) => {
      if (e.key !== "Escape" || e.defaultPrevented) return;
      e.preventDefault(); e.stopPropagation();
      leave(e);
    });
    box.tbInputs = inputs;
    box.tbSay = said;
    return box;
  }
  // After a form is left, the keyboard is on its tab when nothing in the panel holds it (the form went with its list)
  function refocus() {
    if (!at.refocus || Date.now() - at.refocus > 3000 || !panel || panel.hidden) return;
    const now = document.activeElement;
    if (now && now !== document.body && panel.contains(now) && now.isConnected !== false) return;
    at.refocus = 0;
    tabs.get(at.tab)?.key?.focus?.();
  }
  // An error meant for one box of a form: thrown from onSubmit, said in red under that box.
  function fieldError(field, words) { const err = new Error(words); err.field = field; return err; }
  // A line says its news and then goes. Words alone go after twelve seconds, a line with Undo when Undo
  // does (fifteen); a failure stays until the next thing is done, since it says what to do.
  function status(text, { error = false, undo = null } = {}) {
    if (!statusLine) return;
    clearTimeout(at.undo);
    statusLine.classList.toggle("error", !!error);
    statusLine.replaceChildren(...(text ? [el("span", { text })] : []));
    if (undo) {
      statusLine.append(" ", buttonOf("Undo", async () => { statusLine.replaceChildren(); try { await undo(); } catch (err) { status(String(err.message || err), { error: true }); } }));
    }
    if (text && !error) {
      const shown = statusLine.firstChild;
      at.undo = setTimeout(() => { if (statusLine.firstChild === shown) statusLine.replaceChildren(); }, undo ? 15000 : 12000);
    }
  }
  // A sentence for the assistant: in the chat box, ready to send, where the person was typing.
  function ask(sentence) {
    const input = document.getElementById("air-input");
    if (!input) return false;
    if (input.value.trim() && input.value !== sentence) {
      status("You have an unsent draft. Finish or clear it in chat first.", { error: true });
      return false;
    }
    if (isOpen()) close();
    input.value = sentence;
    input.dispatchEvent(new Event("input", { bubbles: true }));
    input.focus();
    try { input.setSelectionRange(sentence.length, sentence.length); } catch { /* not every box takes a caret */ }
    return true;
  }

  // app.js tells the panel, at each paint of the chat, whether a question waits there and whether a turn runs.
  const chatNow = { asking: false, busy: false, failed: null };
  // A turn that fails while the panel is open is said here too ("Your message was not answered: …"),
  // once: a failure that came while the panel was shut, or one already said and left, is not said again.
  const told = new WeakSet();
  function chat({ asking = false, busy = false, failed = null } = {}) {
    if (!!asking !== chatNow.asking) ticketFold("card", !!asking);
    chatNow.asking = !!asking; chatNow.busy = !!busy;
    const news = failed && typeof failed === "object" && !told.has(failed) ? failed : null;
    if (news && !isOpen()) told.add(news);
    chatNow.failed = news && isOpen() ? news : chatNow.failed && !busy && !asking && chatNow.failed === failed ? chatNow.failed : null;
    if (!waitLine) return;
    const why = chatNow.failed ? String(chatNow.failed.text || "").trim().replace(/\s+/g, " ") : "";
    const say = chatNow.asking ? "The assistant is waiting for your answer in the chat."
      : chatNow.busy ? "The assistant is answering in the chat."
      : why ? "Your message was not answered: " + (why.length > 220 ? why.slice(0, 220).replace(/\s+\S*$/, "") + "…" : why) : "";
    waitLine.hidden = !say;
    waitLine.classList.toggle("failed", !!why && !chatNow.asking && !chatNow.busy);
    if (!say) { waitLine.replaceChildren(); waitLine.setAttribute("data-key", ""); return; }
    const key = say + (chatNow.busy ? " ·busy" : "");
    if (waitLine.getAttribute("data-key") === key) return;   // the same line stays (its buttons keep their focus)
    waitLine.setAttribute("data-key", key);
    const stop = chatNow.busy ? buttonOf("Stop", () => document.getElementById("air-stop")?.click(), { title: "Stop the assistant's answer" }) : null;
    waitLine.replaceChildren(...[el("span", { text: say }), buttonOf("Show it", () => close(), { primary: chatNow.asking || !!why, title: "Close the Toolbox and show the chat" }), stop]
      .filter(Boolean));                                     // (no "null" where there is no Stop)
  }

  /* ----- the panel ----- */
  function build() {
    const rail = document.getElementById("ai-rail"), head = document.getElementById("air-head");
    if (!rail || !head || panel) return;
    button = el("button", { type: "button", id: "air-toolbox", title: "Toolbox: your skills and tools",
      "aria-label": "Toolbox", "aria-expanded": "false", "aria-controls": "toolbox", onclick: () => (isOpen() ? close() : open()) },
      svg(["M4 8h16a1 1 0 0 1 1 1v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V9a1 1 0 0 1 1-1z", "M9 8V6a2 2 0 0 1 2-2h2a2 2 0 0 1 2 2v2", "M3 13h18", "M10 13v2h4v-2"]),
      el("span", { class: "tb-word", text: "Toolbox" }));        // Its word beside it where the rail has room
    const after = document.getElementById("air-new");
    if (after && after.parentNode === head) after.after(button); else head.append(button);
    // the word beside the icon where the rail's head has room for it (the icon alone, its name in the title, where not)
    if (typeof ResizeObserver === "function") new ResizeObserver(() => button.classList.toggle("worded", head.clientWidth >= 330)).observe(head);
    bar = el("div", { class: "tb-tabs", role: "tablist", "aria-label": "Toolbox" });
    body = el("div", { class: "tb-body", id: "tb-panel", role: "tabpanel", tabindex: "-1" });
    statusLine = el("p", { class: "tb-status", role: "status", "aria-live": "polite" });
    // The chat is behind the panel: a question waiting there, or a turn that runs, is said here, with
    // the way to it and Stop
    waitLine = el("div", { class: "tb-wait", role: "status", "aria-live": "polite", hidden: true });
    foot = el("div", { class: "tb-foot", hidden: true });
    panel = el("section", { id: "toolbox", class: "tb", "aria-labelledby": "tb-title", hidden: true },
      el("div", { class: "tb-head" }, el("h2", { id: "tb-title", text: "Toolbox" }),
        el("button", { type: "button", class: "tb-close", "aria-label": "Close the Toolbox", title: "Close (Esc)", onclick: () => close() },
          svg(["M6 6l12 12", "M18 6 6 18"]))),
      bar, waitLine, body, statusLine, foot);
    panel.addEventListener("keydown", (e) => { if (e.key === "Escape" && !e.defaultPrevented) { e.preventDefault(); close(); } });
    bar.addEventListener("keydown", (e) => {
      const keys = [...bar.children], here = keys.indexOf(document.activeElement);
      if (here < 0 || !["ArrowLeft", "ArrowRight", "Home", "End"].includes(e.key)) return;
      e.preventDefault();
      const next = e.key === "Home" ? 0 : e.key === "End" ? keys.length - 1 : (here + (e.key === "ArrowRight" ? 1 : -1) + keys.length) % keys.length;
      keys[next].focus(); keys[next].click();
    });
    const chat = document.getElementById("air-chat");
    rail.insertBefore(panel, chat && chat.parentNode === rail ? chat : null);
    drawTabs();
    if (at.foot) setFoot(at.foot);
  }
  const isOpen = () => !!panel && !panel.hidden;
  // While the Toolbox is open it has the rail's whole height: the order ticket goes to its smallest step
  // (what a double click on its handle does) and the rail's widgets give way; when it closes the ticket is again at
  // the person's own step. Their step is the one the ticket keeps (lse.ticket.size), which this never writes, so it
  // is never lost, a reload included.
  // The chat folds the ticket the same way while an Allow card waits in it, so the card's code can be
  // read while it asks; the ticket is the person's own again once nothing wants the room (the panel shut, the card
  // answered).
  const folds = new Set();
  function ticketFold(why, fold) {
    if (fold) folds.add(why); else folds.delete(why);
    if (typeof tpxSizeApply !== "function" || typeof tpxSizeHeights !== "function" || typeof tpxSizeKept !== "function") return;
    try {
      if (folds.size && !at.folded) {
        const panelEl = document.getElementById("trade-panel");
        if (!panelEl || panelEl.classList.contains("hidden")) { at.folded = true; tpxSizeApply(3); return; }
        tpxSizeApply(tpxSizeFirstOf(tpxSizeHeights(), 3));
        at.folded = true;
      } else if (!folds.size && at.folded) {
        at.folded = false;
        tpxSizeApply(tpxSizeKept());
      }
    } catch (err) { console.error(err); }
  }
  function shown() {
    panel.hidden = false;
    chat({ asking: chatNow.asking, busy: chatNow.busy });
    document.getElementById("ai-rail")?.classList.add("tb-open");
    button?.setAttribute("aria-expanded", "true");
    ticketFold("toolbox", true);
  }
  // Where focus goes back to when the panel closes: what opened it, unless that was the chat box or nothing (a page
  // that opened it by itself), then the Toolbox's own button.
  const openerNow = () => {
    const now = document.activeElement;
    return now && now !== document.body && now.id !== "air-input" && !panel?.contains(now) ? now : button;
  };
  function open(id) {
    build();
    if (!panel) return;
    if (!isOpen()) at.opener = openerNow();
    if (id || !isOpen()) { at.view = null; at.views = []; }   // a tab asked for, or the panel opened afresh
    shown();
    const chosen = id && tabs.has(id) ? id : at.tab && tabs.has(at.tab) ? at.tab : ordered()[0]?.id || "";
    if (at.view) { drawView(); countAll(""); return; }
    show(chosen);
    countAll(chosen);
    (tabs.get(chosen)?.key || panel).focus?.();
  }
  // A page of the panel that is not a tab (Export, Import, the shelf): no tab is chosen while it shows; Back, or
  // Escape, returns to the tab it came from. A page opened from another page ({over: true}: See inside, from
  // the shelf) goes back to that page first, one step at a time.
  function view(page, { over = false } = {}) {
    if (!page || typeof page.render !== "function") throw new Error("Toolbox.view needs {title, render(box)}");
    build();
    if (!panel) return;
    if (!isOpen()) { at.opener = openerNow(); shown(); }
    if (over && at.view && at.view !== page) at.views.push(at.view);
    else if (!over) at.views = [];
    at.view = page;
    status("");
    drawView();
    countAll("");
  }
  async function drawView() {
    const page = at.view;
    if (!page || !body) return;
    ++at.drawn;
    for (const tab of tabs.values()) { tab.key?.setAttribute("aria-selected", "false"); tab.key?.setAttribute("tabindex", "-1"); }
    if (tabs.get(at.tab)?.key) tabs.get(at.tab).key.setAttribute("tabindex", "0");
    body.removeAttribute("aria-labelledby");
    body.setAttribute("aria-label", page.title || "Toolbox");
    const backTo = at.views.length ? at.views[at.views.length - 1].title || "the page before" : tabs.get(at.tab)?.title || "the Toolbox";
    const backBtn = buttonOf("‹ Back", () => back(), { title: "Back to " + backTo });
    backBtn.classList.add("tb-back");
    const box = el("div", { class: "tb-tab-body tb-view" },
      el("div", { class: "tb-view-head" }, backBtn, el("h3", { class: "tb-view-title", text: page.title || "" })));
    box.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && !e.defaultPrevented && at.view === page) { e.preventDefault(); e.stopPropagation(); back(); }
    });
    body.replaceChildren(box);
    markFoot(page.mark || "");
    try { await page.render(box); }
    catch (err) { status(String(err.message || err), { error: true }); }
    if (at.view === page) (box.querySelector?.("[autofocus]") || backBtn).focus?.();
  }
  // While a page of the foot shows (the shelf, Export), its button is marked as the chosen tab is
  function markFoot(mark) {
    for (const b of foot?.querySelectorAll?.(".tb-btn") || []) {
      const on = !!mark && b.tbMark === mark;
      b.classList.toggle("current", on);
      if (on) b.setAttribute("aria-current", "page"); else b.removeAttribute("aria-current");
    }
  }
  // Every page over the tabs gone at once: the tab again (a failed import must not stand under another pack's page).
  function home() {
    at.views = [];
    if (at.view) back();
  }
  function back() {
    if (!at.view) return;
    if (at.views.length) {                    // the page this one was opened from
      at.view = at.views.pop();
      status("");
      drawView();
      return;
    }
    at.view = null;
    markFoot("");
    body?.removeAttribute("aria-label");
    show(at.tab && tabs.has(at.tab) ? at.tab : ordered()[0]?.id || "");
    tabs.get(at.tab)?.key?.focus?.();
  }
  function close() {
    if (!isOpen()) return;
    menuShut(false);
    panel.hidden = true;
    document.getElementById("ai-rail")?.classList.remove("tb-open");
    button?.setAttribute("aria-expanded", "false");
    ticketFold("toolbox", false);
    if (chatNow.failed) { told.add(chatNow.failed); chatNow.failed = null; chat(chatNow); }
    const back = at.opener && at.opener.isConnected !== false ? at.opener : button;
    at.opener = null;
    back?.focus?.();
  }
  // Every tab's count beside its title when the panel opens (the one shown is counted as it is drawn), or one tab's.
  function countAll(except, only = "") {
    for (const tab of tabs.values()) {
      if (tab.id === except || !tab.count || (only && tab.id !== only)) continue;
      Promise.resolve().then(() => tab.count()).then((n) => {
        tab.counted = Number.isFinite(n) ? n : null;
        if (tab.key) tab.key.lastChild.textContent = tab.counted > 0 ? String(tab.counted) : "";
      }).catch(() => {});
    }
  }
  const ordered = () => [...tabs.values()].sort((a, b) => (a.order ?? 100) - (b.order ?? 100) || a.title.localeCompare(b.title));
  function drawTabs() {
    if (!bar) return;
    bar.replaceChildren(...ordered().map((tab) => {
      const chosen = tab.id === at.tab;
      const key = el("button", { type: "button", role: "tab", id: "tb-tab-" + tab.id, "aria-controls": "tb-panel",
        "aria-selected": chosen && !at.view ? "true" : "false", tabindex: chosen ? "0" : "-1", class: "tb-tab", onclick: () => show(tab.id) },
        el("span", { text: tab.title }), el("span", { class: "tb-count", text: Number.isFinite(tab.counted) && tab.counted > 0 ? String(tab.counted) : "" }));
      tab.key = key;
      return key;
    }));
  }
  async function show(id) {
    if (!body || !tabs.has(id)) { body?.replaceChildren(); return; }
    if (at.tab !== id || at.view) status("");
    at.view = null;
    at.views = [];
    markFoot("");
    at.tab = id;
    for (const tab of tabs.values()) {
      tab.key?.setAttribute("aria-selected", tab.id === id ? "true" : "false");
      tab.key?.setAttribute("tabindex", tab.id === id ? "0" : "-1");
    }
    body.setAttribute("aria-labelledby", "tb-tab-" + id);
    await draw(id);
  }
  // A tab is counted, then drawn: none draws its empty state, any draws its rows under its one line.
  async function draw(id, refreshing = false) {
    const tab = tabs.get(id);
    if (!tab || !body || at.view) return;
    const turn = ++at.drawn;
    let counted = null;
    try { counted = tab.count ? await tab.count() : null; }
    catch (err) { if (turn === at.drawn && at.tab === id) { body.replaceChildren(); status(String(err.message || err), { error: true }); } return; }
    tab.counted = Number.isFinite(counted) ? counted : null;
    if (tab.key) tab.key.lastChild.textContent = tab.counted > 0 ? String(tab.counted) : "";
    if (turn !== at.drawn || at.tab !== id || at.view) return;
    const box = el("div", { class: "tb-tab-body" });
    if (counted === 0 && tab.emptyState) box.append(empty(tab.emptyState));
    else {
      if (tab.about) box.append(el("p", { class: "tb-about", text: tab.about }));
      try { await tab.render(box); }
      catch (err) { status(String(err.message || err), { error: true }); }
    }
    if (turn === at.drawn && at.tab === id && !at.view) {
      // An edit or a run can begin while an automatic refresh is fetching its list.
      if (refreshing && inUse(body)) { at.stale = id; return; }
      body.replaceChildren(box);
      refocus();
    }
  }
  function addTab(tab) {
    if (!tab || typeof tab.id !== "string" || !tab.id || typeof tab.title !== "string" || typeof tab.render !== "function")
      throw new Error("Toolbox.addTab needs {id, title, render(container)}");
    tabs.set(tab.id, { ...tab, counted: null });
    drawTabs();
    if (isOpen() && (at.tab === tab.id || !tabs.has(at.tab))) show(at.tab && tabs.has(at.tab) ? at.tab : tab.id);
  }
  function removeTab(id) {
    tabs.delete(id);
    if (at.tab === id) at.tab = "";
    drawTabs();
    if (isOpen()) show(at.tab || ordered()[0]?.id || "");
  }
  // A form typed into somewhere in the panel: its tab is counted, not drawn again, until the form is left.
  function inUse(node) {
    if (!node) return false;
    if (node.tbDirty) return true;
    for (const kid of node.children || []) if (inUse(kid)) return true;
    return false;
  }
  function refresh(id) {
    if ((id && !tabs.has(id)) || !isOpen()) return;       // opening counts and draws afresh
    if (at.view) { countAll("", id || ""); return; }    // a page over the tabs stays; the counts follow
    if (!id || id === at.tab) { if (inUse(body)) { at.stale = at.tab; countAll("", at.tab); } else draw(at.tab, true); }
    else countAll(at.tab, id);
  }
  function setFoot(render) {
    at.foot = render || null;
    if (!foot) return;
    foot.replaceChildren();
    foot.hidden = !render;
    if (render) render(foot);
  }

  /* ----- the Skills tab: today's skills (engine/skills.py), run, edit and delete as the chat's menu offers them ----- */
  const skills = { bound: null, list: [], unlisted: [] };
  async function skillsRead() {
    if (skills.bound) {
      const [list, said] = await Promise.all([skills.bound.load(), api("/api/ai/skills").catch(() => ({}))]);
      skills.list = list; skills.unlisted = said.unlisted || [];
    } else {
      const said = await api("/api/ai/skills");
      skills.list = said.skills || []; skills.unlisted = said.unlisted || [];
    }
    return skills.list;
  }
  // A file of the workspace opened in WORKSPACE beside the Toolbox, which stays open with its line.
  function openInWorkspace(path, said) {
    const wsx = document.getElementById("wsx");
    if (typeof globalThis.wsxOpen !== "function") { status("The workspace is not open in this window.", { error: true }); return; }
    if (wsx && wsx.classList.contains("hidden")) document.getElementById("rail-workspace")?.click();
    Promise.resolve(globalThis.wsxOpen(path)).then(() => { if (said) status(said); })
      .catch(() => status(`${path.split("/").slice(-2).join("/")} could not be opened.`, { error: true }));
  }
  function skillOpen(name) {
    openInWorkspace(`skills/${name}/SKILL.md`, `/${name} is open in WORKSPACE: change its steps there.`);
  }
  // New skill: in words, to the assistant (there is no form for a skill: the assistant writes it, the person reads it).
  function newSkill(area, focusBack) {
    if (area.childNodes.length) { area.replaceChildren(); focusBack?.focus?.(); return; }
    const said = asker({ label: "What should the skill do?", placeholder: "the week's close, move and range",
      hint: "The assistant writes it as steps and saves it once you allow it. Then run it here, or type / and its name.",
      lead: (s) => `Make me a skill that does this, step by step: ${s}.` });
    said.addEventListener("keydown", (e) => {
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); area.replaceChildren(); focusBack?.focus?.(); }
    });
    area.replaceChildren(said);
    said.tbInputs.said.focus();
  }
  const skillButton = (area) => {
    const go = buttonOf("New skill", () => newSkill(area, go), { primary: true, title: "Ask the assistant for a skill, in words" });
    return go;
  };
  async function skillDelete(name) {
    const path = `skills/${name}/SKILL.md`;
    const kept = await api("/api/ws-files/read?path=" + encodeURIComponent(path)).then((d) => d.content).catch(() => null);
    await api("/api/ai/skills/" + encodeURIComponent(name), { method: "DELETE" });
    status(`Deleted the skill /${name}.`, { undo: kept === null ? null : async () => {
      await api("/api/ws-files/write", { method: "POST", body: { path, content: kept } });
      status(`The skill /${name} is back.`);
      skills.bound?.changed?.({ name, saved: true });        // the chat that said it was removed says it is back
      refresh("skills");
    } });
    refresh("skills");
  }
  addTab({
    id: "skills", title: "Skills", order: 10,
    count: () => skillsRead().then((found) => found.length + skills.unlisted.length),
    emptyState: null,
    render(box) {
      const area = el("div", { class: "tb-new-area" });
      if (!skills.list.length && !skills.unlisted.length) {
        const none = empty({ what: "A skill is a recipe in words the assistant follows, step by step, whenever you ask for it by name.",
          example: "Make me a skill called week-check: the close, the week's move and the range of the chart's instrument",
          button: skillButton(area) });
        const acts = [...none.children].find((n) => n.classList.contains("tb-empty-acts"));
        if (acts) acts.after(area); else none.append(area);
        box.append(none);
        return;
      }
      box.append(barOf({ about: "Recipes in words the assistant follows, step by step. Run one here, or type / and its name in the chat.",
        button: skillButton(area) }), area);
      box.append(list(skills.list.map((k) => {
        const item = row({ name: "/" + k.name, line: k.description, actions: [
          { label: "Run", title: `Run /${k.name} now`, run: () => {
            const ran = skills.bound ? skills.bound.run(k.name) : false;
            if (ran === "busy") status("The assistant is still answering. Run it when it has finished.", { error: true });
            else if (!ran) status(`/${k.name} could not be run from here. Type /${k.name} in the chat.`, { error: true });
            else close();
          } },
          { label: "Edit", title: `Change the steps of /${k.name} in WORKSPACE`, run: () => skillOpen(k.name) },
          { label: "Export", title: `Save /${k.name} as a pack file to share`, run: () => globalThis.ToolboxPacks?.exportOne("skill", k.name) },
          { label: "Delete", title: `Delete /${k.name}`, run: () => confirm(item, { question: `Delete the skill /${k.name}?`, yes: "Delete",
            onYes: () => skillDelete(k.name) }) },
        ] });
        return item;
      }).concat(skills.unlisted.map((k) => {
        // A skill folder that cannot be listed is shown with why, and Edit to mend it
        const item = row({ name: k.name, line: k.problem, actions: [
          { label: "Edit", title: `Open ${k.name}'s file in WORKSPACE, to rename its folder`,
            run: () => openInWorkspace(k.path, "Its file is open in WORKSPACE: rename its folder in the explorer.") }] });
        item.classList.add("broken");
        return item;
      }))));
    },
  });
  // app.js hands over its own list and its way of running a skill (setupAiPanel), so both read the same skills.
  function bindSkills(bound) { skills.bound = bound; refresh("skills"); }
  for (const type of ["skills_changed", "workspace_changed", "workspace_removed"])
    on(type, (ev) => { if (type === "skills_changed" || String(ev.path || "").startsWith("skills/")) refresh("skills"); });

  /* ----- ToolCards: the chat's tool cards, for later steps to draw on ----- */
  const actions = new Set(), renderers = new Map(), titles = new Map(), OURS = new Set(["my_tools", "terminal"]);
  // Tools of a model on LSE credits whose answer is kept on the card but that nothing else draws: their answer is
  // drawn as a CLI card draws its output (lse_data's table as a table), not "no captured output".
  const KEPT = new Set(["lse_data", "list_skills", "read_skill", "save_skill", "list_datasets"]);
  const base = (name) => String(name || "").replace(/^mcp__[a-z0-9_]+__/, "").replace(/^lse_terminal\./, "");
  const parsed = (value) => {
    if (typeof value !== "string") return value ?? null;
    try { return JSON.parse(value); } catch { return value; }
  };
  // The thing a call is about: an instrument, a name, a search; else its first short word or figure.
  const subject = (args) => {
    if (!args || typeof args !== "object") return "";
    const said = (v) => (typeof v === "string" || typeof v === "number") && String(v).trim() ? String(v).trim() : "";
    for (const key of ["symbol", "name", "query", "instrument", "market", "path", "title", "tool"]) if (said(args[key])) return said(args[key]).slice(0, 80);
    return Object.values(args).map(said).find((v) => v && v.length <= 40) || "";
  };
  const innerOf = (args, ...own) => {
    let inner = parsed(args?.args);
    if (!inner || typeof inner !== "object" || Array.isArray(inner))
      inner = Object.fromEntries(Object.entries(args || {}).filter(([k]) => !own.includes(k) && k !== "args"));
    return inner;
  };
  // The card's line for my_tools and terminal (the engine's terminal_actions.card_line says the same).
  function line(name, given) {
    const args = parsed(given);
    if (!args || typeof args !== "object") return "";
    const tool = base(name), what = String(args[tool === "terminal" ? "action" : "tool"] || "").trim().slice(0, 60);
    if (tool !== "terminal" && what === "list") return "What there is";
    return [what || "help", subject(innerOf(args, "action", "tool", "into"))].filter(Boolean).join(" · ").slice(0, 200);
  }
  // What a card keeps of its call and answer, bounded, so a chat stays small when it is saved.
  function keep(row, { args, result } = {}) {
    const fits = (v) => { try { return JSON.stringify(v).length <= 8000; } catch { return false; } };
    if (args !== undefined && args !== null && fits(args)) row.args = parsed(args);
    if (result !== undefined && result !== null && fits(result)) row.result = result;
    return row;
  }
  // A hosted turn's own record (its `done` messages): each card's call and answer, found by the call's id.
  function settle(rows, messages) {
    const calls = new Map(), answers = new Map();
    for (const m of messages || []) {
      if (m?.role === "assistant" && Array.isArray(m.tool_calls)) {
        for (const c of m.tool_calls) if (c?.id) calls.set(c.id, c.function?.arguments);
      } else if (m?.role === "tool" && m.tool_call_id) answers.set(m.tool_call_id, m.content);
    }
    for (const row of rows || []) {
      if (!row?.id) continue;
      if (row.args == null && calls.has(row.id)) keep(row, { args: calls.get(row.id) });
      if (row.result == null && answers.has(row.id)) keep(row, { result: answers.get(row.id) });
    }
  }
  function card(row, agent, redraw) {
    const given = parsed(row.args), input = given && typeof given === "object" && !Array.isArray(given) ? given : {};
    const tool = base(row.name), raw = row.result ?? row.output ?? null;
    const status = row.status === "running" ? "running" : row.status === "error" ? "error" : "ok";
    // the parameters of what was called: under `args` for the tools that take one (my_tools, terminal, lse_data)
    const nested = OURS.has(tool) || tool === "lse_data";
    return { tool, action: String((tool === "my_tools" ? input.tool : input.action || input.tool) || ""),
      args: nested ? innerOf(input, "action", "tool", "into") : input, input,
      result: parsed(raw), text: typeof raw === "string" ? raw : raw === null ? "" : JSON.stringify(raw), status,
      id: row.id || "", agent: agent || "", row, redraw: redraw || (() => {}) };
  }
  const drawerOf = (c) => renderers.get(c.tool + "\u0000" + c.action) || renderers.get(c.tool + "\u0000*");
  // A card a later step draws itself stands open the first time it is drawn; the person may fold it.
  function prepare(row) {
    if (row.tcPrepared) return;
    const c = card(row);
    if (drawerOf(c)) { row.open = true; row.tcPrepared = true; }
  }
  function drawCard(body, row, agent, redraw) {
    const c = card(row, agent, redraw), fn = drawerOf(c);
    if (fn) {
      try { if (fn(body, c) === true) return true; }
      catch (err) { console.error(err); }
    }
    // The two tools' own cards, and the answer kept on the card of a turn that keeps no output of its own (LSE
    // credits, a personal model): the answer, a table as a table.
    if ((OURS.has(c.tool) || KEPT.has(c.tool)) && !row.output && c.text) {
      const said = unwrapped(c.result);
      const refused = said && typeof said === "object" && typeof said.error === "string" ? said.error : "";
      const text = typeof said === "string" ? said : c.text;
      body.append(refused ? el("div", { class: "tc-said", text: refused }) : tableOrText(text));
      return true;
    }
    return false;
  }
  // A model on LSE credits hands a tool's answer back as {"result": <what the tool said>}.
  function unwrapped(r) {
    if (r && typeof r === "object" && !Array.isArray(r) && Object.keys(r).length === 1 && "result" in r)
      return typeof r.result === "string" ? parsed(r.result) : r.result;
    return r;
  }
  // A CSV under a line or two of words (the data server's way), drawn as the Tools tab draws a table; else the words.
  function csvLine(text) {
    const out = []; let cell = "", quoted = false;
    for (let i = 0; i < text.length; i++) {
      const ch = text[i];
      if (quoted) { if (ch === '"' && text[i + 1] === '"') { cell += '"'; i++; } else if (ch === '"') quoted = false; else cell += ch; }
      else if (ch === '"') quoted = true; else if (ch === ",") { out.push(cell); cell = ""; } else cell += ch;
    }
    out.push(cell);
    return out;
  }
  function tableOrText(text) {
    const lines = String(text || "").replace(/\r/g, "").split("\n");
    for (let start = 0; start < Math.min(lines.length - 1, 6); start++) {
      const head = csvLine(lines[start]);
      if (head.length < 2 || head.some((h) => !h.trim() || h.length > 40)) continue;
      const rows = [];
      let at = start + 1;
      for (; at < lines.length && lines[at].trim() && !lines[at].startsWith("["); at++) {
        const cells = csvLine(lines[at]);
        if (cells.length !== head.length) break;
        rows.push(cells);
      }
      if (!rows.length || (at < lines.length && lines[at].trim() && !lines[at].startsWith("["))) continue;
      const about = lines.slice(0, start).join(" ").trim(), after = lines.slice(at).join("\n").trim();
      const numeric = head.map((_, i) => rows.every((r) => r[i] === "" || /^[-+]?[\d,]*\.?\d+(e[-+]?\d+)?%?$/i.test(r[i])));
      const shown = rows.slice(0, 300);
      return el("div", { class: "tbt-answer in-chat" },
        about ? el("p", { class: "tbt-meta", text: about.length > 300 ? about.slice(0, 300) + "…" : about }) : null,
        el("div", { class: "tbt-scroll", tabindex: "0", role: "region", "aria-label": "The answer, as a table" },
          el("table", { class: "tbt-table" },
            el("thead", {}, el("tr", {}, head.map((h, i) => el("th", { scope: "col", class: numeric[i] ? "n" : null, text: h })))),
            el("tbody", {}, shown.map((r) => el("tr", {}, r.map((v, i) => el("td", { class: numeric[i] ? "n" : null, text: v }))))))),
        rows.length > shown.length ? el("p", { class: "tbt-meta", text: `The first ${shown.length} of ${rows.length} rows.` }) : null,
        after ? el("p", { class: "tbt-meta", text: after.length > 300 ? after.slice(0, 300) + "…" : after }) : null);
    }
    return el("pre", { class: "air-tc-out", text: text.length > 4000 ? text.slice(0, 4000) + "\n…" : text });
  }
  // The quiet actions stand under a card whether it is open or not ("Pin to dashboard" is found without opening).
  function cardActions(body, row, agent, redraw) {
    if (!actions.size) return;
    const c = card(row, agent, redraw), shown = [];
    for (const fn of actions) {
      let offered = null;
      try { offered = fn(c); } catch (err) { console.error(err); }
      if (offered && offered.label && typeof offered.run === "function") shown.push(offered);
    }
    if (shown.length) body.append(el("div", { class: "tc-actions" }, shown.map((a) =>
      el("button", { type: "button", class: "tc-action", text: a.label, title: a.title || undefined,
        onclick: (e) => { e.stopPropagation(); a.run(c); } }))));
  }
  function addAction(fn) { actions.add(fn); return () => actions.delete(fn); }
  // A card that waits on the person (Allow / Deny, an order to place) brought wholly into view in the chat;
  // one taller than the chat stands with its top at the top, and its buttons stay at the chat's foot (sticky).
  function reveal(node) {
    const box = document.getElementById("air-msgs");
    if (!box || !node || !box.contains(node)) return;
    const b = box.getBoundingClientRect(), r = node.getBoundingClientRect();
    if (r.height > b.height - 8) box.scrollTop += r.top - b.top - 4;
    else if (r.bottom > b.bottom - 4) box.scrollTop += r.bottom - b.bottom + 4;
    else if (r.top < b.top) box.scrollTop += r.top - b.top - 4;
  }
  // The card's head in the person's words: what its module registered, else a saved tool's own name,
  // else the Terminal's action in words. Its line then says the rest, without the name said twice.
  function title(tool, action, words) {
    const key = String(tool) + "\u0000" + (action || "*");
    titles.set(key, words);
    return () => { if (titles.get(key) === words) titles.delete(key); };
  }
  // What the head says of how it went, in the person's words, beside the name: nothing when it simply did
  // what it says (never a bare "ok"), "Declined" in the ink for the person's own No, "Not answered" when the question
  // waited too long, and "Not done" in red only for a real failure.
  function stateOf(c) {
    if (c.status === "running") return { word: "⋯", tone: "running" };
    if (c.status !== "error") return { word: "", tone: "" };
    let text = String(c.text || "");
    try { text += " " + JSON.stringify(c.result ?? ""); } catch { /* the words alone */ }
    if (/\bdeclined\b/i.test(text)) return { word: "Declined", tone: "" };
    if (/did not answer within/i.test(text)) return { word: "Not answered", tone: "" };
    return { word: "Not done", tone: "error" };
  }
  // Use readable names for the data server's questions on cards.
  const DATA_WORDS = { list_markets: "The markets the data server holds", search_instruments: "Find an instrument",
    get_latest: "Latest available price (futures use the last completed day)", get_candles: "Candles", get_economic_calendar: "Economic calendar",
    get_economic_series: "An economic series", get_bond_yields: "Bond yields", get_cot: "Commitments of Traders",
    get_option_chain: "Option chain", get_option_flow: "Option flow", get_earnings: "Earnings",
    get_insider_trades: "Insider trades", get_financial_reports: "Company financials", get_company: "Company profile",
    get_corporate_actions: "Corporate actions", get_ticks: "Ticks", get_usage: "Your LSE Data use",
    get_dataset: "A dataset", search_dataset: "Search a dataset", get_news: "News", help: "What it can answer" };
  const dataWords = (name) => {
    const n = String(name || "");
    if (DATA_WORDS[n]) return DATA_WORDS[n];
    const w = n.replace(/^get_/, "").replace(/_/g, " ").trim();
    return w ? w.charAt(0).toUpperCase() + w.slice(1) : "";
  };
  function head(row) {
    const c = card(row);
    if (c.tool === "lse_data") {
      const asked = String(c.input?.tool || c.action || "").trim();
      const about = subject(c.args).replace(/^([A-Z]{3})_([A-Z]{3})$/, "$1/$2");
      return { title: "LSE Data", detail: [asked ? dataWords(asked) : "", about].filter(Boolean).join(" · ") || String(row.detail || ""), state: null };
    }
    if (!OURS.has(c.tool)) return null;
    const own = titles.get(c.tool + "\u0000" + c.action) || titles.get(c.tool + "\u0000*");
    let got = null;
    try { got = typeof own === "function" ? own(c) : own || null; } catch (err) { console.error(err); }
    // a module's title may be words, or {title, detail, state} when it says the line and the state itself (an order)
    const whole = got && typeof got === "object" ? got : null;
    let named = whole ? String(whole.title || "") : String(got || "");
    const verb = c.action;
    if (!named) {
      const about = String(c.args?.tool || c.args?.action || c.args?.name || "").slice(0, 60);
      if (verb === "help" && about) named = c.tool === "my_tools" ? "About " + about : "How to " + about.replace(/_/g, " ");
      else if (c.tool === "my_tools") named = !verb || verb === "list" || verb === "help" ? "Your tools"
        : verb === "save" ? "Save a tool" : verb === "delete" ? "Delete a tool" : verb;
      else named = verb && verb !== "help" ? verb.charAt(0).toUpperCase() + verb.slice(1).replace(/_/g, " ") : "The Terminal's actions";
    }
    let detail = String(row.detail || "");
    // a saved tool's card: its name in the head, the values it was given in the line
    const said = (v) => (v && typeof v === "object" ? JSON.stringify(v) : String(v));
    if (whole && whole.detail !== undefined) detail = String(whole.detail || "");
    else if (c.tool === "my_tools" && (named === verb || whole?.values) && c.args && typeof c.args === "object" && Object.keys(c.args).length)
      detail = Object.entries(c.args).map(([k, v]) => `${k} ${said(v)}`).join(" · ").slice(0, 200);
    else if (verb === "help" && /^(?:How to|About) /.test(named)) detail = "";
    else if (verb && detail.startsWith(verb + " · ")) detail = detail.slice(verb.length + 3);
    else if (detail === verb || (c.tool === "my_tools" && detail === "What there is" && named === "Your tools")) detail = detail === verb ? "" : detail;
    const state = whole && whole.state && c.status !== "running" && c.status !== "error" ? whole.state : stateOf(c);
    return { title: String(named), detail, state: typeof state === "string" ? { word: state, tone: "" } : state };
  }
  function renderer(tool, action, fn) {
    const key = String(tool) + "\u0000" + (action || "*");
    renderers.set(key, fn);
    return () => { if (renderers.get(key) === fn) renderers.delete(key); };
  }

  globalThis.Toolbox = { addTab, removeTab, open, close, refresh, setFoot, on, api, ask, status, bindSkills, isOpen,
    view, back, home, openInWorkspace, chat,
    ui: { row, list, form, empty, confirm, button: buttonOf, bar: barOf, code: codeOf, asker, fieldError } };
  globalThis.ToolCards = { addAction, renderer, title, head, line, keep, settle, card, prepare, draw: drawCard,
    actions: cardActions, table: tableOrText, reveal, stateOf, dataWords };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", build);
  else build();
})();
