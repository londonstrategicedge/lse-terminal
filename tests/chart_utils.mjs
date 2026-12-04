// Compile the production TypeScript for behavior tests without depending on minified names.
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const frontend = new URL('../frontend/', import.meta.url);
const require = createRequire(new URL('package.json', frontend));
const { buildSync } = require('esbuild');
const { outputFiles: [compiled] } = buildSync({
  absWorkingDir: fileURLToPath(frontend),
  entryPoints: ['src/lib/utils.ts'],
  bundle: true, platform: 'node', format: 'esm', write: false,
});
const moduleUrl = 'data:text/javascript;base64,' + Buffer.from(compiled.text).toString('base64');

export function loadChartUtils() {
  return import(moduleUrl + '#' + (++instance));
}
let instance = 0;
