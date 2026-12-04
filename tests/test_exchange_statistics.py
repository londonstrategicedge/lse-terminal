import csv
from datetime import datetime
import hashlib
import io
from types import SimpleNamespace

import httpx
import pytest

from lse_terminal.engine import exchange_import as imports, lse_global_import, market_account
from lse_terminal.providers import userdata

DAY = "2024-03-18"
CONTRACT = "ZNM4"
STATISTICS = imports.CME_STATISTICS
COLUMNS = ("trade_date", "symbol", "instrument_id", "figure", "stat_type", "price", "quantity",
           "settlement_status", "settlement_basis", "time", "received_time", "reference_date",
           "assigned_by", "update_action", "stat_flags", "sequence", "channel_id", "send_delta_ns")


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setattr(userdata.cfg, "config_dir", lambda: tmp_path)
    monkeypatch.setattr(market_account, "get_lse_api_key", lambda: "fixture-primary")
    monkeypatch.setattr(market_account, "linked", lambda key: {"cme": "fixture-cme", "nasdaq": "fixture-nasdaq"})
    monkeypatch.setattr(imports.Archive, "pace", imports.Archive.current)


def selection(**values):
    return SimpleNamespace(**{"dataset": STATISTICS, "symbol": CONTRACT, "product": "statistics",
                              "timeframe": "", "start": DAY, "end": DAY, "folder": "CME QA", **values})


def body_rows(trade_date=DAY, symbol=CONTRACT):
    return [[trade_date, symbol, "18446744073709551614", "settlement_price", "1", "109.8125", "",
             "final", "actual", "2024-03-18 15:40:00.123456789", "2024-03-18 15:40:00.123456790",
             DAY, "reference_date", "A", "1", "9007199254740993", "310", "17"]]


class Fixture:
    def __init__(self, market="cme", product=None, months=-1, **changes):
        self.market = market
        self.plan_product = product or market
        self.months = months
        self.calls = []
        self.changes = changes

    def __call__(self, request):
        assert request.url.host == "download.lsedemo.com"
        assert request.headers["X-API-Key"] == "fixture-" + self.market
        assert "key" not in request.url.params
        path = request.url.path.removeprefix("/v3/")
        self.calls.append(path)
        if path == "usage":
            return httpx.Response(200, json={"product": self.plan_product, "markets": [self.market],
                "levels": {self.market: ["L1"]}, "history": {self.market: {"l1": self.months}},
                "calls_per_minute": -1, "rows": self.changes.get("allowance", {"per_export": 2})})
        if path == "markets":
            return httpx.Response(200, json={"markets": [{"folder": self.market, "allowed": True, "enabled": True,
                                                        "capabilities": {"candles": True, "trades": True}}]})
        if path == "reference" and not request.url.params:
            if self.changes.get("registry_error"):
                return httpx.Response(502, json={"code": "unavailable"})
            if self.changes.get("network_error"):
                raise httpx.ConnectError("Statistics directory timed out", request=request)
            return httpx.Response(200, json={"datasets": [] if self.changes.get("unlisted") else [
                {"dataset": STATISTICS, "time_column": "trade_date", "columns": self.changes.get("columns", COLUMNS), "rows": 300,
                 "first": DAY, "last": "2026-01-01"}]})
        if path == "reference":
            assert request.url.params["dataset"] == STATISTICS and request.url.params["q"] == "ZN"
            return httpx.Response(200, json={"total": 2, "series": [{"symbol": CONTRACT, "name": "10-Year T-Note",
                                                                 "first": DAY, "last": DAY, "rows": 1}]})
        assert dict(request.url.params) == {"dataset": STATISTICS, "symbol": CONTRACT, "from": DAY, "to": DAY, "format": "csv"}
        if path == "reference/estimate":
            return httpx.Response(200, json={"rows": self.changes.get("estimate", 1)})
        assert path == "reference/export"
        text = io.StringIO(newline="")
        writer = csv.writer(text)
        writer.writerow(COLUMNS)
        writer.writerows(body_rows(self.changes.get("trade_date", DAY), self.changes.get("symbol", CONTRACT)))
        raw = text.getvalue().encode()
        return httpx.Response(200, stream=httpx.ByteStream(raw),
                              headers={"content-type": "text/csv", "content-length": str(len(raw)),
                                       "x-export-rows": "1", "x-checksum-sha256": self.changes.get("checksum", hashlib.sha256(raw).hexdigest())})

    def archive(self):
        return imports.Archive("fixture-primary", self.market, base_url=imports.ARCHIVE_ORIGINS[1],
                               transport=httpx.MockTransport(self))


def test_cme_statistics_discovery_contract_page_and_csv_reopen():
    fixture = Fixture()
    archive = fixture.archive()
    with archive.http:
        info = archive.overview(userdata)
        assert info["meta"]["datasets"] == ["cme", STATISTICS]
        assert info["meta"]["groups"] == [["CME", ["cme", STATISTICS]]]
        assert info["reference"] == [] and info["products"] == ["candles", "trades"]
        group = info["meta"]["dataset_info"][STATISTICS]
        assert group["kind"] == "reference" and group["first"] == DAY
        assert group["products"] == [{"id": "statistics", "name": "Daily statistics", "earliest": None, "timeframes": []}]
        assert info["meta"]["dataset_info"]["cme"]["products"][1]["timeframes"] == ["tick"]
        page = archive.catalogue(STATISTICS, "ZN", 0, 1)
        assert page["rows"][0]["symbol"] == CONTRACT and page["rows"][0]["first"] == DAY and page["next"] == 1
        spec = imports.prepare(archive, selection(), userdata)
        job = {}
        entry = imports.download(archive, spec, userdata, job)
    assert fixture.calls[-2:] == ["reference/estimate", "reference/export"]
    assert job["status"] == "done"
    assert entry["source_dataset"] == STATISTICS and entry["source_product"] == "statistics"
    assert userdata.load_manifest()[entry["symbol"]]["rows"] == 1
    with userdata.dataset_path(entry["symbol"]).open(newline="") as data:
        row, = csv.DictReader(data)
    assert list(row) == ["time", *("source_time" if column == "time" else column for column in COLUMNS)]
    assert row["time"] == row["trade_date"] == DAY and row["price"] == "109.8125"
    assert row["source_time"] == "2024-03-18 15:40:00.123456789"
    assert row["received_time"] == "2024-03-18 15:40:00.123456790"
    assert row["instrument_id"] == "18446744073709551614" and row["sequence"] == "9007199254740993"


@pytest.mark.parametrize(("market", "product"), [("nasdaq", "nasdaq"), ("cme", "global")])
def test_stats_never_discovered_or_queried_with_other_product(market, product):
    fixture = Fixture(market, product)
    archive = fixture.archive()
    with archive.http:
        assert STATISTICS not in archive.overview(userdata)["meta"]["datasets"]
        for action in (lambda: archive.catalogue(STATISTICS, "ZN", 0, 1),
                       lambda: imports.prepare(archive, selection(), userdata)):
            with pytest.raises(imports.ArchiveProblem) as exc:
                action()
            assert exc.value.status == 403 and exc.value.code == "plan-required"
    assert not any(path.startswith("reference") for path in fixture.calls)


@pytest.mark.parametrize("failure", ["registry_error", "network_error"])
def test_stats_registry_outage_keeps_existing_cme_discovery(failure):
    fixture = Fixture(**{failure: True})
    archive = fixture.archive()
    with archive.http:
        assert archive.overview(userdata)["meta"]["datasets"] == ["cme"]
        assert fixture.calls[-1] == "reference"


def test_statistics_registry_accepts_new_native_columns():
    fixture = Fixture(columns=["new_native_field", *reversed(COLUMNS)])
    archive = fixture.archive()
    with archive.http:
        assert STATISTICS in archive.overview(userdata)["meta"]["datasets"]


def test_stats_l1_history_denied_without_estimate_or_export():
    fixture = Fixture(months=1)
    archive = fixture.archive()
    with archive.http, pytest.raises(imports.ArchiveProblem, match="Visit Plans") as exc:
        imports.prepare(archive, selection(), userdata)
    assert exc.value.status == 403 and exc.value.code == "history-limit"
    assert "reference/estimate" not in fixture.calls


def test_stats_per_export_limit_checked_before_download():
    fixture = Fixture(estimate=3)
    archive = fixture.archive()
    with archive.http, pytest.raises(lse_global_import.GlobalProblem) as exc:
        imports.prepare(archive, selection(), userdata)
    assert exc.value.status == 413 and fixture.calls[-1] == "reference/estimate"


@pytest.mark.parametrize("changes", [{"checksum": "0" * 64}, {"trade_date": "2024-03-17"}, {"symbol": "ZNU4"}])
def test_invalid_cme_stats_receipt_or_trading_date_never_commits(changes):
    fixture = Fixture(**changes)
    archive = fixture.archive()
    with archive.http:
        spec = imports.prepare(archive, selection(), userdata)
        with pytest.raises(lse_global_import.GlobalProblem):
            imports.download(archive, spec, userdata, {})
    assert not userdata.load_manifest()
    assert not list(userdata.data_dir().iterdir())
