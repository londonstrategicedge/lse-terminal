"""Visible exchange quotes from the opening snapshot of one Level 1 subscription."""
import asyncio
from collections import deque
import json
import time

from websockets.exceptions import ConnectionClosed, InvalidHandshake


def quote(symbol, record):
    """Prefer the displayed bid, then an offer or an actual trade on a one-sided market."""
    row = {"symbol": symbol, "quote_state": "empty"}
    stamp = record.get("ts_event")
    if stamp is None or not 0 < int(stamp) < 2**63:
        return row
    levels = record.get("levels") or [{}]
    top = levels[0]

    def price(value):
        return int(value) / 1e9 if value is not None and abs(int(value)) < 2**63 - 1 else None

    bid = price(top.get("bid_px")) if top.get("bid_sz") else None
    ask = price(top.get("ask_px")) if top.get("ask_sz") else None
    trade = price(record.get("price")) if record.get("action") == "T" else None
    for kind, value in (("bid", bid), ("ask", ask), ("trade", trade)):
        if value is not None:
            row.update(quote_state="quoted", quote_kind=kind, price=value, bid=bid, ask=ask, ts=int(stamp) / 1e9)
            break
    return row


class QuoteBoard:
    def __init__(self, connect):
        self.connect = connect
        self.identity = None
        self.unavailable = {}

    async def _snapshot(self, market, key, names, output):
        async with self.connect(market, key) as feed:
            await feed.send(json.dumps({"op": "subscribe", "symbols": list(names), "level": 1, "encoding": "json"}))
            pending = set(names)
            staged = {}
            while pending:
                msg = json.loads(await feed.recv())
                name = msg.get("symbol")
                if name not in pending:
                    continue
                if msg["type"] == "snapshot_book":
                    staged[name] = quote(names[name], msg["record"])
                elif msg["type"] == "snapshot_end":
                    output[names[name]] = staged.get(name, {"symbol": names[name], "quote_state": "empty"})
                    pending.remove(name)

    async def read(self, market, key, names, identity):
        if identity != self.identity:
            self.identity = identity
            self.unavailable = {}
        # Some contracts can be charted from the archive after they leave the live directory.
        # Cache only explicit, named refusals and bind the cache to the connected account.
        excluded = self.unavailable
        now = time.monotonic()
        for item, expiry in list(excluded.items()):
            if expiry <= now:
                excluded.pop(item, None)
        output = {full: {"symbol": full, "quote_state": "unlisted" if (market, name) in excluded else "retry"}
                  for name, full in names.items()}
        groups = deque([[s for s in names if (market, s) not in excluded]])

        async def collect():
            while groups:
                group = groups.popleft()
                if not group:
                    continue
                try:
                    await self._snapshot(market, key, {s: names[s] for s in group}, output)
                except ConnectionClosed as exc:
                    close = exc.rcvd
                    reason = close.reason if close else ""
                    message, _, name = reason.partition(": ")
                    if close and close.code == 1008 and message in ("symbol unavailable", "symbol unavailable at Level 1") and name in group:
                        if len(excluded) >= 512:
                            excluded.pop(next(iter(excluded)))
                        excluded[market, name] = time.monotonic() + 300
                        output[names[name]]["quote_state"] = "unlisted"
                        groups.appendleft([s for s in group if s != name])
                    elif close and close.code == 1013 and len(group) > 1:
                        # A contract can be waiting for its opening book. Keep its neighbors usable.
                        half = len(group) // 2
                        groups.extend((group[:half], group[half:]))
                    elif "limit" in reason or "cap" in reason or "at most" in reason:
                        for s in group:
                            output[names[s]]["quote_state"] = "limit"
                        return
                except (InvalidHandshake, OSError, ValueError, KeyError, TypeError):
                    return
        try:
            await asyncio.wait_for(collect(), timeout=5)
        except (TimeoutError, asyncio.TimeoutError):
            pass
        return list(output.values())
