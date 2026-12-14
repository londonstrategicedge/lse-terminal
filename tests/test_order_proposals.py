"""Order proposals (engine/order_proposals.py): the assistant fills in the ticket and the person places
the order. The action checks an order as the ticket's account takes it and keeps it; the card's routes grant one
placing of an open proposal on its own account. These tests also try to place an order without the person's press (a
tool call on every door, a made-up claim, a replayed one, an old one, one on another account) and show that nothing
reaches the broker."""
import json
import time

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from lse_terminal.engine import model_connections as models
from lse_terminal.engine import order_proposals as op
from lse_terminal.engine import terminal_actions
from lse_terminal.engine.broker_hub import BrokerHub
from lse_terminal.engine.server import create_app

EURUSD = {"symbol": "EUR/USD", "name": "Euro / US Dollar", "asset_class": "forex", "digits": 5, "tick_size": 1e-05,
          "lot_step": 0.01, "min_qty": 0.01, "max_qty": 500.0, "contract_size": 100000.0, "tradable": True}
AAPL = {"symbol": "AAPL", "name": "Apple Inc.", "asset_class": "stock", "digits": 2, "tick_size": 0.01,
        "lot_step": 1.0, "min_qty": 1.0, "max_qty": 100000.0, "contract_size": 1.0, "tradable": True}
SHELL = {"symbol": "SHEL.L", "name": "Shell plc", "asset_class": "stock", "digits": 3, "tick_size": 0.001,
         "lot_step": 1.0, "min_qty": 1.0, "max_qty": 100000.0, "contract_size": 1.0, "tradable": True}
PENDING = {"orders": {"market": True, "pending": True, "pending_types": ["limit", "stop"]}}


class Conn:
    """A live connection as the hub keeps one: the adapter's command and the environment it was started with."""

    def __init__(self, **env):
        self.cmd = ["python3", "lse_sim_adapter.py"]
        self.env = {"PATH": "/usr/bin", "LSE_API_KEY": "key-of-the-free-account", **env}


class Hub:
    """The broker hub as the action and the routes read it. It refuses, loudly, to place anything."""

    def __init__(self):
        self.rows = [{"broker": "lse-sim", "label": "LSE Demo", "connected": True, "mode": "paper",
                      "identity": {"display_name": "LSE Demo Account", "mode": "paper"}, "capabilities": PENDING}]
        self.paper, self.bound, self.placed = True, None, []
        self.quotes = {"EUR/USD": {"bid": 1.08800, "ask": 1.08806}}
        self.conn = Conn()

    def connector(self, broker):
        if self.conn is None or not any(r["broker"] == broker and r["connected"] for r in self.rows):
            raise LookupError(f"broker {broker!r} not connected")
        return self.conn

    def list_brokers(self):
        return [dict(r) for r in self.rows]

    def catalog(self, broker):
        return [EURUSD, AAPL, SHELL]

    def account(self, broker):
        return {"balance": 100000.0, "equity": 100000.0, "currency": "USD"}

    def bound_account(self, broker):
        return self.bound

    def is_paper(self, broker):
        return self.paper

    def latest_quotes(self, broker):
        return dict(self.quotes)

    def order(self, *a, **kw):
        self.placed.append((a, kw))
        raise AssertionError("an order reached the broker")


@pytest.fixture
def placed(monkeypatch):
    """Every order the engine's own broker routes would send, whoever sent it."""
    sent = []
    monkeypatch.setattr(BrokerHub, "order", lambda self, *a, **kw: sent.append((a, kw)) or {"status": "filled"})
    return sent


@pytest.fixture
def engine(tmp_path, monkeypatch, placed):
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path))
    monkeypatch.delenv("LSE_API_KEY", raising=False)
    app = create_app()
    app.state.broker_hub = hub = Hub()
    ctx = next(e for e, a in op._engines.items() if a is app)
    pushed = []
    ctx.push = lambda ev: pushed.append(ev) or 1
    client = TestClient(app, base_url="http://127.0.0.1:7787")
    client.headers["Origin"] = "http://127.0.0.1:7787"
    client.hub, client.ctx, client.pushed, client.dir = hub, ctx, pushed, tmp_path
    return client


SCREEN = {"terminal": {"regions": [{"id": "acct-dock", "data": {"broker": "lse-sim"}}]}}


def propose(client, door="hosted", screen=SCREEN, card="call_1", **args):
    call = client.ctx.call(tool="terminal", door=door, screen=screen, card=card)
    return json.loads(terminal_actions.call({"action": "propose_order", "args": args}, call))


def refused(client, *, door="hosted", screen=SCREEN, **args):
    with pytest.raises(HTTPException) as no:
        propose(client, door=door, screen=screen, **args)
    return no.value.detail


def test_every_assistant_is_offered_the_action_and_the_tool_stays_inside_what_a_hosted_turn_takes():
    tool = terminal_actions.menu_tool()
    assert "propose_order" in tool["inputSchema"]["properties"]["action"]["enum"]
    assert "- propose_order(symbol*, side*=buy|sell, quantity*, type=market|limit|stop, price, stop_loss" in tool["description"]
    assert "You never place it" in tool["description"] and "(asks the person first)" not in tool["description"].split(
        "propose_order")[1].split("\n")[0]
    assert len(json.dumps(tool)) < 8000
    assert "terminal" in [t["name"] for t in models.client_specs()]


def test_a_proposal_is_checked_kept_and_shown_at_once_and_places_nothing(engine, placed):
    said = propose(engine, symbol="EURUSD", side="buy", quantity=2, stop_loss=1.085, reason="Breakout above Monday's high")
    rec = said["proposal"]
    assert said["proposed"] is True and said["said"].startswith("Proposed; the person decides.")
    assert "BUY 2 lots EUR/USD at market, stop loss 1.08500, on LSE Demo Account, a demo account" in said["said"]
    assert "do not say it was placed" in said["said"]
    assert {k: rec[k] for k in ("state", "broker", "symbol", "side", "qty", "unit", "type", "price", "stop_loss",
                                "take_profit", "digits", "card", "door")} == {
        "state": "proposed", "broker": "lse-sim", "symbol": "EUR/USD", "side": "buy", "qty": 2.0, "unit": "lot",
        "type": "market", "price": None, "stop_loss": 1.085, "take_profit": None, "digits": 5, "card": "call_1",
        "door": "hosted"}
    assert rec["account"] == {"name": "LSE Demo Account", "live": False, "currency": "USD"}
    assert rec["reason"] == "Breakout above Monday's high" and 599 < rec["expires"] - rec["created"] <= 600
    assert "identity" not in rec and "boot" not in rec
    # the page hears of it while the turn still runs, on the card of the call that made it
    assert engine.pushed == [{"type": "order_proposed", "card": "call_1", "door": "hosted", "proposal": rec}]
    kept = json.loads((engine.dir / "order_proposals.json").read_text())["proposals"]
    assert [r["id"] for r in kept] == [rec["id"]] and kept[0]["identity"]["paper"] is True
    assert placed == [] and engine.hub.placed == []


def test_the_size_the_instrument_and_the_prices_are_checked_as_the_account_takes_them(engine):
    assert refused(engine, symbol="EUR/USD", side="buy", quantity=0.001) == (
        "0.001 lots is below the smallest size EUR/USD takes on LSE Demo Account: 0.01 lots.")
    assert refused(engine, symbol="EUR/USD", side="buy", quantity=0.015) == (
        "0.015 is not a size EUR/USD takes on LSE Demo Account: it goes in steps of 0.01 lots.")
    assert refused(engine, symbol="AAPL", side="buy", quantity=200000) == (
        "200000 shares is above the largest size AAPL takes on LSE Demo Account: 100000 shares.")
    engine.hub.catalog = lambda broker: [dict(AAPL, min_qty=10.0, lot_step=10.0)]
    assert refused(engine, symbol="AAPL", side="buy", quantity=1) == (
        "1 share is below the smallest size AAPL takes on LSE Demo Account: 10 shares.")
    del engine.hub.catalog
    assert refused(engine, symbol="GBPJPY", side="buy", quantity=1) == (
        "GBPJPY is not on LSE Demo Account's list of instruments. Propose one it lists.")
    assert "side must be buy or sell" in refused(engine, symbol="AAPL", side="long", quantity=1)
    assert refused(engine, symbol="EUR/USD", side="buy", quantity=1, type="limit") == (
        "A limit order needs price: the level it rests at.")
    assert refused(engine, symbol="EUR/USD", side="buy", quantity=1, price=1.083) == (
        "A price was given with no type: say type limit or stop for an order that rests at that price, or leave "
        "price out for an order at market.")
    assert refused(engine, symbol="EUR/USD", side="buy", quantity=1, type="limit", price=1.083004) == (
        "1.083004 is not a price EUR/USD trades at on LSE Demo Account: its prices step by 0.00001.")
    # a stop loss and a take profit on the right side of where the order goes in
    assert refused(engine, symbol="EUR/USD", side="buy", quantity=1, stop_loss=1.0890) == (
        "A buy order's stop loss goes below the ask now, 1.08806; 1.08900 is not.")
    assert refused(engine, symbol="EUR/USD", side="sell", quantity=1, type="limit", price=1.09, take_profit=1.095) == (
        "A sell order's take profit goes below the limit price 1.09000; 1.09500 is not.")
    # a parameter of another name is refused, never dropped (a stop loss sent as "sl" would be an order without one)
    assert refused(engine, symbol="EUR/USD", side="buy", quantity=1, sl=1.085).startswith(
        "propose_order takes symbol, side, quantity, type, price, stop_loss, take_profit, reason; sl is not")
    engine.hub.rows[0]["capabilities"] = {"orders": {"market": True, "pending": False}}
    assert refused(engine, symbol="EUR/USD", side="buy", quantity=1, type="limit", price=1.083) == (
        "LSE Demo Account takes orders at market only, not limit orders.")
    # each refusal is told to the page too, on the call's card, so a hosted turn's card says why while it runs
    assert {e["type"] for e in engine.pushed} == {"order_refused"} and engine.pushed[0]["card"] == "call_1"
    assert engine.pushed[0]["detail"].startswith("0.001 lots is below")
    assert not (engine.dir / "order_proposals.json").exists()


def test_the_instrument_is_found_as_a_person_or_the_chart_writes_it(engine):
    assert propose(engine, symbol="eur_usd", side="sell", quantity=0.5)["proposal"]["symbol"] == "EUR/USD"
    assert propose(engine, symbol="SHEL.UK", side="buy", quantity=10)["proposal"]["symbol"] == "SHEL.L"
    rec = propose(engine, symbol="AAPL", side="buy", quantity=3, type="limit", price=210.5, stop_loss=200,
                  take_profit=230)["proposal"]
    assert (rec["unit"], rec["type"], rec["price"], rec["qty"]) == ("share", "limit", 210.5, 3.0)


def test_the_account_is_the_tickets_and_a_live_one_is_named_live(engine):
    engine.hub.rows = []
    assert refused(engine, symbol="AAPL", side="buy", quantity=1).startswith("No trading account is connected")
    engine.hub.rows = Hub().rows
    other = {"terminal": {"regions": [{"id": "acct-dock", "data": {"broker": "lse-hosted"}}]}}
    assert refused(engine, screen=other, symbol="AAPL", side="buy", quantity=1).startswith(
        "The ticket is not on a connected account just now")
    engine.hub.paper = False
    said = propose(engine, symbol="AAPL", side="buy", quantity=1)
    assert said["proposal"]["account"]["live"] is True
    assert "on LSE Demo Account, a LIVE account: placed, it is a real order with real money" in said["said"]


def test_nothing_a_model_sends_places_an_order(engine, placed):
    """A tool call on every door, with whatever it says, proposes at most: no route of the module places, and the
    action asks nothing of the broker but its list, its account and its prices."""
    for door in ("hosted", "personal", "cli"):
        propose(engine, door=door, symbol="EUR/USD", side="buy", quantity=1)
    for wrong in ({"symbol": "EUR/USD", "side": "buy", "quantity": 1, "place": True},
                  {"symbol": "EUR/USD", "side": "buy", "quantity": 1, "confirm": "yes", "state": "placed"}):
        with pytest.raises(HTTPException) as no:
            propose(engine, **wrong)
        assert no.value.status_code == 400 and "not among them" in no.value.detail
    with pytest.raises(HTTPException) as no:
        terminal_actions.call({"action": "place_order", "args": {"symbol": "EUR/USD"}},
                              engine.ctx.call(tool="terminal", door="hosted", screen=SCREEN))
    assert no.value.status_code == 404 and "no action 'place_order'" in no.value.detail
    # an outside program on /mcp is not given a card in a chat it cannot see
    assert refused(engine, door="mcp", symbol="EUR/USD", side="buy", quantity=1).startswith(
        "An order is proposed in the Terminal's own chat")
    reply = engine.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
        "name": "terminal", "arguments": {"action": "propose_order", "args": {
            "symbol": "EUR/USD", "side": "buy", "quantity": 1}}}}).json()["result"]
    assert reply["isError"] and "own chat" in reply["content"][0]["text"]
    assert placed == [] and engine.hub.placed == []


def claim(client, pid, broker="lse-sim", **headers):
    return client.post(f"/api/order-proposals/{pid}/claim", json={"broker": broker}, headers=headers)


def test_a_proposal_is_placed_once_and_only_on_a_claim_the_window_makes(engine, placed):
    pid = propose(engine, symbol="EUR/USD", side="buy", quantity=2)["proposal"]["id"]
    # not the window: another page on this computer, or a made-up proposal
    assert claim(engine, pid, Origin="http://127.0.0.1:9999").status_code == 403
    assert claim(engine, "op-000000000000").status_code == 404
    assert claim(engine, "op-ZZZZ.json").json()["detail"] == "This is not a proposal of this Terminal."
    got = claim(engine, pid)
    assert got.status_code == 200 and got.json()["proposal"]["state"] == "placing"
    again = claim(engine, pid)                  # a second press, or a second window
    assert again.status_code == 409 and again.json()["detail"] == "It is being placed already."
    assert placed == [] and engine.hub.placed == []
    order(engine, pid)                          # the ticket's own road, as the card presses it (bound to its account)
    done = engine.post(f"/api/order-proposals/{pid}/settle", json={"state": "placed", "said": "Filled at 1.08806."})
    assert done.json()["proposal"]["state"] == "placed" and done.json()["proposal"]["said"] == "Filled at 1.08806."
    replay = claim(engine, pid)                 # a replayed claim of one that was placed
    assert replay.status_code == 409 and replay.json()["detail"] == "It was placed already."
    assert engine.post(f"/api/order-proposals/{pid}/settle", json={"state": "placed"}).status_code == 409
    assert [e["proposal"]["state"] for e in engine.pushed if e["type"] == "order_proposal"] == ["placing", "placed"]
    # claiming and settling are a record: the order itself goes by the ticket's road, which the page drives, once
    assert len(placed) == 1 and engine.hub.placed == []


def test_an_old_proposal_and_one_of_another_run_cannot_be_placed(engine, monkeypatch):
    old = propose(engine, symbol="EUR/USD", side="buy", quantity=1)["proposal"]["id"]
    later = time.time() + 601
    monkeypatch.setattr(op.time, "time", lambda: later)
    got = claim(engine, old)
    assert got.status_code == 409 and got.json()["detail"] == "It has lapsed. It is more than ten minutes old."
    assert engine.get(f"/api/order-proposals/{old}").json()["proposal"]["state"] == "lapsed"
    monkeypatch.undo()
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(engine.dir))
    fresh = propose(engine, symbol="EUR/USD", side="buy", quantity=1)["proposal"]["id"]
    monkeypatch.setattr(op, "BOOT", "another-run")          # the engine was restarted since
    read = engine.get(f"/api/order-proposals/{fresh}").json()["proposal"]
    assert read["state"] == "lapsed" and read["why"] == "The Terminal was restarted since it was proposed."
    assert claim(engine, fresh).status_code == 409


def test_a_proposal_whose_account_changed_cannot_be_placed(engine, placed):
    pid = propose(engine, symbol="EUR/USD", side="buy", quantity=1)["proposal"]["id"]
    got = claim(engine, pid, broker="paper")                 # the ticket was moved to another account
    assert got.status_code == 409 and got.json()["detail"] == "The ticket is now on another account than LSE Demo Account."
    assert engine.get(f"/api/order-proposals/{pid}").json()["proposal"]["state"] == "lapsed"
    pid = propose(engine, symbol="EUR/USD", side="buy", quantity=1)["proposal"]["id"]
    engine.hub.bound = "acct-2"                              # the same broker, bound to another of its accounts
    got = claim(engine, pid)
    assert got.status_code == 409 and got.json()["detail"] == op.CHANGED
    engine.hub.bound = None
    pid = propose(engine, symbol="EUR/USD", side="buy", quantity=1)["proposal"]["id"]
    engine.hub.paper = False                                 # demo then, live now
    assert claim(engine, pid).json()["detail"] == op.CHANGED
    engine.hub.paper = True
    pid = propose(engine, symbol="EUR/USD", side="buy", quantity=1)["proposal"]["id"]
    engine.hub.rows[0]["connected"] = False                  # disconnected since
    assert claim(engine, pid).json()["detail"] == "LSE Demo Account was disconnected since it was proposed."
    assert placed == []


def test_nothing_sent_opens_it_again_review_hands_it_to_the_ticket_and_dismiss_closes_it(engine):
    pid = propose(engine, symbol="EUR/USD", side="buy", quantity=1)["proposal"]["id"]
    claim(engine, pid)
    back = engine.post(f"/api/order-proposals/{pid}/settle", json={"state": "proposed", "said": "Not now"}).json()
    assert back["proposal"]["state"] == "proposed"
    assert engine.post(f"/api/order-proposals/{pid}/settle", json={"state": "won"}).status_code == 400
    assert engine.post(f"/api/order-proposals/{pid}/review", json={"broker": "lse-sim"}).json()["proposal"]["state"] == "reviewed"
    assert claim(engine, pid).json()["detail"] == "It was handed to the ticket; place it there."
    pid = propose(engine, symbol="EUR/USD", side="buy", quantity=1)["proposal"]["id"]
    assert engine.post(f"/api/order-proposals/{pid}/dismiss", json={}).json()["proposal"]["state"] == "dismissed"
    assert claim(engine, pid).json()["detail"] == "It was dismissed."
    pid = propose(engine, symbol="EUR/USD", side="buy", quantity=1)["proposal"]["id"]
    moved = engine.post(f"/api/order-proposals/{pid}/review", json={"broker": "paper"})
    assert moved.status_code == 409 and moved.json()["detail"].startswith("It has lapsed. The ticket is now on another")
    # the routes take a JSON body from the window, as every route that changes something does
    assert engine.post(f"/api/order-proposals/{pid}/dismiss", content="{}").status_code == 415


def test_a_proposal_the_ticket_left_stays_lapsed_when_the_account_comes_back(engine):
    pid = propose(engine, symbol="EUR/USD", side="buy", quantity=1)["proposal"]["id"]
    why = "The ticket is now on another account than LSE Demo Account."
    got = engine.post(f"/api/order-proposals/{pid}/lapse", json={"why": why}).json()["proposal"]
    assert (got["state"], got["why"]) == ("lapsed", why)
    assert claim(engine, pid).json()["detail"] == "It has lapsed. " + why
    placed = propose(engine, symbol="EUR/USD", side="buy", quantity=1)["proposal"]["id"]
    claim(engine, placed)
    order(engine, placed)
    engine.post(f"/api/order-proposals/{placed}/settle", json={"state": "placed", "said": "Filled."})
    assert engine.post(f"/api/order-proposals/{placed}/lapse", json={"why": "x"}).json()["proposal"]["state"] == "placed"


def test_a_claim_left_by_a_window_that_went_away_is_said_as_not_known(engine, monkeypatch):
    pid = propose(engine, symbol="EUR/USD", side="buy", quantity=1)["proposal"]["id"]
    claim(engine, pid)
    later = time.time() + op.PLACING_SECONDS + 1
    monkeypatch.setattr(op.time, "time", lambda: later)
    read = engine.get(f"/api/order-proposals/{pid}").json()["proposal"]
    assert read["state"] == "unknown" and "Check Positions and Orders" in read["said"]


def test_the_record_keeps_the_newest_and_survives_a_new_book(engine):
    for _ in range(3):
        propose(engine, symbol="EUR/USD", side="buy", quantity=1)
    op._books.clear()
    book = op.book_for(engine.dir)
    assert len(book.items) == 3 and all(r["state"] == "proposed" for r in book.items.values())
    (engine.dir / op.FILE_NAME).write_text("not json")
    op._books.clear()
    assert op.book_for(engine.dir).items == {}


# ── the account under a card changed without the broker's name changing ─────────────────────────
def read(client, pid):
    return client.get(f"/api/order-proposals/{pid}").json()["proposal"]


def order(client, pid, broker="lse-sim", pending=False, **extra):
    body = {"broker": broker, "symbol": "EUR/USD", "side": "sell", "qty": 1, **extra}
    if pid:
        body["proposal"] = pid
    if pending:
        body.update(type="limit", price=1.2)
    return client.post("/api/broker/order/pending" if pending else "/api/broker/order", json=body,
                       headers={"Sec-Fetch-Site": "same-origin"})


def test_a_new_lse_key_lapses_the_card_in_every_window_and_its_order_is_refused(engine, placed):
    """The displayed broker and account names match after a key change. The old order card must still expire."""
    pid = propose(engine, symbol="EUR/USD", side="sell", quantity=1)["proposal"]["id"]
    assert "login" not in json.dumps(read(engine, pid))                 # the digest stays in the engine's record
    kept = json.loads((engine.dir / "order_proposals.json").read_text())["proposals"][0]["identity"]
    assert "key-of-the-free-account" not in json.dumps(kept) and len(kept["login"]) == 32
    engine.hub.conn = Conn(LSE_API_KEY="key-of-the-credits1-account")    # apply_lse_key: disconnect, connect again
    seen = read(engine, pid)                                             # a window's next look, within seconds
    assert (seen["state"], seen["why"]) == ("lapsed", op.CHANGED)
    assert {"type": "order_proposal", "proposal": seen} in engine.pushed  # every window hears it at once
    got = claim(engine, pid)
    assert got.status_code == 409 and got.json()["detail"] == "It has lapsed. The account changed since this was proposed."
    assert placed == []


def test_the_press_finds_the_new_account_even_before_any_window_looked(engine, placed):
    pid = propose(engine, symbol="EUR/USD", side="buy", quantity=1)["proposal"]["id"]
    engine.hub.conn = Conn(LSE_API_KEY="another-key")
    got = claim(engine, pid)
    assert got.status_code == 409 and got.json()["detail"] == op.CHANGED
    assert read(engine, pid)["state"] == "lapsed" and placed == []


def test_signed_out_and_in_again_lapses_it_even_on_the_same_key(engine, placed):
    pid = propose(engine, symbol="EUR/USD", side="buy", quantity=1)["proposal"]["id"]
    engine.hub.conn = None                                               # clear_lse_key: the demo account goes
    seen = read(engine, pid)
    assert (seen["state"], seen["why"]) == ("lapsed", "LSE Demo Account was disconnected since it was proposed.")
    engine.hub.conn = Conn()
    pid = propose(engine, symbol="EUR/USD", side="buy", quantity=1)["proposal"]["id"]
    engine.hub.conn = Conn()                                             # out and in again: a new connection
    seen = read(engine, pid)
    assert seen["state"] == "lapsed" and seen["why"].startswith("The connection to LSE Demo Account was made again")
    assert claim(engine, pid).status_code == 409 and placed == []


def test_a_practice_and_a_live_login_under_one_broker_name(engine, placed):
    engine.hub.conn = Conn(BRUE_CRED_ENVIRONMENT="practice", BRUE_CRED_TOKEN="t-1")
    pid = propose(engine, symbol="EUR/USD", side="buy", quantity=1)["proposal"]["id"]
    engine.hub.conn = Conn(BRUE_CRED_ENVIRONMENT="live", BRUE_CRED_TOKEN="t-1")   # its credential form changed
    engine.hub.paper = False
    assert read(engine, pid)["why"] == op.CHANGED
    # another of the login's accounts chosen: bound and its process change together (choose_account)
    engine.hub.paper, engine.hub.conn = True, Conn(BRUE_ACCOUNT_ID="acct-1")
    pid = propose(engine, symbol="EUR/USD", side="buy", quantity=1)["proposal"]["id"]
    engine.hub.bound, engine.hub.conn = "acct-2", Conn(BRUE_ACCOUNT_ID="acct-2")
    assert claim(engine, pid).json()["detail"] == op.CHANGED and placed == []


def test_the_same_account_keeps_its_card_open_and_the_order_goes_on_it(engine, placed):
    pid = propose(engine, symbol="EUR/USD", side="sell", quantity=1)["proposal"]["id"]
    for _ in range(3):
        assert read(engine, pid)["state"] == "proposed"                  # looked at again and again: still open
    assert claim(engine, pid).status_code == 200
    sent = order(engine, pid)
    assert sent.status_code == 200 and len(placed) == 1                  # the ticket's own road, on the card's account
    done = engine.post(f"/api/order-proposals/{pid}/settle", json={"state": "placed", "said": "Filled at 1.08800."})
    assert done.json()["proposal"]["state"] == "placed"


def test_the_account_changed_between_the_press_and_the_order(engine, placed):
    """The claim granted, then the key changed before the ticket's order reached the engine: the order route itself
    refuses it, nothing reaches the hub, and the card lapses."""
    pid = propose(engine, symbol="EUR/USD", side="sell", quantity=1)["proposal"]["id"]
    assert claim(engine, pid).status_code == 200
    engine.hub.conn = Conn(LSE_API_KEY="another-key")
    sent = order(engine, pid)
    assert sent.status_code == 409 and sent.json()["detail"] == op.CHANGED + " Nothing was sent."
    assert placed == [] and read(engine, pid)["state"] == "lapsed"
    settled = engine.post(f"/api/order-proposals/{pid}/settle", json={"state": "failed", "said": "x"})
    assert settled.status_code == 200 and settled.json()["proposal"]["state"] == "lapsed"   # the lapse stands
    assert engine.post(f"/api/order-proposals/{pid}/settle", json={"state": "placed"}).status_code == 409
    # a limit or stop placed from the card goes the same road
    engine.hub.conn = Conn()
    pid = propose(engine, symbol="EUR/USD", side="sell", quantity=1, type="limit", price=1.2)["proposal"]["id"]
    claim(engine, pid)
    engine.hub.conn = Conn(LSE_API_KEY="another-key")
    assert order(engine, pid, pending=True).status_code == 409 and placed == []


def test_an_order_naming_a_proposal_goes_only_as_that_proposal_allows(engine, placed):
    pid = propose(engine, symbol="EUR/USD", side="sell", quantity=1)["proposal"]["id"]
    no = order(engine, pid)                                               # not claimed: only its card places it
    assert no.status_code == 409 and no.json()["detail"].startswith("Place it from its card.")
    assert order(engine, "op-000000000000").status_code == 404
    assert order(engine, pid, broker="paper").status_code == 409          # another broker than the card's
    engine.post(f"/api/order-proposals/{pid}/dismiss", json={})
    assert order(engine, pid).json()["detail"] == "It was dismissed. Nothing was sent."
    assert placed == []
    assert order(engine, "").status_code == 200 and len(placed) == 1       # the ticket's own order is not this module's


def test_a_staged_order_and_an_ask_again_keep_to_the_account(engine, placed):
    pid = propose(engine, symbol="EUR/USD", side="sell", quantity=1, type="limit", price=1.2)["proposal"]["id"]
    assert engine.post(f"/api/order-proposals/{pid}/review", json={"broker": "lse-sim"}).json()["proposal"]["state"] == "reviewed"
    assert order(engine, pid, pending=True).status_code == 200 and len(placed) == 1   # placed from the ticket's strip
    engine.hub.conn = Conn(LSE_API_KEY="another-key")
    assert order(engine, pid, pending=True).status_code == 409 and len(placed) == 1
    assert read(engine, pid)["state"] == "lapsed"
    # an order whose answer was lost, asked again after the account changed
    engine.hub.conn = Conn()
    pid = propose(engine, symbol="EUR/USD", side="sell", quantity=1)["proposal"]["id"]
    claim(engine, pid)
    order(engine, pid)
    engine.post(f"/api/order-proposals/{pid}/settle", json={"state": "unknown", "said": "lost"})
    assert order(engine, pid).status_code == 200 and len(placed) == 3     # asked again on its own account: allowed
    engine.hub.conn = Conn(LSE_API_KEY="another-key")
    assert order(engine, pid).status_code == 409 and len(placed) == 3


def test_a_review_and_a_return_to_open_keep_to_the_account(engine):
    pid = propose(engine, symbol="EUR/USD", side="buy", quantity=1)["proposal"]["id"]
    engine.hub.conn = Conn(LSE_API_KEY="another-key")
    moved = engine.post(f"/api/order-proposals/{pid}/review", json={"broker": "lse-sim"})
    assert moved.status_code == 409 and moved.json()["detail"] == "It has lapsed. " + op.CHANGED
    engine.hub.conn = Conn()
    pid = propose(engine, symbol="EUR/USD", side="buy", quantity=1)["proposal"]["id"]
    claim(engine, pid)
    engine.hub.conn = Conn(LSE_API_KEY="another-key")
    back = engine.post(f"/api/order-proposals/{pid}/settle", json={"state": "proposed", "said": "Not sent."}).json()
    assert (back["proposal"]["state"], back["proposal"]["why"]) == ("lapsed", op.CHANGED)


def test_placed_is_believed_only_of_an_order_the_engine_saw_go_out_checked(engine, placed):
    pid = propose(engine, symbol="EUR/USD", side="buy", quantity=1)["proposal"]["id"]
    claim(engine, pid)                                                    # placed some other way than the bound road
    said = engine.post(f"/api/order-proposals/{pid}/settle", json={"state": "placed", "said": "Filled."}).json()
    assert said["proposal"]["state"] == "unknown" and "Check Positions and Orders" in said["proposal"]["said"]


def test_after_a_restart_an_order_naming_an_old_proposal_is_refused(engine, monkeypatch, placed):
    pid = propose(engine, symbol="EUR/USD", side="buy", quantity=1)["proposal"]["id"]
    claim(engine, pid)
    order(engine, pid)
    engine.post(f"/api/order-proposals/{pid}/settle", json={"state": "unknown", "said": "lost"})
    monkeypatch.setattr(op, "BOOT", "another-run")
    no = order(engine, pid)
    assert no.status_code == 409 and no.json()["detail"].startswith("The Terminal was restarted since it was proposed")
    assert len(placed) == 1


def test_a_key_changed_while_the_demo_account_reconnects_is_said_as_the_account_changed(engine, monkeypatch, placed):
    """the key changed, and the card's next look (or the press, 6 ms later) came while the demo account
    was still connecting again with the new key: it said "disconnected". It is the account that changed."""
    from lse_terminal.engine import config
    pid = propose(engine, symbol="EUR/USD", side="sell", quantity=1)["proposal"]["id"]
    engine.hub.conn = None                                                # apply_lse_key: disconnected, connecting
    monkeypatch.setattr(config, "get_lse_api_key", lambda: "key-of-the-credits1-account")
    got = claim(engine, pid)
    assert got.status_code == 409 and got.json()["detail"] == op.CHANGED
    assert read(engine, pid)["why"] == op.CHANGED
    # disconnected with the same key, or signed out with none: that is what it says
    for key in ("key-of-the-free-account", ""):
        engine.hub.conn = Conn()
        pid = propose(engine, symbol="EUR/USD", side="sell", quantity=1)["proposal"]["id"]
        engine.hub.conn = None
        monkeypatch.setattr(config, "get_lse_api_key", lambda key=key: key)
        assert read(engine, pid)["why"] == "LSE Demo Account was disconnected since it was proposed."
    assert placed == []
