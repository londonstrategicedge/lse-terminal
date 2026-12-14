"""Saved tools and answers kept by name (engine/user_tools.py): a tool is read from its file without
running it; one that would not work is refused saying what to change, before the person is asked; saving shows the
whole code; every door lists, helps and runs it by name; the Tools tab's routes; a broken tool (an error, an endless
loop, a huge answer) answers in a sentence; a table is kept by name (into) for my_tools and lse_data and read back by
name; a running tool reaches the data server and other tools through `terminal`."""
import json
import socket
import threading
import time
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from lse_terminal.engine import lse_mcp, my_tools, terminal_actions, user_tools
from lse_terminal.engine import model_connections as models
from lse_terminal.engine.server import create_app

GOOD = '''"""Lists the week's movers, biggest first.

symbols: the tickers, separated by commas
limit: how many rows at most
"""
import pandas as pd


def run(symbols: str = "AAPL,MSFT", limit: int = 2, up: bool = False, floor: float = 1):
    rows = [{"symbol": s, "move": i * 1.5} for i, s in enumerate(symbols.split(","))]
    return pd.DataFrame(rows).head(limit)
'''
CSV = ("SPY (us_stocks) 1d candles, 2025-01-01 to 2026-12-01: 600 rows, split-adjusted, times UTC.\n"
       "time,open,high,low,close,volume\n"
       + "\n".join(f"2025-{1 + i // 28 % 12:02d}-{1 + i % 28:02d}05:00:00,{600 + i}.25,{601 + i}.5,{599 + i}.75,{600 + i}.5,"
                   f"{27000000 + i}" for i in range(600)))


@pytest.fixture(autouse=True)
def ours():
    kept, into = my_tools.providers(), my_tools._into
    my_tools.register_provider("", user_tools.PROVIDER)
    my_tools.register_into(user_tools._keeper)
    yield
    for prefix in my_tools.providers():
        my_tools.unregister_provider(prefix)
    for prefix, provider in kept.items():
        my_tools.register_provider(prefix, provider)
    my_tools.register_into(into)


@pytest.fixture
def engine(tmp_path, monkeypatch):
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path))
    monkeypatch.delenv("LSE_API_KEY", raising=False)
    client = TestClient(create_app(), base_url="http://127.0.0.1:7787")
    client.headers["Origin"] = "http://127.0.0.1:7787"
    return client


def door(client, name="my_tools", **args):
    reply = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                      "params": {"name": name, "arguments": args}}).json()["result"]
    return reply.get("isError", False), reply["content"][0]["text"]


def save(client, name, code, **more):
    return door(client, tool="save", args={"name": name, "code": code, **more})


def tools_folder(tmp_path) -> Path:
    return tmp_path / "workspace" / "tools"


def data_server(monkeypatch, answer=CSV):
    asked = []

    def post(body, key=None, timeout=None):
        if body["method"] == "tools/list":
            raise ValueError("the list is not asked for here")      # the snapshot stands in
        asked.append(((body.get("params") or {}).get("name"), (body.get("params") or {}).get("arguments")))
        return {"result": {"content": [{"type": "text", "text": answer}]}}
    monkeypatch.setattr(lse_mcp, "_post", post)
    monkeypatch.setenv("LSE_API_KEY", "fixture-key")
    lse_mcp._state.update(tools=None, read_at=0.0, tried_at=0.0, address="", reading=False)
    return asked


def test_a_tool_is_read_from_its_file_without_running_it():
    tool = user_tools.inspect(GOOD, "movers")
    assert tool["line"] == "Lists the week's movers, biggest first."
    assert [(p["name"], p["kind"], p["default"]) for p in tool["params"]] == [
        ("symbols", "str", "AAPL,MSFT"), ("limit", "int", 2), ("up", "bool", False), ("floor", "float", 1.0)]
    assert tool["params"][0]["about"] == "the tickers, separated by commas" and tool["params"][2]["about"] == ""
    assert user_tools.values(tool, {"limit": "3", "up": "yes", "floor": 2}) == {
        "symbols": "AAPL,MSFT", "limit": 3, "up": True, "floor": 2.0}
    template = user_tools.inspect(user_tools.TEMPLATE, "week_move")
    assert [p["name"] for p in template["params"]] == ["symbol", "market", "days"] and template["line"]


@pytest.mark.parametrize("code, said", [
    ("def run(:\n    pass\n", "does not compile on line 1: invalid syntax. Fix that line."),
    ('"""x"""\ndef run():\nreturn 1\n', "does not compile on line 3: expected an indented block after function "
                                         "definition on line 2. Fix that line."),
    ('"""x"""\ndef main(): return 1\n', "needs a function def run(...)"),
    ('"""x"""\ndef run(symbol): return symbol\n', "The parameter symbol needs a default"),
    ('"""x"""\ndef run(symbols=["A"]): return 1\n', "is list; a tool's parameters are text"),
    ('"""x"""\ndef run(*names): return 1\n', "no *args, **kwargs"),
    ('"""x"""\nasync def run(): return 1\n', "plain def, not async def"),
    ('"""x"""\ndef run(n: int = "five"): return n\n', "said to be int but its default is str"),
    ('"""x"""\ndef run(n=len("a")): return n\n', "must be written out"),
    ("x = 1\n" * 4000, "20,000 characters at most"),
])
def test_a_tool_that_would_not_work_is_refused_saying_what_to_change(engine, tmp_path, code, said):
    wrong, text = save(engine, "checker", code, description="Checks something for the person.")
    assert wrong and said in text, text
    assert not (tools_folder(tmp_path) / "checker.py").exists()


def test_a_name_and_a_line_are_needed(engine, tmp_path):
    assert "needs a name: a lower-case word" in save(engine, "list", GOOD)[1]
    assert "needs a name" in save(engine, "", GOOD)[1]
    assert "needs its code" in save(engine, "movers", "")[1]
    wrong, text = save(engine, "nameless", "def run(n=1):\n    return n\n")
    assert wrong and "needs one line of what it does" in text
    assert save(engine, "Week Move!", "def run(n=1):\n    return n\n", description="Doubles nothing at all.")[0] is False
    kept = (tools_folder(tmp_path) / "week_move.py").read_text()
    assert kept.startswith('"""Doubles nothing at all."""\n')                 # the line goes in as its docstring


def test_saving_asks_the_person_with_the_whole_code_and_a_tool_that_would_be_refused_asks_nothing(tmp_path, monkeypatch):
    asked = []

    def consent(call, detail, preview=""):
        asked.append((detail, preview))
    engine = terminal_actions.Engine(config_dir=lambda: tmp_path, workspace=lambda: tmp_path / "ws", push=lambda ev: 1,
                                     dispatch=lambda *a: "", consent=consent, engine_url=lambda: "http://x")
    monkeypatch.setattr(user_tools, "_engine", engine)
    long = GOOD + "\n" + "\n".join(f"# a note the person should read, line {i}" for i in range(80))
    assert len(long) > 3000
    said = my_tools.call({"tool": "save", "args": {"name": "movers", "code": long}}, engine.call(tool="my_tools", door="hosted"))
    assert said.startswith("Saved the tool movers (tools/movers.py): Lists the week's movers, biggest first. It runs")
    assert asked == [("Save the tool movers: Lists the week's movers, biggest first", long)]      # all of it
    with pytest.raises(HTTPException) as refused:
        my_tools.call({"tool": "save", "args": {"name": "broken", "code": "def run(x): pass"}},
                      engine.call(tool="my_tools", door="hosted"))
    assert refused.value.status_code == 400 and len(asked) == 1                   # nothing to ask about
    my_tools.call({"tool": "save", "args": {"name": "movers", "code": GOOD}}, engine.call(tool="my_tools", door="hosted"))
    assert asked[-1][0].startswith("Replace the tool movers")
    my_tools.call({"tool": "delete", "args": {"name": "movers"}}, engine.call(tool="my_tools", door="hosted"))
    assert asked[-1] == ("Delete the tool movers", "") and not (tmp_path / "ws" / "tools" / "movers.py").exists()


def test_saved_tools_are_listed_helped_and_run_by_name_on_every_door(engine, tmp_path):
    assert "No tool is saved yet" in door(engine, tool="list")[1]
    assert save(engine, "movers", GOOD)[0] is False
    described = {t["name"]: t for t in models.client_specs()}["my_tools"]["description"]
    assert "- movers(symbols='AAPL,MSFT', limit=2, up=False, floor=1.0): Lists the week's movers, biggest first" in described
    assert "def run(...) whose parameters are str, int, float or bool" in described          # how a tool is written
    assert "into" in {t["name"]: t for t in models.client_specs()}["my_tools"]["parameters"]["properties"]
    assert door(engine, tool="movers") == (False, "movers gave a table of 2 rows and 2 columns:\nsymbol,move\nAAPL,0.0\nMSFT,1.5")
    assert door(engine, tool="movers", args={"symbols": "A,B,C", "limit": "3"})[1].splitlines()[0] == \
        "movers gave a table of 3 rows and 2 columns:"
    wrong, text = door(engine, tool="movers", args={"days": 5})
    assert wrong and "movers has no parameter 'days'. Its parameters: symbols (text, 'AAPL,MSFT'), limit" in text
    wrong, text = door(engine, tool="movers", args={"up": "perhaps"})
    assert wrong and "up takes yes or no, such as up=true; it was given 'perhaps'." in text
    helped = door(engine, tool="help", args={"tool": "movers"})[1]
    assert "- symbols: text, 'AAPL,MSFT' when not given; the tickers, separated by commas" in helped
    assert "Its code is tools/movers.py" in helped


def test_the_tools_tab_lists_runs_makes_and_deletes(engine, tmp_path):
    save(engine, "movers", GOOD)
    listed = engine.get("/api/tools").json()["tools"]
    assert [(t["name"], t["line"], t["problem"], t["path"]) for t in listed] == [
        ("movers", "Lists the week's movers, biggest first.", "", "tools/movers.py")]
    reply = engine.post("/api/tools/run", json={"name": "movers", "args": {"limit": "1"}})
    assert reply.status_code == 200, reply.text
    ran = reply.json()
    assert (ran["kind"], ran["columns"], ran["rows"], ran["total"], ran["args"]["limit"]) == (
        "table", ["symbol", "move"], [["AAPL", "0.0"]], 1, 1)
    assert ran["ok"] and ran["seconds"] > 0 and "csv" not in ran
    made = engine.post("/api/tools/new", json={"name": "Week Move"}).json()
    assert made == {"ok": True, "name": "week_move", "path": "tools/week_move.py"}
    assert (tools_folder(tmp_path) / "week_move.py").read_text() == user_tools.TEMPLATE
    again = engine.post("/api/tools/new", json={"name": "week_move"})
    assert again.status_code == 409 and "already a tool called week_move" in again.json()["detail"]
    gone = engine.delete("/api/tools/movers").json()
    assert gone["content"] == GOOD and not (tools_folder(tmp_path) / "movers.py").exists()
    assert engine.delete("/api/tools/movers").status_code == 404
    assert engine.post("/api/tools/run", json={"name": "movers"}).json()["detail"].startswith("There is no saved tool 'movers'.")
    # a running tool reaches the Terminal over its own process's pipes: there is no route a program could call
    assert engine.post("/api/tools/helper", json={"ticket": "made-up", "op": "lse_data"}).status_code in (404, 405)


def test_a_saved_tool_can_return_rows_without_importing_pandas(engine):
    # The table writer imports pandas in a fresh tool process, also on Python 3.14.
    code = '"""List two symbols."""\n\ndef run():\n    return [{"symbol": "AAPL"}, {"symbol": "MSFT"}]\n'
    wrong, text = save(engine, "symbols", code)
    assert not wrong, text
    reply = engine.post("/api/tools/run", json={"name": "symbols"})
    assert reply.status_code == 200, reply.text
    ran = reply.json()
    assert (ran["kind"], ran["columns"], ran["rows"]) == ("table", ["symbol"], [["AAPL"], ["MSFT"]])


def test_a_broken_tool_says_why_in_a_sentence(engine, tmp_path, monkeypatch):
    folder = tools_folder(tmp_path)
    save(engine, "keyless", '"""Reads a column that is not there."""\n\n\ndef run(n: int = 1):\n    row = {"open": 1}\n'
                            '    return row["close"]\n')
    wrong, text = door(engine, tool="keyless")
    assert wrong and text == ("tool failed: keyless stopped with an error on line 6 of tools/keyless.py: KeyError: 'close'. "
                              "Mend the code, or ask the assistant to.")
    save(engine, "quitter", '"""Leaves early."""\n\n\ndef run():\n    raise SystemExit(3)\n')
    assert "it called sys.exit(3) instead of returning an answer" in door(engine, tool="quitter")[1]
    save(engine, "printer", '"""Prints its answer."""\n\n\ndef run():\n    print("forty-two")\n')
    assert door(engine, tool="printer") == (False, "forty-two")
    save(engine, "huge", '"""A very long table."""\nimport pandas as pd\n\n\ndef run(n: int = 200000):\n'
                         '    return pd.DataFrame({"i": range(n), "label": ["row %d" % i for i in range(n)]})\n')
    wrong, text = door(engine, tool="huge")
    assert not wrong and len(text) < lse_mcp.MOST_CHARS
    assert text.endswith("rows are shown. Call it again with into='a_name' to keep the whole table by name and be told its shape.]")
    assert "of 200,000 rows are shown" in text
    save(engine, "chatty", '"""A very long text."""\n\n\ndef run():\n    return "word " * 400000\n')
    assert "more characters are not shown.]" in door(engine, tool="chatty")[1]
    monkeypatch.setattr(user_tools, "SECONDS", 3)
    save(engine, "forever", '"""Never ends."""\n\n\ndef run():\n    while True:\n        pass\n')
    started = time.monotonic()
    wrong, text = door(engine, tool="forever")
    assert wrong and "forever did not finish within 3 seconds, so it was stopped." in text
    assert time.monotonic() - started < 15
    assert not any((tmp_path / "tool-runs").iterdir())                    # each run's folder is gone
    (folder / "by_hand.py").write_text("def run(symbol):\n    return symbol\n")
    listed = {t["name"]: t for t in engine.get("/api/tools").json()["tools"]}
    assert listed["by_hand"]["problem"].startswith("The parameter symbol needs a default")
    assert "by_hand(): Does not load: The parameter symbol needs a default" in door(engine, tool="list")[1]
    wrong, text = door(engine, tool="by_hand")
    assert wrong and "by_hand: The parameter symbol needs a default" in text


def test_a_table_is_kept_by_name_and_read_back_by_name(engine, tmp_path):
    save(engine, "movers", GOOD)
    said = door(engine, tool="movers", into="week_movers")[1]
    assert said.startswith("Kept as week_movers: 2 rows, 2 columns (symbol, move). It is in the person's library "
                           "(WORKSPACE, Kept answers/week_movers.csv)")
    assert 'pd.read_csv("week_movers") in run_python, terminal.table("week_movers") in a saved tool' in said
    entry = {d["symbol"]: d for d in engine.get("/api/data").json()}["week_movers"]
    assert (entry["kind"], entry["folder"], entry["rows"], entry["columns"], entry["source"], entry["kept_from"]) == (
        "archive", "Kept answers", 2, ["symbol", "move"], "kept-answer", "movers")
    rows = engine.get("/api/data/week_movers/rows").json()
    assert rows["ok"] and len(rows["rows"]) == 2
    read = json.loads(door(engine, "run_python", code="import pandas as pd\nprint(pd.read_csv('week_movers').shape)")[1])
    assert read["stdout"].strip() == "(2, 2)"
    door(engine, tool="movers", args={"limit": 1}, into="week_movers")              # the same name again: replaced
    assert {d["symbol"]: d for d in engine.get("/api/data").json()}["week_movers"]["rows"] == 1
    data = tmp_path / "data"
    manifest = json.loads((data / "manifest.json").read_text())
    manifest["EURUSD"] = {"symbol": "EURUSD", "name": "Euro", "kind": "ohlcv", "file": "EURUSD.csv", "source": "user-import"}
    (data / "manifest.json").write_text(json.dumps(manifest))
    wrong, text = door(engine, tool="movers", into="eurusd")
    assert wrong and "EURUSD is already a dataset in the person's library, so this table is not kept under that name" in text
    save(engine, "one_value", '"""A single figure."""\n\n\ndef run():\n    return {"close": 1.5}\n')
    said = door(engine, tool="one_value", into="figure")[1]
    assert said.startswith('{"close": 1.5}') and "This answer is not a table, so nothing was kept as figure" in said
    assert "figure" not in {d["symbol"] for d in engine.get("/api/data").json()}
    assert "into names a table" in door(engine, tool="movers", into="9 lives")[1]
    save(engine, "names", '"""The tickers alone."""\nimport pandas as pd\n\n\ndef run():\n'
                          '    return pd.DataFrame({"symbol": ["AAPL", "MSFT", "NVDA"]})\n')
    assert door(engine, tool="names", into="tickers")[1].startswith("Kept as tickers: 3 rows, 1 columns (symbol).")


def test_lse_data_keeps_a_whole_answer_the_model_would_get_cut(engine, tmp_path, monkeypatch):
    asked = data_server(monkeypatch)
    assert len(CSV) > lse_mcp.MOST_CHARS
    args = {"market": "us_stocks", "symbol": "SPY", "start": "2025-01-01", "end": "2026-12-01", "timeframe": "1d"}
    cut = door(engine, "lse_data", tool="get_candles", args=args)[1]
    assert "[Cut here:" in cut
    started = time.monotonic()
    said = door(engine, "lse_data", tool="get_candles", args=args, into="spy_year")[1]
    assert said.startswith("Kept as spy_year: 600 rows, 6 columns (time, open, high, low, close, volume).")
    assert "The source said: SPY (us_stocks) 1d candles, 2025-01-01 to 2026-12-01: 600 rows" in said
    assert len(said) < 1500 and time.monotonic() - started < 5
    kept = (tmp_path / "data" / "spy_year.csv").read_text().splitlines()
    assert len(kept) == 601 and kept[0] == "time,open,high,low,close,volume"
    door(engine, "lse_data", tool="get_candles", into="spy_again", **args)               # the parameters beside tool
    assert all("into" not in (sent or {}) for _, sent in asked) and asked[-1][1] == args
    schema = {t["name"]: t for t in models.client_specs()}["lse_data"]
    assert "into" in schema["parameters"]["properties"] and len(json.dumps(schema)) < 8000


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_a_running_tool_reaches_the_data_server_and_other_tools_through_terminal(tmp_path, monkeypatch):
    """On a live engine, as a tool runs: terminal.lse_data gives a DataFrame, terminal.tool another tool's answer,
    terminal.save_table and terminal.table a table kept by name, and a tool may not call itself."""
    import uvicorn
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path))
    data_server(monkeypatch)
    app = create_app()
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", access_log=False))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 20
    while not server.started and time.time() < deadline:
        time.sleep(0.05)
    try:
        import httpx
        base = f"http://127.0.0.1:{port}"

        def call(**args):
            reply = httpx.post(base + "/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
                "name": "my_tools", "arguments": args}}, headers={"Origin": base}, timeout=60).json()["result"]
            return reply.get("isError", False), reply["content"][0]["text"]
        call(tool="save", args={"name": "spy_last", "code": (
            '"""The last close of SPY."""\n\n\ndef run():\n'
            '    frame = terminal.lse_data("get_candles", market="us_stocks", symbol="SPY", start="2025-01-01", end="2026-12-01")\n'
            '    return {"rows": len(frame), "close": float(frame["close"].iloc[-1]), "said": frame.attrs["note"][:26]}\n')})
        assert call(tool="spy_last") == (False, '{"rows": 600, "close": 1199.5, "said": "SPY (us_stocks) 1d candles"}')
        call(tool="save", args={"name": "keeper", "code": (
            '"""Keeps the closes and reads them back."""\nimport pandas as pd\n\n\ndef run():\n'
            '    first = terminal.tool("spy_last")\n'
            '    terminal.save_table("closes", pd.DataFrame({"close": [first["close"], 2.0]}))\n'
            '    back = terminal.table("closes")\n'
            '    return {"from_tool": first["rows"], "kept": len(back)}\n')})
        assert call(tool="keeper") == (False, '{"from_tool": 600, "kept": 2}')
        call(tool="save", args={"name": "itself", "code": '"""Calls itself."""\n\n\ndef run():\n    return terminal.tool("itself")\n'})
        wrong, text = call(tool="itself")
        assert wrong and "itself stopped on line 5 of tools/itself.py: itself cannot call itself." in text
        call(tool="save", args={"name": "nothing", "code": '"""Reads a table that is not there."""\n\n\ndef run():\n'
                                                              '    return terminal.table("nowhere")\n'})
        assert "There is no kept answer called 'nowhere': it was cleared, or never kept." in call(tool="nothing")[1]
    finally:
        server.should_exit = True
        thread.join(15)
        app.state.broker_hub.shutdown()


def test_a_long_run_is_stopped_by_the_person_and_whoever_asked_is_told(engine, tmp_path):
    """the Tools tab's Stop ends its own run at once (its run id); a Stop by the tool's name ends a model's run too,
    and the model reads that the person stopped it."""
    save(engine, "forever", '"""Never ends."""\n\n\ndef run():\n    while True:\n        pass\n')
    got = {}

    def page():
        try:
            user_tools.run("forever", {}, run_id="r1")
        except HTTPException as said:
            got["page"] = (said.status_code, said.detail, time.monotonic())

    def model():
        got["model"] = door(engine, tool="forever")
    for job in (page, model):
        threading.Thread(target=job, daemon=True).start()
    time.sleep(2.5)
    asked = time.monotonic()
    assert engine.post("/api/tools/stop", json={"run": "r1"}).json() == {"ok": True, "stopped": 1}
    for _ in range(100):
        if "page" in got:
            break
        time.sleep(0.1)
    assert got["page"][:2] == (409, "forever was stopped by the person.") and got["page"][2] - asked < 5
    assert engine.post("/api/tools/stop", json={"name": "forever"}).json() == {"ok": True, "stopped": 1}
    for _ in range(100):
        if "model" in got:
            break
        time.sleep(0.1)
    assert got["model"] == (True, "tool failed: forever was stopped by the person.")
    assert not user_tools._live


def test_a_wait_for_the_plans_reads_a_minute_is_said_once_however_many_reads_waited(engine, tmp_path, monkeypatch):
    """six reads of one run that each wait out the same minute are one wait in its answer, said with the plan's
    reads a minute, while it waits (an event for the run's own line) and after (the answer and what a model reads)."""
    calls, pushed = [], []

    def post(body, key=None, timeout=None):
        if body["method"] == "tools/list":
            raise ValueError("the list is not asked for here")
        calls.append(1)
        if len(calls) <= 6:
            from fastapi import HTTPException as Refusal
            raise Refusal(429, "get_candles: Your plan allows 60 API calls a minute; try again in 1 s [429 "
                               "calls-exhausted] Retry after 1 s.")
        return {"result": {"content": [{"type": "text", "text": CSV}]}}
    monkeypatch.setattr(lse_mcp, "_post", post)
    monkeypatch.setenv("LSE_API_KEY", "fixture-key")
    lse_mcp._state.update(tools=None, read_at=0.0, tried_at=0.0, address="", reading=False)
    monkeypatch.setattr(user_tools._engine, "push", lambda ev: pushed.append(ev), raising=False)
    save(engine, "six", '"""Six reads at once."""\nfrom concurrent.futures import ThreadPoolExecutor\n\n\ndef run():\n'
                        '    def one(n):\n        return len(terminal.lse_data("get_candles", market="us_stocks", '
                        'symbol="SPY", start="2025-01-01", end="2026-12-01"))\n'
                        '    with ThreadPoolExecutor(6) as pool:\n        return {"rows": sum(pool.map(one, range(6)))}\n')
    ran = user_tools.run("six", {}, run_id="w1")
    assert ran["value"] == {"rows": 3600}
    assert ran["note"].startswith("Waited ") and ran["note"].endswith(" s: your plan reads 60 times a minute.")
    assert int(ran["note"].split()[1]) <= 3 < ran["seconds"] + 2
    assert any(ev.get("type") == "tool_waiting" and ev.get("run") == "w1" for ev in pushed)
    assert str(user_tools.said(ran)).endswith(f"[{ran['note']}]")



def test_a_tools_line_says_its_name_once_and_a_name_too_long_is_refused_with_its_limit(engine, tmp_path):
    """LOOK's finds: the Allow card read "Save the tool week_move: week_move: ..."; a name over 40 was cut silently."""
    tool = user_tools.inspect('"""range_check: the highest and lowest close of a stock."""\n\n\ndef run():\n    '
                              'return 1\n', "range_check")
    assert tool["line"] == "The highest and lowest close of a stock."
    long = "a_very_long_tool_name_that_keeps_going_far_beyond_forty"
    wrong, text = save(engine, long, GOOD)
    assert wrong and text == (f"tool failed: A tool's name may be 40 characters at most; {long!r} is {len(long)}. "
                              "Choose a shorter name, such as a_very_long_tool_name_that_keeps_going.")
    assert not tools_folder(tmp_path).exists() or not any(tools_folder(tmp_path).iterdir())
    made = engine.post("/api/tools/new", json={"name": long})
    assert made.status_code == 400 and made.json()["detail"].startswith("A tool's name may be 40 characters at most")


def test_workspace_tool_changes_refresh_open_run_forms(engine):
    import asyncio

    from starlette.requests import Request

    async def check():
        subscribe = next(r.endpoint for r in engine.app.routes if r.path == "/api/ui/events")
        req = Request({"type": "http", "method": "GET", "path": "/api/ui/events",
                       "scheme": "http", "headers": [], "server": ("127.0.0.1", 7787)})
        stream = (await subscribe(req)).body_iterator
        try:
            assert await anext(stream) == b": connected\n\n"
            for action, body in [
                ("write", {"path": "tools/first.py", "content": GOOD}),
                ("rename", {"path": "tools/first.py", "to": "tools/second.py"}),
                ("delete", {"path": "tools/second.py"}),
            ]:
                response = engine.post("/api/ws-files/" + action, json=body)
                assert response.status_code == 200, response.text
                event = await asyncio.wait_for(anext(stream), 3)
                assert json.loads(event.decode().removeprefix("data: "))["type"] == "tools_changed"
        finally:
            await stream.aclose()

    asyncio.run(check())
