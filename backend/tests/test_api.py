"""HTTP API tests. Requires the web stack (pip install -r requirements-dev.txt)."""

from dataclasses import replace

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient

from app.main import create_app

URL = "https://youtu.be/dQw4w9WgXcQ"


@pytest.fixture
def client(settings, ytdlp_mode):
    app = create_app(settings)
    with TestClient(app) as c:
        yield c


def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["components"]["yt_dlp"]["version"] == "2099.01.01"
    assert body["components"]["ffmpeg"]["ok"]
    assert r.headers["x-content-type-options"] == "nosniff"


def test_info_ok(client):
    r = client.post("/api/info", json={"url": URL})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["title"].startswith("Test")
    assert [q["value"] for q in body["video_qualities"]] == [1080]
    assert body["limits"]["max_filesize_mb"] > 0


@pytest.mark.parametrize("url", ["https://example.com/watch?v=dQw4w9WgXcQ", "; rm -rf /", "x" * 3000])
def test_info_rejects_bad_urls(client, url):
    r = client.post("/api/info", json={"url": url})
    assert r.status_code in (400, 422)
    assert set(r.json()["error"]) >= {"code", "message"}
    assert "Traceback" not in r.text


def test_info_private_and_live(client, ytdlp_mode):
    ytdlp_mode("private")
    r = client.post("/api/info", json={"url": URL})
    assert r.status_code == 403 and r.json()["error"]["code"] == "private_video"
    ytdlp_mode("live")
    r = client.post("/api/info", json={"url": URL})
    assert r.status_code == 422 and r.json()["error"]["code"] == "live_stream"


def test_validation_error_is_friendly(client):
    r = client.post("/api/download", json={"url": URL, "mode": "video", "container": "avi"})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "invalid_request"
    r = client.post("/api/download", json={"url": URL, "mode": "video", "quality": 1234})
    assert r.status_code == 422


def test_rate_limit(settings, ytdlp_mode):
    app = create_app(replace(settings, rate_limit_per_minute=2))
    with TestClient(app) as c:
        for _ in range(2):
            assert c.post("/api/info", json={"url": URL}).status_code == 200
        r = c.post("/api/info", json={"url": URL})
        assert r.status_code == 429
        assert int(r.headers["retry-after"]) > 0


def test_full_download_flow(client, settings):
    r = client.post("/api/download", json={"url": URL, "mode": "video", "container": "mp4", "quality": "best"})
    assert r.status_code == 202, r.text
    job = r.json()

    events = []
    with client.stream("GET", job["events_url"]) as stream:
        assert stream.headers["content-type"].startswith("text/event-stream")
        for line in stream.iter_lines():
            if line.startswith("event: "):
                events.append(line[7:])
            if events and events[-1] in ("done", "failed"):
                break
    assert events[-1] == "done"

    r = client.get(job["file_url"])
    assert r.status_code == 200
    assert r.headers["content-type"] == "video/mp4"
    cd = r.headers["content-disposition"]
    assert cd.startswith('attachment; filename="Fake Title.mp4"')
    assert len(r.content) == 1024
    assert list(settings.temp_dir.iterdir()) == []

    r = client.get(job["file_url"])
    assert r.status_code == 410


def test_unknown_job(client):
    assert client.get("/api/download/" + "0" * 32 + "/events").status_code == 404
    assert client.get("/api/download/../../etc/passwd/file").status_code == 404
