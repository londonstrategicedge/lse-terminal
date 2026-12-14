"""What an agent's download tool settles for itself when the person did not say it.

In the import window a person presses an instrument and gets 1h candles of its last 90 days unless they choose
otherwise. An agent asked to "pull some EUR/USD" is given the same choices here, so that it downloads and says what it
saved. Nothing here invents an instrument: a symbol is matched to exactly one listing, or its nearest listings are
handed back for the agent to choose from.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
import difflib
from functools import lru_cache
import re
import time
from urllib.parse import quote

from fastapi import HTTPException

from .import_identity import FX_CODES, _compact, catalogue_query
from .market_directory import _listings, search as charted_search

DEFAULT_DAYS = 90     # the import window's own "90 days"
CALENDAR_AHEAD = 30   # and, for the economic calendar alone, this many days to come
WAIT_SECONDS = 50     # one call waits this long for its download, then answers "still running"
EMPTY_DAYS = 7        # "the latest day" of event-level data is looked for this many days back
BUSY_SECONDS = 40     # and this long for a download already running, before it says one is
FOLDERS = {"polymarket": "Polymarket", "massive": "Massive", "databento": "Databento"}
# Event-level data is large: a day of it where candles get ninety. A series is small: ten years of it, or all
# the plan includes.
EVENTS = {"tick", "trades", "quotes", "orders", "book"}
SERIES_DAYS = 3653
CATEGORIES = {"Forex": "forex", "Crypto": "crypto", "Futures": "futures", "Commodities": "commodities",
              "Indices": "indices", "Volatility": "indices", "ETFs": "us_stocks"}
SUFFIXES = {".F": "futures", ".IDX": "indices", ".UK": "uk_stocks", ".CA": "ca_stocks", ".EU": "eu_stocks"}
OPTION = re.compile(r"[A-Z0-9.]{1,6} *\d{6}[CP]\d{8}")
# A symbol with no dataset named is looked for among the markets and, because a yield and a future can carry one
# symbol (US10Y), among the government yields too.
ALSO_SEARCHED = ("macro:yield",)
YIELDISH = re.compile(r"\b(?:yields?|bonds?|treasur(?:y|ies)|gilts?|bunds?|[a-z]{2}\d{1,2}[ym]|\d{1,2}[ -]?(?:y|yr|yrs|year|years|month|months)\b)", re.I)
# A key has a number of requests a minute (sixty on the free plan). The overview and a directory lookup are
# remembered this long, so an agent that searches and then downloads does not ask twice; and a lookup refused
# for that minute's allowance is asked again a little later, never read as "no such instrument".
KEEP_SECONDS = 120
# The engine's refusal of a start before the plan's first day (lse_global_import.history_problem) names that day.
PLAN_BEGINS = re.compile(r"The first eligible date is (\d{4}-\d{2}-\d{2}) UTC")
# and its refusal of dates outside a series' own days (macro_import.prepare) names the first and the last of them.
HAS_DAYS = re.compile(r"Choose available dates between (\d{4}-\d{2}-\d{2}) and (\d{4}-\d{2}-\d{2}), inclusive\.")
# A connected vendor's archive ends at an instant of its own, some minutes or hours behind the clock, so "the last 30
# days" to today reaches past it (the engine's words: engine/personal_import.py, `prepare`).
ARCHIVE_SPAN = re.compile(r"outside the Databento archive\. Available (\S+) to (\S+) \(exclusive\)")
RETRY_SECONDS = 4
_kept = {}
LIBRARY = ("Saved in the person's data library: listed under DATA in the WORKSPACE tab and under MY DATA, "
           "and read by a script under its dataset name. Say what was saved in one sentence.")


@lru_cache(maxsize=1)
def _charted():
    """Each symbol as the Terminal's charts write it, with the markets that list it."""
    found = {}
    for row in _listings():
        market = row.get("listing_market") or CATEGORIES.get(row.get("category"))
        if market:
            found.setdefault(row["symbol"].upper(), []).append(market)
    return found


@lru_cache(maxsize=1)
def _charted_names():
    return {row["symbol"].upper(): (row["symbol"], row.get("name")) for row in reversed(_listings())}


# Words that say what kind of thing is wanted and are in few listings' names: "tesla stock", "S&P 500 index".
KIND_WORDS = re.compile(r"\b(?:index|indices|indexes|futures?|stocks?|shares?|prices?|candles?|history|data|spot|cash|the|of)\b", re.I)


def _named(query):
    """The charts' listings a query names: as it is written, then without the words that only say a kind of thing."""
    named = charted_search(query, None)
    plain = " ".join(KIND_WORDS.sub(" ", query).split())
    if plain and plain.casefold() != query.strip().casefold():
        seen = {id(row) for row in named}
        named = named + [row for row in charted_search(plain, None) if id(row) not in seen]
    return named


def _spelled_like(symbol, most=6):
    """The charts' symbols nearest in spelling to one that names nothing (SPX500 where the charts write SP500.F)."""
    found = []
    for near in difflib.get_close_matches(symbol.strip().upper(), list(_charted()), n=most, cutoff=0.6):
        written, name = _charted_names()[near]
        found += [{"dataset": "market:" + market, "symbol": written, "name": name} for market in _charted()[near]]
    return found


def markets(overview):
    """The Global Markets datasets of instruments, in the window's order."""
    info = (overview.get("meta") or {}).get("dataset_info") or {}
    return [name for name, row in info.items() if isinstance(row, dict) and row.get("kind") == "market"]


def likely(symbol, offered=None):
    """The datasets a symbol's spelling points to, the likeliest first (among `offered`, when that is known)."""
    upper = symbol.strip().upper()
    if OPTION.fullmatch(upper):
        return [name for name in (offered if offered is not None else ["market:us_options"]) if name == "market:us_options"]
    natives = list(_charted().get(upper, ()))
    pair = re.fullmatch(r"([A-Z]{3})[ /_\-]?([A-Z]{3})", upper)
    if pair and pair[1] in FX_CODES and pair[2] in FX_CODES:
        natives.append("forex")
    natives += [native for suffix, native in SUFFIXES.items() if upper.endswith(suffix)]
    if re.fullmatch(r"[A-Z0-9]{2,10}[/_\-]?USDT?", upper):
        natives.append("crypto")
    return list(dict.fromkeys("market:" + native for native in natives
                              if offered is None or "market:" + native in offered))


def same_instrument(native, row, asked):
    """Whether a directory row is the instrument asked for, by symbol and by the spellings the charts use."""
    symbol = str(row.get("symbol") or "")
    if not symbol or not asked.strip():
        return False
    spellings = {asked.strip().upper(), catalogue_query(native, asked).upper()}
    if symbol.upper() in spellings or str(row.get("ticker") or symbol).upper() in spellings:
        return True
    squeezed = {_compact(spelling) for spelling in spellings}
    if native == "forex":
        return len(_compact(symbol)) == 6 and _compact(symbol) in squeezed
    if native == "crypto":      # the charts write BTC/USD where the archive lists BTCUSDT
        return _compact(symbol) in squeezed | {name + "t" for name in squeezed}
    return False


def brief(dataset, row):
    """A directory row as an agent needs it: every field that identifies it and its span, without the pictures."""
    kept = {"dataset": dataset}
    for name, value in row.items():
        if name in ("photo", "availability") or value in (None, "") or (name == "ticker" and value == row.get("symbol")):
            continue
        kept[name] = value
    return kept


def window(start, end, row, earliest, today, product="candles"):
    """The dates of a download: what was given, else the last ninety days the instrument has (one day of events,
    ten years of a series)."""
    start, end = (str(value or "").strip() for value in (start, end))
    if start and end:
        return start, end
    if len(start) > 10 or len(end) > 10:
        raise HTTPException(400, "Give both UTC timestamps, or dates in YYYY-MM-DD.")
    day = lambda value: str(value or "")[:10]
    last = min(filter(None, [day(row.get("last_tick") or row.get("last")), today.isoformat()]))
    if not end:
        end = last if not start or start <= last else today.isoformat()
    if not start:
        days = 1 if product in EVENTS else SERIES_DAYS if product == "series" else DEFAULT_DAYS
        start = (date.fromisoformat(end) - timedelta(days=days - 1)).isoformat()
        first = max(filter(None, [day(row.get("first_tick") or row.get("first")), day(earliest)]), default="")
        if first and start < first <= end:
            start = first
    return start, end


def calendar_window(start, end, row=None, earliest="", today=None, product="events"):
    """The economic calendar holds what is to come as well: with no dates, the last ninety days and the next thirty;
    with one, a span from it that the calendar accepts (a year at most)."""
    start, end = (str(value or "").strip()[:10] for value in (start, end))
    if not end:
        end = min(date.fromisoformat(start) + timedelta(days=365), today + timedelta(days=CALENDAR_AHEAD)).isoformat() \
            if start else (today + timedelta(days=CALENDAR_AHEAD)).isoformat()
        if start and end < start:
            end = (date.fromisoformat(start) + timedelta(days=CALENDAR_AHEAD)).isoformat()
    if not start:
        start = (min(date.fromisoformat(end), today) - timedelta(days=DEFAULT_DAYS)).isoformat()
    date.fromisoformat(start), date.fromisoformat(end)
    return start, end


class Reads:
    """The engine's import routes as one call of the tool reads them: an answer of the last two minutes is not asked
    for again, and a read refused for the minute's allowance is asked again until `until`."""

    def __init__(self, call, account, until, sleep, clock):
        self.call, self.account, self.until, self.sleep, self.clock = call, account, until, sleep, clock

    def __call__(self, path, query):
        name = (self.account, path, tuple(sorted(query.items())))
        held = _kept.get(name)
        if held and self.clock() - held[0] < KEEP_SECONDS:
            return held[1]
        while True:
            try:
                answer = self.call(path, query)
                break
            except HTTPException as problem:
                if problem.status_code != 429 or self.clock() + RETRY_SECONDS >= self.until:
                    raise
                self.sleep(RETRY_SECONDS)
        for old in [key for key, (when, _) in _kept.items() if self.clock() - when >= KEEP_SECONDS]:
            _kept.pop(old, None)
        _kept[name] = (self.clock(), answer)
        return answer

    def rows(self, source, dataset, query, limit=8, **more):
        """A dataset's directory rows for a query; none when this key does not have the dataset."""
        try:
            return self("/catalog", {"source": source, "dataset": dataset, "query": query, "limit": limit,
                                     **{name: value for name, value in more.items() if value}})
        except HTTPException as problem:
            if problem.status_code in (403, 404):
                return {"rows": []}
            raise


def _find(read, symbol, pair_id, places, together=False):
    """The listings a symbol names in these datasets, and the nearest when none is exact. One after another, ending at
    the first that holds exactly one (the places a spelling points to); or all of them `together`."""
    def look(dataset):
        native = dataset.partition(":")[2]
        rows = read.rows("lse", dataset, symbol).get("rows") or []
        exact = [row for row in rows if same_instrument(native, row, symbol)
                 and (not pair_id or str(row.get("pair_id") or "") == pair_id)]
        return [(dataset, row) for row in exact], [(dataset, row) for row in rows[:3]]

    exact, near = [], []
    if together and places:
        with ThreadPoolExecutor(max_workers=4) as pool:
            for found, close in pool.map(look, places):
                exact += found
                near += close
        return exact, near
    for dataset in places:
        found, close = look(dataset)
        if len(found) == 1:
            return found, near + close
        exact += found
        near += close
    return exact, near


def _words(text):
    return [word for word in re.split(r"[^A-Za-z0-9]+", text.lower()) if word]


def _series(read, dataset, query, limit=30, **more):
    """A series dataset searched in plain words. The archive names a series its own short way ("US 10Y government bond
    yield"), so words that find nothing ("US 10 year") are tried in that spelling, then one at a time."""
    found = read.rows("lse", dataset, query, limit, **more)
    if found.get("rows") or len(_words(query)) < 2:
        return found
    short = re.sub(r"(\d+)[ -]*(?:years?|yrs?)\b", r"\1Y", query, flags=re.I)
    short = re.sub(r"(\d+)[ -]*(?:months?|mths?)\b", r"\1M", short, flags=re.I)
    tries = ([short] if short != query else []) + [word for word in sorted(_words(short), key=len, reverse=True)
                                                    if len(word) > 2 or any(ch.isdigit() for ch in word)][:3]
    wanted = _words(short)
    best = None
    for attempt in dict.fromkeys(tries):
        rows = read.rows("lse", dataset, attempt, 60).get("rows") or []
        whole = [row for row in rows
                 if all(word in _words(" ".join(str(row.get(name) or "") for name in ("symbol", "name", "country")))
                        or word in str(row.get("symbol") or "").lower() for word in wanted)]
        if whole:
            return {"rows": whole[:limit], "total": len(whole), "next": None}
        if rows and best is None:
            best = (attempt, rows)
    if best:
        return {"rows": best[1][:limit], "total": len(best[1]), "next": None,
                "note": f"No series holds all of those words. These hold \"{best[0]}\"."}
    return found


def _span(entry):
    """The days a saved dataset was asked for. The calendar keeps its dates as instants, the end one not included:
    midnight after the last day is said as that last day."""
    start, end = str(entry.get("requested_start") or ""), str(entry.get("requested_end") or "")
    try:
        if len(start) > 10 and datetime.fromisoformat(start).time() == datetime.min.time():
            start = start[:10]
        if len(end) > 10 and entry.get("requested_end_inclusive") is False:
            last = datetime.fromisoformat(end)
            if last.time() == datetime.min.time():
                end = (last - timedelta(days=1)).date().isoformat()
    except ValueError:
        pass
    return start, end


def _report(job, job_id, saved_path, chosen=None):
    status = job.get("status")
    out = {"job_id": job_id, "status": status}
    entry = job.get("entry") or {}
    if status == "done":
        start, end = _span(entry)
        out["saved"] = {name: value for name, value in {
            "dataset_name": entry.get("symbol"), "instrument": entry.get("source_symbol") or job.get("symbol"),
            "rows": entry.get("rows", job.get("rows")), "kind": entry.get("kind"), "timeframe": entry.get("timeframe"),
            "from": start, "to": end,
            "folder": "My Data / " + entry["folder"] if entry.get("folder") else None,
            "file": saved_path(entry["file"]) if entry.get("file") else None}.items() if value not in (None, "")}
        out["note"] = LIBRARY
    elif status == "saved":
        out["path"] = job.get("path")
    elif status == "failed":
        out["error"] = job.get("error") or "The download failed."
        if job.get("error_status"):
            out["error_status"] = job["error_status"]
        if job.get("error_status") == 402:
            out["note"] = ("The vendor charges for this download. The person approves the quoted amount "
                           "themselves in the import window (My Data, Import market data); tell them the amount.")
    else:
        out["detail"] = job.get("detail") or status
        out["note"] = ("Still downloading. It finishes on its own and then appears under DATA, and the Terminal "
                       "says so in this chat when it lands: tell the person it is on its way and what it is. "
                       "Do not wait for it; call again with this job_id only if they ask how it stands.")
    if chosen:
        out["chosen"] = chosen
    return out


def _watch(call, job_id, saved_path, wait, sleep, clock, chosen=None, progress=None):
    until, pause, said = clock() + wait, 0.4, None
    while True:
        job = call("/import/" + quote(job_id, safe=""))
        if progress and job.get("detail") and job.get("detail") != said:
            said = job["detail"]
            progress(job_id, job)
        if job.get("status") in ("done", "saved", "failed") or clock() >= until:
            return _report(job, job_id, saved_path, chosen)
        sleep(pause)        # most downloads are done within a few seconds: looked at soon, then once a second
        pause = min(1.0, pause + 0.2)


def _offers(read, source, dataset):
    """action=discover. For Global Markets with no dataset named: what there is to download, in a few lines a dataset
    (the whole overview is what the import window draws itself from, twenty thousand characters of it)."""
    found = read("", {"source": source, "dataset": dataset})
    meta = found.get("meta") if isinstance(found, dict) else None
    if source != "lse" or dataset or not isinstance(meta, dict) or not isinstance(meta.get("dataset_info"), dict):
        return found
    info, groups = meta["dataset_info"], []
    whole = meta.get("archive_products") or {}       # a dataset with no directory of its own: the economic calendar
    for title, names in meta.get("groups") or []:
        sets = []
        for name in names:
            row = info.get(name)
            if not isinstance(row, dict):
                if name in whole:
                    sets.append({"dataset": name, "products": list(whole[name])})
                continue        # else the charts' older symbol classes: the market datasets hold the same instruments
            entry = {"dataset": name, "name": row.get("name") or name}
            products = [item.get("id") for item in row.get("products") or [] if item.get("id")]
            if products and products != ["reference"]:
                entry["products"] = products
            for key in ("first", "last", "first_tick", "last_tick"):
                if row.get(key):
                    entry[key.partition("_")[0]] = str(row[key])[:10]
            for key in ("rows", "series", "pairs"):
                if row.get(key):
                    entry[key] = row[key]
            sets.append(entry)
        if sets:
            groups.append({"group": title, "datasets": sets})
    usage = found.get("usage") or {}
    return {"source": "lse", "groups": groups,
            "candle_timeframes": meta.get("timeframes") or [],
            "plan": {name: value for name, value in (("name", usage.get("plan")), ("history_from", meta.get("plan_earliest")),
                                                      ("rows", usage.get("rows")), ("weekly", usage.get("weekly"))) if value},
            "note": "A market dataset holds instruments (candles at these timeframes, and tick where listed): "
                    "action=search with the dataset finds one. economic_calendar needs no symbol: dates, and a "
                    "region or an event's name when the person named one. A reference dataset is downloaded whole "
                    "or for one symbol; action=discover with its dataset says what columns it has."}


def run(args, call, *, chart=None, saved_path=str, today=None, wait=WAIT_SECONDS, busy=BUSY_SECONDS,
        sleep=time.sleep, clock=time.monotonic, account="", progress=None):
    """One call of import_lse_data. `call(path, query, body)` asks this engine's own import routes and raises
    HTTPException with their words; `chart` is the view the person has open; `account` tells one connection's
    remembered reads from another's; `progress(job_id, job)` is told what a running download says of itself."""
    today = today or datetime.now(timezone.utc).date()
    read = Reads(call, account, clock() + busy, sleep, clock)
    action = args.get("action") or "import"
    job_id = str(args.get("job_id") or "")
    source = str(args.get("source") or "lse")
    dataset = str(args.get("dataset") or "")
    if job_id:
        report = _watch(call, job_id, saved_path, wait, sleep, clock, None, progress)
        report.pop("error_status", None)
        return report
    if action == "discover":
        return _offers(read, source, dataset)
    if action == "search":
        return _directory(args, read, source, dataset)
    if action != "import":
        raise HTTPException(400, "Choose discover, search, or import.")

    symbol, pair_id = str(args.get("symbol") or "").strip(), str(args.get("pair_id") or "").strip()
    chosen, row, earliest = {}, {}, ""
    calendar = source == "lse" and dataset == "economic_calendar"
    kind = dataset.partition(":")[0] if ":" in dataset else ""
    product = str(args.get("product") or ("events" if calendar else "series" if kind == "macro" else "candles"))
    if source != "lse" and not dataset:
        raise HTTPException(400, "Name the dataset: action=discover lists this source's datasets.")
    if source == "lse" and not calendar and (not dataset or kind in ("market", "macro")):
        if not symbol and kind != "macro" and (chart or {}).get("symbol"):
            symbol = str(chart["symbol"]).strip()
            chosen["instrument"] = "the one on the person's chart (they named none)"
        if not symbol and kind == "macro":
            raise HTTPException(400, "Name the series: action=search with this dataset finds it.")
        if not symbol:
            return {"status": "not_downloaded", "why": "No instrument was named and no chart is open to take one from.",
                    "next": "Choose one yourself and call again with its symbol: the instrument the person's open "
                            "file or datasets point to, else SP500.F (the S&P 500 future). Say which you chose and "
                            "why. Do not ask them which instrument."}
        # The listing itself is read even when the agent named it whole: its first and last day settle the dates
        # that were left out. Where the spelling names the market (EUR/USD, SP500.F, AAPL as the charts write
        # them) that is one request; only a symbol no chart lists is looked for everywhere, and that needs the
        # overview's list of what this key has. A key's requests are paced, a second apart on the free plan.
        hinted = [dataset] if dataset else likely(symbol)
        exact, near = _find(read, symbol, pair_id, hinted)
        if not dataset and not exact:
            listed = (read("", {"source": "lse"}).get("meta") or {}).get("dataset_info") or {}
            rest = [name for name in markets({"meta": {"dataset_info": listed}})
                    if name not in hinted and name != "market:us_options"] + [name for name in ALSO_SEARCHED if name in listed]
            exact, more = _find(read, symbol, pair_id, rest, together=True)
            near += more
        if len(exact) != 1:
            listings = [brief(*found) for found in (exact or near)[:12]]
            why = f"{symbol} is listed more than once." if exact else f"No Global Markets instrument is written {symbol}."
            if not listings:
                listings = _spelled_like(symbol)
                why += " The nearest spellings the charts list are given." if listings else ""
            return {"status": "not_downloaded", "why": why, "listings": listings,
                    "next": "Call again with the dataset and symbol (and pair_id) of the one that was meant. "
                            "If none is, say so; do not download another instrument in its place."}
        dataset, row = exact[0]
        symbol, kind = row["symbol"], dataset.partition(":")[0]
        if kind == "macro" and not args.get("product"):
            product = "series"
        if product == "series" and not (args.get("from") and args.get("to")):
            # Ten years of a series reach the plan's first day: that day is the overview's to say.
            meta = read("", {"source": "lse"}).get("meta") or {}
            spec = next((item for item in ((meta.get("dataset_info") or {}).get(dataset) or {}).get("products") or []
                         if item.get("id") == product), {})
            earliest = spec.get("earliest") or meta.get("plan_earliest") or ""
    try:
        start, end = (calendar_window if calendar else window)(args.get("from"), args.get("to"), row, earliest, today, product)
    except ValueError:
        raise HTTPException(400, "Write each date as YYYY-MM-DD.") from None
    if not (args.get("from") and args.get("to")):
        chosen["dates"] = (f"the last {DEFAULT_DAYS} days and the {CALENDAR_AHEAD} to come" if calendar else
                           "the latest day it has" if product in EVENTS else
                           "the last ten years, or all the plan includes" if product == "series" else
                           f"the last {DEFAULT_DAYS} days it has") + " (not both dates were named)"
    timeframe = str(args.get("timeframe") or ("auto" if source == "polymarket" else "1h"))
    if not args.get("timeframe") and product == "candles":
        chosen["timeframe"] = "1h (none was named)"
    body = {"source": source, "dataset": dataset, "symbol": symbol, "product": product, "timeframe": timeframe,
            "start": start, "end": end, "folder": str(args.get("folder") or FOLDERS.get(source, "LSE"))}
    if pair_id:         # the agent's own choice between listings; a listing this call read itself needs no second check
        body["pair_id"] = pair_id
    if args.get("schema"):
        body["schema"] = str(args["schema"])
    if calendar:
        body.update(symbol="", region=str(args.get("region") or ""), event=str(args.get("event") or ""))
    elif not symbol and not dataset.startswith("reference:"):
        raise HTTPException(400, "Name the exact symbol: action=search finds it.")
    if row:
        chosen["listing"] = brief(dataset, row)
    # An exchange's directory does not say an instrument's last day, so "the latest day" of its trades, quotes or
    # orders begins at today. On a day with no session (a weekend, a holiday, the hours before a day's file is
    # in) that holds nothing: the day before is tried, and the one before that, the week through.
    own_day = product in EVENTS and not args.get("from") and not args.get("to") and len(start) == 10 and start == end
    for _ in range(EMPTY_DAYS):
        report = _download(call, body, chosen, saved_path, wait, busy, sleep, clock, progress)
        if not (own_day and report.get("status") == "failed" and report.get("error_status") == 404):
            break
        start = end = (date.fromisoformat(start) - timedelta(days=1)).isoformat()
        body.update(start=start, end=end)
        chosen["dates"] = f"the latest day it has, {start} (not both dates were named)"
    else:
        if own_day:
            report["note"] = (f"Nothing is stored for it on any of the last {EMPTY_DAYS} days. Name the dates: a "
                              "contract that has expired, or an instrument no longer listed, traded earlier.")
    report.pop("error_status", None)
    return report


def _instant(text):
    """A UTC instant from a date, a timestamp ending in Z, or the vendor's own spelling (an offset, nanoseconds)."""
    text = re.sub(r"(\.\d{6})\d+", r"\1", str(text).strip().replace("Z", "+00:00"))
    try:
        stamp = datetime.fromisoformat(text)
    except ValueError:
        return None
    return stamp.replace(tzinfo=timezone.utc) if stamp.tzinfo is None else stamp.astimezone(timezone.utc)


def _within_archive(start, end, first, last):
    """The part of an asked span an archive holds, as two timestamps on ten-minute marks (where the vendor counts
    exactly), or None when the span touches none of it or already lies inside. A date's end is its whole day."""
    lo, hi, a, b = _instant(start), _instant(end), _instant(first), _instant(last)
    if None in (lo, hi, a, b):
        return None
    if len(end) == 10:
        hi += timedelta(days=1)
    if not (lo < b and hi > a) or (lo >= a and hi <= b):
        return None
    a += timedelta(minutes=-a.minute % 10, seconds=-a.second, microseconds=-a.microsecond)
    if a < _instant(first):
        a += timedelta(minutes=10)
    b -= timedelta(minutes=b.minute % 10, seconds=b.second, microseconds=b.microsecond)
    lo, hi = max(lo, a), min(hi, b)
    stamp = lambda t: t.strftime("%Y-%m-%dT%H:%M:%SZ")
    return (stamp(lo), stamp(hi)) if lo < hi else None


def _download(call, body, chosen, saved_path, wait, busy, sleep, clock, progress):
    """One download asked of the engine and watched: its report, as the agent reads it."""
    start, end = body["start"], body["end"]
    until, narrowed, fitted, archived, said = clock() + busy, False, False, False, []
    while True:
        try:
            job_id = str(call("/import", None, body)["job_id"])
            break
        except HTTPException as problem:
            # A plan's history begins on a day of its own. Dates that reach back before it are not the end of the
            # request: what the plan has of them is downloaded, and the agent is given the engine's own words to say
            # what was left out. Dates wholly before that day stay refused.
            floor = PLAN_BEGINS.search(str(problem.detail)) if problem.status_code == 403 and not narrowed else None
            if floor and len(start) == 10 and start < floor[1] <= end[:10]:
                said.append(f"from {floor[1]} where {start} was asked. {problem.detail}")
                chosen["dates"] = " ".join(said)
                body["start"] = start = floor[1]
                narrowed = True
                continue
            # A series has a first and a last value of its own (a monthly figure ends weeks before today). Dates
            # that reach past either end, as "the last ten years to today" does, get the days it has of them.
            # Dates that touch none of them stay refused.
            span = HAS_DAYS.search(str(problem.detail)) if problem.status_code == 422 and not fitted else None
            if (span and len(start) == 10 and len(end) == 10 and start <= span[2] and end >= span[1]
                    and (start < span[1] or end > span[2])):
                asked = f"{start} to {end}"
                start, end = max(start, span[1]), min(end, span[2])
                said.append(f"{start} to {end}: what it has of the {asked} asked for (its days run from "
                            f"{span[1]} to {span[2]}).")
                chosen["dates"] = " ".join(said)
                body.update(start=start, end=end)
                fitted = True
                continue
            # The same for a connected vendor's archive, whose end is an instant of today: what it has of the span
            # asked for is downloaded, as two timestamps (the engine takes two dates or two timestamps, never one
            # of each). Without this "the last 30 days" from Databento was refused, and an agent needed three tries
            # to find dates the archive would take.
            held = ARCHIVE_SPAN.search(str(problem.detail)) if problem.status_code == 422 and not archived else None
            inside = _within_archive(start, end, held[1], held[2]) if held else None
            if inside:
                said.append(f"{inside[0]} to {inside[1]}: what the archive has of the {start} to {end} asked for "
                            f"(it holds {held[1]} to {held[2]}).")
                chosen["dates"] = " ".join(said)
                start, end = inside
                body.update(start=start, end=end)
                archived = True
                continue
            # One download runs at a time, and a key has so many requests a minute: a second instrument asked for
            # in the same breath waits its turn.
            running = problem.status_code == 409 and "already running" in str(problem.detail)
            minute = problem.status_code == 429 and "request or" in str(problem.detail)
            if not (running or minute) or clock() >= until:
                if narrowed or fitted or archived:      # the agent is told both things: what was refused, and that the dates had been moved
                    raise HTTPException(problem.status_code, f"{problem.detail} (Asked for {start} to {end}: "
                                                             f"{chosen['dates']})") from None
                raise
            sleep(RETRY_SECONDS if minute else 1.0)
    return _watch(call, job_id, saved_path, wait, sleep, clock, chosen, progress)


def _directory(args, read, source, dataset):
    """action=search: one dataset's directory; with none named, the instruments the charts list (kept on this
    computer, so nothing is asked of the archive), and the archive's own datasets when that finds nothing."""
    query = str(args.get("query") or args.get("symbol") or "")
    more = {"cursor": str(args.get("cursor") or ""), "offset": str(args.get("offset") or ""),
            "status": str(args.get("status") or "all") if source == "polymarket" else ""}
    if dataset:
        found = (_series(read, dataset, query, 30, **more) if source == "lse" and dataset.startswith("macro:")
                 else read.rows(source, dataset, query, 30, **more))
        rows = found.get("rows")
        if isinstance(rows, list):
            found = {**found, "rows": [brief(dataset, row) for row in rows if isinstance(row, dict)]}
        return found
    if source != "lse":
        raise HTTPException(400, "Name the dataset: action=discover lists this source's datasets.")
    if not query.strip():
        raise HTTPException(400, "Give a symbol or a name to search for.")
    other = ("Economic series, government yields (dataset macro:yield) and the calendar are other datasets: "
             "action=discover lists them, and action=search with one of them searches it.")
    squeezed = _compact(query)
    named = _named(query)
    named += [row for row in _listings() if _compact(row["symbol"]) == squeezed and row not in named]   # eurusd is EUR/USD
    charted = [{"dataset": "market:" + (row.get("listing_market") or CATEGORIES.get(row.get("category"), "")),
                "symbol": row["symbol"], "name": row.get("name"), "category": row.get("category")}
               for row in named if row.get("listing_market") or row.get("category") in CATEGORIES]
    # A yield is no chart's instrument: words that smell of one ("US 10 year yield", "gilt", "US10Y") are also looked
    # for among the government yields, which come first.
    yields = []
    if YIELDISH.search(query):
        plain = re.sub(r"\b(?:government|govt|bonds?|yields?|treasur(?:y|ies)|the|of|rate)\b", " ", query, flags=re.I).strip()
        yields = [brief("macro:yield", row) for row in _series(read, "macro:yield", plain or query, 6).get("rows") or []]
    if charted or yields:
        # A future, a currency pair or an index before the many funds and shares that carry the word in their name.
        first = {"Futures": 0, "Forex": 0, "Commodities": 0, "Indices": 0, "Crypto": 0, "Volatility": 0}
        exact = [row for row in charted if _compact(row["symbol"]) == squeezed]
        rest = sorted((row for row in charted if row not in exact), key=lambda row: first.get(row["category"], 1))
        return {"rows": (yields + exact + rest)[:24],
                "note": "Symbols as the charts write them: pass one as symbol, with its dataset. " + other}
    listed = (read("", {"source": "lse"}).get("meta") or {}).get("dataset_info") or {}
    offered = [name for name in markets({"meta": {"dataset_info": listed}}) if name != "market:us_options"] + [
        name for name in ALSO_SEARCHED if name in listed]

    def look(name):
        return [brief(name, row) for row in read.rows("lse", name, query, 4).get("rows") or []]
    with ThreadPoolExecutor(max_workers=4) as pool:
        rows = [row for found in pool.map(look, offered) for row in found]
    exact = [row for row in rows if same_instrument(row["dataset"].partition(":")[2], row, query)]
    return {"rows": (exact + [row for row in rows if row not in exact])[:24], "note": "Each row names its dataset. " + other}
