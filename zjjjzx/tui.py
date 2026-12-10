"""终端界面：需求单、教师与匹配结果的只读浏览。

界面使用 Textual 实现。数据访问集中在 ``_fetch_snapshot`` 的短事务内；
抓取与照片下载分别放在后台线程执行，避免阻塞事件循环。
"""

from __future__ import annotations

import os
import sys
from typing import Any

from rich.text import Text
from textual import on, work
from textual.app import App, ComposeResult
from textual.containers import Horizontal, VerticalScroll
from textual.widgets import (
    DataTable,
    Footer,
    Header,
    Input,
    Select,
    Static,
    TabbedContent,
    TabPane,
)

from .config import profile_scope
from .crawler import crawl_all
from .images import cache_image, open_path, open_url
from .maps import map_url
from .store import Store

DIMENSION_NAMES = {
    "subject": "科目",
    "grade": "年级",
    "location": "地点",
    "price": "课酬",
    "mode": "方式",
    "freshness": "新鲜度",
    "education": "学历",
    "school": "院校",
    "experience": "经验",
}

TAG_LABELS = (
    ("is_pinned", "置顶"),
    ("is_fulltime", "专职"),
    ("is_institution", "机构"),
    ("non_zhejiang", "入户"),
)


def _price_text(job: dict[str, Any]) -> str:
    if job.get("hourly_min"):
        low = job["hourly_min"]
        high = job.get("hourly_max") or low
        if low == high:
            return f"{low:g}/时"
        return f"{low:g}-{high:g}/时"
    return (job.get("price_text") or "")[:16]


def _date_text(value: str | None) -> str:
    return (value or "")[:10]


def _join(value: Any) -> str:
    if isinstance(value, (list, tuple)):
        return "、".join(str(item) for item in value if item)
    return str(value or "")


def _tags_text(job: dict[str, Any]) -> str:
    return "·".join(label for key, label in TAG_LABELS if job.get(key))


def _select_value(value: Any) -> str:
    if value is None or value is Select.BLANK or value is getattr(Select, "NULL", None):
        return ""
    return str(value)


def _append_field(text: Text, label: str, value: Any, *, style: str = "") -> None:
    text_value = "" if value is None else str(value).strip()
    if not text_value:
        return
    text.append(f"{label}：", style="bold")
    text.append(text_value + "\n", style=style)


def _append_match(text: Text, match: dict[str, Any] | None) -> None:
    if not match:
        return
    text.append("\n匹配评分\n", style="bold")
    if not match.get("hard_pass", True):
        text.append("未通过规则预筛\n", style="bold red")
    text.append(f"分数 {float(match.get('score') or 0):.1f}", style="bold green")
    text.append(f"　{match.get('reason') or ''}\n")
    if match.get("llm_reason"):
        text.append(f"语义研判：{match['llm_reason']}\n", style="magenta")
    for key, item in (match.get("breakdown") or {}).items():
        label = DIMENSION_NAMES.get(key, key)
        text.append(
            f"  {label}  {float(item.get('points') or 0):5.1f}  "
            f"值 {float(item.get('value') or 0):.2f} × 权重 {float(item.get('weight') or 0):g}  "
            f"{item.get('note') or ''}\n",
            style="dim",
        )


class ZjjjzxApp(App[None]):
    """浙江家教网终端界面。"""

    TITLE = "浙江家教网 · 终端"
    CSS = """
    Screen {
        background: $surface;
    }
    #status-bar {
        height: 1;
        padding: 0 1;
        background: $boost;
        color: $text-muted;
        text-wrap: nowrap;
        text-overflow: ellipsis;
    }
    #main-tabs, #match-tabs {
        height: 1fr;
    }
    TabPane {
        padding: 0;
    }
    .filter-bar {
        height: 3;
        padding: 0 1;
        align: center middle;
    }
    .filter-bar Input {
        width: 1fr;
        margin-right: 1;
    }
    .filter-bar Select {
        width: 22;
        margin-right: 1;
    }
    .split {
        height: 1fr;
    }
    .split DataTable {
        width: 3fr;
        height: 1fr;
    }
    .detail-scroll {
        width: 2fr;
        height: 1fr;
        padding: 0 1;
        border-left: solid $primary;
    }
    .detail {
        width: 1fr;
        padding: 0 1 1 1;
    }
    """

    BINDINGS = [
        ("q", "quit", "退出"),
        ("/", "focus_search", "搜索"),
        ("escape", "clear_filters", "清空筛选"),
        ("o", "open_current", "打开"),
        ("m", "open_map", "地图"),
        ("p", "show_photo", "照片"),
        ("r", "crawl", "抓取"),
        ("f5", "reload_data", "刷新"),
    ]

    def __init__(self, config: dict[str, Any]) -> None:
        super().__init__()
        self.config = config
        self._jobs: list[dict[str, Any]] = []
        self._teachers: list[dict[str, Any]] = []
        self._jobs_by_id: dict[str, dict[str, Any]] = {}
        self._teachers_by_id: dict[str, dict[str, Any]] = {}
        self._job_matches: dict[str, dict[str, Any]] = {}
        self._teacher_matches: dict[str, dict[str, Any]] = {}
        self._match_job_rows: list[dict[str, Any]] = []
        self._match_teacher_rows: list[dict[str, Any]] = []
        self._filtered_job_ids: list[str] = []
        self._filtered_teacher_ids: list[str] = []
        self._match_job_ids: list[str] = []
        self._match_teacher_ids: list[str] = []
        self._photo_paths: dict[str, str] = {}
        self._job_timer: Any = None
        self._teacher_timer: Any = None
        self._busy = False

    # ---------------------------------------------------------------- 结构
    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield Static("正在读取数据…", id="status-bar")
        with TabbedContent(id="main-tabs"):
            with TabPane("需求单", id="tab-jobs"):
                with Horizontal(classes="filter-bar"):
                    yield Input(placeholder="搜索需求：科目、地址、要求", id="job-search")
                    yield Select([], prompt="全部城市", allow_blank=True, id="job-city")
                    yield Select([], prompt="全部科目", allow_blank=True, id="job-subject")
                with Horizontal(classes="split"):
                    yield DataTable(
                        id="job-table",
                        cursor_type="row",
                        zebra_stripes=True,
                        show_row_labels=False,
                    )
                    with VerticalScroll(classes="detail-scroll"):
                        yield Static("选择一条需求查看详情", id="job-detail", classes="detail")
            with TabPane("教师", id="tab-teachers"):
                with Horizontal(classes="filter-bar"):
                    yield Input(placeholder="搜索教师：姓名、学校、专业、经历", id="teacher-search")
                    yield Select([], prompt="全部城市", allow_blank=True, id="teacher-city")
                    yield Select([], prompt="全部学历", allow_blank=True, id="teacher-education")
                with Horizontal(classes="split"):
                    yield DataTable(
                        id="teacher-table",
                        cursor_type="row",
                        zebra_stripes=True,
                        show_row_labels=False,
                    )
                    with VerticalScroll(classes="detail-scroll"):
                        yield Static("选择一位教师查看简历", id="teacher-detail", classes="detail")
            with TabPane("匹配结果", id="tab-matches"):
                with TabbedContent(id="match-tabs"):
                    with TabPane("教师 → 需求单", id="tab-match-jobs"):
                        with Horizontal(classes="split"):
                            yield DataTable(
                                id="match-job-table",
                                cursor_type="row",
                                zebra_stripes=True,
                                show_row_labels=False,
                            )
                            with VerticalScroll(classes="detail-scroll"):
                                yield Static(
                                    "暂无匹配记录", id="match-job-detail", classes="detail"
                                )
                    with TabPane("家长 → 教师", id="tab-match-teachers"):
                        with Horizontal(classes="split"):
                            yield DataTable(
                                id="match-teacher-table",
                                cursor_type="row",
                                zebra_stripes=True,
                                show_row_labels=False,
                            )
                            with VerticalScroll(classes="detail-scroll"):
                                yield Static(
                                    "暂无匹配记录", id="match-teacher-detail", classes="detail"
                                )
        yield Footer(compact=True)

    def on_mount(self) -> None:
        self.theme = "textual-dark"
        self._setup_tables()
        self.reload_data()
        self.query_one("#job-table", DataTable).focus()

    def _setup_tables(self) -> None:
        job_table = self.query_one("#job-table", DataTable)
        job_table.add_column("编号", width=8)
        job_table.add_column("年级", width=8)
        job_table.add_column("科目", width=10)
        job_table.add_column("课酬", width=11)
        job_table.add_column("城市/地址", width=24)
        job_table.add_column("发布", width=10)
        job_table.add_column("标签", width=10)
        job_table.add_column("匹配分", width=7)

        teacher_table = self.query_one("#teacher-table", DataTable)
        teacher_table.add_column("编号", width=8)
        teacher_table.add_column("姓名", width=8)
        teacher_table.add_column("学历", width=6)
        teacher_table.add_column("学校", width=16)
        teacher_table.add_column("科目", width=18)
        teacher_table.add_column("意向城市", width=14)

        match_job_table = self.query_one("#match-job-table", DataTable)
        match_job_table.add_column("分数", width=6)
        match_job_table.add_column("编号", width=8)
        match_job_table.add_column("年级", width=8)
        match_job_table.add_column("科目", width=10)
        match_job_table.add_column("城市", width=12)
        match_job_table.add_column("课酬", width=11)

        match_teacher_table = self.query_one("#match-teacher-table", DataTable)
        match_teacher_table.add_column("分数", width=6)
        match_teacher_table.add_column("编号", width=8)
        match_teacher_table.add_column("姓名", width=8)
        match_teacher_table.add_column("学历", width=6)
        match_teacher_table.add_column("学校", width=14)
        match_teacher_table.add_column("科目", width=16)

    # ---------------------------------------------------------------- 数据
    def _fetch_snapshot(self) -> dict[str, Any]:
        """在短事务内读取全部展示数据。"""
        database = self.config.get("storage", {}).get("database", "data/zjjjzx.db")
        scope = profile_scope(self.config)
        with Store(database) as store:
            jobs = store.list_jobs(limit=2000)
            teachers = store.list_teachers(limit=2000)
            job_matches = store.list_matches(scope, "teacher", limit=2000)
            teacher_matches = store.list_matches(scope, "parent", limit=2000)
            stats = store.stats()
        return {
            "jobs": jobs,
            "teachers": teachers,
            "job_matches": job_matches,
            "teacher_matches": teacher_matches,
            "stats": stats,
        }

    def reload_data(self) -> None:
        try:
            snapshot = self._fetch_snapshot()
        except Exception as error:  # 数据库缺失或损坏时保持界面可用
            self.notify(f"读取数据失败：{error}", severity="error", timeout=8)
            self._set_status(f"读取数据失败：{error}")
            return
        self._apply_snapshot(snapshot)

    def _apply_snapshot(self, snapshot: dict[str, Any]) -> None:
        self._jobs = snapshot["jobs"]
        self._teachers = snapshot["teachers"]
        self._jobs_by_id = {job["ext_id"]: job for job in self._jobs}
        self._teachers_by_id = {teacher["ext_id"]: teacher for teacher in self._teachers}
        self._job_matches = {
            item["item_id"]: item
            for item in snapshot["job_matches"]
            if item.get("item_type") == "job"
        }
        self._teacher_matches = {
            item["item_id"]: item
            for item in snapshot["teacher_matches"]
            if item.get("item_type") == "teacher"
        }
        self._match_job_rows = list(snapshot["job_matches"])
        self._match_teacher_rows = list(snapshot["teacher_matches"])

        self._refresh_filter_options()
        self._render_jobs()
        self._render_teachers()
        self._render_matches()
        self._update_stats(snapshot["stats"])

    def _refresh_filter_options(self) -> None:
        cities = sorted({job["city"] for job in self._jobs if job.get("city")})
        subjects = sorted(
            {
                subject
                for job in self._jobs
                for subject in (
                    job.get("subjects") or ([job["subject"]] if job.get("subject") else [])
                )
                if subject
            }
        )
        teacher_cities = sorted(
            {
                city
                for teacher in self._teachers
                for city in (teacher.get("cities") or [])
                if city
            }
        )
        educations = sorted(
            {teacher["education"] for teacher in self._teachers if teacher.get("education")}
        )
        self._refresh_select("#job-city", cities)
        self._refresh_select("#job-subject", subjects)
        self._refresh_select("#teacher-city", teacher_cities)
        self._refresh_select("#teacher-education", educations)

    def _refresh_select(self, selector: str, values: list[str]) -> None:
        select = self.query_one(selector, Select)
        current = _select_value(select.value)
        select.set_options([(value, value) for value in values])
        if current and current in values:
            select.value = current

    def _update_stats(self, stats: dict[str, Any]) -> None:
        jobs = stats.get("jobs", len(self._jobs))
        teachers = stats.get("teachers", len(self._teachers))
        latest = (stats.get("latest_publish") or "")[:16].replace("T", " ")
        self.sub_title = f"需求 {jobs} · 教师 {teachers}"
        self._set_status(
            f"需求 {jobs} · 教师 {teachers} · 匹配 师→需 {len(self._match_job_rows)} · "
            f"家→师 {len(self._match_teacher_rows)} · 最新发布 {latest or '—'} · "
            "r 抓取　F5 刷新　q 退出"
        )

    # ---------------------------------------------------------------- 渲染
    def _render_jobs(self) -> None:
        table = self.query_one("#job-table", DataTable)
        search = self.query_one("#job-search", Input).value.strip().lower()
        city = _select_value(self.query_one("#job-city", Select).value)
        subject = _select_value(self.query_one("#job-subject", Select).value)

        rows: list[dict[str, Any]] = []
        for job in self._jobs:
            haystack = " ".join(
                str(job.get(key) or "")
                for key in (
                    "title",
                    "subject",
                    "requirements",
                    "address",
                    "city",
                    "teaching_time",
                    "student_situation",
                    "raw_text",
                )
            ).lower()
            if search and search not in haystack:
                continue
            if city and job.get("city") != city:
                continue
            if subject and subject not in (job.get("subjects") or [job.get("subject")]):
                continue
            rows.append(job)

        self._filtered_job_ids = [job["ext_id"] for job in rows]
        table.clear()
        for job in rows:
            match = self._job_matches.get(job["ext_id"])
            score = f"{float(match['score']):.0f}" if match else "—"
            table.add_row(
                job["ext_id"],
                job.get("grade") or "—",
                job.get("subject") or "—",
                _price_text(job),
                f"{job.get('city') or ''} {job.get('address') or ''}".strip() or "—",
                _date_text(job.get("publish_date")),
                _tags_text(job) or "—",
                score,
                key=job["ext_id"],
            )
        if rows:
            table.move_cursor(row=0)
            self._render_job_detail(rows[0], self._job_matches.get(rows[0]["ext_id"]))
        else:
            self.query_one("#job-detail", Static).update(Text("没有符合筛选条件的需求"))

    def _render_teachers(self) -> None:
        table = self.query_one("#teacher-table", DataTable)
        search = self.query_one("#teacher-search", Input).value.strip().lower()
        city = _select_value(self.query_one("#teacher-city", Select).value)
        education = _select_value(self.query_one("#teacher-education", Select).value)

        rows: list[dict[str, Any]] = []
        for teacher in self._teachers:
            haystack = " ".join(
                [
                    str(teacher.get("name") or ""),
                    str(teacher.get("school") or ""),
                    str(teacher.get("major") or ""),
                    str(teacher.get("experience") or ""),
                    str(teacher.get("self_intro") or ""),
                    _join(teacher.get("subjects")),
                    _join(teacher.get("cities")),
                ]
            ).lower()
            if search and search not in haystack:
                continue
            if city and city not in (teacher.get("cities") or []):
                continue
            if education and teacher.get("education") != education:
                continue
            rows.append(teacher)

        self._filtered_teacher_ids = [teacher["ext_id"] for teacher in rows]
        table.clear()
        for teacher in rows:
            table.add_row(
                teacher["ext_id"],
                teacher.get("name") or "—",
                teacher.get("education") or "—",
                teacher.get("school") or "—",
                _join(teacher.get("subjects")) or "—",
                _join(teacher.get("cities")) or "—",
                key=teacher["ext_id"],
            )
        if rows:
            table.move_cursor(row=0)
            self._render_teacher_detail(rows[0])
        else:
            self.query_one("#teacher-detail", Static).update(Text("没有符合筛选条件的教师"))

    def _render_matches(self) -> None:
        job_table = self.query_one("#match-job-table", DataTable)
        job_table.clear()
        self._match_job_ids = []
        for match in self._match_job_rows:
            job = self._jobs_by_id.get(match["item_id"], {})
            self._match_job_ids.append(match["item_id"])
            job_table.add_row(
                f"{float(match.get('score') or 0):.0f}",
                match["item_id"],
                job.get("grade") or "—",
                job.get("subject") or "—",
                job.get("city") or "—",
                _price_text(job) if job else "—",
                key=match["item_id"],
            )
        if self._match_job_rows:
            job_table.move_cursor(row=0)
            self._render_match_job(self._match_job_rows[0])
        else:
            self.query_one("#match-job-detail", Static).update(
                Text("暂无匹配记录。先运行 zjjjzx match，或按 r 抓取后重试。")
            )

        teacher_table = self.query_one("#match-teacher-table", DataTable)
        teacher_table.clear()
        self._match_teacher_ids = []
        for match in self._match_teacher_rows:
            teacher = self._teachers_by_id.get(match["item_id"], {})
            self._match_teacher_ids.append(match["item_id"])
            teacher_table.add_row(
                f"{float(match.get('score') or 0):.0f}",
                match["item_id"],
                teacher.get("name") or "—",
                teacher.get("education") or "—",
                teacher.get("school") or "—",
                _join(teacher.get("subjects")) or "—",
                key=match["item_id"],
            )
        if self._match_teacher_rows:
            teacher_table.move_cursor(row=0)
            self._render_match_teacher(self._match_teacher_rows[0])
        else:
            self.query_one("#match-teacher-detail", Static).update(
                Text("暂无匹配记录。先运行 zjjjzx match --role parent。")
            )

    # ---------------------------------------------------------------- 详情
    def _job_text(
        self, job: dict[str, Any] | None, match: dict[str, Any] | None = None
    ) -> Text:
        text = Text()
        if not job:
            text.append("该需求已不在库中\n")
            _append_match(text, match)
            return text
        text.append(f"{job['ext_id']} · {job.get('title') or '未命名需求'}\n", style="bold")
        _append_field(text, "城市/地址", f"{job.get('city') or ''} {job.get('address') or ''}".strip())
        _append_field(text, "课酬", job.get("price_text") or _price_text(job))
        _append_field(text, "年级/科目", f"{job.get('grade') or '—'} / {job.get('subject') or '—'}")
        _append_field(
            text,
            "授课方式",
            f"{job.get('teaching_mode') or '—'} · 学生性别 {job.get('student_gender') or '未标注'}",
        )
        _append_field(text, "发布时间", (job.get("publish_date") or "").replace("T", " ")[:16])
        _append_field(text, "标签", _tags_text(job))
        _append_field(text, "服务费", job.get("service_fee"))
        _append_field(text, "授课时间", job.get("teaching_time"))
        _append_field(text, "学生情况", job.get("student_situation"))
        _append_field(text, "完整要求", job.get("requirements"))
        link = map_url(job, self.config.get("maps", {}).get("provider", "amap"))
        if link:
            text.append("\n地图：", style="bold")
            text.append(link + "\n", style="underline")
        if job.get("source_url"):
            text.append("来源：", style="bold")
            text.append(job["source_url"] + "\n", style="underline")
        _append_match(text, match or self._job_matches.get(job["ext_id"]))
        return text

    def _teacher_text(
        self, teacher: dict[str, Any] | None, match: dict[str, Any] | None = None
    ) -> Text:
        text = Text()
        if not teacher:
            text.append("该教师已不在库中\n")
            _append_match(text, match)
            return text
        text.append(f"{teacher['ext_id']} · {teacher.get('name') or '未署名'}\n", style="bold")
        _append_field(text, "性别", teacher.get("gender"))
        _append_field(text, "学历", teacher.get("education"))
        _append_field(text, "学校/专业", f"{teacher.get('school') or '—'} / {teacher.get('major') or '—'}")
        _append_field(text, "可教科目", _join(teacher.get("subjects")))
        _append_field(text, "授课方式", _join(teacher.get("modes")))
        _append_field(text, "意向城市", _join(teacher.get("cities")))
        _append_field(text, "照片", teacher.get("photo_url"), style="underline")
        _append_field(text, "教学经验", teacher.get("experience"))
        _append_field(text, "自我介绍", teacher.get("self_intro"))
        _append_field(text, "证书资质", teacher.get("certificates"))
        if teacher.get("source_url"):
            text.append("来源：", style="bold")
            text.append(teacher["source_url"] + "\n", style="underline")
        cached = self._photo_paths.get(teacher["ext_id"])
        if cached:
            text.append("照片缓存：", style="bold")
            text.append(cached + "\n", style="green")
        _append_match(text, match or self._teacher_matches.get(teacher["ext_id"]))
        return text

    def _render_job_detail(
        self, job: dict[str, Any] | None, match: dict[str, Any] | None = None
    ) -> None:
        self.query_one("#job-detail", Static).update(self._job_text(job, match))

    def _render_teacher_detail(
        self, teacher: dict[str, Any] | None, match: dict[str, Any] | None = None
    ) -> None:
        self.query_one("#teacher-detail", Static).update(self._teacher_text(teacher, match))

    def _render_match_job(self, match: dict[str, Any]) -> None:
        job = self._jobs_by_id.get(match["item_id"])
        self.query_one("#match-job-detail", Static).update(self._job_text(job, match))

    def _render_match_teacher(self, match: dict[str, Any]) -> None:
        teacher = self._teachers_by_id.get(match["item_id"])
        self.query_one("#match-teacher-detail", Static).update(
            self._teacher_text(teacher, match)
        )

    def _set_status(self, message: str) -> None:
        self.query_one("#status-bar", Static).update(message)

    # ---------------------------------------------------------------- 事件
    @on(Input.Changed, "#job-search")
    def _job_search_changed(self, event: Input.Changed) -> None:
        if self._job_timer is not None:
            self._job_timer.stop()
        self._job_timer = self.set_timer(0.25, self._render_jobs)

    @on(Input.Submitted, "#job-search")
    def _job_search_submitted(self, event: Input.Submitted) -> None:
        if self._job_timer is not None:
            self._job_timer.stop()
        self._render_jobs()

    @on(Input.Changed, "#teacher-search")
    def _teacher_search_changed(self, event: Input.Changed) -> None:
        if self._teacher_timer is not None:
            self._teacher_timer.stop()
        self._teacher_timer = self.set_timer(0.25, self._render_teachers)

    @on(Input.Submitted, "#teacher-search")
    def _teacher_search_submitted(self, event: Input.Submitted) -> None:
        if self._teacher_timer is not None:
            self._teacher_timer.stop()
        self._render_teachers()

    def on_select_changed(self, event: Select.Changed) -> None:
        if event.select.id in ("job-city", "job-subject"):
            self._render_jobs()
        elif event.select.id in ("teacher-city", "teacher-education"):
            self._render_teachers()

    def on_tabbed_content_tab_activated(self, event: TabbedContent.TabActivated) -> None:
        """切换标签后把焦点交给对应表格，避免焦点滞留在隐藏面板。"""
        if event.pane is None or event.pane.id is None:
            return
        if event.tabbed_content.id == "main-tabs":
            self._focus_pane(event.pane.id)
        elif (
            event.tabbed_content.id == "match-tabs"
            and self._active_pane() == "tab-matches"
        ):
            self._focus_pane("tab-matches")

    def _focus_pane(self, pane_id: str) -> None:
        selector = {
            "tab-jobs": "#job-table",
            "tab-teachers": "#teacher-table",
            "tab-matches": (
                "#match-job-table"
                if self._active_match_pane() == "tab-match-jobs"
                else "#match-teacher-table"
            ),
        }.get(pane_id)
        if selector:
            self.query_one(selector, DataTable).focus()

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        table_id = event.data_table.id
        key = str(event.row_key.value)
        if table_id == "job-table":
            self._render_job_detail(self._jobs_by_id.get(key), self._job_matches.get(key))
        elif table_id == "teacher-table":
            self._render_teacher_detail(self._teachers_by_id.get(key))
        elif table_id == "match-job-table":
            match = self._job_matches.get(key)
            if match is None:
                match = next(
                    (item for item in self._match_job_rows if item["item_id"] == key), None
                )
            if match:
                self._render_match_job(match)
        elif table_id == "match-teacher-table":
            match = self._teacher_matches.get(key)
            if match is None:
                match = next(
                    (item for item in self._match_teacher_rows if item["item_id"] == key), None
                )
            if match:
                self._render_match_teacher(match)

    # ---------------------------------------------------------------- 快捷键
    def _active_pane(self) -> str:
        return self.query_one("#main-tabs", TabbedContent).active or "tab-jobs"

    def _active_match_pane(self) -> str:
        return self.query_one("#match-tabs", TabbedContent).active or "tab-match-jobs"

    def _current_job(self) -> dict[str, Any] | None:
        pane = self._active_pane()
        if pane == "tab-jobs":
            table = self.query_one("#job-table", DataTable)
            index = table.cursor_row
            if 0 <= index < len(self._filtered_job_ids):
                return self._jobs_by_id.get(self._filtered_job_ids[index])
        elif pane == "tab-matches":
            if self._active_match_pane() == "tab-match-jobs":
                table = self.query_one("#match-job-table", DataTable)
                index = table.cursor_row
                if 0 <= index < len(self._match_job_ids):
                    return self._jobs_by_id.get(self._match_job_ids[index])
        return None

    def _current_teacher(self) -> dict[str, Any] | None:
        pane = self._active_pane()
        if pane == "tab-teachers":
            table = self.query_one("#teacher-table", DataTable)
            index = table.cursor_row
            if 0 <= index < len(self._filtered_teacher_ids):
                return self._teachers_by_id.get(self._filtered_teacher_ids[index])
        elif pane == "tab-matches":
            if self._active_match_pane() == "tab-match-teachers":
                table = self.query_one("#match-teacher-table", DataTable)
                index = table.cursor_row
                if 0 <= index < len(self._match_teacher_ids):
                    return self._teachers_by_id.get(self._match_teacher_ids[index])
        return None

    def _site_url(self, path: str) -> str:
        base = self.config.get("source", {}).get("base_url", "https://www.zjjjzx.com")
        return base.rstrip("/") + "/" + path.lstrip("/")

    def action_focus_search(self) -> None:
        pane = self._active_pane()
        if pane == "tab-jobs":
            self.query_one("#job-search", Input).focus()
        elif pane == "tab-teachers":
            self.query_one("#teacher-search", Input).focus()
        elif pane == "tab-matches":
            self.query_one(
                "#match-job-table" if self._active_match_pane() == "tab-match-jobs"
                else "#match-teacher-table",
                DataTable,
            ).focus()

    def action_clear_filters(self) -> None:
        pane = self._active_pane()
        if pane == "tab-jobs":
            self.query_one("#job-search", Input).value = ""
            self.query_one("#job-city", Select).clear()
            self.query_one("#job-subject", Select).clear()
            self._render_jobs()
            self.query_one("#job-table", DataTable).focus()
        elif pane == "tab-teachers":
            self.query_one("#teacher-search", Input).value = ""
            self.query_one("#teacher-city", Select).clear()
            self.query_one("#teacher-education", Select).clear()
            self._render_teachers()
            self.query_one("#teacher-table", DataTable).focus()

    def action_open_current(self) -> None:
        job = self._current_job()
        if job:
            link = map_url(job, self.config.get("maps", {}).get("provider", "amap"))
            link = link or job.get("source_url") or self._site_url("")
            self._open_link(link, "需求")
            return
        teacher = self._current_teacher()
        if teacher:
            link = teacher.get("source_url") or self._site_url(
                self.config.get("source", {}).get("teacher_path", "/teacher/")
            )
            self._open_link(link, "教师简历")
            return
        self.notify("当前视图没有可打开的条目")

    def action_open_map(self) -> None:
        job = self._current_job()
        if not job:
            self.notify("当前条目没有地址")
            return
        link = map_url(job, self.config.get("maps", {}).get("provider", "amap"))
        if not link:
            self.notify("当前需求没有地址")
            return
        self._open_link(link, "地图")

    def _open_link(self, url: str, label: str) -> None:
        if not url:
            self.notify(f"{label}没有可用链接")
            return
        if open_url(url):
            self.notify(f"已打开{label}：{url}", timeout=4)
            self._set_status(f"已打开{label}：{url}")
        else:
            self.notify(f"无法打开{label}，链接：{url}", severity="warning", timeout=8)
            self._set_status(f"无法打开{label}：{url}")

    def action_show_photo(self) -> None:
        teacher = self._current_teacher()
        if not teacher:
            self.notify("当前视图没有教师照片")
            return
        url = teacher.get("photo_url")
        if not url:
            self.notify("该教师未提供照片")
            return
        self._set_status(f"正在获取照片：{teacher.get('name') or teacher['ext_id']}")
        self._photo_worker(url, teacher["ext_id"])

    @work(thread=True, group="photo", exclusive=True)
    def _photo_worker(self, url: str, ext_id: str) -> None:
        try:
            database = self.config.get("storage", {}).get("database", "data/zjjjzx.db")
            directory = self.config.get("storage", {}).get("images", "data/images")
            with Store(database) as store:
                item = cache_image(store, url, directory)
            path = str(item["path"])
            graphical = bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
            opened = open_path(path) if graphical else False
            self.call_from_thread(self._photo_done, ext_id, path, opened)
        except Exception as error:
            self.call_from_thread(self._photo_failed, str(error))

    def _photo_done(self, ext_id: str, path: str, opened: bool) -> None:
        self._photo_paths[ext_id] = path
        current = self._current_teacher()
        if current and current.get("ext_id") == ext_id:
            if self._active_pane() == "tab-matches":
                match = self._teacher_matches.get(ext_id)
                self.query_one("#match-teacher-detail", Static).update(
                    self._teacher_text(current, match)
                )
            else:
                self._render_teacher_detail(current)
        if opened:
            self._set_status(f"已打开照片：{path}")
            self.notify(f"已打开照片：{path}", timeout=5)
        else:
            self._set_status(f"照片已缓存：{path}")
            self.notify(f"照片已缓存，本地路径见详情：{path}", timeout=8)

    def _photo_failed(self, message: str) -> None:
        self._set_status(f"照片获取失败：{message}")
        self.notify(f"照片获取失败：{message}", severity="error", timeout=8)

    def action_reload_data(self) -> None:
        self.reload_data()
        self.notify("数据已刷新", timeout=2)

    def action_crawl(self) -> None:
        if self._busy:
            self.notify("抓取已在进行中，请稍候")
            return
        self._busy = True
        self._set_status("开始后台抓取需求单与教师简历…")
        self.notify("已启动后台抓取，界面可继续操作", timeout=4)
        self._crawl_worker()

    @work(thread=True, group="crawl", exclusive=True)
    def _crawl_worker(self) -> None:
        try:
            database = self.config.get("storage", {}).get("database", "data/zjjjzx.db")
            with Store(database) as store:
                stats = crawl_all(self.config, store, progress=self._crawl_progress)
            snapshot = self._fetch_snapshot()
            self.call_from_thread(self._crawl_finished, stats.to_dict(), snapshot)
        except Exception as error:
            self.call_from_thread(self._crawl_failed, str(error))

    def _crawl_progress(self, phase: str, info: dict[str, Any]) -> None:
        if phase != "fetch":
            return
        target = "教师简历" if info.get("target") == "teachers" else "需求单"
        page = info.get("page")
        message = f"抓取{target}…" + (f"第 {page} 页" if page else "")
        self.call_from_thread(self._set_status, message)

    def _crawl_finished(self, stats: dict[str, Any], snapshot: dict[str, Any]) -> None:
        self._busy = False
        self._apply_snapshot(snapshot)
        errors = stats.get("errors") or []
        message = (
            f"抓取完成：需求新增 {stats.get('new_jobs', 0)}、更新 {stats.get('updated_jobs', 0)}；"
            f"教师新增 {stats.get('new_teachers', 0)}、更新 {stats.get('updated_teachers', 0)}"
        )
        if errors:
            message += f"；错误 {len(errors)} 条"
        self.notify(message, timeout=8)
        self._set_status(message)

    def _crawl_failed(self, message: str) -> None:
        self._busy = False
        self.notify(f"抓取失败：{message}", severity="error", timeout=10)
        self._set_status(f"抓取失败：{message}")


def run_tui(config: dict[str, Any]) -> None:
    """启动终端界面。无 TTY 时给出提示并返回。"""
    forced = os.environ.get("ZJJJZX_TUI_FORCE") == "1"
    if not forced and not (sys.stdin.isatty() and sys.stdout.isatty()):
        print(
            "TUI 需要交互式终端。请在真实终端中运行 zjjjzx tui；"
            "自动化环境可设置 ZJJJZX_TUI_FORCE=1 强制尝试。",
            file=sys.stderr,
        )
        return
    ZjjjzxApp(config).run()
