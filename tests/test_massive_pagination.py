from datetime import datetime, timedelta, timezone
from time import monotonic
from types import SimpleNamespace

import httpx
import pytest

from lse_terminal.engine import personal_import as imports
from lse_terminal.providers.personal.massive import Massive
from lse_terminal.providers.personal.massive_history import RateLimited


START = datetime(2026, 11, 2, tzinfo=timezone.utc)


def selection(**options):
    return {"start": START, "end": START + timedelta(days=1), "kind": "archive",
            "dataset": "stocks", "symbol": "AAPL", "product": "trades",
            "connection_current": None, **options}


def test_massive_tick_cursor_reaches_ten_million_through_short_pages(monkeypatch):
    page_size = imports.MASSIVE_PRICE_PAGE_SIZE
    remaining = 10_000_000
    calls = 0
    stamp = int(START.timestamp()) * imports.NANO
    source = SimpleNamespace(closed=False, cursor=Massive.cursor)

    def fetch(_source, path, params):
        nonlocal remaining, calls
        assert path == "/v3/trades/AAPL"
        if calls:
            assert params == {"cursor": f"p{calls}"}
        else:
            assert params["limit"] == 50_000
        calls += 1
        transfer = min(17 if calls == 1 else page_size, remaining)
        remaining -= transfer
        return {"status": "OK", "results": [{"sip_timestamp": stamp + calls}] * transfer,
                "next_url": f"https://ignored.invalid/other?cursor=p{calls}" if remaining else None}

    monkeypatch.setattr(imports, "historical_get", fetch)
    assert sum(1 for _ in imports._massive(source, selection(), monotonic() + 30)) == 10_000_000
    assert calls == 201


def test_massive_rate_limit_retries_same_cursor_without_duplicate_rows(monkeypatch):
    start_ns = int(START.timestamp()) * imports.NANO
    clock = 100
    attempts = []

    def sleep(delay):
        nonlocal clock
        clock += delay

    monkeypatch.setattr(imports, "time", SimpleNamespace(monotonic=lambda: clock, sleep=sleep))

    def upstream(req):
        params = dict(req.url.params)
        attempts.append(params)
        if len(attempts) == 2:
            return httpx.Response(429, headers={"Retry-After": "2"})
        return httpx.Response(200, json={"status": "OK", "results": [{"sip_timestamp": start_ns + len(attempts)}],
             **({"next_url": "https://ignored.invalid?cursor=resume"} if len(attempts) == 1 else {})})

    source = Massive("fixture-key")
    source.http.close()
    source.http = httpx.Client(base_url="https://api.massive.com", transport=httpx.MockTransport(upstream))
    try:
        assert [stamp for stamp, _ in imports._massive(source, selection(), 110)] == [start_ns + 1, start_ns + 3]
        assert attempts[1:] == [{"cursor": "resume"}, {"cursor": "resume"}]
        assert clock == 102
    finally:
        source.close()


@pytest.mark.parametrize("bad", ["repeated", "malformed", "no-progress"])
def test_massive_rejects_invalid_cursor_chains(monkeypatch, bad):
    calls = 0
    source = SimpleNamespace(closed=False, cursor=Massive.cursor)

    def fetch(*_):
        nonlocal calls
        calls += 1
        cursor = 1 if bad == "repeated" else calls
        if bad == "malformed":
            return {"status": "OK", "results": [], "next_url": {"cursor": "bad"}}
        return {"status": "OK", "results": [], "next_url": f"https://ignored.invalid?cursor={cursor}"}

    monkeypatch.setattr(imports, "historical_get", fetch)
    with pytest.raises(imports.ImportProblem, match="invalid history continuation|without usable records"):
        list(imports._massive(source, selection(), monotonic() + 5))
    expected = {"repeated": 2, "malformed": 1, "no-progress": imports.MASSIVE_EMPTY_PAGES}
    assert calls == expected[bad]


def test_massive_does_not_wait_past_deadline(monkeypatch):
    monkeypatch.setattr(imports, "time", SimpleNamespace(monotonic=lambda: 100))

    def rate_limit(*_):
        raise RateLimited(10)

    monkeypatch.setattr(imports, "historical_get", rate_limit)
    with pytest.raises(RateLimited):
        list(imports._massive(SimpleNamespace(closed=False), selection(), 105))


def test_massive_hourly_base_windows_stay_below_vendor_cap(monkeypatch):
    paths = []

    def fetch(_source, path, params):
        paths.append(path)
        assert params["limit"] == 50_000
        first, last = [int(v) for v in path.rsplit("/", 2)[-2:]]
        assert (last + 1 - first) // 60_000 < params["limit"]
        return {"status": "OK", "results": [{"t": first}]}

    monkeypatch.setattr(imports, "historical_get", fetch)
    candles = selection(kind="ohlcv", product="candles", timeframe="1h", end=START + timedelta(days=90))
    assert len(list(imports._massive(SimpleNamespace(closed=False), candles, monotonic() + 5))) == 4
    assert len(paths) == 4
