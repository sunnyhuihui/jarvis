import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from jarvis.assistant import ask


def article(uid="editor", title="开发环境", body="默认编辑器：Zed", **changes):
    note = {
        "id": uid,
        "title": title,
        "path": f"private/{uid}.md",
        "type": "knowledge",
        "status": "active",
        "body": body,
    }
    return note | changes


def test_chinese_extract_is_verbatim_and_uses_active_notes_only():
    notes = [
        article("old", body="默认编辑器：Vim", status="archived"),
        article("guess", body="默认编辑器：Nano", status="needs-review"),
        article("source", body="默认编辑器：Emacs", type="source"),
        article("index", body="默认编辑器：WordPad", type="index"),
        article("noise", body="默认数据库：SQLite"),
        article(body="# 开发环境\n\n" + "日志 " * 300 + "\n默认编辑器：Zed\n主题色：蓝"),
    ]
    result = ask(notes, "我的默认编辑器是什么？")
    assert result["mode"] == "extract"
    assert not result["warning"]
    assert result["answer"] == "[1] 默认编辑器：Zed"
    assert result["citations"] == [
        {"id": "editor", "title": "开发环境", "path": "private/editor.md", "excerpt": "默认编辑器：Zed"}
    ]


def test_question_about_a_named_subject_keeps_its_topic_and_constraints():
    note = article(title="星空摄影", body="用广角镜头拍夜空，曝光时间设为 10 秒，ISO 适当调高。")
    [citation] = ask([note], "星空摄影要用什么参数？")["citations"]
    assert citation["excerpt"] == note["body"]
    assert not ask([note], "海边人像要用什么参数？")["citations"]


def test_english_mixed_and_long_paragraph():
    body = "x " * 350 + "Python 环境隔离建议使用 venv。" + "后续记录" * 120
    note = article(body=body)
    [citation] = ask([note], "如何做 Python 环境隔离？")["citations"]
    assert "venv" in citation["excerpt"] and citation["excerpt"] in body
    assert len(citation["excerpt"]) <= 280
    question = "How do I start the scheduler?"
    article_en = article(title="Start scheduler", body="Run the daily task via the console.")
    assert "daily task" in ask([article_en], question)["answer"]
    assert ask([article(title="Workflow", body="governance")], "What is Go?")["mode"] == "empty"


def test_distinct_sources_and_no_invented_evidence():
    notes = [article(str(i), body=f"默认编辑器：Editor {i}") for i in range(10)]
    result = ask(notes, "默认编辑器")
    assert len(result["citations"]) == 3
    assert "[3]" in result["answer"]
    for question in ("", "是什么呢？", "冰岛的海岸线有多长？", "Where is the lake?"):
        result = ask(notes, question, model="test")
        assert result["mode"] == "empty"
        assert result["citations"] == [] and not result["warning"]


def test_personal_questions_match_profile_before_stripping_question_words():
    profile = article(
        "person",
        "个人背景",
        "# 个人背景\n- 姓名：小林。\n- 工作：做产品设计。",
        type="profile",
        aliases=["我是谁"],
    )
    notes = [article("noise", "团队工作", "取一个好记的名字。"), profile]
    for q in ["我是谁？", "你知道我叫什么名字吗", "介绍一下我的个人背景", "我目前在做什么工作？"]:
        [hit] = ask(notes, q)["citations"]
        assert hit["id"] == "person" and hit["excerpt"] in profile["body"]
        assert ("工作" if "工作" in q else "小林") in hit["excerpt"]
    assert not ask(notes, "我同事叫什么名字？")["citations"]
    assert ask(notes, "我叫什么名字？", previous_question="评审结果")["citations"][0]["id"] == "person"
    assert ask([article(title="个人简介", body="我叫小米。")], "我是谁？")["answer"] == "[1] 我叫小米。"
    assert "小林" in ask(notes, "你知道我的哪些信息？")["answer"]
    combined = ask(notes, "我是谁？我做过什么项目？")["answer"]
    assert "小林" in combined and "产品设计" in combined


def test_copied_frontmatter_is_never_quoted_as_an_answer():
    body = "\n---\nid: imported\naliases:\n- 试用阈值\n---\n# 试用\n通过标准为 60 分。"
    note = article(title="试用阈值", body=body)
    assert ask([note], "试用阈值是多少？")["answer"] == "[1] 通过标准为 60 分。"
    assert ask([note], "imported")["mode"] == "empty"
    assert ask([note], "详细说说")["mode"] == "empty"


def test_conversational_queries_prefer_project_definition_and_preserve_context():
    info = article(
        "atlas",
        "Atlas 项目概览",
        "# Atlas 项目\nAtlas 是搜索引擎。\n## 发布\n发布周期：两周。",
        scope="atlas",
        aliases=["Atlas 是什么"],
    )
    notes = [
        info,
        article("other", "工单系统发布周期", "发布周期：一周。", scope="other"),
        article("manual", "系统使用方法", "和 Atlas 一起使用。", modified="2026-01-01"),
    ]
    q = "请根据我的个人知识库，给我介绍一下 Atlas 是什么？"
    assert ask(notes, q)["citations"][0]["excerpt"] == "Atlas 是搜索引擎。"
    followup = ask(notes, "那它的发布周期呢？", previous_question=q)
    assert followup["answer"] == "[1] 发布周期：两周。"
    assert ask(notes, "发布周期呢？", previous_question=q)["answer"] == "[1] 发布周期：两周。"
    assert ask(notes, "那它的成本呢？", previous_question=q)["mode"] == "empty"
    assert ask(notes, "详细说说", previous_question=q)["citations"][0]["id"] == "atlas"
    assert ask(notes, "工单系统发布周期", previous_question=q)["citations"][0]["id"] == "other"
    assert ask(notes[1:], "那它的发布周期呢？", previous_question="已删除的项目")["mode"] == "empty"


@pytest.mark.parametrize(
    "query",
    ["查看我个人知识库，我当前都有哪些知识", "我的知识库里有什么？", "知识库一共有多少条笔记？"],
)
def test_vault_inventory_counts_only_available_content_without_using_a_model(query):
    notes = [article(str(i), f"主题 {i}", f"正文 {i}", scope=f"topic-{i}") for i in range(5)] + [
        article("secret", "隐藏笔记", "已暂停", memory_mode="muted"),
        article("review", "待核实", status="needs-review"),
        article("index", type="index"),
        article("source", type="source"),
        article("archive", path="99-archive/shadow.md"),
    ]
    result = ask(notes, query, model="unused")
    assert result["mode"] == "overview" and "5 条" in result["answer"]
    assert len(result["citations"]) == 3
    for hit in result["citations"]:
        assert hit["title"] in result["answer"] and hit["excerpt"] in notes[int(hit["id"])]["body"]
    assert ask(notes, "知识库里关于火星有哪些知识？")["mode"] == "empty"


@pytest.mark.parametrize(
    "query",
    [
        "我本地有多少条知识文档",
        "我目前的知识库是怎样的？",
        "我的知识库一共有多少篇文章？",
        "能帮我统计一下当前知识库里的文档数量吗？",
        "现在的本地知识库里有多少条有效笔记",
        "我现在有哪些知识文档",
        "知识库里有多少条内容能用于问答",
        "目前存了几条知识？",
        "本机有多少份资料？",
        "我这里有多少条文档？",
        "统计一下我的笔记数量",
        "一共有几篇笔记可以在问答中使用",
        "帮我数一下本机收录了多少篇文档",
        "本地知识库内一共有多少条笔记？",
        "给我看看当前个人知识库的概况",
        "How many notes are in my knowledge base?",
    ],
)
def test_local_document_inventory_distinguishes_records_active_and_eligible(query):
    counts = {"total": 99, "active": 52, "ready": 1}
    result = ask([article()], query, inventory=counts, model="unused")
    assert result["mode"] == "overview"
    assert all(value in result["answer"] for value in ("99", "52", "1 条", "有效", "可用于问答"))
    empty = ask([], query, inventory={"total": 7, "active": 4, "ready": 0})
    assert empty["mode"] == "overview" and not empty["citations"] and "0 条" in empty["answer"]


def test_count_is_scoped_when_the_question_has_a_topic():
    notes = [
        article("one", "Atlas 项目介绍", "团队协作工具。", scope="atlas"),
        article("two", "使用方法", "内含三个模型。", scope="atlas"),
        article("three", "工具清单", "文档中出现 Atlas 的链接。", aliases=["工具概览"]),
        article("four", "Atlas 旧版", "历史情况", status="archived"),
    ]
    counts = {"total": 99, "active": 52, "ready": 3}
    for query in [
        "我本地有多少份关于 Atlas 的文档",
        "关于 Atlas 的知识有多少条？",
        "我的知识库中 Atlas 相关的笔记共有几条",
        "有几份与 Atlas 相关的资料？",
        "我的笔记里有多少条关于 Atlas 的记录？",
        "知识库里有几条笔记是关于 Atlas 的？",
        "知识库中关于 Atlas 有几条？",
    ]:
        result = ask(notes, query, inventory=counts)
        assert result["mode"] == "overview"
        assert "2 条" in result["answer"] and "99" not in result["answer"]
        assert all(hit["id"] in {"one", "two"} for hit in result["citations"])
    result = ask(
        notes, "那其中有多少条关于火星的笔记？", previous_question="我有哪些知识？", inventory=counts
    )
    assert "0 条" in result["answer"] and not result["citations"]
    scoped = ask(
        notes, "那其中有多少条有效？", previous_question="关于 Atlas 的笔记有多少条？", inventory=counts
    )
    assert "2 条" in scoped["answer"] and "99" not in scoped["answer"]
    for query in [
        "本地 AI 有多少个模型？",
        "知识库里的洗歌阈值是多少？",
        "备份几份文件比较好？",
        "我有几个知识库？",
    ]:
        assert (
            ask(notes, query, inventory=counts, previous_question="我有哪些知识？")["mode"] != "overview"
        )


def test_project_summary_and_follow_up_stay_with_the_named_subject():
    notes = [
        article("a", "Atlas 项目概览", "Atlas 是搜索引擎。", type="project", scope="atlas"),
        article("b", "架构方案", "检索策略采用关键词匹配。", scope="atlas"),
        article("c", "星图个人总结", "主要内容为项目介绍和架构方案。", scope="star"),
        article("d", "星图架构", "检索策略采用语义检索。", scope="star"),
    ]
    for q in [
        "帮我总结一下 Atlas 这个项目的主要内容",
        "简单说说我负责的 Atlas 项目是什么",
        "介绍下 Atlas",
    ]:
        assert ask(notes, q)["citations"][0]["id"] == "a"
        assert (
            ask(notes, "它的检索策略是什么？", previous_question=q)["answer"]
            == "[1] 检索策略采用关键词匹配。"
        )
    assert ask(notes, "帮我总结一下火星这个项目的主要内容")["mode"] == "empty"
    assert (
        ask(notes, "那 Atlas 是什么？", previous_question="我本地有多少条知识文档？")["citations"][0][
            "id"
        ]
        == "a"
    )


def test_conversational_work_summary_excludes_unrelated_projects():
    person = article("me", "个人背景", "姓名：小林。\n工作：小林负责设计系统。", type="profile")
    project = article("project", "其他项目", "业务团队负责海外推广。", type="project")
    for q in [
        "我是谁，在做哪些项目？",
        "总结下我的个人工作情况",
        "我目前都有哪些项目",
        "根据我的笔记总结一下我最近的工作",
    ]:
        result = ask([person, project], q)
        assert "设计系统" in result["answer"] and "海外推广" not in result["answer"]


def test_dated_summary_selects_the_requested_year_and_its_work_section():
    notes = [
        article("old", "2025 工作总结", "工作：维护旧版本。", type="project"),
        article(
            "new", "2026 工作总结", "来源是个人月报。\n\n## 主要工作\n完成无障碍改造。", type="project"
        ),
    ]
    assert ask(notes, "我 2026 年都完成了哪些工作？")["answer"] == "[1] 完成无障碍改造。"
    assert ask(notes, "我 2024 年都完成了哪些工作？")["mode"] == "empty"
    assert "无障碍改造" in ask(notes, "我2026年都做了什么？")["answer"]


def test_semantic_candidates_must_be_current_and_do_not_become_direct_evidence():
    class Index:
        def search(self, notes, query, limit):
            return [
                {"id": "gone", "excerpt": "已删除"},
                {"id": "editor", "excerpt": "旧版文字"},
                {"id": "editor", "excerpt": "默认编辑器：Zed"},
            ]

    result = ask([article()], "哪里可以买到苹果？", index=Index(), model="unused")
    assert result["mode"] == "related"
    assert result["citations"] == [{"id": "editor", "title": "开发环境", "excerpt": "默认编辑器：Zed"}]


@pytest.fixture
def local_api(monkeypatch):
    calls = []
    response = {"code": 200, "data": {}}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            calls.append((self.path, payload))
            self.send_response(response["code"])
            self.send_header("Location", f"http://127.0.0.1:{self.server.server_port}/redirect")
            self.end_headers()
            self.wfile.write(json.dumps(response["data"]).encode())

        def log_message(self, *args):
            pass

    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:0")
    monkeypatch.setenv("NO_PROXY", "")
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        try:
            yield server.server_port, calls, response
        finally:
            server.shutdown()
            thread.join()


def test_only_selected_evidence_is_sent_locally(local_api):
    port, calls, response = local_api
    response["data"] = {"choices": [{"message": {"role": "assistant", "content": "使用 Zed [1]"}}]}
    notes = [article(body="默认编辑器：Zed\n无关信息"), article("other", body="其他资料")]
    assert ask(notes, "默认编辑器")["mode"] == "extract"
    assert not calls
    result = ask(notes, "默认编辑器", model="local-test", port=port)
    assert result["mode"] == "model" and result["answer"] == "使用 Zed [1]"
    [(path, payload)] = calls
    assert path == "/v1/chat/completions"
    assert payload["model"] == "local-test" and "tools" not in payload
    assert payload["messages"][0]["role"] == "system"
    prompt = payload["messages"][-1]["content"]
    assert "默认编辑器：Zed" in prompt
    assert not any(text in prompt for text in ("private/", "无关信息", "其他资料"))


@pytest.mark.parametrize(
    ("code", "message"),
    [
        (307, {"content": "[1]"}),
        (500, {"content": "[1]"}),
        (200, {"content": "无来源"}),
        (200, {"content": "虚构 [2]"}),
        (200, {"content": "[1]", "tool_calls": [{"name": "untrusted"}]}),
        (200, None),
        (200, {"content": "[1]" * 30_000}),
    ],
)
def test_failed_model_falls_back_without_following_redirects(local_api, code, message):
    port, calls, response = local_api
    response.update(code=code, data={"choices": [{"message": message}]})
    result = ask([article()], "默认编辑器", model="test", port=port)
    assert len(calls) == 1
    assert result["mode"] == "extract" and result["warning"]
    assert result["answer"] == "[1] 默认编辑器：Zed"


def test_timeout_falls_back(monkeypatch):
    def timeout(*args, **kwargs):
        raise TimeoutError("private error")

    monkeypatch.setattr("http.client.HTTPConnection.connect", timeout)
    result = ask([article()], "默认编辑器", model="test")
    assert result["mode"] == "extract" and result["warning"]
    assert "private" not in result["warning"]


def test_heading_lends_context_to_the_following_paragraph():
    doc = article(body="## 字体\n使用默认字体。\n## 备份周期\n每周一次。")
    assert ask([doc], "备份周期是什么")["answer"] == "[1] 每周一次。"
    assert ask([article(tags=["备份周期"])], "备份周期")["mode"] == "empty"


def test_links_do_not_outrank_a_note_about_the_topic():
    notes = [article("topic", "讲座计划", "周二举办第一期。")]
    notes.extend(article(str(i), f"引文 {i}", f"阅读 [[讲座计划]] 了解详情 {i}") for i in range(8))
    [citation] = ask(notes, "讲座计划是什么？")["citations"]
    assert citation["id"] == "topic"


def test_related_rationale_is_a_separate_verbatim_quote(local_api):
    port, calls, response = local_api
    response["data"] = {"choices": [{"message": {"content": "评审调整到周四。[1]"}}]}
    anchor = article("plan", "评审时间", "改为周四，详见 [[评审背景]]。")
    detail = article("background", "评审背景", "因为访客周三不在，评审因此顺延。")
    result = ask([anchor, detail], "为什么调整评审时间？", model="test", port=port)
    assert result["mode"] == "model"
    [direct] = result["citations"]
    [supplement] = result["related"]
    assert direct["id"] == "plan"
    assert supplement["via"] == direct["id"] and "原因" in supplement["reason"]
    assert supplement["id"] == "background" and supplement["title"] == detail["title"]
    assert supplement["excerpt"] == detail["body"] and supplement["path"] == detail["path"]
    assert detail["body"] not in result["answer"]
    assert len(calls) == 1 and detail["body"] not in str(calls[0])
    response["data"] = {"choices": [{"message": {"content": "补充资料被错误引用 [2]"}}]}
    fallback = ask([anchor, detail], "为什么调整评审时间？", model="test", port=port)
    assert fallback["mode"] == "extract" and fallback["warning"]
    assert fallback["related"] == result["related"] and "[2]" not in fallback["answer"]


@pytest.mark.parametrize(
    "change",
    [
        {"status": "needs-review"},
        {"status": "archived"},
        {"status": "superseded"},
        {"type": "source"},
        {"type": "index"},
        {"path": "90-sources/imports/background.md"},
        {"path": "99-archive/shadow.md"},
        {"scope": "another"},
        {"body": "周三发生了什么？"},
        {"body": "原因尚不清楚。"},
        {"body": "因为举办婚礼所以要调整时间。", "title": "聚会时间"},
        {"body": "~~~\n因为评审组无法到场。\n~~~"},
        {"body": "因为`评审组`无法到场。"},
    ],
)
def test_unverified_unrelated_or_unavailable_neighbors_are_excluded(change):
    anchor = article("plan", "评审时间", "改为周四，详见 [[background]]。", scope="design")
    other = (
        article("background", "评审背景", "因为访客周三不在，评审因此顺延。", scope="design") | change
    )
    result = ask([anchor, other], "为什么调整评审时间？")
    assert "related" not in result


def test_extensions_require_one_direct_unambiguous_link_and_a_missing_concept():
    question = "用户访谈怎么招募？"
    anchor = article("interview", "用户访谈", "先请参加者演示最近一次操作。", tags=["调研"])
    recruit = article("recruit", "试用招募", "招募时给新手留两个名额。", tags=["调研"])
    assert "related" not in ask([anchor, recruit], question)
    anchor["body"] += " 详见 [[试用招募]]。"
    result = ask([anchor, recruit], question)
    [tip] = result["related"]
    assert tip["via"] == "interview" and tip["id"] == "recruit"
    assert "招募" in tip["reason"] and tip["excerpt"] in recruit["body"]
    assert "related" not in ask([anchor, recruit], "如何做用户访谈？")
    assert "related" not in ask([anchor, recruit], "如何筛选志愿者？")
    duplicate = article("duplicate", "试用招募", "招募时先联系报名者。")
    assert "related" not in ask([anchor, recruit, duplicate], question)
    bridge = article("middle", "访谈流程", "第一步准备邀约文案，参考 [[试用招募]]。")
    for line in ["阅读 [[访谈流程]]", "使用示例 `[[试用招募]]`"]:
        assert "related" not in ask([anchor | {"body": line}, bridge, recruit], question)


def test_backlinks_deduplicate_supply_two_at_most_and_never_replace_citations():
    anchors = [article("plan-" + str(i), "评审时间", f"改到周四 {i + 9} 点。") for i in range(3)]
    links = [
        article("detail-" + str(i), "评审背景", f"因为第 {i} 组周三出差。\n[[plan-1]] [[plan-2]]")
        for i in range(6)
    ]
    result = ask(anchors + links, "为什么调整评审时间？")
    assert len(result["citations"]) == 3 and len(result["related"]) == 2
    assert len({item["id"] for item in result["related"]}) == 2
    assert all(item["via"] in {"plan-1", "plan-2"} for item in result["related"])
    assert all(item["excerpt"] not in result["answer"] for item in result["related"])
    assert [item["id"] for item in result["related"]] == [
        item["id"] for item in ask(links + anchors, "为什么调整评审时间？")["related"]
    ]


def test_demo_questions_have_relevant_reading_but_no_invented_cause(tmp_path):
    from jarvis.demo import seed
    from jarvis.store import Store

    store = Store(tmp_path)
    seed(store)
    notes = store.all()
    for query, title in [("用户访谈如何招募？", "试用招募"), ("检索增强怎么切分？", "文本切分")]:
        result = ask(notes, query)
        [neighbor] = result["related"]
        assert neighbor["title"] == title and neighbor["via"] == result["citations"][0]["id"]
        assert neighbor["excerpt"] in store.get(neighbor["id"])["body"]
    assert "related" not in ask(notes, "为什么调整评审时间？")
