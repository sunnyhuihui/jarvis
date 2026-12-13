from collections import Counter

import pytest

from jarvis.insights import classify, fingerprint, graph, issues, search


def note(id, title, body="", **meta):
    return dict(id=id, title=title, body=body, **meta)


@pytest.mark.parametrize(
    ("data", "category"),
    [
        ({"title": "周末跑步计划"}, "life"),
        ({"title": "迭代评审会议纪要", "body": "发布 Python SDK"}, "work"),
        ({"title": "SQL 查询优化", "body": "项目进展"}, "code"),
        ({"title": "几何学读书笔记"}, "learn"),
        ({"title": "Machine learning paper"}, "learn"),
        ({"title": "Dinner recipes"}, "life"),
        ({"title": "Stakeholder meeting"}, "work"),
        ({"title": "Next.js", "tags": ["TypeScript"]}, "code"),
        ({"title": "Unanswered questions"}, "inbox"),
        ({"title": "编程手册", "category": "life"}, "life"),
        ({"title": "工作报告", "category": "inbox"}, "inbox"),
        ({"title": "假设集", "type": "project"}, "work"),
        ({"title": "新建碎片", "body": "```js\nconsole.log(42)\n```"}, "code"),
    ],
)
def test_classify(data, category):
    assert classify(data) == category


def test_wiki_links_have_precedence_and_resolve_legacy_paths():
    notes = [
        note("a", "首页", "[[笔记/一.md#段落|阅读]] [[旧名]] [[三]] [[a]] [[三]]", tags=["主题"]),
        note("b", "其他标题", path="03-knowledge/笔记/一.md", tags=["主题"]),
        note("c", "二", aliases=["旧名"]),
        note("d", "三", "[[首页]]"),
    ]
    edges = graph(notes)
    assert {(e["source"], e["target"], e["kind"]) for e in edges} == {
        ("a", "b", "link"),
        ("a", "c", "link"),
        ("a", "d", "link"),
        ("d", "a", "link"),
    }
    assert len(edges) == 4
    assert all(0 < e["weight"] <= 1 and e["label"] for e in edges)


def test_ambiguous_targets_and_code_do_not_create_links():
    notes = [
        note("a", "首页", "[[重复]] `[[c]]` \\[[b]]\n~~~py\n[[c]]\n~~~"),
        note("b", "重复", path="foo/one.md", tags=["PDF"]),
        note("c", "重复", path="bar/two.md", tags=["PDF"]),
    ]
    assert not graph(notes)


def test_auto_links_are_sparse_and_deterministic():
    notes = [note(str(i), f"笔记 {i}", tags=["摄影"]) for i in range(100)]
    edges = graph(notes)
    assert edges == graph(notes[::-1])
    assert edges and all(e["kind"] == "tag" for e in edges)
    counts = Counter(e[key] for e in edges for key in ("source", "target"))
    assert max(counts.values()) <= 3
    assert len(counts) == len(notes)


def test_bilingual_search_prefers_titles_and_preserves_symbols():
    notes = [
        note("a", "迭代记录", "本次讨论 Python异步任务队列"),
        note("b", "Python 异步任务队列", tags=["并发"], aliases=["asyncio 案例"]),
        note("c", "C++ 运行时", "调度核心"),
        note("d", "Core", "并发"),
    ]
    assert search(notes, "PYTHON异步") == ["b", "a"]
    assert search(notes, "任务队列", 1) == ["b"]
    assert search(notes, "#并发") == ["b"]
    assert search(notes, "asyncio") == ["b"]
    assert search(notes, "C++") == ["c"]
    assert search(notes, "Python 核心") == []
    assert search(notes, "python", 0) == []
    assert search(notes, "调度核心") == ["c"]


def test_fingerprint_preserves_content():
    base = note("n", "题", "if ok:\r\n    value=100")
    assert fingerprint(base) == fingerprint(dict(base, body="if ok:\n    value=100"))
    for difference in ["    value=10", "value=100", "    value!=100", "    Value=100"]:
        assert fingerprint(base) != fingerprint(dict(base, body="if ok:\n" + difference))


def test_issues_are_scoped_temporal_and_filter_archives():
    first = note("old", "开发约定", "默认编辑器：Vim", modified="2020-01-01T02:00:00+08:00")
    later = note(
        "new", "工具选型", "默认编辑器 = Emacs", modified="2019-12-31T20:00:00Z", status="needs-review"
    )
    notes = [
        later,
        first,
        dict(later, id="extra", scope="elsewhere"),
        dict(first, id="archived", status="archived"),
        dict(first, id="raw", type="source"),
    ]
    [pair] = issues(notes)
    assert (pair["left"], pair["right"], pair["kind"]) == ("old", "new", "conflict")
    assert "默认编辑器" in pair["reason"]


def test_distinguish_unchanged_different_and_near_duplicate():
    a = note(
        "a",
        "网络笔记",
        "使用同一个连接池可以减少建立连接的开销，建议在应用启动阶段初始化，并在关闭时统一回收。",
    )
    b = dict(a, id="b")
    assert issues([a, b])[0]["kind"] == "duplicate"
    b["body"] += "请验证。"
    assert issues([a, b])[0]["kind"] == "conflict"
    b["title"] = "连接池管理"
    assert issues([a, b])[0]["kind"] == "similar"
    assert graph([a, b])[0]["kind"] == "similar"


def test_do_not_compare_examples_or_empty_notes():
    assert not issues(
        [
            note("a", "A", "```\n数据库版本：1.0\n```"),
            note("b", "B", "数据库版本：2.0"),
            note("c", "C"),
            note("d", "D"),
        ]
    )


def test_fact_correction_compared_with_prose():
    notes = [
        note("a", "编辑器", "VS Code", fact_key="编辑器"),
        note("b", "开发环境", "- 编辑器：Vim"),
    ]
    assert issues(notes)[0]["kind"] == "conflict"


def test_similar_suggestions_are_bounded_for_boilerplate():
    text = "所有配送单根据确认库存与核实位置的结果准备发货，并由物流服务商安排统一自提。"
    notes = [note(str(i), f"订单{i}", f"{i} {text}") for i in range(40)]
    assert len(issues(notes)) <= len(notes) - 1


@pytest.mark.parametrize("label", ["边界", "适用条件", "已知限制", "验证方式", "限制"])
def test_method_section_labels_are_not_single_value_facts(label):
    a = note("one", "离线验收", f"{label}：只适用于本地演练。", type="method")
    b = note("two", "更正验证", f"{label}：需要原始版本记录。", type="method")
    assert not issues([a, b])
    assert issues([dict(n, fact_key=label) for n in (a, b)])[0]["kind"] == "conflict"
