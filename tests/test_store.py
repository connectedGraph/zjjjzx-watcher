from __future__ import annotations

from pathlib import Path

from zjjjzx.models import Job, Teacher
from zjjjzx.store import Store

FIXTURES = Path(__file__).parent / "fixtures"


def make_job(ext_id: str = "d1", **overrides) -> Job:
    values = {
        "ext_id": ext_id,
        "title": "5年级 - 数学",
        "grade": "5年级",
        "grade_rank": 5,
        "subject": "数学",
        "subjects": ["数学"],
        "price_text": "140元/次，2h",
        "price_min": 140,
        "price_max": 140,
        "price_unit": "次",
        "hours": 2,
        "hourly_min": 70,
        "hourly_max": 70,
        "city": "宁波市",
        "address": "鄞州区东海花园",
        "teaching_mode": "线下",
        "publish_date": "2026-12-07T12:09:39+08:00",
        "content_hash": "hash-1",
    }
    values.update(overrides)
    return Job(**values)


def test_upsert_lifecycle(tmp_path):
    store = Store(tmp_path / "test.db")
    job = make_job()
    assert store.upsert_job(job) == "new"
    assert store.upsert_job(make_job()) == "same"
    changed = make_job(price_text="160元/次，2h", hourly_min=80, hourly_max=80, content_hash="hash-2")
    assert store.upsert_job(changed) == "updated"
    stored = store.get_job("d1")
    assert stored["price_text"] == "160元/次，2h"
    assert stored["hourly_min"] == 80
    assert stored["is_pinned"] is False


def test_list_filters(tmp_path):
    store = Store(tmp_path / "test.db")
    store.upsert_job(make_job("d1"))
    store.upsert_job(make_job("d2", city="杭州市", address="西湖区文三路", content_hash="hash-2"))
    assert len(store.list_jobs()) == 2
    assert [item["ext_id"] for item in store.list_jobs(city="宁波")] == ["d1"]
    assert [item["ext_id"] for item in store.list_jobs(min_hourly=75)] == []
    assert [item["ext_id"] for item in store.list_jobs(search="东海")] == ["d1"]


def test_deactivate_missing(tmp_path):
    store = Store(tmp_path / "test.db")
    store.upsert_job(make_job("d1"))
    store.upsert_job(make_job("d2", content_hash="hash-2"))
    assert store.deactivate_missing_jobs(["d1"]) == 1
    assert store.get_job("d2")["is_active"] is False
    assert store.get_job("d1")["is_active"] is True


def test_teacher_roundtrip(tmp_path):
    store = Store(tmp_path / "test.db")
    teacher = Teacher(
        ext_id="t1",
        name="张老师",
        education="本科",
        school="宁波大学",
        subjects=["数学"],
        modes=["线上线下均可"],
        cities=["宁波市"],
        content_hash="h1",
    )
    assert store.upsert_teacher(teacher) == "new"
    assert store.upsert_teacher(teacher) == "same"
    stored = store.get_teacher("t1")
    assert stored["subjects"] == ["数学"]
    assert stored["cities"] == ["宁波市"]


def test_matches(tmp_path):
    store = Store(tmp_path / "test.db")
    store.save_match("scope", "teacher", "job", "d1", {"hard_pass": True, "score": 88, "breakdown": {"subject": 1}})
    rows = store.list_matches("scope", "teacher")
    assert len(rows) == 1
    assert rows[0]["score"] == 88
    assert rows[0]["breakdown"] == {"subject": 1}
    store.set_decision("scope", "teacher", "d1", "accepted")
    assert store.get_match("scope", "teacher", "job", "d1")["decision"] == "accepted"
