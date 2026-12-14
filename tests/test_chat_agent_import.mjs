// A request for data typed into the chat is the agent's to carry out. The page's own functions are lifted out of
// app.js by their source and run with the page's chat-import.js and chat-tool-details.js; the rest is stood in.
import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import vm from "node:vm";
import "../lse_terminal/ui/static/chat-tool-details.js";

const asset = file => readFileSync(new URL("../lse_terminal/ui/static/" + file, import.meta.url), "utf8");
const app = asset("app.js");
// One function of the assistant's panel, from its first line to the brace that ends it.
const cut = (name, indent = "  ") => {
  const from = app.search(new RegExp("\\n" + indent + "(?:async )?function " + name + "\\("));
  assert.ok(from > 0, name + " is where the test expects it");
  return app.slice(from + 1, app.indexOf("\n" + indent + "}\n", from) + indent.length + 2);
};

const HOSTED = "deepseek-v4.1-flash-1017", OWN = "ext-own";
// The importer should recognise a request with typing errors.
const TYPED_REQUEST = "pull data form lodon osntrategic edge and sacve it ti my owkrspace";
const COMPLETE = "Download LSE 1h candles for EUR/USD from 2026-09-04 through 2026-10-04.";

function chat({agent = HOSTED, tools = true, busy = false} = {}) {
  const sessions = {}, sent = [], reviewed = [], input = {value:"", style:{}};
  const context = vm.createContext({
    window: {}, console,
    $: id => id === "air-input" ? input : {classList:{add() {}}, value:""},
    ai: {agent}, state: {hosted:false},
    session: id => sessions[id] ||= {msgs:[], busy},
    pendingImportDrafts: new WeakSet(),
    TerminalModels: {
      managed: id => id === HOSTED, personal: id => id.startsWith("ext-"),
      api: id => id === HOSTED || id.startsWith("ext-"), profile: id => id === OWN ? {tools} : null,
    },
    persistChat() {}, chatRender() {}, runSlash() {},
    ChartRequests: {parse: () => null}, ChatCharts: {previewOnly: () => false, orderMapRequest: () => null},
    chartInventory: () => ({rows:[]}), ChartControls: {parse: () => null}, aiModeById: () => null,
    // what the message becomes: an agent's turn, or the import window's review
    modelSend: (text, stance) => { sent.push(text); },
    reviewChatImport: (who, session, message, automatic, handOff) => { reviewed.push({who, message, automatic, handOff}); },
  });
  vm.runInContext(asset("chat-import.js") + "\nconst ChatImports = window.ChatImports;", context);
  const lifted = vm.runInContext([cut("agentDownloads"), cut("sendChat"), "({agentDownloads, sendChat})"].join("\n"), context);
  return {...lifted, sent, reviewed, input, context, session: () => context.session(context.ai.agent)};
}

test("a mistyped download request goes straight to the agent", async () => {
  const c = chat();
  assert.ok(c.context.window.ChatImports.draft(TYPED_REQUEST), "the page still reads it as a request for data");
  assert.equal(c.context.window.ChatImports.canAutoImport(c.context.window.ChatImports.draft(TYPED_REQUEST)), false);
  c.input.value = TYPED_REQUEST;
  await c.sendChat();
  assert.deepEqual(c.sent, [TYPED_REQUEST]);
  assert.deepEqual(c.reviewed, []);
  assert.deepEqual(c.session().msgs, []);        // nothing was put in the chat by the page: the turn is the agent's
});

test("a request with its instrument and no dates, or its dates and no interval, is the agent's too", async () => {
  for (const words of ["pull EUR/USD data", "download candles for AAPL", "get me gold futures history for the last year",
    "save BTC/USD prices to my workspace", "fetch daily bars for VOD.UK"]) {
    const c = chat();
    await c.sendChat(words);
    assert.deepEqual([c.sent, c.reviewed.length], [[words], 0], words);
  }
});

test("every agent that can download gets the request; only one that cannot is given the window", async () => {
  const c = chat();
  assert.equal(c.agentDownloads(HOSTED), true);
  assert.equal(c.agentDownloads("claude"), true);
  assert.equal(c.agentDownloads("codex"), true);
  assert.equal(c.agentDownloads(OWN), true);
  const off = chat({agent:OWN, tools:false});
  assert.equal(off.agentDownloads(OWN), false);
  await off.sendChat(TYPED_REQUEST);
  assert.deepEqual(off.sent, []);
  assert.equal(off.reviewed.length, 1);
  assert.equal(off.reviewed[0].automatic, false);
  assert.equal(off.reviewed[0].handOff, null);
  assert.deepEqual(off.session().msgs.map(row => row.kind), ["user", "note"]);
  assert.equal(off.session().msgs[1].text, "Review the source, instrument and dates before downloading.");
});

test("a request that says everything is still downloaded at once, with no model", async () => {
  const c = chat();
  await c.sendChat(COMPLETE);
  assert.deepEqual(c.sent, []);
  assert.equal(c.reviewed.length, 1);
  assert.equal(c.reviewed[0].automatic, true);
  assert.equal(c.reviewed[0].message.text, "Checking import availability…");
  assert.equal(typeof c.reviewed[0].handOff, "function");
});

test("a complete request the catalogue refuses is taken back out of the chat and sent to the agent as typed", async () => {
  const c = chat();
  await c.sendChat(COMPLETE);
  assert.equal(c.session().msgs.length, 2);
  assert.equal(c.reviewed[0].handOff(), true);
  await new Promise(resolve => setTimeout(resolve, 0));
  assert.deepEqual(c.sent, [COMPLETE]);            // sent once, not read as a request for the page a second time
  assert.equal(c.reviewed.length, 1);
  assert.deepEqual(c.session().msgs, []);
  assert.equal(c.reviewed[0].handOff(), false);    // it is given once
});

test("the request stays with the window when the agent can no longer take it", async () => {
  const c = chat();
  await c.sendChat(COMPLETE);
  c.context.ai.agent = "claude";                   // the person chose another agent while the catalogue was read
  assert.equal(c.reviewed[0].handOff(), false);
  assert.deepEqual(c.sent, []);
  assert.equal(c.context.session(HOSTED).msgs.length, 2);
  const busy = chat();
  await busy.sendChat(COMPLETE);
  busy.session().busy = true;
  assert.equal(busy.reviewed[0].handOff(), false);
});

test("a question about data, a chart request and a message with a file are not requests for the page", async () => {
  const c = chat();
  for (const words of ["How do I download Level 3 data from Databento?", "Plot candles for AAPL.", "what moved the dollar today?"]) {
    await c.sendChat(words);
  }
  assert.equal(c.sent.length, 3);
  assert.deepEqual(c.reviewed, []);
});

test("the import window hands what it cannot complete to the agent, and keeps a vendor's quote for the person", () => {
  const open = app.slice(app.indexOf("async function openLsbModal("), app.indexOf("async function lsbPickSource("));
  assert.match(open, /if \(automatic && !auto && handOff\?\.\(\)\) return;/);
  assert.match(open, /lsb\.handOff = auto \? handOff : null;/);
  assert.match(open, /else if \(auto && !lsbHandOff\(\)\) \{[\s\S]*?lsbShowModal\(\);/);
  const submit = app.slice(app.indexOf("async function lsbSubmit("), app.indexOf("/* ---------- user indicator editor"));
  assert.match(submit, /if \(automatic && notify === lsb\.notify && e\.status !== 401 && lsbHandOff\(\)\)/);
  // The quoted amount is still the person's own press, in the window.
  const quote = app.slice(app.indexOf("function lsbOfferQuote("), app.indexOf("async function lsbSubmit("));
  assert.match(quote, /if \(automatic\) lsbShowModal\(\);/);
  assert.match(app, /\$\("lsb-approve-cost"\)\.onclick = \(event\) => \{\s*if \(!event\.isTrusted\) return;/);

  const shown = [], lsb = {handOff:null, draft:{}, notify() {}};
  const {lsbHandOff} = vm.runInNewContext(cut("lsbHandOff", "") + "\n({lsbHandOff})", {lsb, lsbInvalidate() { shown.push("invalidated"); }});
  assert.equal(lsbHandOff(), false);
  lsb.handOff = () => false;
  assert.equal(lsbHandOff(), false);
  assert.ok(lsb.draft, "a hand-off that was not taken leaves the window's request as it was");
  lsb.handOff = () => true;
  assert.equal(lsbHandOff(), true);
  assert.deepEqual([lsb.handOff, lsb.draft, lsb.notify, shown], [null, null, null, ["invalidated"]]);
});

test("an LSE-credit turn tells the engine the view first, and a saved dataset is listed at once", () => {
  const send = cut("modelSend");
  assert.ok(send.indexOf("pushWorkspace()") > 0 && send.indexOf("pushWorkspace()") < send.indexOf('fetch("/api/models/chat"'));
  const bus = app.slice(app.indexOf("async function uiEventHandle("), app.indexOf("function setupAiPanel("));
  assert.match(bus, /ev\.type === "library_changed"\) \{[\s\S]*?await refreshLibraryAll\(\);/);
});

test("the download's card says what was asked and what was saved", () => {
  const details = globalThis.ChatToolDetails;
  assert.equal(details.input("import_lse_data", {symbol:"EUR/USD"}), "EUR/USD");
  assert.equal(details.input("import_lse_data", {}), "The chart's instrument");
  assert.equal(details.input("import_lse_data", {action:"search", query:"gold"}), "Search gold");
  assert.equal(details.input("import_lse_data", JSON.stringify({symbol:"AAPL", timeframe:"1d", from:"2026-01-01", to:"2026-06-30"})),
    "AAPL · 1d · 2026-01-01 to 2026-06-30");
  const saved = {dataset_name:"EUR_USD_1H", rows:1560, timeframe:"1h", from:"2026-09-06", to:"2026-12-04", folder:"My Data / LSE", file:"/lib/EUR_USD_1H.csv"};
  assert.deepEqual(details.result("import_lse_data", JSON.stringify({status:"done", job_id:"j1", saved})),
    {saved:{dataset:"EUR_USD_1H", rows:1560, timeframe:"1h", from:"2026-09-06", to:"2026-12-04", folder:"My Data / LSE", file:"/lib/EUR_USD_1H.csv"}, job:"j1"});
  assert.deepEqual(details.result("import_lse_data", {error:"Name the instrument: no chart is open to take it from."}),
    {error:"Name the instrument: no chart is open to take it from."});
  assert.deepEqual(details.result("import_lse_data", {status:"not_downloaded", why:"GOLD is listed more than once.",
    listings:[{dataset:"market:futures", symbol:"GOLD", name:"Gold Futures"}]}),
  {notSaved:"GOLD is listed more than once.", listings:["GOLD · Gold Futures · futures"]});
  assert.deepEqual(details.result("import_lse_data", {status:"exporting", detail:"Reading available data", job_id:"j2"}), {running:"Reading available data", job:"j2"});
  assert.deepEqual(details.result("import_lse_data", {source:"lse", groups:[{group:"Market history", datasets:[{dataset:"market:forex"}]}, {group:"Economic data", datasets:[{dataset:"macro:yield"}]}]}), {offered:2});

  // A card of the live turn and of a reopened chat reads the call and its answer from the turn's transcript.
  const card = {kind:"toolcard", id:"call_a", name:"import_lse_data", status:"ok"};
  const views = details.history([{kind:"user", text:TYPED_REQUEST}, card, {kind:"text", text:"Saved.", done:true, ideMessages:[
    {role:"assistant", content:null, tool_calls:[{id:"call_a", type:"function", function:{name:"import_lse_data", arguments:"{\"symbol\":\"EUR/USD\"}"}}]},
    {role:"tool", tool_call_id:"call_a", content:JSON.stringify({status:"done", saved})},
    {role:"assistant", content:"Saved."}]}]);
  assert.equal(views.get(card).detail, "EUR/USD");
  assert.equal(views.get(card).summary.saved.rows, 1560);
  const lines = [], opened = [];
  const node = (tag, value) => ({tag, textContent:value || "", children:[], set className(name) { this.named = name; },
    appendChild(child) { this.children.push(child); lines.push(child); return child; }});
  globalThis.document = {createElement: tag => node(tag)};
  try {
    assert.equal(details.render(node("div"), card, views.get(card), {openDataset: name => opened.push(name)}), true);
  } finally { delete globalThis.document; }
  assert.equal(lines[0].named, "air-tc-chart");       // the Chart card's box and button
  assert.deepEqual(lines.slice(1).map(line => line.textContent), ["EUR_USD_1H · 1h", "1,560 rows · 2026-09-06 to 2026-12-04", "My Data / LSE", "/lib/EUR_USD_1H.csv", "Open dataset"]);
  assert.ok(app.includes('/(?:^|__)import_lse_data$/.test(m.name) ? "Download" : m.name'));      // its card is named in a word
  // ChatGPT's and Claude's card of the same tool reads the answer the engine handed back.
  const socket = app.slice(app.indexOf('} else if (m.type === "tool_result") {'), app.indexOf('} else if (m.type === "permission") {'));
  assert.ok(socket.includes('ChatToolDetails.result("import_lse_data", card.output)'));
  lines.at(-1).onclick();
  assert.deepEqual(opened, ["EUR_USD_1H"]);
});

// The engine tells the windows of a download as it goes (uiEventHandle hands it to the panel).
function panel(sessions, agent = HOSTED) {
  const from = app.indexOf("  aiPanelDownload = (ev) => {"), to = app.indexOf("  aiPanelRefreshEmpty = () => {", from);
  assert.ok(from > 0 && to > from, "the panel's download bridge is where the test expects it");
  const seen = {rendered:0, kept:[]};
  const context = vm.createContext({ai:{agent, sessions}, ChatToolDetails:globalThis.ChatToolDetails,
    chatRender() { seen.rendered += 1; }, persistChat(who) { seen.kept.push(who); }});
  const tell = vm.runInContext("let aiPanelDownload;\n" + app.slice(from, to) + "\naiPanelDownload", context);
  return {tell, seen};
}
const downloadCard = more => ({kind:"toolcard", id:"c1", name:"import_lse_data", status:"running", detail:"BTC/USD · tick", ...more});

const SAVED = {dataset_name:"BTCUSDT_TICK", instrument:"BTCUSDT", rows:910000, kind:"archive", from:"2026-12-04", to:"2026-12-04",
  folder:"My Data / LSE", file:"/home/x/data/BTCUSDT_TICK.csv"};
const view = value => JSON.parse(JSON.stringify(value));

test("what a running download says of itself is on its card, and what it saved is there the moment it lands", () => {
  const card = downloadCard(), sessions = {[HOSTED]:{msgs:[{kind:"user", text:"pull a day of BTC ticks"}, card]}};
  const p = panel(sessions);
  p.tell({type:"download_progress", job:"j9", detail:"Downloaded 1,200,000 of 4,000,000 bytes"});
  assert.deepEqual([card.job, card.progress], ["j9", "Downloaded 1.2 of 4.0 MB"]);
  assert.equal(p.seen.rendered, 1);
  p.tell({type:"library_changed", job:"j9", symbol:"BTCUSDT_TICK", rows:910000, folder:"LSE", saved:SAVED});
  // The card shows the saved dataset at once and stands open; the agent, still in its turn, says the rest: no note.
  assert.deepEqual(view(card.landed), {saved:{dataset:"BTCUSDT_TICK", rows:910000, timeframe:"", from:"2026-12-04", to:"2026-12-04",
    folder:"My Data / LSE", file:"/home/x/data/BTCUSDT_TICK.csv"}, job:"j9"});
  assert.equal(card.open, true);
  assert.equal(sessions[HOSTED].msgs.length, 2);
  // the head shows it while it runs
  assert.ok(app.includes('status === "running" && m.progress\n            ? [(m.detail || toolView?.detail || "").replace(/ · \\d{4}-\\d{2}-\\d{2} to \\d{4}-\\d{2}-\\d{2}$/, ""), m.progress]'));
  // The bytes are said as a person reads them; anything else the engine says is left as it is.
  const say = globalThis.ChatToolDetails.progress;
  assert.equal(say("Downloaded 7,340,032 of 94,029,072 bytes"), "Downloaded 7 of 94 MB");
  assert.equal(say("Downloaded 40,000 of 512,000 bytes"), "Downloaded 40 of 512 kB");
  assert.equal(say("Checking the downloaded LSE records"), "Checking the downloaded LSE records");
});

test("two downloads asked for in one breath keep to their own cards", () => {
  // An LSE-credit turn's cards carry their call; the engine names the call with what it tells of a download.
  const first = downloadCard({id:"call_a", detail:"EUR/USD"}), second = downloadCard({id:"call_b", detail:"GBP/USD"});
  const sessions = {[HOSTED]:{msgs:[first, second]}};
  const p = panel(sessions);
  p.tell({type:"download_progress", job:"j1", call:"call_a", detail:"Reading available data"});
  assert.deepEqual([first.job, second.job], ["j1", undefined]);      // not the newest running card: its own
  p.tell({type:"library_changed", job:"j1", call:"call_a", symbol:"EUR_USD_1H", rows:1560, saved:{...SAVED, dataset_name:"EUR_USD_1H", rows:1560}});
  p.tell({type:"download_progress", job:"j2", call:"call_b", detail:"Reading available data"});
  assert.equal(first.landed.saved.dataset, "EUR_USD_1H");
  assert.deepEqual([second.job, second.landed], ["j2", undefined]);
});

test("a download that outlasts the agent's wait goes on saying how far it is, and is said in the chat when it lands", () => {
  const card = downloadCard({status:"ok"}), sessions = {[HOSTED]:{msgs:[{kind:"user", text:"pull a day of BTC ticks"}, card, {kind:"text", text:"It is on its way."}]},
    claude:{msgs:[downloadCard({status:"done", job:"other"})]}};
  const p = panel(sessions, "claude");                  // the person has since turned to another agent
  // Progress for a card whose tool has answered is nothing to it, until the engine says the download goes on.
  p.tell({type:"download_progress", job:"j9", call:"c1", detail:"Downloaded 1,000 of 9,000 bytes"});
  assert.equal(card.progress, undefined);
  p.tell({type:"download_progress", job:"j9", call:"c1", still:true, detail:"Downloaded 2,000,000 of 90,000,000 bytes"});
  assert.deepEqual([card.downloading, card.job, card.progress], [true, "j9", "Downloaded 2 of 90 MB"]);
  p.tell({type:"download_progress", job:"j9", detail:"Checking the downloaded LSE records"});
  assert.equal(card.progress, "Checking the downloaded LSE records");
  assert.ok(app.includes('m.downloading && !m.landed ? "running"'));      // and its head says running, not ok

  p.tell({type:"library_changed", job:"j9", symbol:"BTCUSDT_TICK", rows:910000, folder:"LSE", timeframe:"", saved:SAVED});
  assert.deepEqual(view(card.landed.saved), {dataset:"BTCUSDT_TICK", rows:910000, timeframe:"", from:"2026-12-04", to:"2026-12-04",
    folder:"My Data / LSE", file:"/home/x/data/BTCUSDT_TICK.csv"});
  assert.deepEqual([card.open, card.downloading, card.progress], [true, false, ""]);
  assert.deepEqual(view(sessions[HOSTED].msgs.at(-1)), {kind:"note", text:"BTCUSDT_TICK is saved to My Data: 910,000 rows."});
  assert.deepEqual(p.seen.kept, [HOSTED]);
  assert.equal(sessions.claude.msgs.length, 1);          // another agent's card of another download is not touched
  p.tell({type:"library_changed", job:"j9", symbol:"BTCUSDT_TICK", rows:910000, saved:SAVED});      // told twice (two windows): said once
  assert.equal(sessions[HOSTED].msgs.filter(row => row.kind === "note").length, 1);

  // An engine that says no more than the name (an older one) still gets its card and its note.
  const bare = downloadCard({status:"ok", job:"j11", downloading:true}), older = {[HOSTED]:{msgs:[bare]}};
  panel(older).tell({type:"library_changed", job:"j11", symbol:"GOLD_1D", rows:252, folder:"LSE", timeframe:"1d"});
  assert.deepEqual(view(bare.landed), {saved:{dataset:"GOLD_1D", rows:252, timeframe:"1d", from:"", to:"", folder:"My Data / LSE", file:""}});
  // A card whose own answer has already said what was saved hears nothing more: the landing is not said twice
  // (the engine's word and the tool's answer reach the chat by two roads, in either order; seen with ChatGPT 2026-12-05).
  const told = downloadCard({status:"done", job:"j12", open:true, toolSummary:{saved:{dataset:"EUR_USD_1H"}, job:"j12"}}), own = {codex:{msgs:[told]}};
  const quiet = panel(own, "codex");
  quiet.tell({type:"library_changed", job:"j12", symbol:"EUR_USD_1H", rows:1560, folder:"LSE", saved:{...SAVED, dataset_name:"EUR_USD_1H"}});
  assert.deepEqual([told.landed, own.codex.msgs.length, quiet.seen.kept.length], [undefined, 1, 0]);
  const bus = app.slice(app.indexOf("async function uiEventHandle("), app.indexOf("function setupAiPanel("));
  assert.ok(bus.indexOf("aiPanelDownload(ev);\n    await refreshLibraryAll();") > 0);      // the card first, then the list

  const failed = downloadCard({status:"ok", job:"j10", downloading:true}), again = {[HOSTED]:{msgs:[failed]}};
  panel(again).tell({type:"download_failed", job:"j10", text:"The LSE request or download allowance was reached."});
  assert.equal(again[HOSTED].msgs.at(-1).text, "The download did not finish: The LSE request or download allowance was reached.");
  assert.deepEqual(view(failed.landed), {error:"The LSE request or download allowance was reached."});
  assert.equal(failed.downloading, false);

  // The card draws what landed in place of "still downloading".
  const lines = [], node = (tag, value) => ({tag, textContent:value || "", children:[], set className(name) { this.named = name; },
    appendChild(child) { lines.push(child); return child; }});
  globalThis.document = {createElement: tag => node(tag)};
  try {
    globalThis.ChatToolDetails.render(node("div"), card, {summary:card.landed}, {openDataset() {}});
    assert.deepEqual(lines.slice(1).map(line => line.textContent), ["BTCUSDT_TICK", "910,000 rows · 2026-12-04 to 2026-12-04", "My Data / LSE", "/home/x/data/BTCUSDT_TICK.csv", "Open dataset"]);
    // While it goes on the card says so; read again in a later run of the Terminal, it says how it stood.
    for (const [row, words] of [[{downloading:true, progress:"Downloaded 2 of 90 MB"}, "Still downloading: Downloaded 2 of 90 MB. It will be said here when it lands."],
                                [{}, "It was still downloading when the assistant answered. Look for it under DATA."]]) {
      lines.length = 0;
      globalThis.ChatToolDetails.render(node("div"), {...downloadCard({status:"ok"}), ...row}, {summary:{running:"Reading available data", job:"j9"}}, {});
      assert.equal(lines.at(-1).textContent, words);
    }
  } finally { delete globalThis.document; }
  assert.ok(app.includes("const toolView = m.landed ? {...(toolHistory.get(m) || {}), summary: m.landed} : toolHistory.get(m);"));
  // What is kept of a chat does not say a download is still going: that is this run's knowledge.
  const keep = cut("persistChat");
  assert.match(keep, /m\.kind === "toolcard" && \(m\.downloading \|\| m\.progress\) \? \{\.\.\.m, downloading:false, progress:""\} : m/);
});

test("a saved download stands open in the chat, as a file the assistant wrote does; a search stays folded", () => {
  const send = cut("modelSend");
  assert.match(send, /if \(told\?\.saved && row\.name === "import_lse_data"\) row\.open = true;/);
  const socket = app.slice(app.indexOf('} else if (m.type === "tool_result") {'), app.indexOf('} else if (m.type === "permission") {'));
  assert.match(socket, /if \(summary\?\.saved\) card\.open = true;/);
  const bus = app.slice(app.indexOf("async function uiEventHandle("), app.indexOf("function setupAiPanel("));
  assert.match(bus, /ev\.type === "download_progress" \|\| ev\.type === "download_failed"/);
});

test("every turn says the weekday, the day and the hour, so that last week and next Monday are not guessed", () => {
  const from = app.indexOf("\nfunction aiNowLine(");
  assert.ok(from > 0);
  const aiNowLine = vm.runInNewContext(app.slice(from + 1, app.indexOf("\n}\n", from) + 3) + "\naiNowLine");
  assert.equal(aiNowLine(new Date("2026-12-05T12:58:30Z")), "Saturday 2026-12-05, 12:58 UTC");
  assert.equal(aiNowLine(new Date("2026-12-06T23:59:59Z")), "Sunday 2026-12-06, 23:59 UTC");
  assert.equal(aiNowLine(new Date("2027-01-01T00:00:00Z")), "Friday 2027-01-01, 00:00 UTC");
  // the hosted models read it at the head of the screen's context; a personal connection beside its chart line
  const context = app.slice(app.indexOf("\nfunction aiContext() {"), app.indexOf("\n}\n", app.indexOf("\nfunction aiContext() {")));
  assert.ok(context.indexOf("`- Now: ${aiNowLine()}\\n`") > 0 && context.indexOf("- Now:") < context.indexOf("- Page open right now"));
  const send = app.slice(app.indexOf("async function modelSend("), app.indexOf("async function pollStrategy("));
  assert.match(send, /\(user\.chartIntent \? "" : " Now: " \+ aiNowLine\(\) \+ "\."\)/);
});
