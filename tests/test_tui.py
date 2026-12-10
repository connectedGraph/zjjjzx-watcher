"""终端界面的无头测试。"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from textual.widgets import DataTable, Input, Select, Static, TabbedContent

from zjjjzx import tui
from zjjjzx.config import profile_scope
from zjjjzx.models import Job, Teacher
from zjjjzx.store import Store


def make_config(tmp_path: Path) -> dict[str, Any]:
    return {
        "storage": {
            "database": str(tmp_path / "test.db"),
            "images": str(tmp_path / "images"),
            "report": str(tmp_path / "report.html"),
        },
        "source": {
            "base_url": "https://www.zjjjzx.com",
            "job_path": "/",
            "teacher_path": "/teacher/",
        },
        "profile": {
            "role": "teacher",
            "subjects": ["数学"],
            "grades": [5, 8],
            "cities": ["杭州市"],
            "modes": ["线下"],
            "accept_fulltime": True,
            "accept_institution": True,
            "accept_non_zhejiang": False,
        },
        "parent": {"city": "杭州市", "subjects": ["数学"], "grade": 8, "modes": ["线下"]},
        "matching": {"weights": {}},
        "maps": {"provider": "amap", "city": "杭州市"},
    }


def seed_database(config: dict[str, Any]) -> None:
    jobs = [
        Job(
            ext_id="d100",
            title="5年级 - 数学",
            grade="5年级",
            grade_rank=5,
            subject="数学",
            subjects=["数学"],
            price_text="100元/小时",
            hourly_min=100,
            hourly_max=100,
            city="杭州市",
            address="西湖区文三路",
            teaching_mode="线下",
            teaching_time="周末上午",
            requirements="有耐心，基础巩固",
            student_situation="计算较弱",
            publish_date="2026-12-09T10:00:00+08:00",
            source_url="https://www.zjjjzx.com/",
        ),
        Job(
            ext_id="d101",
            title="6年级 - 英语",
            grade="6年级",
            grade_rank=6,
            subject="英语",
            subjects=["英语"],
            price_text="120元/次，2h",
            hourly_min=60,
            hourly_max=60,
            city="宁波市",
            address="鄞州区东海花园",
            teaching_mode="线下",
            publish_date="2026-12-08T09:00:00+08:00",
        ),
        Job(
            ext_id="d102",
            title="初二 - 物理",
            grade="初二",
            grade_rank=8,
            subject="物理",
            subjects=["物理"],
            price_text="150元/小时",
            hourly_min=150,
            hourly_max=150,
            city="杭州市",
            address="拱墅区湖墅南路",
            teaching_mode="线上",
            publish_date="2026-12-07T08:00:00+08:00",
        ),
    ]
    teachers = [
        Teacher(
            ext_id="t1",
            name="张老师",
            gender="女",
            education="本科",
            school="浙江大学",
            major="数学",
            subjects=["数学"],
            modes=["线下"],
            cities=["杭州市"],
            experience="中考数学提分经验",
            self_intro="耐心负责，善于打基础。",
            photo_url="https://www.zjjjzx.com/uploads/teacher_photos/teacher_1_x.jpg",
            source_url="https://www.zjjjzx.com/teacher/teacher/",
        ),
        Teacher(
            ext_id="t2",
            name="李老师",
            gender="男",
            education="硕士",
            school="宁波大学",
            major="英语",
            subjects=["英语"],
            modes=["线上线下均可"],
            cities=["宁波市"],
            experience="高中英语辅导",
            self_intro="注重方法与习惯。",
        ),
    ]
    scope = profile_scope(config)
    with Store(config["storage"]["database"]) as store:
        for job in jobs:
            store.upsert_job(job)
        for teacher in teachers:
            store.upsert_teacher(teacher)
        for job_id, score in (("d100", 88.0), ("d102", 64.0)):
            store.save_match(
                scope,
                "teacher",
                "job",
                job_id,
                {
                    "hard_pass": True,
                    "reason": "通过规则预筛",
                    "score": score,
                    "breakdown": {
                        "subject": {
                            "value": 1.0,
                            "weight": 25,
                            "points": 25.0,
                            "note": "科目命中：数学",
                        }
                    },
                    "llm_pass": None,
                    "llm_reason": "",
                },
            )
        for teacher_id, score in (("t1", 91.0), ("t2", 52.0)):
            store.save_match(
                scope,
                "parent",
                "teacher",
                teacher_id,
                {
                    "hard_pass": True,
                    "reason": "通过规则预筛",
                    "score": score,
                    "breakdown": {
                        "education": {
                            "value": 0.67,
                            "weight": 20,
                            "points": 13.3,
                            "note": "学历：本科",
                        }
                    },
                    "llm_pass": None,
                    "llm_reason": "",
                },
            )


def run_scenario(config: dict[str, Any], opened: list[str], photo_path: Path) -> None:
    async def scenario() -> None:
        app = tui.ZjjjzxApp(config)
        async with app.run_test(size=(170, 50)) as pilot:
            await pilot.pause(0.3)

            job_table = app.query_one("#job-table", DataTable)
            teacher_table = app.query_one("#teacher-table", DataTable)
            match_job_table = app.query_one("#match-job-table", DataTable)
            match_teacher_table = app.query_one("#match-teacher-table", DataTable)
            assert job_table.row_count == 3
            assert teacher_table.row_count == 2
            assert match_job_table.row_count == 2
            assert match_teacher_table.row_count == 2

            detail = app.query_one("#job-detail", Static)
            assert "西湖区文三路" in str(detail.render())
            assert "匹配评分" in str(detail.render())

            # 搜索框防抖过滤
            search = app.query_one("#job-search", Input)
            search.value = "数学"
            await pilot.pause(0.5)
            assert job_table.row_count == 1
            search.value = ""
            await pilot.pause(0.5)
            assert job_table.row_count == 3

            # 城市筛选
            city = app.query_one("#job-city", Select)
            city.value = "杭州市"
            await pilot.pause(0.2)
            assert job_table.row_count == 2
            city.clear()
            await pilot.pause(0.2)
            assert job_table.row_count == 3

            # 快捷键：搜索聚焦、清空、打开、刷新
            job_table.focus()
            await pilot.press("slash")
            await pilot.pause(0.1)
            assert app.focused is search
            await pilot.press("escape")
            await pilot.pause(0.1)
            assert app.focused is job_table

            job_table.move_cursor(row=0)
            await pilot.pause(0.1)
            await pilot.press("o")
            await pilot.pause(0.1)
            assert opened and "amap.com" in opened[-1]

            await pilot.press("f5")
            await pilot.pause(0.2)
            assert job_table.row_count == 3

            # 后台抓取完成后刷新表格（假抓取，不联网）
            await pilot.press("r")
            await pilot.pause(0.8)
            status = app.query_one("#status-bar", Static)
            assert "抓取完成" in str(status.render())
            assert job_table.row_count == 3

            # 教师视图与照片缓存提示
            tabs = app.query_one("#main-tabs", TabbedContent)
            tabs.active = "tab-teachers"
            await pilot.pause(0.3)
            assert tabs.active == "tab-teachers"
            teacher_table.focus()
            teacher_table.move_cursor(row=0)
            await pilot.pause(0.1)
            await pilot.press("p")
            await pilot.pause(0.6)
            teacher_detail = app.query_one("#teacher-detail", Static)
            assert str(photo_path) in str(teacher_detail.render())

            # 教师搜索
            teacher_search = app.query_one("#teacher-search", Input)
            teacher_search.value = "英语"
            await pilot.pause(0.5)
            assert teacher_table.row_count == 1

            # 匹配视图
            tabs.active = "tab-matches"
            await pilot.pause(0.3)
            assert tabs.active == "tab-matches"
            match_detail = app.query_one("#match-job-detail", Static)
            assert "匹配评分" in str(match_detail.render())
            assert "科目命中" in str(match_detail.render())

            await pilot.press("q")

        assert not app.is_running

    asyncio.run(scenario())


def test_tui_headless(tmp_path: Path, monkeypatch: Any) -> None:
    config = make_config(tmp_path)
    seed_database(config)
    photo_path = tmp_path / "photo.jpg"
    photo_path.write_bytes(b"not-a-real-image")
    opened: list[str] = []

    monkeypatch.setattr(tui, "open_url", lambda url: opened.append(url) or True)
    monkeypatch.setattr(tui, "open_path", lambda path: False)
    monkeypatch.setattr(
        tui,
        "cache_image",
        lambda store, url, directory: {"url": url, "path": str(photo_path)},
    )

    class FakeStats:
        def to_dict(self) -> dict[str, Any]:
            return {
                "new_jobs": 0,
                "updated_jobs": 0,
                "new_teachers": 0,
                "updated_teachers": 0,
                "errors": [],
            }

    monkeypatch.setattr(
        tui, "crawl_all", lambda config, store, progress=None: FakeStats()
    )

    run_scenario(config, opened, photo_path)


def test_run_tui_without_tty(tmp_path: Path, monkeypatch: Any, capsys: Any) -> None:
    class NoTTY:
        def isatty(self) -> bool:
            return False

    config = make_config(tmp_path)
    fake_sys = SimpleNamespace(stdin=NoTTY(), stdout=NoTTY(), stderr=sys.stderr)
    monkeypatch.setattr(tui, "sys", fake_sys)
    monkeypatch.delenv("ZJJJZX_TUI_FORCE", raising=False)

    tui.run_tui(config)

    assert "交互式终端" in capsys.readouterr().err
