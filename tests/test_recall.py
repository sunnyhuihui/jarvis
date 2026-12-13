"""Project scopes and lifetimes are resolved before ranking these synthetic records."""

import pytest

from jarvis.recall import rank


def note(uid, title, body, kind="knowledge", **extra):
    return {"id": uid, "type": kind, "title": title, "body": body, "status": "active", **extra}


def test_question_finds_a_contiguous_passage_without_unrelated_pins():
    body = ("日志" * 350) + "Python 环境隔离使用 venv。\n保留   空格。" + "日志" * 400
    notes = [
        note("irrelevant", "环境监测", "本周持续降温", memory_mode="pinned"),
        note("relevant", "本机开发", body, "method"),
    ]
    hits, warning = rank(notes, "我之前如何做 Python 环境隔离？")
    assert not warning
    [hit] = hits
    assert hit["id"] == "relevant" and hit["match"] == "direct" and hit["reasons"]
    assert "Python 环境隔离" in hit["excerpt"] and hit["excerpt"] in body
    assert len(hit["excerpt"]) <= 260


def test_english_boundaries_aliases_and_exact_filtering():
    notes = [
        note("alias", "发布", "Stop the worker first.", aliases=["restart scheduler"], tags=["ops"]),
        note("body", "Operations", "How to restart scheduler safely.", tags=["ops"]),
        note("noise", "系统", "Restart the governance scheduler", tags=["ops"]),
        note("other", "无关标签", "Restart scheduler", tags=["DevOps"]),
    ]
    hits, _ = rank(notes, 'How do I "restart scheduler"? #OPS')
    assert [hit["id"] for hit in hits] == ["alias", "body"]
    assert len(rank(notes, "#ops")[0]) == 3
    assert rank(notes, "Go")[0] == []
    assert len(rank(notes, "How do we restart the scheduler?")[0]) == 4


@pytest.mark.parametrize("query", ["是什么呢？", "我", "发", "a", "?", "How do I?"])
def test_weak_questions_never_default_to_overview(query):
    notes = [note("publish", "发布", "我发布了第一版。", memory_mode="pinned")]
    assert rank(notes, query) == ([], "")


def test_project_brief_diversifies_and_keeps_pins_without_filling_with_duplicates():
    notes = [
        note("pin", "目标", "跟踪访谈进度", memory_mode="pinned"),
        note("dec", "选择", "每周访谈", "decision", modified="2026-02-10"),
        note("older", "选择", "每周访谈", "decision", modified="2026-01-01"),
        note("other", "场地", "每周五开放", "decision", modified="2026-01-03"),
        note("pref", "习惯", "书面邀请", "preference", evidence="user-stated"),
        note("method", "问题设计", "开放式提问", "method"),
    ]
    hits, _ = rank(notes, "", limit=4)
    assert hits[0]["match"] == "pinned" and hits[0]["id"] == "pin"
    assert {hit["id"] for hit in hits[1:]} == {"dec", "pref", "method"}
    assert all(hit["match"] == "overview" for hit in hits[1:])
    assert all(hit["reasons"] for hit in hits)
    assert rank(notes[::-1], "   ", limit=4)[0] == hits
    assert len(rank(notes, "", limit=20)[0]) == 5
    assert rank(notes, "", limit=0)[0] == []


def test_user_statement_and_explicit_pin_break_ties():
    notes = [
        note("later", "排期", "十月讨论", modified="2026-08-12"),
        note("confirmed", "排期", "十一月讨论", evidence="user-stated", modified="2026-07-12"),
        note("pin", "排期", "十二月讨论", memory_mode="pinned"),
    ]
    hits, _ = rank(notes, "排期")
    assert [h["id"] for h in hits] == ["pin", "confirmed", "later"]


def test_semantic_candidates_are_separate_checked_and_bounded():
    notes = [
        note("direct", "常用开发语言", "Python"),
        note("near", "工具", "日志" * 160, memory_mode="pinned"),
        note("wrong", "工具日志", "完整原文，未被修改。"),
    ]

    class Index:
        def search(self, notes, query, limit):
            return [
                {"id": "foreign", "excerpt": "outside"},
                {"id": "direct", "excerpt": "Python"},
                {"id": "wrong", "excerpt": "完整原文，已被修改。"},
                {"id": "near", "excerpt": "日志" * 140},
            ]

    hits, warning = rank(notes, "开发语言", index=Index())
    assert not warning
    assert [(h["id"], h["match"]) for h in hits] == [("direct", "direct"), ("near", "related")]
    assert 0 < len(hits[1]["excerpt"]) <= 260 and hits[1]["excerpt"] in notes[1]["body"]

    class Broken:
        def search(self, notes, query, limit):
            raise ValueError("private error")

    hits, warning = rank(notes, "开发语言", index=Broken())
    assert "语义" in warning and "private" not in warning
    assert [h["id"] for h in hits] == ["direct"]


def test_window_edges_do_not_create_partial_english_words():
    for body in ["正文" + " " * 256 + "governance", "正文" + " " * 194 + "Django" + "注释" * 50]:
        assert not rank([note("false", "结果", body)], "Go")[0]


def test_excerpt_prefers_the_quoted_phrase_over_scattered_words():
    body = "Restart the daily scheduler." + " . " * 150 + "Use Restart scheduler daily."
    [hit] = rank([note("true", "操作", body)], "“restart scheduler”")[0]
    assert "Restart scheduler" in hit["excerpt"]
    sparse = note("sparse", "程序", " " * 300 + "用 Python。", tags=["开发"])
    assert rank([sparse], "#开发")[0][0]["excerpt"] == "用 Python。"


@pytest.mark.parametrize(
    ("title", "body", "question"),
    [
        ("验收方法", "先运行静态检查，再跑浏览器验收。", "能帮我回忆一下之前我们是如何做浏览器验收的？"),
        ("发布检查", "打包之前需要执行一次回滚演练。", "帮我查一下之前的发布检查都要做些什么？"),
        ("灰度验证", "上线前先测试。", "能不能帮忙回顾一下之前灰度验证的做法和注意事项？"),
        (
            "数据库迁移",
            "周五冻结写入，周六完成迁移。",
            "我想知道之前讨论的数据库迁移计划最后决定什么时候开始？",
        ),
        ("环境隔离", "使用 Python venv。", "我记得之前解决过 Python 环境隔离的问题，当时用的什么办法？"),
    ],
)
def test_long_chinese_questions_allow_a_specific_phrase_but_not_generic_hits(title, body, question):
    notes = [
        note("topic", title, body),
        note("noise", "注意事项", "我记得之前考虑过其他问题，可能需要当时的操作步骤。"),
    ]
    assert [h["id"] for h in rank(notes, question)[0]] == ["topic"]
