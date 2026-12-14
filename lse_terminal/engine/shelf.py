"""The shelf: packs from London Strategic Edge that ship with the Terminal, each added with one click from the foot of
the Toolbox ("From London Strategic Edge"), so the Toolbox is useful in its first minute.

Each works on a free LSE key with our own data, through `terminal.lse_data` inside a saved tool (engine/user_tools.py):
no model, no credits. They are written as packs (engine/packs.py, the same file a person exports), so adding one is
the same road as importing one; `main` names the item the shelf's row stands for. A date written {today} or
{today+1} is filled in on the day the pack is added (packs._dated), and a pinned question then moves forward with the
calendar from that day (pins.rolled).

Kept in Python, not as files beside it, so the frozen desktop build carries it with no data line of its own.
Verify: tests/test_packs.py (every shelf pack reads, its tools load, and it adds from a fresh workspace).
"""
from __future__ import annotations

# Shared by the tools below: how far New York is behind UTC on a day (the US rule for summer time), so a session's
# open and close are found without a time zone database (a Windows install may have none).
_NEW_YORK = '''

def behind_utc(day):
    """Hours New York is behind UTC on a day: 4 in summer time, else 5."""
    march = date(day.year, 3, 8)
    starts = march + timedelta(days=(6 - march.weekday()) % 7)         # the second Sunday of March
    november = date(day.year, 11, 1)
    ends = november + timedelta(days=(6 - november.weekday()) % 7)     # the first Sunday of November
    return 4 if starts <= day < ends else 5
'''

GAP_SCAN = '''"""Today's largest gaps among a list of US stocks: how far each opened from its last close (one read each).

symbols: the stocks, separated by commas
most: how many to show, the largest gaps first

Prices are the regular session's trades, 09:30 to 16:00 New York: last_close is the session before's last trade, open
today's first, now today's latest (its last by 16:00 once it has ended), the prices Watchlist and Morning brief show.
The official close of the closing auction can differ by a few cents; it costs a read a day, so it is not used here.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import pandas as pd
''' + _NEW_YORK + '''

def gap_of(symbol):
    today = date.today()
    candles = terminal.lse_data("get_candles", market="us_stocks", symbol=symbol, timeframe="30m",
                                start=(today - timedelta(days=8)).isoformat(), end=today.isoformat(), max_rows=1000)
    if not isinstance(candles, pd.DataFrame) or candles.empty:
        return None
    utc = pd.to_datetime(candles["time"])
    local = pd.Series([t - timedelta(hours=behind_utc(t.date())) for t in utc], index=candles.index)
    minutes = local.dt.hour * 60 + local.dt.minute
    regular = candles[(minutes >= 570) & (minutes < 960)].assign(day=local.dt.date)   # 09:30 to 16:00 in New York
    days = sorted(regular["day"].unique())
    if len(days) < 2:
        return None
    session, before = regular[regular["day"] == days[-1]], regular[regular["day"] == days[-2]]
    opened, closed = float(session["open"].iloc[0]), float(before["close"].iloc[-1])
    last = float(session["close"].iloc[-1])
    return {"symbol": symbol, "gap_pct": round((opened / closed - 1) * 100, 2), "last_close": closed, "open": opened,
            "now": last, "since_open_pct": round((last / opened - 1) * 100, 2), "session": days[-1].isoformat()}


def run(symbols: str = "AAPL,MSFT,NVDA,AMZN,GOOGL,META,TSLA,AMD,NFLX,AVGO", most: int = 10):
    names = [s.strip().upper() for s in symbols.split(",") if s.strip()]
    with ThreadPoolExecutor(max_workers=6) as pool:
        found = [row for row in pool.map(gap_of, names) if row]
    if not found:
        raise ValueError("None of these stocks has two sessions of prices to compare: " + ", ".join(names))
    table = pd.DataFrame(found)
    table = table.reindex(table["gap_pct"].abs().sort_values(ascending=False).index)
    return table.head(max(1, most)).reset_index(drop=True)
'''

CORRELATION = '''"""A correlation table of several instruments' daily returns (one read each).

symbols: the instruments, separated by commas; write market:symbol for one outside the market below (forex:EUR_USD)
market: the market of those without one (us_stocks, forex, crypto, futures, indices, commodities)
days: how many daily returns to compare

Each day's price is the data server's daily close (for a US stock, the last price of its whole trading day, after
hours included): returns are compared day by day, the same price each day.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import pandas as pd


def run(symbols: str = "SPY,QQQ,TLT,GLD,USO", market: str = "us_stocks", days: int = 90):
    entries = [s.strip() for s in symbols.split(",") if s.strip()]
    if len(entries) < 2:
        raise ValueError("Give two instruments or more, separated by commas.")
    today = date.today()
    start = (today - timedelta(days=int(days * 1.6) + 20)).isoformat()

    def closes(entry):
        where, _, name = entry.rpartition(":")
        candles = terminal.lse_data("get_candles", market=where or market, symbol=name, start=start,
                                    end=today.isoformat(), timeframe="1d", max_rows=5000)
        if not isinstance(candles, pd.DataFrame) or candles.empty:
            raise ValueError(f"{entry} gave no daily prices.")
        day = candles["date"] if "date" in candles.columns else candles["time"].astype(str).str[:10]
        return name, pd.Series(candles["close"].astype(float).values, index=day.astype(str).values)

    with ThreadPoolExecutor(max_workers=6) as pool:
        series = dict(pool.map(closes, entries))
    together = pd.DataFrame(series).sort_index().dropna()          # the days every one of them traded
    returns = together.pct_change().dropna().tail(max(2, days))
    if len(returns) < 2:
        raise ValueError("These instruments share too few trading days to compare.")
    table = returns.corr().round(2)
    table.insert(0, "symbol", table.index)
    return table.reset_index(drop=True)
'''

POSITION_SIZE = '''"""How big a position to take so that being stopped out costs a set share of the account.

account: the account's size, in its own currency
risk_percent: the share of the account to risk on this trade, in per cent
entry: the price you would buy or sell at
stop: your stop loss price
lot_size: units in one lot (100000 for a forex lot, 1 for shares)
unit_value: what one unit gains or loses, in the account's currency, when the price moves by 1
"""


def run(account: float = 10000.0, risk_percent: float = 1.0, entry: float = 1.0850, stop: float = 1.0800,
        lot_size: float = 100000.0, unit_value: float = 1.0):
    distance = abs(entry - stop)
    if distance <= 0:
        raise ValueError("The stop must be away from the entry.")
    if account <= 0 or risk_percent <= 0 or lot_size <= 0 or unit_value <= 0:
        raise ValueError("The account, the risk, the lot size and the unit value must each be above nothing.")
    risk = account * risk_percent / 100
    units = risk / (distance * unit_value)
    lots = int(units / lot_size * 100) / 100                      # whole hundredths of a lot, rounded down
    sized = lots * lot_size if lot_size > 1 else int(units)
    return {"side": "long" if entry > stop else "short", "risk": round(risk, 2),
            "stop_distance": round(distance, 10), "stop_distance_pct": round(distance / entry * 100, 3),
            "units": int(units), "lots": lots if lot_size > 1 else None,
            "risk_at_this_size": round(sized * distance * unit_value, 2),
            "position_value": round(sized * entry * unit_value, 2)}
'''

_WATCH = _NEW_YORK + '''

def last_of(entry, market):
    where, _, name = entry.rpartition(":")
    where = where or market
    today = date.today()
    if where == "us_stocks":
        # the regular session's last price, 09:30 to 16:00 New York, as gap_scan reads it (not the after-hours one)
        candles = terminal.lse_data("get_candles", market=where, symbol=name, timeframe="30m", max_rows=1000,
                                    start=(today - timedelta(days=8)).isoformat(), end=today.isoformat())
        if not isinstance(candles, pd.DataFrame) or candles.empty:
            return None
        utc = pd.to_datetime(candles["time"])
        local = pd.Series([t - timedelta(hours=behind_utc(t.date())) for t in utc], index=candles.index)
        minutes = local.dt.hour * 60 + local.dt.minute
        regular = candles[(minutes >= 570) & (minutes < 960)].assign(day=local.dt.date)
        closes = regular.groupby("day")["close"].last().astype(float)
        if len(closes) < 2:
            return None
        return {"symbol": name, "date": closes.index[-1].isoformat(), "last": float(closes.iloc[-1]),
                "change_pct": round((closes.iloc[-1] / closes.iloc[-2] - 1) * 100, 2)}
    candles = terminal.lse_data("get_candles", market=where, symbol=name, timeframe="1d",
                                start=(today - timedelta(days=12)).isoformat(), end=today.isoformat())
    if not isinstance(candles, pd.DataFrame) or len(candles) < 2:
        return None
    close = candles["close"].astype(float)
    day = candles["date"] if "date" in candles.columns else candles["time"].astype(str).str[:10]
    return {"symbol": name.replace("_", "/") if len(name) == 7 and name[3] == "_" else name,
            "date": str(day.iloc[-1]), "last": float(close.iloc[-1]),
            "change_pct": round((close.iloc[-1] / close.iloc[-2] - 1) * 100, 2)}


def price_text(value):
    return f"{value:,.0f}" if value >= 1000 else f"{value:,.2f}" if value >= 10 else f"{value:.4f}"


def moves_of(symbols, market):
    entries = [s.strip() for s in symbols.split(",") if s.strip()]
    with ThreadPoolExecutor(max_workers=6) as pool:
        return [row for row in pool.map(lambda e: last_of(e, market), entries) if row]
'''

WATCHLIST = '''"""The last price of each instrument on a watchlist and its change on the day (one read each).

symbols: the instruments, separated by commas; write market:symbol for one outside the market below (forex:EUR_USD)
market: the market of those without one (us_stocks, forex, crypto, futures, indices, commodities)

A US stock's price is the latest trade of its regular session, 09:30 to 16:00 New York (the last by 16:00 once it has
ended; the official close of the closing auction can differ by a few cents), as Gap scan shows it; the change is from
the session before's last trade. Another market's price is the day's last.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import pandas as pd
''' + _WATCH + '''

def run(symbols: str = "SPY,QQQ,AAPL,MSFT,NVDA,AMZN,forex:EUR_USD,forex:GBP_USD",
        market: str = "us_stocks"):
    rows = moves_of(symbols, market)
    if not rows:
        raise ValueError("None of these instruments gave a price: " + symbols)
    return pd.DataFrame(rows)
'''

MORNING_BRIEF = '''"""A morning brief: the US ten-year yield, the day's releases and a watchlist's moves (two reads, then one each).

watchlist: the instruments to report, separated by commas (market:symbol for one that is not a US stock)
country: whose economic releases to list

A US stock's price is the latest trade of its regular session, 09:30 to 16:00 New York (the official close of the
closing auction can differ by a few cents), as Watchlist and Gap scan show it.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import pandas as pd
''' + _WATCH + '''

def run(watchlist: str = "SPY,QQQ,AAPL,MSFT,NVDA,forex:EUR_USD", country: str = "US"):
    lines = []
    yields = terminal.lse_data("get_bond_yields", symbol="US10Y")
    if isinstance(yields, pd.DataFrame) and len(yields) > 1:
        close = yields["close"].astype(float)
        day = round((close.iloc[-1] - close.iloc[-2]) * 100)
        week = round((close.iloc[-1] - close.iloc[-6]) * 100) if len(close) > 5 else None
        lines.append(f"US 10-year {close.iloc[-1]:.2f}%, {day:+d} bp on the day"
                     + (f", {week:+d} bp on the week." if week is not None else "."))
    today = date.today().isoformat()
    releases = terminal.lse_data("get_economic_calendar", country=country, start=today, end=today)
    if isinstance(releases, pd.DataFrame) and len(releases):
        first = str(releases["time_utc"].iloc[0])[11:16]
        names = list(dict.fromkeys(str(e) for e in releases["event"]))[:4]
        lines.append(f"{country} today: {len(releases)} releases, the first at {first} UTC ({', '.join(names)}).")
    else:
        lines.append(f"{country} today: no releases.")
    moves = moves_of(watchlist, "us_stocks")
    if moves:
        lines.append("Watchlist: " + " · ".join(f"{m['symbol']} {price_text(m['last'])} ({m['change_pct']:+.1f}%)"
                                                for m in moves) + ".")
    return "\\n".join(lines)
'''


def _tool(name: str, line: str, code: str) -> dict:
    return {"kind": "tool", "name": name, "line": line, "code": code}


PACKS = {
    "gap_scan": {
        "lsepack": 1, "title": "Gap scan", "main": "tool",
        "line": "Today's largest gaps among a list of US stocks: how far each opened from its last close.",
        "items": [_tool("gap_scan", "Today's largest gaps among a list of US stocks.", GAP_SCAN)]},
    "correlation": {
        "lsepack": 1, "title": "Correlation table", "main": "tool",
        "line": "How closely several instruments' daily returns move together, as a table.",
        "items": [_tool("correlation", "A correlation table of several instruments' daily returns.", CORRELATION)]},
    "position_size": {
        "lsepack": 1, "title": "Position size", "main": "tool",
        "line": "How big a position to take so that being stopped out costs a set share of your account.",
        "items": [_tool("position_size", "Position size from account risk, entry and stop.", POSITION_SIZE)]},
    "morning_brief": {
        "lsepack": 1, "title": "Morning brief", "main": "tool",
        "line": "Check the US ten-year yield, today's economic releases and the moves in your watchlist.",
        "items": [_tool("morning_brief", "A short morning brief.", MORNING_BRIEF)]},
    "markets_board": {
        "lsepack": 1, "title": "Markets at a glance", "main": "board",
        "line": "A board of three pinned answers: the US ten-year yield, the US economic calendar for today and "
                "tomorrow, and a watchlist's last prices.",
        "items": [_tool("watchlist", "The last price of each instrument on a watchlist.", WATCHLIST),
                  {"kind": "board", "name": "Markets at a glance", "line": "Three pinned answers.",
                   "board": {"name": "Markets at a glance", "widgets": [
                       {"title": "US 10-year yield, 30 days", "w": 6, "h": 6, "every": 3600,
                        "pin": {"tool": "lse_data", "args": {"tool": "get_bond_yields", "args": {"symbol": "US10Y"}},
                                "view": "chart", "column": "close"}},
                       {"title": "US economic calendar, today and tomorrow", "w": 6, "h": 6, "every": 300,
                        "pin": {"tool": "lse_data", "args": {"tool": "get_economic_calendar", "args": {
                            "country": "US", "start": "{today}", "end": "{today+1}"}}, "view": "table",
                                "since": "{today}"}},
                       {"title": "Watchlist", "w": 12, "h": 5, "every": 300,
                        "pin": {"tool": "my_tools", "args": {"tool": "watchlist", "args": {}}, "view": "table"}}]}}]},
}
