"""Exchange-specific instrument catalogues and authenticated depth streams for the desktop."""
import asyncio
import inspect
import ipaddress
import json
import os
import re
import time
from collections import OrderedDict
from typing import Literal
from urllib.parse import urlsplit

import httpx
from fastapi import HTTPException, Query, Request
from fastapi.responses import Response, StreamingResponse
from websockets.exceptions import ConnectionClosed, InvalidHandshake

from .cme_leaders import CmeLeaders, search_leaders
from .config import get_lse_api_key
from .instrument_photos import catalogue_photos
from .exchange_quotes import QuoteBoard
from . import feed_check, market_account

try:
    from websockets.asyncio.client import connect

    class FeedSocket(connect):
        def process_redirect(self, exc):
            return exc  # An exchange key is bound to one socket host.

    HEADER_ARG = "additional_headers"
except ImportError:  # websockets 11 and 12
    from websockets.legacy.client import Connect

    class FeedSocket(Connect):
        def handle_redirect(self, uri):
            raise InvalidHandshake("The exchange endpoint redirected.")

    HEADER_ARG = "extra_headers"


Market = Literal["cme", "nasdaq"]
HOST = {"cme": "cme.londonstrategicedge.com", "nasdaq": "nasdaq.londonstrategicedge.com"}
NAMES = {"cme": "CME", "nasdaq": "Nasdaq"}


def local_address(name, schemes):
    """A test address for an exchange call, from the environment, or None.

    LSE_TERMINAL_<MARKET>_STREAM_URL (ws://127.0.0.1:PORT/v1/stream) and LSE_TERMINAL_<MARKET>_DEPTHMAP_URL
    (http://127.0.0.1:PORT/v1/depthmap) point the engine at a copy of the exchange host on this machine, for a
    check before a release. Only a loopback address is ever honoured: the customer's key goes with every such
    call, so no setting may send it to another machine."""
    url = os.environ.get(name, "").strip()
    if not url:
        return None
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
        local = host == "localhost" or ipaddress.ip_address(host).is_loopback
    except ValueError:
        local = False
    return url if local and parts.scheme in schemes and not parts.username else None


def stream_url(market):
    """Where a market's stream is opened.

    The CME address is always asked for the book (`?book=1`): its Level 3 join hands over a contract's resting orders
    only to a connection that asks, so that programs written for the join of before get what they always got. A host
    that does not know the word ignores it; one that does says `"book": true` in its hello. It goes in the address,
    never in the subscribe message, which refuses a field it does not know."""
    url = local_address(f"LSE_TERMINAL_{market.upper()}_STREAM_URL", ("ws", "wss")) or f"wss://{HOST[market]}/v1/stream"
    if market == "cme" and not re.search(r"[?&]book=", url):
        url += ("&" if "?" in url else "?") + "book=1"
    return url


def depth_map_url(market):
    return local_address(f"LSE_TERMINAL_{market.upper()}_DEPTHMAP_URL", ("http", "https")) or f"https://{HOST[market]}/v1/depthmap"


def day_candles_url(market):
    """Where an exchange host keeps the candles of the stretch the price archive has not stored yet, or None.

    The archive stores a trading day after it ends. The CME host keeps the trades of the last two days as candles
    (`GET /v1/depthmap/candles`, the same words and numbers as the archive's), so a chart of a CME contract reaches
    the present. LSE_TERMINAL_CME_DAYCANDLES_URL points at a copy on this machine (loopback only, as above)."""
    if market != "cme":
        return None
    return local_address("LSE_TERMINAL_CME_DAYCANDLES_URL", ("http", "https")) or f"https://{HOST[market]}/v1/depthmap/candles"
CATALOGUE = "https://download.londonstrategicedge.com/v3"
PUBLIC_PAIRS = "https://londonstrategicedge.com/lse3-api/pairs"
# The archive's overview: each market's instruments (and CME's contracts), the figures the website shows, answered
# to any key, a Free one and one without an exchange plan included. A signed-in Terminal asks the data server with its
# own key; a visitor asks the site's public route, which is a Cloudflare function each call of which counts against
# the Workers allowance, so a signed-in Terminal never uses it unless its
# own read is refused.
OVERVIEW = "https://londonstrategicedge.com/lse3-api/overview"
COUNTS_TTL = 6 * 3600
COUNTS_RETRY = 120
PAGE = 40
PUBLIC_PAGE_TTL = 300
PUBLIC_PAGE_LIMIT = 128


def require_key():
    key = get_lse_api_key()
    if not key:
        raise HTTPException(409, "Connect your LSE account in Markets.")
    return key


async def read_json(url, key, params=None):
    try:
        async with httpx.AsyncClient(timeout=10, trust_env=False, follow_redirects=False) as client:
            headers = {"User-Agent": "lse-terminal/desktop"}
            if key:
                headers["X-API-Key"] = key
            response = await client.get(url, params=params, headers=headers)
        if response.status_code in (401, 403):
            raise HTTPException(response.status_code, "Your LSE connection does not include this market or depth level.")
        if response.status_code == 429:
            raise HTTPException(429, "Your exchange request limit was reached. Try again shortly.")
        response.raise_for_status()
        body = response.json()
        if isinstance(body, dict):
            return body
    except (httpx.HTTPError, ValueError):
        pass
    raise HTTPException(502, "The exchange catalogue is unavailable. Try again.")


MAP_RESOLUTIONS = (1, 10, 60)  # seconds a column of the depth map spans
MAP_REFUSALS = {
    400: "The depth map could not read this window.",
    401: "The depth map refused this key. Check your {market} subscription in your LSE account.",
    403: "Your LSE connection does not include the {market} order book.",
    404: "No depth map is kept for this instrument.",
    413: "That window is too wide for this detail. Zoom in, or use a longer timeframe.",
    429: "Your exchange request limit was reached. Try again shortly.",
}
# What a market's instruments are named by on its exchange host: a Nasdaq ticker; a CME contract (ESZ6), a spread
# (ESZ6-ESH7) or an option (ESZ6 C7600).
MAP_SYMBOLS = {"nasdaq": re.compile(r"[A-Za-z0-9.\-]+"), "cme": re.compile(r"[A-Za-z0-9.\-:+_ ]+")}


async def read_depth_map(key, params, market="nasdaq"):
    """The exchange host's answer for a window of a market's order book through time, as its bytes.

    The body is the public call's own (application/vnd.lse.depthmap, magic LSDM); the page reads it. A refusal is
    returned in the customer's words and upstream text is never passed on (it may name the key)."""
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(30, connect=8), trust_env=False, follow_redirects=False) as client:
            response = await client.get(depth_map_url(market), params=params,
                                        headers={"X-API-Key": key, "User-Agent": "lse-terminal/desktop"})
    except httpx.HTTPError:
        raise HTTPException(502, "The depth map is unavailable. Try again.")
    if response.status_code == 200 and response.content[:4] == b"LSDM":
        return response.content
    status = response.status_code if response.status_code in MAP_REFUSALS else 502
    raise HTTPException(status, MAP_REFUSALS.get(status, "The depth map is unavailable. Try again.").format(market=NAMES[market]))


def socket(market, key):
    options = {HEADER_ARG: {"X-API-Key": key}, "open_timeout": 8, "close_timeout": 1,
               "max_size": 16 * 1024 * 1024, "compression": None}
    if "proxy" in inspect.signature(FeedSocket).parameters:
        options["proxy"] = None
    return FeedSocket(stream_url(market), **options)


def stream_error(exc):
    """Return only customer-facing protocol states. Upstream details may contain credentials."""
    status = getattr(getattr(exc, "response", None), "status_code", None) or getattr(exc, "status_code", None)
    code = getattr(getattr(exc, "rcvd", None), "code", None)
    reason = str(getattr(getattr(exc, "rcvd", None), "reason", "")).lower()
    if status in (401, 403) or code == 4001:
        return "The feed refused this key. Check your market subscription in your LSE account.", False
    if "standard or above" in reason or "level" in reason and ("plan" in reason or "no level" in reason):
        return "Your subscription does not include this depth level.", False
    if "limit" in reason or "cap" in reason or status == 429:
        return "Your exchange connection or symbol limit is in use. Close another book and retry.", False
    if code == 1008 and ("symbol" in reason or "instrument" in reason):
        return "No live book is available for this instrument right now.", False
    if code == 1008:
        return "The exchange declined this subscription. Check the key and the selected level.", False
    return "The live feed is unavailable.", True


def entitlement(usage, market):
    if not isinstance(usage.get("markets"), list):
        raise HTTPException(502, "LSE could not confirm your exchange access.")
    if usage.get("withheld") or market not in usage["markets"]:
        return [], ""
    offered = (usage.get("levels") or {}).get(market, [])
    plan = (usage.get("history") or {}).get(market, {}).get("plan") or usage.get("plan") or ""
    return [n for n in (1, 2, 3) if f"L{n}" in offered], plan


class ExchangeFeeds:
    def __init__(self):
        self.access_lock = asyncio.Lock()
        self.cached_access = None
        self.quote_board = QuoteBoard(socket)
        self.leaders = CmeLeaders()
        self.public_pages = OrderedDict()
        self.public_reads = {}
        self.errors = {}
        self.counts_lock = asyncio.Lock()
        self.counts_cache = (0.0, {})

    async def counts(self, key=None):
        """How many instruments each venue folder holds, from the archive's overview: {"cme": {"instruments": 9339,
        "contracts": 2774434}, "nasdaq": {"instruments": 34143}}. Kept for six hours (the figures change once a day
        at most); an unreadable overview answers what was read before, or nothing, and is asked again two minutes
        later."""
        async with self.counts_lock:
            due, cached = self.counts_cache
            if time.monotonic() < due:
                return cached
            counts = {}
            try:
                try:
                    body = await read_json(CATALOGUE + "/overview", key) if key else await read_json(OVERVIEW, None)
                except HTTPException:
                    if not key:
                        raise
                    body = await read_json(OVERVIEW, None)
                for row in body.get("markets") or []:
                    market = row.get("market") if isinstance(row, dict) else None
                    if market not in HOST:
                        continue
                    figures = {name: row[name] for name in ("instruments", "contracts")
                               if isinstance(row.get(name), int) and not isinstance(row.get(name), bool) and row[name] > 0}
                    if "instruments" in figures:
                        counts[market] = figures
            except HTTPException:
                pass
            self.counts_cache = (time.monotonic() + (COUNTS_TTL if counts else COUNTS_RETRY), counts or cached)
            return counts or cached

    async def access(self, key):
        async with self.access_lock:
            cache = self.cached_access
            routed = market_account.linked(key)
            identity = (key, routed)
            if cache and cache[0] == identity and cache[1] > time.monotonic():
                return cache[2]
            markets = {}
            errors = {}
            credentials = {market: routed.get(market) or key for market in HOST}
            unique = list(dict.fromkeys(credentials.values()))
            replies = dict(zip(unique, await asyncio.gather(*(read_json(CATALOGUE + "/usage", k) for k in unique),
                                                            return_exceptions=True)))
            for market, credential in credentials.items():
                data = replies[credential]
                if isinstance(data, HTTPException):
                    errors[market] = data
                    continue
                if isinstance(data, BaseException):
                    raise data
                try:
                    levels, plan = entitlement(data, market)
                except HTTPException as exc:
                    errors[market] = exc
                    continue
                if levels:
                    markets[market] = {"levels": levels, "plan": plan}
            self.errors = errors
            if get_lse_api_key() != key or market_account.linked(key) != routed:
                raise HTTPException(409, "Your LSE account changed.")
            self.cached_access = (identity, time.monotonic() + 20, markets)
            return markets

    async def authorize(self, market, level=1):
        primary = require_key()
        markets = await self.access(primary)
        if market in self.errors:
            raise self.errors[market]
        if level not in markets.get(market, {}).get("levels", []):
            raise HTTPException(403, "This market or depth level is outside your connected data access.")
        return market_account.credential(market, primary)

    async def authorize_book(self, market):
        """The credential for a market's order book through time: any book level (2 or 3) on the connection."""
        primary = require_key()
        levels = (await self.access(primary)).get(market, {}).get("levels", [])
        if 2 not in levels and 3 not in levels:
            raise HTTPException(403, f"The depth map needs a {NAMES[market]} order book level on your connected data access.")
        return market_account.credential(market, primary)

    async def symbols(self, market, key, query, offset, view="all"):
        if market == "cme" and view == "leaders":
            snapshot = await self.leaders.snapshot()
            rows = search_leaders(snapshot["items"], query) if query else snapshot["items"]
            end = offset + PAGE
            return {"items": rows[offset:end], "next": end if end < len(rows) else None,
                    "session": snapshot["session"], "revision": snapshot["revision"]}
        if market == "cme" and view == "search" and query and offset == 0:
            snapshot, catalogue = await asyncio.gather(self.leaders.snapshot(), self.catalogue(market, key, query, offset),
                                                       return_exceptions=True)
            matches = search_leaders(snapshot["items"], query) if isinstance(snapshot, dict) else []
            if isinstance(catalogue, BaseException):
                if not matches or not isinstance(catalogue, HTTPException) or catalogue.status_code < 500:
                    raise catalogue
                return {"items": matches[:PAGE], "next": None}
            items = {r["symbol"]: r for r in matches}
            for item in catalogue["items"]:
                items.setdefault(item["symbol"], item)
            return {"items": list(items.values()), "next": catalogue["next"]}
        return await self.catalogue(market, key, query, offset)

    async def catalogue(self, market, key, query, offset):
        if key:
            return await self.read_page(market, key, query, offset)
        page = (market, query, offset)
        cached = self.public_pages.get(page)
        if cached and cached[0] > time.monotonic():
            self.public_pages.move_to_end(page)
            return cached[1]
        task = self.public_reads.get(page)
        if task is None:
            if len(self.public_reads) >= 12:
                raise HTTPException(429, "Several symbol searches are already running. Try again shortly.")
            task = asyncio.create_task(self.fetch_public_page(page))
            self.public_reads[page] = task
            # A window can close during a shared request. Observe its outcome even if all waiters left.
            task.add_done_callback(lambda done: None if done.cancelled() else done.exception())
        return await asyncio.shield(task)

    async def fetch_public_page(self, page):
        market, query, offset = page
        try:
            result = await self.read_page(market, None, query, offset)
            self.public_pages[page] = (time.monotonic() + PUBLIC_PAGE_TTL, result)
            self.public_pages.move_to_end(page)
            if len(self.public_pages) > PUBLIC_PAGE_LIMIT:
                self.public_pages.popitem(last=False)
            return result
        finally:
            self.public_reads.pop(page, None)

    async def read_page(self, market, key, query, offset):
        data = await read_json(CATALOGUE + "/pairs" if key else PUBLIC_PAIRS, key, {
            "market": market, "q": query, "offset": offset, "limit": PAGE, "sort": "popular"})
        pairs = data.get("pairs")
        if not isinstance(pairs, list):
            raise HTTPException(502, "LSE returned an unreadable instrument list.")
        rows = {}
        for pair in pairs:
            if not isinstance(pair, dict) or pair.get("active") is False:
                continue
            symbol = pair.get("symbol")
            if isinstance(symbol, str) and symbol:
                item = {"symbol": symbol, "name": pair.get("name") or ""}
                if market == "nasdaq":
                    item["photo"] = catalogue_photos(pair)
                rows.setdefault(symbol, item)
        end = offset + len(pairs)
        return {"items": list(rows.values()), "next": end if pairs and end < int(data.get("total", end)) else None}

    async def prices(self, primary, groups):
        revision = market_account.revision
        identity = (primary, revision)
        def current():
            return primary == get_lse_api_key() and revision == market_account.revision

        try:
            markets = await self.access(primary) if primary else {}
        except HTTPException as exc:
            if exc.status_code not in (401, 403, 429, 502):
                raise
            state = "locked" if exc.status_code in (401, 403) else "limit" if exc.status_code == 429 else "retry"
            return [{"symbol": full, "quote_state": state} for names in groups.values() for full in names.values()]

        async def read(market, names):
            if market in self.errors:
                status = self.errors[market].status_code
                state = "locked" if status in (401, 403) else "limit" if status == 429 else "retry"
                return [{"symbol": full, "quote_state": state} for full in names.values()]
            if 1 not in markets.get(market, {}).get("levels", []):
                return [{"symbol": full, "quote_state": "locked"} for full in names.values()]
            return await self.quote_board.read(market, market_account.credential(market, primary), names, identity)

        if not current():
            raise HTTPException(409, "Your LSE account changed.")
        batches = await asyncio.gather(*(read(market, names) for market, names in groups.items()))
        if not current():
            raise HTTPException(409, "Your LSE account changed.")
        return [row for batch in batches for row in batch]

    async def packets(self, market, key, symbol, level):
        revision = market_account.revision
        primary = get_lse_api_key()
        if market_account.credential(market, primary) != key:
            return

        def current():
            return revision == market_account.revision

        def error(message, retry=False):
            return json.dumps({"type": "terminal_error", "message": message, "retry": retry}) + "\n"
        try:
            async with socket(market, key) as feed:
                await feed.send(json.dumps({"op": "subscribe", "symbols": [symbol], "level": level, "encoding": "json"}))
                while current():
                    try:
                        frame = await asyncio.wait_for(feed.recv(), 5)
                    except asyncio.TimeoutError:
                        yield "\n"
                        continue
                    if not current():
                        break
                    if not isinstance(frame, str):
                        yield error("The exchange returned an unsupported book format.")
                        return
                    yield frame.replace("\n", " ") + "\n"
                yield error("Your LSE account changed.")
        except (ConnectionClosed, InvalidHandshake, OSError, TimeoutError) as exc:
            if not current():
                yield error("The exchange connection changed.")
            else:
                yield error(*stream_error(exc))


def register(app, guard, json_object):
    feeds = ExchangeFeeds()

    @app.get("/api/depth/access")
    async def access(request: Request):
        guard(request, False)
        key = get_lse_api_key()
        markets = await feeds.access(key) if key else {}
        errors = {m: {"status": error.status_code, "message": error.detail} for m, error in feeds.errors.items()} if key else {}
        return {"markets": markets, "errors": errors} if errors else {"markets": markets}

    @app.get("/api/depth/counts")
    async def counts(request: Request):
        guard(request, False)
        return await feeds.counts(get_lse_api_key())

    @app.get("/api/market-account/feeds")
    async def settings(request: Request):
        guard(request, False)
        primary = get_lse_api_key()
        rights = await feeds.access(primary) if primary else {}
        linked = market_account.linked(primary)
        return {market: {"source": "exchange" if market in linked else "account" if primary else "none",
                         **rights.get(market, {"levels": [], "plan": ""}),
                         "error": feeds.errors[market].detail if primary and market in feeds.errors else None}
                for market in HOST}

    @app.post("/api/depth/{market}/verify")
    async def verify(market: Market, request: Request):
        guard(request)
        body = await json_object(request, 1024)
        primary = require_key()
        key = market_account.credential(market, primary)
        revision = market_account.revision
        levels, plan = entitlement(await read_json(CATALOGUE + "/usage", key), market)
        if not levels:
            raise HTTPException(403, "This key does not include this exchange.")
        level = body.get("level", max(levels))
        if type(level) is not int or level not in levels:
            raise HTTPException(403, "This key does not include the selected depth level.")
        symbol = body.get("symbol")
        if symbol is None:
            if market == "nasdaq":
                symbol = "AAPL"
            else:
                rows = (await feeds.leaders.snapshot())["items"]
                symbol = next((row["symbol"] for row in rows if row["root"] == "ES"), rows[0]["symbol"])
        if not isinstance(symbol, str) or not 1 <= len(symbol) <= 128 or not symbol.isprintable():
            raise HTTPException(400, "Choose a listed exchange symbol.")
        try:
            result = await feed_check.observe(socket, market, key, symbol, level)
        except (ConnectionClosed, InvalidHandshake, OSError, ValueError) as exc:
            result = {"symbol": symbol, "level": level, "state": "unavailable", "subscribed": False,
                      "message": stream_error(exc)[0]}
        if get_lse_api_key() != primary or revision != market_account.revision:
            raise HTTPException(409, "Your connection changed during verification.")
        return {"market": market, "levels": levels, "plan": plan, **result}

    @app.get("/api/depth/{market}/symbols")
    async def symbols(market: Market, request: Request, q: str = Query("", max_length=128), offset: int = Query(0, ge=0),
                      view: Literal["all", "leaders", "search"] = "all"):
        guard(request, False)
        key = get_lse_api_key()
        rows = await feeds.symbols(market, market_account.credential(market, key) if key else None, q.strip(), offset, view)
        if get_lse_api_key() != key:
            raise HTTPException(409, "Your LSE account changed.")
        return rows

    @app.get("/api/depth/{market}/stream")
    async def stream(market: Market, request: Request, symbol: str = Query(..., min_length=1, max_length=128),
                     level: int = Query(2, ge=1, le=3)):
        guard(request, False)
        key = await feeds.authorize(market, level)
        return StreamingResponse(feeds.packets(market, key, symbol, level),
                                 media_type="application/x-ndjson", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    @app.get("/api/depth/{market}/map")
    async def depth_map(market: Market, request: Request, symbol: str = Query(..., min_length=1, max_length=32),
                        res: int = Query(10), start: int | None = Query(None, alias="from", ge=0),
                        end: int | None = Query(None, alias="to", ge=0)):
        guard(request, False)
        if not MAP_SYMBOLS[market].fullmatch(symbol) or symbol != symbol.strip():
            raise HTTPException(422, "Name one listed instrument.")
        if res not in MAP_RESOLUTIONS:
            raise HTTPException(400, "The depth map is kept at 1, 10 and 60 seconds.")
        primary = get_lse_api_key()
        key = await feeds.authorize_book(market)
        params = {"symbol": symbol.upper(), "res": res}
        if start is not None:
            params["from"] = start
        if end is not None:
            params["to"] = end
        body = await (read_depth_map(key, params) if market == "nasdaq" else read_depth_map(key, params, market))
        if get_lse_api_key() != primary:
            raise HTTPException(409, "Your LSE account changed.")
        return Response(body, media_type="application/vnd.lse.depthmap", headers={"Cache-Control": "no-store"})

    return feeds
