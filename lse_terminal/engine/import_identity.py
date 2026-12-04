"""Search and decorate Global Markets archive rows without changing their identity."""
from functools import lru_cache
import re
import unicodedata

from .instrument_photos import catalogue_photos
from .market_directory import _listings

CATEGORIES = {
    "commodity": "Commodities", "crypto": "Crypto", "etf": "ETFs", "futures": "Futures",
    "fx": "Forex", "index": "Indices", "stocks": "Stocks", "volatility": "Volatility",
    "bonds": "Bonds", "economics": "Economics", "options": "Options",
}
MARKET_TYPES = {
    "commodities": "commodity", "forex": "fx", "indices": "index", "etfs": "etf",
    "us_stocks": "stocks", "uk_stocks": "stocks", "ca_stocks": "stocks", "eu_stocks": "stocks",
}
LISTING_SUFFIX = {"us_stocks": "", "uk_stocks": ".UK", "ca_stocks": ".CA", "eu_stocks": ".EU"}
FX_CODES = frozenset("""
    AUD BRL CAD CHF CLP CNH CNY COP CZK DKK EUR GBP HKD HUF IDR ILS INR ISK JPY KRW MXN MYR
    NOK NZD PHP PLN RON SAR SEK SGD THB TRY TWD USD ZAR
""".split())
REGIONS = {
    "us_stocks": "United States US", "uk_stocks": "United Kingdom UK",
    "ca_stocks": "Canada", "eu_stocks": "Europe",
}
# Historical terminal spellings verified against the Global symbol registry.
LEGACY = {
    "futures": {"ES.F": "SP500.F", "NQ.F": "NASDAQ100.F", "GC.F": "GOLD.F", "SI.F": "SILVER.F"},
    "volatility": {"VIX/USD": "VIX.IDX"},
}
INDEX_NAMES = {
    "NDX.IDX": ("Nasdaq-100",), "SPX.IDX": ("S&P 500", "SP500"),
    "DJI.IDX": ("Dow Jones Industrial Average", "Dow 30"),
    "RUT.IDX": ("Russell 2000",), "VIX.IDX": ("Cboe Volatility Index",),
    "COMP.IDX": ("Nasdaq Composite",), "SOX.IDX": ("PHLX Semiconductor Sector Index",),
}


def _fold(value):
    text = unicodedata.normalize("NFKD", str(value or "").casefold().replace("ł", "l"))
    return " ".join("".join(c for c in text if not unicodedata.combining(c)).split())


def _compact(value):
    return re.sub(r"[^a-z0-9]", "", _fold(value))


def catalogue_query(dataset, query):
    """Resolve typed display aliases to the native v3 query, scoped to the selected market."""
    text = query.strip()
    upper = text.upper()
    if dataset == "forex":
        pair = re.fullmatch(r"([A-Z]{3})[ /_\-]?([A-Z]{3})", upper)
        if pair and pair[1] in FX_CODES and pair[2] in FX_CODES:
            return pair[1] + "/" + pair[2]
    if dataset == "indices":
        if re.fullmatch(r"[A-Z0-9]+\.IDX", upper):
            return upper[:-4]
        if _fold(text) == "vix/usd":
            return "VIX"
        for symbol, aliases in INDEX_NAMES.items():
            if _fold(text) in map(_fold, aliases):
                return symbol[:-4]
    if dataset == "futures" and re.fullmatch(r"[A-Z0-9]+\.F", upper):
        return LEGACY["futures"].get(upper, upper)[:-2]
    suffix = LISTING_SUFFIX.get(dataset)
    if suffix and upper.endswith(suffix):
        return text[:-len(suffix)]
    return text


@lru_cache(maxsize=1)
def _metadata():
    return {(r.get("category"), r["symbol"]): r for r in _listings()}


def _same_issuer(name, other):
    left = re.sub(r"[^a-z0-9]+", " ", _fold(name)).strip()
    right = re.sub(r"[^a-z0-9]+", " ", _fold(other)).strip()
    return bool(left and right and (left == right or left.startswith(right + " ") or right.startswith(left + " ")))


def _decorate(row, dataset):
    symbol = row["symbol"]
    kind = MARKET_TYPES.get(dataset, dataset)
    category = CATEGORIES.get(kind, row.get("category", ""))
    aliases = LEGACY.get(kind, {})
    canonical = aliases.get(symbol, symbol)
    label = canonical
    if dataset == "forex" and re.fullmatch(r"[A-Z]{3}_[A-Z]{3}", symbol):
        canonical = label = symbol.replace("_", "/")
    elif dataset == "indices" and re.fullmatch(r"[A-Z0-9]+", symbol):
        canonical = symbol + ".IDX"
    elif kind in ("index", "volatility") and re.fullmatch(r"[A-Z0-9]+\.IDX", canonical):
        label = canonical[:-4]
    elif kind == "futures" and re.fullmatch(r"[A-Z0-9]+", symbol):
        canonical = symbol + ".F"
    elif dataset in LISTING_SUFFIX:
        suffix = LISTING_SUFFIX[dataset]
        if suffix and not symbol.endswith(suffix):
            canonical = symbol + suffix
    elif kind in ("stocks", "etf") and symbol.endswith((".UK", ".CA", ".EU")):
        # These are vault listing suffixes, not part of the exchange ticker.
        label = symbol[:-3]
    guest = _metadata().get((category, canonical), {})
    if canonical == "VIX.IDX" and kind in ("index", "volatility"):
        guest = _metadata().get(("Volatility", canonical), guest)
    listing = dataset if dataset in LISTING_SUFFIX else row.get("listing_market") or guest.get("listing_market")
    if not listing and kind in ("stocks", "etf"):
        listing = {".UK": "uk_stocks", ".CA": "ca_stocks", ".EU": "eu_stocks"}.get(symbol[-3:], "us_stocks")
    incoming = row.get("photo")
    photo = incoming if isinstance(incoming, dict) and all(
        isinstance(url, str) and (url.startswith("/assets/markets/") or url.startswith(
            ("https://api.londonstrategicedge.com/", "https://londonstrategicedge.com/")))
        for url in incoming.values()
    ) else catalogue_photos(row) if not row.get("photo") or isinstance(incoming, dict) else {}
    if not photo and (kind not in ("stocks", "etf") or _same_issuer(row.get("name"), guest.get("name"))):
        photo = guest.get("photo")
    decorated = {**row, "ticker": label, "category": category, "name": row.get("name") or guest.get("name") or label}
    if not photo:
        decorated.pop("photo", None)
    if listing:
        decorated["listing_market"] = listing
    if photo:
        decorated["photo"] = photo
    names = INDEX_NAMES.get(canonical, ()) if kind in ("index", "volatility") else ()
    search_aliases = [alias for alias, target in aliases.items() if target == canonical]
    return decorated, (*names, *search_aliases)


def catalogue_rows(rows, dataset, query=""):
    """Decorate actual archive rows and rank exact symbols before aliases and names."""
    needle = _fold(query)
    compact = _compact(query)
    tokens = needle.split()
    matches = []
    seen = set()
    for row in rows:
        symbol = row.get("symbol")
        identity = (symbol, str(row["pair_id"]) if row.get("pair_id") else "")
        if not isinstance(symbol, str) or not symbol or identity in seen:
            continue
        item, aliases = _decorate(row, dataset)
        if not needle:
            rank = 0
        else:
            exact = _fold(symbol)
            ticker = _fold(item["ticker"])
            equivalent = MARKET_TYPES.get(dataset, dataset) == "fx" and len(compact) == 6 and compact == _compact(symbol)
            spellings = [_fold(alias) for alias in aliases]
            name = _fold(item["name"])
            region = _fold(REGIONS.get(item.get("listing_market"), ""))
            if needle == exact:
                rank = 0
            elif equivalent or needle == ticker or needle in spellings:
                rank = 1
            elif exact.startswith(needle) or ticker.startswith(needle):
                rank = 2
            elif name.startswith(needle) or any(alias.startswith(needle) for alias in spellings):
                rank = 3
            elif all(any(token in part for part in [exact, ticker, name, region, *spellings]) for token in tokens):
                rank = 4
            else:
                continue
        seen.add(identity)
        matches.append((rank, item))
    matches.sort(key=lambda entry: entry[0])
    return [item for _, item in matches]
