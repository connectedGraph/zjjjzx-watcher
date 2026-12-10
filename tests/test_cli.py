from __future__ import annotations

import json
from pathlib import Path

from zjjjzx.cli import main
from zjjjzx.parser import parse_jobs
from zjjjzx.store import Store

FIXTURES = Path(__file__).parent / "fixtures"


def make_config(tmp_path: Path) -> Path:
    config = {
        "source": {"base_url": "https://www.zjjjzx.com"},
        "profile": {
            "subjects": ["英语", "数学"],
            "grades": [1, 2, 3, 4, 5],
            "cities": ["宁波市"],
            "modes": ["线下"],
        },
        "parent": {"city": "宁波市", "subjects": ["英语"], "modes": ["线下"]},
        "storage": {
            "database": "data/test.db",
            "report": "data/report.html",
            "images": "data/images",
        },
        "maps": {"api_key_env": "ZJJJZX_NO_SUCH_KEY"},
        "llm": {"enabled": False},
    }
    path = tmp_path / "config.json"
    path.write_text(json.dumps(config), encoding="utf-8")
    database = tmp_path / "data" / "test.db"
    with Store(database) as store:
        document = (FIXTURES / "jobs.html").read_text(encoding="utf-8")
        for job in parse_jobs(document, "https://www.zjjjzx.com/"):
            store.upsert_job(job)
    return path


def test_list_json(tmp_path, capsys):
    config = make_config(tmp_path)
    assert main(["--config", str(config), "list", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert {item["ext_id"] for item in payload} == {"d8552", "d8536"}


def test_show_json(tmp_path, capsys):
    config = make_config(tmp_path)
    assert main(["--config", str(config), "show", "d8552", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["city"] == "宁波市"


def test_stats(tmp_path, capsys):
    config = make_config(tmp_path)
    assert main(["--config", str(config), "stats", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["jobs"] == 2


def test_match_json(tmp_path, capsys):
    config = make_config(tmp_path)
    assert main(["--config", str(config), "match", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload and payload[0]["score"] > 0
    assert "breakdown" in payload[0]


def test_report(tmp_path):
    config = make_config(tmp_path)
    assert main(["--config", str(config), "report"]) == 0
    report = tmp_path / "data" / "report.html"
    assert report.is_file()
    assert "浙江家教网工具" in report.read_text(encoding="utf-8")


def test_missing_config(tmp_path):
    assert main(["--config", str(tmp_path / "missing.json"), "list"]) == 2


def test_rejected_lists_failed_city(tmp_path, capsys):
    config = make_config(tmp_path)
    # 追加一条杭州市需求，当前档案只接受宁波市
    from zjjjzx.models import Job

    with Store(tmp_path / "data" / "test.db") as store:
        store.upsert_job(
            Job(
                ext_id="hz1",
                title="5年级 - 英语",
                grade="5年级",
                grade_rank=5,
                subject="英语",
                subjects=["英语"],
                city="杭州市",
                address="西湖区文三路",
                teaching_mode="线下",
                content_hash="hz1",
            )
        )
    assert main(["--config", str(config), "match", "--json"]) == 0
    capsys.readouterr()
    assert main(["--config", str(config), "rejected", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert any(item["id"] == "hz1" and "城市" in item["reason"] for item in payload)
