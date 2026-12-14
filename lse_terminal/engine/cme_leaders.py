"""Ranked CME outright contract identities. Prices and depth use the account's exchange feed."""
import asyncio
import hashlib
import json
import time
from pathlib import Path
from datetime import date, datetime, timedelta, timezone

import httpx
from fastapi import HTTPException

# The public shelf's copy on every channel, the Demo's included: the Demo is handed to testers outside our own
# addresses, and the replica's copy (terminal.lsedemo.com) answers only those.
REFERENCE = "https://terminal.londonstrategicedge.com/releases/reference/cme-leaders.json"
BUNDLED_REFERENCE = Path(__file__).resolve().parents[1] / "ui/static/assets/markets/cme-leaders.json"
MAX_AGE = timedelta(days=7)


def current_snapshot(document, now):
    session = date.fromisoformat(document["session"])
    if not now.date() - MAX_AGE <= session <= now.date():
        raise ValueError("Volume session is out of date")
    rows = document["items"]
    if not isinstance(rows, list) or not 1 <= len(rows) <= 12000:
        raise ValueError("Missing CME contracts")
    result, roots, symbols = [], set(), set()
    for row in rows:
        root, symbol, product = (row[k] for k in ("root", "symbol", "product"))
        month = date.fromisoformat(row["delivery"] + "-01")
        expiry = int(row["expires"])
        if (not all(isinstance(v, str) and 0 < len(v) <= 128 for v in (root, symbol, product))
                or not symbol.isprintable() or symbol in symbols or root in roots or expiry <= 0):
            raise ValueError("Invalid CME contract identity")
        roots.add(root)
        symbols.add(symbol)
        if expiry > now.timestamp():
            result.append({"root": root, "symbol": symbol, "product": product,
                           "name": f"{product} · {month:%b %Y}", "expires": expiry})
    if not result:
        raise ValueError("No unexpired volume leaders")
    revision = hashlib.sha256(json.dumps([session.isoformat(), result], ensure_ascii=False).encode()).hexdigest()[:20]
    return {"session": session.isoformat(), "items": result, "revision": revision}


class CmeLeaders:
    def __init__(self):
        self.lock = asyncio.Lock()
        try:
            self.document = json.loads(BUNDLED_REFERENCE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.document = None
        self.validators = {}
        self.retry_after = 0.0

    async def snapshot(self):
        async with self.lock:
            now = datetime.now(timezone.utc)
            if time.monotonic() >= self.retry_after:
                try:
                    # This public reference contains symbols only. Never send a customer's key to the release host.
                    async with httpx.AsyncClient(timeout=5, trust_env=False) as client:
                        resp = await client.get(REFERENCE, headers={"User-Agent": "lse-terminal/desktop", **self.validators})
                        if resp.status_code != 304 or self.document is None:
                            resp.raise_for_status()
                            document = resp.json()
                            current_snapshot(document, now)
                            self.document = document
                            self.validators = {name: resp.headers[field] for field, name in (
                                ("etag", "If-None-Match"), ("last-modified", "If-Modified-Since")) if resp.headers.get(field)}
                    self.retry_after = time.monotonic() + 300
                except (httpx.HTTPError, KeyError, TypeError, ValueError, OverflowError):
                    self.retry_after = time.monotonic() + (300 if self.document else 15)
            if self.document:
                try:
                    return current_snapshot(self.document, now)
                except (KeyError, TypeError, ValueError, OverflowError):
                    self.document = None
                    self.validators = {}
                    self.retry_after = time.monotonic() + 15
            raise HTTPException(503, "CME volume leaders are unavailable. Retry or browse all contracts.")


def search_leaders(items, query):
    term = query.casefold()
    matches = []
    for index, item in enumerate(items):
        fields = [item[k].casefold() for k in ("symbol", "root", "product", "name")]
        if any(term in f for f in fields):
            rank = 0 if term in fields else 1 if any(f.startswith(term) for f in fields) else 2
            matches.append((rank, index, item))
    return [item for _, _, item in sorted(matches)]
