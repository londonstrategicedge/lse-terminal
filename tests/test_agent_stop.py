"""Stopping an assistant turn ends its subprocess and clears the running state."""
import os
import queue
import stat
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from lse_terminal.engine.server import create_app

posix_only = pytest.mark.skipif(os.name != "posix", reason="the stand-in CLI is a shell script")

STOPPABLE = """#!/bin/sh
trap 'exit 1' TERM
cat > /dev/null
echo '{"type":"assistant","message":{"content":[{"type":"text","text":"working on it"}]}}'
sleep 30 &
wait
"""
FAILING = """#!/bin/sh
cat > /dev/null
echo "API Error: 529 Overloaded" >&2
exit 1
"""


def _engine(tmp_path, monkeypatch, body):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    cli = bin_dir / "claude"
    cli.write_text(body)
    cli.chmod(cli.stat().st_mode | stat.S_IXUSR)
    (tmp_path / "home").mkdir()
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}/usr/bin{os.pathsep}/bin")
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("BRUE_CONNECT_HOME", str(tmp_path / "brue-connect"))
    monkeypatch.delenv("LSE_TERMINAL_HOSTED", raising=False)
    return TestClient(create_app(), base_url="http://127.0.0.1")


def _turn(client, stop_after=None, limit=20.0):
    """One turn as the page sends it; Stop pressed `stop_after` seconds after the CLI's first words."""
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
        ws.send_json({"type": "user", "text": "make me a strategy", "model": "", "effort": "", "autonomy": "ask"})
        start, stopped = time.monotonic(), False
        while time.monotonic() - start < limit:
            try:
                message = inbox.get(timeout=0.1)
            except queue.Empty:
                continue
            said.append(message)
            if stop_after is not None and not stopped and message.get("type") == "text":
                time.sleep(stop_after)
                ws.send_json({"type": "stop"})
                stopped = True
            if message.get("type") == "turn_end":
                break
    return said


@posix_only
def test_a_turn_the_user_stopped_ends_without_an_error_and_the_engine_says_it_stopped(tmp_path, monkeypatch):
    said = _turn(_engine(tmp_path, monkeypatch, STOPPABLE), stop_after=0.2)
    types = [m.get("type") for m in said]
    assert "text" in types and types[-2:] == ["stopped", "turn_end"], said
    assert "error" not in types, said


@posix_only
def test_a_stop_sent_right_behind_the_message_still_stops_the_turn(tmp_path, monkeypatch):
    """The stop can reach the engine before the turn has started its CLI (its checkpoint and screen note come first);
    it is held and applied the moment the CLI starts, instead of being dropped while the turn runs to its end."""
    client = _engine(tmp_path, monkeypatch, STOPPABLE)
    said, start = [], time.monotonic()
    with client.websocket_connect("/api/ai/chat?agent=claude", headers={"host": "127.0.0.1"}) as ws:
        ws.send_json({"type": "user", "text": "make me a strategy", "model": "", "effort": "", "autonomy": "ask"})
        ws.send_json({"type": "stop"})
        while not said or said[-1].get("type") != "turn_end":
            said.append(ws.receive_json())
    types = [m.get("type") for m in said]
    assert "stopped" in types and "error" not in types, said
    assert time.monotonic() - start < 10            # the stand-in would otherwise answer for 30 s


@posix_only
def test_a_turn_nobody_stopped_is_not_said_to_be_stopped(tmp_path, monkeypatch):
    said = _turn(_engine(tmp_path, monkeypatch, FAILING))
    assert "stopped" not in [m.get("type") for m in said]


@posix_only
def test_a_cli_that_fails_by_itself_is_still_reported_in_its_own_words(tmp_path, monkeypatch):
    said = _turn(_engine(tmp_path, monkeypatch, FAILING))
    errors = [m for m in said if m.get("type") == "error"]
    assert errors and "529 Overloaded" in errors[0]["message"], said


APP = (Path(__file__).resolve().parents[1] / "lse_terminal" / "ui" / "static" / "app.js").read_text(encoding="utf-8")


def test_the_page_says_stopped_only_on_the_engines_word_and_no_sign_in_line_under_other_errors():
    stop = APP[APP.index('$("air-stop").onclick'):APP.index('$("air-input").addEventListener("keydown"')]
    assert "if (s.sending) { s.cancelSend = true; return; }" in stop        # a message not yet sent never leaves
    assert "stopAsked" not in APP                                           # no guess kept across turns or sockets
    said = APP[APP.index('} else if (m.type === "stopped") {'):APP.index("// Archive at turn boundaries")]
    assert 's.msgs.push({ kind: "note", text: "Stopped." })' in said
    fire = APP[APP.index("    const fire = () => {\n      s.sending = false;"):]
    assert fire.index("if (s.cancelSend) {") < fire.index("s.ws.send(JSON.stringify(")
    assert "If this is a sign-in problem" not in APP
