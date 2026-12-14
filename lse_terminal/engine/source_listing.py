"""A connected source's lists made readable: our archive's names and photos, the exchange in words.

Databento lists a dataset's instruments by ticker alone, and names a dataset by its code and its venue's four
letters (`ARCX.PILLAR`, `ARCX`). The companies are the ones in our own public catalogue, which holds their names and
photos, so a row is joined to it by its ticker. Nothing here asks the vendor for anything, and nothing a vendor sent
is taken away: `describe` and `dress` only add fields to what the provider answered.

The catalogue is our public US listing (`instrument_photos.PAIRS`, about 13,700 instruments, 1.1 MB on the wire),
read whole in the background the first time a list is asked for and kept in the profile for a day. Until it has
come, and with no network, the directory bundled with the Terminal names what it can.
"""
import json
import os
import re
import tempfile
import threading
import time

import httpx

from .config import config_dir
from .instrument_photos import PAIRS, catalogue_photos
from lse_terminal.providers.personal.databento import contract_expiry

CACHE = "us-listing.json"
FRESH = 24 * 3600
RETRY = 300
PAGE = 10000

# What a dataset holds, by its code. A dataset this table does not know is listed under "Other" with the vendor's
# own description, never guessed.
STOCKS, OPTIONS, FUTURES, INDICES, OTHER = "US stocks and ETFs", "US options", "Futures", "Indices", "Other"
KIND_ORDER = (STOCKS, OPTIONS, FUTURES, INDICES, OTHER)
KINDS = {
    **dict.fromkeys(("ARCX", "XNYS", "XASE", "XCHI", "XCIS", "XNAS", "XBOS", "XPSX", "BATS", "BATY", "EDGA", "EDGX",
                     "IEXG", "MEMX", "EPRL", "OCEA", "DBEQ", "EQUS", "FINN", "FINY", "FINC"), STOCKS),
    "OPRA": OPTIONS,
    **dict.fromkeys(("GLBX", "IFEU", "IFLL", "IFUS", "NDEX", "XEUR", "XEEE", "XCBF"), FUTURES),
    "DBIX": INDICES,
}
# The exchanges most people come for stand first in their group; the rest follow by name.
LEAD = ("XNAS.ITCH", "XNYS.PILLAR", "ARCX.PILLAR", "XASE.PILLAR", "GLBX.MDP3")
# A venue's four letters (its ISO 10383 code, or the vendor's own for a combined feed) as people say it.
VENUES = {
    "ARCX": "NYSE Arca", "XNYS": "New York Stock Exchange", "XASE": "NYSE American", "XCHI": "NYSE Texas",
    "XCIS": "NYSE National", "XNAS": "Nasdaq", "XBOS": "Nasdaq Texas", "XPSX": "Nasdaq PSX", "BATS": "Cboe BZX",
    "BATY": "Cboe BYX", "EDGA": "Cboe EDGA", "EDGX": "Cboe EDGX", "IEXG": "IEX", "MEMX": "MEMX",
    "EPRL": "MIAX Pearl", "OCEA": "Blue Ocean ATS", "GLBX": "CME Group (CME, CBOT, NYMEX, COMEX)",
    "IFEU": "ICE Futures Europe", "IFLL": "ICE Futures Europe", "IFUS": "ICE Futures US", "NDEX": "ICE Endex",
    "XEUR": "Eurex", "XEEE": "European Energy Exchange", "XCBF": "Cboe Futures Exchange",
    "FINN": "FINRA (Nasdaq trade reporting)", "FINC": "FINRA (Nasdaq Chicago trade reporting)",
    "FINY": "FINRA (NYSE trade reporting)", "XOFF": "off-exchange trades",
    "XHKG": "Hong Kong Stock Exchange", "XHKF": "Hong Kong Futures Exchange", "XOSE": "Osaka Exchange",
    "XTKS": "Tokyo Stock Exchange", "XTKT": "Tokyo Commodity Exchange",
}
# A code that is the vendor's own product and no place: said so where no exchange is named beside it.
COMBINED = {"EQUS": "Databento's combined US feed", "DBEQ": "Databento's combined US feed", "DBIX": "Cboe's index feed"}
# A feed's name the vendor leaves as initials.
NAMES = {"CGIF": "Cboe Global Indices Feed"}
_REPORTING = ("FINN", "FINC", "FINY", "XOFF", "EQUS", "DBEQ")

# CME Group products by root, as the exchange names them, for a contract's line in the list.
ROOTS = {
    "ES": "E-mini S&P 500", "MES": "Micro E-mini S&P 500", "NQ": "E-mini Nasdaq-100", "MNQ": "Micro E-mini Nasdaq-100",
    "YM": "E-mini Dow", "MYM": "Micro E-mini Dow", "RTY": "E-mini Russell 2000", "M2K": "Micro E-mini Russell 2000",
    "GC": "Gold", "MGC": "Micro Gold", "SI": "Silver", "SIL": "Micro Silver", "HG": "Copper", "MHG": "Micro Copper",
    "PL": "Platinum", "PA": "Palladium", "CL": "WTI Crude Oil", "MCL": "Micro WTI Crude Oil", "BZ": "Brent Crude Oil",
    "NG": "Henry Hub Natural Gas", "HO": "NY Harbor ULSD", "RB": "RBOB Gasoline", "ZC": "Corn", "ZS": "Soybeans",
    "ZW": "Chicago Wheat", "ZM": "Soybean Meal", "ZL": "Soybean Oil", "HE": "Lean Hogs", "LE": "Live Cattle",
    "ZT": "2-Year T-Note", "ZF": "5-Year T-Note", "ZN": "10-Year T-Note", "TN": "Ultra 10-Year T-Note",
    "ZB": "U.S. Treasury Bond", "UB": "Ultra U.S. Treasury Bond", "SR3": "Three-Month SOFR", "ZQ": "30-Day Fed Funds",
    "6E": "Euro FX", "6J": "Japanese Yen", "6B": "British Pound", "6A": "Australian Dollar", "6C": "Canadian Dollar",
    "6S": "Swiss Franc", "6M": "Mexican Peso", "6N": "New Zealand Dollar", "BTC": "Bitcoin", "MBT": "Micro Bitcoin",
    "ETH": "Ether", "MET": "Micro Ether",
}
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_OCC = re.compile(r"([A-Z0-9]{1,6}) {0,5}(\d{2})(\d{2})(\d{2})([CP])(\d{8})")
# NYSE's suffixes after the space (its own symbology: "PR" preferred, "WS" warrants, "U" units, "RT" rights, a class
# letter, then when-issued, when-distributed or called) and the marks Nasdaq's feeds and our archive write for them.
_NYSE = re.compile(r"(PR|WS|RT|U|CV|CT)?([A-Z])?(WI|WD|CL)?")
_MARK = {"PR": "-", "WS": "+", "RT": "^", "U": "=", "CV": "%", "CT": "!", "WI": "#", "WD": "$", "CL": "*"}
# The plain share's own words at a name's end say nothing a ticker does not; a class, a warrant or a unit stays.
_PLAIN = re.compile(r"(?:\s+-\s+|,?\s+)(?:Common Stock|Common Shares?|Ordinary Shares?)$", re.IGNORECASE)

_lock = threading.Lock()
_state = {"rows": None, "at": 0.0, "tried": 0.0, "busy": False}
_arrived = threading.Event()


def short_name(name):
    """A listing's official name without the words every plain share ends in."""
    text = " ".join(str(name or "").split())
    cut = _PLAIN.sub("", text)
    return cut if len(cut) >= 2 else text


def spellings(symbol):
    """A vendor's ticker as our archive may spell it, the likeliest first."""
    text = str(symbol or "").strip()
    found = [text]
    root, gap, tail = text.partition(" ")
    if gap and root and tail:
        match = _NYSE.fullmatch(tail.strip())
        if match and any(match.groups()):
            kind, letter, state = match.groups()
            mark = (_MARK[kind] if kind else "") + ((letter if kind else "." + letter) if letter else "")
            found.append(root + mark + (_MARK[state] if state else ""))
        found.append(root + "." + tail.strip().replace(" ", ""))
    preferred = re.fullmatch(r"([A-Z]+)p([A-Z]?)", text)  # the consolidated tape's own lower-case p
    if preferred:
        found.append(preferred[1] + "-" + preferred[2])
    return found


def _bundled():
    """The directory in the installer: US stocks and funds only, so a London ticker never names a New York one."""
    from .market_directory import _listings
    rows = {}
    for row in _listings():
        category = row.get("category")
        if (category == "Stocks" and row.get("listing_market", "us_stocks") == "us_stocks") or category == "ETFs":
            rows.setdefault(row["symbol"], [row.get("name") or "", row.get("photo") or {}])
    return rows


def _fetch():
    """Our whole public US listing: a current listing first, a delisted company's name only where no listing has it."""
    live, gone, offset = {}, {}, 0
    with httpx.Client(trust_env=False, timeout=20, headers={"User-Agent": "lse-terminal/desktop"}) as client:
        while True:
            response = client.get(PAIRS, params={"market": "us_stocks", "limit": PAGE, "offset": offset})
            response.raise_for_status()
            page = response.json()
            pairs = page["pairs"]
            for pair in pairs:
                symbol = pair.get("symbol")
                if isinstance(symbol, str) and symbol:
                    (gone if pair.get("active") is False else live).setdefault(
                        symbol, [str(pair.get("name") or ""), catalogue_photos(pair)])
            offset += len(pairs)
            if not pairs or offset >= int(page["total"]):
                break
    if len(live) < 1000:
        raise ValueError("Incomplete public listing")
    return {**gone, **live}


def _path():
    return config_dir() / CACHE


def _saved():
    try:
        with open(_path(), encoding="utf-8") as file:
            data = json.load(file)
        rows = data["rows"]
        if isinstance(rows, dict) and len(rows) >= 1000 and all(
                isinstance(row, list) and len(row) == 2 and isinstance(row[0], str) and isinstance(row[1], dict)
                for row in rows.values()):
            return rows, float(data["at"])
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None, 0.0


def _save(rows, at):
    path = _path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False, encoding="utf-8") as file:
            json.dump({"at": at, "rows": rows}, file, ensure_ascii=False, separators=(",", ":"))
            staged = file.name
        os.replace(staged, path)
    except OSError:
        pass  # the listing still serves this run from memory


def _refresh(fetch):
    try:
        rows = fetch()
        now = time.time()
        with _lock:
            _state.update(rows=rows, at=now)
        _save(rows, now)
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        pass  # what is held, or the bundled directory, goes on naming
    finally:
        with _lock:
            _state["busy"] = False
        _arrived.set()


def listing(wait=0.0, fetch=_fetch):
    """symbol -> [name, {light, dark}] from our archive; the bundled directory until, and wherever, it has not come.

    Never blocks longer than `wait` seconds: a list is drawn with what is held and named better on its next page.
    """
    with _lock:
        if _state["rows"] is None:
            rows, at = _saved()
            if rows:
                _state.update(rows=rows, at=at)
        now = time.time()
        stale = now - _state["at"] > FRESH
        if stale and not _state["busy"] and now - _state["tried"] > RETRY:
            _state.update(busy=True, tried=now)
            _arrived.clear()
            threading.Thread(target=_refresh, args=(fetch,), daemon=True).start()
        waiting = _state["busy"] and _state["rows"] is None
    if waiting and wait > 0:
        _arrived.wait(wait)
    with _lock:
        held = _state["rows"]
    bundled = _bundled()
    return {**bundled, **held} if held else bundled


def ours(symbol, rows):
    """A vendor's ticker in our archive: (name, photo), or None."""
    for spelling in spellings(symbol):
        row = rows.get(spelling)
        if row:
            return row
    return None


def kind_of(dataset):
    code, _, feed = str(dataset).partition(".")
    return INDICES if feed == "CGIF" else KINDS.get(code, OTHER)


def contract(symbol, today=None):
    """A CME contract's line, or '' for anything this does not know for sure.

    An outright: its product and month ('E-mini S&P 500 · Dec 2026'). A calendar spread of two outrights of one
    product: both months. An option on a contract: the month, the strike and the side, as the exchange writes it
    ('ESZ9 C2400'). The exchange's user-defined strategies and every unknown root keep the vendor's spelling alone.
    """
    text = str(symbol or "")

    def month(expiry):
        return f"{MONTHS[expiry[2] - 1]} {expiry[1]}"

    expiry = contract_expiry(text, today)
    if expiry:
        return f"{ROOTS[expiry[0]]} · {month(expiry)}" if expiry[0] in ROOTS else ""
    near, dash, far = text.partition("-")
    if dash:
        first, second = contract_expiry(near, today), contract_expiry(far, today)
        if first and second and first[0] == second[0] and first[0] in ROOTS:
            return f"{ROOTS[first[0]]} · {month(first)} / {month(second)} spread"
        return ""
    match = re.fullmatch(r"(\S+) ([CP])(\d+(?:\.\d+)?)", text)
    if match:
        under = contract_expiry(match[1], today)
        if under and under[0] in ROOTS:
            return f"{ROOTS[under[0]]} · {month(under)} · {match[3]} {'Call' if match[2] == 'C' else 'Put'}"
    return ""


def option(symbol, rows):
    """A US option's 21 characters in words and its underlying's photo: ('Apple Inc. · 18 Dec 2026 · 200 Call', photo)."""
    match = _OCC.fullmatch(str(symbol or ""))
    if not match or len(symbol) != 21:
        return "", {}
    root, yy, mm, dd, side, strike = match.groups()
    if not (1 <= int(mm) <= 12 and 1 <= int(dd) <= 31):
        return "", {}
    under = ours(root, rows)
    price = f"{int(strike) / 1000:.3f}".rstrip("0").rstrip(".")
    month = MONTHS[int(mm) - 1]
    label = f"{short_name(under[0]) if under and under[0] else root} · {int(dd)} {month} 20{yy} · {price} {'Call' if side == 'C' else 'Put'}"
    return label, (under[1] if under else {})


def _venue_words(dataset, venues, kind):
    """Where a dataset's instruments trade, in words: the exchanges themselves, not the reporting codes beside them."""
    code = str(dataset).split(".", 1)[0]
    places = []
    for venue in venues:
        words = VENUES.get(venue, venue)
        if venue not in _REPORTING and words not in places:
            places.append(words)
    if kind == INDICES:
        return COMBINED["DBIX"]
    if not places:
        return COMBINED.get(code) or ", ".join(VENUES.get(venue, venue) for venue in venues)
    if kind == OPTIONS:
        return f"{len(places)} US options exchanges"
    if len(places) > 4:
        return f"{len(places)} exchanges"
    return ", ".join(places)


def describe(vendor, markets):
    """Each market with what it holds and where it trades, in words, sorted as the selector groups them."""
    if vendor != "databento":
        return markets
    result = []
    for market in markets:
        kind = kind_of(market["id"])
        name = NAMES.get(market.get("name"), market.get("name"))
        result.append({**market, "name": name, "kind": kind,
                       "exchange": _venue_words(market["id"], market.get("venues") or [], kind)})
    result.sort(key=lambda row: (KIND_ORDER.index(row["kind"]),
                                 LEAD.index(row["id"]) if row["id"] in LEAD else len(LEAD),
                                 str(row.get("name") or row["id"]).casefold()))
    return result


def _massive_key(market, symbol):
    """Massive's ticker as our bundled directory spells it: C:EURUSD -> EUR/USD, X:BTCUSD -> BTC/USD, I:SPX -> SPX.IDX."""
    if market in ("fx", "crypto") and re.fullmatch(r"[CX]:[A-Z0-9]{6,12}", symbol) and symbol.endswith("USD"):
        return symbol[2:-3] + "/USD"
    if market == "fx" and re.fullmatch(r"C:[A-Z]{6}", symbol):
        return symbol[2:5] + "/" + symbol[5:]
    if market == "indices" and symbol.startswith("I:"):
        return symbol[2:] + ".IDX"
    return ""


def _all_bundled():
    from .market_directory import _listings
    return {row["symbol"]: row for row in _listings()}


def dress(vendor, market, page, wait=0.0):
    """A page of a source's instruments with our name and photo on every row our archive knows."""
    items = page.get("items")
    if not isinstance(items, list) or not items:
        return page
    dressed = []
    if vendor == "massive":
        rows = listing(wait) if market == "stocks" else {}
        bundled = _all_bundled() if market in ("fx", "crypto", "indices") else {}
        for item in items:
            symbol = str(item.get("symbol") or "")
            photo = (ours(symbol, rows) or ["", {}])[1] if market == "stocks" else \
                (bundled.get(_massive_key(market, symbol)) or {}).get("photo") or {}
            dressed.append({**item, "photo": photo} if photo else item)
        return {**page, "items": dressed}
    if vendor != "databento":
        return page
    kind = kind_of(market)
    rows = listing(wait) if kind in (STOCKS, OPTIONS) else {}
    for item in items:
        symbol = str(item.get("symbol") or "")
        named = dict(item)
        if kind == STOCKS:
            row = ours(symbol, rows)
            if row and row[0]:
                named.update(name=short_name(row[0]), title=row[0])
            if row and row[1]:
                named["photo"] = row[1]
        elif kind == OPTIONS:
            words, photo = option(symbol, rows)
            if words:
                named.update(name=words)
            if photo:
                named["photo"] = photo
        elif kind == FUTURES and market.startswith("GLBX."):
            words = contract(symbol)
            if words:
                named.update(name=words)
        dressed.append(named)
    return {**page, "items": dressed}


def by_name(symbols, query, cursor, limit, wait=0.0):
    """A dataset's own tickers searched by ticker and by company name: a page, or None when nothing is to add.

    `symbols` is the vendor's whole sorted list for the dataset. A ticker that starts with the words typed comes
    first (the exact one first of all, as the chat's chart opener expects), then the companies whose name holds them.
    """
    needle = " ".join(query.casefold().split())
    if not needle or not symbols:
        return None
    try:
        offset = int(cursor or 0)
    except ValueError:
        return None
    if offset < 0:
        return None
    rows = listing(wait)
    upper = query.strip().upper()
    ranked = []
    for symbol in symbols:
        folded = symbol.casefold()
        if folded.startswith(needle):
            ranked.append((0 if symbol == query.strip() or symbol == upper else 1, symbol))
            continue
        if len(needle) < 2:
            continue
        row = ours(symbol, rows)
        # the name as the row shows it: "Common Shares" at a name's end is not what anyone searches a company by
        name = short_name(row[0]).casefold() if row else ""
        if not name or needle not in name:
            continue
        starts = name.startswith(needle)
        word = starts or (" " + needle) in name
        ranked.append((2 if starts else 3 if word else 4, symbol))
    ranked.sort(key=lambda pair: (pair[0], len(pair[1]), pair[1]))
    chosen = ranked[offset:offset + limit]
    return {"items": [{"symbol": symbol, "name": symbol} for _, symbol in chosen],
            "next": str(offset + limit) if len(ranked) > offset + limit else ""}
