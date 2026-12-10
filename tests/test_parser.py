from __future__ import annotations

from pathlib import Path

from zjjjzx.parser import max_page, parse_jobs, parse_teachers

FIXTURES = Path(__file__).parent / "fixtures"
BASE = "https://www.zjjjzx.com/"
TEACHER_BASE = "https://www.zjjjzx.com/teacher/?page=1"


def test_parse_jobs():
    document = (FIXTURES / "jobs.html").read_text(encoding="utf-8")
    jobs = parse_jobs(document, BASE)
    assert len(jobs) == 2
    first = jobs[0]
    assert first.ext_id == "d8552"
    assert first.job_id == "5344"
    assert first.grade_rank == 5
    assert first.subjects == ["英语"]
    assert first.city == "宁波市"
    assert first.address == "鄞州区东海花园"
    assert first.hourly_min == 70
    assert first.service_fee == "210元"
    assert first.is_pinned is True
    assert first.source_url == BASE
    assert "置顶" in first.tags
    assert first.content_hash


def test_parse_teachers():
    document = (FIXTURES / "teachers.html").read_text(encoding="utf-8")
    teachers = parse_teachers(document, TEACHER_BASE, page=1)
    assert len(teachers) == 3
    first = teachers[0]
    assert first.ext_id == "t318"
    assert first.site_id == "318"
    assert first.name == "张老师"
    assert first.education == "本科"
    assert first.subjects == ["数学", "英语", "语文", "生物"]
    assert first.cities == ["宁波市", "杭州市"]
    assert first.photo_url.startswith("https://www.zjjjzx.com/uploads/teacher_photos/")
    assert first.source_url == BASE
    assert first.experience
    assert first.is_pinned is True


def test_max_page():
    document = (FIXTURES / "teachers.html").read_text(encoding="utf-8")
    assert max_page(document) == 22
