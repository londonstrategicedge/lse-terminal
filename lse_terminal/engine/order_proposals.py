"""Order proposals: the assistant fills in the ticket and the person places the order.

Asked "buy 2 lots of
EUR/USD with a stop at 1.0850", an assistant does not trade. It calls the `terminal` action `propose_order`, which
checks the order as the ticket's account would take it and answers either "Proposed; the person decides" with the
card's facts, or a refusal in a sentence. The chat then shows a card that reads like the ticket (chat-order.js) with
Place order, Review in ticket and Dismiss.

WHAT NOTHING A MODEL SENDS CAN DO. This module never places, closes or changes an order, and has no route that does:
it keeps a record. An order is placed only by the page, on the person's own trusted press, through the ticket's own
road (app.js tpxOrder / tpxPlacePending -> /api/broker/order, which keeps its own held-request record and the by-hand
rule of a live account). Before the page sends anything it claims the proposal here: a claim is granted once, only to
a proposal still open (made by this run of the engine, under ten minutes old), on the account it was made for (the
ticket's broker, still connected, the same account and the same paper or live mode). Everything else answers 409 in a
sentence and the card says the proposal has lapsed. tests/test_order_proposals.py tries a tool call, a made-up page
event, a replayed claim and an old proposal, and none of them reaches the broker.

The record: config/order_proposals.json, the newest KEEP proposals. A proposal's state: proposed -> placing ->
placed | failed | unknown (sent, its answer lost) | proposed (nothing was sent); proposed -> reviewed (handed to the
ticket) | dismissed | lapsed. Each change is pushed to every window ("order_proposal"); a new one as "order_proposed"
with the hosted turn's call id, so its card is drawn while the turn still runs (on a model on LSE credits the tool's
answer reaches the page only at the turn's end).

Routes (the Terminal's own window only): GET /api/order-proposals/{id}; POST .../{id}/claim {broker},
.../{id}/settle {state, said}, .../{id}/review {broker}, .../{id}/dismiss, .../{id}/lapse {why} (the page saw the
ticket leave the proposal's account).

ONE ACCOUNT, AND ONLY THAT ONE. Comparing only the broker's name would let a card proposed on one LSE key's demo
account fill on another's after the key changed. The broker's name
does not say which account an order goes to: the LSE Demo Account is "lse-sim" whatever key is behind it, and a
broker with a practice and a live login is one name too. What does say it is the adapter process the hub runs for
that name: the command and environment it was started with (the LSE key, the broker's stored credentials, the
account it is bound to, the address it reaches) and the connection object itself. A proposal keeps, besides the
account's own words, a keyed digest of those (`login`, keyed with this run's secret: never the key itself, and of no
use after a restart, when every proposal has lapsed anyway) and a token of the connection (`conn`). Any way the
account can change without the name changing starts another process: the key changed (apply_lse_key disconnects and
connects again), signed out and in (clear_lse_key disconnects), credentials or another account chosen
(choose_account), the adapter reconnected; and the engine restarted is BOOT. So: a read (the page asks every few
seconds while a card is open), a review, a claim and a settle compare them, and the order itself is checked again at
/api/broker/order(/pending) when it carries the proposal's id (`at_order`, called by server.py before anything is
handed to the hub), so the moment between the claim and the order is held too. A change lapses the card in words:
"The account changed since this was proposed." Nothing is sent.
Verify: tests/test_order_proposals.py; tests/test_chat_order.mjs (the card).
"""
from __future__ import annotations

import hashlib
import hmac
import json
import math
import os
import re
import threading
import time
import uuid
import weakref
from pathlib import Path

from fastapi import HTTPException, Request
from starlette.concurrency import run_in_threadpool

from lse_terminal.engine import terminal_actions

FILE_NAME = "order_proposals.json"
LAPSE_SECONDS = 600             # ten minutes: older than this, a proposal cannot be placed
PLACING_SECONDS = 900           # a claim not settled in this long was left by a window that went away (the ticket
                                # may ask the person a question first, which waits for them)
KEEP = 200
BOOT = uuid.uuid4().hex[:12]    # this run of the engine: a proposal of another run has lapsed
_SECRET = os.urandom(32)        # this run's key for the login digest (identity["login"]): never kept anywhere
_TOKENS: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()    # a live connection -> its token (identity["conn"])
_tokens_lock = threading.Lock()
SETTLED = {"placed", "failed", "unknown", "proposed"}
CHANGED = "The account changed since this was proposed."
# What says which account an order goes to; the order of the words a change is told in.
_ACCOUNT_KEYS = ("login", "bound", "paper", "account_id", "label", "currency")
_QUICK_KEYS = ("login", "bound", "paper", "conn")       # known without asking the broker anything
_ID = re.compile(r"op-[0-9a-f]{12}")
_engines: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()     # Engine -> the FastAPI app it serves
_books: dict[str, "Book"] = {}
_books_lock = threading.Lock()


class Refusal(HTTPException):
    def __init__(self, sentence: str, status: int = 400):
        super().__init__(status, sentence)


# ── the record ─────────────────────────────────────────────────────────────────────────────────────────────────────
class Book:
    """The proposals of this Terminal, newest last, kept in one JSON file and changed under one lock."""

    def __init__(self, path: Path):
        self.path, self.lock, self.items = path, threading.RLock(), {}
        try:
            for rec in json.loads(path.read_text(encoding="utf-8")).get("proposals", []):
                if isinstance(rec, dict) and isinstance(rec.get("id"), str) and _ID.fullmatch(rec["id"]):
                    self.items[rec["id"]] = rec
        except (OSError, ValueError, AttributeError):
            self.items = {}

    def save(self) -> None:
        with self.lock:
            kept = list(self.items.values())[-KEEP:]
            self.items = {r["id"]: r for r in kept}
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"proposals": kept}, indent=1), encoding="utf-8")
            os.replace(tmp, self.path)

    def get(self, pid: str) -> dict:
        if not isinstance(pid, str) or not _ID.fullmatch(pid):
            raise Refusal("This is not a proposal of this Terminal.", 404)
        with self.lock:
            rec = self.items.get(pid)
        if rec is None:
            raise Refusal("This proposal is not in the Terminal's record.", 404)
        return rec


def book_for(config_dir: Path) -> Book:
    key = str(Path(config_dir).resolve())
    with _books_lock:
        if key not in _books:
            _books[key] = Book(Path(config_dir) / FILE_NAME)
        return _books[key]


def public(rec: dict) -> dict:
    """What the page and the model are told of a proposal (all of it but the account's identity)."""
    return {k: v for k, v in rec.items() if k not in ("identity", "boot", "claimed", "ordered")}


def _lapse(rec: dict, why: str) -> None:
    rec.update(state="lapsed", why=why, settled=round(time.time(), 3))


def due(rec: dict, now: float | None = None) -> bool:
    """Lapse a proposal whose time is up, or which another run of the engine made, or whose claim was left; True when
    the record changed."""
    now = time.time() if now is None else now
    if rec.get("state") == "proposed":
        if rec.get("boot") != BOOT:
            _lapse(rec, "The Terminal was restarted since it was proposed.")
            return True
        if now >= float(rec.get("expires") or 0):
            _lapse(rec, "It is more than ten minutes old.")
            return True
    if rec.get("state") == "placing" and (rec.get("boot") != BOOT or now - float(rec.get("claimed") or 0) > PLACING_SECONDS):
        rec.update(state="unknown", said="The Terminal stopped hearing about it while it was being placed. Check "
                   "Positions and Orders in the dock before placing it again.", settled=round(now, 3))
        return True
    return False


# ── the account the ticket is on, as the broker's own hub knows it ─────────────────────────────────────────────────
def _hub(engine):
    app = _engines.get(engine)
    hub = getattr(getattr(app, "state", None), "broker_hub", None) if app is not None else None
    if hub is None:
        raise Refusal("The Terminal's trading is not running here, so nothing can be proposed.", 503)
    return hub


def ticket_broker(screen) -> str | None:
    """The connection the ticket and the dock are on, from what the page last said it shows (its screen map)."""
    try:
        for region in ((screen or {}).get("terminal") or {}).get("regions") or []:
            if isinstance(region, dict) and region.get("id") == "acct-dock":
                broker = (region.get("data") or {}).get("broker")
                return broker if isinstance(broker, str) and broker else None
    except (AttributeError, TypeError):
        pass
    return None


def _name_of(row: dict, acct: dict) -> str:
    """The account as the ticket's account line names it (app.js tpbRefreshAccount): the account's own label, else
    the broker's name for itself, else its profile's."""
    ident = row.get("identity") if isinstance(row.get("identity"), dict) else {}
    for said in ((acct or {}).get("label"), ident.get("display_name"), row.get("label"), row.get("broker")):
        if isinstance(said, str) and said.strip():
            return " ".join(said.split())[:80]
    return "the account"


def _connection(hub, broker: str):
    """The live connection behind a broker's name, or None when there is none."""
    try:
        return hub.connector(broker)
    except Exception:  # noqa: BLE001 - not connected (LookupError) or not known: no connection to speak of
        return None


def _login_blob(conn) -> str | None:
    if conn is None:
        return None
    env = getattr(conn, "env", None)
    return json.dumps([[str(part) for part in (getattr(conn, "cmd", None) or [])],
                       sorted((str(k), str(v)) for k, v in (env.items() if isinstance(env, dict) else ()))])


def _login(conn) -> str | None:
    """A keyed digest of what the adapter process was started with: its command and its environment, where the LSE
    key behind the demo account, a broker's stored credentials (BRUE_CRED_*), the account it is bound to
    (BRUE_ACCOUNT_ID) and the address it reaches all are. Another key, another login or another account is another
    digest. Keyed with this run's secret, so the record never holds anything a key could be guessed from."""
    blob = _login_blob(conn)
    if blob is None:
        return None
    return hmac.new(_SECRET, blob.encode("utf-8", "surrogatepass"), hashlib.sha256).hexdigest()[:32]


MARK_FILE = "account-mark.secret"


def _kept_secret(config_dir) -> bytes:
    """The key of account_mark: random, made once, kept in the settings folder readable by the person alone, so a
    mark made before a restart is the same mark after it."""
    path = Path(config_dir) / MARK_FILE
    try:
        return bytes.fromhex(path.read_text(encoding="ascii").strip())
    except (OSError, ValueError):
        pass
    secret = os.urandom(32)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="ascii") as f:
            f.write(secret.hex())
    except FileExistsError:
        return bytes.fromhex(path.read_text(encoding="ascii").strip())
    return secret


def account_mark(hub, broker: str, config_dir) -> str | None:
    """What the held record (held_requests.py) keeps as an order's account when the account has no id of its own (the
    LSE Demo Account behind a key, a broker bound to nothing): a keyed digest of the login the adapter was started
    with, the same after a restart, so an Ask again on an order whose answer was lost is refused when the key, the
    login or the account changed since (server.py _mutating). None with no connection."""
    blob = _login_blob(_connection(hub, broker))
    if blob is None:
        return None
    digest = hmac.new(_kept_secret(config_dir), blob.encode("utf-8", "surrogatepass"), hashlib.sha256).hexdigest()
    return "login-" + digest[:24]


def _token(conn) -> str | None:
    """This connection's own token: a connection made again since (the adapter restarted by a disconnect and a
    connect) is another, even with the same login, because the hub makes a new one each time."""
    if conn is None:
        return None
    with _tokens_lock:
        try:
            if conn not in _TOKENS:
                _TOKENS[conn] = uuid.uuid4().hex[:16]
            return _TOKENS[conn]
        except TypeError:       # an object that cannot be weakly held: its id, for this run
            return f"id-{id(conn):x}"


def _key_mark(key) -> str | None:
    """A keyed digest of an LSE key (this run's secret), so a proposal can tell that the key behind
    the demo account changed even while the account is not connected (the moments of a key change's reconnect)."""
    return hmac.new(_SECRET, str(key).encode("utf-8", "surrogatepass"), hashlib.sha256).hexdigest()[:24] if key else None


def _quick(hub, broker: str) -> dict:
    """What says which account an order would go to, known without asking the broker anything."""
    try:
        bound = hub.bound_account(broker)
    except Exception:  # noqa: BLE001 - not known is said as not known
        bound = None
    conn = _connection(hub, broker)
    try:
        paper = bool(hub.is_paper(broker))
    except Exception:  # noqa: BLE001 - not known reads as real money, as the hub reads it
        paper = False
    env = getattr(conn, "env", None) if conn is not None else None
    if conn is not None:                # the key the adapter runs with (the demo account's), when it runs with one
        key = _key_mark(env.get("LSE_API_KEY")) if isinstance(env, dict) else None
    else:                               # none running: the key it would be started with now (the settings')
        try:
            from .config import get_lse_api_key
            key = _key_mark(get_lse_api_key())
        except Exception:  # noqa: BLE001 - not known
            key = None
    return {"broker": broker, "bound": None if bound in (None, "") else str(bound), "paper": paper,
            "login": _login(conn), "conn": _token(conn), "key": key}


def _identity(hub, broker: str, acct: dict) -> dict:
    """What says which account an order would go to: a different one later means the proposal has lapsed."""
    return {**_quick(hub, broker),
            "account_id": None if (acct or {}).get("account_id") is None else str(acct["account_id"]),
            "label": (acct or {}).get("label"), "currency": (acct or {}).get("currency")}


def _why_changed(was: dict, now: dict, name: str, keys=_QUICK_KEYS) -> str:
    """"" when `now` is the account `was` names, else the sentence the card lapses with."""
    was = was if isinstance(was, dict) else {}
    if now.get("conn") is None:
        # Not connected while its key is another than the one it was proposed with (a key change reconnecting):
        # the account changed, and the card says so; with no key, or the same one, it was disconnected
        if was.get("key") and now.get("key") and was["key"] != now["key"]:
            return CHANGED
        return f"{name} was disconnected since it was proposed."
    if any(was.get(k) != now.get(k) for k in _ACCOUNT_KEYS if k in keys or (k in now and k in was)):
        return CHANGED
    if was.get("conn") != now.get("conn"):
        return (f"The connection to {name} was made again since it was proposed, so it is not known to be the same "
                "account.")
    return ""


def account_of(hub, broker: str | None) -> tuple[dict, dict, dict]:
    """(row, account, identity) of the ticket's connection, or a refusal that says why there is none."""
    rows = [r for r in hub.list_brokers() if isinstance(r, dict)]
    live = [r for r in rows if r.get("connected")]
    if not live:
        raise Refusal("No trading account is connected, so nothing can be proposed. The person connects one from the "
                      "account line at the top of the ticket; the LSE Demo Account needs only their LSE key.", 409)
    row = next((r for r in live if r.get("broker") == broker), None)
    # The ticket names its account (the page's screen map); one it names that is not connected (the hosted demo
    # relay included) is not one an order could go to. Named by nobody, the one connected account is the ticket's.
    if row is None and (broker or len(live) > 1):
        raise Refusal("The ticket is not on a connected account just now, so it is not known which account the "
                      "order is for. The person chooses one on the ticket's account line.", 409)
    row = row or live[0]
    try:
        acct = hub.account(row["broker"])
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001 - the broker's own words, as the ticket would show them
        raise Refusal(f"{_name_of(row, {})} did not answer about its account: {str(exc)[:200]}", 502) from None
    acct = acct if isinstance(acct, dict) else {}
    return row, acct, _identity(hub, row["broker"], acct)


# ── the instrument and the order, checked as the ticket's account takes them ───────────────────────────────────────
_TWINS = {"UK": "L", "L": "UK", "CA": "TO", "TO": "CA"}


def _bare(text) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(text or "").upper())


def find_instrument(catalog: list[dict], wanted: str, account: str) -> dict:
    """The instrument of the account's own list that `wanted` names: as written, in another case, with the separators
    left out (EURUSD, EUR_USD and EUR/USD are one), with a London or Toronto suffix's twin, or by its name."""
    wanted = str(wanted or "").strip()
    if not wanted:
        raise Refusal("propose_order needs symbol: the instrument as the account lists it.")
    rows = [s for s in catalog if isinstance(s, dict) and isinstance(s.get("symbol"), str)]
    for test in (lambda s: s["symbol"] == wanted, lambda s: s["symbol"].upper() == wanted.upper()):
        found = [s for s in rows if test(s)]
        if len(found) == 1:
            return found[0]
    names = [wanted]
    head, dot, tail = wanted.rpartition(".")
    if dot and tail.upper() in _TWINS:
        names.append(head + "." + _TWINS[tail.upper()])
    for name in names:
        found = [s for s in rows if _bare(s["symbol"]) == _bare(name) and (name == wanted or "." in s["symbol"])]
        if len(found) == 1:
            return found[0]
        if len(found) > 1:
            raise Refusal(f"{wanted} could be {' or '.join(s['symbol'] for s in found[:4])} on {account}. Say which.")
    found = [s for s in rows if str(s.get("name") or "").strip().lower() == wanted.lower()]
    if len(found) == 1:
        return found[0]
    near = [s["symbol"] for s in rows if _bare(wanted)[:3] and _bare(s["symbol"]).startswith(_bare(wanted)[:3])][:5]
    raise Refusal(f"{wanted} is not on {account}'s list of instruments"
                  + (f"; it has {', '.join(near)}." if near else ".") + " Propose one it lists.")


def unit_of(spec: dict) -> str:
    """The size's unit as the ticket names it (app.js tpxRenderMargin): a contract of many units is lots, a share is
    shares, anything else units."""
    try:
        size = float(spec.get("contract_size") if spec.get("contract_size") is not None else 1)
    except (TypeError, ValueError):
        size = 1.0
    cls = str(spec.get("asset_class") or "").lower()
    return "lot" if size > 1 else "share" if cls in ("stock", "equity", "etf") else "unit"


def units(value, unit: str) -> str:
    """A size with its unit: 1 lot, 0.5 lots, 10 shares."""
    return f"{figure(value)} {unit}{'' if float(value) == 1 else 's'}"


def figure(value) -> str:
    """A size as the ticket's box shows it: no trailing zeros, no exponent."""
    text = f"{float(value):.10f}".rstrip("0").rstrip(".")
    return text if text not in ("", "-0") else "0"


def price_text(value, digits) -> str:
    """A price as the ticket's line says it (app.js acdPxLine): every place the broker declares."""
    if isinstance(digits, int) and 0 <= digits <= 12:
        return f"{float(value):.{digits}f}"
    return figure(value)


def _number(args: dict, key: str, label: str, positive: bool = True):
    value = args.get(key)
    if value in (None, ""):
        return None
    try:
        value = float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        raise Refusal(f"{label} must be a number, not {str(args.get(key))[:30]!r}.") from None
    if not math.isfinite(value) or (positive and value <= 0):
        raise Refusal(f"{label} must be a number above zero.")
    return value


def _on_tick(value: float, spec: dict) -> bool:
    try:
        tick = float(spec.get("tick_size") or 0)
    except (TypeError, ValueError):
        tick = 0.0
    if not tick > 0:
        return True
    steps = value / tick
    return abs(steps - round(steps)) < 1e-6


def check_order(args: dict, spec: dict, caps: dict, quote: dict | None, account: str) -> dict:
    """The order's own parameters, checked as the account takes them; a refusal names what to change."""
    symbol, digits = spec["symbol"], spec.get("digits")
    # A parameter of another name is not guessed at: a stop loss sent as "sl" and dropped would be an order without
    # the stop the person asked for.
    other = [k for k in args if k not in SPEC["params"]]
    if other:
        raise Refusal(f"propose_order takes {', '.join(SPEC['params'])}; {', '.join(map(str, other[:4]))} "
                      f"{'is' if len(other) == 1 else 'are'} not among them.")
    side = str(args.get("side") or "").strip().lower()
    if side not in ("buy", "sell"):
        raise Refusal("side must be buy or sell.")
    if args.get("type") in (None, "") and args.get("price") not in (None, ""):
        raise Refusal("A price was given with no type: say type limit or stop for an order that rests at that "
                      "price, or leave price out for an order at market.")
    otype = str(args.get("type") or "market").strip().lower()
    if otype not in ("market", "limit", "stop"):
        raise Refusal("type must be market, limit or stop.")
    if spec.get("tradable") is False or str(spec.get("trade_mode") or "full").lower() in ("disabled", "close_only"):
        raise Refusal(f"{symbol} cannot be traded on {account} just now.")
    mode = str(spec.get("trade_mode") or "full").lower()
    if (mode == "long_only" and side == "sell") or (mode == "short_only" and side == "buy"):
        raise Refusal(f"{account} takes only {'buy' if mode == 'long_only' else 'sell'} orders on {symbol}.")
    qty = _number(args, "quantity", "quantity")
    if qty is None:
        raise Refusal("propose_order needs quantity, the size in the account's own unit.")
    unit = unit_of(spec)
    lo, hi, step = (spec.get(k) for k in ("min_qty", "max_qty", "lot_step"))
    if isinstance(lo, (int, float)) and lo > 0 and qty < lo - 1e-12:
        raise Refusal(f"{units(qty, unit)} is below the smallest size {symbol} takes on {account}: {units(lo, unit)}.")
    if isinstance(hi, (int, float)) and hi > 0 and qty > hi + 1e-12:
        raise Refusal(f"{units(qty, unit)} is above the largest size {symbol} takes on {account}: {units(hi, unit)}.")
    if isinstance(step, (int, float)) and step > 0 and abs(qty / step - round(qty / step)) > 1e-7:
        raise Refusal(f"{figure(qty)} is not a size {symbol} takes on {account}: it goes in steps of "
                      f"{units(step, unit)}.")
    price = _number(args, "price", "price")
    if otype == "market":
        price = None
    else:
        orders = (caps or {}).get("orders") if isinstance((caps or {}).get("orders"), dict) else {}
        kinds = orders.get("pending_types") or (["limit", "stop"] if orders.get("pending") else [])
        if not orders.get("pending") or otype not in kinds:
            raise Refusal(f"{account} takes orders at market only" + (f" and {', '.join(kinds)} orders" if orders.get(
                "pending") and kinds else "") + f", not {otype} orders.")
        if price is None:
            raise Refusal(f"A {otype} order needs price: the level it rests at.")
    stop_loss = _number(args, "stop_loss", "stop_loss")
    take_profit = _number(args, "take_profit", "take_profit")
    for label, value in (("price", price), ("stop loss", stop_loss), ("take profit", take_profit)):
        if value is not None and not _on_tick(value, spec):
            raise Refusal(f"{figure(value)} is not a {label} {symbol} trades at on {account}: its prices step by "
                          f"{figure(spec.get('tick_size'))}.")
    # Where the order goes in: its own level, or at market the side it fills at (buy at the ask, sell at the bid).
    entry = price
    if entry is None and isinstance(quote, dict):
        entry = quote.get("ask" if side == "buy" else "bid")
        entry = float(entry) if isinstance(entry, (int, float)) and entry > 0 else None
    below, above = ("stop loss", "take profit") if side == "buy" else ("take profit", "stop loss")
    low = stop_loss if side == "buy" else take_profit
    high = take_profit if side == "buy" else stop_loss
    where = f"the {otype} price {price_text(entry, digits)}" if price is not None else (
        f"the {'ask' if side == 'buy' else 'bid'} now, {price_text(entry, digits)}" if entry else "")
    if entry is not None:
        if low is not None and low >= entry:
            raise Refusal(f"A {side} order's {below} goes below {where}; {price_text(low, digits)} is not.")
        if high is not None and high <= entry:
            raise Refusal(f"A {side} order's {above} goes above {where}; {price_text(high, digits)} is not.")
    elif low is not None and high is not None and low >= high:
        raise Refusal(f"A {side} order's {below} goes below its {above}.")
    return {"side": side, "type": otype, "qty": qty, "unit": unit, "price": price, "stop_loss": stop_loss,
            "take_profit": take_profit}


def summary(rec: dict) -> str:
    """The order in one line, as the card says it: BUY 2 lots EUR/USD at market, stop loss 1.08500."""
    at = "at market" if rec["type"] == "market" else f"{rec['type']} at {price_text(rec['price'], rec.get('digits'))}"
    bits = [f"{rec['side'].upper()} {units(rec['qty'], rec['unit'])} {rec['symbol']} {at}"]
    for key, label in (("stop_loss", "stop loss"), ("take_profit", "take profit")):
        if rec.get(key) is not None:
            bits.append(f"{label} {price_text(rec[key], rec.get('digits'))}")
    return ", ".join(bits)


# ── the action every assistant has ─────────────────────────────────────────────────────────────────────────────────
SPEC = {
    "line": ("A card in the chat that the person places with its Place order; the ticket is not filled in. "
             "You never place it; it lapses in ten minutes."),
    "params": {
        "symbol": {"type": "string", "description": "the instrument as the account lists it (EUR/USD, AAPL)"},
        "side": {"type": "string", "enum": ["buy", "sell"]},
        "quantity": {"type": "number", "description": "size in the account's unit: lots, shares or units"},
        "type": {"type": "string", "enum": ["market", "limit", "stop"], "description": "market when not said"},
        "price": {"type": "number", "description": "the level of a limit or stop order"},
        "stop_loss": {"type": "number"},
        "take_profit": {"type": "number"},
        "reason": {"type": "string", "description": "why, in a short line the card shows"},
    },
    "required": ["symbol", "side", "quantity"],
    "acts": False,      # proposing changes nothing: the card's Place order is the person's own decision
}


def propose(args: dict, call) -> dict:
    """The action's handler: check the order as the ticket's account would take it, keep it, tell the page. A refusal
    is told to the page too, so the card says why while a hosted turn still runs."""
    if call.hosted:
        raise Refusal("Orders are proposed in the Terminal on the person's own computer, not here.", 403)
    if call.door == "mcp":
        raise Refusal("An order is proposed in the Terminal's own chat, where the person places it with a press. "
                      "Ask the assistant in the Terminal for it.", 403)
    try:
        return _propose(args, call)
    except HTTPException as no:
        try:
            call.push({"type": "order_refused", "card": str(call.card or "")[:80], "door": call.door,
                       "detail": str(no.detail)[:400]})
        except Exception:  # noqa: BLE001 - the model is told regardless
            pass
        raise


def _propose(args: dict, call) -> dict:
    hub = _hub(call.engine)
    row, acct, ident = account_of(hub, ticket_broker(call.screen))
    broker, account = row["broker"], _name_of(row, acct)
    try:
        catalog = hub.catalog(broker)
    except Exception as exc:  # noqa: BLE001 - the broker's own words
        raise Refusal(f"{account} did not give its list of instruments: {str(getattr(exc, 'detail', exc))[:200]}",
                      502) from None
    spec = find_instrument(catalog, str(args.get("symbol") or ""), account)
    try:
        quote = (hub.latest_quotes(broker) or {}).get(spec["symbol"])
    except Exception:  # noqa: BLE001 - no price known: the stops are checked against each other only
        quote = None
    order = check_order(args, spec, row.get("capabilities") or {}, quote, account)
    now = time.time()
    live = not ident["paper"]
    reason = " ".join(str(args.get("reason") or "").split())[:160]
    rec = {"id": "op-" + uuid.uuid4().hex[:12], "boot": BOOT, "state": "proposed", "why": "", "said": "",
           "created": round(now, 3), "expires": round(now + LAPSE_SECONDS, 3), "settled": None,
           "broker": broker, "account": {"name": account, "live": live, "currency": acct.get("currency") or None},
           "identity": ident, "symbol": spec["symbol"], "name": str(spec.get("name") or "")[:80],
           "asset_class": spec.get("asset_class"), "digits": spec.get("digits") if isinstance(spec.get("digits"), int)
           else None, **order, "reason": reason, "card": str(call.card or "")[:80], "door": call.door}
    book = book_for(call.config_dir())
    with book.lock:
        book.items[rec["id"]] = rec
        book.save()
    call.push({"type": "order_proposed", "card": rec["card"], "door": call.door, "proposal": public(rec)})
    where = f"{account}, a LIVE account: placed, it is a real order with real money" if live else (
        f"{account}, a demo account")
    return {"proposed": True, "proposal": public(rec),
            "said": (f"Proposed; the person decides. The card in the chat reads: {summary(rec)}, on {where}. Nothing "
                     "is placed until they press Place order on it, and it lapses in ten minutes. Tell them in a "
                     "line what you proposed and why; do not say it was placed.")}


terminal_actions.register_action("propose_order", SPEC, propose)


# ── the page's routes ──────────────────────────────────────────────────────────────────────────────────────────────
def _changed(ctx, rec: dict) -> None:
    try:
        ctx.push({"type": "order_proposal", "proposal": public(rec)})
    except Exception:  # noqa: BLE001 - the window that asked has its answer regardless
        pass


def claim(ctx, hub, pid: str, broker: str) -> dict:
    """Grant the page one placing of a proposal, or refuse in a sentence (the proposal is then lapsed)."""
    book = book_for(ctx.config_dir())
    rec = book.get(pid)
    with book.lock:
        if due(rec):
            book.save()
            _changed(ctx, rec)
        if rec["state"] != "proposed":
            raise Refusal(_not_open(rec), 409)
        # held while the broker is asked, so a second press or window finds it taken
        rec.update(state="placing", claimed=round(time.time(), 3))
    why = ""
    try:
        if broker != rec["broker"]:
            why = f"The ticket is now on another account than {rec['account']['name']}."
        else:
            why = _why_changed(rec.get("identity"), _quick(hub, broker), rec["account"]["name"])
            if not why:         # the account's own words too, asked of the broker once, at the press
                row, acct, ident = account_of(hub, broker)
                why = _why_changed(rec.get("identity"), ident, rec["account"]["name"], _ACCOUNT_KEYS + ("conn",))
    except HTTPException as exc:
        why = f"{rec['account']['name']} cannot be reached: {exc.detail}"
    except Exception:  # noqa: BLE001 - an account that cannot be read is not the one proposed on
        why = f"{rec['account']['name']} could not be read just now."
    with book.lock:
        if why:
            _lapse(rec, why)
        book.save()
    _changed(ctx, rec)
    if why:
        raise Refusal(why, 409)
    return public(rec)


def _not_open(rec: dict) -> str:
    return {"placing": "It is being placed already.", "placed": "It was placed already.",
            "failed": "It was refused already; propose it again.", "unknown": "It was sent already.",
            "dismissed": "It was dismissed.", "reviewed": "It was handed to the ticket; place it there.",
            "lapsed": "It has lapsed. " + str(rec.get("why") or "")}.get(rec["state"], "It is not open.").strip()


def settle(ctx, pid: str, state: str, said: str, hub=None) -> dict:
    """What became of a claimed proposal, as the page heard it from the ticket's road. A placing the order route never
    saw (at_order: the account checked as the order went out) is not taken as placed: it is said as not known. One
    that sent nothing opens again only on the account it was made for."""
    if state not in SETTLED:
        raise Refusal("state must be placed, failed, unknown or proposed.")
    book = book_for(ctx.config_dir())
    rec = book.get(pid)
    with book.lock:
        if rec["state"] == "lapsed" and state != "placed":
            return public(rec)          # the order route lapsed it while it was being placed: nothing was sent
        if rec["state"] != "placing":
            raise Refusal("Only a proposal being placed is settled. " + _not_open(rec), 409)
        said = " ".join(str(said or "").split())[:400]
        if state == "placed" and not rec.get("ordered"):
            state, said = "unknown", ("The Terminal did not see this order go out with its account checked. Check "
                                      "Positions and Orders in the dock before placing it again.")
        rec.update(state=state, said=said, settled=round(time.time(), 3))
        rec.pop("claimed", None)
        if state == "proposed":         # nothing was sent: open again until its time is up, on its own account
            rec["settled"] = None
            due(rec)
            if rec["state"] == "proposed" and hub is not None:
                why = _why_changed(rec.get("identity"), _quick(hub, rec["broker"]), rec["account"]["name"])
                if why:
                    _lapse(rec, why)
        book.save()
    _changed(ctx, rec)
    return public(rec)


# What the order route lets through with a proposal's id: one being placed from its card, one whose answer was lost
# and is asked again under its client_id, and one handed to the ticket (its staged limit or stop).
_ORDERABLE = ("placing", "unknown", "reviewed")


def at_order(ctx, pid, broker: str) -> None:
    """Called by /api/broker/order and /api/broker/order/pending before anything reaches the hub, when the order
    carries a proposal's id (the card's Place order, a staged limit or stop of Review in ticket, an Ask again of
    either): the order goes out only on the account the proposal was made for, else a 409 in a sentence, and the
    proposal lapses. An order without one is the ticket's own and is not this module's."""
    if pid in (None, ""):
        return
    hub = _hub(ctx)
    book = book_for(ctx.config_dir())
    rec = book.get(str(pid))
    with book.lock:
        if due(rec):
            book.save()
            _changed(ctx, rec)
        if rec["state"] not in _ORDERABLE:
            raise Refusal(("Place it from its card. " if rec["state"] == "proposed" else "") + _not_open(rec)
                          + " Nothing was sent.", 409)
        if rec.get("boot") != BOOT:
            raise Refusal("The Terminal was restarted since it was proposed. Check Positions and Orders in the dock; "
                          "nothing was sent.", 409)
        name = rec["account"]["name"]
        why = (f"The ticket is now on another account than {name}." if str(broker or "") != rec["broker"]
               else _why_changed(rec.get("identity"), _quick(hub, rec["broker"]), name))
        if why:
            if rec["state"] in ("placing", "reviewed"):
                _lapse(rec, why)
                rec.pop("claimed", None)
            book.save()
        else:
            rec["ordered"] = round(time.time(), 3)
            book.save()
    if why:
        _changed(ctx, rec)
        raise Refusal(why + " Nothing was sent.", 409)


def review(ctx, pid: str, broker: str, hub=None) -> dict:
    """Hand an open proposal to the ticket: from then on it is the ticket's to place, not the card's."""
    book = book_for(ctx.config_dir())
    rec = book.get(pid)
    with book.lock:
        due(rec)
        if rec["state"] == "proposed" and broker != rec["broker"]:
            _lapse(rec, f"The ticket is now on another account than {rec['account']['name']}.")
        if rec["state"] == "proposed" and hub is not None:
            why = _why_changed(rec.get("identity"), _quick(hub, rec["broker"]), rec["account"]["name"])
            if why:
                _lapse(rec, why)
        if rec["state"] != "proposed":
            book.save()
            _changed(ctx, rec)
            raise Refusal(_not_open(rec), 409)
        rec.update(state="reviewed", settled=round(time.time(), 3))
        book.save()
    _changed(ctx, rec)
    return public(rec)


def dismiss(ctx, pid: str) -> dict:
    book = book_for(ctx.config_dir())
    rec = book.get(pid)
    with book.lock:
        due(rec)
        if rec["state"] not in ("proposed", "lapsed"):
            raise Refusal(_not_open(rec), 409)
        rec.update(state="dismissed", settled=round(time.time(), 3))
        book.save()
    _changed(ctx, rec)
    return public(rec)


def lapse(ctx, pid: str, why: str) -> dict:
    """The page saw the ticket leave the proposal's account (a disconnect, another account chosen): it has lapsed, and
    stays lapsed if the account comes back, as the card said."""
    book = book_for(ctx.config_dir())
    rec = book.get(pid)
    with book.lock:
        due(rec)
        if rec["state"] == "proposed":
            _lapse(rec, " ".join(str(why or "").split())[:200] or "It can no longer be placed.")
        book.save()
    _changed(ctx, rec)
    return public(rec)


def read(ctx, pid: str, hub=None) -> dict:
    """A proposal as it stands: lapsed when its time is up, the engine was restarted, or the account under it is no
    longer the one it was made for (asked every few seconds by a window that shows its card, so the card says so
    before anyone presses it, in every window). A proposal handed to the ticket lapses the same way, and the ticket
    lets its staged order go."""
    book = book_for(ctx.config_dir())
    rec = book.get(pid)
    with book.lock:
        changed = due(rec)
        if rec["state"] in ("proposed", "reviewed") and hub is not None:
            why = _why_changed(rec.get("identity"), _quick(hub, rec["broker"]), rec["account"]["name"])
            if why:
                _lapse(rec, why)
                changed = True
        if changed:
            book.save()
    if changed:
        _changed(ctx, rec)
    return public(rec)


def register(app, guard, json_body, ctx):
    """The card's routes (the Terminal's own window only), added once at start-up by server.py."""
    _engines[ctx] = app

    def hub():
        return _hub(ctx)

    def hub_if_any():
        try:
            return _hub(ctx)
        except HTTPException:
            return None

    @app.get("/api/order-proposals/{pid}")
    async def proposal_read(pid: str, request: Request):
        guard(request, False)
        return {"proposal": await run_in_threadpool(read, ctx, pid, hub_if_any())}

    @app.post("/api/order-proposals/{pid}/claim")
    async def proposal_claim(pid: str, request: Request):
        guard(request)
        body = await json_body(request, 4096)
        return {"proposal": await run_in_threadpool(claim, ctx, hub(), pid, str(body.get("broker") or ""))}

    @app.post("/api/order-proposals/{pid}/settle")
    async def proposal_settle(pid: str, request: Request):
        guard(request)
        body = await json_body(request, 4096)
        return {"proposal": await run_in_threadpool(settle, ctx, pid, str(body.get("state") or ""),
                                                    str(body.get("said") or ""), hub_if_any())}

    @app.post("/api/order-proposals/{pid}/review")
    async def proposal_review(pid: str, request: Request):
        guard(request)
        body = await json_body(request, 4096)
        return {"proposal": await run_in_threadpool(review, ctx, pid, str(body.get("broker") or ""), hub_if_any())}

    @app.post("/api/order-proposals/{pid}/lapse")
    async def proposal_lapse(pid: str, request: Request):
        guard(request)
        body = await json_body(request, 4096)
        return {"proposal": await run_in_threadpool(lapse, ctx, pid, str(body.get("why") or ""))}

    @app.post("/api/order-proposals/{pid}/dismiss")
    async def proposal_dismiss(pid: str, request: Request):
        guard(request)
        await json_body(request, 4096)
        return {"proposal": await run_in_threadpool(dismiss, ctx, pid)}
