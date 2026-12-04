import asyncio
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from lse_terminal.engine import model_connections as models
from lse_terminal.engine.server import create_app


@pytest.fixture
def terminal(tmp_path, monkeypatch):
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path))
    client = TestClient(create_app(), base_url="http://127.0.0.1:7787")
    client.headers["Origin"] = "http://127.0.0.1:7787"
    return client


def sse(*frames):
    return httpx.Response(200, text="".join("data: " + json.dumps(f) + "\n\n" for f in frames),
                          headers={"Content-Type": "text/event-stream"})


def text_reply(claude=False):
    if claude:
        return sse({"type": "message_start"},
                   {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "OK"}},
                   {"type": "message_delta", "delta": {"stop_reason": "end_turn"}}, {"type": "message_stop"})
    return sse({"choices": [{"delta": {"content": "OK"}, "finish_reason": "stop"}]})


@pytest.mark.parametrize("provider,host,prefix,model", [
    ("deepseek", "api.deepseek.com", "", "deepseek-chat"),
    ("glm", "api.z.ai", "/api/paas/v4", "glm-test"),
    ("kimi", "api.moonshot.ai", "/v1", "kimi-test"),
    ("gemini", "generativelanguage.googleapis.com", "/v1beta/openai", "gemini-test"),
    ("openai", "api.openai.com", "/v1", "gpt-test"),
    ("anthropic", "api.anthropic.com", "/v1", "claude-test"),
    ("azure", "desk-test.openai.azure.com", "/openai/v1", "my-deployment"),
    ("azure", "desk-test.services.ai.azure.com", "/openai/v1", "other-deployment"),
    ("groq", "api.groq.com", "/openai/v1", "groq-test"),
    ("openrouter", "openrouter.ai", "/api/v1", "example/model"),
])
def test_connect_reopen_chat_and_retest(terminal, monkeypatch, provider, host, prefix, model):
    calls = []
    secret = "fixture-" + provider + "-key"
    def upstream(req):
        assert req.url.host == host and not req.url.params.get("key")
        native_gemini = req.method == "GET" and provider == "gemini"
        header = "x-goog-api-key" if native_gemini else {"anthropic":"x-api-key", "azure":"api-key"}.get(provider, "authorization")
        assert req.headers[header] == (("Bearer " if header == "authorization" else "") + secret)
        if header != "authorization":
            assert "authorization" not in req.headers
        if provider == "anthropic":
            assert req.headers["anthropic-version"] == "2023-06-01"
        if req.method == "GET":
            assert provider != "azure"
            if native_gemini:
                assert req.url.path == "/v1beta/models"
                return httpx.Response(200, json={"models":[{"name":"models/" + model, "supportedGenerationMethods":["generateContent"]}]})
            if provider == "openrouter" and req.url.path == prefix + "/key":
                return httpx.Response(200, json={"data":{}})
            assert req.url.path == prefix + "/models"
            return httpx.Response(200, json={"data":[{"id":model}]})
        assert req.url.path == prefix + ("/messages" if provider == "anthropic" else "/chat/completions")
        body = json.loads(req.content)
        assert body["model"] == model and body["stream"] is True
        assert secret not in str(body)
        calls.append(body)
        return text_reply(provider == "anthropic")

    monkeypatch.setattr(models, "client", lambda *_: httpx.AsyncClient(transport=httpx.MockTransport(upstream)))
    url = "/api/models/connections"
    # Only the Azure preset accepts a resource endpoint from the UI.
    payload = {"preset":provider, "key":secret, "verify":True, "base":"https://ignored.invalid"}
    if provider == "azure":
        payload.update(base="https://" + host + "/openai/v1/", model=model)
    saved = terminal.post(url, json=payload)
    assert saved.status_code == 200, saved.text
    assert saved.json()["verified_at"]
    ident = saved.json()["id"]
    # Reopen the profile from disk before using the regular chat route.
    new_session = TestClient(create_app(), base_url=str(terminal.base_url))
    new_session.headers.update(terminal.headers)
    profiles = new_session.get(url)
    assert secret not in profiles.text
    profile, = profiles.json()["profiles"]
    assert (profile["provider"], profile["model"], profile["verified_at"]) == (provider, model, saved.json()["verified_at"])
    reply = new_session.post("/api/models/chat", json={"provider":ident, "task":"chart", "context":"market context",
                                                       "messages":[{"role":"user", "content":"hello"}]})
    events = [json.loads(line[6:]) for line in reply.text.splitlines() if line.startswith("data: ")]
    assert [row["type"] for row in events] == ["text","done"] and events[0]["text"] == "OK"
    assert new_session.post(url + "/" + ident + "/test", json={}).json()["verified_at"]
    assert len(calls) == 3 and calls[0] == calls[2]
    assert "tools" not in calls[0] and "market context" not in str(calls[0])
    assert "market context" in str(calls[1])
    assert new_session.delete(url + "/" + ident).is_success
    assert new_session.post(url + "/" + ident + "/test", json={}).status_code == 404


@pytest.mark.parametrize("status", [401, 403, 404, 429, 500, 200])
def test_failed_reply_does_not_save_or_echo_a_key(terminal, monkeypatch, status):
    secret = "private-fixture-refusal"
    def upstream(req):
        if req.method == "GET":
            return httpx.Response(200, json={"data":[{"id":"gpt-fixture"}]})
        if status == 200:
            return sse({"choices":[{"delta":{"content":"partial"}}]})
        return httpx.Response(status, json={"error":{"message":secret}})
    monkeypatch.setattr(models, "client", lambda *_: httpx.AsyncClient(transport=httpx.MockTransport(upstream)))
    url = "/api/models/connections"
    result = terminal.post(url, json={"preset":"openai", "key":secret, "verify":True})
    assert result.status_code == (502 if status == 200 else status)
    assert secret not in result.text and terminal.get(url).json()["profiles"] == []


def test_azure_resource_and_deployment_are_checked_before_sending_a_key(terminal, monkeypatch):
    def unexpected(*args):
        pytest.fail("An incomplete Azure connection reached the network")
    monkeypatch.setattr(models, "client", unexpected)
    base = {"preset":"azure", "key":"fixture", "model":"desk"}
    for endpoint in ("https://unrelated.invalid", "https://desk.openai.azure.com.unrelated.invalid",
                     "https://user@desk.openai.azure.com", "https://desk.openai.azure.com/?key=elsewhere",
                     "http://desk.openai.azure.com", "https://desk.openai.azure.com/other"):
        assert terminal.post("/api/models/connections", json={**base,"base":endpoint}).status_code == 400
    assert terminal.post("/api/models/connections", json={**base,"base":"https://desk.openai.azure.com","model":""}).status_code == 400


def test_claude_native_tool_continuation(monkeypatch):
    sent = []
    def upstream(req):
        body = json.loads(req.content)
        sent.append(body)
        assert req.url.path == "/v1/messages" and body["system"] and body["tools"][0]["input_schema"]
        if len(sent) == 1:
            return sse({"type":"content_block_start","index":0,"content_block":{"type":"thinking","thinking":""}},
                       {"type":"content_block_delta","index":0,"delta":{"type":"thinking_delta","thinking":"private fixture"}},
                       {"type":"content_block_delta","index":0,"delta":{"type":"signature_delta","signature":"signed-fixture"}},
                       {"type":"content_block_start","index":1,"content_block":{"type":"tool_use","name":"list_datasets","id":"tool-a","input":{}}},
                       {"type":"content_block_delta","index":1,"delta":{"type":"input_json_delta","partial_json":"{}"}},
                       {"type":"message_delta","delta":{"stop_reason":"tool_use"}}, {"type":"message_stop"})
        assert body["messages"][-2]["content"] == [
            {"type":"thinking","thinking":"private fixture","signature":"signed-fixture"},
            {"type":"tool_use","id":"tool-a","name":"list_datasets","input":{}}]
        assert body["messages"][-1]["content"] == [{"type":"tool_result","tool_use_id":"tool-a","content":"[]"}]
        return text_reply(True)
    monkeypatch.setattr(models, "client", lambda *_: httpx.AsyncClient(transport=httpx.MockTransport(upstream)))
    profile = {"preset":"anthropic","tools":True,"secret":"fixture","base":models.PROVIDERS["anthropic"].base,"model":"claude-fixture"}
    async def run():
        return [json.loads(frame[6:])["type"] async for frame in models.personal_turn(
            profile, [{"role":"user","content":"List my datasets."}], "", models.read_specs(), lambda *_: [])]
    assert asyncio.run(run()) == ["tool","tool_result","text","done"]


@pytest.mark.parametrize("provider,port", [("ollama", 11434), ("lmstudio", 1234)])
def test_named_local_model_is_saved_only_after_complete_test_reply(terminal, monkeypatch, provider, port):
    completed = False

    def upstream(req):
        assert req.url.host == "localhost" and req.url.port == port
        assert "authorization" not in req.headers
        if req.method == "GET":
            assert req.url.path == "/v1/models"
            return httpx.Response(200, json={"data": [{"id": "fixture-local"}]})
        assert req.url.path == "/v1/chat/completions" and json.loads(req.content)["model"] == "fixture-local"
        if not completed:
            return sse({"choices": [{"delta": {"content": "Partial reply"}}]})
        return text_reply()

    monkeypatch.setattr(models, "client", lambda *_: httpx.AsyncClient(transport=httpx.MockTransport(upstream)))
    url = "/api/models/connections"
    form = {"preset": provider, "verify": True}
    rejected = terminal.post(url, json=form)
    assert rejected.status_code == 502 and terminal.get(url).json()["profiles"] == []
    completed = True
    saved = terminal.post(url, json=form)
    assert saved.is_success and saved.json()["verified_at"]
    profile, = terminal.get(url).json()["profiles"]
    assert profile["provider"] == provider and profile["verified_at"]
