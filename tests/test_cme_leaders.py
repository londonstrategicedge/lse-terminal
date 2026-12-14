import asyncio
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi import HTTPException

from lse_terminal.engine import cme_leaders as reference, exchange_depth

NOW = datetime(2026, 11, 30, 14, tzinfo=timezone.utc)


def contract(root, symbol, product, expiry, month="2027-02"):
    return {"root": root, "symbol": symbol, "product": product, "delivery": month, "expires": int(expiry.timestamp())}


def test_expired_months_are_removed_without_changing_other_instruments():
    doc = {"session": "2026-11-27", "items": [
        contract("MGC", "MGCG7", "Micro Gold", NOW + timedelta(days=80)),
        contract("SI", "SIX6", "Silver", NOW, "2026-11"),
        contract("GC", "GCG7", "Gold", NOW + timedelta(days=86))]}
    view = reference.current_snapshot(doc, NOW)
    assert [r["symbol"] for r in view["items"]] == ["MGCG7", "GCG7"]
    assert [r["symbol"] for r in reference.search_leaders(view["items"], "gold")] == ["GCG7", "MGCG7"]
    assert reference.search_leaders(view["items"], "GC")[0]["name"] == "Gold · Feb 2027"
    assert reference.search_leaders(view["items"], "GCX6") == []
    with pytest.raises(ValueError):
        reference.current_snapshot({**doc, "items": doc["items"] * 2}, NOW)
    with pytest.raises(ValueError):
        reference.current_snapshot(doc, NOW + timedelta(days=6))


def test_shared_reference_is_keyless_and_cached(monkeypatch):
    now = datetime.now(timezone.utc)
    doc = {"session": now.date().isoformat(), "items": [contract("GC", "GCG7", "Gold", now + timedelta(days=1))]}
    calls = []
    def respond(req):
        calls.append(req)
        assert str(req.url) == reference.REFERENCE
        assert "X-API-Key" not in req.headers and "Authorization" not in req.headers
        return httpx.Response(200, json=doc)
    client = httpx.AsyncClient
    monkeypatch.setattr(reference.httpx, "AsyncClient", lambda **kwargs: client(transport=httpx.MockTransport(respond), **kwargs))
    async def check():
        ref = reference.CmeLeaders()
        a, b = await asyncio.gather(ref.snapshot(), ref.snapshot())
        assert a == b and len(calls) == 1
    asyncio.run(check())


def test_view_paging_and_specific_month_search(monkeypatch):
    rows = [{"symbol": f"S{i}", "root": f"R{i}", "name": f"Product {i}", "product": f"Product {i}"} for i in range(55)]
    rows[0] = {"symbol": "GCG7", "root": "GC", "name": "Gold · Feb 2027", "product": "Gold"}
    async def snapshot():
        return {"items": rows, "session": "2026-11-27", "revision": "one"}
    async def all_contracts(market, key, query, offset):
        return {"items": [{"symbol": "GCX6", "name": "GC futures 2026-11"}], "next": None}
    async def check():
        feeds = exchange_depth.ExchangeFeeds()
        monkeypatch.setattr(feeds.leaders, "snapshot", snapshot)
        monkeypatch.setattr(feeds, "catalogue", all_contracts)
        first = await feeds.symbols("cme", "test", "", 0, "leaders")
        second = await feeds.symbols("cme", "test", "", first["next"], "leaders")
        assert first["items"] + second["items"] == rows and second["next"] is None
        assert first["session"] == second["session"] and first["revision"] == second["revision"]
        assert (await feeds.symbols("cme", "test", "gold", 0, "search"))["items"][0] == rows[0]
        assert (await feeds.symbols("cme", "test", "GCX6", 0, "search"))["items"] == (await all_contracts("", "", "", 0))["items"]
        async def down():
            raise HTTPException(503, "No snapshot")
        monkeypatch.setattr(feeds.leaders, "snapshot", down)
        assert (await feeds.symbols("cme", "test", "GCX6", 0, "search"))["items"][0]["symbol"] == "GCX6"
    asyncio.run(check())


def test_conditional_refresh_then_new_session_reference(monkeypatch):
    now = datetime.now(timezone.utc)
    docs = [{"session": now.date().isoformat(), "items": [contract("GC", name, "Gold", now + timedelta(days=1))]}
            for name in ("GC1", "GC2")]
    calls = []
    def respond(req):
        calls.append(req)
        if len(calls) == 1:
            assert "If-None-Match" not in req.headers
            return httpx.Response(200, headers={"ETag": '"first"'}, json=docs[0])
        assert req.headers["If-None-Match"] == '"first"'
        if len(calls) == 2:
            return httpx.Response(304)
        return httpx.Response(200, headers={"ETag": '"second"'}, json=docs[1])

    client = httpx.AsyncClient
    monkeypatch.setattr(reference.httpx, "AsyncClient",
                        lambda **kwargs: client(transport=httpx.MockTransport(respond), **kwargs))
    async def check():
        ref = reference.CmeLeaders()
        initial = await ref.snapshot()
        ref.retry_after = 0
        assert await ref.snapshot() == initial
        ref.retry_after = 0
        assert (await ref.snapshot())["items"][0]["symbol"] == "GC2"
        assert not any("X-API-Key" in req.headers for req in calls)
    asyncio.run(check())


def test_release_seed_expires_and_a_failed_refresh_never_relabels_it(monkeypatch, tmp_path):
    import json
    seed = tmp_path / "reference.json"
    monkeypatch.setattr(reference, "BUNDLED_REFERENCE", seed)
    now = datetime.now(timezone.utc)
    row = contract("GC", "GCG7", "Gold", now + timedelta(days=30))
    session = (now - timedelta(days=2)).date().isoformat()
    client = httpx.AsyncClient
    transport = httpx.MockTransport(lambda _: httpx.Response(404))
    monkeypatch.setattr(reference.httpx, "AsyncClient", lambda **kw: client(transport=transport, **kw))
    seed.write_text(json.dumps({"session": session, "items": [row]}))
    result = asyncio.run(reference.CmeLeaders().snapshot())
    assert result["session"] == session and result["items"][0]["symbol"] == "GCG7"
    seed.write_text(json.dumps({"session": (now - timedelta(days=8)).date().isoformat(), "items": [row]}))
    with pytest.raises(HTTPException) as err:
        asyncio.run(reference.CmeLeaders().snapshot())
    assert err.value.status_code == 503


def test_every_channel_reads_the_public_shelf(monkeypatch):
    import importlib
    from lse_terminal.engine import cme_leaders
    monkeypatch.setenv("LSE_TERMINAL_CHANNEL", "demo")
    importlib.reload(cme_leaders)
    assert cme_leaders.REFERENCE == "https://terminal.londonstrategicedge.com/releases/reference/cme-leaders.json"
    assert "lsedemo" not in cme_leaders.REFERENCE
