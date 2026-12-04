"""Customer-key imports from the LSE Data 3 macro catalogue and CSV export."""
import csv
import errno
from datetime import date
from decimal import Decimal, InvalidOperation
import os
from pathlib import Path
import tempfile

from . import market_account
from .lse_global_import import (
    DATE, INVALID, GlobalProblem, _assert_limits, _csv_time, _error,
    _records, _remaining, _stream, free_earliest, history_problem,
)
from .lse_import import ImportProblem, _commit

KINDS = {
    "macro:observation": ("observation", "Economic and industry series", ("day", "value")),
    "macro:release": ("release", "Economic releases", ("released_at", "actual", "previous", "consensus", "forecast")),
    "macro:yield": ("yield", "Bond yields", ("day", "close")),
}


def _kind(dataset):
    try:
        return KINDS[dataset]
    except KeyError:
        raise ImportProblem("Choose an LSE economic series, release or bond yield dataset.", 422) from None


def _date(value, upstream=False):
    try:
        if isinstance(value, str) and DATE.fullmatch(value):
            return date.fromisoformat(value)
    except ValueError:
        pass
    if upstream:
        raise GlobalProblem("LSE did not report valid coverage for this macro series.", 502)
    raise ImportProblem("Choose valid From and To dates in YYYY-MM-DD format.", 422)


def _coverage(row):
    first, last = _date(row.get("first"), upstream=True), _date(row.get("last"), upstream=True)
    if first > last:
        raise GlobalProblem("LSE did not report valid coverage for this macro series.", 502)
    return first, last


def inventory(client, *, usage=None):
    usage = client.usage() if usage is None else usage
    earliest = free_earliest(usage)
    result = []
    seen = set()
    for item in _records(client.get("macro"), "kinds"):
        dataset = "macro:" + str(item.get("kind") or "")
        if dataset not in KINDS:
            continue
        if dataset in seen or type(item.get("series")) is not int or item["series"] < 0:
            raise GlobalProblem(INVALID, 502)
        seen.add(dataset)
        if not item["series"]:
            continue
        first, last = _coverage(item)
        result.append({"dataset": dataset, "name": KINDS[dataset][1], "first_tick": first.isoformat(),
                       "last_tick": last.isoformat(), "earliest": earliest,
                       "series": item["series"], "countries": item.get("countries")})
    return result


def instruments(client, dataset, query="", offset=0, limit=50):
    kind, _, _ = _kind(dataset)
    if len(query) > 128 or type(offset) is not int or not 0 <= offset <= 1_000_000 or not 1 <= limit <= 300:
        raise ImportProblem("Choose a valid macro series search and page size.")
    page = client.get("macro", kind=kind, q=query.strip(), offset=offset, limit=limit)
    series = _records(page, "series")
    total = page.get("total")
    if (type(total) is not int or total < 0 or len(series) > limit or
            (series and offset + len(series) > total) or (not series and offset < total)):
        raise GlobalProblem(INVALID, 502)
    rows = []
    for item in series:
        first, last = _coverage(item)
        code = item.get("code")
        if (item.get("kind", kind) != kind or not isinstance(code, str) or not code or len(code) > 128):
            raise GlobalProblem(INVALID, 502)
        rows.append({"symbol": code, "name": item.get("name") or code, "first_tick": first.isoformat(),
                     "last_tick": last.isoformat(), **{
                         field: item[field] for field in ("country", "category", "unit", "frequency",
                                                          "values", "released_records", "scheduled_records")
                         if field in item
                     }})
    following = offset + len(series)
    return {"rows": rows, "total": total, "next": following if following < total else None}


def prepare(client, body, userdata):
    dataset, code = body.dataset, body.symbol.strip()
    kind, title, headers = _kind(dataset)
    if not code or len(code) > 128 or any(ord(c) < 32 or ord(c) == 127 for c in code):
        raise ImportProblem("Choose one exact series from the LSE macro catalogue.", 422)
    if getattr(body, "product", "") not in ("", "series", "reference", kind):
        raise ImportProblem(f"Choose an available product for {title.lower()}.", 422)
    usage = client.usage()
    limits = _remaining(usage)
    _assert_limits(None, None, limits)
    floor = free_earliest(usage)
    start = _date(body.start.strip()) if body.start.strip() else None
    end = _date(body.end.strip()) if body.end.strip() else None
    if floor and start and start < _date(floor):
        raise history_problem(floor, free=True)
    exact = _records(client.get("macro", kind=kind, code=code, limit=2), "series")
    if not exact:
        raise GlobalProblem("LSE did not find this macro series.", 404)
    if len(exact) != 1 or exact[0].get("kind", kind) != kind or exact[0].get("code") != code:
        raise GlobalProblem("LSE did not confirm the selected macro series. Choose it again.", 502)
    first, last = _coverage(exact[0])
    earliest = max(first, _date(floor)) if floor else first
    start, end = start or earliest, end or last
    if floor and end < _date(floor):
        raise history_problem(floor, free=True)
    if not first <= start <= end <= last:
        raise ImportProblem(f"Choose available dates between {earliest} and {last}, inclusive.", 422)
    params = {"kind": kind, "code": code, "from": start.isoformat(), "to": end.isoformat(), "format": "csv"}
    estimate = client.get("macro/estimate", **params)
    denial = estimate.get("download")
    if isinstance(denial, dict) and type(denial.get("status")) is int and denial["status"] >= 400:
        _error(denial["status"], denial)
    count = estimate.get("rows")
    if type(count) is not int or count < 0:
        raise GlobalProblem("LSE did not supply a valid macro export row count.", 502)
    if not count:
        raise GlobalProblem("No LSE macro records are available for these dates.", 404)
    # Estimated bytes include generous framing overhead. The stream checks actual bytes.
    _assert_limits(count, None, limits)
    release = kind == "release"
    return {"dataset": dataset, "symbol": code, "name": exact[0].get("name") or code,
            "folder": body.folder.strip().strip("/") or "LSE Macro", "kind": "archive" if release else "series",
            "source": "lse-import", "product": kind, "timeframe": None, "start": start, "end": end,
            "headers": headers, "columns": ["time", *headers] if release else ["time", "value"],
            "params": params, "path": "macro/export", "limits": limits}


def _normalize(client, raw, stage, spec):
    count = 0
    first = last = previous = None
    release = spec["kind"] == "archive"
    with raw.open(encoding="utf-8-sig", newline="") as incoming, stage.open("w", encoding="utf-8", newline="") as outgoing:
        reader, writer = csv.reader(incoming, strict=True), csv.writer(outgoing)
        if tuple(next(reader, [])) != spec["headers"]:
            raise GlobalProblem("The LSE macro CSV does not match the expected schema.", 502)
        writer.writerow(spec["columns"])
        for count, row in enumerate(reader, 1):
            if count % 4096 == 0:
                client.current()
            if len(row) != len(spec["headers"]):
                raise GlobalProblem("The LSE macro CSV contains an incomplete record. Nothing was saved.", 502)
            if not release and not DATE.fullmatch(row[0]):
                raise GlobalProblem("The LSE macro CSV contains an invalid observation date.", 502)
            stamp, timestamp = _csv_time(row[0])
            if (release and not timestamp.endswith("Z")) or not spec["start"] <= stamp.date() <= spec["end"]:
                raise GlobalProblem("LSE returned a macro record outside the requested dates or schema.", 502)
            order = (stamp, timestamp)
            if previous is not None and (order < previous or (not release and order == previous)):
                raise GlobalProblem("LSE returned unordered or ambiguous macro history.", 502)
            first, last, previous = first or stamp, stamp, order
            if release:
                writer.writerow([timestamp, *row])
                continue
            value = row[1]
            if value not in ("", "\\N"):
                try:
                    if not Decimal(value).is_finite():
                        raise InvalidOperation
                except InvalidOperation:
                    raise GlobalProblem("The LSE macro CSV contains an invalid observation.", 502) from None
            writer.writerow([int(stamp.timestamp()) * 1000, value if value != "\\N" else ""])
        if not count:
            raise GlobalProblem("No LSE macro records are available for these dates.", 404)
        outgoing.flush()
        os.fsync(outgoing.fileno())
    return count, first, last


def download(client, spec, userdata, job):
    directory = userdata.data_dir()
    try:
        directory.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".lse-macro-", dir=directory) as tmp:
            raw, stage = Path(tmp) / "archive.csv", Path(tmp) / "library.csv"
            with raw.open("wb") as target:
                _stream(client, spec, target, job)  # proved whole by length and SHA-256; the row header is the charge
            job.update(status="importing", detail="Checking the downloaded LSE macro records")
            count, first, last = _normalize(client, raw, stage, spec)
            with market_account.connection_lock:
                client.current()
                entry, size = _commit(stage, spec, userdata, count, first, last)
        job.update(status="done", rows=count, entry=entry, file_bytes=size, detail=f"Imported {count:,} rows")
        return entry
    except (csv.Error, UnicodeError):
        raise GlobalProblem("The LSE macro CSV is unreadable. Nothing was saved.", 502) from None
    except OSError as error:
        if error.errno in (errno.ENOSPC, getattr(errno, "EDQUOT", errno.ENOSPC)) or getattr(error, "winerror", None) in (39, 112):
            raise GlobalProblem("The drive containing My Data is full. Free space and retry.", 507) from None
        raise
