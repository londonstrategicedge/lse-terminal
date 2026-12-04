import asyncio
import json
import time

import pytest
from fastapi import HTTPException

from lse_terminal.engine import config, exchange_depth, feed_check, market_account, market_directory


def test_public_directory_lists_identities_without_market_observations():
    rows = market_directory.search("", None)
    assert len(rows) > 5000
    assert {"Forex", "Crypto", "Stocks", "Futures"} <= {r["category"] for r in rows}
    assert {"us_stocks", "uk_stocks", "ca_stocks", "eu_stocks"} <= {r.get("listing_market") for r in rows}
    assert all(set(row) <= {"symbol", "name", "category", "listing_market", "photo"} for row in rows)
    assert market_directory.search("eur/usd", 1)[0]["symbol"] == "EUR/USD"


def test_guest_pictures_and_original_historical_observations():
    from pathlib import Path
    import pyarrow.parquet as pq

    package = Path(market_directory.__file__).resolve().parents[1]
    for symbol in ("EUR/USD", "BTC/USD", "AAPL", "TSM", "SPY", "SHEL.UK", "CNQ.CA", "ABI.EU", "VIX.IDX"):
        row = market_directory.search(symbol, 1)[0]
        for url in row["photo"].values():
            assert url.startswith("/assets/markets/symbols/")
            image = (package / "ui/static" / url[1:]).read_bytes()
            assert image[8:12] == b"WEBP" or image.startswith(b"\x89PNG")
    for key, filename, column in (("GOLD", "gold_1h", "close"), ("AAPL", "aapl_1d", "close"),
                                  ("USYIELDS", "us_yields_1d", "us10y")):
        sample = market_directory.preview(key)
        source = pq.read_table(package / "samples" / (filename + ".parquet")).to_pandas().tail(180)
        bars = sample["bars"]
        assert 150 < len(bars) <= 180 and max(bar["time"] for bar in bars) == source.ts.iloc[-1]
        assert bars[-1].get("value", bars[-1].get("close")) == source[column].iloc[-1]
    assert market_directory.preview("CME:GCG7") is None


def test_public_exchange_pages_never_send_a_key(monkeypatch):
    async def read(url, key, params):
        assert url == exchange_depth.PUBLIC_PAIRS and key is None
        assert params == {"market":"nasdaq","q":"AA","offset":40,"limit":40,"sort":"popular"}
        return {"pairs":[{"symbol":"AAPL","name":"Apple","bid":250}], "total":99}
    monkeypatch.setattr(exchange_depth, "read_json", read)
    page = asyncio.run(exchange_depth.ExchangeFeeds().catalogue("nasdaq", None, "AA", 40))
    assert page["next"] == 41 and "bid" not in page["items"][0]


def test_failure_on_one_key_does_not_mask_other_exchange(tmp_path, monkeypatch):
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path))
    monkeypatch.delenv("LSE_API_KEY", raising=False)
    config.set_lse_api_key("main")
    market_account.remember("main", {"nasdaq":"personal"})

    async def usage(url, key):
        if key == "main":
            raise HTTPException(502, "Unavailable")
        return {"markets":["nasdaq"],"levels":{"nasdaq":["L1","L2","L3"]}}

    monkeypatch.setattr(exchange_depth, "read_json", usage)
    feeds = exchange_depth.ExchangeFeeds()
    assert asyncio.run(feeds.authorize("nasdaq", 3)) == "personal"
    assert feeds.errors["cme"].status_code == 502


def test_access_outage_is_not_a_missing_subscription(tmp_path, monkeypatch):
    from fastapi import HTTPException
    from fastapi.testclient import TestClient
    from lse_terminal.engine.server import create_app

    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path))
    monkeypatch.delenv("LSE_API_KEY", raising=False)
    config.set_lse_api_key("main")
    market_account.remember("main", {"nasdaq": "second"})

    async def usage(url, key):
        if key == "main":
            raise HTTPException(502, "Temporary outage.")
        return {"markets": ["nasdaq"], "levels": {"nasdaq": ["L1"]}}
    monkeypatch.setattr(exchange_depth, "read_json", usage)
    client = TestClient(create_app(), base_url="http://127.0.0.1:7787")
    access = client.get("/api/depth/access", headers={"Origin": "http://127.0.0.1:7787"}).json()
    assert access["errors"] == {"cme": {"status": 502, "message": "Temporary outage."}}
    assert access["markets"]["nasdaq"]["levels"] == [1]


def test_remove_primary_exchange_keeps_its_sibling(tmp_path, monkeypatch):
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path))
    monkeypatch.delenv("LSE_API_KEY", raising=False)
    config.set_lse_api_key("first")
    market_account.remember("first", {"cme":"first","nasdaq":"second"})
    market_account.remove_market("cme", config.set_lse_api_key, lambda: None)
    assert config.get_lse_api_key() == "second"
    assert market_account.linked("second") == {"nasdaq":"second"}


def test_verification_requires_a_matching_recent_incremental_order():
    now = time.time_ns()
    class Feed:
        def __init__(self, frames):
            self.frames = iter(frames)
        async def __aenter__(self):
            return self
        async def __aexit__(self, *exc):
            pass
        async def send(self, message):
            assert json.loads(message)["level"] == 3
        async def recv(self):
            frame = next(self.frames, None)
            if frame is None:
                await asyncio.Event().wait()
            return json.dumps(frame)

    def check(frames):
        return asyncio.run(feed_check.observe(lambda m,k:Feed(frames), "nasdaq", "fixture", "AAPL", 3, timeout=.04))
    begin = {"symbol":"AAPL","type":"snapshot_begin"}
    row = {"order_id":"23","ts_event":now}
    event = {"symbol":"AAPL","type":"mbo","record":row}
    assert check([{"type":"hello"}])["subscribed"] is False
    assert check([begin, dict(event,symbol="MSFT")])["state"] == "no_update"
    assert check([begin,dict(event,record=dict(row,order_id="0"))])["state"] == "no_update"
    assert check([begin,{"symbol":"AAPL","type":"snapshot_orders","orders":[row]}])["state"] == "snapshot"
    assert check([begin,dict(event,record=dict(row,ts_event=now-3_600_000_000_000))])["state"] == "last_event"
    assert check([begin,event])["state"] == "live"


def test_shared_public_pages_refresh_and_personal_keys_stay_separate(monkeypatch):
    async def scenario():
        feeds = exchange_depth.ExchangeFeeds()
        release = asyncio.Event()
        calls = []
        version = 1

        async def upstream(url, key, params):
            calls.append((key, params["q"]))
            await release.wait()
            if params["q"] == "fail" and calls.count((None, "fail")) == 1:
                raise HTTPException(502, "Temporary failure")
            return {"pairs": [{"symbol": params["q"] or "NEW", "name": str(version)}]}

        monkeypatch.setattr(exchange_depth, "read_json", upstream)
        monkeypatch.setattr(exchange_depth, "PUBLIC_PAGE_LIMIT", 2)
        async def page(term="", key=None):
            return await feeds.catalogue("nasdaq", key, term, 0)

        a, b = asyncio.create_task(page()), asyncio.create_task(page())
        await asyncio.sleep(0)
        a.cancel()
        release.set()
        assert (await b)["items"][0]["name"] == "1" and calls == [(None, "")]
        assert (await page())["items"][0]["name"] == "1" and len(calls) == 1

        version = 2
        assert (await page(key="account"))["items"][0]["name"] == "2"
        assert calls[-1] == ("account", "") and (await page())["items"][0]["name"] == "1"
        token = ("nasdaq", "", 0)
        feeds.public_pages[token] = (0, feeds.public_pages[token][1])
        assert (await page())["items"][0]["name"] == "2"

        with pytest.raises(HTTPException):
            await page("fail")
        await page("fail")
        await page("other")
        assert len(feeds.public_pages) == 2 and token not in feeds.public_pages and not feeds.public_reads
    asyncio.run(scenario())
