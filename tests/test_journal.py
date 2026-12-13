from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import pytest

from jarvis import journal
from jarvis.journal import PROGRESS, daily, profile, review
from jarvis.store import Conflict, Store

DAY = date(2026, 10, 7)


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(journal, "_today", lambda: DAY)
    return Store(tmp_path / "vault")


def add(store, uid="paper", **meta):
    values = {"id": uid, "created": "2026-10-04", "modified": "2026-10-04", **meta}
    return store.create(uid, "测试正文", values, "03-knowledge")


def test_empty_vault_is_read_only(store):
    result = daily(store)
    assert result["date"] == DAY.isoformat()
    assert len(result["activity"]) == 7
    assert not any(
        result[k] for k in ["queue", "streak", "next_due", "reviewed", "overdue", "created", "recent"]
    )
    assert not store.root.exists()


def test_today_uses_beijing_time_and_active_notes_only(store):
    add(store, "new", created="2026-10-06T16:00:00Z", modified="2026-10-07T17:00:00+08:00")
    add(store, "old", modified="2026-10-07T01:30:00")
    add(store, "yesterday", modified="2026-10-07T00:01:00+09:00")
    for status in ["archived", "needs-review", "superseded", "source"]:
        add(store, status, status=status, modified="2026-10-07")
    add(store, "raw", type="source", modified="2026-10-07")
    add(store, "unknown", created="unknown", modified="unknown")
    result = daily(store)
    assert result["created"] == ["new"]
    assert result["recent"] == ["old"]
    assert result["activity"][-1] == {"date": "2026-10-07", "created": 1, "modified": 1}
    assert result["activity"][-2] == {"date": "2026-10-06", "created": 0, "modified": 1}
    assert {item["date"] for item in result["activity"]} == {f"2026-10-0{i}" for i in range(1, 8)}
    assert set(result["queue"]) == {"new", "old", "yesterday", "unknown"}


def test_five_per_day_never_replenishes_or_touches_notes(store):
    for i in range(10):
        add(store, f"doc-{i}", starred=i == 9)
    original = store.all()
    queue = daily(store)["queue"]
    assert len(queue) == 5 and queue[0] == "doc-9"
    for i, uid in enumerate(queue):
        n = store.get(uid)
        outcome = review(store, uid, n["sha256"], "good")
        assert outcome == {
            "id": uid,
            "rating": "good",
            "date": DAY.isoformat(),
            "interval": 3,
            "next_due": "2026-10-10",
        }
        today = daily(Store(store.root))
        assert today["reviewed"] == queue[: i + 1]
        assert today["queue"] == queue[i + 1 :]
        assert today["next_due"][uid] == "2026-10-10"
        assert today["streak"] == 1
        assert not store.history(uid)
    assert store.all() == original
    assert "测试正文" not in (store.root / PROGRESS).read_text()
    tomorrow = daily(store, DAY + timedelta(days=1))["queue"]
    assert len(tomorrow) == 5
    with pytest.raises(Conflict, match="今日复习已完成"):
        review(store, tomorrow[0], store.get(tomorrow[0])["sha256"], "good")


def test_due_priority_and_streak(store, monkeypatch):
    first = add(store, "first")
    second = add(store, "second")
    review(store, "first", first["sha256"], "again")
    review(store, "second", second["sha256"], "easy")
    add(store, "new-star", starred=True)
    tomorrow = DAY + timedelta(days=1)
    result = daily(store, tomorrow)
    assert result["next_due"] == {"first": "2026-10-08", "second": "2026-10-14"}
    assert result["queue"] == ["first", "new-star"]
    assert result["overdue"] == 0
    assert result["streak"] == 1
    assert daily(store, DAY + timedelta(days=2))["overdue"] == 1
    assert daily(store, DAY + timedelta(days=2))["streak"] == 0
    monkeypatch.setattr(journal, "_today", lambda: tomorrow)
    assert review(store, "first", first["sha256"], "good")["interval"] == 3
    assert daily(store)["streak"] == 2
    monkeypatch.setattr(journal, "_today", lambda: DAY + timedelta(days=4))
    assert review(store, "first", first["sha256"], "good")["interval"] == 6
    assert daily(store)["streak"] == 1
    assert daily(store, DAY)["next_due"]["first"] == "2026-10-08"


def test_changed_content_resets_spacing_but_stars_do_not(store):
    note = add(store)
    review(store, note["id"], note["sha256"], "easy")
    latest = store.update(note["id"], note["sha256"], {"starred": True})
    assert daily(store)["next_due"] == {"paper": "2026-10-14"}
    updated = store.update(note["id"], latest["sha256"], {"body": "更正后的正文"})
    assert daily(store)["next_due"] == {}
    assert daily(store, DAY + timedelta(days=1))["queue"] == ["paper"]
    store.update(note["id"], updated["sha256"], {"status": "archived"})
    assert not daily(store)["reviewed"]


def test_spacing_caps_at_ninety_then_resets(store, monkeypatch):
    note = add(store)
    today = DAY
    for gap in (7, 21, 63, 90, 1):
        monkeypatch.setattr(journal, "_today", lambda day=today: day)
        result = review(store, note["id"], note["sha256"], "again" if gap == 1 else "easy")
        assert result["interval"] == gap
        today += timedelta(days=gap)
        assert result["next_due"] == today.isoformat()
        if gap > 1:
            monkeypatch.setattr(journal, "_today", lambda day=today: day - timedelta(days=1))
            with pytest.raises(Conflict, match="尚未到复习时间"):
                review(store, note["id"], note["sha256"], "good")
        assert daily(store, today)["queue"] == [note["id"]]


def test_review_rejects_untrusted_or_stale_ratings(store):
    n = add(store)
    with pytest.raises(ValueError):
        review(store, n["id"], n["sha256"], "great")
    with pytest.raises(Conflict):
        review(store, n["id"], "stale", "again")
    for state in ["source", "needs-review", "archived", "superseded"]:
        bad = add(store, state, status=state)
        with pytest.raises(ValueError):
            review(store, state, bad["sha256"], "good")
    assert not (store.root / PROGRESS).exists()


def test_concurrent_retries_are_not_counted_twice(store):
    row = add(store)

    def attempt(_):
        try:
            review(Store(store.root), row["id"], row["sha256"], "good")
            return True
        except Conflict:
            return False

    with ThreadPoolExecutor(4) as pool:
        assert sum(pool.map(attempt, range(6))) == 1
    assert daily(store)["reviewed"] == ["paper"]


def test_invalid_progress_fails_without_overwriting(store, tmp_path):
    note = add(store)
    path = store.root / PROGRESS
    path.parent.mkdir()
    path.write_text('{"version":1,"events":[{}]}')
    with pytest.raises(ValueError):
        review(store, note["id"], note["sha256"], "good")
    assert path.read_text() == '{"version":1,"events":[{}]}'
    path.unlink()
    target = tmp_path / "outside"
    path.symlink_to(target)
    with pytest.raises(ValueError):
        review(store, note["id"], note["sha256"], "good")
    assert not target.exists()


def test_profile_does_not_promote_external_claims_or_tag_repetition(store):
    add(store, "preferred", type="preference", tags=["#摄影", "摄影", "工作", "fragment"])
    add(store, "history", type="profile", tags=["摄影", "PDF"])
    add(store, "editor", type="preference", fact_key="编辑器", tags=["pdf", "fragment"])
    for evidence in ["inferred", "document-snapshot", "memory-derived", "source-derived"]:
        add(store, evidence, type="profile", evidence=evidence, tags=["工作"])
    add(store, "retired", type="preference", status="archived", tags=["工作"])
    add(store, "file", type="source", tags=["工作"])
    add(store, "invalid", type="profile", source_ref="file", tags=["工作"])
    add(store, "pending", type="profile", status="needs-review", tags=["工作"])
    data = profile(store.all())
    assert data["facts"] == ["editor"]
    assert data["preferences"] == ["preferred"]
    assert data["profiles"] == ["history"]
    (topic,) = data["interests"]
    assert topic["tag"] == "摄影" and topic["count"] == 2
    assert set(topic["ids"]) == {"preferred", "history"}


def test_profile_sorts_times_and_hides_ambiguous_facts(store):
    add(store, "early", type="profile", modified="2026-10-07T00:01:00+09:00")
    add(store, "later", type="profile", modified="2026-10-06T16:01:00Z")
    fact = add(store, "first", fact_key="默认项目")
    other = add(store, "other", fact_key="默认项目", scope="personal")
    duplicate = {**fact, "id": "duplicate", "body": "手动复制的冲突值"}
    result = profile([*store.all(), duplicate])
    assert result["facts"] == [other["id"]]
    assert result["profiles"] == ["later", "early"]
