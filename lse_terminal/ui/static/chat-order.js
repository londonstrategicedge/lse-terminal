"use strict";
/* An order the assistant proposes, as a card the person places. "The assistant fills in the
   ticket. You place the order."

   The assistant's `terminal` action propose_order (engine/order_proposals.py) checks an order as the ticket's account
   takes it and keeps it. Its card in the chat (ToolCards.renderer) reads like the ticket: the side told apart as the
   ticket tells it (the word, in the tone of its price), the size in the account's own unit, the instrument, the order
   type and price, stop loss and take profit at the instrument's places, the account by name, and LIVE in words when
   it is not a demo. Under it: Place order, Review in ticket, Dismiss.

   ONLY THE PERSON'S PRESS PLACES IT. Place order acts on a trusted press alone (event.isTrusted: a made-up click is
   refused), asks the engine for the one placing of a proposal still open on its own account (/claim: under ten
   minutes old, made by this run of the engine, the ticket still on that account), fills the ticket with the engine's
   record and presses the ticket's own road: tpxOrder for an order at market, tpxPlacePending for a limit or a stop
   (app.js). Its answer, the fill, the working order or the broker's own words, is said on the card and kept
   (/settle). Review in ticket fills the real ticket instead and hands the order to it; a limit or a stop waits there
   on a line of its own with its price, as the ticket has no price box of its own. Dismiss closes it. A proposal
   ten minutes old, of an engine since restarted, or whose account changed has lapsed and offers Propose again.

   On a model on LSE credits the tool's answer reaches the page only when the turn ends; the engine tells the page of
   a proposal (order_proposed) or a refusal (order_refused) the moment the action runs, by the call's id, so the card
   is drawn then. A chat opened again reads each proposal's state from the engine.
   Verify: tests/test_chat_order.mjs; tests/test_order_proposals.py. */
(() => {
  const known = new Map();       // proposal id -> the engine's record of it
  const byCall = new Map();      // a hosted turn's call id -> proposal id, or {refused} (told before the turn's answer)
  const reading = new Map();     // proposal id -> the read in flight
  const doing = new Map();       // proposal id -> "placing" | "reviewing" | "dismissing"
  const notes = new Map();       // proposal id -> [a line the card says under it, is it a refusal]
  const timers = new Map();
  let redraw = () => {};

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
  const svg = (paths) => {
    const ns = "http://www.w3.org/2000/svg", icon = document.createElementNS(ns, "svg");
    for (const [key, value] of Object.entries({ viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", "stroke-width": "1.7",
      "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true" })) icon.setAttribute(key, value);
    for (const d of paths) { const path = document.createElementNS(ns, "path"); path.setAttribute("d", d); icon.append(path); }
    return icon;
  };

  /* ----- the order in words and figures, as the ticket says them ----- */
  // A size as the ticket's box shows it; a price at every place the broker declares (app.js acdPxLine).
  const figure = (v) => { const n = Number(v); return Number.isFinite(n) ? String(Number(n.toFixed(10))) : "–"; };
  const price = (p, v) => v === null || v === undefined || v === "" ? "–"
    : Number.isInteger(p.digits) && p.digits >= 0 && p.digits <= 12 ? Number(v).toFixed(p.digits) : figure(v);
  const size = (p) => `${figure(p.qty)} ${p.unit || "unit"}${Number(p.qty) === 1 ? "" : "s"}`;
  const kind = (p) => p.type === "market" ? "Market" : `${p.type === "limit" ? "Limit" : "Stop"} ${price(p, p.price)}`;
  function summary(p) {
    const bits = [`${p.side} ${size(p)} ${p.symbol} ${p.type === "market" ? "at market" : `${p.type} at ${price(p, p.price)}`}`];
    if (p.stop_loss != null) bits.push(`stop loss ${price(p, p.stop_loss)}`);
    if (p.take_profit != null) bits.push(`take profit ${price(p, p.take_profit)}`);
    return bits.join(", ");
  }
  const clock = (seconds) => { const d = new Date(seconds * 1000); return String(d.getHours()).padStart(2, "0") + ":" + String(d.getMinutes()).padStart(2, "0"); };

  /* ----- the ticket, as app.js keeps it (absent on a page without one: the hosted build, a test's page) ----- */
  const T = {
    ready: () => typeof tpb !== "undefined" && typeof tpxOrder === "function" && typeof tpxPlacePending === "function",
    broker: () => (typeof tpb !== "undefined" && tpb ? tpb.broker : ""),
    busy: () => typeof tpx !== "undefined" && !!(tpx && tpx.placing),
    viaBroker: () => typeof tpbViaConnector === "function" && tpbViaConnector(),
    line: () => (document.getElementById("tpx-msg")?.textContent || "").trim(),
    say: (text) => { if (typeof tpxSetMsg === "function") tpxSetMsg(text, ""); },
  };
  const put = (id, value) => {
    const box = document.getElementById(id);
    if (!box) return;
    box.value = value;
    box.dispatchEvent(new Event("input", { bubbles: true }));       // the ticket repaints its margin from it
  };
  // What the ticket showed before a card's order was put in it (its instrument, size, stop and target), so the
  // ticket is as the person left it once the order has gone, and its own next BUY or SELL carries their values.
  function keepTicket() {
    const value = (id) => document.getElementById(id)?.value ?? null;
    return { broker: T.broker(), symbol: value("tpx-bsym"), qty: value("tpx-qty"), sl: value("tpx-sl"), tp: value("tpx-tp") };
  }
  function restoreTicket(kept) {
    if (!kept || T.broker() !== kept.broker) return;          // the ticket moved to another account meanwhile: leave it
    const list = document.getElementById("tpx-bsym");
    if (kept.symbol != null && list && list.value !== kept.symbol && typeof tpbSearchPick === "function") tpbSearchPick(kept.symbol);
    for (const [id, value] of [["tpx-qty", kept.qty], ["tpx-sl", kept.sl], ["tpx-tp", kept.tp]])
      if (value != null && document.getElementById(id)?.value !== value) put(id, value);
  }
  // The ticket shows this proposal: its instrument picked from the account's own list, its size, stop and target.
  function fill(p) {
    const list = document.getElementById("tpx-bsym");
    if (!list || ![...(list.options || [])].some((o) => o.value === p.symbol)) return `The ticket's account does not list ${p.symbol} just now.`;
    if (list.value !== p.symbol && typeof tpbSearchPick === "function") tpbSearchPick(p.symbol);
    if (list.value !== p.symbol) return `The ticket could not be put on ${p.symbol}.`;
    put("tpx-qty", figure(p.qty));
    put("tpx-sl", p.stop_loss == null ? "" : price(p, p.stop_loss));
    put("tpx-tp", p.take_profit == null ? "" : price(p, p.take_profit));
    return "";
  }
  // The ticket in view: MARKETS opened when it is not on screen, as the assistant's own open_section does.
  function reveal() {
    const panel = document.getElementById("trade-panel");
    if (panel && panel.classList.contains("hidden")) document.getElementById("rail-markets")?.click();
    if (panel && !panel.classList.contains("hidden")) panel.scrollIntoView?.({ block: "nearest" });
    return !!panel && !panel.classList.contains("hidden");
  }

  /* ----- the engine's record ----- */
  const api = (path, body) => Toolbox.api("/api/order-proposals/" + path, body === undefined ? {} : { method: "POST", body });
  function reread(id) {
    if (!reading.has(id)) {
      reading.set(id, api(encodeURIComponent(id)).then((d) => { if (d && d.proposal) known.set(id, d.proposal); }).catch((err) => {
        const had = known.get(id);
        if (had) known.set(id, { ...had, state: "lapsed", why: String(err.message || err) });
      }).finally(() => { redraw(); }));
    }
    return reading.get(id);
  }
  function note(id, text, refusal = false) { if (text) notes.set(id, [text, refusal]); else notes.delete(id); }
  // A refusal that the card's own state already says (lapsed and why, being placed elsewhere, dismissed) is not
  // printed a second time under it.
  function settledSaysIt(id) { if (known.get(id)?.state !== "proposed") { notes.delete(id); redraw(); } }

  // The account under a card and the engine itself are known only to the engine (another LSE key, a sign-out
  // and in, another login under the same broker, the connection made again, the engine restarted). While a card is
  // open, or its order waits staged in the ticket, the engine is asked about it every few seconds: the card lapses in
  // its words the moment it says so, in every window, and Place order waits while the engine does not answer.
  const offline = new Set();     // proposal ids whose last read the engine did not answer
  const checking = new Set();
  async function check(id) {
    if (checking.has(id)) return;
    checking.add(id);
    const before = JSON.stringify([known.get(id), offline.has(id)]);
    try {
      const answer = await fetch("/api/order-proposals/" + encodeURIComponent(id));
      const data = await answer.json().catch(() => null);
      offline.delete(id);
      if (notes.get(id)?.[0] === OFFLINE) notes.delete(id);
      if (answer.ok && data && data.proposal) known.set(id, data.proposal);
      else if (answer.status === 404) {
        const had = known.get(id);
        if (had) known.set(id, { ...had, state: "lapsed", why: (data && data.detail) || "It is no longer in the Terminal's record." });
      }
    } catch { offline.add(id); }
    finally { checking.delete(id); }
    letStagedGo(id);
    if (JSON.stringify([known.get(id), offline.has(id)]) !== before) redraw();
  }
  // A proposal handed to the ticket that has lapsed since (its account changed): its staged order and its line go.
  function letStagedGo(id) {
    const p = known.get(id);
    if (!p || p.state === "reviewed") return;
    const strip = document.getElementById("tpo-staged");
    if (strip && strip.tpoFor?.id === id) unstage();
    if (lineFor === id) { if (T.line().startsWith("From the assistant: ")) T.say(""); lineFor = ""; }
  }
  let lineFor = "";              // the proposal whose words the ticket's line shows (Review in ticket)

  // What the card shows of a proposal now: its record's state, or lapsed when its time is up or the ticket was moved
  // to another account since (the engine refuses those too: this only says so before the press).
  // A proposal the ticket left stays lapsed when the account comes back, as its card said: the engine is told once.
  const lapsing = new Set();
  function shown(p) {
    if (p.state !== "proposed") return { state: p.state, why: p.why || "" };
    if (Date.now() / 1000 >= Number(p.expires)) return { state: "lapsed", why: "It is more than ten minutes old." };
    if (T.ready() && T.broker() && T.broker() !== p.broker) {
      const why = `The ticket is now on another account than ${p.account?.name || p.broker}.`;
      if (!lapsing.has(p.id) && !doing.has(p.id)) {
        lapsing.add(p.id);
        api(encodeURIComponent(p.id) + "/lapse", { why }).then((d) => { if (d && d.proposal) known.set(p.id, d.proposal); }).catch(() => {});
      }
      return { state: "lapsed", why };
    }
    return { state: "proposed", why: "" };
  }
  // A card redrawn when its proposal's ten minutes are up, and, while any is open, when the ticket moves to another
  // account (the Connections screen, a disconnect), so it says it has lapsed before anyone presses it.
  let watching = null, seenBroker = "", beats = 0;
  // The proposals the engine is asked about: each open one, and one handed to the ticket while its order waits there
  const watched = () => [...known.values()].filter((q) => (q.state === "proposed" && Date.now() / 1000 < Number(q.expires))
    || (q.state === "reviewed" && (document.getElementById("tpo-staged")?.tpoFor?.id === q.id
      || (lineFor === q.id && T.line().startsWith("From the assistant: ")))));
  function lapseLater(p) {
    if (p.state !== "proposed" && p.state !== "reviewed") return;
    const ms = Number(p.expires) * 1000 - Date.now();
    if (p.state === "proposed" && !timers.has(p.id) && ms > 0 && ms < 3600000) timers.set(p.id, setTimeout(() => { timers.delete(p.id); redraw(); }, ms + 250));
    if (watching || !watched().length) return;
    seenBroker = T.broker();
    watching = setInterval(() => {
      const open = watched();
      if (!open.length) { clearInterval(watching); watching = null; return; }
      if (T.broker() !== seenBroker) { seenBroker = T.broker(); redraw(); }
      if (++beats % 2 === 0) for (const q of open) if (!doing.has(q.id)) check(q.id);     // every 4 s
    }, 2000);
  }

  /* ----- what the buttons do ----- */
  // Only the person's own press on a card still open, on the ticket's account, while the ticket is free.
  function blocked(p) {
    if (offline.has(p.id)) return OFFLINE;
    if (!T.ready()) return "The ticket is not open in this window, so nothing can be placed from here.";
    if (!T.viaBroker()) return "The ticket is not on a connected account, so nothing can be placed from here.";
    if (T.busy()) return "The ticket is placing another order. Press again when it has finished.";
    return "";
  }
  const same = (a, b) => ["id", "broker", "symbol", "side", "qty", "type", "price", "stop_loss", "take_profit"]
    .every((k) => (a[k] ?? null) === (b[k] ?? null));

  // What became of it, from what the ticket's road answered: [state, the card's words].
  function outcome(p, out) {
    if (!out || !out.sent) return ["proposed", "Not sent" + (T.line() ? ": " + T.line().replace(/\.?$/, ".") : ".")];
    if (out.held) return ["unknown", "Sent, but the broker's answer was lost. Check Positions and Orders in the dock before placing it again."];
    if (out.ok === false) return ["failed", String(out.text || "The broker refused it.").replace(/\.?$/, ".")];
    const status = String(out.status || "").toLowerCase();
    if (status === "filled") {
      const at = out.fill && out.fill.price != null ? price(p, out.fill.price) : "";
      return ["placed", p.type === "market" ? (at ? `Filled at ${at}.` : "Filled.") : "Filled at once: the price was already there."];
    }
    if (p.type !== "market") return ["placed", `Working at ${price(p, p.price)}: it is in the dock's Orders.`];
    return ["placed", `The broker took it (${status || "accepted"}); the fill is not in yet. See Positions in the dock.`];
  }

  async function place(p, ev) {
    // A made-up click (element.click(), dispatchEvent) is not the person's press: it places nothing.
    if (!ev || ev.isTrusted !== true) { note(p.id, "Only your own press on Place order places an order.", true); redraw(); return; }
    if (ev.detail > 1 || doing.has(p.id)) return;          // the second click of a double click is not a second order
    const why = blocked(p);
    if (why) { note(p.id, why, true); redraw(); return; }
    doing.set(p.id, "placing"); note(p.id, ""); redraw();
    let rec;
    try {
      rec = (await api(encodeURIComponent(p.id) + "/claim", { broker: T.broker() })).proposal;
    } catch (err) {
      doing.delete(p.id); note(p.id, String(err.message || err), true);
      reading.delete(p.id); await reread(p.id);
      settledSaysIt(p.id);
      return;
    }
    known.set(p.id, rec);
    let state, said;
    const kept = keepTicket();
    // The engine's record is what is placed, and it is what the card showed.
    const wrong = !same(rec, p) ? "The proposal is not the one this card shows. Nothing was sent."
      : T.broker() !== rec.broker ? `The ticket is now on another account than ${rec.account?.name || rec.broker}. Nothing was sent.`
      : fill(rec);
    if (wrong) [state, said] = ["proposed", wrong.replace(/\.?$/, ".")];
    else {
      let out;
      // The order carries its proposal; the engine sends it only on the account the card was made for
      if (typeof tpx !== "undefined" && tpx) tpx.proposal = rec.id;
      try {
        out = rec.type === "market" ? await tpxOrder(rec.side)
          : await tpxPlacePending(rec.side, rec.type, rec.price, rec.qty, undefined, undefined, { sl: rec.stop_loss, tp: rec.take_profit });
      } catch (err) {
        out = { sent: true, held: true };                    // the road failed part way: not known is the careful answer
      } finally {
        if (typeof tpx !== "undefined" && tpx) tpx.proposal = "";
      }
      [state, said] = outcome(rec, out);
    }
    restoreTicket(kept);                                     // The ticket as the person left it
    try { known.set(p.id, (await api(encodeURIComponent(p.id) + "/settle", { state, said })).proposal); }
    catch (err) { known.set(p.id, { ...rec, state, said }); reading.delete(p.id); await reread(p.id); }
    doing.delete(p.id);
    if (state === "proposed" && known.get(p.id)?.state === "proposed") note(p.id, said, true);
    redraw();
  }

  async function review(p) {
    if (doing.has(p.id)) return;
    if (!T.ready()) { note(p.id, "The ticket is not open in this window.", true); redraw(); return; }
    doing.set(p.id, "reviewing"); note(p.id, ""); redraw();
    let rec;
    try { rec = (await api(encodeURIComponent(p.id) + "/review", { broker: T.broker() })).proposal; }
    catch (err) { doing.delete(p.id); note(p.id, String(err.message || err), true); reading.delete(p.id); await reread(p.id); settledSaysIt(p.id); return; }
    known.set(p.id, rec);
    doing.delete(p.id);
    const seen = reveal(), wrong = fill(rec);
    if (wrong) note(p.id, wrong, true);
    else {
      if (rec.type === "market") { unstage(); T.say(`From the assistant: ${summary(rec)}. Press ${rec.side.toUpperCase()} to place it.`); }
      else { stage(rec); T.say(`From the assistant: ${summary(rec)}. Place it with Place ${rec.side} ${rec.type}; BUY and SELL trade at market.`); }
      lineFor = rec.id; lapseLater(rec);          // Watched while it waits in the ticket
      if (!seen) note(p.id, "The ticket is on MARKETS > PRICE & CHARTS: it is filled in there.");
      (rec.type === "market" ? document.getElementById("tpx-qty") : document.getElementById("tpo-price"))?.focus?.();
    }
    redraw();
  }

  async function dismiss(p) {
    if (doing.has(p.id)) return;
    doing.set(p.id, "dismissing"); redraw();
    try { known.set(p.id, (await api(encodeURIComponent(p.id) + "/dismiss", {})).proposal); }
    catch (err) { note(p.id, String(err.message || err), true); reading.delete(p.id); await reread(p.id); }
    doing.delete(p.id);
    redraw();
  }
  const again = (p) => Toolbox.ask(`Propose again: ${summary(p)}.`);

  /* ----- a limit or stop handed to the ticket: its own line under the size, with its price and its own Place ----- */
  function unstage() { document.getElementById("tpo-staged")?.remove(); }
  function stage(p) {
    unstage();
    const row = document.getElementById("tpx-qtyrow");
    if (!row || !row.parentNode) return;
    const what = `${p.side} ${p.type}`;
    const box = el("input", { id: "tpo-price", type: "number", step: "any", "aria-label": `${p.type === "limit" ? "Limit" : "Stop"} price` });
    box.value = price(p, p.price);
    const go = el("button", { type: "button", class: "tpo-staged-place", text: `Place ${what}`,
      onclick: (ev) => placeStaged(p, ev, box, go) });
    const strip = el("div", { id: "tpo-staged", class: "tpo-staged", role: "group", "aria-label": "Order from the assistant",
      onkeydown: (ev) => { if (ev.key === "Escape") { ev.stopPropagation(); unstage(); T.say(""); } } },
      el("span", { class: "tpo-staged-kind " + p.side, text: what.toUpperCase() }),
      el("span", { class: "tpo-staged-at", text: "at" }), box, go,
      el("button", { type: "button", class: "tpo-staged-clear", "aria-label": "Clear the order from the assistant", title: "Clear",
        onclick: () => { unstage(); T.say(""); } }, svg(["M6 6l12 12", "M18 6 6 18"])));
    strip.tpoFor = { id: p.id, broker: p.broker, symbol: p.symbol };
    row.after(strip);
  }
  // The ticket's own resting-order road, with what the ticket shows now: the person may have changed any of it.
  async function placeStaged(p, ev, box, go) {
    if (!ev || ev.isTrusted !== true || ev.detail > 1) return;
    const list = document.getElementById("tpx-bsym");
    if (T.broker() !== p.broker || !list || list.value !== p.symbol) {
      T.say(`This order was for ${p.symbol} on ${p.account?.name || p.broker}; the ticket is on something else now. Ask for it again.`);
      unstage(); return;
    }
    const num = (id) => { const v = parseFloat(document.getElementById(id)?.value); return v > 0 ? v : null; };
    const at = parseFloat(box.value), qty = num("tpx-qty");
    go.disabled = true;
    // The staged order carries its proposal too: the engine sends it only on the account it was proposed on
    if (typeof tpx !== "undefined" && tpx) tpx.proposal = p.id;
    let out;
    try { out = await tpxPlacePending(p.side, p.type, at, qty, undefined, undefined, { sl: num("tpx-sl"), tp: num("tpx-tp") }); }
    finally { if (typeof tpx !== "undefined" && tpx) tpx.proposal = ""; }
    go.disabled = false;
    if (out && out.sent && out.ok) { unstage(); lineFor = ""; }
    else if (out && out.sent) await check(p.id);           // refused for its account: the strip goes with the proposal
  }

  /* ----- the card ----- */
  function idOf(card) {
    const r = card.result;
    if (r && typeof r === "object" && r.proposal && typeof r.proposal.id === "string") {
      if (!known.has(r.proposal.id)) { known.set(r.proposal.id, { ...r.proposal, state: "reading" }); reread(r.proposal.id); }
      return r.proposal.id;
    }
    const told = card.id ? byCall.get(card.id) : null;
    return typeof told === "string" ? told : "";
  }
  function refusalOf(card) {
    const told = card.id ? byCall.get(card.id) : null;
    if (told && typeof told === "object") return told.refused;
    if (card.status === "running" || card.result === null || card.result === undefined) return "";
    const r = card.result;
    if (typeof r === "string") return r;
    return String(r.error || r.detail || r.said || card.text || "");
  }
  const OFFLINE = "The Terminal's engine is not answering, so nothing can be placed from this card. It is checked again when the engine is back.";
  const actionsOf = (p, view) => {
    const busy = doing.get(p.id) || (offline.has(p.id) ? "offline" : "");
    if (view.state === "proposed") {
      const b = (label, run, opts) => { const x = Toolbox.ui.button(label, run, opts); x.disabled = !!busy; return x; };
      return el("div", { class: "tpo-acts" },
        b(busy === "placing" ? "Placing…" : "Place order", (e) => place(p, e), { primary: true, title: `Place this order on ${p.account?.name || p.broker} now` }),
        b("Review in ticket", () => review(p), { title: "Fill in the ticket with this order, to change it there" }),
        b("Dismiss", () => dismiss(p), { title: "Close this proposal" }),
        el("span", { class: "tpo-until", text: `Open until ${clock(p.expires)}` }));
    }
    if (view.state === "lapsed" || view.state === "failed")
      return el("div", { class: "tpo-acts" }, Toolbox.ui.button("Propose again", () => again(p), { title: "Put this order in the chat box, to ask for it again" }));
    return null;
  };
  const SAID = {
    placing: (p) => doing.has(p.id) ? "Placing…" : "Being placed from another window.",
    placed: (p) => "Placed. " + (p.said || ""),
    failed: (p) => "Not placed: " + (p.said || "the broker refused it."),
    unknown: (p) => p.said || "Sent, but its answer was lost. Check Positions and Orders in the dock.",
    reviewed: () => "Moved to the ticket. Place it from there.",
    dismissed: () => "Dismissed.",
    lapsed: (p, view) => "Lapsed: " + (view.why || "it can no longer be placed.").replace(/^It /, "it ").replace(/^The /, "the "),
    reading: () => "Reading…",
  };
  function ticketCard(p) {
    const view = shown(p);
    lapseLater(p);
    const live = !!p.account?.live, words = SAID[view.state]?.(p, view) || "";
    const [extra, refusal] = offline.has(p.id) && view.state === "proposed" ? [OFFLINE, true] : notes.get(p.id) || ["", false];
    const card = el("section", { class: `tpo ${p.side} ${view.state}` + (live ? " live" : ""), "aria-label": `Order proposal: ${summary(p)}` },
      el("div", { class: "tpo-head" },
        el("span", { class: "tpo-side", text: String(p.side).toUpperCase() }),
        el("span", { class: "tpo-size", text: size(p) }),
        el("span", { class: "tpo-sym", text: p.symbol }),
        p.name ? el("span", { class: "tpo-name", text: p.name }) : null),
      el("dl", { class: "tpo-terms" },
        el("div", {}, el("dt", { text: "Order" }), el("dd", { text: kind(p) })),
        el("div", {}, el("dt", { text: "Stop loss" }), el("dd", { text: price(p, p.stop_loss) })),
        el("div", {}, el("dt", { text: "Take profit" }), el("dd", { text: price(p, p.take_profit) }))),
      el("div", { class: "tpo-acct" },
        el("span", { class: "tpo-acct-name", text: p.account?.name || p.broker }),
        el("span", { class: "tpo-acct-mode", text: live ? "LIVE" : "DEMO" })),
      live ? el("p", { class: "tpo-live", text: "LIVE account: placed, this is a real order with real money." }) : null,
      p.reason ? el("p", { class: "tpo-why", text: "Why: " + p.reason }) : null,
      words ? el("p", { class: "tpo-said", role: "status", text: words }) : null,
      actionsOf(p, view),
      extra ? el("p", { class: "tpo-note" + (refusal ? " refused" : ""), role: refusal ? "alert" : "status", text: extra }) : null);
    return card;
  }
  // The order as the call asked for it, before the engine has said anything of it: BUY 2 EUR/USD.
  const asked = (card) => {
    const a = card.args || {};
    return [String(a.side || "").toUpperCase(), a.quantity != null ? figure(a.quantity) : "", a.symbol || ""].filter(Boolean).join(" ");
  };
  function draw(body, card) {
    redraw = card.redraw || redraw;
    const id = idOf(card);
    if (!id) {
      const no = refusalOf(card), what = asked(card);
      if (card.row) card.row.detail = (no ? "Not proposed: " : "Checking: ") + (what || "an order");
      body.append(no ? el("section", { class: "tpo refused" },
        el("p", { class: "tpo-said", role: "status" }, el("strong", { text: "Not proposed. " }), no))
        : el("section", { class: "tpo checking" }, el("p", { class: "tpo-said", role: "status",
          text: `Checking ${what || "the order"} against the ticket's account…` })));
      return true;
    }
    const p = known.get(id);
    if (card.row && p && p.symbol) card.row.detail = `Proposed: ${String(p.side).toUpperCase()} ${size(p)} ${p.symbol}`;
    const drawn = ticketCard(p);
    body.append(drawn);
    if (p && p.state === "proposed" && !revealed.has(p.id)) {
      revealed.add(p.id);
      setTimeout(() => ToolCards.reveal?.(drawn.closest?.(".air-tc") || drawn), 0);
    }
    return true;
  }

  Toolbox.on("order_proposed", (ev) => {
    const p = ev.proposal;
    if (!p || typeof p.id !== "string") return;
    known.set(p.id, p);
    if (ev.card) byCall.set(String(ev.card), p.id);
    redraw();
  });
  Toolbox.on("order_refused", (ev) => {
    if (ev.card && !byCall.has(String(ev.card))) byCall.set(String(ev.card), { refused: String(ev.detail || "") });
    redraw();
  });
  Toolbox.on("order_proposal", (ev) => {
    const p = ev.proposal;
    if (!p || typeof p.id !== "string" || !known.has(p.id)) return;
    known.set(p.id, p);
    redraw();
  });
  ToolCards.renderer("terminal", "propose_order", draw);
  // The card's head follows its state in the person's words ("Placed: BUY 1 lot EUR/USD at 1.08808",
  // "Dismissed: …", "Lapsed: …"), never a bare "ok"; a refusal says it was not proposed.
  function headOf(card) {
    const id = idOf(card), p = id ? known.get(id) : null;
    if (!p || !p.symbol) {
      const no = refusalOf(card);
      return { title: "Order proposal", detail: no ? "Not proposed: " + (asked(card) || "an order") : card.status === "running" ? "Checking: " + (asked(card) || "an order") : "",
        state: no ? { word: "Not proposed", tone: "" } : undefined };
    }
    const view = shown(p), what = `${String(p.side).toUpperCase()} ${size(p)} ${p.symbol}`;
    const fill = p.state === "placed" ? /(?:Filled at|Working at) (\d[\d,]*(?:\.\d+)?)/.exec(String(p.said || "")) : null;
    const words = { proposed: "Proposed", placed: "Placed", placing: "Placing", failed: "Not placed", unknown: "Sent, answer lost",
      reviewed: "In the ticket", dismissed: "Dismissed", lapsed: "Lapsed", reading: "Reading" }[view.state] || "";
    return { title: "Order proposal", detail: `${words ? words + ": " : ""}${what}${fill ? " at " + fill[1] : ""}`, state: { word: "", tone: "" } };
  }
  ToolCards.title?.("terminal", "propose_order", headOf);
  // a card that waits for the person's press is brought wholly into view once, its buttons above the box to type in
  const revealed = new Set();
  // The ticket's own BUY or SELL right after Review in ticket, on the order the card handed it (its line still
  // says so): that order goes out bound to the proposal's account too (app.js tpbOrder).
  function reviewedFor(body) {
    const p = known.get(lineFor);
    return p && p.state === "reviewed" && T.line().startsWith("From the assistant: ") && body && body.broker === p.broker
      && body.symbol === p.symbol && body.side === p.side ? p.id : "";
  }
  globalThis.ChatOrder = { known, summary, outcome, unstage, reviewedFor };
})();
