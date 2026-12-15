"""Selection is scoped, read-only and independent of the assistant's schedule."""

from datetime import datetime, timedelta

import pytest
from pydantic import ValidationError

from jarvis import memory, selection, store
from jarvis.engine import Engine
from jarvis.selection import PAGE_SIZE, Window, select
from jarvis.store import TZ

NOW = datetime(2026, 12, 14, 0, 30, tzinfo=TZ)


@pytest.fixture
def engine(tmp_path, monkeypatch):
    monkeypatch.setattr(selection, "_now", lambda: NOW)
    monkeypatch.setattr(memory, "_today", lambda: NOW.date())
    monkeypatch.setattr(store, "_now", lambda: NOW.isoformat())
    return Engine(tmp_path)


def add(engine, uid, **meta):
    return engine.store.create(uid, "正文 " + uid, {"scope": "lab", "id": uid, **meta}, "03-knowledge")


@pytest.mark.parametrize(
    "options",
    [
        {"mode": "weekly"},
        {"mode": "rebuild", "hours": 24},
        {"mode": "initialize", "start": "2026-12-12", "end": "2026-12-13"},
        {"hours": 0},
        {"hours": 87601},
        {"hours": True},
        {"hours": "7"},
        {"start": "2026-12-01"},
        {"end": "2026-12-14"},
        {"start": "2026-12-01", "end": "2026-12-05", "hours": 24},
        {"start": "2026-12-13", "end": "2026-12-12"},
        {"start": "2026-11-31", "end": "2026-12-14"},
        {"start": "2026-12-13", "end": "2026-12-15"},
        {"start": "20261213", "end": "20261213"},
        {"scope": " "},
        {"scope": "a\nb"},
        {"scope": "x" * 121},
        {"scope": "password=do-not-send"},
        {"offset": 2},
    ],
)
def test_reject_invalid_parameters(engine, options):
    with pytest.raises(ValidationError):
        Window(**options)


def test_default_week_is_open_at_start_and_closed_at_end(engine):
    add(engine, "now")
    add(engine, "last-week", modified=(NOW - timedelta(days=7)).isoformat())
    add(engine, "updated", created="2000-01-01", modified="2026-12-06T16:30:00.000001Z")
    add(engine, "later", modified="2026-12-14T00:30:01")
    add(engine, "untracked", modified="unknown")
    add(engine, "other", scope="elsewhere")
    window = Window(scope="lab")
    report, items = select(engine, window)
    assert [n["id"] for n in items] == ["now", "updated"]
    assert report["from"] == (NOW - timedelta(days=7)).isoformat()
    assert report["until"] == NOW.isoformat()
    assert report["eligible"] == 2 and report["excluded"] == 3 and report["scopes"] == 1
    assert sum(report["breakdown"].values()) == 3
    assert select(engine, Window(hours=168, scope="lab")) == (report, items)
    assert [n["id"] for n in select(engine, Window(hours=24, scope="lab"))[1]] == ["now"]


def test_fixed_window_includes_both_days_in_beijing(engine):
    add(engine, "before", modified="2026-12-11T15:59:59.999999Z")
    add(engine, "first", modified="2026-12-11T16:00:00Z")
    add(engine, "last", modified="2026-12-13T23:59:59.999999")
    add(engine, "after", modified="2026-12-14T00:00:00")
    add(engine, "not-yet", modified="2026-12-14T00:31:00")
    window = Window(start="2026-12-12", end="2026-12-13")
    report, items = select(engine, window)
    assert [n["id"] for n in items] == ["first", "last"]
    assert report["from"] == "2026-12-12T00:00:00+08:00"
    assert report["until"] == "2026-12-13T23:59:59.999999+08:00"
    assert select(engine, window, until=report["until"]) == (report, items)
    today, selected = select(engine, Window(start="2026-12-14", end="2026-12-14"))
    assert today["until"] == NOW.isoformat() and [n["id"] for n in selected] == ["after"]
    with pytest.raises(ValueError):
        select(engine, window, until=today["until"])


@pytest.mark.parametrize(
    "until",
    [
        "",
        "invalid",
        "2026-12-13",
        "2026-12-14T00:30:00",
        "2026-12-14T00:31:00+08:00",
        "2026-12-13T22:31:00+08:60",
        "0001-01-01T00:00:00+08:00",
    ],
)
def test_reject_unusable_or_future_snapshots(engine, until):
    with pytest.raises(ValueError):
        select(engine, Window(), until=until)


@pytest.mark.parametrize("mode", ["initialize", "rebuild"])
def test_full_uses_all_accepted_notes_across_pages_in_stable_order(engine, mode):
    assert PAGE_SIZE == 20
    for i in reversed(range(41)):
        add(engine, f"note-{i:02}", scope="beta" if i % 2 else "alpha", modified="2001-01-01")
    report, items = select(engine, Window(mode=mode))
    assert items == sorted(engine.store.all(), key=lambda n: (n["scope"], n["id"]))
    assert report["pages"] == 3 and report["scopes"] == 2 and report["eligible"] == 41
    assert report["from"] is None and report["excluded"] == 0
    assert report["breakdown"] == {}
    empty, items = select(engine, Window(mode=mode, scope="missing"))
    assert (
        items == [] and empty["eligible"] == empty["excluded"] == empty["pages"] == empty["scopes"] == 0
    )


def test_snapshot_stays_stable_during_paging_and_not_after_source_edit(engine, monkeypatch):
    source = add(engine, "original", modified=(NOW - timedelta(hours=167)).isoformat())
    window = Window()
    report, items = select(engine, window)
    monkeypatch.setattr(selection, "_now", lambda: NOW + timedelta(hours=2))
    monkeypatch.setattr(store, "_now", lambda: (NOW + timedelta(hours=2)).isoformat())
    add(engine, "draft", status="needs-review", organize_key="job")
    add(engine, "new-entry")
    repeated, notes = select(engine, window, until=report["until"])
    assert items == notes == [source] and repeated["fingerprint"] == report["fingerprint"]
    assert select(engine, window)[0]["fingerprint"] != report["fingerprint"]
    engine.store.update(source["id"], source["sha256"], {"body": "变化"})
    assert select(engine, window, until=report["until"])[0]["fingerprint"] != report["fingerprint"]


def test_full_and_incremental_use_identical_safety_policy(engine, monkeypatch):
    plain = add(engine, "plain")
    add(engine, "derived", digest_day="2026-12-14")
    add(engine, "rebuilt", organize_key="job")
    add(engine, "draft", status="needs-review")
    add(engine, "retired", status="archived")
    add(engine, "raw", type="source", status="source")
    add(engine, "later", as_of="2026-12-15")
    add(engine, "muted", memory_mode="muted")
    add(engine, "due", review_after="2026-12-14")
    add(engine, "secret", tags=["password=never-send-this"])
    add(engine, "sensitive", evidence="password=never-send-this")
    add(engine, "private", api_key="never-send-this")
    add(engine, "safe", scope="access_token=never-send-this")
    engine.store.create("未公开", "文字" * 500 + "密钥：never-send-this", {}, "03-knowledge")
    for body in ("周五交付", "周六交付"):
        engine.store.create("交付", body, {"scope": "lab"}, "03-knowledge")
    snapshots = engine.store.all()
    for mode in ("incremental", "rebuild", "initialize"):
        report, notes = select(engine, Window(mode=mode))
        assert notes == [plain]
        assert report["eligible"] == 1 and report["excluded"] == len(snapshots) - 1
        assert report["breakdown"] == {
            "已有整理结果": 2,
            "冲突": 2,
            "疑似凭据": 5,
            "待核实": 1,
            "已归档或被替代": 1,
            "来源资料": 1,
            "尚未生效": 1,
            "暂停召回": 1,
            "待复核": 1,
        }
        assert "never-send-this" not in str(report)
    assert snapshots == engine.store.all()
    monkeypatch.setattr(memory, "available", lambda engine, *, snapshot: [])
    assert select(engine, Window(mode="initialize"))[1] == []
