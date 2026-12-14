"""The header reads /api/update/status. Each platform gets its own installer.
The Demo Terminal must never offer the public installer."""
import sys
import urllib.request

from fastapi.testclient import TestClient
import pytest

from lse_terminal.engine import server

FEEDS = {
    "latest.yml": "version: 9.9.9\npath: LSE Terminal Beta Setup 9.9.9.exe\n",
    "latest-mac.yml": "version: 9.9.9\npath: LSE Terminal Beta 9.9.9 arm64.zip\n",
}


@pytest.fixture
def engine(tmp_path, monkeypatch):
    asked = []

    class Answer:
        def __init__(self, text):
            self.text = text

        def read(self):
            return self.text.encode()

    def urlopen(request, timeout=0):
        url = request.full_url if hasattr(request, "full_url") else str(request)
        if "/releases/" not in url:
            raise OSError("offline")        # the engine's other reads at start: as with no network
        asked.append(url)
        name = url.rsplit("/", 1)[-1].split("?", 1)[0]
        if name not in FEEDS:
            raise OSError("404")
        return Answer(FEEDS[name])

    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path))
    monkeypatch.delenv("LSE_TERMINAL_HOSTED", raising=False)
    monkeypatch.delenv("LSE_TERMINAL_CHANNEL", raising=False)
    monkeypatch.setattr(urllib.request, "urlopen", urlopen)

    def start(platform, channel=""):
        monkeypatch.setattr(sys, "platform", platform)
        if channel:
            monkeypatch.setenv("LSE_TERMINAL_CHANNEL", channel)
        client = TestClient(server.create_app(), base_url="http://127.0.0.1:7787")
        client.headers["Origin"] = "http://127.0.0.1:7787"
        return client
    return start, asked


@pytest.mark.parametrize("platform,feed,installer", [
    ("win32", "latest.yml", "LSE%20Terminal%20Beta%20Setup%209.9.9.exe"),
    ("darwin", "latest-mac.yml", "LSE%20Terminal%20Beta%209.9.9%20arm64.zip"),
])
def test_each_platform_reads_its_own_feed(engine, platform, feed, installer):
    start, asked = engine
    answer = start(platform).get("/api/update/status").json()
    assert len(asked) == 1 and asked[0].rsplit("/", 1)[-1].startswith(feed + "?")
    assert answer["update"] is True and answer["latest"] == "9.9.9"
    assert answer["download"].endswith("/releases/" + installer)


@pytest.mark.parametrize("platform", ["linux", "freebsd"])
def test_unsupported_platforms_do_not_contact_a_release_feed(engine, platform):
    start, asked = engine
    answer = start(platform).get("/api/update/status").json()
    assert answer["update"] is False and not answer["latest"] and not answer.get("download")
    assert asked == []


def test_the_demo_terminal_is_never_offered_the_public_release(engine):
    start, asked = engine
    for platform in ("win32", "darwin", "linux"):
        answer = start(platform, channel="demo").get("/api/update/status").json()
        assert answer["update"] is False and answer["latest"] == ""
    assert asked == []          # it does not even ask the public feed
