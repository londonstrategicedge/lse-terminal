"""Fetch research PDFs from LSE's stored library."""

import hashlib
import json
import os
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from fastapi import HTTPException


_ORIGIN = "https://api.londonstrategicedge.com"
_DEMO_ORIGIN = "https://api.lsedemo.com"
_MAX_PDF = 40 * 1024 * 1024
_UNAVAILABLE = "The research library is temporarily unavailable. Try again or use Open in browser."


def _is_pdf(data: bytes | bytearray) -> bool:
    return data.startswith(b"%PDF-") and b"%%EOF" in data[-1024:]


def _alternate(response: httpx.Response) -> str | None:
    try:
        # The error body is tiny. Avoid reading a proxy's unbounded HTML reply.
        chunk = next(response.iter_bytes(chunk_size=4096), b"")
        reply = json.loads(chunk)
        if not isinstance(reply, dict) or reply.get("code") != "terminal-pdf-unavailable":
            raise HTTPException(503, _UNAVAILABLE)
        url = reply.get("alternate_url")
        parts = urlsplit(url) if isinstance(url, str) else None
        if parts and parts.scheme == "https" and parts.hostname and parts.username is None:
            return url
    except (TypeError, ValueError):
        raise HTTPException(503, _UNAVAILABLE) from None
    return None


def read_paper(link: str, cache_dir: Path | None) -> bytes:
    try:
        parts = urlsplit(link)
        valid = parts.scheme == "https" and parts.hostname and parts.username is None
    except ValueError:
        valid = False
    if not valid or len(link) > 2048:
        raise HTTPException(400, "Invalid research article link.")

    cached = cache_dir / (hashlib.sha1(link.encode()).hexdigest() + ".pdf") if cache_dir else None
    if cached is not None:
        try:
            with cached.open("rb") as file:
                data = file.read(_MAX_PDF + 1)
            if len(data) <= _MAX_PDF and _is_pdf(data):
                return data
        except OSError:
            pass

    # The public research feed uses the production catalogue on every channel.
    base = _DEMO_ORIGIN if os.environ.get("LSE_TERMINAL_RESEARCH_DEMO") == "1" else _ORIGIN
    deadline = time.monotonic() + 15
    try:
        with httpx.stream("GET", base + "/research/v1/terminal/pdf", params={"link": link},
                          timeout=httpx.Timeout(6.0, connect=3.0), follow_redirects=False) as response:
            if response.status_code == 404:
                alternate = _alternate(response)
                if alternate:
                    raise HTTPException(404, {"message": "A free copy is available in your browser.",
                                              "alternate_url": alternate})
                raise HTTPException(404, "No PDF is available in the terminal. Use Open in browser.")
            if response.status_code != 200:
                raise HTTPException(503, _UNAVAILABLE)
            if response.headers.get("content-type", "").split(";", 1)[0].lower() != "application/pdf":
                raise HTTPException(502, "The research library returned an invalid PDF. Use Open in browser.")
            body = bytearray()
            for chunk in response.iter_bytes():
                if time.monotonic() > deadline:
                    raise HTTPException(503, _UNAVAILABLE)
                if len(body) + len(chunk) > _MAX_PDF:
                    raise HTTPException(413, "This PDF is too large for the terminal. Use Open in browser.")
                body.extend(chunk)
    except httpx.HTTPError:
        raise HTTPException(503, _UNAVAILABLE) from None

    if not _is_pdf(body):
        raise HTTPException(502, "The research library returned an incomplete PDF. Use Open in browser.")

    if cached is not None:
        temporary = None
        try:
            cached.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=cached.parent, delete=False) as file:
                temporary = Path(file.name)
                file.write(body)
            temporary.replace(cached)
        except OSError:
            if temporary is not None:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass
    return bytes(body)
