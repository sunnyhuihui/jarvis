"""Search, context and regression checks use the same explicitly scoped ranking."""

import pytest
from fastapi.testclient import TestClient

from jarvis import passages
from jarvis.api import create_app
from jarvis.engine import Engine
from jarvis.memory import context
from jarvis.recall import rank


@pytest.fixture
def e(tmp_path):
    return Engine(tmp_path)


def add(e, title, body, **kw):
    return e.store.create(title, body, {"scope": "campus", "sources": ["test"], **kw}, "03-knowledge")


def test_quote_locations_and_page_do_not_approximate(e):
    n = add(
        e,
        "手册",
        "## 第 1 页\n不可饮食。\n\n## 第 2 页\n### 归还时间\n📚还书机支持夜间归还。\n\n## 第 3 页\n离场路线。",
    )
    hit = context(e, "夜间归还", scope="campus")["items"][0]
    assert hit["excerpt"] == "📚还书机支持夜间归还。"
    assert hit["location"] == {
        "line": 6,
        "end_line": 6,
        "heading": "归还时间",
        "page": 2,
        "repeated": False,
    }
    assert not passages.locate(n["body"], "晚上归还")
    assert passages.locate("第一行\n第二行\n第一行\n第二行", "第一行\n第二行")["repeated"]


def test_only_verifiable_semantic_support_boosts_equally_strong_matches(e):
    a = add(e, "映像处理", "先配置虚拟环境。")
    b = add(e, "本机开发", "使用虚拟环境隔离项目。")
    exact = add(e, "虚拟环境", "检查目录。")

    class Model:
        def search(self, notes, query, limit):
            return [{"id": b["id"], "excerpt": b["body"]}, {"id": a["id"], "excerpt": "未经证实的片段"}]

    hits, _ = rank([b, a, exact], "虚拟环境", index=Model())
    assert [r["id"] for r in hits] == [exact["id"], b["id"], a["id"]]
    assert "语义" in "".join(hits[1]["reasons"]) and "语义" not in "".join(hits[2]["reasons"])


def test_manual_search_preserves_short_keywords_tags_and_source_boundaries(e):
    n = add(e, "校车", "A 线\n\n公交线路调整为南门方向。", tags=["通知"])
    other = add(e, "校历", "公交线路调整", scope="elsewhere", tags=["通知"])
    add(e, "说明", "公交线路调整", status="archived")
    source, _ = e.ingest("交通.txt", "公交线路调整为春季时刻表。".encode())
    results = passages.lookup(e, "线 #通知", scope="campus")
    assert [h["id"] for h in results["items"]] == [n["id"]]
    assert results["items"][0]["sha256"] == n["sha256"]
    assert {h["id"] for h in passages.lookup(e, "公交线路")["items"]} == {
        n["id"],
        source["id"],
        other["id"],
    }
    assert source["id"] not in {h["id"] for h in passages.lookup(e, "公交线路", ready=True)["items"]}
    assert not passages.lookup(e, "#通")["items"]
    assert not passages.lookup(e, "“南门方向” #不存在")["items"]


def test_benchmark_non_ready_targets_do_not_pollute_scores_or_cross_scope(e):
    n = add(e, "巴士", "摆渡车每晚九点收班。")
    other = add(e, "机密", "机密信息", scope="secret")
    muted = add(e, "已暂停", "不再召回。", memory_mode="muted")

    def sample(question, target):
        return {"scope": "campus", "query": question, "expected": target["id"]}

    samples = [
        sample("campus 摆渡车", n),
        sample("图书馆", n),
        sample("机密", other),
        sample("已暂停", muted),
    ]
    with TestClient(
        create_app(e.store.root, read_only=True), base_url="http://127.0.0.1", headers={"x-jarvis": "1"}
    ) as c:
        response = c.post("/api/recall/evaluate", json={"cases": samples})
        assert response.status_code == 200
        report = response.json()
        assert report["count"] == 2 and report["skipped"] == 2
        assert report["hit1"] == report["hit3"] == report["mrr"] == 0.5
        assert [case["rank"] for case in report["results"]] == [1, 0, None, None]
        assert "机密" not in response.text and other["id"] not in response.text
        assert (
            c.post("/api/passages", json={"query": "巴士", "scope": "campus"}).json()["items"][0]["id"]
            == n["id"]
        )
        for invalid in ([], samples * 6, [sample(" ", n)]):
            assert c.post("/api/recall/evaluate", json={"cases": invalid}).status_code == 422
