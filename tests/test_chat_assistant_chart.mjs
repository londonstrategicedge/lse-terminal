// show_chart from an LSE-credit model: what the chat reads from the call, and how indicator words reach a chart's settings.
import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import "../lse_terminal/ui/static/chat-tool-details.js";

const ui = globalThis.ChatToolDetails;
const defaults = {rsi:{enabled:false, period:14, overbought:70, oversold:30}, macd:{enabled:false, fast:12, slow:26, signal:9},
  bollinger:{enabled:false, period:20, stdDev:2}, volume:{enabled:false}, movingAverages:{enabled:false, lines:[]}};

test("the call names an instrument; a timeframe only when it gave one", () => {
  assert.deepEqual(ui.chart({symbol:"NASDAQ100.F", timeframe:"1H", indicators:["ema 20", "", 7, "rsi 14"], trades_of:"a.py"}),
    {symbol:"NASDAQ100.F", timeframe:"1h", indicators:["ema 20", "rsi 14"], tradesOf:"a.py"});
  assert.deepEqual(ui.chart(JSON.stringify({symbol:"NVDA"})), {symbol:"NVDA", timeframe:"", indicators:[], tradesOf:""});
  assert.equal(ui.chart({symbol:"NVDA", timeframe:"an hour"}).timeframe, "");
  assert.equal(ui.chart({timeframe:"1h"}), null);
  assert.equal(ui.input("show_chart", {symbol:"NVDA", timeframe:"1d"}), "NVDA · 1d");
});

test("indicator words are added to what the chart already draws; an unknown word is said, not guessed", () => {
  const current = {...defaults, movingAverages:{enabled:true, lines:[{type:"EMA", period:20, color:"#2962FF"}]},
    rsi:{enabled:true, period:9, overbought:80, oversold:20}};
  const plan = ui.studies(["ema 20", "ema 100", "sma 200", "rsi 14", "bollinger 20 2.5", "macd", "volume", "hurst 50"], defaults, current);
  assert.deepEqual(plan.next.movingAverages.lines.map(l => l.type + l.period), ["EMA20", "EMA100", "SMA200"]);
  assert.deepEqual(plan.next.rsi, {enabled:true, period:14, overbought:80, oversold:20});
  assert.deepEqual(plan.next.bollinger, {enabled:true, period:20, stdDev:2.5});
  assert.equal(plan.next.macd.enabled && plan.next.volume.enabled, true);
  assert.deepEqual(plan.left, ["hurst 50"]);
  assert.equal(plan.named.length, 7);
  assert.equal(current.movingAverages.lines.length, 1, "the chart's own settings are not written through");
});

test("a moving average the chart has switched off does not come back with the one asked for", () => {
  const plan = ui.studies(["sma 50"], defaults, {...defaults, movingAverages:{enabled:false, lines:[{type:"EMA", period:20, color:"#2962FF"}]}});
  assert.deepEqual(plan.next.movingAverages.lines.map(l => l.type + l.period), ["SMA50"]);
});

test("a reopened chat finds the chart a call asked for, and its refusal", () => {
  const call = (id, args) => ({id, function:{name:"show_chart", arguments:JSON.stringify(args)}});
  const opened = {kind:"toolcard", name:"show_chart", id:"c1", status:"ok"}, refused = {kind:"toolcard", name:"show_chart", id:"c2", status:"error"};
  const views = ui.history([{kind:"user"}, opened, refused, {kind:"text", done:true, ideMessages:[
    {role:"assistant", tool_calls:[call("c1", {symbol:"SP500.F", timeframe:"1h", indicators:["ema 50"], trades_of:"x.py"}), call("c2", {symbol:"ZZZ"})]},
    {role:"tool", tool_call_id:"c1", content:JSON.stringify({opened:true, symbol:"SP500.F", timeframe:"1h"})},
    {role:"tool", tool_call_id:"c2", content:JSON.stringify({error:"no 1d bars are held for ZZZ"})}]}]);
  assert.deepEqual(views.get(opened).chart, {symbol:"SP500.F", timeframe:"1h", indicators:["ema 50"], tradesOf:"x.py"});
  assert.equal(views.get(opened).detail, "SP500.F · 1h");
  assert.deepEqual(views.get(opened).summary, {opened:true});
  assert.equal(views.get(refused).summary.error, "no 1d bars are held for ZZZ");
});

test("the page sends the level the person chose, shows the reasoning, and marks a change in green and red", () => {
  const app = readFileSync(new URL("../lse_terminal/ui/static/app.js", import.meta.url), "utf8");
  const css = readFileSync(new URL("../lse_terminal/ui/static/assistant.css", import.meta.url), "utf8");
  const files = readFileSync(new URL("../lse_terminal/ui/static/chat-workspace.js", import.meta.url), "utf8");
  assert.match(app, /mode:managed \? managedLevel\(\) : undefined/);
  assert.match(app, /ev\.type === "thinking"/);
  assert.match(app, /row\.name === "show_chart" && row\.chart && ev\.ok === true\) \{/);
  const add = css.match(/\.wsx-change\.add \{([^}]*)\}/)[1], del = css.match(/\.wsx-change\.del \{([^}]*)\}/)[1];
  assert.match(add, /#2ea043/); assert.match(add, /rgba\(46,160,67/);
  assert.match(del, /#f85149/); assert.match(del, /rgba\(248,81,73/);
  assert.doesNotMatch(files, /details\.open = active/, "a finished file's source is not folded shut");
});

test("an agent's own model list stands in the box to type in, beside the agent, not in the header", () => {
  const html = readFileSync(new URL("../lse_terminal/ui/static/index.html", import.meta.url), "utf8");
  const head = html.slice(html.indexOf('id="air-head"'), html.indexOf('id="air-composer"'));
  const group = html.slice(html.indexOf('id="air-model-group"'), html.indexOf('id="air-send"'));
  assert.doesNotMatch(head, /id="air-model"/);
  assert.ok(group.indexOf('id="air-picker"') < group.indexOf('id="air-model"') && group.indexOf('id="air-model"') < group.indexOf('id="air-level"'));
});

test("ChatGPT's level list is drawn only from levels the engine says, and a chosen level is what a turn sends", () => {
  const app = readFileSync(new URL("../lse_terminal/ui/static/app.js", import.meta.url), "utf8");
  assert.match(app, /box\.hidden = !managed && id !== "claude" && !\(codex && codex\.length\)/);
  assert.match(app, /box\.onchange = \(\) => \{ s\.effort = box\.value; \};/);
  assert.match(app, /if \(levels\.length\) \{ row\.levels = levels;/);
});

test("what a saved chat, a model or a file name says is drawn as text, and one reply opens one chart", () => {
  const app = readFileSync(new URL("../lse_terminal/ui/static/app.js", import.meta.url), "utf8");
  assert.match(app, /seconds = Math\.max\(1, Math\.round\(Number\(m\.seconds\)\) \|\| 1\)/);
  assert.match(app, /function aiEscape\(s\) \{\n  return String\(s \?\? ""\)/);
  assert.match(app, /<span class="tree-name">\$\{mlEsc\(name\)\}<\/span>/);
  assert.doesNotMatch(app, /data-path="\$\{path\}"/);
  assert.doesNotMatch(app, /data-sym="\$\{d\.symbol\}"/);
  assert.doesNotMatch(app, /value="\$\{d\.symbol\}"/);
  assert.match(app, /if \(!bot\.chartOpened\) \{ bot\.chartOpened = true; void openToolChart\(id, s, row\); \}/);
  assert.match(app, /else \{ row\.chartWaiting = true;/);
});
