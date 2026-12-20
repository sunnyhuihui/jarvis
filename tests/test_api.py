"""End-to-end HTTP contracts, using a fresh on-disk vault for every test."""

from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from jarvis.api import create_app


def local_client(path, **options):
    return TestClient(
        create_app(path, **options), base_url="http://127.0.0.1:7731", headers={"X-Jarvis": "1"}
    )


@pytest.fixture
def api(tmp_path):
    with local_client(tmp_path) as client:
        yield client


def test_workspace_view_invalidates_on_app_upgrade_without_note_changes(api, monkeypatch):
    before = api.get("/api/changes?view=true").json()
    monkeypatch.setattr("jarvis.api.__version__", "999.0.0")
    after = api.get("/api/changes?view=true").json()
    assert before["__governance"] != after["__governance"]
    assert after["__governance"] == api.get("/api/workspace").json()["governanceVersion"]
    assert api.get("/api/changes").json() == {}


def capture(api, title, body, **kwargs):
    result = api.post("/api/notes", json=dict(title=title, body=body, **kwargs))
    assert result.status_code == 200, result.text
    assert result.json()["action"] == "created"
    return result.json()["note"]


def edit(api, note, **changes):
    result = api.patch("/api/notes/" + note["id"], json=dict(expected=note["sha256"], **changes))
    assert result.status_code == 200, result.text
    return result.json()


def test_capture_classification_search_graph_and_archive(api):
    note = capture(api, "Python 脚本", "检查运行日志", tags=["#工具", "工具"])
    assert note["category"] == "code" and note["automatic"]
    assert note["tags"] == ["工具"]
    same = api.post("/api/notes", json={"title": note["title"], "body": note["body"]}).json()
    assert same == {"note": note, "action": "duplicate"}
    assert api.get("/api/changes").json() == {note["id"]: note["sha256"]}

    other = capture(api, "周报", "查看 [[Python 脚本]]")
    note = edit(api, note, title="定时任务", category="work", starred=True)
    assert note["category"] == "work" and not note["automatic"] and note["starred"]
    assert "Python 脚本" in note["aliases"]
    (edge,) = api.get("/api/workspace").json()["edges"]
    assert (edge["source"], edge["target"], edge["kind"]) == (other["id"], note["id"], "link")
    query = {"query": "python #工具"}
    assert api.post("/api/search", json=query).json() == [note["id"]]
    archived = edit(api, note, status="archived")
    assert api.post("/api/search", json=query).json() == []
    assert api.get("/api/workspace").json()["edges"] == []
    assert edit(api, archived, status="active")["status"] == "active"


def test_concurrent_creates_keep_one_identity(api):
    def save(_):
        return api.post("/api/notes", json={"title": "通勤", "body": "乘坐地铁"}).json()

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(save, range(2)))
    assert sorted(item["action"] for item in results) == ["created", "duplicate"]
    assert results[0]["note"]["id"] == results[1]["note"]["id"]
    assert len(api.get("/api/changes").json()) == 1


def test_concurrent_edit_and_restore(api):
    note = capture(api, "版本", "原始记录")
    url = "/api/notes/" + note["id"]

    def write(body):
        return api.patch(url, json={"expected": note["sha256"], "body": body}).status_code

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(write, ["第一次修改", "第二次修改"])) == [200, 409]
    latest = api.get(url).json()
    assert latest["body"] in {"第一次修改", "第二次修改"}
    (revision,) = api.get(url + "/history").json()
    assert revision["body"] == note["body"]
    restore = {"revision_id": revision["id"], "expected": note["sha256"]}
    assert api.post(url + "/restore", json=restore).status_code == 409
    restore["expected"] = latest["sha256"]
    restored = api.post(url + "/restore", json=restore).json()
    for key in ["id", "path", "created", "body", "status"]:
        assert restored[key] == note[key]
    assert api.get(url + "/history").json()[0]["body"] == latest["body"]


def test_fact_correction_is_scoped_and_requires_latest_revision(api):
    fact = {"title": "常用编辑器", "body": "Vim", "fact": True}
    old = capture(api, **fact)
    other = capture(api, **fact, scope="studio")
    fact["body"] = "Emacs"
    assert api.post("/api/notes", json=fact).status_code == 409
    result = api.post("/api/notes", json={**fact, "expected": old["sha256"]}).json()
    assert result["action"] == "corrected" and result["note"]["id"] == old["id"]
    assert result["note"]["body"] == "Emacs"
    assert api.get(f"/api/notes/{old['id']}/history").json()[0]["body"] == "Vim"
    assert api.get(f"/api/notes/{other['id']}").json()["body"] == "Vim"
    assert not api.get("/api/workspace").json()["issues"]


def test_import_preserves_original_and_requires_review_before_answers(api):
    raw = "---\nstatus: active\nid: pretend\n---\n# 养护记录\n薄荷需要充足光照。".encode()
    result = api.post("/api/import", params={"filename": "手册.md"}, content=raw).json()
    source = result["note"]
    assert result["action"] == "imported"
    assert source["id"] != "pretend" and source["status"] == "source"
    dup = api.post("/api/import?filename=copy.md", content=raw).json()
    assert dup == {"note": source, "action": "duplicate"}
    url = "/api/notes/" + source["id"]
    original = api.get(url + "/original")
    assert original.content == raw and "attachment" in original.headers["content-disposition"]
    assert original.headers["x-content-type-options"] == "nosniff"
    assert api.patch(url, json={"body": "覆盖", "expected": source["sha256"]}).status_code == 400
    assert api.get("/api/workspace").json()["waiting"] == [source["id"]]
    query = {"query": "薄荷"}
    assert api.post("/api/search", json=query).json() == [source["id"]]
    assert api.post("/api/ask", json=query).json()["citations"] == []

    draft = {"title": "薄荷养护", "body": "薄荷需要充足光照。", "source_ref": source["id"]}
    assert api.post("/api/notes", json=draft).status_code == 409
    draft["expected"] = source["sha256"]
    assert api.post("/api/notes", json={**draft, "fact": True}).status_code == 400
    note = capture(api, **draft)
    assert note["evidence"] == "source-derived" and source["path"] in note["sources"]
    assert api.get("/api/workspace").json()["waiting"] == []
    assert api.post("/api/ask", json=query).json()["citations"][0]["id"] == note["id"]
    edit(api, note, status="archived")
    assert api.get("/api/workspace").json()["waiting"] == [source["id"]]


def test_conflict_decisions_expire_after_changes(api):
    a = capture(api, "值班表", "周三")
    b = capture(api, "值班表", "周五")
    (issue,) = api.get("/api/workspace").json()["issues"]
    assert issue["kind"] == "conflict"
    decision = {
        "left": a["id"],
        "right": b["id"],
        "expected_left": a["sha256"],
        "expected_right": b["sha256"],
    }
    keep = api.post("/api/resolve", json={**decision, "keep": "both"}).json()
    assert keep["status"] == "active" and not api.get("/api/workspace").json()["issues"]
    b = edit(api, b, body="周四")
    assert api.get("/api/workspace").json()["issues"]
    decision["keep"] = "right"
    assert api.post("/api/resolve", json=decision).status_code == 409
    decision.update(expected_left=keep["sha256"], expected_right=b["sha256"])
    assert api.post("/api/resolve", json=decision).json()["status"] == "archived"
    assert api.get("/api/notes/" + b["id"]).json()["status"] == "active"
    assert not api.get("/api/workspace").json()["issues"]


def test_external_files_and_warnings(api, tmp_path):
    assert not api.get("/api/workspace").json()["notes"]
    inbox = tmp_path / "01-inbox"
    inbox.mkdir()
    (inbox / "bad.md").write_text("---\ntitle: unfinished", encoding="utf-8")
    (inbox / "good.md").write_text("手工笔记", encoding="utf-8")
    space = api.get("/api/workspace").json()
    assert "bad.md" in space["warnings"][0]
    (note,) = space["notes"]
    assert note["status"] == "needs-review" and space["waiting"] == [note["id"]]
    assert edit(api, note, status="active")["status"] == "active"
    assert not api.get("/api/workspace").json()["waiting"]


@pytest.mark.parametrize(
    "headers",
    [{"Origin": "http://localhost:7731"}, {"Host": "example.org"}, {"X-Jarvis": ""}],
)
def test_request_guard(api, headers):
    assert api.get("/api/workspace", headers=headers).status_code == 403
    assert api.post("/api/notes", headers=headers, json={"title": "x", "body": "y"}).status_code == 403
    assert api.get("/api/changes").json() == {}


def test_read_only_mode(tmp_path):
    with local_client(tmp_path, read_only=True) as client:
        assert client.get("/api/workspace").json()["readOnly"]
        for url in ["/api/search", "/api/ask"]:
            assert client.post(url, json={"query": "资料"}).status_code == 200
        for url in ["/api/notes", "/api/notes/x/restore", "/api/resolve", "/api/import"]:
            assert client.post(url, json={}).status_code == 403
        assert client.patch("/api/notes/x", json={}).status_code == 403
    assert not list(tmp_path.iterdir())


def test_invalid_requests_do_not_write(api):
    assert api.get("/api/notes/nonexistent").status_code == 404
    assert api.post("/api/notes", json={"title": "", "body": "x"}).status_code == 400
    assert api.post("/api/notes", json={"title": "x", "body": "y", "path": "/tmp"}).status_code == 422
    assert api.post("/api/import?filename=../x.txt", content=b"x").status_code == 400
    huge = {"Content-Length": "20971521"}
    assert api.post("/api/import?filename=x.txt", headers=huge, content=b"x").status_code == 413
    assert not api.get("/api/changes").json()


@pytest.mark.parametrize(
    "field", ["category", "source_ref", "original_file", "fact_key", "reviewed_pairs"]
)
def test_foreign_metadata_does_not_break_workspace(api, tmp_path, field):
    valid = capture(api, "现有笔记", "保留")
    inbox = tmp_path / "01-inbox"
    inbox.mkdir(exist_ok=True)
    (inbox / "foreign.md").write_text(f"---\n{field}: [A,B]\n---\nhello", encoding="utf-8")
    workspace = api.get("/api/workspace").json()
    assert [note["id"] for note in workspace["notes"]] == [valid["id"]]
    assert "foreign.md" in workspace["warnings"][0]


def test_find_and_ask_separate_candidates_and_handle_offline(api, tmp_path, monkeypatch):
    note = capture(api, "会议方法", "提问前先说明主题。")
    capture(api, "会谈记录", "核对原话。")

    class LocalSearch:
        def __init__(self, directory):
            assert directory == tmp_path

        def search(self, notes, query, limit):
            if query == "本机断开":
                raise ValueError
            assert "#" not in query
            return [{"id": note["id"], "excerpt": note["body"], "title": note["title"], "score": 0.7}]

    options = {"embeddings": tmp_path, "read_only": True}
    assert local_client(tmp_path, **options).get("/api/workspace").json()["semanticWarning"]
    monkeypatch.setattr("jarvis.api.SemanticIndex", LocalSearch)
    with local_client(tmp_path, **options) as client:
        assert client.get("/api/workspace").json()["semantic"]
        query = {"query": "访谈技巧"}
        found = client.post("/api/find", json=query).json()
        assert not found["exact"] and found["related"][0]["excerpt"] in note["body"]
        answer = client.post("/api/ask", json=query).json()
        assert answer["mode"] == "related" and answer["citations"] == found["related"]
        exact = client.post("/api/find", json={"query": "会议"}).json()
        assert exact == {"exact": [note["id"]], "related": [], "warning": ""}
        assert not client.post("/api/find", json={"query": "#标签"}).json()["related"]
        assert client.post("/api/find", json={"query": "本机断开"}).json()["warning"]


def test_proposed_draft_requires_source_hash_and_does_not_persist(api):
    raw = "目标是整理咖啡记录。仅限工作日。最后检查结果。"
    note = api.post("/api/import?filename=draft.txt", content=raw.encode()).json()["note"]
    url = "/api/notes/" + note["id"] + "/propose"
    assert api.post(url, json={"expected": "stale"}).status_code == 409
    draft = api.post(url, json={"expected": note["sha256"]}).json()
    assert draft["mode"] == "extract" and "适用条件" in draft["body"]
    assert draft["excerpts"] and all(q in raw for q in draft["excerpts"])
    assert api.get("/api/changes").json() == {note["id"]: note["sha256"]}
    assert not api.post("/api/ask", json={"query": "咖啡"}).json()["citations"]


def test_contradictions_respect_reviewed_pairs(api):
    a = capture(api, "茶歇", "我喜欢手冲咖啡。")
    b = capture(api, "早餐", "我不再喜欢手冲咖啡。")
    [issue] = api.get("/api/workspace").json()["issues"]
    by_id = {n["id"]: n for n in (a, b)}
    data = {"keep": "both"}
    for side in ("left", "right"):
        data[side] = issue[side]
        data["expected_" + side] = by_id[issue[side]]["sha256"]
        assert issue[side + "_quote"] in by_id[issue[side]]["body"]
    assert api.post("/api/resolve", json=data).is_success
    assert not api.get("/api/workspace").json()["issues"]


def test_model_conflicts_expire_with_content_changes(tmp_path, monkeypatch):
    monkeypatch.setattr("jarvis.distill.chat_json", lambda *args: '{"conflicts":[1]}')
    with local_client(tmp_path, model="local") as client:
        a = capture(client, "楼下预约", "会议室安排在上午开放。")
        b = capture(client, "后续讨论", "会议室只供晚间使用。")
        assert not client.get("/api/workspace").json()["issues"]
        assert client.post("/api/analyze", json={}).json()["mode"] == "model"
        [issue] = client.get("/api/workspace").json()["issues"]
        assert {issue["left_quote"], issue["right_quote"]} == {a["body"], b["body"]}
        changed = edit(client, b, body="换楼。")
        assert not client.get("/api/workspace").json()["issues"]
        data = {
            "left": a["id"],
            "right": b["id"],
            "expected_left": a["sha256"],
            "expected_right": changed["sha256"],
            "keep": "right",
        }
        assert client.post("/api/resolve", json=data).status_code == 409


def test_model_review_does_not_hide_other_candidates_and_failure_clears_cache(tmp_path, monkeypatch):
    monkeypatch.setattr("jarvis.distill.chat_json", lambda *args: '{"conflicts":[1,2]}')
    with local_client(tmp_path, model="local") as client:
        for title, body in [
            ("排期", "会议室安排在上午开放。"),
            ("邮件", "会议室只供晚间使用。"),
            ("手册", "会议室可以通宵预定。"),
        ]:
            capture(client, title, body)
        assert client.post("/api/analyze", json={}).json()["mode"] == "model"
        data = client.get("/api/workspace").json()
        first, other = data["issues"]
        versions = {n["id"]: n["sha256"] for n in data["notes"]}
        common = {first["left"], first["right"]} & {other["left"], other["right"]}
        left = common.pop()
        right = first["right"] if first["left"] == left else first["left"]
        assert client.post(
            "/api/resolve",
            json={
                "left": left,
                "right": right,
                "expected_left": versions[left],
                "expected_right": versions[right],
                "keep": "both",
            },
        ).is_success
        assert client.get("/api/workspace").json()["issues"] == [other]
        monkeypatch.setattr("jarvis.distill.chat_json", lambda *args: "invalid")
        assert client.post("/api/analyze", json={}).json()["warning"]
        assert not client.get("/api/workspace").json()["issues"]


def test_daily_and_profile_keep_review_data_separate(api, tmp_path):
    n = capture(api, "首选编辑器", "Vim", fact=True, tags=["编辑"])
    capture(api, "修改习惯", "先核对差异。", tags=["编辑"])
    assert api.get("/api/profile").json()["facts"] == [n["id"]]
    [topic] = api.get("/api/profile").json()["interests"]
    assert topic["tag"] == "编辑" and topic["count"] == 2
    before = api.get("/api/changes").json()
    day = api.get("/api/daily").json()
    assert len(day["queue"]) == 2 and len(day["activity"]) == 7
    payload = {"expected": n["sha256"], "rating": "good"}
    url = "/api/notes/" + n["id"] + "/review"
    with local_client(tmp_path, read_only=True) as viewer:
        assert viewer.get("/api/daily").json() == day
        assert viewer.post(url, json=payload).status_code == 403
    assert api.post(url, json={**payload, "rating": "unknown"}).status_code == 422
    assert api.post(url, json={**payload, "expected": "stale"}).status_code == 409
    result = api.post(url, json=payload).json()
    assert result["interval"] == 3
    assert api.post(url, json=payload).status_code == 409
    updated = api.get("/api/daily").json()
    assert updated["reviewed"] == [n["id"]] and n["id"] not in updated["queue"]
    assert updated["next_due"][n["id"]] == result["next_due"]
    assert api.get("/api/changes").json() == before


@pytest.mark.parametrize(
    ("personal", "section"), [("profile", "profiles"), ("preference", "preferences")]
)
def test_profile_accepts_only_explicit_personal_entries(api, personal, section):
    note = capture(api, "每周写作", "周日早上写读书笔记。", personal=personal)
    assert note["path"].startswith("02-memory/profile/")
    assert not note.get("fact_key")
    assert api.get("/api/profile").json()[section] == [note["id"]]
    for change in [{"fact": True}, {"source_ref": "imported"}]:
        response = api.post(
            "/api/notes", json={"title": "周日写作", "body": "更改", "personal": personal, **change}
        )
        assert response.status_code == 400
    edit(api, note, status="archived")
    assert not api.get("/api/profile").json()[section]


def test_server_does_not_report_empty_after_folder_switch(tmp_path):
    vault = tmp_path / "original"
    vault.mkdir()
    with local_client(vault) as api:
        original = capture(api, "待整理", "内容仍在原知识库")
        moved = vault.rename(tmp_path / "moved")
        for path in ("changes", "workspace", "desktop"):
            error = api.get(f"/api/{path}")
            assert error.status_code == 409 and "目录" in error.json()["detail"]
        assert not vault.exists()
        vault.mkdir()
        response = api.post("/api/notes", json={"title": "新记录", "body": "不要创建空库"})
        assert response.status_code == 409 and not list(vault.iterdir())
        vault.rmdir()
        moved.rename(vault)
        assert api.get("/api/changes").json() == {original["id"]: original["sha256"]}
