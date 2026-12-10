from __future__ import annotations

from zjjjzx.models import (
    clean_address,
    normalize_subjects,
    parse_city,
    parse_grade,
    parse_price,
    parse_site_datetime,
)


def test_parse_price_per_session():
    price = parse_price("140元/次，2h")
    assert price.amount_min == 140
    assert price.unit == "次"
    assert price.hours == 2
    assert price.hourly_min == 70


def test_parse_price_range_per_hour():
    price = parse_price("100-120元/小时")
    assert price.amount_min == 100
    assert price.amount_max == 120
    assert price.unit == "小时"
    assert price.hourly_min == 100
    assert price.hourly_max == 120


def test_parse_price_unknown():
    price = parse_price("老师报价")
    assert price.amount_min is None
    assert price.hourly_min is None
    commission = parse_price("课费的40%，10人班级大概500多一节课")
    assert commission.amount_min is None
    assert commission.hourly_min is None


def test_parse_grade_variants():
    assert parse_grade("5年级") == 5
    assert parse_grade("初一年级") == 7
    assert parse_grade("初三") == 9
    assert parse_grade("准高三") == 12
    assert parse_grade("高三（1对1）") == 12
    assert parse_grade("小学三年级") == 3
    assert parse_grade("2岁") is None
    assert parse_grade("小学初中") == 3


def test_parse_city_and_address():
    assert parse_city("宁波市 - #鄞州区东海花园地图") == "宁波市"
    assert clean_address("#鄞州区东海花园地图") == "鄞州区东海花园"
    assert clean_address("海曙区高桥大发海隽府") == "海曙区高桥大发海隽府"


def test_normalize_subjects():
    assert normalize_subjects("数学，英语，语文，生物") == ["数学", "英语", "语文", "生物"]
    assert normalize_subjects("数学+英语+语文") == ["数学", "英语", "语文"]
    assert normalize_subjects("全科辅导") == ["全科"]
    assert normalize_subjects("数学，英语，2个老师") == ["数学", "英语"]
    assert normalize_subjects("艺术-美术类") == ["美术"]


def test_parse_site_datetime():
    assert parse_site_datetime("2026-12-07 12:09:39").startswith("2026-12-07T12:09:39")
    assert parse_site_datetime("") == ""
