from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from zjjjzx.legacy import import_legacy
from zjjjzx.store import Store

PAYLOAD = {
    "external_id": "d7575",
    "site_job_id": "4264",
    "title": "新5年级 - 数学",
    "grade": "新5年级",
    "subject": "数学",
    "price_text": "140元/次，2h",
    "address": "鄞州区常青藤小区",
    "teaching_mode": "线下",
    "gender": "不详",
    "teaching_time": "暑假10次",
    "requirements": "有经验的大学生",
    "publish_date": "2026-08-09 17:44:07",
    "raw_text": "新5年级 - 数学 140元/次，2h 城市： 宁波市 - 鄞州区常青藤小区",
}


def make_legacy(path: Path) -> None:
    connection = sqlite3.connect(path)
    connection.executescript(
        """
        CREATE TABLE listings (
            external_id TEXT PRIMARY KEY,
            payload TEXT NOT NULL,
            first_seen_at TEXT NOT NULL,
            last_seen_at TEXT NOT NULL
        );
        """
    )
    connection.execute(
        "INSERT INTO listings VALUES (?, ?, ?, ?)",
        ("d7575", json.dumps(PAYLOAD, ensure_ascii=False), "2026-08-09T16:05:10+00:00", "2026-08-09T16:05:10+00:00"),
    )
    connection.commit()
    connection.close()


def test_import_legacy(tmp_path):
    legacy_path = tmp_path / "watcher.db"
    make_legacy(legacy_path)
    store = Store(tmp_path / "new.db")
    stats = import_legacy(store, legacy_path)
    assert stats["new"] == 1
    job = store.get_job("d7575")
    assert job["city"] == "宁波市"
    assert job["grade_rank"] == 5
    assert job["hourly_min"] == 70
    assert job["first_seen_at"].startswith("2026-08-09")
    assert job["is_active"] is False
