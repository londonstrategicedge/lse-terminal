"""Massive's live reference catalogue and market-specific price series."""
import asyncio
import math
from urllib.parse import parse_qs, quote, urlsplit

from .base import MarketError, PERIODS, RestSource, frame, window
from .massive_history import MassiveHistory, matches_archive_symbol


class Massive(RestSource):
    name = "massive"
    title = "Massive"
    timeframes = list(PERIODS)

    def __init__(self, key, **kwargs):
        super().__init__("https://api.massive.com", headers={"Authorization": "Bearer " + key}, **kwargs)
        self.history_access = MassiveHistory(self)

    def markets(self, refresh=False):
        def discover():
            def reference(path, params=None):
                try:
                    return self.get(path, params).get("results", [])
                except MarketError as error:
                    if error.status != 403:
                        raise
                    return []

            types = reference("/v3/reference/tickers/types")
            markets = {r["asset_class"] for r in types if r.get("asset_class")}
            # Reference responses list catalogue possibilities. Archive access
            # is checked separately against the protected price endpoints.
            for row in reference("/v3/reference/exchanges"):
                if row.get("asset_class"):
                    markets.add(row["asset_class"])
            unavailable = None
            for market, path, params in (
                ("indices", "/v3/reference/tickers", {"market":"indices", "active":"true", "limit":1}),
                ("futures", "/futures/v1/exchanges", {"limit":1}),
            ):
                try:
                    rows = reference(path, params)
                    if rows and (market == "futures" or any(row.get("market") == "indices" for row in rows)):
                        markets.add(market)
                except MarketError as error:
                    if error.status == 401:
                        raise
                    unavailable = error
            if not markets:
                if unavailable is not None:
                    raise unavailable
                raise MarketError("Massive returned no market catalogue for this key.", 403)
            return [{"id":m,"name":m.upper() if m in ("fx","otc") else m.title()} for m in sorted(markets)]
        return self.cached("markets", 300, discover, refresh)

    @staticmethod
    def cursor(data):
        # Pass only the opaque cursor back to the known vendor endpoint.
        return (parse_qs(urlsplit(data.get("next_url") or "").query).get("cursor") or [""])[0]

    def page(self, market, query, cursor, limit=40, refresh=False):
        self.require_market(market)
        return self.archive_page(market, query, cursor, limit)

    def archive_page(self, market, query, cursor, limit):
        """After an archive access check, browse without querying the public live directory."""
        if market == "futures":
            path, params = "/futures/v1/contracts", {"active":"true"}
            if query:
                params["ticker.gte"] = query.upper()
                params["ticker.lt"] = query.upper() + "\uffff"
        elif market == "options":
            path, params = "/v3/reference/options/contracts", {"expired":"false"}
            if query:
                params["underlying_ticker" if not query.upper().startswith("O:") else "ticker"] = query.upper()
        else:
            path, params = "/v3/reference/tickers", {"active":"true", "market":market, "sort":"ticker", "order":"asc"}
            if query:
                params["search"] = query
        params["limit"] = limit
        if cursor:
            params = {"cursor":cursor}
        data = self.get(path, params)
        return {"items":[{"symbol":r["ticker"],"name":r.get("name") or r.get("product_name") or r.get("underlying_ticker") or r["ticker"]}
                         for r in data.get("results", []) if isinstance(r.get("ticker"), str) and r["ticker"]
                         and (not r.get("market") or r["market"] == market)
                         and matches_archive_symbol(market, r["ticker"])], "next":self.cursor(data)}

    def levels(self, market):
        self.require_market(market)
        return []

    def candles(self, symbol, timeframe, limit=500, start=None, end=None):
        market, ticker = self.split(symbol)
        sec, limit, begin, finish = window(timeframe, limit, start, end)
        if begin >= finish:
            return frame([])
        ticker = quote(ticker, safe="")
        if market == "futures":
            resolution = {"1s":"1sec","30s":"30sec","1m":"1min","5m":"5min","15m":"15min","30m":"30min",
                          "1h":"1hour","4h":"4hour","1d":"1session","1w":"1week"}[timeframe]
            params = {"resolution":resolution, "window_start.gte":int(begin.timestamp()*1e9),
                      "window_start.lt":int(finish.timestamp()*1e9), "sort":"window_start.desc", "limit":limit}
            items = self.get("/futures/v1/aggs/"+ticker, params).get("results", [])
            rows = [(int(x["window_start"])//10**9,x["open"],x["high"],x["low"],x["close"],x.get("volume")) for x in items]
        else:
            unit, multiple = ("week",1) if sec==604800 else ("day",1) if sec==86400 else ("hour",sec//3600) if sec>=3600 else ("minute",sec//60) if sec>=60 else ("second",sec)
            base = f"/v2/aggs/ticker/{ticker}/range/{multiple}/{unit}/{int(begin.timestamp()*1000)}/{int(finish.timestamp()*1000)-1}"
            items = self.get(base, {"sort":"desc","limit":min(50000,(limit+1)*multiple),"adjusted":"true"}).get("results", [])
            rows = [(int(x["t"])//1000,x["o"],x["h"],x["l"],x["c"],x.get("v")) for x in items]
        # Vendor aggregate timestamps identify unique bars for this request.
        by_time = {row[0]: (*row[:5], row[5] if row[5] is not None else 0) for row in rows}
        return frame([by_time[ts] for ts in sorted(by_time)[-limit:]])

    def prices(self, symbols):
        groups = {}
        for full in symbols:
            market, ticker = self.split(full)
            groups.setdefault(market, {})[ticker] = full
        result = []
        for m, names in groups.items():
            if m == "futures":
                # Futures use the futures API, with its own permissions and timestamp conventions.
                for ticker,full in names.items():
                    data=self.get("/futures/v1/trades/"+quote(ticker,safe=""), {"limit":1,"sort":"timestamp.desc"})
                    for row in data.get("results",[])[:1]:
                        if row.get("price") is not None and row.get("timestamp"):
                            result.append({"symbol":full,"price":row["price"],"ts":int(row["timestamp"])/1e9})
                continue
            path = "/v3/snapshot/indices" if m == "indices" else "/v3/snapshot"
            data = self.get(path, {"ticker.any_of":",".join(names), "limit":len(names)})
            for row in data.get("results", []):
                full = names.get(row.get("ticker"))
                if not full:
                    continue
                if row.get("error") and len(names) == 1:
                    raise MarketError("Massive could not provide this snapshot. Check the symbol and your market permissions.")
                snapshot = self.snapshot_price(m, row)
                if snapshot:
                    result.append({"symbol": full, **snapshot})
        return result

    @staticmethod
    def snapshot_price(market, row):
        quote = row.get("last_quote") or {}
        trade = row.get("last_trade") or {}
        session = row.get("session") or {}
        minute = row.get("last_minute") or {}
        if market == "indices":
            choices = [(row.get("value"), row.get("last_updated"))]
        elif market == "fx":
            # Massive builds historical FX bars from bids.
            choices = [(quote.get("bid"), quote.get("last_updated")),
                       (minute.get("close"), minute.get("last_updated")),
                       (session.get("close"), session.get("last_updated"))]
        else:
            # Pair each price with its own update time. A fresh quote or
            # session update does not make the last trade fresh.
            choices = [(trade.get("price"), trade.get("sip_timestamp") or trade.get("last_updated")),
                       (minute.get("close"), minute.get("last_updated")),
                       (session.get("price", session.get("close")), session.get("last_updated")),
                       (row.get("price"), row.get("last_updated"))]
        for price, stamp in choices:
            if isinstance(price, (int, float)) and math.isfinite(price) and isinstance(stamp, int) and stamp > 0:
                output = {"price": price, "ts": stamp / 1e9}
                if market == "fx" and price == quote.get("bid") and stamp == quote.get("last_updated"):
                    ask = quote.get("ask")
                    if isinstance(ask, (int, float)) and math.isfinite(ask) and ask >= price:
                        output.update(bid=price, ask=ask)
                return output
        return None

    async def stream(self, symbols):
        # Snapshot updates do not consume the user's single Massive WebSocket seat.
        last = {}
        while not self.closed:
            rows = await asyncio.to_thread(self.prices, symbols)
            if self.closed:
                return
            for row in rows:
                if row["ts"] > last.get(row["symbol"], 0):
                    last[row["symbol"]] = row["ts"]
                    yield row
            await asyncio.sleep(6)
