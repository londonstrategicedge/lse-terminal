"""Watchlist clients receive bounded retry hints when the price provider is busy."""
import io
from urllib.error import HTTPError

import pytest
from fastapi.testclient import TestClient

from lse_terminal.engine.server import create_app
from lse_terminal.providers.lse import LseProvider


class ResponseBody(io.BytesIO):
    def __init__(self, content):
        super().__init__(content)
        self.bytes_read = 0

    def read(self, *args):
        chunk = super().read(*args)
        self.bytes_read += len(chunk)
        return chunk


@pytest.fixture
def price_request(monkeypatch, tmp_path):
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path))
    monkeypatch.delenv("LSE_API_KEY", raising=False)

    def request(status, headers, body):
        def refuse(provider, symbols):
            assert symbols == ["BTC/USD"]
            raise HTTPError("https://example.invalid", status, "upstream refusal", headers, body)

        monkeypatch.setattr(LseProvider, "prices", refuse)
        with TestClient(create_app(), base_url="http://127.0.0.1:7787") as client:
            return client.get("/api/prices", params={"provider": "lse", "symbols": "BTC/USD"})

    return request


def test_quota_preserves_status_and_consumes_refusal(price_request):
    body = ResponseBody(b"x" * 9000)
    response = price_request(429, {"Retry-After": "4.2"}, body)
    assert response.status_code == 429
    assert response.headers["Retry-After"] == "5"
    assert response.json()["detail"] == "Price request limit reached"
    assert body.bytes_read == 9000 and body.closed


@pytest.mark.parametrize(("value", "expected"), [
    (None, "60"), ("bad", "60"), ("inf", "60"), ("99999", "120"), ("-5", "3")
])
def test_missing_invalid_extreme_retry_is_bounded(price_request, value, expected):
    response = price_request(429, {} if value is None else {"Retry-After": value}, ResponseBody(b"limit"))
    assert response.status_code == 429
    assert response.headers["Retry-After"] == expected


def test_other_upstream_errors_stay_failures(price_request):
    body = ResponseBody(b"unavailable")
    response = price_request(503, {}, body)
    assert response.status_code == 502
    assert body.closed
