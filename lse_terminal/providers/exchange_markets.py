"""Chart data from the exchange selected in Markets, using the same LSE connection."""
import asyncio
from collections import deque
import csv
from datetime import datetime, timedelta, timezone
import json

import httpx
import pandas as pd

from lse_terminal.contracts import CANDLE_COLUMNS
from websockets.exceptions import ConnectionClosed, InvalidHandshake

from lse_terminal.engine.exchange_depth import CATALOGUE, HOST, day_candles_url, socket
from lse_terminal.engine import market_account

PERIOD = {"1s": 1, "30s": 30, "1m": 60, "5m": 300, "15m": 900, "30m": 1800,
          "1h": 3600, "4h": 14400, "1d": 86400, "1w": 604800}


def contract(symbol):
    market, separator, name = symbol.partition(":")
    if separator and market.lower() in HOST and name:
        return market.lower(), name
    return None


def utc(value):
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value, timezone.utc)
    dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def candles(key, market, symbol, timeframe, limit, start, end):
    if timeframe == "tick":
        return pd.DataFrame(columns=CANDLE_COLUMNS)
    seconds = PERIOD.get(timeframe)
    if not seconds or not key:
        raise ValueError("Select an exchange timeframe and connect your LSE account.")
    limit = min(5000, max(1, limit))
    # For an unbounded initial chart, size one export for the visible chart.
    # Look back through the weekend for minute bars without requesting days of ticks.
    cap = 366 * 86400 if seconds >= 86400 else 14 * 86400
    span = timedelta(seconds=min(seconds * (limit + 2), cap))
    now = datetime.now(timezone.utc)
    if not start and not end and seconds < 86400 and now.weekday() >= 5:
        # The last Friday 22:00 UTC is a search bound only. A Sunday evening
        # CME session must use today's trades once the exchange reopens.
        if now.weekday() == 5 or market == "nasdaq" or now.hour < 22:
            now = (now - timedelta(days=now.weekday()-4)).replace(hour=22, minute=0, second=0)
    begin = utc(start) if start else (utc(end) if end else now) - span
    finish = min(utc(end) if end else (begin + span), begin + span)
    params = {"market": market, "symbol": symbol, "timeframe": timeframe, "format": "csv",
              "from": begin.strftime("%Y-%m-%d %H:%M:%S"), "to": finish.strftime("%Y-%m-%d %H:%M:%S")}
    with httpx.Client(timeout=15, trust_env=False, follow_redirects=False) as client:
        with client.stream("GET", CATALOGUE + "/candles", params=params, headers={"X-API-Key": key}) as response:
            if response.status_code in (401, 403):
                raise ValueError("This period or instrument is outside your LSE subscription.")
            if response.status_code == 429:
                raise ValueError("The LSE data allowance is in use. Try again shortly.")
            if response.status_code != 200:
                raise ValueError("The exchange price archive is unavailable.")
            # Limit response memory even for a sub-minute request over a weekend.
            rows = deque(maxlen=limit)
            reader = csv.DictReader(response.iter_lines())
            if not set(("time", "open", "high", "low", "close", "volume")).issubset(reader.fieldnames or []):
                raise ValueError("The exchange returned unreadable price history.")
            for row in reader:
                ts = utc(row["time"])
                if begin <= ts <= finish:
                    rows.append((int(ts.timestamp()), *(float(row[k] or 0) for k in ("open", "high", "low", "close", "volume"))))
                    if start and len(rows) == limit:
                        break
        if not (start and len(rows) == limit):
            for row in day_candles(client, key, market, symbol, timeframe, begin, finish, rows[-1][0] if rows else None):
                rows.append(row)
                if start and len(rows) == limit:
                    break
    return pd.DataFrame(rows, columns=CANDLE_COLUMNS)


def day_candles(client, key, market, symbol, timeframe, begin, finish, last):
    """The candles after `last` that the exchange host keeps and the archive has not stored yet, oldest first.

    The archive stores a trading day after it ends, so without these a chart of a CME contract stops at yesterday
    and shows of today only the candles formed while it is open. The host gives the candles it heard whole, in the
    archive's own words and numbers; a candle the archive already gave is never replaced. Nothing here may fail a
    chart: a host that is away, a plan that does not include it or an answer that cannot be read leaves the
    archive's candles as they are."""
    url = day_candles_url(market)
    if not url or timeframe not in ("1s", "30s", "1m", "5m", "15m", "30m", "1h", "4h"):
        return []
    after = begin if last is None else max(begin, datetime.fromtimestamp(last + PERIOD[timeframe], timezone.utc))
    if after > finish:
        return []
    params = {"symbol": symbol, "timeframe": timeframe, "from": int(after.timestamp()), "to": int(finish.timestamp())}
    out = []
    try:
        with client.stream("GET", url, params=params, headers={"X-API-Key": key}, timeout=6) as response:
            if response.status_code != 200:
                return []
            reader = csv.DictReader(response.iter_lines())
            if not set(("time", "open", "high", "low", "close", "volume")).issubset(reader.fieldnames or []):
                return []
            for row in reader:
                ts = utc(row["time"])
                if after <= ts <= finish and (not out or int(ts.timestamp()) > out[-1][0]):
                    out.append((int(ts.timestamp()), *(float(row[k] or 0) for k in ("open", "high", "low", "close", "volume"))))
    except (httpx.HTTPError, ValueError, KeyError, csv.Error):
        return []
    return out


def _price(value):
    if value is None or abs(int(value)) >= 9223372036854775807:
        return None
    return int(value) / 1e9


async def ticks(key, market, symbols):
    revision = market_account.revision
    async with socket(market, key) as feed:
        await feed.send(json.dumps({"op": "subscribe", "symbols": list(symbols), "level": 1, "encoding": "json"}))
        quotes = {}
        while revision == market_account.revision:
            try:
                frame = await asyncio.wait_for(feed.recv(), 5)
            except asyncio.TimeoutError:
                continue
            if revision != market_account.revision or not isinstance(frame, str):
                return
            msg = json.loads(frame)
            symbol = msg.get("symbol")
            if symbol not in symbols:
                continue
            r = msg.get("record") or {}
            if r.get("levels"):
                top = r["levels"][0]
                quotes[symbol] = {"bid": _price(top.get("bid_px")), "ask": _price(top.get("ask_px"))}
            # Only actual trades update the chart. A stale opening book must
            # never manufacture a candle out of the bid/ask midpoint.
            if r.get("action") == "T" and r.get("ts_event"):
                price = _price(r.get("price"))
                if price is not None:
                    yield {"symbol": symbols[symbol], "price": price, "volume": r.get("size") or 0,
                           "ts": int(r["ts_event"]) / 1e9, **quotes.get(symbol, {})}


async def combined_stream(provider, symbols, global_stream):
    """Route each namespace to its own feed and close every subscription on chart change."""
    groups = {}
    ordinary = []
    europe = []
    for symbol in symbols:
        venue = contract(symbol)
        if venue:
            market, name = venue
            groups.setdefault(market, {})[name] = symbol
        elif symbol.endswith(".EU"):
            europe.append(symbol)
        else:
            ordinary.append(symbol)
    sources = [ticks(market_account.credential(m, provider._key), m, names) for m, names in groups.items()]
    if europe:
        from .site_stream import stream
        sources.append(stream(provider, europe, london=True))
    if ordinary:
        sources.append(global_stream(provider, ordinary))
    pending = {asyncio.create_task(source.__anext__()): source for source in sources}
    try:
        while pending:
            finished, _ = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
            for task in finished:
                source = pending.pop(task)
                try:
                    item = task.result()
                except StopAsyncIteration:
                    continue
                except (OSError, TimeoutError, ValueError, ConnectionClosed, InvalidHandshake):
                    yield {"error": "The exchange quote stream is unavailable."}
                    continue
                yield item
                pending[asyncio.create_task(source.__anext__())] = source
    finally:
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        await asyncio.gather(*(source.aclose() for source in sources), return_exceptions=True)
