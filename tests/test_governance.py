"""End-to-end checks for local governance. Every vault contains only fictional notes."""

import asyncio
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from jarvis import governance as gov
from jarvis import memory, organize
from jarvis.api import create_app
from jarvis.engine import Engine, brief
from jarvis.selection import Window
from jarvis.store import Conflict


@pytest.fixture
def e(tmp_path):
    return Engine(tmp_path)


def add(e, title="校园图书馆", body="一楼有自助还书机。", **meta):
    return e.store.create(
        title, body, {"scope": "campus", "sources": ["user:demo"], **meta}, "03-knowledge"
    )


def propose(e, source, action, category=None):
    window = Window(mode="rebuild")
    draft = organize.Proposal(
        scope=source["scope"],
        action=action,
        category=category,
        body="新书可借两周。",
        references=[{"id": source["id"], "sha256": source["sha256"]}],
    )
    snapshot = organize.Snapshot(**organize.brief(e, window)["snapshot"])
    return organize.save(e, "codex", window, snapshot, draft)


def run(e, scope=None):
    report = gov.report(e, scope)
    return gov.execute(e, report["token"], scope=scope)


def test_health_deduplicates_denominator_and_empty_vault(e):
    assert gov.report(e)["score"] is None
    assert not list(e.store.root.iterdir())
    add(e, "借书卡", "借书期限：14 天")
    add(e, "借书卡", "借书期限：7 天")
    add(e, "期刊", "借书期限：28 天")
    add(e, "准备资料", "保留有效信息。", scope="other")
    add(e, "旧规", "不再使用。", status="archived")
    add(e, "暂停", "周末关闭。", memory_mode="muted")
    view = gov.report(e)
    assert view["total"] == 4 and view["affected"] == 3 and view["score"] == 25
    assert gov.report(e, "other")["score"] == 100
    assert not view["automatic"] and view["review"]
    assert not list(e.store.root.glob(".jarvis/*.json"))


def test_one_click_is_reversible_durable_and_originals_unchanged(e):
    a = add(e)
    b = add(e)
    c = add(e, "游泳池", "泳池日常维护")
    classify = propose(e, c, "classify", "work")
    guide = propose(e, c, "guide")
    src, _ = e.ingest("开放手册.txt", "闭馆前十五分钟停止入场。每周三延长开放。".encode())
    original = {n["id"]: n["sha256"] for n in e.store.all()}
    receipt = run(e)
    assert receipt["counts"] == {"collapse": 1, "classify": 1, "file": 1, "extract": 1}
    reopened = Engine(e.store.root)
    after = gov.report(reopened)
    assert after["score"] == 100 and not after["automatic"] and not after["review"]
    assert not reopened.snapshot()["waiting"]
    assert brief(reopened.store.get(c["id"]))["category"] == "work"
    assert reopened.store.get(b["id"])["duplicate_of"] == a["id"]
    assert {n["id"] for n in memory.available(reopened)} == {a["id"], c["id"]}
    assert reopened.store.get(guide["id"])["filed"]
    assert reopened.store.get(classify["id"])["filed"]
    assert reopened.store.get(src["id"])["extracts"][0] in src["body"]
    assert {n["id"]: n["sha256"] for n in reopened.store.all()} == original
    assert run(reopened)["changed"] == 0 and len(gov.report(e)["history"]) == 1
    gov.undo(reopened, receipt["id"])
    assert brief(e.store.get(c["id"]))["category"] != "work"
    assert not e.store.get(guide["id"]).get("filed")
    assert len(gov.report(e)["automatic"]) == 4
    with pytest.raises(Conflict):
        gov.undo(e, receipt["id"])


def test_changed_inputs_expire_effects_and_protect_other_scopes(e):
    n = add(e)
    m = add(e, "报告", "下周交稿。", scope="other", tags=["工作", "工作"])
    g = propose(e, n, "guide")
    stale = gov.report(e, "campus")
    e.edit(n["id"], n["sha256"], {"body": "新馆已经开放。"})
    with pytest.raises(Conflict):
        gov.execute(e, stale["token"], scope="campus")
    assert not gov.report(e, "campus")["automatic"]
    assert any(i["kind"] == "stale" for i in gov.report(e, "campus")["review"])
    assert run(e, "campus")["changed"] == 0
    assert e.store.get(m["id"]) == m and e.store.get(g["id"])["status"] == "needs-review"


def test_no_automatic_memory_promotion_or_rewrites(e):
    a = add(e, category="life")
    propose(e, a, "revise")
    propose(e, a, "classify", "code")
    add(e, "习惯", "喜欢晚上阅读。", type="preference", status="needs-review", agent="codex")
    add(e, "借阅规则", "图书可借两周。", review_after="2020-01-01")
    e.ingest("private.txt", "密码：just-a-test".encode())
    before = e.store.all()
    assert run(e)["changed"] == 0
    assert before == e.store.all()
    assert {"revise", "classify", "check", "due", "source"} <= {
        r["kind"] for r in gov.report(e)["review"]
    }


def test_concurrent_click_only_one_batch(e):
    add(e)
    add(e)
    token = gov.report(e)["token"]

    def work(_):
        try:
            return gov.execute(Engine(e.store.root), token)["changed"]
        except Conflict:
            return -1

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(work, range(2))) == [-1, 1]
    assert len(gov.report(e)["history"]) == 1


def client(e, **kw):
    return TestClient(
        create_app(e.store.root, **kw), base_url="http://127.0.0.1:7731", headers={"X-Jarvis": "1"}
    )


@pytest.mark.parametrize("decision", ["approve", "dismiss"])
def test_bulk_review_and_recovery(e, decision):
    a = add(
        e,
        "晨间笔记",
        "早晨到图书馆。",
        status="needs-review",
        agent="codex",
        capture_mode="suggested",
        evidence="inferred",
    )
    b = add(
        e,
        "晚间笔记",
        "晚上借书。",
        status="needs-review",
        agent="workbuddy",
        capture_mode="suggested",
        evidence="inferred",
    )
    personal = add(e, "偏好", "喜欢咖啡。", type="preference", status="needs-review")
    with client(e, demo=True) as c:
        state = c.get("/api/governance").json()
        data = {"token": state["token"], "action": decision, "ids": [a["id"], personal["id"]]}
        assert c.post("/api/governance/review", json=data).status_code == 409
        assert e.store.get(a["id"]) == a
        data["ids"] = [a["id"], b["id"]]
        batch = c.post("/api/governance/review", json=data).json()
        assert batch["changed"] == 2
        assert e.store.get(b["id"])["status"] == ("active" if decision == "approve" else "archived")
        assert c.post("/api/governance/review", json=data).status_code == 409
        assert c.post("/api/governance/" + batch["id"] + "/undo", json={}).status_code == 200
        for n in (a, b):
            assert e.store.get(n["id"])["status"] == "needs-review"
            assert len(e.store.history(n["id"])) == 2
        assert memory.available(e) == []


def test_bulk_undo_fails_before_overwriting_changed_content(e):
    a, b = [add(e, title, "待确认资料" + title, status="needs-review") for title in ("南门", "北门")]
    batch = gov.review(e, gov.report(e)["token"], [a["id"], b["id"]], "approve")
    x = e.store.get(b["id"])
    e.edit(b["id"], x["sha256"], {"body": "新编辑"})
    with pytest.raises(Conflict):
        gov.undo(e, batch["id"])
    assert e.store.get(a["id"])["status"] == "active" and e.store.get(b["id"])["body"] == "新编辑"


def test_read_only_and_untrusted_input(e):
    add(e)
    add(e)
    with client(e, read_only=True) as c:
        token = c.get("/api/governance").json()["token"]
        for route in ("run", "review", "foo/undo"):
            assert c.post("/api/governance/" + route, json={"token": token}).status_code == 403
        assert not (e.store.root / ".jarvis").exists()
    with client(e, demo=True) as c:
        assert (
            c.post("/api/governance/run", json={"token": token, "rules": ["approve"]}).status_code == 422
        )
        assert c.post("/api/governance/run", json={"token": token, "actor": "human"}).status_code == 422
        batch = c.post("/api/governance/run", json={"token": token}).json()
        assert batch["counts"] == {"collapse": 1}
        before = c.get("/api/changes?view=true").json()
        assert before["__governance"] == c.get("/api/workspace").json()["governanceVersion"]
        assert c.post("/api/governance/run", json={"token": token}).status_code == 409


def test_failed_batch_with_crash_has_durable_undo(e, monkeypatch):
    a, b = [add(e, t, t + "开放", status="needs-review") for t in ("东苑", "西苑")]
    original = e.store._replace

    def crash(old, *args, **kw):
        if old["id"] == b["id"]:
            raise OSError("interrupted")
        return original(old, *args, **kw)

    monkeypatch.setattr(e.store, "_replace", crash)
    with pytest.raises(OSError):
        gov.review(e, gov.report(e)["token"], [a["id"], b["id"]], "approve")
    other = Engine(e.store.root)
    [partial] = gov.report(other)["history"]
    assert partial["interrupted"]
    gov.undo(other, partial["id"])
    assert not memory.available(other)


def test_bad_log_never_hides_or_rewrites_notes(e):
    n = add(e)
    path = e.store.root / ".jarvis" / "governance.json"
    path.parent.mkdir()
    path.write_text("broken")
    assert e.store.get(n["id"]) == n and e.store.warnings
    with pytest.raises(ValueError, match="损坏"):
        gov.report(e)
    assert path.read_text() == "broken"


def test_log_index_backup_contains_no_private_quotes(e, tmp_path):
    from zipfile import ZipFile

    from jarvis.backup import backup
    from jarvis.ledger import PATH

    s, _ = e.ingest("资料.txt", "北区图书馆暑假营业到十点。".encode())
    run(e)
    zip_path = tmp_path.parent / (tmp_path.name + ".zip")
    backup(e.store, zip_path)
    with ZipFile(zip_path) as z:
        assert "北区图书馆" not in z.read(str(PATH)).decode()
        z.extractall(tmp_path / "restored")
    assert Engine(tmp_path / "restored").store.get(s["id"])["extracts"] == [s["body"]]


@pytest.mark.parametrize("access", ["read", "suggest", "capture"])
def test_agent_governance_cannot_promote_or_read_hidden_data(e, access):
    pytest.importorskip("mcp")
    from jarvis.mcp_server import create_server

    src, _ = e.ingest("资料.txt", "北区图书馆暑假营业到十点。".encode())
    server = create_server(e.store.root, access=access, agent="codex")
    names = {t.name for t in asyncio.run(server.list_tools())}
    _, summary = asyncio.run(server.call_tool("knowledge_health", {}))
    assert summary["media"]["waiting"] == 0
    assert summary["automatic"] == {"extract": 1} and "北区" not in str(summary)
    assert "undo_governance" not in names
    if access == "capture":
        _, receipt = asyncio.run(server.call_tool("govern_knowledge", {"token": summary["token"]}))
        assert receipt["changed"] == 1 and src["id"] not in str(receipt)
        assert e.store.get(src["id"])["extracts"]
    else:
        assert "govern_knowledge" not in names and not (e.store.root / ".jarvis").exists()


def test_interrupted_undo_is_idempotent_after_relaunch(e, monkeypatch):
    a, b = [add(e, title, title + "可以阅读。", status="needs-review") for title in ("南院", "东院")]
    batch = gov.review(e, gov.report(e)["token"], [a["id"], b["id"]], "approve")
    original = e.store._replace

    def crash(old, *args, **kw):
        if old["id"] == b["id"]:
            raise OSError("interrupted during undo")
        return original(old, *args, **kw)

    monkeypatch.setattr(e.store, "_replace", crash)
    with pytest.raises(OSError):
        gov.undo(e, batch["id"])
    other = Engine(e.store.root)
    assert other.store.get(a["id"])["status"] == "needs-review"
    assert other.store.get(b["id"])["status"] == "active"
    assert gov.report(other)["history"][0]["interrupted"]
    gov.undo(other, batch["id"])
    for n in (a, b):
        assert other.store.get(n["id"])["status"] == "needs-review"
        assert len(other.store.history(n["id"])) == 2
    with pytest.raises(Conflict):
        gov.undo(other, batch["id"])


def test_legacy_daily_digest_filed_without_promotion(e):
    n = add(e)
    summary = add(
        e,
        "单日小结",
        "该日观察情况。",
        agent="codex",
        digest_day="2026-12-10",
        status="needs-review",
        capture_mode="suggested",
        evidence="inferred",
        sources=["agent:codex", f"note:{n['id']}@{n['sha256']}"],
    )
    assert run(e)["counts"] == {"file": 1}
    assert e.store.get(summary["id"])["filed"]
    assert not gov.report(e)["review"]
    assert [m["id"] for m in memory.available(e)] == [n["id"]]


def test_auto_views_cannot_be_applied_to_unrelated_or_user_authored_notes(e):
    n = add(e)
    draft = propose(e, n, "guide")
    incorrect = {draft["id"]: "0" * 64}
    assert not gov.apply_new(e, incorrect, scope="campus", actor="codex")["changed"]
    assert not e.store.get(draft["id"]).get("filed")


def test_new_cross_scope_inbound_link_unfolds_a_duplicate(e):
    add(e)
    add(e)
    run(e)
    [folded] = [n for n in e.store.all() if n.get("duplicate_of")]
    add(e, "路线索引", "[[" + folded["id"] + "]]", scope="other")
    assert not e.store.get(folded["id"]).get("duplicate_of")
    assert not any(row["id"] == folded["id"] for row in gov.report(e, "campus")["automatic"])


def test_cover_entire_long_source_without_truncated_sentences(e):
    body = (
        "清单第一条是检查工具。\n" + ("每一天都要及时收好器材。\n" * 2400) + "最后一条是归还所有器材。"
    )
    n, _ = e.ingest("手册.txt", body.encode())
    assert gov.report(e)["coverage"]["sources"] == [0, 1]
    run(e)
    snippets = e.store.get(n["id"])["extracts"]
    assert "最后一条是归还所有器材。" in snippets and len(snippets) <= 6
    assert all(s in body and len(s) <= 220 for s in snippets)
    assert gov.report(e)["coverage"]["sources"] == [1, 1]


def test_no_decision_for_an_identical_revision_or_an_existing_manual_category(e):
    n = add(e, body="新书可借两周。", category="learn")
    proposals = [propose(e, n, "classify", "learn"), propose(e, n, "revise")]
    preview = gov.report(e)
    assert not preview["review"]
    assert {i["kind"] for i in preview["automatic"]} == {"file"}
    receipt = run(e)
    assert receipt["counts"] == {"file": 2}
    assert not gov.report(e)["review"] and not e.snapshot()["waiting"]
    assert e.store.get(n["id"]) == n and not e.store.history(n["id"])
    for p in proposals:
        draft = e.store.get(p["id"])
        assert draft["filed"] and draft["redundant"] and draft["status"] == "needs-review"
    gov.undo(e, receipt["id"])
    assert len(e.snapshot()["waiting"]) == 2
    assert e.store.get(n["id"]) == n


def test_next_beijing_day_updates_review_even_when_files_do_not_change(e, monkeypatch):
    from datetime import timedelta

    today = memory._today()
    tomorrow = today + timedelta(days=1)
    add(e, review_after=tomorrow.isoformat())
    with client(e) as c:
        versions = c.get("/api/changes").json()
        before = c.get("/api/changes?view=true").json()
        assert before == c.get("/api/changes?view=true").json()
        assert not c.get("/api/workspace").json()["verificationDue"]
        monkeypatch.setattr(memory, "_today", lambda: tomorrow)
        assert versions == c.get("/api/changes").json()
        assert c.get("/api/changes?view=true").json() != before
        assert c.get("/api/workspace").json()["verificationDue"] == 1
        assert c.get("/api/governance").json()["review"][0]["kind"] == "due"
