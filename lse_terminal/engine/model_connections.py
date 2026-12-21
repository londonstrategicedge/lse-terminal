"""Desktop model connections. Managed messages use the Backtesting IDE's account and runner."""
import asyncio
import contextvars
from collections import OrderedDict
from contextlib import closing
from dataclasses import dataclass
import hashlib
import hmac
import ipaddress
import json
import math
import os
import re
import sqlite3
import time
import uuid
from urllib.parse import urlsplit

import httpx
from fastapi import HTTPException, Request
from fastapi.responses import StreamingResponse

from . import lse_mcp
from .approve_bridge import CAPABILITY_TOOLS
from .config import config_dir, get_lse_api_key
from .model_authoring import AUTHOR_PROMPT, StrategyStream, authoring_requested
from .model_protocols import chat_request, claude_headers, stream_choices
from lse_terminal.backtest.starters import STARTERS

MANAGED_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,99}")
_RESERVED_MODEL_IDS = {"lse", "claude", "codex"}
_CONNECTION_SALT = os.urandom(32)
STRATEGIES = dict(STARTERS)
READ_TOOLS = {"list_datasets", "get_candles", "get_economics", "read_guide", "get_positions", "get_fills",
              # since 2026-12-08: London Strategic Edge's own data server (engine/lse_mcp.py) and the person's skills
              "lse_data", "list_skills", "read_skill"}
# Personal inference is not restricted by the hosted relay's eight-tool limit. BYOK uses
# the full native local capability menu; dispatch, consent and data restrictions remain engine-side.
ACT_TOOLS = {"import_lse_data", "save_skill", "my_tools", "terminal"}
PERSONAL_TOOLS = ("run_backtest", "get_fills", "get_positions", "get_candles", "list_datasets",
                  "run_montecarlo", "run_walkforward", "get_economics", "import_lse_data",
                  "list_ml_models", "generate_ml_blueprint", "build_ml_dataset", "run_ml_blueprint",
                  "get_ml_job", "open_in_app", "list_research", "read_research_paper", "read_guide",
                  "web_search", "fetch_url", "browse", "run_python", "remember", "recall",
                  "list_workspace", "read_workspace_file", "write_workspace_file", "lse_data",
                  "list_skills", "read_skill", "save_skill", "my_tools", "terminal")
# The Terminal's own tools an LSE-credit model may call. The service's tools run on its box; these run here, and
# the engine posts what they answered back into the turn that asked (stream_ide). The service takes eight: these
# are all eight (terminal is declared only while it has an action), so a later tool lives inside my_tools or terminal.
CLIENT_TOOLS = ("import_lse_data", "list_datasets", "lse_data", "list_skills", "read_skill", "save_skill",
                "my_tools", "terminal")
CLIENT_RESULT_CHARS = 150_000
BACKTEST = {"type": "function", "function": {"name": "backtest_strategy",
    "description": "Backtest a built-in strategy on local imported candles or the demo feed.",
    "parameters": {"type": "object", "properties": {
        "strategy": {"type": "string", "enum": list(STRATEGIES)},
        "provider": {"type": "string", "enum": ["userdata", "demo"]},
        "symbol": {"type": "string"}, "timeframe": {"type": "string"}},
        "required": ["strategy", "provider", "symbol", "timeframe"]}}}
LOCAL_PROMPT = ("You are the research assistant in LSE Terminal. Use the tools for market figures. "
                "Name the data source and timeframe when reporting a backtest. A drafted strategy "
                "that has not been run must be described as untested. When the person asks for data "
                "(to pull, download, import or save it), download it with import_lse_data and say what "
                "was saved: do not ask them to confirm and do not send them to a form. For a price, a company's "
                "figures, earnings, the economic calendar or a yield, read it with lse_data. The person's saved "
                "skills are in list_skills: when a request matches one, read_skill and follow it; when they ask "
                "you to remember how to do something, save_skill.")


@dataclass(frozen=True)
class Provider:
    label: str
    base: str
    keys_url: str
    preferred: tuple[str, ...]
    help_url: str = ""


PROVIDERS = {
    "gemini": Provider("Google Gemini", "https://generativelanguage.googleapis.com/v1beta/openai", "https://aistudio.google.com/apikey", ("gemini-flash-latest", "gemini-3.5-flash", "gemini-2.5-flash")),
    "openai": Provider("OpenAI", "https://api.openai.com/v1", "https://platform.openai.com/api-keys", ("gpt-5-mini", "gpt-4.1-mini", "gpt-4o-mini")),
    "anthropic": Provider("Anthropic (Claude)", "https://api.anthropic.com/v1", "https://platform.claude.com/settings/keys", ()),
    "azure": Provider("Microsoft Azure OpenAI", "", "https://ai.azure.com/", ()),
    "deepseek": Provider("DeepSeek", "https://api.deepseek.com", "https://platform.deepseek.com/api_keys", ("deepseek-flash", "deepseek-v4-flash", "deepseek-chat")),
    "glm": Provider("Z.AI (GLM)", "https://api.z.ai/api/paas/v4", "https://z.ai/manage-apikey/apikey-list", ("glm-5.3-flash", "glm-4.7-flash", "glm-4.5-flash")),
    "kimi": Provider("Kimi (Moonshot AI)", "https://api.moonshot.ai/v1", "https://platform.kimi.ai/console/api-keys", ()),
    "groq": Provider("Groq", "https://api.groq.com/openai/v1", "https://console.groq.com/keys", ("openai/gpt-oss-20b",)),
    "lmstudio": Provider("LM Studio", "http://localhost:1234/v1", "", (), "https://lmstudio.ai/docs/developer/openai-compat"),
    "ollama": Provider("Ollama", "http://localhost:11434/v1", "", (), "https://docs.ollama.com/quickstart"),
    "openrouter": Provider("OpenRouter", "https://openrouter.ai/api/v1", "https://openrouter.ai/settings/keys", ("openrouter/free", "openrouter/auto")),
}


def provider_for(base):
    normalized = base.rstrip("/")
    aliases = {"https://api.deepseek.com/v1": "deepseek", "http://127.0.0.1:11434/v1": "ollama",
               "http://[::1]:11434/v1": "ollama"}
    return aliases.get(normalized) or next((key for key, spec in PROVIDERS.items() if normalized == spec.base), None)


def chat_models(provider, entries):
    offered = []
    for row in entries:
        if not isinstance(row, dict) or row.get("active") is False:
            continue
        model = row.get("id", "")
        if provider == "gemini":
            if "generateContent" not in (row.get("supportedGenerationMethods") or []):
                continue
            model = (row.get("name") or "").removeprefix("models/")
        if not isinstance(model, str) or not model or len(model) > 200:
            continue
        if provider == "gemini" and not model.startswith("gemini-"):
            continue
        if provider == "openai" and not model.startswith(("gpt-", "o1", "o3", "o4")):
            continue
        if provider == "glm" and not model.startswith("glm-"):
            continue
        if any(word in model.lower() for word in ("embed", "whisper", "transcri", "-tts", "-audio", "-image", "realtime", "rerank", "imagen", "moderation", "deep-research", "guard")):
            continue
        if provider == "openrouter" and "text" not in (row.get("architecture") or {}).get("output_modalities", ["text"]):
            continue
        offered.append(model)
    return list(dict.fromkeys(offered))[:1500]


def azure_base(endpoint):
    if isinstance(endpoint, str) and len(endpoint) <= 512:
        match = re.fullmatch(
            r"https://([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.(?:openai|services\.ai)\.azure\.com)(?:/openai/v1)?/?",
            endpoint.strip(), flags=re.IGNORECASE | re.ASCII)
        if match:
            return "https://" + match[1].lower() + "/openai/v1"
    raise HTTPException(400, "Enter the HTTPS resource endpoint from Azure OpenAI or Microsoft Foundry.")


def preset_fields(body):
    key = body.get("preset")
    if not isinstance(key, str) or key not in PROVIDERS:
        raise HTTPException(400, "Choose a listed provider or use a custom endpoint.")
    spec = PROVIDERS[key]
    # The same validation also bounds the optional model and the secret. The
    # official destination comes from the preset, regardless of client input.
    asked = body.get("model", "")
    base = azure_base(body.get("base")) if key == "azure" else spec.base
    profile = profile_from({"base": base, "label": spec.label, "model": asked or "auto",
                            "key": body.get("key", ""), "tools": body.get("tools", True)})
    secret = profile[4]
    if spec.keys_url and not secret:
        raise HTTPException(400, "Enter your " + spec.label + " API key.")
    return key, profile


# Fresh discoveries are per provider and credential, never shared across keys.
# The cache contains model IDs and an opaque digest, no provider key.
_catalogues = OrderedDict()
CATALOGUE_TTL = 300
CATALOGUE_STALE = 3600
CATALOGUE_SIZE = 64


async def discover_models(key, secret, *, refresh=False):
    spec = PROVIDERS[key]
    if key == "azure":
        raise HTTPException(422, "Enter the deployment name from your Azure resource.")
    digest = hmac.new(_CONNECTION_SALT, f"{key}\0{secret}".encode(), hashlib.sha256).digest()
    cached = _catalogues.get(digest)
    if cached and not refresh and time.monotonic() - cached[0] < CATALOGUE_TTL:
        _catalogues.move_to_end(digest)
        return {"models": cached[2], "provenance": "cached", "checked_at": cached[1]}

    headers = {"Authorization": "Bearer " + secret} if secret else {}
    try:
        async with client(10) as http:
            if key == "openrouter":
                await checked(await http.get(spec.base + "/key", headers=headers))
            if key == "gemini":
                response = await http.get("https://generativelanguage.googleapis.com/v1beta/models",
                                          headers={"x-goog-api-key": secret}, params={"pageSize": 1000})
            elif key == "anthropic":
                response = await http.get(spec.base + "/models", headers=claude_headers(secret), params={"limit": 1000})
            else:
                response = await http.get(spec.base + "/models", headers=headers)
            await checked(response)
            listing = response.json()
            entries = listing.get("models" if key == "gemini" else "data")
            if not isinstance(entries, list):
                raise ValueError
            models = chat_models(key, entries)
    except HTTPException as exc:
        if exc.status_code in (401, 403):
            _catalogues.pop(digest, None)
        if exc.status_code < 500 and exc.status_code != 429:
            raise
        if exc.status_code == 429 and (not cached or time.monotonic() - cached[0] >= CATALOGUE_STALE):
            raise
        models = None
    except (httpx.HTTPError, ValueError, AttributeError, TypeError):
        models = None

    if models is None:
        if cached and time.monotonic() - cached[0] < CATALOGUE_STALE:
            return {"models": cached[2], "provenance": "offline", "checked_at": cached[1]}
        detail = ("Start " + spec.label + " on this computer, then try again.") if not spec.keys_url else "Try again or check your network connection."
        raise HTTPException(502, "Could not read the models from " + spec.label + ". " + detail)

    entry = (time.monotonic(), int(time.time()), models)
    _catalogues[digest] = entry
    _catalogues.move_to_end(digest)
    if len(_catalogues) > CATALOGUE_SIZE:
        _catalogues.popitem(last=False)
    return {"models": models, "provenance": "live", "checked_at": entry[1]}


async def preset_profile(body):
    key, profile = preset_fields(body)
    spec = PROVIDERS[key]
    asked = body.get("model", "")
    if key == "azure":
        if not asked:
            raise HTTPException(400, "Enter the deployment name shown in your Azure resource.")
        return profile, "deployment"
    if body.get("pinned") is True:
        if not asked:
            raise HTTPException(400, "Enter an exact model ID to pin this connection.")
        return profile, "pinned"
    result = await discover_models(key, profile[4])
    models = result["models"]
    if result["provenance"] == "offline":
        raise HTTPException(503, "The provider is offline. Refresh, or pin an exact model ID.")
    if not models:
        detail = "Download a chat model in Ollama first." if key == "ollama" else "This account returned no supported chat models."
        raise HTTPException(422, detail)
    if asked and profile[3] not in models:
        raise HTTPException(422, "This model is unavailable for your key. Clear the model field to select one automatically.")
    model = profile[3] if asked else next((m for m in spec.preferred if m in models), models[0])
    return (*profile[:3], model, *profile[4:]), "discovered"


def store():
    path = config_dir() / "model-connections.sqlite3"
    path.parent.mkdir(parents=True, exist_ok=True)
    os.close(os.open(path, os.O_CREAT | os.O_WRONLY, 0o600))
    db = sqlite3.connect(path, timeout=5)
    db.row_factory = sqlite3.Row
    db.execute("CREATE TABLE IF NOT EXISTS profiles (id TEXT PRIMARY KEY, label TEXT, base TEXT, model TEXT, secret TEXT, tools INTEGER)")
    db.execute("CREATE TABLE IF NOT EXISTS profile_catalogues (id TEXT PRIMARY KEY, preset TEXT, provenance TEXT NOT NULL)")
    db.execute("CREATE TABLE IF NOT EXISTS profile_verifications (id TEXT PRIMARY KEY, checked_at INTEGER NOT NULL)")
    db.execute("CREATE TABLE IF NOT EXISTS accounts (site TEXT PRIMARY KEY, token TEXT NOT NULL)")
    return db


def site():
    # Production's site on every channel, the Demo's included (testers outside our addresses cannot reach the
    # replica); a replica test chooses lsedemo.com itself with LSE_TERMINAL_IDE_ENV=demo.
    domain = "lsedemo.com" if os.environ.get("LSE_TERMINAL_IDE_ENV") == "demo" else "londonstrategicedge.com"
    return "https://" + domain, "https://api." + domain + "/chatbot-api/terminal"


def client(timeout=45):
    return httpx.AsyncClient(timeout=httpx.Timeout(timeout, connect=10), follow_redirects=False, trust_env=False,
                             headers={"User-Agent": "lse-terminal/desktop"})


def profile_from(body):
    def field(key, limit, required=True):
        val = body.get(key, "")
        if not isinstance(val, str) or len(val) > limit or any(ord(c) < 32 for c in val):
            raise ValueError
        val = val.strip()
        if required and not val:
            raise ValueError
        return val
    try:
        base = field("base", 512).rstrip("/")
        url = urlsplit(base)
        host = url.hostname
        _ = url.port
        if not host or url.username is not None or url.password is not None or url.query or url.fragment or "\\" in base:
            raise ValueError
        try:
            local = ipaddress.ip_address(host).is_loopback
        except ValueError:
            local = host == "localhost"
        if url.scheme != "https" and not (url.scheme == "http" and local):
            raise ValueError
        return ("ext-" + uuid.uuid4().hex, field("label", 72), base, field("model", 200),
                field("key", 4096, False), int(body.get("tools", True) is True))
    except ValueError:
        raise HTTPException(400, "Enter a name, model ID and HTTPS API base URL. A loopback server may use HTTP.") from None


def account():
    with closing(store()) as db:
        row = db.execute("SELECT token FROM accounts WHERE site=?", (site()[0],)).fetchone()
        return row["token"] if row else ""


def forget_pairing():
    # A later sign-out must not reconnect a previously paired, different account.
    if (config_dir() / "model-connections.sqlite3").exists():
        with closing(store()) as db, db:
            db.execute("DELETE FROM accounts WHERE site=?", (site()[0],))


def managed_connection():
    """Snapshot the credential together with its issuer before making an HTTP request."""
    key = get_lse_api_key()
    if key:
        # Production market keys belong to the production wallet, including in a
        # preview build. A replica test can explicitly select its own issuer.
        domain = "lsedemo.com" if os.environ.get("LSE_TERMINAL_KEY_ISSUER") == "demo" else "londonstrategicedge.com"
        return "https://" + domain, "https://api." + domain + "/chatbot-api/terminal", "lse_key", {"Authorization": "LSE-Key " + key}
    origin, endpoint = site()
    token = account()
    return origin, endpoint, "paired" if token else None, {"Authorization": "Bearer " + token} if token else {}


_revision_salts: dict = {}


def _revision_salt() -> bytes:
    """The key the account revision is made with, kept in the settings folder (0600, made
    once), so the revision changes when the credential changes and not when the engine restarts. A salt made afresh
    at each start made every open window's first message after a restart fail as "Your LSE account changed", which
    was untrue. The file holds random bytes only; without a folder to keep it in, this run's own salt is used."""
    try:
        path = config_dir() / "connection-revision.salt"
    except Exception:  # noqa: BLE001
        return _CONNECTION_SALT
    kept = _revision_salts.get(str(path))
    if kept:
        return kept
    try:
        salt = path.read_bytes()
        if len(salt) != 32:
            raise ValueError("not a salt")
    except (OSError, ValueError):
        salt = os.urandom(32)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "wb") as out:
                out.write(salt)
        except OSError:
            return _CONNECTION_SALT
    _revision_salts[str(path)] = salt
    return salt


def connection_revision(origin, headers):
    # The version binds the issuer and credential without exposing either credential.
    identity = origin + "\0" + headers.get("Authorization", "")
    return hmac.new(_revision_salt(), identity.encode(), hashlib.sha256).hexdigest()[:24]


def checked_connection(revision):
    origin, endpoint, _, headers = managed_connection()
    if revision is not None and revision != connection_revision(origin, headers):
        raise HTTPException(412, "Your LSE account changed. Review your message and try again.")
    return endpoint, require_managed(headers)


def require_managed(headers):
    if not headers:
        raise HTTPException(401, "Enter your LSE API key to use account credits.")
    return headers


def event(kind, **data):
    return "data: " + json.dumps({"type": kind, **data}, allow_nan=False) + "\n\n"


async def checked(res, managed=False):
    if res.is_success:
        return
    msg = ("The Backtesting IDE" if managed else "The model endpoint") + f" returned HTTP {res.status_code}."
    if managed:
        try:
            detail = json.loads(await res.aread()).get("detail")
            if isinstance(detail, str):
                msg = detail[:500]
        except (ValueError, AttributeError):
            pass
    elif res.status_code in (401, 403):
        msg = "The provider rejected the API key or its permission to use this model."
    elif res.status_code == 404:
        msg = "The provider could not find the endpoint, model, or deployment."
    elif res.status_code == 429:
        msg = "The provider reported a rate limit or exhausted quota."
    elif res.status_code == 402:
        msg = "The provider requires available credit or billing for this model."
    raise HTTPException(res.status_code if 400 <= res.status_code < 600 else 502, msg)


async def ide_json(method, path, *, token=False, bearer=None, body=None, revision=None):
    try:
        async with client() as http:
            if bearer or path == "/connect":
                endpoint = site()[1]
                headers = {"Authorization": "Bearer " + bearer} if bearer else {}
            elif token:
                endpoint, headers = checked_connection(revision)
            else:
                _, endpoint, _, _ = managed_connection()
                headers = {}
            res = await http.request(method, endpoint + path, headers=headers, json=body)
            await checked(res, True)
            return res.json()
    except (httpx.HTTPError, ValueError):
        raise HTTPException(502, "LSE could not be reached. Try again.") from None


async def managed_catalogue(endpoint):
    """The issuer is the authority for which IDs can reach its credit relay."""
    try:
        async with client(10) as http:
            response = await http.get(endpoint + "/models")
            await checked(response, True)
            listing = response.json()
    except (httpx.HTTPError, ValueError):
        raise HTTPException(502, "LSE model availability could not be checked. Try again.") from None
    if not isinstance(listing, dict) or not isinstance(listing.get("models"), list):
        raise HTTPException(502, "LSE returned an invalid model catalogue.")
    models = {}
    for row in listing["models"]:
        if not isinstance(row, dict):
            continue
        model = row.get("id")
        if (not isinstance(model, str) or not MANAGED_ID.fullmatch(model) or model.startswith("ext-")
                or model in _RESERVED_MODEL_IDS or row.get("available") is False or row.get("active") is False):
            continue
        name, rate = row.get("name"), row.get("rate")
        entry = {"id": model, "name": name.strip()[:100] if isinstance(name, str) and name.strip() else model}
        if type(rate) in (float, int) and 0 <= rate <= 10000 and math.isfinite(rate):
            entry["rate"] = rate
        if row.get("default") is True:
            entry["default"] = True
        models.setdefault(model, entry)
    return list(models.values())


def client_specs():
    """The Terminal's own tools as a managed turn declares them to the service."""
    return [{"name": t["name"], "description": t["description"], "parameters": t["inputSchema"]}
            for t in lse_mcp.menu(CAPABILITY_TOOLS) if t["name"] in CLIENT_TOOLS]


def client_call(frame):
    """A call the service hands to this Terminal, read from one frame of the answer's stream."""
    if b'"client_tool"' not in frame:
        return None
    for line in frame.split(b"\n"):
        if line.startswith(b"data: "):
            try:
                found = json.loads(line[6:])
            except ValueError:
                return None
            if (isinstance(found, dict) and found.get("type") == "client_tool"
                    and isinstance(found.get("id"), str) and isinstance(found.get("name"), str)):
                return found
    return None


# The call a tool is being run for, as the model's turn names it: what a tool tells the page while it works (a
# download's progress, its landing) is then put on that call's own card. Each call runs in a task of its own.
CALL = contextvars.ContextVar("terminal_tool_call", default="")
# Which door a tool is run for when no chat socket names it: "hosted" (a model on LSE credits) or "personal" (the
# person's own model connection); "" is an outside program on /mcp. The Toolbox asks its Allow / Deny card by it.
DOOR = contextvars.ContextVar("terminal_tool_door", default="")
CARD_CHARS = 4_000          # what a personal model's tool card carries of the call and its answer (ToolCards)


def card_value(value):
    """What a card in the chat may carry of a call's arguments or answer: whole up to CARD_CHARS as JSON, else None."""
    try:
        return value if len(json.dumps(value, default=str)) <= CARD_CHARS else None
    except (TypeError, ValueError):
        return None


async def answer_call(call, execute, endpoint, headers):
    """Run one of the Terminal's own tools for the model and post what it answered into the waiting turn."""
    args = call.get("args") if isinstance(call.get("args"), dict) else {}
    try:
        if call["name"] not in CLIENT_TOOLS:
            raise HTTPException(404, "This Terminal has no such tool.")
        CALL.set(str(call["id"])[:80])
        DOOR.set("hosted")
        answered = await asyncio.to_thread(execute, call["name"], args)
        if isinstance(answered, str):
            answered = answered[:CLIENT_RESULT_CHARS]
            try:
                answered = json.loads(answered)
            except ValueError:
                pass
        body = {"id": call["id"], "ok": True, "result": answered}
    except HTTPException as exc:
        body = {"id": call["id"], "ok": False, "error": str(exc.detail)[:2000]}
    except Exception:
        body = {"id": call["id"], "ok": False, "error": "The Terminal could not complete this tool call."}
    try:
        async with client(30) as http:
            await http.post(endpoint + "/tool-result", headers=headers, json=body)
    except httpx.HTTPError:
        pass        # the turn's own wait ends it and tells the model nothing is known to have been done


async def stream_ide(payload, endpoint, headers, execute=None):
    http = client(600)
    try:
        request = http.build_request("POST", endpoint + "/chat", headers=headers, json=payload)
        response = await http.send(request, stream=True)
        await checked(response, True)
        if "text/event-stream" not in response.headers.get("content-type", ""):
            raise HTTPException(502, "LSE returned an unexpected response.")
    except BaseException as exc:
        await http.aclose()
        if isinstance(exc, httpx.HTTPError):
            raise HTTPException(502, "LSE could not be reached. Try again.") from None
        raise

    async def frames():
        # The stream is passed on as it comes. Beside that, a call of one of the Terminal's own tools is
        # carried out here while the service holds the turn open for its answer.
        unread, calls = b"", set()
        try:
            async for data in response.aiter_bytes():
                yield data
                if execute is None:
                    continue
                unread += data
                while b"\n\n" in unread:
                    frame, unread = unread.split(b"\n\n", 1)
                    call = client_call(frame)
                    if call:
                        task = asyncio.create_task(answer_call(call, execute, endpoint, headers))
                        calls.add(task)
                        task.add_done_callback(calls.discard)
        except httpx.HTTPError:
            yield event("error", message="The connection to LSE was interrupted.")
        finally:
            for task in list(calls):
                task.cancel()
            await response.aclose()
            await http.aclose()
    return StreamingResponse(frames(), media_type="text/event-stream")


async def verify_profile(profile):
    """Exercise the same provider protocol as chat with a fixed, context-free message."""
    payload = {"model": profile["model"], "stream": True,
               "messages": [{"role": "user", "content": "Reply with the single word OK."}]}
    url, headers, body = chat_request(profile, payload, probe=True)

    async def check_reply():
        async with client(60) as http, http.stream("POST", url, headers=headers, json=body) as response:
            await checked(response)
            text_seen, finish = False, None
            async for choice in stream_choices(response, claude=profile.get("preset") == "anthropic"):
                content = (choice.get("delta") or {}).get("content")
                text_seen = text_seen or (isinstance(content, str) and bool(content.strip()))
                finish = choice.get("finish_reason") or finish
            if not text_seen or finish != "stop":
                raise HTTPException(502, "The model did not return a complete text reply to the connection test.")

    try:
        await asyncio.wait_for(check_reply(), 75)
    except (asyncio.TimeoutError, httpx.TimeoutException):
        raise HTTPException(504, "The provider timed out during the connection test.") from None
    except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError):
        raise HTTPException(502, "The provider could not complete the connection test. Check the endpoint and model.") from None


async def personal_turn(profile, messages, context, specs, execute, *, chart=False, authoring=False):
    tools = specs + [BACKTEST] if profile["tools"] and not chart else []
    names = {s["function"]["name"] for s in tools}
    prompt = ("Prepare the requested Markets chart using the terminal chart format in the current view. "
              "Return a fenced lse-chart JSON block and one complete study per code block. Use Pine by default; for an explicit Python chart request follow the provided Python chart interface. "
              "The desktop resolves the instrument and reports the outcome.") if chart else LOCAL_PROMPT
    if authoring:
        prompt += AUTHOR_PROMPT
    conversation = [{"role": "system", "content": prompt}]
    if context:
        conversation.append({"role": "user", "content": "Current terminal view:\n" + context})
    conversation.extend(messages)
    receipts, authored_reply = [], []
    try:
        async with client(180) as http:
            for step in range(8):
                payload = {"model": profile["model"], "messages": conversation, "stream": True}
                if tools:
                    payload["tools"] = tools
                calls, words, reasoning, finish = {}, [], [], None
                claude_thinking = []
                document = StrategyStream() if authoring else None
                url, headers, body = chat_request(profile, payload)
                async with http.stream("POST", url, json=body, headers=headers) as response:
                    await checked(response)
                    async for choice in stream_choices(response, claude=profile.get("preset") == "anthropic"):
                        if choice.get("claude_thinking"):
                            claude_thinking = choice["claude_thinking"]
                        delta = choice.get("delta") or {}
                        if delta.get("content"):
                            content = delta["content"]
                            words.append(content)
                            if document is None:
                                yield event("text", text=content)
                            else:
                                for frame in document.feed(content):
                                    yield event(frame.pop("type"), **frame)
                        if delta.get("reasoning_content"):
                            reasoning.append(delta["reasoning_content"])
                        finish = choice.get("finish_reason") or finish
                        for item in delta.get("tool_calls") or []:
                            idx = item["index"]
                            if not isinstance(idx, int) or not 0 <= idx < 8:
                                raise ValueError
                            call = calls.setdefault(idx, {"id": "", "type": "function", "function": {"name": "", "arguments": ""}})
                            call["id"] += item.get("id") or ""
                            # Gemini requires its opaque per-call signature back on the tool response round.
                            extra = item.get("extra_content")
                            google = extra.get("google") if isinstance(extra, dict) else None
                            signature = google.get("thought_signature") if isinstance(google, dict) else None
                            if isinstance(signature, str) and signature:
                                call["extra_content"] = {"google": {"thought_signature": signature}}
                            fun = item.get("function") or {}
                            for key in ("name", "arguments"):
                                call["function"][key] += fun.get(key) or ""
                if document is not None:
                    for frame in document.finish():
                        yield event(frame.pop("type"), **frame)
                    receipts.extend(document.receipts)
                    authored_reply.extend(document.answered)
                if not calls:
                    if finish != "stop" or not words:
                        raise ValueError
                    for receipt in receipts:
                        yield event("file_saved", path=receipt["path"], bytes=receipt["bytes"])
                    history = [{"role": "assistant", "content": "".join(authored_reply)}] if authoring and authored_reply else []
                    yield event("done", model=profile["model"], **({"messages": history} if history else {}))
                    return
                if finish != "tool_calls" or step == 7:
                    raise ValueError
                ordered = [calls[i] for i in sorted(calls)]
                conversation.append({"role": "assistant", "content": "".join(words) or None, "tool_calls": ordered,
                                     **({"claude_thinking": claude_thinking} if claude_thinking else {}),
                                     **({"reasoning_content": "".join(reasoning)} if reasoning else {})})
                for c in ordered:
                    name = c["function"]["name"]
                    if name not in names or not c["id"]:
                        raise ValueError
                    args = json.loads(c["function"]["arguments"] or "{}")
                    if not isinstance(args, dict):
                        raise ValueError
                    # The call and its answer ride on the card's events, as a hosted turn's do (ToolCards, toolbox.js).
                    yield event("tool", id=c["id"], name=name, **({"args": args} if card_value(args) is not None else {}))
                    try:
                        result = await asyncio.to_thread(execute, name, args)
                        ok = not isinstance(result, dict) or "error" not in result
                    except HTTPException as exc:
                        result, ok = {"error": str(exc.detail)[:500]}, False
                    except Exception:
                        result, ok = {"error": "The terminal could not complete this tool call."}, False
                    content = result if isinstance(result, str) else json.dumps(result, default=str)
                    yield event("tool_result", id=c["id"], name=name, ok=ok, result=content[:CARD_CHARS])
                    if name == "backtest_strategy" and ok:
                        yield event("backtest", id=c["id"], result=result)
                    conversation.append({"role": "tool", "tool_call_id": c["id"], "content": content[:20000]})
    except HTTPException as exc:
        yield event("error", message=str(exc.detail))
    except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError):
        yield event("error", message="The model endpoint did not complete the chat or tool call. Check the endpoint, model ID and tool support.")


def read_specs():
    """Build the complete local tool menu for BYOK inference.

    This is deliberately independent of CLIENT_TOOLS: that tuple is the
    hosted service's eight-tool client contract. Schemas and dispatch are
    shared with the native local agent bridge.
    """
    return [{"type": "function", "function": {"name": t["name"], "description": t["description"],
            "parameters": t["inputSchema"]}} for t in lse_mcp.menu(CAPABILITY_TOOLS)
            if t["name"] in PERSONAL_TOOLS]


def stored_profile(profile_id):
    with closing(store()) as db:
        row = db.execute("SELECT p.*,c.preset FROM profiles p LEFT JOIN profile_catalogues c ON c.id=p.id "
                         "WHERE p.id=?", (profile_id,)).fetchone()
    if not row:
        raise HTTPException(404, "This personal model connection is no longer available.")
    return dict(row)


async def save_profile(profile, preset, provenance, *, verify, source=None):
    checked_at = None
    if verify:
        await verify_profile({"preset": preset, "base": profile[2], "model": profile[3], "secret": profile[4]})
        checked_at = int(time.time())
    with closing(store()) as db, db:
        if source:
            inserted = db.execute("INSERT INTO profiles SELECT ?,?,?,?,?,? FROM profiles WHERE id=? AND secret=?",
                                  (*profile, source, profile[4])).rowcount
            if not inserted:
                raise HTTPException(409, "The saved model connection changed. Open it again.")
        else:
            db.execute("INSERT INTO profiles VALUES(?,?,?,?,?,?)", profile)
        db.execute("INSERT INTO profile_catalogues VALUES(?,?,?)", (profile[0], preset, provenance))
        if checked_at is not None:
            db.execute("INSERT INTO profile_verifications VALUES(?,?)", (profile[0], checked_at))
    return {"id": profile[0], "verified_at": checked_at}


def register(app, guard, json_object, run_tool, registry):
    @app.get("/api/models/connections")
    def connections(request: Request):
        guard(request, False)
        with closing(store()) as db:
            rows = [dict(r) for r in db.execute(
                "SELECT p.id,p.label,p.base,p.model,p.tools,c.provenance,c.preset,v.checked_at AS verified_at "
                "FROM profiles p LEFT JOIN profile_catalogues c ON c.id=p.id "
                "LEFT JOIN profile_verifications v ON v.id=p.id ORDER BY p.rowid")]
        for row in rows:
            row["provider"] = row.pop("preset") or provider_for(row["base"])
            row["provenance"] = row["provenance"] or "saved"
        presets = [{"id": key, "label": spec.label, "keys_url": spec.keys_url, "help_url": spec.help_url} for key, spec in PROVIDERS.items()]
        origin, _, method, headers = managed_connection()
        # Opaque, process-local version lets windows discard an earlier account’s balance.
        version = connection_revision(origin, headers)
        return {"profiles": rows, "presets": presets, "connected": bool(method), "auth_method": method,
                "account_revision": version, "site": origin}

    @app.post("/api/models/connections")
    async def add_profile(request: Request):
        guard(request)
        body = await json_object(request, 8192)
        preset = body.get("preset")
        profile, provenance = await preset_profile(body) if "preset" in body else (profile_from(body), "custom")
        return await save_profile(profile, preset, provenance, verify=body.get("verify") is True or preset == "azure")

    @app.post("/api/models/connections/{profile_id}/test")
    async def test_profile(profile_id: str, request: Request):
        guard(request)
        await json_object(request, 2048)
        await verify_profile(stored_profile(profile_id))
        checked_at = int(time.time())
        with closing(store()) as db, db:
            changed = db.execute("INSERT OR REPLACE INTO profile_verifications "
                                 "SELECT id,? FROM profiles WHERE id=?", (checked_at, profile_id)).rowcount
            if not changed:
                raise HTTPException(404, "This personal model connection was removed.")
        return {"verified_at": checked_at}

    @app.post("/api/models/discover")
    async def discover(request: Request):
        guard(request)
        body = await json_object(request, 8192)
        key, profile = preset_fields(body)
        return await discover_models(key, profile[4], refresh=body.get("refresh") is True)

    def saved_preset(profile_id):
        with closing(store()) as db:
            row = db.execute("SELECT p.base,p.secret,p.label,p.tools,c.preset FROM profiles p "
                             "LEFT JOIN profile_catalogues c ON c.id=p.id WHERE p.id=?", (profile_id,)).fetchone()
        if not row:
            raise HTTPException(404, "This personal model connection is no longer available.")
        preset = row["preset"]
        if preset not in PROVIDERS or row["base"] != PROVIDERS[preset].base:
            raise HTTPException(422, "This connection uses a saved model ID. Its catalogue is not checked.")
        return preset, row

    @app.get("/api/models/connections/{profile_id}/catalogue")
    async def profile_catalogue(profile_id: str, request: Request, refresh: bool = False):
        guard(request, False)
        preset, row = saved_preset(profile_id)
        return await discover_models(preset, row["secret"], refresh=refresh)

    @app.post("/api/models/connections/{profile_id}/models")
    async def add_saved_model(profile_id: str, request: Request):
        guard(request)
        body = await json_object(request, 2048)
        preset, row = saved_preset(profile_id)
        if not isinstance(body.get("model"), str) or not body["model"].strip():
            raise HTTPException(400, "Choose a model from the provider catalogue.")
        profile, provenance = await preset_profile({"preset": preset, "model": body["model"],
                                                     "key": row["secret"], "tools": bool(row["tools"])})
        return await save_profile(profile, preset, provenance, verify=body.get("verify") is True, source=profile_id)

    @app.delete("/api/models/connections/{profile_id}")
    def remove_profile(profile_id: str, request: Request):
        guard(request, False)
        with closing(store()) as db, db:
            db.execute("DELETE FROM profiles WHERE id=?", (profile_id,))
            db.execute("DELETE FROM profile_verifications WHERE id=?", (profile_id,))
            db.execute("DELETE FROM profile_catalogues WHERE id=?", (profile_id,))
        return {"ok": True}

    @app.post("/api/models/account")
    async def connect(request: Request):
        guard(request)
        body = await json_object(request, 256)
        code = body.get("code", "")
        if not isinstance(code, str) or len(code.strip()) != 32:
            raise HTTPException(400, "Paste the connection code from the Backtesting IDE.")
        if get_lse_api_key() or account():
            raise HTTPException(409, "An LSE account is already connected.")
        result = await ide_json("POST", "/connect", body={"code": code.strip()})
        with closing(store()) as db, db:
            inserted = db.execute("INSERT OR IGNORE INTO accounts VALUES(?,?)", (site()[0], result["token"])).rowcount
        if not inserted:
            await ide_json("DELETE", "/session", bearer=result["token"])
            raise HTTPException(409, "An account is already connected.")
        return {"ok": True}

    @app.delete("/api/models/account")
    async def disconnect(request: Request):
        guard(request, False)
        if get_lse_api_key():
            raise HTTPException(409, "Manage your LSE API key in Connections.")
        current = account()
        if current:
            try:
                await ide_json("DELETE", "/session", bearer=current)
            except HTTPException as exc:
                if exc.status_code != 401:
                    raise
            with closing(store()) as db, db:
                db.execute("DELETE FROM accounts WHERE site=? AND token=?", (site()[0], current))
        return {"ok": True}

    @app.get("/api/models/catalogue")
    async def catalogue(request: Request):
        guard(request, False)
        _, endpoint, _, _ = managed_connection()
        return {"models": await managed_catalogue(endpoint)}

    @app.get("/api/models/files")
    async def files(request: Request):
        guard(request, False)
        return await ide_json("GET", "/files", token=True, revision=request.headers.get("X-LSE-Account-Revision"))

    @app.get("/api/models/credits")
    async def credits(request: Request):
        guard(request, False)
        return await ide_json("GET", "/usage", token=True, revision=request.headers.get("X-LSE-Account-Revision"))

    @app.post("/api/models/chat")
    async def send(request: Request):
        guard(request)
        body = await json_object(request, 1_900_000)
        model = body.get("provider")
        if not isinstance(model, str) or not MANAGED_ID.fullmatch(model):
            raise HTTPException(400, "Choose a model.")
        messages, context = body.get("messages"), body.get("context", "")
        if not isinstance(messages, list) or not messages or len(messages) > 400 or not isinstance(context, str):
            raise HTTPException(400, "Invalid conversation.")
        if not model.startswith("ext-"):
            if model in _RESERVED_MODEL_IDS:
                raise HTTPException(404, "This model is unavailable on LSE. Choose another model.")
            revision = request.headers.get("X-LSE-Account-Revision")
            origin, _, _, credentials = managed_connection()
            revision = revision if revision is not None else connection_revision(origin, credentials)
            endpoint, _ = checked_connection(revision)
            if not any(row["id"] == model for row in await managed_catalogue(endpoint)):
                raise HTTPException(404, "This model is unavailable on LSE. Refresh the model list or choose another model.")
            endpoint, headers = checked_connection(revision)
            payload = {"model": model, "messages": messages, "context": context[:8000],
                       "mode": body.get("mode", "instant"), "task": body.get("task", "auto"),
                       "file": body.get("file")}
            if isinstance(body.get("dial"), str) and re.fullmatch(r"[a-z]{2,12}", body["dial"]):
                payload["dial"] = body["dial"]      # how deep a task goes (a skill's `depth`): the service's own word
            if payload["task"] == "chart":      # a chart turn is written by the model alone
                return await stream_ide(payload, endpoint, headers)
            payload["client_tools"] = client_specs()
            return await stream_ide(payload, endpoint, headers,
                                    execute=lambda name, args: run_tool(request, name, args))
        profile = stored_profile(model)
        if any(not isinstance(m, dict) or m.get("role") not in ("user", "assistant") or not isinstance(m.get("content"), str) for m in messages):
            raise HTTPException(400, "Invalid personal model conversation.")
        # A custom endpoint receives messages and explicitly advertised financial tools only.
        messages = [{"role": m["role"], "content": m["content"]} for m in messages]
        def execute(name, args):
            DOOR.set("personal")        # this call's own context (run in a thread of its own)
            if name in READ_TOOLS or name in ACT_TOOLS:
                return run_tool(request, name, args)
            strategy, provider = args.get("strategy"), args.get("provider")
            if name != "backtest_strategy" or strategy not in STRATEGIES or provider not in ("demo", "userdata"):
                return {"error": "Unknown strategy or data source."}
            symbol, tf = str(args.get("symbol", "")), str(args.get("timeframe", ""))
            candles = registry.get(provider).candles(symbol, tf, limit=5000)
            run = registry.engine("python").run(STRATEGIES[strategy], candles, symbol, tf)
            return {"strategy": strategy, "source": provider, "symbol": symbol, "timeframe": tf,
                    "bars": len(candles), "trades": len(run.trades), "net_profit": run.net_profit}
        task = body.get("task")
        turn = personal_turn(profile, messages, context[:8000], read_specs(), execute,
                             chart=task == "chart", authoring=authoring_requested(messages, task))
        return StreamingResponse(turn, media_type="text/event-stream")
