"""Import the LSE economic calendar through the published account SDK."""
import csv
from datetime import timedelta
import os
from pathlib import Path
import re
import tempfile
import time

from .lse_import import ImportProblem, MAX_FILE_BYTES, _bound, _commit, _iso

DATASET = "economic_calendar"
FIELDS = ("id", "date", "region_code", "event", "period_hint", "actual", "previous",
          "consensus", "forecast", "actual_revised", "previous_revised", "consensus_revised",
          "forecast_revised", "created_at", "updated_at")
FILTER = re.compile(r"[A-Za-z0-9 ()._/%&+,-]{0,80}")


def prepare(client, body, userdata):
    meta = client.vault_meta()
    if DATASET not in (meta.get("reference") or []):
        raise ImportProblem("Your LSE key does not include the economic calendar.", 403)
    if not all(re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) for value in (body.start, body.end)):
        raise ImportProblem("Choose both inclusive UTC dates for the economic calendar.")
    start, end = _bound(body.start), _bound(body.end, end=True)
    if not start < end <= start + timedelta(days=366):
        raise ImportProblem("Choose an economic calendar range of one year or less.", 413)
    region, event = body.region.strip(), body.event.strip()
    if not FILTER.fullmatch(region) or not FILTER.fullmatch(event):
        raise ImportProblem("Use a region code or a short economic event name.")
    limits = client._vault_call("/usage")
    try:
        cap, rpm = int(limits["max_rows_per_request"]), int(limits["calls_per_minute"])
    except (KeyError, TypeError, ValueError):
        raise ImportProblem("Could not read the LSE key limits.", 502) from None
    cap = 5000 if cap == -1 else min(cap, 5000)
    if cap < 2 or rpm == 0 or rpm < -1:
        raise ImportProblem("The key does not allow this calendar import.", 403)
    return {"dataset": DATASET, "symbol": region or "WORLD", "kind": "archive", "timeframe": None,
            "product": "events", "name": "LSE economic calendar", "columns": ["time", *FIELDS],
            "folder": body.folder.strip().strip("/") or "LSE", "region": region, "event": event,
            "start": start, "end": end, "cap": cap, "interval": 60 / min(rpm, 55) if rpm > 0 else 0.05}


def download(client, spec, userdata, job):
    directory = userdata.data_dir()
    directory.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".lse-import-", suffix=".part", dir=directory)
    stage = Path(name)
    rows = pages = 0
    first = last = None
    cursor, end = spec["start"], spec["end"]
    span = timedelta(days=31)
    next_call, deadline = time.monotonic() + spec["interval"], time.monotonic() + 1800
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as output:
            writer = csv.writer(output)
            writer.writerow(spec["columns"])
            while cursor < end:
                if pages >= 400 or next_call >= deadline:
                    raise ImportProblem("Choose a shorter economic calendar range.", 413)
                time.sleep(max(0, next_call - time.monotonic()))
                if spec.get("check_current"):
                    spec["check_current"]()
                finish = min(cursor + span, end)
                next_call = time.monotonic() + spec["interval"]
                page = client.economic_calendar(region=spec["region"] or None, event=spec["event"] or None,
                                                start=_iso(cursor), end=_iso(finish),
                                                order="asc", limit=spec["cap"])
                pages += 1
                if not isinstance(page, list) or len(page) > spec["cap"]:
                    raise ImportProblem("The calendar returned an invalid page.", 502)
                if len(page) == spec["cap"]:
                    # The SDK has no cursor for events sharing a timestamp.
                    # Split the selection before writing any rows from a full page.
                    if finish - cursor <= timedelta(seconds=1):
                        raise ImportProblem("The event results exceed your key limit. Add a region or event filter.", 413)
                    span = timedelta(seconds=max(1, int((finish - cursor).total_seconds()) // 2))
                    continue
                for item in page:
                    stamp = _bound(item.get("datetime"))
                    # The archive writes an event's 64-bit id in quotes ("501912141"); an older one sent a number.
                    number = item.get("id")
                    if (stamp is None or not cursor <= stamp < finish or (last is not None and stamp < last)
                            or not (type(number) is int or (type(number) is str and number.isascii() and number.isdigit()))):
                        raise ImportProblem("The calendar returned a missing or out-of-order event.", 502)
                    writer.writerow([_iso(stamp), *(item.get(field) for field in FIELDS)])
                    first, last = first or stamp, stamp
                    rows += 1
                if output.tell() > MAX_FILE_BYTES:
                    raise ImportProblem("This archive exceeds the 300 MB library limit. Choose shorter dates.", 413)
                job.update(rows=rows, pages=pages, detail=f"Downloaded {rows:,} calendar events")
                cursor = finish
            if not rows:
                raise ImportProblem("No economic calendar events match these dates and filters.", 404)
            output.flush()
            os.fsync(output.fileno())
        job.update(status="importing", detail="Saving the complete calendar to your library")
        entry, total = _commit(stage, spec, userdata, rows, first, last)
        job.update(status="done", entry=entry, file_bytes=total, detail=f"Imported {rows:,} calendar events")
    finally:
        stage.unlink(missing_ok=True)
