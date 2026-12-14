// The assistant's chat, run from the page's own source: the level list beside the model (an LSE-credit model, Claude,
// ChatGPT), the reasoning as rows of the chat, and which of a strategy's trades the Chart card marks. The functions are
// lifted out of app.js by their source and run with the page's own model-connections.js, chat-files.js and
// chat-tool-details.js; the rest of the page is stood in.
import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import vm from "node:vm";
import "../lse_terminal/ui/static/chat-tool-details.js";

const asset = file => readFileSync(new URL("../lse_terminal/ui/static/" + file, import.meta.url), "utf8");
const app = asset("app.js");
const between = (start, end) => {
  const from = app.indexOf(start), to = app.indexOf(end, from);
  assert.ok(from > 0 && to > from, start + " is where the test expects it");
  return app.slice(from, to);
};
// One function of the assistant's panel, from its first line to the brace that ends it.
const cut = name => {
  const from = app.search(new RegExp("\\n  (?:async )?function " + name + "\\("));
  assert.ok(from > 0, name + " is where the test expects it");
  return app.slice(from + 1, app.indexOf("\n  }\n", from) + 5);
};
const source = [
  app.match(/^const AIR_EFFORTS = .*;$/m)[0],
  between("const AIR_LEVELS = [", "function billingHint() {"),             // managedLevel, codexLevels, renderLevel
  between("const runTrades = new WeakMap();", "async function toolStudies("),   // tradesFor
  cut("persistChat"), cut("notSent"), app.match(/^  function sentNow\(s\) .*$/m)[0], app.match(/^  const STILL_ANSWERING = .*;$/m)[0], cut("modelSend"),
  "({renderLevel, codexLevels, managedLevel, tradesFor, runTrades, modelSend, TerminalModels, AIR_EFFORTS})",
].join("\n");

const HOSTED = "deepseek-v4.1-flash-1017", OWN = "ext-own";
const plain = value => JSON.parse(JSON.stringify(value));
// A list as the browser keeps one: its value is a row it has, or none.
function list() {
  let value = "";
  const box = {hidden:false, rows:[], said:{}, title:"", onchange:null,
    replaceChildren(...rows) { box.rows = rows; if (!rows.some(row => row.value === value)) value = rows[0]?.value ?? ""; },
    setAttribute(name, words) { box.said[name] = words; },
    get value() { return value; },
    set value(wanted) { value = box.rows.some(row => row.value === wanted) ? wanted : ""; },
    choose(wanted) { box.value = wanted; box.onchange(); },
    names: () => box.rows.map(row => [row.value, row.textContent]),
  };
  return box;
}

function page({agent = HOSTED, live = null, kept = {}, says = [], answer = null} = {}) {
  const store = new Map(Object.entries(kept)), sessions = {}, level = list(), asked = [], saved = [];
  const context = vm.createContext({
    TextDecoder, AbortController, setTimeout, clearTimeout, leavingChatPage:false,
    ChatToolDetails: globalThis.ChatToolDetails,
    localStorage: {getItem: key => store.has(key) ? store.get(key) : null, setItem: (key, value) => { store.set(key, String(value)); }},
    document: {createElement: () => ({}), dispatchEvent() {}},
    Event: class { constructor(type) { this.type = type; } },
    $: id => id === "air-level" ? level : {value:""},
    ai: {agent, level:"", sessions},
    aiLiveModels: live ? {codex:live} : {},
    session: id => sessions[id] ||= {msgs:[], busy:false, model:"", effort:"", id:""},
    state: {lseConfigured:true, lseKeyStatus:"valid", provider:"lse", symbol:"NVDA", timeframe:"1h"},
    // the service, answering a message with the events of one turn
    fetch: async (url, options) => {
      const own = answer && answer(url, options);
      if (own) return own;
      asked.push({url, body:JSON.parse(options.body)});
      return new Response(says.map(event => "data: " + JSON.stringify(event) + "\n\n").join(""), {status:200});
    },
    chatId: () => "chat-" + (saved.length + 1), saveChats() {}, saveChatToDisk: entry => { saved.push(plain(entry)); },
    loadChats: () => [...new Map(saved.map(entry => [entry.id, entry])).values()].reverse(),
    // the rest of the page, called and not looked at here
    exchangeBooks: {sessionBrief: () => ""},
    chatRender() {}, billingHint() {}, showConnection() {}, focusLseKeyEntry() {}, hasGlobalLseKey: () => !!context.state.lseConfigured,
    chartTurn: () => ({}), brokerRowsFresh: async () => {}, aiContext: () => "", studyBrief: () => "", ChatCharts: {offer:""},
    pushWorkspace: async () => {},      // the view told to the engine before a turn, for its own tools
    aiNowLine: () => "Saturday 2026-12-05, 12:58 UTC",      // the day and the hour a turn says
    strategy: {track: () => ({accept: () => false, paintDelta() {}, finish: async () => {}}), interrupt() {}},
    finishChart: async () => {}, chartWork: new Map(), openToolChart() {}, oneLine: words => String(words),
    lseKeyConnected: () => { context.state.lseConfigured = true; },
  });
  vm.runInContext(asset("model-connections.js") + "\n" + asset("chat-files.js")
    + "\nconst chatFiles = {messages:ChatFiles.messages, take() {}, render() {}};", context);
  const lifted = vm.runInContext(source, context);
  Object.assign(lifted.TerminalModels.state, {loaded:true, connected:true, account_revision:"revision-1",
    profiles:[{id:OWN, label:"Own model", provider:"ollama"}]});
  const session = context.session;
  return {...lifted, level, store, asked, saved, session, ai:context.ai, pageState:context.state,
    async send(words = "Is the dollar strong today?") {
      await lifted.modelSend(words);
      assert.deepEqual(plain(session(context.ai.agent).msgs.filter(row => row.kind === "error")), []);
      return session(context.ai.agent).msgs;
    }};
}
const done = {type:"done", model:HOSTED, messages:[{role:"assistant", content:"Yes."}]};

test("an LSE-credit model's list is the service's three levels: Thinking until one is chosen, and the choice is kept and sent", async () => {
  const p = page({says:[{type:"text", text:"Yes."}, done]});
  p.renderLevel();
  assert.equal(p.level.hidden, false);
  assert.deepEqual(p.level.names(), [["instant", "Instant"], ["thinking", "Thinking"], ["extended", "Extended"]]);
  assert.equal(p.level.value, "thinking");
  await p.send();
  assert.equal(p.asked[0].url, "/api/models/chat");
  assert.equal(p.asked[0].body.mode, "thinking");
  p.level.choose("extended");
  assert.equal(p.store.get("lset-air-level"), "extended");
  await p.send("And the yen?");
  assert.equal(p.asked[1].body.mode, "extended");
  // the next window opens on the level that was kept; a kept word that is no level is not sent
  const next = page({kept:{"lset-air-level":"instant"}}), odd = page({kept:{"lset-air-level":"deepest"}});
  next.renderLevel(); odd.renderLevel();
  assert.equal(next.level.value, "instant");
  assert.equal(odd.level.value, "thinking");
  assert.equal(odd.managedLevel(), "thinking");
});

test("a personal connection has no level list and its messages carry no level", async () => {
  const p = page({agent:OWN, says:[{type:"text", text:"Yes."}, {type:"done", messages:[]}]});
  p.renderLevel();
  assert.equal(p.level.hidden, true);
  await p.send();
  assert.equal("mode" in p.asked[0].body, false);
});

test("Claude's list is Claude Code's effort, kept with the chat's session", () => {
  const p = page({agent:"claude"});
  p.renderLevel();
  assert.equal(p.level.hidden, false);
  assert.deepEqual(p.level.rows.map(row => row.value), Array.from(p.AIR_EFFORTS));
  assert.deepEqual(p.level.names()[0], ["default", "Effort"]);
  assert.equal(p.level.value, "default");
  p.level.choose("high");
  assert.equal(p.session("claude").effort, "high");
  p.renderLevel();
  assert.equal(p.level.value, "high");
  p.level.choose("default");
  assert.equal(p.session("claude").effort, "");
});

const codex = {models:[
  {id:"", name:"Default (recommended)"},
  {id:"gpt-a", name:"GPT A", levels:["low", "medium", "high", "xhigh", "max", "ultra"], level:"medium"},
  {id:"gpt-b", name:"GPT B", levels:["low", "medium", "high"]},
  {id:"gpt-c", name:"GPT C"},
]};

test("ChatGPT has no level list until the engine says which levels its models have", () => {
  for (const live of [null, {models:[{id:"", name:"Default (recommended)"}, {id:"gpt-c", name:"GPT C"}]}]) {
    const p = page({agent:"codex", live});
    assert.deepEqual(plain(p.codexLevels()), []);
    p.renderLevel();
    assert.equal(p.level.hidden, true);
  }
});

test("ChatGPT's list is the chosen model's levels, or with none chosen the levels every listed model has", () => {
  const p = page({agent:"codex", live:codex});
  p.renderLevel();
  assert.equal(p.level.hidden, false);
  assert.deepEqual(p.level.names(), [["", "Level"], ["low", "Low"], ["medium", "Medium"], ["high", "High"]]);
  assert.equal(p.level.value, "", "no level is passed until one is chosen");
  p.session("codex").model = "gpt-a";
  p.renderLevel();
  assert.deepEqual(p.level.names(), [["", "Level"], ["low", "Low"], ["medium", "Medium"], ["high", "High"],
    ["xhigh", "Extra high"], ["max", "Max"], ["ultra", "Ultra"]]);
  p.level.choose("ultra");
  assert.equal(p.session("codex").effort, "ultra");
});

test("a level the newly chosen ChatGPT model does not have is dropped, and one it has is kept", () => {
  const p = page({agent:"codex", live:codex}), s = p.session("codex");
  Object.assign(s, {model:"gpt-b", effort:"ultra"});
  p.renderLevel();
  assert.equal(s.effort, "");
  assert.equal(p.level.value, "");
  Object.assign(s, {model:"gpt-b", effort:"high"});
  p.renderLevel();
  assert.equal(s.effort, "high");
  assert.equal(p.level.value, "high");
});

test("the reasoning is one row for each stretch of it, where it came in the turn; a stretch with no words leaves no row", async () => {
  const p = page({says:[
    {type:"thinking", text:"Reading "}, {type:"thinking", text:"the request."}, {type:"slow"}, {type:"thinking", text:" Still on it."},
    {type:"tool", id:"call-1", name:"list_files", args:{}}, {type:"tool_result", id:"call-1", name:"list_files", ok:true, result:{files:[]}},
    {type:"thinking", text:" \n "},
    {type:"text", text:"The dollar "},
    {type:"thinking", text:"Second thoughts."},
    {type:"text", text:"is strong."}, done]});
  const rows = await p.send();
  assert.deepEqual(rows.map(row => [row.kind, row.kind === "toolcard" ? row.id : row.text]), [
    ["user", "Is the dollar strong today?"],
    ["thought", "Reading the request. Still on it."],
    ["toolcard", "call-1"],
    ["thought", "Second thoughts."],
    ["text", "The dollar is strong."],
  ]);
  for (const thought of rows.filter(row => row.kind === "thought")) {
    assert.equal(thought.done, true);
    assert.equal(thought.open, false);
    assert.ok(Number.isInteger(thought.seconds) && thought.seconds >= 1);
  }
});

test("a stream that stops while the model is still reasoning closes that row and says the turn did not finish", async () => {
  const p = page({says:[{type:"thinking", text:"Half a thought"}]});
  await p.modelSend("Go on.");
  const rows = p.session(HOSTED).msgs;
  assert.deepEqual(rows.map(row => [row.kind, row.text]), [["user", "Go on."], ["thought", "Half a thought"],
    ["error", "The stream ended before the model finished."]]);
  assert.equal(rows[1].done, true);
  assert.equal(p.session(HOSTED).busy, false);
});

test("a saved chat keeps 20,000 characters of a stretch of reasoning; the open chat keeps it whole", async () => {
  const long = "x".repeat(25000), short = "y".repeat(20000);
  const p = page({says:[{type:"thinking", text:long}, {type:"text", text:"One. "}, {type:"thinking", text:short}, {type:"text", text:"Two."}, done]});
  const rows = await p.send();
  assert.deepEqual(rows.filter(row => row.kind === "thought").map(row => row.text.length), [25000, 20000]);
  assert.equal(p.saved.length, 1);
  const kept = p.saved[0].msgs;
  assert.deepEqual(kept.map(row => row.kind), ["user", "thought", "thought", "text"]);
  assert.equal(kept[1].text, "x".repeat(20000) + "\n…");
  assert.equal(kept[2].text, short);
  assert.equal(kept[3].text, "One. Two.");
});

// A trade as a run's result gives it: entry time, exit time, side, entry price, exit price, bars held, profit.
const trade = (entered, side = "long") => [entered, entered + 3600, side, 100 + entered / 1000, 101 + entered / 1000, 1, 12.5];
const result = (title, symbol, trades, more = {}) => ({t:"emit", kind:"result", title, symbol, timeframe:"1h", trades, stats:{trades:trades.length}, ...more});
const run = path => ({kind:"toolcard", name:"Backtest", strategyPath:path, status:"ok"});

test("the trades marked are those of the newest run of the file named whose result is on the chart's instrument", () => {
  const p = page();
  const first = run("rsi_dip.py"), second = run("rsi_dip.py"), other = run("ema_cross.py"), elsewhere = run("rsi_dip.py"), none = run("rsi_dip.py");
  p.runTrades.set(first, [result("RSI dip", "NVDA", [trade(1000)])]);
  p.runTrades.set(second, [result("RSI dip", "NVDA", [trade(3000), trade(2000, "short")])]);
  p.runTrades.set(other, [result("EMA cross", "NVDA", [trade(9000)])]);
  p.runTrades.set(elsewhere, [result("RSI dip", "AAPL", [trade(8000)])]);
  p.runTrades.set(none, [result("RSI dip", "NVDA", [])]);
  const chat = {msgs:[{kind:"user", text:"test it"}, first, {kind:"text", text:"done"}, second, other, elsewhere, none]};
  const marks = plain(p.tradesFor(chat, {symbol:"nvda", tradesOf:"rsi_dip.py"}, "nvda"));
  assert.deepEqual(marks, {trades:[trade(2000, "short"), trade(3000)], total:2, timeframe:"1h", periods:1});
  assert.deepEqual(plain(p.tradesFor(chat, {symbol:"AAPL", tradesOf:"rsi_dip.py"}, "AAPL")).trades, [trade(8000)]);
  assert.equal(p.tradesFor(chat, {symbol:"NVDA", tradesOf:""}, "NVDA"), null, "a chart asked for without a file marks nothing");
  assert.equal(p.tradesFor(chat, {symbol:"NVDA", tradesOf:"never_run.py"}, "NVDA"), null);
  assert.equal(p.tradesFor(chat, {symbol:"TSLA", tradesOf:"rsi_dip.py"}, "TSLA"), null);
});

test("one rule shown as a design period and a held-back period is one list, counted over both; another rule is never joined to it", () => {
  const p = page(), card = run("rsi_dip.py");
  p.runTrades.set(card, [
    result("RSI dip · design period", "NVDA", [trade(3000), trade(1000)], {trades_total:40}),
    result("RSI dip · held-back period", "NVDA", [trade(5000), trade(3000), [NaN, 1, "long", 1, 1, 1, 0], [7000, 7001, "long", null, 1, 1, 0]], {trades_total:7}),
    result("RSI dip, slower · design period", "NVDA", [trade(6000)], {trades_total:1}),
  ]);
  const marks = plain(p.tradesFor({msgs:[card]}, {symbol:"NVDA", tradesOf:"rsi_dip.py"}, "NVDA"));
  assert.deepEqual(marks.trades, [trade(1000), trade(3000), trade(5000)], "in the order they were entered, each once, none without a time and a price");
  assert.equal(marks.total, 47, "the count is the run's own, over both periods");
  assert.equal(marks.periods, 2);
});

test("a reopened chat marks the trades of the result its run card kept", async () => {
  const design = result("RSI dip · design period", "NVDA", [trade(1000), trade(2000)], {trades_total:2});
  const held = result("RSI dip · held-back period", "NVDA", [trade(3000)], {trades_total:1});
  const p = page({says:[
    {type:"run", id:"run-1", event:{t:"start", file:"rsi_dip.py", run:"7f3a"}},
    {type:"run", id:"run-1", event:design}, {type:"run", id:"run-1", event:held},
    {type:"run", id:"run-1", event:{t:"end", ok:true}},
    {type:"text", text:"It holds."}, done]});
  const spec = {symbol:"NVDA", tradesOf:"rsi_dip.py"};
  const live = plain(p.tradesFor({msgs:await p.send("Test the RSI dip on NVDA.")}, spec, "NVDA"));
  assert.deepEqual([live.trades.length, live.total, live.periods], [3, 3, 2]);
  // what the chat's file holds, read back as a reopened chat reads it: the card kept the run's last result
  const reopened = plain(p.tradesFor({msgs:p.saved[0].msgs}, spec, "NVDA"));
  assert.deepEqual(reopened, {trades:[trade(3000)], total:1, timeframe:"1h", periods:1});
  const spoiled = {msgs:[{...run("rsi_dip.py"), command:"not a result"}]};
  assert.equal(p.tradesFor(spoiled, spec, "NVDA"), null);
});

test("the first message after the LSE key changed is never lost in silence: the engine's reason is in the chat", async () => {
  let revision = "revision-2", p = null;
  p = page({answer: (url) => {
    if (url === "/api/models/chat")
      return new Response(JSON.stringify({detail:"Your LSE account changed. Review your message and try again."}), {status:412});
    if (!String(url).includes("connections")) return null;
    delete p.ai.sessions[HOSTED];        // what the page does on an account change: this model's chat begins afresh
    return new Response(JSON.stringify({connected:true, account_revision:revision, site:"x"}), {status:200});
  }});
  const left = p.session(HOSTED);
  await p.modelSend("Is the dollar strong today?");
  assert.notEqual(p.session(HOSTED), left);
  const rows = plain(p.session(HOSTED).msgs);
  assert.deepEqual(rows.map(r => r.kind), ["note"], "the message is not left in the chat as if sent; one line says why");
  assert.equal(rows[0].text, "Your LSE account changed. Your message was not sent: it is back in the box. Press Enter to send it on this account.");
  assert.equal(p.TerminalModels.state.account_revision, "revision-2", "the next send carries the new account's revision");
  assert.equal(p.session(HOSTED).busy, false);
});

test("a window that thinks it has no key asks the engine, takes the key it has, and sends; else it says why", async () => {
  let engineHasKey = true;
  const p = page({says:[{type:"text", text:"Hello."}, done], answer: (url) => String(url).includes("connections")
    ? new Response(JSON.stringify(engineHasKey ? {connected:true, auth_method:"lse_key", account_revision:"revision-9", site:"x"}
      : {connected:false, account_revision:"", site:"x"}), {status:200}) : null});
  Object.assign(p.TerminalModels.state, {connected:false, account_revision:""});      // after Sign out and this page's reload
  p.pageState.lseConfigured = false;
  await p.modelSend("Say hello in one line.");
  assert.equal(p.asked.at(-1)?.url, "/api/models/chat", "signed in again elsewhere: the message goes");
  assert.deepEqual(plain(p.session(HOSTED).msgs).map(m => m.kind), ["user", "text"]);
  // nobody signed in again: the chat says why, once however often Enter is pressed
  assert.equal(p.pageState.lseConfigured, true, "the key the engine has is this window's too now");
  engineHasKey = false;
  p.pageState.lseConfigured = false;
  p.session(HOSTED).msgs.length = 0;
  Object.assign(p.TerminalModels.state, {connected:false, account_revision:""});
  const before = p.asked.length;
  await p.modelSend("Say hello in one line.");
  await p.modelSend("Say hello in one line.");
  assert.equal(p.asked.length, before, "nothing is sent");
  assert.deepEqual(plain(p.session(HOSTED).msgs).map(m => m.text), [
    "This window has no LSE key, so your message was not sent: it is back in the box. Enter your LSE API key at the top, then send it."]);
});

test("the line that said why a message did not go is gone once a message is sent", async () => {
  const p = page({says:[{type:"text", text:"Yes."}, done]});
  p.session(HOSTED).msgs.push({kind:"note", unsent:true, text:"Your LSE account changed. Your message was not sent: it is back in the box."});
  await p.send();
  assert.deepEqual(plain(p.session(HOSTED).msgs).map(m => m.kind), ["user", "text"]);
});

test("a message pressed while the assistant is still answering is said as such, never nothing", async () => {
  const p = page();
  p.session(HOSTED).busy = true;
  await p.modelSend("Another question");
  await p.modelSend("Another question");
  assert.deepEqual(plain(p.session(HOSTED).msgs).map(m => m.text), [
    "The assistant is still answering. Your message is in the box: send it when the answer has ended, or press Stop."]);
  assert.equal(p.asked.length, 0);
});
