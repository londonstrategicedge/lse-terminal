"""A ChatGPT turn through the engine's chat socket, with a stand-in `codex` first on PATH that records how it was started
and prints what `codex exec --json` prints. What Codex is told on its command line, on a first turn and on a resume: that
its reasoning is wanted, that the Terminal's own tools need no approval from it, and the thinking level only when the page
sent one. What may ride on that command line from a saved chat or a typed model: a name and an id, never an option. And
what the page is sent for a stretch of reasoning, a web search and a call of one of the Terminal's tools."""
import json
import os
import sys

import pytest
from fastapi.testclient import TestClient

from lse_terminal.engine.server import create_app

pytestmark = pytest.mark.skipif(os.name != "posix", reason="uses a fixture executable with a POSIX shebang")

ORIGIN = "http://127.0.0.1:7787"
THREAD = "019b2f6e-4c1d-7a52-9e0b-5d3a8c7f1e24"
REASONING_WANTED = 'model_reasoning_summary="detailed"'
OWN_TOOLS_APPROVED = 'mcp_servers.lse_terminal.default_tools_approval_mode="approve"'
THOUGHT = "**Reading the request**\n\nThe dollar's day is in the candles; the reason is in the news."
QUERY = "why did the dollar move today"
CANDLES = {"symbol": "EUR/USD", "timeframe": "1h"}
SAID = [
    {"type": "thread.started", "thread_id": THREAD},
    {"type": "turn.started"},
    {"type": "item.completed", "item": {"id": "item_0", "type": "reasoning", "text": THOUGHT}},
    {"type": "item.completed", "item": {"id": "item_1", "type": "reasoning", "text": "  \n"}},
    {"type": "item.completed", "item": {"id": "item_2", "type": "web_search", "query": "  " + QUERY + " "}},
    {"type": "item.completed", "item": {"id": "item_3", "type": "web_search", "query": ""}},
    {"type": "item.started", "item": {"id": "item_4", "type": "mcp_tool_call", "server": "lse_terminal",
                                      "tool": "get_candles", "arguments": CANDLES, "status": "in_progress"}},
    {"type": "item.completed", "item": {"id": "item_4", "type": "mcp_tool_call", "server": "lse_terminal",
                                        "tool": "get_candles", "arguments": CANDLES, "status": "completed",
                                        "result": {"content": [{"type": "text", "text": "240 candles"}]}}},
    {"type": "item.completed", "item": {"id": "item_5", "type": "mcp_tool_call", "server": "notes", "tool": "save",
                                        "arguments": {}, "status": "failed",
                                        "error": {"message": "MCP tool call requires approval"}}},
    {"type": "item.completed", "item": {"id": "item_6", "type": "agent_message", "text": "It fell on the jobs figure."}},
    {"type": "turn.completed", "usage": {"input_tokens": 1, "output_tokens": 1}},
]


class Chat:
    def __init__(self, client, record):
        self.client, self.record = client, record

    def open(self):
        return self.client.websocket_connect("ws://127.0.0.1:7787/api/ai/chat?agent=codex", headers={"Origin": ORIGIN})

    def started(self):
        """How the stand-in was started, once for each time it ran: the arguments after its own name."""
        return [json.loads(line) for line in self.record.read_text().splitlines()] if self.record.exists() else []

    def turn(self, ws, **sent):
        ws.send_json({"type": "user", "text": "What moved the dollar today?", **sent})
        events = []
        while not events or events[-1]["type"] != "turn_end":
            events.append(ws.receive_json())
        assert not [event for event in events if event["type"] == "error"], events
        return events, self.started()[-1]


@pytest.fixture
def chat(tmp_path, monkeypatch):
    record = tmp_path / "started.jsonl"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    stand_in = bin_dir / "codex"
    stand_in.write_text(f"""#!{sys.executable}
import json, sys
sys.stdin.read()
with open({str(record)!r}, "a") as seen:
    seen.write(json.dumps(sys.argv[1:]) + "\\n")
for line in json.loads({json.dumps(SAID)!r}):
    print(json.dumps(line), flush=True)
""")
    stand_in.chmod(0o700)
    for folder in ("home", "config"):
        (tmp_path / folder).mkdir()
    monkeypatch.setenv("HOME", str(tmp_path / "home"))        # the engine starts an agent CLI in the user's home
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("PATH", str(bin_dir) + os.pathsep + os.environ.get("PATH", ""))
    return Chat(TestClient(create_app(), base_url=ORIGIN), record)


def overrides(argv):
    return [argv[i + 1] for i, word in enumerate(argv[:-1]) if word == "-c"]


def levels(argv):
    return [value for value in overrides(argv) if value.startswith("model_reasoning_effort")]


@pytest.mark.parametrize("level,passed", [
    ("", []), ("high", ['model_reasoning_effort="high"']), ("ultra", ['model_reasoning_effort="ultra"']),
    ("High", []),
])
def test_codex_is_asked_for_its_reasoning_and_told_our_tools_are_approved_and_given_a_level_only_when_one_was_sent(
        chat, level, passed):
    with chat.open() as ws:
        first_events, first = chat.turn(ws, effort=level)
        _, second = chat.turn(ws, effort=level)
    assert first[:1] == ["exec"] and "resume" not in first
    assert second[:3] == ["exec", "resume", THREAD]            # the same chat goes on in Codex's own thread
    assert {"type": "meta", "model": "", "sid": THREAD} in first_events
    for argv in (first, second):
        assert "--json" in argv
        assert REASONING_WANTED in overrides(argv) and OWN_TOOLS_APPROVED in overrides(argv)
        assert levels(argv) == passed
        assert not [word for word in argv if "What moved the dollar" in word]      # the words go down stdin
    assert len(chat.started()) == 2




def test_a_reopened_chat_resumes_codexs_own_thread_with_the_same_orders(chat):
    with chat.open() as ws:
        ws.send_json({"type": "resume", "sid": THREAD})
        assert ws.receive_json() == {"type": "resumed", "sid": THREAD, "ok": True}
        _, argv = chat.turn(ws, effort="low", model="gpt-6.2-sol")
    assert argv[:5] == ["exec", "resume", THREAD, "-m", "gpt-6.2-sol"]
    assert REASONING_WANTED in overrides(argv) and OWN_TOOLS_APPROVED in overrides(argv)
    assert levels(argv) == ['model_reasoning_effort="low"']


def test_reasoning_a_web_search_and_a_tool_call_reach_the_page_and_a_card_carries_its_turn(chat):
    with chat.open() as ws:
        first, _ = chat.turn(ws)
        second, _ = chat.turn(ws)
    shown = [event for event in first if event["type"] in ("thinking", "tool", "tool_start", "tool_result", "text")]
    assert shown == [
        {"type": "thinking", "text": THOUGHT},                                  # a stretch with no words is no row
        {"type": "tool", "name": "search", "detail": QUERY},                    # a search with no query is no row
        # the Terminal's own tool's card carries what it was given, for a later step to draw on (ToolCards)
        {"type": "tool_start", "id": "t1-item_4", "name": "get_candles", "detail": "", "args": {"symbol": "EUR/USD", "timeframe": "1h"}},
        {"type": "tool_start", "id": "t1-item_4", "name": "get_candles", "detail": "", "args": {"symbol": "EUR/USD", "timeframe": "1h"}},
        {"type": "tool_result", "id": "t1-item_4", "output": "240 candles", "is_error": False},
        {"type": "tool_start", "id": "t1-item_5", "name": "notes.save", "detail": ""},              # another program's: not
        {"type": "tool_result", "id": "t1-item_5", "output": "MCP tool call requires approval", "is_error": True},
        {"type": "text", "text": "It fell on the jobs figure."},
    ]
    # Codex numbers each turn's items from the start again: the turn in the id keeps a later card from replacing an earlier one
    cards = [event["id"] for event in second if event["type"] == "tool_result"]
    assert cards == ["t2-item_4", "t2-item_5"]
    assert not {event.get("id") for event in first} & set(cards)
