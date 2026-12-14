"""my_tools: what the person added to their Terminal, behind one tool every door offers (engine/my_tools.py): with nothing registered, a plain sentence of how a tool is made; providers with and without a prefix;
what asks the person first; the menu cut to fit; a personal model connection's door and its cards."""
import json
from pathlib import Path

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from lse_terminal.engine import model_connections as models
from lse_terminal.engine import my_tools, terminal_actions
from lse_terminal.engine import user_tools  # noqa: F401  registers at import, before "nothing registered" below
from lse_terminal.engine.server import create_app


@pytest.fixture(autouse=True)
def nothing_registered():
    kept, into = my_tools.providers(), my_tools._into
    for prefix in kept:
        my_tools.unregister_provider(prefix)
    my_tools.register_into(None)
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


def door(client, **args):
    reply = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                      "params": {"name": "my_tools", "arguments": args}}).json()["result"]
    return reply.get("isError", False), reply["content"][0]["text"]


class Saved:
    """A stand-in for saved tools: the provider with no prefix, which also keeps and removes."""
    how = "Ask for a tool in words and it is kept once the person allows it."

    def __init__(self):
        self.kept = {"gap_scan": "Lists the week's biggest gaps"}
        self.calls = []

    def listing(self):
        return [{"name": n, "line": line, "params": "symbol*, days"} for n, line in self.kept.items()]

    def help(self, name):
        return f"{name}: everything about it"

    def call(self, name, args, call):
        self.calls.append((name, args, call.door))
        return {"tool": name, "rows": [[1, 2], [3, 4]]}

    def save(self, args, call):
        self.kept[args["name"]] = args.get("line", "")
        return f"Kept {args['name']}."

    def delete(self, name, call):
        self.kept.pop(name)
        return f"Removed {name}."

    def ask(self, kind, name, args):
        return (f"{kind} the tool {name}", args.get("code", ""))


class TestProvider:
    """A local fixture exercising read and write approvals for prefixed tools."""
    def listing(self):
        return [{"name": "list_issues", "line": "The open issues of a repository",
                 "params": {"repo": {"type": "string"}}, "required": ["repo"]},
                {"name": "create_issue", "line": "Opens an issue", "params": "repo*, title*", "acts": True}]

    def help(self, name):
        return "github " + name

    def call(self, name, args, call):
        if name == "list_issues" and not args.get("repo"):
            raise HTTPException(400, "Name the repository, as owner/name.")
        return f"github did {name}"


class Asked:
    def __init__(self, answer="allow"):
        self.answer, self.asked = answer, []

    def consent(self, call, detail, preview=""):
        self.asked.append((detail, preview))
        if self.answer != "allow":
            raise HTTPException(403, "The person declined this in the chat, so it was not done.")

    def call(self):
        made = terminal_actions.Engine(config_dir=lambda: Path("."), workspace=lambda: Path("."), push=lambda ev: 1,
                                       dispatch=lambda *a: "", consent=self.consent, engine_url=lambda: "http://x")
        return made.call(tool="my_tools", door="hosted")


def test_with_nothing_registered_it_says_how_a_tool_is_made(engine):
    offered = {t["name"]: t for t in engine.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).json()["result"]["tools"]}
    assert "Nothing is saved yet" in offered["my_tools"]["description"]
    assert "into" not in offered["my_tools"]["inputSchema"]["properties"]          # registered by the saved tools provider
    assert door(engine, tool="list") == (False, my_tools.HOW)
    assert door(engine, tool="help") == (False, my_tools.HOW)
    wrong, said = door(engine, tool="gap_scan")
    assert wrong and said == "tool failed: There is no tool 'gap_scan'. " + my_tools.HOW
    wrong, said = door(engine, tool="save", args={"name": "x"})
    assert wrong and "Saving a tool is not available in this Terminal yet" in said
    assert "my_tools" in [t["name"] for t in models.client_specs()]
    assert "my_tools" in [t["function"]["name"] for t in models.read_specs()]


def test_saved_and_prefixed_tools_are_listed_and_called_by_name(engine):
    saved = Saved()
    my_tools.register_provider("", saved)
    my_tools.register_provider("github.", TestProvider())
    described = {t["name"]: t for t in models.client_specs()}["my_tools"]["description"]
    assert "- gap_scan(symbol*, days): Lists the week's biggest gaps" in described
    assert "- github.list_issues(repo*): The open issues of a repository" in described
    assert "- github.create_issue(repo*, title*): Opens an issue (asks the person first)" in described
    assert "tool='save' keeps a new tool" in described                    # a provider that keeps things is registered
    assert door(engine, tool="gap_scan", args={"symbol": "ESZ6"}) == (False, '{"tool": "gap_scan", "rows": [[1, 2], [3, 4]]}')
    assert saved.calls == [("gap_scan", {"symbol": "ESZ6"}, "mcp")]
    assert door(engine, tool="github.list_issues", args={"repo": "a/b"}) == (False, "github did list_issues")
    assert door(engine, tool="github.list_issues") == (True, "tool failed: Name the repository, as owner/name.")
    assert door(engine, tool="help", args={"tool": "github.create_issue"}) == (False, "github create_issue")
    wrong, said = door(engine, tool="github.close_everything")
    assert wrong and ("It may have been deleted or renamed; the tools here are gap_scan, github.list_issues and "
                      "github.create_issue.") in said
    assert door(engine, tool="list")[1].splitlines()[0] == "gap_scan(symbol*, days): Lists the week's biggest gaps"


def test_save_delete_and_an_acting_tool_ask_the_person_first_and_reads_do_not():
    saved = Saved()
    my_tools.register_provider("", saved)
    my_tools.register_provider("github.", TestProvider())
    yes = Asked()
    ctx = yes.call()
    assert my_tools.call({"tool": "gap_scan", "args": {"symbol": "ESZ6"}}, ctx).startswith('{"tool"')
    assert my_tools.call({"tool": "list"}, ctx) and my_tools.call({"tool": "help", "args": {"tool": "gap_scan"}}, ctx)
    assert yes.asked == []                                                # reading never asks
    assert my_tools.call({"tool": "save", "args": {"name": "week_review", "code": "print(1)"}}, ctx) == "Kept week_review."
    assert my_tools.call({"tool": "github.create_issue", "args": {"repo": "a/b", "title": "t"}}, ctx) == "github did create_issue"
    assert my_tools.call({"tool": "delete", "args": {"name": "week_review"}}, ctx) == "Removed week_review."
    assert yes.asked == [("save the tool week_review", "print(1)"), ("run · github.create_issue", ""),
                         ("delete the tool week_review", "")]
    no = Asked("deny")
    with pytest.raises(HTTPException) as refused:
        my_tools.call({"tool": "delete", "args": {"name": "gap_scan"}}, no.call())
    assert refused.value.status_code == 403 and "gap_scan" in saved.kept
    with pytest.raises(HTTPException) as refused:              # this provider has no delete method
        my_tools.call({"tool": "delete", "args": {"name": "github.list_issues"}}, yes.call())
    assert refused.value.status_code == 409


def test_a_broken_provider_never_takes_the_others_down():
    class Broken:
        def listing(self):
            raise RuntimeError("the provider failed")

        def help(self, name):
            return ""

        def call(self, name, args, call):
            return ""

    class Fails(Saved):
        def call(self, name, args, call):
            raise KeyError("a traceback nobody should read")
    my_tools.register_provider("", Fails())
    my_tools.register_provider("notion.", Broken())
    assert [e["name"] for e in my_tools.entries()] == ["gap_scan"]
    with pytest.raises(HTTPException) as failed:
        my_tools.call({"tool": "gap_scan"}, Asked().call())
    assert failed.value.detail == "The Terminal could not complete gap_scan."
    with pytest.raises(ValueError):
        my_tools.register_provider("Bad Prefix", Saved())
    with pytest.raises(ValueError):
        my_tools.register_provider("x.", object())


def test_into_waits_for_its_keeper_and_then_hands_it_the_answer():
    my_tools.register_provider("", Saved())
    ctx = Asked().call()
    said = my_tools.call({"tool": "gap_scan", "into": "gaps"}, ctx)
    assert said.endswith("[into is not available in this Terminal yet: the whole answer is above.]")
    kept = []
    my_tools.register_into(lambda answer, name, call: kept.append((name, json.loads(answer)["rows"])) or "Kept 2 rows as gaps.")
    assert "into" in my_tools.menu_tool()["inputSchema"]["properties"]
    assert my_tools.call({"tool": "gap_scan", "into": "gaps"}, ctx) == "Kept 2 rows as gaps." and kept == [("gaps", [[1, 2], [3, 4]])]


def test_the_menu_is_cut_to_fit_and_never_fails():
    class Many(Saved):
        def listing(self):
            return [{"name": f"t{i:03d}_" + "x" * 30, "line": "Does a long thing. " * 30, "params": "a*, b, c, d"} for i in range(400)]
    my_tools.register_provider("", Many())
    tool = my_tools.menu_tool()
    assert len(json.dumps(tool)) <= my_tools.MOST_TOOL_JSON
    assert "saved tools: t000_" in tool["description"] and "more: tool='list' names them all" in tool["description"]


def test_a_personal_model_connection_calls_it_through_its_own_door_and_its_card_carries_the_call(engine, monkeypatch):
    saved = Saved()
    my_tools.register_provider("", saved)
    replies = []

    def sse(*frames):
        return httpx.Response(200, text="".join("data: " + json.dumps(f) + "\n\n" for f in frames),
                              headers={"Content-Type": "text/event-stream"})

    def upstream(req):
        if req.method == "GET":
            return httpx.Response(200, json={"data": [{"id": "deepseek-chat"}]})
        body = json.loads(req.content)
        replies.append(body)
        if body.get("tools") and len([r for r in replies if r.get("tools")]) == 1:
            call = {"index": 0, "id": "call_m", "function": {"name": "my_tools", "arguments": json.dumps(
                {"tool": "gap_scan", "args": {"symbol": "ESZ6"}})}}
            return sse({"choices": [{"delta": {"tool_calls": [call]}, "finish_reason": "tool_calls"}]})
        return sse({"choices": [{"delta": {"content": "Two gaps."}, "finish_reason": "stop"}]})
    monkeypatch.setattr(models, "client", lambda *_: httpx.AsyncClient(transport=httpx.MockTransport(upstream)))
    ident = engine.post("/api/models/connections", json={"preset": "deepseek", "key": "fixture-key", "verify": True}).json()["id"]
    reply = engine.post("/api/models/chat", json={"provider": ident, "messages": [{"role": "user", "content": "Gaps?"}]})
    events = [json.loads(line[6:]) for line in reply.text.splitlines() if line.startswith("data: ")]
    assert [e["type"] for e in events] == ["tool", "tool_result", "text", "done"]
    assert events[0]["args"] == {"tool": "gap_scan", "args": {"symbol": "ESZ6"}}
    assert json.loads(events[1]["result"]) == {"tool": "gap_scan", "rows": [[1, 2], [3, 4]]}
    assert saved.calls == [("gap_scan", {"symbol": "ESZ6"}, "personal")]
    assert "my_tools" in [t["function"]["name"] for t in replies[-1]["tools"]]
