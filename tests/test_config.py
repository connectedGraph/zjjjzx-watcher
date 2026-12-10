from __future__ import annotations

import json
from pathlib import Path

from zjjjzx.config import ParentProfile, Profile, load_config, profile_scope


def write_config(tmp_path: Path, **overrides) -> Path:
    payload = {
        "profile": {
            "subjects": ["数学"],
            "grades": ["1-9"],
            "cities": ["宁波市"],
            "modes": ["线下"],
        },
        "parent": {"city": "宁波市", "subjects": ["数学"], "grade": "8"},
        "storage": {"database": "data/test.db", "images": "data/images", "report": "data/report.html"},
    }
    payload.update(overrides)
    path = tmp_path / "config.json"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


def test_load_config_resolves_storage(tmp_path, monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    path = write_config(tmp_path)
    config = load_config(path)
    assert Path(config["storage"]["database"]) == tmp_path / "data" / "test.db"
    assert config["server"]["port"] == 7710
    assert config["source"]["base_url"] == "https://www.zjjjzx.com"


def test_profile_from_config(tmp_path):
    config = load_config(write_config(tmp_path))
    profile = Profile.from_config(config)
    assert profile.grades == list(range(1, 10))
    assert profile.subjects == ["数学"]
    parent = ParentProfile.from_config(config)
    assert parent.grade == 8


def test_profile_scope_changes(tmp_path):
    config = load_config(write_config(tmp_path))
    scope = profile_scope(config)
    config["profile"]["subjects"] = ["英语"]
    assert profile_scope(config) != scope
