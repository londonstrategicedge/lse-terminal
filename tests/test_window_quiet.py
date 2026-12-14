"""The ticket's price subscription while its account connects: the Terminal's own window is answered
204 (nothing to price yet; the page asks again) instead of a 409 the browser writes to its console as an error; a
program is still refused in words. Subscriptions follow the same rule as account and positions polls."""
from pathlib import Path

from test_broker_terms import (  # noqa: F401 - fixtures
    LICENCE, WIN_POST, add_profile, client, home)


def test_subscribe_while_the_account_connects_is_quiet_for_the_window_and_said_to_a_program(client, home):
    add_profile("mb", terms=LICENCE)
    assert "mb" in {b["broker"] for b in client.get("/api/broker/list").json()}     # the window lists it first
    body = {"broker": "mb", "symbols": ["EURUSD"]}
    r = client.post("/api/broker/subscribe", json=body, headers=WIN_POST)
    assert r.status_code == 204 and r.content == b"", r.text
    r = client.post("/api/broker/subscribe", json=body)
    assert r.status_code == 409, r.text
    r = client.post("/api/broker/connect", json={"broker": "mb"}, headers=WIN_POST)
    assert r.status_code == 200 and r.json().get("connected"), r.text
    r = client.post("/api/broker/subscribe", json=body, headers=WIN_POST)
    assert r.status_code == 200, r.text


def test_the_page_asks_again_while_its_account_connects_and_says_so_only_after_a_minute():
    app = Path(__file__).resolve().parents[1].joinpath("lse_terminal/ui/static/app.js").read_text(encoding="utf-8")
    once = app[app.index("async function tpbSubscribeOnce("):]
    once = once[:once.index("\nasync function ")]
    assert once.index("if (r.status === 204) {") < once.index("const result = await r.json();")
    assert "if (++waits.n > 30) { showError(\"not connected\"); return; }" in once
    assert "setTimeout(() => { if (current()) tpbSubscribe(); }, 2000);" in once
