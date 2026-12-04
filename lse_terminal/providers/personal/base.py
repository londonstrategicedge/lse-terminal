"""Shared instrument identity, bounded chart requests and provider transport."""
from __future__ import annotations

import threading
import time
from collections import OrderedDict
from datetime import datetime, timedelta, timezone

import httpx
import pandas as pd

from lse_terminal.contracts import CANDLE_COLUMNS, Instrument, Provider

PERIODS = {"1s": 1, "30s": 30, "1m": 60, "5m": 300, "15m": 900, "30m": 1800,
           "1h": 3600, "4h": 14400, "1d": 86400, "1w": 604800}


class MarketError(ValueError):
    def __init__(self, message, status=422):
        super().__init__(message)
        self.status = status


def checked(response):
    code = response.status_code
    if code in (401, 403):
        raise MarketError("The provider declined this request. Check the key and the subscription for this market.", code)
    if code == 429:
        raise MarketError("The provider’s request limit is in use. Try again shortly.", 429)
    if code in (400, 404, 422):
        raise MarketError("The provider has no matching data for this instrument or time range.", code)
    if not 200 <= code < 300:
        raise MarketError("The market-data service is unavailable. Retry the connection.", 502)


def utc(value):
    stamp = pd.Timestamp(value)
    return (stamp.tz_localize("UTC") if stamp.tzinfo is None else stamp.tz_convert("UTC")).to_pydatetime(warn=False)


def window(timeframe, limit, start, end, latest=None):
    seconds = PERIODS.get(timeframe)
    if seconds is None:
        raise MarketError("Choose a supported candle interval.")
    limit = max(1, min(limit, 5000))
    now = latest or datetime.now(timezone.utc)
    span = timedelta(seconds=seconds * (limit + 2))
    finish = min(utc(end), now) if end else min(utc(start) + span, now) if start else now
    begin = utc(start) if start else finish - max(span, timedelta(days=4) if seconds >= 60 else span)
    return seconds, limit, begin, finish


class Source(Provider):
    is_custom = True
    title = ""
    def __init__(self):
        self._lock = threading.RLock()
        self._recent = OrderedDict()
        self._cache = {}
        self.closed = False
        self.selected = ""

    def cached(self, key, seconds, fetch, refresh=False):
        with self._lock:
            entry = self._cache.get(key)
            if not refresh and entry and entry[0] > time.monotonic():
                return entry[1]
        answer = fetch()
        with self._lock:
            if self.closed:
                raise MarketError("This data connection was closed.")
            self._cache[key] = time.monotonic() + seconds, answer
        return answer

    def require_market(self, market):
        if market not in {m["id"] for m in self.markets()}:
            raise MarketError("This market is absent from the provider’s current catalogue.")
        return market

    def select(self, market, symbol, label=""):
        self.require_market(market)
        full = market + ":" + symbol
        item = Instrument(full, label or symbol, market, self.name)
        with self._lock:
            self.selected = market
            self._recent[full] = item
            self._recent.move_to_end(full, last=False)
            if len(self._recent) > 80:
                self._recent.popitem()
        return full

    def split(self, full):
        market, sep, symbol = full.partition(":")
        if not sep or not symbol:
            raise MarketError("Select an instrument from the provider’s catalogue.")
        self.require_market(market)
        return market, symbol

    def search(self, query="", limit=50):
        with self._lock:
            recent, market = list(self._recent.values()), self.selected
        if not query.strip() or not market:
            return recent[:limit]
        term = query.removeprefix(market + ":").strip()
        page = self.page(market, term, "", min(limit, 80))
        return [Instrument(market + ":" + row["symbol"], row["name"], market, self.name) for row in page["items"]]

    def close(self):
        with self._lock:
            self.closed = True
            self._recent.clear()
            self._cache.clear()


class RestSource(Source):
    def __init__(self, base_url, *, auth=None, headers=None, source_address=None):
        super().__init__()
        self.http = httpx.Client(base_url=base_url, auth=auth, headers=headers, timeout=httpx.Timeout(35, connect=8),
                                 transport=httpx.HTTPTransport(local_address=source_address, retries=1),
                                 follow_redirects=False, trust_env=False)

    def get(self, path, params=None):
        try:
            response = self.http.get(path, params=params)
            checked(response)
            return response.json()
        except (httpx.HTTPError, ValueError) as exc:
            if isinstance(exc, MarketError):
                raise
            raise MarketError("The provider could not complete the request. Try again.", 502) from None

    def close(self):
        super().close()
        self.http.close()


def frame(rows):
    return pd.DataFrame(rows, columns=CANDLE_COLUMNS)
