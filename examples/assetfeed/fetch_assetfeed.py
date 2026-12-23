"""Save AssetFeed daily mentions and sentiment as a CSV you can import.

    ASSETFEED_API_KEY=... python examples/assetfeed/fetch_assetfeed.py crypto bitcoin

writes ASSETFEED_BITCOIN.csv (date, mentions, sentiment). Import that file in
the terminal and a strategy can read it as data["ASSETFEED_BITCOIN"].

Every run asks for the last 7 days (change it with --days) and adds them to the file if it is already
there. The newest day can be two days old. An empty cell means there is no
value for that day, which is not the same as zero.

API reference: https://assetfeed.com/market-data/api?utm_source=github&utm_medium=pr&utm_campaign=integrations&utm_content=lse-terminal
"""

from __future__ import annotations

import argparse
import csv
import os
import re
import sys
from pathlib import Path

import httpx

API_URL = "https://api.assetfeed.com/api/v2/get_chart_data"
CLASSES = ("crypto", "stock", "etf", "forex", "commodity")
DAYS = 7
COLUMNS = ("date", "mentions", "sentiment")
WINDOWS = (7, 14, 30, 90, 180, 365)
PROBLEMS = {
    401: "AssetFeed refused the API key (HTTP 401). Check ASSETFEED_API_KEY.",
    403: "AssetFeed refused the request (HTTP 403). Check ASSETFEED_API_KEY; "
         "if you asked for more history, try --days 7.",
    429: "AssetFeed request limit reached (HTTP 429). Try again later.",
}


class NoData(Exception):
    """The asset has no data of the kind that was asked for."""


def dataset_name(identifier: str) -> str:
    """The name the terminal gives the imported file."""
    return "ASSETFEED_" + re.sub(r"[^A-Z0-9_-]+", "_", identifier.upper())


def fetch_series(client: httpx.Client, asset_class: str, identifier: str,
                 kind: str, days: int = DAYS) -> dict:
    """{date: value} for one asset; value is None where AssetFeed has none."""
    reply = client.get(API_URL, params={
        "class": asset_class, "identifier": identifier,
        "kind": kind, "days": days,
    })
    if reply.status_code in PROBLEMS:
        raise RuntimeError(PROBLEMS[reply.status_code])
    try:
        body = reply.json()
    except ValueError:
        body = {}
    if reply.status_code != 200 or not body.get("success"):
        error = body.get("error")
        message = error.get("message") if isinstance(error, dict) else body.get("message")
        text = f"AssetFeed answered {reply.status_code}: {message or 'no details'}"
        if reply.status_code == 422:
            raise NoData(text)
        raise RuntimeError(text)
    return {point["date"]: point["value"] for point in body["data"]["series"]}


def save(path: Path, mentions: dict, sentiment: dict) -> int:
    """Merge the new days into the file and return how many days it holds."""
    rows = {}
    if path.exists():
        with path.open(newline="", encoding="utf-8") as handle:
            rows = {row["date"]: row for row in csv.DictReader(handle)}
    for date in sorted(set(mentions) | set(sentiment)):
        row = rows.setdefault(date, {"date": date, "mentions": "", "sentiment": ""})
        for column, series in (("mentions", mentions), ("sentiment", sentiment)):
            if date in series:
                row[column] = "" if series[date] is None else series[date]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows[date] for date in sorted(rows))
    return len(rows)


def main(argv=None, transport: httpx.BaseTransport | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("asset_class", choices=CLASSES)
    parser.add_argument("identifier",
                        help="bitcoin, AAPL, EUR-USD: coin or commodity slug, ticker or pair")
    parser.add_argument("--folder", default=".", help="where to write the CSV")
    parser.add_argument("--days", type=int, choices=WINDOWS, default=DAYS,
                        help="days of history to ask for (default: 7)")
    args = parser.parse_args(argv)

    key = os.environ.get("ASSETFEED_API_KEY", "").strip()
    if not key:
        print("Set ASSETFEED_API_KEY to your AssetFeed API key.", file=sys.stderr)
        return 1

    try:
        with httpx.Client(transport=transport, timeout=30,
                          headers={"Authorization": f"Bearer {key}"}) as client:
            mentions = fetch_series(client, args.asset_class, args.identifier,
                                    "mentions", args.days)
            try:
                sentiment = fetch_series(client, args.asset_class, args.identifier,
                                         "index", args.days)
            except NoData as error:
                print(f"No sentiment for this asset. {error}", file=sys.stderr)
                sentiment = {}
    except (NoData, RuntimeError, httpx.HTTPError) as error:
        print(error, file=sys.stderr)
        return 1
    if not mentions:
        print("AssetFeed returned no days, nothing was written.", file=sys.stderr)
        return 1

    path = Path(args.folder) / f"{dataset_name(args.identifier)}.csv"
    total = save(path, mentions, sentiment)
    print(f"Wrote {path}: {total} days, newest {max(mentions)}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
