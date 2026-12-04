"""Connect the signed-in customer's personal LSE market-data credentials on this device."""
import asyncio
import base64
from datetime import datetime, timezone
import hashlib
import json
import os
import tempfile
import threading
from pathlib import Path

import httpx
from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException

from .config import config_dir, get_lse_api_key

# Public client identifiers used by the first-party LSE data website.
FIREBASE_CLIENT = "AIzaSyCkRiJNuBW_izW9D6OUd9HqZGyXdzISEFY"
SITE_CLIENT = "71f880e1d2ef471664f3b6c04c6dc1e618f94e51f68c87522bc6dcbc0ca173a5"
VENUES = ("cme", "nasdaq")
revision = 0
connection_lock = threading.RLock()


def _path():
    return config_dir() / "account-markets.enc"


def _box(primary):
    digest = hashlib.sha256(b"LSE Terminal market connections v1\x00" + primary.encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def linked(primary):
    if not primary:
        return {}
    try:
        return json.loads(_box(primary).decrypt(_path().read_bytes()))
    except (FileNotFoundError, InvalidToken, ValueError):
        return {}


def forget():
    global revision
    with connection_lock:
        revision += 1
        _path().unlink(missing_ok=True)


def remember(primary, venues):
    global revision
    with connection_lock:
        path = _path()
        path.parent.mkdir(parents=True, exist_ok=True)
        sealed = _box(primary).encrypt(json.dumps(venues).encode())
        tmp = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
        try:
            with tmp:
                tmp.write(sealed)
                tmp.flush()
                os.fsync(tmp.fileno())
            os.replace(tmp.name, path)
            revision += 1
        finally:
            Path(tmp.name).unlink(missing_ok=True)


def primary_market(primary):
    """Return the primary key's exchange when it is a linked exchange key."""
    routes = linked(primary)
    return next((market for market in VENUES if routes.get(market) == primary), None) if primary else None


def credential(market, primary=None):
    primary = primary or get_lse_api_key()
    return linked(primary).get(market) or primary


def select_keys(rows, current):
    keys = {}
    now = datetime.now(timezone.utc)
    for row in rows:
        product = row.get("product")
        key = row.get("key_value")
        if (product not in ("global", *VENUES) or row.get("key_type") != "main" or not row.get("is_active")
                or row.get("within") is False or row.get("revoked_at") or not isinstance(key, str) or not key):
            continue
        permissions = row.get("permissions")
        if isinstance(permissions, str):
            permissions = json.loads(permissions)
        if permissions is not None and "read" not in permissions:
            continue
        expiry = row.get("expires_at")
        if expiry and datetime.fromisoformat(expiry.replace("Z", "+00:00")) <= now:
            continue
        if product not in keys or key == current:
            keys[product] = key
    primary = keys.get("global") or next(iter(keys.values()), None)
    if not primary:
        raise HTTPException(409, "Your LSE account has no active personal data key. Manage keys in your LSE account.")
    return primary, {m: keys[m] for m in VENUES if m in keys}


async def sign_in(email, password, current):
    if not isinstance(email, str) or not email.strip() or not isinstance(password, str) or not password:
        raise HTTPException(400, "Enter your LSE account email and password.")
    try:
        async with httpx.AsyncClient(timeout=12, trust_env=False, follow_redirects=False) as client:
            identity = await client.post("https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword",
                                         params={"key": FIREBASE_CLIENT}, json={
                                             "email": email.strip(), "password": password, "returnSecureToken": True})
            if identity.status_code == 429:
                raise HTTPException(429, "Too many sign-in attempts. Try again later.")
            if identity.status_code >= 500:
                raise HTTPException(502, "LSE sign-in is temporarily unavailable.")
            if not identity.is_success:
                raise HTTPException(401, "LSE could not sign you in with that email and password.")
            token = identity.json().get("idToken")
            if not token:
                raise HTTPException(401, "Your LSE account requires an additional sign-in step.")
            response = await client.get("https://api.londonstrategicedge.com/keys",
                                        headers={"Authorization": "Bearer " + token, "X-API-Key": SITE_CLIENT})
            if not response.is_success:
                raise HTTPException(502, "Your personal market connections could not be read. Try again.")
            return select_keys(response.json()["keys"], current)
    except (httpx.HTTPError, ValueError, KeyError):
        raise HTTPException(502, "LSE account sign-in is unavailable. Try again.") from None


async def account_ids(client, key):
    """The simulation service returns only accounts owned by the authenticated LSE user."""
    reply = await client.get("https://api.londonstrategicedge.com/sim/accounts", headers={"X-API-Key": key})
    reply.raise_for_status()
    rows = reply.json()
    if not isinstance(rows, list):
        raise ValueError("Invalid account response")
    return {r["id"] for r in rows if isinstance(r, dict) and type(r.get("id")) is int and r["id"] > 0}


async def same_owner(primary, key):
    try:
        async with httpx.AsyncClient(timeout=8, trust_env=False, follow_redirects=False) as client:
            saved, supplied = await asyncio.gather(account_ids(client, primary), account_ids(client, key))
    except (httpx.HTTPError, ValueError):
        raise HTTPException(502, "LSE could not confirm the owner of these connections. Try again.") from None
    return bool(saved.intersection(supplied))


async def link_key(candidate, expected_market=None, apply_primary=None):
    from starlette.concurrency import run_in_threadpool
    from .exchange_depth import CATALOGUE, read_json

    names = {"cme": "CME", "nasdaq": "Nasdaq", "global": "Global Markets"}
    if expected_market is not None and expected_market not in VENUES:
        raise HTTPException(400, "Choose CME or Nasdaq.")
    label = f"LSE {names[expected_market]} API key" if expected_market else "LSE exchange API key"
    primary = get_lse_api_key()
    if not isinstance(candidate, str) or not 1 <= len(candidate.strip()) <= 512:
        raise HTTPException(400, f"Paste your {label}.")
    key = candidate.strip()
    before = revision
    try:
        access = await read_json(CATALOGUE + "/usage", key)
    except HTTPException as error:
        if error.status_code == 401:
            raise HTTPException(401, f"LSE did not recognise this key. Copy an active {label} from API keys.") from None
        if error.status_code == 403:
            raise HTTPException(403, f"Access was refused. Check the status of your {label} in your LSE account.") from None
        if error.status_code >= 500:
            raise HTTPException(502, f"LSE could not check your {label}. Try again.") from None
        raise
    market = access.get("product")
    if market not in VENUES or (expected_market is not None and market != expected_market):
        actual = f"This is a {names[market]} key. " if market in names else ""
        raise HTTPException(400, actual + f"Paste your {label}.")
    if access.get("withheld") or market not in (access.get("markets") or []) or "L1" not in (access.get("levels") or {}).get(market, []):
        raise HTTPException(403, f"This key has no active {names[market]} access. Check your subscription and subscriber agreement in Billing.")
    if primary and key != primary and not await same_owner(primary, key):
        raise HTTPException(403, "This key belongs to another LSE account.")

    def save():
        with connection_lock:
            if primary != get_lse_api_key() or revision != before:
                raise HTTPException(409, "Your connection changed. Try again.")
            venues = linked(primary)
            standalone = not primary or venues.get(market) == primary
            if standalone and primary != key:
                if not apply_primary or os.environ.get("LSE_API_KEY"):
                    raise HTTPException(409, "The configured account key cannot be replaced from this exchange.")
                apply_primary(key)
            venues[market] = key
            remember(key if standalone else primary, venues)
    await run_in_threadpool(save)
    return {"ok": True, "market": market}


def remove_market(market, apply_primary, clear_primary):
    with connection_lock:
        primary = get_lse_api_key()
        venues = linked(primary)
        previous = venues.pop(market, None)
        if previous is None:
            return {"ok": True}
        if previous == primary:
            if os.environ.get("LSE_API_KEY"):
                raise HTTPException(409, "This key is configured in the environment.")
            if not venues:
                return clear_primary()
            primary = next(iter(venues.values()))
            apply_primary(primary)
        remember(primary, venues)
        return {"ok": True}
