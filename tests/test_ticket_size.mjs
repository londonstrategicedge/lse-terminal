// The handle under the trade ticket folds the ticket in steps, so the assistant below it has more room.
// The shipped functions are cut out of app.js by name and run against a small page that answers a height for every
// step, as the browser does: what is kept is a step, never a height, and nothing an order needs is ever folded away.
import fs from 'node:fs';
import vm from 'node:vm';
import assert from 'node:assert/strict';
import test from 'node:test';
import { src, cut } from './ticket_page.mjs';

const read = (p) => fs.readFileSync(new URL('../lse_terminal/ui/static/' + p, import.meta.url), 'utf8');
const NAMES = ['tpxSizeKept', 'tpxSizeKeep', 'tpxSizeSet', 'tpxSizeApply', 'tpxSizeHeights', 'tpxSizeFirstOf', 'tpxSizeNearest', 'tpxSizeStep', 'tpxSizeSetup'];
// the size code's own constants, as shipped
const CONSTANTS = src.slice(src.indexOf('const TPX_SIZE_KEY ='), src.indexOf('function tpxSizeKept('));

// A page with the ticket and its handle. `parts` are the heights of what each step folds, in the steps' order (the
// margin figures, the account's list row, the account line with the taller Buy/Sell bar); 0 for a part not shown.
function page({ kept = null, parts = [85, 65, 50], rest = 100, store = true, capture = true } = {}) {
  const el = (id) => {
    const attrs = {}, cls = new Set(), handlers = {};
    return {
      id, attrs, handlers, captured: null,
      setAttribute: (k, v) => { attrs[k] = String(v); }, getAttribute: (k) => (k in attrs ? attrs[k] : null),
      removeAttribute: (k) => { delete attrs[k]; },
      classList: { add: (c) => cls.add(c), remove: (c) => cls.delete(c), contains: (c) => cls.has(c),
        toggle: (c, on) => { if (on) cls.add(c); else cls.delete(c); } },
      addEventListener: (type, fn) => { (handlers[type] = handlers[type] || []).push(fn); },
      removeEventListener: (type, fn) => { handlers[type] = (handlers[type] || []).filter((f) => f !== fn); },
      setPointerCapture(id2) { if (!capture) throw new Error('no capture'); this.captured = id2; },
      fire(type, ev = {}) { let stopped = false; const e = { button: 0, preventDefault() { stopped = true; }, ...ev };
        for (const fn of handlers[type] || []) fn(e); return stopped; },
    };
  };
  const panel = el('trade-panel'), handle = el('tpx-size'), win = el('window');
  Object.defineProperty(panel, 'offsetHeight', { get() {
    const step = Number(panel.attrs['data-size'] || 0);
    return rest + parts.reduce((sum, h, i) => sum + (i < step ? 0 : h), 0);
  } });
  const saved = { 'lse.ticket.size': kept };
  const localStorage = store
    ? { getItem: (k) => (k in saved ? saved[k] : null), setItem: (k, v) => { saved[k] = String(v); } }
    : { getItem() { throw new Error('no storage'); }, setItem() { throw new Error('no storage'); } };
  const body = { style: {} };
  const ctx = vm.createContext({ $: (id) => ({ 'trade-panel': panel, 'tpx-size': handle })[id] || null,
    tpx: {}, localStorage, document: { body }, window: win, Number, Math, String });
  vm.runInContext(CONSTANTS + NAMES.map((n) => cut(n)).join('\n')
    + '\nthis.fns = { ' + NAMES.join(', ') + ' };', ctx);
  return { panel, handle, win, saved, body, tpx: ctx.tpx, ...ctx.fns, step: () => Number(panel.attrs['data-size'] || 0) };
}

test('what is kept is a step from 0 to 3, and anything else is the whole ticket', () => {
  assert.equal(page().tpxSizeKept(), 0);
  for (const [kept, step] of [['0', 0], ['1', 1], ['2', 2], ['3', 3], ['4', 0], ['-1', 0], ['1.5', 0], ['abc', 0], ['', 0], ['260', 0]])
    assert.equal(page({ kept }).tpxSizeKept(), step, JSON.stringify(kept));
  // a window without storage: the whole ticket, and keeping a step does not throw
  const bare = page({ store: false });
  assert.equal(bare.tpxSizeKept(), 0);
  bare.tpxSizeKeep(2);
});

test('a step is an attribute of the ticket, which the stylesheet reads; the whole ticket has none', () => {
  const p = page();
  p.tpxSizeApply(2);
  assert.equal(p.panel.attrs['data-size'], '2');
  assert.equal(p.tpx.size, 2);
  // the separator says the size of what it bounds: 3 the whole ticket, 0 the smallest, and the step in words
  assert.equal(p.handle.attrs['aria-valuenow'], '1');
  assert.match(p.handle.attrs['aria-valuetext'], /list and the search/);
  p.tpxSizeApply(3);
  assert.deepEqual([p.handle.attrs['aria-valuenow'], p.handle.attrs['aria-valuetext']], ['0', 'the smallest ticket']);
  p.tpxSizeApply(0);
  assert.ok(!('data-size' in p.panel.attrs));
  assert.deepEqual([p.handle.attrs['aria-valuenow'], p.handle.attrs['aria-valuetext']], ['3', 'the whole ticket']);
  // the heights are the page's own, read at each step; the step it was on is put back, and the measuring says nothing
  p.tpxSizeApply(1);
  const said = [];
  const say = p.handle.setAttribute; p.handle.setAttribute = (k, v) => { said.push(k); say(k, v); };
  assert.deepEqual([...p.tpxSizeHeights()], [300, 215, 150, 100]);
  assert.equal(p.step(), 1);
  assert.deepEqual(said, []);
});

test('the step nearest the height the pointer asks for', () => {
  const p = page();
  const at = (heights, wanted) => p.tpxSizeNearest(heights, wanted);
  const all = [300, 215, 150, 100];
  assert.deepEqual([300, 261, 255, 216, 185, 181, 150, 126, 124, 100, 0, -500, 1000].map((h) => at(all, h)), [0, 0, 1, 1, 1, 2, 2, 2, 3, 3, 3, 3, 0]);
  // a step that folds nothing here (no margin figures to hide) is passed over: never chosen for itself
  const noMargin = [300, 300, 235, 185];
  assert.deepEqual([300, 290, 268, 266, 235, 200, 0].map((h) => at(noMargin, h)), [0, 0, 0, 2, 2, 3, 3]);
  assert.deepEqual([215, 100].map((h) => at([300, 215, 215, 100], h)), [1, 3]);
  assert.equal(at([300, 300, 300, 300], 0), 0);
});

test('one step by the keyboard, passing over a step that changes nothing', () => {
  const p = page();
  const all = [300, 215, 150, 100];
  assert.deepEqual([0, 1, 2, 3].map((k) => p.tpxSizeStep(all, k, 1)), [1, 2, 3, 3]);
  assert.deepEqual([0, 1, 2, 3].map((k) => p.tpxSizeStep(all, k, -1)), [0, 0, 1, 2]);
  const noMargin = [300, 300, 235, 185];
  assert.equal(p.tpxSizeStep(noMargin, 0, 1), 2);
  assert.equal(p.tpxSizeStep(noMargin, 2, -1), 0);
  assert.equal(p.tpxSizeStep([300, 215, 215, 100], 1, 1), 3);
  assert.equal(p.tpxSizeStep([300, 215, 215, 100], 3, -1), 1);
  assert.equal(p.tpxSizeStep([300, 300, 300, 300], 0, 1), 0);
});

test('dragging the handle up folds the ticket step by step, down unfolds it, and the step is kept', () => {
  const p = page();
  p.tpxSizeSetup();
  assert.equal(p.step(), 0);
  assert.ok(p.handle.fire('pointerdown', { clientY: 500, pointerId: 7 }), 'the press is the handle\'s own');
  assert.equal(p.handle.captured, 7);
  assert.ok(p.handle.classList.contains('dragging'));
  assert.equal(p.body.style.userSelect, 'none');
  const seen = [];
  for (const y of [480, 461, 455, 420, 380, 330, 310, 250, 100, 330, 455, 461, 520]) { p.handle.fire('pointermove', { clientY: y }); seen.push(p.step()); }
  assert.deepEqual(seen, [0, 0, 1, 1, 2, 2, 3, 3, 3, 2, 1, 0, 0]);
  // let go two steps up
  p.handle.fire('pointermove', { clientY: 350 });
  p.handle.fire('pointerup', {});
  assert.equal(p.step(), 2);
  assert.equal(p.saved['lse.ticket.size'], '2');
  assert.ok(!p.handle.classList.contains('dragging'));
  assert.equal(p.body.style.userSelect, '');
  // moving the pointer afterwards does nothing
  p.handle.fire('pointermove', { clientY: 100 });
  assert.equal(p.step(), 2);
  // the next drag starts from the step it is on: 65 px down from step 2 is step 1
  p.handle.fire('pointerdown', { clientY: 350, pointerId: 8 });
  p.handle.fire('pointermove', { clientY: 415 });
  assert.equal(p.step(), 1);
  p.handle.fire('lostpointercapture', {});
  assert.equal(p.saved['lse.ticket.size'], '1');
});

test('a press that changes nothing keeps nothing; another mouse button does nothing', () => {
  const p = page({ kept: '1' });
  p.tpxSizeSetup();
  assert.equal(p.step(), 1, 'the kept step is on the ticket before it is shown');
  p.handle.fire('pointerdown', { clientY: 400 });
  p.handle.fire('pointermove', { clientY: 405 });
  p.handle.fire('pointerup', {});
  assert.equal(p.saved['lse.ticket.size'], '1');
  delete p.saved['lse.ticket.size'];
  p.handle.fire('pointerdown', { clientY: 400 });
  p.handle.fire('pointerup', {});
  assert.ok(!('lse.ticket.size' in p.saved));
  assert.equal(p.handle.fire('pointerdown', { clientY: 400, button: 2 }), false);
  p.handle.fire('pointermove', { clientY: 100 });
  assert.equal(p.step(), 1);
  // a kept step that folds nothing here (no margin figures to fold; no list): a press with a pixel of movement is not
  // a choice either, and the kept step stands for the day its part is shown again
  for (const [kept, parts] of [['1', [0, 65, 50]], ['2', [85, 0, 50]]]) {
    const q = page({ kept, parts });
    q.tpxSizeSetup();
    q.handle.fire('pointerdown', { clientY: 400 });
    q.handle.fire('pointermove', { clientY: 399 });
    q.handle.fire('pointermove', { clientY: 402 });
    q.handle.fire('pointerup', {});
    assert.equal(q.step(), Number(kept), 'kept ' + kept);
    assert.equal(q.saved['lse.ticket.size'], kept);
  }
});

test('a drag ends and is kept when the pointer cannot be held to the handle', () => {
  const p = page({ capture: false });
  p.tpxSizeSetup();
  p.handle.fire('pointerdown', { clientY: 500, pointerId: 3 });
  assert.equal(p.handle.captured, null);
  // the handle has moved from under the pointer after the first step: the window carries the rest
  p.win.fire('pointermove', { clientY: 440 });
  assert.equal(p.step(), 1);
  p.win.fire('pointermove', { clientY: 300 });
  assert.equal(p.step(), 3);
  p.win.fire('pointerup', {});
  assert.equal(p.saved['lse.ticket.size'], '3');
  assert.equal(p.body.style.userSelect, '');
  assert.ok(!p.handle.classList.contains('dragging'));
  // and nothing follows the pointer afterwards
  p.win.fire('pointermove', { clientY: 600 });
  assert.equal(p.step(), 3);
  assert.equal((p.win.handlers.pointermove || []).length, 0);
});

test('double click: the smallest ticket from the whole one, the whole one from any other step', () => {
  const p = page();
  p.tpxSizeSetup();
  p.handle.fire('dblclick');
  assert.equal(p.step(), 3);
  assert.equal(p.saved['lse.ticket.size'], '3');
  p.handle.fire('dblclick');
  assert.equal(p.step(), 0);
  assert.equal(p.saved['lse.ticket.size'], '0');
  p.tpxSizeApply(2);
  p.handle.fire('dblclick');
  assert.equal(p.step(), 0);
  // where the last step folds nothing more, the smallest is the first step that looks the same
  const q = page({ parts: [85, 65, 0] });
  q.tpxSizeSetup();
  q.handle.fire('dblclick');
  assert.equal(q.step(), 2);
  // a kept step that shows everything here (no margin figures to fold) is a whole ticket: the first double click folds it
  const r = page({ kept: '1', parts: [0, 65, 50] });
  r.tpxSizeSetup();
  r.handle.fire('dblclick');
  assert.equal(r.step(), 3);
  r.handle.fire('dblclick');
  assert.equal(r.step(), 0);
});

test('the keyboard, as a splitter\'s: up smaller, down larger, Home the smallest ticket, End the whole one', () => {
  const p = page();
  p.tpxSizeSetup();
  const key = (k) => p.handle.fire('keydown', { key: k });
  assert.ok(key('ArrowUp')); assert.equal(p.step(), 1);
  key('ArrowUp'); key('ArrowUp'); key('ArrowUp'); assert.equal(p.step(), 3);
  assert.equal(p.saved['lse.ticket.size'], '3');
  key('ArrowDown'); assert.equal(p.step(), 2);
  key('End'); assert.equal(p.step(), 0);
  assert.equal(p.saved['lse.ticket.size'], '0');
  key('Home'); assert.equal(p.step(), 3);
  assert.equal(key('Tab'), false, 'any other key is left to the page');
  assert.equal(key('a'), false);
  assert.equal(p.step(), 3);
  // a ticket with no margin figures: one press goes straight to the step that changes something
  const q = page({ parts: [0, 65, 50] });
  q.tpxSizeSetup();
  q.handle.fire('keydown', { key: 'ArrowUp' });
  assert.equal(q.step(), 2);
  q.handle.fire('keydown', { key: 'ArrowDown' });
  assert.equal(q.step(), 0);
});

test('the stylesheet folds three things and nothing an order needs; no height is ever set', () => {
  const css = read('style.css').replace(/\/\*[\s\S]*?\*\//g, '');
  const folded = { 1: new Set(), 2: new Set(), 3: new Set() };
  for (const m of css.matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
    if (!/\[data-size/.test(m[1])) continue;
    for (const sel of m[1].split(',').join(',').split(/,(?![^(]*\))/)) {
      const steps = [...sel.matchAll(/data-size="(\d)"/g)].map((x) => Number(x[1]));
      const target = sel.trim().split(/\s+/).pop();
      if (/display:\s*none/.test(m[2])) for (const s of steps) folded[s].add(target);
      assert.doesNotMatch(m[2], /(^|[;\s])(max-|min-)?height\s*:/, 'a step never sets a height: ' + sel.trim());
    }
  }
  assert.deepEqual([...folded[1]].sort(), ['#tpx-margin']);
  assert.deepEqual([...folded[2]].sort(), ['#tpx-brokerrow', '#tpx-margin']);
  // the smallest step also gives up the message line's kept place while it is empty; a message always shows
  assert.deepEqual([...folded[3]].sort(), ['#tpx-acct', '#tpx-brokerrow', '#tpx-margin', '#tpx-msg:empty']);
  // the size code sets no height either: the ticket is as tall as what it shows
  const code = NAMES.map((n) => cut(n)).join('\n');
  assert.doesNotMatch(code, /style\.(height|maxHeight|minHeight|flex)/);
  assert.doesNotMatch(src, /lset-ticket-h"\s*,/, 'the old sash\'s kept height is only ever removed');
  assert.match(src, /localStorage\.removeItem\("lset-ticket-h"\)/);
});

test('the handle is in the page under the ticket, is shown with it, and the guide says what it does', () => {
  const html = read('index.html');
  const ticket = html.indexOf('<div id="trade-panel"'), handle = html.indexOf('<div id="tpx-size"'), widgets = html.indexOf('<div id="rw-stack"');
  assert.ok(ticket > 0 && handle > ticket && widgets > handle, 'ticket, then its handle, then the widgets');
  const tag = html.slice(handle, html.indexOf('>', handle) + 1);
  for (const want of ['class="hidden"', 'role="separator"', 'aria-orientation="horizontal"', 'tabindex="0"', 'aria-controls="trade-panel"', 'aria-valuemax="3"', 'aria-valuenow="3"', 'title="'])
    assert.ok(tag.includes(want), want);
  // every part a step folds, and every part that must stay, is in the ticket
  const inside = html.slice(ticket, handle);
  for (const id of ['tpx-margin', 'tpx-brokerrow', 'tpx-acct', 'tpx-symrow', 'tpx-instrument-context', 'tpx-btns', 'tpx-qtyrow', 'tpx-msg', 'tpx-again'])
    assert.ok(inside.includes(`id="${id}"`), id);
  assert.match(src, /\$\("trade-panel"\)\.classList\.toggle\("hidden", !markets\);\n    if \(\$\("tpx-size"\)\) \$\("tpx-size"\)\.classList\.toggle\("hidden", !markets\);/);
  assert.match(src, /  tpbSetup\(\);\n  tpxSizeSetup\(\);/);
  const guide = read('guide.md');
  assert.doesNotMatch(guide, /\bsash between ticket\b/);
  assert.match(guide, /handle under the ticket/);
  // the rail's fold takes the handle with the ticket, out of the keyboard's way too
  assert.match(read('style.css'), /#ai-rail\.collapsed :is\([^)]*#trade-panel, #tpx-size, #rw-stack\)/);
  assert.match(read('style.css'), /#ai-rail\.collapsed #tpx-size \{ visibility: hidden; \}/);
});
