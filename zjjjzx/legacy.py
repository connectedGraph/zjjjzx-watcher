"""导入旧版 zjjjzx-watcher 数据库的历史条目。"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from .models import (
    Job,
    clean_address,
    clean_text,
    content_hash,
    normalize_subjects,
    parse_city,
    parse_grade,
    parse_price,
    parse_site_datetime,
)
from .store import Store


def _to_job(payload: dict[str, Any]) -> Job | None:
    ext_id = clean_text(payload.get("external_id"))
    if not ext_id:
        return None
    price = parse_price(payload.get("price_text", ""))
    raw = clean_text(payload.get("raw_text", ""))
    city = parse_city(raw)
    grade = clean_text(payload.get("grade", ""))
    subject = clean_text(payload.get("subject", ""))
    job = Job(
        ext_id=ext_id,
        job_id=clean_text(payload.get("site_job_id")),
        title=clean_text(payload.get("title")),
        grade=grade,
        grade_rank=parse_grade(grade),
        subject=subject,
        subjects=normalize_subjects(subject),
        price_text=price.text,
        price_min=price.amount_min,
        price_max=price.amount_max,
        price_unit=price.unit,
        hours=price.hours,
        hourly_min=price.hourly_min,
        hourly_max=price.hourly_max,
        city=city,
        address=clean_address(payload.get("address")),
        teaching_mode=clean_text(payload.get("teaching_mode")),
        student_gender=clean_text(payload.get("gender")),
        teaching_time=clean_text(payload.get("teaching_time")),
        requirements=clean_text(payload.get("requirements")),
        publish_date=parse_site_datetime(payload.get("publish_date", "")),
        raw_text=raw,
        source_url="https://www.zjjjzx.com/",
    )
    job.content_hash = content_hash(
        job.title, job.grade, job.subject, job.price_text, job.city, job.address,
        job.teaching_mode, job.teaching_time, job.requirements, job.publish_date,
    )
    return job


def import_legacy(store: Store, path: str | Path, *, dry_run: bool = False) -> dict[str, int]:
    """读取旧库 listings 表，导入并保留首次发现时间。"""
    source = Path(path)
    if not source.is_file():
        raise FileNotFoundError(f"旧数据库不存在：{source}")
    connection = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    rows = connection.execute("SELECT external_id, payload, first_seen_at, last_seen_at FROM listings").fetchall()
    connection.close()

    stats = {"new": 0, "same": 0, "updated": 0, "skipped": 0}
    for row in rows:
        try:
            payload = json.loads(row["payload"])
        except (TypeError, json.JSONDecodeError):
            stats["skipped"] += 1
            continue
        job = _to_job(payload)
        if job is None:
            stats["skipped"] += 1
            continue
        if dry_run:
            stats["new"] += 1
            continue
        result = store.upsert_job(job)
        stats[result] = stats.get(result, 0) + 1
        first_seen = row["first_seen_at"] or ""
        if first_seen:
            store.connection.execute(
                "UPDATE jobs SET first_seen_at=? WHERE ext_id=? AND (first_seen_at='' OR first_seen_at>?)",
                (first_seen, job.ext_id, first_seen),
            )
        if result == "new":
            # 历史条目默认下线，等待下一次全量抓取确认
            store.connection.execute("UPDATE jobs SET is_active=0 WHERE ext_id=?", (job.ext_id,))
    store.connection.commit()
    return stats
