from datetime import datetime, timezone

import httpx
import pytest

from lse_terminal.engine import market_directory as market


def test_guest_history_uses_public_reader_and_source_times(monkeypatch):
    def get(url, *, params, headers, timeout):
        assert url == market.PUBLIC_CANDLES
        assert headers == {"x-api-key": market.PUBLIC_READER}
        assert params == {"sym": "EUR/USD", "width_seconds": 3600, "n": 3}
        rows = [{"timestamp": "2026-12-02T10:00:00Z", "open": 1, "high": 3, "low": .5, "close": 2},
                {"timestamp": "2026-12-02T09:00:00Z", "open": .8, "high": 1, "low": .6, "close": 1}]
        return httpx.Response(200, json=rows, request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx, "get", get)
    bars = market.guest_candles("EUR/USD", "1h", 3)["bars"]
    assert [b["time"] for b in bars] == [int(datetime(2026, 12, 2, hour, tzinfo=timezone.utc).timestamp()) for hour in (9, 10)]
    assert [b["close"] for b in bars] == [1, 2]


@pytest.mark.parametrize("symbol,interval,count", [
    ("CME:GCG7","1h",10), ("NASDAQ:AAPL","1h",10), ("AAPL.NQ","1h",10),
    ("SPY","1tick",10), ("EUR/USD","1h",181), ("AAPL","1h",0),
])
def test_guest_request_cannot_select_an_exchange_reader_or_unbounded_window(monkeypatch, symbol, interval, count):
    monkeypatch.setattr(httpx, "get", lambda *a, **kw: pytest.fail("must not contact a reader"))
    with pytest.raises(ValueError):
        market.guest_candles(symbol, interval, count)


def test_guest_can_browse_but_not_chart_any_futures(monkeypatch):
    monkeypatch.setattr(httpx, "get", lambda *a, **kw: pytest.fail("must not contact a reader"))
    futures = {row["symbol"] for row in market.search("", None)
               if row["category"] == "Futures" or row["symbol"].endswith(".F")}
    assert "US10Y.F" in futures
    for symbol in futures | {"CME:ZNH7"}:
        with pytest.raises(ValueError):
            market.guest_candles(symbol, "1m", 180)
    assert "AAPL" in market._guest_symbols()
