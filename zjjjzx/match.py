"""人岗匹配：规则预筛与透明评分。

匹配方向：
- teacher → job：教师档案筛需求单（默认）。
- parent → teacher：家长需求推荐教师。

评分全部可解释：每个维度给出 0-1 的归一化得分、权重与实际得分，
最终分数为各维度加权和（满分 100）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from .config import ParentProfile, Profile
from .models import Job, Teacher, grade_name, subject_keywords

DEFAULT_JOB_WEIGHTS = {
    "subject": 25,
    "grade": 20,
    "location": 20,
    "price": 15,
    "mode": 10,
    "freshness": 10,
}

DEFAULT_TEACHER_WEIGHTS = {
    "subject": 25,
    "location": 20,
    "education": 20,
    "school": 10,
    "experience": 15,
    "freshness": 10,
}

BROAD_SUBJECTS = {"全科", "陪读", "作业辅导", "理科"}

SCHOOL_TIERS = {
    1.0: (
        "浙江大学", "清华大学", "北京大学", "复旦大学", "上海交通大学", "南京大学",
        "中国科学技术大学", "哈尔滨工业大学", "西安交通大学", "武汉大学", "华中科技大学",
        "中山大学", "四川大学", "同济大学", "东南大学", "北京师范大学", "华东师范大学",
    ),
    0.8: (
        "浙江工业大学", "宁波大学", "浙江师范大学", "杭州电子科技大学", "浙江理工大学",
        "浙江工商大学", "中国美术学院", "温州医科大学", "浙江财经大学", "浙江农林大学",
        "杭州师范大学", "浙大城市学院", "宁波诺丁汉大学",
    ),
}


@dataclass
class MatchResult:
    hard_pass: bool = True
    reason: str = ""
    score: float = 0.0
    breakdown: dict[str, Any] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    llm_pass: bool | None = None
    llm_reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "hard_pass": self.hard_pass,
            "reason": self.reason,
            "score": self.score,
            "breakdown": self.breakdown,
            "notes": self.notes,
            "llm_pass": self.llm_pass,
            "llm_reason": self.llm_reason,
        }


def _job_subjects(job: Job) -> set[str]:
    subjects = set(job.subjects)
    if not subjects and job.subject:
        subjects.add(job.subject)
    return subjects


def subject_match(job_subjects: set[str], wanted: list[str]) -> tuple[float, str]:
    """返回科目匹配度与说明。"""
    if not wanted:
        return 1.0, "未限定科目"
    expanded: set[str] = set()
    for item in wanted:
        expanded.update(subject_keywords(item))
        expanded.add(item)
    overlap = job_subjects & expanded
    if overlap:
        return 1.0, f"科目命中：{'、'.join(sorted(overlap))}"
    if "全科" in job_subjects:
        return 0.85, "全科需求，可覆盖"
    if "全科" in expanded:
        return 0.9, "档案为全科，可覆盖该科目"
    if "科学" in job_subjects and expanded & {"物理", "化学", "生物"}:
        return 0.5, "科学含物理/化学，可部分覆盖"
    if "理科" in job_subjects and expanded & {"数学", "物理", "化学", "生物"}:
        return 0.7, "理科需求，可部分覆盖"
    if job_subjects & {"作业辅导", "陪读"} and expanded & {"作业辅导", "陪读", "全科"}:
        return 0.6, "作业辅导类需求，可部分覆盖"
    if not job_subjects:
        return 0.8, "需求未标注科目"
    return 0.0, "科目不匹配"


def grade_match(rank: int | None, grades: list[int]) -> tuple[float, str]:
    if not grades or rank is None:
        return 1.0, "年级未限定或未标注"
    if rank in grades:
        return 1.0, f"年级命中：{grade_name(rank)}"
    nearest = min(grades, key=lambda item: abs(item - rank))
    distance = abs(nearest - rank)
    if distance == 1:
        return 0.5, f"年级相邻：需求 {grade_name(rank)}，档案含 {grade_name(nearest)}"
    return max(0.0, 0.5 - 0.15 * (distance - 1)), f"年级偏离：需求 {grade_name(rank)}"


def mode_compatible(job_mode: str, modes: list[str]) -> bool:
    if not modes:
        return True
    if "均可" in job_mode:
        return True
    for mode in modes:
        if "均可" in mode:
            return True
        if mode and mode in job_mode:
            return True
    return False


def _price_of(job: Job) -> float | None:
    return job.hourly_max or job.hourly_min


def _freshness(publish: str, half_life_days: float = 10.0) -> tuple[float, str]:
    try:
        moment = datetime.fromisoformat(publish)
    except (TypeError, ValueError):
        return 0.5, "发布时间未知"
    now = datetime.now(moment.tzinfo) if moment.tzinfo else datetime.now()
    days = max(0.0, (now - moment).total_seconds() / 86400)
    score = max(0.0, 1.0 - days / (half_life_days * 2))
    return round(score, 3), f"发布 {days:.0f} 天"


def match_job(
    job: Job,
    profile: Profile,
    *,
    distance_meters: float | None = None,
    weights: dict[str, float] | None = None,
) -> MatchResult:
    """教师档案 → 需求单。"""
    weights = weights or DEFAULT_JOB_WEIGHTS
    notes: list[str] = []

    subject_score, subject_note = subject_match(_job_subjects(job), profile.subjects)
    grade_score, grade_note = grade_match(job.grade_rank, profile.grades)

    # 硬性条件
    if profile.subjects and subject_score <= 0:
        return MatchResult(False, f"科目不匹配：{job.subject or '未标注'}", notes=[subject_note])
    if profile.grades and job.grade_rank is not None:
        nearest = min(profile.grades, key=lambda item: abs(item - job.grade_rank))
        if abs(nearest - job.grade_rank) > 1:
            return MatchResult(False, f"年级不符：{grade_name(job.grade_rank)}", notes=[grade_note])
    if profile.cities and job.city and job.city not in profile.cities:
        return MatchResult(False, f"城市不符：{job.city}", notes=["城市不在意向范围"])
    if profile.cities and not job.city:
        notes.append("需求未标注城市")
    if profile.areas:
        if not any(area in job.address for area in profile.areas) and job.address:
            return MatchResult(False, f"区域不符：{job.address}", notes=["地址不在意向区域"])
    if not mode_compatible(job.teaching_mode, profile.modes):
        return MatchResult(False, f"授课方式不符：{job.teaching_mode}", notes=["线上/线下不匹配"])
    if job.is_fulltime and not profile.accept_fulltime:
        return MatchResult(False, "不接受专职单", notes=["专职单"])
    if job.is_institution and not profile.accept_institution:
        return MatchResult(False, "不接受机构单", notes=["机构单"])
    if job.non_zhejiang and not profile.accept_non_zhejiang:
        return MatchResult(False, "不接受高端入户单", notes=["高端入户"])
    for keyword in profile.exclude_keywords:
        haystack = f"{job.raw_text} {job.requirements} {job.student_situation} {job.teaching_time}"
        if keyword and keyword in haystack:
            return MatchResult(False, f"命中排除词：{keyword}", notes=[f"排除词 {keyword}"])
    special = profile.special_grade_rules.get(job.subject)
    if special and job.grade_rank in (special.get("exclude_grades") or []):
        return MatchResult(False, f"特殊年级限制：{job.subject} 不接 {grade_name(job.grade_rank)}")
    price = _price_of(job)
    if profile.min_hourly is not None and price is not None and price < profile.min_hourly:
        return MatchResult(False, f"课酬偏低：约 {price:g} 元/小时")
    if profile.max_distance_km is not None:
        if distance_meters is None:
            notes.append("距离未测算")
        elif distance_meters > profile.max_distance_km * 1000:
            return MatchResult(False, f"距离超出：{distance_meters / 1000:.1f} 公里")

    # 评分
    if job.city and profile.cities:
        location_score = 1.0
        location_note = f"城市命中：{job.city}"
    elif not profile.cities:
        location_score = 0.7
        location_note = job.city or "城市未标注"
    else:
        location_score, location_note = 0.3, f"城市未知/不符：{job.city or '未标注'}"
    if distance_meters is not None and profile.max_distance_km:
        ratio = max(0.0, 1.0 - distance_meters / (profile.max_distance_km * 1000))
        location_score = round((location_score + ratio) / 2, 3)
        location_note += f"，驾车 {distance_meters / 1000:.1f} 公里"

    if price is None:
        price_score, price_note = 0.6, "课酬需面议"
    elif profile.min_hourly:
        price_score = min(1.0, price / max(profile.min_hourly, 1))
        price_note = f"约 {price:g} 元/小时"
    else:
        price_score = min(1.0, price / 120.0)
        price_note = f"约 {price:g} 元/小时"

    mode_score = 1.0 if mode_compatible(job.teaching_mode, profile.modes) else 0.0
    freshness_score, freshness_note = _freshness(job.publish_date)

    components = {
        "subject": (subject_score, weights.get("subject", 25), subject_note),
        "grade": (grade_score, weights.get("grade", 20), grade_note),
        "location": (location_score, weights.get("location", 20), location_note),
        "price": (price_score, weights.get("price", 15), price_note),
        "mode": (mode_score, weights.get("mode", 10), f"授课方式：{job.teaching_mode or '未标注'}"),
        "freshness": (freshness_score, weights.get("freshness", 10), freshness_note),
    }
    total_weight = sum(weight for _, weight, _ in components.values()) or 1
    score = sum(value * weight for value, weight, _ in components.values()) / total_weight * 100
    breakdown = {
        key: {
            "value": round(value, 3),
            "weight": weight,
            "points": round(value * weight / total_weight * 100, 1),
            "note": note,
        }
        for key, (value, weight, note) in components.items()
    }
    notes.extend(note for _, _, note in components.values())
    return MatchResult(True, "通过规则预筛", round(score, 1), breakdown, notes)


def match_teacher(
    teacher: Teacher,
    parent: ParentProfile,
    *,
    weights: dict[str, float] | None = None,
) -> MatchResult:
    """家长需求 → 教师简历。"""
    weights = weights or DEFAULT_TEACHER_WEIGHTS
    notes: list[str] = []

    if parent.city and teacher.cities and parent.city not in teacher.cities:
        return MatchResult(False, f"意向城市不符：{'、'.join(teacher.cities)}")
    if parent.subjects:
        score, note = subject_match(set(teacher.subjects), parent.subjects)
        if score <= 0:
            return MatchResult(False, "可教科目不匹配")
    if parent.modes and teacher.modes:
        if not any(
            ("均可" in mode) or (mode in parent.modes) or any(pm in mode for pm in parent.modes)
            for mode in teacher.modes
        ):
            return MatchResult(False, f"授课方式不符：{'、'.join(teacher.modes)}")
    education_rank = {"": 0, "专科": 1, "大专": 1, "本科": 2, "硕士": 3, "研究生": 3, "博士": 4}
    if parent.min_education and teacher.education_rank < education_rank.get(parent.min_education, 0):
        return MatchResult(False, f"学历不满足：{teacher.education or '未标注'}")

    subject_score, subject_note = subject_match(set(teacher.subjects), parent.subjects)
    if not parent.subjects:
        subject_note = "未限定科目"
    if not parent.city:
        location_score, location_note = 0.7, "未限定城市"
    elif parent.city in teacher.cities:
        location_score, location_note = 1.0, f"意向城市命中：{parent.city}"
    elif not teacher.cities:
        location_score, location_note = 0.6, "教师未标注意向城市"
    else:
        location_score, location_note = 0.2, "城市不符"
    education_score = min(1.0, teacher.education_rank / 3.0)
    school_score, school_note = _school_score(teacher.school)
    experience_score, experience_note = _experience_score(teacher)
    freshness_score, freshness_note = _freshness(teacher.last_changed_at or teacher.last_seen_at)

    components = {
        "subject": (subject_score, weights.get("subject", 25), subject_note),
        "location": (location_score, weights.get("location", 20), location_note),
        "education": (education_score, weights.get("education", 20), f"学历：{teacher.education or '未标注'}"),
        "school": (school_score, weights.get("school", 10), school_note),
        "experience": (experience_score, weights.get("experience", 15), experience_note),
        "freshness": (freshness_score, weights.get("freshness", 10), freshness_note),
    }
    total_weight = sum(weight for _, weight, _ in components.values()) or 1
    score = sum(value * weight for value, weight, _ in components.values()) / total_weight * 100
    breakdown = {
        key: {
            "value": round(value, 3),
            "weight": weight,
            "points": round(value * weight / total_weight * 100, 1),
            "note": note,
        }
        for key, (value, weight, note) in components.items()
    }
    notes.extend(note for _, _, note in components.values())
    return MatchResult(True, "通过规则预筛", round(score, 1), breakdown, notes)


def _school_score(school: str) -> tuple[float, str]:
    if not school:
        return 0.4, "学校未标注"
    for tier, names in SCHOOL_TIERS.items():
        if any(name in school for name in names):
            return tier, f"院校：{school}"
    return 0.45, f"院校：{school}"


EXPERIENCE_KEYWORDS = (
    "提分", "中考", "高考", "竞赛", "一对一", "一对1", "机构", "家教经验",
    "年级排名", "进步", "逆袭", "重点高中", "保送", "清北", "985", "211",
)


def _experience_score(teacher: Teacher) -> tuple[float, str]:
    text = f"{teacher.experience} {teacher.self_intro} {teacher.certificates}"
    hits = [keyword for keyword in EXPERIENCE_KEYWORDS if keyword in text]
    base = min(1.0, len(hits) / 4)
    length_bonus = min(0.3, len(teacher.experience) / 600)
    score = min(1.0, base * 0.7 + length_bonus)
    note = f"经验关键词：{'、'.join(hits[:5])}" if hits else "经验描述较少"
    return round(score, 3), note
