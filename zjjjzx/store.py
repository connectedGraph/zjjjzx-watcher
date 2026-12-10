"""SQLite 存储层。"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable
from dataclasses import fields
from pathlib import Path
from typing import Any

from .models import Job, Teacher, now_iso

JOB_COLUMNS = [
    "ext_id", "job_id", "title", "grade", "grade_rank", "subject", "subjects",
    "price_text", "price_min", "price_max", "price_unit", "hours", "hourly_min", "hourly_max",
    "city", "address", "teaching_mode", "student_gender", "teaching_time", "requirements",
    "student_situation", "service_fee", "publish_date", "is_pinned", "is_fulltime",
    "is_institution", "non_zhejiang", "raw_text", "source_url", "content_hash",
    "first_seen_at", "last_seen_at", "last_changed_at", "is_active",
]

TEACHER_COLUMNS = [
    "ext_id", "site_id", "name", "gender", "education", "school", "major", "subjects",
    "modes", "cities", "experience", "self_intro", "certificates", "photo_url",
    "is_pinned", "page", "raw_text", "source_url", "content_hash",
    "first_seen_at", "last_seen_at", "last_changed_at", "is_active",
]

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    ext_id TEXT PRIMARY KEY,
    job_id TEXT DEFAULT '', title TEXT DEFAULT '', grade TEXT DEFAULT '',
    grade_rank INTEGER, subject TEXT DEFAULT '', subjects TEXT DEFAULT '[]',
    price_text TEXT DEFAULT '', price_min REAL, price_max REAL,
    price_unit TEXT DEFAULT '', hours REAL, hourly_min REAL, hourly_max REAL,
    city TEXT DEFAULT '', address TEXT DEFAULT '', teaching_mode TEXT DEFAULT '',
    student_gender TEXT DEFAULT '', teaching_time TEXT DEFAULT '', requirements TEXT DEFAULT '',
    student_situation TEXT DEFAULT '', service_fee TEXT DEFAULT '', publish_date TEXT DEFAULT '',
    is_pinned INTEGER DEFAULT 0, is_fulltime INTEGER DEFAULT 0,
    is_institution INTEGER DEFAULT 0, non_zhejiang INTEGER DEFAULT 0,
    raw_text TEXT DEFAULT '', source_url TEXT DEFAULT '', content_hash TEXT DEFAULT '',
    first_seen_at TEXT DEFAULT '', last_seen_at TEXT DEFAULT '', last_changed_at TEXT DEFAULT '',
    is_active INTEGER DEFAULT 1
);
CREATE TABLE IF NOT EXISTS teachers (
    ext_id TEXT PRIMARY KEY, site_id TEXT DEFAULT '', name TEXT DEFAULT '',
    gender TEXT DEFAULT '', education TEXT DEFAULT '', school TEXT DEFAULT '', major TEXT DEFAULT '',
    subjects TEXT DEFAULT '[]', modes TEXT DEFAULT '[]', cities TEXT DEFAULT '[]',
    experience TEXT DEFAULT '', self_intro TEXT DEFAULT '', certificates TEXT DEFAULT '',
    photo_url TEXT DEFAULT '', is_pinned INTEGER DEFAULT 0, page INTEGER DEFAULT 0,
    raw_text TEXT DEFAULT '', source_url TEXT DEFAULT '', content_hash TEXT DEFAULT '',
    first_seen_at TEXT DEFAULT '', last_seen_at TEXT DEFAULT '', last_changed_at TEXT DEFAULT '',
    is_active INTEGER DEFAULT 1
);
CREATE TABLE IF NOT EXISTS matches (
    profile_scope TEXT NOT NULL,
    role TEXT NOT NULL,
    item_type TEXT NOT NULL,
    item_id TEXT NOT NULL,
    hard_pass INTEGER NOT NULL DEFAULT 1,
    reason TEXT DEFAULT '',
    score REAL DEFAULT 0,
    breakdown TEXT DEFAULT '{}',
    llm_pass INTEGER,
    llm_reason TEXT DEFAULT '',
    decision TEXT DEFAULT 'pending',
    updated_at TEXT DEFAULT '',
    PRIMARY KEY (profile_scope, role, item_type, item_id)
);
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL DEFAULT 'fetch',
    started_at TEXT NOT NULL,
    finished_at TEXT DEFAULT '',
    fetched INTEGER DEFAULT 0,
    new_count INTEGER DEFAULT 0,
    updated_count INTEGER DEFAULT 0,
    error TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS map_cache (
    address TEXT PRIMARY KEY,
    latitude REAL, longitude REAL, distance_meters REAL, updated_at TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS image_cache (
    url TEXT PRIMARY KEY,
    path TEXT NOT NULL,
    content_type TEXT DEFAULT '',
    size INTEGER DEFAULT 0,
    fetched_at TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_jobs_city ON jobs(city);
CREATE INDEX IF NOT EXISTS idx_jobs_active ON jobs(is_active, publish_date);
CREATE INDEX IF NOT EXISTS idx_matches_score ON matches(role, score DESC);
"""

LIST_FIELDS = {"subjects", "modes", "cities"}
BOOL_FIELDS = {
    "is_pinned", "is_fulltime", "is_institution", "non_zhejiang", "is_active",
}


class Store:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(self.path)
        self.connection.row_factory = sqlite3.Row
        self.connection.executescript(SCHEMA)
        self.connection.commit()

    # ---------- 基础 ----------
    def close(self) -> None:
        self.connection.close()

    def __enter__(self) -> Store:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    @staticmethod
    def _row_to_dict(row: sqlite3.Row, list_fields: set[str]) -> dict[str, Any]:
        data = dict(row)
        for key in list_fields:
            if key in data and isinstance(data[key], str):
                try:
                    data[key] = json.loads(data[key])
                except json.JSONDecodeError:
                    data[key] = []
        for key in BOOL_FIELDS:
            if key in data and data[key] is not None:
                data[key] = bool(data[key])
        return data

    @staticmethod
    def _serialize(model: Job | Teacher) -> dict[str, Any]:
        data = model.to_dict()
        for key in LIST_FIELDS:
            if key in data:
                data[key] = json.dumps(data[key], ensure_ascii=False)
        for key in BOOL_FIELDS:
            if key in data:
                data[key] = int(bool(data[key]))
        return data

    # ---------- 抓取批次 ----------
    def start_run(self, kind: str = "fetch") -> int:
        cursor = self.connection.execute(
            "INSERT INTO runs(kind, started_at) VALUES (?, ?)", (kind, now_iso())
        )
        self.connection.commit()
        return int(cursor.lastrowid)

    def finish_run(self, run_id: int, fetched: int, new: int, updated: int, error: str = "") -> None:
        self.connection.execute(
            "UPDATE runs SET finished_at=?, fetched=?, new_count=?, updated_count=?, error=? WHERE id=?",
            (now_iso(), fetched, new, updated, error, run_id),
        )
        self.connection.commit()

    # ---------- 需求单 ----------
    def upsert_job(self, job: Job) -> str:
        """写入需求单，返回 new / updated / same。"""
        now = now_iso()
        row = self.connection.execute(
            "SELECT content_hash, first_seen_at FROM jobs WHERE ext_id=?", (job.ext_id,)
        ).fetchone()
        job.last_seen_at = now
        if row is None:
            job.first_seen_at = now
            job.last_changed_at = now
            job.is_active = True
            self._insert("jobs", self._serialize(job), JOB_COLUMNS)
            self.connection.commit()
            return "new"
        job.first_seen_at = row["first_seen_at"]
        if row["content_hash"] != job.content_hash:
            job.last_changed_at = now
            self._update("jobs", self._serialize(job), JOB_COLUMNS, job.ext_id)
            self.connection.commit()
            return "updated"
        self.connection.execute(
            "UPDATE jobs SET last_seen_at=?, is_active=1 WHERE ext_id=?", (now, job.ext_id)
        )
        self.connection.commit()
        return "same"

    def deactivate_missing_jobs(self, seen_ids: Iterable[str]) -> int:
        seen = set(seen_ids)
        rows = self.connection.execute("SELECT ext_id FROM jobs WHERE is_active=1").fetchall()
        missing = [row["ext_id"] for row in rows if row["ext_id"] not in seen]
        if missing:
            self.connection.executemany(
                "UPDATE jobs SET is_active=0 WHERE ext_id=?", [(item,) for item in missing]
            )
            self.connection.commit()
        return len(missing)

    def get_job(self, ext_id: str) -> dict[str, Any] | None:
        row = self.connection.execute("SELECT * FROM jobs WHERE ext_id=?", (ext_id,)).fetchone()
        return self._row_to_dict(row, LIST_FIELDS) if row else None

    def list_jobs(
        self,
        *,
        city: str = "",
        subject: str = "",
        grade: int | None = None,
        min_hourly: float | None = None,
        mode: str = "",
        tag: str = "",
        search: str = "",
        include_inactive: bool = False,
        active_only: bool = True,
        limit: int = 500,
        offset: int = 0,
        order: str = "publish",
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if active_only:
            clauses.append("is_active=1")
        elif include_inactive:
            pass
        if city:
            clauses.append("city LIKE ?")
            params.append(f"%{city}%")
        if subject:
            clauses.append("subject LIKE ?")
            params.append(f"%{subject}%")
        if grade is not None:
            clauses.append("grade_rank=?")
            params.append(grade)
        if min_hourly is not None:
            clauses.append("COALESCE(hourly_max, hourly_min, 0) >= ?")
            params.append(min_hourly)
        if mode == "online":
            clauses.append("teaching_mode LIKE '%线上%'")
        elif mode == "offline":
            clauses.append("teaching_mode LIKE '%线下%'")
        tag_column = {
            "fulltime": "is_fulltime",
            "institution": "is_institution",
            "non_zhejiang": "non_zhejiang",
            "pinned": "is_pinned",
        }.get(tag)
        if tag_column:
            clauses.append(f"{tag_column}=1")
        if search:
            clauses.append("(title LIKE ? OR requirements LIKE ? OR address LIKE ? OR subject LIKE ? OR raw_text LIKE ?)")
            params.extend([f"%{search}%"] * 5)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        order_sql = {
            "publish": "publish_date DESC, is_pinned DESC",
            "price": "COALESCE(hourly_max, hourly_min, 0) DESC",
            "seen": "last_seen_at DESC",
        }.get(order, "publish_date DESC")
        rows = self.connection.execute(
            f"SELECT * FROM jobs {where} ORDER BY {order_sql} LIMIT ? OFFSET ?",
            (*params, limit, offset),
        ).fetchall()
        return [self._row_to_dict(row, LIST_FIELDS) for row in rows]

    # ---------- 教师 ----------
    def upsert_teacher(self, teacher: Teacher) -> str:
        now = now_iso()
        row = self.connection.execute(
            "SELECT content_hash, first_seen_at FROM teachers WHERE ext_id=?", (teacher.ext_id,)
        ).fetchone()
        teacher.last_seen_at = now
        if row is None:
            teacher.first_seen_at = now
            teacher.last_changed_at = now
            teacher.is_active = True
            self._insert("teachers", self._serialize(teacher), TEACHER_COLUMNS)
            self.connection.commit()
            return "new"
        teacher.first_seen_at = row["first_seen_at"]
        if row["content_hash"] != teacher.content_hash:
            teacher.last_changed_at = now
            self._update("teachers", self._serialize(teacher), TEACHER_COLUMNS, teacher.ext_id)
            self.connection.commit()
            return "updated"
        self.connection.execute(
            "UPDATE teachers SET last_seen_at=?, is_active=1 WHERE ext_id=?", (now, teacher.ext_id)
        )
        self.connection.commit()
        return "same"

    def deactivate_missing_teachers(self, seen_ids: Iterable[str]) -> int:
        seen = set(seen_ids)
        rows = self.connection.execute("SELECT ext_id FROM teachers WHERE is_active=1").fetchall()
        missing = [row["ext_id"] for row in rows if row["ext_id"] not in seen]
        if missing:
            self.connection.executemany(
                "UPDATE teachers SET is_active=0 WHERE ext_id=?", [(item,) for item in missing]
            )
            self.connection.commit()
        return len(missing)

    def get_teacher(self, ext_id: str) -> dict[str, Any] | None:
        row = self.connection.execute("SELECT * FROM teachers WHERE ext_id=?", (ext_id,)).fetchone()
        return self._row_to_dict(row, LIST_FIELDS) if row else None

    def list_teachers(
        self,
        *,
        city: str = "",
        subject: str = "",
        education: str = "",
        gender: str = "",
        mode: str = "",
        search: str = "",
        active_only: bool = True,
        limit: int = 500,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if active_only:
            clauses.append("is_active=1")
        if city:
            clauses.append("cities LIKE ?")
            params.append(f"%{city}%")
        if subject:
            clauses.append("subjects LIKE ?")
            params.append(f"%{subject}%")
        if education:
            clauses.append("education=?")
            params.append(education)
        if gender:
            clauses.append("gender=?")
            params.append(gender)
        if mode == "online":
            clauses.append("(modes LIKE '%线上%')")
        elif mode == "offline":
            clauses.append("(modes LIKE '%线下%')")
        if search:
            clauses.append(
                "(name LIKE ? OR school LIKE ? OR major LIKE ? OR experience LIKE ? OR self_intro LIKE ? OR raw_text LIKE ?)"
            )
            params.extend([f"%{search}%"] * 6)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self.connection.execute(
            f"SELECT * FROM teachers {where} ORDER BY is_pinned DESC, last_changed_at DESC LIMIT ? OFFSET ?",
            (*params, limit, offset),
        ).fetchall()
        return [self._row_to_dict(row, LIST_FIELDS) for row in rows]

    # ---------- 匹配结果 ----------
    def save_match(self, scope: str, role: str, item_type: str, item_id: str, values: dict[str, Any]) -> None:
        self.connection.execute(
            """INSERT INTO matches(profile_scope, role, item_type, item_id, hard_pass, reason, score,
                                   breakdown, llm_pass, llm_reason, decision, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(profile_scope, role, item_type, item_id) DO UPDATE SET
                 hard_pass=excluded.hard_pass, reason=excluded.reason, score=excluded.score,
                 breakdown=excluded.breakdown, llm_pass=excluded.llm_pass,
                 llm_reason=excluded.llm_reason, decision=excluded.decision, updated_at=excluded.updated_at""",
            (
                scope, role, item_type, item_id,
                int(bool(values.get("hard_pass", True))),
                values.get("reason", ""),
                float(values.get("score") or 0),
                json.dumps(values.get("breakdown", {}), ensure_ascii=False),
                None if values.get("llm_pass") is None else int(bool(values["llm_pass"])),
                values.get("llm_reason", ""),
                values.get("decision", "pending"),
                now_iso(),
            ),
        )
        self.connection.commit()

    def list_matches(
        self,
        scope: str,
        role: str,
        *,
        min_score: float = 0,
        only_passed: bool = True,
        limit: int = 500,
    ) -> list[dict[str, Any]]:
        clauses = ["profile_scope=?", "role=?"]
        params: list[Any] = [scope, role]
        if only_passed:
            clauses.append("hard_pass=1")
            clauses.append("COALESCE(llm_pass, 1)=1")
        if min_score:
            clauses.append("score>=?")
            params.append(min_score)
        rows = self.connection.execute(
            f"SELECT * FROM matches WHERE {' AND '.join(clauses)} ORDER BY score DESC LIMIT ?",
            (*params, limit),
        ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            try:
                item["breakdown"] = json.loads(item["breakdown"] or "{}")
            except json.JSONDecodeError:
                item["breakdown"] = {}
            result.append(item)
        return result

    def get_match(self, scope: str, role: str, item_type: str, item_id: str) -> dict[str, Any] | None:
        row = self.connection.execute(
            "SELECT * FROM matches WHERE profile_scope=? AND role=? AND item_type=? AND item_id=?",
            (scope, role, item_type, item_id),
        ).fetchone()
        if not row:
            return None
        item = dict(row)
        try:
            item["breakdown"] = json.loads(item["breakdown"] or "{}")
        except json.JSONDecodeError:
            item["breakdown"] = {}
        return item

    def set_decision(self, scope: str, role: str, item_id: str, decision: str) -> None:
        self.connection.execute(
            "UPDATE matches SET decision=?, updated_at=? WHERE profile_scope=? AND role=? AND item_id=?",
            (decision, now_iso(), scope, role, item_id),
        )
        self.connection.commit()

    # ---------- 地图与图片缓存 ----------
    def map_cache(self, address: str) -> dict[str, Any] | None:
        row = self.connection.execute("SELECT * FROM map_cache WHERE address=?", (address,)).fetchone()
        return dict(row) if row else None

    def save_map_cache(self, address: str, lat: float | None, lon: float | None, distance: float | None) -> None:
        self.connection.execute(
            """INSERT INTO map_cache(address, latitude, longitude, distance_meters, updated_at)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(address) DO UPDATE SET latitude=excluded.latitude, longitude=excluded.longitude,
                 distance_meters=excluded.distance_meters, updated_at=excluded.updated_at""",
            (address, lat, lon, distance, now_iso()),
        )
        self.connection.commit()

    def image_cache_get(self, url: str) -> dict[str, Any] | None:
        row = self.connection.execute("SELECT * FROM image_cache WHERE url=?", (url,)).fetchone()
        return dict(row) if row else None

    def image_cache_put(self, url: str, path: str, content_type: str, size: int) -> None:
        self.connection.execute(
            """INSERT INTO image_cache(url, path, content_type, size, fetched_at)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(url) DO UPDATE SET path=excluded.path, content_type=excluded.content_type,
                 size=excluded.size, fetched_at=excluded.fetched_at""",
            (url, path, content_type, size, now_iso()),
        )
        self.connection.commit()

    # ---------- 统计 ----------
    def stats(self) -> dict[str, Any]:
        def scalar(sql: str, *params: Any) -> Any:
            row = self.connection.execute(sql, params).fetchone()
            return row[0] if row else 0

        cities = [
            dict(row)
            for row in self.connection.execute(
                "SELECT city, COUNT(*) AS count FROM jobs WHERE is_active=1 GROUP BY city ORDER BY count DESC"
            )
        ]
        last_run = self.connection.execute(
            "SELECT * FROM runs ORDER BY id DESC LIMIT 1"
        ).fetchone()
        return {
            "jobs": scalar("SELECT COUNT(*) FROM jobs WHERE is_active=1"),
            "jobs_total": scalar("SELECT COUNT(*) FROM jobs"),
            "teachers": scalar("SELECT COUNT(*) FROM teachers WHERE is_active=1"),
            "teachers_total": scalar("SELECT COUNT(*) FROM teachers"),
            "matches": scalar(
                "SELECT COUNT(*) FROM matches WHERE hard_pass=1"
                " AND profile_scope NOT LIKE 'job:%' AND profile_scope NOT LIKE 'teacher:%'"
            ),
            "cities": cities,
            "last_run": dict(last_run) if last_run else None,
            "latest_publish": scalar("SELECT MAX(publish_date) FROM jobs WHERE is_active=1"),
        }

    # ---------- 内部 ----------
    def _insert(self, table: str, data: dict[str, Any], columns: list[str]) -> None:
        names = ",".join(columns)
        marks = ",".join("?" for _ in columns)
        self.connection.execute(
            f"INSERT INTO {table}({names}) VALUES ({marks})", [data.get(name) for name in columns]
        )

    def _update(self, table: str, data: dict[str, Any], columns: list[str], ext_id: str) -> None:
        assignments = ",".join(f"{name}=?" for name in columns if name != "ext_id")
        self.connection.execute(
            f"UPDATE {table} SET {assignments} WHERE ext_id=?",
            [data.get(name) for name in columns if name != "ext_id"] + [ext_id],
        )


def dataclass_field_names(model: type) -> set[str]:
    return {field.name for field in fields(model)}
