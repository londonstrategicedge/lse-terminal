"""The rail's sign-in for the user's own agent CLI. A sign-in is one the CLI confirms: "its helper process ended" also
happens when the helper could not start, and on Windows the hidden terminal reports no exit code at all, so a failed
`codex login` was announced as "Signed in to ChatGPT". An early exit comes with what the CLI itself said."""
from pathlib import Path

SERVER = (Path(__file__).resolve().parents[1] / "lse_terminal" / "engine" / "server.py").read_text(encoding="utf-8")
LOGIN = SERVER[SERVER.index('@app.websocket("/api/ai/login")'):SERVER.index("async def _ai_pty_windows(")]


def test_chatgpt_is_signed_in_when_codex_says_so_not_when_its_helper_ended():
    check = LOGIN[LOGIN.index("def logged_in_now():"):LOGIN.index("async def pump():")]
    assert "return exit_ok()" not in check
    assert '_authed_cache.pop("codex", None)' in check and '_agent_authed("codex") is True' in check


def test_an_early_exit_is_reported_with_the_clis_own_words_and_the_wait_is_half_an_hour():
    assert "the sign-in flow ended without completing" not in LOGIN
    assert "It said: {said}" in LOGIN and 'state["said"] = buf[-2000:]' in LOGIN
    assert "for _ in range(7200):" in LOGIN and "range(1200)" not in LOGIN


def test_the_status_is_asked_afresh_however_a_sign_in_ends():
    tail = LOGIN[LOGIN.index("await done.wait()"):]
    assert tail.index("_authed_cache.clear()") < tail.index('if (agent == "claude" and cred_backup is not None')
