"""The models the user's own agent CLI offers, asked of the CLI itself.

The panel's model menu used to be a list typed into the page. Providers ship
models more often than this app ships builds, so the list aged: the newest
models were missing and a row could name one the provider had withdrawn. Each
CLI already knows what its account can run, so this module asks it.

- Codex prints its catalogue as JSON (`codex debug models`), refreshed from
  OpenAI for the signed-in account. The same catalogue is kept in
  `models_cache.json` under the Codex home, and is read when the command
  cannot be run.
- Claude Code answers the `initialize` control request of its stream-json
  mode with its own model menu, and with the models that need a newer Claude
  Code. No prompt is sent and nothing is spent.

A CLI lists only the models it knows. One that is behind its provider's
newest release cannot offer the newest models, and does not reliably say so,
so the answer also carries the CLI's own version beside the newest published
one (the npm registry's `latest`, where both CLIs are published), and the
menu tells the user when an update is waiting.

Nothing here raises. A CLI that is missing, slow, signed out or changed gives
`{"ok": False, ...}` and the page keeps its built-in list.
"""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import threading
import time
import urllib.request
from pathlib import Path

# A listing is a menu, not a turn: it must never hold the panel up.
TIMEOUT = 12.0

# A model id goes into the CLI's argv on the next turn, so only plain names
# are passed on: letters, digits and the punctuation the providers use
# ("gpt-6.1-terra", "opus[1m]", "claude-fable-5-2").
_ID_OK = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/@\[\]-]{0,99}$")
_LEVEL_OK = re.compile(r"^[a-z]{2,12}$")

_INIT = json.dumps({"type": "control_request", "request_id": "lse-models",
                    "request": {"subtype": "initialize"}}) + "\n"

_CLAUDE_FLAGS = ["-p", "--input-format", "stream-json",
                 "--output-format", "stream-json", "--verbose"]

# Where each CLI is published, what the user calls it, and how it updates
# itself. `claude update` and `codex update` are the CLIs' own commands.
CLI = {
    "claude": {"package": "@anthropic-ai/claude-code", "name": "Claude Code",
               "update": "claude update"},
    "codex": {"package": "@openai/codex", "name": "Codex",
              "update": "codex update"},
}
_LATEST_TTL_OK = 6 * 3600   # releases come daily at most
_LATEST_TTL_FAIL = 600      # offline: do not wait on the registry every time
_latest_cache: dict = {}

DEFAULT_ROW = {
    "claude": {"id": "", "name": "Default (recommended)",
               "desc": "Whatever your plan uses out of the box"},
    "codex": {"id": "", "name": "Default (recommended)",
              "desc": "Codex picks the model for you"},
}


def _text(value, cap: int) -> str:
    return " ".join(str(value or "").split())[:cap]


def _fail(agent: str, error: str) -> dict:
    return {"ok": False, "agent": agent, "source": "", "models": [],
            "unavailable": [], "error": _text(error, 300)}


def _kill(proc) -> None:
    try:
        if os.name == "posix":
            os.killpg(proc.pid, signal.SIGKILL)
        else:
            proc.kill()
    except (OSError, ProcessLookupError):
        pass


def _run(argv, stdin_text, env, cwd, timeout):
    """Run a CLI to its end and return (exit code, stdout, stderr).

    Its own process group on POSIX, so a timeout takes the children with it;
    no console window on Windows, where the engine has none to share.
    """
    extra = ({"start_new_session": True} if os.name == "posix" else
             {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)})
    proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, env=env, cwd=cwd, **extra)
    try:
        out, err = proc.communicate((stdin_text or "").encode("utf-8"),
                                    timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill(proc)
        try:
            proc.communicate(timeout=2)
        except (subprocess.TimeoutExpired, OSError, ValueError):
            pass
        raise
    return (proc.returncode, out.decode("utf-8", "replace"),
            err.decode("utf-8", "replace"))


# ── Codex ────────────────────────────────────────────────────────────────

def parse_codex(doc) -> list[dict]:
    """The rows of Codex's own picker, in its order.

    `visibility: "list"` marks the models Codex shows; the others are its
    internal ones (review, reserve). `priority` is the picker's order.
    """
    models = doc.get("models") if isinstance(doc, dict) else doc
    found = []
    for model in models if isinstance(models, list) else []:
        if not isinstance(model, dict):
            continue
        if model.get("visibility", "list") != "list":
            continue
        slug = str(model.get("slug") or "").strip()
        if not _ID_OK.match(slug):
            continue
        priority = model.get("priority")
        if isinstance(priority, bool) or not isinstance(priority, (int, float)):
            priority = float("inf")
        row = {
            "id": slug,
            "name": _text(model.get("display_name"), 80) or slug,
            "desc": _text(model.get("description"), 200),
        }
        # How hard the model can be asked to think, in Codex's own words for
        # each level, and the level it takes when none is named.
        levels = []
        for level in model.get("supported_reasoning_levels") or []:
            effort = level.get("effort") if isinstance(level, dict) else None
            if isinstance(effort, str) and _LEVEL_OK.match(effort) and effort not in levels:
                levels.append(effort)
        if levels:
            row["levels"] = levels[:8]
            usual = model.get("default_reasoning_level")
            if isinstance(usual, str) and usual in levels:
                row["level"] = usual
        found.append((priority, len(found), row))
    found.sort(key=lambda item: (item[0], item[1]))
    rows, seen = [], set()
    for _priority, _order, row in found:
        if row["id"] not in seen:
            seen.add(row["id"])
            rows.append(row)
    return rows


def _codex_home(env) -> Path:
    home = (env or os.environ).get("CODEX_HOME")
    return Path(home).expanduser() if home else Path.home() / ".codex"


def codex_level_args(effort) -> list[str]:
    """What tells Codex how hard to think for one turn: a config override,
    valid on `exec` and on `exec resume`. A level is lowercase letters only,
    so nothing else can ride in on it; anything else names no level."""
    if isinstance(effort, str) and _LEVEL_OK.match(effort):
        return ["-c", f'model_reasoning_effort="{effort}"']
    return []


# Codex says nothing of its reasoning in `exec --json` unless summaries are
# asked for; asked, it sends a `reasoning` item between the things it does
# (seen 2026-12-03 on 0.172: "**Checking primary sources**").
CODEX_REASONING_ARGS = ["-c", 'model_reasoning_summary="detailed"']


def codex_sandbox_args(level, full_access=False) -> list[str]:
    """What the rail's level means for Codex's OWN shell commands and file
    edits. `codex exec` cannot stop and ask, so each level is a sandbox:
    Ask reads only (Codex's default under exec; the terminal's own
    code-running tools ask through the chat's card), Auto-edit may write
    inside the folder it works in, and Full auto has the machine as the user
    has it, after confirmation in the UI. `full_access` is the Windows setting that leaves OpenAI's
    sandbox runner out at every level, where that runner hangs."""
    if level == "full" or full_access:
        return ["-c", 'sandbox_mode="danger-full-access"']
    if level == "edits":
        return ["-c", 'sandbox_mode="workspace-write"']
    return []


def codex_models(argv, *, env=None, cwd=None, timeout=TIMEOUT, run=_run) -> dict:
    error = ""
    try:
        code, out, err = run(list(argv) + ["debug", "models"], None, env, cwd,
                             timeout)
        try:
            rows = parse_codex(json.loads(out))
        except ValueError:
            rows = []
        if rows:
            return {"ok": True, "agent": "codex", "source": "cli",
                    "models": [dict(DEFAULT_ROW["codex"])] + rows,
                    "unavailable": [], "error": ""}
        error = (err or out or f"codex debug models exited {code}").strip()[-300:]
    except subprocess.TimeoutExpired:
        error = "codex did not answer in time"
    except OSError as exc:
        error = f"could not start codex: {exc}"
    # An older Codex has no `debug models`; every Codex that has run a turn
    # keeps the catalogue it last fetched.
    try:
        cache = json.loads((_codex_home(env) / "models_cache.json")
                           .read_text(encoding="utf-8"))
        rows = parse_codex(cache)
    except (OSError, ValueError):
        rows = []
    if rows:
        return {"ok": True, "agent": "codex", "source": "cache",
                "models": [dict(DEFAULT_ROW["codex"])] + rows,
                "unavailable": [], "error": ""}
    return _fail("codex", error or "codex listed no models")


# ── Claude Code ──────────────────────────────────────────────────────────

def parse_claude(response) -> tuple[list[dict], list[dict]]:
    """Claude Code's menu and its update-gated models, from the inner
    `response` of the handshake's control_response."""
    if not isinstance(response, dict):
        return [], []
    def listed(key):
        value = response.get(key)
        return value if isinstance(value, list) else []

    rows, seen = [], set()
    for model in listed("models"):
        if not isinstance(model, dict):
            continue
        value = str(model.get("value") or "").strip()
        if not _ID_OK.match(value):
            continue  # no value, or not a plain model name
        # "default" is Claude Code's word for "no --model flag".
        model_id = "" if value == "default" else value
        if model_id in seen:
            continue
        seen.add(model_id)
        rows.append({"id": model_id,
                     "name": _text(model.get("displayName"), 80) or value,
                     "desc": _text(model.get("description"), 200)})
    # Claude Code can list two models under one display name (a pinned
    # version beside the family row); the id tells them apart.
    names = [row["name"] for row in rows]
    for row in rows:
        if row["id"] and names.count(row["name"]) > 1:
            row["name"] = _text(f"{row['name']} ({row['id']})", 80)
    unavailable = []
    for model in listed("unavailable_models"):
        if not isinstance(model, dict):
            continue
        name = _text(model.get("displayName"), 80)
        if name.endswith(" (disabled)"):
            name = name[: -len(" (disabled)")]
        if name:
            unavailable.append({"name": name,
                                "desc": _text(model.get("description"), 200)})
    return rows, unavailable


def _claude_response(stdout: str):
    for line in stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            frame = json.loads(line)
        except ValueError:
            continue
        if not isinstance(frame, dict) or frame.get("type") != "control_response":
            continue
        outer = frame.get("response")
        if isinstance(outer, dict) and isinstance(outer.get("response"), dict):
            return outer["response"]
    return None


def claude_models(argv, *, env=None, cwd=None, account_args=(),
                  timeout=TIMEOUT, run=_run) -> dict:
    error = ""
    # --strict-mcp-config: a menu must not start the user's MCP servers. A
    # Claude Code that does not know the flag exits at once, and the bare
    # form is tried.
    for extra in (["--strict-mcp-config"], []):
        try:
            code, out, err = run(list(argv) + _CLAUDE_FLAGS + list(account_args)
                                 + extra, _INIT, env, cwd, timeout)
        except subprocess.TimeoutExpired:
            return _fail("claude", "claude did not answer in time")
        except OSError as exc:
            return _fail("claude", f"could not start claude: {exc}")
        rows, unavailable = parse_claude(_claude_response(out))
        if rows:
            if not any(row["id"] == "" for row in rows):
                rows.insert(0, dict(DEFAULT_ROW["claude"]))
            return {"ok": True, "agent": "claude", "source": "cli",
                    "models": rows, "unavailable": unavailable, "error": ""}
        error = (err or out or f"claude exited {code}").strip()[-300:]
    return _fail("claude", error or "claude listed no models")


# ── Claude Code's own sign-in command ────────────────────────────────────
# `claude auth login --claudeai` (Claude Code 2.1.100 and later) asks for the
# browser and prints the link together, about 0.3 s after it starts, with no
# full-screen app, no trust screen and no login-method picker; with a
# credential present it leaves that file alone until a new sign-in completes.
# `claude /login` starts the whole app in the home folder first and prints
# its link 3 s after asking for the browser, and Claude Code 2.1.336 opens it
# on a trust screen whose preselected answer is "No, exit" (measured
# 2026-12-04: 2.1.241 and 2.1.336, Linux and Windows). Older releases have no
# `auth` command (2.1.0) or one without `--claudeai` (2.1.50): they keep
# `/login`. Asked with `--help`, which every release answers without starting
# a session (one without `auth` prints its main help instead). The same
# releases have `claude auth logout`.

_AUTH_LOGIN = {}             # program files -> has `auth login --claudeai`
_AUTH_LOGIN_LOCK = threading.Lock()


def _program_key(argv):
    """The files that make up this program as it is now, so an updated CLI
    is asked again: every argument that names an existing file, with its
    size and time (a symlink is followed to the version it points at)."""
    parts = []
    for arg in argv:
        try:
            path = Path(arg)
            if path.is_file():
                real = path.resolve()
                st = real.stat()
                parts.append((str(real), st.st_size, st.st_mtime_ns))
        except (OSError, ValueError):
            continue
    return tuple(parts)


def claude_auth_login(argv, *, env=None, cwd=None, run=_run) -> bool:
    """Does this Claude Code have `claude auth login --claudeai`? Asked once
    per program file; a CLI that cannot be asked counts as no, and is asked
    again next time."""
    key = _program_key(argv)
    with _AUTH_LOGIN_LOCK:
        if key and key in _AUTH_LOGIN:
            return _AUTH_LOGIN[key]
        try:
            _, out, err = run(list(argv) + ["auth", "login", "--help"], "", env, cwd, 20)
        except (OSError, subprocess.SubprocessError, ValueError):
            return False
        text = out + err
        found = "auth login" in text and "--claudeai" in text
        if key:
            _AUTH_LOGIN[key] = found
        return found


# ── Is the CLI itself current? ───────────────────────────────────────────

_VERSION = re.compile(r"(\d+)\.(\d+)\.(\d+)")


def _version(text) -> str:
    match = _VERSION.search(str(text or ""))
    return match.group(0) if match else ""


def _newer(latest: str, installed: str) -> bool:
    a, b = _VERSION.search(latest or ""), _VERSION.search(installed or "")
    if not a or not b:
        return False
    return tuple(map(int, a.groups())) > tuple(map(int, b.groups()))


def installed_version(argv, *, env=None, cwd=None, run=_run) -> str:
    """`claude --version` prints "2.1.241 (Claude Code)", `codex --version`
    "codex-cli 0.144.6": the first x.y.z is the version."""
    try:
        _code, out, err = run(list(argv) + ["--version"], None, env, cwd, 8)
    except (subprocess.TimeoutExpired, OSError):
        return ""
    return _version(out) or _version(err)


# ── Claude's thinking, shown as it comes ─────────────────────────────────
# In print mode Claude Code empties every thinking block (it sets the API's
# thinking display to "omitted" for a non-interactive session unless told
# otherwise) and, without --include-partial-messages, sends nothing until a
# whole message is written: at a high effort the chat showed "Thinking..."
# for minutes. `--thinking-display summarized` asks for the API's thinking
# summaries and `--include-partial-messages` streams them, chunk by chunk,
# before the answer (2026-12-04, a real turn: 8 thinking chunks, then the
# text). The option is in 2.1.100, 2.1.218 and 2.1.336 and not in 2.1.0,
# 2.1.50 or 2.1.75; it is not in `--help`, and `--version` prints the version
# past an unknown option, so the version is what decides.

THINKING_STREAM_FROM = "2.1.100"
CLAUDE_THINKING_ARGS = ["--include-partial-messages", "--thinking-display", "summarized"]
_THINKING = {}               # program files -> streams its thinking


def remember_claude_version(argv, version) -> None:
    """What a version read elsewhere (the model menu's `--version`) says of
    CLAUDE_THINKING_ARGS, kept for this program file: no second start."""
    key = _program_key(argv)
    if key and _VERSION.search(version or ""):
        _THINKING[key] = not _newer(THINKING_STREAM_FROM, version)


def claude_thinking_known(argv):
    """True or False when this program file's version is known, else None.
    A turn asks only this, so it never starts the CLI an extra time (a
    stand-in or a slow first start would run inside the turn)."""
    key = _program_key(argv)
    return _THINKING.get(key) if key else None


def claude_streams_thinking(argv, *, env=None, cwd=None, run=_run) -> bool:
    """Does this Claude Code take CLAUDE_THINKING_ARGS? Asked once per
    program file, in the background (the status route); a version that
    cannot be read counts as no and is asked again next time."""
    known = claude_thinking_known(argv)
    if known is not None:
        return known
    version = installed_version(argv, env=env, cwd=cwd, run=run)
    if not version:
        return False
    remember_claude_version(argv, version)
    return not _newer(THINKING_STREAM_FROM, version)


def _fetch_latest(package: str) -> str:
    """The newest published version: one small GET to the registry the CLIs
    are installed from. It carries nothing about the user."""
    request = urllib.request.Request(
        f"https://registry.npmjs.org/{package}/latest",
        headers={"User-Agent": "lse-terminal", "Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=4) as response:
        return _version(json.loads(response.read(200_000)).get("version"))


def latest_version(agent: str, *, fetch=None, now=time.time) -> str:
    package = (CLI.get(agent) or {}).get("package")
    if not package:
        return ""
    cached = _latest_cache.get(agent)
    if cached and now() - cached[0] < (_LATEST_TTL_OK if cached[1] else _LATEST_TTL_FAIL):
        return cached[1]
    try:
        version = (fetch or _fetch_latest)(package)
    except Exception:  # offline, blocked, changed: no verdict, never an error
        version = ""
    _latest_cache[agent] = (now(), version)
    return version


def cli_state(agent: str, argv, *, env=None, cwd=None, run=_run, fetch=None) -> dict:
    """The installed CLI's version beside the newest published one."""
    info = CLI.get(agent) or {}
    installed = installed_version(argv, env=env, cwd=cwd, run=run)
    latest = latest_version(agent, fetch=fetch) if installed else ""
    return {"name": info.get("name", agent), "installed": installed,
            "latest": latest, "outdated": _newer(latest, installed),
            "update": info.get("update", "")}


# ── Bringing the CLI up to date ──────────────────────────────────────────

# Each CLI updates itself with its own command, which knows how it was
# installed (npm, the native installer, a standalone package). Both were run
# with their input closed, from old versions: no question asked, a few
# seconds, exit 0.
UPDATE_TIMEOUT = 300.0
_ANSI = re.compile(r"\x1b\[[0-9;?]*[a-zA-Z]")


def update_cli(agent: str, argv, *, env=None, cwd=None, run=_run,
               timeout=UPDATE_TIMEOUT) -> dict:
    """Run `<cli> update` unattended. `changed` says whether the version
    moved; a CLI its updater leaves where it is counts as ok, unchanged."""
    out = {"ok": False, "changed": False, "before": "", "after": "",
           "error": "", "output": ""}
    if agent not in CLI:
        out["error"] = "this provider has no updater"
        return out
    out["before"] = out["after"] = installed_version(argv, env=env, cwd=cwd, run=run)
    try:
        code, stdout, stderr = run(list(argv) + ["update"], None, env, cwd, timeout)
    except subprocess.TimeoutExpired:
        out["error"] = "the update did not finish in time"
        return out
    except OSError as exc:
        out["error"] = f"could not start the update: {exc}"
        return out
    text = _ANSI.sub("", (stdout or "") + "\n" + (stderr or ""))
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    out["output"] = "\n".join(lines)[-600:]
    out["after"] = installed_version(argv, env=env, cwd=cwd, run=run) or out["before"]
    out["changed"] = _newer(out["after"], out["before"])
    if code == 0:
        out["ok"] = True
    else:
        # The updater's last line names the command that failed, not why;
        # the why is a few lines up, in npm's words.
        low = text.lower()
        why = ""
        if "eacces" in low or "eperm" in low:
            why = "no permission to write where it is installed"
        elif any(word in low for word in ("enotfound", "etimedout", "econnrefused",
                                          "econnreset", "eai_again", "network")):
            why = "the download could not be reached"
        last = lines[-1] if lines else f"the update exited {code}"
        out["error"] = _text(f"{why} ({last})" if why else last, 300)
    return out


# ── Entry ────────────────────────────────────────────────────────────────

def list_models(agent: str, argv, *, env=None, cwd=None, account_args=(),
                timeout=TIMEOUT) -> dict:
    """`argv` starts the CLI the way the engine starts it for a turn."""
    try:
        if agent == "codex":
            out = codex_models(argv, env=env, cwd=cwd, timeout=timeout)
        elif agent == "claude":
            out = claude_models(argv, env=env, cwd=cwd,
                                account_args=account_args, timeout=timeout)
        else:
            return _fail(agent, "this provider cannot list its models")
    except Exception as exc:  # a menu never takes the engine down
        out = _fail(agent, f"{type(exc).__name__}: {exc}")
    try:
        out["cli"] = cli_state(agent, argv, env=env, cwd=cwd)
    except Exception:
        out["cli"] = None
    return out
