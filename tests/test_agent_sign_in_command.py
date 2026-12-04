"""Claude's sign-in and sign-out from the rail, through the engine's own routes, against a stand-in `claude`.

A Claude Code with `claude auth login --claudeai` (2.1.100 and later) is signed in by that command: it asks for the
browser and prints its link at once, with no full-screen app and no screens to answer. `claude /login` starts the
whole app first, and Claude Code 2.1.336 opens it in the home folder on a trust screen whose first, preselected
answer is "No, exit": the engine's Enter there ended the sign-in (measured 2026-12-04 with the real 2.1.241 and
2.1.336). An older Claude Code is still signed in through /login, and that trust screen is answered "Yes"."""
import json
import os
import queue
import stat
import sys
import threading
import time

import pytest
from fastapi.testclient import TestClient

from lse_terminal.engine.server import create_app

posix_only = pytest.mark.skipif(os.name != "posix", reason="the stand-in CLI runs in a POSIX terminal")

STANDIN = r'''#!__PYTHON__
import json, os, sys, time
args = sys.argv[1:]
root = __ROOT__
flag = lambda name: os.path.exists(os.path.join(root, name))
def log(*a):
    with open(os.path.join(root, "calls"), "a") as f:
        f.write(json.dumps(list(a)) + "\n")
log(*args)
cred = os.path.join(os.path.expanduser("~"), ".claude", ".credentials.json")
def link_and_code():
    sys.stdout.write("Opening browser to sign in…\r\nIf the browser didn't open, visit: https://claude.ai/oauth/"
                     "authorize?code=true&client_id=c&response_type=code&redirect_uri=http%3A%2F%2Flocalhost%3A9"
                     "%2Fcallback&state=s\r\nPaste code here if prompted > ")
    sys.stdout.flush()
    code = sys.stdin.readline().strip()
    log("code", code)
    if code != "good#s":
        print("Couldn't log in: That code wasn't accepted.")
        sys.exit(1)
    os.makedirs(os.path.dirname(cred), exist_ok=True)
    with open(cred, "w") as f:
        json.dump({"claudeAiOauth": {"accessToken": "a", "refreshToken": "r",
                                     "expiresAt": int((time.time() + 3600) * 1000)}}, f)
    print("Login successful.")
    sys.exit(0)
if args == ["auth", "login", "--help"]:
    print("Usage: claude auth login [options]\n\nSign in to your Anthropic account\n\nOptions:\n"
          "  --claudeai       Use Claude subscription (default)" if flag("new") else
          "Usage: claude [options] [command] [prompt]\n\nClaude Code - starts an interactive session by default")
    sys.exit(0)
if args == ["auth", "login", "--claudeai"] and flag("new"):
    link_and_code()
if args == ["auth", "logout"] and flag("new"):
    if os.path.exists(cred):
        os.remove(cred)
    print("Successfully logged out from your Anthropic account.")
    sys.exit(0)
if args == ["/login"]:
    no_first = flag("no-first")
    sys.stdout.write("Quick safety check: Is this a project you created or one you trust?\r\n" +
                     ("❯ No, exit\r\n  Yes, I trust this folder\r\n" if no_first else
                      "❯ 1. Yes, I trust this folder\r\n  2. No, exit\r\n"))
    sys.stdout.flush()
    answer = sys.stdin.readline()
    log("trust", answer)
    if ("\x1b[B" in answer) != no_first:
        sys.exit(1)    # Enter landed on "No, exit", or stepped off "Yes"
    sys.stdout.write("Select login method:\r\n❯ 1. Claude account with subscription\r\n")
    sys.stdout.flush()
    log("method", sys.stdin.readline())
    link_and_code()
if args == ["/logout"]:
    if os.path.exists(cred):
        os.remove(cred)
    sys.exit(0)
sys.exit(2)
'''


@pytest.fixture()
def engine(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    cli = bin_dir / "claude"
    cli.write_text(STANDIN.replace("__PYTHON__", sys.executable).replace("__ROOT__", repr(str(tmp_path))),
                   encoding="utf-8")
    cli.chmod(cli.stat().st_mode | stat.S_IXUSR)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}/usr/bin{os.pathsep}/bin")
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("BRUE_CONNECT_HOME", str(tmp_path / "brue-connect"))
    monkeypatch.delenv("LSE_TERMINAL_HOSTED", raising=False)
    client = TestClient(create_app(), base_url="http://127.0.0.1")
    client.root = tmp_path
    client.cred = home / ".claude" / ".credentials.json"
    client.set = lambda name: (tmp_path / name).write_text("x")
    client.calls = lambda: ([json.loads(line) for line in (tmp_path / "calls").read_text().splitlines()]
                            if (tmp_path / "calls").exists() else [])
    return client


def _sign_in(client, code="good#s", limit=20.0):
    """Open the sign-in socket as the page does, answer the code box, and return what the engine said, each with
    the seconds since the socket opened."""
    said = []
    with client.websocket_connect("/api/ai/login?agent=claude",
                                  headers={"host": "127.0.0.1"}) as ws:   # the local-only guard reads Host
        inbox = queue.Queue()

        def listen():
            try:
                while True:
                    inbox.put(ws.receive_json())
            except Exception:
                return                                       # the socket closed

        threading.Thread(target=listen, daemon=True).start()
        start = time.monotonic()
        while time.monotonic() - start < limit:
            try:
                message = inbox.get(timeout=0.2)
            except queue.Empty:
                continue
            said.append((round(time.monotonic() - start, 2), message))
            if message["type"] == "code_wanted":
                ws.send_json({"type": "code", "value": code})
            if message["type"] in ("ok", "error", "missing"):
                break
    return said


def _types(said):
    return [m["type"] for _, m in said]


@posix_only
def test_a_claude_code_with_its_own_sign_in_command_is_signed_in_by_it(engine):
    engine.set("new")
    said = _sign_in(engine)
    assert _types(said)[-1] == "ok", said
    url = next(m["url"] for _, m in said if m["type"] == "url")
    assert url.startswith("https://claude.ai/oauth/authorize?") and "state=s" in url
    started = [c for c in engine.calls() if c and c[0] in ("auth", "/login")]
    assert ["auth", "login", "--help"] in started and ["auth", "login", "--claudeai"] in started
    assert ["/login"] not in started                     # no full-screen app, no screens to answer
    assert ["code", "good#s"] in engine.calls() and engine.cred.exists()


@posix_only
def test_the_command_is_asked_for_once_per_program_not_on_every_click(engine):
    engine.set("new")
    assert _types(_sign_in(engine))[-1] == "ok"
    engine.cred.unlink()
    assert _types(_sign_in(engine))[-1] == "ok"
    assert engine.calls().count(["auth", "login", "--help"]) == 1
    assert engine.calls().count(["auth", "login", "--claudeai"]) == 2


@posix_only
def test_the_status_asks_ahead_so_a_click_does_not_wait_for_it(engine):
    engine.set("new")
    assert engine.get("/api/ai/status").json()["meta"]["claude"]["installed"] is True
    for _ in range(100):
        if ["auth", "login", "--help"] in engine.calls():
            break
        time.sleep(0.05)
    assert ["auth", "login", "--help"] in engine.calls()
    _sign_in(engine)
    assert engine.calls().count(["auth", "login", "--help"]) == 1


@posix_only
def test_a_refused_code_ends_with_the_clis_own_words(engine):
    engine.set("new")
    said = _sign_in(engine, code="stale#s")
    assert _types(said)[-1] == "error"
    assert "Couldn't log in: That code wasn't accepted." in said[-1][1]["message"]
    assert not engine.cred.exists()


@posix_only
@pytest.mark.parametrize("no_first", [False, True], ids=["yes-listed-first", "no-exit-listed-first"])
def test_an_older_claude_code_signs_in_through_login_and_its_trust_screen_is_answered_yes(engine, no_first):
    if no_first:
        engine.set("no-first")
    said = _sign_in(engine)
    assert _types(said)[-1] == "ok", said
    assert ["/login"] in engine.calls() and ["auth", "login", "--claudeai"] not in engine.calls()
    trust = next(c for c in engine.calls() if c[0] == "trust")[1]
    assert ("\x1b[B" in trust) is no_first             # stepped down to "Yes" only when "No, exit" came first


@posix_only
def test_sign_out_uses_claude_codes_own_command_where_it_has_one(engine):
    engine.set("new")
    engine.cred.parent.mkdir(parents=True)
    engine.cred.write_text("{}")
    r = engine.post("/api/ai/logout", json={"agent": "claude"}).json()
    assert r["ok"] and r["signed_out"]
    assert ["auth", "logout"] in engine.calls() and ["/logout"] not in engine.calls()
    assert not engine.cred.exists()


@posix_only
def test_an_older_claude_code_is_signed_out_through_logout(engine):
    engine.cred.parent.mkdir(parents=True)
    engine.cred.write_text("{}")
    r = engine.post("/api/ai/logout", json={"agent": "claude"}).json()
    assert r["ok"] and r["signed_out"]
    assert ["/logout"] in engine.calls() and ["auth", "logout"] not in engine.calls()


SERVER = (__import__("pathlib").Path(__file__).resolve().parents[1] / "lse_terminal" / "engine" / "server.py"
          ).read_text(encoding="utf-8")


def test_the_hidden_windows_terminal_answers_the_console_hosts_question():
    """pywinpty 3.0.5's console host asks ESC [ c and holds every byte about 3 s for the answer: the sign-in link
    came at 3.37 s unanswered and 0.34 s answered (Windows 11, the real Claude Code 2.1.241, 2026-12-04)."""
    login = SERVER[SERVER.index('@app.websocket("/api/ai/login")'):SERVER.index("async def _ai_pty_windows(")]
    windows = login[login.index("from winpty import PtyProcess"):login.index("done = asyncio.Event()")]
    assert '"\\x1b[c" in s' in windows and "write_str(_DA1_REPLY)" in windows
    assert '_DA1_REPLY = "\\x1b[?61c"' in SERVER
