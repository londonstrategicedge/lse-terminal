"""Stock listing identity in the terminal's flat symbol space."""
import httpx

from lse_terminal.contracts import Instrument
from lse_terminal.engine.exchange_depth import CATALOGUE
from lse_terminal.engine.instrument_photos import catalogue_photos


def market(symbol):
    # The vault's unsuffixed equity namespace is the US listing, including ADRs
    # and share classes such as BRK.B. Country in /catalog is issuer domicile.
    return {".UK": "uk_stocks", ".CA": "ca_stocks", ".EU": "eu_stocks"}.get(
        symbol[-3:], "us_stocks")


def european(key):
    offset = 0
    items = {}
    with httpx.Client(timeout=6, trust_env=False) as client:
        while True:
            resp = client.get(CATALOGUE + "/pairs", headers={"X-API-Key": key},
                              params={"market": "eu_stocks", "limit": 1000, "offset": offset})
            if resp.status_code in (401, 403):
                return []
            resp.raise_for_status()
            page = resp.json()
            rows = page["pairs"]
            for row in rows:
                name = row.get("symbol")
                if not name or row.get("active") is False:
                    continue
                symbol = name + ".EU"
                items[symbol] = Instrument(symbol=symbol, name=row.get("name") or name,
                    category="Stocks", provider="lse", meta={"dataset": "stocks", "live": True,
                    "listing_market": "eu_stocks", "photo": catalogue_photos(row)})
            offset += len(rows)
            if not rows or offset >= page["total"]:
                return list(items.values())
