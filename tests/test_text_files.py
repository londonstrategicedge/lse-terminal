"""The engine's text is UTF-8 on every machine, whatever its code page.

On Windows a text file opened with no encoding is in the machine's code page (cp1252 in western Europe and the US).
The push of the agents' workspace died writing GUIDE.md, whose "→" cp1252 cannot hold, so the agents' CLAUDE.md,
AGENTS.md, GEMINI.md and QWEN.md were never rewritten. The guards: a scan of the engine for text opened, read, written or taken from a child with
no encoding named; the push itself in a child whose locale is ASCII, which refuses every character cp1252 refuses and
more; a file an older engine wrote in cp1252 is still read whole; a file that cannot be written leaves the others
current.
"""
import ast
import json
import locale
import os
import subprocess
import sys
import urllib.request
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

TREE = Path(__file__).resolve().parents[1]
TEXT_MODE = set("rwaxt+")
CHILD_CALLS = {"run", "Popen", "check_output", "check_call", "call"}
TEMP_FILES = {"NamedTemporaryFile", "TemporaryFile", "SpooledTemporaryFile"}
LOG_FILES = {"FileHandler", "RotatingFileHandler", "TimedRotatingFileHandler", "WatchedFileHandler"}
OLD_WORDS = "Réduire le risque après 14:00, à 0,5 % du compte.\n"


def _mode(node, index):
    for keyword in node.keywords:
        if keyword.arg == "mode":
            return keyword.value
    return node.args[index] if len(node.args) > index else None


def _text(mode, unset):
    """Whether a mode opens text: `unset` when none is given; a mode computed at run time is not judged."""
    if mode is None:
        return unset
    if isinstance(mode, ast.Constant) and isinstance(mode.value, str):
        return "b" not in mode.value and set(mode.value) <= TEXT_MODE
    return False


def unnamed(tree):
    """Each call that reads, writes or takes text from a child with the machine's own encoding."""
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or any(k.arg == "encoding" for k in node.keywords):
            continue
        func = node.func
        name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
        owner = func.value.id if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) else ""
        if isinstance(func, ast.Attribute) and name in ("read_text", "write_text"):
            hit = True
        elif name == "open" and (isinstance(func, ast.Name) or owner in ("io", "codecs")):
            hit = _text(_mode(node, 1), True)
        elif name == "open" and owner not in ("os", "webbrowser"):    # a path's own open(): its mode comes first
            hit = _text(_mode(node, 0), True)
        elif name == "fdopen":
            hit = _text(_mode(node, 1), True)
        elif name in TEMP_FILES:
            hit = _text(_mode(node, 0), False)                        # their default is w+b
        elif name in CHILD_CALLS:
            hit = any(k.arg in ("text", "universal_newlines") and getattr(k.value, "value", False) is True
                      for k in node.keywords)
        else:
            hit = name in LOG_FILES or (owner == "os" and name == "popen")
        if hit:
            yield node, name


def test_the_scan_finds_each_kind_it_guards():
    found = (
        'p.write_text(s)\n'
        'p.read_text()\n'
        'open(f)\n'
        'open(f, "a")\n'
        'io.open(f, mode="w")\n'
        'p.open()\n'
        'p.open("w")\n'
        'os.fdopen(fd, "w")\n'
        'subprocess.run(argv, capture_output=True, text=True)\n'
        '_sp.Popen(argv, stdout=PIPE, universal_newlines=True)\n'
        'tempfile.NamedTemporaryFile("w")\n'
        'logging.FileHandler(f)\n'
        'os.popen(cmd)\n')
    assert [name for _, name in unnamed(ast.parse(found))] == [
        "write_text", "read_text", "open", "open", "open", "open", "open", "fdopen", "run", "Popen",
        "NamedTemporaryFile", "FileHandler", "popen"]
    fine = (
        'p.write_text(s, encoding="utf-8")\n'
        'p.read_text(encoding="utf-8")\n'
        'open(f, "rb")\n'
        'p.open("wb")\n'
        'webbrowser.open(url)\n'
        'opener.open(req, timeout=5)\n'
        'os.open(f, os.O_RDONLY)\n'
        'tempfile.NamedTemporaryFile(delete=False)\n'
        'subprocess.run(argv, capture_output=True)\n'
        'subprocess.run(argv, text=True, encoding="utf-8", errors="replace")\n'
        '_read_text(p)\n')
    assert not list(unnamed(ast.parse(fine)))


def test_the_engine_names_an_encoding_for_all_its_text():
    found = []
    for path in sorted((TREE / "lse_terminal").rglob("*.py")):
        source = path.read_text(encoding="utf-8")
        for node, name in unnamed(ast.parse(source)):
            call = " ".join((ast.get_source_segment(source, node) or name).split())
            found.append(f"{path.relative_to(TREE).as_posix()}:{node.lineno}: {call[:110]}")
    assert not found, "text in the machine's code page (cp1252 on Windows):\n" + "\n".join(found)


# The push, in a child whose code page is ASCII: Python's UTF-8 mode and its coercion of the C locale are both off,
# so a text file opened with no encoding there refuses "→" as Windows' cp1252 does.
PUSH = r'''
import json, os, sys, urllib.request
from pathlib import Path

def offline(*args, **kwargs):
    raise OSError("offline")
urllib.request.urlopen = offline

from fastapi.testclient import TestClient
from lse_terminal.engine import server

ai = Path(os.environ["LSE_TERMINAL_CONFIG_DIR"]) / "ai-workspace"
ai.mkdir(parents=True, exist_ok=True)
(ai / "USER.md").write_bytes("Keep the stop 20 pips away → always.\n".encode("utf-8"))
client = TestClient(server.create_app(), base_url="http://127.0.0.1:7787", raise_server_exceptions=False)
client.headers["Origin"] = "http://127.0.0.1:7787"
pushed = client.post("/api/ai/workspace", json={
    "script": "# long above the 20 bar mean → out below it\ntrades = []\n",
    "provider": "lse", "symbol": "EURUSD", "timeframe": "1h", "view": "MARKETS › FOREX"})
shown = client.get("/api/ai/instructions")
print(json.dumps({"pushed": pushed.status_code, "shown": shown.status_code,
                  "user": [f["content"] for f in shown.json()["files"] if f["name"] == "USER.md"] if shown.status_code == 200 else None}))
'''


def test_the_agents_files_are_written_whole_where_the_code_page_is_narrow(tmp_path):
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("LC_", "LANG", "PYTHONUTF8", "PYTHONIOENCODING", "LSE_"))}
    env.update(LC_ALL="C", LANG="C", PYTHONUTF8="0", PYTHONCOERCECLOCALE="0", PYTHONPATH=str(TREE),
               HOME=str(tmp_path / "home"), CODEX_HOME=str(tmp_path / "home" / ".codex"),
               LSE_TERMINAL_CONFIG_DIR=str(tmp_path / "config"))
    narrow = subprocess.run([sys.executable, "-c", "import locale; print(locale.getpreferredencoding(False))"],
                            env=env, capture_output=True, text=True, encoding="utf-8", check=True).stdout.strip()
    if narrow.lower().replace("-", "") == "utf8":
        pytest.skip(f"this Python reads and writes UTF-8 whatever the locale ({narrow})")
    script = tmp_path / "push.py"          # a file: a command line in the C locale cannot carry "→"
    script.write_text(PUSH, encoding="utf-8")
    done = subprocess.run([sys.executable, str(script)], env=env, cwd=tmp_path, capture_output=True,
                          encoding="utf-8", errors="replace", timeout=180)
    assert done.returncode == 0, done.stderr[-4000:]
    answer = json.loads(done.stdout.strip().splitlines()[-1])
    assert (answer["pushed"], answer["shown"]) == (200, 200), (narrow, done.stderr[-4000:])
    assert answer["user"] == ["Keep the stop 20 pips away → always.\n"]
    ai = tmp_path / "config" / "ai-workspace"
    assert "→" in (ai / "GUIDE.md").read_text(encoding="utf-8")
    for name in ("LSE-TERMINAL.md", "CLAUDE.md", "AGENTS.md", "GEMINI.md", "QWEN.md"):
        assert "Keep the stop 20 pips away → always." in (ai / name).read_text(encoding="utf-8"), name
    assert (ai / "strategy.py").read_text(encoding="utf-8").startswith("# long above the 20 bar mean → out below it")
    assert json.loads((ai / "context.json").read_text(encoding="utf-8"))["view"] == "MARKETS › FOREX"
    runner = (ai / "backtest.py").read_text(encoding="utf-8")
    assert 'open("context.json", encoding="utf-8")' in runner and 'open("strategy.py", encoding="utf-8")' in runner


def western_windows(monkeypatch):
    """The code page of a user's Windows in western Europe or the US."""
    for name in ("getencoding", "getpreferredencoding"):
        if hasattr(locale, name):
            monkeypatch.setattr(locale, name, lambda *args: "cp1252")


@pytest.fixture
def engine(tmp_path, monkeypatch):
    from lse_terminal.engine import server

    def offline(*args, **kwargs):
        raise OSError("offline")
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path))
    monkeypatch.delenv("LSE_TERMINAL_HOSTED", raising=False)
    monkeypatch.setattr(urllib.request, "urlopen", offline)
    western_windows(monkeypatch)
    ai = tmp_path / "ai-workspace"
    ai.mkdir()

    def start():
        client = TestClient(server.create_app(), base_url="http://127.0.0.1:7787")
        client.headers["Origin"] = "http://127.0.0.1:7787"
        return client
    return start, ai


def test_a_file_an_older_engine_wrote_in_the_code_page_is_read_whole(tmp_path, monkeypatch):
    from lse_terminal.textfiles import read_text
    western_windows(monkeypatch)
    old = tmp_path / "old.md"
    old.write_bytes(OLD_WORDS.encode("cp1252"))
    assert read_text(old) == OLD_WORDS
    new = tmp_path / "new.md"
    new.write_text(OLD_WORDS + "→\n", encoding="utf-8")
    assert read_text(new) == OLD_WORDS + "→\n"


def test_the_users_instructions_from_an_older_engine_reach_the_agents_whole(engine):
    start, ai = engine
    (ai / "USER.md").write_bytes(OLD_WORDS.encode("cp1252"))
    client = start()
    shown = {f["name"]: f["content"] for f in client.get("/api/ai/instructions").json()["files"]}
    assert shown["USER.md"] == OLD_WORDS
    assert client.post("/api/ai/workspace", json={"script": "trades = []\n"}).status_code == 200
    for name in ("CLAUDE.md", "AGENTS.md", "GEMINI.md", "QWEN.md"):
        assert OLD_WORDS.strip() in (ai / name).read_text(encoding="utf-8"), name
    # saved again from the panel, it is UTF-8 from then on
    assert client.post("/api/ai/instructions", json={"name": "USER.md", "content": OLD_WORDS + "→\n"}).status_code == 200
    assert (ai / "USER.md").read_bytes() == (OLD_WORDS + "→\n").encode("utf-8")


def test_a_file_that_cannot_be_written_leaves_the_others_current(engine):
    start, ai = engine
    (ai / "CLAUDE.md").mkdir()             # where a file is expected, something that cannot be written as one
    client = start()
    with pytest.raises(OSError):
        client.post("/api/ai/workspace", json={"script": "trades = []\n", "symbol": "GBPUSD"})
    for name in ("LSE-TERMINAL.md", "AGENTS.md", "GEMINI.md", "QWEN.md", "GUIDE.md"):
        assert (ai / name).is_file(), name
    assert "→" in (ai / "GUIDE.md").read_text(encoding="utf-8")
    assert json.loads((ai / "context.json").read_text(encoding="utf-8"))["symbol"] == "GBPUSD"
