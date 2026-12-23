"""The AssetFeed example: fetch (mocked), import, backtest."""

import datetime as dt
import importlib.util
from pathlib import Path

import httpx
import pandas as pd
import pytest

from lse_terminal.backtest.runner import PythonRunner
from lse_terminal.providers import userdata

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "assetfeed"
spec = importlib.util.spec_from_file_location("fetch_assetfeed", EXAMPLE / "fetch_assetfeed.py")
fetch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fetch)

# Seven days ending the day before yesterday.
LAST = dt.date.today() - dt.timedelta(days=2)
WEEK = [(LAST - dt.timedelta(days=6 - i)).isoformat() for i in range(7)]


def api(mentions, index, status=200, seen=None):
    def handler(request):
        if seen is not None:
            seen.append(request)
        kind = request.url.params["kind"]
        values = mentions if kind == "mentions" else index
        if status != 200 or values is None:
            code = status if status != 200 else 422
            return httpx.Response(code, json={"success": False, "error": {"message": "nope"}})
        dates, numbers = values
        return httpx.Response(200, json={"success": True, "data": {
            "series": [{"date": d, "value": v} for d, v in zip(dates, numbers)]}})
    return httpx.MockTransport(handler)


@pytest.fixture(autouse=True)
def key(monkeypatch):
    monkeypatch.setenv("ASSETFEED_API_KEY", "test-key")


def rows(path):
    return pd.read_csv(path)


def test_writes_seven_days_and_keeps_missing_sentiment_empty(tmp_path):
    seen = []
    transport = api((WEEK, range(10, 17)), (WEEK, [50, 51, 52, None, 54, 55, None]), seen=seen)

    folder = tmp_path / "new"
    assert fetch.main(["crypto", "bitcoin", "--folder", str(folder)], transport) == 0

    saved = rows(folder / "ASSETFEED_BITCOIN.csv")
    assert list(saved.columns) == ["date", "mentions", "sentiment"]
    assert saved.date.tolist() == WEEK
    assert saved.sentiment.isna().tolist() == [False, False, False, True, False, False, True]
    assert [r.url.params["kind"] for r in seen] == ["mentions", "index"]
    assert all(r.url.params["days"] == "7" for r in seen)
    assert seen[0].headers["authorization"] == "Bearer test-key"


def test_a_later_run_adds_to_the_file(tmp_path):
    old = (LAST - dt.timedelta(days=8)).isoformat()
    path = tmp_path / "ASSETFEED_AAPL.csv"
    path.write_text(f"date,mentions,sentiment\n{old},5,40\n{WEEK[0]},1,1\n", encoding="utf-8")

    transport = api((WEEK, range(10, 17)), (WEEK, range(50, 57)))
    assert fetch.main(["stock", "AAPL", "--folder", str(tmp_path)], transport) == 0

    saved = rows(path)
    assert saved.date.tolist() == [old] + WEEK
    assert saved.mentions.tolist()[:2] == [5, 10]


def test_an_asset_without_an_index_still_gets_mentions(tmp_path):
    transport = api((WEEK, range(10, 17)), None)

    assert fetch.main(["forex", "EUR-USD", "--folder", str(tmp_path)], transport) == 0

    saved = rows(tmp_path / "ASSETFEED_EUR-USD.csv")
    assert saved.sentiment.isna().all() and saved.mentions.notna().all()


@pytest.mark.parametrize("status", [401, 429, 500])
def test_an_error_writes_nothing(tmp_path, capsys, status):
    transport = api((WEEK, range(7)), (WEEK, range(7)), status=status)

    assert fetch.main(["crypto", "bitcoin", "--folder", str(tmp_path)], transport) == 1

    assert str(status) in capsys.readouterr().err
    assert not list(tmp_path.iterdir())


def test_no_key_makes_no_request(tmp_path, monkeypatch):
    monkeypatch.delenv("ASSETFEED_API_KEY")
    seen = []
    assert fetch.main(["crypto", "bitcoin", "--folder", str(tmp_path)],
                      api(None, None, seen=seen)) == 1
    assert not seen


# ── the strategy ─────────────────────────────────────────────────────

MONDAY = dt.date(2026, 3, 2)


def run_strategy(tmp_path, monkeypatch, start, counts):
    """Import `counts` from `start` as the app's upload does, then backtest
    daily candles whose one upward cross buys two days after each day."""
    monkeypatch.setattr(userdata.cfg, "config_dir", lambda: tmp_path)
    dates = [start + dt.timedelta(days=i) for i in range(len(counts))]
    userdata.import_table("ASSETFEED_BITCOIN", pd.DataFrame(
        {"date": [d.isoformat() for d in dates], "mentions": counts,
         "sentiment": [None] * len(counts)}))
    files = {"ASSETFEED_BITCOIN": str(userdata.dataset_path("ASSETFEED_BITCOIN"))}
    script = (EXAMPLE / "strategy.py").read_text(encoding="utf-8")

    bought = {}
    for day in dates:
        # Flat, then a jump on the bar before the buy.
        bar = day + dt.timedelta(days=2)
        first = bar - dt.timedelta(days=30)
        close = [100.0] * 29 + [110.0, 111.0, 112.0]
        candles = pd.DataFrame({
            "ts": [int(dt.datetime.combine(first + dt.timedelta(days=i), dt.time(),
                                           dt.timezone.utc).timestamp())
                   for i in range(len(close))],
            "open": close, "high": close, "low": close, "close": close,
            "volume": [1.0] * len(close)})
        result = PythonRunner().run(script, candles, "BTC", "1d", data_files=files)
        bought[day] = len(result.trades) == 1
    return [bought[d] for d in dates]


def test_skips_the_buy_after_a_quiet_weekday(tmp_path, monkeypatch):
    bought = run_strategy(tmp_path, monkeypatch, MONDAY, [100, 110, 30, 105, 100, 40, 38])
    # Only Wednesday is quiet; the weekend has nothing to be compared with.
    assert bought == [True, True, False, True, True, True, True]


@pytest.mark.parametrize("offset", range(7))
def test_a_normal_weekend_drop_never_reads_as_quiet(tmp_path, monkeypatch, offset):
    start = MONDAY + dt.timedelta(days=offset)
    counts = [300 if (start + dt.timedelta(days=i)).weekday() >= 5 else 1000
              for i in range(7)]
    assert all(run_strategy(tmp_path, monkeypatch, start, counts))


def test_a_quiet_weekend_is_judged_against_weekends_once_the_file_is_longer(tmp_path, monkeypatch):
    week = [1000, 1000, 1000, 1000, 1000, 300, 300]
    bought = run_strategy(tmp_path, monkeypatch, MONDAY, week + week[:5] + [90, 300])
    assert bought[12] is False and bought[13] is True


def test_a_day_without_a_count_is_not_zero(tmp_path, monkeypatch):
    bought = run_strategy(tmp_path, monkeypatch, MONDAY, [100, 110, None, 105, None, 40, 38])
    assert all(bought)


@pytest.mark.parametrize("status,words", [(401, "refused the API key"),
                                          (403, "--days 7"),
                                          (429, "request limit reached")])
def test_refusals_are_explained(tmp_path, capsys, status, words):
    transport = api((WEEK, range(7)), (WEEK, range(7)), status=status)
    assert fetch.main(["crypto", "bitcoin", "--folder", str(tmp_path)], transport) == 1
    assert words in capsys.readouterr().err


def test_more_days_can_be_asked_for(tmp_path):
    seen = []
    transport = api((WEEK, range(10, 17)), (WEEK, range(50, 57)), seen=seen)
    assert fetch.main(["crypto", "bitcoin", "--days", "30", "--folder", str(tmp_path)],
                      transport) == 0
    assert all(r.url.params["days"] == "30" for r in seen)
