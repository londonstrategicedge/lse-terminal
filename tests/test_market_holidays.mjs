// The chart's market calendar: the closed days and early closes of each market, year by year.
import fs from 'node:fs';
import assert from 'node:assert/strict';
import test from 'node:test';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const root = new URL('../', import.meta.url);
const frontend = new URL('frontend/', root);
const { buildSync } = createRequire(new URL('package.json', frontend))('esbuild');
const { outputFiles: [compiled] } = buildSync({
  absWorkingDir: fileURLToPath(frontend),
  entryPoints: ['src/lib/marketHours.ts'],
  bundle: true, platform: 'node', format: 'esm', write: false,
});
const hours = await import('data:text/javascript;base64,' + Buffer.from(compiled.text).toString('base64'));

// The lists as each exchange publishes them: NYSE (holidays, 1:00 PM closes), the London Stock Exchange
// (non-trading days), CME (New Year's Day, Good Friday, Christmas; the Friday after Thanksgiving). The lists of 2025
// and 2026 also hold Thanksgiving for CME; from 2027 it is left out, because CME trades on that day.
const US_CLOSED = {
  2025: ['2025-01-01', '2025-01-20', '2025-02-17', '2025-04-18', '2025-05-26', '2025-06-19', '2025-07-04', '2025-09-01', '2025-11-27', '2025-12-25'],
  2026: ['2026-01-01', '2026-01-19', '2026-02-16', '2026-04-03', '2026-05-25', '2026-06-19', '2026-07-03', '2026-09-07', '2026-11-26', '2026-12-25'],
  2027: ['2027-01-01', '2027-01-18', '2027-02-15', '2027-03-26', '2027-05-31', '2027-06-18', '2027-07-05', '2027-09-06', '2027-11-25', '2027-12-24'],
  2028: ['2028-01-17', '2028-02-21', '2028-04-14', '2028-05-29', '2028-06-19', '2028-07-04', '2028-09-04', '2028-11-23', '2028-12-25'],
};
const US_EARLY = {
  2025: ['2025-07-03', '2025-11-28', '2025-12-24'],
  2026: ['2026-11-27', '2026-12-24'],
  2027: ['2027-11-26'],
  2028: ['2028-07-03', '2028-11-24'],
};
const UK_CLOSED = {
  2025: ['2025-01-01', '2025-04-18', '2025-04-21', '2025-05-05', '2025-05-26', '2025-08-25', '2025-12-25', '2025-12-26'],
  2026: ['2026-01-01', '2026-04-03', '2026-04-06', '2026-05-04', '2026-05-25', '2026-08-31', '2026-12-25', '2026-12-28'],
  2027: ['2027-01-01', '2027-03-26', '2027-03-29', '2027-05-03', '2027-05-31', '2027-08-30', '2027-12-27', '2027-12-28'],
  2028: ['2028-01-03', '2028-04-14', '2028-04-17', '2028-05-01', '2028-05-29', '2028-08-28', '2028-12-25', '2028-12-26'],
};
const CME_CLOSED = {
  2025: ['2025-01-01', '2025-04-18', '2025-11-27', '2025-12-25'],
  2026: ['2026-01-01', '2026-04-03', '2026-11-26', '2026-12-25'],
  2027: ['2027-01-01', '2027-03-26', '2027-12-24'],
  2028: ['2028-04-14', '2028-12-25'],
};
const CME_EARLY = {
  2025: ['2025-11-28', '2025-12-24', '2025-12-31'],
  2026: ['2026-11-27', '2026-12-24', '2026-12-31'],
  2027: ['2027-11-26'],
  2028: ['2028-11-24'],
};
const FOREX_CLOSED = {
  2025: ['2025-12-25'],
  2026: ['2026-01-01', '2026-12-25'],
  2027: ['2027-01-01', '2027-12-25'],
  2028: ['2028-01-01', '2028-12-25'],
};
const YEARS = [2025, 2026, 2027, 2028];

// Every day of a year that a check answers true for, asked at an hour when the date is the same in every zone the
// checks read (New York, London, the machine's own).
const days = (year, hit, { weekdaysOnly = false, hour = 15 } = {}) => {
  const out = [];
  for (let t = Date.UTC(year, 0, 1, hour); new Date(t).getUTCFullYear() === year; t += 86400000) {
    const d = new Date(t);
    if (weekdaysOnly && (d.getUTCDay() === 0 || d.getUTCDay() === 6)) continue;
    if (hit(d)) out.push(d.toISOString().slice(0, 10));
  }
  return out;
};
const at = (stamp) => new Date(stamp + 'Z');

const TABLES = [
  ['US holidays', US_CLOSED, (y) => days(y, hours.isUSHoliday)],
  ['US early closes', US_EARLY, (y) => days(y, hours.isUSEarlyClose)],
  ['London holidays', UK_CLOSED, (y) => days(y, hours.isUKHoliday, { hour: 12 })],
  // 15:00 UTC on a weekday is inside CME's hours all year, so a closed answer there is a holiday.
  ['CME holidays', CME_CLOSED, (y) => days(y, (d) => !hours.isCommodityMarketOpen(d), { weekdaysOnly: true })],
  ['CME early closes', CME_EARLY, (y) => days(y, hours.isCommodityEarlyClose)],
  ['forex closed days', FOREX_CLOSED, (y) => days(y, hours.isForexClosed, { hour: 12 })],
];

test('each table holds exactly the published days, 2025 to 2028', () => {
  for (const [name, expected, found] of TABLES) {
    for (const year of YEARS) assert.deepEqual(found(year), expected[year], `${name} ${year}`);
  }
});

test('US stocks are closed all day on a holiday and open on the sessions beside it', () => {
  for (const year of [2027, 2028]) {
    for (const day of US_CLOSED[year]) {
      assert.equal(hours.isUSMarketOpen(at(day + 'T15:00:00')), false, day);
      assert.equal(hours.isMarketOpenForPair('AAPL', at(day + 'T15:00:00')), false, day + ' AAPL');
    }
  }
  // The first session of each year, the Friday before an observed Independence Day, the days around Christmas, and
  // New Year's Eve 2027: New Year's Day 2028 is a Saturday and is not observed.
  for (const day of ['2027-01-04', '2027-07-02', '2027-12-23', '2027-12-27', '2027-12-31', '2028-01-03', '2028-12-22', '2028-12-26']) {
    assert.equal(hours.isUSMarketOpen(at(day + 'T15:00:00')), true, day);
  }
});

test('a US early close ends the session at 1:00 PM New York time', () => {
  // [day, the last open minute and the first closed minute in UTC]
  for (const [day, open, closed] of [
    ['2026-11-27', '17:59', '18:00'], ['2026-12-24', '17:59', '18:00'],
    ['2027-11-26', '17:59', '18:00'],
    ['2028-07-03', '16:59', '17:00'], ['2028-11-24', '17:59', '18:00'],
  ]) {
    assert.equal(hours.isUSMarketOpen(at(`${day}T${open}:00`)), true, `${day} ${open}`);
    assert.equal(hours.isUSMarketOpen(at(`${day}T${closed}:00`)), false, `${day} ${closed}`);
    assert.equal(hours.getUSMarketStatus(at(`${day}T${open}:00`)).status, 'early_close', day);
  }
  // A full session beside each: open until 4:00 PM.
  assert.equal(hours.isUSMarketOpen(at('2027-12-23T20:59:00')), true);
  assert.equal(hours.isUSMarketOpen(at('2027-07-02T19:59:00')), true);
  assert.equal(hours.isUSMarketOpen(at('2028-12-22T20:59:00')), true);
});

test('London is closed on its own holidays and open on a US one', () => {
  for (const year of [2027, 2028]) {
    for (const day of UK_CLOSED[year]) assert.equal(hours.isUKMarketOpen(at(day + 'T12:00:00')), false, day);
  }
  for (const day of ['2027-01-18', '2027-07-05', '2027-12-29', '2028-01-04', '2028-07-04']) {
    assert.equal(hours.isUKMarketOpen(at(day + 'T12:00:00')), true, day);
  }
});

test('CME closes on its holidays, trades through the other US holidays and closes early after Thanksgiving', () => {
  for (const year of [2027, 2028]) {
    for (const day of CME_CLOSED[year]) {
      assert.equal(hours.isCommodityMarketOpen(at(day + 'T15:00:00')), false, day);
      assert.equal(hours.isMarketOpenForPair('XAU/USD', at(day + 'T15:00:00')), false, day + ' XAU/USD');
    }
  }
  // The US holidays CME trades through, Thanksgiving Day among them.
  for (const day of ['2027-01-18', '2027-02-15', '2027-05-31', '2027-07-05', '2027-09-06', '2027-11-25', '2028-01-03', '2028-06-19', '2028-07-04', '2028-11-23']) {
    assert.equal(hours.isCommodityMarketOpen(at(day + 'T15:00:00')), true, day);
  }
  for (const day of ['2027-11-26', '2028-11-24']) {
    assert.equal(hours.isCommodityMarketOpen(at(day + 'T18:44:00')), true, day + ' 1:44 PM');
    assert.equal(hours.isCommodityMarketOpen(at(day + 'T18:45:00')), false, day + ' 1:45 PM');
  }
  // New Year's Eve 2027 is a Friday with a regular close at 5:00 PM New York time.
  assert.equal(hours.isCommodityMarketOpen(at('2027-12-31T21:59:00')), true);
  assert.equal(hours.isCommodityMarketOpen(at('2027-12-31T22:00:00')), false);
});

test('forex is closed on Christmas Day and New Year\'s Day', () => {
  for (const day of ['2027-01-01', '2028-12-25']) {
    assert.equal(hours.isForexMarketOpen(at(day + 'T12:00:00')), false, day);
    assert.equal(hours.isMarketOpenForPair('EUR/USD', at(day + 'T12:00:00')), false, day + ' EUR/USD');
  }
  for (const day of ['2027-01-04', '2027-12-27', '2028-01-03', '2028-12-26']) {
    assert.equal(hours.isForexMarketOpen(at(day + 'T12:00:00')), true, day);
  }
});

test('the built chart bundle holds the same days as the source', () => {
  // London's table is not in the bundle: the chart reads London's hours without it, so the build leaves it out.
  const bundle = fs.readFileSync(new URL('lse_terminal/ui/static/chart/chart.js', root), 'utf8');
  for (const table of [US_CLOSED, US_EARLY, CME_CLOSED, CME_EARLY, FOREX_CLOSED]) {
    for (const year of YEARS) {
      for (const day of table[year]) assert.ok(bundle.includes(`"${day}"`), `${day} is missing from chart.js: rebuild the bundle`);
    }
  }
});

test('every table reaches the end of next year', () => {
  // A table that ends this year reads every later holiday as a trading day. This fails a year ahead, so the next
  // year is added from each exchange's published calendar (NYSE, the London Stock Exchange, CME) before it is needed.
  const thisYear = new Date().getUTCFullYear();
  for (const [name, , found] of TABLES) {
    let last = 0;
    for (let year = 2025; year <= thisYear + 3; year++) if (found(year).length) last = year;
    assert.ok(last >= thisYear + 1, `The ${name} table ends in ${last}. Add ${last + 1} to frontend/src/lib/marketHours.ts.`);
  }
});
