"""Observations are not permanent personal traits."""

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from jarvis import growth, memory
from jarvis.api import create_app
from jarvis.engine import Engine

TODAY = date(2026, 11, 17)


@pytest.fixture
def e(tmp_path, monkeypatch):
    monkeypatch.setattr(memory, "_today", lambda: TODAY)
    return Engine(tmp_path)


def add(e, title, ago=0, **extra):
    body = extra.pop("body", title + "的记录。")
    stamp = (TODAY - timedelta(days=ago)).isoformat()
    return e.store.create(
        title,
        body,
        {
            "scope": "星空",
            "sources": ["demo"],
            "tags": ["外拍", "外拍"],
            "created": stamp,
            "evidence": "user-stated",
            **extra,
        },
        "03-knowledge",
    )


def test_beijing_windows_tags_dedup_and_scope(e):
    current = add(e, "观星", 6, type="decision")
    add(e, "晴天", created="2026-11-10T16:00:00Z")
    add(e, "夜景", created="2026-11-10T15:59:59Z")
    add(e, "露营", 13, tags=["出游", "出游"])
    add(e, "露营", 13, tags=["出游", "出游"])
    add(e, "购物", 14)
    other = add(e, "商务", scope="报告")
    before = [n["sha256"] for n in e.store.all()]
    report = growth.report(e, days=7, scope="星空")
    assert report["from"] == "2026-11-11" and report["previous_from"] == "2026-11-04"
    assert report["count"] == report["previous"] == 2
    assert report["active_days"] == 1
    assert len(report["series"]) == 7 and sum(report["series"]) == 2
    assert [(r["tag"], r["current"], r["previous"]) for r in report["topics"]] == [
        ("外拍", 2, 1),
        ("出游", 0, 1),
    ]
    assert report["decisions"] == [current["id"]]
    assert "商务" not in str(report) and other["id"] not in str(report)
    assert before == [n["sha256"] for n in e.store.all()]


def test_only_ready_not_derived_records_support_trends_and_patterns(e):
    rule = "先核对回答里的引用，再检查原文是否支持结论。"
    first = add(e, "周一", 2, type="method", body="甲的记录。" + rule)
    second = add(e, "周二", 1, body="乙的记录。" + rule)
    for i, fields in enumerate(
        [
            {"status": "needs-review"},
            {"status": "archived"},
            {"source_ref": "source-test"},
            {"review_after": TODAY.isoformat()},
            {"memory_mode": "muted"},
            {"as_of": "2026-12-01"},
            {"organize_key": "old"},
            {"digest_day": "2026-11-17"},
            {"evidence": "inferred"},
            {"type": "preference"},
            {"body": "password:never_serialize"},
        ]
    ):
        add(e, "不应进入趋势" + str(i), **fields)
    e.ingest("手册.txt", "文档资料。".encode())
    report = growth.report(e, days=30)
    assert report["count"] == 2 and report["previous"] == 0 and report["methods"] == [first["id"]]
    assert set(report["topics"][0]["ids"]) == {first["id"], second["id"]}
    assert report["practices"][0]["days"] == 2 and "never_serialize" not in str(report)
    assert {g["kind"] for g in report["gaps"]} == {"verify", "source"}


def test_project_followups_only_after_distinct_days_without_method(e):
    for i in range(3):
        add(e, "样本" + str(i))
    assert not growth.report(e)["gaps"]
    add(e, "前次", 1)
    assert growth.report(e)["gaps"][0]["kind"] == "method"
    add(e, "流程", 1, type="method")
    assert not growth.report(e)["gaps"]


def test_empty_and_invalid_ranges_and_http(e):
    assert growth.report(e)["count"] == 0
    with TestClient(
        create_app(e.store.root, read_only=True),
        base_url="http://127.0.0.1:7731",
        headers={"X-Jarvis": "1"},
    ) as c:
        assert c.get("/api/growth?days=90").status_code == 200
        assert c.get("/api/growth?days=36500000").status_code == 400
        assert c.get("/api/growth?scope=%20").status_code == 400
        assert not list(e.store.root.iterdir())
