"""Historical outcome prices and public taker trades from Polymarket."""
import base64
from contextlib import closing
import csv
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile

import httpx

from .lse_import import ImportProblem, UTC, _bound, _commit, _iso

GAMMA = "https://gamma-api.polymarket.com"
DATA = "https://data-api.polymarket.com"
DATASET = "prediction_markets"
PRODUCTS = ("prices", "trades")
TIMEFRAMES = {"auto": None, "1m": 60, "5m": 300, "30m": 1800, "3h": 10800, "12h": 43200}
FINE_DAYS = {"1m": 7, "5m": 60, "30m": 90}
STATUSES = ("all", "open", "closed", "resolved")
PRICE_FIELDS = ("time", "price", "resolution_seconds")
TRADE_FIELDS = ("time", "price", "size", "side", "transaction_hash")
HEX_ID = re.compile(r"0x[0-9a-fA-F]{64}")
MARKET_ID = re.compile(r"[1-9][0-9]{0,23}")
TOKEN_ID = re.compile(r"[1-9][0-9]{0,77}")
SLUG = re.compile(r"[a-zA-Z0-9_-]{1,250}")
DATE = re.compile(r"\d{4}-\d\d-\d\d")
INSTANT = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ")
EARLIEST = datetime(2022, 11, 18, tzinfo=UTC)
MAX_RESPONSE_BYTES = 12_000_000
MAX_PRICE_PAGES = 500
MAX_TRADE_PAGES = 100
PAGE_ROWS = 1000


class Polymarket:
    def __init__(self, transport=None):
        self.http = httpx.Client(transport=transport, timeout=12, follow_redirects=False,
                                 headers={"Accept": "application/json", "User-Agent": "LSE-Terminal/1.0"})

    def close(self):
        self.http.close()

    def get(self, origin, route, **params):
        try:
            with self.http.stream("GET", origin + route, params=params) as response:
                status = response.status_code
                if status == 404:
                    raise ImportProblem("Polymarket did not find this market or outcome.", 404)
                if status == 429:
                    raise ImportProblem("Polymarket is limiting public requests. Wait a moment and retry.", 429)
                if status in (401, 403, 451):
                    raise ImportProblem("Polymarket refused this public data request for your connection.", status)
                if status != 200:
                    raise ImportProblem("Polymarket could not complete this public data request.", 502)
                body = bytearray()
                for data in response.iter_bytes():
                    body.extend(data)
                    if len(body) > MAX_RESPONSE_BYTES:
                        raise ImportProblem("Polymarket returned an oversized response. Narrow your selection.", 413)
                return json.loads(body, parse_float=Decimal)
        except (httpx.RequestError, ValueError, UnicodeError):
            raise ImportProblem("Could not read the response from Polymarket. Try again.", 502) from None


def _dataset(dataset):
    if dataset and dataset != DATASET:
        raise ImportProblem("Choose the Polymarket prediction markets dataset.", 422)


def overview(client, dataset=""):
    _dataset(dataset)
    return {"meta": {
        "datasets": [DATASET], "markets": [{"id": DATASET, "name": "Prediction markets"}],
        "timeframes": list(TIMEFRAMES), "search_statuses": list(STATUSES),
        "entitlement_note": "Public Polymarket data. No API key is required.",
        "history": {product: {"earliest": EARLIEST.date().isoformat()} for product in PRODUCTS},
    }, "products": list(PRODUCTS), "reference": [], "usage": None}


def _list(value):
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return []
    return value if isinstance(value, list) else []


def _status(market):
    statuses = _list(market.get("umaResolutionStatuses"))
    if (market.get("closed") is True and
            (market.get("umaResolutionStatus") == "resolved" or "resolved" in statuses)):
        return "resolved"
    return "closed" if market.get("closed") is True else "open"


def _outcomes(market):
    if not isinstance(market, dict):
        return []
    market_id = str(market.get("id", ""))
    condition = market.get("conditionId")
    name = market.get("question")
    tokens, outcomes = _list(market.get("clobTokenIds")), _list(market.get("outcomes"))
    if (not MARKET_ID.fullmatch(market_id) or not isinstance(condition, str) or not HEX_ID.fullmatch(condition)
            or not isinstance(name, str) or not name or not 1 <= len(tokens) == len(outcomes) <= 100):
        return []
    if any(not isinstance(t, str) or not TOKEN_ID.fullmatch(t) for t in tokens) or len(set(tokens)) != len(tokens):
        return []
    if any(not isinstance(o, str) or not o.strip() for o in outcomes):
        return []
    slug, state = market.get("slug"), _status(market)
    events = market.get("events")
    event = events[0].get("slug") if isinstance(events, list) and events and isinstance(events[0], dict) else None
    slug = event or slug
    url = f"https://polymarket.com/event/{slug}" if isinstance(slug, str) and SLUG.fullmatch(slug) else None
    return [{
        "symbol": f"{market_id}:{token}", "name": f"{name[:300]} · {outcome[:100]}",
        "question": name[:300], "outcome": outcome[:100], "token_id": token,
        "market_id": market_id, "condition_id": condition.lower(), "status": state,
        "closed": state != "open", "resolved": state == "resolved", "url": url,
        "start": market.get("startDate"), "end": market.get("endDate"),
    } for token, outcome in zip(tokens, outcomes)]


def _pack(state):
    return base64.urlsafe_b64encode(json.dumps(state, separators=(",", ":")).encode()).decode().rstrip("=")


def _unpack(cursor):
    try:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,4000}", cursor):
            raise ValueError
        page, offset, token, closed = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
        if (type(page) is not int or not 1 <= page <= 10_000 or type(offset) is not int
                or not 0 <= offset <= 10_000 or not isinstance(token, str) or len(token) > 2000 or type(closed) is not bool):
            raise ValueError
        return page, offset, token, closed
    except (TypeError, ValueError, UnicodeError):
        raise ImportProblem("Polymarket’s search page is invalid. Start a new search.", 400) from None


def catalogue(client, dataset, query, cursor, limit, status="all"):
    _dataset(dataset)
    if status not in STATUSES or not 1 <= limit <= 100 or len(query) > 128:
        raise ImportProblem("Choose a valid Polymarket search and page size.", 400)
    page, offset, token, closed = _unpack(cursor) if cursor else (1, 0, "", status in ("closed", "resolved"))
    query = query.strip()
    result = []
    seen = set()
    # Re-read a vendor page if its nested outcomes span multiple app pages.
    for _ in range(4):
        if query:
            params = {"q": query, "limit_per_type": 10, "page": page, "keep_closed_markets": 25,
                      "search_profiles": "false", "search_tags": "false"}
            if status != "all":
                params["events_status"] = "active" if status == "open" else "closed"
            payload = client.get(GAMMA, "/public-search", **params)
            if not isinstance(payload, dict):
                raise ImportProblem("Polymarket returned unreadable search results.", 502)
            events = payload.get("events") or []
            paging = payload.get("pagination") or {}
            if not isinstance(events, list) or not isinstance(paging, dict) or len(events) > 25:
                raise ImportProblem("Polymarket returned unreadable search results.", 502)
            markets = [{**market, "events": [{"slug": event.get("slug")}]} for event in events
                       if isinstance(event, dict) for market in _list(event.get("markets"))
                       if isinstance(market, dict)]
            next_state = (page + 1, 0, "", closed) if paging.get("hasMore") is True and page < 10_000 else None
        else:
            params = {"limit": 30, "closed": "true" if closed else "false"}
            if token:
                params["after_cursor"] = token
            payload = client.get(GAMMA, "/markets/keyset", **params)
            if not isinstance(payload, dict) or not isinstance(payload.get("markets"), list):
                raise ImportProblem("Polymarket returned an unreadable market catalogue.", 502)
            markets = payload["markets"]
            next_token = payload.get("next_cursor")
            if next_token and (not isinstance(next_token, str) or len(next_token) > 2000 or next_token == token):
                raise ImportProblem("Polymarket’s market catalogue could not advance.", 502)
            next_state = ((1, 0, next_token, closed) if next_token else
                          (1, 0, "", True) if status == "all" and not closed else None)
        rows = [row for market in markets for row in _outcomes(market)
                if status == "all" or row["status"] == status or (status == "closed" and row["closed"])]
        if len(rows) > 10_000:
            raise ImportProblem("Polymarket returned too many outcomes. Use a narrower search.", 413)
        for index in range(offset, len(rows)):
            row = rows[index]
            if row["symbol"] in seen:
                continue
            seen.add(row["symbol"])
            result.append(row)
            if len(result) == limit:
                state = (page, index + 1, token, closed) if index + 1 < len(rows) else next_state
                return {"rows": result, "next": _pack(state) if state else None, "pending": False, "detail": ""}
        if not next_state:
            return {"rows": result, "next": None, "pending": False, "detail": ""}
        page, offset, token, closed = next_state
    return {"rows": result, "next": _pack((page, offset, token, closed)), "pending": False, "detail": ""}


def prepare(client, body, userdata):
    _dataset(body.dataset)
    product = body.product
    if product not in PRODUCTS:
        raise ImportProblem("Choose Polymarket outcome prices or public trades.", 422)
    market_id, _, token = body.symbol.strip().partition(":")
    if not MARKET_ID.fullmatch(market_id) or not TOKEN_ID.fullmatch(token):
        raise ImportProblem("Select an outcome in the Polymarket catalogue.", 422)
    timeframe = body.timeframe or "auto"
    if product == "prices" and timeframe not in TIMEFRAMES:
        raise ImportProblem("Choose an offered Polymarket price resolution.", 422)
    values = [v.strip() for v in (body.start, body.end)]
    days = all(DATE.fullmatch(v) for v in values)
    if not days and not all(INSTANT.fullmatch(v) for v in values):
        raise ImportProblem("Choose inclusive UTC dates or use UTC timestamps with an exclusive end.", 422)
    start, end = _bound(values[0]), _bound(values[1], end=days)
    now = datetime.now(UTC)
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if not (EARLIEST <= start < end <= (today + timedelta(days=1) if days else now)):
        raise ImportProblem("Choose a Polymarket range from November 18, 2022 through today.", 422)
    if product == "prices" and timeframe in FINE_DAYS and start < now - timedelta(days=FINE_DAYS[timeframe]):
        raise ImportProblem("This price resolution has shorter guaranteed history. Choose Auto or a coarser resolution.", 422)
    if product == "trades" and start < today - timedelta(days=1094):
        raise ImportProblem("Polymarket’s public condition trade feed has approximately three years of history.", 422)
    market = client.get(GAMMA, f"/markets/{market_id}")
    selection = next((item for item in _outcomes(market) if item["token_id"] == token), None)
    if selection is None:
        raise ImportProblem("Polymarket did not confirm that outcome for this market.", 404)
    return {"dataset": DATASET, "symbol": f"POLY_{market_id}_{token}", "name": selection["name"], "kind": "archive",
            "source": "polymarket-import", "product": product, "timeframe": timeframe if product == "prices" else None,
            "folder": body.folder.strip().strip("/") or "Polymarket", "start": start, "end": end,
            "outcome": selection,
            "columns": [*(PRICE_FIELDS if product == "prices" else TRADE_FIELDS),
                        "market_id", "condition_id", "token_id", "outcome"]}


def _page(response):
    if not isinstance(response, dict):
        raise ImportProblem("Polymarket returned an invalid history page.", 502)
    data, paging = response.get("data"), response.get("pagination")
    if (not isinstance(data, list) or len(data) > PAGE_ROWS or not isinstance(paging, dict)
            or type(paging.get("has_more")) is not bool or any(not isinstance(row, dict) for row in data)):
        raise ImportProblem("Polymarket returned an invalid history page.", 502)
    cursor = paging.get("next_cursor")
    if paging["has_more"]:
        if not data or not isinstance(cursor, str) or not 1 <= len(cursor) <= 4096:
            raise ImportProblem("Polymarket returned an incomplete history cursor.", 502)
        return data, cursor
    if cursor:
        raise ImportProblem("Polymarket returned inconsistent history pagination.", 502)
    return data, None


def _decimal(value, *, price):
    try:
        if isinstance(value, bool):
            raise ValueError
        value = Decimal(str(value))
        if not value.is_finite() or value < 0 or (price and value > 1) or abs(value.as_tuple().exponent) > 40:
            raise ValueError
    except (ValueError, InvalidOperation):
        raise ImportProblem("Polymarket returned an invalid price or size.", 502) from None
    return format(value, "f")


def _seconds(row):
    value = row.get("timestamp")
    if type(value) is not int or not 0 <= value <= 253402300799:
        raise ImportProblem("Polymarket returned an invalid historical timestamp.", 502)
    return value


def _prices(client, spec):
    start, end = int(spec["start"].timestamp()), int(spec["end"].timestamp())
    width = TIMEFRAMES[spec["timeframe"]]
    pages = 0
    for first in range(start, end, 14 * 86400):
        last = min(first + 14 * 86400, end)
        filters = {"token_id": spec["outcome"]["token_id"], "start": first, "end": last, "limit": PAGE_ROWS}
        if width:
            filters["bucket_seconds"] = width
        seen = set()
        floor = first
        while True:
            pages += 1
            if pages > MAX_PRICE_PAGES:
                raise ImportProblem("The price history exceeds the public page limit. Choose shorter dates.", 413)
            rows, token = _page(client.get(DATA, "/v2/prices-history", **filters))
            for row in rows:
                stamp, resolution = _seconds(row), row.get("resolution_seconds")
                if (type(resolution) is not int or not 0 <= resolution <= 86400 or stamp > last
                        or stamp < floor or (width and resolution not in (0, width))):
                    raise ImportProblem("Polymarket returned out-of-range or unordered price history.", 502)
                floor = stamp
                if stamp < last:
                    yield stamp, (_decimal(row.get("price"), price=True), resolution)
            if not token:
                break
            if token in seen:
                raise ImportProblem("Polymarket price history repeated a cursor.", 502)
            seen.add(token)
            filters["cursor"] = token


def _trades(client, spec):
    start, end = int(spec["start"].timestamp()), int(spec["end"].timestamp())
    condition, outcome = spec["outcome"]["condition_id"], spec["outcome"]["token_id"]
    filters = {"condition": condition, "limit": PAGE_ROWS, "taker_only": "true"}
    ceiling = 253402300799
    seen = set()
    for _ in range(MAX_TRADE_PAGES):
        rows, cursor = _page(client.get(DATA, "/v2/trades", **filters))
        earlier = False
        for row in rows:
            stamp = _seconds(row)
            if str(row.get("condition_id")).lower() != condition or stamp > ceiling:
                raise ImportProblem("Polymarket returned unordered trades or another condition.", 502)
            ceiling = stamp
            if stamp < start:
                earlier = True
            if start <= stamp < end and row.get("token_id") == outcome:
                side, transaction = row.get("side"), row.get("transaction_hash")
                if side not in ("BUY", "SELL") or not isinstance(transaction, str) or not HEX_ID.fullmatch(transaction):
                    raise ImportProblem("Polymarket returned an incomplete public trade.", 502)
                yield stamp, (_decimal(row.get("price"), price=True), _decimal(row.get("size"), price=False),
                              side, transaction)
        if earlier or not cursor:
            return
        if cursor in seen:
            raise ImportProblem("Polymarket public trades repeated a cursor.", 502)
        seen.add(cursor)
        filters["cursor"] = cursor
    raise ImportProblem("The public trade feed did not reach your start date within its page limit. "
                        "Try a more recent start date or import outcome prices.", 413)


def download(client, spec, userdata, job):
    directory = userdata.data_dir()
    directory.mkdir(parents=True, exist_ok=True)
    outcome = spec["outcome"]
    identities = [outcome[key] for key in ("market_id", "condition_id", "token_id", "outcome")]
    trades = spec["product"] == "trades"
    stream = _trades(client, spec) if trades else _prices(client, spec)
    count = 0
    first = last = None
    with tempfile.TemporaryDirectory(prefix=".lse-polymarket-", dir=directory) as working, closing(stream):
        stage = Path(working) / "archive.csv"
        with stage.open("w", encoding="utf-8", newline="") as output, closing(sqlite3.connect(
                str(Path(working) / "order.sqlite") if trades else ":memory:")) as order:
            writer = csv.writer(output)
            writer.writerow(spec["columns"])
            if trades:
                order.execute("CREATE TABLE trades (stamp INTEGER, ordinal INTEGER, fields TEXT, PRIMARY KEY(stamp, ordinal))")
            for stamp, values in stream:
                count += 1
                first = stamp if first is None else min(first, stamp)
                last = stamp if last is None else max(last, stamp)
                if trades:
                    order.execute("INSERT INTO trades VALUES (?, ?, ?)", (stamp, -count, json.dumps(values)))
                else:
                    writer.writerow([_iso(datetime.fromtimestamp(stamp, UTC)), *values, *identities])
                if count == 1 or count % PAGE_ROWS == 0:
                    job.update(rows=count, detail=f"Downloaded {count:,} Polymarket records")
            if not count:
                raise ImportProblem("No Polymarket records were returned for this outcome and date range.", 404)
            if trades:
                for stamp, values in order.execute("SELECT stamp, fields FROM trades ORDER BY stamp, ordinal"):
                    writer.writerow([_iso(datetime.fromtimestamp(stamp, UTC)), *json.loads(values), *identities])
            output.flush()
            os.fsync(output.fileno())
        job.update(status="importing", detail="Saving Polymarket history to your library")
        entry, size = _commit(stage, spec, userdata, count,
                              datetime.fromtimestamp(first, UTC), datetime.fromtimestamp(last, UTC))
        job.update(status="done", entry=entry, file_bytes=size, detail=f"Imported {count:,} Polymarket records")
