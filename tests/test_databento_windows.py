"""A Databento selection the plan includes is asked whole, not in seven-day windows (engine/personal_import.py)."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
from urllib.parse import parse_qs

import httpx
import pytest

from lse_terminal.engine import personal_import as imports
from lse_terminal.providers.personal.databento import Databento

UTC = timezone.utc
START = datetime(2026, 9, 1, tzinfo=UTC)
FREE, PAID = Decimal(0), Decimal("1.50")


def test_an_included_selection_is_one_window_up_to_what_a_window_holds():
    year = START + timedelta(days=365)
    assert imports._db_windows(START, year, 4_009, FREE) == [(START, year)]
    assert imports._db_windows(START, year, imports.DB_PAGE_RECORDS, FREE) == [(START, year)]
    assert imports._db_windows(START, year, 30_000_000, PAID) == [(START, year)]          # a paid approval is for one request


def test_a_larger_one_is_cut_at_utc_midnights_and_covers_every_instant_once():
    start, end = START.replace(hour=13, minute=30), START + timedelta(days=30, hours=20)
    windows = imports._db_windows(start, end, imports.DB_PAGE_RECORDS * 2 + 1, FREE)        # three parts
    assert len(windows) == 3 and windows[0][0] == start and windows[-1][1] == end
    assert all(a[1] == b[0] for a, b in zip(windows, windows[1:]))
    assert all(cut.time() == datetime.min.time() for _, cut in windows[:-1])
    assert all(imports._db_count_is_exact("trades", *window) for window in windows)


def test_times_the_vendor_cannot_count_exactly_keep_the_windows_of_before():
    start = START.replace(minute=1)
    windows = imports._db_windows(start, start + timedelta(days=20), None, FREE)
    assert windows == [(start, start + timedelta(days=7)), (start + timedelta(days=7), start + timedelta(days=14)),
                       (start + timedelta(days=14), start + timedelta(days=20))]


class Vendor:
    """Answers the Terminal's requests for ninety days of one-minute candles: one record a day."""

    def __init__(self, count=90, cost="0"):
        self.asked, self.count, self.cost = [], count, cost

    def __call__(self, request):
        path = request.url.path.removeprefix("/v0/")
        params = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        self.asked.append((path, params.get("start"), params.get("end")))
        if path == "metadata.get_record_count":
            return httpx.Response(200, json=self.count)
        if path == "metadata.get_cost":
            return httpx.Response(200, text=self.cost, headers={"content-type": "application/json"})
        assert path == "timeseries.get_range" and params["encoding"] == "json"
        begin, finish = datetime.fromisoformat(params["start"]), datetime.fromisoformat(params["end"])
        rows, day = [], begin
        while day < finish:
            rows.append({"hd": {"ts_event": str(int(day.timestamp()) * 10**9), "rtype": 33, "instrument_id": 7},
                         "open": "1000000000", "high": "2000000000", "low": "500000000", "close": "1500000000", "volume": "10"})
            day += timedelta(days=1)
        return httpx.Response(200, content="".join(json.dumps(r) + "\n" for r in rows).encode())


def spec(days=90):
    return {"kind": "ohlcv", "dataset": "XNAS.ITCH", "symbol": "AAPL", "name": "AAPL", "source": "databento-import", "timeframe": "1m",
            "product": "candles", "start": START, "end": START + timedelta(days=days), "folder": "QA", "connection_current": None,
            "schema": "ohlcv-1m", "approved_cost": FREE}


def source(vendor):
    made = Databento("fixture")
    made.http.close()
    made.http = httpx.Client(base_url="https://hist.databento.com/v0/", transport=httpx.MockTransport(vendor))
    return made


def test_ninety_days_are_one_count_one_price_and_one_transfer():
    vendor = Vendor()
    made = source(vendor)
    try:
        rows = list(imports._databento(made, spec()))
    finally:
        made.close()
    assert len(rows) == 90 and [stamp for stamp, _ in rows] == sorted(stamp for stamp, _ in rows)
    assert [path for path, _, _ in vendor.asked] == ["metadata.get_record_count", "metadata.get_cost", "timeseries.get_range"]
    assert vendor.asked[-1][1:] == (START.isoformat(), (START + timedelta(days=90)).isoformat())


def test_a_count_that_does_not_match_still_saves_nothing():
    vendor = Vendor(count=91)
    made = source(vendor)
    try:
        with pytest.raises(imports.ImportProblem) as refused:
            list(imports._databento(made, spec()))
    finally:
        made.close()
    assert refused.value.status == 502 and "count did not match" in str(refused.value)


def test_a_selection_too_large_for_one_window_is_still_counted_and_priced_window_by_window(monkeypatch):
    monkeypatch.setattr(imports, "DB_PAGE_RECORDS", 30)
    vendor = Vendor()
    made = source(vendor)

    def count(request):          # the whole is ninety; a window is as many as its days
        path = request.url.path.removeprefix("/v0/")
        if path == "metadata.get_record_count":
            params = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
            days = (datetime.fromisoformat(params["end"]) - datetime.fromisoformat(params["start"])).days
            vendor.asked.append((path, params["start"], params["end"]))
            return httpx.Response(200, json=days)
        return vendor(request)
    made.http = httpx.Client(base_url="https://hist.databento.com/v0/", transport=httpx.MockTransport(count))
    try:
        rows = list(imports._databento(made, spec()))
    finally:
        made.close()
    assert len(rows) == 90
    kinds = [path for path, _, _ in vendor.asked]
    assert kinds.count("timeseries.get_range") == 3 and kinds.count("metadata.get_record_count") == 4
    assert kinds.count("metadata.get_cost") == 4          # the whole once, then each window
