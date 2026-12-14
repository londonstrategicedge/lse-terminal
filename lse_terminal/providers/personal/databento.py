"""Databento reference discovery, historical candles and live market-by-order data."""
import asyncio
import json
import re
import sqlite3
import tempfile
import threading
import time
from collections import defaultdict, deque
from contextlib import closing
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

import httpx

from .base import MarketError, PERIODS, RestSource, checked, frame, utc, window


def live_record(r):
    row = dict(price=str(r.price), side=str(r.side), action=str(r.action), size=int(r.size),
               ts_event=str(r.ts_event), flags=int(r.flags), sequence=str(r.sequence))
    if hasattr(r, "order_id"):
        row["order_id"] = str(r.order_id)
    if hasattr(r, "levels"):
        row["levels"] = [{f"{side}_{field}": str(getattr(item, f"{side}_{field}")) if field == "px"
                          else int(getattr(item, f"{side}_{field}")) for side in ("bid", "ask")
                          for field in ("px", "sz", "ct")} for item in r.levels]
    return row


def dataset_name(publishers, dataset):
    """A dataset's name from its publishers' descriptions, never the first of several.

    A feed several venues publish is described once for each ('OPRA - NYSE American Options', 'OPRA - Cboe
    Options', ...). Its name is, in this order: its own venue's plain description ('NYSE Trades' beside
    'FINRA/NYSE TRF'); its own venue's description without ' - Consolidated' ('Databento US Equities Basic');
    the head every description shares ('OPRA', 'Nasdaq Basic'); its code.
    """
    words = [str(p.get("description") or "").strip() for p in publishers]
    words = [text for text in words if text]
    if not words:
        return dataset
    if len(words) == 1:
        return words[0]
    venue = str(dataset).split(".", 1)[0]
    own = [str(p["description"]).strip() for p in publishers if p.get("venue") == venue and p.get("description")]
    for text in own:
        if " - " not in text:
            return text
    for text in own:
        if text.endswith(" - Consolidated"):
            return text.removesuffix(" - Consolidated")
    heads = {text.split(" - ", 1)[0].strip() for text in words}
    if len(heads) == 1 and all(" - " in text for text in words):
        return heads.pop()
    return dataset


_CONTRACT = re.compile(r"([A-Z0-9]+?)([FGHJKMNQUVXZ])(\d{1,2})")


def contract_expiry(symbol, today=None):
    """An outright futures contract's root, year and month from its symbol ('ESZ6' -> ('ES', 2026, 12)), else None.

    One year digit is the first year from this one that ends in it: the vendor's dictionary is of the last few days,
    so a contract in it has not expired in an earlier year.
    """
    match = _CONTRACT.fullmatch(str(symbol or ""))
    if not match:
        return None
    digits = match[3]
    if len(digits) == 2:
        year = 2000 + int(digits)
    else:
        this = (today or datetime.now(timezone.utc).date()).year
        year = this - this % 10 + int(digits)
        if year < this:
            year += 10
    return match[1], year, "FGHJKMNQUVXZ".index(match[2]) + 1


class Databento(RestSource):
    name = "databento"
    title = "Databento"
    timeframes = list(PERIODS)

    def __init__(self, key, **kwargs):
        super().__init__("https://hist.databento.com/v0/", auth=(key, ""), **kwargs)
        self._key = key
        self.allow_metered_history = False
        self._indices = {}
        self._work = tempfile.TemporaryDirectory(prefix="lse-symbols-")
        self._latest = {}
        self._sessions = set()

    def markets(self, refresh=False):
        def discover():
            datasets = self.get("metadata.list_datasets")
            publishers = self.get("metadata.list_publishers")
            result = []
            for ds in datasets:
                pubs = [p for p in publishers if p.get("dataset") == ds]
                result.append({"id": ds, "name": dataset_name(pubs, ds),
                               "venues": sorted({p["venue"] for p in pubs if p.get("venue")})})
            return result
        return self.cached("markets", 300, discover, refresh)

    def schemas(self, market, refresh=False):
        return self.cached(("schemas", market), 300,
                           lambda: self.get("metadata.list_schemas", {"dataset": market}), refresh)

    def levels(self, market):
        self.require_market(market)
        schemas = self.schemas(market)
        return [n for n, schema in ((1, "mbp-1"), (2, "mbp-10"), (3, "mbo")) if schema in schemas]

    def dataset_range(self, market, refresh=False):
        return self.cached(("range", market), 20,
                           lambda: self.get("metadata.get_dataset_range", {"dataset": market}), refresh)

    def symbol_params(self, market):
        bounds = self.dataset_range(market)
        end = min(utc(bounds["end"]), datetime.now(timezone.utc)).date()
        start = end - timedelta(days=4)
        if bounds.get("start"):
            available = utc(bounds["start"])
            first_day = available.date()
            if available.time() != datetime.min.time():
                first_day += timedelta(days=1)
            start = max(start, first_day)
        # Symbology's end_date is midnight UTC. Rounding a partial catalogue
        # day up asks the API for data it has not published, even though a
        # time-series request for part of that day may already succeed.
        if start >= end:
            raise MarketError("The provider has not published a full catalogue day for this dataset.", 404)
        return {"dataset":market, "start_date":start.isoformat(), "end_date":end.isoformat(),
                "symbols":"ALL_SYMBOLS", "stype_in":"raw_symbol", "stype_out":"instrument_id"}

    def _post_json(self, path, data, **json_options):
        try:
            response = self.http.post(path, data=data)
            checked(response)
            return response.json(**json_options)
        except (httpx.HTTPError, ValueError) as exc:
            if isinstance(exc, MarketError):
                raise
            raise MarketError("The provider could not complete the request. Try again.", 502) from None

    def _index(self, market, slot):
        # Stream the vendor dictionary with bounded memory, including large options chains.
        path = Path(self._work.name) / (str(time.monotonic_ns()) + ".db")
        try:
            import ijson
            params = self.symbol_params(market)
            with closing(sqlite3.connect(path)) as db, db, self.http.stream("POST", "symbology.resolve", data=params, timeout=120) as res:
                if res.status_code == 422:
                    res.read()
                    detail = res.json().get("detail", {})
                    if isinstance(detail,dict) and detail.get("case") == "symbology_all_symbols_with_incompatible_dataset":
                        slot["per_product"] = True
                        return
                checked(res)
                db.execute("CREATE TABLE listings (symbol TEXT PRIMARY KEY COLLATE BINARY) WITHOUT ROWID")
                parser = ijson.sendable_list()
                coro = ijson.kvitems_coro(parser, "result")
                for chunk in res.iter_bytes(65536):
                    if self.closed:
                        return
                    coro.send(chunk)
                    db.executemany("INSERT OR IGNORE INTO listings VALUES (?)", ((sym,) for sym, intervals in parser if intervals))
                    del parser[:]
                coro.close()
                if parser:
                    db.executemany("INSERT OR IGNORE INTO listings VALUES (?)", ((sym,) for sym, intervals in parser if intervals))
                db.execute("CREATE INDEX prefixes ON listings(symbol COLLATE NOCASE)")
            with self._lock:
                old = slot.get("path")
                slot.update(path=path, ready=time.monotonic(), error="")
                if old:
                    old.unlink(missing_ok=True)
        except (OSError, ValueError, sqlite3.Error, RuntimeError) as exc:
            slot["error"] = str(exc) if isinstance(exc, MarketError) else "Could not index the provider’s symbols. Refresh to retry."
        except Exception:
            slot["error"] = "Could not download this symbol directory. Refresh to retry."
        finally:
            if slot.get("path") != path:
                path.unlink(missing_ok=True)
            with self._lock:
                slot["busy"] = False
                if self.closed and not any(item.get("busy") for item in self._indices.values()):
                    self._work.cleanup()

    def product_page(self, market, query, cursor, limit, refresh):
        term = query.strip()
        if not term:
            return {"items":[], "next":"", "message":"Search this dataset by product, underlying or contract, for example GC or ESZ6."}

        def fetch():
            params = self.symbol_params(market)

            def resolve(symbols, stype_in, stype_out):
                result = self._post_json("symbology.resolve", dict(
                    params, symbols=",".join(symbols), stype_in=stype_in, stype_out=stype_out))
                return result.get("result", {})

            # Dated contracts and publisher-specific spellings are raw symbols.
            # Try the supplied spelling first, then the usual uppercase aid.
            names = {name for name, matches in resolve([term], "raw_symbol", "instrument_id").items() if matches}
            upper = term.upper()
            if not names and upper != term:
                names.update(name for name, matches in resolve([upper], "raw_symbol", "instrument_id").items() if matches)
            if re.fullmatch(r"[A-Z0-9]+\.(FUT|OPT)", upper):
                parents = [upper]
            elif re.fullmatch(r"[A-Z0-9]+", upper):
                root = re.sub(r"[FGHJKMNQUVXZ]\d{1,4}$", "", upper) or upper
                parents = [root + ".FUT", root + ".OPT"]
            else:
                parents = []

            # Resolve returns input symbols as keys and output symbols in
            # interval 's' fields. Parents point to numeric instrument IDs.
            if parents:
                def interval(row):
                    return row.get("d0") or params["start_date"], row.get("d1") or params["end_date"]

                parent_spans = defaultdict(list)
                parent_mappings = resolve(parents, "parent", "instrument_id")
                for key, mappings in parent_mappings.items():
                    if key not in parents:
                        # The vendor answers a parent with its contracts' own symbols as the keys (read 2026-12-09:
                        # 46 for ES.FUT, 9,259 for ES.OPT). They are the names: asking the 9,305 numbers back, 500
                        # at a time, was nineteen more calls and half a minute before a first search of ES showed.
                        if mappings and isinstance(key, str) and key:
                            names.add(key)
                        continue
                    for mapping in mappings:
                        ident = str(mapping.get("s", ""))
                        if ident.isascii() and ident.isdigit():
                            parent_spans[ident].append(interval(mapping))
                ids = sorted(parent_spans)
                for offset in range(0, len(ids), 500):
                    contracts = resolve(ids[offset:offset+500], "instrument_id", "raw_symbol")
                    for ident, mappings in contracts.items():
                        for mapping in mappings:
                            name = mapping.get("s")
                            first, last = interval(mapping)
                            # An instrument ID can identify another contract on
                            # a date outside the parent mapping's interval.
                            if isinstance(name, str) and name and any(
                                first < end and start < last for start, end in parent_spans.get(ident, ())
                            ):
                                names.add(name)
            def order(name):
                # What was typed first; then the outright contracts, the nearest expiry first; then the spreads, the
                # options, and the exchange's user-defined strategies last.
                expiry = contract_expiry(name)
                kind = 0 if expiry else 3 if name.startswith("UD:") else 2 if " " in name else 1
                return (name != term, name.upper() != upper, kind, expiry[1:] if expiry else (0, 0), name)

            return sorted(names, key=order)

        names = self.cached(("parent", market, term), 300, fetch, refresh)
        start = int(cursor or 0)
        if start < 0:
            raise MarketError("Invalid catalogue page.")
        return {"items": [{"symbol": s, "name": s} for s in names[start:start+limit]],
                "next": str(start+limit) if len(names) > start+limit else ""}

    def page(self, market, query, cursor, limit=40, refresh=False):
        self.require_market(market)
        prior = self._indices.get(market,{})
        if prior.get("per_product"):
            return self.product_page(market,query,cursor,limit,refresh)
        with self._lock:
            slot = self._indices.setdefault(market, {})
            stale = time.monotonic() - slot.get("ready", 0) > 900
            if not slot.get("busy") and (refresh or (not slot.get("error") and (not slot.get("path") or stale))):
                slot.update(busy=True, error="")
                threading.Thread(target=self._index, args=(market,slot), daemon=True).start()
            if not slot.get("path"):
                if slot.get("per_product"):
                    return {"items":[],"next":"","loading":True}
                if slot.get("error"):
                    raise MarketError(slot["error"])
                return {"items":[], "next":"", "loading":True}
            offset = int(cursor or 0)
            if offset < 0 or offset > 100000000:
                raise MarketError("Invalid catalogue page.")
            with closing(sqlite3.connect(slot["path"])) as db:
                term = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
                names = [r[0] for r in db.execute("SELECT symbol FROM listings WHERE symbol LIKE ? ESCAPE '\\' "
                         "ORDER BY symbol COLLATE NOCASE,symbol LIMIT ? OFFSET ?", (term,limit+1,offset))]
        return {"items":[{"symbol":s,"name":s} for s in names[:limit]], "next":str(offset+limit) if len(names)>limit else "",
                "refreshing":slot.get("busy",False), "message":slot.get("error","")}

    def symbols(self, market):
        """The dataset's whole dictionary as the last index read it, sorted, or None where there is none to hand
        (not indexed yet, or a dataset the vendor resolves by product only). Never starts a read of the vendor."""
        with self._lock:
            slot = self._indices.get(market) or {}
            path = slot.get("path")
            if not path or slot.get("per_product"):
                return None
            if slot.get("names_of") == path:
                return slot["names"]
            try:
                with closing(sqlite3.connect(path)) as db:
                    names = [row[0] for row in db.execute("SELECT symbol FROM listings ORDER BY symbol COLLATE NOCASE,symbol")]
            except sqlite3.Error:
                return None
            slot.update(names=names, names_of=path)
            return names

    def historical_page(self, market, query, cursor, limit):
        if market != "OPRA.PILLAR":
            return self.page(market, query, cursor, limit)
        self.require_market(market)
        term = query.strip().upper()
        match = re.fullmatch(r"[A-Z0-9]{1,6} {0,5}(\d{6})[CP]\d{8}", term)
        if not match or len(term) != 21:
            return {"items": [], "next": "", "message":
                    "Enter the exact 21-character OCC option symbol, including spaces in its root."}
        if cursor:
            return {"items": [], "next": ""}
        try:
            expiry = datetime.strptime(match[1], "%y%m%d").date()
        except ValueError:
            raise MarketError("The option symbol has an invalid expiration date.") from None

        def resolve():
            bounds = self.dataset_range(market)
            first = utc(bounds["start"])
            start = first.date()
            if first.time() != datetime.min.time():
                start += timedelta(days=1)
            end = min(utc(bounds["end"]).date(), datetime.now(timezone.utc).date(), expiry + timedelta(days=1))
            start = max(start, end - timedelta(days=7))
            if start >= end:
                return {"items": [], "next": "", "message":
                        "No complete catalogue dates are available for this option on the connected key."}
            result = self._post_json("symbology.resolve", {
                "dataset": market, "symbols": term, "stype_in": "raw_symbol", "stype_out": "instrument_id",
                "start_date": start.isoformat(), "end_date": end.isoformat(),
            }).get("result", {})
            return {"items": [{"symbol": term, "name": term}] if result.get(term) else [], "next": ""}

        return self.cached(("archive-occ", term), 60, resolve)

    def candles(self, symbol, timeframe, limit=500, start=None, end=None):
        market, ticker = self.split(symbol)
        periods = ((86400,"ohlcv-1d"),(3600,"ohlcv-1h"),(60,"ohlcv-1m"),(1,"ohlcv-1s"))
        base, schema = next(((s,n) for s,n in periods if PERIODS.get(timeframe,0)>=s and n in self.schemas(market)), (0,""))
        if not schema:
            raise MarketError("This dataset has no candles at this interval.")
        dates = self.dataset_range(market)
        available = dates.get("schema", {}).get(schema, dates)
        latest = min(utc(available["end"]), datetime.now(timezone.utc))
        seconds, limit, begin, finish = window(timeframe, limit, start, end, latest)
        begin = max(begin, utc(available["start"]), finish-timedelta(seconds=base*47000))
        if begin >= finish:
            return frame([])
        args = {"dataset":market,"symbols":ticker,"stype_in":"raw_symbol","schema":schema,
                "start":begin.isoformat(),"end":finish.isoformat()}
        args["stype_out"] = "instrument_id"
        if not self.allow_metered_history:
            quote = self._post_json("metadata.get_cost", args)
            try:
                cost = Decimal(str(quote))
            except InvalidOperation:
                raise MarketError("Databento could not confirm that this history is included.", 502) from None
            if cost != 0:
                raise MarketError("Databento quotes a usage fee for this history. Enable paid history in this connection or choose an included range.", 402)

        # Preserve the raw symbol (including case), and send the same dataset
        # and bounded range as the cost check. Only read this history once.
        records = set()
        try:
            with self.http.stream("POST", "timeseries.get_range",
                                  data=dict(args, encoding="json", compression="none",
                                            pretty_px="false", pretty_ts="false")) as response:
                checked(response)
                for line in response.iter_lines():
                    if not line:
                        continue
                    row = json.loads(line)
                    head = row["hd"]
                    ts = int(head["ts_event"]) // 10**9
                    price = tuple(int(row[k]) for k in ("open", "high", "low", "close"))
                    if all(abs(v) < 9223372036854775807 for v in price):
                        records.add((ts, int(head["publisher_id"]), int(head["instrument_id"]), *price, int(row["volume"])))
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
            if isinstance(exc, MarketError):
                raise
            raise MarketError("Databento could not return this candle history.", 502) from None

        bars = {}
        anchor = 345600 if seconds == 604800 else 0  # Monday UTC for weekly bars.
        for ts, _, _, op, hi, lo, cl, volume in sorted(records):
            bucket = (ts-anchor)//seconds*seconds+anchor
            op, hi, lo, cl = (v / 1e9 for v in (op, hi, lo, cl))
            if bucket in bars:
                bar = bars[bucket]
                bar[2] = max(bar[2], hi)
                bar[3] = min(bar[3], lo)
                bar[4] = cl
                bar[5] += volume
            else:
                bars[bucket] = [bucket, op, hi, lo, cl, volume]
        return frame(list(bars.values())[-limit:])

    async def records(self, market, schema, symbols, snapshot=False):
        import databento as db
        client = db.Live(key=self._key, heartbeat_interval_s=5)
        with self._lock:
            if self.closed:
                raise MarketError("This data connection was closed.")
            self._sessions.add(client)
        try:
            await asyncio.to_thread(client.subscribe, market, schema, symbols, stype_in="raw_symbol", snapshot=snapshot)
            async for record in client:
                if self.closed:
                    return
                if type(record).__name__ == "ErrorMsg":
                    code = getattr(record, "code", "")
                    code = str(getattr(code, "name", code)).lower()
                    if "symbol_resolution" in code:
                        raise MarketError("Databento could not find this symbol in the selected live dataset.")
                    raise MarketError("Databento declined this live subscription. Check your live dataset license.")
                yield record
        except Exception as exc:
            if isinstance(exc, MarketError):
                raise
            reason = str(exc).lower()
            if any(word in reason for word in ("license", "permission", "entitle", "auth", "denied")):
                raise MarketError("Databento declined this live subscription. Check your live dataset license.") from None
            raise MarketError("The Databento live connection ended. Reconnect to request a new snapshot.") from None
        finally:
            with self._lock:
                self._sessions.discard(client)
            if client.is_connected():
                client.terminate()

    async def book(self, market, ticker, level):
        schema = {1:"mbp-1",2:"mbp-10",3:"mbo"}[level]
        ready = False
        seq = 0
        rows = []
        yield {"type":"snapshot_begin", "epoch":1}
        async for r in self.records(market, schema, [ticker], snapshot=level==3):
            if type(r).__name__ not in ("MBOMsg","MBP1Msg","MBP10Msg"):
                continue
            row = live_record(r)
            if not ready:
                if level == 3:
                    rows.append(row)
                    if len(rows) >= 250 or r.flags & 128:
                        yield {"type":"snapshot_orders", "orders":rows}
                        rows = []
                    if not (r.flags & 128):
                        continue
                else:
                    yield {"type":"snapshot_book","record":row}
                yield {"type":"snapshot_end","sequence":0}
                ready = True
            else:
                seq += 1
                yield {"type":{1:"mbp1",2:"mbp10",3:"mbo"}[level],"sequence":seq,"record":row}

    def prices(self, symbols):
        with self._lock:
            return [self._latest[s] for s in symbols if s in self._latest]

    async def stream(self, symbols):
        if not symbols:
            return
        market, ticker = await asyncio.to_thread(self.split, symbols[0])
        # Each chart socket is scoped to one exact dataset and raw symbol.
        seen = set()
        order = deque()
        async for r in self.records(market, "trades", [ticker]):
            if type(r).__name__ != "TradeMsg" or abs(r.price) >= 9223372036854775807 or r.ts_event <= 0:
                continue
            identity = (r.publisher_id, r.instrument_id, r.sequence, r.ts_event, r.price, r.size)
            if identity in seen:
                continue
            seen.add(identity)
            order.append(identity)
            if len(order) > 4096:
                seen.remove(order.popleft())
            row = {"symbol": symbols[0], "price": r.price / 1e9, "ts": r.ts_event / 1e9, "volume": r.size}
            with self._lock:
                previous = self._latest.get(symbols[0])
                if previous is None or row["ts"] >= previous["ts"]:
                    self._latest[symbols[0]] = row
            yield row

    def close(self):
        super().close()
        with self._lock:
            sessions = tuple(self._sessions)
            self._key = ""
        for client in sessions:
            if client.is_connected():
                client.terminate()
        with self._lock:
            if not any(item.get("busy") for item in self._indices.values()):
                self._work.cleanup()
