"""London Strategic Edge's own MCP server as the Terminal's agents reach it (engine/lse_mcp.py): one tool, lse_data."""
import json

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from lse_terminal.engine import lse_mcp, mcp_client
from lse_terminal.engine.server import create_app

SERVER_TOOLS = [
    {"name": "get_company", "description": "One company: what it does, sector and industry. More words follow here.",
     "inputSchema": {"type": "object", "properties": {"symbol": {"type": "string"},
                     "fields": {"anyOf": [{"type": "array", "items": {"type": "string"}}, {"type": "null"}]}}, "required": ["symbol"]}},
    {"name": "get_candles", "description": "OHLCV candles of one instrument between two dates, as CSV with UTC times.",
     "inputSchema": {"type": "object", "properties": {"market": {"type": "string"}, "symbol": {"type": "string"},
                     "timeframe": {"type": "string", "enum": ["1m", "1h", "1d"]}}, "required": ["market", "symbol"]}},
    {"name": "brand_new_tool", "description": "Something the server gained after this Terminal was built.",
     "inputSchema": {"type": "object", "properties": {}}},
]


@pytest.fixture(autouse=True)
def fresh(monkeypatch, tmp_path):
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path))
    monkeypatch.delenv("LSE_TERMINAL_KEY_ISSUER", raising=False)
    lse_mcp._state.update(tools=None, read_at=0.0, tried_at=0.0, address="", reading=False)


def server(monkeypatch, answer):
    asked = []

    def post(body, key=None, timeout=None):
        asked.append((body["method"], (body.get("params") or {}).get("name"), (body.get("params") or {}).get("arguments"), key))
        if body["method"] == "tools/list":
            return {"result": {"tools": SERVER_TOOLS}}
        return answer(body)
    monkeypatch.setattr(lse_mcp, "_post", post)
    return asked


def text(value, wrong=False):
    return {"result": {"content": [{"type": "text", "text": value}], "isError": wrong}}


def test_the_address_follows_the_keys_issuer(monkeypatch):
    assert lse_mcp.address() == "https://mcp.londonstrategicedge.com/mcp"
    monkeypatch.setenv("LSE_TERMINAL_KEY_ISSUER", "demo")
    assert lse_mcp.address() == "https://mcp.lsedemo.com/mcp"


def test_the_menu_carries_the_kept_list_until_the_server_answers_and_never_waits(monkeypatch):
    monkeypatch.setattr(lse_mcp, "_read_server", lambda: None)          # a server that does not answer
    tool = lse_mcp.menu_tool()
    assert tool["name"] == "lse_data" and tool["inputSchema"]["required"] == ["tool"]
    assert "get_financial_reports(symbol*" in tool["description"] and "get_economic_calendar(" in tool["description"]
    assert tool["inputSchema"]["properties"]["tool"]["enum"][-1] == "help"
    assert len(json.dumps(tool)) <= lse_mcp.MOST_TOOL_JSON < 8000        # a hosted turn takes 8,000 characters a tool


def test_the_menu_is_the_live_servers_once_read(monkeypatch):
    server(monkeypatch, lambda body: text("unused"))
    assert lse_mcp.tools(wait=True) == SERVER_TOOLS
    tool = lse_mcp.menu([{"name": "lse_data", "description": "static"}, {"name": "other", "description": "kept"}])
    assert tool[1] == {"name": "other", "description": "kept"}
    assert "- brand_new_tool(): Something the server gained" in tool[0]["description"]
    assert "- get_candles(market*, symbol*, timeframe=1m|1h|1d): OHLCV candles of one instrument" in tool[0]["description"]
    assert tool[0]["inputSchema"]["properties"]["tool"]["enum"] == ["get_company", "get_candles", "brand_new_tool", "help"]
    # kept for a start without the network
    lse_mcp._state.update(tools=None, read_at=0.0, tried_at=0.0)
    monkeypatch.setattr(lse_mcp, "_post", lambda *a, **k: (_ for _ in ()).throw(httpx.ConnectError("down")))
    assert lse_mcp.tools(wait=True) == SERVER_TOOLS


def test_a_call_goes_to_the_server_with_the_persons_key_and_comes_back_as_text(monkeypatch):
    asked = server(monkeypatch, lambda body: text("symbol,close\nAAPL,189.5"))
    lse_mcp.tools(wait=True)
    assert lse_mcp.call({"tool": "get_company", "args": {"symbol": "AAPL"}}, "the-key") == "symbol,close\nAAPL,189.5"
    assert asked[-1] == ("tools/call", "get_company", {"symbol": "AAPL"}, "the-key")
    # parameters put beside `tool`, or sent as a JSON string, mean the same
    lse_mcp.call({"tool": "get_company", "symbol": "MSFT"}, "the-key")
    assert asked[-1][2] == {"symbol": "MSFT"}
    lse_mcp.call({"tool": "get_company", "args": '{"symbol": "NVDA"}'}, "the-key")
    assert asked[-1][2] == {"symbol": "NVDA"}
    # a list the model wrote as one string, where the server's schema takes only a list
    lse_mcp.call({"tool": "get_company", "args": {"symbol": "NVDA, AMD", "fields": "revenue, netIncome"}}, "the-key")
    assert asked[-1][2] == {"symbol": "NVDA, AMD", "fields": ["revenue", "netIncome"]}


def test_refusals_are_sentences_an_agent_can_act_on(monkeypatch):
    server(monkeypatch, lambda body: text("Error executing tool get_candles: CME Group data is not available through this MCP server.", wrong=True))
    lse_mcp.tools(wait=True)
    with pytest.raises(HTTPException) as refused:
        lse_mcp.call({"tool": "get_candles", "args": {"market": "cme", "symbol": "ESZ6"}}, "the-key")
    assert refused.value.status_code == 400 and refused.value.detail == "get_candles: CME Group data is not available through this MCP server."
    with pytest.raises(HTTPException) as unknown:
        lse_mcp.call({"tool": "get_everything"}, "the-key")
    assert unknown.value.status_code == 404 and "get_company, get_candles, brand_new_tool" in unknown.value.detail
    with pytest.raises(HTTPException) as keyless:
        lse_mcp.call({"tool": "get_company", "args": {"symbol": "AAPL"}}, None)
    assert keyless.value.status_code == 401 and "Connections" in keyless.value.detail


def test_a_server_that_cannot_be_reached_or_refuses_the_key_says_so(monkeypatch):
    def down(body):
        raise httpx.ConnectError("down")
    server(monkeypatch, down)
    lse_mcp.tools(wait=True)
    with pytest.raises(HTTPException) as unreachable:
        lse_mcp.call({"tool": "get_company", "args": {"symbol": "AAPL"}}, "the-key")
    assert unreachable.value.status_code == 502 and "could not be reached" in unreachable.value.detail
    server(monkeypatch, lambda body: text("Error executing tool get_company: This tool needs your London Strategic Edge API key. "
                                          "Add it to this MCP server's connection in your app: the header 'Authorization: Bearer <your key>'", wrong=True))
    with pytest.raises(HTTPException) as bad_key:
        lse_mcp.call({"tool": "get_company", "args": {"symbol": "AAPL"}}, "an-old-key")
    assert "did not accept this Terminal's LSE key" in bad_key.value.detail and "Bearer" not in bad_key.value.detail


def test_help_gives_the_catalogue_or_one_tools_schema(monkeypatch):
    server(monkeypatch, lambda body: text("unused"))
    assert "get_candles(market*, symbol*, timeframe=1m|1h|1d)" in lse_mcp.call({"tool": "help"}, None)       # no key needed to look
    one = json.loads(lse_mcp.call({"tool": "help", "args": {"tool": "get_company"}}, None))
    assert one["tool"] == "get_company" and one["parameters"]["required"] == ["symbol"]
    with pytest.raises(HTTPException):
        lse_mcp.call({"tool": "help", "args": {"tool": "nope"}}, None)


def test_a_long_answer_is_cut_at_a_line_and_says_so():
    rows = "\n".join(f"2026-12-01T00:{i % 60:02d}:00Z,{i}" for i in range(4000))
    cut = lse_mcp.fit("time,close\n" + rows)
    assert len(cut) < 20_000 and cut.splitlines()[0] == "time,close"
    shown = len(cut.splitlines()) - 1
    assert cut.splitlines()[-1].startswith("[Cut here:") and "import_lse_data" in cut.splitlines()[-1]
    assert f"{4001 - shown:,} more lines" in cut.splitlines()[-1]
    assert lse_mcp.fit("short") == "short"


def test_through_the_engines_own_tool_door(monkeypatch, tmp_path):
    from lse_terminal.engine import config
    asked = server(monkeypatch, lambda body: text("plan,free"))
    client = TestClient(create_app(), base_url="http://127.0.0.1:7787")
    client.headers["Origin"] = "http://127.0.0.1:7787"

    def run(**args):
        return client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                         "params": {"name": "lse_data", "arguments": args}}).json()["result"]
    monkeypatch.delenv("LSE_API_KEY", raising=False)
    keyless = run(tool="get_company", args={"symbol": "AAPL"})
    assert keyless["isError"] and "Connections" in keyless["content"][0]["text"]
    config.set_lse_api_key("test-personal-key-a")
    answered = run(tool="get_company", args={"symbol": "AAPL"})
    assert not answered.get("isError") and answered["content"][0]["text"] == "plan,free"
    assert asked[-1] == ("tools/call", "get_company", {"symbol": "AAPL"}, "test-personal-key-a")


def test_calls_share_one_connection_and_a_dropped_one_is_asked_once_more(monkeypatch):
    seen, drop = [], [True]

    def answer(request):
        seen.append(request.headers.get("authorization"))
        if drop[0]:
            drop[0] = False
            raise httpx.RemoteProtocolError("the far end closed the kept connection", request=request)
        return httpx.Response(200, json={"result": {"content": [{"type": "text", "text": "ok"}]}})
    kept = httpx.Client(transport=httpx.MockTransport(answer))
    monkeypatch.setattr(lse_mcp, "_client", kept)
    assert lse_mcp._http() is kept and lse_mcp._http() is kept           # not a new client for each call
    reply = lse_mcp._post({"jsonrpc": "2.0", "id": 1, "method": "tools/call"}, "the-key")
    assert reply["result"]["content"][0]["text"] == "ok" and seen == ["Bearer the-key"] * 2
    kept.close()
    assert lse_mcp._http() is not kept                                    # a closed one is replaced


def test_help_waits_for_a_read_of_the_server_that_is_already_on_its_way(monkeypatch):
    import threading, time
    release = threading.Event()

    def slow_read():
        release.wait(5)
        with lse_mcp._lock:
            lse_mcp._state.update(tools=SERVER_TOOLS, read_at=time.time(), reading=False)
    monkeypatch.setattr(lse_mcp, "_read_server", slow_read)
    assert lse_mcp.tools() is None                       # the menu's ask: a thread goes off to read, nobody waits
    threading.Timer(0.3, release.set).start()
    began = time.time()
    one = json.loads(lse_mcp.call({"tool": "help", "args": {"tool": "get_company"}}, None))
    assert one["parameters"]["required"] == ["symbol"] and 0.2 < time.time() - began < 4      # it waited for that read


def test_a_stream_or_batch_gives_the_reply_asked_for():
    stream = ('event: message\ndata: {"jsonrpc":"2.0","method":"notifications/message"}\n\n'
              'data: {"jsonrpc":"2.0","id":7,"result":{"ok":true}}\n\n'
              'data: {"jsonrpc":"2.0","id":8,"result":{"ok":false}}\n\n')
    assert mcp_client.reply_of(stream, "text/event-stream", 7) == {"jsonrpc": "2.0", "id": 7, "result": {"ok": True}}
    assert mcp_client.reply_of('[{"id":1,"result":{}},{"id":2,"result":{"x":1}}]', "application/json", 2)["result"] == {"x": 1}


def test_post_reads_the_answer_before_a_final_notification(monkeypatch):
    stream = ('event: message\ndata: {"jsonrpc":"2.0","id":1,"result":{"content":[{"type":"text","text":"ok"}]}}\n\n'
              'event: message\ndata: {"jsonrpc":"2.0","method":"notifications/message","params":{}}\n\n')
    kept = httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(200, text=stream, headers={"content-type": "text/event-stream"})))
    monkeypatch.setattr(lse_mcp, "_client", kept)
    reply = lse_mcp._post({"jsonrpc": "2.0", "id": 1, "method": "tools/call"}, "the-key")
    assert reply["result"]["content"][0]["text"] == "ok"
    kept.close()
