import csv
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
from types import SimpleNamespace

import httpx
import pytest

from lse_terminal.engine import polymarket_import as pm
from lse_terminal.providers import userdata

COND = "0x" + "a" * 64
HASH = "0x" + "b" * 64
TOKENS = [str(2**255 + n) for n in range(3)]
NOW = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
START = NOW - timedelta(days=2)
T = int(START.timestamp())


def market(**extra):
    return dict(id="123", question="A public event?", conditionId=COND, slug="event",
                clobTokenIds=json.dumps(TOKENS), outcomes='["Yes", "No", "Other"]', closed=False) | extra


def page(rows, cursor=None):
    return {"data": rows, "pagination": {"has_more": cursor is not None, "next_cursor": cursor}}


def price(ts, p="0.56", bucket=300):
    return {"timestamp": ts, "price": p, "resolution_seconds": bucket}


def trade(ts, token=TOKENS[0], **extra):
    return dict(timestamp=ts, condition_id=COND, token_id=token, side="SELL",
                size="1.25", price="0.40", transaction_hash=HASH) | extra


def body(product="prices", **extra):
    return SimpleNamespace(**(dict(dataset=pm.DATASET, product=product, symbol="123:" + TOKENS[0],
                                  timeframe="5m", start=pm._iso(START),
                                  end=pm._iso(START + timedelta(hours=1)), folder="QA") | extra))


@pytest.fixture(autouse=True)
def isolated_library(monkeypatch, tmp_path):
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path))


@pytest.fixture
def client():
    instances = []

    def make(handler):
        source = pm.Polymarket(httpx.MockTransport(handler))
        instances.append(source)
        return source

    yield make

    for source in instances:
        source.close()


def test_catalogue_pages_within_market_and_supports_resolved(client):
    requests = []

    def api(request):
        requests.append(request.url.params)
        return httpx.Response(200, json={"events": [
            {"slug": "grouped-event", "markets": [market(closed=True, umaResolutionStatus="resolved"),
                         market(id="234", closed=True, umaResolutionStatus="proposed")]},
        ], "pagination": {"hasMore": False}})

    c = client(api)
    first = pm.catalogue(c, pm.DATASET, "test", "", 2, "resolved")
    second = pm.catalogue(c, pm.DATASET, "test", first["next"], 2, "resolved")
    rows = first["rows"] + second["rows"]
    assert [row["token_id"] for row in rows] == TOKENS
    assert [row["outcome"] for row in rows] == ["Yes", "No", "Other"]
    assert all(row["resolved"] and row["market_id"] == "123" for row in rows)
    assert {row["url"] for row in rows} == {"https://polymarket.com/event/grouped-event"}
    assert second["next"] is None
    assert [q["events_status"] for q in requests] == ["closed", "closed"]
    assert [q["page"] for q in requests] == ["1", "1"]


def test_browse_uses_vendor_cursor_and_rejects_bad_app_cursor(client):
    def api(request):
        if "after_cursor" in request.url.params:
            assert request.url.params["after_cursor"] == "opaque"
            return httpx.Response(200, json={"markets": [market(id="456")], "next_cursor": None})
        return httpx.Response(200, json={"markets": [market()], "next_cursor": "opaque"})

    c = client(api)
    first = pm.catalogue(c, pm.DATASET, "", "", 3, "open")
    second = pm.catalogue(c, pm.DATASET, "", first["next"], 3, "open")
    assert {row["market_id"] for row in second["rows"]} == {"456"}
    with pytest.raises(pm.ImportProblem) as err:
        pm.catalogue(c, pm.DATASET, "", "!bad", 3)
    assert err.value.status == 400


def test_prices_paginate_store_effective_resolution_and_keep_whole_token(client):
    def api(request):
        assert request.method == "GET" and request.headers.get("authorization") is None
        if request.url.host == "gamma-api.polymarket.com":
            return httpx.Response(200, json=market())
        params = request.url.params
        assert params["token_id"] == TOKENS[0] and params["bucket_seconds"] == "300"
        if params.get("cursor") == "next":
            return httpx.Response(200, json=page([price(T + 20, "0.7500", 0), price(T + 3600)]))
        return httpx.Response(200, json=page([price(T)], "next"))

    source = client(api)
    spec = pm.prepare(source, body(), userdata)
    job = {}
    pm.download(source, spec, userdata, job)
    assert job["status"] == "done" and job["entry"]["source_product"] == "prices"
    assert job["entry"]["rows"] == 2
    with userdata.dataset_path(job["entry"]["symbol"]).open(newline="") as f:
        saved = list(csv.DictReader(f))
    assert [row["resolution_seconds"] for row in saved] == ["300", "0"]
    assert Decimal(saved[1]["price"]) == Decimal("0.75")
    assert {row["token_id"] for row in saved} == {TOKENS[0]}


def test_price_windows_are_bounded_and_range_validated(client):
    calls = []

    def api(request):
        if request.url.host == "gamma-api.polymarket.com":
            return httpx.Response(200, json=market())
        params = request.url.params
        assert "bucket_seconds" not in params
        low, high = int(params["start"]), int(params["end"])
        assert high - low <= 14 * 86400
        calls.append((low, high))
        return httpx.Response(200, json=page([price(low)]))

    c = client(api)
    old = START - timedelta(days=30)
    with pytest.raises(pm.ImportProblem) as err:
        pm.prepare(c, body(start=pm._iso(old), timeframe="1m"), userdata)
    assert err.value.status == 422
    spec = pm.prepare(c, body(start=pm._iso(old), timeframe="auto"), userdata)
    job = {}
    pm.download(c, spec, userdata, job)
    assert len(calls) == 3 and calls[0][1] == calls[1][0] and calls[1][1] == calls[2][0]
    assert job["entry"]["rows"] == 3


def test_trade_pages_order_exact_outcome_and_do_not_dedupe_equal_transactions(client):
    def api(request):
        if request.url.host == "gamma-api.polymarket.com":
            return httpx.Response(200, json=market())
        params = request.url.params
        assert {"start", "end"}.isdisjoint(params) and params["condition"] == COND
        assert params["taker_only"] == "true"
        if params.get("cursor") == "second":
            return httpx.Response(200, json=page([trade(T + 1), trade(T + 1), trade(T - 1)], "unused"))
        return httpx.Response(200, json=page([trade(T + 3600), trade(T + 3, TOKENS[1]), trade(T + 2)], "second"))

    c = client(api)
    job = {}
    pm.download(c, pm.prepare(c, body(product="trades"), userdata), userdata, job)
    assert job["entry"]["rows"] == 3
    with userdata.dataset_path(job["entry"]["symbol"]).open(newline="") as f:
        saved = list(csv.DictReader(f))
    assert [row["time"] for row in saved] == ["%sZ" % (START + timedelta(seconds=s)).strftime("%Y-%m-%dT%H:%M:%S")
                                            for s in (1, 1, 2)]
    assert {row["transaction_hash"] for row in saved} == {HASH}


@pytest.mark.parametrize("mode,status", [("cursor", 502), ("backfill", 413), ("429", 429)])
def test_trade_failures_preserve_library_and_clean_temporary_files(client, monkeypatch, tmp_path, mode, status):
    monkeypatch.setattr(pm, "MAX_TRADE_PAGES", 2)

    def api(request):
        if request.url.host == "gamma-api.polymarket.com":
            return httpx.Response(200, json=market())
        if mode == "429" and request.url.params.get("cursor"):
            return httpx.Response(429)
        token = "same" if mode == "cursor" else request.url.params.get("cursor", "") + "x"
        return httpx.Response(200, json=page([trade(T + 3)], token))

    c = client(api)
    with pytest.raises(pm.ImportProblem) as err:
        pm.download(c, pm.prepare(c, body(product="trades"), userdata), userdata, {})
    assert err.value.status == status
    assert userdata.load_manifest() == {} and not list((tmp_path / "data").iterdir())


def test_prepare_rejects_token_not_in_catalogued_market(client):
    c = client(lambda req: httpx.Response(200, json=market()))
    with pytest.raises(pm.ImportProblem) as err:
        pm.prepare(c, body(symbol="123:9"), userdata)
    assert err.value.status == 404
