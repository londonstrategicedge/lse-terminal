"""An LSE-credit model acts on this computer: the Terminal declares its own tools with a managed turn, runs the one
the model calls and posts what it answered into the turn that waits for it."""
import asyncio
import json

from fastapi import HTTPException
from fastapi.testclient import TestClient
import httpx

from lse_terminal.engine import model_connections as models
from lse_terminal.engine.server import create_app

ENDPOINT = "https://api.londonstrategicedge.com/chatbot-api/terminal"
HEADERS = {"Authorization": "LSE-Key fixture"}


def frame(**event):
    return ("data: " + json.dumps(event) + "\n\n").encode()


def service(calls, posted, *, split=False):
    """A stand-in for the hosted assistant: it hands the calls down the stream and holds the turn open for each answer."""
    async def upstream(request):
        if request.url.path.endswith("/tool-result"):
            body = json.loads(request.content)
            posted.append((request.headers.get("authorization"), body))
            answers[body["id"]].set()
            return httpx.Response(200, json={"ok": True})
        assert request.url.path.endswith("/chat")

        async def stream():
            yield frame(type="round", n=1)
            for call in calls:
                answers[call["id"]] = asyncio.Event()
                whole = frame(type="tool", **call) + b": working\n\n" + frame(type="client_tool", **call)
                if split:       # a frame may arrive in pieces
                    yield whole[:37]
                    yield whole[37:]
                else:
                    yield whole
                await asyncio.wait_for(answers[call["id"]].wait(), 5)
                yield frame(type="tool_result", id=call["id"], name=call["name"], ok=True)
            yield frame(type="text", text="Saved.")
            yield frame(type="done", model="deepseek-v4.1-flash-1017")
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=Stream(stream()))
    answers = {}
    return upstream


class Stream(httpx.AsyncByteStream):
    def __init__(self, source):
        self.source = source

    async def __aiter__(self):
        async for piece in self.source:
            yield piece


def relay(monkeypatch, calls, execute, **more):
    posted = []
    upstream = service(calls, posted, **more)       # one service for the stream and for the answers posted to it
    monkeypatch.setattr(models, "client", lambda *_: httpx.AsyncClient(transport=httpx.MockTransport(upstream)))

    async def read():
        response = await models.stream_ide({"model": "x", "messages": []}, ENDPOINT, HEADERS, execute=execute)
        return b"".join([piece async for piece in response.body_iterator])
    return asyncio.run(read()), posted


def test_a_call_handed_down_the_stream_is_run_here_and_its_answer_posted_back(monkeypatch):
    ran = []

    def execute(name, args):
        ran.append((name, args))
        return json.dumps({"status": "done", "saved": {"rows": 1560}})
    call = {"id": "call_a", "name": "import_lse_data", "args": {"symbol": "EUR/USD"}}
    for split in (False, True):
        ran.clear()
        passed_on, posted = relay(monkeypatch, [call], execute, split=split)
        assert ran == [("import_lse_data", {"symbol": "EUR/USD"})]
        assert posted == [("LSE-Key fixture", {"id": "call_a", "ok": True, "result": {"status": "done", "saved": {"rows": 1560}}})]
        # The page is passed every byte of the stream, in order, the call's own frames among them.
        kinds = [json.loads(line[6:])["type"] for line in passed_on.decode().split("\n") if line.startswith("data: ")]
        assert kinds == ["round", "tool", "client_tool", "tool_result", "text", "done"]
        assert b": working\n\n" in passed_on


def test_a_tool_knows_which_call_it_is_run_for(monkeypatch):
    """What a download tells the page while it works is put on its own call's card: the tool reads the call's name."""
    seen = []

    def execute(name, args):
        seen.append((args["symbol"], models.CALL.get()))
        return "{}"
    calls = [{"id": "call_a", "name": "import_lse_data", "args": {"symbol": "EUR/USD"}},
             {"id": "call_b", "name": "import_lse_data", "args": {"symbol": "GBP/USD"}}]
    relay(monkeypatch, calls, execute)
    assert seen == [("EUR/USD", "call_a"), ("GBP/USD", "call_b")]
    assert models.CALL.get() == ""          # and no call is named outside one (a CLI agent's tool run names none)


def test_a_refusal_reaches_the_model_in_the_engines_own_words(monkeypatch):
    def refuses(name, args):
        raise HTTPException(400, "Name the instrument: no chart is open to take it from.")

    def breaks(name, args):
        raise RuntimeError("anything")
    call = {"id": "call_b", "name": "import_lse_data", "args": {}}
    _, posted = relay(monkeypatch, [call], refuses)
    assert posted[0][1] == {"id": "call_b", "ok": False, "error": "Name the instrument: no chart is open to take it from."}
    _, posted = relay(monkeypatch, [call], breaks)
    assert posted[0][1] == {"id": "call_b", "ok": False, "error": "The Terminal could not complete this tool call."}


def test_only_the_declared_tools_are_run_and_text_is_kept_as_text(monkeypatch):
    ran = []

    def execute(name, args):
        ran.append(name)
        return "ten datasets"
    calls = [{"id": "c1", "name": "run_python", "args": {"code": "print(1)"}}, {"id": "c2", "name": "list_datasets", "args": "not an object"}]
    _, posted = relay(monkeypatch, calls, execute)
    assert ran == ["list_datasets"]         # a tool the Terminal never declared is not run, whatever the stream asks
    assert posted[0][1] == {"id": "c1", "ok": False, "error": "This Terminal has no such tool."}
    assert posted[1][1] == {"id": "c2", "ok": True, "result": "ten datasets"}


# What a hosted turn declares: the Terminal's own tools, my_tools, and terminal while it has an action.
DECLARED = ["list_datasets", "import_lse_data", "lse_data", "list_skills", "read_skill", "save_skill", "my_tools"]


def declared_now():
    from lse_terminal.engine import terminal_actions
    return DECLARED + (["terminal"] if terminal_actions.actions() else [])


def test_the_declared_tools_are_the_engines_own_menu():
    declared = models.client_specs()
    assert [tool["name"] for tool in declared] == declared_now()
    assert all(tool["parameters"]["type"] == "object" and tool["description"].strip() for tool in declared)
    assert all(len(json.dumps(tool)) < 8000 for tool in declared)          # what the service takes for one tool
    assert len(declared) <= 8                                              # and how many it takes
    assert models.client_call(frame(type="client_tool", id="a", name="b", args={})[:-2]) == {"type": "client_tool", "id": "a", "name": "b", "args": {}}
    for other in (frame(type="tool", id="a", name="client_tool"), b": working", b'data: {"type":"client_tool"', frame(type="client_tool", id=1, name="b")):
        assert models.client_call(other.rstrip(b"\n")) is None
    # BYOK exposes the full local capability menu, not the hosted relay subset.
    names = [spec["function"]["name"] for spec in models.read_specs()]
    from lse_terminal.engine.approve_bridge import CAPABILITY_TOOLS
    assert set(models.PERSONAL_TOOLS) == {tool["name"] for tool in CAPABILITY_TOOLS}
    assert set(names) == set(models.PERSONAL_TOOLS)
    assert {"run_python", "write_workspace_file", "run_backtest", "run_walkforward",
            "run_montecarlo", "read_workspace_file", "list_workspace", "lse_data"} <= set(names)
    assert len(names) > len(models.CLIENT_TOOLS)


def test_a_managed_turn_declares_them_and_a_chart_turn_does_not(tmp_path, monkeypatch):
    from lse_terminal.engine import config
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path))
    monkeypatch.delenv("LSE_API_KEY", raising=False)
    monkeypatch.delenv("LSE_TERMINAL_KEY_ISSUER", raising=False)
    client = TestClient(create_app(), base_url="http://127.0.0.1:7787")
    client.headers["Origin"] = "http://127.0.0.1:7787"
    sent = []

    def upstream(request):
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"models": [{"id": "deepseek-v4.1-flash-1017"}]})
        sent.append(json.loads(request.content))
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, text='data: {"type":"done"}\n\n')
    monkeypatch.setattr(models, "client", lambda *_: httpx.AsyncClient(transport=httpx.MockTransport(upstream)))
    config.set_lse_api_key("test-personal-key-a")
    message = {"provider": "deepseek-v4.1-flash-1017", "messages": [{"role": "user", "content": "pull data"}]}
    assert client.post("/api/models/chat", json=message).status_code == 200
    assert client.post("/api/models/chat", json={**message, "task": "chart"}).status_code == 200
    assert [tool["name"] for tool in sent[0]["client_tools"]] == declared_now()
    assert "client_tools" not in sent[1]


def test_the_two_toolbox_tools_stay_inside_what_the_service_takes_whatever_is_registered():
    """my_tools and terminal carry a menu of what is registered: however much is, each stays under 8,000 characters
    as JSON and the turn declares at most eight tools. The menu is cut, never the turn."""
    from lse_terminal.engine import my_tools, terminal_actions, user_tools  # noqa: F401 (registers the keeper of into)

    class Many:
        def __init__(self, n):
            self.n = n

        def listing(self):
            return [{"name": f"tool_{i:03d}_" + "x" * 30, "line": "A long line of what it does, " * 12,
                     "params": {f"param_{k}": {"type": "string"} for k in range(9)}, "required": ["param_0"]}
                    for i in range(self.n)]

        def help(self, name):
            return name

        def call(self, name, args, call):
            return name
    before, kept = set(terminal_actions.actions()), my_tools.providers()
    try:
        for prefix, n in (("", 120), ("github.", 60), ("notion.", 60)):
            my_tools.register_provider(prefix, Many(n))
        for i in range(90):
            terminal_actions.register_action(f"zz_action_{i:02d}_" + "y" * 20, {
                "line": "An action with a very long description of what it does, " * 10,
                "params": {f"p{k}": {"type": "string", "enum": ["a", "b", "c"]} for k in range(10)}, "required": ["p0"], "acts": True},
                lambda args, call: "done")
        declared = models.client_specs()
        assert [tool["name"] for tool in declared] == DECLARED + ["terminal"] and len(declared) <= 8
        assert all(len(json.dumps(tool)) < 8000 for tool in declared)
        mine = next(tool for tool in declared if tool["name"] == "my_tools")
        assert "more: tool='list' names them all" in mine["description"] and "saved tools: tool_000_" in mine["description"]
        acts = next(tool for tool in declared if tool["name"] == "terminal")
        assert "more: action='help' lists them all" in acts["description"]
        assert "help" in acts["parameters"]["properties"]["action"]["enum"]
        # lse_data and my_tools take into (a table kept by name), and still fit
        assert all("into" in tool["parameters"]["properties"] for tool in declared if tool["name"] in ("lse_data", "my_tools"))
    finally:
        for prefix in ("", "github.", "notion."):
            my_tools.unregister_provider(prefix)
        for prefix, provider in kept.items():          # the saved tools' own provider is given back
            my_tools.register_provider(prefix, provider)
        for name in set(terminal_actions.actions()) - before:
            terminal_actions.unregister_action(name)
    assert [tool["name"] for tool in models.client_specs()] == declared_now()
