// A long chat is sent as its newest whole exchanges, never past what the engine and the service accept.
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {test} from "node:test";
import {runInNewContext} from "node:vm";

const code = readFileSync(new URL("../lse_terminal/ui/static/chat-files.js", import.meta.url), "utf8");
const recent = runInNewContext(code + "\nchatRecentMessages", {});
const exchange = (n, tools = 2, pad = "") => [{role:"user", content:"ask " + n + pad},
  {role:"assistant", content:"", tool_calls:Array.from({length:tools}, (_, i) => ({id:n + "-" + i}))},
  ...Array.from({length:tools}, (_, i) => ({role:"tool", tool_call_id:n + "-" + i, content:"result"})), {role:"assistant", content:"answer " + n}];

test("a short conversation is sent whole and untouched", () => {
  const chat = [...exchange(1), ...exchange(2)];
  assert.equal(recent(chat), chat);
});

test("past the count the oldest whole exchanges go, and the cut falls before a person's message", () => {
  const chat = Array.from({length:120}, (_, n) => exchange(n)).flat();      // 600 messages
  const sent = recent(chat);
  assert.ok(sent.length <= 360 && sent.length > 350);
  assert.equal(sent[0].role, "user");
  assert.deepEqual(sent.at(-1), chat.at(-1));
  const calls = new Set(sent.flatMap(m => (m.tool_calls || []).map(c => c.id)));
  for (const m of sent) if (m.role === "tool") assert.ok(calls.has(m.tool_call_id), "no tool answer without its call");
  assert.ok(JSON.stringify(sent).length < 1900000);
});

test("past the size the oldest go too; the newest exchange is sent whole whatever its size", () => {
  const big = "x".repeat(300000);
  const chat = [...exchange(1, 1, big), ...exchange(2, 1, big), ...exchange(3, 1, big), ...exchange(4, 1, big), ...exchange(5, 1, big), ...exchange(6)];
  const sent = recent(chat);
  assert.equal(sent[0].content, "ask 2" + big);      // five of 300,000 are over the size; four are under it
  assert.ok(JSON.stringify(sent).length <= 1400000 + 2000);
  const huge = [...exchange(1), ...exchange(2, 1, "y".repeat(2000000))];
  assert.equal(recent(huge)[0].content.slice(0, 5), "ask 2");
  assert.equal(recent(huge).length, 4);
});

test("the page sends what the cut leaves and says so once", () => {
  const app = readFileSync(new URL("../lse_terminal/ui/static/app.js", import.meta.url), "utf8");
  assert.match(app, /recent = chatRecentMessages\(whole\)/);
  assert.match(app, /messages:recent,/);
  assert.match(app, /its oldest messages are no longer sent to the model/);
});
