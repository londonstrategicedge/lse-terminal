"""Exercise the Toolbox routes and the assistant's tool menus through the local engine."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from lse_terminal.engine import lse_mcp, my_tools, user_tools
from lse_terminal.engine.server import create_app

OWN = {"Origin": "http://127.0.0.1:7787", "Sec-Fetch-Site": "same-origin"}


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    monkeypatch.delenv("LSE_API_KEY", raising=False)
    monkeypatch.setattr(lse_mcp, "_read_server", lambda: None)           # the catalogue kept in lse_mcp, no network


def terminal_at(path: Path, monkeypatch):
    path.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(path))
    client = TestClient(create_app(), base_url="http://127.0.0.1:7787")
    client.headers.update(OWN)
    return client, path / "workspace"


def test_old_settings_stay_dormant_and_their_actions_are_unavailable(tmp_path, monkeypatch):
    saved = {"apps.json": '{"apps":[{"name":"old","on":true,"tools":[{"name":"echo"}]}]}',
             "app-old.secret": "untouched",
             "schedules.json": '{"schedules":[{"name":"past"}]}',
             "schedule-addresses.json": '{"addresses":[]}'}
    for name, text in saved.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    client, _ = terminal_at(tmp_path, monkeypatch)
    with client:
        assert not any(route.path.startswith(("/api/apps", "/api/schedules")) for route in client.app.routes)
        for path in ("/api/apps/save", "/api/schedules"):
            assert client.post(path, json={}).status_code in (404, 405)
        assert not any(prefix for prefix in my_tools.providers())

        def rpc(method, **params):
            response = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
            return response.json()["result"]

        menu = {t["name"]: t for t in rpc("tools/list")["tools"]}
        actions = menu["terminal"]["inputSchema"]["properties"]["action"]["enum"]
        assert {"pin", "dashboard", "export", "propose_order"} <= set(actions)
        assert "old.echo" not in menu["my_tools"]["description"]
        for action in ("schedule", "schedules", "unschedule"):
            assert action not in actions
            result = rpc("tools/call", name="terminal", arguments={"action": action})
            assert result["isError"] and "no action" in result["content"][0]["text"]
        result = rpc("tools/call", name="my_tools", arguments={"tool": "old.echo"})
        assert result["isError"] and "no tool" in result["content"][0]["text"]
    for name, text in saved.items():
        assert (tmp_path / name).read_text(encoding="utf-8") == text


def test_a_personal_connection_strip_names_every_tool_it_is_given(tmp_path, monkeypatch):
    client, _ = terminal_at(tmp_path / "t", monkeypatch)
    answer = client.get("/api/ai/tools").json()
    for name in ("lse_data", "list_skills", "read_skill", "save_skill", "my_tools", "terminal", "get_candles"):
        assert name in answer["personal"]
    assert "run_python" not in answer["personal"] and "write_workspace_file" not in answer["personal"]
    assert set(answer["personal"]) <= {t["name"] for t in answer["tools"]}


def test_the_answers_kept_by_name_are_cleared_on_one_press_and_nothing_else_goes(tmp_path, monkeypatch):
    client, _ = terminal_at(tmp_path / "t", monkeypatch)
    from lse_terminal.providers import userdata
    user_tools.keep("date,close\n2026-12-09,1\n2026-12-10,2\n", "spy_year", table=True)
    user_tools.keep("a,b\n1,2\n", "other", table=True)
    data = userdata.data_dir()
    (data / "mine.csv").write_text("a\n1\n", encoding="utf-8")
    manifest = userdata.load_manifest()
    manifest["mine"] = {"symbol": "mine", "name": "mine", "file": "mine.csv", "kind": "archive", "source": "import"}
    userdata._save_manifest(manifest)
    assert client.get("/api/tools/kept").json()["count"] == 2
    cleared = client.delete("/api/tools/kept").json()
    assert cleared["removed"] == 2
    left = userdata.load_manifest()
    assert "mine" in left and (data / "mine.csv").exists() and not (data / "spy_year.csv").exists()
    assert not any((e or {}).get("source") == user_tools.SOURCE for e in left.values())
    assert len(left) == len(manifest) - 2                # the samples and the person's own all stay
    assert client.get("/api/tools/kept").json()["count"] == 0
    assert user_tools.clean_name("kept") == ""          # the route's own word is never a tool's name


def test_a_tool_waits_out_a_plans_calls_a_minute_instead_of_failing():
    said = "get_candles: Your plan allows 60 API calls a minute; try again in 7 s [429 calls-exhausted] Retry after 7 s."
    assert user_tools._retry_after(said) == 7
    assert user_tools._retry_after(said.replace("7 s", "95 s")) is None          # too long to wait inside a run
    assert user_tools._retry_after("get_candles: Choose a completed New York trading date. [400 date-bad]") is None


def test_the_brief_a_cli_assistant_reads_names_the_toolbox_and_its_two_tools():
    # ChatGPT's CLI, asked to "run my position_size tool", read the tool's file and ran it with run_python: the brief
    # it is handed said nothing of the Toolbox (2026-12-10). Every action the terminal tool has is named in it.
    from lse_terminal.engine import approve_bridge
    brief = Path(__file__).resolve().parents[1].joinpath("lse_terminal/engine/server.py").read_text(encoding="utf-8")
    assert "two tools of yours reach all of it: my_tools and terminal" in brief
    assert "NEVER open a saved tool's file and run" in brief and "Only the user can open a pack" in brief
    terminal = next(t for t in approve_bridge.CAPABILITY_TOOLS if t["name"] == "terminal")
    assert "never place one" in brief
    for action in ("pin", "propose_order", "export", "dashboard"):
        assert f'\\"{action}\\"' in brief, action
    assert terminal["inputSchema"]["required"] == ["action"]
    assert "add an App" not in brief and "app.tool" not in brief and "unschedule" not in brief


def test_an_always_allow_never_covers_what_the_person_added_or_the_terminals_actions():
    # On a CLI assistant's card "Always allow" kept {"tool": "my_tools"}: every later tool would have been saved with
    # its code unseen (seen 2026-12-10, a real ChatGPT turn).
    source = Path(__file__).resolve().parents[1].joinpath("lse_terminal/engine/server.py").read_text(encoding="utf-8")
    assert '_ASKED_EACH_TIME = ("my_tools", "terminal")' in source
    matches = source.split("def _always_matches(", 1)[1].split("def _always_remember(", 1)[0]
    remember = source.split("def _always_remember(", 1)[1].split("@app.post", 1)[0]
    for body in (matches, remember):
        assert 'if str(tool).rsplit("__", 1)[-1] in _ASKED_EACH_TIME:' in body.split("for r in", 1)[0].split("rules = ", 1)[0]
