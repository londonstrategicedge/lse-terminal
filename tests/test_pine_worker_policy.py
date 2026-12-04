"""The Pine worker is served with a policy of its own: it may load its engine
from this engine and nothing else, connect nowhere and start no worker. A
worker takes its policy from its own script's answer, so code that got past
PineTS cannot call this engine as the page. The page itself is unchanged."""
from fastapi.testclient import TestClient

from lse_terminal.engine.server import create_app


def test_the_pine_worker_may_not_connect_or_start_workers(tmp_path, monkeypatch):
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path))
    monkeypatch.delenv("LSE_API_KEY", raising=False)
    client = TestClient(create_app(), base_url="http://127.0.0.1")
    r = client.get("/pine/pine-worker.js?v=2")
    assert r.status_code == 200
    policy = [p.strip() for p in r.headers["content-security-policy"].split(";")]
    assert policy == ["default-src 'none'", "script-src 'self' 'unsafe-eval'", "worker-src 'none'"]
    # The page and the Pine library carry the framing rule every answer has, and nothing of the worker's policy.
    assert client.get("/").headers["content-security-policy"] == "frame-ancestors 'self'"
    assert client.get("/pine/pinets.min.browser.js").headers["content-security-policy"] == "frame-ancestors 'self'"
