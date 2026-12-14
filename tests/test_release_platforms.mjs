import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const load = createRequire(new URL("../desktop/package.json", import.meta.url));
const { build } = load("./package.json");
const { beforePack } = load(build.beforePack);

test("the release packager accepts Windows and macOS installers", () => {
  assert.deepEqual(build.win.target, ["nsis"]);
  assert.deepEqual(build.mac.target, ["dmg", "zip"]);
  for (const electronPlatformName of ["win32", "darwin"]) {
    assert.doesNotThrow(() => beforePack({ electronPlatformName }));
  }
});

test("the build host cannot silently select another installer", () => {
  assert.equal(build.linux, undefined);
  assert.equal(build.deb, undefined);
  for (const electronPlatformName of ["linux", "freebsd", undefined]) {
    assert.throws(() => beforePack({ electronPlatformName }), /Windows and macOS only/);
  }
});
