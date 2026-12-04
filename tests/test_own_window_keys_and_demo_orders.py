"""The routes that change the user's LSE key, the AI key and settings, or the
demo account's orders answer the terminal's own window and programs, never a
page that another program serves on this computer from another port.

The engine-wide guard admits every loopback origin whatever its port, so these
routes ask for the engine's own origin as the broker, code and order routes do:
an `Origin` must be exactly `http://<Host>` and a browser that says the request
crossed origins is believed. A program sends neither header and passes."""
import json

import pytest

from test_broker_terms import client, home  # noqa: F401 - fixtures

OWN_WINDOW = "this action is only available from the terminal's own window"
# What a browser sends for a fetch from another local program's page to the
# engine: another port of the same address, and the other loopback name.
OTHER_PAGES = (
    {"Origin": "http://127.0.0.1:3000", "Sec-Fetch-Site": "same-site"},
    {"Origin": "http://localhost:5173", "Sec-Fetch-Site": "cross-site"},
)
# The terminal's own page (the test client's address is http://127.0.0.1).
OWN_PAGE = {"Origin": "http://127.0.0.1", "Sec-Fetch-Site": "same-origin"}

ROUTES = (
    ("post", "/api/config/lse_key", {"json": {"key": "lse-test-key"}}),
    ("delete", "/api/config/lse_key", {}),
    ("post", "/api/ai/key", {"json": {"agent": "claude", "key": "sk-test", "mode": "api-key"}}),
    ("post", "/api/ai/settings", {"json": {"codex_full_access": False}}),
    ("post", "/api/sim/orders", {"json": {"account_id": 1, "symbol": "EURUSD", "side": "buy", "qty": 1}}),
    ("post", "/api/sim/orders/cancel", {"json": {"account_id": 1, "order_id": 1}}),
    ("post", "/api/sim/modify", {"json": {"account_id": 1, "symbol": "EURUSD", "sl": 1.0}}),
    ("post", "/api/sim/close", {"params": {"account_id": 1, "symbol": "EURUSD"}}),
)


@pytest.fixture()
def verified(monkeypatch):
    """Every key verifies: the gate itself has its own tests."""
    import lse_terminal.providers.lse as lse_mod
    monkeypatch.setattr(lse_mod, "verify_key", lambda k, timeout=8.0: (True, "ok"))


@pytest.mark.parametrize("method,path,kwargs", ROUTES, ids=[f"{m} {p}" for m, p, _ in ROUTES])
def test_another_local_page_is_refused(client, home, verified, method, path, kwargs):
    for headers in OTHER_PAGES:
        r = getattr(client, method)(path, headers=headers, **kwargs)
        assert (r.status_code, r.json()) == (403, {"detail": OWN_WINDOW}), (headers, r.text)
    config = home / "cfg" / "config.json"
    saved = json.loads(config.read_text()) if config.exists() else {}
    assert "lse_api_key" not in saved and "ai_codex_full_access" not in saved


def test_the_terminals_own_page_saves_and_clears_its_key(client, home, verified):
    r = client.post("/api/config/lse_key", json={"key": "lse-test-key"}, headers=OWN_PAGE)
    assert r.status_code == 200, r.text
    assert json.loads((home / "cfg" / "config.json").read_text())["lse_api_key"] == "lse-test-key"
    # another port's page cannot sign the user out
    r = client.delete("/api/config/lse_key", headers=OTHER_PAGES[0])
    assert r.status_code == 403
    assert json.loads((home / "cfg" / "config.json").read_text())["lse_api_key"] == "lse-test-key"
    r = client.delete("/api/config/lse_key", headers=OWN_PAGE)
    assert (r.status_code, r.json()) == (200, {"ok": True})
    assert "lse_api_key" not in json.loads((home / "cfg" / "config.json").read_text())


def test_the_terminals_own_page_and_a_program_change_the_ai_settings(client, home):
    r = client.post("/api/ai/settings", json={"codex_full_access": True}, headers=OWN_PAGE)
    assert r.status_code == 200, r.text
    assert json.loads((home / "cfg" / "config.json").read_text())["ai_codex_full_access"] is True
    # a program (no browser headers) passes, as on every own-window route
    r = client.post("/api/ai/settings", json={"codex_full_access": False})
    assert r.status_code == 200, r.text
    assert json.loads((home / "cfg" / "config.json").read_text())["ai_codex_full_access"] is False


@pytest.mark.parametrize("method,path,kwargs", [r for r in ROUTES if r[1].startswith("/api/sim/")],
                         ids=[p for _, p, _ in ROUTES if p.startswith("/api/sim/")])
def test_the_terminals_own_page_reaches_the_demo_account(client, home, method, path, kwargs):
    # The relay itself answers (no key, or the demo server's dead test port);
    # what matters here is that the window guard lets the page through.
    r = getattr(client, method)(path, headers=OWN_PAGE, **kwargs)
    assert r.json().get("detail") != OWN_WINDOW, r.text
