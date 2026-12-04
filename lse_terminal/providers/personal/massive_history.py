"""Sample access to Massive's documented historical endpoints with the local key."""
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from math import ceil
import re
import threading
import time
from urllib.parse import quote

import httpx

from .base import MarketError

NANO = 1_000_000_000
CANDLES = {"1m": "minute", "1h": "hour", "1d": "day"}
RESOLUTIONS = {"1m": "1min", "1h": "1hour", "1d": "1session"}
PRODUCTS = {
    "stocks": ("candles", "trades", "quotes"),
    "fx": ("candles", "quotes"),
    "crypto": ("candles", "trades"),
    "indices": ("candles",),
    "options": ("candles", "trades", "quotes"),
    "futures": ("candles", "trades", "quotes"),
    "otc": ("candles", "trades", "quotes"),
}
NAMES = {
    "stocks": "Stocks", "fx": "Forex", "crypto": "Crypto", "indices": "Indices",
    "options": "Options", "futures": "Futures", "otc": "OTC stocks",
}
SAMPLES = {"stocks": "AAPL", "fx": "C:EURUSD", "crypto": "X:BTCUSD", "indices": "I:SPX", "otc": "NSRGY"}
PREFIXES = {"fx": "C:", "crypto": "X:", "indices": "I:", "options": "O:"}
TTL = 300
BATCH_SIZE = 2


def matches_archive_symbol(market, symbol):
    ticker = symbol.upper()
    prefix = PREFIXES.get(market)
    return ticker.startswith(prefix) if prefix else not ticker.startswith(tuple(PREFIXES.values()))


def history_request(spec, first, last, *, limit):
    market, product = spec["dataset"], spec["product"]
    ticker = quote(spec["symbol"], safe="")
    futures = market == "futures"
    begin, end = int(first.timestamp()), int(last.timestamp())
    if product == "candles":
        tf = spec["timeframe"]
        if futures:
            return "/futures/v1/aggs/" + ticker, {
                "resolution": RESOLUTIONS[tf], "window_start.gte": begin * NANO,
                "window_start.lt": end * NANO, "sort": "window_start.asc", "limit": limit}
        return f"/v2/aggs/ticker/{ticker}/range/1/{CANDLES[tf]}/{begin * 1000}/{end * 1000 - 1}", {
            "sort": "asc", "limit": limit, "adjusted": "true"}
    if futures:
        return f"/futures/v1/{product}/{ticker}", {"timestamp.gte": begin * NANO,
                "timestamp.lt": end * NANO, "sort": "timestamp.asc", "limit": limit}
    return f"/v3/{product}/{ticker}", {"timestamp.gte": begin * NANO, "timestamp.lt": end * NANO,
                                       "sort": "timestamp", "order": "asc", "limit": limit}


def price_sample(row, market, product):
    if not isinstance(row, dict):
        return False
    if product == "candles":
        if market == "futures":
            clock, fields = "window_start", ("open", "high", "low", "close")
        else:
            clock, fields = "t", ("o", "h", "l", "c")
    else:
        clock = {"futures": "timestamp", "fx": "participant_timestamp",
                 "crypto": "participant_timestamp"}.get(market, "sip_timestamp")
        fields = ("price",) if product == "trades" else ("bid_price", "ask_price")
    stamp = row.get(clock)
    return type(stamp) is int and stamp > 0 and all(
        type(row.get(field)) in (int, float) and -1e18 < row[field] < 1e18 for field in fields)



class RateLimited(MarketError):
    def __init__(self, retry_after):
        super().__init__("Massive's rate limit is in use. Retry after the provider's wait period.", 429)
        self.retry_after = retry_after


def retry_seconds(value):
    if value:
        try:
            seconds = float(value) if value.isdecimal() else (
                parsedate_to_datetime(value) - datetime.now(timezone.utc)).total_seconds()
            return max(1, min(3600, ceil(seconds)))
        except (ValueError, TypeError, ArithmeticError):
            pass
    return 60


def historical_get(source, path, params, *, timeout=None):
    """Keep provider text, which may include request metadata, out of messages."""
    try:
        kwargs = {"timeout": timeout} if timeout is not None else {}
        response = source.http.get(path, params=params, **kwargs)
    except httpx.HTTPError:
        raise MarketError("Massive could not be reached. Try again.", 502) from None
    code = response.status_code
    if code == 401:
        raise MarketError("Massive rejected the API key. Check or reconnect the key.", 401)
    if code == 429:
        raise RateLimited(retry_seconds(response.headers.get("Retry-After")))
    try:
        data = response.json()
    except ValueError:
        data = None
    status = data.get("status") if isinstance(data, dict) else None
    if code == 403 or status in ("NOT_AUTHORIZED", "FORBIDDEN"):
        raise MarketError(
            "Massive did not authorize this historical product or date range. Check your product tier and history window in the Massive dashboard.",
            403)
    if code in (400, 404, 422):
        raise MarketError("Massive found no matching data for this symbol or date range.", code)
    if code != 200 or status not in ("OK", "DELAYED") or not isinstance(data.get("results", []), list):
        raise MarketError("Massive returned an unreadable history response. Try again.", 502)
    return data


class MassiveHistory:
    def __init__(self, source):
        self.source = source
        self.lock = threading.Lock()
        self.entries = {}
        self.symbols = {}
        self.retry_at = 0.0

    def probe_symbol(self, market, session):
        if market in SAMPLES:
            return SAMPLES[market]
        if market in self.symbols:
            return self.symbols[market]
        day = session.date().isoformat()
        if market == "options":
            path = "/v3/reference/options/contracts"
            params = {"underlying_ticker": "SPY", "as_of": day, "expired": "false",
                      "expiration_date.gte": (session.date() + timedelta(days=3)).isoformat(),
                      "order": "asc", "sort": "expiration_date", "limit": 1}
        else:
            path = "/futures/v1/contracts"
            params = {"product_code": "ES", "date": day, "active": "true", "type": "single",
                      "sort": "last_trade_date.asc", "limit": 1}
        rows = historical_get(self.source, path, params, timeout=5).get("results", [])
        symbol = rows[0].get("ticker") if rows and isinstance(rows[0], dict) else None
        if isinstance(symbol, str) and re.fullmatch(r"[A-Za-z0-9:./_-]{1,64}", symbol):
            self.symbols[market] = symbol
            return symbol
        return None

    def probe(self, market, product):
        # End at least one complete UTC day back, including a recent weekday.
        # Basic tiers may reject any request for the provider's current day.
        end = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=1)
        session = end - timedelta(days=4)
        while session.weekday() >= 5:
            session -= timedelta(days=1)
        symbol = self.probe_symbol(market, session)
        if not symbol:
            return "missing"
        candle_prefix, _, timeframe = product.partition(":")
        if timeframe and candle_prefix == "candle":
            product = "candles"
        spec = {"dataset": market, "symbol": symbol, "product": product, "timeframe": timeframe or "1d"}
        # Non-futures hour aggregates count base minute bars towards the limit.
        limit = 60 if timeframe == "1h" and market != "futures" else 1
        path, bounds = history_request(spec, session, min(end, session + timedelta(days=4)), limit=limit)
        data = historical_get(self.source, path, bounds, timeout=5)
        return "available" if any(price_sample(row, market, product) for row in data.get("results", [])) else "missing"

    def discover(self, dataset="", *, refresh=False, extra=None, only=None):
        extra = extra or {}
        if dataset:
            products = only or ("candles", "candle:1m", "candle:1h", *PRODUCTS[dataset][1:], *extra)
            targets = [(dataset, product) for product in products]
        else:
            targets = [(market, "candles") for market in PRODUCTS]
        with self.lock:
            if self.source.closed:
                raise MarketError("Reconnect Massive to check historical access.", 409)
            if refresh:
                for key in targets:
                    if key in self.entries:
                        self.entries[key] = self.entries[key][0], 0
                self.symbols.clear()
            now = time.monotonic()
            remaining = [key for key in targets if key not in self.entries or self.entries[key][1] <= now]
            remaining.sort(key=lambda key: key in self.entries)
            if now >= self.retry_at:
                for market, product in remaining[:BATCH_SIZE]:
                    try:
                        state = extra[product](self.source) if product in extra else self.probe(market, product)
                    except RateLimited as exc:
                        self.retry_at = time.monotonic() + exc.retry_after
                        break
                    except MarketError as exc:
                        if exc.status == 401:
                            raise
                        state = ("denied" if exc.status == 403 else "missing" if exc.status in (400, 404, 422)
                                 else "temporary")
                    self.entries[market, product] = state, time.monotonic() + (30 if state == "temporary" else TTL)
            confirmed = {market for (market, _), (state, _) in self.entries.items() if state == "available"}
            available = [market for market in PRODUCTS if market in confirmed]
            checks = {key[1 if dataset else 0]: self.entries.get(key, ("unchecked",))[0] for key in targets}
            now = time.monotonic()
            waiting = max(0, ceil(self.retry_at - now))
            outstanding = any(self.entries.get(key, ("unchecked", 0))[1] <= now for key in targets)
            pending = outstanding or "temporary" in checks.values()
            if waiting and pending:
                detail = "Massive limited access checks. Confirmed products remain available while it resets."
            elif outstanding:
                detail = "Checking more Massive historical products."
                waiting = 3
            elif pending:
                detail = "Massive could not complete some access checks. Retrying shortly."
                waiting = 30
            else:
                detail = ""
            return available, checks, {"pending": pending, "retry_after": waiting if pending else 0, "detail": detail}
