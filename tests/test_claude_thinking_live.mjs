// Reasoning streams as it arrives. Resizing the assistant rail preserves the chosen width.
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {test} from "node:test";
import {runInNewContext} from "node:vm";

const app = readFileSync(new URL("../lse_terminal/ui/static/app.js", import.meta.url), "utf8");
const css = readFileSync(new URL("../lse_terminal/ui/static/style.css", import.meta.url), "utf8");
const start = app.indexOf("  function endLiveThought(s) {");
const end = app.indexOf("\n  }\n", start) + 4;
const b0 = app.indexOf("function stripBold(text) {");
const stripBold = runInNewContext(app.slice(b0, app.indexOf("\n}\n", b0) + 3) + "\nstripBold", {String});
const endLiveThought = runInNewContext(app.slice(start, end) + "\nendLiveThought", {Date, Math, stripBold});

test("a live thought folds with its seconds and its first line, and an empty one goes", () => {
  const thought = {kind: "thought", text: "**Checking 1001**\nit is 7 x 11 x 13", started: Date.now() - 4200,
                   done: false, live: true};
  const s = {msgs: [{kind: "user", text: "q"}, thought]};
  endLiveThought(s);
  assert.equal(thought.done, true);
  assert.equal(thought.live, false);
  assert.equal(thought.seconds, 4);
  assert.equal(thought.title, "Checking 1001");
  const empty = {msgs: [{kind: "thought", text: "  ", started: Date.now(), done: false, live: true}]};
  endLiveThought(empty);
  assert.equal(empty.msgs.length, 0);
  const none = {msgs: [{kind: "thought", text: "a whole one", done: true}]};
  endLiveThought(none);                                     // a finished thought is left as it is
  assert.equal(none.msgs[0].title, undefined);
});

test("the chat takes streamed thinking into one live block and ends it before words, tools and the turn's end", () => {
  const handler = app.slice(app.indexOf('} else if (m.type === "thinking" && m.stream) {'), app.indexOf('} else if (m.type === "tool") {'));
  assert.ok(handler.includes('last.kind === "thought" && !last.done && last.live'));
  assert.ok(handler.includes('} else if (m.type === "thinking_end") {\n        endLiveThought(s);'));
  assert.ok(handler.includes('} else if (m.type === "text") {\n        endLiveThought(s);'));
  assert.ok(app.includes('} else if (m.type === "tool_start") {\n        endLiveThought(s);'));
  assert.ok(app.includes('} else if (m.type === "turn_end") {\n        endLiveThought(s);'));
});

test("the rail opens at a quarter of the window and keeps a dragged width as a share of it", () => {
  assert.match(css, /#ai-rail \{[^}]*width: clamp\(380px, 24vw, 70vw\); min-width: 320px;/);
  assert.ok(app.includes('rail.style.width = (w / window.innerWidth * 100).toFixed(2) + "vw";'));
  assert.ok(app.includes('localStorage.setItem(RAIL_WIDTH_KEY, rail.style.width);'));
  assert.ok(app.includes('const RAIL_WIDTH_KEY = "lset-air-width.main";'));                // the main window's drag only
  assert.ok(app.includes('if (moved && lseWin.id === "main" && /^\\d{1,2}(\\.\\d+)?vw$/.test(rail.style.width)) try {'));
  // A folded rail stays folded at launch: the kept width is applied only under this exact guard.
  assert.ok(app.includes('if (railWidth && !$("ai-rail").classList.contains("collapsed"))\n    $("ai-rail").style.width = railWidth;'));
  assert.equal(app.split('$("ai-rail").style.width = railWidth').length, 2, "applied in one place only");
  const valid = /^\d{1,2}(\.\d+)?vw$/;
  assert.ok(valid.test("24.50vw") && !valid.test("900px") && !valid.test("expression(1)"));
});

const tStart = app.indexOf("  function endOpenText(s, turn) {");
const endOpenText = runInNewContext(app.slice(tStart, app.indexOf("\n  }\n", tStart) + 4) + "\nendOpenText", {});

test("a streamed reply is finished when a tool card or new thinking follows it, but a chart turn's waits for its end", () => {
  const turn = {kind: "user", text: "q"};
  const reply = {kind: "text", text: "Let me look", done: false};
  const s = {msgs: [{kind: "text", text: "old", done: false}, turn, reply]};
  endOpenText(s, turn);
  assert.equal(reply.done, true);
  assert.equal(s.msgs[0].done, false);                     // nothing before the turn is touched
  const chart = {kind: "user", text: "chart", chartIntent: true};
  const chartReply = {kind: "text", text: "drawing", done: false};
  endOpenText({msgs: [chart, chartReply]}, chart);
  assert.equal(chartReply.done, false);
  const handler = app.slice(app.indexOf('} else if (m.type === "thinking" && m.stream) {'), app.indexOf('} else if (m.type === "tool") {'));
  assert.ok(handler.includes("endOpenText(s, turn);\n          s.msgs.push({ kind: \"thought\""));
  assert.ok(app.includes('} else if (m.type === "tool_start") {\n        endLiveThought(s);\n        endOpenText(s, turn);'));
});

test("a revision's thinking stays out of the transcript, an error or a lost connection folds a live thought", () => {
  const repair = app.slice(app.indexOf("if (repair && repair.ws === ws) {"), app.indexOf("const last = s.msgs[s.msgs.length - 1];"));
  assert.ok(repair.includes('if (m.type === "thinking" || m.type === "thinking_end") return;'));
  assert.ok(app.includes('} else if (m.type === "error") {\n        endLiveThought(s);'));
  assert.ok(app.includes("if (s.ws !== ws) return;\n      endLiveThought(s);"));
  assert.ok(app.includes('for (const m of s.msgs) if (m && m.kind === "thought" && (m.live || !m.done)) {\n      m.live = false; m.done = true;'));
});

test("streamed chunks repaint at most every 60 ms, and a thought's body shows no ** marks", () => {
  assert.ok(app.includes('if (m.stream && (m.type === "text" || m.type === "thinking")) chatRenderSoon();'));
  assert.ok(app.includes("chatRenderTimer = setTimeout(() => { chatRenderTimer = 0; chatRender(); }, 60);"));
  assert.ok(app.includes("stripBold(m.text).trim()"));
});

test("the rail stays a share of the window through a fold, keeps only a real drag, and animates only the fold", () => {
  assert.ok(app.includes("ai.railW = rail.style.width;"));
  const up = app.slice(app.indexOf('window.addEventListener("mouseup", () => {', app.indexOf("let dragging = false, moved = false;")));
  assert.ok(up.slice(0, 700).includes('if (moved && lseWin.id === "main"'));
  assert.match(css, /#ai-rail\.folding \{\s*transition: width/);
  const rule = css.slice(css.indexOf("#ai-rail {"), css.indexOf("#ai-rail.folding {"));
  assert.ok(!/transition:/.test(rule.replace(/\/\*[\s\S]*?\*\//g, "")), "no transition on the rail outside a fold");
  assert.ok(app.includes('rail.classList.add("folding");'));
});

test("every window opens at the main window's kept share, never under 380 px; anything but a share is ignored", () => {
  const k0 = app.indexOf("const RAIL_WIDTH_KEY = ");
  const src = app.slice(k0, app.indexOf("\n}\n", k0) + 3);
  const store = {};
  const kept = runInNewContext(src + "\nrailWidthKept", {localStorage: {getItem: (k) => store[k] ?? null}});
  assert.equal(kept(), "");
  store["lset-air-width.main"] = "30.00vw";
  assert.equal(kept(), "max(380px, 30.00vw)");
  store["lset-air-width.w2"] = "55vw";                                 // a closed window's width never comes back
  assert.equal(kept(), "max(380px, 30.00vw)");
  store["lset-air-width.main"] = "expression(alert(1))";
  assert.equal(kept(), "");
});

test("bold headings lose their marks; formulas and code keep every *", () => {
  assert.equal(stripBold("**Checking the factorization**\nit is 7 x 11 x 13"), "Checking the factorization\nit is 7 x 11 x 13");
  assert.equal(stripBold("Annualised vol = daily_std * 252**0.5; Kelly f = mu / sigma**2."),
               "Annualised vol = daily_std * 252**0.5; Kelly f = mu / sigma**2.");
  assert.equal(stripBold("w_i = 1/sigma_i**2 and f(**kwargs)"), "w_i = 1/sigma_i**2 and f(**kwargs)");
  assert.equal(stripBold("**Bold** and **more**, then (**inner**)."), "Bold and more, then (inner).");
  assert.equal(stripBold("x = n**k** + 1"), "x = n**k** + 1");              // a power, not a heading
  assert.ok(app.includes('notes.textContent = m.said ? m.text.replace(/\\*\\*/g, "").trim() : stripBold(m.text).trim();'));
});

test("a fold keeps the rail's own rule, a reopened chat's unfinished thought reads Thought with its first line", () => {
  assert.ok(app.includes('ai.railW = rail.style.width;'));
  assert.ok(app.includes('rail.style.width = ai.railW !== undefined ? ai.railW : railWidthKept();'));
  assert.ok(app.includes('if (!m.title) m.title = stripBold(String(m.text || "").trim().split("\\n")[0]).trim().slice(0, 140);'));
  assert.ok(app.includes('m.said || !m.done || !(Number(m.seconds) > 0) ? "Thought" : "Thought for "'));
});

test("thinking chunks keep to their message, and an abandoned try's block is taken back", () => {
  const handler = app.slice(app.indexOf('} else if (m.type === "thinking" && m.stream) {'), app.indexOf('} else if (m.type === "thinking_end") {'));
  assert.ok(handler.includes('(last.mid || "") === (m.mid || "")'));
  assert.ok(handler.includes('mid: String(m.mid || "")'));
  assert.ok(handler.includes('} else if (m.type === "thinking_retract") {'));
  assert.ok(handler.includes('s.msgs = s.msgs.filter((x) => !(x.kind === "thought" && x.mid && x.mid === String(m.mid || "")));'));
});
