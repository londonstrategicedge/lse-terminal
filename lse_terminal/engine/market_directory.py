"""Guest symbol directory, public chart history and bundled offline samples."""
import gzip
import json
import math
from datetime import datetime
from functools import lru_cache
from pathlib import Path

import httpx

from lse_terminal.providers.categories import display_category


@lru_cache(maxsize=1)
def _listings():
    path = Path(__file__).resolve().parents[1] / "ui/static/assets/markets/directory.json.gz"
    with gzip.open(path, "rt", encoding="utf-8") as file:
        rows = json.load(file)
    # A visitor's list is grouped as a signed-in user's is (providers/categories.py). The page draws a folder from
    # each run of one group, so the rows stay in the file's group order with a moved row after its new group's own.
    order, moved = {}, set()
    for row in rows:
        order.setdefault(row.get("category") or "", len(order))
    for row in rows:
        group = display_category(row.get("category") or "", row.get("name") or "")
        if group != (row.get("category") or ""):
            moved.add(row["symbol"])
        row["category"] = group
        order.setdefault(group, len(order))
    rows.sort(key=lambda row: (order[row["category"]], row["symbol"] in moved))
    return rows


def search(query, limit):
    needle = query.strip().casefold()
    rows = _listings()
    if needle:
        rows = [row for row in rows if needle in row["symbol"].casefold() or needle in row["name"].casefold()]
        rows.sort(key=lambda row: (row["symbol"].casefold() != needle, not row["symbol"].casefold().startswith(needle)))
    return rows if limit is None else rows[:max(0, limit)]


# The published website reader identity has the web_anon role and its history limits.
PUBLIC_CANDLES = "https://api.londonstrategicedge.com/rpc/site_candles"
PUBLIC_READER = "71f880e1d2ef471664f3b6c04c6dc1e618f94e51f68c87522bc6dcbc0ca173a5"
GUEST_WIDTHS = {"1m": 60, "5m": 300, "15m": 900, "1h": 3600, "1d": 86400}


@lru_cache(maxsize=1)
def _guest_symbols():
    return frozenset(row["symbol"] for row in _listings()
                     if row["category"] != "Futures" and ":" not in row["symbol"]
                     and not row["symbol"].endswith((".NQ", ".F")))


def guest_candles(symbol, interval, count):
    if symbol not in _guest_symbols() or interval not in GUEST_WIDTHS or not 1 <= count <= 180:
        raise ValueError("Choose a symbol and interval available in the free preview.")
    response = httpx.get(PUBLIC_CANDLES, params={"sym": symbol, "width_seconds": GUEST_WIDTHS[interval], "n": count},
                         headers={"x-api-key": PUBLIC_READER}, timeout=6)
    response.raise_for_status()
    bars = {}
    for row in response.json():
        stamp = int(datetime.fromisoformat(row["timestamp"].replace("Z", "+00:00")).timestamp())
        prices = {name: row[name] for name in ("open", "high", "low", "close")}
        if all(isinstance(p, (int, float)) and math.isfinite(p) for p in prices.values()):
            bars[stamp] = {"time": stamp, **prices}
    return {"symbol": symbol, "interval": interval, "bars": [bars[t] for t in sorted(bars)]}


@lru_cache(maxsize=10)
def preview(symbol):
    """The final 180 observations of a fixed bundled sample, independent of user data and feeds."""
    import pyarrow.parquet as pq
    from lse_terminal.providers.userdata import SAMPLES

    entry = next((item for item in SAMPLES if item[1] == symbol), None)
    if entry is None:
        return None
    filename, _, name, kind = entry
    path = Path(__file__).resolve().parents[1] / "samples" / filename
    if not path.is_file():
        return None
    columns = ["ts", "us10y"] if kind == "series" else ["ts", "open", "high", "low", "close"]
    with pq.ParquetFile(path) as parquet:
        groups, count = [], 0
        for i in reversed(range(parquet.num_row_groups)):
            groups.append(i)
            count += parquet.metadata.row_group(i).num_rows
            if count >= 180:
                break
        table = parquet.read_row_groups(groups[::-1], columns=columns)
    rows = table.slice(max(0, table.num_rows - 180)).to_pylist()
    bars = []
    for row in rows:
        row["time"] = int(row.pop("ts"))
        if kind == "series":
            row["value"] = row.pop("us10y")
        if all(value is not None and math.isfinite(value) for value in row.values()):
            bars.append(row)
    return {"symbol": symbol, "name": name, "interval": path.stem.rsplit("_", 1)[1], "bars": bars}
