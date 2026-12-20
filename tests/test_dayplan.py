"""Natural-language batches, protected scheduling and personal digests, using a disposable home."""

from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from jarvis import planner
from jarvis.api import create_app
from jarvis.engine import Engine
from jarvis.planner import Agenda, Change, Plan
from jarvis.store import TZ, Conflict


@pytest.fixture
def desk(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setattr(planner, "now", lambda: datetime(2026, 5, 15, 8, 2, tzinfo=TZ))
    root = tmp_path / "vault"
    root.mkdir()
    return Agenda(Engine(root))


def request(**kw):
    return planner.Arrange(**{"date": "2026-05-15", **kw})


def test_batch_is_private_atomic_and_repeatable(desk):
    payload = {
        "plans": [{"title": "校稿"}, {"title": "同步", "due": "2026-05-15T14:00"}, {"title": "校稿"}]
    }
    args = {"base_url": "http://127.0.0.1", "headers": {"X-Jarvis": "1"}}
    with TestClient(create_app(desk.engine.store.root), **args) as client:
        path = "/api/planner/batch"
        for invalid in (
            [],
            [{"title": "阅读"}] * 21,
            [{"title": "一"}, {"title": "二", "shared": True}],
            [{"title": "一"}, {"title": "二", "kind": "health"}],
            [{"title": "一"}, {"title": ""}],
        ):
            assert client.post(path, json={"plans": invalid}).status_code == 422
            assert not desk.list()["items"]
        assert client.post(path, json=payload).json() == {"created": 2, "duplicates": 1}
        assert client.post(path, json=payload).json() == {"created": 0, "duplicates": 3}
    assert len(desk.list()["items"]) == 2 and not desk.project("global")["todos"]
    assert not list(desk.engine.store.root.rglob("*"))


def test_arrange_skips_other_projects_recurrences_and_lunch(desk):
    desk.create(Plan(title="其他项目", scope="other", due="2026-04-03T09:10", repeat="weekly"))
    desk.create(Plan(title="查资料", scope="other"))
    a = desk.create(Plan(title="写提纲"))
    b = desk.create(Plan(title="紧急", priority=True))
    c = desk.create(Plan(title="核对原文", due="2026-05-13T10:00"))
    before = desk.list()
    settings = {"scope": "global", "start": "09:00", "end": "14:00", "minutes": 60}
    view = desk.arrange(request(**settings))
    assert [(s["id"], s["due"]) for s in view["slots"]] == [
        (b["id"], "2026-05-15T11:00"),
        (a["id"], "2026-05-15T13:00"),
    ]
    assert desk.list() == before
    full = desk.arrange(request(**settings, overdue=True))
    assert full["remaining"] == 1 and full["slots"][1]["id"] == c["id"]
    assert desk.arrange(request(**settings, confirm=view["slots"][:1]))["scheduled"] == 1
    items = {i["id"]: i for i in desk.list()["items"]}
    assert items[b["id"]]["due"] == items[b["id"]]["next"] == "2026-05-15T11:00"
    assert items[b["id"]]["version"] == 2
    assert items[a["id"]] == a and items[c["id"]] == c
    with pytest.raises(Conflict):
        desk.arrange(request(**settings, confirm=view["slots"]))


def test_arrange_rechecks_whole_preview_no_partial_changes(desk):
    a = desk.create(Plan(title="a"))
    b = desk.create(Plan(title="b"))
    proposed = desk.arrange(request())["slots"]
    desk.create(Plan(title="刚新增", due=proposed[1]["due"]))
    with pytest.raises(Conflict):
        desk.arrange(request(confirm=proposed))
    new = desk.arrange(request())["slots"]
    desk.change(b["id"], Change(action="edit", expected=1, plan=Plan(title="b 修改")))
    with pytest.raises(Conflict):
        desk.arrange(request(confirm=new))
    assert a in desk.list()["items"]
    with pytest.raises(ValueError):
        request(confirm=[new[0], new[0]])


def test_arrange_only_open_slots_and_short_month(desk):
    assert desk.arrange(request())["slots"] == [] and not desk.path.exists()
    desk.create(Plan(title="复诊", due="2026-01-31T09:00", repeat="monthly"))
    desk.create(Plan(title="检查进度"))
    for day in ("2026-06-30", "2026-07-31", "2027-02-28"):
        [s] = desk.arrange(request(date=day))["slots"]
        assert s["due"] == day + "T09:30"
    assert desk.arrange(request(start="07:00", end="08:00"))["remaining"] == 1
    assert desk.arrange(request(start="07:00"))["slots"][0]["due"].endswith("08:30")
    assert not desk.arrange(request(start="12:00", end="13:00"))["slots"]
    assert desk.arrange(request(start="12:00", end="13:00", lunch=False))["slots"]
    for bad in (
        {"start": "08:00", "end": "07:00"},
        {"minutes": 0},
        {"start": "24:00"},
        {"confirm": []},
        {"date": "2026-02-31"},
        {"date": "2026-04-01"},
    ):
        with pytest.raises(ValueError):
            desk.arrange(request(**bad))


def test_snoozed_time_not_due_and_no_auto_moving_repeats(desk):
    task = desk.create(Plan(title="晨跑", due="2026-05-15T08:00", repeat="daily"))
    desk.change(task["id"], Change(action="snooze", expected=1, minutes=60))
    desk.create(Plan(title="整理书桌"))
    view = desk.arrange(request(overdue=True))
    assert len(view["slots"]) == 1
    assert view["slots"][0]["due"].endswith("10:00")
    assert desk.report("morning")["late"] == []
    assert desk.report("morning")["today"][0]["at"] == "2026-05-15T09:02"


def test_morning_evening_local_reports_do_not_leak_titles_to_logs_or_agents(desk):
    morning = desk.create(Plan(title="晨报", kind="morning", due="2026-05-15T08:00", repeat="daily"))
    desk.create(Plan(title="私密昨天", due="2026-05-14T10:00", scope="other"))
    desk.create(Plan(title="私密今天", due="2026-05-15T09:00", repeat="daily"))
    desk.create(Plan(title="私密明天", due="2026-05-16T10:00"))
    desk.create(Plan(title="私密未排"))
    finished = desk.create(Plan(title="私密完成"))
    desk.change(finished["id"], Change(action="complete", expected=1))
    desk.tick()
    desk.tick()
    dawn = desk.report("morning")
    dusk = desk.report("evening")
    assert [i["title"] for i in dawn["today"]] == ["私密今天"]
    assert [i["title"] for i in dawn["late"]] == ["私密昨天"]
    assert dawn["unscheduled"] == 1
    assert [i["title"] for i in dusk["tomorrow"]] == ["私密今天", "私密明天"]
    assert [i["title"] for i in dusk["done"]] == ["私密完成"]
    assert not desk.project("global")["todos"]
    saved = desk.list()
    [run] = [r for r in saved["runs"] if r["plan"] == morning["id"]]
    assert run["result"] == dawn["summary"] and "私密" not in str(saved["runs"])
    assert "晨报" in run["result"] and "晚报" in dusk["summary"]
    assert not list(desk.engine.store.root.rglob("*"))
    assert all(set(row) == {"at", "kind", "id"} for row in desk.notifications())
    assert any(row["kind"] == "morning" for row in desk.notifications())
    desk.change(finished["id"], Change(action="reopen", expected=2))
    assert not desk.report("evening")["done"]
    assert not desk.list()["completed_today"]
    desk.change(finished["id"], Change(action="complete", expected=3))
    assert desk.list()["completed_today"] == [finished["id"]]
    assert len(desk.report("evening")["done"]) == 1
    with pytest.raises(ValueError):
        Plan(title="晚报", kind="evening", scope="other", due="2026-05-15T20:00")


def test_http_privacy_and_demo(desk):
    root = desk.engine.store.root
    args = {"base_url": "http://127.0.0.1", "headers": {"X-Jarvis": "1"}}
    base = "/api/planner/"
    with TestClient(create_app(root), **args) as c:
        c.post("/api/planner", json={"title": "未排期"})
        view = c.post(base + "arrange", json={"date": "2026-05-16"}).json()
        assert len(view["slots"]) == 1
        assert c.get(base + "report?period=morning").json()["unscheduled"] == 1
        assert c.get(base + "report?period=invalid").status_code == 422
        assert (
            c.get(base + "report?period=morning", headers={"Origin": "https://example.org"}).status_code
            == 403
        )
    with TestClient(create_app(root, read_only=True), **args) as c:
        assert c.get(base + "report?period=morning").status_code == 403
        for path in ("arrange", "batch"):
            assert c.post(base + path, json={}).status_code == 403
    with TestClient(create_app(root, demo=True), **args) as c:
        assert c.get(base + "report?period=evening").json()["unscheduled"] == 0
