// Chat transcripts and real workspace commits have different lifetimes.
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {test} from "node:test";
import {runInNewContext} from "node:vm";

const code = readFileSync(new URL("../lse_terminal/ui/static/chat-workspace.js", import.meta.url), "utf8");
function fixture(inject = {}) {
  const events = [], writes = [];
  const workspace = {
    begin(session, row) { events.push(["begin", row.path, row.phase]); },
    update(row) { events.push(["update", row.path, row.phase]); },
    async save(session, row, digest) {
      writes.push([session.id, row.path, row.source, digest]);
      return {path:"strategies/chat-one/" + row.path, digest:"digest-" + writes.length};
    },
    settled(session, row) { events.push(["settled", row.path, row.phase]); },
    ...inject,
  };
  const api = runInNewContext(code + "\ncreateChatWorkspaceFiles(workspace)", {workspace, TextEncoder});
  const reply = {kind:"text"}, s = {id:"one", msgs:[reply]};
  const turn = api.track(s, reply);
  const send = (type, path, text) => turn.accept({type, path, text});
  return {api, events, writes, s, turn, send};
}

test("full stream opens in the workspace immediately, saves only after a receipt", async () => {
  const {api, s, send, turn, writes, events} = fixture();
  send("file_start","gold.py"); send("file_delta","gold.py","a = 1\n");
  send("file_delta","gold.py","print(a)\n"); send("file_end","gold.py");
  assert.deepEqual(events[0], ["begin","gold.py","writing"]);
  assert.equal(writes.length, 0);
  send("file_saved","gold.py"); await turn.finish();
  assert.equal(s.msgs[0].localPath,"strategies/chat-one/gold.py");
  assert.equal(s.msgs[0].source, "a = 1\nprint(a)\n");
  assert.equal(api.label(s.msgs[0]), "Saved to Workspace");
});

test("same-round revisions settle in order with CAS against the last local receipt", async () => {
  const {api, s, send, turn, writes} = fixture();
  for (const text of ["first\n", "second\n"]) {
    send("file_start","gold.py"); send("file_delta","gold.py",text); send("file_end","gold.py");
    send("file_saved","gold.py");
  }
  await turn.finish();
  assert.deepEqual(writes.map(w => w[3]), [undefined, "digest-1"]);
  assert.deepEqual(Array.from(api.changes(s.msgs[1]), h => [h.kind,h.text]), [["del","first\n"],["add","second\n"]]);
});

test("unconfirmed, failed and receipt-only writes never reach disk", async () => {
  const {api, s, send, turn, writes} = fixture();
  send("file_saved","missing.py");
  send("file_delta","draft.py","draft"); send("file_error","draft.py");
  send("file_start","notes.md"); send("file_delta","notes.md","note");
  api.interrupt(s); await turn.finish();
  assert.deepEqual(s.msgs.map(r => r.phase), ["failed","interrupted",undefined]);
  assert.equal(writes.length, 0);
});

test("a partial rewrite doesn't mark the unseen end of the original as deleted", () => {
  const diff = runInNewContext(code + "\nchatFileDiff");
  assert.equal(Array.from(diff("a\nb\nc\n","a\n",true)).some(h => h.kind === "del"), false);
  assert.deepEqual(Array.from(diff("a\nb\nc\n","a\nc\n"),h => [h.kind,h.text]), [["same","a\n"],["del","b\n"],["same","c\n"]]);
  assert.deepEqual(Array.from(diff("a\n","a\n"),h => h.kind),["same"]);
});

test("old and interrupted chat files remain readable and opening history saves nothing", () => {
  const {api,writes} = fixture();
  const receipt = "Used 0.2 credits · 10 credits";
  const restored = api.restore([{kind:"note", text:receipt}, {kind:"user", text:receipt},
    {kind:"toolcard",name:"saved.py",detail:"Saved in Backtesting IDE",command:"a = 1"},
    {kind:"strategy",path:"more.md",source:"partial",phase:"writing"}]);
  assert.deepEqual(Array.from(restored,m => m.kind),["user","strategy","strategy"]);
  assert.equal(api.label(restored[1]), "Saved in Backtesting IDE");
  assert.equal(restored[2].phase,"interrupted");
  assert.equal(writes.length,0);
});

test("a verified native CLI edit shows its actual baseline and disk path", () => {
  const {api, s, writes} = fixture();
  api.recordLocal(s, {path:"strategies/mine.py",localPath:"strategies/mine.py",before:"old",source:"new"});
  assert.equal(s.msgs[0].localPath,"strategies/mine.py");
  assert.deepEqual(Array.from(api.changes(s.msgs[0]),h => h.kind),["del","add"]);
  assert.equal(writes.length,0);
});

test("a save receipt must match a complete file including its UTF-8 byte count", async () => {
  const {turn,send,s,writes} = fixture();
  send("file_start","short.py"); send("file_delta","short.py","short"); send("file_saved","short.py");
  send("file_start","notes.md"); send("file_delta","notes.md","£"); send("file_end","notes.md");
  turn.accept({type:"file_saved",path:"notes.md",bytes:1}); await turn.finish();
  assert.deepEqual(s.msgs.slice(0,2).map(r => r.phase),["failed","failed"]);
  assert.equal(writes.length,0);
});
