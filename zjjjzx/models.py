"""数据结构与站点字段解析。"""

from __future__ import annotations

import hashlib
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime

# 年级名称到数值的映射。1-6 小学，7-9 初中，10-12 高中。
GRADE_WORDS = {
    "一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6,
    "七": 7, "八": 8, "九": 9, "十": 10,
}
GRADE_NAMES = {
    1: "小学一年级", 2: "小学二年级", 3: "小学三年级", 4: "小学四年级",
    5: "小学五年级", 6: "小学六年级", 7: "初一", 8: "初二", 9: "初三",
    10: "高一", 11: "高二", 12: "高三",
}

SUBJECT_ALIASES = {
    "数学": ("数学", "奥数", "数学思维"),
    "英语": ("英语", "英文", "口语"),
    "语文": ("语文", "作文", "阅读"),
    "物理": ("物理",),
    "化学": ("化学",),
    "生物": ("生物",),
    "科学": ("科学",),
    "历史": ("历史",),
    "地理": ("地理",),
    "政治": ("政治", "道德与法治"),
    "信息技术": ("信息技术", "信息", "编程", "Python", "C++"),
    "全科": ("全科",),
    "作业辅导": ("作业辅导", "辅导作业", "作业", "陪写作业"),
    "陪读": ("陪读", "陪伴", "托管"),
    "美术": ("美术", "画画", "绘画"),
    "书法": ("书法", "写字"),
    "音乐": ("音乐", "钢琴", "古筝", "小提琴", "乐器", "声乐"),
    "体育": ("体育", "篮球", "羽毛球", "游泳", "足球"),
}

# 高考/竞赛等场景的科目敏感性，用于说明而非硬过滤。
TAG_NAMES = {
    "is_fulltime": "专职单",
    "is_institution": "机构单",
    "non_zhejiang": "高端入户",
    "is_pinned": "置顶",
}

CITY_RE = re.compile(r"(杭州|宁波|温州|嘉兴|湖州|绍兴|金华|衢州|舟山|台州|丽水)市?")
GRADE_RE = re.compile(r"(?:(小学|初|高))?\s*([一二三四五六七八九十]|\d{1,2})\s*年级")
GRADE_SHORT_RE = re.compile(r"准?(初|高)([一二三])")
PRICE_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:-\s*(\d+(?:\.\d+)?))?\s*元")
HOURS_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:小时|h|H)")
TIMES_RE = re.compile(r"(\d+)\s*(?:次|节)")


def clean_text(value: str | None) -> str:
    """压缩空白并还原 HTML 实体。"""
    if not value:
        return ""
    return " ".join(str(value).replace("\xa0", " ").split())


def parse_grade(text: str) -> int | None:
    """从「5年级」「初一年级」「准高三」「小学三年级」等文本中解析年级序号。"""
    if not text:
        return None
    match = GRADE_RE.search(text)
    if match:
        stage, token = match.group(1), match.group(2)
        number = int(token) if token.isdigit() else GRADE_WORDS.get(token)
        if number is None:
            return None
        base = {"初": 6, "高": 9}.get(stage or "")
        rank = base + number if base else number
        return rank if 1 <= rank <= 12 else None
    short = GRADE_SHORT_RE.search(text)
    if short:
        stage, year = short.group(1), short.group(2)
        offset = "一二三".find(year)
        if offset >= 0:
            return (6 if stage == "初" else 9) + offset + 1
    for rank, name in GRADE_NAMES.items():
        if name in text:
            return rank
    if "小学" in text:
        return 3
    if "初中" in text:
        return 8
    if "高中" in text:
        return 11
    return None


def grade_name(rank: int | None) -> str:
    return GRADE_NAMES.get(rank or 0, "未标注")


def normalize_subjects(value: str | list[str]) -> list[str]:
    """把「数学，英语，语文」或科目列表归一为标准科目名。"""
    items = [value] if isinstance(value, str) else list(value or [])
    result: list[str] = []
    for item in items:
        for chunk in re.split(r"[,，、/;；+&\s]+", str(item)):
            chunk = chunk.strip()
            if not chunk or re.search(r"\d+\s*(个|名)?老师|老师\s*\d+", chunk):
                continue
            canonical = chunk
            for name, aliases in SUBJECT_ALIASES.items():
                if any(alias.lower() in chunk.lower() for alias in aliases):
                    canonical = name
                    break
            if canonical and canonical not in result:
                result.append(canonical)
    return result


def subject_keywords(subject: str) -> tuple[str, ...]:
    return SUBJECT_ALIASES.get(subject, (subject,))


def parse_city(*texts: str) -> str:
    for text in texts:
        match = CITY_RE.search(text or "")
        if match:
            return f"{match.group(1)}市"
    return ""


def clean_address(value: str) -> str:
    address = clean_text(value)
    address = address.lstrip("#").strip()
    for suffix in ("地图", "查看地图"):
        if address.endswith(suffix):
            address = address[: -len(suffix)].strip()
    return address


@dataclass(frozen=True)
class Price:
    text: str = ""
    amount_min: float | None = None
    amount_max: float | None = None
    unit: str = ""
    hours: float | None = None
    hourly_min: float | None = None
    hourly_max: float | None = None

    def to_dict(self) -> dict:
        return asdict(self)


def parse_price(text: str) -> Price:
    """解析「140元/次，2h」「100-120元/小时」「200元/节」等课酬文本。"""
    raw = clean_text(text)
    if any(marker in raw for marker in ("报价", "课费", "面议", "面谈")):
        return Price(text=raw)
    match = PRICE_RE.search(raw)
    if not match:
        return Price(text=raw)
    low = float(match.group(1))
    high = float(match.group(2)) if match.group(2) else low
    hours_match = HOURS_RE.search(raw)
    hours = float(hours_match.group(1)) if hours_match else None
    if hours is None:
        times = TIMES_RE.search(raw)
        if times and "次" in raw:
            hours = None
    if "小时" in raw or "/h" in raw.lower():
        unit = "小时"
        hourly_low, hourly_high = low, high
    elif "次" in raw:
        unit = "次"
        hourly_low = round(low / hours, 2) if hours else low
        hourly_high = round(high / hours, 2) if hours else high
    elif "节" in raw:
        unit = "节"
        hourly_low = round(low / (hours or 2), 2)
        hourly_high = round(high / (hours or 2), 2)
    elif "月" in raw:
        unit = "月"
        hourly_low = hourly_high = None
    else:
        unit = "次"
        hourly_low = hourly_high = None
    return Price(
        text=raw,
        amount_min=low,
        amount_max=high,
        unit=unit,
        hours=hours,
        hourly_min=hourly_low,
        hourly_max=hourly_high,
    )


@dataclass
class Job:
    ext_id: str
    job_id: str = ""
    title: str = ""
    grade: str = ""
    grade_rank: int | None = None
    subject: str = ""
    subjects: list[str] = field(default_factory=list)
    price_text: str = ""
    price_min: float | None = None
    price_max: float | None = None
    price_unit: str = ""
    hours: float | None = None
    hourly_min: float | None = None
    hourly_max: float | None = None
    city: str = ""
    address: str = ""
    teaching_mode: str = ""
    student_gender: str = ""
    teaching_time: str = ""
    requirements: str = ""
    student_situation: str = ""
    service_fee: str = ""
    publish_date: str = ""
    is_pinned: bool = False
    is_fulltime: bool = False
    is_institution: bool = False
    non_zhejiang: bool = False
    raw_text: str = ""
    source_url: str = ""
    first_seen_at: str = ""
    last_seen_at: str = ""
    last_changed_at: str = ""
    content_hash: str = ""
    is_active: bool = True

    @property
    def tags(self) -> list[str]:
        return [name for key, name in TAG_NAMES.items() if getattr(self, key)]

    @property
    def hourly_text(self) -> str:
        if self.hourly_min and self.hourly_max:
            if self.hourly_min == self.hourly_max:
                return f"约 {self.hourly_min:g} 元/小时"
            return f"约 {self.hourly_min:g}-{self.hourly_max:g} 元/小时"
        return ""

    def to_dict(self) -> dict:
        data = asdict(self)
        data["tags"] = self.tags
        data["hourly_text"] = self.hourly_text
        return data


@dataclass
class Teacher:
    ext_id: str
    site_id: str = ""
    name: str = ""
    gender: str = ""
    education: str = ""
    school: str = ""
    major: str = ""
    subjects: list[str] = field(default_factory=list)
    modes: list[str] = field(default_factory=list)
    cities: list[str] = field(default_factory=list)
    experience: str = ""
    self_intro: str = ""
    certificates: str = ""
    photo_url: str = ""
    is_pinned: bool = False
    page: int = 0
    raw_text: str = ""
    source_url: str = ""
    first_seen_at: str = ""
    last_seen_at: str = ""
    last_changed_at: str = ""
    content_hash: str = ""
    is_active: bool = True

    @property
    def education_rank(self) -> int:
        order = {"专科": 1, "大专": 1, "本科": 2, "硕士": 3, "研究生": 3, "博士": 4}
        return order.get(self.education, 0)

    def to_dict(self) -> dict:
        data = asdict(self)
        data["education_rank"] = self.education_rank
        return data


def content_hash(*values: object) -> str:
    material = "\x1f".join("" if value is None else str(value) for value in values)
    return hashlib.sha1(material.encode("utf-8")).hexdigest()[:16]


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def parse_site_datetime(value: str) -> str:
    """站点时间形如 2026-12-07 12:09:39，统一为 ISO 字符串。"""
    value = clean_text(value)
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%Y/%m/%d %H:%M:%S"):
        try:
            return datetime.strptime(value, fmt).astimezone().isoformat(timespec="seconds")
        except ValueError:
            continue
    return value
