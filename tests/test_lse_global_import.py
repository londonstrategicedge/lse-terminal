import csv
from datetime import date, timedelta
import hashlib
from types import SimpleNamespace

import httpx
import pytest

from lse_terminal.engine import lse_global_import as imports
from lse_terminal.providers import userdata


@pytest.fixture(autouse=True)
def isolate_library(tmp_path, monkeypatch):
    monkeypatch.setattr(userdata.cfg, "config_dir", lambda: tmp_path)


def usage(**overrides):
    return dict({"plan": "free", "product": "global", "calls_per_minute": -1,
                 "markets": ["us_stocks", "us_options", "forex", "cme"],
                 "history": {"us_stocks": {"l1": 120}},
                 "rows": {"per_export": 100, "per_day": 103, "used_today": 1},
                 "weekly": {"allowance_bytes": 99999, "used_bytes": 1}}, **overrides)


def market(folder, capabilities, **flags):
    return dict({"folder": folder, "allowed": True, "enabled": True, "capabilities": capabilities}, **flags)


MARKETS = [
    market("us_stocks", {"candles": True, "tick": True, "quotes": True}),
    market("forex", {"candles": True, "tick": False, "quotes": False}),
    market("us_options", {"candles": True, "tick": True, "greeks": True}),
    market("cme", {"trades": True}, required_plan={"market": "cme"}),
]
REFERENCE = [
    {"dataset": "dividends", "name": "Dividends", "time_column": "effective_date",
     "columns": ["effective_date", "symbol", "amount", "description"], "rows": 10},
    {"dataset": "cme_statistics", "name": "CME statistics", "time_column": "trade_date", "rows": 5},
]


def fixture(*, limits=None, estimate=None, export=None, extra=None, current=None):
    calls = []

    def send(request):
        assert request.url.host == "download.londonstrategicedge.com"
        assert request.headers["X-API-Key"] == "synthetic-lse-fixture"
        assert "key" not in request.url.params
        path = request.url.path.removeprefix("/v3/")
        calls.append((path, dict(request.url.params)))
        if path == "usage":
            return httpx.Response(200, json=limits or usage())
        if path == "markets":
            return httpx.Response(200, json={"markets": MARKETS})
        if path == "reference" and not request.url.params:
            return httpx.Response(200, json={"datasets": REFERENCE})
        if path.endswith("estimate"):
            return httpx.Response(200, json=estimate or {"rows": 2, "mode": "stream"})
        if path.endswith("export"):
            return export
        if extra:
            return extra(request)
        pytest.fail(f"Unexpected path {path}")

    client = imports.GlobalClient("synthetic-lse-fixture", transport=httpx.MockTransport(send), check_current=current)
    return client, calls


def body(**overrides):
    return SimpleNamespace(**dict({"dataset": "us_stocks", "symbol": "AAPL", "product": "tick",
                                   "start": "2025-10-01", "end": "2025-10-01",
                                   "timeframe": "tick", "folder": "QA"}, **overrides))


def data_response(data, *, rows="2", checksum=None, length=None):
    return httpx.Response(200, stream=httpx.ByteStream(data), headers={
        "Content-Type": "text/csv",
        "Content-Length": str(len(data) if length is None else length),
        "X-Export-Rows": rows,
        "X-Checksum-SHA256": checksum or hashlib.sha256(data).hexdigest(),
    })


def test_inventory_keeps_exact_kinds_and_registries():
    client, calls = fixture()
    with client.http:
        result = imports.inventory(client)
    assert [path for path, _ in calls] == ["usage", "markets", "reference"]
    offers = {item["dataset"]: [p["id"] for p in item["products"]] for item in result["markets"]}
    assert offers == {"us_stocks": ["candles", "tick", "quotes"], "forex": ["candles"],
                      "us_options": ["candles", "tick", "greeks"]}
    assert [item["dataset"] for item in result["reference"]] == ["dividends"]
    assert result["usage"]["rows"] == usage()["rows"]
    assert result["usage"]["weekly"] == usage()["weekly"]
    assert imports.free_earliest(usage(), date(2026, 12, 3)) == "2016-12-03"
    assert imports.free_earliest(usage(), date(2024, 2, 29)) == "2014-02-28"
    assert imports.free_earliest(usage(plan="global:standard"), date(2026, 12, 3)) is None


@pytest.mark.parametrize("dataset,product", [("us_stocks", "candles"), ("dividends", "reference")])
def test_free_old_date_denied_before_estimate(dataset, product):
    client, calls = fixture()
    with client.http, pytest.raises(imports.GlobalProblem) as exc:
        imports.prepare(client, body(dataset=dataset, product=product, timeframe="1d", start="2001-01-01"), userdata)
    assert exc.value.status == 403 and exc.value.code == "history-limit"
    assert imports.PLANS_URL in exc.value.message
    assert len(calls) == 3


def test_options_catalogue_uses_opaque_cursor_and_pair_id():
    def extra(request):
        if request.url.path.endswith("/overview"):
            assert dict(request.url.params) == {"market": "us_options", "pair_id": "9007199254740993"}
            return httpx.Response(200, json={"history": {"symbol": "AAPL301001C00150000", "pair_id": 9007199254740993}})
        assert dict(request.url.params) == {"market": "us_options", "q": "AAPL", "limit": "5", "cursor": "opaque"}
        return httpx.Response(200, json={"pairs": [{"symbol": "AAPL301001C00150000", "pair_id": "9007199254740993"}],
                                         "total": None, "next_cursor": "round-two"})
    client, calls = fixture(extra=extra)
    with client.http:
        page = imports.instruments(client, "us_options", query="AAPL", limit=5, cursor="opaque")
        spec = imports.prepare(client, body(dataset="us_options", symbol=page["rows"][0]["symbol"],
                                            pair_id=page["rows"][0]["pair_id"], product="greeks", timeframe="1m"),
                               userdata)
    assert page["next_cursor"] == "round-two"
    assert spec["params"]["data"] == "greeks" and spec["params"]["pair_id"] == "9007199254740993"
    assert "symbol" not in calls[-1][1]


@pytest.mark.parametrize("estimate,status", [({"rows": 101}, 413), ({"rows": 0}, 404),
                                            ({"rows": 1, "download": {"status": 403, "code": "level-required"}}, 403)])
def test_estimate_uses_reported_allowance_and_checks_download_denial(estimate, status):
    client, calls = fixture(estimate=estimate)
    with client.http, pytest.raises(imports.GlobalProblem) as exc:
        imports.prepare(client, body(), userdata)
    assert exc.value.status == status
    assert [name for name, _ in calls][-1] == "estimate"


TICKS = (b"time,price,size,kind\n"
         b"2025-10-01 12:00:00.123456789,1.25,9007199254740993,trade\n"
         b"2025-10-01 12:00:00.123456789,1.25,9007199254740994,trade\n")


def test_a_selection_too_wide_is_refused_with_the_archives_two_figures_and_none_of_its_other_words():
    """The archive says what a selection reads and what the plan allows. Told only "choose shorter dates", a person, or
    an agent downloading for them, cannot tell how much shorter (ten years of daily candles on the free plan, 2026-12-05)."""
    said = "This export would read 3,674,883 rows; your plan allows at most 2,500,000 rows an export. Choose shorter dates."
    with pytest.raises(imports.GlobalProblem) as exc:
        imports._error(413, {"code": "export-too-wide", "message": said, "status": 413})
    assert exc.value.status == 413 and exc.value.code == "export-too-wide"
    assert exc.value.message == ("This selection would read 3,674,883 rows and your LSE plan allows 2,500,000 rows in one "
                                 "download. Choose shorter dates.")
    for other in (None, "", 7, "Anything else the archive might say <b>here</b>.", said + " And more.", said.replace("3,674,883", "lots of")):
        with pytest.raises(imports.GlobalProblem) as exc:
            imports._error(413, {"code": "export-too-wide", "message": other})
        assert exc.value.message == "This selection exceeds the LSE export limit. Choose shorter dates."


def test_tick_import_verifies_receipt_and_preserves_distinct_same_time_rows():
    client, calls = fixture(export=data_response(TICKS))
    job = {}
    with client.http:
        spec = imports.prepare(client, body(), userdata)
        entry = imports.download(client, spec, userdata, job)
    assert calls[-1][0] == "export"
    assert calls[-1][1]["timeframe"] == "tick" and calls[-1][1]["data"] == "candles"
    assert entry["source_dataset"] == "us_stocks" and entry["source_product"] == "tick"
    assert job["status"] == "done" and userdata.load_manifest()[entry["symbol"]]["rows"] == 2
    with userdata.dataset_path(entry["symbol"]).open(newline="") as archive:
        rows = list(csv.DictReader(archive))
    assert [row["size"] for row in rows] == ["9007199254740993", "9007199254740994"]
    assert [row["time"] for row in rows] == ["2025-10-01T12:00:00.123456789Z"] * 2
    assert not list(userdata.data_dir().glob(".lse-global-*"))


def test_reference_import_preserves_native_fields_and_multiline_csv():
    data = (b'effective_date,symbol,amount,description\n'
            b'2025-10-01,AAPL,1.50,"first line\nsecond line"\n'
            b'2025-10-01,AAPL,0.50,second entry\n')
    client, calls = fixture(export=data_response(data))
    with client.http:
        spec = imports.prepare(client, body(dataset="dividends", product="reference"), userdata)
        entry = imports.download(client, spec, userdata, {})
    assert calls[-1][0] == "reference/export"
    assert calls[-1][1]["symbol"] == "AAPL"
    assert entry["columns"] == ["time", "effective_date", "symbol", "amount", "description"]
    with userdata.dataset_path(entry["symbol"]).open(newline="") as archive:
        rows = list(csv.DictReader(archive))
    assert rows[0]["description"] == "first line\nsecond line"
    assert rows[0]["time"] == rows[0]["effective_date"] == "2025-10-01"
    assert len(rows) == 2


@pytest.mark.parametrize("receipt,status", [({"checksum": "0" * 64}, 502), ({"length": len(TICKS) + 1}, 502),
                                           ({"rows": "101"}, 413), ({"length": 10**6}, 429)])
def test_bad_or_over_quota_receipt_never_publishes(receipt, status):
    client, _ = fixture(export=data_response(TICKS, **receipt))
    with client.http:
        spec = imports.prepare(client, body(), userdata)
        with pytest.raises(imports.GlobalProblem) as exc:
            imports.download(client, spec, userdata, {})
    assert exc.value.status == status
    assert not userdata.load_manifest()
    assert not list(userdata.data_dir().iterdir())


MINUTES = (b"time,open,high,low,close,volume\n"
           b"2025-10-01 13:30:00,10.00,10.50,9.75,10.25,100\n"
           b"2025-10-01 13:31:00,10.25,10.75,10.00,10.50,80\n"
           b"2025-10-01 13:32:00,10.50,11.00,10.25,10.75,120\n")
FIVES = (b"time,open,high,low,close,volume\n"
         b"2025-10-01 13:30:00,10.00,11.00,9.75,10.75,300\n"
         b"2025-10-01 13:35:00,10.75,11.25,10.50,11.00,250\n")
PROPORTION = "stored 60-second bars of AAPL in the months 202510 to 202510; a month at either end in proportion"


@pytest.mark.parametrize(("timeframe", "data", "estimate", "charged"), [
    # One-minute candles are charged the estimate, which is a month's figure in proportion: the file can hold more.
    ("1m", MINUTES, {"rows": 2, "basis": PROPORTION}, "2"),
    # Wider candles are charged the one-minute bars they are built from: the file holds fewer.
    ("5m", FIVES, {"rows": 3, "measured_rows": 10, "basis": PROPORTION}, "10"),
    ("1m", MINUTES, {"rows": 3, "basis": PROPORTION}, "3"),
])
def test_complete_candle_file_is_not_held_to_the_rows_charged(timeframe, data, estimate, charged):
    client, calls = fixture(estimate=estimate, export=data_response(data, rows=charged))
    job = {}
    with client.http:
        spec = imports.prepare(client, body(product="candles", timeframe=timeframe), userdata)
        entry = imports.download(client, spec, userdata, job)
    held = data.count(b"\n") - 1
    assert calls[-1][0] == "export" and calls[-1][1]["timeframe"] == timeframe
    assert entry["kind"] == "ohlcv" and entry["timeframe"] == timeframe and entry["rows"] == held
    assert job["status"] == "done" and job["rows"] == held and job["detail"] == f"Imported {held:,} rows"
    assert userdata.load_manifest()[entry["symbol"]]["rows"] == held
    with userdata.dataset_path(entry["symbol"]).open(newline="") as archive:
        saved = list(csv.DictReader(archive))
    assert [row["ts"] for row in saved] == [str(1759325400 + step * int(timeframe[:-1]) * 60) for step in range(held)]
    assert float(saved[-1]["close"]) == float(data.splitlines()[-1].split(b",")[4])


@pytest.mark.parametrize("charged", ["1", "3"])
def test_tick_file_of_a_day_still_filling_is_not_held_to_the_rows_charged(charged):
    client, _ = fixture(export=data_response(TICKS, rows=charged))
    with client.http:
        entry = imports.download(client, imports.prepare(client, body(), userdata), userdata, {})
    assert entry["rows"] == 2 and userdata.load_manifest()[entry["symbol"]]["rows"] == 2


@pytest.mark.parametrize(("data", "status", "message"), [
    (b"time,price,size,kind\n", 404, "No LSE history"),
    (TICKS + b"2025-10-01 12:00:01,1.25,4\n", 502, "incomplete record"),
    (TICKS[:-7], 502, "incomplete record"),
])
def test_empty_or_broken_file_never_publishes_whatever_was_charged(data, status, message):
    client, _ = fixture(export=data_response(data, rows="2"))
    with client.http:
        spec = imports.prepare(client, body(), userdata)
        with pytest.raises(imports.GlobalProblem, match=message) as exc:
            imports.download(client, spec, userdata, {})
    assert exc.value.status == status
    assert not userdata.load_manifest() and not list(userdata.data_dir().iterdir())


def test_download_stops_when_connection_changes():
    current = True

    class Rotate(httpx.SyncByteStream):
        def __iter__(self):
            nonlocal current
            current = False
            yield TICKS

    response = data_response(TICKS)
    response.stream = Rotate()
    client, _ = fixture(export=response, current=lambda: current)
    with client.http:
        spec = imports.prepare(client, body(), userdata)
        with pytest.raises(imports.GlobalProblem, match="connection changed"):
            imports.download(client, spec, userdata, {})
    assert not userdata.load_manifest()


def test_global_plan_market_remains_downloadable_with_plan_label(monkeypatch):
    kalshi = market("kalshi", {"candles": True, "trades": True, "quotes": True},
                    product="global", required_plan={"market": "kalshi", "tier": "standard"})
    monkeypatch.setitem(globals(), "MARKETS", [*MARKETS, kalshi])
    client, _ = fixture(limits=usage(plan="global:standard", markets=[*usage()["markets"], "kalshi"]))
    with client.http:
        result = imports.inventory(client)
    offers = next(row["products"] for row in result["markets"] if row["dataset"] == "kalshi")
    assert [row["id"] for row in offers] == ["candles", "trades", "quotes"]


def test_daily_candles_keep_native_trade_count_and_session_date():
    data = (b'time,open,high,low,close,volume,trades,date\n'
            b'2025-10-01 13:30:00,10.25,11.50,10.00,11.30,6000,306,2025-10-01\n')
    client, _ = fixture(estimate={"rows": 1}, export=data_response(data, rows="1"))
    with client.http:
        spec = imports.prepare(client, body(product="candles", timeframe="1d"), userdata)
        entry = imports.download(client, spec, userdata, {})
    assert entry["kind"] == "ohlcv" and entry["timeframe"] == "1d"
    with userdata.dataset_path(entry["symbol"]).open(newline="") as archive:
        row = next(csv.DictReader(archive))
    assert row["ts"] == "1759325400"
    assert row["trades"] == "306" and row["date"] == "2025-10-01"


def test_market_search_normalizes_public_alias_and_keeps_provider_identity():
    def extra(request):
        assert request.url.params["q"] == "USD/PLN"
        return httpx.Response(200, json={"pairs": [{"symbol": "USD_PLN", "name": "USD/PLN", "pair_id": 334}],
                                         "total": 1})
    client, _ = fixture(extra=extra)
    with client.http:
        page = imports.instruments(client, "forex", query="usdpln")
    assert page["rows"][0]["symbol"] == "USD_PLN"
    assert page["rows"][0]["pair_id"] == "334"
    assert page["rows"][0]["ticker"] == "USD/PLN"


@pytest.mark.parametrize("bad_clock", ["2001-01-01 12:30:00", "\\N"])
def test_free_blank_reference_bounds_require_in_plan_timestamp(monkeypatch, bad_clock):
    profile = {"dataset": "company_profiles", "name": "Company profiles", "time_column": "updated_at",
               "columns": ["updated_at", "symbol", "ipo_date"], "rows": 1}
    monkeypatch.setitem(globals(), "REFERENCE", [profile])
    sample = f"updated_at,symbol,ipo_date\n{bad_clock},AAPL,1980-12-12\n".encode()
    client, calls = fixture(estimate={"rows": 1}, export=data_response(sample, rows="1"))
    with client.http:
        spec = imports.prepare(client, body(dataset="company_profiles", product="reference", symbol="",
                                            start="", end=""), userdata)
        assert calls[-1][1]["from"] == imports.free_earliest(usage())
        assert "symbol" not in calls[-1][1]
        with pytest.raises(imports.GlobalProblem, match="outside the selected dates"):
            imports.download(client, spec, userdata, {})
    assert not userdata.load_manifest()


@pytest.mark.parametrize(("stamp", "params", "message"), [
    ("2001-01-01 12:30:00", {}, "outside the plan's history"),
    ("2025-10-01 12:00:01.000000001",
     {"start": "2025-10-01T12:00:00Z", "end": "2025-10-01T12:00:01Z"}, "outside the selected times"),
])
def test_raw_market_refuses_out_of_plan_or_selected_tick(stamp, params, message):
    damaged = f"time,price,size,kind\n{stamp},1.25,4,trade\n".encode()
    client, _ = fixture(estimate={"rows": 1}, export=data_response(damaged, rows="1"))
    with client.http:
        spec = imports.prepare(client, body(**params), userdata)
        with pytest.raises(imports.GlobalProblem, match=message):
            imports.download(client, spec, userdata, {})
    assert not userdata.load_manifest()


@pytest.mark.parametrize("fields", [{"product": None}, {"product": "cme"}, {"plan": None}, {"plan": "new-unknown-plan"}])
def test_global_usage_refuses_unconfirmed_product_or_plan(fields):
    client, calls = fixture(limits=usage(**fields))
    with client.http, pytest.raises(imports.GlobalProblem, match="did not confirm a Global Markets plan") as exc:
        imports.inventory(client)
    assert exc.value.status == 403
    assert [path for path, _ in calls] == ["usage"]


def test_reference_calendar_preserves_source_clock_and_prefers_complete_datetime(monkeypatch):
    calendar = {"dataset": "economic_calendar", "name": "Economic calendar", "time_column": "date",
                "columns": ["id", "date", "time", "datetime", "region_code", "event"], "rows": 2}
    monkeypatch.setitem(globals(), "REFERENCE", [calendar])
    data = (b"id,date,time,datetime,region_code,event\n"
            b"1,2025-10-01,09:30,2025-10-01 09:30:00,US,Example\n"
            b"2,2025-10-01,Unscheduled,\\N,US,Example\n")
    client, calls = fixture(export=data_response(data))
    with client.http:
        spec = imports.prepare(client, body(dataset="economic_calendar", product="reference",
                                            symbol="US.Example"), userdata)
        entry = imports.download(client, spec, userdata, {})
    assert calls[-1][1]["from"] == calls[-1][1]["to"] == "2025-10-01"
    assert entry["columns"] == ["time", "id", "date", "source_time", "datetime", "region_code", "event"]
    with userdata.dataset_path(entry["symbol"]).open(newline="") as archive:
        timed, untimed = csv.DictReader(archive)
    assert timed["time"] == "2025-10-01T09:30:00.000000000Z"
    assert timed["source_time"] == "09:30" and timed["datetime"] == "2025-10-01 09:30:00"
    assert untimed["time"] == "2025-10-01" and untimed["source_time"] == "Unscheduled"


@pytest.mark.parametrize(("name", "kind"), [("us_stocks", "reference"), ("dividends", "market")])
def test_dataset_kind_filters_the_authenticated_inventory(name, kind):
    client, calls = fixture()
    with client.http, pytest.raises(imports.GlobalProblem, match="Choose a dataset available"):
        imports.prepare(client, body(dataset=name), userdata, dataset_kind=kind)
    assert [path for path, _ in calls] == ["usage", "reference" if kind == "reference" else "markets"]


def test_standard_unbounded_reference_accepts_undated_row_without_inventing_dates(monkeypatch):
    profiles = {"dataset": "company_profiles", "name": "Company profiles", "time_column": "updated_at",
                "columns": ["updated_at", "symbol", "ipo_date"], "rows": 1}
    monkeypatch.setitem(globals(), "REFERENCE", [profiles])
    client, calls = fixture(limits=usage(plan="global:standard"), estimate={"rows": 1},
                            export=data_response(b"updated_at,symbol,ipo_date\n\\N,AAPL,1980-12-12\n", rows="1"))
    with client.http:
        spec = imports.prepare(client, body(dataset="company_profiles", product="reference", start="", end=""), userdata)
        entry = imports.download(client, spec, userdata, {})
    assert "from" not in calls[-1][1] and "to" not in calls[-1][1]
    assert entry["first_ts"] is entry["last_ts"] is entry["requested_start"] is entry["requested_end"] is None
    with userdata.dataset_path(entry["symbol"]).open(newline="") as archive:
        row = next(csv.DictReader(archive))
    assert row["time"] == "" and row["ipo_date"] == "1980-12-12"


def test_free_reference_ending_before_plan_floor_displays_upgrade():
    client, calls = fixture()
    older = (date.fromisoformat(imports.free_earliest(usage())) - timedelta(days=1)).isoformat()
    with client.http, pytest.raises(imports.GlobalProblem, match="upgrade") as exc:
        imports.prepare(client, body(dataset="dividends", product="reference", start="", end=older), userdata)
    assert exc.value.status == 403 and exc.value.code == "history-limit"
    assert [path for path, _ in calls] == ["usage", "markets", "reference"]
