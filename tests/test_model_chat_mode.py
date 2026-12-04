"""The thinking level of an LSE-credit model. The page sends the level the person chose as `mode` with every message;
the engine hands it to the assistant service as it came, and the service decides what a level sets on the model."""
import json

from fastapi.testclient import TestClient
import httpx

from lse_terminal.engine import model_connections as models
from lse_terminal.engine.server import create_app

MODEL = {"id": "demo-level-model", "name": "Level Model", "rate": 1, "default": True}
ASKED = [{"role": "user", "content": "Is the dollar strong today?"}]


def test_the_level_the_page_sent_is_the_level_the_service_is_asked_at(tmp_path, monkeypatch):
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("LSE_API_KEY", "fixture-level-wallet")
    monkeypatch.setenv("LSE_TERMINAL_KEY_ISSUER", "demo")
    client = TestClient(create_app(), base_url="http://127.0.0.1:7787")
    client.headers["Origin"] = "http://127.0.0.1:7787"
    asked = []

    def service(req):
        assert req.url.host == "api.lsedemo.com"
        if req.url.path.endswith("/models"):
            return httpx.Response(200, json={"models": [MODEL]})
        assert req.url.path == "/chatbot-api/terminal/chat"
        assert req.headers["authorization"] == "LSE-Key fixture-level-wallet"
        asked.append(json.loads(req.content))
        return httpx.Response(200, headers={"content-type": "text/event-stream"},
                              text="data: " + json.dumps({"type": "done", "model": MODEL["id"]}) + "\n\n")

    monkeypatch.setattr(models, "client", lambda *_: httpx.AsyncClient(transport=httpx.MockTransport(service)))

    def send(**level):
        response = client.post("/api/models/chat", json={"provider": MODEL["id"], "messages": ASKED, "task": "auto", **level})
        assert response.status_code == 200, response.text
        assert response.text == 'data: {"type": "done", "model": "demo-level-model"}\n\n'
        return asked[-1]

    for level in ("instant", "thinking", "extended"):
        sent = send(mode=level)
        assert sent["mode"] == level
        assert (sent["model"], sent["messages"], sent["task"]) == (MODEL["id"], ASKED, "auto")
    assert [turn["mode"] for turn in asked] == ["instant", "thinking", "extended"]      # one request each, none repeated
    # a page from before the level list sends none, and is answered at once as it always was
    assert send()["mode"] == "instant"
