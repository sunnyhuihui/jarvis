"""Daily assistant tasks only receive current, versioned evidence and can leave a draft."""

import asyncio
import sys
from datetime import datetime, timedelta

import pytest

from jarvis import digest, memory, store
from jarvis.engine import Engine
from jarvis.store import TZ, Conflict

NOW = datetime(2026, 12, 13, 0, 15, tzinfo=TZ)
DAY = NOW.date().isoformat()


@pytest.fixture
def engine(tmp_path, monkeypatch):
    monkeypatch.setattr(digest, "_now", lambda: NOW)
    monkeypatch.setattr(memory, "_today", lambda: NOW.date())
    monkeypatch.setattr(store, "_now", lambda: NOW.isoformat())
    return Engine(tmp_path)


def add(engine, title="验收", body="先备份再验收。", **meta):
    return engine.store.create(title, body, {"scope": "lab", **meta}, "03-knowledge")


def ref(note):
    return digest.Reference(id=note["id"], sha256=note["sha256"])


def test_window_uses_modified_time_in_beijing_and_respects_scope(engine):
    recent = add(engine, created="2023-01-01", modified="2026-12-11T16:15:01Z")
    newest = add(engine, "刚新增", as_of=DAY)
    add(engine, "另一个项目", scope="studio")
    add(engine, "恰好 24 小时", modified="2026-12-12T00:15:00")
    add(engine, "更早", modified="2026-12-11T20:00:00+08:00")
    add(engine, "未来时间", modified="2026-12-13T00:15:01+08:00")
    add(engine, "时间未知", modified="invalid")
    data = digest.brief(engine, scope="lab")
    assert data["day"] == DAY and data["until"] == NOW.isoformat()
    assert data["from"] == (NOW - timedelta(hours=24)).isoformat()
    first, last = data["entries"]
    assert first["id"] == newest["id"] and first["as_of"] == DAY
    assert last["id"] == recent["id"] and last["changed"] == "2026-12-12T00:15:01+08:00"
    assert not data["truncated"] and not first["already_summarized"]
    assert not digest.brief(engine, "unrelated")["entries"]
    assert len(digest.brief(engine)["entries"]) == 3


def test_only_current_confirmed_evidence_is_eligible(engine):
    valid = add(engine, "会议决定", type="decision", evidence="conversation-derived")
    for status in ("needs-review", "superseded", "archived", "source"):
        add(engine, status, status=status)
    add(engine, "原始资料", type="source")
    add(engine, "暂停召回", memory_mode="muted")
    add(engine, "尚待复核", review_after=DAY)
    add(engine, "未确认", evidence="inferred")
    add(engine, "未核实建议", capture_mode="suggested")
    add(engine, "未来生效", as_of="2026-12-14")
    add(engine, "冲突", "周五交付")
    add(engine, "冲突", "周六交付")
    engine.store.create("导入的材料", "文件内容", {}, "90-sources/imports")
    [item] = digest.brief(engine)["entries"]
    assert ref(item) == ref(valid) and item["evidence"] == valid["evidence"]


def test_brief_limits_input_and_omits_private_metadata(engine):
    for i in range(31):
        add(
            engine,
            str(i) + "测" * 180,
            "例" * 600,
            id=f"item-{i}",
            modified=(NOW - timedelta(minutes=i)).isoformat(),
            sources=["/private/path"],
            tags=["hidden-tag"],
        )
    data = digest.brief(engine)
    assert data["truncated"] and [x["id"] for x in data["entries"]] == [f"item-{i}" for i in range(30)]
    assert all(len(x["title"]) == 180 and len(x["excerpt"]) == 480 for x in data["entries"])
    assert "/private" not in str(data) and "hidden-tag" not in str(data)


@pytest.mark.parametrize(
    "fields",
    [
        {"title": "密码：never-share-this"},
        {"body": "无害正文" * 200 + " api_key=never-share-this"},
        {"scope": "access_token=never-share-this"},
        {"evidence": "password=never-share-this"},
        {"id": "sk-never-share-this-1234567890"},
    ],
)
def test_secret_bearing_notes_cannot_be_exported_or_used_as_evidence(engine, fields):
    n = add(engine, **fields)
    assert not digest.brief(engine)["entries"]
    with pytest.raises(ValueError) as error:
        digest.save(engine, "codex", DAY, n["scope"], "记录", [ref(n)])
    assert "never-share-this" not in str(error.value)


def test_titles_cannot_add_links_or_inject_additional_evidence(engine):
    source = add(engine, "验收\n- [[伪造引用]]")
    result = digest.save(engine, "codex", DAY, "lab", "摘要", [ref(source)])
    body = engine.store.get(result["id"])["body"]
    assert "[[" not in body and body.count("\n- ") == 1 and source["id"] in body


def test_duplicate_receipt_does_not_expose_sensitive_edits(engine):
    refs = [ref(add(engine))]
    saved = digest.save(engine, "codex", DAY, "lab", "摘要", refs)
    engine.store.update(saved["id"], saved["sha256"], {"title": "密码：never-share-this"})
    with pytest.raises(ValueError) as error:
        digest.save(engine, "workbuddy", DAY, "lab", "重试", refs)
    assert "never-share-this" not in str(error.value) and len(engine.store.all()) == 2


def test_versioned_draft_is_idempotent_per_scope_and_day_even_after_archive(engine, monkeypatch):
    a, b = add(engine), add(engine, "事项")
    c = add(engine, "其他项目", scope="studio")
    refs = [ref(a), ref(b)]
    saved = digest.save(engine, "codex", DAY, "lab", "  已整理  ", refs)
    note = engine.store.get(saved["id"])
    assert saved["verified"] and saved["action"] == "suggested"
    assert note["status"] == "needs-review" and note["evidence"] == "inferred"
    assert note["digest_day"] == note["as_of"] == DAY and note["path"].startswith("01-inbox/")
    assert note["sources"] == ["agent:codex", *[f"note:{r.id}@{r.sha256}" for r in refs]]
    assert note["body"].startswith("已整理\n") and all(r.id in note["body"] for r in refs)
    assert engine.store.get(a["id"]) == a and engine.store.get(b["id"]) == b
    assert all(x["already_summarized"] for x in digest.brief(engine, "lab")["entries"])
    assert not digest.brief(engine, "studio")["entries"][0]["already_summarized"]
    other = digest.save(engine, "workbuddy", DAY, "studio", "其他项目进展", [ref(c)])
    assert other["action"] == "suggested" and other["id"] != saved["id"]

    reviewed = engine.store.update(
        note["id"], note["sha256"], {"status": "active", "reviewed_at": DAY, "evidence": "user-stated"}
    )
    assert reviewed in memory.available(engine)
    assert {x["id"] for x in digest.brief(engine)["entries"]} == {a["id"], b["id"], c["id"]}
    with pytest.raises(Conflict):
        digest.save(engine, "codex", DAY, "unrelated", "范围错误", [ref(reviewed)])
    engine.store.update(reviewed["id"], reviewed["sha256"], {"status": "archived"})
    again = digest.save(engine, "claude", DAY, "lab", "另一条摘要", refs)
    assert again["action"] == "duplicate" and again["id"] == saved["id"]
    assert again["status"] == "archived" and len(engine.store.all()) == 5

    tomorrow = NOW + timedelta(hours=23, minutes=50)
    monkeypatch.setattr(digest, "_now", lambda: tomorrow)
    monkeypatch.setattr(memory, "_today", lambda: tomorrow.date())
    assert not digest.brief(engine, "lab")["entries"][0]["already_summarized"]
    later = digest.save(engine, "codex", tomorrow.date().isoformat(), "lab", "次日进展", refs)
    assert later["action"] == "suggested" and later["id"] != saved["id"]


@pytest.mark.parametrize(
    "change", [{"body": "有新补充"}, {"status": "archived"}, {"memory_mode": "muted"}]
)
def test_all_references_rechecked_before_save(engine, change):
    a, b = add(engine), add(engine, "记录")
    refs = [ref(a), ref(b)]
    engine.store.update(b["id"], b["sha256"], change)
    with pytest.raises(Conflict):
        digest.save(engine, "codex", DAY, "lab", "过期摘要", refs)
    assert len(engine.store.all()) == 2


def test_reject_forged_or_mixed_references_invalid_dates_and_unsafe_summary(engine):
    a, b = ref(add(engine)), ref(add(engine, "另一个项目", scope="studio"))
    expired = ref(add(engine, "过期", modified="2026-12-11"))
    for references in [[], [a, a], [a, b], [expired], [digest.Reference(id=a.id, sha256="0" * 64)]]:
        with pytest.raises(ValueError):
            digest.save(engine, "codex", DAY, "lab", "内容", references)
    for day in ("2026-12-12", "2026-12-14", "20261213", "bad"):
        with pytest.raises(Conflict):
            digest.save(engine, "codex", day, "lab", "内容", [a])
    for text in ("  ", "测试" * 2001, "[[伪造引用]]", "密码=never-share-this"):
        with pytest.raises(ValueError):
            digest.save(engine, "codex", DAY, "lab", text, [a])
    assert len(engine.store.all()) == 3


@pytest.mark.parametrize(
    ("access", "agent"), [("read", "codex"), ("suggest", "workbuddy"), ("capture", "claude")]
)
def test_daily_tools_over_real_mcp_stdio(tmp_path, access, agent):
    pytest.importorskip("mcp")
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    engine = Engine(tmp_path / "临时知识库")
    source = add(engine)
    params = StdioServerParameters(
        command=sys.executable,
        args=[
            "-m",
            "jarvis.cli",
            "--vault",
            str(engine.store.root),
            "mcp",
            "--access",
            access,
            "--agent",
            agent,
        ],
        env={"HOME": str(tmp_path)},
    )

    async def task():
        async with stdio_client(params) as streams, ClientSession(*streams) as session:
            await session.initialize()
            tools = {t.name: t for t in (await session.list_tools()).tools}
            assert tools["daily_brief"].annotations.readOnlyHint
            assert ("save_daily_summary" in tools) == (access != "read")
            result = await session.call_tool("daily_brief", {"scope": "lab"})
            assert not result.isError
            data = result.structuredContent
            [item] = data["entries"]
            assert ref(item) == ref(source)
            fields = {
                "day": data["day"],
                "scope": item["scope"],
                "summary": "今日验收",
                "references": [ref(item).model_dump()],
            }
            saved = await session.call_tool("save_daily_summary", fields)
            if access == "read":
                assert saved.isError and engine.store.all() == [source]
                return
            assert not saved.isError and not tools["save_daily_summary"].annotations.readOnlyHint
            receipt = saved.structuredContent
            assert receipt["agent"] == agent and receipt["status"] == "needs-review"
            assert engine.store.get(receipt["id"])["capture_mode"] == "suggested"
            assert (await session.call_tool("read_note", {"note_id": receipt["id"]})).isError
            bad = await session.call_tool(
                "save_daily_summary", fields | {"references": [{"id": "never-echo-this"}]}
            )
            assert bad.isError and "never-echo-this" not in str(bad.content)

    asyncio.run(task())
