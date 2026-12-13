"""Long-term memory is scoped, current, non-destructive and versioned."""

import json
import subprocess
import sys
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from jarvis import memory
from jarvis.api import create_app
from jarvis.engine import Engine
from jarvis.memory import context, manage
from jarvis.store import Conflict

TODAY = date(2026, 12, 13)


@pytest.fixture
def engine(tmp_path, monkeypatch):
    monkeypatch.setattr(memory, "_today", lambda: TODAY)
    return Engine(tmp_path)


def add(e, title="发布核对", body="发布前先确认回归测试结果。", scope="studio", **meta):
    return e.store.create(title, body, {"scope": scope, "created": str(TODAY), **meta}, "04-playbooks")


def report(e, **options):
    return context(e, scope="studio", panel=True, **options)


def test_dynamic_scope_resolution_does_not_fall_back_to_other_projects(engine):
    a = add(engine, sources=["/private/archive", "会议决定"])
    add(engine, body="私有配置", scope="studio-dev")
    add(engine, scope="global", body="全局规则")
    add(engine, scope="另一个小组", body="小组内部")
    for kwargs in ({"project": "Studio"}, {"query": "Studio 怎么发布？"}, {"scope": "studio"}):
        data = context(engine, **kwargs)
        [one] = data["items"]
        assert data["scope"] == "studio" and one["id"] == a["id"]
        assert one["sources"] == ["[local file]", "会议决定"]
        assert one["excerpt"] in a["body"] and one["sha256"] == a["sha256"]
        assert "scopes" not in data and "records" not in data
        assert "全局规则" not in str(data) and "私有配置" not in str(data)
    assert context(engine, "studio-dev")["scope"] == "studio-dev"
    assert context(engine, "另一个小组怎么发布")["scope"] == "另一个小组"
    assert context(engine, "studio 和另一个小组")["resolved_by"] == "ambiguous"
    assert not context(engine, "studio 和另一个小组")["items"]
    assert not context(engine, project="missing")["items"]
    assert not context(engine, scope="missing")["items"]
    assert context(engine)["items"][0]["excerpt"] == "全局规则"
    assert len(report(engine)["scopes"]) == 4


def test_project_names_with_ambiguous_case(engine):
    add(engine, scope="Tea")
    add(engine, scope="tea")
    assert context(engine, project="TEA")["resolved_by"] == "ambiguous"
    assert not context(engine, "tea")["items"]
    assert len(context(engine, scope="tea")["items"]) == 1


@pytest.mark.parametrize(
    "params",
    [
        {"scope": ""},
        {"project": "/repo/private"},
        {"project": "x", "scope": "x"},
        {"query": "x" * 501},
        {"limit": 13},
        {"limit": 0},
    ],
)
def test_validation(engine, params):
    with pytest.raises(ValueError):
        context(engine, **params)


@pytest.mark.parametrize("kind,days", [("todo", 14), ("project", 90), ("event", 90), ("decision", 180)])
def test_deadlines_use_applicable_date_and_expire_on_the_day(engine, kind, days):
    old = add(engine, type=kind, as_of=str(TODAY - timedelta(days=days)), memory_mode="pinned")
    assert report(engine, day=TODAY - timedelta(days=1))["items"]
    before = report(engine)
    assert not before["items"] and before["records"][0]["state"] == "due"
    assert before["records"][0]["review_after"] == str(TODAY)
    with pytest.raises(ValueError):
        manage(engine, old["id"], old["sha256"], "schedule", str(TODAY + timedelta(days=3)))
    new = manage(engine, old["id"], old["sha256"], "verify")
    assert new["as_of"] == old["as_of"] and new["body"] == old["body"]
    assert report(engine)["items"][0]["checked_at"] == str(TODAY)
    assert not report(engine, day=TODAY + timedelta(days=days))["items"]
    assert engine.store.history(old["id"])[0]["body"] == new["body"]
    engine.store.update(new["id"], new["sha256"], {"body": "其他客户端改过正文"})
    assert not report(engine)["items"]


def test_manual_review_and_curation_do_not_rewrite_note(engine):
    n = add(engine, type="method", as_of="2020-01-01")
    assert report(engine)["items"]
    for bad in [None, str(TODAY), "2026-13-10", "2027-01-01T00:00"]:
        with pytest.raises(ValueError):
            manage(engine, n["id"], n["sha256"], "schedule", bad)
    scheduled = manage(engine, n["id"], n["sha256"], "schedule", "2027-01-01")
    with pytest.raises(Conflict):
        manage(engine, n["id"], n["sha256"], "pin")
    pin = manage(engine, n["id"], scheduled["sha256"], "pin")
    assert report(engine)["items"][0]["match"] == "pinned"
    normal = manage(engine, n["id"], pin["sha256"], "unpin")
    muted = manage(engine, n["id"], normal["sha256"], "mute")
    assert not report(engine)["items"] and not memory.available(engine)
    assert muted["status"] == "active" and muted["body"] == n["body"]
    assert report(engine)["records"][0]["state"] == "muted"
    again = manage(engine, n["id"], muted["sha256"], "resume")
    assert again["review_after"] == "2027-01-01" and report(engine)["items"]
    assert not report(engine, day=date(2027, 1, 1))["items"]


def test_drafts_archive_future_and_malformed_metadata(engine):
    for state in ["archived", "needs-review", "superseded", "source"]:
        n = add(engine, status=state)
        with pytest.raises(ValueError):
            manage(engine, n["id"], n["sha256"], "pin")
    add(engine, type="source")
    add(engine, capture_mode="suggested")
    add(engine, title="日期不明", review_after="soon")
    future = add(engine, title="未来安排", as_of="2027-01-01")
    add(engine, title="未核实", evidence="inferred")
    data = report(engine)
    assert not data["items"] and sorted(x["state"] for x in data["records"]) == ["due", "due", "future"]
    with pytest.raises(ValueError):
        manage(engine, future["id"], future["sha256"], "verify")
    assert report(engine, day=date(2027, 1, 1))["items"][0]["id"] == future["id"]


def test_disagreement_withholds_both_until_resolved(engine):
    a = add(engine)
    b = add(engine, body="改用灰度发布。")
    assert not report(engine)["items"]
    assert {r["state"] for r in report(engine)["records"]} == {"conflict"}
    with pytest.raises(ValueError):
        manage(engine, b["id"], b["sha256"], "verify")
    engine.resolve(a["id"], b["id"], a["sha256"], b["sha256"], "left")
    assert [n["id"] for n in report(engine)["items"]] == [a["id"]]


def test_drafts_or_muted_notes_cannot_suppress_active_statement(engine):
    n = add(engine)
    add(engine, body="另一份建议", status="needs-review")
    add(engine, body="已暂停", memory_mode="muted")
    assert report(engine)["items"][0]["id"] == n["id"]


def client(e, **kwargs):
    return TestClient(
        create_app(e.store.root, **kwargs), base_url="http://127.0.0.1", headers={"X-Jarvis": "1"}
    )


def test_panel_readonly_and_versioned_management(engine):
    note = add(engine)
    route = f"/api/notes/{note['id']}/memory"
    patch = {"expected": note["sha256"], "action": "mute"}
    with client(engine, read_only=True) as api:
        assert api.post("/api/memory", json={"scope": "studio"}).json()["items"][0]["id"] == note["id"]
        assert api.patch(route, json=patch).status_code == 403
    with client(engine) as api:
        assert api.post("/api/memory", json={"scope": "studio", "limit": 100}).status_code == 422
        assert api.post("/api/memory", json={"scope": "studio", "query": "发布"}).json()["items"]
        assert api.patch(route, json=patch).status_code == 200
        assert api.patch(route, json=patch).status_code == 409
        assert not api.post("/api/memory", json={"scope": "studio"}).json()["items"]
        assert not api.post("/api/ask", json={"query": "发布"}).json()["citations"]
        assert api.get("/api/notes/" + note["id"]).json()["body"] == note["body"]


def test_cli_reads_files_without_storing_per_session_state(engine):
    item = add(engine, created="2020-01-01")
    root = engine.store.root

    def files():
        return {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}

    before = files()
    raw = subprocess.check_output(
        [sys.executable, "-m", "jarvis.cli", "--vault", str(root), "context", "--project", "studio"]
    )
    assert json.loads(raw)["items"][0]["id"] == item["id"]
    assert files() == before


def test_only_ready_notes_reach_semantic_and_behavior_matching(engine):
    verified = add(
        engine, title="第一轮", body="发布前先检查校验和，再核对产物。\n通过第一轮。", as_of="2026-12-01"
    )
    add(
        engine, title="第二轮", body="发布前先检查校验和，再核对产物。\n通过第二轮。", as_of="2026-12-02"
    )
    add(
        engine,
        title="第三轮",
        body="发布前先检查校验和，再核对产物。\n保密的旧记录。",
        review_after=str(TODAY),
    )
    add(engine, title="其他资料", scope="other")
    add(engine, title="暂停的记录", memory_mode="muted")

    class Index:
        def search(self, notes, query, limit):
            assert {n["title"] for n in notes} == {"第一轮", "第二轮"}
            return [{"id": verified["id"], "excerpt": verified["body"]}]

    data = context(engine, scope="studio", query="检查清单", index=Index())
    assert data["items"][0]["id"] == verified["id"]
    [pattern] = data["practices"]
    assert pattern["count"] == pattern["days"] == 2
    assert "保密的旧记录" not in str(data)
    assert not context(engine, scope="studio", query="完全无关")["practices"]
    manage(engine, verified["id"], verified["sha256"], "mute")
    assert not report(engine)["practices"]


def test_only_management_panel_lists_other_scopes_due_counts(engine):
    add(engine, scope="other", review_after="2020-01-01")
    add(engine, scope="studio")
    assert "other" not in str(context(engine, scope="studio"))
    panel = report(engine)
    assert len(panel["records"]) == 1
    [other] = [s for s in panel["scopes"] if s["scope"] == "other"]
    assert other["due"] == 1 and not panel["pending_review"]


@pytest.mark.parametrize(
    ("metadata", "state"),
    [
        ({"as_of": "2027-02-15"}, "future"),
        ({"evidence": "inferred"}, "due"),
        ({"review_after": "2026-12-13"}, "due"),
        ({"as_of": "2026-01-01", "type": "project"}, "due"),
    ],
)
def test_out_of_date_statement_does_not_hide_a_current_one(engine, metadata, state):
    a = add(engine)
    b = add(engine, body="另一时点的不同内容", **metadata)
    data = report(engine)
    assert [x["id"] for x in data["items"]] == [a["id"]]
    assert {x["id"]: x["state"] for x in data["records"]} == {a["id"]: "ready", b["id"]: state}
    assert [x["id"] for x in memory.available(engine)] == [a["id"]]


def test_control_changes_appear_with_correct_editor(engine):
    from jarvis.timeline import timeline

    a = add(engine, capture_mode="explicit", agent="codex")
    b = manage(engine, a["id"], a["sha256"], "pin", actor="workbuddy")
    manage(engine, b["id"], b["sha256"], "unpin")
    events = [e for e in timeline(engine.store)["events"] if e["action"] == "metadata"]
    assert [x["agent"] for x in events] == ["jarvis", "workbuddy"]
