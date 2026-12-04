import csv
from datetime import datetime, timezone
import hashlib
from types import SimpleNamespace

import httpx
import pytest

from lse_terminal.engine import macro_import as macro
from lse_terminal.engine.lse_global_import import GlobalClient, GlobalProblem, free_earliest
from lse_terminal.providers import userdata


CODE = {
    "observation": "US.industrial_production",
    "release": "US.ISM Manufacturing PMI",
    "yield": "US.10Y",
}
DAY = "2025-02-01"
OLD = "1900-01-01"
KEY = "only-the-mock-customer-key"


class Stream(httpx.SyncByteStream):
    def __init__(self, data):
        self.data = data

    def __iter__(self):
        yield self.data[:10]
        yield self.data[10:]


class Archive:
    def __init__(self, plan="free", rows=2):
        self.plan = plan
        self.rows = rows
        self.charged = None
        self.calls = []
        self.catalogue_first = OLD
        self.catalogue_last = "2026-12-31"
        self.series_code = None
        self.bad = None
        self.current = True
        self.client = GlobalClient(KEY, transport=httpx.MockTransport(self.handle),
                                   check_current=lambda: self.current)

    def handle(self, req):
        assert req.headers["X-API-Key"] == KEY
        path, params = req.url.path.rsplit("/v3/", 1)[-1], dict(req.url.params)
        self.calls.append((path, params))
        if path == "usage":
            return httpx.Response(200, json={"plan": self.plan, "product": "global", "markets": [],
                                            "calls_per_minute": -1, "rows": {"per_export": 10}})
        if path == "macro":
            if not params:
                return httpx.Response(200, json={"kinds": [
                    {"kind": kind, "series": 88, "countries": 50,
                     "first": self.catalogue_first, "last": self.catalogue_last} for kind in CODE
                ]})
            kind = params["kind"]
            row = {"kind": kind, "code": self.series_code or CODE[kind],
                   "first": self.catalogue_first, "last": self.catalogue_last, "name": "National series",
                   "category": "Industry", "country": "US", "frequency": "monthly", "unit": "index"}
            return httpx.Response(200, json={"series": [row], "total": 1 if "code" in params else 2})
        assert params["code"] == CODE[params["kind"]] and params["format"] == "csv"
        if path == "macro/estimate":
            return httpx.Response(200, json={"rows": self.rows, "estimated_bytes": 99999})
        assert path == "macro/export"
        kind = params["kind"]
        if kind == "release":
            data = ("released_at,actual,previous,consensus,forecast\n"
                    f'{DAY} 13:30:00.123456789,"51.2%",47.8%,50.0%,\n'
                    f'{DAY} 13:30:00.123456789,"49.2, revised",,,\n').encode()
        else:
            header = "day,close" if kind == "yield" else "day,value"
            data = f"{header}\n{DAY},1.25\n2025-02-02,1.50\n".encode()
        if self.bad == "wrong_date":
            data = data.replace(DAY.encode(), b"1900-01-01")
        if self.bad == "late_key":
            self.current = False
        digest = hashlib.sha256(data).hexdigest()
        headers = {"content-type": "text/csv", "content-length": str(len(data)),
                   "x-export-rows": str(self.rows if self.charged is None else self.charged),
                   "x-checksum-sha256": digest}
        if self.bad == "digest":
            headers["x-checksum-sha256"] = "f" * 64
        return httpx.Response(200, headers=headers, stream=Stream(data))


@pytest.fixture
def source(monkeypatch, tmp_path):
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path))
    instances = []

    def make(**kwargs):
        instance = Archive(**kwargs)
        instances.append(instance)
        return instance

    yield make

    for instance in instances:
        instance.client.close()


@pytest.fixture
def earliest():
    # The Free plan's first day, worked out when the test runs. Fixed when this file was imported, it was a day behind
    # the engine's own once 00:00 UTC had passed between the suite's start and this test.
    return free_earliest({"plan": "free", "product": "global"})


def selection(kind="observation", **extras):
    return SimpleNamespace(**(dict(dataset=f"macro:{kind}", symbol=CODE[kind], product=kind,
                                  start=DAY, end="2025-02-02", folder="QA") | extras))


def test_inventory_and_industry_search_use_direct_macro_contract(source, earliest):
    f = source()
    inventory = macro.inventory(f.client)
    assert {entry["dataset"] for entry in inventory} == set(macro.KINDS)
    assert {entry["earliest"] for entry in inventory} == {earliest}
    results = macro.instruments(f.client, "macro:observation", "industrial", limit=1)
    assert results["next"] == 1 and results["total"] == 2
    assert results["rows"][0] == {"symbol": CODE["observation"], "name": "National series",
                                  "first_tick": OLD, "last_tick": f.catalogue_last, "category": "Industry",
                                  "country": "US", "frequency": "monthly", "unit": "index"}
    assert f.calls[-1] == ("macro", {"kind": "observation", "q": "industrial", "offset": "0", "limit": "1"})


def test_free_ten_calendar_years_enforced_before_estimate_including_no_start(source, earliest):
    f = source()
    with pytest.raises(GlobalProblem) as raised:
        macro.prepare(f.client, selection(start=OLD), userdata)
    assert raised.value.status == 403 and raised.value.detail == {"code": "history-limit", "earliest": earliest}
    assert f.calls == [("usage", {})]
    spec = macro.prepare(f.client, selection(start="", end=""), userdata)
    assert spec["params"]["from"] == earliest and spec["params"]["to"] == f.catalogue_last
    assert f.calls[-1][0] == "macro/estimate"
    with pytest.raises(GlobalProblem) as raised:
        macro.prepare(f.client, selection(start="", end=OLD), userdata)
    assert raised.value.code == "history-limit"
    assert f.calls[-1][0] == "macro"


def test_paid_uses_upstream_bounds_and_rejects_substitute_codes(source):
    f = source(plan="standard")
    assert macro.prepare(f.client, selection(start="", end=""), userdata)["params"]["from"] == OLD
    with pytest.raises(macro.ImportProblem) as raised:
        macro.prepare(f.client, selection(start="1899-12-31"), userdata)
    assert raised.value.status == 422
    assert f.calls[-1][0] == "macro"
    f.series_code = CODE["observation"].lower()
    with pytest.raises(GlobalProblem) as raised:
        macro.prepare(f.client, selection(), userdata)
    assert raised.value.status == 502
    assert f.calls[-1][0] == "macro"


@pytest.mark.parametrize("kind", CODE)
def test_complete_exports_reopen_and_keep_release_fields_or_chartable_value(source, kind):
    f = source()
    spec = macro.prepare(f.client, selection(kind), userdata)
    job = {}
    entry = macro.download(f.client, spec, userdata, job)
    assert entry["source_dataset"] == f"macro:{kind}" and entry["source_product"] == kind
    assert entry["source_symbol"] == CODE[kind] and entry["requested_end_inclusive"] is True
    assert entry["rows"] == 2 and userdata.load_manifest()[entry["symbol"]]["rows"] == 2
    with userdata.dataset_path(entry["symbol"]).open(newline="") as file:
        saved = list(csv.DictReader(file))
    if kind == "release":
        assert entry["kind"] == "archive"
        assert saved[0]["time"] == f"{DAY}T13:30:00.123456789Z"
        assert saved[1]["actual"] == "49.2, revised"
    else:
        assert entry["kind"] == "series" and entry["columns"] == ["time", "value"]
        assert saved[0] == {"time": str(int(datetime(2025, 2, 1, tzinfo=timezone.utc).timestamp()) * 1000),
                            "value": "1.25"}
    assert job["status"] == "done"
    assert len(list(userdata.data_dir().iterdir())) == 2


@pytest.mark.parametrize("bad,status", [("digest", 502), ("wrong_date", 502), ("late_key", 409)])
def test_failure_has_no_partial_dataset(source, bad, status):
    f = source()
    f.bad = bad
    with pytest.raises(GlobalProblem) as raised:
        macro.download(f.client, macro.prepare(f.client, selection(), userdata), userdata, {})
    assert raised.value.status == status
    assert userdata.load_manifest() == {} and not list(userdata.data_dir().iterdir())


@pytest.mark.parametrize("kind", CODE)
@pytest.mark.parametrize("charged", [1, 3])
def test_complete_file_is_not_held_to_the_rows_charged(source, kind, charged):
    # X-Export-Rows is what LSE charged for the export. The file is proved whole by its length and SHA-256.
    f = source()
    f.charged = charged
    job = {}
    entry = macro.download(f.client, macro.prepare(f.client, selection(kind), userdata), userdata, job)
    assert entry["rows"] == 2 and userdata.load_manifest()[entry["symbol"]]["rows"] == 2
    assert job["status"] == "done" and job["detail"] == "Imported 2 rows"


def test_plan_row_allowance_is_checked_before_download(source):
    f = source(rows=11)
    with pytest.raises(GlobalProblem) as raised:
        macro.prepare(f.client, selection(), userdata)
    assert raised.value.status == 413
    assert f.calls[-1][0] == "macro/estimate"
