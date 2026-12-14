"""The venue folders' counts (GET /api/depth/counts) and the Volatility group (providers/categories.py)."""
import asyncio
import itertools
import time

from fastapi import HTTPException
from fastapi.testclient import TestClient

from lse_terminal.engine import exchange_depth as depth, market_directory
from lse_terminal.engine.server import create_app
from lse_terminal.providers.categories import display_category

# The shape of https://londonstrategicedge.com/lse3-api/overview's markets (2026-12-06), trimmed.
OVERVIEW = {"markets": [
    {"market": "futures", "instruments": 33, "stored_rows": 1},
    {"market": "cme", "instruments": 9339, "contracts": 2774434, "ticks": 1},
    {"market": "nasdaq", "instruments": 34143, "ticks": 1},
    {"market": "kalshi", "instruments": 5},
]}
WANT = {"cme": {"instruments": 9339, "contracts": 2774434}, "nasdaq": {"instruments": 34143}}


def test_counts_come_from_the_public_overview_without_a_key_and_are_kept(tmp_path, monkeypatch):
    monkeypatch.delenv("LSE_API_KEY", raising=False)
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path))
    calls = []

    async def read(url, key, params=None):
        calls.append((url, key, params))
        return OVERVIEW
    monkeypatch.setattr(depth, "read_json", read)
    client = TestClient(create_app(), base_url="http://127.0.0.1:7787")
    client.headers["Origin"] = "http://127.0.0.1:7787"
    assert client.get("/api/depth/counts").json() == WANT
    assert client.get("/api/depth/counts").json() == WANT
    # One read for the half hour, of the public address, with no key.
    assert calls == [(depth.OVERVIEW, None, None)]
    assert client.get("/api/depth/counts", headers={"Origin": "https://example.invalid"}).status_code == 403


def test_a_signed_in_terminal_asks_the_data_server_with_its_own_key_and_falls_back_to_the_public_route(monkeypatch):
    calls = []

    def reader(refuse_keyed):
        async def read(url, key, params=None):
            calls.append((url, key))
            if key and refuse_keyed:
                raise HTTPException(403, "refused")
            return OVERVIEW
        return read
    loop = asyncio.new_event_loop()
    try:
        monkeypatch.setattr(depth, "read_json", reader(False))
        assert loop.run_until_complete(depth.ExchangeFeeds().counts("key-1")) == WANT
        assert calls == [(depth.CATALOGUE + "/overview", "key-1")]  # never the Cloudflare function
        calls.clear()
        monkeypatch.setattr(depth, "read_json", reader(True))
        assert loop.run_until_complete(depth.ExchangeFeeds().counts("withheld")) == WANT
        assert calls == [(depth.CATALOGUE + "/overview", "withheld"), (depth.OVERVIEW, None)]
    finally:
        loop.close()


def test_an_unreadable_overview_answers_what_was_read_before_and_is_asked_again_soon(monkeypatch):
    feeds = depth.ExchangeFeeds()
    answers = [HTTPException(502, "down"), OVERVIEW, HTTPException(502, "down"),
               {"markets": [{"market": "cme", "instruments": "many"}, {"market": "nasdaq", "instruments": True}]}]

    async def read(url, key, params=None):
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer
    monkeypatch.setattr(depth, "read_json", read)
    loop = asyncio.new_event_loop()
    try:
        def ask():
            return loop.run_until_complete(feeds.counts())

        def expire():
            feeds.counts_cache = (0.0, feeds.counts_cache[1])
        assert ask() == {}
        assert feeds.counts_cache[0] - time.monotonic() <= depth.COUNTS_RETRY
        expire()
        assert ask() == WANT
        assert feeds.counts_cache[0] - time.monotonic() > depth.COUNTS_RETRY
        expire()
        assert ask() == WANT  # a failed read keeps the last figures
        expire()
        assert ask() == WANT  # a figure that is not a count is not shown
        assert answers == []
    finally:
        loop.close()


def test_volatility_indices_filed_with_the_indices_are_listed_under_volatility():
    for name in ("US Tech 100 Volatility", "Gold Volatility", "Oil Volatility", "Japan Bond Volatility"):
        assert display_category("Indices", name) == "Volatility"
    for name in ("US 500 Low Volatility", "World Stocks Minimum Volatility", "US 500", "US 500 Volatility Control"):
        assert display_category("Indices", name) == "Indices"
    assert display_category("ETFs", "US Volatility") == "ETFs"  # only an index moves
    assert display_category("Volatility", "US 500 Volatility") == "Volatility"


def test_a_visitor_sees_the_volatility_group_whole_and_each_group_once():
    rows = market_directory.search("", None)
    runs = [group for group, _ in itertools.groupby(r["category"] for r in rows)]
    assert len(runs) == len(set(runs))  # the page draws one folder per run
    volatility = [r["symbol"] for r in rows if r["category"] == "Volatility"]
    assert volatility[0] == "VIX.IDX"
    moved = {"VXN.IDX", "GVZ.IDX", "OVX.IDX", "SPJGBVRT.IDX"}
    assert moved <= set(volatility)
    assert not moved & {r["symbol"] for r in rows if r["category"] == "Indices"}
    assert market_directory.search("VXN", 5)[0]["category"] == "Volatility"
