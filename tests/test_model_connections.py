import asyncio
import json
import os
import stat
import subprocess
from pathlib import Path

from fastapi.testclient import TestClient
import httpx

from lse_terminal.engine import model_connections as models
from lse_terminal.engine.server import create_app


def test_personal_credentials_and_billing_are_separate(tmp_path, monkeypatch):
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("LSE_TERMINAL_IDE_ENV", "demo")
    client = TestClient(create_app(), base_url="http://127.0.0.1:7787")
    client.headers.update({"Origin": "http://127.0.0.1:7787", "Sec-Fetch-Site": "same-origin"})
    seen = []
    receipt = {"choices":[{"delta":{"content":"OK"}, "finish_reason":"stop"}]}
    def upstream(request):
        seen.append((request.url.host, request.url.path, request.headers.get("authorization")))
        if request.url.host == "api.lsedemo.com":
            if request.url.path.endswith("/connect"):
                return httpx.Response(200,json={"token":"fixture-account-session"})
            assert request.url.path.endswith("/session")
            return httpx.Response(200,json={"ok":True})
        assert request.url.path == "/v1/chat/completions"
        body = json.loads(request.content)
        assert "tools" not in body
        return httpx.Response(200,text="data: "+json.dumps(receipt)+"\n\ndata: [DONE]\n\n")
    monkeypatch.setattr(models, "client", lambda *args: httpx.AsyncClient(transport=httpx.MockTransport(upstream)))
    assert client.post("/api/models/account",json={"code":"a"*32}).status_code == 200
    assert client.post("/api/models/account",json={"code":"a"*32}).status_code == 409
    for key, expected in (("fixture-api-key", "Bearer fixture-api-key"),("", None)):
        profile = client.post("/api/models/connections",json={"label":"Test endpoint","base":"http://localhost:11434/v1",
                              "model":"test-id","key":key,"tools":False}).json()
        response = client.post("/api/models/chat",json={"provider":profile["id"],"messages":[{"role":"user","content":"Hi"}]})
        assert response.status_code == 200 and '"type": "done"' in response.text
        assert seen[-1] == ("localhost","/v1/chat/completions",expected)
        listed = client.get("/api/models/connections").text
        assert "fixture-api-key" not in listed and "fixture-account-session" not in listed
        assert client.delete("/api/models/connections/"+profile["id"]).status_code == 200
    assert [path for host,path,_ in seen if host=="api.lsedemo.com"] == ["/chatbot-api/terminal/connect"]
    assert client.delete("/api/models/account").status_code == 200
    assert seen[-1][2] == "Bearer fixture-account-session"
    assert client.get("/api/models/connections").json()["connected"] is False
    assert client.get("/api/models/credits").status_code == 401
    if os.name != "nt":
        assert stat.S_IMODE((tmp_path/"model-connections.sqlite3").stat().st_mode)==0o600


def test_interrupted_personal_stream_has_no_completion(monkeypatch):
    content = 'data: {"choices":[{"delta":{"content":"part"}}]}\n\n'
    transport = httpx.MockTransport(lambda req:httpx.Response(200,text=content))
    monkeypatch.setattr(models, "client", lambda *_: httpx.AsyncClient(transport=transport))
    profile = {"tools":False,"secret":"","base":"http://localhost:11434/v1","model":"test"}
    async def events():
        return [json.loads(v[6:])["type"] async for v in models.personal_turn(profile, [], "", [], None)]
    assert asyncio.run(events()) == ["text","error"]


def test_gemini_catalogue_and_tool_continuation(tmp_path, monkeypatch):
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path))
    client = TestClient(create_app(), base_url="http://127.0.0.1:7787")
    client.headers["Origin"] = "http://127.0.0.1:7787"
    calls = []

    def upstream(req):
        assert req.url.host == "generativelanguage.googleapis.com"
        if req.method == "GET":
            assert req.url.path == "/v1beta/models" and "key" not in req.url.params
            if req.headers["x-goog-api-key"] != "gemini-fixture":
                return httpx.Response(403)
            return httpx.Response(200, json={"models": [
                {"name": "models/embedding-test", "supportedGenerationMethods": ["embedContent"]},
                {"name": "models/gemini-flash-latest", "supportedGenerationMethods": ["generateContent"]}]})
        assert req.url.path == "/v1beta/openai/chat/completions"
        assert req.headers["authorization"] == "Bearer gemini-fixture"
        body = json.loads(req.content)
        calls.append(body)
        if len(calls) == 1:
            tool = {"index": 0, "id": "call-1", "type": "function", "extra_content": {"google": {"thought_signature": "opaque-fixture"}},
                    "function": {"name": "list_datasets", "arguments": "{}"}}
            choice = {"delta": {"tool_calls": [tool]}, "finish_reason": "tool_calls"}
        else:
            previous = body["messages"][-2]["tool_calls"][0]
            assert previous["extra_content"]["google"]["thought_signature"] == "opaque-fixture"
            choice = {"delta": {"content": "Done"}, "finish_reason": "stop"}
        return httpx.Response(200, text="data: " + json.dumps({"choices": [choice]}) + "\n\ndata: [DONE]\n\n")

    monkeypatch.setattr(models, "client", lambda *_: httpx.AsyncClient(transport=httpx.MockTransport(upstream)))
    base = "/api/models/connections"
    assert client.post(base, json={"preset":"gemini","key":"wrong"}).status_code in (400, 401, 403)
    result = client.post(base, json={"preset":"gemini","key":"gemini-fixture"})
    assert result.status_code == 200
    listed = client.get(base)
    assert "gemini-fixture" not in listed.text
    profile = listed.json()["profiles"][0]
    assert (profile["provider"],profile["model"]) == ("gemini","gemini-flash-latest")

    async def run():
        full = {**profile, "secret":"gemini-fixture"}
        tools = [{"type":"function","function":{"name":"list_datasets","description":"List local data","parameters":{"type":"object"}}}]
        return [json.loads(v[6:])["type"] async for v in models.personal_turn(full, [], "", tools, lambda *_: [])]
    assert asyncio.run(run())[-1] == "done" and len(calls) == 2


def test_personal_chart_uses_connected_model_without_research_tools(monkeypatch):
    sent = []
    def upstream(req):
        sent.append(json.loads(req.content))
        choice = {"delta": {"content": '```lse-chart\n{"symbol":"EUR/USD"}\n```'}, "finish_reason":"stop"}
        return httpx.Response(200, text="data: "+json.dumps({"choices":[choice]})+"\n\ndata: [DONE]\n\n")
    monkeypatch.setattr(models, "client", lambda *_: httpx.AsyncClient(transport=httpx.MockTransport(upstream)))
    profile = {"tools":True,"secret":"","base":"http://localhost:11434/v1","model":"local-chart"}
    async def events():
        turn = models.personal_turn(profile, [{"role":"user","content":"Chart EUR/USD"}], "GBP/USD 15m",
                                    [{"type":"function","function":{"name":"get_candles"}}], None, chart=True)
        return [json.loads(v[6:]) for v in [e async for e in turn]]
    reply = asyncio.run(events())
    assert [e["type"] for e in reply] == ["text", "done"]
    assert "tools" not in sent[0] and "lse-chart" in sent[0]["messages"][0]["content"]
    assert "GBP/USD 15m" in sent[0]["messages"][1]["content"]


def test_lse_key_selects_account_wallet_and_never_reaches_personal_model(tmp_path, monkeypatch):
    from lse_terminal.engine import config
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("LSE_TERMINAL_CHANNEL", "demo")
    monkeypatch.delenv("LSE_API_KEY", raising=False)
    monkeypatch.delenv("LSE_TERMINAL_KEY_ISSUER", raising=False)
    client = TestClient(create_app(), base_url="http://127.0.0.1:7787")
    client.headers["Origin"] = "http://127.0.0.1:7787"
    seen = []
    def upstream(req):
        seen.append((req.url.host, req.url.path, req.headers.get("authorization")))
        if req.url.host == "localhost":
            assert req.headers.get("authorization") == "Bearer personal-only"
            return httpx.Response(200, text='data: {"choices":[{"delta":{"content":"OK"},"finish_reason":"stop"}]}\n\n')
        assert req.url.host == "api.londonstrategicedge.com"
        if req.url.path.endswith("/models"):
            assert "authorization" not in req.headers
            return httpx.Response(200, json={"models":[{"id":"deepseek-v4.1-flash-1017"}]})
        assert req.headers["authorization"] == "LSE-Key " + config.get_lse_api_key()
        if req.url.path.endswith("/chat"):
            return httpx.Response(200, headers={"content-type":"text/event-stream"}, text='data: {"type":"done"}\n\n')
        return httpx.Response(200, json={"credits":{"left":100}})
    monkeypatch.setattr(models, "client", lambda *_: httpx.AsyncClient(transport=httpx.MockTransport(upstream)))
    for key in ("test-personal-key-a", "test-personal-key-b"):
        config.set_lse_api_key(key)
        state = client.get("/api/models/connections").json()
        assert state["connected"] and state["auth_method"] == "lse_key" and key not in str(state)
        assert client.get("/api/models/credits").json()["credits"]["left"] == 100
        assert client.get("/api/models/catalogue").status_code == 200
        assert client.post("/api/models/chat", json={"provider":"deepseek-v4.1-flash-1017", "messages":[{"role":"user","content":"Hi"}]}).status_code == 200
    profile = client.post("/api/models/connections", json={"label":"Own", "base":"http://localhost:11434/v1",
        "model":"test", "key":"personal-only", "tools":False}).json()
    assert client.post("/api/models/chat", json={"provider":profile["id"], "messages":[{"role":"user","content":"Hello"}]}).status_code == 200
    assert client.delete("/api/models/account").status_code == 409
    assert client.delete("/api/config/lse_key").status_code == 200
    assert client.get("/api/models/credits").status_code == 401
    assert not client.get("/api/models/connections").json()["connected"]


def test_stale_window_cannot_use_new_wallet_or_workspace(tmp_path, monkeypatch):
    from lse_terminal.engine import config

    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("LSE_TERMINAL_CHANNEL", "demo")
    monkeypatch.delenv("LSE_API_KEY", raising=False)
    monkeypatch.delenv("LSE_TERMINAL_KEY_ISSUER", raising=False)
    client = TestClient(create_app(), base_url="http://127.0.0.1:7787")
    client.headers["Origin"] = "http://127.0.0.1:7787"
    upstream = []

    def wallet(req):
        upstream.append((req.url.host, req.url.path, req.headers.get("authorization")))
        if req.url.path.endswith("/models"):
            return httpx.Response(200, json={"models":[{"id":"deepseek-v4.1-flash-1017"}]})
        if req.url.path.endswith("/chat"):
            return httpx.Response(200, headers={"content-type": "text/event-stream"},
                                  text='data: {"type":"text","text":"test"}\n\ndata: {"type":"done"}\n\n')
        return httpx.Response(200, json={"credits": {"left": 0}, "files": []})

    monkeypatch.setattr(models, "client", lambda *_: httpx.AsyncClient(transport=httpx.MockTransport(wallet)))
    config.set_lse_api_key("fixture-key-one")
    first = client.get("/api/models/connections").json()
    old_headers = {"X-LSE-Account-Revision": first["account_revision"]}
    payload = {"provider": "deepseek-v4.1-flash-1017", "messages": [{"role": "user", "content": "test"}]}
    assert client.get("/api/models/credits", headers=old_headers).json()["credits"]["left"] == 0
    assert upstream[-1][0] == "api.londonstrategicedge.com"
    upstream.clear()

    config.set_lse_api_key("fixture-key-two")
    assert client.get("/api/models/credits", headers=old_headers).status_code == 412
    assert client.get("/api/models/files", headers=old_headers).status_code == 412
    assert client.post("/api/models/chat", headers=old_headers, json=payload).status_code == 412
    assert upstream == []

    current = client.get("/api/models/connections").json()
    current_headers = {"X-LSE-Account-Revision": current["account_revision"]}
    assert client.get("/api/models/files", headers=current_headers).json()["files"] == []
    result = client.post("/api/models/chat", headers=current_headers, json=payload)
    assert result.status_code == 200 and result.text.endswith('data: {"type":"done"}\n\n')
    assert upstream[-1] == ("api.londonstrategicedge.com", "/chatbot-api/terminal/chat", "LSE-Key fixture-key-two")

    monkeypatch.setenv("LSE_TERMINAL_KEY_ISSUER", "demo")
    upstream.clear()
    assert client.get("/api/models/credits", headers=current_headers).status_code == 412
    assert upstream == []
    replica = client.get("/api/models/connections").json()
    assert replica["site"] == "https://lsedemo.com"
    assert client.get("/api/models/credits", headers={"X-LSE-Account-Revision": replica["account_revision"]}).status_code == 200
    assert upstream[-1] == ("api.lsedemo.com", "/chatbot-api/terminal/usage", "LSE-Key fixture-key-two")


def test_a_restart_keeps_the_account_revision_and_only_a_new_key_changes_it(tmp_path, monkeypatch):
    """every open window's first message after an engine restart failed as "Your LSE account
    changed": the revision was keyed afresh at each start. It is now keyed once and kept, 0600, in the settings
    folder, so only another credential changes it."""
    from lse_terminal.engine import config

    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path))
    monkeypatch.delenv("LSE_API_KEY", raising=False)
    monkeypatch.delenv("LSE_TERMINAL_KEY_ISSUER", raising=False)
    config.set_lse_api_key("fixture-key-one")
    origin, _, _, headers = models.managed_connection()
    before = models.connection_revision(origin, headers)
    models._revision_salts.clear()                     # the engine started again: nothing kept in memory
    assert models.connection_revision(origin, headers) == before
    models.checked_connection(before)                  # the window's revision from before the restart still holds
    kept = tmp_path / "connection-revision.salt"
    assert len(kept.read_bytes()) == 32 and stat.S_IMODE(kept.stat().st_mode) == 0o600
    assert b"fixture-key-one" not in kept.read_bytes()
    config.set_lse_api_key("fixture-key-two")
    origin, _, _, headers = models.managed_connection()
    assert models.connection_revision(origin, headers) != before


def test_kimi_live_cached_offline_and_pinned_provenance(tmp_path, monkeypatch):
    from collections import OrderedDict

    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path))
    monkeypatch.delenv("LSE_API_KEY", raising=False)
    monkeypatch.setattr(models, "_catalogues", OrderedDict())
    client = TestClient(create_app(), base_url="http://127.0.0.1:7787")
    client.headers["Origin"] = "http://127.0.0.1:7787"
    seen = []
    status = 200
    available = ["kimi-fixture-v1", "kimi-fixture-v2", "moonshot-embedding"]
    key = "synthetic-kimi-key"
    body = {"preset": "kimi", "key": key, "tools": False}

    def vendor(req):
        assert req.url.host == "api.moonshot.ai"
        assert req.headers["authorization"] in ("Bearer " + key, "Bearer another-fixture")
        seen.append((req.method, req.url.path))
        if req.url.path == "/v1/models":
            return httpx.Response(status, json={"data": [{"id": model} for model in available]})
        assert req.url.path == "/v1/chat/completions"
        assert json.loads(req.content)["model"] == "kimi-fixture-v2"
        return httpx.Response(200, text='data: {"choices":[{"delta":{"content":"fixture"},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n')

    monkeypatch.setattr(models, "client", lambda *_: httpx.AsyncClient(transport=httpx.MockTransport(vendor)))
    discover = "/api/models/discover"
    route = "/api/models/connections"
    first = client.post(discover, json=body).json()
    assert first["models"] == ["kimi-fixture-v1", "kimi-fixture-v2"] and first["provenance"] == "live"
    assert client.post(discover, json=body).json()["provenance"] == "cached"
    assert seen == [("GET", "/v1/models")]
    status = 503
    stale = client.post(discover, json={**body, "refresh": True}).json()
    assert stale["provenance"] == "offline" and stale["checked_at"] == first["checked_at"]
    assert client.post(discover, json={**body, "key": "another-fixture"}).status_code == 502
    status = 401
    assert client.post(discover, json={**body, "refresh": True}).status_code == 401
    status = 503
    assert client.post(discover, json=body).status_code == 502
    assert client.post(route, json={**body, "pinned": True}).status_code == 400
    pinned = client.post(route, json={**body, "model": "explicit-fixture-id", "pinned": True}).json()["id"]
    assert client.get(route).json()["profiles"][0]["provenance"] == "pinned"
    assert client.get(route + f"/{pinned}/catalogue?refresh=true").status_code == 502
    status = 200
    available = ["kimi-fixture-v2"]
    assert client.post(route, json={**body, "model": "kimi-fixture-v1"}).status_code == 422
    saved = client.post(route, json={**body, "model": "kimi-fixture-v2"}).json()["id"]
    assert client.get(route + f"/{saved}/catalogue?refresh=true").json()["models"] == ["kimi-fixture-v2"]
    seen.clear()
    stream = client.post("/api/models/chat", json={"provider": saved, "messages": [{"role":"user", "content":"Hi"}]})
    assert '"type": "done"' in stream.text and seen == [("POST", "/v1/chat/completions")]
    available = ["kimi-fixture-v2", "kimi-fixture-v3"]
    assert client.get(route + f"/{saved}/catalogue?refresh=true").json()["models"] == available
    additional = client.post(route + f"/{saved}/models", json={"model": "kimi-fixture-v3"})
    assert additional.status_code == 200, additional.text
    profiles = {profile["id"]: profile for profile in client.get(route).json()["profiles"]}
    assert profiles[saved]["model"] == "kimi-fixture-v2"
    assert profiles[additional.json()["id"]]["model"] == "kimi-fixture-v3"
    assert client.post(route + f"/{saved}/models", json={"model": "made-up"}).status_code == 422
    assert key not in client.get(route).text


def test_openrouter_auth_and_text_catalogue(tmp_path, monkeypatch):
    from collections import OrderedDict

    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr(models, "_catalogues", OrderedDict())
    client = TestClient(create_app(), base_url="http://127.0.0.1:7787")
    client.headers["Origin"] = "http://127.0.0.1:7787"
    seen = []

    def vendor(req):
        assert req.url.host == "openrouter.ai"
        seen.append(req.url.path)
        if req.url.path.endswith("/key"):
            return httpx.Response(200 if req.headers["authorization"] == "Bearer fixture-router" else 401)
        return httpx.Response(200, json={"data": [
            {"id":"maker/text", "architecture":{"output_modalities":["text"]}},
            {"id":"maker/pixels", "architecture":{"output_modalities":["image"]}},
            {"id":"maker/text", "architecture":{"output_modalities":["text"]}}]})

    monkeypatch.setattr(models, "client", lambda *_: httpx.AsyncClient(transport=httpx.MockTransport(vendor)))
    url = "/api/models/discover"
    assert client.post(url, json={"preset":"openrouter", "key":"invalid"}).status_code == 401
    assert seen == ["/api/v1/key"]
    result = client.post(url, json={"preset":"openrouter", "key":"fixture-router"}).json()
    assert result["models"] == ["maker/text"]
    assert seen[-2:] == ["/api/v1/key", "/api/v1/models"]


def test_personal_strategy_artifacts_stream_only_on_explicit_authoring(tmp_path, monkeypatch):
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path))
    client = TestClient(create_app(), base_url="http://127.0.0.1:7787")
    client.headers["Origin"] = "http://127.0.0.1:7787"
    connection = client.post("/api/models/connections", json={
        "label": "Model fixture", "base": "http://localhost:1234/v1",
        "key": "strategy-fixture-key", "model": "test-provider",
    }).json()["id"]
    requests = []
    chunks = []
    finish = "stop"

    def upstream(req):
        assert req.url.host == "localhost"
        assert req.url.path == "/v1/chat/completions"
        assert req.headers.get("authorization") == "Bearer strategy-fixture-key"
        requests.append(json.loads(req.content))
        frames = [{"choices": [{"delta": {"content": piece}}]} for piece in chunks]
        frames.append({"choices": [{"delta": {}, "finish_reason": finish}]})
        content = "".join("data: " + json.dumps(frame) + "\n\n" for frame in frames)
        return httpx.Response(200, text=content + "data: [DONE]\n\n")

    monkeypatch.setattr(models, "client", lambda *_: httpx.AsyncClient(transport=httpx.MockTransport(upstream)))

    def ask(prompt, *, task="auto", history=()):
        response = client.post("/api/models/chat", json={
            "provider": connection, "task": task,
            "messages": [*history, {"role": "user", "content": prompt}],
        })
        assert response.status_code == 200
        return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]

    chunks = ["Draft ready.\n`", "``pyt", "hon file=rsi.py\n", "length = ", "14\n``", "`\n", "Requires a backtest."]
    events = ask("Please build a Python strategy for RSI.")
    assert [event["type"] for event in events if event["type"] != "text"] == [
        "file_start", "file_delta", "file_delta", "file_end", "file_saved", "done",
    ]
    assert "".join(e["text"] for e in events if e["type"] == "file_delta") == "length = 14\n"
    assert events[-2] == {"type": "file_saved", "path": "rsi.py", "bytes": 12}
    assert events[-1]["messages"] == [{"role": "assistant", "content": "".join(chunks)}]

    chunks = ["```python file=rsi.py\nlength = 21\n```"]
    follow_up = ask("Change it to 21.", history=events[-1]["messages"])
    assert follow_up[-2]["type"] == "file_saved"
    assert requests[-1]["messages"][-2]["content"] == events[-1]["messages"][0]["content"]
    for prompt, task in [("Explain how to build an RSI strategy.", "auto"),
                         ("Build an RSI strategy.", "chart"),
                         ("Explain this strategy.", "review"),
                         ("Show the sample strategy code.", "auto")]:
        events = ask(prompt, task=task)
        assert all(event["type"] in ("text", "done") for event in events)
        assert "".join(e["text"] for e in events if e["type"] == "text") == "".join(chunks)

    chunks = ["```python file=rsi.py\nlength = \n```"]
    events = ask("Build a strategy.")
    assert any(e["type"] == "file_error" and "syntax" in e["message"] for e in events)
    assert not any(e["type"] == "file_saved" for e in events)
    for filename in ("../escape.py", "/absolute.py", "strategy.exe", "con.py"):
        chunks = [f"```python file={filename}\nlength = 14\n```"]
        assert not any(e["type"].startswith("file_") for e in ask("Build a strategy."))
    chunks = ["```python file=rsi.py\nlength = 14"]
    assert any(e["type"] == "file_error" and "incomplete" in e["message"] for e in ask("Build a strategy."))
    chunks = ["```python file=rsi.py\nlength = 14\n```"]
    finish = "length"
    assert not any(e["type"] == "file_saved" for e in ask("Build a strategy."))


def test_managed_model_rollover_only_relays_current_issuer_ids(tmp_path, monkeypatch):
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("LSE_API_KEY", "fixture-rollover-wallet")
    monkeypatch.setenv("LSE_TERMINAL_KEY_ISSUER", "demo")
    client = TestClient(create_app(), base_url="http://127.0.0.1:7787")
    client.headers["Origin"] = "http://127.0.0.1:7787"
    old = {"id": "demo-original", "name": "Original Model", "rate": 1}
    new = {"id": "demo-updated", "name": "Updated Model", "rate": .75, "default": True}
    offered = [old]
    relayed = []

    def upstream(req):
        assert req.url.host == "api.lsedemo.com"
        if req.url.path.endswith("/models"):
            assert "authorization" not in req.headers
            return httpx.Response(200, json={"models": offered})
        assert req.url.path.endswith("/chat")
        assert req.headers["authorization"] == "LSE-Key fixture-rollover-wallet"
        selected = json.loads(req.content)["model"]
        relayed.append(selected)
        return httpx.Response(200, headers={"content-type":"text/event-stream"},
                              text='data: ' + json.dumps({"type":"done", "model":selected}) + '\n\n')

    monkeypatch.setattr(models, "client", lambda *_: httpx.AsyncClient(transport=httpx.MockTransport(upstream)))
    revision = client.get("/api/models/connections").json()["account_revision"]
    assert client.get("/api/models/catalogue").json()["models"] == [old]

    def send(model):
        return client.post("/api/models/chat", headers={"X-LSE-Account-Revision": revision},
                           json={"provider": model, "messages": [{"role": "user", "content": "Hello."}]})

    assert send(old["id"]).status_code == 200
    offered = [new, {"id": "codex"}, {"id": "ext-foreign"}, {"id": "demo-inactive", "available": False}]
    assert client.get("/api/models/catalogue").json()["models"] == [new]
    assert send(old["id"]).status_code == 404
    assert send("arbitrary-id").status_code == 404
    assert send("demo-inactive").status_code == 404
    assert send("ext-foreign").status_code == 404
    assert send("codex").status_code == 404
    assert send(new["id"]).status_code == 200
    assert relayed == [old["id"], new["id"]]


def test_demo_channel_signs_in_to_production_unless_a_replica_test_asks(monkeypatch):
    # The Demo is handed to testers outside our own addresses, which the replica (lsedemo.com) refuses.
    from lse_terminal.engine import model_connections
    monkeypatch.setenv("LSE_TERMINAL_CHANNEL", "demo")
    monkeypatch.delenv("LSE_TERMINAL_IDE_ENV", raising=False)
    assert model_connections.site() == ("https://londonstrategicedge.com",
                                        "https://api.londonstrategicedge.com/chatbot-api/terminal")
    monkeypatch.setenv("LSE_TERMINAL_IDE_ENV", "demo")
    assert model_connections.site()[0] == "https://lsedemo.com"



def test_run_python_uses_strategy_workspace_and_exposes_local_data_paths(tmp_path, monkeypatch):
    """The local analysis tool runs relative paths from WORKSPACE and gives pandas the MY DATA root."""
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("LSE_TERMINAL_CHANNEL", "demo")
    monkeypatch.delenv("LSE_API_KEY", raising=False)
    monkeypatch.delenv("LSE_TERMINAL_KEY_ISSUER", raising=False)
    client = TestClient(create_app(), base_url="http://127.0.0.1:7787")
    client.headers["Origin"] = "http://127.0.0.1:7787"
    seen = []

    def fake_run(argv, **kwargs):
        seen.append((argv, kwargs))
        return subprocess.CompletedProcess(argv, 0, stdout="analysis complete", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    response = client.post("/mcp", json={
        "jsonrpc": "2.0", "id": 7, "method": "tools/call",
        "params": {"name": "run_python", "arguments": {"code": "print('analysis')"}},
    })
    assert response.status_code == 200
    assert len(seen) == 1
    argv, kwargs = seen[0]
    expected_workspace = tmp_path / "workspace"
    expected_data = tmp_path / "data"
    assert Path(kwargs["cwd"]) == expected_workspace
    assert Path(kwargs["env"]["LSE_TERMINAL_WORKSPACE_DIR"]) == expected_workspace
    assert Path(kwargs["env"]["LSE_TERMINAL_DATA_DIR"]) == expected_data
    assert expected_data.is_dir()
    assert str(Path(models.__file__).resolve().parents[2]) in kwargs["env"]["PYTHONPATH"].split(os.pathsep)
    assert argv[-2:] == ["--run-script", str(tmp_path / "ai-workspace" / "_agent_run.py")]
    result_text = response.json()["result"]["content"][0]["text"]
    assert "analysis complete" in result_text



def test_byok_provider_specific_thinking_effort_payloads():
    def request(preset, model, effort):
        profile = {"preset": preset, "base": "https://provider.example/v1",
                   "secret": "fixture", "model": model}
        payload = {"model": model, "messages": [{"role": "user", "content": "test"}],
                   "stream": True, "effort": effort}
        return models.chat_request(profile, payload)[2]

    # OpenAI reasoning tiers have xhigh as the ceiling; the UI's Max is an alias.
    assert request("openai", "gpt-5.6", "minimal")["reasoning_effort"] == "low"
    assert request("openai", "gpt-5.6", "max")["reasoning_effort"] == "xhigh"
    assert request("openai", "gpt-6.3-astra", "max")["reasoning_effort"] == "xhigh"
    assert "reasoning_effort" not in request("openai", "gpt-4.1", "high")

    # Older reasoning models use a manually budgeted thinking block.
    legacy_claude = request("anthropic", "claude-haiku-4-5-20251001", "high")
    assert legacy_claude["thinking"] == {"type": "enabled", "budget_tokens": 4096}
    # Claude's current API uses adaptive thinking plus output_config.effort.
    claude = request("anthropic", "claude-opus-5.5", "max")
    assert claude["thinking"] == {"type": "adaptive"}
    assert claude["output_config"]["effort"] == "max"
    assert claude["max_tokens"] >= 32768
    assert request("anthropic", "claude-opus-4-6", "xhigh")["output_config"]["effort"] == "max"

    # Gemini 3.6 Flash maps Minimal to the OpenAI-compatibility "none" value,
    # which is the model's minimum-thinking setting rather than a hard off switch.
    assert request("gemini", "gemini-3.6-flash", "minimal")["reasoning_effort"] == "none"
    assert request("gemini", "gemini-3-pro-preview", "minimal")["reasoning_effort"] == "low"
    assert request("gemini", "gemini-3-pro-preview", "medium")["reasoning_effort"] == "low"
    assert request("gemini", "gemini-3.6-flash", "max")["reasoning_effort"] == "high"
    assert request("gemini", "gemini-3.8-flash", "minimal")["reasoning_effort"] == "low"
    assert request("gemini", "gemini-3.8-flash", "xhigh")["reasoning_effort"] == "high"
    assert request("gemini", "gemini-3.1-pro-preview", "medium")["reasoning_effort"] == "medium"
    assert "reasoning_effort" not in request("gemini", "gemini-4-neon", "xhigh")

    # DeepSeek's Minimal means its lowest enabled effort, not thinking off.
    minimal_deepseek = request("deepseek", "deepseek-v4.1-flash", "minimal")
    assert minimal_deepseek["thinking"] == {"type": "enabled"}
    assert minimal_deepseek["reasoning_effort"] == "low"
    deepseek = request("deepseek", "deepseek-v4.1-flash", "max")
    assert deepseek["thinking"] == {"type": "enabled"}
    assert deepseek["reasoning_effort"] == "max"
    glm = request("glm", "glm-5.3-flash", "medium")
    assert glm["thinking"] == {"type": "enabled"}
    assert glm["reasoning_effort"] == "high"
    assert request("glm", "glm-5.3-flash", "minimal")["reasoning_effort"] == "low"
    glm54 = request("glm", "glm-5.4", "max")
    assert glm54["thinking"] == {"type": "enabled"}
    assert glm54["reasoning_effort"] == "max"
    assert request("glm", "glm-5.4", "minimal")["reasoning_effort"] == "low"
    assert request("glm", "glm-5.2", "minimal")["thinking"] == {"type": "disabled"}
    assert request("glm", "glm-5.2", "medium")["reasoning_effort"] == "high"

    # Kimi K2.x is a binary Instant/Thinking switch; K3 exposes effort tiers.
    assert request("kimi", "kimi-k2.6", "minimal")["thinking"] == {"type": "disabled"}
    assert request("kimi", "kimi-k3", "max")["reasoning_effort"] == "max"

    # Gateways and model-specific reasoning support.
    assert request("openrouter", "deepseek/deepseek-v4", "max")["reasoning"]["effort"] == "xhigh"
    assert request("groq", "qwen/qwen3.6-27b", "minimal")["reasoning_effort"] == "none"
    assert request("groq", "qwen/qwen3.6-27b", "max")["reasoning_effort"] == "default"
    assert request("groq", "openai/gpt-oss-20b", "high")["reasoning_effort"] == "high"
    assert "reasoning_effort" not in request("ollama", "deepseek-r1", "max")
    assert "think" not in request("ollama", "deepseek-r1", "max")
    assert "reasoning_effort" not in request("lmstudio", "openai/gpt-oss-20b", "high")

    # Provider defaults remain untouched when no level was selected.
    default = models.chat_request(
        {"preset": "deepseek", "base": "https://provider.example/v1", "secret": "fixture",
         "model": "deepseek-v4.1-flash"},
        {"model": "deepseek-v4.1-flash", "messages": [], "stream": True},
    )[2]
    assert "reasoning_effort" not in default and "thinking" not in default


def test_personal_turn_passes_selected_effort_to_provider(monkeypatch):
    sent = []

    def upstream(request):
        body = json.loads(request.content)
        sent.append(body)
        choice = {"delta": {"content": "Backtest plan ready"}, "finish_reason": "stop"}
        return httpx.Response(200, text="data: " + json.dumps({"choices": [choice]}) + "\\n\\ndata: [DONE]\\n\\n")

    monkeypatch.setattr(models, "client", lambda *_: httpx.AsyncClient(transport=httpx.MockTransport(upstream)))
    profile = {"preset": "deepseek", "tools": False, "secret": "fixture",
               "base": "https://api.deepseek.com", "model": "deepseek-v4-flash"}

    async def events():
        turn = models.personal_turn(profile, [{"role": "user", "content": "Build a backtest"}],
                                    "", [], None, effort="max")
        return [json.loads(frame[6:]) async for frame in turn]

    reply = asyncio.run(events())
    assert reply[-1]["type"] == "done"
    assert sent[0]["thinking"] == {"type": "enabled"}
    assert sent[0]["reasoning_effort"] == "max"
    assert "effort" not in sent[0]
