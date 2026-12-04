import json
from datetime import datetime, timedelta, timezone
from threading import Event
from time import monotonic
from urllib.parse import parse_qs

import httpx

from lse_terminal.engine import databento_pricing, personal_import
from lse_terminal.providers.personal.databento import Databento


def test_completed_weekday_inside_the_quoted_schema_window():
    now = datetime(2026, 12, 7, 14, 0, tzinfo=timezone.utc)
    schemas = {"candles": [
        {"id": "ohlcv-1d", "start": "2026-12-01T00:00:00Z", "end": "2026-12-07T15:30:00Z"},
        {"id": "ohlcv-1m", "start": "2026-12-01T00:00:00Z", "end": "2026-12-07T15:30:00Z"},
    ]}
    request = databento_pricing.sample_parameters("XNAS.ITCH", schemas, now)
    assert request == {"dataset": "XNAS.ITCH", "symbols": "ALL_SYMBOLS", "stype_in": "raw_symbol",
                       "schema": "ohlcv-1d", "start": "2026-12-04T00:00:00+00:00",
                       "end": "2026-12-05T00:00:00+00:00"}
    schemas["candles"][0]["start"] = "2026-12-04T00:10:00Z"
    assert databento_pricing.sample_parameters("XNAS.ITCH", schemas, now)["schema"] == "ohlcv-1m"
    schemas["candles"][1]["end"] = "2026-10-10T00:00:00Z"
    assert databento_pricing.sample_parameters("XNAS.ITCH", schemas, now) is None


class MetadataFixture:
    def __init__(self):
        self.datasets = ["XNAS.ITCH", "GLBX.MDP3", "OPRA.PILLAR", "XEUR.EOBI", "XASE.PILLAR", "ARCX.PILLAR", "XNAS.BASIC"]
        self.price = {"XNAS.ITCH": "0.000", "GLBX.MDP3": "0.00000271", "OPRA.PILLAR": "0"}
        self.records = {"OPRA.PILLAR": 0}
        self.denied = {"XEUR.EOBI"}
        self.rate_limit = set()
        self.requests = []

    def source(self):
        provider = Databento("fixture-token")
        provider.http.close()
        provider.http = httpx.Client(base_url="https://hist.databento.com/v0/", transport=httpx.MockTransport(self),
                                     auth=("fixture-token", ""))
        return provider

    def __call__(self, request):
        assert request.url.host == "hist.databento.com"
        path = request.url.path.rsplit("/", 1)[-1]
        fields = parse_qs(request.content.decode()) if request.method == "POST" else request.url.params
        dataset = fields.get("dataset")
        if isinstance(dataset, list):
            dataset = dataset[0]
        self.requests.append((path, dataset))
        if path == "metadata.list_datasets":
            return httpx.Response(200, json=self.datasets)
        if path == "metadata.list_publishers":
            return httpx.Response(200, json=[])
        if path == "metadata.list_schemas":
            return httpx.Response(200, json=["ohlcv-1d", "trades"])
        if path == "metadata.get_dataset_range":
            end = datetime.now(timezone.utc)
            window = {"start": (end - timedelta(days=30)).isoformat(), "end": end.isoformat()}
            return httpx.Response(200, json={**window, "schema": {"ohlcv-1d": window, "trades": window}})
        assert request.method == "POST" and path in ("metadata.get_record_count", "metadata.get_cost")
        assert fields["symbols"] == ["ALL_SYMBOLS"]
        assert fields["stype_in"] == ["raw_symbol"]
        assert fields["schema"] == ["ohlcv-1d"]
        assert "limit" not in fields and "stype_out" not in fields
        start, end = (datetime.fromisoformat(fields[name][0]) for name in ("start", "end"))
        assert start.weekday() < 5 and end - start == timedelta(days=1)
        assert start.hour == start.minute == start.second == 0
        if (path, dataset) in self.rate_limit:
            self.rate_limit.remove((path, dataset))
            return httpx.Response(429)
        if path == "metadata.get_record_count":
            return httpx.Response(200, json=self.records.get(dataset, 8))
        if dataset in self.denied:
            return httpx.Response(403)
        return httpx.Response(200, content=self.price.get(dataset, "0").encode(), headers={"content-type": "application/json"})


def settled(source):
    deadline = monotonic() + 6
    while monotonic() < deadline:
        meta = personal_import.overview(source)["meta"]
        if not meta["discovery"]["pending"]:
            return meta
        Event().wait(.03)
    raise AssertionError("Databento catalogue worker did not settle")


def resume(source):
    with source._lock:
        source._archive_discovery["expires"] = monotonic() - 1
    return settled(source)


def test_catalogue_only_prices_nonempty_samples_and_bounds_each_batch():
    fixture = MetadataFixture()
    fixture.price["XASE.PILLAR"] = json.dumps("not a price")
    provider = fixture.source()
    try:
        first = settled(provider)
        assert first["discovery"]["retry_after"] > 0
        assert len(first["datasets"]) == personal_import.DB_DISCOVERY_BATCH
        assert len(fixture.requests) <= 2 + 4 * personal_import.DB_DISCOVERY_BATCH
        assert first["pricing_samples"]["XNAS.ITCH"]["usd"] == "0"
        assert first["pricing_samples"]["GLBX.MDP3"]["usd"] == "0.00000271"
        assert {"OPRA.PILLAR", "XEUR.EOBI", "XASE.PILLAR"}.isdisjoint(first["pricing_samples"])
        assert ("metadata.get_record_count", "OPRA.PILLAR") in fixture.requests
        assert ("metadata.get_cost", "OPRA.PILLAR") not in fixture.requests
        final = resume(provider)
        assert final["datasets"] == fixture.datasets
        assert not final["discovery"]["retry_after"]
        assert final["pricing_samples"]["XNAS.BASIC"]["usd"] == "0"
        assert fixture.requests.count(("metadata.get_cost", "XNAS.ITCH")) == 1
    finally:
        provider.close()


def test_pricing_rate_limit_retains_available_dataset_and_resumes():
    fixture = MetadataFixture()
    fixture.datasets = fixture.datasets[:3]
    fixture.rate_limit.add(("metadata.get_cost", "GLBX.MDP3"))
    provider = fixture.source()
    try:
        limited = settled(provider)
        assert limited["datasets"] == ["XNAS.ITCH", "GLBX.MDP3"]
        assert limited["discovery"]["retry_after"] > 0
        assert limited["pricing_samples"]["XNAS.ITCH"]["usd"] == "0"
        assert "GLBX.MDP3" not in limited["pricing_samples"]
        final = resume(provider)
        assert final["pricing_samples"]["GLBX.MDP3"]["usd"] == "0.00000271"
        assert fixture.requests.count(("metadata.get_cost", "XNAS.ITCH")) == 1
    finally:
        provider.close()
