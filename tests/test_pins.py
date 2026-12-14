"""Pins (engine/pins.py): an answer of a tool that only reads, kept on the dashboard as one of its
widgets and asked again by the Terminal with no model. What a pin keeps (the question, never the rows); which questions
can be pinned and the sentence for those that cannot; every shape of answer the pinnable tools give, as a table; the
short cache and the last good answer of a refresh that fails; dates that move forward; the routes the page uses; the
assistant's two actions (pin asks the person first, dashboard reads) through the doors; the size a hosted turn takes."""
import json
from datetime import date
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from lse_terminal.engine import lse_mcp, model_connections as models, my_tools, pins, terminal_actions, workspace
from lse_terminal.engine.server import create_app

CANDLES = """AAPL (us_stocks) 1d candles, 2026-11-25 to 2026-12-10: 3 rows, split-adjusted, times UTC (a daily or longer candle's time is its first observed minute; date is its session). Export 65e3770ab67743fea647583b5c0e701f.
time,open,high,low,close,volume,trades,date
2026-12-05 09:00:00,346.62,347.09,341.03,343.5,17862803,339282,2026-12-05
2026-12-08 09:00:00,343.37,347.79,342.01,347.1,17284210,309187,2026-12-08
2026-12-09 09:00:00,346.12,347.21,343.52,345.7012,15382463,287453,2026-12-09"""
CALENDAR = """economic calendar (US), 2030-01-10 to 2030-01-10: 3 rows. Export e0ead3d58a6644ea836e1f2afa82daac.
time_utc,country,event,period,actual,previous,consensus,forecast
2030-01-10 13:30:00,US,Continuing Jobless Claims,NOV/28,,1730K,1720K,
2030-01-10 13:30:00,US,Core Inflation Rate MoM,NOV,,0.3%,0.2%,
2030-01-10 15:30:00,US,EIA Natural Gas Stocks Change,DEC/04,,-24,,"""


@pytest.fixture(autouse=True)
def fresh(tmp_path, monkeypatch):
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path))
    monkeypatch.delenv("LSE_API_KEY", raising=False)
    monkeypatch.setattr(lse_mcp, "_read_server", lambda: None)           # the catalogue kept in lse_mcp, no network
    pins._answers.clear()
    pins._good.clear()
    kept = my_tools.providers()
    yield
    for prefix in my_tools.providers():
        my_tools.unregister_provider(prefix)
    for prefix, provider in kept.items():
        my_tools.register_provider(prefix, provider)


class Ctx:
    """A stand-in for server.py's Engine: answers each tool from a dict (a callable for a refusal), records pushes."""

    def __init__(self, answers=None):
        self.answers, self.asked, self.pushed, self.card = dict(answers or {}), [], [], ""

    def dispatch(self, name, args, call=None):
        self.asked.append((name, json.loads(json.dumps(args))))
        answer = self.answers.get((args.get("tool") if name in ("lse_data", "my_tools") else name))
        if callable(answer):
            return answer(args)
        if answer is None:
            raise HTTPException(400, f"{name}: nothing to answer")
        return answer

    def push(self, event):
        self.pushed.append(event)
        return 1


AAPL = {"tool": "get_candles", "args": {"market": "us_stocks", "symbol": "AAPL", "start": "2026-11-25",
                                        "end": "2026-12-10", "timeframe": "1d"}}


# ── an answer as a table ─────────────────────────────────────────────────────────────────────────────────────────

def test_a_data_server_answer_is_its_csv_under_its_first_line_newest_first():
    t = pins.table(CANDLES + "\n[Cut here: 12 more lines were returned and are not shown.]")
    # the session's date leads; the candle's first minute says the same day, so it is not said twice
    assert [c["key"] for c in t["columns"]] == ["date", "open", "high", "low", "close", "volume", "trades"]
    assert t["columns"][0] == {"key": "date", "label": "Date", "kind": "time"}
    close = next(c for c in t["columns"] if c["key"] == "close")
    assert close["kind"] == "number" and close["decimals"] == 1         # the places most of its figures are quoted in
    assert next(c for c in t["columns"] if c["key"] == "volume")["decimals"] == 0
    assert [r["date"] for r in t["rows"]] == ["2026-12-09", "2026-12-08", "2026-12-05"]       # history: newest first
    assert t["rows"][0]["close"] == 345.7012 and isinstance(t["rows"][0]["volume"], int)
    assert t["count"] == 3 and t["time"] == "date" and t["chart"] and t["line"] == "close"
    assert t["t"][0] > t["t"][-1] and t["note"].startswith("AAPL (us_stocks) 1d candles")


def test_a_schedule_keeps_its_order_says_its_day_once_and_lines_up_figures():
    t = pins.table(CALENDAR)
    assert [r["time_utc"] for r in t["rows"]] == ["13:30", "13:30", "15:30"]            # times still to come: in order
    assert t["columns"][0]["label"] == "10 Jan 2030, UTC"
    assert [c["key"] for c in t["columns"]][4] == "actual"                              # empty until it is released
    assert next(c for c in t["columns"] if c["key"] == "previous").get("align") == "right"   # 1730K, 0.3%, -24
    assert not t["chart"]                                                               # no numbers to draw


def test_json_answers_of_the_terminals_own_tools_are_tables_too():
    candles = json.dumps({"provider": "lse", "symbol": "EUR/USD", "candles": [[1, 2, 3, 4, 5, 6]],
                          "candles_utc": [{"timestamp_utc": "2026-12-09T22:00:00Z", "open": 1.08853, "close": 1.08921},
                                          {"timestamp_utc": "2026-12-09T23:00:00Z", "open": 1.0892, "close": 1.08896}]})
    t = pins.table(candles)
    assert [c["key"] for c in t["columns"]] == ["timestamp_utc", "open", "close"] and t["rows"][0]["close"] == 1.08896
    assert t["columns"][0]["label"] == "9 Dec 2026, UTC" and t["rows"][0]["timestamp_utc"] == "23:00"
    assert next(c for c in t["columns"] if c["key"] == "close")["decimals"] == 5
    # one entry per account (get_positions, get_fills): their records in one table; none says so in words
    fills = pins.table(json.dumps({"accounts": [{"broker": "lse-sim", "label": "LSE Demo", "fills": [
        {"symbol": "EUR/USD", "side": "buy", "realized_pnl": None}, {"symbol": "EUR/USD", "side": "sell", "realized_pnl": 12.5}]}]}))
    assert [c["key"] for c in fills["columns"]] == ["account", "symbol", "side", "realized_pnl"]
    assert fills["rows"][0]["account"] == "LSE Demo" and fills["columns"][3]["label"] == "Realized P&L"
    empty = pins.table(json.dumps({"accounts": [{"broker": "lse-sim", "label": "LSE Demo", "account": {"balance": 1},
                                                 "positions": []}]}))
    assert empty["rows"] == [] and empty["empty"] == "No open positions now." and empty["columns"]
    # a list of records, and one record as field and value
    assert pins.table('[{"a": 1, "b": "x"}, {"a": 2, "c": true}]')["rows"][1] == {"a": 2, "b": None, "c": "Yes"}
    usage = pins.table('{"plan": "global:standard", "rows": {"per_day": -1, "used_today": 2450408}}')
    assert usage["rows"] == [{"Field": "Plan", "Value": "global:standard"}, {"Field": "Per day", "Value": -1},
                             {"Field": "Used today", "Value": 2450408}]


def test_words_are_words_and_a_sentence_with_commas_is_not_a_table():
    said = "economic calendar (US), 2026-12-13 to 2026-12-13: no rows. No event is stored for this selection."
    t = pins.table(said)
    assert t["columns"] == [] and t["words"] == said
    header_only = pins.table("calendar (US): 0 rows.\ntime_utc,event,actual")
    assert [c["key"] for c in header_only["columns"]] == ["time_utc", "event", "actual"] and header_only["rows"] == []


# ── which questions ──────────────────────────────────────────────────────────────────────────────────────────────

def test_a_question_is_kept_as_the_tool_was_called_whatever_the_models_habit():
    assert pins.question("lse_data", AAPL) == ("lse_data", AAPL)
    flat = {"tool": "get_candles", **AAPL["args"]}                                     # parameters beside `tool`
    assert pins.question("lse_data", flat) == ("lse_data", AAPL)
    assert pins.question("lse_data.get_candles", AAPL["args"]) == ("lse_data", AAPL)
    assert pins.question("get_bond_yields", {"symbol": "US10Y"}) == ("lse_data", {"tool": "get_bond_yields",
                                                                                 "args": {"symbol": "US10Y"}})
    assert pins.question("get_candles", AAPL["args"]) == ("lse_data", AAPL)            # the data server's, by its words
    # the Terminal's own get_candles keeps the instrument on screen when it was asked without one
    assert pins.question("get_candles", {}, {"provider": "lse", "symbol": "EUR/USD", "timeframe": "4h"}) == (
        "get_candles", {"provider": "lse", "symbol": "EUR/USD", "timeframe": "4h"})
    assert pins.question("get_positions", '{"into": "x"}') == ("get_positions", {})


@pytest.mark.parametrize("tool, args, words", [
    ("lse_data", {"tool": "help"}, "list of the data server's tools"),
    ("lse_data", {"tool": "get_nothing"}, "no tool 'get_nothing'"),
    ("run_python", {"code": "1"}, "only reads"),
    ("get_candles", {"provider": "oanda", "symbol": "EUR_USD"}, "A broker's prices stay with the chart"),
    ("my_tools", {"tool": "save", "args": {}}, "not list, help, save or delete"),
    ("my_tools", {"tool": "nope"}, "no saved tool 'nope'"),
])
def test_a_question_that_cannot_be_pinned_is_refused_in_a_sentence(tool, args, words):
    with pytest.raises(HTTPException) as refused:
        pins.question(tool, args)
    assert refused.value.status_code == 400 and words in refused.value.detail


class Throwaway:
    """A provider of saved tools for these tests: one that reads, one that acts."""

    def listing(self):
        return [{"name": "gap_scan", "line": "The day's gaps", "params": "symbols"},
                {"name": "send_alert", "line": "Sends an alert", "params": "text*", "acts": True}]

    def help(self, name):
        return name

    def call(self, name, args, call):
        return [{"symbol": "AAPL", "gap": 3.2}, {"symbol": "NVDA", "gap": -1.25}]


def test_a_saved_tool_is_pinned_when_it_only_reads():
    my_tools.register_provider("", Throwaway())
    assert pins.question("gap_scan", {"symbols": "AAPL"}) == ("my_tools", {"tool": "gap_scan", "args": {"symbols": "AAPL"}})
    with pytest.raises(HTTPException) as acts:
        pins.question("my_tools", {"tool": "send_alert", "args": {"text": "hi"}})
    assert "changes something when it runs, so it is not pinned" in acts.value.detail


# ── dates that move forward ──────────────────────────────────────────────────────────────────────────────────────

def test_a_question_up_to_today_moves_forward_with_the_calendar_and_one_about_the_past_does_not():
    today = date(2026, 12, 10)
    assert pins.rolling(AAPL, today) == "2026-12-10"
    assert pins.rolling({"tool": "get_candles", "args": {"start": "2020-03-01", "end": "2020-03-31"}}, today) is None
    assert pins.rolling({"tool": "get_usage", "args": {}}, today) is None
    moved = pins.rolled(AAPL, "2026-12-10", date(2026, 12, 13))
    assert moved["args"]["start"] == "2026-11-28" and moved["args"]["end"] == "2026-12-13"
    assert moved["args"]["symbol"] == "AAPL" and AAPL["args"]["end"] == "2026-12-10"      # the kept question stays
    assert pins.rolled({"from": "2026-12-10T08:00:00Z"}, "2026-12-10", date(2026, 12, 11)) == {"from": "2026-12-11T08:00:00Z"}
    assert pins.rolled(AAPL, None) is AAPL


# ── asking again ─────────────────────────────────────────────────────────────────────────────────────────────────

def test_an_answer_is_shared_while_it_is_young_and_a_failed_refresh_keeps_the_last_good_rows():
    ctx = Ctx({"get_candles": CANDLES})
    first = pins.ask(ctx, "lse_data", AAPL, max_age=60)
    again = pins.ask(ctx, "lse_data", AAPL, max_age=60)
    assert len(ctx.asked) == 1 and again["rows"] == first["rows"] and again["at"] == first["at"]
    ctx.answers["get_candles"] = lambda args: (_ for _ in ()).throw(HTTPException(
        401, "LSE Data needs the person's LSE key, and this Terminal has none saved. They add it under Connections, "
             "LSE Data (a free key works). Tell them that."))
    kept = pins.ask(ctx, "lse_data", AAPL, max_age=0)
    assert kept["rows"] == first["rows"] and kept["at"] == first["at"]
    assert kept["failed"] == ("LSE Data needs your LSE key, and this Terminal has none saved. Add it under "
                              "Connections, LSE Data (a free key works).")            # said to the person
    with pytest.raises(HTTPException) as never:
        pins.ask(ctx, "lse_data", {"tool": "get_candles", "args": {"symbol": "MSFT"}}, max_age=0)
    assert never.value.status_code == 401 and "Tell them" not in never.value.detail
    ctx.answers["get_candles"] = lambda args: 1 / 0                                     # the dispatcher's own fault
    assert pins.ask(ctx, "lse_data", AAPL)["failed"] == "The Terminal could not ask lse_data again just now."


def test_the_question_is_asked_with_todays_dates(monkeypatch):
    class Day(date):
        @classmethod
        def today(cls):
            return date(2026, 12, 13)
    monkeypatch.setattr(pins, "rolled", lambda args, since, today=None, real=pins.rolled: real(args, since, Day.today()))
    ctx = Ctx({"get_candles": CANDLES})
    pins.ask(ctx, "lse_data", AAPL, since="2026-12-10")
    assert ctx.asked[0][1]["args"]["start"] == "2026-11-28" and ctx.asked[0][1]["args"]["end"] == "2026-12-13"


# ── the board and the routes ─────────────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def engine(monkeypatch):
    def answer(args, key):
        name = args.get("tool")
        if name == "get_candles":
            return CANDLES
        if name == "get_economic_calendar":
            return CALENDAR
        if name == "get_company":
            return "no company of that symbol."
        raise HTTPException(400, f"{name}: no")
    monkeypatch.setattr(lse_mcp, "call", answer)
    client = TestClient(create_app(), base_url="http://127.0.0.1:7787")
    client.headers["Origin"] = "http://127.0.0.1:7787"
    return client


def board():
    return workspace.get("dashboards")


def test_a_pin_from_the_chat_is_a_widget_of_the_board_that_keeps_the_question_and_never_the_rows(engine):
    shaped = engine.post("/api/pins/run", json={"tool": "lse_data", "args": AAPL, "max_age": 60}).json()
    # what a pin asks, in words a person reads (never a call's name)
    assert shaped["title"] == "AAPL daily candles" and shaped["what"] == "AAPL daily candles, from LSE Data"
    assert shaped["count"] == 3 and shaped["chart"] and shaped["rolls"] in (True, False)
    made = engine.post("/api/pins", json={"tool": "lse_data", "args": AAPL, "title": "  AAPL   closes ", "every": 300,
                                          "view": "chart"}).json()
    assert made["title"] == "AAPL closes" and made["board_name"] == "My dashboard" and not made["already"]
    doc = board()
    widget = doc["boards"][0]["widgets"][0]
    assert doc["current"] == doc["boards"][0]["id"] == made["board"]
    assert {k: widget[k] for k in ("id", "title", "code", "w", "h", "every")} == {
        "id": made["id"], "title": "AAPL closes", "code": "", "w": 6, "h": 6, "every": 300}
    assert widget["pin"]["tool"] == "lse_data" and widget["pin"]["args"] == AAPL and widget["pin"]["view"] == "chart"
    assert "345.7012" not in json.dumps(doc)                                           # the rows are never stored
    # the same question again: already there, nothing added
    again = engine.post("/api/pins", json={"tool": "lse_data", "args": AAPL, "title": "Other"}).json()
    assert again["already"] and again["id"] == made["id"] and len(board()["boards"][0]["widgets"]) == 1
    # a board named that is not there is made; a refresh not offered is refused in words
    other = engine.post("/api/pins", json={"tool": "lse_data", "args": {"tool": "get_economic_calendar", "args": {}},
                                           "title": "Releases", "board": "Macro", "view": "chart"}).json()
    assert other["board_name"] == "Macro" and other["view"] == "table"                  # a calendar has no line to draw
    wrong = engine.post("/api/pins", json={"tool": "lse_data", "args": AAPL, "title": "x", "every": 7})
    assert wrong.status_code == 400 and "refresh is one of" in wrong.json()["detail"]
    words = engine.post("/api/pins", json={"tool": "lse_data", "args": {"tool": "get_company", "args": {"symbol": "X"}},
                                           "title": "x"})
    assert words.status_code == 400 and "words, not a table" in words.json()["detail"]
    listed = engine.get("/api/pins").json()
    assert [b["name"] for b in listed["boards"]] == ["My dashboard", "Macro"] and listed["boards"][0]["current"]
    assert [(p["title"], p["board_name"], p["every"]) for p in listed["pins"]] == [("AAPL closes", "My dashboard", 300),
                                                                                 ("Releases", "Macro", 0)]


def test_a_pin_keeps_what_a_window_saved_meanwhile_and_the_routes_are_the_windows_own(engine):
    doc = {"version": 1, "current": "b1", "boards": [{"id": "b1", "name": "Mine", "widgets": [
        {"id": "w1", "title": "Price", "code": "ui.text(1)", "w": 4, "h": 6, "every": 60}]}]}
    assert engine.put("/api/workspace/dashboards", json=doc).status_code == 200
    engine.post("/api/pins", json={"tool": "lse_data", "args": AAPL, "title": "AAPL"})
    widgets = board()["boards"][0]["widgets"]
    assert [w["title"] for w in widgets] == ["Price", "AAPL"] and widgets[0]["code"] == "ui.text(1)"
    stranger = TestClient(engine.app, base_url="http://127.0.0.1:7787")
    stranger.headers["Origin"] = "http://evil.example"
    assert stranger.post("/api/pins", json={"tool": "lse_data", "args": AAPL, "title": "x"}).status_code == 403
    assert engine.post("/api/pins/run", content=b'{"tool": "lse_data"}').status_code == 415     # a JSON body, declared


MOVE = '''"""The close now and five sessions ago.

symbol: the share
"""


def run(symbol: str = "{default}", days: int = 5):
    return [{{"symbol": symbol, "days": days, "close": 348.9}}]
'''


def test_a_pin_keeps_the_values_it_was_made_with_its_tools_defaults_included(engine, tmp_path):
    """a pin of a saved tool run on its defaults kept no values, so it showed NVDA once the tool's
    default was edited from AAPL. Now it keeps what the answer was asked with; a pin made before keeps working."""
    from lse_terminal.engine import user_tools
    my_tools.register_provider("", user_tools.PROVIDER)          # the saved tools (another test's fixture may have left none)
    tools = tmp_path / "workspace" / "tools"
    tools.mkdir(parents=True, exist_ok=True)
    (tools / "five_day_move.py").write_text(MOVE.format(default="AAPL"))
    made = engine.post("/api/pins", json={"tool": "my_tools", "args": {"tool": "five_day_move", "args": {}},
                                          "title": "five_day_move"}).json()
    widget = board()["boards"][0]["widgets"][0]
    assert widget["id"] == made["id"]
    assert widget["pin"]["args"] == {"tool": "five_day_move", "args": {"symbol": "AAPL", "days": 5}}
    given = engine.post("/api/pins", json={"tool": "five_day_move", "args": {"days": 3}, "title": "x"}).json()
    assert board()["boards"][0]["widgets"][1]["pin"]["args"]["args"] == {"symbol": "AAPL", "days": 3}
    assert not given["already"]
    # the same question asked again, with or without its defaults written out: already there
    assert engine.post("/api/pins", json={"tool": "five_day_move", "args": {"symbol": "AAPL"}, "title": "y"}).json()["already"]
    (tools / "five_day_move.py").write_text(MOVE.format(default="NVDA"))           # the default edited in WORKSPACE
    pins._answers.clear()
    pins._good.clear()
    still = engine.post("/api/pins/run", json={"tool": widget["pin"]["tool"], "args": widget["pin"]["args"]}).json()
    assert still["count"] == 1 and "AAPL" in json.dumps(still) and "NVDA" not in json.dumps(still)
    # a pin already on a board without values (made before) keeps working, on the tool's defaults of the day
    old = engine.post("/api/pins/run", json={"tool": "my_tools", "args": {"tool": "five_day_move", "args": {}}}).json()
    assert old["count"] == 1 and "NVDA" in json.dumps(old)


# ── for the assistant ────────────────────────────────────────────────────────────────────────────────────────────

def door(client, called, **args):
    reply = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                      "params": {"name": called, "arguments": args}}).json()["result"]
    return reply.get("isError", False), reply["content"][0]["text"]


def test_the_assistant_pins_and_reads_the_boards_through_the_terminal_tool(engine):
    wrong, said = door(engine, "terminal", action="dashboard")
    assert not wrong and said.startswith("The dashboard has no widgets yet.")
    wrong, said = door(engine, "terminal", action="pin", args={"title": "Apple, 30 closes", "tool": "lse_data",
                                                                "tool_args": AAPL, "view": "chart", "refresh": "1h"})
    made = json.loads(said)
    assert not wrong and made["pinned"] == "Apple, 30 closes" and made["view"] == "chart" and made["refresh"] == "every hour"
    assert made["board"] == "My dashboard" and "refreshes itself with no model and no credits" in made["say"]
    widget = board()["boards"][0]["widgets"][0]
    assert widget["every"] == 3600 and widget["pin"]["args"] == AAPL
    wrong, said = door(engine, "terminal", action="dashboard")
    assert "Board 'My dashboard' (on screen): 1 widget\n- 'Apple, 30 closes': a pinned answer of LSE Data get_candles " \
           "· AAPL, as a chart, refreshing every hour" in said
    wrong, said = door(engine, "terminal", action="pin", args={"title": "x", "tool": "run_python", "tool_args": {}})
    assert wrong and "run_python is not a tool whose answer can be pinned" in said
    wrong, said = door(engine, "terminal", action="pin", args={"title": "x"})
    assert wrong and "pin needs tool. Its parameters:" in said
    wrong, said = door(engine, "terminal", action="pin", args={"title": "Calendar", "tool": "get_economic_calendar"})
    assert not wrong and json.loads(said)["pinned"] == "Calendar"                      # a tool asked with nothing


def test_pin_asks_the_person_first_and_a_no_pins_nothing(monkeypatch):
    asked = []

    def consent(call, detail, preview=""):
        asked.append((call.door, detail))
        if detail.startswith("Pin “No"):
            raise HTTPException(403, "The person declined this in the chat, so it was not done.")
    ctx = Ctx({"get_candles": CANDLES})
    made = terminal_actions.Engine(config_dir=lambda: Path("."), workspace=lambda: Path("."), push=ctx.push,
                                   dispatch=lambda name, args, url, token: ctx.dispatch(name, args), consent=consent,
                                   engine_url=lambda: "http://x")
    said = terminal_actions.call({"action": "pin", "args": {"title": "AAPL", "tool": "lse_data", "tool_args": AAPL,
                                                             "board": "Macro"}}, made.call(tool="terminal", door="hosted"))
    assert asked == [("hosted", "Pin “AAPL” to the board Macro · AAPL daily candles, from LSE Data")]
    assert json.loads(said)["board"] == "Macro"
    assert [e["type"] for e in ctx.pushed] == ["workspace_section", "pin_added"]
    with pytest.raises(HTTPException) as no:
        terminal_actions.call({"action": "pin", "args": {"title": "No thanks", "tool": "lse_data", "tool_args": AAPL,
                                                         "board": "Other"}}, made.call(tool="terminal", door="hosted"))
    assert no.value.status_code == 403 and [b["name"] for b in board()["boards"]] == ["Macro"]
    # a read never asks; open=true shows the board in the window last used
    assert terminal_actions.call({"action": "dashboard", "args": {"open": True, "board": "macro"}},
                                 made.call(tool="terminal", door="hosted")).endswith("open on the person's screen now.")
    assert len(asked) == 2 and ctx.pushed[-1] == {"type": "pins_open", "board": board()["boards"][0]["id"]}


def test_the_terminal_tool_with_its_pin_and_dashboard_stays_inside_what_a_hosted_turn_takes():
    tool = terminal_actions.menu_tool()
    assert tool is not None and len(json.dumps(tool)) <= terminal_actions.MOST_TOOL_JSON < 8000
    assert "- pin(title*, tool*, tool_args, view=table|chart, refresh=open|1m|5m|1h, board, column): " in tool["description"]
    assert "(asks the person first)" in tool["description"].split("\n- pin(")[1].split("\n")[0]
    assert "- dashboard(open, board): " in tool["description"]
    declared = models.client_specs()
    assert "terminal" in [t["name"] for t in declared] and len(declared) <= 8
    assert all(len(json.dumps(t)) < 8000 for t in declared)


def test_a_watchlist_keeps_each_price_its_own_places_and_a_whole_number_takes_the_columns():
    # A mixed watchlist showed EUR/USD as 1.09 (the column rounded to its commonest places), and a correlation column
    # of 1.0, 0.49, 0.0 as 1, 0, 0 (the whole numbers voted for no places). Seen 2026-12-10.
    watch = pins.table(json.dumps([{"symbol": "EUR/USD", "last": 1.08808, "change_pct": -0.11},
                                   {"symbol": "GBP/USD", "last": 1.30437, "change_pct": -0.14},
                                   {"symbol": "AAPL", "last": 348.52, "change_pct": -1.27},
                                   {"symbol": "NVDA", "last": 131.83, "change_pct": 1.41},
                                   {"symbol": "QQQ", "last": 644.88, "change_pct": -0.35}]))
    last = next(c for c in watch["columns"] if c["key"] == "last")
    assert last["decimals"] == 2 and last["mixed"] is True
    change = next(c for c in watch["columns"] if c["key"] == "change_pct")
    assert "mixed" not in change and change["label"] == "Change %"                           # one size: lined up
    table = pins.table(json.dumps([{"symbol": "AAPL", "AAPL": 1.0, "MSFT": 0.49}, {"symbol": "MSFT", "AAPL": 0.49, "MSFT": 1.0},
                                   {"symbol": "NVDA", "AAPL": 0.0, "MSFT": 0.14}]))
    assert [c["decimals"] for c in table["columns"] if c["kind"] == "number"] == [2, 2]
    assert not any(c.get("mixed") for c in table["columns"])
    stocks = pins.table(json.dumps([{"s": "AAPL", "last": 348.52}, {"s": "NVDA", "last": 131.83}, {"s": "F", "last": 9.87}]))
    assert "mixed" not in next(c for c in stocks["columns"] if c["key"] == "last")           # all quoted alike: lined up


def test_a_pin_is_said_in_words_to_the_person_and_by_its_call_to_an_assistant():
    # a saved tool's pin is titled by the tool's name in words, and said "from your tool …" to the
    # person; an assistant still reads the call by its names (the board's description it is given)
    assert pins.suggest("my_tools", {"tool": "close_move", "args": {"symbol": "AAPL"}}) == "Close move · AAPL"
    assert pins.what({"tool": "my_tools", "args": {"tool": "close_move", "args": {"symbol": "AAPL"}}}) == \
        "Close move · AAPL, from your tool close_move"
    assert pins.what({"tool": "lse_data", "args": {"tool": "get_bond_yields", "args": {"country": "US"}}}) == \
        "US yield, from LSE Data"
    assert pins.asked({"tool": "lse_data", "args": {"tool": "get_candles", "args": {"symbol": "AAPL"}}}) == \
        "LSE Data get_candles · AAPL"


def test_a_pinned_table_keeps_the_tools_own_column_order():
    # USE 35: a watchlist tool answering symbol, date, last, change_pct was pinned Date first
    t = pins.shape(["symbol", "date", "last", "change_pct"],
                   [{"symbol": "AAPL", "date": "2026-12-09", "last": 348.9, "change_pct": -0.63},
                    {"symbol": "EUR/USD", "date": "2026-12-09", "last": 1.0871, "change_pct": 0.1}])
    assert [c["key"] for c in t["columns"]] == ["symbol", "date", "last", "change_pct"]
