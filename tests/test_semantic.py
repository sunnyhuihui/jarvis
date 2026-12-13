"""Vector search policy runs in the minimal install. An optional real-model check is opt-in."""

import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from jarvis import semantic


def note(uid="one", body="常用笔记", **meta):
    return {
        "id": uid,
        "title": "工具",
        "type": "knowledge",
        "status": "active",
        "path": f"03-knowledge/{uid}.md",
        "body": body,
    } | meta


class _Vector:
    def __init__(self, score):
        self.score = score

    def __matmul__(self, other):
        return self.score * other.score


class _FakeEncoder:
    def __init__(self, _):
        self.calls = []

    def encode(self, texts):
        self.calls.extend(texts)
        scores = {"问题": 1, "强相关": 1, "常用笔记": 0.96, "宽泛": 0.9}
        return [_Vector(next((v for key, v in scores.items() if key in text), 0.3)) for text in texts]


@pytest.fixture
def index(monkeypatch, tmp_path):
    monkeypatch.setattr(semantic, "_Encoder", _FakeEncoder)
    return semantic.SemanticIndex(tmp_path)


def test_empty_and_missing_models_do_not_fall_back_to_download(tmp_path):
    with pytest.raises(ValueError, match="模型"):
        semantic.SemanticIndex(tmp_path)
    (tmp_path / "model_optimized.onnx").write_bytes(b"invalid")
    (tmp_path / "tokenizer.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError):
        semantic.SemanticIndex(tmp_path)
    assert len(list(tmp_path.iterdir())) == 2


def test_visibility_limits_scores_and_source_integrity(index):
    hidden = [
        note("source", "隐藏", type="source"),
        note("index", "隐藏", type="index"),
        note("pending", "隐藏", status="needs-review"),
        note("archived", "隐藏", status="archived"),
        note("old", "隐藏", status="superseded"),
        note("empty", "  "),
    ]
    assert not index.search(hidden, "问题")
    assert not index.search([note()], " ")
    assert not index.search([note()], "问题", limit=0)
    general = note("general", "宽泛")
    assert index.search([general], "问题")
    data = [*hidden, note(), general, note("weak", "其他"), note("two", "强相关")]
    results = index.search(data, "问题")
    assert [n["id"] for n in results] == ["two", "one"]
    assert index.search(data, "问题", 1) == [
        {"id": "two", "path": "03-knowledge/two.md", "title": "工具", "score": 1, "excerpt": "强相关"}
    ]
    assert all("隐藏" not in text for text in index._encoder.calls)


def test_bounded_windows_include_end_and_return_one_verbatim_excerpt_per_note(index):
    body = "序" * 500_000 + "末尾强相关，保留  原文。"
    [hit] = index.search([note(body=body)], "问题")
    assert "强相关" in hit["excerpt"] and hit["excerpt"] in body
    assert len(hit["excerpt"]) <= 280
    assert len(index._encoder.calls) <= 25
    body = "强相关" + "中" * 2000 + "强相关"
    assert len(index.search([note(body=body)], "问题")) == 1


def test_cache_invalidates_by_version_and_excludes_removed_notes(index):
    n = note(sha256="a")
    with ThreadPoolExecutor(4) as pool:
        assert all(pool.map(lambda _: index.search([n], "问题"), range(8)))
    assert sum("常用笔记" in text for text in index._encoder.calls) == 1
    assert not index.search([dict(n, body="已修改", sha256="b")], "问题")
    assert not index.search([dict(n, status="archived")], "问题")
    assert not index._cache
    assert index.search([note()], "问题")
    assert not index.search([note(body="已修改")], "问题")


@pytest.mark.skipif(not os.environ.get("JARVIS_TEST_BGE"), reason="Optional offline BGE model")
def test_bge_on_fictional_demo(tmp_path):
    from jarvis.demo import seed
    from jarvis.store import Store

    store = Store(tmp_path / "fictional")
    seed(store)
    notes = store.all()
    index = semantic.SemanticIndex(Path(os.environ["JARVIS_TEST_BGE"]))
    for query, title in [
        ("怎么准备和客户聊使用体验", "用户访谈"),
        ("摄影作品如何筛选", "相册挑片"),
        ("怎么安排重复记忆", "复习节奏"),
        ("怎么判断回答的准确率", "模型评测"),
        ("用户误删之后怎么找回", "撤销操作"),
    ]:
        hits = index.search(notes, query, 3)
        assert title in [hit["title"] for hit in hits]
        for hit in hits:
            assert hit["excerpt"] in store.get(hit["id"])["body"]
    for query in ("月球有几个卫星", "如何养一只刺猬", "北京明天最低气温多少度", "用什么软件处理发票"):
        assert not index.search(notes, query)
