"""Organization tasks use a stable, scoped snapshot. Applying changes is a separate human action."""

import asyncio
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from jarvis import organize
from jarvis.api import create_app
from jarvis.engine import Engine
from jarvis.selection import PAGE_SIZE, Window
from jarvis.store import TZ, Conflict


@pytest.fixture
def engine(tmp_path):
    return Engine(tmp_path)


def add(engine, title="借阅", body="北厅提供新书", scope="lab", **fields):
    return engine.store.create(title, body, {"scope": scope, **fields}, "03-knowledge")


def ref(n):
    return {"id": n["id"], "sha256": n["sha256"]}


def submit(engine, window, source, action, *, snapshot=None, agent="codex", scope="lab", **opts):
    snapshot = snapshot or organize.brief(engine, window)["snapshot"]
    draft = organize.Proposal(
        scope=scope,
        action=action,
        body="按主题整理后的说明",
        references=[ref(n) for n in source],
        **opts,
    )
    return organize.save(engine, agent, window, organize.Snapshot(**snapshot), draft)


def test_full_reads_every_page_and_rejects_drift(engine):
    window = Window(mode="initialize")
    old = (datetime.now(TZ) - timedelta(days=90)).isoformat()
    rows = [add(engine, f"资料 {i}", f"条目 {i}", modified=old) for i in range(PAGE_SIZE * 2 + 1)]
    before = organize.brief(engine, window)
    assert len(before["entries"]) == PAGE_SIZE and before["next_page"] == 2
    assert not organize.brief(engine, Window(hours=168))["entries"]
    snap = organize.Snapshot(**before["snapshot"])
    with pytest.raises(ValueError):
        organize.brief(engine, window, page=2)
    submit(engine, window, rows[:2], "guide", snapshot=before["snapshot"])
    second = organize.brief(engine, window, page=2, snapshot=snap)
    last = organize.brief(engine, window, page=3, snapshot=snap)
    assert last["next_page"] is None
    assert {n["id"] for p in (before, second, last) for n in p["entries"]} == {n["id"] for n in rows}
    assert "path" not in before["entries"][0]
    engine.edit(rows[0]["id"], rows[0]["sha256"], {"body": "外部修改"})
    with pytest.raises(Conflict):
        organize.brief(engine, window, page=2, snapshot=snap)


def test_summary_retries_window_and_version(engine):
    n = add(engine)
    other = add(engine, "别的", "明天再看", scope="other")
    a = submit(engine, Window(hours=24), [n], "summary")
    b = submit(engine, Window(hours=168), [n], "summary")
    retry = submit(engine, Window(hours=168), [n], "summary", agent="workbuddy")
    assert a["id"] != b["id"] == retry["id"] and retry["action"] == "duplicate"
    assert a["status"] == "needs-review"
    with pytest.raises(ValueError):
        submit(engine, Window(hours=168), [other], "summary")
    engine.edit(n["id"], n["sha256"], {"body": "现在开在南厅"})
    with pytest.raises(Conflict):
        organize.apply(engine, a["id"], a["sha256"])


@pytest.mark.parametrize("action", ["classify", "revise", "merge", "guide", "summary"])
def test_approval_modes_and_undo(engine, action):
    window = Window(mode={"summary": "incremental", "guide": "initialize"}.get(action, "rebuild"))
    a = add(engine)
    b = add(engine, "读书", "阅读日志")
    refs = [a] if action in ("classify", "revise") else [a, b]
    extra = {"category": "work"} if action == "classify" else {}
    result = submit(engine, window, refs, action, **extra)
    assert engine.store.get(a["id"]) == a and engine.store.get(b["id"]) == b
    uid = result["id"]
    with pytest.raises(Conflict):
        engine.edit(uid, result["sha256"], {"status": "active"})
    applied = organize.apply(engine, uid, result["sha256"])
    assert applied["status"] == "active"
    if action in ("classify", "revise"):
        assert applied["id"] == a["id"] and engine.store.get(uid)["status"] == "archived"
        assert (
            applied["category"] == "work"
            if action == "classify"
            else applied["body"] == "按主题整理后的说明"
        )
        original = engine.store.history(a["id"])[0]
        restored = engine.store.restore(a["id"], applied["sha256"], original["id"])
        assert restored["body"] == a["body"] and restored.get("category") == a.get("category")
    else:
        assert applied["id"] == uid and engine.store.get(a["id"]) == a
        if action == "guide":
            assert "[[" in applied["body"]
        assert len(organize.brief(engine, Window(mode="initialize"))["entries"]) == 2
    assert engine.store.get(b["id"]) == b
    with pytest.raises(Conflict):
        organize.apply(engine, uid, result["sha256"])


def client(engine, **kwargs):
    return TestClient(
        create_app(engine.store.root, **kwargs), base_url="http://127.0.0.1", headers={"X-Jarvis": "1"}
    )


def test_preview_and_human_approval(engine, monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    n = add(engine)
    uid = submit(engine, Window(mode="rebuild"), [n], "classify", category="code")["id"]
    url = f"/api/notes/{uid}"
    with client(engine, read_only=True) as ro:
        preview = ro.post("/api/organize/preview", json={"hours": 336, "focus": "项目决策"})
        assert preview.status_code == 200 and preview.json()["eligible"] == 1
        assert '"hours":336' in preview.text.replace("\\", "") and "项目决策" in preview.text
        assert all(
            s not in preview.text for s in (n["title"], n["body"], n["id"], n["sha256"], "fingerprint")
        )
        day = datetime.now(TZ).date().isoformat()
        date_preview = ro.post("/api/organize/preview", json={"start": day, "end": day}).json()
        assert f'"start":"{day}"' in date_preview["prompt"] and date_preview["eligible"] == 1
        for extra in (
            {"mode": "initialize", "hours": 1},
            {"mode": "rebuild", "start": day},
            {"hours": 0},
            {"hours": "24"},
            {"focus": "x" * 601},
        ):
            assert ro.post("/api/organize/preview", json=extra).status_code in (400, 422)
        detail = ro.get(url).json()
        assert detail["organize_category"] == "code" and detail["organize_action"] == "classify"
        data = {"expected": detail["sha256"]}
        assert ro.post(url + "/apply-organization", json=data).status_code == 403
    with client(engine) as rw:
        assert rw.patch(url, json={**data, "status": "active"}).status_code == 409
        assert rw.post(url + "/apply-organization", json={"expected": n["sha256"]}).status_code == 409
        applied = rw.post(url + "/apply-organization", json=data).json()
        assert (
            applied["id"] == n["id"] and applied["category"] == "code" and applied["body"] == n["body"]
        )
        assert rw.post(url + "/apply-organization", json=data).status_code == 409


@pytest.mark.parametrize("access", ["read", "suggest", "capture"])
def test_mcp_window_and_permissions(engine, access):
    pytest.importorskip("mcp")
    from mcp.server.fastmcp.exceptions import ToolError

    from jarvis.mcp_server import create_server

    n = add(engine)
    server = create_server(engine.store.root, access=access, agent="workbuddy")
    tools = {t.name: t.annotations for t in asyncio.run(server.list_tools())}
    assert tools["organize_brief"].readOnlyHint and "apply_organization" not in tools
    _, result = asyncio.run(server.call_tool("organize_brief", {"window": {"mode": "initialize"}}))
    assert result["entries"][0]["id"] == n["id"]
    if access == "read":
        assert "save_organization" not in tools
        return
    assert not tools["save_organization"].readOnlyHint
    args = {
        "window": result["window"],
        "snapshot": result["snapshot"],
        "proposal": {"scope": "lab", "action": "guide", "body": "读书导航", "references": [ref(n)]},
    }
    _, receipt = asyncio.run(server.call_tool("save_organization", args))
    assert receipt["status"] == "needs-review"
    assert engine.store.get(receipt["id"])["agent"] == "workbuddy"
    assert engine.store.get(n["id"]) == n
    args["proposal"]["body"] = "密码：abcdefg"
    with pytest.raises(ToolError):
        asyncio.run(server.call_tool("save_organization", args))


def test_invalid_proposals_and_changed_source(engine):
    window = Window(mode="rebuild")
    a, b = add(engine), add(engine, "另外", "其他")
    for action, refs in (
        ("merge", [a]),
        ("merge", [a, a]),
        ("summary", [a]),
        ("revise", [a, b]),
        ("classify", [a]),
    ):
        with pytest.raises(ValueError):
            submit(engine, window, refs, action)
    proposal = submit(engine, window, [a], "revise")
    engine.edit(a["id"], a["sha256"], {"body": "编辑器中的新版本"})
    with pytest.raises(Conflict):
        organize.apply(engine, proposal["id"], proposal["sha256"])
    assert engine.store.get(a["id"])["body"] == "编辑器中的新版本"
    assert engine.store.get(proposal["id"])["status"] == "needs-review"


def test_no_shortcut_around_approval(engine):
    from jarvis.capture import Memory, capture

    a = add(engine)
    receipt = submit(engine, Window(), [a], "summary")
    draft = engine.store.get(receipt["id"])
    item = Memory(title=draft["title"], body=draft["body"], scope="lab", kind="fragment", source="演练")
    with pytest.raises(Conflict):
        capture(engine.store, "codex", item, confirmed=True)
    assert engine.store.get(draft["id"]) == draft


def test_revise_preserves_existing_links_and_only_existing_links(engine):
    a = add(engine, body="详见 [[书架|书目]]")
    window = Window(mode="rebuild")
    snap = organize.Snapshot(**organize.brief(engine, window)["snapshot"])

    def revision(body):
        proposal = organize.Proposal(scope="lab", action="revise", references=[ref(a)], body=body)
        return organize.save(engine, "codex", window, snap, proposal)

    for invalid in ("去掉了原链接", "引入了 [[外部]]"):
        with pytest.raises(ValueError):
            revision(invalid)
    valid = revision("调整说明，详见 [[书架|书目]]")
    changed = organize.apply(engine, valid["id"], valid["sha256"])
    assert "[[书架|书目]]" in changed["body"]
    assert changed["sources"][: len(a["sources"])] == a["sources"]
    archived = engine.store.get(valid["id"])
    with pytest.raises(Conflict):
        engine.edit(valid["id"], archived["sha256"], {"status": "active"})
