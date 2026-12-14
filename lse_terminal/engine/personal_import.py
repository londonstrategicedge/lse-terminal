"""Bounded historical downloads through the customer's connected vendor client."""
import csv
from collections import OrderedDict
from contextlib import ExitStack, closing
from datetime import datetime, timedelta
from decimal import Decimal
import errno
from functools import partial
import json
import math
import os
from pathlib import Path
import re
import secrets
import shutil
import sqlite3
import tempfile
import threading
import time

import httpx

from .databento_pricing import pricing_sample as _db_pricing_sample, quote_cost as _db_cost
from .massive_history import FINANCIAL_STATEMENTS, STOCK_SERIES, probe_stock_series, stock_series_request, stock_series_time
from .lse_import import ImportProblem, UTC, _bound, _commit, _row
from lse_terminal.providers.personal.base import MarketError, checked, utc
from lse_terminal.providers.personal.massive_history import (
    NAMES as MASSIVE_NAMES, PRODUCTS as MASSIVE_PRODUCTS, CANDLES as MASSIVE_CANDLES,
    RateLimited, historical_get, history_request, matches_archive_symbol,
)

DB_CANDLES = {"1s": "ohlcv-1s", "1m": "ohlcv-1m", "1h": "ohlcv-1h", "1d": "ohlcv-1d"}
DB_EVENTS = {
    "trades": ("trades",),
    "quotes": ("cmbp-1", "mbp-1", "cbbo-1m", "cbbo-1s", "bbo-1m", "bbo-1s", "tcbbo", "tbbo"),
    "book": ("mbp-10",),
    "orders": ("mbo",),
    "definition": ("definition",),
    "statistics": ("statistics",),
    "status": ("status",),
    "imbalance": ("imbalance",),
}
_DB_BOOK_FIELDS = ("price", "size", "action", "side", "ts_recv", "levels")
_DB_INTERVAL_FIELDS = ("price", "size", "side", "ts_recv", "levels")
# DBN record types and required fields for the archive schemas offered here.
DB_RECORDS = {
    "trades": (0, ("price", "size", "action", "side", "ts_recv")),
    "mbp-1": (1, _DB_BOOK_FIELDS),
    "tbbo": (1, _DB_BOOK_FIELDS),
    "mbp-10": (10, _DB_BOOK_FIELDS),
    "status": (18, ("ts_recv", "action")),
    "definition": (19, ("ts_recv", "raw_symbol", "security_update_action")),
    "imbalance": (20, ("ts_recv", "auction_type", "side", "total_imbalance_qty")),
    "statistics": (24, ("ts_recv", "stat_type")),
    "mbo": (160, ("price", "size", "action", "side", "ts_recv", "order_id")),
    "cmbp-1": (177, _DB_BOOK_FIELDS),
    "cbbo-1s": (192, _DB_INTERVAL_FIELDS),
    "cbbo-1m": (193, _DB_INTERVAL_FIELDS),
    "tcbbo": (194, _DB_BOOK_FIELDS),
    "bbo-1s": (195, _DB_INTERVAL_FIELDS),
    "bbo-1m": (196, _DB_INTERVAL_FIELDS),
    **{schema: (rtype, ("open", "high", "low", "close", "volume"))
       for schema, rtype in zip(DB_CANDLES.values(), (32, 33, 34, 35))},
}

MAX_ROWS = 10_000_000
PAGE_SIZE = 5000
# One Databento request waits seconds before its first byte, whatever it holds (measured 2026-12-08: 2.3 to 4.6 s,
# and the two metadata calls made before it 0.2 to 5 s more), so a selection the plan includes is asked whole.
# This engine's own import, before and after, with a real key: 90 days of one-minute candles in thirteen
# seven-day windows 97.1 s, whole 8.9 s; a year of hourly candles in fifty-three windows 324.7 s, whole 11.8 s;
# the saved files equal byte for byte. Only a selection the vendor counts above this many records is divided,
# into windows of whole UTC days of about this many each. (The transfer is compressed either way: the HTTP
# client asks for it.)
DB_PAGE_RECORDS = 5_000_000
MASSIVE_PRICE_PAGE_SIZE = 50_000
MASSIVE_EMPTY_PAGES = 8
MASSIVE_RATE_RETRIES = 3
NANO = 1_000_000_000
# A 28-day intraday window stays below 50,000 base minutes even
# for a continuously traded symbol. Daily bars use daily base intervals.
MASSIVE_DAY_SPANS = {"1m": 28, "1h": 28, "1d": 3650}
SYMBOL = re.compile(r"[A-Za-z0-9 /.:_+\-]{1,128}")
DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
INSTANT = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")
QUOTE_TTL_SECONDS = 300
QUOTE_MAX = 64
DB_DISCOVERY_BATCH = 6
DB_DISCOVERY_BATCH_PAUSE = 2
DB_DISCOVERY_SECONDS = 45
DB_DISCOVERY_TTL = 300
DB_DISCOVERY_COOLDOWN = 60
DB_DISCOVERY_FIRST = ("XNAS.ITCH", "GLBX.MDP3", "OPRA.PILLAR")
_QUOTES = OrderedDict()
_QUOTE_LOCK = threading.Lock()


class PriceQuote(ImportProblem):
    def __init__(self, amount, quote_id=None):
        text = _quote_amount(amount)
        message = f"Databento quoted USD {text} for this download. Review and approve the exact amount to continue."
        super().__init__(message, 402)
        self.detail = {"message": message, "amount": text, "currency": "USD"}
        if quote_id is not None:
            self.detail["quote_id"] = quote_id


def _quote_amount(amount):
    return format(amount, "f")


def _check_row_count(count):
    if count > MAX_ROWS:
        raise ImportProblem(f"This import exceeds {MAX_ROWS:,} rows. Select a shorter time range.", 413)


def _selection(spec):
    return tuple(spec[field] for field in ("dataset", "symbol", "schema", "timeframe", "start", "end", "folder"))


def _new_quote(source, spec, amount):
    token = None
    if spec["review_window"]:
        token = secrets.token_urlsafe(24)
        expires = time.monotonic() + QUOTE_TTL_SECONDS
        with _QUOTE_LOCK:
            while _QUOTES and (next(iter(_QUOTES.values()))[3] < time.monotonic() or len(_QUOTES) >= QUOTE_MAX):
                _QUOTES.popitem(last=False)
            _QUOTES[token] = (source, _selection(spec), amount, expires)
    return PriceQuote(amount, token)


def _approval(source, spec, quote_id, amount):
    with _QUOTE_LOCK:
        quote = _QUOTES.get(quote_id)
        if quote is None or quote[3] < time.monotonic():
            _QUOTES.pop(quote_id, None)
            raise ImportProblem("This Databento approval expired or was used. Request a fresh quote.", 409)
        connection, selection, cost, _ = quote
        if connection is not source or selection != _selection(spec) or amount != _quote_amount(cost):
            raise ImportProblem("The connection, request or approved amount changed. Review a fresh quote.", 409)
        del _QUOTES[quote_id]
        return cost



def _db_schema_range(bounds, schema):
    ranges = bounds.get("schema")
    if ranges is None:
        return bounds, "dataset"
    if not isinstance(ranges, dict):
        raise ImportProblem("Databento returned unreadable per-schema history availability.", 502)
    return ranges.get(schema), "schema"


def _db_available_schemas(source, dataset, refresh=False):
    values = source.schemas(dataset, refresh=refresh)
    if not isinstance(values, list) or not all(isinstance(item, str) for item in values):
        raise ImportProblem("Databento returned an unreadable historical schema list.", 502)
    offered = set(values)
    bounds = source.dataset_range(dataset, refresh=refresh)
    if not isinstance(bounds, dict):
        raise ImportProblem("Databento returned unreadable historical availability.", 502)
    products = {}
    candidates = {"candles": tuple(DB_CANDLES.values()), **DB_EVENTS}
    intervals = {schema: tf for tf, schema in DB_CANDLES.items()}
    for product, choices in candidates.items():
        for schema in choices:
            if schema not in offered:
                continue
            window, scope = _db_schema_range(bounds, schema)
            if window is None:
                continue
            if not isinstance(window, dict) or not all(isinstance(window.get(key), str) for key in ("start", "end")):
                raise ImportProblem("Databento returned an unreadable historical window.", 502)
            try:
                first, last = utc(window["start"]), utc(window["end"])
            except (TypeError, ValueError, OverflowError):
                raise ImportProblem("Databento returned an unreadable historical window.", 502) from None
            if not first < last:
                continue
            item = {"id": schema, "start": window["start"], "end": window["end"], "scope": scope}
            if schema in intervals:
                item["timeframe"] = intervals[schema]
            products.setdefault(product, []).append(item)
    return products


def _whole_day_bounds(ranges):
    start = max(utc(row["start"]) for row in ranges)
    end = min(utc(row["end"]) for row in ranges)
    earliest = start.date()
    if start.hour or start.minute or start.second or start.microsecond:
        earliest += timedelta(days=1)
    latest = end.date() - timedelta(days=1)
    return {"earliest": earliest.isoformat(), "latest": latest.isoformat()} if earliest <= latest else {}


def _probe_db_catalogue(source, discovery, ids, refresh):
    deadline = time.monotonic() + DB_DISCOVERY_SECONDS
    detail = ""
    retry_after = 0
    stop_at = min(len(ids), discovery["offset"] + DB_DISCOVERY_BATCH)
    try:
        while discovery["offset"] < stop_at:
            if discovery["offset"]:
                time.sleep(0.2)
            if source.closed:
                return
            if time.monotonic() >= deadline:
                detail = "Databento catalogue discovery will resume from the last checked dataset."
                retry_after = DB_DISCOVERY_BATCH_PAUSE
                break
            dataset = ids[discovery["offset"]]
            try:
                schemas = _db_available_schemas(source, dataset, refresh)
            except MarketError as error:
                if error.status in (403, 404):
                    schemas = {}
                else:
                    detail = ("Databento limited metadata checks. Discovery will resume after the cooldown."
                              if error.status == 429 else str(error))
                    retry_after = DB_DISCOVERY_COOLDOWN
                    break
            except ImportProblem:
                detail = "Databento returned incomplete availability for some datasets."
                schemas = {}
            with source._lock:
                if schemas:
                    discovery["verified"].add(dataset)
                else:
                    discovery["verified"].discard(dataset)
                    discovery["pricing_samples"].pop(dataset, None)
            if source.closed:
                return
            sample = None
            if schemas:
                try:
                    sample = _db_pricing_sample(source, dataset, schemas, deadline)
                except TimeoutError:
                    detail = "Databento sample pricing will resume from the last checked dataset."
                    retry_after = DB_DISCOVERY_BATCH_PAUSE
                    break
                except MarketError as error:
                    if error.status == 429:
                        detail = "Databento limited metadata checks. Discovery will resume after the cooldown."
                        retry_after = DB_DISCOVERY_COOLDOWN
                        break
                except ImportProblem:
                    pass  # Invalid/unavailable quotes do not invalidate the archive range.
            with source._lock:
                discovery["offset"] += 1
                if sample:
                    discovery["pricing_samples"][dataset] = sample
                else:
                    discovery["pricing_samples"].pop(dataset, None)
        if discovery["offset"] < len(ids) and not retry_after:
            detail = "Checking more Databento datasets and pricing samples."
            retry_after = DB_DISCOVERY_BATCH_PAUSE
        if not discovery["verified"] and not detail:
            detail = "Databento did not confirm supported historical data for this key."
    finally:
        with source._lock:
            discovery.update(pending=False, detail=detail, retry_after=retry_after,
                             expires=time.monotonic() + (retry_after or DB_DISCOVERY_TTL))


def _db_catalogue(source, available, refresh=False, *, start=True):
    signature = tuple(available)
    with source._lock:
        now = time.monotonic()
        discovery = getattr(source, "_archive_discovery", None)
        wait = discovery and discovery["retry_after"] and now < discovery["expires"]
        stale = discovery and now >= discovery["expires"]
        changed = not discovery or signature != discovery["signature"]
        if start and (not discovery or (not discovery["pending"] and not wait and (changed or stale or refresh))):
            order = tuple(dict.fromkeys([d for d in DB_DISCOVERY_FIRST if d in available] + available))
            verified = discovery["verified"].intersection(available) if discovery else set()
            resume = discovery and not changed and discovery["retry_after"]
            offset = discovery["offset"] if resume else 0
            samples = dict(discovery["pricing_samples"]) if resume else {}
            discovery = {"signature": signature, "verified": verified, "pricing_samples": samples,
                         "offset": offset, "pending": True, "expires": float("inf"),
                         "retry_after": 0, "detail": ""}
            source._archive_discovery = discovery
            threading.Thread(target=_probe_db_catalogue, args=(source, discovery, order, refresh),
                             name="databento-archive-metadata", daemon=True).start()
        if not discovery:
            return set(), {"pending": False, "retry_after": 0, "detail": ""}, {}
        pending = discovery["pending"]
        retry_after = (2 if pending else
                       max(1, int(discovery["expires"] - now)) if discovery["retry_after"] else 0)
        detail = discovery["detail"] or ("Checking historical availability for this Databento key…" if pending else "")
        return (set(discovery["verified"]), {"pending": pending, "retry_after": retry_after, "detail": detail},
                dict(discovery["pricing_samples"]))


def _massive_extra_probes(dataset):
    return {product: partial(probe_stock_series, product) for product in STOCK_SERIES} if dataset == "stocks" else {}


def _massive_overview(source, dataset, refresh):
    if dataset and dataset not in MASSIVE_PRODUCTS:
        raise ImportProblem("Choose a dataset offered by Massive.", 422)
    extra = _massive_extra_probes(dataset)
    available, checks, discovery = source.history_access.discover(dataset, refresh=refresh, extra=extra)
    timeframe_checks = {tf: checks.pop(key, "unchecked") for tf, key in (
        ("1m", "candle:1m"), ("1h", "candle:1h"), ("1d", "candles"))} if dataset else {}
    products = ["candles"] if "available" in timeframe_checks.values() else []
    if dataset:
        products.extend(product for product, access in checks.items() if access == "available")
        checks["candles"] = ("available" if "available" in timeframe_checks.values() else timeframe_checks["1d"])
    if not discovery["pending"] and not (products if dataset else available):
        if checks and all(state == "denied" for state in checks.values()):
            raise ImportProblem("This Massive key does not include access to the checked historical products. Check your Massive subscriptions.", 403)
        raise ImportProblem("Massive did not return a usable historical product for these checks.", 404)
    meta = {"datasets": available, "markets": [{"id": market, "name": MASSIVE_NAMES[market]} for market in available],
            "timeframes": [tf for tf, access in timeframe_checks.items() if access == "available"], "history": {},
            "max_import_rows": MAX_ROWS,
            "timeframe_checks": timeframe_checks,
            "discovery": discovery, "product_checks" if dataset else "market_checks": checks,
            "whole_date_products": [product for product in products if product in STOCK_SERIES],
            # Before the earliest possible midnight ET the latest US session
            # may still be blocked on Basic; suggest a complete calendar day.
            "recommended_latest": ((datetime.now(UTC) - timedelta(hours=5)).date() - timedelta(days=1)).isoformat(),
            "entitlement_note": "Access is checked on recent history. Your Massive plan sets the available dates and delay for your exact selection."}
    return {"meta": meta, "products": products, "reference": [], "usage": None}


def overview(source, dataset="", *, refresh=False):
    if source.closed:
        raise ImportProblem("Reconnect this provider to import its historical data.", 409)
    if source.name == "massive":
        return _massive_overview(source, dataset, refresh)
    markets = source.markets(refresh=refresh)
    available = [row["id"] for row in markets]
    if dataset and dataset not in available:
        raise ImportProblem("Choose a dataset offered by Databento.")
    verified, discovery, pricing = _db_catalogue(source, available, refresh, start=not dataset)
    choices = _db_available_schemas(source, dataset, refresh) if dataset else {}
    if choices:
        verified.add(dataset)
    meta = {
        "datasets": [market for market in available if market in verified],
        "markets": [row for row in markets if row["id"] in verified],
        "timeframes": [],
        "history": {},
        "max_import_rows": MAX_ROWS,
        "discovery": discovery,
        "pricing_samples": {market: sample for market, sample in pricing.items() if market in verified},
        "cost_policy": "Databento estimates the exact request before download. A positive estimate requires approval.",
        "entitlement_note": ("Availability is checked with this key. Databento prices the exact "
                             "symbol, schema and date range when you request a download."),
    }
    if dataset:
        meta["historical_schemas"] = choices
        meta["timeframes"] = [item["timeframe"] for item in choices.get("candles", ())]
        for product, schemes in choices.items():
            # Existing clients use the default quote schema and a candle
            # range common to all of the native intervals they offer.
            meta["history"][product] = _whole_day_bounds(schemes if product == "candles" else schemes[:1])
    return {"meta": meta, "products": list(choices), "reference": [], "usage": None}


def catalogue(source, dataset, query, cursor, limit):
    if source.name == "databento":
        source.require_market(dataset)
        if not _db_available_schemas(source, dataset):
            raise ImportProblem("Databento did not confirm supported historical data for this dataset.", 403)
        data = source.historical_page(dataset, query, cursor, limit)
    else:
        if dataset not in MASSIVE_PRODUCTS:
            raise ImportProblem("Choose a dataset offered by Massive.", 422)
        available, checks, discovery = source.history_access.discover(dataset, only=("candles",))
        if dataset not in available:
            if checks["candles"] == "denied":
                raise ImportProblem("This Massive key does not include historical access to the selected market.", 403)
            if discovery["pending"]:
                return {"rows": [], "next": None, "pending": True, "detail": discovery["detail"]}
            raise ImportProblem("Massive did not return historical access for this market.", 404)
        data = source.archive_page(dataset, query, cursor, limit)
    return {"rows": data["items"], "next": data.get("next") or None,
            "pending": bool(data.get("loading") or data.get("refreshing")), "detail": data.get("message", "")}


def prepare(source, body, userdata, *, review_window=False, connection_current=None):
    dataset, symbol, product = body.dataset.strip(), body.symbol.strip(), body.product
    if not SYMBOL.fullmatch(symbol) or symbol.upper() == "ALL_SYMBOLS" or symbol.startswith(dataset + ":"):
        raise ImportProblem("Choose one exact raw symbol from this dataset.")
    if source.name == "massive" and not matches_archive_symbol(dataset, symbol):
        raise ImportProblem("Choose a Massive symbol from the selected historical market.", 422)
    dates = [body.start.strip(), body.end.strip()]
    days = all(DAY.fullmatch(value) for value in dates)
    if not days and not all(INSTANT.fullmatch(value) for value in dates):
        raise ImportProblem("Choose two inclusive UTC dates or two UTC timestamps such as "
                            "2026-10-01T13:30:00Z (end exclusive).")
    if source.name == "massive" and product in STOCK_SERIES and not days:
        raise ImportProblem("This Massive stock dataset uses whole dates. Choose a From and To date.", 422)
    start, end = _bound(dates[0]), _bound(dates[1], end=days)
    now = datetime.now(UTC)
    latest = now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1) if days else now
    if start >= end or end > latest:
        raise ImportProblem("Choose an end on or after the start date and within available history.")
    if end - start > timedelta(days=3650):
        raise ImportProblem("Choose a range of ten years or less.", 413)
    timeframe = body.timeframe if product == "candles" else None
    if source.name == "massive":
        extra = _massive_extra_probes(dataset)
        if product not in (*MASSIVE_PRODUCTS.get(dataset, ()), *extra):
            message = ("Massive does not publish historical market depth or individual orders."
                       if product in ("book", "orders")
                       else "This Massive market does not offer the selected historical product.")
            raise ImportProblem(message, 422)
        if product == "candles" and timeframe not in MASSIVE_CANDLES:
            raise ImportProblem("Choose a native candle interval offered by this dataset.")
        check = f"candle:{timeframe}" if timeframe in ("1m", "1h") else product
        _, checks, discovery = source.history_access.discover(dataset, extra=extra, only=(check,))
        if checks[check] == "denied":
            raise ImportProblem("This Massive plan does not include the checked historical product. Verify the plan and dates in the Massive dashboard.", 403)
        if checks[check] == "unchecked":
            raise ImportProblem(discovery["detail"] or "Massive is still checking historical access.", 429)
        if checks[check] == "temporary":
            raise ImportProblem("Massive could not finish checking historical access. Try again.", 502)
        # A quiet sample is not an entitlement verdict. The user's exact
        # requested symbol and dates still go through the protected endpoint.
    else:
        caps = overview(source, dataset)
        if product not in caps["products"]:
            raise ImportProblem("This provider dataset does not offer the selected historical product.", 422)
        if product == "candles" and timeframe not in caps["meta"]["timeframes"]:
            raise ImportProblem("Choose a native candle interval offered by this dataset.")
    spec = {"kind": "ohlcv" if product == "candles" else "archive", "dataset": dataset,
            "symbol": symbol, "name": symbol, "source": source.name + "-import",
            "timeframe": timeframe, "product": product, "start": start, "end": end,
            "folder": body.folder.strip().strip("/") or source.title,
            "connection_current": connection_current}
    if source.name == "databento":
        choices = caps["meta"]["historical_schemas"][product]
        requested_schema = getattr(body, "archive_schema", "")
        if requested_schema and not isinstance(requested_schema, str):
            raise ImportProblem("Choose a Databento schema offered for this historical product.")
        if timeframe:
            choices = [item for item in choices if item["timeframe"] == timeframe]
        if requested_schema:
            choices = [item for item in choices if item["id"] == requested_schema]
        if not choices:
            raise ImportProblem("Choose a Databento schema offered for this product and interval.", 422)
        # When the caller left the schema implicit, use the first compatible
        # format in preference order. An explicit schema is never substituted.
        available = next((item for item in choices
                          if utc(item["start"]) <= start and end <= utc(item["end"])), None)
        if available is None:
            bounds = choices[0]
            raise ImportProblem("The full date range is outside the Databento archive. "
                                f"Available {bounds['start']} to {bounds['end']} (exclusive). "
                                "Choose complete UTC dates or timestamps in that range.", 422)
        spec["schema"] = available["id"]
        spec["review_window"] = review_window
        quote_id = getattr(body, "quote_id", "") or ""
        amount = getattr(body, "approve_amount", "") or ""
        if quote_id or amount:
            if not review_window or not quote_id or not amount:
                raise ImportProblem("Approve the quoted amount in the Terminal import review.", 403)
            approved = _approval(source, spec, quote_id, amount)
        else:
            approved = Decimal(0)
        _check_current(source, spec)
        params = _db_params(spec, start, end)
        cost = _db_cost(source, params)
        _check_current(source, spec)
        if cost > approved:
            if _db_count_is_exact(spec["schema"], start, end):
                _check_row_count(_db_count(source, params))
            raise _new_quote(source, spec, cost)
        spec["approved_cost"] = approved
    elif getattr(body, "quote_id", "") or getattr(body, "approve_amount", ""):
        raise ImportProblem("That Databento quote applies to a different connection.", 409)
    return spec


def _check_current(source, spec, deadline=None):
    current = spec["connection_current"]
    if source.closed or (current is not None and not current()):
        raise ImportProblem("The provider connection changed. Start the import again.", 409)
    if deadline is not None and time.monotonic() >= deadline:
        raise ImportProblem("The download took too long. Choose a shorter date range.", 408)


def _db_count_is_exact(schema, start, end):
    # Metadata rounds these snapshot schemas to days and other schemas to
    # ten-minute buckets. Use the exact requested times for every transfer.
    if schema in ("definition", "status"):
        return all(t.time() == datetime.min.time() for t in (start, end))
    return all(t.minute % 10 == 0 and not t.second and not t.microsecond for t in (start, end))


def _db_params(spec, start, end):
    params = {"dataset": spec["dataset"], "symbols": spec["symbol"], "schema": spec["schema"],
              "stype_in": "raw_symbol", "stype_out": "instrument_id",
              "start": start.isoformat(), "end": end.isoformat()}
    if not _db_count_is_exact(spec["schema"], start, end):
        # Stop with an explicit refusal on the sentinel, never save exactly
        # the venue's requested limit as if that download were complete.
        params["limit"] = str(MAX_ROWS + 1)
    return params


def _db_windows(start, end, expected, approved):
    """The windows a selection is asked in, in time order: one, unless the vendor counts more than a window holds."""
    if approved > 0:
        return [(start, end)]        # a paid approval is for one vendor request
    if expected is None:             # no exact count for these times: the windows of before
        days = 7
    elif expected <= DB_PAGE_RECORDS:
        return [(start, end)]
    else:
        parts = -(-expected // DB_PAGE_RECORDS)
        days = max(1, math.ceil((end - start) / timedelta(days=1) / parts))
    windows, cursor = [], start
    while cursor < end:
        if expected is None:
            stop = cursor + timedelta(days=days)
        else:                        # cut at UTC midnights, where the vendor's count of a window is exact
            stop = cursor.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=days)
        stop = min(end, stop)
        windows.append((cursor, stop))
        cursor = stop
    return windows


def _db_lines(response):
    pending = b""
    for chunk in response.iter_bytes():
        lines = (pending + chunk).split(b"\n")
        pending = lines.pop()
        if len(pending) > 65536:
            raise ImportProblem("Databento returned an oversized record.", 502)
        for line in lines:
            if len(line) > 65536:
                raise ImportProblem("Databento returned an oversized record.", 502)
            if line:
                yield line
    if pending:
        raise ImportProblem("Databento's archive ended with an incomplete record.", 502)


def _db_row(line, schema, begin_ns, end_ns):
    row = json.loads(line)
    if not isinstance(row, dict) or any(key in row for key in ("error", "err", "detail")):
        raise ImportProblem("Databento reported an error during the archive transfer.", 502)
    head = row["hd"]
    rtype, fields = DB_RECORDS[schema]
    if int(head["rtype"]) == 21:
        raise ImportProblem("Databento reported an error during the archive transfer.", 502)
    if int(head["rtype"]) != rtype or "instrument_id" not in head or any(
            row.get(field) is None for field in fields):
        raise ImportProblem("Databento returned an incomplete record or unexpected schema.", 502)
    if "levels" in fields:
        depth = 10 if schema == "mbp-10" else 1
        attribution = ("bid_pb", "ask_pb") if schema in ("cmbp-1", "cbbo-1s", "cbbo-1m", "tcbbo") else ("bid_ct", "ask_ct")
        level_fields = {"bid_px", "ask_px", "bid_sz", "ask_sz", *attribution}
        if not isinstance(row["levels"], list) or len(row["levels"]) != depth or any(
                not isinstance(level, dict) or not level_fields <= level.keys() for level in row["levels"]):
            raise ImportProblem("Databento returned incomplete book levels.", 502)
    stamp = int(head["ts_event"])
    index_time = int(row.get("ts_recv", stamp))
    if not begin_ns <= index_time < end_ns:
        raise ImportProblem("Databento returned records outside the requested time range.", 502)
    # Use the same timestamp as the historical query. The source's event
    # timestamp remains in the raw fields, including any undefined value.
    return index_time, row


def _check_price(source, spec, params, ceiling):
    cost = _db_cost(source, params)
    if cost > ceiling:
        # Requote the whole selection even when an included page price
        # unexpectedly changes, so the next approval has the same scope.
        whole = _db_params(spec, spec["start"], spec["end"])
        full_cost = cost if params == whole else _db_cost(source, whole)
        if full_cost > ceiling:
            raise _new_quote(source, spec, full_cost)
        raise ImportProblem("Databento archive pricing changed. Review a new request.", 409)
    return cost


def _db_count(source, params):
    count = source._post_json("metadata.get_record_count", {k: v for k, v in params.items() if k != "stype_out"})
    if type(count) is not int or count < 0:
        raise ImportProblem("Databento did not confirm the archive's record count.", 502)
    return count


def _databento(source, spec):
    start, end = spec["start"], spec["end"]
    full = _db_params(spec, start, end)
    approved = spec["approved_cost"]
    _check_current(source, spec)
    expected = _db_count(source, full) if _db_count_is_exact(spec["schema"], start, end) else None
    if expected is not None:
        _check_row_count(expected)
    if expected == 0:
        return
    count = 0
    # A paid authorization refers to one vendor request. An included selection
    # is asked whole too, unless it is larger than a window holds; each window
    # is then independently confirmed to cost zero.
    checked_full = False
    for cursor, page_end in _db_windows(start, end, expected, approved):
        _check_current(source, spec)
        params = _db_params(spec, cursor, page_end)
        size = expected if params == full else (
            _db_count(source, params) if _db_count_is_exact(spec["schema"], cursor, page_end) else None)
        if size != 0:
            if size is not None:
                _check_row_count(count + size)
            if not checked_full and params != full:
                _check_price(source, spec, full, approved)
            cost = _check_price(source, spec, params, approved)
            checked_full = True
            if cost:
                spec["quoted_cost_usd"] = _quote_amount(cost)
            _check_current(source, spec)
            page_count = 0
            begin_ns, end_ns = int(cursor.timestamp()) * NANO, int(page_end.timestamp()) * NANO
            with source.http.stream("POST", "timeseries.get_range", data={
                **params, "encoding": "json", "compression": "none", "pretty_px": "false", "pretty_ts": "false",
            }) as response:
                checked(response)
                if response.status_code != 200:
                    raise ImportProblem("Databento did not return a complete archive response.", 502)
                if size is None and response.http_version.startswith("HTTP/1.") and not (
                    "content-length" in response.headers or
                    "chunked" in response.headers.get("transfer-encoding", "").lower()
                ):
                    raise ImportProblem("Databento did not frame the archive for a verifiable transfer.", 502)
                for line in _db_lines(response):
                    if not page_count & 255:
                        _check_current(source, spec)
                    page_count += 1
                    if size is not None and page_count > size:
                        raise ImportProblem("Databento returned more records than confirmed.", 502)
                    yield _db_row(line, spec["schema"], begin_ns, end_ns)
            if size is not None and page_count != size:
                raise ImportProblem("Databento's archive record count did not match. Nothing was saved.", 502)
            count += page_count
    if expected is not None and count != expected:
        raise ImportProblem("Databento's complete record count did not match. Nothing was saved.", 502)


def _massive_page(source, spec, deadline, path, params):
    # A rate-limited page may wait. Successful pages get a fresh retry window.
    if deadline is None:
        deadline = time.monotonic() + 30 * 60
    for attempt in range(MASSIVE_RATE_RETRIES + 1):
        _check_current(source, spec, deadline)
        try:
            return historical_get(source, path, params)
        except RateLimited as error:
            resume = time.monotonic() + error.retry_after
            if attempt == MASSIVE_RATE_RETRIES or resume >= deadline:
                raise
            while (remaining := resume - time.monotonic()) > 0:
                _check_current(source, spec, deadline)
                time.sleep(min(remaining, 1))


def _massive(source, spec, deadline=None):
    start, end = spec["start"], spec["end"]
    start_ns, end_ns = int(start.timestamp()) * NANO, int(end.timestamp()) * NANO
    product = spec["product"]
    dated = product in STOCK_SERIES
    vendor_date_order = product not in FINANCIAL_STATEMENTS
    candle = spec["kind"] == "ohlcv"
    market = spec["dataset"]
    futures = market == "futures"
    clock = {"futures": "timestamp", "fx": "participant_timestamp",
             "crypto": "participant_timestamp"}.get(market, "sip_timestamp")
    span = (MASSIVE_DAY_SPANS[spec["timeframe"]] if candle else 3650)
    cursor = start
    previous_stamp = None
    while cursor < end:
        page_end = min(end, cursor + timedelta(days=span))
        window_start, window_end = int(cursor.timestamp()) * NANO, int(page_end.timestamp()) * NANO
        if dated:
            path, params = stock_series_request(product, spec["symbol"], cursor, page_end, PAGE_SIZE)
        else:
            path, params = history_request(spec, cursor, page_end, limit=MASSIVE_PRICE_PAGE_SIZE)
        page_limit = params["limit"]
        seen = set()
        empty_pages = 0
        while True:
            page = _massive_page(source, spec, deadline, path, params)
            records = page.get("results", [])
            if page.get("status") not in ("OK", "DELAYED") or not isinstance(records, list) or len(records) > page_limit:
                raise ImportProblem("Massive returned an unreadable history page.", 502)
            progress = False
            for row in records:
                if candle:
                    stamp = int(row["window_start"]) if futures else int(row["t"]) * 1_000_000
                    # The aggregate endpoint snaps to full vendor intervals.
                    # Filter selection boundaries and reject duplicated bars.
                    if not window_start <= stamp < window_end:
                        continue
                    if previous_stamp is not None and stamp <= previous_stamp:
                        raise ImportProblem("Massive's candle pages overlap or are out of order.", 502)
                    previous_stamp = stamp
                else:
                    stamp = stock_series_time(product, spec["symbol"], row) if dated else int(row[clock])
                    if not start_ns <= stamp < end_ns:
                        raise ImportProblem("Massive returned a row outside the requested range.", 502)
                    if vendor_date_order and previous_stamp is not None and stamp < previous_stamp:
                        raise ImportProblem("Massive's archive pages are out of order.", 502)
                    previous_stamp = stamp
                progress = True
                yield stamp, row
            if page.get("next_url") in (None, ""):
                if candle and (len(records) == page_limit or page.get("queryCount") == page_limit):
                    raise ImportProblem("Massive reached its candle limit without a continuation. Choose shorter dates.", 413)
                break
            try:
                cursor_value = source.cursor(page) if isinstance(page["next_url"], str) else ""
            except (TypeError, ValueError):
                cursor_value = ""
            if not cursor_value or cursor_value in seen or len(cursor_value) > 4096:
                raise ImportProblem("Massive returned an invalid history continuation.", 502)
            empty_pages = 0 if progress else empty_pages + 1
            if empty_pages >= MASSIVE_EMPTY_PAGES:
                raise ImportProblem("Massive returned repeated pages without usable records.", 502)
            seen.add(cursor_value)
            params = {"cursor": cursor_value}
        cursor = page_end


def _iso_ns(stamp):
    sec, ns = divmod(stamp, NANO)
    return datetime.fromtimestamp(sec, UTC).strftime("%Y-%m-%dT%H:%M:%S") + f".{ns:09d}Z"


def _stamp_text():
    """`_iso_ns`, remembering the second it last wrote: an archive's records come many to the second."""
    last = [None, ""]

    def text(stamp):
        sec, ns = divmod(stamp, NANO)
        if sec != last[0]:
            last[:] = sec, datetime.fromtimestamp(sec, UTC).strftime("%Y-%m-%dT%H:%M:%S")
        return f"{last[1]}.{ns:09d}Z"
    return text


def _flatten(row):
    fields = {}
    for key, value in row.items():
        if key == "hd":
            fields.update({"hd_" + k: v for k, v in value.items()})
        elif isinstance(value, (dict, list)):
            fields[key] = json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        else:
            fields[key] = value
    return fields


def _candle(source, stamp, row, spec):
    if stamp % NANO:
        raise ImportProblem("The vendor returned a fractional candle time.", 502)
    fields = ("open", "high", "low", "close", "volume")
    if source.name == "databento":
        values = [int(row[key]) for key in fields]
        if any(abs(value) >= 9223372036854775807 for value in values[:4]):
            raise ImportProblem("Databento returned an undefined candle price.", 502)
        values[:4] = [value / NANO for value in values[:4]]
    else:
        keys = fields if spec["dataset"] == "futures" else ("o", "h", "l", "c", "v")
        values = [row.get(k) for k in keys]
        if values[4] is None and spec["dataset"] in ("fx", "indices"):
            values[4] = 0  # these aggregate products need not report traded volume
    return _row({"symbol": spec["symbol"], "timestamp": _iso_ns(stamp)[:19] + "Z",
                 **dict(zip(fields, values))}, spec)[1]


def _write_download(source, spec, job, stage):
    """Write complete rows with memory independent of the size of the import."""
    first = last = None
    count = 0
    candle = spec["kind"] == "ohlcv"
    columns = {"time": None}
    rows = _databento(source, spec) if source.name == "databento" else _massive(source, spec)
    with closing(rows), ExitStack() as files:
        output = files.enter_context(stage.open("w", encoding="utf-8", newline=""))
        writer = csv.writer(output)
        filing_order = journal = body = body_writer = None
        ragged = False
        stamp_text = _stamp_text()
        if candle:
            writer.writerow(["ts", "open", "high", "low", "close", "volume"])
        elif source.name == "massive" and spec["product"] in FINANCIAL_STATEMENTS:
            journal = files.enter_context(tempfile.TemporaryFile(dir=stage.parent, mode="w+t", encoding="utf-8"))
            # The vendor sorts by reporting period. Keep a disk index to emit even
            # restated reports in filing-date order without collecting row offsets in RAM.
            filing_order = files.enter_context(closing(sqlite3.connect(stage.parent / "filings.db")))
            filing_order.execute("CREATE TABLE filings (stamp INTEGER, pos INTEGER, PRIMARY KEY (stamp, pos)) WITHOUT ROWID")
        else:
            # The header is known only at the end (a late record may bring a field), so the rows are written
            # once, as CSV, into a file of their own and put under the header afterwards. Writing each row as
            # JSON first and as CSV after, as before 2026-12-08, took twice as long: 44,000 records a second.
            body = files.enter_context(tempfile.TemporaryFile(dir=stage.parent, mode="w+t", encoding="utf-8", newline=""))
            body_writer = csv.writer(body)
        for count, (stamp, row) in enumerate(rows, 1):
            _check_row_count(count)
            if candle:
                if last is not None and stamp <= last:
                    raise ImportProblem("The vendor returned ambiguous candle times.", 502)
                writer.writerow(_candle(source, stamp, row, spec))
            else:
                fields = _flatten(row)
                fields["time"] = stamp_text(stamp)
                if not fields.keys() <= columns.keys():
                    columns.update(dict.fromkeys(fields))
                    if len(columns) > 512:
                        raise ImportProblem("This archive has too many columns.", 502)
                    ragged = ragged or count > 1
                # Columns only grow at the end. Positional rows avoid repeating the
                # same field names millions of times and preserve late optional fields.
                values = [fields.get(key) for key in columns]
                if body_writer is not None:
                    for value in values:
                        if type(value) is float and not math.isfinite(value):
                            raise ValueError("a number that is not finite")
                    body_writer.writerow(values)
                else:
                    filing_order.execute("INSERT INTO filings VALUES (?, ?)", (stamp, journal.tell()))
                    journal.write(json.dumps(values, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n")
            first = stamp if first is None else min(first, stamp)
            last = stamp if last is None else max(last, stamp)
            if count == 1 or count % 500 == 0:
                _check_current(source, spec)
                job.update(rows=count, detail=f"Downloaded {count:,} records")
        if not count:
            raise ImportProblem("No history was returned for this selection.", 404)
        if not candle:
            job.update(status="importing", detail=f"Writing {count:,} records to CSV")
            spec["columns"] = list(columns)
            writer.writerow(columns)
            if body is not None and not ragged:
                _check_current(source, spec)
                body.seek(0)
                shutil.copyfileobj(body, output, 1 << 20)       # every row already has every column
            elif body is not None:
                body.seek(0)
                for index, values in enumerate(csv.reader(body)):
                    if index % 4096 == 0:
                        _check_current(source, spec)
                    values.extend([None] * (len(columns) - len(values)))
                    writer.writerow(values)
            else:
                journal.seek(0)
                for index, line in enumerate(_filing_lines(journal, filing_order)):
                    if index % 4096 == 0:
                        _check_current(source, spec)
                    values = json.loads(line)
                    values.extend([None] * (len(columns) - len(values)))
                    writer.writerow(values)
        output.flush()
        os.fsync(output.fileno())
    return count, datetime.fromtimestamp(first // NANO, UTC), datetime.fromtimestamp(last // NANO, UTC)


def _filing_lines(journal, db):
    for (offset,) in db.execute("SELECT pos FROM filings ORDER BY stamp, pos"):
        journal.seek(offset)
        yield journal.readline()


def download(source, spec, userdata, job):
    try:
        directory = userdata.data_dir()
        directory.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".lse-import-", dir=directory) as working:
            stage = Path(working) / "archive.csv"
            count, first, last = _write_download(source, spec, job, stage)
            job.update(status="importing", detail="Saving the complete download to your library")
            with source._lock:
                _check_current(source, spec)
                entry, total = _commit(stage, spec, userdata, count, first, last)
        job.update(status="done", entry=entry, file_bytes=total, detail=f"Imported {count:,} rows")
    except MarketError as exc:
        raise ImportProblem(str(exc), exc.status) from None
    except (OSError, sqlite3.Error) as exc:
        if (getattr(exc, "errno", None) in (errno.ENOSPC, getattr(errno, "EDQUOT", errno.ENOSPC))
                or getattr(exc, "winerror", None) in (39, 112)
                or getattr(exc, "sqlite_errorcode", None) == sqlite3.SQLITE_FULL):
            raise ImportProblem("The drive containing My Data is full. Free space and retry the import.", 507) from None
        raise
    except (httpx.HTTPError, KeyError, TypeError, ValueError, UnicodeError):
        raise ImportProblem("The provider archive was interrupted or malformed. Nothing was saved.", 502) from None
