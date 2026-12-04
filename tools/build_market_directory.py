"""Refresh the desktop symbol directory and its public artwork at release time."""
import argparse
from collections import Counter
import gzip
import hashlib
import json
import os
from pathlib import Path
import tempfile
from urllib.parse import urlsplit

import httpx

from lse_terminal.engine.instrument_photos import PAIRS, catalogue_photos
from lse_terminal.providers.lse import LseProvider

ASSETS = Path(__file__).resolve().parents[1] / "lse_terminal/ui/static/assets/markets"
DEST = ASSETS / "directory.json.gz"
SUFFIXES = {"us_stocks": "", "uk_stocks": ".UK", "ca_stocks": ".CA", "eu_stocks": ".EU"}


# The same index-to-country identities and regional art as the website's marketArt.ts.
# The four index futures families share the terminal's existing underlying artwork.
INDEX_FLAGS = {
    "us": "IRX FVX TNX TYX RUI COMP DWCF DWL DWM DWS DJT DJU VXN SOX NDXT DJUSTC NBI DJUSHC BKX DJUSBK DJUSFN DJUSEN OSX DJUSIN DJUSRE HGX UTY XAU XNDX DJITR XCMP DWCFT DWLT DWMT DWST DJTTR DJUTR SOXNTR NDXTNR DJUSTCT XNBI DJUSHCT BKXTR DJUSBKT DJUSFNT DJUSENT XOSX DJUSINT DJUSRET XHGX XUTY XXAU",
    "gb": "BUK100N BUK100P BUK250N BUK250P",
    "de": "BDE40N BDE40P",
    "fr": "BFR40N BFR40P",
    "eu": "BEP50N BEP50P BEZ50N BEZ50P",
    "ch": "BCH20N BCH20P",
    "it": "BIT40N BIT40P",
    "es": "BES35N BES35P",
    "nl": "BNL30N BNL30P",
    "se": "OMXS30 OMXS30GI",
    "dk": "OMXC25 OMXC25GI",
    "fi": "OMXH25 OMXH25GI",
    "jp": "SPJGBVRT",
}


def index_pictures():
    paths = {symbol: "/flags/" + country + ".png" for country, symbols in INDEX_FLAGS.items()
             for symbol in symbols.split()}
    for symbol in ("OMXN40", "MXWLD", "MXACW", "MXEA", "MXEF", "DJGT", "DJCI"):
        paths[symbol] = "/data-market-art/market-indices.webp"
    paths.update(OVX="/market_photos/commodities/OIL_ICON.png", GVZ="/market_photos/commodities/XAU_USD.webp")
    site = "https://londonstrategicedge.com"
    return {symbol + ".IDX": {"light": site + path, "dark": site + path} for symbol, path in paths.items()}


def listing_pictures(client, rows):
    """Match the public exchange listing and symbol, including the region of dual listings."""
    wanted = {market: {} for market in SUFFIXES}
    for row in rows:
        if row["category"] in {"Stocks", "ETFs"}:
            market = row.get("listing_market", "us_stocks")
            ticker = row["symbol"].removesuffix(SUFFIXES[market])
            wanted[market][ticker] = row["symbol"]
    pictures = index_pictures()
    wanted["indices"] = {"VIX": "VIX.IDX"}
    for market, tickers in wanted.items():
        offset = 0
        while tickers:
            response = client.get(PAIRS, params={"market": market, "limit": 1000, "offset": offset})
            response.raise_for_status()
            page = response.json()
            for pair in page["pairs"]:
                ticker = pair.get("symbol")
                if ticker in tickers and pair.get("active") is not False:
                    symbol = tickers.pop(ticker)
                    if photo := catalogue_photos(pair):
                        pictures[symbol] = photo
            offset += len(page["pairs"])
            if offset >= page["total"]:
                break
            if not page["pairs"]:
                raise ValueError(f"Incomplete public catalogue for {market}")
    return pictures


def include_picture(client, url, directory, saved):
    # Frequent rows get the very same image offline. All other rows point
    # straight to the public artwork, with no symbol-by-symbol metadata lookup.
    if not url.startswith("https://"):
        return url
    if url not in saved:
        response = client.get(url)
        body = response.content
        suffix = ".webp" if body[:4] == b"RIFF" and body[8:12] == b"WEBP" else None
        if body.startswith(b"\x89PNG\r\n\x1a\n"):
            suffix = ".png"
        if response.is_success and suffix and len(body) <= 200_000:
            filename = hashlib.sha256(body).hexdigest()[:24] + suffix
            (directory / filename).write_bytes(body)
            saved[url] = "/assets/markets/symbols/" + filename
        else:
            saved[url] = url
    return saved[url]


def write_directory(rows):
    provider = LseProvider(api_key=None)
    legacy = provider.logos()
    if not legacy.get("EUR/USD") or not legacy.get("BTC/USD"):
        raise ValueError("Public artwork map is incomplete")
    with httpx.Client(trust_env=False, headers={"User-Agent": "lse-terminal/desktop"}, timeout=15) as client, \
            tempfile.TemporaryDirectory(dir=ASSETS) as staging:
        stage = Path(staging)
        listings = listing_pictures(client, rows)
        counts, saved = Counter(), {}
        for row in rows:
            symbol = row["symbol"]
            picture = listings.get(symbol) or legacy.get(symbol) or {}
            # Only existing website assets enter the installer or the guest UI.
            picture = {theme: url for theme, url in picture.items() if
                       url == "/assets/markets/proshares.png" or
                       (urlsplit(url).scheme == "https" and urlsplit(url).netloc in
                        {"londonstrategicedge.com", "api.londonstrategicedge.com"})}
            row.pop("photo", None)
            if not picture:
                continue
            group = row.get("listing_market") or row["category"]
            if counts[group] < 16 or group == "Indices":
                picture = {theme: include_picture(client, url, stage, saved) for theme, url in picture.items()}
            counts[group] += 1
            row["photo"] = picture
        if not all(counts[key] for key in (*SUFFIXES, "ETFs", "Crypto", "Forex")):
            raise ValueError("Missing pictures for a market")
        packed = gzip.compress(json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode(), mtime=0)
        destination = ASSETS / "symbols"
        destination.mkdir(exist_ok=True)
        for path in stage.iterdir():
            path.replace(destination / path.name)
        temp = stage / DEST.name
        temp.write_bytes(packed)
        temp.replace(DEST)
    return len(rows)


def build(key):
    rows = []
    for item in LseProvider(api_key=key).search("", limit=None):
        row = {"symbol": item.symbol, "name": item.name, "category": item.category}
        if item.meta.get("listing_market"):
            row["listing_market"] = item.meta["listing_market"]
        rows.append(row)
    if not {"Forex", "Stocks", "Crypto", "Indices", "Commodities", "ETFs", "Futures"} <= {r["category"] for r in rows}:
        raise ValueError("Incomplete LSE reference directory")
    if not set(SUFFIXES) <= {r.get("listing_market") for r in rows}:
        raise ValueError("Incomplete regional listings")
    return write_directory(rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--art-only", action="store_true", help="Update pictures for the current shipped symbols")
    if parser.parse_args().art_only:
        with gzip.open(DEST, "rt", encoding="utf-8") as file:
            rows = json.load(file)
        print(f"{write_directory(rows):,} instruments")
    else:
        print(f"{build(os.environ['LSE_API_KEY']):,} instruments")
