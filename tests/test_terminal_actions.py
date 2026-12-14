"""terminal: the Terminal's own actions behind one tool (engine/terminal_actions.py): the registry, the
menu every door offers (left out while nothing is registered), and how an acting call is asked of the person on each
door: the /mcp door's own client asked, a model on LSE credits answered by a card the page draws."""
import asyncio
import importlib
import json
import socket
import threading
import time
from pathlib import Path

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from lse_terminal.engine import model_connections as models
from lse_terminal.engine import terminal_actions
from lse_terminal.engine.approve_bridge import CAPABILITY_TOOLS
from lse_terminal.engine.server import create_app


@pytest.fixture(autouse=True)
def only_these_actions():
    # Each test starts with no action registered (the steps' modules register theirs at import: C's propose_order;
    # they are imported first, as create_app imports them) and leaves the registry as it found it.
    from lse_terminal.engine import order_proposals, packs, pins, user_tools  # noqa: F401
    with terminal_actions._lock:
        kept = dict(terminal_actions._actions)
        terminal_actions._actions.clear()
    yield
    with terminal_actions._lock:
        terminal_actions._actions.clear()
        terminal_actions._actions.update(kept)


@pytest.fixture
def engine(tmp_path, monkeypatch):
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path))
    monkeypatch.delenv("LSE_API_KEY", raising=False)
    client = TestClient(create_app(), base_url="http://127.0.0.1:7787")
    client.headers["Origin"] = "http://127.0.0.1:7787"
    return client


def door(client, called, **args):
    reply = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                      "params": {"name": called, "arguments": args}}).json()["result"]
    return reply.get("isError", False), reply["content"][0]["text"]


def menu(client):
    return {t["name"]: t for t in client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).json()["result"]["tools"]}


class Asked:
    """A stand-in for server.py: records what an action asked of the person, and answers as told."""
    def __init__(self, answer="allow"):
        self.answer, self.asked = answer, []

    def consent(self, call, detail, preview=""):
        self.asked.append((call.tool, call.door, detail, preview))
        if self.answer != "allow":
            raise HTTPException(403, "The person declined this in the chat, so it was not done.")

    def call(self, door="hosted"):
        made = terminal_actions.Engine(config_dir=lambda: Path("."), workspace=lambda: Path("."), push=lambda ev: 1,
                                       dispatch=lambda *a: "", consent=self.consent, engine_url=lambda: "http://x")
        return made.call(tool="terminal", door=door)


def stamp_spec(**more):
    return {"line": "Write a word into the stamp book.", "params": {"word": {"type": "string"}},
            "required": ["word"], **more}


def test_with_no_action_terminal_is_offered_on_no_door(engine):
    assert terminal_actions.menu_tool() is None and not terminal_actions.actions()
    assert "terminal" not in menu(engine) and "my_tools" in menu(engine)
    assert "terminal" not in [t["name"] for t in models.client_specs()]
    assert "terminal" not in [t["function"]["name"] for t in models.read_specs()]
    assert "terminal" not in [t["name"] for t in engine.get("/api/ai/tools").json()["tools"]]
    assert "terminal" in [t["name"] for t in CAPABILITY_TOOLS]          # the bridge's stand-in list keeps its place
    wrong, said = door(engine, "terminal", action="pin")
    assert wrong and "no action 'pin'" in said and "no actions yet" in said


def test_a_registered_action_is_on_every_door_with_its_line_and_parameters(engine):
    terminal_actions.register_action("stamp", stamp_spec(acts=True), lambda args, call: {"stamped": args["word"]})
    offered = menu(engine)["terminal"]
    assert "- stamp(word*): Write a word into the stamp book (asks the person first)" in offered["description"]
    assert offered["inputSchema"]["properties"]["action"]["enum"] == ["stamp", "help"]
    assert "terminal" in [t["name"] for t in models.client_specs()]
    assert "terminal" in [t["function"]["name"] for t in models.read_specs()]
    assert "terminal" in [t["name"] for t in engine.get("/api/ai/tools").json()["tools"]]
    # an outside program on /mcp asked the person in its own prompt: the engine does not ask again
    assert door(engine, "terminal", action="stamp", args={"word": "kestrel"}) == (False, '{"stamped": "kestrel"}')
    # a model's habit of putting the parameters beside the action, and of sending them as text
    assert door(engine, "terminal", action="stamp", word="heron") == (False, '{"stamped": "heron"}')
    assert door(engine, "terminal", action="stamp", args='{"word": "wren"}') == (False, '{"stamped": "wren"}')


def test_refusals_are_sentences_that_say_what_to_do(engine):
    terminal_actions.register_action("stamp", stamp_spec(), lambda args, call: "done")
    terminal_actions.register_action("broken", {"line": "Always fails."}, lambda args, call: 1 / 0)
    terminal_actions.register_action("refuses", {"line": "Says no."},
                                     lambda args, call: (_ for _ in ()).throw(HTTPException(409, "Open a chart first.")))
    assert door(engine, "terminal", action="stamp") == (True, "tool failed: stamp needs word. Its parameters: word*.")
    wrong, said = door(engine, "terminal", action="nothing")
    assert wrong and "Its actions: stamp, broken, refuses." in said
    assert door(engine, "terminal", action="broken") == (True, "tool failed: The Terminal could not complete broken.")
    assert door(engine, "terminal", action="refuses") == (True, "tool failed: Open a chart first.")
    assert door(engine, "terminal", action="help")[1].startswith("stamp(word*): Write a word into the stamp book.")
    help_one = json.loads(door(engine, "terminal", action="help", args={"action": "stamp"})[1])
    assert help_one["parameters"]["required"] == ["word"] and help_one["asks_the_person_first"] is False


def test_an_acting_action_asks_the_person_first_and_a_no_does_nothing():
    done = []
    terminal_actions.register_action("stamp", stamp_spec(acts=True, ask=lambda a: f"stamp the word {a['word']}"),
                                     lambda args, call: done.append(args["word"]) or "stamped")
    terminal_actions.register_action("look", {"line": "Reads only."}, lambda args, call: "read")
    yes, no = Asked("allow"), Asked("deny")
    assert terminal_actions.call({"action": "stamp", "args": {"word": "kestrel"}}, yes.call()) == "stamped"
    assert yes.asked == [("terminal", "hosted", "stamp the word kestrel", "")]
    with pytest.raises(HTTPException) as refused:
        terminal_actions.call({"action": "stamp", "args": {"word": "heron"}}, no.call())
    assert refused.value.status_code == 403 and done == ["kestrel"]
    # a read never asks
    reader = Asked()
    assert terminal_actions.call({"action": "look"}, reader.call()) == "read" and reader.asked == []


def test_names_and_specs_are_checked_when_registered():
    for name in ("Pin", "x", "help", "list", "two words", "9lives"):
        with pytest.raises(ValueError):
            terminal_actions.register_action(name, stamp_spec(), lambda a, c: "")
    with pytest.raises(ValueError):
        terminal_actions.register_action("pin", {"line": ""}, lambda a, c: "")
    with pytest.raises(ValueError):
        terminal_actions.register_action("pin", {"line": "Pins."}, "not callable")


def test_the_card_says_what_was_called_in_a_line():
    line = terminal_actions.card_line
    assert line("mcp__lse_terminal__terminal", {"action": "pin", "args": {"symbol": "AAPL"}}) == "pin · AAPL"
    assert line("terminal", '{"action": "stamp", "word": "kestrel"}') == "stamp · kestrel"    # its first short word
    assert line("terminal", {"action": "export", "args": {"everything": True, "note": "x" * 60}}) == "export"
    assert line("terminal", {"detail": "stamp the word kestrel"}) == "stamp the word kestrel"      # an approval's words
    assert line("my_tools", {"tool": "list"}) == "What there is"
    assert line("lse_terminal.my_tools", {"tool": "gap_scan", "args": {"symbol": "ESZ6", "days": 5}}) == "gap_scan · ESZ6"
    assert line("my_tools", "not json") == ""


def test_claude_lets_reads_through_and_asks_before_acts():
    """Claude's own prompt asks before every MCP tool at the Ask level. The Terminal's tools that only read are let
    through (F: lse_data, the skills, the data and the workspace read never prompt); my_tools and terminal are let
    through because the engine asks before an acting call of theirs; every other tool still asks, once."""
    from lse_terminal.engine import approve_bridge
    source = Path(__file__).resolve().parents[1].joinpath("lse_terminal/engine/server.py").read_text(encoding="utf-8")
    assert 'extra += ["--allowedTools", claude_allowed_tools()]' in source
    assert source.index('"--allowedTools"') < source.index('"--permission-prompt-tool"')
    names = [tool["name"] for tool in approve_bridge.CAPABILITY_TOOLS]
    reads, acts = set(approve_bridge.READS), set(approve_bridge.ACTS)
    assert reads.isdisjoint(acts) and reads | acts == set(names), "every Terminal tool is a read or an act"
    allowed = approve_bridge.claude_allowed_tools().split(",")
    for name in ("lse_data", "list_skills", "read_skill", "list_datasets", "get_candles", "read_guide", "my_tools",
                 "terminal"):
        assert "mcp__lse_terminal__" + name in allowed
    for name in ("save_skill", "write_workspace_file", "run_python", "run_backtest", "import_lse_data", "fetch_url",
                 "remember"):
        assert "mcp__lse_terminal__" + name not in allowed


# ── a model on LSE credits: the page draws the card, the click answers it ─────────────────────────────────────────

def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def frame(**event):
    return ("data: " + json.dumps(event) + "\n\n").encode()


class Stream(httpx.AsyncByteStream):
    def __init__(self, source):
        self.source = source

    async def __aiter__(self):
        async for piece in self.source:
            yield piece


@pytest.fixture
def live(tmp_path, monkeypatch):
    """The engine on a real loopback port (the event bus is a stream a test client cannot read), with a stand-in for
    the hosted assistant that hands down one call of terminal and waits for its answer."""
    import uvicorn
    from lse_terminal.engine import config
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path))
    monkeypatch.delenv("LSE_API_KEY", raising=False)
    monkeypatch.delenv("LSE_TERMINAL_KEY_ISSUER", raising=False)
    posted, answered = [], {}

    async def upstream(request):
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"models": [{"id": "deepseek-v4.1-flash-1017"}]})
        if request.url.path.endswith("/tool-result"):
            body = json.loads(request.content)
            posted.append(body)
            answered[body["id"]].set()
            return httpx.Response(200, json={"ok": True})
        call = {"id": "call_t", "name": "terminal", "args": {"action": "stamp", "args": {"word": "kestrel"}}}

        async def stream():
            answered[call["id"]] = asyncio.Event()
            yield frame(type="tool", **call) + frame(type="client_tool", **call)
            await asyncio.wait_for(answered[call["id"]].wait(), 20)
            yield frame(type="done", model="deepseek-v4.1-flash-1017")
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=Stream(stream()))
    monkeypatch.setattr(models, "client", lambda *_: httpx.AsyncClient(transport=httpx.MockTransport(upstream)))
    config.set_lse_api_key("test-personal-key-a")
    port = free_port()
    server = uvicorn.Server(uvicorn.Config(create_app(), host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}", posted
    server.should_exit = True
    thread.join(10)


def turn(base):
    message = {"provider": "deepseek-v4.1-flash-1017", "messages": [{"role": "user", "content": "Stamp kestrel."}]}
    with httpx.Client(timeout=40) as http:
        return http.post(base + "/api/models/chat", json=message, headers={"Origin": base}).text


def page(base, decision, seen):
    """An open Terminal window: it hears the question on the event bus and answers it as a click does."""
    with httpx.Client(timeout=30) as http, http.stream("GET", base + "/api/ui/events", headers={"Origin": base}) as events:
        for line in events.iter_lines():
            if line.startswith("data: "):
                ev = json.loads(line[6:])
                seen.append(ev)
                if ev["type"] == "permission":
                    reply = http.post(base + "/api/ai/approve-reply", json={"pid": ev["pid"], "decision": decision},
                                      headers={"Origin": base})
                    seen.append({"reply": reply.status_code, **reply.json()})
                elif ev["type"] == "permission_settled":
                    return


@pytest.mark.parametrize("decision", ["allow", "deny"])
def test_a_hosted_models_act_waits_for_the_persons_press_on_the_page(live, decision):
    base, posted = live
    done = []
    terminal_actions.register_action("stamp", stamp_spec(acts=True, ask=lambda a: f"stamp the word {a['word']}"),
                                     lambda args, call: done.append((args["word"], call.door, call.card)) or "stamped")
    seen = []
    window = threading.Thread(target=page, args=(base, decision, seen), daemon=True)
    window.start()
    time.sleep(0.5)                     # the window is listening before the turn begins
    turn(base)
    window.join(10)
    asked = next(ev for ev in seen if ev.get("type") == "permission")
    assert (asked["tool"], asked["detail"], asked["door"], asked["call"]) == ("terminal", "stamp the word kestrel", "hosted", "call_t")
    assert {"reply": 200, "ok": True, "decision": decision} in seen
    assert next(ev for ev in seen if ev.get("type") == "permission_settled")["decision"] == decision
    if decision == "allow":
        assert done == [("kestrel", "hosted", "call_t")] and posted == [{"id": "call_t", "ok": True, "result": "stamped"}]
    else:
        assert done == [] and posted[0]["ok"] is False and "declined" in posted[0]["error"]
    # a second answer to the same question is refused: it is no longer waiting
    with httpx.Client() as http:
        again = http.post(base + "/api/ai/approve-reply", json={"pid": asked["pid"], "decision": "allow"}, headers={"Origin": base})
    assert again.status_code == 404


def test_with_no_window_open_nothing_is_done_and_the_model_is_told(live):
    base, posted = live
    done = []
    terminal_actions.register_action("stamp", stamp_spec(acts=True), lambda args, call: done.append(1) or "stamped")
    turn(base)
    assert done == [] and posted == [{"id": "call_t", "ok": False,
                                      "error": "No LSE Terminal window is open to ask the person, so nothing was done."}]


def test_the_reply_route_is_the_terminals_own_window_only(engine):
    assert engine.post("/api/ai/approve-reply", json={"pid": "x", "decision": "allow"},
                       headers={"Origin": "http://127.0.0.1:9999"}).status_code == 403
    assert engine.post("/api/ai/approve-reply", content=b'{"pid": "x"}').status_code == 415
    assert engine.post("/api/ai/approve-reply", json={"pid": "nothing-waits", "decision": "allow"}).status_code == 404
