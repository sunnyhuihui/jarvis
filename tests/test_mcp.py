import asyncio
import json

import pytest

from jarvis.store import Store

pytest.importorskip("mcp")
from mcp.server.fastmcp.exceptions import ToolError

from jarvis.mcp_server import create_server, run


@pytest.fixture
def vault(tmp_path):
    store = Store(tmp_path / "test-vault")
    store.create(
        "旅行准备",
        "整理相册，参考 [[河边]]、[[草稿]] 和 [[废弃]]。",
        {"id": "plan", "scope": "travel", "sources": ["user:example"], "as_of": "2025-01-02"},
        "03-knowledge",
    )
    store.create(
        "河边",
        "[[旅行准备]] " + "散步 " * 2000 + "查看相册",
        {"id": "river", "sources": ["/local/hidden/input.txt"]},
        "03-knowledge",
    )
    for title, meta in [
        ("草稿", {"id": "pending", "status": "needs-review"}),
        ("废弃", {"id": "hidden", "status": "archived"}),
        ("旧记录", {"id": "past", "status": "superseded"}),
        ("原始材料", {"id": "raw", "type": "source"}),
    ]:
        store.create(title, "相册中的私密数据", meta, "03-knowledge")
    store.create("外部资料", "私密原始相册", {"id": "imported"}, "90-sources/imports")
    outside = tmp_path / "outside.md"
    outside.write_text("相册中的私密数据")
    (store.root / "03-knowledge" / "linked.md").symlink_to(outside)
    return store


def call(server, tool, **kwargs):
    _, payload = asyncio.run(server.call_tool(tool, kwargs))
    return payload


def test_only_eight_read_tools_and_no_write_to_disk(vault):
    before = {p: p.read_bytes() for p in vault.root.rglob("*") if p.is_file()}
    server = create_server(vault.root)
    tools = asyncio.run(server.list_tools())
    assert {t.name for t in tools} == {
        "find_notes",
        "read_note",
        "related_notes",
        "recall_context",
        "project_brief",
        "daily_brief",
        "organize_brief",
        "knowledge_health",
    }
    assert all(t.annotations.readOnlyHint and not t.annotations.openWorldHint for t in tools)
    results = call(server, "find_notes", query="相册")["notes"]
    assert {item["id"] for item in results} == {"plan", "river"}
    assert "私密" not in str(results) and "/local" not in str(results)
    assert all("相册" in item["excerpt"] and len(item["excerpt"]) <= 360 for item in results)
    [item] = call(server, "find_notes", query="相册", scope="travel")["notes"]
    assert item["sources"] == ["user:example"]
    assert item["as_of"] == "2025-01-02" and item["modified"]
    [other] = call(server, "related_notes", note_id=item["id"])["notes"]
    assert other["id"] == "river" and other["kind"] == "link"
    after = {p: p.read_bytes() for p in vault.root.rglob("*") if p.is_file()}
    assert before == after


def test_read_pages_and_reflect_latest_status(vault):
    server = create_server(vault.root)
    page = call(server, "read_note", note_id="river")
    assert 0 < len(page["excerpt"]) == page["next_offset"] <= 4096
    rest = call(server, "read_note", note_id="river", offset=page["next_offset"])
    original = vault.get("river")
    assert page["excerpt"] + rest["excerpt"] == original["body"]
    assert rest["next_offset"] is None
    assert str(vault.root) not in json.dumps(page)
    vault.update("river", original["sha256"], {"status": "archived"})
    with pytest.raises(ToolError):
        call(server, "read_note", note_id="river")
    assert call(server, "related_notes", note_id="plan")["notes"] == []


@pytest.mark.parametrize(
    "note_id", ["pending", "hidden", "raw", "imported", "past", "../outside.md", "/tmp/x", "missing"]
)
def test_ids_only_and_no_nonactive_notes(vault, note_id):
    server = create_server(vault.root)
    for tool in ("read_note", "related_notes"):
        with pytest.raises(ToolError):
            call(server, tool, note_id=note_id)


def test_reject_empty_and_unbounded_queries(vault):
    server = create_server(vault.root)
    for request in ({"query": " "}, {"query": "a" * 501}, {"query": "相册", "limit": 30}):
        with pytest.raises(ToolError):
            call(server, "find_notes", **request)


def test_run_only_uses_stdio(vault, monkeypatch):
    calls = []
    monkeypatch.setattr("mcp.server.fastmcp.FastMCP.run", lambda self, **kwargs: calls.append(kwargs))
    run(vault.root)
    assert calls == [{"transport": "stdio"}]
    with pytest.raises(ValueError):
        run(vault.root / "missing")


def test_opt_in_write_modes_do_not_expose_drafts(vault):
    draft = create_server(vault.root, access="suggest", agent="codex")
    write = create_server(vault.root, access="capture", agent="workbuddy")
    memory = {"title": "冲煮", "kind": "method", "body": "准备滤纸，检查水温。", "source": "临时演练"}
    result = call(draft, "suggest_memory", memory=memory)
    assert result["agent"] == "codex" and result["status"] == "needs-review"
    assert not call(write, "find_notes", query="冲煮")["notes"]
    with pytest.raises(ToolError):
        call(draft, "remember_memory", memory=memory)
    saved = call(write, "remember_memory", memory=memory)
    assert saved["action"] == "confirmed" and saved["agent"] == "workbuddy"
    [row] = call(draft, "find_notes", query="冲煮")["notes"]
    note = call(write, "read_note", note_id=row["id"])
    assert saved["sha256"] == note["sha256"]
    change = {"body": "先检查水温。", "source": "用户补充"}
    new = call(write, "correct_memory", note_id=row["id"], expected=note["sha256"], replacement=change)
    assert new["sha256"] != note["sha256"]
    with pytest.raises(ToolError):
        call(write, "correct_memory", note_id=row["id"], expected=note["sha256"], replacement=change)
    assert call(draft, "read_note", note_id=row["id"])["excerpt"] == change["body"]


def test_invalid_write_does_not_echo_private_content(vault):
    server = create_server(vault.root, access="suggest")
    with pytest.raises(ToolError) as exc:
        call(server, "suggest_memory", memory={"title": "测试", "body": "never-echo-private-text"})
    assert "never-echo-private-text" not in str(exc.value)


def test_cross_session_context_tracks_edits_and_respects_manual_controls(tmp_path):
    from jarvis.engine import Engine
    from jarvis.memory import manage

    root = tmp_path / "project"
    root.mkdir()
    a = create_server(root, access="capture", agent="codex")
    b = create_server(root, access="capture", agent="workbuddy")
    m = {
        "title": "验收流程",
        "kind": "method",
        "scope": "lab",
        "source": "试验记录",
        "body": "先备份输入文件，再运行验收。",
    }
    draft = call(a, "suggest_memory", memory=m)
    assert not call(b, "recall_context", project="lab")["items"]
    note = call(b, "remember_memory", memory=m)
    assert note["id"] == draft["id"]
    new_session = create_server(root)
    [hit] = call(new_session, "recall_context", query="LAB 怎么验收？")["items"]
    assert hit["id"] == note["id"] and hit["sha256"] == note["sha256"]
    revised = call(
        a,
        "correct_memory",
        note_id=hit["id"],
        expected=hit["sha256"],
        replacement={"body": "先检查备份完整性。", "source": "验收更正"},
    )
    result = call(b, "recall_context", scope="lab")
    assert "输入文件" not in str(result) and "先检查备份完整性" in str(result)
    assert not call(b, "recall_context", project="different")["items"]
    assert "records" not in result and "scopes" not in result
    manage(Engine(root), hit["id"], revised["sha256"], "mute")
    assert not call(b, "recall_context", scope="lab")["items"]
    assert not call(a, "find_notes", query="验收流程")["notes"]
    with pytest.raises(ToolError):
        call(new_session, "read_note", note_id=hit["id"])
    with pytest.raises(ToolError):
        call(new_session, "recall_context", limit=200)


def test_management_requires_explicit_write_mode_and_agent_origin(vault):
    write = create_server(vault.root, access="capture", agent="workbuddy")
    review = create_server(vault.root, access="suggest", agent="codex")
    manual = vault.get("plan")
    with pytest.raises(ToolError):
        call(write, "manage_memory", note_id="plan", expected=manual["sha256"], action="mute")
    item = call(
        write,
        "remember_memory",
        memory={"title": "验收", "source": "约定", "body": "保留一份基线结果。"},
    )
    args = {"note_id": item["id"], "expected": item["sha256"]}
    for caller in (review, create_server(vault.root)):
        with pytest.raises(ToolError):
            call(caller, "manage_memory", **args, action="pin")
    pinned = call(write, "manage_memory", **args, action="pin")
    assert pinned["memory_mode"] == "pinned" and pinned["verified"]
    assert call(review, "recall_context", scope="global")["items"][0]["id"] == item["id"]
    with pytest.raises(ToolError):
        call(write, "manage_memory", **args, action="mute")
    args["expected"] = pinned["sha256"]
    with pytest.raises(ToolError):
        call(write, "manage_memory", **args, action="verify")
    paused = call(write, "manage_memory", **args, action="mute")
    assert paused["memory_mode"] == "muted"
    for action in ("resume", "pin", "mute"):
        with pytest.raises(ToolError):
            call(write, "manage_memory", note_id=item["id"], expected=paused["sha256"], action=action)
