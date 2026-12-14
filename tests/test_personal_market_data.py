import asyncio
import json
from types import SimpleNamespace
from urllib.parse import parse_qs

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from lse_terminal.engine import personal_feeds
from lse_terminal.engine.registry import Registry
from lse_terminal.providers.personal.base import MarketError
from lse_terminal.providers.personal.databento import Databento, live_record
from lse_terminal.providers.personal.massive import Massive
from lse_terminal.providers.personal.rithmic import order_changes, price_update


def transport(source, handler):
    source.http.close()
    source.http = httpx.Client(base_url="https://feed.local/v0/",transport=httpx.MockTransport(handler))
    return source


def test_massive_refresh_and_vendor_cursor_stays_on_vendor_host():
    markets=["stocks"]
    def handler(request):
        path=request.url.path
        if path.endswith("tickers/types"):
            data={"results":[{"asset_class":m} for m in markets]}
        elif path.endswith("/exchanges"):
            data={"results":[]}
        elif request.url.params.get("market")=="indices":
            data={"results":[]}
        elif request.url.params.get("cursor")=="two":
            data={"results":[{"ticker":"NEW2","name":"New pair two"}]}
        else:
            data={"results":[{"ticker":"NEW1","name":"New pair one"}],"next_url":"https://unrelated.invalid/?cursor=two"}
        assert request.url.host=="feed.local"
        return httpx.Response(200,json=data)
    src=transport(Massive("synthetic"),handler)
    assert {m["id"] for m in src.markets()}=={"stocks"}
    markets.append("new-market")
    assert {m["id"] for m in src.markets(True)}==set(markets)
    page=src.page("new-market","NEW","")
    assert page["next"]=="two" and src.page("new-market","NEW",page["next"])["items"][0]["symbol"]=="NEW2"
    assert src.levels("new-market")==[]
    assert src.select("new-market","C:AB","New pair")=="new-market:C:AB"
    assert src.split("new-market:C:AB")==("new-market","C:AB")
    src.close()


def test_new_databento_dataset_and_symbols_come_from_metadata():
    datasets=["PRIMARY.FEED"]
    def handler(request):
        path=request.url.path
        if path.endswith("list_datasets"):data=datasets
        elif path.endswith("list_publishers"):data=[{"dataset":s,"venue":"VENUE-"+str(i),"description":s} for i,s in enumerate(datasets)]
        elif path.endswith("list_schemas"):data=["mbo","mbp-10"]
        elif path.endswith("get_dataset_range"):data={"end":"2026-11-28T16:00:00Z"}
        else:
            assert request.method == "POST"
            args = parse_qs(request.content.decode())
            assert args["dataset"] == ["NEW.EXCHANGE"]
            assert args["end_date"] == ["2026-11-28"]
            data={"result":{"AAA":[{"s":"1"}],"AAB":[{"s":"2"}],"ZZZ":[{"s":"3"}]}}
        return httpx.Response(200,json=data)
    src=transport(Databento("synthetic"),handler)
    assert len(src.markets())==1
    datasets.append("NEW.EXCHANGE")
    assert src.markets(True)[-1]["venues"]==["VENUE-1"]
    assert src.levels("NEW.EXCHANGE")==[2,3]
    slot=src._indices.setdefault("NEW.EXCHANGE",{})
    src._index("NEW.EXCHANGE",slot)
    a=src.page("NEW.EXCHANGE","A","",1)
    assert a["items"][0]["symbol"]=="AAA" and src.page("NEW.EXCHANGE","A",a["next"],1)["items"][0]["symbol"]=="AAB"
    assert src.page("NEW.EXCHANGE","%","")["items"]==[]
    src.close()


def test_vendor_routes_reject_unknown_origin_and_remove_key(monkeypatch,tmp_path):
    class Fake(Massive):
        def markets(self,refresh=False):return [{"id":"test","name":"Test market"}]
        def page(self, market, query, cursor, limit, refresh):
            raise MarketError("This market is unavailable with this key.", 403)
    monkeypatch.setitem(personal_feeds.FACTORIES,"massive",Fake)
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR",str(tmp_path))
    registry=Registry()
    app=FastAPI()
    def guard(request,body=True):
        if request.headers.get("origin")=="https://elsewhere.invalid":raise HTTPException(403)
    async def reader(req):return await req.json()
    personal_feeds.register(app,guard,reader,registry)
    with TestClient(app) as client:
        url="/api/market-data/massive"
        assert client.post(url,json={"key":"synthetic"},headers={"Origin":"https://elsewhere.invalid"}).status_code==403
        result=client.post(url,json={"key":"synthetic","remember":False})
        assert result.status_code==200 and "synthetic" not in result.text
        assert not personal_feeds.key_file("massive").exists()
        assert client.get("/api/market-data").json()["connected"] == ["massive"]
        assert "synthetic" not in client.get("/api/market-data").text
        assert client.post(url+"/select",json={"market":"test","symbol":"I:AB"}).json()["symbol"]=="test:I:AB"
        assert client.get(url+"/book?market=test&symbol=I:AB&level=3").status_code==403
        denied = client.get(url+"/symbols?market=test")
        assert denied.status_code == 403
        assert denied.json()["detail"] == "This market is unavailable with this key."
        assert client.delete(url).is_success and not registry.all()
        assert client.get(url+"/markets").status_code==409


def test_personal_rithmic_order_identity_price_units_and_atomic_price_levels():
    r=SimpleNamespace(update_type=[1,2,3],exchange_order_id=["9007199254740999","7","8"],depth_price=[3212.13]*3,
                      depth_size=[6,4,0],transaction_type=[1,2,1],ssboe=1700000000,usecs=43)
    rows=list(order_changes(r))
    assert [(x["order_id"],x["action"],x["side"],x["size"]) for x in rows]==[("9007199254740999","A","B",6),("7","M","A",4),("8","C","B",0)]
    assert rows[0]["price"]=="3212130000000" and rows[0]["ts_event"]=="1700000000000043000"
    levels={"bid":{},"ask":{}}
    r=SimpleNamespace(update_type=3,bid_price=[99.5],bid_size=[9],bid_orders=[2],ask_price=[100],ask_size=[5],ask_orders=[],ssboe=1,usecs=2)
    assert price_update(levels,r)["levels"]==[{"bid_px":"99500000000","bid_sz":9,"bid_ct":2,"ask_px":"100000000000","ask_sz":5,"ask_ct":None}]
    r.update_type=7;r.bid_size=[0];r.ask_size=[2]
    assert price_update(levels,r)["levels"]==[{"ask_px":"100000000000","ask_sz":2,"ask_ct":None}]


def test_rithmic_sdk_tls_and_length_prefixed_protocol(monkeypatch):
    """Real client and protobuf classes, with the wire kept entirely offline."""
    pytest.importorskip("async_rithmic")
    import ssl
    import websockets
    from async_rithmic import protocol_buffers as pb
    from async_rithmic.enums import SearchPattern, SysInfraType
    from async_rithmic.plants.base import TEMPLATES_MAP
    from lse_terminal.providers.personal.rithmic import Rithmic, systems_at

    def frame(message):
        raw = message.SerializeToString()
        return len(raw).to_bytes(4, "big") + raw

    response_type = pb.response_rithmic_system_info_pb2.ResponseRithmicSystemInfo
    request_type = pb.request_rithmic_system_info_pb2.RequestRithmicSystemInfo

    class SystemDirectory:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def send(self, packet):
            assert int.from_bytes(packet[:4], "big") == len(packet[4:])
            assert request_type.FromString(packet[4:]).template_id == 16

        async def recv(self):
            return frame(response_type(template_id=17, rp_code=["0"], system_name=["Offline QA"]))

    def connect(url, *, ssl, open_timeout):
        assert url.startswith("wss://") and open_timeout == 7
        assert ssl.cert_store_stats()["x509_ca"] > 0 and ssl.check_hostname
        return SystemDirectory()

    monkeypatch.setattr(websockets, "connect", connect)

    async def walk():
        assert await systems_at("Chicago") == ["Offline QA"]
        source = Rithmic({"user": "offline", "password": "offline", "system": "Offline QA",
                          "app": "terminal QA", "gateway": "Chicago"})
        assert source.client.ssl_context.verify_mode == ssl.CERT_REQUIRED
        assert source.ticker.infra_type == SysInfraType.TICKER_PLANT
        seen = []

        async def send(packet, *, template_id):
            assert int.from_bytes(packet[:4], "big") == len(packet[4:])
            row = TEMPLATES_MAP[template_id].FromString(packet[4:])
            assert row.template_id == template_id and len(row.user_msg) == 1
            fields = {}
            if template_id == 342:
                assert row.user == "offline"
                fields = {"exchange": "CME", "entitlement_flag": 1}
            elif template_id == 109:
                assert row.pattern == SearchPattern.CONTAINS and row.search_text == "ES"
                fields = {"exchange": "CME", "symbol": "ESZ6", "symbol_name": "E-mini"}
            else:
                assert row.exchange == "CME" and row.symbol == "ESZ6"
                assert row.request == 1
                if template_id == 100:
                    assert row.update_bits == 4
            response = TEMPLATES_MAP[template_id + 1](
                template_id=template_id + 1, user_msg=row.user_msg, rp_code=["0"], **fields)
            assert await source.ticker._process_response(
                source.ticker._convert_bytes_to_response(frame(response)))
            seen.append(template_id)

        monkeypatch.setattr(source.ticker, "_send", send)
        assert (await source.page("CME", "ES", ""))["items"] == [{"symbol": "ESZ6", "name": "E-mini"}]
        await source._subscription("CME", "ESZ6", 2, True)
        await source._subscription("CME", "ESZ6", 3, True)
        assert seen == [342, 109, 100, 117]

    asyncio.run(walk())


def test_databento_history_cost_and_live_use_the_exact_catalogue_identity(monkeypatch):
    calls = []
    start = 1796256000
    def row(stamp, price, volume):
        return {"hd": {"ts_event": str(stamp * 10**9), "publisher_id": 4, "instrument_id": 12},
                "open": str(price * 10**9), "high": str(price * 10**9),
                "low": str(price * 10**9), "close": str(price * 10**9), "volume": str(volume)}
    newest, oldest = row(start + 60, 13, 4), row(start, 12, 5)
    cost = 0
    def handler(request):
        if request.url.path.endswith("list_datasets"):
            return httpx.Response(200, json=["ARCX.PILLAR", "XNAS.ITCH"])
        if request.url.path.endswith("list_publishers"):
            return httpx.Response(200, json=[])
        if request.url.path.endswith("list_schemas"):
            return httpx.Response(200, json=["ohlcv-1m", "trades"])
        if request.url.path.endswith("get_dataset_range"):
            return httpx.Response(200, json={"start": "2026-12-01T00:00:00Z", "end": "2026-12-06T00:00:00Z"})
        assert request.method == "POST"
        args = parse_qs(request.content.decode())
        assert args["dataset"] == ["ARCX.PILLAR"]
        assert args["symbols"] == ["AaOz A"]
        assert args["stype_in"] == ["raw_symbol"] and args["stype_out"] == ["instrument_id"]
        assert "mode" not in args
        calls.append((request.url.path.rsplit("/", 1)[-1], args))
        if request.url.path.endswith("get_cost"):
            return httpx.Response(200, json=cost)
        assert args["encoding"] == ["json"] and args["compression"] == ["none"]
        return httpx.Response(200, text="\n".join(json.dumps(r) for r in (newest, oldest, newest)))
    src = transport(Databento("synthetic"), handler)
    symbol = src.select("ARCX.PILLAR", "AaOz A")
    assert symbol == "ARCX.PILLAR:AaOz A"
    rows = src.candles(symbol, "5m", start="2026-12-03T00:00:00Z", end="2026-12-06T00:00:00Z")
    assert rows.iloc[0].tolist() == [start, 12, 13, 12, 13, 9]
    assert {k: v for k, v in calls[1][1].items() if k in calls[0][1]} == calls[0][1]
    cost = 0.03
    with pytest.raises(MarketError) as denied:
        src.candles(symbol, "5m")
    assert denied.value.status == 402 and calls[-1][0] == "metadata.get_cost"
    src.allow_metered_history = True
    src.candles(symbol, "5m")
    assert [call[0] for call in calls] == ["metadata.get_cost", "timeseries.get_range", "metadata.get_cost", "timeseries.get_range"]

    TradeMsg = type("TradeMsg", (SimpleNamespace,), {})
    def trade(sequence, stamp, price):
        return TradeMsg(publisher_id=4, instrument_id=12, sequence=sequence,
                        ts_event=stamp * 10**9, price=price * 10**9, size=2)
    first = trade(200, start + 300, 15)
    late = trade(201, start + 299, 14)
    async def records(market, schema, tickers):
        assert market == "ARCX.PILLAR" and schema == "trades" and tickers == ["AaOz A"]
        for item in (first, first, late):
            yield item
    async def live():
        return [tick async for tick in src.stream([symbol])]
    monkeypatch.setattr(src, "records", records)
    assert [tick["price"] for tick in asyncio.run(live())] == [15, 14]
    assert src.prices(["XNAS.ITCH:AaOz A", symbol])[0]["price"] == 15
    assert src.prices(["XNAS.ITCH:AaOz A"]) == []
    src.close()


def test_massive_snapshot_prices_use_trade_and_fx_bid_source_times():
    src = Massive("synthetic")
    src.markets = lambda: [{"id": "fx"}, {"id": "stocks"}]
    def handler(request):
        name = request.url.params["ticker.any_of"]
        if name == "C:EURUSD":
            row = {"ticker": name, "last_quote": {"bid": 1.14, "ask": 1.15, "last_updated": 1796342400000000000},
                   "session": {"close": 1.13, "last_updated": 1796342399000000000}}
        else:
            row = {"ticker": name, "last_updated": 1796342400000000000,
                   "last_trade": {"price": 10, "last_updated": 1796342300000000000}}
        return httpx.Response(200, json={"results": [row]})
    transport(src, handler)
    assert src.prices(["fx:C:EURUSD", "stocks:AAOZ"]) == [
        {"symbol": "fx:C:EURUSD", "price": 1.14, "ts": 1796342400, "bid": 1.14, "ask": 1.15},
        {"symbol": "stocks:AAOZ", "price": 10, "ts": 1796342300},
    ]
    src.close()


def test_databento_parent_fallback_returns_raw_contracts_and_keeps_dated_spelling():
    calls = []
    dataset = "GLBX.MDP3"

    def handler(request):
        if request.url.path.endswith("list_datasets"):
            return httpx.Response(200, json=[dataset])
        if request.url.path.endswith("list_publishers"):
            return httpx.Response(200, json=[])
        if request.url.path.endswith("get_dataset_range"):
            return httpx.Response(200, json={"end": "2026-11-28T16:00:00Z"})
        assert request.url.path.endswith("symbology.resolve") and request.method == "POST"
        args = parse_qs(request.content.decode())
        assert args["dataset"] == [dataset]
        source, target, symbols = (args[field][0] for field in ("stype_in", "stype_out", "symbols"))
        if args["end_date"] == ["2026-11-29"]:
            return httpx.Response(422, json={"detail": {"case": "dataset_unavailable_range"}})
        assert args["start_date"] == ["2026-11-24"] and args["end_date"] == ["2026-11-28"]
        calls.append((source, target, symbols))
        if symbols == "ALL_SYMBOLS":
            return httpx.Response(422, json={"detail": {"case": "symbology_all_symbols_with_incompatible_dataset"}})
        mappings = {
            ("raw_symbol", "instrument_id", "EsZ6"): {"EsZ6": [{"s": "91"}]},
            ("parent", "instrument_id", "ES.FUT,ES.OPT"): {"ES.FUT": [{"s": "91"}, {"s": "92", "d0": "2026-11-27", "d1": "2026-11-28"}], "ES.OPT": [{"s": "93"}]},
            ("instrument_id", "raw_symbol", "91,92,93"): {"91": [{"s": "EsZ6"}], "92": [{"s": "ESH7", "d0": "2026-11-27"}, {"s": "OTHER", "d1": "2026-11-27"}], "93": [{"s": "ESZ6 C6000"}]},
        }
        assert (source, target, symbols) in mappings
        return httpx.Response(200, json={"result": mappings[(source, target, symbols)]})

    src = transport(Databento("synthetic"), handler)
    slot = src._indices.setdefault(dataset, {})
    src._index(dataset, slot)
    assert slot["per_product"]
    first = src.page(dataset, "EsZ6", "", 1)
    assert first == {"items": [{"symbol": "EsZ6", "name": "EsZ6"}], "next": "1"}
    remainder = src.page(dataset, "EsZ6", first["next"], 5)
    assert [row["symbol"] for row in remainder["items"]] == ["ESH7", "ESZ6 C6000"]
    assert remainder["next"] == "" and len(calls) == 4
    src.close()


def test_databento_product_search_takes_the_contracts_from_one_answer_and_lists_the_nearest_first():
    """The vendor answers a parent with its contracts' own symbols as keys (read 2026-12-09: 46 for ES.FUT, 9,259 for
    ES.OPT). They are listed from that one answer, the outright contracts by expiry, and no number is asked back."""
    from datetime import date
    from lse_terminal.providers.personal.databento import contract_expiry
    calls = []
    dataset = "GLBX.MDP3"

    def handler(request):
        if request.url.path.endswith("list_datasets"):
            return httpx.Response(200, json=[dataset])
        if request.url.path.endswith("list_publishers"):
            return httpx.Response(200, json=[])
        if request.url.path.endswith("get_dataset_range"):
            return httpx.Response(200, json={"end": "2026-12-09T16:00:00Z"})
        args = parse_qs(request.content.decode())
        source, target, symbols = (args[field][0] for field in ("stype_in", "stype_out", "symbols"))
        calls.append((source, target, symbols))
        if symbols == "ALL_SYMBOLS":
            return httpx.Response(422, json={"detail": {"case": "symbology_all_symbols_with_incompatible_dataset"}})
        if source == "raw_symbol":
            return httpx.Response(200, json={"result": {}})
        assert (source, target, symbols) == ("parent", "instrument_id", "ES.FUT,ES.OPT")
        one = lambda ident: [{"d0": "2026-12-05", "d1": "2026-12-09", "s": ident}]
        return httpx.Response(200, json={"result": {
            "ESH0": one("1"), "ESH7": one("2"), "ESZ6": one("3"), "ESZ6-ESH7": one("4"), "ESM7": one("5"),
            "ESZ9 C2400": one("6"), "UD:1V: GN 2561117": one("7"), "ESU7": [], "ES.OPT": []}})

    src = transport(Databento("synthetic"), handler)
    slot = src._indices.setdefault(dataset, {})
    src._index(dataset, slot)
    page = src.page(dataset, "ES", "", 40)
    assert [row["symbol"] for row in page["items"]] == ["ESZ6", "ESH7", "ESM7", "ESH0", "ESZ6-ESH7", "ESZ9 C2400", "UD:1V: GN 2561117"]
    assert calls == [("raw_symbol", "instrument_id", "ALL_SYMBOLS"), ("raw_symbol", "instrument_id", "ES"),
                     ("parent", "instrument_id", "ES.FUT,ES.OPT")]
    src.close()
    today = date(2026, 12, 9)
    assert contract_expiry("ESZ6", today) == ("ES", 2026, 12) and contract_expiry("ESH0", today) == ("ES", 2030, 3)
    assert contract_expiry("MNQH27", today) == ("MNQ", 2027, 3) and contract_expiry("GCG4", today) == ("GC", 2034, 2)
    assert contract_expiry("ESZ6-ESH7", today) is None and contract_expiry("ES.FUT", today) is None and contract_expiry("AAPL", today) is None
