"""单文件 HTML 报告。"""

from __future__ import annotations

import html
from datetime import datetime
from pathlib import Path
from typing import Any

from .config import Profile, profile_scope
from .match import match_job
from .models import Job
from .store import Store

STYLE = """
:root{--ink:#17202a;--muted:#68717d;--line:#e1e6ed;--paper:#fff;--wash:#f4f7fb;--navy:#12365f;
--blue:#2276d2;--green:#14845d;--amber:#a96f12;--radius:10px}
*{box-sizing:border-box}body{margin:0;background:var(--wash);color:var(--ink);
font:15px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif}
header{padding:28px 24px 18px;background:#fff;border-bottom:1px solid var(--line)}
header h1{margin:0 0 6px;font-size:24px;color:var(--navy)}
header p{margin:0;color:var(--muted)}
main{max-width:1200px;margin:0 auto;padding:24px}
section{margin-bottom:32px}
h2{font-size:18px;margin:0 0 14px;display:flex;align-items:center;gap:8px}
h2::before{content:"";width:4px;height:18px;border-radius:2px;background:var(--blue)}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:14px}
.card{background:#fff;border:1px solid var(--line);border-radius:var(--radius);padding:16px}
.card h3{margin:0 0 8px;font-size:16px;display:flex;justify-content:space-between;gap:8px}
.price{color:var(--green);font-weight:700;white-space:nowrap}
.meta{color:var(--muted);font-size:13px;margin:3px 0}
.req{margin:10px 0 0;font-size:13px;color:#3c4959;white-space:pre-wrap}
.tags{margin-top:10px;display:flex;gap:6px;flex-wrap:wrap}
.tag{padding:1px 8px;border-radius:999px;font-size:12px;background:#eef4fb;color:var(--blue)}
.tag.green{background:#e9f7f1;color:var(--green)}.tag.amber{background:#fff6e7;color:var(--amber)}
.score{font-weight:800;color:var(--green)}
table{border-collapse:collapse;width:100%;background:#fff;border:1px solid var(--line);border-radius:var(--radius);overflow:hidden}
th,td{padding:9px 12px;border-bottom:1px solid var(--line);text-align:left;font-size:14px}
th{background:#eef3f8;color:var(--muted);font-weight:600}
tr:last-child td{border-bottom:none}
.teacher{display:flex;gap:12px}
.teacher img{width:56px;height:56px;border-radius:50%;object-fit:cover;background:#eef2f6}
.mono{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12px;color:var(--muted)}
footer{color:var(--muted);font-size:12px;padding:0 24px 32px;text-align:center}
@media (prefers-color-scheme:dark){:root{--ink:#e6edf5;--muted:#93a1b1;--line:#263241;--paper:#18212b;--wash:#10151b;
--navy:#cfe0f5;--blue:#6aa9e9;--green:#4cc79a;--amber:#e0a94f}
body,header,.card,table{background:var(--wash)}header,.card,th{background:var(--paper)}th{background:#1d2835}
.req{color:#c3cedb}.tag{background:#1d2b3a}.tag.green{background:#15302a}.tag.amber{background:#33291a}}
"""


def _esc(value: Any) -> str:
    return html.escape("" if value is None else str(value))


def _job_card(job: dict[str, Any], score: float | None = None) -> str:
    tags = []
    if job.get("is_pinned"):
        tags.append('<span class="tag amber">置顶</span>')
    if job.get("is_fulltime"):
        tags.append('<span class="tag">专职</span>')
    if job.get("is_institution"):
        tags.append('<span class="tag">机构</span>')
    if job.get("non_zhejiang"):
        tags.append('<span class="tag">入户</span>')
    score_html = f'<span class="score">{score:.0f}</span>' if score is not None else ""
    requirement = _esc(job.get("requirements") or job.get("student_situation") or "")[:220]
    return f"""
    <article class="card">
      <h3><span>{_esc(job.get('title') or job.get('grade'))}</span>
        <span>{score_html} <span class="price">{_esc(job.get('price_text'))}</span></span></h3>
      <div class="meta">{_esc(job.get('city'))} · {_esc(job.get('address'))}</div>
      <div class="meta">{_esc(job.get('teaching_mode'))} · {_esc(job.get('teaching_time'))}</div>
      <div class="meta">编号 {_esc(job.get('ext_id'))} · {_esc((job.get('publish_date') or '')[:10])}</div>
      {f'<p class="req">{requirement}</p>' if requirement else ''}
      <div class="tags">{''.join(tags)}</div>
    </article>"""


def _teacher_card(teacher: dict[str, Any], score: float | None = None) -> str:
    photo = teacher.get("photo_url") or ""
    photo_html = f'<img src="{_esc(photo)}" alt="" loading="lazy">' if photo else '<img alt="">'
    score_html = f'<span class="score">{score:.0f}</span>' if score is not None else ""
    return f"""
    <article class="card">
      <div class="teacher">{photo_html}
        <div>
          <h3><span>{_esc(teacher.get('name'))}</span><span>{score_html}</span></h3>
          <div class="meta">{_esc(teacher.get('education'))} · {_esc(teacher.get('school'))} · {_esc(teacher.get('major'))}</div>
          <div class="meta">科目：{_esc('、'.join(teacher.get('subjects') or []))}</div>
          <div class="meta">城市：{_esc('、'.join(teacher.get('cities') or []))}</div>
        </div>
      </div>
      <div class="tags"><span class="tag">编号 {_esc(teacher.get('ext_id'))}</span></div>
    </article>"""


def write_report(config: dict[str, Any], path: str | Path | None = None) -> Path:
    target = Path(path or config["storage"]["report"])
    target.parent.mkdir(parents=True, exist_ok=True)
    with Store(config["storage"]["database"]) as store:
        jobs = store.list_jobs(limit=500)
        teachers = store.list_teachers(limit=200)
        scope = profile_scope(config)
        matches = store.list_matches(scope, "teacher", limit=200)
        parent_matches = store.list_matches(scope, "parent", limit=100)
        stats = store.stats()

    profile = Profile.from_config(config)
    scores = {item["item_id"]: item["score"] for item in matches}
    if not scores:
        for job in jobs:
            model = Job(**{key: job.get(key) for key in Job.__dataclass_fields__ if key in job})
            result = match_job(model, profile)
            scores[job["ext_id"]] = result.score

    ranked = sorted(jobs, key=lambda job: -scores.get(job["ext_id"], 0))[:18]
    teacher_scores = {item["item_id"]: item["score"] for item in parent_matches}
    top_teachers = sorted(teachers, key=lambda item: -teacher_scores.get(item["ext_id"], 0))[:8]

    generated = datetime.now().strftime("%Y-%m-%d %H:%M")
    body = f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>浙江家教网工具 · 匹配报告</title><style>{STYLE}</style></head>
<body>
<header>
  <h1>浙江家教网工具 · 匹配报告</h1>
  <p>生成于 {generated} · 在架需求 {stats.get('jobs', 0)} 条 · 教师 {stats.get('teachers', 0)} 位</p>
</header>
<main>
  <section>
    <h2>高匹配需求</h2>
    <div class="grid">{''.join(_job_card(job, scores.get(job['ext_id'])) for job in ranked)}</div>
  </section>
  <section>
    <h2>城市分布</h2>
    <table><thead><tr><th>城市</th><th>数量</th></tr></thead><tbody>
    {''.join(f"<tr><td>{_esc(item['city'] or '未知')}</td><td>{item['count']}</td></tr>" for item in stats.get('cities', []))}
    </tbody></table>
  </section>
  <section>
    <h2>教师推荐</h2>
    <div class="grid">{''.join(_teacher_card(teacher, teacher_scores.get(teacher['ext_id'])) for teacher in top_teachers) or '<p>运行 zjjjzx match --role parent 生成。</p>'}</div>
  </section>
</main>
<footer>数据来自浙江家教信息网公开页面，仅供个人参考。配置 {_esc(config.get('_config_path', ''))}</footer>
</body></html>"""
    target.write_text(body, encoding="utf-8")
    return target
