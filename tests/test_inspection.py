"""Local health checks and human decisions on synthetic notes only."""

import os
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from jarvis import governance, inspection, memory
from jarvis.api import create_app
from jarvis.engine import Engine
from jarvis.semantic import SemanticIndex
from jarvis.store import Conflict


@pytest.fixture
def e(tmp_path):
    return Engine(tmp_path)


def add(e, name, body="出发前核对集合地点、路线和随身物品，带好备用电池。", **meta):
    return e.store.create(name, body, {"scope": "trip", **meta}, "03-knowledge")


def pair(a, b):
    return {
        "left": a["id"],
        "right": b["id"],
        "expected_left": a["sha256"],
        "expected_right": b["sha256"],
    }


def inspect(e, **kwargs):
    return inspection.scan(e, **kwargs)


def decide(e, a, b, keep="both", **kwargs):
    return inspection.reconcile(e, **pair(a, b), keep=keep, **kwargs)


def test_scope_visibility_recurring_events_and_safe_bodies(e):
    a, b = add(e, "清单"), add(e, "备忘")
    add(e, "其他", scope="other")
    add(e, "暂停", memory_mode="muted")
    add(e, "未来", as_of="2099-01-01")
    add(e, "草稿", status="needs-review")
    add(e, "归档", status="archived")
    add(e, "密码：just-a-test")
    add(e, "示例", type="event", as_of="2025-02-02")
    add(e, "示例", type="event", as_of="2025-02-03")
    before = e.store.all()
    view = inspect(e, scope="trip")
    [issue] = view["pairs"]
    assert {issue["left"], issue["right"]} == {a["id"], b["id"]}
    assert issue["kind"] == "duplicate" and issue["mode"] == "exact"
    assert not inspect(e, scope="other")["pairs"]
    assert inspect(e)["pairs"] == [issue]
    assert e.store.all() == before and not governance.report(e)["history"]
    with pytest.raises(ValueError):
        inspect(e, scope=" ")


def test_timing_is_explicit_and_does_not_expire_an_evergreen_note(e):
    today = memory._today()
    past = (today - timedelta(days=100)).isoformat()
    later = (today + timedelta(days=30)).isoformat()
    n = add(e, "旧版入口", "在北门登记。", as_of=past)
    d = add(e, "演出", "星期六下午到场。", review_after=past)
    add(e, "已排期", "去西站。", as_of=past, review_after=later)
    add(e, "未来", "去南站。", as_of=later)
    assert [i["id"] for i in inspect(e, days=180)["aging"]] == [d["id"]]
    a, b = inspect(e, days=90)["aging"]
    assert a["id"] == d["id"] and a["state"] == "due"
    assert b["id"] == n["id"] and b["state"] == "aging" and b["days"] == 100
    assert memory._state(n, today)["state"] == "ready"
    memory.manage(e, n["id"], n["sha256"], "verify")
    assert [i["id"] for i in inspect(e, days=30)["aging"]] == [d["id"]]


def test_conflict_quotes_reversible_decisions_and_recheck(e):
    a = add(e, "北区", "开放时段：周末\n带好证件。")
    b = add(e, "公告", "开放时段：周一\n无需预约。")
    [issue] = inspect(e)["pairs"]
    assert issue["kind"] == "conflict"
    assert {issue["left_quote"], issue["right_quote"]} == {"开放时段：周末", "开放时段：周一"}
    assert not memory.available(e)
    receipt = decide(e, a, b, "right")
    assert e.store.get(a["id"])["status"] == "archived"
    assert not inspect(e)["pairs"]
    governance.undo(e, receipt["id"])
    assert len(inspect(e)["pairs"]) == 1
    a = e.store.get(a["id"])
    receipt = decide(e, a, b)
    assert not inspect(e)["pairs"]
    governance.undo(e, receipt["id"])
    assert len(inspect(e)["pairs"]) == 1
    decide(e, e.store.get(a["id"]), b)
    e.edit(b["id"], b["sha256"], {"body": "开放时段：周五"})
    assert len(inspect(e)["pairs"]) == 1


def test_combine_retains_lineage_and_undo_restores_both(e):
    a = add(e, "清单", tags=["电池"], sources=["user:pack"])
    b = add(e, "备忘", tags=["出游"], aliases=["旅行用品"], sources=["user:trip"])
    receipt = decide(e, a, b, "merge", title="出行清单", body="出门前核对路线，记得备用电池。")
    left, right = e.store.get(a["id"]), e.store.get(b["id"])
    assert left["title"] == "出行清单" and left["body"] == "出门前核对路线，记得备用电池。"
    assert left["tags"] == ["电池", "出游"]
    assert set(left["aliases"]) == {"旅行用品", "清单", "备忘"}
    assert {"user:pack", "user:trip", f"note:{b['id']}@{b['sha256']}"} <= set(left["sources"])
    assert right["status"] == "archived" and right["replaced_by"] == a["id"]
    assert e.store.history(a["id"])[0]["body"] == a["body"]
    assert not inspect(e)["pairs"]
    assert receipt["scope"] == "trip" and receipt["changed"] == 2
    reopened = Engine(e.store.root)
    governance.undo(reopened, receipt["id"])
    for n in (a, b):
        restored = reopened.store.get(n["id"])
        assert {k: v for k, v in restored.items() if k not in {"modified", "sha256"}} == {
            k: v for k, v in n.items() if k not in {"modified", "sha256"}
        }


def test_stale_decision_undo_and_unrelated_pairs_never_overwrite(e):
    a, b = add(e, "清单"), add(e, "备忘")
    unrelated = add(e, "发票", "六月前提交凭据。")
    for n in [a, unrelated, add(e, "异地", scope="separate"), add(e, "新稿", status="needs-review")]:
        with pytest.raises(Conflict):
            decide(e, a, n, "merge", title="测试", body="不应写入。")
    b2 = e.edit(b["id"], b["sha256"], {"tags": ["一"]})
    with pytest.raises(Conflict):
        decide(e, a, b, "left")
    receipt = decide(e, a, b2, "merge", title="行程", body="集合。")
    left = e.store.get(a["id"])
    e.edit(a["id"], left["sha256"], {"body": "新版本。"})
    with pytest.raises(Conflict):
        governance.undo(e, receipt["id"])
    assert e.store.get(b["id"])["status"] == "archived"
    assert e.store.get(a["id"])["body"] == "新版本。"


@pytest.mark.parametrize(
    "meta", [{"type": "profile"}, {"starred": True}, {"source_ref": "kb-xx"}, {"memory_mode": "pinned"}]
)
def test_no_implicit_profile_or_protected_merge(e, meta):
    a, b = add(e, "清单"), add(e, "备忘", **meta)
    with pytest.raises(Conflict):
        decide(e, a, b, "merge", title="不能合并", body="保留原文。")
    assert not governance.report(e)["history"]


def test_links_are_not_silently_broken_by_merge(e):
    a, b = add(e, "清单"), add(e, "备忘")
    add(e, "出行", "清点物品参照 [[备忘]]。")
    with pytest.raises(Conflict):
        decide(e, a, b, "merge", title="出行", body="去海边。")
    assert e.store.get(b["id"]) == b


def test_interrupted_combine_can_be_undone(e, monkeypatch):
    a, b = add(e, "清单"), add(e, "备忘")
    replace = e.store._replace

    def interrupt(old, *args, **kwargs):
        if old["id"] == b["id"]:
            raise OSError("simulated interruption")
        return replace(old, *args, **kwargs)

    monkeypatch.setattr(e.store, "_replace", interrupt)
    with pytest.raises(OSError):
        decide(e, a, b, "merge", title="行程", body="集合。")
    fresh = Engine(e.store.root)
    [batch] = governance.report(fresh)["history"]
    assert batch["interrupted"]
    governance.undo(fresh, batch["id"])
    assert fresh.store.get(a["id"])["body"] == a["body"]
    assert fresh.store.get(b["id"]) == b


def test_conflicting_clicks_commit_once(e):
    a, b = add(e, "清单"), add(e, "备忘")

    def choose(_):
        try:
            decide(Engine(e.store.root), a, b, "merge", title="行程", body="集合。")
            return True
        except Conflict:
            return False

    with ThreadPoolExecutor(2) as pool:
        assert sum(pool.map(choose, [1, 2])) == 1


def test_http_access_and_input(e):
    a, b = add(e, "清单"), add(e, "备忘")
    data = {**pair(a, b), "keep": "merge", "title": "小记", "body": "装好背包。"}
    for readonly in (True, False):
        with TestClient(
            create_app(e.store.root, read_only=readonly),
            base_url="http://127.0.0.1:7731",
            headers={"X-Jarvis": "1"},
        ) as c:
            assert c.get("/api/governance/inspect?scope=trip&days=30").json()["pairs"]
            assert c.get("/api/governance/inspect?days=-1").status_code in (400, 422)
            if not readonly:
                assert (
                    c.post("/api/governance/reconcile", json={**data, "keep": "both"}).status_code == 400
                )
                assert (
                    c.post("/api/governance/reconcile", json={**data, "actor": "agent"}).status_code
                    == 422
                )
            result = c.post("/api/governance/reconcile", json=data)
            assert result.status_code == (403 if readonly else 200), result.text


@pytest.mark.skipif(not os.environ.get("JARVIS_TEST_BGE"), reason="optional local BGE model")
def test_real_semantic_pair_is_only_a_suggestion(e):
    a = add(e, "账号恢复", "忘记登录密码以后，可以通过注册邮箱找回账号。")
    b = add(e, "重新登录", "登录口令遗忘时，用绑定的电子邮件重置密码。")
    add(e, "日落", "带上相机和三脚架去拍海边的晚霞。")
    assert not inspect(e)["pairs"]
    index = SemanticIndex(Path(os.environ["JARVIS_TEST_BGE"]))
    [issue] = inspect(e, index=index)["pairs"]
    assert {issue["left"], issue["right"]} == {a["id"], b["id"]} and issue["mode"] == "semantic"
    assert not governance.report(e)["automatic"]
    decide(e, a, b, index=index)
    assert not inspect(e, index=index)["pairs"]


def test_pair_order_and_protected_archive_direction(e):
    a, b = add(e, "甲", "集合时刻：上午"), add(e, "乙", "集合时刻：傍晚")
    add(e, "路线", "按 [[甲]] 出发。")
    match = inspection.comparison(e, b["id"], a["id"])
    assert match["expected_left"] == b["sha256"] and match["left_quote"] == b["body"]
    assert match["protected_right"] and match["merge_left"] and not match["merge_right"]
    with pytest.raises(Conflict):
        decide(e, b, a, "left")
    receipt = decide(e, b, a, "right")
    e.edit(a["id"], a["sha256"], {"body": "集合时刻：中午"})
    with pytest.raises(Conflict):
        governance.undo(e, receipt["id"])
    assert e.store.get(b["id"])["status"] == "archived"


def test_semantic_failure_keeps_local_evidence_and_excludes_other_scopes(e):
    class BrokenIndex:
        def neighbors(self, groups):
            assert all(len({n["scope"] for n in group}) == 1 for group in groups)
            assert all(
                n["status"] == "active" and "口令" not in n["body"] for group in groups for n in group
            )
            raise ValueError("sensitive details")

    add(e, "备份")
    add(e, "备忘")
    add(e, "其他范围", scope="elsewhere")
    add(e, "私密", "口令和密码：not-for-encoding")
    add(e, "未生效", "口令不会参加比对，待确认后再说。", status="needs-review")
    data = inspect(e, index=BrokenIndex())
    assert len(data["pairs"]) == 1
    assert "失败" in data["vectors"]["warning"] and "sensitive" not in str(data)


def test_backup_restores_merge_history_and_undo(tmp_path):
    import zipfile

    from jarvis.backup import backup

    e = Engine(tmp_path / "original")
    e.store.root.mkdir(exist_ok=True)
    a, b = add(e, "徒步"), add(e, "野营")
    receipt = decide(e, a, b, "merge", title="出行计划", body="提前检查帐篷。")
    archive = tmp_path / "export.zip"
    backup(e.store, archive)
    with zipfile.ZipFile(archive) as z:
        assert "帐篷" not in z.read(".jarvis/governance.json").decode()
        z.extractall(tmp_path / "new")
    restored = Engine(tmp_path / "new")
    governance.undo(restored, receipt["id"])
    assert restored.store.get(a["id"])["body"] == a["body"]
    assert restored.store.get(b["id"])["status"] == "active"


def test_mcp_inspection_is_readonly_and_counts_only(e):
    import asyncio

    pytest.importorskip("mcp")
    from jarvis.mcp_server import create_server

    a = add(e, "背包清单")
    add(e, "清单")
    add(e, "停车", "西门", review_after="2021-01-01")
    server = create_server(e.store.root)
    _, data = asyncio.run(server.call_tool("knowledge_health", {"scope": "trip", "inspect_days": 90}))
    assert data["inspection"]["matches"] == data["inspection"]["due"] == 1
    assert a["title"] not in str(data) and a["body"] not in str(data) and a["id"] not in str(data)
    assert not governance.report(e)["history"]
