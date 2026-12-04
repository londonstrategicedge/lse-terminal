"""A pending broker login is opened in the user's browser only when it is a
web address. The address comes from the broker's adapter, and a directory row
sets a listed venue's base address; any other scheme would go to the
operating system, which on Windows starts the program that scheme names."""
import time
import webbrowser

import pytest
from fastapi.testclient import TestClient

from lse_terminal.engine.server import create_app


@pytest.fixture()
def opened(tmp_path, monkeypatch):
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path / "profile"))
    monkeypatch.setenv("BRUE_CONNECT_HOME", str(tmp_path / "brue"))
    monkeypatch.delenv("LSE_API_KEY", raising=False)
    calls = []
    monkeypatch.setattr(webbrowser, "open", lambda url, *a, **k: calls.append(url) or True)
    app = create_app()
    client = TestClient(app, base_url="http://127.0.0.1")

    def ask(url):
        app.state.broker_hub.pending_auth["meridian"] = {
            "c": None, "url": url, "expires": time.time() + 300}
        return client.post("/api/broker/auth/open", json={"broker": "meridian"})
    return ask, calls


@pytest.mark.parametrize("url", [
    "search-ms:query=x&crumb=location:\\\\203.0.113.9\\share",
    "file:///C:/Windows/System32/calc.exe",
    "javascript:alert(1)",
    " ms-msdt:/id PCWDiagnostic",
    "lse-demo-terminal://open",
])
def test_a_login_that_is_not_a_web_address_is_not_opened(opened, url):
    ask, calls = opened
    r = ask(url)
    assert r.status_code == 409, r.text
    assert "not a web address" in r.text
    assert calls == []


@pytest.mark.parametrize("url", [
    "https://login.example.com/oauth/authorize?state=1",
    "http://127.0.0.1:7631/oauth/authorize?state=1",
])
def test_a_web_login_is_opened_as_before(opened, url):
    ask, calls = opened
    r = ask(url)
    assert r.status_code == 200, r.text
    assert r.json() == {"broker": "meridian", "url": url, "opened": True}
    assert calls == [url]
