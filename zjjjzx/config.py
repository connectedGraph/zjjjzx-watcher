"""配置加载与个人档案。"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field
from datetime import datetime, time
from pathlib import Path
from typing import Any

CONFIG_NAME = "config.json"
ENV_NAME = ".env"

DEFAULT_CONFIG: dict[str, Any] = {
    "source": {
        "base_url": "https://www.zjjjzx.com",
        "job_path": "/",
        "teacher_path": "/teacher/",
        "city": "",
        "teacher_max_pages": None,
        "timeout_seconds": 20,
        "delay_seconds": 0.8,
        "max_pages": 1,
    },
    "profile": {
        "role": "teacher",
        "gender": "",
        "subjects": [],
        "grades": [],
        "cities": [],
        "areas": [],
        "modes": ["线下"],
        "min_hourly": None,
        "max_hourly": None,
        "max_distance_km": None,
        "origin": "",
        "accept_fulltime": True,
        "accept_institution": True,
        "accept_non_zhejiang": False,
        "exclude_keywords": [],
        "special_grade_rules": {},
        "conditions": "",
    },
    "parent": {
        "city": "",
        "subjects": [],
        "grade": None,
        "modes": ["线下"],
        "min_education": "",
        "preferred_schools": [],
        "conditions": "",
    },
    "matching": {
        "weights": {
            "subject": 25,
            "grade": 20,
            "location": 20,
            "price": 15,
            "mode": 10,
            "freshness": 10,
        },
        "min_score": 0,
        "llm": False,
    },
    "maps": {
        "provider": "baidu",
        "api_key_env": "BAIDU_MAP_AK",
        "city": "",
        "origin": "",
        "timeout_seconds": 10,
    },
    "llm": {
        "enabled": False,
        "base_url": "http://127.0.0.1:8787/v1",
        "model": "workbuddy/glm-5.3-flash",
        "api_key_env": "LLM_API_KEY",
        "timeout_seconds": 45,
        "concurrency": 4,
    },
    "schedule": {"start": "09:00", "end": "21:00", "interval_minutes": 30},
    "storage": {"database": "data/zjjjzx.db", "report": "data/report.html", "images": "data/images"},
    "server": {"host": "127.0.0.1", "port": 7710},
    "notify": {"desktop": True, "min_score": 60},
}


def find_file(filename: str) -> Path | None:
    candidates = [
        Path.cwd() / filename,
        Path(__file__).resolve().parent.parent / filename,
        Path.home() / ".config" / "zjjjzx-tool" / filename,
        Path.home() / ".config" / "zjjjzx" / filename,
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def load_dotenv(path: Path | str | None = None) -> Path | None:
    target = Path(path) if path else find_file(ENV_NAME)
    if not target or not target.is_file():
        return None
    for raw_line in target.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            os.environ.setdefault(key, value)
    return target


def _merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    result = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _merge(result[key], value)
        else:
            result[key] = value
    return result


def load_config(path: Path | str | None = None) -> dict[str, Any]:
    target = Path(path) if path else find_file(CONFIG_NAME)
    if target is None:
        raise FileNotFoundError(
            "未找到 config.json。请复制 config.example.json 为 config.json，或使用 --config 指定路径。"
        )
    user_config = json.loads(target.read_text(encoding="utf-8"))
    config = _merge(DEFAULT_CONFIG, user_config)
    base_dir = target.parent.resolve()
    config["_config_path"] = str(target.resolve())
    config["_base_dir"] = str(base_dir)
    config["_source"] = str(target)
    for key in ("database", "report", "images"):
        value = config.get("storage", {}).get(key)
        if value and not Path(value).is_absolute():
            config["storage"][key] = str((base_dir / value).resolve())
    load_dotenv(base_dir / ENV_NAME)
    return config


@dataclass
class Profile:
    role: str = "teacher"
    gender: str = ""
    subjects: list[str] = field(default_factory=list)
    grades: list[int] = field(default_factory=list)
    cities: list[str] = field(default_factory=list)
    areas: list[str] = field(default_factory=list)
    modes: list[str] = field(default_factory=lambda: ["线下"])
    min_hourly: float | None = None
    max_hourly: float | None = None
    max_distance_km: float | None = None
    origin: str = ""
    accept_fulltime: bool = True
    accept_institution: bool = True
    accept_non_zhejiang: bool = False
    exclude_keywords: list[str] = field(default_factory=list)
    special_grade_rules: dict[str, dict[str, list[int]]] = field(default_factory=dict)
    conditions: str = ""

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> Profile:
        raw = config.get("profile", {})
        grades: list[int] = []
        for item in raw.get("grades", []) or []:
            if isinstance(item, int):
                grades.append(item)
            elif isinstance(item, str) and item.isdigit():
                grades.append(int(item))
            elif isinstance(item, str) and "-" in item:
                low, _, high = item.partition("-")
                if low.isdigit() and high.isdigit():
                    grades.extend(range(int(low), int(high) + 1))
        return cls(
            role=raw.get("role", "teacher"),
            gender=raw.get("gender", ""),
            subjects=list(raw.get("subjects", []) or []),
            grades=sorted(set(grades)),
            cities=list(raw.get("cities", []) or []),
            areas=list(raw.get("areas", []) or []),
            modes=list(raw.get("modes", ["线下"]) or ["线下"]),
            min_hourly=raw.get("min_hourly"),
            max_hourly=raw.get("max_hourly"),
            max_distance_km=raw.get("max_distance_km"),
            origin=raw.get("origin", ""),
            accept_fulltime=bool(raw.get("accept_fulltime", True)),
            accept_institution=bool(raw.get("accept_institution", True)),
            accept_non_zhejiang=bool(raw.get("accept_non_zhejiang", False)),
            exclude_keywords=list(raw.get("exclude_keywords", []) or []),
            special_grade_rules=raw.get("special_grade_rules", {}) or {},
            conditions=raw.get("conditions", ""),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "role": self.role,
            "gender": self.gender,
            "subjects": self.subjects,
            "grades": self.grades,
            "cities": self.cities,
            "areas": self.areas,
            "modes": self.modes,
            "min_hourly": self.min_hourly,
            "max_hourly": self.max_hourly,
            "max_distance_km": self.max_distance_km,
            "origin": self.origin,
            "accept_fulltime": self.accept_fulltime,
            "accept_institution": self.accept_institution,
            "accept_non_zhejiang": self.accept_non_zhejiang,
            "exclude_keywords": self.exclude_keywords,
            "special_grade_rules": self.special_grade_rules,
            "conditions": self.conditions,
        }


@dataclass
class ParentProfile:
    city: str = ""
    subjects: list[str] = field(default_factory=list)
    grade: int | None = None
    modes: list[str] = field(default_factory=lambda: ["线下"])
    min_education: str = ""
    preferred_schools: list[str] = field(default_factory=list)
    conditions: str = ""

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> ParentProfile:
        raw = config.get("parent", {})
        grade = raw.get("grade")
        if isinstance(grade, str) and grade.isdigit():
            grade = int(grade)
        return cls(
            city=raw.get("city", ""),
            subjects=list(raw.get("subjects", []) or []),
            grade=grade if isinstance(grade, int) else None,
            modes=list(raw.get("modes", ["线下"]) or ["线下"]),
            min_education=raw.get("min_education", ""),
            preferred_schools=list(raw.get("preferred_schools", []) or []),
            conditions=raw.get("conditions", ""),
        )


def profile_scope(config: dict[str, Any]) -> str:
    material = json.dumps(
        {
            "profile": config.get("profile", {}),
            "parent": config.get("parent", {}),
            "matching": config.get("matching", {}),
            "maps": config.get("maps", {}),
            "schema": 2,
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()[:16]


def within_schedule(config: dict[str, Any]) -> bool:
    schedule = config.get("schedule", {})
    now = datetime.now().time()
    start = time.fromisoformat(schedule.get("start", "09:00"))
    end = time.fromisoformat(schedule.get("end", "21:00"))
    return start <= now <= end


def secret(config: dict[str, Any], section: str, default_env: str) -> str:
    config_section = config.get(section, {})
    env_name = config_section.get("api_key_env", default_env)
    return os.environ.get(env_name, "")
