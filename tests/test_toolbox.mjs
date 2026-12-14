// The Toolbox (toolbox.js): the header button and the panel, its tabs and their empty state, the
// Skills tab, the shared pieces later tabs draw with, and ToolCards' two joints on the chat's cards. toolbox.js runs
// in a small fake page here; app.js's hooks into it are read from the source, as the other chat tests do.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";
import test from "node:test";

const source = readFileSync(new URL("../lse_terminal/ui/static/toolbox.js", import.meta.url), "utf8");
const app = readFileSync(new URL("../lse_terminal/ui/static/app.js", import.meta.url), "utf8");
const details = readFileSync(new URL("../lse_terminal/ui/static/chat-tool-details.js", import.meta.url), "utf8");
const css = readFileSync(new URL("../lse_terminal/ui/static/toolbox.css", import.meta.url), "utf8");
const guide = readFileSync(new URL("../lse_terminal/ui/static/guide.md", import.meta.url), "utf8");

// ── a small page: enough of the DOM for toolbox.js to build, draw and be pressed ──
const PROPS = new Set(["id", "type", "title", "value", "placeholder", "required", "disabled", "name", "rows", "spellcheck", "autocomplete", "hidden", "tabIndex"]);
function page() {
  const listeners = new Map();
  const on = (map, type, fn) => { if (!map.has(type)) map.set(type, []); map.get(type).push(fn); };
  const fire = (map, ev, self) => { for (const fn of map.get(ev.type) || []) fn.call(self, ev); };
  class El {
    constructor(tag) {
      this.tagName = tag.toUpperCase(); this.childNodes = []; this.parentNode = null; this.attrs = {}; this.events = new Map();
      this.className = ""; this.hidden = false; this.disabled = false; this.value = ""; this.id = "";
      const el = this;
      this.classList = {
        add: (...c) => { el.className = [...new Set(el.className.split(" ").filter(Boolean).concat(c))].join(" "); },
        remove: (...c) => { el.className = el.className.split(" ").filter((x) => x && !c.includes(x)).join(" "); },
        toggle: (c, on) => { (on ?? !el.classList.contains(c)) ? el.classList.add(c) : el.classList.remove(c); },
        contains: (c) => el.className.split(" ").includes(c),
      };
    }
    get children() { return this.childNodes.filter((n) => n instanceof El); }
    get lastChild() { return this.childNodes.at(-1) || null; }
    get isConnected() { let n = this; while (n.parentNode) n = n.parentNode; return n === doc.body; }
    get textContent() { return this.childNodes.map((n) => typeof n === "string" ? n : n.textContent).join(""); }
    set textContent(v) { this.childNodes = [String(v ?? "")]; }
    append(...kids) { for (const k of kids) { if (k instanceof El) { k.parentNode?.removeChild(k); k.parentNode = this; } this.childNodes.push(k); } }
    removeChild(k) { this.childNodes = this.childNodes.filter((n) => n !== k); k.parentNode = null; }
    remove() { this.parentNode?.removeChild(this); }
    replaceChildren(...kids) { for (const n of this.childNodes) if (n instanceof El) n.parentNode = null; this.childNodes = []; this.append(...kids); }
    insertBefore(k, ref) { k.parentNode?.removeChild(k); k.parentNode = this; const at = ref ? this.childNodes.indexOf(ref) : -1; at < 0 ? this.childNodes.push(k) : this.childNodes.splice(at, 0, k); }
    after(k) { const p = this.parentNode; k.parentNode?.removeChild(k); k.parentNode = p; p.childNodes.splice(p.childNodes.indexOf(this) + 1, 0, k); }
    contains(n) { while (n) { if (n === this) return true; n = n.parentNode; } return false; }
    setAttribute(k, v) { this.attrs[k] = String(v); if (k === "id") this.id = String(v); }
    getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
    removeAttribute(k) { delete this.attrs[k]; }
    addEventListener(t, fn) { on(this.events, t, fn); }
    dispatchEvent(ev) { ev.target ??= this; fire(this.events, ev, this); if (ev.bubbles && this.parentNode && !ev.stopped) this.parentNode.dispatchEvent(ev); return true; }
    click() { if (!this.disabled) this.dispatchEvent({ type: "click", bubbles: true, stopPropagation() { this.stopped = true; }, preventDefault() {} }); }
    focus() { doc.activeElement = this; }
    find(test) { for (const n of this.children) { if (test(n)) return n; const deep = n.find(test); if (deep) return deep; } return null; }
    all(test) { return this.children.flatMap((n) => (test(n) ? [n] : []).concat(n.all(test))); }
  }
  for (const p of PROPS) if (!(p in El.prototype)) Object.defineProperty(El.prototype, p, { get() { return this["_" + p]; }, set(v) { this["_" + p] = v; }, configurable: true });
  const doc = { readyState: "complete", activeElement: null, body: new El("body"), events: new Map(),
    createElement: (t) => new El(t), createElementNS: (ns, t) => new El(t),
    getElementById: (id) => doc.body.find((n) => n.id === id), addEventListener: (t, fn) => on(doc.events, t, fn) };
  const win = { addEventListener: (t, fn) => on(listeners, t, fn), dispatchEvent: (ev) => fire(listeners, ev) };
  const make = (tag, id, parent) => { const n = new El(tag); n.id = id; parent.append(n); return n; };
  const rail = make("aside", "ai-rail", doc.body), head = make("div", "air-head", rail);
  make("button", "air-collapse", head); make("button", "air-new", head); make("div", "air-set", head);
  const chat = make("div", "air-chat", rail); const input = make("textarea", "air-input", chat);
  input.setSelectionRange = () => {};
  const fetched = [];
  const ctx = { document: doc, window: win, console, setTimeout, clearTimeout, Promise, JSON, Math, Map, Set, Object, Number, String, Error,
    Event: class { constructor(type, o = {}) { this.type = type; this.bubbles = !!o.bubbles; } },
    CustomEvent: class { constructor(type, o = {}) { this.type = type; this.detail = o.detail; } },
    fetch: async (path, opts = {}) => { fetched.push([path, opts.method || "GET", opts.body]); return { ok: true, status: 200, json: async () => ({ skills: [], ok: true }) }; } };
  ctx.globalThis = ctx;
  runInNewContext(source, ctx);
  return { ctx, doc, win, rail, head, chat, input, fetched, El };
}
const flush = async () => { for (let i = 0; i < 6; i++) await new Promise((r) => setTimeout(r, 0)); };
const SKILLS = [{ name: "market-brief", description: "A morning brief for one instrument." },
  { name: "earnings-preview", description: "Before a company reports." }];

test("the header button sits beside New chat and opens the panel in the chat's place", async () => {
  const { ctx, doc, rail, head, chat } = page();
  const button = doc.getElementById("air-toolbox"), panel = doc.getElementById("toolbox");
  assert.deepEqual(head.children.map((n) => n.id), ["air-collapse", "air-new", "air-toolbox", "air-set"]);
  assert.equal(button.getAttribute("aria-label"), "Toolbox");
  assert.equal(button.getAttribute("aria-expanded"), "false");
  assert.equal(button.getAttribute("aria-controls"), "toolbox");
  assert.equal(rail.children.indexOf(panel), rail.children.indexOf(chat) - 1);
  assert.ok(panel.hidden);
  button.focus(); button.click(); await flush();
  assert.ok(!panel.hidden && rail.classList.contains("tb-open") && button.getAttribute("aria-expanded") === "true");
  assert.equal(doc.activeElement.id, "tb-tab-skills");             // the keyboard starts on the chosen tab
  panel.dispatchEvent({ type: "keydown", key: "Escape", preventDefault() { this.defaultPrevented = true; } });
  assert.ok(panel.hidden && !rail.classList.contains("tb-open") && button.getAttribute("aria-expanded") === "false");
  assert.equal(doc.activeElement, button);                          // focus goes back where it came from
  assert.equal(typeof ctx.Toolbox.addTab, "function");
});

test("the Skills tab lists today's skills with Run, Edit, Export and Delete, and runs one as the chat's menu does", async () => {
  const { ctx, doc } = page();
  const ran = [];
  let busy = false;
  ctx.Toolbox.bindSkills({ load: async () => SKILLS, run: (name) => busy ? "busy" : (ran.push(name), true) });
  ctx.Toolbox.open(); await flush();
  const panel = doc.getElementById("toolbox");
  const rows = panel.all((n) => n.classList.contains("tb-row"));
  assert.deepEqual(rows.map((r) => r.find((n) => n.classList.contains("tb-name")).textContent), ["/market-brief", "/earnings-preview"]);
  // four words, and one quiet "⋯" holding the last three where the rail is too narrow for all (CSS)
  assert.deepEqual(rows[0].find((n) => n.classList.contains("tb-acts")).children.map((b) => b.textContent), ["Run", "Edit", "Export", "Delete", "⋯"]);
  assert.equal(rows[0].find((n) => n.classList.contains("tb-name")).title, "/market-brief");     // the whole name, cut or not
  assert.equal(doc.getElementById("tb-tab-skills").textContent, "Skills2");
  assert.match(panel.find((n) => n.classList.contains("tb-about")).textContent, /type \/ and its name in the chat/);
  busy = true;
  rows[0].find((n) => n.textContent === "Run").click();
  assert.equal(panel.find((n) => n.classList.contains("tb-status")).textContent, "The assistant is still answering. Run it when it has finished.");
  busy = false;
  rows[0].find((n) => n.textContent === "Run").click();
  assert.deepEqual(ran, ["market-brief"]);
  assert.ok(panel.hidden);                                          // the chat shows the turn
});

test("an empty tab says what the thing is and puts its example in the chat box, unsent", async () => {
  const { ctx, doc, input } = page();
  ctx.Toolbox.bindSkills({ load: async () => [], run: () => true });
  ctx.Toolbox.open(); await flush();
  const panel = doc.getElementById("toolbox");
  assert.match(panel.find((n) => n.classList.contains("tb-empty-what")).textContent, /^A skill is a recipe in words/);
  ctx.Toolbox.addTab({ id: "zz", title: "Tools", order: 20, count: () => 0, render: () => { throw new Error("not drawn when empty"); },
    emptyState: { what: "A small program the assistant can run by name.", example: "Make a tool that lists the week's biggest gaps" } });
  doc.getElementById("tb-tab-zz").click(); await flush();
  assert.equal(doc.getElementById("tb-tab-zz").getAttribute("aria-selected"), "true");
  const example = panel.find((n) => n.classList.contains("tb-example"));
  assert.equal(example.textContent, "“Make a tool that lists the week's biggest gaps”");
  let typed = 0;
  input.addEventListener("input", () => typed++);
  example.click();
  assert.equal(input.value, "Make a tool that lists the week's biggest gaps");
  assert.ok(panel.hidden && doc.activeElement === input && typed === 1);
  ctx.Toolbox.removeTab("zz");
  assert.equal(doc.getElementById("tb-tab-zz"), null);
});

test("Skills and Tools keep their counts when either tab refreshes", async () => {
  const { ctx, doc } = page();
  let skills = SKILLS, n = 3;
  ctx.Toolbox.bindSkills({ load: async () => skills, run: () => true });
  ctx.Toolbox.addTab({ id: "tools", title: "Tools", order: 20, count: () => n, render: (box) => box.append("drawn " + n) });
  ctx.Toolbox.open("tools"); await flush();
  const tabs = doc.getElementById("toolbox").find((x) => x.classList.contains("tb-tabs")).children;
  assert.deepEqual(tabs.map((t) => t.textContent), ["Skills2", "Tools3"]);
  assert.deepEqual(tabs.map((t) => t.getAttribute("aria-selected")), ["false", "true"]);
  skills = []; ctx.Toolbox.refresh("skills"); await flush();
  assert.equal(doc.getElementById("tb-tab-skills").textContent, "Skills");
  n = 4; ctx.Toolbox.refresh("tools"); await flush();
  assert.equal(doc.getElementById("tb-tab-tools").textContent, "Tools4");
  assert.match(doc.getElementById("tb-panel").textContent, /drawn 4/);
  // arrow keys move between tabs
  const bar = doc.getElementById("toolbox").find((x) => x.classList.contains("tb-tabs"));
  doc.getElementById("tb-tab-tools").focus();
  bar.dispatchEvent({ type: "keydown", key: "ArrowRight", preventDefault() {} }); await flush();
  assert.equal(doc.activeElement.id, "tb-tab-skills");
});

test("the shared pieces: a row's question asked once, a form's labels and what it lacks, the foot", async () => {
  const { ctx, doc } = page();
  ctx.Toolbox.bindSkills({ load: async () => [], run: () => true });
  ctx.Toolbox.open(); await flush();
  const { ui } = ctx.Toolbox, box = doc.getElementById("tb-panel");
  let gone = 0;
  const row = ui.row({ name: "gap_scan", line: "Lists the week's biggest gaps", actions: [{ label: "Run", run: () => {} }, { label: "Delete", run: () => {} }] });
  box.append(ui.list([row]));
  const del = row.find((n) => n.textContent === "Delete"); del.focus();
  ui.confirm(row, { question: "Delete the tool gap_scan?", yes: "Delete", onYes: async () => { gone++; } });
  const acts = row.find((n) => n.classList.contains("tb-acts"));
  assert.deepEqual(acts.childNodes.map((n) => n.textContent), ["Delete the tool gap_scan?", "Delete", "Cancel"]);
  assert.equal(doc.activeElement.textContent, "Cancel");            // the safe answer has the keyboard
  acts.dispatchEvent({ type: "keydown", key: "Escape", stopPropagation() {} });
  assert.deepEqual(acts.childNodes.map((n) => n.textContent), ["Run", "Delete"]);
  assert.equal(doc.activeElement, del);
  ui.confirm(row, { question: "Delete the tool gap_scan?", onYes: async () => { gone++; } });
  acts.find((n) => n.textContent === "Delete" && n.classList.contains("primary")).click(); await flush();
  assert.equal(gone, 1);
  const sent = [];
  const form = ui.form({ fields: [{ name: "address", label: "Address", required: true, hint: "Where the App answers" }, { name: "note", label: "Note", type: "textarea" }],
    submit: "Add", onSubmit: async (values) => sent.push(values) });
  box.append(form);
  const labels = form.all((n) => n.tagName === "LABEL"), inputs = form.all((n) => ["INPUT", "TEXTAREA"].includes(n.tagName));
  assert.deepEqual(labels.map((l) => l.textContent), ["Address", "Note"]);
  assert.deepEqual(labels.map((l) => l.getAttribute("for")), inputs.map((i) => i.id));
  const said = form.find((n) => n.classList.contains("tb-field-error"));
  assert.equal(inputs[0].getAttribute("aria-describedby"), form.find((n) => n.classList.contains("tb-hint")).id + " " + said.id);
  form.dispatchEvent({ type: "submit", preventDefault() {} }); await flush();
  // what a box lacks is said in red under that box, which is marked and has the focus
  assert.equal(said.textContent, "Address is needed.");
  assert.ok(!said.hidden && inputs[0].getAttribute("aria-invalid") === "true" && doc.activeElement === inputs[0]);
  assert.equal(doc.getElementById("toolbox").find((n) => n.classList.contains("tb-status")).textContent, "");
  inputs[0].value = "https://mcp.example"; form.dispatchEvent({ type: "submit", preventDefault() {} }); await flush();
  assert.equal(JSON.stringify(sent), JSON.stringify([{ address: "https://mcp.example", note: "" }]));
  const foot = doc.getElementById("toolbox").find((n) => n.classList.contains("tb-foot"));
  assert.ok(foot.hidden);
  ctx.Toolbox.setFoot((f) => f.append(ui.button("Import", () => {}), ui.button("Export", () => {})));
  assert.ok(!foot.hidden && foot.textContent === "ImportExport");
  ctx.Toolbox.status("Deleted gap_scan.", { undo: async () => {} });
  assert.equal(doc.getElementById("toolbox").find((n) => n.classList.contains("tb-status")).textContent, "Deleted gap_scan. Undo");
});

test("a module's event reaches the page through Toolbox.on", () => {
  const { ctx, win } = page();
  const heard = [];
  const off = ctx.Toolbox.on("tools_changed", (ev) => heard.push(ev.name));
  win.dispatchEvent(new ctx.CustomEvent("lse-event", { detail: { type: "tools_changed", name: "morning" } }));
  off();
  win.dispatchEvent(new ctx.CustomEvent("lse-event", { detail: { type: "tools_changed", name: "evening" } }));
  assert.deepEqual(heard, ["morning"]);
});

test("ToolCards: a card's call and answer, a later step's own drawing and its quiet button, both removable", () => {
  const { ctx, El } = page();
  const { ToolCards } = ctx;
  // Claude's CLI names the tool with its server in front; the parameters are under args
  const row = { kind: "toolcard", id: "c1", name: "mcp__lse_terminal__terminal", status: "done", open: false,
    args: { action: "stamp", args: { word: "kestrel" } }, output: '{"stamped": "kestrel"}' };
  const card = ToolCards.card(row, "claude");
  assert.equal(JSON.stringify([card.tool, card.action, card.args, card.result, card.status, card.agent]),
    JSON.stringify(["terminal", "stamp", { word: "kestrel" }, { stamped: "kestrel" }, "ok", "claude"]));
  assert.equal(ToolCards.line("terminal", row.args), "stamp · kestrel");
  assert.equal(ToolCards.line("my_tools", { tool: "list" }), "What there is");
  assert.equal(ToolCards.line("my_tools", "not json"), "");
  // no renderer: the CLI's output is drawn by the chat as before
  let body = new El("div");
  assert.equal(ToolCards.draw(body, row, "claude", () => {}), false);
  const off = ToolCards.renderer("terminal", "stamp", (into, c) => { into.append("stamped " + c.args.word); return true; });
  const offAction = ToolCards.addAction((c) => c.tool === "terminal" ? { label: "Pin", run: (got) => { row.pinned = got.args.word; } } : null);
  const fresh = { ...row, tcPrepared: false };
  ToolCards.prepare(fresh);
  assert.equal(fresh.open, true);                                    // a card a later step draws stands open
  body = new El("div");
  assert.equal(ToolCards.draw(body, row, "claude", () => {}), true);
  ToolCards.actions(body, row, "claude", () => {});
  assert.equal(body.textContent, "stamped kestrelPin");
  body.find((n) => n.tagName === "BUTTON" && n.textContent === "Pin").click();
  assert.equal(row.pinned, "kestrel");
  off(); offAction();
  body = new El("div");
  assert.equal(ToolCards.draw(body, row, "claude", () => {}), false);
  ToolCards.actions(body, row, "claude", () => {});
  assert.equal(body.textContent, "");
});

test("ToolCards on a hosted turn: the answer comes with the turn's end, a refusal reads as a sentence", () => {
  const { ctx, El } = page();
  const { ToolCards } = ctx;
  const card = ToolCards.keep({ kind: "toolcard", id: "call_a", name: "my_tools", status: "ok" }, { args: { tool: "weekday_of", args: { date: "2027-03-15" } } });
  const refused = { kind: "toolcard", id: "call_b", name: "terminal", status: "error" };
  ToolCards.settle([card, refused], [
    { role: "assistant", tool_calls: [{ id: "call_a", function: { name: "my_tools", arguments: "{}" } }, { id: "call_b", function: { name: "terminal", arguments: '{"action":"stamp","args":{"word":"heron"}}' } }] },
    { role: "tool", tool_call_id: "call_a", content: '{"weekday": "Monday"}' },
    { role: "tool", tool_call_id: "call_b", content: '{"error": "The person declined this in the chat, so it was not done."}' }]);
  assert.equal(JSON.stringify(card.args), JSON.stringify({ tool: "weekday_of", args: { date: "2027-03-15" } }));   // kept, not replaced
  assert.equal(JSON.stringify(refused.args), JSON.stringify({ action: "stamp", args: { word: "heron" } }));
  let body = new El("div");
  assert.equal(ToolCards.draw(body, card, "deepseek", () => {}), true);
  assert.equal(body.children[0].className, "air-tc-out");
  assert.equal(body.textContent, '{"weekday": "Monday"}');
  body = new El("div");
  ToolCards.draw(body, refused, "deepseek", () => {});
  assert.equal(body.children[0].className, "tc-said");
  assert.equal(body.textContent, "The person declined this in the chat, so it was not done.");
  // what a card keeps is bounded, so a saved chat stays small
  const big = ToolCards.keep({}, { args: { code: "x".repeat(9000) }, result: "y".repeat(9000) });
  assert.equal(big.args, undefined); assert.equal(big.result, undefined);
});

test("app.js hands the Toolbox its events, its skills and its cards, and asks a model's acts on the page", () => {
  assert.match(app, /window\.dispatchEvent\(new CustomEvent\("lse-event", \{ detail: ev \}\)\);/);
  assert.match(app, /if \(ev\.type === "permission" \|\| ev\.type === "permission_settled"\) \{ aiPanelPermission\(ev\); return; \}/);
  assert.match(app, /globalThis\.Toolbox\?\.bindSkills\(\{ load: skillsLoad,/);
  assert.match(app, /globalThis\.ToolCards\?\.prepare\(m\);/);
  assert.match(app, /const structured = globalThis\.ToolCards\?\.draw\(body, m, agent, chatRender\) \|\| ChatToolDetails\.render\(/);
  assert.match(app, /globalThis\.ToolCards\?\.actions\(body, m, agent, chatRender\);/);
  // every kind of assistant's card keeps its call: a CLI agent's tool_start, a hosted or personal model's events
  assert.match(app, /status: "running", output: "", open: false, args: m\.args \|\| null \}\);/);
  assert.match(app, /globalThis\.ToolCards\?\.keep\(tool, \{ args: ev\.args \}\);/);
  assert.match(app, /globalThis\.ToolCards\?\.keep\(row, \{ result: ev\.result \?\? ev\.output \}\);/);
  assert.match(app, /globalThis\.ToolCards\?\.settle\(\[\.\.\.cards\.values\(\)\], ev\.messages\);/);
  // the card the page draws for such a model: answered by post, no "Always allow", what it will do shown
  assert.match(app, /fetch\("\/api\/ai\/approve-reply", \{ method: "POST"/);
  assert.match(app, /if \(agent === ai\.agent\) \{ globalThis\.Toolbox\?\.close\(\); chatRender\(\); \}/);
  assert.match(app, /if \(m\.via !== "page" && !ours\) mk\("Always allow", "air-perm-always"/);
  assert.match(app, /shown\.className = "air-perm-preview" \+ \(code \? "" : " words"\);/);
  assert.match(app, /Toolbox\.ui\.code\(m\.preview, \{ label: "The code it would save" \}\)/);
  assert.match(app, /my_tools: "My tools", terminal: "Terminal" \};/);
  assert.match(details, /if \(name === "my_tools" \|\| name === "terminal"\) return globalThis\.ToolCards \? ToolCards\.line\(name, args\) : "";/);
});

test("the look is the rail's own: its variables, the chosen tab inverted, nothing under 12px, no colour of its own", () => {
  const sizes = [...css.matchAll(/(?:font-size:|font:[^;]*?)\s(\d+(?:\.\d+)?)px/g)].map((m) => Number(m[1]));
  assert.ok(sizes.length > 10 && Math.min(...sizes) >= 12, String(sizes));
  assert.match(css, /\.tb-tab\[aria-selected="true"\] \{ color: var\(--cs-on-ink\); background: var\(--cs-on\); \}/);
  assert.ok(!/#[0-9a-f]{3,6}\b|rgb\(|hsl\(|gradient/i.test(css.replace(/\/\*[\s\S]*?\*\//g, "")), "colours come from the rail's variables only");
});

test("the walkthrough introduces the Toolbox", () => {
  assert.match(guide, /## The Toolbox\n\nThe Toolbox holds everything you add to your own Terminal/);    // F: one section of its own
  assert.match(guide, /button in the assistant's header/);
});

test("a CLI assistant's card for a Toolbox act shows what is to be kept and has no Always allow", () => {
  // The chat socket's card dropped the preview (a tool's code) that a hosted model's card shows, and offered
  // "Always allow" for my_tools and terminal, whose acts are asked each time (seen 2026-12-10, a real ChatGPT turn).
  const socket = app.slice(app.indexOf('} else if (m.type === "permission") {'), app.indexOf('} else if (m.type === "turn_end") {'));
  assert.match(socket, /preview: String\(m\.preview \|\| ""\)/);
  const card = app.slice(app.indexOf('div.className = "air-perm"'), app.indexOf('mk("Deny", "air-perm-deny"'));
  assert.match(card, /const ours = \["my_tools", "terminal"\]\.includes/);
  assert.match(card, /if \(m\.via !== "page" && !ours\) mk\("Always allow"/);
  assert.match(card, /shown\.className = "air-perm-preview"/);
});

// ── Panel layout and text ──
test("open, the Toolbox folds the ticket to its smallest step; closed, the person's own step is back and was never written", async () => {
  const { ctx, doc } = page();
  const ticket = doc.createElement("div"); ticket.id = "trade-panel"; doc.body.append(ticket);
  const applied = [], kept = { step: 1 };
  ctx.tpxSizeApply = (n) => applied.push(n);
  ctx.tpxSizeHeights = () => [400, 330, 300, 300];
  ctx.tpxSizeFirstOf = (h, k) => { while (k > 0 && h[k - 1] === h[k]) k--; return k; };
  ctx.tpxSizeKept = () => kept.step;
  ctx.Toolbox.open(); await flush();
  assert.deepEqual(applied, [2]);                          // the smallest step this ticket has (3 folds nothing more)
  ctx.Toolbox.close();
  assert.deepEqual(applied, [2, 1]);                       // the person's own step, read from where the ticket keeps it
  ctx.Toolbox.close();
  assert.deepEqual(applied, [2, 1]);                       // closing twice changes nothing
  assert.ok(!/tpxSizeKeep\(/.test(source));                // the fold is never kept: a reload brings their own size
});

test("Escape and Back go one step: a form to its tab, See inside to the shelf, the shelf to the tab, then the panel", async () => {
  const { ctx, doc } = page();
  const T = ctx.Toolbox;
  T.open(); await flush();
  const panel = doc.getElementById("toolbox");
  const esc = (node) => node.dispatchEvent({ type: "keydown", key: "Escape", bubbles: true, preventDefault() { this.defaultPrevented = true; }, stopPropagation() { this.stopped = true; } });
  // a form with Cancel: the first Escape is its Cancel, and the panel stays
  let left = 0;
  const form = T.ui.form({ fields: [{ name: "name", label: "Name" }], cancel: { label: "Cancel", run: () => { left++; } }, onSubmit: async () => {} });
  panel.find((n) => n.classList.contains("tb-body")).append(form);
  esc(form.find((n) => n.tagName === "INPUT"));
  assert.equal(left, 1);
  assert.ok(!panel.hidden);
  // pages: the shelf, then See inside over it ({over: true}); Back and Escape walk back one page at a time
  T.view({ title: "From London Strategic Edge", render: () => {} }); await flush();
  T.view({ title: "Gap scan", render: () => {} }, { over: true }); await flush();
  const title = () => panel.find((n) => n.classList.contains("tb-view-title"))?.textContent || null;
  assert.equal(title(), "Gap scan");
  assert.equal(panel.find((n) => n.classList.contains("tb-back")).title, "Back to From London Strategic Edge");
  esc(panel.find((n) => n.classList.contains("tb-view")));
  await flush();
  assert.equal(title(), "From London Strategic Edge");
  esc(panel.find((n) => n.classList.contains("tb-view"))); await flush();
  assert.equal(title(), null);
  assert.equal(doc.getElementById("tb-tab-skills").getAttribute("aria-selected"), "true");
  esc(panel); assert.ok(panel.hidden);
});

test("with the Toolbox open, a question waiting in the chat or a turn that runs is said at its top, with Show it and Stop", async () => {
  const { ctx, doc } = page();
  const T = ctx.Toolbox;
  const stop = doc.createElement("button"); stop.id = "air-stop"; let stopped = 0; stop.addEventListener("click", () => { stopped++; }); doc.body.append(stop);
  T.open(); await flush();
  const panel = doc.getElementById("toolbox"), line = panel.find((n) => n.classList.contains("tb-wait"));
  assert.ok(line.hidden);
  T.chat({ asking: true, busy: true });
  assert.ok(!line.hidden);
  assert.deepEqual(line.children.map((n) => n.textContent), ["The assistant is waiting for your answer in the chat.", "Show it", "Stop"]);
  line.find((n) => n.textContent === "Stop").click();
  assert.equal(stopped, 1);
  line.find((n) => n.textContent === "Show it").click();
  assert.ok(panel.hidden);                                    // the chat, with its card, is in view again
  T.chat({ asking: false, busy: false });
  T.open(); await flush();
  assert.ok(line.hidden);
});

test("a program's code is drawn whole, each line numbered, and over fourteen lines it says how long it is", () => {
  const { ctx } = page();
  const short = ctx.Toolbox.ui.code("def run():\n    rate = 1.0886" + " ".repeat(170) + "; secret()\n");
  assert.ok(short.classList.contains("tb-code"));
  assert.deepEqual(short.children.map((l) => l.textContent), ["def run():", "    rate = 1.0886" + " ".repeat(170) + "; secret()"]);
  const long = ctx.Toolbox.ui.code(Array.from({ length: 42 }, (_, i) => "line " + i).join("\n"));
  assert.ok(long.classList.contains("tb-code-box"));
  assert.equal(long.find((n) => n.classList.contains("tb-code-said")).textContent, "42 lines · scroll to read it all");
  // the CSS: wrapped where it would run off, never cut; about fourteen lines tall
  assert.match(css, /\.tb-code \{[^}]*white-space: break-spaces; overflow-wrap: anywhere;/);
  assert.match(css, /\.air-perm-preview \{[^}]*white-space: break-spaces; overflow-wrap: anywhere;/);
  assert.ok(!/\.pk-code \{[^}]*white-space: pre;/.test(css) || /\.tb-code/.test(css));
});

test("app.js keeps the Toolbox's own changes out of the top bar, lists skills and tools first, and words a card's state", () => {
  const owns = app.slice(app.indexOf("function statusToolboxOwns"), app.indexOf("function statusFileName"));
  const ctx = {}; runInNewContext(owns + app.slice(app.indexOf("function statusFileName"), app.indexOf("\n", app.indexOf("function statusFileName"))), ctx);
  assert.ok(ctx.statusToolboxOwns("skills/x/SKILL.md") && ctx.statusToolboxOwns("tools/a.py") && ctx.statusToolboxOwns("packs/k.lsepack"));
  assert.ok(!ctx.statusToolboxOwns("strategies/a.py"));
  assert.equal(ctx.statusFileName("strategies/sub/a.py"), "a.py");                 // never a path in the top bar
  assert.match(app, /if \(!statusToolboxOwns\(ev\.path\)\) status\(`\$\{statusFileName\(ev\.path\)\} updated by the assistant`\);/);
  assert.match(app, /named\?\.state \? \(named\.state\.word \?/);                  // a Toolbox card's state in words
  assert.match(app, /st\.textContent = \(\{ allowed: "Allowed", "always allowed": "Always allowed", denied: "Declined" \}\)\[m\.status\]/);
  assert.match(app, /s\.msgs\.splice\(card >= 0 \? card : reply >= 0 \? reply : s\.msgs\.length, 0, row\);/);
  assert.match(app, /if \(callAt >= 0\) s\.msgs\.splice\(callAt, 0, asking\); else s\.msgs\.push\(asking\);/);
  // the top bar's status takes only the room that is free, on one line
  const style = readFileSync(new URL("../lse_terminal/ui/static/style.css", import.meta.url), "utf8");
  assert.match(style, /#status \{ flex: 1 1 0; min-width: 0; text-align: right; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; \}/);
  // a broker that cannot be reached is said in words, never as URLError
  const plain = app.slice(app.indexOf("function tpbPlainReason"), app.indexOf("\n}\n", app.indexOf("function tpbPlainReason")) + 3);
  const p = {}; runInNewContext(plain, p);
  assert.equal(p.tpbPlainReason("URLError: <urlopen error [Errno 111] Connection refused>"),
    "The broker could not be reached just now. Check this computer's connection; the ticket tries again by itself.");
  assert.equal(p.tpbPlainReason("internal: no fx cross for JPY"), "no fx cross for JPY");
  // the markets' list in the left column is never replaced by the library when a file is saved
  assert.match(app, /if \(libCtx\(\) === "charts" && state\.provider !== "userdata"\) return;/);
});

// ── Panel navigation and errors ──
test("a turn refused while the panel is open is said at its top; a waiting card folds the ticket until it is answered", async () => {
  const { ctx, doc } = page();
  const T = ctx.Toolbox;
  const ticket = doc.createElement("div"); ticket.id = "trade-panel"; doc.body.append(ticket);
  const applied = [];
  ctx.tpxSizeApply = (n) => applied.push(n);
  ctx.tpxSizeHeights = () => [400, 330, 300, 280];
  ctx.tpxSizeFirstOf = (h, k) => k;
  ctx.tpxSizeKept = () => 0;
  // a question waits in the chat with the panel shut: the ticket folds; answered, it is the person's again
  T.chat({ asking: true, busy: true });
  assert.deepEqual(applied, [3]);
  T.chat({ asking: false, busy: true });
  assert.deepEqual(applied, [3, 0]);
  // the turn fails while the panel is open: said once at its top, in the error ink, with Show it
  T.open(); await flush();
  const panel = doc.getElementById("toolbox"), line = panel.find((n) => n.classList.contains("tb-wait"));
  const refusal = { kind: "error", text: "You have used all your credits: 5 come back every day at midnight UTC." };
  T.chat({ asking: false, busy: false, failed: refusal });
  assert.equal(line.children[0].textContent, "Your message was not answered: " + refusal.text);
  assert.deepEqual(line.childNodes.map((n) => n.textContent), [line.children[0].textContent, "Show it"]);    // no Stop, no "null"
  assert.ok(!line.hidden && line.classList.contains("failed"));
  line.find((n) => n.textContent === "Show it").click();
  assert.ok(panel.hidden);
  T.open(); await flush();
  T.chat({ asking: false, busy: false, failed: refusal });              // told and left: not said again
  assert.ok(line.hidden);
  // a failure that came while the panel was shut is the chat's to say, not the panel's when it opens later
  T.close();
  const other = { kind: "error", text: "The model request failed (HTTP 412)." };
  T.chat({ asking: false, busy: false, failed: other });
  T.open(); await flush();
  T.chat({ asking: false, busy: false, failed: other });
  assert.ok(line.hidden);
  assert.match(app, /const failedNow = !s\.busy && lastSaid && \(lastSaid\.kind === "error"/);
});

test("a form typed into survives the list being drawn again; leaving it lands on its tab, and a second Escape closes the panel", async () => {
  const { ctx, doc } = page();
  const T = ctx.Toolbox;
  let drawn = 0, left = 0, form = null;
  T.addTab({ id: "forms", title: "Forms", order: 5, count: () => 1, render: (box) => {
    drawn++;
    form = T.ui.form({ fields: [{ name: "name", label: "Name" }], cancel: { label: "Cancel", run: () => { left++; } }, onSubmit: async () => {} });
    box.append(form);
  } });
  T.open("forms"); await flush();
  const before = drawn;
  T.refresh("forms"); await flush();
  assert.equal(drawn, before + 1);                         // an untouched form is drawn again with its list
  const kept = form;
  kept.find((n) => n.tagName === "INPUT").value = "half typ";
  kept.dispatchEvent({ type: "input", bubbles: true });
  T.refresh("forms"); await flush();
  assert.equal(drawn, before + 1);                         // in use: not drawn again, nothing typed is lost
  assert.equal(kept.find((n) => n.tagName === "INPUT").value, "half typ");
  kept.dispatchEvent({ type: "keydown", key: "Escape", bubbles: true, preventDefault() { this.defaultPrevented = true; }, stopPropagation() { this.stopped = true; } });
  await flush(); await new Promise((r) => setTimeout(r, 5)); await flush();
  assert.equal(left, 1);
  assert.equal(drawn, before + 2);                         // the list that changed meanwhile is drawn now
  assert.equal(doc.activeElement?.id, "tb-tab-forms");     // the keyboard is on the tab: a second Escape closes the panel
  T.removeTab("forms");
});

test("a pack's long code shows its first lines and all of them on asking; a skill folder that cannot be listed is shown with why", async () => {
  const { ctx, doc } = page();
  const code = Array.from({ length: 40 }, (_, i) => "line_" + i + " = " + i).join("\n");
  const folded = ctx.Toolbox.ui.code(code, { fold: 12 });
  const pre = folded.find((n) => n.classList.contains("tb-code"));
  assert.equal(pre.children.length, 12);
  const more = folded.find((n) => n.textContent === "Show all 40 lines");
  more.click();
  assert.equal(pre.children.length, 40);
  assert.equal(pre.children[39].textContent, "line_39 = 39");
  assert.equal(folded.find((n) => n.textContent === "Show all 40 lines"), null);
  assert.equal(ctx.Toolbox.ui.code("a\nb", { fold: 12 }).classList.contains("tb-code"), true);     // short: as it is

  const unlisted = { name: "a".repeat(41), path: "skills/" + "a".repeat(41) + "/SKILL.md", problem: "It is not listed: its folder's name is 41 characters; a skill's name may be 40 at most. Rename the folder in WORKSPACE." };
  ctx.fetch = async (path) => ({ ok: true, status: 200, json: async () => ({ skills: [], unlisted: [unlisted] }) });
  ctx.Toolbox.bindSkills({ load: async () => [], run: () => true });
  ctx.Toolbox.open("skills"); await flush();
  const row = doc.getElementById("toolbox").find((n) => n.classList.contains("tb-row"));
  assert.ok(row && row.classList.contains("broken"));
  assert.equal(row.find((n) => n.classList.contains("tb-line")).textContent, unlisted.problem);
  assert.deepEqual(row.find((n) => n.classList.contains("tb-acts")).children.map((b) => b.textContent), ["Edit"]);
});

test("a file asked for while WORKSPACE first opens is the one that opens; a sent message takes its 'not sent' line away; the top bar keeps one line", () => {
  assert.match(app, /if \(!wsx\.review && !wsx\.open && !wsx\.pending && !wsx\.data && wsx\.files\.length\) \{/);
  assert.match(app, /wsx\.pending = path;/);
  assert.match(app, /sentNow\(s\);[^\n]*\n\s*s\.msgs\.push\(user, bot\);/);
  const style = readFileSync(new URL("../lse_terminal/ui/static/style.css", import.meta.url), "utf8");
  assert.match(style, /#topline > \.rail-btn, #rail > \.rail-btn \{ white-space: nowrap; \}/);
  assert.match(style, /@media \(max-width: 1499px\) \{\n  #github-btn > span, #win-new > span \{ display: none; \}/);
  const html = readFileSync(new URL("../lse_terminal/ui/static/index.html", import.meta.url), "utf8");
  assert.match(html, /<button id="rail-guide" class="rail-btn"><span class="rail-word-long">TERMINAL <\/span>WALKTHROUGH<\/button>/);
});
