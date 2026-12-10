"""抓取编排：需求单与教师简历。"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from .fetcher import Fetcher, build_url
from .models import Job, Teacher
from .parser import job_count, max_page, parse_jobs, parse_teachers
from .store import Store

PROGRESS = Callable[[str, dict[str, Any]], None]


@dataclass
class CrawlStats:
    fetched_jobs: int = 0
    new_jobs: int = 0
    updated_jobs: int = 0
    fetched_teachers: int = 0
    new_teachers: int = 0
    updated_teachers: int = 0
    deactivated: int = 0
    pages: int = 0
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "fetched_jobs": self.fetched_jobs,
            "new_jobs": self.new_jobs,
            "updated_jobs": self.updated_jobs,
            "fetched_teachers": self.fetched_teachers,
            "new_teachers": self.new_teachers,
            "updated_teachers": self.updated_teachers,
            "deactivated": self.deactivated,
            "pages": self.pages,
            "errors": self.errors,
        }


def make_fetcher(config: dict[str, Any]) -> Fetcher:
    source = config.get("source", {})
    return Fetcher(
        timeout=float(source.get("timeout_seconds", 20)),
        delay=float(source.get("delay_seconds", 0.8)),
        retries=int(source.get("retries", 2)),
    )


def crawl_jobs(
    config: dict[str, Any],
    store: Store,
    *,
    city: str | None = None,
    search: str = "",
    mode: str = "",
    tag: str = "",
    full: bool = False,
    fetcher: Fetcher | None = None,
    progress: PROGRESS | None = None,
) -> CrawlStats:
    source = config.get("source", {})
    base_url = source.get("base_url", "https://www.zjjjzx.com")
    fetcher = fetcher or make_fetcher(config)
    stats = CrawlStats()
    params: dict[str, Any] = {"search": search}
    selected_city = city if city is not None else source.get("city", "")
    if selected_city:
        params["city"] = selected_city
    if mode:
        params["mode"] = mode
    if tag == "fulltime":
        params["fulltime"] = 1
    elif tag == "institution":
        params["institution"] = 1
    elif tag == "non_zhejiang":
        params["non_zhejiang"] = 1
    url = build_url(base_url, source.get("job_path", "/"), **params)
    if progress:
        progress("fetch", {"target": "jobs", "url": url})
    document = fetcher.text(url)
    jobs: list[Job] = parse_jobs(document, url)
    stats.fetched_jobs = len(jobs)
    stats.pages = 1
    seen: list[str] = []
    for job in jobs:
        result = store.upsert_job(job)
        seen.append(job.ext_id)
        if result == "new":
            stats.new_jobs += 1
        elif result == "updated":
            stats.updated_jobs += 1
    if full and not (search or mode or tag or selected_city):
        stats.deactivated = store.deactivate_missing_jobs(seen)
    if progress:
        progress("done", {"target": "jobs", **stats.to_dict()})
    return stats


def crawl_teachers(
    config: dict[str, Any],
    store: Store,
    *,
    max_pages: int | None = None,
    fetcher: Fetcher | None = None,
    progress: PROGRESS | None = None,
) -> CrawlStats:
    source = config.get("source", {})
    base_url = source.get("base_url", "https://www.zjjjzx.com")
    teacher_path = source.get("teacher_path", "/teacher/")
    fetcher = fetcher or make_fetcher(config)
    stats = CrawlStats()
    limit = max_pages or source.get("teacher_max_pages") or 200
    seen: list[str] = []
    first = True
    for page in range(1, int(limit) + 1):
        url = build_url(base_url, teacher_path, page=page)
        if progress:
            progress("fetch", {"target": "teachers", "page": page, "url": url})
        document = fetcher.text(url)
        teachers: list[Teacher] = parse_teachers(document, url, page)
        if not teachers:
            break
        stats.pages = page
        stats.fetched_teachers += len(teachers)
        for teacher in teachers:
            result = store.upsert_teacher(teacher)
            seen.append(teacher.ext_id)
            if result == "new":
                stats.new_teachers += 1
            elif result == "updated":
                stats.updated_teachers += 1
        if first:
            total = max_page(document)
            if total:
                limit = min(total, int(limit))
            first = False
        if max_pages and page >= max_pages:
            break
    if max_pages is None:
        stats.deactivated = store.deactivate_missing_teachers(seen)
    if progress:
        progress("done", {"target": "teachers", **stats.to_dict()})
    return stats


def crawl_all(
    config: dict[str, Any],
    store: Store,
    *,
    teachers: bool = True,
    full: bool = False,
    progress: PROGRESS | None = None,
) -> CrawlStats:
    fetcher = make_fetcher(config)
    jobs = crawl_jobs(config, store, full=full, fetcher=fetcher, progress=progress)
    if not teachers:
        return jobs
    teacher_stats = crawl_teachers(config, store, fetcher=fetcher, progress=progress)
    jobs.fetched_teachers = teacher_stats.fetched_teachers
    jobs.new_teachers = teacher_stats.new_teachers
    jobs.updated_teachers = teacher_stats.updated_teachers
    jobs.pages += teacher_stats.pages
    jobs.errors.extend(teacher_stats.errors)
    return jobs


def preview_jobs(config: dict[str, Any], **kwargs: Any) -> list[Job]:
    """不落库的快速抓取，用于 web 搜索与调试。"""
    source = config.get("source", {})
    fetcher = make_fetcher(config)
    url = build_url(
        source.get("base_url", "https://www.zjjjzx.com"),
        source.get("job_path", "/"),
        **kwargs,
    )
    return parse_jobs(fetcher.text(url), url)


__all__ = [
    "CrawlStats",
    "crawl_jobs",
    "crawl_teachers",
    "crawl_all",
    "make_fetcher",
    "preview_jobs",
    "job_count",
]
