from __future__ import annotations

from zjjjzx.config import ParentProfile, Profile
from zjjjzx.match import match_job, match_teacher
from zjjjzx.models import Job, Teacher


def job(**overrides) -> Job:
    values = {
        "ext_id": "d1",
        "title": "5年级 - 数学",
        "grade": "5年级",
        "grade_rank": 5,
        "subject": "数学",
        "subjects": ["数学"],
        "price_text": "140元/次，2h",
        "hourly_min": 70,
        "hourly_max": 70,
        "city": "宁波市",
        "address": "鄞州区东海花园",
        "teaching_mode": "线下",
        "publish_date": "",
    }
    values.update(overrides)
    return Job(**values)


def profile(**overrides) -> Profile:
    values = {
        "subjects": ["数学", "英语"],
        "grades": [1, 2, 3, 4, 5, 6, 7, 8, 9],
        "cities": ["宁波市"],
        "modes": ["线下"],
    }
    values.update(overrides)
    return Profile(**values)


def test_full_match_scores_high():
    result = match_job(job(), profile())
    assert result.hard_pass is True
    assert result.score > 85
    assert set(result.breakdown) == {"subject", "grade", "location", "price", "mode", "freshness"}
    total = sum(item["points"] for item in result.breakdown.values())
    assert abs(total - result.score) < 1.5


def test_city_mismatch_fails():
    result = match_job(job(city="杭州市"), profile())
    assert result.hard_pass is False
    assert "城市" in result.reason


def test_subject_mismatch_fails():
    result = match_job(job(subject="语文", subjects=["语文"]), profile())
    assert result.hard_pass is False
    assert "科目" in result.reason


def test_grade_mismatch_fails():
    result = match_job(job(grade="高三", grade_rank=12), profile())
    assert result.hard_pass is False
    assert "年级" in result.reason


def test_mode_mismatch_fails():
    result = match_job(job(teaching_mode="线上"), profile(modes=["线下"]))
    assert result.hard_pass is False
    assert "授课方式" in result.reason


def test_exclude_keyword_fails():
    result = match_job(job(requirements="要求专职在校老师"), profile(exclude_keywords=["在职老师", "专职在校老师"]))
    assert result.hard_pass is False
    assert "排除词" in result.reason


def test_distance_limit():
    result = match_job(job(), profile(max_distance_km=10), distance_meters=15000)
    assert result.hard_pass is False
    assert "距离" in result.reason


def test_teacher_match():
    teacher = Teacher(
        ext_id="t1",
        name="张老师",
        education="硕士",
        school="浙江大学",
        subjects=["数学", "英语"],
        modes=["线上线下均可"],
        cities=["宁波市"],
        experience="带过两届初三数学，学生提分明显",
        last_changed_at="2026-12-09T10:00:00+08:00",
    )
    result = match_teacher(teacher, ParentProfile(city="宁波市", subjects=["数学"], modes=["线下"]))
    assert result.hard_pass is True
    assert result.score > 60
    assert result.breakdown["school"]["value"] == 1.0


def test_teacher_city_mismatch():
    teacher = Teacher(ext_id="t1", cities=["杭州市"], subjects=["数学"])
    result = match_teacher(teacher, ParentProfile(city="宁波市", subjects=["数学"]))
    assert result.hard_pass is False
