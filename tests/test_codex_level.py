"""ChatGPT's thinking level: the levels come from Codex's own list of models, and a chosen level reaches Codex as one
config override for the turn."""
from pathlib import Path

from lse_terminal.engine import agent_models as models

CATALOGUE = {"models": [
    {"slug": "gpt-a", "display_name": "GPT A", "priority": 1, "default_reasoning_level": "low",
     "supported_reasoning_levels": [{"effort": "low"}, {"effort": "high"}, {"effort": "ultra"}, {"effort": "low"},
                                    {"effort": "not a level"}, "high", {"effort": 7}]},
    {"slug": "gpt-b", "display_name": "GPT B", "priority": 2, "default_reasoning_level": "max",
     "supported_reasoning_levels": [{"effort": "low"}]},
    {"slug": "gpt-c", "display_name": "GPT C", "priority": 3},
]}


def test_each_listed_model_carries_its_own_levels_and_the_one_it_takes_unasked():
    a, b, c = models.parse_codex(CATALOGUE)
    assert a["levels"] == ["low", "high", "ultra"] and a["level"] == "low"
    assert b["levels"] == ["low"] and "level" not in b       # a usual level it does not list is not claimed
    assert "levels" not in c and "level" not in c


def test_a_level_is_one_config_override_and_nothing_else_rides_in_on_it():
    assert models.codex_level_args("ultra") == ["-c", 'model_reasoning_effort="ultra"']
    for bad in ("", None, "High", 'x" -c sandbox_mode="danger-full-access', "a", "low high", 3):
        assert models.codex_level_args(bad) == []


def test_a_turn_hands_codex_the_level_the_page_sent():
    source = (Path(models.__file__).parent / "server.py").read_text(encoding="utf-8")
    turn = source[source.index("async def run_turn(text, model=\"\", effort=\"\"):"):]
    assert 'if agent == "codex":' in turn and "argv += CODEX_REASONING_ARGS + codex_level_args(effort)" in turn


def test_codex_is_asked_for_its_reasoning_and_the_engine_hands_it_on():
    assert models.CODEX_REASONING_ARGS == ["-c", 'model_reasoning_summary="detailed"']
    source = (Path(models.__file__).parent / "server.py").read_text(encoding="utf-8")
    parse = source[source.index("async def parse_codex_json(line):"):source.index("def screen_note():")]
    assert 'it == "reasoning"' in parse and '"type": "thinking"' in parse


def test_the_level_is_a_sandbox_for_codex_and_full_auto_is_full_control():
    assert models.codex_sandbox_args("ask") == []
    assert models.codex_sandbox_args("edits") == ["-c", 'sandbox_mode="workspace-write"']
    assert models.codex_sandbox_args("full") == ["-c", 'sandbox_mode="danger-full-access"']
    assert models.codex_sandbox_args("anything else") == []
    # the Windows setting leaves the sandbox runner out at every level
    for level in ("ask", "edits", "full"):
        assert models.codex_sandbox_args(level, True) == ["-c", 'sandbox_mode="danger-full-access"']
    source = (Path(models.__file__).parent / "server.py").read_text(encoding="utf-8")
    turn = source[source.index("async def run_turn(text, model=\"\", effort=\"\"):"):]
    assert 'argv += codex_sandbox_args(' in turn and 'state["autonomy"],' in turn

