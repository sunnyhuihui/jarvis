from copy import deepcopy

import pytest

from jarvis.practices import practices

RULE = "先核对回答里的引用，再检查原文是否支持结论。"


def note(uid, day, quote=RULE, **meta):
    return {
        "id": uid,
        "body": f"{uid} 的记录。{quote}",
        "scope": "library",
        "type": "method",
        "status": "active",
        "created": f"2026-10-{day:02}",
        "evidence": "user-stated",
        **meta,
    }


def test_exact_quotes_from_distinct_days_in_one_scope():
    a = note("alpha", 1, body=f"- {RULE}\n{RULE}")
    b = note("beta", 1, "我会" + RULE, as_of="2026-10-03", evidence="user-reviewed")
    notes = [b, a, note("gamma", 5, scope="elsewhere")]
    original = deepcopy(notes)
    [item] = practices(notes)
    assert item == {
        "scope": "library",
        "text": RULE,
        "count": 2,
        "days": 2,
        "examples": [
            {"id": "beta", "date": "2026-10-03", "quote": "我会" + RULE},
            {"id": "alpha", "date": "2026-10-01", "quote": RULE},
        ],
    }
    assert notes == original
    assert practices(reversed(notes)) == [item]


@pytest.mark.parametrize(
    "replacement",
    [
        {"scope": "outside"},
        {"as_of": "invalid"},
        {"created": "2026-09-30T18:00:00Z", "modified": "2026-12-10"},
        {"status": "needs-review"},
        {"status": "archived"},
        {"type": "source"},
        {"type": "todo"},
        {"source_ref": "source-11"},
        {"evidence": "inferred"},
        {"evidence": "memory-derived"},
        {"evidence": "document-snapshot"},
        {"memory_mode": "muted"},
        {"body": "alpha 的记录。 " + RULE + "\n"},
        {"body": "先检查原文是否支持结论，再核对回答里的引用。"},
    ],
)
def test_reject_non_independent_or_unconfirmed_evidence(replacement):
    assert not practices([note("alpha", 1), note("beta", 2, **replacement)])


@pytest.mark.parametrize(
    "quote",
    [
        "## " + RULE,
        "> " + RULE,
        "    " + RULE,
        "\t" + RULE,
        "```txt\n" + RULE + "\n```",
        "`" + RULE + "`",
        "请在此填写验收步骤和验证记录。",
        "先确认，再检查。",
        "这是今天的工作笔记记录。",
        "按照要求完成以下检查。",
        "检查报告已在验收会结束后归档。",
        "This is the current test report.",
        "如果明天开会，先记录今天的工作进展。",
        "先检查设备，再进行记录吗？",
        "本次只是部分同事参加了活动。",
        "TODO: Check the latest release notes before merging.",
    ],
)
def test_reject_non_actions_and_markdown_examples(quote):
    assert not practices([note(str(d), d, body=f"记录{d}。\n{quote}") for d in (1, 2)])


@pytest.mark.parametrize(
    ("action", "negative"),
    [
        ("发布前先验证安装包签名。", "发布前不再先验证安装包签名。"),
        ("Check the release notes before merging.", "Do not check the release notes before merging."),
        ("合并之前先启用自动回归测试。", "合并之前先禁用自动回归测试。"),
    ],
)
def test_negative_statement_suppresses_only_its_own_scope(action, negative):
    notes = [note("one", 1, action), note("two", 2, action)]
    assert len(practices(notes + [note("no", 3, negative, scope="other")])) == 1
    assert not practices(notes + [note("no", 3, negative)])


def test_counts_include_all_notes_but_examples_are_limited_and_represent_multiple_days():
    notes = [note(str(i), 1 if i == 0 else 2) for i in range(8)]
    notes.extend(note("other" + str(i), i, "I check the release notes before merging.") for i in [1, 2])
    assert not practices(notes, limit=0)
    [top] = practices(notes, limit=1)
    assert top["count"] == 8 and top["days"] == 2
    assert len(top["examples"]) == 5
    assert len({e["date"] for e in top["examples"]}) == 2
    assert len(practices(notes)) == 2


def test_fold_habit_words_but_keep_numbers_and_order():
    notes = [
        note("first", 1, "每次发版前我会先识别协议版本，再检查 3 组样本。"),
        note("next", 2, "每次发版前先识别协议版本，再检查 3 组样本。"),
        note("other", 4, "每次发版前先识别协议版本，再检查 2 组样本。"),
    ]
    [pattern] = practices(notes)
    assert pattern["count"] == 2
    assert {e["id"] for e in pattern["examples"]} == {"first", "next"}
