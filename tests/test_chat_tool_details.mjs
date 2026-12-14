import test from "node:test";
import assert from "node:assert/strict";
import "../lse_terminal/ui/static/chat-tool-details.js";

const ui = globalThis.ChatToolDetails;
const card = (name, id = "", status = "ok") => ({kind:"toolcard", name, id, status});
const user = {kind:"user"};
const call = (id, name, args) => ({id, function:{name, arguments:JSON.stringify(args)}});
const pair = (id, data) => ({role:"tool", tool_call_id:id, content:JSON.stringify(data)});
const answer = (...messages) => ({kind:"text", done:true, ideMessages:messages});
const invokes = (...tool_calls) => ({role:"assistant", tool_calls});
const search = title => ({results:[{title, url:"https://example.com/source", text:"Example summary"}]});
const describe = {symbol:"TEST", name:"Fixture instrument", market:"US stocks", kind:"stock",
  first_day:"2002-12-03", last_day:"2026-12-03", bars:6000, daily_bars:4000, whole_period:{unused:true}};

test("older idless calls rehydrate in each user turn; explicit ids claim their records first", () => {
  const older = card("web_search"), explicit = card("web_search", "second");
  const instrument = card("describe_instrument"), unmatched = card("web_search", "wrong");
  const next = card("web_search"), noResult = card("describe_instrument");
  const rows = [user, older, explicit, instrument, unmatched, answer(
    invokes(call("first","web_search",{query:"first question"}), call("second","web_search",{query:"second question"}),
      call("lookup","describe_instrument",{symbol:"TEST"})), pair("lookup",describe), pair("second",search("Second")),
    pair("first",search("First"))),
  user, next, noResult, answer(invokes(call("first","web_search",{query:"new turn"})),pair("first",search("Later turn")))];
  const views = ui.history(rows);
  assert.equal(views.get(older).summary.sources[0].title, "First");
  assert.equal(views.get(older).detail, "first question");
  assert.equal(views.get(explicit).summary.sources[0].title, "Second");
  assert.equal(views.get(instrument).summary.daily, 4000);
  assert.equal(views.get(unmatched).summary, undefined);
  assert.equal(views.get(next).summary.sources[0].title, "Later turn");
  assert.equal(views.get(noResult).summary, undefined);
  assert.equal(older.id, "");
});

test("known live shape, six real sources and bounded compatibility payload", () => {
  const rows = Array.from({length:6},(_,i)=>({title:"Source "+i,url:"https://example.org/"+i,snippet:"Snippet "+i}));
  assert.equal(ui.result("web_search",JSON.stringify({query:"fixture", category:"web", backend:"fixture", results:rows})).sources.length,6);
  assert.equal(ui.result("web_search",{results:Array(50).fill(rows[0])}).sources.length,12);
  assert.equal(ui.result("describe_instrument", describe).first,"2002-12-03");
  assert.equal(ui.result("describe_instrument", describe).last,"2026-12-03");
  assert.equal(ui.result("describe_instrument", describe).bars,6000);
  assert.equal(ui.result("web_search",{status:"ok"}),null);
  assert.equal(ui.result("web_search"," ".repeat(40001)),null);
  assert.equal(ui.input("web_search",{query:" test "}),"test");
  assert.equal(ui.input("describe_instrument","{\"symbol\":\"TEST\"}"),"TEST");
  // London Strategic Edge's data server: the tool it ran and what it was asked for, however the model placed the parameters
  assert.equal(ui.input("lse_data",{tool:"get_company",args:{symbol:"AAPL"}}),"get_company · AAPL");
  assert.equal(ui.input("lse_data",{tool:"get_economic_calendar",country:"US"}),"get_economic_calendar · US");
  assert.equal(ui.input("lse_data","{\"tool\":\"help\"}"),"help");
  assert.equal(ui.input("lse_data",{}),"help");
  assert.equal(ui.input("read_skill",{name:"/market-brief"}),"/market-brief");
  assert.equal(ui.input("save_skill",{name:"yield-check",steps:"…"}),"/yield-check");
  assert.equal(ui.input("list_skills",{}),"");
});

class Element {
  constructor(tag) { this.tag = tag; this.children = []; this.textContent = ""; }
  appendChild(el) { this.children.push(el); }
  words() { return [this.textContent, ...this.children.map(el=>el.words())].join(" "); }
}
globalThis.document = {createElement: tag => new Element(tag)};
const render = (row, extra) => {
  const node = new Element("main");
  assert.equal(ui.render(node,row,extra),true);
  return node;
};

test("renders exact statuses and source links as text with safe external targets", () => {
  const searchCard = card("web_search"), running = card("web_search","id","running");
  assert.match(render(running,{pending:true}).words(), /Searching the web/);
  assert.match(render(searchCard,{pending:true}).words(), /Waiting for result details/);
  assert.match(render(searchCard).words(), /did not include search results/);
  assert.match(render(running,{}).words(), /interrupted/);
  assert.match(render(searchCard,{summary:ui.result("web_search",{results:[]})}).words(), /no results/);
  assert.match(render(searchCard,{summary:ui.result("web_search",{error:"Service unavailable"})}).words(), /Service unavailable/);
  const structured = ui.result("web_search",{results:[
    {title:"<b>Safe literal title</b>",url:"https://example.org/research",snippet:"<img src=x>"},
    {title:"unsafe",url:"javascript:alert(1)"},
    {title:"credential URL",url:"https://person@example.org/in"},
    {title:"invalid protocol",url:"file:///secret"},
  ]});
  const [good,...invalid] = render(searchCard,{summary:structured}).children[0].children;
  assert.equal(good.children[0].tag,"a");
  assert.equal(good.children[0].href,"https://example.org/research");
  assert.equal(good.children[0].target,"_blank");
  assert.equal(good.children[0].rel,"noopener noreferrer");
  assert.equal(good.children[0].textContent,"<b>Safe literal title</b>");
  assert.equal(good.children[1].textContent,"<img src=x>");
  assert.ok(invalid.every(item=>item.children[0].tag!=="a"));
  const live = {...card("describe_instrument"), toolSummary:ui.result("describe_instrument",describe)};
  assert.match(render(live).words(),/TEST · Fixture instrument.*US stocks.*2002-12-03 to 2026-12-03.*4,000 daily bars/);
});

test("status-only or truncated history never takes an output from another turn", () => {
  const unmatched = card("web_search"), incomplete = card("web_search");
  const rows = [user, unmatched, answer(pair("wrong",search("Unattached"))),
    user, incomplete, answer(invokes(call("right","web_search",{query:"Bound"})))];
  const view = ui.history(rows);
  assert.equal(view.get(unmatched).summary,undefined);
  assert.equal(view.get(incomplete).summary,undefined);
  assert.equal(view.get(incomplete).detail,"Bound");
});
