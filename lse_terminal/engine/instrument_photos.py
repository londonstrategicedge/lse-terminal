"""Instrument pictures from the same public catalogue and image store as the LSE website."""
from functools import lru_cache
import re
from typing import Literal

import httpx
from fastapi import HTTPException, Query
from fastapi.responses import RedirectResponse, Response

ASSETS = "https://api.londonstrategicedge.com/catalogue-photos/"
PAIRS = "https://londonstrategicedge.com/lse3-api/pairs"
PHOTO = re.compile(r"/v3/photo/((?:company|pair)/[A-Za-z0-9_-]+/(?:light|dark))(\?v=[0-9a-f]{1,32})?")
SPONSOR = "/assets/markets/proshares.png"


def catalogue_photos(pair):
    result = {}
    photos = pair.get("photo") or {}
    if isinstance(photos, dict):
        for theme in ("light", "dark"):
            path = photos.get(theme)
            match = PHOTO.fullmatch(path) if isinstance(path, str) else None
            if match:
                result[theme] = ASSETS + match[1] + ".webp" + (match[2] or "")
    if result:
        return {"light": result.get("light") or result["dark"], "dark": result.get("dark") or result["light"]}
    # The public catalogue has an active RWM listing but no RWM picture.
    # Use the issuer's own mark for its funds that lack a fund-specific image.
    if (pair.get("name") or "").casefold().startswith("proshares "):
        return {"light": SPONSOR, "dark": SPONSOR}
    return {}


@lru_cache(maxsize=8192)
def listing_photos(market, symbol):
    # Both themes are served by one lookup. Restrict it to the exact listing.
    # Network failures raise and can be retried independently of genuine misses.
    try:
        with httpx.Client(trust_env=False, follow_redirects=False, timeout=6) as client:
            response = client.get(PAIRS, params={"market": market, "symbol": symbol, "limit": 8})
        response.raise_for_status()
        rows = response.json()["pairs"]
        if not isinstance(rows, list):
            raise ValueError("Missing public listing")
        for row in rows:
            if row.get("symbol") == symbol and row.get("active") is not False:
                return catalogue_photos(row)
        return {}
    except (httpx.HTTPError, KeyError, ValueError, TypeError):
        raise HTTPException(502, "Company artwork is temporarily unavailable.", headers={"Cache-Control": "no-store"}) from None


def register(app):
    @app.get("/api/logos/listing")
    def listing(market: Literal["us_stocks", "uk_stocks", "ca_stocks", "eu_stocks", "nasdaq"], theme: Literal["dark", "light"],
                symbol: str = Query(min_length=1, max_length=64)):
        href = listing_photos(market, symbol).get(theme)
        if not href:
            return Response(status_code=404, headers={"Cache-Control": "public, max-age=1800"})
        return RedirectResponse(href, status_code=307, headers={"Cache-Control": "public, max-age=86400"})
