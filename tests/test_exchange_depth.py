import pytest
import json

from fastapi.testclient import TestClient

from lse_terminal.engine import config, exchange_depth as depth, market_account
from lse_terminal.engine.server import create_app


def test_personal_catalogue_and_book_access(tmp_path, monkeypatch):
    monkeypatch.delenv("LSE_API_KEY", raising=False)
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path))
    client = TestClient(create_app(), base_url="http://127.0.0.1:7787")
    client.headers["Origin"] = "http://127.0.0.1:7787"
    calls = []
    async def read(url, key, params=None):
        calls.append((url, key))
        if url.endswith("/usage"):
            return ({"markets": ["cme"], "levels": {"cme": ["L1", "L2", "L3"]}} if key == "licensed-main"
                    else {"markets": ["forex"], "levels": {}})
        assert url.endswith("/pairs")
        return {"pairs": [{"symbol": "ESZ6", "name": "December"}, {"symbol": "ESZ6", "active": False}], "total": 2}
    async def packets(self, market, key, symbol, level):
        assert key == "licensed-main"
        yield json.dumps({"type": "hello", "level": level}) + "\n"
    monkeypatch.setattr(depth, "read_json", read)
    monkeypatch.setattr(depth.ExchangeFeeds, "packets", packets)
    assert client.get("/api/depth/access").json() == {"markets": {}}
    config.set_lse_api_key("owner-main")
    assert client.get("/api/depth/cme/symbols").json()["items"] == [{"symbol": "ESZ6", "name":"December"}]
    path = "/api/depth/cme/stream?symbol=ESZ6&level=3"
    assert client.get(path).status_code == 403
    market_account.remember("owner-main", {"cme": "licensed-main"})
    assert b"licensed-main" not in (tmp_path / "account-markets.enc").read_bytes()
    assert client.get("/api/depth/access").json()["markets"]["cme"]["levels"] == [1, 2, 3]
    assert client.get(path).json() == {"type":"hello", "level": 3}
    assert client.get(path.replace("cme", "nasdaq")).status_code == 403
    config.set_lse_api_key("different-main")
    assert market_account.credential("cme") == "different-main"
    assert client.get(path).status_code == 403
    assert client.get(path, headers={"Origin": "https://example.invalid"}).status_code == 403
    assert client.post("/api/depth/cme/key", json={"key":"old"}).status_code in (404, 405)


def test_depth_map_needs_a_nasdaq_book_level_and_hands_on_the_exchange_bytes(tmp_path, monkeypatch):
    monkeypatch.delenv("LSE_API_KEY", raising=False)
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path))
    client = TestClient(create_app(), base_url="http://127.0.0.1:7787")
    client.headers["Origin"] = "http://127.0.0.1:7787"
    levels, asked = {"nasdaq": ["L1"]}, []
    async def usage(url, key, params=None):
        return {"markets": ["nasdaq"], "levels": levels}
    async def answer(key, params):
        asked.append((key, params))
        return b"LSDM" + bytes(28)
    monkeypatch.setattr(depth, "read_json", usage)
    monkeypatch.setattr(depth, "read_depth_map", answer)
    path = "/api/depth/nasdaq/map?symbol=nvda&res=10&from=100&to=700"
    assert client.get(path).status_code == 409                      # no LSE connection saved
    config.set_lse_api_key("main")
    assert client.get(path).status_code == 403 and not asked        # Level 1 alone holds no book
    levels["nasdaq"] = ["L1", "L2"]
    monkeypatch.setattr(depth.time, "monotonic", lambda: 1e12)      # past the 20 s the access answer is kept
    got = client.get(path)
    assert (got.status_code, got.content[:4], got.headers["content-type"]) == (200, b"LSDM", "application/vnd.lse.depthmap")
    assert asked == [("main", {"symbol": "NVDA", "res": 10, "from": 100, "to": 700})]
    assert b"main" not in got.content and "main" not in str(got.headers)
    assert client.get(path.replace("res=10", "res=5")).status_code == 400
    assert client.get("/api/depth/nasdaq/map?symbol=NV%20DA").status_code == 422
    assert client.get(path, headers={"Origin": "https://example.invalid"}).status_code == 403
    assert len(asked) == 1


def test_depth_map_refusals_are_the_customers_words_and_never_the_upstream_text(monkeypatch):
    import asyncio
    import httpx
    import pytest
    from fastapi import HTTPException

    class Client:
        def __init__(self, response): self.response = response
        async def __aenter__(self): return self
        async def __aexit__(self, *exc): return False
        async def get(self, url, params=None, headers=None):
            assert url == "https://nasdaq.londonstrategicedge.com/v1/depthmap" and headers["X-API-Key"] == "secret-key"
            if isinstance(self.response, Exception):
                raise self.response
            return self.response

    def ask(response):
        monkeypatch.setattr(depth.httpx, "AsyncClient", lambda **k: Client(response))
        return asyncio.run(depth.read_depth_map("secret-key", {"symbol": "NVDA", "res": 1}))

    assert ask(httpx.Response(200, content=b"LSDM\x01rest")) == b"LSDM\x01rest"
    for upstream, status in ((401, 401), (403, 403), (404, 404), (413, 413), (429, 429), (400, 400), (500, 502), (302, 502)):
        with pytest.raises(HTTPException) as refused:
            ask(httpx.Response(upstream, json={"code": "x", "message": "key secret-key is not known"}))
        assert refused.value.status_code == status and "secret-key" not in refused.value.detail
    for broken in (httpx.Response(200, content=b"<html>"), httpx.ConnectError("down")):
        with pytest.raises(HTTPException) as refused:
            ask(broken)
        assert refused.value.status_code == 502


def test_cme_depth_map_needs_a_cme_book_level_and_asks_the_cme_host_by_the_contracts_name(tmp_path, monkeypatch):
    monkeypatch.delenv("LSE_API_KEY", raising=False)
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path))
    client = TestClient(create_app(), base_url="http://127.0.0.1:7787")
    client.headers["Origin"] = "http://127.0.0.1:7787"
    levels, asked = {"nasdaq": ["L1", "L2", "L3"], "cme": ["L1"]}, []
    async def usage(url, key, params=None):
        return {"markets": ["nasdaq", "cme"], "levels": levels}
    async def answer(key, params, market="nasdaq"):
        asked.append((market, key, params))
        return b"LSDM" + bytes(28)
    monkeypatch.setattr(depth, "read_json", usage)
    monkeypatch.setattr(depth, "read_depth_map", answer)
    path = "/api/depth/cme/map?symbol=esz6&res=1&from=100"
    assert client.get(path).status_code == 409                      # no LSE connection saved
    config.set_lse_api_key("main")
    refused = client.get(path)                                      # a Nasdaq book does not open the CME map
    assert refused.status_code == 403 and "CME order book level" in refused.json()["detail"] and not asked
    levels["cme"] = ["L1", "L2", "L3"]
    monkeypatch.setattr(depth.time, "monotonic", lambda: 1e12)      # past the 20 s the access answer is kept
    got = client.get(path)
    assert (got.status_code, got.content[:4], got.headers["content-type"]) == (200, b"LSDM", "application/vnd.lse.depthmap")
    assert asked == [("cme", "main", {"symbol": "ESZ6", "res": 1, "from": 100})]
    # the CME key linked to the account is the one sent, not the account's own
    market_account.remember("main", {"cme": "cme-key"})
    monkeypatch.setattr(depth.time, "monotonic", lambda: 2e12)
    assert client.get(path + "&to=700").status_code == 200
    assert asked[-1] == ("cme", "cme-key", {"symbol": "ESZ6", "res": 1, "from": 100, "to": 700})
    # a spread and an option are named as the exchange names them; a path or a padded name is no instrument
    assert client.get("/api/depth/cme/map?symbol=ESZ6-ESH7").status_code == 200 and asked[-1][2]["symbol"] == "ESZ6-ESH7"
    assert client.get("/api/depth/cme/map?symbol=ESZ6%20C7600").status_code == 200 and asked[-1][2]["symbol"] == "ESZ6 C7600"
    count = len(asked)
    for bad in ("ES%2FZ6", "%20ESZ6", "ESZ6%3Fx", ""):
        assert client.get("/api/depth/cme/map?symbol=" + bad).status_code == 422, bad
    assert client.get(path.replace("res=1", "res=5")).status_code == 400
    assert client.get("/api/depth/forex/map?symbol=EURUSD").status_code == 422
    assert client.get(path, headers={"Origin": "https://example.invalid"}).status_code == 403
    assert len(asked) == count
    # the Nasdaq route is the one it was: its own key, its own call
    assert client.get("/api/depth/nasdaq/map?symbol=nvda&res=10").status_code == 200
    assert asked[-1] == ("nasdaq", "main", {"symbol": "NVDA", "res": 10})


def test_cme_depth_map_is_read_at_the_cme_host_and_refused_in_cme_words(monkeypatch):
    import asyncio
    import httpx
    import pytest
    from fastapi import HTTPException

    seen = []

    class Client:
        def __init__(self, response): self.response = response
        async def __aenter__(self): return self
        async def __aexit__(self, *exc): return False
        async def get(self, url, params=None, headers=None):
            seen.append((url, headers["X-API-Key"]))
            return self.response

    def ask(response, market="cme"):
        monkeypatch.setattr(depth.httpx, "AsyncClient", lambda **k: Client(response))
        return asyncio.run(depth.read_depth_map("secret-key", {"symbol": "ESZ6", "res": 1}, market))

    monkeypatch.delenv("LSE_TERMINAL_CME_DEPTHMAP_URL", raising=False)
    assert ask(httpx.Response(200, content=b"LSDM\x01rest")) == b"LSDM\x01rest"
    assert seen[-1] == ("https://cme.londonstrategicedge.com/v1/depthmap", "secret-key")
    for status, word in ((401, "CME subscription"), (403, "CME order book")):
        with pytest.raises(HTTPException) as refused:
            ask(httpx.Response(status, json={"message": "key secret-key is not known"}))
        assert refused.value.status_code == status and word in refused.value.detail and "secret-key" not in refused.value.detail
        assert "Nasdaq" not in refused.value.detail
    with pytest.raises(HTTPException) as refused:
        ask(httpx.Response(403, json={}), "nasdaq")
    assert refused.value.detail == "Your LSE connection does not include the Nasdaq order book."


def test_a_test_address_is_honoured_only_on_this_machine(monkeypatch):
    for name in ("LSE_TERMINAL_CME_DEPTHMAP_URL", "LSE_TERMINAL_CME_STREAM_URL", "LSE_TERMINAL_NASDAQ_DEPTHMAP_URL", "LSE_TERMINAL_NASDAQ_STREAM_URL"):
        monkeypatch.delenv(name, raising=False)
    assert depth.depth_map_url("cme") == "https://cme.londonstrategicedge.com/v1/depthmap"
    assert depth.depth_map_url("nasdaq") == "https://nasdaq.londonstrategicedge.com/v1/depthmap"
    # the CME stream is always asked for the book, in its address; the Nasdaq one is as it was
    assert depth.stream_url("cme") == "wss://cme.londonstrategicedge.com/v1/stream?book=1"
    assert depth.stream_url("nasdaq") == "wss://nasdaq.londonstrategicedge.com/v1/stream"
    monkeypatch.setenv("LSE_TERMINAL_CME_DEPTHMAP_URL", "http://127.0.0.1:19566/v1/depthmap")
    monkeypatch.setenv("LSE_TERMINAL_CME_STREAM_URL", "ws://localhost:19528/v1/stream")
    assert depth.depth_map_url("cme") == "http://127.0.0.1:19566/v1/depthmap"
    assert depth.stream_url("cme") == "ws://localhost:19528/v1/stream?book=1"
    monkeypatch.setenv("LSE_TERMINAL_CME_STREAM_URL", "ws://127.0.0.1:19528/v1/stream?trace=1")
    assert depth.stream_url("cme") == "ws://127.0.0.1:19528/v1/stream?trace=1&book=1"
    monkeypatch.setenv("LSE_TERMINAL_CME_STREAM_URL", "ws://127.0.0.1:19528/v1/stream?book=0")
    assert depth.stream_url("cme") == "ws://127.0.0.1:19528/v1/stream?book=0", "an address that says its own word is left as it is"
    monkeypatch.setenv("LSE_TERMINAL_NASDAQ_STREAM_URL", "ws://127.0.0.1:19529/v1/stream")
    assert depth.stream_url("nasdaq") == "ws://127.0.0.1:19529/v1/stream"
    monkeypatch.delenv("LSE_TERMINAL_NASDAQ_STREAM_URL")
    monkeypatch.setenv("LSE_TERMINAL_CME_STREAM_URL", "ws://localhost:19528/v1/stream")
    assert depth.depth_map_url("nasdaq") == "https://nasdaq.londonstrategicedge.com/v1/depthmap"
    # the key goes with every call: an address that is not this machine is never taken, however it is spelt
    for elsewhere in ("http://cme.example.invalid/v1/depthmap", "http://10.0.0.5:9093/v1/depthmap", "http://127.0.0.1.example.invalid/v1/depthmap",
                      "http://user@127.0.0.1:9093/v1/depthmap", "ftp://127.0.0.1/v1/depthmap", "ws://127.0.0.1:9/v1/depthmap", "127.0.0.1:9093", "http://[::ffff:8.8.8.8]/x"):
        monkeypatch.setenv("LSE_TERMINAL_CME_DEPTHMAP_URL", elsewhere)
        assert depth.depth_map_url("cme") == "https://cme.londonstrategicedge.com/v1/depthmap", elsewhere
    monkeypatch.setenv("LSE_TERMINAL_CME_STREAM_URL", "wss://stream.example.invalid/v1/stream")
    assert depth.stream_url("cme") == "wss://cme.londonstrategicedge.com/v1/stream?book=1"
    monkeypatch.setenv("LSE_TERMINAL_CME_STREAM_URL", "ws://[::1]:19528/v1/stream")
    assert depth.stream_url("cme") == "ws://[::1]:19528/v1/stream?book=1"


def test_every_cme_socket_asks_for_the_book_in_its_address_and_never_in_the_subscription(monkeypatch):
    import asyncio
    opened, sent = [], []

    class Feed:
        def __init__(self, url, **options):
            opened.append((url, options[depth.HEADER_ARG]))
        async def __aenter__(self): return self
        async def __aexit__(self, *exc): return False
        async def send(self, message): sent.append(json.loads(message))
        async def recv(self): raise OSError("the test ends here")

    monkeypatch.delenv("LSE_TERMINAL_CME_STREAM_URL", raising=False)
    monkeypatch.setattr(depth, "FeedSocket", Feed)
    monkeypatch.setattr(depth, "get_lse_api_key", lambda: "main")
    monkeypatch.setattr(depth.market_account, "credential", lambda market, primary=None: "cme-key" if market == "cme" else "main")

    async def read(market):
        return [line async for line in depth.ExchangeFeeds().packets(market, "cme-key" if market == "cme" else "main", "ESZ6", 3)]
    asyncio.run(read("cme"))
    asyncio.run(read("nasdaq"))
    assert opened == [("wss://cme.londonstrategicedge.com/v1/stream?book=1", {"X-API-Key": "cme-key"}),
                      ("wss://nasdaq.londonstrategicedge.com/v1/stream", {"X-API-Key": "main"})]
    # the subscribe message is the one it was: a host of before refuses a field it does not know
    assert sent == [{"op": "subscribe", "symbols": ["ESZ6"], "level": 3, "encoding": "json"}] * 2


def test_a_restated_book_is_never_a_live_update_and_a_pending_join_says_so():
    import asyncio
    import time
    from lse_terminal.engine import feed_check
    now = time.time_ns()

    class Feed:
        def __init__(self, frames): self.frames = iter(frames)
        async def __aenter__(self): return self
        async def __aexit__(self, *exc): pass
        async def send(self, message): pass
        async def recv(self):
            frame = next(self.frames, None)
            if frame is None:
                await asyncio.Event().wait()
            return json.dumps(frame)

    def check(frames):
        return asyncio.run(feed_check.observe(lambda m, k: Feed(frames), "cme", "fixture", "ESZ6", 3, timeout=.04))
    pending = {"symbol": "ESZ6", "type": "snapshot_begin", "count": 0, "book": "pending"}
    end = {"symbol": "ESZ6", "type": "snapshot_end"}
    row = {"order_id": "23", "ts_event": now, "action": "A", "flags": 32}
    # the join before the book is known: subscribed, pending, nothing live
    got = check([pending, end])
    assert (got["subscribed"], got["pending"], got["state"]) == (True, True, "no_update")
    # the book restated in the stream: a snapshot, however new its orders' stamps
    restated = [dict(pending, count=1, restated=True, book=None), {"symbol": "ESZ6", "type": "snapshot_orders", "orders": [row]}, dict(end, restated=True)]
    got = check([pending, end] + restated)
    assert (got["pending"], got["state"]) == (False, "snapshot")
    # a record flagged as a snapshot inside the live stream (the recorder reading the book again) is not live either
    assert check([pending, end, {"symbol": "ESZ6", "type": "mbo", "record": row}])["state"] == "last_event"
    # an order event of now is
    assert check([pending, end, {"symbol": "ESZ6", "type": "mbo", "record": dict(row, flags=128)}])["state"] == "live"
    assert check([dict(pending, book=None, count=1), {"symbol": "ESZ6", "type": "snapshot_orders", "orders": [row]}, end])["pending"] is False


def test_key_selection_uses_the_signed_in_customer_main_products():
    def row(key, product, **extra):
        return dict(dict(key_value=key, product=product, key_type="main", is_active=True, within=True), **extra)
    rows = [row("old", "global"), row("current", "global"), row("a", "cme"),
            row("chart", "nasdaq", key_type="chart"), row("held", "nasdaq", within=False),
            row("expired", "nasdaq", expires_at="2025-01-01T00:00:00Z")]
    assert market_account.select_keys(rows, "current") == ("current", {"cme":"a"})
    assert market_account.select_keys([row("n", "nasdaq"), row("c", "cme")], "") == (
        "n", {"nasdaq": "n", "cme": "c"})


def test_link_existing_product_to_its_owner(tmp_path, monkeypatch):
    monkeypatch.delenv("LSE_API_KEY", raising=False)
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path))
    config.set_lse_api_key("main")
    client = TestClient(create_app(), base_url="http://127.0.0.1:7787")
    client.headers["Origin"] = "http://127.0.0.1:7787"

    async def usage(url, key, params=None):
        return {"product": "cme", "markets": ["cme"], "levels": {"cme": ["L1"]}}

    async def ids(client, key):
        return {41} if key in ("main", "personal-cme") else {22}

    monkeypatch.setattr(depth, "read_json", usage)
    monkeypatch.setattr(market_account, "account_ids", ids)
    market_account.remember("main", {"nasdaq":"existing"})
    endpoint = "/api/market-account/key"
    assert client.post(endpoint, json={"key":"other-owner", "market":"cme"}).status_code == 403
    assert client.post(endpoint, json={"key":"personal-cme", "market":"nasdaq"}).status_code == 400
    assert market_account.linked("main") == {"nasdaq":"existing"}
    assert client.post(endpoint, json={"key":"personal-cme", "market":"cme"}).json() == {"ok":True, "market":"cme"}
    assert config.get_lse_api_key() == "main"
    assert market_account.linked("main") == {"cme":"personal-cme", "nasdaq":"existing"}
    assert client.get("/api/depth/access").json()["markets"]["cme"]["levels"] == [1]


def test_catalogue_images_use_exchange_photos_and_issuer():
    from lse_terminal.engine.instrument_photos import catalogue_photos, SPONSOR
    row = {"symbol":"AAPL","photo":{"light":"/v3/photo/company/412/light?v=76aae5e90b7e"}}
    photos = catalogue_photos(row)
    assert photos["light"] == photos["dark"] == "https://api.londonstrategicedge.com/catalogue-photos/company/412/light.webp?v=76aae5e90b7e"
    assert catalogue_photos({"name":"ProShares Short Russell2000"}) == {"light":SPONSOR, "dark":SPONSOR}
    assert catalogue_photos({"photo":{"dark":"https://example.invalid/foreign.png"}}) == {}


@pytest.mark.parametrize("venue", ["cme", "nasdaq"])
def test_config_reports_only_the_primary_exchange(tmp_path, monkeypatch, venue):
    monkeypatch.delenv("LSE_API_KEY", raising=False)
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path))
    primary = "primary-fixture"
    sibling = "nasdaq" if venue == "cme" else "cme"
    config.set_lse_api_key(primary)
    client = TestClient(create_app(), base_url="http://127.0.0.1:7787")
    market_account.remember(primary, {sibling: "secondary-fixture"})
    assert "lse_primary_market" not in client.get("/api/config").json()
    market_account.remember(primary, {sibling: "secondary-fixture", venue: primary})
    assert client.get("/api/config").json() == {
        "lse_configured": True, "lse_primary_market": venue, "hosted": False}
