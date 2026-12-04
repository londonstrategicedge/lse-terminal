"""Verify one entitled exchange subscription without storing book or trade data."""
import asyncio
import json
import time
from datetime import datetime, timezone


def record_time(kind, msg, level):
    if kind == "snapshot_orders" and level == 3:
        records = msg.get("orders", [])
    elif kind in ("snapshot_book", {1: "mbp1", 2: "mbp10", 3: "mbo"}[level]):
        records = [msg.get("record")]
    else:
        return 0
    newest = 0
    for record in records:
        if not isinstance(record, dict):
            continue
        if level == 3 and str(record.get("order_id") or "0") == "0":
            continue
        if level < 3 and not any(row.get("bid_sz") or row.get("ask_sz") for row in record.get("levels", []) if isinstance(row, dict)):
            continue
        try:
            stamp = int(record["ts_event"])
        except (KeyError, TypeError, ValueError):
            continue
        if 0 < stamp < 2**63:
            newest = max(newest, stamp)
    return newest


def restated(msg):
    """A record flagged as a snapshot (flags 32): a book being restated, not an order arriving now."""
    record = msg.get("record")
    try:
        return bool(int(record.get("flags") or 0) & 32)
    except (AttributeError, TypeError, ValueError):
        return False


async def observe(connect, market, key, symbol, level, timeout=9):
    result = {"symbol": symbol, "level": level, "subscribed": False, "state": "no_update"}
    latest = 0
    latest_kind = ""

    async def read():
        nonlocal latest, latest_kind
        async with connect(market, key) as feed:
            await feed.send(json.dumps({"op": "subscribe", "symbols": [symbol], "level": level, "encoding": "json"}))
            while True:
                msg = json.loads(await feed.recv())
                if not isinstance(msg, dict) or msg.get("symbol") != symbol:
                    continue
                kind = msg.get("type")
                if kind == "snapshot_begin":
                    result["subscribed"] = True
                    # CME Level 3: a join made before the exchange host knows the contract's book is handed no order
                    # and told the book follows; it then comes in the stream as a snapshot marked restated.
                    result["pending"] = msg.get("book") == "pending" and not msg.get("restated")
                stamp = record_time(kind, msg, level)
                if stamp > latest:
                    latest, latest_kind = stamp, kind
                # A current, non-snapshot market record demonstrates advancing order flow.
                if result["subscribed"] and kind in ("mbp1", "mbp10", "mbo") and not restated(msg) and stamp and -5 <= time.time() - stamp / 1e9 <= 120:
                    result["state"] = "live"
                    return

    try:
        await asyncio.wait_for(read(), timeout)
    except asyncio.TimeoutError:
        pass
    if latest:
        result["event_at"] = datetime.fromtimestamp(latest / 1e9, timezone.utc).isoformat(timespec="seconds")
        if result["state"] != "live":
            result["state"] = "snapshot" if latest_kind.startswith("snapshot_") else "last_event"
    return result
