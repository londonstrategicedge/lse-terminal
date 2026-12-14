import csv
from datetime import datetime, timedelta, timezone
import errno
import json
from threading import RLock
from time import monotonic, sleep
from types import SimpleNamespace
from urllib.parse import parse_qs

from fastapi.testclient import TestClient
import httpx
import pytest

from lse_terminal.engine import calendar_import, lse_import, personal_import as imports
from lse_terminal.providers import userdata
from lse_terminal.providers.personal.databento import Databento
from lse_terminal.providers.personal.massive import Massive

DAY = datetime.now(timezone.utc).date() - timedelta(days=10)
STAMP = int(datetime.combine(DAY, datetime.min.time(), timezone.utc).timestamp()) * 10**9 + 123456789


@pytest.fixture(autouse=True)
def library(monkeypatch, tmp_path):
    monkeypatch.setattr(userdata.cfg, "config_dir", lambda: tmp_path)
    monkeypatch.setattr(lse_import, "_active", False)
    imports._QUOTES.clear()


def body(dataset, symbol, product, **extras):
    fields = dict(dataset=dataset, symbol=symbol, product=product, timeframe="1m",
                  start=str(DAY), end=str(DAY), folder="QA", region="", event="")
    return SimpleNamespace(**(fields | extras))


class FixtureStream(httpx.SyncByteStream):
    def __init__(self, wire, fail=False):
        self.wire = wire
        self.fail = fail

    def __iter__(self):
        midpoint = self.wire.find(b"\n") + 1
        yield self.wire[:midpoint]
        if self.fail:
            raise httpx.RemoteProtocolError("fixture transfer interrupted")
        yield self.wire[midpoint:]


class DbFixture:
    def __init__(self, cost=0, count=2):
        self.cost, self.count = cost, count
        self.requests = []
        self.stream_fault = None
        self.transferred_params = {}

    def __call__(self, request):
        assert request.url.host == "hist.databento.com"
        path = request.url.path.removeprefix("/v0/")
        self.requests.append(path)
        if path == "metadata.list_datasets":
            return httpx.Response(200, json=["XNAS.ITCH"])
        if path == "metadata.list_publishers":
            return httpx.Response(200, json=[])
        if path == "metadata.list_schemas":
            return httpx.Response(200, json=["ohlcv-1m", "mbo", "trades"])
        if path == "metadata.get_dataset_range":
            return httpx.Response(200, json={"start": str(DAY), "end": str(DAY + timedelta(days=1))})
        params = parse_qs(request.content.decode())
        assert request.method == "POST" and params["symbols"] == ["aBc"]
        assert params["schema"] == ["mbo"] and params["stype_in"] == ["raw_symbol"]
        if path == "metadata.get_cost":
            quoted = self.cost.pop(0) if isinstance(self.cost, list) else self.cost
            return httpx.Response(200, text=str(quoted), headers={"content-type": "application/json"})
        if path == "metadata.get_record_count":
            return httpx.Response(200, json=self.count)
        assert path == "timeseries.get_range"
        self.transferred_params = params
        data = [
            {"hd": {"ts_event": str(STAMP), "instrument_id": 7, "rtype": 160},
             "order_id": str(2**64 - i), "action": "A", "side": "B", "price": "1000",
             "size": 1, "ts_recv": str(STAMP)}
            for i in (2, 3)
        ]
        if self.stream_fault == "vendor":
            data[-1] = {"hd": {"ts_event": str(STAMP), "rtype": 21}, "err": "fixture error"}
        elif self.stream_fault == "schema":
            del data[-1]["order_id"]
        elif self.stream_fault == "range":
            data[-1]["ts_recv"] = str(STAMP - 2 * 10**9)
        wire = "".join(json.dumps(r) + "\n" for r in data).encode()
        if self.stream_fault == "truncated":
            wire = wire[:-1]
        elif self.stream_fault == "unframed":
            return httpx.Response(200, stream=FixtureStream(wire))
        elif self.stream_fault == "transport":
            return httpx.Response(200, headers={"transfer-encoding": "chunked"},
                                  stream=FixtureStream(wire, fail=True))
        return httpx.Response(200, content=wire)

    def source(self):
        source = Databento("fixture")
        source.http.close()
        source.http = httpx.Client(base_url="https://hist.databento.com/v0/",
                                   transport=httpx.MockTransport(self))
        return source


@pytest.mark.parametrize("cost,count,error", [(0, 285518, None), (0, 3, 502)])
def test_databento_entitled_mbo_save_exact_or_rollback(cost, count, error):
    fixture = DbFixture(cost, count)
    source = fixture.source()
    source.allow_metered_history = True
    try:
        settings = body("XNAS.ITCH", "aBc", "orders")
        if error is None:
            start = f"{DAY}T00:00:00Z"
            settings.start, settings.end = start, f"{DAY}T00:01:00Z"
        spec = imports.prepare(source, settings, userdata)
        overview = imports.overview(source, "XNAS.ITCH")
        assert overview["products"] == ["candles", "trades", "orders"]
        assert overview["meta"]["history"]["orders"] == {"earliest": str(DAY), "latest": str(DAY)}
        job = {}
        if error:
            with pytest.raises(imports.ImportProblem) as rejected:
                imports.download(source, spec, userdata, job)
            assert rejected.value.status == error
            assert not userdata.load_manifest()
            assert not list(userdata.data_dir().glob("*.csv"))
        else:
            imports.download(source, spec, userdata, job)
            entry = job["entry"]
            assert entry["source"] == "databento-import"
            assert entry["requested_start"].endswith("T00:00:00+00:00")
            assert entry["requested_end"].endswith("T00:01:00+00:00")
            assert entry["requested_end_inclusive"] is False
            with userdata.dataset_path(entry["symbol"]).open() as file:
                saved = list(csv.DictReader(file))
            assert [r["order_id"] for r in saved] == [str(2**64 - 2), str(2**64 - 3)]
            assert all(r["time"].endswith(".123456789Z") for r in saved)
            assert all(r["hd_instrument_id"] == "7" for r in saved)
            assert "metadata.get_record_count" not in fixture.requests
            assert fixture.transferred_params["limit"] == [str(imports.MAX_ROWS + 1)]
    finally:
        source.close()


def test_financial_statements_are_saved_in_filing_date_order():
    earlier = DAY - timedelta(days=1)
    reports = [
        {"tickers": ["NVDA"], "filing_date": str(DAY), "period_end": "2024-03-31", "revenue": 42},
        {"tickers": ["NVDA"], "filing_date": str(earlier), "period_end": "2025-03-31", "revenue": 46},
    ]

    def upstream(request):
        assert request.url.host == "api.massive.com"
        if request.url.path.startswith("/v2/aggs/"):
            return httpx.Response(200, json={"status": "OK", "results": [
                {"t": STAMP // 10**6, "o": 2, "h": 3, "l": 1, "c": 2}]})
        assert request.url.path == "/stocks/financials/v1/income-statements"
        params = request.url.params
        if params["limit"] == "1":
            return httpx.Response(200, json={"status": "OK", "results": [reports[-1]]})
        assert params["tickers"] == "NVDA" and params["sort"] == "period_end.asc"
        assert params["filing_date.gte"] == str(earlier) and params["filing_date.lte"] == str(DAY)
        return httpx.Response(200, json={"status": "OK", "results": reports})

    source = Massive("fixture")
    source.http.close()
    source.http = httpx.Client(base_url="https://api.massive.com", transport=httpx.MockTransport(upstream))
    try:
        spec = imports.prepare(source, body("stocks", "NVDA", "income_statements", start=str(earlier)), userdata)
        job = {}
        imports.download(source, spec, userdata, job)
        with userdata.dataset_path(job["entry"]["symbol"]).open() as file:
            saved = list(csv.DictReader(file))
        assert [(row["filing_date"], row["revenue"]) for row in saved] == [(str(earlier), "46"), (str(DAY), "42")]
    finally:
        source.close()


class MassiveFixture:
    def __init__(self, failure=False, market="stocks", truncated=False):
        self.requests = []
        self.failure = failure
        self.market = market
        self.truncated = truncated

    def __call__(self, request):
        self.requests.append(request.url)
        assert request.url.host == "api.massive.com"
        path = request.url.path
        if request.url.params.get("limit") in ("1", "60"):
            sample_symbol = {"stocks": "AAPL", "fx": "C:EURUSD", "crypto": "X:BTCUSD"}[self.market]
            if sample_symbol not in path:
                return httpx.Response(403)
            if path.startswith("/v2/aggs/"):
                row = {"t": STAMP // 10**6, "o": 2, "h": 3, "l": 1, "c": 2}
            else:
                clock = "sip_timestamp" if self.market == "stocks" else "participant_timestamp"
                row = {clock: STAMP, "price": 2, "bid_price": 1, "ask_price": 2}
            return httpx.Response(200, json={"status": "OK", "results": [row]})
        if self.truncated and path.startswith("/v2/aggs/"):
            return httpx.Response(200, json={"status": "OK", "queryCount": imports.MASSIVE_PRICE_PAGE_SIZE, "results": [
                {"t": STAMP // 10**9 * 1000, "o": 2, "h": 3, "l": 1, "c": 2, "v": 10}]})
        if path.endswith("/tickers/types"):
            return httpx.Response(200, json={"results": [{"asset_class": self.market}]})
        if path.endswith("/exchanges"):
            return httpx.Response(200, json={"results": []})
        if path.endswith("/reference/tickers"):
            return httpx.Response(200, json={"results": []})
        if self.market == "fx":
            assert path == "/v3/quotes/C:EUR-USD"
            clock = "participant_timestamp"
        elif self.market == "crypto":
            assert path == "/v3/trades/X:BTC-USD"
            clock = "participant_timestamp"
        else:
            assert path == "/v3/trades/AAPL"
            clock = "sip_timestamp"
        if request.url.params.get("cursor"):
            assert dict(request.url.params) == {"cursor": "fixture-cursor"}
            if self.failure:
                return httpx.Response(403)
            return httpx.Response(200, json={"status": "OK", "results": [{clock: STAMP, "price": 1}]})
        assert request.url.params["timestamp.gte"] == str(STAMP - 123456789)
        return httpx.Response(200, json={"status": "OK", "results": [{clock: STAMP, "price": 2}],
                                        "next_url": "https://example.invalid/fake?cursor=fixture-cursor"})

    def source(self):
        source = Massive("fixture")
        source.http.close()
        source.http = httpx.Client(base_url="https://api.massive.com", transport=httpx.MockTransport(self))
        return source


@pytest.mark.parametrize("market,symbol,product", [("stocks", "AAPL", "trades"),
                                                  ("fx", "C:EUR-USD", "quotes"),
                                                  ("crypto", "X:BTC-USD", "trades")])
def test_massive_follows_safe_cursor_and_market_clock(market, symbol, product):
    source = MassiveFixture(market=market).source()
    try:
        spec = imports.prepare(source, body(market, symbol, product), userdata)
        job = {}
        imports.download(source, spec, userdata, job)
        assert job["entry"]["source"] == "massive-import" and job["entry"]["rows"] == 2
        with pytest.raises(imports.ImportProblem, match="does not publish"):
            imports.prepare(source, body(market, symbol, "orders"), userdata)
    finally:
        source.close()


def test_massive_second_page_denial_leaves_library_empty():
    source = MassiveFixture(failure=True).source()
    try:
        spec = imports.prepare(source, body("stocks", "AAPL", "trades"), userdata)
        with pytest.raises(imports.ImportProblem) as error:
            imports.download(source, spec, userdata, {})
        assert error.value.status == 403
        assert not userdata.load_manifest()
    finally:
        source.close()


def test_connected_vendor_route_uses_existing_local_provider(monkeypatch):
    from lse_terminal.engine.server import create_app

    app = create_app()
    source = DbFixture().source()
    app.state.personal_sources["databento"] = source
    with TestClient(app, base_url="http://127.0.0.1:7787") as client:
        overview = client.get("/api/lse/databank", params={"source": "databento", "dataset": "XNAS.ITCH"})
        assert overview.status_code == 200, overview.text
        assert "orders" in overview.json()["products"]
        reply = client.get("/api/lse/databank", params={"source": "massive"})
        assert reply.status_code == 409, reply.text


def test_economic_calendar_divides_full_pages_and_retains_text(monkeypatch):
    class Calendar:
        def vault_meta(self):
            return {"reference": ["economic_calendar"]}

        def _vault_call(self, path):
            assert path == "/usage"
            return {"max_rows_per_request": 2, "calls_per_minute": -1}

        def economic_calendar(self, **request):
            start, end = imports._bound(request["start"]), imports._bound(request["end"])
            assert request["region"] == "US"
            rows = [
                {"datetime": f"{DAY}T04:00:00Z", "id": 100, "region_code": "US", "event": "Jobs", "actual": "57K"},
                {"datetime": f"{DAY}T20:00:00Z", "id": 101, "region_code": "US", "event": "GDP", "actual": "3.1%"},
            ]
            return [row for row in rows if start <= imports._bound(row["datetime"]) < end]

    monkeypatch.setattr(calendar_import.time, "sleep", lambda secs: None)
    provider = Calendar()
    selection = body("economic_calendar", "", "events", region="US")
    job = {}
    calendar_import.download(provider, calendar_import.prepare(provider, selection, userdata), userdata, job)
    entry = job["entry"]
    assert entry["rows"] == 2 and job["pages"] == 3
    with userdata.dataset_path(entry["symbol"]).open() as file:
        assert [r["actual"] for r in csv.DictReader(file)] == ["57K", "3.1%"]


def test_economic_calendar_takes_an_id_the_archive_writes_in_quotes(monkeypatch):
    """The archive serves an event's 64-bit id as a string of digits. Held to a number alone, every calendar import
    ended "The calendar returned a missing or out-of-order event." (found 2026-12-05, any dates)."""
    class Calendar:
        def __init__(self, ids):
            self.ids = ids

        def vault_meta(self):
            return {"reference": ["economic_calendar"]}

        def _vault_call(self, path):
            return {"max_rows_per_request": 5000, "calls_per_minute": -1}

        def economic_calendar(self, **request):
            return [{"datetime": f"{DAY}T04:00:00Z", "id": self.ids[0], "region_code": "US", "event": "Jobs", "actual": "57K"},
                    {"datetime": f"{DAY}T20:00:00Z", "id": self.ids[1], "region_code": "US", "event": "GDP", "actual": "3.1%"}]

    monkeypatch.setattr(calendar_import.time, "sleep", lambda secs: None)
    selection = body("economic_calendar", "", "events", region="US")
    provider, job = Calendar(["501912141", "501912142"]), {}
    calendar_import.download(provider, calendar_import.prepare(provider, selection, userdata), userdata, job)
    with userdata.dataset_path(job["entry"]["symbol"]).open() as file:
        assert [(r["id"], r["event"]) for r in csv.DictReader(file)] == [("501912141", "Jobs"), ("501912142", "GDP")]
    for missing in (None, "", "12a", "١٢٣", 1.5, True):       # an event with no id of its own is still refused
        provider, job = Calendar(["501912141", missing]), {}
        with pytest.raises(lse_import.ImportProblem, match="missing or out-of-order"):
            calendar_import.download(provider, calendar_import.prepare(provider, selection, userdata), userdata, job)


def test_massive_candles_refuse_apparent_base_bar_truncation():
    source = MassiveFixture(truncated=True).source()
    try:
        spec = imports.prepare(source, body("stocks", "AAPL", "candles", timeframe="1h"), userdata)
        with pytest.raises(imports.ImportProblem, match="candle limit") as error:
            imports.download(source, spec, userdata, {})
        assert error.value.status == 413
        assert not userdata.load_manifest()
    finally:
        source.close()


def _paid_fixture(fixtures):
    from lse_terminal.engine.server import create_app

    app = create_app()
    source = fixtures.source()
    app.state.personal_sources["databento"] = source
    return app, source


REVIEW_HEADERS = {"Origin": "http://127.0.0.1:7787", "Sec-Fetch-Site": "same-origin"}
SUBMIT = "/api/lse/databank/import"


def _paid_selection():
    return vars(body("XNAS.ITCH", "aBc", "orders", source="databento"))


def _poll_job(client, url, headers=None):
    deadline = monotonic() + 4
    while monotonic() < deadline:
        job = client.get(url, headers=headers).json()
        if job["status"] in ("done", "failed"):
            return job
        sleep(0.01)
    pytest.fail("Import worker did not finish")


def test_databento_paid_quote_requires_human_review_and_is_single_use():
    fixture = DbFixture(cost="0.010000000000000003")
    app, source = _paid_fixture(fixture)
    source.allow_metered_history = True  # the separate chart preference is never approval
    with TestClient(app, base_url="http://127.0.0.1:7787") as client:
        selection = _paid_selection()
        native = client.post(SUBMIT, json=selection)
        assert native.status_code == 402 and "quote_id" not in native.json()["detail"]
        assert native.json()["detail"]["amount"] == "0.010000000000000003"
        first = client.post(SUBMIT, json=selection, headers=REVIEW_HEADERS)
        assert first.status_code == 402, first.text
        detail = first.json()["detail"]
        assert detail["currency"] == "USD"
        assert "timeseries.get_range" not in fixture.requests
        approval = {**selection, "quote_id": detail["quote_id"], "approve_amount": detail["amount"]}
        assert client.post(SUBMIT, json=approval).status_code == 403
        assert client.post(SUBMIT, headers=REVIEW_HEADERS, json={**approval, "folder": "Changed"}).status_code == 409
        assert client.post(SUBMIT, headers=REVIEW_HEADERS, json={**approval, "approve_amount": "0.01"}).status_code == 409
        assert "timeseries.get_range" not in fixture.requests
        accepted = client.post(SUBMIT, json=approval, headers=REVIEW_HEADERS)
        assert accepted.status_code == 200, accepted.text
        job = _poll_job(client, SUBMIT + "/" + accepted.json()["job_id"], REVIEW_HEADERS)
        assert job["status"] == "done", job
        assert job["entry"]["quoted_cost_usd"] == "0.010000000000000003"
        # Finishing the import releases the single worker slot just after publishing the status.
        deadline = monotonic() + 2
        while lse_import._active and monotonic() < deadline:
            sleep(0.01)
        assert not lse_import._active
        assert client.post(SUBMIT, json=approval, headers=REVIEW_HEADERS).status_code == 409
        assert fixture.requests.count("timeseries.get_range") == 1


def test_databento_price_increase_emits_fresh_untransferred_quote():
    fixture = DbFixture(cost=["0.01", "0.01", "0.02"])
    app, source = _paid_fixture(fixture)
    assert not source.allow_metered_history
    with TestClient(app, base_url="http://127.0.0.1:7787") as client:
        selection = _paid_selection()
        first = client.post(SUBMIT, json=selection, headers=REVIEW_HEADERS)
        approved = first.json()["detail"]
        response = client.post(SUBMIT, headers=REVIEW_HEADERS, json={**selection,
            "quote_id": approved["quote_id"], "approve_amount": approved["amount"]})
        assert response.status_code == 200, response.text
        url = SUBMIT + "/" + response.json()["job_id"]
        job = _poll_job(client, url, REVIEW_HEADERS)
        assert job["status"] == "failed" and job["error_status"] == 402
        detail = job["error_detail"]
        assert detail["amount"] == "0.02" and detail["quote_id"] != approved["quote_id"]
        assert "quote_id" not in client.get(url).json()["error_detail"]
        assert "timeseries.get_range" not in fixture.requests
        assert not any(row.get("source") == "databento-import" for row in userdata.load_manifest().values())


def test_databento_changed_connection_and_expired_price_are_refused(monkeypatch):
    fixture = DbFixture(cost="0.01")
    source = fixture.source()
    other = fixture.source()
    try:
        selection = body("XNAS.ITCH", "aBc", "orders")
        with pytest.raises(imports.PriceQuote) as result:
            imports.prepare(source, selection, userdata, review_window=True)
        detail = result.value.detail
        selection.quote_id, selection.approve_amount = detail["quote_id"], detail["amount"]
        with pytest.raises(imports.ImportProblem, match="connection"):
            imports.prepare(other, selection, userdata, review_window=True)
        monkeypatch.setattr(imports.time, "monotonic", lambda: float("inf"))
        with pytest.raises(imports.ImportProblem, match="expired"):
            imports.prepare(source, selection, userdata, review_window=True)
        assert "timeseries.get_range" not in fixture.requests
    finally:
        source.close()
        other.close()


def test_databento_approved_import_can_use_lower_price_with_chart_preference_off():
    fixture = DbFixture(cost=["0.020", "0.015", "0.015"])
    source = fixture.source()
    assert not source.allow_metered_history
    try:
        selection = body("XNAS.ITCH", "aBc", "orders")
        with pytest.raises(imports.PriceQuote) as result:
            imports.prepare(source, selection, userdata, review_window=True)
        detail = result.value.detail
        assert detail["amount"] == "0.020"
        selection.quote_id, selection.approve_amount = detail["quote_id"], detail["amount"]
        spec = imports.prepare(source, selection, userdata, review_window=True)
        job = {}
        imports.download(source, spec, userdata, job)
        assert job["entry"]["quoted_cost_usd"] == "0.015"
        assert fixture.requests.count("timeseries.get_range") == 1
    finally:
        source.close()


@pytest.mark.parametrize("fault", ["truncated", "transport", "vendor", "schema", "range", "unframed"])
def test_databento_incomplete_short_archive_does_not_commit(fault):
    fixture = DbFixture()
    fixture.stream_fault = fault
    source = fixture.source()
    try:
        selection = body("XNAS.ITCH", "aBc", "orders", start=f"{DAY}T00:00:00Z", end=f"{DAY}T00:00:02Z")
        spec = imports.prepare(source, selection, userdata)
        with pytest.raises(imports.ImportProblem) as error:
            imports.download(source, spec, userdata, {})
        assert error.value.status == 502
        assert not userdata.load_manifest()
        assert not list(userdata.data_dir().glob("*.csv"))
    finally:
        source.close()


def test_databento_short_archive_limit_sentinel_refuses_partial_file(monkeypatch):
    monkeypatch.setattr(imports, "MAX_ROWS", 1)
    fixture = DbFixture(count=285518)
    source = fixture.source()
    try:
        selection = body("XNAS.ITCH", "aBc", "orders", start=f"{DAY}T00:00:00Z", end=f"{DAY}T00:00:02Z")
        spec = imports.prepare(source, selection, userdata)
        with pytest.raises(imports.ImportProblem) as error:
            imports.download(source, spec, userdata, {})
        assert error.value.status == 413
        assert fixture.transferred_params["limit"] == ["2"]
        assert not userdata.load_manifest()
    finally:
        source.close()


def test_oversized_paid_archive_is_rejected_before_approval():
    fixture = DbFixture(cost=1, count=10_000_001)
    source = fixture.source()
    try:
        meta = imports.overview(source, "XNAS.ITCH")["meta"]
        assert meta["max_import_rows"] == 10_000_000
        with pytest.raises(imports.ImportProblem, match="10,000,000 rows") as error:
            imports.prepare(source, body("XNAS.ITCH", "aBc", "orders"), userdata, review_window=True)
        assert error.value.status == 413
        assert not imports._QUOTES and "timeseries.get_range" not in fixture.requests
    finally:
        source.close()


def test_wide_archive_appends_late_fields_and_preserves_filing_order(monkeypatch):
    day = 86_400 * imports.NANO
    rows = [(STAMP, {"ticker": "AAPL", "description": "late\nstatement"}),
            (STAMP - day, {"ticker": "AAPL", "extra": {"amount": 25}}),
            (STAMP - day, {"ticker": "AAPL", "description": "restated", "year": 2026})]
    monkeypatch.setattr(imports, "_massive", lambda *_: (row for row in rows))
    source = SimpleNamespace(name="massive", closed=False, _lock=RLock())
    spec = {"kind": "archive", "dataset": "stocks", "product": "balance_sheets", "connection_current": None,
            "timeframe": None, "symbol": "AAPL", "name": "AAPL", "source": "massive-import", "folder": "Massive",
            "start": datetime.fromtimestamp((STAMP - day) // imports.NANO, timezone.utc),
            "end": datetime.fromtimestamp(STAMP // imports.NANO + 1, timezone.utc)}
    job = {}
    imports.download(source, spec, userdata, job)
    path = userdata.dataset_path(job["entry"]["symbol"])
    with path.open(newline="") as stream:
        reader = csv.DictReader(stream)
        assert reader.fieldnames == ["time", "ticker", "description", "extra", "year"]
        earliest, restated, latest = reader
    assert earliest["extra"] == '{"amount":25}' and earliest["description"] == ""
    assert restated["description"] == "restated" and restated["year"] == "2026"
    assert latest["description"] == "late\nstatement" and latest["extra"] == latest["year"] == ""
    assert [early["time"] for early in (earliest, restated)] == [imports._iso_ns(STAMP - day)] * 2
    assert latest["time"] == imports._iso_ns(STAMP)


def test_full_library_drive_removes_partial_personal_download(monkeypatch):
    fixture = DbFixture()
    source = fixture.source()
    try:
        spec = imports.prepare(source, body("XNAS.ITCH", "aBc", "orders"), userdata)
        def disk_full(_fd):
            raise OSError(errno.ENOSPC, "Disk full")
        monkeypatch.setattr(imports.os, "fsync", disk_full)
        with pytest.raises(imports.ImportProblem, match="drive containing My Data") as err:
            imports.download(source, spec, userdata, {})
        assert err.value.status == 507
        assert not userdata.load_manifest()
        assert not list(userdata.data_dir().glob(".lse-import-*"))
        assert not list(userdata.data_dir().glob("*.csv"))
    finally:
        source.close()


class HistoricalMetadataFixture(DbFixture):
    datasets = ("OPRA.PILLAR", "GLBX.MDP3", "XNAS.ITCH", "XEUR.EOBI", "ARCX.PILLAR")

    def __init__(self, *, denied=(), pause=None, costs=0):
        super().__init__(cost=costs)
        self.denied, self.pause = set(denied), pause
        self.probes = []
        self.options = "SPY   261218C00600000"

    def __call__(self, request):
        path = request.url.path.removeprefix("/v0/")
        dataset = request.url.params.get("dataset")
        self.requests.append(path)
        start = str(DAY)
        end = str(DAY + timedelta(days=1))
        bounds = {"start": start, "end": end}
        if path == "metadata.list_datasets":
            return httpx.Response(200, json=self.datasets)
        if path == "metadata.list_publishers":
            return httpx.Response(200, json=[])
        if path == "metadata.list_schemas":
            self.probes.append(dataset)
            if self.pause:
                self.pause.wait(timeout=3)
            if dataset in self.denied:
                return httpx.Response(403, json={"detail":{"case":"fixture-licence-denied"}})
            schemas = {
                "OPRA.PILLAR": ["cmbp-1", "cbbo-1m", "tcbbo", "trades", "mbo", "ohlcv-1m"],
                "GLBX.MDP3": ["mbp-10", "ohlcv-1m", "mbo"],
                "XNAS.ITCH": ["mbo", "trades", "ohlcv-1m"],
                "XEUR.EOBI": ["ohlcv-1m", "mbp-1"],
                "ARCX.PILLAR": ["ohlcv-1m"],
            }
            return httpx.Response(200, json=schemas[dataset])
        if path == "metadata.get_dataset_range":
            if dataset == "XEUR.EOBI":
                return httpx.Response(200, json=bounds)
            schemas = {
                "OPRA.PILLAR": {"cmbp-1": bounds, "cbbo-1m": bounds,
                                "trades": bounds, "ohlcv-1m": bounds, "tcbbo": bounds},
                "GLBX.MDP3": {"mbp-10": bounds, "ohlcv-1m": bounds, "mbo": bounds},
                "XNAS.ITCH": {"mbo": bounds, "trades": bounds, "ohlcv-1m": bounds},
                "ARCX.PILLAR": {},
            }
            return httpx.Response(200, json={**bounds, "schema": schemas[dataset]})
        values = parse_qs(request.content.decode())
        if values.get("symbols") == ["ALL_SYMBOLS"]:
            assert path == "metadata.get_record_count"  # empty sample must never be priced
            assert values["stype_in"] == ["raw_symbol"]
            return httpx.Response(200, json=0)
        assert values["dataset"] == ["OPRA.PILLAR"] and values["symbols"] == [self.options]
        if path == "symbology.resolve":
            assert values["stype_in"] == ["raw_symbol"] and values["stype_out"] == ["instrument_id"]
            assert values["start_date"] == [start] and values["end_date"] == [end]
            return httpx.Response(200, json={"result": {self.options: [{"s": "123"}]}})
        schema = values["schema"][0]
        assert schema in {"cmbp-1", "cbbo-1m", "tcbbo"}
        if path == "metadata.get_cost":
            assert "stype_out" not in values
            return httpx.Response(200, text=str(self.cost))
        if path == "metadata.get_record_count":
            return httpx.Response(200, json=1)
        assert path == "timeseries.get_range"
        assert self.cost == 0
        self.transferred_params = values
        record = {
            "hd":{"rtype":{"cmbp-1":177, "cbbo-1m":193, "tcbbo":194}[schema], "instrument_id":123,
                  "ts_event":str((1 << 64) - 1 if schema == "cbbo-1m" else STAMP)},
            "ts_recv":str(STAMP), "price":"100", "size":3, "side":"A",
            "levels":[{"bid_px":"100", "ask_px":"101", "bid_sz":4, "ask_sz":5, "bid_pb":31, "ask_pb":32}],
        }
        if schema != "cbbo-1m":
            record["action"] = "T" if schema == "tcbbo" else "A"
        return httpx.Response(200, content=(json.dumps(record) + "\n").encode())


def test_databento_discovery_is_key_scoped_lazy_and_does_not_price_empty_or_transfer():
    from threading import Event
    release = Event()
    fixture = HistoricalMetadataFixture(denied=("ARCX.PILLAR",), pause=release)
    other_fixture = HistoricalMetadataFixture(denied=("OPRA.PILLAR", "XEUR.EOBI"))
    provider, other = fixture.source(), other_fixture.source()
    try:
        first = imports.overview(provider)["meta"]
        assert first["discovery"]["pending"] and first["datasets"] == []
        assert "Checking" in first["discovery"]["detail"]
        for _ in range(4):
            assert imports.overview(provider, refresh=True)["meta"]["discovery"]["pending"]
        assert len(fixture.probes) <= 1
        release.set()
        second = imports.overview(other)["meta"]
        assert second["discovery"]["pending"]
        deadline = monotonic() + 6
        while monotonic() < deadline:
            a = imports.overview(provider)["meta"]
            b = imports.overview(other)["meta"]
            if not a["discovery"]["pending"] and not b["discovery"]["pending"]:
                break
            sleep(.05)
        assert a["datasets"] == ["OPRA.PILLAR", "GLBX.MDP3", "XNAS.ITCH", "XEUR.EOBI"]
        assert b["datasets"] == ["GLBX.MDP3", "XNAS.ITCH"]
        assert fixture.probes[:3] == ["XNAS.ITCH", "GLBX.MDP3", "OPRA.PILLAR"]
        assert len(fixture.probes) == len(fixture.datasets)
        assert not ({"metadata.get_cost", "timeseries.get_range", "symbology.resolve"} &
                    set(fixture.requests + other_fixture.requests))
        choices = imports.overview(provider, "XEUR.EOBI")["meta"]["historical_schemas"]
        assert choices["quotes"][0]["scope"] == "dataset"
    finally:
        release.set()
        provider.close()
        other.close()


@pytest.mark.parametrize("schema", ["cmbp-1", "cbbo-1m", "tcbbo"])
def test_opra_exact_search_and_included_consolidated_quotes(schema):
    fixture = HistoricalMetadataFixture()
    provider = fixture.source()
    try:
        overview = imports.overview(provider, "OPRA.PILLAR")
        assert overview["products"] == ["candles", "trades", "quotes"]
        quote_schemas = overview["meta"]["historical_schemas"]["quotes"]
        assert [row["id"] for row in quote_schemas] == ["cmbp-1", "cbbo-1m", "tcbbo"]
        assert quote_schemas[0]["scope"] == "schema"
        assert imports.catalogue(provider, "OPRA.PILLAR", "SPY", "", 100)["rows"] == []
        assert "symbology.resolve" not in fixture.requests
        directory = imports.catalogue(provider, "OPRA.PILLAR", fixture.options, "", 100)
        assert directory["rows"] == [{"symbol": fixture.options, "name": fixture.options}]
        assert fixture.requests.count("symbology.resolve") == 1
        spec = imports.prepare(provider, body("OPRA.PILLAR", fixture.options, "quotes", archive_schema=schema), userdata)
        assert spec["schema"] == schema
        job = {}
        imports.download(provider, spec, userdata, job)
        assert job["entry"]["rows"] == 1
        assert fixture.transferred_params["schema"] == [schema]
        assert job["entry"]["source_schema"] == schema
        records = list(csv.DictReader(userdata.dataset_path(job["entry"]["symbol"]).read_text().splitlines()))
        assert int(json.loads(records[0]["levels"])[0]["bid_pb"]) == 31
        assert records[0]["time"] == imports._iso_ns(STAMP)
        if schema == "cbbo-1m":
            assert int(records[0]["hd_ts_event"]) == (1 << 64) - 1
    finally:
        provider.close()


def test_selected_databento_schema_is_never_substituted_and_nonzero_opra_stays_untransferred():
    fixture = HistoricalMetadataFixture(costs="0.010")
    provider = fixture.source()
    try:
        with pytest.raises(imports.ImportProblem, match="schema offered"):
            imports.prepare(provider, body("OPRA.PILLAR", fixture.options, "quotes", archive_schema="mbp-1"), userdata)
        assert "metadata.get_cost" not in fixture.requests
        with pytest.raises(imports.PriceQuote) as price:
            imports.prepare(provider, body("OPRA.PILLAR", fixture.options, "quotes", archive_schema="cmbp-1"), userdata)
        assert price.value.detail["amount"] == "0.010"
        assert "timeseries.get_range" not in fixture.requests
    finally:
        provider.close()


@pytest.mark.parametrize(("schema", "rtype", "fields"), [
    ("definition", 19, {"raw_symbol": "AAPL", "security_update_action": "A", "expiration": None}),
    ("status", 18, {"action": 7, "is_trading": "Y", "is_short_sell_restricted": None}),
    ("statistics", 24, {"stat_type": 6, "quantity": "134", "price": None}),
    ("imbalance", 20, {"auction_type": "O", "side": "B", "total_imbalance_qty": 125}),
])
def test_databento_native_raw_schemas_preserve_fields_and_use_index_time(schema, rtype, fields):
    class NativeFixture(DbFixture):
        def __call__(self, request):
            path = request.url.path.removeprefix("/v0/")
            if path == "metadata.list_schemas":
                return httpx.Response(200, json=[schema])
            if path in ("metadata.get_cost", "metadata.get_record_count"):
                self.requests.append(path)
                values = parse_qs(request.content.decode())
                assert values["schema"] == [schema] and values["symbols"] == ["AAPL"]
                return httpx.Response(200, json=0 if path == "metadata.get_cost" else 1)
            if path == "timeseries.get_range":
                self.requests.append(path)
                self.transferred_params = parse_qs(request.content.decode())
                record = {"hd": {"rtype": rtype, "instrument_id": 123,
                                 "ts_event": str(STAMP - imports.NANO)},
                          "ts_recv": str(STAMP), **fields}
                return httpx.Response(200, content=(json.dumps(record) + "\n").encode())
            return super().__call__(request)

    fixture = NativeFixture()
    provider = fixture.source()
    try:
        choice = imports.overview(provider, "XNAS.ITCH")["meta"]["historical_schemas"][schema][0]
        assert choice["id"] == schema
        stop = f"{DAY}T00:10:00Z"
        spec = imports.prepare(provider, body("XNAS.ITCH", "AAPL", schema, archive_schema=schema,
                                              start=f"{DAY}T00:00:00Z", end=stop), userdata)
        job = {}
        imports.download(provider, spec, userdata, job)
        day_bound = schema in ("definition", "status")
        assert ("metadata.get_record_count" not in fixture.requests) == day_bound
        assert ("limit" in fixture.transferred_params) == day_bound
        assert fixture.transferred_params["end"] == [stop.replace("Z", "+00:00")]
        row, = csv.DictReader(userdata.dataset_path(job["entry"]["symbol"]).read_text().splitlines())
        assert row["time"] == imports._iso_ns(STAMP)
        assert int(row["hd_ts_event"]) == STAMP - imports.NANO
        assert all(row[key] == ("" if value is None else str(value)) for key, value in fields.items())
    finally:
        provider.close()


def test_databento_background_discovery_resumes_after_rate_limit(monkeypatch):
    class LimitedFixture(HistoricalMetadataFixture):
        def __call__(self, request):
            if (request.url.path.endswith("metadata.list_schemas")
                    and request.url.params["dataset"] == "GLBX.MDP3" and not self.limited):
                self.limited = True
                self.probes.append("GLBX.MDP3")
                return httpx.Response(429)
            return super().__call__(request)

    def settled(provider):
        deadline = monotonic() + 5
        while monotonic() < deadline:
            meta = imports.overview(provider)["meta"]
            if not meta["discovery"]["pending"]:
                return meta
            sleep(.05)
        pytest.fail("Databento catalogue did not settle")

    fixture = LimitedFixture(denied=("ARCX.PILLAR",))
    fixture.limited = False
    provider = fixture.source()
    try:
        limited = settled(provider)
        assert limited["datasets"] == ["XNAS.ITCH"]
        assert limited["discovery"]["retry_after"] > 0
        assert imports.overview(provider, refresh=True)["meta"]["datasets"] == ["XNAS.ITCH"]
        with provider._lock:
            provider._archive_discovery["expires"] = monotonic() - 1
        resumed = settled(provider)
        assert "XEUR.EOBI" in resumed["datasets"]
        assert fixture.probes[:4] == ["XNAS.ITCH", "GLBX.MDP3", "GLBX.MDP3", "OPRA.PILLAR"]
        assert fixture.probes.count("XNAS.ITCH") == 1
    finally:
        provider.close()
