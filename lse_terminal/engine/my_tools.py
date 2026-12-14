"""my_tools: everything the person added to their own Terminal, behind one tool every door offers.

Every assistant in the rail can run the person's saved Python tools through one tool,
`my_tools`: `{"tool": "<name>" | "list" | "help" | "save" | "delete", "args": {...}, "into": "<name>"}`. One tool
and not one per thing added, for the same reason lse_data is one tool (engine/lse_mcp.py): a hosted model's turn may
declare eight tools of 8,000 characters each, and six are taken.

A provider is registered at import by the module that owns it (`register_provider(prefix, provider)`): the saved
tools are the provider with no prefix (""). A provider is any object with:
    listing() -> [{"name": "gap_scan", "line": "one line of what it does", "params": "symbol*, days" or a JSON schema's
                   properties, "required": [...] (with a schema), "acts": True when calling it changes something}, ...]
    help(name) -> str              one tool's full description and parameters (name without the prefix)
    call(name, args, call) -> str | dict | list
and, when it keeps things, also:
    save(args, call) -> str | dict          tool="save" (the provider with no prefix only)
    delete(name, call) -> str | dict        tool="delete" (the provider whose prefix the name has)
    ask(kind, name, args) -> (detail, preview)
                                            the Allow / Deny card's words for "save", "delete" or an acting tool
                                            (preview: the code of a tool being saved, shown as it is)
    how: str                                the sentence of how a thing is made, said when nothing is saved yet
`call` is the per-call ctx of engine/terminal_actions.py (its docstring is the contract: the door, how to ask the
person, how to reach another tool). "save", "delete" and a tool listed with "acts" are asked of the person here,
before the provider is called; nothing else asks.

`into` (user_tools fills it): when a call's answer is a table, the table is kept in the workspace under that name and the model
is told its shape and first rows only. user_tools registers the keeper (`register_into(keeper)`, keeper(answer, name, call)
-> str); until then the schema does not offer `into` and a call that names it gets the whole answer.

The description carries a short menu of what exists now, refreshed whenever a door asks for its tools, cut to fit
(lse_mcp.menu writes it in); tool="list" gives all of it, tool="help" one tool's parameters.

Failure handling: nothing registered, or nothing in it, answers a plain sentence of how a tool is made; an unknown name
is refused in a sentence that names what there is. A provider whose listing fails is left out of the menu.
A provider's HTTPException is passed on in its words. Other errors give a short message without a traceback.
Verify: tests/test_my_tools.py; tests/test_managed_client_tools.py (the size and the count a hosted turn takes).
"""
from __future__ import annotations

import json
import re
import threading

from fastapi import HTTPException

from .terminal_actions import MOST_TOOL_JSON, Call, as_text, inner_args, short, signature, subject

TOOL = "my_tools"
KINDS = ("list", "help", "save", "delete")
PREFIX = re.compile(r"|[a-z][a-z0-9_-]{0,30}\.")
HOW = ("Nothing is saved yet. Ask the assistant to create a Python tool and approve the code to save it.")
_lock = threading.Lock()
_providers: dict[str, object] = {}
_into = None


def register_provider(prefix: str, provider) -> None:
    """Register or replace a provider. The saved tools use an empty prefix."""
    if not isinstance(prefix, str) or not PREFIX.fullmatch(prefix):
        raise ValueError(f"a provider's prefix is \"\" or \"<provider>.\" in lower-case letters, digits, _ and -: {prefix!r}")
    if not all(callable(getattr(provider, need, None)) for need in ("listing", "help", "call")):
        raise ValueError("a provider offers listing(), help(name) and call(name, args, call)")
    with _lock:
        _providers[prefix] = provider


def unregister_provider(prefix: str) -> None:
    with _lock:
        _providers.pop(prefix, None)


def providers() -> dict[str, object]:
    with _lock:
        return dict(_providers)


def register_into(keeper) -> None:
    """keeper(answer, name, call) -> str keeps a table answer under `name` and says its shape and first rows."""
    global _into
    _into = keeper


def _params(row: dict) -> str:
    params = row.get("params")
    if isinstance(params, dict):
        return signature(params, row.get("required") or ())
    return str(params or "")[:300]


def entries() -> list[dict]:
    """Every tool there is now: {"name" (with its prefix), "line", "params", "acts", "prefix"}. Never raises."""
    found = []
    for prefix, provider in sorted(providers().items()):
        try:
            rows = list(provider.listing() or [])
        except Exception:       # a provider that cannot say what it has is left out, not the menu
            continue
        for row in rows:
            if isinstance(row, dict) and isinstance(row.get("name"), str) and row["name"].strip():
                found.append({"name": prefix + row["name"].strip(), "line": str(row.get("line") or ""),
                              "params": _params(row), "acts": bool(row.get("acts")), "prefix": prefix})
    return found


def _saver():
    provider = providers().get("")
    return provider if callable(getattr(provider, "save", None)) else None


def _how() -> str:
    provider = providers().get("")
    said = getattr(provider, "how", None)
    return said if isinstance(said, str) and said.strip() else HOW


def menu_tool() -> dict:
    """`my_tools` as every door carries it: what exists now, cut to fit."""
    rows = entries()

    def made(most, shown):
        # most > 0: a line each, what it does cut at `most`; 0: names and parameters; -1: names alone, by who offers them
        if most > 0:
            lines = "\n".join(f"- {r['name']}({r['params']}): {short(r['line'], most)}"
                              + (" (asks the person first)" if r["acts"] else "") for r in shown)
        elif most == 0:
            lines = "\n".join(f"- {r['name']}({r['params']})" for r in shown)
        else:
            groups = {}
            for r in shown:
                groups.setdefault(r["prefix"], []).append(r["name"][len(r["prefix"]):])
            lines = "\n".join(("- saved tools: " if prefix == "" else f"- {prefix[:-1]}: {prefix}") + ", ".join(names)
                              for prefix, names in groups.items())
        left = len(rows) - len(shown)
        saving = (" tool='save' keeps a new tool the person asked for, and tool='delete' removes one; both show them an "
                  "Allow / Deny card first." if _saver() else "")
        # How a tool is written, from the saver (user_tools.WRITING), so a model writes one right the first time.
        writing = getattr(_saver(), "writing", "")
        saving += (" " + writing) if saving and isinstance(writing, str) and writing.strip() else ""
        properties = {"tool": {"type": "string", "description": "a name below, or list, help, save, delete"},
                      "args": {"type": "object", "description": "that tool's parameters"}}
        if _into is not None:
            properties["into"] = {"type": "string", "description": "a name to keep a table answer under, in the "
                                  "workspace: you are told its shape and first rows, and later tools read it by name"}
        return {"name": TOOL,
                "description": (
                    "Run a saved Python tool with tool= its name and args= its parameters "
                    "(* = required). tool='list' lists everything, tool='help' with args={'tool': name} gives one "
                    "tool's full description." + saving + "\n"
                    + (("What there is now:\n" + lines + (f"\n({left} more: tool='list' names them all.)" if left else ""))
                       if rows else "Nothing is saved yet. Use tool='list' to learn how to save one.")),
                "inputSchema": {"type": "object", "properties": properties, "required": ["tool"]}}
    shown = rows
    for most in (150, 110, 80, 56, 36, 0, -1):
        tool = made(most, shown)
        if len(json.dumps(tool)) <= MOST_TOOL_JSON:
            return tool
    while shown:                        # cut the menu, never fail: the last names go, list still names them
        shown = shown[:-1]
        tool = made(-1, shown)
        if len(json.dumps(tool)) <= MOST_TOOL_JSON:
            return tool
    return made(-1, [])


def _owner(name: str):
    """(provider, prefix, name without the prefix) of a tool's full name; the saved tools' when it has no prefix."""
    found = providers()
    head, dot, rest = name.partition(".")
    if dot and head + "." in found:
        return found[head + "."], head + ".", rest
    return found.get(""), "", name


def _listing() -> str:
    rows = entries()
    if not rows:
        return _how()
    return "\n".join(f"{r['name']}({r['params']}): {r['line']}" + (" (asks the person first)" if r["acts"] else "")
                     for r in rows)


def _ask(provider, kind: str, name: str, args: dict, ctx: Call) -> None:
    words = getattr(provider, "ask", None)
    detail, preview = "", ""
    if callable(words):
        try:
            detail, preview = words(kind, name, args)
        except HTTPException:   # The provider refuses it outright (a tool that would not be kept): nothing to ask
            raise
        except Exception:       # the card's words are a courtesy: the question is still asked
            detail, preview = "", ""
    ctx.approve(detail or " · ".join(part for part in (kind, name) if part), preview or "")


def _answered(work, what: str) -> str:
    try:
        return as_text(work(), what)
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(500, f"The Terminal could not complete {what}.") from None


def call(args: dict, ctx: Call) -> str:
    """Carry out one `my_tools` call for an assistant and give back what it answered, as text."""
    args = args if isinstance(args, dict) else {}
    tool = str(args.get("tool") or "").strip()
    inner = inner_args(args, "tool", "into")
    if tool in ("", "list"):
        return _listing()
    if tool == "help":
        wanted = str(inner.get("tool") or inner.get("name") or "").strip()
        if not wanted:
            return _listing()
        provider, _, local = _owner(wanted)
        if provider is None or wanted not in {r["name"] for r in entries()}:
            raise HTTPException(404, _unknown(wanted))
        return _answered(lambda: provider.help(local), wanted)
    if tool == "save":
        saver = _saver()
        if saver is None:
            raise HTTPException(409, "Saving a tool is not available in this Terminal yet. Do the work with the other "
                                "tools, and tell the person so.")
        name = subject(inner)
        _ask(saver, "save", name, inner, ctx)
        return _answered(lambda: saver.save(inner, ctx), "save " + name if name else "save")
    if tool == "delete":
        name = str(inner.get("name") or inner.get("tool") or "").strip()
        provider, _, local = _owner(name)
        if not name or provider is None or name not in {r["name"] for r in entries()}:
            raise HTTPException(404, _unknown(name))
        if not callable(getattr(provider, "delete", None)):
            raise HTTPException(409, f"{name} is not one the person saved, so it is not removed from here.")
        _ask(provider, "delete", name, inner, ctx)
        return _answered(lambda: provider.delete(local, ctx), "delete " + name)
    row = next((r for r in entries() if r["name"] == tool), None)
    provider, _, local = _owner(tool)
    if row is None or provider is None:
        raise HTTPException(404, _unknown(tool))
    if row["acts"]:
        _ask(provider, "run", tool, inner, ctx)
    answer = _answered(lambda: provider.call(local, inner, ctx), tool)
    into = str(args.get("into") or "").strip()
    if into and _into is not None:
        return _answered(lambda: _into(answer, into, ctx), tool)
    if into:
        return answer + "\n[into is not available in this Terminal yet: the whole answer is above.]"
    return answer


def _unknown(name: str) -> str:
    names = [r["name"] for r in entries()]
    if not names:
        return f"There is no tool {name[:60]!r}. " + _how()
    shown = names[:8]
    listed = shown[0] if len(shown) == 1 else ", ".join(shown[:-1]) + " and " + shown[-1]
    more = f" and {len(names) - len(shown)} more" if len(names) > len(shown) else ""
    return (f"There is no tool {name[:60]!r}. It may have been deleted or renamed; the tools here are {listed}{more}.")


def card_line(args) -> str:
    from .terminal_actions import card_line as line
    return line(TOOL, args)
