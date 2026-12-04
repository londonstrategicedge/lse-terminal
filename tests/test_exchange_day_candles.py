"""A CME chart reaches the present: the candles the exchange host keeps follow the archive's."""
from datetime import datetime, timezone

import httpx
import pytest

from lse_terminal.providers import exchange_markets

ARCHIVE = "https://download.londonstrategicedge.com/v3/candles"
HOST = "https://cme.londonstrategicedge.com/v1/depthmap/candles"
HEAD = '"time","open","high","low","close","volume","trades"\n'


def at(text):
    return int(datetime.fromisoformat(text).replace(tzinfo=timezone.utc).timestamp())


@pytest.fixture
def calls(monkeypatch):
    """Both hosts as stand-ins: what each answers is set by the test, what each was asked is kept."""
    state = {"archive": HEAD, "host": HEAD, "host_status": 200, "asked": []}
    real = httpx.Client

    def handler(request):
        state["asked"].append((str(request.url).split("?")[0], dict(request.url.params), request.headers.get("x-api-key")))
        if str(request.url).startswith(ARCHIVE):
            return httpx.Response(200, text=state["archive"])
        if str(request.url).startswith(HOST):
            if state["host_status"] == "down":
                raise httpx.ConnectError("no route")
            return httpx.Response(state["host_status"], text=state["host"])
        return httpx.Response(404)

    monkeypatch.setattr(exchange_markets.httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    monkeypatch.delenv("LSE_TERMINAL_CME_DAYCANDLES_URL", raising=False)
    return state


def test_the_hosts_candles_follow_the_archives_and_never_replace_one(calls):
    calls["archive"] = HEAD + '"2026-12-01 23:58:00",7405.25,7405.5,7404.75,7405.25,29,21\n"2026-12-01 23:59:00",7405.25,7407,7405.25,7406.75,61,40\n'
    # the host also has the archive's last minute (with other numbers) and one out of order: neither is taken
    calls["host"] = HEAD + ('"2026-12-01 23:59:00",1,1,1,1,1,1\n"2026-12-02 19:42:00",7425.5,7426.25,7425.25,7426,855,306\n'
                            '"2026-12-02 19:43:00",7426.25,7426.75,7424.5,7425.25,1170,321\n"2026-12-02 19:42:00",9,9,9,9,9,9\n')
    # 2,000 one-minute candles back from 19:44 reach into the day before, where the archive ends
    df = exchange_markets.candles("key-1", "cme", "ESZ6", "1m", 2000, None, "2026-12-02 19:44:00")
    assert df["ts"].tolist() == [at("2026-12-01 23:58:00"), at("2026-12-01 23:59:00"), at("2026-12-02 19:42:00"), at("2026-12-02 19:43:00")]
    assert df["close"].tolist() == [7405.25, 7406.75, 7426.0, 7425.25] and df["volume"].tolist() == [29.0, 61.0, 855.0, 1170.0]
    archive, host = calls["asked"]
    assert archive[0] == ARCHIVE and host[0] == HOST and host[2] == "key-1"
    # asked only for what follows the archive's last candle, in the host's own words
    assert host[1] == {"symbol": "ESZ6", "timeframe": "1m", "from": str(at("2026-12-02 00:00:00")), "to": str(at("2026-12-02 19:44:00"))}


def test_an_archive_with_nothing_in_the_stretch_still_gets_the_hosts_candles(calls):
    calls["host"] = HEAD + '"2026-12-02 19:40:00",7425,7426,7424,7425.5,300,90\n'
    df = exchange_markets.candles("key-1", "cme", "ESZ6", "5m", 10, None, "2026-12-02 19:44:00")
    assert df["ts"].tolist() == [at("2026-12-02 19:40:00")]
    assert int(calls["asked"][1][1]["from"]) == at("2026-12-02 19:44:00") - 300 * 12


@pytest.mark.parametrize("status, body", [(403, '{"code":"plan-required"}'), (401, ""), (404, '{"error":"symbol-unknown"}'), (502, "bad gateway"),
                                         (200, "<html>not candles</html>"), (200, HEAD + '"not a time",1,1,1,1,1,1\n'), ("down", "")])
def test_nothing_the_host_says_can_fail_a_chart(calls, status, body):
    calls["archive"] = HEAD + '"2026-12-01 23:59:00",7405.25,7407,7405.25,7406.75,61,40\n'
    calls["host_status"], calls["host"] = status, body
    df = exchange_markets.candles("key-1", "cme", "ESZ6", "1m", 2000, None, "2026-12-02 19:44:00")
    assert df["ts"].tolist() == [at("2026-12-01 23:59:00")]


def test_only_cme_and_only_candles_narrower_than_a_day_ask_the_host(calls):
    calls["archive"] = HEAD + '"2026-12-01 00:00:00",1,2,0.5,1.5,10,3\n'
    exchange_markets.candles("key-1", "nasdaq", "NVDA", "1m", 500, None, "2026-12-01 20:00:00")
    exchange_markets.candles("key-1", "cme", "ESZ6", "1d", 500, None, "2026-12-02 19:44:00")
    assert [c[0] for c in calls["asked"]] == [ARCHIVE, ARCHIVE]


def test_a_page_asked_from_a_start_stops_at_its_limit(calls):
    calls["archive"] = HEAD + '"2026-12-01 23:58:00",1,1,1,1,1,1\n"2026-12-01 23:59:00",2,2,2,2,2,2\n'
    calls["host"] = HEAD + '"2026-12-02 00:00:00",3,3,3,3,3,3\n"2026-12-02 00:01:00",4,4,4,4,4,4\n'
    # the archive fills the page: the host is not asked
    df = exchange_markets.candles("key-1", "cme", "ESZ6", "1m", 2, "2026-12-01 23:58:00", None)
    assert df["close"].tolist() == [1.0, 2.0] and len(calls["asked"]) == 1
    # one row short: the host's first candle completes it
    df = exchange_markets.candles("key-1", "cme", "ESZ6", "1m", 3, "2026-12-01 23:58:00", "2026-12-02 20:00:00")
    assert df["close"].tolist() == [1.0, 2.0, 3.0]


def test_the_newest_candles_win_the_limit(calls):
    calls["archive"] = HEAD + "".join(f'"2026-12-02 19:{m:02d}:00",1,1,1,1,1,1\n' for m in range(38, 42))
    calls["host"] = HEAD + '"2026-12-02 19:42:00",3,3,3,3,3,3\n"2026-12-02 19:43:00",4,4,4,4,4,4\n'
    df = exchange_markets.candles("key-1", "cme", "ESZ6", "1m", 4, None, "2026-12-02 19:44:00")
    assert df["ts"].tolist() == [at("2026-12-02 19:40:00"), at("2026-12-02 19:41:00"), at("2026-12-02 19:42:00"), at("2026-12-02 19:43:00")]


def test_a_test_address_must_be_on_this_machine(calls, monkeypatch):
    from lse_terminal.engine.exchange_depth import day_candles_url
    monkeypatch.setenv("LSE_TERMINAL_CME_DAYCANDLES_URL", "https://elsewhere.example/v1/depthmap/candles")
    assert day_candles_url("cme") == HOST
    monkeypatch.setenv("LSE_TERMINAL_CME_DAYCANDLES_URL", "http://127.0.0.1:9095/v1/candles")
    assert day_candles_url("cme") == "http://127.0.0.1:9095/v1/candles" and day_candles_url("nasdaq") is None
