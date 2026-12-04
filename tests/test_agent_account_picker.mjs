import fs from "node:fs";
import vm from "node:vm";
import test from "node:test";
import assert from "node:assert/strict";

const asset = file => fs.readFileSync(new URL("../lse_terminal/ui/static/" + file, import.meta.url),"utf8");
const models = asset("model-connections.js");
const shell = asset("app.js");
const vmContext = vm.createContext({});
vm.runInContext(models + "\nglobalThis.models = TerminalModels;",vmContext);
const picker = vmContext.models;

test("all named adapters and genuine assets are available before the catalogue loads", () => {
  const names = ["gemini","deepseek","glm","openrouter","kimi","anthropic","openai","azure","groq","lmstudio","ollama"];
  const choices = Array.from(picker.presetChoices(), row=>[row.id,row.status]);
  assert.deepEqual(choices.map(([id])=>id),names);
  assert.equal(choices.find(([id])=>id==="lmstudio")[1],"Local server");
  assert.equal(choices.find(([id])=>id==="glm")[1],"API key");
  for (const id of names) {
    assert.match(picker.logo(id),new RegExp("logo-"+id+'[" ]'));
    assert.match(asset("assistant.css"),new RegExp("\\.logo-"+id+"\\s*\\{"));
  }
});

test("selects current matching profile before another saved connection and labels older untested saves", () => {
  picker.state.profiles = [
    {id:"ext-a",provider:"ollama"},
    {id:"ext-b",provider:"ollama",verified_at:100},
    {id:"ext-custom",provider:"custom",verified_at:100},
  ];
  const first = picker.presetChoices().find(row=>row.id==="ollama");
  assert.equal(first.selected,"ext-a");
  assert.equal(first.status,"Saved · untested");
  const current = picker.presetChoices("ext-b").find(row=>row.id==="ollama");
  assert.equal(current.selected,"ext-b");
  assert.equal(current.status,"Saved connection");
  assert.ok(!picker.presetChoices().some(row=>row.id==="custom"));
});

test("composer links directly to the preset, while its named forms require a completion test", () => {
  assert.match(shell,/heading\("Agent accounts"\)/);
  assert.match(shell,/choice\.selected \? selectAgent\(choice\.selected\) : showConnection\("preset", choice\.id\)/);
  assert.match(shell,/showConnection\("custom"\)/);
  assert.match(shell,/air-add-model-label">Connect your own API/);
  assert.match(shell,/const localAgents = ai.agentStatusLoaded \? Object.keys\(ai.meta\) : \["claude", "codex"\]/);
  assert.equal(picker.presetChoices().find(row=>row.id==="gemini").label,"Gemini");
  assert.equal(picker.presetChoices().find(row=>row.id==="kimi").label,"Kimi");
  assert.match(models,/if \(chosen\) \{[\s\S]{1,90}body\.verify = true;/);
  assert.match(models,/save\.textContent = other \? "Save connection" : "Test and connect"/);
});
