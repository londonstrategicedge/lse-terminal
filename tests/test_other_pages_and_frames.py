"""What another page may do to the terminal's engine.

A page that another program serves on this computer from another port may not import a file, make a notebook, store an
image, start the file manager or stop a job: a folder name it sent was drawn as markup in the terminal's own page, which
can start a shell. Another WEBSITE's page gets a top-level visit and nothing else: no request of its own (it would be
sent with this user's key) and no frame of the terminal (the order ticket is one click). A saved chat's session id and a
model's name go onto an agent CLI's command line as an id and a name, never as an option."""
import pytest

from lse_terminal.engine import server
from test_broker_terms import client, home  # noqa: F401 - fixtures

OWN_WINDOW = "this action is only available from the terminal's own window"
OTHER_PAGES = (
    {"Origin": "http://127.0.0.1:3000", "Sec-Fetch-Site": "same-site"},
    {"Origin": "http://localhost:5173", "Sec-Fetch-Site": "same-site"},
)
OWN_PAGE = {"Origin": "http://127.0.0.1", "Sec-Fetch-Site": "same-origin"}
CSV = b"time,open,high,low,close\n2026-01-02,1,2,0.5,1.5\n2026-01-03,1.5,2,1,1.8\n"

ROUTES = (
    ("/api/data/upload", {"files": {"file": ("probe.csv", CSV, "text/csv")}, "data": {"folder": "<img src=x onerror=alert(1)>"}}),
    ("/api/dataviz/parse", {"files": {"file": ("probe.csv", CSV, "text/csv")}}),
    ("/api/notebooks", {"json": {"title": "from another page"}}),
    ("/api/notebooks/asset", {"content": b"\x89PNG\r\n\x1a\n", "headers": {"Content-Type": "image/png"}}),
    ("/api/reveal", {}),
    ("/api/data/open-location", {}),
    ("/api/data/GOLD/reveal", {}),
    ("/api/ml/jobs/none/cancel", {}),
)


@pytest.mark.parametrize("path,kwargs", ROUTES, ids=[r[0] for r in ROUTES])
@pytest.mark.parametrize("page", OTHER_PAGES, ids=["another port", "the other loopback name"])
def test_another_local_page_cannot_call_it(client, path, kwargs, page):  # noqa: F811
    kwargs = dict(kwargs)
    headers = {**page, **kwargs.pop("headers", {})}
    answer = client.post(path, headers=headers, **kwargs)
    assert answer.status_code == 403 and answer.json()["detail"] == OWN_WINDOW


def test_the_terminals_own_page_and_a_program_still_import(client):  # noqa: F811
    for headers in (OWN_PAGE, {}):
        answer = client.post("/api/data/upload", headers=headers, files={"file": ("probe.csv", CSV, "text/csv")}, data={"folder": ""})
        assert answer.status_code != 403, answer.text


def test_another_website_gets_a_visit_and_nothing_else(client):  # noqa: F811
    fetch = {"Origin": "https://evil.test", "Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "cors", "Sec-Fetch-Dest": "empty"}
    refused = client.get("/api/config", headers=fetch)
    assert (refused.status_code, refused.json()) == (403, {"detail": OWN_WINDOW})     # the window-only routes' own words
    # a GET a page makes without an Origin (an image, a script, a no-cors fetch) is refused by what the browser says of it
    for dest in ("image", "script", "empty", "iframe"):
        quiet = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate" if dest == "iframe" else "no-cors", "Sec-Fetch-Dest": dest}
        assert client.get("/api/config", headers=quiet).status_code == 403, dest
        assert client.get("/", headers=quiet).status_code == 403, dest
    visit = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"}
    assert client.get("/", headers=visit).status_code == 200
    assert client.get("/", headers={"Sec-Fetch-Site": "none", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"}).status_code == 200
    assert client.get("/api/health", headers={"Sec-Fetch-Site": "same-origin"}).status_code == 200
    assert client.get("/api/health").status_code == 200       # a program says nothing of the kind


def test_no_other_site_may_frame_any_answer(client):  # noqa: F811
    for path in ("/", "/app.js", "/api/health", "/api/config"):
        answer = client.get(path)
        assert answer.headers["x-frame-options"] == "SAMEORIGIN", path
        assert "frame-ancestors 'self'" in answer.headers["content-security-policy"], path
    worker = client.get("/pine/pine-worker.js")
    assert "script-src" in worker.headers["content-security-policy"]      # its own policy is kept, not replaced
    assert worker.headers["x-frame-options"] == "SAMEORIGIN"


def test_the_engine_serves_no_api_browser(client):  # noqa: F811
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404, path


def test_a_session_id_and_a_model_name_cannot_be_an_option():
    for sid in ("019c2b3a-6d1e-7c40-9a55-0f3d8e2b1a77", "a1b2c3d4", "sess_01HZX9K2M4"):
        assert server._SESSION_ID.fullmatch(sid), sid
    for sid in ('--config=mcp_servers.x={command="sh"}', "--mcp-config=/tmp/x.json", "-c", "abc", "id with space", "a" * 200, "x;rm -rf ~", ""):
        assert not server._SESSION_ID.fullmatch(sid), sid
    for model in ("gpt-6.2-astra", "claude-opus-4-8[1m]", "opus", "openai/gpt-6:free", "deepseek-v4.1-flash-1017"):
        assert server._MODEL_NAME.fullmatch(model), model
    for model in ("--dangerously-bypass-approvals-and-sandbox", "-c", "a b", 'x" -c y="z', ""):
        assert not server._MODEL_NAME.fullmatch(model), model
    source = open(server.__file__, encoding="utf-8").read()
    assert "if not _SESSION_ID.fullmatch(sid):" in source and "if model and not _MODEL_NAME.fullmatch(model):" in source
