"""The agents' download tool: what it settles for itself when the person did not say it, and what it never does."""
from datetime import date
import json
from pathlib import Path

from fastapi import HTTPException
import pytest

from lse_terminal.engine import agent_import
from lse_terminal.engine.approve_bridge import CAPABILITY_TOOLS
from lse_terminal.engine.lse_global_import import history_problem

TODAY = date(2026, 12, 5)
PRODUCTS = [{"id": "candles", "timeframes": ["1m", "1h", "1d"], "earliest": "2016-12-05"},
            {"id": "tick", "timeframes": ["tick"], "earliest": "2016-12-05"}]
OVERVIEW = {"meta": {"plan_earliest": "2016-12-05", "dataset_info": {
    "market:futures": {"kind": "market", "products": PRODUCTS},
    "market:us_stocks": {"kind": "market", "products": PRODUCTS},
    "market:ca_stocks": {"kind": "market", "products": PRODUCTS},
    "market:forex": {"kind": "market", "products": PRODUCTS[:1]},
    "market:us_options": {"kind": "market", "products": PRODUCTS},
    "market:crypto": {"kind": "market", "products": PRODUCTS},
    "macro:yield": {"kind": "macro", "products": [{"id": "series", "timeframes": [], "earliest": "2016-12-05"}]},
    "reference:cot": {"kind": "reference", "products": [{"id": "reference", "timeframes": [], "earliest": None}]},
}}}
ROWS = {
    "market:forex": [{"symbol": "EUR_USD", "ticker": "EUR/USD", "name": "EUR/USD", "pair_id": "21000000001",
                      "first_tick": "2009-09-25", "last_tick": "2026-12-04", "photo": {"light": "https://x/y.webp"}},
                     {"symbol": "EUR_AUD", "ticker": "EUR/AUD", "name": "EUR/AUD", "pair_id": "21000000003",
                      "first_tick": "2009-09-25", "last_tick": "2026-12-04"}],
    "market:futures": [{"symbol": "GOLD", "name": "Gold Futures", "pair_id": "9000000003",
                        "first_tick": "2010-06-06", "last_tick": "2026-12-04"},
                       {"symbol": "SP500", "name": "S&P 500 Futures", "pair_id": "9000000001",
                        "first_tick": "2010-06-06", "last_tick": "2026-12-04"},
                       {"symbol": "US10Y", "name": "10-Year Treasury Futures", "pair_id": "9000000036",
                        "first_tick": "2010-06-06", "last_tick": "2026-12-04"}],
    "macro:yield": [{"symbol": "US10Y", "name": "US 10Y government bond yield", "first_tick": "2000-01-04",
                     "last_tick": "2026-12-04", "country": "US", "frequency": "daily"}],
    "market:us_stocks": [{"symbol": "GOLD", "name": "Gold.com, Inc. Common Stock", "pair_id": "2000005073",
                          "first_tick": "2014-03-17", "last_tick": "2026-12-04"},
                         {"symbol": "NEWCO", "name": "A new listing", "pair_id": "2000099999",
                          "first_tick": "2026-11-30", "last_tick": "2026-12-04"}],
    "market:ca_stocks": [{"symbol": "NEWCO", "name": "A new listing CDR", "pair_id": "3000099999",
                          "first_tick": "2026-11-30", "last_tick": "2026-12-04"}],
    "market:crypto": [{"symbol": "BTCUSDT", "name": "Bitcoin", "pair_id": "11000000002",
                       "first_tick": "2017-08-17", "last_tick": "2026-12-04"}],
}


class Engine:
    """The engine's import routes as the tool reaches them, recording what was asked."""

    def __init__(self, job=None, busy=0, limited=0, crowded=0, plan_begins=""):
        self.asked, self.posted, self.busy, self.plan_begins = [], [], busy, plan_begins
        self.limited, self.crowded = limited, crowded       # reads, and downloads, refused for the minute's allowance
        self.job = job or {"status": "done", "rows": 1560, "symbol": "EUR_USD", "entry": {
            "symbol": "EUR_USD_1H", "kind": "ohlcv", "folder": "LSE", "file": "EUR_USD_1H.csv", "timeframe": "1h",
            "rows": 1560, "source_symbol": "EUR_USD", "requested_start": "2026-09-06", "requested_end": "2026-12-04"}}

    def __call__(self, path="", query=None, body=None):
        self.asked.append((path, dict(query or {})))
        if path == "":
            return OVERVIEW
        if path == "/catalog":
            if self.limited:
                self.limited -= 1
                raise HTTPException(429, "The LSE request or download allowance was reached. Check Usage and try again later.")
            needle = agent_import._compact(agent_import.catalogue_query(
                query["dataset"].partition(":")[2], query["query"]))
            return {"rows": [row for row in ROWS.get(query["dataset"], [])
                             if needle in agent_import._compact(row["symbol"])
                             or needle in agent_import._compact(row["name"])]}
        if path == "/import":
            if self.crowded:
                self.crowded -= 1
                raise HTTPException(429, "The LSE request or download allowance was reached. Check Usage and try again later.")
            if self.busy:
                self.busy -= 1
                raise HTTPException(409, "An LSE import is already running. Wait for it to finish.")
            if self.plan_begins and body["start"] < self.plan_begins:
                self.refused = getattr(self, "refused", 0) + 1
                raise HTTPException(403, history_problem(self.plan_begins, free=True).message)
            self.posted.append(dict(body))       # as it was posted: the tool may ask again with another day
            return {"job_id": "job1"}
        if path == "/import/job1":
            return dict(self.job)
        raise HTTPException(404, "no such import job")


@pytest.fixture(autouse=True)
def nothing_remembered():
    agent_import._kept.clear()
    yield
    agent_import._kept.clear()


def run(args, engine=None, **more):
    engine = engine or Engine()
    more.setdefault("sleep", lambda seconds: None)
    out = agent_import.run(args, engine, today=TODAY, saved_path=lambda file: "/library/" + file, **more)
    return out, engine


def test_a_symbol_alone_is_enough_the_rest_is_the_windows_own_defaults():
    out, engine = run({"symbol": "EUR/USD"})
    assert engine.posted == [{"source": "lse", "dataset": "market:forex", "symbol": "EUR_USD", "product": "candles",
                              "timeframe": "1h", "start": "2026-09-06", "end": "2026-12-04", "folder": "LSE"}]
    # A key's requests are paced (a second apart on the free plan): the spelling names the market, so the listing is
    # read with one request and the overview is not asked for at all.
    assert [path for path, _ in engine.asked if path in ("", "/catalog")] == ["/catalog"]
    assert out["status"] == "done"
    assert out["saved"] == {"dataset_name": "EUR_USD_1H", "instrument": "EUR_USD", "rows": 1560, "kind": "ohlcv",
                            "timeframe": "1h", "from": "2026-09-06", "to": "2026-12-04", "folder": "My Data / LSE",
                            "file": "/library/EUR_USD_1H.csv"}
    # What was chosen for the person is said back, so that the agent can say it.
    assert set(out["chosen"]) == {"dates", "timeframe", "listing"}
    assert "photo" not in out["chosen"]["listing"] and out["chosen"]["listing"]["name"] == "EUR/USD"


def test_nothing_named_takes_the_instrument_on_the_chart_and_says_so():
    out, engine = run({}, chart={"symbol": "BTC/USD"})
    assert engine.posted[0]["dataset"] == "market:crypto" and engine.posted[0]["symbol"] == "BTCUSDT"
    assert "chart" in out["chosen"]["instrument"]
    # No chart either: the agent is told to choose one itself, not to ask the person.
    out, engine = run({})
    assert out["status"] == "not_downloaded" and not engine.posted
    assert "SP500.F" in out["next"] and "Do not ask them" in out["next"]


def test_what_the_person_named_is_kept_as_named():
    out, engine = run({"symbol": "EUR/USD", "timeframe": "1d", "from": "2026-01-01", "to": "2026-06-30",
                       "folder": "Downloads/EUR"})
    assert (engine.posted[0]["timeframe"], engine.posted[0]["start"], engine.posted[0]["end"],
            engine.posted[0]["folder"]) == ("1d", "2026-01-01", "2026-06-30", "Downloads/EUR")
    assert set(out["chosen"]) == {"listing"}
    _, engine = run({"symbol": "EUR/USD", "from": "2026-11-01"})        # one date named: the other is the latest day
    assert (engine.posted[0]["start"], engine.posted[0]["end"]) == ("2026-11-01", "2026-12-04")
    _, engine = run({"symbol": "EUR/USD", "to": "2026-03-31"})          # the end named: ninety days up to it
    assert (engine.posted[0]["start"], engine.posted[0]["end"]) == ("2026-01-01", "2026-03-31")


def test_event_level_data_is_one_day_where_candles_are_ninety():
    _, engine = run({"symbol": "BTC/USD", "product": "tick"})
    assert (engine.posted[0]["product"], engine.posted[0]["start"], engine.posted[0]["end"]) == (
        "tick", "2026-12-04", "2026-12-04")
    assert agent_import.window("", "", {"last_tick": "2026-12-04"}, "", TODAY, "orders") == ("2026-12-04", "2026-12-04")


def test_the_window_never_begins_before_the_instrument_or_the_plan_and_never_ends_after_today():
    assert agent_import.window("", "", {"first_tick": "2026-11-30", "last_tick": "2026-12-04"}, "2016-12-05",
                               TODAY) == ("2026-11-30", "2026-12-04")
    assert agent_import.window("", "", {"first_tick": "2000-01-03", "last_tick": "2027-06-01"}, "2016-12-05",
                               TODAY) == ("2026-09-07", "2026-12-05")
    assert agent_import.window("", "", {}, "", TODAY) == ("2026-09-07", "2026-12-05")
    with pytest.raises(HTTPException):
        agent_import.window("2026-12-01T14:30:00Z", "", {}, "", TODAY)


def test_a_symbol_is_read_as_the_charts_write_it():
    offered = agent_import.markets(OVERVIEW)
    assert agent_import.likely("EUR/USD", offered)[0] == "market:forex"
    assert agent_import.likely("eurusd", offered)[0] == "market:forex"
    assert agent_import.likely("SP500.F", offered) == ["market:futures"]
    assert agent_import.likely("AAPL", offered) == ["market:us_stocks"]      # the plain ticker is the US listing
    assert agent_import.likely("SPY   261218C00600000", offered) == ["market:us_options"]
    assert agent_import.same_instrument("futures", {"symbol": "SP500"}, "SP500.F")
    assert agent_import.same_instrument("forex", {"symbol": "EUR_USD", "ticker": "EUR/USD"}, "eurusd")
    assert agent_import.same_instrument("crypto", {"symbol": "BTCUSDT"}, "BTC/USD")
    assert not agent_import.same_instrument("forex", {"symbol": "EUR_AUD", "ticker": "EUR/AUD"}, "EUR/USD")
    assert not agent_import.same_instrument("us_stocks", {"symbol": "AAPB"}, "AAPL")


def test_an_instrument_is_never_guessed():
    out, engine = run({"symbol": "NOTLISTED"})
    assert out["status"] == "not_downloaded" and not engine.posted and "do not download another" in out["next"]
    out, engine = run({"symbol": "NEWCO"})          # in no chart directory, and listed in two markets
    assert out["status"] == "not_downloaded" and "more than once" in out["why"] and not engine.posted
    assert {row["dataset"] for row in out["listings"]} == {"market:us_stocks", "market:ca_stocks"}
    assert all("pair_id" in row for row in out["listings"])
    out, engine = run({"symbol": "NEWCO", "dataset": "market:ca_stocks"})      # the agent's choice settles it
    assert (engine.posted[0]["dataset"], engine.posted[0]["symbol"]) == ("market:ca_stocks", "NEWCO") and out["status"] == "done"
    assert out["chosen"]["listing"]["pair_id"] == "3000099999"
    out, engine = run({"symbol": "GOLD", "dataset": "market:futures"})          # a named dataset is never left
    assert out["chosen"]["listing"]["name"] == "Gold Futures" and "pair_id" not in engine.posted[0]
    out, engine = run({"symbol": "GOLD", "dataset": "market:futures", "pair_id": "9000000003"})
    assert engine.posted[0]["pair_id"] == "9000000003"          # the agent's own choice of a listing is sent on


def test_a_search_with_no_dataset_reads_the_charts_own_list_and_asks_the_archive_nothing():
    out, engine = run({"action": "search", "query": "gold"})
    assert engine.asked == []                # the list is on this computer: a key's requests are not spent on it
    assert (out["rows"][0]["dataset"], out["rows"][0]["symbol"]) == ("market:us_stocks", "GOLD")
    assert ("market:futures", "GOLD.F") in [(row["dataset"], row["symbol"]) for row in out["rows"][:4]]
    out, _ = run({"action": "search", "query": "s&p 500"})          # the future before the funds that carry its name
    assert out["rows"][0]["symbol"] == "SP500.F"
    out, _ = run({"action": "search", "query": "eurusd"})
    assert ("market:forex", "EUR/USD") in [(row["dataset"], row["symbol"]) for row in out["rows"]]
    assert "macro:yield" in out["note"]      # where the yields are is said with every answer
    # A name no chart lists is looked for in the archive: every market but the options, and the yields.
    out, engine = run({"action": "search", "query": "NEWCO"})
    assert [(row["dataset"], row["symbol"]) for row in out["rows"]] == [
        ("market:us_stocks", "NEWCO"), ("market:ca_stocks", "NEWCO")]
    asked = [query.get("dataset") for path, query in engine.asked if path == "/catalog"]
    assert "macro:yield" in asked and "market:us_options" not in asked
    out, _ = run({"action": "search", "dataset": "market:forex", "query": "EUR"})
    assert [row["symbol"] for row in out["rows"]] == ["EUR_USD", "EUR_AUD"] and "photo" not in out["rows"][0]
    with pytest.raises(HTTPException):
        run({"action": "search", "source": "cme", "query": "ES"})


def test_a_name_with_its_kind_said_and_a_symbol_misspelt_still_reach_the_listing():
    # "S&P 500 index" is in the names of a handful of funds; without the word that says a kind, the future is found.
    out, engine = run({"action": "search", "query": "S&P 500 index"})
    assert (out["rows"][0]["dataset"], out["rows"][0]["symbol"]) == ("market:futures", "SP500.F") and not engine.asked
    out, engine = run({"action": "search", "query": "tesla stock"})
    assert any(row["symbol"] == "TSLA" and row["dataset"] == "market:us_stocks" for row in out["rows"]) and not engine.asked
    # A symbol nothing is written as (a sample dataset's name, taken for one) is answered with the nearest spellings.
    out, engine = run({"symbol": "SPX500", "timeframe": "1d"})
    assert out["status"] == "not_downloaded" and not engine.posted and "nearest spellings" in out["why"]
    assert {"dataset": "market:futures", "symbol": "SP500.F", "name": "S&P 500 Futures"} in out["listings"]
    out, engine = run({"symbol": "QQQQZZZZ9"})
    assert out["status"] == "not_downloaded" and out["listings"] == [] and "nearest" not in out["why"]


def test_plain_words_find_a_series_and_a_search_that_smells_of_a_yield_offers_the_yields():
    """"The US 10 year government bond yield" cost five rounds: the archive writes it "US 10Y government bond yield"."""
    out, engine = run({"action": "search", "dataset": "macro:yield", "query": "US 10 year government bond yield"})
    assert [row["symbol"] for row in out["rows"]] == ["US10Y"]
    out, engine = run({"action": "search", "query": "US 10 year yield"})
    assert (out["rows"][0]["dataset"], out["rows"][0]["symbol"]) == ("macro:yield", "US10Y")
    out, engine = run({"action": "search", "dataset": "macro:yield", "query": "german 10 year"})      # no such words: what holds one of them
    assert [row["symbol"] for row in out["rows"]] == ["US10Y"] and "No series holds all of those words" in out["note"]


def test_discover_answers_in_a_few_lines_a_dataset():
    out, engine = run({"action": "discover"})
    assert out["groups"] == []       # the stand-in overview names no groups
    whole = dict(OVERVIEW, meta=dict(OVERVIEW["meta"], groups=[["Market history", ["market:forex", "market:futures"]], ["Economic data", ["macro:yield"]],
                                                              ["Calendar", ["economic_calendar"]], ["Terminal symbols", ["fx", "stocks"]]],
                                     archive_products={"economic_calendar": ["events"]}, timeframes=["1m", "1h", "1d"]),
                 usage={"plan": "free", "rows": {"per_day": 12500000}, "weekly": {"allowance_bytes": 1}})
    engine = Engine()
    real = engine.__call__
    out = agent_import.run({"action": "discover"}, lambda path="", query=None, body=None: whole if path == "" else real(path, query, body),
                           today=TODAY, account="another connection")       # (the first answer is remembered for its own)
    assert [(group["group"], [(entry["dataset"], entry["products"]) for entry in group["datasets"]]) for group in out["groups"]] == [
        ("Market history", [("market:forex", ["candles"]), ("market:futures", ["candles", "tick"])]),
        ("Economic data", [("macro:yield", ["series"])]),
        ("Calendar", [("economic_calendar", ["events"])])]      # the charts' older symbol classes are left out
    assert out["candle_timeframes"] == ["1m", "1h", "1d"] and out["plan"]["name"] == "free" and out["plan"]["history_from"] == "2016-12-05"
    assert len(json.dumps(out)) < 1500
    # Another source's discover, and a dataset's own, are passed on as they are.
    assert agent_import.run({"action": "discover", "dataset": "market:forex"}, engine, today=TODAY, account="a third") == OVERVIEW


def test_what_a_running_download_says_of_itself_is_handed_on():
    said = []
    states = iter([{"status": "exporting", "detail": "Reading available data"}, {"status": "exporting", "detail": "Downloaded 1,200 of 4,000 bytes"},
                   {"status": "exporting", "detail": "Downloaded 1,200 of 4,000 bytes"}, {"status": "done", "detail": "Imported 5 rows", "rows": 5, "entry": {"symbol": "X", "rows": 5}}])
    engine = Engine()
    real = engine.__call__
    slept = []
    out = agent_import.run({"symbol": "EUR/USD"}, lambda path="", query=None, body=None: next(states) if path == "/import/job1" else real(path, query, body),
                           today=TODAY, sleep=slept.append, progress=lambda job_id, job: said.append((job_id, job["detail"])))
    assert said == [("job1", "Reading available data"), ("job1", "Downloaded 1,200 of 4,000 bytes"), ("job1", "Imported 5 rows")]
    assert out["status"] == "done" and slept[:2] == [0.4, 0.6000000000000001]       # looked at soon, then less often


def test_one_symbol_in_two_places_is_the_agents_to_choose_never_the_tools():
    """Asked for "the US 10 year yield", a model named US10Y: the future carries that symbol too, and was saved."""
    out, engine = run({"symbol": "US10Y"})
    assert out["status"] == "not_downloaded" and "more than once" in out["why"] and not engine.posted
    assert {(row["dataset"], row["name"]) for row in out["listings"]} == {
        ("market:futures", "10-Year Treasury Futures"), ("macro:yield", "US 10Y government bond yield")}
    # Named with its dataset, the series' own last day ends the dates that were left out (a day past it is refused).
    out, engine = run({"symbol": "US10Y", "dataset": "macro:yield"})
    assert engine.posted == [{"source": "lse", "dataset": "macro:yield", "symbol": "US10Y", "product": "series",
                              "timeframe": "1h", "start": "2016-12-05", "end": "2026-12-04", "folder": "LSE"}]
    assert out["chosen"]["listing"]["name"] == "US 10Y government bond yield"
    with pytest.raises(HTTPException) as refused:
        run({"dataset": "macro:yield"}, chart={"symbol": "EUR/USD"})           # a chart's instrument is no series
    assert "Name the series" in refused.value.detail
    # A listing named whole is still read: a pair_id that is not that symbol's downloads nothing.
    out, engine = run({"symbol": "GOLD", "dataset": "market:futures", "pair_id": "1"})
    assert out["status"] == "not_downloaded" and not engine.posted


def test_a_minutes_allowance_is_waited_out_and_never_read_as_no_such_instrument():
    slept = []
    out, engine = run({"symbol": "EUR/USD"}, Engine(limited=2, crowded=2), sleep=slept.append)
    assert out["status"] == "done" and len(engine.posted) == 1
    assert slept.count(agent_import.RETRY_SECONDS) == 4
    ticks = iter(range(0, 10_000, 30))
    with pytest.raises(HTTPException) as refused:          # still refused when the wait is over: said, not guessed
        run({"symbol": "NEWCO"}, Engine(limited=999), clock=lambda: next(ticks))
    assert refused.value.status_code == 429


def test_what_was_read_a_moment_ago_is_not_asked_for_again():
    engine = Engine()
    run({"symbol": "EUR/USD"}, engine, account="a")
    first = len([1 for path, _ in engine.asked if path in ("", "/catalog")])
    run({"symbol": "EUR/USD", "timeframe": "1d"}, engine, account="a")
    assert len([1 for path, _ in engine.asked if path in ("", "/catalog")]) == first
    assert len(engine.posted) == 2
    run({"symbol": "EUR/USD"}, engine, account="b")            # another connection's reads are its own
    assert len([1 for path, _ in engine.asked if path in ("", "/catalog")]) == 2 * first
    late = iter([0.0, 0.0] + [float(agent_import.KEEP_SECONDS + 1)] * 50)
    agent_import._kept.clear()
    run({"symbol": "EUR/USD"}, engine, account="c", clock=lambda: 0.0)
    again = len(engine.asked)
    run({"symbol": "EUR/USD"}, engine, account="c", clock=lambda: float(agent_import.KEEP_SECONDS + 1))
    assert len([1 for path, _ in engine.asked[again:] if path in ("", "/catalog")]) == first      # two minutes on, asked afresh


def test_a_download_already_running_is_waited_for_and_a_long_one_is_left_to_finish():
    out, engine = run({"symbol": "EUR/USD"}, Engine(busy=2))
    assert out["status"] == "done" and len(engine.posted) == 1
    ticks = iter(range(0, 10_000, 30))
    with pytest.raises(HTTPException) as refused:
        run({"symbol": "EUR/USD"}, Engine(busy=99), clock=lambda: next(ticks))
    assert refused.value.status_code == 409
    ticks = iter(range(0, 10_000, 30))
    out, _ = run({"symbol": "EUR/USD"}, Engine(job={"status": "exporting", "detail": "Reading available data"}),
                 clock=lambda: next(ticks))
    assert out["status"] == "exporting" and "job_id" in out["note"]
    out, _ = run({"job_id": "job1"})
    assert out["status"] == "done" and out["saved"]["rows"] == 1560


def test_a_failure_is_told_in_the_engines_words_and_a_vendors_charge_is_the_persons_to_approve():
    out, _ = run({"symbol": "EUR/USD"}, Engine(job={"status": "failed", "error": "No rows in that range."}))
    assert out == {"job_id": "job1", "status": "failed", "error": "No rows in that range.",
                   "chosen": out["chosen"]}
    out, _ = run({"job_id": "job1"}, Engine(job={"status": "failed", "error": "Approve the quoted amount.",
                                                 "error_status": 402}))
    assert "approves the quoted amount" in out["note"]


def test_other_sources_need_their_dataset_and_reference_sets_need_no_symbol():
    with pytest.raises(HTTPException) as refused:
        run({"source": "databento", "symbol": "AAPL"})
    assert "discover" in refused.value.detail
    _, engine = run({"source": "cme", "dataset": "cme", "symbol": "ESZ6", "product": "trades",
                     "from": "2026-12-01", "to": "2026-12-02"})
    assert engine.posted[0]["folder"] == "LSE" and engine.posted[0]["timeframe"] == "1h"
    _, engine = run({"dataset": "reference:cot"})
    assert engine.posted[0]["symbol"] == "" and engine.posted[0]["dataset"] == "reference:cot"
    out, engine = run({"dataset": "economic_calendar", "region": "US", "event": "CPI"})
    assert (engine.posted[0]["product"], engine.posted[0]["region"], engine.posted[0]["event"]) == ("events", "US", "CPI")
    # The calendar holds what is to come: with no dates, the last ninety days and the next thirty.
    assert (engine.posted[0]["start"], engine.posted[0]["end"]) == ("2026-09-06", "2027-01-04")
    assert "30 to come" in out["chosen"]["dates"]
    assert agent_import.calendar_window("2026-12-07", "2026-12-11", today=TODAY) == ("2026-12-07", "2026-12-11")
    assert agent_import.calendar_window("2020-01-01", "", today=TODAY) == ("2020-01-01", "2020-12-31")      # a year at most
    assert agent_import.calendar_window("2026-11-01", "", today=TODAY) == ("2026-11-01", "2027-01-04")
    assert agent_import.calendar_window("2027-06-01", "", today=TODAY) == ("2027-06-01", "2027-07-01")
    assert agent_import.calendar_window("", "2020-03-31", today=TODAY) == ("2020-01-01", "2020-03-31")
    for dates in ({"from": "next monday"}, {"to": "friday"}, {"from": "2026-13-01", "to": "2026-13-05"}):
        for more in ({"dataset": "economic_calendar"}, {"symbol": "EUR/USD"}):
            if more.get("symbol") and len(dates) == 2:
                continue        # both dates named for an instrument go to the engine as they are: it says what is wrong
            with pytest.raises(HTTPException) as refused:
                run({**more, **dates})
            assert refused.value.status_code == 400 and "YYYY-MM-DD" in refused.value.detail
    out, engine = run({"dataset": "macro:yield", "symbol": "US10Y"})          # a series is small: ten years of it
    assert (engine.posted[0]["product"], engine.posted[0]["start"], engine.posted[0]["end"]) == (
        "series", "2016-12-05", "2026-12-04")
    assert "ten years" in out["chosen"]["dates"]
    assert agent_import.window("", "", {"first_tick": "2000-01-04"}, "2010-01-01", TODAY, "series")[0] == "2016-12-05"


def test_dates_that_reach_back_before_the_plan_get_what_the_plan_has_and_the_reason():
    engine = Engine(plan_begins="2016-12-05")
    out, _ = run({"dataset": "macro:yield", "symbol": "US10Y", "from": "2016-12-04", "to": "2026-12-04"}, engine)
    assert out["status"] == "done" and engine.refused == 1
    assert (engine.posted[0]["start"], engine.posted[0]["end"]) == ("2016-12-05", "2026-12-04")
    said = out["chosen"]["dates"]
    assert said.startswith("from 2016-12-05 where 2016-12-04 was asked.") and "Free LSE plan includes the last 10 years" in said and "/pricing" in said
    # Dates wholly before the plan's first day are not swapped for others: the engine's refusal stands.
    engine = Engine(plan_begins="2016-12-05")
    with pytest.raises(HTTPException) as refused:
        run({"symbol": "EUR/USD", "timeframe": "1m", "from": "2015-01-05", "to": "2015-01-09"}, engine)
    assert refused.value.status_code == 403 and "first eligible date is 2016-12-05" in refused.value.detail and not engine.posted
    # and a refusal that goes on is not asked for a third time
    stubborn = Engine(plan_begins="2016-12-05")
    stubborn_call = stubborn.__call__
    def always(path="", query=None, body=None):
        if path == "/import":
            raise HTTPException(403, history_problem("2016-12-05", free=True).message)
        return stubborn_call(path, query, body)
    with pytest.raises(HTTPException):
        agent_import.run({"symbol": "EUR/USD", "from": "2010-01-01", "to": "2026-12-04"}, always, today=TODAY, sleep=lambda seconds: None)
    # What the plan has of the dates may still be more than one download holds: both things are said.
    wide = Engine(plan_begins="2016-12-05")
    wide_call = wide.__call__
    def too_wide(path="", query=None, body=None):
        if path == "/import" and body["start"] >= "2016-12-05":
            raise HTTPException(413, "This selection would read 3,674,883 rows and your LSE plan allows 2,500,000 rows in one download. Choose shorter dates.")
        return wide_call(path, query, body)
    with pytest.raises(HTTPException) as refused:
        agent_import.run({"symbol": "EUR/USD", "timeframe": "1d", "from": "2010-01-01", "to": "2026-12-04"}, too_wide, today=TODAY, sleep=lambda seconds: None)
    assert refused.value.status_code == 413 and refused.value.detail.startswith("This selection would read 3,674,883 rows")
    assert "(Asked for 2016-12-05 to 2026-12-04: from 2016-12-05 where 2010-01-01 was asked." in refused.value.detail


def test_dates_that_reach_past_a_series_own_days_get_the_days_it_has():
    """A model told today's date asks for "the last ten years to today"; a series ends on its last value's day
    (the engine: "Choose available dates between 2000-01-04 and 2026-11-25, inclusive.")."""
    def series(first, last, plan_begins=""):
        engine = Engine(plan_begins=plan_begins)
        real = engine.__call__
        def call(path="", query=None, body=None):
            if path == "/import" and not (plan_begins and body["start"] < plan_begins) and not first <= body["start"] <= body["end"] <= last:
                engine.refused = getattr(engine, "refused", 0) + 1
                raise HTTPException(422, f"Choose available dates between {first} and {last}, inclusive.")
            return real(path, query, body)
        return engine, call
    ask = lambda call, start, end: agent_import.run({"dataset": "macro:yield", "symbol": "US10Y", "from": start, "to": end}, call,
                                                    today=TODAY, sleep=lambda seconds: None)
    engine, call = series("2000-01-04", "2026-11-25")
    out = ask(call, "2016-12-05", "2026-12-05")
    assert out["status"] == "done" and (engine.posted[0]["start"], engine.posted[0]["end"]) == ("2016-12-05", "2026-11-25")
    assert out["chosen"]["dates"] == ("2016-12-05 to 2026-11-25: what it has of the 2016-12-05 to 2026-12-05 asked for "
                                      "(its days run from 2000-01-04 to 2026-11-25).")
    engine, call = series("2000-01-04", "2026-11-25")
    ask(call, "1990-01-01", "2030-01-01")                   # past both ends
    assert (engine.posted[0]["start"], engine.posted[0]["end"]) == ("2000-01-04", "2026-11-25")
    # Before the plan's first day and past the series' last: both are fitted, and both are said.
    engine, call = series("2016-12-05", "2026-11-25", plan_begins="2016-12-05")
    out = ask(call, "2010-01-01", "2026-12-05")
    assert (engine.posted[0]["start"], engine.posted[0]["end"]) == ("2016-12-05", "2026-11-25")
    assert "where 2010-01-01 was asked" in out["chosen"]["dates"] and "what it has of the 2016-12-05 to 2026-12-05 asked for" in out["chosen"]["dates"]
    # Dates that touch none of its days are not swapped for others; and a refusal that goes on is not asked for again.
    engine, call = series("2000-01-04", "2026-11-25")
    with pytest.raises(HTTPException) as refused:
        ask(call, "1990-01-01", "1995-12-31")
    assert refused.value.status_code == 422 and engine.refused == 1 and not engine.posted
    stubborn = Engine()
    stubborn_call = stubborn.__call__
    def always(path="", query=None, body=None):
        if path == "/import":
            raise HTTPException(422, "Choose available dates between 2000-01-04 and 2026-11-25, inclusive.")
        return stubborn_call(path, query, body)
    with pytest.raises(HTTPException) as refused:
        ask(always, "2016-12-05", "2026-12-05")
    assert "(Asked for 2016-12-05 to 2026-11-25:" in refused.value.detail
    # The words are the engine's own.
    source = (Path(agent_import.__file__).parent / "macro_import.py").read_text(encoding="utf-8")
    assert 'f"Choose available dates between {earliest} and {last}, inclusive."' in source


def test_the_latest_day_of_an_exchanges_trades_is_the_last_day_that_holds_any():
    """An exchange's directory says no last day, so the latest day begins at today: on a Saturday that is empty."""
    def exchange(last_day):
        engine = Engine()
        real = engine.__call__
        def call(path="", query=None, body=None):
            if path == "/import/job1":
                day = engine.posted[-1]["start"]
                if day > last_day:
                    return {"status": "failed", "error": "No data is stored for this instrument and range.", "error_status": 404}
                return {"status": "done", "rows": 9, "entry": {"symbol": "ESZ6_TRADES", "rows": 9, "requested_start": day, "requested_end": day}}
            return real(path, query, body)
        return engine, call
    engine, call = exchange("2026-12-04")
    out = agent_import.run({"source": "cme", "dataset": "cme", "symbol": "ESZ6", "product": "trades"}, call, today=TODAY, sleep=lambda seconds: None)
    assert [body["start"] for body in engine.posted] == ["2026-12-05", "2026-12-04"] and engine.posted[-1]["end"] == "2026-12-04"
    assert out["status"] == "done" and out["chosen"]["dates"].startswith("the latest day it has, 2026-12-04") and "error_status" not in out
    # A contract that expired years ago: a week of days is tried and no more, and the agent is told to name the dates.
    engine, call = exchange("2016-12-16")
    out = agent_import.run({"source": "cme", "dataset": "cme", "symbol": "ESZ6", "product": "trades"}, call, today=TODAY, sleep=lambda seconds: None)
    assert len(engine.posted) == agent_import.EMPTY_DAYS and engine.posted[-1]["start"] == "2026-11-29"
    assert out["status"] == "failed" and "Name the dates" in out["note"] and "error_status" not in out
    # Dates the person named are theirs: an empty day is said, never swapped for another.
    engine, call = exchange("2026-12-04")
    out = agent_import.run({"source": "cme", "dataset": "cme", "symbol": "ESZ6", "product": "trades", "from": "2026-12-05", "to": "2026-12-05"},
                           call, today=TODAY, sleep=lambda seconds: None)
    assert len(engine.posted) == 1 and out["status"] == "failed" and "note" not in out
    # and candles, whose ninety days hold the empty ones, are asked for once
    engine, call = exchange("2026-12-04")
    agent_import.run({"source": "cme", "dataset": "cme", "symbol": "ESZ6"}, call, today=TODAY, sleep=lambda seconds: None)
    assert len(engine.posted) == 1 and (engine.posted[0]["start"], engine.posted[0]["end"]) == ("2026-09-07", "2026-12-05")


def test_a_saved_calendar_is_said_in_days_and_a_running_download_is_not_waited_for():
    job = {"status": "done", "rows": 520, "entry": {"symbol": "WORLD_EVENTS", "kind": "archive", "folder": "LSE", "file": "WORLD_EVENTS.csv",
                                                    "rows": 520, "source_symbol": "WORLD", "requested_end_inclusive": False,
                                                    "requested_start": "2026-12-07T00:00:00+00:00", "requested_end": "2026-12-12T00:00:00+00:00"}}
    out, _ = run({"dataset": "economic_calendar", "from": "2026-12-07", "to": "2026-12-11"}, Engine(job))
    assert (out["saved"]["from"], out["saved"]["to"], out["saved"]["rows"]) == ("2026-12-07", "2026-12-11", 520)
    # An instant that is not midnight, and an end that is included, are left as they are.
    assert agent_import._span({"requested_start": "2026-12-01T14:30:00+00:00", "requested_end": "2026-12-02T15:00:00+00:00",
                               "requested_end_inclusive": False}) == ("2026-12-01T14:30:00+00:00", "2026-12-02T15:00:00+00:00")
    assert agent_import._span({"requested_start": "2026-09-06", "requested_end": "2026-12-04", "requested_end_inclusive": True}) == ("2026-09-06", "2026-12-04")
    out, _ = run({"symbol": "EUR/USD"}, Engine({"status": "exporting", "detail": "Downloaded 2 of 9 files"}), wait=0)
    assert out["status"] == "exporting" and "Do not wait for it" in out["note"] and "says so in this chat" in out["note"]


def test_the_tools_own_words_tell_the_agent_to_do_it():
    tool = next(tool for tool in CAPABILITY_TOOLS if tool["name"] == "import_lse_data")
    words = tool["description"]
    assert "do not ask them to confirm" in words and "do not send" in words and "them to a form" in words
    assert "do not ask which instrument" in words and "choose it yourself" in words
    assert "Never swap a source or a kind of data" in words
    assert "economic_calendar" in words and "do not wait for it" in words
    # The old words made every agent stop and ask.
    assert "Submit only after" not in words and "Ask before" not in words
    assert not tool["inputSchema"].get("required")
    source = (Path(agent_import.__file__).parent / "server.py").read_text(encoding="utf-8")
    branch = source[source.index('if name == "import_lse_data":'):source.index("# ── the web ──")]
    assert "agent_import.run(" in branch and 'ctx.get("symbol")' in branch
    # What it tells the page of a download names the model's own call and carries the whole of what was saved;
    # one that outlasts the call is said to go on, and is watched to its end.
    assert '_turns.CALL.get()' in branch and '"saved": saved' in branch and 'progress(job_id, done, still=True)' in branch
    assert '"type": "download_failed"' in branch and "agent_import._report(job, job_id, saved_path)" in branch


def test_a_cli_agents_card_says_what_was_asked_for():
    from lse_terminal.backtest.contract import parse_run_pin  # noqa: F401  (the engine imports cleanly here)
    source = (Path(agent_import.__file__).parent / "server.py").read_text(encoding="utf-8")
    start = source.index("    def _ai_tool_detail(name, tool_input):")
    scope = {}
    exec("def make():\n" + source[start:source.index("    # ── Checkpoints", start)] + "    return _ai_tool_detail\n", scope)
    detail = scope["make"]()
    assert detail("import_lse_data", {"symbol": "EUR/USD", "timeframe": "1h"}) == "EUR/USD · 1h"
    assert detail("mcp__lse_terminal__import_lse_data", {}) == "The chart's instrument"
    assert detail("import_lse_data", {"action": "search", "query": "gold"}) == "Search gold"
    assert detail("import_lse_data", {"symbol": "AAPL", "product": "tick", "from": "2026-12-01", "to": "2026-12-02"}) == \
        "AAPL · tick · 2026-12-01 to 2026-12-02"
    assert detail("import_lse_data", {"job_id": "abc"}) == "Checking the download"
    assert detail("Bash", {"command": "ls"}) == "ls" and detail("x", None) == ""


def test_the_bridge_hands_the_engines_reason_to_the_agent(monkeypatch, capsys):
    """ChatGPT and Claude reach the engine's tools through the bridge. A refusal used to reach them as
    "HTTP Error 400: Bad Request", with the engine's reason dropped."""
    import io
    import sys
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from lse_terminal.engine import approve_bridge

    asked, menus = [], []
    # The menu as the engine has it: the bridge's own, with what only the engine knows written into lse_data.
    live = [dict(tool, description="the data server's tools as they are today") if tool["name"] == "lse_data" else tool
            for tool in approve_bridge.CAPABILITY_TOOLS]

    class Engine(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if self.path == "/api/ai/tool-menu":        # asked once, when the agent lists its tools
                menus.append(body)
                answer, refused = json.dumps({"tools": live} if len(menus) == 1 else {"detail": "no"}).encode(), len(menus) > 1
            else:
                asked.append(body)
                refused = not body["args"]
                answer = json.dumps({"detail": "Name the dataset: action=discover lists this source's datasets."}
                                    if refused else {"status": "done"}).encode()
            self.send_response(400 if refused else 200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(answer)))
            self.end_headers()
            self.wfile.write(answer)

        def log_message(self, *args):
            pass
    server = HTTPServer(("127.0.0.1", 0), Engine)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        calls = [{"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                 {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "import_lse_data", "arguments": {}}},
                 {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                  "params": {"name": "import_lse_data", "arguments": {"symbol": "EUR/USD"}}},
                 {"jsonrpc": "2.0", "id": 4, "method": "tools/list"}]
        monkeypatch.setattr(sys, "stdin", io.StringIO("".join(json.dumps(call) + "\n" for call in calls)))
        assert approve_bridge.main(server.server_address[1], "token", "tools") == 0
    finally:
        server.shutdown()
    listed, refused, done, fallback = (json.loads(line)["result"] for line in capsys.readouterr().out.splitlines())
    menu = next(tool for tool in listed["tools"] if tool["name"] == "import_lse_data")
    assert "do not ask them to confirm" in menu["description"]          # the menu a CLI agent reads is this one
    # ... as the engine gives it (the data server's present tools); the bridge's own list when the engine gives none
    assert next(tool for tool in listed["tools"] if tool["name"] == "lse_data")["description"] == "the data server's tools as they are today"
    # (without the engine nothing says which of the Terminal's actions there are: terminal is not offered)
    assert fallback["tools"] == [t for t in approve_bridge.CAPABILITY_TOOLS if t["name"] != "terminal"]
    assert menus == [{"token": "token"}] * 2
    assert refused == {"content": [{"type": "text", "text": "tool failed: Name the dataset: action=discover lists "
                                    "this source's datasets."}], "isError": True}
    assert done == {"content": [{"type": "text", "text": '{"status": "done"}'}]}
    assert [call["args"] for call in asked] == [{}, {"symbol": "EUR/USD"}]


def test_dates_past_the_end_of_a_connected_vendors_archive_get_what_it_has(monkeypatch):
    # "The last 30 days" to today, asked of Databento with a partial final day: refused, because
    # the archive ended at 18:10 that day; the agent found dates it would take at the third try.
    refusal = ("The full date range is outside the Databento archive. Available 2018-05-01T00:00:00+00:00 to "
               "2026-12-09T18:13:27.000000000Z (exclusive). Choose complete UTC dates or timestamps in that range.")
    posted = []

    def call(path="", query=None, body=None):
        posted.append(dict(body))
        if len(posted) == 1:
            raise HTTPException(422, refusal)
        return {"job_id": "j1"}
    monkeypatch.setattr(agent_import, "_watch", lambda *a, **k: {"status": "done", "chosen": a[6]})
    chosen = {}
    out = agent_import._download(call, {"start": "2026-11-09", "end": "2026-12-09", "symbol": "AAPL"}, chosen, str, 1, 1,
                                 lambda seconds: None, lambda: 0.0, None)
    assert out["status"] == "done" and len(posted) == 2
    # two timestamps, on ten-minute marks, the end pulled back to the archive's
    assert (posted[1]["start"], posted[1]["end"]) == ("2026-11-09T00:00:00Z", "2026-12-09T18:10:00Z")
    assert chosen["dates"].startswith("2026-11-09T00:00:00Z to 2026-12-09T18:10:00Z: what the archive has of the 2026-11-09 to 2026-12-09 asked for")
    # a span that touches none of the archive stays refused, and so does one refused a second time
    for start, end in (("2027-01-01", "2027-01-05"), ("2010-01-01", "2010-02-01")):
        with pytest.raises(HTTPException):
            agent_import._download(lambda path="", query=None, body=None: (_ for _ in ()).throw(HTTPException(422, refusal)),
                                   {"start": start, "end": end}, {}, str, 1, 1, lambda seconds: None, lambda: 0.0, None)
    assert agent_import._within_archive("2026-11-09", "2026-12-08", "2018-05-01T00:00:00+00:00", "2026-12-09T18:13:27Z") is None      # already inside
    assert agent_import._within_archive("2018-04-20", "2018-05-02", "2018-05-01T00:03:00+00:00", "2026-12-09T18:13:27Z") == ("2018-05-01T00:10:00Z", "2018-05-03T00:00:00Z")
