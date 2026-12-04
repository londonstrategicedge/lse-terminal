import httpx
import pytest

from lse_terminal.providers.personal.base import MarketError
from lse_terminal.providers.personal.massive import Massive
from lse_terminal.providers.personal import massive_history as history


def adapter(transport):
    source = Massive("synthetic-fixture")
    source.http.close()
    source.http = httpx.Client(base_url="https://api.massive.com", transport=httpx.MockTransport(transport),
                               headers={"Authorization": "Bearer synthetic-fixture"})
    return source


def sample(status=200, rows=(), **kwargs):
    return httpx.Response(status, json={"status": "OK", "results": list(rows)}, **kwargs)


def price_row(futures=False):
    if futures:
        return {"window_start": 1795363200000000000, "open": 100, "high": 101, "low": 99, "close": 100}
    return {"t": 1795363200000, "o": 100, "h": 101, "l": 99, "c": 100}


def test_stocks_only_progress_and_cached_product_checks():
    paths = []

    def upstream(req):
        paths.append(req.url.path)
        assert req.url.host == "api.massive.com" and req.method == "GET"
        assert req.headers["authorization"] == "Bearer synthetic-fixture"
        assert req.url.params["limit"] in ("1", "60")
        if req.url.path.startswith("/v2/aggs/ticker/AAPL/"):
            return sample(rows=[price_row()])
        if req.url.path.endswith("/reference/options/contracts"):
            return sample(403)
        if req.url.path.endswith("/futures/v1/contracts"):
            return sample(403)
        return sample(403)

    source = adapter(upstream)
    try:
        confirmed, checks, scan = source.history_access.discover()
        assert confirmed == ["stocks"] and scan["pending"] and checks["fx"] == "denied"
        confirmed, products, scan = source.history_access.discover("stocks")
        assert products["candle:1m"] == products["candle:1h"] == "available"
        assert products["trades"] == "unchecked" and scan["pending"]
        confirmed, products, scan = source.history_access.discover("stocks")
        assert products["candles"] == "available"
        assert products["trades"] == products["quotes"] == "denied"
        assert not scan["pending"]
        count = len(paths)
        assert source.history_access.discover("stocks")[1] == products
        assert len(paths) == count
        for _ in range(4):
            confirmed, checks, scan = source.history_access.discover()
        assert confirmed == ["stocks"] and not scan["pending"]
        assert all(state == "denied" for market, state in checks.items() if market != "stocks")
    finally:
        source.close()


def test_limits_pause_all_discovery_then_futures_only_connection_recovers(monkeypatch):
    now = 1000
    monkeypatch.setattr(history.time, "monotonic", lambda: now)
    paths = []

    def upstream(req):
        path = req.url.path
        paths.append(path)
        if len(paths) == 1:
            return sample(429, headers={"Retry-After": "12"})
        if path == "/futures/v1/contracts":
            assert req.url.params["active"] == "true"
            return sample(rows=[{"ticker": "ESZ6"}])
        if path == "/futures/v1/aggs/ESZ6":
            assert req.url.params["resolution"] == "1session"
            return sample(rows=[price_row(futures=True)])
        return sample(403)

    source = adapter(upstream)
    try:
        markets, checks, scan = source.history_access.discover()
        assert markets == [] and checks["stocks"] == "unchecked"
        assert scan["pending"] and scan["retry_after"] == 12
        now += 11
        assert source.history_access.discover(refresh=True)[2]["retry_after"] == 1
        assert len(paths) == 1
        now += 1
        for _ in range(4):
            markets, checks, scan = source.history_access.discover()
        assert markets == ["futures"] and checks["futures"] == "available" and not scan["pending"]
    finally:
        source.close()


def test_temporary_and_missing_discovery_do_not_look_like_denied_access():
    calls = []

    def upstream(req):
        path = req.url.path
        calls.append(path)
        if "AAPL" in path:
            return sample(503)
        if "EURUSD" in path:
            return sample()  # HTTP 200 without any price records is unconfirmed.
        if "BTCUSD" in path:
            return sample(404)
        return sample(403)

    source = adapter(upstream)
    try:
        markets, checks, scan = source.history_access.discover()
        assert markets == [] and scan["pending"]
        assert checks["stocks"] == "temporary" and checks["fx"] == "missing"
        _, checks, _ = source.history_access.discover()
        assert checks["crypto"] == "missing"
        assert sum("AAPL" in path for path in calls) == 1
    finally:
        source.close()


def test_invalid_credentials_are_distinct_and_refresh_recovers_a_plan_upgrade():
    entitled = False
    invalid = True

    def upstream(req):
        if invalid:
            return sample(401)
        if "AAPL" in req.url.path or entitled and "EURUSD" in req.url.path:
            return sample(rows=[price_row()])
        return sample(403)

    source = adapter(upstream)
    try:
        with pytest.raises(MarketError, match="rejected the API key") as error:
            source.history_access.discover()
        assert error.value.status == 401
        invalid = False
        assert source.history_access.discover()[0] == ["stocks"]
        entitled = True
        markets, _, discovery = source.history_access.discover(refresh=True)
        assert markets == ["stocks"] and discovery["pending"]
        for _ in range(4):
            markets, _, discovery = source.history_access.discover()
        assert markets == ["stocks", "fx"] and not discovery["pending"]
    finally:
        source.close()


def test_futures_only_reference_connection_is_not_rejected_by_stocks():
    def upstream(req):
        if req.url.path == "/futures/v1/exchanges":
            return sample(rows=[{"name": "CME"}])
        return sample(403)

    source = adapter(upstream)
    try:
        assert [item["id"] for item in source.markets()] == ["futures"]
    finally:
        source.close()


def test_import_routes_hide_unentitled_markets_and_offer_stock_symbols(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from lse_terminal.engine.server import create_app

    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path))
    calls = []

    def upstream(req):
        path = req.url.path
        calls.append(path)
        if path.startswith("/v2/aggs/ticker/AAPL/"):
            return sample() if "/hour/" in path else sample(rows=[price_row()])
        if path == "/v3/reference/tickers":
            assert req.url.params["market"] == "stocks"
            return sample(rows=[{"ticker": "AAPL", "name": "Apple Inc."},
                                {"ticker": "C:EURUSD", "market": "fx"},
                                {"ticker": "NSRGY", "market": "otc"}])
        return sample(403)

    source = adapter(upstream)
    app = create_app()
    app.state.personal_sources["massive"] = source
    client = TestClient(app, base_url="http://127.0.0.1:7787")
    try:
        url = "/api/lse/databank"
        initial = client.get(url, params={"source": "massive"}).json()
        assert initial["meta"]["datasets"] == ["stocks"]
        assert initial["meta"]["market_checks"]["fx"] == "denied"
        assert initial["meta"]["discovery"]["pending"]
        details = client.get(url, params={"source": "massive", "dataset": "stocks"}).json()
        assert details["products"] == ["candles"]
        assert details["meta"]["timeframes"] == ["1m", "1d"]
        assert details["meta"]["timeframe_checks"]["1h"] == "missing"
        assert details["meta"]["product_checks"]["trades"] == "unchecked"
        details = client.get(url, params={"source": "massive", "dataset": "stocks"}).json()
        assert details["meta"]["product_checks"]["trades"] == "denied"
        assert details["meta"]["recommended_latest"]
        count = len(calls)
        symbols = client.get(url + "/catalog", params={"source": "massive", "dataset": "stocks", "limit": 25}).json()
        assert symbols["rows"] == [{"symbol": "AAPL", "name": "Apple Inc."}]
        assert calls[count:] == ["/v3/reference/tickers"]
        wrong_market = client.post(url + "/import", json={
            "source": "massive", "dataset": "stocks", "symbol": "C:EURUSD",
            "product": "candles", "timeframe": "1d", "start": "2026-10-15", "end": "2026-10-16",
        })
        assert wrong_market.status_code == 422 and "selected historical market" in wrong_market.text
        assert calls[count:] == ["/v3/reference/tickers"]
    finally:
        source.close()


def test_refresh_during_rate_limit_keeps_confirmed_product_for_explicit_download():
    requests = []

    def upstream(req):
        requests.append(req.url.path)
        if "AAPL" in req.url.path:
            return sample(rows=[price_row()])
        return sample(429, headers={"Retry-After": "17"})

    source = adapter(upstream)
    try:
        markets, checks, scan = source.history_access.discover()
        assert markets == ["stocks"] and checks["stocks"] == "available"
        assert scan["pending"] and 1 <= scan["retry_after"] <= 17
        assert source.history_access.discover(refresh=True)[0] == ["stocks"]
        assert source.history_access.discover("stocks", only=("candles",))[1] == {"candles": "available"}
        assert len(requests) == 2
    finally:
        source.close()
