from __future__ import annotations

import json
import threading
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

from zjjjzx.config import load_config
from zjjjzx.parser import parse_jobs
from zjjjzx.store import Store
from zjjjzx.web import PanelServer

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture()
def server(tmp_path):
    config_path = tmp_path / "config.json"
    config_path.write_text(
        json.dumps(
            {
                "profile": {"subjects": ["英语"], "grades": [1, 2, 3, 4, 5], "cities": ["宁波市"], "modes": ["线下"]},
                "storage": {
                    "database": "data/test.db",
                    "report": "data/report.html",
                    "images": "data/images",
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    config = load_config(config_path)
    with Store(config["storage"]["database"]) as store:
        document = (FIXTURES / "jobs.html").read_text(encoding="utf-8")
        for job in parse_jobs(document, "https://www.zjjjzx.com/"):
            store.upsert_job(job)
    instance = PanelServer(("127.0.0.1", 0), config)
    thread = threading.Thread(target=instance.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{instance.server_address[1]}"
    try:
        yield base, tmp_path
    finally:
        instance.shutdown()
        instance.server_close()
        thread.join(timeout=3)


def get_json(url: str):
    with urllib.request.urlopen(url, timeout=5) as response:
        return response.status, json.loads(response.read().decode("utf-8"))


def test_health(server):
    base, _ = server
    status, payload = get_json(base + "/api/health")
    assert status == 200
    assert payload["ok"] is True
    assert payload["version"]


def test_jobs(server):
    base, _ = server
    status, payload = get_json(base + "/api/jobs?limit=1")
    assert status == 200
    assert len(payload) == 1
    assert payload[0]["ext_id"] == "d8552"
    status, payload = get_json(base + "/api/jobs/d8552")
    assert status == 200
    assert payload["city"] == "宁波市"


def test_teachers_empty(server):
    base, _ = server
    status, payload = get_json(base + "/api/teachers")
    assert status == 200
    assert payload == []


def test_stats(server):
    base, _ = server
    status, payload = get_json(base + "/api/stats")
    assert status == 200
    assert payload["jobs"] == 2


def test_media_rejects_foreign_host(server):
    base, _ = server
    url = base + "/api/media?url=" + urllib.parse.quote("https://example.com/a.jpg")
    with pytest.raises(urllib.error.HTTPError) as error:
        urllib.request.urlopen(url, timeout=5)
    assert error.value.code == 403


def test_unknown_route(server):
    base, _ = server
    with pytest.raises(urllib.error.HTTPError) as error:
        urllib.request.urlopen(base + "/api/nope", timeout=5)
    assert error.value.code == 404


def test_page(server):
    base, _ = server
    with urllib.request.urlopen(base + "/", timeout=5) as response:
        body = response.read().decode("utf-8")
    assert response.status == 200
    assert "家教" in body


def test_media_url_validation():
    from zjjjzx.web import _validate_media_url

    assert _validate_media_url("https://www.zjjjzx.com/uploads/a.jpg")
    assert _validate_media_url("https://zjjjzx.com/a.png")
    assert _validate_media_url("http://www.zjjjzx.com/a.jpg") is not None
    assert _validate_media_url("https://example.com/a.jpg") is None
    assert _validate_media_url("https://www.zjjjzx.com:8080/a.jpg") is None
    assert _validate_media_url("https://www.zjjjzx.com@evil.com/a.jpg") is None
    assert _validate_media_url("file:///etc/passwd") is None
    assert _validate_media_url("") is None


def test_webui_override(monkeypatch, tmp_path):
    custom = tmp_path / "custom.html"
    custom.write_text("<!doctype html><title>custom</title>", encoding="utf-8")
    monkeypatch.setenv("ZJJJZX_WEBUI", str(custom))
    monkeypatch.chdir(tmp_path)
    from zjjjzx.web import _resolve_webui

    assert _resolve_webui() == custom
    monkeypatch.setenv("ZJJJZX_WEBUI", "custom.html")
    assert _resolve_webui() == tmp_path / "custom.html"
