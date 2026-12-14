"""Catalogue and verified CSV imports from the customer-facing LSE Data 3 API."""
from __future__ import annotations

import csv
import errno
from datetime import date, datetime
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import time

import httpx

from . import market_account
from .exchange_depth import CATALOGUE
from .exchange_import import ARCHIVE_ORIGINS, _earliest, _timestamp
from .import_identity import catalogue_query, catalogue_rows
from .lse_import import ImportProblem, UTC, _bound, _commit, _row

TIMEFRAMES = ("1s", "5s", "15s", "30s", "1m", "3m", "5m", "15m", "30m", "1h", "4h", "1d", "1w", "1mo")
PRODUCTS = {
    "candles": "Candles", "tick": "Tick", "trades": "Trades", "quotes": "Quotes",
    "orders": "Orders (Level 3)", "book": "Order book (Level 2)", "greeks": "Options Greeks",
}
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
UTC_TIME = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?Z")
INVALID = "LSE returned an unreadable archive response. Try again."
FREE_HISTORY_YEARS = 10
PLANS_URL = "https://londonstrategicedge.com/pricing"
FREE_PLANS = frozenset(("free", "global:free", "registered"))
GLOBAL_PLANS = FREE_PLANS | {
    "standard", "standardplus", "ultimate", "global:standard", "global:standardplus", "global:ultimate",
    "global_equity_stream", "internal", "dedicated", "enterprise", "global:enterprisecc",
}


TOO_WIDE = re.compile(r"This export would read (\d{1,3}(?:,\d{3}){0,5}) rows; your plan allows at most "
                      r"(\d{1,3}(?:,\d{3}){0,5}) rows an export\. Choose shorter dates\.")


class GlobalProblem(ImportProblem):
    def __init__(self, message, status, code="", detail=None):
        super().__init__(message, status)
        self.code = code
        self.detail = detail


def _error(status, body):
    code = body.get("code")
    code = code if isinstance(code, str) and re.fullmatch(r"[a-z0-9-]{1,64}", code) else ""
    earliest = body.get("earliest")
    if code == "history-limit" and isinstance(earliest, str) and DATE.fullmatch(earliest):
        raise history_problem(earliest)
    messages = {
        400: "LSE rejected this product, instrument or date range.",
        401: "LSE did not recognise this API key. Check Connections.",
        403: "This LSE key does not include the selected history. Check Usage or Plans.",
        404: "No LSE history is available for this selection.",
        409: "LSE could not complete this export. Try again.",
        413: "This selection exceeds the LSE export limit. Choose shorter dates.",
        429: "The LSE request or download allowance was reached. Check Usage and try again later.",
        503: "The LSE archive is busy. Try again shortly.",
    }
    wide = TOO_WIDE.fullmatch(body.get("message")) if status == 413 and isinstance(body.get("message"), str) else None
    if wide:
        # The archive counts what a selection reads and says the plan's limit: with the two figures a person, or
        # an agent downloading for them, can choose dates that fit. Only the figures are taken from its words.
        raise GlobalProblem(f"This selection would read {wide[1]} rows and your LSE plan allows {wide[2]} rows in one "
                            "download. Choose shorter dates.", 413, code, {"code": code} if code else None)
    if status in messages:
        detail = {"code": code} if code else {}
        retry_after = body.get("retry_after")
        if type(retry_after) is int and retry_after >= 0:
            detail["retry_after"] = retry_after
        raise GlobalProblem(messages[status], status, code, detail or None)
    raise GlobalProblem("The LSE archive is temporarily unavailable. Try again.", 502)


class GlobalClient:
    def __init__(self, key, *, transport=None, base_url=CATALOGUE, check_current=None):
        if not key:
            raise GlobalProblem("Enter your LSE API key to import Global Markets history.", 409, "key_missing")
        if base_url.rstrip("/") not in ARCHIVE_ORIGINS:
            raise ValueError("Use the configured LSE Data 3 origin.")
        self.http = httpx.Client(base_url=base_url.rstrip("/") + "/", transport=transport,
                                 headers={"X-API-Key": key, "Accept-Encoding": "identity"},
                                 timeout=httpx.Timeout(150, connect=8), trust_env=False, follow_redirects=False)
        self.check_current = check_current
        self.interval = self.next_call = 0

    def close(self):
        self.http.close()

    def current(self):
        if self.check_current is not None and not self.check_current():
            raise GlobalProblem("Your LSE connection changed. Start the import again.", 409)

    def pace(self):
        self.current()
        delay = self.next_call - time.monotonic()
        if delay > 0:
            time.sleep(delay)
            self.current()
        self.next_call = time.monotonic() + self.interval

    def get(self, path, **params):
        self.pace()
        try:
            response = self.http.get(path, params=params)
        except httpx.HTTPError:
            raise GlobalProblem("The LSE archive could not be reached. Try again.", 502) from None
        try:
            body = response.json()
        except ValueError:
            body = None
        if response.status_code != 200:
            _error(response.status_code, body if isinstance(body, dict) else {})
        if not isinstance(body, dict):
            raise GlobalProblem(INVALID, 502)
        return body

    def usage(self):
        usage = self.get("usage")
        plan = usage.get("plan")
        if usage.get("product") != "global" or not isinstance(plan, str) or plan.casefold() not in GLOBAL_PLANS:
            raise GlobalProblem("LSE did not confirm a Global Markets plan for this key. Check Connections.", 403,
                                "plan-unconfirmed")
        rpm = usage.get("calls_per_minute")
        if type(rpm) is not int or rpm < -1 or not isinstance(usage.get("markets"), list):
            raise GlobalProblem("LSE did not report this key's archive limits. Try again.", 502)
        if rpm == 0 or usage.get("withheld"):
            raise GlobalProblem("This LSE key cannot download history. Check Connections and Usage.", 403)
        self.interval = 60 / rpm if rpm > 0 else 0
        self.next_call = time.monotonic() + self.interval
        return usage


def free_earliest(usage, today=None):
    plan = str(usage.get("plan") or "").casefold()
    if plan in FREE_PLANS and usage.get("product") == "global":
        return _earliest(today or datetime.now(UTC).date(), FREE_HISTORY_YEARS * 12)
    return None


def history_problem(earliest, *, free=False):
    reason = (f"Your Free LSE plan includes the last {FREE_HISTORY_YEARS} years" if free
              else "The selected product has a plan history limit")
    return GlobalProblem(f"{reason}. The first eligible date is {earliest} UTC. "
                         f"To download older history, upgrade your plan at {PLANS_URL}", 403, "history-limit",
                         {"earliest": earliest, "code": "history-limit"})


def _records(body, key):
    rows = body.get(key)
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise GlobalProblem(INVALID, 502)
    return rows


def _market_products(market, usage, earliest, candle_timeframes):
    capabilities = market.get("capabilities") or {}
    dataset = market["folder"]
    levels = (usage.get("levels") or {}).get(dataset, [])
    history = (usage.get("history") or {}).get(dataset) or (usage.get("history") or {}).get("*") or {}
    result = []
    for product, name in PRODUCTS.items():
        level = {"book": "L2", "orders": "L3"}.get(product, "L1")
        if capabilities.get(product) is not True or (level != "L1" and level not in levels):
            continue
        # On markets with an explicit trade product, Tick already names those same records.
        if product == "tick" and capabilities.get("trades") is True:
            continue
        months = history.get(level.lower())
        if product in {"tick", "trades", "quotes", "orders", "book"}:
            tick_months = history.get("tick")
            if type(tick_months) is int and tick_months >= 0:
                months = tick_months if type(months) is not int or months < 0 else min(months, tick_months)
        if months == 0:
            continue
        start = max(earliest or "", _earliest(datetime.now(UTC).date(), months) or "") or None
        frames = list(candle_timeframes if product == "candles" else TIMEFRAMES[4:] if product == "greeks" else ("tick",))
        result.append({"id": product, "name": name, "timeframes": frames, "earliest": start})
    return result


def inventory(client, *, notices=None, dataset_kind=None):
    from lse_terminal.providers.userdata import _TF_SECONDS

    usage = client.usage()
    earliest = free_earliest(usage)
    candle_timeframes = [frame for frame in TIMEFRAMES if frame in _TF_SECONDS]
    def section(path, field, label):
        if dataset_kind == "reference" and path == "markets" or dataset_kind == "market" and path == "reference":
            return []
        try:
            return _records(client.get(path), field)
        except GlobalProblem as exc:
            if notices is None or exc.status not in (403, 404, 429, 502, 503):
                raise
            notices.append(f"{label}: {exc.message}")
            return []

    markets = []
    for row in section("markets", "markets", "Market history"):
        dataset = row.get("folder")
        if (not isinstance(dataset, str) or dataset not in usage["markets"]
                or row.get("allowed") is not True or row.get("enabled") is False
                or dataset in market_account.VENUES
                or row.get("required_plan") and row.get("product") != "global"):
            continue  # Separately sold exchanges have their own import routes.
        products = _market_products(row, usage, earliest, candle_timeframes)
        if products:
            markets.append({"dataset": dataset, "name": row.get("label") or row.get("name") or dataset,
                            "products": products, "pairs": row.get("pairs"), "underlyings": row.get("underlyings")})
    reference = []
    for row in section("reference", "datasets", "Reference history"):
        if not isinstance(row.get("dataset"), str) or not isinstance(row.get("time_column"), str):
            continue
        if row.get("rows") == 0 or row["dataset"] == "cme_statistics":
            continue
        reference.append({**{key: row.get(key) for key in ("dataset", "name", "category", "rows", "series",
                                                          "first", "last", "as_of", "columns", "time_column")},
                          "earliest": earliest})
    return {"markets": markets, "reference": reference, "earliest": earliest,
            "usage": {key: usage[key] for key in ("plan", "product", "rows", "weekly", "calls_per_minute",
                                                 "levels", "history", "rate_mbit", "connections") if key in usage}}


def instruments(client, dataset, *, kind="market", query="", offset=0, limit=50, cursor=""):
    if not dataset or len(dataset) > 128 or len(query) > 128 or len(cursor) > 4096 or offset < 0 or not 1 <= limit <= 300:
        raise ImportProblem("Choose a dataset and a valid instrument search.")
    if kind == "reference":
        page = client.get("reference", dataset=dataset, q=query, offset=offset, limit=limit)
        rows = _records(page, "series")
    elif kind == "market":
        filters = {"market": dataset, "q": catalogue_query(dataset, query), "limit": limit}
        if cursor:
            filters["cursor"] = cursor
        else:
            filters["offset"] = offset
        page = client.get("pairs", **filters)
        rows = _records(page, "pairs")
    else:
        raise ImportProblem("Choose a market or reference collection.")
    total = page.get("total")
    if (total is not None and (type(total) is not int or total < 0)) or len(rows) > limit:
        raise GlobalProblem(INVALID, 502)
    next_cursor = page.get("next_cursor")
    if next_cursor is not None and not isinstance(next_cursor, str):
        raise GlobalProblem(INVALID, 502)
    following = offset + len(rows)
    projected = [{key: row[key] for key in ("symbol", "name", "country", "availability", "first", "last",
                                           "active", "photo") if key in row}
                 | ({"pair_id": str(row["pair_id"])} if row.get("pair_id") else {})
                 | {f"{bound}_tick": row[f"tick_{bound}"] for bound in ("first", "last") if row.get(f"tick_{bound}")}
                 for row in rows if isinstance(row.get("symbol"), str)]
    return {"rows": catalogue_rows(projected, dataset), "total": total, "next": following if not next_cursor and rows and total is not None and following < total else None,
            "next_cursor": next_cursor}


def _remaining(usage):
    rows, weekly = usage.get("rows") or {}, usage.get("weekly") or {}

    def cap(values, name, used=None):
        limit = values.get(name)
        if type(limit) is not int or limit < 0:
            return None
        consumed = values.get(used) if used else None
        return max(0, limit - (consumed if type(consumed) is int and consumed > 0 else 0))

    return cap(rows, "per_export"), cap(rows, "per_day", "used_today"), cap(weekly, "allowance_bytes", "used_bytes")


def _assert_limits(count, size, limits):
    per_export, day_remaining, week_remaining = limits
    if per_export is not None and count is not None and count > per_export:
        raise GlobalProblem(f"Your LSE plan allows {per_export:,} rows per export. Choose shorter dates.", 413)
    if (day_remaining is not None and (day_remaining == 0 or count is not None and count > day_remaining)
            or week_remaining is not None and (week_remaining == 0 or size is not None and size > week_remaining)):
        raise GlobalProblem("This selection exceeds your remaining LSE download allowance. Check Usage or choose shorter dates.", 429)


def prepare(client, body, userdata, *, dataset_kind=None):
    if dataset_kind not in (None, "market", "reference"):
        raise ImportProblem("Choose a market or reference collection.")
    info = inventory(client, dataset_kind=dataset_kind)
    dataset, symbol = body.dataset.strip(), body.symbol.strip()
    reference = (next((row for row in info["reference"] if row["dataset"] == dataset), None)
                 if dataset_kind != "market" else None)
    market = (next((row for row in info["markets"] if row["dataset"] == dataset), None)
              if dataset_kind != "reference" else None)
    if not (reference or market):
        raise GlobalProblem("Choose a dataset available to this LSE key.", 403)
    if len(symbol) > 512 or (market and not symbol):
        raise ImportProblem("Choose one instrument or reference series.")
    product = (getattr(body, "product", "") or "candles").strip()
    timeframe = (getattr(body, "timeframe", "") or "1h").strip()
    start, end = (str(value or "").strip() for value in (body.start, body.end))
    limits = _remaining(info["usage"])
    _assert_limits(None, None, limits)
    earliest = info["earliest"]
    params = {"format": "csv"}
    if reference:
        product = "reference"
        if any(value and not DATE.fullmatch(value) for value in (start, end)):
            raise ImportProblem("Choose reference dates in YYYY-MM-DD format.")
        if earliest and not start:
            start = earliest
        params.update(dataset=dataset)
        if symbol:
            params["symbol"] = symbol
        prefix, timeframe = "reference/", None
    else:
        selected = next((row for row in market["products"] if row["id"] == product), None)
        if selected is None:
            raise GlobalProblem("This LSE key or market does not offer that archive product.", 403)
        earliest = selected["earliest"]
        if not (all(DATE.fullmatch(value) for value in (start, end))
                or all(UTC_TIME.fullmatch(value) for value in (start, end))):
            raise ImportProblem("Choose two trading dates or two UTC timestamps. The end timestamp is exclusive.")
        if product not in {"candles", "greeks"}:
            timeframe = "tick"
        if timeframe not in selected["timeframes"] or (product == "candles" and timeframe not in userdata._TF_SECONDS):
            raise ImportProblem("Choose a supported interval.")
        params.update(market=dataset, data="candles" if product == "tick" else product, timeframe=timeframe)
        pair_id = str(getattr(body, "pair_id", "") or "")
        if pair_id:
            if not re.fullmatch(r"[1-9][0-9]{0,19}", pair_id):
                raise ImportProblem("Choose a valid instrument from the LSE catalogue.")
            resolved = client.get("overview", market=dataset, pair_id=pair_id).get("history") or {}
            if str(resolved.get("pair_id")) != pair_id or resolved.get("symbol") != symbol:
                raise ImportProblem("The selected instrument changed. Choose it again from the LSE catalogue.")
            params["pair_id"] = pair_id
        else:
            params["symbol"] = symbol
        prefix = ""
    start_dt, end_dt = _bound(start), _bound(end)
    if earliest and (start and start[:10] < earliest or end and end[:10] < earliest):
        raise history_problem(earliest, free=earliest == info["earliest"])
    if end_dt and (end_dt > datetime.now(UTC) or start_dt and (
            start_dt > end_dt or start_dt == end_dt and len(end) > 10)):
        raise ImportProblem("Choose an end date on or after the start and no later than today.")
    params.update({name: value for name, value in (("from", start), ("to", end)) if value})
    estimate = client.get(prefix + "estimate", **params)
    denial = estimate.get("download")
    if isinstance(denial, dict) and type(denial.get("status")) is int and denial["status"] >= 400:
        _error(denial["status"], denial)
    count = estimate.get("rows")
    if count is not None and (type(count) is not int or count < 0):
        raise GlobalProblem(INVALID, 502)
    if type(count) is int and count == 0:
        raise GlobalProblem("No LSE history is available for this selection.", 404)
    # Estimate bytes are sometimes conservative or approximate. Enforce byte allowance against actual size.
    _assert_limits(count if type(count) is int and estimate.get("basis") in (None, "counted from the stored rows") else None,
                   None, limits)
    kind = "ohlcv" if product == "candles" else "archive"
    return {"dataset": dataset, "symbol": symbol or dataset, "name": symbol or (reference or {}).get("name") or dataset,
            "folder": body.folder.strip().strip("/"), "kind": kind,
            "source": "lse-import", "product": product, "timeframe": timeframe if kind == "ohlcv" else None,
            "start": start_dt.date() if start_dt and len(start) == 10 else start_dt,
            "end": end_dt.date() if end_dt and len(end) == 10 else end_dt,
            "params": params, "path": prefix + "export", "limits": limits, "reference": reference,
            "earliest": date.fromisoformat(earliest) if earliest else None}


def _stream(client, spec, target, job):
    """Save one export, proved whole by its length and SHA-256.

    X-Export-Rows is the number of rows LSE charged for the export, which is not the number of rows in the file:
    candles are charged the estimate's figure, and candles wider than a minute the one-minute bars they are built
    from. It is held against the plan's allowance and never against the file.
    """
    client.pace()
    try:
        with client.http.stream("GET", spec["path"], params=spec["params"]) as response:
            if response.status_code != 200:
                error = bytearray()
                for chunk in response.iter_bytes(chunk_size=8192):
                    error.extend(chunk)
                    if len(error) > 65536:
                        break
                try:
                    detail = json.loads(error)
                except ValueError:
                    detail = {}
                _error(response.status_code, detail if isinstance(detail, dict) else {})
            length = response.headers.get("content-length", "")
            rows = response.headers.get("x-export-rows", "")
            digest = response.headers.get("x-checksum-sha256", "")
            if (response.headers.get("content-type", "").split(";")[0].strip().lower() != "text/csv"
                    or not re.fullmatch(r"[0-9]{1,20}", length) or not re.fullmatch(r"[0-9]{1,20}", rows)
                    or not re.fullmatch(r"[0-9a-fA-F]{64}", digest)):
                raise GlobalProblem("LSE did not provide an independently verifiable CSV export.", 502)
            length, charged = int(length), int(rows)
            _assert_limits(charged, length, spec["limits"])
            checksum, total = hashlib.sha256(), 0
            for chunk in response.iter_raw(chunk_size=1024 * 1024):
                client.current()
                total += len(chunk)
                if total > length:
                    raise GlobalProblem("The LSE archive sent more bytes than expected.", 502)
                checksum.update(chunk)
                target.write(chunk)
                job.update(detail=f"Downloaded {total:,} of {length:,} bytes")
            if total != length or checksum.hexdigest() != digest.lower():
                raise GlobalProblem("The LSE CSV failed its completeness check. Nothing was saved.", 502)
    except httpx.HTTPError:
        raise GlobalProblem("The LSE download was interrupted. Nothing was saved.", 502) from None


def _csv_time(raw):
    if DATE.fullmatch(raw):
        return _bound(raw), raw
    dt, fraction = _timestamp(raw)
    return dt, dt.strftime("%Y-%m-%dT%H:%M:%S") + "." + fraction + "Z"


def _normalize(client, raw, target, spec):
    with raw.open(encoding="utf-8-sig", newline="") as source, target.open("w", encoding="utf-8", newline="") as output:
        reader, writer = csv.reader(source, strict=True), csv.writer(output)
        header = next(reader, [])
        reference = spec["reference"]
        clock = reference.get("time_column") if reference else "time"
        if (not header or len(header) > 512 or len(set(header)) != len(header) or clock not in header
                or (reference and header != reference.get("columns"))):
            raise GlobalProblem("The LSE CSV columns differ from the catalogue.", 502)
        candle_fields = ("open", "high", "low", "close", "volume")
        clock_index = header.index(clock)
        symbol_index = header.index("symbol") if spec.get("match_symbol") else None
        kind = spec["kind"]
        if kind == "ohlcv":
            if any(col not in header for col in candle_fields):
                raise GlobalProblem("The LSE CSV is missing candle columns.", 502)
            candle_indices = {name: header.index(name) for name in candle_fields}
            extra = [col for col in header if col != clock and col not in candle_indices]
            extra_indices = [header.index(col) for col in extra]
            columns = ["ts", *candle_fields, *extra]
        elif clock != "time":
            native_header = ["source_time" if column == "time" else column for column in header]
            if len(set(native_header)) != len(native_header):
                raise GlobalProblem("The LSE CSV has an ambiguous time column.", 502)
            columns = ["time", *native_header]
        else:
            columns = header
        calendar_datetime = (header.index("datetime")
                             if reference and spec["dataset"] == "economic_calendar" and "datetime" in header
                             else None)
        spec["columns"] = columns
        writer.writerow(columns)
        first = last = None
        count = 0
        for count, row in enumerate(reader, 1):
            if count % 4096 == 0:
                client.current()
            if len(row) != len(header):
                raise GlobalProblem("The LSE CSV contains an incomplete record. Nothing was saved.", 502)
            if symbol_index is not None and row[symbol_index] != spec["match_symbol"]:
                raise GlobalProblem("The LSE CSV includes a different contract from the one selected.", 502)
            raw_time = row[clock_index]
            dt, normalized = _csv_time(raw_time) if raw_time not in ("", "\\N") else (None, "")
            if reference:
                lower, upper = spec["start"], spec["end"]
                if ((lower or upper) and dt is None
                        or dt and (lower and dt.date() < lower or upper and dt.date() > upper)):
                    raise GlobalProblem("The LSE CSV includes a record outside the selected dates.", 502)
                if calendar_datetime is not None and row[calendar_datetime] not in ("", "\\N"):
                    dt, normalized = _csv_time(row[calendar_datetime])
            else:
                if dt is None:
                    raise GlobalProblem("The LSE CSV contains an undated market record.", 502)
                # Raw market timestamps describe actual events. Candle labels can precede
                # the selection because the provider groups the selected data into buckets.
                if kind == "archive":
                    lower, upper = spec["start"], spec["end"]
                    if isinstance(lower, datetime):
                        moment = datetime.fromisoformat(normalized.replace("Z", "+00:00"))
                        if moment.tzinfo is None or not lower <= moment < upper:
                            raise GlobalProblem("The LSE CSV includes events outside the selected times.", 502)
            if dt is not None:
                if spec["earliest"] and dt.date() < spec["earliest"]:
                    raise GlobalProblem("The LSE CSV includes records outside the plan's history.", 502)
                first = dt if first is None else min(first, dt)
                if kind == "ohlcv" and last is not None and dt <= last:
                    raise GlobalProblem("LSE returned repeated or unordered candle times.", 502)
                last = dt if last is None else max(last, dt)
            if kind == "ohlcv":
                try:
                    values = {field: float(row[index]) for field, index in candle_indices.items()}
                except ValueError:
                    raise GlobalProblem("The LSE CSV contains an invalid candle.", 502) from None
                if normalized.endswith("Z") and not normalized.endswith(".000000000Z"):
                    raise GlobalProblem("The LSE CSV contains a fractional candle time.", 502)
                _, values = _row({"symbol": spec["symbol"], "timestamp": dt.isoformat(), **values}, spec)
                row = [*values, *(row[index] for index in extra_indices)]
            elif clock == "time":
                row[clock_index] = normalized
            else:
                row = [normalized, *row]
            writer.writerow(row)
        if not count:
            raise GlobalProblem("No LSE history is available for this selection.", 404)
        output.flush()
        os.fsync(output.fileno())
    return count, first, last


def download(client, spec, userdata, job):
    directory = userdata.data_dir()
    directory.mkdir(parents=True, exist_ok=True)
    try:
        with tempfile.TemporaryDirectory(prefix=".lse-global-", dir=directory) as temporary:
            raw, stage = Path(temporary) / "archive.csv", Path(temporary) / "library.csv"
            with raw.open("wb") as target:
                _stream(client, spec, target, job)
            job.update(status="importing", detail="Checking the downloaded LSE records")
            count, first, last = _normalize(client, raw, stage, spec)
            with market_account.connection_lock:
                client.current()
                entry, size = _commit(stage, spec, userdata, count, first, last)
        job.update(status="done", rows=count, entry=entry, file_bytes=size, detail=f"Imported {count:,} rows")
        return entry
    except (csv.Error, UnicodeError):
        raise GlobalProblem("The LSE CSV is unreadable. Nothing was saved.", 502) from None
    except OSError as error:
        if error.errno in (errno.ENOSPC, getattr(errno, "EDQUOT", errno.ENOSPC)) or getattr(error, "winerror", None) in (39, 112):
            raise GlobalProblem("The drive containing My Data is full. Free space and retry.", 507) from None
        raise
