"""Read complete historical exports from the LSE customer archive."""
from calendar import monthrange
import csv
from datetime import date, datetime, timedelta
import hashlib
from io import TextIOWrapper
import json
import os
from pathlib import Path
import re
import tempfile
import time

import httpx

from . import market_account
from .exchange_depth import CATALOGUE, MAP_SYMBOLS
from .lse_import import ImportProblem, MAX_FILE_BYTES, UTC, _bound, _commit, _row

ARCHIVE_ORIGINS = (CATALOGUE, "https://download.lsedemo.com/v3")
CME_STATISTICS = "cme_statistics"
LEVELS = {"candles": "L1", "trades": "L1", "quotes": "L1", "book": "L2", "orders": "L3"}
TIMEFRAMES = ("1s", "30s", "1m", "5m", "15m", "30m", "1h", "4h", "1d", "1w")
HEADERS = {
    "candles": ("time", "open", "high", "low", "close", "volume", "trades"),
    "trades": ("time", "price", "size", "kind"),
    "quotes": ("time", "bid_price", "ask_price", "bid_size", "ask_size"),
    "orders": ("time", "action", "side", "order_id", "price", "size"),
    "book": ("time", "sequence", "action", "side", "price", "size", "depth") + tuple(
        f"{side}_{field}_{level}" for side in ("bid", "ask") for level in range(10)
        for field in ("price", "size", "orders")),
}
MAX_DAYS = 3660
MAX_PAGES = 160
MAX_SECONDS = 30 * 60
NO_DATA = "data-unavailable"
JOB_ID = re.compile(r"[a-f0-9]{32}")
EVENT_TIME = re.compile(r"(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2}:\d{2})(?:\.(\d{1,9}))?Z?")
UTC_SECOND = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")


class ArchiveProblem(ImportProblem):
    def __init__(self, message, status, code=""):
        super().__init__(message, status)
        self.code = code


def _reply(response):
    try:
        data = response.json()
    except ValueError:
        data = {}
    return data if isinstance(data, dict) else None


def _check(response, data=None):
    if response.status_code in (200, 202):
        return
    if data is None:
        data = _reply(response) or {}
    code = data.get("code")
    status = response.status_code
    messages = {
        400: "The archive rejected this instrument, product or date range.",
        401: "The exchange archive did not recognise this key. Check Connections.",
        403: "This key does not include the requested exchange history or depth level.",
        404: "No data is stored for this instrument and range.",
        409: "The archive export could not complete. Try again.",
        413: "The archive window is too large. Choose shorter dates or a coarser candle interval.",
        429: "The archive request or data allowance was reached. Check Usage and try again later.",
    }
    if code == "history-limit":
        earliest = data.get("earliest")
        if isinstance(earliest, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", earliest):
            raise ArchiveProblem(f"Your exchange history starts on {earliest} for this product.", status, code)
    if status in messages:
        raise ArchiveProblem(messages[status], status, code)
    raise ArchiveProblem("The LSE exchange archive is unavailable. Try again.", 502)


class Archive:
    def __init__(self, primary, market, *, transport=None, base_url=CATALOGUE):
        if market not in market_account.VENUES:
            raise ImportProblem("Choose CME or Nasdaq.")
        if not primary:
            label = "CME" if market == "cme" else "Nasdaq"
            raise ArchiveProblem(f"Enter your LSE {label} API key to import {label} history.", 409, "key_missing")
        if base_url.rstrip("/") not in ARCHIVE_ORIGINS:
            raise ValueError("Use the configured LSE archive origin.")
        self.primary = primary
        self.market = market
        self.revision = market_account.revision
        key = market_account.credential(market, primary)
        self.http = httpx.Client(base_url=base_url.rstrip("/") + "/", trust_env=False,
                                 follow_redirects=False, timeout=httpx.Timeout(45, connect=8),
                                 headers={"X-API-Key": key, "Accept-Encoding": "identity"},
                                 transport=transport)
        self.interval = 0.0
        self.next_call = 0.0
        self.deadline = float("inf")

    def close(self):
        self.http.close()

    def current(self):
        if self.revision != market_account.revision or self.primary != market_account.get_lse_api_key():
            raise ImportProblem("Your LSE connection changed. Start the import again.", 409)
        if time.monotonic() >= self.deadline:
            raise ImportProblem("This import took too long. Choose a shorter date range.", 408)

    def pace(self):
        self.current()
        delay = max(0, self.next_call - time.monotonic())
        if time.monotonic() + delay >= self.deadline:
            raise ImportProblem("This import took too long. Choose a shorter date range.", 408)
        if delay:
            time.sleep(delay)
        self.current()
        self.next_call = time.monotonic() + self.interval

    def get(self, path, **params):
        self.pace()
        try:
            response = self.http.get(path, params=params)
        except httpx.HTTPError:
            raise ImportProblem("The exchange archive could not be reached. Try again.", 502) from None
        _check(response)
        data = _reply(response)
        if not isinstance(data, dict):
            raise ImportProblem("The exchange archive returned an unreadable response.", 502)
        return data

    def rights(self):
        usage = self.get("usage")
        if usage.get("withheld") or self.market not in (usage.get("markets") or []):
            raise ImportProblem("Connect an active key for this exchange or check your subscription.", 403)
        rpm = usage.get("calls_per_minute")
        if type(rpm) is not int or rpm < -1:
            raise ImportProblem("The archive did not report the key's request limit.", 502)
        if rpm == 0:
            raise ImportProblem("The key has no archive request allowance.", 403)
        self.interval = 60 / min(rpm, 55) if rpm > 0 else 0.05
        self.next_call = time.monotonic() + self.interval
        return usage

    def overview(self, userdata, *, include_statistics=True):
        usage = self.rights()
        markets = self.get("markets").get("markets") or []
        venue = next((row for row in markets if row.get("folder") == self.market), {})
        levels = (usage.get("levels") or {}).get(self.market, [])
        history = (usage.get("history") or {}).get(self.market, {})
        product_history = {}
        capabilities = venue.get("capabilities") or {}
        today = datetime.now(UTC).date()
        if venue.get("allowed") is True and venue.get("enabled") is True:
            for product, level in LEVELS.items():
                months = history.get(level.lower())
                if capabilities.get(product) is True and level in levels and months != 0:
                    product_history[product] = {"months": months,
                                                "earliest": _earliest(today, months)}
        if not product_history:
            raise ImportProblem("This connection offers no downloadable exchange history.", 403)
        stats, notice = None, None
        if include_statistics:
            try:
                stats = self.statistics(usage)
            except ImportProblem as error:
                if error.status == 429 or error.status >= 500:
                    notice = "CME daily statistics are temporarily unavailable. Refresh to retry."
                elif error.status not in (401, 403, 404, 410):
                    raise
        allowance = {name: usage[name] for name in ("calls_per_minute", "weekly", "rows") if name in usage}
        result = {"meta": {"datasets": [self.market], "candle_classes": [self.market],
                         "synth_candle_classes": [], "series_classes": [],
                         "timeframes": [x for x in TIMEFRAMES if x in userdata._TF_SECONDS],
                         "history": product_history},
                "products": list(product_history), "reference": [], "usage": allowance}
        if notice:
            result["meta"]["catalogue_notice"] = notice
        if stats:
            meta = result["meta"]
            meta["datasets"].append(CME_STATISTICS)
            meta["groups"] = [["CME", [self.market, CME_STATISTICS]]]
            meta["dataset_info"] = {
                self.market: {"kind": "market", "name": "Price and order history", "products": [
                    {"id": product, "earliest": history["earliest"],
                     "timeframes": meta["timeframes"] if product == "candles" else ["tick"]}
                    for product, history in product_history.items()]},
                CME_STATISTICS: {
                    "kind": "reference", "name": "CME daily statistics",
                    "first": stats.get("first"), "last": stats.get("last"),
                    "products": [{"id": "statistics", "name": "Daily statistics",
                                  "earliest": stats["earliest"], "timeframes": []}],
                },
            }
        return result

    def statistics(self, usage):
        """CME's statistics are Level 1 contract records served by the reference API."""
        if (self.market != "cme" or usage.get("product") != "cme" or "cme" not in (usage.get("markets") or [])
                or "L1" not in (usage.get("levels") or {}).get("cme", [])):
            return None
        months = ((usage.get("history") or {}).get("cme") or {}).get("l1")
        if type(months) is not int or months < -1 or months == 0:
            return None
        directory = self.get("reference").get("datasets")
        if not isinstance(directory, list):
            raise ArchiveProblem("CME returned an unreadable statistics directory.", 502)
        for data in directory:
            if not isinstance(data, dict) or data.get("dataset") != CME_STATISTICS:
                continue
            columns = data.get("columns")
            if (data.get("time_column") == "trade_date" and isinstance(columns, list)
                    and all(field in columns for field in ("trade_date", "symbol", "figure", "price", "quantity"))
                    and type(data.get("rows")) is int and data["rows"] > 0):
                return {**data, "earliest": _earliest(datetime.now(UTC).date(), months)}
        return None

    def catalogue(self, dataset, query, offset, limit):
        if dataset == CME_STATISTICS:
            if self.market != "cme" or not self.statistics(self.rights()):
                raise ArchiveProblem("An active CME subscription is required for daily statistics.", 403, "plan-required")
            page = self.get("reference", dataset=CME_STATISTICS, q=query, offset=offset, limit=limit)
            pairs = page.get("series")
        else:
            if dataset != self.market:
                raise ImportProblem("Choose the matching exchange dataset.")
            self.rights()
            page = self.get("pairs", market=self.market, q=query, offset=offset, limit=limit)
            pairs = page.get("pairs")
        total = page.get("total")
        if not isinstance(pairs, list) or len(pairs) > limit or type(total) is not int or total < 0:
            raise ImportProblem("The archive returned an unreadable instrument list.", 502)
        rows = [{k: row[k] for k in ("symbol", "name", "active", "first", "last", "rows") if k in row}
                for row in pairs if isinstance(row, dict) and isinstance(row.get("symbol"), str)]
        end = offset + len(pairs)
        return {"rows": rows, "total": total, "next": end if pairs and end < total else None}


def _earliest(today, months):
    if type(months) is not int or not 0 <= months < today.year * 12 - 12:
        return None
    year, month = divmod(today.year * 12 + today.month - 1 - months, 12)
    return date(year, month + 1, min(today.day, monthrange(year, month + 1)[1])).isoformat()


def prepare(archive, body, userdata):
    if body.dataset == CME_STATISTICS:
        return _prepare_statistics(archive, body)
    market = archive.market
    symbol = body.symbol.strip()
    if body.dataset != market or len(symbol) > 128 or not MAP_SYMBOLS[market].fullmatch(symbol):
        raise ImportProblem("Choose one instrument from this exchange.")
    product = body.product
    if product not in LEVELS:
        raise ImportProblem("Choose a supported archive product.")
    bounds = (body.start, body.end)
    now = datetime.now(UTC)
    if all(re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) for value in bounds):
        start, end = (_bound(value).date() for value in bounds)
        if start > end or end > now.date():
            raise ImportProblem("Choose an end date on or after the start and no later than today.")
    elif all(UTC_SECOND.fullmatch(value) for value in bounds):
        start, end = (_bound(value) for value in bounds)
        if start >= end or end > now:
            raise ImportProblem("Choose a UTC end time after the start and no later than now.")
    else:
        raise ImportProblem("Choose two trading dates or two UTC timestamps. The end time is exclusive.")
    if (end - start).days >= MAX_DAYS:
        raise ImportProblem("Choose a range of ten years or less.", 413)
    info = archive.overview(userdata, include_statistics=False)
    history = info["meta"]["history"].get(product)
    if history is None:
        raise ImportProblem("Your exchange key does not include this archive product.", 403)
    if history["earliest"] and body.start[:10] < history["earliest"]:
        raise ImportProblem(f"Your exchange history starts on {history['earliest']} for this product.", 403)
    timeframe = body.timeframe if product == "candles" else "tick"
    if product == "candles" and timeframe not in info["meta"]["timeframes"]:
        raise ImportProblem("Choose a supported candle interval.")
    allowance = info["usage"]
    _quota(allowance)
    return {"dataset": market, "symbol": symbol, "name": symbol, "product": product,
            "kind": "ohlcv" if product == "candles" else "archive",
            "timeframe": timeframe if product == "candles" else None, "archive_tf": timeframe,
            "folder": body.folder.strip().strip("/"), "start": start, "end": end,
            "usage": allowance}


def _prepare_statistics(archive, body):
    from .lse_global_import import _assert_limits, _error, _remaining

    if archive.market != "cme":
        raise ArchiveProblem("An active CME subscription is required for daily statistics.", 403, "plan-required")
    usage = archive.rights()
    stats = archive.statistics(usage)
    if not stats:
        raise ArchiveProblem("Daily statistics are unavailable for this CME connection.", 403, "plan-required")
    symbol = body.symbol.strip()
    if body.product != "statistics" or not symbol or len(symbol) > 128 or not MAP_SYMBOLS["cme"].fullmatch(symbol):
        raise ImportProblem("Choose one CME contract for daily statistics.")
    if not all(re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) for value in (body.start, body.end)):
        raise ImportProblem("Choose two CME trading dates in YYYY-MM-DD format.")
    start, end = (_bound(value).date() for value in (body.start, body.end))
    if stats["earliest"] and start.isoformat() < stats["earliest"]:
        raise ArchiveProblem(f"Your CME statistics history starts on {stats['earliest']}. Visit Plans for more history.",
                             403, "history-limit")
    if start > end or end > datetime.now(UTC).date():
        raise ImportProblem("Choose an end date on or after the start and no later than today.")
    limits = _remaining(usage)
    _assert_limits(None, None, limits)
    params = {"dataset": CME_STATISTICS, "symbol": symbol, "from": start.isoformat(), "to": end.isoformat(),
              "format": "csv"}
    estimate = archive.get("reference/estimate", **params)
    refusal = estimate.get("download")
    if isinstance(refusal, dict) and type(refusal.get("status")) is int and refusal["status"] >= 400:
        _error(refusal["status"], refusal)
    count = estimate.get("rows")
    if type(count) is not int or count < 0:
        raise ArchiveProblem("LSE did not report a valid CME statistics row count.", 502)
    if count == 0:
        raise ArchiveProblem("No CME daily statistics are stored for that contract and trading dates.", 404)
    _assert_limits(count, None, limits)
    return {"dataset": CME_STATISTICS, "symbol": symbol, "name": symbol, "product": "statistics",
            "kind": "archive", "timeframe": None, "reference": stats, "match_symbol": symbol, "source": "lse-import",
            "folder": body.folder.strip().strip("/"), "start": start, "end": end,
            "params": params, "path": "reference/export", "limits": limits,
            "earliest": date.fromisoformat(stats["earliest"]) if stats["earliest"] else None}


def _quota(usage):
    for group, cap, used in (("rows", "per_day", "used_today"), ("weekly", "allowance_bytes", "used_bytes")):
        values = usage.get(group) or {}
        limit, consumed = values.get(cap), values.get(used, 0)
        if type(limit) is int and type(consumed) is int and 0 < limit <= consumed:
            raise ImportProblem("Your exchange data allowance is used up. Check Usage and try again after it renews.", 429)


def _verified_csv(archive, response, target, available):
    length = response.headers.get("content-length", "")
    digest = response.headers.get("x-checksum-sha256", "")
    if (response.status_code != 200 or not re.fullmatch(r"[0-9]{1,19}", length)
            or not re.fullmatch(r"[0-9a-fA-F]{64}", digest)
            or response.headers.get("content-type", "").split(";")[0].strip().lower() != "text/csv"):
        raise ImportProblem("The archive could not verify this download.", 502)
    size = int(length)
    if size > available:
        raise ImportProblem("The download exceeds the 300 MB library limit. Choose a shorter range.", 413)
    count, sha = 0, hashlib.sha256()
    for chunk in response.iter_raw():
        archive.current()
        count += len(chunk)
        if count > size:
            raise ImportProblem("The archive file is larger than promised.", 502)
        sha.update(chunk)
        target.write(chunk)
    if count != size or sha.hexdigest() != digest.lower():
        raise ImportProblem("The archive file arrived incomplete. Nothing was imported.", 502)


def _control_page(response):
    # Files stay in the streaming path. Only small job receipts and structured errors belong in memory.
    body = bytearray()
    for chunk in response.iter_bytes():
        if len(body) + len(chunk) > 65536:
            raise ImportProblem("The archive returned an invalid control response.", 502)
        body.extend(chunk)
    try:
        page = json.loads(body)
    except (ValueError, UnicodeError):
        page = {}
    return page if isinstance(page, dict) else {}


def _request_file(archive, path, params, target, available):
    archive.pace()
    try:
        with archive.http.stream("GET", path, params=params) as response:
            if response.status_code == 200 and response.headers.get("content-type", "").split(";")[0].strip().lower() == "text/csv":
                _verified_csv(archive, response, target, available)
                return None
            page = _control_page(response)
            _check(response, page)
            return page
    except httpx.HTTPError:
        raise ImportProblem("The exchange download was interrupted. Nothing was imported.", 502) from None


def _export(archive, spec, first, last, target, available):
    params = {"market": spec["dataset"], "symbol": spec["symbol"], "timeframe": spec["archive_tf"],
              "data": spec["product"], "from": first.isoformat().replace("+00:00", "Z"),
              "to": last.isoformat().replace("+00:00", "Z"),
              "format": "csv", "prepare": "1"}
    page = _request_file(archive, "export", params, target, available)
    if page is None:
        return True
    # Older archive servers acknowledged a prepared export before serving the bytes.
    job_id = page.get("job_id")
    if not isinstance(job_id, str) or not JOB_ID.fullmatch(job_id):
        raise ImportProblem("The archive returned an invalid export reference.", 502)
    while page.get("status") in ("queued", "building", "preparing", "running"):
        archive.current()
        time.sleep(1)
        page = archive.get(f"jobs/{job_id}")
    if page.get("status") != "ready":
        raise ImportProblem("The archive could not finish this export. Try shorter dates.", 502)
    if page.get("bytes") == 0:
        raise ImportProblem("The archive reported an empty file with no CSV header.", 502)
    if _request_file(archive, f"jobs/{job_id}/file", {}, target, available) is not None:
        raise ImportProblem("The archive did not return the prepared CSV file.", 502)
    return True


def _timestamp(raw):
    match = EVENT_TIME.fullmatch(raw)
    if match is None:
        raise ImportProblem("The archive returned an invalid event time.", 502)
    day, clock, fraction = match.groups()
    try:
        timestamp = datetime.fromisoformat(f"{day}T{clock}").replace(tzinfo=UTC)
    except ValueError:
        raise ImportProblem("The archive returned an invalid event time.", 502) from None
    return timestamp, (fraction or "").ljust(9, "0")


def _copy_page(file, writer, spec, prior, window_start, window_end):
    reader = csv.reader(file, strict=True)
    header = tuple(next(reader, []))
    product = spec["product"]
    base = HEADERS[product]
    extra = ("aggressor",) if product == "trades" else ()
    if product == "candles" and spec["archive_tf"] in ("1d", "1w", "1mo"):
        extra = ("date",)
    if header not in (base, base + extra):
        raise ImportProblem("The archive returned unexpected columns. Nothing was imported.", 502)
    columns = list(header) if product != "candles" else ["ts", *header[1:]]
    if "columns" not in spec:
        spec["columns"] = columns
        writer.writerow(columns)
    elif spec["columns"] != columns:
        raise ImportProblem("The archive columns changed between pages. Nothing was imported.", 502)
    first = last = None
    count = 0
    for row in reader:
        if len(row) != len(header):
            raise ImportProblem("The archive returned an incomplete record.", 502)
        event = _timestamp(row[0])
        if (isinstance(window_start, datetime) and product != "candles"
                and not window_start <= event[0] < window_end):
            raise ImportProblem("The archive returned an event outside the requested time window.", 502)
        if prior is not None and (event < prior or (spec["kind"] == "ohlcv" and event == prior)):
            raise ImportProblem("The archive pages overlap or are out of order.", 502)
        if spec["kind"] == "ohlcv":
            try:
                values = {k: float(v) for k, v in zip(HEADERS["candles"][1:6], row[1:6])}
            except ValueError:
                raise ImportProblem("The archive returned an invalid candle.", 502) from None
            if event[1] != "000000000":
                raise ImportProblem("The archive returned a fractional candle time.", 502)
            _, normalized = _row({"symbol": spec["symbol"], "timestamp": event[0].isoformat(), **values}, spec)
            row = [*normalized, *row[6:]]
        writer.writerow(row)
        count += 1
        first, last, prior = first or event, event, event
    return count, first, last


def download(archive, spec, userdata, job):
    archive.deadline = time.monotonic() + MAX_SECONDS
    if spec["dataset"] == CME_STATISTICS:
        from .lse_global_import import download as download_reference

        return download_reference(archive, spec, userdata, job)
    directory = userdata.data_dir()
    directory.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".lse-import-", suffix=".part", dir=directory)
    stage = Path(name)
    rows = pages = 0
    first = last = None
    cursor, end = spec["start"], spec["end"]
    intraday = isinstance(cursor, datetime)
    step = timedelta(seconds=1) if intraday else timedelta(days=1)
    stop = end if intraday else end + step
    # Splitting a partly selected aggregated bucket can produce two different OHLCVs at the same time.
    wide_buckets = spec["archive_tf"] in ("4h", "1w", "1mo") or (intraday and spec["kind"] == "ohlcv")
    span = stop - cursor if wide_buckets else timedelta(days=30)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as output:
            writer = csv.writer(output)
            while cursor < stop:
                next_start = min(stop, cursor + span)
                finish = next_start if intraday else next_start - step
                pages += 1
                if pages > MAX_PAGES:
                    raise ImportProblem("This import needs too many export pages. Choose shorter dates.", 413)
                with tempfile.TemporaryFile(dir=directory, mode="w+b") as page:
                    try:
                        has_data = _export(archive, spec, cursor, finish, page, MAX_FILE_BYTES - output.tell())
                    except ArchiveProblem as error:
                        units = (next_start - cursor) // step
                        if error.status == 413 and units > 1 and not wide_buckets:
                            span = step * ((units + 1) // 2)
                            continue
                        if error.status != 404 or error.code != NO_DATA:
                            raise
                        has_data = False
                    if has_data:
                        page.seek(0)
                        with TextIOWrapper(page, encoding="utf-8", newline="") as text:
                            n, page_first, page_last = _copy_page(text, writer, spec, last, cursor, finish)
                        rows += n
                        first, last = first or page_first, page_last or last
                job.update(rows=rows, pages=pages, detail=f"Downloaded {rows:,} rows through {finish}")
                if output.tell() > MAX_FILE_BYTES:
                    raise ImportProblem("The download exceeds the 300 MB library limit. Choose shorter dates.", 413)
                cursor = next_start
            if not rows:
                raise ImportProblem("No history is stored for the selected trading dates.", 404)
            output.flush()
            os.fsync(output.fileno())
        job.update(status="importing", detail="Saving the complete download to your library")
        with market_account.connection_lock:
            archive.current()
            entry, total = _commit(stage, spec, userdata, rows, first[0], last[0])
        job.update(status="done", entry=entry, file_bytes=total, detail=f"Imported {rows:,} rows")
    except (UnicodeError, csv.Error):
        raise ImportProblem("The archive returned unreadable CSV. Nothing was imported.", 502) from None
    finally:
        stage.unlink(missing_ok=True)
