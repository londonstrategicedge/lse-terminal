import asyncio
from collections import deque
import json

from fastapi.testclient import TestClient
from websockets.exceptions import ConnectionClosedError
from websockets.frames import Close

from lse_terminal.engine import config, exchange_depth, market_account
from lse_terminal.engine.exchange_quotes import QuoteBoard, quote
from lse_terminal.engine.server import create_app
from lse_terminal.providers.lse import LseProvider


def top(bid, ask):
    return {"ts_event": "1796045506081847187", "levels": [{"bid_px": bid, "bid_sz": 2, "ask_px": ask, "ask_sz": 1}]}


def test_real_side_trade_time_and_no_quote():
    undef = 2**63 - 1
    row = quote("CME:NQZ6", top(26972250000000, 26973250000000))
    assert (row["price"], row["quote_kind"], row["ask"], int(row["ts"])) == (26972.25, "bid", 26973.25, 1796045506)
    assert quote("CME:SPREAD", top(-500000000, 0))["price"] == -0.5
    assert quote("CME:ASK", top(undef, 125000000))["quote_kind"] == "ask"
    assert quote("CME:TRADE", dict(top(undef, undef), action="T", price=100000000))["price"] == .1
    assert quote("CME:EMPTY", top(undef, undef)) == {"symbol":"CME:EMPTY", "quote_state":"empty"}
    assert quote("CME:TIME", dict(top(12, 13), ts_event=2**64-1))["quote_state"] == "empty"


class Socket:
    def __init__(self, market, key, calls, fail=None):
        self.market, self.key, self.calls, self.fail = market, key, calls, fail
        self.messages = deque()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass

    async def send(self, frame):
        msg = json.loads(frame)
        names = msg["symbols"]
        self.calls.append((self.market, self.key, names))
        assert msg["level"] == 1
        if self.fail in names:
            raise ConnectionClosedError(Close(1008, "symbol unavailable at Level 1: " + self.fail), None)
        for name in names:
            self.messages.extend([{"type": "snapshot_book", "symbol": name, "record": top(1250000000, 1500000000)},
                                  {"type": "snapshot_end", "symbol": name}])

    async def recv(self):
        return json.dumps(self.messages.popleft())


def test_unavailable_symbol_does_not_block_neighbors_and_cache_resets():
    calls = []
    board = QuoteBoard(lambda m,k: Socket(m,k,calls,"OLD"))
    names = {s:"CME:"+s for s in ["NQZ6","OLD","MESZ6"]}
    for account in ["one","one","two"]:
        rows = asyncio.run(board.read("cme", account, names, (account, 0)))
        assert [r["quote_state"] for r in rows] == ["quoted", "unlisted", "quoted"]
    assert len(calls) == 5 and all(m == "cme" for m, _, _ in calls)


def test_mixed_board_routes_by_venue_and_respects_connection(tmp_path, monkeypatch):
    monkeypatch.delenv("LSE_API_KEY", raising=False)
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path))
    config.set_lse_api_key("personal")
    market_account.remember("personal", {"cme": "personal-cme"})
    calls = []
    monkeypatch.setattr(exchange_depth, "socket", lambda m,k: Socket(m,k,calls))
    async def usage(url, key, params=None):
        return {"markets": ["cme"] if key == "personal-cme" else [], "levels":{"cme":["L1"]}}
    monkeypatch.setattr(exchange_depth, "read_json", usage)
    def ordinary(self, names):
        assert names == ["ABC"]
        return [{"symbol":"ABC","price":7}]
    monkeypatch.setattr(LseProvider, "prices", ordinary)
    client = TestClient(create_app(), base_url="http://127.0.0.1:7787")
    url = "/api/prices?provider=lse&symbols=ABC,CME:ABC,CME:DEF,NASDAQ:ABC"
    rows = client.get(url).json()
    assert [(r["symbol"],r.get("price")) for r in rows] == [("ABC",7),("CME:ABC",1.25),("CME:DEF",1.25),("NASDAQ:ABC",None)]
    assert rows[-1]["quote_state"] == "locked" and calls == [("cme","personal-cme",["ABC","DEF"])]
    assert client.get(url, headers={"Origin":"https://example.invalid"}).status_code == 403
    config.set_lse_api_key("other")
    rows = client.get(url).json()
    assert all(r["quote_state"] == "locked" for r in rows[1:]) and len(calls) == 1

    config.set_lse_api_key("personal-cme")
    market_account.remember("personal-cme", {"cme": "personal-cme"})

    def unavailable_global(*args):
        raise RuntimeError("Global Markets unavailable for this key")

    monkeypatch.setattr(LseProvider, "prices", unavailable_global)
    rows = client.get(url).json()
    assert [(r["symbol"], r["quote_state"]) for r in rows] == [
        ("CME:ABC", "quoted"), ("CME:DEF", "quoted"), ("NASDAQ:ABC", "locked")]
