"""Packs: share skills, tools, pinned answers and boards as one file.

What a person gets: "Share a skill, a tool or a
dashboard as one file." Export at the Toolbox's foot (tick the things, name the pack, save the file) or Export on any
row; Import a file at the foot, or a file dropped on the Toolbox. And a shelf of packs from London Strategic Edge
(engine/shelf.py), each added with one click, so the Toolbox is useful in its first minute.

THE FILE. `<name>.lsepack`: one JSON document, its items as text.
    {"lsepack": 1, "title": "Morning kit", "line": "What it is, in one line", "made": "2026-12-10",
     "items": [
       {"kind": "skill", "name": "market-brief", "line": "...", "text": "<the SKILL.md, whole>"},
       {"kind": "tool", "name": "gap_scan", "line": "...", "code": "<tools/gap_scan.py, whole>"},
       {"kind": "pin", "name": "US 10-year yield", "line": "...",
        "widget": {"title", "w", "h", "every", "pin": {"tool", "args", "view", "column"?, "since"?}}},
       {"kind": "board", "name": "Markets at a glance", "line": "...",
        "board": {"name", "widgets": [{"title", "w", "h", "every", "pin"} | {"title", "w", "h", "every", "code"}]}}]}
Old packs can also contain apps or schedules. Keep just their names and positions for the preview. Their
settings are discarded and they cannot be added.

IMPORT. Nothing is added before the person has seen the pack item by item (`preview`): a tool's code whole, with one
plain line of what a program may do here; a board's coded widget's code whole. A tool that reaches for what a tool may
not (the internet, another program, files outside the workspace, Python's insides, a line too long to see whole:
user_tools.inspect) is shown with `refused`, "This program is not added: it wants to use the internet (line 3, ...)",
can only be skipped, and is never written. A name that exists
already offers Replace / Keep both / Skip. Nothing runs at import. A tool is written as a file, and pins and boards
are written to the dashboard without asking their tools. Tools are added before pins and boards so that "Keep both"
can redirect the pack's own pins to the new tool name.

WHO. The routes answer only the Terminal's own window, as its browser says (_by_hand): a program that calls the
engine, an assistant's shell included, cannot add a pack. The assistant can MAKE one (the `terminal` action `export`,
which only writes the file into the workspace under packs/ and says where, after the person allows it) but can never
open one: there is no import action and no import tool, and tests/test_packs.py holds that.

Failure handling: a file that is not a pack, a damaged pack and a pack from a newer Terminal are each said in a plain
sentence. An item that cannot be added is identified and the others are added.
Verify: tests/test_packs.py; tests/test_toolbox_packs.mjs.
"""
from __future__ import annotations

import json
import re
import time
from datetime import date, timedelta
from pathlib import Path

from fastapi import HTTPException, Request

from . import terminal_actions

FORMAT = "lsepack"
VERSION = 1
SUFFIX = ".lsepack"
FOLDER = "packs"                # where the assistant's export writes, in the workspace
MOST_BYTES = 3_000_000          # a pack file
MOST_ITEMS = 200
# Version 1 previews keep the original indices, including unsupported items, for the person's choices.
RETIRED = ("app", "schedule")
ORDER = ("skill", "tool", *RETIRED, "pin", "board")
WORDS = {"skill": "skill", "tool": "tool", "app": "app", "schedule": "schedule", "pin": "pinned answer",
         "board": "board"}
CHOICES = ("add", "replace", "both", "skip")
NOT_A_PACK = ("This file is not a pack. A pack is a .lsepack file made with Export in an LSE Terminal's Toolbox.")
TOOL_WARNING = ("This is a program. It runs on your computer, on LSE data and your workspace's files only: it cannot "
                "use the internet or read your keys. Read it, or only add packs from people you trust.")
WIDGET_WARNING = "A widget's code. It runs in a closed frame on the board and can only read data."
_ctx = None


class Refused(HTTPException):
    """A file or a choice that cannot be taken, said in a sentence."""

    def __init__(self, sentence: str, status: int = 400):
        super().__init__(status, sentence)


def _engine():
    if _ctx is None:
        raise Refused("Packs are not available until the Terminal has started.", 503)
    return _ctx


def _workspace() -> Path:
    return Path(_engine().workspace())


def _one_line(text, most: int = 200) -> str:
    return " ".join(str(text or "").split())[:most]


# ── reading a file ───────────────────────────────────────────────────────────────────────────────────────────────

def _damaged(why: str) -> Refused:
    return Refused(f"This pack is damaged: {why} Ask whoever sent it to export it again.")


def _widget(given, where: str) -> dict:
    if not isinstance(given, dict):
        raise _damaged(f"{where} is not a widget.")
    title = _one_line(given.get("title") or "Widget", 80) or "Widget"

    def size(key, low, high, default):
        try:
            return max(low, min(high, int(given.get(key))))
        except (TypeError, ValueError):
            return default
    out = {"title": title, "w": size("w", 3, 12, 6), "h": size("h", 3, 14, 6)}
    try:
        out["every"] = int(given.get("every") or 0)
    except (TypeError, ValueError):
        out["every"] = 0
    pin = given.get("pin")
    if isinstance(pin, dict):
        tool = str(pin.get("tool") or "").strip()
        args = pin.get("args") if isinstance(pin.get("args"), dict) else {}
        if not tool:
            raise _damaged(f"the pinned answer {title!r} does not say which tool it asks.")
        kept = {"tool": tool, "args": args, "view": "chart" if pin.get("view") == "chart" else "table"}
        for key in ("column", "since"):
            if isinstance(pin.get(key), str) and pin[key].strip():
                kept[key] = pin[key].strip()[:40]
        out["pin"] = kept
        if out["every"] not in (0, 60, 300, 3600):
            out["every"] = 0
    else:
        code = given.get("code")
        if not isinstance(code, str) or not code.strip():
            raise _damaged(f"the widget {title!r} has neither a question nor code.")
        out["code"] = code[:60000]
    return out


def _item(raw, n: int) -> dict:
    """One item of a pack, checked and cleaned; raises _damaged when it cannot be read at all."""
    from . import skills, user_tools
    if not isinstance(raw, dict):
        raise _damaged(f"its item {n} is not a thing a pack holds.")
    kind = str(raw.get("kind") or "").strip().lower()
    if kind in RETIRED:
        return {"kind": kind, "name": _one_line(raw.get("name"), 40) or f"Item {n}",
                "problem": f"This Terminal no longer supports {kind}s. This item will be skipped."}
    if kind not in ORDER:
        raise _damaged(f"its item {n} is a {kind[:20] or 'thing'!r}, which a pack does not hold.")
    line = _one_line(raw.get("line"))
    if kind == "skill":
        name = skills.clean_name(raw.get("name"))
        text = raw.get("text")
        if not name or not isinstance(text, str) or not text.strip():
            raise _damaged(f"its skill {str(raw.get('name'))[:40]!r} has no name or no steps.")
        if len(text) > skills.MAX_CHARS + 1000:
            raise _damaged(f"its skill {name} is longer than a skill may be.")
        parsed = skills.parse(text, name)
        return {"kind": kind, "name": name, "line": line or parsed.get("description", ""), "text": text}
    if kind == "tool":
        if user_tools.name_too_long(raw.get("name")):
            raise _damaged(f"its tool's name is longer than a tool's name may be. "
                           f"{user_tools.name_too_long(raw.get('name'))}")
        name = user_tools.clean_name(raw.get("name"))
        code = raw.get("code")
        if not name or not isinstance(code, str) or not code.strip():
            raise _damaged(f"its tool {str(raw.get('name'))[:40]!r} has no name or no code.")
        item = {"kind": kind, "name": name, "line": line, "code": code.replace("\r\n", "\n"), "problem": ""}
        try:
            looked = user_tools.inspect(item["code"], name)
            item["line"] = looked["line"] or line
            item["params"] = [p["name"] for p in looked["params"]]
        except user_tools.Problem as wrong:
            item["problem"] = str(wrong)
            if wrong.refused:       # SAFE: what it reaches for, in the person's words; it is never added
                item["refused"] = "This program is not added: " + str(wrong)[:1].lower() + str(wrong)[1:]
        return item
    if kind == "pin":
        widget = _widget(raw.get("widget"), f"its item {n}")
        if "pin" not in widget:
            raise _damaged(f"its pinned answer {widget['title']!r} has no question.")
        return {"kind": kind, "name": widget["title"], "line": line, "widget": widget}
    board = raw.get("board") if isinstance(raw.get("board"), dict) else {}
    name = _one_line(board.get("name") or raw.get("name"), 40)
    widgets = board.get("widgets") if isinstance(board.get("widgets"), list) else None
    if not name or widgets is None:
        raise _damaged(f"its board {name[:40] or n!r} has no name or no widgets.")
    if len(widgets) > 60:
        raise _damaged(f"its board {name} holds more than the 60 widgets a board takes.")
    return {"kind": kind, "name": name, "line": line,
            "board": {"name": name, "widgets": [_widget(w, f"a widget of the board {name}") for w in widgets]}}


def read(text) -> dict:
    """A pack file's text, checked: {"title", "line", "made", "items"}; Refused says plainly what is wrong."""
    if isinstance(text, (bytes, bytearray)):
        try:
            text = text.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise Refused(NOT_A_PACK) from None
    if not isinstance(text, str) or not text.strip():
        raise Refused("This file is empty. " + NOT_A_PACK)
    if len(text.encode("utf-8")) > MOST_BYTES:
        raise Refused(f"This file is larger than a pack may be ({MOST_BYTES // 1_000_000} MB).")
    text = text.lstrip("﻿")
    try:
        data = json.loads(text)
    except ValueError:
        if text.lstrip().startswith("{") and f'"{FORMAT}"' in text[:400]:
            raise _damaged("it was cut short or changed by hand, so it cannot be read.") from None
        raise Refused(NOT_A_PACK) from None
    if not isinstance(data, dict) or FORMAT not in data:
        raise Refused(NOT_A_PACK)
    version = data.get(FORMAT)
    if not isinstance(version, int) or version < 1:
        raise _damaged("it does not say which kind of pack it is.")
    if version > VERSION:
        raise Refused(f"This pack was made by a newer LSE Terminal (pack version {version}). Update this Terminal, "
                      "then open it again.")
    items = data.get("items")
    if not isinstance(items, list) or not items:
        raise _damaged("it holds nothing.")
    if len(items) > MOST_ITEMS:
        raise _damaged(f"it holds more than {MOST_ITEMS} things.")
    title = _one_line(data.get("title"), 80) or "A pack"
    return {"title": title, "line": _one_line(data.get("line")), "made": _one_line(data.get("made"), 20),
            "items": [_item(raw, n + 1) for n, raw in enumerate(items)]}


# ── what there is here ───────────────────────────────────────────────────────────────────────────────────────────

def _skills() -> list[dict]:
    from . import skills
    return skills.listing(_workspace())


def _tools() -> list[dict]:
    from . import user_tools
    return user_tools.listing(_workspace())


def _boards() -> dict:
    from . import pins
    return pins._doc()


def things() -> dict:
    """What can go into a pack, as the Export view lists it: each {kind, name, line}; boards with their pins."""
    from . import pins
    doc = _boards()
    return {
        "skills": [{"kind": "skill", "name": k["name"], "line": k.get("description", "")} for k in _skills()],
        # A tool that does not load is listed as such, to be mended, never put in a pack
        "tools": [{"kind": "tool", "name": t["name"], "line": t["line"] or t.get("problem", ""),
                   **({"problem": t["problem"]} if t.get("problem") else {})} for t in _tools()],
        "boards": [{"kind": "board", "name": b.get("name") or "Board", "id": b.get("id"),
                    "line": f"{len(b['widgets'])} widget{'' if len(b['widgets']) == 1 else 's'}",
                    # A pin of a saved tool names its tool, so Export can say what it needs
                    "pins": [{"kind": "pin", "name": w.get("title") or "Pinned answer", "id": w.get("id"),
                              "line": pins.what(w["pin"]),
                              **({"tool": str((w["pin"].get("args") or {}).get("tool") or "")}
                                 if w["pin"].get("tool") == "my_tools" else {})}
                             for w in b["widgets"] if isinstance(w.get("pin"), dict)]}
                   for b in doc["boards"]]}


# ── making a pack ────────────────────────────────────────────────────────────────────────────────────────────────

def _skill_item(name: str) -> dict:
    from . import skills
    path = skills.folder(_workspace()) / name / skills.FILE
    if not path.is_file():
        raise Refused(f"There is no skill /{name[:40]}.", 404)
    text = path.read_text(encoding="utf-8", errors="replace")
    return {"kind": "skill", "name": name, "line": skills.parse(text, name).get("description", ""), "text": text}


def _tool_item(name: str) -> dict:
    from . import user_tools
    path = user_tools.folder(_workspace()) / f"{name}.py"
    if not user_tools.NAME.fullmatch(name) or not path.is_file():
        raise Refused(f"There is no saved tool {name[:40]!r}.", 404)
    code = path.read_text(encoding="utf-8", errors="replace")
    try:
        line = user_tools.inspect(code, name)["line"]
    except user_tools.Problem:
        line = ""
    return {"kind": "tool", "name": name, "line": line, "code": code}


def _widget_out(w: dict) -> dict:
    out = {"title": w.get("title") or "Widget", "w": w.get("w", 6), "h": w.get("h", 6), "every": w.get("every") or 0}
    if isinstance(w.get("pin"), dict):
        out["pin"] = {k: v for k, v in w["pin"].items() if k in ("tool", "args", "view", "column", "since")}
    else:
        out["code"] = w.get("code") or ""
    return out


def _board_of(key: str) -> dict:
    doc = _boards()
    found = next((b for b in doc["boards"] if b.get("id") == key), None) or next(
        (b for b in doc["boards"] if str(b.get("name") or "").casefold() == str(key).casefold()), None)
    if found is None:
        raise Refused(f"There is no board {str(key)[:40]!r}.", 404)
    return found


def _board_item(key: str) -> dict:
    board = _board_of(key)
    name = board.get("name") or "Board"
    widgets = [_widget_out(w) for w in board["widgets"]]
    pins_n = sum(1 for w in widgets if "pin" in w)
    return {"kind": "board", "name": name, "board": {"name": name, "widgets": widgets},
            "line": f"{len(widgets)} widget{'' if len(widgets) == 1 else 's'}"
                    + (f", {pins_n} of them pinned answers" if pins_n and pins_n != len(widgets) else
                       ", all pinned answers" if pins_n else "")}


def _pin_item(key: str) -> dict:
    from . import pins
    for b in _boards()["boards"]:
        for w in b["widgets"]:
            if isinstance(w.get("pin"), dict) and (w.get("id") == key or w.get("title") == key):
                return {"kind": "pin", "name": w.get("title") or "Pinned answer", "line": pins.what(w["pin"]),
                        "widget": _widget_out(w)}
    raise Refused(f"There is no pinned answer {str(key)[:40]!r}.", 404)


def _needs(item: dict) -> list[tuple[str, str]]:
    """A pin's tool goes with the pin or the board it belongs to."""
    out = []
    widgets = [item["widget"]] if item["kind"] == "pin" else item["board"]["widgets"] if item["kind"] == "board" else []
    for w in widgets:
        pin = w.get("pin") or {}
        if pin.get("tool") == "my_tools":
            name = str((pin.get("args") or {}).get("tool") or "")
            if name and "." not in name:
                out.append(("tool", name))
    return out


def make(picks, title: str = "", line: str = "") -> dict:
    """Export the selected items and any tools needed by their pins."""
    makers = {"skill": _skill_item, "tool": _tool_item, "pin": _pin_item, "board": _board_item}
    wanted, seen, items = list(picks or []), set(), []
    if not wanted:
        raise Refused("Tick at least one thing to put in the pack.")
    while wanted:
        pick = wanted.pop(0)
        kind = str((pick or {}).get("kind") or "").strip().lower() if isinstance(pick, dict) else ""
        name = str((pick or {}).get("name") or (pick or {}).get("id") or "").strip() if isinstance(pick, dict) else ""
        if kind not in makers or not name:
            raise Refused("A pack holds skills, tools, pinned answers and boards, each by its name.")
        if (kind, name) in seen:
            continue
        seen.add((kind, name))
        try:
            item = makers[kind](name)
        except Refused:
            if pick.get("needed"):          # a missing tool is reported by left_out_of
                continue
            raise
        if (kind, item["name"]) in seen and item["name"] != name:
            continue
        seen.add((kind, item["name"]))
        items.append(item)
        wanted += [{"kind": k, "name": n, "needed": True} for k, n in _needs(item) if (k, n) not in seen]
    items.sort(key=lambda i: ORDER.index(i["kind"]))
    title = _one_line(title, 80) or (items[0]["name"] if len(items) == 1 else "My Terminal pack")
    return {FORMAT: VERSION, "title": title, "line": _one_line(line) or _holds(items),
            "made": date.today().isoformat(), "items": items}


def left_out_of(pack: dict) -> list[dict]:
    """At export: each pinned answer of the pack that another Terminal could not place (its tool is neither in the
    pack nor anywhere: a tool deleted here), {"board", "title", "why"}, so the person is told before sending it."""
    coming = _coming(pack)
    return [{"board": item["name"], **gap} for item in pack["items"] if item["kind"] in ("pin", "board")
            for gap in _left_out(item, coming)]


def _holds(items: list[dict]) -> str:
    counts = {}
    for item in items:
        counts[item["kind"]] = counts.get(item["kind"], 0) + 1
    parts = [f"{n} {WORDS[k]}{'' if n == 1 else 's'}" for k, n in sorted(counts.items(), key=lambda kv: ORDER.index(kv[0]))]
    return ("Holds " + (", ".join(parts[:-1]) + " and " + parts[-1] if len(parts) > 1 else parts[0]) + ".") if parts else ""


def text_of(pack: dict) -> str:
    return json.dumps(pack, indent=1, ensure_ascii=False) + "\n"


def file_name(title: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", str(title or "").lower()).strip("-")[:60] or "pack"
    return slug + SUFFIX


# ── opening a pack: what it holds, and what is here already ─────────────────────────────────────────────────────

def _exists(item: dict) -> bool:
    from . import skills, user_tools
    kind, name = item["kind"], item["name"]
    if kind == "skill":
        return (skills.folder(_workspace()) / name / skills.FILE).is_file()
    if kind == "tool":
        return (user_tools.folder(_workspace()) / f"{name}.py").is_file()
    if kind == "board":
        return any(str(b.get("name") or "").casefold() == name.casefold() for b in _boards()["boards"])
    return kind == "pin" and _pin_there(item["widget"]["pin"]) is not None


def _plain(text) -> str:
    return "\n".join(line.rstrip() for line in str(text or "").replace("\r\n", "\n").split("\n")).strip()


def _same(item: dict) -> bool:
    """What the person has under this name is the same as the pack's (so Skip is what they mean)."""
    from . import skills, user_tools
    kind, name = item["kind"], item["name"]
    try:
        if kind == "skill":
            path = skills.folder(_workspace()) / name / skills.FILE
            return path.is_file() and _plain(path.read_text(encoding="utf-8", errors="replace")) == _plain(item["text"])
        if kind == "tool":
            path = user_tools.folder(_workspace()) / f"{name}.py"
            return path.is_file() and _plain(path.read_text(encoding="utf-8", errors="replace")) == _plain(item["code"])
        if kind == "pin":
            return _pin_there(item["widget"]["pin"]) is not None
        if kind == "board":
            here = next((b for b in _boards()["boards"] if str(b.get("name") or "").casefold() == name.casefold()), None)
            return here is not None and json.dumps([_widget(_widget_out(w), "") for w in here["widgets"]],
                                                   sort_keys=True) == json.dumps(item["board"]["widgets"], sort_keys=True)
    except Exception:       # cannot tell: it is not called the same, and Keep both stays the careful default
        return False
    return False


def _pin_gap(pin: dict, coming: set) -> str:
    """Why a pinned answer could not be placed here (its tool is neither here nor in the pack), or ''."""
    from . import pins
    if pin.get("tool") == "my_tools" and str((pin.get("args") or {}).get("tool") or "") in coming:
        return ""
    try:
        pins.question(pin.get("tool"), pin.get("args") or {})
    except HTTPException as wrong:
        return str(wrong.detail)
    except Exception:
        return "Its question cannot be asked here."
    return ""


def _left_out(item: dict, coming: set) -> list[dict]:
    """A board's or a pin's pinned answers that would be left out here, each with why."""
    widgets = [item["widget"]] if item["kind"] == "pin" else item["board"]["widgets"] if item["kind"] == "board" else []
    return [{"title": w["title"], "why": why} for w in widgets if "pin" in w
            for why in [_pin_gap(w["pin"], coming)] if why]


def _coming(pack: dict) -> set:
    return {i["name"] for i in pack["items"] if i["kind"] == "tool" and not i.get("problem")}


def _pin_there(pin: dict):
    """The widget on the board on screen that asks this question already, if one does."""
    from . import pins
    doc = _boards()
    board = pins._current(doc)
    if board is None:
        return None
    try:
        tool, args = pins.question(pin.get("tool"), pin.get("args") or {})
    except HTTPException:
        tool, args = pin.get("tool"), pin.get("args") or {}
    return next((w for w in board["widgets"] if pins._same(w.get("pin"), tool, args)), None)


def _free(kind: str, name: str, taken) -> str:
    """The name "Keep both" gives: gap_scan_2, market-brief-2, Morning brief 2."""
    for n in range(2, 100):
        candidate = (f"{name[:36]}_{n}" if kind == "tool" else f"{name[:36]}-{n}" if kind == "skill"
                     else f"{name[:36]} {n}")
        if not taken(candidate):
            return candidate
    raise Refused(f"There are too many things called {name}. Rename one first.", 409)


def preview(pack: dict) -> dict:
    """The pack as the person sees it before anything is added: each item, whether its name is taken here, and
    what Keep both would call it."""
    out = []
    coming = _coming(pack)
    for n, item in enumerate(pack["items"]):
        shown = {k: v for k, v in item.items()}
        shown["index"] = n
        shown["exists"] = _exists(item)
        shown["same"] = shown["exists"] and _same(item)                     # "The same as yours"
        if item["kind"] in ("pin", "board"):
            shown["left_out"] = _left_out(item, coming)                     # Which pin stays out, and why
        if item["kind"] == "tool":
            shown["warning"] = TOOL_WARNING
        if item["kind"] == "board" and any("code" in w for w in item["board"]["widgets"]):
            shown["warning"] = WIDGET_WARNING
        lone = item["kind"] == "pin" and shown["left_out"]                 # a single pin that cannot be placed
        shown["choices"] = (["skip"] if item.get("problem") or lone else ["replace", "both", "skip"] if shown["exists"]
                            else ["add", "skip"])
        shown["choice"] = "skip" if item.get("problem") or lone or shown["same"] else (
            "both" if shown["exists"] else "add")
        out.append(shown)
    return {"title": pack["title"], "line": pack["line"], "made": pack["made"], "items": out,
            "holds": _holds(pack["items"])}


# ── adding what the person chose ─────────────────────────────────────────────────────────────────────────────────

def _choice(choices, n: int, item: dict) -> str:
    said = choices.get(str(n)) if isinstance(choices, dict) else None
    said = str(said or "").strip().lower()
    if said not in CHOICES:
        said = "skip" if item.get("problem") or (_exists(item) and _same(item)) else "add"
    return said


def _write_skill(name: str, text: str, replace: bool) -> None:
    from . import skills
    path = skills.folder(_workspace()) / name / skills.FILE
    if path.exists() and not replace:
        raise Refused(f"There is already a skill /{name}.", 409)
    if text.startswith("---"):  # the name in its front matter is the name it is kept under here (Keep both renames it)
        head, sep, rest = text[3:].partition("\n---")
        if sep:
            text = "---" + re.sub(r"(?m)^name:.*$", lambda m: "name: " + name, head, count=1) + sep + rest
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _write_tool(name: str, code: str, replace: bool) -> None:
    from . import user_tools
    path = user_tools.folder(_workspace()) / f"{name}.py"
    if path.exists() and not replace:
        raise Refused(f"There is already a tool called {name}.", 409)
    user_tools.inspect(code, name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(code, encoding="utf-8")


def _renamed_pin(pin: dict, tools: dict) -> dict:
    pin = json.loads(json.dumps(pin))
    if pin.get("tool") == "my_tools" and isinstance(pin.get("args"), dict):
        name = pin["args"].get("tool")
        if name in tools:
            pin["args"]["tool"] = tools[name]
    return pin


def _place_widgets(widgets: list[dict], *, board_name: str | None, replace: bool, tools: dict,
                   left: list | None = None) -> str:
    """Write widgets into the dashboard's document as its widgets are written: a new board (board_name), the board of
    that name replaced, or the board on screen (None). The question of a pin is checked, never asked; a pin whose
    question cannot be asked here (its tool is not here) is left out and said in `left`, and the others go in."""
    from . import pins, workspace
    made = []
    for w in widgets:
        widget = {"id": pins._id("w"), "title": w["title"], "code": w.get("code", ""), "w": w["w"], "h": w["h"],
                  "every": w["every"]}
        if "pin" in w:
            pin = _renamed_pin(w["pin"], tools)
            try:
                pins.question(pin["tool"], pin["args"])       # a tool that is not here is refused, nothing asked
            except HTTPException as wrong:
                if left is None:
                    raise
                left.append({"title": w["title"], "why": str(wrong.detail)})
                continue
            widget["code"] = ""
            widget["pin"] = pin
        made.append(widget)
    if not made:
        raise Refused("None of its pinned answers can be placed here: " + "; ".join(
            f"{x['title']} ({x['why'].rstrip('.')})" for x in (left or [])) + ".")
    with workspace._LOCK:
        doc = pins._doc()
        if board_name is None:
            board = pins._current(doc)
            if board is None:
                board = {"id": pins._id("b"), "name": "My dashboard", "widgets": []}
                doc["boards"].append(board)
            if len(board["widgets"]) + len(made) > 60:
                raise Refused(f"The board {board.get('name')!r} holds 60 widgets, as many as a board takes.", 409)
            board["widgets"].extend(made)
        else:
            board = next((b for b in doc["boards"] if str(b.get("name") or "").casefold() == board_name.casefold()),
                         None) if replace else None
            if board is not None:
                board["widgets"] = made
            else:
                if len(doc["boards"]) >= 40:
                    raise Refused("The dashboard holds 40 boards, as many as it takes.", 409)
                board = {"id": pins._id("b"), "name": board_name, "widgets": made}
                doc["boards"].append(board)
        if not doc.get("current"):
            doc["current"] = board["id"]
        workspace.put("dashboards", doc)
    return board["id"]


def add(pack: dict, choices=None) -> dict:
    """Add the chosen items and report what was added, what was skipped and which boards to open."""
    from . import skills, user_tools
    engine = _engine()
    added, refused, boards = [], [], []
    tools: dict[str, str] = {}
    indexed = list(enumerate(pack["items"]))
    indexed.sort(key=lambda pair: ORDER.index(pair[1]["kind"]))
    for n, item in indexed:
        choice = _choice(choices, n, item)
        kind, name = item["kind"], item["name"]
        if choice == "skip":
            continue
        try:
            if kind in RETIRED:
                raise Refused(item["problem"])
            exists = _exists(item)
            replace = exists and choice == "replace"
            if exists and choice == "add":
                choice = "both"
            if kind == "skill":
                final = _free("skill", name, lambda c: (skills.folder(_workspace()) / c / skills.FILE).exists()) \
                    if exists and choice == "both" else name
                _write_skill(final, item["text"], replace)
                engine.push({"type": "skills_changed", "name": final, "saved": True, "replaced": replace, "quiet": True})
                added.append({"kind": kind, "name": final, "said": f"the skill /{final}", "replaced": replace})
            elif kind == "tool":
                if item.get("refused"):
                    raise Refused(item["refused"])
                if item.get("problem"):
                    raise Refused(f"It does not load: {item['problem']}")
                final = _free("tool", name, lambda c: (user_tools.folder(_workspace()) / f"{c}.py").exists()) \
                    if exists and choice == "both" else name
                _write_tool(final, item["code"], replace)
                tools[name] = final
                engine.push({"type": "tools_changed", "name": final, "saved": True, "made": True})
                added.append({"kind": kind, "name": final, "said": f"the tool {final}", "replaced": replace})
            elif kind == "pin":
                there = _pin_there(item["widget"]["pin"])
                if there is not None and replace:
                    _drop_widget(there["id"])
                boards.append(_place_widgets([item["widget"]], board_name=None, replace=False, tools=tools))
                added.append({"kind": kind, "name": name, "said": f"the pinned answer {name}",
                              "replaced": there is not None and replace})
            else:
                final = name
                if exists and choice == "both":
                    final = _free("board", name, lambda c: any(str(b.get("name") or "").casefold() == c.casefold()
                                                               for b in _boards()["boards"]))
                left = []
                boards.append(_place_widgets(item["board"]["widgets"], board_name=final, replace=replace, tools=tools,
                                             left=left))
                without = ("; without " + ", ".join(f"its pinned answer {x['title']} ({x['why'].rstrip('.')})"
                                                     for x in left)) if left else ""
                added.append({"kind": kind, "name": final, "said": f"the board {final}{without}", "replaced": replace,
                              "left_out": left})
        except HTTPException as wrong:
            refused.append({"kind": kind, "name": name, "why": str(wrong.detail)})
        except Exception:       # one thing that could not be added never stops the others
            refused.append({"kind": kind, "name": name, "why": f"The Terminal could not add the {WORDS[kind]} {name}."})
    if boards:
        engine.push({"type": "workspace_section", "section": "dashboards", "by": ""})
    if added:
        engine.push({"type": "packs_added", "title": pack["title"], "added": added})
    fresh = [a["said"] for a in added if not a.get("replaced")]
    again = [a["said"] for a in added if a.get("replaced")]                  # What Replace replaced, said so
    said = " ".join(part for part in ("Added " + _listed(fresh) + "." if fresh else "",
                                      "Replaced " + _listed(again) + "." if again else "") if part) \
        or "Nothing was added."
    if refused:
        said += " Not added: " + "; ".join(f"the {WORDS[r['kind']]} {r['name']} ({r['why'].rstrip('.')})"
                                            for r in refused) + "."
    return {"added": added, "not": refused, "boards": boards, "said": said}


def _listed(parts: list[str]) -> str:
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def _drop_widget(widget_id: str) -> None:
    from . import pins, workspace
    with workspace._LOCK:
        doc = pins._doc()
        for b in doc["boards"]:
            b["widgets"] = [w for w in b["widgets"] if w.get("id") != widget_id]
        workspace.put("dashboards", doc)


# ── the shelf ────────────────────────────────────────────────────────────────────────────────────────────────────

def _dated(node, today: date):
    """A shelf pack's dates said as {today} and {today+1}: filled in on the day it is added, with `since` that day,
    so a pinned question keeps moving forward with the calendar."""
    if isinstance(node, dict):
        return {k: _dated(v, today) for k, v in node.items()}
    if isinstance(node, list):
        return [_dated(v, today) for v in node]
    if isinstance(node, str):
        def day(m):
            shift = int(m.group(2) or 0) * (-1 if m.group(1) == "-" else 1)
            return (today + timedelta(days=shift)).isoformat()
        return re.sub(r"\{today(?:([+-])(\d+))?\}", day, node)
    return node


def shelf_pack(key: str, today: date | None = None) -> dict:
    from . import shelf
    found = shelf.PACKS.get(key)
    if found is None:
        raise Refused(f"The shelf has no pack {str(key)[:40]!r}.", 404)
    today = today or date.today()
    return read(json.dumps(_dated(found, today)))


def shelf_listing() -> list[dict]:
    """The shelf as the Toolbox shows it: each pack, what it holds, and whether it is here already."""
    from . import shelf
    out = []
    for key, raw in shelf.PACKS.items():
        pack = shelf_pack(key)
        main = next((i for i in pack["items"] if i["kind"] == raw.get("main")), pack["items"][0])
        out.append({"id": key, "title": pack["title"], "line": pack["line"], "holds": _holds(pack["items"]),
                    "main": {"kind": main["kind"], "name": main["name"]}, "added": _exists(main)})
    return out


# ── for the assistant: the action export ─────────────────────────────────────────────────────────────────────────

def _picks_of(args: dict) -> list[dict]:
    given = args.get("items")
    if isinstance(given, str):
        given = [part.strip() for part in re.split(r"[,\n]", given) if part.strip()]
    picks = []
    for entry in given or []:
        if isinstance(entry, dict):
            picks.append({"kind": str(entry.get("kind") or ""), "name": str(entry.get("name") or "")})
            continue
        kind, _, name = str(entry).partition(":")
        if not name:
            raise Refused(f"Name each item as kind:name (tool:gap_scan, skill:market-brief, board:Markets, "
                          f"pin:US 10-year yield). Check {str(entry)[:40]!r}.")
        picks.append({"kind": kind.strip().lower(), "name": name.strip()})
    if not picks:
        found = things()
        picks = [{"kind": t["kind"], "name": t["name"]} for group in ("skills", "tools")
                 for t in found[group]] + [{"kind": "board", "name": b["id"]} for b in found["boards"] if b["pins"]]
    return picks


def _export_words(args: dict) -> str:
    pack = make(_picks_of(args), args.get("title") or "", args.get("line") or "")
    return f"Save a pack “{pack['title']}” in WORKSPACE, {FOLDER}/{file_name(pack['title'])}: " + \
        ", ".join(f"{WORDS[i['kind']]} {i['name']}" for i in pack["items"])[:140]


def _export(args: dict, call) -> dict:
    pack = make(_picks_of(args), args.get("title") or "", args.get("line") or "")
    root = Path(call.workspace())
    name = file_name(pack["title"])
    path = root / FOLDER / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text_of(pack), encoding="utf-8")
    call.push({"type": "workspace_changed", "path": f"{FOLDER}/{name}"})
    left = left_out_of(pack)
    return {"saved": f"{FOLDER}/{name}", "title": pack["title"],
            **({"left_out": [f"{x['board']}: {x['title']} ({x['why'].rstrip('.')})" for x in left]} if left else {}),
            "holds": [f"{WORDS[i['kind']]} {i['name']}" for i in pack["items"]],
            "say": f"Saved the pack in WORKSPACE as {FOLDER}/{name}. Tell the person where it is: they can send that "
                   "file to someone, who opens it with Import a file at the foot of their Toolbox. "
                   "You cannot open a pack yourself. Only the person imports one."
                   + (" Tell them too that these pinned answers will be left out where it is opened, because their "
                      "tool is not in the pack (left_out)." if left else "")}


terminal_actions.register_action("export", {
    "line": "Share skills, tools, pinned answers or boards in one pack file. Save it under packs/ in the workspace "
            "and tell the person where it is. Only the person can open a pack.",
    "params": {
        "title": {"type": "string", "description": "the pack's name, short: \"Morning kit\""},
        "items": {"type": "array", "items": {"type": "string"},
                  "description": "List each item as kind:name (tool:gap_scan, skill:market-brief, "
                                 "board:Markets at a glance, pin:US 10-year yield). Include each pin's tool "
                                 "automatically. Leave empty for all skills, tools and boards with pins."},
        "line": {"type": "string", "description": "one line of what the pack is for"}},
    "required": ["title"],
    "acts": True,
    "ask": _export_words,
}, _export)


# ── the Toolbox's routes ─────────────────────────────────────────────────────────────────────────────────────────

BY_HAND = ("Add packs in the Toolbox of the Terminal's own window. "
           "A program or an assistant cannot do it.")


def _by_hand(request: Request) -> None:
    """The Terminal's own window, as its browser says (server.py's _terminal_window): a program that calls the engine
    sends neither header, an assistant's shell included."""
    headers = request.headers
    host = (headers.get("host") or "").strip().lower()
    origins = headers.getlist("origin")
    if origins and (len(origins) > 1 or not host or origins[0].strip().lower() != "http://" + host):
        raise HTTPException(403, BY_HAND)
    site = (headers.get("sec-fetch-site") or "").strip().lower()
    if not (site == "same-origin" or (not site and origins)):
        raise HTTPException(403, BY_HAND)


def register(app, guard, json_body, ctx):
    """Only the Terminal window can add packs, including packs from the shelf."""
    global _ctx
    _ctx = ctx
    from starlette.concurrency import run_in_threadpool

    @app.get("/api/packs/things")
    def packs_things(request: Request):
        guard(request, False)
        return things()

    @app.post("/api/packs/export")
    async def packs_export(request: Request):
        guard(request)
        body = await json_body(request)
        pack = await run_in_threadpool(lambda: make(body.get("items"), body.get("title") or "", body.get("line") or ""))
        return {"name": file_name(pack["title"]), "text": text_of(pack), "holds": _holds(pack["items"]),
                "title": pack["title"], "left_out": left_out_of(pack)}

    @app.post("/api/packs/read")
    async def packs_read(request: Request):
        guard(request)
        body = await json_body(request, MOST_BYTES + 65536)
        return await run_in_threadpool(lambda: preview(read(body.get("text"))))

    @app.post("/api/packs/add")
    async def packs_add(request: Request):
        guard(request)
        _by_hand(request)
        body = await json_body(request, MOST_BYTES + 65536)
        pack = read(body.get("text"))
        return await run_in_threadpool(lambda: add(pack, body.get("choices")))

    @app.get("/api/packs/shelf")
    def packs_shelf(request: Request):
        guard(request, False)
        return {"shelf": shelf_listing()}

    @app.get("/api/packs/shelf/{key}")
    def packs_shelf_one(key: str, request: Request):
        guard(request, False)
        pack = shelf_pack(key)
        return {**preview(pack), "text": text_of({FORMAT: VERSION, **pack})}

    @app.post("/api/packs/shelf/{key}")
    async def packs_shelf_add(key: str, request: Request):
        # One click: what is here already of the pack's other things (its tool, say) is kept as it is, not doubled.
        guard(request)
        _by_hand(request)
        body = await json_body(request)
        pack = shelf_pack(key)
        choices = body.get("choices")
        if not isinstance(choices, dict):
            choices = {str(n): "skip" if _exists(item) else "add" for n, item in enumerate(pack["items"])}
        return await run_in_threadpool(lambda: add(pack, choices))
