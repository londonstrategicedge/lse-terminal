"""terminal: the Terminal's own actions behind one tool every door offers, and the contract between server.py and the
modules of the Toolbox.

The assistant reaches what the Terminal itself does (pin an answer to the
dashboard, open a dashboard, propose an order, export a pack) through one tool, `terminal`:
`{"action": "<name>", "args": {...}}`. Each action is registered at import by the module that owns it
(`register_action(name, spec, handler)`); the tool's description is built from what is registered and cut to fit the
8,000 characters a hosted model's turn allows a tool, and the tool is left out of every door's list while nothing is
registered (lse_mcp.menu writes it in, or leaves it out).

THE CONTRACT. Every module of the Toolbox (user_tools, pins, order_proposals, packs) is imported by
server.py's create_app, which then calls its `register(app, guard, json_body, ctx)` once. Nothing else in server.py
is edited to register a module.
- `app`: the FastAPI app. A module's routes live under /api/<its own word>/.
- `guard(request, json_body=True)`: the Terminal's own window only (own_window_only): call it first in every route;
  a route that changes something takes a JSON body, so leave json_body True there; a GET passes False.
- `await json_body(request, limit=65536)`: the body as a dict, read after the guard.
- `ctx`: an `Engine`:
    ctx.config_dir() -> Path      the Terminal's settings folder (a secret is kept as config.py keeps a vendor's key)
    ctx.workspace() -> Path       the person's workspace root (skills/, strategies/; tools/ is user_tools')
    ctx.push(event) -> int        {"type": "<yours>", ...} to every open Terminal window over the UI event bus, as
                                  skills_changed is pushed; how many windows heard it. The page hears it with
                                  Toolbox.on("<yours>", fn) (toolbox.js).
    ctx.dispatch(name, args, call=None) -> str
                                  any of the Terminal's tools through the one dispatcher (server.py _tool_dispatch);
                                  with a `call`, through that call's door and its approvals; without, as the /mcp door
                                  does (local, no card). A refusal is raised as HTTPException in the tool's words.
    ctx.engine_url() -> str       the engine's own address for local calls
    ctx.hosted                    True on the shared web build, where none of this is offered
  A provider (my_tools.register_provider) or an action (register_action) is registered at import, at module level.

A `Call` is the ctx a provider's call() and an action's handler() get, one for each tool call. It has everything of
Engine and:
    call.door      "cli" (Claude's or ChatGPT's own CLI in the chat), "hosted" (a model on LSE credits), "personal"
                   (the person's own model connection) or "mcp" (an outside program on this computer, /mcp)
    call.tool      "my_tools" or "terminal": the tool that was called
    call.screen    what the page last said it shows (context.json: symbol, timeframe, provider, view), a dict
    call.card      the hosted turn's call id (the chat card the answer lands on), "" elsewhere
    call.approve(detail, preview="")
                   asks the person, and returns when they allow; raises HTTPException(403) with a sentence for the
                   model when they do not. my_tools and terminal ask by themselves before an acting call (below); a
                   handler calls it only to ask about something more. `preview` is shown under the question as it is
                   (the code of a tool being saved, an order's ticket); say what will happen in `detail`.
    call.dispatch(name, args) -> str
                   another tool, through the same door

HOW AN ACTING CALL IS APPROVED. An acting call is my_tools' "save" and "delete", a saved
tool its provider lists with "acts": True, and a terminal action registered with "acts": True. A read
(list, help, any other tool or action) never asks.
- cli: the chat's own Allow / Deny card, the one write_workspace_file and ChatGPT's code runs already raise
  (/api/ai/approve-request), except at the "Full auto" level. These two tools ignore "Always allow" rules.
  Claude's own permission prompt is told to let them through
  (--allowedTools), so a read never prompts and an act is asked once, here. ChatGPT's CLI already lets the Terminal's
  tools through (default_tools_approval_mode).
- hosted, personal: the same Allow / Deny card in the chat, which the page draws (these turns have no socket of their
  own: the engine pushes "permission" over the UI event bus, the click answers /api/ai/approve-reply). Two minutes to
  answer, under the 150 s a hosted turn waits for a Terminal's tool. No window open, no answer, or Deny: nothing is
  done and the model is told so in a sentence. No "Always allow" on these.
- mcp: not asked here. The outside program asked the person in its own permission prompt, as for
  write_workspace_file (local is trusted by design).
server.py `_toolbox_consent` carries this out.

Failure handling: an unknown action is refused in a sentence that names the actions there are; a missing required
parameter in one that names the parameters; an action that raises HTTPException is passed on in its words; any other
error of a handler becomes "The Terminal could not complete <action>", never a traceback. An answer longer than
lse_mcp.MOST_CHARS is cut at a line's end and says so.
Verify: tests/test_terminal_actions.py; tests/test_managed_client_tools.py (the size and the count a hosted turn takes).
"""
from __future__ import annotations

import json
import re
import threading
from pathlib import Path
from typing import Callable

from fastapi import HTTPException

TOOL = "terminal"
MOST_TOOL_JSON = 7_400          # a hosted model's turn takes a tool of at most 8,000 characters as JSON
NAME = re.compile(r"[a-z][a-z0-9_]{1,39}")
_lock = threading.Lock()
_actions: dict[str, tuple[dict, Callable]] = {}


class Engine:
    """What server.py gives every module of the Toolbox (the contract above)."""

    def __init__(self, *, config_dir: Callable[[], Path], workspace: Callable[[], Path], push: Callable[[dict], int],
                 dispatch: Callable[[str, dict, str, str | None], str], consent: Callable[["Call", str, str], None],
                 engine_url: Callable[[], str], hosted: bool = False):
        self.config_dir, self.workspace, self.push = config_dir, workspace, push
        self._dispatch, self._consent, self._engine_url, self.hosted = dispatch, consent, engine_url, hosted

    def engine_url(self) -> str:
        return self._engine_url()

    def dispatch(self, name: str, args: dict, call: "Call | None" = None) -> str:
        if call is None:
            return self._dispatch(name, args, self.engine_url(), None)
        return self._dispatch(name, args, call.engine_url(), call.token)

    def call(self, *, tool: str, door: str, token: str | None = None, engine_url: str = "", screen: dict | None = None,
             card: str = "") -> "Call":
        return Call(self, tool=tool, door=door, token=token, engine_url=engine_url or self.engine_url(),
                    screen=screen if isinstance(screen, dict) else {}, card=card or "")


class Call:
    """One tool call: the door it came through and how to ask the person (the contract above)."""

    def __init__(self, engine: Engine, *, tool: str, door: str, token: str | None, engine_url: str, screen: dict,
                 card: str):
        self.engine, self.tool, self.door, self.token = engine, tool, door, token
        self._url, self.screen, self.card = engine_url, screen, card
        self.config_dir, self.workspace, self.push, self.hosted = (engine.config_dir, engine.workspace, engine.push,
                                                                   engine.hosted)

    def engine_url(self) -> str:
        return self._url

    def approve(self, detail: str, preview: str = "") -> None:
        # The preview holds up to a saved tool's whole code (user_tools.MAX_CODE): the person sees all they allow.
        self.engine._consent(self, str(detail or self.tool)[:200], str(preview or "")[:24000])

    def dispatch(self, name: str, args: dict) -> str:
        return self.engine.dispatch(name, args, self)


def register_action(name: str, spec: dict, handler: Callable[[dict, Call], object]) -> None:
    """Offer one of the Terminal's actions to every assistant.

    name: 2 to 40 lower-case letters, digits and underscores, starting with a letter ("pin", "propose_order").
    spec: {"line": what it does, in one line of the person's words (the menu shows it),
           "params": {"symbol": {"type": "string", "description": "..."}, ...} (JSON schema properties),
           "required": ["symbol"],
           "acts": True when it changes something for the person (asks them first: see the contract),
           "ask": optional fn(args) -> str, the words of the Allow / Deny card (default: the action and its subject);
                  it may check the arguments first and raise HTTPException with a sentence, and then the person is
                  not asked at all}
    handler(args, call) -> str | dict | list: the answer the model reads (a dict or a list as JSON).
    Registering a name again replaces it."""
    if not isinstance(name, str) or not NAME.fullmatch(name) or name in ("help", "list"):
        raise ValueError(f"an action's name is 2 to 40 lower-case letters, digits and underscores: {name!r}")
    if not isinstance(spec, dict) or not isinstance(spec.get("line"), str) or not spec["line"].strip():
        raise ValueError(f"the action {name} needs spec['line'], one line of what it does")
    if not isinstance(spec.get("params", {}), dict) or not callable(handler):
        raise ValueError(f"the action {name} needs spec['params'] as a dict and a handler to call")
    with _lock:
        _actions[name] = (dict(spec), handler)


def unregister_action(name: str) -> None:
    with _lock:
        _actions.pop(name, None)


def actions() -> dict[str, dict]:
    """The registered actions' specs, by name, in the order they were registered."""
    with _lock:
        return {name: dict(spec) for name, (spec, _) in _actions.items()}


def signature(params: dict, required=()) -> str:
    """"symbol*, timeframe=1h|1d": a parameter list as the menus write it (* = required)."""
    parts = []
    for key, schema in (params or {}).items():
        choices = schema.get("enum") if isinstance(schema, dict) else None
        parts.append((key + "*" if key in set(required or ()) else key)
                     + ("=" + "|".join(map(str, choices)) if choices and len(choices) <= 8 else ""))
    return ", ".join(parts)


def short(text: str, most: int) -> str:
    text = " ".join(str(text or "").split()).rstrip(".")
    return text if len(text) <= most else text[:most].rsplit(" ", 1)[0] + "…"


def menu_tool() -> dict | None:
    """`terminal` as every door carries it, built from what is registered; None while nothing is."""
    found = actions()
    if not found:
        return None
    names = list(found)

    def made(most, rows):
        lines = "\n".join(f"- {name}({signature(spec.get('params'), spec.get('required'))}): "
                          f"{short(spec['line'], most)}{' (asks the person first)' if spec.get('acts') else ''}"
                          for name, spec in rows)
        left = len(found) - len(rows)
        return {"name": TOOL,
                "description": (
                    "The Terminal's own actions, done in the person's Terminal on their word. Give action= one of the "
                    "names below and args= its parameters (* = required). An action that asks the person first shows "
                    "them an Allow / Deny card in the chat; a Deny is their answer, do not try again unless they say "
                    "so. action='help' with args={'action': name} gives one action's parameters in full.\n" + lines
                    + (f"\n({left} more: action='help' lists them all.)" if left else "")),
                "inputSchema": {"type": "object", "properties": {
                    "action": {"type": "string", "enum": names + ["help"], "description": "which action"},
                    "args": {"type": "object", "description": "that action's parameters"}},
                    "required": ["action"]}}
    rows = list(found.items())
    for most in (150, 110, 80, 56, 36):
        tool = made(most, rows)
        if len(json.dumps(tool)) <= MOST_TOOL_JSON:
            return tool
    while rows:                         # cut the menu, never fail: the last rows go, help still lists them
        rows = rows[:-1]
        tool = made(36, rows)
        if len(json.dumps(tool)) <= MOST_TOOL_JSON:
            return tool
    tool = made(36, [])
    while len(json.dumps(tool)) > MOST_TOOL_JSON and len(tool["inputSchema"]["properties"]["action"]["enum"]) > 1:
        tool["inputSchema"]["properties"]["action"]["enum"].pop(-2)          # keep "help"
    return tool


def inner_args(args: dict, *own: str) -> dict:
    """The parameters of a call: under `args`, or (a model's habit) beside the tool's own keys."""
    inner = args.get("args")
    if isinstance(inner, str):
        try:
            inner = json.loads(inner)
        except ValueError:
            inner = None
    if not isinstance(inner, dict):
        inner = {k: v for k, v in args.items() if k not in own + ("args",)}
    return inner


def as_text(answer, what: str) -> str:
    """A handler's or provider's answer as the text every door hands on (cut as lse_data's answers are)."""
    from lse_terminal.engine.lse_mcp import fit
    if answer is None or answer == "":
        return f"{what}: done."
    if not isinstance(answer, str):
        answer = json.dumps(answer, default=str)
    return fit(answer)


def subject(args: dict) -> str:
    """The thing a call is about, for its card's line: an instrument, a name, a search; else its first short word or
    figure (toolbox.js says the same on the page)."""
    if not isinstance(args, dict):
        return ""
    said = [str(v).strip() if isinstance(v, (str, int, float)) and not isinstance(v, bool) else "" for v in args.values()]
    for key in ("symbol", "name", "query", "instrument", "market", "path", "title", "tool"):
        value = args.get(key)
        if isinstance(value, (str, int, float)) and not isinstance(value, bool) and str(value).strip():
            return str(value).strip()[:80]
    return next((v for v in said if v and len(v) <= 40), "")


def _help(wanted: str) -> str:
    found = actions()
    if not found:
        return ("The Terminal has no actions to offer yet. What the person asks for is done with the other tools, or "
                "said in words.")
    if wanted in found:
        spec = found[wanted]
        return json.dumps({"action": wanted, "does": spec["line"], "asks_the_person_first": bool(spec.get("acts")),
                           "parameters": {"type": "object", "properties": spec.get("params") or {},
                                          "required": list(spec.get("required") or [])}}, indent=1)
    if wanted:
        raise HTTPException(404, f"The Terminal has no action {wanted[:60]!r}. Its actions: {', '.join(found)}.")
    return "\n".join(f"{name}({signature(spec.get('params'), spec.get('required'))}): {spec['line']}"
                     + (" (asks the person first)" if spec.get("acts") else "") for name, spec in found.items())


def call(args: dict, ctx: Call) -> str:
    """Carry out one `terminal` call for an assistant and give back what it answered, as text."""
    args = args if isinstance(args, dict) else {}
    action = str(args.get("action") or "").strip()
    inner = inner_args(args, "action")
    if action in ("", "help", "list"):
        return _help(str(inner.get("action") or inner.get("name") or "").strip())
    with _lock:
        found = _actions.get(action)
        names = list(_actions)
    if not found:
        raise HTTPException(404, f"The Terminal has no action {action[:60]!r}. "
                            + (f"Its actions: {', '.join(names)}." if names else "It has no actions yet."))
    spec, handler = found
    missing = [p for p in spec.get("required") or [] if inner.get(p) in (None, "", [], {})]
    if missing:
        raise HTTPException(400, f"{action} needs {', '.join(missing)}. Its parameters: "
                            f"{signature(spec.get('params'), spec.get('required'))}.")
    if spec.get("acts"):
        words = spec.get("ask")
        try:
            detail = words(inner) if callable(words) else ""
        except HTTPException:   # The action checked what it was given and refuses it: the person is never asked
            raise
        except Exception:       # the card's words are a courtesy: the question is still asked
            detail = ""
        ctx.approve(detail or " · ".join(part for part in (action, subject(inner)) if part))
    try:
        answer = handler(inner, ctx)
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(500, f"The Terminal could not complete {action}.") from None
    return as_text(answer, action)


def card_line(name: str, args) -> str:
    """One short line for a chat card of my_tools or terminal (the engine's _ai_tool_detail; ToolCards.line in
    toolbox.js says the same on the page). An approval's own words come as {"detail": ...}."""
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            return ""
    if not isinstance(args, dict):
        return ""
    if isinstance(args.get("detail"), str) and "action" not in args and "tool" not in args:
        return args["detail"][:200]
    base = str(name).rsplit("__", 1)[-1].rsplit(".", 1)[-1]
    what = str(args.get("action" if base == TOOL else "tool") or "").strip()[:60]
    inner = inner_args(args, "action", "tool", "into")
    if base != TOOL and what == "list":
        return "What there is"
    return " · ".join(part for part in (what or "help", subject(inner)) if part)[:200]
