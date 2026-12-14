"""Pins: an answer's table or chart kept on the dashboard, refreshed by itself at no credit cost.

What the person sees: under an answer the
assistant read from a data tool, **Pin to dashboard**; one click, a small box (title, board, how often), and the same
rows are a widget on WORKSPACE > DASHBOARD. No model runs when it refreshes: the Terminal asks the same tool the same
question again, through the one dispatcher every door uses (server.py _tool_dispatch).

A PIN IS A WIDGET of the dashboard's own document (workspace.json, section "dashboards", engine/workspace.py), drawn
and saved as its widgets are, with one more key, `pin`, and no code:
    {"id": "w…", "title": "AAPL daily closes", "code": "", "w": 6, "h": 6, "every": 0 | 60 | 300 | 3600,
     "pin": {"tool": "lse_data", "args": {"tool": "get_candles", "args": {...}},
             "view": "table" | "chart", "column": "close" (the chart's line, optional),
             "since": "2026-12-10" (optional: the question's dates move forward by the days since then)}}
`every` 0 is "when the board opens". The rows are never stored: each window asks POST /api/pins/run, which answers
from a short cache (a second window, or the board drawn again, costs nothing) and keeps the last good answer, so a
refresh that fails shows the last rows and says why.

Which tools may be pinned: the ones that only read. lse_data (any of the data server's tools but its help), a saved
tool through my_tools that does not act, get_candles (LSE data or an imported file: a broker's prices stay with the
chart and the ticket, as the dashboard's rule has it), get_economics, get_positions, get_fills. Never one that acts.

For the assistant, two actions of `terminal` (engine/terminal_actions.py): `pin` (an act: the person allows it on the
card) and `dashboard` (a read: what is on the boards, so "what's on my dashboard" is answered and nothing is pinned
twice; open=true shows the board).

Failure handling: a question that cannot be pinned is refused in a sentence that says why; a tool's refusal on a
refresh keeps the last good rows and carries the tool's own words; an answer that is words, not a table, is shown as
its words. Never a traceback.
Verify: tests/test_pins.py; tests/test_pins.mjs; by hand, WORKSPACE > DASHBOARD.
"""
from __future__ import annotations

import csv
import json
import re
import secrets
import threading
import time
from collections import OrderedDict
from datetime import date, datetime, timedelta, timezone

from fastapi import HTTPException, Request

from . import terminal_actions
from .terminal_actions import inner_args

PINNABLE = ("lse_data", "my_tools", "get_candles", "get_economics", "get_positions", "get_fills")
EVERY = {0: "when the board opens", 60: "every minute", 300: "every 5 minutes", 3600: "every hour"}
REFRESH = {"open": 0, "board": 0, "opens": 0, "0": 0, "1m": 60, "minute": 60, "60": 60, "5m": 300, "300": 300,
           "1h": 3600, "hour": 3600, "3600": 3600}
MOST_ROWS = 2000
MOST_COLUMNS = 30
MOST_CELL = 200
DATE_KEYS = {"start", "end", "from", "to", "date", "start_date", "end_date", "since", "until"}
HIDDEN = {"id", "created_at", "updated_at", "export"}
LINE_FIRST = ("close", "value", "yield", "price", "last", "last_price", "actual", "rate", "equity", "balance")
NOT_A_LINE = {"volume", "trades", "count", "open_interest", "dte"}
TIME_FIRST = ("date", "time_utc", "timestamp_utc", "timestamp", "time", "datetime", "ts", "t")
WORDS = {"utc": "UTC", "pnl": "P&L", "iv": "IV", "dte": "DTE", "id": "ID", "yoy": "YoY", "mom": "MoM", "qoq": "QoQ",
         "usd": "USD", "eps": "EPS", "ttm": "TTM", "cot": "COT", "pct": "%", "percent": "%"}

_NUMBER = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
_FIGURE = re.compile(r"[-+]?\d[\d,]*(?:\.\d+)?\s?(?:%|[KMBT]|bp|Index)?")
_TIME = re.compile(r"(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?)?\s*(Z|UTC|[+-]\d{2}:?\d{2})?")
_lock = threading.Lock()
_answers: "OrderedDict[str, tuple[float, dict]]" = OrderedDict()     # the last answer of each question
_good: "OrderedDict[str, tuple[float, dict]]" = OrderedDict()        # the last answer that was a table
_KEPT = 128


class NotPinned(HTTPException):
    """A question that cannot be pinned, said in a sentence."""

    def __init__(self, sentence: str, status: int = 400):
        super().__init__(status, sentence)


# ── which questions ──────────────────────────────────────────────────────────────────────────────────────────────

def _data_tools() -> list[str]:
    from .lse_mcp import catalogue
    return [name for name, _, _ in catalogue()]


def _object(value) -> dict:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return {}
    return value if isinstance(value, dict) else {}


def question(tool, given, screen: dict | None = None) -> tuple[str, dict]:
    """(tool, args) as a pin keeps them, from what the assistant called; NotPinned says why one cannot be."""
    tool = str(tool or "").strip()
    args = _object(given)
    screen = screen if isinstance(screen, dict) else {}
    if tool.startswith("lse_data."):                # "lse_data.get_candles": the data server's tool by its name
        args, tool = {"tool": tool.split(".", 1)[1], "args": args}, "lse_data"
    elif tool not in PINNABLE:
        if tool in _data_tools():
            args, tool = {"tool": tool, "args": args}, "lse_data"
        else:
            from . import my_tools
            if tool in {row["name"] for row in my_tools.entries()}:
                args, tool = {"tool": tool, "args": args}, "my_tools"
            else:
                raise NotPinned(f"{tool[:60] or 'That'} is not a tool whose answer can be pinned. A pin keeps the "
                                f"answer of a tool that only reads: {', '.join(PINNABLE)}, or a saved tool.")
    elif tool == "get_candles" and any(key in args for key in ("market", "start", "end")):
        args, tool = {"tool": "get_candles", "args": args}, "lse_data"      # the data server's, by its parameters
    if tool == "lse_data":
        name = str(args.get("tool") or "").strip()
        inner = inner_args(args, "tool", "into")
        if name in ("", "help", "list"):
            raise NotPinned("That answer is the list of the data server's tools, not data, so there is nothing to pin.")
        if name not in _data_tools():
            raise NotPinned(f"The data server has no tool {name[:60]!r}, so it cannot be pinned.")
        return tool, {"tool": name, "args": inner}
    if tool == "my_tools":
        from . import my_tools
        name = str(args.get("tool") or "").strip()
        inner = inner_args(args, "tool", "into")
        if name in ("",) + my_tools.KINDS:
            raise NotPinned("A pin keeps what one saved tool answers: name the tool, not list, help, save or delete.")
        row = next((r for r in my_tools.entries() if r["name"] == name), None)
        if row is None:
            raise NotPinned(f"There is no saved tool {name[:60]!r} to pin.")
        if row["acts"]:
            raise NotPinned(f"{name} changes something when it runs, so it is not pinned: a pin only reads, and "
                            "runs by itself.")
        return tool, {"tool": name, "args": inner}
    if tool == "get_candles":
        provider = str(args.get("provider") or screen.get("provider") or "lse")
        if provider not in ("lse", "userdata"):
            raise NotPinned("A broker's prices stay with the chart and the ticket, so they are not pinned to the "
                            "dashboard. Pin LSE data, or a file in MY DATA.")
        symbol = str(args.get("symbol") or screen.get("symbol") or "").strip()
        if not symbol:
            raise NotPinned("get_candles needs the instrument to pin: say its symbol.")
        kept = {"provider": provider, "symbol": symbol,
                "timeframe": str(args.get("timeframe") or screen.get("timeframe") or "1h")}
        if args.get("limit"):
            kept["limit"] = args["limit"]
        return tool, kept
    return tool, {k: v for k, v in args.items() if k != "into"}


def _day(value) -> date | None:
    match = _TIME.fullmatch(str(value).strip()) if isinstance(value, str) else None
    if not match:
        return None
    try:
        return date(int(match[1]), int(match[2]), int(match[3]))
    except ValueError:
        return None


def _dates(args: dict):
    for key, value in (args or {}).items():
        if isinstance(value, dict):
            yield from _dates(value)
        elif key in DATE_KEYS and _day(value):
            yield _day(value)


def rolling(args: dict, today: date | None = None) -> str | None:
    """Today's date when the question reaches up to now (a date of it within three days of today, or later): its
    dates then move forward with the calendar, so "the last 30 days" stays the last 30 days. None for a question
    about a span that is over."""
    today = today or datetime.now(timezone.utc).date()
    found = list(_dates(args))
    return today.isoformat() if found and max(found) >= today - timedelta(days=3) else None


def rolled(args: dict, since: str | None, today: date | None = None) -> dict:
    """The question as it is asked today: each date moved forward by the days since the pin was made."""
    start = _day(since) if since else None
    today = today or datetime.now(timezone.utc).date()
    shift = (today - start).days if start else 0
    if shift <= 0:
        return args

    def moved(node):
        if isinstance(node, dict):
            return {key: (moved(value) if isinstance(value, dict)
                          else _moved(value, shift) if key in DATE_KEYS and _day(value) else value)
                    for key, value in node.items()}
        return node
    return moved(args)


def _moved(value: str, shift: int) -> str:
    day = _day(value) + timedelta(days=shift)
    return day.isoformat() + value.strip()[10:]


# ── an answer as a table ─────────────────────────────────────────────────────────────────────────────────────────

def _cell(value):
    """(the value to draw, its decimals when it is a number, its epoch seconds when it is a time)."""
    if value is None or value == "":
        return None, None, None
    if isinstance(value, bool):
        return ("Yes" if value else "No"), None, None
    if isinstance(value, (int, float)):
        if isinstance(value, float) and value != value:
            return None, None, None
        places = 0 if isinstance(value, int) or float(value).is_integer() else len(repr(value).split(".")[-1].split("e")[0])
        return value, min(places, 6), None
    if isinstance(value, (dict, list)):
        return json.dumps(value, default=str)[:MOST_CELL], None, None
    text = str(value).strip()
    if _NUMBER.fullmatch(text) and len(text) <= 24:
        number = float(text)
        if "." not in text and "e" not in text.lower() and abs(number) < 2 ** 53:
            return int(number), 0, None
        return number, min(len(text.split(".")[1].lower().split("e")[0]) if "." in text else 0, 6), None
    match = _TIME.fullmatch(text)
    if match:
        try:
            parts = [int(match[i] or 0) for i in range(1, 7)]
            moment = datetime(*parts, tzinfo=timezone.utc)
            zone = match[7]
            if zone and zone not in ("Z", "UTC"):
                sign = 1 if zone[0] == "+" else -1
                hours, minutes = int(zone[1:3]), int(zone[-2:])
                moment -= sign * timedelta(hours=hours, minutes=minutes)
            return text, None, moment.timestamp()
        except ValueError:
            pass
    return text[:MOST_CELL], None, None


def _label(name: str) -> str:
    words = [WORDS.get(word.lower(), word) for word in re.split(r"[_\s]+", str(name).strip()) if word]
    if not words:
        return str(name)
    first = words[0]
    return " ".join([first[:1].upper() + first[1:]] + words[1:])


def _short_time(epoch: float, dated: bool, seconds: bool, one_day: bool = False) -> str:
    moment = datetime.fromtimestamp(epoch, timezone.utc)
    if dated:
        return moment.strftime("%Y-%m-%d")
    if one_day:                             # the day is said once, in the column's head
        return moment.strftime("%H:%M:%S" if seconds else "%H:%M")
    return moment.strftime("%Y-%m-%d %H:%M:%S" if seconds else "%Y-%m-%d %H:%M")


def _day_words(epoch: float) -> str:
    moment = datetime.fromtimestamp(epoch, timezone.utc)
    return f"{moment.day} {moment.strftime('%b')} {moment.year}"


def shape(names: list, records: list, note: str = "", empty: str = "") -> dict:
    """A table of `records` (dicts by column name, raw values) as the dashboard draws it."""
    seen, order = set(), []
    for name in names:
        name = str(name)
        if name and name not in seen:
            seen.add(name)
            order.append(name)
    records = records[:MOST_ROWS]
    cells = {name: [_cell(record.get(name)) for record in records] for name in order}
    keep = [name for name in order if name.lower() not in HIDDEN]
    columns, times, numbers = [], [], []
    for name in keep[:MOST_COLUMNS]:
        given = [c for c in cells[name] if c[0] is not None]
        column = {"key": name, "label": _label(name)}
        if given and all(c[2] is not None for c in given):
            column["kind"] = "time"
            times.append(name)
        elif given and all(isinstance(c[0], (int, float)) and not isinstance(c[0], bool) for c in given):
            # A whole number among figures with places (1.0 beside 0.49) takes the column's places, it does not vote
            # for none; the column's places are the commonest among the rest.
            parted = [c[1] or 0 for c in given if c[1]]
            places = parted or [0]
            column.update(kind="number", decimals=max(set(places), key=lambda p: (places.count(p), p)))
            # Figures of different sizes in one column (EUR/USD 1.08808 beside AAPL 348.52: a watchlist) each keep
            # their own places on the page; a column of one size is lined up on the column's.
            sizes = [len(str(int(abs(c[0])))) for c in given if abs(c[0]) >= 1]
            if sizes and max(sizes) - min(sizes) >= 2 and len(set(parted)) > 1:
                column["mixed"] = True
            numbers.append(name)
        else:
            column["kind"] = "text"
            if given and all(isinstance(c[0], (int, float)) or _FIGURE.fullmatch(str(c[0])) for c in given):
                column["align"] = "right"           # figures with their unit ("0.3%", "1730K") line up as numbers do
        columns.append(column)
    # A day's candle carries its first minute and its session's date: the date says it, once.
    if "date" in times:
        dates = [c[0] for c in cells["date"]]
        for other in [t for t in times if t != "date"]:
            if all(c[2] is None or (d is not None and str(c[0])[:10] == str(d)[:10]) for c, d in zip(cells[other], dates)):
                # the date stands where the time it says stood (a candle's time leads; its date came last)
                at = next(i for i, c in enumerate(columns) if c["key"] == other)
                dated = next(c for c in columns if c["key"] == "date")
                columns = [c for c in columns if c["key"] not in (other, "date")]
                columns.insert(min(at, len(columns)), dated)
                times.remove(other)
    when = next((t for t in TIME_FIRST if t in times), times[0] if times else None)
    rows = []
    for i in range(len(records)):
        rows.append({column["key"]: cells[column["key"]][i][0] for column in columns})
    for name in times:
        epochs = [c[2] for c in cells[name] if c[2] is not None]
        dated = all(datetime.fromtimestamp(e, timezone.utc).strftime("%H:%M:%S") == "00:00:00" for e in epochs)
        seconds = any(datetime.fromtimestamp(e, timezone.utc).second for e in epochs)
        one_day = name == when and not dated and len(epochs) > 1 and len({_day_words(e) for e in epochs}) == 1
        for i, row in enumerate(rows):
            epoch = cells[name][i][2]
            if epoch is not None:
                row[name] = _short_time(epoch, dated, seconds, one_day)
        if name == when and (name in TIME_FIRST or one_day):
            next(c for c in columns if c["key"] == name)["label"] = (
                "Date" if dated else (_day_words(epochs[0]) if one_day else _label(name).split(",")[0].replace(" UTC", ""))
                + ", UTC")
    # The columns stand in the order the tool gave them; a row's time is not moved to the front
    epochs = [cells[when][i][2] for i in range(len(records))] if when else None
    if when and len([e for e in epochs if e is not None]) >= 2:
        firsts = [e for e in epochs if e is not None]
        # History reads newest first (a schedule, with times still to come, in its own order); a chart sorts itself.
        if firsts[0] < firsts[-1] and firsts[-1] <= time.time():
            rows.reverse()
            epochs.reverse()
    line = next((n for n in LINE_FIRST if n in numbers), next((n for n in numbers if n.lower() not in NOT_A_LINE),
                                                              numbers[0] if numbers else None))
    return {"columns": columns, "rows": rows, "count": len(rows), "time": when, "t": epochs if when else None,
            "numbers": numbers, "chart": bool(when and numbers and len(rows) >= 2), "line": line,
            "note": " ".join(str(note or "").split())[:300], "words": "", "empty": empty or "No rows in this answer now."}


def _csv_block(lines: list[str]):
    """The longest run of lines that reads as CSV under a header of names: (header, rows, where it starts)."""
    best, i = None, 0
    while i < len(lines):
        try:
            header = next(csv.reader([lines[i]]))
        except (csv.Error, StopIteration):
            i += 1
            continue
        names = [h.strip() for h in header]
        if len(names) < 2 or not all(names) or len(set(names)) < len(names) or any(_NUMBER.fullmatch(n) for n in names) \
                or any(len(n) > 60 for n in names):
            i += 1
            continue
        rows, j = [], i + 1
        while j < len(lines) and lines[j].strip() and not lines[j].startswith("[Cut here"):
            try:
                row = next(csv.reader([lines[j]]))
            except (csv.Error, StopIteration):
                break
            if len(row) != len(names):
                break
            rows.append(row)
            j += 1
        if best is None or len(rows) > len(best[1]):
            best = (names, rows, i)
        i = max(j, i + 1)
    return best


def _records_of(data):
    """(column names, records, the words for none) of a JSON answer, or None when it holds no table."""
    if isinstance(data, list):
        if data and all(isinstance(x, dict) for x in data):
            names = []
            for x in data[:200]:
                names += [k for k in x if k not in names]
            return names, data, ""
        if data and all(isinstance(x, list) for x in data):
            width = max(len(x) for x in data)
            names = [f"Column {n + 1}" for n in range(width)]
            return names, [dict(zip(names, x)) for x in data], ""
        return None
    if not isinstance(data, dict):
        return None
    if isinstance(data.get("columns"), list) and isinstance(data.get("rows") or data.get("data"), list):
        names = [str(c.get("name") if isinstance(c, dict) else c) for c in data["columns"]]
        body = data.get("rows") or data.get("data")
        if all(isinstance(r, list) for r in body):
            return names, [dict(zip(names, r)) for r in body], ""
    accounts = data.get("accounts")
    if isinstance(accounts, list) and accounts and all(isinstance(a, dict) for a in accounts):
        # One entry per connected account (get_positions, get_fills): their records in one table, with the account.
        kind = next((k for a in accounts for k in ("positions", "fills") if isinstance(a.get(k), list)), None)
        if kind:
            names, records = ["account"], []
            for a in accounts:
                for record in a.get(kind) or []:
                    if isinstance(record, dict):
                        names += [k for k in record if k not in names]
                        records.append({"account": a.get("label") or a.get("broker") or "", **record})
            return names, records, "No open positions now." if kind == "positions" else "No fills yet."
    lists = [(key, value) for key, value in data.items()
             if isinstance(value, list) and value and all(isinstance(x, dict) for x in value)]
    for key, value in data.items():
        if isinstance(value, dict):
            lists += [(k, v) for k, v in value.items() if isinstance(v, list) and v and all(isinstance(x, dict) for x in v)]
    if lists:
        prefer = ("candles_utc", "rows", "data", "items", "results", "records", "events", "series", "contracts",
                  "instruments", "fills", "positions")
        key, value = sorted(lists, key=lambda kv: (prefer.index(kv[0]) if kv[0] in prefer else len(prefer),
                                                   -len(kv[1])))[0]
        return _records_of(value)
    flat = {}
    for key, value in data.items():
        if isinstance(value, dict):
            flat.update({f"{key}.{k}" if k in data else k: v for k, v in value.items()
                         if not isinstance(v, (dict, list))})
        elif not isinstance(value, list):
            flat[key] = value
    if flat:
        return ["Field", "Value"], [{"Field": _label(k), "Value": v} for k, v in flat.items()], ""
    return None


def table(text: str) -> dict:
    """What a tool answered, as the dashboard draws it: a table (CSV after the tool's own first line, or JSON), else
    its words (`words`, no columns)."""
    text = str(text or "").strip()
    lines = text.splitlines()
    block = _csv_block(lines)
    if block and block[1]:
        names, rows, at = block
        return shape(names, [dict(zip(names, row)) for row in rows], " ".join(lines[:at]))
    start = min([i for i in (text.find("{"), text.find("[")) if i >= 0] or [-1])
    if start >= 0:
        try:
            data, end = json.JSONDecoder().raw_decode(text[start:])
        except ValueError:
            data = None
        found = _records_of(data) if data is not None else None
        if found:
            names, records, empty = found
            return shape(names, records, text[:start], empty)
    if block and all(re.fullmatch(r"[A-Za-z_][\w.]{0,39}", name) for name in block[0]):
        names, _, at = block                    # a header of column names and no rows: the table is empty today
        return shape(names, [], " ".join(lines[:at]))
    return {"columns": [], "rows": [], "count": 0, "time": None, "t": None, "numbers": [], "chart": False,
            "line": None, "note": "", "words": " ".join(text.split())[:600], "empty": ""}


# ── asking again ─────────────────────────────────────────────────────────────────────────────────────────────────

def _key(tool: str, args: dict) -> str:
    return json.dumps([tool, args], sort_keys=True, default=str)


def _remember(store: OrderedDict, key: str, value) -> None:
    store[key] = value
    store.move_to_end(key)
    while len(store) > _KEPT:
        store.popitem(last=False)


def said_to_person(text: str) -> str:
    """A tool's refusal is written for the model ("Tell them that."); the board says it to the person."""
    sentences = re.split(r"(?<=[.!?])\s+", " ".join(str(text or "").split()))
    kept = [s for s in sentences if not re.match(r"(Tell (them|the person)|Do not ask)\b", s)]
    out = " ".join(kept) or str(text or "")
    for said, meant in (("The person checks", "Check"), ("They add", "Add"), ("the person's", "your"),
                        ("The person's", "Your"), ("the person", "you"), ("The person", "You")):
        out = out.replace(said, meant)
    return out[:400]


def ask(ctx, tool: str, args: dict, *, since: str | None = None, max_age: float = 0, call=None) -> dict:
    """The answer of a pinned question as a table, from the cache when it is younger than max_age seconds. A tool that
    refuses or cannot be reached: the last good answer with `failed` (the tool's own words), else its HTTPException."""
    tool, args = question(tool, args)
    asked = rolled(args, since)
    key, now = _key(tool, asked), time.time()
    with _lock:
        hit = _answers.get(key)
    if hit and now - hit[0] <= max(0.0, float(max_age or 0)):
        return {**hit[1], "at": hit[0]}
    try:
        answer = table(call.dispatch(tool, asked) if call is not None else ctx.dispatch(tool, asked))
    except HTTPException as refused:
        reason = said_to_person(refused.detail) if isinstance(refused.detail, str) else "The tool did not answer."
        status = refused.status_code
    except Exception:       # the dispatcher's own failure: said, not raised
        reason, status = f"The Terminal could not ask {tool} again just now.", 502
    else:
        with _lock:
            _remember(_answers, key, (now, answer))
            if answer["columns"]:
                _remember(_good, key, (now, answer))
        return {**answer, "at": now}
    with _lock:
        good = _good.get(key)
    if good:
        return {**good[1], "at": good[0], "failed": reason, "failed_at": now}
    raise HTTPException(status, reason)


# ── the dashboards document ──────────────────────────────────────────────────────────────────────────────────────

def _doc():
    from . import workspace
    doc = workspace.get("dashboards")
    if not isinstance(doc, dict) or not isinstance(doc.get("boards"), list):
        doc = {"version": 1, "current": "", "boards": []}
    doc["boards"] = [b for b in doc["boards"] if isinstance(b, dict)]
    for b in doc["boards"]:
        b["widgets"] = [w for w in (b.get("widgets") if isinstance(b.get("widgets"), list) else []) if isinstance(w, dict)]
    return doc


def _id(prefix: str) -> str:
    return prefix + format(int(time.time() * 1000), "x") + secrets.token_hex(3)


def _current(doc: dict) -> dict | None:
    return next((b for b in doc["boards"] if b.get("id") == doc.get("current")), doc["boards"][0] if doc["boards"] else None)


def _same(pin: dict, tool: str, args: dict) -> bool:
    return isinstance(pin, dict) and pin.get("tool") == tool and _key(tool, pin.get("args") or {}) == _key(tool, args)


def every_of(value) -> int:
    if isinstance(value, (int, float)) and int(value) in EVERY:
        return int(value)
    said = str(value or "open").strip().lower().replace("every ", "").replace(" ", "")
    said = {"5minutes": "5m", "minute": "1m", "1minute": "1m", "anhour": "1h", "hourly": "1h"}.get(said, said)
    if said not in REFRESH:
        raise NotPinned("refresh is one of: open (when the board opens), 1m, 5m, 1h.")
    return REFRESH[said]


def with_values(ctx, tool: str, args: dict) -> dict:
    """A saved tool's question as a pin keeps it: every value it was answered with,
    its tool's own defaults included, so the pin means the same after the tool's defaults are edited (a pin of
    five_day_move run on its default AAPL showed NVDA once the default was changed). Anything that cannot be read is
    kept as it was asked: the pin still runs, as a pin made before this did."""
    if tool != "my_tools":
        return args
    name, inner = str(args.get("tool") or ""), dict(args.get("args") or {})
    try:
        from pathlib import Path
        from . import user_tools
        found = next((t for t in user_tools.listing(Path(ctx.workspace())) if t["name"] == name), None)
        if found is not None and not found.get("problem"):
            inner = user_tools.values(found, inner)
    except Exception:  # noqa: BLE001 - the values as asked: never a reason not to pin
        return args
    return {**args, "tool": name, "args": inner}


def add(ctx, *, title: str, tool: str, args: dict, view: str = "table", every=0, board: str = "",
        column: str = "", screen: dict | None = None, call=None) -> dict:
    """Pin one question to a board (the one named, made when there is none of that name; else the board on screen).
    Asks the tool once first, so a question that gives no table is refused before anything is kept."""
    from . import workspace
    tool, asked = question(tool, args, screen)
    args = with_values(ctx, tool, asked)            # What it was answered with, defaults included
    every = every_of(every)
    since = rolling(asked)                          # dates move only when the question itself reached up to now
    answer = ask(ctx, tool, args, since=since, max_age=60, call=call)
    if answer.get("failed"):
        raise HTTPException(502, answer["failed"])
    if not answer["columns"]:
        raise NotPinned("That answer is words, not a table or a series, so there is nothing to keep on the dashboard: "
                        + (answer["words"][:200] or "it was empty."))
    view = "chart" if str(view or "").lower() in ("chart", "line", "line chart") and answer["chart"] else "table"
    title = " ".join(str(title or "").split())[:80] or suggest(tool, args)
    column = str(column or "")
    if column and column not in answer["numbers"]:
        column = ""
    with workspace._LOCK:       # one read-change-write: a window's save waits (workspace.put takes the same lock)
        doc = _doc()
        wanted = str(board or "").strip()[:40]
        chosen = next((b for b in doc["boards"] if wanted and (b.get("id") == wanted or
                       str(b.get("name") or "").casefold() == wanted.casefold())), None)
        if chosen is None and wanted:
            chosen = {"id": _id("b"), "name": wanted, "widgets": []}
            doc["boards"].append(chosen)
        chosen = chosen or _current(doc)
        if chosen is None:
            chosen = {"id": _id("b"), "name": "My dashboard", "widgets": []}
            doc["boards"].append(chosen)
        if not doc.get("current"):
            doc["current"] = chosen["id"]
        there = next((w for w in chosen["widgets"] if _same(w.get("pin"), tool, args)
                      or _same(w.get("pin"), tool, asked)), None)
        if there:
            return {"id": there["id"], "board": chosen["id"], "board_name": chosen.get("name") or "",
                    "title": there.get("title") or title, "already": True, "view": there["pin"].get("view", "table"),
                    "every": there.get("every", 0), "rows": answer["count"]}
        if len(chosen["widgets"]) >= 60:
            raise NotPinned(f"The board {chosen.get('name')!r} holds 60 widgets, as many as a board takes. Pin to "
                            "another board.", 409)
        pin = {"tool": tool, "args": args, "view": view}
        if column:
            pin["column"] = column
        if since:
            pin["since"] = since
        widget = {"id": _id("w"), "title": title, "code": "", "w": 6, "h": 6, "every": every, "pin": pin}
        chosen["widgets"].append(widget)
        workspace.put("dashboards", doc)
    ctx.push({"type": "workspace_section", "section": "dashboards", "by": ""})
    ctx.push({"type": "pin_added", "id": widget["id"], "board": chosen["id"], "title": title,
              **({"call": call.card} if call is not None and getattr(call, "card", "") else {})})
    return {"id": widget["id"], "board": chosen["id"], "board_name": chosen.get("name") or "", "title": title,
            "already": False, "view": view, "every": every, "rows": answer["count"]}


def suggest(tool: str, args: dict) -> str:
    """A title for a pin, from its question: "AAPL daily candles", "US economic calendar"."""
    frames = {"1d": "daily", "1w": "weekly", "1h": "hourly", "4h": "4-hour", "1m": "1-minute", "5m": "5-minute",
              "15m": "15-minute", "30m": "30-minute", "1mo": "monthly"}
    if tool in ("lse_data", "my_tools"):
        name, inner = str(args.get("tool") or ""), args.get("args") or {}
        if tool == "my_tools":
            # A person's tool by its name in words ("Close move · AAPL"), not its code name
            subject = terminal_actions.subject(inner)
            words = name.split(".", 1)[-1].replace("_", " ").strip()
            words = words[:1].upper() + words[1:]
            return " · ".join(part for part in (words, subject) if part)[:80]
        subject = next((str(inner[k]) for k in ("symbol", "underlying", "code", "query", "country", "dataset")
                        if isinstance(inner.get(k), (str, int)) and str(inner.get(k)).strip()), "")
        if re.fullmatch(r"[A-Z]{3}_[A-Z]{3}", subject):          # the data server's EUR_USD is EUR/USD to a person
            subject = subject.replace("_", "/")
        words = {"get_candles": "candles", "get_bond_yields": "yield", "get_economic_calendar": "economic calendar",
                 "get_economic_series": "", "get_option_chain": "option chain", "get_option_flow": "option flow",
                 "get_earnings": "earnings", "get_insider_trades": "insider trades", "get_cot": "Commitments of Traders",
                 "get_latest": "latest", "get_ticks": "ticks", "get_financial_reports": "financials",
                 "get_company": "company", "get_usage": "LSE Data usage", "get_dataset": inner.get("dataset") or "",
                 "get_corporate_actions": "corporate actions", "list_markets": "markets"}.get(
            name, name.removeprefix("get_").replace("_", " "))
        frame = frames.get(str(inner.get("timeframe") or "").lower(), "")
        if name == "get_candles" and str(inner.get("data") or "") == "session_closes":
            frame, words = "", "closes"
        title = " ".join(part for part in (subject, frame, words) if part)
    elif tool == "get_candles":
        title = f"{args.get('symbol')} {frames.get(str(args.get('timeframe')).lower(), args.get('timeframe'))} candles"
    elif tool == "get_economics":
        title = f"{args.get('region') or args.get('country') or ''} economic calendar".strip()
    else:
        title = {"get_positions": "Positions", "get_fills": "Recent fills"}.get(tool, tool)
    title = " ".join(title.split())[:80] or "Pinned answer"
    return title[:1].upper() + title[1:]


def pins() -> dict:
    """Every board, and every pin on it, as the page and the assistant read them."""
    doc = _doc()
    current = _current(doc)
    return {"boards": [{"id": b.get("id"), "name": b.get("name") or "Board", "current": b is current,
                        "widgets": len(b["widgets"])} for b in doc["boards"]],
            "pins": [{"id": w.get("id"), "board": b.get("id"), "board_name": b.get("name") or "",
                      "title": w.get("title") or "", "every": w.get("every") or 0, **w["pin"]}
                     for b in doc["boards"] for w in b["widgets"] if isinstance(w.get("pin"), dict)]}


def asked(pin: dict) -> str:
    """For an assistant: the call a pin makes, by its names: "LSE Data get_candles · AAPL"."""
    tool, args = pin.get("tool") or "", pin.get("args") or {}
    if tool in ("lse_data", "my_tools"):
        inner = args.get("args") or {}
        return " · ".join(part for part in (("LSE Data " if tool == "lse_data" else "saved tool ") + str(args.get("tool")),
                                            terminal_actions.subject(inner)) if part)
    return " · ".join(part for part in (tool, terminal_actions.subject(args)) if part)


def what(pin: dict) -> str:
    """For a person, what a pin asks in words: "AAPL daily candles, from LSE Data", "Close move · AAPL,
    from your tool close_move" (the Allow card, a pack's list); never a call's name."""
    tool, args = pin.get("tool") or "", pin.get("args") or {}
    words = suggest(tool, args)
    if tool == "lse_data":
        return f"{words}, from LSE Data"
    if tool == "my_tools":
        name = str(args.get("tool") or "")
        return f"{words}, from your tool {name}"
    return words


# ── for the assistant: the actions pin and dashboard ─────────────────────────────────────────────────────────────

def _pin_words(args: dict) -> str:
    title = " ".join(str(args.get("title") or "").split())[:60]
    try:
        tool, given = question(args.get("tool"), args.get("tool_args") or args.get("args") or {})
        about = what({"tool": tool, "args": given})
    except HTTPException:
        about = str(args.get("tool") or "")[:40]
    board = str(args.get("board") or "").strip()[:40]
    return (f"Pin “{title}” to " if title else "Pin an answer to ") + (f"the board {board}" if board else "the dashboard") \
        + (f" · {about}" if about else "")


def _pin(args: dict, call) -> dict:
    given = args.get("tool_args")
    if given is None:
        given = args.get("args") or {}
    made = add(call, title=args.get("title") or "", tool=args.get("tool"), args=given, view=args.get("view") or "table",
               every=args.get("refresh") if args.get("refresh") is not None else "open", board=args.get("board") or "",
               column=args.get("column") or "", screen=call.screen, call=call)
    said = (f"Already on the board {made['board_name']!r} as {made['title']!r}; nothing was added."
            if made["already"] else
            f"Pinned {made['title']!r} to the board {made['board_name']!r} as a {made['view']}, refreshing "
            f"{EVERY[made['every']]}. The person sees it under WORKSPACE > DASHBOARD; it refreshes itself with no model "
            "and no credits. Tell them it is there.")
    return {"pinned": made["title"], "board": made["board_name"], "board_id": made["board"], "id": made["id"],
            "view": made["view"], "refresh": EVERY[made["every"]], "rows": made["rows"], "already": made["already"],
            "say": said}


def _every_words(seconds) -> str:
    seconds = seconds if isinstance(seconds, int) and seconds > 0 else 0
    if seconds in EVERY:
        return EVERY[seconds]
    if seconds % 60:
        return f"every {seconds} seconds"
    return f"every {seconds // 60} minutes"


def _dashboard(args: dict, call) -> str:
    found = pins()
    doc = _doc()
    if not doc["boards"] or not any(b["widgets"] for b in doc["boards"]):
        text = ("The dashboard has no widgets yet. Pin an answer with action pin (a table or a series a data tool "
                "gave), or the person adds a coded widget under WORKSPACE > DASHBOARD.")
    else:
        lines = []
        for b in doc["boards"]:
            current = " (on screen)" if b is _current(doc) else ""
            lines.append(f"Board {b.get('name') or 'Board'!r}{current}: {len(b['widgets'])} widget"
                         f"{'' if len(b['widgets']) == 1 else 's'}")
            for w in b["widgets"]:
                pin = w.get("pin") if isinstance(w.get("pin"), dict) else None
                every = _every_words(w.get("every"))
                if pin:
                    lines.append(f"- {w.get('title')!r}: a pinned answer of {asked(pin)}, as a {pin.get('view', 'table')}"
                                 f", refreshing {every}")
                else:
                    lines.append(f"- {w.get('title')!r}: a widget the person coded, refreshing {_every_words(w.get('every'))}")
        text = "\n".join(lines)
    if args.get("open") in (True, "true", "yes", 1):
        board = str(args.get("board") or "").strip()
        chosen = next((b for b in found["boards"] if board and (b["id"] == board or b["name"].casefold() == board.casefold())),
                      None)
        call.push({"type": "pins_open", "board": chosen["id"] if chosen else ""})
        text += "\nThe dashboard is open on the person's screen now."
    return text


terminal_actions.register_action("pin", {
    "line": "Keep a data tool's answer (a table or a series) on the person's dashboard; it refreshes itself with no "
            "model and no credits",
    "params": {
        "title": {"type": "string", "description": "the widget's title, short: \"AAPL daily closes\""},
        "tool": {"type": "string", "description": "the tool that answered: lse_data, my_tools, get_candles, "
                 "get_economics, get_positions or get_fills"},
        "tool_args": {"type": "object", "description": "exactly what that tool was given, e.g. for lse_data "
                      "{\"tool\": \"get_candles\", \"args\": {\"market\": \"us_stocks\", \"symbol\": \"AAPL\", ...}}; "
                      "dates up to today move forward each day"},
        "view": {"type": "string", "enum": ["table", "chart"], "description": "chart: a line over time"},
        "refresh": {"type": "string", "enum": ["open", "1m", "5m", "1h"], "description": "open: when the board opens"},
        "board": {"type": "string", "description": "a board's name (made if there is none); default the one on screen"},
        "column": {"type": "string", "description": "the column a chart draws (default close or value)"}},
    "required": ["title", "tool"],
    "acts": True,
    "ask": _pin_words,
}, _pin)

terminal_actions.register_action("dashboard", {
    "line": "What is on the person's dashboard boards now (each widget's title and what it shows); open=true shows it",
    "params": {"open": {"type": "boolean", "description": "show the dashboard on the person's screen"},
               "board": {"type": "string", "description": "the board to show"}},
    "required": [],
    "acts": False,
}, _dashboard)


# ── the page's routes ────────────────────────────────────────────────────────────────────────────────────────────

def _own(request: Request) -> str:
    return "http://127.0.0.1:%d" % ((request.scope.get("server") or ("127.0.0.1", 7799))[1])


def register(app, guard, json_body, ctx):
    """GET /api/pins (the boards and their pins), POST /api/pins/run (a pin's answer, from the short cache) and
    POST /api/pins (pin a question from the chat's button)."""
    from starlette.concurrency import run_in_threadpool

    def caller(request: Request):
        return ctx.call(tool="pins", door="mcp", engine_url=_own(request))

    @app.get("/api/pins")
    def pins_list(request: Request):
        guard(request, False)
        return pins()

    @app.post("/api/pins/run")
    async def pins_run(request: Request):
        guard(request)
        body = await json_body(request)
        try:
            max_age = min(max(float(body.get("max_age") or 0), 0.0), 3600.0)
        except (TypeError, ValueError):
            max_age = 0.0
        since = body.get("since") if isinstance(body.get("since"), str) else None
        call = caller(request)
        answer = await run_in_threadpool(lambda: ask(ctx, body.get("tool"), body.get("args") or {}, since=since,
                                                     max_age=max_age, call=call))
        tool, args = question(body.get("tool"), body.get("args") or {})
        return {**answer, "title": suggest(tool, args), "what": what({"tool": tool, "args": args}),
                "rolls": bool(since or rolling(args))}

    @app.post("/api/pins")
    async def pins_add(request: Request):
        guard(request)
        body = await json_body(request)
        call = caller(request)
        return await run_in_threadpool(lambda: add(
            ctx, title=body.get("title") or "", tool=body.get("tool"), args=body.get("args") or {},
            view=body.get("view") or "table", every=body.get("every", 0), board=body.get("board") or "",
            column=body.get("column") or "", call=call))
