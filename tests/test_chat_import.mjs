import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { runInNewContext } from "node:vm";

const window = {};
runInNewContext(readFileSync(new URL("../lse_terminal/ui/static/chat-import.js", import.meta.url), "utf8"), { window });
const { draft, relativeDates, savedPath } = window.ChatImports;

test("a normal Level 3 request preserves exact vendor and library destination", () => {
  const request = draft("Could you import historical Level 3 data from Databento dataset XNAS.ITCH for AAPL last three days into Downloads in its own folder?");
  assert.equal(request.source, "databento");
  assert.equal(request.product, "orders");
  assert.equal(request.dataset, "XNAS.ITCH");
  assert.equal(request.symbol, "AAPL");
  assert.equal(request.folder, "Downloads/AAPL");
  assert.deepEqual(Array.from(relativeDates(request, "2026-12-03")), ["2026-12-01", "2026-12-03"]);
});

test("previous calendar week, yesterday and explicit inclusive dates are distinct", () => {
  const week = draft("Download CME 5-minute candles for ESZ6 last week.");
  assert.equal(week.timeframe, "5m");
  assert.deepEqual(Array.from(relativeDates(week, "2026-12-03")), ["2026-11-23", "2026-11-29"]);
  const day = draft("Please import daily candles for AAPL from Massive yesterday.");
  assert.equal(day.timeframe, "1d");
  assert.deepEqual(Array.from(relativeDates(day, "2026-12-03")), ["2026-12-02", "2026-12-02"]);
  const explicit = draft("Download LSE 1h candles for EUR/USD from 2026-09-04 through 2026-10-04.");
  assert.equal(explicit.symbol, "EUR/USD");
  assert.deepEqual([explicit.start, explicit.end], ["2026-09-04", "2026-10-04"]);
});

test("ambiguous sources remain unresolved and informational or chart questions stay in chat", () => {
  assert.equal(draft("How do I download Level 3 data from Databento?"), null);
  assert.equal(draft("Explain Databento trade data."), null);
  assert.equal(draft("Plot candles for AAPL."), null);
  assert.equal(draft("Download Level 3 data for AAPL.").source, "");
  assert.equal(draft("Import data from CME or Nasdaq.").source, "");
});

test("library path reflects actual storage independent of the logical folder", () => {
  assert.equal(savedPath({ file: "x.csv", folder: "Downloads/AAPL" }, "/opt/private/data"), "/opt/private/data/x.csv");
  assert.equal(savedPath({ file: "x.csv" }, "C:\\Users\\Trader\\AppData\\lse\\data"), "C:\\Users\\Trader\\AppData\\lse\\data\\x.csv");
});

test("OPRA chat imports preserve the exact OCC symbol and native quote format", () => {
  const request = draft("Import market data from Databento OPRA.PILLAR, CBBO-1m for SPY261218C00600000 on 2026-10-01.");
  assert.deepEqual([request.source, request.dataset, request.product, request.schema, request.symbol],
    ["databento", "OPRA.PILLAR", "quotes", "cbbo-1m", "SPY   261218C00600000"]);
  assert.equal(window.ChatImports.canAutoImport(request), true);
});

test("dated Massive stock records resolve the market and preserve the requested product", () => {
  const request = draft("Download income statements for NVDA from Massive last week.");
  assert.deepEqual([request.source, request.dataset, request.product, request.symbol],
    ["massive", "stocks", "income_statements", "NVDA"]);
  assert.equal(request.previousWeek, true);
});

test("L3 timestamps preserve exact UTC seconds and never become whole-day requests", () => {
  const intraday = draft("Import L3 data from Databento dataset XNAS.ITCH for AAPL from 14:30 to 14:31:09 UTC on 2026-10-01.");
  assert.equal(intraday.intraday, true);
  assert.deepEqual([intraday.start, intraday.end], ["2026-10-01T14:30:00Z", "2026-10-01T14:31:09Z"]);
  const full = draft("Download AAPL trades from Massive symbol AAPL 2026-10-01T14:30Z through 2026-10-01T14:35Z.");
  assert.deepEqual([full.start, full.end], ["2026-10-01T14:30:00Z", "2026-10-01T14:35:00Z"]);
});

test("economic calendar is its own dataset with optional event and region", () => {
  const request = draft('Import the economic calendar for region US event "CPI" last week.');
  assert.deepEqual([request.source, request.dataset, request.product, request.region, request.event],
    ["lse", "economic_calendar", "events", "US", "CPI"]);
});

test("guide command preserves English date, UTC seconds and explicit My Data destination", () => {
  const request = draft("Import Databento XNAS.ITCH Level 3 for AAPL on 1 October 2026 from 14:30Z to 14:31Z into Downloads/AAPL");
  assert.deepEqual([request.source, request.dataset, request.product, request.symbol, request.start, request.end, request.folder],
    ["databento", "XNAS.ITCH", "orders", "AAPL", "2026-10-01T14:30:00Z", "2026-10-01T14:31:00Z", "Downloads/AAPL"]);
  assert.equal(window.ChatImports.canAutoImport(request), true);
});

test("ordinary English ranges, positional tickers and lowercase symbols", () => {
  const request = draft("Download AAPL 5-minute candles from Massive between Oct 1, 2026 and 3 October 2026.");
  assert.deepEqual([request.symbol, request.timeframe, request.start, request.end],
    ["AAPL", "5m", "2026-10-01", "2026-10-03"]);
  const lower = draft("Import Nasdaq candles for aapl from 1–3 October 2026.");
  assert.deepEqual([lower.source, lower.symbol, lower.start, lower.end], ["nasdaq", "aapl", "2026-10-01", "2026-10-03"]);
  assert.equal(window.ChatImports.canAutoImport(lower), false);
  const time = draft("Import Databento XNAS.ITCH trades for aapl on Oct 1, 2026 from 14:30 to 14:31 UTC.");
  assert.deepEqual([time.start, time.end], ["2026-10-01T14:30:00Z", "2026-10-01T14:31:00Z"]);
});

test("clock-relative time comes from current UTC and lacks automatic fallback for incomplete dates", () => {
  const now = "2026-12-03T01:02:03.900Z";
  const last = draft("Download Databento XNAS.ITCH Level 3 for AAPL for the last two hours.");
  assert.equal(last.intraday, true);
  assert.deepEqual(Array.from(relativeDates(last, now)), ["2026-12-02T23:02:03Z", "2026-12-03T01:02:03Z"]);
  const invalid = draft("Download Massive trades for AAPL on February 30, 2026.");
  assert.equal(invalid.unresolvedDate, true);
  assert.equal(window.ChatImports.canAutoImport(invalid), false);
  const ambiguous = draft("Download Massive trades for AAPL on 10/1/2026.");
  assert.equal(ambiguous.unresolvedDate, true);
  assert.equal(ambiguous.start, "");
});

test("competing providers are unresolved and folder labels do not become providers", () => {
  assert.equal(draft("Import Level 3 data from Databento or CME for ESZ6.").source, "");
  assert.equal(draft("Import Level 3 data from LSE or Nasdaq for ESZ6.").source, "");
  assert.equal(draft("Import Nasdaq trades via Databento for AAPL.").source, "databento");
  const folder = draft("Import Databento trades for AAPL into Downloads/Massive.");
  assert.deepEqual([folder.source, folder.folder], ["databento", "Downloads/Massive"]);
  const invalid = draft("Import Databento trades for AAPL into Downloads/../AAPL.");
  assert.equal(invalid.unresolvedFolder, true);
  assert.equal(invalid.folder, "");
});

test("raw LSE ticks and public prediction markets retain the requested source and identity", () => {
  const ticks = draft("Download tick data from LSE dataset market:crypto for DOGEUSDT on 2026-12-02");
  assert.equal(ticks.dataset, "market:crypto");
  assert.equal(ticks.symbol, "DOGEUSDT");
  assert.equal(ticks.product, "tick");
  assert.equal(ticks.timeframe, "tick");
  const outcome = draft("Import historical prices from Polymarket symbol 123:987654321 on 2026-12-02");
  assert.equal(outcome.source, "polymarket");
  assert.equal(outcome.dataset, "prediction_markets");
  assert.equal(outcome.symbol, "123:987654321");
  assert.equal(outcome.product, "prices");
});

test("CME settlement, volume and open-interest requests select the contract statistics dataset", () => {
  for (const figure of ["settlement prices", "cleared volume", "open interest", "daily statistics"]) {
    const request = draft(`Import ${figure} from LSE CME for ZNM4 on 2024-03-18`);
    assert.deepEqual([request.source, request.dataset, request.product, request.symbol, request.start, request.end],
      ["cme", "cme_statistics", "statistics", "ZNM4", "2024-03-18", "2024-03-18"]);
    assert.equal(window.ChatImports.canAutoImport(request), true);
  }
  const vendor = draft("Import Databento statistics from dataset GLBX.MDP3 for ZNM4 on 2024-03-18");
  assert.equal(vendor.source, "databento");
  assert.equal(vendor.dataset, "GLBX.MDP3");
});

test("exchange tick requests choose the venue trade stream while explicit quotes retain their identity", () => {
  const venue = draft("Download Nasdaq ticks for AAPL on 2026-12-02");
  assert.deepEqual([venue.source, venue.dataset, venue.product, venue.timeframe], ["nasdaq", "nasdaq", "trades", "tick"]);
  assert.equal(draft("Download tick quotes for AAPL from LSE on 2026-12-02").product, "quotes");
});
