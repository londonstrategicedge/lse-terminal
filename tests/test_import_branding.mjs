import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const root = new URL("../lse_terminal/ui/static/", import.meta.url);
const read = (name) => readFileSync(new URL(name, root), "utf8");
const shell = read("app.js");
const markup = read("index.html");
const css = read("style.css");

test("library import actions share one label with bundled provider marks", () => {
  const contents = shell.slice(shell.indexOf("const MARKET_IMPORT_BUTTON_CONTENT"), shell.indexOf("function renderLibraryTree"));
  assert.match(contents, /<span>Import market data<\/span><span [^>]+aria-hidden="true"/);
  assert.deepEqual([...contents.matchAll(/data-import-mark="([^"]+)"/g)].map((hit) => hit[1]), [
    "lse", "massive", "databento", "polymarket",
  ]);
  assert.match(shell, /id="tree-lse"[^>]+>`\s*\+\s*MARKET_IMPORT_BUTTON_CONTENT/);
  assert.match(shell, /id="empty-lse"[^>]+>'\s*\+\s*MARKET_IMPORT_BUTTON_CONTENT/);
});

test("provider logos leave one accessible chooser name per provider and use local assets", () => {
  const chooser = markup.slice(markup.indexOf('id="lsb-sources"'), markup.indexOf('id="lsb-lse-sources"'));
  assert.match(chooser, /data-provider="lse" aria-label="LSE"/);
  for (const [id, name] of [["massive", "Massive"], ["databento", "Databento"]]) {
    assert.match(chooser, new RegExp(`data-provider="${id}"[^>]*>\\s*<span[^>]+data-import-mark="${id}" aria-hidden="true"></span><span>${name}</span>`));
    assert.ok(css.includes(`background-image: url("./assets/providers/${id}.png")`));
    assert.ok(readFileSync(new URL(`assets/providers/${id}.png`, root)).length > 100);
  }
  assert.match(chooser, /data-provider="polymarket"/);
  assert.match(css, /assets\/providers\/polymarket\.svg/);
  assert.ok(read("assets/providers/polymarket.svg").includes("<svg"));
  assert.match(css, /data-import-mark="lse"[^}]+background-image: var\(--lse-wordmark\)/);
  for (const theme of ["white", "black"]) assert.ok(css.includes(`./assets/brand/lse-${theme}.webp`));
});
