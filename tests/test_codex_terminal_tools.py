"""ChatGPT (Codex) and the Terminal's own tools. `codex exec` runs with approval policy "never", and refuses a tool call
that "requires approval": with Codex's defaults every call of the Terminal's tools was refused (0.172.0 and 0.173.0,
2026-12-04). The engine approves its own server's tools ahead, and asks the user itself, with the chat's Allow/Deny
card, before a tool that runs code the agent wrote, unless the level is Full auto."""
from pathlib import Path

SERVER = (Path(__file__).resolve().parents[1] / "lse_terminal" / "engine" / "server.py").read_text(encoding="utf-8")
TURN = SERVER[SERVER.index('async def run_turn(text, model="", effort=""):'):SERVER.index("async def flush_mcp_changes():")]


def test_codex_is_told_that_the_terminals_own_tools_need_no_approval_from_it():
    override = "'mcp_servers.lse_terminal.'\n" + " " * 31 + "'default_tools_approval_mode=\"approve\"'"
    assert override in TURN
    # one server's tools, nothing of Codex's own: its sandbox and its approval of commands and edits are not named
    assert "approval_policy" not in TURN and "approvals_reviewer" not in TURN
    assert "dangerously-bypass" not in TURN


def test_a_tool_that_runs_the_agents_code_asks_the_user_first_in_a_codex_chat():
    door = SERVER[SERVER.index('@app.post("/api/ai/tool-run")'):SERVER.index("def _pdf_text(")]
    assert door.index("_code_tool_consent(body.name") < door.index("_tool_dispatch(body.name")
    for tool in ("run_python", "run_backtest", "run_montecarlo", "run_walkforward", "run_ml_blueprint"):
        assert f'"{tool}"' in door
    consent = door[door.index("def _code_tool_consent("):]
    assert 'ch.get("agent") != "codex"' in consent            # Claude Code asks through its own approver
    assert '.get("autonomy", "ask") == "full"' in consent      # Full auto is the user's standing yes
    assert "/api/ai/approve-request" in consent and "HTTPException(403" in consent


def test_codex_tool_calls_are_shown_and_a_later_turns_card_keeps_its_own_place():
    parse = SERVER[SERVER.index("def codex_card_id(item):"):SERVER.index("def screen_note():")]
    assert 'it == "mcp_tool_call"' in parse and 'item.get("type") == "mcp_tool_call"' in parse
    assert "state['turns']" in parse and 'str(item.get("id", ""))' not in parse
    assert 'state["turns"] += 1' in TURN
