"""London Strategic Edge's own MCP server, used by the Terminal's agents with the person's LSE key.

The hosted server (`https://mcp.londonstrategicedge.com/mcp`:
prices, ticks, option chains and flow, company profiles and reports, earnings, insiders, the economic calendar and
series, bond yields, Commitments of Traders) is what a customer connects their own Claude or ChatGPT to. Inside the
Terminal nobody connects anything: the engine is the server's client, with the key the Terminal already holds, and
every agent in the rail reaches it through one tool, `lse_data`.

One tool and not the server's twenty-three: the server's menu is 33,561 bytes (read 2026-12-08), more than the
Terminal's whole menu of twenty-seven tools, and a hosted model's turn may declare eight tools of 8,000 characters
each. `lse_data(tool=..., args={...})` carries a catalogue of the server's tools in its description, one line each
with their parameters, and `tool="help"` gives a tool's own full description and schema. The catalogue is the live
server's, asked for without a key and kept six hours (and on disk, for a start without the network); the list
below stands in until the first answer.

The server is stateless: a call is one POST of JSON-RPC `tools/call` with `Authorization: Bearer <key>`, answered
in 20 to 110 ms (measured 2026-12-08). Every rule of the person's plan is the data server's own and comes back in
its words.

Failure handling: no key, a tool the server does not have, the server's own refusal (a plan's limit, a market it
does not serve) and a server that cannot be reached each come back as a sentence the agent can act on, never as a
traceback and never as an empty answer. An answer longer than MOST_CHARS is cut at a line's end and says how many
lines were left out and how to get them.
Verify: tests/test_lse_mcp.py; live, `lse_mcp.call({"tool": "get_usage"}, key)`.
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

import httpx
from fastapi import HTTPException

TOOL = "lse_data"
KEEP_SECONDS = 6 * 3600
RETRY_SECONDS = 120
MOST_CHARS = 18_000          # the agents' bridge hands a tool's answer on up to 20,000 characters
MOST_TOOL_JSON = 7_400       # a hosted model's turn takes a declared tool of 8,000 characters at most
TIMEOUT = httpx.Timeout(60, connect=8)

# The server's tools as read on 2026-12-08 (release 2026.12.08-all-in-one): name, parameters (* required), what it
# gives. Used until the live list is read, and when it cannot be.
SNAPSHOT = (
    ('list_markets', '',
     'The markets this server serves (London Strategic Edge Global Markets) with what each holds'),
    ('search_instruments', 'query, market, underlying, expiry, option_type, limit, offset, cursor',
     "Find instruments by name or symbol and get the exact symbol the other tools take, with each instrument's listing dates and stored history"),
    ('get_latest', 'market*, symbol*, timeframe, data=candles|greeks, adjusted, quantity_units=coin|atomic',
     'The ten newest candles (or option Greeks) of an instrument, as CSV with UTC times'),
    ('get_candles', 'market*, symbol*, start*, end*, timeframe, adjusted, data=candles|greeks|session_closes, max_rows, quantity_units=coin|atomic',
     'OHLCV candles of one instrument between two dates, as CSV with UTC times, read from the same file a download gives'),
    ('get_ticks', 'market*, symbol*, start*, end*, adjusted, max_rows, quantity_units=coin|atomic',
     'Archived ticks as CSV'),
    ('estimate_download', 'market*, symbol*, start*, end*, timeframe, data=candles|greeks, format=parquet|csv, adjusted, quantity_units=coin|atomic',
     'How many rows and bytes a selection has, and the address to download it whole as a file (for code that runs with the key), for data too large to…'),
    ('get_history_range', 'market*, symbol*, start, end',
     'Read stored minute bounds and European daily publication dates'),
    ('get_corporate_actions', 'market*, symbol*, max_dividends',
     "A stock's or fund's splits and, for us_stocks, uk_stocks and ca_stocks, its dividends (ex-date, amount, payment date), newest first"),
    ('get_option_chain', 'underlying*, option_type, expiry, strike_min, strike_max, min_dte, max_dte, limit, offset',
     "The listed, unexpired option contracts of one underlying with last price, today's volume and premium, and the Greeks (iv, delta, gamma, theta, vega)…"),
    ('get_option_flow', 'underlying, min_premium, start, end, order=desc|asc, limit',
     'Prints of the US options tape (OPRA) with their premium, venue and Greeks, newest first'),
    ('get_usage', '',
     'The plan of the key in use and what it has used'),
    ('list_datasets', '',
     "Every dataset served here beside the markets' prices, with its columns, its coverage and the tool that reads it"),
    ('search_dataset', 'dataset*, query, country, limit, offset',
     'The series a dataset holds (a company, a bond, a futures market, an index), each with its symbol, name, country, row count and first and last date'),
    ('get_dataset', 'dataset*, symbol, country, query, start, end, max_rows',
     'Rows of one dataset as CSV, in time order'),
    ('get_company', 'symbol*',
     'One company'),
    ('get_financial_reports', 'symbol*, statement=income|balance|cashflow|ratios|metrics|growth, period=annual|quarter|ttm, limit, fields',
     "A company's reported financials, newest period first"),
    ('get_earnings', 'symbol, start, end, max_rows',
     'The earnings calendar as CSV'),
    ('get_insider_trades', 'symbol*, start, end, max_rows',
     "The trades a company's officers, directors and large holders filed, as CSV in filing order"),
    ('get_economic_calendar', 'country, start, end, query, max_rows',
     'The economic calendar as CSV in time order (UTC)'),
    ('search_economic_series', 'query, country, kind=observation|release|yield, limit, offset',
     "Economic series by country with each one's code, name, unit, frequency, first and last date and latest value"),
    ('get_economic_series', 'code*, kind=observation|release|yield, start, end, max_rows',
     'One economic series as CSV in time order'),
    ('get_bond_yields', 'symbol, country, timeframe=1d|1m|5m|15m|30m|1h|4h, start, end, max_rows',
     "A government bond's yield in per cent as CSV in time order (open, high, low, close; UTC)"),
    ('get_cot', 'symbol*, start, end, max_rows',
     'The weekly Commitments of Traders report of one futures market as CSV in time order'),
)

_lock = threading.Lock()
_state = {"tools": None, "read_at": 0.0, "tried_at": 0.0, "address": ""}


def address() -> str:
    """The server of the issuer this Terminal's key belongs to: the dev replica's for a demo build told so."""
    domain = "lsedemo.com" if os.environ.get("LSE_TERMINAL_KEY_ISSUER") == "demo" else "londonstrategicedge.com"
    return f"https://mcp.{domain}/mcp"


_client = None
_client_lock = threading.Lock()


def _http() -> httpx.Client:
    """One connection, kept between calls. A new one for every call cost a TLS handshake each time: 0.6 to 1.25 s a
    call from a home line against 0.03 to 0.17 s beside the server (measured 2026-12-08 in the frozen Windows
    engine); a skill that reads four things waited three seconds for nothing."""
    global _client
    with _client_lock:
        if _client is None or _client.is_closed:
            _client = httpx.Client(timeout=TIMEOUT, follow_redirects=False, trust_env=False)
        return _client


def _post(body: dict, key: str | None = None, timeout=TIMEOUT) -> dict:
    headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
               "User-Agent": "LSE-Terminal"}
    if key:
        headers["Authorization"] = "Bearer " + key
    try:
        response = _http().post(address(), json=body, headers=headers, timeout=timeout)
    except (httpx.RemoteProtocolError, httpx.ReadError, httpx.WriteError):
        # The kept connection was closed by the far end between two calls: once more, on a new one. Every tool of
        # the server reads; none changes anything.
        response = _http().post(address(), json=body, headers=headers, timeout=timeout)
    raw = response.text
    if response.status_code >= 400 and not raw.lstrip().startswith(("{", "event:", "data:")):
        raise httpx.HTTPStatusError(f"HTTP {response.status_code}", request=response.request, response=response)
    # A stream may include other replies and end with a notification. Match the request ID.
    from lse_terminal.engine.mcp_client import reply_of
    reply = reply_of(raw, response.headers.get("content-type", ""), body.get("id"))
    if not isinstance(reply, dict):
        raise ValueError("not a JSON-RPC reply")
    return reply


def _signature(tool: dict) -> str:
    schema = tool.get("inputSchema") or {}
    props, required = schema.get("properties") or {}, set(schema.get("required") or [])
    parts = []
    for name, spec in props.items():
        choices = spec.get("enum") if isinstance(spec, dict) else None
        parts.append((name + "*" if name in required else name)
                     + ("=" + "|".join(map(str, choices)) if choices and len(choices) <= 8 else ""))
    return ", ".join(parts)


def _one_line(tool: dict, most: int = 150) -> str:
    text = " ".join(str(tool.get("description") or tool.get("title") or "").split())
    for stop in (". ", ": "):
        head, found, _ = text.partition(stop)
        if found and len(head) >= 20:
            text = head
            break
    text = text.rstrip(".:")
    return text if len(text) <= most else text[:most].rsplit(" ", 1)[0] + "…"


def _kept_file() -> Path | None:
    try:
        from lse_terminal.engine import config as cfg
        return cfg.config_dir() / "lse-mcp-tools.json"
    except Exception:       # a test, or a tree without a settings folder
        return None


def _read_server() -> None:
    """Ask the server for its tool list and keep it; on failure keep what there is (or what the last run saved)."""
    now = time.time()
    kept = _kept_file()
    try:
        reply = _post({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, timeout=httpx.Timeout(6, connect=4))
        found = [t for t in reply["result"]["tools"] if isinstance(t, dict) and isinstance(t.get("name"), str)]
        if not found:
            raise ValueError("an empty tool list")
        with _lock:
            _state.update(tools=found, read_at=now)
        if kept is not None:
            try:
                kept.write_text(json.dumps({"address": address(), "tools": found}), encoding="utf-8")
            except OSError:
                pass
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        with _lock:
            known = _state["tools"]
        if known is None and kept is not None:
            try:
                saved = json.loads(kept.read_text(encoding="utf-8"))
                if saved.get("address") == address() and isinstance(saved.get("tools"), list):
                    with _lock:
                        _state["tools"] = saved["tools"]
            except (OSError, ValueError, AttributeError):
                pass
    finally:
        with _lock:
            _state["reading"] = False


def tools(wait: bool = False) -> list[dict] | None:
    """The server's own tool list (its full schemas), or None when it has never been read. Never raises.

    A turn never waits for it: a list that is old, or not yet read, is asked for on a thread of its own and the
    caller gets what there is (the menu then carries the list kept in this file). `wait=True` is for an agent
    that asked for a tool's full description."""
    now = time.time()
    with _lock:
        if _state["address"] != address():
            _state.update(tools=None, read_at=0.0, tried_at=0.0, address=address())
        fresh = _state["tools"] is not None and now - _state["read_at"] < KEEP_SECONDS
        due = not fresh and now - _state["tried_at"] >= RETRY_SECONDS and not _state.get("reading")
        if due:
            _state["tried_at"] = now
            _state["reading"] = True
    if due:
        if wait:
            _read_server()
        else:
            threading.Thread(target=_read_server, daemon=True, name="lse-mcp-tools").start()
    elif wait:
        # A read begun a moment ago for the menu is still on its way: wait for that one, not for nothing. (Without
        # this, `help` for one tool asked in the first second after the menu got the short line kept in this file:
        # seen 2026-12-09 in the check that follows an install.)
        until = time.time() + 7
        while time.time() < until:
            with _lock:
                if not _state.get("reading"):
                    break
            time.sleep(0.05)
    with _lock:
        return _state["tools"]


def catalogue(live: list[dict] | None = None) -> list[tuple[str, str, str]]:
    """(name, parameters, what it gives) for each of the server's tools: the live list, else the one kept here."""
    live = live if live is not None else tools()
    if not live:
        return list(SNAPSHOT)
    return [(t["name"], _signature(t), _one_line(t)) for t in live]


def menu_tool(rows: list[tuple[str, str, str]] | None = None) -> dict:
    """`lse_data` as the agents' menu carries it."""
    rows = rows if rows is not None else catalogue()
    def entry(most):
        lines = "\n".join(f"- {name}({params}): {gives if len(gives) <= most else gives[:most].rsplit(' ', 1)[0] + '…'}"
                          for name, params, gives in rows)
        return {"name": TOOL,
                "description": (
                    "London Strategic Edge's own data, read with the person's LSE key: prices and ticks of stocks, "
                    "forex, crypto, futures, indices, commodities and US options, company profiles and financial "
                    "reports, earnings, insider trades, the economic calendar and series, bond yields, Commitments "
                    "of Traders. USE THIS for any market, company or economic figure: it is the same data the "
                    "person's plan gives them, exact and dated, and it is quicker and surer than the web. It reads "
                    "and returns; it saves nothing unless into= names a table to keep (to put history into the person's "
                    "library as chartable candles use import_lse_data). "
                    "Give tool= one of the names below and args= its parameters (* = required; dates are "
                    "YYYY-MM-DD; a refusal says what to change):\n" + lines +
                    "\ntool='help' with args={'tool': name} gives one tool's full description and parameters."),
                "inputSchema": {"type": "object", "properties": {
                    "tool": {"type": "string", "enum": [name for name, _, _ in rows] + ["help"],
                             "description": "which of the tools above"},
                    "args": {"type": "object", "description": "that tool's parameters, e.g. "
                             "{\"market\": \"us_stocks\", \"symbol\": \"AAPL\", \"start\": \"2026-11-01\", "
                             "\"end\": \"2026-12-01\", \"timeframe\": \"1d\"}"},
                    # A table answer kept whole by name in the person's library (engine/user_tools.py keep)
                    "into": {"type": "string", "description": "a name to keep a table answer under, whole: you "
                             "are told its shape and first rows, and run_python (pd.read_csv(name)) or a saved "
                             "tool reads it by name"}},
                    "required": ["tool"]}}
    for most in (150, 110, 80, 56, 36):
        made = entry(most)
        if len(json.dumps(made)) <= MOST_TOOL_JSON:
            return made
    return made


def menu(base: list[dict]) -> list[dict]:
    """The agents' menu as every door offers it now: `lse_data` carrying the server's present catalogue, `my_tools`
    what the person added, `terminal` the Terminal's registered actions (left out while there is none)."""
    from lse_terminal.engine import my_tools, terminal_actions
    live = {TOOL: menu_tool(), my_tools.TOOL: my_tools.menu_tool(), terminal_actions.TOOL: terminal_actions.menu_tool()}
    return [live.get(tool.get("name"), tool) for tool in base if live.get(tool.get("name"), tool) is not None]


def _help(wanted: str) -> str:
    live = tools(wait=True)
    if wanted:
        for tool in live or []:
            if tool["name"] == wanted:
                return json.dumps({"tool": wanted, "description": tool.get("description", ""),
                                   "parameters": tool.get("inputSchema", {})}, indent=1)[:MOST_CHARS]
        for name, params, gives in SNAPSHOT:
            if name == wanted:
                return f"{name}({params}): {gives}"
        raise HTTPException(404, f"lse_data has no tool {wanted[:60]!r}. Its tools: "
                            + ", ".join(name for name, _, _ in catalogue(live)) + ".")
    return "\n".join(f"{name}({params}): {gives}" for name, params, gives in catalogue(live))


def _as_the_schema_asks(tool: str, given: dict) -> dict:
    """A parameter the server's schema wants as a list, sent by a model as "a, b, c": the list. (A hosted model's
    first call of get_financial_reports gave fields="revenue,net_income" and was refused, 2026-12-08: a wasted
    round of the turn.) Anything else is passed on as it came, for the server to judge."""
    live = tools() or []
    props = next(((t.get("inputSchema") or {}).get("properties") or {} for t in live if t.get("name") == tool), {})
    fixed = dict(given)
    for name, value in given.items():
        spec = props.get(name)
        if not isinstance(value, str) or not isinstance(spec, dict):
            continue
        kinds = [spec] + [option for option in spec.get("anyOf") or [] if isinstance(option, dict)]
        if any(kind.get("type") == "array" for kind in kinds) and not any(kind.get("type") == "string" for kind in kinds):
            fixed[name] = [part.strip() for part in value.split(",") if part.strip()]
    return fixed


def fit(text: str, most: int = MOST_CHARS) -> str:
    """An answer the agents' bridge will hand on whole: cut at a line's end, saying what was left out."""
    if len(text) <= most:
        return text
    kept = text[:most]
    cut = kept.rfind("\n")
    kept = kept[:cut] if cut > most // 2 else kept
    left = text[len(kept):].count("\n")
    return (kept + f"\n[Cut here: {left:,} more lines were returned and are not shown. Ask for fewer rows (max_rows) "
            "or a shorter span of dates, or save the whole history to the library with import_lse_data.]")


def call(args: dict, key: str | None, whole: bool = False) -> str:
    """Run one of the server's tools for an agent and give back what it answered, as text (`whole`: not cut, for an
    answer kept by name)."""
    args = args if isinstance(args, dict) else {}
    tool = str(args.get("tool") or "").strip()
    inner = args.get("args")
    if isinstance(inner, str):
        try:
            inner = json.loads(inner)
        except ValueError:
            inner = None
    if not isinstance(inner, dict):
        # A model that put the parameters beside `tool` instead of under `args` meant the same thing.
        inner = {k: v for k, v in args.items() if k not in ("tool", "args", "into")}      # into: the Terminal's own, for an answer kept by name
    if tool in ("", "help", "list"):
        return _help(str(inner.get("tool") or inner.get("name") or "").strip())
    known = [name for name, _, _ in catalogue()]
    if tool not in known:
        raise HTTPException(404, f"lse_data has no tool {tool[:60]!r}. Its tools: " + ", ".join(known) + ".")
    if not key:
        raise HTTPException(401, "LSE Data needs the person's LSE key, and this Terminal has none saved. They add "
                            "it under Connections, LSE Data (a free key works). Tell them that.")
    try:
        reply = _post({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                       "params": {"name": tool, "arguments": _as_the_schema_asks(tool, inner)}}, key)
    except (httpx.HTTPError, ValueError):
        raise HTTPException(502, "London Strategic Edge's data server could not be reached just now. "
                            "Try again in a moment.") from None
    if reply.get("error"):
        problem = reply["error"]
        said = problem.get("message") if isinstance(problem, dict) else problem
        raise HTTPException(400, f"{tool}: {str(said)[:1500]}")
    result = reply.get("result") if isinstance(reply.get("result"), dict) else {}
    text = "\n".join(str(part.get("text", "")) for part in result.get("content") or []
                     if isinstance(part, dict) and part.get("type") == "text").strip()
    if result.get("isError"):
        text = text.removeprefix(f"Error executing tool {tool}: ")
        if "Authorization: Bearer" in text or "needs your London Strategic Edge API key" in text:
            text = ("The data server did not accept this Terminal's LSE key. The person checks it under "
                    "Connections, LSE Data.")
        raise HTTPException(400, f"{tool}: {text[:1800]}")
    return (text if whole else fit(text)) if text else f"{tool} returned nothing for these parameters."
