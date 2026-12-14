"""Packs and the shelf (engine/packs.py, engine/shelf.py).

A pack is one file a person sends to a friend: what it holds is shown before anything is added, a name already here
offers Replace / Keep both / Skip, nothing runs at import, old app and schedule settings are discarded, and only the
person opens one (an assistant may make one, never import one). The shelf's packs read, load and add from a fresh
workspace. Every route runs through the real app (create_app). Related tests are in tests/test_toolbox_integration.py."""
import json
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from lse_terminal.engine import lse_mcp, my_tools, packs, pins, shelf, terminal_actions, user_tools, workspace
from lse_terminal.engine.server import create_app

TOOL = '''"""The last close of one instrument.

symbol: the instrument
"""


def run(symbol: str = "AAPL"):
    return {"symbol": symbol, "close": 1.0}
'''
SKILL = "---\nname: week-check\ndescription: Where an instrument stands on the week.\n---\n\n1. Read its candles.\n2. Say the week's move.\n"
OWN = {"Origin": "http://127.0.0.1:7787", "Sec-Fetch-Site": "same-origin"}


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    monkeypatch.delenv("LSE_API_KEY", raising=False)
    monkeypatch.setattr(lse_mcp, "_read_server", lambda: None)           # the catalogue kept in lse_mcp, no network
    kept = my_tools.providers()
    yield
    for prefix in my_tools.providers():
        my_tools.unregister_provider(prefix)
    for prefix, provider in kept.items():
        my_tools.register_provider(prefix, provider)


def terminal_at(path: Path, monkeypatch):
    """A Terminal with its own settings folder (a fresh profile), its routes as the page reaches them."""
    path.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(path))
    app = create_app()
    client = TestClient(app, base_url="http://127.0.0.1:7787")
    client.headers.update(OWN)
    return client, path / "workspace"


def board(*widgets, name="Morning"):
    doc = {"version": 1, "current": "b1", "boards": [{"id": "b1", "name": name, "widgets": list(widgets)}]}
    workspace.put("dashboards", doc)


PIN = {"id": "w1", "title": "AAPL closes", "code": "", "w": 6, "h": 6, "every": 300,
       "pin": {"tool": "my_tools", "args": {"tool": "last_close", "args": {"symbol": "AAPL"}}, "view": "table",
               "since": "2026-12-10"}}


def made_here(tmp_path, monkeypatch):
    """A Terminal with a skill, a tool and a board with a pin that uses the tool."""
    client, ws = terminal_at(tmp_path / "one", monkeypatch)
    (ws / "tools").mkdir(parents=True, exist_ok=True)
    (ws / "tools" / "last_close.py").write_text(TOOL, encoding="utf-8")
    (ws / "skills" / "week-check").mkdir(parents=True, exist_ok=True)
    (ws / "skills" / "week-check" / "SKILL.md").write_text(SKILL, encoding="utf-8")
    board(PIN, {"id": "w2", "title": "Coded", "code": "ui.text('hi')", "w": 4, "h": 3, "every": 0})
    return client


# ── making a pack ────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_pack_is_one_json_file_of_text_with_what_each_thing_needs(tmp_path, monkeypatch):
    client = made_here(tmp_path, monkeypatch)
    things = client.get("/api/packs/things").json()
    assert set(things) == {"skills", "tools", "boards"}
    assert [t["name"] for t in things["tools"]] == ["last_close"]
    assert things["boards"][0]["pins"][0]["name"] == "AAPL closes"
    # The board brings the tool its pin asks.
    out = client.post("/api/packs/export", json={"title": "Morning kit", "items": [
        {"kind": "board", "name": "b1"}, {"kind": "skill", "name": "week-check"}]})
    assert out.status_code == 200, out.text
    assert out.json()["name"] == "morning-kit.lsepack"
    pack = json.loads(out.json()["text"])
    assert pack["lsepack"] == 1 and pack["title"] == "Morning kit"
    assert [(i["kind"], i["name"]) for i in pack["items"]] == [
        ("skill", "week-check"), ("tool", "last_close"), ("board", "Morning")]
    assert pack["items"][1]["code"] == TOOL and pack["items"][0]["text"] == SKILL
    assert pack["line"] == "Holds 1 skill, 1 tool and 1 board."
    # the board as it is: its pin's question (since carried unchanged) and its coded widget's code, no ids
    widgets = pack["items"][2]["board"]["widgets"]
    assert widgets[0]["pin"] == PIN["pin"] and widgets[1]["code"] == "ui.text('hi')" and "id" not in widgets[0]
    refused = client.post("/api/packs/export", json={"items": []})
    assert refused.status_code == 400 and refused.json()["detail"] == "Tick at least one thing to put in the pack."
    gone = client.post("/api/packs/export", json={"items": [{"kind": "tool", "name": "nope"}]})
    assert gone.status_code == 404 and gone.json()["detail"] == "There is no saved tool 'nope'."


def test_old_packs_keep_tool_choices_but_never_add_apps_or_schedules(tmp_path, monkeypatch):
    client, ws = terminal_at(tmp_path / "fresh", monkeypatch)
    old = [
        {"kind": "app", "name": "notes", "app": {"kind": "local", "command": "old-command", "key": "old-key"}},
        {"kind": "tool", "name": "last_close", "code": TOOL},
        {"kind": "schedule", "name": "Morning", "schedule": {
            "kind": "tool", "what": {"tool": "last_close"}, "when": {"every": "weekday", "at": "07:00"}}}]
    text = json.dumps({"lsepack": 1, "items": old})
    preview = client.post("/api/packs/read", json={"text": text})
    assert preview.status_code == 200
    assert "old-command" not in preview.text and "old-key" not in preview.text and "07:00" not in preview.text
    items = preview.json()["items"]
    assert [i["index"] for i in items] == [0, 1, 2]
    for i in (0, 2):
        assert items[i]["choice"] == "skip" and items[i]["choices"] == ["skip"]
        assert "will be skipped" in items[i]["problem"]
        assert client.post("/api/packs/export", json={"items": [old[i]]}).status_code == 400
    assert items[1]["choice"] == "add"
    done = client.post("/api/packs/add", json={
        "text": text, "choices": {"0": "add", "1": "add", "2": "replace"}}).json()
    assert [i["name"] for i in done["added"]] == ["last_close"]
    assert [i["kind"] for i in done["not"]] == ["app", "schedule"]
    assert "apps" not in done
    assert (ws / "tools" / "last_close.py").read_text(encoding="utf-8") == TOOL



def test_a_fresh_terminal_sees_each_item_then_adds_them_and_nothing_runs(tmp_path, monkeypatch):
    text = made_here(tmp_path, monkeypatch).post("/api/packs/export", json={"title": "Morning kit", "items": [
        {"kind": "board", "name": "b1"},
        {"kind": "skill", "name": "week-check"}]}).json()["text"]
    client, ws = terminal_at(tmp_path / "fresh", monkeypatch)

    def never(*a, **k):
        raise AssertionError("nothing runs at import")
    monkeypatch.setattr(user_tools, "run", never)
    monkeypatch.setattr(pins, "ask", never)
    seen = client.post("/api/packs/read", json={"text": text}).json()
    assert seen["title"] == "Morning kit" and seen["holds"] == "Holds 1 skill, 1 tool and 1 board."
    tool = next(i for i in seen["items"] if i["kind"] == "tool")
    assert tool["code"] == TOOL and tool["warning"] == packs.TOOL_WARNING
    assert "cannot use the internet or read your keys" in packs.TOOL_WARNING
    assert next(i for i in seen["items"] if i["kind"] == "board")["warning"].startswith("A widget's code.")
    assert all(not i["exists"] and i["choices"] == ["add", "skip"] and i["choice"] == "add" for i in seen["items"])
    done = client.post("/api/packs/add", json={"text": text})
    assert done.status_code == 200, done.text
    assert done.json()["said"] == "Added the skill /week-check, the tool last_close and the board Morning."
    assert (ws / "tools" / "last_close.py").read_text(encoding="utf-8") == TOOL
    assert (ws / "skills" / "week-check" / "SKILL.md").read_text(encoding="utf-8") == SKILL
    boards = pins._doc()["boards"]
    assert [b["name"] for b in boards] == ["Morning"]
    assert boards[0]["widgets"][0]["pin"] == PIN["pin"] and boards[0]["widgets"][1]["code"] == "ui.text('hi')"
    assert boards[0]["widgets"][0]["id"] != "w1"


def test_a_name_already_here_is_replaced_kept_both_or_skipped(tmp_path, monkeypatch):
    client = made_here(tmp_path, monkeypatch)
    text = client.post("/api/packs/export", json={"title": "Kit", "items": [
        {"kind": "board", "name": "b1"},
        {"kind": "skill", "name": "week-check"}]}).json()["text"]
    seen = client.post("/api/packs/read", json={"text": text}).json()
    # each is the same as what is here, so Skip is chosen and it says so
    assert all(i["exists"] and i["same"] and i["choices"] == ["replace", "both", "skip"] and i["choice"] == "skip"
               for i in seen["items"])
    ws = tmp_path / "one" / "workspace"
    # Skip: nothing changes
    skip = client.post("/api/packs/add", json={"text": text, "choices": {str(n): "skip" for n in range(len(seen["items"]))}}).json()
    assert skip["said"] == "Nothing was added."
    # Keep both: the pack's pin follows the tool's new name
    both = client.post("/api/packs/add", json={"text": text, "choices": {str(n): "both" for n in range(len(seen["items"]))}}).json()
    assert [a["name"] for a in both["added"]] == ["week-check-2", "last_close_2", "Morning 2"]
    assert "name: week-check-2" in (ws / "skills" / "week-check-2" / "SKILL.md").read_text(encoding="utf-8")
    morning2 = next(b for b in pins._doc()["boards"] if b["name"] == "Morning 2")
    assert morning2["widgets"][0]["pin"]["args"]["tool"] == "last_close_2"
    # Replace: the same names, the pack's version
    (ws / "tools" / "last_close.py").write_text(TOOL.replace("1.0", "2.0"), encoding="utf-8")
    changed = {i["name"]: i for i in client.post("/api/packs/read", json={"text": text}).json()["items"]}
    assert changed["last_close"]["same"] is False and changed["last_close"]["choice"] == "both"   # different: Keep both
    again = client.post("/api/packs/add", json={"text": text, "choices": {str(n): "replace" for n in range(len(seen["items"]))}}).json()
    assert [a["name"] for a in again["added"]] == ["week-check", "last_close", "Morning"], again
    assert again["said"] == "Replaced the skill /week-check, the tool last_close and the board Morning."
    assert (ws / "tools" / "last_close.py").read_text(encoding="utf-8") == TOOL
    assert [b["name"] for b in pins._doc()["boards"]] == ["Morning", "Morning 2"]


def test_a_damaged_file_and_a_file_that_is_not_a_pack_are_each_said_plainly(tmp_path, monkeypatch):
    client, _ = terminal_at(tmp_path / "t", monkeypatch)

    def said(text):
        answer = client.post("/api/packs/read", json={"text": text})
        assert answer.status_code == 400
        return answer.json()["detail"]
    not_a_pack = "This file is not a pack. A pack is a .lsepack file made with Export in an LSE Terminal's Toolbox."
    assert said("date,open,close\n2026-12-10,1,2\n") == not_a_pack
    assert said('{"name": "something else"}') == not_a_pack
    assert said("") == "This file is empty. " + not_a_pack
    assert said('{"lsepack": 1, "title": "Kit", "items": [{"kind": "tool", "name": "x", "code": "def run(') == (
        "This pack is damaged: it was cut short or changed by hand, so it cannot be read. Ask whoever sent it to export "
        "it again.")
    assert said('{"lsepack": 1, "items": []}').startswith("This pack is damaged: it holds nothing.")
    assert said('{"lsepack": 1, "items": [{"kind": "virus"}]}') == ("This pack is damaged: its item 1 is a 'virus', which "
                                                                    "a pack does not hold. Ask whoever sent it to export it again.")
    assert said('{"lsepack": 9, "items": [{}]}') == ("This pack was made by a newer LSE Terminal (pack version 9). Update "
                                                     "this Terminal, then open it again.")
    # a tool that does not load is shown and cannot be added; the others are
    broken = json.dumps({"lsepack": 1, "title": "B", "items": [
        {"kind": "tool", "name": "bad", "code": "def run(symbol):\n    return 1\n"},
        {"kind": "tool", "name": "good", "code": TOOL}]})
    seen = client.post("/api/packs/read", json={"text": broken}).json()["items"]
    assert seen[0]["problem"].startswith("The parameter symbol needs a default") and seen[0]["choices"] == ["skip"]
    done = client.post("/api/packs/add", json={"text": broken, "choices": {"0": "add", "1": "add"}}).json()
    assert [a["name"] for a in done["added"]] == ["good"] and done["not"][0]["why"].startswith("It does not load")


# ── who may open one ─────────────────────────────────────────────────────────────────────────────────────────────

class Asked:
    def __init__(self):
        self.asked = []

    def consent(self, call, detail, preview=""):
        self.asked.append(detail)


def test_an_assistant_makes_a_pack_into_the_workspace_on_the_persons_word_but_never_opens_one(tmp_path, monkeypatch):
    client = made_here(tmp_path, monkeypatch)
    ws = tmp_path / "one" / "workspace"
    asked, pushed = Asked(), []
    engine = terminal_actions.Engine(config_dir=lambda: tmp_path / "one", workspace=lambda: ws,
                                     push=lambda ev: pushed.append(ev) or 1, dispatch=lambda *a: "",
                                     consent=asked.consent, engine_url=lambda: "http://x")
    said = json.loads(terminal_actions.call({"action": "export", "args": {
        "title": "My kit", "items": ["tool:last_close"]}}, engine.call(tool="terminal", door="hosted")))
    assert asked.asked == ["Save a pack “My kit” in WORKSPACE, packs/my-kit.lsepack: tool last_close"]
    assert said["saved"] == "packs/my-kit.lsepack" and "Only the person imports one" in said["say"]
    assert json.loads((ws / "packs" / "my-kit.lsepack").read_text(encoding="utf-8"))["items"][0]["name"] == "last_close"
    assert {"type": "workspace_changed", "path": "packs/my-kit.lsepack"} in pushed
    assert terminal_actions.actions()["export"]["acts"] is True
    # nothing an assistant reaches opens a pack: no action, no tool, and the routes want the person's own window
    assert not any("import" in name or "pack" in name for name in terminal_actions.actions() if name != "export")
    assert "import" not in my_tools.KINDS and "import" not in json.dumps(my_tools.menu_tool()["inputSchema"])
    text = (ws / "packs" / "my-kit.lsepack").read_text(encoding="utf-8")
    for headers in ({"Origin": ""}, {"Origin": "http://127.0.0.1:9999"}, {"Origin": "http://127.0.0.1:7787", "Sec-Fetch-Site": "cross-site"}):
        refused = client.post("/api/packs/add", json={"text": text}, headers=headers)
        assert refused.status_code == 403, headers
        assert client.post("/api/packs/shelf/gap_scan", json={}, headers=headers).status_code == 403
    with pytest.raises(HTTPException):
        terminal_actions.call({"action": "import", "args": {"text": text}}, engine.call(tool="terminal", door="hosted"))


# ── the shelf ────────────────────────────────────────────────────────────────────────────────────────────────────

def test_every_shelf_pack_reads_loads_and_adds_to_a_fresh_terminal_with_one_press(tmp_path, monkeypatch):
    client, ws = terminal_at(tmp_path / "fresh", monkeypatch)
    assert set(shelf.PACKS) == {"gap_scan", "correlation", "position_size", "morning_brief", "markets_board"}
    for key in shelf.PACKS:
        pack = packs.shelf_pack(key)
        for item in pack["items"]:
            assert not item.get("problem"), (key, item.get("problem"))
            if item["kind"] == "tool":
                assert "terminal.lse_data" in item["code"] or key == "position_size"
    listed = client.get("/api/packs/shelf").json()["shelf"]
    assert [(p["id"], p["added"]) for p in listed] == [(k, False) for k in shelf.PACKS]
    for key in shelf.PACKS:
        done = client.post(f"/api/packs/shelf/{key}", json={})
        assert done.status_code == 200 and not done.json()["not"], done.text
    assert all(p["added"] for p in client.get("/api/packs/shelf").json()["shelf"])
    assert sorted(t["name"] for t in client.get("/api/tools").json()["tools"]) == [
        "correlation", "gap_scan", "morning_brief", "position_size", "watchlist"]
    brief = next(p for p in listed if p["id"] == "morning_brief")
    assert brief["main"] == {"kind": "tool", "name": "morning_brief"}
    assert brief["holds"] == "Holds 1 tool."
    board = next(b for b in pins._doc()["boards"] if b["name"] == "Markets at a glance")
    assert [w["title"] for w in board["widgets"]] == ["US 10-year yield, 30 days", "US economic calendar, today and tomorrow",
                                                      "Watchlist"]
    calendar = board["widgets"][1]["pin"]
    assert calendar["since"] == calendar["args"]["args"]["start"] and "{today" not in json.dumps(calendar)
    # pressed again, what is here is kept, never doubled
    again = client.post("/api/packs/shelf/markets_board", json={}).json()
    assert again["said"] == "Nothing was added."
    # position_size needs no data: it runs here as a person runs it from the Tools tab
    sized = user_tools.run("position_size", {"account": 10000, "risk_percent": 1, "entry": 1.085, "stop": 1.08},
                           engine_url="http://127.0.0.1:1")
    assert sized["value"]["units"] == 20000 and sized["value"]["lots"] == 0.2 and sized["value"]["risk_at_this_size"] == 100.0


def test_a_board_whose_pin_needs_a_missing_tool_comes_with_its_other_widgets_and_says_which_is_left_out(
        tmp_path, monkeypatch):
    """the tool of one pin was deleted here; Export says so, the preview says so, and Add brings the board with
    the widgets that work, naming the pin left out and why."""
    client = made_here(tmp_path, monkeypatch)
    (tmp_path / "one" / "workspace" / "tools" / "last_close.py").unlink()
    exported = client.post("/api/packs/export", json={"title": "Board", "items": [{"kind": "board", "name": "b1"}]}).json()
    assert exported["left_out"] == [{"board": "Morning", "title": "AAPL closes",
                                     "why": "There is no saved tool 'last_close' to pin."}]
    fresh, ws = terminal_at(tmp_path / "fresh", monkeypatch)
    seen = fresh.post("/api/packs/read", json={"text": exported["text"]}).json()["items"][0]
    assert seen["left_out"] == [{"title": "AAPL closes", "why": "There is no saved tool 'last_close' to pin."}]
    assert seen["choice"] == "add"
    done = fresh.post("/api/packs/add", json={"text": exported["text"]}).json()
    assert done["said"] == ("Added the board Morning; without its pinned answer AAPL closes (There is no saved tool "
                            "'last_close' to pin).")
    placed = next(b for b in pins._doc()["boards"] if b["name"] == "Morning")
    assert [w["title"] for w in placed["widgets"]] == ["Coded"]
