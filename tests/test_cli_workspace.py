import os
import sys

import pytest
from fastapi.testclient import TestClient

from lse_terminal.engine.cli_workspace import CliWorkspaceChanges
from lse_terminal.engine.server import create_app


@pytest.mark.parametrize("route", ["chat", "pty"])
def test_personal_provider_never_falls_back_to_a_different_cli(route, monkeypatch, tmp_path):
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path))
    origin = "http://127.0.0.1:7787"
    client = TestClient(create_app(), base_url=origin)
    monkeypatch.setenv("PATH", "")
    with client.websocket_connect(f"ws://127.0.0.1:7787/api/ai/{route}?agent=gemini",
                                  headers={"Origin": origin}) as ws:
        message = ws.receive_json()
        assert message["type"] == "error" and "Agent accounts" in message["message"]
        assert ws.receive()["code"] == 1008


def test_cli_workspace_baseline_and_confirmed_receipts(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    checkpoint = tmp_path / "checkpoint"
    checkpoint.mkdir()
    path = root / "rsi.py"
    old_source = "length = 14\r\n"
    (checkpoint / path.name).write_bytes(old_source.encode())
    path.write_text("length = 20\n")
    unrelated = tmp_path / "outside.py"
    unrelated.write_text("outside = True\n")
    tracker = CliWorkspaceChanges(root, {".py"}, checkpoint, {"rsi.py"})
    receipts = list(tracker.native([str(path), str(path), str(unrelated)]))
    assert receipts == [{"type": "cli_workspace_change", "path": "rsi.py", "before": old_source,
                         "source": "length = 20\n", "phase": "saved"}]
    assert not tracker.confirm("rsi.py", old_source, "length = 20\n")
    path.write_text("length = 25\n")
    assert list(tracker.native([str(path)]))[0]["before"] == "length = 20\n"
    assert not list(tracker.native([str(root / "missing.py")]))


@pytest.mark.skipif(os.name != "posix", reason="uses a fixture executable with a POSIX shebang")
@pytest.mark.parametrize("agent", ["claude", "codex"])
def test_cli_workspace_changes_reach_chat_only_for_confirmed_tools(tmp_path, monkeypatch, agent):
    cfg = tmp_path / "config"
    root = cfg / "workspace"
    root.mkdir(parents=True)
    original = root / "rsi.py"
    original.write_text("length = 14\n")
    unrelated = root / "manual.py"
    unrelated.write_text("# user file\n")
    outside = tmp_path / "outside.py"
    outside.write_text("# outside the workspace\n")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake_agent = bin_dir / agent
    fake_agent.write_text(f"""#!{sys.executable}
import json, sys
from pathlib import Path
sys.stdin.read()
original = Path({str(original)!r})
unrelated = Path({str(unrelated)!r})
outside = Path({str(outside)!r})
def emit(item):
    print(json.dumps(item), flush=True)
def write(tool, target, result=True):
    if {agent!r} == "claude":
        emit({{"type":"assistant","message":{{"content":[{{"type":"tool_use","id":tool,
            "name":"Edit","input":{{"file_path":str(target)}}}}]}}}})
        emit({{"type":"user","message":{{"content":[{{"type":"tool_result",
            "tool_use_id":tool,"is_error":not result}}]}}}})
    else:
        emit({{"type":"item.completed","item":{{"id":tool,"type":"file_change",
            "status":"completed" if result else "failed","changes":[{{"path":str(target),"kind":"update"}}]}}}})
original.write_text("length = 21\\n")
unrelated.write_text("# user file changed during turn\\n")
write("first",original)
write("duplicate",original)
write("outside",outside)
write("denied",unrelated,False)
""")
    fake_agent.chmod(0o700)
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(cfg))
    monkeypatch.setenv("PATH", str(bin_dir) + os.pathsep + os.environ.get("PATH", ""))
    client = TestClient(create_app(), base_url="http://127.0.0.1:7787")
    with client.websocket_connect(f"ws://127.0.0.1:7787/api/ai/chat?agent={agent}", headers={"Origin": "http://127.0.0.1:7787"}) as ws:
        ws.send_json({"type": "user", "text": "Update the workspace fixture."})
        events = []
        while not events or events[-1]["type"] != "turn_end":
            events.append(ws.receive_json())
    assert not [event for event in events if event["type"] == "error"], events
    assert [event for event in events if event["type"] == "cli_workspace_change"] == [{
        "type": "cli_workspace_change", "path": "rsi.py", "before": "length = 14\n",
        "source": "length = 21\n", "phase": "saved",
    }]


@pytest.mark.skipif(os.name != "posix", reason="uses a fixture executable with a POSIX shebang")
def test_cli_workspace_mcp_write_uses_actual_pre_write_source(tmp_path, monkeypatch):
    import json

    cfg = tmp_path / "config"
    root = cfg / "workspace"
    root.mkdir(parents=True)
    strategy = root / "rsi.py"
    strategy.write_text("length = 14\n")
    fake_agent = tmp_path / "claude"
    fake_agent.write_text(f"""#!{sys.executable}
import json, sys, time
from pathlib import Path
sys.stdin.read()
print(json.dumps({{"type":"system","subtype":"init","session_id":"fixture-cli"}}), flush=True)
until=time.monotonic()+8
while not Path({str(tmp_path / "finished")!r}).exists() and time.monotonic()<until:
    time.sleep(0.05)
""")
    fake_agent.chmod(0o700)
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(cfg))
    monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + os.environ.get("PATH", ""))
    client = TestClient(create_app(), base_url="http://127.0.0.1:7787")
    with client.websocket_connect("ws://127.0.0.1:7787/api/ai/chat?agent=claude",
                                  headers={"Origin": "http://127.0.0.1:7787"}) as ws:
        ws.send_json({"type": "user", "text": "Update the workspace fixture.", "autonomy": "edits"})
        # The CLI's first line. A CLI that could not start ends its turn without one, and then nothing more comes:
        # that is a failure said here, not a wait for ever.
        while (event := ws.receive_json())["type"] != "meta":
            assert event["type"] not in ("error", "turn_end"), event
        approval = next(cfg.glob("approve-*.json"))
        arguments = json.loads(approval.read_text())["mcpServers"]["lse_terminal"]["args"]
        bridge_token = arguments[arguments.index("--engine-token") + 1]
        strategy.write_text("length = 16\n")
        written = client.post("/api/ai/tool-run", json={
            "token": bridge_token, "name": "write_workspace_file",
            "args": {"path": "rsi.py", "content": "length = 21\n"},
        })
        assert written.status_code == 200, written.text
        (tmp_path / "finished").touch()
        events = []
        while not events or events[-1]["type"] != "turn_end":
            events.append(ws.receive_json())
    assert [e for e in events if e["type"] == "cli_workspace_change"] == [{
        "type": "cli_workspace_change", "path": "rsi.py", "before": "length = 16\n",
        "source": "length = 21\n", "phase": "saved",
    }]
