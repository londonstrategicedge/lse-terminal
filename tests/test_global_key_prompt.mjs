import assert from 'node:assert/strict';
import fs from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';

const load = file => fs.readFileSync(new URL('../lse_terminal/ui/static/' + file, import.meta.url), 'utf8');
const app = load('app.js');
const html = load('index.html');
const begin = app.indexOf('function hasGlobalLseKey()');
const end = app.indexOf('function setupLseConnect()',begin);

function shell() {
  const nodes = Object.fromEntries([
    'lse-key-prompt','lse-key-label','browse-key','lse-key-connection-state','lse-key-retry','lse-key','conn-screen',
  ].map(id=>[id,{}]));
  let modal = false;
  let covered = false;
  let focused = false;
  let openedModal = 0;
  nodes['lse-key'].focus = options => { focused = options.preventScroll; };
  nodes['lse-key'].getBoundingClientRect = () => ({left:0,top:0,width:100,height:24});
  const state = {hosted:false,lseKeyStatus:'ready',lseConfigured:false,lsePrimaryMarket:''};
  const focusAt = app.indexOf('function focusLseKeyEntry()',begin);
  const renderEnd = app.indexOf('function showLseKeyDialog(',begin);
  const functions = vm.runInNewContext(
    app.slice(begin,renderEnd)+app.slice(focusAt,end)+'\n({hasGlobalLseKey, renderLseKeyPrompt, focusLseKeyEntry})',
    {state,$:id=>nodes[id],document:{querySelector:()=>modal,elementFromPoint:()=>covered ? null : nodes['lse-key']},showLseKeyDialog:()=>openedModal++}
  );
  return {nodes, state, ...functions, setModal:()=>{modal=true;}, coverPrompt:()=>{covered=true;}, focusState:()=>({focused,openedModal})};
}

test('one Global Markets form lives in the shared terminal header',()=>{
  const header = html.slice(html.indexOf('<header>'),html.indexOf('</header>'));
  assert.equal((html.match(/id="lse-key-prompt"/g)||[]).length,1);
  assert.match(header,/id="lse-key-prompt"/);
  assert.match(header,/Enter your LSE API key for full data access\./);
  assert.match(header,/<summary>How do I get a key\?<\/summary>/);
  assert.match(header,/data-key-clipboard="true"/);
});

test('key status preserves the prompt for personal providers and exchange-only or provisional connections',()=>{
  const {state,nodes,hasGlobalLseKey,renderLseKeyPrompt}=shell();
  const check = (hidden, formHidden, global=false) => {
    renderLseKeyPrompt();
    assert.equal(nodes['lse-key-prompt'].hidden,hidden);
    assert.equal(nodes['browse-key'].hidden,formHidden);
    assert.equal(hasGlobalLseKey(),global);
  };
  state.lseKeyStatus='loading';
  check(true,false);
  state.lseKeyStatus='unavailable';
  check(false,true);
  assert.equal(nodes['lse-key-retry'].hidden,false);
  state.lseKeyStatus='ready';
  state.provider='databento';
  check(false,false);
  state.lseConfigured=true;
  state.lsePrimaryMarket='cme';
  check(false,false);
  state.lsePrimaryMarket='';
  state.lseKeyStatus='unverified';
  check(false,false);
  assert.match(nodes['lse-key-connection-state'].textContent,/needs verification/);
  state.lseKeyStatus='ready';
  check(true,false,true);
});

test('existing modal routes key entry to a visible top layer',()=>{
  const {renderLseKeyPrompt,focusLseKeyEntry,coverPrompt,setModal,focusState}=shell();
  renderLseKeyPrompt();
  focusLseKeyEntry();
  assert.deepEqual(focusState(),{focused:true,openedModal:0});
  coverPrompt();
  focusLseKeyEntry();
  assert.deepEqual(focusState(),{focused:true,openedModal:1});
  setModal();
  focusLseKeyEntry();
  assert.deepEqual(focusState(),{focused:true,openedModal:2});
});
