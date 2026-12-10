#!/usr/bin/env python3
"""站点结构探测脚本：抓取首页与教师页，输出字段覆盖率与样本。

用法：
    python scripts/probe_site.py [--out data/probe] [--pages 1]
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from zjjjzx.fetcher import Fetcher
from zjjjzx.parser import job_count, max_page, parse_jobs, parse_teachers

BASE = "https://www.zjjjzx.com"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="data/probe")
    parser.add_argument("--pages", type=int, default=1, help="教师页抓取数量")
    args = parser.parse_args()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    fetcher = Fetcher(delay=1.0)

    home_url = f"{BASE}/"
    home = fetcher.text(home_url)
    (out / "index.html").write_text(home, encoding="utf-8")
    jobs = parse_jobs(home, home_url)
    print(f"需求单：{len(jobs)} 条（解析计数 {job_count(home)}）")
    print("  城市", dict(Counter(job.city for job in jobs)))
    print("  方式", dict(Counter(job.teaching_mode for job in jobs)))
    print("  无课酬", sum(1 for job in jobs if job.price_min is None))
    print("  无年级", sum(1 for job in jobs if job.grade_rank is None))
    print("  标签", dict(Counter(tag for job in jobs for tag in job.tags)))

    teachers = []
    total_pages = None
    for page in range(1, args.pages + 1):
        url = f"{BASE}/teacher/?page={page}"
        document = fetcher.text(url)
        (out / f"teacher-{page}.html").write_text(document, encoding="utf-8")
        if total_pages is None:
            total_pages = max_page(document)
            print(f"教师页：共 {total_pages} 页")
        batch = parse_teachers(document, url, page)
        teachers.extend(batch)
        print(f"  第 {page} 页 {len(batch)} 位")
        if not batch:
            break
    print(f"教师：{len(teachers)} 位")
    print("  学历", dict(Counter(teacher.education for teacher in teachers)))
    print("  有照片", sum(1 for teacher in teachers if teacher.photo_url and "default-avatar" not in teacher.photo_url))

    (out / "summary.json").write_text(
        json.dumps(
            {
                "jobs": [job.to_dict() for job in jobs[:3]],
                "teachers": [teacher.to_dict() for teacher in teachers[:3]],
                "job_count": len(jobs),
                "teacher_count": len(teachers),
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"样本已写入 {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
