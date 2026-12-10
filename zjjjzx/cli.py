"""命令行入口。"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from . import __version__
from .config import (
    ParentProfile,
    Profile,
    load_config,
    profile_scope,
    secret,
    within_schedule,
)
from .crawler import crawl_all, crawl_jobs, crawl_teachers
from .images import cache_image, open_path, open_url, print_terminal
from .maps import BaiduMaps, distance_for_job, map_url, resolve_origin
from .match import match_job, match_teacher
from .store import Store

console = Console()
SITE = "https://www.zjjjzx.com"


# ---------------------------------------------------------------- 基础设施
def open_store(config: dict[str, Any]) -> Store:
    return Store(config["storage"]["database"])


def _tags(job: dict[str, Any]) -> str:
    tags = []
    if job.get("is_pinned"):
        tags.append("置顶")
    if job.get("is_fulltime"):
        tags.append("专职")
    if job.get("is_institution"):
        tags.append("机构")
    if job.get("non_zhejiang"):
        tags.append("入户")
    return "·".join(tags)


def _price(job: dict[str, Any]) -> str:
    if job.get("hourly_min"):
        low, high = job["hourly_min"], job.get("hourly_max") or job["hourly_min"]
        if low == high:
            return f"{low:g}/时"
        return f"{low:g}-{high:g}/时"
    return job.get("price_text", "")[:16]


def _date(value: str) -> str:
    return (value or "")[:10]


def _job_table(jobs: list[dict[str, Any]], *, show_score: dict[str, float] | None = None, title: str = "需求单") -> Table:
    table = Table(title=title, title_justify="left", header_style="bold cyan", show_lines=False)
    if show_score is not None:
        table.add_column("分数", justify="right", style="bold green", width=6)
    table.add_column("编号", style="dim", width=9)
    table.add_column("年级", width=8)
    table.add_column("科目", width=10)
    table.add_column("课酬", justify="right", width=11)
    table.add_column("城市/地址", width=26, overflow="fold")
    table.add_column("方式", width=5)
    table.add_column("发布", width=10, style="dim")
    table.add_column("标签", width=8, style="yellow")
    for job in jobs:
        row = []
        if show_score is not None:
            row.append(f"{show_score.get(job['ext_id'], 0):.0f}")
        row.extend(
            [
                job["ext_id"],
                job.get("grade") or "—",
                job.get("subject") or "—",
                _price(job),
                f"{job.get('city') or ''} {job.get('address') or ''}".strip(),
                job.get("teaching_mode") or "—",
                _date(job.get("publish_date", "")),
                _tags(job),
            ]
        )
        table.add_row(*row)
    return table


def _teacher_table(teachers: list[dict[str, Any]], *, show_score: dict[str, float] | None = None) -> Table:
    table = Table(title="教师简历", title_justify="left", header_style="bold cyan")
    if show_score is not None:
        table.add_column("分数", justify="right", style="bold green", width=6)
    table.add_column("编号", style="dim", width=8)
    table.add_column("姓名", width=7)
    table.add_column("学历", width=5)
    table.add_column("学校", width=16, overflow="fold")
    table.add_column("科目", width=14, overflow="fold")
    table.add_column("意向城市", width=12, overflow="fold")
    table.add_column("方式", width=10)
    table.add_column("照片", width=4, justify="center")
    for teacher in teachers:
        row = []
        if show_score is not None:
            row.append(f"{show_score.get(teacher['ext_id'], 0):.0f}")
        row.extend(
            [
                teacher["ext_id"],
                teacher.get("name") or "—",
                teacher.get("education") or "—",
                teacher.get("school") or "—",
                "、".join(teacher.get("subjects") or [])[:18] or "—",
                "、".join(teacher.get("cities") or [])[:14] or "—",
                "、".join(teacher.get("modes") or [])[:10] or "—",
                "✓" if teacher.get("photo_url") else "",
            ]
        )
        table.add_row(*row)
    return table


def _print_job(job: dict[str, Any]) -> None:
    body = Text()
    body.append(f"编号  {job['ext_id']}\n", style="bold")
    body.append(f"标题  {job.get('title', '')}\n")
    body.append(f"课酬  {job.get('price_text', '')}")
    if job.get("hourly_min"):
        low, high = job["hourly_min"], job.get("hourly_max") or job["hourly_min"]
        body.append(f"（约 {low:g}{'-' + str(high) if high != low else ''} 元/小时）")
    body.append("\n")
    body.append(f"城市  {job.get('city', '')} {job.get('address', '')}\n")
    body.append(f"方式  {job.get('teaching_mode', '')}   学生性别  {job.get('student_gender') or '未标注'}\n")
    body.append(f"时间  {job.get('teaching_time') or '未标注'}\n")
    if job.get("service_fee"):
        body.append(f"服务费  {job['service_fee']}\n")
    if job.get("requirements"):
        body.append(f"\n具体要求\n{job['requirements']}\n")
    if job.get("student_situation"):
        body.append(f"\n学生情况\n{job['student_situation']}\n")
    body.append(f"\n发布  {job.get('publish_date', '')}   标签  {_tags(job) or '无'}\n", style="dim")
    console.print(Panel(body, title=f"需求 {job['ext_id']}", border_style="cyan", expand=False))
    if job.get("address"):
        console.print(f"[dim]地图：[/dim]{map_url(job)}")
    console.print(f"[dim]站点：[/dim]{SITE}")


def _print_teacher(teacher: dict[str, Any]) -> None:
    body = Text()
    body.append(f"{teacher.get('name', '')}  ", style="bold")
    body.append(f"{teacher.get('education', '')} · {teacher.get('school', '')} · {teacher.get('major', '')}\n")
    body.append(f"性别  {teacher.get('gender') or '未标注'}\n")
    body.append(f"科目  {'、'.join(teacher.get('subjects') or []) or '未标注'}\n")
    body.append(f"方式  {'、'.join(teacher.get('modes') or []) or '未标注'}\n")
    body.append(f"城市  {'、'.join(teacher.get('cities') or []) or '未标注'}\n")
    if teacher.get("experience"):
        body.append(f"\n教学经验\n{teacher['experience']}\n")
    if teacher.get("self_intro"):
        body.append(f"\n自我介绍\n{teacher['self_intro']}\n")
    if teacher.get("certificates"):
        body.append(f"\n证书资质\n{teacher['certificates']}\n")
    console.print(Panel(body, title=f"教师 {teacher['ext_id']}", border_style="green", expand=False))
    if teacher.get("photo_url"):
        console.print(f"[dim]照片：[/dim]{teacher['photo_url']}")


def _fetch_progress(event: str, data: dict[str, Any]) -> None:
    if event == "fetch":
        target = "教师简历" if data.get("target") == "teachers" else "需求单"
        page = f" 第 {data['page']} 页" if data.get("page") else ""
        console.print(f"[dim]抓取{target}{page}…[/dim]")
    elif event == "done":
        if data.get("target") == "teachers":
            console.print(
                f"教师：抓取 {data.get('fetched_teachers', 0)}，新增 {data.get('new_teachers', 0)}，"
                f"更新 {data.get('updated_teachers', 0)}"
            )


# ---------------------------------------------------------------- 命令
def cmd_fetch(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    progress = None if args.json else _fetch_progress
    with open_store(config) as store:
        run_id = store.start_run("fetch")
        try:
            if args.jobs_only:
                stats = crawl_jobs(
                    config, store, city=args.city, search=args.search,
                    mode=args.mode, tag=args.tag, full=args.full, progress=progress,
                )
            elif args.teachers_only:
                stats = crawl_teachers(config, store, max_pages=args.pages, progress=progress)
            else:
                stats = crawl_all(config, store, full=args.full, progress=progress)
            store.finish_run(run_id, stats.fetched_jobs + stats.fetched_teachers, stats.new_jobs + stats.new_teachers, stats.updated_jobs + stats.updated_teachers)
        except Exception as error:
            store.finish_run(run_id, 0, 0, 0, str(error))
            raise
    if args.json:
        print(json.dumps(stats.to_dict(), ensure_ascii=False, indent=2))
        return 0
    table = Table(title="抓取完成", header_style="bold cyan")
    table.add_column("对象")
    table.add_column("抓取", justify="right")
    table.add_column("新增", justify="right", style="green")
    table.add_column("更新", justify="right", style="yellow")
    table.add_row("需求单", str(stats.fetched_jobs), str(stats.new_jobs), str(stats.updated_jobs))
    table.add_row("教师简历", str(stats.fetched_teachers), str(stats.new_teachers), str(stats.updated_teachers))
    if stats.deactivated:
        table.add_row("下线", "", "", str(stats.deactivated))
    console.print(table)
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    with open_store(config) as store:
        jobs = store.list_jobs(
            city=args.city, subject=args.subject, grade=args.grade,
            min_hourly=args.min_hourly, mode=args.mode, tag=args.tag,
            search=args.search, limit=args.limit, order=args.order,
        )
    if args.json:
        print(json.dumps(jobs, ensure_ascii=False, indent=2))
        return 0
    if not jobs:
        console.print("[yellow]没有符合条件的需求单，先运行 zjjjzx fetch[/yellow]")
        return 1
    console.print(_job_table(jobs, title=f"需求单（{len(jobs)} 条）"))
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    with open_store(config) as store:
        job = store.get_job(args.id)
    if not job:
        console.print(f"[red]未找到需求单 {args.id}[/red]")
        return 1
    if args.json:
        print(json.dumps(job, ensure_ascii=False, indent=2))
        return 0
    _print_job(job)
    if args.open:
        target = map_url(job) if args.map else SITE
        if not open_url(target):
            console.print("[yellow]未找到 xdg-open，无法自动打开[/yellow]")
    return 0


def cmd_open(args: argparse.Namespace) -> int:
    target = args.target
    if target.startswith(("http://", "https://")):
        if open_url(target):
            console.print(f"已打开 {target}")
            return 0
        console.print("[red]无法打开链接[/red]")
        return 1
    config = load_config(args.config)
    with open_store(config) as store:
        job = store.get_job(target)
        if job:
            url = SITE if args.site else (map_url(job) or SITE)
            if open_url(url):
                console.print(f"已打开 {url}")
                return 0
            console.print("[red]无法打开链接[/red]")
            return 1
        teacher = store.get_teacher(target)
        if teacher and teacher.get("photo_url"):
            if open_url(teacher["photo_url"]):
                console.print("已打开教师照片")
                return 0
    console.print(f"[red]未找到 {target}[/red]")
    return 1


def cmd_teachers(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    with open_store(config) as store:
        teachers = store.list_teachers(
            city=args.city, subject=args.subject, education=args.education,
            gender=args.gender, mode=args.mode, search=args.search, limit=args.limit,
        )
    if args.json:
        print(json.dumps(teachers, ensure_ascii=False, indent=2))
        return 0
    if not teachers:
        console.print("[yellow]没有符合条件的教师，先运行 zjjjzx fetch[/yellow]")
        return 1
    console.print(_teacher_table(teachers))
    return 0


def cmd_teacher(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    with open_store(config) as store:
        teacher = store.get_teacher(args.id)
        if not teacher:
            console.print(f"[red]未找到教师 {args.id}[/red]")
            return 1
        if args.json:
            print(json.dumps(teacher, ensure_ascii=False, indent=2))
            return 0
        _print_teacher(teacher)
        if args.photo or args.open:
            if not teacher.get("photo_url"):
                console.print("[yellow]该教师没有照片[/yellow]")
                return 0
            cached = cache_image(store, teacher["photo_url"], config["storage"]["images"])
            if args.open:
                open_path(cached["path"])
            else:
                print_terminal(cached["path"], width=args.width)
    return 0


def cmd_photo(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    with open_store(config) as store:
        teacher = store.get_teacher(args.id)
        if not teacher:
            console.print(f"[red]未找到教师 {args.id}[/red]")
            return 1
        url = teacher.get("photo_url")
        if not url:
            console.print("[yellow]该教师没有照片[/yellow]")
            return 1
        cached = cache_image(store, url, config["storage"]["images"])
    if args.open:
        if not open_path(cached["path"]):
            console.print("[red]无法打开图片[/red]")
            return 1
        console.print(f"已用系统看图工具打开：{cached['path']}")
        return 0
    print_terminal(cached["path"], width=args.width)
    return 0


def cmd_image(args: argparse.Namespace) -> int:
    """查看任意本地图片或远程图片。"""
    target = args.target
    if target.startswith(("http://", "https://")):
        config = load_config(args.config)
        with open_store(config) as store:
            try:
                cached = cache_image(store, target, config["storage"]["images"])
            except Exception as error:
                console.print(f"[red]下载失败：{error}[/red]")
                return 1
        path = cached["path"]
    else:
        path = str(Path(target).expanduser())
        if not Path(path).is_file():
            console.print(f"[red]文件不存在：{path}[/red]")
            return 1
    if args.open:
        if not open_path(path):
            console.print("[red]无法打开图片[/red]")
            return 1
        console.print(f"已打开：{path}")
        return 0
    print_terminal(path, width=args.width)
    return 0


def cmd_gallery(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    from .images import gallery_html

    items = []
    with open_store(config) as store:
        teachers = store.list_teachers(limit=args.limit)
        for teacher in teachers:
            if not teacher.get("photo_url"):
                continue
            try:
                cached = cache_image(store, teacher["photo_url"], config["storage"]["images"])
            except Exception:
                continue
            items.append(
                {
                    "name": teacher.get("name", ""),
                    "education": teacher.get("education", ""),
                    "school": teacher.get("school", ""),
                    "subjects": "、".join(teacher.get("subjects") or []),
                    "photo": cached["path"],
                }
            )
    if not items:
        console.print("[yellow]没有可展示的照片，先运行 zjjjzx fetch[/yellow]")
        return 1
    path = Path(config["storage"]["images"]) / "gallery.html"
    path.write_text(gallery_html(items, title=f"浙江家教网教师照片 · {len(items)} 位"), encoding="utf-8")
    console.print(f"画廊已生成：{path}")
    if args.open:
        open_path(path)
    return 0


def _recommend(config: dict[str, Any], args: argparse.Namespace) -> int:
    """定向推荐：为某条需求找教师，或为某位教师找需求。"""
    with open_store(config) as store:
        if args.job:
            job = store.get_job(args.job)
            if not job:
                console.print(f"[red]未找到需求单 {args.job}[/red]")
                return 1
            parent_config = config.get("parent", {})
            parent = ParentProfile(
                city=job.get("city", ""),
                subjects=job.get("subjects") or [],
                grade=job.get("grade_rank"),
                modes=[job.get("teaching_mode", "")] if job.get("teaching_mode") else [],
                min_education=parent_config.get("min_education", ""),
                conditions=job.get("requirements", ""),
            )
            scope = f"job:{job['ext_id']}"
            scored = []
            for teacher in store.list_teachers(limit=2000):
                result = match_teacher(_teacher_model(teacher), parent)
                store.save_match(scope, "parent", "teacher", teacher["ext_id"], result.to_dict())
                if result.hard_pass:
                    scored.append((result.score, teacher, result))
            if not args.json:
                _print_job(job)
                _render_matches(scored, teachers=True, limit=args.limit)
            payload = [
                {"id": item[1]["ext_id"], "score": item[2].score, "breakdown": item[2].breakdown}
                for item in sorted(scored, key=lambda item: -item[0])[: args.limit]
            ]
        else:
            teacher = store.get_teacher(args.teacher)
            if not teacher:
                console.print(f"[red]未找到教师 {args.teacher}[/red]")
                return 1
            profile = Profile(
                subjects=teacher.get("subjects") or [],
                cities=teacher.get("cities") or [],
                modes=teacher.get("modes") or [],
            )
            scope = f"teacher:{teacher['ext_id']}"
            scored = []
            for job in store.list_jobs(limit=2000):
                result = match_job(_job_model(job), profile)
                store.save_match(scope, "teacher", "job", job["ext_id"], result.to_dict())
                if result.hard_pass:
                    scored.append((result.score, job, result))
            if not args.json:
                _print_teacher(teacher)
                _render_matches(scored, teachers=False, limit=args.limit)
            payload = [
                {"id": item[1]["ext_id"], "score": item[2].score, "breakdown": item[2].breakdown}
                for item in sorted(scored, key=lambda item: -item[0])[: args.limit]
            ]
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def cmd_match(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    if args.job or args.teacher:
        return _recommend(config, args)
    scope = profile_scope(config)
    role = args.role
    scored: list[tuple[float, dict[str, Any], Any]] = []
    with open_store(config) as store:
        jobs = store.list_jobs(limit=2000)
        teachers = store.list_teachers(limit=2000)
        if role == "parent":
            parent = ParentProfile.from_config(config)
            for teacher in teachers:
                model = _teacher_model(teacher)
                result = match_teacher(model, parent)
                store.save_match(scope, role, "teacher", teacher["ext_id"], result.to_dict())
                if result.hard_pass:
                    scored.append((result.score, teacher, result))
            if not args.json:
                _render_matches(scored, teachers=True, limit=args.limit)
        else:
            profile = Profile.from_config(config)
            profile_text = json.dumps(profile.to_dict(), ensure_ascii=False)
            maps = BaiduMaps.from_config(config)
            origin = resolve_origin(config, maps)
            for job in jobs:
                model = _job_model(job)
                distance = distance_for_job(model, store, maps, origin) if profile.max_distance_km else None
                result = match_job(model, profile, distance_meters=distance)
                store.save_match(scope, role, "job", job["ext_id"], result.to_dict())
                if result.hard_pass:
                    scored.append((result.score, job, result))
            if args.llm and scored:
                from . import llm

                if llm.available(config):
                    picked = [item for item in scored if args.min_score <= item[0] <= args.llm_max]
                    tasks = [("job", _job_model(item[1]), profile.conditions or profile_text) for item in picked]
                    verdicts = llm.judge_many(config, tasks)
                    for _score, job, result in picked:
                        verdict = verdicts.get(f"job:{job['ext_id']}", {})
                        result.llm_pass = verdict.get("pass")
                        result.llm_reason = verdict.get("reason", "")
                        store.save_match(scope, role, "job", job["ext_id"], result.to_dict())
                    if not picked:
                        console.print("[dim]没有需要语义复核的条目[/dim]")
                else:
                    console.print("[yellow]LLM 未启用或缺少密钥，跳过语义复核[/yellow]")
            scored = [item for item in scored if item[2].llm_pass is not False]
            if not args.json:
                _render_matches(scored, teachers=False, limit=args.limit, min_score=args.min_score)
    if args.json:
        ranked = sorted(scored, key=lambda item: -item[0])[: args.limit]
        print(json.dumps(
            [
                {
                    "id": item[1]["ext_id"],
                    "score": item[2].score,
                    "breakdown": item[2].breakdown,
                }
                for item in ranked
            ],
            ensure_ascii=False,
            indent=2,
        ))
    return 0


def _render_matches(scored, *, teachers: bool, limit: int, min_score: float = 0) -> None:
    scored = [item for item in scored if item[0] >= min_score]
    scored.sort(key=lambda item: -item[0])
    if not scored:
        console.print("[yellow]没有通过规则预筛的条目，检查 profile 配置[/yellow]")
        return
    show = {item[1]["ext_id"]: item[0] for item in scored[:limit]}
    rows = [item[1] for item in scored[:limit]]
    if teachers:
        console.print(_teacher_table(rows, show_score=show))
    else:
        console.print(_job_table(rows, show_score=show, title=f"匹配结果（{len(scored)} 条）"))
    console.print("[dim]用 zjjjzx explain <编号> 查看评分构成[/dim]")


def cmd_explain(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    scope = profile_scope(config)
    with open_store(config) as store:
        match = store.get_match(scope, args.role, "job" if args.role == "teacher" else "teacher", args.id)
        job = store.get_job(args.id) if args.role == "teacher" else None
        teacher = store.get_teacher(args.id) if args.role == "parent" else None
        if match is None or (job is None and teacher is None):
            console.print("[yellow]没有该条目的匹配记录，先运行 zjjjzx match[/yellow]")
            return 1
        if job:
            _print_job(job)
        elif teacher:
            _print_teacher(teacher)
        _print_breakdown(match)
    return 0


def _print_breakdown(match: dict[str, Any]) -> None:
    table = Table(title=f"评分 {match['score']:.1f}", header_style="bold cyan")
    table.add_column("维度")
    table.add_column("取值", justify="right", width=8)
    table.add_column("权重", justify="right", width=6)
    table.add_column("得分", justify="right", width=8, style="green")
    table.add_column("说明")
    names = {
        "subject": "科目", "grade": "年级", "location": "地点", "price": "课酬",
        "mode": "方式", "freshness": "新鲜度", "education": "学历", "school": "院校",
        "experience": "经验",
    }
    for key, item in (match.get("breakdown") or {}).items():
        table.add_row(
            names.get(key, key),
            f"{item.get('value', 0):.2f}",
            f"{item.get('weight', 0):g}",
            f"{item.get('points', 0):.1f}",
            item.get("note", ""),
        )
    console.print(table)
    if match.get("llm_reason"):
        console.print(Panel(match["llm_reason"], title="语义研判", border_style="magenta", expand=False))


def _job_model(job: dict[str, Any]):
    from .models import Job

    return Job(**{key: job.get(key) for key in Job.__dataclass_fields__ if key in job})


def _teacher_model(teacher: dict[str, Any]):
    from .models import Teacher

    return Teacher(**{key: teacher.get(key) for key in Teacher.__dataclass_fields__ if key in teacher})


def cmd_rejected(args: argparse.Namespace) -> int:
    """列出未通过规则预筛的需求与原因。"""
    config = load_config(args.config)
    scope = profile_scope(config)
    with open_store(config) as store:
        matches = store.list_matches(scope, "teacher", only_passed=False, limit=2000)
        rows = []
        for match in matches:
            if match.get("hard_pass"):
                continue
            job = store.get_job(match["item_id"])
            if job is None:
                continue
            rows.append(
                {
                    "id": job["ext_id"],
                    "grade": job.get("grade", ""),
                    "subject": job.get("subject", ""),
                    "city": job.get("city", ""),
                    "reason": match.get("reason", ""),
                    "score": match.get("score", 0),
                }
            )
    rows.sort(key=lambda item: item["id"])
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return 0
    if not rows:
        console.print("[yellow]没有未通过的记录，先运行 zjjjzx match[/yellow]")
        return 1
    table = Table(title=f"未通过规则预筛（{len(rows)} 条）", header_style="bold cyan")
    table.add_column("编号", style="dim", width=10)
    table.add_column("年级", width=10)
    table.add_column("科目", width=12)
    table.add_column("城市", width=8)
    table.add_column("原因", overflow="fold")
    for row in rows[: args.limit]:
        table.add_row(row["id"], row["grade"] or "—", row["subject"] or "—", row["city"] or "—", row["reason"])
    console.print(table)
    return 0


def cmd_history(args: argparse.Namespace) -> int:
    """查看抓取批次。"""
    config = load_config(args.config)
    with open_store(config) as store:
        rows = [
            dict(row)
            for row in store.connection.execute(
                "SELECT * FROM runs ORDER BY id DESC LIMIT ?", (args.limit,)
            ).fetchall()
        ]
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return 0
    table = Table(title="抓取历史", header_style="bold cyan")
    for column, width in (("开始", 24), ("结束", 24), ("抓取", 8), ("新增", 8), ("更新", 8)):
        table.add_column(column, width=width if column in ("开始", "结束") else None, justify="right" if column not in ("开始", "结束") else "left")
    table.add_column("错误", overflow="fold")
    for row in rows:
        table.add_row(
            row.get("started_at", ""),
            row.get("finished_at", ""),
            str(row.get("fetched", 0)),
            str(row.get("new_count", 0)),
            str(row.get("updated_count", 0)),
            row.get("error", ""),
        )
    console.print(table)
    return 0


def cmd_stats(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    with open_store(config) as store:
        stats = store.stats()
    if args.json:
        print(json.dumps(stats, ensure_ascii=False, indent=2))
        return 0
    table = Table(title="数据统计", header_style="bold cyan")
    table.add_column("项目")
    table.add_column("数值", justify="right")
    for key, label in (
        ("jobs", "在架需求"),
        ("jobs_total", "需求总数"),
        ("teachers", "在架教师"),
        ("teachers_total", "教师总数"),
        ("matches", "匹配记录"),
        ("latest_publish", "最新发布"),
    ):
        table.add_row(label, str(stats.get(key, "")))
    console.print(table)
    if stats.get("cities"):
        console.print(
            "城市分布："
            + "  ".join(f"{item['city'] or '未知'} {item['count']}" for item in stats["cities"][:12])
        )
    last = stats.get("last_run")
    if last:
        console.print(
            f"[dim]最近抓取：{last.get('started_at', '')} 抓取 {last.get('fetched', 0)} "
            f"新增 {last.get('new_count', 0)}[/dim]"
        )
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    from .report import write_report

    path = write_report(config)
    console.print(f"报告已生成：{path}")
    if args.open:
        open_path(path)
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    from .web import run_server

    if getattr(args, "ui", None):
        os.environ["ZJJJZX_WEBUI"] = args.ui
    run_server(
        config,
        host=args.host or config["server"]["host"],
        port=args.port or config["server"]["port"],
        open_browser=args.open,
    )
    return 0


def cmd_tui(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    try:
        from .tui import run_tui
    except ImportError:
        console.print("[red]TUI 依赖未安装：pip install 'zjjjzx-tool[tui]'[/red]")
        return 1
    run_tui(config)
    return 0


def cmd_watch(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    interval = args.interval or config.get("schedule", {}).get("interval_minutes", 30)
    scope = profile_scope(config)
    notify_config = config.get("notify", {})
    notify_min = float(notify_config.get("min_score", 60))
    seen: set[str] = set()
    console.print(f"[dim]轮询间隔 {interval} 分钟，Ctrl-C 退出[/dim]")
    while True:
        if not args.ignore_schedule and not within_schedule(config):
            console.print("[dim]不在轮询时间窗口内，跳过本轮[/dim]")
        else:
            try:
                cmd_fetch(argparse.Namespace(config=args.config, jobs_only=False, teachers_only=False,
                                             city=None, search="", mode="", tag="", full=True,
                                             pages=None, json=False))
                cmd_match(argparse.Namespace(config=args.config, role="teacher", limit=20,
                                             min_score=0, llm=False, llm_max=0, json=False))
                if notify_config.get("desktop", True):
                    from .notify import notify_matches

                    with open_store(config) as store:
                        items = store.list_matches(scope, "teacher", min_score=notify_min, limit=50)
                    fresh = [item for item in items if item["item_id"] not in seen]
                    if seen and fresh:
                        notify_matches(fresh, min_score=notify_min)
                    seen.update(item["item_id"] for item in items)
            except Exception as error:
                console.print(f"[red]本轮失败：{error}[/red]")
        if args.once:
            return 0
        time.sleep(max(1, interval) * 60)


def cmd_import_legacy(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    from .legacy import import_legacy

    with open_store(config) as store:
        stats = import_legacy(store, args.path, dry_run=args.dry_run)
    if args.json:
        print(json.dumps(stats, ensure_ascii=False, indent=2))
        return 0
    console.print(
        f"导入完成：新增 {stats.get('new', 0)}，更新 {stats.get('updated', 0)}，"
        f"相同 {stats.get('same', 0)}，跳过 {stats.get('skipped', 0)}"
    )
    if args.dry_run:
        console.print("[dim]dry-run，未写入数据库[/dim]")
    return 0


def cmd_config(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    console.print(f"配置文件：[bold]{config['_config_path']}[/bold]")
    if args.show:
        safe = json.loads(json.dumps(config))
        for section, env in (("llm", "api_key_env"), ("maps", "api_key_env")):
            if section in safe and env in safe[section]:
                key = secret(config, section, "LLM_API_KEY" if section == "llm" else "BAIDU_MAP_AK")
                safe[section]["_key_set"] = bool(key)
        print(json.dumps(safe, ensure_ascii=False, indent=2))
    return 0


# ---------------------------------------------------------------- 入口
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="zjjjzx", description="浙江家教网工具：抓取、筛选与人岗匹配")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--config", help="配置文件路径")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("fetch", aliases=["run"], help="抓取需求单与教师简历")
    p.add_argument("--jobs-only", action="store_true", help="只抓需求单")
    p.add_argument("--teachers-only", action="store_true", help="只抓教师简历")
    p.add_argument("--full", action="store_true", help="全量刷新并标记已下线条目")
    p.add_argument("--city", help="按城市筛选（如 杭州市）")
    p.add_argument("--search", default="", help="站点搜索词")
    p.add_argument("--mode", choices=["online", "offline"], help="授课方式筛选")
    p.add_argument("--tag", choices=["fulltime", "institution", "non_zhejiang"], help="标签筛选")
    p.add_argument("--pages", type=int, help="教师页抓取上限")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_fetch)

    p = sub.add_parser("list", help="列出需求单")
    p.add_argument("--city")
    p.add_argument("--subject")
    p.add_argument("--grade", type=int)
    p.add_argument("--min-hourly", type=float, dest="min_hourly")
    p.add_argument("--mode", choices=["online", "offline"])
    p.add_argument("--tag", choices=["fulltime", "institution", "non_zhejiang", "pinned"])
    p.add_argument("--search", default="")
    p.add_argument("--limit", type=int, default=50)
    p.add_argument("--order", choices=["publish", "price", "seen"], default="publish")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("show", help="查看需求单详情")
    p.add_argument("id")
    p.add_argument("--open", action="store_true")
    p.add_argument("--map", action="store_true")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_show)

    p = sub.add_parser("open", help="在浏览器打开地图、站点或图片")
    p.add_argument("target")
    p.add_argument("--map", action="store_true", help="已废弃，默认即地图；保留兼容")
    p.add_argument("--site", action="store_true", help="打开站点首页而非地图")
    p.set_defaults(func=cmd_open)

    p = sub.add_parser("teachers", help="列出教师简历")
    p.add_argument("--city")
    p.add_argument("--subject")
    p.add_argument("--education")
    p.add_argument("--gender")
    p.add_argument("--mode", choices=["online", "offline"])
    p.add_argument("--search", default="")
    p.add_argument("--limit", type=int, default=50)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_teachers)

    p = sub.add_parser("teacher", help="查看教师详情")
    p.add_argument("id")
    p.add_argument("--photo", action="store_true", help="在终端显示照片")
    p.add_argument("--open", action="store_true", help="用系统看图工具打开照片")
    p.add_argument("--width", type=int, default=48)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_teacher)

    p = sub.add_parser("photo", help="终端查看教师照片")
    p.add_argument("id")
    p.add_argument("--width", type=int, default=48)
    p.add_argument("--open", action="store_true")
    p.set_defaults(func=cmd_photo)

    p = sub.add_parser("image", help="查看本地或远程图片")
    p.add_argument("target")
    p.add_argument("--width", type=int, default=48)
    p.add_argument("--open", action="store_true")
    p.set_defaults(func=cmd_image)

    p = sub.add_parser("gallery", help="生成教师照片画廊并在浏览器打开")
    p.add_argument("--limit", type=int, default=24)
    p.add_argument("--open", action="store_true")
    p.set_defaults(func=cmd_gallery)

    p = sub.add_parser("match", help="按个人档案做匹配")
    p.add_argument("--role", choices=["teacher", "parent"], default="teacher",
                   help="teacher=教师找需求，parent=家长找教师")
    p.add_argument("--job", help="为指定需求单推荐教师")
    p.add_argument("--teacher", help="为指定教师推荐需求单")
    p.add_argument("--min-score", type=float, default=0, dest="min_score")
    p.add_argument("--limit", type=int, default=20)
    p.add_argument("--llm", action="store_true", help="对临界条目做语义复核")
    p.add_argument("--llm-max", type=float, default=85, dest="llm_max")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_match)

    p = sub.add_parser("explain", help="查看匹配评分构成")
    p.add_argument("id")
    p.add_argument("--role", choices=["teacher", "parent"], default="teacher")
    p.set_defaults(func=cmd_explain)

    p = sub.add_parser("rejected", help="查看未通过预筛的需求")
    p.add_argument("--limit", type=int, default=50)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_rejected)

    p = sub.add_parser("history", help="查看抓取历史")
    p.add_argument("--limit", type=int, default=20)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_history)

    p = sub.add_parser("stats", help="数据统计")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_stats)

    p = sub.add_parser("report", help="生成 HTML 报告")
    p.add_argument("--open", action="store_true")
    p.set_defaults(func=cmd_report)

    p = sub.add_parser("serve", aliases=["web"], help="启动本地 Web 面板")
    p.add_argument("--host")
    p.add_argument("--port", type=int)
    p.add_argument("--ui", help="指定前端 HTML 路径，用于预览设计变体")
    p.add_argument("--open", action="store_true")
    p.set_defaults(func=cmd_serve)

    p = sub.add_parser("tui", help="启动终端界面")
    p.set_defaults(func=cmd_tui)

    p = sub.add_parser("watch", help="定时轮询抓取并匹配")
    p.add_argument("--interval", type=int, help="间隔分钟")
    p.add_argument("--once", action="store_true")
    p.add_argument("--ignore-schedule", action="store_true")
    p.set_defaults(func=cmd_watch)

    p = sub.add_parser("import-legacy", help="导入旧版 watcher.db 的历史需求")
    p.add_argument("path", help="旧数据库路径")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_import_legacy)

    p = sub.add_parser("config", help="查看配置")
    p.add_argument("--show", action="store_true")
    p.set_defaults(func=cmd_config)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except KeyboardInterrupt:
        console.print("\n[dim]已中断[/dim]")
        return 130
    except FileNotFoundError as error:
        console.print(f"[red]{error}[/red]")
        return 2
    except Exception as error:
        console.print(f"[red]错误：{error}[/red]")
        if os.environ.get("ZJJJZX_DEBUG"):
            raise
        return 1


if __name__ == "__main__":
    sys.exit(main())
