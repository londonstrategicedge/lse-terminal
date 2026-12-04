"""Tests for streamed reasoning, text, and errors from the Claude CLI."""
import json
import os
import queue
import stat
import sys
import threading
import time

import pytest
from fastapi.testclient import TestClient

from lse_terminal.engine import agent_models
from lse_terminal.engine.server import create_app

posix_only = pytest.mark.skipif(os.name != "posix", reason="the stand-in CLI runs as a POSIX script")

STANDIN = r'''#!__PYTHON__
import json, os, sys
root = __ROOT__
args = sys.argv[1:]
if args == ["--version"]:
    with open(os.path.join(root, "versions-asked"), "a") as f:
        f.write("x\n")
    print(open(os.path.join(root, "version")).read().strip() + " (Claude Code)")
    sys.exit(0)
if args[:1] == ["auth"]:
    sys.exit(0)
with open(os.path.join(root, "argv"), "a") as f:
    f.write(json.dumps(args) + "\n")
sys.stdin.read()
out = lambda d: print(json.dumps(d), flush=True)
ev = lambda e: out({"type": "stream_event", "event": e, "parent_tool_use_id": None})
out({"type": "system", "subtype": "init", "session_id": "11111111-1111-1111-1111-111111111111", "model": "claude-opus-5-5"})
if os.path.exists(os.path.join(root, "noresult")):
    sys.stderr.write("No conversation found with session ID: 0e0e\n")
    words = open(os.path.join(root, "noresult")).read().strip()
    out({"type": "result", "subtype": "error_during_execution", "is_error": True, "errors": [words] if words else []})
    sys.exit(1)
if os.path.exists(os.path.join(root, "retry")) and "--include-partial-messages" in args:
    # A stream Claude Code abandons (a dropped connection) and sends again under a new id.
    ev({"type": "message_start", "message": {"id": "msg_a"}})
    ev({"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}})
    ev({"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "The 20-day SMA cross"}})
    ev({"type": "content_block_stop", "index": 0})
    ev({"type": "message_stop"})
    out({"type": "system", "subtype": "api_retry", "attempt": 1})
    ev({"type": "message_start", "message": {"id": "msg_b"}})
    ev({"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}})
    ev({"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "The 20-day SMA crossover made 12% in 2025."}})
    out({"type": "assistant", "message": {"id": "msg_b", "content": [{"type": "text", "text": "The 20-day SMA crossover made 12% in 2025."}]}})
    ev({"type": "content_block_stop", "index": 0})
    out({"type": "result", "subtype": "success", "is_error": False, "result": "ok"})
    sys.exit(0)
if os.path.exists(os.path.join(root, "thinkretry")) and "--include-partial-messages" in args:
    # Claude Code 2.1.x on a dropped connection while thinking: made-up stops, system api_retry, a new try.
    ev({"type": "message_start", "message": {"id": "msg_a"}})
    ev({"type": "content_block_start", "index": 0, "content_block": {"type": "thinking", "thinking": ""}})
    ev({"type": "content_block_delta", "index": 0, "delta": {"type": "thinking_delta", "thinking": "The user wants the 20-d"}})
    ev({"type": "content_block_stop", "index": 0})
    ev({"type": "message_stop"})
    out({"type": "system", "subtype": "api_retry", "attempt": 1})
    ev({"type": "message_start", "message": {"id": "msg_b"}})
    ev({"type": "content_block_start", "index": 0, "content_block": {"type": "thinking", "thinking": ""}})
    ev({"type": "content_block_delta", "index": 0, "delta": {"type": "thinking_delta", "thinking": "Weighing the SMA crossover."}})
    out({"type": "assistant", "message": {"id": "msg_b", "content": [{"type": "thinking", "thinking": "Weighing the SMA crossover."}]}})
    ev({"type": "content_block_stop", "index": 0})
    out({"type": "assistant", "message": {"id": "msg_b", "content": [{"type": "text", "text": "It made 12% in 2025."}]}})
    out({"type": "result", "subtype": "success", "is_error": False, "result": "ok"})
    sys.exit(0)
if os.path.exists(os.path.join(root, "thinkfallback")) and "--include-partial-messages" in args:
    # Another mid-stream error: no stops, then one whole message under a new id (its non-streaming fall-back).
    ev({"type": "message_start", "message": {"id": "msg_a"}})
    ev({"type": "content_block_start", "index": 0, "content_block": {"type": "thinking", "thinking": ""}})
    ev({"type": "content_block_delta", "index": 0, "delta": {"type": "thinking_delta", "thinking": "The user wants the 20-d"}})
    out({"type": "assistant", "message": {"id": "msg_c", "content": [
        {"type": "thinking", "thinking": "Weighing the SMA crossover."}, {"type": "text", "text": "It made 12% in 2025."}]}})
    out({"type": "result", "subtype": "success", "is_error": False, "result": "ok"})
    sys.exit(0)
if os.path.exists(os.path.join(root, "limit")):
    out({"type": "result", "subtype": "success", "is_error": True,
         "result": "You've hit your 5-hour limit · resets 1:40pm (Europe/London)"})
    sys.exit(1)
if "--include-partial-messages" in args:
    ev({"type": "message_start", "message": {"id": "msg_1"}})
    ev({"type": "content_block_start", "index": 0, "content_block": {"type": "thinking", "thinking": ""}})
    ev({"type": "content_block_delta", "index": 0, "delta": {"type": "thinking_delta", "thinking": "Checking 1001: "}})
    ev({"type": "content_block_delta", "index": 0, "delta": {"type": "thinking_delta", "thinking": "it is 7 x 11 x 13."}})
    ev({"type": "content_block_delta", "index": 0, "delta": {"type": "signature_delta", "signature": "abc"}})
    ev({"type": "content_block_stop", "index": 0})
    out({"type": "assistant", "message": {"id": "msg_1", "content": [
        {"type": "thinking", "thinking": "Checking 1001: it is 7 x 11 x 13.", "signature": "abc"}]}})
    ev({"type": "content_block_start", "index": 1, "content_block": {"type": "text", "text": ""}})
    ev({"type": "content_block_delta", "index": 1, "delta": {"type": "text_delta", "text": "1001 is "}})
    ev({"type": "content_block_delta", "index": 1, "delta": {"type": "text_delta", "text": "not prime."}})
    ev({"type": "content_block_stop", "index": 1})
    out({"type": "assistant", "message": {"id": "msg_1", "content": [{"type": "text", "text": "1001 is not prime."}]}})
else:
    out({"type": "assistant", "message": {"id": "msg_1", "content": [
        {"type": "thinking", "thinking": "", "signature": "abc"}, {"type": "text", "text": "1001 is not prime."}]}})
out({"type": "result", "subtype": "success", "is_error": False, "result": "1001 is not prime."})
'''


def _engine(tmp_path, monkeypatch, version, limit=False, flag=None, words=""):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    cli = bin_dir / "claude"
    cli.write_text(STANDIN.replace("__PYTHON__", sys.executable).replace("__ROOT__", repr(str(tmp_path))),
                   encoding="utf-8")
    cli.chmod(cli.stat().st_mode | stat.S_IXUSR)
    (tmp_path / "version").write_text(version)
    if limit:
        (tmp_path / "limit").write_text("x")
    if flag:
        (tmp_path / flag).write_text(words)
    (tmp_path / "home").mkdir()
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}/usr/bin{os.pathsep}/bin")
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("BRUE_CONNECT_HOME", str(tmp_path / "brue-connect"))
    monkeypatch.delenv("LSE_TERMINAL_HOSTED", raising=False)
    client = TestClient(create_app(), base_url="http://127.0.0.1")
    client.argv = lambda: [json.loads(x) for x in (tmp_path / "argv").read_text().splitlines()]
    client.versions_asked = lambda: len((tmp_path / "versions-asked").read_text().split()) \
        if (tmp_path / "versions-asked").exists() else 0

    def status_first():
        # What the page does on opening: the status route learns the CLI's version in the background.
        assert client.get("/api/ai/status").json()["meta"]["claude"]["installed"] is True
        for _ in range(100):
            if agent_models.claude_thinking_known([str(cli)]) is not None:
                return
            time.sleep(0.05)
        raise AssertionError("the status route did not learn the version")
    client.status_first = status_first
    return client


def _turn(client, limit=20.0):
    said = []
    with client.websocket_connect("/api/ai/chat?agent=claude",
                                  headers={"host": "127.0.0.1"}) as ws:   # the local-only guard reads Host
        inbox = queue.Queue()

        def listen():
            try:
                while True:
                    inbox.put(ws.receive_json())
            except Exception:
                return

        threading.Thread(target=listen, daemon=True).start()
        ws.send_json({"type": "user", "text": "is 1001 prime?", "model": "", "effort": "max", "autonomy": "ask"})
        start = time.monotonic()
        while time.monotonic() - start < limit:
            try:
                message = inbox.get(timeout=0.1)
            except queue.Empty:
                continue
            said.append(message)
            if message.get("type") == "turn_end":
                break
    return said


@posix_only
def test_claude_codes_thinking_and_words_come_as_they_are_written(tmp_path, monkeypatch):
    engine = _engine(tmp_path, monkeypatch, "2.1.336")
    engine.status_first()
    said = _turn(engine)
    thinking = [m["text"] for m in said if m.get("type") == "thinking"]
    assert thinking == ["Checking 1001: ", "it is 7 x 11 x 13."], said
    assert all(m.get("stream") for m in said if m.get("type") == "thinking")
    types = [m.get("type") for m in said]
    assert types.index("thinking_end") > types.index("thinking")
    # The words come whole, from the line Claude Code has cleaned (citation tags, display hooks), once.
    text = [m for m in said if m.get("type") == "text"]
    assert [m["text"] for m in text] == ["1001 is not prime."] and not text[0].get("stream")
    assert "error" not in types and types[-1] == "turn_end"


@posix_only
def test_only_a_claude_code_that_takes_them_is_given_the_options(tmp_path, monkeypatch):
    (tmp_path / "new").mkdir()
    (tmp_path / "old").mkdir()
    new = _engine(tmp_path / "new", monkeypatch, "2.1.336")
    new.status_first()
    _turn(new)
    assert all(flag in new.argv()[0] for flag in agent_models.CLAUDE_THINKING_ARGS)
    assert new.argv()[0].count("--effort") == 1
    old = _engine(tmp_path / "old", monkeypatch, "2.1.0")
    old.status_first()
    said = _turn(old)
    assert not any(flag in old.argv()[0] for flag in ("--include-partial-messages", "--thinking-display"))
    text = [m for m in said if m.get("type") == "text"]
    assert [m["text"] for m in text] == ["1001 is not prime."] and not text[0].get("stream")   # as before
    assert not [m for m in said if m.get("type") == "thinking"]           # an emptied block shows nothing


@posix_only
def test_a_turn_never_starts_the_cli_to_learn_its_version(tmp_path, monkeypatch):
    """Unknown version (no status asked yet): the turn runs as before, without the options, and the CLI is started
    once, for the turn itself; a stand-in or a slow first start never runs inside the turn."""
    engine = _engine(tmp_path, monkeypatch, "2.1.336")
    said = _turn(engine)
    assert engine.versions_asked() == 0
    assert len(engine.argv()) == 1 and "--include-partial-messages" not in engine.argv()[0]
    assert [m["text"] for m in said if m.get("type") == "text"] == ["1001 is not prime."]


@posix_only
def test_the_model_menu_s_version_read_is_enough(tmp_path, monkeypatch):
    engine = _engine(tmp_path, monkeypatch, "2.1.336")
    engine.get("/api/ai/models", params={"agent": "claude"})       # the menu reads --version as part of its answer
    assert agent_models.claude_thinking_known([str(tmp_path / "bin" / "claude")]) is True


@posix_only
def test_an_abandoned_attempt_s_words_never_reach_the_chat(tmp_path, monkeypatch):
    engine = _engine(tmp_path, monkeypatch, "2.1.336", flag="retry")
    engine.status_first()
    said = _turn(engine)
    assert [m["text"] for m in said if m.get("type") == "text"] == ["The 20-day SMA crossover made 12% in 2025."]


@posix_only
@pytest.mark.parametrize("flag", ["thinkretry", "thinkfallback"])
def test_an_abandoned_try_s_thinking_is_taken_back(tmp_path, monkeypatch, flag):
    """Claude Code drops a try mid-thinking and starts again (a dropped connection: made-up stops and api_retry; another
    error: one whole message under a new id). The first try's thinking is taken back, so one thought stays."""
    engine = _engine(tmp_path, monkeypatch, "2.1.336", flag=flag)
    engine.status_first()
    said = _turn(engine)
    retracts = [m for m in said if m.get("type") == "thinking_retract"]
    assert [m["mid"] for m in retracts] == ["msg_a"], said
    first = next(i for i, m in enumerate(said) if m.get("type") == "thinking")
    assert said[first]["mid"] == "msg_a" and said.index(retracts[0]) > first
    after = said[said.index(retracts[0]):]
    assert [m["text"] for m in after if m.get("type") == "thinking"] == ["Weighing the SMA crossover."]
    assert [m["text"] for m in said if m.get("type") == "text"] == ["It made 12% in 2025."]


@posix_only
def test_a_normal_turn_takes_nothing_back(tmp_path, monkeypatch):
    engine = _engine(tmp_path, monkeypatch, "2.1.336")
    engine.status_first()
    assert not [m for m in _turn(engine) if m.get("type") == "thinking_retract"]


@posix_only
@pytest.mark.parametrize("words", ["No conversation found with session ID: 0e0e", ""])
def test_an_error_result_without_a_result_field_is_still_said_in_words(tmp_path, monkeypatch, words):
    said = _turn(_engine(tmp_path, monkeypatch, "2.1.336", flag="noresult", words=words))
    errors = [m["message"] for m in said if m.get("type") == "error"]
    assert errors == ["No conversation found with session ID: 0e0e"], said   # from errors, or else from stderr


@posix_only
def test_an_error_the_cli_said_itself_is_said_once(tmp_path, monkeypatch):
    said = _turn(_engine(tmp_path, monkeypatch, "2.1.336", limit=True))
    errors = [m["message"] for m in said if m.get("type") == "error"]
    assert errors == ["You've hit your 5-hour limit · resets 1:40pm (Europe/London)"], said


def test_the_version_decides_and_is_asked_once_per_program(tmp_path):
    calls = []

    def run(argv, stdin_text, env, cwd, timeout):
        calls.append(argv)
        return 0, {"a": "2.1.75 (Claude Code)", "b": "2.1.100 (Claude Code)"}[argv[0][-1]], ""

    for name in ("a", "b"):
        (tmp_path / name).write_text("x")
    assert agent_models.claude_streams_thinking([str(tmp_path / "a")], run=run) is False
    assert agent_models.claude_streams_thinking([str(tmp_path / "b")], run=run) is True
    assert agent_models.claude_streams_thinking([str(tmp_path / "b")], run=run) is True
    assert len(calls) == 2
    assert agent_models.claude_streams_thinking(["/nowhere/claude"], run=lambda *a: (1, "", "")) is False
