// The desktop shell tells Windows its app id, the one the installer gives the Start-menu shortcut (package.json's
// build.appId). Without it Windows files the app's notifications under Electron's default id and shows no banner
// (a schedule's notice on a clean Windows 11, 2026-12-10). Run: node tests/test_shell_app_id.mjs
import fs from 'node:fs';
import path from 'node:path';
import assert from 'node:assert/strict';
import { fileURLToPath } from 'node:url';

const desktop = path.join(path.dirname(fileURLToPath(import.meta.url)), '..', 'desktop');
const main = fs.readFileSync(path.join(desktop, 'main.js'), 'utf8');
const pkg = JSON.parse(fs.readFileSync(path.join(desktop, 'package.json'), 'utf8'));
const call = main.match(/app\.setAppUserModelId\(IS_DEMO \? "([^"]+)" : "([^"]+)"\)/);
assert.ok(call, 'main.js sets the app user model id from the channel');
const [, demoId, publicId] = call;
assert.equal(pkg.lseChannel === 'demo' ? demoId : publicId, pkg.build.appId, 'the id is the installer\'s appId for this channel');
assert.equal(demoId, 'com.londonstrategicedge.terminal.demo');
assert.equal(publicId, 'com.londonstrategicedge.terminal');
// Before any window or notification: it must run at load, not inside whenReady.
assert.ok(main.indexOf('app.setAppUserModelId') < main.indexOf('app.whenReady'), 'set before the app is ready');
console.log('test_shell_app_id: ok');
