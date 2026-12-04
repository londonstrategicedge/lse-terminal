import assert from 'node:assert/strict';
import fs from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';

const preload = fs.readFileSync(new URL('../desktop/preload.js', import.meta.url), 'utf8');
const main = fs.readFileSync(new URL('../desktop/main.js', import.meta.url), 'utf8');

class Element {
  constructor(options = {}) {
    Object.assign(this, { type: 'text', dataset: {}, selectionStart: 1, selectionEnd: 3 }, options);
    this.classList = { contains: name => name === 'cs-secret' && this.masked };
  }
  matches(selector) { return selector === ':disabled' && this.disabled; }
  focus(options) { this.focusOptions = { ...options }; }
  getBoundingClientRect() { return { left: 30, bottom: 40 }; }
}
class Input extends Element {}
class TextArea extends Element {}

function menuBridge() {
  let listener;
  const requests = [];
  vm.runInNewContext(preload, {
    window: { addEventListener: (name, fn) => { if (name === 'contextmenu') listener = fn; } },
    process: { argv: [] },
    HTMLElement: Element,
    HTMLInputElement: Input,
    HTMLTextAreaElement: TextArea,
    require: () => ({
      contextBridge: { exposeInMainWorld() {} },
      ipcRenderer: { send: (channel, payload) => requests.push([channel, { ...payload }]) },
    }),
  });
  return (field, options = {}) => {
    const event = {
      target: field, isTrusted: true, button: 2, clientX: 12, clientY: 18,
      preventDefault() { this.defaultPrevented = true; },
      ...options,
    };
    listener(event);
    const request = requests.shift();
    return { request, handled: Boolean(event.defaultPrevented), focused: field.focusOptions };
  };
}

test('trusted context menu delegates edits from dynamically created inputs and textareas', () => {
  const open = menuBridge();
  assert.deepEqual(open(new Input()), {
    request: ['lse-field-edit-menu', { canCopy: true, writable: true, x: 12, y: 18 }],
    handled: true,
    focused: { preventScroll: true },
  });
  assert.deepEqual(open(new TextArea({ selectionStart: 3 }), { button: 0 }).request, [
    'lse-field-edit-menu', { canCopy: false, writable: true, x: 30, y: 40 },
  ]);
});

test('passwords stay protected, API key Copy remains opt-in, and read-only fields disable Paste', () => {
  const open = menuBridge();
  const flags = field => {
    const { canCopy, writable } = open(field).request[1];
    return [canCopy, writable];
  };
  assert.deepEqual(flags(new Input({ type: 'password', dataset: { keyClipboard: 'true' } })), [false, true]);
  assert.deepEqual(flags(new Input({ masked: true })), [false, true]);
  assert.deepEqual(flags(new Input({ masked: true, dataset: { keyClipboard: 'true' } })), [true, true]);
  assert.deepEqual(flags(new Input({ readOnly: true })), [true, false]);
});

test('disabled and non-text controls and synthetic events leave focus alone', () => {
  const open = menuBridge();
  for (const [field, options] of [
    [new Input({ disabled: true })],
    [new Input({ type: 'checkbox' })],
    [new Element()],
    [new Input(), { isTrusted: false }],
  ]) {
    assert.deepEqual(open(field, options), { request: undefined, handled: false, focused: undefined });
  }
});

test('the native popup uses the originating window and the platform edit roles', () => {
  const frame = {};
  const sender = { mainFrame: frame, getZoomFactor: () => 1.5 };
  const win = {};
  const menus = [];
  let onMenu;
  vm.runInNewContext(main.match(/ipcMain\.on\("lse-field-edit-menu",[\s\S]*?\n\}\);/)[0], {
    ipcMain: { on: (_channel, fn) => { onMenu = fn; } },
    BrowserWindow: { fromWebContents: contents => contents === sender ? win : null },
    Menu: { buildFromTemplate: items => ({ popup: options => menus.push({ items, options }) }) },
  });
  const payload = { canCopy: true, writable: false, x: 10, y: 20 };
  onMenu({ sender, senderFrame: {} }, payload);
  onMenu({ sender, senderFrame: frame }, { ...payload, x: NaN });
  onMenu({ sender, senderFrame: frame }, payload);
  assert.equal(menus.length, 1);
  assert.equal(menus[0].options.window, win);
  assert.deepEqual([menus[0].options.x, menus[0].options.y], [15, 30]);
  assert.deepEqual(Array.from(menus[0].items, ({ role, enabled }) => [role, enabled]), [
    ['cut', false], ['copy', true], ['paste', false], [undefined, undefined], ['selectAll', undefined],
  ]);
});
