"""页面解析：补课需求卡片与教师简历卡片。

站点结构（2026-12 新版）：
- 需求单：`div.job-card[data-*]`，城市位于 `.job-details` 的「城市：」标签内。
- 教师简历：`div.teacher-card`，字段以 `.info-label` / `.info-value` 成对出现。
- 教师列表分页：`/teacher/?page=N`，每页 10 条。
"""

from __future__ import annotations

import hashlib
import re
import urllib.parse

from bs4 import BeautifulSoup, Tag

from .models import (
    Job,
    Teacher,
    clean_address,
    clean_text,
    content_hash,
    normalize_subjects,
    parse_city,
    parse_grade,
    parse_price,
    parse_site_datetime,
)

JOB_CARD = "div.job-card"
TEACHER_CARD = "div.teacher-card"
DEFAULT_AVATAR_MARKERS = ("default-avatar", "img/default-avatar")


def _soup(document: str) -> BeautifulSoup:
    return BeautifulSoup(document, "lxml")


def _attr(node: Tag, name: str) -> str:
    return clean_text(node.get(name) or "")


def _flag(node: Tag, name: str) -> bool:
    return _attr(node, name) in ("1", "true", "True", "yes")


def parse_jobs(document: str, base_url: str) -> list[Job]:
    soup = _soup(document)
    jobs: list[Job] = []
    for card in soup.select(JOB_CARD):
        data = card.attrs
        ext_id = _attr(card, "data-job-number")
        if not ext_id:
            ext_id = "h-" + hashlib.sha1(card.get_text(" ", strip=True).encode()).hexdigest()[:12]
        title = clean_text(card.select_one(".job-title").get_text(" ") if card.select_one(".job-title") else "")
        price_text = _attr(card, "data-salary")
        if not price_text:
            price_node = card.select_one(".job-price")
            price_text = clean_text(price_node.get_text(" ")) if price_node else ""
        price = parse_price(price_text)
        city, address = _city_and_address(card, data)
        grade = _attr(card, "data-grade")
        subject = _attr(card, "data-subject")
        requirements = _attr(card, "data-requirements")
        situation = _attr(card, "data-student-situation")
        publish = parse_site_datetime(_attr(card, "data-publish-date"))
        raw = " ".join(
            clean_text(part)
            for part in (
                title,
                price_text,
                grade,
                subject,
                city,
                address,
                _attr(card, "data-teaching-mode"),
                _attr(card, "data-teaching-time"),
                requirements,
                situation,
                _attr(card, "data-service-fee"),
            )
            if part
        )
        job = Job(
            ext_id=ext_id,
            job_id=_attr(card, "data-job-id"),
            title=title,
            grade=grade,
            grade_rank=parse_grade(grade) or parse_grade(title),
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
            address=address,
            teaching_mode=_attr(card, "data-teaching-mode"),
            student_gender=_attr(card, "data-gender"),
            teaching_time=_attr(card, "data-teaching-time"),
            requirements=requirements,
            student_situation=situation,
            service_fee=_attr(card, "data-service-fee"),
            publish_date=publish,
            is_pinned=_flag(card, "data-is-pinned"),
            is_fulltime=_flag(card, "data-is-fulltime"),
            is_institution=_flag(card, "data-is-institution"),
            non_zhejiang=_flag(card, "data-non-zhejiang"),
            raw_text=raw,
            source_url=base_url_for_jobs(base_url),
        )
        job.content_hash = content_hash(
            job.title, job.grade, job.subject, job.price_text, job.city, job.address,
            job.teaching_mode, job.teaching_time, job.requirements,
            job.student_situation, job.service_fee, job.publish_date,
            job.is_pinned, job.is_fulltime, job.is_institution, job.non_zhejiang,
        )
        jobs.append(job)
    return jobs


def _city_and_address(card: Tag, attrs: dict) -> tuple[str, str]:
    city = ""
    address = clean_address(_attr(card, "data-address"))
    for detail in card.select(".job-details"):
        label = detail.select_one(".info-label")
        value = detail.select_one(".info-value")
        if not label or not value:
            continue
        label_text = clean_text(label.get_text(" "))
        if label_text.startswith("城市"):
            text = clean_text(value.get_text(" "))
            city = parse_city(text) or parse_city(value.get_text(" ").split("-")[0])
            if " - " in text:
                address = clean_address(text.split(" - ", 1)[1])
    if not city:
        city = parse_city(address, _attr(card, "data-address"))
    return city, address


def base_url_for_jobs(base_url: str) -> str:
    return urllib.parse.urljoin(base_url.rstrip("/") + "/", "")


def parse_teachers(document: str, base_url: str, page: int = 1) -> list[Teacher]:
    soup = _soup(document)
    teachers: list[Teacher] = []
    seen: dict[str, int] = {}
    for card in soup.select(TEACHER_CARD):
        teacher = _parse_teacher_card(card, base_url, page)
        if teacher.ext_id in seen:
            seen[teacher.ext_id] += 1
            teacher.ext_id = f"{teacher.ext_id}-{seen[teacher.ext_id]}"
        else:
            seen[teacher.ext_id] = 1
        teachers.append(teacher)
    return teachers


def _parse_teacher_card(card: Tag, base_url: str, page: int) -> Teacher:
    name_node = card.select_one(".teacher-name")
    name = clean_text(name_node.get_text(" ")) if name_node else ""
    education_tag = card.select_one(".education-tag")
    education = clean_text(education_tag.get_text(" ")) if education_tag else ""
    is_pinned = card.select_one(".pin-tag") is not None or "置顶" in card.get_text(" ")

    photo = card.select_one("img.teacher-photo")
    photo_url = ""
    site_id = ""
    if photo and photo.get("src"):
        photo_url = urllib.parse.urljoin(base_url.rstrip("/") + "/", photo["src"])
        if not any(marker in photo_url for marker in DEFAULT_AVATAR_MARKERS):
            match = re.search(r"teacher_(\d+)_", photo_url)
            if match:
                site_id = match.group(1)

    fields: dict[str, str] = {}
    for label in card.select(".info-label"):
        value = label.find_next_sibling("span", class_="info-value")
        if value is not None:
            fields[clean_text(label.get_text(" ")).rstrip("：:")] = clean_text(value.get_text(" "))

    subjects = normalize_subjects(fields.get("可教科目", ""))
    modes = [part for part in re.split(r"[，,、/ ]+", fields.get("授课方式", "")) if part]
    cities = [part for part in re.split(r"[,，、/ ]+", fields.get("意向城市", "")) if part]

    sections: dict[str, str] = {}
    for section in card.select(".teacher-section"):
        label = section.select_one(".teacher-section-label")
        if label:
            key = clean_text(label.get_text(" ")).rstrip("：:")
            text = clean_text(section.get_text(" ", strip=True).replace(clean_text(label.get_text(" ")), "", 1))
            if text:
                sections[key] = text

    experience = sections.get("教学经验", "")
    self_intro = sections.get("自我介绍", "")
    certificates = sections.get("证书资质", "")

    if site_id:
        ext_id = f"t{site_id}"
    else:
        ext_id = "t-" + hashlib.sha1(
            f"{name}|{education}|{fields.get('学校', '')}|{fields.get('专业', '')}|{photo_url}|{'，'.join(subjects)}".encode()
        ).hexdigest()[:12]

    raw = clean_text(card.get_text(" ", strip=True))
    source_url = re.sub(r"/teacher/?(?:\?.*)?$", "/", base_url)
    teacher = Teacher(
        ext_id=ext_id,
        site_id=site_id,
        name=name,
        gender=fields.get("性别", ""),
        education=education,
        school=fields.get("学校", ""),
        major=fields.get("专业", ""),
        subjects=subjects,
        modes=modes,
        cities=cities,
        experience=experience,
        self_intro=self_intro,
        certificates=certificates,
        photo_url=photo_url,
        is_pinned=is_pinned,
        page=page,
        raw_text=raw,
        source_url=source_url,
    )
    teacher.content_hash = content_hash(
        teacher.name, teacher.gender, teacher.education, teacher.school, teacher.major,
        "，".join(teacher.subjects), "，".join(teacher.modes), "，".join(teacher.cities),
        teacher.experience, teacher.self_intro, teacher.certificates, teacher.photo_url,
        teacher.is_pinned,
    )
    return teacher


def max_page(document: str) -> int:
    soup = _soup(document)
    pages = []
    for link in soup.select(".pagination a"):
        href = link.get("href") or ""
        match = re.search(r"page=(\d+)", href)
        if match:
            pages.append(int(match.group(1)))
        text = clean_text(link.get_text(" "))
        if text.isdigit():
            pages.append(int(text))
    return max(pages) if pages else 1


def job_count(document: str) -> int:
    return len(_soup(document).select(JOB_CARD))
